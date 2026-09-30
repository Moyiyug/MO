"""Production-builder chain for method comparison.

The fixture still records the historical empty observation. The live builder
now supplies owner claims for validated scores. A separate input with no
validated score evidence stays empty and is not sent.
"""

from __future__ import annotations

import hashlib
import inspect
import json
from pathlib import Path

import pytest
from sqlmodel import Session

from mo_api.models.enums import SourceType
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.report_chapter_support import compile_chapter_support
from mo_api.services.report_research_contract import freeze_research_contract
from mo_api.services.report_support_catalog import build_support_catalog
from mo_api.storage.research_artifact_repository import ResearchArtifactRepository
from mo_api.tests.helpers.report_production_case import (
    FIXTURE_ROOT,
    PACKET_FIXTURE,
    RETRY_FIXTURE,
    build_production_case,
    build_unsupported_production_case,
    input_digest,
    load_fixture,
)

NODE_PREFIX = (
    "apps/api/mo_api/tests/integration/test_report_packet_production_chain.py::"
)
_LEDGER = (
    Path(__file__).resolve().parents[5]
    / "docs"
    / "maintenance"
    / "smoke-remediation"
    / "issues.json"
)
_HISTORICAL_STATUS = {
    "SMOKE-IDENTITY-ALIAS": "verified",
    "SMOKE-NUMERIC-METRIC": "verified",
    "SMOKE-V2-NUMERIC-EMPTY": "verified",
    "SMOKE-CROSS-LANG": "open",
    "SMOKE-STALE-DRAFT": "verified",
    "SMOKE-MISSING-BINDING": "verified",
    "SMOKE-PROPOSAL-AS-RESULT": "verified",
    "SMOKE-DUPLICATE-JSON": "verified",
    "SMOKE-PARTIAL-REPO-SET": "verified",
    "SMOKE-RESEARCH-REQUIREMENT": "verified",
    "SMOKE-RUN-LOG-GAP": "verified",
    "SMOKE-READER-MODE": "verified",
    "SMOKE-V2-PACKET-FALLBACK": "verified",
}
_HISTORICAL_VERIFICATION = {
    "SMOKE-IDENTITY-ALIAS": "T0 replay",
    "SMOKE-NUMERIC-METRIC": "T0 replay",
    "SMOKE-V2-NUMERIC-EMPTY": "T0 replay",
    "SMOKE-CROSS-LANG": "S8 offline validator 2026-10-01; supported paraphrase passes the real validator; status remains open",
    "SMOKE-STALE-DRAFT": "T0 replay",
    "SMOKE-MISSING-BINDING": "T0 replay",
    "SMOKE-PROPOSAL-AS-RESULT": "T10B focused pytest 2026-09-27",
    "SMOKE-DUPLICATE-JSON": "T0 replay",
    "SMOKE-PARTIAL-REPO-SET": "T10B focused pytest 2026-09-27",
    "SMOKE-RESEARCH-REQUIREMENT": "T0 replay",
    "SMOKE-RUN-LOG-GAP": "S3 2026-09-28; RUN_LOG_MISSING when evidence has no run log, and a real run log clears that code",
    "SMOKE-READER-MODE": "T10A focused pytest 2026-09-27",
    "SMOKE-V2-PACKET-FALLBACK": "T1 focused pytest and three-mode gate",
}
_RPT_OWNERS = {
    "RPT-001": "S1、S3",
    "RPT-002": "S2、S3",
    "RPT-003": "S2、S3",
    "RPT-004": "S1、S3",
    "RPT-005": "S4、S5",
    "RPT-006": "S6",
    "RPT-007": "S4、S5",
    "RPT-008": "S7",
    "RPT-009": "S7",
    "RPT-010": "S3",
    "RPT-011": "S9",
    "RPT-012": "S4–S6",
    "RPT-013": "S5",
    "RPT-014": "S5",
    "RPT-015": "S8",
    "RPT-016": "S10",
    "RPT-017": "S0、S11",
}
_FAITHFUL_CVNETS = "https://github.com/apple-aiml-research/ml-cvnets"
_FICTIONAL_CVNETS = "https://github.com/facebookresearch/CVNets"


