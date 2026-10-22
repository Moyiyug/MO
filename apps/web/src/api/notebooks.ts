import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type {
  CallGraph,
  ConceptMastery,
  GuidedActionName,
  GuidedLevel,
  GuidedState,
  ConceptMasteryUpdate,
  NotebookGuide,
  NotebookNote,
  NotebookSettings,
  NotebookSourceFile,
  RepoOption,
  RepoTree,
  StudioKind,
  NotebookPage,
  NotebookSource,
  NotebookSourceCreate,
  NotebookSourceDetail,
  TaskOption,
  BatchAddResult,
  DiscoverRun,
} from '@/types/notebook'

import { MOError, api, getApiBaseUrl } from './client'
import { conversationKeys } from './conversations'

const nb = (id: string) => `/api/notebooks/${encodeURIComponent(id)}`

export const notebookKeys = {
  all: ['notebooks'] as const,
  list: (q: string) => ['notebooks', 'list', q] as const,
  sources: (id: string) => ['notebooks', id, 'sources'] as const,
  source: (id: string, sourceId: string) => ['notebooks', id, 'sources', sourceId] as const,
  notes: (id: string) => ['notebooks', id, 'notes'] as const,
  taskOptions: (q: string) => ['notebooks', 'task-options', q] as const,
  repoOptions: (q: string) => ['notebooks', 'repo-options', q] as const,
  tree: (id: string, sourceId: string) => ['notebooks', id, 'sources', sourceId, 'tree'] as const,
  file: (id: string, sourceId: string, path: string) => ['notebooks', id, 'sources', sourceId, 'file', path] as const,
  settings: (id: string) => ['notebooks', id, 'settings'] as const,
  guide: (id: string) => ['notebooks', id, 'guide'] as const,
  mastery: (id: string) => ['notebooks', id, 'mastery'] as const,
  guided: (id: string) => ['notebooks', id, 'guided'] as const,
  discover: (id: string) => ['notebooks', id, 'discover'] as const,
}

/** Human-readable failure text for notebook API errors (detail is Chinese from the server). */
export function notebookErrorText(error: unknown, fallback: string): string {
  if (error instanceof MOError && error.errorCode === 'transport_timeout') {
    return '服务响应超时，可能仍在后台处理；稍后刷新查看，或重试。'
  }
  if (error instanceof MOError && typeof error.detail === 'string' && error.detail.trim()) {
    return error.detail
  }
  return fallback
}

export function useNotebooks(q = '') {
  return useQuery({
    queryKey: notebookKeys.list(q),
    queryFn: () => api<NotebookPage>(`/api/notebooks?limit=200${q ? `&q=${encodeURIComponent(q)}` : ''}`),
    placeholderData: keepPreviousData,
  })
}

function useInvalidateNotebook() {
  const client = useQueryClient()
  return (notebookId?: string) => {
    void client.invalidateQueries({ queryKey: notebookKeys.all })
    void client.invalidateQueries({ queryKey: conversationKeys.lists })
    if (notebookId) {
      void client.invalidateQueries({ queryKey: conversationKeys.detail(notebookId), exact: true })
    }
  }
}

export function useRenameNotebook() {
  const invalidate = useInvalidateNotebook()
  return useMutation({
    mutationFn: ({ notebookId, title }: { notebookId: string; title: string }) =>
      api<void>(nb(notebookId), { method: 'PATCH', body: JSON.stringify({ title }) }, 204),
    onSuccess: (_d, { notebookId }) => invalidate(notebookId),
  })
}

export function useNotebookSources(notebookId: string | undefined) {
  return useQuery({
    queryKey: notebookKeys.sources(notebookId ?? ''),
    queryFn: () => api<NotebookSource[]>(`${nb(notebookId!)}/sources`),
    enabled: Boolean(notebookId),
  })
}

export function useNotebookSource(notebookId: string | undefined, sourceId: string | undefined) {
  return useQuery({
    queryKey: notebookKeys.source(notebookId ?? '', sourceId ?? ''),
    queryFn: () => api<NotebookSourceDetail>(`${nb(notebookId!)}/sources/${encodeURIComponent(sourceId!)}`),
    enabled: Boolean(notebookId && sourceId),
  })
}

