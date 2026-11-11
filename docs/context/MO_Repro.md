# 本地复现实验：当前实现与边界

> 2026-11-11 按当前 `feature/agent-kernel` 调用链核对。对应 R-001～R-004、F-007、F-009。本页描述本轮实现；验收数据见 [本轮记录](../testing/2026-11-11-repro-development.md)。旧调查与计划中的目标数字不作为验收证据。

## 入口与审批

新界面 `/repro` 使用来源快照流程：预览 → 确认导入 → 生成计划 → 批准计划 → 显式执行。计划创建仅扫描声明文件、探测环境，不执行仓库脚本或调用模型。执行后仍由现有 Agent kernel 驱动。

| 接口（实际前缀 `/repro`） | 行为 |
|---|---|
| `POST /sources/preview` | `{path}` 预览服务主机目录，或 `{repo_url}` 获取 HTTPS 仓库后预览 |
| `POST /sources/import` | `{preview_id, manifest_hash}` 确认内容，返回 `source_id` |
| `POST /runs` | `source_id` 创建 `awaiting_approval` 计划；可附 `verification_target` |
| `POST /runs/{id}/plan/approve` | 校验 `{plan_version, plan_hash}`，只变为 `approved` |
| `POST /runs/{id}/execute` | 同一版本/hash 显式执行，数据库原子领取执行权 |
| `POST /runs/{id}/plan/revise-environment` | `{plan_version, plan_hash}` 核对工作区 `.venv`，创建新版待审批 attempt，不运行解释器 |
| `GET /runs`、`GET /runs/{id}`、`GET /runs/{id}/report` | 读取列表、详情和已保存报告，不补生成 |
| `GET /runs/{id}/steps/{step_id}/logs/{stream}` | 读取哈希匹配的已完成日志；缺失、变化或尚未落定返回错误 |
| `GET /runs/{id}/bundle` | 导出来源/环境/目标/命令、文件变化索引、报告、限量且校验通过的日志 |
| `POST /runs/{id}/continue` | 活动会话追加一轮；历史只允许确认尚未开始工具的过期执行权生成新 attempt |

兼容：旧 `repo_url` 创建入口仍保留原先的自动准备/启动语义，新界面不走该入口。不要把旧接口误认为新的计划审批契约。

批准绑定源快照、解释器及其哈希、目标、版本和授权摘要。相同目标可在 setup/smoke/experiment 中执行一次，无须因阶段名不同重复批准；其他命令、安装、下载和长任务仍走独立审批。执行前再次核对源内容。诊断模式拒绝执行、网络及写入工具。

## 来源与环境兼容性

- `sources.py` 导入独立副本，不执行原目录。不支持 UNC、特殊文件及链接；拒绝目录联接点变化。Windows 文件读取核对实际句柄路径；POSIX 逐级使用不跟随链接的目录句柄。预览与复制之间的内容变化使导入失败。
- 默认上限 128 MiB、10,000 个目录/文件条目、64 层目录。排除版本控制目录、虚拟环境、缓存、已知凭据文件、权重文件等；不是任意文件内容的秘密扫描器。HTTPS 只用公网 DNS、固定解析地址、禁凭据、禁重定向、禁子模块的 Git 获取。大小检查作用于检出文件；Git 网络传输尚无独立字节硬上限。
- `planner.py` 静态解析递归 requirements/constraints、PEP 508 marker/extras、pyproject 与 setup.cfg；保留版本上界、可选依赖、项目子目录、manifest hash、未解析内容和已证明的声明冲突。不执行动态 setup.py。
- `probe.py` 包括宿主 Python，实际启动获取版本，过滤 WindowsApps 等无版本候选。环境按完整版本约束选择；实际执行前还经同一沙箱运行固定的解释器版本探针。
- `profiles.py` 提供 `python-readme`、`python-tests`、`python-ml-cpu` 候选配置、命令模板和不支持原因。这是静态适配，不等于安装器求解、wheel 可用性或 CPU ML 实测。
- 当前固定目标绑定已存在的解释器。另行批准的命令创建/安装工作区 `.venv` 后，服务端返回 `can_revise_environment` 时可生成新版计划。此操作核对源快照与虚拟环境指纹，保留旧记录、封存旧 attempt；新版本重新批准并显式执行才启动解释器。重用原工作区以避免移动虚拟环境失效，解释器与环境变化使授权失效。仅当前进程已暂停且可确认状态的运行开放该入口，不自动修改全局环境。

