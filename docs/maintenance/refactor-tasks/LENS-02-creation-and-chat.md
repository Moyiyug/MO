# LENS-02 新建原子性与 Chat 运行快照

> 前置：LENS-01。依据：[设计 §3.3～5](../2026-10-21-notebook-lens-design.md#33-新建原子性)。PRD：F-016/F-017/P-010，保留 R-001～R-004。规模 M，2a/2b/2c。后端路径相对 `apps/api/mo_api/`。

## 1. 目标

创建时复制全局默认，Chat 接收时冻结视角；审批、重试、重启与幂等重复使用原快照。刷新后能查看当前/历史轮次实际采用的视角。

## 2. 背景

`AgentRepository.create_conversation` 自行 commit，先创建后补设置不是原子操作。`accept_user_message` 先检查幂等消息，再持久 turn。runtime 的 settings_prompt 在历史前，不能把 lens 加在这里；已有 model_context 冻结机制应复用。

## 3. 涉及文件

`services/conversation_service.py`、`storage/agent_repository.py`、`agents/runtime.py`、`services/notebook_service.py`（仅必要读取接口）、新 `services/notebook_lens.py`（快照解析/固定说明纯函数）、`models/agent.py` 的 MessageAcceptedResponse/ConversationMessage/Conversation，相应 router/SSE 投影最小改动。测试：`unit/test_learning_preferences.py`、`test_conversation_service.py`、`test_agent_notebook_runtime.py`、`test_agent_runtime.py`、`integration/test_conversations_api.py`、`test_conversation_sse.py`。禁止自建第二套消息结构。

## 4. 步骤与提交

- [ ] 2a 失败测试：全局缺省/显式三档创建结果、改全局后旧本不变、创建中设置写失败整事务回滚。service 解析默认，将初始设置传给 repository，与 conversation 一次 commit，revision 1。
- [ ] 搜索所有 create_conversation 调用，确保生产入口都经过创建默认语义；测试直接建旧无设置本时要显式说明它是兼容 fixture。
- [ ] 2b 写 accept/replay 测试：新 turn.continuation.preference_snapshot 存 `{schema_version:1,lens:...}`；settings 读取与接受在同事务内。幂等命中先返回原 turn；fingerprint 仍只反映用户请求，不纳入服务器当前 lens。
- [ ] 实现 `parse_lens_snapshot` 与 `render_lens_instruction`；missing/空对象为旧 balanced，schema 1 严格校验，非法非空快照/未知版本报 PREFERENCE_SNAPSHOT_UNSUPPORTED，零模型调用。只读历史非法快照投影 null；旧冻结 model_context 原样，不往历史补块。明确本轮要求、level/length/format/evidence/approval 优先级。
- [ ] 在当前 turn 的既有可变冻结尾块中附 lens；工具循环/审批恢复取原快照。不得在 `_model_messages` 每次动态读取当前 notebook.lens 重建当前或历史块。
- [ ] 覆盖切换发生在接受之后、模型之前以及审批等待期间，均保留原 lens；下一条新 turn 用新值。模拟服务重启/新 repository 和 runtime 后继续。
- [ ] 2c 接收响应和 ConversationMessage 提供只读 preference_snapshot，message.accepted 事件同值；Conversation 的 GET 提供 active_turn_preference_snapshot，首 token 前/审批等待刷新可读。历史本页按 turn IDs 批量查，不 N+1；全部从 continuation 投影，旧/非法快照为 null，不用当前设置冒充历史，不把 lens 作为模型可传参数。
- [ ] 运行 §6、testmon，审阅与提交；为前端明确字段的唯一位置和类型。示例提交：`LENS-02: atomic notebook defaults`、`LENS-02: frozen chat lens`、`LENS-02: expose persisted lens metadata`。

## 5. 不要碰

不重构前 200 消息读取、其他偏好的前缀位置、技能路由/工具清单/recipe；不改用户请求内容或审批状态机；不因全局设置变化修改旧本；保存不调用模型。

## 6. 测试

至少：新默认复制、失败回滚、显式旧本均衡、旧幂等 key 切 lens 后仍 reused、接受/设置并发、一轮多工具、暂停恢复、重启、旧冻结块字节不变、下一轮生效、历史投影和 SSE 刷新一致。

```powershell
apps/api/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_learning_preferences.py apps/api/mo_api/tests/unit/test_conversation_service.py apps/api/mo_api/tests/unit/test_agent_notebook_runtime.py apps/api/mo_api/tests/unit/test_agent_runtime.py apps/api/mo_api/tests/integration/test_conversations_api.py apps/api/mo_api/tests/integration/test_conversation_sse.py
```

完整最终请求字节在 07 验证，本任务先验证生产生命周期与冻结值。测试不得只断言 helper 返回值。

## 7. 验收

- [ ] 所有创建入口同事务，所有新轮接收入口快照一致。
- [ ] 幂等重发/审批恢复/重启不受后来设置影响，历史未回写。
- [ ] 前端可用持久字段展示真实快照；高风险工具照旧审批。

## 8. 回滚

回退调用链但保留 continuation/meta 新字段，旧代码忽略未知字段；不删对话、消息或审批数据，不执行 destructive reset。

## 9. Grok Build 提示词

```text
实施 LENS-02，按 2a/2b/2c 完成创建原子性、Chat 接收快照和持久响应投影。注意 accept_user_message 幂等指纹不能含当前 lens；lens 只能进当前冻结尾块。先失败测试再实现，跑 §6 与 testmon，审阅并本地提交；继续 INDEX。
```
