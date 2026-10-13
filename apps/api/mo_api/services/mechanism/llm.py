"""Prompt text, strict schemas, and fake-gateway-friendly callers. No live model calls."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from ...models.mechanism import MechanismStep, TokenUsage
from ...services.lenient_json import load_lenient
from .repo_map import estimate_tokens
from .trace import TracePlan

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


_STEP_KEYS = (
    "step_id",
    "title",
    "what",
    "inputs",
    "outputs",
    "why",
    "params",
    "chosen_candidate",
)


@dataclass
class ExplainResult:
    by_step: dict[str, dict]
    analogy: str | None
    finish_reason: str | None
    usage: TokenUsage


def _trim_tokens(text: str, budget: int) -> str:
    if estimate_tokens(text) <= budget:
        return text
    low = 0
    high = len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if estimate_tokens(text[:mid]) <= budget:
            low = mid
        else:
            high = mid - 1
    return text[:low]


def build_explain_messages(
    plan: TracePlan,
    *,
    topic: str,
    repo_name: str,
    map_excerpt: str,
    failed: dict[str, list[str]] | None = None,
) -> list[dict]:
    """System prompt plus a JSON user message. A repair round sends only failed steps."""
    chosen = plan.steps
    if failed is not None:
        chosen = [step for step in plan.steps if step.step_id in failed]
    payload: dict = {
        "topic": topic,
        "repo": repo_name,
        "phase": plan.phase,
        "map_excerpt": _trim_tokens(map_excerpt, 800),
        "steps": [
            {
                "step_id": step.step_id,
                "qualname": step.qualname,
                "locations": [location.locator for location in step.locations],
                "excerpt": step.excerpt,
                "params_candidates": step.params_candidates,
                "candidates": step.candidates,
            }
            for step in chosen
        ],
    }
    if failed is not None:
        payload["repair"] = failed
    return [
        {"role": "system", "content": load_prompt("explain_path.v1.md")},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def _complete_step(item: object) -> dict | None:
    if not isinstance(item, dict):
        return None
    if any(key not in item for key in _STEP_KEYS):
        return None
    if not isinstance(item.get("step_id"), str) or not item["step_id"]:
        return None
    return {key: item[key] for key in _STEP_KEYS}


def _scan_objects(text: str) -> list[dict]:
    found: list[dict] = []
    start = None
    depth = 0
    in_string = False
    escape = False
    for index, char in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            if depth == 0:
                start = index
            depth += 1
        elif char == "}" and depth:
            depth -= 1
            if depth == 0 and start is not None:
                try:
                    value = json.loads(text[start : index + 1])
                except json.JSONDecodeError:
                    value = None
                if isinstance(value, dict):
                    found.append(value)
                start = None
    return found


def parse_explain(text: str, finish_reason: str | None) -> tuple[dict[str, dict], str | None]:
    """Keep complete step objects. A cut-off tail does not drop earlier steps."""
    analogy = None
    by_step: dict[str, dict] = {}
    try:
        value, _repaired = load_lenient(text)
    except ValueError:
        value = None
    if isinstance(value, dict):
        if isinstance(value.get("analogy"), str):
            analogy = value["analogy"]
        for item in value.get("steps") or []:
            step = _complete_step(item)
            if step is not None:
                by_step[step["step_id"]] = step
    if finish_reason == "length" or not by_step:
        for item in _scan_objects(text):
            step = _complete_step(item)
            if step is not None and step["step_id"] not in by_step:
                by_step[step["step_id"]] = step
            if analogy is None and isinstance(item.get("analogy"), str):
                analogy = item["analogy"]
    return by_step, analogy


def _usage(reply) -> TokenUsage:
    # TODO: StructuredReply has no usage field. Record zeros until the gateway exposes tokens.
    raw = getattr(reply, "usage", None)
    if raw is None:
        return TokenUsage()
    if isinstance(raw, TokenUsage):
        return raw
    if isinstance(raw, dict):
        return TokenUsage(prompt=int(raw.get("prompt") or 0), completion=int(raw.get("completion") or 0))
    return TokenUsage(
        prompt=int(getattr(raw, "prompt", 0) or 0),
        completion=int(getattr(raw, "completion", 0) or 0),
    )


async def explain_path(
    gateway,
    plan: TracePlan,
    *,
    topic: str,
    repo_name: str,
    map_excerpt: str,
    failed: dict[str, list[str]] | None = None,
) -> ExplainResult:
    messages = build_explain_messages(
        plan,
        topic=topic,
        repo_name=repo_name,
        map_excerpt=map_excerpt,
        failed=failed,
    )
    reply = await gateway.complete_recipe_structured(
        "mechanism.explain_path",
        messages,
        tool_name="explain_path",
        schema=EXPLAIN_PATH_SCHEMA,
    )
    by_step, analogy = parse_explain(reply.text, reply.finish_reason)
    return ExplainResult(
        by_step=by_step,
        analogy=analogy,
        finish_reason=reply.finish_reason,
        usage=_usage(reply),
    )


async def summarize(
    gateway,
    repo_name: str,
    steps: list[MechanismStep],
    params_candidates: list[str],
    topic: str,
) -> dict:
    messages = [
        {"role": "system", "content": load_prompt("summarize.v1.md")},
        {
            "role": "user",
            "content": json.dumps(
                {
                    "topic": topic,
                    "repo": repo_name,
                    "params_candidates": params_candidates,
                    "steps": [step.model_dump() for step in steps],
                },
                ensure_ascii=False,
            ),
        },
    ]
    reply = await gateway.complete_recipe_structured(
        "mechanism.summarize",
        messages,
        tool_name="summarize",
        schema=SUMMARIZE_SCHEMA,
    )
    try:
        value, _repaired = load_lenient(reply.text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}
