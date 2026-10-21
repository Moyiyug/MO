"""PaperQA answer post-processing: quotes, citations, number checks."""

from __future__ import annotations

from types import SimpleNamespace

from mo_api.adapters.paper_research.paperqa_adapter import (
    PaperDoc,
    PaperQAAdapter,
    resolve_context_keys,
    unsupported_numbers,
    verify_quote,
    zh_citations,
)

CHUNK = (
    "The construction parameter M controls the number of connections.\n"
    "A reasonable range of M is from 5 to 48. Simulations show that smaller M gen-\n"
    "erally produces better results for lower recalls."
)


def test_verify_quote_accepts_verbatim_with_hyphen_breaks():
    got = verify_quote("Simulations show that smaller M generally produces better results", CHUNK)
    assert got.startswith("Simulations show that smaller M")


def test_verify_quote_rejects_invented_text():
    assert verify_quote("M should always be set to 64 for best recall on SIFT", CHUNK) == ""
    assert verify_quote("short", CHUNK) == ""


def test_unsupported_numbers_ignores_citations_and_single_digits():
    answer = "M 的合理范围是 5–48（Malkov2016 pages 6-6）。构建需要 3 分钟，召回 0.95。"
    assert unsupported_numbers(answer, [CHUNK]) == ["0.95"]


def test_resolve_raw_context_keys_and_chinese_citations():
    names = {"pqac-11111111": "Malkov2016 pages 4-5", "pqac-22222222": "Terven2023 chunk 3"}
    raw = "结论（pqac-11111111）。另见 (pqac-11111111, pqac-22222222)。"
    text = zh_citations(resolve_context_keys(raw, names), {"Terven2023 chunk 3": "Terven2023 § 3.2 AP"})
    assert "pqac" not in text
    assert "（Malkov2016 第4–5页）" in text
    assert "Terven2023 § 3.2 AP" in text


def test_to_answer_maps_locator_quote_and_source_url(tmp_path):
    doc = SimpleNamespace(docname="Malkov2016")
    text = SimpleNamespace(text=CHUNK, name="Malkov2016 pages 6-6", doc=doc)
    ctx = SimpleNamespace(
        id="pqac-aaaaaaaa",
        text=text,
        context="M 的合理范围是 5 到 48。",
        score=8,
        model_extra={"quote": "A reasonable range of M is from 5 to 48."},
    )
    session = SimpleNamespace(answer="M 的范围是 5–48（pqac-aaaaaaaa）。", contexts=[ctx])
    paper = PaperDoc(path=str(tmp_path / "p.pdf"), docname="Malkov2016", citation="c", source_url="https://arxiv.org/abs/1603.09320")
    answer = PaperQAAdapter(model_gateway=object())._to_answer(session, [paper])
    assert answer.answer == "M 的范围是 5–48（Malkov2016 第6页）。"
    (c,) = answer.contexts
    assert c.source_name == "https://arxiv.org/abs/1603.09320"
    assert c.locator == "Malkov2016 · 第 6 页"
    assert c.quote == "A reasonable range of M is from 5 to 48."
    assert answer.unsupported_numbers == []


def test_cannot_answer_becomes_empty_with_flag(tmp_path):
    session = SimpleNamespace(answer="I cannot answer.", contexts=[])
    answer = PaperQAAdapter(model_gateway=object())._to_answer(session, [])
    assert answer.cannot_answer is True and answer.answer == ""


def test_verify_quote_returns_source_casing_not_normalized_text():
    from mo_api.adapters.paper_research.paperqa_adapter import verify_quote

    chunk = "Intro.\nWe set λcoord = 5 and λnoobj = .5 to balance the con-\nfidence loss for empty cells."
    got = verify_quote("we set λcoord = 5 and λnoobj = .5 to balance the confidence loss", chunk)
    assert got.startswith("We set λcoord = 5")
    assert got == got.strip() and "\n" not in got


