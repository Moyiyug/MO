# P0-08 停止跟踪运行时文件

> 阶段：P0。对应：主文档 ARCH-008。前置：无。规模：S。**仓库所有者已确认（2026-10-09）**：停止跟踪运行时文件。从 git 历史中清除是另一件事，见 §10，需另行明确批准。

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

0. 所有者已确认停止跟踪，无需再问。提醒：本任务完成后这些文件仍在 git 历史中；清理历史见 §10，**本任务不做**。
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
- 不要改写历史（不用 `filter-repo`、`rebase`、`push --force`）。§10 只是给所有者的参考说明，不属于本任务。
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
- [ ] 所有者确认（2026-10-09）与文件清单已记入 `MO_Process.md`。

## 8. 回滚

`git revert <提交>` 会重新跟踪这些文件（本地副本还在）；`.gitignore` 同时恢复。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P0-08：停止 git 跟踪运行时文件，保留本地副本，不改写历史。仓库所有者已于 2026-10-09 确认，直接执行。不要做任务文件第 10 节的历史清理。

1. 运行 git ls-files | grep -E '\.db(-wal|-shm)?$|(^|/)runtime/' > /tmp/mo-runtime-tracked.txt，确认约 33 行。
2. 把 .gitignore 中“# 运行时产物”段替换为：runtime/*、!runtime/.gitkeep、apps/api/runtime/、scripts/runtime/、*.db、*.db-shm、*.db-wal、*.db-journal（每行一条）。
3. 创建空文件 runtime/.gitkeep。
4. 运行 xargs -a /tmp/mo-runtime-tracked.txt -d '\n' git rm --cached --quiet --，然后 git add .gitignore runtime/.gitkeep。绝不使用不带 --cached 的 git rm，绝不删除本地文件。
5. 检查 git ls-files 中不再有 .db 文件或 runtime/ 文件（.gitkeep 除外），本地文件仍在。
6. 跑全量后端离线测试，结束后 git status --short 只应显示本任务的改动。
7. 提交信息：chore: stop tracking runtime artifacts。不要改脚本，不要改写历史，不要 push。
8. 在 docs/context/MO_Process.md 追加完成记录，列出移除的文件清单。
```

## 10. 可选：从 git 历史中清除（需另行明确批准，本任务不做）

> **警告**：本节只供仓库所有者参考。它会改写全部提交哈希并需要强制推送。执行前必须由所有者**另行明确批准**，并指定执行人和时间窗口。上面的 P0-08 任务和任何弱模型任务都**不得**执行本节。

什么时候值得做：历史中的文件含敏感数据（密钥、个人数据、私有内容），或仓库体积明显受这些文件拖累。只是“看着乱”不值得做。

### 10.1 影响

- 所有提交哈希都会改变：已打开的 PR、fork、其他分支、引用了提交哈希的文档和 issue（例如 PR #4 合并提交 `a2d6c98`）都会失效或对不上。
- 需要强制推送（`--force`）覆盖 `origin` 上的所有分支和标签；分支保护规则可能需要临时放开。
- 每个协作者都必须**重新克隆**。不能 `pull`，否则旧历史会被重新推回来。
- GitHub 上已有的 PR 引用、fork 和缓存可能仍保留旧对象；要彻底删除需联系 GitHub Support。
- 如果文件里有密钥，**必须先轮换密钥**。清理历史不能让已泄露的密钥变安全。

### 10.2 步骤（批准后执行）

1. 宣布冻结窗口：通知所有协作者停止推送，合并或关闭在途 PR。
2. 完整备份（保存到仓库外，保留到确认无误为止）：

```bash
git clone --mirror https://github.com/Moyiyug/MO.git MO-backup-$(date +%Y%m%d).git
```

3. 安装工具：`pip install git-filter-repo`（或用系统包管理器）。
4. 在**新的** mirror 克隆上操作（不要在日常工作目录里操作）：

```bash
git clone --mirror https://github.com/Moyiyug/MO.git MO-purge.git
cd MO-purge.git
git filter-repo --invert-paths \
  --path runtime/ \
  --path apps/api/runtime/ \
  --path-glob '*.db' --path-glob '*.db-shm' --path-glob '*.db-wal' --path-glob '*.db-journal'
```

   如需保留 `runtime/.gitkeep`，清理后再在正常克隆里重新提交一次。

5. 验证：

```bash
git log --all --oneline -- runtime apps/api/runtime | head      # 期望无输出
git rev-list --all --objects | grep -E '\.db(-wal|-shm|-journal)?$|(^|/)runtime/'   # 期望无输出
git count-objects -vH
```

   再从 `MO-purge.git` 克隆一份工作副本，跑全量离线测试，确认源码没有被误删。
6. 推送（filter-repo 会删除 `origin` 远程，需要重新添加）：

```bash
git remote add origin https://github.com/Moyiyug/MO.git
git push --force --mirror origin
```

   如果不想覆盖所有引用，可以改为逐个推送分支和标签：`git push --force origin <branch>`。
7. 通知所有协作者：删除旧克隆，重新 `git clone`；本地未推送的工作用 `git format-patch` 导出，再在新克隆里应用。
8. 在 `docs/context/MO_Process.md` 记录执行时间、新旧 HEAD 哈希和备份位置。
