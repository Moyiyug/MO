@AGENTS.md

## Claude Code

- 改代码前确认 `/memory` 已加载本文件与 `.claude/rules/`。
- R-001~R-004 铁律与 Cursor 一致；高风险动作需明确等待用户批准。
- 路径级规则见 `.claude/rules/`（后端 `apps/api/**`、前端 `apps/web/**`）。
- 后端测试按层运行（命令见 AGENTS.md §4 与 `docs/context/MO_Backend_Testing.md` §1）：每步用 testmon（`--testmon --testmon-forceselect -m "not live_model" -n auto`），提交前跑快速层（`-m "not slow and not live_model" -n auto`），全量只在 CI 或用户明确要求时跑。
- MCP 配置见项目根 `.mcp.json`（与 `.cursor/mcp.json` 保持同步）。
