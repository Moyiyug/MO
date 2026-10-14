from mo_api.workflows.nodes.code_understanding import _with_failed_approved


def test_failed_approved_repo_kept_in_order_with_code():
    state = {
        "repo_urls": ["https://github.com/ggml-org/llama.cpp", "https://github.com/vllm-project/vllm"],
        "errors": [{"node": "repo_ingest", "repo": "https://github.com/vllm-project/vllm", "msg": "WORKER_RESULT_INVALID"}],
    }
    urls, failures = _with_failed_approved(state, ["https://github.com/ggml-org/llama.cpp"])
    assert urls == ["https://github.com/ggml-org/llama.cpp", "https://github.com/vllm-project/vllm"]
    assert failures == {"https://github.com/vllm-project/vllm": "WORKER_RESULT_INVALID"}


def test_missing_repo_without_error_still_gets_reason():
    state = {"repo_urls": ["https://github.com/a/b", "https://github.com/c/d"], "errors": []}
    urls, failures = _with_failed_approved(state, ["https://github.com/a/b"])
    assert failures == {"https://github.com/c/d": "INGEST_FAILED"}


def test_all_published_no_failures():
    state = {"repo_urls": ["https://github.com/a/b"]}
    assert _with_failed_approved(state, ["https://github.com/a/b"]) == (["https://github.com/a/b"], {})
