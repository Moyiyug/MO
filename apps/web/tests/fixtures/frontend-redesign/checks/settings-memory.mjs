import { installLearningFlows } from '../learningFlows.mjs'

export default async function settingsMemory(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, memory } = await installLearningFlows(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  const trigger = page.getByRole('button', { name: '对话设置', exact: true })
  await trigger.click()
  await page.getByRole('menuitem', { name: '学习目标与对话设置', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '学习目标与对话设置', exact: true })
  const goal = dialog.getByRole('textbox', { name: '我想搞懂什么', exact: true })
  const draft = '冲突之后仍需要保留的学习目标'
  await goal.fill(draft)
  await dialog.getByRole('button', { name: '保存', exact: true }).click()
  await dialog.getByRole('button', { name: '载入最新设置', exact: true }).waitFor()
  if (await goal.inputValue() !== draft) throw Error('Settings409 discarded draft')
  const patch = state.writes.find(write => write.path.endsWith('/settings'))
  if (patch.body.expected_revision !== 1) throw Error('Settings write omitted original revision')
  controls.settingsRead = 503
  const failedRead = page.waitForResponse(response => response.url().endsWith('/settings') && response.request().method() === 'GET' && response.status() === 503)
  await dialog.getByRole('button', { name: '载入最新设置', exact: true }).click()
  await failedRead
  await dialog.getByText(/载入.*失败|读取.*失败|无法.*读取|无法.*载入/).first().waitFor()
  if (await goal.inputValue() !== draft) throw Error('Failed explicit reload discarded draft')
  await page.screenshot({ path: `${output}/settings-conflict-390.png`, animations: 'disabled', scale: 'css' })
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  const proposed = page.getByRole('group', { name: '待确认的记忆', exact: true })
  await proposed.getByRole('button', { name: '记住', exact: true }).click()
  await page.getByRole('alert').filter({ hasText: /记忆/ }).first().waitFor()
  if (memory.status !== 'proposed' || !await proposed.getByRole('button', { name: '记住', exact: true }).isVisible()) throw Error('Failed global memory action falsely accepted')
  await proposed.scrollIntoViewIfNeeded()
  const geometry = await proposed.evaluate(el => ({ width: el.clientWidth, scroll: el.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth, text: el.innerText }))
  if (geometry.scroll > geometry.width + 1 || geometry.page > geometry.viewport + 1 || !geometry.text.includes(memory.content)) throw Error(`Long memory text clipped: ${JSON.stringify(geometry)}`)
  await page.screenshot({ path: `${output}/memory-failure-390.png`, animations: 'disabled', scale: 'css' })
  if (state.writes.length !== 2) throw Error(`Unexpected settings/memory writes ${JSON.stringify(state.writes)}`)
  return { revisionBound: true, conflictDraftPreserved: true, failedReloadPreserved: true, globalMemoryStillNeedsConfirmation: true, geometry }
}
