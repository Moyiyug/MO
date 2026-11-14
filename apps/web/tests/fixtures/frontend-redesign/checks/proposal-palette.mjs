export default async function proposalPalette(page, { output }) {
  const state = page.__frontendAcceptance
  state.data.proposals = ['小模型的检索增强问答', '有限算力下的模型微调', '向量索引的效率比较', '多模态模型的评估方法'].map((title, index) => ({ ...state.data.proposals[0], id: 'palette-' + index, conversation_id: 'palette-' + index, title, stage: ['intake', 'converge', 'contract', 'landscape'][index] }))
  for (const width of [390,1280,1440]) {
    await page.setViewportSize({width,height:width===390?844:680})
    await page.goto(`${state.baseURL}/proposals`)
    await page.getByRole('heading',{name:'把一个想法，变成研究方向'}).waitFor()
    await page.getByRole('button',{name:/展开全部|全部历史/}).waitFor()
    await page.evaluate(async()=>{await document.fonts.ready})
    if (width >= 1280) {
      const bounds = await page.locator('.mo-pr-gemini-recent').boundingBox()
      if (!bounds || bounds.y + bounds.height > 680) throw Error('Recent proposals should fit in the first desktop screen')
    }
    await page.screenshot({path:`${output}/proposal-palette-${width}.png`,animations:'disabled',scale:'css',fullPage:true})
  }
  return {writes:state.writes.length}
}
