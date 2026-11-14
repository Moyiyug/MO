import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'
import { settleReadingSurface } from '../touchGeometry.mjs'

export default async function resultLayout(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  Object.assign(fixture.runs['s4-done'], {
    title: 'micrograd · 自动微分验证', readonly: true, verdict: 'partially_reproduced',
    env: { os: { system: 'Windows 11' }, gpu_summary: '无 GPU', python: [{ version: '3.11.15' }] },
    summary: '本次仅核对 README 示例与基础测试，尚未验证完整训练过程。\n\n示例输出与预期一致，测试日志已保留；完整实验的指标和资源条件仍需进一步确认。',
  })
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    await page.goto(`${state.baseURL}/repro/s4-done`)
    const verdict = page.getByTestId('repro-verdict')
    await verdict.waitFor()
    await settleReadingSurface(page)
    assert.ok(!(await verdict.innerText()).includes(fixture.runs['s4-done'].summary))
    await page.getByRole('region', { name: '本次验证说明' }).waitFor()
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
    if (width === 1440) {
      const main = await page.locator('.repro-result-primary').boundingBox()
      const context = await page.locator('.repro-result-context').boundingBox()
      assert.ok(main && context && context.x >= main.x + main.width)
      assert.ok(main.y < 330)
    }
    await page.screenshot({ path: `${output}/result-layout-${width}.png`, scale: 'css', animations: 'disabled' })
  }
  assert.equal(state.writes.length, 0)
  return { separatedSummary: true, desktopContextAside: true, noWrites: true }
}
