"""Service-layer facade used by Agent domain tools (PRD F-016/F-017)."""

from __future__ import annotations

from typing import Any

from sqlmodel import Session

from ..models.agent import AgentToolError, AgentToolResult
from ..models.enums import TaskStatus
from ..models.plan import (
    ApprovePlanRequest,
    ClarificationAnswer,
    ClarificationsRequest,
)
from ..models.report_v3 import RegenerateArtifactRequest, RegenerateSectionRequest
from ..models.research_artifact import ArtifactType
from ..models.task import TaskCreateRequest
from ..storage.repositories import EvidenceRepository, TaskRepository
from ..storage.report_v3_repository import (
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
)
from ..storage.research_artifact_repository import ResearchArtifactRepository
from .execution_service import ExecutionService
from .plan_service import PlanService
from .report_service import ReportService
from .report_v3_regeneration import ReportV3Error, ResearchReportRegenerationService
from .task_service import TaskService


_SUCCESS_PRESENTATIONS: dict[str, tuple[str, str]] = {
    "task_manage.create_task": (
        "A research task was created in PlanMode.",
        "Review the generated plan before approval.",
    ),
    "task_manage.get_task": (
        "The current research task was read.",
        "Review the task state and continue with its required action.",
    ),
    "task_manage.list_tasks": (
        "The available research tasks were listed.",
        "Select a task to inspect or continue.",
    ),
    "plan_manage.get_plan": (
        "The latest research plan was read.",
        "Review the plan and provide clarification or approval as required.",
    ),
    "plan_manage.submit_clarifications": (
        "The requested plan clarifications were submitted.",
        "Review the updated plan before approval.",
    ),
    "plan_manage.approve_plan": (
        "The research plan approval was recorded.",
        "Continue with the task state reported by the workflow.",
    ),
    "plan_manage.request_replan": (
        "A controlled replanning request was recorded.",
        "Review the regenerated plan before approval.",
    ),
    "execution_manage.start_execution": (
        "The approved research workflow was started.",
        "Monitor execution status and respond to any approval request.",
    ),
    "execution_manage.get_execution_status": (
        "The current execution status was read.",
        "Continue according to the reported workflow state.",
    ),
    "execution_manage.resolve_step_approval": (
        "The execution-step decision was recorded.",
        "Monitor the resumed workflow for its next state.",
    ),
    "research_read.list_evidence": (
        "The task evidence index was read.",
        "Review the linked evidence before drawing conclusions.",
    ),
    "research_read.scout_papers": (
        "A bounded paper scout round was recorded into the evidence ledger.",
        "Review new evidence IDs, then regenerate the related report section if needed.",
    ),
    "research_read.search_repositories": (
        "GitHub repositories matching the query were listed.",
        "Use only these repository URLs; say a repository is unknown when it is not listed.",
    ),
    "research_read.get_artifacts": (
        "The latest research artifacts were read.",
        "Review artifact provenance and evidence links.",
    ),
    "research_read.get_artifact_version": (
        "The requested research artifact version was read.",
        "Review its provenance and linked evidence.",
    ),
    "research_read.compare_artifact_versions": (
        "The requested artifact versions were compared.",
        "Review the controlled version differences.",
    ),
    "report_manage.get_report": (
        "The current research report was read.",
        "Review its claims, evidence, and quality status.",
    ),
    "report_manage.get_quality": (
        "The current report quality evaluation was read.",
        "Resolve any blocking quality issue before confirmation.",
    ),
    "report_manage.request_regeneration": (
        "The versioned report regeneration completed.",
        "Review the new version and its quality evaluation.",
    ),
    "report_manage.confirm_report": (
        "The evidence-gated report confirmation was recorded.",
        "Review the final task state and exported report.",
    ),
}


