import { ArrowLeft, Code2, MessageSquareText } from 'lucide-react'
import { useLayoutEffect, useMemo, useRef, useState } from 'react'

import { useNotebookSource, useRepoTree, useSourceFile } from '@/api/notebooks'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { QueryState } from '@/components/common/QueryState'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/loading'
import { Segmented } from '@/components/ui/segmented'
import { useAgentUiStore, type SourcePreviewTarget } from '@/stores/agentUiStore'
import type { NotebookSourceChunk } from '@/types/notebook'

import { SOURCE_KIND_LABEL } from './notebookText'
import { SourceKindIcon } from './sourceIcons'
import { RepoTreeView } from './RepoTreeView'
import { chunkLocation, type ChunkIndex } from './useChunkIndex'

const WINDOW = 140

export interface SourceReaderProps {
  notebookId: string
  target: SourcePreviewTarget
  chunks: ChunkIndex
  onAsk: (question: string) => void
  returnToOrigin?: { label: string; onReturn: () => void }
}

/** NotebookLM-style in-place reading view: source guide + excerpts, or the cited file with highlighted lines. */
export function SourceReader({ notebookId, target, onAsk, returnToOrigin }: SourceReaderProps) {
  const back = useRef<HTMLButtonElement>(null)
  const returnLabel = returnToOrigin?.label
  useLayoutEffect(() => {
    if (returnLabel) back.current?.focus({ preventScroll: true })
  }, [returnLabel, target])
  const close = useAgentUiStore((state) => state.closeSourcePreview)
  const detail = useNotebookSource(notebookId, target.sourceId)
  const isRepo = detail.data?.kind === 'repo'
  const tree = useRepoTree(notebookId, target.sourceId, isRepo)
  const highlighted = detail.data?.chunks.find((chunk) => chunk.ref === target.highlightRef) ?? null
  const codePath = isRepo && highlighted?.meta?.path && highlighted.meta.section !== 'readme' ? highlighted.meta.path : undefined
  const modeKey = `${target.sourceId}:${target.highlightRef ?? ''}:${codePath ?? ''}`
  const [picked, setPicked] = useState<{ key: string; mode: 'file' | 'excerpts' } | null>(null)
  const mode: 'file' | 'excerpts' = picked?.key === modeKey ? picked.mode : codePath ? 'file' : 'excerpts'
  const setMode = (next: 'file' | 'excerpts') => setPicked({ key: modeKey, mode: next })
  const node = useMemo(
    () => tree.data?.nodes.find((item) => (target.highlightRef ? item.refs.includes(target.highlightRef) : false)) ?? null,
    [tree.data, target.highlightRef],
  )

  return (
    <section aria-label="来源阅读" className="mo-nb-col mo-nb-sources mo-nb-reader">
      <header className="mo-nb-col-head">
        <button
          ref={back}
          type="button"
          className={returnToOrigin ? 'ui-btn ui-btn--ghost shrink-0' : 'ui-btn ui-btn--ghost ui-btn--icon'}
          aria-label={returnToOrigin?.label ?? '返回来源列表'}
          onClick={returnToOrigin?.onReturn ?? close}
        >
          <ArrowLeft aria-hidden="true" />
          {returnToOrigin?.label}
        </button>
        <h2 className="[overflow-wrap:anywhere]" title={detail.data?.title}>{detail.data?.title ?? '来源'}</h2>
      </header>
      <div className="mo-nb-col-body m3-source-reader" tabIndex={0}>
        <QueryState isLoading={detail.isLoading} isError={detail.isError} hasData={Boolean(detail.data)} error={detail.error}
          onRetry={() => void detail.refetch()} loadingTitle="正在打开来源" loadingSkeleton={<Skeleton shape="doc" />}>
          {detail.data ? (<>
            {target.highlightRef && !highlighted ? <p className="m3-source-citation-unavailable" role="status">暂时无法定位引用 {target.highlightRef}。</p> : null}
            <div className="mo-nb-guide-card">
              <p className="mo-nb-guide-kicker">
                <SourceKindIcon kind={detail.data.kind} className="size-3.5" />
                {detail.data.ref} · {SOURCE_KIND_LABEL[detail.data.kind]}
                {isRepo ? (detail.data.origin === 'github' ? ' · GitHub 读取' : ' · 复用 MO 分析') : ''}
              </p>
              {node && node.kind === 'file' ? (
                <dl className="mo-nb-file-guide">
                  <div><dt>文件</dt><dd><code>{node.path}</code>{node.is_entry ? <span className="mo-nb-tag">入口</span> : null}</dd></div>
                  {node.role ? <div><dt>职责</dt><dd>{node.role}</dd></div> : null}
                  {node.symbols.length ? <div><dt>关键函数</dt><dd>{node.symbols.map((s) => <code key={s}>{s}</code>)}</dd></div> : null}
                  {node.callers.length ? <div><dt>被谁调用</dt><dd>{node.callers.map((s) => <code key={s}>{s}</code>)}</dd></div> : null}
                  {node.callees.length ? <div><dt>接着调用</dt><dd>{node.callees.map((s) => <code key={s}>{s}</code>)}</dd></div> : null}
                </dl>
              ) : detail.data.summary ? (
                <p className="mo-nb-guide-summary">{detail.data.summary}</p>
              ) : null}
              {node?.symbols.length ? (
                <div className="mo-nb-topics" aria-label="关键函数">
                  {node.symbols.slice(0, 6).map((symbol) => (
                    <button key={symbol} type="button" onClick={() => onAsk(`讲讲 \`${symbol}\`（${node.path}）做了什么、为什么这样写？`)}>
                      <MessageSquareText className="size-3" aria-hidden="true" />
                      {symbol.split('.').pop()}
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
            {isRepo && !target.highlightRef ? (
              <details className="mo-nb-reader-select">
                <summary>选择对话使用的文件</summary>
                <RepoTreeView notebookId={notebookId} source={detail.data} />
              </details>
            ) : null}
            {codePath ? (
              <Segmented ariaLabel="来源内容" size="sm" value={mode} onChange={setMode}
                options={[{ value: 'file', label: <><Code2 aria-hidden="true" />源文件</> }, { value: 'excerpts', label: '片段' }]} />
            ) : null}
            {mode === 'file' && codePath && highlighted ? (
              <FileView key={modeKey} notebookId={notebookId} sourceId={target.sourceId} path={codePath} chunk={highlighted} />
            ) : (
              <ExcerptList chunks={detail.data.chunks} highlightRef={target.highlightRef ?? null} code={isRepo} />
            )}
          </>) : null}
        </QueryState>
      </div>
    </section>
  )
}

function centerInReader(target: HTMLElement | null) {
  const reader = target?.closest<HTMLElement>('.mo-nb-col-body')
  if (!reader || !target) return
  const targetBox = target.getBoundingClientRect()
  const readerBox = reader.getBoundingClientRect()
  reader.scrollTop += targetBox.top - readerBox.top - Math.max(0, (reader.clientHeight - targetBox.height) / 2)
}

function ExcerptList({ chunks, highlightRef, code = false }: { chunks: NotebookSourceChunk[]; highlightRef: string | null; code?: boolean }) {
  const active = useRef<HTMLLIElement>(null)
  useLayoutEffect(() => {
    centerInReader(active.current)
  }, [chunks, highlightRef])
  return (
    <ol className="mo-nb-excerpts">
      {chunks.map((chunk) => {
        const location = chunkLocation(chunk.meta)
        const on = chunk.ref === highlightRef
        return (
          <li key={chunk.id} ref={on ? active : undefined} className={on ? 'is-hl' : undefined} aria-current={on ? 'true' : undefined} id={`chunk-${chunk.ref}`}>
            <p className="mo-nb-excerpt-head">
              <b>{chunk.ref}</b>
              {location ? <code>{location}</code> : null}
            </p>
            <div className={code ? 'mo-nb-excerpt-text is-code' : 'mo-nb-excerpt-text'}>{chunk.text}</div>
          </li>
        )
      })}
    </ol>
  )
}

function FileView({ notebookId, sourceId, path, chunk }: { notebookId: string; sourceId: string; path: string; chunk: NotebookSourceChunk }) {
  const file = useSourceFile(notebookId, sourceId, path)
  const [full, setFull] = useState(false)
  const [wrap, setWrap] = useState(false)
  const first = useRef<HTMLDivElement>(null)
  const start = Number(chunk.meta?.start_line ?? 0)
  const end = Number(chunk.meta?.end_line ?? start)
  useLayoutEffect(() => {
    centerInReader(first.current)
  }, [file.data, start])
  if (file.isLoading) return <p className="mo-nb-muted px-4 py-4" role="status">正在读取 {path}…</p>
  if (!file.data) {
    return <>
      <ActionFeedback state="read-error" title="无法打开源文件" description="仍可阅读引用片段。"
        action={<Button type="button" variant="outline" size="sm" onClick={() => void file.refetch()}>重试</Button>} />
      <ExcerptList chunks={[chunk]} highlightRef={chunk.ref} code />
    </>
  }
  const rows = file.data.text.split('\n')
  const base = file.data.start_line
  const lo = full ? 0 : Math.max(0, start - base - WINDOW / 2)
  const hi = full ? rows.length : Math.min(rows.length, Math.max(end - base, start - base) + WINDOW / 2)
  return (
    <div className="mo-nb-file" aria-label={`源文件 ${path}`}>
      <p className="mo-nb-file-head">
        <code>{path}</code>
        <span>高亮第 {start}{end !== start ? `-${end}` : ''} 行</span>
        {!file.data.complete ? <em>仅包含已读取的部分</em> : null}
        <Button type="button" size="sm" variant="ghost" aria-pressed={wrap} onClick={() => setWrap(!wrap)}>自动换行</Button>
      </p>
      {lo > 0 ? <button type="button" className="mo-nb-file-more" onClick={() => setFull(true)}>显示前面 {lo} 行</button> : null}
      <div className="mo-nb-file-code" data-wrap={wrap || undefined} role="region" aria-label="代码" tabIndex={0}>
        {rows.slice(lo, hi).map((line, offset) => {
          const number = base + lo + offset
          const on = number >= start && number <= end
          return (
            <div key={number} ref={number === start ? first : undefined} className={on ? 'is-hl' : ''} aria-current={number === start ? 'true' : undefined}>
              <span className="mo-nb-ln">{number}</span>
              <code>{line || ' '}</code>
            </div>
          )
        })}
      </div>
      {hi < rows.length ? <button type="button" className="mo-nb-file-more" onClick={() => setFull(true)}>显示后面 {rows.length - hi} 行</button> : null}
      {file.data.truncated ? <p className="mo-nb-muted px-3 py-2 text-xs">文件较大，只显示前 200 KB。</p> : null}
    </div>
  )
}
