"""Demo fixture 数据包。"""

from .demo_reader_report import build_demo_drafts, build_demo_outline
from .demo_task_data import (
    DEMO_TASK_ID,
    build_demo_bundle,
    build_demo_repo_candidates,
)

__all__ = [
    "DEMO_TASK_ID",
    "build_demo_bundle",
    "build_demo_drafts",
    "build_demo_outline",
    "build_demo_repo_candidates",
]
