import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom'
import { useEffect } from 'react'
import { describe, expect, it, vi } from 'vitest'

import { GlobalShell } from '@/app/layouts/GlobalShell'

import {
  RouteTransition,
} from './RouteTransition'
import { getRouteTransitionMotion } from './routeTransitionMotion'

describe('RouteTransition', () => {
  it('keeps input typed as soon as a destination becomes interactive', async () => {
    const mounted = vi.fn()
    function Destination() {
      useEffect(() => { mounted() }, [])
      return <input aria-label="搜索开题" />
    }
    render(
      <MemoryRouter initialEntries={['/start']}>
        <Routes>
          <Route element={<GlobalShell />}>
            <Route path="/start" element={<Link to="/history">全部历史</Link>} />
            <Route path="/history" element={<Destination />} />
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
    expect(mounted).toHaveBeenCalledTimes(1)
    expect(screen.getAllByTestId('route-transition')).toHaveLength(1)
  })

  it('retains the same input node across query and anchor changes', async () => {
    render(<MemoryRouter initialEntries={['/history']}><Routes><Route element={<GlobalShell />}><Route path="/history" element={<><input aria-label="搜索开题" /><Link to="?filter=all">筛选</Link><Link to="?filter=all#results">定位</Link></>} /></Route></Routes></MemoryRouter>)
    const input = screen.getByRole('textbox', { name: '搜索开题' })
    fireEvent.change(input, { target: { value: '图谱' } })
    fireEvent.click(screen.getByRole('link', { name: '筛选' }))
    expect(screen.getByRole('textbox', { name: '搜索开题' })).toBe(input)
    fireEvent.click(screen.getByRole('link', { name: '定位' }))
    expect(screen.getByRole('textbox', { name: '搜索开题' })).toBe(input)
    expect(input).toHaveValue('图谱')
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

  it('keys only the outlet wrapper by the supplied page identity', async () => {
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
