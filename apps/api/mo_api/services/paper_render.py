"""Markdown for the paper-scout chapter. The program writes every sentence."""

from __future__ import annotations

import re

from collections.abc import Callable, Mapping

from mo_api.models.paper import NO_GOOD_PAPERS, PaperCard, PaperScoutResult

_ROLE = {
    "original": "原始论文",
    "survey": "综述",
    "benchmark": "基准评测",
    "application": "应用案例",
    "related": "相关工作",
}
_SOURCE = {
    "arxiv": "arXiv",
    "openalex": "OpenAlex",
    "semantic_scholar": "Semantic Scholar",
    "crossref": "Crossref",
}
_FIELDS = (
    ("problem", "解决什么问题"),
    ("method", "方法"),
    ("rationale", "为什么这样设计"),
    ("setup", "实验条件"),
    ("limitations", "局限"),
)
_UNVERIFIED = "（未核对，未写入正文）"


def render_papers_markdown(
    result: PaperScoutResult | None,
    safe: Callable[[str], str],
    ref_labels: Mapping[str, str] | None = None,
) -> str | None:
    """Chapter inserted after the research landscape. None when the switch is off."""
    if result is None:
        return None
    if result.status == "skipped" and result.skip_reason in ("未开启论文调研", NO_GOOD_PAPERS):
        return None
    if result.status != "skipped" and not result.cards:
        return None
    if result.status == "skipped":
        return "论文来源暂不可用，本次未做论文调研。"
    lines = ["## 论文怎么说", "", _summary(result, safe)]
    for card in result.cards:
        lines.extend(["", _card_block(result, card, safe, ref_labels)])
    links = _links(result, safe)
    if links:
        lines.extend(["", "#### 论文和代码对得上的地方", "", links])
    rejected = _rejected(result, safe)
    if rejected:
        lines.extend(["", rejected])
    return "\n".join(lines).strip()


def _summary(result: PaperScoutResult, safe: Callable[[str], str]) -> str:
    counts = {role: 0 for role in ("original", "survey", "benchmark", "application")}
    for pick in result.picks:
        if pick.role in counts:
            counts[pick.role] += 1
    found = len(result.cards)
    text = (
        f"本次找到 {found} 篇达标论文（原始论文 {counts['original']} 篇、"
        f"综述 {counts['survey']} 篇、基准评测 {counts['benchmark']} 篇、应用案例 {counts['application']} 篇）。"
    )
    present = {
        {"arxiv": "arxiv", "openalex": "openalex", "s2": "semantic_scholar", "doi": "crossref"}.get(
            card.paper_key.split(":", 1)[0]
        )
        for card in result.cards
    }
    down = [
        _SOURCE.get(name, safe(str(name)))
        for name, status in result.source_status.items()
        if status != "ok" and name not in present
    ]
    if down and found < 3:  # with three or more papers found, a down source changes nothing for the reader
        text += "论文来源暂不可用：" + "、".join(down) + "。"
    if found < 3:
        text += f"只找到 {found} 篇达标论文，没有为了凑数放宽标准。"
    return text


def _card_block(
    result: PaperScoutResult,
    card: PaperCard,
    safe: Callable[[str], str],
    ref_labels: Mapping[str, str] | None = None,
) -> str:
    pick = next((item for item in result.picks if item.paper_key == card.paper_key), None)
    role = _ROLE.get(pick.role, "相关工作") if pick is not None else "相关工作"
    title = safe(card.title or "")
    if card.url:
        title = f"[{title}]({card.url.replace(')', '%29')})"
    marks = []
    if card.status == "template":
        marks.append("（只提取到摘要原文）")
    if card.fulltext_kind == "abstract_only":
        marks.append("（只读到摘要）")
    if role == "应用案例":
        marks.append("（应用案例）")
    when = []
    if card.year:
        when.append(str(card.year))
    if card.venue:
        when.append(safe(card.venue))
    suffix = f"（{'，'.join(when)}）" if when else ""
    lines = [f"#### [{role}] {title}{''.join(marks)}{suffix}"]
    application = role == "应用案例"
    if pick is not None and pick.reason and not application and not _MECHANICAL_REASON.search(pick.reason):
        lines.append(f"- 为什么选它：{safe(pick.reason)}")
    for name, label in _FIELDS:
        if application:
            continue  # an application paper is context only: its title and one numbered quote
        if role in ("综述", "基准评测") and name == "rationale":
            continue  # design rationale belongs to the original paper, not to a survey or benchmark
        line = _field_line(result, card, name, label, safe, ref_labels)
        if line and role != "原始论文" and not _has_fact(getattr(card, name).text):
            continue  # secondary papers show hard facts only (numbers, names), not paraphrase
        if line:
            lines.append(line)
    numbers = _numbers(card, safe)
    if numbers:
        lines.extend(["", numbers])
    # 2026-10-23: at most two verbatim quotes per paper, numbered ones first, never the same twice
    quotes: list[tuple[bool, str]] = []
    seen: set[str] = set()
    for name, _label in _FIELDS:
        field = getattr(card, name)
        if field is None or not field.verified or not field.quote:
            continue
        key = " ".join(field.quote.split())[:80]
        if any(key in other or other in key for other in seen):
            continue
        seen.add(key)
        section = f"（{'摘要' if field.section == 'Abstract' else safe(field.section)}）" if field.section else ""
        if not re.search(r"\d", field.quote):
            continue  # a quote without a number restates the field line above it
        quotes.append((True, f"> 原文：\"{safe(field.quote)}\"{section}"))
    for _numbered, line in quotes[: 1 if role == "应用案例" else 2]:
        lines.extend(["", line])
    return "\n".join(lines)


