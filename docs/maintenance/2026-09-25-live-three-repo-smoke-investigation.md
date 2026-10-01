# 2026-09-25 三仓库真实流程烟测调查

> 2026-10-01：这是当时的调查记录。报告收口已合并到 master（PR #2，`7cd1ebc`）。本文描述的脚本和恢复行为若与当前代码不一致，以当前代码和 `MO_Process.md` 为准。

## 结论与范围

本次只创建并执行了一个具备出站网络权限的正式烟测任务 `2b3f06027bd348d8967d8ca18c6be67d`；此前受限网络中的任务 `ef3c04d97c824ed0a5d87f5cafb0b6d7` 在候选发现阶段停止，未开始执行。正式任务从 15 个候选中选定 TensorFlow、PyTorch、Keras，完成 PlanMode 澄清、候选确认、计划批准和显式执行。权限中允许公开仓库克隆与网络研究，关闭仓库内 smoke test 和依赖安装，任务资源上限为 120 分钟。

**验收结果：未通过。** 只有 Keras 建成 RepoCard；TensorFlow、PyTorch 的摄取结果为 `INGEST_RESULT_UNKNOWN`。对比节点因有效仓库不足 2 个而跳过。报告恢复后 `report_writer` 失败，任务终态 `FAILED`，报告版本数为 0。因此既没有三仓库对比，也没有最终报告。[最终状态记录](../../output/smoke-live-image-framework-1790268773.json)、[首次正式运行日志](../../output/smoke-live-image-framework-1790266448.log)、[恢复运行日志](../../output/smoke-live-image-framework-1790268574.log)。

## 发现的问题

| 阶段 | 现场证据 | 判断 |
|---|---|---|
| 候选发现 | 受限网络内 GitHub 连接报 Windows 套接字权限错误；发现接口返回 0 候选及 `All connection attempts failed`。同一机器放宽网络限制后的只读 GitHub 请求返回 200，第二次计划得到 15 个候选。 | 首次停点属于运行环境出站网络限制。脚本保留了“三仓库不足则失败”的门禁。 |
| 仓库摄取 | 检查点的 `errors` 分别记录 TensorFlow 与 PyTorch 为 `INGEST_RESULT_UNKNOWN`；两者诊断日志均到 Git clone 阶段后退出，未生成摄取记录或 RepoCard。Keras 形成 1 张卡片。 | 底层 Git 错误被归为通用安全码，现有材料不能确认是超时、传输失败还是其他克隆异常。按星数选库使本次选中了两个很大的仓库：[TensorFlow 元数据](https://api.github.com/repos/tensorflow/tensorflow)、[PyTorch 元数据](https://api.github.com/repos/pytorch/pytorch) 的 `size` 字段分别为 1,387,521 和 1,595,606；体量可能增加失败概率，但这仍是推断。 |
| 部分成功继续 | `repo_ingest.py` 只在零张卡片时整体失败；本次 1/3 建卡后继续。事件 27 明确显示“仓库不足 2 个，跳过对比”。 | 产品任务可继续生成单仓报告，但不满足本次三仓对比。脚本现已在最终判定要求 3 个已选仓库均有 RepoCard。 |
| 网络研究编码 | 原 API 进程标准输出为 GBK；GPT Researcher 的报告生成使用流式响应并直接打印文本，连续出现 `gbk codec can't encode character`，且组件做了多次模型重试。API 以 `PYTHONIOENCODING=utf-8` 重启后，同一任务从检查点恢复，网络研究节点完成。 | GBK 标准输出与流式文本不兼容是本次错误的直接原因。重启导致该节点重新研究一次；日志可见两次研究阶段成本约 $0.034635 与 $0.034605，**不是完整供应商账单**。重启后检索仅抓到 0 页，研究质量仍需独立审查。 |
| 报告生成与恢复 | 首次 `report_writer` 打开 `GENERATION_INTERNAL_ERROR` 恢复中断，未保存报告版本。报告阶段表仅有大纲候选、定稿和修复的完成记录；操作行仍为 `running`，无法从安全码反推初始异常。脚本原先用空 body 调 `/execute`，收到 409 `explicit execute fields are required`；补齐任务返回的执行上下文后，API 接受恢复执行，随后事件 33 报 `execute context not registered for task ...` 并转 `FAILED`。 | 空请求是脚本契约错误，已修复。最终失败是产品恢复路径缺陷：`ExecutionService._schedule_report_recovery` 直接调用 `_stream_graph`，而常规 `_run` / `_resume` 会先 `register_context`；`report_writer` 入口调用 `get_context` 因而失败。初始 `GENERATION_INTERNAL_ERROR` 的具体根因仍未查明。 |

## 脚本改动与验证

- 候选按原有星数顺序去重后只选 3 个，不足 3 个明确失败；已有任务的选库数量也在计划阶段核对。
- 新任务 `max_runtime_minutes=120`。脚本移除固定总截止；持续 90 分钟没有状态或事件进展、API 连续不可用 60 分钟、三次相同审批错误、未知审批类型或终态时退出。
- 每次运行使用独立日志和 JSON；记录审批/轮询问题、节点事件、安全错误、仓库卡片数及报告版本。`REPORT_DRAFT` 等状态只有在 3 张已选仓库卡片与报告版本都存在时才标记烟测成功。
- 报告恢复后的 `/execute` 使用任务详情中的 `interrupt_id`、计划版本、输入指纹和稳定幂等键，仍通过正式审批与显式执行接口，不绕过状态机。
- 离线验证：`apps/api/.venv/Scripts/python.exe -m pytest scripts/test_smoke_live_image_framework.py -q -ra -p no:cacheprovider --basetemp output/smoke-test-temp6`，6 passed；真实运行的最终状态见上文。离线测试不代表真实全流程通过。

## 建议的后续切片

1. 在三仓库对比任务中，当摄取不足 2 张卡片时进入明确的 replan/等待用户，而不是继续把对比节点跳过；同时给克隆失败保存可公开的阶段、分类和耗时，避免所有未知错误收敛到一个码。
2. 为 `report_recovery` 显式执行路径补上与 `_run` / `_resume` 相同的上下文注册及清理，并增加“报告中断 → 批准 → 显式 execute → 节点恢复”的回归测试。单独追查首次 `GENERATION_INTERNAL_ERROR`；目前证据不足以归因。
3. Windows 部署将 API 标准输出固定为 UTF-8，或让 GPT Researcher 的流式输出不直接写 GBK 控制台；同时评估模型重试的费用上限。下次黄金任务可选 3 个规模更合适、仍满足研究目标的公开仓库，不以星数单独代表烟测可摄取性。

诊断时发现 Git 子进程命令行带认证头。本文和结果文件均未复制认证内容；后续应避免采集原始进程命令行，并评估是否需要轮换该 GitHub 凭据。
