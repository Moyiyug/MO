"""OpenAPI declares the error responses used by report, recovery, and execute writes."""

from __future__ import annotations

from mo_api.main import create_app

WRITE_PATHS = [
    ("/api/tasks/{task_id}/generate-report", "post"),
    ("/api/tasks/{task_id}/export", "post"),
    ("/api/tasks/{task_id}/regenerate-report", "post"),
    ("/api/tasks/{task_id}/report/recovery", "post"),
    ("/api/tasks/{task_id}/report/regeneration-plans", "post"),
    ("/api/tasks/{task_id}/report/regeneration-plans/{plan_id}/approve", "post"),
    ("/api/tasks/{task_id}/report/sections/{section_key}/regenerate", "post"),
    ("/api/tasks/{task_id}/confirm-report", "post"),
    ("/api/tasks/{task_id}/execute", "post"),
    ("/api/tasks/{task_id}/steps/{step_id}/approve", "post"),
    ("/api/tasks/{task_id}/approve-plan", "post"),
    ("/api/tasks/{task_id}/replan", "post"),
]


def test_write_routes_declare_error_responses() -> None:
    spec = create_app().openapi()
    for path, method in WRITE_PATHS:
        responses = spec["paths"][path][method]["responses"]
        for code in ("404", "409", "422"):
            assert code in responses, (path, code)


def test_report_progress_declares_not_found_only() -> None:
    spec = create_app().openapi()
    responses = spec["paths"]["/api/tasks/{task_id}/report/progress"]["get"]["responses"]
    assert "404" in responses
    assert "409" not in responses
