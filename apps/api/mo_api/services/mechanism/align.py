"""Pair mechanism steps that sit at similar relative positions."""

from __future__ import annotations

from ...models.mechanism import MechanismStep, PhaseAlignment, RepoMechanism

_NOTE = "实现语言/绑定方式不同，步骤粒度可能不一致"
_MAX_DISTANCE = 0.25


def align_phases(repos: list[RepoMechanism]) -> list[PhaseAlignment]:
    """Pair steps in shared phases. One repository keeps every step unpaired on the right."""
    chosen = list(repos[:2])
    if not chosen:
        return []
    note = None
    if len(chosen) == 2 and chosen[0].binding_kind != chosen[1].binding_kind:
        note = _NOTE
    rows: list[PhaseAlignment] = []
    for phase in _phases(chosen):
        columns = [_steps(repo, phase) for repo in chosen]
        if not any(columns):
            continue
        if len(columns) == 1:
            pairs = [(step.step_id, None) for step in columns[0]]
        else:
            pairs = _pair(columns[0], columns[1])
        rows.append(PhaseAlignment(phase=phase, step_pairs=pairs, note=note))
    return rows


def _phases(repos: list[RepoMechanism]) -> list[str]:
    seen: list[str] = []
    for repo in repos:
        for path in repo.paths:
            if path.phase not in seen:
                seen.append(path.phase)
    return seen


def _steps(repo: RepoMechanism, phase: str) -> list[MechanismStep]:
    found = [step for path in repo.paths if path.phase == phase for step in path.steps]
    return sorted(found, key=lambda step: (step.order, step.step_id))


def _pair(
    left: list[MechanismStep], right: list[MechanismStep]
) -> list[tuple[str | None, str | None]]:
    if not left:
        return [(None, step.step_id) for step in right]
    if not right:
        return [(step.step_id, None) for step in left]
    # Order-preserving: a right step is never placed above an earlier right step.
    pairs: list[tuple[str | None, str | None]] = []
    left_count = len(left)
    right_count = len(right)
    next_right = 0
    for step in left:
        position = step.order / left_count
        best: int | None = None
        best_distance: float | None = None
        for index in range(next_right, right_count):
            distance = abs(position - (right[index].order / right_count))
            if distance <= _MAX_DISTANCE and (best_distance is None or distance < best_distance):
                best = index
                best_distance = distance
        if best is None:
            pairs.append((step.step_id, None))
            continue
        for index in range(next_right, best):
            pairs.append((None, right[index].step_id))
        pairs.append((step.step_id, right[best].step_id))
        next_right = best + 1
    for index in range(next_right, right_count):
        pairs.append((None, right[index].step_id))
    return pairs
