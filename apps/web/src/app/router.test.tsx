import { render, screen } from '@testing-library/react'
import {
  createMemoryRouter,
  createStaticHandler,
  RouterProvider,
  type RouteObject,
} from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { appRoutes } from './router'

async function expectRedirect(from: string, to: string) {
  const handler = createStaticHandler(appRoutes)
  const result = await handler.query(new Request(`http://localhost${from}`))

  expect(result).toBeInstanceOf(Response)
  expect((result as Response).status).toBe(302)
  expect((result as Response).headers.get('Location')).toBe(to)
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

function findChildPath(
  routes: RouteObject[],
  parentId: string,
  path: string | undefined,
): RouteObject | undefined {
  return findRoute(routes, parentId).children?.find((route) => route.path === path)
}

function flattenRoutes(routes: RouteObject[]): RouteObject[] {
  return routes.flatMap((route) => [
    route,
    ...flattenRoutes(route.children ?? []),
  ])
}

describe('object router redirects', () => {
  it('gives every loader leaf a render boundary while it resolves', () => {
    const emptyLoaderLeaves = flattenRoutes(appRoutes)
      .filter((route) => route.loader && !route.children?.length)
      .filter(
        (route) => !route.Component && route.element === undefined && !route.lazy,
      )
      .map((route) => route.id ?? route.path ?? (route.index ? '<index>' : '<route>'))

    expect(emptyLoaderLeaves).toEqual([])
  })

  it.each([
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

describe('welcome index', () => {
  it('renders the welcome page at / instead of redirecting', () => {
    const shell = findRoute(appRoutes, 'global-shell')
    const index = shell.children?.find((route) => route.index)
    const welcome = findChildPath(appRoutes, 'global-shell', 'welcome')

    expect(index?.loader).toBeUndefined()
    expect(index?.Component).toBeUndefined()
    expect(index?.lazy).toBe(welcome?.lazy)
    expect(index?.lazy).toBeTypeOf('function')
  })
})

describe('workspace route boundaries', () => {
  it.each([
    ['global-shell', 'welcome'],
    ['agent-workspace', 'new'],
    ['agent-workspace', ':conversationId'],
    ['task-workspace', undefined],
    ['task-workspace', 'new'],
    ['task-detail', 'plan'],
    ['task-detail', 'workflow'],
    ['task-detail', 'artifacts'],
    ['task-detail', 'evidence'],
    ['task-detail', 'comparison'],
    ['task-detail', 'basis'],
    ['task-detail', 'report'],
    ['task-detail', 'report/:sectionKey'],
    ['global-shell', 'settings'],
  ])('lazy loads the canonical %s / %s work surface', (parentId, path) => {
    const route = findChildPath(appRoutes, parentId, path)

    expect(route?.lazy).toBeTypeOf('function')
    expect(route?.Component).toBeUndefined()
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
