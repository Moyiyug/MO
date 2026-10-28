"""Result spill: oversized tool output goes to a file; the model sees head+tail+path
(dsh: spill policy). Full output stays readable with the ``read`` tool."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def render(payload: Any) -> str:
    return payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, default=str)


def spill(text: str, *, limit: int, artifact_dir: Path | None, call_id: str,
          head_lines: int = 40, tail_lines: int = 40) -> tuple[str, str | None]:
    """Return (model_text, spill_path). ``spill_path`` is None when nothing spilled."""
    if len(text) <= limit:
        return text, None
    path: Path | None = None
    if artifact_dir is not None:
        artifact_dir.mkdir(parents=True, exist_ok=True)
        path = artifact_dir / f"{call_id}.txt"
        path.write_text(text, encoding="utf-8")
    lines = text.splitlines()
    budget = max(200, limit // 2)
    if len(lines) > head_lines + tail_lines:
        head = "\n".join(lines[:head_lines])[:budget]
        tail = "\n".join(lines[-tail_lines:])[-budget:]
    else:
        head, tail = text[:budget], text[-budget:]
    where = f"full output saved to {path}" if path else "full output not saved"
    note = (f"\n… [{len(text)} chars, {len(lines)} lines total; {where}; "
            f"use the read tool with offset/limit to see more] …\n")
    return head + note + tail, str(path) if path else None
