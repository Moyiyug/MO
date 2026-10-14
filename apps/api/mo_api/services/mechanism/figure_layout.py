"""Fixed-grid layout for a mechanism figure. No font engine and no network."""

from __future__ import annotations

import re

from ...models.mechanism import (
    MechanismExplainer,
    MechanismPath,
    MechanismStep,
    Phase,
    PhaseAlignment,
)
from ...models.mechanism_figure import (
    FigureCell,
    FigureEdge,
    FigureLayout,
    FigureRow,
    MechanismFigure,
)

FONT_PX = 13
LINE_H = 18
PAD = 24
GUTTER = 28
COL_W = 260
COL_W_SINGLE = 360
COL_GAP = 48
HEADER_H = 32
BOX_PAD_X = 12
BOX_PAD_Y = 10
ROW_GAP = 20
LOOP_LANE = 24
MAX_LINES = 2
MAX_ROWS = 16
FIGURE_CHAPTER = "4"
# 24px is reserved for the step-number dot inside the box.
_DOT_W = 24
_ASCII_WORD = re.compile(r"[A-Za-z0-9_.:]+")
_OVERFLOW_ID = "overflow"

PHASE_LABEL: dict[Phase, str] = {
    "build": "建索引",
    "query": "查询",
    "train": "训练",
    "predict": "预测",
    "forward": "前向计算",
    "load": "加载模型",
    "generate": "生成推理",
    "persist": "持久化",
    "other": "其他",
}


