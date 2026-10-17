"""Markdown for a mechanism explainer. Figures and mermaid are optional."""

from __future__ import annotations

import base64
import re
from collections.abc import Callable

from ..models.mechanism import (
    CodeLocation,
    MechanismExplainer,
    MechanismPath,
    MechanismStep,
    RepoMechanism,
    UncoveredItem,
)
from ..models.mechanism_figure import MechanismFigure
from .mechanism.figure_layout import build_figures

_SHOWN = {"ok", "partial"}
_SVG_LIMIT = 200 * 1024
_CAPTION_TAIL = "实线框为已确认步骤，虚线框为未确认，底色行表示两者在这一步不同。"
_MERMAID_DROP = str.maketrans("", "", "\"[]{}<>|")
_REASON = {
    "cap_files": "超出文件上限",
    "cap_functions": "超出函数上限",
    "side_branch": "旁支，暂不展开",
    "parse_failed": "解析失败",
    "binding_unresolved": "未能从 Python 追到实现",
}


def render_mechanism_markdown(
    explainer: MechanismExplainer,
    *,
    safe: Callable[[str], str],
    figure_md: Callable[[str], str] | None = None,
) -> str | None:
    """Render the chapter that sits after research landscape. None when there is nothing to show."""
    repos = [repo for repo in explainer.repos if repo.status in _SHOWN]
    if not repos:
        return None
    blocks = [
        "## 它内部怎么运作",
        "",
        "> 由程序沿代码追踪核心路径，每一步都标出代码位置。标“未确认”的步骤是按名称推断的。",
    ]
    drawn_by_phase = {} if figure_md is not None else _figures_by_phase(explainer)
    for phase in _phases(explainer, repos):
        if figure_md is not None:
            figure = figure_md(phase)
            if figure and figure.strip():
                blocks.extend(["", figure.strip()])
            continue
        drawn = drawn_by_phase.get(phase)
        if drawn is None:
            continue
        piece = figure_markdown(drawn)
        if _mermaid_enabled():
            details = _mermaid_details(explainer, phase)
            if details:
                piece = f"{piece}\n\n{details}"
        blocks.extend(["", piece])
    for repo in repos:
        blocks.extend(["", _repo_heading(repo, safe)])
        for path in repo.paths:
            blocks.extend(["", f"#### {safe(path.title)}", "", _step_table(path, safe)])
        blocks.extend(_repo_notes(repo, safe))
    return "\n".join(blocks).strip()


def figure_markdown(fig: MechanismFigure) -> str:
    """Embed one figure as a data URI, then the caption that sits under it."""
    number = fig.layout.number
    caption = fig.layout.caption
    note = f"*{number}　{caption}。{_CAPTION_TAIL}*"
    raw = fig.svg.encode("utf-8")
    if len(raw) > _SVG_LIMIT:
        return f"{note}\n\n图过大，见网页版。"
    payload = base64.b64encode(raw).decode("ascii")
    alt = f"{number} {caption}"
    return f"![{alt}](data:image/svg+xml;base64,{payload})\n\n{note}"


def _figures_by_phase(explainer: MechanismExplainer) -> dict[str, MechanismFigure]:
    return {figure.phase: figure for figure in build_figures(explainer)}


def _mermaid_details(explainer: MechanismExplainer, phase: str) -> str:
    chunks: list[str] = []
    for repo in explainer.repos:
        if repo.status not in _SHOWN:
            continue
        for path in repo.paths:
            if path.phase != phase or not path.steps:
                continue
            chunks.append(f"```mermaid\n{_mermaid_for_path(path)}\n```")
    if not chunks:
        return ""
    body = "\n\n".join(chunks)
    return f"<details><summary>流程图文本（mermaid）</summary>\n\n{body}\n\n</details>"


def _mermaid_for_path(path: MechanismPath) -> str:
    """Fallback diagram. Labels drop quotes and box characters and stay within 20 characters."""
    ids = {step.step_id: f"s{step.order}" for step in path.steps}
    lines = ["flowchart TD"]
    for step in path.steps:
        lines.append(f'    {ids[step.step_id]}["{_mermaid_label(step.title)}"]')
    for edge in path.edges:
        source = ids.get(edge.source)
        target = ids.get(edge.target)
        if source and target:
            lines.append(f"    {source} --> {target}")
    return "\n".join(lines)


def _mermaid_label(text: str) -> str:
    cleaned = " ".join(text.translate(_MERMAID_DROP).split())
    return (cleaned[:20] or "step")


def _phases(explainer: MechanismExplainer, repos: list[RepoMechanism]) -> list[str]:
    present: list[str] = []
    for repo in repos:
        for path in repo.paths:
            if path.phase not in present:
                present.append(path.phase)
    ordered: list[str] = []
    for row in explainer.alignments:
        if row.phase in present and row.phase not in ordered:
            ordered.append(row.phase)
    for phase in present:
        if phase not in ordered:
            ordered.append(phase)
    return ordered


