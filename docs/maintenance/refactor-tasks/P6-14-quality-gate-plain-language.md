# P6-14 状态措辞（2/2）：质量门禁先给结论，代码放小字，每项带下一步

> 对应建议 8。前置：P6-13。规模：M（1 个提交）。

## 1. 目标
1. 质量门禁区先给**一句话结论**（如"可以阅读，但有 1 项关键限制：缺少复现运行记录"）；
2. 每个问题显示：人话标题 + 影响 + 下一步按钮；内部代码、原始英文 message 放进"技术详情"折叠；
3. 综合分和六个维度折叠为"质量详情"；
4. "确定性门禁未通过"改成人话；报告快照状态（草稿/受阻/已确认）措辞更清楚。

## 2. 背景（已核对）
- `features/report/components/QualityGatePanel.tsx`（55 行）：`blocking_issues` 红框列表 `<li aria-label={issue.code}>` 里显示 `<p className="font-mono">{issue.code}</p>` 和 `issue.message`，再 `issueLinks(...)`（制品链接、`查看相关论断`、证据链接）；`non_blocking_issues` + `evaluator_warnings` 琥珀框；"综合分 N"；六个维度卡 `data-testid="quality-dimension-<dim>"`；右侧文案 `确定性门禁未通过 / 未通过门禁 / 通过门禁`。
- `QualityGatePanel.test.tsx` 的约束（**必须保持通过**）：
  - 六个 `quality-dimension-*` testid 都在；
  - `A critical evidence reference is missing.`（issue.message）和 `综合分 98` 都能 `getByText` 到，且 message 在综合分**之前**（`compareDocumentPosition`）；
  - `getByRole('listitem', { name: 'EVIDENCE_REFERENCE_MISSING' })`（所以 `<li aria-label={issue.code}>` 必须保留）；其中三条链接文案 `证据图谱`、`查看相关论断`、`证据 E01 · 原始实验论文（表 2）` 与 href 不变；
  - `确定性门禁未通过` 文案（第三个用例）；
  - 重复 code 不产生 key 警告。
- `ReportConfirmBar.tsx` 文案：`存在关键质量问题，不能确认。`（测试断言，保留）、`所选版本没有匹配的质量评估，不能确认。`、`该版本已确认。`、`确认后任务进入完成状态。`；按钮 `按最新规则复检`、`导出 Markdown`、`确认版本 N`（`aria-label="确认报告版本 N"`）。
- `ReportArticleHeader.tsx` 的 `MetricChip label="快照状态"`，值来自 `REPORT_SNAPSHOT_STATUS_COPY`（`uiCopy.ts`：`draft 草稿 / blocked 受阻 / confirmed 已确认`）。
- `ReportOverviewView.tsx` 已有 `recheckQuality`，`ReportConfirmBar` 的 `onRecheck`。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/features/report/components/QualityGatePanel.tsx` | 重排 |
| `apps/web/src/features/report/QualityGatePanel.test.tsx` | 新增用例；原用例不改 |
| `apps/web/src/lib/uiCopy.ts` | `REPORT_SNAPSHOT_STATUS_COPY` 措辞 |
| `apps/web/src/features/report/ReportOverviewView.tsx` | 传 `onRecheck` 给面板 |
| `apps/web/src/index.css` | `.mo-gate-*` |

## 4. 步骤
1. `QualityGatePanel.tsx` 新增可选 props：`onRecheck?: () => void`、`recheckPending?: boolean`。
2. 顶部结论块（在 `h2` 之后、问题列表之前）：
```tsx
<p className="mo-gate-verdict" role="status" data-tone={blockers > 0 || !deterministicPassed ? 'red' : warnings > 0 ? 'amber' : 'green'}>
  {verdict}
