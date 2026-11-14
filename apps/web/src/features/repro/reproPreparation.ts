import { skipToken, useQuery, useQueryClient } from '@tanstack/react-query'
import { create } from 'zustand'

import { MOError } from '@/api/client'
import { type ReproApprovalMode, type ReproSourcePreview, useCreateRepro, useImportReproSource, usePreviewReproSource } from '@/api/repro'

const publicPreviewErrors = new Set([
  'REPO_URL_INVALID', 'URL_INVALID', 'URL_BLOCKED', 'URL_UNREACHABLE',
  'GIT_MISSING', 'GIT_TOO_OLD', 'CLONE_FAILED', 'CLONE_TIMEOUT',
  'SOURCE_INVALID', 'SOURCE_UNREADABLE', 'SOURCE_UNSUPPORTED', 'SOURCE_TOO_LARGE',
  'SOURCE_CHANGED', 'SOURCE_PREVIEW_LIMIT', 'SOURCE_PREVIEW_FAILED', 'WORKSPACE_ROOT_UNSET',
])

function previewErrorText(error: unknown) {
  if (error instanceof MOError) {
    if (error.status === 408 || error.errorCode === 'transport_timeout') {
      return '预览来源超时。请检查 MO 服务和代理连接后重试。'
    }
    if (error.status === 0) return '无法连接 MO 服务。请检查后端是否运行后重试。'
    if (error.status < 500 && publicPreviewErrors.has(error.errorCode) && typeof error.detail === 'string') {
      return error.detail
    }
  }
  return '暂时无法预览来源。请稍后重试。'
}

const newDraft = {
  sourceKind: 'git' as 'git' | 'local',
  source: '',
  paper: '',
  goal: '',
  limits: '',
  mode: 'reproduce' as 'reproduce' | 'diagnose',
  approvalMode: 'review_each' as ReproApprovalMode,
  fixedTarget: false,
  targetKind: 'readme_example' as 'readme_example' | 'test_suite',
  description: '',
  args: '',
  files: '',
  stdout: '',
}

type Preparation = {
  step: 1 | 2 | 3
  draft: typeof newDraft
  draftRevision: number
  sourceRevision: number
  previewing: boolean
  confirmed: boolean
  sourceId?: string
  phase: 'idle' | 'importing' | 'creating' | 'unknown'
  createdId?: string
  feedback?: { operation: 'preview' | 'import' | 'create'; text: string }
}

function initialPreparation(sourceRevision = 0, draftRevision = 0): Preparation {
  return { step: 1, draft: newDraft, sourceRevision, draftRevision, previewing: false, confirmed: false, phase: 'idle' }
}

// These drafts and transient selections survive leaving the route within the app.
export const useReproPreparation = create<Preparation>(() => initialPreparation())

export function editReproDraft(patch: Partial<Preparation['draft']>) {
  useReproPreparation.setState((state) => {
    const draft = { ...state.draft, ...patch }
    if (draft.mode === 'diagnose' || !draft.fixedTarget) draft.approvalMode = 'review_each'
    const draftRevision = state.draftRevision + 1
    if (draft.source === state.draft.source && draft.sourceKind === state.draft.sourceKind) return { draft, draftRevision }
    return {
      draft, draftRevision, sourceRevision: state.sourceRevision + 1, previewing: false,
      step: 1, confirmed: false, sourceId: undefined, feedback: undefined,
    }
  })
}

const invalidSource = new Set(['SOURCE_PREVIEW_INVALID', 'SOURCE_CHANGED', 'SOURCE_NOT_FOUND'])
function invalidatesPreview(error: unknown) {
  return error instanceof MOError && (invalidSource.has(error.errorCode) || error.status === 409)
}

function unknownCreate(error: unknown) {
  return !(error instanceof MOError) || error.status === 0 || error.status === 408 || error.status >= 500
}

function previewKey(sourceRevision: number) {
  return ['repro', 'source-preview', sourceRevision] as const
}

export function useReproPreparationPreview() {
  const revision = useReproPreparation((state) => state.sourceRevision)
  // The current-session draft can outlive a history visit; keep its immutable review binding.
  return useQuery<ReproSourcePreview>({ queryKey: previewKey(revision), queryFn: skipToken, gcTime: Infinity }).data
}

