import { installLearningFlows } from '../learningFlows.mjs'

export default async function learningCards(page, { output }) {
  const state = page.__frontendAcceptance
  const { notes } = await installLearningFlows(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: 'Studio', exact: true }).click()
  const results = []
  for (const item of notes) {
    await page.getByRole('button', { name: item.title, exact: false }).first().click()
    const note = page.locator('.mo-nb-note-open:visible')
    if (item.kind === 'quiz') {
      await note.getByRole('radio').first().click()
      await note.getByRole('alert').first().waitFor()
      if (!(await note.locator('.mo-quiz-explain').innerText()).includes('答对了')) throw Error('Local quiz feedback lost on persistence failure')
      if (!(await note.innerText()).match(/未保存|失败|尚未/)) throw Error('Quiz persistence failure not identified')
      const typography = await note.evaluate(el => ['.mo-quiz-text', '.mo-quiz-options button', '.mo-quiz-explain', '.mo-quiz-explain .m3-reading p'].map(selector => {
        const node = el.querySelector(selector)
        if (!node) return { selector, missing: true }
        const style = getComputedStyle(node)
        return { selector, size: style.fontSize, line: style.lineHeight, leftBorder: style.borderLeftWidth }
      }))
      if (typography.some(item => item.missing || item.size !== '16px' || item.line !== '28px' || (item.selector === '.mo-quiz-explain' && item.leftBorder !== '0px'))) throw Error(`Learning reading typography: ${JSON.stringify(typography)}`)
      results.push({ typography })
    } else if (item.kind === 'glossary') {
      await note.getByRole('button', { name: '记住了', exact: true }).click()
      await note.getByRole('alert').first().waitFor()
      if ((await note.innerText()).includes('掌握情况已保存到笔记本')) throw Error('Failed mastery falsely reports saved')
    } else {
      await note.getByRole('region', { name: '调用路径', exact: true }).waitFor()
      if (await page.getByRole('dialog').count()) throw Error('Call path graph unexpectedly forces fullscreen')
      const step = note.locator('.cp-tree .cp-row').first()
      await step.focus()
      await page.keyboard.press('Enter')
      if (await note.getByRole('treeitem').first().getAttribute('aria-selected') !== 'true') throw Error('Keyboard could not open a call-path step independently of the graph')
      const graph = note.getByRole('button', { name: '全屏查看流程图', exact: true })
      await graph.click()
      await page.getByRole('dialog').waitFor()
      await page.screenshot({ path: `${output}/learning-callpath-graph-390.png`, animations: 'disabled', scale: 'css' })
      await page.keyboard.press('Escape')
      await page.getByRole('dialog').waitFor({ state: 'hidden' })
      await page.waitForFunction(() => document.activeElement?.textContent?.includes('全屏查看流程图'))
    }
    await page.evaluate(async () => { await document.fonts.ready; await Promise.all(document.getAnimations().filter(a => a.effect?.getTiming().iterations !== Infinity).map(a => a.finished.catch(() => {}))) })
    const geometry = await note.evaluate(el => ({ width: el.clientWidth, scroll: el.scrollWidth, viewport: innerWidth, page: document.documentElement.scrollWidth, buttons: [...el.querySelectorAll('button')].filter(b => b.getClientRects().length).map(b => ({ name: b.getAttribute('aria-label') ?? b.innerText, x: b.getBoundingClientRect().x, right: b.getBoundingClientRect().right })) }))
    if (geometry.scroll > geometry.width + 1 || geometry.page > geometry.viewport + 1 || geometry.buttons.some(b => b.x < -1 || b.right > geometry.viewport + 1)) throw Error(`Learning card overflow ${item.kind}: ${JSON.stringify(geometry)}`)
    await page.screenshot({ path: `${output}/learning-${item.kind}-390.png`, animations: 'disabled', scale: 'css' })
    results.push({ kind: item.kind, geometry })
    await note.getByRole('button', { name: '返回 Studio', exact: true }).click()
  }
  return { results, localAnswerDistinctFromSaved: true, masteryFailureHonest: true, callPathListUsable: true }
}
