"""Approval-bound checks of importable versions in an existing workspace environment."""
from __future__ import annotations

import json
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from .environment import inspect_workspace_environment
from .persistence import canonical_hash
from .recovery_wheels import install_requirements
from .sources import SourceError, SourceStore
from .verification import logs_intact

_MAX_PACKAGES = 24
_OUTPUT_PREFIX = "MO_DEPENDENCY_PROBE_V1 "
_KNOWN_IMPORTS = {"beautifulsoup4": "bs4", "faiss-cpu": "faiss", "opencv-python": "cv2",
                  "pillow": "PIL", "pyyaml": "yaml", "scikit-learn": "sklearn"}
_SCRIPT = """import importlib, importlib.metadata as metadata, json, sys
packages = json.loads(sys.argv[1])
result = {}
for package, module in packages.items():
    try:
        version = metadata.version(package)
        importlib.import_module(module)
        result[package] = version
    except Exception:
        result[package] = None
print('MO_DEPENDENCY_PROBE_V1 ' + json.dumps(result, sort_keys=True))
"""


def _target_hash(target: dict | None) -> str:
    target = dict(target or {})
    if target.get("argv"):
        target["argv"] = target["argv"][1:]
    return canonical_hash(target)


def prepare_dependency_probe(run, argv: list[str], cwd: str, reviewed: dict, constraints: list[str]) -> dict | None:
    try:
        requirements, declared_limits = install_requirements(run.workspace, argv, cwd=cwd)
        limits = [*declared_limits, *(Requirement(value) for value in constraints)]
    except (OSError, ValueError, StopIteration):
        return None
    version = reviewed["python"]["version"]
    marker_env = {**default_environment(), "python_version": ".".join(version.split(".")[:2]),
                  "python_full_version": version, "extra": ""}
    requested = [req for req in requirements if not req.marker or req.marker.evaluate(marker_env)]
    names = sorted({canonicalize_name(req.name) for req in requested})
    if not names or len(names) > _MAX_PACKAGES or any(req.extras for req in requested):
        return None
    modules = {name: _KNOWN_IMPORTS.get(name, name.replace("-", "_")) for name in names}
    if not all(name.isidentifier() for name in modules.values()):
        return None
    rules = {name: [str(req.specifier) for req in [*requested, *limits]
                    if canonicalize_name(req.name) == name and (not req.marker or req.marker.evaluate(marker_env))]
             for name in names}
    launcher = Path(reviewed["python"]["executable"]).relative_to(run.workspace).as_posix()
    return {
        "argv": [launcher, "-I", "-B", "-c", _SCRIPT, json.dumps(modules, sort_keys=True)],
        "requirements": rules, "environment_hash": canonical_hash(reviewed),
        "source_hash": run.plan["source_manifest_hash"], "target_hash": _target_hash(run.verification_target),
    }


def verify_dependency_probe_environment(run, probe: dict) -> bool:
    try:
        reviewed = inspect_workspace_environment(SourceStore(run.workspace.parent), run.workspace,
                                                 run.plan["environment"].get("python_requirement"),
                                                 host_python=(run.preflight or {}).get("python", []))
        return (run.plan["source_manifest_hash"] == probe["source_hash"]
                and canonical_hash(reviewed) == probe["environment_hash"]
                and _target_hash(run.verification_target) == probe["target_hash"])
    except SourceError:
        return False


def verified_versions(probe: dict, stdout: str) -> dict[str, str] | None:
    line = next((line for line in reversed(stdout.splitlines()) if line.startswith(_OUTPUT_PREFIX)), "")
    try:
        versions = json.loads(line.removeprefix(_OUTPUT_PREFIX))
        if not isinstance(versions, dict) or set(versions) != set(probe["requirements"]):
            return None
        for name, rules in probe["requirements"].items():
            version = Version(versions[name])
            if not all(Requirement(name + rule).specifier.contains(version, prereleases=True) for rule in rules):
                return None
        return versions
    except (InvalidVersion, TypeError, ValueError):
        return None


def reusable_dependency_verification(run, environment: dict) -> dict | None:
    record = run.dependency_verification
    if (record and record["environment_hash"] == canonical_hash(environment)
            and record["source_hash"] == run.plan["source_manifest_hash"]
            and record["target_hash"] == _target_hash(run.verification_target)
            and logs_intact(run.workspace, record["logs"])):
        return record
    return None


def partial_install_needs_verification(attempts: list[dict], evidence: dict | None) -> bool:
    """Only a later result for the same scope can supersede an incomplete install."""
    verified_step = (evidence or {}).get("install_step_id")
    checked_scopes = set()
    for attempt in reversed(attempts):
        status = attempt.get("status")
        if status not in {"completed", "failed", "cancelled", "running"}:
            continue
        scope = attempt.get("fingerprint")
        if scope in checked_scopes:
            continue
        if status != "completed" and (not verified_step or attempt.get("step_id") != verified_step):
            return True
        if scope:
            checked_scopes.add(scope)
    return False
