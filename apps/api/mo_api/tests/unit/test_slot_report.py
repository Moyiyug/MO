"""Pure tests for the hybrid slot report flow (P1-27): no DB, no model, no network."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from mo_api.models.enums import EvidenceStrength, SourceType
from mo_api.models.evidence import EvidenceItem
from mo_api.models.method_comparison import (
    ComparisonCell,
    ComparisonRow,
    MeasurementConditions,
    MethodComparisonTable,
)
from mo_api.models.reader_report import SectionEvidenceItem, SlotVerbalization
from mo_api.services import slot_report as sr
from mo_api.services.benchmark_backfill import fetch_notes, parse_rows
from mo_api.services.method_comparison_render import render_comparison_markdown

pytestmark = pytest.mark.write_first

EVIDENCE = {
    "ev-bench": ("web", "https://bench.example/hnsw", "glove-100: Approach Recall QPS hnswlib(n=800) 0.991 881.752 annoy(k=10) 0.902 1210.5"),
    "ev-lic-a": ("repo_file", "https://github.com/o/alpha", "License header: Apache License"),
    "ev-lic-b": ("repo_file", "https://github.com/o/beta", "License header: MIT License"),
    "ev-risk": ("model_inference", "https://github.com/o/alpha", "[risks] score=0.55: ABI risk in bindings."),
    "ev-web": ("web", "https://faun.dev/x", "Graph indexes reach higher recall at the same speed."),
}


def _item(eid):
    kind, uri, text = EVIDENCE[eid]
    return SectionEvidenceItem(evidence_id=eid, reader_ref="E01", source_type=SourceType(kind),
                               source_uri=uri, quote_or_summary=text)


def _row(cid, topic, eids, label="fact"):
    return {"claim_id": cid, "topic": topic, "evidence_ids": eids, "label": label,
            "relationship": "support", "requires_user_review": False}


def _cell(column, value, eids, *, dataset="glove-100", hardware="未说明", setting=None, metric="Recall"):
    cond = MeasurementConditions(metric=metric, unit="ratio", dataset=dataset, hardware=hardware,
                                 measured_by="third_party", setting=setting)
    return ComparisonCell(column=column, value=value, status="filled", source="model",
                          evidence_ids=eids, conditions=cond)


def _table(two_rows_metrics: bool = False):
    alpha = ComparisonRow(method_id="m-a", name="alpha", cells=[
        ComparisonCell(column="core_idea", value="图索引", status="filled", source="model", evidence_ids=["ev-web"]),
        _cell("metric_accuracy", "0.991", ["ev-bench"], setting="n=800"),
        ComparisonCell(column="metric_speed", value="", status="not_reported", source="model"),
    ])
    beta_cells = [ComparisonCell(column="core_idea", value="树索引", status="filled", source="model", evidence_ids=["ev-web"])]
    if two_rows_metrics:
        beta_cells.append(_cell("metric_accuracy", "0.902", ["ev-bench"], setting="n=800"))
    beta = ComparisonRow(method_id="m-b", name="beta", cells=beta_cells)
    return MethodComparisonTable(rows=[alpha, beta])


def _outline():
    plans = [SimpleNamespace(section_key=key, purpose=f"讲清{key}", questions=["怎样验证？"]) for key in sr.SECTION_ORDER]
    return SimpleNamespace(
        chapter_plans=plans,
        central_question="alpha 和 beta 选哪个？",
        learning_objectives=["能够解释两者差别"],
        prerequisite_concepts=["近似最近邻"],
        common_misconceptions=["把评分当实测"],
        evidence_gap_summary=["缺少同条件实测", "缺少 22 项资料的关系"],
        core_terms=["alpha", "beta"],
    )


def _inputs(table):
    shared = [
        _row("c-lic-a", "License header: Apache License", ["ev-lic-a"]),
        _row("c-lic-b", "License header: MIT License", ["ev-lic-b"]),
        _row("c-web", "Graph indexes reach higher recall at the same speed.", ["ev-web"]),
        _row("c-risk", "alpha / risks: ABI risk in bindings.", ["ev-risk"], label="inference"),
    ]
    catalogs = {key: {f"E{i}": dict(r) for i, r in enumerate(shared, start=1)} for key in sr.SECTION_ORDER}
    packets = {key: SimpleNamespace(evidence=[_item(e) for e in EVIDENCE]) for key in sr.SECTION_ORDER}
    return dict(outline=_outline(), catalogs=catalogs, packets=packets, table=sr.normalize_table(table))


def _all_sentences(docs):
    for key, doc in docs.items():
        for block in doc.blocks:
            for s in block.sentences:
                yield key, block, s


def test_v2_evidence_items_are_keyed_by_id():
    """SectionEvidencePacketV2 stores EvidenceItem, which has id and no evidence_id."""
    stored = []
    for eid in EVIDENCE:
        kind, uri, text = EVIDENCE[eid]
        stored.append(EvidenceItem(
            id=eid,
            task_id="t-v2",
            source_type=SourceType(kind),
            source_uri=uri,
            quote_or_summary=text,
            strength=EvidenceStrength.MEDIUM,
            created_at=datetime(2026, 10, 15, tzinfo=timezone.utc),
        ))
    inputs = _inputs(_table())
    inputs["packets"] = {key: SimpleNamespace(evidence=tuple(stored)) for key in sr.SECTION_ORDER}
    plan = sr.build_plan(**inputs)
    templates = [slot.template for chapter in plan.chapters.values() for slot in chapter.slots]
    assert any("alpha 采用 Apache License" in text for text in templates)
    assert sr.evidence_record_id(stored[0]) == stored[0].id


def test_each_fact_has_one_owner_and_table_numbers_stay_in_comparison():
    plan = sr.build_plan(**_inputs(_table()))
    owners = {}
    for key, ch in plan.chapters.items():
        for slot in ch.slots:
            if slot.kind == "fact" and slot.owner_key and not slot.owner_key.startswith("summary"):
                assert slot.owner_key not in owners, (slot.owner_key, owners.get(slot.owner_key), key)
                owners[slot.owner_key] = key
    assert owners["c-risk"] == "gaps_and_contradictions"
    assert owners["c-lic-a"] == "research_landscape"
    assert any(k.startswith("table:") and v == "method_comparison" for k, v in owners.items())


def test_template_report_has_no_unsourced_numbers_and_no_cross_chapter_repeats():
    inputs = _inputs(_table())
    plan = sr.build_plan(**inputs)
    docs, traces = sr.template_docs(plan)
    sourced = {n for _k, (_t, _u, text) in EVIDENCE.items() for n in sr.numbers_in(text)}
    for key, _block, sentence in _all_sentences(docs):
        extra = [n for n in sr.numbers_in(sentence.text) if n not in sourced]
        assert not extra, (key, sentence.text)
    assert "22" not in " ".join(s.text for _k, _b, s in _all_sentences(docs))  # unsourced outline number dropped
    assert sr.cross_chapter_repeats(docs) == []
    assert all(t.source == "template" for t in traces)


def test_table_never_shows_unspecified_conditions():
    table = sr.normalize_table(_table())
    md = render_comparison_markdown(table, reader_ref={})
    assert "未说明" not in md and "0.991" in md


@pytest.mark.parametrize(
    "two_rows, expected",
    [(False, "conditional"), (True, "conditional")],
)
def test_conclusion_status_is_computed_from_evidence(two_rows, expected):
    plan = sr.build_plan(**_inputs(_table(two_rows)))
    assert plan.status == expected  # hardware missing -> not comparable -> never "supported"
    # the status lead sentence was removed (P1); the status still drives the quick-read verdict
    assert sr.STATUS_ZH[plan.status]


def test_status_supported_only_with_comparable_metrics_and_no_gaps():
    table = _table(True)
    for row in table.rows:
        for cell in row.cells:
            if cell.conditions is not None:
                cell.conditions = cell.conditions.model_copy(update={"hardware": "i7"})
    facts = [sr.Slot("s", "method_comparison", "fact", "x。", refs=["E1"])]
    assert sr.conclusion_status(table, facts, gap_count=0, contradiction_count=0)[0] == "supported"
    assert sr.conclusion_status(table, facts, gap_count=1, contradiction_count=0)[0] == "conditional"
    assert sr.conclusion_status(None, [], gap_count=0, contradiction_count=0)[0] == "insufficient"


def test_decision_rules_refuse_to_rank_a_single_measurement():
    rules = sr.decision_rules(sr.normalize_table(_table()))
    accuracy = next(r for r in rules if "精度" in r["scenario"])
    assert accuracy["choice"] == "暂不下结论" and "beta" in accuracy["why"]


def _verbalize(plan, section, sentences, lead=None, seen=None):
    response = SlotVerbalization.model_validate({
        "lead": lead or [], "paragraphs": [{"sentences": sentences}],
    })
    return sr.apply_verbalization(plan, section, response, _outline(), seen_free_text=seen)


def test_model_sentence_checks_replace_only_the_bad_sentence():
    plan = sr.build_plan(**_inputs(_table()))
    ch = plan.chapters["research_landscape"]
    facts = [s for s in ch.body if s.refs]
    good, bad = facts[0], facts[1]
    doc, traces = _verbalize(plan, "research_landscape", [
        {"text": "简单说，" + good.template, "slot_ids": [good.slot_id]},
        {"text": bad.template.rstrip("。") + "，比 FAISS 快 37 倍。", "slot_ids": [bad.slot_id]},
        {"text": "这证明了它在所有场景都更好。", "slot_ids": []},
    ])
    text = "".join(b.text() for b in doc.blocks)
    assert "简单说" in text and bad.template in text
    assert "37" not in text and "FAISS" not in text and "证明了" not in text
    reasons = {t.reason.split(":")[0] for t in traces if t.reason}
    assert {"number", "overclaim"} <= reasons
    assert any(t.source == "llm" for t in traces)


def test_uncovered_slots_are_appended_and_repeated_explanations_rejected():
    plan = sr.build_plan(**_inputs(_table()))
    seen = ["先说这一章要解决什么问题。"]
    doc, traces = _verbalize(plan, "research_landscape", [], lead=[{"text": "先说这一章要解决什么问题。", "slot_ids": []}], seen=seen)
    text = "".join(b.text() for b in doc.blocks)
    for slot in plan.chapters["research_landscape"].body:
        if slot.refs and not slot.template.endswith(sr._EN_STUB):
            assert slot.template in text
        if slot.template.endswith(sr._EN_STUB):
            assert slot.template not in text  # unparaphrased English excerpts are not printed
    assert "先说这一章" not in text
    assert any(t.reason == "repeat" for t in traces)


def test_benchmark_backfill_is_silent_on_failure_and_parses_rows():
    async def boom(url, timeout):
        raise OSError("blocked")

    async def slow(url, timeout):
        await asyncio.sleep(5)
        return ""

    async def ok(url, timeout):
        return "hnswlib(M=16) 0.95 1200.5\nannoy(k=10) 0.80 300"

    assert asyncio.run(fetch_notes(["hnswlib"], urls=["https://x"], fetch=boom)) == []
    assert asyncio.run(fetch_notes(["hnswlib"], urls=["https://x"], timeout_s=0.05, fetch=slow)) == []
    notes = asyncio.run(fetch_notes(["hnswlib", "annoy"], urls=["https://x"], fetch=ok))
    assert {n["method"] for n in notes} == {"hnswlib", "annoy"} and notes[0]["source_url"] == "https://x"
    assert parse_rows("nothing here", ["hnswlib"]) == []


def test_progress_knows_the_new_step_names():
    from mo_api.services import report_progress as rp

    for name in ("slot_build", "section_verbalize", "claim_stance_check", "section_write_cited"):
        assert name in rp._STAGE_PHASE
    assert "section_verbalize" in rp._SECTION_STAGE_RANGES


def test_no_template_sentence_is_empty_or_unterminated():
    plan = sr.build_plan(**_inputs(_table()))
    docs, _ = sr.template_docs(plan)
    for _key, _block, sentence in _all_sentences(docs):
        assert sentence.text.strip()
    assert not re.search(r"。。|\.。", "".join(s.text for _k, _b, s in _all_sentences(docs)))


def test_doc_boilerplate_collapse_rewrites_sentences_and_traces():
    from mo_api.services.write_first import Block, SectionDoc, Sentence
    from mo_api.models.reader_report import NarrativeSentenceField

    texts = [
        "MO 对代码和文档做静态推断，给 hnswlib 的「可复现性」打了 0.70 分（满分一分），这一分数未经实测。",
        "MO 对代码和文档做静态推断，给 hnswlib 的「文档完整度」0.60 分（满分一分），这一分数未经实测。",
    ]
    doc = SectionDoc(
        section_key="experiment_plan",
        blocks=[Block(field=NarrativeSentenceField.PARAGRAPH, key="p1", sentences=[Sentence(text=t) for t in texts])],
    )
    traces = [sr.SentenceTrace(section_key="experiment_plan", text=texts[1], slot_ids=["s2"], source="llm")]
    changed = sr.collapse_doc_boilerplate({"experiment_plan": doc}, traces)
    assert len(changed) == 1
    assert doc.blocks[0].sentences[1].text == "hnswlib 的「文档完整度」得 0.60 分。"
    assert traces[0].text == "hnswlib 的「文档完整度」得 0.60 分。"
    assert doc.blocks[0].sentences[0].text == texts[0]


def test_zh_dimension_keys_replaces_internal_keys():
    from mo_api.services.slot_report import zh_dimension_keys
    assert zh_dimension_keys("就「research_value」而言") == "就「研究价值」而言"
    assert zh_dimension_keys("MIT License") == "MIT License"


def test_trim_inner_restatement():
    from types import SimpleNamespace as N
    from mo_api.services import slot_report as sr
    from mo_api.services.slot_report import NarrativeSentenceField
    a = "查询时走 searchKnn，从顶层入口点贪心下降到底层，每层做带候选队列的贪心近邻搜索，最后返回 top-k 结果。"
    b = "查询时调用 searchKnn，从顶层入口点开始贪心下降至底层，在每一层执行带候选队列的贪心近邻搜索，最终返回 top-k 结果。"
    s = N(text=a + b)
    doc = N(blocks=[N(field=NarrativeSentenceField.PARAGRAPH, sentences=[s])])
    assert sr.trim_inner_restatements({"research_landscape": doc})
    assert s.text == a


def test_drop_empty_source_mentions_removes_stub_sentences() -> None:
    from types import SimpleNamespace

    from mo_api.services import slot_report as sr

    s1 = SimpleNamespace(text="zilliz.com 的一份英文资料也讨论了这一主题，原文见依据链接。medium.com 的一份英文资料同样讨论了这一主题。这两处线索指向的是同一类讨论，但都只是外部资料。")
    s2 = SimpleNamespace(text="hnswlib 的召回率为 0.991。")
    block = SimpleNamespace(field=None, sentences=[s1, s2])
    doc = SimpleNamespace(blocks=[block])
    dropped = sr.drop_empty_source_mentions({"research_landscape": doc})
    assert len(dropped) == 3
    assert [s.text for s in block.sentences] == ["hnswlib 的召回率为 0.991。"]


def test_normalize_table_carries_unit_for_bare_number() -> None:
    from mo_api.models.method_comparison import ComparisonCell, MeasurementConditions
    from mo_api.services import slot_report as sr

    cell = ComparisonCell(column="metric_speed", value="881.752", status="filled", source="model", evidence_ids=["e"],
                          conditions=MeasurementConditions(metric="QPS", unit="QPS", dataset="未在证据中说明", hardware="未在证据中说明"))
    table = SimpleTable = None
    from types import SimpleNamespace

    row = SimpleNamespace(cells=[cell], model_copy=lambda update: SimpleNamespace(cells=update["cells"]))
    table = SimpleNamespace(rows=[row], model_copy=lambda update: SimpleNamespace(rows=update["rows"]))
    out = sr.normalize_table(table).rows[0].cells[0]
    assert out.value == "881.752 QPS"
    assert out.conditions.dataset is None and out.conditions.hardware is None
