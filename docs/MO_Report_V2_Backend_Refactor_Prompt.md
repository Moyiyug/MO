# MO Report v2 后端重构开发提示词（Claude Code + DeepSeek）

> 使用方式：把本文完整交给 Claude Code。Claude Code 负责读取仓库、按计划拆任务、调用 DeepSeek 生成/修改代码、运行测试并修复。本文包含开发约束、目标结构、代码示例、测试要求和验收清单。
>
> 目标仓库：`https://github.com/Moyiyug/MO`
>
> 目标范围：**后端报告代码重构**。必要时可以适当扩展 `Report` / `ReportSection` 结构，但必须兼容现有前端和 API 契约。

---

## 0. 执行前硬性要求

你是 Claude Code，工作目录是 MO 仓库根目录。本任务要将报告生成从“证据索引拼装器”升级为“面向人阅读、可解释、可决策、仍可追溯证据”的 Report v2。

正式改代码前，必须先读取：

1. `AGENTS.md`
2. `docs/context/MO_PRD.md`
3. `docs/context/MO_Tech.md`
4. `docs/context/MO_Backend.md`
5. `docs/context/MO_Frontend.md`
6. `docs/context/MO_Backend_Testing.md`
7. `apps/api/mo_api/models/report.py`
8. `apps/api/mo_api/models/evidence.py`
9. `apps/api/mo_api/models/repo.py`
10. `apps/api/mo_api/models/comparison.py`
11. `apps/api/mo_api/models/reproducibility.py`
12. `apps/api/mo_api/services/report_service.py`
13. `apps/api/mo_api/routers/report.py`
14. `apps/api/mo_api/services/comparison_service.py`
15. `apps/api/mo_api/services/execution_service.py`
16. `apps/api/mo_api/workflows/nodes/report_writer.py`
17. `apps/api/mo_api/tests/unit/test_report_service.py`
18. `apps/api/mo_api/tests/integration/test_report_generation.py`
19. 所有 demo fixtures / report / evidence / comparison / reproducibility 相关测试 fixture。

读取后先输出：

```text
I have checked MO context.
Relevant PRD constraints: R-001 / R-002 / R-003 / R-004 / F-004 / F-005 / F-006 / F-007 / F-008 / F-009 / F-010 / F-011 / F-013 / F-014.
Relevant technical constraints:
- Do not bypass PlanMode or ExecuteMode approval gates.
- GET /api/tasks/{task_id}/report must remain read-only.
- POST /generate-report and POST /regenerate-report are the only explicit report generation endpoints.
- Non-pending ReportClaim must have evidence_ids.
- weak or missing evidence must stay visible as pending / requires_user_review.
- model_inference cannot be upgraded to fact.
- No run log means no reproduction success claim; use static_reproducibility_assessment.
- Model names, base URLs, and API keys must stay config-driven through ModelGateway.
- Frontend compatibility must be preserved.
I will implement Report v2 without bypassing evidence or approval rules.
```

---

## 1. 当前问题审计

当前 `ReportService` 主要问题不是“证据不够”，而是**报告正文过度暴露证据/索引/内部事件，缺少面向人的解释层**。

请先按以下方式审计并在 PR 描述中说明：

### 1.1 当前数据流

当前 `ReportService.generate_async()` 从这些 repository 拉取数据：

- `TaskRepository.get(task_id)`
- `PlanRepository.get_latest_by_task(task_id)`
- `EventRepository.list_since(task_id, 0)`
- `RepoCardRepository.list_by_task(task_id)`
- `EvidenceRepository.list_by_task(task_id)`
- `ComparisonRepository.get_by_task(task_id)`
- `ReproducibilityRepository.get_by_task(task_id)`

然后按固定 `REPORT_SECTION_KEYS` 组装 13 个 `ReportSection`，最后 `_assemble_markdown()` 拼出完整 Markdown。

### 1.2 当前结构问题

当前 `models/report.py` 只有：

```python
class ReportSection(BaseModel):
    key: str
    title: str
    markdown: str
    claims: list[ReportClaim] = Field(default_factory=list)
    is_pending: bool = False

class Report(BaseModel):
    id: str
    task_id: str
    sections: list[ReportSection]
    pending_warnings: list[str] = Field(default_factory=list)
    generated_at: datetime
    markdown: str
```

这能表达“章节 + 结论 + markdown”，但不能很好表达：

- 面向人的 executive summary
- 关键发现分组
- 场景化推荐摘要
- 章节摘要
- 章节证据集合
- 证据附录分组
- 证据在正文中的友好引用名
- 章节内部 metadata

### 1.3 当前内容问题

请特别关注这些问题：

1. `_format_claim_line()` 直接把真实 `evidence_id` 拼进正文：`(evidence: id1, id2)`。
2. `_section_approved_plan()` 把 `step.tool.value` / `risk_level.value` 直接暴露给用户。
3. `_section_execution_summary()` 主体仍保留 `节点事件` 列表，暴露 node 名称和 status。
4. `_section_repo_overview()` 只列语言、类型、入口和 repo card summary，没有解释“仓库做什么、适合谁、成熟度如何”。
5. `_section_paper_supplement()` 更像资料列表，没有解释资料与结论的关系。
6. `_section_technical_route()` 只从少量 `code_insights` 生成一段话，架构/技术栈/依赖/入口没有系统整理。
7. `_section_comparison_matrix()` 先列排名和矩阵，但推荐只是矩阵字段，没有场景化解释。
8. `_section_reproducibility()` 列分数和缺失信息，但没有给实践路径。
9. `_section_risks()` 把 plan unknowns、repo risks、weak evidence 混在一起，没有按用户影响排序。
10. `_section_recommendation()` 目前固定 pending，导致最终报告缺少产品价值。
11. `_section_next_steps()` 用 plan pending steps 推导，执行完成后可能没有意义。
12. `_section_evidence_references()` 原样 dump evidence，索引感过强。

---

## 2. Report v2 产品目标

Report v2 必须优先回答人类用户关心的问题：

