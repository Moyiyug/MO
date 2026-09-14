# MO 深度研究报告能力升级开发计划

> 对应需求文档：`docs/prompt/MO_Deep_Research_Report_PRD.md`
>
> 目标：把当前“证据/结构化数据拼接型报告”升级为“结论先行、解释链清晰、证据可追溯但默认不打断阅读”的深度研究报告能力。

---

## 0. 上下文与约束确认

### 0.1 已读取上下文

本计划基于以下上下文制定：

- `docs/context/MO_PRD.md`
- `docs/context/MO_Tech.md`
- `docs/context/MO_Backend.md`
- `docs/context/MO_Frontend.md`
- `docs/context/MO_Backend_Testing.md`
- `docs/prompt/MO_Deep_Research_Report_PRD.md`

### 0.2 主 PRD 约束

本轮开发必须遵守：

- `R-001`：PlanMode 先于 ExecuteMode，不能绕过计划审批。
- `R-003`：关键结论必须保留 `fact | inference | recommendation | pending` 标签；非 pending 结论必须有 `evidence_ids`。
- `R-004`：依赖安装、shell、模型/数据下载、付费 API、长任务、最终强推荐必须审批。
- `F-006`：论文/资料必须区分官方论文、官方文档、背景资料、未验证资料。
- `F-008`：推荐必须包含限制和证据。
- `F-009`：证据链必须可追溯，weak/missing 不能被隐藏。
- `F-011`：报告要能导出 Markdown，并保留 claim label 与 pending warning。
- `F-012`：模型配置只来自 `model_profiles.json` 和 env，业务代码不得硬编码模型名、base_url、key。
- `P-006/P-007`：Evidence 与 Report 视图必须可追溯，Markdown 必须 sanitize。

### 0.3 本 PRD 覆盖范围

本计划覆盖 `MO_Deep_Research_Report_PRD.md` 中的：

- `F1` PaperQA 综合回答进入报告种子。
- `F2` PaperQA 多问题查询。
- `F3` GPTResearcher 报告进入研究综合。
- `F4` 新增 `ResearchSynthesisService`。
- `F5` 默认阅读报告改为深度研究叙事结构。
- `F6` 默认报告与数据视图彻底分层。
- `F7` 安全降级策略。
- `F8` 研究质量评分与提示。

### 0.4 不做事项

本轮不做：

- 不真实执行大规模复现测试。
- 不自动做最终技术选型审批。
- 不允许 LLM 新增无证据事实。
- 不让默认阅读报告替代 evidence/data 视图。
- 不大规模重写前端视觉系统。
- 不新增绕过 `ModelGateway` 的模型调用。

---

## 1. 当前实现诊断

### 1.1 已有能力

后端已有：

- `ReportSectionSeed`：位于 `apps/api/mo_api/models/report_seed.py`，用于执行节点给报告写章节种子。
- `paper_research` 节点：位于 `apps/api/mo_api/workflows/nodes/paper_research.py`，当前能调用 PaperQA 和 GPTResearcher adapter。
- `ReportContextService`：位于 `apps/api/mo_api/services/report_context.py`，统一聚合 task、plan、events、repo_cards、evidence、comparison、reproducibility、report_seeds。
- `ReportService`：位于 `apps/api/mo_api/services/report_service.py`，生成 13 个内部章节，调用 `SectionPolisher` 和 `FinalReportPolisher`。
- `SectionPolisher` / `FinalReportPolisher`：位于 `apps/api/mo_api/services/report_polish.py`。
- 前端 report reader/data/evidence 分视图基础：位于 `apps/web/src/pages/ReportPage.tsx` 和 `apps/web/src/features/report/components/*`。

### 1.2 当前主要差距

| PRD 问题 | 当前位置 | 当前表现 | 目标 |
|---|---|---|---|
| PaperQA answer 丢失 | `paper_research.py` | 只把 contexts 转 evidence，`answer.answer` 未进入 seed | 保存多问题回答并写入 `structured_data.paperqa_answers` |
| web report 被弱化 | `paper_research.py` | `web_result.report` 作为一条 evidence，不进入叙事综合 | 写入 seed structured data，供研究综合使用 |
| 缺研究综合层 | 无 | SectionPolisher 被迫做表达润色，无法提炼观点 | 新增 `ResearchSynthesisService` |
| 默认报告像系统报告 | `report_polish.py` | `FinalReportPolisher` 要求 13 个编号章节 | 改为深度研究叙事结构 |
| fallback 泄露结构化草稿 | `SectionPolisher._fallback` | fallback 返回 `draft.structured_markdown` | reader fallback 返回安全短文，结构化数据只进 metadata/data view |
| 研究质量无显式评分 | `Report` | 只有 pending warnings | 新增 `ResearchQuality` |

---

## 2. 总体设计架构

### 2.1 目标链路

```text
RepoCard / CodeUnderstanding / PaperQA / WebResearch / Comparison / Reproducibility
        |
        v
EvidenceItem + ReportSectionSeed + PaperQAAnswerRecord + WebReport
        |
        v
ResearchSynthesisService
        |
        v
ResearchSynthesis + ResearchQuality + synthesis section seeds
        |
        v
SectionPolisher
        |
        v
Report.sections: 13 个内部章节，保留结构化依据、claim、metadata
        |
        v
FinalReportPolisher
        |
        v
Report.markdown: 默认深度研究叙事全文
        |
        v
Frontend Reader View / Data View / Evidence View 分层展示
```

### 2.2 分层职责

