"""The research discussion keeps approval, execution and revisions distinct."""

import asyncio
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.mark.asyncio
async def test_discussion_opens_with_editable_summary_and_prepared_examples(client):
    created = await client.post('/api/proposals', json={
        'seed': '窗口能否帮助策略适应突变？', 'mode': 'discussion',
    })
    assert created.status_code == 201, created.text
    proposal = created.json()
    assert proposal['mode'] == 'discussion'
    assert proposal['research']['fields']['question']['value'] == '窗口能否帮助策略适应突变？'

    path = f"/api/proposals/{proposal['conversation_id']}/experiments"
    initial = await client.get(path)
    assert initial.status_code == 200, initial.text
    assert initial.json()['experiments'] == []
    assert {item['id'] for item in initial.json()['examples']} == {'bandit', 'coverage'}

    suggested = await client.post(path, json={'example': 'bandit', 'request_id': 'round-one'})
    assert suggested.status_code == 200, suggested.text
    trial = suggested.json()
    assert trial['status'] == 'draft'
    assert trial['versions'][0]['runs'] == []
    again = await client.post(path, json={'example': 'bandit', 'request_id': 'round-one'})
    assert again.json()['id'] == trial['id']
    refused = await client.post(f"{path}/{trial['id']}/start", json={
        'revision': 1, 'run_id': 'missing', 'plan_version': 1, 'plan_hash': '0' * 64,
    })
    assert refused.status_code in (404, 409)

    revised = await client.patch(f"{path}/{trial['id']}", json={
        'base_revision': 1, 'spec': {**trial['versions'][0]['spec'], 'title': '先看突变环境'},
    })
    assert revised.status_code == 200, revised.text
    assert [version['revision'] for version in revised.json()['versions']] == [1, 2]