1. 这个仓库 / 这些仓库在做什么？
2. 它解决什么问题？适合什么人或场景？
3. 主要语言、框架、依赖、入口和测试方式是什么？
4. 架构和核心模块如何组织？
5. 文档、示例、测试、复现难度如何？
6. 多仓库对比结论是什么？为什么？
7. 推荐选择是什么？分别适合 demo、论文复现、工程集成、二次开发什么场景？
8. 风险和不确定性是什么？哪些需要用户确认？
9. 证据在哪里？证据强弱如何？

### 2.1 报告阅读体验

正文结构应是：

- 先叙事，后证据。
- 先结论，后矩阵。
- 先人话，后技术细节。
- 证据不消失，但进入 claim metadata 和 evidence appendix。
- 正文可以使用友好证据编号 `E01` / `R01`，但真实 evidence id 只放附录或结构化字段中。
- 不要把 node id、tool enum、raw locator 作为正文主体。

### 2.2 兼容 PRD F-011 的 13 章

不能删除 13 个章节 key。仍必须输出：

1. `task_background`
2. `user_boundaries`
3. `approved_plan`
4. `execution_summary`
5. `repo_overview`
6. `paper_supplement`
7. `technical_route`
8. `comparison_matrix`
9. `reproducibility`
10. `risks`
11. `recommendation`
12. `next_steps`
13. `evidence_references`

但可以在每个章节里改写内容，使整体更像：

- Executive Summary
- Repository Understanding
- Tech Stack & Architecture
- Usage / Reproducibility
- Comparison & Decision
- Risks & Unknowns
- Recommendations by Scenario
- Next Steps
- Evidence Appendix

### 2.3 证据铁律

必须遵守：

```text
fact:
  只能来自 user_confirmation、强 repo_file、强 official_doc、run_log。

inference:
  可来自 repo_file、paper、web、model_inference 的组合，但必须保留 evidence_ids。

recommendation:
  必须基于 comparison / reproducibility / risks / user goal，必须有 evidence_ids 或 requires_user_review=true。

pending:
  证据缺失、关系不明、冲突、weak/missing evidence、LLM 无法判断。
```

严禁：

- 把 `model_inference` 升级为 `fact`。
- 无 `run_log` 时写“复现成功”。
- 非 pending claim 没有 evidence_ids。
- 隐藏 pending / weak / missing。
- GET `/report` 触发生成或状态推进。

---

## 3. 建议重构总览

把当前巨大的 `ReportService` 拆成小模块。建议新增：

```text
apps/api/mo_api/models/report.py                  # 扩展兼容字段
apps/api/mo_api/services/report_context.py        # ReportContext 聚合
apps/api/mo_api/services/report_evidence.py       # EvidenceDigest / 引用编号 / claim factory
apps/api/mo_api/services/report_narratives.py     # RepoNarrative / TechStack / Repro / Comparison 合成
apps/api/mo_api/services/report_sections.py       # 13 章 builder
apps/api/mo_api/agents/report_prompts.py          # LLM prompts 和 JSON schema 文本
apps/api/mo_api/services/report_service.py        # 只保留 orchestration / cache / state transition
```

如果为了降低风险，也可以先新增：

```text
apps/api/mo_api/services/report_v2.py
```

把 v2 内部逻辑集中在一个文件，确认测试通过后再进一步拆分。但最终推荐拆成上面几个文件。

---

## 4. Schema 兼容扩展计划

### 4.1 扩展 `ReportSection`

在 `apps/api/mo_api/models/report.py` 中给 `ReportSection` 增加可选字段，不破坏旧前端：

```python
class ReportSection(BaseModel):
    """单段报告内容。"""

    key: str
    title: str
    markdown: str
    claims: list[ReportClaim] = Field(default_factory=list)
    is_pending: bool = False

    # Report v2 optional fields; frontend may ignore safely.
    summary: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    metadata: dict[str, object] = Field(default_factory=dict)
```

### 4.2 扩展 `Report`

同样只新增可选字段：

```python
class EvidenceAppendixGroup(BaseModel):
    key: str
    title: str
    evidence_ids: list[str] = Field(default_factory=list)


class KeyFinding(BaseModel):
    title: str
    summary: str
    label: ClaimLabel = ClaimLabel.INFERENCE
    evidence_ids: list[str] = Field(default_factory=list)
    requires_user_review: bool = False


class ScenarioRecommendation(BaseModel):
    scenario: str
    recommendation: str
    rationale: str
    label: ClaimLabel = ClaimLabel.RECOMMENDATION
    evidence_ids: list[str] = Field(default_factory=list)
    requires_user_review: bool = True


class Report(BaseModel):
    id: str
    task_id: str
    sections: list[ReportSection]
    pending_warnings: list[str] = Field(default_factory=list)
    generated_at: datetime
    markdown: str

    # Report v2 optional fields.
    executive_summary: str | None = None
    key_findings: list[KeyFinding] = Field(default_factory=list)
    recommendation_summary: list[ScenarioRecommendation] = Field(default_factory=list)
    evidence_appendix_groups: list[EvidenceAppendixGroup] = Field(default_factory=list)
    report_version: str = "v2"
```

注意：

- 现有前端 TypeScript 类型不要求这些字段，所以 JSON 多字段不会破坏运行。
- 如果前端严格类型只在编译期使用，后端多字段也不会影响。
- Repository 存储是 JSON blob，新增字段无需迁移历史 DB；旧 report 读取时默认字段为空。

---

## 5. 新增内部数据结构示例

建议在 `services/report_context.py` 或 `models/report.py` 中定义内部 Pydantic 模型。为了减少 API 污染，优先放在 `services/report_context.py` / `services/report_evidence.py`。

### 5.1 ReportContext