def _success(
    action: str,
    data: Any,
    *,
    task_id: str | None = None,
    evidence_ids: list[str] | None = None,
) -> AgentToolResult[dict[str, Any]]:
    if hasattr(data, "model_dump"):
        value = data.model_dump(mode="json")
    elif isinstance(data, dict):
        value = data
    elif isinstance(data, list):
        value = {
            "items": [
                item.model_dump(mode="json") if hasattr(item, "model_dump") else item
                for item in data
            ]
        }
    else:
        value = {"value": data}
    summary, next_action = _SUCCESS_PRESENTATIONS.get(
        action,
        (
            "The controlled research action completed.",
            "Review the resulting task state before continuing.",
        ),
    )
    value = {**value, "summary": summary}
    return AgentToolResult[dict[str, Any]](
        ok=True,
        data=value,
        task_id=task_id,
        evidence_ids=evidence_ids or [],
        next_action=next_action,
    )


def _failure(
    code: str,
    message: str,
    resolution: str,
    *,
    task_id: str | None = None,
    retryable: bool = False,
) -> AgentToolResult[dict[str, Any]]:
    return AgentToolResult[dict[str, Any]](
        ok=False,
        task_id=task_id,
        evidence_ids=[],
        error=AgentToolError(
            code=code,
            message=message,
            resolution=resolution,
            retryable=retryable,
        ),
    )


