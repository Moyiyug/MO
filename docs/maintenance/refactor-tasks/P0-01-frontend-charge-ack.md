# P0-01 前端不再自动确认“可能重复扣费”

> 阶段：P0。对应：主文档 ARCH-003（§4.3 步骤 P0-a 第一半）、PRD R-004。前置：无。规模：S。

## 1. 目标

只有当后端返回 `requires_unknown_charge_ack=true`，且用户在界面上**亲手勾选**确认后，前端才在恢复请求里发送 `acknowledge_possible_duplicate_charge: true`。其余情况一律发送 `false`。

## 2. 背景

- `apps/web/src/api/reportV3.ts:97-129` 的 `decideReportRecovery`：对 `approve_retry` 无条件把 `acknowledge_possible_duplicate_charge` 设为 `true`。
- 同文件 `:131-150` 的 `approveReportRecovery`：同样无条件 `true`。
- 后端只在上次调用结果未知时要求确认（`apps/api/mo_api/services/report_recovery_service.py:354-362`），本意是让用户知情。前端自动发送 `true` 等于跳过了 R-004 的付费审批。
- 界面组件 `apps/web/src/features/report/components/ReportRecoveryPanel.tsx` 已经会在 `unknownCharge` 为真时显示提示文案（`:56-60`），但没有勾选框。
- 调用方：`apps/web/src/features/workflow/components/ReportGenerationProgressCard.tsx:85-103`。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/web/src/api/reportV3.ts` | `decideReportRecovery` 增加参数 `chargeAcknowledged: boolean`；`approveReportRecovery` 同样增加参数 |
| `apps/web/src/features/report/components/ReportRecoveryPanel.tsx` | `unknownCharge` 为真时显示勾选框；未勾选时禁用“批准本次重试”“改为有限报告”按钮；`onDecide` 回调增加第三个参数 `chargeAcknowledged` |
| `apps/web/src/features/workflow/components/ReportGenerationProgressCard.tsx` | 把 `chargeAcknowledged` 透传给 `decideReportRecovery` |
| 对应测试文件 | 见 §6 |

## 4. 逐步修改

1. `reportV3.ts` 中 `decideReportRecovery`：

```ts
export function decideReportRecovery(
  taskId: string,
  recovery: NonNullable<ReportGenerationProgress['recovery']>,
  action: ReportRecoveryAction,
  chargeAcknowledged = false,
): Promise<{ task_status: string; requires_explicit_execute: boolean }> {
  const paid = action === 'approve_retry' || action === 'choose_bounded_report'
  const acknowledgePossibleDuplicateCharge =
    paid && recovery.requires_unknown_charge_ack === true && chargeAcknowledged === true
  // 其余请求体保持不变
}
```

2. `approveReportRecovery` 同理：增加 `chargeAcknowledged = false` 参数，`acknowledge_possible_duplicate_charge` 改为 `recovery.requires_unknown_charge_ack === true && chargeAcknowledged === true`。先用 `rg -n "approveReportRecovery" apps/web/src` 确认调用方，逐个补参数。
3. `ReportRecoveryPanel.tsx`：
   - 增加 `const [chargeAck, setChargeAck] = useState(false)`。
   - 在 `unknownCharge && (...)` 提示段下方加入：

```tsx
<label className="mt-2 flex items-center gap-2 text-sm text-amber-950">
  <input
    type="checkbox"
    checked={chargeAck}
    onChange={(event) => setChargeAck(event.target.checked)}
    aria-label="我已知晓可能产生重复费用"
  />
  我已知晓可能产生重复费用
</label>
```

   - 按钮：`const needsAck = unknownCharge && (item.action === 'approve_retry' || item.action === 'choose_bounded_report')`，`disabled={needsAck && !chargeAck}`。
   - `onDecide` 类型改为 `(action, idempotencyKey, chargeAcknowledged: boolean) => ...`，调用时传 `chargeAck`。
4. `ReportGenerationProgressCard.tsx`：`onDecide={(action, _key, ack) => { void decideReportRecovery(progress.task_id, recovery, action, ack) }}`。

## 5. 不要改动

- 后端任何文件（本任务只改前端）。
- 预算数值 `2/2/240`（后续 P1-12 改为由后端建议）。
- `idempotency_key` 的生成方式。
- 其他与恢复无关的组件和样式。

## 6. 测试

新增或更新：

- `apps/web/src/api/reportV3.test.ts`（若不存在则新建）：
  - `requires_unknown_charge_ack=false` 时，`approve_retry` 请求体 `acknowledge_possible_duplicate_charge === false`。
  - `requires_unknown_charge_ack=true` 且 `chargeAcknowledged=false` → `false`。
  - `requires_unknown_charge_ack=true` 且 `chargeAcknowledged=true` → `true`。
  - `request_replan`、`reject` 永远 `false`。
   （用 `vi.spyOn(globalThis, 'fetch')` 或项目已有的 `api` mock 方式，先查看同目录其他测试的写法。）
- `ReportRecoveryPanel` 测试：`unknownCharge` 时勾选框存在；未勾选时“批准本次重试”按钮 `disabled`；勾选后可点击且 `onDecide` 收到 `true`。

运行（`apps/web` 目录）：

```bash
npm run test:unit -- src/api src/features/report src/features/workflow
npm run test:contracts
npm run lint
npm run build
```

## 7. 验收清单

- [ ] 代码中不再存在把 `acknowledge_possible_duplicate_charge` 写死为 `true` 的地方（`rg -n "acknowledge_possible_duplicate_charge" apps/web/src`）。
- [ ] 上述 4 条 API 测试与 3 条组件测试通过。
- [ ] 前端全部测试、lint、build 通过。
- [ ] 后端无改动（`git diff --stat` 只含 `apps/web`）。

## 8. 回滚

单提交回退即可；无数据迁移。回退后行为恢复为自动确认。

## 9. Grok Build 提示词

```text
你在仓库 MO（React/Vite 前端在 apps/web）。任务 P0-01：前端不得再自动发送“可能重复扣费”的确认。

要求：
1. 修改 apps/web/src/api/reportV3.ts 的 decideReportRecovery 和 approveReportRecovery：各增加最后一个参数 chargeAcknowledged（默认 false）。只有 action 是 approve_retry 或 choose_bounded_report、且 recovery.requires_unknown_charge_ack === true、且 chargeAcknowledged === true 时，请求体 acknowledge_possible_duplicate_charge 才为 true，否则为 false。请求体其他字段保持不变。
2. 修改 apps/web/src/features/report/components/ReportRecoveryPanel.tsx：当 unknownCharge 为真时，在提示文案下方显示一个复选框“我已知晓可能产生重复费用”（aria-label 同文案）。未勾选时，“批准本次重试”和“改为有限报告”按钮 disabled。onDecide 回调增加第三个参数 chargeAcknowledged: boolean，并传入勾选状态。
3. 修改 apps/web/src/features/workflow/components/ReportGenerationProgressCard.tsx，把第三个参数透传给 decideReportRecovery。用 rg 找到 approveReportRecovery 的所有调用方并补参数。
4. 补测试：reportV3 的 4 种组合（见下）和 ReportRecoveryPanel 的勾选/禁用行为。参照同目录已有测试的 mock 写法。
   - ack 不需要 → false；需要但未勾选 → false；需要且勾选 → true；request_replan/reject → false。
5. 不要修改任何后端文件，不要改预算数值 2/2/240，不要改 idempotency_key 生成方式，不要改无关组件。
6. 在 apps/web 运行：npm run test:unit、npm run test:contracts、npm run lint、npm run build，全部通过后给出改动摘要。
```
