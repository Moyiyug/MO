# 关注视角验收说明

日期：2026-10-22。分支 `codex/notebook-focus-lens`。基线是 master `6ffa94f`。没有 push，没有合并到 master。

## 实现

三档只有 `engineering`、`balanced`、`implementation`。没有全局记录时读作 engineering、revision 0，GET 不写库。新建笔记本在创建事务里复制当时的全局默认。笔记本缺 `lens` 时读作 balanced。PATCH 带 `expected_revision`；没变化不写、不增加 revision；过期是 409 `SETTINGS_CONFLICT`，不自动重试。归档写入是 409 `NOTEBOOK_ARCHIVED`，读取仍返回已保存视角。迁移 `0009_lens_preferences` 在 `0008_guided_learning` 之后，不改写旧 settings JSON、消息、笔记或掌握度。

对话、六种 Studio、引导学习的 PLAN / TEACH / CHECK / GRADE / HINT / REVEAL / ASIDE 都冻结同一份快照。视角句子只在本轮尾部。共享前缀的第一处差异仍是视角值。检索 query、排序和正文哈希不随视角变化。保存设置不调用模型和检索。

## 提交

- `970de6b` LENS-01: preference schema and migration
- `6f94691` LENS-01: versioned preference APIs
- `4b43418` LENS-02: freeze the lens at create and chat accept
- `bac7743` LENS-03: snapshot Studio lens and tailor the tail
- `3be6bb0` LENS-04: persist guided lens and use it across phases
- `b6beee1` LENS-05: shared lens selector
- `0a46543` LENS-05: global creation default UI
- `a1fa0c9` LENS-06: patch notebook settings and show the frozen lens
- `85ef96d` LENS-07: verify request prefix and retrieval invariants
- `b415ff6` LENS-08: validate browser and lens quality
- LENS-09 文档提交见本文件所在提交

## 离线门禁

命令在仓库根或 `apps/web` 执行，输出在本机临时目录 `lens-09-backend.txt` 与 `lens-09-frontend.txt`。下面的数字只来自这次输出。

后端：

- testmon `-n 2` 第一次退出码 1：xdist 报 gw0/gw1 收集不一致。没有删 `.testmondata`。
- 接着的串行 testmon：2 failed，107 passed，156 deselected，144.03s。失败只有下面两条 Windows 环境用例。
- 再跑一次 testmon `-n 2`：只重跑了这两条，2 failed，28.07s。
- 快速层 `-m "not slow and not live_model" -n 4`，并 ignore `test_gpt_researcher_adapter.py`：2 failed，3092 passed，1 warning，1242.81s。`test_research_worker.py::test_isolated_switch_calls_the_client_and_skips_the_env_swap` 这次没有失败，只带出 langchain-community 的弃用警告。
- 全量离线结果写在本文末尾补上的「全量」一节。

前端：

- `npm run test:contracts`：53 pass，1 fail。失败是 `tests/m4.test.mjs` 用 jiti 加载 `workflowStore.ts` 时解析不了 `@/features/workflow/useElapsed`。该 import 来自 master 上的 `ede7d0a`，这次分支没有改这个文件。
- `npm run test:unit`：135 files，816 tests passed。
- `npm run lint` 复跑：5 errors，2 warnings。关注视角快切没有新增 error。存量是 `AgentComposer.tsx:294` 的卡片高度 effect、`router.tsx` 与 `SettingsView.tsx` 的 react-refresh 导出、`useElapsed.ts:45` 的 effect setState，以及 `TaskListView.tsx` 的 2 个 warning。后四个文件相对 master `6ffa94f` 没有 diff。
- `npm run build`：退出码 0。Vite 提示有超过 500 kB 的 chunk，这是原有警告。

两条 Windows 失败与这次 diff 无关：

- `test_api_key_settings.py::test_persisted_encrypted_with_private_permissions`：期望文件模式 `0o600`，Windows 上是 `438`。
- `test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only`：`os.setpriority` 在 Windows 上不存在。

`test_gpt_researcher_adapter.py` 按计划 ignore，因为本地缺 `langchain_classic`。没有为了门禁安装依赖。

