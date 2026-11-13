import { installProposalFlows } from '../proposalFlows.mjs'

export default async function proposalStages(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, stages } = await installProposalFlows(page)
  const results = []
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    for (const stage of stages) {
      controls.stage = stage
      await page.goto(`${state.baseURL}/proposals/fx-proposal`)
      const panels = page.getByRole('group', { name: '工作区面板' })
      const progress = panels.getByRole('button', { name: '进度', exact: true })
      if (await progress.getAttribute('aria-pressed') !== 'true') await progress.click()
      const rail = page.getByRole('complementary', { name: '开题阶段', exact: true })
      await rail.locator('[aria-current="step"]').waitFor()
      const current = await rail.locator('[aria-current="step"]').innerText()
      if (!current.includes(state.data.proposal.stages.find(item => item.id === stage).label)) throw Error(`Wrong current stage: ${current}`)
      const contract = panels.getByRole('button', { name: '契约', exact: true })
      if (await contract.getAttribute('aria-pressed') !== 'true') await contract.click()
      const panel = page.getByRole('complementary', { name: '开题面板', exact: true })
      await panel.waitFor()
      await panel.getByRole('textbox', { name: '研究问题', exact: true }).waitFor()
      const summary = page.getByRole('region', { name: '当前开题进度', exact: true })
      if (!(await summary.innerText()).includes(state.data.proposal.stages.find(item => item.id === stage).label)) throw Error('Workspace summary lost server current stage')
      await page.evaluate(async () => { await document.fonts.ready; await Promise.all(document.getAnimations().filter(a => a.effect?.getTiming().iterations !== Infinity).map(a => a.finished.catch(() => {}))) })
      const geometry = await panel.evaluate(el => ({ width: el.clientWidth, scroll: el.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth }))
      if (geometry.width < 240 || geometry.scroll > geometry.width + 1 || geometry.page > geometry.viewport + 1) throw Error(`Proposal overflow: ${JSON.stringify({ width, stage, geometry })}`)
      if (await page.getByRole('link', { name: '开题', exact: true }).getAttribute('aria-current') !== 'page') throw Error('Proposal navigation identity lost')
      if (await page.getByRole('link', { name: '笔记本', exact: true }).getAttribute('aria-current') === 'page') throw Error('Proposal selected notebook navigation')
      await page.screenshot({ path: `${output}/proposal-${stage}-${width}.png`, animations: 'disabled', scale: 'css' })
      results.push({ width, stage, current, contractAlwaysReachable: true, geometry })
    }
  }
  if (state.writes.length) throw Error(`Stage inspection started unexpected operations: ${JSON.stringify(state.writes)}`)
  return { results, stageCount: 5, viewports: 2, noWrites: true, canonicalNavigation: true }
}
