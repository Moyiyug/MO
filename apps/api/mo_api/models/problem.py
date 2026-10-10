from __future__ import annotations

from pydantic import BaseModel, Field


class Problem(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    code: str
    detail: str | None = None
    next_action: str | None = None
    required_inputs: list[str] = Field(default_factory=list)


class ProblemError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        title: str,
        *,
        detail: str | None = None,
        next_action: str | None = None,
        required_inputs: list[str] | None = None,
    ) -> None:
        super().__init__(code)
        self.problem = Problem(
            type=f"https://mo.local/problems/{code.lower()}",
            title=title,
            status=status,
            code=code,
            detail=detail,
            next_action=next_action,
            required_inputs=required_inputs or [],
        )


PROBLEM_RESPONSES = {
    404: {"model": Problem, "content": {"application/problem+json": {}}},
    409: {"model": Problem, "content": {"application/problem+json": {}}},
    428: {"model": Problem, "content": {"application/problem+json": {}}},
}
