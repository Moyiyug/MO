import type { ArtifactType, ClaimLabel, ResearchArtifact } from '@/types'

export interface EvidenceArtifactRelation {
  artifactType: ArtifactType
  artifactId: string
  version: number
}

export interface EvidenceClaimRelation {
  claimId: string
  claim: string
  label: ClaimLabel
  artifactType: ArtifactType
  artifactId: string
  artifactVersion: number
}

export interface EvidenceRelationship {
  evidenceId: string
  artifacts: EvidenceArtifactRelation[]
  claims: EvidenceClaimRelation[]
  missingClaimIds: string[]
}

export type EvidenceRelationshipIndex = Record<string, EvidenceRelationship>

function relationFor(index: EvidenceRelationshipIndex, evidenceId: string): EvidenceRelationship {
  return index[evidenceId] ??= {
    evidenceId,
    artifacts: [],
    claims: [],
    missingClaimIds: [],
  }
}

function addArtifact(relation: EvidenceRelationship, artifact: ResearchArtifact) {
  if (relation.artifacts.some((item) => item.artifactId === artifact.id)) return
  relation.artifacts.push({
    artifactType: artifact.artifact_type,
    artifactId: artifact.id,
    version: artifact.version,
  })
}

export function buildEvidenceRelationships(
  artifacts: ResearchArtifact[],
): EvidenceRelationshipIndex {
  const index: EvidenceRelationshipIndex = {}
  const claimIds = new Set(artifacts.flatMap((artifact) => artifact.claims.map((claim) => claim.id)))

  for (const artifact of artifacts) {
    for (const evidenceId of artifact.evidence_ids) {
      addArtifact(relationFor(index, evidenceId), artifact)
    }
    for (const claim of artifact.claims) {
      for (const evidenceId of claim.evidence_ids) {
        const relation = relationFor(index, evidenceId)
        addArtifact(relation, artifact)
        if (!relation.claims.some((item) => item.claimId === claim.id && item.artifactId === artifact.id)) {
          relation.claims.push({
            claimId: claim.id,
            claim: claim.claim,
            label: claim.label,
            artifactType: artifact.artifact_type,
            artifactId: artifact.id,
            artifactVersion: artifact.version,
          })
        }
      }
    }
  }

  for (const artifact of artifacts) {
    if (artifact.artifact_type !== 'evidence_map') continue
    for (const link of artifact.payload.claim_evidence_links) {
      if (claimIds.has(link.claim_id)) continue
      for (const evidenceId of link.evidence_ids) {
        const relation = relationFor(index, evidenceId)
        addArtifact(relation, artifact)
        if (!relation.missingClaimIds.includes(link.claim_id)) {
          relation.missingClaimIds.push(link.claim_id)
        }
      }
    }
  }

  return index
}
