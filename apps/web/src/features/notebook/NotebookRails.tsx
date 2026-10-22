import { NotebookPen, PanelLeftOpen, PanelRightOpen, Plus, StickyNote } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

import { useCreateNote, useNotebookRunBlocked, useStartStudio } from '@/api/notebooks'
import { BrandLoader } from '@/components/ui/loading'
import { cn } from '@/lib/utils'
import type { NotebookNote, NotebookSource, StudioKind } from '@/types/notebook'

import { SourceKindIcon } from './sourceIcons'
import { STUDIO_BY_KIND, STUDIO_KINDS, STUDIO_LABEL } from './studioKinds'

type TipSide = 'right' | 'left'

/**
 * One icon button in a collapsed side rail (NotebookLM style). The tooltip is portaled with fixed
 * positioning so the rail can scroll without clipping it; it opens beside the rail, never over the chat text.
 */
function RailButton({
  label,
  tip,
  side,
  onClick,
  disabled,
  className,
  children,
  pressed,
}: {
  label: string
  tip?: string
  side: TipSide
  onClick: () => void
  disabled?: boolean
  className?: string
  children: ReactNode
  pressed?: boolean
}) {
  const ref = useRef<HTMLButtonElement>(null)
  const [at, setAt] = useState<{ x: number; y: number } | null>(null)
  const timer = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(timer.current), [])
  const show = (delay: number) => {
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => {
      const rect = ref.current?.getBoundingClientRect()
      if (rect) setAt({ x: side === 'right' ? rect.right + 10 : rect.left - 10, y: rect.top + rect.height / 2 })
    }, delay)
  }
  const hide = () => {
    window.clearTimeout(timer.current)
    setAt(null)
  }
  return (
    <>
      <button
        ref={ref}
        type="button"
        className={cn('mo-rail-btn', className)}
        aria-label={label}
        aria-pressed={pressed}
        aria-disabled={disabled || undefined}
        onClick={() => {
          hide()
          if (!disabled) onClick()
        }}
        onPointerEnter={() => show(250)}
        onPointerLeave={hide}
        onFocus={(event) => { if (event.currentTarget.matches(':focus-visible')) show(0) }}
        onBlur={hide}
      >
        {children}
      </button>
      {at && typeof document !== 'undefined'
        ? createPortal(
            <span role="tooltip" className="mo-rail-tip" data-side={side} style={{ top: at.y, left: at.x }}>
              {tip ?? label}
            </span>,
            document.body,
          )
        : null}
    </>
  )
}

export function SourcesRail({
  sources,
  onExpand,
  onAdd,
  onOpenSource,
}: {
  sources: NotebookSource[]
  onExpand: () => void
  onAdd: () => void
  onOpenSource: (source: NotebookSource) => void
}) {
  const enabled = sources.filter((source) => source.enabled).length
  return (
    <nav className="mo-nb-rail" aria-label="来源（已收起）" data-side="left">
      <RailButton label="展开来源栏" tip={`展开来源 · 已选 ${enabled}/${sources.length}`} side="right" onClick={onExpand}>
        <PanelLeftOpen aria-hidden="true" />
      </RailButton>
      <RailButton label="添加来源" side="right" onClick={onAdd}>
        <Plus aria-hidden="true" />
      </RailButton>
      {sources.length ? <span className="mo-rail-sep" aria-hidden="true" /> : null}
      <div className="mo-rail-scroll">
        {sources.map((source) => (
          <RailButton
            key={source.id}
            label={`${source.title}（${source.enabled ? '已勾选' : '未勾选'}）`}
            tip={source.enabled ? source.title : `${source.title} · 未勾选`}
            side="right"
            className={cn('mo-rail-source', `kind-${source.kind}`, !source.enabled && 'is-off', source.status === 'failed' && 'is-failed')}
            onClick={() => onOpenSource(source)}
          >
            <SourceKindIcon kind={source.kind} />
            {source.enabled ? <span className="mo-rail-check" aria-hidden="true" /> : null}
          </RailButton>
        ))}
      </div>
    </nav>
  )
}

export function StudioRail({
  notebookId,
  notes,
  enabledSources,
  onExpand,
  onOpenNote,
}: {
  notebookId: string
  notes: NotebookNote[]
  enabledSources: number
  onExpand: () => void
  onOpenNote: (noteId: string) => void
}) {
  const start = useStartStudio()
  const runBlocked = useNotebookRunBlocked(notebookId)
  const createNote = useCreateNote()
  const generating = new Set(notes.filter((note) => note.status === 'generating' && note.kind).map((note) => note.kind as string))
  const noSources = enabledSources === 0
  const run = (kind: StudioKind) => {
    if (runBlocked) return
    start.mutate({ notebookId, kind })
  }
  return (
    <nav className="mo-nb-rail" aria-label="Studio（已收起）" data-side="right">
      <RailButton label="展开 Studio" side="left" onClick={onExpand}>
        <PanelRightOpen aria-hidden="true" />
      </RailButton>
      <div className="mo-rail-scroll">
        {STUDIO_KINDS.map((item) => {
          const active = generating.has(item.kind) || (start.isPending && start.variables?.kind === item.kind)
          return (
            <RailButton
              key={item.kind}
              label={`生成${item.label}`}
              tip={noSources ? `${item.label} · 先添加来源` : active ? `正在生成${item.label}…` : `${item.label} · ${item.hint}`}
              side="left"
              disabled={noSources || active || runBlocked}
              className={cn('mo-rail-tool', `tone-${item.tone}`, active && 'is-generating')}
              onClick={() => run(item.kind)}
            >
              {active ? <BrandLoader size={18} label="正在生成" /> : <item.Icon aria-hidden="true" />}
            </RailButton>
          )
        })}
        {notes.length ? <span className="mo-rail-sep" aria-hidden="true" /> : null}
        {notes.map((note) => {
          const kind = note.kind ? STUDIO_BY_KIND[note.kind] : undefined
          const Icon = kind?.Icon ?? NotebookPen
          const isGenerating = note.status === 'generating'
          const title = isGenerating ? `正在生成${STUDIO_LABEL[note.kind ?? ''] ?? ''}…` : note.title
          return (
            <RailButton
              key={note.id}
              label={`打开 ${title}`}
              tip={note.status === 'failed' ? `${title} · 生成失败` : title}
              side="left"
              className={cn('mo-rail-output', note.origin === 'studio' && kind ? `tone-${kind.tone}` : 'tone-note', note.status === 'failed' && 'is-failed')}
              onClick={() => onOpenNote(note.id)}
            >
              {isGenerating ? <BrandLoader size={16} label="正在生成" /> : <Icon aria-hidden="true" />}
            </RailButton>
          )
        })}
      </div>
      <RailButton
        label="添加笔记"
        side="left"
        className="mo-rail-addnote"
        disabled={createNote.isPending}
        onClick={() =>
          createNote.mutate(
            { notebookId, payload: { title: '新笔记', content: '在这里记录你的理解…', origin: 'manual' } },
            { onSuccess: (note) => onOpenNote(note.id) },
          )
        }
      >
        <StickyNote aria-hidden="true" />
      </RailButton>
    </nav>
  )
}
