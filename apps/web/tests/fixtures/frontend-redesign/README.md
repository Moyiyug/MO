# 前端 S0/S1 离线验收样本

本目录是合成数据，不含真实用户内容、密钥或运行证据。用于 2026-11-13 的 S0/S1 回归；后续阶段所需全部状态尚未实现。

- `scenarios.mjs`：普通/开题/归档会话、长回答、来源与长笔记、20 步复现、受阻计划、缺证历史、60 条历史、报告草稿、网络设置和错误样本。
- `installOffline.mjs`：现有 Playwright 工具的回调。先拦截所有请求，只允许本机前端 5174/5175；8000 端口的后端请求全部由样本处理。未配置读取返回 404，写入默认 503，外部资源请求拒绝，不回退真实后端。
- `layoutChecks.mjs`：现有 Playwright 工具回调，检查 32 种面板组合，每种在 390/1024/1440px 渲染，并逐一切换窄屏面板。

## 复跑

复用项目已有依赖，不需要安装 Playwright 或新增 e2e 脚本。

1. 在 `apps/web` 启动开发前端，端口 5174，`VITE_API_BASE_URL=http://127.0.0.1:8000`。不启动真实后端；端口 8000 的请求必须先由拦截器接管。
2. 用现有 Playwright 工具读取 `installOffline.mjs`，移除开头的 `export default ` 后作为 `browser_run_code_unsafe` 的函数回调执行。它自行加载合成模块并打开开题页。
3. 用同一 Page 执行检查。数据、控制项与请求日志在工具端的 `page.__frontendAcceptance`，不是应用状态。
4. 布局检查可分批设 `page.__frontendAcceptance.layoutRange = [0, 4]`，之后 `[4, 12]`、`[12, 20]`、`[20, 28]`、`[28, 32]`，每次执行 `layoutChecks.mjs` 的回调。所有批次总计 96 条几何记录，结果累积在 `layoutResults`。
5. 保存结果和截图到仓库被忽略的 `output/playwright/frontend-redesign/`。回调抛错即该次失败；只测页面总宽度不足以排除内部面板零宽，须保留各面板尺寸。

常用控制项：

| 项目 | 值 / 含义 |
|---|---|
| `controls.approvalRead` | 200 或 503；待处理许可读取 |
| `controls.approvalDecision` | 200、503、404、409、`'timeout'`；决定结果 |
| `controls.approvalItems` | `null` 默认复现详情有一张许可；`[]` 无许可；数组为指定许可 |
| `controls.continueResult` | 200、503、`'timeout'`、`'responseLost'` |
| `controls.acceptedContinue` | 合成服务接受计数；200 和 responseLost 各递增一次 |
| `writes` | 捕获的写请求路径、方法和内容；仅含合成输入 |
| `unmatched` | 未配置的读取；需判断是否影响正在验收的场景 |

切换错误模式后重新打开对应详情，以清除上一个浏览器组件内存状态。比较每次提交前后的 `writes.length`；GET 核对不得增加写请求。`responseLost` 会推进合成运行的 rounds/status 后中断响应，下一场景应把 `data.run.status` 恢复为 `needs_user`、rounds 恢复为 1。

路由示例：`/agent/fx-notebook`、`/proposals/fx-proposal`、旧 `/agent/fx-proposal?version=1#contract`、`/repro/fx-run`、`/repro/fx-blocked`、`/repro/fx-historical`、`/tasks/fx-task/report`、`/settings/network`。

SSE 样本发送一次后结束，页面会按原策略重连；总连接构造数增加不等于重复订阅。应检查同时存活数量与离开清理。模拟失败也会出现预期的浏览器网络错误。

这套拦截只作用于当前自动化 Page；直接在手机/另一个浏览器打开相同网址不会自动得到离线保护。真机须另有已接管请求的测试站点或隔离测试后端。原生输入与真机步骤见 [人工复测清单](../../../../../docs/testing/2026-11-13-frontend-s0-s1-manual.md)。
