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

from sqlalchemy import func, update
from sqlmodel import Session, select

from ..kernel.tools.schema import ToolError
from ..storage import db
from ..storage.repro_memory_tables import (
    ReproArtifactTable,
    ReproCheckpointTable,
    ReproProjectTable,
    ReproRunTable,
    ReproStepTable,
)
from .flow import STAGE_ZH, VERDICT_ZH
from .verification import inside

LEASE_SECONDS = 30
ACTIVE = {"preparing", "running"}
ENVIRONMENT_REVISION_STATES = {"needs_user", "blocked", "failed", "done"}
CREDENTIAL = re.compile(
    r"(?i)(\b(?:[\w-]*(?:api[_-]?key|password|secret|token)|authorization|cookie|set-cookie)"
    r"\b[\x22\x27]?\s*[:=]\s*)(?:Bearer\s+)?(?:\x22[^\x22\n]*\x22|\x27[^\x27\n]*\x27|[^\s,;]+)"
)
URL_CREDENTIAL = re.compile(r"(https?://)[^\s/@]+:[^\s/@]+@", re.I)
SENSITIVE_FLAG = re.compile(r"(?i)(--[\w-]*(?:password|secret|token|api[-_]?key)(?:=|\s+))\S+")
TOKEN_VALUE = re.compile(r"\b(?:hf_[A-Za-z0-9]{12,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
                         r"|sk-(?:proj-)?[A-Za-z0-9_-]{16,})\b")
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)


def canonical_hash(value: dict) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def clean_text(text: str) -> str:
    text = PRIVATE_KEY.sub(lambda match: "[已隐藏]" + "\n" * match[0].count("\n"), text)
    text = TOKEN_VALUE.sub("[已隐藏]", URL_CREDENTIAL.sub(r"\1[已隐藏]@", text))
    return SENSITIVE_FLAG.sub(r"\1[已隐藏]", CREDENTIAL.sub(r"\1[已隐藏]", text))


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


def write(session: Session, run) -> None:
    if run.lease_owner and not session.execute(
        update(ReproCheckpointTable).where(ReproCheckpointTable.run_id == run.id,
                                            ReproCheckpointTable.owner == run.lease_owner)
        .values(heartbeat=time.time())
    ).rowcount:
        return
    row = session.get(ReproRunTable, run.id)
    if row is None:
        return
    checkpoint = session.get(ReproCheckpointTable, run.id)
    if checkpoint is None:
        checkpoint = ReproCheckpointTable(run_id=run.id, snapshot={})
    if checkpoint.owner is not None and checkpoint.owner != run.lease_owner:
        return
    snapshot = projection(run)
    snapshot["_workspace_attempt"] = run.workspace_attempt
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


def transition(run_id: str, current: str, target: str, plan_hash: str, *, owner: str | None = None,
               boundary: str | None = None) -> bool:
    """Atomically claim a plan across independent service processes."""
    with Session(db.get_engine()) as session:
        changed = session.execute(
            update(ReproCheckpointTable).where(
                ReproCheckpointTable.run_id == run_id,
                ReproCheckpointTable.plan_hash == plan_hash,
                ReproCheckpointTable.checkpoint != "superseded",
                ReproCheckpointTable.run_id.in_(select(ReproRunTable.id).where(ReproRunTable.status == current)),
            ).values(owner=owner, heartbeat=time.time() if owner else None,
                     checkpoint=boundary or ("claimed" if owner else "approved"))
        ).rowcount
        if changed != 1:
            return False
        checkpoint = session.get(ReproCheckpointTable, run_id)
        row = session.get(ReproRunTable, run_id)
        assert checkpoint is not None and row is not None
        row.status = target
        checkpoint.snapshot = {**checkpoint.snapshot, "status": target}
        session.commit()
        return True


def heartbeat(run_id: str, owner: str, checkpoint: str | None = None) -> bool:
    values = {"heartbeat": time.time()}
    if checkpoint is not None:
        values["checkpoint"] = checkpoint
    with Session(db.get_engine()) as session:
        changed = session.execute(
            update(ReproCheckpointTable).where(ReproCheckpointTable.run_id == run_id,
                                                ReproCheckpointTable.owner == owner).values(**values)
        ).rowcount
        session.commit()
        return changed == 1


