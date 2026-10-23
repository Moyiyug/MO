"""Hybrid "slot" report flow (2026-10-12, design: docs/maintenance/2026-10-12-hybrid-slot-report-design.md).

The server decides WHAT the report says; the model may only decide HOW to say it.

* ``build_plan``        evidence packets + comparison table + outline -> per-chapter slots
                        (every fact slot has exactly one owner chapter, a fixed source,
                        fixed numbers and a deterministic template sentence)
* ``template_docs``     P0: a complete report from templates only (zero model calls)
* ``apply_verbalization`` P1: merge one JSON verbalization per chapter; every sentence is
                        validated (numbers, Latin entities, overclaim words, coverage) and a
                        failing sentence is replaced by its slots' template sentences
* ``decision_rules`` / ``conclusion_status`` / ``quick_read``  pure code

No function here calls a model or touches the network.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from urllib.parse import urlparse

from ..models.reader_report import NarrativeSentenceField
from .report_dedupe import collapse_boilerplate, near_duplicate, normalize as _dedupe_norm
from .write_first import Block, SectionDoc, Sentence

SECTION_ORDER = (
    "conclusion",
    "problem_framing",
    "research_landscape",
    "method_comparison",
    "gaps_and_contradictions",
    "experiment_plan",
    "decision_path",
    "limitations_and_references",
)
TITLES_ZH = {
    "conclusion": "结论：先给判断，再说边界",
    "problem_framing": "问题界定：我们到底要选什么",
    "research_landscape": "研究现状：资料里有什么",
    "method_comparison": "方法对比：数字和条件",
    "gaps_and_contradictions": "缺口与分歧：哪里还不确定",
    "experiment_plan": "验证计划：怎样补齐证据",
    "decision_path": "选型路径：什么情况选什么",
    "limitations_and_references": "局限与参考",
}
CHAPTER_NO = {key: index for index, key in enumerate(SECTION_ORDER, start=1)}
CHAPTER_ZH = dict(zip(SECTION_ORDER, "一二三四五六七八"))
DIM_ZH = {
    "technical_route": "技术路线清晰度",
    "reproducibility": "可复现性",
    "documentation": "文档完整度",
    "risks": "风险",
    "recommended_use_case": "适用场景",
    "engineering_fit": "工程适配",
    "maintenance": "维护情况",
    "performance": "性能",
    "research_value": "研究价值",
    "extensibility": "扩展性",
    "community": "社区活跃度",
    "license": "许可证",
}
STATUS_ZH = {"supported": "证据支持", "conditional": "有条件成立", "insufficient": "无法下结论"}
COLUMN_ZH = {
    "core_idea": "核心思路",
    "metric_accuracy": "精度指标",
    "metric_speed": "速度指标",
    "metric_memory": "内存占用",
    "data_requirements": "数据需求",
    "code_availability": "开源代码",
    "maintenance_activity": "维护活跃度",
    "reproducibility": "复现难度",
}
METRIC_COLUMNS = ("metric_accuracy", "metric_speed", "metric_memory")
UNKNOWN_CONDITION = {"未说明", "未知", "不详", "unknown", "n/a", "na", "none", "-", ""}


def _unknown(value: object) -> bool:
    text = str(value).strip().lower()
    return text in UNKNOWN_CONDITION or bool(re.fullmatch(r"(证据|原文|来源)?(中)?(未|没有)(在)?(证据|原文|来源)?(中)?(说明|给出|提及|报告)", text))


_BARE_NUMBER_RE = re.compile(r"\s*[-+]?\d+(?:\.\d+)?\s*")
MAX_FACT_SLOTS = 6
MAX_SENTENCE_CHARS = 220
NUMBER_RE = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w])")
_ANY_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
LATIN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_+\-]*[A-Za-z0-9+]|[A-Za-z]{2,}")
OVERCLAIM_RE = re.compile(r"(证明了|毫无疑问|一定会|必然|全面优于|所有场景|绝对|显著优于)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_DIM_TOPIC_RE = re.compile(r"^([\w.\-]+)\s*/\s*([a-z_]+)\s*:\s*(.*)$", re.S)
_SCORE_RE = re.compile(r"^\[([a-z_]+)\]\s*score=([0-9.]+)\s*:?\s*(.*)$", re.S)


# ---------------------------------------------------------------- model
@dataclass
class Slot:
    slot_id: str
    section_key: str
    kind: str  # fact | explain | gap | decision
    template: str
    refs: list[str] = field(default_factory=list)  # catalog refs (E#) for ledger anchors
    numbers: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    detail: str = ""  # short source excerpt the model may use to explain (never shown verbatim)
    owner_key: str = ""
    critical: bool = False
    paper_scoped: bool = False  # sentence rests on paper evidence: must read as a citation
    field: str = "paragraph"  # paragraph | lead | limitations | misconception_corrections | project_implications | follow_up_questions | teaching_examples

    def public(self) -> dict[str, object]:
        return {
            "slot_id": self.slot_id,
            "kind": self.kind,
            "statement": self.template,
            "numbers": self.numbers,
            "entities": self.entities,
            "detail": self.detail[:300],
            # paper-bound slots must be written as a citation of that paper (check_sentence)
            **({"paper": True} if self.paper_scoped else {}),
        }


@dataclass
class ChapterPlan:
    section_key: str
    title: str
    lead: list[Slot]
    body: list[Slot]
    lists: list[Slot]
    key_takeaway: str | None = None
    glossary: list[dict[str, str]] = field(default_factory=list)

    @property
    def slots(self) -> list[Slot]:
        return [*self.lead, *self.body, *self.lists]

    @property
    def verbalizable(self) -> list[Slot]:
        return [*self.lead, *self.body]


@dataclass
class SlotPlan:
    chapters: dict[str, ChapterPlan]
    catalogs: dict[str, dict[str, dict[str, object]]]
    status: str
    status_reasons: list[str]
    decisions: list[dict[str, str]]
    allowed_numbers: set[str]
    hidden: list[str] = field(default_factory=list)

    def dump(self) -> dict[str, object]:
        return {
            "status": self.status,
            "status_reasons": self.status_reasons,
            "decisions": self.decisions,
            "hidden": list(self.hidden),
            "chapters": {
                key: {
                    "title": ch.title,
                    "slots": [{**s.public(), "refs": s.refs, "field": s.field, "owner_key": s.owner_key} for s in ch.slots],
                }
                for key, ch in self.chapters.items()
            },
        }


@dataclass
class SentenceTrace:
    section_key: str
    text: str
    slot_ids: list[str]
    source: str  # "template" | "llm"
    reason: str = ""


# ---------------------------------------------------------------- helpers
def numbers_in(text: str) -> list[str]:
    return [_norm_number(n) for n in NUMBER_RE.findall(text or "")]


def _norm_number(value: str) -> str:
    if "." in value:
        value = value.rstrip("0").rstrip(".") or "0"
    return value


def latin_terms(text: str) -> set[str]:
    return {t.lower() for t in LATIN_RE.findall(text or "") if len(t) >= 2}


def _sid(*parts: object) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:10]


_EN_STUB = "的一份英文资料也讨论了这一主题（原文见依据链接）。"


def _mostly_chinese(text: str) -> bool:
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    latin = sum(1 for ch in text if ch.isascii() and ch.isalpha())
    return cjk >= latin


def _clean(text: str, limit: int = 110) -> str:
    text = _MD_LINK_RE.sub(r"\1", text or "")
    text = re.sub(r"[│├└─#*`>]+", " ", text)
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for mark in ("。", ". ", "；", "; "):
        pos = cut.rfind(mark)
        if pos >= limit * 0.5:
            return cut[: pos + 1].strip()
    return cut.rstrip() + "…"


def _repo_name(uri: str) -> str:
    parsed = urlparse(uri or "")
    if parsed.netloc.endswith("github.com"):
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2:
            return parts[1]
    return parsed.netloc or (uri or "该来源")


def _domain(uri: str) -> str:
    return urlparse(uri or "").netloc or "外部资料"


def _end(text: str) -> str:
    text = text.strip()
    if text.endswith(".") and not text.endswith(".."):
        text = text[:-1]
    return text if text.endswith(("。", "！", "？")) else text + "。"


def _cond_bits(cond) -> list[str]:
    if cond is None:
        return []
    bits = []
    for name, label in (("dataset", "数据集"), ("hardware", "硬件"), ("setting", "设置")):
        value = getattr(cond, name, None)
        if value and str(value).strip().lower() not in UNKNOWN_CONDITION:
            bits.append(f"{label} {value}")
    if getattr(cond, "measured_by", None) == "third_party":
        bits.append("第三方测量")
    return bits


# ---------------------------------------------------------------- table
def normalize_table(table):
    """No '未说明' in the published table: unknown conditions are removed (the
    renderer then shows only what the source actually states)."""
    if table is None:
        return None
    rows = []
    for row in table.rows:
        cells = []
        for cell in row.cells:
            cond = cell.conditions
            if cond is not None:
                update = {
                    name: None
                    for name in ("metric", "unit", "dataset", "hardware", "setting")
                    if getattr(cond, name) is not None and _unknown(getattr(cond, name))
                }
                if update:
                    cond = cond.model_copy(update=update)
                    cell = cell.model_copy(update={"conditions": cond})
                if cell.value and _BARE_NUMBER_RE.fullmatch(cell.value):
                    # a bare number means nothing to a reader: carry the unit/metric from the source
                    unit = (cond.unit or cond.metric or "").strip()
                    if unit and not _unknown(unit):
                        cell = cell.model_copy(update={"value": f"{cell.value.strip()} {unit}"})
                    elif cell.column == "metric_speed":
                        cell = cell.model_copy(update={"status": "not_reported", "value": "", "evidence_ids": [], "conditions": None})
            if cell.value and _unknown(cell.value):
                cell = cell.model_copy(update={"status": "not_reported", "value": "", "evidence_ids": [], "conditions": None})
            cells.append(cell)
        rows.append(row.model_copy(update={"cells": cells}))
    return table.model_copy(update={"rows": rows})


def _pad(label: str) -> str:
    """Spaces around a label only where it meets CJK with Latin (「的 Recall@10 为」 vs 「的准确率为」)."""
    label = str(label)
    if not label:
        return label
    return (" " if label[0].isascii() else "") + label + (" " if label[-1].isascii() else "")


def _metric_label(cell) -> str:
    cond = cell.conditions
    metric = getattr(cond, "metric", None) if cond else None
    if metric:
        key = " ".join(str(metric).split()).lower()
        return METRIC_ZH.get(key, metric)
    return COLUMN_ZH.get(cell.column, cell.column)


# common English metric names shown to Chinese readers (anything unknown stays verbatim)
METRIC_ZH = {
    "accuracy": "准确率", "acc": "准确率", "precision": "精确率", "recall": "召回率",
    "f1": "F1 值", "f1 score": "F1 值", "auc": "AUC", "roc auc": "ROC AUC", "logloss": "对数损失",
    "log loss": "对数损失", "rmse": "RMSE", "memory": "内存占用", "memory usage": "内存占用",
    "peak memory": "峰值内存", "training time": "训练时间", "train time": "训练时间",
    "build time": "构建时间", "index build time": "索引构建时间", "query time": "查询时间",
    "latency": "延迟", "throughput": "吞吐量", "qps": "QPS", "speedup": "加速比",
}


def _filled(row, column):
    cell = row.cell(column)
    return cell if cell is not None and cell.status == "filled" and cell.value else None


def _own(row, column):
    """A filled cell that is the repo's own data (not a number taken from a paper)."""
    cell = _filled(row, column)
    return cell if cell is not None and not cell.paper_scoped else None