@pytest.fixture
def production_case(engine):
    return build_production_case(engine)


def test_production_builder_reproduces_empty_method_comparison_and_gap_catalogs(
    production_case,
) -> None:
    spec = load_fixture(PACKET_FIXTURE)
    case = production_case
    assert "mo.db" not in str(case.engine.url)
    assert case.task_id == spec["minimal_input"]["task_id"]
    assert case.task_id != spec["source_ref"]["task_id"]
    assert case.gateway.send_count == 0
    assert [item.repo_url for item in case.context.repo_cards] == [
        item["url"] for item in spec["minimal_input"]["repos"]
    ]
    assert _FAITHFUL_CVNETS in case.context.task.repo_urls
    assert _FICTIONAL_CVNETS not in case.context.task.repo_urls
    sources = {item.source_type for item in case.context.evidence_items}
    assert sources == {SourceType.REPO_FILE, SourceType.MODEL_INFERENCE, SourceType.WEB}
    assert case.context.evidence_items
    assert all(item.source_type is not SourceType.RUN_LOG for item in case.context.evidence_items)

    with Session(case.engine) as session:
        stored = ResearchArtifactRepository(session).list_latest_set(case.task_id)
    assert set(stored) == set(ArtifactType)
    assert all(item.version == 1 for item in stored.values())
    method = stored[ArtifactType.METHOD_ASSESSMENT]
    assert len(method.payload.methods) == 3
    assert len(method.claims) == 3
    assert all(item.repo_url for item in method.payload.methods)
    assert all(item.comparison_evidence for item in method.payload.methods)
    assert all(item.comparison_evidence[0].claim_id for item in method.payload.methods)
    evidence_map = stored[ArtifactType.EVIDENCE_MAP]
    assert any(gap.code == "RUN_LOG_MISSING" for gap in evidence_map.payload.coverage_gaps)
    assert evidence_map.payload.unresolved_questions
    assert case.context.repo_cards
    assert case.context.evidence_items
    owner_ids = {claim.id for claim in method.claims}
    assert owner_ids.isdisjoint({claim.id for claim in evidence_map.claims})

    contract = freeze_research_contract(case.context)
    catalog = build_support_catalog(contract, stored, case.context.evidence_items)
    preflight = compile_chapter_support(contract, catalog)
    assert preflight.disposition == "bounded"
    assert preflight.issue_codes == ()
    comparison_entries = [
        entry
        for entry in catalog.entries
        if entry.criterion_id == "technical_route" and entry.label is not None
        and entry.label.value == "inference"
    ]
    assert len(comparison_entries) == 3
    assert {entry.object_refs for entry in comparison_entries} == {
        (url,) for url in case.context.task.repo_urls
    }
    assert all(
        "method_comparison.selection" not in entry.affected_requirement_ids
        for entry in comparison_entries
    )
    selection = [
        entry
        for entry in catalog.entries
        if "method_comparison.selection" in entry.affected_requirement_ids
    ]
    assert len(selection) == 1
    assert selection[0].kind == "proposal"
    assert selection[0].allowed_uses == ("planned_action",)
    assert set(selection[0].depends_on) == {entry.support_id for entry in comparison_entries}
    comparison = next(
        chapter for chapter in preflight.chapters if chapter.section_key == "method_comparison"
    )
    gaps = next(
        chapter
        for chapter in preflight.chapters
        if chapter.section_key == "gaps_and_contradictions"
    )
    assert comparison.support_ids
    assert comparison.write_disposition == "write"
    assert comparison.blocking_codes == ()
    assert [item.requirement_id for item in comparison.requirements] == [
        "method_comparison.compare",
        "method_comparison.selection",
    ]
    selection_requirement = next(
        item for item in comparison.requirements if item.requirement_id == "method_comparison.selection"
    )
    assert selection_requirement.required_use == "planned_action"
    assert selection_requirement.support_ids
    assert spec["scenarios"]["as_observed"]["method_claim_count"] == 0
    assert spec["scenarios"]["as_observed"]["method_comparison_support_count"] == 0
    assert gaps.support_ids
    assert gaps.write_disposition == "write"
    assert gaps.blocking_codes == ()
    assert any(item.status == "gap" for item in gaps.requirements)
    conclusion = next(
        chapter for chapter in preflight.chapters if chapter.section_key == "conclusion"
    )
    assert conclusion.support_ids
    assert conclusion.write_disposition == "write"
    assert conclusion.blocking_codes == ()
    assert spec["scenarios"]["as_observed"]["scenario"] == "as_observed"
    assert spec["scenarios"]["expected_fix"]["marker_only"] is True


