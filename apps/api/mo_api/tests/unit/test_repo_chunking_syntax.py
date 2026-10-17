from mo_api.models.repo_ingest import RepoIdentity
from mo_api.storage.repo_chunking import CHUNK_SIZE, chunk_file, chunk_text, iter_chunks

SRC = '''import os


def small(a):
    return a + 1


@decorator
def other(b):
    """doc"""
    return b


class Big:
    def m1(self):
        return "''' + "x" * 600 + '''"

    def m2(self):
        return "''' + "y" * 600 + '''"
'''


def test_python_chunks_align_to_defs_and_fit_window():
    chunks = chunk_file("pkg/a.py", SRC)
    assert all(len(c) <= CHUNK_SIZE for c in chunks)
    joined = "\n".join(chunks)
    for token in ("def small", "@decorator", "def other", "def m1", "def m2", "xxxx", "yyyy"):
        assert token in joined
    # a short function is never cut in half
    assert any("def small(a):\n    return a + 1" in c for c in chunks)
    # oversized class pieces name their owner
    assert sum("class Big:" in c for c in chunks) >= 2


def test_decorator_stays_with_function():
    chunks = chunk_file("a.py", SRC)
    for c in chunks:
        if "def other" in c:
            assert "@decorator" in c


def test_syntax_error_and_other_languages_fall_back_to_windows():
    broken = "def x(:\n" * 400
    assert chunk_file("a.py", broken) == chunk_text(broken)
    js = "function a(){}\n" * 300
    assert chunk_file("a.js", js) == chunk_text(js)
    assert chunk_file("a.py", "") == []


def test_no_chunk_exceeds_embedding_window_for_plain_text():
    assert all(len(c) <= CHUNK_SIZE for c in chunk_text("z" * 5000))


def test_ids_stable_and_unique():
    identity = RepoIdentity("t", 1, "https://github.com/o/r", "digest-a", None)
    one = [c.id for c in iter_chunks(identity, {"a.py": SRC})]
    two = [c.id for c in iter_chunks(identity, {"a.py": SRC})]
    assert one == two and len(set(one)) == len(one) > 1
