"""Strict structured output via a forced tool call (DeepSeek beta ``strict`` mode).

DeepSeek JSON mode only promises *valid JSON*; strict tool calling makes the provider
enforce the schema itself. Strict schemas must be flat-ish: every object lists all its
properties as required, ``additionalProperties: false``, and no min/max length/items
(those checks live in code). See https://api-docs.deepseek.com/guides/tool_calls
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

_UNSUPPORTED = {"minLength", "maxLength", "minItems", "maxItems", "default", "title"}


@dataclass(frozen=True)
class StructuredReply:
    text: str  # the JSON text (tool arguments or message content)
    finish_reason: str | None
    mode: str  # "strict_tool" | "json_object"

    @property
    def truncated(self) -> bool:
        return self.finish_reason in {"length", "max_tokens"}


def beta_base_url(base_url: str | None) -> str:
    base = (base_url or "https://api.deepseek.com").rstrip("/")
    return base if base.endswith("/beta") else base + "/beta"


def strict_tool(name: str, description: str, parameters: dict[str, Any]) -> dict[str, Any]:
    problems = strict_schema_problems(parameters)
    if problems:
        raise ValueError(f"schema is not strict-compatible: {problems[:3]}")
    return {
        "type": "function",
        "function": {"name": name, "strict": True, "description": description, "parameters": parameters},
    }


def strict_schema_problems(schema: Any, path: str = "$") -> list[str]:
    """Static check of the DeepSeek strict-mode rules (unit-tested for every MO schema)."""
    out: list[str] = []
    if isinstance(schema, dict):
        for key in _UNSUPPORTED & set(schema):
            out.append(f"{path}: unsupported {key}")
        if schema.get("type") == "object":
            props = schema.get("properties") or {}
            if schema.get("additionalProperties") is not False:
                out.append(f"{path}: additionalProperties must be false")
            if set(schema.get("required") or []) != set(props):
                out.append(f"{path}: every property must be required")
            for key, sub in props.items():
                out.extend(strict_schema_problems(sub, f"{path}.{key}"))
        if "items" in schema:
            out.extend(strict_schema_problems(schema["items"], f"{path}[]"))
        for index, sub in enumerate(schema.get("anyOf") or []):
            out.extend(strict_schema_problems(sub, f"{path}|{index}"))
    return out


# ---- MO schemas (kept flat: ids + enums, no length bounds) -------------------------
_SENTENCE = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "description": "one Chinese sentence"},
        "slot_ids": {"type": "array", "items": {"type": "string"}, "description": "ids of the slots this sentence states; [] for explanation"},
    },
    "required": ["text", "slot_ids"],
    "additionalProperties": False,
}

SLOT_VERBALIZATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "lead": {"type": "array", "items": _SENTENCE, "description": "at most 3 sentences"},
        "paragraphs": {
            "type": "array",
            "description": "at most 4 paragraphs",
            "items": {
                "type": "object",
                "properties": {"sentences": {"type": "array", "items": _SENTENCE, "description": "at most 8 sentences"}},
                "required": ["sentences"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["lead", "paragraphs"],
    "additionalProperties": False,
}

CLAIM_STANCE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "judgments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "pair_index": {"type": "integer", "minimum": 0},
                    "label": {"type": "string", "enum": ["supports", "refutes", "neutral"]},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                },
                "required": ["pair_index", "label", "confidence"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["judgments"],
    "additionalProperties": False,
}
