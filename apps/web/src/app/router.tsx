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
import { RouteErrorPage } from './routes/RouteErrorPage'
import { SettingsLayout } from './routes/SettingsLayout'
import { RoutePendingPage } from './routes/RoutePendingPage'

const taskIdFrom = (params: Record<string, string | undefined>) =>
  requireRouteParam(params, 'taskId')

const sectionKeyFrom = (params: Record<string, string | undefined>) =>
  requireRouteParam(params, 'sectionKey')

const notFoundLoader = () => {
  throw new Response('Route not found', { status: 404 })
}

const lazyNotebookListRoute = async () => ({
  Component: (await import('./routes/NotebookListRoute')).NotebookListRoute,
})

const lazyAgentNewRoute = async () => ({
  Component: (await import('./routes/AgentNewRoute')).AgentNewRoute,
})

const lazyProposalListRoute = async () => ({
  Component: (await import('./routes/ProposalListRoute')).ProposalListRoute,
})

const lazyProposalHistoryRoute = async () => ({
  Component: (await import('./routes/ProposalHistoryRoute')).ProposalHistoryRoute,
})

const lazyReproRoute = async () => ({
  Component: (await import('./routes/ReproRoute')).ReproRoute,
})

const lazyWelcomeRoute = async () => ({
  Component: (await import('./routes/WelcomeRoute')).WelcomeRoute,
})

const lazyAgentConversationRoute = async () => ({
  Component: (await import('./routes/AgentConversationRoute'))
    .AgentConversationRoute,
})

const lazyProposalConversationRoute = async () => ({
  Component: (await import('./routes/ProposalConversationRoute'))
    .ProposalConversationRoute,
})

const lazyTaskListRoute = async () => ({
  Component: (await import('./routes/TaskListRoute')).TaskListRoute,
})

const lazyTaskCreateRoute = async () => ({
  Component: (await import('./routes/TaskCreateRoute')).TaskCreateRoute,
})

const lazyTaskPlanRoute = async () => ({
  Component: (await import('./routes/TaskPlanRoute')).TaskPlanRoute,
})

const lazyTaskWorkflowRoute = async () => ({
  Component: (await import('./routes/TaskWorkflowRoute')).TaskWorkflowRoute,
})

const lazyTaskArtifactsRoute = async () => ({
  Component: (await import('./routes/TaskArtifactsRoute')).TaskArtifactsRoute,
})

const lazyTaskEvidenceRoute = async () => ({
  Component: (await import('./routes/TaskEvidenceRoute')).TaskEvidenceRoute,
})

const lazyTaskComparisonRoute = async () => ({
  Component: (await import('./routes/TaskComparisonRoute')).TaskComparisonRoute,
})

const lazyTaskBasisRoute = async () => ({
  Component: (await import('./routes/TaskBasisRoute')).TaskBasisRoute,
})

const lazyTaskReportRoute = async () => ({
  Component: (await import('./routes/TaskReportRoute')).TaskReportRoute,
})

const lazyTaskReportSectionRoute = async () => ({
  Component: (await import('./routes/TaskReportSectionRoute'))
    .TaskReportSectionRoute,
})

const lazySettingsRoute = async () => ({
  Component: (await import('./routes/SettingsRoute')).SettingsRoute,
})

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
        Component: RoutePendingPage,
        loader: () => redirect(routePaths.agent.list()),
      },
      {
        path: 'welcome',
        lazy: lazyWelcomeRoute,
      },
      {
        path: 'proposals',
        lazy: lazyProposalListRoute,
      },
      {
        path: 'proposals/history',
        lazy: lazyProposalHistoryRoute,
      },
      {
        path: 'proposals/:conversationId',
        errorElement: <RouteErrorPage />,
        lazy: lazyProposalConversationRoute,
      },
      { path: 'repro', lazy: lazyReproRoute },
      { path: 'repro/:runId', lazy: lazyReproRoute },
      {
        id: 'agent-workspace',
        path: 'agent',
        Component: AgentLayout,
        errorElement: <RouteErrorPage />,
        HydrateFallback: RoutePendingPage,
        children: [
          { index: true, lazy: lazyNotebookListRoute },
          { path: 'new', lazy: lazyAgentNewRoute },
          { path: ':conversationId', lazy: lazyAgentConversationRoute },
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
            lazy: lazyTaskListRoute,
          },
          {
            path: 'new',
            lazy: lazyTaskCreateRoute,
          },
          {
            id: 'task-detail',
            path: ':taskId',
            Component: TaskLayout,
            children: [
              {
                index: true,
                Component: RoutePendingPage,
                loader: taskCanonicalLoader,
              },
              {
                path: 'plan',
                lazy: lazyTaskPlanRoute,
              },
              {
                path: 'workflow',
                lazy: lazyTaskWorkflowRoute,
              },
              { path: 'artifacts', lazy: lazyTaskArtifactsRoute },
              { path: 'evidence', lazy: lazyTaskEvidenceRoute },
              {
                path: 'comparison',
                lazy: lazyTaskComparisonRoute,
              },
              {
                path: 'basis',
                lazy: lazyTaskBasisRoute,
              },
              {
                path: 'report',
                lazy: lazyTaskReportRoute,
              },
              {
                path: 'report/:sectionKey',
                lazy: lazyTaskReportSectionRoute,
              },
              {
                path: 'report/full',
                Component: RoutePendingPage,
                loader: createLegacyRedirect((params) =>
                  routePaths.tasks.section(taskIdFrom(params), 'report'),
                ),
              },
              {
                path: 'report/data',
                Component: RoutePendingPage,
                loader: createLegacyRedirect((params) =>
                  routePaths.tasks.section(taskIdFrom(params), 'artifacts'),
                ),
              },
              {
                path: 'report/evidence',
                Component: RoutePendingPage,
                loader: createLegacyRedirect((params) =>
                  routePaths.tasks.section(taskIdFrom(params), 'evidence'),
                ),
              },
              {
                path: 'report/sections/:sectionKey',
                Component: RoutePendingPage,
                loader: createLegacyRedirect((params) =>
                  routePaths.tasks.reportSection(
                    taskIdFrom(params),
                    sectionKeyFrom(params),
                  ),
                ),
              },
              {
                path: 'report/sections/:sectionKey/data',
                Component: RoutePendingPage,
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
        Component: RoutePendingPage,
        loader: createLegacyRedirect(() => routePaths.tasks.list()),
      },
      {
        path: 'settings',
        Component: SettingsLayout,
        children: [
          {
            index: true,
            Component: RoutePendingPage,
            loader: () => redirect(routePaths.settingsSection('learning')),
          },
          {
            path: ':section',
            lazy: lazySettingsRoute,
          },
        ],
      },
      {
        // own errorElement: the 404 renders inside the shell (rail stays), not as a bare page
        path: '*',
        Component: RoutePendingPage,
        errorElement: <RouteErrorPage />,
        loader: notFoundLoader,
      },
    ],
  },
]

export const router = createBrowserRouter(appRoutes)
