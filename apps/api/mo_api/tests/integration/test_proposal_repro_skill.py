"""Proposal-to-workbench integration: real source/plans, no network or model execution."""
import hashlib
import sys
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlmodel import Session


@pytest.fixture
def workbench(tmp_path, monkeypatch):
    from mo_api.repro import service

    root = tmp_path / 'workspaces'
    root.mkdir()
    monkeypatch.setattr(service, 'workspace_root', lambda: root)
    repro = service.ReproService()
    monkeypatch.setattr(service, 'get_repro_service', lambda: repro)
    monkeypatch.setattr('mo_api.services.proposal_repro.get_repro_service', lambda: repro)
    monkeypatch.setattr('mo_api.repro.probe.probe', lambda *_a, **_kw: {
        'os': {'system': 'windows' if sys.platform == 'win32' else 'linux'},
        'python': [{'path': sys.executable, 'canonical_path': sys.executable,
                    'version': '3.13.0', 'sha256': hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest()}],
    })
    source = tmp_path / 'example'
    source.mkdir()
    (source / 'README.md').write_text('Minimal example', encoding='utf-8')
    (source / 'demo.py').write_text('print(2 + 2)', encoding='utf-8')
    return repro, source


def target():
    return {'kind': 'readme_example', 'description': '核对最小示例', 'argv': ['python', 'demo.py'],
            'source_ref': 'demo.py:1', 'source_files': ['demo.py'], 'stdout_regex': '^4\\s*$'}


@pytest.mark.asyncio
async def test_prepare_is_scoped_replayable_and_never_starts(client, engine, workbench):
    from mo_api.agents.skills.catalog import build_skill_catalog
    from mo_api.agents.tools.contracts import AgentToolContext
    from mo_api.agents.tools.domain_tools import build_agent_tool_registry
    from mo_api.services.agent_research_facade import AgentDomainServiceFacade

    cid = (await client.post('/api/proposals', json={'mode': 'discussion', 'seed': '验证一个仓库'})).json()['conversation_id']
    other = (await client.post('/api/proposals', json={'mode': 'discussion', 'seed': '另一项研究'})).json()['conversation_id']
    repro, source = workbench
    with Session(engine) as session:
        registry = build_agent_tool_registry(AgentDomainServiceFacade(session=session, execution_service=None))
        skill = build_skill_catalog().get('research-discussion', '1')

        async def invoke(name, args, conversation=cid, call='prepare-once'):
            return await registry.invoke(skill_id=skill.id, skill_version='1', allowed_tools=skill.allowed_tools,
                tool_name=name, tool_version='1', context=AgentToolContext(conversation, 'turn', call), arguments=args)

        payload = {'source': str(source), 'source_kind': 'local', 'goal': '只核对最小例子', 'verification_target': target()}
        created = await invoke('repro.prepare', payload)
        assert created.ok, created
        data = created.data.root
        run_id = data['run_id']
        assert data['status'] == 'awaiting_approval'
        assert not created.evidence_ids
        assert not repro.runs[run_id].steps and repro.runs[run_id].task is None
        replay = await invoke('repro.prepare', payload)
        assert replay.ok and replay.data.root['run_id'] == run_id
        assert len(repro.list()) == 1
        # A process restart retains the binding and replay identity.
        repro.runs.clear()
        replay = await invoke('repro.prepare', payload)
        assert replay.ok and replay.data.root['run_id'] == run_id
        listed = await invoke('repro.list_runs', {})
        assert listed.ok and listed.data.root['items'][0]['run_id'] == run_id
        denied = await invoke('repro.inspect', {'run_id': run_id}, other)
        assert not denied.ok and denied.error.code == 'RUN_NOT_FOUND'
        assert (await invoke('repro.list_runs', {}, other)).data.root['items'] == []
        binding = {'run_id': run_id, 'plan_version': data['plan_version'], 'plan_hash': data['plan_hash']}
        premature = await invoke('repro.start', binding, call='start-before-approval')
        assert not premature.ok and premature.error.code == 'PLAN_NOT_APPROVED'
        stale = await invoke('repro.start', {**binding, 'plan_hash': '0' * 64}, call='stale')
        assert not stale.ok
        forged = await invoke('repro.prepare', {**payload, 'notebook_id': other}, call='forged')
        assert not forged.ok and forged.error.code == 'INVALID_TOOL_ARGUMENTS'


