import { installProposalFlows } from '../proposalFlows.mjs'

export default async function proposalContract(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, allowDerivation, populated } = await installProposalFlows(page)
  controls.stage = 'contract'
  allowDerivation()
  await page.setViewportSize({ width: 390, height: 844 })
  const openContract = async () => {
    await page.goto(`${state.baseURL}/proposals/fx-proposal`)
    await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: '契约', exact: true }).click()
    await page.getByRole('textbox', { name: '研究问题', exact: true }).waitFor()
  }
  await openContract()
  const originalTasks = page.getByRole('region', { name: '派生任务', exact: true })
  await originalTasks.getByRole('checkbox').first().check()
  if (await originalTasks.getByRole('button', { name: /创建 1 个任务/ }).isDisabled()) throw Error('Server-approved saved contract cannot be selected for derivation')
  const question = page.getByRole('textbox', { name: '研究问题', exact: true })
  const draft = '未保存的研究问题，保留输入与评价边界。'
  await question.fill(draft)
  await page.getByText(/未保存/).first().waitFor()
  if (!await originalTasks.getByRole('button', { name: /创建 1 个任务/ }).isDisabled()) throw Error('Unsaved contract is presented as ready for derivation')
  const panels = page.getByRole('group', { name: '工作区面板' })
  await panels.getByRole('button', { name: '讨论', exact: true }).click()
  await panels.getByRole('button', { name: '契约', exact: true }).click()
  if (await question.inputValue() !== draft) throw Error('Panel switching lost unsaved contract text')
  await panels.getByRole('button', { name: '进度', exact: true }).click()
  const rail = page.getByRole('complementary', { name: '开题阶段', exact: true })
  await rail.getByRole('button', { name: /1\. 明确问题/ }).click()
  await panels.getByRole('button', { name: '契约', exact: true }).click()
  if (await question.inputValue() !== draft) throw Error('Viewing an earlier stage lost unsaved contract text')
  await panels.getByRole('button', { name: '进度', exact: true }).click()
  await rail.locator('[aria-current="step"]').click()
  await panels.getByRole('button', { name: '契约', exact: true }).click()
  await page.getByRole('button', { name: '保存契约', exact: true }).click()
  await page.getByRole('alert').first().waitFor()
  if (await question.inputValue() !== draft) throw Error('Contract save failure lost input')
  controls.contractWrite = 'delayed'
  const saving = page.waitForRequest(request => request.method() === 'PATCH' && request.url().endsWith('/contract'))
  await page.getByRole('button', { name: '保存契约', exact: true }).click()
  await saving
  const later = `${draft}\n请求之后继续输入的条件。`
  await question.fill(later)
  if (!controls.releaseContract) throw Error('Delayed contract request not captured')
  const saved = page.waitForResponse(response => response.url().endsWith('/contract') && response.request().method() === 'PATCH')
  controls.releaseContract()
  await saved
  await page.getByText(/未保存/).first().waitFor()
  if (await question.inputValue() !== later) throw Error('Late contract response erased newer input')
  await page.screenshot({ path: `${output}/proposal-contract-late-390.png`, animations: 'disabled', scale: 'css' })
  // Begin an independent derivation example with a server-confirmed checked contract.
  allowDerivation()
  await openContract()
  const tasks = page.getByRole('region', { name: '派生任务', exact: true })
  await tasks.getByRole('checkbox').first().check()
  const create = tasks.getByRole('button', { name: /创建 1 个任务/ })
  await create.click()
  await page.getByRole('alert').first().waitFor()
  if (!await tasks.getByRole('checkbox').first().isChecked()) throw Error('Failed derivation lost selection')
  controls.derive = 'delayed'
  const deriving = page.waitForRequest(request => request.method() === 'POST' && request.url().endsWith('/derive'))
  await create.evaluate(button => { button.click(); button.click() })
  await deriving
  if (!await tasks.getByRole('checkbox').first().isDisabled()) throw Error('Pending derivation permits conflicting selection')
  if (!controls.releaseDerive) throw Error('Delayed derivation request not captured')
  controls.releaseDerive()
  await tasks.locator('a[href="/tasks/derived-proposal-task-1/plan"]').waitFor()
  if (controls.deriveCalls !== 2) throw Error(`Duplicate derivation: ${controls.deriveCalls}`)
  if (state.writes.some(write => /approve|execute/.test(write.path))) throw Error('Derivation automatically approved or executed task')
  const selected = state.writes.filter(write => write.path.endsWith('/derive'))
  if (selected.some(write => write.body.proposal_ids.join(',') !== populated.task_proposals[0].id)) throw Error('Derivation target changed')
  await page.screenshot({ path: `${output}/proposal-derived-390.png`, animations: 'disabled', scale: 'css' })
  const writesBeforeNavigation = state.writes.length
  await tasks.locator('a[href="/tasks/derived-proposal-task-1/plan"]').click()
  await page.getByRole('link', { name: '返回来源开题', exact: true }).click()
  await page.waitForURL(`${state.baseURL}/proposals/fx-proposal`)
  await page.getByRole('link', { name: '返回开题', exact: true }).waitFor()
  if (await page.getByRole('link', { name: '开题', exact: true }).getAttribute('aria-current') !== 'page') throw Error('Return from derived task lost the proposal navigation identity')
  if (state.writes.length !== writesBeforeNavigation) throw Error('Opening the derived task or returning to proposal started an operation')
  return { panelSwitchDraftPreserved: true, failedContractPreserved: true, lateContractPreserved: true, deriveFailureSelectionPreserved: true, duplicateCreateGuarded: true, createdTaskLink: true, sourceProposalRoundtrip: true, noApproveOrExecute: true }
}
