import { useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { useCreateConversation } from '@/api/conversations'
import { routePaths } from '@/app/routePaths'

export function NotebookCreateView() {
  const create = useCreateConversation()
  const navigate = useNavigate()
  const submitting = useRef(false)
  const [failed, setFailed] = useState(false)

  async function submit() {
    if (submitting.current) return
    submitting.current = true
    setFailed(false)
    try {
      const conversation = await create.mutateAsync({})
      void navigate(routePaths.agent.conversation(conversation.id), { replace: true })
    } catch {
      setFailed(true)
    } finally {
      submitting.current = false
    }
  }

  return (
    <section className="m3-state" aria-labelledby="notebook-create-title">
      <h1 id="notebook-create-title" className="m3-state-title">新建笔记本</h1>
      <p className="m3-state-desc">创建后可以添加来源、提问并保存笔记。</p>
      {failed && <p role="alert">新建笔记本失败，请重试。</p>}
      <div className="m3-state-actions">
        <button type="button" className="m3-btn m3-btn--filled" disabled={create.isPending} onClick={() => void submit()}>
          {create.isPending ? '正在新建…' : '创建笔记本'}
        </button>
        <Link className="m3-btn m3-btn--outlined" to={routePaths.agent.list()}>返回笔记本列表</Link>
      </div>
    </section>
  )
}
