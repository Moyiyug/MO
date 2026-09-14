# MO 深度研究报告能力升级 PRD

> 文档目的：将当前“证据/结构化数据拼接型报告”升级为“类似 GPT 深度研究的解释性报告”。
>
> 当前重点不是继续美化 Markdown，而是让 PaperQA、联网研究、仓库理解、对比矩阵和复现评估共同产出“研究观点”，并将默认阅读报告与数据依据视图彻底分层。

---

## 1. 背景

MO 当前已经具备多项研究能力：仓库摄取、RepoCard、代码理解、PaperQA、联网调研、对比矩阵、静态复现评估、章节种子、章节润色、全文润色和前端 reader/data/evidence 分视图。

但生成的最终报告仍然经常不像人类读的研究报告，主要表现为：

- 默认正文仍然像系统执行日志或数据表。
- PaperQA 产生的综合回答没有有效进入最终叙事。
- 报告经常罗列证据、字段、评分、入口文件、依赖和内部 fallback 信息。
- “为什么得出这个判断”不足，缺少 GPT 式深度研究常见的解释链。
- 前端虽然已有数据视图，但后端默认全文仍可能把结构化材料拼回阅读报告。

因此本 PRD 的目标是：将 MO 报告能力从“证据索引型报告”升级为“深度研究型报告”。

---

## 2. 当前问题诊断

### 2.1 PaperQA 被当成证据摘录器，而不是研究员

现有 PaperQA 适配器可以返回两类结果：

- `answer.answer`：PaperQA 对问题的综合回答。
- `answer.contexts`：支撑回答的上下文片段。

当前 `paper_research` 节点主要使用 `contexts` 创建 EvidenceItem，却没有充分使用 `answer.answer` 作为解释性研究结论。

结果是：PaperQA 即使完成了“回答”，最终报告也只拿到碎片证据，缺少综合解释。

### 2.2 paper_research 写入的 ReportSectionSeed 信息太弱

当前 `paper_supplement` seed 更偏统计摘要，例如：

- 本次资料调研收集 N 项资料。
- 其中 N 项被识别为官方论文或官方文档。
- 有 N 项资料关系不明。

这类 seed 对审计有用，但不足以支撑深度研究报告。

需要升级为：

- 这些资料共同说明了什么。
- 哪些观点支持对仓库定位的判断。
- 哪些观点支持或削弱推荐结论。
- 哪些地方仍然不能下结论。

### 2.3 section polisher 不是研究综合器

当前 `SectionPolisher` 的定位是表达编辑器：只能润色表达，不能新增事实。

这点是对的，但它不应该承担“从碎片材料中提炼研究观点”的职责。否则它会在安全规则约束下只能改写数据清单，无法生成深度研究感。

需要新增独立的研究综合层：`ResearchSynthesisService`。

### 2.4 默认阅读报告仍然受 13 章结构约束

系统内部保留 13 个章节是合理的，但默认阅读报告不一定应该按 13 章展示。

GPT 式深度研究报告更常见的结构是：

1. 结论先行。
2. 为什么是这个判断。
3. 候选方案如何理解。
4. 关键权衡。
5. 不确定性。
6. 下一步验证路线。

数据结构可以保留 13 章；默认阅读报告应转为研究叙事结构。

---

## 3. 产品目标

### 3.1 核心目标

让 MO 生成的默认报告像一份真正的研究分析报告，而不是系统执行记录。

用户打开默认报告时，应先看到：

- 本次研究的核心判断。
- 为什么得出这个判断。
- 各候选仓库/方案的定位解释。
- 不同场景下的取舍。
- 哪些结论可靠，哪些仍需确认。
- 下一步应该如何验证。

### 3.2 体验目标

默认阅读报告应满足：

