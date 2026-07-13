import { ArrowUpRight, Compass, FlaskConical, GitCompareArrows } from 'lucide-react'

import { AgentComposer } from './components/AgentComposer'
import { useAgentUiStore } from '@/stores/agentUiStore'

const suggestions = [
  { icon: GitCompareArrows, label: '比较技术路线', prompt: '比较两个相关开源项目的技术路线、证据和复现风险。' },
  { icon: FlaskConical, label: '设计验证实验', prompt: '基于已有证据设计一个可执行、可证伪的验证实验。' },
  { icon: Compass, label: '梳理研究版图', prompt: '梳理这个研究方向的关键方法、代表工作与尚未解决的问题。' },
] as const

export function AgentNewView() {
  const setDraft = useAgentUiStore((state) => state.setDraft)

  return (
    <main className="relative flex min-h-[calc(100svh-7.5rem)] min-w-0 flex-col overflow-hidden">
      <div aria-hidden="true" className="mo-subtle-field pointer-events-none absolute inset-x-0 top-0 h-56 opacity-70" />
      <section className="relative mx-auto flex w-full max-w-5xl min-w-0 flex-1 flex-col justify-center px-4 py-10 sm:px-8">
        <p className="text-xs font-semibold tracking-[0.2em] text-[var(--mo-blue)] uppercase">Research agent</p>
        <h1 className="mt-3 max-w-3xl text-3xl font-semibold tracking-tight text-[var(--mo-ink)] sm:text-5xl">
          从问题出发，建立可追溯的研究路径。
        </h1>
        <p className="mt-4 max-w-2xl text-sm leading-7 text-[var(--mo-ink-muted)] sm:text-base">
          Agent 会说明正在使用的研究能力；涉及固定任务、审批或证据时，仍以服务端状态与审核门禁为准。
        </p>

        <div className="mt-8 grid min-w-0 gap-3 md:grid-cols-3" aria-label="研究问题建议">
          {suggestions.map(({ icon: Icon, label, prompt }) => (
            <button
              key={label}
              type="button"
              className="mo-blueprint-panel group min-w-0 p-4 text-left transition-transform motion-safe:hover:-translate-y-0.5 motion-reduce:transition-none"
              onClick={() => setDraft('new', prompt)}
            >
              <span className="flex items-center justify-between gap-3 text-sm font-semibold text-[var(--mo-ink)]">
                <Icon aria-hidden="true" className="size-4 text-[var(--mo-blue)]" />
                <ArrowUpRight aria-hidden="true" className="size-4 opacity-45 transition-opacity group-hover:opacity-100" />
              </span>
              <span className="mt-8 block text-sm font-semibold">{label}</span>
              <span className="mt-1.5 block break-words text-xs leading-5 text-[var(--mo-ink-muted)]">{prompt}</span>
            </button>
          ))}
        </div>
      </section>
      <div className="relative mx-auto w-full max-w-5xl min-w-0 px-2 pb-3 sm:px-6">
        <AgentComposer />
      </div>
    </main>
  )
}
