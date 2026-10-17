"""Check card quotes against the source text. The server decides; the model only proposes."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from mo_api.models.paper import (
    CardField,
    FulltextKind,
    KeyNumber,
    PaperCard,
    PaperRecord,
    paper_url,
)
from mo_api.services.papers.card_llm import CardDraft
from mo_api.services.papers.fulltext import PaperText

NUM_RE = re.compile(r"\d+(?:[.,]\d+)?%?|\d+(?:\.\d+)?[x×]")

_MIN_QUOTE = 20
_FIELDS = ("problem", "method", "rationale", "setup", "limitations")
_SENTENCE_BREAK = re.compile(r"\.\s+(?=[A-Z])")
_NUMBER_FALLBACK = ""  # empty text: renderers hide the line and show the verified quote only
_ABSTRACT_FALLBACK = ""  # abstract-only card: the badge says so once; no per-field placeholder
_UNIFY = str.maketrans(
    {
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u00ab": '"',
        "\u00bb": '"',
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u2039": "'",
        "\u203a": "'",
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2212": "-",
    }
)


def norm(s: str) -> str:
    """Lowercase, drop hyphen line-breaks, collapse whitespace, unify quotes and dashes."""
    return _norm_with_map(s or "")[0]


def locate_quote(quote: str, source: str, *, min_ratio: float = 0.85) -> str | None:
    """Return the source sentence a quote came from, or None when it cannot be shown.

    A quote shorter than 20 characters is always rejected. A normalized substring wins.
    Otherwise a sliding window (length within 20 percent of the quote, step 40) must
    reach ``min_ratio`` under SequenceMatcher.
    """
    if quote is None or len(quote) < _MIN_QUOTE:
        return None
    nq = norm(quote)
    if not nq:
        return None
    ns, nmap = _norm_with_map(source or "")
    if nq in ns and nmap:
        pos = ns.find(nq)
        start = nmap[pos]
        end = nmap[pos + len(nq) - 1] + 1
        return _cover_sentences(source, start, end) or None
    return _fuzzy_window(quote, source or "", nq, min_ratio)


def numbers_in(s: str) -> set[str]:
    """Digit tokens with thousands separators removed and the decimal mark unified."""
    found: set[str] = set()
    for match in NUM_RE.finditer(s or ""):
        found.add(_canon_number(match.group(0)))
    return found


def check_field(raw: dict, source: str) -> CardField | None:
    """Keep a field only when its quote is in the source. Digits in text must be in that quote."""
    if not isinstance(raw, dict):
        return None
    text = str(raw.get("text") or "")
    quote = str(raw.get("quote") or "")
    section = str(raw.get("section") or "")
    if not text.strip() and not quote.strip() and not section.strip():
        return None
    text = text[:400]
    quote = quote[:300]
    section = section[:40]
    located = locate_quote(quote, source)
    verified = located is not None
    if located is not None:
        quote = located[:300]
    if not numbers_in(text) <= numbers_in(quote):
        text = _NUMBER_FALLBACK
    return CardField(text=text[:400], quote=quote, section=section, verified=verified)


def check_numbers(items: list[dict], source: str) -> list[KeyNumber]:
    """Drop a number whose quote misses the source or whose value's digits miss the quote."""
    kept: list[KeyNumber] = []
    if not isinstance(items, list):
        return kept
    for item in items:
        if len(kept) >= 5:
            break
        if not isinstance(item, dict):
            continue
        located = locate_quote(str(item.get("quote") or "")[:300], source)
        if not located:
            continue
        quote = located[:300]
        value = str(item.get("value") or "")[:40]
        if not numbers_in(value) <= numbers_in(quote):
            continue
        kept.append(
            KeyNumber(
                metric=str(item.get("metric") or "")[:60],
                value=value,
                setting=str(item.get("setting") or "")[:160],
                quote=quote,
                verified=True,
                model=str(item.get("model") or "")[:80],
                dataset=_dataset_supported(str(item.get("dataset") or ""), quote, source),
            )
        )
    return kept


def _dataset_supported(dataset: str, quote: str, source: str) -> str:
    """A dataset name is kept only when it literally appears in the quote or the source text."""
    name = dataset.strip()[:80]
    if not name:
        return ""
    low = name.casefold()
    if low in quote.casefold() or low in (source or "").casefold():
        return name
    return ""


def template_card(record: PaperRecord, kind: FulltextKind, paper_key: str) -> PaperCard:
    """Abstract sentences stand in for a card the model could not support."""
    sentences = _sentences(record.abstract)
    problem = _excerpt_field(sentences[0]) if sentences else None
    method_bits = sentences[1:3]
    method = _excerpt_field(" ".join(method_bits)) if method_bits else None
    return PaperCard(
        paper_key=paper_key,
        title=record.title,
        year=record.year,
        venue=record.venue,
        url=paper_url(record.ids),
        fulltext_kind=kind,
        problem=problem,
        method=method,
        status="template",
    )