| 层 | 职责 | 不能做 |
|---|---|---|
| Adapter | 调用 PaperQA / GPTResearcher，返回 MO adapter 对象 | 不写 DB，不生成最终结论 |
| Workflow Node | 受权限门控，调用 adapter，创建 evidence 和 section seed | 不做最终报告叙事，不绕过失败降级 |
| `ResearchSynthesisService` | 综合已有材料，生成研究观点、权衡、不确定性、下一步 | 不新增无证据事实，不创建 evidence |
| `ReportService` | 组装上下文、调用综合层、生成章节和最终 report | 不直接硬编码模型配置 |
| `SectionPolisher` | 章节表达润色 | 不新增事实，不把 fallback 草稿暴露给 reader |
| `FinalReportPolisher` | 把章节和 synthesis 编排为深度研究报告 | 不保留 13 章强约束，不输出证据大表 |
| Frontend Report | reader/data/evidence 分层展示 | 不把服务端数据复制到 Zustand，不渲染 raw HTML |

### 2.3 数据落点

优先复用现有 JSON 存储，避免不必要迁移：

- `ReportSectionSeed.structured_data.paperqa_answers`
- `ReportSectionSeed.structured_data.web_report`
- `ReportSectionSeed.structured_data.web_sources`
- `Report.sections[].metadata.structured_markdown`
- `Report.sections[].metadata.seed_structured_data`
- 新增可选字段：
  - `Report.research_synthesis`
  - `Report.research_quality`

如果不希望改 DB 表结构，现有 `ReportTable.report_data` 是 JSON，可以安全承载 `Report` 模型新增可选字段。

---

## 3. 数据模型设计

### 3.1 新增模型文件

新增：

```text
apps/api/mo_api/models/research_synthesis.py
```

建议模型：

```python
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PaperQAAnswerRecord(BaseModel):
    question: str
    answer: str = ""
    context_evidence_ids: list[str] = Field(default_factory=list)
    source_names: list[str] = Field(default_factory=list)
    failed: bool = False
    warning: str | None = None


class ResearchSynthesis(BaseModel):
    thesis: str = ""
    key_insights: list[str] = Field(default_factory=list)
    repo_interpretations: dict[str, str] = Field(default_factory=dict)
    tradeoffs: list[str] = Field(default_factory=list)
    uncertainty: list[str] = Field(default_factory=list)
    next_questions: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class ResearchQuality(BaseModel):
    research_depth: Literal["shallow", "medium", "deep"] = "shallow"
    confidence_level: Literal["low", "medium", "high"] = "low"
    evidence_coverage: float = 0.0
    limitations: list[str] = Field(default_factory=list)
    has_paperqa_answer: bool = False
    has_web_report: bool = False
    repo_card_count: int = 0
    has_comparison: bool = False
    has_reproducibility: bool = False
    weak_or_missing_evidence_count: int = 0
```

### 3.2 扩展 `Report`

修改：

```text
apps/api/mo_api/models/report.py
apps/web/src/types/report.ts
```

后端：

```python
from .research_synthesis import ResearchQuality, ResearchSynthesis


class Report(BaseModel):
    ...
    research_synthesis: ResearchSynthesis | None = None
    research_quality: ResearchQuality | None = None
```

前端：

```ts
export interface ResearchSynthesis {
  thesis: string
  key_insights: string[]
  repo_interpretations: Record<string, string>
  tradeoffs: string[]
  uncertainty: string[]
  next_questions: string[]
  evidence_ids: string[]
}

export interface ResearchQuality {
  research_depth: 'shallow' | 'medium' | 'deep'
  confidence_level: 'low' | 'medium' | 'high'
  evidence_coverage: number
  limitations: string[]
  has_paperqa_answer: boolean
  has_web_report: boolean
  repo_card_count: number
  has_comparison: boolean
  has_reproducibility: boolean
  weak_or_missing_evidence_count: number
}

export interface ReportResponse {
  ...
  research_synthesis?: ResearchSynthesis | null
  research_quality?: ResearchQuality | null
}
```

### 3.3 Seed structured data 约定

`paper_supplement` seed：

```json
{
  "materials": [],
  "paperqa_answers": [
    {
      "question": "围绕研究目标，这些资料给出的核心结论是什么？",
      "answer": "...",
      "context_evidence_ids": ["..."],
      "source_names": ["..."],
      "failed": false,
      "warning": null
    }
  ],
  "web_report": "...",
  "web_sources": [
    { "url": "...", "summary": "..." }
  ]
}
```

`task_background` / `repo_overview` / `comparison_matrix` / `recommendation` / `next_steps` synthesis seed：

```json
{
  "research_synthesis": {
    "thesis": "...",
    "key_insights": [],
    "repo_interpretations": {},
    "tradeoffs": [],
    "uncertainty": [],
    "next_questions": [],
    "evidence_ids": []
  },
  "research_quality": {
    "research_depth": "medium",
    "confidence_level": "medium",
    "evidence_coverage": 0.72,
    "limitations": []
  }
}
```

---

## 4. 开发阶段规划

## Phase 1：PaperQA 和 Web 解释性材料接入

### 4.1 目标

实现 PRD `F1`、`F2`、`F3`：

- PaperQA 多问题查询。
- 保存 `answer.answer`。
- contexts 继续生成 evidence。
- `paperqa_answers` 写入 `ReportSectionSeed.structured_data`。
- `web_result.report` 写入 seed，不只作为 evidence。

### 4.2 修改文件

```text
apps/api/mo_api/models/research_synthesis.py
apps/api/mo_api/workflows/nodes/paper_research.py
apps/api/mo_api/tests/unit/test_paperqa_adapter.py
apps/api/mo_api/tests/unit/test_report_context_seed.py
apps/api/mo_api/tests/integration/test_e2e_smoke.py
```

### 4.3 PaperQA 问题集

在 `paper_research.py` 中新增函数：

