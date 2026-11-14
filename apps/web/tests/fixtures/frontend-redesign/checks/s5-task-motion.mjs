import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'

export default async function taskMotion(page) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  const samples = []
  for (const reducedMotion of ['no-preference', 'reduce']) {
    await page.emulateMedia({ reducedMotion })
    await page.goto(`${state.baseURL}/tasks/s5-workflow/workflow`)
    await page.waitForFunction(() => document.getElementById('timeline-sandbox_runner')?.dataset.status === 'waiting_user')
    const sample = await page.evaluate(async () => {
      await document.fonts.ready
      await Promise.all(document.getAnimations().filter(animation => animation.effect?.getTiming().iterations !== Infinity).map(animation => animation.finished.catch(() => {})))
      const rail = getComputedStyle(document.querySelector('.mo-task-stage-list'), '::after')
      const fill = document.querySelector('.m3-task-progress-track > span')
      const style = getComputedStyle(fill)
      return { railDuration: rail.transitionDuration, fillDuration: style.transitionDuration, fillWidth: fill.getBoundingClientRect().width, trackWidth: fill.parentElement.getBoundingClientRect().width, completed: document.querySelectorAll('[aria-label="执行步骤"] > li[data-status="completed"]').length, total: document.querySelectorAll('[aria-label="执行步骤"] > li').length }
    })
    const seconds = value => Math.max(...value.split(',').map(part => Number.parseFloat(part) * (part.includes('ms') ? 0.001 : 1)))
    if (reducedMotion === 'reduce') {
      assert.ok(seconds(sample.railDuration) <= 0.01 && seconds(sample.fillDuration) <= 0.01)
    } else {
      assert.ok(seconds(sample.railDuration) > 0 && seconds(sample.fillDuration) > 0)
    }
    assert.ok(Math.abs(sample.fillWidth / sample.trackWidth - sample.completed / sample.total) < 0.02, 'Progress bar reflects actual completed steps')
    samples.push({ reducedMotion, ...sample })
  }
  assert.equal(state.writes.length, 0)
  return { samples, reducedMotionStatic: true, progressUsesRealState: true, writes: 0 }
}
