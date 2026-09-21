# MO 前端

React 19 / TypeScript / Vite 8 工作台。安装、配置及受控部署以[根 README](../../README.md)为准；架构约束见[前端上下文](../../docs/context/MO_Frontend.md)。

从本目录执行（推荐 Node 24.x / npm 11.x）：

```powershell
Copy-Item .env.example .env
npm ci
npm run dev
```

已有 `.env` 不要覆盖。`VITE_API_BASE_URL` 是浏览器可访问的 API origin，不带 `/api` 或尾斜杠；开发代理未配置，通常需要启动根目录下的 FastAPI。该变量在构建时注入，不能放密钥。

| 命令 | 用途 |
|---|---|
| `npm run test:contracts` | `tests/*.test.mjs`，Node 源码/架构契约检查 |
| `npm run test:unit` | `src/**/*.test.{ts,tsx}`，Vitest + jsdom 行为/契约检查 |
| `npm test` | 依次运行上面两组 |
| `npm run lint` | ESLint |
| `npm run build` | TypeScript 检查与生产构建，输出 `dist/` |
| `npm run preview` | 本地预览已构建静态资源 |

Windows 资源紧张时：`npm run test:unit -- --pool=threads --maxWorkers=2 --no-file-parallelism`。

`src/app` 维护对象路由、集中路径与 layout；`src/features` 维护 Agent/Task/Report/Welcome 等业务视图；`src/api` 维护 typed API 与 TanStack Query；`src/stores` 仅保存 UI 状态。Welcome 的 Three/WebGL 按路由加载，不能进入日常工作台主包。

API/持久状态是审批、执行和版本的唯一真相源。新增页面复用现有请求/状态体系，保持 loading/error/empty、移动端、reduced-motion 和安全 Markdown 约束。具体测试整合候选见[测试审计](../../docs/maintenance/2026-09-21-test-suite-audit.md)。