```python
# apps/api/mo_api/services/report_context.py

from __future__ import annotations

from pydantic import BaseModel, Field

from ..models.task import TaskResponse
from ..models.plan import Plan
from ..models.events import NodeEvent
from ..models.repo import RepoCard
from ..models.evidence import EvidenceItem
from ..models.comparison import ComparisonMatrix
from ..models.reproducibility import ReproducibilityReport
from ..storage.repositories import (
    TaskRepository,
    PlanRepository,
    EventRepository,
    RepoCardRepository,
    EvidenceRepository,
    ComparisonRepository,
    ReproducibilityRepository,
)


class ReportContext(BaseModel):
    task: TaskResponse
    plan: Plan | None = None
    events: list[NodeEvent] = Field(default_factory=list)
    repo_cards: list[RepoCard] = Field(default_factory=list)
    evidence_items: list[EvidenceItem] = Field(default_factory=list)
    comparison: ComparisonMatrix | None = None
    reproducibility: ReproducibilityReport | None = None


class ReportContextService:
    def __init__(self, session):
        self.session = session

    def build(self, task_id: str) -> ReportContext:
        task = TaskRepository(self.session).get(task_id)
        if task is None:
            raise ValueError("task not found")
        return ReportContext(
            task=task,
            plan=PlanRepository(self.session).get_latest_by_task(task_id),
            events=EventRepository(self.session).list_since(task_id, 0),
            repo_cards=RepoCardRepository(self.session).list_by_task(task_id),
            evidence_items=EvidenceRepository(self.session).list_by_task(task_id),
            comparison=ComparisonRepository(self.session).get_by_task(task_id),
            reproducibility=ReproducibilityRepository(self.session).get_by_task(task_id),
        )
```

### 5.2 EvidenceDigest

目标：把大量原始 evidence 转成可读、可控、可引用的摘要，并提供友好编号。

```python
# apps/api/mo_api/services/report_evidence.py

from __future__ import annotations

from collections import defaultdict
from pydantic import BaseModel, Field

from ..models.enums import EvidenceStrength, SourceType, ClaimLabel
from ..models.evidence import EvidenceItem, ReportClaim


class EvidenceRef(BaseModel):
    evidence_id: str
    display_id: str          # E01, E02, ...
    source_type: SourceType
    strength: EvidenceStrength
    source_uri: str
    locator: str | None = None
    summary: str
    material_type: str | None = None


class EvidenceDigest(BaseModel):
    refs: list[EvidenceRef] = Field(default_factory=list)
    by_id: dict[str, EvidenceRef] = Field(default_factory=dict)
    by_repo_url: dict[str, list[EvidenceRef]] = Field(default_factory=dict)
    by_source_type: dict[str, list[EvidenceRef]] = Field(default_factory=dict)
    weak_or_missing_ids: list[str] = Field(default_factory=list)

    def label_for(self, evidence_id: str) -> str:
        ref = self.by_id.get(evidence_id)
        return ref.display_id if ref else evidence_id[:8]

    def markdown_refs(self, evidence_ids: list[str]) -> str:
        labels = [self.label_for(eid) for eid in evidence_ids if eid in self.by_id]
        return f"（证据：{', '.join(labels)}）" if labels else ""


def build_evidence_digest(items: list[EvidenceItem]) -> EvidenceDigest:
    refs: list[EvidenceRef] = []
    by_id: dict[str, EvidenceRef] = {}
    by_repo_url: dict[str, list[EvidenceRef]] = defaultdict(list)
    by_source_type: dict[str, list[EvidenceRef]] = defaultdict(list)
    weak_or_missing_ids: list[str] = []

    for idx, item in enumerate(items, 1):
        ref = EvidenceRef(
            evidence_id=item.id,
            display_id=f"E{idx:02d}",
            source_type=item.source_type,
            strength=item.strength,
            source_uri=item.source_uri,
            locator=item.locator,
            summary=item.quote_or_summary.replace("\n", " ")[:500],
            material_type=item.material_type.value if item.material_type else None,
        )
        refs.append(ref)
        by_id[item.id] = ref
        by_source_type[item.source_type.value].append(ref)
        if item.strength in (EvidenceStrength.WEAK, EvidenceStrength.MISSING):
            weak_or_missing_ids.append(item.id)
        # repo_url 归组：如果 source_uri 或 locator 包含 repo url / repo slug，后续可增强。
        # 第一版不必强求准确，RepoCard.evidence_ids 足够归组。

    return EvidenceDigest(
        refs=refs,
        by_id=by_id,
        by_repo_url=dict(by_repo_url),
        by_source_type=dict(by_source_type),
        weak_or_missing_ids=weak_or_missing_ids,
    )
```

### 5.3 ClaimFactory

集中守住 R-003。

```python
class ClaimFactory:
    def __init__(self, digest: EvidenceDigest):
        self.digest = digest

    def evidence_label_for_claim(
        self,
        *,
        desired: ClaimLabel,
        evidence_ids: list[str],
        requires_user_review: bool = False,
    ) -> tuple[ClaimLabel, bool]:
        eids = [eid for eid in evidence_ids if eid in self.digest.by_id]
        if desired is not ClaimLabel.PENDING and not eids:
            return ClaimLabel.PENDING, True

        if any(eid in self.digest.weak_or_missing_ids for eid in eids):
            return ClaimLabel.PENDING, True

        # model_inference 不能成为 fact 的唯一依据。
        if desired is ClaimLabel.FACT:
            refs = [self.digest.by_id[eid] for eid in eids]
            allowed_fact_sources = {
                SourceType.USER_CONFIRMATION,
                SourceType.REPO_FILE,
                SourceType.RUN_LOG,
            }
            if not refs or not all(r.source_type in allowed_fact_sources for r in refs):
                return ClaimLabel.INFERENCE, True
            if not all(r.strength is EvidenceStrength.STRONG for r in refs):
                return ClaimLabel.INFERENCE, True

        if desired is ClaimLabel.RECOMMENDATION:
            # 推荐应需要用户审阅，避免绕过 R-004 的最终强推荐。
            requires_user_review = True

        return desired, requires_user_review

    def make(
        self,
        text: str,
        label: ClaimLabel,
        evidence_ids: list[str] | None = None,
        *,
        confidence: float = 0.5,
        requires_user_review: bool = False,
    ) -> ReportClaim:
        import uuid

        eids = list(dict.fromkeys(evidence_ids or []))
        label, requires_user_review = self.evidence_label_for_claim(
            desired=label,
            evidence_ids=eids,
            requires_user_review=requires_user_review,
        )
        return ReportClaim(
            id=uuid.uuid4().hex,
            claim=text.strip()[:2000],
            label=label,
            evidence_ids=eids if label is not ClaimLabel.PENDING else eids,
            confidence=confidence,
            requires_user_review=requires_user_review,
        )
```

注意：

- pending claim 可以保留 evidence_ids，用来展示“有证据但弱/缺失/待确认”。
- 非 pending claim 必须有 evidence_ids，现有 validator 会继续兜底。

