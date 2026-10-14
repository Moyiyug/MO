from mo_api.services.repo_summary_text import readable_summary


def test_strips_ingest_bookkeeping():
    raw = (
        "MO_TRIMMED: kept=3278 dropped=416\nRepository: ggml-org/llama.cpp\nCommit: 6868a52\n"
        "Files analyzed: 3278\n\nEstimated tokens: 12.3M\nLLM inference in C/C++"
    )
    assert readable_summary(raw) == "LLM inference in C/C++"
    assert readable_summary("Repository: a/b\nFiles analyzed: 3") == ""
    assert readable_summary(None) == ""
