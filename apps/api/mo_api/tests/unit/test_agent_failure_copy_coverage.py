"""Every turn-level failure code the runtime/policy can raise has Chinese copy."""

from __future__ import annotations

import re
from pathlib import Path

from mo_api.services.agent_failure_presentation import _FAILURES, failure_presentation

AGENTS = Path(__file__).resolve().parents[2] / "agents"
HAN = re.compile(r"[\u3400-\u9fff]")


def _fail_codes() -> set[str]:
    codes: set[str] = set()
    for path in AGENTS.rglob("*.py"):
        codes |= set(re.findall(r'_fail\(\s*\w+,\s*"([A-Z_]+)"', path.read_text()))
    return codes


def test_every_fail_code_has_chinese_copy() -> None:
    codes = _fail_codes() | {"TOOL_CALL_LIMIT_REACHED"}
    assert "TOOL_CALL_LIMIT_REACHED" in codes and len(codes) >= 4
    missing = sorted(code for code in codes if code not in _FAILURES)
    assert not missing, missing
    for code in codes:
        shown = failure_presentation("t", code)
        assert HAN.search(shown.message) and "本轮研究未能完成" not in shown.message


def test_runtime_refusals_carry_user_copy() -> None:
    from mo_api.agents.runtime import _USER_COPY

    source = (AGENTS / "runtime.py").read_text() + (AGENTS / "policy.py").read_text()
    raised = set(re.findall(r'code="([A-Z_]+)"', source))
    missing = sorted(c for c in raised if c not in _USER_COPY and c not in {"TOOL_NOT_ALLOWED"}
                     and c not in {"EVIDENCE_REQUIRED", "RUN_LOG_REQUIRED"})
    assert not missing, missing
