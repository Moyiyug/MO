// Offline browser fixture only. This module is never imported by the application.
import { createRoot } from 'react-dom/client'
import { ActionFeedback } from '../../../src/components/common/ActionFeedback'
import { Button } from '../../../src/components/ui/button'

export function showFeedbackGallery() {
  const host = document.createElement('div')
  host.className = 'm3-scope'
  host.id = 'offline-state-gallery'
  Object.assign(host.style, { position: 'fixed', inset: '0', zIndex: '9999', overflow: 'auto', padding: '16px', background: 'var(--m3-surface)', display: 'grid', gap: '16px', alignContent: 'start' })
  document.body.append(host)
  const root = createRoot(host)
  const states = ['loading', 'empty', 'no-match', 'read-error', 'stale', 'pending', 'submit-error', 'unknown', 'conflict', 'waiting', 'success', 'interrupted'] as const
  root.render(<>{states.map(state => <ActionFeedback key={state} state={state} description="离线验收样本：说明当前状态，保留已输入的内容，并提供下一步。" action={<Button size="sm" variant="outline">查看详情</Button>} />)}</>)
  return () => { root.unmount(); host.remove() }
}
