"""Typed Agent domain tools backed only by an injected service facade."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, RootModel, WithJsonSchema

from ...models.agent import AgentToolResult
from ...models.experiment_design import ExperimentDesign
from ...models.research_draft import ResearchField, ResearchValue
from ...repro.research_examples import StudySpec
from ...repro.contracts import VerificationTarget
from .contracts import AgentToolContext, AgentToolDefinition
from .registry import AgentToolRegistry


class AgentDomainFacade(Protocol):
    async def invoke(
        self,
        action: str,
        arguments: dict[str, Any],
        *,
        mutation_id: str | None = None,
    ) -> AgentToolResult[dict[str, Any]]: ...


class JsonData(RootModel[dict[str, Any]]):
    pass


class EmptyArgs(BaseModel):
    pass


class ReproPrepareArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(min_length=1, max_length=4000, description="Repository HTTPS URL or local project directory supplied by the user.")
    source_kind: Literal["git", "local"] = "git"
    goal: str = Field(default="", max_length=4000, description="Discussed goal and constraints. This is not an assertion that the goal is already verified.")
    mode: Literal["reproduce", "diagnose"] = "reproduce"
    verification_target: VerificationTarget | None = Field(default=None, description="Only when grounded in supplied source. Otherwise omit to propose a documented README example or asserted repository test.")


class ReproRunArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(pattern=r"^[0-9a-f]{12}$")


class ReproBindingArgs(ReproRunArgs):
    plan_version: int = Field(ge=1)
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class ResearchSyncArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    values: dict[ResearchField, ResearchValue] = Field(default_factory=dict)
    suggested: dict[ResearchField, ResearchValue] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=300)


class ResearchLearningArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["preference", "review", "self_reported", "applied"]
    quote: str = Field(min_length=2, max_length=600)
    concept: str | None = Field(default=None, max_length=120)


ResearchMethod = Literal['cumulative_epsilon', 'mabwiser_epsilon', 'fixed_window', 'adaptive_window',
                         'normal_interval', 'percentile_bootstrap']


class ResearchExperimentArgs(StudySpec):
    baseline: ResearchMethod | None = Field(default=None, description="Canonical ID of the comparison baseline, not its display label.")
    method: ResearchMethod | None = Field(default=None, description="Canonical ID of the candidate method, not its display label.")
    purpose: Literal["exploration", "evaluation"] = Field(default="exploration", description="Use exploration for examples and tuning. Use evaluation only for an explicitly requested held-out check.")


class TaskIdArgs(BaseModel):
    task_id: str = Field(min_length=1)


class MutatingTaskArgs(TaskIdArgs):
    idempotency_key: str = Field(min_length=1, max_length=128)


class CreateTaskArgs(BaseModel):
    goal: str = Field(min_length=1, max_length=4000)
    repo_urls: list[str] = Field(default_factory=list, max_length=5)
    paper_urls: list[str] = Field(default_factory=list)
    output_language: Literal["zh", "en"] = "zh"
    template: str | None = None
    permissions: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=1, max_length=128)


class SearchRepositoriesArgs(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=5, ge=1, le=10)


class ListTasksArgs(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class FindTasksArgs(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=5, ge=1, le=10)


class SearchSourcesArgs(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=6, ge=1, le=12)


class AskPapersArgs(BaseModel):
    question: str = Field(min_length=2, max_length=500)


class _LearningMutation(BaseModel):
    # Learner-state writes are guarded by the guided phase machine; the key is optional replay protection.
    idempotency_key: str | None = Field(default=None, max_length=128)


class LearningPlanArgs(_LearningMutation):
    goal: str = Field(default="", max_length=400)
    level: Literal["intro", "mainline", "modify"] = "mainline"


class LearningAnswerArgs(_LearningMutation):
    answer: str = Field(min_length=1, max_length=2000)


class LearningMasteryArgs(_LearningMutation):
    term: str = Field(min_length=1, max_length=200)
    status: Literal["mastered", "review"]
    misconception: str | None = Field(default=None, max_length=200)


class LearningAdvanceArgs(_LearningMutation):
    action: Literal["begin", "next", "skip", "hint", "reveal"] = "next"


class ProposalQuestion(BaseModel):
    question: str = Field(min_length=2, max_length=300)
    options: list[str] = Field(default_factory=list, max_length=6)
    recommended_answer: str = Field(min_length=1, max_length=200, description="Your recommended answer; used when the user says 不知道")
    why: str = Field(default="", max_length=300, description="Why this matters / why you recommend it")
    kind: Literal["choice", "text", "why"] = "choice"


class ProposalAskArgs(_LearningMutation):
    questions: list[ProposalQuestion] = Field(min_length=1, max_length=7)


class ProposalAnswer(BaseModel):
    id: str = Field(min_length=1, max_length=20, description="Question id from the open frontier, e.g. i1-2")
    answer: str = Field(default="", max_length=600, description="The user's exact answer; empty or 不知道 takes the recommended default")


class ProposalAnswersArgs(_LearningMutation):
    answers: list[ProposalAnswer] = Field(min_length=1, max_length=7)


class ProposalIntakeArgs(_LearningMutation):
    motivation: str = Field(min_length=2, max_length=1000)
    constraints: list[str] = Field(default_factory=list, max_length=8)
    seeds: list[str] = Field(default_factory=list, max_length=10, description="Paper/repo URLs, arXiv ids or DOIs the user already has")
    audience: str = Field(default="", max_length=200)


class ProposalScanArgs(_LearningMutation):
    query: str = Field(min_length=2, max_length=300, description="What to scan for (field + angle)")
    include_repos: bool = True


class ProposalLandscapeItem(BaseModel):
    family: str = Field(min_length=1, max_length=60, description="Method family name")
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(default="", max_length=400)
    refs: list[str] = Field(default_factory=list, max_length=6, description="P# ids from proposal.scan_landscape")


class ProposalLandscapeArgs(_LearningMutation):
    items: list[ProposalLandscapeItem] = Field(
        min_length=1, max_length=20, description="One card per method family (group papers; usually 4-8 cards)"
    )


class ProposalGapArgs(_LearningMutation):
    concept: str = Field(min_length=1, max_length=80)
    reason: str = Field(default="", max_length=200)


class ProposalTeachArgs(_LearningMutation):
    topic: str = Field(default="", max_length=80, description="Concept to teach; optional if node_id/gap_id given")
    node_id: str | None = Field(default=None, max_length=20, description="Knowledge-map node id")
    gap_id: str | None = Field(default=None, max_length=20, description="Background gap id")


class ProposalAnalogyArgs(_LearningMutation):
    topic: str = Field(default="", max_length=80)
    node_id: str | None = Field(default=None, max_length=20)
    gap_id: str | None = Field(default=None, max_length=20)
    domain: str = Field(default="", max_length=40, description="Everyday domain for the analogy, e.g. 图书馆 / 快递")


class ProposalGuidedOfferArgs(_LearningMutation):
    topic: str = Field(min_length=1, max_length=80, description="Foundational topic the user should learn guided")
    reason: str = Field(default="", max_length=200, description="Why a gap was detected")
    node_id: str | None = Field(default=None, max_length=20)
    gap_id: str | None = Field(default=None, max_length=20)


class ProposalMapQuestion(BaseModel):
    stem: str = Field(min_length=2, max_length=400)
    options: list[str] = Field(min_length=2, max_length=5)
    answer_index: int = Field(ge=0, le=4)
    explain: str = Field(default="", max_length=500)


class ProposalMapNode(BaseModel):
    id: str = Field(min_length=1, max_length=20)
    label: str = Field(min_length=1, max_length=60)
    summary: str = Field(default="", max_length=300)
    prereqs: list[str] = Field(default_factory=list, max_length=5, description="Directed prerequisites (multi-parent OK)")
    related: list[str] = Field(default_factory=list, max_length=5, description="Undirected related concepts")
    parallel: list[str] = Field(default_factory=list, max_length=5, description="Sibling / parallel topics")
    cluster: str | None = Field(default=None, max_length=40, description="Theme cluster / swimlane label")
    question: ProposalMapQuestion


class ProposalMapArgs(_LearningMutation):
    nodes: list[ProposalMapNode] = Field(min_length=3, max_length=8)


class ProposalLabelArgs(_LearningMutation):
    item_id: str = Field(min_length=1, max_length=20, description="Landscape L# id")
    label: Literal["interested", "irrelevant", "confusing"] | None = None


class ProposalInlineCritique(BaseModel):
    kind: Literal["novelty", "feasibility", "falsifiability", "scope", "contrarian"]
    severity: Literal["low", "medium", "high"] = "medium"
    text: str = Field(min_length=2, max_length=500)
    evidence: list[str] = Field(default_factory=list, max_length=4, description="P#/L# ids; required for novelty and contrarian")


class ProposalDirection(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(default="", max_length=500)
    research_question: str = Field(default="", max_length=300)
    recommended: bool = False
    critiques: list["ProposalInlineCritique"] = Field(
        default_factory=list, max_length=4,
        description="At least one critique per direction, filed in the same call (saves tool calls)",
    )


class ProposalDirectionsArgs(_LearningMutation):
    directions: list[ProposalDirection] = Field(min_length=2, max_length=5)


class ProposalCritiqueArgs(_LearningMutation):
    direction_id: str = Field(min_length=1, max_length=10)
    kind: Literal["novelty", "feasibility", "falsifiability", "scope", "contrarian"]
    severity: Literal["low", "medium", "high"] = "medium"
    text: str = Field(min_length=2, max_length=500)
    evidence: list[str] = Field(default_factory=list, max_length=4, description="P#/L# ids; required for novelty and contrarian")


class ProposalChooseArgs(_LearningMutation):
    direction_id: str = Field(min_length=1, max_length=10)


class ProposalContractArgs(_LearningMutation):
    model_config = ConfigDict(extra="forbid")

    research_question: str | None = Field(default=None, max_length=400)
    scope: list[str] | None = None
    inclusion_criteria: list[str] | None = None
    exclusion_criteria: list[str] | None = None
    success_criteria: list[str] | None = None
    assumptions: list[str] | None = None
    unknowns: list[str] | None = None
    must_cover: list[str] | None = None
    experiment_design_required: bool = Field(False, description="Set true when the user requests an experiment design, even if some conditions need clarification.")
    # Advertise the candidate schema while retaining the facade's bounded repair for invalid drafts.
    experiment_design: Annotated[dict[str, Any], WithJsonSchema(ExperimentDesign.model_json_schema())] | None = Field(
        None, description=("Declared conditions. Omit unknown values and never send a review. "
                           'Use evidence_refs such as {"total_samples": ["S1.1"]}.')
    )


class ProposalTask(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    goal: str = Field(min_length=2, max_length=1000)
    template: Literal["research_landscape", "reproduction_review", "method_selection", "experiment_planning"] = "research_landscape"
    research_mode: Literal["repo", "paper_only"] = "paper_only"
    repo_urls: list[str] = Field(default_factory=list, max_length=5)
    paper_urls: list[str] = Field(default_factory=list, max_length=10)


class ProposalTasksArgs(_LearningMutation):
    tasks: list[ProposalTask] = Field(min_length=1, max_length=4)


class ProposalBackArgs(_LearningMutation):
    stage: Literal["intake", "landscape", "converge", "vet"]


class SubmitClarificationsArgs(MutatingTaskArgs):
    answers: list[dict[str, str]] = Field(min_length=1)


class ApprovePlanArgs(MutatingTaskArgs):
    rubric_weights: dict[str, float] | None = None
    disabled_step_ids: list[str] = Field(default_factory=list)


class ReplanArgs(MutatingTaskArgs):
    reason: str | None = None


class ResolveStepApprovalArgs(MutatingTaskArgs):
    step_id: str = Field(min_length=1)
    approved: bool


# The six research artifact kinds (models.research_artifact.ArtifactType). The report itself is
# not an artifact: read it with report_manage.get_report. An enum in the schema lets the model
# pick a valid value up front instead of guessing ("markdown_report") into a domain failure.
ArtifactKind = Literal[
    "research_brief", "research_landscape", "evidence_map",
    "method_assessment", "experiment_plan", "decision_memo",
]


class ArtifactArgs(TaskIdArgs):
    artifact_type: ArtifactKind = Field(description="Artifact kind; the report is read with report_manage.get_report")
    version: int | None = Field(default=None, ge=1)


class CompareArtifactArgs(TaskIdArgs):
    artifact_type: ArtifactKind
    from_version: int = Field(ge=1)
    to_version: int = Field(ge=1)


class RegenerateReportArgs(MutatingTaskArgs):
    target_kind: Literal["artifact", "section", "full"]
    target_key: str | None = Field(
        default=None,
        description="For target_kind='section': one of conclusion, problem_framing, research_landscape, method_comparison, gaps_and_contradictions, experiment_plan, decision_path, limitations_and_references (sections[].key from get_report).",
    )
    base_version: int | None = Field(
        default=None,
        ge=1,
        description="Leave null (the latest report version is used). Never guess a number: a stale one fails after the user approved.",
    )
    feedback: str = Field(min_length=1, max_length=4000)
    feedback_category: Literal[
        "depth",
        "accuracy",
        "structure",
        "examples",
        "repetition",
        "evidence_boundary",
    ] | None = None


class ScoutPapersArgs(MutatingTaskArgs):
    gap_query: str | None = Field(default=None, max_length=2000)
    focus_section: str | None = Field(default=None, max_length=64)


class RewriteSentenceArgs(MutatingTaskArgs):
    section_key: str = Field(
        min_length=1,
        max_length=128,
        description="One of conclusion, problem_framing, research_landscape, method_comparison, gaps_and_contradictions, experiment_plan, decision_path, limitations_and_references (sections[].key from get_report).",
    )
    original_sentence: str = Field(min_length=1, max_length=2000)
    rewritten_sentence: str = Field(min_length=1, max_length=2000)
    reason: str | None = Field(default=None, max_length=600)
    base_version: int | None = Field(
        default=None,
        ge=1,
        description="Leave null (the latest report version is used). Never guess a number: a stale one fails after the user approved.",
    )
    feedback_category: Literal[
        "depth",
        "accuracy",
        "structure",
        "examples",
        "repetition",
        "evidence_boundary",
    ] | None = "accuracy"


class ConfirmReportArgs(MutatingTaskArgs):
    snapshot_version: int | None = Field(default=None, ge=1)


def _handler(
    facade: AgentDomainFacade,
    action: str,
) -> Callable[[AgentToolContext, BaseModel], Awaitable[AgentToolResult[JsonData]]]:
    async def invoke(
        context: AgentToolContext, args: BaseModel
    ) -> AgentToolResult[JsonData]:
        result = await facade.invoke(
            action,
            args.model_dump(mode="json"),
            mutation_id=context.call_id,
        )
        if result.data is None:
            return result.model_copy()
        return result.model_copy(update={"data": JsonData(result.data)})

    return invoke


def _notebook_handler(
    facade: AgentDomainFacade,
    action: str,
) -> Callable[[AgentToolContext, BaseModel], Awaitable[AgentToolResult[JsonData]]]:
    """Notebook-scoped tools receive the conversation id from the trusted context."""

    async def invoke(
        context: AgentToolContext, args: BaseModel
    ) -> AgentToolResult[JsonData]:
        arguments = {**args.model_dump(mode="json"), "notebook_id": context.conversation_id}
        if action == "proposal.draft_contract":
            arguments["experiment_turn_id"] = context.turn_id
        if action in {"proposal.sync_research", "proposal.suggest_experiment", "proposal.record_learning"}:
            arguments["research_turn_id"] = context.turn_id
        result = await facade.invoke(action, arguments, mutation_id=context.call_id)
        if result.data is None:
            return result.model_copy()
        return result.model_copy(update={"data": JsonData(result.data)})

    return invoke


def build_agent_tool_registry(facade: AgentDomainFacade) -> AgentToolRegistry:
    registry = AgentToolRegistry()
    definitions: list[tuple[str, type[BaseModel], str, bool, str]] = [
        ("repro.prepare", ReproPrepareArgs, "high", True, "Import the discussed repository/local source and prepare a reproduction plan (approval required). Never starts execution. Returns the real workbench run_id and blockers; omit technical target to propose a minimum example."),
        ("repro.list_runs", EmptyArgs, "low", False, "Find recent reproduction runs belonging to this proposal, including recovery attempts. Use before asking for a run ID or creating another reproduction."),
        ("repro.inspect", ReproRunArgs, "low", False, "Read this proposal's reproduction status, plan binding, verified metrics and report. Rechecks log availability; provides evidence IDs only for verifiable target results."),
        ("repro.start", ReproBindingArgs, "high", True, "Start a plan already approved by the user in the reproduction workbench. Requires separate explicit start approval and the inspected version/hash. Never approves a plan."),
        ("repro.recover", ReproBindingArgs, "high", True, "Prepare a recovery attempt for this proposal's reproduction using the inspected version/hash. Requires approval; returns a new plan to review, does not execute it."),
        ("task_manage.create_task", CreateTaskArgs, "high", True, "Create a NEW fixed research task in PlanMode (requires approval). Only when the user asks for a new research task; never to list, explain or advance existing ones"),
        ("task_manage.get_task", TaskIdArgs, "low", False, "Read one task"),
        ("task_manage.list_tasks", ListTasksArgs, "low", False, "List research tasks"),
        ("task_manage.find_tasks", FindTasksArgs, "low", False, "Find research tasks by name, topic, or repository keywords (fuzzy). Use when the user refers to a task by description; never ask the user for a task id"),
        ("source_read.search_sources", SearchSourcesArgs, "low", False, "Search this notebook's enabled sources (web pages, pasted text, files, notes, task reports); returns [S#.#] excerpts to cite"),
        ("source_read.ask_papers", AskPapersArgs, "low", False, "Deep-read this notebook's PAPER sources with PaperQA for one question (section tree -> scored passages -> cited answer, ~30-60 s). Call only when the shown [S#.#] paper excerpts and one search_sources call are not enough (a mechanism spread over a section, a number in a table/figure). Returns a cited answer and [S#.#] passages with pages"),
        ("learning.get_state", EmptyArgs, "low", False, "Read the compact guided-learning state of this notebook (goal, route, current step and phase, weak concepts)"),
        ("learning.plan", LearningPlanArgs, "low", True, "Plan a guided-learning route for this notebook from its sources and prepare the first cited lesson + check question"),
        ("learning.record_answer", LearningAnswerArgs, "low", True, "Submit the learner's answer to the current check question; the state machine grades it and returns feedback, a hint, or the remediation"),
        ("learning.update_mastery", LearningMasteryArgs, "low", True, "Record mastery (mastered / review) of one concept; shared with flashcards and quiz"),
        ("learning.advance", LearningAdvanceArgs, "low", True, "Move the guided-learning route: begin, next, skip (我懂了，跳过), hint, or reveal (直接告诉我)"),
        ("proposal.get_state", EmptyArgs, "low", False, "Read this 开题 project's full state (stage, open questions, landscape, gaps, map, directions, contract)"),
        ("proposal.sync_research", ResearchSyncArgs, "low", True, "Research discussion only. Once per user turn sync the editable summary. values must consist of exact quotes of explicit user decisions from the current message. Put your own inferences, paraphrases or proposals in suggested. Keys: question, context, hypothesis, comparison, metric, constraints, open_questions. Do not call on simple follow-up questions"),
        ("proposal.suggest_experiment", ResearchExperimentArgs, "low", True, "Research discussion only. Save an editable draft. Use canonical method IDs from the field schema. Bandit methods: cumulative_epsilon, mabwiser_epsilon, fixed_window, adaptive_window. Coverage methods: normal_interval, percentile_bootstrap. Use exploration unless the user explicitly requests held-out evaluation. Leave unknown parameters open. This tool never prepares, approves or starts a run."),
        ("proposal.research_results", EmptyArgs, "low", False, "Read recent experiments from this discussion. Cite the experiment and link to its evidence via the result card. Missing result means there is no confirmed measurement"),
        ("proposal.record_learning", ResearchLearningArgs, "low", True, "Remember only an explicit communication preference, self-reported understanding, question to revisit, or concrete application in the current discussion. quote must be exact text in this user message. Never infer mastery"),
        ("proposal.record_intake", ProposalIntakeArgs, "low", True, "Stage intake: record the user's motivation, constraints and seed sources"),
        ("proposal.ask_frontier", ProposalAskArgs, "low", True, "Ask the current round of frontier questions as cards (each with a recommended answer). The code caps rounds and questions per depth; then STOP and wait"),
        ("proposal.record_answers", ProposalAnswersArgs, "low", True, "Record the user's answers (typed in chat) to the open frontier questions; 不知道/empty → recommended default as an assumption"),
        ("proposal.scan_landscape", ProposalScanArgs, "low", True, "Stage landscape/vet: bounded scan of papers (and repos) for the field; returns P# ids to cite. Never invent papers"),
        ("proposal.add_landscape_items", ProposalLandscapeArgs, "low", True, "Stage landscape only: put scanned work on the method-family map; refs must be P# ids"),
        ("proposal.label_landscape", ProposalLabelArgs, "low", True, "Stage landscape/converge: mark a method-family card interested/irrelevant/confusing (mentor can do this; sidebar click optional)"),
        ("proposal.flag_background_gap", ProposalGapArgs, "low", True, "Note a concept the user seems not to know (background gap)"),
        ("proposal.build_knowledge_map", ProposalMapArgs, "low", True, "Build a 3-8 node DAG knowledge map (multi-parent prereqs + related/parallel edges + optional cluster). Each node needs one diagnostic question. Prefer a graph, not a single chain. User answers in the map; never grade in chat"),
        ("proposal.teach_concept", ProposalTeachArgs, "low", True, "开题 only: get a teaching scaffold for one foundational concept (from KM/gap/topic). Then write a short tutor reply in chat; never grade"),
        ("proposal.give_analogy", ProposalAnalogyArgs, "low", True, "开题 only: get an analogy brief for one concept, then reply with one concrete metaphor"),
        ("proposal.propose_guided_learning", ProposalGuidedOfferArgs, "low", True, "开题 only: propose entering 引导学习 for a foundational gap. Shows a confirm card; does NOT navigate. User must approve; on decline stay in 开题 chat"),
        ("proposal.propose_directions", ProposalDirectionsArgs, "low", True, "Stage vet ONLY: propose candidate research directions (count capped by depth). Not for landscape/converge"),
        ("proposal.critique_direction", ProposalCritiqueArgs, "low", True, "Stage vet: add one critique to a direction; novelty/contrarian critiques must cite P#/L# evidence"),
        ("proposal.choose_direction", ProposalChooseArgs, "low", True, "Stage vet: record the direction the USER chose"),
        ("proposal.draft_contract", ProposalContractArgs, "low", True, "Stage converge/vet/contract: write fields of the research contract draft (question, scope, inclusion/exclusion, success criteria, assumptions, unknowns, must_cover)"),
        ("proposal.propose_tasks", ProposalTasksArgs, "low", True, "Stage contract ONLY (after advance from vet): split the contract into 1-4 task proposals (repo or paper_only). Calling in vet/converge returns WRONG_STAGE"),
        ("proposal.advance", _LearningMutation, "low", True, "Move to the next stage when 推进条件：已满足 AND the user agreed. Landscape no longer needs sidebar「感兴趣」; unlabeled cards become unknowns"),
        ("proposal.go_back", ProposalBackArgs, "low", True, "Return to an earlier stage when the user wants to revise it"),
        ("plan_manage.get_plan", TaskIdArgs, "low", False, "Read the latest plan"),
        ("plan_manage.submit_clarifications", SubmitClarificationsArgs, "low", True, "Submit plan clarifications"),
        ("plan_manage.approve_plan", ApprovePlanArgs, "medium", True, "Approve the current plan"),
        ("plan_manage.request_replan", ReplanArgs, "high", True, "Re-plan an existing task (requires approval; the task goes back to planning). The user reviews and approves the new plan afterwards; never approve it yourself in the same turn"),
        ("execution_manage.start_execution", MutatingTaskArgs, "high", True, "Start an approved fixed workflow"),
        ("execution_manage.get_execution_status", TaskIdArgs, "low", False, "Read a task's execution status: which steps ran, which failed or wait for approval (进度/卡在哪/哪一步失败)"),
        ("execution_manage.resolve_step_approval", ResolveStepApprovalArgs, "high", True, "Resolve a waiting execution step"),
        ("research_read.list_evidence", TaskIdArgs, "low", False, "List task evidence"),
        ("research_read.search_repositories", SearchRepositoriesArgs, "low", False, "Search GitHub repositories by name or keywords when the user wants candidate repos for a topic or a new task; the only source for repository URLs. Not for looking up a URL the user already gave, and not for adding a repo to the notebook (the user does that with composer +)"),
        ("research_read.get_artifacts", TaskIdArgs, "low", False, "Read latest research artifacts"),
        ("research_read.get_artifact_version", ArtifactArgs, "low", False, "Read one artifact version"),
        ("research_read.compare_artifact_versions", CompareArtifactArgs, "low", False, "Compare artifact versions"),
        ("research_read.scout_papers", ScoutPapersArgs, "high", True, "Run a bounded paper scout round into the task evidence ledger"),
        ("report_manage.get_report", TaskIdArgs, "low", False, "Read the current report"),
        ("report_manage.get_quality", TaskIdArgs, "low", False, "Read report quality gates"),
        ("report_manage.request_regeneration", RegenerateReportArgs, "high", True, "Regenerate ONE report section as a new version (requires approval). From chat use target_kind='section' with a key from get_report.section_keys; whole-report regeneration is not available here"),
        ("report_manage.rewrite_sentence", RewriteSentenceArgs, "high", True, "Rewrite one report sentence via section regeneration (requires approval)"),
        ("report_manage.confirm_report", ConfirmReportArgs, "high", True, "Confirm an evidence-gated report"),
    ]
    for name, args_model, risk, mutating, description in definitions:
        registry.register(
            AgentToolDefinition(
                name=name,
                version="1",
                description=description,
                args_model=args_model,
                data_model=JsonData,
                risk=risk,
                mutating=mutating,
                handler=(
                    _notebook_handler(facade, name)
                    if name.startswith(("source_read.", "learning.", "proposal.", "repro."))
                    else _handler(facade, name)
                ),
            )
        )
    return registry
