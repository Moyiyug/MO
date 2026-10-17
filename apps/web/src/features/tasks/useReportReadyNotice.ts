import { useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import type { TaskStatus } from '@/types'

export function useReportReadyNotice(taskId: string, status: TaskStatus | undefined, reportPath: string): void {
  const navigate = useNavigate()
  const previous = useRef<{ taskId: string; status: TaskStatus | undefined } | null>(null)

  useEffect(() => {
    const prev = previous.current
    previous.current = { taskId, status }
    if (!prev || prev.taskId !== taskId) return
    if (prev.status !== 'EXECUTING' || status !== 'REPORT_DRAFT') return

    toast.success('报告草稿已生成', {
      description: '可以开始阅读了',
      action: { label: '查看报告', onClick: () => navigate(reportPath) },
    })
    if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
      new Notification('MO：报告草稿已生成', { body: '回到页面查看报告' })
    }
  }, [navigate, reportPath, status, taskId])
}

export function requestReportNotifyPermission(): Promise<NotificationPermission | 'unsupported'> {
  if (typeof Notification === 'undefined' || typeof Notification.requestPermission !== 'function') {
    return Promise.resolve('unsupported')
  }
  return Notification.requestPermission()
}
