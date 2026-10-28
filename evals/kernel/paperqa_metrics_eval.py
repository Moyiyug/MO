"""Paper metric extraction: plain paper.read vs the real PaperQA pipeline (paper.search) on real PDFs.

Usage: apps/api/.venv/bin/python evals/kernel/paperqa_metrics_eval.py --papers /tmp/papers
PaperQA's own LLM/embedding calls go through litellm and are not in the child's cost_usd;
they are reported from the cache-telemetry call sites when available.
"""
import argparse, asyncio, json, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))
sys.path.insert(0, str(Path(__file__).parent))
from subagent_eval import PAPERS  # noqa: E402


async def main() -> int:
    from mo_api.adapters.model_gateway.gateway import get_model_gateway
    from mo_api.adapters.paper_research.paperqa_adapter import PaperDoc, PaperQAAdapter
    from mo_api.kernel.hooks import HookBus
    from mo_api.kernel.limits import Limits
    from mo_api.kernel.provider import GatewayProvider
    from mo_api.kernel.session.model import AgentSession
    from mo_api.kernel.subagents import SubagentManager
    from mo_api.kernel.subagents.users import REPO_TOOLS, extract_paper_metrics
    from mo_api.kernel.tools.registry import ToolSet

    ap = argparse.ArgumentParser(); ap.add_argument("--papers", required=True); a = ap.parse_args()
    gw = get_model_gateway(); provider = GatewayProvider(gw); qa = PaperQAAdapter(model_gateway=gw)
    out: dict = {"embedding": None, "runs": {}}
    for pid, spec in PAPERS.items():
        for mode in ("read", "paperqa"):
            parent = AgentSession(system_prompt="parent", toolset=ToolSet.of(REPO_TOOLS), workspace=None)
            bus = HookBus(); ev = []; bus.on("*", ev.append)
            mgr = SubagentManager(parent, provider, hooks=bus)
            if mode == "read":
                paper = (Path(a.papers) / f"{pid}.txt").read_text(errors="ignore")[:60000]
            else:
                paper = PaperDoc(path=str(Path(a.papers) / f"{pid}.pdf"), docname=pid, citation=f"arXiv:{pid}",
                                 source_url=f"https://arxiv.org/abs/{pid}", kind="pdf")
            t0 = time.monotonic()
            r = (await extract_paper_metrics(mgr, {pid: paper}, spec["metrics"], retrieval=qa if mode == "paperqa" else None,
                                             task_id=f"kernel-eval-{pid}", limits=Limits(max_steps=12, max_cost_usd=0.05)))[pid]
            vals = r["metrics"]
            correct = {k: str(vals.get(k) or "").lower().find(v.lower()) >= 0 for k, v in spec["gold"].items()}
            tools = [e.payload.get("tool") for e in ev if e.type == "tool/before"]
            out["runs"][f"{pid}/{mode}"] = {"seconds": round(time.monotonic() - t0, 1), "values": vals,
                                           "accuracy": sum(correct.values()) / len(correct), "correct": correct,
                                           "unverified": r["unverified"], "stop": r["stop"], "child_cost_usd": r["cost_usd"],
                                           "tool_calls": [t for t in tools if t], "evidence_chunks": r.get("evidence_chunks")}
            print(pid, mode, json.dumps(out["runs"][f"{pid}/{mode}"], ensure_ascii=False, default=str), flush=True)
    out["embedding"] = qa.last_embedding_name
    d = Path(__file__).parent / "runs" / ("paperqa-" + time.strftime("%Y%m%d-%H%M%S")); d.mkdir(parents=True, exist_ok=True)
    (d / "summary.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str)); print("written", d)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
