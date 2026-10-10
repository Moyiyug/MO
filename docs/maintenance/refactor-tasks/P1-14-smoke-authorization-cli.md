# P1-14 烟测授权文件与可执行 CLI

> 阶段：P1。对应：主文档 ARCH-004。前置：P1-12（恢复动作由描述符驱动，CLI 不再复制隐式规则）。规模：M（4 个提交）。
> 本任务的所有测试都是离线的。**第一次真实运行需要用户单独授权，不属于本任务。**

## 1. 目标

把“防止误触发付费”从“CLI 永远拒绝”改为“CLI 只接受可验证、一次性、有时限的授权文件”：

1. 授权文件 schema 与校验函数（签名、过期、nonce 一次性）。
2. `authorize` 子命令：交互式逐项确认后生成授权文件。
3. `run --authorization <file>` 子命令：校验通过才调用 `run_smoke_driver`。
4. 把脚本目录下的测试迁入 `apps/api/mo_api/tests`（目前在 `testpaths` 之外，默认不运行）。

## 2. 背景

- 脚本：`scripts/smoke_live_image_framework.py`（752 行）。`SmokeAuthorization`（`:48-70`）只能由 Python 构造；`run_smoke_driver(*, client, root, clock, authorization, session_id)`（`:218-240`）在 `authorization is None or not authorization.create` 时返回退出码 2、零请求。
- `main()`（`:696-748`）：`--evaluate`、`--status` 为离线功能；`--authorize-live` 任何值都拒绝并返回 2。
- 会话目录默认 `output/smoke-remediation`（`.gitignore:57` 已忽略 `output/`）。
- 测试：`scripts/test_smoke_live_image_framework.py`（22 个用例，用 `importlib` 按路径加载脚本，`:365-370`）。根 `pytest.ini` 的 `testpaths = apps/api/mo_api/tests`，所以默认不跑。
- 文档：`docs/context/MO_Backend.md:370` 写着“CLI 本身仍不启动真实运行。RPT-016 仍是 open”。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/services/smoke_authorization.py` | schema、签名、校验、nonce 记录 |
| `scripts/smoke_live_image_framework.py` | 子命令 `authorize`、`run`；保留旧参数行为 |
| 移动 `scripts/test_smoke_live_image_framework.py` → `apps/api/mo_api/tests/unit/test_smoke_live_image_framework.py` | 修正加载路径 |
| 新建 `apps/api/mo_api/tests/unit/test_smoke_authorization.py` | 新测试 |
| `docs/context/MO_Backend.md`、`README.md` | 用法与安全说明 |

## 4. 逐步修改

### 提交 1：迁移现有测试

`git mv scripts/test_smoke_live_image_framework.py apps/api/mo_api/tests/unit/test_smoke_live_image_framework.py`，把 `:367` 的路径改为：

```python
    path = Path(__file__).resolve().parents[5] / "scripts" / "smoke_live_image_framework.py"
