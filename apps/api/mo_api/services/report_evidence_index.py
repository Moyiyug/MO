"""Project immutable report snapshots into a deterministic evidence index."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from urllib.parse import urlparse

from pydantic import ValidationError
from sqlmodel import Session

from ..models.evidence import EvidenceItem
from ..models.report_evidence_index import (
    ReportEvidenceIndexItem,
    ReportEvidenceIndexResponse,
    UnresolvedEvidenceReference,
)
from ..models.report_v3 import ArtifactReference, ReportSnapshot
from ..models.research_artifact import EvidenceMapPayload, ResearchArtifact
from ..storage.report_v3_repository import ReportSnapshotRepository
from ..storage.research_artifact_repository import ResearchArtifactRepository
from ..storage.repositories import EvidenceRepository
from .artifact_validation import collect_artifact_evidence_ids


def _frozen_packet_evidence(snapshot: ReportSnapshot) -> dict[str, EvidenceItem]:
    """Read the production V2 manifest, verifying task and frozen content hashes."""
    from ..models.report_support import SectionEvidencePacketV2
    from .report_support_catalog import _evidence_ref

    manifest = snapshot.support_manifest or {}
    packets = manifest.get("packets", []) if isinstance(manifest, dict) else []
    if not isinstance(packets, list):
        return {}
    found: dict[str, EvidenceItem] = {}
    invalid: set[str] = set()
    for raw in packets:
        try:
            packet = SectionEvidencePacketV2.model_validate(raw)
        except (ValidationError, TypeError):
            continue
        if packet.task_id != snapshot.task_id:
            continue
        refs = defaultdict(set)
        for entry in packet.selected_support_entries:
            for ref in entry.evidence_refs:
                refs[ref.evidence_id].add(ref.content_hash)
        for item in packet.evidence:
            if item.id not in refs:
                continue
            if (item.task_id != snapshot.task_id or refs[item.id] != {_evidence_ref(item).content_hash}
                    or (item.id in found and found[item.id] != item)):
                invalid.add(item.id)
                continue
            found[item.id] = item
    return {key: item for key, item in found.items() if key not in invalid}


def _split_historical_evidence(
    snapshot,
    built_items: list[ReportEvidenceIndexItem],
    packet_evidence: dict[str, EvidenceItem] | None = None,
) -> tuple[list[ReportEvidenceIndexItem], list[UnresolvedEvidenceReference]]:
    """Only excerpts frozen on the snapshot may appear as historical items."""
    manifest = snapshot.support_manifest or {}
    frozen_rows = manifest.get("evidence") if isinstance(manifest, dict) else None
    frozen: dict[str, str] = {}
    if isinstance(frozen_rows, list):
        for row in frozen_rows:
            if isinstance(row, dict) and isinstance(row.get("id"), str):
                quote = row.get("quote_or_summary")
                if isinstance(quote, str):
                    frozen[row["id"]] = quote
    frozen.update({key:item.quote_or_summary for key,item in
                   (packet_evidence if packet_evidence is not None else _frozen_packet_evidence(snapshot)).items()})
    if not frozen:
        return [], [
            UnresolvedEvidenceReference(
                evidence_id=item.evidence_id,
                reader_ref=item.reader_ref,
                affected_section_keys=list(item.affected_section_keys),
                artifact_references=list(item.artifact_references),
            )
            for item in built_items
        ]
    items: list[ReportEvidenceIndexItem] = []
    unresolved: list[UnresolvedEvidenceReference] = []
    for item in built_items:
        if item.evidence_id in frozen:
            items.append(item.model_copy(update={"excerpt": frozen[item.evidence_id]}))
        else:
            unresolved.append(
                UnresolvedEvidenceReference(
                    evidence_id=item.evidence_id,
                    reader_ref=item.reader_ref,
                    affected_section_keys=list(item.affected_section_keys),
                    artifact_references=list(item.artifact_references),
                )
            )
    return items, unresolved


class ReportEvidenceIndexNotFound(RuntimeError):
    """The requested immutable report snapshot does not exist."""


def _evidence_sort_key(item: EvidenceItem) -> tuple[str, str, str, str]:
    return (item.source_type.value, item.source_uri, item.locator or "", item.id)


def _source_title(item: EvidenceItem) -> str:
    """Derive a display title from the normalized source identifier, without a model."""
    uri = item.source_uri.strip()
    if uri.startswith("repo:"):
        return uri.removeprefix("repo:").strip("/") or uri

    parsed = urlparse(uri)
    parts = [part for part in parsed.path.split("/") if part]
    host = parsed.netloc.casefold()
    if host in {"github.com", "www.github.com"} and len(parts) >= 2:
        return "/".join(parts[:2])
    if host in {"arxiv.org", "www.arxiv.org"} and len(parts) >= 2:
        return f"arXiv:{parts[-1]}"
    if item.source_type.value == "paper" and parts:
        return parts[-1]
    if parsed.netloc and parts:
        return f"{parsed.netloc}/{parts[-1]}"
    return parsed.netloc or uri


class ReportEvidenceIndexService:
    """Pure read model; historical reads only use snapshot-pinned artifact versions."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self._artifact_repository = ResearchArtifactRepository(session)
        self._snapshot_repository = ReportSnapshotRepository(session)
        self._evidence_repository = EvidenceRepository(session)

    def get(self, task_id: str, version: int) -> ReportEvidenceIndexResponse:
        snapshot = self._snapshot_repository.get_version(task_id, version)
        if snapshot is None:
            raise ReportEvidenceIndexNotFound(task_id)

        all_snapshots = self._snapshot_repository.list_versions(task_id)
        usage = self._usage_for_snapshot(task_id, snapshot)
        task_evidence = {
            item.id: item
            for item in self._evidence_repository.list_by_task(task_id)
            if item.task_id == task_id
        }
        frozen_evidence = _frozen_packet_evidence(snapshot)
        # Full frozen rows also preserve URI, strength and capture time when
        # current evidence changes or is removed. GET never repairs the snapshot.
        task_evidence.update(frozen_evidence)
        also_used = self._also_used_versions(task_id, all_snapshots)

        built_items = [
            ReportEvidenceIndexItem(
                reader_ref=f"E{index:02d}",
                evidence_id=evidence.id,
                source_title=_source_title(evidence),
                source_type=evidence.source_type,
                source_uri=evidence.source_uri,
                locator=evidence.locator,
                strength=evidence.strength,
                # One reader row needs one relationship.  Preserve the most
                # cautionary exact-snapshot relationship deterministically.
                relationship=(
                    "contradiction"
                    if "contradiction" in usage[evidence.id]["relationships"]
                    else "gap" if "gap" in usage[evidence.id]["relationships"] else "support"
                ),
                excerpt=evidence.quote_or_summary,
                captured_at=evidence.created_at,
                affected_section_keys=sorted(usage[evidence.id]["sections"]),
                affected_claim_ids=sorted(usage[evidence.id]["claims"]),
                artifact_references=self._sorted_references(
                    usage[evidence.id]["references"],
                ),
                artifact_provenance=sorted(
                    usage[evidence.id]["provenance"],
                    key=lambda provenance: (
                        provenance.source_fingerprint,
                        provenance.builder_name,
                        provenance.builder_version,
                    ),
                ),
                also_used_in_report_versions=sorted(
                    used_version
                    for used_version in also_used[evidence.id]
                    if used_version != version
                ),
            )
            for index, evidence in enumerate(
                sorted(
                    (
                        task_evidence[evidence_id]
                        for evidence_id in usage
                        if evidence_id in task_evidence
                    ),
                    key=_evidence_sort_key,
                ),
                start=1,
            )
        ]
        versions = sorted(item.version for item in all_snapshots)
        items, unresolved = _split_historical_evidence(snapshot, built_items, frozen_evidence)
        for identity in sorted(set(usage) - set(task_evidence)):
            current = self._evidence_repository.get(identity)
            if current is not None and current.task_id != task_id:
                continue
            unresolved.append(UnresolvedEvidenceReference(evidence_id=identity,
                affected_section_keys=sorted(usage[identity]["sections"]),
                artifact_references=self._sorted_references(usage[identity]["references"])))
        return ReportEvidenceIndexResponse(
            task_id=task_id,
            report_version=version,
            snapshot_id=snapshot.id,
            items=items,
            unresolved_references=unresolved,
            prior_versions=[item for item in versions if item < version],
            later_versions=[item for item in versions if item > version],
        )

    def _also_used_versions(
        self,
        task_id: str,
        snapshots: Iterable[ReportSnapshot],
    ) -> dict[str, set[int]]:
        result: dict[str, set[int]] = defaultdict(set)
        for snapshot in snapshots:
            for evidence_id in self._usage_for_snapshot(task_id, snapshot):
                result[evidence_id].add(snapshot.version)
        return result

    def _usage_for_snapshot(
        self,
        task_id: str,
        snapshot: ReportSnapshot,
    ) -> dict[str, dict[str, set | list]]:
        """Resolve only references whose id *and* version match the snapshot pin.

        A corrupted reference is deliberately ignored instead of falling back to the
        latest artifact, so a historical evidence index cannot silently drift.
        """
        result: dict[str, dict[str, set | list]] = defaultdict(
            lambda: {
                "sections": set(), "claims": set(), "relationships": set(),
                "references": [], "provenance": [],
            }
        )
        allowed_evidence_ids: set[str] = set()
        for reference, artifact in self._exact_artifacts(task_id, snapshot):
            evidence_ids = set(collect_artifact_evidence_ids(artifact))
            allowed_evidence_ids.update(evidence_ids)
            for evidence_id in evidence_ids:
                result[evidence_id]["references"].append(reference)
                result[evidence_id]["provenance"].append(artifact.provenance)
                result[evidence_id]["relationships"].add("support")
            for claim in artifact.claims:
                for evidence_id in set(claim.evidence_ids) & evidence_ids:
                    result[evidence_id]["claims"].add(claim.id)
            if isinstance(artifact.payload, EvidenceMapPayload):
                self._add_evidence_map_relationships(
                    result,
                    artifact.payload,
                    evidence_ids,
                )

        for section in snapshot.sections:
            section_ids = set(section.evidence_ids)
            for claim in section.claims:
                section_ids.update(claim.evidence_ids)
                for evidence_id in set(claim.evidence_ids) & allowed_evidence_ids:
                    result[evidence_id]["claims"].add(claim.id)
            for evidence_id in section_ids & allowed_evidence_ids:
                result[evidence_id]["sections"].add(section.key)
        return result

    @staticmethod
    def _add_evidence_map_relationships(
        usage: dict[str, dict[str, set | list]],
        payload: EvidenceMapPayload,
        artifact_evidence_ids: set[str],
    ) -> None:
        """Add relationships authored by this exact EvidenceMap artifact only."""
        for link in payload.claim_evidence_links:
            for evidence_id in set(link.evidence_ids) & artifact_evidence_ids:
                usage[evidence_id]["relationships"].add("support")
                usage[evidence_id]["claims"].add(link.claim_id)
        for contradiction in payload.contradictions:
            evidence_ids = set(
                contradiction.left.evidence_ids + contradiction.right.evidence_ids
            )
            for evidence_id in evidence_ids & artifact_evidence_ids:
                usage[evidence_id]["relationships"].add("contradiction")
        for gap in payload.coverage_gaps:
            for evidence_id in set(gap.required_evidence) & artifact_evidence_ids:
                usage[evidence_id]["relationships"].add("gap")
                usage[evidence_id]["claims"].update(gap.affected_claim_ids)

    def _exact_artifacts(
        self,
        task_id: str,
        snapshot: ReportSnapshot,
    ) -> list[tuple[ArtifactReference, ResearchArtifact]]:
        artifacts: list[tuple[ArtifactReference, ResearchArtifact]] = []
        for reference in snapshot.artifact_references:
            artifact = self._artifact_repository.get_version(
                task_id, reference.artifact_type, reference.version,
            )
            if artifact is not None and artifact.id == reference.artifact_id:
                artifacts.append((reference, artifact))
        return artifacts

    @staticmethod
    def _sorted_references(
        references: list[ArtifactReference],
    ) -> list[ArtifactReference]:
        return sorted(
            references,
            key=lambda reference: (
                reference.artifact_type.value,
                reference.version,
                reference.artifact_id,
            ),
        )
