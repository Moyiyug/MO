# P1-03 接线 `DEFAULT_ALLOW_*` 与 `GET /api/meta/defaults`

> 阶段：P1。对应：主文档 ARCH-011 第 3 步。前置：P1-01。规模：M。

## 1. 目标

1. 后端：请求体**未提供** `permissions` 时，任务权限默认值来自 `DEFAULT_ALLOW_*` 配置；请求体提供时以请求为准（行为不变）。
2. 新增只读接口 `GET /api/meta/defaults`，返回服务端默认权限。
3. 前端：新建任务表单的权限初值来自该接口；接口失败时回退到现有 `DEFAULT_PERMISSIONS`。
4. 从 P1-01 豁免表删除 4 个 `default_allow_*`。

## 2. 背景

- 配置：`apps/api/mo_api/config.py:122-126`（`default_allow_web_search=False`、`default_allow_repo_clone=True`、`default_allow_smoke_test=False`、`default_allow_dependency_install=False`），生产代码未读取。
- 模型：`TaskPermissions`（`apps/api/mo_api/models/task.py:18-26`）默认值与配置默认值**一致**；`TaskCreateRequest.permissions = Field(default_factory=TaskPermissions)`（`task.py:41`）。
- 创建：`TaskService.create_task`（`apps/api/mo_api/services/task_service.py:99-123`）直接保存 `payload.permissions`。
- 前端：`DEFAULT_PERMISSIONS`（`apps/web/src/types/task.ts:62-69`），`TaskCreateView`（`apps/web/src/features/tasks/TaskCreateView.tsx:37-45`、`:218-222`）用 `useState` 保存权限。
- 查询写法参照 `apps/web/src/api/models.ts:1-23`；路由注册在 `apps/api/mo_api/main.py:154-164`。
- 风险（主文档 §4.11）：`DEFAULT_ALLOW_REPO_CLONE=true` 作为服务端默认不违反 R-004，因为克隆仍受计划审批约束；本任务不改变任何审批逻辑。
- 前端 lint 使用 `eslint-plugin-react-hooks` 7（`package.json:53`），**不要在 `useEffect` 中调用 `setState`**，用下文“派生状态”写法。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/models/task.py` | `default_task_permissions()`；`TaskCreateRequest.permissions` 的 `default_factory` 改用它 |
| 新建 `apps/api/mo_api/models/meta.py` | `MetaDefaultsResponse` |
| 新建 `apps/api/mo_api/routers/meta.py` | `GET /api/meta/defaults` |
| `apps/api/mo_api/main.py` | 注册路由 |
| `apps/api/mo_api/tests/unit/test_settings_consumption.py` | 删除 4 个豁免 |
| 新建 `apps/web/src/api/meta.ts`、`apps/web/src/types/meta.ts`（并在 `types/index.ts` 导出，如有） | 查询 |
| `apps/web/src/features/tasks/TaskCreateView.tsx` | 初值来自接口 |
| 测试：`tests/integration/test_meta_defaults.py`（新）、`TaskCreateView.test.tsx`、`src/api/meta.test.ts`（新） | 见 §6 |
| `.env.example:150-156`、`README.md`、`docs/context/MO_Backend.md`（API 列表） | 删除“尚未接入”说明，补接口 |

## 4. 逐步修改

> **提交划分（粒度审计 2026-10-10）**：提交 1 = 第 1–3、6 项（后端模型、路由、删豁免，含后端测试）；提交 2 = 第 4–5 项（前端类型与 `TaskCreateView`，跑前端四项检查）；提交 3 = 第 7 项（文档）。

1. `models/task.py`：

```python
def default_task_permissions() -> "TaskPermissions":
    """Server defaults for new tasks when the request omits permissions."""
    from ..config import get_settings

    settings = get_settings()
    return TaskPermissions(
        allow_web_search=bool(getattr(settings, "default_allow_web_search", False)),
        allow_repo_clone=bool(getattr(settings, "default_allow_repo_clone", True)),
        allow_smoke_test=bool(getattr(settings, "default_allow_smoke_test", False)),
        allow_dependency_install=bool(getattr(settings, "default_allow_dependency_install", False)),
    )
