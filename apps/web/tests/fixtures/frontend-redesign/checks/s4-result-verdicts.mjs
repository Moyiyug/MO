import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'
import { addReproRecords } from '../reproRecords.mjs'

export default async function resultVerdicts(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  addReproRecords(fixture)
  const results = []
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    for (const [id, expected] of [
      ['s4-records', '未验证'], ['s4-example', '示例已验证'], ['s4-test-verified', '目标测试已验证'],
      ['s4-partial', '部分验证'], ['s4-evidence-lost', '历史验证证据不可用'], ['s4-target-blocked', '目标测试已验证'],
    ]) {
      await page.goto(`${state.baseURL}/repro/${id}`)
      const panel = page.getByRole('tabpanel', { name: '结果与证据', exact: true })
      const card = panel.getByRole('region', { name: '验证结论与范围', exact: true })
      await card.getByText(expected, { exact: true }).waitFor()
      const text = await card.innerText()
      if (id === 's4-example') assert.match(text, /部分验证|部分复现/, 'A passed example must retain the overall partial verdict')
      if (id === 's4-target-blocked') assert.match(text, /受阻/, 'A passed fixed target must retain the overall blocked verdict')
      if (id === 's4-evidence-lost') {
        assert.match(text, /不能作为当前实测依据|不能.*当前.*依据/)
        const boundary = card.getByRole('region', { name: '历史与证据边界', exact: true })
        assert.equal(await boundary.getByRole('status').count(), 1)
        const explanation = boundary.locator('summary').filter({ hasText: '查看证据说明' })
        await explanation.click()
        await boundary.getByText(fixture.runs[id].evidence_notice, { exact: true }).waitFor()
        assert.match(await boundary.innerText(), /不自动恢复旧进程或重跑命令/)
        await explanation.click()
        const actual = card.getByRole('row').last().getByRole('cell').nth(2)
        assert.equal((await actual.innerText()).trim(), '未获得')
      }
      assert.doesNotMatch(await page.getByTestId('repro-status').getAttribute('class'), /--(?:ok|success)/, 'Ended lifecycle remains neutral')
      const article = page.getByTestId('repro-report')
      const reading = await article.locator('p').first().evaluate(element => {
        const style = getComputedStyle(element), rect = element.getBoundingClientRect()
        return { width: rect.width, fontSize: parseFloat(style.fontSize), lineHeight: parseFloat(style.lineHeight), pageWidth: document.documentElement.scrollWidth, viewport: innerWidth }
      })
      assert.ok(reading.width <= 760.1 && reading.fontSize >= 15.9 && reading.lineHeight >= 27.9, `Reading ${id}/${width}: ${JSON.stringify(reading)}`)
      assert.ok(reading.pageWidth <= reading.viewport + 1)
      assert.match(await panel.getByRole('link', { name: '下载复现资料包', exact: true }).getAttribute('class'), /outlined/)
      await page.screenshot({ path: `${output}/${id}-verdict-${width}.png`, scale: 'css', animations: 'disabled' })
      results.push({ id, width, expected, reading })
    }
  }
  assert.equal(state.writes.length, 0)
  return { surfaces: results.length, results, noWrites: true }
}
