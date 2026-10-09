# P0-08 停止跟踪运行时文件

> 阶段：P0。对应：主文档 ARCH-008。前置：无。规模：S。**需要仓库所有者确认**（见 §4 第 0 步）。

## 1. 目标

把 33 个被 git 跟踪的运行时文件（SQLite 库、pytest 临时库、诊断结果、脚本输出）移出版本控制，**保留本地副本**，并收紧 `.gitignore`，防止再次提交。不改写 git 历史。

## 2. 背景

- 本地核对（基线 `607eb98`）：`git ls-files | grep -E '\.db(-wal|-shm)?$|(^|/)runtime/'` 输出 33 个文件：
  - `apps/api/runtime/mo.db`
  - `runtime/diagnostics/graph-routing-20260924/{probe.py,pytest-results.xml,result.json}`
  - `runtime/diagnostics/sse-pool-20260924/{probe.py,production.db,prototype.db,result.json}`
  - `runtime/live_brief_diagnose.json`、`runtime/live_repo_discovery.{json,md}`
  - `runtime/mo_execute_checkpoints.db-shm`、`runtime/mo_execute_checkpoints.db-wal`
  - `runtime/pytest-basetemp/**`（18 个 `test.db`/`checkpoints.db`/`test.db-journal`）
  - `runtime/run_demo_test.py`、`runtime/test_final.md`、`runtime/test_report_rag.md`
- `.gitignore` “运行时产物”段（`.gitignore:24-31`）只忽略 `runtime/*.db` 等顶层模式，不覆盖子目录与 `apps/api/runtime/`。
- 写入方：`scripts/live_repo_discovery.py:456-457、481`、`scripts/verify_paperqa_e2e.py:81`（本任务不改脚本，只改忽略规则）。
- 文档引用：`docs/MO_环境配置与网关核查.md` 提到 `runtime/` 下的部分文件名（只作历史说明，保留）。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `.gitignore` | 运行时产物段改为整体忽略 |
| 新建 `runtime/.gitkeep` | 保留目录 |
| 33 个文件 | `git rm --cached`（本地文件保留） |
| `docs/context/MO_Process.md` | 完成记录，列出移除清单 |

## 4. 逐步修改

0. **确认**：向仓库所有者确认可以停止跟踪上述文件。提醒：这些文件仍在 git 历史中；如含敏感数据，是否用 `git filter-repo` 清理历史由所有者另行决定，**本任务不做**。
1. 只读审计（不修改内容）：

```bash
git ls-files | grep -E '\.db(-wal|-shm)?$|(^|/)runtime/' | tee /tmp/mo-runtime-tracked.txt
wc -l /tmp/mo-runtime-tracked.txt     # 期望 33
```

   如数量不是 33，以实际列表为准，在完成记录中写明差异。

2. 修改 `.gitignore`，把“运行时产物”段替换为：

```gitignore
# 运行时产物（整个目录不入库，仅保留 .gitkeep）
runtime/*
!runtime/.gitkeep
apps/api/runtime/
scripts/runtime/
*.db
*.db-shm
*.db-wal
*.db-journal
```

   注意：先 `rg -n "\.db" .gitignore` 确认没有冲突的 `!` 规则；如有已跟踪的、确属源码的 `.db` 文件（本次审计没有），停止并报告。

3. 新建 `runtime/.gitkeep`（空文件）。
4. 停止跟踪（本地保留）：

```bash
xargs -a /tmp/mo-runtime-tracked.txt -d '\n' git rm --cached --quiet --
git add .gitignore runtime/.gitkeep
git status --short     # 只应出现 33 个 D 与 .gitignore、runtime/.gitkeep
```

5. 确认本地文件仍在：`ls runtime/live_repo_discovery.json apps/api/runtime/mo.db`。
6. 单独一个提交：`chore: stop tracking runtime artifacts`。

## 5. 不要改动

- 不要删除本地文件（不要用不带 `--cached` 的 `git rm`）。
- 不要改写历史（不用 `filter-repo`、`rebase`、`push --force`）。
- 不改脚本输出路径（属于后续“单一运行时根”任务）。
- 不改 `docs/` 中提到这些文件的历史说明。

## 6. 测试

```bash
git ls-files | grep -E '\.db(-wal|-shm|-journal)?$|(^|/)runtime/' | grep -v '^runtime/.gitkeep$'   # 期望无输出
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit -x
git status --short   # 测试后期望干净
```

再跑全量后端离线回归，结束后 `git status --short` 仍应干净（证明测试产物被忽略）。

## 7. 验收清单

- [ ] `git ls-files` 中没有 SQLite 文件和 `runtime/` 下文件（`.gitkeep` 除外）。
- [ ] 本地文件仍存在。
- [ ] 全量测试后工作区干净。
- [ ] 所有者确认与文件清单已记入 `MO_Process.md`。

## 8. 回滚

`git revert <提交>` 会重新跟踪这些文件（本地副本还在）；`.gitignore` 同时恢复。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P0-08：停止 git 跟踪运行时文件，保留本地副本，不改写历史。仓库所有者已确认（如果没有确认，先停下询问）。

1. 运行 git ls-files | grep -E '\.db(-wal|-shm)?$|(^|/)runtime/' > /tmp/mo-runtime-tracked.txt，确认约 33 行。
2. 把 .gitignore 中“# 运行时产物”段替换为：runtime/*、!runtime/.gitkeep、apps/api/runtime/、scripts/runtime/、*.db、*.db-shm、*.db-wal、*.db-journal（每行一条）。
3. 创建空文件 runtime/.gitkeep。
4. 运行 xargs -a /tmp/mo-runtime-tracked.txt -d '\n' git rm --cached --quiet --，然后 git add .gitignore runtime/.gitkeep。绝不使用不带 --cached 的 git rm，绝不删除本地文件。
5. 检查 git ls-files 中不再有 .db 文件或 runtime/ 文件（.gitkeep 除外），本地文件仍在。
6. 跑全量后端离线测试，结束后 git status --short 只应显示本任务的改动。
7. 提交信息：chore: stop tracking runtime artifacts。不要改脚本，不要改写历史，不要 push。
8. 在 docs/context/MO_Process.md 追加完成记录，列出移除的文件清单。
```