def _round_mul(px: int, numer: int, denom: int) -> int:
    """round(px * numer / denom) without binary float. Half rounds away from zero."""
    return (px * numer + denom // 2) // denom


ASCII_PX = _round_mul(FONT_PX, 6, 10)  # round(FONT_PX * 0.6) == 8
SPACE_PX = _round_mul(FONT_PX, 3, 10)  # round(FONT_PX * 0.3) == 4


def text_width(text: str) -> int:
    """CJK and every other non-space glyph use FONT_PX. ASCII letters and digits are narrower."""
    width = 0
    for char in text:
        if char == " ":
            width += SPACE_PX
        elif char.isascii() and char.isalnum():
            width += ASCII_PX
        else:
            width += FONT_PX
    return width


def content_max_width(col_w: int) -> int:
    """Width available for a title after box padding and the number dot."""
    return col_w - 2 * BOX_PAD_X - _DOT_W


def wrap(title: str, max_w: int) -> list[str]:
    """Wrap a title. ASCII words stay whole unless the word itself is wider than the line."""
    tokens = _tokens(title)
    if not tokens or max_w <= 0:
        return [""]
    lines = [""]
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == " " and lines[-1] == "":
            index += 1
            continue
        if text_width(lines[-1] + token) <= max_w:
            lines[-1] += token
            index += 1
            continue
        if lines[-1] != "" and len(lines) < MAX_LINES:
            lines[-1] = lines[-1].rstrip(" ")
            lines.append("")
            continue
        if lines[-1] == "":
            cut, rest = _split_to_width(token, max_w)
            lines[-1] = cut
            if rest:
                tokens[index] = rest
            else:
                index += 1
            if _has_visible(tokens, index) and len(lines) >= MAX_LINES:
                lines[-1] = _fit_ellipsis(lines[-1], max_w)
                return _nonempty(lines)
            if rest and len(lines) < MAX_LINES:
                lines.append("")
            continue
        if _has_visible(tokens, index):
            lines[-1] = _fit_ellipsis(lines[-1], max_w)
        return _nonempty(lines)
    return _nonempty(lines)


def layout_figure(
    paths: list[MechanismPath],
    columns: list[str],
    *,
    alignment: PhaseAlignment | None = None,
    number: int = 1,
) -> FigureLayout:
    """Lay out one phase. Two repositories share a row per alignment pair."""
    if not paths:
        raise ValueError("layout_figure requires a path")
    chosen = paths[:2]
    names = list(columns[: len(chosen)])
    while len(names) < len(chosen):
        names.append(chosen[len(names)].path_id)
    n_cols = len(chosen)
    col_w = COL_W_SINGLE if n_cols == 1 else COL_W
    max_w = content_max_width(col_w)
    step_rows = _step_rows(chosen, alignment)
    note = _overflow_note(step_rows)
    visible = step_rows[: MAX_ROWS - 1] if note else step_rows
    phase = alignment.phase if alignment is not None else chosen[0].phase

    rows: list[FigureRow] = []
    y = PAD + HEADER_H
    for index, steps in enumerate(visible):
        row, y = _place_row(index, steps, names_count=n_cols, col_w=col_w, max_w=max_w, y=y)
        rows.append(row)
    if note:
        row, y = _place_note(len(rows), note, n_cols, col_w, max_w, y)
        rows.append(row)

    cells_by_id = {
        cell.step_id: cell
        for row in rows
        for cell in row.cells
        if cell is not None and cell.step_id != _OVERFLOW_ID
    }
    edges = _next_edges(rows) + _loop_edges(chosen, cells_by_id)
    bottom = rows[-1].y + rows[-1].h if rows else y
    return FigureLayout(
        figure_id=f"fig-{FIGURE_CHAPTER}-{number}",
        number=f"图 {FIGURE_CHAPTER}-{number}",
        caption=_caption(names, phase),
        columns=names,
        width=_figure_width(n_cols, col_w),
        height=bottom + PAD + 28,
        rows=rows,
        edges=edges,
        desc=_describe(names, visible, [row.diff for row in rows[: len(visible)]]),
    )


def build_figures(explainer: MechanismExplainer) -> list[MechanismFigure]:
    """One figure per aligned phase, numbered in that phase order."""
    from .align import align_phases
    from .figure_svg import render_svg

    # Snapshots stored before the order fix can hold out-of-order pairs; re-pair those.
    alignments = explainer.alignments
    if explainer.repos and not all(_ordered(item, explainer) for item in alignments):
        alignments = align_phases(explainer.repos)
    figures: list[MechanismFigure] = []
    number = 1
    for alignment in alignments:
        paths: list[MechanismPath] = []
        names: list[str] = []
        for repo in explainer.repos[:2]:
            path = next((item for item in repo.paths if item.phase == alignment.phase), None)
            if path is None or not path.steps:
                continue
            paths.append(path)
            names.append(repo.repo_name)
        if not paths:
            continue
        layout = layout_figure(paths, names, alignment=alignment, number=number)
        figures.append(
            MechanismFigure(phase=alignment.phase, layout=layout, svg=render_svg(layout))
        )
        number += 1
    return figures


def _ordered(alignment: PhaseAlignment, explainer: MechanismExplainer) -> bool:
    for column in (0, 1):
        if column >= len(explainer.repos):
            continue
        orders = {
            step.step_id: step.order
            for path in explainer.repos[column].paths
            if path.phase == alignment.phase
            for step in path.steps
        }
        seq = [orders.get(pair[column]) for pair in alignment.step_pairs if pair[column]]
        seq = [value for value in seq if value is not None]
        if seq != sorted(seq):
            return False
    return True


def _tokens(title: str) -> list[str]:
    cleaned = "".join(char for char in title if ord(char) >= 32)
    tokens: list[str] = []
    cursor = 0
    while cursor < len(cleaned):
        match = _ASCII_WORD.match(cleaned, cursor)
        if match:
            tokens.append(match.group())
            cursor = match.end()
            continue
        tokens.append(cleaned[cursor])
        cursor += 1
    return tokens


def _split_to_width(token: str, max_w: int) -> tuple[str, str]:
    width = 0
    for index, char in enumerate(token):
        char_w = text_width(char)
        if width + char_w > max_w:
            if index == 0:
                return token[:1], token[1:]
            return token[:index], token[index:]
        width += char_w
    return token, ""


def _fit_ellipsis(line: str, max_w: int) -> str:
    ellipsis = "…"
    extra = text_width(ellipsis)
    line = line.rstrip(" ")
    while line and text_width(line) + extra > max_w:
        line = line[:-1].rstrip(" ")
    return f"{line}{ellipsis}"


def _has_visible(tokens: list[str], index: int) -> bool:
    return any(token.strip(" ") for token in tokens[index:])


def _nonempty(lines: list[str]) -> list[str]:
    kept = [line for line in lines if line][:MAX_LINES]
    return kept or [""]


def _step_rows(
    paths: list[MechanismPath], alignment: PhaseAlignment | None
) -> list[list[MechanismStep | None]]:
    if len(paths) == 1:
        steps = sorted(paths[0].steps, key=lambda step: (step.order, step.step_id))
        return [[step] for step in steps]
    by_id = [{step.step_id: step for step in path.steps} for path in paths]
    pairs = alignment.step_pairs if alignment is not None else []
    rows: list[list[MechanismStep | None]] = []
    for left_id, right_id in pairs:
        left = by_id[0].get(left_id) if left_id else None
        right = by_id[1].get(right_id) if right_id and len(by_id) > 1 else None
        rows.append([left, right])
    return rows


def _overflow_note(rows: list[list[MechanismStep | None]]) -> str | None:
    if len(rows) <= MAX_ROWS:
        return None
    hidden = rows[MAX_ROWS - 1 :]
    count = sum(1 for row in hidden for step in row if step is not None)
    return f"…其余{count}步见下方步骤表"


def _display_title(step: MechanismStep) -> str:
    if step.status == "unconfirmed" and not step.title.endswith("（未确认）"):
        return f"{step.title}（未确认）"
    return step.title


def _place_row(
    index: int,
    steps: list[MechanismStep | None],
    *,
    names_count: int,
    col_w: int,
    max_w: int,
    y: int,
) -> tuple[FigureRow, int]:
    wrapped: list[list[str] | None] = []
    for step in steps:
        wrapped.append(None if step is None else wrap(_display_title(step), max_w))
    line_count = max((len(lines) for lines in wrapped if lines is not None), default=1)
    height = line_count * LINE_H + 2 * BOX_PAD_Y
    cells: list[FigureCell | None] = []
    for repo_index, step in enumerate(steps):
        lines = wrapped[repo_index]
        if step is None or lines is None:
            cells.append(None)
            continue
        cells.append(
            FigureCell(
                step_id=step.step_id,
                repo_index=repo_index,
                order=step.order,
                lines=lines,
                status=step.status,
                x=_x_col(repo_index, col_w),
                y=y,
                w=col_w,
                h=height,
            )
        )
    while len(cells) < names_count:
        cells.append(None)
    row = FigureRow(index=index, y=y, h=height, cells=cells, diff=_is_diff(steps))
    return row, y + height + ROW_GAP


def _place_note(
    index: int, note: str, n_cols: int, col_w: int, max_w: int, y: int
) -> tuple[FigureRow, int]:
    lines = wrap(note, max_w)
    height = len(lines) * LINE_H + 2 * BOX_PAD_Y
    cell = FigureCell(
        step_id=_OVERFLOW_ID,
        repo_index=0,
        order=0,
        lines=lines,
        status="template",
        x=_x_col(0, col_w),
        y=y,
        w=col_w,
        h=height,
    )
    cells: list[FigureCell | None] = [cell]
    cells.extend([None] * (n_cols - 1))
    row = FigureRow(index=index, y=y, h=height, cells=cells, diff=False)
    return row, y + height + ROW_GAP


def _is_diff(steps: list[MechanismStep | None]) -> bool:
    """One side missing, different confirmation, or different implementation language."""
    if len(steps) < 2:
        return False
    left, right = steps[0], steps[1]
    if (left is None) != (right is None):
        return True
    if left is None or right is None:
        return False
    if left.status != right.status:
        return True
    return _language(left) != _language(right)


def _language(step: MechanismStep) -> str:
    if not step.locations:
        return ""
    return step.locations[0].language


def _x_col(index: int, col_w: int) -> int:
    return PAD + GUTTER + index * (col_w + LOOP_LANE + COL_GAP)


def _figure_width(n_cols: int, col_w: int) -> int:
    return PAD * 2 + GUTTER + n_cols * (col_w + LOOP_LANE) + (n_cols - 1) * COL_GAP


def _caption(names: list[str], phase: Phase) -> str:
    label = PHASE_LABEL.get(phase, PHASE_LABEL["other"])
    if len(names) >= 2:
        return f"{names[0]} 与 {names[1]}：{label}流程"
    return f"{names[0]}：{label}流程"


def _next_edges(rows: list[FigureRow]) -> list[FigureEdge]:
    if not rows:
        return []
    edges: list[FigureEdge] = []
    column_count = len(rows[0].cells)
    for repo_index in range(column_count):
        previous: FigureCell | None = None
        for row in rows:
            cell = row.cells[repo_index] if repo_index < len(row.cells) else None
            if cell is None or cell.step_id == _OVERFLOW_ID:
                continue
            if previous is not None:
                center = previous.x + previous.w // 2
                edges.append(
                    FigureEdge(
                        kind="next",
                        repo_index=repo_index,
                        source=previous.step_id,
                        target=cell.step_id,
                        d=f"M {center},{previous.y + previous.h} V {cell.y}",
                        label=None,
                    )
                )
            previous = cell
    return edges


def _loop_edges(
    paths: list[MechanismPath], cells: dict[str, FigureCell]
) -> list[FigureEdge]:
    edges: list[FigureEdge] = []
    for repo_index, path in enumerate(paths):
        for edge in path.edges:
            if edge.kind != "loop":
                continue
            source = cells.get(edge.source)
            target = cells.get(edge.target)
            if source is None or target is None or source.repo_index != repo_index:
                continue
            right = source.x + source.w
            start_y = source.y + source.h // 2
            end_y = target.y + target.h // 2
            edges.append(
                FigureEdge(
                    kind="loop",
                    repo_index=repo_index,
                    source=edge.source,
                    target=edge.target,
                    d=f"M {right},{start_y} H {right + 16} V {end_y} H {right}",
                    label="循环",
                )
            )
    return edges


def _describe(
    names: list[str],
    rows: list[list[MechanismStep | None]],
    diffs: list[bool],
) -> str:
    parts: list[str] = []
    for index, name in enumerate(names):
        titles = [
            _display_title(row[index])
            for row in rows
            if index < len(row) and row[index] is not None
        ]
        side = ""
        if len(names) == 2:
            side = "左栏 " if index == 0 else "右栏 "
        body = "；".join(f"{number} {title}" for number, title in enumerate(titles, start=1))
        parts.append(f"{side}{name} 共 {len(titles)} 步：{body}。")
    for index, row in enumerate(rows):
        if index >= len(diffs) or not diffs[index] or len(row) < 2:
            continue
        parts.append(f"第 {index + 1} 行两者不同：{_diff_reason(names, row)}。")
    return "".join(parts)


def _diff_reason(names: list[str], row: list[MechanismStep | None]) -> str:
    left, right = row[0], row[1]
    if left is None and right is not None:
        return f"{names[0]} 无对应步骤"
    if right is None and left is not None:
        return f"{names[1]} 无对应步骤"
    if left is None or right is None:
        return "无对应步骤"
    if left.status != right.status:
        return "确认程度不同"
    if _language(left) != _language(right):
        return "实现语言不同"
    return "两者不同"
