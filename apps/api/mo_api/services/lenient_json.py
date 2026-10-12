"""Unified lenient JSON loading for model output: json.loads -> json_repair.

``json_repair`` closes truncated arrays/objects and fixes missing commas/quotes, so a
cut-off answer keeps its complete items. Per-item salvage (drop bad items, keep good
ones) is done by the lenient pydantic models that consume the result.
"""

from __future__ import annotations

import json
from typing import Any


def load_lenient(text: str) -> tuple[Any, bool]:
    """Return (value, repaired). Raises ValueError when nothing usable is left."""
    try:
        return json.loads(text), False
    except (json.JSONDecodeError, TypeError):
        pass
    from json_repair import repair_json

    value = repair_json(text or "", return_objects=True, skip_json_loads=True)
    if value in ("", None, [], {}):
        raise ValueError("model output is not repairable JSON")
    return value, True
