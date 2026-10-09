"""A saved local validation failure must not invent an ambiguous paid send."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session

from mo_api.services.report_recovery_service import _reconcile_completed_validation
from mo_api.services.report_generation_failure import failure_for_validation
from mo_api.storage.tables import (ExecutionBoundaryTable, ReportGenerationStageTable,
    ReportTransportLedgerTable, ReportCallReservationTable)


def test_local_validation_failure_has_no_unknown_transport():
    failure=failure_for_validation(['NUMERIC_SOURCE_CONTEXT_MISSING'])
    assert failure.request_state=='not_sent'
    assert failure.code=='MODEL_OUTPUT_CONTRACT_INVALID'
    assert failure.category=='evidence'
    assert failure.logical_call_id is None


@pytest.mark.parametrize('defect',[None,'mixed_timezone','unknown','reserved','later_transport','later_stage','no_ledger','no_blocker','explicit_call'])
def test_historical_gate_reconciliation_requires_complete_durable_proof(engine,defect):
    now=datetime(2026,10,4,6)
    with Session(engine) as session:
        boundary=ExecutionBoundaryTable(interrupt_id='interrupt',task_id='t',plan_version=1,
            input_fingerprint='original-approval-fingerprint',failure_code='UNKNOWN_LEGACY',
            failure_data={'code':'UNKNOWN_LEGACY','stage_name':'report_writer','request_state':'unknown',
                'logical_call_id':'ambiguous-call' if defect=='explicit_call' else None})
        stage=ReportGenerationStageTable(id='validation',operation_key='op',task_id='t',plan_version=1,
            artifact_source_fingerprint='a',stage_name='deterministic_validation',input_fingerprint='b',
            prompt_version='deterministic-v1',logical_route='deterministic',model_profile_id='deterministic',
            status='completed',structured_output={'issues':[] if defect=='no_blocker' else [
                {'code':'NARRATIVE_CLAIM_ANCHOR_INVALID','message':'unsupported','blocking':True,
                 'field':'edited_drafts.conclusion'}]},created_at=now,updated_at=now)
        session.add(boundary);session.add(stage)
        if defect!='no_ledger':
            session.add(ReportTransportLedgerTable(ledger_id='ledger',operation_key='op',logical_call_id='call',
                transport_attempt_id='transport',request_state='unknown' if defect=='unknown' else 'response_recorded',
                created_at=now+timedelta(seconds=1 if defect=='later_transport' else -1)))
        session.add(ReportCallReservationTable(reservation_id='reservation',operation_key='op',stage_key='section',
            attempt=1,state='reserved' if defect=='reserved' else 'response_recorded',created_at=now-timedelta(seconds=1)))
        if defect=='later_stage':
            session.add(ReportGenerationStageTable(id='later',operation_key='op',task_id='t',plan_version=1,
                artifact_source_fingerprint='a',stage_name='section_write',input_fingerprint='c',
                prompt_version='v1',logical_route='report.section',model_profile_id='model',status='running',
                created_at=now+timedelta(seconds=1),updated_at=now+timedelta(seconds=1)))
        session.commit()
        if defect=='mixed_timezone':
            # Legacy SQLite rows may retain offsets while new rows are naive UTC.
            from sqlalchemy import text
            session.execute(text("UPDATE report_transport_ledger SET created_at='2026-10-04T05:59:59+00:00' WHERE ledger_id='ledger'"))
            session.commit()
        assert _reconcile_completed_validation(session,boundary) is (defect in {None,'mixed_timezone'})
        if defect in {None,'mixed_timezone'}:
            assert boundary.failure_data['reconciled_from']['code']=='UNKNOWN_LEGACY'
            assert boundary.failure_data['stage_id']=='validation'
            assert boundary.failure_data['request_state']=='not_sent'
        else:
            assert boundary.failure_code=='UNKNOWN_LEGACY'
        assert boundary.input_fingerprint=='original-approval-fingerprint'