export function useAddSource() {
  const invalidate = useInvalidateNotebook()
  return useMutation({
    mutationFn: ({ notebookId, payload }: { notebookId: string; payload: NotebookSourceCreate }) =>
      api<NotebookSource>(
        `${nb(notebookId)}/sources`,
        { method: 'POST', body: JSON.stringify(payload) },
        201,
        payload.kind === 'url' || payload.kind === 'repo' || payload.kind === 'paper' ? 90_000 : 20_000,
      ),
    onSuccess: (_d, { notebookId }) => invalidate(notebookId),
  })
}

export async function uploadNotebookSource(notebookId: string, file: File): Promise<NotebookSource> {
  const form = new FormData()
  form.append('file', file)
  const res = await fetch(`${getApiBaseUrl()}${nb(notebookId)}/sources/upload`, { method: 'POST', body: form })
  if (!res.ok) {
    let detail: unknown = res.statusText
    let code = 'upload_failed'
    try {
      const body = (await res.json()) as { error?: string; detail?: unknown }
      detail = body.detail ?? detail
      code = body.error ?? code
    } catch {
      /* ignore */
    }
    throw new MOError(res.status, code, detail)
  }
  return (await res.json()) as NotebookSource
}

export function useUploadSource() {
  const invalidate = useInvalidateNotebook()
  return useMutation({
    mutationFn: ({ notebookId, file }: { notebookId: string; file: File }) => uploadNotebookSource(notebookId, file),
    onSuccess: (_d, { notebookId }) => invalidate(notebookId),
  })
}

export function useUpdateSource() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ notebookId, sourceId, enabled }: { notebookId: string; sourceId: string; enabled: boolean }) =>
      api<NotebookSource>(`${nb(notebookId)}/sources/${encodeURIComponent(sourceId)}`, {
        method: 'PATCH',
        body: JSON.stringify({ enabled }),
      }),
    onMutate: async ({ notebookId, sourceId, enabled }) => {
      const key = notebookKeys.sources(notebookId)
      await client.cancelQueries({ queryKey: key })
      const previous = client.getQueryData<NotebookSource[]>(key)
      client.setQueryData<NotebookSource[]>(key, (items) =>
        items?.map((item) => (item.id === sourceId ? { ...item, enabled } : item)),
      )
      return { previous, key }
    },
    onError: (_e, _v, context) => {
      if (context?.previous) client.setQueryData(context.key, context.previous)
    },
    onSettled: (_d, _e, { notebookId }) => {
      void client.invalidateQueries({ queryKey: notebookKeys.sources(notebookId) })
    },
  })
}

export function useDeleteSource() {
  const invalidate = useInvalidateNotebook()
  return useMutation({
    mutationFn: ({ notebookId, sourceId }: { notebookId: string; sourceId: string }) =>
      api<void>(`${nb(notebookId)}/sources/${encodeURIComponent(sourceId)}`, { method: 'DELETE' }, 204),
    onSuccess: (_d, { notebookId }) => invalidate(notebookId),
  })
}

export function useNotebookNotes(notebookId: string | undefined) {
  return useQuery({
    queryKey: notebookKeys.notes(notebookId ?? ''),
    queryFn: () => api<NotebookNote[]>(`${nb(notebookId!)}/notes`),
    enabled: Boolean(notebookId),
    // Studio outputs generate in the background: poll while any is still generating.
    refetchInterval: (query) =>
      (query.state.data ?? []).some((note) => note.status === 'generating') ? 2500 : false,
  })
}

/** Call-path graph of a 调用路径导览 note: stored on new notes, built as a chain for old ones. */
export function useNoteCallGraph(notebookId: string | undefined, note: NotebookNote | undefined) {
  const stored = note?.meta?.callgraph
  return useQuery({
    queryKey: [...notebookKeys.notes(notebookId ?? ''), 'callgraph', note?.id ?? '', note?.updated_at ?? ''],
    queryFn: () => api<CallGraph>(`${nb(notebookId!)}/notes/${encodeURIComponent(note!.id)}/callgraph`),
    enabled: Boolean(notebookId && note && note.kind === 'call_paths' && note.status === 'ready' && !stored?.paths?.length),
    initialData: stored?.paths?.length ? stored : undefined,
    retry: false,
    staleTime: 60_000,
  })
}

