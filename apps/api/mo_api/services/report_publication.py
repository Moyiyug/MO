"""Deterministic publication level and ledger gap summary. Never changes a gate decision."""

from __future__ import annotations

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
