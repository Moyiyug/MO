"""Child entry: python -m mo_api.adapters.paper_research.research_worker

Reads {"query","report_type"} JSON from stdin; writes one result JSON line to the
original stdout. Library logs go to stderr so they never corrupt the result.
"""

from __future__ import annotations

import asyncio
import json
import sys

_MAX_REQUEST = 64 * 1024


def main() -> int:
    result_stream = sys.stdout
    sys.stdout = sys.stderr  # gpt-researcher prints progress; keep stdout clean
    raw = sys.stdin.read(_MAX_REQUEST + 1)
    if len(raw) > _MAX_REQUEST:
        result_stream.write(json.dumps({"error": "RESEARCH_WORKER_BAD_REQUEST"}) + "\n")
        return 2
    try:
        request = json.loads(raw)
        query = str(request["query"])
        report_type = str(request.get("report_type") or "research_report")
    except (ValueError, KeyError, TypeError):
        result_stream.write(json.dumps({"error": "RESEARCH_WORKER_BAD_REQUEST"}) + "\n")
        return 2

    from .base import PaperResearchError
    from .gpt_researcher_adapter import _conduct_research, _sanitize_error

    try:
        result = asyncio.run(_conduct_research(query, report_type))
    except PaperResearchError as exc:
        result_stream.write(json.dumps({"error": _sanitize_error(str(exc))}) + "\n")
        return 1
    except Exception as exc:  # noqa: BLE001
        result_stream.write(json.dumps({"error": _sanitize_error(str(exc))}) + "\n")
        return 1
    result_stream.write(json.dumps({"result": json.loads(result.model_dump_json())}) + "\n")
    result_stream.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
