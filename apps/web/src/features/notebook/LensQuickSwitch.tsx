import { useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import { useNotebookSettings, useNotebookSettingsSync, usePatchNotebookSettings, useReloadNotebookSettings, useSettingsWrite } from '@/api/notebooks'
import { lensOption } from '@/features/notebook/lens'

import { LensSelector } from './LensSelector'

export function LensQuickSwitch({ notebookId, archived = false }: { notebookId: string; archived?: boolean }) {
  const settings = useNotebookSettings(notebookId)
  useNotebookSettingsSync(notebookId)
  const write = useSettingsWrite(notebookId)
  const patch = usePatchNotebookSettings(notebookId)
  const reload = useReloadNotebookSettings(notebookId)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const [box, setBox] = useState<{ left: number; bottom: number } | null>(null)
  const server = settings.data
  const label = server ? lensOption(server.lens).label : '…'
  const locked = archived || !server || write.phase === 'saving' || write.phase === 'unknown'
  const alert = write.phase === 'conflict' || write.phase === 'error'
  const shown = write.phase === 'conflict' || write.phase === 'error' || write.phase === 'unknown'
    ? write.pending?.lens ?? server?.lens ?? null
    : server?.lens ?? null

  function close() {
    setOpen(false)
    setBox(null)
    triggerRef.current?.focus()
  }

  function toggle() {
    if (open) {
      close()
      return
    }
    const rect = triggerRef.current?.getBoundingClientRect()
    if (!rect) return
    setBox({
      left: Math.max(12, Math.min(rect.left, window.innerWidth - 24 - 360)),
      bottom: Math.max(12, window.innerHeight - rect.top + 8),
    })
    setOpen(true)
  }

  function choose(lens: NonNullable<typeof shown>) {
    if (!server || locked || write.phase === 'conflict') return
    if (lens === server.lens && !write.pending) return
    const expected = write.phase === 'error' && write.baseRevision != null ? write.baseRevision : server.revision
    patch.mutate({ lens, expected_revision: expected })
  }

  return (
    <div className="m3-lens-quick">
      <button
        ref={triggerRef}
        type="button"
        className="m3-lens-quick-trigger"
        aria-haspopup="dialog"
        aria-expanded={open}
        disabled={locked}
        onClick={toggle}
      >
        关注：{label} ▾
      </button>
      {write.message ? <p role={alert ? 'alert' : 'status'}>{write.message}</p> : null}
      {write.phase === 'conflict' ? (
        <button type="button" className="m3-btn" onClick={() => void reload().then(() => close())}>载入最新设置</button>
      ) : null}
      {write.phase === 'unknown' ? (
        <button type="button" className="m3-btn" onClick={() => void reload()}>重新确认</button>
      ) : null}
      {write.phase === 'error' && write.pending?.lens ? (
        <button type="button" className="m3-btn" onClick={() => choose(write.pending!.lens!)}>重试保存</button>
      ) : null}
      {open && shown && box ? createPortal(
        <div className="m3-lens-pop-layer">
          <button type="button" className="m3-lens-pop-backdrop" aria-label="关闭关注视角" onClick={close} />
          <div
            role="dialog"
            aria-label="选择关注视角"
            className="m3-lens-pop"
            style={{ left: box.left, bottom: box.bottom }}
          >
            <LensSelector value={shown} onChange={choose} disabled={locked || write.phase === 'conflict'} onDismiss={close} />
            {write.pending?.lens && write.pending.lens !== server?.lens ? (
              <p className="m3-settings-row-sub">已保存的是{label}。待应用选择还没有生效。</p>
            ) : null}
          </div>
        </div>,
        document.body,
      ) : null}
    </div>
  )
}
