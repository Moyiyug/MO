"""Server-side validation of the model's table fill (P1-22). Pure."""

from __future__ import annotations

import re

from collections.abc import Mapping, Sequence

from pydantic import BaseModel, Field, field_validator

from ..models.method_comparison import (
    METRIC_COLUMNS,
    SERVER_COLUMNS,
    ColumnKey,
    ComparisonCell,
    ComparisonRow,
    ConflictExplanation,
    MeasurementConditions,
    MethodComparisonTable,
    ScenarioRecommendation,
    comparability,
)

from .reader_report_evidence import iter_numeric_mentions


class TableFillCell(BaseModel):
    row_index: int = Field(ge=0)
    column: str
    value: str = Field(default="", max_length=200)
    status: str = "filled"

    @field_validator("value", mode="before")
    @classmethod
    def _lenient_value(cls, value: object) -> object:
        # Live DeepSeek output (2026-10-11): null for not_reported cells and long core_idea text.
        if value is None:
            return ""
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
        if isinstance(value, str) and len(value) > 200:
            return value[:199] + "…"
        return value
    evidence_refs: list[str] = Field(default_factory=list, max_length=4)
    conditions: MeasurementConditions | None = None


class TableFillScenario(BaseModel):
    scenario: str
    row_indexes: list[int] = Field(min_length=1)
    basis_columns: list[str] = Field(min_length=1)
    rationale: str
    evidence_refs: list[str] = Field(default_factory=list)
    caveat: str | None = None


class TableFillConflict(BaseModel):
    topic: str
    row_indexes: list[int] = Field(default_factory=list)
    left_refs: list[str] = Field(default_factory=list)
    right_refs: list[str] = Field(default_factory=list)
    condition_difference: str


class TableFillResponse(BaseModel):
    cells: list[TableFillCell] = Field(default_factory=list, max_length=96)
    scenarios: list[TableFillScenario] = Field(default_factory=list, max_length=4)
    conflicts: list[TableFillConflict] = Field(default_factory=list, max_length=4)


NumericIndex = Mapping[tuple[str, str], set[str]]  # (value, unit) -> evidence ids


def _numbers_supported(value: str, evidence_ids: Sequence[str], numeric: NumericIndex) -> bool:
    mentions = [(v, u) for v, u, _ in iter_numeric_mentions(value) if u not in {"year", "version"}]
    if not mentions:
        return False
    return all(numeric.get((v, u), set()) & set(evidence_ids) for v, u in mentions)


_ATTRIBUTION_WINDOW = 160
_BARE_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])")


def _value_numbers(value: str) -> list[str]:
    """Numbers in a cell: the shared numeric grammar, else bare decimals such as recall 0.953."""
    grammar = [v for v, u, _ in iter_numeric_mentions(value) if u not in {"year", "version"}]
    return grammar or _BARE_NUMBER.findall(value)


def _bare_numbers_present(value: str, evidence_ids: Sequence[str], evidence_text: Mapping[str, str]) -> bool:
    numbers = _BARE_NUMBER.findall(value)
    if not numbers:
        return False
    texts = [evidence_text.get(item, "") for item in evidence_ids]
    return all(any(re.search(rf"(?<![\w.]){re.escape(n)}(?![\w.])", t) for t in texts) for n in numbers)


def _method_aliases(row) -> set[str]:
    names = {str(row.name), str(getattr(row, "method_id", "") or "")}
    out: set[str] = set()
    for name in names:
        name = name.strip().lower()
        if not name:
            continue
        out.add(name)
        tail = name.rstrip("/").split("/")[-1]
        if len(tail) >= 3:
            out.add(tail)
        # a reference library is cited by its algorithm name: hnswlib -> HNSW
        if tail.endswith("lib") and len(tail) - 3 >= 3:
            out.add("=" + tail[:-3])  # "=": whole word only (HNSW yes, LuceneHnsw no)
    return {alias for alias in out if len(alias.lstrip("=")) >= 3}


def _alias_in(alias: str, window: str) -> bool:
    if alias.startswith("="):
        return re.search(rf"(?<![a-z0-9]){re.escape(alias[1:])}(?![a-z0-9])", window) is not None
    return alias in window


