"""Project an existing artifact set into a V2 catalog without rewriting stored snapshots."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ..models.evidence import EvidenceItem
from ..models.report_support import ResearchContract, SupportCatalog
from ..models.research_artifact import ArtifactType, ResearchArtifact
from .report_support_catalog import build_support_catalog


def project_v1_catalog(
    contract: ResearchContract,
    artifacts: Mapping[ArtifactType, ResearchArtifact],
    evidence: Sequence[EvidenceItem],
) -> SupportCatalog:
    return build_support_catalog(contract, artifacts, evidence)
