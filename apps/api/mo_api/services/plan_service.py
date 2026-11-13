"""PlanMode 业务编排（M2 mock）。"""

from __future__ import annotations

import re
from typing import Any

from langgraph.types import Command
from sqlmodel import Session

from ..models.enums import PlanStepStatus, TaskStatus
from ..models.execution_control import InterruptKind, InterruptStatus
from ..models.plan import (
    ApprovePlanRequest,
    ClarificationsRequest,
    Plan,
)
from ..models.repo_discovery import RepoCandidate, RepoCandidateListResponse
from ..models.task import TaskResponse
from ..models.validators import RepoUrlError, validate_repo_urls
from ..storage.repositories import (
    PendingInterruptRepository,
    PlanRepository,
    TaskRepository,
)
from ..workflows.graph import get_plan_graph
from ..workflows.state import MOState
from .plan_generation import get_plan_generation_registry
from .state_machine import InvalidTransitionError, ensure_transition
from .task_service import TaskNotFoundError


def _repo_name_from_url(url: str) -> str:
    m = re.search(r"github\.com/([^/]+/[^/?#]+)", url)
    if m:
        return m.group(1).removesuffix(".git")
    return url


class PlanNotFoundError(Exception):
    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        super().__init__(f"plan not found for task: {task_id}")


class PlanConflictError(Exception):
    """计划状态冲突（如无计划即批准、重复批准）。"""


def _has_unanswered_required(plan: Plan) -> bool:
    return any(q.required and not q.answer for q in plan.clarifying_questions)


def _validate_required_clarification_answers(
    plan: Plan, answers: dict[str, str]
) -> None:
    question_ids = {q.id for q in plan.clarifying_questions}
    unknown_ids = sorted(set(answers) - question_ids)
    if unknown_ids:
        raise PlanConflictError(
            f"unknown clarification question_id(s): {', '.join(unknown_ids)}"
        )

    # Soft clarification: a required question with a recommended answer never blocks; the
    # caller fills the default (source=default) before this check.
    missing_required = sorted(
        q.id
        for q in plan.clarifying_questions
        if q.required and not q.answer and q.id not in answers and not q.recommended_answer
    )
    if missing_required:
        raise PlanConflictError(
            f"missing required clarification answer(s): {', '.join(missing_required)}"
        )


def _thread_config(task_id: str, version: int) -> dict[str, Any]:
    return {"configurable": {"thread_id": f"{task_id}:v{version}"}}


# 允许「重新生成计划」的源状态（执行中除外）
_GENERATE_ALLOWED_STATUSES: set[TaskStatus] = {
    TaskStatus.PLANNING,
    TaskStatus.WAITING_USER_CLARIFICATION,
    TaskStatus.REPLANNING,
    TaskStatus.WAITING_USER_APPROVAL,
    TaskStatus.FAILED,
    TaskStatus.PLAN_APPROVED,
    TaskStatus.REVIEW_REQUIRED,
    TaskStatus.REPORT_DRAFT,
    TaskStatus.DONE,
}

# 需先重置回 PLANNING 再生成新计划
_RESET_TO_PLANNING_STATUSES: set[TaskStatus] = {
    TaskStatus.FAILED,
    TaskStatus.PLAN_APPROVED,
    TaskStatus.REVIEW_REQUIRED,
    TaskStatus.REPORT_DRAFT,
    TaskStatus.DONE,
}