---

## 6. 叙事模型与 LLM 输出结构

建议新增 `services/report_narratives.py`。第一版可以用规则 + 少量 LLM；LLM 失败时必须 deterministic fallback。

### 6.1 RepoNarrative

```python
class RepoNarrative(BaseModel):
    repo_url: str
    repo_name: str
    what_it_is: str = ""
    problem_solved: str = ""
    tech_stack: list[str] = Field(default_factory=list)
    architecture: list[str] = Field(default_factory=list)
    entrypoints: list[str] = Field(default_factory=list)
    tests_and_examples: list[str] = Field(default_factory=list)
    maturity_summary: str = ""
    suitable_for: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
```

### 6.2 SectionDraft

```python
class SectionDraft(BaseModel):
    key: str
    title: str
    summary: str | None = None
    markdown: str
    claims: list[ReportClaim] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    is_pending: bool = False
    metadata: dict[str, object] = Field(default_factory=dict)
```

### 6.3 LLM JSON 草案

LLM 不能自由返回 Markdown + claims 混合文本。必须要求输出 JSON，再用 Pydantic 验证。

```python
class ClaimDraft(BaseModel):
    claim: str
    label: ClaimLabel
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: list[str] = Field(default_factory=list)
    requires_user_review: bool = False


class RepoNarrativeDraft(BaseModel):
    repo_url: str
    what_it_is: str
    problem_solved: str
    tech_stack: list[str]
    architecture: list[str]
    maturity_summary: str
    suitable_for: list[str]
    risks: list[str]
    claims: list[ClaimDraft]
```

解析失败时：

- 不抛出到 API。
- 记录 logger.warning。
- 使用规则 fallback。
- 对应 LLM 章节标 pending warning。

---

## 7. Prompt 设计

新增：`apps/api/mo_api/agents/report_prompts.py`

### 7.1 全局 system prompt

```python
REPORT_SYSTEM_PROMPT_ZH = """
你是 MO 的科研仓库调研报告撰写器。你的任务是把结构化仓库证据转成面向人阅读的报告草稿。

硬性规则：
1. 只能使用输入 JSON 中提供的信息，不得编造事实。
2. 不知道就写 unknown / pending，不要猜。
3. evidence_ids 必须来自输入，不得新造 id。
4. fact 只能来自强证据：user_confirmation、strong repo_file、strong official_doc、run_log。
5. model_inference 只能支持 inference，不能单独支持 fact。
6. recommendation 必须基于 evidence_ids，且 requires_user_review=true。
7. 无 run_log 时，不得声称复现成功；只能说 static_reproducibility_assessment。
8. 输出必须是合法 JSON，不要输出 Markdown 代码块。
9. 正文不要堆砌 evidence id、node id、tool enum。证据只放 evidence_ids 字段。
"""
```

### 7.2 Repo narrative prompt

```python
REPO_NARRATIVE_PROMPT_ZH = """
根据以下仓库卡片和证据摘要，为每个仓库生成面向人的解释。

输出 JSON schema:
{
  "repos": [
    {
      "repo_url": "...",
      "what_it_is": "这个仓库是什么，一句话",
      "problem_solved": "它解决什么问题",
      "tech_stack": ["语言/框架/依赖/构建工具"],
      "architecture": ["核心模块或执行路径"],
      "maturity_summary": "文档、示例、测试、入口的成熟度判断",
      "suitable_for": ["适用场景"],
      "risks": ["风险或未知项"],
      "claims": [
        {
          "claim": "...",
          "label": "fact|inference|recommendation|pending",
          "confidence": 0.0,
          "evidence_ids": ["只能来自输入"],
          "requires_user_review": false
        }
      ]
    }
  ]
}

输入：
{context_json}
"""
```

### 7.3 Comparison synthesis prompt

```python
COMPARISON_SYNTHESIS_PROMPT_ZH = """
根据多仓库对比矩阵、复现性评估和用户目标，生成对比结论。

必须先输出结论，再解释分数。不要只复述矩阵。

输出 JSON schema:
{
  "summary": "整体对比结论",
  "best_overall": "repo name or unknown",
  "scenario_recommendations": [
    {
      "scenario": "快速 demo|论文复现|工程集成|二次开发",
      "recommendation": "推荐仓库或 pending",
      "rationale": "为什么",
      "evidence_ids": ["..."],
      "requires_user_review": true
    }
  ],
  "limitations": ["..."],
  "claims": [
    {
      "claim": "...",
      "label": "inference|recommendation|pending",
      "confidence": 0.0,
      "evidence_ids": ["..."],
      "requires_user_review": true
    }
  ]
}

输入：
{context_json}
"""
```

### 7.4 Risk synthesis prompt

```python
RISK_SYNTHESIS_PROMPT_ZH = """
根据计划未知项、仓库风险、weak/missing evidence、复现缺失信息，按用户影响排序风险。

风险分组必须包含：
- 阻塞型风险
- 结果可信度风险
- 工程集成风险
- 维护/依赖风险
- 证据不足风险

输出 JSON schema:
{
  "risk_groups": [
    {
      "group": "阻塞型风险",
      "items": [
        {
          "risk": "...",
          "impact": "...",
          "next_check": "...",
          "evidence_ids": ["..."],
          "label": "pending|inference"
        }
      ]
    }
  ],
  "claims": [...]
}

输入：
{context_json}
"""
```

### 7.5 失败回退策略

LLM 调用失败时：

- repo narrative：用 `RepoCard.summary / dependencies / entrypoints / test_commands / docs_paths / risks` 拼规则摘要。
- comparison：用 `ComparisonMatrix.rankings / scores / recommendation / limitations` 拼规则摘要。
- risks：用 `plan.unknowns / card.risks / weak_or_missing_ids / reproducibility.missing_info` 拼规则摘要。
- recommendation：如果没有 comparison，输出 pending 场景建议；如果有 comparison，使用 `matrix.recommendation_evidence_ids` 和排名生成 recommendation claim，必须 `requires_user_review=True`。

---

## 8. 13 个章节重写计划

每个 section builder 返回 `SectionDraft`，最后统一转成 `ReportSection`。

### 8.1 task_background

目标：解释用户任务，而不是只列 URL。

