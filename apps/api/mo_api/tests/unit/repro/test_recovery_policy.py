from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from mo_api.repro import errors


def test_network_and_conflict_are_different_and_never_suggest_an_implicit_mirror():
    assert errors.classify("ResolutionImpossible")['category'] == 'dep_conflict'
    diagnosis = errors.classify("Read timed out")
    assert diagnosis['category'] == 'network'
    assert '镜像' not in str(diagnosis['suggested_fixes'])


def test_missing_cache_is_not_a_recovery_option_and_second_failure_stops():
    from mo_api.repro.recovery import recovery_options

    diagnosis = errors.classify("Read timed out")
    attempts = [{'category': 'network'}, {'category': 'network'}]
    options = recovery_options({**diagnosis, 'verified_cache': True}, environment={'verified_cache': False}, attempts=[])
    assert [option['id'] for option in options] == ['retry_approved_index', 'stop']
    assert options[0]['requires_approval'] is True
    assert [option['id'] for option in recovery_options(diagnosis, environment={}, attempts=attempts)] == ['stop']
    assert [option['id'] for option in recovery_options(errors.classify('ResolutionImpossible'), environment={},
                                                       attempts=[])] == ['stop']


def test_attempt_binding_ignores_model_only_verifier_tweaks_and_blocks_changed_resolution():
    from mo_api.repro.recovery import check_install, install_scope

    run = SimpleNamespace(plan={'hash': 'p1', 'environment': {'dependencies': {'manifest_hash': 'dep1'},
                                                              'python': {'sha256': 'py1'}}},
                          recovery_attempts=[], session=None)
    original = {'argv': ['uv', 'pip', 'install', 'demo==2'], 'cwd': '.', 'purpose': 'original', 'timeout_s': 120}
    scope = install_scope(run, original)
    same = install_scope(run, {**original, 'purpose': 'reworded', 'expect': {'regex': 'hi'}, 'timeout_s': 20})
    assert scope['fingerprint'] == same['fingerprint']
    run.recovery_attempts.append({**scope, 'category': 'network', 'status': 'failed'})
    assert check_install(run, same).code == 'INSTALL_RECOVERY_ANSWER_REQUIRED'
    run.recovery_state = {'decision': 'retry_approved_index'}
    assert check_install(run, same) is None
    changed = install_scope(run, {**original, 'argv': ['uv', 'pip', 'install', 'demo==3']})
    assert check_install(run, changed).code == 'INSTALL_PLAN_CHANGED'
    run.recovery_attempts.append({**scope, 'category': 'network', 'status': 'failed'})
    assert check_install(run, same).code == 'INSTALL_RETRY_EXHAUSTED'


def test_retry_binding_tracks_nested_requirements_and_constraints(tmp_path):
    from mo_api.repro.recovery import check_install, install_scope

    run = SimpleNamespace(workspace=tmp_path, plan={'hash': 'p1', 'environment': {}}, recovery_attempts=[], session=None)
    (tmp_path / 'requirements.txt').write_text('-r deps.txt\n-c limits.txt\n', encoding='utf-8')
    (tmp_path / 'deps.txt').write_text('demo>=2\n', encoding='utf-8')
    limits = tmp_path / 'limits.txt'
    limits.write_text('demo<3\n', encoding='utf-8')
    arguments = {'argv': ['uv', 'pip', 'install', '-r', 'requirements.txt']}
    first = install_scope(run, arguments)
    assert first['dependency_inputs'] and first['reviewable_inputs']
    run.recovery_attempts.append({**first, 'category': 'network', 'status': 'failed'})
    run.recovery_state = {'decision': 'retry_approved_index'}
    limits.write_text('demo<4\n', encoding='utf-8')
    assert check_install(run, install_scope(run, arguments)).code == 'INSTALL_PLAN_CHANGED'


def test_successful_alternate_install_does_not_reopen_the_failed_command():
    from mo_api.repro.recovery import check_install

    original = {'plan_hash': 'p1', 'fingerprint': 'network-install', 'status': 'failed', 'category': 'network'}
    offline = {'plan_hash': 'p1', 'fingerprint': 'offline-install', 'status': 'completed'}
    run = SimpleNamespace(recovery_attempts=[original, offline], recovery_state=None)
    assert check_install(run, original).code == 'INSTALL_ALREADY_HANDLED'
    assert check_install(run, offline).code == 'INSTALL_ALREADY_HANDLED'
    assert check_install(run, {'plan_hash': 'p1', 'fingerprint': 'another-step'}) is None