def _paper_cell(row, column):
    cell = _filled(row, column)
    return cell if cell is not None and cell.paper_scoped else None


def paper_citation(row, cell) -> str:
    """'论文《X》在 Y 数据集上报告 Z' for a paper-scoped cell."""
    cond = cell.conditions
    title = cell.paper_title or "相关论文"
    ds = (cond.dataset or "").strip() if cond is not None else ""
    dataset = f"在 {ds}{'' if ds.endswith(('集', '数据')) else ' 数据集'}上" if ds else ""
    # name what the paper names (YOLO, Hierarchical NSW): "darknet（YOLO）" made the stance
    # judge answer neutral because the excerpt never says "darknet"
    subject = cond.model.strip() if cond is not None and cond.model else row.name
    metric = (cond.metric or "").strip() if cond is not None else ""
    of = f" 的 {metric} " if metric else " "
    return f"论文《{title}》{dataset}报告 {subject}{of}为 {cell.value}"


_OVERGENERAL_RE = re.compile(r"这正是|正是.{0,12}(?:要解决|所解决)|两个仓库|这说明(?:了)?(?:仓库|它们)|因此(?:仓库|这些仓库)")


def table_catalog_rows(table) -> list[dict[str, object]]:
    """Table cells as ledger-anchorable catalog rows (rule-checked, not model-judged)."""
    if table is None:
        return []
    from ..models.method_comparison import cell_claim_key

    out = []
    for row in table.rows:
        for cell in row.cells:
            if cell.status != "filled" or not cell.evidence_ids:
                continue
            out.append({
                "claim_id": f"table:{cell_claim_key(row, cell)}",
                "evidence_ids": list(cell.evidence_ids),
                "label": "fact",
                "relationship": "support",
                "requires_user_review": False,
                "topic": f"比较表·{row.name}·{cell.column}：{cell.value}",
                "_table": (row.method_id, cell.column),
            })
    return out


def _comparable(column: str, cells) -> bool:
    """Same rule as the table's comparability notes (models.method_comparison.condition_key)."""
    from ..models.method_comparison import condition_key

    keys = [condition_key(column, c.conditions) if c.conditions is not None else None for c in cells]
    return len(keys) >= 2 and None not in keys and len(set(keys)) == 1


# ---------------------------------------------------------------- decision rules
def decision_rules(table) -> list[dict[str, object]]:
    """Code-owned decision guide: (scenario, choice, why, refs-by-cell)."""
    if table is None or not table.rows:
        return []
    rules: list[dict[str, object]] = []
    names = [r.name for r in table.rows]
    for column in METRIC_COLUMNS:
        filled = [(row, _own(row, column)) for row in table.rows]
        have = [(row, cell) for row, cell in filled if cell is not None]
        missing = [row.name for row, cell in filled if cell is None]
        papers = [paper_citation(row, cell) for row in table.rows for cell in [_paper_cell(row, column)] if cell is not None]
        paper_note = ("；另有" + "；".join(papers) + "，这是论文自己的测试条件，不能当作仓库的基准") if papers else ""
        paper_cells = [(row.method_id, column) for row in table.rows if _paper_cell(row, column) is not None]
        if not have and not papers:
            continue
        label = COLUMN_ZH[column]
        if not have:
            rules.append({
                "scenario": f"最看重{label}",
                "choice": "暂不下结论",
                "why": f"{'、'.join(missing)} 都没有仓库自身的可比数据" + paper_note + "，需要先补测",
                "cells": paper_cells,
            })
            continue
        if len(have) == 1:
            row, cell = have[0]
            rules.append({
                "scenario": f"最看重{label}",
                "choice": "暂不下结论",
                "why": f"目前只有 {row.name} 有{_metric_label(cell)}数据（{cell.value}），"
                       f"{'、'.join(missing)} 没有可比数据，无法判断谁更好，需要先补测" + paper_note,
                "cells": [(row.method_id, column), *paper_cells],
            })
            continue
        values = []
        for row, cell in have:
            nums = numbers_in(cell.value)
            values.append((row, cell, float(nums[0]) if nums else None))
        if _comparable(column, [cell for _row, cell in have]) and all(v is not None for _r, _c, v in values):
            lower_better = column == "metric_memory"
            best = sorted(values, key=lambda item: item[2], reverse=not lower_better)[0]
            rules.append({
                "scenario": f"最看重{label}",
                "choice": best[0].name,
                "why": "相同条件下 " + "，".join(f"{r.name} 为 {c.value}" for r, c, _v in values) + paper_note,
                "cells": [(r.method_id, column) for r, _c, _v in values] + paper_cells,
            })
        else:
            rules.append({
                "scenario": f"最看重{label}",
                "choice": "需先统一测试条件",
                "why": "各方法的测量条件不同（" + "；".join(f"{r.name}：{c.value}" for r, c, _v in values) + "），不能直接比大小" + paper_note,
                "cells": [(r.method_id, column) for r, _c, _v in values] + paper_cells,
            })
    for column in ("reproducibility", "maintenance_activity"):
        have = [(row, _filled(row, column)) for row in table.rows]
        have = [(row, cell) for row, cell in have if cell is not None]
        if len(have) >= 2:
            rules.append({
                "scenario": f"更看重{COLUMN_ZH[column]}",
                "choice": "参考静态评估",
                "why": "；".join(f"{row.name}：{cell.value}" for row, cell in have) + "（MO 静态分析，未经实测）",
                "cells": [(row.method_id, column) for row, _c in have],
            })
    reqs = [(row, _filled(row, "data_requirements")) for row in table.rows]
    reqs = [(row, cell) for row, cell in reqs if cell is not None]
    if len(reqs) >= 2 and len({" ".join(str(c.value).split()) for _r, c in reqs}) == 1:
        # identical prerequisites do not separate the options; one shared row instead
        rules.append({
            "scenario": "数据规模与类型",
            "choice": "都可以考虑",
            "why": f"{'、'.join(r.name for r, _c in reqs)} 的前提相同：{reqs[0][1].value}，这一条不能用来区分",
            "cells": [(r.method_id, "data_requirements") for r, _c in reqs],
        })
        reqs = []
    for row, cell in reqs:
        if cell is not None:
            rules.append({
                "scenario": f"数据满足 {row.name} 的前提",
                "choice": f"可以考虑 {row.name}",
                "why": f"它的前提是：{cell.value}",
                "cells": [(row.method_id, "data_requirements")],
            })
    del names
    return rules[:6]