class PlanService:
    def __init__(self, session: Session, graph: Any | None = None) -> None:
        self.session = session
        self.task_repo = TaskRepository(session)
        self.plan_repo = PlanRepository(session)
        self.graph = graph or get_plan_graph()

    def _get_task_or_404(self, task_id: str) -> TaskResponse:
        task = self.task_repo.get(task_id)
        if task is None:
            raise TaskNotFoundError(task_id)
        return task

    def _transition_task(self, task_id: str, src: TaskStatus, dst: TaskStatus) -> TaskResponse:
        current = self._get_task_or_404(task_id).status
        if current != src:
            raise InvalidTransitionError(
                f"illegal transition source: expected {src.value}, got {current.value}"
            )
        ensure_transition(current, dst)
        updated = self.task_repo.update_status(task_id, dst)
        if updated is None:
            raise TaskNotFoundError(task_id)
        return updated

    def _build_initial_state(
        self,
        task: TaskResponse,
        clarification_answers: dict[str, str] | None = None,
        clarification_sources: dict[str, str] | None = None,
    ) -> MOState:
        return {
            "task_id": task.task_id,
            "goal": task.goal,
            "repo_urls": task.repo_urls,
            "paper_urls": task.paper_urls,
            "output_language": task.output_language.value,
            "template": task.template,
            "permissions": task.permissions.model_dump(),
            "clarification_answers": clarification_answers or {},
            "clarification_sources": clarification_sources or {},
            "research_mode": getattr(task, "research_mode", "repo") or "repo",
            "research_contract": dict(getattr(task, "research_contract", None) or {}),
        }

    def _run_plan_graph_until_interrupt(
        self, initial_state: MOState, config: dict[str, Any]
    ) -> Plan:
        self.graph.invoke(initial_state, config)
        snapshot = self.graph.get_state(config)
        plan_dict = snapshot.values.get("plan")
        if not plan_dict:
            raise PlanConflictError("plan generation failed: empty plan in graph state")
        return Plan.model_validate(plan_dict)

    def generate(self, task_id: str, *, origin: str = "request") -> Plan:
        """Run the plan graph for ``task_id``.

        At most one run per task is in flight: a second caller (e.g. the form's POST /plan
        arriving while the Agent's background start is running) waits for that run and
        gets its plan instead of generating twice.
        """
        self._get_task_or_404(task_id)
        return get_plan_generation_registry().run_or_join(
            task_id, lambda: self._generate_now(task_id), origin=origin
        )

    def generation_status(self, task_id: str) -> dict[str, Any]:
        """Truthful plan-generation state for the Agent and the plan page.

        state: ``ready`` (a plan exists, nothing running), ``running``, ``failed`` (last run
        in this process failed), ``idle`` (no plan and nothing running: never started, or the
        API restarted mid-run).
        """
        task = self._get_task_or_404(task_id)
        run = get_plan_generation_registry().snapshot(task_id)
        latest = self.plan_repo.get_latest_by_task(task_id)
        state = run["state"]
        if state in {"succeeded", "idle"}:
            state = "ready" if latest is not None else "idle"
        return {
            "task_id": task_id,
            "task_status": task.status.value,
            "state": state,
            "has_plan": latest is not None,
            "plan_version": self.plan_repo.count_by_task(task_id) if latest is not None else None,
            "origin": run["origin"],
            "started_at": run["started_at"],
            "finished_at": run["finished_at"],
            "elapsed_seconds": run["elapsed_seconds"],
            "error": run["error"],
        }

    def ensure_generation(
        self, task_id: str, *, origin: str, retry_failed: bool = True
    ) -> dict[str, Any]:
        """Idempotently make sure a PLANNING task without a plan has a generation running.

        Never regenerates an existing plan and never starts a second run; returns the status
        plus ``started`` (whether this call started the run).
        """
        task = self._get_task_or_404(task_id)
        registry = get_plan_generation_registry()
        started = False
        if (
            task.status in {TaskStatus.PLANNING, TaskStatus.REPLANNING}
            and self.plan_repo.get_latest_by_task(task_id) is None
            and not registry.is_running(task_id)
            and (retry_failed or registry.snapshot(task_id)["state"] != "failed")
        ):
            engine = self.session.get_bind()
            graph = self.graph

            def _run() -> Plan | None:
                with Session(engine) as session:
                    service = PlanService(session, graph=graph)
                    # Re-check inside the claimed run: a request may have finished meanwhile.
                    current = service._get_task_or_404(task_id)
                    existing = service.plan_repo.get_latest_by_task(task_id)
                    if existing is not None or current.status not in {
                        TaskStatus.PLANNING,
                        TaskStatus.REPLANNING,
                    }:
                        return existing
                    return service._generate_now(task_id)

            _, started = registry.start_in_background(task_id, _run, origin=origin)
        status = self.generation_status(task_id)
        status["started"] = started
        return status

    def _generate_now(self, task_id: str) -> Plan:
        task = self._get_task_or_404(task_id)
        current = task.status

        if current not in _GENERATE_ALLOWED_STATUSES:
            raise InvalidTransitionError(
                f"cannot generate plan from status {current.value}"
            )

        if current in _RESET_TO_PLANNING_STATUSES:
            self._transition_task(task_id, current, TaskStatus.PLANNING)
            current = TaskStatus.PLANNING

        if current is TaskStatus.WAITING_USER_APPROVAL:
            self._transition_task(task_id, current, TaskStatus.PLANNING)
            current = TaskStatus.PLANNING

        version = self.plan_repo.count_by_task(task_id) + 1
        config = _thread_config(task_id, version)
        initial = self._build_initial_state(task)
        plan = self._run_plan_graph_until_interrupt(initial, config)
        saved = self.plan_repo.create(
            plan=plan, version=version, thread_id=config["configurable"]["thread_id"]
        )

        if _has_unanswered_required(saved):
            if current is not TaskStatus.WAITING_USER_CLARIFICATION:
                self._transition_task(
                    task_id, current, TaskStatus.WAITING_USER_CLARIFICATION
                )
        elif current is TaskStatus.REPLANNING:
            self._transition_task(task_id, current, TaskStatus.WAITING_USER_APPROVAL)
        elif current is TaskStatus.PLANNING:
            self._transition_task(task_id, current, TaskStatus.WAITING_USER_APPROVAL)
        elif current is TaskStatus.WAITING_USER_CLARIFICATION:
            self._transition_task(
                task_id, current, TaskStatus.WAITING_USER_APPROVAL
            )

        return saved

    def submit_clarifications(
        self, task_id: str, payload: ClarificationsRequest
    ) -> Plan:
        task = self._get_task_or_404(task_id)
        if task.status not in {
            TaskStatus.WAITING_USER_CLARIFICATION,
            TaskStatus.WAITING_USER_APPROVAL,
        }:
            raise InvalidTransitionError(
                f"cannot submit clarifications from status {task.status.value}"
            )

        answers = {a.question_id: a.answer for a in payload.answers}
        latest_plan = self.plan_repo.get_latest_by_task(task_id)
        if latest_plan is None:
            raise PlanNotFoundError(task_id)
        sources = {a.question_id: a.source for a in payload.answers}
        # Keep earlier answers, then fill unanswered required questions with their default.
        for q in latest_plan.clarifying_questions:
            if q.answer and q.id not in answers:
                answers[q.id] = q.answer
                sources[q.id] = q.answer_source or "user"
        _validate_required_clarification_answers(latest_plan, answers)
        for q in latest_plan.clarifying_questions:
            if q.id not in answers and q.required and q.recommended_answer:
                answers[q.id] = q.recommended_answer
                sources[q.id] = "default"

        if task.status is TaskStatus.WAITING_USER_CLARIFICATION:
            self._transition_task(
                task_id, TaskStatus.WAITING_USER_CLARIFICATION, TaskStatus.PLANNING
            )
            task = self._get_task_or_404(task_id)
        elif task.status is TaskStatus.WAITING_USER_APPROVAL:
            self._transition_task(
                task_id, TaskStatus.WAITING_USER_APPROVAL, TaskStatus.PLANNING
            )
            task = self._get_task_or_404(task_id)

        version = self.plan_repo.count_by_task(task_id) + 1
        config = _thread_config(task_id, version)
        initial = self._build_initial_state(
            task, clarification_answers=answers, clarification_sources=sources
        )
        plan = self._run_plan_graph_until_interrupt(initial, config)
        self._transition_task(task_id, TaskStatus.PLANNING, TaskStatus.WAITING_USER_APPROVAL)

        return self.plan_repo.create(
            plan=plan, version=version, thread_id=config["configurable"]["thread_id"]
        )

    def approve(self, task_id: str, edits: ApprovePlanRequest) -> tuple[Plan, TaskStatus]:
        task = self._get_task_or_404(task_id)

        if task.status is TaskStatus.PLAN_APPROVED:
            raise PlanConflictError("plan already approved")

        if task.status is not TaskStatus.WAITING_USER_APPROVAL:
            raise InvalidTransitionError(
                f"cannot approve plan from status {task.status.value}"
            )

        # F-015：进入执行前必须至少有一个待调研仓库（候选选择或种子）
        if not task.repo_urls and getattr(task, "research_mode", "repo") != "paper_only":
            raise PlanConflictError(
                "请先在候选清单中选择至少一个仓库，或在创建任务时提供仓库 URL"
            )

        latest_row = self.plan_repo.get_latest_row(task_id)
        if latest_row is None:
            raise PlanNotFoundError(task_id)

        plan = Plan.model_validate(latest_row.plan_data)

        if edits.expected_plan_id is not None and edits.expected_plan_id != plan.id:
            raise PlanConflictError("计划版本已变化，请读取最新计划后重新审阅")

        if edits.rubric_weights:
            plan.report_rubric.weights = edits.rubric_weights

        if edits.disabled_step_ids:
            disabled = set(edits.disabled_step_ids)
            steps_by_id = {step.id: step for step in plan.proposed_steps}
            unknown = disabled - steps_by_id.keys()
            if unknown:
                raise PlanConflictError(
                    f"unknown plan step ids: {', '.join(sorted(unknown))}"
                )
            locked = [
                steps_by_id[step_id].title
                for step_id in disabled
                if (
                    not steps_by_id[step_id].user_editable
                    or steps_by_id[step_id].node_id == "report_writer"
                )
            ]
            if locked:
                raise PlanConflictError(
                    f"plan steps cannot be disabled: {', '.join(sorted(locked))}"
                )
            for step in plan.proposed_steps:
                if step.id in disabled:
                    step.status = PlanStepStatus.SKIPPED

        config = {"configurable": {"thread_id": latest_row.thread_id}}
        self.graph.invoke(Command(resume={"approved": True}), config)

        bound_approval = edits.expected_plan_id is not None
        if bound_approval:
            # The plan graph only leaves its approval gate (then END); it never
            # executes research. Recheck identity/state atomically after resume.
            if not self.plan_repo.approve_if_latest(plan):
                self.session.rollback()
                raise PlanConflictError("计划版本已变化或状态已更新，请读取最新计划后重新审阅")
        else:
            plan = self.plan_repo.update_plan_data(
                plan.id, plan.model_dump(mode="json"), approved=True
            )
            assert plan is not None

        pending = PendingInterruptRepository(self.session).get_active(task_id)
        is_execution_replan = (
            pending is not None and pending.kind is InterruptKind.REPLAN
        )
        if is_execution_replan:
            PendingInterruptRepository(self.session).mark_resume_pending(
                pending.id, commit=not bound_approval
            )
            from ..services.report_context import source_fingerprint
            from ..storage.tables import ExecutionBoundaryTable

            fingerprint = source_fingerprint(
                {
                    "plan_id": plan.id,
                    "plan_version": latest_row.version,
                    "goal": task.goal,
                }
            )
            self.session.add(
                ExecutionBoundaryTable(
                    interrupt_id=pending.id,
                    task_id=task_id,
                    plan_version=latest_row.version,
                    input_fingerprint=fingerprint,
                )
            )
            if not bound_approval:
                self.session.commit()

        if bound_approval:
            self.session.commit()
            return plan, TaskStatus.PLAN_APPROVED

        updated_task = self._transition_task(
            task_id,
            TaskStatus.WAITING_USER_APPROVAL,
            TaskStatus.PLAN_APPROVED,
        )
        return plan, updated_task.status

    def replan(
        self,
        task_id: str,
        reason: str | None = None,
    ) -> Plan:
        task = self._get_task_or_404(task_id)
        current = task.status

        if current is TaskStatus.EXECUTING:
            pending = PendingInterruptRepository(self.session).get_active(task_id)
            if (
                pending is None
                or pending.kind is not InterruptKind.REPLAN
                or pending.status is not InterruptStatus.WAITING_USER
            ):
                raise InvalidTransitionError(
                    "cannot replan an executing task without a durable execution pause"
                )

        if current not in {
            TaskStatus.EXECUTING,
            TaskStatus.WAITING_USER_APPROVAL,
            TaskStatus.PLAN_APPROVED,
            TaskStatus.FAILED,
            TaskStatus.REVIEW_REQUIRED,
            TaskStatus.REPORT_DRAFT,
            TaskStatus.DONE,
        }:
            raise InvalidTransitionError(f"cannot replan from status {current.value}")

        self._transition_task(task_id, current, TaskStatus.REPLANNING)
        return self.generate(task_id)

    def get_latest_plan(self, task_id: str) -> Plan:
        self._get_task_or_404(task_id)
        plan = self.plan_repo.get_latest_by_task(task_id)
        if plan is None:
            raise PlanNotFoundError(task_id)
        return plan

    def get_repo_candidates(self, task_id: str) -> RepoCandidateListResponse:
        """返回最新计划中的候选仓库清单（F-015）。"""
        self._get_task_or_404(task_id)
        plan = self.plan_repo.get_latest_by_task(task_id)
        if plan is None:
            raise PlanNotFoundError(task_id)
        note = plan.discovery_note
        if not plan.repo_candidates and not note:
            note = "尚无候选仓库，请重新生成计划或在创建任务时提供仓库 URL。"
        return RepoCandidateListResponse(
            task_id=task_id,
            candidates=plan.repo_candidates,
            discovery_note=note,
        )

    def select_repo_candidates(
        self, task_id: str, selected_repo_urls: list[str]
    ) -> RepoCandidateListResponse:
        """用户在候选清单中选定调研对象，写回 task.repo_urls 并更新选中标记（F-015）。

        仅允许在计划尚未批准（等待澄清/审批）时操作；不重跑工作流。
        """
        task = self._get_task_or_404(task_id)
        if task.status not in {
            TaskStatus.WAITING_USER_APPROVAL,
            TaskStatus.WAITING_USER_CLARIFICATION,
        }:
            raise InvalidTransitionError(
                f"cannot select repo candidates from status {task.status.value}"
            )

        try:
            urls = validate_repo_urls(selected_repo_urls)
        except RepoUrlError as exc:
            raise PlanConflictError(str(exc)) from exc
        if not urls:
            raise PlanConflictError("请至少选择一个仓库")

        latest_row = self.plan_repo.get_latest_row(task_id)
        if latest_row is None:
            raise PlanNotFoundError(task_id)
        plan = Plan.model_validate(latest_row.plan_data)

        selected_set = set(urls)
        existing_urls = {c.repo_url for c in plan.repo_candidates}
        for candidate in plan.repo_candidates:
            candidate.selected = candidate.repo_url in selected_set
        for url in urls:
            if url not in existing_urls:
                plan.repo_candidates.append(
                    RepoCandidate(
                        repo_url=url,
                        repo_name=_repo_name_from_url(url),
                        relevance_score=1.0,
                        relevance_reason="用户选择的仓库",
                        selected=True,
                        discovered_by="user_seed",
                    )
                )

        self.task_repo.update_repo_urls(task_id, urls)
        updated = self.plan_repo.update_plan_data(
            plan.id, plan.model_dump(mode="json"), approved=latest_row.approved
        )
        if updated is None:
            raise PlanNotFoundError(task_id)
        return RepoCandidateListResponse(
            task_id=task_id,
            candidates=updated.repo_candidates,
            discovery_note=updated.discovery_note,
        )
