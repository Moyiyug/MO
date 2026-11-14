import { type RefObject } from 'react'
import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import closingSculpture from '@/assets/welcome/closing-sculpture.png'

import type { WelcomeChapterIndex } from './useWelcomeProgress'

interface WelcomeChaptersProps {
  activeChapter: WelcomeChapterIndex
  containerRef?: RefObject<HTMLDivElement | null>
}

const chapters = [
  {
    id: 'problem',
    index: '01',
    support: 'PROBLEM / BOUNDARY',
    title: '定义问题',
    description:
      '先把目标、范围、资源与未知项摆在同一张图上。边界不清时，MO 停下来提问，而不是用一个看似完整的答案掩盖缺口。',
  },
  {
    id: 'evidence',
    index: '02',
    support: 'EVIDENCE / TRACE',
    title: '追溯证据',
    description:
      '事实、推断、建议与待确认结论使用不同形状。每条关键关系都保留来源，矛盾和弱证据不会被安静地抹平。',
  },
  {
    id: 'control',
    index: '03',
    support: 'EXECUTION / GATE',
    title: '受控执行',
    description:
      '高风险动作在边界前暂停，等待明确审批。检查点让任务可以恢复，幂等约束避免重启后重复执行同一副作用。',
  },
  {
    id: 'version',
    index: '04',
    support: 'REPORT / VERSION',
    title: '版本化结论',
    description:
      '研究产物、质量门禁和反馈形成可比较的版本链。新结论追加而来，旧证据和仍待解决的分支继续可见。',
  },
] as const

export function WelcomeChapters({
  activeChapter,
  containerRef,
}: WelcomeChaptersProps) {
  return (
    <>
      <div ref={containerRef} className="mo-welcome-chapters">
        {chapters.map((chapter, index) => {
          const active = activeChapter === index
          return (
            <section
              key={chapter.id}
              className="mo-welcome-chapter"
              data-welcome-chapter={chapter.id}
              data-active={active ? 'true' : 'false'}
              aria-current={active ? 'step' : undefined}
              aria-labelledby={`welcome-${chapter.id}-title`}
            >
              <div className="mo-welcome-chapter-copy">
                <div className="mo-welcome-chapter-marker" aria-hidden="true">
                  {chapter.index}
                </div>
                <p className="mo-welcome-chapter-support hidden sm:block">
                  {chapter.support}
                </p>
                <h2 id={`welcome-${chapter.id}-title`}>{chapter.title}</h2>
                <p className="mo-welcome-chapter-description">
                  {chapter.description}
                </p>
              </div>
              <div className="mo-welcome-chapter-axis" aria-hidden="true">
                <span />
                <span />
                <span />
              </div>
            </section>
          )
        })}
      </div>

      <section className="mo-welcome-final mo-grain" aria-labelledby="welcome-final-title">
        <div className="mo-welcome-final-art" aria-hidden="true">
          <div className="mo-welcome-final-orbit" />
          <img src={closingSculpture} alt="" width="1024" height="1024" loading="lazy" decoding="async" />
          <span className="mo-welcome-final-art-caption">从问题出发，让探索留下依据。</span>
        </div>
        <p className="mo-welcome-coordinate" aria-hidden="true">
          ROUTE / READY
        </p>
        <h2 id="welcome-final-title">
          <span>探索可以开放，</span><span>执行必须有边界。</span>
        </h2>
        <div className="mo-welcome-actions">
          <Link className="mo-welcome-action-primary" to={routePaths.agent.new()}>
            打开 Agent 工作台
          </Link>
          <Link className="mo-welcome-action-secondary" to={routePaths.tasks.new()}>
            创建固定研究任务
          </Link>
        </div>
      </section>
    </>
  )
}
