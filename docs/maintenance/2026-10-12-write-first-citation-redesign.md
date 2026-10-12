# 2026-10-12 报告生成改为“先写后引”（write_first）设计与实施记录

负责人已批准方案 B（先写后引）。本文件是设计、实施映射和验收说明；代码已在分支
`refactor/p1-write-first` 实现，默认开启，旧流程保留为配置回退。

## 1. 为什么要改（问题回顾）

t8～t11 真实运行的共同失败模式（详见 `2026-10-10-evidence-ledger-research-and-decisions.md` 与 2026-10-12 支出分析）：

- 写作时就要求模型逐句对齐证据坐标/编号（bindings、prose_then_ids 第二次调用），格式稍错即 `MODEL_OUTPUT_CONTRACT_INVALID`。
  t11 的约 78 次逐节重写中 75 次是格式不合格。
- 一处不合格触发**整节重写 + 整节复审**（grounding → 重写 → post_edit 复审 → final 复审 → 精确修复 ×3），
  t11 单是 `grounding_review_post_edit` 就跑了 28 次。
- 关键论断（D3）只要一句不被支持就拦整份报告，再触发一轮付费改写。
- 证据池偏“静态仓库分析”，缺跑分数据 → 方法比较表大量“未报告”、正文套话重复。

## 2. 前沿做法调研结论（带链接）

| 系统/论文 | 写作与引用 | 不支持的句子 | 成本控制 |
|---|---|---|---|
| STORM / Co-STORM（斯坦福） https://arxiv.org/abs/2402.14207 https://github.com/stanford-oval/storm | 先多视角提问整理大纲，按章节写，正文用 [1][2] 标引用，事后整理参考 | 不做逐句硬拦截 | 章节独立生成 |
| GPT Researcher https://github.com/assafelovic/gpt-researcher | 汇总资料后一次写成报告，引用即来源链接 | 无逐句校验 | 固定步数 |
| LangChain open_deep_research https://github.com/langchain-ai/open_deep_research | 子课题各自调研、压缩成笔记，最后统一写 | — | 重试只在子任务内部 |
| OpenAI Deep Research https://openai.com/index/introducing-deep-research/ | 带引用的长报告 | 承认可能出错，不硬拦 | — |
| ALCE https://arxiv.org/abs/2305.14627 | 写作与“引用是否支撑”分开评测 | 用引用召回/精度打分 | — |
| RARR https://arxiv.org/abs/2210.08726 | 先写，再检索证据**事后**修正 | 只改出问题的那句 | 局部编辑 |
| Attribute First, then Generate https://arxiv.org/abs/2403.17104 | 先选证据片段再写 | 天然有据，但文风碎 | — |
| FActScore https://arxiv.org/abs/2305.14251 | 拆成原子事实逐条核对 | 得到“支持率”分数，不是全有全无 | 批量核对 |

阅读体验（快速学习）参考：

- Diátaxis 文档框架（教程/操作/参考/解释分离）https://diataxis.fr/
- 倒金字塔与 BLUF（结论先行）https://en.wikipedia.org/wiki/BLUF_(communication)
- 渐进披露（Progressive disclosure）https://www.nngroup.com/articles/progressive-disclosure/
- 表格优于大段文字做比较、术语表降低门槛：NN/g “How Users Read on the Web” https://www.nngroup.com/articles/how-users-read-on-the-web/

跑分数据来源：

- ann-benchmarks（ANN 领域统一基准，同硬件同数据集）https://ann-benchmarks.com/ 、https://github.com/erikbern/ann-benchmarks
- Papers with Code 排行榜（论文报告的指标+数据集）https://paperswithcode.com/sota
- 官方仓库 README / benchmark 页（如 hnswlib、Faiss wiki 的 benchmark 页）

**结论**：主流做法都是“先写正常文章 → 事后批量核对 → 只处理有问题的句子 → 用分数而不是一刀切决定能否发布”。

## 3. 新流程（write_first）

```
大纲(1 次，最多 3 次尝试，沿用) → 证据包(确定性) → 方法比较表(填表 1 次 + 翻译 ≤1 次，沿用)
  → 每章 1 次写作：自由中文 + [E#]/[T] 标记（共 8 次）
  → 服务器：拆句、生成 sentence_id、绑定证据、落账本（确定性）
  → 跨章去重（确定性）
  → 一次批量立场核对（DeepSeek，≤64 对，1 次）
  → 逐句处置：删除 / 标“（待核实）”（确定性，不重写）
  → 支持率 → reader_ready / reader_ready_with_gaps / blocked
  → 速读区（一句话结论、关键要点、怎么选、术语表）+ 快照
```

