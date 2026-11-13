import type { ArtifactType, RegenerateArtifactRequest } from './researchArtifact'
import type { SuggestedBudget } from './reportV3'

export interface RegenerationPlan {
  id: string
  task_id: string
  base_snapshot_version: number
  base_artifact_version?: number | null
  target_kind: 'section' | 'artifact' | 'report'
  target_key: string
  fingerprint: string
  contract_fingerprint: string
  feedback_id: string
  feedback_category: RegenerateArtifactRequest['feedback_category'] | null
  owner_artifact_type: ArtifactType | null
  artifact_types_to_rebuild: ArtifactType[]
  changed_support_ids: string[]
  rewrite_sections: string[]
  revalidate_sections: string[]
  reuse_sections: string[]
  proposed_budget: SuggestedBudget
  status: 'proposed' | 'approved' | 'claimed' | 'completed' | 'superseded'
  claimed_idempotency_key?: string | null
}

export interface RegenerationPlanCreate {
  base_version: number
  artifact_base_version?: number
  target_kind: RegenerationPlan['target_kind']
  target_key: string
  feedback: string
  feedback_category?: RegenerateArtifactRequest['feedback_category']
  idempotency_key: string
}

