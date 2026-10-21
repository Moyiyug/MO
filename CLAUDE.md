@AGENTS.md

## Claude Code

- 先读 AGENTS.md，再读 `docs/context/MO_Tech.md`（当前架构、开关、缓存与幂等规则）。
- R-001~R-004 铁律与 AGENTS.md 一致；高风险动作要明确等待用户批准。
- 测试在本地跑（CI 分钟已用完），分级命令见 AGENTS.md §4 和 `docs/context/MO_Backend_Testing.md` §1。存量失败见 AGENTS.md §4。
- 前端 UI 遵循 Google M3 + NotebookLM 风格（欢迎页除外），令牌和规则见 `docs/context/MO_Frontend.md` §2。
- 未完成事项见 `docs/MO_待办清单.md`。
