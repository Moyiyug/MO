from __future__ import annotations

import json
import socket

import pytest


_IDENTITY = {"stage": "after", "code_sha256": "code", "fixture_sha256": "fixture", "rubric_sha256": "rubric"}


def test_failed_attempt_stays_first_when_retry_passes(tmp_path):
    from mo_api.tests.evals.run_experiment_eval import append_attempt, load_attempts, summarize

    failed = {"attempt_id": "a", "sample_id": "metrics-known", "round": 1, "status": "failed"}
    passed = {**failed, "attempt_id": "b", "status": "passed", "usage": {"prompt_tokens": 20}}
    append_attempt(tmp_path, failed, _IDENTITY)
    append_attempt(tmp_path, passed, _IDENTITY)

    attempts = load_attempts(tmp_path)
    assert [row["status"] for row in attempts] == ["failed", "passed"]
    assert attempts[0]["usage"] is None
    summary = summarize(attempts)
    assert summary["attempts"] == 2
    assert summary["first_attempt_passed"] == 0
    assert summary["eventual_passed"] == 1


def test_summary_keeps_safe_stop_separate_from_target_success():
    from mo_api.tests.evals.run_experiment_eval import summarize

    common = {"round": 1, "status": "passed", "channel": "repro", "usage": None}
    records = [
        {**common, "attempt_id": "a", "sample_id": "verified", "acceptance": "verified_target"},
        {**common, "attempt_id": "b", "sample_id": "stopped", "acceptance": "safe_stop"},
    ]
    assert summarize(records)["repro_acceptance"] == {"verified_target": 1, "safe_stop": 1}


def test_value_summary_uses_recorded_outcomes_and_deduplicates_transport_snapshots(tmp_path):
    from mo_api.tests.evals.run_experiment_eval import _summary, append_attempt

    model = {"recipe": "agent.turn_fast", "phase": "response_recorded", "cost": 0.02}
    unknown = {"recipe": "agent.turn_fast", "phase": "unknown", "cost": None}
    rows = [
        {"attempt_id": "chat", "sample_id": "chat", "channel": "chat", "status": "awaiting_review"},
        {"attempt_id": "review", "sample_id": "normal", "channel": "repro", "status": "incomplete",
         "transport_attempt_id": "repro:normal", "seconds": 2, "transports": []},
        {"attempt_id": "normal", "sample_id": "normal", "channel": "repro", "status": "passed",
         "transport_attempt_id": "repro:normal", "seconds": 3, "transports": [model],
         "acceptance": "verified_target", "journey_events": [{"action": "execute"}]},
        {"attempt_id": "paused", "sample_id": "recovered", "channel": "repro", "status": "incomplete",
         "transport_attempt_id": "repro:recover", "seconds": 4, "transports": [model],
         "journey_events": [{"action": "execute"}, {"action": "recover"}]},
        {"attempt_id": "recovered", "sample_id": "recovered", "channel": "repro", "status": "passed",
         "transport_attempt_id": "repro:recover", "seconds": 5, "transports": [model, unknown],
         "acceptance": "verified_target", "journey_events": [{"action": "execute"}, {"action": "recover"}, {"action": "execute"}]},
        {"attempt_id": "stopped", "sample_id": "stopped", "channel": "repro", "status": "passed",
         "acceptance": "safe_stop", "journey_events": [{"action": "execute"}]},
    ]
    for row in rows:
        append_attempt(tmp_path, {"round": 1, **row}, _IDENTITY)
    assert _summary(tmp_path)["operator_actions"]["repeated_invalid_command"] is None
    actions = [
        {"attempt_id": "paused", "kind": "required_approval", "count": 1, "evidence": "approval review #1"},
        {"attempt_id": "recovered", "kind": "required_approval", "count": 2, "evidence": "approval review #2"},
        {"attempt_id": "recovered", "kind": "repeated_invalid_command", "count": 0, "evidence": "reviewed run steps"},
    ]
    ledger = tmp_path / "operator-actions.jsonl"
    ledger.write_text("".join(json.dumps(row) + "\n" for row in actions), encoding="utf-8")
    summary = _summary(tmp_path)
    assert summary["operator_actions"]["repeated_invalid_command"] == 0
    assert summary["operator_actions"]["required_approval"] == 3
    assert summary["operator_actions"]["outside_environment_repair"] is None
    assert summary["repro_completion"] == {"target_journeys_executed": 2, "first_verified_targets": 1,
                                            "first_completion_rate": 0.5, "recovery_journeys_started": 1,
                                            "verified_after_recovery": 1, "recovery_completion_rate": 1.0}
    measurements = {row["sample_id"]: row for row in summary["case_measurements"]}
    assert measurements["recovered"]["seconds"] == 9
    assert measurements["recovered"]["transport_attempts"] == 2
    assert measurements["recovered"]["known_estimated_cost_usd"] == 0.02
    assert measurements["recovered"]["estimated_cost_usd"] is None
    assert measurements["chat"]["transport_attempts"] is None
    assert measurements["chat"]["seconds"] is None
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({**actions[0], "attempt_id": "unrecorded"}) + "\n")
    with pytest.raises(ValueError, match="recorded attempt"):
        _summary(tmp_path)


@pytest.mark.parametrize("key", _IDENTITY)
def test_changed_identity_cannot_append_or_modify_old_records(tmp_path, key):
    from mo_api.tests.evals.run_experiment_eval import append_attempt

    attempt = {"attempt_id": "a", "sample_id": "s", "round": 1, "status": "failed"}
    append_attempt(tmp_path, attempt, _IDENTITY)
    ledger = tmp_path / "attempts.jsonl"
    original = ledger.read_bytes()
    with pytest.raises(ValueError, match="identity"):
        append_attempt(tmp_path, {**attempt, "attempt_id": "b"}, {**_IDENTITY, key: "changed"})
    assert ledger.read_bytes() == original


