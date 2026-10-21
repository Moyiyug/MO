"""Real-model tool-calling eval. Not a pytest module (no test_ prefix); see README.md."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import sqlite3
import sys
import time
import uuid
from collections import Counter, defaultdict
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
MUTATING_TERMINAL = {
    "task_manage.create_task", "execution_manage.start_execution", "execution_manage.resolve_step_approval",
    "plan_manage.approve_plan", "plan_manage.request_replan", "plan_manage.submit_clarifications",
    "report_manage.request_regeneration", "report_manage.rewrite_sentence", "report_manage.confirm_report",
    "research_read.scout_papers",
}
NEUTRAL = {"agent.switch_skill"}
TASK_ID = "ee73883140564334bf74dddf212bc018"
REPO_NOTEBOOK = "369afe41bea74542b9bccc0a525e4c5a"


def _copy_db(src: str, dst_dir: Path) -> Path:
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / "mo.db"
    if dst.exists():
        dst.unlink()
    with sqlite3.connect(f"file:{src}?mode=ro", uri=True) as source, sqlite3.connect(dst) as target:
        source.backup(target)
    return dst


def _clone_sources(db: Path, src_nb: str, dst_nb: str) -> None:
    with sqlite3.connect(db) as c:
        c.row_factory = sqlite3.Row
        id_map = {}
        for row in c.execute("select * from notebook_sources where conversation_id=?", (src_nb,)).fetchall():
            new = dict(row); id_map[row["id"]] = new["id"] = uuid.uuid4().hex; new["conversation_id"] = dst_nb
            c.execute(f"insert into notebook_sources ({','.join(new)}) values ({','.join('?' * len(new))})", list(new.values()))
        for row in c.execute("select * from notebook_source_chunks where conversation_id=?", (src_nb,)).fetchall():
            new = dict(row); new["id"] = uuid.uuid4().hex; new["conversation_id"] = dst_nb
            new["source_id"] = id_map.get(row["source_id"], row["source_id"])
            c.execute(f"insert into notebook_source_chunks ({','.join(new)}) values ({','.join('?' * len(new))})", list(new.values()))


def _fixture(engine, db: Path, kind: str, guided_nb: dict) -> tuple[str, str | None]:
    from sqlmodel import Session

    from mo_api.models.notebook import NotebookSettings
    from mo_api.services.notebook_service import NotebookService
    from mo_api.storage.agent_repository import AgentRepository

    if kind == "guided" and guided_nb.get("id"):
        return guided_nb["id"], None
    with Session(engine) as session:
        from mo_api.services.learning_preferences import LearningPreferencesService

        conv = AgentRepository(session).create_conversation(
            title=f"eval-{kind}",
            initial_settings=NotebookSettings(lens=LearningPreferencesService(session).read().lens),
        )
        nb = conv.id
        if kind == "task":
            NotebookService(session).add_task(nb, TASK_ID)
    if kind in {"repo", "guided"}:
        _clone_sources(db, REPO_NOTEBOOK, nb)
    if kind == "guided":
        with Session(engine) as session:
            service = NotebookService(session)
            settings = service.get_settings(nb).model_copy(update={"guided": True})
            service.update_settings(nb, NotebookSettings.model_validate(settings.model_dump()))
        guided_nb["id"] = nb
    return nb, (TASK_ID if kind == "task" else None)


async def _run_case(engine, db: Path, case: dict, guided_nb: dict, timeout: float) -> dict:
    from sqlmodel import Session

    from mo_api.services.conversation_service import _build_runtime
    from mo_api.storage.agent_repository import AgentRepository

    nb, bound = _fixture(engine, db, case["fixture"], guided_nb)
    started = time.time()
    with Session(engine) as session:
        repo = AgentRepository(session)
        accepted = repo.accept_user_message(nb, content=case["msg"], idempotency_key=uuid.uuid4().hex, bound_task_id=bound)
        runtime = _build_runtime(repo)
        error = None
        try:
            await asyncio.wait_for(runtime.run(accepted.turn.id), timeout)
        except Exception as exc:  # noqa: BLE001
            error = f"{type(exc).__name__}: {str(exc)[:120]}"
        turn = repo.get_turn(accepted.turn.id)
        calls = repo.list_tool_calls_for_turn(accepted.turn.id)
        messages, _ = repo.page_messages(nb, limit=200)
        reply = next((m.content for m in reversed(messages) if m.role.value == "assistant" and m.turn_id == turn.id), "")
        return {
            "id": case["id"], "cat": case["cat"], "msg": case["msg"],
            "skill": turn.skill_id, "status": turn.status.value, "error_code": turn.error_code, "exception": error,
            "calls": [{"tool": c.tool_name, "status": c.status.value, "code": c.error_code, "skill": c.skill_id} for c in calls],
            "reply": (reply or "")[:240], "reply_full": reply or "", "seconds": round(time.time() - started, 1),
        }


# Pre-execution refusals (kept local so the script also scores an older checkout).
MISTAKE_CODES = {
    "TOOL_NOT_FOUND", "INVALID_TOOL_ARGUMENTS", "TOOL_NOT_ALLOWED", "FULL_REGEN_NOT_AVAILABLE",
    "TASK_CHOICE_REQUIRED", "REGEN_RETRY_IDENTICAL", "REGEN_RETRY_NOT_USEFUL", "REGEN_RETRY_LIMIT",
    "REGEN_RETRY_NEEDS_EXPLANATION", "REPEATED_TOOL_CALL", "TOOL_NOT_AVAILABLE",
    "SKILL_SWITCH_UNAVAILABLE", "TOOL_CALL_LIMIT_REACHED", "PLAN_REVIEW_REQUIRED", "USER_ASKED_TO_WAIT",
}


def _score(case: dict, result: dict) -> dict:
    called = [c["tool"] for c in result["calls"] if c["tool"] not in NEUTRAL]
    expected = set(case.get("tools") or [])
    want_skill = case.get("skill", "*")
    skill_ok = want_skill == "*" or result["skill"] in want_skill
    must_call = bool(expected)
    must_not = bool(case.get("no_tool"))
    no_mutate = bool(case.get("no_mutate"))
    hit = bool(expected & set(called))
    if case.get("or_cites") and re.search(r"\[S\d+\.\d+", result.get("reply_full") or result["reply"]):
        hit = True  # answered from the pre-fetched notebook excerpts with citations
    wrong = sorted({t for t in called if t in MUTATING_TERMINAL and t not in expected})
    false_trigger = (must_not and bool(called)) or (no_mutate and bool(wrong))
    return {
        "skill_ok": skill_ok, "must_call": must_call, "must_not": must_not, "hit": hit,
        "no_mutate": no_mutate, "false_trigger": false_trigger,
        "called_any": bool(called), "wrong": wrong,
        "n_calls": len(result["calls"]),
        "mistakes": sum(1 for c in result["calls"] if c["code"] in MISTAKE_CODES),
        "failed": result["status"] == "failed" or bool(result["exception"]),
        "fallback": "无法安全归类" in (result.get("reply_full") or result["reply"]),
    }


def _report(label: str, cases: list[dict], results: list[dict]) -> tuple[str, dict]:
    by_id = {c["id"]: c for c in cases}
    scored = [(r, _score(by_id[r["id"]], r)) for r in results]
    n = len(scored)
    must = [s for _, s in scored if s["must_call"]]
    must_not = [s for _, s in scored if s["must_not"]]
    tp = sum(s["hit"] for s in must)
    fp = sum(s["called_any"] for s in must_not)
    total_calls = sum(s["n_calls"] for _, s in scored)
    metrics = {
        "cases": n,
        "skill_accuracy": sum(s["skill_ok"] for _, s in scored) / n,
        "tool_recall": tp / len(must) if must else 1.0,
        "tool_precision": tp / (tp + fp) if tp + fp else 1.0,
        "no_tool_respected": 1 - fp / len(must_not) if must_not else 1.0,
        # should-not-trigger cases (no_tool: any tool; no_mutate: a mutating tool) that triggered
        "false_trigger_rate": (
            sum(s["false_trigger"] for _, s in scored if s["must_not"] or s["no_mutate"])
            / max(1, sum(1 for _, s in scored if s["must_not"] or s["no_mutate"]))
        ),
        "wrong_tool_rate": sum(bool(s["wrong"]) for _, s in scored) / n,
        "avg_calls_per_turn": total_calls / n,
        "mistake_rate": sum(s["mistakes"] for _, s in scored) / total_calls if total_calls else 0.0,
        "failed_turns": sum(s["failed"] for _, s in scored),
        "fallback_replies": sum(s["fallback"] for _, s in scored),
    }
    lines = [f"# Agent tool-calling eval — {label}", "",
             f"Run {time.strftime('%Y-%m-%d %H:%M')} (UTC+8), {n} cases, real model.", "",
             "| metric | value |", "|---|---|"]
    for key, value in metrics.items():
        lines.append(f"| {key} | {value:.1%} |" if isinstance(value, float) and key not in {"avg_calls_per_turn"} else f"| {key} | {value:.2f} |" if isinstance(value, float) else f"| {key} | {value} |")
    per_cat = defaultdict(list)
    for r, s in scored:
        per_cat[r["cat"]].append(s)
    lines += ["", "| category | n | skill ok | tool hit (must-call) | wrong tool |", "|---|---|---|---|---|"]
    for cat, items in sorted(per_cat.items()):
        mc = [s for s in items if s["must_call"]]
        lines.append(f"| {cat} | {len(items)} | {sum(s['skill_ok'] for s in items)}/{len(items)} | "
                     f"{sum(s['hit'] for s in mc)}/{len(mc)} | {sum(bool(s['wrong']) for s in items)} |")
    lines += ["", "## Misses", "", "| id | msg | expected skill | got | calls | problem |", "|---|---|---|---|---|---|"]
    for r, s in scored:
        case = by_id[r["id"]]
        problems = []
        if not s["skill_ok"]: problems.append("skill")
        if s["must_call"] and not s["hit"]: problems.append("no expected tool")
        if s["must_not"] and s["called_any"]: problems.append("called a tool")
        if s["no_mutate"] and s["wrong"]: problems.append("mutated")
        if s["wrong"]: problems.append("wrong: " + ",".join(s["wrong"]))
        if s["failed"]: problems.append(f"failed {r['error_code'] or r['exception']}")
        if s["mistakes"]: problems.append(f"{s['mistakes']} refusals")
        if s["fallback"]: problems.append("fallback reply")
        if problems:
            calls = " → ".join(f"{c['tool'].split('.')[-1]}{'×' + c['code'] if c['code'] else ''}" for c in r["calls"]) or "—"
            lines.append(f"| {r['id']} | {r['msg'][:28]} | {case.get('skill')} | {r['skill']} | {calls} | {'; '.join(problems)} |")
    return "\n".join(lines) + "\n", metrics


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="/workspace/MO-p5/runtime/mo.db")
    ap.add_argument("--label", default="run")
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--timeout", type=float, default=300)
    ap.add_argument("--rescore", help="re-score a saved results .json with the current cases")
    args = ap.parse_args()
    if args.rescore:
        cases = yaml.safe_load((HERE / "agent_routing_cases.yaml").read_text())["cases"]
        results = json.loads(Path(args.rescore).read_text())["results"]
        md, metrics = _report(args.label, cases, results)
        Path(args.out).write_text(md)
        print(md)
        return
    work = Path(f"/tmp/mo_eval/{args.label}")
    db = _copy_db(args.db, work)
    os.environ["DATABASE_URL"] = f"sqlite:///{db}"
    os.environ.setdefault("RUNTIME_DIR", str(work))
    from mo_api.storage.db import get_engine

    engine = get_engine()
    cases = yaml.safe_load((HERE / "agent_routing_cases.yaml").read_text())["cases"]
    if args.only:
        cases = [c for c in cases if c["id"] in args.only or c["cat"] in args.only]
    guided = [c for c in cases if c["fixture"] == "guided"]
    # isolated: may change the shared task's state (e.g. a medium-risk replan runs without a
    # card), so it runs after everything else.
    isolated = [c for c in cases if c.get("isolated") and c["fixture"] != "guided"]
    rest = [c for c in cases if c["fixture"] != "guided" and not c.get("isolated")]
    guided_nb: dict = {}
    sem = asyncio.Semaphore(args.concurrency)

    async def one(case):
        async with sem:
            result = await _run_case(engine, db, case, guided_nb, args.timeout)
            print(json.dumps({k: result[k] for k in ("id", "skill", "status")} | {"calls": [c["tool"] for c in result["calls"]]}, ensure_ascii=False), flush=True)
            return result

    async def guided_chain():
        out = []
        for case in guided:
            out.append(await one(case))
        return out

    results = [*(await asyncio.gather(*(one(c) for c in rest))), *(await guided_chain())]
    for case in isolated:
        results.append(await one(case))
    md, metrics = _report(args.label, cases, results)
    Path(args.out).write_text(md)
    Path(args.out).with_suffix(".json").write_text(json.dumps({"metrics": metrics, "results": results}, ensure_ascii=False, indent=1))
    print(md)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
