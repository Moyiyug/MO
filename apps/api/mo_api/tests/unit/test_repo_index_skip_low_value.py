from mo_api.models.repo import RepoDigest
from mo_api.services.repo_index_policy import is_low_value_path, select_index_content
import inspect


def _digest(content):
    params = inspect.signature(RepoDigest).parameters
    kw = {"content": content}
    for name, p in params.items():
        if name not in kw and p.default is inspect._empty:
            kw[name] = "x"
    return RepoDigest(**kw)


def test_low_value_paths():
    for p in ["tests/test_a.py", "docs/guide.md", "examples/run.py", "benchmarks/b.py",
              "third_party/x/y.py", "pkg/gen.min.js", "poetry.lock", "data/big.csv",
              "pkg/test_core.py"]:
        assert is_low_value_path(p), p
    for p in ["README.md", "src/core.py", "pyproject.toml", "LICENSE", "models/yolo.py"]:
        assert not is_low_value_path(p), p


def test_full_policy_skips_low_value_when_enabled():
    content = {"README.md": "r" * 100, "src/a.py": "a" * 100, "tests/test_a.py": "t" * 5000,
               "docs/x.md": "d" * 5000}
    d = _digest(content)
    off = select_index_content(d, "g", 5000, "full")
    on = select_index_content(d, "g", 5000, "full", skip_low_value=True)
    assert len(off.selected_paths) == 4
    assert on.selected_paths == ("README.md", "src/a.py")
    assert set(on.deferred_paths) == {"tests/test_a.py", "docs/x.md"}
    assert on.estimated_chunks < off.estimated_chunks


def test_never_index_nothing():
    d = _digest({"tests/a.py": "x"})
    assert select_index_content(d, "g", 5000, "full", skip_low_value=True).selected_paths == ("tests/a.py",)
