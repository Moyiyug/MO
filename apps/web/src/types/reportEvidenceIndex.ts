import type { EvidenceStrength, SourceType } from './enums'
import type { ArtifactProvenance, ArtifactReference } from './researchArtifact'
import type { CanonicalReportSectionKey } from './reportV3'

export type ReportEvidenceRelationship = 'support' | 'contradiction' | 'gap'

export interface ReportEvidenceIndexItem {
  reader_ref: string
  evidence_id: string
  source_title: string
  source_type: SourceType
  source_uri: string
  locator: string | null
  strength: EvidenceStrength
  relationship: ReportEvidenceRelationship
  excerpt: string
  captured_at: string
  affected_section_keys: CanonicalReportSectionKey[]
  affected_claim_ids: string[]
  artifact_references: ArtifactReference[]
  artifact_provenance: ArtifactProvenance[]
  also_used_in_report_versions: number[]
}

export interface ReportEvidenceIndexResponse {
  task_id: string
  report_version: number
  snapshot_id: string
  items: ReportEvidenceIndexItem[]
  prior_versions: number[]
  later_versions: number[]
}
