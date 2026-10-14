"""Reader-facing repo summary text without ingest bookkeeping lines."""
from __future__ import annotations

import re

_RAW_SUMMARY_LINE = re.compile(
    r"^\s*(MO_TRIMMED:|Repository:|Commit:|Branch:|Tag:|Subpath:|Directory:|"
    r"Files analyzed:|Estimated tokens:)",
    re.I,
)


def readable_summary(text: str | None) -> str:
    """Drop gitingest/MO bookkeeping lines (trim counts, commit, token estimate)."""
    lines = [
        line
        for line in (text or "").splitlines()
        if line.strip() and not _RAW_SUMMARY_LINE.match(line)
    ]
    return "\n".join(lines).strip()
