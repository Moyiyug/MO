import { installEventReplay } from '../eventReplay.mjs'

export default async function streamReopen(page) {
  const state = page.__frontendAcceptance, cid = 'fx-notebook'
  await installEventReplay(page)
  await page.goto(`${state.baseURL}/agent/${cid}`)
  await page.locator('.mo-nb-chat-scroll').waitFor()
  await page.waitForFunction(() => window.__offlineConversationReplay.live() === 1)
  await page.getByRole('link', { name: '笔记本', exact: true }).click()
  await page.waitForURL('**/agent')
  await page.waitForFunction(() => window.__offlineConversationReplay.live() === 0)
  const historical = { ...state.data.messages[cid].items[1], id: 'reopen-historical', seq: 3, turn_id: 'reopen-history-turn', content: '离开页面后已经完成的历史回复。' }
  state.data.messages[cid].items.push(historical)
  state.data.conversations[cid] = { ...state.data.conversations[cid], last_message_seq: 3 }
  let releaseDetail, detailWaiting = false
  const detailGate = new Promise(resolve => { releaseDetail = resolve })
  await page.route('**/api/conversations/fx-notebook', async route => {
    detailWaiting = true
    await detailGate
    await route.fulfill({ contentType: 'application/json', body: JSON.stringify(state.data.conversations[cid]) })
  })
  await page.locator(`a[href="/agent/${cid}"]`).first().click()
  await page.locator('.mo-nb-chat-scroll').waitFor()
  await page.waitForFunction(() => window.__offlineConversationReplay.live() === 1)
  if (!detailWaiting) throw Error('Reopening did not revalidate cached conversation detail')
  let seq = 0
  const emit = (event_type, payload) => page.evaluate(event => window.__offlineConversationReplay.emit(event), {
    id: `reopen-${++seq}`, seq, conversation_id: cid, event_type, payload, created_at: '2026-11-13T00:00:00Z',
  })
  const notice = page.getByRole('status', { name: '回复进度', exact: true })
  await emit('assistant.delta', { turn_id: historical.turn_id, delta: historical.content })
  await emit('assistant.completed', { turn_id: historical.turn_id, message_id: historical.id, message_seq: 3 })
  await page.getByText(historical.content, { exact: true }).first().waitFor()
  if (await notice.innerText()) throw Error('Stale cached watermark announced historical completion during revalidation')
  const refreshed = page.waitForResponse(response => new URL(response.url()).pathname === `/api/conversations/${cid}` && response.status() === 200)
  releaseDetail()
  await refreshed
  if (await notice.innerText()) throw Error('Fresh initial detail announced historical completion')
  const live = { ...historical, id: 'reopen-live', seq: 4, turn_id: 'reopen-live-turn', content: '重新打开后新完成的回复。' }
  await emit('assistant.delta', { turn_id: live.turn_id, delta: live.content })
  state.data.messages[cid].items.push(live)
  state.data.conversations[cid] = { ...state.data.conversations[cid], last_message_seq: 4 }
  await emit('assistant.completed', { turn_id: live.turn_id, message_id: live.id, message_seq: 4 })
  await notice.getByText('回复已完成。', { exact: true }).waitFor()
  const maximumLive = await page.evaluate(() => window.__offlineConversationReplay.maximumLive)
  if (maximumLive !== 1) throw Error(`Duplicate subscriptions: ${maximumLive}`)
  return { staleHistorySilent: true, laterLiveCompletionAnnounced: true, maximumLive, noWrites: state.writes.length === 0 }
}
