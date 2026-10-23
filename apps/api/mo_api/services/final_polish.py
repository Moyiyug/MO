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
    op: str = "trim"  # delete | merge | trim (2026-10-23: the polish may only make the report shorter)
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
                if isinstance(item, dict) and isinstance(item.get("index"), int)
                and (isinstance(item.get("text"), str) or item.get("op") == "delete")
            ][:MAX_ITEMS]
        return data


def _norm_num(n: str) -> str:
    return n.replace(",", "")


_CONCRETE = re.compile(r"\d|`[^`]+`|[A-Za-z_]+\(|[a-z]+_[a-z]+|[A-Z][a-z]+[A-Z]|\.py|《|mAP|NMS|EMA|DFL|[A-Z]{3,}")
FILLER = re.compile(
    r"先把判断说清楚|换句话说|正因如此|读者不妨|不妨|在进入|进入本章之前|值得注意|需要注意|总的来说|总之|综上|简而言之|"
    r"一句话说|这意味着|也就是说|可以看出|由此可见|本章|这份报告|下面的|需要说明|值得一提|容易产生的误解"
)


# "因此选型结论是有条件的…" restates the status the report header already prints
STATUS_ECHO = re.compile(r"(结论|建议)[^。；]{0,8}有条件(的|成立)?")
# generic "how to verify" advice without a number/command: never uses the one-vague-line budget
VERIFY_ECHO = re.compile(r"验证时(可|应|需)|可在验证时|验证时重点")
_NUM = re.compile(r"\d+(?:\.\d+)?%|\d+\.\d+")


def is_concrete(text: str) -> bool:
    """A sentence carries content: a number, a Latin-script name, code or a cited title, and no filler phrase."""
    return bool(_CONCRETE.search(text)) and not FILLER.search(text)


def preserves_facts(original: str, rewritten: str, *, max_ratio: float = 1.0) -> bool:
    """Deterministic guard: same numbers (multiset), same Latin names/terms, same 「」 terms; never longer."""
    new = rewritten.strip()
    if not new or "\n" in new or not new.endswith(_END):
        return False
    if not 0.3 <= len(new) / max(len(original), 1) <= max_ratio:
        return False
    if Counter(map(_norm_num, _NUM.findall(original))) != Counter(map(_norm_num, _NUM.findall(new))):
        return False
    latin = lambda text: {w.lower().rstrip(".") for w in _LATIN.findall(text)}  # noqa: E731
    if latin(original) != latin(new):
        return False
    return set(_QUOTED.findall(original)) == set(_QUOTED.findall(new))


def _block_of(docs: Mapping[str, object], sentence: object):
    for doc in docs.values():
        for block in getattr(doc, "blocks", []):
            if any(s is sentence for s in block.sentences):
                return block
    return None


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


_TEMPLATE_ASK = "这句是程序按模板拼出来的，读起来生硬：删掉多余的套话，改短（不能变长），事实和数字一个都不能变。"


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
        prev_key = key
        if not is_concrete(text) and not getattr(sentence, "refs", None):
            asks.setdefault(i, "这句没有具体信息（数字、名称、代码或引用）：删除它，或与相邻句合并。")
        if _CAVEAT.search(text):
            if caveat_seen:
                asks.setdefault(i, "本章前文已说明过这些分数是推断、未经实测；这句直接陈述数字和依据即可，删掉『推断值/未经实测/同样是推断值/还没有实测验证』这类重复说明。")
            caveat_seen = True
        opener = (_STIFF.match(text) or [None])[0]
        if opener and (opener == prev_opener or opener in {"本章", "这一章"}):
            asks.setdefault(i, f"开头『{opener}』生硬或与上一句重复，换一种自然的开头。")
        prev_opener = opener
        if _TEMPLATE.search(text):
            asks.setdefault(i, "句子像模板填空，删掉套话、改短。")
    return asks


def polish_payload(targets: Sequence[tuple[str, object]], titles: Mapping[str, str], language: str,
                   template_texts: set[str] | None = None) -> dict:
    asks = edit_requests(targets, template_texts)
    return {
        "language": language,
        "sentences": [
            {"index": i, "chapter": titles.get(key, key), "text": sentence.text,
             "concrete": bool(is_concrete(sentence.text) or getattr(sentence, "refs", None)),
             **({"edit_request": asks[i]} if i in asks else {})}
            for i, (key, sentence) in enumerate(targets)
        ],
    }