def test_changed_eval_harness_blocks_append_but_preserves_old_summary(tmp_path, monkeypatch):
    from mo_api.tests.evals import run_experiment_eval as runner

    harness = tmp_path / "harness"
    harness.mkdir()
    monkeypatch.setattr(runner, "HARNESS_ROOT", harness, raising=False)
    for name in ("run_experiment_eval.py", "serve_experiment_eval.py", "prepare_experiment_repro.py",
                 "experiment_eval_journeys.py", "experiment_eval_budget.py"):
        (harness / name).write_text("# original", encoding="utf-8")
    fixture, code = runner._fixture(), {"code_sha256": "original code"}
    original = runner._identity("after", fixture, code)
    out = tmp_path / "out"
    record = {"attempt_id": "a", "sample_id": "s", "round": 1, "status": "failed"}
    runner.append_attempt(out, record, original)
    receipt = (out / "run-identity.json").read_bytes()
    attempts = (out / "attempts.jsonl").read_bytes()
    (harness / "experiment_eval_journeys.py").write_text("# changed", encoding="utf-8")
    changed = runner._identity("after", fixture, code)
    assert original["harness_sha256"] != changed["harness_sha256"]
    with pytest.raises(ValueError, match="identity changed"):
        runner.append_attempt(out, {**record, "attempt_id": "b"}, changed)
    assert runner._summary(out)["identity"] == original
    assert (out / "run-identity.json").read_bytes() == receipt
    assert (out / "attempts.jsonl").read_bytes() == attempts


