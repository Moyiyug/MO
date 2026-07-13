import { render, screen, waitFor } from '@testing-library/react'
import {
  createMemoryRouter,
  RouterProvider,
  type RouteObject,
} from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { appRoutes } from './router'

async function expectRedirect(from: string, to: string) {
  const router = createMemoryRouter(appRoutes, { initialEntries: [from] })

  await waitFor(() => {
    expect(router.state.location.pathname).toBe(to)
  }, { timeout: 3_000 })

  router.dispose()
}

function findRoute(routes: RouteObject[], id: string): RouteObject {
  for (const route of routes) {
    if (route.id === id) return route
    if (route.children) {
      const child = findRoute(route.children, id)
      if (child.id === id) return child
    }
  }

  return {}
}

function findPath(routes: RouteObject[], path: string): RouteObject | undefined {
  for (const route of routes) {
    if (route.path === path) return route
    const child = route.children ? findPath(route.children, path) : undefined
    if (child) return child
  }
}

describe('object router redirects', () => {
  it.each([
    ['/', '/agent/new'],
    ['/history', '/tasks'],
    ['/tasks/task%2F1/report/full', '/tasks/task%2F1/report'],
    ['/tasks/task%2F1/report/data', '/tasks/task%2F1/artifacts'],
    ['/tasks/task%2F1/report/evidence', '/tasks/task%2F1/evidence'],
    [
      '/tasks/task%2F1/report/sections/decision%2Fpath',
      '/tasks/task%2F1/report/decision%2Fpath',
    ],
    [
      '/tasks/task%2F1/report/sections/decision%2Fpath/data',
      '/tasks/task%2F1/artifacts',
    ],
  ])('redirects %s to %s', async (from, to) => {
    await expectRedirect(from, to)
  })
})

describe('workspace route boundaries', () => {
  it('mounts real Agent route components instead of planned placeholders', () => {
    expect(findPath(appRoutes, 'new')?.Component?.name).toBe('AgentNewRoute')
    expect(findPath(appRoutes, ':conversationId')?.Component?.name).toBe('AgentConversationRoute')
  })
  it.each([
    ['agent-workspace', 'Agent'],
    ['task-workspace', 'Task'],
  ])('renders the %s error boundary independently', async (routeId, label) => {
    const workspaceRoute = findRoute(appRoutes, routeId)
    expect(workspaceRoute.errorElement, `${label} boundary`).toBeDefined()

    const router = createMemoryRouter(
      [
        {
          path: '/',
          loader: () => {
            throw new Response('private route failure', { status: 404 })
          },
          element: <p>Workspace content</p>,
          errorElement: workspaceRoute.errorElement,
        },
      ],
      { initialEntries: ['/'] },
    )

    render(<RouterProvider router={router} />)

    expect(await screen.findByText('没有找到这个页面')).toBeInTheDocument()
    expect(screen.queryByText('private route failure')).not.toBeInTheDocument()
    router.dispose()
  })

  it('does not share a single boundary element between Agent and Task routes', () => {
    const agentBoundary = findRoute(appRoutes, 'agent-workspace').errorElement
    const taskBoundary = findRoute(appRoutes, 'task-workspace').errorElement

    expect(agentBoundary).toBeDefined()
    expect(taskBoundary).toBeDefined()
    expect(agentBoundary).not.toBe(taskBoundary)
  })
})
