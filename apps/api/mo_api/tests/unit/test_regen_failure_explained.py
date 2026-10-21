"""Regeneration stops name the real cause (budget, lock, evidence gate) in plain Chinese."""
import sqlite3

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from mo_api.agents.runtime import scrub_internal_codes
from mo_api.services import report_budget
from mo_api.services.report_budget import ReportBudgetExceeded, lookup_active_grant_id
from mo_api.services.report_v3_regeneration import _specific_generation_failure


def _wrapped(inner: BaseException) -> BaseException:
    try:
        try:
            raise inner
        except BaseException as exc:
            raise RuntimeError("Reader-ready narrative stage requires review") from exc
    except RuntimeError as outer:
        return outer


def test_missing_grant_is_not_called_exhausted():
    err = _specific_generation_failure(_wrapped(ReportBudgetExceeded("report budget grant is missing")))
    assert err is not None and err.code == "REPORT_BUDGET_UNAVAILABLE"
    assert "没有发出任何模型调用" in err.message and "稍等" in err.next_action


def test_exhausted_budget_names_next_step():
    err = _specific_generation_failure(_wrapped(ReportBudgetExceeded("report budget exhausted")))
    assert err is not None and err.code == "REPORT_BUDGET_EXHAUSTED"
    assert "用完" in err.message and "换一个任务" in err.next_action


def test_evidence_gate_block_is_explained():
    err = _specific_generation_failure(_wrapped(RuntimeError("Reader-ready evidence ledger gate is blocked")))
    assert err is not None and err.code == "REPORT_EVIDENCE_GATE_BLOCKED"
    assert "证据" in err.message and "补一轮证据" in err.next_action


def test_unknown_failure_keeps_generic_code():
    assert _specific_generation_failure(RuntimeError("boom")) is None


def test_new_codes_are_scrubbed_for_users():
    text = scrub_internal_codes("失败：REPORT_EVIDENCE_GATE_BLOCKED / `REPORT_BUDGET_EXHAUSTED`")
    assert "REPORT_" not in text and "证据核对未通过" in text


def test_grant_lookup_retries_a_locked_database(tmp_path, monkeypatch):
    path = tmp_path / "g.db"
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE execution_start_intents (task_id TEXT, status TEXT, approved_budget_id TEXT, requested_at TEXT)"
    )
    con.execute("INSERT INTO execution_start_intents VALUES ('t', 'claimed', 'grant-1', '2026-10-17')")
    con.commit(); con.close()
    engine = create_engine(f"sqlite:///{path}")
    real_connect = engine.connect
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise OperationalError("SELECT", {}, sqlite3.OperationalError("database is locked"))
        return real_connect()

    monkeypatch.setattr(engine, "connect", flaky)
    monkeypatch.setattr(report_budget, "_GRANT_LOOKUP_BACKOFF_SECONDS", 0)
    assert lookup_active_grant_id(engine, "t") == "grant-1"
    assert calls["n"] == 2


def test_grant_lookup_missing_table_is_none(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    assert lookup_active_grant_id(engine, "t") is None
