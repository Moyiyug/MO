"""Explicit MO-native task-to-report acceptance using real production adapters.

The test is skipped unless ``MO_RUN_LIVE_TASK_FLOW_TESTS=1``.  It starts from
TaskCreate with no seed repositories, performs a real GitHub search for MO's
built-in RAG research direction, ingests selected public repositories, runs
the ExecuteMode research graph, and persists a reader-ready Chinese report.
RAG is only the stable product canary here; production report prompts and
quality gates remain driven by the current task and evidence, not this topic.
"""

from __future__ import annotations

import asyncio
import os
import re
from collections import Counter
from pathlib import Path

import pytest
from sqlmodel import Session, select

from mo_api.adapters.model_gateway.gateway import get_model_gateway
from mo_api.adapters.model_gateway.recipes import get_recipe
from mo_api.adapters.repo_discovery.base import RepoDiscoveryAdapter
from mo_api.adapters.repo_discovery.github_search_adapter import GitHubSearchAdapter
from mo_api.adapters.repo_ingest.gitingest_adapter import GitingestAdapter
from mo_api.models.enums import NodeStatus
from mo_api.models.reader_report import (
    GlobalEditResult,
    GroundingReview,
    NarrativeSectionDraft,
    ReaderReportOutline,
    SectionEvidencePacket,
)
from mo_api.models.report_generation_stage import ReportGenerationStageStatus
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.artifact_validation import collect_artifact_evidence_ids
from mo_api.services.reader_report_renderer import ReaderReadyReportRenderer
from mo_api.services.reader_report_validation import narrative_section_fingerprint
from mo_api.storage.report_v3_repository import (
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
)
from mo_api.storage.repositories import EventRepository, EvidenceRepository, RepoCardRepository
from mo_api.storage.research_artifact_repository import ResearchArtifactRepository
from mo_api.storage.tables import ReportGenerationStageTable
from mo_api.tests.live_acceptance_artifacts import (
    write_task_flow_acceptance_artifacts,
)


pytestmark = [
    pytest.mark.live_model,
    pytest.mark.skipif(
        os.getenv("MO_RUN_LIVE_TASK_FLOW_TESTS") != "1",
        reason="set MO_RUN_LIVE_TASK_FLOW_TESTS=1 for approved MO full-flow tests",
    ),
]


_ARTIFACT_DIR = (
    Path(__file__).resolve().parents[5]
    / ".superpowers"
    / "sdd"
    / "live-deepseek-full-task"
)
_SELECTED_REPOS = (
    "https://github.com/langchain-ai/langchain",
    "https://github.com/deepset-ai/haystack",
)
_REPORT_ROUTES = {
    "report.outline",
    "report.section",
    "report.grounding",
    "report.pedagogy",
    "report.editor",
}
_DRAFT_STAGE_NAMES = {
    "section_write",
    "section_grounding_regeneration",
    "section_pedagogy_regeneration",
}
_LOGICAL_CALL_BUDGET = 80


class _LogicalCallBudgetExceeded(RuntimeError):
    """Fail closed before issuing a provider call beyond the accepted bound."""


class _CountingGateway:
    def __init__(self, delegate, *, budget: int = _LOGICAL_CALL_BUDGET) -> None:
        self._delegate = delegate
        self.store = delegate.store
        self.max_retries = delegate.max_retries
        self.timeout_seconds = delegate.timeout_seconds
        self.allow_legacy_reader_fallback = getattr(
            delegate, "allow_legacy_reader_fallback", False
        )
        self.budget = budget
        self.calls: Counter[str] = Counter()

    @property
    def total_calls(self) -> int:
        return sum(self.calls.values())

    def select(self, **kwargs):
        return self._delegate.select(**kwargs)

    def resolve_role(self, role):
        return self._delegate.resolve_role(role)

    async def complete_recipe(self, recipe_id, messages, **kwargs):
        if self.total_calls >= self.budget:
            raise _LogicalCallBudgetExceeded("logical call budget exhausted")
        profile = self.resolve_role(get_recipe(recipe_id).role)
        self.calls[profile.id] += 1
        return await self._delegate.complete_recipe(recipe_id, messages, **kwargs)

    async def complete(self, profile, messages, **kwargs):
        if self.total_calls >= self.budget:
            raise _LogicalCallBudgetExceeded("logical call budget exhausted")
        self.calls[profile.id] += 1
        return await self._delegate.complete(profile, messages, **kwargs)


