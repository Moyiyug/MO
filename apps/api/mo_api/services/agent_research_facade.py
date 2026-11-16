"""Service-layer facade used by Agent domain tools (PRD F-016/F-017)."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError
from sqlmodel import Session

from ..models.agent import AgentToolError, AgentToolResult
from ..models.enums import TaskStatus
from ..models.experiment_design import ExperimentDesign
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
from .plan_service import PlanNotFoundError, PlanService
from .report_service import ReportService
from .report_v3_regeneration import ReportV3Error, ResearchReportRegenerationService
from .task_service import TaskService

import logging

logger = logging.getLogger(__name__)


_SUCCESS_PRESENTATIONS: dict[str, tuple[str, str]] = {
    "task_manage.create_task": (
        "A research task was created in PlanMode and its plan generation started.",
        "Tell the user the plan is being generated in the background (usually 10-30 s) and will "
        "appear on the task's plan page. Do not describe plan content you have not read.",
    ),
    "task_manage.get_task": (
        "The current research task was read.",
        "Review the task state and continue with its required action.",
    ),
    "task_manage.list_tasks": (
        "The available research tasks were listed.",
        "Select a task to inspect or continue.",
    ),
    "task_manage.find_tasks": (
        "Research tasks matching the description were found.",
        "If several tasks match, let the user pick one from the candidate card; refer to tasks by title, never by id.",
    ),
    "source_read.search_sources": (
        "Notebook sources were searched.",
        "Cite the returned excerpts inline as [S#.#] and put the same labels in claim evidence_ids.",
    ),
    "source_read.ask_papers": (
        "The notebook's papers were deep-read for this question.",
        "Use the returned answer and passages; cite them inline as [S#.#] (with page when given) and put the same labels in claim evidence_ids. "
        "status=fallback means the deep read did not run (time/cost cap): answer from the returned page excerpts and say what stays uncovered.",
    ),
    "proposal.get_state": ("The 开题 project state was read.", "Continue with the current stage only."),
    "proposal.sync_research": ("The research summary was checked.", "Mention only saved fields and pending suggestions actually returned."),
    "proposal.suggest_experiment": ("An editable proposal card was saved.", "Explain the most consequential condition, then point to the card. Wait for the user's review."),
    "proposal.research_results": ("Recent experiment records were read.", "Use only evidence references returned for verified measurements. State uncertainty and limits."),
    "proposal.record_learning": ("The learning signal was checked.", "A saved signal is scoped to this study. Continue answering the user's question."),
    "proposal.record_intake": ("The motivation and constraints were recorded.", "Confirm briefly; then ask the next frontier or suggest moving to 全景."),
    "proposal.ask_frontier": ("The question cards are shown to the user in the side panel.", "In one or two sentences point the user to the cards (they can pick 不知道 → 推荐). Do not repeat the questions; STOP and wait."),
    "proposal.record_answers": ("The answers were recorded; unanswered ones took their recommended default.", "Summarize what changed and say which defaults became assumptions."),
    "proposal.scan_landscape": ("A bounded scan returned candidate work with P# ids.", "Group them into method families with proposal.add_landscape_items; cite only returned P# ids."),
    "proposal.add_landscape_items": ("The method-family map was updated.", "Optionally label via proposal.label_landscape or ask the user; unlabeled is OK to advance."),
    "proposal.label_landscape": ("The method-family label was recorded.", "Confirm briefly; sidebar click is no longer required to advance."),
    "proposal.flag_background_gap": ("The background gap was noted.", "Offer the knowledge-map check (optional)."),
    "proposal.build_knowledge_map": ("The knowledge map with diagnostic questions is shown in the panel.", "Tell the user they can answer the node questions or skip; never grade in chat."),
    "proposal.teach_concept": ("Teaching scaffold ready.", "Write a short Chinese tutor reply from the outline (1–2 sentence conclusion, ≤3 bullets, 1 example). Do not quiz or grade."),
    "proposal.give_analogy": ("Analogy brief ready.", "Reply with one concrete metaphor, then one sentence tying it back to the concept."),
    "proposal.propose_guided_learning": ("A confirm card was shown asking whether to enter 引导学习.", "Do NOT claim guided learning started. Briefly tell the user the card is waiting; if they decline, keep tutoring in 开题 chat."),
    "proposal.propose_directions": ("Candidate directions are shown in the comparison table.", "Critique each with evidence, then let the user choose."),
    "proposal.critique_direction": ("The critique was added.", "Continue vetting; the user can accept, rebut or mark it as an assumption."),
    "proposal.choose_direction": ("The chosen direction was recorded.", "Suggest drafting the contract and moving on."),
    "proposal.draft_contract": ("The contract draft was updated.", "Point to the contract panel; mention open assumptions."),
    "proposal.propose_tasks": ("Task proposals are shown under the contract.", "Tell the user to derive the ones they want with the button; you never create tasks yourself."),
    "proposal.advance": ("The project moved to the next stage.", "Start the new stage's first step."),
    "proposal.go_back": ("The project returned to an earlier stage; later stages are marked possibly stale.", "Ask what to revise."),
    "learning.get_state": ("The guided-learning state was read.", "Continue with the current phase only."),
    "learning.plan": ("A guided-learning route was planned and the first lesson prepared.", "Show the lesson (conclusion first, cited) and its check question; wait for the learner's answer."),
    "learning.record_answer": ("The learner's answer was graded by the guided-learning state machine.", "Relay feedback/hint/remediation from the returned state; never reveal hidden answers before the state does."),
    "learning.update_mastery": ("Concept mastery was recorded.", "Continue with the current phase."),
    "learning.advance": ("The guided-learning step changed.", "Show the new lesson or the completion summary from the returned state."),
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

    "report_manage.rewrite_sentence": (
        "A single-sentence rewrite was applied via section regeneration.",
        "Re-read the report section and confirm the sentence changed as requested.",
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
    presentation: tuple[str, str] | None = None,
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
    summary, next_action = presentation or _SUCCESS_PRESENTATIONS.get(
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
    user_message: str | None = None,
    user_next: str | None = None,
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
            user_message=user_message,
            user_next=user_next,
        ),
    )


def _plan_generation_view(status: dict[str, Any]) -> dict[str, Any]:
    """Compact, model-facing projection of PlanService.generation_status."""
    return {
        "state": status.get("state"),
        "started_by_this_call": bool(status.get("started")),
        "elapsed_seconds": status.get("elapsed_seconds"),
        "error": status.get("error"),
        "task_status": status.get("task_status"),
    }



def _resolve_section_key(raw: str | None) -> str | None:
    """Map report section titles / aliases to canonical section keys."""
    if not raw:
        return None
    from .report_v3_renderer import SECTION_ARTIFACT_OWNER, _TITLES

    value = raw.strip()
    if value in SECTION_ARTIFACT_OWNER:
        return value
    aliases: dict[str, str] = {}
    for key in SECTION_ARTIFACT_OWNER:
        aliases[key] = key
        aliases[key.replace("_", "")] = key
        aliases[key.replace("_", "-")] = key
    for lang_titles in _TITLES.values():
        for key, title in lang_titles.items():
            aliases[title] = key
            aliases[title.lower()] = key
    zh_full = {
        "结论：先给判断，再说边界": "conclusion",
        "问题界定：我们到底要选什么": "problem_framing",
        "研究现状：资料里有什么": "research_landscape",
        "方法对比：数字和条件": "method_comparison",
        "缺口与分歧：哪里还不确定": "gaps_and_contradictions",
        "验证计划：怎样补齐证据": "experiment_plan",
        "选型路径：什么情况选什么": "decision_path",
        "局限与参考": "limitations_and_references",
        "方法对比": "method_comparison",
        "结论": "conclusion",
        "问题界定": "problem_framing",
        "研究现状": "research_landscape",
        "缺口与分歧": "gaps_and_contradictions",
        "验证计划": "experiment_plan",
        "选型路径": "decision_path",
    }
    aliases.update(zh_full)
    lowered = value.lower()
    if value in aliases:
        return aliases[value]
    if lowered in aliases:
        return aliases[lowered]
    for title, key in zh_full.items():
        if title in value or value in title:
            return key
    for key, title in _TITLES.get("zh", {}).items():
        if title and title in value:
            return key
    for key, title in _TITLES.get("en", {}).items():
        if title and title.lower() in lowered:
            return key
    return None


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

    def _approved_chat_section_plan(
        self,
        task_id: str,
        section_key: str,
        base_version: int,
        payload: dict[str, Any],
    ) -> dict[str, str]:
        """The chat approval card is the user's approval of this chapter rewrite: record it as
        an approved regeneration plan with the chapter-sized budget. Without it the rewrite
        drew on whatever the task's last execution grant had left; after a bounded report
        recovery (2 calls) that was nothing, and the rewrite failed REPORT_BUDGET_EXHAUSTED.
        Replays with the same idempotency key reuse the same plan."""
        from ..models.report_regeneration import RegenerationPlanApprove, RegenerationPlanCreate
        from .report_regeneration_plan import ReportRegenerationPlanService

        key = str(payload["idempotency_key"])
        plans = ReportRegenerationPlanService(self.session)
        plan = plans.create(
            task_id,
            RegenerationPlanCreate(
                base_version=base_version,
                target_kind="section",
                target_key=section_key,
                feedback=str(payload["feedback"]),
                feedback_category=payload.get("feedback_category"),
                idempotency_key=f"chat-plan:{key}"[:200],
            ),
        )
        if plan.status != "approved":
            plan = plans.approve(
                task_id,
                plan.id,
                RegenerationPlanApprove(
                    expected_fingerprint=plan.fingerprint,
                    approved_budget=plan.proposed_budget,
                    idempotency_key=f"chat-approve:{key}"[:200],
                ),
            )
        return {
            "approved_regeneration_plan_id": plan.id,
            "expected_plan_fingerprint": plan.fingerprint,
        }

    def _research_discussion(self, service, cid: str, action: str, arguments: dict, mutation_id: str | None):
        from ..memory.research import record_learning_signal
        from ..models.research_draft import ResearchPatch
        from ..storage.agent_tables import AgentTurnTable
        from .proposal_service import ProposalError
        from .research_experiments import ExperimentCreate, ResearchExperiments

        if service.require(cid).state.get("mode") != "discussion":
            raise ProposalError("WRONG_STAGE", "此操作适用于研究讨论。")
        experiments = ResearchExperiments(self.session)
        if action == "proposal.research_results":
            results = experiments.result_context(cid)
            return _success(action, {"results": results}, evidence_ids=[row["evidence_id"] for row in results if row.get("evidence_id")])

        service.ensure_editable(cid)
        turn = self.session.get(AgentTurnTable, arguments.pop("research_turn_id", ""))
        if turn is None or turn.conversation_id != cid:
            raise ProposalError("NO_RESEARCH_CONTEXT", "无法确认这条讨论消息的来源。")
        source_id = turn.user_message_id
        frozen = (turn.continuation.get("model_context") or {}).get("research_draft")
        if action == "proposal.record_learning":
            self.session.rollback()
            item = record_learning_signal(cid, source_id, **arguments)
            return _success(action, {"saved": item is not None})
        if not frozen:
            raise ProposalError("NO_RESEARCH_CONTEXT", "未读取本轮研究摘要，请在下一条讨论中重试。")
        if action == "proposal.sync_research":
            patch = ResearchPatch(base_version=frozen["version"], **arguments)
            updated = service.patch_research(cid, patch, actor="assistant", source_id=source_id)
            return _success(action, {"version": updated["version"], "conflicts": updated["conflicts"],
                                     "suggestions": updated["suggestions"], "fields": updated["fields"]})

        if not mutation_id:
            raise ProposalError("NO_RESEARCH_CONTEXT", "无法确认实验提案的来源。")
        snapshot = service.research_snapshot_for_turn(cid, frozen, source_id)
        prepared = experiments.create(cid, ExperimentCreate(spec=arguments, request_id=f"turn-{turn.id}"),
                                      message_id=source_id, frozen_draft=snapshot, validate_complete=True)
        latest = prepared["versions"][-1]
        return _success(action, {"status": prepared["status"], "title": latest["spec"]["title"],
                                 "settings": latest["spec"]["settings"], "blockers": latest["review"]["blockers"]})

    async def _proposal(self, action: str, arguments: dict[str, Any], mutation_id: str | None) -> AgentToolResult[dict[str, Any]]:
        """开题 tools: ProposalService validates stage, caps and references; the model only drives it."""
        from .proposal_service import ProposalError, ProposalService

        cid = arguments.pop("notebook_id")
        arguments.pop("idempotency_key", None)
        service = ProposalService(self.session)
        try:
            if action in {"proposal.sync_research", "proposal.suggest_experiment", "proposal.record_learning", "proposal.research_results"}:
                return self._research_discussion(service, cid, action, arguments, mutation_id)
            if action == "proposal.get_state":
                row = service.require(cid)
                data: Any = {"state": service.compact_state(row), "view": _proposal_public(service.view(row))}
            elif action == "proposal.record_intake":
                data = service.record_intake(cid, **arguments)
            elif action == "proposal.ask_frontier":
                data = service.ask_frontier(cid, arguments["questions"])
            elif action == "proposal.record_answers":
                data = service.record_answers(cid, arguments["answers"])
            elif action == "proposal.scan_landscape":
                data = await _proposal_scan(service, cid, arguments["query"], include_repos=arguments.get("include_repos", True))
            elif action == "proposal.add_landscape_items":
                data = {"items": service.add_landscape_items(cid, arguments["items"])}
            elif action == "proposal.label_landscape":
                data = service.label_landscape(cid, arguments["item_id"], arguments.get("label"))
            elif action == "proposal.flag_background_gap":
                data = service.flag_background_gap(cid, arguments["concept"], arguments.get("reason") or "")
            elif action == "proposal.build_knowledge_map":
                kmap = service.build_knowledge_map(cid, arguments["nodes"])
                data = {
                    "nodes": [{k: v for k, v in n.items() if k != "question"} for n in kmap["nodes"]],
                    "edges": kmap.get("edges") or [],
                }
            elif action == "proposal.teach_concept":
                data = service.teach_concept(
                    cid,
                    topic=arguments.get("topic") or "",
                    node_id=arguments.get("node_id"),
                    gap_id=arguments.get("gap_id"),
                )
            elif action == "proposal.give_analogy":
                data = service.give_analogy(
                    cid,
                    topic=arguments.get("topic") or "",
                    node_id=arguments.get("node_id"),
                    gap_id=arguments.get("gap_id"),
                    domain=arguments.get("domain") or "",
                )
            elif action == "proposal.propose_guided_learning":
                data = service.propose_guided_learning(
                    cid,
                    topic=arguments["topic"],
                    reason=arguments.get("reason") or "",
                    node_id=arguments.get("node_id"),
                    gap_id=arguments.get("gap_id"),
                )
            elif action == "proposal.propose_directions":
                dirs = arguments["directions"]
                created = service.propose_directions(cid, dirs)
                rejected = []
                for made, given in zip(created, dirs):
                    for crit in given.get("critiques") or []:
                        try:
                            service.critique_direction(cid, made["id"], **crit)
                        except ProposalError as exc:
                            rejected.append({"direction": made["id"], "kind": crit.get("kind"), "code": exc.code, "message": str(exc)})
                data = {"directions": service.require(cid).state["directions"]}
                if rejected:
                    data["rejected_critiques"] = rejected
            elif action == "proposal.critique_direction":
                data = service.critique_direction(cid, **arguments)
            elif action == "proposal.choose_direction":
                data = service.choose_direction(cid, arguments["direction_id"])
            elif action == "proposal.draft_contract":
                candidate = arguments.pop("experiment_design", None)
                required = arguments.pop("experiment_design_required", False)
                turn_id = arguments.pop("experiment_turn_id", None)
                fields = {k: v for k, v in arguments.items() if v is not None}
                repair = service.require(cid).state.get("experiment_design_repair") or {}
                failures = repair.get("failures", 0) if turn_id and repair.get("turn_id") == turn_id else 0
                if candidate is not None and failures >= 2:
                    raise ProposalError("EXPERIMENT_DESIGN_NEEDS_INFORMATION", "实验条件仍待确认。",
                                        "Use the saved draft and ask for the condition that affects the next action.")
                try:
                    design = ExperimentDesign.model_validate(candidate) if candidate is not None else None
                except ValidationError as exc:
                    service.draft_contract(cid, fields, experiment_design_required=True,
                                           repair={"turn_id": turn_id, "failures": failures + 1})
                    if failures:
                        raise ProposalError("EXPERIMENT_DESIGN_NEEDS_INFORMATION", "实验条件仍待确认。",
                                            "Use the saved draft and ask for the condition that affects the next action.") from exc
                    fields_to_fix = []
                    for error in exc.errors(include_input=False)[:8]:
                        field = error["loc"][0] if error["loc"] else "experiment_design"
                        if field not in ExperimentDesign.model_fields:
                            field = "experiment_design"
                        fields_to_fix.append(f"{field}: {error['type']}")
                    raise ProposalError("EXPERIMENT_DESIGN_INVALID", "；".join(fields_to_fix),
                                        "Correct the listed fields once; omit unknown conditions.") from exc
                data = service.draft_contract(cid, fields, experiment_design=design, experiment_design_required=required)
            elif action == "proposal.propose_tasks":
                data = {"tasks": service.propose_tasks(cid, arguments["tasks"])}
            elif action == "proposal.advance":
                data = service.advance(cid)
            elif action == "proposal.go_back":
                data = service.go_back(cid, arguments["stage"])
            else:
                return _failure("TOOL_NOT_FOUND", "Domain action is not registered", "Select a registered domain action")
        except ProposalError as exc:
            service.log_tool(cid, action, ok=False, code=exc.code)
            return _failure(exc.code, exc.message, exc.resolution or "Call proposal.get_state and follow the current stage")
        service.log_tool(cid, action, ok=True)
        if action != "proposal.get_state":
            row = service.require(cid)
            data = {"result": data, "state": service.compact_state(row)}
        return _success(action, data)

    async def _learning(self, action: str, arguments: dict[str, Any]) -> AgentToolResult[dict[str, Any]]:
        """Guided-learning tools: the phase machine in GuidedService decides; tools only drive it."""
        from .notebook_guided import GuidedError, GuidedService

        notebook_id = arguments["notebook_id"]
        service = GuidedService(self.session)
        try:
            if action == "learning.get_state":
                return _success(action, {"state": service.compact_state(notebook_id)})
            if action == "learning.update_mastery":
                from .notebook_mastery import MasteryService

                row = MasteryService(self.session).record(
                    notebook_id, term=arguments["term"], status=arguments["status"], source="guided",
                    misconception=arguments.get("misconception"),
                )
                return _success(action, row.model_dump(mode="json"))
            if action == "learning.plan":
                row = service.start(notebook_id, goal=arguments.get("goal") or "", level=arguments.get("level") or "mainline")
                await service.run_job(row.id, _guided_complete)
                row, job = service.request(notebook_id, "begin")
                await service.run_job(row.id, _guided_complete)
            elif action == "learning.record_answer":
                row, job = service.request(notebook_id, "answer", arguments["answer"])
                if job:
                    await service.run_job(row.id, _guided_complete)
            elif action == "learning.advance":
                row, job = service.request(notebook_id, arguments.get("action") or "next")
                if job:
                    await service.run_job(row.id, _guided_complete)
            else:
                return _failure("TOOL_NOT_FOUND", "Domain action is not registered", "Select a registered domain action")
        except GuidedError as exc:
            return _failure(exc.code, exc.message, "Call learning.get_state and follow the current phase")
        view = (service.view(notebook_id) or {}).get("session") or {}
        public = {k: view.get(k) for k in ("phase", "error", "current_step", "lesson", "check", "hint_level", "hints", "feedback", "asides", "remediation", "summary")}
        public["route"] = [f"{s['index'] + 1}. {s['concept']}（{s['status']}）" for s in view.get("steps", [])]
        public["state"] = service.compact_state(notebook_id)
        return _success(action, public)

    def _get_plan(self, action: str, task_id: str) -> AgentToolResult[dict[str, Any]]:
        """Read the latest plan; when there is none, say truthfully why.

        A missing plan used to surface as a bare failure and the model guessed "计划还在生成中"
        even when nothing was generating. Now: a PLANNING task with no plan and no run gets its
        generation started here (idempotent), and the result states running / failed.
        """
        try:
            return _success(action, self.plan_service.get_latest_plan(task_id), task_id=task_id)
        except PlanNotFoundError:
            pass
        # A failed run is reported, not silently retried by a read.
        status = self.plan_service.ensure_generation(task_id, origin="agent", retry_failed=False)
        view = _plan_generation_view(status)
        if status.get("has_plan"):
            # a run finished between the two reads
            return _success(action, self.plan_service.get_latest_plan(task_id), task_id=task_id)
        if view["state"] == "running":
            elapsed = view.get("elapsed_seconds") or 0
            when = "just now by this call" if view["started_by_this_call"] else f"{elapsed:.0f} s ago"
            return _success(
                action,
                {"plan": None, "plan_generation": view},
                task_id=task_id,
                presentation=(
                    f"No plan yet: plan generation is running (started {when}).",
                    "Tell the user the plan is being generated (usually 10-30 s) and will appear on the "
                    "task's plan page. Do not invent plan content; do not poll get_plan again this turn.",
                ),
            )
        if view["state"] == "failed":
            return _failure(
                "PLAN_GENERATION_FAILED",
                f"Plan generation failed: {view.get('error') or 'unknown error'}",
                "Tell the user plan generation failed and can be retried from the task's plan page "
                "(重新生成计划); do not claim it is still generating.",
                task_id=task_id,
                retryable=True,
                user_message="计划生成失败。",
                user_next="可以在任务的计划页点「重新生成计划」重试。",
            )
        return _failure(
            "PLAN_NOT_FOUND",
            f"The task has no plan and its status is {view.get('task_status')}; no plan generation is running.",
            "Tell the user the task has no plan and nothing is generating one; do not claim it is generating.",
            task_id=task_id,
            user_message="这个任务还没有计划，也没有正在生成的计划。",
            user_next="可以在任务的计划页重新生成计划。",
        )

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
            if action.startswith("repro."):
                from .proposal_repro import ProposalReproService

                return await ProposalReproService(self.session).invoke(action, arguments, mutation_id=mutation_id)
            if action == "task_manage.create_task":
                payload = dict(arguments)
                payload.pop("idempotency_key", None)
                task = self.task_service.create_task(
                    TaskCreateRequest.model_validate(payload),
                    idempotency_key=mutation_id,
                )
                # The form flow follows task creation with POST /plan; the Agent has no such
                # step, so start the plan graph here (background, idempotent: an existing plan
                # or an in-flight run is left alone, and a later POST /plan joins this run).
                generation: dict[str, Any]
                try:
                    generation = _plan_generation_view(
                        self.plan_service.ensure_generation(task.task_id, origin="agent")
                    )
                except Exception as exc:  # noqa: BLE001 - the task exists; report truthfully
                    logger.warning("could not start plan generation for %s: %s", task.task_id, exc,
                                   exc_info=True)
                    generation = {"state": "failed", "started_by_this_call": False,
                                  "error": "plan generation could not be started"}
                presentation = None
                if generation.get("state") == "failed":
                    presentation = (
                        "A research task was created in PlanMode, but its plan generation failed to start.",
                        "Tell the user the task exists but its plan was not generated; it can be retried "
                        "from the task's plan page (重新生成计划). Do not say the plan is generating.",
                    )
                elif generation.get("state") == "ready":
                    presentation = (
                        "A research task was created in PlanMode and its plan is ready.",
                        "Read the plan with plan_manage.get_plan before describing it.",
                    )
                return _success(
                    action,
                    {
                        "task_id": task.task_id,
                        "status": task.status.value,
                        "plan_generation": generation,
                    },
                    task_id=task.task_id,
                    presentation=presentation,
                )
            if action == "task_manage.get_task":
                return _success(action, self.task_service.get_task(task_id), task_id=task_id)
            if action == "task_manage.list_tasks":
                page = self.task_service.page_tasks(
                    limit=arguments["limit"], offset=arguments["offset"]
                )
                return _success(action, page)
            if action == "task_manage.find_tasks":
                from .notebook_service import NotebookService

                service = NotebookService(self.session)
                matches = service.task_options(arguments["query"], limit=arguments.get("limit", 5))
                payload = {
                    "query": arguments["query"],
                    "match_count": len(matches),
                    "candidates": [item.model_dump(mode="json") for item in matches],
                }
                if not matches:
                    payload["recent_tasks"] = [
                        item.model_dump(mode="json") for item in service.task_options(None, limit=5)
                    ]
                payload["hint"] = (
                    "Exactly one candidate: use it. Several: ask the user to pick from the card "
                    "(do not list ids). None: say so and show recent task titles."
                )
                return _success(action, payload)
            if action == "source_read.search_sources":
                from .notebook_service import NotebookService

                hits = NotebookService(self.session).search(
                    arguments["notebook_id"], arguments["query"], limit=arguments.get("limit", 6)
                )
                return _success(
                    action,
                    {
                        "results": [
                            {
                                "ref": hit["ref"],
                                "source_title": hit["source_title"],
                                "source_kind": hit["source_kind"],
                                "text": hit["text"][:900],
                            }
                            for hit in hits
                        ],
                        "citation_hint": "Cite as [S2.3]; put \"S2.3\" in claim evidence_ids.",
                    },
                    evidence_ids=[hit["evidence_id"] for hit in hits],
                )
            if action == "source_read.ask_papers":
                from .notebook_ask_papers import ask_papers
                from .notebook_service import NotebookService

                out = await ask_papers(NotebookService(self.session), arguments["notebook_id"], arguments["question"])
                evidence_ids = out.pop("evidence_ids", [])
                out["citation_hint"] = "Cite as [S2.3]; put \"S2.3\" in claim evidence_ids."
                return _success(action, out, evidence_ids=evidence_ids)
            if action.startswith("learning."):
                return await self._learning(action, arguments)
            if action.startswith("proposal."):
                return await self._proposal(action, arguments, mutation_id)
            if action == "plan_manage.get_plan":
                return self._get_plan(action, task_id)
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
                if arguments.get("approved"):
                    return _failure(
                        "STEP_APPROVAL_SCOPE_REQUIRED",
                        "此聊天审批卡未绑定完整的步骤授权对象，不能批准执行",
                        "请打开任务工作流，审阅当前完整对象与后果后批准；不要自动重试",
                        task_id=task_id,
                    )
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
                # Compact index for the model: strongest first, hard cap to keep
                # UI and context windows usable. Full ledger remains on the task page.
                strength_rank = {"strong": 0, "moderate": 1, "weak": 2, "unknown": 3}
                ranked = sorted(
                    items,
                    key=lambda item: (
                        strength_rank.get(getattr(item, "strength", None) or "unknown", 9),
                        getattr(item, "created_at", None) or "",
                    ),
                )
                limit = 40
                selected = ranked[:limit]
                compact = []
                for index, item in enumerate(selected, start=1):
                    quote = (getattr(item, "quote_or_summary", None) or "")[:220]
                    compact.append(
                        {
                            "ref": f"E{index:02d}",
                            "id": item.id,
                            "source_type": getattr(item, "source_type", None),
                            "source_uri": getattr(item, "source_uri", None),
                            "locator": getattr(item, "locator", None),
                            "strength": getattr(item, "strength", None),
                            "quote_or_summary": quote,
                            "paper_title": getattr(item, "paper_title", None),
                        }
                    )
                payload = {
                    "total": len(items),
                    "returned": len(compact),
                    "truncated": len(items) > limit,
                    "items": compact,
                    "citation_hint": "Cite as [E01] matching the ref field of items above.",
                }
                return _success(
                    action,
                    payload,
                    task_id=task_id,
                    evidence_ids=[item["id"] for item in compact],
                )
            if action == "research_read.get_artifacts":
                artifacts = ResearchArtifactRepository(self.session).list_latest_set(task_id)
                all_eids = sorted({eid for item in artifacts.values() for eid in item.evidence_ids})
                return _success(
                    action,
                    {kind.value: item.model_dump(mode="json") for kind, item in artifacts.items()},
                    task_id=task_id,
                    # Keep presentation compact; full links live inside artifact payloads.
                    evidence_ids=all_eids[:24],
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
                from ..config import get_settings

                # Agent-approved scout always runs even if global PAPER_SCOUT is off.
                base_settings = get_settings()
                scout_settings = base_settings.model_copy(update={"paper_scout": True})
                task_papers = tuple(getattr(task, "paper_urls", None) or ())
                gap_query = (arguments.get("gap_query") or "").strip()
                try:
                    result = await run_paper_scout(
                        task_id=task_id,
                        plan_version=plan_version,
                        repo_urls=list(task.repo_urls or []),
                        goal=arguments.get("gap_query") or task.goal,
                        gateway=get_model_gateway(),
                        evidence_service=EvidenceService(self.session),
                        settings=scout_settings,
                    )
                except Exception as exc:
                    # the task's own papers can still answer the gap question; a failed web
                    # search (rate limit, locked DB) must not hide them
                    if not (gap_query and task_papers):
                        raise
                    logger.warning("scout_papers: scout failed (%s); reading task papers only", exc, exc_info=True)
                    self.session.rollback()
                    result = None
                deep = None
                if gap_query and getattr(base_settings, "paperqa_gap_deep_read", True) and (
                    getattr(result, "cards", None) or task_papers
                ):
                    # 补论文证据: read the top full-text papers for THIS question with PaperQA
                    from ..services.papers.deep_read import deep_read_gap

                    deep = await deep_read_gap(
                        task_id=task_id,
                        gap_query=gap_query,
                        cards=getattr(result, "cards", None) or [],
                        picks=getattr(result, "picks", None) or [],
                        evidence_service=EvidenceService(self.session),
                        settings=base_settings,
                        task_paper_urls=task_papers,
                    )
                after_items = EvidenceRepository(self.session).list_by_task(task_id)
                new_ids = [item.id for item in after_items if item.id not in before_ids]
                payload = {
                    "status": getattr(result, "status", None),
                    "skip_reason": getattr(result, "skip_reason", None),
                    "card_count": len(getattr(result, "cards", []) or []),
                    "new_evidence_ids": new_ids,
                    "new_evidence_count": len(new_ids),
                    "focus_section": arguments.get("focus_section"),
                    "gap_query": arguments.get("gap_query"),
                }
                if deep is not None:
                    payload["deep_read"] = {
                        "status": deep.status,
                        "reason": deep.reason,
                        "papers": deep.papers,
                        # deduped excerpts come back as their existing ids: count only new rows
                        "new_evidence_count": len([i for i in dict.fromkeys(deep.evidence_ids) if i not in before_ids]),
                        "cited_evidence_ids": list(dict.fromkeys(deep.evidence_ids))[:12],
                        "answer": deep.answer[:1500],
                        "warnings": deep.warnings,
                    }
                if not new_ids and payload["card_count"]:
                    payload["note"] = (
                        "Every paper found is already in the evidence ledger: NO new evidence was "
                        "added this round. Tell the user plainly that nothing new was added (do not "
                        "say evidence was added) and that the report does not need regenerating for it."
                    )
                if hasattr(result, "model_dump"):
                    payload["result"] = result.model_dump(mode="json")
                if deep is not None and deep.evidence_ids and getattr(result, "status", None) in (None, "skipped"):
                    payload["status"] = "task_papers_read"
                    payload["note"] = (
                        "The web paper search found nothing new, but the task's own papers were read "
                        "for this question; deep_read lists what was added."
                    )
                deep_added = deep is not None and bool(getattr(deep, "evidence_ids", None))
                if (result is None or getattr(result, "status", None) == "skipped") and not deep_added:
                    return _failure(
                        "PAPER_SCOUT_SKIPPED",
                        getattr(result, "skip_reason", None) or "Paper scout skipped",
                        "Retry later or adjust gap_query / paper sources",
                        task_id=task_id,
                    )
                return _success(
                    action,
                    payload,
                    task_id=task_id,
                    evidence_ids=new_ids,
                )
            if action == "report_manage.get_report":
                report = ReportService(self.session).get_cached_report(task_id)
                if report is None:
                    return _failure(
                        "REPORT_NOT_READY", "Report not found",
                        "Complete the fixed workflow before reading the report", task_id=task_id,
                    )
                latest = ReportSnapshotRepository(self.session).get_latest(task_id)
                payload = report if isinstance(report, dict) else report.model_dump(mode="json")
                payload = dict(payload)
                payload["snapshot_version"] = latest.version if latest is not None else None
                payload["section_keys"] = [
                    section.get("key") if isinstance(section, dict) else getattr(section, "key", None)
                    for section in (payload.get("sections") or [])
                ]
                payload["regen_hint"] = (
                    "For rewrite_sentence / request_regeneration use section_keys values "
                    "and snapshot_version (integer). Ignore report_version scheme labels like v3."
                )
                return _success(action, payload, task_id=task_id)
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
                base_version = arguments.get("base_version")
                if base_version is None:
                    latest = ReportSnapshotRepository(self.session).get_latest(task_id)
                    if latest is None:
                        return _failure(
                            "ARTIFACT_NOT_FOUND",
                            "No report snapshot to regenerate",
                            "Generate a report first",
                            task_id=task_id,
                        )
                    base_version = latest.version
                payload = {
                    "base_version": base_version,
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
                    section_key = _resolve_section_key(arguments.get("target_key"))
                    if section_key is None:
                        return _failure(
                            "ARTIFACT_NOT_FOUND",
                            "Unknown section key; use sections[].key from get_report "
                            "(e.g. method_comparison), not the Chinese title",
                            "Pass a canonical section key",
                            task_id=task_id,
                        )
                    payload.update(
                        self._approved_chat_section_plan(
                            task_id, section_key, base_version, payload
                        )
                    )
                    result = await service.regenerate_section(
                        task_id,
                        section_key,
                        RegenerateSectionRequest.model_validate(payload),
                    )
                    return _success(
                        action,
                        _with_section_update(
                            self.session, task_id, section_key, base_version, result
                        ),
                        task_id=task_id,
                    )
                return _success(action, result, task_id=task_id)
            if action == "report_manage.rewrite_sentence":
                service = ResearchReportRegenerationService(self.session)
                section_key = _resolve_section_key(arguments.get("section_key"))
                if section_key is None:
                    return _failure(
                        "ARTIFACT_NOT_FOUND",
                        "Unknown section_key for sentence rewrite",
                        "Pass a sections[].key from get_report",
                        task_id=task_id,
                    )
                latest = ReportSnapshotRepository(self.session).get_latest(task_id)
                if latest is None:
                    return _failure(
                        "ARTIFACT_NOT_FOUND",
                        "No report snapshot to rewrite",
                        "Generate a report first",
                        task_id=task_id,
                    )
                # Always rewrite against the latest snapshot. Models often confuse
                # report_version="v3" with snapshot version integers.
                base_version = latest.version
                original = (arguments.get("original_sentence") or "").strip()
                rewritten = (arguments.get("rewritten_sentence") or "").strip()
                feedback = (
                    f"只改本章这一句，不要改动其他句子：\n原句：{original}\n"
                    f"请改写为：{rewritten}"
                )
                payload = {
                    "base_version": base_version,
                    "feedback": feedback[:4000],
                    "idempotency_key": arguments["idempotency_key"],
                    "feedback_category": arguments.get("feedback_category")
                    or "accuracy",
                }
                payload.update(
                    self._approved_chat_section_plan(
                        task_id, section_key, base_version, payload
                    )
                )
                result = await service.regenerate_section(
                    task_id,
                    section_key,
                    RegenerateSectionRequest.model_validate(payload),
                )
                regen_payload = (
                    result.model_dump(mode="json")
                    if hasattr(result, "model_dump")
                    else result
                )
                return _success(
                    action,
                    {
                        "section_key": section_key,
                        "original_sentence": original,
                        "rewritten_sentence": rewritten,
                        "regeneration": regen_payload,
                    },
                    task_id=task_id,
                )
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
            logger.warning("domain action %s failed: %s", action, exc, exc_info=True)
            message = str(exc).lower()
            code = "TASK_STATE_CONFLICT" if "cannot" in message or "status" in message else "DOMAIN_ACTION_FAILED"
            return _failure(
                code,
                "The domain service rejected the requested action",
                "Inspect the current task state and resolve its next required action",
                task_id=task_id,
            )


async def _guided_complete(recipe: str, messages: list[dict[str, Any]]) -> str:
    from ..adapters.model_gateway.gateway import get_model_gateway

    return await get_model_gateway().complete_recipe(recipe, messages)


def _section_markdown(snapshot: Any, section_key: str) -> str:
    for section in getattr(snapshot, "sections", None) or []:
        key = section.get("key") if isinstance(section, dict) else getattr(section, "key", None)
        if key == section_key:
            text = (
                section.get("markdown") if isinstance(section, dict)
                else getattr(section, "markdown", None)
            )
            return str(text or "")
    return ""


def _with_section_update(
    session: Any, task_id: str, section_key: str, base_version: Any, result: Any
) -> Any:
    """Tell the model what actually changed in the reader-facing prose.

    The regeneration result only carries the structured artifact, so without
    this the model tends to claim "only structured content changed, the prose
    was not rewritten" even when the new snapshot's section text was rewritten.
    """
    data = result.model_dump(mode="json") if hasattr(result, "model_dump") else result
    if not isinstance(data, dict):
        return result
    try:
        repo = ReportSnapshotRepository(session)
        latest = repo.get_latest(task_id)
        previous = (
            repo.get_version(task_id, int(base_version))
            if base_version is not None and hasattr(repo, "get_version")
            else None
        )
    except Exception:  # noqa: BLE001 - summary is best effort
        return data
    if latest is None:
        return data
    new_text = _section_markdown(latest, section_key)
    old_text = _section_markdown(previous, section_key) if previous is not None else ""
    changed = bool(new_text) and new_text.strip() != old_text.strip()
    data["report_update"] = {
        "snapshot_version": getattr(latest, "version", None),
        "section_key": section_key,
        "section_prose_rewritten": changed if previous is not None else bool(new_text),
        "section_markdown_excerpt": new_text[:1200],
        "note": (
            "section_markdown_excerpt 是新版本里这一章的正文；描述改动时以它为准，"
            "不要声称正文没有改写。"
            if changed or previous is None
            else "这一章正文与上一版相同，请如实说明正文未变化。"
        ),
    }
    return data


def _proposal_public(view: dict[str, Any]) -> dict[str, Any]:
    """Model-facing view: hide checkpoint answers so the mentor cannot leak them."""
    out = dict(view)
    km = dict(out.get("knowledge_map") or {})
    km["nodes"] = [{k: v for k, v in n.items() if k != "question"} | {"stem": n["question"]["stem"]} for n in km.get("nodes", [])]
    out["knowledge_map"] = km
    return out


async def _probe_url_reliability(url: str | None) -> str:
    """Lightweight reachability check: reliable | unreliable | unknown. Never raises."""
    import asyncio
    import urllib.error
    import urllib.request

    u = (url or "").strip()
    if not u:
        return "unknown"
    if not u.startswith(("http://", "https://")):
        return "unknown"

    def _head() -> str:
        try:
            req = urllib.request.Request(
                u, method="HEAD",
                headers={"User-Agent": "MO-proposal-scan/1.0", "Accept": "*/*"},
            )
            with urllib.request.urlopen(req, timeout=4) as resp:
                code = getattr(resp, "status", None) or resp.getcode()
                if int(code) >= 400:
                    return "unreliable"
                return "reliable"
        except urllib.error.HTTPError as e:
            # Some hosts reject HEAD; retry GET lightly.
            if e.code in (403, 405, 501):
                try:
                    req = urllib.request.Request(
                        u, method="GET",
                        headers={"User-Agent": "MO-proposal-scan/1.0", "Accept": "*/*", "Range": "bytes=0-0"},
                    )
                    with urllib.request.urlopen(req, timeout=4) as resp:
                        code = getattr(resp, "status", None) or resp.getcode()
                        return "unreliable" if int(code) >= 400 else "reliable"
                except Exception:  # noqa: BLE001
                    return "unknown"
            if e.code == 404:
                return "unreliable"
            return "unknown"
        except Exception:  # noqa: BLE001
            return "unknown"

    try:
        return await asyncio.wait_for(asyncio.to_thread(_head), timeout=5)
    except Exception:  # noqa: BLE001
        return "unknown"


def _sync_scan_items_to_notebook_sources(service, cid: str, items: list[dict[str, Any]]) -> int:
    """Attach reliable scan papers as lightweight notebook sources so composer count > 0."""
    from .notebook_service import NotebookService, SourceIngestError

    nb = NotebookService(service.session)
    try:
        existing = {r.url for r in nb._source_rows(cid) if r.url}
    except Exception:  # noqa: BLE001
        return 0
    added = 0
    for it in items:
        if it.get("kind") != "paper":
            continue
        if it.get("reliability") == "unreliable":
            continue
        url = (it.get("url") or "").strip()
        if not url or url in existing:
            continue
        title = f"{it.get('id', '')} {it.get('title') or '扫描论文'}".strip()[:200]
        body = "\n\n".join(
            x for x in [
                str(it.get("title") or "").strip(),
                str(it.get("summary") or "").strip(),
                f"链接：{url}",
                f"扫描编号：{it.get('id')}",
            ] if x
        )
        try:
            nb._insert_source(
                cid,
                kind="paper",
                title=title,
                text=body or title,
                url=url,
                mime_type="text/plain",
                meta={
                    "paper_key": f"scan:{it.get('id')}",
                    "scan_id": it.get("id"),
                    "proposal_scan": True,
                    "abstract_only": True,
                    "year": it.get("year"),
                },
            )
            existing.add(url)
            added += 1
        except SourceIngestError:
            continue
        except Exception:  # noqa: BLE001
            continue
    return added


async def _proposal_scan(service, cid: str, query: str, *, include_repos: bool) -> dict[str, Any]:
    """Bounded landscape scan (depth decides how many papers/repos)."""
    import asyncio

    from ..adapters.model_gateway.gateway import get_model_gateway
    from .notebook_discover import discover_papers, discover_repos

    row = service.require(cid)
    lim = service.limits(row)
    gateway = get_model_gateway()

    async def papers():
        try:
            items, _note = await discover_papers(query, [row.seed][:1], gateway=gateway, limit=lim["papers"])
            return items
        except Exception:  # noqa: BLE001
            return []

    async def repos():
        if not include_repos:
            return []
        try:
            items, _note = await discover_repos(query, [], gateway=gateway, limit=lim["repos"])
            return items
        except Exception:  # noqa: BLE001
            return []

    paper_items, repo_items = await asyncio.gather(papers(), repos())
    raw = [
        {"kind": "paper", "title": p["title"], "url": p.get("url"), "year": p.get("year"), "summary": p.get("reason") or p.get("venue") or ""}
        for p in paper_items
    ] + [
        {"kind": "repo", "title": r["title"], "url": r.get("url"), "summary": r.get("description") or ""}
        for r in repo_items
    ]
    # Probe URLs in parallel; one failure never blocks the whole scan.
    probes = await asyncio.gather(*[_probe_url_reliability(it.get("url")) for it in raw])
    for it, rel in zip(raw, probes):
        it["reliability"] = rel
    added = service.record_scan(cid, raw)
    sources_n = _sync_scan_items_to_notebook_sources(service, cid, added)
    unreliable_n = sum(1 for i in added if i.get("reliability") == "unreliable")
    note = None if added else "扫描没有返回结果（检索源不可用或查询过窄），换个说法再试或请用户贴链接。"
    if added and unreliable_n:
        note = (note or "") + f"其中 {unreliable_n} 条链接未通过可达性检查（已标「链接存疑」，未写入笔记本来源）。"
    if added and sources_n:
        note = ((note or "") + f" 已把 {sources_n} 篇可靠论文挂到笔记本来源。").strip()
    return {
        "items": [{k: v for k, v in i.items() if k in ("id", "kind", "title", "year", "summary", "reliability")} for i in added],
        "note": note,
        "sources_attached": sources_n,
    }
