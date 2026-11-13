import { installEventReplay } from '../eventReplay.mjs'
import { readingAnswer, readingDraft } from '../readingSamples.mjs'

export default async function streamReading(page,{output}) {
 const state=page.__frontendAcceptance, cid='fx-notebook', turn='fx-stream-turn'
 await installEventReplay(page)
 await page.route('**/api/notebooks/fx-notebook/settings',async route=>{
  if(route.request().method()==='PATCH') {
   const body=route.request().postDataJSON();state.writes.push({path:'/api/notebooks/fx-notebook/settings',method:'PATCH',body})
   state.data.settings={...state.data.settings,...body,revision:state.data.settings.revision+1}
  }
  await route.fulfill({contentType:'application/json',body:JSON.stringify(state.data.settings)})
 })
 await page.setViewportSize({width:1024,height:768})
 await page.goto(`${state.baseURL}/agent/${cid}`)
 await page.locator('.mo-nb-chat-scroll').waitFor()
 await page.waitForFunction(()=>window.__offlineConversationReplay?.live()===1)
 const completion=page.getByRole('status',{name:'回复进度',exact:true})
 if(await completion.innerText()) throw Error('Cached history falsely announced completion')
 await page.getByRole('radio',{name:'引导学习',exact:true}).click()
 await page.getByRole('radio',{name:'对话',exact:true}).click()
 await page.locator('.mo-nb-chat-scroll').waitFor()
 const scroll=page.locator('.mo-nb-chat-scroll')
 await scroll.evaluate(el=>{el.scrollTop=200;el.dispatchEvent(new Event('scroll',{bubbles:true}))})
 const before=await scroll.evaluate(el=>el.scrollTop)
 let seq=0
 const emit=async(type,payload)=>page.evaluate(event=>window.__offlineConversationReplay.emit(event),{id:`fx-event-${++seq}`,conversation_id:cid,seq,event_type:type,payload,created_at:'2026-11-13T00:00:00Z'})
 state.data.conversations[cid]={...state.data.conversations[cid],status:'running',active_turn_id:turn}
 await emit('assistant.delta',{turn_id:turn,delta:readingDraft})
 await page.locator('.mo-agent-message-stream .m3-reading').waitFor()
 const paused=await scroll.evaluate(el=>el.scrollTop)
 if(Math.abs(paused-before)>2) throw Error(`Stream steals reading position ${before}->${paused}`)
 await page.getByRole('button',{name:'回到最新',exact:true}).click()
 // Complete the same syntax frame by appending only when the draft is a prefix.
 if(!readingAnswer.startsWith(readingDraft)) throw Error('FX-STREAM draft must be answer prefix')
 await emit('assistant.delta',{turn_id:turn,delta:readingAnswer.slice(readingDraft.length)})
 await page.waitForFunction(()=>{const e=document.querySelector('.mo-nb-chat-scroll');return e&&e.scrollHeight-e.scrollTop-e.clientHeight<3})
 const followed=await scroll.evaluate(el=>({top:el.scrollTop,height:el.scrollHeight,client:el.clientHeight}))
 const streamWidth=await page.locator('.mo-agent-message-stream .m3-reading').evaluate(el=>el.getBoundingClientRect().width)
 const liveBody=await page.locator('.mo-agent-message-stream .m3-reading').evaluate(el=>!!el.closest('[role="status"],[aria-live="polite"],[aria-live="assertive"]'))
 await page.screenshot({path:`${output}/stream-frame-1024.png`,animations:'disabled',scale:'css'})
 const finalMessage={...state.data.messages[cid].items[1],id:'fx-stream-final',seq:3,content:readingAnswer,turn_id:turn}
 state.data.messages[cid].items.push(finalMessage)
 state.data.conversations[cid]={...state.data.conversations[cid],status:'idle',active_turn_id:null,last_message_seq:3,last_event_seq:seq+1}
 await emit('assistant.completed',{turn_id:turn,message_id:finalMessage.id,message_seq:3})
 await page.locator('.mo-agent-message-stream').waitFor({state:'detached'})
 await page.waitForFunction(()=>document.querySelector('[role="status"][aria-label="回复进度"]')?.textContent==='回复已完成。')
 const finalWidth=await page.locator('#workspace-main .mo-msg-prose').last().evaluate(el=>el.getBoundingClientRect().width)
 if(Math.abs(streamWidth-finalWidth)>2||liveBody) throw Error(`Stream parity ${JSON.stringify({streamWidth,finalWidth,liveBody})}`)
 await page.screenshot({path:`${output}/stream-final-1024.png`,animations:'disabled',scale:'css'})
 await emit('assistant.delta',{turn_id:'fx-interrupted',delta:'这段离线回复尚未完成。'})
 if(await completion.innerText()) throw Error('Old completion remained during new reply')
 await emit('turn.failed',{turn_id:'fx-interrupted',error_code:'OFFLINE_FAILURE',message:'离线回复中断。',resolution:'请核对当前状态。',retryable:false})
 if(await completion.innerText()) throw Error('Failed reply falsely announced completion')
 const connections=await page.evaluate(()=>({live:window.__offlineConversationReplay.live(),maximum:window.__offlineConversationReplay.maximumLive}))
 if(connections.live!==1||connections.maximum!==1) throw Error(`Duplicate subscription ${JSON.stringify(connections)}`)
 if(state.writes.some(w=>w.path!=='/api/notebooks/fx-notebook/settings')) throw Error('Unexpected action during stream replay')
 return {before,paused,followed,streamWidth,finalWidth,liveBody,connections,completionAfterPersistedMessage:true,noCompletionForCachedHistoryOrFailure:true,settingsWrites:state.writes.length}
}
