# P3-03 容器化发布与 Windows CI 矩阵

> 阶段：P3（按需）。对应：主文档 ARCH-012（容器与 Windows 矩阵部分）。前置：P0-08（运行时文件不入库）、P0-09（Linux CI）、P1-06（容器启动时先执行 `python -m mo_api.storage.migrate upgrade`，容器内设 `DB_AUTO_UPGRADE=false`；该命令自 P1-06-fix 起会先接管未 stamp 或半 stamp 的旧库——就地补列并 stamp 基线——再升级，因此挂载老数据卷也能启动）；与 P3-01 配合时 compose 增加 worker 服务。规模：M（3 个提交）。
> 不改任何产品代码；只新增构建与 CI 文件。镜像中**不得**包含 `.env` 或任何密钥。

## 1. 目标

1. `apps/api/Dockerfile`：Python 3.13，按 `constraints.txt` 安装锁定依赖，内置 `git`（仓库导入需要），非 root 运行，数据目录挂卷。
2. `apps/web/Dockerfile`：Node 24 构建，nginx 提供静态文件并把 `/api/` 反向代理到 API（同源，无需 CORS）。
3. 根目录 `compose.yaml`：`api` + `web`（P3-01 完成后加 `worker`），密钥通过 `env_file: .env` 在**运行时**注入。
4. CI：后端测试加 `windows-latest` 矩阵（项目主要在 Windows 上开发）；加一个只构建、不推送镜像的作业。

## 2. 背景

- 启动命令：`README.md:104/133`、`AGENTS.md:78`：`python -m uvicorn mo_api.main:app --host 127.0.0.1 --port 8000 --workers 1 --app-dir apps/api`。容器内需改为 `--host 0.0.0.0`。
- 数据路径：`config.py:46` `database_url="sqlite:///./runtime/mo.db"`，`:47-48` 两个 checkpoint 文件，`:52` `runtime_dir="./runtime"`，都是相对启动目录的路径。
- 前端：`apps/web/src/api/client.ts:1` 读取构建时变量 `VITE_API_BASE_URL`；所有 API 路由都以 `/api/` 开头（`routers/*.py` 的 `prefix`）。SSE 路径在 `/api/tasks/{task_id}/events...`，nginx 需要关闭缓冲。
- 仓库导入依赖系统 `git`（`adapters/repo_ingest/gitingest_adapter.py`，P0-06 的 `git ls-remote`）。
- 现有 CI：P0-09 的 `.github/workflows/ci.yml`（`hygiene`、`backend`、`frontend` 三个作业，Linux）。
- 已知 Windows 专属测试：后端全量中有 2 个仅 Windows 运行的用例（Linux 上 skipped），矩阵后会真正执行。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/Dockerfile`、`apps/api/.dockerignore` | API 镜像 |
| 新建 `apps/web/Dockerfile`、`apps/web/nginx.conf`、`apps/web/.dockerignore` | 前端镜像 |
| 新建 `compose.yaml` | 本地编排 |
| `.github/workflows/ci.yml` | Windows 矩阵 + 镜像构建 |
| `README.md` | “容器运行”一节 |

## 4. 逐步修改

### 提交 1：API 镜像

`apps/api/Dockerfile`（构建上下文为 `apps/api`）：

```dockerfile
FROM python:3.13-slim

ENV PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt constraints.txt ./
RUN pip install -r requirements.txt -c constraints.txt

COPY mo_api ./mo_api
COPY model_profiles.json ./

RUN useradd --create-home --uid 10001 mo && mkdir -p /data && chown mo /data
USER mo
WORKDIR /data
ENV DATABASE_URL=sqlite:////data/mo.db \
    CHECKPOINT_DB_PATH=/data/mo_checkpoints.db \
    EXECUTE_CHECKPOINT_DB_PATH=/data/mo_execute_checkpoints.db \
    RUNTIME_DIR=/data \
    PYTHONPATH=/app
EXPOSE 8000
# P1-06: run migrations explicitly (DB_AUTO_UPGRADE=false in containers), then serve.
CMD ["sh", "-c", "python -m mo_api.storage.migrate upgrade && exec python -m uvicorn mo_api.main:app --host 0.0.0.0 --port 8000 --workers 1"]
```

动手前核对：

- 环境变量名与 `config.py` 字段对应（`checkpoint_db_path` → `CHECKPOINT_DB_PATH` 等，pydantic-settings 默认不区分大小写）。
- `model_profiles.json` 的读取路径（`rg -n "model_profiles.json" apps/api/mo_api`）。若按相对 CWD 读取，就额外复制到 `/data` 或设置对应的配置项，**不要**改代码。
- 是否还有其它相对路径的运行时文件（`rg -n "\"\./" apps/api/mo_api/config.py`）。

`apps/api/.dockerignore`：

```
.venv
**/__pycache__
runtime
.env
*.db
*.db-*
mo_api/tests
```

### 提交 2：前端镜像与 compose

`apps/web/Dockerfile`：

```dockerfile
FROM node:24-slim AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ARG VITE_API_BASE_URL=http://localhost:8080
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 8080
```

`VITE_API_BASE_URL` 设为页面自身的来源（默认 `http://localhost:8080`），浏览器请求同源的 `/api/...`，由 nginx 转发，因此不需要 CORS。部署到其它域名时用 `--build-arg` 改。

`apps/web/nginx.conf`：

