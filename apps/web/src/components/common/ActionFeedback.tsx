import type { ReactNode } from 'react'
import { AlertCircle, CheckCircle2, CircleHelp, Clock, Inbox, PauseCircle, Search } from 'lucide-react'

import { cn } from '@/lib/utils'

const feedback = {
  loading: { title: '加载中', icon: Clock },
  empty: { title: '暂无内容', icon: Inbox },
  'no-match': { title: '无匹配结果', icon: Search },
  'read-error': { title: '读取失败', icon: AlertCircle },
  stale: { title: '状态暂未同步', icon: CircleHelp },
  pending: { title: '正在提交', icon: Clock },
  'submit-error': { title: '提交失败', icon: AlertCircle },
  unknown: { title: '结果待核对', icon: CircleHelp },
  conflict: { title: '版本冲突', icon: AlertCircle },
  waiting: { title: '等待用户', icon: PauseCircle },
  success: { title: '已完成', icon: CheckCircle2 },
  interrupted: { title: '已中断', icon: PauseCircle },
}

export function ActionFeedback({
  state,
  title = feedback[state].title,
  description,
  action,
  className,
}: {
  state: keyof typeof feedback
  title?: string
  description?: ReactNode
  action?: ReactNode
  className?: string
}) {
  const Icon = feedback[state].icon
  const alert = state === 'read-error' || state === 'submit-error' || state === 'conflict'
  return (
    <div className={cn('m3-feedback', className)} data-feedback={state}>
      <Icon aria-hidden="true" />
      <div className="m3-feedback-copy" role={alert ? 'alert' : 'status'}>
        <p className="m3-feedback-title">{title}</p>
        {description ? <p>{description}</p> : null}
      </div>
      {action ? <div className="m3-feedback-action">{action}</div> : null}
    </div>
  )
}