def test_production_builder_supplies_method_comparison(production_case):
    from mo_api.services.report_research_contract import freeze_research_contract
    from mo_api.services.report_support_catalog import build_support_catalog
    from mo_api.services.report_chapter_support import compile_chapter_support
    c = production_case
    contract = freeze_research_contract(c.context)
    catalog = build_support_catalog(contract, c.artifacts, c.context.evidence_items)
    preflight = compile_chapter_support(contract, catalog)
    chapter = next(ch for ch in preflight.chapters if ch.section_key == 'method_comparison')
    assert chapter.support_ids


def test_run_log_gap_is_specific(production_case):
    from mo_api.models.research_artifact import ArtifactType
    gaps = production_case.artifacts[ArtifactType.EVIDENCE_MAP].payload.coverage_gaps
    assert any(gap.code == 'RUN_LOG_MISSING' for gap in gaps)
    assert production_case.context.repo_cards
    assert production_case.context.evidence_items


def test_method_selection_emphasis_uses_the_planned_action_proposal(production_case):
    from mo_api.services.report_chapter_support import compile_chapter_support
    from mo_api.services.report_research_contract import freeze_research_contract
    from mo_api.services.report_support_catalog import build_support_catalog

    contract = freeze_research_contract(production_case.context)
    catalog = build_support_catalog(
        contract, production_case.artifacts, production_case.context.evidence_items
    )
    preflight = compile_chapter_support(contract, catalog)
    chapter = next(item for item in preflight.chapters if item.section_key == "method_comparison")
    selection = next(
        item for item in chapter.requirements if item.requirement_id == "method_comparison.selection"
    )
    assert selection.required_use == "planned_action"
    assert selection.support_ids
    produced = next(
        entry
        for entry in catalog.entries
        if "method_comparison.selection" in entry.affected_requirement_ids
    )
    assert produced.kind == "proposal"
    assert produced.allowed_uses == ("planned_action",)
    assert produced.support_id in chapter.support_ids
    assert not any(
        "method_comparison.selection" in entry.affected_requirement_ids
        for entry in catalog.entries
        if entry.kind == "claim"
    )


async def test_recording_gateway_counts_recipe_digest_and_sends(production_case) -> None:
    gateway = production_case.gateway
    messages = [{"role": "user", "content": "synthetic"}]
    assert gateway.send_count == 0
    assert await gateway.complete_recipe("report.section", messages) == ""
    assert gateway.send_count == 1
    assert gateway.sends[0].recipe_id == "report.section"
    assert gateway.sends[0].input_digest == input_digest(messages)
    assert await gateway.complete_recipe("report.outline", messages) == ""
    assert gateway.send_count == 2
    assert gateway.sends[1].recipe_id == "report.outline"
    assert gateway.sends[1].input_digest == gateway.sends[0].input_digest


