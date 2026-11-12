export interface ExperimentDesign {
  schema_version?: 1
  objective: string
  total_samples?: number | null
  held_out_samples?: number | null
  disjoint_query_base?: boolean | null
  planned_base_sizes?: number[]
  evaluation_goal?: 'same_corpus_accuracy' | 'corpus_coverage' | 'other'
  candidate_scope?: string | null
  truth_scope?: string | null
  returned_k?: number | null
  truth_k?: number | null
  varied_factors?: string[]
  claimed_single_factor?: boolean | null
  evidence_refs?: Record<string, string[]>
}

export interface DesignIssue {
  code: string
  field: string
  severity: 'block' | 'question' | 'note'
  message: string
}

export interface ExperimentReview {
  schema_version: 1
  design_hash: string
  source_binding: string
  status: 'blocked' | 'needs_information' | 'conditionally_consistent'
  issues: DesignIssue[]
  checked_fields: string[]
  unconfirmed_fields: string[]
}
