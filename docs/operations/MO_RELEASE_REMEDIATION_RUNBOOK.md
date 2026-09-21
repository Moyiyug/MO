# MO 发布修复与运维手册

## 1. 目的与适用范围

本文用于 MO 邀请制科研/算法工程师预览版的部署、验收、故障处理和回滚。首个发布范围是本地或受控单用户环境中的科研仓库调研、计划审批、证据审阅、版本化科研产物、报告和 Agent 对话。

本文不把离线测试通过等同于真实模型链路通过。论文、仓库、网络检索、模型调用或付费 API 的 live 验收必须单独审批并保存脱敏结果。

## 2. 不可破坏的运行约束

1. 固定研究任务必须经过 PlanMode 和明确审批后才能执行。
2. shell、依赖安装、模型或数据下载、付费 API 等副作用必须在执行前中断并等待审批。
3. `fact`、`inference` 和 `recommendation` 必须包含有效 `evidence_ids`；证据不足时使用 `pending`。
4. Agent 只能通过 typed tools 调用 Service/API，不能直连 Repository、Adapter 或 shell。
5. 模型能力必须由 `apps/api/model_profiles.json` 与环境变量提供，业务代码不得硬编码模型名、base URL 或密钥。
6. ResearchArtifact 与报告快照采用追加版本；不得原地覆盖已确认版本。

## 3. 发布分支与版本记录

以下分支名称描述 2026-09 的历史集成；新部署使用实际选定并验证的 commit，不假设当前分支或工作区与旧候选相同。2026-09-21 文档维护仅完成离线回归和配置校准，不构成新的发布签字。

- 发布基线：`codex/reader-ready-report`。
- Agent 稳定性补丁来源：`codex/m16-frontend-rebuild` 的受控提交。
- 集成分支：`codex/release-remediation`。
- 目标分支：`master`。
- rescue 分支不参与自动合并；其中不等价提交必须逐项审阅。
- 合并、部署和回滚记录必须写明 commit SHA、数据库备份位置、测试结果和操作者。

## 4. 发布前预检

### 4.1 工作区与分支

```powershell
git status --short --branch
git worktree list --porcelain
git log --oneline --decorate -10
git diff --check
```

通过条件：

- 当前发布 commit 与验收记录一致。
- 产品代码没有未提交修改。
- `runtime/`、截图、测试输出和本地 `.env` 没有进入提交。
- 不删除或恢复来源不明的已有工作区改动。

### 4.2 配置

只检查配置是否存在和能力是否匹配，不打印密钥值：

- 根目录 `.env` 存在；新增变量已同步到 `.env.example`。
- `MODEL_ROLE_THINKING` / `MODEL_ROLE_FAST` 指向存在的 profile，所需密钥非空；默认二者可共用 Flash。名片、配方所需 JSON/tool 能力与供应商兼容性分别核对，不用旧 `reasoning=true` 搜索替代角色绑定。
- `apps/web/.env` 中的 `VITE_API_BASE_URL` 指向当前 API。
- 生产 role 绑定来自 env，不是 JSON `default_routes`；`has_api_key` 只是非空检查，真实 ping 另需授权。
- CORS 使用明确前端 origin，并置空开发 regex；前端 API origin 不带 `/api`/尾斜杠，构建后修改需重新 build。当前无内置认证/多租户，外部访问控制由受控部署入口提供。
- 数据库、checkpoint、索引和仓库目录位于 `runtime/`。
- live 测试开关默认均为 `0` 或未设置。

### 4.3 数据备份

停止 API 写入后，复制下列实际存在的文件到带时间戳的备份目录：

- `runtime/*.db`
- `runtime/*checkpoints*.db`
- `runtime/repos/`
- `runtime/indexes/`

SQLite 数据库仍有 `-wal` 或 `-shm` 文件时，不得只复制主 `.db` 文件。优先在应用停止后备份完整文件组，并记录恢复所需 commit SHA。

## 5. 确定性发布门禁

### 5.1 后端

```powershell
$env:MO_RUN_AGENT_LIVE_MODEL_TESTS='0'
$env:MO_RUN_LIVE_MODEL_TESTS='0'
$env:MO_RUN_LIVE_TASK_FLOW_TESTS='0'
apps\api\.venv\Scripts\python.exe -m pytest -q -ra -m "not live_model" -p no:cacheprovider
```

