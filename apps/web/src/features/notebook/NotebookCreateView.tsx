import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { useCreateConversation } from '@/api/conversations'
import { routePaths } from '@/app/routePaths'

/** `/agent/new`: create an empty notebook, then open it (guided by 「添加一个仓库开始学习」). */
export function NotebookCreateView() {
  const create = useCreateConversation()
  const navigate = useNavigate()
  const started = useRef(false)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    if (started.current) return
    started.current = true
    create
      .mutateAsync({})
      .then((conversation) => navigate(routePaths.agent.conversation(conversation.id), { replace: true }))
      .catch(() => setFailed(true))
  }, [create, navigate])
  return (
    <div className="grid h-full place-items-center p-10 text-sm text-[var(--mo-ink-muted)]">
      {failed ? (
        <p role="alert">新建笔记本失败，请稍后重试。<Link className="mo-link" to={routePaths.agent.list()}>返回笔记本列表</Link></p>
      ) : (
        <p role="status">正在新建笔记本…</p>
      )}
    </div>
  )
}
