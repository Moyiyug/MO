import assert from 'node:assert/strict'
import { installProposalFlows } from '../proposalFlows.mjs'
import { installReproFlows } from '../reproFlows.mjs'
import { settleReadingSurface } from '../touchGeometry.mjs'

export default async function gallery(page, { output }) {
  const state = page.__frontendAcceptance
  await installReproFlows(page)
  await installProposalFlows(page)
  const density = []
  for (const [width, height] of [[1440, 900], [1366, 720], [1280, 680]]) {
    await page.setViewportSize({ width, height })
    await page.goto(`${state.baseURL}/repro`)
    const action = page.getByRole('button', { name: '预览来源', exact: true })
    await action.waitFor()
    await settleReadingSurface(page)
    const bounds = await action.boundingBox()
    const form = await page.locator('.repro-prepare').boundingBox()
    assert.ok(form && form.y + form.height <= height, 'Initial source form should fit the desktop viewport')
    assert.ok(bounds && bounds.y + bounds.height <= height, `Primary action below first screen: ${JSON.stringify({width, height, bounds})}`)
    await page.screenshot({ path: `${output}/repro-${width}-${height}.png`, scale: 'css', animations: 'disabled' })
    density.push({ width, height, bounds })
  }
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    await page.goto(`${state.baseURL}/proposals/fx-proposal`)
    const panels = page.getByRole('group', { name: '工作区面板' })
    for (const label of ['进度', '讨论', '契约']) {
      const button = panels.getByRole('button', { name: label, exact: true })
      await button.waitFor()
      if (await button.getAttribute('aria-pressed') !== 'true') await button.click()
      await settleReadingSurface(page)
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
      await page.screenshot({ path: `${output}/proposal-${['进度', '讨论', '契约'].indexOf(label)}-${width}.png`, scale: 'css', animations: 'disabled' })
    }
  }
  assert.equal(state.writes.length, 0)
  return { density, noWrites: true }
}
