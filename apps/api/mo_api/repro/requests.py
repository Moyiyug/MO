"""Atomic, durable request receipts. No model/network work occurs in these transactions."""
import time

from sqlalchemy import update
from sqlmodel import Session, select

from ..storage import db
from ..storage.repro_memory_tables import ReproCheckpointTable, ReproRequestTable, ReproRunTable
from . import persistence

DESIGN_STATES = {'awaiting_approval', 'approved', 'blocked', 'failed', 'done', 'cancelled'}


class RequestConflict(ValueError):
    pass


def receipt(source_run_id: str, request_id: str, input_hash: str | None = None) -> dict | None:
    with Session(db.get_engine()) as session:
        row = session.get(ReproRequestTable, (source_run_id, request_id))
        if row is None:
            return None
        if input_hash is not None and row.input_hash != input_hash:
            raise RequestConflict('请求标识已用于不同内容，请先核对原请求。')
        return dict(row.receipt)


def _save(session, source_id, request_id, input_hash, run, action, round_=None):
    value = dict(request_id=request_id, action=action, source_run_id=source_id, run_id=run.id, round=round_)
    session.add(ReproRequestTable(source_run_id=source_id, request_id=request_id, input_hash=input_hash, receipt=value))
    return value


def claim_round(run, request_id: str, input_hash: str, owner: str) -> tuple[dict, bool] | None:
    with Session(db.get_engine()) as session:
        # Write first: serialize competing processes before checking receipts and current state.
        session.execute(update(ReproRunTable).where(ReproRunTable.id == run.id).values(id=run.id))
        existing = session.get(ReproRequestTable, (run.id, request_id))
        if existing:
            if existing.input_hash != input_hash:
                raise RequestConflict('请求标识已用于不同内容，请先核对原请求。')
            return dict(existing.receipt), False
        row = session.get(ReproRunTable, run.id)
        checkpoint = session.get(ReproCheckpointTable, run.id)
        if row is None or row.status != run.status:
            return None
        if run.plan:
            if (checkpoint is None or checkpoint.plan_hash != run.plan['hash']
                    or checkpoint.checkpoint in persistence.RETIRED_CHECKPOINTS
                    or checkpoint.owner not in (None, run.lease_owner)):
                return None
        elif checkpoint is None:
            checkpoint = ReproCheckpointTable(run_id=run.id, snapshot=persistence.projection(run))
        row.status = 'running'
        checkpoint.owner, checkpoint.heartbeat, checkpoint.checkpoint = owner, time.time(), 'tools_started'
        checkpoint.snapshot = {**checkpoint.snapshot, 'status': 'running'}
        session.add(checkpoint)
        value = _save(session, run.id, request_id, input_hash, run, 'continue', run.rounds + 1)
        session.commit()
        return value, True


def revise_design(previous, run, request_id: str, input_hash: str, *, reuse_workspace: bool = False) -> dict | None:
    source_id = previous.snapshot['id']
    with Session(db.get_engine()) as session:
        session.execute(update(ReproRunTable).where(ReproRunTable.id == source_id).values(id=source_id))
        existing = session.get(ReproRequestTable, (source_id, request_id))
        if existing:
            if existing.input_hash != input_hash:
                raise RequestConflict('请求标识已用于不同内容，请先核对原请求。')
            return dict(existing.receipt)
        changed = session.execute(update(ReproCheckpointTable).where(
            ReproCheckpointTable.run_id == source_id,
            ReproCheckpointTable.owner.is_(None),
            ReproCheckpointTable.checkpoint.notin_(persistence.RETIRED_CHECKPOINTS),
            ReproCheckpointTable.plan_hash == previous.snapshot['plan']['hash'],
            ReproCheckpointTable.run_id.in_(select(ReproRunTable.id).where(
                ReproRunTable.status.in_(DESIGN_STATES))),
        ).values(owner=f'revision:{run.id}', heartbeat=None, checkpoint='superseded')).rowcount
        if changed != 1:
            return None
        # Parent plan, reports, status and evidence are immutable; only ownership is fenced.
        persistence._insert_attempt(session, run, reuse_workspace=reuse_workspace)
        value = _save(session, source_id, request_id, input_hash, run, 'revise_design')
        session.commit()
        return value
