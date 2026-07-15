import type { ReactNode } from 'react'
import { AnimatePresence, motion } from 'motion/react'

import { useMotionSafe } from '@/components/common/visual/useMotionSafe'
import { getRouteTransitionMotion } from './routeTransitionMotion'

interface RouteTransitionProps {
  children: ReactNode
  locationKey: string
}

export function RouteTransition({
  children,
  locationKey,
}: RouteTransitionProps) {
  const { prefersReducedMotion } = useMotionSafe()
  const routeMotion = getRouteTransitionMotion(Boolean(prefersReducedMotion))

  return (
    <AnimatePresence initial={false} mode="wait">
      <motion.div
        key={locationKey}
        data-testid="route-transition"
        data-route-key={locationKey}
        className="h-full min-h-0 min-w-0"
        initial={routeMotion.initial}
        animate={routeMotion.animate}
        exit={routeMotion.exit}
        transition={routeMotion.transition}
      >
        {children}
      </motion.div>
    </AnimatePresence>
  )
}