```

（`tests/unit` → `tests` → `mo_api` → `api` → `apps` → 仓库根，即 `parents[5]`；写完后打印确认。）运行该文件，22 个用例应通过。

### 提交 2：授权文件与校验

`services/smoke_authorization.py`：

```python
"""Signed, single-use smoke authorization files. Pure local logic, no network."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

KEY_ENV = "MO_SMOKE_AUTH_KEY"


class SmokeAuthorizationError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code   # AUTH_SCHEMA_INVALID | AUTH_SIGNATURE_INVALID | AUTH_EXPIRED | AUTH_NONCE_REUSED | AUTH_KEY_MISSING


class SmokeAuthorizationFile(BaseModel):
    version: int = 1
    issued_by: str = Field(min_length=1, max_length=80)
    issued_at: datetime
    expires_at: datetime
    nonce: str = Field(min_length=16, max_length=64)
    task_scope: str = Field(default="new", max_length=80)       # "new" 或已有 task_id
    create: bool = True
    execute: bool = True
    confirm: bool = False
    export: bool = False
    recovery_categories: list[str] = Field(default_factory=list, max_length=8)
    logical_budget: int = Field(ge=0, le=50)
    transport_budget: int = Field(ge=0, le=50)
    time_budget_minutes: int = Field(ge=1, le=240)
    max_cost_note: str = Field(default="", max_length=200)      # 人读的费用上限说明；硬顶在 P2 之后接入
    signature: str = ""


def _key() -> bytes:
    value = os.environ.get(KEY_ENV, "")
    if not value:
        raise SmokeAuthorizationError("AUTH_KEY_MISSING")
    return value.encode()


def _canonical(data: SmokeAuthorizationFile) -> bytes:
    body = data.model_dump(mode="json", exclude={"signature"})
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def sign(data: SmokeAuthorizationFile) -> SmokeAuthorizationFile:
    signature = hmac.new(_key(), _canonical(data), hashlib.sha256).hexdigest()
    return data.model_copy(update={"signature": signature})


def new_nonce() -> str:
    return secrets.token_hex(16)


def load_and_verify(path: Path, *, now: datetime, used_nonces: Path) -> SmokeAuthorizationFile:
    try:
        data = SmokeAuthorizationFile.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError):
        raise SmokeAuthorizationError("AUTH_SCHEMA_INVALID") from None
    expected = hmac.new(_key(), _canonical(data), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, data.signature):
        raise SmokeAuthorizationError("AUTH_SIGNATURE_INVALID")
    if not (data.issued_at <= now < data.expires_at):
        raise SmokeAuthorizationError("AUTH_EXPIRED")
    if used_nonces.exists() and data.nonce in used_nonces.read_text(encoding="utf-8").split():
        raise SmokeAuthorizationError("AUTH_NONCE_REUSED")
    return data


def consume_nonce(data: SmokeAuthorizationFile, used_nonces: Path) -> None:
    used_nonces.parent.mkdir(parents=True, exist_ok=True)
    with used_nonces.open("a", encoding="utf-8") as handle:
        handle.write(data.nonce + "\n")


def to_runtime(data: SmokeAuthorizationFile):
    """Convert to the script's SmokeAuthorization keyword arguments."""
    return {
        "create": data.create,
        "execute": data.execute,
        "confirm": data.confirm,
        "export": data.export,
        "recovery_categories": tuple(data.recovery_categories),
        "logical_budget": data.logical_budget,
        "transport_budget": data.transport_budget,
        "time_budget": timedelta(minutes=data.time_budget_minutes),
    }
