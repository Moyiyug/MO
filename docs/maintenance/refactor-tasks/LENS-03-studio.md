# LENS-03 Studio 快照与讲解重点

> 前置：LENS-01、02 公共快照接口。依据：[设计 §4～5](../2026-10-21-notebook-lens-design.md#4-三类运行快照)。PRD F-016/F-017。规模 S～M，3a/3b。路径相对 `apps/api/mo_api/`。

## 1. 目标

六种已有 Studio 产出使用开始时的关注视角；优先打磨学习指南与核心原理。设置改变不重跑、不改写已有笔记。

## 2. 背景

`services/notebook_studio.py::start` 已将 settings 写入 note.meta，run 的 customization 是可变尾部。公共资料块使用现有中性排序，不能因风格调整变成另一套检索。

## 3. 涉及文件

`services/notebook_studio.py`、`services/notebook_lens.py`、必要 `models/notebook.py` 的只读元信息；`tests/unit/test_notebook_repo_studio.py`、`integration/test_notebooks_api.py`。不新增 kind 或 exporter。

## 4. 步骤与提交

- [ ] 3a 写 start 后切设置、同一 note 内部重试/重启仍旧值、新生成新 note 用新值的行为测试。沿用 meta.settings.lens 并存 meta.preference_snapshot={schema_version:1,lens:...}，两值保持一致；missing 旧 note 兼容 balanced，非法非空快照报安全错误且不调模型，历史内容不改。
- [ ] 所有 HTTP/Agent facade Studio 入口在接收时走同一个快照路径。生成途中保存偏好不得创建新 job 或取消原 job。现有失败按钮也会 start 新 note，按“按当前设置重新生成”处理；不新增按原设置重试接口。
- [ ] 3b 在每类写作 customization 的尾部调用公共 lens renderer；共享资料头/引用规则/类型 schema 不变，不把 lens 合并进 request.focus。
- [ ] engineering 的 study_guide/principles 优先“问题→职责/机制→取舍→必要实现证据”；balanced/implementation 用同一资料展示不同展开。保留无证据时的缺口表达，不编造替代方案为项目事实。
- [ ] glossary/quiz/faq/call_paths 保留原有结构、答案与路线正确性；lens 只能改变解释层次，不能生成不同的正确答案或伪造调用顺序。
- [ ] 运行 §6/testmon、审阅，本地提交 `LENS-03: snapshot Studio lens` 和 `LENS-03: tailor Studio explanations`。

## 5. 不要碰

不加第七种工程实践产出、docx、来源类型；不改 `_NEUTRAL_PRIORITY`、STUDIO_SHARED_CHARS 或 rank/collect_context 的 query；不重写历史 note。

## 6. 测试

```powershell
apps/api/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_notebook_repo_studio.py apps/api/mo_api/tests/integration/test_notebooks_api.py
```

断言六类使用冻结值；start/完成间切 lens 无影响；重试/新进程恢复/旧 meta；重新生成创建新 note；保存调用模型数为 0；引用校验仍拒绝未知 S 标签。07 验证最终序列化和材料哈希，08 验证真实文字效果。

## 7. 验收

- [ ] 六种原功能 schema 与引用不变；两种重点产出覆盖三档。
- [ ] 中途切换/重试/重启/旧 note 行为符合设计；无新增资料召回。

## 8. 回滚

回退提示尾块调用，保留 note.meta，不能删除产出或批量改 meta。

## 9. Grok Build 提示词

```text
实施 LENS-03，仅接通六种已有 Studio 的启动快照和动态尾部视角要求。重点学习指南/核心原理，不增 kind、不改公共资料与检索。按 §6 做行为测试并运行 testmon，审阅、本地提交后继续 INDEX。
```