class _CountingDiscoveryAdapter(RepoDiscoveryAdapter):
    def __init__(self, delegate: RepoDiscoveryAdapter) -> None:
        self.delegate = delegate
        self.search_calls = 0
        self.query_count = 0
        self.result_count = 0

    async def search(self, queries, *, per_query=5, limit=15):
        self.search_calls += 1
        self.query_count += len(queries)
        result = await self.delegate.search(
            queries,
            per_query=per_query,
            limit=limit,
        )
        self.result_count += len(result)
        return result

    async def resolve_repo(self, full_name: str):
        return await self.delegate.resolve_repo(full_name)

    async def search_by_name(self, brand: str, *, limit: int = 3):
        return await self.delegate.search_by_name(brand, limit=limit)

    async def inspect_structure(self, full_name: str):
        return await self.delegate.inspect_structure(full_name)


class _CountingRepoIngestAdapter:
    def __init__(self, delegate) -> None:
        self.delegate = delegate
        self.calls = 0
        self.file_count = 0
        self.content_bytes = 0
        self.code_repositories: set[str] = set()

    async def ingest(self, repo_url: str, *, token: str | None = None):
        digest = await self.delegate.ingest(repo_url, token=token)
        self.calls += 1
        self.file_count += len(digest.content)
        self.content_bytes += sum(
            len(value.encode("utf-8", errors="ignore"))
            for value in digest.content.values()
        )
        if any(
            path.casefold().endswith((".py", ".ts", ".tsx", ".js", ".jsx"))
            for path in digest.content
        ):
            self.code_repositories.add(repo_url)
        return digest


def _draft_markdown(drafts: dict[str, NarrativeSectionDraft]) -> str:
    parts: list[str] = ["# 润色前章节草稿"]
    for key in CANONICAL_SECTION_KEYS:
        draft = drafts[key]
        parts.extend([f"\n## {draft.title}", "", draft.lead])
        parts.extend(paragraph.text for paragraph in draft.paragraphs)
        if draft.teaching_examples:
            parts.extend(
                ["", "### 教学示例", *[f"- {item}" for item in draft.teaching_examples]]
            )
        if draft.misconception_corrections:
            parts.extend(
                [
                    "",
                    "### 常见误解",
                    *[f"- {item}" for item in draft.misconception_corrections],
                ]
            )
    return "\n\n".join(parts).strip() + "\n"


def _cjk_text(value: str) -> str:
    return "".join(re.findall(r"[\u3400-\u9fff]", value))


