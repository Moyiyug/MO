import { useQueries } from '@tanstack/react-query'

import {
  artifactKeys,
  fetchArtifact,
  useArtifactIndex,
} from '@/api/artifacts'

import { buildEvidenceRelationships } from './evidenceRelationships'

export function useEvidenceRelationships(taskId: string) {
  const indexQuery = useArtifactIndex(taskId)
  const artifactQueries = useQueries({
    queries: (indexQuery.data ?? []).map((summary) => ({
      queryKey: artifactKeys.detail(taskId, summary.artifact_type, summary.version),
      queryFn: () => fetchArtifact(taskId, summary.artifact_type, summary.version),
      enabled: !indexQuery.isLoading && !indexQuery.isError,
    })),
  })
  const artifacts = artifactQueries.flatMap((query) => query.data ? [query.data] : [])

  return {
    relationships: buildEvidenceRelationships(artifacts),
    isLoading: indexQuery.isLoading || artifactQueries.some((query) => query.isLoading),
    hasError: indexQuery.isError || artifactQueries.some((query) => query.isError),
  }
}
