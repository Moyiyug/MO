import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'
import { installTaskFlows } from '../taskFlows.mjs'
import { installSettingsFlows } from '../settingsFlows.mjs'
import { settleReadingSurface } from '../touchGeometry.mjs'

export default async function gallery(page, { output }) {
  const state = page.__frontendAcceptance
  const repro = await installReproFlows(page)
  await installTaskFlows(page)
  await installSettingsFlows(page)
  repro.history[59].title = 'micrograd：理解自动微分与反向传播'
  repro.history[59].verdict = 'blocked'
  repro.history[58].title = 'pygcn：验证图卷积网络的训练过程'
  repro.history[58].verdict = 'partially_reproduced'
  const checks = []
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 680 })
    for (const [name, path, ready] of [
      ['repro-history', '/repro?view=history', '.repro-history-row'],
      ['task-create', '/tasks/new', '.m3-create-actions button[type="submit"]'],
      ['notebook-create', '/agent/new', 'button[type="submit"]'],
      ['tasks', '/tasks', '.m3-fixed-task-record'],
      ['notebooks', '/agent', '.mo-nb-card'],
      ['settings', '/settings/keys', '.m3-key-row'],
    ]) {
      await page.goto(`${state.baseURL}${path}`)
      await page.locator(ready).first().waitFor()
      await settleReadingSurface(page)
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
      assert.ok(overflow <= 1, `${name} overflow at ${width}`)
      const first = await page.locator(ready).first().boundingBox()
      if (width === 1280) assert.ok(first && first.y + first.height <= 680, `${name} initial control/record is below the first screen`)
      checks.push({ name, width, first, overflow })
      await page.screenshot({ path: `${output}/${name}-${width}.png`, animations: 'disabled', scale: 'css' })
    }
  }
  assert.equal(state.writes.length, 0)
  return { checks, noWrites: true }
}