def test_mixed_retry_sequence_keeps_observed_shape_apart_from_expected_fix() -> None:
    spec = load_fixture(RETRY_FIXTURE)
    observed = spec["scenarios"]["as_observed"]
    expected = spec["scenarios"]["expected_fix"]
    assert observed["scenario"] == "as_observed"
    assert expected["scenario"] == "expected_fix"
    assert expected["marker_only"] is True
    assert observed["reservation_state"] == "unknown"
    assert observed["reservation_count_for_section"] == 3
    assert observed["transport_request_state"] == "response_recorded"
    assert observed["transport_count_for_section"] == 6
    assert observed["repair_strategy_count"] == 0
    assert observed["recovery_code"] == "GENERATION_INTERNAL_ERROR"
    assert observed["recovery_boundary_count"] == 3
    assert observed["section_status"] == "needs_review"
    assert observed["report_operation_status"] == "running"
    assert observed["research_operation_status"] == "needs_review"
    assert observed["report_snapshot_count"] == 0
    assert spec["source_ref"]["recipe_id"] == "report.section"
    assert spec["source_ref"]["section_key"] == "method_comparison"
    serialized = json.dumps(spec)
    assert "response_body" not in serialized
    assert "interrupt_id" not in serialized


def test_production_manifest_binds_hash_scenario_and_cvnets_url() -> None:
    manifest = load_fixture("manifest.json")
    chain = manifest["production_chain"]
    assert chain["source_task_id"] == "5b82785d9da24ee98a3b4ca4176ec6c9"
    assert chain["code_version"] == "e432b6d46f916458b640beec980574ca21c0ebc0"
    assert chain["faithful_cvnets_url"] == _FAITHFUL_CVNETS
    assert chain["fictional_cvnets_url"] == _FICTIONAL_CVNETS
    assert chain["fictional_fixtures_not_replay"] == [
        "three_repo_replay.json",
        "chapter_coverage.json",
    ]
    functions = {
        name
        for name, value in inspect.getmembers(
            inspect.getmodule(test_production_manifest_binds_hash_scenario_and_cvnets_url)
        )
        if name.startswith("test_") and inspect.isfunction(value)
    }
    scenarios_by_fixture: dict[str, set[str]] = {}
    for case in chain["cases"]:
        node_name = case["pytest_node_id"].split("::", 1)[1]
        assert case["pytest_node_id"] == NODE_PREFIX + node_name
        assert node_name in functions
        assert case["issue_ids"]
        assert case["source_ref"]
        assert case["fixture_sha256"] == _sha256(case["fixture"])
        assert case["scenario"] in {"as_observed", "expected_fix"}
        scenarios_by_fixture.setdefault(case["fixture"], set()).add(case["scenario"])
        assert case["fixture"] not in chain["fictional_fixtures_not_replay"]
    assert scenarios_by_fixture[PACKET_FIXTURE] == {"as_observed", "expected_fix"}
    assert scenarios_by_fixture[RETRY_FIXTURE] == {"as_observed", "expected_fix"}
    packet = json.dumps(load_fixture(PACKET_FIXTURE))
    assert _FAITHFUL_CVNETS in packet
    assert _FICTIONAL_CVNETS not in packet
    for name in chain["fictional_fixtures_not_replay"]:
        fictional = (FIXTURE_ROOT / name).read_text(encoding="utf-8")
        assert _FICTIONAL_CVNETS in fictional
        assert "5b82785d9da24ee98a3b4ca4176ec6c9" not in fictional


def test_rpt_ledger_splits_verification_without_rewriting_history() -> None:
    ledger = json.loads(_LEDGER.read_text(encoding="utf-8"))
    rows = {item["issue_id"]: item for item in ledger["issues"]}
    for issue_id, status in _HISTORICAL_STATUS.items():
        row = rows[issue_id]
        assert row["status"] == status
        assert row["last_verification_ref"] == _HISTORICAL_VERIFICATION[issue_id]
        only_unit = bool(row["test_node_ids"]) and all(
            "/tests/unit/" in node for node in row["test_node_ids"]
        )
        if status == "verified" and not only_unit:
            assert row["verification_level"] == "unit_verified"
        else:
            assert row["verification_level"] == "integration_pending"
    assert rows["SMOKE-V2-PACKET-FALLBACK"]["verification_level"] == "integration_pending"
    for issue_id, owner in _RPT_OWNERS.items():
        row = rows[issue_id]
        assert row["status"] == "open"
        assert row["verification_level"] == "integration_pending"
        assert row["owner_task"] == owner
        assert row["last_verification_ref"]
    assert set(_RPT_OWNERS) <= set(rows)