export function useStartStudio() {
  const invalidate = useInvalidateNotebook()
  return useMutation({
    mutationFn: ({ notebookId, kind, focus }: { notebookId: string; kind: StudioKind; focus?: string }) =>
      api<NotebookNote>(`${nb(notebookId)}/studio`, { method: 'POST', body: JSON.stringify({ kind, focus: focus || null }) }, 202),
    onSuccess: (_d, { notebookId }) => invalidate(notebookId),
  })
}

export function useSaveNoteProgress() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ notebookId, noteId, answers }: { notebookId: string; noteId: string; answers: Record<string, string> }) =>
      api<NotebookNote>(`${nb(notebookId)}/notes/${encodeURIComponent(noteId)}`, {
        method: 'PATCH',
        body: JSON.stringify({ progress: { answers } }),
      }),
    onSuccess: (_d, { notebookId }) => {
      void client.invalidateQueries({ queryKey: notebookKeys.notes(notebookId) })
    },
  })
}

export function useRepoTree(notebookId: string | undefined, sourceId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: notebookKeys.tree(notebookId ?? '', sourceId ?? ''),
    queryFn: () => api<RepoTree>(`${nb(notebookId!)}/sources/${encodeURIComponent(sourceId!)}/tree`),
    enabled: Boolean(notebookId && sourceId) && enabled,
  })
}

export function useUpdateRepoTree() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ notebookId, sourceId, disabled }: { notebookId: string; sourceId: string; disabled: string[] }) =>
      api<RepoTree>(`${nb(notebookId)}/sources/${encodeURIComponent(sourceId)}/tree`, {
        method: 'PUT',
        body: JSON.stringify({ disabled_nodes: disabled }),
      }),
    onMutate: async ({ notebookId, sourceId, disabled }) => {
      const key = notebookKeys.tree(notebookId, sourceId)
      await client.cancelQueries({ queryKey: key })
      const previous = client.getQueryData<RepoTree>(key)
      const off = new Set(disabled)
      client.setQueryData<RepoTree>(key, (tree) =>
        tree ? { ...tree, nodes: tree.nodes.map((node) => ({ ...node, enabled: !off.has(node.key) })) } : tree,
      )
      return { previous, key }
    },
    onError: (_e, _v, context) => {
      if (context?.previous) client.setQueryData(context.key, context.previous)
    },
    onSuccess: (tree, { notebookId, sourceId }) => {
      client.setQueryData(notebookKeys.tree(notebookId, sourceId), tree)
    },
  })
}

export function useSourceFile(notebookId: string | undefined, sourceId: string | undefined, path: string | undefined) {
  return useQuery({
    queryKey: notebookKeys.file(notebookId ?? '', sourceId ?? '', path ?? ''),
    queryFn: () =>
      api<NotebookSourceFile>(
        `${nb(notebookId!)}/sources/${encodeURIComponent(sourceId!)}/file?path=${encodeURIComponent(path!)}`,
      ),
    enabled: Boolean(notebookId && sourceId && path),
    staleTime: 5 * 60_000,
  })
}

export function useNotebookSettings(notebookId: string | undefined) {
  return useQuery({
    queryKey: notebookKeys.settings(notebookId ?? ''),
    queryFn: () => api<NotebookSettings>(`${nb(notebookId!)}/settings`),
    enabled: Boolean(notebookId),
  })
}

export function useUpdateNotebookSettings() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ notebookId, settings }: { notebookId: string; settings: NotebookSettings }) =>
      api<NotebookSettings>(`${nb(notebookId)}/settings`, { method: 'PUT', body: JSON.stringify(settings) }),
    onSuccess: (settings, { notebookId }) => {
      client.setQueryData(notebookKeys.settings(notebookId), settings)
    },
  })
}

export function useNotebookGuide(notebookId: string | undefined) {
  return useQuery({
    queryKey: notebookKeys.guide(notebookId ?? ''),
    queryFn: () => api<NotebookGuide>(`${nb(notebookId!)}/guide`),
    enabled: Boolean(notebookId),
  })
}