def test_wheelhouse_checks_transitive_constraints_platform_and_hashes(tmp_path):
    from mo_api.repro.recovery_wheels import inspect_wheelhouse, wheelhouse_intact

    wheelhouse = tmp_path / 'wheelhouse'
    wheelhouse.mkdir()

    def wheel(name, version, tag='py3-none-any', requires=None):
        path = wheelhouse / f'{name}-{version}-{tag}.whl'
        with ZipFile(path, 'w') as archive:
            metadata = f'Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n'
            if requires:
                metadata += f'Requires-Dist: {requires}\n'
            archive.writestr(f'{name}-{version}.dist-info/METADATA', metadata)
        return path

    wheel('parent', '1.0', requires='child>=2')
    wheel('child', '2.0', tag='cp37-cp37m-win_amd64')
    args = ['uv', 'pip', 'install', 'parent==1.0']
    result = inspect_wheelhouse(tmp_path, args, version='3.11.15', constraints=['child<3'])
    assert result['files'] == []
    assert result['missing'] == ['child>=2']
    selected = wheel('child', '2.1')
    result = inspect_wheelhouse(tmp_path, args, version='3.11.15', constraints=['child<3'])
    assert not result['missing']
    assert {item['path'] for item in result['files']} == {f'wheelhouse/{selected.name}', 'wheelhouse/parent-1.0-py3-none-any.whl'}
    assert wheelhouse_intact(tmp_path, result['files'])
    selected.write_bytes(b'changed')
    assert not wheelhouse_intact(tmp_path, result['files'])


def test_wheelhouse_reads_package_metadata_without_confusing_vendored_metadata(tmp_path):
    from mo_api.repro.recovery_wheels import inspect_wheelhouse

    wheelhouse = tmp_path / "wheelhouse"
    wheelhouse.mkdir()
    wheel = wheelhouse / "demo-1.0-py3-none-any.whl"
    with ZipFile(wheel, "w") as archive:
        archive.writestr("demo-1.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: demo\nVersion: 1.0\n")
        archive.writestr("demo/_vendor/embedded-2.0.dist-info/METADATA",
                         "Metadata-Version: 2.1\nName: embedded\nVersion: 2.0\nRequires-Dist: unrelated\n")
    result = inspect_wheelhouse(tmp_path, ["uv", "pip", "install", "demo==1.0"], version="3.11.15", constraints=[])
    assert not result["missing"] and [item["path"] for item in result["files"]] == [f"wheelhouse/{wheel.name}"]


@pytest.mark.asyncio
async def test_install_refusal_blocks_repeat_before_another_approval(tmp_path, monkeypatch):
    from mo_api.kernel.permissions.gate import PermissionGate
    from mo_api.repro.service import ReproRun
    from mo_api.repro.tools import RunVerifyArgs, repro_tools

    asked = []

    async def refuse(request):
        asked.append(request)
        return 'denied'

    run = ReproRun('r', 'p', 'fixture', '', None, '', tmp_path, plan={'hash': 'plan', 'environment': {}})
    monkeypatch.setattr(run, '_db_run', lambda: None)
    gate = PermissionGate(SimpleNamespace(request=refuse))
    session = SimpleNamespace(id='session', services={'repro_run': run})
    spec = next(tool for tool in repro_tools() if tool.name == 'run_and_verify')
    arguments = RunVerifyArgs(argv=['uv', 'pip', 'install', 'demo==2'], timeout_s=15)
    assert (await gate(session, spec, arguments, SimpleNamespace(id='first'))).code == 'APPROVAL_DENIED'
    assert (await gate(session, spec, arguments, SimpleNamespace(id='repeat'))).code == 'INSTALL_STOPPED'
    assert len(asked) == 1 and run.recovery_attempts[0]['status'] == 'declined'


@pytest.mark.asyncio
async def test_install_network_failure_records_step_and_waits_for_a_choice(tmp_path, monkeypatch):
    from mo_api.kernel.tools.builtin import bash
    from mo_api.kernel.tools.schema import ToolContext, ToolError
    from mo_api.repro import recovery, tools
    from mo_api.repro.service import ReproRun

    run = ReproRun('r', 'p', 'fixture', '', None, '', tmp_path, plan={'hash': 'plan', 'environment': {}})
    monkeypatch.setattr(run, '_db_run', lambda: None)
    monkeypatch.setattr(run, '_db_step', lambda step: None)
    monkeypatch.setattr(run, '_db_question', lambda cards: None)
    monkeypatch.setattr(recovery, 'inspect_recovery_environment', lambda *args: {})
    calls = []

    async def fail(*args, **kwargs):
        calls.append(args[1])
        return {'exit_code': 1, 'outcome': 'failed', 'stderr': 'Read timed out'}

    monkeypatch.setattr(bash, 'argv_handler', fail)
    ctx = ToolContext('session', 'call', str(tmp_path), {'repro_run': run})
    args = tools.RunVerifyArgs(argv=['uv', 'pip', 'install', 'demo==2'], timeout_s=15)
    initial = await tools._run_and_verify(ctx, args)
    assert initial['recovery']['attempts_remaining'] == 1
    assert run.steps[-1]['logs']['stderr']['sha256'] and run.status == 'needs_user'
    assert 'retry_approved_index' in {option['value'] for option in run.pending_questions()[0]['options']}
    with pytest.raises(ToolError) as not_selected:
        await tools._run_and_verify(ctx, args)
    assert not_selected.value.code == 'INSTALL_RECOVERY_ANSWER_REQUIRED'
    run.pending_questions()[0]['answer'] = 'retry_approved_index'
    run.recovery_state['decision'] = 'retry_approved_index'
    second = await tools._run_and_verify(ctx, args)
    assert len(calls) == 2 and second['recovery']['attempts_remaining'] == 0
    assert [option['id'] for option in second['recovery']['options']] == ['stop']


