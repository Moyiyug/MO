import { ArrowUpRight, Check, ChevronLeft, ChevronRight, Eraser, LayoutGrid, List, MoreHorizontal, RotateCcw, Shuffle, Undo2 } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent } from 'react'

import { useConceptMastery, useRecordMastery, useResetMastery } from '@/api/notebooks'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Button } from '@/components/ui/button'
import { Menu } from '@/components/ui/menu'
import { Segmented } from '@/components/ui/segmented'
import type { GlossaryItem, NotebookNote } from '@/types/notebook'

import { conceptKey, glossaryOf, glossaryReviewRequest, locationRef, shuffled, type Mastery } from './glossary'
import { InlineCode } from './InlineCode'
import { NotebookMarkdown } from './NotebookMarkdown'
import { notebookWriteUnconfirmed } from './notebookWrites'
import { chunkLocation, type ChunkIndex } from './useChunkIndex'

export interface GlossaryViewProps {
  active?: boolean
  note: NotebookNote
  chunks: ChunkIndex
  onOpenRef: (ref: string) => void
  onEvidence?: (evidenceId: string) => void
}

type Mode = 'cards' | 'list'

/** Studio 术语表: flip-style memory cards with mastery tracking, plus a wrapping list view. */
export function GlossaryView({ note, chunks, onOpenRef, onEvidence, active = true }: GlossaryViewProps) {
  const glossary = useMemo(() => glossaryOf(note.content, note.meta?.glossary), [note.content, note.meta?.glossary])
  const [mode, setMode] = useState<Mode>('cards')
  if (active && glossaryReviewRequest.noteId === note.id && mode !== 'cards') setMode('cards')
  const server = useConceptMastery(note.notebook_id, active)
  const record = useRecordMastery()
  const reset = useResetMastery()
  const [readResult, setReadResult] = useState<'idle' | 'unmatched' | 'error'>('idle')
  const [masteryBaseline, setMasteryBaseline] = useState<number | null>(null)
  const [unconfirmedConcepts, setUnconfirmedConcepts] = useState<string[]>([])
  const mastery = useMemo(() => {
    const byKey = new Map((server.data ?? []).map((row) => [row.concept_key, row.status]))
    const out: Record<string, Mastery> = {}
    for (const item of glossary.items) {
      const status = byKey.get(conceptKey(item.term)) === 'mastered' ? 'known' : byKey.has(conceptKey(item.term)) ? 'again' : null
      if (status) out[item.id] = status
    }
    return out
  }, [server.data, glossary.items])
  const failed = reset.isError ? reset : record
  const unknown = failed.isError && notebookWriteUnconfirmed(failed.error)
  const pending = record.isPending || reset.isPending
  const blocked = !active || pending || unknown || !server.data
  const persist = async (item: GlossaryItem, value: Mastery) => {
    const key = conceptKey(item.term)
    if (blocked || unconfirmedConcepts.includes(key)) return false
    setMasteryBaseline(server.data?.find((row) => row.concept_key === key)?.attempts ?? 0)
    setReadResult('idle')
    reset.reset()
    try {
      await record.mutateAsync({ notebookId: note.notebook_id, term: item.term, status: value === 'known' ? 'mastered' : 'review', source: 'flashcard', note_id: note.id })
      return true
    } catch {
      return false
    }
  }
  const resetAll = async () => {
    if (blocked || unconfirmedConcepts.length) return false
    setReadResult('idle')
    record.reset()
    try {
      await reset.mutateAsync({ notebookId: note.notebook_id, terms: glossary.items.map((item) => item.term) })
      return true
    } catch {
      return false
    }
  }
  async function reread() {
    const result = await server.refetch()
    if (result.isError) {
      setReadResult('error')
      return
    }
    const attempted = record.variables
    const row = result.data?.find((item) => attempted && item.concept_key === conceptKey(attempted.term))
    const resetTerms = reset.variables?.terms.map(conceptKey) ?? []
    const matched = reset.isError ? !result.data?.some((item) => resetTerms.includes(item.concept_key))
      : row && masteryBaseline != null && row.attempts > masteryBaseline && row.status === attempted?.status &&
        row.last_source === 'flashcard' && row.last_note_id === note.id
    if (matched) {
      failed.reset()
      setReadResult('idle')
    } else {
      setReadResult('unmatched')
    }
  }
  const known = glossary.items.filter((item) => mastery[item.id] === 'known').length
  const again = glossary.items.filter((item) => mastery[item.id] === 'again').length

  if (!glossary.items.length) {
    return <NotebookMarkdown content={note.content} evidenceIds={note.evidence_ids} chunks={chunks} onSourceRef={onOpenRef} onEvidence={onEvidence} className="mo-note-body" />
  }
  return (
    <div className="mo-gloss">
      {glossary.intro ? (
        <NotebookMarkdown content={glossary.intro} evidenceIds={note.evidence_ids} chunks={chunks} onSourceRef={onOpenRef} onEvidence={onEvidence} className="mo-note-body mo-gloss-intro" />
      ) : null}
      <div className="mo-gloss-bar">
        <Segmented
          ariaLabel="术语表视图"
          size="sm"
          disabled={pending}
          value={mode}
          onChange={setMode}
          options={[
            { value: 'cards', label: '卡片', icon: <LayoutGrid aria-hidden="true" /> },
            { value: 'list', label: '列表', icon: <List aria-hidden="true" /> },
          ]}
        />
        {server.data ? <p className="mo-gloss-tally" aria-label="掌握情况">
          <span className="is-known">记住 {known}</span>
          <span className="is-again">再看看 {again}</span>
          <span>未标 {glossary.items.length - known - again}</span>
        </p> : null}
      </div>
      {server.isLoading ? <ActionFeedback state="loading" title="正在读取掌握记录" /> : null}
      {server.isError && !unknown ? (
        <ActionFeedback state={server.data ? 'stale' : 'read-error'} description="掌握记录读取失败。"
          action={<Button variant="outline" onClick={() => void server.refetch()}>重新读取</Button>} />
      ) : null}
      {pending ? <ActionFeedback state="pending" description="正在保存掌握记录。" /> : null}
      {unconfirmedConcepts.length ? <ActionFeedback state="unknown" title="部分掌握记录仍无法确认" description="已读取当前掌握记录。可以继续复习，待核对概念的标记暂时停用。" /> : null}
      {failed.isError ? (
        <ActionFeedback state={unknown ? 'unknown' : 'submit-error'}
          title={unknown ? '掌握记录待核对' : reset.isError ? '未能重置掌握记录' : '掌握记录未保存'}
          description={readResult === 'error' ? '读取掌握记录失败。'
            : readResult === 'unmatched' ? '已读取当前掌握记录，仍无法确认这次提交。'
              : reset.isError ? '已记录的掌握情况仍可查看。' : '可以重新标记当前卡片。'}
          action={unknown ? <div className="flex flex-wrap gap-2">
            <Button variant="outline" disabled={server.isFetching} onClick={() => void reread()}>核对掌握记录</Button>
            {readResult === 'unmatched' ? <Button variant="outline" disabled={server.isFetching} onClick={() => {
              const terms = reset.isError ? reset.variables?.terms : record.variables ? [record.variables.term] : []
              setUnconfirmedConcepts((previous) => [...previous, ...(terms ?? []).map(conceptKey)])
              failed.reset()
            }}>按已读状态继续</Button> : null}
          </div> : undefined}
        />
      ) : null}
      {mode === 'cards' ? (
        <FlashDeck key={JSON.stringify(glossary.items)} active={active} noteId={note.id} items={glossary.items} mastery={mastery} masteryAvailable={Boolean(server.data)} blocked={blocked}
          unconfirmedConcepts={unconfirmedConcepts} pending={pending} onMark={persist} onReset={resetAll} chunks={chunks} onOpenRef={onOpenRef} />
      ) : (
        <GlossaryList items={glossary.items} mastery={mastery} chunks={chunks} onOpenRef={onOpenRef} />
      )}
      {glossary.rest ? (
        mode === 'cards' ? (
          <details className="mo-gloss-rest">
            <summary>概念之间的关系</summary>
            <NotebookMarkdown content={glossary.rest} evidenceIds={note.evidence_ids} chunks={chunks} onSourceRef={onOpenRef} onEvidence={onEvidence} className="mo-note-body" />
          </details>
        ) : (
          <NotebookMarkdown content={glossary.rest} evidenceIds={note.evidence_ids} chunks={chunks} onSourceRef={onOpenRef} onEvidence={onEvidence} className="mo-note-body" />
        )
      ) : null}
    </div>
  )
}

