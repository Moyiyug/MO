# MO 操作指南

> 2026-09-21。安装、配置、命令和部署步骤统一维护在[根 README](../README.md)及[env 示例](../.env.example)，本文只描述操作与排障。默认入口已是 Agent/Task 双工作台。

## 1. 首次体验

按 README 安装并启动 API/Web。可先不填模型密钥，只检查 health 与界面；要浏览离线研究数据，可设 `DEMO_MODE=true` 后重启 API，再访问 `/tasks`。也可通过 API 文档显式调用 `POST /api/demo/seed`。当前前端没有独立 seed 按钮。

离线样例包含任务、产物、证据和兼容报告。不要把样例行文质量或 DONE 状态等同于真实模型/论文/仓库链路验收；`DEMO_MODE` 不会阻止新 Agent 消息和新任务访问外部服务。

## 2. 固定研究任务

1. 打开 `/tasks/new`，填写研究目标、输出语言、可选论文 URL；仓库可填 0–5 个，留空时自动发现。
2. 逐项检查权限；点击创建后生成计划。PlanMode 的 GitHub 发现与执行阶段的网络资料检索是不同能力。
3. 在计划页确认候选仓库（执行前 1–5 个）、回答澄清、审阅步骤/风险/权重，再批准计划。
4. 批准后显式开始执行。工作流页显示节点与事件，遇到 `waiting_user` 处理审批；不要刷新页面后重复创建任务来代替恢复。
5. 执行完成后按需查看 Artifacts、Evidence、Comparison 和 Report。报告进度来自服务端持久阶段；等待模型不等于失败。
6. 检查 claim 标签、证据与质量阻断。定向再生成需要反馈并创建新版本；确认/导出遵守后端门禁。

任务列表 `/tasks` 支持打开、重开和允许的删除；EXECUTING 任务不可删除。重开创建新任务；replan 修改执行计划，二者不要混淆。旧 `/history` 只重定向到任务列表。

## 3. Agent 对话

从 `/agent/new` 发送问题，系统创建持久会话并转到 `/agent/:conversationId`。工具结果可链接到固定任务、证据和报告。审批卡片应先审阅后确认；聊天文字不能代替 Task 计划批准或高风险审批。

笔记本输入区的「关注：… ▾」只改变之后新的一轮、新的 Studio 笔记，或重新规划后的引导学习。进行中的一轮会标出「本次使用」。设置页的同一选项只作为以后新建笔记本的默认，不改已经存在的笔记本。保存还没确认时，先不要开始新的一轮；已经在跑的回答、重试和推进可以继续。引导学习里点「重新开始」会放弃当前路线，掌握度还在，需要再点规划才会按新视角开始。

失败时先看安全错误和恢复动作；传输失败不等于任务不存在。页面重连通过 API/SSE 对账，重试应复用界面提供的幂等请求，不手工连续重复提交。

## 4. 报告和证据版本

- `/tasks/:taskId/report?version=N` 阅读指定 snapshot；旧版缺少 reader-ready 字段时显示兼容提示。
- 从文章跳转证据会携带 `reportVersion`、`section` 及相关 claim/evidence/relationship。历史模式只展示指定版本引用，不能混入最新证据。
- 非 pending 关键 claim 必须有 evidence；缺少 run log 的复现判断只能是静态评估。
- 关键门禁优先于总分；诚实且边界清楚的 insufficient 结论可以确认，兼容/不完整 draft 不能确认。
- GET 只读取，不触发生成；生成、再生成、确认均通过显式操作。

## 5. 常见问题

| 现象 | 核对与处理 |
|---|---|
| 前端连接失败 | API 是否启动；`apps/web/.env` 的 origin 是否浏览器可达、无 `/api`/尾斜杠；CORS 是否包含前端 origin；改 env 后是否重启/重建 |
| health 正常但模型失败 | health 不探测供应商；只读 capabilities 只能显示配置/非空 key。核对四个角色对应 profile 与凭据，真实 ping 需要授权且可能计费 |
| 改 JSON default_routes 没变化 | 生产绑定来自 `MODEL_ROLE_*`；改角色后重启 API |
| GitHub 候选为空 | 核对网络、token 是否失效、star 阈值、发现开关；可手工填 repo_urls；RAG 内置值不能当实时结果 |
| 改 DEFAULT_ALLOW_* 没变化 | 当前字段未接入创建任务；在界面/请求 permissions 中明确设置 |
| 改 WEB_SEARCH_RETRIEVER 没变化 | 当前 adapter 未读取，按上游的 RETRIEVER/TAVILY 配置核对 |
| 大仓库失败/证据少 | 检查 Git、网络与 include/exclude；字节上限针对 digest，不限制 clone。轻量回退可能仅保留 README，需要保留 pending/limitation |
| 切 embedding 后索引异常 | 旧索引维度可能不兼容；先备份，再在单独维护范围迁移/重建，不删除业务数据尝试碰运气 |
| 报告进度停顿 | 查看持久阶段与安全错误；模糊付费阶段可能 needs_review，不能靠盲目重跑强制越过门禁 |
| 服务器对象路由刷新 404 | 静态托管配置 SPA fallback；代理 API 保留 `/api` 并关闭 SSE 缓冲 |

开发验证见[测试上下文](context/MO_Backend_Testing.md)，发布与恢复见[运维手册](operations/MO_RELEASE_REMEDIATION_RUNBOOK.md)，完整资料见[文档索引](README.md)。
