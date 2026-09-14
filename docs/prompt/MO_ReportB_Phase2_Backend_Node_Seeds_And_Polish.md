# MO Report B Phase 2 — 节点章节种子接入与逐章/总体润色计划

> 目标：实现最终目标 B：每个执行节点在调研阶段写入对应章节种子；报告生成时读取 seeds + ReportContext，先逐章润色，再总体润色。默认大模型即可。保留原始结构化数据供前端“数据视图”选择性展示。

---

## 0. 执行约束

你在 MO 仓库根目录工作。请先确认 Phase 1 已完成：

- `apps/api/mo_api/models/report_seed.py`
- `ReportSectionSeedTable`
- `ReportSectionSeedRepository`
- `ReportSeedService`
- `ReportContext.report_seeds`

然后阅读：

- `apps/api/mo_api/workflows/nodes/repo_ingest.py`
- `apps/api/mo_api/workflows/nodes/code_understanding.py`
- `apps/api/mo_api/workflows/nodes/paper_research.py`
- `apps/api/mo_api/workflows/nodes/reproducibility.py`
- `apps/api/mo_api/workflows/nodes/comparison_builder.py`
- `apps/api/mo_api/workflows/nodes/report_writer.py`
- `apps/api/mo_api/services/report_service.py`
- `apps/api/mo_api/services/report_context.py`
- `apps/api/mo_api/services/report_evidence.py`
- `apps/api/mo_api/models/report.py`
- `apps/api/mo_api/models/evidence.py`
- `apps/api/mo_api/models/enums.py`

正式改代码前输出：

```text
I have checked MO context.
This phase implements node-level ReportSectionSeed and report polish pipeline.
I will keep claims/evidence/score/ranking controlled by structured data, not by the polish LLM.
I will keep GET /report read-only and preserve export/confirm/regenerate endpoints.
```

禁止：

- 不让润色 LLM 新增 claim。
- 不让润色 LLM 改 evidence_ids。
- 不让润色 LLM 改 comparison score、ranking、recommendation evidence。
- 不让润色 LLM 把 `model_inference` 写成 `fact`。
- 无 run log 时不得声称复现成功。
- 不改变工作流审批门控。
- 不改变前端。

---

## 1. 总体业务流程

目标流程：

```text
执行节点
  -> 写结构化数据 RepoCard / code_insights / PaperMaterial / ReproducibilityReport / ComparisonMatrix / EvidenceItem
  -> 同步写 ReportSectionSeed

ReportService.generate_async
  -> ReportContextService.build(task_id)
  -> 读取 report_seeds
  -> deterministic section builders 生成 structured sections
  -> merge seed narrative into SectionDraft
  -> SectionPolisher 逐章润色
  -> FinalReportPolisher 总体润色
  -> Report.sections 默认存人读版 markdown
  -> ReportSection.metadata.structured_markdown 保留数据版
  -> Report.markdown 默认存人读版完整报告
```

---

## 2. 节点写入 ReportSectionSeed

### 2.1 通用规范

所有节点写 seed 时必须遵守：

- seed 只基于本节点已知数据。
- `evidence_ids` 只引用本节点创建或确认存在的 evidence。
- `structured_data` 必须 JSON 可序列化。
- 写 seed 失败不能导致主流程失败；捕获异常并写 warning log。
- 不因 seed 写入失败改变任务状态。

建议每个节点加 helper：

```python
async def _write_seed_safely(...):
    try:
        with Session(db.get_engine()) as session:
            ReportSeedService(session).upsert_seed(...)
    except Exception as exc:
        logger.warning("report seed write failed for %s/%s: %s", task_id, section_key, exc)
```

### 2.2 repo_ingest 写 repo_overview seed

修改：

```text
apps/api/mo_api/workflows/nodes/repo_ingest.py
```

在成功处理所有 repo 后，也就是 `return result` 前写 seed。

新增 import：

```python
from ...services.report_seed_service import ReportSeedService
```

新增代码示例：