def numbers_attributed(
    value: str, row, evidence_ids: Sequence[str], evidence_text: Mapping[str, str], *, cell=None
) -> bool:
    """Every number in ``value`` appears in a cited evidence text near a name of this row's method.

    Guards against misattribution, e.g. a LuceneHnsw benchmark number filed under hnswlib.
    A paper-reported cell (``cell.paper_scoped``) already passed ``paper_number_gate``; its
    numbers are checked against the paper's own name for the model (HNSW, YOLOv8x), which is
    the closest model named before each number.
    """
    if cell is not None and getattr(cell, "paper_scoped", False):
        return _paper_numbers_attributed(value, row, cell, evidence_ids, evidence_text)
    aliases = _method_aliases(row)
    if not any(mark in value for mark in ("×", "倍")):
        # algorithm-name aliases (HNSW for hnswlib) only for relative "X× faster than Y" results;
        # an absolute number next to "HNSW" may belong to another implementation (LuceneHnsw)
        aliases = {alias for alias in aliases if not alias.startswith("=")}
    mentions = _value_numbers(value)
    if not mentions or not aliases:
        return False
    texts = [evidence_text.get(item, "").lower() for item in evidence_ids]
    for number in mentions:
        found = False
        for text in texts:
            start = text.find(number)
            while start != -1 and not found:
                window = text[max(0, start - _ATTRIBUTION_WINDOW): start + len(number) + _ATTRIBUTION_WINDOW]
                found = any(_alias_in(alias, window) for alias in aliases)
                start = text.find(number, start + 1)
            if found:
                break
        if not found:
            return False
    return True


def _paper_numbers_attributed(value, row, cell, evidence_ids, evidence_text) -> bool:
    from .method_aliases import alias_near, method_aliases, model_owns_number

    aliases = method_aliases(getattr(row, "name", None), getattr(row, "repo_url", None))
    model = (getattr(cell.conditions, "model", None) or "").strip() if cell.conditions else ""
    names = aliases | ({re.sub(r"[\s\-_./]+", "", model.lower())} if model else set())
    numbers = _value_numbers(value)
    if not numbers or not names:
        return False
    texts = [evidence_text.get(item, "") for item in evidence_ids]
    for number in numbers:
        if not any(
            alias_near(number, text, names) and (not model or model_owns_number(number, text, model, aliases))
            for text in texts
        ):
            return False
    return True


def _norm_url(url: str | None) -> str:
    text = (url or "").strip().lower().rstrip("/")
    return text[:-4] if text.endswith(".git") else text


def _dataset_in_text(dataset: str, texts: Sequence[str]) -> bool:
    """A dataset named only by the table model must appear in a cited text (ASCII tokens such as SIFT/COCO)."""
    tokens = [t for t in re.findall(r"[A-Za-z][A-Za-z0-9\-]{1,}", dataset or "") if len(t) >= 3]
    low = " ".join(texts).lower()
    # a dataset with no checkable name (single letters, Chinese-only paraphrase) is not verified
    return bool(tokens) and all(t.lower() in low for t in tokens)