@pytest.mark.asyncio
async def test_discussion_agent_saves_decisions_and_an_unapproved_proposal(client, monkeypatch):
    from mo_api.adapters.model_gateway import gateway
    from mo_api.models.model import ModelAssistantTurn, ModelToolCall

    # Guide validation should use this turn's research context, even if the process-wide
    # memory service belongs to a different database in the test worker.
    monkeypatch.setattr('mo_api.memory.research.is_research_discussion', lambda *_args, **_kwargs: False)
    observed = []

    async def respond(recipe_id, messages, *, tools, **kwargs):
        del recipe_id, kwargs
        observed.append(messages)
        assert any(tool.name == 'proposal.sync_research' for tool in tools)
        assert not any(tool.name == 'proposal.advance' for tool in tools)
        experiment_tool = next(tool for tool in tools if tool.name == 'proposal.suggest_experiment')
        baseline_options = experiment_tool.parameters['properties']['baseline']['anyOf'][0]['enum']
        assert 'cumulative_epsilon' in baseline_options and '全历史 ε-greedy' not in baseline_options
        assert '所有臂共享最近 window 轮' in repr(messages)
        assert 'research-guide:bandit-window' in repr(messages)
        assert 'research-guide:coverage-resampling' not in repr(messages)
        assert '用户委托时可以补齐' in repr(messages)
        assert '建议值不是用户已确认事实' in repr(messages)
        assert '先说清要比较什么、为什么用这个指标' in repr(messages)
        if len(observed) == 1:
            return ModelAssistantTurn(tool_calls=[
                ModelToolCall(id='research-summary', name='proposal.sync_research', arguments={
                    'values': {'context': '先研究突变环境', 'constraints': '只用 CPU'},
                    'suggested': {'metric': '考虑累计动态伪遗憾'},
                }),
                ModelToolCall(id='research-proposal', name='proposal.suggest_experiment', arguments={
                    'domain': 'bandit', 'title': '查看有限历史的影响', 'question': '固定窗口能改善适应速度吗？',
                    'baseline': 'cumulative_epsilon', 'method': 'fixed_window', 'settings': {},
                }),
            ])
        if len(observed) == 2:
            return ModelAssistantTurn(content=(
                '固定窗口只用最近若干轮的反馈。所有备选动作共享同一段最近历史，估算一个动作时只取自己收到的反馈。'
                '\n\n例如最近五轮中选择了 A、B、A、C、A，估算 A 时只使用三条 A 记录。'
            ))
        assert 'Reply again with exactly one raw JSON object' in repr(messages)
        definition = '所有臂共享最近 window 轮，每轮只保留实际观察到的奖励。'
        return ModelAssistantTurn(content=json.dumps({
            'content': definition + ' 已经记录你的场景和算力约束。要继续验证，可以先确定突变轮次。',
            'response_kind': 'research',
            'claims': [{'text': definition, 'label': 'fact', 'evidence_ids': ['research-guide:bandit-window']}],
        }, ensure_ascii=False))

    monkeypatch.setattr(gateway, 'get_model_gateway', lambda: SimpleNamespace(complete_recipe_with_tools=respond))
    created = await client.post('/api/proposals', json={'mode': 'discussion', 'seed': '有限历史是否有用？'})
    cid = created.json()['conversation_id']
    path = f'/api/proposals/{cid}'
    response = await client.post(f'/api/conversations/{cid}/messages', json={
        'content': '先研究突变环境，只用 CPU。请帮我准备一份固定窗口实验提案。', 'idempotency_key': 'research-agent',
    })
    assert response.status_code == 202, response.text
    for _ in range(100):
        conversation = (await client.get(f'/api/conversations/{cid}')).json()
        if not conversation.get('active_turn_id'):
            break
        await asyncio.sleep(0.05)
    assert conversation['status'] == 'idle', conversation.get('last_turn_failure')
    draft = (await client.get(path)).json()['research']
    assert draft['fields']['constraints']['value'] == '只用 CPU'
    assert draft['fields']['metric']['value'] == '' and draft['suggestions'][0]['field'] == 'metric'
    studies = (await client.get(path + '/experiments')).json()['experiments']
    assert len(studies) == 1 and studies[0]['status'] == 'needs_input'
    assert studies[0]['versions'][0]['runs'] == []
    assert studies[0]['versions'][0]['research_version'] == draft['version']
    assert studies[0]['versions'][0]['differences'] == {}
    assert len(observed) == 3
    messages = (await client.get(f'/api/conversations/{cid}/messages')).json()['items']
    reply = next(message for message in messages if message['role'] == 'assistant')
    assert reply['evidence_ids'] == ['research-guide:bandit-window']
    guide = await client.get(path + '/research/guide/bandit-window')
    assert guide.status_code == 200 and '60' in guide.json()['example']
    assert (await client.get(path + '/research/guide/invented')).status_code == 404

    async def answer_without_guides(*_args, **_kwargs):
        return ModelAssistantTurn(content=json.dumps({
            'content': '先用一个小例子理解。', 'response_kind': 'clarification', 'claims': [],
        }, ensure_ascii=False))

    monkeypatch.setattr(gateway, 'get_model_gateway', lambda: SimpleNamespace(complete_recipe_with_tools=answer_without_guides))
    response = await client.post(f'/api/conversations/{cid}/messages', json={
        'content': '刚入门，什么是固定窗口？', 'idempotency_key': 'research-guide-suggestion',
    })
    assert response.status_code == 202, response.text
    for _ in range(100):
        conversation = (await client.get(f'/api/conversations/{cid}')).json()
        if not conversation.get('active_turn_id'):
            break
        await asyncio.sleep(0.05)
    messages = (await client.get(f'/api/conversations/{cid}/messages')).json()['items']
    followup = next(item for item in messages if item['role'] == 'assistant' and item['id'] != reply['id'])
    assert followup['meta']['research_guides'] == ['bandit-window']
    assert followup['evidence_ids'] == []


