import { useEffect, useRef, useState } from 'react'

import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { isCompositionKey, shouldSubmitOnEnter } from '@/lib/editorEnter'

export function NotebookTitleEditor({
  title,
  label,
  saveLabel = '保存',
  failure,
  onSave,
  onClose,
}: {
  title: string
  label: string
  saveLabel?: string
  failure: string
  onSave: (next: string, callbacks: { onSuccess: () => void; onError: (error: unknown) => void }) => void
  onClose: () => void
}) {
  const [value, setValue] = useState(title)
  const [status, setStatus] = useState<'idle' | 'saving' | 'failed'>('idle')
  const input = useRef<HTMLInputElement>(null)
  const latest = useRef(title)
  const confirmed = useRef(title)
  const submitting = useRef(false)
  const composing = useRef(false)
  useEffect(() => {
    input.current?.focus({ preventScroll: true })
    input.current?.select()
  }, [])

  function save() {
    const next = latest.current.trim()
    if (submitting.current || composing.current || !next) return
    if (next === confirmed.current) {
      onClose()
      return
    }
    submitting.current = true
    setStatus('saving')
    const submitted = latest.current
    onSave(next, {
      onSuccess: () => {
        confirmed.current = next
        submitting.current = false
        setStatus('idle')
        if (latest.current === submitted) onClose()
      },
      onError: () => {
        submitting.current = false
        setStatus('failed')
      },
    })
  }

  return (
    <form className="m3-notebook-title-editor grid min-w-0 gap-2" onSubmit={(event) => { event.preventDefault(); save() }}>
      <Input
        ref={input}
        aria-label={label}
        value={value}
        maxLength={200}
        onChange={(event) => {
          latest.current = event.target.value
          setValue(latest.current)
        }}
        onCompositionStart={() => { composing.current = true }}
        onCompositionEnd={() => { composing.current = false }}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && !shouldSubmitOnEnter(event, composing.current)) event.preventDefault()
          if (event.key === 'Escape' && !isCompositionKey(event, composing.current) && !submitting.current) {
            event.preventDefault()
            event.stopPropagation()
            onClose()
          }
        }}
      />
      {status === 'failed' ? <ActionFeedback state="submit-error" title={failure} /> : null}
      <div className="flex flex-wrap justify-end gap-2">
        <Button type="button" size="sm" variant="ghost" disabled={status === 'saving'} onClick={onClose}>取消</Button>
        <Button type="submit" size="sm" disabled={!value.trim() || status === 'saving'}>
          {status === 'saving' ? '正在保存…' : saveLabel}
        </Button>
      </div>
    </form>
  )
}
