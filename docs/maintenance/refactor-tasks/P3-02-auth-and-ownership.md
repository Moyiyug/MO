# P3-02 认证、数据归属与按用户费用（AUTH_MODE）

> 阶段：P3（按需）。对应：主文档 ARCH-018。前置：P1-06（Alembic）、P1-13（Problem JSON）、P2-03/P2-04（`run_calls` 聚合，用于按用户计费）。规模：L（4 个提交）。
> 默认 `AUTH_MODE=none`：行为与现在完全一致（单用户、只应绑定 `127.0.0.1`）。

## 1. 目标

1. `AUTH_MODE=none|proxy_header|oidc`，统一解析出 `Principal(id, email)`。
   - `none`：固定 `Principal(id="local")`。
   - `proxy_header`：受信任的反向代理（如 oauth2-proxy）注入的请求头（默认 `X-Forwarded-Email`）。
   - `oidc`：`Authorization: Bearer <JWT>`，用 JWKS 校验签名、`iss`、`aud`、`exp`（PyJWT 已在 `constraints.txt:175` 锁定为 2.15.1）。
2. `tasks`、`conversations` 增加 `owner_id`（迁移回填为初始管理员）；所有带 `task_id`/`conversation_id` 的接口校验归属，非本人返回 **404**（不泄露存在性）；列表接口只返回本人数据。
3. 按用户费用：`run_calls` 记录 `principal_id`，提供 `GET /api/me/usage`（P2 完成后）。
4. 未认证请求在 `proxy_header`/`oidc` 模式下返回 401（Problem JSON）。

## 2. 背景

- 现状：`AGENTS.md` §3 “`APP_ENV` 不启用认证”；CORS 允许凭据（`main.py:81-88`）。
- 路由：`routers/` 下 12 个模块共 52 个接口；任务相关路径参数名统一为 `task_id`，对话为 `conversation_id`（实施前用 `rg -n "\{(task_id|conversation_id)\}" apps/api/mo_api/routers` 核对）。
- 仓储：`storage/repositories.py:79` `TaskRepository`（`:116` `list()`、`:145` `get()`）；对话在 `storage/agent_repository.py`。
- 表：`tasks`、`conversations`（`storage/tables.py`、`storage/agent_repository.py` 中定义；用 `rg -n "__tablename__ = \"(tasks|conversations)\"" apps/api/mo_api/storage` 定位）。
- 决策令牌密钥：P1-12 `decision_token_secret`，与认证密钥同样只来自环境/密钥管理。

## 3. 要改的文件

| 提交 | 文件 | 改动 |
|---|---|---|
| 1 | 新建 `apps/api/mo_api/security/auth.py`、`security/__init__.py`；`config.py` | Principal 解析 |
| 2 | Alembic 迁移 `0005_owner_id`（在 P2-03 `0004_run_aggregates` 之后；以 `migrate current` 显示的 head 为准）；`tables.py`、agent 表；仓储 | 归属列与过滤 |
| 3 | `main.py`、各路由模块 | 依赖注入与 404 |
| 4 | `run_tables.py`、投影/写入、新路由 `routers/me.py` | 按用户费用（P2 完成后） |

## 4. 逐步修改

### 提交 1：Principal 解析

`config.py`：

```python
    auth_mode: Literal["none", "proxy_header", "oidc"] = "none"
    auth_proxy_header: str = "X-Forwarded-Email"
    auth_oidc_issuer: str = ""
    auth_oidc_audience: str = ""
    auth_oidc_jwks_url: str = ""
    auth_initial_owner: str = "local"
```

`security/auth.py`：

```python
"""Request principal. AUTH_MODE=none keeps the single-user local behaviour."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import HTTPException, Request

from ..config import get_settings

LOCAL_PRINCIPAL_ID = "local"


@dataclass(frozen=True)
class Principal:
    id: str
    email: str | None = None


@lru_cache(maxsize=1)
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True)


def _unauthorized() -> HTTPException:
    return HTTPException(status_code=401, detail="authentication required",
                         headers={"WWW-Authenticate": "Bearer"})


def resolve_principal(request: Request) -> Principal:
    settings = get_settings()
    mode = settings.auth_mode
    if mode == "none":
        return Principal(id=settings.auth_initial_owner or LOCAL_PRINCIPAL_ID)
    if mode == "proxy_header":
        value = (request.headers.get(settings.auth_proxy_header) or "").strip().lower()
        if not value:
            raise _unauthorized()
        return Principal(id=value, email=value)
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        raise _unauthorized()
    token = header.removeprefix("Bearer ").strip()
    try:
        key = _jwks_client(settings.auth_oidc_jwks_url).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token, key.key, algorithms=["RS256", "ES256"],
            audience=settings.auth_oidc_audience, issuer=settings.auth_oidc_issuer,
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
    except jwt.PyJWTError:
        raise _unauthorized() from None
    return Principal(id=str(claims["sub"]), email=claims.get("email"))
```

启动校验：`auth_mode == "oidc"` 时三个 OIDC 配置都必须非空，否则 `create_app()` 抛出明确错误。`auth_mode == "proxy_header"` 时在 README 写明：**只能部署在会剥离并重写该请求头的反向代理之后**。

### 提交 2：归属列与仓储过滤

迁移（`down_revision` 为当前 head，P2-03 合入后为 `0004_run_aggregates`；P1-16 的账本表通过 `task_id` 继承归属，**不加** `owner_id` 列，查询时按 `tasks.owner_id` 连接过滤）：