def build_card(draft: CardDraft, record: PaperRecord, text: PaperText, paper_key: str) -> PaperCard:
    """Promote a draft to a card. Unsupported problem and method fall back to the template."""
    cost = _cost(draft)
    if draft.error == "MODEL_ERROR" or not draft.raw:
        card = template_card(record, text.kind, paper_key)
        return card.model_copy(update={"cost_tokens": cost})
    source = text.joined()
    raw = draft.raw if isinstance(draft.raw, dict) else {}
    fields = {
        name: check_field(raw.get(name) if isinstance(raw.get(name), dict) else {}, source)
        for name in _FIELDS
    }
    numbers = check_numbers(list(raw.get("key_numbers") or []), source)
    problem = fields["problem"]
    method = fields["method"]
    problem_ok = problem is not None and problem.verified
    method_ok = method is not None and method.verified
    if not problem_ok and not method_ok:
        card = template_card(record, text.kind, paper_key)
        return card.model_copy(update={"key_numbers": numbers, "cost_tokens": cost})
    present = [field for field in fields.values() if field is not None]
    status = "extracted" if present and all(field.verified for field in present) else "partial"
    return PaperCard(
        paper_key=paper_key,
        title=record.title,
        year=record.year,
        venue=record.venue,
        url=paper_url(record.ids),
        fulltext_kind=text.kind,
        problem=problem,
        method=method,
        rationale=fields["rationale"],
        setup=fields["setup"],
        key_numbers=numbers,
        limitations=fields["limitations"],
        status=status,
        cost_tokens=cost,
        paper_type=str(raw.get("paper_type") or "")[:40],
        evaluated_model=str(raw.get("evaluated_model") or "")[:80],
        dataset=_dataset_supported(str(raw.get("dataset") or ""), "", source),
        claims=[
            field
            for field in (check_field(item, source) for item in (raw.get("claims") or [])[:4] if isinstance(item, dict))
            if field is not None and field.verified
        ],
    )


def _norm_with_map(text: str) -> tuple[str, list[int]]:
    chars: list[str] = []
    indexes: list[int] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == "-" and i + 1 < n and text[i + 1] == "\n":
            i += 2
            continue
        if text[i] == "-" and i + 2 < n and text[i + 1 : i + 3] == "\r\n":
            i += 3
            continue
        for ch in text[i].lower().translate(_UNIFY):
            chars.append(ch)
            indexes.append(i)
        i += 1
    out: list[str] = []
    out_idx: list[int] = []
    pending: int | None = None
    for ch, idx in zip(chars, indexes):
        if ch.isspace():
            if pending is None:
                pending = idx
            continue
        if pending is not None and out:
            out.append(" ")
            out_idx.append(pending)
        pending = None
        out.append(ch)
        out_idx.append(idx)
    return "".join(out), out_idx


def _cover_sentences(source: str, start: int, end: int) -> str:
    start = max(0, min(start, len(source)))
    end = max(start, min(end, len(source)))
    spans: list[tuple[int, int]] = []
    seg = 0
    for match in _SENTENCE_BREAK.finditer(source):
        spans.append((seg, match.start() + 1))
        seg = match.end()
    spans.append((seg, len(source)))
    chosen = [span for span in spans if span[1] > start and span[0] < end]
    if not chosen:
        return source[start:end].strip()
    left = _drop_heading_lines(source, chosen[0][0], start)
    return source[left : chosen[-1][1]].strip()


def _drop_heading_lines(source: str, left: int, match_start: int) -> int:
    """Section titles in joined text have no period, so they must not enter the quote."""
    while left < match_start:
        newline = source.find("\n", left, match_start)
        if newline == -1:
            break
        if not _is_heading_line(source[left:newline]):
            break
        left = newline + 1
    return left


def _is_heading_line(line: str) -> bool:
    body = line.strip()
    return bool(body) and len(body) <= 60 and "." not in body and not body.endswith("-")


def _fuzzy_window(quote: str, source: str, nq: str, min_ratio: float) -> str | None:
    qlen = len(quote)
    lo = max(1, int(qlen * 0.8))
    hi = max(lo, int(qlen * 1.2))
    lengths = {min(hi, max(lo, int(qlen * frac))) for frac in (0.8, 0.9, 1.0, 1.1, 1.2)}
    if lo <= qlen <= hi:
        lengths.add(qlen)
    best = 0.0
    span: tuple[int, int] | None = None
    limit = len(source)
    for start in range(0, limit, 40):
        for length in lengths:
            window = source[start : start + length]
            if len(window) < lo:
                continue
            ratio = SequenceMatcher(None, nq, norm(window), autojunk=False).ratio()
            if ratio > best:
                best = ratio
                span = (start, start + len(window))
    if span is None or best < min_ratio:
        return None
    return _cover_sentences(source, span[0], span[1]) or None


def _canon_number(raw: str) -> str:
    suffix = ""
    body = raw
    if body.endswith("%"):
        suffix = "%"
        body = body[:-1]
    elif body.endswith(("x", "X", "×")):
        suffix = "x"
        body = body[:-1]
    if "," in body and "." in body:
        if body.rfind(",") > body.rfind("."):
            body = body.replace(".", "").replace(",", ".")
        else:
            body = body.replace(",", "")
    elif "," in body:
        left, right = body.split(",", 1)
        if len(right) == 3 and left.isdigit() and right.isdigit():
            body = left + right
        else:
            body = f"{left}.{right}"
    return body + suffix


def _sentences(text: str) -> list[str]:
    body = (text or "").strip()
    if not body:
        return []
    parts: list[str] = []
    start = 0
    for match in _SENTENCE_BREAK.finditer(body):
        parts.append(body[start : match.start() + 1].strip())
        start = match.end()
    tail = body[start:].strip()
    if tail:
        parts.append(tail)
    return [part for part in parts if part]


def _excerpt_field(sentence: str) -> CardField:
    quote = sentence.strip()[:300]
    return CardField(text=_ABSTRACT_FALLBACK, quote=quote, section="Abstract", verified=True)


def _cost(draft: CardDraft) -> int:
    usage = draft.usage
    return int(usage.prompt) + int(usage.completion)
