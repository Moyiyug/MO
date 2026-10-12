"""Enforce mode: a malformed grounding regeneration falls back to the reviewed drafts."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from mo_api.services import reader_report_pipeline as pipeline
from mo_api.services.reader_report_pipeline import ReaderReportPipelineError, _ledger_may_adjudicate
from mo_api.services.report_budget import ReportBudgetExceeded
from mo_api.services.report_generation_failure import failure_for_budget, failure_for_output


def _mode(monkeypatch, mode: str) -> None:
    monkeypatch.setattr(
        pipeline, "get_settings", lambda: SimpleNamespace(report_evidence_gate_mode=mode)
    )


def _format_error() -> ReaderReportPipelineError:
    return ReaderReportPipelineError(
        "bounded revision omitted a location",
        failure=failure_for_output(stage_name="section_grounding_regeneration", section_key="method_comparison"),
    )


def test_format_failure_is_adjudicated_in_enforce(monkeypatch):
    _mode(monkeypatch, "enforce")
    assert _ledger_may_adjudicate(_format_error()) is True


@pytest.mark.parametrize("mode", ["legacy", "shadow"])
def test_other_modes_keep_failing(monkeypatch, mode):
    _mode(monkeypatch, mode)
    assert _ledger_may_adjudicate(_format_error()) is False


def test_budget_failures_still_propagate(monkeypatch):
    _mode(monkeypatch, "enforce")
    budget = ReaderReportPipelineError(
        "budget", failure=failure_for_budget(stage_name="section_grounding_regeneration")
    )
    assert _ledger_may_adjudicate(budget) is False
    wrapped = ReaderReportPipelineError("x", failure=failure_for_output(stage_name="s"))
    wrapped.__cause__ = ReportBudgetExceeded("report budget exhausted")
    assert _ledger_may_adjudicate(wrapped) is False


def test_failures_without_classification_propagate(monkeypatch):
    _mode(monkeypatch, "enforce")
    assert _ledger_may_adjudicate(RuntimeError("boom")) is False


@pytest.mark.asyncio
async def test_one_malformed_section_keeps_the_other_revisions(monkeypatch):
    _mode(monkeypatch, "enforce")
    calls: list[str] = []

    async def write_sections(*, only, existing, stage_name, **kwargs):
        key = only[0]
        calls.append(key)
        if key == "method_comparison":
            raise _format_error()
        return {**existing, key: f"revised-{key}"}

    fake = SimpleNamespace(
        _write_sections=write_sections,
        context=SimpleNamespace(task=SimpleNamespace(task_id="t1")),
    )
    drafts, skipped = await pipeline.ReaderReadyReportPipeline._regenerate_with_ledger_fallback(
        fake,
        only=["conclusion", "method_comparison", "decision_path"],
        existing={"conclusion": "old", "method_comparison": "old", "decision_path": "old"},
        stage_name="section_grounding_regeneration",
    )
    assert calls == ["conclusion", "method_comparison", "decision_path"]
    assert skipped == ["method_comparison"]
    assert drafts == {
        "conclusion": "revised-conclusion",
        "method_comparison": "old",
        "decision_path": "revised-decision_path",
    }


@pytest.mark.asyncio
async def test_legacy_mode_still_raises_from_the_helper(monkeypatch):
    _mode(monkeypatch, "legacy")

    async def write_sections(**kwargs):
        raise _format_error()

    fake = SimpleNamespace(_write_sections=write_sections, context=None)
    with pytest.raises(ReaderReportPipelineError):
        await pipeline.ReaderReadyReportPipeline._regenerate_with_ledger_fallback(
            fake, only=["conclusion"], existing={}, stage_name="section_grounding_regeneration",
        )


def test_v2_sentence_issues_drop_ledger_adjudicated_codes_only_in_enforce(monkeypatch):
    issues = [SimpleNamespace(code="CLAIM_EVIDENCE_REQUIRED"), SimpleNamespace(code="ASSERTION_KIND_MISMATCH"),
              SimpleNamespace(code="NUMERIC_SOURCE_CONTEXT_MISSING")]
    _mode(monkeypatch, "enforce")
    assert [i.code for i in pipeline._without_ledger_adjudicated(issues)] == ["ASSERTION_KIND_MISMATCH"]
    _mode(monkeypatch, "legacy")
    assert pipeline._without_ledger_adjudicated(issues) == issues


def test_pedagogy_regeneration_uses_the_ledger_fallback():
    import inspect

    from mo_api.services import reader_report_pipeline as module

    source = inspect.getsource(module)
    call = source.index('stage_name="section_pedagogy_regeneration"')
    assert "_regenerate_with_ledger_fallback(" in source[call - 200:call]
