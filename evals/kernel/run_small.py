#!/usr/bin/env python3
"""Small real eval: old path vs kernel path on labeled business turns (plan §4, reduced).

Usage: apps/api/.venv/bin/python evals/kernel/run_small.py [--budget-cny 5] [--dry-run] [--paths off,on]
- Isolated temp SQLite DB + JSONL dir; seeds the demo task; never touches runtime/mo.db.
- DeepSeek flash via the app's model gateway; no server-side Search/Fetch tools are offered.
- Hard budget: usage is priced per response at PEAK rates; exceeding the budget aborts.
- Approval-gated calls stop at WAITING_USER (never approved), so no plan/execution runs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))

# USD per 1M tokens, deepseek-flash PEAK (plan §4.3; off-peak is 50%)
PRICE = {"miss": 0.30, "hit": 0.006, "out": 1.20}
USD_CNY = 7.2


class BudgetExceeded(RuntimeError):
    pass


class BudgetSink(list):
    def __init__(self, budget_usd: float, spent: list[float]) -> None:
        super().__init__()
        self.budget, self.spent = budget_usd, spent

    def append(self, usage):  # called by the gateway for every provider response
        super().append(usage)
        hit = usage.get("prompt_cache_hit_tokens") or 0
        miss = usage.get("prompt_cache_miss_tokens", (usage.get("prompt_tokens") or 0) - hit)
        self.spent[0] += (miss * PRICE["miss"] + hit * PRICE["hit"] + (usage.get("completion_tokens") or 0) * PRICE["out"]) / 1e6
        if self.spent[0] > self.budget:
            raise BudgetExceeded(f"budget exceeded: ${self.spent[0]:.4f}")


def load_cases() -> list[dict]:
    import yaml
    return yaml.safe_load((Path(__file__).parent / "cases.yaml").read_text(encoding="utf-8"))["cases"]


async def run_case(case: dict, path: str, sink: BudgetSink, task_id: str) -> dict:
    from sqlmodel import Session

    from mo_api.adapters.model_gateway.gateway import push_usage_sink, reset_usage_sink
    from mo_api.services.conversation_service import _build_runtime
    from mo_api.storage.agent_repository import AgentRepository
    from mo_api.storage.db import get_engine

    os.environ["MO_AGENT_KERNEL"] = path
    before = len(sink)
    t0 = time.monotonic()
    token = push_usage_sink(sink)
    error = None
    try:
        with Session(get_engine()) as session:
            repo = AgentRepository(session)
            conv = repo.create_conversation(title=f"eval {case['id']} {path}")
            calls, first_end = [], None
            # multi-turn cases: same conversation, so later turns measure the steady-state prefix cache
            for prompt in [case["prompt"], *(case.get("followups") or [])]:
                acc = repo.accept_user_message(conv.id, content=prompt, idempotency_key=f"{case['id']}-{path}-{time.time_ns()}",
                                               bound_task_id=task_id if case.get("bind_task") else None)
                runtime = _build_runtime(repo)
                outcome = await runtime.run(acc.turn.id)
                calls += repo.list_tool_calls_for_turn(acc.turn.id)
                if first_end is None:
                    first_end = len(sink)
            msgs = [m for m in repo.page_messages(conv.id, limit=200)[0]]
            answer = next((m.content for m in reversed(msgs) if str(getattr(m.role, "value", m.role)) == "assistant"
                           and m.content), "")
            status = str(getattr(outcome.status, "value", outcome.status))
    except BudgetExceeded:
        raise
    except Exception as exc:  # noqa: BLE001
        error, calls, answer, status = f"{type(exc).__name__}: {exc}"[:300], [], "", "crashed"
    finally:
        reset_usage_sink(token)
    usage = sink[before:]
    later = sink[first_end:] if first_end is not None and case.get("followups") else []
    tools = [f"{c.tool_name}" for c in calls]
    expected = set(case.get("expect_tools") or [])
    bad_codes = {"VALIDATION_ERROR", "UNKNOWN_TOOL", "TOOL_NOT_FOUND", "INVALID_ARGUMENTS", "TOOL_NOT_VISIBLE",
                 "SCHEMA_VALIDATION_FAILED"}
    invalid = [c for c in calls if (c.error_code or "") in bad_codes or "VALID" in (c.error_code or "")]
    triggered = bool(expected & set(tools)) if expected else not tools
    return {
        "case": case["id"], "path": path, "status": status, "error": error,
        "tools": tools, "error_codes": [c.error_code for c in calls if c.error_code],
        "expected": sorted(expected), "recall_hit": triggered,
        "calls": len(calls), "invalid_calls": len(invalid),
        "success": triggered and status in ("completed", "waiting_user") and bool(answer or status == "waiting_user"),
        "requests": len(usage),
        "prompt": sum(u.get("prompt_tokens", 0) for u in usage),
        "cache_hit": sum(u.get("prompt_cache_hit_tokens", 0) for u in usage),
        "later_prompt": sum(u.get("prompt_tokens", 0) for u in later),
        "later_hit": sum(u.get("prompt_cache_hit_tokens", 0) for u in later),
        "turns": 1 + len(case.get("followups") or []),
        "completion": sum(u.get("completion_tokens", 0) for u in usage),
        "seconds": round(time.monotonic() - t0, 1), "answer": (answer or "")[:200],
    }


def summarize(rows: list[dict]) -> dict:
    out = {}
    for path in sorted({r["path"] for r in rows}):
        rs = [r for r in rows if r["path"] == path]
        tool_cases = [r for r in rs if r["expected"]]
        none_cases = [r for r in rs if not r["expected"]]
        calls = sum(r["calls"] for r in rs)
        prompt = sum(r["prompt"] for r in rs)
        out[path] = {
            "cases": len(rs),
            "tool_recall": sum(r["recall_hit"] for r in tool_cases) / max(1, len(tool_cases)),
            "no_tool_precision": (sum(r["recall_hit"] for r in none_cases) / len(none_cases)) if none_cases else None,
            "tool_call_correctness": (calls - sum(r["invalid_calls"] for r in rs)) / max(1, calls),
            "success_rate": sum(r["success"] for r in rs) / len(rs),
            "cache_hit_rate": sum(r["cache_hit"] for r in rs) / max(1, prompt),
            "avg_requests": sum(r["requests"] for r in rs) / len(rs),
            "avg_tool_calls": calls / len(rs),
            "prompt_tokens": prompt, "completion_tokens": sum(r["completion"] for r in rs),
            "steady_state_cache_hit_rate": (sum(r.get("later_hit", 0) for r in rs) / max(1, sum(r.get("later_prompt", 0) for r in rs))),
            "crashes": sum(r["status"] == "crashed" for r in rs),
        }
    return out


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget-cny", type=float, default=5.0)
    ap.add_argument("--paths", default="off,on")
    ap.add_argument("--only", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--repeat", type=int, default=1)
    args = ap.parse_args()
    cases = load_cases()
    if args.only:
        cases = [c for c in cases if c["id"] in args.only.split(",")]
    paths = args.paths.split(",")
    # estimate: ~4 requests/case, 12k prompt (50% cached after the first), 600 output
    est = args.repeat * len(cases) * len(paths) * 4 * (6000 * PRICE["miss"] + 6000 * PRICE["hit"] + 600 * PRICE["out"]) / 1e6
    print(f"cases={len(cases)} paths={paths} estimated≈${est:.3f} (¥{est * USD_CNY:.2f}) budget=¥{args.budget_cny}")
    if args.dry_run:
        return 0
    if est * USD_CNY > args.budget_cny:
        print("estimate exceeds budget; refusing to start")
        return 2
    work = Path(tempfile.mkdtemp(prefix="mo-eval-"))
    os.environ["DATABASE_URL"] = f"sqlite:///{work}/eval.db"
    os.environ["MO_KERNEL_SESSION_DIR"] = str(work / "sessions")
    os.environ.setdefault("MO_CACHE_LOG", str(work / "cache.jsonl"))
    from mo_api.config import get_settings
    get_settings.cache_clear()
    from sqlmodel import Session

    from mo_api.services.demo_service import DemoService
    from mo_api.storage.db import get_engine, init_db
    init_db()
    with Session(get_engine()) as s:
        task_id = (await DemoService(s).seed_demo_task()).task_id
    spent = [0.0]
    sink = BudgetSink(args.budget_cny / USD_CNY, spent)
    rows, aborted = [], None
    try:
        for rep in range(args.repeat):
          for index, case in enumerate(cases):
            # alternate which path goes first so neither systematically inherits a warm cache
            order = paths if (index + rep) % 2 == 0 else list(reversed(paths))
            for path in order:
                row = await run_case({**case, "id": case["id"]}, path, sink, task_id)
                row["repeat"] = rep
                rows.append(row)
                print(json.dumps({k: row[k] for k in ("case", "path", "status", "tools", "recall_hit", "requests",
                                                      "cache_hit", "prompt", "later_hit", "later_prompt")}, ensure_ascii=False), flush=True)
    except BudgetExceeded as exc:
        aborted = str(exc)
    out_dir = Path(__file__).parent / "runs" / time.strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {"spent_usd": round(spent[0], 5), "spent_cny": round(spent[0] * USD_CNY, 4),
               "pricing": "deepseek-flash peak", "aborted": aborted, "metrics": summarize(rows), "work_dir": str(work)}
    (out_dir / "rows.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("written", out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