- 先给答案，再给理由。
- 少展示内部数据字段。
- 少展示证据编号和 raw evidence。
- 不出现 `RepoCard保守估算`、`model_inference`、`source_uri`、`static_reproducibility_assessment` 等内部术语。
- 不把评分矩阵、入口文件、依赖列表、证据附录作为正文主体。
- 对静态评估和待确认内容保持明确边界。

### 3.3 数据透明目标

完整证据和结构化依据不删除，而是进入可选视图：

- `/report/data`
- `/report/evidence`
- `/report/sections/:sectionKey/data`

用户需要追溯时可以查看；默认阅读时不被打断。

---

## 4. 用户画像与使用场景

### 4.1 目标用户

1. 想快速理解多个开源仓库差异的研究者。
2. 想做技术选型的工程负责人。
3. 想复现论文或框架能力的开发者。
4. 需要将调研过程和证据留档的团队成员。

### 4.2 核心场景

#### 场景 A：快速理解选型结论

用户输入多个仓库和调研目标后，希望直接知道：

- 哪个更适合当前目标。
- 为什么。
- 结论是否可靠。
- 下一步该验证什么。

#### 场景 B：深入理解方案差异

用户希望看到每个候选方案的解释性定位，而不是字段列表。

例如：

- LangChain 更偏通用 LLM 应用编排。
- LlamaIndex 更偏数据索引和知识库构建。
- Haystack 更偏工程化 RAG pipeline。

#### 场景 C：证据追溯与审计

用户不满足于默认结论，希望查看：

- PaperQA 原始回答。
- Web research 报告。
- RepoCard 字段。
- 对比矩阵。
- 复现分数。
- EvidenceItem。

这些进入数据视图，而非默认阅读正文。

---

## 5. 非目标

本阶段不追求：

- 真实执行复现测试的自动化全覆盖。
- 自动完成最终技术选型审批。
- 让 LLM 可以新增未经证据支持的事实。
- 用默认报告替代证据视图。
- 大规模重写前端视觉系统。

---

## 6. 产品方案概览

新增“研究综合层”，并调整报告生成链路。

### 6.1 当前链路

```text
PaperQA / Web / RepoCard / Comparison / Reproducibility
        ↓
EvidenceItem / PaperMaterial / Matrix / Score
        ↓
ReportSection builder
        ↓
SectionPolisher
        ↓
FinalReportPolisher
        ↓
Report
```

### 6.2 目标链路

```text
PaperQA / Web / RepoCard / Comparison / Reproducibility
        ↓
EvidenceItem / PaperMaterial / PaperQAAnswer / WebReport
        ↓
ResearchSynthesisService
        ↓
ReportSectionSeed（解释性研究观点）
        ↓
SectionPolisher（章节人话化）
        ↓
FinalReportPolisher（结论先行的深度研究报告）
        ↓
Reader Report + Data View + Evidence View
```

---

## 7. 功能需求

## F1. PaperQA 综合回答进入报告种子

### 7.1 需求说明

`paper_research` 节点必须保存 PaperQA 的综合回答，而不只是 contexts。

当前 PaperQA 可能返回：

- `answer.answer`
- `answer.contexts`

新逻辑要求：

- `answer.answer` 进入 `ReportSectionSeed.narrative_seed`。
- `answer.contexts` 继续创建 EvidenceItem。
- `answer.answer` 与 context evidence 建立关联。
- PaperQA 问题、回答、上下文证据 ID 存入 `structured_data.paperqa_answers`。

### 7.2 目标输出

`paper_supplement` seed 不应再只是统计项，而应包含：

- PaperQA 对研究目标的综合解释。
- 支撑该解释的 context evidence IDs。
- 资料关系是否明确。
- 待核实点。

### 7.3 验收标准

- 当 PaperQA 返回非空 `answer.answer` 时，`report_section_seeds` 中 `paper_supplement` 的 `narrative_seed` 必须包含该回答的摘要或主体内容。
- 数据视图中可以看到 `paperqa_answers`。
- 默认阅读报告可以基于 PaperQA 回答解释“资料说明了什么”。

