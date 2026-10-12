# P1-01 配置“声明即消费”检查测试

> 阶段：P1。对应：主文档 ARCH-011 第 1 步。前置：无。规模：S。

## 1. 目标

新增一个单元测试：`Settings` 的每个字段，必须在非测试的生产代码中被读取，或列入带理由的豁免表。现有未接线字段先全部豁免，**防止新增**“看似可配实则无效”的开关；后续任务（P1-02、P1-03）接线后从豁免表删除对应项。

## 2. 背景

- `Settings`：`apps/api/mo_api/config.py:32-151`，共 53 个字段（基线 `607eb98` 为 51 个；`0d74c8c` 复核为 53 个，未命中字段仍是下表 12 个）。
- 用“字段名在 `mo_api` 非测试代码（不含 `config.py`）中出现”判断，基线有 12 个字段未命中：

| 字段 | 实际情况 | 豁免理由 |
|---|---|---|
| `cors_allow_origins` | 经 `config.py:141-142` 的 `cors_origins_list` 属性使用 | 通过属性消费 |
| `sandbox_command_whitelist` | 经 `config.py:144-150` 的 `sandbox_whitelist_entries` 使用 | 通过属性消费 |
| `runtime_dir` | 只在 `get_settings` 路径转换中出现（`config.py:163`） | 待“单一运行时根”任务接线 |
| `app_env` | 未读取（`AGENTS.md` §3：不启用认证） | 预留，P3-02 使用 |
| `api_base_url` | 未读取 | 待确认是否删除 |
| `report_narrative_concurrency` | 未读取，但 README `:92`、`.env.example:63` 写了说明 | 待核实：可能是未接线配置 |
| `run_agent_live_model_tests` | 测试用环境变量 `MO_RUN_AGENT_LIVE_MODEL_TESTS` 直接读取（`tests/integration/test_agent_live_model.py:30`） | 仅测试使用 |
| `web_search_retriever` | 未读取（ARCH-011） | P1-02 接线 |
| `default_allow_web_search` 等 4 项 | 未读取（ARCH-011） | P1-03 接线 |

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/tests/unit/test_settings_consumption.py` | 测试本身 |
| `docs/context/MO_Process.md` | 完成记录，附豁免表 |

不改任何生产代码。

## 4. 逐步修改

> **提交划分**：单个提交（只新增测试，已验证）。

新建测试文件：

```python
"""Every Settings field is read by production code or listed with a reason."""

from __future__ import annotations

import re
from pathlib import Path

from mo_api.config import Settings

_PACKAGE = Path(__file__).resolve().parents[2]  # .../apps/api/mo_api

# 字段 -> 豁免理由。接线后必须删除对应条目（测试会提示）。
_EXEMPT: dict[str, str] = {
    "cors_allow_origins": "consumed via Settings.cors_origins_list",
    "sandbox_command_whitelist": "consumed via Settings.sandbox_whitelist_entries",
    "runtime_dir": "path normalization only; single runtime root is pending",
    "app_env": "reserved for auth mode (P3-02)",
    "api_base_url": "unused; decide keep or delete",
    "report_narrative_concurrency": "documented but not read; verify and wire or delete",
    "run_agent_live_model_tests": "tests read MO_RUN_AGENT_LIVE_MODEL_TESTS directly",
    "web_search_retriever": "ARCH-011: wired in P1-02",
    "default_allow_web_search": "ARCH-011: wired in P1-03",
    "default_allow_repo_clone": "ARCH-011: wired in P1-03",
    "default_allow_smoke_test": "ARCH-011: wired in P1-03",
    "default_allow_dependency_install": "ARCH-011: wired in P1-03",
}


def _production_source() -> str:
    parts: list[str] = []
    for path in _PACKAGE.rglob("*.py"):
        rel = path.relative_to(_PACKAGE)
        if rel.parts[0] == "tests" or rel.as_posix() == "config.py":
            continue
        parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def _is_read(field: str, source: str) -> bool:
    return re.search(rf"\b{re.escape(field)}\b", source) is not None


def test_every_setting_is_consumed_or_exempt() -> None:
    source = _production_source()
    missing = [
        name
        for name in Settings.model_fields
        if name not in _EXEMPT and not _is_read(name, source)
    ]
    assert not missing, (
        "Settings fields declared but never read by production code: "
        f"{missing}. Wire them, delete them, or add to _EXEMPT with a reason."
    )


def test_exemptions_are_still_needed() -> None:
    source = _production_source()
    stale = [
        name
        for name in _EXEMPT
        if name in Settings.model_fields and _is_read(name, source)
        and name not in {"cors_allow_origins", "sandbox_command_whitelist"}
    ]
    unknown = [name for name in _EXEMPT if name not in Settings.model_fields]
    assert not stale, f"remove from _EXEMPT, now consumed: {stale}"
    assert not unknown, f"remove from _EXEMPT, field no longer exists: {unknown}"
```

注意：`_PACKAGE` 的 `parents[2]` 假设文件位于 `mo_api/tests/unit/`；写完后先打印一次确认指向 `mo_api` 目录。

## 5. 不要改动

- 不改 `config.py` 与任何生产代码；不删除字段（删除需要单独决定）。
- 不用 `getattr` 字符串扫描之类的复杂规则，保持简单的单词匹配。

## 6. 测试

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_settings_consumption.py
```

再做一次反向验证：临时在 `config.py` 加一个字段 `zz_probe: int = 0`，测试应失败并列出 `zz_probe`；验证后删掉该字段。

## 7. 验收清单

- [x] 两个测试通过；临时字段能让第一个测试失败。
- [x] 豁免表每项都有理由，与 §2 表一致。
- [x] 生产代码无改动。
- [x] `MO_Process.md` 记录豁免表，并标注 `report_narrative_concurrency`、`api_base_url` 需要后续决定。

## 8. 回滚

删除测试文件。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-01：新增测试 apps/api/mo_api/tests/unit/test_settings_consumption.py，检查 mo_api.config.Settings 的每个字段都被生产代码读取，或列入带理由的豁免表。

1. 按 docs/maintenance/refactor-tasks/P1-01-settings-consumption-test.md §4 的代码创建测试：扫描 mo_api 包下除 tests/ 和 config.py 外的所有 .py 文件，按单词边界匹配字段名。
2. 豁免表 _EXEMPT 包含 12 项：cors_allow_origins、sandbox_command_whitelist、runtime_dir、app_env、api_base_url、report_narrative_concurrency、run_agent_live_model_tests、web_search_retriever、default_allow_web_search、default_allow_repo_clone、default_allow_smoke_test、default_allow_dependency_install，每项写英文理由。
3. 第二个测试检查豁免表没有过期（字段已被读取或已不存在则失败；cors_allow_origins 和 sandbox_command_whitelist 除外）。
4. 不要修改 config.py 或任何生产代码。
5. 运行该测试；再临时给 Settings 加字段 zz_probe: int = 0 验证第一个测试会失败，然后删除该字段。
6. 在 docs/context/MO_Process.md 追加记录。
```