```

   放在 `TaskPermissions` 类之后；`TaskCreateRequest` 中改为 `permissions: TaskPermissions = Field(default_factory=default_task_permissions)`。函数内导入避免循环导入。

2. `models/meta.py`：

```python
from pydantic import BaseModel
from .task import TaskPermissions

class MetaDefaultsResponse(BaseModel):
    permissions: TaskPermissions
```

3. `routers/meta.py`：

```python
from fastapi import APIRouter
from ..models.meta import MetaDefaultsResponse
from ..models.task import default_task_permissions

router = APIRouter(prefix="/api/meta", tags=["meta"])

@router.get("/defaults", response_model=MetaDefaultsResponse)
def get_defaults() -> MetaDefaultsResponse:
    return MetaDefaultsResponse(permissions=default_task_permissions())
```

   `main.py` 增加 `from .routers import meta`（按现有导入方式）与 `app.include_router(meta.router)`。若有架构边界测试列出允许的路由模块（`rg -n "routers" apps/api/mo_api/tests/unit/test_*boundary*.py`），同步加入。

4. 前端 `types/meta.ts`：

```ts
import type { TaskPermissions } from './task'
export interface MetaDefaultsResponse { permissions: TaskPermissions }
```

   `api/meta.ts`（照 `models.ts` 写）：

```ts
export const metaKeys = { defaults: () => ['meta', 'defaults'] as const }
export function fetchMetaDefaults(): Promise<MetaDefaultsResponse> {
  return api<MetaDefaultsResponse>('/api/meta/defaults')
}
export function useMetaDefaults() {
  return useQuery({ queryKey: metaKeys.defaults(), queryFn: fetchMetaDefaults, staleTime: 5 * 60_000 })
}
```

5. `TaskCreateView.tsx`，把 `:37-39` 的 `useState` 改成派生状态：

```tsx
  const metaDefaults = useMetaDefaults()
  const [permissionsOverride, setPermissionsOverride] = useState<TaskPermissions | null>(null)
  const basePermissions = metaDefaults.data?.permissions ?? DEFAULT_PERMISSIONS
  const permissions = permissionsOverride ?? basePermissions
  const setPermissions = (update: (current: TaskPermissions) => TaskPermissions) => {
    setPermissionsOverride((current) => update(current ?? basePermissions))
  }
```

   其余使用 `setPermissions((current) => ...)` 的代码（`:45`、`:220`）无需改动。`has_gpu`、`max_runtime_minutes` 也来自接口返回（服务端用模型默认值）。

6. 删除 `test_settings_consumption.py` 中 4 个 `default_allow_*` 豁免。
7. 文档：`.env.example` 权限段改为“新建任务且请求未带 permissions 时的服务端默认；前端表单初值来自 `GET /api/meta/defaults`；已创建任务不受影响”。`MO_Backend.md` API 列表加入新接口。在 `MO_Process.md` 记录“默认值来源变化，当前默认值与之前一致，无行为变化”。

## 5. 不要改动

- 请求体显式给出的 `permissions` 一律优先；不要合并或覆盖。
- `TaskService.create_task`、复制任务的权限收紧逻辑（`task_service.py:148-158`）。
- 审批流程、执行时的权限检查。
- `DEFAULT_PERMISSIONS` 常量保留作回退。

## 6. 测试

- 后端 `test_meta_defaults.py`（使用 `client` fixture）：
  - `GET /api/meta/defaults` 返回 200，`permissions.allow_repo_clone is True`、`allow_web_search is False`。
  - monkeypatch `mo_api.config.get_settings` 返回 `default_allow_web_search=True` 的替身（`SimpleNamespace` 带 4 个字段）→ 接口返回 `True`；不带 `permissions` 创建任务（`POST /api/tasks`）后 `GET` 任务的 `permissions.allow_web_search is True`；带 `permissions` 时以请求为准。
  - 注意：如果 `get_settings` 有 `lru_cache`，monkeypatch 模块属性即可，因为函数内是 `from ..config import get_settings` 每次重新取属性。
- 前端：
  - `TaskCreateView.test.tsx` 顶部 `vi.mock('@/api/meta', () => ({ useMetaDefaults: vi.fn(() => ({ data: undefined })) }))`，原有测试不变。
  - 新增用例：`useMetaDefaults` 返回 `{ data: { permissions: { ...DEFAULT_PERMISSIONS, allow_web_search: true } } }`，展开“高级设置”后“允许联网调研”为勾选；点击后取消勾选。
  - `src/api/meta.test.ts`：参照 `models.test.ts` 断言请求路径 `/api/meta/defaults`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/integration/test_meta_defaults.py apps/api/mo_api/tests/unit/test_settings_consumption.py apps/api/mo_api/tests/integration/test_tasks_api.py
cd apps/web && npm run test:unit -- src/features/tasks/TaskCreateView.test.tsx src/api/meta.test.ts && npm run lint && npm run build
```

