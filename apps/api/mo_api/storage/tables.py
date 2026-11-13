"""SQLModel 表定义。

列表 / 字典字段用 JSON 列存储（SQLite 原生支持 JSON 文本）。
表模型与 API 模型分离：API 层用 models/task.py 的 Pydantic 模型。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TaskTable(SQLModel, table=True):
    __tablename__ = "tasks"

    id: str = Field(primary_key=True)
    goal: str
    repo_urls: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    paper_urls: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    output_language: str = "zh"
    template: str | None = None
    permissions: dict = Field(default_factory=dict, sa_column=Column(JSON))
    status: str = Field(index=True)
    created_at: datetime = Field(default_factory=_utcnow)
    # repo | paper_only
    research_mode: str = "repo"
    proposal_id: str | None = Field(default=None, index=True)
    contract_version: int | None = None
    research_contract: dict = Field(default_factory=dict, sa_column=Column(JSON))


class PlanTable(SQLModel, table=True):
    __tablename__ = "plans"

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    version: int = Field(index=True)
    thread_id: str
    plan_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    approved: bool = Field(default=False)
    created_at: datetime = Field(default_factory=_utcnow)


class RepoCardTable(SQLModel, table=True):
    __tablename__ = "repo_cards"

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    repo_url: str = Field(index=True)
    card_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)


class EvidenceTable(SQLModel, table=True):
    __tablename__ = "evidence_items"

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    source_uri: str = Field(index=True)
    locator: str | None = Field(default=None, index=True)
    evidence_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)


class ComparisonTable(SQLModel, table=True):
    __tablename__ = "comparisons"

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True, unique=True)
    comparison_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    generated_at: datetime = Field(default_factory=_utcnow)


class ReproducibilityTable(SQLModel, table=True):
    __tablename__ = "reproducibility_reports"

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True, unique=True)
    report_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    generated_at: datetime = Field(default_factory=_utcnow)


class ReportTable(SQLModel, table=True):
    __tablename__ = "reports"

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True, unique=True)
    report_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    generated_at: datetime = Field(default_factory=_utcnow)


class ReportSectionSeedTable(SQLModel, table=True):
    """报告章节种子持久化表。"""

    __tablename__ = "report_section_seeds"

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    section_key: str = Field(index=True)
    node: str = Field(index=True)
    seed_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime | None = None


class NodeEventTable(SQLModel, table=True):
    __tablename__ = "node_events"
    __table_args__ = (
        UniqueConstraint("task_id", "seq", name="uq_node_events_task_seq"),
    )

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    seq: int = Field(index=True)
    node: str
    status: str
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)


class ExecutionLeaseTable(SQLModel, table=True):
    __tablename__ = "execution_leases"

    task_id: str = Field(primary_key=True)
    owner_id: str = Field(index=True)
    acquired_at: datetime = Field(default_factory=_utcnow)
    heartbeat_at: datetime = Field(default_factory=_utcnow)
    expires_at: datetime = Field(index=True)


class PendingInterruptTable(SQLModel, table=True):
    __tablename__ = "pending_interrupts"

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    node: str = Field(index=True)
    kind: str = Field(index=True)
    status: str = Field(index=True)
    reason: str
    required_action: str
    risk: str
    idempotency_key: str = Field(index=True, unique=True)
    created_at: datetime = Field(default_factory=_utcnow)
    resolved_at: datetime | None = None
    approval_scope: dict | None = Field(default=None, sa_column=Column(JSON, nullable=True))


class ReportGenerationOperationTable(SQLModel, table=True):
    __tablename__ = "report_generation_operations"

    operation_key: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    owner_id: str = Field(index=True)
    status: str = Field(index=True)
    started_at: datetime = Field(default_factory=_utcnow)
    completed_at: datetime | None = None
    report_id: str | None = Field(default=None, index=True)
    error_summary: str | None = None
    reader_contract_version: str | None = None


class ResearchArtifactTable(SQLModel, table=True):
    __tablename__ = "research_artifacts"
    __table_args__ = (
        UniqueConstraint(
            "task_id", "artifact_type", "version",
            name="uq_research_artifacts_task_type_version",
        ),
    )

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    artifact_type: str = Field(index=True)
    version: int = Field(index=True)
    schema_version: str
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    claims: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    evidence_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    provenance: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow, index=True)
    supersedes_id: str | None = Field(default=None, index=True)


class ReportSnapshotTable(SQLModel, table=True):
    __tablename__ = "report_snapshots"
    __table_args__ = (
        UniqueConstraint("task_id", "version", name="uq_report_snapshots_task_version"),
    )

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    version: int = Field(index=True)
    schema_version: str
    report_template: str
    artifact_references: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    sections: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    markdown: str
    pending_warnings: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    dependency_warnings: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    status: str = Field(index=True)
    quality_evaluation_id: str | None = Field(default=None, index=True)
    provenance: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow, index=True)
    confirmed_at: datetime | None = None
    supersedes_id: str | None = Field(default=None, index=True)
    conclusion_status: str | None = Field(default=None)
    reading_time_minutes: int | None = Field(default=None)
    narrative_workflow_version: str | None = Field(default=None)
    reader_ready: bool = Field(default=False)
    output_language: str | None = Field(default=None)
    support_manifest: dict | None = Field(default=None, sa_column=Column(JSON))
    reader_contract_version: str | None = Field(default=None)
    publication_level: str | None = Field(default=None, index=True)
    gap_summary: dict | None = Field(default=None, sa_column=Column(JSON))


class ReportLedgerClaimTable(SQLModel, table=True):
    """One evidence-required report sentence (a claim) of a narrative snapshot."""

    __tablename__ = "report_ledger_claims"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "claim_key", name="uq_report_ledger_claim"),
    )

    id: str = Field(primary_key=True)
    snapshot_id: str = Field(index=True)
    task_id: str = Field(index=True)
    ledger_version: str = "ledger-v1"
    section_key: str
    claim_key: str                  # f"{section_key}:{sentence_id}"
    sentence_id: str                # P1-10 sentence_units()
    block_id: str
    ordinal: int
    text_hash: str                  # narrative_sentence_hash(text)
    kind: str                       # NarrativeSentenceKind value
    granularity: str = "sentence"   # D2：固定 sentence【待负责人确认 D2】
    criticality: str                # critical | non_critical【待负责人确认 D3】
    verdict: str                    # supported | contradicted | insufficient
    support_claim_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)


class ReportLedgerLinkTable(SQLModel, table=True):
    """Claim -> evidence fragment link with a stance judgment."""

    __tablename__ = "report_ledger_links"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_id", "claim_key", "evidence_id", "support_claim_id",
            name="uq_report_ledger_link",
        ),
    )

    id: str = Field(primary_key=True)
    snapshot_id: str = Field(index=True)
    task_id: str = Field(index=True)
    claim_key: str
    evidence_id: str = Field(index=True)
    support_claim_id: str
    relationship: str               # support | contradiction（锚点原样）
    origin: str                     # model_anchor（P1-17）| server_retrieval（预留）
    stance: str                     # supports | refutes | neutral | unverified
    confidence: float | None = None
    judge: str | None = None        # grounding_review_v1 | llm:<profile_id>:<prompt_version> | nli:<model>
    created_at: datetime = Field(default_factory=_utcnow)


class ReportCallReservationTable(SQLModel, table=True):
    __tablename__ = "report_call_reservations"
    __table_args__ = (
        UniqueConstraint(
            "operation_key",
            "stage_key",
            "attempt",
            name="uq_report_call_reservation",
        ),
    )

    reservation_id: str = Field(primary_key=True)
    operation_key: str = Field(index=True)
    stage_key: str
    attempt: int
    state: str
    created_at: datetime = Field(default_factory=_utcnow)
    grant_id: str | None = Field(default=None, index=True)


class ReportBudgetGrantTable(SQLModel, table=True):
    """One approved report send budget. Approval does not start the clock."""

    __tablename__ = "report_budget_grants"
    __table_args__ = (
        UniqueConstraint(
            "source_request_id",
            name="uq_report_budget_grant_source",
        ),
    )

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    plan_version: int
    research_fingerprint: str
    interrupt_id: str | None = Field(default=None, index=True)
    source_request_id: str
    mode: str
    max_logical_calls: int
    max_transport_attempts: int
    max_wall_seconds: int
    activated_at: datetime | None = None
    deadline_at: datetime | None = None
    acknowledge_unknown: bool = Field(default=False)
    status: str = Field(index=True)


class ReportRecoveryRequestTable(SQLModel, table=True):
    __tablename__ = "report_recovery_requests"

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    interrupt_id: str = Field(index=True)
    idempotency_key: str = Field(index=True)
    payload_hash: str
    decision: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)


class ExecutionBoundaryTable(SQLModel, table=True):
    __tablename__ = "execution_boundaries"

    interrupt_id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    plan_version: int
    input_fingerprint: str
    failure_code: str | None = None
    failure_data: dict | None = Field(default=None, sa_column=Column(JSON))


class ExecutionStartIntentTable(SQLModel, table=True):
    __tablename__ = "execution_start_intents"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "idempotency_key",
            name="uq_execution_start_intent",
        ),
    )

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    plan_version: int | None = None
    interrupt_id: str | None = Field(default=None, index=True)
    input_fingerprint: str
    approved_budget_id: str | None = None
    idempotency_key: str
    payload_hash: str
    status: str = Field(index=True)
    requested_at: datetime = Field(default_factory=_utcnow)


class ReportRegenerationPlanTable(SQLModel, table=True):
    __tablename__ = "report_regeneration_plans"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "idempotency_key",
            name="uq_report_regeneration_plan_idempotency",
        ),
    )

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    idempotency_key: str
    payload_hash: str
    plan: dict = Field(default_factory=dict, sa_column=Column(JSON))
    status: str = Field(index=True)
    created_at: datetime = Field(default_factory=_utcnow)


class ReportGenerationStageTable(SQLModel, table=True):
    """Durable narrative stage projection, keyed by its exact generation input."""

    __tablename__ = "report_generation_stages"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "plan_version",
            "artifact_source_fingerprint",
            "stage_name",
            "section_key",
            "input_fingerprint",
            "prompt_version",
            "logical_route",
            "model_profile_id",
            "attempt_number",
            name="uq_report_generation_stage_input",
        ),
    )

    id: str = Field(primary_key=True)
    operation_key: str = Field(index=True)
    task_id: str = Field(index=True)
    plan_version: int = Field(index=True)
    artifact_source_fingerprint: str
    stage_name: str = Field(index=True)
    # The empty string is the persisted report-wide section key so SQLite's
    # NULL uniqueness rules cannot permit duplicate report-wide stages.
    section_key: str = Field(default="", index=True)
    input_fingerprint: str
    prompt_version: str
    logical_route: str = Field(default="legacy")
    model_profile_id: str
    status: str = Field(index=True)
    attempt_number: int = Field(default=1)
    structured_output: dict[str, object] | None = Field(default=None, sa_column=Column(JSON))
    output_fingerprint: str | None = None
    error_summary: str | None = None
    output_validation_status: str | None = Field(default=None, index=True)
    failure_data: dict | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow, index=True)
    updated_at: datetime = Field(default_factory=_utcnow, index=True)


class ReportTransportLedgerTable(SQLModel, table=True):
    """One row per transport attempt. The count survives a new connection."""

    __tablename__ = "report_transport_ledger"
    __table_args__ = (
        UniqueConstraint(
            "operation_key",
            "transport_attempt_id",
            name="uq_report_transport_attempt",
        ),
    )

    ledger_id: str = Field(primary_key=True)
    operation_key: str = Field(index=True)
    logical_call_id: str = Field(index=True)
    transport_attempt_id: str
    parent_call_id: str | None = None
    request_state: str
    issue_fingerprint: str | None = Field(default=None, index=True)
    repair_strategy: str | None = None
    grant_id: str | None = Field(default=None, index=True)
    stage_key: str | None = None
    created_at: datetime = Field(default_factory=_utcnow)


class ReportQualityEvaluationTable(SQLModel, table=True):
    __tablename__ = "report_quality_evaluations"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_id", "evaluator_version",
            name="uq_report_quality_snapshot_evaluator",
        ),
    )

    id: str = Field(primary_key=True)
    snapshot_id: str = Field(index=True)
    task_id: str = Field(index=True)
    evaluator_version: str
    evaluation_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow, index=True)


class ReportFeedbackTable(SQLModel, table=True):
    __tablename__ = "report_feedback"
    __table_args__ = (
        UniqueConstraint(
            "task_id", "idempotency_key", name="uq_report_feedback_task_key"
        ),
    )

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    target_kind: str = Field(index=True)
    target_key: str = Field(index=True)
    base_version: int
    idempotency_key: str = Field(index=True)
    feedback_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow, index=True)


class ResearchGenerationOperationTable(SQLModel, table=True):
    __tablename__ = "research_generation_operations"

    operation_key: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    owner: str = Field(index=True)
    target_kind: str = Field(index=True)
    target_key: str = Field(index=True)
    base_version: int | None = None
    input_fingerprint: str
    status: str = Field(index=True)
    result_artifact_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    result_snapshot_id: str | None = Field(default=None, index=True)
    started_at: datetime = Field(default_factory=_utcnow)
    completed_at: datetime | None = None
    error_summary: str | None = None


class ReportOperationReconciliationAuditTable(SQLModel, table=True):
    """Evidence that a startup repair changed a historical projection.

    This is an audit of one repair, not a third operation status.
    """

    __tablename__ = "report_operation_reconciliation_audits"

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    operation_key: str = Field(index=True)
    evidence: str
    previous_reader_status: str | None = None
    previous_research_status: str | None = None
    applied_status: str
    created_at: datetime = Field(default_factory=_utcnow, index=True)


class MechanismExplainerTable(SQLModel, table=True):
    """One saved mechanism explanation for a repository snapshot."""

    __tablename__ = "mechanism_explainers"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "plan_version",
            "source_uri",
            "input_fingerprint",
            name="uq_mechanism_explainers_fingerprint",
        ),
    )

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    plan_version: int | None = Field(default=None, index=True)
    source_uri: str
    snapshot_ref: str | None = None
    schema_version: str = "mechanism-v1"
    input_fingerprint: str
    status: str
    payload: str
    created_at: datetime = Field(default_factory=_utcnow)


class PaperRecordTable(SQLModel, table=True):
    """Cached paper metadata. Full text is kept when a later upsert has none."""

    __tablename__ = "paper_records"

    paper_key: str = Field(primary_key=True)
    record_json: str
    fulltext_kind: str | None = None
    fulltext: str | None = None
    fetched_at: datetime
    updated_at: datetime


class PaperCardTable(SQLModel, table=True):
    """One verified card for a paper and excerpt fingerprint. Template cards are not stored."""

    __tablename__ = "paper_cards"
    __table_args__ = (
        UniqueConstraint(
            "paper_key",
            "card_version",
            "input_fingerprint",
            name="uq_paper_cards_fingerprint",
        ),
    )

    id: str = Field(primary_key=True)
    paper_key: str = Field(index=True)
    card_version: str
    input_fingerprint: str
    card_json: str
    created_at: datetime


class PaperScoutResultTable(SQLModel, table=True):
    """One paper-scout result for a task plan."""

    __tablename__ = "paper_scout_results"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "plan_version",
            "fingerprint",
            name="uq_paper_scout_results_fingerprint",
        ),
    )

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    plan_version: int | None = None
    fingerprint: str
    result_json: str
    created_at: datetime


from .types import apply_utc_datetime as _apply_utc_datetime  # noqa: E402

_apply_utc_datetime(SQLModel.metadata)
