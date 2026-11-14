import { useId, useRef, useState, type FormEvent, type MouseEvent } from 'react'
import {
  ArrowDownRight, ArrowRight, BookOpen, ChevronDown, Compass, GitCompareArrows, History, Lightbulb,
  MessageCircle, Pencil, Plus, Trash2,
} from 'lucide-react'

import { MOError } from '@/api/client'
import {
  useChangeResearchMemory, useResearchMemory, type ResearchLearningStatus, type ResearchMemoryItem,
} from '@/api/researchMemory'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { notebookWriteUnconfirmed } from '@/features/notebook/notebookWrites'

import './research-learning.css'

const learningModes = [
  {
    id: 'understand', label: '帮我理解', hint: '用这个研究里的例子讲清概念', icon: Lightbulb,
    prompt: (topic: string) => topic
      ? `请结合当前研究解释「${topic}」，先给一个具体例子，再补必要的定义。直接讲解就好。`
      : '结合当前研究，用一个具体例子解释眼下最需要理解的概念或指标。直接讲解就好。',
  },
  {
    id: 'judge', label: '帮我判断', hint: '看清方案差异和证据边界', icon: GitCompareArrows,
    prompt: (topic: string) => `${topic ? `围绕「${topic}」，` : ''}请帮我判断当前研究决定：可以比较哪些选项，哪些证据能区分它们？如果适合，邀请我先做一个可跳过的预测。`,
  },
  {
    id: 'advance', label: '讨论下一步', hint: '想清楚比较什么、看什么结果', icon: Compass,
    prompt: (topic: string) => `本轮先讨论方案，不修改提案。\n${topic ? `我想推进「${topic}」。` : ''}请从当前研究问题出发，建议下一项最小实验。说明要比较什么、为什么用这个指标，给一个可以调整的参数起点。`,
  },
] as const

const statusLabels: Record<ResearchLearningStatus, string> = {
  introduced: '已讨论', self_reported: '你说已理解', applied: '有应用记录', review: '可以回顾',
}

type Draft = { kind: 'create'; content: string } | { kind: 'edit'; item: ResearchMemoryItem; content: string }
type SaveFeedback = { state: 'submit-error' | 'conflict' | 'unknown'; text: string }

export interface ResearchLearningPanelProps {
  conversationId: string
  busy?: boolean
  archived?: boolean
  revision?: string | null
  onAsk: (text: string) => void
  onOpenMessage?: (messageId: string) => void
}

