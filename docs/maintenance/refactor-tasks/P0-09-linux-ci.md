# P0-09 Linux CI（GitHub Actions）

> 阶段：P0。对应：主文档 ARCH-012 的 P0 切片。前置：P0-08（运行时文件检查依赖它；未完成时先去掉该步骤）。规模：S。

## 1. 目标

新增 `.github/workflows/ci.yml`：在 `ubuntu-latest` 上，每次 push 与 pull_request 时运行后端离线测试（带依赖锁安装）和前端 contracts/unit/lint/build，以及“没有运行时文件入库”的检查。不跑 `live_model`，不需要任何密钥。

## 2. 背景

- 仓库目前没有 `.github/workflows`（主文档 §4.12，已证实）。依赖未锁导致 27 个测试失败无人察觉；`test_executing_replan_pauses_and_resumes_from_checkpoint` 坏了 8 天。
- 依赖已锁：根 `requirements.txt` 引用 `-r apps/api/requirements.txt` 与 `-c apps/api/constraints.txt`；constraints 按 Linux + Python 3.13 生成（`apps/api/constraints.txt:1-4`）。
- pytest 配置：根 `pytest.ini`（`testpaths = apps/api/mo_api/tests`、`asyncio_mode = auto`、`live_model` 标记）。
- 前端脚本：`apps/web/package.json:8-12`（`build`、`lint`、`test:contracts`、`test:unit`），已提交 `package-lock.json`，用 `npm ci`。
- 本地基线：后端 2035 项，2033 通过、2 跳过（Windows 专属），约 20 分钟；前端 contracts 55、Vitest 499。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `.github/workflows/ci.yml` | 工作流 |
| `README.md` | 在测试章节加一句“CI 见 `.github/workflows/ci.yml`” |

## 4. 逐步修改

1. 新建 `.github/workflows/ci.yml`：

```yaml
name: ci

on:
  push:
    branches: ["**"]
  pull_request:

permissions:
  contents: read

concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true

jobs:
  hygiene:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@v5
      - name: No runtime artifacts tracked
        run: |
          if git ls-files | grep -E '\.db(-wal|-shm|-journal)?$|(^|/)runtime/' | grep -v '^runtime/.gitkeep$'; then
            echo "runtime artifacts are tracked" >&2
            exit 1
          fi

  backend:
    runs-on: ubuntu-latest
    timeout-minutes: 60
    env:
      PYTHONUTF8: "1"
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-python@v6
        with:
          python-version: "3.13"
      - uses: astral-sh/setup-uv@v6
      - name: Install locked dependencies
        run: |
          uv venv apps/api/.venv --python "$(which python)"
          uv pip install --python apps/api/.venv/bin/python -r apps/api/requirements.txt -c apps/api/constraints.txt
      - name: Offline tests
        run: apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider --durations=30

  frontend:
    runs-on: ubuntu-latest
    timeout-minutes: 20
    defaults:
      run:
        working-directory: apps/web
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-node@v6
        with:
          node-version: "24"
          cache: npm
          cache-dependency-path: apps/web/package-lock.json
      - run: npm ci
      - run: npm run test:contracts
      - run: npm run test:unit
      - run: npm run lint
      - run: npm run build
```

   说明：
   - action 版本写的是确定存在的主版本；实施时可到各自 releases 页面确认是否有更新的主版本再升级，**不要猜测不存在的版本号**。
   - 不设置任何 secrets；离线测试不需要密钥。CI 环境没有 `.env`。
   - 若 P0-08 尚未合并，删除 `hygiene` 作业，并在提交说明中注明。

2. 本地先做一次“无 `.env`”演练，确认测试不依赖本地密钥：

```bash
mv .env /tmp/mo-env-backup   # 只移动，不打印内容
env -u DEEPSEEK_API_KEY -u QWEN_API_KEY -u TAVILY_API_KEY -u GITHUB_TOKEN \
  apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
mv /tmp/mo-env-backup .env
```

   如有失败，记录失败用例；若是测试读取了真实配置，修测试（用 `monkeypatch` 或 fixture 隔离），不要在 CI 里加密钥。

3. 用 `actionlint`（可选，`go install github.com/rhysd/actionlint/cmd/actionlint@latest` 或下载二进制）检查 YAML；没有该工具时至少用 Python 解析：

```bash
apps/api/.venv/bin/python -c "import yaml,sys; yaml.safe_load(open('.github/workflows/ci.yml')); print('ok')"
```

## 5. 不要改动

- 不要在工作流里使用或新增任何 secrets，不运行 `live_model`。
- 不改依赖版本（升级另起任务并同步 constraints）。
- 不加 Windows 矩阵（属于 P3-03）。
- 不在 CI 中执行 `git push`、发布或部署。

## 6. 测试

- 本地：第 2、3 步。
- 远端：推送分支后在 GitHub Actions 页面确认三个作业全部通过（推送需仓库所有者同意）。

## 7. 验收清单

- [ ] `ci.yml` 可解析，三个作业命令与本地命令一致。
- [ ] 无 `.env`、无密钥环境变量时后端离线测试全部通过。
- [ ] 工作流不引用 secrets。
- [ ] 首次远端运行全部通过（或记录失败原因并修复）。

## 8. 回滚

删除 `.github/workflows/ci.yml` 即可。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P0-09：新增 Linux CI。

1. 新建 .github/workflows/ci.yml，内容按任务文件 docs/maintenance/refactor-tasks/P0-09-linux-ci.md §4 第 1 步的 YAML：三个作业 hygiene（检查 git ls-files 中无 .db 与 runtime/ 文件，.gitkeep 除外）、backend（Python 3.13 + uv，uv pip install -r apps/api/requirements.txt -c apps/api/constraints.txt，运行 pytest -q -ra -m "not live_model" -p no:cacheprovider --durations=30）、frontend（Node 24，在 apps/web 执行 npm ci、test:contracts、test:unit、lint、build）。permissions 只给 contents: read。
2. 不使用任何 secrets，不运行 live_model，不加 Windows。action 版本用 checkout@v5、setup-python@v6、setup-node@v6、astral-sh/setup-uv@v6；不要编造版本号。
3. 本地演练：临时把 .env 移到 /tmp（不要打印内容），去掉 DEEPSEEK_API_KEY、QWEN_API_KEY、TAVILY_API_KEY、GITHUB_TOKEN 环境变量后运行后端离线测试；结束后把 .env 移回。若有失败，修测试的隔离，不要往 CI 加密钥。
4. 用 python -c "import yaml; yaml.safe_load(open('.github/workflows/ci.yml'))" 校验 YAML。
5. README.md 测试章节加一句指向该工作流。不要 push，由所有者决定推送。
```
