# P2-05 拆分超大模块与“代码生成规范文档”

> 阶段：P2。对应：主文档 ARCH-016。前置：P2-01（策略表）、P0-09（CI）；**报告模块拆分**（`reader_report_pipeline.py`、`reader_report_llm.py`、`reader_report_renderer.py`、`reader_report_validation.py`）还要求 P1-17～P1-19、P1-22、P1-24 已合入，避免与证据账本/比较表接线冲突。规模：M（工具 2 个提交）+ 若干个“一次只拆一个文件”的小提交。
> 原则：**只搬代码，不改逻辑**；每次只拆一个文件；旧导入路径通过再导出保持可用。

## 1. 目标

1. 生成式规范文档：`scripts/gen_spec_docs.py` 从代码生成 `docs/generated/task-state-machine.md`（Mermaid 状态图）和 `docs/generated/execution-policy.md`（策略表），CI 用 `--check` 校验无漂移。
2. 模块大小棘轮：`scripts/check_module_size.py` + 基线 `scripts/module_size_baseline.json`；新文件不得超过 800 行，基线中的大文件只能变小。CI 运行。
3. 按配方逐个拆分 18 个超过 800 行的模块，目标 ≤ 800 行。
4. `docs/context/MO_Backend.md:337`、`:370` 的超长段落改为“要点 + 链接到生成文档”。

## 2. 背景

当前（`0d74c8c` 复核，行数未变）超过 800 行的后端模块（不含测试）。**P1 会让其中几个变大**（P1-17/18/19/22/24 向 `reader_report_pipeline.py` 加约 300–400 行；P1-18/P1-22 向 `reader_report_llm.py` 各加一个阶段客户端），因此 `scripts/module_size_baseline.json` 必须在执行本任务时用脚本**现场生成**，不要照抄下表；P1 新增模块（`evidence_ledger.py`、`evidence_gate.py`、`claim_stance.py`、`method_comparison_*.py` 等）都应 ≤ 800 行，若超出先报告。

| 文件 | 行数 |
|---|---|
| `services/reader_report_pipeline.py` | 3029 |
| `services/reader_report_validation.py` | 2857 |
| `services/report_service.py` | 2043 |
| `services/reader_report_llm.py` | 1973 |
| `services/execution_service.py` | 1656 |
| `workflows/nodes/repo_ingest.py` | 1564 |
| `storage/repositories.py` | 1370 |
| `services/report_budget.py` | 1354 |
| `storage/repo_ingest_repository.py` | 1241 |
| `services/report_generation_failure.py` | 1135 |
| `adapters/model_gateway/gateway.py` | 1017 |
| `services/repo_index_policy.py` | 977 |
| `services/artifact_builders.py` | 975 |
| `storage/vector_store.py` | 922 |
| `services/report_v3_regeneration.py` | 898 |
| `storage/report_v3_repository.py` | 858 |
| `storage/agent_repository.py` | 858 |
| `services/report_chapter_support.py` | 832 |

- 任务状态机：`services/state_machine.py:22` `ALLOWED_TRANSITIONS: dict[TaskStatus, set[TaskStatus]]`。
- 策略表：P2-01 的 `services/execution_policy.py`（`RULES`、`ALL_ACTIONS`、`REPAIR_BUDGET_SCOPE`）。
- CI：P0-09 的 `.github/workflows/ci.yml`（hygiene 作业）。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `scripts/gen_spec_docs.py` | 生成/校验 |
| 新建 `docs/generated/task-state-machine.md`、`docs/generated/execution-policy.md` | 生成结果（入库） |
| 新建 `scripts/check_module_size.py`、`scripts/module_size_baseline.json` | 棘轮 |
| `.github/workflows/ci.yml` | hygiene 作业加两步 |
| 被拆分的模块 | 每个文件单独提交 |
| `docs/context/MO_Backend.md` | 改为链接 |

## 4. 逐步修改

### 提交 1：生成文档（已用当前代码验证输出正确）

`scripts/gen_spec_docs.py`：