class _CountingStages:
    """Production-entry stand-in. Counts outline and section sends on the gateway."""

    def __init__(self, gateway) -> None:
        from mo_api.tests.unit.test_reader_report_pipeline import FakeStages

        self._stages = FakeStages()
        self.gateway = gateway

    def identity(self, stage_name: str):
        return self._stages.identity(stage_name)

    async def plan_outline(self, context, artifact_summaries, **kwargs):
        await self.gateway.complete_recipe(
            "report.outline",
            [{"role": "user", "content": "outline"}],
        )
        return await self._stages.plan_outline(context, artifact_summaries)

    async def repair_outline(self, outline, context, artifact_summaries, **kwargs):
        await self.gateway.complete_recipe(
            "report.outline",
            [{"role": "user", "content": "outline-repair"}],
        )
        return outline

    async def write_section(self, outline, packet, **kwargs):
        await self.gateway.complete_recipe(
            "report.section",
            [{"role": "user", "content": packet.section_key}],
        )
        return await self._stages.write_section(outline, packet, **kwargs)

    async def review_grounding(self, payload):
        return await self._stages.review_grounding(payload)

    async def review_pedagogy(self, payload):
        return await self._stages.review_pedagogy(payload)

    async def edit(self, outline, drafts):
        return await self._stages.edit(outline, drafts)


def _recipe_sends(gateway, recipe_id: str) -> int:
    return sum(1 for send in gateway.sends if send.recipe_id == recipe_id)


def _pipeline(session, case, stages):
    from mo_api.services.reader_report_pipeline import ReaderReadyReportPipeline
    from mo_api.tests.unit.test_reader_report_pipeline import _PassValidator

    return ReaderReadyReportPipeline(
        session,
        context=case.context,
        artifacts=case.artifacts,
        operation_key=f"{case.task_id}:reader-ready:s1",
        stages=stages,
        validator=_PassValidator(),
    )


@pytest.mark.asyncio
async def test_empty_production_packet_blocks_generation_before_any_send(
    engine, monkeypatch
) -> None:
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.services.report_chapter_support import UNWRITABLE_PUBLIC_MESSAGE

    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "v2",
    )
    case = build_unsupported_production_case(engine)
    stages = _CountingStages(case.gateway)
    with Session(case.engine) as session:
        with pytest.raises(ReaderReportPipelineError) as caught:
            await _pipeline(session, case, stages).generate(case.task_id)
    assert caught.value.failure_code == "EMPTY_SUPPORT_PACKET"
    assert caught.value.request_state == "not_sent"
    assert str(caught.value) == UNWRITABLE_PUBLIC_MESSAGE
    assert _recipe_sends(case.gateway, "report.outline") == 0
    assert _recipe_sends(case.gateway, "report.section") == 0
    assert case.gateway.send_count == 0


@pytest.mark.asyncio
async def test_empty_production_packet_blocks_recovery_reentry_before_any_send(
    engine, monkeypatch
) -> None:
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.workflows.nodes.report_writer import _recovery_failure_code

    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "v2",
    )
    case = build_unsupported_production_case(engine)
    stages = _CountingStages(case.gateway)
    with Session(case.engine) as session:
        with pytest.raises(ReaderReportPipelineError) as first:
            await _pipeline(session, case, stages).generate(case.task_id)
        with pytest.raises(ReaderReportPipelineError) as second:
            await _pipeline(session, case, stages).generate(case.task_id)
    assert first.value.failure_code == "EMPTY_SUPPORT_PACKET"
    assert second.value.failure_code == "EMPTY_SUPPORT_PACKET"
    assert _recovery_failure_code(second.value) == "EVIDENCE_INSUFFICIENT"
    assert _recovery_failure_code(second.value) != "GENERATION_INTERNAL_ERROR"
    assert case.gateway.send_count == 0


def _sha256(name: str) -> str:
    digest = hashlib.sha256((FIXTURE_ROOT / name).read_bytes()).hexdigest()
    return f"sha256:{digest}"
