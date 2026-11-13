import { useState, type ReactNode } from 'react'
import { motion } from 'motion/react'

import { useMotionSafe } from '@/components/common/visual/useMotionSafe'
import { getRouteTransitionMotion } from './routeTransitionMotion'

interface RouteTransitionProps {
  children: ReactNode
  /** Stable page identity (pathname), excluding query and anchor state. */
  locationKey: string
}

export function RouteTransition({
  children,
  locationKey,
}: RouteTransitionProps) {
  const { prefersReducedMotion } = useMotionSafe()
  const routeMotion = getRouteTransitionMotion(Boolean(prefersReducedMotion))
  const [initialLocation] = useState(locationKey)

  return (
    // A live router outlet immediately receives the destination. Keeping the
    // previous wrapper for an exit would mount that destination twice.
    <motion.div
      key={locationKey}
      data-testid="route-transition"
      data-route-key={locationKey}
      className="h-full min-h-0 min-w-0"
      initial={initialLocation === locationKey ? false : routeMotion.initial}
      animate={routeMotion.animate}
      transition={routeMotion.transition}
    >
      {children}
    </motion.div>
  )
}