通过条件：退出码为 0，live-model 用例由 marker 明确排除（deselected）；其他 skip 必须解释；不得出现未处理后台任务异常。

### 5.2 前端

```powershell
Set-Location apps\web
npm.cmd run test:contracts
npm.cmd run test:unit -- --pool=threads --maxWorkers=2 --no-file-parallelism
npm.cmd run lint
npm.cmd run build
```

通过条件：四条命令退出码均为 0。Windows 发布机固定使用两个 worker，避免 fork worker 启动超时造成假失败。

## 6. 离线冒烟流程

使用独立临时 SQLite、checkpoint 和空模型 profile 启动 API，避免污染正式数据。冒烟必须覆盖：

1. `/api/health` 返回成功。
2. Demo seed 可重复调用，并生成与状态一致的 V3 artifact、quality 与 report snapshot。
3. UI 可以创建任务、生成计划、提交澄清和批准计划。
4. 模型 profile 不满足时，执行 API 返回 `preflight_failed`，UI 展示缺少的能力及修复动作。
5. Agent 模型配置不满足时，turn 必须进入终态并返回安全的 `MODEL_CONFIG_INVALID`；不得永久停留在 `responding`。
6. 单仓库任务不得因空 `alternatives` 被报告质量门禁永久阻断。
7. API 日志不得出现 `Task exception was never retrieved`、密钥、base URL、原始模型响应或本机敏感路径。

## 7. P0 故障处置

### 7.1 Agent 永久显示“正在回复”

**判断条件**：消息创建返回 202，但 turn 长时间处于 `accepted/running/responding`；后台日志包含未捕获的 ModelConfigError 或 ModelCallError。

**处置**：

1. 检查该 turn 的持久化状态和最后一个 conversation event。
2. 验证 runtime 将 ModelConfigError 映射为 `MODEL_CONFIG_INVALID`，将 ModelCallError 的安全 code 写入 failure envelope。
3. 重启 API，执行 startup reconciliation，将遗留 running turn 转入可解释终态。
4. 前端刷新服务端 read model，不在本地伪造成功或失败。
5. 通过一个缺失 profile 的离线用例验证输入框恢复可用、错误可见且可以重试。

### 7.2 执行只显示 `request_failed`

**判断条件**：后端返回 FastAPI `detail={code, errors}`，前端丢失嵌套错误信息。

**处置**：统一错误 envelope 或在客户端兼容读取 `detail.code`、`detail.errors`；展示缺少的 profile 能力和进入设置页的动作。不得向用户显示堆栈、路径或密钥。

### 7.3 Demo 为 DONE 但报告不存在

**判断条件**：Demo task 状态为 DONE，而 `/report/quality` 返回 409 或报告页显示尚未生成。

**处置**：Demo seed 必须创建与正式链路一致的六类 ResearchArtifact、quality evaluation 和 report snapshot。修复前不得把任务标记为 DONE。

### 7.4 PaperQA 返回空结果

**判断条件**：输入是 HTTP(S) 论文地址，日志显示 `Docs.aadd` 文件读取失败；工作流仍把空答案记录为成功。

**处置**：URL 使用 PaperQA 的 URL ingestion 接口；本地文件必须先解析为受控绝对路径并限制在授权目录。所有来源失败时节点进入失败或 pending，不得写 `failed=false`。同时验证不会误读 MO 项目自身的相对 `README.md`。

### 7.5 单仓库报告被质量门禁阻断

**判断条件**：唯一候选被选为推荐项后，DecisionMemo 的 alternatives 为空并触发 `DECISION_FIELD_REQUIRED`。

**处置**：单仓库场景把 alternatives 定义为“维持现状、换用通用实现或不采用”的决策选项，或让校验器按任务类型接受明确的“不适用”结构。不得简单关闭质量门禁。

### 7.6 模型配置绕过 ModelGateway

**判断条件**：Adapter 或 Service 设置具体模型名、provider base URL 或 key。

**处置**：业务通过 recipe ID 调 ModelGateway；上游 adapter 从角色槽解析 profile，并在 provenance 中只保存 profile ID。不要恢复 capability 优先队列；供应商字段只在 gateway/vendor 层翻译。上游库所需临时 env 覆盖必须由角色生成并恢复，不可写死模型或 key。

