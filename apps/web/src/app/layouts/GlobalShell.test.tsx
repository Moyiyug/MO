import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {
  createMemoryRouter,
  Link,
  MemoryRouter,
  RouterProvider,
} from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import styles from '../../index.css?raw'
import { RouteErrorPage } from '../routes/RouteErrorPage'
import { RoutePendingPage } from '../routes/RoutePendingPage'
import { GlobalShell } from './GlobalShell'

describe('GlobalShell', () => {
  it('provides canonical global navigation and renders the active route outlet', () => {
    const router = createMemoryRouter(
      [
        {
          element: <GlobalShell />,
          children: [{ path: '/welcome', element: <p>Welcome route content</p> }],
        },
      ],
      { initialEntries: ['/welcome'] },
    )

    render(<RouterProvider router={router} />)

    expect(screen.getByRole('link', { name: 'MO' })).toHaveAttribute(
      'href',
      '/welcome',
    )
    expect(screen.getByRole('link', { name: '笔记本' })).toHaveAttribute(
      'href',
      '/agent',
    )
    expect(screen.getByRole('link', { name: '研究任务' })).toHaveAttribute(
      'href',
      '/tasks',
    )
    expect(screen.getByRole('link', { name: '设置' })).toHaveAttribute(
      'href',
      '/settings',
    )
    expect(screen.getByText('Welcome route content')).toBeInTheDocument()
    expect(document.querySelectorAll('main')).toHaveLength(1)
    expect(screen.getByRole('main')).toHaveClass(
      'min-h-0',
      'min-w-0',
      'overflow-y-auto',
      'overflow-x-hidden',
    )
    const shell = screen.getByText('Welcome route content').closest('.mo-shell')
    expect(shell).toHaveClass(
      'h-[100svh]', 'grid-cols-[80px_minmax(0,1fr)]',
    )
    expect(shell).not.toHaveClass('overflow-hidden')

    expect(screen.getByTestId('route-transition')).toHaveAttribute('data-route-key', '/welcome')
  })

  it('keeps the shell and header mounted while only the outlet transitions', async () => {
    const user = userEvent.setup()
    const router = createMemoryRouter(
      [
        {
          element: <GlobalShell />,
          children: [
            {
              path: '/first',
              element: <Link to="/second">Open second route</Link>,
            },
            { path: '/second', element: <p>Second route content</p> },
          ],
        },
      ],
      { initialEntries: ['/first'] },
    )

    render(<RouterProvider router={router} />)
    const header = screen.getByRole('banner')
    const brand = screen.getByRole('link', { name: 'MO' })
    const firstTransition = screen.getByTestId('route-transition')
    const firstRouteKey = firstTransition.getAttribute('data-route-key')
    expect(firstRouteKey).toBeTruthy()

    await user.click(screen.getByRole('link', { name: 'Open second route' }))

    expect(await screen.findByText('Second route content')).toBeInTheDocument()
    expect(screen.getByRole('banner')).toBe(header)
    expect(screen.getByRole('link', { name: 'MO' })).toBe(brand)
    await waitFor(() => {
      expect(screen.getByTestId('route-transition')).not.toHaveAttribute(
        'data-route-key',
        firstRouteKey,
      )
    })
  })

  it('keeps the current page and its state mounted during query and anchor navigation', async () => {
    const user = userEvent.setup()
    const router = createMemoryRouter([
      { element: <GlobalShell />, children: [{ path: '/repro', element: <>
        <input aria-label="Draft" />
        <Link to="?view=history">History</Link>
        <Link to="?view=history#details">Details</Link>
      </> }] },
    ], { initialEntries: ['/repro'] })
    render(<RouterProvider router={router} />)
    const transition = screen.getByTestId('route-transition')
    const draft = screen.getByRole('textbox', { name: 'Draft' })
    await user.type(draft, 'research notes')

    await user.click(screen.getByRole('link', { name: 'History' }))
    expect(router.state.location.search).toBe('?view=history')
    expect(screen.getByTestId('route-transition')).toBe(transition)
    await user.click(screen.getByRole('link', { name: 'Details' }))
    expect(router.state.location.hash).toBe('#details')
    expect(screen.getByTestId('route-transition')).toBe(transition)
    expect(screen.getByRole('textbox', { name: 'Draft' })).toBe(draft)
    expect(draft).toHaveValue('research notes')
  })

  it('publishes the shared readable-workbench token contract', () => {
    expect(styles).toContain('--mo-ink:')
    expect(styles).toContain('--mo-paper:')
    expect(styles).toContain('--mo-blueprint-blue:')
    expect(styles).toContain('--mo-electric-cyan:')
    expect(styles).toContain('--mo-line:')
    expect(styles).toContain('--mo-status-pending:')
    expect(styles).toContain('--mo-status-running:')
    expect(styles).toContain('--mo-status-waiting:')
    expect(styles).toContain('--mo-status-completed:')
    expect(styles).toContain('--mo-status-failed:')
    expect(styles).toContain('--mo-status-skipped:')
    expect(styles).toContain('--mo-motion-fast:')
    expect(styles).toContain('--mo-motion-route:')
    expect(styles).toContain('--mo-motion-slow:')
    expect(styles).toContain('--mo-clip-cut-sm:')
    expect(styles).toContain('--mo-clip-cut-lg:')
  })

  it('provides compact mobile labels without changing canonical destinations', () => {
    render(
      <MemoryRouter>
        <GlobalShell />
      </MemoryRouter>,
    )

    const tasks = screen.getByRole('link', { name: '研究任务' })
    expect(tasks.querySelector('.mo-nav-long')).toHaveTextContent('研究任务')
    expect(tasks.querySelector('.mo-nav-short')).toHaveTextContent('任务')
    expect(styles).toContain('overflow-x: hidden')
    expect(styles).toContain('max-width: 100%')
    expect(styles).not.toContain('overflow-x: clip')
    expect(styles).not.toContain('.mo-global-header nav a:last-child { display: none; }')
    expect(styles).not.toContain('.mo-global-header nav { flex-wrap: nowrap;')
    expect(styles).toContain('flex: 1 1 auto')
    expect(styles).toContain('flex: 1 1 0')
  })
})

