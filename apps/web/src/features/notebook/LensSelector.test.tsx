import { useState } from 'react'
import '@/styles/m3.css'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { Lens } from '@/types/learningPreferences'

import { LensSelector } from './LensSelector'
import { LENS_OPTIONS } from './lens'

function Controlled({
  initial = 'engineering' as Lens | null,
  disabled = false,
  error,
  onDismiss,
}: {
  initial?: Lens | null
  disabled?: boolean
  error?: string | null
  onDismiss?: () => void
}) {
  const [value, setValue] = useState<Lens | null>(initial)
  return <LensSelector value={value} onChange={setValue} disabled={disabled} error={error} onDismiss={onDismiss} />
}

describe('LensSelector', () => {
  it('shows the three lenses with their descriptions and no ranking', () => {
    render(<Controlled />)
    const group = screen.getByRole('radiogroup', { name: '关注视角' })
    expect(group).toBeInTheDocument()
    for (const option of LENS_OPTIONS) {
      expect(screen.getByRole('radio', { name: option.label })).toBeInTheDocument()
      expect(screen.getByText(option.description)).toBeInTheDocument()
    }
    expect(screen.getByRole('radio', { name: '工程思路' })).toBeChecked()
    expect(group.textContent).not.toMatch(/推荐|最佳|高级|初级/)
  })

  it('moves with arrows, Home, and End, and returns focus on Escape', () => {
    const trigger = document.createElement('button')
    trigger.textContent = '关注'
    document.body.append(trigger)
    const onDismiss = vi.fn(() => trigger.focus())
    render(<Controlled onDismiss={onDismiss} />)

    const engineering = screen.getByRole('radio', { name: '工程思路' })
    engineering.focus()
    fireEvent.keyDown(engineering, { key: 'ArrowRight' })
    const balanced = screen.getByRole('radio', { name: '均衡' })
    expect(balanced).toBeChecked()
    expect(balanced).toHaveFocus()

    fireEvent.keyDown(balanced, { key: 'End' })
    const implementation = screen.getByRole('radio', { name: '实现细节' })
    expect(implementation).toBeChecked()
    expect(implementation).toHaveFocus()

    fireEvent.keyDown(implementation, { key: 'Home' })
    expect(screen.getByRole('radio', { name: '工程思路' })).toBeChecked()

    fireEvent.keyDown(screen.getByRole('radio', { name: '工程思路' }), { key: 'Escape' })
    expect(onDismiss).toHaveBeenCalledOnce()
    expect(trigger).toHaveFocus()
    trigger.remove()
  })

  it('does not change a disabled value and exposes an error', () => {
    const onChange = vi.fn()
    render(<LensSelector value="balanced" onChange={onChange} disabled error="这一项现在不能改" />)
    const balanced = screen.getByRole('radio', { name: '均衡' })
    expect(balanced).toBeDisabled()
    fireEvent.click(screen.getByRole('radio', { name: '实现细节' }))
    fireEvent.keyDown(balanced, { key: 'ArrowLeft' })
    expect(onChange).not.toHaveBeenCalled()
    expect(screen.getByRole('alert')).toHaveTextContent('这一项现在不能改')
    expect(screen.getByRole('radiogroup')).toHaveAttribute('aria-invalid', 'true')
  })

  it('wraps inside a narrow container', () => {
    render(
      <div style={{ width: 390 }}>
        <Controlled />
      </div>,
    )
    const group = screen.getByRole('radiogroup')
    expect(group.className).toContain('m3-lens')
    expect(getComputedStyle(group).flexWrap).toBe('wrap')
  })
})