---

## F2. PaperQA 多问题查询

### 7.4 需求说明

不要只向 PaperQA 提一个宽泛问题。应围绕深度研究报告拆成多个问题。

建议问题集：

1. 围绕研究目标，这些资料给出的核心结论是什么？
2. 这些资料如何解释候选仓库的架构设计、核心抽象和适用边界？
3. 这些资料指出了哪些工程成熟度、复现性、维护风险或使用限制？
4. 如果要做多方案选型，这些资料支持哪些判断，哪些判断仍不充分？

### 7.5 处理逻辑

对每个问题：

- 调用 `ctx.paper_adapter.query_papers()`。
- 保存 `answer.answer`。
- 保存 contexts 为 evidence。
- 建立 answer 与 evidence 的关联。

### 7.6 验收标准

- `paperqa_answers` 至少包含 question、answer、context_evidence_ids。
- 任一 PaperQA 查询失败时不阻塞整个节点。
- 至少有一个成功回答时，报告应体现解释性资料结论。

---

## F3. GPTResearcher 报告进入研究综合

### 7.7 需求说明

联网调研产生的 `web_result.report` 不能只作为一条 evidence；它也应作为解释性研究材料进入 seed。

### 7.8 目标输出

`paper_supplement` seed 的 structured_data 应包含：

```json
{
  "web_report": "...",
  "web_sources": [...]
}
```

`narrative_seed` 应包含 web report 的压缩摘要，供后续 ResearchSynthesis 使用。

### 7.9 验收标准

- 当 allow_web_search=true 且 web_result.report 非空时，研究综合层可读取该 report。
- 默认阅读报告不直接粘贴长 web report，而是吸收其观点。
- Web sources 保留在数据/证据视图。

---

## F4. 新增 ResearchSynthesisService

### 7.10 需求说明

新增一个独立服务，将分散材料综合成研究观点。

该服务不是证据创建器，也不是最终润色器，而是“研究分析器”。

输入包括：

- task goal
- repo_cards
- paperqa_answers
- web_report
- comparison matrix
- reproducibility report
- existing report seeds
- evidence digest

输出包括：

- thesis：全文核心判断。
- key_insights：关键洞察。
- repo_interpretations：每个仓库的解释性定位。
- tradeoffs：场景权衡。
- uncertainty：不确定性。
- next_questions：下一步验证问题。

### 7.11 建议数据模型

```python
class ResearchSynthesis(BaseModel):
    thesis: str
    key_insights: list[str] = Field(default_factory=list)
    repo_interpretations: dict[str, str] = Field(default_factory=dict)
    tradeoffs: list[str] = Field(default_factory=list)
    uncertainty: list[str] = Field(default_factory=list)
    next_questions: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
```

### 7.12 安全规则

ResearchSynthesisService 必须遵守：

- 不能新增材料中没有的事实。
- 不能把静态复现写成实测复现。
- 不能把待确认内容写成确定结论。
- 不能把模型推断写成事实。
- 必须保留不确定性。
- 必须输出结构化 JSON，便于后续测试。

### 7.13 写入位置

ResearchSynthesisService 的输出应写入多个 section seed：

- `task_background`：研究问题的解释性重述。
- `paper_supplement`：资料说明了什么。
- `repo_overview`：每个仓库的解释性定位。
- `comparison_matrix`：关键差异和结论理由。
- `recommendation`：场景权衡和推荐边界。
- `next_steps`：下一步验证问题。

### 7.14 验收标准

- 默认报告中出现“核心判断 / 为什么 / 权衡 / 不确定性 / 下一步”。
- `ResearchSynthesis` 可被单元测试验证 JSON schema。
- 当 ResearchSynthesis 失败时，不影响原报告生成，但默认报告应显示安全降级摘要。

---

## F5. 默认阅读报告改为深度研究叙事结构

### 7.15 需求说明

