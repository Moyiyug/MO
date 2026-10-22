# LENS-07 最终请求缓存布局与检索不变量

> 前置：LENS-02～06。依据：[设计 §5](../2026-10-21-notebook-lens-design.md#5-prompt-与检索边界)。PRD F-016/F-017/R-003。规模 M，7a/7b。路径相对 `apps/api/mo_api/`。

## 1. 目标

用生产请求和恢复路径的确定性证据证明：视角差异只在授权动态尾部，稳定前缀/历史不变，召回材料相同，引用与审批不退化。

## 2. 背景

DeepSeek 缓存要求请求前缀逐字节相同；fake runtime messages 尚未包含 gateway 额外 system/tools。当前已有 prompt cache layout 测试可扩展，不应用“字符串包含 lens”代替最终请求比较。

## 3. 涉及文件

`tests/unit/test_prompt_cache_layout.py`、`test_report_prompt_cache_layout.py`、`test_agent_notebook_runtime.py`、`test_notebook_repo_studio.py`、`test_notebook_guided.py`、`test_notebook_repo_ranking.py`；必要新 `tests/unit/test_lens_request_invariants.py`。实际 vendor 请求构造/假 transport 的 fixture；功能缺陷只回到 02/03/04 对应尾块修复。默认不改生产 gateway。

## 4. 步骤与提交

- [ ] 固定来源顺序/勾选、问题、其他全部设置、history、skill、recipe、工具 schema。三档分别从真实 runtime/service 到 gateway，transport 捕获实际序列化请求，不发送网络。
- [ ] 7a 比较第一 system、tools/schema、稳定来源块、已存在历史消息的 UTF-8 字节及 role/工具配对完全相同；验证第一个差异只在本轮授权尾块。不能先把 lens 差异从整包任意删除再声称通过。
- [ ] 一轮多工具、下一轮切 lens、审批暂停恢复、新进程加载分别捕获请求；旧冻结块逐字节重放，恢复的当前块仍旧 lens，新轮才出现新值。
- [ ] 7b Studio 六 kind 与 Guided 七阶段验证公共头部和当前动态尾块边界；阶段各自原格式保持。与固定任务 report 的共享前缀测试一起回归，不更换 REPORT_SHARED_PREFIX 默认。
- [ ] 以真实检索函数或确定性 fixture 捕获 query、排序后的 chunk IDs、证据正文 SHA256。lens 三档必须一致；不得用只 mock 固定列表的断言证明生产层没有把 lens 拼进 query。
- [ ] 证据缺口/恶意来源/显式用户覆盖问题下，引用校验和事实标签/审批仍生效。保存操作模型/检索调用计数为 0。
- [ ] 失败定位具体请求区段和代码，修复后跑受影响路径，再审阅提交 `LENS-07: verify request prefix and retrieval invariants`。脱敏摘要记录长度/哈希/首差异位置，不把真实提示/来源日志入库。

## 5. 不要碰

不降低引用门禁，不人为填充 prompt 冲缓存指标，不重排消息破坏工具配对；不改其他偏好前置位置、首轮缓存重构、model/provider 或全局网关；确需共享网关改动先记录理由并扩大本地测试，不顺手实施。

## 6. 测试

```powershell
apps/api/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_prompt_cache_layout.py apps/api/mo_api/tests/unit/test_report_prompt_cache_layout.py apps/api/mo_api/tests/unit/test_lens_request_invariants.py apps/api/mo_api/tests/unit/test_notebook_repo_ranking.py
```

同时点名重跑本次修复影响的 Chat/Studio/Guided 文件，提交前 testmon。若没有必要独立新建 invariants 文件，将上述用例放入已有文件并把实际命令同步到本任务，不能留下引用不存在文件的验收记录。

## 7. 验收

- [ ] 最终请求稳定区字节一致，动态尾部可定位；历史/恢复保持。
- [ ] 检索 query/IDs/正文哈希三档相同；保存零模型/检索。
- [ ] 不宣称某个命中率百分比保证；真实缓存 telemetry 留到 08 脱敏记录。

## 8. 回滚

回退本次错误的尾块接线和新增测试变更时保留原有断言；不能为了回滚删除有价值的不变量。

## 9. Grok Build 提示词

```text
实施 LENS-07，捕获实际 gateway/vendor 序列化请求，比较稳定区与历史的字节；三视角检索 query/排序 chunk IDs/正文哈希必须相同。fake model.messages 或 contains 检查不够。修复具体缺陷、点名本地回归/testmon、审阅提交，继续 INDEX。
```