@pytest.mark.asyncio
@pytest.mark.parametrize('kernel_mode', ['on', 'off'])
@pytest.mark.parametrize('mode', ['discussion', 'guided'])
async def test_proposal_requests_approval_then_returns_a_workbench_link(client, monkeypatch, workbench, kernel_mode, mode):
    from mo_api.adapters.model_gateway import gateway
    from mo_api.models.model import ModelAssistantTurn, ModelToolCall

    monkeypatch.setenv('MO_AGENT_KERNEL', kernel_mode)
    repro, source = workbench
    answers = []

    async def respond(_recipe, messages, *, tools, **_kwargs):
        assert {'repro.prepare', 'repro.inspect', 'repro.start'} <= {tool.name for tool in tools}
        answers.append(messages)
        if len(answers) == 1:
            return ModelAssistantTurn(tool_calls=[ModelToolCall(id='prepare-repro', name='repro.prepare', arguments={
                'source': str(source), 'source_kind': 'local', 'goal': '只验证示例，不安装依赖', 'verification_target': target(),
            })])
        return ModelAssistantTurn(content=json.dumps({'content': '已准备复现计划，请在工作台审阅。',
            'response_kind': 'clarification', 'claims': []}, ensure_ascii=False))

    monkeypatch.setattr(gateway, 'get_model_gateway', lambda: SimpleNamespace(complete_recipe_with_tools=respond))
    cid = (await client.post('/api/proposals', json={'mode': mode, 'seed': '准备复现一个仓库'})).json()['conversation_id']
    endpoint = f'/api/conversations/{cid}'
    sent = await client.post(endpoint + '/messages', json={
        'content': f'帮我准备复现 {source}，只验证示例，不安装依赖。', 'idempotency_key': 'request-repro',
    })
    assert sent.status_code == 202, sent.text
    for _ in range(150):
        thread = (await client.get(endpoint)).json()
        if thread.get('pending_approval'):
            break
        await asyncio.sleep(.05)
    approval = thread.get('pending_approval')
    assert approval and approval['action_title'] == '准备仓库复现', thread
    assert not repro.list()  # a model tool call alone must not import/create
    approved = await client.post(endpoint + '/approvals/' + approval['id'], json={
        'decision': 'approve', 'idempotency_key': 'approve-preparation',
    })
    assert approved.status_code == 200, approved.text
    for _ in range(150):
        thread = (await client.get(endpoint)).json()
        if not thread.get('active_turn_id'):
            break
        await asyncio.sleep(.05)
    assert thread['status'] == 'idle' and not thread.get('last_turn_failure'), thread
    run, = repro.list()
    assert run['status'] == 'awaiting_approval'
    messages = (await client.get(endpoint + '/messages')).json()['items']
    card = next(m['tool_presentation'] for m in messages if m.get('tool_presentation'))
    assert card['repro_run_id'] == run['id']
    assert card['tool_name'] == 'repro.prepare'


@pytest.mark.asyncio
async def test_verified_evidence_is_rechecked_after_log_changes(client, engine, workbench, monkeypatch):
    from mo_api.adapters.model_gateway import gateway
    from mo_api.models.model import ModelAssistantTurn
    from mo_api.services.proposal_repro import ProposalReproService
    from mo_api.repro.verification import save_logs
    from mo_api.repro import persistence

    cid = (await client.post('/api/proposals', json={'mode': 'discussion', 'seed': '读取实测结果'})).json()['conversation_id']
    repro, source = workbench
    with Session(engine) as session:
        service = ProposalReproService(session)
        created = await service.invoke('repro.prepare', {'notebook_id': cid, 'source': str(source),
            'source_kind': 'local', 'goal': '核对输出', 'mode': 'reproduce', 'verification_target': target()}, mutation_id='evidence')
        assert created.ok, created
        run = repro.runs[created.data['run_id']]
        run.workspace.mkdir(parents=True, exist_ok=True)
        step_id = '123456abcdef'
        logs = save_logs(run.workspace, step_id, {'stdout': '4\n', 'stderr': ''})
        run.steps = [{'id': step_id, 'status': 'verified', 'verified': True, 'logs': logs,
                      'target_checks': {'target:stdout': True}, 'observations': []}]
        run.status = 'done'
        run.summary = '指定示例输出匹配。'
        with Session(engine) as writer:
            persistence.write(writer, run)
            writer.commit()
        # Test the historical path, as after a service restart.
        repro.runs.clear()
        view = service.inspect(cid, run.id)
        assert view['evidence_ids'] == [f'repro-run:{run.id}:{step_id}'], view
        assert view['evidence_status'] == 'verified'

        async def respond(*_args, **_kwargs):
            return ModelAssistantTurn(content=json.dumps({
                'content': '指定示例已经复现成功，输出匹配。', 'response_kind': 'research',
                'claims': [{'text': '指定示例已经复现成功，输出匹配。', 'label': 'fact',
                            'evidence_ids': view['evidence_ids'], 'claims_reproduction_success': True}],
            }, ensure_ascii=False))

        monkeypatch.setattr(gateway, 'get_model_gateway', lambda: SimpleNamespace(complete_recipe_with_tools=respond))

        async def discuss(key):
            endpoint = f'/api/conversations/{cid}'
            response = await client.post(endpoint + '/messages', json={
                'content': '核对这次复现的结果', 'idempotency_key': key,
            })
            assert response.status_code == 202, response.text
            for _ in range(150):
                thread = (await client.get(endpoint)).json()
                if not thread.get('active_turn_id'):
                    break
                await asyncio.sleep(.05)
            return thread

        thread = await discuss('verified-result')
        assert thread['status'] == 'idle', thread
        messages = (await client.get(f'/api/conversations/{cid}/messages')).json()['items']
        answer = next(m for m in messages if m['role'] == 'assistant')
        assert answer['evidence_ids'] == view['evidence_ids']
        (run.workspace / logs['stdout']['path']).write_text('tampered', encoding='utf-8')
        stale = service.inspect(cid, run.id)
        assert not stale['evidence_ids'] and stale['evidence_status'] == 'unavailable'
        assert not stale['report_md'] and stale['evidence_notice']
        thread = await discuss('changed-result')
        assert thread['status'] == 'failed', thread
        messages = (await client.get(f'/api/conversations/{cid}/messages')).json()['items']
        assert len([m for m in messages if m['role'] == 'assistant']) == 1


