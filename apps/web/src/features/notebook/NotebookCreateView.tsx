import { useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { useCreateConversation } from '@/api/conversations'
import { routePaths } from '@/app/routePaths'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Input } from '@/components/ui/input'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'

import { notebookWriteUnconfirmed } from './notebookWrites'

export function NotebookCreateView() {
  const create = useCreateConversation()
  const navigate = useNavigate()
  const submitting = useRef(false)
  const composing = useRef(false)
  const [name, setName] = useState('')
  const [failure, setFailure] = useState<'failed' | 'unknown' | null>(null)

  async function submit() {
    if (submitting.current || composing.current || failure === 'unknown') return
    submitting.current = true
    setFailure(null)
    try {
      const title = name.trim()
      const conversation = await create.mutateAsync(title ? { title } : {})
      void navigate(routePaths.agent.conversation(conversation.id), { replace: true })
    } catch (error) {
      setFailure(notebookWriteUnconfirmed(error) ? 'unknown' : 'failed')
    } finally {
      submitting.current = false
    }
  }

  return (
    <section className="m3-notebook-create" aria-labelledby="notebook-create-title">
      <h1 id="notebook-create-title" className="m3-page-title">新建笔记本</h1>
      <p className="m3-control-text text-m3-on-surface-variant">创建后可以添加来源、提问并保存笔记。</p>
      <form className="grid gap-3" onSubmit={(event) => { event.preventDefault(); void submit() }}>
        <label className="grid gap-2 m3-control-text">
          笔记本名称
          <Input
            value={name}
            placeholder="未命名笔记本"
            maxLength={200}
            disabled={create.isPending}
            onChange={(event) => setName(event.target.value)}
            onCompositionStart={() => { composing.current = true }}
            onCompositionEnd={() => { composing.current = false }}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !shouldSubmitOnEnter(event, composing.current)) event.preventDefault()
            }}
          />
        </label>
        {failure === 'failed' ? <ActionFeedback state="submit-error" title="新建笔记本失败" description="请重试。" /> : null}
        {failure === 'unknown' ? <ActionFeedback state="unknown" description="暂时无法确认是否已创建。请返回列表核对。" /> : null}
        <div className="flex flex-wrap gap-2">
          <button type="submit" className="m3-btn m3-btn--filled" disabled={create.isPending || failure === 'unknown'}>
            {create.isPending ? '正在新建…' : '创建笔记本'}
          </button>
          <Link className="m3-btn m3-btn--outlined" to={routePaths.agent.list()}>返回笔记本列表</Link>
        </div>
      </form>
    </section>
  )
}