```python
def _build_deep_research_questions(goal: str, repo_names: list[str]) -> list[str]:
    target = goal or "本次仓库调研目标"
    repos = "、".join(repo_names) if repo_names else "候选仓库"
    return [
        f"围绕「{target}」，这些资料给出的核心结论是什么？",
        f"这些资料如何解释 {repos} 的架构设计、核心抽象和适用边界？",
        f"这些资料指出了哪些工程成熟度、复现性、维护风险或使用限制？",
        f"如果要做多方案选型，这些资料支持哪些判断，哪些判断仍不充分？",
    ]
```

### 4.4 多问题查询代码方向

```python
from ...models.research_synthesis import PaperQAAnswerRecord


async def _query_paperqa_answers(
    ctx,
    *,
    doc_paths: list[str],
    questions: list[str],
    task_id: str,
    repo_urls: list[str],
    paper_urls: list[str],
    repo_cards: list,
) -> tuple[list[PaperQAAnswerRecord], list[PaperMaterial], list[str]]:
    answer_records: list[PaperQAAnswerRecord] = []
    materials: list[PaperMaterial] = []
    evidence_ids: list[str] = []

    for question in questions:
        try:
            answer = await ctx.paper_adapter.query_papers(
                doc_paths,
                question=question,
                task_id=task_id,
            )
        except PaperResearchError as exc:
            answer_records.append(
                PaperQAAnswerRecord(
                    question=question,
                    failed=True,
                    warning=str(exc)[:300],
                )
            )
            continue

        context_eids: list[str] = []
        source_names: list[str] = []
        for c in answer.contexts:
            # 复用现有 _classify_material 与 EvidenceItem 创建逻辑。
            # 每个 context 写 EvidenceItem，并加入 context_eids。
            ...

        answer_records.append(
            PaperQAAnswerRecord(
                question=question,
                answer=answer.answer[:4000],
                context_evidence_ids=context_eids,
                source_names=source_names,
                failed=False,
            )
        )

    return answer_records, materials, evidence_ids
```

实现注意：

- 每个问题失败不阻塞整个节点。
- 对同一 context 可以允许重复 evidence，但更推荐后续用 `EvidenceService.add` 的去重能力或 `find_by_locator` 避免重复。
- answer 本身不作为 `fact`，只是研究综合材料。
- 若所有 PaperQA 查询失败，仍保留 paper URL pending evidence。

### 4.5 paper_supplement seed 升级

当前 seed 是统计型：

```python
narrative_lines = [f"本次资料调研收集 {len(materials)} 项资料。"]
```

目标改为解释型：

```python
successful_answers = [a for a in paperqa_answers if a.answer and not a.failed]
answer_summary = "\n".join(
    f"- {a.question}\n  {a.answer[:800]}"
    for a in successful_answers[:4]
)

narrative_lines = []
if answer_summary:
    narrative_lines.append("PaperQA 对资料的综合回答：")
    narrative_lines.append(answer_summary)
else:
    narrative_lines.append("PaperQA 未能生成有效综合回答，本节仅保留资料证据和待核实项。")

if web_report:
    narrative_lines.append("联网调研摘要：")
    narrative_lines.append(web_report[:1200])
```

写入 seed：

```python
ReportSeedService(session).upsert_seed(
    task_id=task_id,
    section_key="paper_supplement",
    node=NODE_ID,
    narrative_seed="\n".join(narrative_lines),
    structured_data={
        "materials": [m.model_dump(mode="json") for m in materials],
        "paperqa_answers": [a.model_dump(mode="json") for a in paperqa_answers],
        "web_report": web_report,
        "web_sources": [s.model_dump(mode="json") for s in web_sources],
    },
    evidence_ids=evidence_ids,
    warnings=warnings,
)
```

### 4.6 Phase 1 测试

新增/修改测试：

```text
apps/api/mo_api/tests/unit/test_paper_research_node.py
apps/api/mo_api/tests/unit/test_report_context_seed.py
```

测试场景：

- PaperQA 返回 answer 和 contexts 时：
  - `paperqa_answers[0].answer` 存在。
  - context evidence id 被关联到 `context_evidence_ids`。
  - `paper_supplement.narrative_seed` 包含 answer 摘要。
- 一个问题失败时：
  - 该问题写入 `failed=true` 和 warning。
  - 其他问题仍继续。
- `allow_web_search=true` 且 web report 非空时：
  - `structured_data.web_report` 存在。
  - web sources 仍进入 evidence/data 视图。

测试样例：

```python
async def test_paper_research_writes_paperqa_answers(monkeypatch, client, created_task_id):
    async def fake_query(doc_paths, question, *, task_id):
        return PaperAnswer(
            answer="这些资料表明 Haystack 更偏 pipeline 工程化，LangChain 更偏应用编排。",
            contexts=[
                PaperContext(
                    text="Haystack provides pipeline abstractions.",
                    source_name="docs/haystack.md",
                    locator="p1",
                )
            ],
        )

    monkeypatch.setattr(ctx.paper_adapter, "query_papers", fake_query)
    ...
    seed = ReportSectionSeedRepository(session).list_by_task_and_section(
        created_task_id,
        "paper_supplement",
    )[0]
    assert seed.structured_data["paperqa_answers"][0]["answer"]
    assert "资料表明" in seed.narrative_seed
```

---

## Phase 2：新增 ResearchSynthesisService

### 4.7 目标

实现 PRD `F4`、`F8`：

- 聚合 PaperQA、Web、RepoCard、Comparison、Reproducibility、EvidenceDigest。
- 生成 `ResearchSynthesis`。
- 生成 `ResearchQuality`。
- 写入多个 section seed。
- 失败时安全降级，不阻断报告生成。

### 4.8 新增文件

```text
apps/api/mo_api/services/research_synthesis.py
apps/api/mo_api/tests/unit/test_research_synthesis.py
```

### 4.9 Service 接口设计

