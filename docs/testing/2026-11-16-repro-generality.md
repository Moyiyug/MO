# 复现入口泛化：交付与验证

日期：2026-11-16。对应 IR-03/04/07、F-007/F-009、R-001/R-003。延续用户要求，重点修复实际入口阻断，使用受影响用例，不扩大到全量 CI 或安全专项。

## 问题与修改

旧自动准备只能识别少数 README Python 示例，并要求顶层 print 同行带预期输出注释；脚本不能带参数、包内相对导入会拒绝、未确认第三方导入就不提出目标。项目虽然已有测试配置探测，但未接到自动目标发现。

本次将“验证目标是否有依据”和“环境是否准备完成”分开：

- README 支持带字面参数脚本、本地模块命令、明确的 Output/输出段落，保留来源行范围。修复 `--label="hello world"` 被拆成多个参数的问题。
- 有界追踪普通包、src 布局、相对导入、子模块；未知依赖列为待核对条件，未安装不等于不能制定计划。
- 无明确 README 输出时，从仓库选择含断言的 pytest/unittest 测试；识别本地 TestCase 继承与 NumPy 测试断言。测试较多的 pytest 文件可缩到一个明确节点，避免因用例数量直接拒绝。
- 测试目标由框架真实摘要验收，非零通过数量才可接受；零测试、全部跳过、失败、截断不能判成功。unittest 的 stderr 同样保存并核查哈希，失效证据不再回传为有效结果。
- 计划卡展示通过条件、依赖与布局提醒。开题技能说明同步，准备、批准、开始仍分别使用原有流程。

## 公开仓库检查

将同一份公开仓库快照分别交给 master `8c27d4b` 的原发现函数和本次实现，没有人工填写目标。仓库下载后只读分析；仅 SimPy 做实际执行。

| 仓库与固定版本 | 改动前 | 改动后 | 实际执行边界 |
|---|---|---|---|
| [MABWiser](https://github.com/fidelity/mabwiser/tree/b104071351d532aae977955d19b83872a9c1b1e3) | needs_input | 自动提出 `tests/test_random.py`，unittest，绑定 20 个来源文件 | 列出 joblib/numpy/pandas/scipy/sklearn 待核对；未安装或运行，不能声称复现成功 |
| [NumPy Financial](https://github.com/numpy/numpy-financial/tree/031ed55d322b7aad57311b9d63b589c79df942a1) | needs_input | 自动提出 `test_financial.py::TestFinancial::test_decimal_with_when`，pytest，绑定 4 个来源文件 | 未执行；依赖与项目编译仍需准备 |
| [SimPy 公开镜像](https://github.com/simpx/simpy/tree/9ba33ff8e8f23391f27572d03e4fe874bbf5f12c) | needs_input | 自动提出 `tests/test_timeout.py`，pytest，绑定 14 个来源文件 | **5 passed，退出码 0，框架摘要校验通过** |

SimPy 实跑使用已有 Python/pytest，手工将 PYTHONPATH 指向其 src 并关闭全局 pytest 插件自动加载；没有安装依赖。这证明自动发现的入口可运行，不证明平台已全自动安装环境。记录保存在本机忽略目录 `runtime/generality-smoke/results.json` 与 `simpy.stdout.txt`。该目录也保留比对脚本与仓库快照，未将上游代码入库。

## 自动化验证

Windows、Python 3.13、已有依赖，无付费模型调用。部分初次受限运行停在 Windows asyncio 本机 socket 初始化；允许回环后完成。新功能的代表用例先确认旧实现失败再实现。

仓库根目录，统一设置 `PYTHONUTF8=1`、`LITELLM_LOCAL_MODEL_COST_MAP=True`：

```powershell
apps/api/.venv/Scripts/python.exe -m pytest -o addopts='' -q -p no:cacheprovider apps/api/mo_api/tests/unit/repro/test_minimum_validation.py apps/api/mo_api/tests/unit/repro/test_minimum_generalization.py apps/api/mo_api/tests/unit/repro/test_test_acceptance.py apps/api/mo_api/tests/unit/repro/test_framework_evidence_view.py apps/api/mo_api/tests/unit/repro/test_evidence_contract.py apps/api/mo_api/tests/unit/kernel/test_profiles.py apps/api/mo_api/tests/integration/test_proposal_repro_skill.py apps/api/mo_api/tests/integration/test_repro_lifecycle_api.py
```

**96 passed，135.57 秒**。随后引号参数修复单独重跑 `test_minimum_generalization.py`，结果记录见下方最终补验。

```powershell
apps/api/.venv/Scripts/python.exe -m pytest -o addopts='' -q -p no:cacheprovider -m 'not live_model' --confcutdir=apps/api/mo_api/tests/unit/repro apps/api/mo_api/tests/unit/repro/test_test_validation.py
apps/api/.venv/Scripts/python.exe -m pytest -o addopts='' -q -p no:cacheprovider apps/api/mo_api/tests/integration/test_repro_generalized_journey.py
```

入口扫描涵盖布局、继承、断言、范围和较大文件节点选择。完整链路 **3 passed，18.12 秒**：两种框架实际 CPU 子进程通过；全部跳过、退出码零的场景仍判未验证。包含来源导入、自动计划、批准、显式执行、日志与新服务实例读历史；模型使用固定工具响应，不冒充真实 LLM 工具选择验收。

`apps/web`：

```powershell
npm.cmd run test:unit -- src/features/repro/ReproPlanPanel.test.tsx
node.exe node_modules/eslint/bin/eslint.js src/features/repro/ReproPlanPanel.tsx src/api/repro.ts
npm.cmd run build
```

构建通过，保留原大 chunk 提示；最终页面用例与 ESLint 结果见补验。没有新增依赖或数据表。

最终补验：入口扫描 **31 passed，退出码 0**（纯静态用例排除无关共享 conftest，避免其退出等待）；引号参数及 README 执行 **6 passed，10.81 秒，退出码 0**；前端计划卡 **21 passed**，指定文件 ESLint 退出码 0。最终 `git diff --check` 通过。构建后仅补充了重复提示过滤，前端用例与 ESLint 已覆盖该修订。

## 仍有限制

这是一轮 Python 入口与验收兼容性修复，不是任意研究项目自动完成的承诺。Notebook、动态生成测试、复杂 shell、缺少运行依据的脚本、GPU/分布式与跨语言工程仍需专门支持。静态导入分析不是完整依赖求解，动态导入和编译扩展可能需执行阶段诊断；真实模型能否正确准备环境尚未验收。示例或测试通过只代表所选范围，不等于论文指标复现或研究假设成立。
