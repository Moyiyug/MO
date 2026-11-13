"""Offline durable request, revision and full-history contracts."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlmodel import Session

from mo_api.models.experiment_design import ExperimentDesign
from mo_api.repro import persistence, routes, service
from mo_api.storage.repro_memory_tables import ReproCheckpointTable


@pytest.fixture
def setup(tmp_path, engine, monkeypatch):
    root = tmp_path / 'root'
    root.mkdir()
    original = tmp_path / 'source'
    original.mkdir()
    (original / 'README.md').write_text('# Fixture\n', encoding='utf-8')
    monkeypatch.setattr(service, 'workspace_root', lambda: root)
    monkeypatch.setattr('mo_api.storage.db.get_engine', lambda: engine)
    monkeypatch.setattr('mo_api.repro.probe.probe', lambda *_: {'os': {'system': 'windows'}, 'python': []})
    svc = service.ReproService()
    preview = svc.sources().preview(original)
    source = svc.sources().import_source(preview['preview_id'], preview['manifest_hash'])
    monkeypatch.setattr(routes, 'get_repro_service', lambda: svc)
    app = FastAPI()
    app.include_router(routes.router)
    return svc, source, app


@pytest.mark.asyncio
async def test_revision_is_linked_immutable_and_replayed_after_restart(setup, monkeypatch):
    svc, source, app = setup
    design = ExperimentDesign(objective='测试', total_samples=10, held_out_samples=20, disjoint_query_base=True)
    old = await svc.create_planned(source['source_id'], experiment_design=design)
    stale_service = service.ReproService()
    stale_service.runs[old.id] = old
    old.session = SimpleNamespace(id='stale-process-session')
    before = deepcopy(persistence.get(old.id).snapshot)
    from mo_api.storage.db import get_engine
    with Session(get_engine()) as session:
        stored_before = deepcopy(session.get(ReproCheckpointTable, old.id).snapshot)
    body = dict(plan_version=old.plan['version'], plan_hash=old.plan['hash'], request_id='revision-1',
                experiment_design=design.model_copy(update={'held_out_samples': 2}).model_dump())
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        url = f'/repro/runs/{old.id}'
        detail = (await client.get(url)).json()
        assert 'revise_design' in detail['allowed_actions']
        assert 'approve_plan' not in detail['allowed_actions']
        response = await client.post(url + '/plan/revise-design', json=body)
        assert response.status_code == 200, response.text
        new = response.json()
        assert new['id'] != old.id and new['attempt'] == 2
        assert new['status'] == 'awaiting_approval'
        assert new['plan']['previous_run_id'] == old.id
        assert new['plan']['previous_plan_hash'] == old.plan['hash']
        assert new['plan']['version'] == 2
        assert new['plan']['experiment_review']['status'] != 'blocked'
        stale_parent = next(item for item in stale_service.list() if item['id'] == old.id)
        assert stale_parent.get('revision_candidate_id') == new['id'] and stale_parent['readonly']
        assert persistence.get(old.id).snapshot['plan'] == before['plan']
        assert persistence.get(old.id).snapshot['status'] == before['status']
        with Session(get_engine()) as session:
            assert session.get(ReproCheckpointTable, old.id).snapshot == stored_before
        assert old.task is None
        monkeypatch.setattr(routes, 'get_repro_service', service.ReproService)
        replay = await client.post(url + '/plan/revise-design', json=body)
        assert replay.status_code == 200 and replay.json()['id'] == new['id']
        conflict = await client.post(url + '/plan/revise-design', json={**body, 'experiment_design': design.model_dump()})
        assert conflict.status_code == 409
        stale = await client.post(f"/repro/runs/{new['id']}/plan/approve", json={k: body[k] for k in ('plan_version', 'plan_hash')})
        assert stale.status_code == 409
        assert len(service.ReproService().list()) == 2


@pytest.mark.asyncio
async def test_continue_receipt_claims_once_and_survives_process_loss(setup, monkeypatch):
    svc, source, app = setup
    run = await svc.create_planned(source['source_id'])
    run.status = 'blocked'
    run.session = SimpleNamespace(id='fixture-session')
    run._db_run()
    calls = []
    monkeypatch.setattr(svc, '_start_round', lambda *args, **kwargs: calls.append(args))
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        url = f'/repro/runs/{run.id}'
        body = {'text': '继续原目标', 'client_request_id': 'continue-1'}
        first = await client.post(url + '/continue', json=body)
        assert first.status_code == 200, first.text
        receipt = first.json()['request_receipt']
        assert receipt['round'] == run.rounds + 1
        monkeypatch.setattr(routes, 'get_repro_service', service.ReproService)
        replay = await client.post(url + '/continue', json=body)
        assert replay.status_code == 200 and replay.json()['request_receipt'] == receipt
        assert len(calls) == 1
        assert (await client.get(url + '/requests/continue-1')).json()['receipt'] == receipt
        assert (await client.get(url + '/requests/not-received')).json() == {'receipt': None}
        conflict = await client.post(url + '/continue', json={**body, 'text': '不同目标'})
        assert conflict.status_code == 409


@pytest.mark.asyncio
async def test_history_paginates_all_persisted_records_with_ties_and_filters(setup, monkeypatch):
    from mo_api.storage.repro_memory_tables import ReproProjectTable, ReproRunTable
    from mo_api.storage.db import get_engine
    svc, source, app = setup
    with Session(get_engine()) as session:
        session.add(ReproProjectTable(id='history', title='共同仓库', repo_url='fixture'))
        session.flush()
        for index in range(65):
            rid = f'history{index:03}'
            session.add(ReproRunTable(id=rid, project_id='history', attempt=index + 1, status='done'))
            session.add(ReproCheckpointTable(run_id=rid, snapshot={'id': rid, 'project_id': 'history',
                'title': '共同仓库', 'status': 'done', 'started': float(index // 3),
                'plan': {'notes': '最早目标' if index == 0 else '其他目标'}, 'attempt': index + 1}))
        session.commit()
    monkeypatch.setattr(routes, 'get_repro_service', service.ReproService)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        seen, cursor = [], None
        while True:
            response = await client.get('/repro/runs', params={'limit': 7, **({'cursor': cursor} if cursor else {})})
            assert response.status_code == 200
            page = response.json()
            assert 'workspace_root_configured' in page
            seen.extend(item['id'] for item in page['items'])
            cursor = page['next_cursor']
            if not cursor:
                break
        assert seen == [f'history{i:03}' for i in reversed(range(65))]
        assert (await client.get('/repro/runs', params={'q': '最早目标', 'status': 'done'})).json()['items'][0]['id'] == 'history000'
        assert (await client.get('/repro/runs', params={'cursor': 'invalid'})).status_code == 400
        assert (await client.get('/repro/runs', params={'status': 'invented'})).status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize('owner', ['live-owner', 'expired-but-uncertain'])
async def test_revision_rejects_execution_ownership(setup, engine, owner):
    svc, source, app = setup
    run = await svc.create_planned(source['source_id'])
    with Session(engine) as session:
        checkpoint = session.get(ReproCheckpointTable, run.id)
        checkpoint.owner, checkpoint.heartbeat = owner, 1
        session.add(checkpoint)
        session.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        response = await client.post(f'/repro/runs/{run.id}/plan/revise-design', json={
            'plan_version': 1, 'plan_hash': run.plan['hash'], 'request_id': 'revision-unsafe',
            'experiment_design': {'objective': '测试'}})
        assert response.status_code == 409


@pytest.mark.asyncio
async def test_concurrent_revision_replays_one_attempt_and_invalid_design_stays_blocked(setup):
    svc, source, _ = setup
    old = await svc.create_planned(source['source_id'])
    design = ExperimentDesign(objective='冲突', claimed_single_factor=True, varied_factors=['规模', '算法'])
    calls = [service.ReproService().revise_design(old.id, 1, old.plan['hash'], design, 'same-request') for _ in range(2)]
    first, second = await asyncio.gather(*calls)
    assert first.to_dict()['id'] == second.to_dict()['id']
    new = first.to_dict()
    assert len(svc.list()) == 2
    assert new['plan']['experiment_review']['status'] == 'blocked'
    with pytest.raises(service.ReproError) as rejected:
        service.ReproService().approve(new['id'], 2, new['plan']['hash'])
    assert rejected.value.code == 'EXPERIMENT_DESIGN_BLOCKED'


@pytest.mark.asyncio
async def test_concurrent_round_claims_share_receipt_but_only_one_owner(setup):
    from concurrent.futures import ThreadPoolExecutor
    from copy import copy
    from mo_api.repro import requests
    svc, source, _ = setup
    run = await svc.create_planned(source['source_id'])
    run.status = 'blocked'
    run._db_run()
    fingerprint = persistence.canonical_hash({'action': 'continue', 'text': 'same'})
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(requests.claim_round, copy(run), 'parallel', fingerprint, owner) for owner in ('a', 'b')]
        results = [future.result() for future in futures]
    assert sorted(result[1] for result in results) == [False, True]
    assert results[0][0] == results[1][0]
    assert persistence.get(run.id).snapshot['status'] == 'running'


@pytest.mark.asyncio
async def test_active_persisted_history_overlap_deduplicates_before_paging(setup):
    svc, source, _ = setup
    run = await svc.create_planned(source['source_id'])
    run.session = SimpleNamespace(id='active')
    from mo_api.repro.history import page
    items = svc.list()
    assert len(items) == 1 and items[0]['id'] == run.id
    assert page(items, limit=1)['next_cursor'] is None
    assert service.ReproService().list()[0]['id'] == run.id


@pytest.mark.asyncio
async def test_unknown_receipt_read_does_not_write_and_bad_design_does_not_create_attempt(setup, engine):
    from sqlmodel import select
    from mo_api.storage.repro_memory_tables import ReproRequestTable
    svc, source, app = setup
    run = await svc.create_planned(source['source_id'])
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        assert (await client.get(f'/repro/runs/{run.id}/requests/missing')).json() == {'receipt': None}
        invalid = await client.post(f'/repro/runs/{run.id}/plan/revise-design', json={
            'plan_version': 1, 'plan_hash': run.plan['hash'], 'request_id': 'invalid',
            'experiment_design': {'objective': '测试', 'total_samples': -1}})
        assert invalid.status_code == 422
    with Session(engine) as session:
        assert not session.exec(select(ReproRequestTable)).all()
    assert len(svc.list()) == 1


@pytest.mark.asyncio
async def test_revision_keeps_verified_workspace_environment_association(setup, monkeypatch):
    svc, source, _ = setup
    run = await svc.create_planned(source['source_id'])
    svc.sources().copy_to(source['source_id'], run.workspace)
    run.plan['environment']['workspace_venv'] = {'manifest_hash': 'fixture'}
    run.plan['hash'] = persistence.canonical_hash({k: v for k, v in run.plan.items() if k != 'hash'})
    run._db_run()
    checks = []
    monkeypatch.setattr(svc, '_approved_environment_intact', lambda draft: checks.append(draft.workspace) or True)
    revised = await svc.revise_design(run.id, 1, run.plan['hash'], ExperimentDesign(objective='核对'), 'keep-env')
    assert checks == [run.workspace]
    assert revised.workspace == run.workspace and revised.workspace_attempt == run.workspace_attempt
    assert revised.status == 'awaiting_approval'


def test_request_migration_preserves_previous_head_checkpoint(tmp_path):
    from alembic import command
    from sqlalchemy import create_engine, text
    from mo_api.storage.migrations import alembic_config
    engine = create_engine(f'sqlite:///{(tmp_path / "previous.db").as_posix()}')
    config = alembic_config(engine)
    command.upgrade(config, '0020_repro_checkpoints')
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO repro_projects (id,title,repo_url,status,created_at,updated_at) VALUES ('p','keep','fixture','done',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"))
        conn.execute(text("INSERT INTO repro_runs (id,project_id,attempt,status,stage,started_at) VALUES ('r','p',1,'done','report',CURRENT_TIMESTAMP)"))
        conn.execute(text("INSERT INTO repro_checkpoints (run_id,snapshot,reports,checkpoint) VALUES ('r',:snapshot,'[]','done')"),
                     {'snapshot': '{"keep":true}'})
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert conn.execute(text('SELECT snapshot FROM repro_checkpoints')).scalar() == '{"keep":true}'
        assert conn.execute(text('SELECT count(*) FROM repro_requests')).scalar() == 0
    engine.dispose()


@pytest.mark.asyncio
async def test_missing_design_conditions_are_correctable_but_environment_blockers_still_gate_approval(setup):
    svc, source, app = setup
    old = await svc.create_planned(source['source_id'], experiment_design=ExperimentDesign(objective='核对'))
    assert old.plan['experiment_review']['status'] == 'needs_information'
    revised = await svc.revise_design(old.id, 1, old.plan['hash'],
                                     ExperimentDesign(objective='核对', varied_factors=['规模']), 'fill-condition')
    assert revised.plan['experiment_review']['status'] == 'conditionally_consistent'
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        detail = (await client.get(f'/repro/runs/{revised.id}')).json()
        assert 'approve_plan' not in detail['allowed_actions']  # Stubbed host has no compatible interpreter.
        response = await client.post(f'/repro/runs/{revised.id}/plan/approve', json={
            'plan_version': 2, 'plan_hash': revised.plan['hash']})
        assert response.status_code == 409


@pytest.mark.asyncio
async def test_environment_integrity_rejection_does_not_accept_revision(setup, monkeypatch):
    svc, source, _ = setup
    old = await svc.create_planned(source['source_id'])
    old.plan['environment']['workspace_venv'] = {'manifest_hash': 'old'}
    old.plan['hash'] = persistence.canonical_hash({k: v for k, v in old.plan.items() if k != 'hash'})
    old._db_run()
    monkeypatch.setattr(svc, '_approved_source_intact', lambda _: True)
    monkeypatch.setattr(svc, '_approved_environment_intact', lambda _: False)
    with pytest.raises(service.ReproError) as error:
        await svc.revise_design(old.id, 1, old.plan['hash'], ExperimentDesign(objective='核对'), 'changed-env')
    assert error.value.code == 'WORKSPACE_ENV_UNAVAILABLE'
    assert svc.request_receipt(old.id, 'changed-env') is None
    assert len(svc.list()) == 1
