# 证据账本（evidence ledger / evidence graph）：外部项目核实与待负责人决定事项

> 日期：2026-10-10。性质：调研 + 设计决定清单，**不是实施记录**。代码基线：`master` `0d74c8c`。
> 背景：同事建议借鉴开源项目；项目负责人决定**只采纳一个想法**：从报告正文抽取论断（claim），把每条论断链接到支撑它的证据片段，用 NLI/立场判定（SUPPORTS / REFUTES / NEUTRAL）验证，以“论断—证据支撑检查”取代脆弱的 `sentence_bindings` 坐标契约。
> 实施任务：[refactor-tasks/README.md](refactor-tasks/README.md) 中 P1-08～P1-11 与新增 P1-16～P1-20。主文档：[架构设计问题与重构设计](2026-10-09-architecture-design-review-and-refactor-plan.md) §4.1 ARCH-001。
> 约束：只借鉴思路，**不复制任何代码**；两项目许可证见下。

## 1. 外部项目核实

核实方式：GitHub API 元数据 + 浅克隆阅读源码（2026-10-10）。未运行任何一方的代码。

### 1.1 Lyra（`k-shibuki/lyra`）

| 项 | 结论 |
|---|---|
| 是否存在 | 存在：<https://github.com/k-shibuki/lyra>，Python，最近推送 2026-05-19，读到的提交 `3c19f18` |
| 许可证 | **MIT**（`LICENSE`）。借鉴思路无义务；若将来复制代码需保留版权声明 |
| 定位 | MCP 服务器：为 AI 助手做“可追溯证据”的桌面调研，证据累积在本地 SQLite |
| 数据模型 | `src/storage/schema.sql`：`fragments`（页面中的段落/表格等片段，带字符偏移、`text_hash`）、`claims`（`claim_text`、`claim_type`、`granularity` atomic/composite、`llm_claim_confidence` 仅表示“抽取质量”而非真实性、采纳/拒绝状态）、`edges`（通用边表：`source_type/id → target_type/id`，`relation ∈ origin / supports / refutes / neutral / cites`，`nli_label`、`nli_edge_confidence`，以及人工更正字段）。论断出处用 `origin` 边表达（ADR-0005），不用 JSON 列 |
| 论断从哪来 | **从来源片段抽取**（本地 Ollama `qwen2.5:3b`，`config/settings.yaml`），不是从最终报告正文抽取 |
| NLI 模型 | `cross-encoder/nli-deberta-v3-small`（`src/ml_server/model_paths.py`、`config/settings.yaml`），HuggingFace `text-classification` pipeline，**默认放在 GPU（`device=0`）**。输入为 `premise [SEP] hypothesis`（premise=片段，hypothesis=claim 文本，ADR-0017 中称 `nli_hypothesis`）。标签映射：entail/support → supports，contradict/refute → refutes，其余 neutral；出错时回落为 neutral、置信度 0 |
| 打分 | `src/filter/evidence_graph.py::calculate_claim_confidence`：Beta(1,1) 先验，supports 边把 `nli_edge_confidence` 加到 α，refutes 加到 β，neutral 不更新；输出 `nli_claim_support_ratio = α/(α+β)`、方差、`controversy`。代码注释明确它是“探索辅助”，不是真实性判定。另有矛盾检测：refutes 且置信度 > 0.7（`src/filter/nli.py`） |
| 报告校验 | `src/report/validator.py`：报告生成后做四条规则（URL 必须在引用索引内、数字必须匹配片段、脚注必须带 page_id、“不得出现证据包之外的新论断”）。其中“新论断”检查是**从报告表格单元格用正则取文本**再与证据包比对，**并不对报告句子跑 NLI** |
| 其他 | 人工更正写入 `nli_corrections`，累计 100+ 条后离线 LoRA 微调（ADR-0011）；Python ≥ 3.14 |

### 1.2 MARVEL（同事写作 `Nikhil-Mukund/marvel-v1.1.0`）

