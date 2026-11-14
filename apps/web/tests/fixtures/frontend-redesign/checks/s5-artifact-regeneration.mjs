import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'
import { settleReadingSurface } from '../touchGeometry.mjs'

// Drafted from the approved three-action protocol; reconcile labels with the
// actual final T14 UI before browser acceptance. All execution is intercepted.
export default async function artifactRegeneration(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  const fixture = await installResearchFlows(page)
  fixture.controls.readerContract = 'reader-support-v2'
  fixture.controls.latestVersion = 3
  fixture.controls.regenerate = 200
  const history = JSON.stringify(fixture.artifacts.decision_memo)
  await page.goto(`${state.baseURL}/tasks/s5-report/artifacts?artifact=decision_memo&version=2`)
  const picker = page.getByRole('combobox', { name: '选择产物版本', exact: true })
  await picker.waitFor()
  const prepare = async (feedback, reportVersion) => {
    const before = state.writes.length
    await page.getByRole('button', { name: '定向再生成', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '定向再生成决策备忘', exact: true })
    await dialog.getByRole('textbox', { name: '再生成反馈', exact: true }).fill(feedback)
    await dialog.getByRole('button', { name: '预览再生成计划', exact: true }).click()
    await dialog.getByRole('region', { name: '再生成预览', exact: true }).waitFor()
    assert.equal(state.writes.length, before + 1)
    assert.equal(state.writes.at(-1).body.base_version, reportVersion)
    assert.equal(state.writes.at(-1).body.artifact_base_version, fixture.artifacts.decision_memo.at(-1).version)
    await dialog.getByRole('button', { name: '批准再生成计划', exact: true }).click()
    await page.waitForFunction(() => [...document.querySelectorAll('[role="dialog"] button')].some(button => button.textContent.trim() === '执行再生成' && !button.disabled))
    assert.equal(state.writes.length, before + 2)
    assert.ok(state.writes.slice(before).every(write => !write.path.endsWith('/regenerate')), 'Preview and approval cannot execute')
    return dialog
  }

  let dialog = await prepare('说明固定输入的检查边界，保留现有证据引用。', 3)
  await dialog.getByRole('button', { name: '执行再生成', exact: true }).click()
  await page.waitForFunction(() => new URL(location.href).searchParams.get('version') === '3')
  assert.equal(fixture.controls.latestVersion, 4)
  assert.equal(fixture.artifacts.decision_memo.length, 3)
  assert.equal(JSON.stringify(fixture.artifacts.decision_memo.slice(0, 2)), history)
  assert.equal(state.writes.length, 3)
  assert.equal(state.writes[2].body.base_version, 2)
  assert.equal(state.writes[2].body.approved_regeneration_plan_id, 's5-regeneration-plan-1')
  await page.locator('.m3-art-doc-title').filter({ hasText: /^决策备忘$/ }).waitFor()
  await settleReadingSurface(page)
  await page.screenshot({ path: `${output}/s5-artifact-generated-1440.png`, scale: 'css', animations: 'disabled' })
  await picker.selectOption('1')
  await page.waitForFunction(() => new URL(location.href).searchParams.get('version') === '1')
  assert.equal(await page.getByRole('button', { name: '定向再生成', exact: true }).isDisabled(), true)
  await picker.selectOption('3')
  await page.waitForFunction(() => new URL(location.href).searchParams.get('version') === '3')

  const feedback = '再核对资源限制，保持尚未实际运行的结论边界。'
  dialog = await prepare(feedback, 4)
  fixture.controls.regenerate = 'lost'
  await dialog.getByRole('button', { name: '执行再生成', exact: true }).click()
  await dialog.getByText(/结果待核对|无法确认/).first().waitFor()
  assert.equal(fixture.artifacts.decision_memo.length, 4, 'Lost response may already have produced a version')
  assert.equal(fixture.controls.latestVersion, 5)
  assert.equal(await dialog.getByRole('textbox', { name: '再生成反馈', exact: true }).inputValue(), feedback)
  assert.equal(state.writes.length, 6, 'Unknown result cannot automatically execute a second time')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s5-artifact-unknown-390.png`, scale: 'css', animations: 'disabled' })
  const acceptedBody = structuredClone(state.writes[5].body)
  fixture.controls.regenerate = 200
  await dialog.getByRole('button', { name: '核对本次执行结果', exact: true }).click()
  await page.waitForFunction(() => new URL(location.href).searchParams.get('version') === '4')
  assert.equal(state.writes.length, 7)
  assert.deepEqual(state.writes[6].body, acceptedBody, 'Explicit reconciliation replays the exact accepted request')
  assert.equal(fixture.artifacts.decision_memo.length, 4, 'Replay cannot create another artifact')
  assert.equal(fixture.controls.latestVersion, 5, 'Replay cannot create another report')
  return { explicitThreeActions: true, artifactAndReportVersionsDistinct: true, oldVersionsImmutable: true, acceptedResponseLostRetainsDraft: true, noAutomaticRetry: true, exactRequestReplay: true, writes: 7 }
}
