"""Serialize a figure layout to a deterministic SVG string. No style sheet."""

from __future__ import annotations

import re
from xml.sax.saxutils import escape

from ...models.mechanism_figure import FigureCell, FigureLayout, FigureRow
from .figure_layout import (
    BOX_PAD_X,
    BOX_PAD_Y,
    COL_GAP,
    COL_W,
    COL_W_SINGLE,
    FONT_PX,
    GUTTER,
    HEADER_H,
    LINE_H,
    LOOP_LANE,
    PAD,
)

INK = "#1f2933"
MUTED = "#6b7280"
LINE = "#9aa5b1"
PAPER = "#ffffff"
DIFF_BAND = "#fbf3e0"
DIFF_MARK = "#9a6b16"
ACCENT = "#2f5d8a"
STROKE = 1.25
DASH = "4 3"
FONT = "'Noto Sans SC','PingFang SC','Microsoft YaHei',sans-serif"
_LEGEND = "── 实线框 已确认　┄ 虚线框 未确认　灰框 仅定位　▒ 差异行"
_DOT_R = 8
_EMPTY_LABEL = "无对应步骤"


def render_svg(layout: FigureLayout) -> str:
    """Return one SVG document. The same layout always produces the same bytes."""
    lines = [_svg_open(layout), *_title_block(layout), *_defs(layout)]
    lines.extend(_header(layout))
    lines.extend(_rows(layout))
    lines.extend(_edges(layout))
    lines.extend(_legend(layout))
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def _esc(value: object) -> str:
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, float):
        text = f"{value:.2f}"
    else:
        text = str(value)
    cleaned = "".join(char for char in text if ord(char) >= 32)
    return escape(cleaned, {'"': "&quot;", "'": "&apos;"})


def _attrs(attrs: dict[str, object]) -> str:
    return " ".join(f'{key}="{_esc(value)}"' for key, value in sorted(attrs.items()))


def _void(name: str, attrs: dict[str, object], indent: int) -> str:
    pad = "  " * indent
    return f"{pad}<{name} {_attrs(attrs)}/>"


def _pair(name: str, attrs: dict[str, object], inner: str, indent: int) -> str:
    pad = "  " * indent
    return f"{pad}<{name} {_attrs(attrs)}>{inner}</{name}>"


def _wrap(name: str, attrs: dict[str, object], children: list[str], indent: int) -> list[str]:
    pad = "  " * indent
    if not children:
        return [_void(name, attrs, indent)]
    body = _attrs(attrs)
    open_tag = f"{pad}<{name} {body}>" if body else f"{pad}<{name}>"
    return [open_tag, *children, f"{pad}</{name}>"]


def _svg_open(layout: FigureLayout) -> str:
    attrs = {
        "aria-labelledby": f"{layout.figure_id}-title {layout.figure_id}-desc",
        "font-family": FONT,
        "font-size": FONT_PX,
        "height": layout.height,
        "role": "img",
        "viewBox": f"0 0 {layout.width} {layout.height}",
        "width": layout.width,
        "xmlns": "http://www.w3.org/2000/svg",
    }
    return f"<svg {_attrs(attrs)}>"


def _title_block(layout: FigureLayout) -> list[str]:
    title = _pair("title", {"id": f"{layout.figure_id}-title"}, _esc(f"{layout.number} {layout.caption}"), 1)
    desc = _pair("desc", {"id": f"{layout.figure_id}-desc"}, _esc(layout.desc), 1)
    return [title, desc]


def _defs(layout: FigureLayout) -> list[str]:
    marker_id = f"{layout.figure_id}-arrow"
    marker = _wrap(
        "marker",
        {
            "id": marker_id,
            "markerHeight": "6",
            "markerWidth": "6",
            "orient": "auto",
            "refX": "6",
            "refY": "3",
            "viewBox": "0 0 6 6",
        },
        [_void("path", {"d": "M0,0 L6,3 L0,6 Z", "fill": LINE}, 3)],
        2,
    )
    return _wrap("defs", {}, marker, 1)


