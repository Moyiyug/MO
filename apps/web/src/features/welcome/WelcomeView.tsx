import { useRef } from 'react'
import { ArrowDown } from 'lucide-react'
import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { useMotionSafe } from '@/components/common/visual/useMotionSafe'

import { WelcomeChapters, WelcomeClosing } from './WelcomeChapters'
import {
  WelcomeSceneBoundary,
  type WelcomeSceneComponent,
} from './WelcomeSceneBoundary'
import { useWelcomeProgress } from './useWelcomeProgress'

interface WelcomeViewProps {
  Scene?: WelcomeSceneComponent
}

export function WelcomeView({ Scene }: WelcomeViewProps) {
  const chapterContainerRef = useRef<HTMLDivElement>(null)
  const { prefersReducedMotion } = useMotionSafe()
  const reducedMotion = prefersReducedMotion === true
  const { activeChapter, progress } = useWelcomeProgress(
    chapterContainerRef,
    reducedMotion,
  )

  return (
    <div className="mo-welcome relative isolate min-h-full text-slate-950">
      <div className="mo-welcome-stage">
        <WelcomeSceneBoundary
          Scene={Scene}
          activeChapter={activeChapter}
          chapterProgress={progress}
          staticOnly={reducedMotion}
        />

        <div className="mo-welcome-copy relative z-10 mx-auto w-full max-w-[1600px]">
          <section
            className="mo-welcome-hero"
            aria-labelledby="welcome-title"
          >
            <p className="mo-welcome-coordinate">
              可审计的科研工作流
            </p>
            <h1 id="welcome-title">MO</h1>
            <p className="mo-welcome-lead">
              从问题边界到版本化结论，把研究过程变成可规划、可追溯、可恢复的工作路径。
            </p>
            <div className="mo-welcome-actions">
              <Link
                className="mo-welcome-action-primary"
                to={routePaths.agent.new()}
              >
                开始 Agent 对话
              </Link>
              <Link
                className="mo-welcome-action-secondary"
                to={routePaths.tasks.new()}
              >
                新建研究任务
              </Link>
            </div>
            <a
              className="mo-welcome-next"
              href="#welcome-problem-title"
              aria-label="下一章：定义问题"
            >
              <span aria-hidden="true">01 / 定义问题</span>
              <ArrowDown aria-hidden="true" size={16} strokeWidth={1.75} />
            </a>
          </section>
          <WelcomeChapters
            activeChapter={activeChapter}
            containerRef={chapterContainerRef}
          />
        </div>
      </div>
      <WelcomeClosing />
    </div>
  )
}