## 8. 真实模型验收

真实验收必须使用合成或公开数据，不访问未授权私有仓库。执行前记录允许的模型调用次数、费用上限和超时时间。

最低黄金任务：

1. 一个单仓库中文调研任务走到可确认报告。
2. 一个双仓库比较任务走到可确认报告。
3. 对一个报告 section 执行定向 depth 再生成。
4. 使用相同幂等键重复请求，确认不产生重复调用或版本。
5. 人工抽查关键主张的论文页码、代码 commit/文件/行号以及支持或反驳关系。

如果任一任务无法完成、关键 claim 无证据、成本超过批准上限或出现永久中间态，发布结论为 `NO-GO`。

## 9. 发布与观察

1. 记录发布 commit 和数据库备份。
2. 先启动 API，再检查 health，最后启动 Web。
3. 使用非管理员试用账户或等价隔离环境完成一遍黄金任务入口。
4. 发布后重点观察 turn 永久中间态、409/422 比例、模型超时、报告生成耗时、质量阻断原因和幂等冲突。
5. 日志只保留脱敏摘要；禁止记录 prompt 中的密钥、私有仓库内容和原始工具参数。

## 10. 回滚

触发条件包括：数据迁移失败、持续 5xx、Agent 大量卡死、报告证据丢失、重复模型扣费或审批被绕过。

回滚顺序：

1. 停止新任务和写入。
2. 保存当前故障日志、commit SHA 和数据库副本。
3. 将应用切回上一已验证 commit，不使用强制重写远端历史。
4. 恢复与该 commit 匹配的 SQLite/checkpoint 文件组。
5. 执行 health、Demo、Agent 失败终态和只读历史任务检查。
6. 记录事故原因、影响任务、恢复时间和需要重新执行的幂等操作。

## 11. 分支清理

合并成功后仍暂时保留 `codex/reader-ready-report`、M16 补丁分支和 rescue 分支，直到真实模型验收结束。清理前确认：

- 分支提交均为 `master` 的祖先，或已经明确判断为废弃。
- 对 rescue 分支运行 patch 等价审查。
- 工作树没有未提交产品代码。
- 需要保留的日志和设计文档已有归档。

删除分支、移除工作树或清理运行时文件属于单独维护动作，不与发布合并混在同一提交中。

## 12. 发布签字记录

每次候选版本记录以下字段：

- Release commit：
- 数据备份：
- 后端测试：
- 前端测试：
- 构建：
- 离线冒烟：
- Live 黄金任务审批与结果：
- 已知限制：
- GO/NO-GO 与责任人：

### 2026-09-08 本地集成候选记录

- Release commit：`codex/release-remediation` 合并后的 `master` 头提交；以 `git rev-parse HEAD` 的现场输出为准。
- 数据备份：本次仅使用 `runtime/audit-20260908/release-smoke-v2/` 下的隔离数据库，未改写或迁移正式运行数据，因此不适用正式数据备份。
- 后端测试：1083 passed，3 个需显式授权的 live-model 用例 skipped，0 failed；JUnit 结果位于本地忽略目录 `runtime/audit-20260908/release-backend-after-demo.xml`。
- 前端测试：契约测试 62/62，单元测试 472/472，lint 退出码 0。
- 构建：Vite production build 退出码 0，共转换 3406 modules。
- 离线冒烟：通过。`/health` 正常；Demo 重复 seed 后保持 6 类 ResearchArtifact、1 个 report snapshot，质量分 81.25，浏览器可读 8 个章节；任务可从创建推进到 `PLAN_APPROVED`；空模型配置下 Agent 进入 `failed` 并返回 `MODEL_CONFIG_INVALID`。
- Live 黄金任务审批与结果：未执行；三个 live 开关保持关闭，未产生真实模型费用或外部仓库访问。
- 已知限制：Demo 使用确定性旧版叙事 fallback，适合离线演示数据与证据链，不代表真实模型行文质量；真实论文 URL、仓库拉取、单仓库与双仓库完整执行链仍需按第 8 节验收。
- GO/NO-GO 与责任人：**本地代码集成 GO；对外邀请发布保持条件性 NO-GO，直至责任人完成真实模型黄金任务、生产数据备份和部署环境预检。**