```python
from __future__ import annotations

import json
import logging
from pydantic import ValidationError

from ..adapters.model_gateway.gateway import ModelGateway
from ..models.research_synthesis import ResearchQuality, ResearchSynthesis
from .report_context import ReportContext
from .report_evidence import EvidenceDigest

logger = logging.getLogger("mo_api.research_synthesis")


class ResearchSynthesisService:
    def __init__(self, gateway: ModelGateway) -> None:
        self.gateway = gateway

    async def synthesize(
        self,
        context: ReportContext,
        *,
        evidence_digest: EvidenceDigest,
    ) -> tuple[ResearchSynthesis, ResearchQuality, list[str]]:
        quality = self.evaluate_quality(context, evidence_digest=evidence_digest)
        prompt = build_research_synthesis_prompt(context, quality, evidence_digest)
        try:
            profile = self.gateway.select(need_reasoning=True, need_json=True, long_context=True)
            raw = await self.gateway.complete(
                profile,
                [{"role": "user", "content": prompt}],
                max_tokens=3000,
                json_mode=True,
            )
            data = parse_json_object(raw)
            synthesis = ResearchSynthesis.model_validate(data)
            synthesis = self._enforce_boundaries(synthesis, context, evidence_digest)
            return synthesis, quality, []
        except (ValidationError, ValueError, Exception) as exc:
            logger.warning("research synthesis failed: %s", exc)
            fallback = self._fallback_synthesis(context, quality)
            return fallback, quality, [f"研究综合生成失败，已使用安全降级摘要：{str(exc)[:120]}"]
```

### 4.10 Prompt 规范

Prompt 必须强调：

- 只能基于输入材料。
- 不得新增事实。
- 不得把静态复现写成实测。
- 不得把 recommendation 写成最终强推荐。
- 必须输出 JSON。
- 必须输出 uncertainty。
- 如果证据不足，thesis 使用“初步判断”或“暂不能确定”。

示例：

```python
def build_research_synthesis_prompt(
    context: ReportContext,
    quality: ResearchQuality,
    evidence_digest: EvidenceDigest,
) -> str:
    paperqa_answers = extract_seed_field(context.report_seeds, "paperqa_answers")
    web_report = extract_seed_field(context.report_seeds, "web_report")
    repo_cards = [card.model_dump(mode="json") for card in context.repo_cards]
    comparison = context.comparison.model_dump(mode="json") if context.comparison else None
    reproducibility = (
        context.reproducibility.model_dump(mode="json")
        if context.reproducibility
        else None
    )

    return f"""
你是 MO 的研究综合器，不是证据生成器。

硬性规则：
1. 只能基于输入材料综合观点，不能新增材料中不存在的事实。
2. 没有 run_log 时，不得声称复现成功、实测通过、实际运行成功。
3. weak/missing evidence 支持的内容必须进入 uncertainty。
4. recommendation 只能作为需要用户审阅的建议，不得写成最终审批结论。
5. 输出 JSON，不要输出 Markdown fence。

输出 schema：
{{
  "thesis": "...",
  "key_insights": ["..."],
  "repo_interpretations": {{"repo_name": "..."}},
  "tradeoffs": ["..."],
  "uncertainty": ["..."],
  "next_questions": ["..."],
  "evidence_ids": ["..."]
}}

task_goal:
{context.task.goal}

research_quality:
{quality.model_dump_json()}

repo_cards:
{json.dumps(repo_cards, ensure_ascii=False)[:10000]}

paperqa_answers:
{json.dumps(paperqa_answers, ensure_ascii=False)[:10000]}

web_report:
{str(web_report or "")[:6000]}

comparison:
{json.dumps(comparison, ensure_ascii=False)[:8000]}

reproducibility:
{json.dumps(reproducibility, ensure_ascii=False)[:8000]}

evidence_digest:
{format_digest_for_prompt(evidence_digest)}
""".strip()
```

### 4.11 质量评分逻辑

`ResearchQuality` 优先确定性规则，不依赖 LLM。

```python
def evaluate_quality(
    self,
    context: ReportContext,
    *,
    evidence_digest: EvidenceDigest,
) -> ResearchQuality:
    paperqa_answers = extract_seed_field(context.report_seeds, "paperqa_answers") or []
    has_paperqa = any(a.get("answer") and not a.get("failed") for a in paperqa_answers)
    web_report = extract_seed_field(context.report_seeds, "web_report")
    weak_count = len(evidence_digest.weak_or_missing_ids)
    evidence_total = max(len(evidence_digest.refs), 1)
    coverage = max(0.0, min(1.0, 1 - weak_count / evidence_total))

    points = 0
    points += 1 if has_paperqa else 0
    points += 1 if web_report else 0
    points += 1 if len(context.repo_cards) >= 2 else 0
    points += 1 if context.comparison is not None else 0
    points += 1 if context.reproducibility is not None else 0
    points += 1 if coverage >= 0.7 else 0

    depth = "deep" if points >= 5 else "medium" if points >= 3 else "shallow"
    confidence = "high" if points >= 5 and weak_count <= 2 else "medium" if points >= 3 else "low"

    limitations = []
    if not has_paperqa:
        limitations.append("PaperQA 未产生有效综合回答。")
    if not web_report:
        limitations.append("缺少联网调研报告或联网调研未启用。")
    if not any(e.source_type.value == "run_log" for e in context.evidence_items):
        limitations.append("没有 run_log，复现相关判断仅限静态评估。")
    if weak_count:
        limitations.append(f"存在 {weak_count} 条 weak/missing 证据。")

    return ResearchQuality(
        research_depth=depth,
        confidence_level=confidence,
        evidence_coverage=coverage,
        limitations=limitations,
        has_paperqa_answer=has_paperqa,
        has_web_report=bool(web_report),
        repo_card_count=len(context.repo_cards),
        has_comparison=context.comparison is not None,
        has_reproducibility=context.reproducibility is not None,
        weak_or_missing_evidence_count=weak_count,
    )
```