@pytest.mark.asyncio
async def test_agent_corrects_out_of_range_simulation_before_saving(client, monkeypatch):
    from mo_api.adapters.model_gateway import gateway
    from mo_api.models.model import ModelAssistantTurn, ModelToolCall

    created = await client.post('/api/proposals', json={'mode': 'discussion', 'seed': '夜班的工单平均处理时长'})
    cid = created.json()['conversation_id']
    received = []

    async def respond(_recipe, messages, **_kwargs):
        received.append(messages)
        if len(received) <= 2:
            if len(received) == 2:
                assert 'EXPERIMENT_PARAMETERS_INVALID' in repr(messages)
                assert '40 至 800' in repr(messages)
            return ModelAssistantTurn(tool_calls=[ModelToolCall(
                id=f'coverage-{len(received)}', name='proposal.suggest_experiment', arguments={
                    'domain': 'coverage', 'title': '夜班处理时长', 'question': '覆盖率是否接近九成？',
                    'baseline': 'normal_interval', 'method': 'percentile_bootstrap',
                    'settings': {'sample_size': 9, 'confidence': 0.9, 'distribution': 'exponential',
                                 'draws': 1000 if len(received) == 1 else 400, 'bootstrap_resamples': 199, 'seed': 17},
                },
            )])
        return ModelAssistantTurn(content=json.dumps({'content': '请审阅提案。', 'response_kind': 'clarification', 'claims': []}))

    monkeypatch.setattr(gateway, 'get_model_gateway', lambda: SimpleNamespace(complete_recipe_with_tools=respond))
    thread = f'/api/conversations/{cid}'
    accepted = await client.post(thread + '/messages', json={
        'content': '每次 9 个，标称 90%，请帮我选择模拟次数并保存实验提案。', 'idempotency_key': 'off-range-draws',
    })
    assert accepted.status_code == 202
    for _ in range(100):
        conversation = (await client.get(thread)).json()
        if not conversation.get('active_turn_id'):
            break
        await asyncio.sleep(.05)
    assert conversation['status'] == 'idle'
    view = (await client.get(f'/api/proposals/{cid}/experiments')).json()
    item, = view['experiments']
    version, = item['versions']
    assert version['spec']['settings']['draws'] == 400
    assert not version['review']['blockers'] and not version['runs'] and view['budget']['attempts'] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize('kernel_mode', ['on', 'off'])
