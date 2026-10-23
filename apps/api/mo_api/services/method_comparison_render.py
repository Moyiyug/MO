"""Markdown rendering of the method comparison table (P1-24). Pure."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping

from ..models.method_comparison import METRIC_COLUMNS, MethodComparisonTable, comparable_pair

COLUMN_TITLES_ZH = {
    "core_idea": "核心思路",
    "metric_accuracy": "精度指标",
    "metric_speed": "速度指标",
    "metric_memory": "显存/内存",
    "data_requirements": "数据需求",
    "code_availability": "开源代码",
    "maintenance_activity": "维护活跃度",
    "reproducibility": "复现难度",
}
STATUS_ZH = {"not_reported": "未报告", "gap": "证据不足"}
NOT_COMPARABLE_ZH = "⚠ 不可直接比较"


def _cell_text(value: str) -> str:
    """Collapse whitespace and escape a raw pipe once.

    Production passes ``safe``, which already turns ``|`` into ``\\|``.
    Escaping every pipe again would leave a raw separator and split the row.
    """
    collapsed = " ".join(value.split())
    return re.sub(r"(?<!\\)\|", r"\\|", collapsed)


def render_comparison_markdown(
    table: MethodComparisonTable,
    *,
    reader_ref: Mapping[str, str],
    safe: Callable[[str], str] = lambda s: s,
) -> str:
    if not table.rows:
        return "> 方法比较表：暂无可比较的方法（证据不足）。"
    cols = list(table.columns)
    # a metric column nobody reported only adds noise: hide it and say so in one line
    empty_metrics = [
        c for c in cols
        if c in METRIC_COLUMNS and not any((cell := r.cell(c)) is not None and cell.status == "filled" for r in table.rows)
    ]
    if len(empty_metrics) < len(cols):
        cols = [c for c in cols if c not in empty_metrics]
    else:
        empty_metrics = []
    lines = [
        "| 方法 | " + " | ".join(COLUMN_TITLES_ZH[c] for c in cols) + " |",
        "|" + "---|" * (len(cols) + 1),
    ]
    not_comparable = {n.column for n in table.comparability if not n.comparable}
    for row in table.rows:
        cells = []
        for col in cols:
            cell = row.cell(col)
            if cell is None or cell.status != "filled":
                cells.append(STATUS_ZH.get(cell.status if cell else "gap", "证据不足"))
                continue
            refs = "".join(f"[{reader_ref[e]}]" for e in cell.evidence_ids if e in reader_ref)
            text = _cell_text(safe(cell.value))
            if col in METRIC_COLUMNS and cell.conditions is not None:
                cond = cell.conditions
                bits = [b for b in (cond.dataset, cond.hardware) if b]
                if cell.paper_scoped:
                    # a number the paper reports, not one MO reproduced: say so in the cell
                    model = cond.model if cond.model and cond.model.lower() != row.name.lower() else None
                    setting = cond.setting or ""
                    if model and setting:
                        # "YOLOv8x，640 像素输入" next to model YOLOv8x: say the model once
                        setting = "，".join(
                            part for part in re.split(r"[，,]\s*", setting) if part.strip().lower() != model.lower()
                        )
                    bits = [b for b in (model, cond.dataset, setting or None, cond.hardware) if b]
                    if cond.metric and cond.metric.strip().lower() not in cell.value.lower():
                        text = f"{_cell_text(safe(cond.metric.strip()))} {text}"  # 构建时间 5.6 hours
                    text += f"（论文报告：{_cell_text(safe('，'.join(bits)))}）" if bits else "（论文报告）"
                elif bits:
                    text += f"（{_cell_text(safe('，'.join(bits)))}）"
            if col in not_comparable:
                text += f" {NOT_COMPARABLE_ZH}"
            cells.append(f"{text}{refs}" if text else refs)
        lines.append(f"| {_cell_text(safe(row.name))} | " + " | ".join(cells) + " |")
    out = ["\n".join(lines)]
    paper_cells = [
        c for r in table.rows for c in r.cells if c.status == "filled" and c.paper_scoped and c.column in METRIC_COLUMNS
    ]
    if paper_cells:
        titles = list(dict.fromkeys(c.paper_title for c in paper_cells if c.paper_title))
        source = "、".join(f"《{_cell_text(safe(t))}》" for t in titles[:3]) or "论文"
        out.append(f"> 标「论文报告」的数字摘自{source}原文的实验结果，不是 MO 复现实测；条件不同的数字不能直接比较。")
    if empty_metrics:
        out.append(
            "> 现有资料没有给出可核对的"
            + "、".join(COLUMN_TITLES_ZH[c] for c in empty_metrics)
            + "数字，表中不列这些列。"
        )
    notes = [n for n in table.comparability if not n.comparable]
    if notes:
        out.append(
            "**可比性说明**\n"
            + "\n".join(f"- {COLUMN_TITLES_ZH[n.column]}：测量条件不一致（数据集、硬件或测量方不同），只能在同组内比较。" for n in notes)
        )
    if table.conflicts:
        out.append(
            "**来源之间的分歧**\n"
            + "\n".join(
                f"- {_cell_text(safe(c.topic))}：{_cell_text(safe(c.condition_difference))}"
                + "".join(f"[{reader_ref[e]}]" for e in (*c.left_evidence_ids, *c.right_evidence_ids) if e in reader_ref)
                for c in table.conflicts
            )
        )
    # a scenario line is kept only when it says why (concrete rationale) or cites evidence;
    # "场景：X。" alone repeats the table
    scenarios = [s for s in table.scenarios
                 if _concrete_rationale(s.rationale) or any(e in reader_ref for e in s.evidence_ids)]
    if scenarios and len(table.rows) > 1:  # one method: "pick X" for every scenario says nothing
        names = {r.method_id: r.name for r in table.rows}
        out.append(
            "#### 按场景的建议\n\n"
            + "\n".join(
                f"- {_cell_text(safe(s.scenario))}：{'、'.join(_cell_text(safe(names.get(m, m))) for m in s.method_ids)}。{_cell_text(safe(s.rationale)) if _concrete_rationale(s.rationale) else ''}"
                + "".join(f"[{reader_ref[e]}]" for e in s.evidence_ids if e in reader_ref)
                + (f"（注意：{_cell_text(safe(s.caveat))}）" if s.caveat else "")
                for s in scenarios
            )
        )
    return "\n\n".join(out)


def _concrete_rationale(text: str | None) -> bool:
    """A scenario rationale is printed only when it carries a number, a code name or a metric;
    "证据显示该仓库…" restates the recommendation."""
    from .final_polish import is_concrete

    return bool(text) and not re.match(r"证据(仅|只)(描述|说明|给出)", text) and is_concrete(text)
