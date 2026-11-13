import { installProposalFlows } from '../proposalFlows.mjs'

export default async function proposalConflict(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, populated } = await installProposalFlows(page)
  controls.stage = 'contract'
  controls.contractWrite = 409
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/proposals/fx-proposal`)
  await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: '契约', exact: true }).click()
  const question = page.getByRole('textbox', { name: '研究问题', exact: true })
  const draft = '冲突发生后需要保留的本地问题和验证范围'
  await question.fill(draft)
  populated.contract = { ...populated.contract, research_question: '另一会话保存的新问题' }
  await page.getByRole('button', { name: '保存契约', exact: true }).click()
  await page.getByRole('alert').first().waitFor()
  if (await question.inputValue() !== draft) throw Error('Contract conflict replaced local changes')
  const load = page.getByRole('button', { name: /(?:载入|加载)(?:最新|服务端)/ }).first()
  await load.waitFor()
  controls.read = 503
  const failed = page.waitForResponse(response => response.url().endsWith('/proposals/fx-proposal') && response.status() === 503)
  await load.click()
  await failed
  await page.getByText(/(?:载入|加载|读取).*(?:失败|未能)|无法.*(?:载入|加载|读取)/).first().waitFor()
  if (await question.inputValue() !== draft) throw Error('Failed explicit contract reload replaced local changes')
  await page.screenshot({ path: `${output}/proposal-conflict-390.png`, animations: 'disabled', scale: 'css' })
  controls.read = 200
  await load.click()
  await page.waitForFunction(value => document.querySelector('textarea[aria-label="研究问题"],input[aria-label="研究问题"]')?.value === value, populated.contract.research_question)
  if (state.writes.length !== 1 || !state.writes[0].path.endsWith('/contract')) throw Error('Loading current contract repeated a mutation')
  return { conflictDraftPreserved: true, failedReloadKeepsDraft: true, explicitReloadUpdatesToServerText: true, noAutomaticRetry: true }
}