function FlashDeck({
  active,
  items,
  mastery,
  masteryAvailable,
  blocked,
  unconfirmedConcepts,
  pending,
  onMark,
  onReset,
  chunks,
  onOpenRef,
  noteId,
}: {
  active: boolean
  noteId: string
  items: GlossaryItem[]
  mastery: Record<string, Mastery>
  masteryAvailable: boolean
  blocked: boolean
  unconfirmedConcepts: string[]
  pending: boolean
  onMark: (item: GlossaryItem, value: Mastery) => Promise<boolean>
  onReset: () => Promise<boolean>
  chunks: ChunkIndex
  onOpenRef: (ref: string) => void
}) {
  const [order, setOrder] = useState<string[]>(() => items.map((item) => item.id))
  const [isShuffled, setShuffled] = useState(false)
  // Review mode freezes the unmastered set when it starts, so marking a card 记住了 does not reshuffle the deck under you.
  const [review, setReview] = useState<string[] | null>(null)
  const [index, setIndex] = useState(0)
  const [flipped, setFlipped] = useState(false)
  const [direction, setDirection] = useState<'next' | 'prev'>('next')
  const deckRef = useRef<HTMLDivElement>(null)
  const autoReview = useRef(glossaryReviewRequest.noteId === noteId)
  const byId = useMemo(() => Object.fromEntries(items.map((item) => [item.id, item])), [items])
  const deck = (review ?? order).map((id) => byId[id]).filter(Boolean)
  const unmastered = items.filter((item) => mastery[item.id] !== 'known')
  const again = items.filter((item) => mastery[item.id] === 'again')
  const done = index >= deck.length
  const card = done ? null : deck[index]
  const markBlocked = blocked || Boolean(card && unconfirmedConcepts.includes(conceptKey(card.term)))

  useEffect(() => {
    if (active && !deckRef.current?.closest('[hidden], [inert]')) deckRef.current?.focus({ preventScroll: true })
  }, [active])
  // Arriving from the guided-learning summary: start on the 再看看 cards once mastery has loaded.
  const againIds = again.map((item) => item.id).join(',')
  useEffect(() => {
    if (!active) return
    if (glossaryReviewRequest.noteId === noteId) {
      autoReview.current = true
      glossaryReviewRequest.noteId = null
    }
    if (!autoReview.current || !againIds || pending) return
    autoReview.current = false
    setReview(againIds.split(','))
    setIndex(0)
    setFlipped(false)
  }, [againIds, pending, active, noteId])

  const go = (next: number) => {
    // Keep keys (Space / ← →) on the deck after clicking a button, so Space never re-presses 记住了.
    if (!deckRef.current?.closest('[hidden], [inert]')) deckRef.current?.focus({ preventScroll: true })
    const clamped = Math.max(0, Math.min(deck.length, next))
    if (clamped === index) return
    setDirection(clamped > index ? 'next' : 'prev')
    setFlipped(false)
    setIndex(clamped)
  }
  const mark = async (value: Mastery) => {
    if (!card) return
    if (await onMark(card, value)) go(index + 1)
  }
  const startReview = (pool: GlossaryItem[]) => {
    const ids = (isShuffled ? shuffled(pool) : pool).map((item) => item.id)
    setReview(ids.length ? ids : null)
    setIndex(0)
    setFlipped(false)
  }
  const restart = () => {
    setReview(null)
    setIndex(0)
    setFlipped(false)
  }
  const toggleShuffle = () => {
    const next = !isShuffled
    setShuffled(next)
    setOrder(next ? shuffled(items).map((item) => item.id) : items.map((item) => item.id))
    if (review) setReview(next ? shuffled(review) : items.map((item) => item.id).filter((id) => review.includes(id)))
    setIndex(0)
    setFlipped(false)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement
    const onControl = target !== event.currentTarget && target.closest('button, a, input, summary')
    if (pending && ['ArrowLeft', 'ArrowRight'].includes(event.key)) {
      event.preventDefault()
    } else if (event.key === 'ArrowRight') {
      event.preventDefault()
      go(index + 1)
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault()
      go(index - 1)
    } else if ((event.key === ' ' || event.key === 'Enter') && !onControl && card) {
      event.preventDefault()
      setFlipped((value) => !value)
    }
  }

  return (
    <div ref={deckRef} className="mo-flash-deck" tabIndex={0} onKeyDown={onKeyDown} aria-label="术语记忆卡片：空格翻面，左右方向键翻页">
      <div className="mo-flash-top">
        <span className="mo-flash-count" aria-live="polite">
          {review ? <em>复习模式</em> : null}
          <b>{done ? deck.length : index + 1}</b> / {deck.length}
        </span>
        {/* AUDIT D3: 洗牌 / 只看再看看 / 重置 live in one ⋯ menu */}
        {active ? <Menu
          label="卡片操作"
          className="mo-flash-menu"
          items={[
            { key: 'shuffle', label: '洗牌', icon: <Shuffle aria-hidden="true" />, checked: isShuffled, title: '打乱顺序', disabled: pending, onSelect: toggleShuffle },
            review
              ? { key: 'all', label: '全部卡片', icon: <Undo2 aria-hidden="true" />, disabled: pending, onSelect: restart }
              : { key: 'again', label: `只看再看看${again.length ? `（${again.length}）` : ''}`, icon: <RotateCcw aria-hidden="true" />, disabled: pending || again.length === 0, title: '只翻标了「再看看」的卡片', onSelect: () => startReview(again) },
            {
              key: 'reset',
              label: '重置掌握记录',
              icon: <Eraser aria-hidden="true" />,
              danger: true,
              separatorBefore: true,
              disabled: blocked || unconfirmedConcepts.length > 0 || Object.keys(mastery).length === 0,
              confirm: { text: '清除这份术语卡片的掌握记录？', confirmLabel: '重置' },
              onSelect: () => { void onReset().then((saved) => { if (saved) restart() }) },
            },
          ]}
          trigger={(props) => (
            <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label="卡片操作" {...props}>
              <MoreHorizontal aria-hidden="true" />
            </button>
          )}
        /> : null}
      </div>
      <ol className="mo-flash-ticks" aria-label="卡片进度">
        {deck.map((item, i) => (
          <li key={item.id}>
            <button
              type="button"
              aria-label={`第 ${i + 1} 张${mastery[item.id] === 'known' ? '（记住了）' : mastery[item.id] === 'again' ? '（再看看）' : ''}`}
              aria-current={i === index ? 'step' : undefined}
              className={`${mastery[item.id] ? `is-${mastery[item.id]}` : ''}`}
              disabled={pending}
              onClick={() => go(i)}
            />
          </li>
        ))}
      </ol>

      {card ? (
        <FlashCard
          key={card.id}
          item={card}
          number={items.indexOf(card) + 1}
          flipped={flipped}
          direction={direction}
          status={mastery[card.id]}
          onFlip={() => setFlipped((value) => !value)}
          chunks={chunks}
          onOpenRef={onOpenRef}
        />
      ) : (
        <div className="mo-flash-done" role="status">
          <p className="mo-flash-done-title">这一轮看完了</p>
          {masteryAvailable ? (
            <p>
              记住 <b className="text-m3-on-ok">{deck.filter((item) => mastery[item.id] === 'known').length}</b> 张 ·
              再看看 <b className="text-m3-on-warn">{deck.filter((item) => mastery[item.id] === 'again').length}</b> 张
            </p>
          ) : null}
          <div className="flex flex-wrap justify-center gap-2">
            <button type="button" className="ui-btn ui-btn--secondary" disabled={pending} onClick={restart}>从头再来</button>
            {masteryAvailable && unmastered.length ? <button type="button" className="ui-btn ui-btn--primary" disabled={pending} onClick={() => startReview(unmastered)}>复习未记住（{unmastered.length}）</button> : null}
          </div>
        </div>
      )}

      <div className="mo-flash-nav">
        <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon-md" aria-label="上一张" disabled={pending || index === 0} onClick={() => go(index - 1)}>
          <ChevronLeft aria-hidden="true" />
        </button>
        <button type="button" className="ui-btn ui-btn--secondary mo-flash-again" disabled={!card || markBlocked} aria-pressed={card ? mastery[card.id] === 'again' : false} onClick={() => void mark('again')}>
          <RotateCcw aria-hidden="true" />再看看
        </button>
        <button type="button" className="ui-btn ui-btn--primary mo-flash-known" disabled={!card || markBlocked} aria-pressed={card ? mastery[card.id] === 'known' : false} onClick={() => void mark('known')}>
          <Check aria-hidden="true" />记住了
        </button>
        <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon-md" aria-label="下一张" disabled={pending || done} onClick={() => go(index + 1)}>
          <ChevronRight aria-hidden="true" />
        </button>
      </div>
      <p className="mo-flash-hint">空格翻面 · ← → 翻页</p>
    </div>
  )
}

