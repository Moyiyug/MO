import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'

export default async function overlaysKeyboard(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/tasks`)
  const trigger = page.getByRole('button', { name: '更多任务操作', exact: true })
  await trigger.focus()
  await page.keyboard.press('ArrowDown')
  const menu = page.getByRole('menu', { name: '任务列表操作', exact: true })
  await menu.waitFor()
  assert.equal(await menu.evaluate(element => element.contains(document.activeElement)), true)
  const geometry = await menu.boundingBox()
  assert.ok(geometry && geometry.x >= 0 && geometry.x + geometry.width <= 390 && geometry.y >= 0 && geometry.y + geometry.height <= 844, `Menu remains inside viewport: ${JSON.stringify(geometry)}`)
  await page.keyboard.press('Escape')
  await menu.waitFor({ state: 'hidden' })
  assert.equal(await trigger.evaluate(element => element === document.activeElement), true)
  await page.keyboard.press('ArrowUp')
  await menu.getByRole('menuitem', { name: '删除可删除任务', exact: true }).click()
  const deletion = page.getByRole('dialog', { name: '删除所有可删除任务', exact: true })
  await deletion.waitFor()
  assert.equal(await deletion.getByRole('button', { name: '取消', exact: true }).evaluate(element => element === document.activeElement), true, 'A destructive dialog opens at the safe action')
  for (let index = 0; index < 5; index += 1) {
    await page.keyboard.press('Tab')
    assert.equal(await deletion.evaluate(element => element.contains(document.activeElement)), true, 'Focus remains within the modal')
  }
  await page.screenshot({ path: `${output}/s5-overlay-dialog-390.png`, scale: 'css', animations: 'disabled' })
  await page.keyboard.press('Escape')
  await deletion.waitFor({ state: 'hidden' })
  assert.equal(await trigger.evaluate(element => element === document.activeElement), true, 'Dialog returns to the surviving menu trigger')

  await page.goto(`${state.baseURL}/tasks/s5-plan/plan`)
  await page.getByRole('button', { name: /^评分权重/ }).click()
  const weight = page.locator('#rubric-reproducibility')
  await weight.fill('0.55')
  const approve = page.getByRole('button', { name: '批准计划', exact: true })
  await approve.click()
  const approval = page.getByRole('dialog', { name: '确认批准计划？', exact: true })
  await approval.waitFor()
  assert.equal(await approval.getByRole('button', { name: '取消', exact: true }).evaluate(element => element === document.activeElement), true)
  await page.keyboard.press('Escape')
  await approval.waitFor({ state: 'hidden' })
  assert.equal(await approve.evaluate(element => element === document.activeElement), true)
  assert.equal(await weight.inputValue(), '0.55', 'Closing the confirmation cannot discard the existing draft')
  assert.equal(state.writes.length, 0, 'Keyboard exploration cannot approve, execute, or delete')
  return { menuKeyboard: true, geometry, safeInitialDialogFocus: true, focusTrappedAndReturned: true, draftPreserved: true, writes: 0 }
}