## 执行与证据

2026-11-11 合并前补验：执行目录独立传入各沙箱后端，bwrap/Docker 的工作目录与已批准目标一致，工作区权限范围不随目录改变。本进程列表与重启后的历史列表均保留验证等级，避免把 README 示例验证显示为完整复现。同一轮的提醒、收尾和模型错误恢复共用次数、估算费用和时间额度；费用按响应返回的 usage 记账，达到停线后不再发起新请求，单次响应仍可能跨过估算停线，不能当作供应商账单硬限额。

`run_and_verify` 支持互斥的 `argv` 与兼容 `cmd`，`cwd` 是独立的仓库内路径。结果分别记录执行 outcome、退出码、验收 checks 和 verified；非零退出只有明确预期匹配才可通过。超时、取消、拒绝和执行器失败不产生正向目标证据。

`contracts.py` 固定目标类型为 `readme_example | test_suite`，包括来源文件、文件/行引用、命令、工作目录、预期退出码、可选实验设置、输出断言与指标。指标保留单位、容差，可用 `stdout_line` 明确抽取无标签的数值行。名称匹配不会把 `train_accuracy` 自动当作 `accuracy`。

`verification.py` 将实测值绑定步骤、stdout 行号、日志路径/hash；`compare_results` 从有效 `observation_id` 获取实测值，并使用已批准目标的参考值。模型手填数值、无关 exit 0、变更来源、损坏日志、不可比设置均不能升级为目标成功。结论依据契约而非阶段名称；界面将 README 成功显示为“示例已验证”，不会宣称论文训练已复现。

最终报告再次从已批准目标与通过验证步骤的 observation 重建对照表，不使用模型漏填或设置不匹配的中间行。缩减规模说明会保留，后续省略该字段不能抹去降级理由。历史报告不因新代码读取而被重写。

正常命令执行时，受限长度的 stdout/stderr 前缀持续落盘；完成、超时或取消后原子保存最终内容/hash。注入凭据的命令为避免写入未脱敏秘密，只在结束时保存遮盖后的日志；进程崩溃可能没有该类命令的部分输出。目录越界和日志文件被替换会拒绝读写。

论文指标通过已有 `notebook_paperqa.ask_papers(service, notebook_id, ...)` 接入，区分无绑定来源、检索失败和无指标。只有与启用分块、原文数值和来源 ID 匹配的引用才保留；提取候选不能自动升级成已批准实验目标。本轮未进行真实论文指标验收。

## 历史、恢复与导出

迁移 `0020_repro_checkpoints` 在原 0017 复现表之上保存完整公开快照、追加报告版本、执行 owner/heartbeat/checkpoint。数据库事务不跨模型/网络等待。lease 为 30 秒、每 10 秒续约；GET 只投影状态，不写修复。

重启后详情/报告可读。日志缺失或哈希变化通过 `unavailable_evidence` 和 `evidence_notice` 显示，保留当时结论但不假装文件仍可核查。旧 0017 索引只能恢复原来记录过的字段，报告依赖原工作区文件时不能保证文件丢失后仍有全文。

历史恢复仅开放过期的 `claimed`（尚未进入工具边界）：原子封存旧执行权，创建新的已批准 attempt，仍需显式执行。`tools_started` 后无法确认旧进程和命令结果的运行拒绝自动恢复；通用训练断点、已完成步骤跨进程复用尚未实现。

资料包只遍历记录中的证据，不打包工作区、密钥、依赖或权重；附上源文件路径/哈希差异。每份日志最多 256 KiB，总日志最多 2 MiB；被遮盖的导出日志同时记录原始/导出 hash，避免把处理后的内容冒充原始日志。

## 开源参考

本轮核对 [DeepSeek Harness `fcc0ad46`](https://github.com/deepseek-ai/deepseek-harness/tree/fcc0ad462172522aaf5c93a7b2e01f6b9f0b0159) 的 `packages/interaction/user-approval/src/index.ts`、`packages/plan/plan-mode/src/index.ts`、`packages/llm/llm-retry/src/index.ts`：借鉴窄范围授权、持久状态与可取消重试的设计分工。没有引入其运行时或复制源码。MO 保持“批准不执行”的产品契约，并更新现有内置指南，删除过时的固定 Python/CUDA 版本和自动切镜像建议。
