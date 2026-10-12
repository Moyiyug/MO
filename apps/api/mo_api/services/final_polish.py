"""Bounded final polish pass (2026-10-12).

STORM's polishing stage (lead + dedupe) and OpenScholar's self-feedback edit a finished
draft as a whole; we keep that idea but bound it: ONE model call rewrites how each existing
sentence reads (flow, transitions, plain wording) and the server accepts a rewrite only when
it keeps every number, Latin-script name/term and 「」 term of the original, and its length
stays within bounds. Facts, sentence count, order and citations (stored outside the text)
never change; any failing sentence keeps its original wording.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence

from pydantic import BaseModel, Field, model_validator

MAX_ITEMS = 90
_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9_+\-./]*")
_QUOTED = re.compile(r"「[^」]*」")
_END = ("。", "！", "？", "：", ".", "!", "?", "；")


class PolishItem(BaseModel):
    index: int = Field(ge=0)
    text: str = ""


class FinalPolishResponse(BaseModel):
    items: list[PolishItem] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _lenient(cls, data):
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            data = dict(data)
            data["items"] = [
                item for item in data["items"]
                if isinstance(item, dict) and isinstance(item.get("index"), int) and isinstance(item.get("text"), str)
            ][:MAX_ITEMS]
        return data


def _norm_num(n: str) -> str:
    return n.replace(",", "")


def preserves_facts(original: str, rewritten: str) -> bool:
    """Deterministic guard: same numbers (multiset), same Latin names/terms, same 「」 terms."""
    new = rewritten.strip()
    if not new or "\n" in new or not new.endswith(_END):
        return False
    if not 0.5 <= len(new) / max(len(original), 1) <= 1.8:
        return False
    if Counter(map(_norm_num, _NUM.findall(original))) != Counter(map(_norm_num, _NUM.findall(new))):
        return False
    latin = lambda text: {w.lower().rstrip(".") for w in _LATIN.findall(text)}  # noqa: E731
    if latin(original) != latin(new):
        return False
    return set(_QUOTED.findall(original)) == set(_QUOTED.findall(new))


def polish_targets(docs: Mapping[str, object], order: Sequence[str], titles: Mapping[str, str],
                   skip_fields: set) -> list[tuple[str, object]]:
    """(section_key, Sentence) in reading order; titles and table-ish lines are skipped."""
    out: list[tuple[str, object]] = []
    for key in order:
        doc = docs.get(key)
        if doc is None:
            continue
        for block in doc.blocks:
            if block.field in skip_fields:
                continue
            for sentence in block.sentences:
                text = sentence.text.strip()
                if len(text) < 8 or "|" in text:
                    continue
                out.append((key, sentence))
    return out[:MAX_ITEMS]


def polish_payload(targets: Sequence[tuple[str, object]], titles: Mapping[str, str], language: str) -> dict:
    return {
        "language": language,
        "sentences": [
            {"index": i, "chapter": titles.get(key, key), "text": sentence.text}
            for i, (key, sentence) in enumerate(targets)
        ],
    }


def apply_polish(targets: Sequence[tuple[str, object]], response: FinalPolishResponse | None
                 ) -> tuple[list[tuple[str, str, str]], int]:
    """Apply accepted rewrites in place. Returns ([(section, old, new)], rejected_count)."""
    if response is None:
        return [], 0
    changed: list[tuple[str, str, str]] = []
    rejected = 0
    seen: set[int] = set()
    for item in response.items:
        if item.index in seen or item.index >= len(targets):
            continue
        seen.add(item.index)
        key, sentence = targets[item.index]
        new = item.text.strip()
        if new == sentence.text.strip():
            continue
        if not preserves_facts(sentence.text, new):
            rejected += 1
            continue
        changed.append((key, sentence.text, new))
        sentence.text = new
    return changed, rejected