默认 `report.markdown` 不应再强制等于 13 章系统结构。

推荐默认结构：

```markdown
# MO 深度调研报告

## 结论先行
...

## 为什么是这个判断
...

## 候选方案如何理解
...

## 关键权衡
...

## 不确定性与边界
...

## 下一步验证路线
...
```

13 个内部章节继续保留在 `report.sections`，供章节页和数据视图使用。

### 7.16 处理逻辑

`FinalReportPolisher` 输入不再要求完整 13 个章节。

它应接收：

- research_synthesis
- reader sections
- pending warnings
- selected high-value section summaries

它不应该强制校验 `## 1.` 到 `## 13.`。

### 7.17 新的合法报告校验

将旧规则：

```text
至少 13 个编号章节
```

替换为：

```text
必须包含标题
必须包含结论/判断
必须包含不确定性/边界
必须包含下一步
长度不能过短
不能出现内部禁词
```

### 7.18 内部禁词建议

默认阅读报告不应出现：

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

### 7.19 验收标准

- 默认全文不展示证据附录。
- 默认全文不展示完整评分矩阵。
- 默认全文不展示 raw rationale。
- 默认全文看起来像研究报告，而不是执行日志。
- 数据视图仍可查看所有原始依据。

---

## F6. 默认报告与数据视图彻底分层

### 7.20 需求说明

阅读报告和数据依据必须有清晰边界。

默认 reader 展示：

- 研究结论。
- 解释链。
- 场景建议。
- 关键不确定性。
- 下一步路线。

数据视图展示：

- 结构化 markdown。
- score matrix。
- evidence IDs。
- source_uri。
- raw rationale。
- seed structured data。
- PaperQA contexts。
- web sources。

### 7.21 前端现有基础

前端已具备：

- reader summary
- reader full
- reader section
- data overview
- data section
- evidence view

本阶段主要要求后端输出更清晰，前端做小幅调整。

### 7.22 前端需求

- 默认 `/report` 显示研究报告入口和核心结论。
- `/report/full` 显示深度研究叙事版全文。
- `/report/data` 展示所有 section 的数据视图入口。
- `/report/evidence` 展示证据附录。
- `/report/sections/:sectionKey/data` 展示单章结构化依据。

### 7.23 验收标准

- 用户不主动进入 data/evidence 时，不看到证据大表和 raw evidence。
- 每个 reader section 都有“查看本章数据、结论与证据”的入口。
- data/evidence 视图不影响默认阅读流。

---

## F7. 安全降级策略

### 7.24 问题

当前章节润色失败时，如果直接返回 structured markdown，会把系统数据再次暴露到默认正文。

### 7.25 需求说明

任何 reader 生成失败时，都不能把结构化草稿原样返回给默认阅读报告。

### 7.26 降级文案

章节级失败：

```text
本节阅读版生成失败。为避免将结构化数据误展示为正文，系统暂不展示自动整理后的段落。请切换到数据视图查看本节原始依据、结论和证据。
```

全文级失败：

```text
本次深度研究报告的全文整理失败。系统已保留各章节阅读版和数据依据，请按章节查看或进入数据视图。
```

### 7.27 验收标准

- SectionPolisher fallback 不返回 structured markdown。
- FinalReportPolisher fallback 不拼接结构化全文。
- fallback 状态清晰显示在 data view。

---

## F8. 研究质量评分与提示

### 7.28 需求说明

报告应向用户说明当前研究的可信度状态。

建议新增：

- research_depth：`shallow | medium | deep`
- confidence_level：`low | medium | high`
- limitations：限制列表
- evidence_coverage：证据覆盖程度

### 7.29 判定参考

高质量报告通常满足：

- 有 PaperQA answer。
- 有 web report 或官方文档。
- 有至少 2 个仓库的 RepoCard。
- 有 comparison matrix。
- 有 reproducibility report。
- 没有大量 missing/weak evidence。

低质量报告应明确提示：

