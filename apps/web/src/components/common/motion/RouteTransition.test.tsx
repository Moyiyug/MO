import { render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import {
  RouteTransition,
} from './RouteTransition'
import { getRouteTransitionMotion } from './routeTransitionMotion'

describe('RouteTransition', () => {
  it('uses a short translated entrance only when motion is allowed', () => {
    const motion = getRouteTransitionMotion(false)

    expect(motion.initial).toEqual({ opacity: 0, y: 8 })
    expect(motion.animate).toEqual({ opacity: 1, y: 0 })
    expect(motion.exit).toEqual({ opacity: 0, y: -4 })
    expect(motion.transition.duration).toBeGreaterThanOrEqual(0.16)
    expect(motion.transition.duration).toBeLessThanOrEqual(0.22)
  })

  it('removes all translation when reduced motion is requested', () => {
    const motion = getRouteTransitionMotion(true)

    expect(motion.initial).toEqual({ opacity: 0 })
    expect(motion.animate).toEqual({ opacity: 1 })
    expect(motion.exit).toEqual({ opacity: 0 })
    expect(JSON.stringify(motion)).not.toContain('"y"')
  })

  it('keys only the outlet wrapper by React Router location key', async () => {
    const { rerender } = render(
      <RouteTransition locationKey="entry-one">
        <p>First route</p>
      </RouteTransition>,
    )
    rerender(
      <RouteTransition locationKey="entry-two">
        <p>Second route</p>
      </RouteTransition>,
    )

    await waitFor(() => {
      expect(screen.getByTestId('route-transition')).toHaveAttribute(
        'data-route-key',
        'entry-two',
      )
    })
    expect(screen.getByTestId('route-transition')).toHaveTextContent(
      'Second route',
    )
  })
})