export function useRepoOptions(q: string, enabled = true) {
  return useQuery({
    queryKey: notebookKeys.repoOptions(q),
    queryFn: () => api<RepoOption[]>(`/api/notebooks/repo-options?limit=40${q ? `&q=${encodeURIComponent(q)}` : ''}`),
    enabled,
    placeholderData: keepPreviousData,
  })
}

export function useCreateNote() {
  const invalidate = useInvalidateNotebook()
  return useMutation({
    mutationFn: ({
      notebookId,
      payload,
    }: {
      notebookId: string
      payload: { title?: string; content?: string; source_message_id?: string; origin?: NotebookNote['origin'] }
    }) => api<NotebookNote>(`${nb(notebookId)}/notes`, { method: 'POST', body: JSON.stringify(payload) }, 201),
    onSuccess: (_d, { notebookId }) => invalidate(notebookId),
  })
}

export function useUpdateNote() {
  const invalidate = useInvalidateNotebook()
  return useMutation({
    mutationFn: ({ notebookId, noteId, title, content }: { notebookId: string; noteId: string; title?: string; content?: string }) =>
      api<NotebookNote>(`${nb(notebookId)}/notes/${encodeURIComponent(noteId)}`, {
        method: 'PATCH',
        body: JSON.stringify({ title, content }),
      }),
    onSuccess: (_d, { notebookId }) => invalidate(notebookId),
  })
}

export function useDeleteNote() {
  const invalidate = useInvalidateNotebook()
  return useMutation({
    mutationFn: ({ notebookId, noteId }: { notebookId: string; noteId: string }) =>
      api<void>(`${nb(notebookId)}/notes/${encodeURIComponent(noteId)}`, { method: 'DELETE' }, 204),
    onSuccess: (_d, { notebookId }) => invalidate(notebookId),
  })
}

export function useNoteToSource() {
  const invalidate = useInvalidateNotebook()
  return useMutation({
    mutationFn: ({ notebookId, noteId }: { notebookId: string; noteId: string }) =>
      api<NotebookSource>(`${nb(notebookId)}/notes/${encodeURIComponent(noteId)}/to-source`, { method: 'POST' }, 201),
    onSuccess: (_d, { notebookId }) => invalidate(notebookId),
  })
}

export function useTaskOptions(q: string, enabled = true) {
  return useQuery({
    queryKey: notebookKeys.taskOptions(q),
    queryFn: () => api<TaskOption[]>(`/api/notebooks/task-options?limit=40${q ? `&q=${encodeURIComponent(q)}` : ''}`),
    enabled,
    placeholderData: keepPreviousData,
  })
}

/** Download a server-generated file (Markdown / DOCX) through a temporary object URL. */
export async function downloadFile(path: string, filename: string): Promise<void> {
  const res = await fetch(`${getApiBaseUrl()}${path}`, { method: 'POST' })
  if (!res.ok) {
    let detail: unknown = '导出失败'
    try {
      detail = ((await res.json()) as { detail?: unknown }).detail ?? detail
    } catch {
      /* ignore */
    }
    throw new MOError(res.status, 'export_failed', detail)
  }
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  globalThis.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function exportReportPath(taskId: string, format: 'md' | 'docx'): string {
  return `/api/tasks/${encodeURIComponent(taskId)}/export?format=${format}`
}

export function exportNotePath(notebookId: string, noteId: string, format: 'md' | 'docx'): string {
  return `${nb(notebookId)}/notes/${encodeURIComponent(noteId)}/export?format=${format}`
}

export function exportNotesPath(notebookId: string, format: 'md' | 'docx'): string {
  return `${nb(notebookId)}/notes/export?format=${format}`
}

/** Per-concept mastery for a notebook, shared by flashcards, quiz and guided learning. */
export function useConceptMastery(notebookId: string | undefined) {
  return useQuery({
    queryKey: notebookKeys.mastery(notebookId ?? ''),
    queryFn: () => api<ConceptMastery[]>(`${nb(notebookId!)}/mastery`),
    enabled: Boolean(notebookId),
    staleTime: 30_000,
  })
}

export function useRecordMastery() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ notebookId, ...payload }: ConceptMasteryUpdate & { notebookId: string }) =>
      api<ConceptMastery>(`${nb(notebookId)}/mastery`, { method: 'PUT', body: JSON.stringify(payload) }),
    onSuccess: (row, { notebookId }) => {
      client.setQueryData<ConceptMastery[]>(notebookKeys.mastery(notebookId), (current) => [
        row,
        ...(current ?? []).filter((item) => item.concept_key !== row.concept_key),
      ])
    },
  })
}