async def _wait_for_report(client, task_id: str, *, timeout_seconds: float = 1200) -> str:
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while asyncio.get_running_loop().time() < deadline:
        response = await client.get(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        status = response.json()["status"]
        if status in {"REPORT_DRAFT", "FAILED"}:
            return status
        await asyncio.sleep(0.5)
    raise AssertionError("MO task-to-report acceptance timed out")


@pytest.mark.asyncio
async def test_mo_builtin_rag_task_runs_to_edited_chinese_report(
    client,
    engine,
    monkeypatch,
) -> None:
    """Prove the native MO research and report-polishing chain really runs."""

    gateway = _CountingGateway(get_model_gateway())
    discovery = _CountingDiscoveryAdapter(GitHubSearchAdapter())
    ingest = _CountingRepoIngestAdapter(GitingestAdapter())

    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_discovery.get_model_gateway",
        lambda: gateway,
    )
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_discovery.get_repo_discovery_adapter",
        lambda: discovery,
    )
    monkeypatch.setattr(
        "mo_api.services.execution_service.get_model_gateway",
        lambda: gateway,
    )
    monkeypatch.setattr(
        "mo_api.services.execution_service.GitingestAdapter",
        lambda: ingest,
    )
    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.get_model_gateway",
        lambda: gateway,
    )

    for recipe_id in _REPORT_ROUTES:
        profile = gateway.resolve_role(get_recipe(recipe_id).role)
        assert profile is not None and profile.provider == "deepseek"

    create = await client.post(
        "/api/tasks",
        json={
            "goal": (
                "RAG 架构调研：比较主流开源框架的核心抽象、检索流程、"
                "静态可复现性与适用边界，并形成面向本科生和研究生的中文学习报告。"
            ),
            "repo_urls": [],
            "paper_urls": [],
            "output_language": "zh",
            "template": "method_selection",
            "permissions": {
                "allow_repo_clone": True,
                "allow_web_search": False,
                "allow_smoke_test": False,
                "allow_dependency_install": False,
                "max_runtime_minutes": 30,
            },
        },
    )
    assert create.status_code == 201, create.text
    task_id = create.json()["task_id"]

    plan_response = await client.post(f"/api/tasks/{task_id}/plan")
    assert plan_response.status_code == 200, plan_response.text
    plan = plan_response.json()
    candidate_urls = {
        item["repo_url"] for item in plan.get("repo_candidates", [])
    }
    assert set(_SELECTED_REPOS) <= candidate_urls
    assert discovery.search_calls == 1
    assert discovery.query_count >= 1
    assert discovery.result_count >= 1

    selection = await client.post(
        f"/api/tasks/{task_id}/repo-candidates",
        json={"selected_repo_urls": list(_SELECTED_REPOS)},
    )
    assert selection.status_code == 200, selection.text

    required_questions = [
        question
        for question in plan.get("clarifying_questions", [])
        if question.get("required") and not question.get("answer")
    ]
    if required_questions:
        clarification = await client.post(
            f"/api/tasks/{task_id}/clarifications",
            json={
                "answers": [
                    {
                        "question_id": question["id"],
                        "answer": "核心抽象、检索流程、静态可复现性与学习价值",
                    }
                    for question in required_questions
                ]
            },
        )
        assert clarification.status_code == 200, clarification.text

    approval = await client.post(
        f"/api/tasks/{task_id}/approve-plan",
        json={"disabled_step_ids": []},
    )
    assert approval.status_code == 200, approval.text
    assert approval.json()["status"] == "PLAN_APPROVED"

    execute = await client.post(f"/api/tasks/{task_id}/execute")
    assert execute.status_code == 200, execute.text
    assert execute.json()["status"] == "EXECUTING"
    assert await _wait_for_report(client, task_id) == "REPORT_DRAFT"

    with Session(engine) as session:
        events = EventRepository(session).list_since(task_id, 0)
        completed_nodes = {
            event.node for event in events if event.status is NodeStatus.COMPLETED
        }
        expected_nodes = {
            "repo_ingest",
            "code_understanding",
            "paper_research",
            "reproducibility",
            "sandbox_runner",
            "comparison_builder",
            "report_writer",
        }
        assert expected_nodes <= completed_nodes

        repo_cards = RepoCardRepository(session).list_by_task(task_id)
        evidence = EvidenceRepository(session).list_by_task(task_id)
        artifacts = ResearchArtifactRepository(session).list_latest_set(task_id)
        snapshot = ReportSnapshotRepository(session).get_latest(task_id)
        assert len(repo_cards) == len(_SELECTED_REPOS)
        assert {card.repo_url for card in repo_cards} == set(_SELECTED_REPOS)
        assert evidence
        assert set(artifacts) == set(ArtifactType)
        assert snapshot is not None
        assert snapshot.reader_ready is True
        assert snapshot.output_language.value == "zh"
        assert [section.key for section in snapshot.sections] == list(
            CANONICAL_SECTION_KEYS
        )
        assert all(_cjk_text(section.markdown) for section in snapshot.sections)

        evaluation = ReportQualityEvaluationRepository(session).get_for_snapshot(
            snapshot.id
        )
        assert evaluation is not None
        assert evaluation.evaluator_version == "deterministic-v1"
        assert evaluation.deterministic_gate_passed is True

        stage_rows = list(
            session.exec(
                select(ReportGenerationStageTable)
                .where(ReportGenerationStageTable.task_id == task_id)
                .order_by(
                    ReportGenerationStageTable.created_at,
                    ReportGenerationStageTable.id,
                )
            ).all()
        )
        completed_stage_rows = [
            row
            for row in stage_rows
            if row.status == ReportGenerationStageStatus.COMPLETED.value
        ]
        route_counts = Counter(row.logical_route for row in completed_stage_rows)
        assert _REPORT_ROUTES <= set(route_counts)
        assert all(route_counts[route] >= 1 for route in _REPORT_ROUTES)
        assert all(
            gateway.store.by_id(row.model_profile_id).provider == "deepseek"
            for row in completed_stage_rows
            if row.logical_route in _REPORT_ROUTES
        )

        editor_rows = [
            row
            for row in completed_stage_rows
            if row.stage_name == "constrained_editor"
            and row.structured_output is not None
        ]
        assert len(editor_rows) == 1
        editor_row = editor_rows[0]
        edit_result = GlobalEditResult.model_validate(editor_row.structured_output)
        edited = {
            draft.section_key: draft
            for draft in edit_result.edited_section_drafts
        }
        assert set(edited) == set(CANONICAL_SECTION_KEYS)
        assert edit_result.change_summary.strip()

        pre_edit: dict[str, NarrativeSectionDraft] = {}
        for key in CANONICAL_SECTION_KEYS:
            rows = [
                row
                for row in completed_stage_rows
                if row.section_key == key
                and row.stage_name in _DRAFT_STAGE_NAMES
                and row.created_at <= editor_row.created_at
                and row.structured_output is not None
            ]
            assert rows
            pre_edit[key] = NarrativeSectionDraft.model_validate(
                rows[-1].structured_output
            )

        changed_section_keys = [
            key
            for key in CANONICAL_SECTION_KEYS
            if narrative_section_fingerprint(pre_edit[key])
            != narrative_section_fingerprint(edited[key])
        ]
        assert changed_section_keys, "constrained editor made no material draft change"

        snapshot_sections = {section.key: section for section in snapshot.sections}
        for key in CANONICAL_SECTION_KEYS:
            visible_lead = _cjk_text(edited[key].lead)
            assert len(visible_lead) >= 8
            assert visible_lead[:8] in _cjk_text(snapshot_sections[key].markdown)

        assert ingest.calls == len(_SELECTED_REPOS)
        assert ingest.file_count >= len(_SELECTED_REPOS)
        assert ingest.content_bytes > 0
        assert ingest.code_repositories == set(_SELECTED_REPOS)
        assert gateway.total_calls <= _LOGICAL_CALL_BUDGET
        assert gateway.total_calls >= 20
        assert all(
            gateway.store.by_id(profile_id).provider == "deepseek"
            for profile_id in gateway.calls
        )

        outline_rows = [
            row
            for row in completed_stage_rows
            if row.stage_name == "outline_candidate"
            and row.structured_output is not None
        ]
        assert outline_rows
        outline = ReaderReportOutline.model_validate(
            outline_rows[-1].structured_output
        )
        packets: dict[str, SectionEvidencePacket] = {}
        for key in CANONICAL_SECTION_KEYS:
            packet_rows = [
                row
                for row in completed_stage_rows
                if row.stage_name == "evidence_packet"
                and row.section_key == key
                and row.structured_output is not None
            ]
            assert packet_rows
            packets[key] = SectionEvidencePacket.model_validate(
                packet_rows[-1].structured_output
            )
        assert snapshot.conclusion_status is not None
        reconstructed = ReaderReadyReportRenderer().render(
            task_id=task_id,
            template=snapshot.report_template,
            artifacts=artifacts,
            outline=outline,
            drafts=edited,
            conclusion_status=snapshot.conclusion_status,
            section_evidence_counts={
                key: len(packets[key].evidence)
                for key in CANONICAL_SECTION_KEYS
            },
            generation_provenance=snapshot.provenance,
        )
        assert reconstructed.markdown == snapshot.markdown
        assert [
            section.model_dump(mode="json")
            for section in reconstructed.sections
        ] == [
            section.model_dump(mode="json")
            for section in snapshot.sections
        ]

        post_edit_rows = [
            row
            for row in completed_stage_rows
            if row.stage_name == "grounding_review_post_edit"
            and row.structured_output is not None
        ]
        assert len(post_edit_rows) == 1
        post_edit_review = GroundingReview.model_validate(
            post_edit_rows[0].structured_output
        )
        assert post_edit_review.review_stage == "post_edit"

        provider_counts: Counter[str] = Counter()
        for profile_id, count in gateway.calls.items():
            profile = gateway.store.by_id(profile_id)
            assert profile is not None
            provider_counts[profile.provider] += count
        expected_index_evidence_ids = {
            evidence_id
            for artifact in artifacts.values()
            for evidence_id in collect_artifact_evidence_ids(artifact)
        } & {item.id for item in evidence}

        summary: dict[str, object] = {
            "schema_version": 1,
            "task_status": "REPORT_DRAFT",
            "research_direction": "builtin_rag_framework_comparison",
            "selected_repository_count": len(_SELECTED_REPOS),
            "github_search_calls": discovery.search_calls,
            "github_query_count": discovery.query_count,
            "github_result_count": discovery.result_count,
            "repository_ingest_calls": ingest.calls,
            "ingested_file_count": ingest.file_count,
            "ingested_code_repository_count": len(ingest.code_repositories),
            "ingested_content_bytes": ingest.content_bytes,
            "completed_nodes": sorted(expected_nodes),
            "evidence_count": len(evidence),
            "artifact_count": len(artifacts),
            "model_logical_call_count": gateway.total_calls,
            "model_provider_call_counts": dict(sorted(provider_counts.items())),
            "report_route_call_counts": {
                route: route_counts[route] for route in sorted(_REPORT_ROUTES)
            },
            "editor_changed_section_count": len(changed_section_keys),
            "editor_changed_section_keys": sorted(changed_section_keys),
            "post_edit_grounding_completed": True,
            "evidence_index_item_count": 0,
            "evidence_index_version_pinned": False,
            "quality_evaluator": evaluation.evaluator_version,
            "deterministic_gate_passed": evaluation.deterministic_gate_passed,
            "report_version": snapshot.version,
            "reader_ready": snapshot.reader_ready,
            "output_language": snapshot.output_language.value,
        }
        pre_edit_markdown = _draft_markdown(pre_edit)
        final_markdown = snapshot.markdown

    report_response = await client.get(f"/api/tasks/{task_id}/report")
    assert report_response.status_code == 200, report_response.text
    assert report_response.json()["markdown"] == final_markdown
    evidence_index = await client.get(
        f"/api/tasks/{task_id}/report/versions/{summary['report_version']}/evidence-index"
    )
    assert evidence_index.status_code == 200, evidence_index.text
    evidence_index_body = evidence_index.json()
    evidence_index_ids = {
        item["evidence_id"] for item in evidence_index_body["items"]
    }
    assert evidence_index_body["task_id"] == task_id
    assert evidence_index_body["report_version"] == summary["report_version"]
    assert evidence_index_body["snapshot_id"] == snapshot.id
    assert evidence_index_body["items"]
    assert evidence_index_ids == expected_index_evidence_ids
    assert all(
        item["artifact_references"]
        and item["reader_ref"].startswith("E")
        for item in evidence_index_body["items"]
    )
    assert evidence_index_body["later_versions"] == []
    summary["evidence_index_item_count"] = len(evidence_index_body["items"])
    summary["evidence_index_version_pinned"] = True

    write_task_flow_acceptance_artifacts(
        _ARTIFACT_DIR,
        summary=summary,
        pre_edit_report=pre_edit_markdown,
        final_report=final_markdown,
        acceptance_note=(
            "MO-native live acceptance completed from task creation through "
            "real repository research and constrained report editing."
        ),
    )
