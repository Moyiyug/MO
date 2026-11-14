import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'
import { addReproRecords } from '../reproRecords.mjs'

async function settle(page) {
  await page.evaluate(async () => {
    await Promise.all(document.getAnimations().filter(animation => animation.effect?.getTiming().iterations !== Infinity).map(animation => animation.finished.catch(() => {})))
    await new Promise(requestAnimationFrame)
    await new Promise(requestAnimationFrame)
  })
}

export default async function recordState(page) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  addReproRecords(fixture)
  await page.goto(`${state.baseURL}/repro/s4-records`)
  const results = page.getByRole('tabpanel', { name: '结果与证据', exact: true })
  const evidence = results.locator('a[data-repro-step="duplicate-early"]')
  await evidence.click()
  const line = page.locator('#repro-step-duplicate-early-stdout-line-2')
  await line.waitFor()
  await settle(page)
  const freshFocus = await page.evaluate(() => document.activeElement?.id)
  const logReads = () => fixture.reads.filter(path => path.endsWith('/duplicate-early/logs/stdout')).length
  const firstReads = logReads()
  await page.getByRole('tab', { name: '结果与证据', exact: true }).click()
  await evidence.click()
  await settle(page)
  const cachedFocus = await page.evaluate(() => document.activeElement?.id)
  const cachedReads = logReads()

  const single = { id: 'poll-single', seq: 1, stage: 'experiment', kind: 'command', command: 'python poll_fixture.py', purpose: '正在读取的重复步骤', status: 'verified', verified: true, exit_code: 0, started: 1794528000, finished: 1794528001, observations: [] }
  const run = fixture.runs['s4-running']
  Object.assign(run, { steps: [single], stage: 'experiment', timeline: [] })
  fixture.logResponses.set('poll-single:stderr', { status: 200, text: '用户正在读取的 stderr 内容\n' })
  await page.goto(`${state.baseURL}/repro/s4-running#repro-step-poll-single`)
  const firstStep = page.locator('#repro-step-poll-single')
  await firstStep.getByRole('button', { name: '完整 stderr', exact: true }).click()
  await firstStep.getByRole('region', { name: 'stderr 完整日志', exact: true }).waitFor()
  await firstStep.getByRole('button', { name: '完整 stderr', exact: true }).focus()
  const original = await firstStep.elementHandle()
  run.steps.push({ ...single, id: 'poll-second', seq: 2, started: 1794528002, finished: 1794528003 })
  await page.getByTestId('repro-step-repeat').filter({ hasText: '2 次执行' }).waitFor({ state: 'attached', timeout: 15000 })
  await settle(page)
  const singletonToGroup = {
    retainedElement: await original.evaluate(element => element.isConnected),
    stderrVisible: await firstStep.getByRole('region', { name: 'stderr 完整日志', exact: true }).isVisible(),
    focus: await page.evaluate(() => document.activeElement?.closest('[id^="repro-step-"]')?.id ?? null),
  }
  const repeatControl = page.getByTestId('repro-step-repeat').filter({ hasText: '2 次执行' }).locator('xpath=ancestor::*[self::button or self::summary][1]')
  if (!await repeatControl.evaluate(element => element.tagName === 'SUMMARY' ? element.parentElement.open : element.getAttribute('aria-expanded') === 'true')) await repeatControl.click()
  if (!await firstStep.getByRole('region', { name: 'stderr 完整日志', exact: true }).isVisible()) await firstStep.getByRole('button', { name: '完整 stderr', exact: true }).click()
  await firstStep.getByRole('button', { name: '完整 stderr', exact: true }).focus()
  const grouped = await firstStep.elementHandle()
  run.steps.push({ ...single, id: 'poll-third', seq: 3, started: 1794528004, finished: 1794528005 })
  await page.getByTestId('repro-step-repeat').filter({ hasText: '3 次执行' }).waitFor({ state: 'attached', timeout: 15000 })
  await settle(page)
  const groupGrows = {
    retainedElement: await grouped.evaluate(element => element.isConnected),
    stderrVisible: await firstStep.getByRole('region', { name: 'stderr 完整日志', exact: true }).isVisible(),
    focus: await page.evaluate(() => document.activeElement?.closest('[id^="repro-step-"]')?.id ?? null),
  }
  const fourth = { ...single, id: 'poll-fourth', seq: 4, status: 'running', verified: false, exit_code: null, started: 1794528006, finished: undefined }
  run.steps.push(fourth)
  fixture.logResponses.set('poll-fourth:stderr', { status: 200, text: '另一条正在读取的 stderr\n' })
  const fourthStep = page.locator('#repro-step-poll-fourth')
  await fourthStep.getByRole('button', { name: '完整 stderr', exact: true }).click({ timeout: 15000 })
  await fourthStep.getByRole('region', { name: 'stderr 完整日志', exact: true }).waitFor()
  await fourthStep.getByRole('button', { name: '完整 stderr', exact: true }).focus()
  const beforeMerge = await fourthStep.elementHandle()
  Object.assign(fourth, { status: 'verified', verified: true, exit_code: 0, finished: 1794528007 })
  await page.getByTestId('repro-step-repeat').filter({ hasText: '4 次执行' }).waitFor({ state: 'attached', timeout: 15000 })
  await settle(page)
  const merged = {
    retainedElement: await beforeMerge.evaluate(element => element.isConnected),
    stderrVisible: await fourthStep.getByRole('region', { name: 'stderr 完整日志', exact: true }).isVisible(),
    focus: await page.evaluate(() => document.activeElement?.closest('[id^="repro-step-"]')?.id ?? null),
  }
  Object.assign(fourth, { status: 'failed', verified: false, exit_code: 1, tail: '离线条件变化，记录重新核对。' })
  await page.waitForFunction(() => document.getElementById('repro-step-poll-fourth')?.dataset.status === 'failed')
  await settle(page)
  const split = {
    retainedElement: await beforeMerge.evaluate(element => element.isConnected),
    stderrVisible: await fourthStep.getByRole('region', { name: 'stderr 完整日志', exact: true }).isVisible(),
    focus: await page.evaluate(() => document.activeElement?.closest('[id^="repro-step-"]')?.id ?? null),
  }
  state.diagnostics = { freshFocus, cachedFocus, firstReads, cachedReads, singletonToGroup, groupGrows, merged, split }
  assert.equal(freshFocus, 'repro-step-duplicate-early-stdout-line-2')
  assert.equal(cachedFocus, freshFocus, `Cached evidence must retain exact-line focus: ${JSON.stringify(state.diagnostics)}`)
  assert.equal(cachedReads, firstReads, 'The second evidence jump uses the already-read log')
  assert.ok(singletonToGroup.retainedElement && singletonToGroup.stderrVisible && singletonToGroup.focus === 'repro-step-poll-single', `Polling must preserve the actively read log and focus when another matching command arrives: ${JSON.stringify(state.diagnostics)}`)
  assert.ok(groupGrows.retainedElement && groupGrows.stderrVisible && groupGrows.focus === 'repro-step-poll-single', `Growing an existing group must preserve its open reader and focus: ${JSON.stringify(state.diagnostics)}`)
  for (const transition of [merged, split]) assert.ok(transition.retainedElement && transition.stderrVisible && transition.focus === 'repro-step-poll-fourth', `Merging/splitting an actively read step must preserve state: ${JSON.stringify(state.diagnostics)}`)
  assert.equal(state.writes.length, 0)
  return { ...state.diagnostics, noWrites: true }
}
