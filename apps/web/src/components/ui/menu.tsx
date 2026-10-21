import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

import { cn } from '@/lib/utils'

export interface MenuItem {
  key: string
  label: ReactNode
  icon?: ReactNode
  onSelect?: () => void
  disabled?: boolean
  danger?: boolean
  checked?: boolean
  /** Ask once inside the menu before running a destructive action. */
  confirm?: { text: string; confirmLabel?: string }
  separatorBefore?: boolean
  title?: string
}

const GAP = 6
const EDGE = 8

/**
 * Small popover menu (AUDIT §2.6 浮层 + M3 入场). Trigger is rendered by the caller via `trigger(props)`.
 * Destructive items can carry `confirm`, so deleting always takes a second click.
 *
 * The popover is portaled to <body> with fixed positioning so a scroll container or a row with
 * `overflow: hidden` never clips it; it flips above the trigger when there is no room below and
 * stays inside the viewport. Inside a modal dialog it renders in place (the dialog owns focus/pointer).
 */
export function Menu({
  trigger,
  items,
  align = 'end',
  side = 'bottom',
  label,
  className,
  header,
}: {
  trigger: (props: { onClick: () => void; 'aria-expanded': boolean; 'aria-haspopup': 'menu'; 'aria-controls': string }) => ReactNode
  items: MenuItem[]
  align?: 'start' | 'end'
  side?: 'top' | 'bottom'
  label: string
  className?: string
  header?: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [confirming, setConfirming] = useState<string | null>(null)
  const [pos, setPos] = useState<{ top: number; left: number; side: 'top' | 'bottom' } | null>(null)
  const [inDialog, setInDialog] = useState(false)
  const wrap = useRef<HTMLSpanElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const id = useId()

  const close = useCallback(() => {
    setOpen(false)
    setConfirming(null)
    setPos(null)
  }, [])

  const place = useCallback(() => {
    const anchor = wrap.current
    const node = menu.current
    if (!anchor || !node) return
    const rect = anchor.getBoundingClientRect()
    const width = node.offsetWidth
    const height = node.offsetHeight
    const vw = window.innerWidth
    const vh = window.innerHeight
    const below = vh - rect.bottom - GAP - EDGE
    const above = rect.top - GAP - EDGE
    let resolved: 'top' | 'bottom' = side
    if (side === 'bottom' && height > below && above > below) resolved = 'top'
    if (side === 'top' && height > above && below > above) resolved = 'bottom'
    let top = resolved === 'bottom' ? rect.bottom + GAP : rect.top - GAP - height
    top = Math.max(EDGE, Math.min(top, vh - height - EDGE))
    let left = align === 'start' ? rect.left : rect.right - width
    left = Math.max(EDGE, Math.min(left, vw - width - EDGE))
    setPos({ top, left, side: resolved })
  }, [align, side])

  useLayoutEffect(() => {
    if (!open) return
    setInDialog(Boolean(wrap.current?.closest('[role="dialog"]')))
  }, [open])

  useLayoutEffect(() => {
    if (open && !inDialog) place()
  }, [open, inDialog, confirming, place])

  useEffect(() => {
    if (!open) return
    const onDown = (event: PointerEvent) => {
      const target = event.target as Node
      if (wrap.current?.contains(target) || menu.current?.contains(target)) return
      close()
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') close()
    }
    const onMove = () => place()
    document.addEventListener('pointerdown', onDown)
    document.addEventListener('keydown', onKey)
    window.addEventListener('resize', onMove)
    window.addEventListener('scroll', onMove, true)
    return () => {
      document.removeEventListener('pointerdown', onDown)
      document.removeEventListener('keydown', onKey)
      window.removeEventListener('resize', onMove)
      window.removeEventListener('scroll', onMove, true)
    }
  }, [open, close, place])

  const pending = items.find((item) => item.key === confirming)
  const floating = open && !inDialog
  const style: CSSProperties | undefined = floating
    ? { position: 'fixed', top: pos?.top ?? 0, left: pos?.left ?? 0, right: 'auto', bottom: 'auto', visibility: pos ? undefined : 'hidden' }
    : undefined

  const popover = open ? (
    <div
      ref={menu}
      id={id}
      role="menu"
      aria-label={label}
      className={cn('ui-menu ui-popover', floating && 'is-floating')}
      data-align={align}
      data-side={floating ? (pos?.side ?? side) : side}
      style={style}
    >
      {header}
      {pending?.confirm ? (
        <div className="ui-menu-confirm" role="group" aria-label={pending.confirm.text}>
          <p className="m-0">{pending.confirm.text}</p>
          <div>
            <button type="button" className="ui-btn ui-btn--ghost ui-btn--sm" onClick={() => setConfirming(null)}>取消</button>
            <button
              type="button"
              className="ui-btn ui-btn--danger ui-btn--sm"
              autoFocus
              onClick={() => {
                close()
                pending.onSelect?.()
              }}
            >
              {pending.confirm.confirmLabel ?? '确认'}
            </button>
          </div>
        </div>
      ) : (
        items.map((item) => (
          <div key={item.key} className="contents">
            {item.separatorBefore ? <div className="ui-menu-sep" role="separator" /> : null}
            <button
              type="button"
              role={item.checked === undefined ? 'menuitem' : 'menuitemradio'}
              aria-checked={item.checked === undefined ? undefined : item.checked}
              className={cn('ui-menu-item', item.danger && 'is-danger')}
              disabled={item.disabled}
              title={item.title}
              onClick={() => {
                if (item.confirm) {
                  setConfirming(item.key)
                  return
                }
                close()
                item.onSelect?.()
              }}
            >
              {item.icon}
              <span className="min-w-0 flex-1 truncate">{item.label}</span>
            </button>
          </div>
        ))
      )}
    </div>
  ) : null

  return (
    <span ref={wrap} className={cn('ui-menu-wrap', className)}>
      {trigger({ onClick: () => { setConfirming(null); if (open) close(); else setOpen(true) }, 'aria-expanded': open, 'aria-haspopup': 'menu', 'aria-controls': id })}
      {popover && floating && typeof document !== 'undefined' ? createPortal(popover, document.body) : popover}
    </span>
  )
}
