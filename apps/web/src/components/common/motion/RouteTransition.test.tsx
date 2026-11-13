import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { Link, MemoryRouter, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import {
  RouteTransition,
} from './RouteTransition'
import { getRouteTransitionMotion } from './routeTransitionMotion'

describe('RouteTransition', () => {
  it('keeps input typed as soon as a destination becomes interactive', async () => {
    function Shell() {
      return <RouteTransition locationKey={useLocation().key}><Outlet /></RouteTransition>
    }

    render(
      <MemoryRouter initialEntries={['/start']}>
        <Routes>
          <Route element={<Shell />}>
            <Route path="/start" element={<Link to="/history">全部历史</Link>} />
            <Route path="/history" element={<input aria-label="搜索开题" />} />
          </Route>
        </Routes>
      </MemoryRouter>,
    )
    const previousKey = screen.getByTestId('route-transition').getAttribute('data-route-key')
    fireEvent.click(screen.getByRole('link', { name: '全部历史' }))
    const input = screen.getByRole('textbox', { name: '搜索开题' })
    fireEvent.change(input, { target: { value: '图谱' } })
    await waitFor(() => expect(screen.getByTestId('route-transition').getAttribute('data-route-key')).not.toBe(previousKey))
    expect(screen.getByRole('textbox', { name: '搜索开题' })).toHaveValue('图谱')
  })

  it('uses a short translated entrance only when motion is allowed', () => {
    const motion = getRouteTransitionMotion(false)

    expect(motion.initial).toEqual({ opacity: 0, y: 8 })
    expect(motion.animate).toEqual({ opacity: 1, y: 0 })
    expect(motion.transition.duration).toBeGreaterThanOrEqual(0.16)
    expect(motion.transition.duration).toBeLessThanOrEqual(0.22)
  })

  it('removes all translation when reduced motion is requested', () => {
    const motion = getRouteTransitionMotion(true)

    expect(motion.initial).toEqual({ opacity: 0 })
    expect(motion.animate).toEqual({ opacity: 1 })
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
