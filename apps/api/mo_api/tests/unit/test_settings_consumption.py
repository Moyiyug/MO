"""Every Settings field is read by production code or listed with a reason."""

from __future__ import annotations

import re
from pathlib import Path

from mo_api.config import Settings

_PACKAGE = Path(__file__).resolve().parents[2]  # .../apps/api/mo_api

# 字段 -> 豁免理由。接线后必须删除对应条目（测试会提示）。
_EXEMPT: dict[str, str] = {
    "cors_allow_origins": "consumed via Settings.cors_origins_list",
    "sandbox_command_whitelist": "consumed via Settings.sandbox_whitelist_entries",
    "runtime_dir": "path normalization only; single runtime root is pending",
    "app_env": "reserved for auth mode (P3-02)",
    "api_base_url": "unused; decide keep or delete",
    "report_narrative_concurrency": "documented but not read; verify and wire or delete",
    "run_agent_live_model_tests": "tests read MO_RUN_AGENT_LIVE_MODEL_TESTS directly",
    "mechanism_explainer": "P4 mechanism explainer; wired in P4-11",
    "mechanism_max_repos": "P4 mechanism explainer; wired in P4-11",
    "mechanism_max_paths": "P4 mechanism explainer; wired in P4-11",
    "mechanism_max_files": "P4 mechanism explainer; wired in P4-11",
    "mechanism_max_functions": "P4 mechanism explainer; wired in P4-11",
    "mechanism_max_steps_per_path": "P4 mechanism explainer; wired in P4-11",
    "mechanism_trace_depth": "P4 mechanism explainer; wired in P4-11",
    "mechanism_max_calls": "P4 mechanism explainer; wired in P4-11",
    "mechanism_signature_map_tokens": "P4 mechanism explainer; wired in P4-11",
    "mechanism_snippet_chars": "P4 mechanism explainer; wired in P4-11",
    "mechanism_entry_overrides": "P4 mechanism explainer; wired in P4-11",
}


def _production_source() -> str:
    parts: list[str] = []
    for path in _PACKAGE.rglob("*.py"):
        rel = path.relative_to(_PACKAGE)
        if rel.parts[0] == "tests" or rel.as_posix() == "config.py":
            continue
        parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def _is_read(field: str, source: str) -> bool:
    return re.search(rf"\b{re.escape(field)}\b", source) is not None


def test_every_setting_is_consumed_or_exempt() -> None:
    source = _production_source()
    missing = [
        name
        for name in Settings.model_fields
        if name not in _EXEMPT and not _is_read(name, source)
    ]
    assert not missing, (
        "Settings fields declared but never read by production code: "
        f"{missing}. Wire them, delete them, or add to _EXEMPT with a reason."
    )


def test_exemptions_are_still_needed() -> None:
    source = _production_source()
    stale = [
        name
        for name in _EXEMPT
        if name in Settings.model_fields and _is_read(name, source)
        and name not in {"cors_allow_origins", "sandbox_command_whitelist"}
    ]
    unknown = [name for name in _EXEMPT if name not in Settings.model_fields]
    assert not stale, f"remove from _EXEMPT, now consumed: {stale}"
    assert not unknown, f"remove from _EXEMPT, field no longer exists: {unknown}"