function FlashCard({
  item,
  number,
  flipped,
  direction,
  status,
  onFlip,
  chunks,
  onOpenRef,
}: {
  item: GlossaryItem
  number: number
  flipped: boolean
  direction: 'next' | 'prev'
  status: Mastery | undefined
  onFlip: () => void
  chunks: ChunkIndex
  onOpenRef: (ref: string) => void
}) {
  const onClick = (event: MouseEvent<HTMLDivElement>) => {
    if ((event.target as HTMLElement).closest('button, a')) return
    onFlip()
  }
  return (
    <div className={`mo-flash-stage from-${direction}`}>
      <div className={`mo-flash ${flipped ? 'is-flipped' : ''} ${status ? `is-${status}` : ''}`} onClick={onClick} data-testid="flashcard">
        <section className="mo-flash-face mo-flash-front" hidden={flipped} aria-label="正面">
          <header>
            {item.category ? <em className="mo-flash-tag">{item.category}</em> : <span />}
            <span className="mo-flash-no">No.{String(number).padStart(2, '0')}</span>
          </header>
          <div>
            <p className="mo-flash-term"><InlineCode text={item.term} /></p>
            <p className="mo-flash-prompt">先回想：它在这个仓库里做什么、在哪个文件？</p>
          </div>
          <footer>
            {status ? <span className={`mo-flash-status is-${status}`}>{status === 'known' ? '记住了' : '再看看'}</span> : null}
          </footer>
        </section>
        <section className="mo-flash-face mo-flash-back" hidden={!flipped} aria-label="背面">
          <header>
            <span className="mo-flash-back-term"><InlineCode text={item.term} /></span>
            {item.category ? <em className="mo-flash-tag">{item.category}</em> : null}
          </header>
          <p className="mo-flash-explain"><InlineCode text={item.explanation} /></p>
          {item.location ? <LocationLine item={item} chunks={chunks} onOpenRef={onOpenRef} tabbable={flipped} /> : null}
          {item.refs.length ? <RefChips refs={item.refs} chunks={chunks} onOpenRef={onOpenRef} tabbable={flipped} /> : null}
        </section>
      </div>
      <button type="button" className="ui-btn ui-btn--ghost mo-flash-flip" aria-pressed={flipped} onClick={onFlip}>
        {flipped ? '返回卡片正面' : '翻面看解释'}
      </button>
    </div>
  )
}

