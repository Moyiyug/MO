import {
  Component,
  lazy,
  Suspense,
  type ComponentType,
  type LazyExoticComponent,
  type ReactNode,
} from 'react'

import { WelcomeArtworkStage } from './WelcomeArtworkStage'
import { WelcomeStaticBackdrop } from './WelcomeStaticBackdrop'

export interface WelcomeSceneRenderProps {
  chapterProgress?: number
  activeChapter?: 0 | 1 | 2 | 3
  reducedMotion?: boolean
}

export type WelcomeSceneComponent =
  | ComponentType<WelcomeSceneRenderProps>
  | LazyExoticComponent<ComponentType<WelcomeSceneRenderProps>>

interface WelcomeSceneBoundaryProps {
  Scene?: WelcomeSceneComponent
  activeChapter?: 0 | 1 | 2 | 3
  chapterProgress?: number
  staticOnly?: boolean
}

interface WelcomeSceneErrorBoundaryProps {
  children: ReactNode
  fallback: ReactNode
}

interface WelcomeSceneErrorBoundaryState {
  failed: boolean
}

class WelcomeSceneErrorBoundary extends Component<
  WelcomeSceneErrorBoundaryProps,
  WelcomeSceneErrorBoundaryState
> {
  state: WelcomeSceneErrorBoundaryState = { failed: false }

  static getDerivedStateFromError(): WelcomeSceneErrorBoundaryState {
    return { failed: true }
  }

  render() {
    return this.state.failed ? this.props.fallback : this.props.children
  }
}

/** 重装饰层：SVG 蓝图（懒加载，独立 chunk）。 */
const DefaultWelcomeScene = lazy(() => import('./WelcomeBlueprint'))

export function WelcomeSceneBoundary({
  Scene = DefaultWelcomeScene,
  activeChapter = 0,
  chapterProgress = 0,
  staticOnly = false,
}: WelcomeSceneBoundaryProps) {
  const fallback = <WelcomeStaticBackdrop />
  // 减少动态效果：装饰是静态 SVG，仍然显示，但只用内置的蓝图层，不运行自定义场景。
  const Layer = staticOnly ? DefaultWelcomeScene : Scene

  return (
    <div className="mo-welcome-scene pointer-events-none z-0" aria-hidden="true">
      <WelcomeArtworkStage reducedMotion={staticOnly} />
      <WelcomeSceneErrorBoundary fallback={fallback}>
        <Suspense fallback={fallback}>
          <Layer
            chapterProgress={chapterProgress}
            activeChapter={activeChapter}
            reducedMotion={staticOnly}
          />
        </Suspense>
      </WelcomeSceneErrorBoundary>
    </div>
  )
}