export function ResearchLearningPanel({ conversationId, busy, archived, revision, onAsk, onOpenMessage }: ResearchLearningPanelProps) {
  const topicId = useId()
  const draftId = useId()
  const addPreference = useRef<HTMLButtonElement | null>(null)
  const editTrigger = useRef<HTMLButtonElement | null>(null)
  const forgetTrigger = useRef<HTMLButtonElement | null>(null)
  const memory = useResearchMemory(conversationId, revision)
  const change = useChangeResearchMemory(conversationId)
  const [topic, setTopic] = useState('')
  const [draft, setDraft] = useState<Draft | null>(null)
  const [forgetting, setForgetting] = useState<ResearchMemoryItem | null>(null)
  const [feedback, setFeedback] = useState<SaveFeedback | null>(null)
  const [notice, setNotice] = useState('')

  function editMemory(event: MouseEvent<HTMLButtonElement>, next: Draft) {
    editTrigger.current = event.currentTarget
    setDraft(next)
    setFeedback(null)
    setNotice('')
  }

  function returnToEditorTrigger() {
    requestAnimationFrame(() => {
      const target = editTrigger.current?.isConnected && !editTrigger.current.disabled ? editTrigger.current : addPreference.current
      target?.focus({ preventScroll: true })
    })
  }

  function fail(error: unknown) {
    const status = error instanceof MOError ? error.status : null
    if (status === 409) {
      setFeedback({ state: 'conflict', text: '这条记忆已更新。保留了你的输入，请核对后再保存。' })
      void memory.refetch()
    } else if (notebookWriteUnconfirmed(error)) {
      setFeedback({ state: 'unknown', text: '暂时无法确认这次操作。请先核对当前记忆。' })
    } else {
      setFeedback({ state: 'submit-error', text: error instanceof MOError && status === 422 ? error.message : '操作失败，请重试。' })
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!draft?.content.trim() || change.isPending || feedback?.state === 'unknown') return
    try {
      await change.mutateAsync(draft.kind === 'create'
        ? { type: 'create', content: draft.content }
        : { type: 'edit', id: draft.item.id, content: draft.content, revision: draft.item.revision })
      setDraft(null)
      setFeedback(null)
      setNotice('记忆已保存。')
      returnToEditorTrigger()
    } catch (error) { fail(error) }
  }

  async function forget() {
    if (!forgetting || change.isPending || feedback?.state === 'unknown') return
    try {
      await change.mutateAsync({ type: 'forget', id: forgetting.id, revision: forgetting.revision })
      setForgetting(null)
      setFeedback(null)
      setNotice('已停止使用这条记忆。原始讨论仍可查看。')
    } catch (error) { fail(error) }
  }

  async function verifyMemory() {
    const updated = await memory.refetch()
    if (!updated.data || updated.isError) return
    const items = updated.data.items
    if (draft?.kind === 'edit') {
      const item = items.find((value) => value.id === draft.item.id)
      if (item && item.content !== draft.content.trim()) setDraft({ ...draft, item })
      else setDraft(null)
    } else if (draft?.kind === 'create' && items.some((item) => item.kind === 'preference' && item.content === draft.content.trim())) {
      setDraft(null)
    }
    if (forgetting) setForgetting(items.find((item) => item.id === forgetting.id) ?? null)
    setFeedback(null)
  }

  const writeFeedback = feedback ? (
    <ActionFeedback state={feedback.state} description={feedback.text} action={feedback.state === 'submit-error' ? undefined : (
      <button type="button" className="m3-btn m3-btn--text" disabled={memory.isFetching} onClick={() => void verifyMemory()}>核对</button>
    )} />
  ) : null

  return (
    <div className="ir-learning" role="region" aria-label="研究辅导与记忆">
      <div className="ir-learning-body">
        <section className="ir-learning-intro" aria-labelledby={`${topicId}-title`}>
          <div className="ir-learning-heading">
            <span className="ir-learning-emblem" aria-hidden="true"><BookOpen size={19} strokeWidth={1.65} /></span>
            <h2 id={`${topicId}-title`}>研究辅导</h2>
          </div>
          <label htmlFor={topicId} className="sr-only">想讨论的概念或问题</label>
          <input id={topicId} className="ir-learning-topic" placeholder="想讨论什么？（选填）" value={topic} maxLength={80}
            disabled={archived} onChange={(event) => setTopic(event.target.value)} />
          <div className="ir-learning-modes">
            {learningModes.map((mode) => <button type="button" key={mode.id} className="ir-learning-mode"
              data-tone={mode.id} disabled={archived || busy}
              onClick={() => onAsk(mode.prompt(topic.trim()))}>
              <span className="ir-learning-mode-icon" aria-hidden="true"><mode.icon size={17} strokeWidth={1.7} /></span>
              <span><strong>{mode.label}</strong><small>{mode.hint}</small></span>
              <ArrowDownRight size={16} aria-hidden="true" />
            </button>)}
          </div>
        </section>

        {memory.data?.concepts.length ? <section className="ir-learning-section" aria-label="最近学习">
          <h3>最近学习</h3>
          <div className="ir-learning-concepts">
            {memory.data.concepts.map((item) => <article className="ir-learning-concept" key={item.concept}>
              <div><strong>{item.concept}</strong><small>{statusLabels[item.learning_status]}</small></div>
              <div className="ir-learning-item-actions">
                {!archived ? <button type="button" className="m3-btn m3-btn--tonal" disabled={busy}
                  aria-label={`回顾${item.concept}`} onClick={() => onAsk(learningModes[0].prompt(item.concept))}>
                  回顾 <ArrowRight aria-hidden="true" size={14} /></button> : null}
                {item.source_message_id && onOpenMessage ? <button type="button" className="m3-btn m3-btn--text"
                  aria-label={`查看${item.concept}的原讨论`} onClick={() => onOpenMessage(item.source_message_id!)}>原讨论</button> : null}
              </div>
            </article>)}
          </div>
        </section> : null}

        <section className="ir-learning-section ir-project-memory" aria-label="项目记忆">
          <div className="ir-learning-section-head">
            <h3>项目记忆</h3>
            {!archived && memory.data ? <button type="button" className="m3-btn m3-btn--text ir-learning-add" ref={addPreference}
              disabled={!!draft || !!forgetting || change.isPending} onClick={event => {
                const preference = memory.data?.items.find((item) => item.kind === 'preference')
                editMemory(event, preference ? { kind: 'edit', item: preference, content: preference.content } : { kind: 'create', content: '' })
              }}><Plus size={15} aria-hidden="true" />{memory.data.items.some((item) => item.kind === 'preference') ? '设置偏好' : '添加偏好'}</button> : null}
          </div>
          {notice && <p className="ir-learning-note" role="status">{notice}</p>}
          {memory.isPending && <ActionFeedback state="loading" title="正在读取项目记忆" />}
          {memory.isError && <ActionFeedback state={memory.data ? 'stale' : 'read-error'} title="项目记忆暂时无法读取"
            action={<button type="button" className="m3-btn m3-btn--text" onClick={() => void memory.refetch()}>重试</button>} />}
          {memory.data && !memory.data.enabled && <p className="ir-learning-note">目前已关闭记忆召回。你仍可查看、编辑和忘记已保存的内容。</p>}
          {draft && <form className="ir-learning-edit" onSubmit={(event) => void save(event)}>
            <label htmlFor={draftId}>{draft.kind === 'create' || draft.item.kind === 'preference' ? '希望怎样解释？' : '修改这条学习记录'}</label>
            <textarea id={draftId} autoFocus autoComplete="off" value={draft.content} maxLength={600} rows={3}
              placeholder="例如：先举一个例子，再解释公式" onChange={(event) => setDraft({ ...draft, content: event.target.value })} />
            {writeFeedback}
            <div className="ir-learning-edit-actions">
              <button type="button" className="m3-btn m3-btn--text" disabled={change.isPending} onClick={() => {
                setDraft(null)
                setFeedback(null)
                returnToEditorTrigger()
              }}>取消</button>
              <button type="submit" className="m3-btn m3-btn--filled" disabled={!draft.content.trim() || change.isPending || !!feedback && feedback.state !== 'submit-error'}>
                {change.isPending ? '保存中…' : '保存'}
              </button>
            </div>
          </form>}
          {memory.data && memory.data.items.length === 0 && !draft && <div className="ir-learning-empty">
            <p className="ir-learning-note">可以先记下你偏好的解释方式。</p>
            {!archived ? <button type="button" className="m3-btn m3-btn--outlined" disabled={change.isPending}
              onClick={event => editMemory(event, { kind: 'create', content: '先举一个具体例子，再解释定义和公式。' })}>
              <Plus size={14} aria-hidden="true" /> 先举例，再讲公式</button> : null}
          </div>}
          {memory.data?.items.length ? <ul className="ir-learning-items">
            {memory.data.items.map((item) => {
              const source = item.source_message_id
              return <li key={item.id} className="ir-learning-item">
                <div className="ir-learning-item-meta">
                  <span>{item.kind === 'preference' ? '解释偏好' : item.learning_status ? statusLabels[item.learning_status] : '学习记录'}</span>
                  {source && onOpenMessage ? <button type="button" className="m3-btn m3-btn--text ir-learning-source"
                    onClick={() => onOpenMessage(source)}><MessageCircle size={13} aria-hidden="true" />原讨论</button> : null}
                </div>
                <p>{item.content}</p>
                {!archived && <div className="ir-learning-item-actions">
                  <button type="button" className="m3-btn m3-btn--text" aria-label={item.kind === 'preference' ? '编辑解释偏好' : `编辑${item.concept || '学习'}记录`}
                    disabled={!!draft || !!forgetting || change.isPending}
                    onClick={event => editMemory(event, { kind: 'edit', item, content: item.content })}><Pencil size={14} aria-hidden="true" /> 编辑</button>
                  <button type="button" className="m3-btn m3-btn--text ir-forget-action" aria-label={item.kind === 'preference' ? '忘记解释偏好' : `忘记${item.concept || '学习'}记录`}
                    disabled={!!draft || !!forgetting || change.isPending}
                    onClick={(event) => {
                      forgetTrigger.current = event.currentTarget
                      setForgetting(item)
                      setFeedback(null)
                      setNotice('')
                    }}><Trash2 size={14} aria-hidden="true" /> 忘记</button>
                </div>}
              </li>
            })}
          </ul> : null}
          {memory.data?.used.length ? <details className="ir-learning-recall">
            <summary><History size={16} aria-hidden="true" />查看上轮记忆引用 <ChevronDown size={15} aria-hidden="true" /></summary>
            <ul>{memory.data.used.map((entry) => <li key={entry.id}><small>{entry.reason}</small>
              <p>{entry.stale ? '该条记忆已变更，下一轮将使用当前设置。' : entry.content}</p></li>)}</ul>
          </details> : null}
        </section>
      </div>

      <Dialog open={!!forgetting} onOpenChange={(open) => {
        if (!open && !change.isPending) { setForgetting(null); setFeedback(null) }
      }}>
        <DialogContent onCloseAutoFocus={(event) => {
          event.preventDefault()
          const trigger = forgetTrigger.current
          const target = trigger?.isConnected && !trigger.disabled ? trigger : addPreference.current
          target?.focus({ preventScroll: true })
        }}>
          <DialogTitle>忘记这条记忆？</DialogTitle>
          <DialogDescription>之后的研究辅导将停止参考它。你仍可查看原始讨论。</DialogDescription>
          {writeFeedback}
          <div className="ir-learning-edit-actions">
            <button type="button" className="m3-btn m3-btn--text" disabled={change.isPending} onClick={() => { setForgetting(null); setFeedback(null) }}>取消</button>
            <button type="button" className="m3-btn m3-btn--filled" disabled={change.isPending || !!feedback && feedback.state !== 'submit-error'}
              onClick={() => void forget()}>{change.isPending ? '处理中…' : '确认忘记'}</button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  )
}
