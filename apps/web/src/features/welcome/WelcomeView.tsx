import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'

import {
  WelcomeSceneBoundary,
  type WelcomeSceneComponent,
} from './WelcomeSceneBoundary'

interface WelcomeViewProps {
  Scene?: WelcomeSceneComponent
}

const chapters = [
  {
    id: 'problem',
    index: '01',
    title: '定义问题',
    description: '先固定研究边界、目标与未知项，再决定需要哪些证据。',
  },
  {
    id: 'evidence',
    index: '02',
    title: '追溯证据',
    description: '让事实、推断、建议与待确认结论都能回到来源。',
  },
  {
    id: 'control',
    index: '03',
    title: '受控执行',
    description: '高风险动作先停下审批，执行可以恢复，也不会重复副作用。',
  },
  {
    id: 'version',
    index: '04',
    title: '版本化结论',
    description: '保留产物、反馈与质量门禁的历史，让结论可以持续修订。',
  },
] as const

export function WelcomeView({ Scene }: WelcomeViewProps) {
  return (
    <div className="relative isolate min-h-full overflow-hidden bg-[#f7fbfe] text-slate-950">
      <WelcomeSceneBoundary Scene={Scene} />

      <div className="relative z-10 mx-auto flex min-h-full w-full max-w-[1600px] flex-col px-5 py-10 sm:px-8 lg:px-12">
        <header className="max-w-2xl border-l-2 border-blue-700 pl-5 sm:pl-7">
          <p className="text-xs font-semibold uppercase tracking-normal text-blue-700">
            可审计的科研工作流
          </p>
          <h1 className="mt-3 text-5xl font-semibold tracking-normal sm:text-7xl">
            MO
          </h1>
          <p className="mt-4 max-w-xl text-base leading-7 text-slate-700 sm:text-lg">
            从问题边界到版本化结论，把研究过程变成可规划、可追溯、可恢复的工作路径。
          </p>
          <div className="mt-7 flex flex-wrap gap-3">
            <Link
              className="border border-blue-700 bg-blue-700 px-4 py-2.5 text-sm font-semibold text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-700"
              to={routePaths.agent.new()}
            >
              开始 Agent 对话
            </Link>
            <Link
              className="border border-slate-900 bg-white/90 px-4 py-2.5 text-sm font-semibold text-slate-950 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-700"
              to={routePaths.tasks.new()}
            >
              新建研究任务
            </Link>
          </div>
        </header>

        <div className="mt-14 grid gap-px border border-slate-900/15 bg-slate-900/15 sm:grid-cols-2 lg:mt-auto lg:grid-cols-4">
          {chapters.map((chapter) => (
            <section
              key={chapter.id}
              aria-labelledby={`welcome-${chapter.id}-title`}
              className="min-h-40 bg-[#f7fbfe]/95 p-5 sm:p-6"
            >
              <p className="font-mono text-xs text-blue-700">{chapter.index}</p>
              <h2
                id={`welcome-${chapter.id}-title`}
                className="mt-5 text-lg font-semibold"
              >
                {chapter.title}
              </h2>
              <p className="mt-3 text-sm leading-6 text-slate-600">
                {chapter.description}
              </p>
            </section>
          ))}
        </div>
      </div>
    </div>
  )
}