```python
try:
    with Session(db.get_engine()) as session:
        cards_for_seed = RepoCardRepository(session).list_by_task(task_id)
        if cards_for_seed:
            narrative_lines = [f"本次共摄取 {len(cards_for_seed)} 个仓库。"]
            for card in cards_for_seed:
                narrative_lines.append(
                    f"- {card.repo_name}: {card.summary[:180] if card.summary else '暂无摘要'}；"
                    f"主要语言 {card.primary_language or '未知'}；"
                    f"入口 {', '.join(card.entrypoints[:3]) or '未识别'}。"
                )
            ReportSeedService(session).upsert_seed(
                task_id=task_id,
                section_key="repo_overview",
                node=NODE_ID,
                narrative_seed="\n".join(narrative_lines),
                structured_data={
                    "repo_cards": [c.model_dump(mode="json") for c in cards_for_seed],
                    "ingested_repos": list(ingested_repos),
                    "errors": list(errors),
                },
                evidence_ids=all_evidence_ids,
                warnings=[e.get("msg", "") for e in errors if isinstance(e, dict)],
            )
except Exception as exc:
    logger.warning("repo_overview seed write failed: %s", exc)
```

### 2.3 code_understanding 写 technical_route seed

修改：

```text
apps/api/mo_api/workflows/nodes/code_understanding.py
```

在返回前写 `technical_route` seed。

新增 import：

```python
from sqlmodel import Session
from ...storage import db
from ...services.report_seed_service import ReportSeedService
```

新增代码示例：

```python
try:
    narrative_lines = ["代码结构分析识别了以下核心模块和执行路径："]
    if modules:
        narrative_lines.append("核心模块：" + ", ".join(str(m) for m in modules[:10]))
    if execution_path:
        narrative_lines.append(f"执行路径：{execution_path}")
    with Session(db.get_engine()) as session:
        ReportSeedService(session).upsert_seed(
            task_id=task_id,
            section_key="technical_route",
            node=NODE_ID,
            narrative_seed="\n".join(narrative_lines),
            structured_data={
                "core_modules": modules[:10],
                "execution_path": execution_path,
                "code_insights": code_insights,
                "primary_repo": primary_repo,
            },
            evidence_ids=evidence_ids,
            warnings=[] if primary_repo != "unknown" else ["仓库归因不完整"],
        )
except Exception as exc:
    logger.warning("technical_route seed write failed: %s", exc)
```

### 2.4 paper_research 写 paper_supplement seed

修改：

```text
apps/api/mo_api/workflows/nodes/paper_research.py
```

在返回前写 `paper_supplement` seed。

代码示例：

```python
try:
    official = [m for m in materials if m.material_type.value in {"official_repo_paper", "official_doc"}]
    pending = [m for m in materials if not m.relationship_clear]
    narrative_lines = [f"本次资料调研收集 {len(materials)} 项资料。"]
    if official:
        narrative_lines.append(f"其中 {len(official)} 项被识别为官方论文或官方文档。")
    if pending:
        narrative_lines.append(f"有 {len(pending)} 项资料与仓库关系尚不明确，需要后续确认。")
    with Session(db.get_engine()) as session:
        ReportSeedService(session).upsert_seed(
            task_id=task_id,
            section_key="paper_supplement",
            node=NODE_ID,
            narrative_seed="\n".join(narrative_lines),
            structured_data={"materials": [m.model_dump(mode="json") for m in materials]},
            evidence_ids=evidence_ids,
            warnings=["存在资料关系不明项"] if pending else [],
        )
except Exception as exc:
    logger.warning("paper_supplement seed write failed: %s", exc)
```

### 2.5 reproducibility 写 reproducibility seed

修改：

```text
apps/api/mo_api/workflows/nodes/reproducibility.py
```

在 `ReproducibilityRepository(session).upsert_by_task(report)` 后写 seed。

代码示例：

```python
try:
    narrative_lines = [
        "本次复现性分析为静态复现评估，不代表实际运行成功。",
        f"共评估 {len(scores)} 个仓库。",
    ]
    for score in scores:
        narrative_lines.append(
            f"- {score.repo_name}: 综合得分 {score.overall_score:.2f}；"
            f"主要缺口：{', '.join(score.missing_info[:3]) or '暂未发现明显缺口'}。"
        )
    with Session(db.get_engine()) as session:
        ReportSeedService(session).upsert_seed(
            task_id=task_id,
            section_key="reproducibility",
            node=NODE_ID,
            narrative_seed="\n".join(narrative_lines),
            structured_data=report.model_dump(mode="json"),
            evidence_ids=all_evidence_ids,
            warnings=list(dict.fromkeys(m for s in scores for m in s.missing_info))[:10],
        )
except Exception as exc:
    logger.warning("reproducibility seed write failed: %s", exc)
```

### 2.6 comparison_builder 写 comparison_matrix 和 recommendation seeds

修改：

```text
apps/api/mo_api/workflows/nodes/comparison_builder.py
```