### 3.1 章节写作（`section_write_cited`，提示词 `section_cited.v1.md`）

- 模型只写文章；每个事实句后加 `[E3]`，纯解释/类比句加 `[T]`。`E#` 是服务器给本章可用证据行编的短号，
  内部 claim_id / evidence_id 不发给模型（`write_first.prompt_catalog`，每行附 ≤2 段、每段 ≤400 字的证据摘录）。
- **格式宽容**：`NarrativeSectionCited` 的前置校验会截断过长字段、补段落锚点、把字符串转列表，
  而不是报错重调。未知 `E#`、漏标、标错位置都**不是错误**，只会让该句“无证据”，由后续处置。
- 额外输出：`key_takeaway`（一句话要点）、`glossary`（≤2 个术语）。

### 3.2 服务器物化（`write_first.parse_section / materialize`）

- 把句末之后的标记移回句内，按现有拆句器拆句并读出引用；标记从正文中去掉。
- 句子类别：标题=过渡；导语/段落中有 `E#` 或无标记=论断（需证据）；`[T]`=教学；列表字段按字段定类别（局限/提问/教学）。
- `sentence_units` 生成 sentence_id，`E#` 映射为 `NarrativeClaimAnchor`（每句最多 2 个），之后完全复用证据账本 `extract_claims`。

### 3.3 核对与处置

- 立场核对：复用 P1-18 `claim_stance_check`，一次调用、最多 64 对；失败不阻塞（所有句子视为“证据不足”）。
- 处置（`write_first.remediate`，纯确定性）：
  - 被反驳（contradicted）→ 删句；无法删除（如导语唯一一句）则标“（待核实）”。
  - 关键论断（D3 不变：结论/决策路径全部句子、方法比较中的数字与优劣比较）证据不足 → 删句，删不了则标注。
  - 一般论断证据不足 → 标“（待核实）”；若标注比例超过模板缺口上限（D6），优先删除**没有任何引用**的标注句。
- 方法比较表：沿用 `demote_table`，不被支持的关键数字改回“未报告”、对应场景建议去掉。
- **不再有整节重写、grounding 复审、教学复审、全局编辑、精确修复循环。**

### 3.4 发布分级（`write_first.decide`）

在处置后的已发布句子上计算：

| 条件 | 结果 |
|---|---|
| 没有任何论断 | blocked（`WRITE_FIRST_NO_CLAIMS`） |
| 结论章没有一句被支持 | blocked（`WRITE_FIRST_CONCLUSION_UNSUPPORTED`） |
| 支持率 < `REPORT_WRITE_FIRST_MIN_SUPPORT_RATE`（默认 0.5） | blocked（`WRITE_FIRST_SUPPORT_RATE_LOW`） |
| 全部支持 | reader_ready |
| 缺口比例 ≤ 模板上限（D6：研究全景 0.40 … 复现评审 0.25） | reader_ready_with_gaps |
| 否则 | blocked（`EVIDENCE_LEDGER_GAP_RATIO_EXCEEDED`） |

D3 的变化：**单句不再拦整份报告**，它已被删除或标注；只有“整体不可信”才拦。

### 3.5 重试与缓存

所有付费阶段都走 `_stage`，按“输入指纹”复用已完成结果。中途失败后重试只为没完成的阶段付费
（测试 `test_write_first_retry_pays_only_for_missing_stages` 验证）。

### 3.6 调用硬上限与成本记录

- `REPORT_WRITE_FIRST_MAX_CALLS`（默认 16）：每份报告实际发出的付费阶段上限，命中缓存不计；超限即停（`BUDGET_EXHAUSTED`），
  在建 stage 行之前检查，不会留下“待审核”的半截记录。
- 每个付费阶段把网关返回的 `usage`（prompt/completion tokens）汇总，日志 `REPORT_CALL_USAGE`，
  快照 `provenance.usage_summary` 存总调用数、token 与人民币估算（按 DeepSeek flash 高峰价 2 元/百万输入、8 元/百万输出，
  见 https://api-docs.deepseek.com/zh-cn/quick_start/pricing ，实际以账单为准）。
- 总结日志 `REPORT_WRITE_FIRST`：支持率（处置前/后）、去重/删除/标注数、等级、付费调用数。

### 3.7 定向跑分检索

沿用 `adapters/paper_research/benchmark_search.py`（方法名 + benchmark/recall/QPS 等关键词，只保留同时含数字和方法名的段落），
新增 `REPORT_BENCHMARK_SEARCH_MAX_QUERIES`（默认 2）限制 Tavily 查询数。表格的归属检查与可比性规则（P1-21～24）不变。

### 3.8 阅读体验（快速学习）

