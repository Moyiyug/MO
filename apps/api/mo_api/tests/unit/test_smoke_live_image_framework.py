"""Offline smoke-session rules. This file does not call a live model."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from mo_api.services.smoke_session import (
    ReportObservation,
    SmokeGrant,
    SmokeSession,
    SmokeSessionDamaged,
    evaluate_report_success,
    perform_authorized_action,
)


def _clock(start: datetime):
    current = {"at": start}

    def now() -> datetime:
        return current["at"]

    def advance(**kwargs: int) -> None:
        current["at"] = current["at"] + timedelta(**kwargs)

    return now, advance


def _session(tmp_path, session_id: str = "smoke-1"):
    now, advance = _clock(datetime(2026, 9, 27, tzinfo=timezone.utc))
    session = SmokeSession.open(
        tmp_path / "smoke-remediation",
        session_id,
        clock=now,
        task_id="task-1",
    )
    return session, now, advance


def _qualified(**overrides) -> ReportObservation:
    observation = ReportObservation(
        approved_repo_urls=(
            "https://github.com/keras-team/keras",
            "https://github.com/facebookresearch/detectron2",
            "https://github.com/apple-aiml-research/ml-cvnets",
        ),
        card_identities=(
            ("keras", "card-keras"),
            ("detectron2", "card-detectron2"),
            ("cvnets", "card-cvnets"),
        ),
        published_identities=(
            ("keras", "card-keras"),
            ("detectron2", "card-detectron2"),
            ("cvnets", "card-cvnets"),
        ),
        comparison_repo_urls=(
            "https://github.com/keras-team/keras",
            "https://github.com/facebookresearch/detectron2",
            "https://github.com/apple-aiml-research/ml-cvnets",
        ),
        snapshot_input_fingerprint="sha256:input",
        current_input_fingerprint="sha256:input",
        reader_ready=True,
        critical_issue_count=0,
        evidence_index_readable=True,
        task_status="REPORT_DRAFT",
    )
    for key, value in overrides.items():
        setattr(observation, key, value)
    return observation


def test_api_failure_can_recover_before_the_limit(tmp_path) -> None:
    session, _now, advance = _session(tmp_path)
    session.note_api_down()
    advance(minutes=30)
    assert session.limits() is None
    session.note_api_up()
    advance(minutes=50)
    assert session.limits() is None


def test_consecutive_api_failure_stops_at_sixty_minutes(tmp_path) -> None:
    session, _now, advance = _session(tmp_path)
    session.note_api_down()
    advance(minutes=59)
    assert session.limits() is None
    advance(minutes=1)
    assert session.limits() == "api_failure_limit"


def test_status_flaps_and_repeated_errors_do_not_extend_progress(tmp_path) -> None:
    session, _now, advance = _session(tmp_path)
    session.note_output("snapshot-1")
    advance(minutes=80)
    session.observe_status("WAITING_USER_APPROVAL")
    session.observe_status("EXECUTING")
    session.observe_status("WAITING_USER_APPROVAL")
    session.observe_status("EXECUTING", error_fingerprint="duplicate-json")
    advance(minutes=5)
    session.observe_status("EXECUTING", error_fingerprint="duplicate-json")
    assert session.limits() is None
    advance(minutes=5)
    assert session.limits() == "no_substantive_progress"


def test_a_new_output_is_substantive_progress(tmp_path) -> None:
    session, _now, advance = _session(tmp_path)
    session.note_output("snapshot-1")
    advance(minutes=80)
    session.note_output("snapshot-2")
    advance(minutes=80)
    assert session.limits() is None


def test_restart_keeps_recovery_budget_and_handled_interrupts(tmp_path) -> None:
    session, now, _advance = _session(tmp_path)
    session.record_recovery("interrupt-1")
    session.record_transport()
    session.observe_status("EXECUTING", error_fingerprint="duplicate-json")
    session.charge_task_seconds(600)
    resumed = SmokeSession.open(
        tmp_path / "smoke-remediation",
        "smoke-1",
        clock=now,
        task_id="task-1",
    )
    assert resumed.state.recovery_count == 1
    assert resumed.state.handled_interrupt_ids == ["interrupt-1"]
    assert resumed.state.transport_count == 1
    assert resumed.state.task_seconds_used == 600
    assert resumed.state.issue_fingerprints == ["duplicate-json"]
    assert resumed.state.ledger_ref == "docs/maintenance/smoke-remediation/issues.json"
    resumed.record_recovery("interrupt-1")
    assert resumed.state.recovery_count == 1
    resumed.observe_status("EXECUTING", error_fingerprint="duplicate-json")
    assert resumed.state.issue_fingerprints == ["duplicate-json"]


def test_task_budget_is_separate_from_the_watch_and_needs_approval(tmp_path) -> None:
    session, _now, advance = _session(tmp_path)
    advance(minutes=200)
    assert session.limits() == "no_substantive_progress"
    fresh, _now2, _advance2 = _session(tmp_path, "smoke-budget")
    fresh.charge_task_seconds(120 * 60)
    assert fresh.limits() == "task_budget_requires_approval"
    with pytest.raises(PermissionError):
        fresh.renew_task_budget(approved=False)
    fresh.renew_task_budget(approved=True)
    assert fresh.limits() is None


def test_damaged_middle_does_not_reset_the_budget(tmp_path) -> None:
    session, now, _advance = _session(tmp_path)
    session.record_recovery("interrupt-1")
    session.record_transport()
    path = tmp_path / "smoke-remediation" / "smoke-1" / "events.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[0] = "{not-json"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    before = json.loads(
        (tmp_path / "smoke-remediation" / "smoke-1" / "session.json").read_text(
            encoding="utf-8"
        )
    )
    with pytest.raises(SmokeSessionDamaged):
        SmokeSession.open(tmp_path / "smoke-remediation", "smoke-1", clock=now)
    after = json.loads(
        (tmp_path / "smoke-remediation" / "smoke-1" / "session.json").read_text(
            encoding="utf-8"
        )
    )
    assert after["recovery_count"] == before["recovery_count"] == 1
    assert after["transport_count"] == 1


def test_three_cards_without_comparison_or_ready_snapshot_do_not_pass() -> None:
    missing_comparison = evaluate_report_success(
        _qualified(comparison_repo_urls=(), task_status="REPORT_DRAFT")
    )
    missing_snapshot = evaluate_report_success(
        _qualified(reader_ready=False, task_status="REPORT_DRAFT")
    )
    assert missing_comparison.generation_passed is False
    assert missing_comparison.review_export_passed is False
    assert missing_snapshot.generation_passed is False


def test_generation_pass_does_not_imply_review_export_pass() -> None:
    verdict = evaluate_report_success(_qualified())
    assert verdict.generation_passed is True
    assert verdict.review_export_passed is False
    closed = evaluate_report_success(
        _qualified(review_completed=True, export_completed=True)
    )
    assert closed.generation_passed is True
    assert closed.review_export_passed is True


def test_published_identity_must_match_the_card() -> None:
    verdict = evaluate_report_success(
        _qualified(
            published_identities=(
                ("keras", "other-card"),
                ("detectron2", "card-detectron2"),
                ("cvnets", "card-cvnets"),
            )
        )
    )
    assert verdict.generation_passed is False


def test_startup_and_follow_share_the_api_failure_window(tmp_path) -> None:
    session, _now, advance = _session(tmp_path)
    session.note_startup_failure()
    advance(minutes=40)
    session.note_follow_failure()
    advance(minutes=19)
    assert session.limits() is None
    advance(minutes=1)
    assert session.limits() == "api_failure_limit"


def test_limits_follow_the_configured_windows(tmp_path) -> None:
    now, advance = _clock(datetime(2026, 9, 27, tzinfo=timezone.utc))
    session = SmokeSession.open(
        tmp_path / "smoke-remediation",
        "smoke-short",
        clock=now,
        task_id="task-1",
        api_failure_limit=timedelta(minutes=1),
        no_progress_limit=timedelta(minutes=2),
    )
    session.note_api_down()
    advance(seconds=59)
    assert session.limits() is None
    advance(seconds=1)
    assert session.limits() == "api_failure_limit"


def test_limited_report_cannot_claim_supported() -> None:
    disguised = evaluate_report_success(
        _qualified(
            limited_report=True,
            conclusion_status="supported",
            review_completed=True,
            export_completed=True,
        )
    )
    assert disguised.generation_passed is False
    assert disguised.review_export_passed is False
    honest = evaluate_report_success(
        _qualified(
            limited_report=True,
            conclusion_status="insufficient",
            review_completed=True,
            export_completed=True,
        )
    )
    assert honest.generation_passed is True
    assert honest.review_export_passed is True


def test_durable_mismatch_does_not_reset_the_budget(tmp_path) -> None:
    session, _now, _advance = _session(tmp_path)
    session.record_recovery("interrupt-1")
    path = tmp_path / "smoke-remediation" / "smoke-1" / "session.json"
    before = path.read_text(encoding="utf-8")
    with pytest.raises(SmokeSessionDamaged):
        session.reconcile(task_id="other-task")
    with pytest.raises(SmokeSessionDamaged):
        session.reconcile(task_id="task-1", unknown_paid=True)
    with pytest.raises(SmokeSessionDamaged):
        session.reconcile(task_id="task-1", durable_recovery_count=0)
    assert path.read_text(encoding="utf-8") == before
    assert session.state.recovery_count == 1


def test_wrong_task_does_not_open_or_reset(tmp_path) -> None:
    session, now, _advance = _session(tmp_path)
    session.record_recovery("interrupt-1")
    path = tmp_path / "smoke-remediation" / "smoke-1" / "session.json"
    before = path.read_text(encoding="utf-8")
    with pytest.raises(SmokeSessionDamaged):
        SmokeSession.open(
            tmp_path / "smoke-remediation",
            "smoke-1",
            clock=now,
            task_id="other-task",
        )
    assert path.read_text(encoding="utf-8") == before
    assert session.state.recovery_count == 1


def test_result_summary_survives_restart_and_rejects_secrets(tmp_path) -> None:
    session, now, _advance = _session(tmp_path)
    session.record_result(
        version=2,
        revision=1,
        result_hash="sha256:abc",
        duration_seconds=10,
        call_count=3,
        repair_count=1,
        issue_summary="duplicate json key",
    )
    with pytest.raises(ValueError):
        session.record_result(
            version=2,
            revision=1,
            result_hash="sha256:abc",
            duration_seconds=10,
            call_count=3,
            repair_count=1,
            issue_summary="Bearer secret-token",
        )
    resumed = SmokeSession.open(
        tmp_path / "smoke-remediation",
        "smoke-1",
        clock=now,
        task_id="task-1",
    )
    assert resumed.state.result_version == 2
    assert resumed.state.result_revision == 1
    assert resumed.state.result_hash == "sha256:abc"
    assert resumed.state.call_count == 3
    assert resumed.state.repair_count == 1
    stored = (tmp_path / "smoke-remediation" / "smoke-1" / "session.json").read_text(
        encoding="utf-8"
    )
    assert "Bearer" not in stored
    assert "secret-token" not in stored


def test_confirm_and_export_require_a_grant_and_execute_is_refused() -> None:
    calls: list[str] = []

    def confirm() -> dict[str, bool]:
        calls.append("confirm")
        return {"confirmed": True}

    def export() -> dict[str, bool]:
        calls.append("export")
        return {"exported": True}

    with pytest.raises(PermissionError):
        perform_authorized_action(SmokeGrant(), "export", export)
    with pytest.raises(PermissionError):
        perform_authorized_action(SmokeGrant(confirm=True, export=True), "execute", export)
    assert calls == []
    assert perform_authorized_action(SmokeGrant(confirm=True), "confirm", confirm) == {
        "confirmed": True
    }
    assert perform_authorized_action(SmokeGrant(export=True), "export", export) == {
        "exported": True
    }
    assert calls == ["confirm", "export"]


def _cli():
    import importlib.util

    path = Path(__file__).resolve().parents[5] / "scripts" / "smoke_live_image_framework.py"
    spec = importlib.util.spec_from_file_location("smoke_live_image_framework", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_live_entry_refuses_without_authorization(capsys) -> None:
    cli = _cli()
    assert cli.main([]) == 2
    assert "no existing authorization" in capsys.readouterr().err


def test_authorization_flag_does_not_send_a_model_request(tmp_path, capsys) -> None:
    cli = _cli()
    code = cli.main(
        [
            "--authorize-live",
            "existing-grant",
            "--root",
            str(tmp_path),
            "--task-id",
            "task-1",
        ]
    )
    assert code == 2
    assert "no model request was sent" in capsys.readouterr().err
    assert list(tmp_path.rglob("session.json")) == []


def test_evaluate_three_cards_without_comparison_does_not_pass(tmp_path, capsys) -> None:
    payload = {
        "approved_repo_urls": [
            "https://github.com/keras-team/keras",
            "https://github.com/facebookresearch/detectron2",
            "https://github.com/apple-aiml-research/ml-cvnets",
        ],
        "card_identities": [
            ["keras", "card-keras"],
            ["detectron2", "card-detectron2"],
            ["cvnets", "card-cvnets"],
        ],
        "published_identities": [
            ["keras", "card-keras"],
            ["detectron2", "card-detectron2"],
            ["cvnets", "card-cvnets"],
        ],
        "comparison_repo_urls": [],
        "snapshot_input_fingerprint": "sha256:input",
        "current_input_fingerprint": "sha256:input",
        "reader_ready": True,
        "critical_issue_count": 0,
        "evidence_index_readable": True,
        "task_status": "REPORT_DRAFT",
    }
    path = tmp_path / "observation.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    cli = _cli()
    assert cli.main(["--evaluate", str(path)]) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["generation_passed"] is False
    assert body["review_export_passed"] is False


def test_status_reads_the_same_session_without_resetting_budget(tmp_path, capsys) -> None:
    session, _now, _advance = _session(tmp_path)
    session.record_recovery("interrupt-1")
    cli = _cli()
    code = cli.main(
        [
            "--status",
            "--session-id",
            "smoke-1",
            "--root",
            str(tmp_path / "smoke-remediation"),
            "--task-id",
            "task-1",
        ]
    )
    assert code == 0
    body = json.loads(capsys.readouterr().out)
    assert body["recovery_count"] == 1
    assert body["task_id"] == "task-1"


def test_old_session_file_loads_grant_defaults(tmp_path) -> None:
    now, _advance = _clock(datetime(2026, 9, 27, tzinfo=timezone.utc))
    session = SmokeSession.open(tmp_path / "smoke-remediation", "smoke-old", clock=now)
    directory = tmp_path / "smoke-remediation" / "smoke-old"
    projection = directory / "session.json"
    saved = json.loads(projection.read_text(encoding="utf-8"))
    for key in (
        "create",
        "execute",
        "confirm",
        "export",
        "recovery_categories",
        "logical_budget",
        "transport_budget",
        "approved_repo_urls",
    ):
        saved.pop(key, None)
    projection.write_text(json.dumps(saved), encoding="utf-8")
    events = directory / "events.jsonl"
    if events.exists():
        events.unlink()
    resumed = SmokeSession.open(tmp_path / "smoke-remediation", "smoke-old", clock=now)
    assert resumed.state.create is False
    assert resumed.state.execute is False
    assert resumed.state.confirm is False
    assert resumed.state.export is False
    assert resumed.state.recovery_categories == []
    assert resumed.state.logical_budget == 0
    assert resumed.state.transport_budget == 0
    assert resumed.state.approved_repo_urls == []
    assert resumed.state.session_id == session.session_id