class AgentDomainServiceFacade:
    def __init__(
        self,
        *,
        session: Session,
        execution_service: ExecutionService | None,
        plan_service: PlanService | None = None,
    ) -> None:
        self.session = session
        self.task_service = TaskService(session)
        self.plan_service = plan_service or PlanService(session)
        self.execution_service = execution_service

    async def invoke(
        self,
        action: str,
        arguments: dict[str, Any],
        *,
        mutation_id: str | None = None,
    ) -> AgentToolResult[dict[str, Any]]:
        arguments = dict(arguments)
        if mutation_id is not None and "idempotency_key" in arguments:
            arguments["idempotency_key"] = mutation_id
        task_id = arguments.get("task_id")
        try:
            if action == "task_manage.create_task":
                payload = dict(arguments)
                payload.pop("idempotency_key", None)
                task = self.task_service.create_task(
                    TaskCreateRequest.model_validate(payload),
                    idempotency_key=mutation_id,
                )
                return _success(
                    action,
                    {"task_id": task.task_id, "status": task.status.value},
                    task_id=task.task_id,
                )
            if action == "task_manage.get_task":
                return _success(action, self.task_service.get_task(task_id), task_id=task_id)
            if action == "task_manage.list_tasks":
                page = self.task_service.page_tasks(
                    limit=arguments["limit"], offset=arguments["offset"]
                )
                return _success(action, page)
            if action == "plan_manage.get_plan":
                return _success(action, self.plan_service.get_latest_plan(task_id), task_id=task_id)
            if action == "plan_manage.submit_clarifications":
                request = ClarificationsRequest(
                    answers=[ClarificationAnswer.model_validate(item) for item in arguments["answers"]]
                )
                return _success(
                    action,
                    self.plan_service.submit_clarifications(task_id, request),
                    task_id=task_id,
                )
            if action == "plan_manage.approve_plan":
                plan, status = self.plan_service.approve(
                    task_id,
                    ApprovePlanRequest(
                        rubric_weights=arguments.get("rubric_weights"),
                        disabled_step_ids=arguments.get("disabled_step_ids", []),
                    ),
                )
                if status is TaskStatus.EXECUTING and self.execution_service is not None:
                    await self.execution_service.resume_after_replan(task_id)
                return _success(
                    action,
                    {"plan": plan.model_dump(mode="json"), "status": status.value},
                    task_id=task_id,
                )
            if action == "plan_manage.request_replan":
                task = self.task_service.get_task(task_id)
                if task.status is TaskStatus.EXECUTING and self.execution_service is not None:
                    await self.execution_service.pause_for_replan(
                        task_id, arguments.get("reason") or "agent requested replan"
                    )
                return _success(
                    action,
                    self.plan_service.replan(task_id, arguments.get("reason")),
                    task_id=task_id,
                )
            if action == "execution_manage.start_execution":
                if self.execution_service is None:
                    return _failure(
                        "CAPABILITY_UNAVAILABLE",
                        "Execution service is unavailable",
                        "Retry when the execution service is configured",
                        task_id=task_id,
                        retryable=True,
                    )
                status = await self.execution_service.start(task_id)
                return _success(action, {"status": status.value}, task_id=task_id)
            if action == "execution_manage.get_execution_status":
                task = self.task_service.get_task(task_id)
                return _success(action, {"status": task.status.value}, task_id=task_id)
            if action == "execution_manage.resolve_step_approval":
                if self.execution_service is None:
                    return _failure(
                        "CAPABILITY_UNAVAILABLE",
                        "Execution service is unavailable",
                        "Retry when the execution service is configured",
                        task_id=task_id,
                        retryable=True,
                    )
                await self.execution_service.approve_step(
                    task_id, arguments["step_id"], arguments["approved"]
                )
                return _success(action, {"approved": arguments["approved"]}, task_id=task_id)
            if action == "research_read.search_repositories":
                from ..adapters.repo_discovery.github_search_adapter import GitHubSearchAdapter

                found = await GitHubSearchAdapter().search(
                    [arguments["query"]], per_query=arguments.get("limit", 5), limit=arguments.get("limit", 5)
                )
                return _success(action, {"repositories": [
                    {"repo_name": item.repo_name, "repo_url": item.repo_url, "stars": item.stars,
                     "description": (item.description or "")[:200], "pushed_at": item.pushed_at}
                    for item in found
                ]}, task_id=None)
            if action == "research_read.list_evidence":
                items = EvidenceRepository(self.session).list_by_task(task_id)
                return _success(action, items, task_id=task_id, evidence_ids=[item.id for item in items])
            if action == "research_read.get_artifacts":
                artifacts = ResearchArtifactRepository(self.session).list_latest_set(task_id)
                return _success(
                    action,
                    {kind.value: item.model_dump(mode="json") for kind, item in artifacts.items()},
                    task_id=task_id,
                    evidence_ids=sorted({eid for item in artifacts.values() for eid in item.evidence_ids}),
                )
            if action == "research_read.get_artifact_version":
                kind = ArtifactType(arguments["artifact_type"])
                repository = ResearchArtifactRepository(self.session)
                artifact = (
                    repository.get_latest(task_id, kind)
                    if arguments.get("version") is None
                    else repository.get_version(task_id, kind, arguments["version"])
                )
                if artifact is None:
                    return _failure(
                        "ARTIFACT_NOT_FOUND", "Artifact not found",
                        "Select an available artifact type and version", task_id=task_id,
                    )
                return _success(action, artifact, task_id=task_id, evidence_ids=artifact.evidence_ids)
            if action == "research_read.compare_artifact_versions":
                kind = ArtifactType(arguments["artifact_type"])
                repository = ResearchArtifactRepository(self.session)
                before = repository.get_version(task_id, kind, arguments["from_version"])
                after = repository.get_version(task_id, kind, arguments["to_version"])
                if before is None or after is None:
                    return _failure(
                        "ARTIFACT_NOT_FOUND", "Artifact version not found",
                        "Select two available artifact versions", task_id=task_id,
                    )
                return _success(
                    action,
                    {
                        "from_version": before.version,
                        "to_version": after.version,
                        "before": before.payload.model_dump(mode="json"),
                        "after": after.payload.model_dump(mode="json"),
                    },
                    task_id=task_id,
                )
            if action == "research_read.scout_papers":
                from ..adapters.model_gateway.gateway import get_model_gateway
                from ..services.evidence_service import EvidenceService
                from ..services.papers.run import run_paper_scout

                task = self.task_service.get_task(task_id)
                plan = None
                try:
                    plan = self.plan_service.get_latest_plan(task_id)
                except Exception:
                    plan = None
                plan_version = getattr(plan, "version", None)
                before_ids = {
                    item.id for item in EvidenceRepository(self.session).list_by_task(task_id)
                }
                result = await run_paper_scout(
                    task_id=task_id,
                    plan_version=plan_version,
                    repo_urls=list(task.repo_urls or []),
                    goal=arguments.get("gap_query") or task.goal,
                    gateway=get_model_gateway(),
                    evidence_service=EvidenceService(self.session),
                )
                after_items = EvidenceRepository(self.session).list_by_task(task_id)
                new_ids = [item.id for item in after_items if item.id not in before_ids]
                payload = {
                    "status": getattr(result, "status", None),
                    "skip_reason": getattr(result, "skip_reason", None),
                    "card_count": len(getattr(result, "cards", []) or []),
                    "new_evidence_ids": new_ids,
                    "focus_section": arguments.get("focus_section"),
                    "gap_query": arguments.get("gap_query"),
                }
                if hasattr(result, "model_dump"):
                    payload["result"] = result.model_dump(mode="json")
                return _success(
                    action,
                    payload,
                    task_id=task_id,
                    evidence_ids=new_ids or [item.id for item in after_items],
                )
            if action == "report_manage.get_report":
                report = ReportService(self.session).get_cached_report(task_id)
                if report is None:
                    return _failure(
                        "REPORT_NOT_READY", "Report not found",
                        "Complete the fixed workflow before reading the report", task_id=task_id,
                    )
                return _success(action, report, task_id=task_id)
            if action == "report_manage.get_quality":
                quality = ReportQualityEvaluationRepository(self.session).get_latest_for_task(task_id)
                if quality is None:
                    return _failure(
                        "GENERATION_NEEDS_REVIEW", "Report quality is unavailable",
                        "Generate a Report V3 snapshot first", task_id=task_id,
                    )
                return _success(action, quality, task_id=task_id)
            if action == "report_manage.request_regeneration":
                service = ResearchReportRegenerationService(self.session)
                target_kind = arguments["target_kind"]
                if target_kind == "full":
                    snapshot = await service.regenerate_full(task_id)
                    return _success(action, snapshot, task_id=task_id)
                payload = {
                    "base_version": arguments["base_version"],
                    "feedback": arguments["feedback"],
                    "idempotency_key": arguments["idempotency_key"],
                }
                if arguments.get("feedback_category") is not None:
                    payload["feedback_category"] = arguments["feedback_category"]
                if target_kind == "artifact":
                    result = await service.regenerate_artifact(
                        task_id,
                        ArtifactType(arguments["target_key"]),
                        RegenerateArtifactRequest.model_validate(payload),
                    )
                else:
                    result = await service.regenerate_section(
                        task_id,
                        arguments["target_key"],
                        RegenerateSectionRequest.model_validate(payload),
                    )
                return _success(action, result, task_id=task_id)
            if action == "report_manage.confirm_report":
                status = ReportService(self.session).confirm_report(
                    task_id, snapshot_version=arguments.get("snapshot_version")
                )
                return _success(action, {"status": status.value}, task_id=task_id)
            return _failure(
                "TOOL_NOT_FOUND", "Domain action is not registered",
                "Select a registered domain action", task_id=task_id,
            )
        except ReportV3Error as exc:
            return _failure(exc.code, exc.message, exc.next_action, task_id=task_id)
        except Exception as exc:
            message = str(exc).lower()
            code = "TASK_STATE_CONFLICT" if "cannot" in message or "status" in message else "DOMAIN_ACTION_FAILED"
            return _failure(
                code,
                "The domain service rejected the requested action",
                "Inspect the current task state and resolve its next required action",
                task_id=task_id,
            )
