"""Server-owned rows and cells (P1-21). Pure; inputs come from ReportContext."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone

from ..models.repo import RepoCard
from ..models.repo_discovery import RepoCandidate
from ..models.reproducibility import ReproducibilityScore

from ..models.method_comparison import (
    ComparisonCell,
    ComparisonRow,
    MeasurementConditions,
    MethodComparisonTable,
    reproduction_difficulty,
)

MAX_ROWS = 8


def _activity(candidate: RepoCandidate | None, *, now: datetime) -> ComparisonCell:
    if candidate is None or not candidate.pushed_at:
        return ComparisonCell(column="maintenance_activity", status="not_reported", source="server")
    pushed = datetime.fromisoformat(candidate.pushed_at.replace("Z", "+00:00"))
    days = max((now - pushed).days, 0)
    label = "活跃" if days <= 90 else "一般" if days <= 365 else "停滞"
    return ComparisonCell(
        column="maintenance_activity",
        value=f"{label}（最近提交 {pushed.date().isoformat()}，★{candidate.stars}）",
        status="filled",
        source="server",
        conditions=MeasurementConditions(measured_by="mo_static_analysis", setting="GitHub 元数据"),
        note=f"采集于计划阶段的仓库发现（{pushed.date().isoformat()} 为 pushed_at）",
    )


def build_prefill(
    cards: Sequence[RepoCard],
    reproducibility: Sequence[ReproducibilityScore],
    candidates: Sequence[RepoCandidate],
    *,
    now: datetime | None = None,
) -> MethodComparisonTable:
    now = now or datetime.now(timezone.utc)
    repro = {s.repo_url: s for s in reproducibility}
    cand = {c.repo_url.rstrip("/").lower(): c for c in candidates}
    rows: list[ComparisonRow] = []
    for card in list(cards)[:MAX_ROWS]:
        score = repro.get(card.repo_url)
        code = ComparisonCell(
            column="code_availability",
            value="有开源代码" + (f"（{card.license}）" if card.license else "（许可证未知）"),
            status="filled" if card.evidence_ids else "gap",
            source="server",
            evidence_ids=list(card.evidence_ids[:4]),
        )
        rep = ComparisonCell(
            column="reproducibility",
            value=(
                f"{reproduction_difficulty(score.overall_score)}（MO 静态评估 {score.overall_score:.2f}）"
                if score
                else ""
            ),
            status="filled" if score and score.evidence_ids else "not_reported",
            source="server",
            evidence_ids=list(score.evidence_ids[:4]) if score else [],
            conditions=MeasurementConditions(measured_by="mo_static_analysis") if score else None,
            note="；".join(score.missing_info[:2]) if score and score.missing_info else None,
        )
        rows.append(ComparisonRow(
            method_id=card.id, name=card.repo_name, repo_url=card.repo_url,
            cells=[code, _activity(cand.get(card.repo_url.rstrip("/").lower()), now=now), rep],
        ))
    return MethodComparisonTable(rows=rows)
