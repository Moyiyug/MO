import { installProposalFlows } from '../proposalFlows.mjs'

export default async function proposalTaskReturn(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, populated, allowDerivation } = await installProposalFlows(page)
  controls.stage = 'contract'
  allowDerivation()
  populated.task_proposals[0].task_id = 'derived-proposal-task-1'
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/proposals/fx-proposal`)
  await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: '契约', exact: true }).click()
  const taskPath = '/tasks/derived-proposal-task-1/plan'
  await page.locator(`a[href="${taskPath}"]`).click()
  await page.getByRole('link', { name: '返回来源开题', exact: true }).waitFor()
  await page.getByRole('heading', { name: '离线派生任务：等待明确批准', exact: true }).waitFor()
  await page.screenshot({ path: `${output}/proposal-derived-plan-390.png`, animations: 'disabled', scale: 'css' })
  await page.getByRole('link', { name: '返回来源开题', exact: true }).click()
  await page.waitForURL(`${state.baseURL}/proposals/fx-proposal`)
  await page.getByRole('link', { name: '返回开题', exact: true }).waitFor()
  if (await page.getByRole('link', { name: '开题', exact: true }).getAttribute('aria-current') !== 'page') throw Error('Returning from a task selected another destination')
  await page.getByRole('link', { name: '返回开题', exact: true }).click()
  await page.waitForURL(`${state.baseURL}${taskPath}`)
  if (state.writes.length) throw Error('Reading a linked task/returning to its proposal started an operation')
  return { sourceProposalIdentity: true, backReturnsToOriginatingTask: true, planStillAwaitingApproval: true, noWrites: true }
}