```python
"""Generate docs/generated/*.md from code. --check exits 1 when files drift."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from mo_api.services.state_machine import ALLOWED_TRANSITIONS  # noqa: E402

OUT = ROOT / "docs" / "generated"
HEADER = "<!-- 由 scripts/gen_spec_docs.py 生成，请勿手改。修改代码后运行 python scripts/gen_spec_docs.py -->\n\n"


def task_state_machine() -> str:
    lines = [HEADER, "# 任务状态机\n\n", "```mermaid\nstateDiagram-v2\n"]
    for src in sorted(ALLOWED_TRANSITIONS, key=lambda s: s.value):
        for dst in sorted(ALLOWED_TRANSITIONS[src], key=lambda s: s.value):
            lines.append(f"  {src.value} --> {dst.value}\n")
    lines.append("```\n")
    return "".join(lines)


def execution_policy() -> str:
    from mo_api.services.execution_policy import ALL_ACTIONS, REPAIR_BUDGET_SCOPE, RULES

    lines = [HEADER, "# 报告恢复策略表\n\n", f"本地修复额度作用域：`{REPAIR_BUDGET_SCOPE}`。规则按顺序匹配，先匹配者生效。\n\n",
             "| 顺序 | 类别 | 失败码 | issue_codes | 可选动作 | 重试模式 | 需确认扣费 |\n|---|---|---|---|---|---|---|\n"]
    for index, rule in enumerate(RULES, 1):
        ack = "总是" if rule.ack_always else ("扣费未知时" if rule.ack_from_charge else "否")
        lines.append(
            f"| {index} | {rule.category} | {', '.join(sorted(rule.codes | rule.data_codes))} | "
            f"{', '.join(sorted(rule.issue_codes))} | {', '.join(rule.user_actions)} | {rule.retry_mode} | {ack} |\n"
        )
    lines.append(f"| - | charge_unknown | MODEL_OUTCOME_UNKNOWN, UNKNOWN_LEGACY 或扣费未知 | | {', '.join(ALL_ACTIONS)} | user_approved | 是 |\n")
    lines.append(f"| - | other | 其它 | | {', '.join(ALL_ACTIONS)} | user_approved | 否 |\n")
    return "".join(lines)


DOCS = {"task-state-machine.md": task_state_machine, "execution-policy.md": execution_policy}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    drift = []
    for name, build in DOCS.items():
        path = OUT / name
        content = build()
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                drift.append(name)
        else:
            OUT.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    if drift:
        print("generated docs drift: " + ", ".join(drift) + " (run python scripts/gen_spec_docs.py)")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

运行 `apps/api/.venv/bin/python scripts/gen_spec_docs.py` 生成两个文件并提交；`--check` 应返回 0。

### 提交 2：模块大小棘轮

`scripts/check_module_size.py`：

```python
"""Fail when a backend module grows past its budget. Baseline entries may only shrink."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "apps" / "api" / "mo_api"
BASELINE = Path(__file__).with_name("module_size_baseline.json")
LIMIT = 800


def sizes() -> dict[str, int]:
    result = {}
    for path in sorted(PKG.rglob("*.py")):
        rel = path.relative_to(PKG).as_posix()
        if rel.startswith("tests/") or "/__pycache__/" in rel:
            continue
        result[rel] = sum(1 for _ in path.open(encoding="utf-8"))
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write-baseline", action="store_true")
    args = parser.parse_args()
    current = sizes()
    if args.write_baseline:
        big = {k: v for k, v in current.items() if v > LIMIT}
        BASELINE.write_text(json.dumps(big, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return 0
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    errors = []
    for rel, lines in current.items():
        budget = baseline.get(rel, LIMIT)
        if lines > budget:
            errors.append(f"{rel}: {lines} lines > {budget}")
    if errors:
        print("module size check failed:\n  " + "\n  ".join(errors))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

运行 `--write-baseline` 生成基线（18 项）。之后每次拆分完成，重新运行 `--write-baseline`，使基线随之下降（只允许变小：评审时检查基线 diff 只有减少或删除）。

`.github/workflows/ci.yml` 的 hygiene 作业追加：

```yaml
      - name: Generated spec docs are up to date
        run: python scripts/gen_spec_docs.py --check
      - name: Module size ratchet
        run: python scripts/check_module_size.py
