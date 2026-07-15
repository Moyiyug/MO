import {
  Component,
  lazy,
  Suspense,
  type ComponentType,
  type LazyExoticComponent,
  type ReactNode,
} from 'react'

import { WelcomeStaticBackdrop } from './WelcomeStaticBackdrop'

export type WelcomeSceneComponent =
  | ComponentType
  | LazyExoticComponent<ComponentType>

interface WelcomeSceneBoundaryProps {
  Scene?: WelcomeSceneComponent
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

const DefaultWelcomeScene = lazy(() => import('./scene/WelcomeScene'))

export function WelcomeSceneBoundary({
  Scene = DefaultWelcomeScene,
}: WelcomeSceneBoundaryProps) {
  return (
    <div className="pointer-events-none absolute inset-0 z-0" aria-hidden="true">
      <WelcomeSceneErrorBoundary fallback={<WelcomeStaticBackdrop />}>
        <Suspense fallback={<WelcomeStaticBackdrop />}>
          <Scene />
        </Suspense>
      </WelcomeSceneErrorBoundary>
    </div>
  )
}