def recover_unstarted(run, prior_id: str) -> bool:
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
        session.commit()
        return True


def revise_environment(previous, run) -> bool:
    """Preserve the previous result and transfer workspace ownership to a new attempt."""
    with Session(db.get_engine()) as session:
        changed = session.execute(
            update(ReproCheckpointTable).where(
                ReproCheckpointTable.run_id == previous.id,
                ReproCheckpointTable.checkpoint != "superseded",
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
            result["report_md"] = self.report_md
            unavailable = []
            for step in result.get("steps", []):
                logs = step.get("logs")
                if logs and any(read_verified_log(self.workspace, step["id"], stream, ref, 4 * 1024 * 1024) is None
                                for stream, ref in logs.items()):
                    unavailable.append(step.get("id"))
            result["unavailable_evidence"] = unavailable
            if unavailable:
                result["evidence_notice"] = "部分日志文件已移动、删除或发生变化，已保留原报告和校验摘要。"
            return result
        return {k: v for k, v in result.items() if k not in {
            "steps", "timeline", "questions", "fixes", "diagnoses", "artifacts", "env",
            "comparison", "report_md", "loaded_skills", "preflight", "source_changes",
        }}


def _legacy(session: Session, row: ReproRunTable, project: ReproProjectTable) -> dict:
    try:
        meta = json.loads(row.summary) if row.summary else {}
        if not isinstance(meta, dict):
            meta = {}
    except ValueError:
        meta = {}
    steps = session.exec(select(ReproStepTable).where(ReproStepTable.run_id == row.id)
                         .order_by(ReproStepTable.seq)).all()
    artifacts = session.exec(select(ReproArtifactTable).where(ReproArtifactTable.run_id == row.id)).all()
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


def _historical(session: Session, row, project, checkpoint) -> HistoricalRun:
    snapshot = dict(checkpoint.snapshot) if checkpoint else _legacy(session, row, project)
    status = row.status
    if status in ACTIVE:
        if checkpoint is None or not checkpoint.heartbeat or checkpoint.heartbeat < time.time() - LEASE_SECONDS:
            status = "interrupted" if snapshot.get("plan") else "stale"
    readonly = status not in {"awaiting_approval", "approved"}
    recoverable = bool(status == "interrupted" and checkpoint and checkpoint.checkpoint == "claimed"
                       and snapshot.get("plan"))
    workspace_attempt = snapshot.pop("_workspace_attempt", row.attempt)
    snapshot.update(status=status, readonly=readonly, attempt=row.attempt, recoverable=recoverable,
                    can_revise_environment=False)
    if readonly:
        snapshot["pending_questions"] = []
    workspace = Path(project.workspace_path) if project.workspace_path else None
    # Prior attempts may have a different workspace from the project's first attempt.
    if workspace_attempt > 1 and workspace is not None:
        workspace = workspace.parent / f"repro-{project.id}-{workspace_attempt}"
    return HistoricalRun(snapshot, workspace, checkpoint.checkpoint if checkpoint else "legacy",
                         list(checkpoint.reports) if checkpoint else [], workspace_attempt)


def _query():
    return (select(ReproRunTable, ReproProjectTable, ReproCheckpointTable)
            .join(ReproProjectTable, ReproRunTable.project_id == ReproProjectTable.id)
            .outerjoin(ReproCheckpointTable, ReproRunTable.id == ReproCheckpointTable.run_id))


def get(run_id: str) -> HistoricalRun | None:
    with Session(db.get_engine()) as session:
        row = session.exec(_query().where(ReproRunTable.id == run_id)).first()
        return _historical(session, *row) if row else None


def list_runs(limit: int = 50) -> list[dict]:
    with Session(db.get_engine()) as session:
        rows = session.exec(_query().order_by(ReproRunTable.started_at.desc()).limit(limit))
        return [_historical(session, *row).to_dict() for row in rows]