def apply_polish(targets: Sequence[tuple[str, object]], response: FinalPolishResponse | None,
                 docs: Mapping[str, object] | None = None) -> tuple[list[tuple[str, str, str]], int]:
    """Apply accepted delete / merge / trim edits in place. Returns ([(section, old, new)], rejected).

    ``new == ""`` means the sentence was removed (delete, or the second half of a merge). Only
    non-concrete, uncited sentences may be deleted; a merge must keep both sentences' facts and
    stay within the same block; a trim must not be longer than the original."""
    if response is None:
        return [], 0
    changed: list[tuple[str, str, str]] = []
    rejected = 0
    seen: set[int] = set()
    removed: list[tuple[object, object]] = []
    for item in response.items:
        if item.index in seen or item.index >= len(targets):
            continue
        key, sentence = targets[item.index]
        op = (item.op or "trim").lower()
        new = (item.text or "").strip()
        if op == "delete":
            if getattr(sentence, "refs", None) or is_concrete(sentence.text) or docs is None:
                rejected += 1
                continue
            block = _block_of(docs, sentence)
            if block is None:
                rejected += 1
                continue
            seen.add(item.index)
            removed.append((block, sentence))
            changed.append((key, sentence.text, ""))
            continue
        if op == "merge":
            j = item.index + 1
            if j >= len(targets) or j in seen or docs is None or targets[j][0] != key:
                rejected += 1
                continue
            other = targets[j][1]
            block = _block_of(docs, sentence)
            if block is None or block is not _block_of(docs, other):
                rejected += 1
                continue
            joined = sentence.text.strip() + other.text.strip()
            if not preserves_facts(joined, new):
                rejected += 1
                continue
            seen.update({item.index, j})
            changed.append((key, sentence.text, new))
            changed.append((key, other.text, ""))
            sentence.text = new
            sentence.refs = list(dict.fromkeys([*(sentence.refs or []), *(other.refs or [])]))
            removed.append((block, other))
            continue
        seen.add(item.index)
        if new == sentence.text.strip():
            continue
        if not preserves_facts(sentence.text, new):
            rejected += 1
            continue
        changed.append((key, sentence.text, new))
        sentence.text = new
    for block, sentence in removed:
        block.sentences[:] = [s for s in block.sentences if s is not sentence]
    return changed, rejected


def enforce_concrete(docs: Mapping[str, object], order: Sequence[str], *, keep: int = 1,
                     skip_fields: set | None = None) -> list[tuple[str, str]]:
    """Server check: at most ``keep`` non-concrete sentences per chapter; later ones are removed.

    Titles and list headings are skipped. A chapter with three or more concrete sentences keeps
    none; a lead block or the chapter's only block is never emptied."""
    removed: list[tuple[str, str]] = []
    for key in order:
        doc = docs.get(key)
        if doc is None:
            continue
        concrete = sum(1 for blk in doc.blocks for x in blk.sentences if is_concrete(x.text.strip()))
        budget = keep if concrete < 3 else 0  # a chapter with three hard facts needs no vague line
        cited_budget = keep - budget
        seen_nums: set[str] = set()
        for block in doc.blocks:
            if skip_fields and block.field in skip_fields:
                continue
            kept = []
            for sentence in block.sentences:
                text = sentence.text.strip()
                if STATUS_ECHO.search(text) and not re.search(r"\d", text):
                    removed.append((key, sentence.text))
                    continue
                parts = [p for p in re.split(r"(?<=[。！？])", text) if p.strip()]
                if len(parts) > 1:  # one sentence object may hold several sentences
                    kept_parts, local = [], set(seen_nums)
                    for part in parts:
                        pn = set(_NUM.findall(part))
                        if pn and pn <= local:
                            removed.append((key, part))
                            continue
                        local |= pn
                        kept_parts.append(part)
                    if len(kept_parts) < len(parts):
                        text = sentence.text = "".join(kept_parts).strip()
                nums = set(_NUM.findall(text))
                if nums and nums <= seen_nums and not getattr(block.field, "value", "") == "lead":
                    # the same measured number again (e.g. 53.9% AP restated): keep the first only
                    removed.append((key, sentence.text))
                    continue
                seen_nums |= nums
                if VERIFY_ECHO.search(text) and not is_concrete(text):
                    removed.append((key, sentence.text))
                    continue
                if len(text) < 8 or not text.endswith(_END) or is_concrete(text):
                    kept.append(sentence)
                    continue
                if budget > 0 or (sentence.refs and cited_budget > 0):
                    if budget > 0:
                        budget -= 1
                    else:
                        cited_budget -= 1  # a cited sentence keeps the old one-per-chapter allowance
                    kept.append(sentence)
                    continue
                removed.append((key, sentence.text))
            others = any(blk is not block and blk.sentences and getattr(blk.field, "value", "") not in ("title",)
                         for blk in doc.blocks)
            lead = getattr(block.field, "value", "") in ("lead", "title")
            if not kept and block.sentences and (lead or not others or any(x.refs for x in block.sentences)):
                kept = [block.sentences[0]]
                removed = [r for r in removed if r != (key, block.sentences[0].text)]
            block.sentences[:] = kept
    return removed