@pytest.mark.parametrize('plan_only', [False, True], ids=['result', 'plan'])
async def test_guided_discussion_ignores_model_tool_calls(client, monkeypatch, kernel_mode, plan_only):
    from mo_api.adapters.model_gateway import gateway
    from mo_api.memory import research as research_memory
    from mo_api.models.model import ModelAssistantTurn, ModelToolCall
    from mo_api.services.research_experiments import ResearchExperiments

    monkeypatch.setenv('MO_AGENT_KERNEL', kernel_mode)
    created = await client.post('/api/proposals', json={'mode': 'discussion', 'seed': '有限历史是否有用？'})
    cid = created.json()['conversation_id']
    selected_run = 'abcdef012345'
    unrelated_run = 'ffffffffff01'
    requested_runs = []
    memory_writes = []

    def result_context(_self, conversation_id, preferred_runs):
        assert conversation_id == cid
        requested_runs.append(preferred_runs)
        return [{'run_id': unrelated_run, 'result': {'unrelated_measurement': 123}}]

    async def respond(_recipe, messages, *, tools, tool_choice, **_kwargs):
        assert tool_choice == 'none'
        assert any(tool.name == 'proposal.suggest_experiment' for tool in tools)  # stable wire schemas
        if plan_only:
            assert '本轮只讨论设计和参数' in repr(messages)
        else:
            assert '先回应用户的观察' in repr(messages)
        assert 'unrelated_measurement' not in repr(messages)
        return ModelAssistantTurn(
            content=json.dumps({'content': '先看坐标轴，再判断曲线。', 'response_kind': 'clarification', 'claims': []},
                               ensure_ascii=False),
            tool_calls=[ModelToolCall(id='unrequested-proposal', name='proposal.suggest_experiment', arguments={
                'domain': 'bandit', 'title': '不应生成', 'question': '固定窗口如何？',
                'baseline': 'cumulative_epsilon', 'method': 'fixed_window', 'settings': {},
            })],
        )

    monkeypatch.setattr(ResearchExperiments, 'result_context', result_context)
    monkeypatch.setattr(gateway, 'get_model_gateway', lambda: SimpleNamespace(complete_recipe_with_tools=respond))
    monkeypatch.setattr(research_memory, 'record_research_preference', lambda *args: memory_writes.append(args))
    monkeypatch.setattr(research_memory, 'record_teaching_reply', lambda *args: memory_writes.append(args))
    content = ('本轮先讨论方案，不修改提案。\n请解释重复的用途。' if plan_only else
               f'本轮只讨论已有结果。\n运行 ID：{selected_run}\n我注意到 {unrelated_run} 这条线斜率较小。')
    response = await client.post(f'/api/conversations/{cid}/messages', json={
        'content': content,
        'idempotency_key': 'research-guided-observation', 'preferred_skill_id': 'research-discussion',
    })
    assert response.status_code == 202, response.text
    for _ in range(100):
        conversation = (await client.get(f'/api/conversations/{cid}')).json()
        if not conversation.get('active_turn_id'):
            break
        await asyncio.sleep(0.05)
    assert conversation['status'] == 'idle', conversation.get('last_turn_failure')
    assert requested_runs == ([] if plan_only else [{selected_run}])
    assert not memory_writes
    assert (await client.get(f'/api/proposals/{cid}/experiments')).json()['experiments'] == []
    messages = (await client.get(f'/api/conversations/{cid}/messages')).json()['items']
    assert next(message for message in messages if message['role'] == 'assistant')['content'] == '先看坐标轴，再判断曲线。'


@pytest.fixture
def reviewed_python_transport(monkeypatch):
    """Keep the real subprocess/rules and restrict the test transport to the fixed example and preflight."""
    from mo_api.kernel.permissions import setup
    from mo_api.kernel.sandbox.seam import ConfinedArgv, SandboxProvider
    from mo_api.repro.research_examples import EXAMPLES, StudySpec, prepare

    specs = [*EXAMPLES.values(), {**EXAMPLES['bandit'], 'purpose': 'evaluation'}]
    approved_args = {tuple(prepare(StudySpec.model_validate(spec))['target']['argv'][1:]) for spec in specs}

    class ReviewedPythonBackend:
        name = 'test-reviewed-python-transport'

        @staticmethod
        def available():
            return True

        @staticmethod
        def confine(argv, policy):
            assert Path(argv[0]).resolve() == Path(sys.executable).resolve()
            args = tuple(argv[1:])
            assert args in approved_args or args == ('-I', '-S', '--version')
            return ConfinedArgv(list(argv), 'partial', ())

    monkeypatch.setattr(setup, 'default_provider', lambda: SandboxProvider([ReviewedPythonBackend()]))


