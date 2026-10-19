import { AgentAtlasField } from './components/AgentAtlasField'
import { AgentComposer } from './components/AgentComposer'
import { NeartermScenarioBar } from './components/NeartermScenarioBar'

export function AgentNewView() {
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
            <p>
              近期四件事：报告问答、报告审阅、补证据、自然语言建任务。涉及创建任务、补论文或改写报告时，会先走审批门禁。
            </p>
          </div>
        </div>

        <NeartermScenarioBar draftKey="new" />
      </section>
      <div className="mo-agent-composer-dock relative z-20 mx-auto w-full max-w-6xl min-w-0 px-2 pb-3 sm:px-6 lg:px-10">
        <span className="mo-atlas-focus-line" aria-hidden="true" />
        <AgentComposer />
      </div>
    </div>
  )
}
