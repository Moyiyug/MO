import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'
import { installSettingsFlows } from '../settingsFlows.mjs'
import { settleReadingSurface } from '../touchGeometry.mjs'

export default async function gallery(page, { output }) {
  const state = page.__frontendAcceptance
  await installReproFlows(page)
  await installSettingsFlows(page)
  state.data.conversations['fx-notebook'].title = '检索增强生成：从论文到实现'
  state.data.messages['fx-notebook'].items[1].content = '## 从检索到回答，一起读懂 RAG\n\n可以把这个过程分成三个步骤：先找到相关资料，再把资料交给模型，最后检查回答是否有依据。\n\n### 1. 先理解数据如何进入系统\n\n阅读文档切分与索引入口，关注每段文本如何保存来源信息。这样才能在回答中回到原文。[S1.1]\n\n### 2. 沿一次查询追踪执行过程\n\n- **检索**：找到与问题相关的片段。\n- **生成**：将检索内容组织进上下文。\n- **验证**：检查答案是否被来源支持。\n\n下一步可以打开来源，沿着调用链逐段阅读。'
  const surfaces = []
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    await page.goto(`${state.baseURL}/agent/fx-notebook`)
    await page.locator('.mo-nb-chat-scroll').waitFor()
    await settleReadingSurface(page)
    await page.locator('.mo-nb-chat-scroll').evaluate(el => { el.scrollTop = 0 })
    await page.screenshot({ path: `${output}/conversation-${width}.png`, scale: 'css', animations: 'disabled' })
    if (width === 390) {
      await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: 'Studio', exact: true }).click()
      await page.getByRole('region', { name: 'Studio', exact: true }).waitFor()
      await settleReadingSurface(page)
    }
    await page.screenshot({ path: `${output}/studio-${width}.png`, scale: 'css', animations: 'disabled' })
    for (const [name, path, ready] of [
      ['repro-detail', '/repro/s4-awaiting_approval', '.repro-current-card'],
      ['memory', '/settings/memory', '#settings-memory'],
    ]) {
      await page.goto(`${state.baseURL}${path}`)
      await page.locator(ready).first().waitFor()
      await settleReadingSurface(page)
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
      assert.ok(overflow <= 1, `${name} overflows at ${width}`)
      if (name === 'memory') {
        const ownership = await page.locator('.m3-settings').evaluate(el => ({
          outer: getComputedStyle(el).overflowY,
          nav: getComputedStyle(el.querySelector('.m3-settings-nav')).overflowY,
          body: getComputedStyle(el.querySelector('.m3-settings-body')).overflowY,
          canScroll: el.scrollHeight > el.clientHeight,
        }))
        assert.equal(ownership.outer, 'auto')
        assert.equal(ownership.nav, 'visible')
        assert.equal(ownership.body, 'visible')
        assert.ok(ownership.canScroll)
        if (width === 1440) await page.getByRole('link', { name: '关于 MO', exact: true }).scrollIntoViewIfNeeded()
        await page.locator('.m3-settings').evaluate(el => { el.scrollTop = 0 })
        surfaces.push({ name, width, ownership })
      }
      await page.screenshot({ path: `${output}/${name}-${width}.png`, scale: 'css', animations: 'disabled' })
    }
  }
  assert.equal(state.writes.length, 0)
  return { surfaces, noWrites: true }
}