内容建议：

```markdown
本次调研围绕「{goal}」展开，目标是帮助用户理解候选仓库的功能定位、技术路线、复现难度和适用场景。

调研对象：
- repo A
- repo B

若仓库或论文链接为空，说明系统依赖计划阶段的候选仓库确认结果。
```

Claim：

- 用户目标：fact，evidence 来自 user_confirmation。
- 用户给定 repo/paper 列表：fact，evidence 可以创建 task input evidence。

实现要点：

- 保留当前创建 task.goal evidence 的逻辑，但封装进 helper。
- 不要把 URL 大段堆在正文，可用列表。

### 8.2 user_boundaries

目标：说明边界、权限、保守策略。

输入：task.permissions、plan.confirmed_context、plan.unknowns。

内容：

- 用户确认的边界。
- 权限开关摘要：联网、克隆、冒烟测试、依赖安装、GPU、最大运行时间。
- 明确高风险动作仍需审批。

Claim：

- confirmed_context 来自 user_confirmation -> fact。
- permission settings 来自 task input -> fact。
- unknowns -> pending。

### 8.3 approved_plan

目标：用业务语言解释计划，不暴露 tool enum。

不要写：

```markdown
- 读取仓库 (`repo_ingest`, risk=medium)
```

改为：

```markdown
1. 读取仓库资料：整理 README、依赖、入口、测试、文档路径。
2. 分析代码结构：识别核心模块、执行路径和配置边界。
3. 评估复现难度：检查安装说明、示例、测试、数据和硬件要求。
```

内部 `tool` 和 `risk` 可放 section.metadata：

```python
metadata={"plan_steps": [step.model_dump(mode="json") for step in plan.proposed_steps]}
```

Claim：

- 计划步骤本身可以 pending 或 fact？建议：计划来自系统生成，不是事实结论。用 pending 或 user_confirmation evidence 支持。如果没有计划审批 evidence，保持 pending。

### 8.4 execution_summary

目标：总结实际执行情况，不 dump node events。

内容结构：

```markdown
本次执行完成了仓库读取、代码结构分析、资料补充、复现性静态评估和对比分析。报告生成前仍有若干待确认项：...

完成项：...
跳过/失败项：...
需要用户确认：...
```

原始事件列表不要放主正文，可放 metadata 或证据附录。

Claim：

- completed/skipped/failed 来自 NodeEvent，可生成 fact/inference？NodeEvent 是系统运行记录，可当 fact，但必须创建或引用 run/system event evidence。如果当前 NodeEvent 没有 evidence id，不要强行 fact；可作为 section metadata，不进入 ReportClaim。

简化策略：

- execution_summary 章节 claim 可用所有 node evidence_ids 生成 inference。
- 如果没有 evidence_ids，只写 markdown，不生成非 pending claim。

### 8.5 repo_overview

目标：每个仓库回答五件事：

1. 它是什么。
2. 它解决什么问题。
3. 技术栈是什么。
4. 如何入口/使用/测试。
5. 成熟度和适用场景。

Markdown 模板：

```markdown
### {repo_name}

**一句话定位：** {what_it_is}

**解决的问题：** {problem_solved}

**技术栈与入口：**
- 主要语言：{primary_language}
- 关键依赖：{dependencies}
- 入口：{entrypoints}
- 测试/示例：{test_commands or examples}

**成熟度判断：** {maturity_summary}

**更适合：** {suitable_for}
```

Claim：

- primary_language、dependencies、entrypoints、license 等字段，如果 RepoCard.field_labels 是 fact 且有 evidence_ids，则可 fact/inference；否则 inference/pending。
- “适合场景”是 recommendation 或 inference，必须 requires_user_review=True 或 evidence_ids。

### 8.6 paper_supplement

目标：解释资料与仓库的关系。

分组：

- 官方论文 / 官方文档。
- 背景引用。
- 模型建议参考。
- 待核实资料。

Markdown：

```markdown
本次资料补充主要用于确认仓库背景、论文关系和技术上下文。

**官方资料：** ...
**背景资料：** ...
**待核实：** ...
```

Claim：

- official_doc/official_repo_paper + strong -> fact/inference。
- background/model suggested -> inference。
- unverified -> pending。

### 8.7 technical_route

目标：解释技术路线、架构、核心模块、数据/执行流。

输入：RepoCard、code_insights、dependencies、entrypoints、docs_paths、evidence digest。

Markdown：

```markdown
整体技术路线可以概括为：...

### {repo_name} 架构要点
- 核心模块：...
- 执行路径：...
- 配置/依赖边界：...
- 可能的数据流：...
```

Claim：

- core module / execution path 来自 model_inference -> inference。
- dependencies / file paths 来自 repo_file -> fact/inference 按 strength。

### 8.8 comparison_matrix

目标：先给结论，后给矩阵。

Markdown：

```markdown
**总体结论：** 在当前权重下，{top_repo} 排名最高，主要优势是 ...；但这个结论受 ... 限制。

**排名：** ...

**关键差异：**
- 技术路线：...
- 复现性：...
- 工程契合度：...

**矩阵：**
| 仓库 | 技术路线 | 文档 | 复现 | 工程契合 | 研究价值 | 扩展性 |
```

Claim：

- 每个维度 score rationale 用 `DimensionScore.evidence_ids`。
- 总体推荐用 `matrix.recommendation_evidence_ids`。
- 没有 evidence 时 pending。

### 8.9 reproducibility

目标：给实践路径，不只是分数。

必须保留：

```markdown
> 评估类型：static_reproducibility_assessment（无 run log，非实测复现）
```

如果存在 `SourceType.RUN_LOG`，才允许写“已通过/失败的实际运行检查”，但也要引用 run_log evidence。

Markdown：

```markdown
### {repo_name}

**静态复现结论：** ...

**建议验证路径：**
1. 阅读 ...
2. 安装 ...
3. 运行 ...
4. 检查 ...

**主要缺口：** ...
```

Claim：

- overall_score 是 inference。
- “复现成功”禁止，除非有 run_log。

### 8.10 risks

目标：按用户影响排序。

Markdown：

```markdown
### 阻塞型风险
...

### 结果可信度风险
...

### 工程集成风险
...

### 维护/依赖风险
...

### 证据不足风险
...
```