# ---------------------------------------------------------------- conclusion status
def conclusion_status(table, plan_facts: Sequence[Slot], gap_count: int, contradiction_count: int) -> tuple[str, list[str]]:
    """supported / conditional / insufficient, computed from the evidence only."""
    reasons: list[str] = []
    comparable_metric = False
    any_metric = False
    if table is not None:
        for column in METRIC_COLUMNS:
            have = [r for r in table.rows if _own(r, column)]  # paper-scoped numbers never decide the status
            any_metric = any_metric or bool(have)
            if len(have) >= 2 and _comparable(column, [_own(r, column) for r in have]):
                comparable_metric = True
    if not plan_facts:
        return "insufficient", ["没有可用的事实证据"]
    if comparable_metric and not contradiction_count and gap_count == 0:
        return "supported", ["关键指标在相同条件下可比"]
    if not comparable_metric:
        reasons.append("缺少同条件、可直接比较的实测指标")
    if contradiction_count:
        reasons.append("资料之间存在分歧")
    if gap_count:
        reasons.append("仍有证据缺口")
    if not any_metric and len(plan_facts) < 3:
        return "insufficient", reasons
    return "conditional", reasons


# ---------------------------------------------------------------- slot building
def _row_category(row: Mapping[str, object], evidence: Mapping[str, Mapping[str, object]]) -> tuple[str, dict]:
    topic = str(row.get("topic") or "")
    if row.get("_table"):
        return "table", {}
    if row.get("relationship") == "gap":
        return "gap", {}
    if row.get("relationship") == "contradiction":
        return "contradiction", {}
    match = _DIM_TOPIC_RE.match(topic)
    if match:
        method, dim, rest = match.groups()
        score = None
        for eid in row.get("evidence_ids") or []:
            quote = str((evidence.get(eid) or {}).get("quote_or_summary") or "")
            sm = _SCORE_RE.match(quote)
            if sm:
                score = sm.group(2)
        return "dimension", {"method": method, "dim": dim, "score": score, "rest": rest}
    sm = _SCORE_RE.match(topic)
    if sm:
        dim, score, rest = sm.groups()
        eid = next(iter(row.get("evidence_ids") or []), None)
        method = _repo_name(str((evidence.get(eid) or {}).get("source_uri") or ""))
        return "dimension", {"method": method, "dim": dim, "score": score, "rest": rest}
    if topic.lower().startswith("license header:"):
        return "license", {"license": topic.split(":", 1)[1].strip()}
    eid = next(iter(row.get("evidence_ids") or []), None)
    item = evidence.get(eid) or {}
    if str(item.get("source_type")) in {"repo_file", "SourceType.REPO_FILE"} and ":" in topic:
        return "file", {}
    return "web", {}


_PREFERRED = {
    "table": ("method_comparison",),
    "license": ("research_landscape", "problem_framing"),
    "file": ("research_landscape", "problem_framing"),
    "web": ("research_landscape", "method_comparison", "problem_framing"),
    "contradiction": ("gaps_and_contradictions",),
    "gap": ("gaps_and_contradictions", "limitations_and_references"),
}
_DIM_PREFERRED = {
    "technical_route": ("method_comparison", "research_landscape"),
    "risks": ("gaps_and_contradictions",),
    "reproducibility": ("experiment_plan",),
    "documentation": ("experiment_plan",),
    "recommended_use_case": ("decision_path",),
}
_FACT_CHAPTERS = (
    "problem_framing", "research_landscape", "method_comparison",
    "gaps_and_contradictions", "experiment_plan", "decision_path",
)


def _row_paper_scoped(row: Mapping[str, object], evidence, table) -> bool:
    if row.get("_table") and table is not None:
        method_id, column = row["_table"]
        trow = next((r for r in table.rows if r.method_id == method_id), None)
        cell = trow.cell(column) if trow is not None else None
        return bool(cell is not None and cell.paper_scoped)
    return any((evidence.get(e) or {}).get("paper_meta") for e in row.get("evidence_ids") or [])


def _fact_template(category: str, info: dict, row: Mapping[str, object], evidence, table) -> tuple[str, str]:
    topic = str(row.get("topic") or "")
    eid = next(iter(row.get("evidence_ids") or []), None)
    item = evidence.get(eid) or {}
    uri = str(item.get("source_uri") or "")
    if category == "table":
        method_id, column = row["_table"]
        trow = next(r for r in table.rows if r.method_id == method_id)
        cell = trow.cell(column)
        bits = _cond_bits(cell.conditions)
        where = f"（{'，'.join(bits)}）" if bits else ""
        if cell.paper_scoped:
            return _end(paper_citation(trow, cell) + where), ""
        if column in METRIC_COLUMNS:
            return _end(f"{trow.name} 的{_pad(_metric_label(cell))}为 {cell.value}{where}"), ""
        return _end(f"{trow.name} 的{COLUMN_ZH.get(column, column)}：{cell.value}{where}"), ""
    if category == "dimension":
        dim = DIM_ZH.get(info["dim"], info["dim"])
        detail = _clean(info.get("rest") or "", 300)
        if info.get("score"):
            m, sc = info["method"], info["score"]
            variants = (
                f"从代码和文档推断，{m} 的「{dim}」可以打 {sc} 分（满分一分，还没有实测验证）",
                f"MO 读了 {m} 的代码和文档，给它的「{dim}」打了 {sc} 分（满分一分），这是推断值而非实测",
                f"就「{dim}」而言，{m} 的推断得分是 {sc}（满分一分，未经实测）",
            )
            return _end(variants[int(_sid(m, dim), 16) % len(variants)]), detail
        return _end(f"MO 对 {info['method']} 的「{dim}」有一条推断性评估（尚未经过实测）"), detail
    if category == "license":
        return _end(f"{_repo_name(uri)} 采用 {info['license']}"), ""
    if category == "file":
        name, _, rest = topic.partition(":")
        rest = rest.strip()
        dep = re.match(r"^(\d+) dependencies$", rest)
        if dep:
            return _end(f"{_repo_name(uri)} 的 {name.strip()} 声明了 {dep.group(1)} 个运行时依赖"), ""
        return _end(f"{_repo_name(uri)} 的 {name.strip()} 记载：“{_clean(rest, 80)}”"), ""
    if category == "contradiction":
        return _end(f"资料之间存在分歧：{_clean(topic, 100)}"), ""
    meta = item.get("paper_meta")
    if meta:
        return _paper_fact(meta, item, topic)
    quote = _clean(str(item.get("quote_or_summary") or topic), 100).rstrip("。.;；…, ")
    if " " in quote and len(quote) >= 90:
        quote = quote.rsplit(" ", 1)[0] + "…"
    detail = _clean(str(item.get("quote_or_summary") or ""), 300)
    if not _mostly_chinese(quote):
        # never print an English excerpt; the model may paraphrase the detail in Chinese
        return _end(f"{_domain(uri)} {_EN_STUB[:-1]}"), detail or quote
    return _end(f"{_domain(uri)} 的资料原文：“{quote}”"), detail


