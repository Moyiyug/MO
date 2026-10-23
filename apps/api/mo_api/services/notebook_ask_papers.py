"""``source_read.ask_papers``: PaperQA deep read over the notebook's own paper chunks.

When the page-chunk excerpts in the prompt / ``search_sources`` are not enough for a paper question
(a mechanism spread over a section, a number in a table), the agent calls this tool:

1. **Section tree first.** One FAST call picks ≤4 nodes from the papers' section trees
   (``meta.tree``, the same tree ``MO_PAPER_TREE`` uses); the sections of the top hybrid hits are
   added so a bad pick cannot hide the obvious passage. Figure captions / tables on those pages join.
2. **PaperQA inside the chosen sections.** Adjacent chunks are merged into ~2.7k-char passages and
   loaded into an in-memory PaperQA ``Docs`` (one doc per source, ``S#``). PaperQA's gather-evidence
   step scores every passage (FAST model, JSON summary + verbatim quote); passages scoring < 4 are
   dropped; the THINKING model writes the cited answer.
3. **Mapped back to S ordinals.** Each kept passage is cited by the chunk that contains its quote
   (``S3.14``, page and heading), so the answer's citations validate like ``search_sources`` refs.
4. **Bounded.** 60 s wall clock and an estimated-cost cap (passages trimmed to fit, actual cost from
   PaperQA's session); on timeout/error/over-budget it returns the page-retrieval hits instead.
   Every call appends one line of telemetry to ``<runtime_dir>/ask_papers.jsonl``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

from . import notebook_paper as npp

logger = logging.getLogger(__name__)

TIMEOUT_S = float(os.environ.get("MO_ASK_PAPERS_TIMEOUT_S", "60"))
MAX_COST_USD = float(os.environ.get("MO_ASK_PAPERS_MAX_COST_USD", "0.05"))
SCORE_CUTOFF = 4
PASSAGE_CHARS = 2700
MAX_PASSAGES = 14
# DeepSeek list prices (USD / token), same table as the PaperQA adapter
_FAST_IN, _FAST_OUT, _PRO_IN, _PRO_OUT = 1.4e-7, 2.8e-7, 4.35e-7, 8.7e-7


def estimate_cost(passages: list[dict[str, Any]]) -> float:
    """Upper-bound estimate: one FAST summary per passage + one THINKING answer."""
    per = sum((len(p["text"]) / 3.0 + 700) * _FAST_IN + 350 * _FAST_OUT for p in passages)
    answer = (len(passages) * 250 + 1200) * _PRO_IN + 1500 * _PRO_OUT
    return per + answer


def _telemetry(row: dict[str, Any]) -> None:
    try:
        from ..config import get_settings

        path = Path(get_settings().runtime_dir) / "ask_papers.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 - telemetry never breaks the tool
        pass
    logger.info("ASK_PAPERS %s", json.dumps({k: row.get(k) for k in ("status", "sections", "passages", "kept", "cost_usd", "ms")}))


def paper_rows(service, notebook_id: str) -> list[Any]:
    return [r for r in service._source_rows(notebook_id)
            if r.kind == "paper" and r.enabled and r.status == "ready" and not (r.meta or {}).get("abstract_only")]


async def pick_sections(question: str, papers: list[tuple[int, str, list[dict[str, Any]]]], *, gateway=None) -> list[str]:
    valid = {f"{o}:{n['id']}" for o, _t, tree in papers for n in tree}
    if not valid:
        return []
    if gateway is None:
        from ..adapters.model_gateway.gateway import get_model_gateway

        gateway = get_model_gateway()
    raw = await gateway.complete_recipe("notebook.papertree", npp.tree_messages(npp.tree_outline(papers), question))
    return npp.parse_tree_pick(raw if isinstance(raw, str) else getattr(raw, "text", ""), valid)


def candidate_chunks(service, notebook_id: str, question: str, picks: list[str], rows: list[Any]) -> tuple[list[Any], list[str]]:
    """Chunks of the picked sections ∪ sections of the top hybrid hits, plus figures/tables on those pages."""
    by_ordinal = {r.ordinal: r for r in rows}
    chunks = [c for c, s in service.enabled_chunks(notebook_id) if s.id in {r.id for r in rows}]
    by_ref = {f"S{by_ordinal_of(c, rows).ordinal}.{c.chunk_index + 1}": c for c in chunks}
    chosen: list[tuple[int, dict[str, Any]]] = []
    for key in picks:
        o, nid = key.split(":", 1)
        row = by_ordinal.get(int(o))
        node = next((n for n in (row.meta or {}).get("tree") or [] if n["id"] == nid), None) if row else None
        if node:
            chosen.append((row.ordinal, node))
    sections = [f"{o}:{n['id']} {n['title']}" for o, n in chosen]
    # sections of the top hybrid paper hits (a wrong pick cannot hide the obvious passage)
    rank = npp.hybrid_rank(question, chunks, {r.id: r for r in rows}, limit=8)
    for i in rank[:4]:
        c = chunks[i]
        row = by_ordinal_of(c, rows)
        ref = c.chunk_index + 1
        node = next((n for n in (row.meta or {}).get("tree") or [] if n["chunks"][0] <= ref <= n["chunks"][1]), None)
        if node and (row.ordinal, node) not in chosen and len(chosen) < 6:
            chosen.append((row.ordinal, node))
            sections.append(f"{row.ordinal}:{node['id']} {node['title']} (hybrid)")
    picked: list[Any] = []
    for ordinal, node in chosen:
        lo, hi = node["chunks"]
        pages = set(range(node.get("page_start") or 0, (node.get("page_end") or 0) + 1))
        for ref, c in by_ref.items():
            o, k = ref[1:].split(".")
            if int(o) != ordinal or c in picked:
                continue
            sec = (c.meta or {}).get("section")
            if (sec == "paper_text" and lo <= int(k) <= hi) or (sec in {"paper_figure", "paper_table", "paper_algorithm"} and (c.meta or {}).get("page") in pages):
                picked.append(c)
    return picked, sections


def by_ordinal_of(chunk, rows):
    return next(r for r in rows if r.id == chunk.source_id)


def passages(chunks: list[Any], rows: list[Any]) -> list[dict[str, Any]]:
    """Merge adjacent body chunks of one section into ~2.7k-char passages; figures/tables stay alone."""
    out: list[dict[str, Any]] = []
    for c in sorted(chunks, key=lambda c: (by_ordinal_of(c, rows).ordinal, c.chunk_index)):
        row = by_ordinal_of(c, rows)
        meta = c.meta or {}
        ref = f"S{row.ordinal}.{c.chunk_index + 1}"
        last = out[-1] if out else None
        if (last and last["ordinal"] == row.ordinal and meta.get("section") == "paper_text" and last["section"] == "paper_text"
                and last["heading"] == meta.get("heading") and last["last_index"] == c.chunk_index - 1
                and len(last["text"]) + len(c.text) <= PASSAGE_CHARS):
            last["text"] += "\n" + c.text
            last["parts"].append({"ref": ref, "text": c.text, "page": meta.get("page"), "id": c.id, "source_id": c.source_id, "index": c.chunk_index})
            last["last_index"] = c.chunk_index
            continue
        out.append({"ordinal": row.ordinal, "title": row.title, "section": meta.get("section"), "heading": meta.get("heading"),
                    "text": c.text, "last_index": c.chunk_index,
                    "parts": [{"ref": ref, "text": c.text, "page": meta.get("page"), "id": c.id, "source_id": c.source_id, "index": c.chunk_index}]})
    for p in out:
        p["name"] = p["parts"][0]["ref"]
    return out


def rank_passages(question: str, items: list[dict[str, Any]]) -> list[int]:
    """Passage order for trimming: cross-lingual e5 similarity (best part), lexical as fallback.

    A Chinese question against English passages has almost no lexical overlap, so the trim must be
    semantic or it drops the passage that answers (HNSW Algorithm 4 for the heuristic question)."""
    q = npp.embed_query(question)
    sims: list[tuple[float, int]] = []
    if q is not None:
        for i, p in enumerate(items):
            best = -1.0
            for part in p["parts"]:
                vecs = npp.source_vectors(part.get("source_id") or "")
                row = (part.get("index") or 0) - 1
                if vecs is not None and 0 <= row < len(vecs):
                    best = max(best, float(vecs[row] @ q))
            sims.append((best, i))
    if sims and any(v > -1 for v, _ in sims):
        return [i for _v, i in sorted(sims, key=lambda x: (-x[0], x[1]))]
    from .notebook_ingest import rank_chunks

    order = rank_chunks(question, [p["text"] for p in items], limit=len(items))
    return order + [i for i in range(len(items)) if i not in order]


def _part_for_quote(passage: dict[str, Any], quote: str) -> dict[str, Any]:
    from ..adapters.paper_research.paperqa_adapter import _norm

    q = _norm(quote or "")[:80]
    if q:
        for part in passage["parts"]:
            if q[:40] and q[:40] in _norm(part["text"]):
                return part
    return passage["parts"][0]


_NAME_GROUP = re.compile(r"[（(]\s*((?:S\d+\.\d+)(?:\s*[,，、;；]\s*S\d+\.\d+)*)\s*[)）]")


def bracket_citations(answer: str, remap: dict[str, str]) -> str:
    """``(S3.12, S3.14)`` -> ``[S3.12][S3.14]`` with passage names remapped to the quoting chunk."""
    def one(m: re.Match) -> str:
        refs = [remap.get(r.strip(), r.strip()) for r in re.split(r"[,，、;；]", m.group(1)) if r.strip()]
        return "".join(f"[{r}]" for r in dict.fromkeys(refs))
    return _NAME_GROUP.sub(one, answer or "")


async def run_paperqa(question: str, items: list[dict[str, Any]], *, adapter=None):
    from paperqa import Docs, Settings
    from paperqa.types import Doc, Text

    from ..adapters.model_gateway.cache_telemetry import call_site, install_litellm_callback
    from ..adapters.paper_research.paperqa_adapter import PaperQAAdapter, _register_deepseek_v4_models

    adapter = adapter or PaperQAAdapter()
    _register_deepseek_v4_models()
    settings = adapter._settings(Settings, embedding_name="sparse")
    settings.answer.evidence_k = len(items)
    settings.answer.evidence_relevance_score_cutoff = SCORE_CUTOFF
    settings.answer.answer_max_sources = 6
    settings.answer.evidence_retrieval = False  # score every passage of the chosen sections
    docs = Docs()
    by_doc: dict[int, list[dict[str, Any]]] = {}
    for p in items:
        by_doc.setdefault(p["ordinal"], []).append(p)
    embedding = settings.get_embedding_model()
    for ordinal, group in by_doc.items():
        doc = Doc(docname=f"S{ordinal}", dockey=f"S{ordinal}", citation=f"[S{ordinal}] {group[0]['title']}")
        texts = [Text(text=(f"[{p['heading']}, p.{p['parts'][0]['page']}]\n" if p['parts'][0]['page'] else "") + p["text"],
                      name=p["name"], doc=doc) for p in group]
        await docs.aadd_texts(texts, doc, settings=settings, embedding_model=embedding)
    install_litellm_callback()
    with call_site("notebook.ask_papers"):
        return await docs.aquery(question, settings=settings)


async def ask_papers(service, notebook_id: str, question: str, *, gateway=None, adapter=None,
                     timeout_s: float | None = None, max_cost_usd: float | None = None) -> dict[str, Any]:
    started = time.monotonic()
    timeout_s = TIMEOUT_S if timeout_s is None else timeout_s
    max_cost_usd = MAX_COST_USD if max_cost_usd is None else max_cost_usd
    rows = paper_rows(service, notebook_id)
    tele: dict[str, Any] = {"notebook": notebook_id, "question": question[:200]}

    def fallback(reason: str, **extra) -> dict[str, Any]:
        hits = [h for h in service.search(notebook_id, question, limit=6)]
        tele.update(status="fallback", reason=reason, ms=int((time.monotonic() - started) * 1000), **extra)
        _telemetry(tele)
        return {"status": "fallback", "reason": reason, "answer": "",
                "results": [{"ref": h["ref"], "source_title": h["source_title"], "location": h.get("location"), "text": h["text"][:900]} for h in hits],
                "evidence_ids": [h["evidence_id"] for h in hits], "cost_usd": extra.get("cost_usd", 0.0)}

    if not rows:
        return fallback("NO_FULLTEXT_PAPERS")
    papers = [(r.ordinal, r.title, (r.meta or {}).get("tree") or []) for r in rows]
    deadline = started + timeout_s
    try:
        picks = await asyncio.wait_for(pick_sections(question, papers, gateway=gateway), timeout=min(20.0, timeout_s))
    except Exception as exc:  # noqa: BLE001 - hybrid sections still apply
        picks = []
        tele["pick_error"] = type(exc).__name__
    chunks, sections = candidate_chunks(service, notebook_id, question, picks, rows)
    items = passages(chunks, rows)
    # cost cap: keep the passages that best match the question until the estimate fits
    if len(items) > MAX_PASSAGES or estimate_cost(items) > max_cost_usd:
        order = rank_passages(question, items)
        kept: list[dict[str, Any]] = []
        for i in order:
            if len(kept) >= MAX_PASSAGES or estimate_cost(kept + [items[i]]) > max_cost_usd:
                continue
            kept.append(items[i])
        items = kept
    tele.update(picks=picks, sections=sections, passages=len(items), est_cost_usd=round(estimate_cost(items), 5))
    if not items:
        return fallback("NO_PASSAGES")
    try:
        session = await asyncio.wait_for(run_paperqa(question, items, adapter=adapter), timeout=max(5.0, deadline - time.monotonic()))
    except asyncio.TimeoutError:
        return fallback("TIMEOUT", passages=len(items))
    except Exception as exc:  # noqa: BLE001
        return fallback(f"PAPERQA_ERROR:{type(exc).__name__}", passages=len(items))
    cost = float(getattr(session, "cost", 0.0) or 0.0)
    tele["scores"] = {str(getattr(getattr(c, "text", None), "name", "")): int(getattr(c, "score", 0) or 0)
                      for c in getattr(session, "contexts", []) or []}
    tele["passage_names"] = [p["name"] for p in items]
    by_name = {p["name"]: p for p in items}
    results, remap, evidence_ids = [], {}, []
    for ctx in sorted(getattr(session, "contexts", []) or [], key=lambda c: -int(getattr(c, "score", 0) or 0)):
        score = int(getattr(ctx, "score", 0) or 0)
        text_obj = getattr(ctx, "text", None)
        name = str(getattr(text_obj, "name", "") or "")
        p = by_name.get(name)
        if p is None or score < SCORE_CUTOFF:
            continue
        extras = getattr(ctx, "model_extra", None) or {}
        from ..adapters.paper_research.paperqa_adapter import strip_excerpt_preamble, verify_quote

        quote = verify_quote(str(extras.get("quote") or ""), p["text"]) or ""
        part = _part_for_quote(p, quote)
        remap[name] = part["ref"]
        from .notebook_service import CHUNK_EVIDENCE_PREFIX

        evidence_ids.append(CHUNK_EVIDENCE_PREFIX + part["id"])
        results.append({"ref": part["ref"], "source_title": p["title"], "score": score,
                        "location": {"page": part["page"], "heading": p["heading"], "kind": p["section"]},
                        "summary": strip_excerpt_preamble(str(getattr(ctx, "context", "") or ""))[:600],
                        "quote": quote[:400]})
    answer = str(getattr(session, "answer", "") or "")
    cannot = "i cannot answer" in answer.lower() or not answer.strip()
    from ..adapters.paper_research.paperqa_adapter import resolve_context_keys

    names = {str(getattr(c, "id", "")): str(getattr(getattr(c, "text", None), "name", "")) for c in getattr(session, "contexts", []) or []}
    answer = bracket_citations(resolve_context_keys(answer, names), remap)
    tele.update(status="ok" if not cannot else "cannot_answer", kept=len(results), cost_usd=round(cost, 5),
                over_budget=cost > max_cost_usd, ms=int((time.monotonic() - started) * 1000))
    _telemetry(tele)
    if cannot and not results:
        out = fallback("CANNOT_ANSWER", cost_usd=cost)
        return out
    return {"status": tele["status"], "answer": "" if cannot else answer, "sections": sections, "results": results,
            "evidence_ids": list(dict.fromkeys(evidence_ids)), "cost_usd": round(cost, 5), "ms": tele["ms"]}
