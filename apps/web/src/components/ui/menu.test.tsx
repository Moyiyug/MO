import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { Menu } from './menu'

function rect(top: number, left: number, width: number, height: number): DOMRect {
  return { top, left, width, height, right: left + width, bottom: top + height, x: left, y: top, toJSON: () => ({}) } as DOMRect
}

function setup(onDelete = vi.fn()) {
  render(
    <ul style={{ overflow: 'hidden' }} data-testid="list">
      <li style={{ overflow: 'hidden' }}>
        <Menu
          label="笔记操作"
          items={[
            { key: 'rename', label: '重命名', onSelect: vi.fn() },
            { key: 'delete', label: '删除', danger: true, confirm: { text: '删除「新笔记」？', confirmLabel: '删除' }, onSelect: onDelete },
          ]}
          trigger={(props) => <button type="button" aria-label="更多操作" {...props}>⋮</button>}
        />
      </li>
    </ul>,
  )
  return onDelete
}

afterEach(() => vi.restoreAllMocks())

describe('Menu', () => {
  it('portals to <body> so a clipping row or scroll list cannot hide it', async () => {
    setup()
    await userEvent.click(screen.getByRole('button', { name: '更多操作' }))
    const menu = screen.getByRole('menu')
    expect(screen.getByTestId('list')).not.toContainElement(menu)
    expect(menu.parentElement).toBe(document.body)
    expect(menu).toHaveClass('is-floating')
    expect(menu.style.position).toBe('fixed')
  })

  it('flips above the trigger near the bottom of the viewport', async () => {
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(120)
    vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(176)
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(rect(window.innerHeight - 40, 300, 32, 32))
    setup()
    await userEvent.click(screen.getByRole('button', { name: '更多操作' }))
    const menu = screen.getByRole('menu')
    expect(menu).toHaveAttribute('data-side', 'top')
    expect(parseFloat(menu.style.top)).toBe(window.innerHeight - 40 - 6 - 120)
    expect(parseFloat(menu.style.left)).toBe(332 - 176)
  })

  it('opens below when there is room', async () => {
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(120)
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(rect(100, 300, 32, 32))
    setup()
    await userEvent.click(screen.getByRole('button', { name: '更多操作' }))
    expect(screen.getByRole('menu')).toHaveAttribute('data-side', 'bottom')
    expect(parseFloat(screen.getByRole('menu').style.top)).toBe(138)
  })

  it('closes on Escape and on an outside click, but not on a click inside', async () => {
    setup()
    const trigger = screen.getByRole('button', { name: '更多操作' })
    await userEvent.click(trigger)
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    expect(trigger).toHaveAttribute('aria-expanded', 'false')

    await userEvent.click(trigger)
    fireEvent.pointerDown(screen.getByRole('menu'))
    expect(screen.getByRole('menu')).toBeInTheDocument()
    fireEvent.pointerDown(document.body)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('asks before deleting and runs the action only after confirming', async () => {
    const onDelete = setup()
    await userEvent.click(screen.getByRole('button', { name: '更多操作' }))
    await userEvent.click(screen.getByRole('menuitem', { name: '删除' }))
    expect(onDelete).not.toHaveBeenCalled()
    expect(screen.getByRole('group', { name: '删除「新笔记」？' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '取消' }))
    expect(onDelete).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('menuitem', { name: '删除' }))
    await userEvent.click(screen.getByRole('button', { name: '删除' }))
    expect(onDelete).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('renders in place inside a modal dialog', async () => {
    render(
      <div role="dialog" data-testid="dlg">
        <Menu label="导出" items={[{ key: 'md', label: 'Markdown' }]} trigger={(props) => <button type="button" {...props}>导出</button>} />
      </div>,
    )
    await userEvent.click(screen.getByRole('button', { name: '导出' }))
    expect(screen.getByTestId('dlg')).toContainElement(screen.getByRole('menu'))
  })
})

it('opens and navigates a portal menu from the keyboard and returns focus on Escape', () => {
  render(
    <Menu label="对话设置" items={[
      { key: 'settings', label: '学习设置' },
      { key: 'disabled', label: '不可用', disabled: true },
      { key: 'archive', label: '归档' },
    ]} trigger={(props) => <button type="button" {...props}>对话设置</button>} />,
  )
  const trigger = screen.getByRole('button', { name: '对话设置' })
  trigger.focus()
  fireEvent.keyDown(trigger, { key: 'ArrowDown' })
  const settings = screen.getByRole('menuitem', { name: '学习设置' })
  const archive = screen.getByRole('menuitem', { name: '归档' })
  expect(settings).toHaveFocus()
  fireEvent.keyDown(settings, { key: 'ArrowDown' })
  expect(archive).toHaveFocus()
  fireEvent.keyDown(archive, { key: 'Escape' })
  expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  expect(trigger).toHaveFocus()
})

it('places confirmation focus on cancel and requires the explicit destructive action', () => {
  const remove = vi.fn()
  render(
    <Menu label="对象操作" items={[
      { key: 'delete', label: '删除', onSelect: remove, confirm: { text: '删除这个笔记？', confirmLabel: '确认删除' } },
    ]} trigger={(props) => <button type="button" {...props}>对象操作</button>} />,
  )
  const trigger = screen.getByRole('button', { name: '对象操作' })
  fireEvent.click(trigger)
  fireEvent.click(screen.getByRole('menuitem', { name: '删除' }))
  expect(screen.getByRole('button', { name: '取消' })).toHaveFocus()
  expect(remove).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '确认删除' }))
  expect(remove).toHaveBeenCalledOnce()
  expect(trigger).toHaveFocus()
})

it.each([false, true])('closes the regular menu without canceling Tab navigation (shift: %s)', (shiftKey) => {
  setup()
  const trigger = screen.getByRole('button', { name: '更多操作' })
  fireEvent.keyDown(trigger, { key: 'ArrowDown' })
  const item = screen.getByRole('menuitem', { name: '重命名' })
  expect(item).toHaveFocus()
  expect(fireEvent.keyDown(item, { key: 'Tab', shiftKey })).toBe(true)
  expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  expect(trigger).toHaveFocus()
})

it.each([false, true])('closes the confirmation on tabbing out (shift: %s)', async (shift) => {
  const user = userEvent.setup()
  const remove = vi.fn()
  render(
    <>
      <button type="button">前一个入口</button>
      <Menu label="对象操作" items={[
        { key: 'delete', label: '删除', onSelect: remove, confirm: { text: '删除这个笔记？', confirmLabel: '确认删除' } },
      ]} trigger={(props) => <button type="button" {...props}>对象操作</button>} />
      <button type="button">后一个入口</button>
    </>,
  )
  await user.click(screen.getByRole('button', { name: '对象操作' }))
  await user.keyboard('{Enter}')
  expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  expect(screen.getByRole('group', { name: '删除这个笔记？' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '取消' })).toHaveFocus()

  if (!shift) {
    await user.tab()
    expect(screen.getByRole('button', { name: '确认删除' })).toHaveFocus()
  }
  await user.tab({ shift })
  expect(screen.queryByRole('group', { name: '删除这个笔记？' })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: '对象操作' })).toHaveFocus()
  await user.tab({ shift })
  expect(screen.getByRole('button', { name: shift ? '前一个入口' : '后一个入口' })).toHaveFocus()
  expect(remove).not.toHaveBeenCalled()
})
