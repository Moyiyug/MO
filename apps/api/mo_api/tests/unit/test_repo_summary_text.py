from mo_api.services.repo_summary_text import readable_summary


def test_strips_ingest_bookkeeping():
    raw = (
        "MO_TRIMMED: kept=3278 dropped=416\nRepository: ggml-org/llama.cpp\nCommit: 6868a52\n"
        "Files analyzed: 3278\n\nEstimated tokens: 12.3M\nLLM inference in C/C++"
    )
    assert readable_summary(raw) == "LLM inference in C/C++"
    assert readable_summary("Repository: a/b\nFiles analyzed: 3") == ""
    assert readable_summary(None) == ""


def test_card_summary_falls_back_to_readme_paragraph():
    from mo_api.services.repo_summary_text import card_summary_text
    readme = "<p>logo</p>\n[![ci](b)](c)\n\n# proj\n\nFast [inference](http://x) of **LLaMA** in C/C++.\n\nmore"
    out = card_summary_text("Repository: a/b\nMO_TRIMMED: docs", {"README.md": readme})
    assert out == "Fast inference of LLaMA in C/C++."
    assert card_summary_text("Real summary", {"README.md": readme}) == "Real summary"
    assert card_summary_text("Commit: x", {}) == ""
