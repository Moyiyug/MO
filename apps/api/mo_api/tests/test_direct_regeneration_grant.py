from types import SimpleNamespace
from unittest.mock import MagicMock

from mo_api.services import report_v3_regeneration as mod


def _svc(get_result=None, get_exc=None):
    svc = object.__new__(next(c for c in vars(mod).values()
                              if isinstance(c, type) and hasattr(c, "_direct_regeneration_grant")))
    svc.session = MagicMock()
    if get_exc:
        svc.session.get.side_effect = get_exc
    else:
        svc.session.get.return_value = get_result
    return svc


REQ = SimpleNamespace(idempotency_key="k1")


def test_no_execution_grant_passthrough():
    assert _svc()._direct_regeneration_grant("t", "section", REQ, None) is None


def test_missing_base_grant_falls_back():
    assert _svc(get_result=None)._direct_regeneration_grant("t", "section", REQ, "g0") == "g0"


def test_error_falls_back_and_rolls_back():
    svc = _svc(get_exc=RuntimeError("boom"))
    assert svc._direct_regeneration_grant("t", "report", REQ, "g0") == "g0"
    svc.session.rollback.assert_called_once()


def test_mints_and_activates_new_grant(monkeypatch):
    from mo_api.services import report_budget
    calls = {}

    def persist(session, **kw):
        calls.update(kw)
        return "g-new"

    monkeypatch.setattr(report_budget, "persist_grant_in_session", persist)
    monkeypatch.setattr(report_budget, "activate_grant_in_session", lambda s, g, t: calls.setdefault("act", g))
    svc = _svc(get_result=SimpleNamespace(plan_version=3, research_fingerprint="fp"))
    assert svc._direct_regeneration_grant("t", "section", REQ, "g0") == "g-new"
    assert calls["source_request_id"] == "direct-regen:t:k1"
    assert calls["mode"] == "regeneration" and calls["act"] == "g-new"
    assert calls["max_logical_calls"] > 0
    svc.session.commit.assert_called_once()
