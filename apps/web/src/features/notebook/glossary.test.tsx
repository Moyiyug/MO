import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { NotebookNote } from '@/types/notebook'

import { conceptKey, glossaryOf, locationRef, parseGlossaryMarkdown, shuffled } from './glossary'
import { GlossaryView } from './GlossaryView'
import type { ChunkIndex } from './useChunkIndex'

const OLD = `下面 3 张概念卡覆盖 hnswlib [S1.1]。

| 术语 | 一句话解释 | 在代码中的位置 | 出处 |
|---|---|---|---|
| \`ef_\` | 查询期候选表大小；\`size() < ef \\|\\| lowerBound > dist\` 时收候选 | \`hnswlib/hnswalg.h\` 第 241-320 行 \`searchBaseLayerST\` | [S1.9][S1.11] |
| \`M_\` / \`maxM0_\` | 每元素邻居上限 [S1.7] | \`hnswlib/hnswalg.h\` 构造函数 | [S1.7] |
| \`L2Space\` | 按维度选 SIMD 距离函数 | \`hnswlib/space_l2.h:10-40\` | [S1.36] |

## 关系一
\`ef_\` 越大召回越高 [S1.9]。`

const NEW = `覆盖范围。

| 术语 | 类别 | 一句话解释 | 在代码中的位置 | 出处 |
| --- | --- | --- | --- | --- |
| \`addPoint\` | 函数 | 插入一个点 | \`hnswlib/hnswalg.h\` 第 900-1000 行 | [S1.20] |
`

const chunk = (ref: string, path: string, start: number, end: number) => ({
  ref, sourceId: 's1', sourceTitle: 'nmslib/hnswlib', sourceKind: 'repo' as const, text: `// ${ref}`, meta: { path, start_line: start, end_line: end },
})

const chunks: ChunkIndex = {
  byRef: {
    'S1.9': chunk('S1.9', 'hnswlib/hnswalg.h', 160, 240),
    'S1.11': chunk('S1.11', 'hnswlib/hnswalg.h', 241, 320),
    'S1.7': chunk('S1.7', 'hnswlib/hnswalg.h', 81, 160),
    'S1.36': chunk('S1.36', 'hnswlib/space_l2.h', 1, 60),
    'S1.40': chunk('S1.40', 'hnswlib/space_l2.h', 1, 60),
  },
  titleByPrefix: { S1: 'nmslib/hnswlib' },
  sourceIdByPrefix: { S1: 's1' },
}

