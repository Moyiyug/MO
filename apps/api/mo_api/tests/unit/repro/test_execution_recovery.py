import asyncio
from types import SimpleNamespace

import pytest

from mo_api.repro.execution_policy import require_scale_choice, scale_reason
from mo_api.repro.compare import command_summary, target_metric_rows
from mo_api.repro.service import ReproError, ReproRun, ReproService
from mo_api.repro.tools import RunVerifyArgs


@pytest.mark.parametrize(('estimated', 'ceiling', 'timed_out', 'reason'), [
    (60, 900, False, 'ceiling_long'),
    (900, 600, False, 'estimated_long'),
    (560, 600, False, 'estimate_near_ceiling'),
    (10, 600, True, 'previous_timeout'),
    (10, 600, False, None),
])
def test_scale_reason(estimated, ceiling, timed_out, reason):
    assert scale_reason(estimated_s=estimated, timeout_s=ceiling,
                        previous_timeout=timed_out, long_run_s=900) == reason


@pytest.fixture
def run(tmp_path, monkeypatch):
    run = ReproRun('run', 'project', 'title', '', None, '', tmp_path, plan={'hash': 'plan'})
    run.session = SimpleNamespace(id='session')
    monkeypatch.setattr(run, '_db_question', lambda _: None)
    monkeypatch.setattr(run, 'persist_event', lambda *_: None)
    return run


@pytest.mark.parametrize(('answer', 'allowed'), [('run', True), ('stop', False), ('skip', False), ('', False)])
async def test_scale_card_requires_explicit_bound_answer(run, monkeypatch, answer, allowed):
    args = RunVerifyArgs(argv=['python', 'experiment.py', '--epochs', '2'], timeout_s=900, estimated_s=60)
    assert require_scale_choice(run, args, long_run_s=900).code == 'ASK_SCALE_FIRST'
    card, = run.pending_questions()
    assert '900' in card['why']
    assert require_scale_choice(run, args, long_run_s=900).code == 'ASK_SCALE_FIRST'
    assert run.pending_questions() == [card]
    svc = ReproService()
    monkeypatch.setattr(svc, 'get', lambda _: run)
    monkeypatch.setattr(svc, '_start_round', lambda *_args, **_kwargs: None)
    monkeypatch.setattr(svc, '_claim_round', lambda _: None)
    with pytest.raises(ReproError, match='规模'):
        await svc.continue_(run.id)
    await svc.answer(run.id, {card['id']: answer})
    assert (require_scale_choice(run, args, long_run_s=900) is None) is allowed
    if allowed:
        assert run.execution_policy['scale']['answer_event_id']
        assert require_scale_choice(run, args.model_copy(update={'timeout_s': 901}), long_run_s=900)
        assert require_scale_choice(run, args.model_copy(update={'argv': ['python', 'other.py']}), long_run_s=900)


async def test_cancel_before_queued_round_never_reads_provider(run, monkeypatch):
    svc = ReproService()
    svc.runs[run.id] = run
    run.hooks = object()
    run.status = 'needs_user'
    monkeypatch.setattr('mo_api.repro.persistence.transition', lambda *_args, **_kwargs: True)
    monkeypatch.setattr(run, '_db_run', lambda: None)
    svc._start_round(run, 'continue')
    assert svc.cancel(run.id)
    await run.task
    assert run.status == 'cancelled' and run.rounds == 0


async def test_fenced_answer_does_not_write_credentials_or_events(run, monkeypatch):
    run.ask([{'id': 'secret', 'kind': 'secret', 'question': 'credential', 'blocking': True}])
    svc = ReproService()
    monkeypatch.setattr(svc, 'get', lambda _: run)
    monkeypatch.setattr('mo_api.repro.persistence.transition', lambda *_args, **_kwargs: False)
    monkeypatch.setattr('mo_api.repro.credentials.get_credentials', lambda: pytest.fail('credential write attempted'))
    monkeypatch.setattr(run, 'persist_event', lambda *_: pytest.fail('event write attempted'))
    with pytest.raises(ReproError, match='执行权'):
        await svc.answer(run.id, {'secret': 'test-input'})
    assert run.pending_questions()[0]['answer'] is None


async def test_outer_cancel_does_not_orphan_racing_tool():
    from mo_api.kernel.control import CancelToken

    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def tool():
        try:
            started.set()
            await asyncio.Future()
        finally:
            cleaned.set()

    task = asyncio.create_task(CancelToken().race(tool()))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cleaned.is_set()


async def test_already_cancelled_token_never_starts_work():
    from mo_api.kernel.control import Cancelled, CancelToken

    async def tool():
        pytest.fail('work began after cancellation')

    token = CancelToken()
    token.cancel()
    with pytest.raises(Cancelled):
        await token.race(tool())


def test_round_projection_is_live_until_settled(run, monkeypatch):
    now = SimpleNamespace(value=10.0)
    monkeypatch.setattr('mo_api.repro.service.time.monotonic', lambda: now.value)
    run.status = 'running'
    run.active_s = 4
    run.start_timer()
    now.value = 13
    assert run.to_dict()['active_s'] == 7
    assert run.to_dict()['timer_running'] is True
    run.settle_timer()
    now.value = 20
    assert run.to_dict()['active_s'] == 7
    assert run.to_dict()['timer_running'] is False


def test_fixed_metrics_require_the_bound_step_and_preserve_missing_values():
    target = {"metrics": [{"name": "recall", "value": 0.95}, {"name": "precision", "value": 0.95}]}
    evidence = {"metric": "recall", "value": 0.93, "step_id": "fixed", "log": {"sha256": "hash"}}
    steps = [
        {"target_checks": {"target:sources": True, "target:recall": False}, "observations": [evidence]},
        {"target_checks": {}, "observations": [{"metric": "precision", "value": 1}]},
    ]
    recall, precision = target_metric_rows(target, steps)
    assert recall["ours"] == 0.93 and recall["evidence"] == evidence and recall["within_tol"] is False
    assert precision["ours"] is None
    steps[0]["target_checks"]["target:sources"] = False
    assert target_metric_rows(target, steps)[0]["ours"] is None
    assert command_summary({"argv": [r"C:\very long\path\python.exe", "check.py", "--k", "10"]}) == "python.exe check.py --k 10"