describe('route boundaries', () => {
  it.each([
    [404, '没有找到这个页面'],
    [409, '当前状态暂时无法继续'],
  ])('maps a %s route response to safe recovery copy', async (status, message) => {
    const router = createMemoryRouter(
      [
        {
          path: '/',
          loader: () => {
            throw new Response('internal route detail', { status })
          },
          element: <p>Route content</p>,
          errorElement: <RouteErrorPage />,
        },
      ],
      { initialEntries: ['/'] },
    )

    render(<RouterProvider router={router} />)

    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(screen.queryByText('internal route detail')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: '前往 Agent' })).toHaveAttribute(
      'href',
      '/agent/new',
    )
    expect(screen.getByRole('link', { name: '查看研究任务' })).toHaveAttribute(
      'href',
      '/tasks',
    )
  })

  it('does not expose generic route error details', async () => {
    const router = createMemoryRouter(
      [
        {
          path: '/',
          loader: () => {
            throw new Error('C:\\private\\token=secret')
          },
          element: <p>Route content</p>,
          errorElement: <RouteErrorPage />,
        },
      ],
      { initialEntries: ['/'] },
    )

    render(<RouterProvider router={router} />)

    expect(await screen.findByText('页面暂时无法加载')).toBeInTheDocument()
    expect(screen.queryByText(/private|secret|token=/i)).not.toBeInTheDocument()
  })

  it('announces route loading without claiming completion', () => {
    render(<RoutePendingPage delayMs={0} />)

    expect(screen.getByRole('status')).toHaveTextContent('正在加载工作区')
  })

  it('does not flash the loading notice on fast loads', async () => {
    render(<RoutePendingPage delayMs={50} />)

    expect(screen.getByRole('status')).not.toHaveTextContent('正在加载工作区')
    expect(await screen.findByText('正在加载工作区')).toBeInTheDocument()
  })
})
