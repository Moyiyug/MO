import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'

export default async function welcome(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  const requests = []
  page.on('request', request => requests.push(request.url()))
  await page.goto(`${state.baseURL}/tasks`)
  await page.getByRole('list', { name: '研究任务', exact: true }).waitFor()
  assert.equal(requests.filter(url => /(?:three|WelcomeScene|WelcomeFigure|WelcomeBlueprint)/i.test(url)).length, 0, 'Task workbench does not import welcome artwork or Three')
  const surfaces = []
  for (const reducedMotion of ['no-preference', 'reduce']) {
    await page.emulateMedia({ reducedMotion })
    for (const [width, height] of [[390, 844], [844, 390], [1440, 900]]) {
      await page.setViewportSize({ width, height })
      await page.goto(`${state.baseURL}/welcome`)
      const start = page.locator('.mo-welcome-hero .mo-welcome-action-primary')
      await start.waitFor()
      await page.evaluate(async () => {
        await document.fonts.ready
        await Promise.all(document.getAnimations().filter(animation => animation.effect?.getTiming().iterations !== Infinity).map(animation => animation.finished.catch(() => {})))
      })
      const rect = await start.boundingBox()
      assert.ok(rect && rect.y >= 0 && rect.y + rect.height <= height - (width < 600 ? 80 : 0), `Welcome action accessible in first viewport ${JSON.stringify({ width, height, reducedMotion, rect })}`)
      const overflow = await page.evaluate(() => ({ content: document.documentElement.scrollWidth, viewport: innerWidth }))
      assert.ok(overflow.content <= overflow.viewport + 1)
      surfaces.push({ width, height, reducedMotion, rect, overflow })
      await page.screenshot({ path: `${output}/s5-welcome-${width}-${height}-${reducedMotion}.png`, scale: 'css', animations: 'disabled' })
    }
  }
  assert.equal(state.writes.length, 0)
  return { surfaces, workbenchExcludesWelcomeResources: true, startVisibleWithoutScrolling: true, writes: 0 }
}
