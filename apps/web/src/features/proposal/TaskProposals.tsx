import { useRef, useState } from 'react'
import { CheckCircle2 } from 'lucide-react'
import { Link } from 'react-router-dom'

import { MOError } from '@/api/client'
import { routePaths } from '@/app/routePaths'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { notebookWriteUnconfirmed } from '@/features/notebook/notebookWrites'
import type { ProposalView } from '@/types/proposal'

type Request = { state: 'pending' | 'unknown' | 'checking' | 'read-failed' | 'unmatched'; ids: string[] }

export function TaskProposals({ view, busy, dirty, mainAction, onDerive, readCurrent }: {
  view: ProposalView
  busy: boolean
  dirty: boolean
  mainAction: boolean
  onDerive: (ids: string[]) => Promise<ProposalView | undefined>
  readCurrent: () => Promise<ProposalView>
}) {
  const [picked, setPicked] = useState<string[]>([])
  const [request, setRequest] = useState<Request | null>(null)
  const [error, setError] = useState<string | null>(null)
  const locked = useRef(false)
  const open = view.stage === 'contract' ? view.task_proposals.filter(task => !task.task_id) : []
  const selected = open.filter(task => picked.includes(task.id)).map(task => task.id)
  const pending = request?.state === 'pending' || request?.state === 'checking'
  const unconfirmed = request?.state === 'unknown' || request?.state === 'read-failed'
  const blocked = busy || pending || unconfirmed || dirty || view.gate.can_derive === false

  function confirm(current: ProposalView, ids: string[]) {
    const accepted = ids.filter(id => current.task_proposals.some(task => task.id === id && task.task_id))
    setPicked(previous => previous.filter(id => !accepted.includes(id)))
    return ids.filter(id => !accepted.includes(id))
  }

  async function derive() {
    if (blocked || !selected.length || locked.current) return
    locked.current = true
    setError(null)
    setRequest({ state: 'pending', ids: selected })
    try {
      const current = await onDerive(selected)
      const remaining = current ? confirm(current, selected) : selected
      setRequest(remaining.length ? { state: 'unknown', ids: remaining } : null)
    } catch (failure) {
      if (notebookWriteUnconfirmed(failure)) setRequest({ state: 'unknown', ids: selected })
      else {
        setRequest(null)
        const code = failure instanceof MOError ? failure.errorCode : ''
        setError(code === 'EXPERIMENT_DESIGN_BLOCKED' || code === 'EXPERIMENT_DESIGN_NEEDS_INFORMATION'
          ? '请先核对实验条件。已保留任务选择。'
          : '未能创建任务。已保留任务选择，请核对后重试。')
      }
    } finally {
      locked.current = false
    }
  }

  async function reconcile() {
    if (!request || locked.current) return
    locked.current = true
    setRequest({ ...request, state: 'checking' })
    try {
      const current = await readCurrent()
      const remaining = confirm(current, request.ids)
      setRequest(remaining.length ? { state: 'unmatched', ids: remaining } : null)
    } catch {
      setRequest({ ...request, state: 'read-failed' })
    } finally {
      locked.current = false
    }
  }

  return (
    <section className="mo-pr-section" aria-label="派生任务">
      <h3>派生研究任务</h3>
      {open.length ? <p>选中的提议将按当前保存的契约冻结为一个版本，并分别创建研究任务。计划需要在任务页批准，再单独开始执行。</p> : null}
      {open.length && dirty ? <p>先保存契约草稿，再派生任务。</p> : null}
      {open.length && view.gate.can_derive === false ? <p>{view.gate.reason || '请先满足服务端的派生条件。'}</p> : null}
      {error ? <ActionFeedback state="submit-error" description={error} /> : null}
      {request?.state === 'pending' ? <ActionFeedback state="pending" title="正在派生研究任务" /> : null}
      {request?.state === 'checking' ? <ActionFeedback state="loading" title="正在读取关联任务" /> : null}
      {unconfirmed ? <ActionFeedback state="unknown" description={request?.state === 'read-failed'
        ? '关联任务读取失败，任务选择已保留。' : '暂时无法确认派生结果。请先核对关联任务，任务选择已保留。'}
        action={<button type="button" className="m3-btn m3-btn--outlined" onClick={() => void reconcile()}>核对派生结果</button>} /> : null}
      {request?.state === 'unmatched' ? <ActionFeedback state="unknown" description="暂未找到其余所选提议的关联任务。可以继续核对，或手动重新提交尚未关联的提议。"
        action={<button type="button" className="m3-btn m3-btn--outlined" onClick={() => void reconcile()}>核对派生结果</button>} /> : null}
      <ul className="mo-pr-tasks">
        {view.task_proposals.filter(task => view.stage === 'contract' || task.task_id).map(task => (
          <li key={task.id}>
            {task.task_id ? (
              <Link to={routePaths.tasks.section(task.task_id, 'plan')} className="mo-pr-task-link">
                <CheckCircle2 aria-hidden="true" /><strong>{task.title}</strong><span>已创建 · 查看计划</span>
              </Link>
            ) : (
              <label>
                <input type="checkbox" checked={picked.includes(task.id)} disabled={pending || unconfirmed}
                  onChange={event => {
                    const checked = event.target.checked
                    setPicked(previous => checked ? [...previous, task.id] : previous.filter(id => id !== task.id))
                  }} />
                <span><strong>{task.title}</strong><small>{task.research_mode === 'paper_only' ? '仅论文' : '仓库 + 论文'} · {task.goal}</small></span>
              </label>
            )}
          </li>
        ))}
      </ul>
      {open.length ? (
        <button type="button" className={`m3-btn ${mainAction ? 'm3-btn--filled' : 'm3-btn--outlined'}`}
          disabled={blocked || !selected.length} onClick={() => void derive()}>
          {selected.length ? `冻结契约并创建 ${selected.length} 个任务` : '先勾选要创建的任务'}
        </button>
      ) : null}
    </section>
  )
}
