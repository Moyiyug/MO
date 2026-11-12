"""Deterministic checks of declared conditions. Callers resolve their own source IDs."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field

from ..models.experiment_design import DesignIssue, ExperimentDesign, ExperimentReview


def _hash(value: object) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def design_fingerprint(spec: ExperimentDesign) -> str:
    return _hash(spec.model_dump(mode="json"))


@dataclass(frozen=True)
class DesignSource:
    id: str
    version: str
    content_hash: str
    facts: Mapping[str, object] = field(default_factory=dict, compare=False, hash=False)

    @property
    def identity(self) -> tuple[str, str, str]:
        return self.id, self.version, self.content_hash


def design_source_binding(sources: Mapping[str, DesignSource]) -> str:
    return _hash(sorted({source.identity for source in sources.values()}))


def structured_source_conditions(text: str) -> dict[str, object]:
    """Read literal, explicitly named conditions from a bounded JSON source excerpt."""
    if len(text) > 64 * 1024 or not text.lstrip().startswith("{"):
        return {}
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return {}
    fields = data.get("experiment_conditions") if isinstance(data, dict) else None
    if not isinstance(fields, dict):
        return {}
    return {key: value for key, value in fields.items() if key in ExperimentDesign.model_fields and
            key not in {"schema_version", "evidence_refs"}}


def check_experiment_design(spec: ExperimentDesign) -> list[DesignIssue]:
    """Check declared conditions without resolving source references."""
    return _check(spec, None)


def declared_base_capacity(spec: ExperimentDesign) -> int | None:
    if spec.disjoint_query_base is True and spec.total_samples is not None and spec.held_out_samples is not None:
        return spec.total_samples - spec.held_out_samples
    return None


def _check(spec: ExperimentDesign, scopes: Mapping[str, DesignSource] | None) -> list[DesignIssue]:
    issues = []
    invalid_sizes = sorted({size for size in spec.planned_base_sizes if size < 1})
    if invalid_sizes:
        sizes = "、".join(map(str, invalid_sizes))
        issues.append(DesignIssue(code="INVALID_BASE_SIZE", field="planned_base_sizes", severity="block",
                                  message=f"底库大小必须至少为 1。无效值为 {sizes}。"))
    available = declared_base_capacity(spec)
    if available is not None and (available < 0 or any(size > available for size in spec.planned_base_sizes)):
        issues.append(DesignIssue(
            code="SAMPLE_CAPACITY_EXCEEDED", field="planned_base_sizes", severity="block",
            message=f"总量 {spec.total_samples} 留出 {spec.held_out_samples} 后，底库最多 {max(available, 0)} 条。",
        ))
    if spec.evaluation_goal == "same_corpus_accuracy":
        candidate = (scopes or {}).get(spec.candidate_scope or "")
        truth = (scopes or {}).get(spec.truth_scope or "")
        if scopes is None:
            mismatch = bool(spec.candidate_scope and spec.truth_scope and spec.candidate_scope != spec.truth_scope)
        else:
            mismatch = bool(candidate and truth and candidate.identity != truth.identity)
        if mismatch:
            issues.append(DesignIssue(code="TRUTH_SCOPE_MISMATCH", field="truth_scope", severity="block",
                                      message="同库准确性需要基于同一底库计算真值；若要测覆盖损失，请明确采用覆盖实验。"))
        elif candidate is None or truth is None:
            issues.append(DesignIssue(code="COMPARISON_SCOPE_UNKNOWN", field="truth_scope", severity="question",
                                      message="同库准确性要求候选库与真值来自同一数据集合，请确认两者的版本和范围。"))
    if spec.claimed_single_factor is True and len(spec.varied_factors) > 1:
        issues.append(DesignIssue(code="MULTIPLE_FACTORS_CHANGED", field="varied_factors", severity="block",
                                  message="单变量实验同时改变了多个因素。请固定其他因素或调整因果表述。"))
    if spec.returned_k is not None and spec.returned_k == spec.truth_k:
        issues.append(DesignIssue(code="EQUAL_SET_SIZE_METRICS", field="returned_k", severity="note",
                                  message="只有两组都包含该数量的不同对象时，precision 与 recall 的分母才相同。"))
    return issues


def review_experiment_design(
    spec: ExperimentDesign | None,
    sources: Mapping[str, DesignSource],
    *,
    scopes: Mapping[str, DesignSource] | None = None,
    source_binding: str | None = None,
) -> ExperimentReview:
    binding = source_binding or design_source_binding(sources)
    if spec is None:
        issue = DesignIssue(code="EXPERIMENT_DESIGN_MISSING", field="experiment_design", severity="question",
                            message="还需确认用于检验目标的最小实验条件。")
        return ExperimentReview(design_hash=_hash(None), source_binding=binding, status="needs_information",
                                issues=[issue], unconfirmed_fields=[issue.field])

    scopes = scopes or {}
    issues = _check(spec, scopes)
    missing_conditions = not any((
        spec.total_samples is not None, spec.held_out_samples is not None, spec.disjoint_query_base is not None,
        spec.planned_base_sizes, spec.evaluation_goal != "other", spec.candidate_scope, spec.truth_scope,
        spec.returned_k, spec.truth_k, spec.varied_factors, spec.claimed_single_factor is not None,
    ))
    if missing_conditions:
        issues.append(DesignIssue(code="EXPERIMENT_CONDITIONS_MISSING", field="experiment_design", severity="question",
                                  message="已有实验目标。还需写明至少一项影响验证的条件。"))
    checked = ["objective", "evaluation_goal"]
    for name in ("held_out_samples", "disjoint_query_base", "planned_base_sizes", "returned_k", "truth_k",
                 "varied_factors", "claimed_single_factor"):
        if getattr(spec, name) not in (None, []):
            checked.append(name)
    unknown = {"experiment_design"} if missing_conditions else set()
    # The dataset size is a source fact. The holdout and split can be declared choices.
    for name in dict.fromkeys(("total_samples", *spec.evidence_refs)):
        value = getattr(spec, name)
        if value is None:
            continue
        refs = spec.evidence_refs.get(name, [])
        located = refs and all(ref in sources for ref in refs)
        agrees = located and all(name not in sources[ref].facts or
                                 (type(sources[ref].facts[name]) is type(value) and sources[ref].facts[name] == value)
                                 for ref in refs)
        if agrees:
            checked.append(name)
        else:
            unknown.add(name)
    for name in sorted(unknown):
        issues.append(DesignIssue(code="SOURCE_SUPPORT_UNCONFIRMED", field=name, severity="question",
                                  message="所填条件未能定位到有效来源，或与已记录的来源条件冲突。"))
    for name in ("candidate_scope", "truth_scope"):
        scope = getattr(spec, name)
        if scope and scope in scopes:
            checked.append(name)
        elif scope or spec.evaluation_goal != "other":
            unknown.add(name)
            if spec.evaluation_goal == "corpus_coverage":
                issues.append(DesignIssue(code="COMPARISON_SCOPE_UNKNOWN", field=name, severity="question",
                                          message="请确认该范围指向的数据集合和版本。"))
    if spec.planned_base_sizes:
        capacity_fields = ["total_samples", "disjoint_query_base"]
        if spec.disjoint_query_base:
            capacity_fields.append("held_out_samples")
        missing = [name for name in capacity_fields if getattr(spec, name) is None]
        if missing:
            unknown.update(missing)
            issues.append(DesignIssue(code="SAMPLE_CAPACITY_UNKNOWN", field="planned_base_sizes", severity="question",
                                      message="请确认数据总量、留出量和查询与底库是否互斥，再核对底库容量。"))
    if spec.claimed_single_factor and not spec.varied_factors:
        unknown.add("varied_factors")
        issues.append(DesignIssue(code="VARIED_FACTOR_UNKNOWN", field="varied_factors", severity="question",
                                  message="请明确单变量实验中实际改变的因素。"))
    status = ("blocked" if any(issue.severity == "block" for issue in issues) else
              "needs_information" if unknown or any(issue.severity == "question" for issue in issues) else
              "conditionally_consistent")
    return ExperimentReview(design_hash=design_fingerprint(spec), source_binding=binding, status=status,
                            issues=issues, checked_fields=sorted(set(checked) - unknown),
                            unconfirmed_fields=sorted(unknown))


def design_needs_confirmation(spec: ExperimentDesign | None, review: ExperimentReview) -> bool:
    if any(issue.code in {"EXPERIMENT_DESIGN_MISSING", "EXPERIMENT_CONDITIONS_MISSING", "DESIGN_REVIEW_STALE", "COMPARISON_SCOPE_UNKNOWN",
                          "SAMPLE_CAPACITY_UNKNOWN", "VARIED_FACTOR_UNKNOWN"} for issue in review.issues):
        return True
    # A cited but unconfirmed denominator changes the interpretation of the result.
    if {"returned_k", "truth_k"}.intersection(review.unconfirmed_fields):
        return True
    if spec is None or not spec.planned_base_sizes:
        return False
    capacity_fields = {"total_samples", "disjoint_query_base"}
    if spec.disjoint_query_base:
        capacity_fields.add("held_out_samples")
    return bool(capacity_fields.intersection(review.unconfirmed_fields))
