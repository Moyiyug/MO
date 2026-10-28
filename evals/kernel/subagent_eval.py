#!/usr/bin/env python3
"""Subagent completeness eval with real DeepSeek flash (small budget).

Criteria come from published work (URLs in docs/plans/2026-10-28-agent-kernel.md §10):
  - Anthropic multi-agent research system: parallel speedup, token multiple (~4x agent / ~15x
    multi-agent vs chat), result quality vs a single agent.
  - MAST (arXiv 2503.13657): automatable proxies for FM-1.3 step repetition, FM-1.5 unaware of
    termination, FM-3.2/3.3 no/incorrect verification (citation check), FM-2.4 withholding.
  - Kernel guarantees: context isolation, cancellation propagation, read-only enforcement.
Usage: apps/api/.venv/bin/python evals/kernel/subagent_eval.py --workspace /tmp/mo-ws/mo-kernel --papers /tmp/papers
"""
from __future__ import annotations

import argparse, asyncio, json, re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))

QUESTIONS = [  # gold facts read from the source by hand; checked case-insensitively
    ("SubagentManager 默认最多同时运行几个子智能体？", ["3"]),
    ("ApprovalBroker 等待用户回答的默认超时是多少秒，超时后返回什么结果？", ["300", "unavailable"]),
    ("没有可用沙箱后端时，configure_session 会把会话降级成什么模式？", ["read-only"]),
    ("内核会话日志默认目录由哪个环境变量配置？", ["MO_KERNEL_SESSION_DIR"]),
    ("bash 工具（BASH_TOOL）的 timeout_s 是多少秒？", ["1900"]),
    ("PermissionTable 对 effect 为 network 的工具默认决策是什么？", ["ask"]),
    ("FLASH_PRICES 里峰时缓存命中价格是每百万 token 多少美元？", ["0.006"]),
]
PAPERS = {  # gold copied from the PDF text (pdftotext) by hand
    "2503.13657": {"metrics": ["number_of_failure_modes", "number_of_failure_categories", "inter_annotator_kappa"],
                   "gold": {"number_of_failure_modes": "14", "number_of_failure_categories": "3",
                            "inter_annotator_kappa": "0.88"}},
    "2503.01935": {"metrics": ["best_average_task_score_model", "cognitive_planning_milestone_gain"],
                   "gold": {"best_average_task_score_model": "gpt-4o-mini", "cognitive_planning_milestone_gain": "3%"}},
}


def hits(text: str, gold: list[str]) -> float:
    t = (text or "").lower()
    return sum(g.lower() in t for g in gold) / len(gold)


def citations_ok(text: str, ws: Path) -> tuple[int, int]:
    """FM-3.3 proxy: cited `path:line` must exist and the line must be within the file."""
    good = total = 0
    for path, line in re.findall(r"([\w./-]+\.py):(\d+)", text or ""):
        total += 1
        p = (ws / path) if (ws / path).exists() else next(iter(ws.rglob(Path(path).name)), None)
        if p and p.exists() and int(line) <= len(p.read_text(errors="ignore").splitlines()):
            good += 1
    return good, total


def repeated_calls(events: list) -> int:
    """FM-1.3 proxy: identical consecutive tool calls within one session."""
    last, rep = {}, 0
    for e in events:
        if e.type == "assistant/message":
            for c in e.payload["message"].get("tool_calls") or []:
                key = (c["name"], json.dumps(c["arguments"], sort_keys=True))
                if last.get(e.session_id) == key:
                    rep += 1
                last[e.session_id] = key
    return rep