def _paper_fact(meta: Mapping[str, object], item: Mapping[str, object], topic: str) -> tuple[str, str]:
    """Paper evidence is always written as a citation, never as a fact about the repo."""
    title = str(meta.get("paper_title") or "相关论文")
    raw = str(item.get("quote_or_summary") or topic)
    text, _, quote = raw.partition("\n> ")
    text = _clean(text, 100).rstrip("。.;；…, ")
    detail = _clean(quote or raw, 300)
    dataset = str(meta.get("dataset") or "")
    if text.startswith("（") or not _mostly_chinese(text):
        text = ""
    if str(item.get("locator") or "").startswith("card#number"):
        where = f"在 {dataset} 数据集上" if dataset else "（数据集见论文）"
        return _end(f"论文《{title}》{where}报告 {_clean(raw.partition(chr(10))[0], 60)}"), detail
    if text:
        return _end(f"论文《{title}》写到：{text}"), detail
    return _end(f"论文《{title}》有一段相关论述（原文为英文，见论文章节）"), detail


_LICENSE_TPL = re.compile(r"^(\S+) 采用 (.+)。$")


def _merge_same_facts(body: list[Slot]) -> list[Slot]:
    """Adjacent-fact merge: "A 采用 L。B 采用 L。" becomes one sentence citing both sources."""
    groups: dict[str, list[Slot]] = {}
    for slot in body:
        m = _LICENSE_TPL.match(slot.template)
        if m and slot.kind == "fact":
            groups.setdefault(m.group(2), []).append(slot)
    out: list[Slot] = []
    for slot in body:
        m = _LICENSE_TPL.match(slot.template)
        group = groups.get(m.group(2)) if m and slot.kind == "fact" else None
        if not group or len(group) < 2:
            out.append(slot)
            continue
        if slot is not group[0]:
            continue
        names = [_LICENSE_TPL.match(g.template).group(1) for g in group]
        out.append(Slot(
            slot_id=slot.slot_id, section_key=slot.section_key, kind="fact",
            template=f"{'、'.join(names[:-1])} 和 {names[-1]} 都采用 {m.group(2)}。",
            refs=list(dict.fromkeys(r for g in group for r in g.refs))[:2],
            numbers=sorted({n for g in group for n in g.numbers}),
            entities=sorted({e for g in group for e in g.entities}),
            detail=slot.detail, owner_key=slot.owner_key, critical=any(g.critical for g in group), field=slot.field,
        ))
    return out


def evidence_record_id(item: object) -> str:
    """V1 section rows cite evidence_id. A V2 packet stores EvidenceItem, whose key is id."""
    evidence_id = getattr(item, "evidence_id", None)
    if isinstance(evidence_id, str) and evidence_id:
        return evidence_id
    item_id = getattr(item, "id", None)
    if isinstance(item_id, str) and item_id:
        return item_id
    raise AttributeError("evidence item has no evidence_id or id")


