"""Attribute a confined run's failure: runner failure (command never ran) is checked
before denial (confinement worked and blocked an effect); otherwise it is the command's
own failure. Exit status alone never proves runner failure."""

from __future__ import annotations

from typing import Literal

from .seam import ConfinedArgv, RunnerFailureRule

Outcome = Literal["ok", "runner_failure", "denied", "failed"]


def _runner_failed(rule: RunnerFailureRule, exit_code: int, lines: list[str]) -> str | None:
    if exit_code == 0:
        return None
    if rule.allowed_exit_codes is not None and exit_code not in rule.allowed_exit_codes:
        return None
    info = {x.lower() for x in rule.informational_lines}
    for line in lines:
        low = line.strip().lower()
        if low in info:
            continue
        if any(sig.lower() in low for sig in rule.fatal_signatures):
            return line.strip()
    return None


def classify(exit_code: int, stderr: str, confined: ConfinedArgv | None,
             stdout: str = "") -> tuple[Outcome, str | None]:
    if exit_code == 0:
        return "ok", None
    if confined is None:
        return "failed", None
    lines = stderr.splitlines()
    for rule in confined.runner_failure_rules:
        hit = _runner_failed(rule, exit_code, lines)
        if hit:
            return "runner_failure", hit
    denial_lines = lines + (stdout.splitlines() if confined.denial_in_stdout else [])
    for line in denial_lines:
        low = line.lower()
        if any(sig.lower() in low for sig in confined.denial_signatures):
            return "denied", line.strip()
    return "failed", None
