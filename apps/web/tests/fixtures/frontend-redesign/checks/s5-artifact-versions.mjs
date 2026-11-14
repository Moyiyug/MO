import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'
import { settleReadingSurface } from '../touchGeometry.mjs'

export default async function artifactVersions(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  const fixture = await installResearchFlows(page)
  fixture.controls.readerContract = 'reader-support-v2'
  fixture.controls.latestVersion = 3
  await page.goto(`${state.baseURL}/tasks/s5-report/artifacts?artifact=research_brief&version=1`)
  const version = page.getByRole('combobox', { name: '选择产物版本', exact: true })
  await version.waitFor()
  assert.equal(await version.inputValue(), '1')
  assert.equal(await page.getByRole('button', { name: '定向再生成', exact: true }).isDisabled(), true)
  await version.selectOption('2')
  await page.waitForFunction(() => location.search.includes('version=2'))
  const kinds = ['研究简报', '研究全景', '证据图谱', '方法评估', '实验计划', '决策备忘']
  for (const kind of kinds) {
    await page.getByRole('navigation', { name: '研究产物索引', exact: true }).getByRole('button', { name: new RegExp(kind) }).click()
    await page.getByRole('heading', { name: kind, exact: true }).waitFor()
    await page.getByText('尚未取得完整运行证据。', { exact: true }).waitFor()
  }
  assert.equal(state.writes.length, 0, 'Switching types and versions is read-only')
  await settleReadingSurface(page)
  await page.screenshot({ path: `${output}/s5-artifact-latest-1440.png`, scale: 'css', animations: 'disabled' })
  await page.getByRole('button', { name: '定向再生成', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '定向再生成决策备忘', exact: true })
  await dialog.getByRole('textbox', { name: '再生成反馈', exact: true }).fill('保留证据边界，补充固定输入的检查要求。')
  await dialog.getByRole('button', { name: '预览再生成计划', exact: true }).click()
  await dialog.getByRole('region', { name: '再生成预览', exact: true }).waitFor()
  assert.equal(state.writes.length, 1)
  assert.equal(state.writes[0].path, '/api/tasks/s5-report/report/regeneration-plans')
  assert.equal(state.writes[0].body.base_version, 3, 'Preview binds the report version, not the artifact version')
  assert.equal(state.writes[0].body.artifact_base_version, 2, 'Preview binds the artifact independently')
  assert.equal(fixture.artifacts.decision_memo.length, 2, 'Preview cannot regenerate')
  await dialog.getByRole('button', { name: '批准再生成计划', exact: true }).click()
  const execute = dialog.getByRole('button', { name: '执行再生成', exact: true })
  await execute.waitFor()
  assert.equal(state.writes.length, 2)
  assert.equal(fixture.artifacts.decision_memo.length, 2, 'Approval cannot regenerate')
  await execute.click()
  await page.getByText(/已有更新|版本.*冲突|版本已经更新|内容已经更新/).first().waitFor()
  assert.equal(await dialog.getByRole('textbox', { name: '再生成反馈', exact: true }).inputValue(), '保留证据边界，补充固定输入的检查要求。')
  assert.equal(state.writes.length, 3)
  assert.equal(state.writes[2].body.base_version, 2, 'Execution binds the selected artifact version independently')
  assert.equal(state.writes[2].body.approved_regeneration_plan_id, 's5-regeneration-plan-1')
  assert.equal(state.writes[2].body.expected_plan_fingerprint, fixture.regenerationPlans.get('s5-regeneration-plan-1').plan.fingerprint)
  assert.equal(fixture.artifacts.decision_memo.length, 2, 'Conflict does not overwrite history')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s5-artifact-conflict-390.png`, scale: 'css', animations: 'disabled' })
  return { types: kinds, oldVersionReadOnly: true, previewApprovalExecutionSeparate: true, distinctArtifactAndReportVersions: true, conflictRetainsFeedback: true, writes: 3 }
}