def build_plan(
    *,
    outline,
    catalogs: Mapping[str, Mapping[str, Mapping[str, object]]],
    packets: Mapping[str, object],
    table,
) -> SlotPlan:
    evidence: dict[str, dict] = {}
    for packet in packets.values():
        for item in getattr(packet, "evidence", []) or []:
            evidence[evidence_record_id(item)] = item.model_dump(mode="json")
    catalogs = {key: dict(catalogs.get(key) or {}) for key in SECTION_ORDER}
    # table cells are anchorable in the chapters that talk about them
    t_rows = table_catalog_rows(table)
    for key in ("conclusion", "method_comparison", "decision_path"):
        start = len(catalogs[key]) + 1
        for offset, row in enumerate(t_rows):
            catalogs[key][f"E{start + offset}"] = row

    def refs_for(section: str, claim_id: str) -> list[str]:
        return [ref for ref, row in catalogs[section].items() if row.get("claim_id") == claim_id][:1]

    # ---- ownership: one owner chapter per fact (by claim id)
    candidates: dict[str, dict] = {}
    for section in SECTION_ORDER:
        for ref, row in catalogs[section].items():
            cid = str(row.get("claim_id"))
            entry = candidates.setdefault(cid, {"row": row, "sections": []})
            entry["sections"].append(section)
    owned: dict[str, list[tuple[str, dict, str, dict]]] = {key: [] for key in SECTION_ORDER}
    for cid, entry in candidates.items():
        row = entry["row"]
        category, info = _row_category(row, evidence)
        prefs = _DIM_PREFERRED.get(info.get("dim", ""), ()) if category == "dimension" else _PREFERRED.get(category, ())
        available = [s for s in entry["sections"] if s in _FACT_CHAPTERS or (category == "gap")]
        order = [s for s in prefs if s in available] + [s for s in _FACT_CHAPTERS if s in available]
        if category == "table":
            if row["_table"][1] not in (*METRIC_COLUMNS, "core_idea"):
                continue  # visible in the table and the decision guide; no prose copy
            order = ["method_comparison"]
        for section in dict.fromkeys(order):
            limit = MAX_FACT_SLOTS + (4 if section == "method_comparison" else 0)
            if len(owned[section]) < limit:
                owned[section].append((cid, row, category, info))
                break

    allowed_numbers: set[str] = set()
    for row in t_rows:  # table cells are evidence-attributed (or server-computed) values
        allowed_numbers.update(numbers_in(str(row.get("topic") or "")))
    chapters: dict[str, ChapterPlan] = {}
    plans = {str(getattr(p.section_key, "value", p.section_key)): p for p in outline.chapter_plans}
    all_facts: list[Slot] = []
    for section in SECTION_ORDER:
        body: list[Slot] = []
        lists: list[Slot] = []
        for cid, row, category, info in owned[section]:
            template, detail = _fact_template(category, info, row, evidence, table)
            refs = refs_for(section, cid)
            if not refs:
                continue
            nums = numbers_in(template)
            allowed_numbers.update(nums)
            # names inside the source excerpt are sourced too (lets the model paraphrase English excerpts)
            entities = sorted(latin_terms(template) | latin_terms(detail))
            slot = Slot(
                slot_id=f"S{CHAPTER_NO[section]}-{_sid(cid)}",
                section_key=section,
                kind="gap" if category == "gap" else "fact",
                template=template,
                refs=refs,
                numbers=nums,
                entities=entities,
                detail=detail,
                owner_key=cid,
                critical=section in {"conclusion", "decision_path"} or (category == "table" and row["_table"][1] in METRIC_COLUMNS),
                paper_scoped=_row_paper_scoped(row, evidence, table),
                field="limitations" if category == "gap" else "paragraph",
            )
            (lists if slot.field != "paragraph" else body).append(slot)
        body = _merge_same_facts(body)
        chapters[section] = ChapterPlan(section_key=section, title=TITLES_ZH[section], lead=[], body=body, lists=lists)
        all_facts.extend(s for s in body if s.kind == "fact")

    # ---- status (needs facts), then the chapters that summarize
    gap_items = list(getattr(outline, "evidence_gap_summary", []) or [])
    contradictions = sum(1 for ch in chapters.values() for s in ch.body if s.template.startswith("资料之间存在分歧"))
    status, reasons = conclusion_status(table, all_facts, len(gap_items), contradictions)
    rules = decision_rules(table)

    def explain(section: str, text: str, field_name: str = "lead", tag: str = "e") -> Slot | None:
        text = _end(_clean(text, 160))
        # explain text may never introduce a number the evidence does not contain
        if any(n not in allowed_numbers for n in numbers_in(text)):
            return None
        return Slot(slot_id=f"S{CHAPTER_NO[section]}-{tag}{_sid(text)}", section_key=section, kind="explain",
                    template=text, entities=sorted(latin_terms(text)), field=field_name)

    def add(section: str, slot: Slot | None, where: str = "lead") -> None:
        if slot is None:
            return
        ch = chapters[section]
        {"lead": ch.lead, "body": ch.body, "lists": ch.lists}[where].append(slot)

    plan_of = lambda key: plans.get(key)  # noqa: E731
    # problem framing: the question and what the reader will learn
    question = getattr(outline, "central_question", "") or ""
    # 2026-10-23 P1: no template guides (learning objectives / prerequisites / "这一部分…"
    # purpose leads), no misconception list, no gap restatement as an experiment step. The
    # question itself stays: it is the one framing sentence the reader needs.
    if question:
        add("problem_framing", explain("problem_framing", f"核心问题：{question}"))
    # gaps chapter: outline-level evidence gaps, stated once (the limitations chapter no longer repeats them)
    for index, gap in enumerate(gap_items[:2]):
        add("gaps_and_contradictions", explain("gaps_and_contradictions", gap, "limitations", f"g{index}"), "lists")
    # decision path: code-owned rules, anchored on table cells
    cell_ref = {row["_table"]: ref for ref, row in catalogs["decision_path"].items() if row.get("_table")}
    published_rules: list[dict[str, object]] = []
    for index, rule in enumerate(rules):
        refs = [cell_ref[c] for c in rule["cells"] if c in cell_ref][:2]
        text = _end(f"如果{rule['scenario']}：{rule['choice']}，因为{rule['why']}")
        nums = numbers_in(text)
        if any(n not in allowed_numbers for n in nums):
            continue
        published_rules.append(rule)
        slot = Slot(slot_id=f"S7-r{index}{_sid(text)}", section_key="decision_path", kind="decision" if refs else "explain",
                    template=text, refs=refs, numbers=nums, entities=sorted(latin_terms(text)), critical=True,
                    owner_key=f"rule:{index}")
        chapters["decision_path"].body.insert(index, slot)
    # conclusion: status + the strongest findings (summary wording, references the owner chapter)
    # 2026-10-23 P3: the status is printed in the report header; the conclusion is built from
    # numeric findings (table summary, decision rules, then the strongest numbered facts).
    thesis_ref = None
    metric_facts = [s for s in chapters["method_comparison"].body if s.numbers and s.critical]
    c_refs = {row["_table"]: ref for ref, row in catalogs["conclusion"].items() if row.get("_table")}
    if table is not None:
        for column in METRIC_COLUMNS:
            have = [r for r in table.rows if _filled(r, column)]
            if not have:
                continue
            missing = [r.name for r in table.rows if not _filled(r, column)]
            row = have[0]
            cell = _filled(row, column)
            ref = c_refs.get((row.method_id, column))
            if ref is None:
                continue
            tail = f"，而 {'、'.join(missing)} 没有可比数据" if missing else ""
            if cell.paper_scoped:
                # a paper's own benchmark: never phrase it as the repo's measured number
                text = _end(f"{paper_citation(row, cell)}（论文的测试条件，不是 {row.name} 的实测）")
            else:
                text = _end(f"{row.name} 的{_pad(_metric_label(cell))}是 {cell.value}{tail}")
            chapters["conclusion"].body.append(Slot(
                slot_id=f"S1-k{_sid(text)}", section_key="conclusion", kind="fact", template=text, refs=[ref],
                numbers=numbers_in(text), entities=sorted(latin_terms(text)), critical=True, owner_key=f"summary:{column}",
            ))
            thesis_ref = ref
            break
    for index, rule in enumerate(rules[:2]):
        ref = next((c_refs[c] for c in rule["cells"] if c in c_refs), None)
        if ref is None:
            continue
        text = _end(f"选型上，如果{rule['scenario']}，结论是：{rule['choice']}")
        chapters["conclusion"].body.append(Slot(
            slot_id=f"S1-d{index}{_sid(text)}", section_key="conclusion", kind="decision", template=text, refs=[ref],
            numbers=numbers_in(text), entities=sorted(latin_terms(text)), critical=True, owner_key=f"summary:rule:{index}",
        ))
    numbered = sum(1 for slot in chapters["conclusion"].body if slot.refs and slot.numbers)
    if numbered < 2:
        # the conclusion takes over (moves, not copies) the strongest numbered facts; a chapter
        # keeps at least two of its own facts so it is not hollowed out
        ranked = sorted(
            ((sec, slot) for sec in _FACT_CHAPTERS for slot in chapters[sec].body if slot.kind == "fact" and slot.refs),
            key=lambda item: ((2 if item[1].numbers else 0) + (1 if item[1].critical else 0)
                              - (4 if item[1].template.endswith(_EN_STUB) else 0)),
            reverse=True,
        )
        moved = 0
        for sec, slot in ranked:
            if moved >= 2 - numbered or (moved and not slot.numbers):
                break
            if moved and sum(1 for x in chapters[sec].body if x.kind == "fact") <= 2:
                continue
            chapters[sec].body.remove(slot)
            row = dict(catalogs[sec][slot.refs[0]])
            ref = f"E{len(catalogs['conclusion']) + 1}"
            catalogs["conclusion"][ref] = row
            slot.section_key, slot.refs, slot.critical = "conclusion", [ref], True
            slot.slot_id = f"S1-{slot.slot_id.split('-', 1)[1]}"
            chapters["conclusion"].body.append(slot)
            moved += 1
    del thesis_ref, metric_facts
    # limitations chapter: fully deterministic
    lim = chapters["limitations_and_references"]
    for index, gap in enumerate(gap_items[2:4]):
        s = explain("limitations_and_references", gap, "limitations", f"l{index}")
        if s:
            lim.lists.append(s)
    sources = []
    for item in evidence.values():
        uri = str(item.get("source_uri") or "")
        name = _repo_name(uri) if "github.com" in uri else _domain(uri)
        if name and name not in sources:
            sources.append(name)
    if sources:
        lim.body.append(Slot(slot_id="S8-src", section_key="limitations_and_references", kind="explain",
                             template=_end("主要资料来源包括：" + "、".join(sources[:8])), entities=sorted(latin_terms(" ".join(sources[:8])))))

    # ---- takeaways and glossary (deterministic)
    def weight(slot: Slot) -> int:
        return (3 if slot.critical else 0) + (2 if slot.numbers else 0) + (1 if slot.kind == "decision" else 0)

    for section, ch in chapters.items():
        ranked = sorted((s for s in ch.body if s.kind in {"fact", "decision"}), key=weight, reverse=True)
        ch.key_takeaway = ranked[0].template if ranked and weight(ranked[0]) >= 2 else None
    if table is not None:
        chapters["research_landscape"].glossary = [
            {"term": row.name, "definition": _filled(row, "core_idea").value}
            for row in table.rows if _filled(row, "core_idea")
        ][:4]
    # bound chapter size (model limits: <=4 paragraphs, <=16 annotated sentences)
    for ch in chapters.values():
        ch.body = ch.body[:10]
        ch.lead = ch.lead[:2]
    decisions = [{"scenario": r["scenario"], "choice": r["choice"], "why": r["why"]} for r in published_rules]
    return SlotPlan(chapters=chapters, catalogs=catalogs, status=status, status_reasons=reasons,
                    decisions=decisions, allowed_numbers=allowed_numbers)


# ---------------------------------------------------------------- docs
_LIST_FIELD = {
    "limitations": NarrativeSentenceField.LIMITATION,
    "misconception_corrections": NarrativeSentenceField.MISCONCEPTION_CORRECTION,
    "project_implications": NarrativeSentenceField.PROJECT_IMPLICATION,
    "follow_up_questions": NarrativeSentenceField.FOLLOW_UP_QUESTION,
    "teaching_examples": NarrativeSentenceField.TEACHING_EXAMPLE,
}


def _pieces(text: str) -> list[str]:
    from .reader_report_validation import split_narrative_sentences

    return [p.strip() for p in split_narrative_sentences(text) if p.strip()] or [text]


def _sentences(slot: Slot) -> list[Sentence]:
    """A template may hold two sentences; each piece carries the slot's refs."""
    if slot.template.endswith(_EN_STUB) and slot.section_key != "conclusion":
        return []  # an English excerpt the model did not paraphrase: nothing worth printing
    return [Sentence(text=p, refs=list(slot.refs), teaching=not slot.refs) for p in _pieces(slot.template)]