export function useReproPreparationActions() {
  const client = useQueryClient()
  const previewSource = usePreviewReproSource()
  const importSource = useImportReproSource()
  const create = useCreateRepro()

  async function preview() {
    const { draft, previewing, phase, sourceRevision } = useReproPreparation.getState()
    const source = draft.source.trim()
    if (!source || previewing || phase !== 'idle') return
    const revision = sourceRevision + 1
    useReproPreparation.setState({ sourceRevision: revision, previewing: true, confirmed: false, sourceId: undefined, feedback: undefined })
    try {
      const response = await previewSource.mutateAsync(draft.sourceKind === 'local' ? { path: source } : { repo_url: source })
      if (useReproPreparation.getState().sourceRevision === revision) {
        client.setQueryData(previewKey(revision), response)
        useReproPreparation.setState({ previewing: false, step: 2 })
      }
    } catch (error) {
      if (useReproPreparation.getState().sourceRevision === revision) {
        useReproPreparation.setState({
          previewing: false, feedback: { operation: 'preview', text: previewErrorText(error) },
        })
      }
    }
  }

  async function submit() {
    const state = useReproPreparation.getState()
    const { draft, confirmed } = state
    const preview = client.getQueryData<ReproSourcePreview>(previewKey(state.sourceRevision))
    if (!preview || !confirmed || state.phase !== 'idle') return
    let sourceId = state.sourceId
    if (!sourceId) {
      useReproPreparation.setState({ phase: 'importing', feedback: undefined })
      try {
        const imported = await importSource.mutateAsync({ preview_id: preview.preview_id, manifest_hash: preview.manifest_hash })
        sourceId = imported.source_id
      } catch (error) {
        const expired = invalidatesPreview(error)
        useReproPreparation.setState({
          phase: 'idle',
          ...(expired ? { step: 1, sourceRevision: state.sourceRevision + 1, confirmed: false } : {}),
          feedback: { operation: 'import', text: expired
            ? '预览已过期或来源已变化。请重新预览并确认。'
            : '暂时无法导入来源。请核对工作区后重试。' },
        })
        return
      }
    }

    useReproPreparation.setState({ sourceId, phase: 'creating', feedback: undefined })
    const files = draft.files.split(/\r?\n/).map((file) => file.trim()).filter(Boolean)
    const limits = draft.limits.trim()
    const notes = [draft.goal.trim(), limits && `资源与环境限制：${limits}`].filter(Boolean).join('\n\n')
    try {
      const run = await create.mutateAsync({
        source_id: sourceId, mode: draft.mode, paper_ref: draft.paper, notes,
        ...(draft.mode === 'reproduce' ? draft.fixedTarget
          ? { approval_mode: draft.approvalMode }
          : { propose_minimum: true } : {}),
        ...(draft.fixedTarget ? { verification_target: {
          kind: draft.targetKind, description: draft.description.trim(),
          argv: draft.args.split(/\r?\n/).filter(Boolean), source_files: files, source_ref: files[0], stdout_regex: draft.stdout,
        } } : {}),
      })
      const current = useReproPreparation.getState()
      if (current.draftRevision === state.draftRevision) {
        useReproPreparation.setState({ ...initialPreparation(state.sourceRevision + 1, state.draftRevision + 1), createdId: run.id }, true)
        return run
      }
      useReproPreparation.setState({ phase: 'idle', createdId: run.id })
    } catch (error) {
      if (unknownCreate(error)) {
        useReproPreparation.setState({ phase: 'unknown' })
        return
      }
      const expired = invalidatesPreview(error)
      useReproPreparation.setState({
        phase: 'idle',
        ...(expired ? { step: 1, sourceRevision: state.sourceRevision + 1, confirmed: false, sourceId: undefined } : {}),
        feedback: { operation: 'create', text: expired
          ? '导入的快照已不可用。请重新预览来源。'
          : error instanceof MOError && error.errorCode === 'BAD_VERIFICATION_TARGET'
            ? '固定验收无法绑定到当前仓库。请核对命令、文件路径和预期输出，或取消固定验收后重新生成计划。'
            : '暂时无法生成计划。请核对输入后重试。' },
      })
    }
  }

  return { preview, submit }
}