def _repo_heading(repo: RepoMechanism, safe: Callable[[str], str]) -> str:
    name = safe(repo.repo_name)
    if repo.one_line:
        return f"### {name}：{safe(repo.one_line)}"
    return f"### {name}"


def _step_table(path: MechanismPath, safe: Callable[[str], str]) -> str:
    rows = [
        "| 步骤 | 做什么 | 为什么这样设计 | 代码位置 |",
        "| --- | --- | --- | --- |",
    ]
    for step in path.steps:
        title = safe(step.title)
        if step.status == "unconfirmed":
            title = f"{title}（未确认）"
        why = "—" if step.status == "template" else _cell(step.why, safe)
        rows.append(
            f"| {_cell(title, lambda value: value)} | {_cell(step.what, safe)} | {why} | {_cell(_locations(step), safe)} |"
        )
    return "\n".join(rows)


def _repo_notes(repo: RepoMechanism, safe: Callable[[str], str]) -> list[str]:
    lines: list[str] = []
    if repo.params:
        lines.extend(["", "**关键参数**", ""])
        for card in repo.params:
            typical = f"；典型值 {safe(card.typical)}" if card.typical else ""
            value = (card.typical or "").strip()
            if not value or any(ch.isdigit() for ch in value):
                effect = f"；调大{safe(card.effect_up)}；调小{safe(card.effect_down)}"
            elif value.lower() in {"true", "false", "on", "off", "是", "否", "开", "关", "开启", "关闭"}:
                effect = f"；开启{safe(card.effect_up)}；关闭{safe(card.effect_down)}"
            else:
                effect = f"；影响：{safe(card.effect_up)}" if card.effect_up else ""
            lines.append(f"- `{safe(card.name)}`：{safe(card.meaning)}{effect}{typical}")
    if repo.highlights:
        lines.extend(["", "**突破点**", ""])
        for item in repo.highlights:
            lines.append(f"- {safe(item.title)}：{safe(item.explanation)}")
    if repo.misconceptions:
        lines.extend(["", "**常见误区**", ""])
        for item in repo.misconceptions:
            lines.append(f"- ❌ {safe(item.wrong)} → ✅ {safe(item.right)}")
    uncovered = _dedupe_uncovered([item for path in repo.paths for item in path.uncovered])
    if uncovered:
        lines.extend(["", f"<details><summary>未覆盖（{len(uncovered)} 项）</summary>", ""])
        for item in uncovered:
            lines.append(f"- {safe(item.what)}（{_REASON.get(item.reason, item.reason)}）{_hint(item, safe)}")
        lines.extend(["", "</details>"])
    return lines


def _dedupe_uncovered(items: list[UncoveredItem]) -> list[UncoveredItem]:
    """Same function reached from several call sites is listed once."""
    seen: set[tuple[str, str]] = set()
    kept: list[UncoveredItem] = []
    for item in items:
        key = (item.what.split("::")[-1].strip(), item.reason)
        if key in seen:
            continue
        seen.add(key)
        kept.append(item)
    return kept


def _locations(step: MechanismStep) -> str:
    return "、".join(_place(item) for item in step.locations)


def _hint(item: UncoveredItem, safe: Callable[[str], str]) -> str:
    if item.hint is None:
        return ""
    return f"：{safe(_place(item.hint))}"


def _place(location: CodeLocation) -> str:
    if location.end_line == location.start_line:
        return f"{location.path}:L{location.start_line}"
    return f"{location.path}:L{location.start_line}-L{location.end_line}"


def _cell(value: str, safe: Callable[[str], str]) -> str:
    return " ".join(safe(value).split())


def _mermaid_enabled() -> bool:
    from ..config import get_settings

    return bool(get_settings().mechanism_export_mermaid)


_EMBEDDED_FIGURE_RE = re.compile(
    r"!\[[^\]\n]*\]\(data:image/svg\+xml;base64,[A-Za-z0-9+/=]*\)\n\n\*[^\n]*\*"
)


def refresh_figures(markdown: str, figures: list[MechanismFigure]) -> str:
    """Swap stored figure images for ones redrawn from the mechanism data, in order.

    Snapshots keep the SVG they were rendered with; layout fixes after that would not
    reach an export. Extra stored figures are kept; missing ones are not invented."""
    if not markdown or not figures:
        return markdown
    fresh = iter(figures)

    def swap(match: re.Match) -> str:
        figure = next(fresh, None)
        return figure_markdown(figure) if figure is not None else match.group(0)

    return _EMBEDDED_FIGURE_RE.sub(swap, markdown)
