import { useRef, useState } from 'react'

import { MOError } from '@/api/client'
import { notebookWriteUnconfirmed } from '@/features/notebook/notebookWrites'
import type { ResearchContract } from '@/types/proposal'

export const LIST_FIELDS = [
  { key: 'scope', label: '范围' },
  { key: 'inclusion_criteria', label: '纳入标准' },
  { key: 'exclusion_criteria', label: '排除标准' },
  { key: 'success_criteria', label: '成功标准' },
  { key: 'must_cover', label: '必须覆盖' },
  { key: 'assumptions', label: '假设（含默认值）' },
  { key: 'unknowns', label: '未知 / 待验证' },
] as const

type Draft = Record<'research_question' | typeof LIST_FIELDS[number]['key'], string>
type TextPatch = Partial<Omit<ResearchContract, 'version'>>
type Write =
  | { state: 'idle' | 'saved' | 'conflict' | 'failed' }
  | { state: 'saving' | 'unknown' | 'unmatched'; fields: TextPatch; submitted: Draft }

function toDraft(contract: ResearchContract): Draft {
  return {
    research_question: contract.research_question ?? '',
    scope: (contract.scope ?? []).join('\n'),
    inclusion_criteria: (contract.inclusion_criteria ?? []).join('\n'),
    exclusion_criteria: (contract.exclusion_criteria ?? []).join('\n'),
    success_criteria: (contract.success_criteria ?? []).join('\n'),
    must_cover: (contract.must_cover ?? []).join('\n'),
    assumptions: (contract.assumptions ?? []).join('\n'),
    unknowns: (contract.unknowns ?? []).join('\n'),
  }
}

const equalDraft = (a: Draft, b: Draft) => JSON.stringify(a) === JSON.stringify(b)
const revision = (contract: ResearchContract) => JSON.stringify([contract.version ?? 0, toDraft(contract)])

export function useContractEditor(
  contract: ResearchContract,
  saveFields: (fields: TextPatch) => Promise<ResearchContract | undefined>,
  readCurrent: () => Promise<ResearchContract>,
) {
  const incoming = revision(contract)
  const [draft, setDraft] = useState(() => ({ text: toDraft(contract), base: toDraft(contract), revision: incoming, observed: incoming }))
  const [write, setWrite] = useState<Write>({ state: 'idle' })
  const [read, setRead] = useState<'idle' | 'loading' | 'failed'>('idle')
  const locked = useRef(false)
  const dirty = !equalDraft(draft.text, draft.base)
  const saving = write.state === 'saving'
  if (draft.observed !== incoming) {
    const trackOnly = dirty || saving || write.state === 'unknown' || write.state === 'conflict'
    const current = toDraft(contract)
    setDraft(trackOnly ? { ...draft, observed: incoming } : { text: current, base: current, revision: incoming, observed: incoming })
  }
  const conflict = write.state === 'conflict' || (!saving && draft.observed !== draft.revision)
  const unknown = write.state === 'unknown'
  const blocked = saving || conflict || unknown || read === 'loading'

  function confirm(saved: ResearchContract, submitted?: Draft) {
    const current = toDraft(saved)
    const confirmed = revision(saved)
    setDraft(previous => {
      const text = { ...current }
      if (submitted) {
        for (const key of Object.keys(current) as (keyof Draft)[]) {
          if (previous.text[key] !== submitted[key]) text[key] = previous.text[key]
        }
      }
      return { ...previous, revision: confirmed, base: current, text }
    })
    setWrite({ state: submitted ? 'saved' : 'idle' })
  }

  async function save() {
    if (blocked || !dirty || locked.current) return
    const submitted = draft.text
    const fields: TextPatch = {}
    if (draft.base.research_question !== submitted.research_question) fields.research_question = submitted.research_question.trim()
    for (const { key } of LIST_FIELDS) {
      if (draft.base[key] !== submitted[key]) fields[key] = submitted[key].split('\n').map(line => line.trim()).filter(Boolean)
    }
    setRead('idle')
    locked.current = true
    setWrite({ state: 'saving', fields, submitted })
    try {
      const saved = await saveFields(fields)
      if (saved) confirm(saved, submitted)
      else setWrite({ state: 'unknown', fields, submitted })
    } catch (error) {
      if (notebookWriteUnconfirmed(error)) setWrite({ state: 'unknown', fields, submitted })
      else setWrite({ state: error instanceof MOError && error.status === 409 ? 'conflict' : 'failed' })
    } finally {
      locked.current = false
    }
  }

  async function load(reconcile = false) {
    if (read === 'loading' || saving || locked.current) return
    locked.current = true
    setRead('loading')
    try {
      const latest = await readCurrent()
      if (reconcile && write.state === 'unknown') {
        const matches = Object.entries(write.fields).every(([key, value]) =>
          JSON.stringify(value) === JSON.stringify(latest[key as keyof ResearchContract]))
        if (matches) confirm(latest, write.submitted)
        else setWrite({ ...write, state: 'unmatched' })
      } else {
        confirm(latest)
      }
      setRead('idle')
    } catch {
      setRead('failed')
    } finally {
      locked.current = false
    }
  }

  return {
    text: draft.text, dirty, saving, conflict, unknown, blocked, write: write.state, read, save, load,
    change: (key: keyof Draft, value: string) => setDraft(previous => ({ ...previous, text: { ...previous.text, [key]: value } })),
  }
}