在 `ComparisonRepository(session).upsert_by_task(matrix)` 后写两个 seeds。

代码示例：

```python
try:
    top = rankings[0] if rankings else None
    compare_seed = [f"本次对比覆盖 {len(repo_cards)} 个仓库，使用 {len(COMPARISON_DIMENSIONS)} 个维度。"]
    if top:
        compare_seed.append(f"当前权重下排名第一的是 {top.repo_name}，加权总分 {top.weighted_total:.2f}。")
    if limitations:
        compare_seed.append(f"该对比存在 {len(limitations)} 项局限，需要用户结合场景确认。")

    rec_seed = matrix.recommendation or "推荐结论尚不充分。"
    with Session(db.get_engine()) as session:
        seed_service = ReportSeedService(session)
        seed_service.upsert_seed(
            task_id=task_id,
            section_key="comparison_matrix",
            node=NODE_ID,
            narrative_seed="\n".join(compare_seed),
            structured_data=matrix.model_dump(mode="json"),
            evidence_ids=all_evidence_ids,
            warnings=limitations,
        )
        seed_service.upsert_seed(
            task_id=task_id,
            section_key="recommendation",
            node=NODE_ID,
            narrative_seed=rec_seed,
            structured_data={
                "recommendation": matrix.recommendation,
                "rankings": [r.model_dump(mode="json") for r in rankings],
                "limitations": limitations,
            },
            evidence_ids=rec_evidence,
            warnings=limitations,
        )
except Exception as exc:
    logger.warning("comparison/recommendation seed write failed: %s", exc)
```

### 2.7 report_writer 写 execution_summary / next_steps seed

修改：

```text
apps/api/mo_api/workflows/nodes/report_writer.py
```

当前它只发布 running 事件。可以轻量写一个 seed，不生成最终 report。

代码示例：

```python
from datetime import datetime, timezone
from sqlmodel import Session
from ...storage import db
from ...storage.repositories import EventRepository
from ...services.report_seed_service import ReportSeedService

...

try:
    with Session(db.get_engine()) as session:
        events = EventRepository(session).list_since(task_id, 0)
        completed = [e.node for e in events if e.status is NodeStatus.COMPLETED]
        failed = [e.node for e in events if e.status is NodeStatus.FAILED]
        ReportSeedService(session).upsert_seed(
            task_id=task_id,
            section_key="execution_summary",
            node=NODE_ID,
            narrative_seed=(
                f"执行流程已进入报告撰写阶段。已完成节点：{', '.join(completed[:10]) or '暂无'}。"
                f"失败节点：{', '.join(failed) or '无'}。"
            ),
            structured_data={
                "completed_nodes": completed,
                "failed_nodes": failed,
                "event_count": len(events),
            },
            evidence_ids=list(dict.fromkeys(eid for e in events for eid in (e.evidence_ids or []))),
            warnings=[f"失败节点：{n}" for n in failed],
        )
except Exception as exc:
    logger.warning("execution_summary seed write failed: %s", exc)
```

---

## 3. 新增报告润色服务

新增文件：

```text
apps/api/mo_api/services/report_polish.py
```

### 3.1 模型

```python
from __future__ import annotations

import json
import logging
import re
from pydantic import BaseModel, Field

from ..adapters.model_gateway.gateway import ModelGateway
from ..models.evidence import ReportClaim
from ..models.report import ReportSection

logger = logging.getLogger("mo_api.report_polish")


class SectionDraft(BaseModel):
    key: str
    title: str
    structured_markdown: str
    seed_narratives: list[str] = Field(default_factory=list)
    claims: list[ReportClaim] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    metadata: dict[str, object] = Field(default_factory=dict)
    is_pending: bool = False
    summary: str | None = None


class PolishedSection(BaseModel):
    key: str
    title: str
    reader_markdown: str
    summary: str | None = None
    polish_status: str = "polished"  # polished / fallback / failed
    warnings: list[str] = Field(default_factory=list)
```

### 3.2 JSON 解析工具

```python
def parse_jsonish(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        logger.debug("report polish JSON parse failed: %s", text[:200])
    return {}
```

### 3.3 SectionPolisher