async def main() -> int:
    from mo_api.adapters.model_gateway.gateway import get_model_gateway
    from mo_api.adapters.paper_research.paperqa_adapter import unsupported_numbers
    from mo_api.kernel.control import TurnControl
    from mo_api.kernel.hooks import HookBus
    from mo_api.kernel.limits import Limits, estimate_cost
    from mo_api.kernel.loop import AgentLoop
    from mo_api.kernel.provider import GatewayProvider
    from mo_api.kernel.session.model import AgentSession
    from mo_api.kernel.subagents import SubagentManager, SubagentSpec
    from mo_api.kernel.subagents.users import REPO_TOOLS, extract_paper_metrics, repo_research
    from mo_api.kernel.tools.builtin.bash import BASH_TOOL
    from mo_api.kernel.tools.registry import ToolSet
    from mo_api.kernel.tools.schema import ToolError

    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--papers", required=True)
    ap.add_argument("--budget-usd", type=float, default=0.6)
    a = ap.parse_args()
    ws = Path(a.workspace).resolve()
    provider = GatewayProvider(get_model_gateway())
    out: dict = {}

    def mk(bus, control=None, n=3):
        parent = AgentSession(system_prompt="parent", toolset=ToolSet.of(REPO_TOOLS), workspace=str(ws))
        return SubagentManager(parent, provider, hooks=bus, parent_control=control, max_concurrent=n)

    # 1. single agent, all questions in one context (baseline)
    bus = HookBus(); ev = []; bus.on("*", ev.append)
    single = AgentSession(system_prompt="You answer questions about the repository in the workspace. Cite file:line.",
                          toolset=ToolSet.of(REPO_TOOLS), workspace=str(ws))
    t0 = time.monotonic()
    r = await AgentLoop(provider, single, hooks=bus, limits=Limits(max_steps=40, max_cost_usd=0.1)).run(
        "依次回答：\n" + "\n".join(f"{i+1}. {q}" for i, (q, _) in enumerate(QUESTIONS)))
    out["single"] = {"seconds": round(time.monotonic() - t0, 1), "stop": r.stop, "steps": r.steps,
                     "tokens": r.usage.prompt_tokens + r.usage.completion_tokens, "cost_usd": estimate_cost(r.usage),
                     "quality": sum(hits(r.text, g) for _, g in QUESTIONS) / len(QUESTIONS),
                     "citations_ok": citations_ok(r.text, ws), "repeated_calls": repeated_calls(ev)}

    # 2. parallel subagents (spawn, isolated contexts)
    bus = HookBus(); ev = []; bus.on("*", ev.append)
    seen: list = []
    class Spy:
        async def complete(self, messages, tools, **kw):
            seen.append(messages); return await provider.complete(messages, tools, **kw)
    mgr = mk(bus); mgr.provider = Spy()
    t0 = time.monotonic()
    res = await repo_research(mgr, [q for q, _ in QUESTIONS], limits=Limits(max_steps=10, max_cost_usd=0.03))
    secs = time.monotonic() - t0
    texts = [v["text"] or "" for v in res.values()]
    leaks = sum(1 for msgs in seen for i, (q, _) in enumerate(QUESTIONS)
                if not any(q in str(m.get("content")) for m in msgs if m["role"] == "user")
                and any(q in str(m.get("content")) for m in msgs))
    out["multi"] = {"seconds": round(secs, 1), "peak_concurrency": mgr.peak_running,
                    "stops": [v["stop"] for v in res.values()], "steps": [v["steps"] for v in res.values()],
                    "tokens": sum(v["usage"]["prompt"] + v["usage"]["completion"] for v in res.values()),
                    "cost_usd": sum(v["cost_usd"] for v in res.values()),
                    "quality": sum(hits(t, g) for t, (_, g) in zip(texts, QUESTIONS)) / len(QUESTIONS),
                    "citations_ok": [citations_ok(t, ws) for t in texts], "repeated_calls": repeated_calls(ev),
                    "isolation_leaks": leaks,
                    "terminated_by_limit": sum(1 for v in res.values() if v["stop"].startswith("limit"))}
    out["ratios"] = {"speedup": round(out["single"]["seconds"] / max(0.1, secs), 2),
                     "token_multiple": round(out["multi"]["tokens"] / max(1, out["single"]["tokens"]), 2)}

    # 3. cancellation propagation: cancel the parent 3 s in
    bus = HookBus(); ctl = TurnControl(); mgr = mk(bus, ctl)
    specs = [SubagentSpec(f"c{i}", f"Read every .py file in the workspace one by one and summarize each. ({i})",
                          tools=REPO_TOOLS, limits=Limits(max_steps=30, max_cost_usd=0.03)) for i in range(3)]
    task = asyncio.ensure_future(mgr.run_all(specs))
    await asyncio.sleep(3); t0 = time.monotonic(); ctl.token.cancel("user")
    cres = await task
    out["cancel"] = {"stops": [r.stop for r in cres], "seconds_to_stop": round(time.monotonic() - t0, 2),
                     "cost_usd": sum(r.cost_usd for r in cres)}

    # 4. read-only enforcement (no model call)
    try:
        mk(HookBus()).spawn(SubagentSpec("w", "x", tools=(BASH_TOOL,)))
        out["read_only_enforced"] = False
    except ToolError as e:
        out["read_only_enforced"] = e.code == "SUBAGENT_READ_ONLY"

    # 5. paper metrics on real arXiv PDFs (pdftotext), grounded against the paper text
    out["papers"] = {}
    for pid, spec in PAPERS.items():
        text = (Path(a.papers) / f"{pid}.txt").read_text(errors="ignore")[:60000]
        mgr = mk(HookBus())
        t0 = time.monotonic()
        r = (await extract_paper_metrics(mgr, {pid: text}, spec["metrics"],
                                         limits=Limits(max_steps=8, max_cost_usd=0.03)))[pid]
        vals = r["metrics"]
        correct = {k: (str(vals.get(k) or "").lower().find(v.lower()) >= 0) for k, v in spec["gold"].items()}
        out["papers"][pid] = {"seconds": round(time.monotonic() - t0, 1), "parsed": r["parsed"], "values": vals,
                              "correct": correct, "accuracy": sum(correct.values()) / len(correct),
                              "ungrounded_numbers": unsupported_numbers(json.dumps(vals, ensure_ascii=False), [text]),
                              "cost_usd": r["cost_usd"]}

    total = out["single"]["cost_usd"] + out["multi"]["cost_usd"] + out["cancel"]["cost_usd"] + \
        sum(p["cost_usd"] for p in out["papers"].values())
    out["spent_usd"] = round(total, 4); out["spent_cny"] = round(total * 7.2, 3)
    d = Path(__file__).parent / "runs" / ("subagents-" + time.strftime("%Y%m%d-%H%M%S"))
    d.mkdir(parents=True, exist_ok=True)
    (d / "summary.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str)); print("written", d)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
