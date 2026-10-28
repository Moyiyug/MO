"""First users of subagents: repository research and PaperQA-style metric extraction."""

from __future__ import annotations

import json
from typing import Any, Mapping, Sequence

from pydantic import BaseModel

from ..limits import Limits
from ..tools.builtin.files import GLOB_TOOL, GREP_TOOL, READ_TOOL
from ..tools.schema import ToolContext, ToolError, ToolSpec
from .manager import SubagentManager, SubagentSpec

REPO_TOOLS = (READ_TOOL, GREP_TOOL, GLOB_TOOL)


async def repo_research(manager: SubagentManager, questions: Sequence[str], *,
                        limits: Limits | None = None) -> dict[str, dict[str, Any]]:
    """One read-only child per question over the parent's workspace (read/grep/glob)."""
    specs = [SubagentSpec(f"repo-q{i + 1}", (
        "Answer this question about the repository in the workspace. Cite file paths and "
        f"line numbers you actually read.\n\nQuestion: {q}"), tools=REPO_TOOLS,
        limits=limits or Limits(max_steps=10, max_cost_usd=0.02)) for i, q in enumerate(questions)]
    results = await manager.run_all(specs)
    return {q: r.to_dict() for q, r in zip(questions, results)}


class PaperReadArgs(BaseModel):
    offset: int = 0
    limit: int = 6000


def paper_reader(text: str) -> ToolSpec:
    async def handler(ctx: ToolContext, args: PaperReadArgs) -> dict[str, Any]:
        if args.offset < 0 or args.offset > len(text):
            raise ToolError("BAD_OFFSET", f"offset must be within 0..{len(text)}")
        chunk = text[args.offset: args.offset + max(1, min(args.limit, 12000))]
        return {"offset": args.offset, "total": len(text), "text": chunk}
    return ToolSpec("paper.read", "Read a slice of the assigned paper's text.", PaperReadArgs, handler, "read")


async def extract_paper_metrics(manager: SubagentManager, papers: Mapping[str, str],
                                metrics: Sequence[str], *, limits: Limits | None = None
                                ) -> dict[str, dict[str, Any]]:
    """One child per paper; each returns ``{metric: value|null}``. Missing metrics stay null."""
    keys = tuple(metrics)
    specs = [SubagentSpec(f"paper:{name}", (
        f"Extract these metrics from the paper '{name}': {', '.join(keys)}. Read it with paper.read. "
        "Reply with one JSON object whose keys are exactly the metric names; use null when the "
        "paper does not report a metric. Values must be copied from the paper text, with units."
        f"\nKeys: {json.dumps(list(keys))}"), tools=(paper_reader(text),), output_keys=keys,
        limits=limits or Limits(max_steps=8, max_cost_usd=0.02)) for name, text in papers.items()]
    results = await manager.run_all(specs)
    out = {}
    for name, r in zip(papers, results):
        out[name] = {"metrics": r.structured or {k: None for k in keys}, "parsed": r.structured is not None,
                     "stop": r.stop, "child_id": r.child_id, "cost_usd": r.cost_usd}
    return out
