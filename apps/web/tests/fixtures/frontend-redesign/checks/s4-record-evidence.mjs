import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'
import { addReproRecords } from '../reproRecords.mjs'

async function visibleBelowNavigation(locator) {
  return locator.evaluate(element => {
    const rect = element.getBoundingClientRect()
    const nav = document.querySelector('.repro-workbench-navigation').getBoundingClientRect()
    return { top: rect.top, navBottom: nav.bottom, bottom: innerHeight, visible: rect.top >= nav.bottom - 2 && rect.top < innerHeight - 32 }
  })
}

export default async function recordEvidence(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  addReproRecords(fixture)
  await page.goto(`${state.baseURL}/repro/s4-records`)
  await page.getByRole('tabpanel', { name: '结果与证据', exact: true }).locator('a[data-repro-step="duplicate-early"]').click()
  assert.equal(await page.getByRole('tab', { name: '运行记录', exact: true }).getAttribute('aria-selected'), 'true')
  const early = page.locator('#repro-step-duplicate-early-stdout-line-2')
  await early.waitFor()
  assert.match(await early.innerText(), /recall = 80/)
  await page.waitForFunction(() => {
    const line = document.getElementById('repro-step-duplicate-early-stdout-line-2')
    const nav = document.querySelector('.repro-workbench-navigation')
    return line && nav && line.getBoundingClientRect().top >= nav.getBoundingClientRect().bottom - 2 && line.getBoundingClientRect().top < innerHeight - 32
  })
  const earlyGeometry = await visibleBelowNavigation(early)
  assert.equal(await page.locator('#repro-step-duplicate-early').count(), 1)
  assert.equal(await page.locator('#repro-step-duplicate-late').count(), 1)
  await page.screenshot({ path: `${output}/s4-record-early-evidence-1440.png`, scale: 'css', animations: 'disabled' })

  fixture.runs['s4-records'].comparison.rows[0].evidence.line = 40
  fixture.runs['s4-records'].steps[0].observations[0].line = 40
  fixture.logResponses.set('duplicate-early:stdout', { status: 200, text: Array.from({ length: 60 }, (_, index) => index === 39 ? 'recall = 80' : `离线长日志第 ${index + 1} 行`).join('\n') })
  await page.goto(`${state.baseURL}/repro/s4-records`)
  await page.getByRole('tabpanel', { name: '结果与证据', exact: true }).locator('a[data-repro-step="duplicate-early"]').click()
  const deep = page.locator('#repro-step-duplicate-early-stdout-line-40')
  await deep.waitFor()
  await page.waitForFunction(() => document.activeElement?.id === 'repro-step-duplicate-early-stdout-line-40')
  await page.getByRole('tabpanel', { name: '运行记录', exact: true }).evaluate(async element => {
    await Promise.all(element.getAnimations({ subtree: true }).filter(animation => animation.effect?.getTiming().iterations !== Infinity).map(animation => animation.finished.catch(() => {})))
    await new Promise(requestAnimationFrame)
  })
  const deepGeometry = await visibleBelowNavigation(deep)
  assert.ok(deepGeometry.visible, `Deep log evidence must be visibly reachable: ${JSON.stringify(deepGeometry)}`)
  await page.screenshot({ path: `${output}/s4-record-deep-evidence-1440.png`, scale: 'css', animations: 'disabled' })

  const opened = []
  for (const [id, stream, expected] of [
    ['duplicate-late', 'stdout', 'recall = 90'],
    ['failure-no-metric', 'stdout', '失败步骤仍保留 stdout'],
    ['failure-no-metric', 'stderr', '离线错误：输入不符合条件'],
    ['missing-stream', 'stderr', '仍可读取的 stderr 样本'],
  ]) {
    await page.goto(`${state.baseURL}/repro/s4-records#repro-step-${id}`)
    const step = page.locator(`#repro-step-${id}`)
    await step.waitFor()
    assert.equal(await page.getByRole('tab', { name: '运行记录', exact: true }).getAttribute('aria-selected'), 'true', 'Direct old-step URL opens records')
    await step.getByRole('button', { name: `完整 ${stream}`, exact: true }).click()
    await step.getByText(expected, { exact: false }).last().waitFor()
    assert.ok(fixture.reads.some(path => path === `/repro/runs/s4-records/steps/${id}/logs/${stream}`))
    opened.push({ id, stream, expected })
  }
  for (const id of ['missing-stream', 'bad-hash']) {
    await page.goto(`${state.baseURL}/repro/s4-records#repro-step-${id}`)
    const step = page.locator(`#repro-step-${id}`)
    await step.getByRole('button', { name: '完整 stdout', exact: true }).click()
    await step.getByRole('alert').filter({ hasText: /日志.*(不可用|失败|无法|读取)/ }).waitFor()
    assert.ok(fixture.reads.some(path => path === `/repro/runs/s4-records/steps/${id}/logs/stdout`))
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s4-record-unavailable-390.png`, scale: 'css', animations: 'disabled' })
  assert.equal(state.writes.length, 0)
  return { earlyGeometry, deepGeometry, duplicateMetricsIndependent: true, opened, missingAndHashFailureExplained: true, noWrites: true }
}
