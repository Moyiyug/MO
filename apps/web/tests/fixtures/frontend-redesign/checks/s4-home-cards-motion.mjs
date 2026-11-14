import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function cardsMotion(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  const results = []

  async function motionSnapshot() {
    return page.getByTestId('repro-home').evaluate(root => {
      const durations = value => value.split(',').map(part => parseFloat(part) * (part.trim().endsWith('ms') ? 1 : 1000))
      const styles = []
      for (const element of [root, ...root.querySelectorAll('*')]) {
        for (const pseudo of [null, '::before', '::after']) {
          const style = getComputedStyle(element, pseudo)
          styles.push({ animation: style.animationName, duration: Math.max(...durations(style.animationDuration)), transition: Math.max(...durations(style.transitionDuration)) })
        }
      }
      return { reduced: matchMedia('(prefers-reduced-motion: reduce)').matches, maxAnimationMs: Math.max(...styles.filter(item => item.animation !== 'none').map(item => item.duration), 0), maxTransitionMs: Math.max(...styles.map(item => item.transition), 0) }
    })
  }

  for (const preference of ['no-preference', 'reduce']) {
    await page.emulateMedia({ reducedMotion: preference })
    await page.goto(`${state.baseURL}/repro`)
    const git = page.getByRole('radio', { name: 'Git 仓库', exact: true })
    const local = page.getByRole('radio', { name: '本机目录', exact: true })
    await git.waitFor()
    assert.ok(await git.isChecked())
    const before = state.writes.length
    await git.focus()
    await git.press('ArrowRight')
    assert.ok(await local.isChecked(), 'Source cards retain native radio arrow navigation')
    await page.getByRole('textbox', { name: '服务主机上的目录', exact: true }).waitFor()
    await local.press('ArrowLeft')
    assert.ok(await git.isChecked())
    assert.equal(state.writes.length, before, 'Card selection must not read or import a repository')
    await page.getByRole('textbox', { name: '仓库地址', exact: true }).fill(`https://github.com/fixture/cards-${preference}`)
    const sourceMotion = await motionSnapshot()
    fixture.controls.previewWrite = 'delayed'
    await page.getByRole('button', { name: '预览来源', exact: true }).click()
    await page.getByText('正在读取来源文件。', { exact: true }).waitFor()
    assert.ok(fixture.controls.releasePreview)
    await page.screenshot({ path: `${output}/s4-home-busy-${preference}.png`, scale: 'css', animations: 'disabled' })
    const busyMotion = await motionSnapshot()
    fixture.controls.releasePreview()
    await page.getByRole('button', { name: '确认此来源', exact: true }).click()
    const goal = page.getByRole('textbox', { name: '本次目标（可选）', exact: true })
    await goal.fill('卡片切换和动效设置不能清空这份目标。')
    const diagnose = page.getByRole('radio', { name: '只诊断不运行', exact: true })
    await diagnose.check()
    const steps = page.getByRole('navigation', { name: '复现准备步骤', exact: true })
    await page.getByRole('button', { name: '编辑来源', exact: true }).click()
    assert.equal(await steps.getByRole('button', { name: '选择来源', exact: true }).getAttribute('aria-current'), 'step')
    await page.getByRole('button', { name: '编辑目标与模式', exact: true }).click()
    assert.equal(await goal.inputValue(), '卡片切换和动效设置不能清空这份目标。')
    await steps.getByRole('button', { name: '选择来源', exact: true }).click()
    await steps.getByRole('button', { name: '目标与限制', exact: true }).click()
    assert.equal(await goal.inputValue(), '卡片切换和动效设置不能清空这份目标。')
    assert.ok(await diagnose.isChecked())
    assert.equal(await steps.getByRole('button', { name: '目标与限制', exact: true }).getAttribute('aria-current'), 'step')
    const goalMotion = await motionSnapshot()
    if (preference === 'reduce') {
      for (const snapshot of [sourceMotion, busyMotion, goalMotion]) {
        assert.ok(snapshot.reduced)
        assert.ok(snapshot.maxAnimationMs <= 0.011 && snapshot.maxTransitionMs <= 0.011, `Reduced motion remains static: ${JSON.stringify(snapshot)}`)
      }
    } else {
      assert.ok(sourceMotion.maxTransitionMs > 0.011, 'Normal preference includes responsive card/rail state transitions')
    }
    assert.equal(state.writes.length, before + 1, 'Only the explicit preview makes a request; no import/create/execute')
    results.push({ preference, sourceMotion, busyMotion, goalMotion, retainedDraft: true, nativeRadioKeyboard: true })
  }
  return { results, onlyExplicitPreviews: true }
}
