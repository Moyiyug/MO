"""Bind declared experiment conditions to an imported source manifest."""

from pathlib import PurePosixPath

from ..models.experiment_design import ExperimentDesign
from ..services.experiment_design import DesignSource, review_experiment_design, structured_source_conditions
from .sources import SourceStore
from .verification import parse_source_reference


def bind_experiment_design(body: dict, source: dict, design: ExperimentDesign, *, source_store: SourceStore) -> None:
    binding = source["manifest_hash"]
    entries = {entry["path"]: entry for entry in source["entries"] if entry["type"] == "file"}
    scopes = {path: DesignSource(path, binding, entry["sha256"])
              for path, entry in entries.items() if PurePosixPath(path).suffix.lower() in {
        ".csv", ".tsv", ".jsonl", ".parquet", ".npy", ".npz",
    }}
    for scope in (design.candidate_scope, design.truth_scope):
        if scope is not None and (normalized := PurePosixPath(scope).as_posix()) in scopes:
            scopes[scope] = scopes[normalized]
    sources = {}
    for ref in sorted({ref for refs in design.evidence_refs.values() for ref in refs}):
        parsed = parse_source_reference(ref)
        if parsed is None or (entry := entries.get(parsed[0])) is None:
            continue
        path, start, end = parsed
        excerpt = source_store.read_design_excerpt(source["source_id"], entry, start, end)
        if start is not None and excerpt is None:
            continue
        sources[ref] = DesignSource(path, binding, entry["sha256"], structured_source_conditions(excerpt or ""))
    review = review_experiment_design(design, sources, scopes=scopes, source_binding=binding)
    body.update(experiment_design=design.model_dump(mode="json"), experiment_review=review.model_dump(mode="json"))
