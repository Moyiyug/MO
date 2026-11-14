import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'

export default async function publicStates(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installTaskFlows(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/offline-page-does-not-exist`)
  await page.getByRole('heading', { name: '没有找到这个页面', exact: true }).waitFor()
  assert.equal(await page.getByRole('navigation', { name: '全局导航', exact: true }).isVisible(), true)
  await page.screenshot({ path: `${output}/s5-page-not-found-390.png`, scale: 'css', animations: 'disabled' })
  const states = []
  for (const [status, copy] of [[404, /内容不存在|未找到.*内容|未找到任务|对象不存在/], [403, /无法访问|无权访问/], [503, /读取失败|无法读取/]]) {
    fixture.controls.taskRead = status
    await page.goto(`${state.baseURL}/tasks/s5-plan/plan`)
    await page.getByText(copy).first().waitFor()
    const text = await page.locator('main').innerText()
    assert.equal(await page.getByRole('navigation', { name: '全局导航', exact: true }).isVisible(), true)
    assert.doesNotMatch(text, /还没有任务|尚无任务/)
    await page.screenshot({ path: `${output}/s5-object-state-${status}-390.png`, scale: 'css', animations: 'disabled' })
    states.push({ status, text })
  }
  fixture.controls.taskRead = 200
  await page.getByRole('button', { name: '重试', exact: true }).click()
  await page.getByRole('button', { name: '批准计划', exact: true }).waitFor()
  assert.equal(state.writes.length, 0)
  return { states, pageVsObjectNotFoundDistinct: true, navigationRetained: true, retryReadsOnly: true, writes: 0 }
}