def paper_number_gate(
    row,
    evidence_ids: Sequence[str],
    paper_meta: Mapping[str, Mapping] | None,
    *,
    value: str = "",
    conditions=None,
    evidence_text: Mapping[str, str] | None = None,
) -> tuple[bool, dict | None, str]:
    """May this metric cell cite these evidence ids? Returns (allowed, paper_meta_used, reason).

    Repo-own evidence is always fine. A paper number needs a (model, dataset, metric) identity, a
    named dataset, a role that is not 'application', and a subject that is this row's method:

    - the model named by the paper row must be one of the row's method aliases
      (hnswlib <-> HNSW / Hierarchical NSW, darknet <-> YOLO..YOLOv3, ultralytics <-> YOLOv5/v8/11);
      a baseline in the same paper (Faiss, Fast R-CNN) never fills the repo's row;
    - with no model on the paper row, the repo's own paper may still fill it when every number sits
      next to a method alias in the cited text; the alias then becomes the model;
    - dataset/metric may come from the fill's conditions when the dataset is named in the cited text.

    Paper rows that fail are dropped from the cell (``paper_meta_used["evidence_ids"]`` lists the kept
    ones); the cell is rejected only when none pass. A cell mixing repo and paper evidence is rejected.
    """
    from .method_aliases import alias_near, method_aliases, model_matches, model_owns_number

    if not paper_meta:
        return True, None, ""
    scoped = [e for e in evidence_ids if e in paper_meta and paper_meta[e].get("paper_scoped")]
    if not scoped:
        return True, None, ""
    if len(scoped) != len(evidence_ids):
        return False, None, "mixed_sources"  # one number may not blend repo and paper evidence
    aliases = method_aliases(getattr(row, "name", None), getattr(row, "repo_url", None))
    texts = evidence_text or {}
    cond_dataset = (getattr(conditions, "dataset", None) or "").strip()
    cond_metric = (getattr(conditions, "metric", None) or "").strip()
    cond_model = (getattr(conditions, "model", None) or "").strip()
    numbers = _value_numbers(value) if value else []
    kept: list[str] = []
    used: dict | None = None
    reason = ""
    for eid in scoped:
        meta = paper_meta[eid]
        own = bool(meta.get("repo_url")) and _norm_url(meta.get("repo_url")) == _norm_url(getattr(row, "repo_url", None))
        why = ""
        # the fill names the model of THIS number; the row's measurement is one number of the chunk
        model = cond_model if cond_model and model_matches(cond_model, aliases) else (
            (meta.get("model") or "").strip() or cond_model
        )
        dataset = (meta.get("dataset") or "").strip()
        metric = (meta.get("metric") or "").strip() or cond_metric
        if meta.get("paper_role") == "application":
            why = "application_paper"
        elif meta.get("repo_url") and not own:
            why = "subject_mismatch"  # another repo's own paper never fills this row
        elif not dataset and not (cond_dataset and _dataset_in_text(cond_dataset, [texts.get(eid, "")])):
            why = "no_dataset"
        elif not metric:
            why = "no_metric"
        elif model:
            if not model_matches(model, aliases) and not (own and not aliases):
                why = "subject_mismatch"
            elif numbers and texts.get(eid) and not all(
                model_owns_number(n, texts[eid], model, aliases) for n in numbers
            ):
                why = "model_row_mismatch"  # the number sits on another model's row (Fast YOLO vs YOLO)
        elif own and numbers and texts.get(eid):
            found = [alias_near(n, texts[eid], aliases) for n in numbers]
            if all(found):
                model = str(getattr(row, "name", "") or found[0])
            else:
                why = "no_model"
        else:
            why = "no_model" if own else "subject_mismatch"
        if why:
            reason = reason or why
            continue
        kept.append(eid)
        if used is None:
            used = {**meta, "model": model, "dataset": dataset or cond_dataset, "metric": metric}
    if not kept or used is None:
        return False, None, reason or "subject_mismatch"
    used["evidence_ids"] = kept
    return True, used, ""


class CellTranslation(BaseModel):
    index: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=200)


class CellTranslationResponse(BaseModel):
    items: list[CellTranslation] = Field(default_factory=list, max_length=32)


def mostly_english(text: str) -> bool:
    letters = re.findall(r"[A-Za-z]", text)
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    return len(letters) >= 12 and len(letters) > 2 * len(cjk)


def english_cells(table: MethodComparisonTable) -> list[tuple[int, str]]:
    """(row_index, column) of filled non-metric model cells whose text is mostly English."""
    return [
        (r, cell.column)
        for r, row in enumerate(table.rows)
        for cell in row.cells
        if cell.status == "filled" and cell.source == "model" and cell.column not in METRIC_COLUMNS
        and mostly_english(cell.value)
    ][:32]


def apply_translations(table: MethodComparisonTable, targets, response: CellTranslationResponse) -> MethodComparisonTable:
    """Accept a translation only when it is Chinese and keeps the same numbers."""
    rows = [row.model_copy(deep=True) for row in table.rows]
    for item in response.items:
        if item.index >= len(targets):
            continue
        r, column = targets[item.index]
        cell = rows[r].cell(column)
        if cell is None or mostly_english(item.text) or not re.search(r"[\u4e00-\u9fff]", item.text):
            continue
        if sorted(re.findall(r"\d+(?:\.\d+)?", item.text)) != sorted(re.findall(r"\d+(?:\.\d+)?", cell.value)):
            continue
        rows[r].cells = [c.model_copy(update={"value": item.text}) if c.column == column else c for c in rows[r].cells]
    return table.model_copy(update={"rows": rows})


