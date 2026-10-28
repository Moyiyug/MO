"""Tool catalog and per-session frozen tool sets.

dsh keeps the tools array byte-identical for a whole session (lexicographic order, no
add/remove mid-session) because the tool schemas sit in the provider's cached prefix.
A ``ToolSet`` is built once per session; availability changes are expressed as refusals
inside tool results, never by changing the array.
"""

from __future__ import annotations

import fnmatch
import hashlib
from dataclasses import dataclass
from typing import Iterable

from .schema import ToolSpec


class ToolCatalog:
    def __init__(self, specs: Iterable[ToolSpec] = ()) -> None:
        self._specs: dict[str, ToolSpec] = {}
        for spec in specs:
            self.register(spec)

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._specs:
            raise ValueError(f"duplicate tool: {spec.name}")
        self._specs[spec.name] = spec

    def names(self) -> list[str]:
        return sorted(self._specs)

    def get(self, name: str) -> ToolSpec | None:
        return self._specs.get(name)

    def select(self, patterns: Iterable[str]) -> list[ToolSpec]:
        """Resolve profile patterns (exact names or globs like ``proposal.*``)."""
        chosen: dict[str, ToolSpec] = {}
        for pattern in patterns:
            matched = [n for n in self._specs if fnmatch.fnmatchcase(n, pattern)]
            if not matched:
                raise LookupError(f"tool pattern matched nothing: {pattern}")
            for name in matched:
                chosen[name] = self._specs[name]
        return list(chosen.values())

    def freeze(self, patterns: Iterable[str]) -> "ToolSet":
        return ToolSet.of(self.select(patterns))


@dataclass(frozen=True)
class ToolSet:
    specs: tuple[ToolSpec, ...]
    hash: str

    @classmethod
    def of(cls, specs: Iterable[ToolSpec]) -> "ToolSet":
        ordered = tuple(sorted(specs, key=lambda s: s.name))
        names = [s.name for s in ordered]
        if len(set(names)) != len(names):
            raise ValueError("duplicate tool names in tool set")
        digest = hashlib.sha256("\n".join(s.fingerprint() for s in ordered).encode()).hexdigest()[:16]
        return cls(ordered, digest)

    def get(self, name: str) -> ToolSpec | None:
        return next((s for s in self.specs if s.name == name), None)

    def names(self) -> list[str]:
        return [s.name for s in self.specs]

    def provider_tools(self) -> list[dict]:
        return [s.provider_schema() for s in self.specs]
