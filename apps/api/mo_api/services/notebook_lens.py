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

_OVERRIDE = "本轮明确要求的内容、讲法和长度优先于关注视角，但不得降低证据、引用和审批要求。"
_PRIORITY = (
    "关键事实和实现保证必须限定在来源支持的对象、条件与范围内，并给出有效引用。"
    "区分资料明示、基于资料的推断和改进建议；推断要说明依据及边界，建议不能写成现状。"
    "资料没有提供的设计理由、调用关系、并发保证、性能数值或执行结果，应说明资料不足。"
    "资料明确支持的保证可以解释，但不能扩大到未覆盖的对象或场景。"
)

_LENS_TEXT = {
    "engineering": (
        "围绕用户问题，优先讲清要解决的问题、约束、模块分工和设计取舍，"
        "再用少量关键实现说明这些选择如何落地。"
        "只有资料或明确问题需要时才讨论替代方案；未记载的设计动机不要当成作者事实。"
        "正文少用本仓库的函数名、方法名和类名，改用中文说清它承担的职责（例如“负责逐层下降找入口的那段逻辑”）；"
        "确需定位时在句末只给文件路径、不写行号，整篇回答点名的代码标识符不超过 3 个。"
    ),
    "balanced": (
        "先直接回答用户问题，再把必要的设计背景与关键运行机制连起来解释。"
        "选取足够理解主流程和边界的细节，避免展开无关的方案比较或逐行清单。"
    ),
    "implementation": (
        "围绕相关入口、数据结构、参数、调用顺序与分支边界展开，"
        "用可核对的文件或函数定位佐证，并保留理解这些实现所需的简短背景。"
        "不要为了显得具体而虚构代码位置、调用边或缺失的异常处理。"
    ),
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
