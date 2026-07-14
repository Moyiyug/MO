import { ArrowUpRight, Compass, FlaskConical, GitCompareArrows } from 'lucide-react'

import { useAgentUiStore } from '@/stores/agentUiStore'

import { AgentAtlasField } from './components/AgentAtlasField'
import { AgentComposer } from './components/AgentComposer'

const suggestions = [
  { code: '01 / ROUTE', icon: GitCompareArrows, label: '比较技术路线', prompt: '比较两个相关开源项目的技术路线、证据和复现风险。' },
  { code: '02 / TEST', icon: FlaskConical, label: '设计验证实验', prompt: '基于已有证据设计一个可执行、可证伪的验证实验。' },
  { code: '03 / MAP', icon: Compass, label: '梳理研究版图', prompt: '梳理这个研究方向的关键方法、代表工作与尚未解决的问题。' },
] as const

export function AgentNewView() {
  const setDraft = useAgentUiStore((state) => state.setDraft)

  return (
    <div className="mo-agent-entry relative flex h-full min-h-0 min-w-0 flex-col overflow-x-hidden overflow-y-auto min-[901px]:overflow-hidden">
      <AgentAtlasField />
      <section className="relative z-10 mx-auto flex w-full max-w-6xl min-w-0 flex-1 flex-col justify-center px-4 py-8 sm:px-8 lg:px-12">
        <div className="mo-agent-title-lockup">
          <div>
            <p className="mo-agent-entry-kicker">Research agent <span>16 / B</span></p>
            <h1>
              <span>从问题出发，</span>
              <strong>建立可追溯的</strong>
              <span>研究路径。</span>
            </h1>
          </div>
          <div className="mo-agent-entry-note">
            <span aria-hidden="true">A—01</span>
            <p>Agent 会说明正在使用的研究能力；涉及固定任务、审批或证据时，仍以服务端状态与审核门禁为准。</p>
          </div>
        </div>

        <div className="mo-prompt-slices" aria-label="研究问题建议">
          {suggestions.map(({ code, icon: Icon, label, prompt }, index) => (
            <button
              key={label}
              type="button"
              className={`mo-prompt-slice mo-prompt-slice--${index + 1} group`}
              onClick={() => setDraft('new', prompt)}
            >
              <span className="mo-prompt-code">{code}</span>
              <span className="mo-prompt-icon"><Icon aria-hidden="true" /></span>
              <span className="mo-prompt-copy">
                <strong>{label}</strong>
                <small>{prompt}</small>
              </span>
              <ArrowUpRight aria-hidden="true" className="mo-prompt-arrow" />
            </button>
          ))}
        </div>
      </section>
      <div className="mo-agent-composer-dock relative z-20 mx-auto w-full max-w-6xl min-w-0 px-2 pb-3 sm:px-6 lg:px-10">
        <span className="mo-atlas-focus-line" aria-hidden="true" />
        <AgentComposer />
      </div>
    </div>
  )
}