@pytest.mark.asyncio
@pytest.mark.parametrize(('case', 'metric'), [('bandit', 'dynamic_pseudo_regret'), ('coverage', 'coverage')])
async def test_reviewed_study_has_verified_subprocess_evidence(client, tmp_path, monkeypatch, reviewed_python_transport, case, metric):
    from mo_api.adapters.model_gateway import gateway
    from mo_api.models.model import ModelAssistantTurn
    from mo_api.repro import routes, service
    from mo_api.repro.research_examples import EXAMPLES
    from mo_api.services import research_experiments

    root = tmp_path / 'workspace'
    root.mkdir()
    monkeypatch.setenv('MO_KERNEL_SESSION_DIR', str(tmp_path / 'sessions'))
    monkeypatch.setenv('MO_KERNEL_WORKSPACE_ROOT', str(root))
    monkeypatch.setattr(service, 'workspace_root', lambda: root)
    repro = service.ReproService()
    monkeypatch.setattr(research_experiments, 'get_repro_service', lambda: repro)
    monkeypatch.setattr(routes, 'get_repro_service', lambda: repro)

    created = await client.post('/api/proposals', json={'seed': '先看一个合成实验', 'mode': 'discussion'})
    assert created.status_code == 201, created.text
    cid = created.json()['conversation_id']
    experiments = f'/api/proposals/{cid}/experiments'
    request = {'example': case} if case == 'coverage' else {'spec': {**EXAMPLES[case], 'purpose': 'evaluation'}}
    draft = await client.post(experiments, json={**request, 'request_id': 'example-1'})
    assert draft.status_code == 200, draft.text
    endpoint = f"{experiments}/{draft.json()['id']}"

    prepared = await client.post(endpoint + '/prepare', json={'revision': 1})
    assert prepared.status_code == 200, prepared.text
    version = prepared.json()['versions'][0]
    run, = version['runs']
    assert run['status'] == 'awaiting_approval' and not run['blockers'], run
    binding = {'revision': 1, 'run_id': run['id'], 'plan_version': run['plan_version'], 'plan_hash': run['plan_hash']}
    premature = await client.post(endpoint + '/start', json=binding)
    assert premature.status_code == 409, premature.text

    approved = await client.post(endpoint + '/approve', json=binding)
    assert approved.status_code == 200, approved.text
    assert approved.json()['versions'][0]['runs'][0]['status'] == 'approved'
    assert repro.runs[run['id']].task is None
    started = await client.post(endpoint + '/start', json=binding)
    assert started.status_code == 200, started.text
    await asyncio.wait_for(asyncio.shield(repro.runs[run['id']].task), 60)
    live = repro.runs[run['id']]
    repro.runs.clear()

    duplicate = await client.post(endpoint + '/start', json=binding)
    assert duplicate.status_code == 200, duplicate.text
    updated = await client.get(experiments)
    assert updated.status_code == 200, updated.text
    payload = updated.json()
    assert payload['budget']['attempts'] == 1
    saved_version, = payload['experiments'][0]['versions']
    terminal, = saved_version['runs']
    assert terminal['status'] == 'done' and terminal['result'], (terminal['error'], live.steps)
    result = terminal['result']
    assert result['metric'] == metric == saved_version['review']['metric']
    assert result['protocol_hash'] == saved_version['review']['protocol_hash']
    assert result['methods'][0]['id'] == saved_version['spec']['baseline']
    assert result['comparison']['delta'] != 0

    evidence = result['evidence']
    raw_log = await client.get(f"/repro/runs/{run['id']}/steps/{evidence['step_id']}/logs/stdout")
    assert raw_log.status_code == 200, raw_log.text
    assert raw_log.headers['X-Repro-Evidence-SHA256'] == evidence['sha256']
    assert raw_log.headers['X-Repro-View-SHA256'] == hashlib.sha256(raw_log.content).hexdigest()
    evidence_line = raw_log.text.splitlines()[result['evidence_line'] - 1]
    assert evidence_line.startswith('MO_RESEARCH_RESULT ')
    assert json.loads(evidence_line.removeprefix('MO_RESEARCH_RESULT '))['spec_hash'] == result['spec_hash']

    brief_response = await client.post(f'/api/proposals/{cid}/brief/refresh')
    assert brief_response.status_code == 200, brief_response.text
    brief = brief_response.json()
    assert len(brief['sections']) == 6
    assert run['id'] in brief['markdown']
    assert f"research-run:{run['id']}:{evidence['step_id']}" in brief['evidence_ids']
    assert result['methods'][0]['label'] in brief['markdown']
    saved = await client.patch(f'/api/proposals/{cid}/brief', json={
        'base_version': brief['version'], 'sections': {'next_steps': '下一步增加一个不同条件，检查结论范围。'},
    })
    assert saved.status_code == 200, saved.text
    updated_brief = (await client.post(f'/api/proposals/{cid}/brief/refresh')).json()
    assert '下一步增加一个不同条件' in updated_brief['markdown']

    if case == 'bandit':
        evidence_id = f"research-run:{run['id']}:{evidence['step_id']}"
        claim = f"本次评估的固定窗口平均动态伪遗憾为 {result['methods'][1]['mean']:.2f}。"

        chart_x = result['samples'][0]['x']
        guided_requests = []

        async def respond(_recipe_id, messages, *, tool_choice, **_kwargs):
            context = repr(messages)
            assert '近期运行证据' in context and evidence_id in context
            assert '"samples":' not in context and 'research-guide:coverage-resampling' not in context
            has_point = '"selected_point":' in context
            if has_point:
                assert f'"x":{chart_x},"readings"' in context
            guided_requests.append(has_point)
            assert tool_choice == 'none'
            return ModelAssistantTurn(content=json.dumps({
                'content': claim, 'response_kind': 'research',
                'claims': [{'text': claim, 'label': 'fact', 'evidence_ids': [evidence_id]}],
            }, ensure_ascii=False))

        monkeypatch.setattr(gateway, 'get_model_gateway', lambda: SimpleNamespace(complete_recipe_with_tools=respond))
        followup = await client.post(f'/api/conversations/{cid}/messages', json={
            'content': f"本轮只讨论已有结果。\n运行 ID：{run['id']}\n我跳过观察，请带我读图。",
            'idempotency_key': 'discuss-real-result',
        })
        assert followup.status_code == 202, followup.text
        for _ in range(100):
            conversation = (await client.get(f'/api/conversations/{cid}')).json()
            if not conversation.get('active_turn_id'):
                break
            await asyncio.sleep(0.05)
        assert not conversation.get('last_turn_failure'), conversation
        messages = (await client.get(f'/api/conversations/{cid}/messages')).json()['items']
        reply = next(message for message in messages if message['role'] == 'assistant')
        assert reply['evidence_ids'] == [evidence_id]
        followup = await client.post(f'/api/conversations/{cid}/messages', json={
            'content': f"本轮只讨论已有结果。\n运行 ID：{run['id']}\n数据点 x：{chart_x}\n请带我读这个图点。",
            'idempotency_key': 'discuss-real-point',
        })
        assert followup.status_code == 202, followup.text
        for _ in range(100):
            conversation = (await client.get(f'/api/conversations/{cid}')).json()
            if not conversation.get('active_turn_id'):
                break
            await asyncio.sleep(.05)
        assert conversation['status'] == 'idle', conversation.get('last_turn_failure')
        assert guided_requests == [False, True]
        assert reply['meta']['claims'][0]['label'] == 'fact'

        tuned = {**saved_version['spec'], 'settings': {**saved_version['spec']['settings'], 'window': 50}}
        revised = await client.patch(endpoint, json={'base_revision': 1, 'spec': tuned})
        assert revised.status_code == 200, revised.text
        blocked = await client.post(endpoint + '/prepare', json={'revision': 2})
        assert blocked.status_code == 409 and blocked.json()['error'] == 'RESEARCH_EVALUATION_REUSED', blocked.text
        explore = await client.patch(endpoint, json={'base_revision': 2, 'spec': {**tuned, 'purpose': 'exploration'}})
        assert explore.status_code == 200, explore.text
        assert (await client.post(endpoint + '/prepare', json={'revision': 3})).status_code == 200

    evidence_path = live.workspace / f".mo/evidence/{evidence['step_id']}.stdout.txt"
    with evidence_path.open('ab') as log:
        log.write(b'\nUnexpected post-run bytes\n')
    changed = (await client.get(experiments)).json()['experiments'][0]['versions'][0]['runs'][0]
    assert changed['evidence_missing'] and changed['result'] is None
    missing_log = await client.get(f"/repro/runs/{run['id']}/steps/{evidence['step_id']}/logs/stdout")
    assert missing_log.status_code == 404
