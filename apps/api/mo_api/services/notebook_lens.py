"""Pure lens snapshot parsing and the fixed per-turn instruction.

Missing or empty stored values are legacy runs: generation treats them as
balanced, and read APIs project them as null. A non-empty illegal value stops
generation and is not shown as a recorded lens.
"""

from __future__ import annotations

from pydantic import ValidationError
from sqlmodel import Session

from ..models.learning_preferences import LensSnapshot
from ..models.notebook import NotebookSettings
from ..storage.agent_tables import NotebookSettingsTable
from .learning_preferences import parse_stored_settings

_OVERRIDE = "如果本轮用户明确要求另一种讲法或长度，服从该要求。"
_PRIORITY = (
    "证据、引用和审批规则不因关注视角放宽。本轮明确要求优先于关注视角。"
    "资料没写的机制、数值、并发保证和吞吐不要写成事实；缺口写明资料不足。"
    "正文不要再附一段 JSON 或 claims。"
    "不要把语言运行时的原子性写成事实或推断。"
)

_LENS_TEXT = {
    "engineering": "优先说明要解决的问题、模块职责、设计理由、替代方案和取舍，再用必要实现佐证。",
    "balanced": "兼顾问题、设计动机、机制与关键实现。",
    "implementation": "优先说明控制流、数据结构、参数、文件/函数定位和边界条件，保留必要设计背景。",
}


class PreferenceSnapshotUnsupported(Exception):
    """A stored snapshot is non-empty but not schema 1."""


def parse_lens_snapshot(raw: object) -> LensSnapshot:
    """Snapshot used to generate. Missing and {} are the legacy balanced run."""

    if raw is None or raw == {}:
        return LensSnapshot()
    if not isinstance(raw, dict) or raw.get("schema_version") != 1 or "lens" not in raw:
        raise PreferenceSnapshotUnsupported()
    try:
        return LensSnapshot.model_validate(raw)
    except ValidationError as exc:
        raise PreferenceSnapshotUnsupported() from exc


def recorded_lens_snapshot(raw: object) -> LensSnapshot | None:
    """Snapshot shown to the user. Unrecorded or unreadable values are null."""

    if raw is None or raw == {} or not isinstance(raw, dict):
        return None
    if raw.get("schema_version") != 1 or "lens" not in raw:
        return None
    try:
        return LensSnapshot.model_validate(raw)
    except ValidationError:
        return None


def render_lens_instruction(snapshot: LensSnapshot) -> str:
    """Fixed tail instruction. No ids, timestamps, or user text."""

    return (
        f"关注视角 schema {snapshot.schema_version}：{snapshot.lens}。"
        f"{_LENS_TEXT[snapshot.lens]}{_OVERRIDE}{_PRIORITY}"
    )


def freeze_preference_snapshot(session: Session, notebook_id: str) -> dict:
    """Effective lens for a new accept. Does not insert a missing settings row."""

    row = session.get(NotebookSettingsTable, notebook_id)
    settings = NotebookSettings() if row is None else parse_stored_settings(row.settings)
    return LensSnapshot(lens=settings.lens).model_dump(mode="json")