```python
def upgrade() -> None:
    for table in ("tasks", "conversations"):
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("owner_id", sa.String(), nullable=True))
            batch.create_index(f"ix_{table}_owner_id", ["owner_id"])
        op.execute(f"UPDATE {table} SET owner_id = 'local' WHERE owner_id IS NULL")


def downgrade() -> None:
    for table in ("tasks", "conversations"):
        with op.batch_alter_table(table) as batch:
            batch.drop_index(f"ix_{table}_owner_id")
            batch.drop_column("owner_id")
```

回填值固定为 `'local'`（与 `auth_initial_owner` 默认值一致）；启用认证后由管理员用 CLI 把历史数据转给真实用户：`python -m mo_api.security.assign_owner --from local --to alice@example.com`（简单的 UPDATE，两张表）。

表类加 `owner_id: str | None = Field(default=None, index=True)`。`TaskRepository`：

- 创建任务时写入 `owner_id`（在创建任务的服务/路由中把 `principal.id` 传进去；`rg -n "TaskTable\(" apps/api/mo_api --glob '!tests/**'` 找创建点）。
- `list(self, *, owner_id: str | None = None)`：`owner_id` 非 None 时加 `where(TaskTable.owner_id == owner_id)`。
- 新增 `owner_of(task_id) -> str | None`。

对话仓储同理。

### 提交 3：路由依赖

`security/auth.py` 追加：

```python
from fastapi import Depends
from sqlmodel import Session

from ..storage.db import get_engine


def require_principal(request: Request) -> Principal:
    principal = resolve_principal(request)
    request.state.principal = principal
    return principal


def enforce_resource_owner(request: Request, principal: Principal = Depends(require_principal)) -> None:
    if get_settings().auth_mode == "none":
        return
    task_id = request.path_params.get("task_id")
    conversation_id = request.path_params.get("conversation_id")
    with Session(get_engine()) as session:
        if task_id is not None:
            from ..storage.repositories import TaskRepository
            if TaskRepository(session).owner_of(task_id) != principal.id:
                raise HTTPException(status_code=404, detail="task not found")
        if conversation_id is not None:
            ...  # 对话仓储的 owner_of，同样 404
```

接入：每个路由模块的 `APIRouter(...)` 加 `dependencies=[Depends(enforce_resource_owner)]`（`demo.py`、`models.py` 这类与用户数据无关的只加 `require_principal`）。列表接口（任务列表、对话列表）在 `auth_mode != "none"` 时传入 `owner_id=principal.id`。`/health` 类接口不加认证。401/404 经 P1-13 的 Problem JSON 处理器输出。

SSE（`routers/events.py`）：浏览器 `EventSource` 不能带 `Authorization` 头。`oidc` 模式下前端改用 `fetch` + `ReadableStream` 读取 SSE，或由反向代理处理会话；在本提交中只实现后端校验，并在前端任务中记录此限制。

### 提交 4：按用户费用（P2-03/04 完成后）

- `run_calls` 增加 `principal_id`（迁移）；投影时从任务的 `owner_id` 填入。
- `GET /api/me/usage?since=...`：按 `principal_id` 汇总调用次数（以及将来的 tokens/cost）。
- 配额（可选）：`auth_daily_call_quota`，在授权（grant）创建时检查当日已用量，超额返回 429 Problem。

## 5. 不要改动

- `AUTH_MODE=none` 下的任何行为与响应。
- 不在日志中记录令牌或完整请求头；只记录 `principal.id`。
- 不自建用户名/密码登录。

## 6. 测试

1. `resolve_principal`：三种模式；`oidc` 用测试内生成的 RSA 密钥自签 JWT，monkeypatch `_jwks_client` 返回含该公钥的假客户端；过期、错误 `aud`/`iss`、缺 `sub` 都是 401。
2. 迁移升降与回填。
3. 两个用户（`proxy_header` 模式，用不同请求头）：A 创建任务；B 读取该任务的详情、报告、事件、产物等接口全部 404；B 的列表中没有 A 的任务；未带请求头 401。
4. `AUTH_MODE=none`：全量测试不变。

```bash
apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
AUTH_MODE=proxy_header apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/integration/test_auth_ownership.py
```

## 7. 验收清单

- [ ] `none` 模式全量测试不变。
- [ ] 认证模式下未登录 401；跨用户 404；列表只含本人数据。
- [ ] 52 个接口逐一归类（加 `enforce_resource_owner` / 只加 `require_principal` / 公开），清单写入 PR 描述。
- [ ] 历史数据归属转移 CLI 可用。

## 8. 回滚

`AUTH_MODE=none`；回退提交并执行降级迁移（`owner_id` 列可空，旧代码不受影响）。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P3-02：认证与数据归属。默认 AUTH_MODE=none，行为必须不变。详细代码见 docs/maintenance/refactor-tasks/P3-02-auth-and-ownership.md。

第 1 步：config.py 加 auth_* 配置；新建 apps/api/mo_api/security/auth.py（Principal、resolve_principal，oidc 用 PyJWT 的 PyJWKClient 校验）。写测试 1（自签 RSA JWT）。提交。
第 2 步：Alembic 迁移给 tasks、conversations 加 owner_id 并回填 'local'；表类加列；创建任务/对话时写入 owner_id；仓储 list 支持 owner_id 过滤并新增 owner_of。写迁移测试。提交。
第 3 步：加 require_principal、enforce_resource_owner 依赖；在各 APIRouter 上挂载（先列出 52 个接口的归类清单再改）；列表接口按 principal 过滤。写测试 3。提交。
第 4 步只在 P2-03/P2-04 完成后做。

约束：none 模式下不得改变任何响应；日志中不得出现令牌；跨用户访问返回 404 而不是 403。
每步运行：apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
```
