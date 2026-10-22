"""P1-4 for paper cards: does the verified quote actually entail the card's sentence?

`check_field` only proves the quote is in the paper (and digits match). This bounded pass
asks one fast-model call whether each field's text is entailed by its quote, catching a
reversed summary, invented causality, or a number attached to the wrong metric/model.
Unsupported/contradicted fields lose ``verified`` (so they never reach the evidence ledger);
key numbers judged misattributed are dropped. One call per card, ≤12 items.
"""

from __future__ import annotations

import logging

from mo_api.models.paper import PaperCard
from mo_api.services import citation_faithfulness as cf

logger = logging.getLogger(__name__)

_FIELDS = ("problem", "method", "rationale", "setup", "limitations")
MAX_ITEMS = 12
_SYSTEM = "你是严谨的论文事实核对员。只根据给出的原文引文判断，不使用外部知识。"


def _items(card: PaperCard) -> list[tuple[str, int, str, str]]:
    out: list[tuple[str, int, str, str]] = []
    for name in _FIELDS:
        f = getattr(card, name)
        if f is not None and f.verified and f.text.strip() and f.quote.strip():
            out.append((name, -1, f.text, f.quote))
    for i, f in enumerate(card.claims):
        if f.verified and f.text.strip():
            out.append(("claims", i, f.text, f.quote))
    for i, n in enumerate(card.key_numbers):
        label = " ".join(x for x in (n.metric, "=", n.value, n.model and f"（{n.model}）", n.dataset and f"[{n.dataset}]", n.setting) if x)
        out.append(("key_numbers", i, label, n.quote))
    return out[:MAX_ITEMS]


def support_messages(items: list[tuple[str, int, str, str]]) -> list[dict[str, str]]:
    rows = "\n".join(f"[C{k + 1}] 说法：{text}\n     引文：{quote}" for k, (_n, _i, text, quote) in enumerate(items))
    return [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": cf.INSTRUCTION.replace("该标签对应的来源片段", "其下方的原文引文") + "\n\n待核对：\n" + rows},
    ]


async def check_card_support(complete_json, card: PaperCard) -> tuple[PaperCard, dict]:
    """Return (card with downgrades, summary). ``complete_json(recipe, messages) -> str``."""
    items = _items(card)
    if not items:
        return card, {"checked": 0}
    sentences = [cf.CitedSentence(k + 1, text, []) for k, (_n, _i, text, _q) in enumerate(items)]
    try:
        raw = await complete_json("notebook.faithcheck", support_messages(items))
    except Exception as exc:  # noqa: BLE001 - keep the quote-checked card
        logger.info("paper card support check failed: %s", type(exc).__name__)
        return card, {"checked": 0, "error": True}
    verdicts = cf.parse_verdicts(raw, sentences)
    update: dict = {}
    drop_numbers: set[int] = set()
    claims = [c.model_copy() for c in card.claims]
    flagged = []
    for v in verdicts:
        name, idx, text, _q = items[v.item.id - 1]
        bad = v.verdict in {"unsupported", "contradicted"}
        if bad:
            flagged.append({"field": name if idx < 0 else f"{name}[{idx}]", "text": text[:200], "verdict": v.verdict, "issue": v.issue, "note": v.note})
        if name == "key_numbers":
            if bad:
                drop_numbers.add(idx)
        elif name == "claims":
            claims[idx] = claims[idx].model_copy(update={"support": v.verdict, "verified": claims[idx].verified and not bad})
        else:
            f = getattr(card, name)
            update[name] = f.model_copy(update={"support": v.verdict, "verified": f.verified and not bad})
    update["claims"] = [c for c in claims if c.verified]
    update["key_numbers"] = [n for i, n in enumerate(card.key_numbers) if i not in drop_numbers]
    new = card.model_copy(update=update)
    if flagged and new.status == "extracted":
        new = new.model_copy(update={"status": "partial"})
    return new, {"checked": len(items), "flagged": flagged}