| 项 | 结论 |
|---|---|
| 是否存在 | **仓库名写错了**：`Nikhil-Mukund/marvel-v1.1.0` 返回 404。真实仓库是 <https://github.com/Nikhil-Mukund/marvel>，`v1.1.0` 是它的 tag/release（tag 指向 `6870a6d`，2026-02-05，与默认分支 HEAD 相同） |
| 许可证 | **Apache-2.0**。借鉴思路无义务；若复制代码需保留 NOTICE/许可证并注明修改 |
| 定位 | 可本地部署的科研问答助手（天体物理、LIGO 运维示例），Streamlit 应用；“快速路径 + DeepSearch（RAG + 蒙特卡洛树搜索 MCTS）” |
| “evidence ledger” | **只出现在仓库简介里**。源码（约 9.4k 行 Python）中搜不到 `ledger`；实际做的是“稳定引用追踪”：把 URL 规范化成 `url:<normalized>` 稳定键，以内联标记 `[@"url:..."]` 附在句子后，并要求摘要阶段原样保留这些标记（`libs/ragSTAR_v3_mcts_fix_citations_v2_reasoning_trace.py`、`libs/summarizer_v3.py`） |
| NLI / 立场 | **没有**。没有 NLI 模型，也没有 SUPPORTS/REFUTES/NEUTRAL 判定 |
| 打分 | MCTS 节点奖励 = LLM 给答案打 1–3 分（归一化）× LLM 判断子问题与上下文是否一致（0/1），解析失败时默认 0.33；这是检索探索的打分，不是论断—证据支撑度 |

### 1.3 同事描述中不准确的地方

1. MARVEL 的仓库名不是 `marvel-v1.1.0`，而是 `marvel`（`v1.1.0` 是版本 tag）。
2. MARVEL **没有**证据图/证据账本的数据模型，也**没有** NLI 或立场判定；“evidence ledger”只是简介里的说法，实际只有基于 URL 键的引用追踪和 LLM 打分的 MCTS。可借鉴的只有“稳定引用键 + 改写时标记必须跟随句子”这一条，MO 的 `evidence_id`/`content_hash` 已经具备。
3. Lyra 的证据图是**研究阶段**的：论断从**来源片段**抽取，NLI 判定“片段是否支持该论断”，用于跨来源交叉验证。它**没有**“从最终报告正文抽论断再逐条 NLI 校验”这一步；报告校验靠正则与证据包比对。把“抽报告论断 → 链接证据 → NLI 校验”说成 Lyra 的现成做法不准确，这部分是 MO 自己要组合的设计。
4. Lyra 的 NLI 模型 `nli-deberta-v3-small` 是**英文**训练模型；MO 报告默认中文（`grounding.v1.md`：`in Chinese (zh)`），直接照搬效果无保证，需要多语言 NLI 模型或 LLM 判定（见 D1）。它还默认用 GPU。
5. Lyra 的置信度（Beta 汇总）自述为“探索辅助”，不能直接当发布门禁阈值；MO 若作为门禁需要自己的离线标注集校准（见 D4、P1-18）。

### 1.4 MO 现状对照（为什么能低成本落地）

MO 已经有证据图的大半：

| 证据图要素 | MO 现有对应物 | 位置（`0d74c8c`） |
|---|---|---|
| 证据片段 | `EvidenceItem.quote_or_summary`、`SectionEvidenceItem`；v2 的 `EvidenceRef(evidence_id, content_hash)` | `models/evidence.py:12`、`models/reader_report.py:128`、`models/report_support.py:31` |
| 研究侧论断与关系 | `SupportEntry`（`kind=claim…`、`evidence_refs`）、`SupportRelation(kind=support/contradiction/gap)` | `models/report_support.py:68`、`:87` |
| 报告句 → 论断/证据的候选链接 | `NarrativeClaimAnchor(location, claim_id, evidence_ids, relationship)` | `models/reader_report.py:259` |
| 立场判定（二值） | grounding 评审对每个锚点返回 `supported / unsupported`，服务器绑定为 `GroundingBindingAssessment` | `models/reader_report.py:410`、`services/reader_report_llm.py:1815`，提示词 `prompts/reader_report/grounding.v1.md` |

缺的是：(a) 以服务器切出的句子为单位的**论断实体**（不依赖模型坐标）；(b) 落库的**论断—证据链接表**和每条链接的**三值立场**；(c) 基于立场汇总的**发布判定**；(d) 写作阶段不再让模型输出坐标。P1-16～P1-20 依次补齐。

