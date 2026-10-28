"""M2: soft clarifications take effect downstream; paper-only mode."""

from mo_api.models.plan import ReportRubric
from mo_api.services.evidence_gate import gap_ratio_for
from mo_api.services.research_directives import directive_block
from mo_api.workflows.nodes.paper_research import _build_deep_research_questions
from mo_api.workflows.nodes.plan_builder import build_plan_from_state


def _state(**kw):
    base = {
        "task_id": "t1",
        "goal": "比较三种扩散模型加速采样方法",
        "repo_urls": [],
        "paper_urls": ["https://arxiv.org/abs/2206.00927"],
        "output_language": "zh",
        "template": "method_selection",
        "permissions": {"allow_repo_clone": True, "allow_web_search": False},
        "clarification_answers": {},
    }
    base.update(kw)
    return base


def _plan(state):
    return build_plan_from_state(state).model_dump(mode="json")


def test_paper_only_plan_has_no_repo_steps_or_gate():
    plan = _plan(_state(research_mode="paper_only"))
    nodes = [s["node_id"] for s in plan["proposed_steps"]]
    assert "repo_ingest" not in nodes and "code_understanding" not in nodes
    assert "reproducibility" not in nodes
    assert "paper_research" in nodes and "report_writer" in nodes
    assert plan["research_mode"] == "paper_only"
    assert not any("仓库" in u for u in plan["unknowns"])


def test_unanswered_questions_become_defaults_and_assumptions():
    plan = _plan(_state(research_mode="paper_only"))
    q = {x["id"]: x for x in plan["clarifying_questions"]}
    assert q["research_focus"]["recommended_answer"] == "方法原理与机制"
    assert plan["research_directives"]["focus_key"] == "mechanism"
    assert any("默认值" in a for a in plan["assumptions"])


def test_user_answer_overrides_default_and_reaches_questions():
    plan = _plan(_state(
        research_mode="paper_only",
        clarification_answers={"research_focus": "实验结果与可复现性"},
        clarification_sources={"research_focus": "user"},
    ))
    d = plan["research_directives"]
    assert d["focus_key"] == "results"
    assert "研究重点: 实验结果与可复现性" in plan["confirmed_context"]
    qs = _build_deep_research_questions("goal", [], directives=d)
    assert "实验结果" in qs[1]
    assert not any("代码里对照" in x for x in qs)


def test_contract_fields_flow_into_directives():
    plan = _plan(_state(research_contract={
        "research_question": "DPM-Solver 在 10 步内是否优于 DDIM？",
        "must_cover": ["FID"],
        "assumptions": ["只看图像生成"],
    }))
    d = plan["research_directives"]
    assert d["research_question"].startswith("DPM-Solver")
    assert "DPM-Solver" in directive_block(d)
    qs = _build_deep_research_questions("goal", [], directives=d)
    assert "DPM-Solver" in qs[0] and any("FID" in x for x in qs)
    assert any("开题契约" in a for a in plan["assumptions"])


def test_rubric_weights_normalize_and_literature_gap():
    r = ReportRubric(weights={"a": 2, "b": 2})
    assert r.weights == {"a": 0.5, "b": 0.5}
    assert gap_ratio_for("literature_review") == 0.40


def test_approve_request_normalizes_relative_rubric_weights():
    import pytest
    from pydantic import ValidationError

    from mo_api.models.plan import ApprovePlanRequest

    req = ApprovePlanRequest(rubric_weights={"reproducibility": 2, "documentation": 2})
    assert req.rubric_weights == {"reproducibility": 0.5, "documentation": 0.5}
    assert ApprovePlanRequest(rubric_weights=None).rubric_weights is None
    for bad in ({"reproducibility": -1, "documentation": 2}, {"reproducibility": 0}):
        with pytest.raises(ValidationError):
            ApprovePlanRequest(rubric_weights=bad)
