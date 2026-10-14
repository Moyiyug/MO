"""Small name helpers shared by entry selection and tracing."""
from __future__ import annotations

import re

# Gradient kernels are never the forward/serving path a reader asked about.
_BACKWARD_RE = re.compile(r"(?:^|_)(?:bwd|backward|grad|dgrad|dx|dw)(?:_|$)", re.I)


def is_backward(name: str) -> bool:
    return bool(_BACKWARD_RE.search(name or ""))