## 2. 目标设计（摘要）

```mermaid
flowchart LR
  W[章节写作<br/>模型只写正文<br/>P1-20 之前仍带 sentence_bindings] --> U[服务器切句<br/>sentence_id P1-10]
  U --> X[论断抽取<br/>每个需证据的句子 = 1 条 claim<br/>P1-17]
  X --> L[候选链接<br/>来自锚点 evidence_ids<br/>P1-17]
  L --> S[立场判定<br/>主路径：DeepSeek 判官 P1-18<br/>基线/回退：grounding 复用 P1-17]
  S --> A[汇总<br/>supported / contradicted / insufficient]
  A --> G[发布判定<br/>publication_level P1-11 / P1-19]
  X & L & S --> DB[(report_ledger_claims<br/>report_ledger_links<br/>P1-16)]
```

- 论断键：`claim_key = f"{section_key}:{sentence_id}"`，完全由服务器生成。
- 链接：`(claim_key, evidence_id, support_claim_id)`；`relationship` 记录锚点写法（support / contradiction），**立场判的是“证据是否支持这句话的原样表述”**，所以一句如实转述矛盾的话也可以是 SUPPORTS。
- 立场：`supports / refutes / neutral / unverified`（未判定）。
- 论断结论：任一可信 refutes → `contradicted`；否则任一可信 supports → `supported`；否则 `insufficient`。
- 发布：真实性阻断码（跨任务引用、失效引用、计划写成已完成等）照旧阻断；关键论断 `contradicted`/`insufficient` 阻断；非关键论断允许带可见缺口标注发布（D6 已确认），缺口比例上限按报告类型配置；P1-19 合入即默认 `enforce`（D9：不设影子期）。

## 3. 待负责人决定事项（文档中的默认值均为“待确认”，D1、D3、D6（含数值）、D9 已于 2026-10-10 确认）

每项给出选项、利弊与建议。任务文件中的默认值都标注了 **【待负责人确认 Dn】**，确认后只需改常量/配置默认值，不改结构。

### D1 立场判定用什么　✅ 已确认（2026-10-10）：选项 B 为主路径

| 选项 | 优点 | 缺点 |
|---|---|---|
| A. 复用现有 grounding 评审的逐锚点判定（`supported→supports`，`unsupported→neutral`） | 零新增费用、零新依赖；已经在跑 | 只有二值，分不出 REFUTES；判定针对“锚点”而非“论断”；评审后又改过的句子无判定（留 `unverified`） |
| B. DeepSeek LLM 作为判官（新提示词 `claim_stance.v1.md`，路由 `report.claim_stance` → `deepseek-flash`） | 中文效果好；三值；可批量（一次 ≤ 64 对）；沿用现有网关、缓存、预算 | 付费；有模型漂移；需要离线标注集与 live 验证（需授权） |
| C. 本地小模型 NLI（如多语言 `mDeBERTa-v3-base-xnli` 一类；Lyra 用的是英文 `nli-deberta-v3-small`） | 每次调用零费用；确定性强；离线可测 | 新增 `torch/transformers` 依赖（数百 MB～GB）、CPU 推理慢、中文领域效果未验证；Windows/CI 安装负担 |

**负责人决定：B 为主路径**——用项目内置的通用大模型（经模型网关调用 DeepSeek，配方 `report.claim_stance` → FAST 角色）做立场判官。A（复用 grounding 评审）保留为**影子基线与回退**：判官未运行、失败、超出 D8 上限的链接，沿用 grounding 结论；两者的差异本身记录下来用于校准。C 不做，只保留接口。

落地约束不变：费用按 D8；判官调用计入报告生成已获批的预算，不单独弹审批；**首次真实运行与默认值切换**都需要按 `AGENTS.md` 获得付费调用授权（P1-18 第 4 步）。

### D2 论断粒度

| 选项 | 优点 | 缺点 |
|---|---|---|
| A. 一句一论断（需证据种类的句子各成一条） | 确定性、零费用；与 `sentence_id` 天然对应；前端易定位 | 复合句中一半有据一半无据时只能整体判定 |
| B. LLM 拆成原子论断（Lyra 的 `granularity=atomic`） | 判定更细 | 额外费用；拆分本身会出错；难以映射回句子展示 |
| C. A 为主，判官返回 `partial` 时再拆（后续） | 兼顾 | 复杂度高 |