```python
class SectionPolisher:
    def __init__(self, gateway: ModelGateway) -> None:
        self.gateway = gateway

    async def polish(self, draft: SectionDraft, *, output_language: str) -> PolishedSection:
        profile = self.gateway.select(need_reasoning=True, long_context=True)
        prompt = build_section_polish_prompt(draft, output_language=output_language)
        try:
            raw = await self.gateway.complete(
                profile,
                [{"role": "user", "content": prompt}],
                max_tokens=1800,
            )
            data = parse_jsonish(raw)
            reader = str(data.get("reader_markdown") or "").strip()
            summary = data.get("summary")
            warnings = list(data.get("warnings") or [])
            if not reader:
                return self._fallback(draft, "empty polish result")
            return PolishedSection(
                key=draft.key,
                title=draft.title,
                reader_markdown=reader,
                summary=str(summary)[:500] if summary else draft.summary,
                warnings=warnings,
                polish_status="polished",
            )
        except Exception as exc:
            logger.warning("section polish failed for %s: %s", draft.key, exc)
            return self._fallback(draft, str(exc)[:200])

    def _fallback(self, draft: SectionDraft, reason: str) -> PolishedSection:
        return PolishedSection(
            key=draft.key,
            title=draft.title,
            reader_markdown=draft.structured_markdown,
            summary=draft.summary,
            polish_status="fallback",
            warnings=[f"section polish fallback: {reason}"],
        )
```

### 3.4 FinalReportPolisher

```python
class FinalReportPolisher:
    def __init__(self, gateway: ModelGateway) -> None:
        self.gateway = gateway

    async def polish_report(
        self,
        *,
        executive_summary: str | None,
        sections: list[ReportSection],
        pending_warnings: list[str],
        output_language: str,
        fallback_markdown: str,
    ) -> str:
        profile = self.gateway.select(need_reasoning=True, long_context=True)
        prompt = build_final_report_polish_prompt(
            executive_summary=executive_summary,
            sections=sections,
            pending_warnings=pending_warnings,
            output_language=output_language,
        )
        try:
            text = await self.gateway.complete(
                profile,
                [{"role": "user", "content": prompt}],
                max_tokens=6000,
            )
            return text.strip() or fallback_markdown
        except Exception as exc:
            logger.warning("final report polish failed: %s", exc)
            return fallback_markdown
```

### 3.5 Prompt：逐章润色

```python
def build_section_polish_prompt(draft: SectionDraft, *, output_language: str) -> str:
    lang_instruction = "请用中文。" if output_language == "zh" else "Use English."
    claims = [c.model_dump(mode="json") for c in draft.claims]
    return f"""
你是 MO 报告章节编辑器。{lang_instruction}

你只能润色表达，不能新增事实。

硬性规则：
1. 不得新增 structured_markdown 或 seed_narratives 中没有的信息。
2. 不得改变任何仓库名、分数、排名、风险、证据状态。
3. 不得删除 pending / weak / missing / requires_user_review 的含义。
4. 不得把 model_inference 写成 fact。
5. 无 run_log 时不得声称复现成功。
6. 不要输出 raw evidence id；如果输入中有 E01/E02 形式，可以保留。
7. 不要生成新的 claim。
8. 输出 JSON，不要输出 Markdown fence。

section_key: {draft.key}
title: {draft.title}
is_pending: {draft.is_pending}

seed_narratives:
{chr(10).join('- ' + s[:1000] for s in draft.seed_narratives) or '（无）'}

structured_markdown:
{draft.structured_markdown[:8000]}

claims_json:
{json.dumps(claims, ensure_ascii=False)[:4000]}

输出格式：
{{
  "summary": "本节 1-2 句摘要",
  "reader_markdown": "润色后的 Markdown",
  "warnings": []
}}
""".strip()
```

### 3.6 Prompt：总体润色

```python
def build_final_report_polish_prompt(
    *,
    executive_summary: str | None,
    sections: list[ReportSection],
    pending_warnings: list[str],
    output_language: str,
) -> str:
    lang_instruction = "请用中文。" if output_language == "zh" else "Use English."
    section_text = "\n\n".join(
        f"## {s.title}\n{s.markdown[:5000]}" for s in sections
    )
    return f"""
你是 MO 最终报告编辑器。{lang_instruction}

你会收到已经完成事实校验和证据标注的章节文本。你只能做总编：优化摘要、改善章节衔接、合并重复表达、统一语气。

硬性规则：
1. 不得新增事实。
2. 不得删除 pending/warning/requires_user_review。
3. 不得改变仓库排名、分数、证据标签、复现边界。
4. 不得删除证据引用。
5. 不得把待确认结论写成确定结论。
6. 无 run_log 时不得声称复现成功。
7. 保留章节标题。
8. 输出完整 Markdown，不要输出 JSON。

executive_summary:
{executive_summary or ''}

pending_warnings:
{chr(10).join('- ' + w for w in pending_warnings) or '（无）'}

sections:
{section_text}
""".strip()
```

