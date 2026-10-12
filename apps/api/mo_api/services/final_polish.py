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
                if len(text) < 8 or "|" in text or not text.endswith(_END):  # titles, table rows
                    continue
                out.append((key, sentence))
    return out[:MAX_ITEMS]


_CAVEAT = re.compile(r"静态推断|未经实测|尚未经过实测|满分一分|并未经过实测|推断值|还没有(?:经过)?实测|没有实测验证|不是跑出来")
_STIFF = re.compile(r"^(本章|这一章|MO 据此|MO 依据|按 MO|常见误区：|建议补做的验证：)")
_TEMPLATE = re.compile(r"的核心思路：|^\S+ 采用 .+ License。$")


_TEMPLATE_ASK = "这句是程序按模板拼出来的，读起来生硬：请改写成自然、通顺的中文叙述，可以调整语序、加连接词，但事实和数字一个都不能变。"


def edit_requests(targets: Sequence[tuple[str, object]], template_texts: set[str] | None = None) -> dict[int, str]:
    """Concrete, server-detected feedback per sentence (OpenScholar-style feedback items).

    Template sentences come first: every remaining one gets an explicit rewrite request."""
    asks: dict[int, str] = {}
    norm = lambda t: " ".join(str(t).split())  # noqa: E731
    templated = {norm(t) for t in (template_texts or set())}
    for i, (_key, sentence) in enumerate(targets):
        if norm(sentence.text) in templated:
            asks[i] = _TEMPLATE_ASK
    prev_key, caveat_seen, prev_opener = None, False, None
    for i, (key, sentence) in enumerate(targets):
        text = sentence.text.strip()
        if key != prev_key:
            caveat_seen, prev_opener = False, None
            if prev_key is not None:
                asks[i] = "本章首句：加一个承接上一章的过渡，使两章衔接自然。"
        prev_key = key
        if _CAVEAT.search(text):
            if caveat_seen:
                asks.setdefault(i, "本章前文已说明过这些分数是推断、未经实测；这句直接陈述数字和依据即可，删掉『推断值/未经实测/同样是推断值/还没有实测验证』这类重复说明。")
            caveat_seen = True
        opener = (_STIFF.match(text) or [None])[0]
        if opener and (opener == prev_opener or opener in {"本章", "这一章"}):
            asks.setdefault(i, f"开头『{opener}』生硬或与上一句重复，换一种自然的开头。")
        prev_opener = opener
        if _TEMPLATE.search(text):
            asks.setdefault(i, "句子像模板填空，改成通顺的叙述句。")
    return asks


def polish_payload(targets: Sequence[tuple[str, object]], titles: Mapping[str, str], language: str,
                   template_texts: set[str] | None = None) -> dict:
    asks = edit_requests(targets, template_texts)
    return {
        "language": language,
        "sentences": [
            {"index": i, "chapter": titles.get(key, key), "text": sentence.text,
             **({"edit_request": asks[i]} if i in asks else {})}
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
