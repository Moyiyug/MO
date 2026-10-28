# 开源项目复现与排错智能体：调研与验证方案（2026-10-29）

> 所有数字均来自下方链接原文（2026-10-28 检索核对）。未查到原文的条目明确标注"未核实"。

## 1. 相关工作（问题 a：有没有类似工作）

| 工作 | 任务 | 指标 | 最好成绩（来源） | 主要失败模式 |
|---|---|---|---|---|
| SUPER (Bogin+, EMNLP'24 Outstanding) | 搭建并运行 ML/NLP 研究仓库，45 专家题/152 子题/602 自动题 | 准确率、landmark 进度 | GPT-4o+SWE-agent 端到端 **16.3%**，子题 46.1%，landmark 74.9%；反思重试 k=3 增益很小 [aclanthology.org/2024.emnlp-main.702](https://aclanthology.org/2024.emnlp-main.702/) | 依赖版本、改配置/训练器、大文件编辑靠 sed |
| CORE-Bench (Siegel+, 2024) | 90 篇论文仓库（CS/社科/医学, Python/R）复现并回答结果问题 | pass@1 | 原论文 Hard **21–22%**；HAL 榜 Claude Code+Opus 4.5 达 77.8%（人工复核 95.5%），已宣布"solved" [arxiv 2409.11363](https://arxiv.org/abs/2409.11363), [HAL](https://hal.cs.princeton.edu/corebench_hard) | 装依赖、读图表输出、提前结束 |
| PaperBench (OpenAI, ICML'25) | 从零复现 20 篇 ICML'24 论文，8316 个评分点 | 复现分（LLM 评审） | Claude 3.5 Sonnet 21.0%，o1 长时 26.0%；DeepSeek-R1 6.0%；ML 博士 48h 41.4% [arxiv 2504.01848](https://arxiv.org/abs/2504.01848), [GitHub](https://github.com/openai/frontier-evals/tree/main/project/paperbench) | 过早宣告完成、不会规划时间 |
| EnvBench (JetBrains, 2025) | 994 仓库（329 Python / 665 JVM）环境配置 | pass@1（缺失 import/编译） | Bash Agent+GPT-4o：Python **6.69%**，JVM 29.47% [arxiv 2503.14443](https://arxiv.org/abs/2503.14443) | 脚本非零退出、缺包 |
| Installamatic (Milliken+, 2024) | 40 个 Python 项目自动安装 | 安装成功率 | 21/40 至少成功一次，平均 28.8% [arxiv 2412.06294](https://doi.org/10.48550/arxiv.2412.06294) | 只读文档、文档质量依赖 |
| Repo2Run (HIT+字节, NeurIPS'25) | 420 Python 仓库生成可跑测试的 Dockerfile | 构建成功率 | **86.0%**，比 SWE-agent 高 77 个点 [arxiv 2502.13681](https://arxiv.org/abs/2502.13681) | 关键设计：失败回滚、依赖等待队列、内外双环境 |
| ExecutionAgent (2024) | 任意语言项目跑通测试套件 | 成功项目数 | 33/50 [arxiv 2412.10133](https://arxiv.org/abs/2412.10133) | 多语言工具链 |
| SetupBench (Microsoft, 2025) | 裸 Linux 装包、数据库、服务，93 例 | 确定性成功命令 | OpenHands 仓库搭建 38.9–57.4%，DB 20–53% [arxiv 2507.09063](https://arxiv.org/abs/2507.09063) | 工具链装不全、臆造约束、环境修改不持久；38–89% 动作多余 |
| CompileAgent (ACL'25) | C/C++ 仓库级编译 | 编译成功率 | 较基线提升 10–71%（检索摘要，最高 ~96%，未逐表核实）[arxiv 2505.04254](https://arxiv.org/html/2505.04254) | 构建系统差异 |
| EnvX (2025) | 把仓库"智能体化"后执行任务 | 执行完成率/通过率 | 74.07% / 51.85%（GitTaskBench 18 仓库）[arxiv 2509.08088](https://arxiv.org/html/2509.08088) | — |
| GitTaskBench (AAAI'26) | 54 个"借用仓库完成真实任务" | 任务成功率 | OpenHands+Claude 3.7 48.15% [AAAI](https://ojs.aaai.org/index.php/AAAI/article/view/40533/44494) | 环境配置是首要失败源 |
| ML-Bench (2023/24) | 9641 个基于 ML 仓库的命令/代码任务 | Pass@5 | GPT-4o >50%，ML-Agent-Bench 76.47% [ml-bench.github.io](https://ml-bench.github.io/) | 参数/路径幻觉 |
| SciReplicate-Bench (2025) | 36 篇 NLP 论文 100 个算法复现 | 执行准确率 | Claude 3.7 Sonnet **39%** [arxiv 2504.00255](https://arxiv.org/abs/2504.00255) | 读懂算法描述 |
| ResearchCodeBench (NeurIPS'25 D&B) | 212 个新论文代码实现片段 | 单测通过 | 最好 <40% [researchcodebench.github.io](https://researchcodebench.github.io/) | — |
| Paper2Code/PaperCoder (2025) | 无代码论文→生成仓库 | 模型评审分 | 参考无关 4.73–4.77/5 [arxiv 2504.17192](https://arxiv.org/html/2504.17192v5) | 生成可运行性未直接测 |
| AutoReproduce (ACL'26) | 13 篇论文实验复现 | 执行率、性能差距 | 执行率 94.87%，性能差距 19.72% [arxiv 2505.20662](https://arxiv.org/abs/2505.20662) | 利用"论文谱系"补知识 |
| RE-Bench (METR, 2024) | 7 个 ML 研发环境，对比 61 名专家 | 归一化分 | 2h 预算 agent 是人类 4×；32h 人类为 agent 2× [arxiv 2411.15114](https://arxiv.org/html/2411.15114v2) | 长程坚持不足 |
| SWE-smith / SWE-Gym | 先构建 Docker 环境再造任务 | — | SWE-smith 128 仓库 5 万+任务，需 >80% 测试先通过 [arxiv 2504.21798](https://arxiv.org/html/2504.21798v2) | 环境是数据规模瓶颈 |
| 产品：Codex / Claude Code / Cursor / Devin / OpenHands | 通用编码 agent，可跑仓库 | — | Claude Code 在 CORE-Hard 最强（见上） | 面向工程师；无论文语境、无教学、无复现报告 |
| Binder / repo2docker | 按 requirements 自动构建可运行环境 | — | 无 agent 修复 | 依赖声明不全即失败 |
| Papers with Code | 论文↔代码索引 | — | 2025 年已由 Meta 下线并迁至 HF Papers（**未核实，需再查**） | 只索引不运行 |

**结论**：有大量 benchmark 和若干专用 agent（Repo2Run、ExecutionAgent、AutoReproduce），但几乎都是"全自动、Docker、Linux、评测导向"。没有面向**学生、在本机（含 Windows）、可审批、带论文语境与讲解**的复现助手。

## 2. 谁在什么任务上遇到问题（问题 b）

- **可运行率很低**：Collberg 等 402 篇系统论文，30 分钟内能构建 32.3%，花额外功夫 48.3% [CACM](https://cacm.acm.org/research/repeatability-in-computer-systems-research/)；Trisovic 等 9078 个 R 脚本，直接重跑 **74% 报错**，自动清洗后仍 56% [Sci Data 2022](https://www.nature.com/articles/s41597-022-01143-6)；Pimentel 等 86 万 Jupyter notebook 仅 **24.11%** 跑通（同文引用）。
- **代码可得≠可跑**：NeurIPS 2019 投稿时附代码 40%，终稿 74.4% [arxiv 2003.12206](https://arxiv.org/abs/2003.12206)。
- **人群**：刚进组的研究生/本科科研（复现 baseline、导师布置的论文）、课程大作业、跨领域研究者（社科/医学用 R/Python，CORE-Bench 正是三学科）。
- **错误类别**（综合 SUPER/SetupBench/EnvBench/Trisovic）：依赖与版本冲突（Python/torch/CUDA 组合）、CUDA/驱动/GPU 不可用、缺数据集/权重或需申请下载、硬编码路径与 OS 差异（Windows 路径/编码）、缺系统库与编译工具链、README 过期或参数缺省、随机种子/硬件导致数值偏差。

## 3. 为什么 agent 比普通问答强（问题 c）

1. **问题出在环境状态，不在知识**：报错依赖本机版本、路径、显卡；问答只看到用户贴的片段。SUPER 中可执行的 agent 能拿到 74.9% landmark 进度。
2. **证据：执行循环显著优于零样本**：EnvBench JVM 上 Bash Agent 29.47% vs 零样本 8.57%（GPT-4o）；Repo2Run 86% vs SWE-agent 9%；CORE-Agent 仅加几天的任务提示就把 Hard 从 6.7% 提到 22.2%。
3. **可验证**：agent 以"命令退出码/指标对上论文数值"为终点，而问答无法确认是否解决。
4. **但也有风险**：PaperBench 观察到模型常"提前宣布完成"；SetupBench 38–89% 动作多余 → 需要人审批、步骤可见、成本上限，这正是 MO 已有的内核能力。

## 4. MO 可以占的位置

- 学生本机（Windows 原生沙箱，无 Docker）+ 审批中文化 → benchmark 普遍假设 Linux+Docker。
- 论文语境：同一笔记本里有论文、仓库解读章节，可把"README 命令 ↔ 论文表格数值"对齐，做复现差距报告（AutoReproduce 证明论文谱系知识有用）。
- 教学向：每一步解释"为什么报错/为什么这样修"，产出可复用的环境脚本与复现报告。
- 资源感知：无 GPU 时自动给出 CPU 小规模/子集验证方案。

## 5. 验证方案（问题 d）

**基准子集**（控制成本，DeepSeek flash 为主，闲时跑）：
- SUPER Expert 45 题（主指标）+ Masked 抽 50 题；
- CORE-Bench Hard 抽 20–30 题（Python 为主，含 R 若干）；
- EnvBench Python 抽 50；
- 自建 **MO-Repro-CN**：30 个国内学生常用仓库（课程/顶会热门），每个含 Windows 与 Linux 两种场景，标注成功命令与期望数值。

**指标**：端到端成功率、landmark/子步骤进度、到首次成功的时间与 token 成本、人工干预/审批次数、不安全动作数（被沙箱拦截）、数值偏差（与论文对比）、"虚假完成"率。

**基线**：① 纯 DeepSeek 问答（学生贴报错，模型答，人执行，限定轮数）；② dsh 同模型；③ MO 内核（无论文语境）；④ MO 完整版（论文+仓库解读+复现子智能体）。参考外部数：SUPER 16.3%、CORE-Hard 原 21%。

**用户研究**：12–20 名研究生，组内交叉设计（问答 vs MO，各 2 个仓库，限时 90 分钟），记录完成率、耗时、NASA-TLX 负荷、事后理解测验（能否解释修复原因），并收集访谈。

## 6. 可复用模块（只读查看 /workspace/mo-ak，HEAD 5a72616）

| 需要 | 现有 | 位置 |
|---|---|---|
| 隔离执行（含 Windows） | 内核沙箱 bwrap/landlock/seatbelt/windows/docker、runner、policy | `apps/api/mo_api/kernel/sandbox/` |
| 审批与网络白名单 | approvals、broker、egress、network、tiers；SSE 审批流 | `kernel/permissions/`、`/kernel/approvals/stream` |
| 仓库研究入口 | `/kernel/runs`（当前只读） | `kernel/runs.py`、`main.py` |
| 子智能体（环境/数据/排错分工） | subagents manager | `kernel/subagents/` |
| 仓库理解/调用图/代码地图 | repo_ingest、code_understanding、mechanism/repo_map、notebook_callgraph | `services/`、`workflows/nodes/` |
| 论文检索与证据 | paper_research（含 PaperQA）、notebook_ask_papers、向量检索 | `workflows/nodes/paper_research.py` 等 |
| 复现报告 | report 管线（注意现有"仅论文报告预算耗尽" bug） | `services/report_targeted.py` |
| 上下文压缩/缓存 | compaction、稳定前缀 | `kernel/context/` |

**需新增**：可写工作区模式 + 安装类命令审批分级；环境探测工具（GPU/CUDA/Python/OS）；数据/权重下载器（HF/Zenodo/Google Drive，带大小确认）；错误分类器 + 修复知识库；"复现报告"模板（命令、日志、数值对比）。
