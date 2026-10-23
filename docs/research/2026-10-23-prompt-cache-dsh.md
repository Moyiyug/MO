# Prompt cache：对照 deepseek-harness（DSH）的开题导师优化

查过：https://github.com/deepseek-ai/deepseek-harness discussions #935、#9190、#3304、#9091；
`packages/core/system-prompt`（toolOrder 字典序、KV Cache effect）；`packages/llm/llm-deepseek` README。

## DSH 为何常到 98%+

1. 计费/命中前缀顺序是 **system → tools → messages**（与 HTTP body 字段顺序无关）。
2. 同一会话内 **tools 数组必须字节级稳定**：增删或重排工具会从 tools 处断开，整段历史重计价（#935：97%→11%；#9190 实测改 tools 后 cache_read 掉到 256）。
3. 默认 **按工具名字典序**；可用 `toolOrder` 固定顺序。
4. 动态事实放在历史尾部的 user/snapshot，**不改写 system 头**；`systemPromptUpdate: in-history` 时变更追加在已缓存历史之后。
5. 懒加载工具若把 schema 追加进 `tools` 会毁掉前缀——应会话内常量 tools，细节放进 tool result。

## MO 差距与改动（commit 670cd1d）

| 差距 | 改动 |
|---|---|
| `tools_off` 时传空 tools | 保留同一套 schema，改 `tool_choice=none` |
| 可见工具随「有无来源」增删 | 冻结为 skill 全量；无来源时调度层 `TOOL_NOT_AVAILABLE` |
| registry 过滤顺序不稳定 | 按 `name` 字典序；`switch_skill` 固定垫底 |
| system 头随 regen 可见性 / 空笔记本 改写 | regen 文案常驻；空笔记本说明改到 per-turn block |

## 真实调用复测（单会话开题 deep，agent.turn_fast）

| | 优化前（混跑 cache.jsonl） | 优化后（本会话） |
|---|---|---|
| tools hashes | 5（含 n=0/9/15） | **1**（n=16 全程） |
| 加权整体命中 | 88.9% | **95.2%** |
| round≥2（同 header+tools 复用） | ~84–93%（按 hash） | **95.6%** |
| 会话末段单步 | — | 97–99% |

结论：只「优化前缀拼接」在工具集抖动时不够；必须 **会话内冻结 tools + 稳定 system 头**，才能摸到 DSH 同档的 95%+。