- 资料不足。
- 仓库抓取不完整。
- 没有实际 run log。
- PaperQA 未能读取有效文档。

### 7.30 验收标准

- 默认报告包含“不确定性与边界”。
- 低置信度时不输出强推荐。
- 没有 run log 时不得出现“复现成功”“实测通过”。

---

## 8. 推荐开发阶段

## Phase 1：PaperQA 解释性内容接入

### 范围

- 保存 `answer.answer`。
- 多问题 PaperQA 查询。
- `paperqa_answers` 进入 seed structured_data。
- web_report 进入 seed structured_data。
- `paper_supplement` seed 从统计型升级为解释型。

### 交付物

- 修改 `paper_research`。
- 增加单元测试。
- 使用 mock PaperQA 验证 answer 被写入 seed。

### 验收

- PaperQA answer 不再丢失。
- 报告资料章节可以解释“资料说明了什么”。

---

## Phase 2：ResearchSynthesisService

### 范围

- 新增 `research_synthesis.py`。
- 定义 ResearchSynthesis 模型。
- 聚合 PaperQA / Web / RepoCard / Comparison / Reproducibility。
- 输出 thesis、insights、repo interpretations、tradeoffs、uncertainty、next questions。
- 写入多个 ReportSectionSeed。

### 交付物

- 新服务。
- 单元测试。
- prompt 测试。
- fallback 测试。

### 验收

- 默认报告出现解释性观点。
- 不再只是材料罗列。
- ResearchSynthesis 失败不阻塞报告生成。

---

## Phase 3：Reader Report 重构

### 范围

- FinalReportPolisher 改为深度研究叙事结构。
- 不再要求 13 个编号章节。
- 默认 report.markdown 不包含 evidence_references。
- reader prompt 允许隐藏证据编号、矩阵和 raw rationale。
- fallback 不暴露 structured markdown。

### 交付物

- 修改 `report_polish.py`。
- 修改 `report_service.py`。
- 修改 reader report 校验函数。
- 添加内部禁词测试。

### 验收

- 默认报告是结论先行。
- 证据附录只在 evidence view。
- 数据矩阵只在 data view。
- 报告不出现内部术语。

---

## 9. 业务验收标准

### 9.1 阅读体验验收

用户阅读默认报告后，应能在 1 分钟内回答：

- 本次研究的结论是什么？
- 为什么是这个结论？
- 哪个方案适合哪个场景？
- 结论有什么限制？
- 下一步该验证什么？

### 9.2 内容质量验收

默认报告必须满足：

- 有清晰 thesis。
- 有解释性推理链。
- 有多方案对比。
- 有不确定性。
- 有下一步验证。
- 不直接罗列证据表。
- 不直接罗列全部字段。
- 不出现内部 fallback 文案。

### 9.3 证据透明验收

数据视图必须满足：

- 可查看 structured markdown。
- 可查看 PaperQA answers。
- 可查看 PaperQA contexts。
- 可查看 web report。
- 可查看 score matrix。
- 可查看 evidence ids 和 source uri。
- 可查看 polish status 和 warnings。

### 9.4 安全验收

报告必须满足：

- 无 run log 时不得声称实测成功。
- weak/missing evidence 不得变成确定事实。
- recommendation 必须保留人工审阅边界。
- 低置信度时不得强推荐。

---

## 10. 测试计划

### 10.1 单元测试

#### PaperQA answer 写入测试

Mock `query_papers()` 返回：

```json
{
  "answer": "这些资料表明 Haystack 更偏 pipeline 工程化，LangChain 更偏应用编排。",
  "contexts": [...]
}
```

验证：

- `ReportSectionSeed.narrative_seed` 包含 answer。
- `structured_data.paperqa_answers` 存在。
- context evidence ids 被关联。

#### ResearchSynthesis JSON 测试

Mock LLM 返回合法 JSON。

验证：

