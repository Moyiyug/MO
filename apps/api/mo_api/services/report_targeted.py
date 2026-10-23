"""P2 targeted rewrite (OpenScholar-style self-feedback retrieval, 2026-10-23).

Per chapter the weakest 3-5 vague sentences (no number / name / code, or a filler phrase) are
the feedback items. Each one gets a targeted retrieval over the task's own evidence pool (code
evidence and paper evidence; the shared entry ``retrieve`` ranks lexical + multilingual-e5 with
RRF, the same recipe as notebook retrieval). ONE batched model call then replaces each sentence
with a concrete one drawn from a single retrieved excerpt, or deletes it. The server accepts a
replacement only when it is concrete and every number / Latin name comes from that excerpt or
the original sentence; the new sentence cites that excerpt's evidence row.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, Field, model_validator

from .final_polish import FILLER, is_concrete

MAX_PER_CHAPTER = 5
MIN_PER_CHAPTER = 3
MAX_ITEMS = 30
_NUM = re.compile(r"\d+(?:\.\d+)?")
_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9_+\-./]*[A-Za-z0-9]|[A-Za-z]")
_END = ("。", "！", "？", "；")


class TargetedItem(BaseModel):
    index: int = Field(ge=0)
    op: str = "delete"
    text: str = ""
    ref: str = ""


class TargetedRewriteResponse(BaseModel):
    items: list[TargetedItem] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _lenient(cls, data):
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            data = dict(data)
            data["items"] = [i for i in data["items"] if isinstance(i, dict) and isinstance(i.get("index"), int)][:MAX_ITEMS]
        return data


def _weakness(text: str, sentence: Any) -> tuple[int, int]:
    return (2 if FILLER.search(text) else 0) + (0 if getattr(sentence, "refs", None) else 1), -len(text)


def vague_sentences(docs: Mapping[str, Any], keys: Sequence[str], skip_fields: set | None = None
                    ) -> list[tuple[str, Any]]:
    """(chapter, Sentence): per chapter the weakest vague sentences, at most 5 (3 kept even if mild)."""
    out: list[tuple[str, Any]] = []
    for key in keys:
        doc = docs.get(key)
        if doc is None:
            continue
        found = []
        for block in doc.blocks:
            if skip_fields and block.field in skip_fields:
                continue
            for sentence in block.sentences:
                text = sentence.text.strip()
                if len(text) >= 8 and text.endswith(_END) and not is_concrete(text):
                    found.append(sentence)
        found.sort(key=lambda s: _weakness(s.text, s), reverse=True)
        out.extend((key, s) for s in found[:MAX_PER_CHAPTER])
    return out[:MAX_ITEMS]


def evidence_pool(catalogs: Mapping[str, Mapping[str, Mapping[str, object]]],
                  evidence_text: Mapping[str, str]) -> list[dict[str, Any]]:
    """Every catalog row with an excerpt, once per evidence id (code and paper evidence alike)."""
    pool: list[dict[str, Any]] = []
    seen: set[str] = set()
    for chapter, catalog in catalogs.items():
        for ref, row in catalog.items():
            ids = [e for e in list(row.get("evidence_ids") or []) if e in evidence_text]
            if not ids or ids[0] in seen or row.get("relationship") == "gap":
                continue
            seen.add(ids[0])
            pool.append({"chapter": chapter, "ref": ref, "row": dict(row), "text": str(evidence_text[ids[0]])[:600]})
    return pool


def retrieve(query: str, pool: Sequence[Mapping[str, Any]], *, k: int = 3, vectors=None) -> list[int]:
    """Shared targeted-retrieval entry: lexical ∪ multilingual-e5 (RRF). Indices into ``pool``."""
    from .notebook_ingest import rank_chunks

    texts = [p["text"] for p in pool]
    if not texts:
        return []
    score: dict[int, float] = {}
    for rank, index in enumerate(rank_chunks(query, texts, limit=min(len(texts), 20))):
        score[index] = score.get(index, 0.0) + 1.0 / (60 + rank)
    if vectors is not None:
        from . import notebook_paper as npp

        q = npp.embed_query(query)
        if q is not None:
            sims = vectors @ q
            for rank, index in enumerate(sims.argsort()[::-1][:20]):
                score[int(index)] = score.get(int(index), 0.0) + 1.0 / (60 + rank)
    # excerpts with numbers / names are the point of the exercise
    ranked = sorted(score, key=lambda i: (score[i] + (0.004 if _NUM.search(texts[i]) else 0)), reverse=True)
    return ranked[:k]


def pool_vectors(pool: Sequence[Mapping[str, Any]]):
    from . import notebook_paper as npp

    model = npp.embedder()
    if model is None or not pool:
        return None
    import numpy as np

    return np.asarray(model.embed_documents([p["text"] for p in pool]), dtype=np.float32)


def build_payload(items: Sequence[tuple[str, Any]], pool: Sequence[Mapping[str, Any]], titles: Mapping[str, str]
                  ) -> tuple[dict[str, Any], list[list[int]]]:
    vectors = pool_vectors(pool)
    picks: list[list[int]] = []
    rows = []
    for i, (key, sentence) in enumerate(items):
        hits = retrieve(sentence.text, pool, k=3, vectors=vectors)
        picks.append(hits)
        rows.append({
            "index": i, "chapter": titles.get(key, key), "text": sentence.text,
            "candidates": [{"ref": f"C{n + 1}", "excerpt": pool[h]["text"][:500]} for n, h in enumerate(hits)],
        })
    return {"language": "zh", "items": rows}, picks


def accept(original: str, new: str, excerpt: str) -> bool:
    new = new.strip()
    if not new or "\n" in new or not new.endswith(_END) or len(new) > 140 or not is_concrete(new):
        return False
    allowed_nums = set(_NUM.findall(excerpt)) | set(_NUM.findall(original))
    if any(n not in allowed_nums for n in _NUM.findall(new)):
        return False
    source = (excerpt + " " + original).lower()
    return all(t.lower() in source for t in _LATIN.findall(new) if len(t) > 1)


def apply(items: Sequence[tuple[str, Any]], picks: Sequence[Sequence[int]], pool: Sequence[Mapping[str, Any]],
          response: TargetedRewriteResponse | None, docs: Mapping[str, Any],
          catalogs: dict[str, dict[str, dict[str, object]]]) -> dict[str, int]:
    """Replace / delete in place. A replacement cites the excerpt's row (copied into the chapter catalog)."""
    from .final_polish import _block_of

    stats = {"items": len(items), "replaced": 0, "deleted": 0, "rejected": 0}
    replaced: list[tuple[str, str, str]] = []
    stats["_replaced"] = replaced  # (section, old, new): the caller re-traces these as model-written
    if response is None:
        return stats
    done: set[int] = set()
    for item in response.items:
        if item.index in done or item.index >= len(items):
            continue
        done.add(item.index)
        key, sentence = items[item.index]
        block = _block_of(docs, sentence)
        if block is None:
            continue
        if (item.op or "").lower() == "replace":
            m = re.fullmatch(r"C(\d)", (item.ref or "").strip())
            hits = picks[item.index]
            if not m or not (0 < int(m.group(1)) <= len(hits)):
                stats["rejected"] += 1
                continue
            hit = pool[hits[int(m.group(1)) - 1]]
            if not accept(sentence.text, item.text, hit["text"]):
                stats["rejected"] += 1
                continue
            catalog = catalogs[key]
            ref = next((r for r, row in catalog.items() if row.get("evidence_ids") == hit["row"].get("evidence_ids")), None)
            if ref is None:
                ref = f"E{len(catalog) + 1}"
                catalog[ref] = dict(hit["row"])
            replaced.append((key, sentence.text, item.text.strip()))
            sentence.text, sentence.refs, sentence.teaching = item.text.strip(), [ref], False
            stats["replaced"] += 1
        else:
            if len(block.sentences) <= 1:
                stats["rejected"] += 1
                continue
            block.sentences[:] = [s for s in block.sentences if s is not sentence]
            stats["deleted"] += 1
    return stats
