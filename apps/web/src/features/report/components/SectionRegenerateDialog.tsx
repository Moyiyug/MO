import { useRef, useState } from 'react'
import { Check } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import type { CanonicalReportSectionKey, RegenerateSectionRequest } from '@/types'

export function SectionRegenerateDialog({ open, sectionKey, sectionTitle, baseVersion, pending, onOpenChange, onRegenerate }: {
  open: boolean
  sectionKey: CanonicalReportSectionKey
  sectionTitle: string
  baseVersion: number
  pending: boolean
  onOpenChange: (open: boolean) => void
  onRegenerate: (payload: RegenerateSectionRequest) => Promise<void>
}) {
  const [feedback, setFeedback] = useState('')
  const [feedbackCategory, setFeedbackCategory] = useState<NonNullable<RegenerateSectionRequest['feedback_category']>>('depth')
  const requestRef = useRef<{ feedback: string; category: string; key: string } | null>(null)
  const changeOpen = (next: boolean) => {
    if (!next && !pending) { setFeedback(''); setFeedbackCategory('depth'); requestRef.current = null }
    onOpenChange(next)
  }
  const changeFeedback = (value: string) => {
    setFeedback(value)
    if (requestRef.current?.feedback !== value.trim()) requestRef.current = null
  }
  const changeCategory = (value: NonNullable<RegenerateSectionRequest['feedback_category']>) => {
    setFeedbackCategory(value)
    requestRef.current = null
  }
  const submit = async () => {
    const normalized = feedback.trim()
    if (!normalized || pending) return
    if (!requestRef.current || requestRef.current.feedback !== normalized || requestRef.current.category !== feedbackCategory) requestRef.current = { feedback: normalized, category: feedbackCategory, key: createIdempotencyKey(`section:${sectionKey}`) }
    await onRegenerate({ base_version: baseVersion, feedback: normalized, feedback_category: feedbackCategory, idempotency_key: requestRef.current.key })
    setFeedback('')
    requestRef.current = null
    onOpenChange(false)
  }
  return <Dialog open={open} onOpenChange={changeOpen}><DialogContent><DialogHeader><DialogTitle>定向再生成{sectionTitle}</DialogTitle><DialogDescription>将基于报告版本 {baseVersion} 创建新报告版本，并为本节主产物创建新版本。旧版本与反馈历史均保留。</DialogDescription></DialogHeader><div className="space-y-2"><Label>反馈类型</Label><div className="flex flex-wrap gap-2">{([['depth', '深度'], ['accuracy', '准确性'], ['structure', '结构'], ['examples', '示例'], ['repetition', '重复'], ['evidence_boundary', '证据边界']] as const).map(([value, label]) => <button key={value} type="button" className="m3-chip" aria-pressed={feedbackCategory === value} disabled={pending} onClick={() => changeCategory(value)}>{feedbackCategory === value && <Check aria-hidden="true" />}{label}</button>)}</div></div><div className="space-y-2"><Label htmlFor="section-feedback">本节反馈</Label><Textarea id="section-feedback" value={feedback} disabled={pending} onChange={(event) => changeFeedback(event.target.value)} placeholder="说明需要补强、更正或保留的内容" /></div><DialogFooter><Button type="button" variant="outline" disabled={pending} onClick={() => changeOpen(false)}>取消</Button><Button type="button" disabled={!feedback.trim() || pending} onClick={() => void submit()}>创建新版本</Button></DialogFooter></DialogContent></Dialog>
}