def _header(layout: FigureLayout) -> list[str]:
    children: list[str] = []
    for index, name in enumerate(layout.columns):
        x, _width = _column_box(layout, index)
        children.append(
            _pair(
                "text",
                {
                    "fill": INK,
                    "font-size": FONT_PX,
                    "font-weight": "700",
                    "x": x + BOX_PAD_X,
                    "y": PAD + HEADER_H - 10,
                },
                _esc(name),
                2,
            )
        )
    return _wrap("g", {"class": "mo-fig-header"}, children, 1)


def step_numbers(layout: FigureLayout) -> dict[str, int]:
    """Badge number per step, counted per repo column, so a side with fewer steps
    reads 1, 2, 3 instead of skipping the rows the other repo filled."""
    numbers: dict[str, int] = {}
    counts: dict[int, int] = {}
    for row in layout.rows:
        for index, cell in enumerate(row.cells):
            if cell is None or cell.step_id == "overflow":
                continue
            counts[index] = counts.get(index, 0) + 1
            numbers[cell.step_id] = counts[index]
    return numbers


def _rows(layout: FigureLayout) -> list[str]:
    children: list[str] = []
    numbers = step_numbers(layout)
    for row in layout.rows:
        children.extend(_row(layout, row, numbers))
    return _wrap("g", {"class": "mo-fig-rows"}, children, 1)


def _row(layout: FigureLayout, row: FigureRow, numbers: dict[str, int] | None = None) -> list[str]:
    children: list[str] = []
    if row.diff:
        children.append(
            _void(
                "rect",
                {
                    "class": "mo-fig-diffband",
                    "fill": DIFF_BAND,
                    "height": row.h,
                    "width": layout.width,
                    "x": 0,
                    "y": row.y,
                },
                3,
            )
        )
        children.append(
            _pair(
                "text",
                {
                    "class": "mo-fig-diffmark",
                    "fill": DIFF_MARK,
                    "font-size": FONT_PX,
                    "x": PAD + 16,
                    "y": _text_baseline(row.y, row.h),
                },
                "≠",
                3,
            )
        )
    children.append(
        _pair(
            "text",
            {
                "class": "mo-fig-rowno",
                "fill": MUTED,
                "font-size": FONT_PX,
                "x": PAD + 2,
                "y": _text_baseline(row.y, row.h),
            },
            str(row.index + 1),
            3,
        )
    )
    for index, cell in enumerate(row.cells):
        if cell is None:
            children.extend(_empty(layout, row, index))
        else:
            children.extend(_step(cell, row, (numbers or {}).get(cell.step_id, row.index + 1)))
    return _wrap(
        "g",
        {"class": "mo-fig-row", "data-diff": row.diff, "data-row": row.index},
        children,
        2,
    )


def _step(cell: FigureCell, row: FigureRow, number: int | None = None) -> list[str]:
    stroke = MUTED if cell.status == "template" else INK
    text_fill = MUTED if cell.status == "template" else INK
    dashed = cell.status == "unconfirmed"
    children = [
        _void(
            "rect",
            _box_attrs(cell.x, cell.y, cell.w, cell.h, stroke=stroke, dashed=dashed, rx=4),
            4,
        )
    ]
    if cell.step_id != "overflow":
        cx = cell.x + BOX_PAD_X + _DOT_R
        cy = cell.y + cell.h // 2
        children.append(_void("circle", {"cx": cx, "cy": cy, "fill": ACCENT, "r": _DOT_R}, 4))
        children.append(
            _pair(
                "text",
                {
                    "fill": PAPER,
                    "font-size": 11,
                    "text-anchor": "middle",
                    "x": cx,
                    "y": cy + 4,
                },
                str(number if number is not None else row.index + 1),
                4,
            )
        )
    children.extend(_lines(cell, text_fill))
    return _wrap(
        "g",
        {"class": "mo-fig-step", "data-status": cell.status, "data-step-id": cell.step_id},
        children,
        3,
    )


