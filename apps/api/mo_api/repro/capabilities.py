"""Typed actions derived from durable ownership and live session availability."""
from typing import Literal

from pydantic import BaseModel
from sqlmodel import Session

from ..models.experiment_design import ExperimentDesign, ExperimentReview
from ..services.experiment_design import design_needs_confirmation
from ..storage import db
from ..storage.repro_memory_tables import ReproCheckpointTable, ReproRunTable
from . import persistence
from .requests import DESIGN_STATES

Action = Literal['approve_plan', 'execute', 'revise_design', 'revise_environment', 'recover', 'answer', 'continue', 'cancel']


class RequiredInput(BaseModel):
    action: Action
    field: str
    reason: str


def capabilities(run, data: dict) -> dict:
    actions: list[Action] = []
    required: list[dict] = []
    plan, status = data.get('plan'), data['status']
    live = not isinstance(run, persistence.HistoricalRun)
    busy = live and run.task is not None and not run.task.done()
    if data.get('error_code') == persistence.EXECUTION_POLICY_UNSUPPORTED:
        return dict(allowed_actions=actions, required_inputs=required)
    if plan and plan.get('research_study'):
        return dict(allowed_actions=actions, required_inputs=required)
    owned, retired, compatible, owns_session = False, False, True, True
    if plan:
        with Session(db.get_engine()) as session:
            checkpoint = session.get(ReproCheckpointTable, data['id'])
            row = session.get(ReproRunTable, data['id'])
            if checkpoint is None or row is None or checkpoint.plan_hash != plan.get('hash'):
                return dict(allowed_actions=actions, required_inputs=required)
            owned = checkpoint.owner is not None
            owns_session = live and checkpoint.owner in (None, run.lease_owner)
            retired = checkpoint.checkpoint in persistence.RETIRED_CHECKPOINTS
            compatible = persistence._supports_execution_policy(checkpoint.snapshot.get('_execution_policy', {}))
            # Stale registry state cannot advertise a write on another process's claim.
            if row.status != status and status != 'interrupted':
                return dict(allowed_actions=actions, required_inputs=required)
        if retired or not compatible:
            return dict(allowed_actions=actions, required_inputs=required)
        design_blocked = False
        if plan.get('experiment_design') is not None:
            try:
                design = ExperimentDesign.model_validate(plan['experiment_design'])
                review = ExperimentReview.model_validate(plan.get('experiment_review'))
                design_blocked = (review.status == 'blocked' or design_needs_confirmation(design, review)) and (
                    data.get('mode') != 'diagnose' or bool(plan.get('target')))
                for issue in review.issues:
                    if issue.severity in {'block', 'question'}:
                        required.append(dict(action='revise_design', field=issue.field, reason=issue.message))
            except ValueError:
                design_blocked = True
                required.append(dict(action='revise_design', field='experiment_design', reason='请重新核对实验条件。'))
        if not owned and not busy:
            if status in DESIGN_STATES:
                actions.append('revise_design')
            if not design_blocked and not plan.get('blockers'):
                if status == 'awaiting_approval' and not data.get('readonly'):
                    actions.append('approve_plan')
                if status == 'approved' and not data.get('readonly'):
                    actions.append('execute')
        if data.get('can_recover') and not busy:
            actions.append('recover')
        if data.get('can_revise_environment') and owns_session and not busy:
            actions.append('revise_environment')
    if live and owns_session and run.session is not None and not busy:
        from .execution_policy import is_blocking_scale
        from .recovery import is_install_recovery_card
        pending = run.pending_questions()
        if status == 'needs_user' and pending:
            actions.append('answer')
        if (status in {'blocked', 'needs_user', 'done', 'failed', 'cancelled'}
                and not any(is_blocking_scale(q) or is_install_recovery_card(q) for q in pending)
                and not (run.recovery_state or {}).get('decision') == 'stop'):
            actions.append('continue')
    if live and owns_session and status in {'running', 'preparing'}:
        actions.append('cancel')
    return dict(allowed_actions=actions, required_inputs=required)