Claim：

- plan unknowns -> pending。
- weak/missing evidence -> pending。
- repo risks -> inference/pending。

### 8.11 recommendation

目标：场景化建议。

必须输出：

- 快速 demo。
- 论文复现。
- 工程集成。
- 二次开发。

Markdown：

```markdown
### 快速 demo
建议：...
理由：...

### 论文复现
建议：...
理由：...

### 工程集成
建议：...
理由：...

### 二次开发
建议：...
理由：...

> 以上建议属于 recommendation，需要用户结合实际资源确认，不构成未经审批的最终强推荐。
```

Claim：

- label = recommendation。
- requires_user_review=True。
- 有 evidence_ids 则 recommendation；无 evidence_ids 则 pending + requires_user_review。

### 8.12 next_steps

目标：可执行行动清单，不再等同于 plan pending steps。

Markdown：

```markdown
1. 先验证安装路径：...
2. 检查最小示例：...
3. 补充缺失证据：...
4. 如需实际复现，审批 smoke test：...
5. 若要最终选型，确认评价权重：...
```

来源：

- reproducibility.recommended_next_checks
- score.missing_info
- plan.unknowns
- weak/missing evidence
- comparison limitations
- repo docs_paths / entrypoints

### 8.13 evidence_references

目标：证据附录，不要原样 dump。

Markdown：

```markdown
本节保留可追溯证据。正文中使用 E01/E02 等短编号；完整 evidence id 和 source_uri 在此列出。

### 仓库文件证据
- **E01** strong repo_file `README.md`  
  原始 ID：...
  摘要：...

### 论文 / 文档
...

### 网络资料
...

### 运行日志
...

### 模型推断
...
```

要求：

- 按 source_type 分组。
- weak/missing 明显标识。
- 显示 display_id、strength、source_type、source_uri、locator、summary、raw evidence id。
- 不在正文前 12 章 dump raw evidence id。

---

## 9. ReportService 重构示例

`ReportService` 应变薄，只负责：

- 检查状态。
- 构建 context。
- 构建 evidence digest。
- 调用 narrative/synthesis。
- 调用 section builder。
- 组装 markdown。
- 存储 report。
- 状态推进。

示例骨架：

```python
class ReportService:
    def __init__(self, session: Session, *, gateway: ModelGateway | None = None) -> None:
        self.session = session
        self._gateway = gateway
        self.task_repo = TaskRepository(session)
        self.report_repo = ReportRepository(session)

    async def generate_async(self, task_id: str, *, advance_status: bool = True) -> Report:
        task = self._require_reportable_task(task_id)

        context = ReportContextService(self.session).build(task_id)
        evidence_digest = build_evidence_digest(context.evidence_items)
        claim_factory = ClaimFactory(evidence_digest)

        synthesis = await ReportNarrativeService(
            gateway=self._ensure_gateway(),
            claim_factory=claim_factory,
            evidence_digest=evidence_digest,
        ).build(context)

        builder = ReportSectionBuilder(
            context=context,
            digest=evidence_digest,
            claim_factory=claim_factory,
            synthesis=synthesis,
        )
        drafts = await builder.build_all()

        sections = [self._to_section(d) for d in self._order_sections(drafts)]
        pending_warnings = self._collect_warnings(drafts, evidence_digest)
        markdown = self._assemble_markdown(sections, context=context)

        report = Report(
            id=uuid.uuid4().hex,
            task_id=task_id,
            sections=sections,
            pending_warnings=pending_warnings,
            generated_at=datetime.now(timezone.utc),
            markdown=markdown,
            executive_summary=synthesis.executive_summary,
            key_findings=synthesis.key_findings,
            recommendation_summary=synthesis.recommendations,
            evidence_appendix_groups=synthesis.evidence_appendix_groups,
            report_version="v2",
        )
        saved = self.report_repo.upsert_by_task(report)
        if advance_status:
            self._advance_to_review(task_id, task.status)
        return saved
```

注意：

- `_require_reportable_task()`、`confirm_report()`、`get_cached_report()`、router API 契约尽量不动。
- `_advance_to_review()` 只在 `advance_status=True` 时推进，保持后台预生成不推进。

---

## 10. Markdown 组装规则

### 10.1 正文不要直接暴露 raw evidence id

替代当前：

```markdown
- [inference] xxx (evidence: 4b0e3...)
```

改为：

```markdown
- [推断] xxx（证据：E03, E07）
```

但结构化 claim 保留真实 id：

```json
{
  "claim": "xxx",
  "label": "inference",
  "evidence_ids": ["4b0e3..."],
  "requires_user_review": false
}
```

### 10.2 建议实现 formatter

```python
def format_claim_for_markdown(claim: ReportClaim, digest: EvidenceDigest, *, lang: str) -> str:
    label_map_zh = {
        ClaimLabel.FACT: "事实",
        ClaimLabel.INFERENCE: "推断",
        ClaimLabel.RECOMMENDATION: "建议",
        ClaimLabel.PENDING: "待确认",
    }
    label = label_map_zh.get(claim.label, claim.label.value) if lang == "zh" else claim.label.value
    refs = digest.markdown_refs(claim.evidence_ids)
    review = "（需人工审阅）" if claim.requires_user_review else ""
    return f"- **[{label}]** {claim.claim}{refs}{review}"
```

### 10.3 `_assemble_markdown()` 增强

```python
def assemble_markdown(report: Report) -> str:
    parts: list[str] = []
    if report.executive_summary:
        parts.append("# MO 调研报告\n")
        parts.append(report.executive_summary.strip())
        parts.append("")
    if report.pending_warnings:
        parts.append("> **待确认提醒**")
        for w in report.pending_warnings:
            parts.append(f"> - {w}")
        parts.append("")
    for section in report.sections:
        parts.append(f"## {section.title}\n")
        if section.summary:
            parts.append(f"> {section.summary}\n")
        if section.is_pending:
            parts.append("> **[pending]** 本节包含待确认信息。\n")
        parts.append(section.markdown.strip())
        parts.append("")
    return "\n".join(parts).strip() + "\n"
```

---

## 11. API 兼容要求

必须保持：