```nginx
server {
    listen 8080;
    root /usr/share/nginx/html;

    location /api/ {
        proxy_pass http://api:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_buffering off;            # SSE
        proxy_read_timeout 1h;
    }

    location / {
        try_files $uri /index.html;
    }
}
```

`apps/web/.dockerignore`：`node_modules`、`dist`、`.env*`。

根目录 `compose.yaml`：

```yaml
services:
  api:
    build: ./apps/api
    env_file:
      - path: .env
        required: false
    volumes:
      - mo-data:/data
    expose:
      - "8000"
  web:
    build:
      context: ./apps/web
      args:
        VITE_API_BASE_URL: http://localhost:8080
    ports:
      - "127.0.0.1:8080:8080"
    depends_on:
      - api
volumes:
  mo-data:
```

说明：端口只绑定 `127.0.0.1`，因为 `AUTH_MODE=none` 时不应对外暴露（P3-02）。`.env` 只在运行时注入，不进入镜像。P3-01 完成后增加：

```yaml
  worker:
    build: ./apps/api
    command: ["python", "-m", "mo_api.worker"]
    env_file:
      - path: .env
        required: false
    environment:
      EXECUTION_MODE: worker
    volumes:
      - mo-data:/data
```

（API 服务也要设 `EXECUTION_MODE: worker`。SQLite 由两个容器共享同一卷可以工作，但只适合单机；多机部署需要换数据库，不在本任务范围。）

本地验证（不需要密钥）：

```bash
docker compose build
docker compose up -d
curl -fsS http://127.0.0.1:8080/api/demo/   # 或任一无需密钥的 GET 接口；以 routers/demo.py 实际路径为准
docker compose down
```

镜像不含密钥的检查：`docker run --rm --entrypoint sh <api 镜像> -c 'ls -a /app /data; env | grep -i -E "key|token" || true'`，输出中不得出现密钥值。

### 提交 3：CI

`ci.yml` 的 `backend` 作业改为矩阵：

```yaml
  backend:
    strategy:
      fail-fast: false
      matrix:
        os: [ubuntu-latest, windows-latest]
    runs-on: ${{ matrix.os }}
    timeout-minutes: 75
    env:
      PYTHONUTF8: "1"
    defaults:
      run:
        shell: bash
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-python@v6
        with:
          python-version: "3.13"
      - uses: astral-sh/setup-uv@v6
      - name: Install locked dependencies
        run: |
          uv venv apps/api/.venv --python "$(which python)"
          if [ "$RUNNER_OS" = "Windows" ]; then PY=apps/api/.venv/Scripts/python.exe; else PY=apps/api/.venv/bin/python; fi
          echo "PY=$PY" >> "$GITHUB_ENV"
          uv pip install --python "$PY" -r apps/api/requirements.txt -c apps/api/constraints.txt
      - name: Offline tests
        run: $PY -m pytest -q -ra -m "not live_model" -p no:cacheprovider --durations=30
```

新增镜像构建作业（只构建，不推送，不需要任何 secrets）：

```yaml
  images:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@v5
      - run: docker build -t mo-api:ci apps/api
      - run: docker build -t mo-web:ci apps/web
```

如果 Windows 作业首次运行失败，**不要**跳过或删除失败用例；把失败列表记录到 issue/PR 描述中，再单独开修复任务。

## 5. 不要改动

- 任何产品代码与测试。
- 不在镜像、compose 或 CI 中写入任何密钥；不添加镜像推送步骤（推送需要仓库负责人配置凭据并批准）。
- 不修改 P0-09 的 `frontend`、`hygiene` 作业。

## 6. 测试

- 本地：`docker compose build && docker compose up -d`，访问 `http://127.0.0.1:8080` 首页可打开，`/api/...` 某个无需密钥的 GET 返回 200；`docker compose down`。
- 镜像不含 `.env`/密钥（见提交 2 的检查命令）。
- CI：推送分支后 `backend (ubuntu-latest)`、`backend (windows-latest)`、`images` 三个作业都运行。

## 7. 验收清单

- [ ] 两个镜像可构建；compose 启动后前端可通过同源 `/api` 访问后端，SSE 可用。
- [ ] 数据写在卷 `/data`，容器重建后数据仍在。
- [ ] 镜像中无 `.env`、无密钥。
- [ ] Windows 矩阵运行，结果（含此前仅 Windows 运行的 2 个用例）记录在案。

## 8. 回滚

删除新增文件，`ci.yml` 恢复为 P0-09 的版本。不影响产品运行。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P3-03：容器化与 Windows CI 矩阵。不改任何产品代码，不写入任何密钥，不添加镜像推送。
文件内容见 docs/maintenance/refactor-tasks/P3-03-containers-and-windows-ci.md §4，请照抄后按“动手前核对”调整。

第 1 步：新建 apps/api/Dockerfile 与 .dockerignore。先核对 config.py 的环境变量名、model_profiles.json 的读取方式；路径不对时改 Dockerfile 的 ENV/COPY，不要改代码。docker build 通过后提交。
第 2 步：新建 apps/web/Dockerfile、nginx.conf、.dockerignore 和根目录 compose.yaml（端口只绑定 127.0.0.1）。本地 docker compose up 验证首页和一个无需密钥的 /api GET 接口，然后 down。检查镜像中没有 .env 和密钥。提交。
第 3 步：ci.yml 的 backend 作业改为 ubuntu+windows 矩阵（bash shell，Windows 用 .venv/Scripts/python.exe），新增只构建不推送的 images 作业。提交。

约束：Windows 上失败的测试不要跳过或删除，记录下来报告。
```
