from mo_api.models.repo import RepoDigest
from mo_api.services.mechanism.source import from_digest
from mo_api.services.mechanism import symbols
from mo_api.services.mechanism.symbols import build_symbol_index


def _source(files: dict[str, str]):
    digest = RepoDigest(summary="s", tree="t", content=files, source_uri="https://example.com/repo")
    return from_digest(digest, "ref")


def test_python_defs_and_calls():
    text = "\n".join(
        [
            "class Box:",
            "    def push(self, item):",
            "        def helper(value):",
            "            return self.foo(value)",
            "        return helper(item)",
            "",
            "    def foo(self, value):",
            "        return len(value)",
        ]
    )
    index = build_symbol_index(_source({"pkg/mod.py": text}))
    qualnames = {item.qualname: item for item in index.definitions}
    assert qualnames["pkg.mod.Box"].kind == "class"
    assert qualnames["pkg.mod.Box.push"].kind == "method"
    assert qualnames["pkg.mod.Box.foo"].kind == "method"
    assert qualnames["pkg.mod.Box.push.helper"].kind == "function"
    calls = index.calls_from("pkg.mod.Box.push.helper")
    assert len(calls) == 1
    assert calls[0].name == "foo"
    assert calls[0].receiver == "self"


def test_skip_filters():
    index = build_symbol_index(
        _source(
            {
                "tests/x.py": "def f():\n    return 1\n",
                "benchmarks/a.cpp": "void a() {}\n",
                "faiss/gpu/x.cu": "__global__ void a() {}\n",
                "src/ok.py": "def f():\n    return 1\n",
            }
        )
    )
    assert index.skipped["tests/x.py"] == "filtered"
    assert index.skipped["benchmarks/a.cpp"] == "filtered"
    assert index.skipped["faiss/gpu/x.cu"] == "filtered"
    assert "src/ok.py" not in index.skipped
    assert [item.name for item in index.defs_in("src/ok.py")] == ["f"]


def test_enclosing_def_innermost():
    text = "\n".join(
        [
            "def outer():",
            "    def inner():",
            "        return 1",
            "    return inner",
        ]
    )
    index = build_symbol_index(_source({"mod.py": text}))
    line = text.splitlines().index("        return 1") + 1
    found = index.enclosing_def("mod.py", line)
    assert found is not None
    assert found.name == "inner"
    assert found.qualname == "mod.outer.inner"
    outer_line = text.splitlines().index("    return inner") + 1
    outer = index.enclosing_def("mod.py", outer_line)
    assert outer is not None
    assert outer.qualname == "mod.outer"


def test_reference_in_loop():
    text = "\n".join(
        [
            "def outer():",
            "    for item in items:",
            "        helper(item)",
            "    helper(0)",
        ]
    )
    index = build_symbol_index(_source({"mod.py": text}))
    calls = index.calls_from("mod.outer")
    looped = next(item for item in calls if item.line == 3)
    plain = next(item for item in calls if item.line == 4)
    assert looped.in_loop is True
    assert plain.in_loop is False


def test_cpp_class_method_and_template():
    text = "\n".join(
        [
            "template<typename T>",
            "class HierarchicalNSW {",
            "    void addPoint(const void* data_point, labeltype label, int level = -1) {",
            "        searchBaseLayer(data_point, level);",
            "    }",
            "};",
        ]
    )
    index = build_symbol_index(_source({"hnswlib/hnswalg.h": text}))
    found = next(item for item in index.definitions if item.qualname == "HierarchicalNSW::addPoint")
    assert found.kind == "method"
    assert found.language == "cpp"
    calls = index.calls_from("HierarchicalNSW::addPoint")
    assert [item.name for item in calls] == ["searchBaseLayer"]


def test_cpp_out_of_class_definition():
    text = "\n".join(
        [
            "void GBDT::TrainOneIter(int x) {",
            "    UpdateOneIter();",
            "}",
        ]
    )
    index = build_symbol_index(_source({"src/boosting/gbdt.cpp": text}))
    found = next(item for item in index.definitions if item.name == "TrainOneIter")
    assert found.qualname == "GBDT::TrainOneIter"


def test_regex_fallback_when_tree_sitter_missing(monkeypatch):
    monkeypatch.setattr(symbols, "_load_cpp_parser", lambda language: None)
    text = "\n".join(
        [
            "void GBDT::TrainOneIter(int x) {",
            "    UpdateOneIter();",
            "}",
        ]
    )
    index = build_symbol_index(_source({"src/boosting/gbdt.cpp": text}))
    assert index.skipped["src/boosting/gbdt.cpp"] == "regex_fallback"
    found = next(item for item in index.definitions if item.name == "TrainOneIter")
    assert found.qualname == "GBDT::TrainOneIter"
    assert any(item.name == "UpdateOneIter" for item in index.references)