def test_dependency_reuse_needs_exact_versions_target_source_environment_and_logs(tmp_path, monkeypatch):
    from mo_api.repro import recovery_dependencies as deps

    reviewed = {'python': {'executable': str(tmp_path / '.venv' / 'python'), 'version': '3.11.15'}}
    run = SimpleNamespace(workspace=tmp_path, plan={'source_manifest_hash': 'source-a'},
                          verification_target={'argv': ['python', 'test.py']}, dependency_verification=None)
    probe = deps.prepare_dependency_probe(run, ['uv', 'pip', 'install', 'scikit-learn>=1'], '.', reviewed,
                                          ['scikit-learn<2'])
    assert probe['argv'][1:4] == ['-I', '-B', '-c']
    assert 'sklearn' in probe['argv'][-1]
    assert deps.verified_versions(probe, 'MO_DEPENDENCY_PROBE_V1 {"scikit-learn":"2.0"}') is None
    assert deps.verified_versions(probe, 'MO_DEPENDENCY_PROBE_V1 {"scikit-learn":null}') is None
    versions = deps.verified_versions(probe, 'other stdout\nMO_DEPENDENCY_PROBE_V1 {"scikit-learn":"1.4.2"}')
    assert versions == {'scikit-learn': '1.4.2'}
    run.dependency_verification = {**probe, 'logs': {'stdout': {}}, 'versions': versions}
    monkeypatch.setattr(deps, 'logs_intact', lambda *args: True)
    run.verification_target['argv'][0] = '.venv/python'
    assert deps.reusable_dependency_verification(run, reviewed)
    run.verification_target['argv'][1] = 'different.py'
    assert deps.reusable_dependency_verification(run, reviewed) is None
    run.verification_target['argv'][1] = 'test.py'
    assert deps.reusable_dependency_verification(run, {**reviewed, 'changed': True}) is None
    monkeypatch.setattr(deps, 'logs_intact', lambda *args: False)
    assert deps.reusable_dependency_verification(run, reviewed) is None


@pytest.mark.asyncio
async def test_approved_dependency_probe_runs_and_records_existing_package_versions(tmp_path, monkeypatch):
    import sys
    from importlib.metadata import version

    from mo_api.kernel.permissions.gate import PermissionGate
    from mo_api.kernel.permissions.tiers import PermissionTable
    from mo_api.kernel.sandbox.policy import SessionSandboxState
    from mo_api.kernel.sandbox.seam import SandboxProvider
    from mo_api.kernel.tools.schema import ToolContext
    from mo_api.repro import recovery_dependencies as deps, tools
    from mo_api.repro.lifecycle import ReviewPermissionTable
    from mo_api.repro.service import ReproRun

    run = ReproRun('r', 'p', 'fixture', '', None, '', tmp_path,
                   plan={'hash': 'plan', 'source_manifest_hash': 'source-a', 'environment': {}})
    monkeypatch.setattr(run, '_db_run', lambda: None)
    monkeypatch.setattr(run, '_db_step', lambda step: None)
    monkeypatch.setattr(run, '_db_question', lambda cards: None)
    monkeypatch.setattr(tools, 'verify_dependency_probe_environment', lambda *args: True)
    reviewed = {'python': {'executable': str(tmp_path / '.venv' / 'python'), 'version': '3.13.7'}}
    expected = version('packaging')
    probe = deps.prepare_dependency_probe(run, ['uv', 'pip', 'install', f'packaging=={expected}'], '.', reviewed, [])
    probe['argv'][0] = sys.executable
    run.recovery_state = {'step_id': 'previous-step', 'decision': 'verify_workspace_dependencies',
                          'dependency_probe': probe}
    services = {'repro_run': run, 'sandbox_state': SessionSandboxState('danger-full-access', str(tmp_path)),
                'sandbox_provider': SandboxProvider([])}
    requested = []

    async def approve(request):
        requested.append(request)
        return 'allowed-once'

    spec = next(tool for tool in tools.repro_tools() if tool.name == 'run_and_verify')
    gate = PermissionGate(SimpleNamespace(request=approve), ReviewPermissionTable(run, PermissionTable()))
    args = tools.RunVerifyArgs(argv=probe['argv'], timeout_s=15)
    assert await gate(SimpleNamespace(id='session', services=services), spec, args, SimpleNamespace(id='call')) is None
    result = await spec.handler(ToolContext('session', 'call', str(tmp_path), services), args)
    assert len(requested) == 1 and result['checks']['environment:dependencies'] is True
    assert run.dependency_verification['versions'] == {'packaging': expected}
    assert run.dependency_verification['logs']['stdout']['sha256']
    assert run.pending_questions()[0]['options'][0]['value'] == 'reuse_verified_environment'