def _paragraphs_grouped(groups: list[list[Sentence]]) -> list[list[Sentence]]:
    """Up to four paragraphs; a slot's sentences are never split across paragraphs."""
    if not groups:
        return []
    size = max(2, -(-len(groups) // 4))
    return [[x for g in groups[i:i + size] for x in g] for i in range(0, len(groups), size)][:4]


def _paragraphs(sentences: list[Sentence]) -> list[list[Sentence]]:
    if not sentences:
        return []
    size = max(2, -(-len(sentences) // 4))
    return [sentences[i:i + size] for i in range(0, len(sentences), size)][:4]


def _doc(ch: ChapterPlan, lead: list[Sentence], paragraphs: list[list[Sentence]]) -> SectionDoc:
    blocks = [Block(NarrativeSentenceField.TITLE, None, [Sentence(ch.title)])]
    if lead:
        blocks.append(Block(NarrativeSentenceField.LEAD, None, lead))
    for index, sentences in enumerate(paragraphs, start=1):
        if sentences:
            blocks.append(Block(NarrativeSentenceField.PARAGRAPH, f"p{index}", sentences))
    counters: dict[str, int] = {}
    for slot in ch.lists:
        fld = _LIST_FIELD.get(slot.field)
        if fld is None:
            continue
        index = counters.get(slot.field, 0)
        if index >= 2:
            continue
        counters[slot.field] = index + 1
        blocks.append(Block(fld, str(index), [Sentence(p) for p in _pieces(slot.template)]))
    if not any(b.field is NarrativeSentenceField.PARAGRAPH for b in blocks):
        blocks.append(Block(NarrativeSentenceField.PARAGRAPH, "p1", [Sentence(f"现有资料没有为「{TITLES_ZH.get(ch.section_key, ch.section_key).split('：')[0]}」提供可引用的事实。", teaching=True)]))
    return SectionDoc(section_key=ch.section_key, blocks=blocks, glossary=list(ch.glossary), key_takeaway=ch.key_takeaway)


def template_docs(plan: SlotPlan) -> tuple[dict[str, SectionDoc], list[SentenceTrace]]:
    docs: dict[str, SectionDoc] = {}
    traces: list[SentenceTrace] = []
    for key, ch in plan.chapters.items():
        lead = [x for s in ch.lead for x in _sentences(s)]
        body = [_sentences(s) for s in ch.body]
        docs[key] = _doc(ch, lead, _paragraphs_grouped(body))
        traces.extend(SentenceTrace(key, s.template, [s.slot_id], "template") for s in ch.slots)
    return docs, traces


# ---------------------------------------------------------------- verbalization
def verbalize_payload(plan: SlotPlan, section: str, outline, *, regenerate: dict | None = None) -> dict[str, object]:
    ch = plan.chapters[section]
    chapter_plan = next((p for p in outline.chapter_plans if str(getattr(p.section_key, "value", p.section_key)) == section), None)
    payload: dict[str, object] = {
        "section_key": section,
        "title": ch.title,
        "conclusion_status": STATUS_ZH[plan.status],
        "chapter_purpose": getattr(chapter_plan, "purpose", "") if chapter_plan else "",
        "core_terms": list(getattr(outline, "core_terms", []) or [])[:6],
        "lead_slots": [s.public() for s in ch.lead],
        "body_slots": [s.public() for s in ch.body],
    }
    if regenerate:
        payload["regenerate"] = regenerate
    return payload


_REASON_ZH = {
    "length": "句子过长或为空",
    "uncovered": "这个槽位没有被写到",
    "repeat": "与前文重复",
    "missing_number": "漏掉了槽位里的数字，必须逐位保留",
    "number": "出现了槽位里没有的数字",
    "entity": "出现了槽位里没有的名称",
    "overclaim": "用了过强的绝对化措辞",
    "paper_overgeneral": "把论文结论推广成了对仓库的断言",
    "paper_subject": "论文来源的句子必须写成“论文《…》…”的引用句式",
}


def repair_payload(plan: SlotPlan, section: str, outline, failures: Sequence[Mapping]) -> dict[str, object] | None:
    """Per-item error feedback: only the failing slots go back to the model (max one round)."""
    ch = plan.chapters[section]
    by_id = {s.slot_id: s for s in ch.verbalizable}
    wanted = list(dict.fromkeys(i for f in failures for i in f.get("slot_ids", []) if i in by_id and by_id[i].refs))
    if not wanted:
        return None
    payload = verbalize_payload(plan, section, outline)
    payload["lead_slots"] = []
    payload["body_slots"] = [by_id[i].public() for i in wanted]
    payload["repair"] = [
        {
            "slot_ids": [i for i in f.get("slot_ids", []) if i in wanted],
            "rejected_sentence": f.get("rejected", ""),
            "problem": _REASON_ZH.get(str(f.get("reason")).split(":")[0], "未通过服务器核对")
            + (f"（{str(f.get('reason')).split(':', 1)[1]}）" if ":" in str(f.get("reason")) else ""),
        }
        for f in failures if any(i in wanted for i in f.get("slot_ids", []))
    ]
    return payload


def _allowed_terms(plan: SlotPlan, ch: ChapterPlan, outline) -> set[str]:
    terms: set[str] = set()
    for slot in ch.slots:
        terms |= latin_terms(slot.template) | latin_terms(slot.detail)
    for term in list(getattr(outline, "core_terms", []) or []):
        terms |= latin_terms(term)
    for other in plan.chapters.values():  # method names are always allowed
        for slot in other.body:
            terms |= set(slot.entities)
    terms |= {"mo", "ann", "anns", "knn", "qps", "recall", "python", "c", "api"}
    return terms


def check_sentence(text: str, slots: Sequence[Slot], *, kind: str, allowed_terms: set[str], status: str) -> str:
    """'' when the sentence may be published; otherwise the reason it is replaced."""
    if not text or len(text) > MAX_SENTENCE_CHARS:
        return "length"
    if any(getattr(s, "paper_scoped", False) for s in slots):
        # paper-bound sentences keep the citation phrasing and may not generalize to the repos
        if _OVERGENERAL_RE.search(text):
            return "paper_overgeneral"
        if "论文" not in text:
            return "paper_subject"
    allowed_numbers = {n for s in slots for n in s.numbers}
    # numbers in the server-owned statement itself are sourced (e.g. "128维" in a dataset name)
    # NUMBER_RE skips digits glued to CJK text ("128维"), so scan the statement leniently
    allowed_numbers |= {_norm_number(n) for s in slots for n in _ANY_NUMBER_RE.findall(s.template or "")}
    if kind != "fact":
        allowed_numbers = set()
    else:
        # numbers printed in the slot's own source excerpt are sourced too (the stance
        # check still verifies the sentence against that evidence afterwards)
        allowed_numbers |= {n for s in slots for n in numbers_in(s.detail or "")}
    extra = [n for n in numbers_in(text) if n not in allowed_numbers]
    if extra:
        return "number:" + ",".join(extra[:3])
    unknown = sorted(t for t in latin_terms(text) if t not in allowed_terms)
    if unknown:
        return "entity:" + ",".join(unknown[:3])
    if status != "supported" and OVERCLAIM_RE.search(text):
        return "overclaim"
    if kind == "fact":
        need = {n for s in slots for n in s.numbers}
        have = set(numbers_in(text))
        if not need <= have:
            return "missing_number"
    return ""


def apply_verbalization(
    plan: SlotPlan, section: str, response, outline, *, seen_free_text: list[str] | None = None,
    retry=None, failures: list[dict] | None = None,
) -> tuple[SectionDoc, list[SentenceTrace]]:
    """Merge one model answer; every rejected sentence falls back to its slot templates.

    ``seen_free_text`` carries explanation sentences already published in earlier
    chapters: a near-duplicate explanation (boilerplate) is rejected here.
    """
    seen = seen_free_text if seen_free_text is not None else []
    ch = plan.chapters[section]
    by_id = {s.slot_id: s for s in ch.verbalizable}
    terms = _allowed_terms(plan, ch, outline)
    covered: set[str] = set()
    traces: list[SentenceTrace] = []
    # retry answers (one per-item error-feedback round), indexed by the slots they state
    retry_items = [
        it for p in (getattr(retry, "paragraphs", None) or []) for it in p.sentences
    ] + list(getattr(retry, "lead", None) or [])
    retry_used: set[int] = set()

    def from_retry(slot_ids) -> list[Sentence] | None:
        wanted = set(slot_ids)
        picked = [i for i, it in enumerate(retry_items)
                  if i not in retry_used and wanted & set(it.slot_ids or [])]
        if not picked:
            return None
        retry_used.update(picked)
        return convert([retry_items[i] for i in picked], allow_retry=False, record=False) or None

    def convert(items, allow_retry: bool = True, record: bool = True) -> list[Sentence]:
        out: list[Sentence] = []
        for item in items or []:
            ids = [i for i in dict.fromkeys(item.slot_ids or []) if i in by_id]
            slots = [by_id[i] for i in ids]
            fact_slots = [s for s in slots if s.refs]
            kind = "fact" if fact_slots else "explain"
            text = zh_dimension_keys(" ".join(str(item.text or "").split()))
            already = bool(fact_slots) and all(s.slot_id in covered for s in fact_slots)
            reason = "missing_number" if already else check_sentence(
                text, fact_slots or slots, kind=kind, allowed_terms=terms, status=plan.status)
            if already and numbers_in(text):
                continue  # a fact is stated once
            if reason == "missing_number" and not numbers_in(text) and not any(
                near_duplicate(text, other) or _dedupe_norm(text) == _dedupe_norm(other) for other in seen
            ) and not check_sentence(text, fact_slots, kind="explain", allowed_terms=terms, status=plan.status):
                # a digit-free sentence that explains a fact stated elsewhere (or still to be
                # stated): publish it as a cited support sentence; it does not cover the slot
                refs = list(dict.fromkeys(r for s in fact_slots for r in s.refs))[:2]
                for piece in _pieces(_end(text)):
                    out.append(Sentence(text=piece, refs=refs))
                    traces.append(SentenceTrace(section, piece, ids, "llm", "support"))
                continue
            if already:
                continue  # an extra sentence about a covered fact that did not pass: drop it
            if not reason and kind != "fact" and any(
                near_duplicate(text, other) or _dedupe_norm(text) == _dedupe_norm(other) for other in seen
            ):
                reason = "repeat"
            if reason and not slots:
                traces.append(SentenceTrace(section, text, ids, "dropped", reason))
            if reason and slots and record and failures is not None:
                failures.append({"slot_ids": [s.slot_id for s in slots], "rejected": text, "reason": reason})
            if reason and slots and allow_retry and retry_items:
                fixed = from_retry([s.slot_id for s in slots if s.slot_id not in covered])
                if fixed:
                    traces.append(SentenceTrace(section, text, ids, "rejected", reason))
                    out.extend(fixed)
                    continue
            if reason and not allow_retry:
                continue  # a failed retry sentence: the caller falls back to templates
            if reason:
                for slot in slots:
                    if slot.slot_id not in covered:
                        covered.add(slot.slot_id)
                        out.extend(_sentences(slot))
                        traces.append(SentenceTrace(section, slot.template, [slot.slot_id], "template", reason))
                continue
            covered.update(s.slot_id for s in slots)
            refs = list(dict.fromkeys(r for s in fact_slots for r in s.refs))[:2]
            for piece in _pieces(_end(text)):
                out.append(Sentence(text=piece, refs=refs, teaching=not refs))
                traces.append(SentenceTrace(section, piece, ids, "llm"))
                if not refs:
                    seen.append(piece)
        return out

    lead = convert(getattr(response, "lead", None) or [])
    paragraphs = [convert(p.sentences) for p in (getattr(response, "paragraphs", None) or [])[:4]]
    paragraphs = [p for p in paragraphs if p]
    missing = [s for s in ch.verbalizable if s.refs and s.slot_id not in covered]
    if missing and retry_items:
        recovered = from_retry([s.slot_id for s in missing]) or []
        if recovered:
            paragraphs.append(recovered) if len(paragraphs) < 4 else paragraphs[-1].extend(recovered)
        missing = [s for s in missing if s.slot_id not in covered]
    if missing and failures is not None:
        failures.extend({"slot_ids": [s.slot_id], "rejected": "", "reason": "uncovered"} for s in missing)
    if missing:
        tail = [x for s in missing for x in _sentences(s)]
        traces.extend(SentenceTrace(section, s.template, [s.slot_id], "template", "uncovered") for s in missing)
        if paragraphs and len(paragraphs) >= 4:
            paragraphs[-1].extend(tail)
        else:
            paragraphs.append(tail)
    if not lead:
        lead = [x for s in ch.lead for x in _sentences(s)]
        traces.extend(SentenceTrace(section, s.template, [s.slot_id], "template", "no_lead") for s in ch.lead)
    for slot in ch.lists:
        traces.append(SentenceTrace(section, slot.template, [slot.slot_id], "template", "list"))
    doc = _doc(ch, lead, paragraphs)
    title = chapter_title(getattr(response, "title", None), ch, terms, plan)
    if title:
        doc.blocks[0].sentences[0].text = title
    return doc, traces


_TITLE_BAD = re.compile(r"[。！？?!\n]|本章|这份报告|研究现状|问题界定|^结论$")


def chapter_title(raw: object, ch: "ChapterPlan", terms: set[str], plan: "SlotPlan") -> str | None:
    """A model heading for this chapter, accepted only when it is short and adds nothing new:
    every number and Latin-script name must come from the chapter's own slots / core terms."""
    text = " ".join(str(raw or "").split()).strip("「」\"' ：:")
    if not (4 <= len(text) <= 26) or _TITLE_BAD.search(text):
        return None
    slot_text = " ".join(s.template for s in ch.slots)
    if any(n not in numbers_in(slot_text) for n in numbers_in(text)):
        return None
    allowed = {t.lower() for t in terms} | {t.lower() for t in latin_terms(slot_text)}
    if any(t.lower() not in allowed for t in latin_terms(text)):
        return None
    return text


_HOST = {"problem_framing": "research_landscape", "research_landscape": "method_comparison",
         "gaps_and_contradictions": "method_comparison", "experiment_plan": "gaps_and_contradictions",
         "decision_path": "method_comparison"}


def fold_thin_chapters(plan: "SlotPlan") -> list[str]:
    """P1/P3: a chapter with at most one cited fact is folded into its host chapter (facts move,
    catalog rows are copied) and hidden; the report outline is whatever chapters keep evidence."""
    hidden: list[str] = []
    for key in SECTION_ORDER:
        if key in {"conclusion", "method_comparison", "limitations_and_references"}:
            continue
        ch = plan.chapters.get(key)
        if ch is None:
            continue
        facts = [s for s in ch.body if s.kind in {"fact", "decision"} and s.refs]
        if len(facts) > 1:
            continue
        host_key = _HOST.get(key, "method_comparison")
        while host_key in hidden:
            host_key = _HOST.get(host_key, "method_comparison")
        host = plan.chapters[host_key]
        for slot in facts:
            ch.body.remove(slot)
            new_refs = []
            for ref in slot.refs:
                row = dict(plan.catalogs[key].get(ref) or {})
                new = f"E{len(plan.catalogs[host_key]) + 1}"
                plan.catalogs[host_key][new] = row
                new_refs.append(new)
            slot.section_key, slot.refs = host_key, new_refs
            slot.slot_id = f"S{CHAPTER_NO[host_key]}-{slot.slot_id.split('-', 1)[1]}"
            host.body.append(slot)
        ch.key_takeaway = None
        # gap notes of a folded chapter go with it
        for slot in list(ch.lists):
            if slot.field == "limitations":
                ch.lists.remove(slot)
                plan.chapters["limitations_and_references"].lists.append(slot)
        hidden.append(key)
    lim = plan.chapters.get("limitations_and_references")
    if lim is not None and not lim.lists and not lim.body:
        hidden.append("limitations_and_references")
    plan.hidden = hidden
    return hidden


def source_stub_slot_ids(plan: "SlotPlan", section_key: str, slot_ids: Sequence[str]) -> list[str]:
    ch = plan.chapters.get(section_key)
    if ch is None:
        return []
    return [s.slot_id for s in ch.slots if s.slot_id in set(slot_ids) and s.template.endswith(_EN_STUB)]


_DIM_KEY_RE = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(sorted(DIM_ZH, key=len, reverse=True)) + r")(?![A-Za-z0-9_])")


def zh_dimension_keys(text: str) -> str:
    """Model sometimes echoes internal keys like 「research_value」; show the Chinese name."""
    return _DIM_KEY_RE.sub(lambda m: DIM_ZH[m.group(1)], text)


def replace_with_templates(doc: SectionDoc, plan: SlotPlan, text: str, slot_ids: Sequence[str], placed: set[str]) -> bool:
    """Swap one published model sentence for its slot templates (after a failed stance check)."""
    ch = plan.chapters.get(doc.section_key)
    if ch is None:
        return False
    slots = [s for s in ch.slots if s.slot_id in set(slot_ids) and s.refs and s.slot_id not in placed]
    placed.update(s.slot_id for s in slots)
    target = " ".join(text.split())
    for block in doc.blocks:
        for index, sentence in enumerate(block.sentences):
            if " ".join(sentence.text.split()) == target:
                block.sentences[index:index + 1] = [x for s in slots for x in _sentences(s)]
                doc.blocks = [b for b in doc.blocks if b.sentences]
                return True
    return False


# ---------------------------------------------------------------- report-level checks
def cross_chapter_repeats(docs: Mapping[str, SectionDoc]) -> list[tuple[str, str, str]]:
    """Pairs of near-duplicate sentences in different chapters (should be empty)."""
    seen: list[tuple[str, str]] = []
    repeats = []
    for key in SECTION_ORDER:
        doc = docs.get(key)
        if doc is None:
            continue
        for block in doc.blocks:
            if block.field is NarrativeSentenceField.TITLE:
                continue
            for s in block.sentences:
                for other_key, other in seen:
                    if other_key != key and near_duplicate(s.text, other):
                        repeats.append((other_key, key, s.text))
                seen.append((key, s.text))
    return repeats


_EMPTY_SOURCE_RE = re.compile(
    r"(资料|文章|来源|文档|页面|博客|帖子)[^。！？]{0,8}(也|同样|还)?(讨论|提到|涉及|谈到)了?(这一|该|相关|同一|此)(主题|话题|问题|方向)"
    r"|有一段相关论述|原文为英文[，,]?\s*见论文章节"
)
_SOURCE_META_RE = re.compile(r"^[^0-9。！？]{0,12}(这两处|这些|上述|这几处|两份|几份)(线索|资料|来源)[^0-9]*$")


def drop_empty_source_mentions(docs: Mapping[str, SectionDoc]) -> list[tuple[str, str]]:
    """Code-level backstop: never publish 'X 的一份英文资料也讨论了这一主题' (says nothing)."""
    dropped: list[tuple[str, str]] = []
    for key in SECTION_ORDER:
        doc = docs.get(key)
        if doc is None:
            continue
        for block in doc.blocks:
            if block.field is NarrativeSentenceField.TITLE:
                continue
            keep = []
            for sentence in block.sentences:
                parts = [p for p in re.split(r"(?<=[。！？])", sentence.text) if p.strip()]
                good = [p for p in parts if not _EMPTY_SOURCE_RE.search(p)]
                if len(good) < len(parts):
                    good = [p for p in good if not _SOURCE_META_RE.match(p.strip())]
                    dropped.extend((key, p) for p in parts if p not in good)
                    sentence.text = "".join(good).strip()
                if sentence.text:
                    keep.append(sentence)
            block.sentences[:] = keep
        doc.blocks = [b for b in doc.blocks if b.sentences or b.field is NarrativeSentenceField.TITLE]
    return dropped


def _restates(prev: str, cur: str) -> bool:
    """cur adds nothing to prev: same identifiers/numbers and >=65% of its bigrams already in prev."""
    from .report_dedupe import normalize

    a, b = normalize(prev), normalize(cur)
    if len(b) < 15:
        return False
    if not set(re.findall(r"\d+(?:\.\d+)?", cur)) <= set(re.findall(r"\d+(?:\.\d+)?", prev)):
        return False
    words = lambda t: {w.lower() for w in re.findall(r"[A-Za-z][\w\-+.]*", t)}
    if not words(cur) <= words(prev):  # a different library/entity is a different fact
        return False
    bi = lambda t: {t[i:i + 2] for i in range(len(t) - 1)}
    return len(bi(b) & bi(a)) / len(bi(b)) >= 0.65


def trim_inner_restatements(docs: Mapping[str, SectionDoc]) -> list[tuple[str, str]]:
    """One sentence object holding "X。X'。" (second part restates the first): keep the first."""
    trimmed: list[tuple[str, str]] = []
    for key in SECTION_ORDER:
        doc = docs.get(key)
        if doc is None:
            continue
        for block in doc.blocks:
            if block.field is NarrativeSentenceField.TITLE:
                continue
            for sentence in block.sentences:
                parts = [p for p in re.split(r"(?<=[。！？])", sentence.text) if p.strip()]
                if len(parts) < 2:
                    continue
                kept: list[str] = []
                for part in parts:
                    if any(_restates(k, part) for k in kept):
                        trimmed.append((key, part))
                        continue
                    kept.append(part)
                if len(kept) < len(parts):
                    sentence.text = "".join(kept)
    return trimmed


def dedupe_free_text(docs: Mapping[str, SectionDoc]) -> list[tuple[str, str]]:
    """Backstop for explanation sentences only. Fact sentences cannot repeat by
    construction (one owner chapter per fact), and short templated facts about
    different objects ("A 采用 X" / "B 采用 X") must never be merged."""
    kept: list[str] = []
    removed: list[tuple[str, str]] = []
    for key in SECTION_ORDER:
        doc = docs.get(key)
        if doc is None:
            continue
        for block in list(doc.blocks):
            if block.field is NarrativeSentenceField.TITLE:
                continue
            prev = None
            for sentence in list(block.sentences):
                if prev is not None and _restates(prev.text, sentence.text):
                    # adjacent restatement (e.g. verbalizer echoed a clause it already wrote)
                    prev.refs = list(dict.fromkeys([*prev.refs, *sentence.refs]))
                    block.sentences.remove(sentence)
                    removed.append((key, sentence.text))
                    continue
                prev = sentence
                if sentence.refs:
                    continue
                if any(near_duplicate(sentence.text, seen) for seen in kept) and len(block.sentences) > 1:
                    block.sentences.remove(sentence)
                    removed.append((key, sentence.text))
                    continue
                kept.append(sentence.text)
    return removed


def collapse_doc_boilerplate(
    docs: Mapping[str, SectionDoc], traces: list[SentenceTrace] | None = None
) -> list[tuple[str, str, str]]:
    """Per chapter, drop repeated boilerplate clauses (numbers always kept).

    Returns [(section_key, old, new)] and rewrites matching trace texts in place so the
    stance/swap bookkeeping keyed by sentence text keeps working.
    """
    changed: list[tuple[str, str, str]] = []
    for key in SECTION_ORDER:
        doc = docs.get(key)
        if doc is None:
            continue
        sentences = [
            sentence
            for block in doc.blocks
            if block.field is not NarrativeSentenceField.TITLE
            for sentence in block.sentences
        ]
        rewritten = collapse_boilerplate([sentence.text for sentence in sentences])
        for sentence, new in zip(sentences, rewritten):
            if new != sentence.text:
                changed.append((key, sentence.text, new))
                sentence.text = new
    if traces:
        mapping = {(key, old): new for key, old, new in changed}
        for trace in traces:
            new = mapping.get((trace.section_key, trace.text))
            if new is not None:
                trace.text = new
    return changed


def quick_read(plan: SlotPlan, docs: Mapping[str, SectionDoc]) -> dict[str, object]:
    del docs
    tldr = " ".join(s.template for s in plan.chapters["conclusion"].lead) or next(
        (s.template for s in plan.chapters["conclusion"].body if s.refs and s.numbers),
        next((s.template for s in plan.chapters["conclusion"].body), ""),
    )
    takeaways: list[str] = []
    for key in SECTION_ORDER:
        ch = plan.chapters.get(key)
        if not (ch and ch.key_takeaway) or any(near_duplicate(ch.key_takeaway, t) for t in takeaways):
            continue
        nums = {n for n in numbers_in(ch.key_takeaway) if "." in n}
        if nums and any(nums & set(numbers_in(t)) for t in takeaways):
            continue  # same measurement already summarized
        takeaways.append(ch.key_takeaway)
    # measured / sourced facts first, MO's own inference scores last
    takeaways.sort(key=lambda t: "静态推断" in t)
    # a takeaway that only restates a decision-guide row adds nothing (the table is right below)
    whys = [_dedupe_norm(str(d.get("why") or "")) for d in plan.decisions]
    takeaways = [t for t in takeaways
                 if not any(len(w) >= 10 and w in _dedupe_norm(t) for w in whys)
                 and not any(near_duplicate(t, f"{d.get('scenario', '')}：{d.get('why', '')}") for d in plan.decisions)]
    # say "MO 静态推断 / 满分一分 / 未经实测" once, not on every bullet
    takeaways = collapse_boilerplate(takeaways)
    glossary = [g for ch in plan.chapters.values() for g in ch.glossary][:8]
    return {
        "tldr": tldr,
        "key_takeaways": takeaways[:5],
        "decision_guide": [dict(d) for d in plan.decisions][:4],
        "glossary": glossary,
    }