- 报告开头新增“速读”：**一句话结论**（结论章导语）、**关键要点**（各章 key_takeaway，去重，≤5）、
  **怎么选**（方法比较表的场景建议做成“如果你的情况是 / 建议选择 / 理由”表）、**术语表**（≤8）。
- 每章“答案先行”：导语直接回答本章问题；三段各讲一个点；数字与条件同句。
- 跨章去重删除“静态评估不等于实测”这类重复套话。

## 4. 预计调用与费用（每份报告，只算报告阶段）

| 阶段 | 次数 | 输入 tokens（约） | 输出 tokens（约） |
|---|---|---|---|
| 大纲 | 1（最多 3） | 15k | 3k |
| 方法比较表填表 + 翻译 | 1～2 | 10k | 2k |
| 章节写作 | 8 | 8 × 8k | 8 × 1.5k |
| 批量立场核对 | 1 | 20k | 3k |
| **合计** | **约 11～14（上限 16）** | **约 110k** | **约 20k** |

费用约 0.2～0.4 元/份（高峰价），空闲时段减半。对比 t11 报告阶段 100+ 次调用。

## 5. P1 组件保留/修改/移除映射

| 组件 | 状态 |
|---|---|
| 大纲 + 修复（P1 前） | 保留 |
| 证据包 / support 目录（v2） | 保留（E# 编号建立在 `_allowed_anchor_catalog` 之上） |
| P1-09/P1-10/P1-20 sentence_bindings / prose_then_ids | write_first 下不再使用；legacy 回退保留 |
| P1-16/17 证据账本表与抽取 | 保留，原样复用 |
| P1-18 立场判官 | 保留，write_first 下是唯一的核对调用 |
| P1-19 账本发布门禁 | legacy 保留；write_first 用 `write_first.decide`（同样的三档、同样的 D6 上限） |
| 关键论断改写（critical_claim_rewrite） | write_first 下移除（改为删除/标注） |
| grounding / pedagogy / editor / 各类 regeneration | write_first 下移除；legacy 回退保留 |
| P1-21～24 方法比较表 | 保留；demote 规则复用 |
| 去重（report_dedupe） | 保留阈值，write_first 在物化前按句处理 |

## 6. 配置

| 键 | 默认 | 说明 |
|---|---|---|
| `REPORT_FLOW` | `write_first` | `legacy` = 回到旧流程（含 P1-19/20 全套） |
| `REPORT_WRITE_FIRST_MAX_CALLS` | 16 | 每份报告付费调用硬上限 |
| `REPORT_WRITE_FIRST_MIN_SUPPORT_RATE` | 0.5 | 发布前支持率下限 |
| `REPORT_BENCHMARK_SEARCH_MAX_QUERIES` | 2 | 跑分定向检索查询数 |
| `REPORT_CLAIM_STANCE_JUDGE` | `llm` | write_first 需要 `llm`，否则所有句子都视为证据不足 |
| `REPORT_GAP_RATIO_*` | D6 | 不变 |

用户针对单章的“重新生成”请求（`target_section`）仍走 legacy 流程，后续再迁移。

## 7. 迁移

无数据库迁移：新阶段名 `section_write_cited` 写入既有 `report_generation_stages`；
用量写入快照 `provenance` JSON 的新可选字段 `usage_summary`。旧快照读取不受影响。

## 8. 测试

- `tests/unit/test_write_first.py`：解析标记、未知引用不报错、宽容格式、去重、处置、缺口上限、分级、速读与费用估算。
- `tests/unit/test_write_first_pipeline.py`（`@pytest.mark.write_first`，假网关离线全流程）：
  付费调用有上限（大纲 1 + 章节 8 + 核对 1）、无旧流程调用、被反驳句删除、重复句去重、未引用句标“待核实”、
  无残留标记、速读/术语表渲染、`usage_summary` 写入；中途超限后重试只补没完成的章节；硬上限生效。
- 其他报告用例通过 conftest 默认 `REPORT_FLOW=legacy` 继续验证回退路径；三条假定“单次 bindings 写作”的旧用例显式固定 `bindings` 合同
  （它们在 `refactor/p1` 392fec2 上本就失败，CI 红）。

## 9. 唯一一次付费验收（待负责人充值后执行）

- 用 t11 已完成调研的任务（hnswlib vs Annoy）重新生成报告，调研产物复用，只跑报告阶段：约 11～14 次调用，预计 ≤1 元。
- 验收标准：发布等级为 reader_ready 或 reader_ready_with_gaps；表格至少一行有带条件的真实数字；无重复段落、无英文残句；
  `usage_summary.paid_calls ≤ 16`。不满足就停下汇报，**不自动再跑**。