- thesis 存在。
- key_insights 不为空。
- uncertainty 不为空。
- schema validate 通过。

#### Reader 禁词测试

输入包含：

- RepoCard保守估算
- model_inference
- source_uri
- score=
- deps=

验证默认 reader markdown 不包含这些词。

#### Fallback 测试

模拟 SectionPolisher 抛异常。

验证：

- reader_markdown 是安全短文。
- structured_markdown 仍保存在 metadata 或 data view。
- 默认 report.markdown 不包含结构化草稿。

### 10.2 集成测试

构造 RAG 框架对比任务：

- LangChain
- LlamaIndex
- Haystack

启用：

- allow_repo_clone
- allow_web_search
- PaperQA mock or real adapter

验证默认报告包含：

- 结论先行
- 为什么是这个判断
- 候选方案如何理解
- 关键权衡
- 不确定性
- 下一步验证路线

验证默认报告不包含：

- evidence 大表
- source_uri
- raw evidence id
- RepoCard 保守估算
- 完整 score matrix

### 10.3 前端测试

验证路由：

- `/report`
- `/report/full`
- `/report/data`
- `/report/evidence`
- `/report/sections/:sectionKey`
- `/report/sections/:sectionKey/data`

验证：

- reader 默认不请求 evidence。
- data/evidence 视图才请求 evidence。
- reader section 有“查看本章数据、结论与证据”入口。

---

## 11. 指标

### 11.1 质量指标

- 默认报告内部术语出现次数：目标为 0。
- 默认报告包含核心判断：目标为 100%。
- 默认报告包含不确定性：目标为 100%。
- 默认报告包含下一步验证：目标为 100%。
- PaperQA answer 使用率：有 answer 时目标为 100%。

### 11.2 体验指标

- 用户能在默认报告首屏看到核心结论。
- 用户不需要进入证据页也能理解报告。
- 用户进入数据页后可以追溯所有依据。

### 11.3 稳定性指标

- PaperQA 失败不阻塞报告生成。
- ResearchSynthesis 失败不阻塞报告生成。
- SectionPolisher 失败不泄露 structured markdown。
- FinalReportPolisher 失败不泄露审计层全文。

---

## 12. 风险与应对

### 风险 1：ResearchSynthesis 新增幻觉

应对：

- 使用 JSON 输出。
- 只输入可追溯材料。
- prompt 明确不能新增事实。
- 输出 uncertainty。
- recommendation 保持 requires_user_review。

### 风险 2：默认报告隐藏太多证据，用户不信任

应对：

- 默认报告保留“查看数据依据”入口。
- 数据视图完整展示证据。
- 默认报告保留简短可信度说明。

### 风险 3：PaperQA 读取 README 路径失败

应对：

- 对 repo docs_paths 做可读取性检查。
- 优先传入真实本地文件或 URL。
- 失败时写入明确 warning。
- 不把 PaperQA 失败伪装成已调研。

### 风险 4：报告变得过度主观

应对：

- 明确区分 fact / inference / recommendation。
- 低证据时输出“初步判断”。
- 强推荐必须有充分证据和用户确认边界。

---

## 13. 最终目标状态

完成后，MO 的报告能力应表现为：

```text
用户输入研究目标和仓库
        ↓
系统读取仓库、资料、PaperQA、Web、对比、复现
        ↓
系统生成研究综合观点
        ↓
默认报告输出结论先行的深度研究报告
        ↓
用户可选进入数据视图追溯依据
```

用户看到的不是：

```text
RepoCard 字段 + score matrix + evidence list + raw rationale
```

而是：

```text
这次研究说明了什么，为什么这样判断，适合什么场景，哪些地方还不能确定，下一步怎么验证。
```

---

## 14. 一句话产品定义

MO 报告升级的核心不是“把数据写得更漂亮”，而是“把证据、PaperQA、Web 调研和仓库分析综合成可以被人理解和决策的研究判断，同时保留完整可追溯的数据视图”。