**建议：A。** 数据模型保留 `granularity` 列（固定 `sentence`），将来做 C 不需要迁移。

### D3 哪些论断算“关键”（PRD R-003 的“关键 claim”）　✅ 已确认（2026-10-10）

| 选项 | 优点 | 缺点 |
|---|---|---|
| A. 位于 `conclusion`、`decision_path` 章节的需证据句，或锚到这两章大纲 `required_claim_ids` 的句子 | 确定性、可解释；与“结论/建议”直接相关 | 其他章节里的关键事实不会被标为关键 |
| B. 锚点 `label ∈ {fact, recommendation}` 的句子全部关键 | 覆盖面大 | 几乎所有句子都关键，等于现状“全有或全无” |
| C. 由大纲模型标注 | 灵活 | 依赖模型、费用、可被绕过 |

**负责人决定：A 的扩展版。** 关键论断 = “结论”“决策路径”两章的全部需证据句（以及锚到大纲 `required_claim_ids` 的句子）+ “方法比较”章中的**数值指标论断**（带单位的度量值，如 85.2%、12 GB、30 ms；年份与版本号不算）与**比较判断**（“X 优于/快于/高于 Y”“X 比 Y 更……”、better/outperforms 等）。“方法比较”中纯方法描述不算关键。实现：P1-17 `is_critical()`（确定性规则，复用 `iter_numeric_mentions` + 比较句正则）；方法比较表（P1-21～P1-24）中的指标单元格与比较结论单元格一律关键。

### D4 SUPPORTS 阈值与 REFUTES 处理阈值

- 选项 A（D1-A 时）：grounding 评审没有置信度，按“判定即可信”。
- 选项 B（D1-B/C 时）：`supports` 需 `confidence ≥ 0.5`；`refutes` 需 `confidence ≥ 0.5`（Lyra 的矛盾检测用 0.7）。
- 选项 C：用离线标注集（≥ 100 对，覆盖中文与数字）校准后再定。

**建议（D9 后修订）：直接以 0.5 / 0.5 作为 `enforce` 默认；上线后用账本数据按需校准（可选 C 的小标注集），REFUTES 宁可漏判也不误杀。**

### D5 REFUTES / NEUTRAL（insufficient）论断怎么处理

| 情形 | 选项 | 建议 |
|---|---|---|
| 关键论断 `contradicted` | 阻断 / 定向重写一次后仍矛盾则阻断 | **定向重写一次（复用现有句子修正阶段），仍矛盾则阻断** |
| 关键论断 `insufficient` | 阻断 / 降级为 `pending` 进入 `pending_warnings` | **阻断（D6 只放开非关键论断；关键论断降级为 pending 仍需 D5 确认）** |
| 非关键 `contradicted` | 删除该句 / 改写 / 阻断 | **删除该句并在缺口清单注明（D6 已确认可带缺口发布；删除还是标注待 D5 确认）** |
| 非关键 `insufficient` | 删除 / 加“未经证据支持”可见标注 / 保留 | **加可见缺口标注（D6 已确认）** |

### D6 是否允许非关键论断带缺口标注发布（PRD R-003 边界）　✅ 已确认（2026-10-10）：允许，带可见缺口标注；比例上限按报告类型配置（数值已确认）

- 选项 A：不允许（现状），所有需证据句都必须 supported。安全但产出率低（主文档 §4.1 影响分析）。
- 选项 B：允许 `reader_ready_with_gaps`：关键论断全部 supported，非关键论断可带可见缺口标注；缺口比例 > 20% 时仍阻断。
- 选项 C：B + 用户在前端逐条确认缺口后才可 `confirm-report`。

**负责人决定：B（允许非关键论断带可见缺口标注发布），C 的逐条确认入口作为后续增强。** 负责人担心统一 20% 会让多数报告发不出来或读起来不自然，因此上限改为按报告类型配置、默认更宽：

按报告模板（`ResearchContract.template`，`models/report_support.py:42-47`：`research_landscape`、`reproduction_review`、`method_selection`、`experiment_planning`）配置缺口比例上限，数值已确认（2026-10-10）：