```

（`gen_spec_docs.py` 需要导入 `mo_api`，若 hygiene 作业没有安装后端依赖，把第一步放到 backend 作业里，用 `.venv` 的 Python。）

### 之后：一次拆一个文件的配方

对目标文件 `X.py`（建议顺序：`reader_report_validation.py` → `reader_report_llm.py` → `reader_report_pipeline.py` → `report_service.py` → 其余）：

1. 列出顶层定义：`rg -n "^(def|class|async def) |^[A-Z_]+ =" apps/api/mo_api/services/X.py`。按主题分组（例如 validation 中的“切句”、“锚点校验”、“指纹”、“问题汇总”），每组目标 300–700 行。把分组写进提交说明。
2. 查找测试中的 monkeypatch：`rg -n "monkeypatch.setattr\(.*X[\"'.]" apps/api/mo_api/tests` 与 `rg -n "mo_api.services.X\.\w+" apps/api/mo_api/tests`。**被 monkeypatch 的名字，若它的调用方也在同一组，则整组一起搬；否则这个名字留在原文件。**
3. 新建 `X_<主题>.py`，把该组代码原样剪切过去（包括它独占使用的私有常量与辅助函数），补上需要的导入。
4. 在原文件顶部加显式再导出，保持旧路径可用：

```python
from .X_sentences import (  # noqa: F401  re-exported for existing imports
    split_narrative_sentence_spans,
    split_narrative_sentences,
)
```

5. 避免循环导入：新模块只能导入原文件中**不依赖新模块**的名字；遇到循环就把共享的小函数一起搬到新模块，或放到新的 `X_common.py`。
6. 运行全量离线测试；通过后 `python scripts/check_module_size.py --write-baseline`，单独提交（提交信息：`refactor(X): move <主题> to X_<主题>.py (no behavior change)`）。
7. 一个文件降到 ≤ 800 行后，再开始下一个文件。

### 文档

`MO_Backend.md:337`、`:370` 两段：保留 3–6 条要点，其余替换为指向 `docs/generated/execution-policy.md`、`docs/generated/task-state-machine.md` 与对应源码的链接。不要删除生成文档无法表达的事实（例如崩溃窗口语义），把它们改成短列表。

## 5. 不要改动

- 被搬动代码的任何逻辑、名字、签名、默认值。
- 测试文件（除非仅修改导入路径，且必须在提交说明中列出）。
- 不同时拆两个文件；不在拆分提交里夹带修复。

## 6. 测试

```bash
apps/api/.venv/bin/python scripts/gen_spec_docs.py --check
apps/api/.venv/bin/python scripts/check_module_size.py
apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
```

每个拆分提交前后测试数量与结果必须一致（对比 `pytest -q` 末行）。

## 7. 验收清单

- [ ] 生成文档入库，`--check` 在 CI 中运行。
- [ ] 棘轮在 CI 中运行，基线只减不增。
- [ ] 每个拆分提交只搬代码，测试结果一致。
- [ ] 报告相关模块全部 ≤ 800 行（可分多个 PR 完成）。
- [ ] `MO_Backend.md` 超长段落已改为要点 + 链接。

## 8. 回滚

每个拆分提交独立，可单独 `git revert`；生成文档与棘轮脚本可直接删除。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P2-05：生成式规范文档 + 模块大小棘轮 + 逐个拆分超大模块。只搬代码，不改逻辑。
详细内容见 docs/maintenance/refactor-tasks/P2-05-split-modules-and-generated-docs.md。

第 1 步：照抄 scripts/gen_spec_docs.py，运行生成 docs/generated/ 下两个文件，确认 --check 返回 0。提交。
第 2 步：照抄 scripts/check_module_size.py，运行 --write-baseline 生成基线；在 ci.yml 加两步检查。提交。
第 3 步（每次只做一个文件，从 apps/api/mo_api/services/reader_report_validation.py 开始）：按文档 §4 “配方”分组、查 monkeypatch、剪切到新模块、在原文件显式再导出、跑全量测试、更新基线、单独提交。一个文件降到 800 行以内再做下一个。

约束：不改任何逻辑、名字和签名；不改测试断言；不同时拆两个文件；循环导入时按配方第 5 条处理，处理不了就停下来报告。
每步运行：apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
```