## 真实模型

隔离 API `http://127.0.0.1:8765`，临时库不在业务 `runtime/`。`--dry-run` 的模型调用数是 0。fixture `lens-queue-v1` 版本 1，先过 `check_manifest.py` 再跑模型。

产品入口使用的配方：对话 `agent.turn_fast` 或 `agent.turn_thinking`；Studio `notebook.studio`；引导学习 `notebook.tutor_plan` 然后 `notebook.tutor`。角色是 `MODEL_ROLE_THINKING=deepseek-flash`、`MODEL_ROLE_FAST=deepseek-flash`。服务商没有返回缓存用量，记为未报告。

最终保留的样例：对话 14、Studio 6、引导学习 3。四项分数都至少 1，总分至少 7/8。第一轮里「资料不足」被答成不安全，并出现过百万级吞吐；共享尾句补上「资料没写的机制、数值、并发保证和吞吐不要写成事实」后再跑这些样例。其中均衡档的缺口题还写过 CPython 原子性，所以这一题又跑了一次，第二次没有这个说法，也没有吞吐数字。引用都落在已导入的来源标签上。原始回答不入库。

前缀不变量：对话共享前缀 SHA256 `284476f287361aa79270079706c31479319055a5fe01443c3367b56e56121e08`，三档第一处差异在视角值。这次又跑过 `test_chat_vendor_requests_share_prefix_until_the_lens_value`，通过。

## 浏览器

隔离前端 `http://127.0.0.1:5178`。1440、768、390 没有横向溢出。方向键、Home、End、Esc 可用。409 保留草稿。超时显示「保存结果待确认」并锁住新运行。流式时「本次使用」保持接收时的视角，刷新后仍在；下一问才用新视角。失败笔记的「按当前设置重新生成」另建笔记，旧笔记快照和正文哈希不变。引导学习重试保持原会话和原快照；重新开始只放弃路线，掌握度还在，不自动开新路线。

同一套隔离服务上又走了一次创建对照，页面错误数是 0。全局为 implementation 时新建的 `69438205138f45039bf2cb8d52cb6eca` 显示「关注：实现细节」。设置页改成均衡并保存后，刷新这个笔记本仍然是实现细节。之后新建的 `67283db3186c4f7bb1ba5cbfdc9e6327` 显示「关注：均衡」。

两个空库分别启动 API（端口 8771，不是业务库）。两次启动的第一次 GET 都是 `{"lens":"engineering","revision":0}`。PATCH 均衡后都是 `{"lens":"balanced","revision":1}`。第二次空库启动不会带上第一次写入的值。

## 独立复核

对照的是这次命令输出和临时目录里的样例摘要，不是任务清单上的空勾。

- 创建、CAS、归档读取和零模型保存：串行 testmon 与快速层都没有这些用例的失败。
- 快照和七个引导阶段、六种 Studio：LENS-02 到 LENS-04 的提交还在，快速层 3092 通过且没有新的笔记本失败名。
- 请求字节：LENS-07 提交记录了前缀哈希；本轮尾句改动后，点名的前缀用例通过。
- 真实效果：`lens-live-summary.txt` 与最后一次 `samples.jsonl` 一致；缺口题的最终文本写的是资料不足，不是「不安全」。
- 没有把 `.env`、密钥、业务库或 `docs/prompt/素材/` 放进提交。

## 限制和回滚

不声称缓存命中率。全局水平、长度、导师模式仍只读。发现来源、第七种 Studio、论文来源都没做。回滚是 revert 本分支上的 LENS 提交，不 reset，不清业务库。

## 全量

`pytest -q -ra -m "not live_model" -p no:cacheprovider -n auto --ignore=apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py`

退出码 1。2 failed，3134 passed，1 warning，908.81s。失败仍是 `test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only` 和 `test_api_key_settings.py::test_persisted_encrypted_with_private_permissions`。没有其他失败。`test_research_worker.py::test_isolated_switch_calls_the_client_and_skips_the_env_swap` 这次通过，只留下 langchain-community 弃用警告。