### 4.12 写入 section seeds

在 `ResearchSynthesisService` 或 `ReportService` 中新增写入函数：

```python
def write_synthesis_seeds(
    session: Session,
    *,
    task_id: str,
    synthesis: ResearchSynthesis,
    quality: ResearchQuality,
    warnings: list[str],
) -> None:
    service = ReportSeedService(session)
    payload = {
        "research_synthesis": synthesis.model_dump(mode="json"),
        "research_quality": quality.model_dump(mode="json"),
    }
    mapping = {
        "task_background": synthesis.thesis,
        "paper_supplement": "\n".join(synthesis.key_insights),
        "repo_overview": "\n".join(
            f"{name}: {text}" for name, text in synthesis.repo_interpretations.items()
        ),
        "comparison_matrix": "\n".join(synthesis.tradeoffs),
        "recommendation": "\n".join(synthesis.tradeoffs + synthesis.uncertainty),
        "next_steps": "\n".join(synthesis.next_questions),
    }
    for section_key, narrative in mapping.items():
        service.upsert_seed(
            task_id=task_id,
            section_key=section_key,
            node="research_synthesis",
            narrative_seed=narrative or synthesis.thesis,
            structured_data=payload,
            evidence_ids=synthesis.evidence_ids,
            warnings=warnings + quality.limitations,
        )
```

### 4.13 接入 `ReportService.generate_async`

修改位置：

```text
apps/api/mo_api/services/report_service.py
```

建议流程：

```python
context = ReportContextService(self.session).build(task_id)
evidence_digest = build_evidence_digest(context.evidence_items)

synthesis, quality, synthesis_warnings = await ResearchSynthesisService(
    self._ensure_gateway()
).synthesize(context, evidence_digest=evidence_digest)

write_synthesis_seeds(
    self.session,
    task_id=task_id,
    synthesis=synthesis,
    quality=quality,
    warnings=synthesis_warnings,
)

# 重新构建 context，确保刚写入的 synthesis seed 被 SectionPolisher 读取。
context = ReportContextService(self.session).build(task_id)
```

注意：

- `ResearchSynthesisService` 失败不能阻塞报告生成。
- 失败 warning 进入 `pending_warnings` 或 section metadata。
- `Report` 保存时写入 `research_synthesis=synthesis` 和 `research_quality=quality`。

### 4.14 Phase 2 测试

新增：

```text
apps/api/mo_api/tests/unit/test_research_synthesis.py
```

覆盖：

- 合法 JSON 输出能通过 `ResearchSynthesis` schema。
- 输出空 uncertainty 时应补充安全不确定性。
- 模型返回非 JSON 时 fallback 不抛出。
- 没有 run_log 时 synthesis/final prompt 不允许出现“复现成功”。
- `write_synthesis_seeds` 写入 6 个目标 section。
- `ResearchQuality` 在低证据情况下为 `low/shallow`。

示例：

```python
async def test_research_synthesis_fallback_does_not_block(fake_gateway, report_context):
    fake_gateway.complete.side_effect = RuntimeError("model unavailable")
    service = ResearchSynthesisService(fake_gateway)

    synthesis, quality, warnings = await service.synthesize(
        report_context,
        evidence_digest=build_evidence_digest(report_context.evidence_items),
    )

    assert synthesis.thesis
    assert synthesis.uncertainty
    assert quality.confidence_level in {"low", "medium", "high"}
    assert warnings
```

---

## Phase 3：Reader Report 重构与安全 fallback

### 4.15 目标

实现 PRD `F5`、`F7`：

- `report.markdown` 改为深度研究叙事结构。
- 不再要求 13 个编号章节。
- 默认全文不包含 evidence appendix、score matrix、raw rationale。
- `SectionPolisher` fallback 不暴露 `structured_markdown`。
- `FinalReportPolisher` fallback 不拼接结构化全文。
- 新增内部禁词校验。

### 4.16 修改文件

```text
apps/api/mo_api/services/report_polish.py
apps/api/mo_api/services/report_service.py
apps/api/mo_api/tests/unit/test_report_polish.py
apps/api/mo_api/tests/unit/test_report_service.py
apps/api/mo_api/tests/integration/test_report_generation.py
```

### 4.17 SectionPolisher fallback 改造

当前：

```python
reader_markdown=draft.structured_markdown
```

目标：

```python
SAFE_SECTION_FALLBACK_ZH = (
    "本节阅读版生成失败。为避免将结构化数据误展示为正文，"
    "系统暂不展示自动整理后的段落。请切换到数据视图查看本节原始依据、结论和证据。"
)


def _fallback(self, draft: SectionDraft, reason: str) -> PolishedSection:
    return PolishedSection(
        key=draft.key,
        title=draft.title,
        reader_markdown=SAFE_SECTION_FALLBACK_ZH,
        summary=draft.summary or "本节阅读版暂不可用，结构化依据已保留在数据视图。",
        polish_status="fallback",
        warnings=[f"section polish fallback: {reason}"],
    )
```

结构化草稿继续由 `ReportService` 写入：

```python
metadata["structured_markdown"] = draft.structured_markdown
```

### 4.18 FinalReportPolisher 新接口

建议修改 `polish_report`：

```python
async def polish_report(
    self,
    *,
    research_synthesis: ResearchSynthesis | None,
    research_quality: ResearchQuality | None,
    executive_summary: str | None,
    sections: list[ReportSection],
    pending_warnings: list[str],
    output_language: str,
    fallback_markdown: str,
) -> str:
    ...
```

### 4.19 深度研究报告校验

替换：

```python
has_required_report_sections(markdown)
```

为：

