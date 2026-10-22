import { useQueries, useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'

import { api } from '@/api/client'
import { notebookKeys } from '@/api/notebooks'
import type { ChunkMeta, NotebookSource, NotebookSourceDetail } from '@/types/notebook'

export interface ChunkRef {
  ref: string
  sourceId: string
  sourceTitle: string
  sourceKind: NotebookSource['kind']
  text: string
  meta: ChunkMeta
}

export interface ChunkIndex {
  byRef: Record<string, ChunkRef>
  /** "S2" → title (also used to decide whether a label is linkable) */
  titleByPrefix: Record<string, string>
  sourceIdByPrefix: Record<string, string>
  /** "S3" → title of a deleted source: its old citations read 「来源已删除」 */
  deletedByPrefix?: Record<string, string>
  /** Paper chunks: "S3.12" → page number (citation chips show 「S3.12·p5」) */
  pageByRef?: Record<string, number>
}

/** Every chunk of every source, keyed by visible label (S2.3), for click-to-open. */
export function useChunkIndex(notebookId: string, sources: NotebookSource[] | undefined): ChunkIndex {
  const list = sources ?? []
  const results = useQueries({
    queries: list.map((source) => ({
      queryKey: notebookKeys.source(notebookId, source.id),
      queryFn: () =>
        api<NotebookSourceDetail>(
          `/api/notebooks/${encodeURIComponent(notebookId)}/sources/${encodeURIComponent(source.id)}`,
        ),
      staleTime: 60_000,
    })),
  })
  const deleted = useQuery({
    queryKey: [...notebookKeys.sources(notebookId), 'deleted'] as const,
    queryFn: () =>
      api<{ ref: string; title: string }[]>(`/api/notebooks/${encodeURIComponent(notebookId)}/deleted-sources`),
    enabled: Boolean(notebookId),
    staleTime: 60_000,
  })
  const signature = results.map((result) => result.dataUpdatedAt).join(',') + `|d${deleted.dataUpdatedAt}`
  const listKey = list.map((source) => `${source.id}:${source.title}`).join('|')
  return useMemo(() => {
    const byRef: Record<string, ChunkRef> = {}
    const titleByPrefix: Record<string, string> = {}
    const sourceIdByPrefix: Record<string, string> = {}
    const pageByRef: Record<string, number> = {}
    list.forEach((source) => {
      titleByPrefix[source.ref] = source.title
      sourceIdByPrefix[source.ref] = source.id
    })
    for (const result of results) {
      const detail = result.data
      if (!detail) continue
      for (const chunk of detail.chunks) {
        byRef[chunk.ref] = {
          ref: chunk.ref,
          sourceId: detail.id,
          sourceTitle: detail.title,
          sourceKind: detail.kind,
          text: chunk.text,
          meta: chunk.meta ?? {},
        }
        if (typeof chunk.meta?.page === 'number') pageByRef[chunk.ref] = chunk.meta.page
      }
    }
    const deletedByPrefix: Record<string, string> = {}
    for (const item of Array.isArray(deleted.data) ? deleted.data : []) {
      if (!titleByPrefix[item.ref]) deletedByPrefix[item.ref] = item.title
    }
    return { byRef, titleByPrefix, sourceIdByPrefix, deletedByPrefix, pageByRef }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signature, listKey])
}

export function chunkLocation(meta: ChunkMeta | undefined): string | null {
  if (typeof meta?.page === 'number') return `p.${meta.page}${typeof meta.heading === 'string' && meta.heading ? ` · ${meta.heading}` : ''}`
  if (!meta?.path) return null
  if (meta.start_line) {
    return `${meta.path}:${meta.start_line}${meta.end_line && meta.end_line !== meta.start_line ? `-${meta.end_line}` : ''}`
  }
  return meta.path
}
