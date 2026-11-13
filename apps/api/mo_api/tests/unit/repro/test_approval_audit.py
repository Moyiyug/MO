from mo_api.kernel.hooks import Event
import json

from mo_api.repro.persistence import HistoricalRun, projection
from mo_api.repro.public_view import _timeline_event, public_run_view
from mo_api.repro.service import ReproRun, ReproService


def test_approval_audit_retains_safe_object_and_scope(tmp_path):
    run = ReproRun(id='audit', project_id='project', title='audit', repo_url='local:demo', paper_ref=None, notes='', workspace=tmp_path, mode='reproduce')
    payload = {'approval_id': 'a1', 'tool': 'run_and_verify', 'call_id': 'c1', 'kind': 'tool',
               'reason': 'permission', 'detail': {'command': 'python check.py --token secret-value',
                   'cwd': 'C:\\private\\workspace', 'effect': 'exec', 'api_key': 'never-show',
                   'env': {'PASSWORD': 'never-show'}, 'unrecognized': 'never-show'}}
    ReproService()._observe(run, Event('approval/asked', payload, 'session'))
    stored = run.timeline[-1]
    assert stored['call_id'] == 'c1'
    assert stored['kind'] == 'tool'
    assert stored['detail']['effect'] == 'exec'
    assert 'never-show' not in str(stored)
    assert 'secret-value' not in str(stored)
    view = _timeline_event(stored)
    assert view['detail']['command'].startswith('python check.py')
    assert 'private' not in str(view)
    ReproService()._observe(run, Event('approval/decided', {'approval_id': 'a1', 'outcome': 'rejected'}, 'session'))
    assert run.timeline[-1]['outcome'] == 'rejected'
    restored = HistoricalRun(json.loads(json.dumps(projection(run))), tmp_path, 'done', [], 1, {})
    history = public_run_view(restored)['timeline']
    assert history[0]['detail'] == view['detail']
    assert history[0]['call_id'] == 'c1'
    assert history[-1]['outcome'] == 'rejected'
    assert not any(event['type'] == 'tool' for event in history)


def test_legacy_audit_does_not_invent_details_and_public_projection_is_allowlisted():
    assert 'detail' not in _timeline_event({'type': 'approval', 'approval_id': 'old', 'reason': 'old', 'ts': 1})
    view = _timeline_event({'type': 'approval', 'detail': {'effect': 'network', 'token': 'hidden',
        'url': 'https://example.com/data?token=hidden', 'nested': {'secret': 'hidden'}}})
    assert view['detail']['effect'] == 'network'
    assert 'hidden' not in str(view)