```python
FORBIDDEN_READER_TERMS = [
    "RepoCard",
    "model_inference",
    "source_uri",
    "raw evidence id",
    "static_reproducibility_assessment",
    "LLM 未返回",
    "score=",
    "docs=",
    "deps=",
    "entrypoints=",
    "M10 sandbox",
    "ReportSectionSeed",
    "structured_markdown",
]


def validate_deep_research_markdown(markdown: str) -> list[str]:
    errors: list[str] = []
    text = (markdown or "").strip()
    if not text.startswith("#"):
        errors.append("missing title")
    if len(text) < 800:
        errors.append("too short")
    required_patterns = {
        "conclusion": r"结论|判断|Conclusion|Finding",
        "uncertainty": r"不确定|边界|限制|Uncertainty|Limitation",
        "next_steps": r"下一步|验证|Next",
    }
    for name, pattern in required_patterns.items():
        if not re.search(pattern, text, flags=re.I):
            errors.append(f"missing {name}")
    for term in FORBIDDEN_READER_TERMS:
        if term in text:
            errors.append(f"forbidden term: {term}")
    if re.search(r"(?m)^##\s*13\.", text):
        errors.append("contains evidence appendix section")
    return errors
```

### 4.20 FinalReportPolisher prompt

新 prompt 目标结构：

```markdown
# MO 深度调研报告

## 结论先行

## 为什么是这个判断

## 候选方案如何理解

## 关键权衡

## 不确定性与边界

## 下一步验证路线
```

Prompt 约束：

- 不输出证据附录。
- 不输出完整评分矩阵。
- 不输出 raw evidence id 或 source_uri。
- 可保留 E01/E02 这种短证据编号，但默认建议少用。
- 必须说明没有 run_log 时复现判断只是静态评估。
- `confidence_level=low` 时不得强推荐。

### 4.21 安全文级 fallback

不要把 `_assemble_markdown_v2(sections)` 作为默认 reader fallback。

新增：

```python
def build_safe_deep_research_fallback(
    *,
    synthesis: ResearchSynthesis | None,
    quality: ResearchQuality | None,
    pending_warnings: list[str],
) -> str:
    thesis = synthesis.thesis if synthesis and synthesis.thesis else "本次研究综合结论生成失败。"
    uncertainty = synthesis.uncertainty if synthesis else []
    next_questions = synthesis.next_questions if synthesis else []
    limitations = quality.limitations if quality else []

    parts = [
        "# MO 深度调研报告",
        "",
        "## 结论先行",
        thesis,
        "",
        "## 为什么是这个判断",
        "系统已保留仓库分析、资料调研、对比矩阵和复现评估数据。当前阅读版使用安全降级摘要，避免将结构化数据误展示为正文。",
        "",
        "## 候选方案如何理解",
        "请进入数据视图查看各仓库的结构化分析与章节依据。",
        "",
        "## 关键权衡",
        "当前无法稳定生成完整权衡叙事，请以对比页和数据视图为准。",
        "",
        "## 不确定性与边界",
    ]
    parts.extend(f"- {item}" for item in (uncertainty + limitations + pending_warnings)[:8])
    parts.extend(["", "## 下一步验证路线"])
    parts.extend(f"{i}. {q}" for i, q in enumerate(next_questions[:6] or ["进入数据视图检查证据与结构化依据。"], 1))
    return "\n".join(parts).strip() + "\n"
```

### 4.22 ReportService 组装调整

`ReportService.generate_async` 中保留两类 Markdown：

- `section.metadata["structured_markdown"]`：13 章结构化依据。
- `report.markdown`：默认深度研究叙事全文。

建议：

```python
safe_fallback_markdown = build_safe_deep_research_fallback(
    synthesis=synthesis,
    quality=quality,
    pending_warnings=unique_pending_warnings,
)

markdown = await FinalReportPolisher(self._ensure_gateway()).polish_report(
    research_synthesis=synthesis,
    research_quality=quality,
    executive_summary=executive_summary,
    sections=sections,
    pending_warnings=unique_pending_warnings,
    output_language=task.output_language.value,
    fallback_markdown=safe_fallback_markdown,
)
```

### 4.23 Phase 3 测试

覆盖：

- `SectionPolisher._fallback` 不包含 `structured_markdown` 原文。
- `FinalReportPolisher` 不再要求 13 个编号章节。
- 合法深度研究结构通过校验。
- 禁词出现时返回 fallback。
- `report.markdown` 不包含 evidence appendix、raw evidence id、`source_uri`、`RepoCard`。
- 无 run_log 时不能出现“复现成功”“实测通过”。

示例：

```python
def test_validate_deep_research_markdown_rejects_internal_terms():
    markdown = "# MO 深度调研报告\n\n## 结论先行\nRepoCard source_uri score=0.8\n\n## 不确定性与边界\n...\n\n## 下一步验证路线\n..."
    errors = validate_deep_research_markdown(markdown)
    assert any("RepoCard" in e for e in errors)
    assert any("source_uri" in e for e in errors)
```

---

## Phase 4：前端 reader/data/evidence 小幅调整

### 4.24 目标

实现 PRD `F6`：

- 默认 `/report` 以研究结论和质量提示为主。
- `/report/full` 展示深度研究叙事版全文。
- `/report/data` 展示结构化依据入口。
- `/report/evidence` 展示证据附录。
- reader section 提供“查看本章数据、结论与证据”的入口。

### 4.25 修改文件

```text
apps/web/src/types/report.ts
apps/web/src/pages/ReportPage.tsx
apps/web/src/features/report/components/ReportReaderOverview.tsx
apps/web/src/features/report/components/ReportReaderFull.tsx
apps/web/src/features/report/components/ReportReaderSection.tsx
apps/web/src/features/report/components/ReportDataOverview.tsx
apps/web/src/features/report/components/ReportSectionDataView.tsx
apps/web/src/features/report/components/reportViewUtils.ts
apps/web/src/lib/uiCopy.ts
```

