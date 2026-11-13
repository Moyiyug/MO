import * as DialogPrimitive from '@radix-ui/react-dialog'
import { Globe, ShieldAlert, TerminalSquare, TrendingUp } from 'lucide-react'
import { useRef } from 'react'

import {
  type KernelApproval,
  type KernelApprovalOutcome,
  useKernelApprovals,
  useKernelEnabled,
} from '@/api/kernel'

import { useInlineApprovalSessions } from './inlineApprovals'
import { useKernelApprovalDecision } from './useKernelApprovalDecision'

const KIND_LABEL: Record<string, string> = {
  tool: '工具调用需要确认',
  network: '访问白名单以外的网络',
  escalation: '沙箱拦截，申请提升权限后重试',
}

const TOOL_LABEL: Record<string, string> = {
  run_and_verify: '执行并验证', fetch_asset: '下载资源', bash: '执行命令', pwsh: '执行命令', write: '写入文件', edit: '修改文件', read: '读取文件', grep: '搜索内容', glob: '列出文件',
}

const ARG_LABEL: Record<string, string> = {
  path: '文件', content: '内容', old: '原文', new: '替换为', old_text: '原文', new_text: '替换为', pattern: '模式',
}

const EFFECT_LABEL: Record<string, string> = { write: '写入', exec: '执行', network: '联网', read: '读取', cost: '计费' }

function preview(value: unknown): string {
  const text = typeof value === 'string' ? value : JSON.stringify(value)
  return text.length > 240 ? `${text.slice(0, 240)}…` : text
}

function str(value: unknown): string | null {
  if (typeof value === 'string' && value) return value
  return null
}

function list(value: unknown): string[] {
  return Array.isArray(value) ? value.map(String) : []
}

export function KernelApprovalCard({
  approval,
  busy,
  onAnswer,
}: {
  approval: KernelApproval
  busy?: boolean
  onAnswer: (outcome: KernelApprovalOutcome) => void
}) {
  const command = str(approval.detail.command)
  const hosts = list(approval.detail.network)
  const paths = list(approval.detail.paths)
  const args = approval.detail.args as Record<string, unknown> | undefined
  const Icon = approval.kind === 'network' ? Globe : approval.kind === 'escalation' ? TrendingUp : TerminalSquare
  return (
    <div className="grid gap-3" data-testid="kernel-approval-card">
      <div className="m3-card grid gap-2 p-3">
        <div className="flex items-center gap-2 text-sm">
          <span className="m3-lead m3-lead--sm m3-hue-amber" aria-hidden><Icon /></span>
          <span className="font-medium text-[var(--mo-ink)]">{KIND_LABEL[approval.kind] ?? KIND_LABEL.tool}</span>
          <span className="m3-badge m3-badge--wait ml-auto" title={approval.tool}>
            {TOOL_LABEL[approval.tool] ?? approval.tool}
            {str(approval.detail.effect) ? ` · ${EFFECT_LABEL[String(approval.detail.effect)] ?? String(approval.detail.effect)}` : ''}
          </span>
        </div>
        {approval.reason ? (
          <p className="text-sm text-[var(--mo-ink-muted)]"><span className="font-medium text-[var(--mo-ink)]">原因：</span>{approval.reason}</p>
        ) : null}
        {command ? (
          <pre className="max-h-40 overflow-auto rounded-md bg-[var(--mo-surface-2,#f1f3f4)] p-2 text-xs" aria-label="将要执行的命令">{command}</pre>
        ) : null}
        {args && !command ? (
          <dl className="grid max-h-48 grid-cols-[auto_1fr] gap-x-3 gap-y-1 overflow-auto rounded-md bg-[var(--mo-surface-2,#f1f3f4)] p-2 text-xs" aria-label="调用参数">
            {Object.entries(args).map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="font-medium text-[var(--mo-ink)]">{ARG_LABEL[k] ?? k}</dt>
                <dd className="whitespace-pre-wrap break-all font-mono">{preview(v)}</dd>
              </div>
            ))}
          </dl>
        ) : null}
        {hosts.length ? (
          <div className="flex flex-wrap items-center gap-1 text-xs">
            <span className="text-[var(--mo-ink-muted)]">目标主机：</span>
            {hosts.map((h) => <span key={h} className="m3-chip">{h}</span>)}
          </div>
        ) : null}
        {paths.length ? (
          <div className="flex flex-wrap items-center gap-1 text-xs">
            <span className="text-[var(--mo-ink-muted)]">涉及路径：</span>
            {paths.map((p) => <span key={p} className="m3-chip">{p}</span>)}
          </div>
        ) : null}
        {approval.kind === 'escalation' ? (
          <p className="text-xs text-[var(--mo-ink-muted)]">允许后仅本次以更宽的权限重试一次，之后恢复原沙箱。</p>
        ) : null}
      </div>
      <div className="flex justify-end gap-2">
        <button type="button" className="m3-btn m3-btn--outlined" disabled={busy} onClick={() => onAnswer('rejected')}>
          拒绝
        </button>
        <button type="button" className="m3-btn m3-btn--filled" disabled={busy} onClick={() => onAnswer('allowed-once')}>
          允许一次
        </button>
      </div>
    </div>
  )
}

