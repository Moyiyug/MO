import { act, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { expect, it } from 'vitest'

import { Segmented } from './segmented'

it('keeps one tab stop and moves focus and selection together on arrow keys', () => {
  function Modes() {
    const [value, setValue] = useState('chat')
    return (
      <Segmented ariaLabel="学习方式" value={value} onChange={setValue} options={[
        { value: 'chat', label: '对话' },
        { value: 'guided', label: '引导学习' },
      ]} />
    )
  }
  render(<Modes />)
  const chat = screen.getByRole('radio', { name: '对话' })
  const guided = screen.getByRole('radio', { name: '引导学习' })

  expect(guided).toHaveAttribute('tabindex', '-1')
  act(() => chat.focus())
  fireEvent.keyDown(chat, { key: 'ArrowDown' })
  expect(guided).toHaveFocus()
  expect(guided).toHaveAttribute('aria-checked', 'true')
  expect(chat).toHaveAttribute('tabindex', '-1')

  fireEvent.keyDown(guided, { key: 'ArrowRight' })
  expect(chat).toHaveFocus()
  expect(chat).toHaveAttribute('aria-checked', 'true')
})