### 4.26 前端显示规则

默认 reader summary：

- 显示 `report.research_synthesis.thesis`。
- 显示 `key_insights` 前 3 条。
- 显示 `research_quality.confidence_level` 和 `limitations`。
- 不显示 evidence 大表。
- 给出 data/evidence 入口。

`ReportReaderOverview` 方向：

```tsx
export function ReportReaderOverview({ report, taskGoal, taskId, ... }) {
  const synthesis = report.research_synthesis
  const quality = report.research_quality

  return (
    <div className="space-y-4">
      <section>
        <h2>结论先行</h2>
        <p>{synthesis?.thesis ?? report.executive_summary ?? '报告已生成，请查看全文。'}</p>
      </section>

      {quality && (
        <section>
          <h3>可信度与边界</h3>
          <div>研究深度：{quality.research_depth}</div>
          <div>置信度：{quality.confidence_level}</div>
          {quality.limitations.slice(0, 4).map((item) => (
            <p key={item}>{item}</p>
          ))}
        </section>
      )}

      <nav>
        <Link to={`/tasks/${taskId}/report/full`}>阅读全文</Link>
        <Link to={`/tasks/${taskId}/report/data`}>查看数据依据</Link>
        <Link to={`/tasks/${taskId}/report/evidence`}>查看证据</Link>
      </nav>
    </div>
  )
}
```

### 4.27 证据请求规则

当前 `ReportPage.tsx` 已有：

```ts
const shouldFetchEvidence =
  Boolean(taskId) &&
  Boolean(report) &&
  (viewMode === 'data-section' || viewMode === 'evidence')
```

保留这个规则。不要在 reader summary/full 默认请求 evidence。

### 4.28 前端测试与构建

最低要求：

```powershell
cd apps\web
npm run build
```

如已有前端测试框架，建议增加：

- `ReportReaderOverview` 有 synthesis 时显示 thesis。
- 无 synthesis 时使用 executive_summary fallback。
- reader 模式不触发 evidence query。
- data/evidence 模式触发 evidence query。

---

## Phase 5：端到端验证与 Demo 打磨

### 4.29 目标

确保一个 RAG 框架对比任务能生成深度研究报告。

建议 demo 输入：

```text
研究目标：对比 LangChain、LlamaIndex、Haystack 在 RAG 应用中的架构定位、工程成熟度和复现风险。
仓库：
- https://github.com/langchain-ai/langchain
- https://github.com/run-llama/llama_index
- https://github.com/deepset-ai/haystack
权限：
- allow_repo_clone=true
- allow_web_search=true
- allow_smoke_test=false
- allow_dependency_install=false
```

### 4.30 验收命令

后端单测：

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_paper_research_node.py apps/api/mo_api/tests/unit/test_research_synthesis.py apps/api/mo_api/tests/unit/test_report_polish.py apps/api/mo_api/tests/unit/test_report_service.py apps/api/mo_api/tests/integration/test_report_generation.py -q
```

后端全量：

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q
```

前端构建：

```powershell
cd apps\web
npm run build
```

### 4.31 自动化内容验收脚本建议

可以新增测试工具：

```text
apps/api/mo_api/tests/helpers/report_assertions.py
```

示例：

```python
FORBIDDEN_READER_TERMS = [
    "RepoCard",
    "model_inference",
    "source_uri",
    "static_reproducibility_assessment",
    "score=",
    "deps=",
    "entrypoints=",
    "ReportSectionSeed",
    "structured_markdown",
]


def assert_deep_research_reader(markdown: str) -> None:
    assert "# MO 深度调研报告" in markdown
    assert "结论" in markdown or "判断" in markdown
    assert "不确定" in markdown or "边界" in markdown
    assert "下一步" in markdown or "验证" in markdown
    for term in FORBIDDEN_READER_TERMS:
        assert term not in markdown
    assert "复现成功" not in markdown
    assert "实测通过" not in markdown
```

---

## 5. 代码规范

### 5.1 后端规范

- Router 不新增复杂逻辑；本轮主要改 service/node/model。
- 新模型放 `apps/api/mo_api/models/`，Pydantic 2 风格。
- 新服务放 `apps/api/mo_api/services/`。
- LLM 调用必须通过 `ModelGateway`。
- JSON 输出必须 `json_mode=True` 并用 Pydantic validate。
- 所有上游异常必须脱敏，不能泄露 key、token、绝对路径、堆栈。
- 每个新增服务提供 deterministic fallback。
- 不真实联网、不真实扣费用于测试。
- 不把模型推断写为 fact。

### 5.2 Report 规范

- `Report.sections` 继续保留 13 个内部章节。
- `Report.markdown` 是默认 reader 深度研究报告，不再等于 13 章拼接。
- `evidence_references` 章节只在 data/evidence view 中出现，不进入默认全文。
- `SectionPolisher` 只做人话化，不新增事实。
- `ResearchSynthesisService` 只综合已有材料，不创建 evidence。
- `FinalReportPolisher` 只做叙事编排，不修改事实、排名、证据边界。

### 5.3 前端规范

- API 类型更新只改 `apps/web/src/types/report.ts`。
- reader 默认展示 synthesis 和 quality。
- data/evidence 视图保留完整可追溯性。
- 不在 reader 首屏展示 raw evidence id、source_uri、完整 JSON。
- Markdown 继续使用 `SafeMarkdown`。
- 证据 query 只在 data/evidence 视图触发。
- API base URL 仍来自 `VITE_API_BASE_URL`。

---

## 6. 测试规范

### 6.1 单元测试清单