</p>
```
   `verdict` 规则（写成同文件内的纯函数 `gateVerdict(evaluation)`，并导出以便测试）：
   - 有关键问题：`有 ${n} 项关键问题需要处理：${前两个 issueCopyFor(code).title 用"、"连接}${n > 2 ? ' 等' : ''}`；
   - 无关键问题但 `!deterministic_gate_passed`：`自动检查还没有全部通过，暂时不能确认`；
   - 无关键问题、有警告：`可以阅读，有 ${m} 项提示可留意`；
   - 否则：`通过质量检查，可以确认`。
3. 每个 issue 的 `<li aria-label={issue.code}>` **保留**，内部改为：
   - 标题 `<p className="font-medium">{issueCopyFor(code).title}</p>`；
   - 影响 `<p className="text-sm">{issueCopyFor(code).impact}</p>`；
   - 下一步：`<p className="text-sm">下一步：{copy.next}</p>`；`nextKind === 'recheck'` 且传了 `onRecheck` 时再加按钮 `按最新规则复检`（`Button size="sm" variant="outline"`）；`open_artifact/open_evidence` 已由原 `issueLinks` 提供链接，保留不动；
   - `<details className="mo-gate-tech"><summary>技术详情</summary><p className="font-mono text-xs">{issue.code}</p><p className="text-xs">{issue.message}</p></details>`（**英文 message 必须仍在 DOM 里**，原测试用 `getByText` 找它；`<details>` 折叠内文本 `getByText` 可以找到）。
   - 未知代码走兜底，页面上不会出现全大写代码（代码只在"技术详情"里）。
4. 删除原来在列表里直接显示的 `<p className="font-mono ...">{issue.code}</p>`。
5. 综合分与六维度：包进 `<details className="mo-gate-detail"><summary>质量详情（综合分 {aggregate_score}）</summary>…原有"综合评估"行 + 维度网格…</details>`。**注意：测试 `getByText('综合分 98')` 需要这行文字存在**——保持原有 `<p>综合分 {evaluation.aggregate_score}</p>` 在 `<details>` 内（DOM 里存在即可），并且位置仍在 blocker 文本之后。`summary` 里不要再重复写"综合分 98"这个完全相同的字符串（`getByText` 会命中多个而报错）：summary 写成 `质量详情（六个维度）`。
6. 右侧的 `确定性门禁未通过 / 未通过门禁 / 通过门禁` 文案原样保留（测试用 `getByText('确定性门禁未通过')` 精确匹配，**不要**在同一个元素里追加文字）；需要补充说明时，另起一个相邻的 `<span className="text-xs">自动检查未全部通过</span>`。
7. `uiCopy.ts`：`REPORT_SNAPSHOT_STATUS_COPY` 改为 `{ draft: '草稿，待确认', blocked: '有关键问题，暂不能确认', confirmed: '已确认' }`；先 `rg -n "草稿|受阻" src --glob '*.test.*'` 看有哪些测试断言旧文案，同步修改这些断言（只改文案，不改逻辑）。
8. `ReportOverviewView.tsx`：给 `<QualityGatePanel>` 传 `onRecheck={() => void recheckQuality()}` 与 `recheckPending={recheck.isPending}`。
9. `index.css`：
```css
  .mo-gate-verdict { margin: var(--mo-space-4) 0 0; padding: var(--mo-space-3) var(--mo-space-4); border-left: 3px solid var(--mo-line); font-size: var(--mo-text-base); font-weight: 600; }
  .mo-gate-verdict[data-tone='red'] { border-color: var(--mo-danger); background: oklch(0.97 0.025 26); }
  .mo-gate-verdict[data-tone='amber'] { border-color: var(--mo-amber-line); background: var(--mo-amber-bg); }
  .mo-gate-verdict[data-tone='green'] { border-color: var(--mo-success); background: oklch(0.97 0.03 162); }
  .mo-gate-tech, .mo-gate-detail { margin-top: var(--mo-space-3); font-size: var(--mo-text-xs); color: var(--mo-ink-muted); }
  .mo-gate-tech > summary, .mo-gate-detail > summary { cursor: pointer; width: fit-content; }
```
10. 新增测试（追加到 `QualityGatePanel.test.tsx` 的新 `describe('plain language')`）：
   - `gateVerdict`：有 1 个关键问题（`REPRODUCTION_RUN_LOG_REQUIRED`）→ 文案含 `缺少复现运行记录` 且不含 `REPRODUCTION`；无问题且通过 → `通过质量检查，可以确认`。
   - 面板渲染该 code 时：页面可见文本里出现 `缺少复现运行记录`；`REPRODUCTION_RUN_LOG_REQUIRED` 只出现在 `<details>`（用 `within(details)` 找到）；未知代码 `FOO_BAR_BAZ` 渲染兜底标题。
   - `nextKind === 'recheck'`（`NARRATIVE_SECTION_MISSING`）且传 `onRecheck` 时出现 `按最新规则复检` 按钮并可点击。

## 5. 不要碰
`ReportConfirmBar` 的 `存在关键质量问题，不能确认。` 等文案；`aria-label={issue.code}`；后端；`research_quality.py`。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/features/report/QualityGatePanel.test.tsx src/features/report/ReportOverviewView.test.tsx src/features/report/components/ReportArticle.test.tsx src/lib/statusCopy.test.ts
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/features/report src/lib/uiCopy.ts
```
手动（报告页底部质量门禁；用有关键问题的任务）：
- [ ] 一句话结论在最上面；问题列表是人话，没有全大写代码。
- [ ] 点"技术详情"才看到代码和英文原文。
- [ ] 综合分与六维度默认折叠。
- [ ] 能复检的问题有"按最新规则复检"按钮。

## 7. 验收
§6 全部通过；原 `QualityGatePanel.test.tsx` 的 4 个用例**没有被改动或删除**。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-14：按 docs/maintenance/refactor-tasks/P6-14-quality-gate-plain-language.md 重排 QualityGatePanel，使用 statusCopy，并保持原有测试通过。只跑 §6。提交 "P6-14: quality gate verdict and plain-language issues".
```