def _lines(cell: FigureCell, fill: str) -> list[str]:
    x = cell.x + BOX_PAD_X + 24
    y = cell.y + BOX_PAD_Y + FONT_PX
    tspans = []
    for index, line in enumerate(cell.lines):
        tspans.append(
            _pair(
                "tspan",
                {"dy": 0 if index == 0 else LINE_H, "x": x},
                _esc(line),
                5,
            )
        )
    return [
        *_wrap(
            "text",
            {"fill": fill, "font-size": FONT_PX, "x": x, "y": y},
            tspans,
            4,
        )
    ]


def _empty(layout: FigureLayout, row: FigureRow, index: int) -> list[str]:
    x, width = _column_box(layout, index)
    children = [
        _void(
            "line",
            {
                "class": "mo-fig-empty-line",
                "stroke": MUTED,
                "stroke-dasharray": DASH,
                "stroke-width": 1,
                "x1": x + 12,
                "x2": x + width - 12,
                "y1": row.y + row.h // 2,
                "y2": row.y + row.h // 2,
            },
            4,
        ),
        _pair(
            "text",
            {
                "fill": MUTED,
                "font-size": 12,
                "text-anchor": "middle",
                "x": x + width // 2,
                "y": row.y + row.h // 2 - 4,
            },
            _EMPTY_LABEL,
            4,
        ),
    ]
    return _wrap("g", {"class": "mo-fig-empty"}, children, 3)


def _edges(layout: FigureLayout) -> list[str]:
    marker = f"url(#{layout.figure_id}-arrow)"
    children: list[str] = []
    for edge in layout.edges:
        attrs: dict[str, object] = {
            "d": edge.d,
            "fill": "none",
            "marker-end": marker,
            "stroke": LINE,
            "stroke-width": STROKE,
        }
        if edge.kind == "loop":
            attrs["stroke-dasharray"] = DASH
        children.append(_void("path", attrs, 2))
        if edge.label:
            label_x, label_y = _loop_label_point(edge.d)
            children.append(
                _pair(
                    "text",
                    {
                        "fill": MUTED,
                        "font-size": 11,
                        "text-anchor": "middle",
                        "x": label_x,
                        "y": label_y,
                    },
                    _esc(edge.label),
                    2,
                )
            )
    return _wrap("g", {"class": "mo-fig-edges"}, children, 1)


def _legend(layout: FigureLayout) -> list[str]:
    bottom = layout.rows[-1].y + layout.rows[-1].h if layout.rows else PAD + HEADER_H
    text = _pair(
        "text",
        {"fill": MUTED, "font-size": 12, "x": PAD, "y": bottom + 20},
        _esc(_LEGEND),
        2,
    )
    return _wrap("g", {"class": "mo-fig-legend"}, [text], 1)


def _box_attrs(
    x: int, y: int, width: int, height: int, *, stroke: str, dashed: bool, rx: int
) -> dict[str, object]:
    attrs: dict[str, object] = {
        "fill": PAPER,
        "height": height,
        "rx": rx,
        "stroke": stroke,
        "stroke-width": STROKE,
        "width": width,
        "x": x,
        "y": y,
    }
    if dashed:
        attrs["stroke-dasharray"] = DASH
    return attrs


def _column_box(layout: FigureLayout, index: int) -> tuple[int, int]:
    for row in layout.rows:
        if index < len(row.cells) and row.cells[index] is not None:
            cell = row.cells[index]
            assert cell is not None
            return cell.x, cell.w
    count = max(len(layout.columns), 1)
    col_w = COL_W_SINGLE if count == 1 else COL_W
    return PAD + GUTTER + index * (col_w + LOOP_LANE + COL_GAP), col_w


def _text_baseline(y: int, height: int) -> int:
    return y + height // 2 + 4


def _loop_label_point(path: str) -> tuple[int, int]:
    numbers = [int(item) for item in re.findall(r"-?\d+", path)]
    # M right,ys H right+16 V yt H right
    lane_x = numbers[2]
    midpoint = (numbers[1] + numbers[3]) // 2 - 4
    return lane_x, midpoint
