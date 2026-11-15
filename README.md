# MO — 交互式研究工作台

MO 面向课程实验、科研训练和毕业设计，把资料学习、问题讨论、实验执行与结果分析放在同一个工作台中。

| 功能 | 使用方式 |
|---|---|
| 笔记本 | 上传资料或添加来源，结合引用提问，保存笔记、生成学习材料 |
| 交互开题 | 从一个想法开始讨论，逐步明确研究问题、设计小实验并分析结果 |
| 复现实验 | 导入代码仓库或本地目录，审阅计划后运行，查看日志、结果与复现材料 |
| 研究任务 | 围绕明确目标开展仓库调研，经过计划审批、执行、报告审阅与导出 |

## 安装

准备 **Python 3.13、Node.js 22.12+（推荐 24.x）和 Git**。以下命令在仓库根目录、PowerShell 中运行：

```powershell
# 首次创建配置文件，保留已有配置
if (!(Test-Path .env)) { Copy-Item .env.example .env }
if (!(Test-Path apps/web/.env)) { Copy-Item apps/web/.env.example apps/web/.env }

python -m venv apps/api/.venv
apps/api/.venv/Scripts/python.exe -m pip install -r requirements.txt

Set-Location apps/web
npm.cmd ci
Set-Location ../..
```

Linux/macOS 使用 `python3` 创建虚拟环境，将 `Scripts/python.exe` 换成 `bin/python`，`npm.cmd` 换成 `npm`，配置文件用 `cp` 复制。根 `requirements.txt` 已引用后端依赖和版本约束。

## 配置

后端读取根目录 `.env`，前端读取 `apps/web/.env`。

**模型服务**：默认对话和推理使用 DeepSeek，在根 `.env` 中填写：

```dotenv
DEEPSEEK_API_KEY=你的密钥
```

也可以启动后在「设置」中保存 API Key。页面保存的密钥优先于 `.env`。按需补充以下配置：

| 配置项 | 用途 |
|---|---|
| `QWEN_API_KEY` | 默认的论文深读嵌入服务，以及启用云端仓库嵌入时使用 |
| `TAVILY_API_KEY` | 使用 Tavily 联网检索时填写 |
| `GITHUB_TOKEN` | 可选，用于提高 GitHub 访问额度 |
| `MODEL_ROLE_THINKING` / `MODEL_ROLE_FAST` | 切换模型时填写 `apps/api/model_profiles.json` 中的 profile ID，默认均为 `deepseek-flash` |

**前端连接**：`apps/web/.env` 默认如下，地址不带 `/api` 或尾斜杠：

```dotenv
VITE_API_BASE_URL=http://localhost:8000
```

修改环境文件后重启对应服务。模型密钥只放后端配置或设置页，不写入 `VITE_*`。完整配置见 [后端示例](.env.example) 和 [前端示例](apps/web/.env.example)。

## 启动

终端一，在仓库根目录启动后端：

```powershell
apps/api/.venv/Scripts/python.exe -m uvicorn mo_api.main:app --reload --reload-dir apps/api/mo_api --host 127.0.0.1 --port 8000 --app-dir apps/api
```

终端二，启动前端：

```powershell
Set-Location apps/web
npm.cmd run dev
```

打开 **[http://localhost:5173](http://localhost:5173)**，默认进入欢迎展示页，再从导航选择笔记本、开题、复现或研究任务。端口被占用时，以前端终端输出的地址为准。

后端健康检查：[http://localhost:8000/health](http://localhost:8000/health)；接口文档：[http://localhost:8000/docs](http://localhost:8000/docs)。启动命令限定了后端代码监视目录，避免复现产生的文件触发服务重启。

## 开始使用

1. **配置服务**：在「设置」填写所需 API Key。未配置时可以浏览界面，AI 对话需要有效密钥，真实调用按供应商规则计费。
2. **了解课题**：新建笔记本，添加论文、文件、网页或仓库来源，直接用自己的话提问；点击引用核对依据，将有用内容存为笔记。
3. **设计实验**：进入「开题」描述想法，讨论目标和指标，编辑研究摘要，审阅生成的实验方案。
4. **运行与分析**：已有代码可从「复现」导入。确认计划和执行范围，**批准后再点击开始执行**；完成后查看实测日志和结果，继续讨论改进方向或导出材料。

数据默认保存在本地 `runtime/`，复现工作区位置可在设置中查看。升级前备份数据，`.env`、密钥和运行数据不要提交到 Git。当前适合本地或受控单用户使用；服务器部署参阅 [运维手册](docs/operations/MO_RELEASE_REMEDIATION_RUNBOOK.md)。

## 更多说明

- [操作指南](docs/MO_操作指南.md)：详细操作与排障。
- [文档索引](docs/README.md)：架构、开发与测试说明。
- [复现实验说明](docs/context/MO_Repro.md)：环境支持范围和恢复机制。
- [已知问题](docs/MO_待办清单.md)：当前限制与待完善事项。