function LocationLine({ item, chunks, onOpenRef, tabbable = true }: { item: GlossaryItem; chunks: ChunkIndex; onOpenRef: (ref: string) => void; tabbable?: boolean }) {
  const ref = locationRef(item, chunks)
  const where = ref ? chunkLocation(chunks.byRef[ref]?.meta) : null
  return (
    <div className="mo-gloss-loc">
      <p><InlineCode text={item.location} /></p>
      {ref ? (
        <button type="button" className="mo-gloss-open" tabIndex={tabbable ? 0 : -1} onClick={() => onOpenRef(ref)} title="在左栏打开并定位到这些行">
          <span>{where ?? ref}</span>
          <ArrowUpRight aria-hidden="true" />
        </button>
      ) : null}
    </div>
  )
}

function RefChips({ refs, chunks, onOpenRef, tabbable = true }: { refs: string[]; chunks: ChunkIndex; onOpenRef: (ref: string) => void; tabbable?: boolean }) {
  return (
    <p className="mo-gloss-refs">
      {refs.map((ref) => {
        const chunk = chunks.byRef[ref]
        const where = chunkLocation(chunk?.meta)
        return (
          <button
            key={ref}
            type="button"
            className="mo-callgraph-ref"
            tabIndex={tabbable ? 0 : -1}
            title={chunk ? `${ref} · ${chunk.sourceTitle}${where ? ` · ${where}` : ''}` : ref}
            onClick={() => onOpenRef(ref)}
          >
            {ref}
          </button>
        )
      })}
    </p>
  )
}

function GlossaryList({ items, mastery, chunks, onOpenRef }: { items: GlossaryItem[]; mastery: Record<string, Mastery>; chunks: ChunkIndex; onOpenRef: (ref: string) => void }) {
  return (
    <ol className="mo-gloss-list">
      {items.map((item, i) => (
        <li key={item.id} className={mastery[item.id] ? `is-${mastery[item.id]}` : ''}>
          <p className="mo-gloss-head">
            <span className="mo-flash-no">{String(i + 1).padStart(2, '0')}</span>
            <span className="mo-gloss-term"><InlineCode text={item.term} /></span>
            {item.category ? <em className="mo-flash-tag">{item.category}</em> : null}
            {mastery[item.id] ? <span className="mo-flash-status">{mastery[item.id] === 'known' ? '记住了' : '再看看'}</span> : null}
          </p>
          <p className="mo-gloss-explain"><InlineCode text={item.explanation} /></p>
          {item.location ? <LocationLine item={item} chunks={chunks} onOpenRef={onOpenRef} /> : item.refs.length ? <RefChips refs={item.refs} chunks={chunks} onOpenRef={onOpenRef} /> : null}
        </li>
      ))}
    </ol>
  )
}
