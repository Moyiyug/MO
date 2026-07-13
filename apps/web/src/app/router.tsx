import {
  createBrowserRouter,
  redirect,
  type RouteObject,
} from 'react-router-dom'

import { AgentLayout } from './layouts/AgentLayout'
import { GlobalShell } from './layouts/GlobalShell'
import { TaskLayout } from './layouts/TaskLayout'
import { taskCanonicalLoader } from './routeLoaders'
import { routePaths } from './routePaths'
import {
  createLegacyRedirect,
  requireRouteParam,
} from './routes/LegacyRedirect'
import { PlannedRoutePage } from './routes/PlannedRoutePage'
import { AgentConversationRoute } from './routes/AgentConversationRoute'
import { AgentNewRoute } from './routes/AgentNewRoute'
import { RouteErrorPage } from './routes/RouteErrorPage'
import { RoutePendingPage } from './routes/RoutePendingPage'

const taskIdFrom = (params: Record<string, string | undefined>) =>
  requireRouteParam(params, 'taskId')

const sectionKeyFrom = (params: Record<string, string | undefined>) =>
  requireRouteParam(params, 'sectionKey')

const notFoundLoader = () => {
  throw new Response('Route not found', { status: 404 })
}

export const appRoutes: RouteObject[] = [
  {
    id: 'global-shell',
    path: '/',
    Component: GlobalShell,
    errorElement: <RouteErrorPage />,
    HydrateFallback: RoutePendingPage,
    children: [
      {
        index: true,
        loader: () => redirect(routePaths.agent.new()),
      },
      {
        path: 'welcome',
        Component: PlannedRoutePage,
      },
      {
        id: 'agent-workspace',
        path: 'agent',
        Component: AgentLayout,
        errorElement: <RouteErrorPage />,
        HydrateFallback: RoutePendingPage,
        children: [
          { path: 'new', Component: AgentNewRoute },
          { path: ':conversationId', Component: AgentConversationRoute },
        ],
      },
      {
        id: 'task-workspace',
        path: 'tasks',
        errorElement: <RouteErrorPage />,
        HydrateFallback: RoutePendingPage,
        children: [
          {
            index: true,
            lazy: async () => {
              const { HistoryPage } = await import('@/pages/HistoryPage')
              return { Component: HistoryPage }
            },
          },
          {
            path: 'new',
            lazy: async () => {
              const { TaskCreatePage } = await import('@/pages/TaskCreatePage')
              return { Component: TaskCreatePage }
            },
          },
          {
            path: ':taskId',
            Component: TaskLayout,
            children: [
              { index: true, loader: taskCanonicalLoader },
              {
                path: 'plan',
                lazy: async () => {
                  const { PlanReviewPage } = await import('@/pages/PlanReviewPage')
                  return { Component: PlanReviewPage }
                },
              },
              {
                path: 'workflow',
                lazy: async () => {
                  const { WorkflowPage } = await import('@/pages/WorkflowPage')
                  return { Component: WorkflowPage }
                },
              },
              { path: 'artifacts', Component: PlannedRoutePage },
              { path: 'evidence', Component: PlannedRoutePage },
              {
                path: 'comparison',
                lazy: async () => {
                  const { ComparisonPage } = await import('@/pages/ComparisonPage')
                  return { Component: ComparisonPage }
                },
              },
              {
                path: 'report',
                lazy: async () => {
                  const { ReportPage } = await import('@/pages/ReportPage')
                  return { Component: ReportPage }
                },
              },
              {
                path: 'report/:sectionKey',
                lazy: async () => {
                  const { ReportPage } = await import('@/pages/ReportPage')
                  return { Component: ReportPage }
                },
              },
              {
                path: 'report/full',
                loader: createLegacyRedirect((params) =>
                  routePaths.tasks.section(taskIdFrom(params), 'report'),
                ),
              },
              {
                path: 'report/data',
                loader: createLegacyRedirect((params) =>
                  routePaths.tasks.section(taskIdFrom(params), 'artifacts'),
                ),
              },
              {
                path: 'report/evidence',
                loader: createLegacyRedirect((params) =>
                  routePaths.tasks.section(taskIdFrom(params), 'evidence'),
                ),
              },
              {
                path: 'report/sections/:sectionKey',
                loader: createLegacyRedirect((params) =>
                  routePaths.tasks.reportSection(
                    taskIdFrom(params),
                    sectionKeyFrom(params),
                  ),
                ),
              },
              {
                path: 'report/sections/:sectionKey/data',
                loader: createLegacyRedirect((params) =>
                  routePaths.tasks.section(taskIdFrom(params), 'artifacts'),
                ),
              },
            ],
          },
        ],
      },
      {
        path: 'history',
        loader: createLegacyRedirect(() => routePaths.tasks.list()),
      },
      {
        path: 'settings',
        Component: PlannedRoutePage,
      },
      {
        path: '*',
        loader: notFoundLoader,
      },
    ],
  },
]

export const router = createBrowserRouter(appRoutes)