describe('glossary parsing', () => {
  it('reads old 4-column tables with escaped pipes and keeps intro / relations apart', () => {
    const parsed = parseGlossaryMarkdown(OLD)
    expect(parsed.items).toHaveLength(3)
    expect(parsed.intro).toContain('下面 3 张概念卡')
    expect(parsed.rest).toMatch(/^## 关系一/)
    const [ef, m] = parsed.items
    expect(ef).toMatchObject({ id: 'g1', term: '`ef_`', category: null, refs: ['S1.9', 'S1.11'] })
    expect(ef.explanation).toContain('size() < ef || lowerBound > dist')
    expect(ef.location).toContain('第 241-320 行')
    expect(m.explanation).toBe('每元素邻居上限')
    expect(m.refs).toEqual(['S1.7'])
  })

  it('reads the new 5-column table with a category column', () => {
    const [item] = parseGlossaryMarkdown(NEW).items
    expect(item).toMatchObject({ term: '`addPoint`', category: '函数', explanation: '插入一个点', refs: ['S1.20'] })
  })

  it('prefers structured backend items and falls back to markdown without a table', () => {
    const structured = [{ id: 'g1', term: 'x', explanation: 'y', location: '', refs: [] }]
    expect(glossaryOf(OLD, structured).items).toBe(structured)
    expect(glossaryOf('只有一段话', undefined)).toEqual({ intro: '只有一段话', items: [], rest: '' })
  })

  it('opens the cited chunk whose file and lines match the location', () => {
    const [ef, m, l2] = parseGlossaryMarkdown(OLD).items
    expect(locationRef(ef, chunks)).toBe('S1.11')
    expect(locationRef(m, chunks)).toBe('S1.7')
    expect(locationRef(l2, chunks)).toBe('S1.36')
    expect(locationRef({ ...ef, refs: [] }, chunks)).toBe('S1.11')
    expect(locationRef({ ...ef, refs: [], location: '无' }, chunks)).toBeNull()
  })

  it('normalizes concept keys the same way as the API', () => {
    expect(conceptKey('`addPoint()`')).toBe('addpoint')
    expect(conceptKey(' AddPoint ')).toBe('addpoint')
    expect(conceptKey('`M_` / `maxM0_`')).toBe('m_ / maxm0_')
    expect(conceptKey('M_、maxM0_')).toBe('m_ / maxm0_')
  })

  it('shuffles without losing cards', () => {
    expect(shuffled([1, 2, 3, 4], () => 0).sort()).toEqual([1, 2, 3, 4])
  })
})

describe('glossary flashcards', () => {
  let serverRows: unknown[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const write = init?.method === 'PUT' ? JSON.parse(String(init.body)) : null
    const body = write ? { ...write, concept_key: conceptKey(write.term), attempts: 1, mastered_count: 0, review_count: 0, last_source: 'flashcard', last_note_id: 'n1', last_seen: '2026-10-20T00:00:00Z' } : String(input).endsWith('/mastery') ? serverRows : {}
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    fetchMock.mockClear()
    serverRows = []
  })

  const note = () =>
    ({ id: 'n1', notebook_id: 'nb-1', title: '术语表', content: OLD, origin: 'studio', kind: 'glossary', status: 'ready', evidence_ids: [], meta: {} }) as unknown as NotebookNote

  const renderView = (n: NotebookNote, onOpenRef = vi.fn()) =>
    render(
      <QueryClientProvider client={new QueryClient()}>
        <GlossaryView note={n} chunks={chunks} onOpenRef={onOpenRef} />
      </QueryClientProvider>,
    )

  it('keeps failed marks out of the saved tally', async () => {
    fetchMock.mockImplementationOnce(async () => new Response('[]', { headers: { 'Content-Type': 'application/json' } }))
    fetchMock.mockImplementationOnce(async () => new Response('{}', { status: 503 }))
    renderView(note())
    await userEvent.click(await screen.findByRole('button', { name: '记住了' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('掌握记录')
    expect(screen.getByLabelText('掌握情况')).toHaveTextContent('记住 0')
    expect(screen.queryByText(/掌握情况已保存/)).toBeNull()
  })

  it('does not report counts before the first mastery read', async () => {
    fetchMock.mockImplementationOnce(() => new Promise(() => {}))
    renderView(note())
    expect(await screen.findByText('正在读取掌握记录')).toBeVisible()
    expect(screen.queryByText('记住 0')).toBeNull()
  })

  it('keeps deck completion available without implying mastery counts after a failed initial read', async () => {
    fetchMock.mockImplementationOnce(async () => new Response('{}', { status: 503 }))
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <GlossaryView note={note()} chunks={chunks} onOpenRef={vi.fn()} />
      </QueryClientProvider>,
    )
    await screen.findByRole('alert')
    const user = userEvent.setup()
    const next = screen.getByRole('button', { name: '下一张' })
    for (let step = 0; step < 3; step += 1) await user.click(next)
    const done = screen.getByText('这一轮看完了').parentElement!
    expect(done).not.toHaveTextContent(/记住\s*0/)
    expect(within(done).queryByRole('button', { name: /复习未记住/ })).toBeNull()
  })

  it('keeps the current card when a mastery write is pending', async () => {
    let finish!: () => void
    fetchMock.mockImplementationOnce(async () => new Response('[]', { headers: { 'Content-Type': 'application/json' } }))
    fetchMock.mockImplementationOnce((_input, init) => new Promise((resolve) => {
      finish = () => resolve(new Response(JSON.stringify({
        ...JSON.parse(String(init?.body)), concept_key: 'ef_', attempts: 1,
      }), { headers: { 'Content-Type': 'application/json' } }))
    }))
    renderView(note())
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: '记住了' }))
    await screen.findByText('正在保存掌握记录。')
    screen.getByLabelText(/术语记忆卡片/).focus()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByText('ef_', { selector: '.mo-flash-term code' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: '卡片操作' }))
    expect(screen.getByRole('menuitemradio', { name: '洗牌' })).toBeDisabled()
    await user.keyboard('{Escape}')
    finish()
    await waitFor(() => expect(screen.getByText('M_', { selector: '.mo-flash-term code' })).toBeVisible())
  })

  it('can continue on other cards without retrying an unconfirmed mark', async () => {
    fetchMock.mockImplementationOnce(async () => new Response('[]', { headers: { 'Content-Type': 'application/json' } }))
    fetchMock.mockImplementationOnce(async () => { throw new TypeError('offline') })
    renderView(note())
    await userEvent.click(screen.getByRole('button', { name: '记住了' }))
    await userEvent.click(await screen.findByRole('button', { name: '核对掌握记录' }))
    await userEvent.click(await screen.findByRole('button', { name: '按已读状态继续' }))
    expect(screen.getByRole('button', { name: '记住了' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: '下一张' }))
    expect(screen.getByRole('button', { name: '记住了' })).toBeEnabled()
    expect(fetchMock.mock.calls.filter(([, init]) => init?.method === 'PUT')).toHaveLength(1)
  })

  it('flips with click and space, pages with arrow keys and shows progress', async () => {
    renderView(note())
    const card = screen.getByTestId('flashcard')
    expect(screen.getByText('ef_', { selector: '.mo-flash-term code' })).toBeInTheDocument()
    expect(card).not.toHaveClass('is-flipped')
    await userEvent.click(card)
    expect(card).toHaveClass('is-flipped')
    await userEvent.keyboard(' ')
    expect(screen.getByTestId('flashcard')).not.toHaveClass('is-flipped')
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByText('M_', { selector: '.mo-flash-term code' })).toBeInTheDocument()
    expect(screen.getByText('2').closest('.mo-flash-count')).toHaveTextContent('2 / 3')
    await userEvent.keyboard('{ArrowLeft}')
    expect(screen.getByText('ef_', { selector: '.mo-flash-term code' })).toBeInTheDocument()
  })

  it('opens the source lines from the back of the card', async () => {
    const onOpenRef = vi.fn()
    renderView(note(), onOpenRef)
    await userEvent.click(screen.getByTestId('flashcard'))
    await userEvent.click(screen.getByRole('button', { name: /hnswlib\/hnswalg\.h:241-320/ }))
    expect(onOpenRef).toHaveBeenCalledWith('S1.11')
    expect(screen.getByTestId('flashcard')).toHaveClass('is-flipped')
  })

  it('marks mastery, saves it on the note and reviews only unmastered cards', async () => {
    renderView(note())
    await userEvent.click(screen.getByRole('button', { name: '记住了' }))
    expect(fetchMock).toHaveBeenCalled()
    const [url, init] = fetchMock.mock.calls.find(([, i]) => (i as RequestInit | undefined)?.method === 'PUT') as unknown as [string, RequestInit]
    expect(String(url)).toContain('/api/notebooks/nb-1/mastery')
    expect(JSON.parse(String(init.body))).toEqual({ term: '`ef_`', status: 'mastered', source: 'flashcard', note_id: 'n1' })
    await userEvent.click(screen.getByRole('button', { name: '再看看' }))
    await waitFor(() => expect(screen.getByLabelText('掌握情况')).toHaveTextContent('记住 1再看看 1未标 1'))
    await userEvent.click(screen.getByRole('button', { name: '卡片操作' }))
    await userEvent.click(screen.getByRole('menuitem', { name: /只看再看看（1）/ }))
    expect(screen.getByText('复习模式')).toBeInTheDocument()
    expect(screen.getByText('M_', { selector: '.mo-flash-term code' })).toBeInTheDocument()
    expect(within(screen.getByLabelText('卡片进度')).getAllByRole('button')).toHaveLength(1)
  })

  it('restores saved mastery and lists every term without a table', async () => {
    serverRows = [{ concept_key: 'm_ / maxm0_', term: 'M_/maxM0_', status: 'review', attempts: 1, mastered_count: 0, review_count: 1, last_source: 'quiz', last_note_id: null, last_seen: '2026-10-20T00:00:00Z' }]
    renderView(note())
    expect(await screen.findByText('再看看 1')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('radio', { name: '列表' }))
    expect(document.querySelector('table')).toBeNull()
    const rows = document.querySelectorAll('.mo-gloss-list > li')
    expect(rows).toHaveLength(3)
    expect(rows[1]).toHaveClass('is-again')
    expect(rows[2]).toHaveTextContent('hnswlib/space_l2.h:10-40')
  })
})
