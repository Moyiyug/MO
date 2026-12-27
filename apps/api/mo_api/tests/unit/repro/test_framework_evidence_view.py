from mo_api.repro.public_view import _live_unavailable_evidence
from mo_api.repro.verification import save_logs


def test_test_summary_log_is_required_for_live_read(tmp_path):
    step_id = 'a' * 12
    logs = save_logs(tmp_path, step_id, {'stdout': '', 'stderr': 'Ran 1 test in 0.001s\n\nOK\n'})
    step = {'id': step_id, 'target_checks': {'target:test_framework': True}, 'logs': logs}
    assert _live_unavailable_evidence(tmp_path, [step]) == []
    (tmp_path / logs['stderr']['path']).write_text('changed', encoding='utf-8')
    assert _live_unavailable_evidence(tmp_path, [step]) == [step_id]