def test_section_span_names_first_and_last_heading_in_chunk():
    from mo_api.adapters.paper_research.paperqa_adapter import _section_span

    raw = "# Paper\n## 11 YOLOR\nYOLOR body text here.\n## 12 YOLOX\nYOLOX body.\n"
    chunk = "YOLOR body text here.\n## 12 YOLOX\nYOLOX body."
    assert _section_span(raw, chunk) == "11 YOLOR 至 12 YOLOX"
    assert _section_span(raw, "YOLOX body.") == "12 YOLOX"


def test_clean_measurement_requires_excerpt_backing():
    from mo_api.adapters.paper_research.paperqa_adapter import clean_measurement

    chunk = "On the VOC 2012 test set, YOLO scores 57.9% mAP. Fast R-CNN reaches 68.4."
    quote = "On the VOC 2012 test set, YOLO scores 57.9% mAP."
    ok = clean_measurement({"model": "YOLO", "dataset": "VOC 2012", "metric": "mAP", "value": "57.9%", "setting": ""}, chunk, quote)
    assert ok == {"model": "YOLO", "dataset": "VOC 2012", "metric": "mAP", "value": "57.9%"}
    # value not in the quote, dataset not in the chunk, or missing fields: dropped
    assert clean_measurement({"model": "YOLO", "dataset": "VOC 2012", "metric": "mAP", "value": "63.4"}, chunk, quote) is None
    assert clean_measurement({"model": "YOLO", "dataset": "COCO", "metric": "mAP", "value": "57.9"}, chunk, quote) is None
    assert clean_measurement({"model": "YOLO", "metric": "mAP", "value": "57.9"}, chunk, quote) is None
    assert clean_measurement(None, chunk, quote) is None


def test_cross_row_claims_flags_numbers_stitched_from_another_table_row():
    from mo_api.adapters.paper_research.paperqa_adapter import MIXED_ROW_NOTE, cross_row_claims, mark_cross_row_claims

    chunk = "Table 2\nFast R-CNN 71.8 - -\nVGG-M 59.2 72.4 .6\nYOLO 63.4 75.0 3.2\nWe train for 135 epochs. The rate is 0.001."
    assert cross_row_claims("VGG-M从59.2升至72.4，YOLO为63.4%。", chunk) == []
    assert cross_row_claims("低于 Fast R-CNN 的 71.8% 和 YOLO 的 63.4%", chunk) == []
    bad = cross_row_claims("VGG-M从59.2升至75.0。", chunk)
    assert bad == ["VGG-M从59.2升至75.0。"]
    assert MIXED_ROW_NOTE in mark_cross_row_claims("VGG-M从59.2升至75.0。", bad)
    # prose without tables is never flagged
    assert cross_row_claims("学习率0.001、训练135轮。", "We train for 135 epochs. The rate is 0.001.") == []


def test_cross_row_claims_accepts_prose_that_states_the_number_for_the_subject():
    from mo_api.adapters.paper_research.paperqa_adapter import cross_row_claims

    chunk = ("Removing DFL alone costs 0.6 AP on the YOLO11s baseline (47.0 to 46.4).\n"
             "Baseline 47.0 52.1\n- DFL 46.4 52.0\nYOLO11s 9.4 21.5")
    assert cross_row_claims("YOLO11s AP 47.0→46.4。", chunk) == []


def test_summary_preamble_is_stripped_but_gap_statements_stay():
    from mo_api.adapters.paper_research.paperqa_adapter import strip_excerpt_preamble

    assert strip_excerpt_preamble("摘录给出 HNSW 的构建伪代码：每层选 M 个邻居。").startswith("HNSW 的构建")
    assert strip_excerpt_preamble("摘录报告HNSW在SIFT上更快。") == "HNSW在SIFT上更快。"
    assert strip_excerpt_preamble("摘录未说明 YOLO26 为何去掉 DFL。") == "摘录未说明 YOLO26 为何去掉 DFL。"
