# P5-13 论文 ↔ 机制步骤联动（纯函数）

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §7.9、R10。前置：P5-12。规模：S（1 个提交）。
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
新建 `services/papers/mechanism_links.py`：把卡片里已核对的 `method` / `rationale` 原文，按关键词匹配到 P4 机制步骤上，生成 `StepPaperLink`，让报告能在步骤旁写"论文依据"。**不改 P4 的模型和代码**，并在 `run_paper_scout` 第 7 步之前调用。

## 2. 背景
- 机制结果：`MechanismExplainer`（`models/mechanism.py`）→ `repos[*].paths[*].steps[*]`，步骤有 `title`、`locations[*].symbol`、`params`、`step_id`。（顶层容器字段名以实际为准，`rg -n "class MechanismExplainer" apps/api/mo_api/models/mechanism.py`。）
- 拆词复用 P5-07 的 `split_identifier`。
- 哪篇论文对应哪个仓库：`PaperPick.repo_url`；只把论文挂到同一仓库的步骤上。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `services/papers/mechanism_links.py` | 新建 |
| `services/papers/run.py` | 加一行调用 + 读取机制结果 |
| `tests/unit/test_paper_mechanism_links.py` | 新建 |

## 4. 步骤（提交 1）
```python
GENERIC = {"init","self","data","value","index","list","size","node","file","get","set","run","call","main","build","query","return"}
def step_terms(step) -> set[str]:      # 标题词 + symbol 拆词 + params 名拆词；小写；长度≥4；去 GENERIC
def link_steps(mechanism, picks, cards, *, max_per_step=1, max_per_paper=3) -> list[StepPaperLink]:
    # 对每个 (step, card) 同仓：text = card.method.quote + " " + card.rationale.quote（只用 verified 字段）
    # 命中词 = step_terms ∩ 拆词(text)；另外原样标识符（如 efSearch、ef_construction）在 text 中出现（大小写不敏感）也算命中，且长度≥8 的这种单个命中即可
    # 命中 ≥2，或有 1 个长度≥8 的原样标识符 → 候选；quote 取命中最多的那个字段的 quote
    # 每步取命中数最多的 1 篇；每篇最多 3 步（按命中数）
```

## 5. 不要碰
不改 `models/mechanism.py`、`services/mechanism/*`。

## 6. 测试
- `test_generic_terms_ignored`、`test_two_terms_link`、`test_long_identifier_single_hit`、`test_unverified_fields_not_used`、`test_other_repo_not_linked`、`test_caps_per_step_and_paper`、`test_no_mechanism_returns_empty`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_mechanism_links.py apps/api/mo_api/tests/unit/test_paper_run.py
```

## 7. 验收
- [ ] 测试通过；用 P4 回归夹具（`tests/unit/fixtures_mechanism.py`）里的 hnswlib 机制 + 一张手写的 HNSW 卡片，至少链接到 `searchBaseLayer` 或 `addPoint` 所在步骤（写成测试 `test_hnswlib_fixture_links`）。

## 8. 回滚
撤销提交。

## 9. Grok Build 提示词
```text
任务 P5-13：按 docs/maintenance/refactor-tasks/P5-13-mechanism-paper-links.md 实现 services/papers/mechanism_links.py（已核对的论文原文按关键词挂到同仓机制步骤，有上限），在 run_paper_scout 里调用，加测试。不改 P4 代码。提交 "P5-13: link paper rationale to mechanism steps"。
```
