"""Quote checks for paper cards. Pure functions; no network and no model calls."""

from __future__ import annotations

import random
from difflib import SequenceMatcher

from mo_api.models.mechanism import TokenUsage
from mo_api.models.paper import PaperIds, PaperRecord
from mo_api.services.papers.card_llm import CardDraft
from mo_api.services.papers.fulltext import PaperText
from mo_api.services.papers.validate import (
    build_card,
    check_field,
    check_numbers,
    locate_quote,
    norm,
    template_card,
)

_SENTENCE = "Hierarchical navigable small world graphs reduce search time significantly."
_ABSTRACT = (
    "Hierarchical graphs are slow to scan. "
    "We build a navigable small world. "
    "Recall reaches the target on SIFT."
)


def _record(abstract: str = _ABSTRACT) -> PaperRecord:
    return PaperRecord(
        ids=PaperIds(arxiv_id="1603.09320"),
        title="Efficient HNSW",
        year=2018,
        venue="IEEE TPAMI",
        abstract=abstract,
        sources=["arxiv"],
    )


def _text(body: str, *, abstract: str = _ABSTRACT, kind: str = "pdf") -> PaperText:
    return PaperText(
        kind=kind,
        sections=[
            ("abstract", "Abstract", abstract),
            ("body", "Body", body),
        ],
    )


def _draft(raw: dict, *, error: str | None = None, prompt: int = 11, completion: int = 7) -> CardDraft:
    return CardDraft(
        raw=raw,
        finish_reason="stop",
        usage=TokenUsage(prompt=prompt, completion=completion),
        error=error,
    )


def _field(text: str, quote: str, section: str = "Method") -> dict:
    return {"text": text, "quote": quote, "section": section}


def test_locate_exact_and_whitespace_variants() -> None:
    later = " Later studies measure recall on the same dataset."
    source = _SENTENCE + later
    assert locate_quote(_SENTENCE, source) == _SENTENCE

    messy = "Hierarchical  navigable\nsmall   world graphs reduce search time significantly."
    found = locate_quote(messy, source)
    assert found == _SENTENCE
    assert norm(found) in norm(source)

    hyphenated = (
        "Hierarchical navigable small-\nworld graphs reduce the search time today. "
        "Later studies follow this graph."
    )
    joined = "Hierarchical navigable smallworld graphs reduce the search time today."
    assert locate_quote(joined, hyphenated) == hyphenated.split(" Later")[0].strip()

    curly_source = 'The paper says "small world graphs reduce search time" in the introduction.'
    curly_quote = "The paper says “small world graphs reduce search time” in the introduction."
    assert locate_quote(curly_quote, curly_source) == curly_source
    assert norm(curly_quote) == norm(curly_source)


def test_locate_fuzzy_above_threshold() -> None:
    quote = "Hierarchical navigable small world graphs reduce search time substantially."
    assert norm(quote) not in norm(_SENTENCE)
    found = locate_quote(quote, _SENTENCE)
    assert found == _SENTENCE
    assert norm(found) in norm(_SENTENCE)


def test_locate_rejects_paraphrase() -> None:
    paraphrase = "Quantum annealing schedules reorder binary lattices under cryogenic vacuum conditions."
    ratio = SequenceMatcher(None, norm(paraphrase), norm(_SENTENCE), autojunk=False).ratio()
    assert ratio < 0.85
    assert locate_quote(paraphrase, _SENTENCE) is None


def test_locate_short_quote_rejected() -> None:
    assert len("too short to prove") < 20
    assert locate_quote("too short to prove", _SENTENCE) is None
    prefix = _SENTENCE[:19]
    assert len(prefix) == 19
    assert prefix in _SENTENCE
    assert locate_quote(prefix, _SENTENCE) is None
    assert locate_quote(_SENTENCE[:20], _SENTENCE) == _SENTENCE


def test_text_number_not_in_quote_replaced() -> None:
    quote = "Recall on the SIFT dataset reaches high accuracy in our experiments today."
    replaced = check_field(_field("提升 3 倍", quote, "Experiments"), quote)
    assert replaced is not None
    assert replaced.verified is True
    assert replaced.text == "见原文：Experiments"
    assert "3" not in replaced.text
    assert norm(replaced.quote) in norm(quote)

    kept = check_field(_field("召回达到 0.95", quote.replace("high accuracy", "0.95"), "Experiments"), quote.replace("high accuracy", "0.95"))
    assert kept is not None
    assert kept.verified is True
    assert kept.text == "召回达到 0.95"


def test_key_number_dropped_when_value_missing() -> None:
    present = "Recall reaches 0.95 on the SIFT dataset in these experiments."
    absent = "Recall reaches high accuracy on the SIFT dataset in these experiments."
    source = f"{present} {absent}"
    kept = check_numbers(
        [
            {"metric": "recall", "value": "0.95", "setting": "SIFT", "quote": absent},
            {"metric": "recall", "value": "0.95", "setting": "SIFT", "quote": present},
        ],
        source,
    )
    assert len(kept) == 1
    assert kept[0].quote == present
    assert kept[0].verified is True
    assert kept[0].value == "0.95"


def test_key_numbers_capped() -> None:
    sentences = [
        f"Experiment {index} reports recall of {index} percent on the SIFT dataset today."
        for index in range(1, 7)
    ]
    source = " ".join(sentences)
    items = [
        {"metric": f"m{index}", "value": str(index), "setting": "SIFT", "quote": sentence}
        for index, sentence in enumerate(sentences, start=1)
    ]
    kept = check_numbers(items, source)
    assert [item.metric for item in kept] == ["m1", "m2", "m3", "m4", "m5"]
    assert all(item.verified for item in kept)


