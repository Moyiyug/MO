"""Caller-supplied acceptance targets. The model can execute them, never replace them."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


ApprovalMode = Literal["review_each", "reviewed_plan"]


def checked_env_refs(refs: dict[str, str]) -> dict[str, str]:
    if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name)
           or not re.fullmatch(r"cred:[A-Za-z0-9_.-]{1,64}", ref) for name, ref in refs.items()):
        raise ValueError("environment must use credential references")
    return refs


class CommandInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cmd: str | None = Field(None, min_length=1, description="Shell command; use either cmd or argv, never both")
    argv: list[str] | None = Field(None, min_length=1, description="Program and literal arguments, without shell quoting")
    cwd: str = "."

    @model_validator(mode="after")
    def one_command(self):
        if (self.cmd is None) == (self.argv is None):
            raise ValueError("exactly one of cmd and argv is required")
        if self.cmd is not None and (not self.cmd.strip() or "\0" in self.cmd):
            raise ValueError("cmd must be nonempty and contain no NUL")
        if self.argv is not None and (not self.argv[0].strip() or any("\0" in arg for arg in self.argv)):
            raise ValueError("argv must contain a program and no NUL")
        return self


class TargetMetric(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=100)
    value: float
    tolerance: float = Field(0, ge=0)
    unit: Literal["number", "percent"] = "number"
    stdout_line: int | None = Field(None, ge=1, le=2_000_000,
                                   description="One-based line containing only the numeric value")


class VerificationTarget(CommandInput):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    kind: Literal["readme_example", "test_suite"]
    description: str = Field(min_length=1, max_length=2000)
    source_ref: str = Field(min_length=1, max_length=2000, description="Reviewed source path with optional :line or :start-end")
    setting: str | None = Field(None, min_length=1, max_length=500)
    expected_exit_code: int = 0
    env_refs: dict[str, str] = Field(default_factory=dict, max_length=16,
                                    description="Reviewed environment variable to credential reference mapping")
    source_files: list[str] = Field(min_length=1, max_length=32,
                                   description="Reviewed source files to hash before execution")
    metrics: list[TargetMetric] = Field(default_factory=list, max_length=32)
    stdout_regex: str | None = Field(None, max_length=2000)
    test_framework: Literal["pytest", "unittest"] | None = None
    _valid_env = field_validator("env_refs")(checked_env_refs)

    @model_validator(mode="after")
    def acceptance(self):
        if self.test_framework is not None:
            if self.kind != "test_suite" or self.expected_exit_code != 0:
                raise ValueError("framework acceptance requires a test suite with exit code zero")
            args = self.argv or []
            program = args[0].replace("\\", "/").rsplit("/", 1)[-1] if args else ""
            module_index = 1
            while module_index < len(args) and args[module_index] in {"-B", "-I", "-E", "-s", "-S", "-u", "-O", "-OO"}:
                module_index += 1
            if (not re.fullmatch(r"python(?:\d+(?:\.\d+)*)?(?:\.exe)?", program, re.I)
                    or args[module_index:module_index + 2] != ["-m", self.test_framework]):
                raise ValueError("framework acceptance requires Python -m with the declared framework")
        if not self.metrics and not self.stdout_regex and self.test_framework is None:
            raise ValueError("a target needs metrics, a stdout assertion or framework acceptance")
        if len({m.name.casefold() for m in self.metrics}) != len(self.metrics):
            raise ValueError("target metric names must be unique")
        lines = [metric.stdout_line for metric in self.metrics if metric.stdout_line is not None]
        if len(set(lines)) != len(lines):
            raise ValueError("target metric output lines must be unique")
        if self.stdout_regex:
            try:
                re.compile(self.stdout_regex)
            except re.error as exc:
                raise ValueError("invalid target stdout_regex") from exc
        return self