export function useResetMastery() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ notebookId, terms }: { notebookId: string; terms: string[] }) =>
      api<{ reset: number }>(`${nb(notebookId)}/mastery/reset`, { method: 'POST', body: JSON.stringify({ terms }) }),
    onSuccess: (_d, { notebookId }) => {
      void client.invalidateQueries({ queryKey: notebookKeys.mastery(notebookId) })
    },
  })
}

/** Guided learning state; polls while the server is generating (plan / lesson / grading / hint). */
export function useGuided(notebookId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: notebookKeys.guided(notebookId ?? ''),
    queryFn: () => api<GuidedState>(`${nb(notebookId!)}/guided`),
    enabled: Boolean(notebookId) && enabled,
    refetchInterval: (query) => (query.state.data?.session?.busy ? 1500 : false),
  })
}

const GUIDED_WRITE_TIMEOUT_MS = 180_000

function useGuidedWrite<V>(path: (notebookId: string) => string, body: (vars: V) => unknown) {
  const client = useQueryClient()
  return useMutation({
    // Grading, hints and "直接告诉我" call the model synchronously; the 10s default aborted them mid-turn.
    mutationFn: (vars: V & { notebookId: string }) =>
      api<GuidedState>(path(vars.notebookId), { method: 'POST', body: JSON.stringify(body(vars)) }, undefined, GUIDED_WRITE_TIMEOUT_MS),
    onSuccess: (state, { notebookId }) => {
      client.setQueryData(notebookKeys.guided(notebookId), state)
      void client.invalidateQueries({ queryKey: notebookKeys.mastery(notebookId) })
    },
    // The server keeps working after a client timeout; re-read its phase instead of trusting the stale cache.
    onError: (_error, { notebookId }) => {
      void client.invalidateQueries({ queryKey: notebookKeys.guided(notebookId) })
    },
  })
}

export function useGuidedStart() {
  return useGuidedWrite<{ goal: string; level: GuidedLevel }>((id) => `${nb(id)}/guided/start`, ({ goal, level }) => ({ goal, level }))
}

export function useGuidedAction() {
  return useGuidedWrite<{ action: GuidedActionName; text?: string }>((id) => `${nb(id)}/guided/action`, ({ action, text }) => ({ action, text }))
}

/** Discover dialog: latest run for this notebook; polls while it is running. */
export function useDiscoverRun(notebookId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: notebookKeys.discover(notebookId ?? ''),
    queryFn: () => api<DiscoverRun | null>(`${nb(notebookId ?? '')}/discover/latest`),
    enabled: Boolean(notebookId) && enabled,
    refetchInterval: (query) => (query.state.data?.status === 'running' ? 1500 : false),
  })
}

export function useStartDiscover() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ notebookId, goal, kinds }: { notebookId: string; goal: string; kinds: ('repo' | 'paper')[] }) =>
      api<DiscoverRun>(`${nb(notebookId)}/discover`, { method: 'POST', body: JSON.stringify({ goal, kinds }) }, 202),
    onSuccess: (run, { notebookId }) => client.setQueryData(notebookKeys.discover(notebookId), run),
  })
}

export function useBatchAddSources() {
  const invalidate = useInvalidateNotebook()
  return useMutation({
    mutationFn: ({ notebookId, items }: { notebookId: string; items: { kind: 'repo' | 'paper'; ref: string }[] }) =>
      api<BatchAddResult>(`${nb(notebookId)}/sources/batch`, { method: 'POST', body: JSON.stringify({ items }) }, 200, 300_000),
    onSuccess: (_d, { notebookId }) => invalidate(notebookId),
  })
}