```

密钥只来自环境变量 `MO_SMOKE_AUTH_KEY`（用户自己设置，不写入仓库、不写入授权文件、不打印）。

### 提交 3：`authorize` 子命令

在 `main()` 中改为 `argparse` 子命令（**保留**旧的顶层参数 `--evaluate`、`--status`、`--authorize-live` 及其退出码）：

```text
python scripts/smoke_live_image_framework.py authorize --issued-by <name> [--root output/smoke-remediation]
```

交互流程（用 `input()`，测试中 monkeypatch）：逐项显示并要求输入 `yes` 确认：创建任务、执行、恢复类别、逻辑/传输调用上限、时间上限（分钟）、有效期（默认 60 分钟，最多 24 小时）、费用说明。任一项不是 `yes` → 退出码 2，不写文件。全部确认后 `sign(...)` 写入 `<root>/authorizations/<nonce>.json`，打印文件路径与过期时间（不打印签名）。

`--authorize-live <字符串>` 的提示改为：`live smoke refused: use the "authorize" subcommand to create a signed authorization file`，退出码仍为 2。

### 提交 4：`run` 子命令

```text
python scripts/smoke_live_image_framework.py run --authorization <file> [--api-base http://127.0.0.1:8000] [--root output/smoke-remediation]
```

流程：`load_and_verify` → 失败打印错误码、退出码 2、**零网络请求** → 成功则 `consume_nonce`（先消费再运行，避免中途崩溃后重放）→ 用 `httpx.AsyncClient(base_url=api_base, timeout=...)` 调用 `run_smoke_driver(client=..., root=..., clock=..., authorization=SmokeAuthorization(**to_runtime(data)))` → 以其 `exit_code` 退出。`task_scope` 不是 `"new"` 时传入对应 `task_id`（若驱动不支持指定任务，先只允许 `"new"`，其他值返回 2）。

## 5. 不要改动

- `run_smoke_driver`、`SmokeSession` 的逻辑与退出码含义。
- `--evaluate`、`--status` 的行为。
- 不在任何测试中发出真实网络请求；不实际运行 `run` 子命令对真实后端。
- 不把密钥或授权文件提交到仓库（`output/` 已忽略）。

## 6. 测试

`test_smoke_authorization.py`（monkeypatch `MO_SMOKE_AUTH_KEY`，用 `tmp_path`）：

1. 签名后 `load_and_verify` 成功。
2. 改一个字段（如 `logical_budget`）不重签 → `AUTH_SIGNATURE_INVALID`。
3. `now >= expires_at` → `AUTH_EXPIRED`。
4. `consume_nonce` 后再次校验 → `AUTH_NONCE_REUSED`。
5. 未设密钥 → `AUTH_KEY_MISSING`。
6. CLI `authorize`：monkeypatch `input` 依次返回 `yes`，生成文件可校验；任一项返回 `no` → 退出码 2 且无文件。
7. CLI `run`：无效文件 → 退出码 2，且用 `respx`（已锁定依赖）断言**零请求**；有效文件 → monkeypatch 脚本模块的 `run_smoke_driver` 为假函数，断言收到的授权预算与文件一致、nonce 已记录。
8. 旧参数：`--authorize-live x` 仍返回 2，提示含 `authorize`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_smoke_authorization.py apps/api/mo_api/tests/unit/test_smoke_live_image_framework.py
```

再按 README §3 第 1 级运行 testmon（`--testmon --testmon-forceselect -m "not live_model" -n 2`）；仅当满足第 2 级触发条件（共享基础设施、testmon 选中 >300 例或验收明确要求）时，每个任务跑一次快速层（`-n 2`）；全量由 CI 负责。

## 7. 验收清单

- [ ] 迁移后的 22 个旧测试在默认测试集中运行并通过。
- [ ] 四类拒绝路径（签名、过期、重放、缺密钥）零网络请求。
- [ ] 有效授权可驱动 `run_smoke_driver`（离线假驱动验证）。
- [ ] `MO_Backend.md:370` 与 README 更新：如何生成授权、密钥只放环境变量、首次真实运行需要用户批准。

## 8. 回滚

逐个回退提交；旧 CLI 行为（拒绝）恢复。

## 9. Grok Build 提示词

建议分 4 次粘贴。

```text
你在仓库 MO。任务 P1-14（第 N 步，共 4 步）：烟测 CLI 只接受签名、一次性、有时限的授权文件。全部测试离线，绝不发真实请求。详细代码见 docs/maintenance/refactor-tasks/P1-14-smoke-authorization-cli.md §4。

第 1 步：git mv scripts/test_smoke_live_image_framework.py apps/api/mo_api/tests/unit/test_smoke_live_image_framework.py，把加载脚本的路径改为 Path(__file__).resolve().parents[5] / "scripts" / "smoke_live_image_framework.py"，确认 22 个用例通过。
第 2 步：新建 apps/api/mo_api/services/smoke_authorization.py（SmokeAuthorizationFile 模型、HMAC 签名 sign/load_and_verify/consume_nonce/to_runtime，密钥只来自环境变量 MO_SMOKE_AUTH_KEY，错误码 AUTH_*）。写 tests/unit/test_smoke_authorization.py 的 1–5。
第 3 步：脚本 main() 增加 authorize 子命令（逐项 input() 确认 yes，否则退出 2 且不写文件；写入 <root>/authorizations/<nonce>.json，不打印签名），保留 --evaluate、--status、--authorize-live 旧行为，--authorize-live 的提示改为指向 authorize 子命令。补测试 6、8。
第 4 步：增加 run --authorization 子命令：校验失败退出 2 且零网络请求；成功先 consume_nonce 再用 httpx.AsyncClient 调 run_smoke_driver。测试 7 用 respx 断言零请求，并 monkeypatch run_smoke_driver。更新 MO_Backend.md 与 README。

约束：不改 run_smoke_driver 和 SmokeSession；不提交密钥或授权文件；不对真实后端运行 run。每步运行这两个测试文件与后端快速层测试（README §3）。
```