```text
GET  /api/tasks/{task_id}/report            只读，不生成，不推进状态
POST /api/tasks/{task_id}/generate-report   显式生成
POST /api/tasks/{task_id}/regenerate-report 显式重生成
POST /api/tasks/{task_id}/export            导出 markdown
POST /api/tasks/{task_id}/confirm-report    REVIEW_REQUIRED -> DONE
```

不能把 GET 改回隐式生成。

可以添加内部字段，但不要改返回主体顶层必需字段：

- `id`
- `task_id`
- `sections`
- `pending_warnings`
- `generated_at`
- `markdown`

如果添加字段，必须可选、有默认值，并更新测试。

---

## 12. 分阶段开发计划

### Phase A：Schema 与上下文聚合

目标：建立 Report v2 的数据基础，不改变最终报告内容太多。

改动：

- `models/report.py`
- 新增 `services/report_context.py`
- 新增 `services/report_evidence.py`
- 补充单元测试

步骤：

1. 给 `ReportSection` 添加 `summary/evidence_ids/metadata`。
2. 给 `Report` 添加 `executive_summary/key_findings/recommendation_summary/evidence_appendix_groups/report_version`。
3. 实现 `ReportContextService.build()`。
4. 实现 `EvidenceDigest` / `build_evidence_digest()`。
5. 实现 `ClaimFactory`。
6. 暂时让旧 ReportService 可继续使用这些 helper，不大改章节。

测试：

- `test_report_schema_backward_compatible`
- `test_report_context_builds_all_inputs`
- `test_evidence_digest_assigns_stable_display_ids`
- `test_claim_factory_downgrades_fact_from_model_inference`
- `test_claim_factory_downgrades_non_pending_without_evidence`

验收：

- 旧测试仍过。
- 新字段不破坏 report repository upsert/get。

### Phase B：Evidence appendix 与 Markdown formatter

目标：先解决“证据 id 乱飞”和 evidence dump 问题。

改动：

- `services/report_evidence.py`
- `services/report_sections.py` 或 `report_service.py`

步骤：

1. 实现 `format_claim_for_markdown()`。
2. 实现 `build_evidence_appendix_section()`。
3. 把 evidence_references 从 raw dump 改为按 source_type 分组。
4. 正文 claim 行使用 E01/E02，不用 raw id。
5. 结构化 claim 仍保留真实 evidence_ids。

测试：

- `test_evidence_appendix_groups_by_source_type`
- `test_raw_evidence_ids_not_in_body_sections_except_appendix`
- `test_export_markdown_contains_friendly_refs_and_appendix_raw_ids`

验收：

- 第 13 章仍能追溯真实 id。
- 前 12 章不再出现大段 raw evidence id。

### Phase C：Repo overview / Technical route / Reproducibility 改写

目标：让报告开始真正解释仓库。

改动：

- 新增 `services/report_narratives.py`
- 新增 `agents/report_prompts.py`
- `services/report_sections.py`

步骤：

1. 用规则 fallback 先生成 `RepoNarrative`。
2. 可选调用 LLM 生成更自然的 repo narrative。
3. 重写 `repo_overview`。
4. 重写 `technical_route`。
5. 重写 `reproducibility`，保留 static label。

测试：

- `test_repo_overview_answers_what_it_is_and_stack`
- `test_technical_route_uses_core_modules_without_raw_locator_dump`
- `test_reproducibility_never_claims_success_without_run_log`
- `test_reproducibility_mentions_static_assessment_without_run_log`

验收：

- 每个 repo 都有“是什么/技术栈/入口/成熟度/适用场景”。
- 无 run_log 时没有“复现成功”。

### Phase D：Comparison / Recommendation / Risks 改写

目标：形成可决策的报告。

改动：

- `services/report_narratives.py`
- `services/report_sections.py`

步骤：

1. 实现 `ComparisonSynthesis`。
2. `comparison_matrix` 先给结论和关键差异，再给矩阵。
3. `recommendation` 输出四场景：快速 demo、论文复现、工程集成、二次开发。
4. recommendation claim 统一 `ClaimLabel.RECOMMENDATION` 或 pending，且 `requires_user_review=True`。
5. `risks` 按影响分组。

测试：

- `test_comparison_section_starts_with_conclusion`
- `test_recommendations_are_scenario_based`
- `test_recommendation_claims_require_user_review`
- `test_recommendation_without_evidence_becomes_pending`
- `test_risks_grouped_by_user_impact`

验收：

- 对比结论先于矩阵。
- 推荐不是固定 pending，但不会成为未经审阅的强事实。

### Phase E：完整 13 章统一 builder

目标：把旧 ReportService 中的 13 个私有 builder 迁移为统一 builder。

改动：

- `services/report_sections.py`
- `services/report_service.py`

步骤：

1. 实现 `ReportSectionBuilder.build_all()`。
2. 每章返回 `SectionDraft`。
3. `ReportService.generate_async()` 只 orchestration。
4. `_assemble_markdown()` 使用新字段。
5. 删除或保留旧私有方法为 fallback，但不要让死代码混乱。

测试：

- `test_report_has_all_13_sections_in_order`
- `test_report_markdown_has_executive_summary_before_sections`
- `test_pending_warnings_deduplicated`
- `test_get_report_remains_read_only`
- `test_regenerate_returns_new_report_id`

验收：

- 集成测试过。
- ReportService 不再是 1000 行以上的巨大类，职责变薄。

### Phase F：Fixtures / Demo / 回归

目标：确保演示任务生成的报告可读。

步骤：

1. 更新 demo report fixture（如果存在）。
2. 增加至少三个 fixture 场景：
   - 单仓库。
   - 多仓库比较。
   - weak/missing evidence。
3. 增加带 official_doc / unverified_reference 的 paper supplement 场景。
4. 增加有 run_log 和无 run_log 的 reproducibility 场景。

测试：

- 全量 `pytest mo_api/tests`
- 至少运行 report 相关测试文件。

验收：

- 演示报告开头 300 字内能说明任务/仓库在做什么。
- 证据链仍可追溯。

---

## 13. 必须新增/修改的测试清单

### Unit tests

在 `apps/api/mo_api/tests/unit/` 下新增或扩展：

1. `test_report_context.py`
   - context 聚合 task/plan/events/repo_cards/evidence/comparison/repro。