def materialize_table(
    prefill: MethodComparisonTable,
    fill: TableFillResponse,
    *,
    ref_to_id: Mapping[str, str],
    numeric: NumericIndex,
    evidence_text: Mapping[str, str] | None = None,
    paper_meta: Mapping[str, Mapping] | None = None,
) -> tuple[MethodComparisonTable, list[str]]:
    issues: list[str] = []
    rows = [row.model_copy(deep=True) for row in prefill.rows]

    def ids(refs: Sequence[str]) -> list[str]:
        out = [ref_to_id[r] for r in refs if r in ref_to_id]
        if len(out) != len(refs):
            issues.append("METHOD_TABLE_UNKNOWN_EVIDENCE_REF")
        return list(dict.fromkeys(out))

    for item in fill.cells:
        if item.row_index >= len(rows) or item.column not in prefill.columns:
            issues.append("METHOD_TABLE_CELL_UNKNOWN")
            continue
        if item.column in SERVER_COLUMNS:
            issues.append("METHOD_TABLE_SERVER_CELL_OVERRIDE")
            continue
        evidence = ids(item.evidence_refs)
        status = item.status if item.status in {"filled", "not_reported"} else "gap"
        conditions = item.conditions
        paper_used: dict | None = None
        if status == "filled" and item.column in METRIC_COLUMNS:
            allowed, paper_used, why = paper_number_gate(
                rows[item.row_index], evidence, paper_meta,
                value=item.value, conditions=conditions, evidence_text=evidence_text,
            )
            if allowed and paper_used is not None and paper_used.get("evidence_ids") != evidence:
                issues.append("METHOD_TABLE_PAPER_EVIDENCE_PRUNED")
                evidence = list(paper_used["evidence_ids"])
            if not allowed:
                # a paper number that is not this repo's own benchmark never fills a main cell
                status, issues = "not_reported", [*issues, f"METHOD_TABLE_PAPER_NUMBER_REJECTED:{why}"]
                conditions = None
            elif paper_used is not None:
                conditions = (conditions or MeasurementConditions()).model_copy(update={
                    "dataset": (conditions.dataset if conditions else None) or paper_used.get("dataset"),
                    "model": (conditions.model if conditions else None) or paper_used.get("model"),
                    "metric": (conditions.metric if conditions else None) or paper_used.get("metric"),
                    "setting": (conditions.setting if conditions else None) or paper_used.get("setting"),
                    "measured_by": (
                        "original_authors"
                        if conditions is None or conditions.measured_by == "unknown"
                        else conditions.measured_by
                    ),
                })
        if status == "filled":
            if not evidence or not item.value.strip():
                status, issues = "gap", [*issues, "METHOD_TABLE_CELL_UNSUPPORTED"]
            elif item.column in METRIC_COLUMNS and (
                conditions is None
                or not (
                    _numbers_supported(item.value, evidence, numeric)
                    or (evidence_text is not None and _bare_numbers_present(item.value, evidence, evidence_text))
                )
            ):
                status, issues = "gap", [*issues, "METHOD_TABLE_NUMBER_UNSUPPORTED"]
            elif (
                item.column in METRIC_COLUMNS
                and evidence_text is not None
                and paper_used is None
                and not numbers_attributed(item.value, rows[item.row_index], evidence, evidence_text)
            ):
                # the number exists in the evidence but belongs to another method: not reported here
                status, issues = "not_reported", [*issues, "METHOD_TABLE_NUMBER_MISATTRIBUTED"]
        value = item.value
        if status == "filled" and evidence_text is not None:
            value, dropped = strip_unsupported_baseline(value, [evidence_text.get(e, "") for e in evidence])
            if dropped:
                issues.append("METHOD_TABLE_BASELINE_UNSUPPORTED")
        cell = ComparisonCell(
            column=item.column,  # type: ignore[arg-type]
            value=value if status == "filled" else "",
            status=status,  # type: ignore[arg-type]
            source="model",
            evidence_ids=evidence if status == "filled" else [],
            conditions=conditions if status == "filled" else None,
            paper_scoped=bool(paper_used) and status == "filled",
            paper_title=(paper_used or {}).get("paper_title") if status == "filled" else None,
        )
        row = rows[item.row_index]
        row.cells = [c for c in row.cells if c.column != cell.column] + [cell]

    for row in rows:  # every column present, in order
        have = {c.column for c in row.cells}
        row.cells += [
            ComparisonCell(column=col, status="gap", source="model") for col in prefill.columns if col not in have
        ]
        row.cells.sort(key=lambda c: prefill.columns.index(c.column))

    table = prefill.model_copy(update={"rows": rows})
    table.comparability = comparability(table)
    blocked = {n.column for n in table.comparability if not n.comparable}

    scenarios: list[ScenarioRecommendation] = []
    for s in fill.scenarios:
        method_ids = [rows[i].method_id for i in s.row_indexes if i < len(rows)]
        basis = [c for c in s.basis_columns if c in prefill.columns]
        if any(c in blocked for c in basis if c in METRIC_COLUMNS):
            issues.append("METHOD_TABLE_SCENARIO_INCOMPARABLE")
            basis = [c for c in basis if c not in blocked]
        evidence = ids(s.evidence_refs)
        if not method_ids or not basis or not evidence:
            issues.append("METHOD_TABLE_SCENARIO_DROPPED")
            continue
        scenarios.append(ScenarioRecommendation(
            scenario=s.scenario, method_ids=method_ids, basis_columns=basis,  # type: ignore[arg-type]
            rationale=s.rationale, evidence_ids=evidence, caveat=s.caveat,
        ))
    conflicts: list[ConflictExplanation] = []
    for c in fill.conflicts:
        left, right = ids(c.left_refs), ids(c.right_refs)
        if not left or not right:
            issues.append("METHOD_TABLE_CONFLICT_DROPPED")
            continue
        conflicts.append(ConflictExplanation(
            topic=c.topic, method_ids=[rows[i].method_id for i in c.row_indexes if i < len(rows)],
            left_evidence_ids=left, right_evidence_ids=right, condition_difference=c.condition_difference,
        ))
    table.scenarios, table.conflicts = scenarios, conflicts
    return table, list(dict.fromkeys(issues))