# retrieval bookkeeping ("关键词搜索命中；标题含 X") is not a reason a reader can use
_MECHANICAL_REASON = re.compile(r"检索得到|搜索命中|标题含")
_PLACEHOLDER = re.compile(r"只读到摘要|^见原文|请看下方原文|^（含具体数字|^片段未给出|^原文未(?:给出|说明)|^未(?:给出|提及|说明)")


def _field_line(result, card, name, label, safe: Callable[[str], str], ref_labels=None) -> str:
    field = getattr(card, name)
    if field is None or not field.verified or not (field.text or "").strip():
        return ""  # nothing verified: leave the field out instead of printing a placeholder
    if _PLACEHOLDER.search(field.text.strip()):
        return ""  # "见原文 / 请看下方原文 / 片段未给出…" says nothing
    return f"- {label}：{safe(field.text)}{_badge(result, card.paper_key, f'card#{name}', safe, ref_labels)}"


def _numbers(card: PaperCard, safe: Callable[[str], str]) -> str:
    rows = [number for number in card.key_numbers if number.verified]
    if not rows:
        return ""
    lines = ["| 指标 | 数值 | 模型 | 数据集 / 条件 |", "|:---|:---|:---|:---|"]
    for number in rows:
        where = " / ".join(item for item in (number.dataset, number.setting) if item) or "论文未说明"
        cells = [_cell(safe, number.metric), _cell(safe, number.value), _cell(safe, number.model or "—"), _cell(safe, where)]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _links(result: PaperScoutResult, safe: Callable[[str], str]) -> str:
    rows = []
    for link in result.step_links:
        name = _repo_name(link.repo_url)
        rows.append(
            f"- {safe(name)} · {safe(link.step_id)} ← 论文：“{safe(link.quote)}”"
        )
    return "\n".join(rows)


def _rejected(result: PaperScoutResult, safe: Callable[[str], str]) -> str:
    rows = list(result.rejected_preview or [])
    if not rows:
        return ""
    lines = [f"#### 没选的论文和原因（{len(rows)}）", "", "| 论文 | 原因 |", "|:---|:---|"]
    for row in rows:
        title = _cell(safe, str(row.get("title") or ""))
        reason = _cell(safe, str(row.get("reason_zh") or row.get("reason_code") or ""))
        lines.append(f"| {title} | {reason} |")
    return "\n".join(lines)


def _badge(
    result: PaperScoutResult,
    paper_key: str,
    locator: str,
    safe: Callable[[str], str],
    ref_labels: Mapping[str, str] | None = None,
) -> str:
    """A reader-facing label. Raw evidence ids are internal and the report renderer hides them,
    so with ``ref_labels`` an id that has no label shows nothing."""
    evidence_id = (result.evidence_index or {}).get(f"{paper_key}#{locator}")
    if not evidence_id:
        return ""
    if ref_labels is not None:
        label = ref_labels.get(str(evidence_id))
        return f" [{safe(label)}]" if label else ""
    return f" [{safe(str(evidence_id))}]"


def _cell(safe: Callable[[str], str], value: str) -> str:
    return safe(value or "").replace("|", "\\|")


def _repo_name(url: str) -> str:
    tail = (url or "").rstrip("/").rsplit("/", 1)[-1]
    if tail.lower().endswith(".git"):
        tail = tail[:-4]
    return tail or url


def _has_fact(text: str | None) -> bool:
    from .final_polish import is_concrete

    return bool(text) and is_concrete(text)