def test_all_unverified_falls_back_to_template() -> None:
    number = "Recall reaches 0.95 on the SIFT1M dataset with M equals 16."
    record = _record()
    text = _text(number)
    card = build_card(
        _draft(
            {
                "problem": _field("编造的问题", "This fabricated problem statement does not occur in the paper."),
                "method": _field("编造的方法", "This fabricated method statement does not occur in the paper."),
                "key_numbers": [
                    {"metric": "recall", "value": "0.95", "setting": "SIFT1M M=16", "quote": number}
                ],
            }
        ),
        record,
        text,
        "arxiv:1603.09320",
    )
    assert card.status == "template"
    assert card.problem is not None
    assert card.problem.text == "原文摘录：Hierarchical graphs are slow to scan."
    assert card.problem.quote == "Hierarchical graphs are slow to scan."
    assert card.problem.verified is True
    assert len(card.key_numbers) == 1
    assert card.key_numbers[0].value == "0.95"
    assert card.key_numbers[0].verified is True
    assert card.cost_tokens == 18
    assert norm(card.problem.quote) in norm(text.joined())
    assert norm(card.key_numbers[0].quote) in norm(text.joined())


def test_model_error_template() -> None:
    quote = "We build a hierarchical navigable small world graph for nearest neighbor search."
    record = _record()
    text = _text(quote)
    card = build_card(
        _draft(
            {"problem": _field("分层图", quote), "method": _field("分层图", quote)},
            error="MODEL_ERROR",
            prompt=4,
            completion=2,
        ),
        record,
        text,
        record.ids.key,
    )
    assert card.status == "template"
    assert card.key_numbers == []
    assert card.problem is not None
    assert card.problem.text.startswith("原文摘录：")
    assert card.problem.quote == "Hierarchical graphs are slow to scan."
    assert card.cost_tokens == 6
    assert card.url == "https://arxiv.org/abs/1603.09320"
    assert card.fulltext_kind == "pdf"

    empty = build_card(_draft({}), record, text, record.ids.key)
    assert empty.status == "template"
    assert empty.problem is not None
    assert empty.problem.quote == "Hierarchical graphs are slow to scan."


def test_template_sentences_from_abstract() -> None:
    card = template_card(_record(), "abstract_only", "arxiv:1603.09320")
    assert card.status == "template"
    assert card.problem is not None and card.method is not None
    assert card.problem.quote == "Hierarchical graphs are slow to scan."
    assert card.problem.text == "原文摘录：Hierarchical graphs are slow to scan."
    assert card.problem.verified is True
    assert card.method.quote == "We build a navigable small world. Recall reaches the target on SIFT."
    assert card.method.text == "原文摘录：" + card.method.quote
    assert card.method.verified is True
    assert card.rationale is None
    assert card.setup is None
    assert card.limitations is None
    assert card.key_numbers == []
    assert card.cost_tokens == 0
    assert norm(card.problem.quote) in norm(_ABSTRACT)
    assert norm(card.method.quote) in norm(_ABSTRACT)


def test_status_extracted_vs_partial() -> None:
    problem = "Brute force search over every stored vector is too slow for large sets."
    method = "We build a hierarchical navigable small world graph for nearest neighbor search."
    rationale = "Long range links in upper layers skip many comparisons during the search."
    setup = "We evaluate the index on the SIFT dataset using sixteen neighbors per node."
    limitations = "The study only covers static datasets and one fixed hardware configuration."
    source = " ".join((problem, method, rationale, setup, limitations))
    raw = {
        "problem": _field("暴力搜索太慢", problem, "Introduction"),
        "method": _field("分层近邻图", method, "Method"),
        "rationale": _field("上层跳得远", rationale, "Method"),
        "setup": _field("在 SIFT 上测", setup, "Experiments"),
        "limitations": _field("只测了静态集", limitations, "Limitations"),
    }
    record = _record(abstract=problem)
    extracted = build_card(_draft(raw, prompt=20, completion=8), record, _text(source, abstract=problem), "arxiv:1603.09320")
    assert extracted.status == "extracted"
    assert extracted.cost_tokens == 28
    assert extracted.problem is not None and extracted.problem.verified is True
    assert extracted.limitations is not None and extracted.limitations.verified is True
    for field in (extracted.problem, extracted.method, extracted.rationale, extracted.setup, extracted.limitations):
        assert field is not None
        assert norm(field.quote) in norm(source)

    raw["limitations"] = _field("编造局限", "A totally invented limitation about streaming video codecs and GPUs.")
    partial = build_card(_draft(raw), record, _text(source, abstract=problem), "arxiv:1603.09320")
    assert partial.status == "partial"
    assert partial.problem is not None and partial.problem.verified is True
    assert partial.method is not None and partial.method.verified is True
    assert partial.limitations is not None and partial.limitations.verified is False


def test_random_sentences_locate_and_stay_substrings() -> None:
    sentences = [
        f"Finding {index:02d} shows hierarchical graphs improve recall quality overall."
        for index in range(1, 31)
    ]
    source = " ".join(sentences)
    picked = random.Random(20261015).sample(sentences, 20)
    assert len(picked) == 20
    for quote in picked:
        found = locate_quote(quote, source)
        assert found == quote
        assert norm(found) in norm(source)
        messy = locate_quote(quote.replace(" ", "  "), source)
        assert messy == quote
        assert norm(messy) in norm(source)
