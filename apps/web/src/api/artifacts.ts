import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryKey,
  type UseQueryOptions,
} from '@tanstack/react-query'

import type {
  ArtifactSummary,
  ArtifactType,
  ArtifactVersionDiffResponse,
  RegenerateArtifactRequest,
  RegenerationResult,
  ResearchArtifact,
} from '@/types'

import { api, REGENERATION_TIMEOUT_MS } from './client'

function taskArtifactsPath(taskId: string): string {
  return `/api/tasks/${encodeURIComponent(taskId)}/artifacts`
}

function artifactPath(taskId: string, artifactType: ArtifactType): string {
  return `${taskArtifactsPath(taskId)}/${encodeURIComponent(artifactType)}`
}

function isReportSummaryKey(queryKey: QueryKey, taskId: string): boolean {
  return (
    queryKey[0] === 'report-v3' &&
    queryKey[1] === taskId &&
    (queryKey[2] === 'versions' || queryKey[2] === 'quality')
  )
}

export const artifactKeys = {
  all: (taskId: string) => ['artifacts', taskId] as const,
  index: (taskId: string) => ['artifacts', taskId, 'index'] as const,
  details: (taskId: string) => ['artifacts', taskId, 'detail'] as const,
  detailType: (taskId: string, artifactType: ArtifactType) =>
    ['artifacts', taskId, 'detail', artifactType] as const,
  detail: (taskId: string, artifactType: ArtifactType, version?: number) =>
    ['artifacts', taskId, 'detail', artifactType, version ?? 'latest'] as const,
  histories: (taskId: string) => ['artifacts', taskId, 'versions'] as const,
  versions: (taskId: string, artifactType: ArtifactType) =>
    ['artifacts', taskId, 'versions', artifactType] as const,
  compare: (
    taskId: string,
    artifactType: ArtifactType,
    fromVersion: number,
    toVersion: number,
  ) =>
    [
      'artifacts',
      taskId,
      'compare',
      artifactType,
      fromVersion,
      toVersion,
    ] as const,
}

export function fetchArtifactIndex(taskId: string): Promise<ArtifactSummary[]> {
  return api<ArtifactSummary[]>(taskArtifactsPath(taskId))
}

export function fetchArtifact(
  taskId: string,
  artifactType: ArtifactType,
  version?: number,
): Promise<ResearchArtifact> {
  const versionQuery = version === undefined ? '' : `?version=${version}`
  return api<ResearchArtifact>(`${artifactPath(taskId, artifactType)}${versionQuery}`)
}

export function fetchArtifactVersions(
  taskId: string,
  artifactType: ArtifactType,
): Promise<ArtifactSummary[]> {
  return api<ArtifactSummary[]>(`${artifactPath(taskId, artifactType)}/versions`)
}

export function compareArtifactVersions(
  taskId: string,
  artifactType: ArtifactType,
  fromVersion: number,
  toVersion: number,
): Promise<ArtifactVersionDiffResponse> {
  const query = new URLSearchParams({
    from_version: String(fromVersion),
    to_version: String(toVersion),
  })
  return api<ArtifactVersionDiffResponse>(
    `${artifactPath(taskId, artifactType)}/compare?${query.toString()}`,
  )
}

export function regenerateArtifact(
  taskId: string,
  artifactType: ArtifactType,
  payload: RegenerateArtifactRequest,
): Promise<RegenerationResult> {
  return api<RegenerationResult>(`${artifactPath(taskId, artifactType)}/regenerate`, {
    method: 'POST',
    body: JSON.stringify(payload),
  }, undefined, REGENERATION_TIMEOUT_MS)
}

export function useArtifactIndex(
  taskId: string | undefined,
  options?: Omit<UseQueryOptions<ArtifactSummary[]>, 'queryKey' | 'queryFn'>,
) {
  const enabled = taskId ? options?.enabled : false
  return useQuery({
    ...options,
    queryKey: artifactKeys.index(taskId ?? ''),
    queryFn: () => fetchArtifactIndex(taskId!),
    enabled,
  })
}

export function useArtifact(
  taskId: string | undefined,
  artifactType: ArtifactType | undefined,
  version?: number,
  options?: Omit<UseQueryOptions<ResearchArtifact>, 'queryKey' | 'queryFn'>,
) {
  const enabled = taskId && artifactType ? options?.enabled : false
  return useQuery({
    ...options,
    queryKey: artifactKeys.detail(taskId ?? '', artifactType ?? 'research_brief', version),
    queryFn: () => fetchArtifact(taskId!, artifactType!, version),
    enabled,
  })
}

export function useArtifactVersions(
  taskId: string | undefined,
  artifactType: ArtifactType | undefined,
  options?: Omit<UseQueryOptions<ArtifactSummary[]>, 'queryKey' | 'queryFn'>,
) {
  const enabled = taskId && artifactType ? options?.enabled : false
  return useQuery({
    ...options,
    queryKey: artifactKeys.versions(taskId ?? '', artifactType ?? 'research_brief'),
    queryFn: () => fetchArtifactVersions(taskId!, artifactType!),
    enabled,
  })
}

export function useArtifactComparison(
  taskId: string | undefined,
  artifactType: ArtifactType | undefined,
  fromVersion: number | undefined,
  toVersion: number | undefined,
  options?: Omit<UseQueryOptions<ArtifactVersionDiffResponse>, 'queryKey' | 'queryFn'>,
) {
  const enabled =
    taskId && artifactType && fromVersion && toVersion ? options?.enabled : false
  return useQuery({
    ...options,
    queryKey: artifactKeys.compare(
      taskId ?? '',
      artifactType ?? 'research_brief',
      fromVersion ?? 0,
      toVersion ?? 0,
    ),
    queryFn: () => compareArtifactVersions(taskId!, artifactType!, fromVersion!, toVersion!),
    enabled,
  })
}

export function useRegenerateArtifact() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      taskId,
      artifactType,
      payload,
    }: {
      taskId: string
      artifactType: ArtifactType
      payload: RegenerateArtifactRequest
    }) => regenerateArtifact(taskId, artifactType, payload),
    onSuccess: (_data, { taskId, artifactType }) => {
      void queryClient.invalidateQueries({
        queryKey: artifactKeys.index(taskId),
        exact: true,
      })
      void queryClient.invalidateQueries({
        queryKey: artifactKeys.detailType(taskId, artifactType),
      })
      void queryClient.invalidateQueries({
        queryKey: artifactKeys.versions(taskId, artifactType),
        exact: true,
      })
      void queryClient.invalidateQueries({
        predicate: ({ queryKey }) => isReportSummaryKey(queryKey, taskId),
      })
    },
  })
}
