import { useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import type { ArtifactType, RegenerateArtifactRequest } from '@/types'

import { ARTIFACT_PRESENTATIONS } from '../artifactPresentation'

interface ArtifactRegenerateDialogProps {
  open: boolean
  artifactType: ArtifactType
  baseVersion: number
  pending: boolean
  onOpenChange: (open: boolean) => void
  onRegenerate: (payload: RegenerateArtifactRequest) => Promise<void>
}

export function ArtifactRegenerateDialog({
  open,
  artifactType,
  baseVersion,
  pending,
  onOpenChange,
  onRegenerate,
}: ArtifactRegenerateDialogProps) {
  const [feedback, setFeedback] = useState('')
  const requestRef = useRef<{ feedback: string; key: string } | null>(null)
  const label = ARTIFACT_PRESENTATIONS[artifactType].label

  const changeFeedback = (value: string) => {
    setFeedback(value)
    if (requestRef.current?.feedback !== value.trim()) requestRef.current = null
  }

  const changeOpen = (nextOpen: boolean) => {
    if (!nextOpen && !pending) {
      setFeedback('')
      requestRef.current = null
    }
    onOpenChange(nextOpen)
  }

  const submit = async () => {
    const normalized = feedback.trim()
    if (!normalized || pending) return
    if (!requestRef.current || requestRef.current.feedback !== normalized) {
      requestRef.current = {
        feedback: normalized,
        key: createIdempotencyKey(`artifact:${artifactType}`),
      }
    }
    await onRegenerate({
      base_version: baseVersion,
      feedback: normalized,
      idempotency_key: requestRef.current.key,
    })
    setFeedback('')
    requestRef.current = null
    onOpenChange(false)
  }

  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>定向再生成{label}</DialogTitle>
          <DialogDescription>
            将基于版本 {baseVersion} 创建新版本。现有版本、反馈与历史会保留，不会就地覆盖。
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2">
          <Label htmlFor="artifact-regeneration-feedback">再生成反馈</Label>
          <Textarea
            id="artifact-regeneration-feedback"
            value={feedback}
            disabled={pending}
            onChange={(event) => changeFeedback(event.target.value)}
            placeholder="明确说明需要补强、更正或保留的内容"
          />
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" disabled={pending} onClick={() => changeOpen(false)}>取消</Button>
          <Button type="button" disabled={!feedback.trim() || pending} onClick={() => void submit()}>
            创建新版本
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
