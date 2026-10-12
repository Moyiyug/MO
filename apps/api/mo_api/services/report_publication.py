"""Deterministic publication level and ledger gap summary. Never changes a gate decision."""

from __future__ import annotations

import re

from ..models.report_v3 import GapSummary, PublicationLevel, ReportSnapshotStatus
from .evidence_ledger import LEDGER_VERSION, LedgerSummary


def publication_level_for(*, status: ReportSnapshotStatus, reader_ready: bool) -> PublicationLevel:
    if status is ReportSnapshotStatus.BLOCKED:
        return PublicationLevel.BLOCKED
    if reader_ready:
        return PublicationLevel.READER_READY
    return PublicationLevel.LEGACY


def gap_summary_from_ledger(summary: LedgerSummary | None, *, claims: int) -> GapSummary | None:
    if summary is None:
        return None
    return GapSummary(
        ledger_version=LEDGER_VERSION,
        claims=claims,
        supported=summary.verdicts["supported"],
        contradicted=summary.verdicts["contradicted"],
        insufficient=summary.verdicts["insufficient"],
        critical_not_supported=(
            summary.critical_verdicts["contradicted"] + summary.critical_verdicts["insufficient"]
        ),
        unverified_links=summary.unverified_links,
        ledger_level=PublicationLevel(summary.level),
    )


_GAP_LABELS = {"contradicted": "相互冲突", "insufficient": "证据不足"}


def markdown_with_gap_markers(markdown: str, snapshot) -> str:
    """Add the reader page's gap notice to exported markdown (same wording as the frontend).

    A notice after the title lists the counts; each affected section gets a quoted marker
    under its heading. Reports without gaps are returned unchanged.
    """
    summary = getattr(snapshot, "gap_summary", None)
    level = getattr(snapshot, "publication_level", None)
    level = getattr(level, "value", level)
    if summary is None or level != "reader_ready_with_gaps" or not summary.gaps:
        return markdown
    groups: dict[str, dict[str, int]] = {}
    for gap in summary.gaps:
        counts = groups.setdefault(gap.section_key, {"contradicted": 0, "insufficient": 0})
        counts[gap.verdict] += 1
    titles = {section.key: section.title for section in getattr(snapshot, "sections", [])}

    def describe(counts: dict[str, int]) -> str:
        return "，".join(f"{_GAP_LABELS[k]} {v} 条" for k, v in counts.items() if v)

    notice = [
        "> **证据缺口提示**：这份报告可以阅读，其中有尚未闭合的证据缺口。"
        f"相互冲突的论断 {summary.contradicted} 条，证据不足的论断 {summary.insufficient} 条。",
    ]
    notice += [f"> - {titles.get(key, key)}：{describe(counts)}" for key, counts in groups.items()]
    lines = markdown.split("\n")
    out: list[str] = []
    inserted = False
    for line in lines:
        out.append(line)
        if not inserted and line.startswith("# "):
            out += ["", *notice]
            inserted = True
            continue
        if line.startswith("## "):
            for key, counts in groups.items():
                title = titles.get(key)
                if title and line.rstrip().endswith(title):
                    out += ["", f"> ⚠️ 本节有尚未闭合的证据缺口：{describe(counts)}。相关论断仅供参考，需补充研究。"]
    if not inserted:
        out = [*notice, "", *out]
    return "\n".join(out)


_LOCAL_REF = re.compile(r"\s?\[(E\d{1,3})\]")
_SEE_LINE = re.compile(r"^.*查看\s*\d+\s*条(?:依据|证据).*$\n?", re.MULTILINE)


_SCORE_EXCERPT = re.compile(r"^\[([a-z_]+)\]\s*score=([0-9.]+)\s*:?\s*(.*)$", re.S)
_LABELS = (("License header:", "许可证声明："), ("Test path:", "测试文件："), ("Primary language:", "主要语言："))


def reader_excerpt(raw: str) -> str:
    """Footnote text for readers: internal record formats become Chinese labels; an English
    source excerpt is kept verbatim but marked as the original quote."""
    from .method_comparison_fill import _clean_tex
    from .slot_report import DIM_ZH

    text = " ".join(_clean_tex(raw).split())
    m = _SCORE_EXCERPT.match(text)
    if m:
        dim, score, rest = m.groups()
        return f"MO 推断（{DIM_ZH.get(dim, dim)}，{score} 分）：{rest}"
    for en, zh in _LABELS:
        if text.startswith(en):
            return zh + text[len(en):].strip()
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    latin = sum(1 for ch in text if ch.isascii() and ch.isalpha())
    return f"英文原文摘录：{text}" if latin > cjk * 2 else text


def markdown_with_citation_footnotes(markdown: str, snapshot, evidence: dict) -> str:
    """Turn per-section local refs ([E03] means a different source in each section)
    into report-wide Markdown footnotes with one numbered source list at the end."""
    if snapshot is None:
        return markdown
    numbers: dict[str, int] = {}
    out = markdown
    for section in getattr(snapshot, "sections", None) or []:
        refs = {c.ref: c.evidence_id for c in getattr(section, "cited_evidence", None) or []}
        body = section.markdown
        if not refs or not body or body not in out:
            continue

        def repl(match: re.Match[str], refs: dict = refs) -> str:
            evidence_id = refs.get(match.group(1))
            if evidence_id is None:
                return ""
            number = numbers.setdefault(evidence_id, len(numbers) + 1)
            return f"[^{number}]"

        out = out.replace(body, _LOCAL_REF.sub(repl, body), 1)
    out = _SEE_LINE.sub("", out)
    if not numbers:
        return out
    lines = ["", "## 参考来源", ""]
    for evidence_id, number in numbers.items():
        item = evidence.get(evidence_id)
        if item is None:
            lines.append(f"[^{number}]: 证据 {evidence_id}")
            continue
        excerpt = reader_excerpt(str(item.quote_or_summary or ""))
        if len(excerpt) > 140:
            excerpt = excerpt[:140].rstrip() + "…"
        uri = str(item.source_uri or "")
        lines.append(f"[^{number}]: {excerpt}" + (f" — <{uri}>" if uri.startswith("http") else (f" — {uri}" if uri else "")))
    return out.rstrip() + "\n" + "\n".join(lines) + "\n"
