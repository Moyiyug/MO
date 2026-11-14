# 前端改造离线验收样本

本目录是合成数据，不含真实用户内容、密钥或运行证据。用于前端分阶段改造的离线验收。测试覆盖范围以各阶段验收记录为准，样本存在不代表该阶段已经通过，也不能代替 S6 的真实用户研究。

- `scenarios.mjs`：普通/开题/归档会话、长回答、来源与长笔记、20 步复现、受阻计划、缺证历史、60 条历史、报告草稿、网络设置和错误样本。
- `installOffline.mjs`：现有 Playwright Page 的回调。可传 `{ baseURL }` 指定回环地址前端，默认 5174；兼容原 5174/5175。8000 端口的后端请求全部由样本处理。未配置读取返回 404，写入默认 503，外部资源请求拒绝，不回退真实后端。
- `layoutChecks.mjs`：现有 Playwright 工具回调，检查 32 种面板组合，每种在 390/1024/1440px 渲染，并逐一切换窄屏面板。
- `stateGallery.tsx`：12 种真实共享反馈组件的离线画板。
- `readingSamples.mjs`、`readingGallery.tsx`：同文完整/未闭合流式帧、四来源引用、50/75/100 字符代码与宽表格。
- `eventReplay.mjs`：只替换会话 EventSource 的受控事件回放，其他请求仍受离线拦截保护。
- `notebookFlows.mjs`：创建失败/成功、重命名失败、导入部分失败、笔记延迟保存的合成响应。
- `learningFlows.mjs`：长题干、长术语、调用路径、引导学习、设置冲突与记忆确认失败。
- `proposalFlows.mjs`：五阶段、待确认实验条件、契约保存和派生任务响应；仅在当前自动化 Page 内改变样本。
- `reproFlows.mjs`：复现状态、来源预览、60 条分页历史、设计修订、请求回执和完整日志；请求幂等的真实持久化保证另由后端集成测试验证。
- `reproRecords.mjs`：重复命令的不同指标、无指标的失败输出、日志缺失/校验失败、允许/拒绝与无返回的授权历史，以及局部目标通过、整体受阻和历史证据失效。数值、日志和报告均为合成内容。
- `taskFlows.mjs`：长目标、澄清、候选、独立批准/执行、重复和乱序工作流事件。
- `researchFlows.mjs`：产物与报告版本、历史和当前证据差异、对比及四种报告质量状态。
- `settingsFlows.mjs`：十个设置分区的只读和可编辑数据、假密钥、网络检测、记忆及偏好版本冲突。
- `checks/`、`runChecks.mjs`：可选浏览器检查，不新增依赖。复用机器已经安装的 Playwright 包和 Chromium；命令不会安装或下载。

## S2/S3 浏览器复跑

先启动当前工作区前端（本轮端口 5176），API 地址为 `http://127.0.0.1:8000`，无需启动真实后端。指定机器上**已有**包的 package.json 和浏览器可执行文件，仓库根运行：

```powershell
node apps/web/tests/fixtures/frontend-redesign/runChecks.mjs --playwright-package '<已有 Playwright 的 package.json 绝对路径>' --browser-executable '<已有 Chromium 可执行文件绝对路径>' --base-url http://127.0.0.1:5176 --case reading-gallery
```

S4/S5 场景使用同一执行器，并传 `--output-dir output/playwright/frontend-s4-s5`，避免覆盖上一阶段记录。`--source-revision <受测提交>` 将版本写入结果；源码或样本未提交时应在验收报告中明确说明。各阶段实际执行的 case 和结果以对应报告为准。

`--case` 可选：`foundation-check`、`shared-states`、`shared-surfaces`、`shared-targets`、`stale-repro`、`reading-gallery`、`reading-touch`、`citation-return`、`citation-resize`、`stream-reading`、`stream-reopen`、`layout-matrix`。`shared-targets` 和 `reading-touch` 加 `--touch`；它是浏览器触控仿真，不能代替真机。

笔记本和学习检查：`notebook-create`、`sources-discover`、`sources-batch`、`discover-freshness`、`discover-submit`、`studio-drafts`、`studio-operations`、`studio-recovery`、`studio-conversion`、`notebook-touch`、`learning-guided`、`learning-cards`、`learning-touch`、`settings-memory`、`settings-late-save`、`settings-lost-save`、`guided-hint-recovery`、`guided-unknown-recovery`、`learning-unknown-recovery`。开题检查：`proposal-stages`、`proposal-contract`、`proposal-conflict`、`proposal-task-return`。`notebook-touch` 和 `learning-touch` 必须加 `--touch`。这些场景的显式操作会产生被拦截的写请求，必须逐项核对结果文件，不能统一要求写入为零。`studio-operations` 导出的是拦截器生成的固定合成 Markdown，只检查文件名与内容；`discover-freshness` 等待应用的五秒新鲜期后，合成一次浏览器可见性变化以触发正常读取。实施过程中的覆盖状态以验收记录为准。

引导学习的迟到结果补充检查：`guided-delayed-confirmation` 验证重新提交前已读到原批改结果时不再重复评分；`guided-confirmed-failure` 区分明确失败与评分已保存、后续提示失败。

开题补充检查：`proposal-entry --touch` 检查示例、原生深度单选、组合输入和切页后立即搜索；`proposal-map --touch` 检查独立概念列表、迟到答题归属和16/28正文；`proposal-touch --touch` 检查五阶段进度与契约的十个触控表面；`proposal-unknown` 检查保存/派生丢失回执后的只读核对。契约文字保存使旧检查失效，不增加发布版本；派生才创建冻结版本，夹具按实际服务链处理。

整体复核补充：`guided-mode-drafts` 检查目标/答案和未知请求在学习方式往返后保留；`learning-remount-recovery` 检查返回Studio、重新打开测验/术语后的本地答案与未确认记录保护；`learning-pending-reentry` 将原请求延迟到再次打开后才中断，检查等待与未知状态连续保留；`proposal-advance-recovery` 分别检查正常推进与跳过的回执丢失、核对失败和成功。四项均为离线行为回归，预期写请求分别为7（含6次模式设置）、3、3、2；导航和只读核对不得增加业务写入。

`glossary-guided-review` 从已有术语卡第2张、已翻面的位置返回Studio，再从学习总结开始仅含一张薄弱卡的新复习；应显示该卡正面，不能继承旧位置而显示已完成，预期写请求为0。学习笔记会在当前工作区保留；检查可见笔记请使用 `.mo-nb-note-open:visible` 并等待该表面出现，不能把隐藏的保留节点当成当前笔记。

结果与截图保存到 `output/playwright/frontend-s2-s3/`；退出非 0 表示检查失败，页面异常或未配置读取也会使检查失败。可加 `--source-revision <受测提交>`，结果同时记录该版本与 UTC 时间；有未提交源文件时须另记录实际差异。逐项查看 `pageErrors`、`writes`、`unmatched`。流式模式切换样本允许两次被拦截的设置 PATCH，其他写请求必须符合该场景预期。代码复制检查截获传给剪贴板的文字，不读取系统剪贴板。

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

这套拦截只作用于当前自动化 Page；直接在手机/另一个浏览器打开相同网址不会自动得到离线保护。真机须另有已接管请求的测试站点或隔离测试后端。原生输入与真机步骤见 [S0/S1人工复测清单](../../../../../docs/testing/2026-11-13-frontend-s0-s1-manual.md)、[S2/S3人工复测清单](../../../../../docs/testing/2026-11-13-frontend-s2-s3-manual.md) 和 [S4/S5人工复测清单](../../../../../docs/testing/2026-11-13-frontend-s4-s5-manual.md)。
