"""Short transactions for reproduction projections and compare-and-set execution claims."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import delete, func, or_, update
from sqlalchemy.orm import defer
from sqlmodel import Session, select

from ..kernel.tools.schema import ToolError
from ..storage import db
from ..storage.repro_memory_tables import (
    ReproArtifactTable,
    ReproCheckpointTable,
    ReproProjectTable,
    ReproRequestTable,
    ReproRunTable,
    ReproStepTable,
)
from .flow import STAGE_ZH, VERDICT_ZH
from .verification import inside

LEASE_SECONDS = 30
ACTIVE = {"preparing", "running"}
ENVIRONMENT_REVISION_STATES = {"needs_user", "blocked", "failed", "done"}
RECOVERY_STATES = ENVIRONMENT_REVISION_STATES | {"cancelled", "interrupted"}
RETIRED_CHECKPOINTS = ("superseded", "recovered", "recovery_planned")
EXECUTION_POLICY_SCHEMA_VERSION = 1
EXECUTION_POLICY_UNSUPPORTED = "EXECUTION_POLICY_UNSUPPORTED"
EXECUTION_POLICY_UNSUPPORTED_MESSAGE = "此运行使用较新的执行策略，需要兼容版本恢复。"
CREDENTIAL = re.compile(
    r"(?i)(\b(?:[\w-]*(?:api[_-]?key|password|secret|token)|authorization|cookie|set-cookie)"
    r"\b[\x22\x27]?\s*[:=]\s*)(?:Bearer\s+)?(?:\x22[^\x22\n]*\x22|\x27[^\x27\n]*\x27|[^\s,;]+)"
)
URL_CREDENTIAL = re.compile(r"(https?://)[^\s/@]+:[^\s/@]+@", re.I)
SENSITIVE_FLAG = re.compile(r"(?i)(--[\w-]*(?:password|secret|token|api[-_]?key)(?:=|\s+))\S+")
TOKEN_VALUE = re.compile(r"\b(?:hf_[A-Za-z0-9]{12,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
                         r"|sk-(?:proj-)?[A-Za-z0-9_-]{16,})\b")
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)
_LINE_BREAK = re.compile(r"(\r\n|[\r\n\v\f\x1c-\x1e\x85\u2028\u2029])")


def canonical_hash(value: dict) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def redact_preserving_lines(text: str, replacement: str) -> str:
    parts = _LINE_BREAK.split(text)
    parts[::2] = [replacement if part else "" for part in parts[::2]]
    return "".join(parts)


def clean_text(text: str, *, preserve_lines: bool = False) -> str:
    if preserve_lines:
        text = PRIVATE_KEY.sub(lambda match: redact_preserving_lines(match[0], "[已隐藏]"), text)
        text = CREDENTIAL.sub(lambda match: match[1] + redact_preserving_lines(
            match[0][len(match[1]):], "[已隐藏]"
        ), text)
    else:
        text = PRIVATE_KEY.sub(lambda match: "[已隐藏]" + "\n" * match[0].count("\n"), text)
    text = TOKEN_VALUE.sub("[已隐藏]", URL_CREDENTIAL.sub(r"\1[已隐藏]@", text))
    if not preserve_lines:
        text = CREDENTIAL.sub(r"\1[已隐藏]", text)
    return SENSITIVE_FLAG.sub(r"\1[已隐藏]", text)


def read_verified_log(workspace: Path | None, step_id: str, stream: str, ref: dict, limit: int) -> bytes | None:
    expected = f".mo/evidence/{step_id}.{stream}.txt"
    if (workspace is None or stream not in {"stdout", "stderr"} or not re.fullmatch("[0-9a-f]{12}", step_id)
            or ref.get("path") != expected or not ref.get("sha256")):
        return None
    try:
        path = inside(workspace, expected)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags), "rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
                return None
            data = file.read(limit + 1)
        if len(data) <= limit and hashlib.sha256(data).hexdigest() == ref["sha256"]:
            return data
    except (OSError, ToolError):
        pass
    return None


def scrub(value):
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, list):
        cleaned = [scrub(item) for item in value]
        for i, item in enumerate(value[:-1]):
            if isinstance(item, str) and SENSITIVE_FLAG.fullmatch(item + " x"):
                cleaned[i + 1] = "[已隐藏]"
        return cleaned
    if isinstance(value, dict):
        return {key: scrub(item) for key, item in value.items()}
    return value


def projection(run) -> dict:
    result = run.to_dict(full=True)
    # Tool arguments and reasoning can contain copied source text. Durable history retains
    # the tool/stage index and verified evidence instead of persisting these raw transcripts.
    for key in ("questions", "pending_questions"):
        result[key] = [{k: v for k, v in q.items() if k not in {"answer", "answer_display"}}
                       if q.get("kind") == "secret" else q for q in result.get(key, [])]
    result["timeline"] = [
        {k: v for k, v in event.items() if k not in {"reasoning", "result", "tool_calls"}}
        for event in result.get("timeline", [])
    ]
    return scrub(result)


def touch_owner(session: Session, run_id: str, owner: str) -> bool:
    now = time.time()
    return session.execute(update(ReproCheckpointTable).where(
        ReproCheckpointTable.run_id == run_id, ReproCheckpointTable.owner == owner,
        or_(ReproCheckpointTable.heartbeat.is_(None), ReproCheckpointTable.heartbeat >= now - LEASE_SECONDS),
    ).values(heartbeat=now)).rowcount == 1


def _supports_execution_policy(policy) -> bool:
    # Snapshots written before policies were versioned used the same fields without the marker.
    if not isinstance(policy, dict):
        return False
    version = policy.get("schema_version", EXECUTION_POLICY_SCHEMA_VERSION)
    return type(version) is int and version == EXECUTION_POLICY_SCHEMA_VERSION


def write(session: Session, run) -> None:
    if run.lease_owner and not touch_owner(session, run.id, run.lease_owner):
        return
    row = session.get(ReproRunTable, run.id)
    if row is None:
        return
    checkpoint = session.get(ReproCheckpointTable, run.id)
    if checkpoint is None:
        checkpoint = ReproCheckpointTable(run_id=run.id, snapshot={})
    if checkpoint.owner is not None and checkpoint.owner != run.lease_owner:
        return
    if not _supports_execution_policy(checkpoint.snapshot.get("_execution_policy", {})):
        return
    snapshot = projection(run)
    snapshot["_workspace_attempt"] = run.workspace_attempt
    snapshot["_execution_policy"] = scrub({**run.execution_policy, "schema_version": EXECUTION_POLICY_SCHEMA_VERSION})
    checkpoint.snapshot = snapshot
    checkpoint.plan_hash = run.plan["hash"] if run.plan else None
    checkpoint.checkpoint = run.checkpoint
    checkpoint.heartbeat = time.time() if run.status in ACTIVE and run.lease_owner else None
    checkpoint.owner = run.lease_owner if run.status not in {"done", "failed", "cancelled", "interrupted"} else None
    if run.report_md:
        report = clean_text(run.report_md)
        reports = list(checkpoint.reports)
        digest = hashlib.sha256(report.encode()).hexdigest()
        if not reports or reports[-1]["sha256"] != digest:
            reports.append({"version": len(reports) + 1, "sha256": digest, "content": report})
            checkpoint.reports = reports
        snapshot["report_version"] = reports[-1]["version"]
        run.report_version = reports[-1]["version"]
    row.status, row.stage = run.status, run.flow.stage
    row.finished_at = datetime.fromtimestamp(run.finished, timezone.utc) if run.finished else None
    row.summary = json.dumps({key: snapshot.get(key) for key in (
        "verdict", "summary", "cost_usd", "rounds", "question_rounds", "verification_target",
        "verification", "session_id")}, ensure_ascii=False)
    project = session.get(ReproProjectTable, run.project_id)
    if project is not None:
        project.status = run.status
    session.add(checkpoint)


def transition(run_id: str, current: str, target: str, plan_hash: str | None, *, owner: str | None = None,
               boundary: str | None = None, research_plan: dict | None = None) -> bool:
    """Atomically claim a run across independent service processes."""
    with Session(db.get_engine()) as session:
        changed = session.execute(
            update(ReproCheckpointTable).where(
                ReproCheckpointTable.run_id == run_id,
                ReproCheckpointTable.plan_hash == plan_hash,
                ReproCheckpointTable.checkpoint.notin_(RETIRED_CHECKPOINTS),
                ReproCheckpointTable.run_id.in_(select(ReproRunTable.id).where(ReproRunTable.status == current)),
            ).values(owner=owner, heartbeat=time.time() if owner else None,
                     checkpoint=boundary or ("claimed" if owner else "approved"))
        ).rowcount
        if changed != 1:
            return False
        if research_plan is not None:
            from .research_execution import reserve_attempt
            from .service import ReproError

            if not reserve_attempt(session, research_plan, run_id):
                raise ReproError("RESEARCH_BUDGET_EXHAUSTED", "当前研究已归档或已用完实验次数与时长预算。")
        checkpoint = session.get(ReproCheckpointTable, run_id)
        row = session.get(ReproRunTable, run_id)
        assert checkpoint is not None and row is not None
        row.status = target
        checkpoint.snapshot = {**checkpoint.snapshot, "status": target}
        session.commit()
        return True


def heartbeat(run_id: str, owner: str, checkpoint: str | None = None) -> bool:
    now = time.time()
    values = {"heartbeat": now}
    if checkpoint is not None:
        values["checkpoint"] = checkpoint
    with Session(db.get_engine()) as session:
        changed = session.execute(
            update(ReproCheckpointTable).where(
                ReproCheckpointTable.run_id == run_id, ReproCheckpointTable.owner == owner,
                or_(ReproCheckpointTable.heartbeat.is_(None), ReproCheckpointTable.heartbeat >= now - LEASE_SECONDS),
            ).values(**values)
        ).rowcount
        session.commit()
        return changed == 1


def recover_unstarted(run, prior_id: str, *, request_id: str | None = None, input_hash: str | None = None) -> bool:
    """Fence off an expired claimant before creating a fresh, already approved attempt."""
    with Session(db.get_engine()) as session:
        changed = session.execute(
            update(ReproCheckpointTable).where(
                ReproCheckpointTable.run_id == prior_id,
                ReproCheckpointTable.checkpoint == "claimed",
                ReproCheckpointTable.plan_hash == run.plan["hash"],
                ReproCheckpointTable.heartbeat < time.time() - LEASE_SECONDS,
            ).values(owner=f"recovered:{run.id}", heartbeat=None, checkpoint="recovered")
        ).rowcount
        if changed != 1:
            return False
        previous = session.get(ReproRunTable, prior_id)
        if previous is None or previous.status not in ACTIVE:
            return False
        previous.status = "interrupted"
        previous.finished_at = datetime.now(timezone.utc)
        _insert_attempt(session, run, reuse_workspace=bool(run.plan["environment"].get("workspace_venv")))
        if request_id:
            from .requests import _save
            _save(session, prior_id, request_id, input_hash, run, 'continue')
        session.commit()
        return True


def revise_environment(previous, run) -> bool:
    """Preserve the previous result and transfer workspace ownership to a new attempt."""
    with Session(db.get_engine()) as session:
        changed = session.execute(
            update(ReproCheckpointTable).where(
                ReproCheckpointTable.run_id == previous.id,
                ReproCheckpointTable.checkpoint.notin_(RETIRED_CHECKPOINTS),
                ReproCheckpointTable.plan_hash == previous.plan["hash"],
                ReproCheckpointTable.run_id.in_(
                    select(ReproRunTable.id).where(ReproRunTable.status == previous.status,
                                                  ReproRunTable.status.in_(ENVIRONMENT_REVISION_STATES))),
            ).values(owner=f"superseded:{run.id}", heartbeat=None, checkpoint="superseded")
        ).rowcount
        if changed != 1:
            return False
        checkpoint = session.get(ReproCheckpointTable, previous.id)
        assert checkpoint is not None
        checkpoint.snapshot = {**checkpoint.snapshot, "superseded_by": run.id}
        _insert_attempt(session, run, reuse_workspace=True)
        session.commit()
        return True


def create_recovery(previous, run, *, reuse_workspace: bool) -> str | None:
    """Fence the prior attempt and insert a new draft in the same transaction."""
    before = previous.snapshot["status"]
    allowed = {before} if before != "interrupted" else ACTIVE | {before}
    with Session(db.get_engine()) as session:
        changed = session.execute(
            update(ReproCheckpointTable).where(
                ReproCheckpointTable.run_id == previous.snapshot["id"],
                ReproCheckpointTable.plan_hash == previous.snapshot["plan"]["hash"],
                ReproCheckpointTable.checkpoint == previous.checkpoint,
                ReproCheckpointTable.checkpoint.notin_(RETIRED_CHECKPOINTS),
                or_(ReproCheckpointTable.heartbeat.is_(None),
                    ReproCheckpointTable.heartbeat < time.time() - LEASE_SECONDS),
                ReproCheckpointTable.run_id.in_(select(ReproRunTable.id).where(ReproRunTable.status.in_(allowed))),
            ).values(owner=f"recovery:{run.id}", heartbeat=None, checkpoint="recovery_planned")
        ).rowcount
        checkpoint = session.get(ReproCheckpointTable, previous.snapshot["id"])
        if checkpoint is None:
            return None
        if changed != 1:
            candidate_id = checkpoint.snapshot.get("recovery_candidate_id")
            candidate = session.get(ReproRunTable, candidate_id) if candidate_id else None
            return candidate.id if candidate and candidate.status in {"awaiting_approval", "approved"} else None
        if before == "interrupted":
            row = session.get(ReproRunTable, previous.snapshot["id"])
            row.status = "interrupted"
            row.finished_at = row.finished_at or datetime.now(timezone.utc)
        checkpoint.snapshot = {**checkpoint.snapshot, "recovery_candidate_id": run.id}
        _insert_attempt(session, run, reuse_workspace=reuse_workspace)
        session.commit()
        return run.id


def _insert_attempt(session: Session, run, *, reuse_workspace: bool) -> None:
    run.attempt = session.exec(select(func.max(ReproRunTable.attempt)).where(
        ReproRunTable.project_id == run.project_id)).one() + 1
    if not reuse_workspace:
        run.workspace_attempt = run.attempt
        run.workspace = run.workspace.parent / f"repro-{run.project_id}-{run.attempt}"
    session.add(ReproRunTable(id=run.id, project_id=run.project_id, attempt=run.attempt,
                              status=run.status, stage=run.flow.stage))
    session.flush()
    write(session, run)


@dataclass
class HistoricalRun:
    snapshot: dict
    workspace: Path | None
    checkpoint: str
    reports: list
    workspace_attempt: int
    execution_policy: dict

    @property
    def report_md(self) -> str | None:
        if self.snapshot.get("report_md"):
            return self.snapshot["report_md"]
        if self.checkpoint == "legacy" and self.workspace is not None:
            try:
                path = inside(self.workspace, ".mo/report.md")
                info = path.stat()
                if stat.S_ISREG(info.st_mode) and info.st_size <= 2 * 1024 * 1024:
                    return clean_text(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, ToolError):
                pass
        return None

    def to_dict(self, full: bool = False) -> dict:
        result = {**self.snapshot}
        if full:
            from .compare import target_metric_rows

            result["report_md"] = self.report_md
            unavailable = []
            for step in result.get("steps", []):
                logs = step.get("logs")
                if logs and any(read_verified_log(self.workspace, step["id"], stream, ref, 4 * 1024 * 1024) is None
                                for stream, ref in logs.items()):
                    unavailable.append(step.get("id"))
            result["unavailable_evidence"] = unavailable
            result["target_metrics"] = target_metric_rows(result.get("verification_target"), result.get("steps", []))
            if unavailable:
                result["evidence_notice"] = "部分日志文件已移动、删除或发生变化，已保留原报告和校验摘要。"
            return result
        return {k: v for k, v in result.items() if k not in {
            "steps", "timeline", "questions", "fixes", "diagnoses", "artifacts", "env",
            "comparison", "target_metrics", "report_md", "loaded_skills", "preflight", "source_changes",
        }}


def _legacy(session: Session, row: ReproRunTable, project: ReproProjectTable, *, summary_only: bool = False) -> dict:
    try:
        meta = json.loads(row.summary) if row.summary else {}
        if not isinstance(meta, dict):
            meta = {}
    except ValueError:
        meta = {}
    steps = [] if summary_only else session.exec(select(ReproStepTable).where(ReproStepTable.run_id == row.id)
                         .order_by(ReproStepTable.seq)).all()
    artifacts = [] if summary_only else session.exec(select(ReproArtifactTable).where(ReproArtifactTable.run_id == row.id)).all()
    return scrub({
        **meta, "id": row.id, "project_id": project.id, "title": project.title,
        "repo_url": project.repo_url, "paper_ref": project.paper_ref, "status": row.status,
        "stage": row.stage, "stage_zh": STAGE_ZH.get(row.stage), "mode": "reproduce",
        "verdict_zh": VERDICT_ZH.get(meta.get("verdict")),
        "started": row.started_at.timestamp(), "finished": row.finished_at.timestamp() if row.finished_at else None,
        "pending_questions": [], "env": project.env_snapshot or {},
        "steps": [{"id": s.id, "seq": s.seq, "stage": s.stage, "kind": s.kind,
                   "command": s.command, "exit_code": s.exit_code, "status": s.outcome, **(s.evidence or {})}
                  for s in steps if s.kind in {"command", "bash", "download"}],
        "artifacts": [{"kind": a.kind, "path": a.path, "sha256": a.sha256, "size_bytes": a.size_bytes}
                      for a in artifacts],
    })


def _historical(session: Session, row, project, checkpoint, *, summary_only: bool = False) -> HistoricalRun:
    snapshot = dict(checkpoint.snapshot) if checkpoint else _legacy(session, row, project, summary_only=summary_only)
    status = row.status
    if status in ACTIVE:
        if checkpoint is None or not checkpoint.heartbeat or checkpoint.heartbeat < time.time() - LEASE_SECONDS:
            status = "interrupted" if snapshot.get("plan") else "stale"
    workspace_attempt = snapshot.pop("_workspace_attempt", row.attempt)
    execution_policy = snapshot.pop("_execution_policy", {})
    policy_supported = _supports_execution_policy(execution_policy)
    readonly = not policy_supported or status not in {"awaiting_approval", "approved"}
    readonly = readonly or bool(checkpoint and checkpoint.checkpoint in RETIRED_CHECKPOINTS)
    recoverable = bool(policy_supported and status == "interrupted" and checkpoint and checkpoint.checkpoint == "claimed"
                       and snapshot.get("plan"))
    snapshot.update(status=status, readonly=readonly, attempt=row.attempt, recoverable=recoverable,
                    can_revise_environment=False, timer_running=False)
    if checkpoint and checkpoint.checkpoint == 'superseded' and (checkpoint.owner or '').startswith('revision:'):
        snapshot['revision_candidate_id'] = checkpoint.owner.removeprefix('revision:')
    snapshot["can_recover"] = bool(policy_supported and snapshot.get("plan") and status in RECOVERY_STATES
                                   and not snapshot.get("superseded_by") and not snapshot.get("recovery_candidate_id")
                                   and (checkpoint is not None and checkpoint.checkpoint != "recovered"))
    if not policy_supported:
        snapshot.update(error_code=EXECUTION_POLICY_UNSUPPORTED, error=EXECUTION_POLICY_UNSUPPORTED_MESSAGE)
    if readonly:
        snapshot["pending_questions"] = []
    workspace = Path(project.workspace_path) if project.workspace_path else None
    # Prior attempts may have a different workspace from the project's first attempt.
    if workspace_attempt > 1 and workspace is not None:
        workspace = workspace.parent / f"repro-{project.id}-{workspace_attempt}"
    return HistoricalRun(snapshot, workspace, checkpoint.checkpoint if checkpoint else "legacy",
                         list(checkpoint.reports) if checkpoint and not summary_only else [], workspace_attempt, execution_policy)


def _query():
    return (select(ReproRunTable, ReproProjectTable, ReproCheckpointTable)
            .join(ReproProjectTable, ReproRunTable.project_id == ReproProjectTable.id)
            .outerjoin(ReproCheckpointTable, ReproRunTable.id == ReproCheckpointTable.run_id))


def get(run_id: str) -> HistoricalRun | None:
    with Session(db.get_engine()) as session:
        row = session.exec(_query().where(ReproRunTable.id == run_id)).first()
        return _historical(session, *row) if row else None


def research_runs(cid: str) -> dict[str, list[HistoricalRun]]:
    with Session(db.get_engine()) as session:
        rows = session.exec(_query().options(defer(ReproCheckpointTable.reports))
                            .where(ReproProjectTable.notebook_id == cid)
                            .where(ReproCheckpointTable.snapshot['plan']['research_study']['experiment_id'].as_string().is_not(None))
                            .order_by(ReproRunTable.attempt)).all()
        result: dict[str, list[HistoricalRun]] = {}
        for run, project, checkpoint in rows:
            result.setdefault(project.id, []).append(_historical(session, run, project, checkpoint, summary_only=True))
        return result


def list_runs(limit: int | None = None) -> list[dict]:
    with Session(db.get_engine()) as session:
        rows = session.exec(_query().options(defer(ReproCheckpointTable.reports))
                            .order_by(ReproRunTable.started_at.desc(), ReproRunTable.id.desc()).limit(limit))
        return [_historical(session, *row, summary_only=True).to_dict() for row in rows]


class HistoryInUse(ValueError):
    """A project has an active attempt and cannot be removed from history."""


def delete_history(run_id: str, active_run_ids: set[str]) -> list[str]:
    """Delete one project's history without touching the shared source or workspace."""
    with Session(db.get_engine()) as session:
        # Take SQLite's write lock before reading attempts or checking execution ownership.
        # Execution claims and recovery insertions then happen entirely before or after deletion.
        session.execute(update(ReproRunTable).where(ReproRunTable.id == run_id).values(id=run_id))
        selected = session.get(ReproRunTable, run_id)
        if selected is None:
            return []
        project_id = selected.project_id
        attempts = session.exec(
            select(ReproRunTable.id, ReproRunTable.status, ReproCheckpointTable.plan_hash,
                   ReproCheckpointTable.owner, ReproCheckpointTable.heartbeat)
            .outerjoin(ReproCheckpointTable, ReproRunTable.id == ReproCheckpointTable.run_id)
            .where(ReproRunTable.project_id == project_id)
        ).all()
        lease_cutoff = time.time() - LEASE_SECONDS
        for attempt_id, status, plan_hash, owner, heartbeat in attempts:
            legacy_without_lease = status in ACTIVE and plan_hash is None and heartbeat is None
            if (attempt_id in active_run_ids or (owner and heartbeat is not None and heartbeat >= lease_cutoff)
                    or legacy_without_lease):
                raise HistoryInUse

        project_runs = select(ReproRunTable.id).where(ReproRunTable.project_id == project_id)
        session.execute(delete(ReproArtifactTable).where(ReproArtifactTable.run_id.in_(project_runs)))
        session.execute(delete(ReproStepTable).where(ReproStepTable.run_id.in_(project_runs)))
        session.execute(delete(ReproRequestTable).where(ReproRequestTable.source_run_id.in_(project_runs)))
        session.execute(delete(ReproCheckpointTable).where(ReproCheckpointTable.run_id.in_(project_runs)))
        session.execute(delete(ReproRunTable).where(ReproRunTable.project_id == project_id))
        session.execute(delete(ReproProjectTable).where(ReproProjectTable.id == project_id))
        session.commit()
        return [row.id for row in attempts]
