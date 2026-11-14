import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'

export default async function regenerationRouteReturn(page, { output }) {
  const state = page.__frontendAcceptance
  const results = []
  for (const outcome of ['delayedLost', 'delayed']) {
    if (results.length) await page.goto('about:blank')
    const before = state.writes.length
    await installTaskFlows(page)
    const fixture = await installResearchFlows(page)
    Object.assign(fixture.controls, { readerContract: 'reader-support-v2', latestVersion: 3, regenerate: outcome })
    await page.goto(`${state.baseURL}/tasks/s5-report/artifacts?artifact=decision_memo&version=2`)
    await page.getByRole('button', { name: '定向再生成', exact: true }).click()
    let dialog = page.getByRole('dialog', { name: '定向再生成决策备忘', exact: true })
    const feedback = '保留切换页面前的反馈，核对证据边界。'
    await dialog.getByRole('textbox', { name: '再生成反馈', exact: true }).fill(feedback)
    await dialog.getByRole('button', { name: '预览再生成计划', exact: true }).click()
    await dialog.getByRole('region', { name: '再生成预览', exact: true }).waitFor()
    await dialog.getByRole('button', { name: '批准再生成计划', exact: true }).click()
    await page.waitForFunction(() => [...document.querySelectorAll('[role="dialog"] button')].some(button => button.textContent.trim() === '执行再生成' && !button.disabled))
    const accepted = new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('Fixture did not accept the expected request')), 10000)
      fixture.controls.onRegenerateAccepted = () => { clearTimeout(timeout); resolve() }
    })
    await dialog.getByRole('button', { name: '执行再生成', exact: true }).click()
    await accepted
    assert.equal(state.writes.length, before + 3)
    const original = structuredClone(state.writes[before + 2].body)
    await dialog.getByRole('button', { name: '关闭并保留反馈', exact: true }).click()
    await dialog.waitFor({ state: 'hidden' })
    await page.getByRole('navigation', { name: '依据分类', exact: true }).getByRole('link', { name: /证据/ }).click()
    await page.waitForURL('**/tasks/s5-report/evidence?*')
    const finished = outcome === 'delayedLost'
      ? page.waitForEvent('requestfailed', request => new URL(request.url()).pathname.endsWith('/artifacts/decision_memo/regenerate'))
      : page.waitForResponse(response => new URL(response.url()).pathname.endsWith('/artifacts/decision_memo/regenerate'))
    fixture.controls.releaseRegenerate()
    await finished
    await page.waitForLoadState('networkidle')
    assert.equal(new URL(page.url()).pathname, '/tasks/s5-report/evidence', 'Late result cannot navigate away from evidence')
    assert.equal(state.writes.length, before + 3)
    await page.getByRole('navigation', { name: '依据分类', exact: true }).getByRole('link', { name: /产物/ }).click()
    await page.getByRole('button', { name: '继续本次再生成', exact: true }).click()
    dialog = page.getByRole('dialog', { name: '定向再生成决策备忘', exact: true })
    await dialog.waitFor()
    await page.setViewportSize({ width: 390, height: 844 })
    if (outcome === 'delayedLost') {
      assert.equal(await dialog.getByRole('textbox', { name: '再生成反馈', exact: true }).inputValue(), feedback)
      const check = dialog.getByRole('button', { name: '核对本次执行结果', exact: true })
      await check.waitFor()
      await page.screenshot({ path: `${output}/s5-regeneration-return-unknown-390.png`, scale: 'css', animations: 'disabled' })
      fixture.controls.regenerate = 200
      await check.click()
    } else {
      await dialog.getByText('新版本已生成', { exact: true }).waitFor()
      await page.screenshot({ path: `${output}/s5-regeneration-return-success-390.png`, scale: 'css', animations: 'disabled' })
      await dialog.getByRole('button', { name: '查看新版本', exact: true }).click()
    }
    await page.waitForFunction(() => new URL(location.href).searchParams.get('version') === '3')
    assert.equal(state.writes.length, before + (outcome === 'delayedLost' ? 4 : 3))
    if (outcome === 'delayedLost') assert.deepEqual(state.writes[before + 3].body, original)
    assert.equal(fixture.artifacts.decision_memo.length, 3)
    assert.equal(fixture.controls.latestVersion, 4)
    results.push({ outcome, writes: state.writes.length - before })
  }
  return { results, routeReturnKeepsRequestAndFeedback: true, nowHistoricalBaseCanResumeOwnRequest: true, lateResultCannotNavigate: true, exactReplay: true, writes: 7 }
}
