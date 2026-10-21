import { useEffect, useId, useRef, useState, type ReactNode } from 'react'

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

/**
 * Small popover menu (AUDIT §2.6 浮层 + M3 入场). Trigger is rendered by the caller via `trigger(props)`.
 * Destructive items can carry `confirm`, so deleting always takes a second click.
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
  const wrap = useRef<HTMLSpanElement>(null)
  const id = useId()
  useEffect(() => {
    if (!open) return
    const onDown = (event: PointerEvent) => {
      if (wrap.current && !wrap.current.contains(event.target as Node)) {
        setOpen(false)
        setConfirming(null)
      }
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false)
        setConfirming(null)
      }
    }
    document.addEventListener('pointerdown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])
  const pending = items.find((item) => item.key === confirming)
  return (
    <span ref={wrap} className={cn('ui-menu-wrap', className)}>
      {trigger({ onClick: () => { setConfirming(null); setOpen((value) => !value) }, 'aria-expanded': open, 'aria-haspopup': 'menu', 'aria-controls': id })}
      {open ? (
        <div id={id} role="menu" aria-label={label} className="ui-menu ui-popover" data-align={align} data-side={side}>
          {header}
          {pending?.confirm ? (
            <div className="ui-menu-confirm" role="group" aria-label={pending.confirm.text}>
              <p className="m-0">{pending.confirm.text}</p>
              <div>
                <button type="button" className="ui-btn ui-btn--ghost ui-btn--sm" onClick={() => setConfirming(null)}>取消</button>
                <button
                  type="button"
                  className="ui-btn ui-btn--danger ui-btn--sm"
                  onClick={() => {
                    setOpen(false)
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
                    setOpen(false)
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
      ) : null}
    </span>
  )
}
