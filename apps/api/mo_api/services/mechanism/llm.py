"""Prompt text and strict schemas for the mechanism explainer. No live model calls."""
from __future__ import annotations

from pathlib import Path

_PROMPT_ROOT = Path(__file__).resolve().parent.parent.parent / "prompts" / "mechanism"

_STRING = {"type": "string"}
_STRINGS = {"type": "array", "items": {"type": "string"}}


def _object(properties: dict) -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }


EXPLAIN_PATH_SCHEMA = _object(
    {
        "analogy": _STRING,
        "steps": {
            "type": "array",
            "items": _object(
                {
                    "step_id": _STRING,
                    "title": _STRING,
                    "what": _STRING,
                    "inputs": _STRINGS,
                    "outputs": _STRINGS,
                    "why": _STRING,
                    "params": _STRINGS,
                    "chosen_candidate": _STRING,
                }
            ),
        },
    }
)

SUMMARIZE_SCHEMA = _object(
    {
        "one_line": _STRING,
        "params": {
            "type": "array",
            "items": _object(
                {
                    "name": _STRING,
                    "meaning": _STRING,
                    "effect_up": _STRING,
                    "effect_down": _STRING,
                    "typical": _STRING,
                }
            ),
        },
        "highlights": {
            "type": "array",
            "items": _object(
                {
                    "title": _STRING,
                    "explanation": _STRING,
                    "step_ids": _STRINGS,
                }
            ),
        },
        "misconceptions": {
            "type": "array",
            "items": _object(
                {
                    "wrong": _STRING,
                    "right": _STRING,
                    "step_ids": _STRINGS,
                }
            ),
        },
    }
)


def load_prompt(name: str) -> str:
    return (_PROMPT_ROOT / name).read_text(encoding="utf-8")