2. `test_report_evidence.py`
   - evidence digest display id 稳定。
   - weak/missing 收集。
   - claim factory 降级逻辑。
   - model_inference 不得成为 fact。

3. `test_report_sections.py`
   - 13 个 section builder happy path。
   - repo_overview 包含 what_it_is / tech stack / entrypoints。
   - technical_route 不 dump raw locator。
   - comparison 先结论后矩阵。
   - recommendation 四场景。
   - risks 分组。
   - evidence appendix 分组。

4. `test_report_markdown.py`
   - 前 12 章不出现 raw evidence id。
   - 第 13 章保留 raw evidence id。
   - claim label 保留。
   - pending warning 保留。

5. `test_report_reproducibility_rules.py`
   - 无 run_log 不出现“复现成功”、“已复现”、“passed smoke test”。
   - 有 run_log 时相关结论必须引用 run_log evidence。

### Integration tests

扩展 `apps/api/mo_api/tests/integration/test_report_generation.py`：

- `GET /report` 仍只读，未生成返回 404。
- `POST /generate-report` 返回 v2 report。
- `POST /regenerate-report` 可用。
- `POST /export` markdown 包含：
  - executive summary
  - 13 个章节
  - claim labels
  - evidence appendix
  - static assessment label
- `POST /confirm-report` 仍 REVIEW_REQUIRED -> DONE。
- 后台 pregenerate 不推进状态。

### Assertion snippets

```python
def test_no_raw_evidence_ids_in_body(report):
    appendix = next(s for s in report.sections if s.key == "evidence_references")
    body_sections = [s for s in report.sections if s.key != "evidence_references"]
    all_eids = {eid for s in report.sections for c in s.claims for eid in c.evidence_ids}
    for section in body_sections:
        for eid in all_eids:
            assert eid not in section.markdown
    for eid in all_eids:
        assert eid in appendix.markdown


def test_non_pending_claims_have_evidence(report):
    for section in report.sections:
        for claim in section.claims:
            if claim.label != ClaimLabel.PENDING:
                assert claim.evidence_ids


def test_recommendations_require_review(report):
    rec_section = next(s for s in report.sections if s.key == "recommendation")
    for claim in rec_section.claims:
        if claim.label == ClaimLabel.RECOMMENDATION:
            assert claim.requires_user_review is True
            assert claim.evidence_ids


def test_no_repro_success_without_run_log(report, evidence_items):
    has_run_log = any(e.source_type == SourceType.RUN_LOG for e in evidence_items)
    if not has_run_log:
        forbidden = ["复现成功", "已复现", "smoke test passed", "运行通过"]
        for word in forbidden:
            assert word not in report.markdown
        assert "static_reproducibility_assessment" in report.markdown
```

---

## 14. 运行命令

后端测试：

```bash
cd apps/api
pytest mo_api/tests/unit/test_report_service.py -q
pytest mo_api/tests/unit/test_report_context.py -q
pytest mo_api/tests/unit/test_report_evidence.py -q
pytest mo_api/tests/unit/test_report_sections.py -q
pytest mo_api/tests/integration/test_report_generation.py -q
pytest mo_api/tests -q
```

如果仓库已有格式化/类型检查命令，也运行：

```bash
ruff check mo_api
mypy mo_api
```

如果命令不存在，不要新增依赖；在最终说明中写明未运行原因。

---

## 15. 开发注意事项

1. 不要一次性把所有逻辑交给 LLM。
   - 先规则提取 facts。
   - LLM 只负责合成自然语言和场景化判断。
   - LLM 输出必须 JSON 校验。

2. LLM 失败不能导致报告生成失败。
   - 必须 fallback。
   - 生成 pending warning。

3. 不要改 ModelGateway 配置方式。
   - 使用 `gateway.select(need_reasoning=True, long_context=True)`。
   - 不硬编码模型名。

4. 不要改 GET /report 语义。

5. 不要删除 evidence。
   - 只是改变正文展示方式。
   - 真实 evidence_ids 仍在 claims 和 appendix。

6. 不要把 recommendation 写成 fact。

7. 不要让 `ReportClaim` validator 失效。

8. 保持 Pydantic model dump / JSON persistence 兼容。

9. 注意 SQLite 同步 session 在 async 中的问题：本次不要扩大阻塞范围；尽量沿用现有模式。

10. 如果改动较大，分多个 commits：
    - schema/context/evidence
    - sections/narratives
    - tests

---

## 16. 最终验收清单

完成后，最终报告必须满足：

- [ ] 报告开头 300 字内能说明任务目标和仓库/对比对象。
- [ ] 每个仓库都说明“是什么、解决什么问题、技术栈、入口、成熟度、适用场景”。
- [ ] 技术路线章节解释架构和核心模块，而不是只列 code insight。
- [ ] 对比章节先给结论，再给矩阵。
- [ ] 推荐章节按快速 demo / 论文复现 / 工程集成 / 二次开发给场景化建议。
- [ ] 推荐 claim 为 recommendation 或 pending，且 requires_user_review=True。
- [ ] 风险章节按用户影响分组。
- [ ] next_steps 是可执行行动清单，而不是简单 pending steps。
- [ ] evidence appendix 分组展示 source_type / strength / source_uri / locator / raw id。
- [ ] 前 12 章正文不大段 dump raw evidence id。
- [ ] claim label 保留。
- [ ] 非 pending claim 有 evidence_ids。
- [ ] weak/missing evidence 可见，并进入 pending_warnings 或 pending claim。
- [ ] 无 run_log 不声称复现成功。
- [ ] `GET /report` 无副作用。
- [ ] `POST /generate-report` / `regenerate-report` / `export` / `confirm-report` 仍可用。
- [ ] 旧前端可继续读取 `ReportResponse`。
- [ ] `pytest mo_api/tests` 通过，或清楚说明与本次无关的历史失败。

---

## 17. 最终回复要求

实现完成后，Claude Code 最终回复必须包含：

1. 改动概览。
2. 新增/修改文件列表。
3. Report v2 如何解决“证据喧宾夺主”的问题。
4. Schema 是否兼容前端。
5. 证据/claim/R-003/R-004 如何保持。
6. 测试命令与结果。
7. 已知限制和后续建议。

不要声称你做了没有测试验证的事情。
