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
import { TaskCreateRoute } from './routes/TaskCreateRoute'
import { TaskArtifactsRoute } from './routes/TaskArtifactsRoute'
import { TaskEvidenceRoute } from './routes/TaskEvidenceRoute'
import { TaskListRoute } from './routes/TaskListRoute'
import { TaskPlanRoute } from './routes/TaskPlanRoute'
import { TaskWorkflowRoute } from './routes/TaskWorkflowRoute'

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
            Component: TaskListRoute,
          },
          {
            path: 'new',
            Component: TaskCreateRoute,
          },
          {
            path: ':taskId',
            Component: TaskLayout,
            children: [
              { index: true, loader: taskCanonicalLoader },
              {
                path: 'plan',
                Component: TaskPlanRoute,
              },
              {
                path: 'workflow',
                Component: TaskWorkflowRoute,
              },
              { path: 'artifacts', Component: TaskArtifactsRoute },
              { path: 'evidence', Component: TaskEvidenceRoute },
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
