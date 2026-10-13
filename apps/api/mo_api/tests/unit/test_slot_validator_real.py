"""Real rejections from task fcbff7ae35de4358bb77d70c4fcff50f (slot_trace, 2026-10-12)."""
from types import SimpleNamespace

from mo_api.models.reader_report import SlotVerbalization
from mo_api.services import slot_report as sr

STMT = "按 MO 对代码和文档的静态推断，hnswlib 的「适用场景」得分 0.85（满分一分，未经实测）。"


def _plan():
    slot = sr.Slot(slot_id="S7-15e42f4d83", section_key="decision_path", kind="fact", template=STMT,
                   refs=["E1"], numbers=["0.85"], entities=sorted(sr.latin_terms(STMT) | {"pytest", "python", "apache"}))
    ch = sr.ChapterPlan(section_key="decision_path", title="选型路径", lead=[], body=[slot], lists=[])
    chapters = {k: sr.ChapterPlan(section_key=k, title=k, lead=[], body=[], lists=[]) for k in sr.SECTION_ORDER}
    chapters["decision_path"] = ch
    return sr.SlotPlan(chapters=chapters, catalogs={}, status="conditional", status_reasons=[], decisions=[],
                       allowed_numbers={"0.85"})


def _apply(sentences):
    response = SlotVerbalization.model_validate({"paragraphs": [{"sentences": [
        {"text": t, "slot_ids": ["S7-15e42f4d83"]} for t in sentences]}]})
    failures = []
    _doc, traces = sr.apply_verbalization(_plan(), "decision_path", response, SimpleNamespace(core_terms=[], chapter_plans=[]),
                                          failures=failures)
    return traces, failures


def test_digit_free_explanation_of_a_fact_is_a_support_sentence_not_a_template():
    traces, failures = _apply([
        "MO 推断 hnswlib 的「适用场景」得分为 0.85（满分一分，尚未实测）。",
        "入口、示例和测试都齐全，意味着照着文档就能把流程搭起来，这也是它在复现难度上被评得相对友好的原因。",
    ])
    assert [t.source for t in traces] == ["llm", "llm"]
    assert traces[1].reason == "support"
    assert not failures


def test_real_errors_still_fail_number_and_entity_and_overclaim():
    for bad in ("hnswlib 的「适用场景」得分 0.9（满分一分，未经实测）。",
                "hnswlib 和 faiss 的「适用场景」得分 0.85（满分一分，未经实测）。",
                "hnswlib 的「适用场景」得分 0.85，证明了它在所有场景都更好。"):
        traces, failures = _apply([bad])
        assert failures and traces[-1].source == "template", bad


def test_digit_free_sentence_with_unknown_name_is_not_accepted_as_support():
    traces, failures = _apply(["hnswlib 的「适用场景」得分 0.85（满分一分）。", "它比 faiss 更适合小规模场景。"])
    assert all(t.reason != "support" for t in traces)


def test_adjacent_restatement_detected_but_other_entity_kept():
    from mo_api.services.slot_report import _restates

    a = ("用户通过 C++ 头文件或 Python 绑定构造 HierarchicalNSW 索引对象，搭起多层 HNSW 图结构；查询时走 searchKnn，"
         "从顶层入口点贪心下降到底层，每层做带候选队列的贪心近邻搜索，最后返回 top-k 结果。")
    b = "查询时调用 searchKnn，从顶层入口点开始贪心下降至底层，在每一层执行带候选队列的贪心近邻搜索，最终返回 top-k 结果。"
    assert _restates(a, b)
    assert not _restates("hnswlib 采用 Apache License。", "annoy 采用 Apache License。")


def test_outline_repair_drops_unknown_chapter_keys():
    from mo_api.models.reader_report import ReaderReportOutlineRepair

    r = ReaderReportOutlineRepair.model_validate({"central_question": None, "chapter_repairs": [
        {"section_key": "Problem Framing", "required_ideas": None, "covered_learning_objectives": [], "required_claim_ids": None},
        {"section_key": "chapter_x", "required_ideas": None, "covered_learning_objectives": [], "required_claim_ids": None},
    ]})
    assert [c.section_key for c in r.chapter_repairs] == ["problem_framing"]


def test_uncovered_learning_objective_attached_deterministically():
    import json
    from pathlib import Path

    from mo_api.models.reader_report import ReaderReportOutline
    from mo_api.services.reader_report_outline import ReaderReportOutlineFinalizer as F

    raw = json.loads((Path(__file__).parents[1] / "fixtures" / "outline_uncovered_objective.json").read_text())
    outline = ReaderReportOutline.model_validate(raw)
    fixed, added = F.cover_objectives(outline)
    assert added == 1 and F.cover_objectives(fixed)[1] == 0
    assert len(outline.learning_objectives) == len(fixed.learning_objectives)


def test_fill_claim_sources_allows_richest_type_and_picks_claims():
    import json
    from pathlib import Path
    from mo_api.models.reader_report import ReaderReportOutline
    from mo_api.services.reader_report_llm import fill_claim_sources, _usable_claim_ids_by_artifact_type

    raw = json.loads((Path(__file__).parents[1] / "fixtures" / "outline_uncovered_objective.json").read_text())
    outline = ReaderReportOutline.model_validate(raw)
    for ch in outline.chapter_plans:
        ch.allowed_artifact_types = []
        ch.required_claim_ids = []
    summaries = [{"artifact_type": "method_assessment", "claims": [{"id": "c1", "label": "inference", "evidence_ids": ["e1"]}]}]
    assert _usable_claim_ids_by_artifact_type(summaries)
    fixed, changed = fill_claim_sources(outline, summaries)
    assert changed and all("c1" in ch.required_claim_ids for ch in fixed.chapter_plans)
    assert fill_claim_sources(fixed, summaries)[1] == 0


def test_missing_required_ideas_filled_deterministically():
    import json
    from pathlib import Path

    from mo_api.models.reader_report import ReaderReportOutline
    from mo_api.services.reader_report_outline import ReaderReportOutlineFinalizer as F

    raw = json.loads((Path(__file__).parents[1] / "fixtures" / "outline_uncovered_objective.json").read_text())
    for ch in raw["chapter_plans"]:
        ch["required_ideas"] = []
    outline = ReaderReportOutline.model_validate(raw)
    fixed, added = F.fill_required_ideas(outline)
    assert added > 0 and F.fill_required_ideas(fixed)[1] == 0
    assert all(F._has_required_ideas(c.required_ideas) for c in fixed.chapter_plans if c.required_ideas)