---

## 4. 修改 ReportService 生成流程

修改：

```text
apps/api/mo_api/services/report_service.py
```

### 4.1 新增 imports

```python
from .report_polish import SectionDraft, SectionPolisher, FinalReportPolisher
```

### 4.2 先保持原 section builder

不要立刻大拆 `ReportService`。在现有 `section_map` 构建完成后、`sections.append(...)` 之前或之后接入 drafts。

推荐做法：先让现有 builder 产出结构化 section，再转 draft。

新增 helper：

```python
def _seeds_by_section(self, context: ReportContext) -> dict[str, list]:
    grouped: dict[str, list] = {}
    for seed in context.report_seeds:
        grouped.setdefault(seed.section_key, []).append(seed)
    return grouped


def _section_to_draft(
    self,
    section: ReportSection,
    *,
    seeds: list,
) -> SectionDraft:
    seed_narratives = [s.narrative_seed for s in seeds if s.narrative_seed]
    seed_structured = [s.structured_data for s in seeds if s.structured_data]
    seed_warnings = [w for s in seeds for w in s.warnings]
    metadata = dict(section.metadata or {})
    metadata["seed_structured_data"] = seed_structured
    metadata["seed_warnings"] = seed_warnings
    metadata["seed_nodes"] = [s.node for s in seeds]
    return SectionDraft(
        key=section.key,
        title=section.title,
        structured_markdown=section.markdown,
        seed_narratives=seed_narratives,
        claims=section.claims,
        evidence_ids=list(section.evidence_ids or []),
        metadata=metadata,
        is_pending=section.is_pending,
        summary=section.summary,
    )
```

### 4.3 逐章润色并保留数据版

在 `generate_async` 中替换最终 `sections` 构造部分。示例：

```python
raw_sections: list[ReportSection] = []
for key in REPORT_SECTION_KEYS:
    raw_sections.append(section_map[key])

seeds_by_section = self._seeds_by_section(context)
section_polisher = SectionPolisher(self._ensure_gateway())
polished_sections: list[ReportSection] = []
polish_warnings: list[str] = []

for raw_section in raw_sections:
    draft = self._section_to_draft(
        raw_section,
        seeds=seeds_by_section.get(raw_section.key, []),
    )
    polished = await section_polisher.polish(
        draft,
        output_language=task.output_language.value,
    )
    polish_warnings.extend(polished.warnings)
    metadata = dict(draft.metadata or {})
    metadata["structured_markdown"] = draft.structured_markdown
    metadata["seed_narratives"] = draft.seed_narratives
    metadata["polish_status"] = polished.polish_status
    metadata["polish_warnings"] = polished.warnings
    polished_sections.append(
        ReportSection(
            key=draft.key,
            title=draft.title,
            markdown=polished.reader_markdown,
            claims=draft.claims,
            is_pending=draft.is_pending,
            summary=polished.summary,
            evidence_ids=draft.evidence_ids,
            metadata=metadata,
        )
    )

sections = polished_sections
pending_warnings.extend(polish_warnings)
```

### 4.4 总体润色

现有 `markdown = self._assemble_markdown_v2(...)` 可以作为 fallback。

改成：

```python
fallback_markdown = self._assemble_markdown_v2(
    sections,
    executive_summary=executive_summary,
    pending_warnings=list(dict.fromkeys(pending_warnings)),
)
markdown = await FinalReportPolisher(self._ensure_gateway()).polish_report(
    executive_summary=executive_summary,
    sections=sections,
    pending_warnings=list(dict.fromkeys(pending_warnings)),
    output_language=task.output_language.value,
    fallback_markdown=fallback_markdown,
)
```

### 4.5 注意顺序

当前代码先构建 `executive_summary / key_findings / scenario_recs / appendix_groups`，再 assemble markdown。改造后建议：

1. 构建 raw sections。
2. 逐章 polish 得到 `sections`。
3. 用 polished `sections` 构建 `key_findings`。
4. 构建 `executive_summary / scenario_recs / appendix_groups`。
5. fallback assemble。
6. final polish。
7. 存 `Report`。

---

## 5. 数据事实层保留规范

`ReportSection.markdown` 默认是人读版。

原始数据保存在：

```python
ReportSection.metadata = {
    "structured_markdown": "原 section builder 输出",
    "seed_narratives": [...],
    "seed_structured_data": [...],
    "seed_nodes": [...],
    "polish_status": "polished|fallback|failed",
    "polish_warnings": [...],
}
```

