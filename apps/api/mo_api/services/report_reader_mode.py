"""Reader-contract switch. A new operation stores the effective setting; resume keeps that binding."""

from __future__ import annotations

from ..config import get_settings

READER_CONTRACT_MODES = ("legacy", "shadow", "v2")
KNOWN_READER_CONTRACT_VERSIONS = frozenset(
    {"", "reader-support-v1", "reader-support-v2"}
)
POLICY_VERSION = "support-policy-v2"
VALIDATOR_VERSION = "support-validator-v2"


def reader_contract_mode() -> str:
    mode = get_settings().report_reader_contract_mode
    if mode not in READER_CONTRACT_MODES:
        raise RuntimeError("REPORT_READER_CONTRACT_MODE is invalid")
    return mode
