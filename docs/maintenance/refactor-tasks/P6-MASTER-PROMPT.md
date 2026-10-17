# P6 总目标提示词与索引：前端重设计（UI / 版式 / 视觉）

> 日期：2026-10-17。依据：[../2026-10-17-frontend-redesign.md](../2026-10-17-frontend-redesign.md)（整体方案）、调研建议（10 条，任务里已展开）。顺序与依赖见 [P6-INDEX.md](P6-INDEX.md)。
> 分支：`feature/p6-frontend`，从 `fix/p5-approval` 合入 master 之后的 master 新建；若还没合入，就从 `fix/p5-approval` 新建。只改 `apps/web/`，**不改后端、不改接口、不发付费请求**。
> 用法：把 §2 整段粘贴给 Grok Build；**一次只做一个任务，一个任务一个提交**。任务文件写得很细，照着做，不要自己扩范围。
> **没有 CI。** 每个任务只在本地跑该任务 §6 的命令；全套只在 P6-05、P6-12、P6-19 结束时跑。

## 1. 本地命令（所有任务通用，在 `apps/web/` 下执行）

```bash
npx vitest run <文件1> <文件2>                      # 只跑指定测试
npx tsc -p tsconfig.app.json --noEmit               # 类型检查（改了 .ts/.tsx 就跑）
npx eslint <改过的文件>                              # 只检查改过的文件
node --test tests/ornament-contract.test.mjs tests/visual-ornament-contract.test.mjs   # 改了 src/index.css 就跑
npm run test:unit && npm run test:contracts && npm run lint && npm run build           # 全套：只在阶段末尾
```

## 2. 总目标提示词（≤15 行）

```text
你在仓库 MO，目录 apps/web。按 docs/maintenance/refactor-tasks/P6-INDEX.md 的顺序实施 P6-01 起的任务，提交到分支 feature/p6-frontend。
开始前：git status 必须干净；分支不存在就从 master（或 fix/p5-approval）新建；按 git log 里 "P6-xx" 前缀找下一个任务。
每个任务：完整读该任务文件 → 只改 §3 列出的文件 → 照 §4 一步一步改 → 只跑 §6 的命令 → 一个提交，信息用 §9 的建议。
红线：不改后端和 API；不删除、不放宽、不跳过已有测试（测试里的文案被你改了，就同步改测试，并在提交信息里说明）；
不 push master，不 merge，不 force push；不读、不打印 .env 和密钥；不新增依赖（P6-16 除外）；不引入网络字体。
改 src/index.css 时：不删除 .mo-ornament-* 相关类和 --mo-ornament-* 变量（tests/*.mjs 会检查）。
每次推送前跑一遍：tsc + 本次改过文件的 eslint + 相关 vitest。推送由负责人决定，默认只本地提交。
停止并报告：前置任务没完成、同一错误修两次仍失败、需要改 §3 以外的文件、需要改后端。
每完成一个任务，在 docs/context/MO_Process.md 追加一条带日期的记录：做了什么、跑了哪些命令、手动检查结果。
```
