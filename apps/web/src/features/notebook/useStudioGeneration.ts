import { useRef, useState } from 'react'

import { useStartStudio } from '@/api/notebooks'
import type { NotebookNote, StudioIntent, StudioKind } from '@/types/notebook'

import { notebookWriteUnconfirmed } from './notebookWrites'

export function useStudioGeneration(notebookId: string, notes: NotebookNote[], enabledSources: number, runBlocked: boolean, notesVerified: boolean) {
  const start = useStartStudio()
  const submitting = useRef(false)
  const [unconfirmed, setUnconfirmed] = useState<Partial<Record<StudioKind, string[]>>>({})
  const generating = new Map(notes.flatMap((note) => note.status === 'generating' && note.kind ? [[note.kind, note]] : []))
  const unconfirmedKinds = (Object.keys(unconfirmed) as StudioKind[]).filter((kind) =>
    !notes.some((note) => note.kind === kind && !unconfirmed[kind]?.includes(note.id)),
  )
  const pendingKind = start.isPending ? start.variables?.kind : undefined
  const canRun = (kind: StudioKind) =>
    notesVerified && !runBlocked && enabledSources > 0 && !start.isPending && !generating.has(kind) && !unconfirmedKinds.includes(kind)

  function run(kind: StudioKind, options?: { focus?: string; intent?: StudioIntent; onStarted?: (note: NotebookNote) => void }) {
    if (submitting.current || !canRun(kind)) return false
    submitting.current = true
    start.mutate({ notebookId, kind, focus: options?.focus, intent: options?.intent }, {
      onSuccess: (note) => options?.onStarted?.(note),
      onError: (error) => {
        if (notebookWriteUnconfirmed(error)) {
          setUnconfirmed((previous) => ({ ...previous, [kind]: notes.filter((note) => note.kind === kind).map((note) => note.id) }))
        }
      },
      onSettled: () => { submitting.current = false },
    })
    return true
  }

  return {
    run,
    canRun,
    pendingKind,
    generating,
    unconfirmedKinds,
    failed: start.isError && !notebookWriteUnconfirmed(start.error),
  }
}

export type StudioGeneration = ReturnType<typeof useStudioGeneration>
