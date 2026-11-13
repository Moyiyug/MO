/**
 * SupportingDrawer — 右侧滑出面板
 *
 * 自定义右侧抽屉面板。支持：
 * - Escape 键关闭
 * - Tab 焦点陷阱（打开后 Tab 在抽屉内循环）
 * - 背景滚动锁定
 * - 关闭后恢复焦点
 *
 * 使用示例：
 *   <SupportingDrawer open={open} onClose={() => setOpen(false)} title="节点详情">
 *     <NodeDetailContent />
 *   </SupportingDrawer>
 */

import { createPortal } from 'react-dom'
import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'

import { cn } from '@/lib/utils'

// ─── 类型 ──────────────────────────────────────────────────────────────

export interface SupportingDrawerProps {
  id?: string
  open: boolean
  onClose: () => void
  title: string
  children: ReactNode
  /** 是否标记为技术详情 */
  technical?: boolean
  /** 面板宽度 */
  width?: 'sm' | 'md' | 'lg'
  className?: string
}

const WIDTH_CLASS: Record<string, string> = {
  sm: 'max-w-sm',
  md: 'max-w-md',
  lg: 'max-w-lg',
}

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'

// ─── 组件 ──────────────────────────────────────────────────────────────

export function SupportingDrawer({
  id,
  open,
  onClose,
  title,
  children,
  technical = false,
  width = 'md',
  className,
}: SupportingDrawerProps) {
  const panelRef = useRef<HTMLElement>(null)
  const prevFocusRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    if (!open) return

    // 记住打开前焦点
    prevFocusRef.current = document.activeElement as HTMLElement

    // 锁定背景滚动
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'

    // 焦点移入抽屉
    const timer = setTimeout(() => {
      const panel = panelRef.current
      if (!panel) return
      const firstFocusable = panel.querySelector<HTMLElement>(FOCUSABLE_SELECTOR)
      firstFocusable?.focus()
    }, 100)

    // 键盘处理
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose()
        return
      }
      if (e.key === 'Tab') {
        const panel = panelRef.current
        if (!panel) return
        const focusables = panel.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)
        if (focusables.length === 0) {
          e.preventDefault()
          return
        }
        const first = focusables[0]
        const last = focusables[focusables.length - 1]
        if (e.shiftKey) {
          // Shift+Tab：如果当前焦点是第一个，循环到最后
          if (document.activeElement === first) {
            e.preventDefault()
            last.focus()
          }
        } else {
          // Tab：如果当前焦点是最后一个，循环到第一个
          if (document.activeElement === last) {
            e.preventDefault()
            first.focus()
          }
        }
      }
    }

    document.addEventListener('keydown', handleKeyDown)

    return () => {
      clearTimeout(timer)
      document.removeEventListener('keydown', handleKeyDown)
      document.body.style.overflow = prevOverflow
      // A retained workspace may now be hidden; never restore its focus ownership.
      const target = prevFocusRef.current
      if (target?.isConnected && !target.closest('[hidden], [inert], [aria-hidden="true"]')) target.focus()
    }
  }, [open, onClose])

  if (!open) return null

  // Portal to <body>: the route transition wrapper and sticky task header create stacking
  // contexts that otherwise paint over a fixed sheet's header.
  return createPortal(
    <>
      {/* 遮罩层 */}
      <div
        className="m3-sheet-scrim fixed inset-0 z-40"
        aria-hidden
        onClick={onClose}
      />

      {/* 抽屉面板 */}
      <aside
        id={id}
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={cn(
          'm3-side-sheet fixed right-0 top-0 z-50 h-full w-full sm:w-96 lg:max-w-md',
          'flex min-w-0 flex-col',
          WIDTH_CLASS[width],
          className,
        )}
      >
        {/* 头部 */}
        <div className="m3-side-sheet-head flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <h3 className="m3-side-sheet-title truncate">
              {title}
            </h3>
            {technical && (
              <span className="m3-badge flex-shrink-0">
                技术详情
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="m3-btn m3-btn--icon flex-shrink-0"
            aria-label="关闭"
          >
            <X aria-hidden="true" />
          </button>
        </div>

        {/* 内容区 */}
        <div className="m3-side-sheet-body min-h-0 flex-1 overflow-y-auto text-sm break-words">
          {children}
        </div>
      </aside>
    </>,
    document.body,
  )
}