@pytest.mark.asyncio
async def test_start_and_recover_use_the_existing_workbench_lifecycle(client, engine, workbench, monkeypatch):
    from mo_api.services.proposal_repro import ProposalReproService

    cid = (await client.post('/api/proposals', json={'mode': 'discussion', 'seed': '开始并恢复'})).json()['conversation_id']
    repro, source = workbench
    started = []

    async def finish(run, **_kwargs):
        started.append(run.id)
        run.status = 'done'
        run._db_run()

    monkeypatch.setattr(repro, '_execute_approved', finish)
    with Session(engine) as session:
        service = ProposalReproService(session)
        prepared = await service.invoke('repro.prepare', {'notebook_id': cid, 'source': str(source),
            'source_kind': 'local', 'goal': '核对示例', 'mode': 'reproduce', 'verification_target': target()}, mutation_id='lifecycle')
        assert prepared.ok, prepared
        data = prepared.data
        binding = {key: data[key] for key in ('run_id', 'plan_version', 'plan_hash')}
        repro.approve(binding['run_id'], binding['plan_version'], binding['plan_hash'])
        assert not started
        result = await service.invoke('repro.start', {'notebook_id': cid, **binding}, mutation_id='start')
        assert result.ok, result
        await repro.runs[binding['run_id']].task
        assert started == [binding['run_id']]
        repeated = await service.invoke('repro.start', {'notebook_id': cid, **binding}, mutation_id='duplicate-start')
        assert not repeated.ok and started == [binding['run_id']]
        recovery = await service.invoke('repro.recover', {'notebook_id': cid, **binding}, mutation_id='recovery')
        assert recovery.ok, recovery
        assert recovery.data['run_id'] != binding['run_id']
        assert recovery.data['status'] == 'awaiting_approval'
        assert recovery.data['previous_run_id'] == binding['run_id']
        assert service.inspect(cid, recovery.data['run_id'])['status'] == 'awaiting_approval'
        assert started == [binding['run_id']]


def test_skill_tools_are_shared_and_mutations_require_approval():
    from mo_api.agents.skills.catalog import build_skill_catalog
    from mo_api.agents.tools.domain_tools import build_agent_tool_registry
    from mo_api.agents.policy import AgentPolicyGuard, PolicyContext

    catalog = build_skill_catalog()
    capability = catalog.get('reproduction-workbench', '1')
    tools = build_agent_tool_registry(None)
    for name in ('research-discussion', 'proposal-mentor'):
        skill = catalog.get(name, '1')
        assert capability.allowed_tools <= skill.allowed_tools
    for name in ('prepare', 'start', 'recover'):
        definition = tools.get('repro.' + name, '1')
        assert definition.risk == 'high' and definition.mutating
        decision = AgentPolicyGuard().evaluate(capability, definition, None, PolicyContext(proposed_call_count=0))
        assert not decision.execute and decision.requires_approval
    for name in ('inspect', 'list_runs'):
        definition = tools.get('repro.' + name, '1')
        assert definition.risk == 'low' and not definition.mutating
