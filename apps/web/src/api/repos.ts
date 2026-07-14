import { useQuery, type UseQueryOptions } from '@tanstack/react-query'

import type { RepoCard } from '@/types'

import { api } from './client'

export const repoKeys = {
  list: (taskId: string) => ['repos', taskId] as const,
}

export function fetchRepoCards(taskId: string): Promise<RepoCard[]> {
  return api<RepoCard[]>(`/api/tasks/${encodeURIComponent(taskId)}/repos`)
}

export function useRepoCards(
  taskId: string | undefined,
  enabled = true,
  options?: Omit<UseQueryOptions<RepoCard[]>, 'queryKey' | 'queryFn'>,
) {
  return useQuery({
    ...options,
    queryKey: repoKeys.list(taskId ?? ''),
    queryFn: () => fetchRepoCards(taskId!),
    enabled: Boolean(taskId) && enabled && (options?.enabled ?? true),
  })
}
