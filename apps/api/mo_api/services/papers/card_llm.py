"""One strict card-extraction call per paper. No quote checking and no live model."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from mo_api.models.mechanism import TokenUsage
from mo_api.models.paper import PaperRecord
from mo_api.services.lenient_json import load_lenient
from mo_api.services.mechanism.llm import _object, _usage

logger = logging.getLogger(__name__)

_PROMPT_PATH = Path(__file__).resolve().parent.parent.parent / "prompts" / "papers" / "extract_card.md"
_STRING = {"type": "string"}
_FIELD_KEYS = ("problem", "method", "rationale", "setup", "limitations")
_SUB_KEYS = ("text", "quote", "section")
_NUMBER_KEYS = ("metric", "value", "setting", "quote", "model", "dataset")
_LIMITS = {
    "text": 400,
    "quote": 300,
    "section": 40,
    "metric": 60,
    "value": 40,
    "setting": 160,
    "model": 80,
    "dataset": 80,
    "paper_type": 40,
    "evaluated_model": 80,
}
_ROLE_ZH = {
    "original": "原始论文",
    "survey": "综述",
    "benchmark": "基准评测",
    "application": "应用案例",
    "related": "相关工作",
}


def _field_schema() -> dict:
    return _object({key: _STRING for key in _SUB_KEYS})


def _number_schema() -> dict:
    return _object({key: _STRING for key in _NUMBER_KEYS})


CARD_SCHEMA: dict = _object(
    {
        "problem": _field_schema(),
        "method": _field_schema(),
        "rationale": _field_schema(),
        "setup": _field_schema(),
        "limitations": _field_schema(),
        "key_numbers": {"type": "array", "items": _number_schema()},
        "paper_type": _STRING,
        "evaluated_model": _STRING,
        "dataset": _STRING,
        "claims": {"type": "array", "items": _field_schema()},
    }
)


@dataclass
class CardDraft:
    raw: dict
    finish_reason: str | None
    usage: TokenUsage
    error: str | None = None


def load_prompt() -> str:
    return _PROMPT_PATH.read_text(encoding="utf-8")


def build_card_messages(
    record: PaperRecord,
    role: str,
    repo_names: list[str],
    excerpts: str,
) -> list[dict]:
    payload = {
        "title": record.title,
        "year": record.year,
        "role": role,
        "role_zh": _ROLE_ZH.get(role, role),
        "repos": list(repo_names),
        "excerpts": excerpts,
    }
    return [
        {"role": "system", "content": load_prompt()},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def parse_card(text: str, finish_reason: str | None) -> tuple[dict, str | None]:
    truncated = finish_reason == "length"
    try:
        value, _repaired = load_lenient(text or "")
    except ValueError:
        return {}, "TRUNCATED" if truncated else "PARSE_FAILED"
    if not isinstance(value, dict):
        return {}, "TRUNCATED" if truncated else "PARSE_FAILED"
    return _normalize(value), "TRUNCATED" if truncated else None


async def extract_card(gateway, record: PaperRecord, role: str, repo_names: list[str], excerpts: str) -> CardDraft:
    """One gateway call. Any exception becomes MODEL_ERROR and is not retried."""
    messages = build_card_messages(record, role, repo_names, excerpts)
    try:
        reply = await gateway.complete_recipe_structured(
            "paper.extract_card",
            messages,
            tool_name="fill_paper_card",
            schema=CARD_SCHEMA,
        )
    except Exception:
        logger.info("paper card extract failed")
        return CardDraft(raw={}, finish_reason=None, usage=TokenUsage(), error="MODEL_ERROR")
    raw, error = parse_card(getattr(reply, "text", "") or "", getattr(reply, "finish_reason", None))
    return CardDraft(
        raw=raw,
        finish_reason=getattr(reply, "finish_reason", None),
        usage=_usage(reply),
        error=error,
    )


def _normalize(value: dict) -> dict:
    raw: dict = {}
    for key in _FIELD_KEYS:
        raw[key] = _normalize_field(value.get(key))
    numbers = value.get("key_numbers")
    cleaned: list[dict] = []
    if isinstance(numbers, list):
        for item in numbers[:5]:
            cleaned.append(_normalize_number(item))
    raw["key_numbers"] = cleaned
    for key in ("paper_type", "evaluated_model", "dataset"):
        raw[key] = _clip(value.get(key), _LIMITS.get(key, 80))
    claims = value.get("claims")
    raw["claims"] = [_normalize_field(item) for item in claims[:4]] if isinstance(claims, list) else []
    return raw


def _normalize_field(value: object) -> dict:
    source = value if isinstance(value, dict) else {}
    return {key: _clip(source.get(key), _LIMITS[key]) for key in _SUB_KEYS}


def _normalize_number(value: object) -> dict:
    source = value if isinstance(value, dict) else {}
    return {key: _clip(source.get(key), _LIMITS[key]) for key in _NUMBER_KEYS}


def _clip(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return value[:limit]
