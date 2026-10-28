"""First users of subagents: repository research and PaperQA-style metric extraction."""

from __future__ import annotations

import json
import re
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


class PaperSearchArgs(BaseModel):
    question: str


def paper_search(adapter: Any, doc: Any, *, task_id: str, log: list[str] | None = None) -> ToolSpec:
    """PaperQA retrieval over one paper: ranked evidence chunks with verified quotes."""
    async def handler(ctx: ToolContext, args: PaperSearchArgs) -> dict[str, Any]:
        try:
            ans = await adapter.query_papers([doc.path], args.question, task_id=task_id, papers=[doc])
        except Exception as exc:  # PaperResearchError and friends: model sees a recoverable error
            raise ToolError("PAPERQA_FAILED", str(exc)[:300],
                            resolution="Rephrase the question or fall back to paper.read") from exc
        if log is not None:
            log.extend(c.text for c in ans.contexts)
            log.extend(c.summary for c in ans.contexts)
        return {"answer": ans.answer, "cannot_answer": ans.cannot_answer,
                "unsupported_numbers": ans.unsupported_numbers,
                "evidence": [{"locator": c.locator, "quote": c.quote, "summary": c.summary[:600],
                              "measurement": c.measurement, "score": c.score} for c in ans.contexts[:6]]}
    return ToolSpec("paper.search", "Ask PaperQA a question about the assigned paper; returns evidence "
                    "chunks with verified quotes and locators.", PaperSearchArgs, handler, "read")


_NUM = re.compile(r"\d+(?:[.,]\d+)*")


def value_supported(value: Any, sources: Sequence[str]) -> bool:
    """Every number in an extracted value must appear in some evidence or paper text."""
    if value is None:
        return True
    nums = _NUM.findall(str(value))
    hay = " ".join(sources).replace(",", "")
    return all(n.replace(",", "") in hay for n in nums)


async def extract_paper_metrics(manager: SubagentManager, papers: Mapping[str, Any],
                                metrics: Sequence[str], *, limits: Limits | None = None,
                                retrieval: Any | None = None, task_id: str = "kernel-paper-metrics"
                                ) -> dict[str, dict[str, Any]]:
    """One child per paper; each returns ``{metric: value|null}``. Missing metrics stay null.

    ``papers`` maps a name to raw text or to a ``PaperDoc``. With ``retrieval`` (a PaperQAAdapter)
    each child gets ``paper.search`` backed by the real PaperQA pipeline; text papers also keep
    ``paper.read`` as a fallback. Values whose numbers no evidence contains are flagged unverified.
    """
    keys = tuple(metrics)
    specs, evidence = [], []
    for name, paper in papers.items():
        log: list[str] = []
        text = paper if isinstance(paper, str) else _read_text(paper)
        tools: list[ToolSpec] = []
        if retrieval is not None and not isinstance(paper, str):
            tools.append(paper_search(retrieval, paper, task_id=task_id, log=log))
        if text:
            tools.append(paper_reader(text))
            log.append(text)
        how = ("Use paper.search (PaperQA) first, one focused question per metric; use paper.read only to "
               "confirm." if len(tools) > 1 or tools[0].name == "paper.search" else "Read it with paper.read.")
        specs.append(SubagentSpec(f"paper:{name}", (
            f"Extract these metrics from the paper '{name}': {', '.join(keys)}. {how} "
            "Reply with one JSON object whose keys are exactly the metric names; use null when the "
            "paper does not report a metric. Values must be copied from the paper text, with units."
            f"\nKeys: {json.dumps(list(keys))}"), tools=tuple(tools), output_keys=keys,
            limits=limits or Limits(max_steps=10 if retrieval else 8, max_cost_usd=0.03)))
        evidence.append(log)
    results = await manager.run_all(specs)
    out = {}
    for name, r, log in zip(papers, results, evidence):
        got = r.structured or {k: None for k in keys}
        out[name] = {"metrics": got, "parsed": r.structured is not None,
                     "unverified": [k for k, v in got.items() if not value_supported(v, log)],
                     "stop": r.stop, "child_id": r.child_id, "cost_usd": r.cost_usd,
                     "evidence_chunks": len(log)}
    return out


def _read_text(doc: Any) -> str:
    if getattr(doc, "kind", "") != "text":
        return ""
    try:
        from pathlib import Path
        return Path(doc.path).read_text("utf-8")
    except OSError:
        return ""