_BASELINE = re.compile(r"[（(]\s*(?:相对|相比|对比|relative to|vs\.?)\s*([A-Za-z][\w.\-+]*)\s*[）)]", re.I)


def _baseline_named(name: str, texts: Sequence[str]) -> bool:
    low = " ".join(texts).lower()
    keys = {name.lower()}
    if name.lower().endswith("lib"):
        keys.add(name.lower()[:-3])
    return any(re.search(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", low) for k in keys if k)


def strip_unsupported_baseline(value: str, texts: Sequence[str]) -> tuple[str, bool]:
    """Drop a "（相对 X）" comparison clause when X never appears in the cited evidence (invented baseline)."""
    dropped = False

    def repl(m: re.Match) -> str:
        nonlocal dropped
        if _baseline_named(m.group(1), texts):
            return m.group(0)
        dropped = True
        return "（基线未说明）"

    return _BASELINE.sub(repl, value), dropped


def table_support_relationships(table: MethodComparisonTable) -> tuple[list[dict], list[dict]]:
    """(method_comparison relationships, decision_path relationships) as SectionEvidenceRelationship kwargs."""
    names = {r.method_id: r.name for r in table.rows}
    method = [
        {"relationship": "support", "topic": f"比较表·{row.name}·{cell.column}：{cell.value}", "evidence_ids": cell.evidence_ids}
        for row in table.rows for cell in row.cells
        if cell.status == "filled" and cell.evidence_ids
    ]
    decision = [
        {"relationship": "support", "topic": f"场景建议·{s.scenario}：{'、'.join(names.get(m, m) for m in s.method_ids)}",
          "evidence_ids": s.evidence_ids, "controls_decision": True}
        for s in table.scenarios
    ]
    return method, decision


def table_fill_payload(prefill: MethodComparisonTable, packet) -> dict:
    return {
        "columns": [c for c in prefill.columns if c not in SERVER_COLUMNS],
        "rows": [
            {
                "row_index": i,
                "name": row.name,
                "server_cells": {c.column: c.value for c in row.cells if c.source == "server" and c.status == "filled"},
            }
            for i, row in enumerate(prefill.rows)
        ],
        "evidence": [
            {"ref": item.reader_ref, "source_type": item.source_type.value, "text": item.quote_or_summary[:600]}
            for item in packet.evidence
        ],
        "numeric_observations": [
            {"value": o.value, "unit": o.unit, "context": o.context if isinstance(o.context, str) else o.context.model_dump(exclude_none=True),
              "refs": [item.reader_ref for item in packet.evidence if item.evidence_id in o.evidence_ids]}
            for o in packet.allowed_numeric_observations
        ],
        "contradictions": [
            {"topic": r.topic, "left": r.left_summary, "right": r.right_summary,
              "refs": [item.reader_ref for item in packet.evidence if item.evidence_id in r.evidence_ids]}
            for r in packet.contradiction_relationships
        ],
    }


# ---------------------------------------------------------------- deterministic relative speed (2026-10-12)
_TEX_DUP = re.compile(r"(\d+(?:\.\d+)?)×\1\\times")
_EQ_DUP = re.compile(r"\b([A-Za-z]=\d+(?:\.\d+)?)\1")
_REL_SPEED = re.compile(
    r"(?:(?:on|for)\s+(?P<ds>[A-Za-z][\w\-]*),\s*)?(?P<a>[A-Za-z][\w\-]*)\s+is\s+(?P<x>\d+(?:\.\d+)?)\s*(?:×|x\b|times)"
    r"\s+faster\s+than\s+(?P<b>[A-Za-z][\w\-]*)(?P<tail>[^.;]{0,60})",
    re.I,
)


def _clean_tex(text: str) -> str:
    return _EQ_DUP.sub(r"\1", _TEX_DUP.sub(r"\1×", text or ""))


def _row_for(name: str, rows) -> object | None:
    token = name.lower()
    hits = [row for row in rows if token in _method_aliases(row) or f"={token}" in _method_aliases(row)]
    return hits[0] if len(hits) == 1 else None


def relative_speed_cells(table: MethodComparisonTable, evidence: Sequence[tuple[str, str]]) -> tuple[MethodComparisonTable, int]:
    """Fill an empty speed cell from an explicit "A is N× faster than B" sentence naming both rows.

    Correct by construction: the number, both method names and the dataset come from one
    evidence sentence; nothing is filled when a name is ambiguous or the cell already has a value."""
    rows = [row.model_copy(deep=True) for row in table.rows]
    filled = 0
    for evidence_id, raw in evidence:
        for m in _REL_SPEED.finditer(_clean_tex(raw)):
            a, b = _row_for(m.group("a"), rows), _row_for(m.group("b"), rows)
            if a is None or b is None or a is b:
                continue
            current = next((c for c in a.cells if c.column == "metric_speed"), None)
            if current is not None and current.status == "filled":
                continue
            tail = m.group("tail")
            metric = "Recall" if re.search(r"\bunder\s+Recall\b", tail, re.I) else None
            setting = re.search(r"\b[A-Za-z]=\d+(?:\.\d+)?", raw)
            cell = ComparisonCell(
                column="metric_speed", value=f"{m.group('x')}×（相对 {b.name}）", status="filled", source="model",
                evidence_ids=[evidence_id],
                conditions=MeasurementConditions(
                    metric="查询速度" + (f"（同等 {metric}）" if metric else ""), dataset=m.group("ds"),
                    measured_by="third_party",
                    setting=_clean_tex(setting.group(0)) if setting and metric else None,
                ),
            )
            a.cells = [c for c in a.cells if c.column != "metric_speed"] + [cell]
            a.cells.sort(key=lambda c: table.columns.index(c.column) if c.column in table.columns else 99)
            filled += 1
    if not filled:
        return table, 0
    out = table.model_copy(update={"rows": rows})
    out.comparability = comparability(out)
    return out, filled
