import { installProposalFlows } from '../proposalFlows.mjs'

export default async function proposalUnknown(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, allowDerivation, populated } = await installProposalFlows(page)
  controls.stage = 'contract'
  controls.contractWrite = 'acceptedLost'
  allowDerivation()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/proposals/fx-proposal`)
  await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: '契约', exact: true }).click()
  const question = page.getByRole('textbox', { name: '研究问题', exact: true })
  const draft = '服务端保存成功但回执丢失的研究问题'
  await question.fill(draft)
  await page.getByRole('button', { name: '保存契约', exact: true }).click()
  const read = page.getByRole('button', { name: '核对保存结果', exact: true })
  await read.waitFor()
  if (await question.inputValue() !== draft) throw Error('Unknown contract save lost its draft')
  controls.read = 503
  const failedRead = page.waitForResponse(response => response.url().endsWith('/proposals/fx-proposal') && response.status() === 503)
  await read.click()
  await failedRead
  if (await question.inputValue() !== draft || state.writes.length !== 1) throw Error('Failed confirmation changed draft or replayed contract save')
  controls.read = 200
  await read.click()
  await page.waitForFunction(() => [...document.querySelectorAll('button')].some(button => button.textContent?.trim() === '保存契约' && button.disabled))
  if (state.writes.length !== 1 || populated.contract.research_question !== draft || populated.contract.version !== 1) throw Error('Save confirmation rewrote or published the contract')
  await page.getByText('契约条件或引用来源已变化，请重新核对实验设计。', { exact: true }).first().waitFor()
  await page.screenshot({ path: `${output}/proposal-save-confirmed-390.png`, animations: 'disabled', scale: 'css' })
  // An independent server-confirmed review fixture makes derivation eligible again.
  allowDerivation()
  await page.reload()
  await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: '契约', exact: true }).click()
  const tasks = page.getByRole('region', { name: '派生任务', exact: true })
  await tasks.getByRole('checkbox').first().check()
  controls.derive = 'acceptedLost'
  await tasks.getByRole('button', { name: /创建 1 个任务/ }).click()
  await page.getByRole('button', { name: '核对派生结果', exact: true }).click()
  await tasks.locator('a[href="/tasks/derived-proposal-task-1/plan"]').waitFor()
  if (state.writes.length !== 2 || controls.deriveCalls !== 1 || state.writes.some(write => /approve|execute/.test(write.path))) throw Error('Derivation confirmation created, approved, or executed another task')
  await page.screenshot({ path: `${output}/proposal-derive-confirmed-390.png`, animations: 'disabled', scale: 'css' })
  return { failedReadKeepsDraft: true, savedTextConfirmedWithoutResubmission: true, plainSaveDoesNotPublishVersion: true, actualLinkedTaskConfirmsDerivation: true, noAutomaticRetryApprovalOrExecution: true }
}