/** Blocking dialog for kernel permission asks (tool / network / sandbox escalation). */
export function KernelApprovalDialog() {
  // Probe once: with MO_AGENT_KERNEL off /kernel/* is not mounted, so don't poll or open the SSE stream.
  const kernel = useKernelEnabled()
  const approvals = useKernelApprovals(kernel.data === true)
  const title = useRef<HTMLHeadingElement>(null)
  const inline = useInlineApprovalSessions()
  const decision = useKernelApprovalDecision(approvals, (sessionId) => !sessionId || !inline.has(sessionId))
  const queue = (approvals.data ?? []).filter((a) => !inline.has(a.session_id))
  const current = queue[0]
  if (!current) {
    return (decision.hasDecisionFeedback || (decision.hasFeedback && !inline.size)) ? (
      <div className="m3-card fixed bottom-4 right-4 z-50 grid max-w-sm gap-2 p-4">{decision.feedback}</div>
    ) : null
  }
  const block = (event: Event) => event.preventDefault()
  return (
    <DialogPrimitive.Root open modal>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="ui-overlay mo-approval-overlay fixed inset-0 z-50" />
        <DialogPrimitive.Content
          className="ui-dialog mo-approval-modal fixed left-1/2 top-1/2 z-50 grid w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 -translate-y-1/2 gap-3 p-5"
          onEscapeKeyDown={block}
          onPointerDownOutside={block}
          onInteractOutside={block}
          onOpenAutoFocus={(event) => {
            event.preventDefault()
            title.current?.focus()
          }}
          aria-describedby="kernel-approval-desc"
        >
          <div className="flex items-center gap-2">
            <span className="mo-approval-modal-icon" aria-hidden><ShieldAlert className="size-5" /></span>
            <DialogPrimitive.Title ref={title} tabIndex={-1} className="flex-1 text-base font-semibold text-[var(--mo-ink)]">
              Agent 需要你的许可
            </DialogPrimitive.Title>
            {queue.length > 1 ? <span className="mo-approval-modal-count">1 / {queue.length}</span> : null}
          </div>
          <DialogPrimitive.Description id="kernel-approval-desc" className="text-sm text-[var(--mo-ink-muted)]">
            只对这一次调用生效；拒绝或超时都不会执行。
          </DialogPrimitive.Description>
          <KernelApprovalCard
            key={current.id}
            approval={current}
            busy={decision.isBusy(current.id)}
            onAnswer={(outcome) => decision.submit(current.id, outcome)}
          />
          {decision.feedback}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}
