"""Exported markdown carries the same gap notice as the reader page."""

from __future__ import annotations

from types import SimpleNamespace

from mo_api.models.report_v3 import GapItem, GapSummary
from mo_api.services.report_publication import markdown_with_gap_markers

MD = "# 标题\n\n## 1. 结论\n\n正文。\n\n## 2. 方法对比\n\n正文。"


def _summary(gaps):
    data = dict(ledger_version="ledger-v1", claims=10, supported=8, contradicted=1, insufficient=1,
                critical_not_supported=0, unverified_links=0, ledger_level="reader_ready_with_gaps", gaps=gaps)
    fields = GapSummary.model_fields
    return GapSummary.model_validate({k: v for k, v in data.items() if k in fields})


def _snapshot(level, gaps):
    return SimpleNamespace(
        publication_level=level, gap_summary=_summary(gaps),
        sections=[SimpleNamespace(key="conclusion", title="结论"), SimpleNamespace(key="method_comparison", title="方法对比")],
    )


GAPS = [
    GapItem(claim_key="m:1", section_key="method_comparison", sentence_id="a", verdict="contradicted"),
    GapItem(claim_key="m:2", section_key="method_comparison", sentence_id="b", verdict="insufficient"),
]


def test_notice_and_section_marker_are_added():
    out = markdown_with_gap_markers(MD, _snapshot("reader_ready_with_gaps", GAPS))
    lines = out.split("\n")
    assert lines[2].startswith("> **证据缺口提示**")
    marker = lines.index("## 2. 方法对比") + 2
    assert lines[marker].startswith("> ⚠️ 本节有尚未闭合的证据缺口：相互冲突 1 条，证据不足 1 条")
    assert "## 1. 结论\n\n正文" in out


def test_reports_without_gaps_are_unchanged():
    assert markdown_with_gap_markers(MD, _snapshot("reader_ready", GAPS)) == MD
    assert markdown_with_gap_markers(MD, None) == MD
