"""Method comparison table -> evidence ledger claims (P1-23)."""

from __future__ import annotations

import hashlib

from ..models.method_comparison import METRIC_COLUMNS, MethodComparisonTable, cell_claim_key
from .evidence_ledger import LedgerClaim, LedgerLink
from .method_comparison_render import COLUMN_TITLES_ZH
from .reader_report_validation import narrative_sentence_hash

CRITICAL_TABLE_COLUMNS = METRIC_COLUMNS  # D3: numeric metric cells are critical
SECTION = "method_comparison"


def _sid(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def table_claims(table: MethodComparisonTable | None) -> tuple[list[LedgerClaim], list[LedgerLink]]:
    if table is None:
        return [], []
    claims: list[LedgerClaim] = []
    links: list[LedgerLink] = []

    def add(key: str, text: str, kind: str, critical: bool, evidence_ids, block: str, ordinal: int) -> None:
        claims.append(LedgerClaim(
            claim_key=key, section_key=SECTION, sentence_id=_sid(key), block_id=block, ordinal=ordinal,
            text=text, text_hash=narrative_sentence_hash(text), kind=kind,
            criticality="critical" if critical else "non_critical", support_claim_ids=(),
        ))
        for eid in dict.fromkeys(evidence_ids):
            links.append(LedgerLink(
                claim_key=key, evidence_id=eid, support_claim_id=key, relationship="support",
                origin="method_table",
            ))

    ordinal = 0
    for row in table.rows:
        for cell in row.cells:
            if cell.source != "model" or cell.status == "not_reported":
                continue
            ordinal += 1
            cond = cell.conditions
            where = f"（{cond.dataset}，{cond.hardware}，测量方：{cond.measured_by}）" if cond else ""
            if cell.paper_scoped and cond is not None:
                # judged against the paper excerpt, so name what the paper names (HNSW, not hnswlib)
                subject = cond.model or row.name
                bits = "；".join(b for b in (cond.dataset and f"数据集 {cond.dataset}", cond.setting and f"设置 {cond.setting}") if b)
                text = (
                    f"论文《{cell.paper_title or '相关论文'}》报告 {subject} 的{cond.metric or COLUMN_TITLES_ZH[cell.column]}："
                    f"{cell.value}" + (f"（{bits}）" if bits else "")
                )
            else:
                text = f"{row.name} 的{COLUMN_TITLES_ZH[cell.column]}：{cell.value or '（未填）'}{where}"
            key = cell_claim_key(row, cell)
            add(key, text, "table_cell", cell.column in CRITICAL_TABLE_COLUMNS,
                cell.evidence_ids if cell.status == "filled" else (), "method_table", ordinal)
    names = {r.method_id: r.name for r in table.rows}
    for i, s in enumerate(table.scenarios):
        text = f"场景“{s.scenario}”推荐 {'、'.join(names.get(m, m) for m in s.method_ids)}：{s.rationale}"
        add(f"{SECTION}:scenario:{_sid(text)}", text, "table_scenario", True, s.evidence_ids, "method_scenarios", i)
    for i, c in enumerate(table.conflicts):
        text = f"{c.topic}：{c.condition_difference}"
        add(f"{SECTION}:conflict:{_sid(text)}", text, "table_conflict", False,
            [*c.left_evidence_ids, *c.right_evidence_ids], "method_conflicts", i)
    return claims, links
