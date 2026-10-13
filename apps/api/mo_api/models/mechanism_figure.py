"""Paper-style mechanism figure layout. The server owns every coordinate."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .mechanism import Phase, StepStatus


class FigureCell(BaseModel):
    """One step box. ``lines`` is already wrapped and has at most two entries."""

    step_id: str
    repo_index: int
    order: int
    lines: list[str]
    status: StepStatus
    x: int
    y: int
    w: int
    h: int


class FigureRow(BaseModel):
    """One grid row. Cells line up across repositories; ``None`` means no counterpart."""

    index: int
    y: int
    h: int
    cells: list[FigureCell | None]
    diff: bool


class FigureEdge(BaseModel):
    """A vertical arrow or a loop drawn in the right-hand lane."""

    kind: Literal["next", "loop"]
    repo_index: int
    source: str
    target: str
    d: str
    label: str | None = None


class FigureLayout(BaseModel):
    """Integer-pixel layout for one phase. The same object feeds SVG and the page."""

    figure_id: str
    number: str
    caption: str
    columns: list[str]
    width: int
    height: int
    rows: list[FigureRow]
    edges: list[FigureEdge] = Field(default_factory=list)
    desc: str


class MechanismFigure(BaseModel):
    """One phase figure: shared layout plus the export SVG filled in later."""

    phase: Phase
    layout: FigureLayout
    svg: str
