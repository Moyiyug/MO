import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'
import { installTaskFlows } from '../taskFlows.mjs'
import { installSettingsFlows } from '../settingsFlows.mjs'
import { settleReadingSurface } from '../touchGeometry.mjs'

// Visual fixtures only; never access a running API or real user data.
export default async function studioGallery(page, { output }) {
  const state = page.__frontendAcceptance
  await installReproFlows(page)
  await installTaskFlows(page)
  await installSettingsFlows(page)
  await page.route('**/api/notebooks?*', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({
    items: ['检索增强生成：从论文到实现', '小模型训练与微调', '理解 Transformer', '向量索引的效率比较', '多模态模型阅读笔记', '我的研究方法收藏'].map((title, i) => ({ ...state.data.conversations['fx-notebook'], id: `library-${i}`, title, source_count: i + 2, note_count: i + 1, message_count: 2, task_titles: [] })), total: 6,
  }) }))
  const surfaces = []
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 })
    for (const [name, path, ready] of [
      ['library', '/agent', '.mo-nb-card'],
      ['tasks', '/tasks', '.m3-fixed-task-record'],
      ['repro', '/repro', '.repro-choice-card'],
      ['settings', '/settings/keys', '.m3-key-row'],
    ]) {
      await page.goto(`${state.baseURL}${path}`)
      await page.locator(ready).first().waitFor()
      await settleReadingSurface(page)
      await page.evaluate(async () => { await Promise.all([...document.images].map(img => img.decode().catch(() => {}))) })
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
      assert.ok(overflow <= 1, `${name} at ${width} overflows by ${overflow}`)
      await page.screenshot({ path: `${output}/${name}-${width}.png`, scale: 'css', animations: 'disabled' })
      surfaces.push({ name, width, overflow })
    }
  }
  assert.equal(state.writes.length, 0)
  return { surfaces, writes: 0 }
}