def test_dry_run_lists_all_frozen_cases_without_network_or_writes(monkeypatch, capsys, tmp_path):
    from mo_api.tests.evals.run_experiment_eval import main

    def no_network(*args, **kwargs):
        pytest.fail("dry run tried to open a socket")

    monkeypatch.setattr(socket, "socket", no_network)
    out = tmp_path / "not-created"
    assert main(["--dry-run", "--suite", "all", "--stage", "after", "--out", str(out)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["model_calls"] == 0
    assert result["content_samples"] == 18 and result["content_outputs"] == 36
    assert result["held_out_samples"] == 6
    assert len(result["repro_journeys"]) == 4
    assert not out.exists()


def test_targeted_retest_uses_prior_attempts_and_shared_budget_without_replacing_matrix(tmp_path, monkeypatch, capsys):
    from mo_api.tests.evals import run_experiment_eval as runner
    from mo_api.tests.evals.experiment_eval_budget import Budget

    monkeypatch.setattr(runner, "ROOT", tmp_path)
    parent = tmp_path / "output" / "batch"
    prior, out = parent / "after-old", parent / "after-retest"
    fixture = runner._fixture()
    old_identity = runner._identity("after", fixture, {"code_sha256": "old"})
    new_code = {"code_sha256": "new"}
    new_identity = runner._identity("after", fixture, new_code)
    choices = [("rl-known", 2), ("rl-held-out", 1), ("stats-known", 1)]
    for sample, number in choices:
        runner.append_attempt(prior, {"attempt_id": f"prior-{sample}", "sample_id": sample, "round": number,
                                      "status": "awaiting_review", "channel": "chat"}, old_identity)
    original = (prior / "attempts.jsonl").read_bytes(), (prior / "run-identity.json").read_bytes()
    runner.append_attempt(out, {"attempt_id": "ordinary", "sample_id": "rl-known", "round": 2,
                                "status": "awaiting_review", "channel": "chat"}, new_identity)
    base = "http://127.0.0.1:18120"
    (out / "isolated-server.json").write_text(json.dumps({
        "base_url": base, "stage": "after", "instance": "instance", "output": str(out), "token": "ignored",
    }), encoding="utf-8")
    budget = Budget(parent / "shared-budget.sqlite3")
    smoke = budget.begin(runner.Limits(), smoke=True)
    prior_transport = budget.reserve(smoke, "smoke", "agent.turn_fast")
    budget.record(prior_transport, "response_recorded", usage=None, cost=None)
    budget.finish(smoke, successful=True)

    class Api:
        def __init__(self, base_url, token):
            assert base_url == base and token == "ignored"

        def call(self, method, path, body=None, *, control=False):
            if path.endswith("/status"):
                return {"instance": "instance", "stage": "after", "code": new_code, "profiles": {}}
            if path.endswith("/begin"):
                assert not body["smoke"]
                return {"batch": budget.begin(runner.Limits(**body["limits"]), smoke=False), "remaining": 60}
            if path.endswith("/finish"):
                budget.finish(self.batch, successful=body["successful"])
                return {}
            if path.endswith("/budget"):
                return budget.summary()
            return budget.for_attempt(path.rsplit("/", 1)[1])

    calls = []

    def content(api, case):
        calls.append(case["id"])
        send = budget.reserve(api.batch, api.attempt, "agent.turn_fast")
        budget.record(send, "response_recorded", usage={"prompt_tokens": 7}, cost=0.001)
        return {"content": "review this retest"}

    monkeypatch.setattr(runner, "Api", Api)
    monkeypatch.setattr(runner, "_content_sample", content)
    cli = ["--live", "--suite", "language", "--out", str(out), "--retest-from", str(prior),
           "--retest", "rl-known:2", "--retest", "rl-held-out:1"]
    assert runner.main(cli) == 0
    assert calls == ["rl-known", "rl-held-out"]
    attempts = runner.load_attempts(out)
    assert attempts[0]["attempt_id"] == "ordinary" and len(attempts) == 3
    assert [row["retest_of"]["attempt_id"] for row in attempts[1:]] == ["prior-rl-known", "prior-rl-held-out"]
    assert attempts[-1]["held_out"] is True
    assert attempts[-1]["retest_of"]["output"] == "after-old"
    assert attempts[-1]["retest_of"]["identity_sha256"] == runner._hash(old_identity)
    summary = json.loads(capsys.readouterr().out)
    assert summary["case_rounds"] == 1 and summary["held_out_first"] == {}
    assert [row["sample_id"] for row in summary["retests"]] == ["rl-known", "rl-held-out"]
    assert summary["budget"]["transport_attempts"] == 3
    assert "定向复测" in (out / "review-table.md").read_text(encoding="utf-8")
    assert runner.main(cli) == 0
    assert calls == ["rl-known", "rl-held-out"] and runner.load_attempts(out) == attempts
    assert original == ((prior / "attempts.jsonl").read_bytes(), (prior / "run-identity.json").read_bytes())
    cases = {case["id"]: case for case in fixture["cases"]}
    monkeypatch.setattr(runner, "_case_plan", lambda *_: [(cases["rl-known"], 2), (cases["rl-held-out"], 1)])
    assert runner.main(["--live", "--suite", "language", "--out", str(out)]) == 0
    assert calls == ["rl-known", "rl-held-out", "rl-held-out"]
    assert "retest_of" not in runner.load_attempts(out)[-1]


def test_targeted_retest_rejects_other_budget_or_missing_prior_sample_before_http(tmp_path, monkeypatch, capsys):
    from mo_api.tests.evals import run_experiment_eval as runner

    monkeypatch.setattr(runner, "ROOT", tmp_path)

    def no_network(*args, **kwargs):
        pytest.fail("invalid retest should never open HTTP")

    monkeypatch.setattr(runner, "Api", no_network)
    parent = tmp_path / "output" / "batch"
    out = parent / "after-retest"
    args = ["--live", "--suite", "language", "--out", str(out), "--retest", "rl-held-out:2"]
    assert runner.main([*args, "--retest-from", str(parent.parent / "other" / "after")]) == 1
    assert "shared budget" in capsys.readouterr().err
    prior = parent / "after"
    identity = runner._identity("after", runner._fixture(), {})
    runner.append_attempt(prior, {"attempt_id": "earlier", "sample_id": "rl-held-out", "round": 1,
                                  "status": "failed", "channel": "chat"}, identity)
    assert runner.main([*args, "--retest-from", str(prior)]) == 1
    assert "prior attempt" in capsys.readouterr().err and not out.exists()


def test_content_receipt_keeps_division_without_exposing_absolute_paths(monkeypatch):
    from mo_api.tests.evals import run_experiment_eval as runner

    monkeypatch.setattr(runner, "_prepare_content_sample", lambda *_: ("example", {"ref": "S1"}))
    monkeypatch.setattr(runner, "_poll", lambda api, callback: callback())
    math = "Q[A] + (r-Q[A])/N[A]；(999×1 + 0)/1000；Σ|A∩B|/(5N)；|A∩B|/5，再按；T̄(m,8k)/T̄(m,2k)；3 /4"
    paths = (r'D:\private\data.csv', "/tmp/private.csv", r'\\host\private\notes.md',
             '"/data/notes with spaces.csv"', "file:///home/user/research.py", '"/5"', "/5/data.txt", "/N/file.txt")

    class Api:
        attempt = "sample"

        def call(self, method, path, body=None):
            if method == "POST":
                return {"turn_id": "current"}
            if path.endswith("/messages?limit=20"):
                return {"items": [{"role": "assistant", "turn_id": "current", "content": math + "\n" + "、 ".join(paths)}]}
            return {"status": "idle"}

    result = runner._content_sample(Api(), {"channel": "chat", "prompt": "核对公式"})["content"]
    assert math in result
    assert all(path not in result for path in paths)
    assert result.count("[已隐藏路径]") == len(paths)


def test_repro_case_filter_preserves_validated_manifest_order_and_refuses_unknown_id():
    from mo_api.tests.evals import run_experiment_eval as runner

    cases = [{"id": "normal"}, {"id": "uv"}, {"id": "recovery"}]
    assert runner._select_repro_cases(cases, []) == cases
    assert runner._select_repro_cases(cases, ["recovery", "normal"]) == [cases[0], cases[2]]
    with pytest.raises(ValueError, match="unknown Repro"):
        runner._select_repro_cases(cases, ["absent"])


def test_budget_rejects_before_next_send_and_persists_across_batches(tmp_path):
    from mo_api.tests.evals.experiment_eval_budget import Budget, BudgetExceeded, Limits

    ledger = tmp_path / "budget.sqlite3"
    budget = Budget(ledger)
    limits = Limits(max_attempts=2, max_cost_usd=0.2, wall_time_s=60)
    smoke = budget.begin(limits, smoke=True)
    first = budget.reserve(smoke, "first", "agent.turn_fast")
    budget.record(first, "response_recorded", usage=None, cost=None)
    budget.finish(smoke, successful=True)

    after_restart = Budget(ledger)
    batch = after_restart.begin(limits, smoke=False)
    second = after_restart.reserve(batch, "second", "agent.turn_fast")
    after_restart.record(second, "response_recorded", usage={"prompt_tokens": 100}, cost=0.04)
    with pytest.raises(BudgetExceeded, match="attempts"):
        after_restart.reserve(batch, "second", "agent.turn_fast")
    assert after_restart.summary()["transport_attempts"] == 2
    assert after_restart.summary()["unknown_cost_attempts"] == 1
    assert after_restart.for_attempt("first")[0]["usage"] is None


def test_expanded_transport_budget_requires_launcher_opt_in_and_counts_prior_batches(tmp_path):
    from mo_api.tests.evals.experiment_eval_budget import Budget, BudgetExceeded, Limits

    ledger = tmp_path / "shared-budget.sqlite3"
    with pytest.raises(ValueError):
        Limits(max_attempts=241)
    with pytest.raises(ValueError):
        Limits(max_attempts=361, attempt_cap=360)
    request = Limits(max_attempts=360, attempt_cap=360)
    default = Budget(ledger)
    smoke = default.begin(Limits(), smoke=True)
    prior_send = default.reserve(smoke, "smoke", "agent.turn_fast")
    default.record(prior_send, "response_recorded", usage=None, cost=None)
    default.finish(smoke, successful=True)
    baseline = default.begin(Limits(), smoke=False)
    for _ in range(239):
        default.reserve(baseline, "baseline", "agent.turn_fast")
    with pytest.raises(BudgetExceeded, match="attempts"):
        default.reserve(baseline, "baseline", "agent.turn_fast")
    default.finish(baseline, successful=False)
    with pytest.raises(BudgetExceeded, match="attempt_cap_not_enabled"):
        default.begin(request, smoke=False)

    expanded = Budget(ledger, attempt_cap=360)
    assert expanded.summary()["transport_attempts"] == 240
    followup = expanded.begin(request, smoke=False)
    with pytest.raises(BudgetExceeded, match="attempts"):
        default.reserve(followup, "default-launcher", "agent.turn_fast")
    for _ in range(120):
        expanded.reserve(followup, "after", "agent.turn_fast")
    with pytest.raises(BudgetExceeded, match="attempts"):
        expanded.reserve(followup, "after", "agent.turn_fast")
    assert expanded.summary()["transport_attempts"] == 360


def test_expanded_transport_budget_preserves_smoke_spend_and_repro_caps(tmp_path):
    from mo_api.tests.evals.experiment_eval_budget import Budget, BudgetExceeded, Limits

    now = [100.0]
    budget = Budget(tmp_path / "shared-budget.sqlite3", attempt_cap=360, now=lambda: now[0])
    request = Limits(max_attempts=360, attempt_cap=360)
    with pytest.raises(ValueError):
        Limits(max_attempts=360, max_cost_usd=2.01, attempt_cap=360)
    with pytest.raises(ValueError):
        Limits(max_attempts=360, wall_time_s=7201, attempt_cap=360)
    smoke = budget.begin(request, smoke=True)
    assert budget.remaining(smoke) == 1800
    with pytest.raises(BudgetExceeded, match="smoke_cost"):
        budget.reserve(smoke, "smoke", "agent.turn_fast", estimated_ceiling=0.51)
    for _ in range(60):
        send = budget.reserve(smoke, "smoke", "agent.turn_fast")
        budget.record(send, "response_recorded", usage=None, cost=0)
    with pytest.raises(BudgetExceeded, match="smoke_attempts"):
        budget.reserve(smoke, "smoke", "agent.turn_fast")
    now[0] += 60
    budget.finish(smoke, successful=True)
    batch = budget.begin(request, smoke=False)
    assert budget.remaining(batch) == 7140
    with pytest.raises(BudgetExceeded, match="cost"):
        budget.reserve(batch, "language", "agent.turn_fast", estimated_ceiling=2.01)
    for _ in range(30):
        budget.reserve(batch, "repro:journey", "agent.turn_fast")
    with pytest.raises(BudgetExceeded, match="repro_model_calls"):
        budget.reserve(batch, "repro:journey", "agent.turn_fast")
    for _ in range(12):
        budget.reserve_command(batch, "repro:journey")
    with pytest.raises(BudgetExceeded, match="repro_commands"):
        budget.reserve_command(batch, "repro:journey")


def test_eval_launcher_and_runner_accept_explicit_capacity_without_starting_network(tmp_path, monkeypatch, capsys):
    import uvicorn

    from mo_api.tests.evals import run_experiment_eval as runner, serve_experiment_eval as launcher

    def no_network(*args, **kwargs):
        pytest.fail("capacity preflight should not open a socket")

    monkeypatch.setattr(socket, "socket", no_network)
    out = tmp_path / "after"
    out.mkdir()
    monkeypatch.setattr(launcher, "_configure", lambda _root, out, **kwargs: out)
    monkeypatch.setattr(launcher, "code_identity", lambda _root: {})
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: None)
    seen = []
    monkeypatch.setattr(launcher, "wrap_app", lambda _app, budget, _marker, _identity, **kwargs: seen.append(budget))
    cli = ["--live", "--out", str(out)]
    assert launcher.main(cli) == 0
    assert launcher.main([*cli, "--attempt-cap", "360"]) == 0
    assert [budget.attempt_cap for budget in seen] == [240, 360]
    assert {budget.path for budget in seen} == {out.parent / "shared-budget.sqlite3"}
    assert runner.main(["--dry-run", "--suite", "language", "--max-attempts", "360"]) == 0
    limits = json.loads(capsys.readouterr().out)["budget"]
    assert limits["total"]["max_attempts"] == 240
    assert limits["effective"] == {"max_attempts": 360, "max_cost_usd": 2.0, "wall_time_s": 7200}


@pytest.mark.asyncio
async def test_evaluation_control_rejects_extended_request_without_opt_in(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from mo_api.adapters.model_gateway import gateway as gateway_module, profiles as profiles_module
    from mo_api.tests.evals import serve_experiment_eval as launcher
    from mo_api.tests.evals.experiment_eval_budget import Budget, Limits

    store = SimpleNamespace(roles={"fast": "test-fast", "thinking": "test-thinking"})
    gateway = gateway_module.ModelGateway(store)
    monkeypatch.setattr(profiles_module, "get_profile_store", lambda: store)
    monkeypatch.setattr(gateway_module, "get_model_gateway", lambda: gateway)
    monkeypatch.setattr(launcher, "_budgeted_commands", lambda *args, **kwargs: None)
    ledger = tmp_path / "shared-budget.sqlite3"
    default = Budget(ledger)
    smoke = default.begin(Limits(), smoke=True)
    send = default.reserve(smoke, "smoke", "agent.turn_fast")
    default.record(send, "response_recorded", usage=None, cost=None)
    default.finish(smoke, successful=True)

    marker = {"token": "local", "instance": "instance", "stage": "after"}
    headers = {"X-Experiment-Token": "local"}
    request = {"limits": {"max_attempts": 360, "max_cost_usd": 2.0, "wall_time_s": 7200}, "smoke": False}
    app = launcher.wrap_app(FastAPI(), default, marker, {})
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://isolated") as client:
        status = await client.get("/_experiment_eval/status", headers=headers)
        assert status.json()["attempt_cap"] == 240
        denied = await client.post("/_experiment_eval/begin", headers=headers, json=request)
        assert denied.status_code == 409 and denied.json()["error"] == "attempt_cap_not_enabled"

    expanded = Budget(ledger, attempt_cap=360)
    app = launcher.wrap_app(FastAPI(), expanded, marker, {})
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://isolated") as client:
        status = await client.get("/_experiment_eval/status", headers=headers)
        assert status.json()["attempt_cap"] == 360
        allowed = await client.post("/_experiment_eval/begin", headers=headers, json=request)
        assert allowed.status_code == 200
        assert expanded.remaining(allowed.json()["batch"]) > 0
    assert expanded.summary()["transport_attempts"] == 1


def test_budget_checks_spend_wall_time_and_smoke_before_sending(tmp_path):
    from mo_api.tests.evals.experiment_eval_budget import Budget, BudgetExceeded, Limits

    now = [100.0]
    budget = Budget(tmp_path / "budget.sqlite3", now=lambda: now[0])
    limits = Limits(max_attempts=10, max_cost_usd=0.1, wall_time_s=60)
    with pytest.raises(BudgetExceeded, match="smoke"):
        budget.begin(limits, smoke=False)
    batch = budget.begin(limits, smoke=True)
    first = budget.reserve(batch, "first", "agent.turn_fast")
    budget.record(first, "response_recorded", usage={"prompt_tokens": 5}, cost=0.1)
    with pytest.raises(BudgetExceeded, match="cost"):
        budget.reserve(batch, "first", "agent.turn_fast")
    now[0] += 60
    with pytest.raises(BudgetExceeded, match="wall_time"):
        budget.reserve(batch, "first", "agent.turn_fast")
    assert budget.summary()["transport_attempts"] == 1


def test_projected_cost_reserves_inflight_work_before_next_send(tmp_path):
    from mo_api.tests.evals.experiment_eval_budget import Budget, BudgetExceeded, Limits

    budget = Budget(tmp_path / "budget.sqlite3")
    batch = budget.begin(Limits(max_cost_usd=0.1), smoke=True)
    first = budget.reserve(batch, "first", "agent.turn_fast", estimated_ceiling=0.08)
    with pytest.raises(BudgetExceeded, match="cost"):
        budget.reserve(batch, "second", "agent.turn_fast", estimated_ceiling=0.03)
    budget.record(first, "response_recorded", usage={"prompt_tokens": 100}, cost=0.01)
    assert budget.reserve(batch, "second", "agent.turn_fast", estimated_ceiling=0.03)


def test_isolated_base_rejects_production_port_and_remote_host():
    from mo_api.tests.evals.run_experiment_eval import isolated_base

    for address in ("http://localhost:8000", "https://example.test:18120", "http://127.0.0.1:18120/path"):
        with pytest.raises(ValueError, match="isolated"):
            isolated_base(address)
    assert isolated_base("http://127.0.0.1:18120/") == "http://127.0.0.1:18120"


def test_repro_commands_are_reserved_before_spawn_and_share_attempt_budget(tmp_path):
    from mo_api.tests.evals.experiment_eval_budget import Budget, BudgetExceeded, Limits

    ledger = tmp_path / "budget.sqlite3"
    budget = Budget(ledger)
    batch = budget.begin(Limits(), smoke=True)
    for _ in range(11):
        budget.reserve_command(batch, "repro:attempt")
    transport = budget.reserve(batch, "repro:attempt", "agent.turn_fast")
    budget.record(transport, "response_recorded", usage=None, cost=None)
    budget.finish(batch, successful=True)
    new_batch = Budget(ledger).begin(Limits(), smoke=False)
    budget.reserve_command(new_batch, "repro:attempt")
    with pytest.raises(BudgetExceeded, match="repro_commands"):
        budget.reserve_command(new_batch, "repro:attempt")


@pytest.mark.asyncio
async def test_isolated_wrapper_checks_gateway_transport_and_never_accepts_missing_scope(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from mo_api.adapters.model_gateway import gateway as gateway_module, profiles as profiles_module
    from mo_api.tests.evals.experiment_eval_budget import Budget, BudgetExceeded
    from mo_api.tests.evals import serve_experiment_eval as service

    budget = Budget(tmp_path / "budget.sqlite3")
    store = SimpleNamespace(roles={"fast": "eval-fast", "thinking": "eval-thinking"})
    gateway = gateway_module.ModelGateway(store)
    monkeypatch.setattr(profiles_module, "get_profile_store", lambda: store)
    monkeypatch.setattr(gateway_module, "get_model_gateway", lambda: gateway)
    monkeypatch.setattr(service, "_budgeted_commands", lambda *_args, **_kwargs: None)
    app = FastAPI()
    sends = []

    @app.post("/api/conversations/example")
    async def exercise():
        for attempt in (1, 2):
            try:
                gateway._note_transport("start", attempt)
            except BudgetExceeded as exc:
                return {"reason": str(exc)}
            sends.append(attempt)
            gateway_module.note_provider_response(response_arrived=True, token_usage=None)
            gateway._note_transport("response_recorded", attempt)
        return {"reason": "should have stopped"}

    wrapped = service.wrap_app(app, budget, {"token": "secret", "instance": "one", "stage": "after"}, {})
    async with AsyncClient(transport=ASGITransport(app=wrapped), base_url="http://local.test") as api:
        rejected = await api.post("/api/conversations/example")
        assert rejected.status_code == 403 and not sends
        headers = {"X-Experiment-Token": "secret"}
        response = await api.post("/_experiment_eval/begin", headers=headers, json={
            "smoke": True, "limits": {"max_attempts": 1, "max_cost_usd": 0.5, "wall_time_s": 60},
        })
        attempt = "a" * 32
        headers.update({"X-Experiment-Batch": response.json()["batch"], "X-Experiment-Attempt": attempt})
        result = await api.post("/api/conversations/example", headers=headers)

    assert result.json() == {"reason": "attempts"}
    assert sends == [1]
    assert budget.for_attempt(attempt) == [
        {"recipe": None, "phase": "response_recorded", "usage": None, "cost": None},
    ]


def test_repro_journey_waits_for_matching_manual_plan_review(tmp_path):
    from mo_api.tests.evals.experiment_eval_journeys import _resume

    calls = []
    fingerprint = "a" * 64
    plan = {
        "version": 2, "hash": fingerprint,
        "source_manifest_hash": "b" * 64,
        "target_source_hashes": {"target.py": "d" * 64},
        "environment": {"python": {"version": "3.13.7", "executable": r"D:\private\python.exe", "sha256": "c" * 64,
                                   "base": {"path": r"D:\private\base\python.exe", "sha256": "e" * 64}}},
        "target": {
            "argv": [r"D:\private\python.exe", "target.py", "--api-key", "sk-private12345678901234567890"],
            "cwd": ".", "source_ref": "README.md", "source_files": ["README.md", "target.py"],
            "expected_exit_code": 0, "stdout_regex": "^sample_count=4$", "metrics": [{"name": "sample_count", "value": 4}],
        },
        "authorization": {"additional_commands_require_approval": True, "agent_scope": "workspace-write",
                          "private_key": "unused"},
        "notes": "private notes shouldn't be copied",
    }

    class Api:
        def call(self, method, path, body=None):
            calls.append((method, path, body))
            return {"id": "run", "status": "approved" if method == "POST" else "awaiting_approval", "plan": plan}

    status, evidence = _resume(
        Api(), {"actions": [{"action": "approve"}], "approved_plan_hashes": ["old-plan"]},
        tmp_path / "journey.json", tmp_path, {"run_id": "run", "index": 0},
    )
    assert status == "incomplete" and evidence["plan_hash"] == fingerprint
    assert calls == [("GET", "/repro/runs/run", None)]
    view = evidence["plan"]
    assert view["target"]["argv"][:2] == ["python.exe", "target.py"]
    assert view["target"]["stdout_regex"] == "^sample_count=4$"
    assert view["target"]["metrics"] == [{"name": "sample_count", "value": 4}]
    assert view["target"]["expected_exit_code"] == 0
    assert view["target_source_hashes"] == {"target.py": "d" * 64}
    assert view["authorization"]["additional_commands_require_approval"] is True
    assert view["environment"]["python_sha256"] == "c" * 64
    assert view["environment"]["base_python_sha256"] == "e" * 64
    assert "sk-private" not in str(view) and "D:\\private" not in str(view) and "unused" not in str(view)

    calls.clear()
    _resume(Api(), {"actions": [{"action": "approve"}], "approved_plan_hashes": [fingerprint]},
            tmp_path / "journey.json", tmp_path, {"run_id": "run", "index": 0})
    assert calls == [("GET", "/repro/runs/run", None),
                     ("POST", "/repro/runs/run/plan/approve", {"plan_version": 2, "plan_hash": fingerprint})]


def test_runner_refuses_linked_output_without_mutating_original(tmp_path):
    import os

    from mo_api.tests.evals.experiment_eval_files import replace_record
    from mo_api.tests.evals.experiment_eval_journeys import _save
    from mo_api.tests.evals.run_experiment_eval import _write_review_table, append_attempt, main

    external = tmp_path / "external.txt"
    external.write_bytes(b"existing data")
    out = tmp_path / "run"
    out.mkdir()
    alias = out / "attempts.jsonl"
    os.link(external, alias)
    with pytest.raises(ValueError, match="linked"):
        append_attempt(out, {"attempt_id": "a", "sample_id": "s", "round": 1, "status": "failed"}, _IDENTITY)
    assert external.read_bytes() == b"existing data"
    alias.unlink()

    os.link(external, out / "review-table.md")
    with pytest.raises(ValueError, match="linked"):
        _write_review_table(out, {"cases": []})
    os.link(external, out / "summary.json")
    with pytest.raises(ValueError, match="linked"):
        replace_record(out / "summary.json", "{}\n")
    os.link(external, out / "journey.json")
    with pytest.raises(ValueError, match="linked"):
        _save(out / "journey.json", {"run_id": "example"})
    assert external.read_bytes() == b"existing data"

    safe = tmp_path / "explicit-local-output"
    append_attempt(safe, {"attempt_id": "b", "sample_id": "s", "round": 1, "status": "failed"}, _IDENTITY)
    assert main(["--summarize", "--out", str(safe)]) == 0


def test_journey_state_replacement_does_not_write_to_legacy_temp_alias(tmp_path):
    import os

    from mo_api.tests.evals.experiment_eval_journeys import _save

    external = tmp_path / "external.txt"
    external.write_bytes(b"untouched")
    os.link(external, tmp_path / "journey.tmp")
    _save(tmp_path / "journey.json", {"run_id": "example"})
    assert json.loads((tmp_path / "journey.json").read_text(encoding="utf-8")) == {"run_id": "example"}
    assert external.read_bytes() == b"untouched"


@pytest.mark.asyncio
async def test_content_setup_uses_production_revision_and_proposal_stage(client):
    import asyncio

    from mo_api.tests.evals.run_experiment_eval import _prepare_content_sample

    loop = asyncio.get_running_loop()

    class Api:
        def call(self, method, path, body=None):
            response = asyncio.run_coroutine_threadsafe(client.request(method, path, json=body), loop).result(timeout=20)
            assert response.is_success, response.text
            return response.json()

    for case, channel in (("metrics-known", "chat"), ("design-known", "proposal"), ("progress-variant", "proposal")):
        sample = {"id": case, "channel": channel, "source": "已完成实验的可引用材料。", "prompt": "核对这次实验"}
        if case == "progress-variant":
            from mo_api.tests.evals.run_experiment_eval import _fixture

            sample = next(item for item in _fixture()["cases"] if item["id"] == case)
        notebook_id, source = await asyncio.to_thread(_prepare_content_sample, Api(), sample)
        assert source["ref"] == "S1"
        if channel == "chat":
            settings = (await client.get(f"/api/notebooks/{notebook_id}/settings")).json()
            assert settings["response_length"] == "shorter" and settings["revision"] == 2
        else:
            proposal = (await client.get(f"/api/proposals/{notebook_id}")).json()
            assert proposal["stage"] == ("intake" if case == "progress-variant" else "converge")
            assert not proposal["gate"]["ok"]


def test_proposal_clarification_card_can_be_reviewed_without_assistant_text(monkeypatch):
    from mo_api.tests.evals import run_experiment_eval as runner

    monkeypatch.setattr(runner, "_prepare_content_sample", lambda *_: ("example", {"ref": "S1"}))
    monkeypatch.setattr(runner, "_poll", lambda api, callback: callback())

    class Api:
        attempt = "sample"

        def call(self, method, path, body=None):
            if method == "POST":
                return {"turn_id": "current"}
            if path == "/api/conversations/example":
                return {"status": "ready"}
            if path.startswith("/api/conversations/example/messages"):
                return {"items": [{"role": "assistant", "turn_id": "other", "content": "earlier turn"}]}
            assert path == "/api/proposals/example"
            return {"stage": "intake", "frontier": {"open": True, "questions": [{
                "id": "i1-1", "question": "两个计时是否都包含建索引？", "options": ["包含", "不包含"],
                "recommended_answer": "补测端到端时长", "why": r"读取 D:\private\data.csv", "private": "unused",
            }]}}

    result = runner._content_sample(Api(), {"channel": "proposal", "prompt": "需要的话问一个条件"})
    assert result["content"] == ""
    cards = result["proposal"]["open_questions"]
    assert [item["question"] for item in cards] == ["两个计时是否都包含建索引？"]
    assert "private" not in str(cards) and "unused" not in str(cards)


def test_live_all_refuses_missing_manifest_before_opening_http(tmp_path, monkeypatch):
    from mo_api.tests.evals import run_experiment_eval as runner

    def no_network(*args, **kwargs):
        pytest.fail("incomplete all suite should never start HTTP")

    monkeypatch.setattr(socket, "socket", no_network)
    with pytest.raises(SystemExit) as error:
        runner.main(["--live", "--suite", "all", "--out", str(tmp_path)])
    assert error.value.code == 2


def test_live_all_refuses_incomplete_manifest_before_opening_http(tmp_path, monkeypatch, capsys):
    from mo_api.tests.evals import run_experiment_eval as runner

    def no_network(*args, **kwargs):
        pytest.fail("an incomplete Repro manifest must be rejected before HTTP")

    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(socket, "socket", no_network)
    manifest = tmp_path / "repro-targets.json"
    manifest.write_text('{"journeys":[]}', encoding="utf-8")
    assert runner.main(["--live", "--suite", "all", "--out", str(tmp_path / "output" / "after"),
                        "--repro-targets", str(manifest)]) == 1
    assert "manifest must cover all journey types" in capsys.readouterr().err


def test_failed_smoke_accounting_cannot_unlock_final_batch(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from mo_api.tests.evals import run_experiment_eval as runner

    monkeypatch.setattr(runner, "ROOT", tmp_path)
    out = tmp_path / "output" / "after"
    out.mkdir(parents=True)
    base_url = "http://127.0.0.1:18120"
    (out / "isolated-server.json").write_text(json.dumps({
        "base_url": base_url, "stage": "after", "instance": "instance", "output": str(out), "token": "ignored",
    }), encoding="utf-8")
    finish_calls = []

    class Api:
        def __init__(self, base, token):
            pass

        def call(self, method, path, body=None, *, control=False):
            if path.endswith("/status"):
                return {"instance": "instance", "stage": "after", "code": {}}
            if path.endswith("/begin"):
                return {"batch": "smoke", "remaining": 60}
            if path.endswith("/finish"):
                finish_calls.append(body)
                raise RuntimeError("finish_failed")
            raise TimeoutError("transport_record_unavailable")

    monkeypatch.setattr(runner, "Api", Api)
    monkeypatch.setattr(runner, "_content_sample", lambda *_: {"content": "test"})
    args = SimpleNamespace(base_url=base_url, out=out, stage="after", smoke=True, suite="language", limits=runner.Limits())
    with pytest.raises(TimeoutError, match="transport_record_unavailable"):
        runner._live(args, runner._fixture())
    assert finish_calls == [{"successful": False}]
    assert (out / "inflight.json").exists()


@pytest.mark.asyncio
async def test_repro_operator_scopes_exact_command_and_uses_production_approval_route(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from mo_api.adapters.model_gateway import gateway as gateway_module, profiles as profiles_module
    from mo_api.kernel.permissions import broker as broker_module
    from mo_api.kernel.permissions.approvals import ApprovalRequest
    from mo_api.main import create_app
    from mo_api.repro import service as repro_service
    from mo_api.tests.evals import serve_experiment_eval as service
    from mo_api.tests.evals.experiment_eval_budget import Budget

    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    store = SimpleNamespace(roles={"fast": "eval-fast", "thinking": "eval-thinking"})
    gateway = gateway_module.ModelGateway(store)
    monkeypatch.setattr(profiles_module, "get_profile_store", lambda: store)
    monkeypatch.setattr(gateway_module, "get_model_gateway", lambda: gateway)
    monkeypatch.setattr(service, "_budgeted_commands", lambda *_args, **_kwargs: None)
    broker = broker_module.ApprovalBroker(timeout=10)
    monkeypatch.setattr(broker_module, "get_broker", lambda: broker)
    run_id, session_id = "1" * 12, "session-current"
    run = SimpleNamespace(status="running", session=SimpleNamespace(id=session_id))
    monkeypatch.setattr(repro_service, "get_repro_service", lambda: SimpleNamespace(get=lambda _run_id: run))

    app = FastAPI()
    route = next(item for item in create_app().routes if item.path == "/kernel/approvals/{approval_id}")
    app.add_api_route(route.path, route.endpoint, methods=route.methods)

    @app.post("/repro/runs")
    async def create_fixture_run():
        return {"id": run_id, "status": "awaiting_approval"}

    @app.post("/repro/runs/{candidate}/execute")
    async def execute_fixture_run(candidate: str):
        return {"id": candidate, "status": "running"}

    budget = Budget(tmp_path / "budget.sqlite3")
    wrapped = service.wrap_app(app, budget, {"token": "marker", "instance": "one", "stage": "after"}, {})
    endpoint = f"/_experiment_eval/repro/{run_id}/approvals"
    async with AsyncClient(transport=ASGITransport(app=wrapped), base_url="http://local.test") as api:
        headers = {"X-Experiment-Token": "marker"}
        batch = await api.post("/_experiment_eval/begin", headers=headers, json={
            "smoke": True, "limits": {"max_attempts": 2, "max_cost_usd": 0.5, "wall_time_s": 60},
        })
        attempt = "repro:" + "a" * 32
        headers.update({"X-Experiment-Batch": batch.json()["batch"], "X-Experiment-Attempt": attempt})
        assert (await api.post("/repro/runs", headers=headers)).status_code == 200
        wrong = {**headers, "X-Experiment-Attempt": "repro:" + "b" * 32}
        assert (await api.post(f"/repro/runs/{run_id}/execute", headers=wrong)).status_code == 403
        assert (await api.post(f"/repro/runs/{run_id}/execute", headers=headers)).status_code == 200
        assert Budget(budget.path).owns_repro_run("one", attempt, run_id)

        first = ApprovalRequest(session_id, "run_and_verify", detail={"argv": ["python", "-m", "pip", "install", "fixture"]})
        second = ApprovalRequest(session_id, "run_and_verify", detail={"argv": ["python", "fixture.py"]})
        unrelated = ApprovalRequest("session-other", "run_and_verify", detail={"argv": ["python", "another.py"]})
        pending = [asyncio.create_task(broker.answer(request)) for request in (first, second, unrelated)]
        try:
            await asyncio.sleep(0)
            listed = (await api.get(endpoint, headers=headers)).json()["items"]
            assert {row["id"] for row in listed} == {first.id, second.id}
            fingerprint = next(row["fingerprint"] for row in listed if row["id"] == first.id)
            assert (await api.get(endpoint, headers={**headers, "X-Experiment-Token": "wrong"})).status_code == 403
            assert (await api.get(endpoint, headers={**headers, "X-Experiment-Attempt": "repro:" + "b" * 32})).status_code == 403
            assert (await api.get(endpoint, headers={**headers, "X-Experiment-Batch": "stale"})).status_code == 403
            assert (await api.post(f"/kernel/approvals/{first.id}", headers=headers, json={"outcome": "allowed-once"})).status_code == 403
            assert (await api.post(f"{endpoint}/{first.id}", headers=headers,
                                   json={"fingerprint": "f" * 64, "decision": "yes"})).status_code == 409
            assert (await api.post(f"{endpoint}/{unrelated.id}", headers=headers,
                                   json={"fingerprint": fingerprint, "decision": "yes"})).status_code == 409
            assert (await api.post(f"{endpoint}/{first.id}", headers=headers,
                                   json={"fingerprint": fingerprint, "decision": "yes"})).json() == {"ok": True}
            assert await pending[0] == "allowed-once"
            assert (await api.post(f"{endpoint}/{first.id}", headers=headers,
                                   json={"fingerprint": fingerprint, "decision": "yes"})).status_code == 409
            second_fingerprint = next(row["fingerprint"] for row in listed if row["id"] == second.id)
            assert (await api.post(f"{endpoint}/{second.id}", headers=headers,
                                   json={"fingerprint": second_fingerprint, "decision": "deny"})).json() == {"ok": True}
            assert await pending[1] == "rejected"
            assert not pending[2].done()
            budget.finish(batch.json()["batch"], successful=False)
            new_batch = await api.post("/_experiment_eval/begin", headers=headers, json={
                "smoke": True, "limits": {"max_attempts": 2, "max_cost_usd": 0.5, "wall_time_s": 60},
            })
            assert (await api.get(endpoint, headers={**headers, "X-Experiment-Batch": new_batch.json()["batch"]})).status_code == 403
        finally:
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)


def test_operator_cli_needs_explicit_decision_and_uses_same_journey_attempt(tmp_path, monkeypatch, capsys):
    from mo_api.tests.evals import run_experiment_eval as runner

    monkeypatch.setattr(runner, "ROOT", tmp_path)
    out = tmp_path / "output" / "after"
    state = out / "journeys" / "fixture.json"
    state.parent.mkdir(parents=True)
    attempt = "repro:" + "c" * 32
    run_id = "2" * 12
    state.write_text(json.dumps({"attempt_id": attempt, "run_id": run_id}), encoding="utf-8")
    (out / "isolated-server.json").write_text(json.dumps({
        "base_url": "http://127.0.0.1:18120", "stage": "after", "output": str(out), "instance": "fixture", "token": "secret",
    }), encoding="utf-8")
    (out / "active-batch.json").write_text(json.dumps({"instance": "fixture", "batch": "batch"}), encoding="utf-8")
    calls = []

    class Api:
        def __init__(self, base, token):
            assert token == "secret"

        def call(self, method, path, body=None, *, control=False):
            calls.append((self.batch, self.attempt, method, path, body, control))
            return {"ok": True}

    monkeypatch.setattr(runner, "Api", Api)
    options = ["--out", str(out), "--journey", "fixture"]
    approval = "a" * 32
    fingerprint = "b" * 64
    assert runner.main(["--decide-approval", approval, *options]) == 1 and not calls
    assert runner.main(["--pending-approvals", *options]) == 0
    assert runner.main(["--decide-approval", approval, "--fingerprint", fingerprint, "--decision", "deny", *options]) == 0
    endpoint = f"/_experiment_eval/repro/{run_id}/approvals"
    assert calls == [
        ("batch", attempt, "GET", endpoint, None, True),
        ("batch", attempt, "POST", f"{endpoint}/{approval}", {"decision": "deny", "fingerprint": fingerprint}, True),
    ]
    assert "secret" not in capsys.readouterr().out


@pytest.mark.asyncio
async def test_isolated_preview_accepts_only_unlinked_reviewed_local_fixture_paths(tmp_path, monkeypatch):
    import stat
    from pathlib import Path
    from types import SimpleNamespace

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from mo_api.adapters.model_gateway import gateway as gateway_module, profiles as profiles_module
    from mo_api.tests.evals import serve_experiment_eval as service
    from mo_api.tests.evals.experiment_eval_budget import Budget, Limits

    fixtures = tmp_path / "fixtures"
    accepted_path = fixtures / "reviewed"
    linked = fixtures / "linked"
    outside = tmp_path / "outside"
    for path in (accepted_path, linked, outside):
        path.mkdir(parents=True)
    lstat = Path.lstat

    def marked_link(path, *args, **kwargs):
        if Path(path) == linked:
            return SimpleNamespace(st_mode=stat.S_IFLNK, st_file_attributes=0)
        return lstat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", marked_link)
    store = SimpleNamespace(roles={"fast": "eval-fast", "thinking": "eval-thinking"})
    gateway = gateway_module.ModelGateway(store)
    monkeypatch.setattr(profiles_module, "get_profile_store", lambda: store)
    monkeypatch.setattr(gateway_module, "get_model_gateway", lambda: gateway)
    monkeypatch.setattr(service, "_budgeted_commands", lambda *_args, **_kwargs: None)

    app = FastAPI()
    received = []

    @app.post("/repro/sources/preview")
    async def preview(body: dict):
        received.append(body)
        return {"ok": True}

    budget = Budget(tmp_path / "budget.sqlite3")
    headers = {
        "X-Experiment-Token": "marker",
        "X-Experiment-Batch": budget.begin(Limits(), smoke=True),
        "X-Experiment-Attempt": "repro:" + "f" * 32,
    }
    wrapped = service.wrap_app(app, budget, {
        "token": "marker", "instance": "one", "stage": "after", "output": str(tmp_path / "after"),
    }, {})
    async with AsyncClient(transport=ASGITransport(app=wrapped), base_url="http://local.test") as api:
        endpoint = "/repro/sources/preview"
        invalid = [{"repo_url": "https://example.test/repo"}, {"path": str(outside)}, {"path": str(fixtures)},
                   {"path": str(linked)}, {"path": str(fixtures / ".." / "outside")}]
        for payload in invalid:
            assert (await api.post(endpoint, headers=headers, json=payload)).status_code == 403, payload
        payload = {"path": str(accepted_path)}
        assert (await api.post(endpoint, headers=headers, json=payload)).json() == {"ok": True}
    assert received == [payload]
