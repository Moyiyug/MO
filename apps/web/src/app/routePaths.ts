const segment = (value: string) => encodeURIComponent(value)

export type TaskSectionKey =
  | 'plan'
  | 'workflow'
  | 'artifacts'
  | 'evidence'
  | 'comparison'
  | 'report'
  | 'basis'

export const routePaths = {
  root: () => '/',
  welcome: () => '/welcome',
  settings: () => '/settings',
  proposals: () => '/proposals',
  proposal: (conversationId: string) => `/proposals/${segment(conversationId)}`,
  newProposal: () => '/proposals#proposal-seed',
  proposalsHistory: () => '/proposals/history',
  repro: {
    list: () => '/repro',
    new: () => '/repro#repro-url',
    run: (runId: string) => `/repro/${segment(runId)}`,
  },
  settingsSection: (section: string) => `/settings/${segment(section)}`,
  agent: {
    list: () => '/agent',
    new: () => '/agent/new',
    conversation: (conversationId: string) => `/agent/${segment(conversationId)}`,
  },
  tasks: {
    list: () => '/tasks',
    new: () => '/tasks/new',
    detail: (taskId: string) => `/tasks/${segment(taskId)}`,
    section: (taskId: string, section: TaskSectionKey) =>
      `/tasks/${segment(taskId)}/${section}`,
    reportSection: (taskId: string, sectionKey: string) =>
      `/tasks/${segment(taskId)}/report/${segment(sectionKey)}`,
    reportSectionEvidence: (
      taskId: string,
      sectionKey: string,
      reportVersion: number,
      evidenceId: string,
    ) => {
      const query = new URLSearchParams({ version: String(reportVersion), evidence: evidenceId })
      return `/tasks/${segment(taskId)}/report/${segment(sectionKey)}?${query.toString()}`
    },
  },
} as const

export const legacyRoutePaths = {
  history: '/history',
  reportFull: 'report/full',
  reportData: 'report/data',
  reportEvidence: 'report/evidence',
} as const
