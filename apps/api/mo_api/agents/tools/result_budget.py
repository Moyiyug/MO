"""Cap what a tool result puts into the model context (dsh spill-policy, simplified).

The full result stays on the tool-call row (audit, UI); the TOOL message the model reads
gets a bounded preview plus a note on how to read more.
"""

from __future__ import annotations

import json
from typing import Any

# ~6k tokens of mixed Chinese/English JSON.
MAX_TOOL_CONTEXT_CHARS = 18_000

_READ_MORE = {
    "research_read": "research_read.get_artifact_version (one artifact) or research_read.list_evidence",
    "source_read": "source_read.search_sources with a narrower query",
    "report_manage": "report_manage.get_report for one section",
}


def tool_context_content(tool_name: str, payload: Any, *, max_chars: int = MAX_TOOL_CONTEXT_CHARS) -> str:
    text = json.dumps(payload, ensure_ascii=False)
    if len(text) <= max_chars:
        return text
    head = {k: payload.get(k) for k in ("ok", "task_id", "error") if isinstance(payload, dict) and k in payload}
    hint = _READ_MORE.get(tool_name.split(".", 1)[0], "a narrower call")
    budget = max_chars - 400
    return json.dumps(
        {
            **head,
            "truncated": True,
            "original_chars": len(text),
            "preview": text[:budget],
            "note": f"Result truncated to fit the context. For more detail call {hint}.",
        },
        ensure_ascii=False,
    )
