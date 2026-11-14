"""Research draft edits and their public projection on a proposal's JSON state."""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal, get_args

from ..models.research_draft import ResearchField, ResearchPatch

RESEARCH_FIELDS = get_args(ResearchField)
FIELD_LABELS = {
    "question": "研究问题", "context": "对象与场景", "hypothesis": "待验证假设",
    "comparison": "比较对象", "metric": "判断依据", "constraints": "资源约束", "open_questions": "待决定",
}
ResearchActor = Literal["user", "assistant"]


def initial_draft(seed: str) -> dict[str, Any]:
    return {
        "version": 0,
        "fields": {
            key: {"value": seed if key == "question" else "", "revision": 0,
                  "pinned": False, "source": "seed", "source_id": None}
            for key in RESEARCH_FIELDS
        },
        "changes": [],
        "suggestions": [],
        "conflicts": [],
    }


def read_draft(state: dict[str, Any], seed: str) -> dict[str, Any]:
    return copy.deepcopy(state["research"]) if "research" in state else initial_draft(seed)


@dataclass
class ResearchEdit:
    draft: dict[str, Any]
    before: dict[str, dict[str, Any]]
    actor: ResearchActor
    reason: str
    source_id: str | None = None
    undoes: str | None = None

    def advance(self) -> tuple[str, dict[str, Any]]:
        """Publish a revision and retain full provenance in its append-only event."""
        revision = self.draft["version"] + 1
        self.draft["version"] = revision
        event_id = uuid.uuid4().hex
        fields = self.draft["fields"]
        for key in self.before:
            fields[key]["revision"] = revision
        change = {
            "id": event_id, "version": revision, "actor": self.actor, "reason": self.reason,
            "fields": {key: {"before": old["value"], "after": fields[key]["value"]} for key, old in self.before.items()},
            "at": datetime.now(timezone.utc).isoformat(),
        }
        if self.before:
            self.draft["changes"] = [*self.draft["changes"], change][-40:]
        return event_id, {**change, "before_fields": self.before, "source_id": self.source_id,
                          "undoes": self.undoes, "conflicts": self.draft["conflicts"]}


def patch_draft(
    draft: dict[str, Any], body: ResearchPatch, *, actor: ResearchActor, source_id: str | None, source_text: str,
) -> ResearchEdit:
    # Automatic updates quote declared conditions. Paraphrases remain editable suggestions.
    source_text = " ".join(source_text.split())
    reason = body.reason.strip() or ("根据讨论整理" if actor == "assistant" else "手动更新")
    suggestions = dict(body.suggested)
    conflicts: list[str] = []
    before: dict[str, dict[str, Any]] = {}
    fields = draft["fields"]
    touched = dict.fromkeys([*body.values, *body.pins])
    for key in touched:
        field = fields[key]
        value = body.values.get(key, field["value"])
        pin = body.pins.get(key, field["pinned"]) if actor == "user" else field["pinned"]
        if value == field["value"] and pin == field["pinned"]:
            continue
        stale = field["revision"] > body.base_version
        if stale or (actor == "assistant" and field["pinned"]):
            conflicts.append(key)
            if actor == "assistant" and value:
                suggestions[key] = value
            continue
        if actor == "assistant" and (not value or " ".join(value.split()) not in source_text):
            if value:
                suggestions[key] = value
            continue
        before[key] = field.copy()
        field["pinned"] = pin
        if value != field["value"]:
            field.update(value=value, source=actor, source_id=source_id)

    prior = [item for item in draft["suggestions"]
             if item["value"] != fields[item["field"]]["value"]
             and (actor == "assistant" or item["field"] not in before)]
    by_field_value = {(item["field"], item["value"]) for item in prior}
    for key, value in suggestions.items():
        if value and value != fields[key]["value"] and (key, value) not in by_field_value:
            prior.append({"id": uuid.uuid4().hex, "field": key, "value": value, "reason": reason, "source_id": source_id})
    draft["suggestions"] = prior[-20:]
    draft["conflicts"] = conflicts
    return ResearchEdit(draft, before, actor, reason, source_id)


def undo_draft(draft: dict[str, Any], *, base_version: int, change_id: str, original: dict[str, Any]) -> ResearchEdit:
    fields = draft["fields"]
    version = original["version"]
    before: dict[str, dict[str, Any]] = {}
    conflicts: list[str] = []
    for key, old in original["before_fields"].items():
        field = fields[key]
        if field["revision"] != version or field["revision"] > base_version:
            conflicts.append(key)
            continue
        before[key] = field
        fields[key] = old.copy()
    draft["conflicts"] = conflicts
    return ResearchEdit(draft, before, "user", "撤销研究摘要变更", undoes=change_id)
