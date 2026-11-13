import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useRef, useState } from 'react'
import { expect, it } from 'vitest'

import { Dialog, DialogContent, DialogDescription, DialogTitle } from './dialog'

it('returns keyboard focus to an external opener when a controlled dialog closes', async () => {
  function ControlledDialog() {
    const [open, setOpen] = useState(false)
    const opener = useRef<HTMLButtonElement>(null)
    return (
      <>
        <button ref={opener} type="button" onClick={() => setOpen(true)}>打开设置</button>
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogContent returnFocusRef={opener}>
            <DialogTitle>设置</DialogTitle>
            <DialogDescription>这个笔记本的设置</DialogDescription>
          </DialogContent>
        </Dialog>
      </>
    )
  }
  render(<ControlledDialog />)
  const trigger = screen.getByRole('button', { name: '打开设置' })
  trigger.focus()
  fireEvent.click(trigger)
  const close = screen.getByRole('button', { name: '关闭' })
  expect(close).toHaveFocus()
  fireEvent.keyDown(close, { key: 'Escape' })
  await waitFor(() => expect(trigger).toHaveFocus())
})
