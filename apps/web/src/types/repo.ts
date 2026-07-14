import type { ClaimLabel } from './enums'

export interface RepoCard {
  id: string
  task_id: string
  repo_url: string
  repo_name: string
  summary: string
  primary_language: string | null
  project_type: string | null
  dependencies: string[]
  entrypoints: string[]
  test_commands: string[]
  docs_paths: string[]
  license: string | null
  risks: string[]
  evidence_ids: string[]
  field_labels: Partial<Record<string, ClaimLabel>>
}