| 模板 | 上限（✅ 2026-10-10 负责人确认） | 理由 |
|---|---|---|
| `research_landscape`（研究全景/综述） | 0.40 | 综述天然包含大量“背景性、概括性”句子，来源常只覆盖一部分；过严会让大多数综述发布不了 |
| `experiment_planning`（实验规划） | 0.35 | 计划性内容多（proposal 不需证据），需证据的事实句较少，但这些事实决定计划是否可行 |
| `method_selection`（方法选型） | 0.30 | 结论直接指导选择，方法对比中的事实句需要更高覆盖 |
| `reproduction_review`（复现评审） | 0.25 | 复现结论依赖具体运行事实，缺口多时结论不可信 |
| 未知/其他模板 | 0.35 | 兜底 |

配置机制：`REPORT_GAP_RATIO_DEFAULT=0.35`；`REPORT_GAP_RATIO_BY_TEMPLATE` 为 JSON，例如 `{"research_landscape":0.40,"experiment_planning":0.35,"method_selection":0.30,"reproduction_review":0.25}`；取值范围 0.0–0.8（上限防止“几乎全是缺口也发布”）。比例的分母是**需证据的论断数**（不含过渡、教学、提问、提案句），关键论断不计入可容忍缺口（关键论断任何缺口都阻断）。

仍然不变：关键论断（D3）任何缺口都阻断；真实性阻断码照旧阻断；P1-19 合入即启用 `enforce`（D9 已确认不设影子期）。

### D7 `sentence_bindings` 保留还是删除

| 选项 | 优点 | 缺点 |
|---|---|---|
| A. 立即删除，写作只出正文 | 最彻底 | 风险大；需要新的支撑选择方式和真实 A/B |
| B. 分阶段：P1-09 容错 → P1-10 锚点修复改用 `sentence_id` → P1-20 章节写作 v3（正文与“按 `sentence_id` 选支撑”分离）→ 旧字段只读兼容一个版本周期后删除 | 每步可回滚、可离线验证 | 周期长 |
| C. 永久保留，只把账本作为附加检查 | 改动小 | 坐标契约的脆弱性不消失 |

**建议：B。** 旧的 `location` 坐标在 v3 中不再由模型输出，但 `NarrativeSentenceLocation` 作为服务器内部坐标保留（前端渲染、旧快照依赖它）。

### D8 费用上限

- 选项 A：立场判定（D1-B）每份报告最多 1 次批量调用、最多 64 对（超出部分 `unverified`），计入现有报告预算，不单独审批。
- 选项 B：单独预算项，每次报告生成前审批。
- 选项 C：只在最终门禁存在阻断时才调用（按需）。

**建议：A + C**：默认只对“关键论断”和“grounding 评审未判定的链接”调用，单份报告上限 64 对、1 次调用（`deepseek-flash`；输入只含论断句与对应证据片段，预计明显小于一次 grounding 评审，实际用量在首次授权验证时记录），走现有预算与付费确认；任何真实调用验证仍需按 `AGENTS.md` 单独授权。

### D9 影子期长度与切换标准　✅ 已确认（2026-10-10）：不设影子期

**负责人决定：** 旧的严格坐标门禁过严、浪费，账本规则实现后直接接管。P1-19 合入即 `REPORT_EVIDENCE_GATE_MODE=enforce`；`shadow`（旧门禁裁决 + 记录账本）只作调试/回滚，`legacy` 完全退回旧门禁。原建议的“20 份报告或 2 周、真实性阻断 100% 一致、人工抽检 ≥ 90%”标准与人工抽检要求**全部取消**。

不变：真实性硬阻断（跨任务引用、失效引用、把计划写成已完成等）照旧；关键论断未获支持照旧阻断。

随之调整：P1-08（影子判定）取消；P1-20（写作 v3）降为可选延后；P1-09 保留。D4 阈值不再“影子期校准”，改为上线后按账本数据调整。

## 4. 不做的事

- 不引入 Lyra 的研究侧爬虫、MCP、本地 Ollama、LoRA 流程；不引入 MARVEL 的 MCTS。
- 不改 PlanMode、审批与付费确认（R-001、R-004）。
- 带缺口发布（R-003）已获负责人确认（D6），在 `enforce`（P1-19 合入后默认）下生效。