再按 README §3 第 1 级运行 testmon（`--testmon --testmon-forceselect -m "not live_model" -n 2`）；仅当满足第 2 级触发条件（共享基础设施、testmon 选中 >300 例或验收明确要求）时，每个任务跑一次快速层（`-n 2`）；全量由 CI 负责与改动相关的前端脚本（四项全跑由 CI `frontend` 负责）。

## 7. 验收清单

- [x] 未带 `permissions` 的创建请求使用配置默认值；带 `permissions` 时不变。
- [x] `GET /api/meta/defaults` 可用并出现在 OpenAPI 中。
- [x] 前端初值来自接口，失败回退常量；lint 无 `set-state-in-effect` 告警。
- [x] P1-01 豁免表删除 4 项后通过。
- [x] 文档与 `MO_Process.md` 已更新。

## 8. 回滚

回退提交，并把 4 个豁免加回 P1-01 测试。默认值与原硬编码一致，回滚不影响已有任务。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-03：接线 DEFAULT_ALLOW_* 配置并新增 GET /api/meta/defaults。

后端：
1. apps/api/mo_api/models/task.py 在 TaskPermissions 后新增 default_task_permissions()：函数内 from ..config import get_settings，用 getattr 读取 default_allow_web_search/repo_clone/smoke_test/dependency_install 构造 TaskPermissions。TaskCreateRequest.permissions 的 default_factory 改为它。显式传入的 permissions 必须保持优先。
2. 新建 models/meta.py（MetaDefaultsResponse{permissions: TaskPermissions}）与 routers/meta.py（APIRouter(prefix="/api/meta", tags=["meta"])，GET /defaults），在 main.py 注册；如有路由边界测试同步更新。
3. 删除 tests/unit/test_settings_consumption.py 中 4 个 default_allow_* 豁免。
4. 新建 tests/integration/test_meta_defaults.py：默认返回值；monkeypatch mo_api.config.get_settings 让 default_allow_web_search=True 后接口与“不带 permissions 创建任务”都反映 True；带 permissions 时以请求为准。

前端：
5. 新建 apps/web/src/types/meta.ts 与 apps/web/src/api/meta.ts（照 api/models.ts 的 useQuery 写法，路径 /api/meta/defaults）。
6. TaskCreateView.tsx：不要用 useEffect 调 setState。改为派生状态：permissionsOverride（初始 null）+ basePermissions = 接口数据 ?? DEFAULT_PERMISSIONS；permissions = override ?? base；setPermissions(update) 把 update(current ?? base) 写入 override。其他调用点不变。
7. TaskCreateView.test.tsx 增加 vi.mock('@/api/meta')，默认返回 { data: undefined }；新增一个用例验证接口返回 allow_web_search=true 时复选框为勾选。新增 src/api/meta.test.ts。

8. 更新 .env.example 权限段说明、MO_Backend.md API 列表，在 MO_Process.md 记录。
9. 运行 test_meta_defaults.py、test_settings_consumption.py、test_tasks_api.py，与改动相关的前端脚本（test:unit 相关文件 + build，因为改了类型），再按 README §3 跑第 1 级 testmon；本任务改 `config.py`，属第 2 级触发条件，任务结束跑一次快速层（-n 2）；全量与前端四项由 CI 负责。不要修改审批逻辑与复制任务的权限收紧逻辑。
```
