@AGENTS.md

## Claude Code

- 改代码前确认 `/memory` 已加载本文件与 `.claude/rules/`。
- R-001~R-004 铁律与 Cursor 一致；高风险动作需明确等待用户批准。
- 路径级规则见 `.claude/rules/`（后端 `apps/api/**`、前端 `apps/web/**`）。
- 测试本地尽量少跑（命令见 AGENTS.md §4 与 `docs/context/MO_Backend_Testing.md` §1）：第 0 级每步只跑点名的测试文件（少量用例串行）；第 1 级提交前 testmon（`--testmon --testmon-forceselect -m "not live_model" -n 2`）；第 2 级快速层（`-n 2..4`）仅在改共享基础设施、testmon 选中 >300 例或任务明确要求时每任务一次；全量本地不跑，由 CI 把关，推送后 CI 失败在同分支修复。前端只跑与改动相关的一个 npm 脚本。
- MCP 配置见项目根 `.mcp.json`（与 `.cursor/mcp.json` 保持同步）。