| 测试文件 | 覆盖内容 |
|---|---|
| `unit/test_paper_research_node.py` | PaperQA 多问题、answer 写 seed、单问题失败降级、web_report 入 seed |
| `unit/test_research_synthesis.py` | JSON schema、quality 评分、fallback、seed 写入 |
| `unit/test_report_polish.py` | 深度报告校验、禁词、fallback 不泄露 structured markdown |
| `unit/test_report_service.py` | report.markdown 与 sections 分层、synthesis/quality 入 Report |
| `unit/test_report_context_seed.py` | report seeds 可读，paperqa_answers/web_report 可被聚合 |
| `unit/test_report_evidence.py` | evidence digest 不暴露 raw id 到 reader |

### 6.2 集成测试清单

| 测试文件 | 覆盖内容 |
|---|---|
| `integration/test_report_generation.py` | generate/get/export/regenerate 保持可用，默认 report 为深度叙事 |
| `integration/test_e2e_smoke.py` | mock 上游端到端任务生成 reader/data/evidence |
| `integration/test_demo_fixtures.py` | demo report 不含内部术语，数据视图仍可追溯 |

### 6.3 必测断言

默认 `report.markdown` 必须包含：

- `# MO 深度调研报告`
- `结论先行` 或同义标题
- `为什么` 或解释链
- `候选方案` 或方案理解
- `关键权衡`
- `不确定性与边界`
- `下一步验证`

默认 `report.markdown` 必须不包含：

- `RepoCard`
- `model_inference`
- `source_uri`
- `raw evidence id`
- `static_reproducibility_assessment`
- `LLM 未返回`
- `score=`
- `docs=`
- `deps=`
- `entrypoints=`
- `M10 sandbox`
- `ReportSectionSeed`
- `structured_markdown`
- `复现成功`（无 run_log 时）
- `实测通过`（无 run_log 时）

数据视图必须仍能看到：

- 13 个内部章节。
- `structured_markdown`。
- `seed_structured_data`。
- `paperqa_answers`。
- `web_report`。
- comparison matrix。
- evidence ids 和 source uri。
- polish status 和 warnings。

---

## 7. 验收标准

### 7.1 功能验收

| PRD | 验收标准 |
|---|---|
| F1 | PaperQA 返回 answer 时，`paper_supplement` seed 包含 answer 摘要，data view 可查看 `paperqa_answers` |
| F2 | 至少 4 个 PaperQA 深度问题；单个查询失败不阻塞节点 |
| F3 | `web_result.report` 进入 seed structured data，默认报告吸收观点而不直接粘贴长文 |
| F4 | 新增 `ResearchSynthesisService`，输出 thesis、insights、repo interpretations、tradeoffs、uncertainty、next questions |
| F5 | `report.markdown` 为结论先行深度研究结构，不再要求 13 个编号章节 |
| F6 | reader/data/evidence 视图分层；默认 reader 不显示证据大表 |
| F7 | Section/Final fallback 不泄露 structured markdown |
| F8 | 默认报告包含不确定性与边界；低置信度不输出强推荐 |

### 7.2 业务验收

用户阅读默认报告 1 分钟内能回答：

- 本次研究的核心判断是什么？
- 为什么得到这个判断？
- 每个候选方案适合什么场景？
- 结论有哪些限制？
- 下一步该验证什么？

### 7.3 安全验收

- 无 run log 时不得声称“复现成功”或“实测通过”。
- weak/missing evidence 不得变成确定事实。
- recommendation 必须保留人工审阅边界。
- 低置信度报告不能强推荐。
- 模型配置不得硬编码。
- 测试不得真实联网、克隆大仓库或扣费。

### 7.4 前端验收

- `npm run build` 通过。
- `/report` 默认展示 synthesis/quality。
- `/report/full` 展示深度研究全文。
- `/report/data` 展示结构化数据入口。
- `/report/evidence` 展示证据。
- reader section 有“查看本章数据、结论与证据”入口。
- reader 默认不请求 evidence。
- data/evidence 视图才请求 evidence。

---

## 8. 推荐落地顺序

1. **Phase 1 后端节点**：先改 `paper_research.py`，让 PaperQA answer 和 web report 不丢。
2. **Phase 1 测试**：补 `test_paper_research_node.py`，守住 seed 结构。
3. **Phase 2 模型与服务**：新增 `research_synthesis.py` 模型和 service。
4. **Phase 2 接入 ReportService**：生成 report 前执行 synthesis 并写 seeds。
5. **Phase 3 polish 重构**：改 FinalReportPolisher 和 fallback。
6. **Phase 3 测试**：补禁词、fallback、深度报告结构测试。
7. **Phase 4 前端类型与 reader**：展示 synthesis/quality，保留 data/evidence 分层。
8. **Phase 5 E2E**：用 RAG 框架对比任务跑完整报告生成验收。

---

## 9. 开发完成后的自检清单

- [ ] `paperqa_answers` 写入 `paper_supplement.structured_data`。
- [ ] `web_report` 写入 `paper_supplement.structured_data`。
- [ ] 新增 `ResearchSynthesisService` 并有 fallback。
- [ ] 新增 `ResearchQuality` 并写入 `Report`。
- [ ] synthesis seeds 写入多个 section。
- [ ] `SectionPolisher` fallback 不返回 structured markdown。
- [ ] `FinalReportPolisher` 不再要求 13 个编号章节。
- [ ] 默认 `report.markdown` 不含证据附录和完整评分矩阵。
- [ ] 默认 `report.markdown` 不含内部禁词。
- [ ] 无 run_log 时不出现“复现成功”“实测通过”。
- [ ] data/evidence view 仍可查看完整结构化依据。
- [ ] 后端重点测试通过。
- [ ] 前端 `npm run build` 通过。

---

## 10. 一句话实现原则

本轮不是把原始数据写得更漂亮，而是在不牺牲证据边界的前提下，新增一个可测试、可降级、可追溯的研究综合层，让默认报告回答“这次研究说明了什么、为什么这样判断、还不能确定什么、下一步怎么验证”。