如果想更显式，可以同时修改 `models/report.py`：

```python
class ReportSection(BaseModel):
    ...
    structured_markdown: str | None = None
    polish_status: str = "not_polished"
```

但为了最小破坏，本阶段优先使用现有 `metadata`。Phase 3 前端可以从 `metadata.structured_markdown` 读取数据视图。

---

## 6. 测试计划

### 6.1 新增单元测试

新增：

```text
apps/api/mo_api/tests/unit/test_report_polish.py
apps/api/mo_api/tests/unit/test_report_with_seeds.py
```

测试点：

1. `SectionPolisher` 成功解析 JSON。
2. `SectionPolisher` LLM 失败 fallback 到 `structured_markdown`。
3. `FinalReportPolisher` 失败 fallback 到 fallback markdown。
4. `ReportService.generate_async` 生成的每个 section metadata 包含 `structured_markdown`。
5. 有 seed 时 metadata 包含 `seed_narratives / seed_nodes`。
6. LLM 润色不改变 claim 数量和 evidence_ids。
7. 仍然保留 13 个 section key 顺序。
8. 无 run_log 时 reproducibility 章节或 markdown 不得出现“复现成功”。

示例：

```python
@pytest.mark.asyncio
async def test_report_sections_preserve_structured_markdown(engine):
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_reportable_task(session, task_id)
        ReportSectionSeedRepository(session).upsert(
            ReportSectionSeed(
                id=uuid.uuid4().hex,
                task_id=task_id,
                section_key="repo_overview",
                node="repo_ingest",
                title="仓库概览",
                narrative_seed="这是节点阶段生成的仓库概览种子。",
                structured_data={"repo_count": 1},
                evidence_ids=[],
                warnings=[],
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
        )

    fake_gateway = MagicMock()
    fake_gateway.select.return_value = MagicMock()
    fake_gateway.complete = AsyncMock(return_value='{"summary":"摘要","reader_markdown":"润色后的正文","warnings":[]}')

    with Session(engine) as session:
        report = await ReportService(session, gateway=fake_gateway).generate_async(task_id)

    section = next(s for s in report.sections if s.key == "repo_overview")
    assert section.markdown == "润色后的正文"
    assert "structured_markdown" in section.metadata
    assert section.metadata["seed_narratives"]
```

### 6.2 节点 seed 测试

现有执行图集成测试较重。可以先给每个节点写低成本单元测试较难，因为节点依赖 context。最低要求是在集成测试中检查执行后 seeds 存在。

修改：

```text
apps/api/mo_api/tests/integration/test_report_generation.py
```

在 `_run_full_execute` 之后增加断言：

```python
from mo_api.storage.repositories import ReportSectionSeedRepository

with Session(engine) as session:
    seeds = ReportSectionSeedRepository(session).list_by_task(created_task_id)
assert any(s.section_key == "repo_overview" for s in seeds)
assert any(s.section_key == "technical_route" for s in seeds)
```

考虑到某些节点可能因权限/仓库数量被跳过，断言应保守：至少有一个 seed；完整 e2e fixture 可再断言多个。

### 6.3 回归命令

```bash
cd apps/api
pytest mo_api/tests/unit/test_report_polish.py -q
pytest mo_api/tests/unit/test_report_with_seeds.py -q
pytest mo_api/tests/unit/test_report_service.py -q
pytest mo_api/tests/integration/test_report_generation.py -q
```

---

## 7. 验收标准

- 执行节点能写入 ReportSectionSeed，失败不影响主流程。
- ReportService 能读取 seeds。
- 每章默认 markdown 是润色后的人读版。
- 每章原始结构化内容保留在 `metadata.structured_markdown`。
- seed 原始结构化数据保留在 `metadata.seed_structured_data`。
- claims / evidence_ids 不由润色 LLM 改写。
- Report 仍有 13 个固定章节。
- GET /report 仍只读。
- export 仍能导出 Markdown。
- 无 run_log 时不声称复现成功。
- 推荐类 claim 仍 `requires_user_review=True` 或 pending。

---

## 8. 本阶段最终回复格式

最终回复包含：

1. 哪些节点接入了 seed 写入。
2. 新增了哪些润色服务。
3. ReportService 生成流程如何变化。
4. 原始数据如何保留。
5. 测试命令与结果。
6. 已知风险与下一阶段前端数据视图待办。
