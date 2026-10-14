"""Choose mechanism paths and a public entry for each path. No model calls."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from ...models.mechanism import Phase
from .repo_map import RepoMap
from .source import RepoSource, language_of
from .symbols import Definition, SymbolIndex

PHASE_VERBS: dict[Phase, tuple[str, ...]] = {
    "build": ("add_items", "add", "add_with_ids", "build", "index", "insert", "addPoint"),
    "query": ("knn_query", "search", "query", "range_search", "searchKnn", "get_nns_by_vector", "get_nns_by_item"),
    "train": ("train", "fit", "update", "TrainOneIter"),
    "predict": ("predict", "inference", "transform", "Predict", "detect"),
    "forward": (
        "selective_scan_fn", "mamba_chunk_scan_combined", "mamba_inner_fn",
        "flash_attn_func", "flash_attn_varlen_func", "forward",
    ),
    "load": ("llama_model_load_from_file", "llama_model_load", "load_model", "from_pretrained"),
    "generate": ("generate", "llama_decode", "decode", "step", "completion"),
}
# Top-level scripts that are the real entry for a phase (yolov5 train.py / detect.py).
PHASE_SCRIPTS: dict[Phase, tuple[str, ...]] = {
    "train": ("train",),
    "predict": ("predict", "detect", "infer", "inference", "val"),
    "generate": ("generate", "main", "cli"),
}
from .entries_util import is_backward  # noqa: E402
TOPIC_PHASES = (
    (("llm", "大模型", "serving", "llama", "vllm", "生成", "decode", "推理引擎"), ("load", "generate")),
    (("前向", "forward", "attention", "注意力", "mamba", "ssm", "算子", "kernel"), ("forward",)),
    (("yolo", "检测", "detection"), ("train", "predict")),
    (("检索", "索引", "近邻", "ann", "向量", "embedding", "hnsw", "faiss", "annoy"), ("build", "query")),
    (("训练", "boost", "gbdt", "模型", "分类", "回归", "xgboost", "lightgbm"), ("train", "predict")),
)
_CPY_METHOD_RE = re.compile(r'\{\s*"(\w+)"\s*,\s*(?:\(\s*PyCFunction\s*\)\s*)?\w+\s*,\s*METH_')
PHASE_TITLES = {
    "build": "建索引", "query": "查询", "train": "训练", "predict": "预测",
    "forward": "前向计算", "load": "加载模型", "generate": "生成推理",
}

_FENCE_RE = re.compile(r"```[^\n]*\n(.*?)```", re.S)
_CALL_RE = re.compile(r"\.(\w+)\(")
_DEF_BIND_RE = re.compile(r"""\.def\(\s*["'](\w+)["']""")
_ALL_RE = re.compile(r"__all__\s*=\s*\[([^\]]*)\]", re.S)
_IMPORT_RE = re.compile(r"^\s*from\s+\S+\s+import\s+\(?(.+?)\)?\s*$", re.M)
_NAME_RE = re.compile(r"""["'](\w+)["']""")


@dataclass(frozen=True)
class EntryPoint:
    phase: Phase
    definition: Definition
    reason: Literal["override", "public_api", "readme_example", "vector", "fallback_rank"]


def _fenced_calls(text: str) -> list[str]:
    names: list[str] = []
    for block in _FENCE_RE.findall(text):
        names.extend(_CALL_RE.findall(block))
    return names


def _doc_text(src: RepoSource) -> str:
    parts: list[str] = []
    for path, text in src.files.items():
        normalized = path.replace("\\", "/").lower()
        name = normalized.rsplit("/", 1)[-1]
        if name == "readme.md" or normalized.startswith("docs/") or "/docs/" in normalized:
            parts.append(text)
    return "\n".join(parts)


def choose_phases(topic: str, readme: str, max_paths: int) -> list[Phase]:
    """Pick one or two phases from the topic, then from README examples."""
    lowered = topic.lower()
    for keywords, phases in TOPIC_PHASES:
        if any(word.lower() in lowered for word in keywords):
            return list(phases)[:max_paths]
    found: list[Phase] = []
    for name in _fenced_calls(readme):
        for phase, verbs in PHASE_VERBS.items():
            if name in verbs and phase not in found:
                found.append(phase)
                break
        if len(found) >= max_paths:
            break
    if found:
        return found[:max_paths]
    return ["other"][:max_paths]


def _init_names(text: str) -> set[str]:
    names: set[str] = set()
    for block in _ALL_RE.findall(text):
        names.update(_NAME_RE.findall(block))
    for clause in _IMPORT_RE.findall(text):
        for piece in clause.split(","):
            token = piece.strip().split(" as ")[0].strip()
            if token and token != "(" and token.isidentifier():
                names.add(token)
    return names


def public_api(src: RepoSource, index: SymbolIndex) -> set[str]:
    """Names a reader can call: package exports, pybind ``.def``, and doc examples."""
    names: set[str] = set()
    for path, text in src.files.items():
        normalized = path.replace("\\", "/")
        if normalized.endswith("__init__.py"):
            exported = _init_names(text)
            names.update(exported)
            for item in index.definitions:
                if item.kind == "class" and item.name in exported and item.path.endswith(".py"):
                    prefix = item.qualname + "."
                    for method in index.definitions:
                        if method.kind == "method" and method.qualname.startswith(prefix):
                            names.add(method.name)
        names.update(_DEF_BIND_RE.findall(text))
        if "PyMethodDef" in text:
            names.update(match.group(1) for match in _CPY_METHOD_RE.finditer(text))
    names.update(_fenced_calls(_doc_text(src)))
    return names


_SIDE_PACKAGES = {
    "dask", "spark", "pyspark", "distributed", "plotting", "plot", "callback", "compat",
    "testing", "_typing", "typing", "utils", "demo", "docker", "examples", "example",
    "contrib", "benchmarks", "benchmark", "tests", "test", "docs", "doc", "federated", "collective",
    "spec_decode", "lora", "eagle", "medusa", "draft", "proposer",
    "export", "tf", "tflite", "onnx", "coreml", "hubconf", "openvino", "triton_server",
}
_LIB_CALL = re.compile(r"\b_?LIB\.\w+\s*\(")


def _body_text(src: RepoSource | None, item: Definition) -> str:
    if src is None:
        return ""
    rows = src.files.get(item.path, "").splitlines()
    return "\n".join(rows[item.start_line - 1 : item.end_line])


def _native_reach(item: Definition, src: RepoSource | None, index: SymbolIndex) -> int:
    """0 the body calls the native library (ctypes _LIB.X), 1 one call away, 2 neither."""
    body = _body_text(src, item)
    if not body:
        return 2
    if _LIB_CALL.search(body):
        return 0
    for name in set(re.findall(r"\.?(\w+)\(", body)):
        for callee in index.by_name.get(name, [])[:6]:
            if callee.path.endswith(".py") and _LIB_CALL.search(_body_text(src, callee)):
                return 1
    return 2


_PLATFORM = re.compile(r"(?:^|[_.])(?:cpu|tpu|xpu|hpu|rocm|neuron|mps|ipex)(?:[_.]|$)")
_DOC_START = ("#", chr(34) * 3, chr(39) * 3, "@")


def _abstract_body(body: str) -> bool:
    """Interface stubs: a body of only `...`, `pass` or `raise NotImplementedError`."""
    lines = [row.strip() for row in body.splitlines()[1:] if row.strip() and not row.strip().startswith(_DOC_START)]
    if not lines:
        return False
    last = lines[-1]
    return last in ("...", "pass") or last.startswith("raise NotImplementedError")


def _best_definition(
    name: str, index: SymbolIndex, repo_map: RepoMap, src: RepoSource | None = None
) -> Definition | None:
    found = [item for item in index.by_name.get(name, []) if _core_path(item.path)]
    if not found:
        return None

    def sort_key(item: Definition) -> tuple:
        python_first = 0 if item.path.endswith(".py") else 1
        parts = [part.lower().removesuffix(".py") for part in item.path.replace("\\", "/").split("/")]
        side = 1 if any(part in _SIDE_PACKAGES for part in parts[:-1] + [parts[-1]]) else 0
        reach = _native_reach(item, src, index) if python_first == 0 else 2
        private = 1 if any(piece.startswith("_") and not piece.startswith("__") for piece in item.qualname.split(".")[-2:]) else 0
        backward = 1 if is_backward(item.qualname) or is_backward(parts[-1]) else 0
        # EngineClient.generate is an interface; CPUModelRunner is a platform variant.
        abstract = 1 if _abstract_body(_body_text(src, item)) else 0
        platform = 1 if any(_PLATFORM.search(part) for part in parts) or _PLATFORM.search(item.qualname.lower()) else 0
        owner = item.qualname.split(".")[-2] if "." in item.qualname else ""
        # BaseModelLoader.load_model is the default path; Tensorizer/GGUF loaders are variants.
        base = 0 if owner.startswith(("Base", "Default")) or parts[-1].startswith(("base", "default")) else 1
        return (backward, abstract, python_first, platform, side, private, base, reach, len(parts), -repo_map.ranks.get(item.path, 0.0), item.path)

    return sorted(found, key=sort_key)[0]


def _synthetic_binding(name: str, src: RepoSource) -> Definition | None:
    needle = re.compile(
        rf"""\.def\(\s*["']{re.escape(name)}["']|\{{\s*"{re.escape(name)}"\s*,\s*(?:\(\s*PyCFunction\s*\)\s*)?\w+\s*,\s*METH_"""
    )
    for path, text in src.files.items():
        match = needle.search(text)
        if match is None:
            continue
        line = text.count("\n", 0, match.start()) + 1
        rows = text.splitlines()
        signature = rows[line - 1].strip()[:160] if rows else name
        from .source import statement_end_line

        return Definition(
            name=name,
            qualname=name,
            kind="function",
            path=path,
            start_line=line,
            end_line=max(line, statement_end_line(text, match.start())),
            signature=signature,
            language=language_of(path),
        )
    return None


def _readme_definition(name: str, src: RepoSource) -> Definition | None:
    for path, text in src.files.items():
        normalized = path.replace("\\", "/").lower()
        if not (normalized == "readme.md" or normalized.startswith("docs/")):
            continue
        for block in _FENCE_RE.findall(text):
            match = re.search(rf"\.{re.escape(name)}\(", block)
            if match is None:
                continue
            line = text.count("\n", 0, text.find(block) + match.start()) + 1
            return Definition(
                name=name,
                qualname=name,
                kind="function",
                path=path,
                start_line=line,
                end_line=line,
                signature=f"{name}()",
                language="python",
            )
    return None


async def vector_candidates(
    store,
    source_uri: str,
    src: RepoSource,
    index: SymbolIndex,
    text: str,
    n: int = 8,
) -> list[Definition]:
    """Map vector hits onto enclosing definitions. A store error yields no candidates."""
    from ...storage.vector_store import RepoVectorError
    from .source import hit_to_location
    from .symbols import is_trace_candidate

    try:
        hits = await store.query_repo(source_uri, text, n)
    except RepoVectorError:
        return []
    found: list[Definition] = []
    seen: set[tuple[str, str, int]] = set()
    for hit in hits:
        location = hit_to_location(src, hit)
        if location is None:
            continue
        definition = index.enclosing_def(location.path, location.start_line)
        if definition is None or not is_trace_candidate(definition.path):
            continue
        key = (definition.path, definition.qualname, definition.start_line)
        if key in seen:
            continue
        seen.add(key)
        found.append(definition)
    return found


def _topic_words(topic: str) -> list[str]:
    """ASCII names in the topic, with a trailing 'lib' dropped (hnswlib -> hnsw)."""
    words = []
    for word in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", topic or ""):
        word = word.lower()
        if word.endswith("lib") and len(word) > 5:
            word = word[:-3]
        words.append(word)
    return words


def _core_path(path: str) -> bool:
    lowered = "/" + path.replace("\\", "/").lower()
    return not any(part in lowered for part in ("/test", "/tests/", "/bench", "/demo", "/example", "/tutorial", "/contrib/", "/gpu", "/docs/", "/doc/", "/docker", "readme"))


def _side_file(path: str) -> bool:
    parts = [part.lower().removesuffix(".py") for part in path.replace("\\", "/").split("/")]
    return any(part in _SIDE_PACKAGES for part in parts)


def _script_entry(phase: Phase, index: SymbolIndex) -> Definition | None:
    """A top-level ``train.py`` / ``detect.py`` script: its same-named function, else run/main."""
    for stem in PHASE_SCRIPTS.get(phase, ()):
        defs = [
            item for item in index.definitions
            if item.path.replace("\\", "/") in (f"{stem}.py",) and item.kind == "function"
        ]
        for wanted in (stem, "run", "main"):
            for item in defs:
                if item.name == wanted:
                    return item
    return None


def pick_entry(
    phase: Phase,
    src: RepoSource,
    index: SymbolIndex,
    repo_map: RepoMap,
    *,
    overrides: dict[str, str] | None = None,
    vector_hits: list[Definition] | None = None,
    topic: str = "",
) -> EntryPoint | None:
    """Override, then a public verb, then a README example."""
    pinned = (overrides or {}).get(phase)
    if pinned and "::" in pinned:
        path, qualname = pinned.split("::", 1)
        for item in index.definitions:
            if item.path == path and (item.qualname == qualname or item.name == qualname):
                return EntryPoint(phase=phase, definition=item, reason="override")
    public = public_api(src, index)
    for verb in PHASE_VERBS.get(phase, ()):
        if verb not in public:
            continue
        found = _best_definition(verb, index, repo_map, src) or _synthetic_binding(verb, src)
        if found is not None:
            return EntryPoint(phase=phase, definition=found, reason="public_api")
    for verb in PHASE_VERBS.get(phase, ()):
        if verb not in set(_fenced_calls(_doc_text(src))):
            continue
        found = _best_definition(verb, index, repo_map, src) or _readme_definition(verb, src)
        if found is not None:
            return EntryPoint(phase=phase, definition=found, reason="readme_example")
    script = _script_entry(phase, index)
    if script is not None:
        return EntryPoint(phase=phase, definition=script, reason="fallback_rank")
    for verb in PHASE_VERBS.get(phase, ()):
        found = _best_definition(verb, index, repo_map, src)
        if found is not None and not is_backward(found.qualname) and found.end_line - found.start_line >= 2:
            return EntryPoint(phase=phase, definition=found, reason="fallback_rank")
    # SWIG-style repos (FAISS) export the C++ classes wholesale, so nothing above names
    # the verb. Fall back to the base-class method (Index::add); the bridge then lists
    # the overrides as candidates because the real class is chosen at run time.
    words = _topic_words(topic)
    for verb in PHASE_VERBS.get(phase, ()):
        native = [
            item
            for item in index.by_name.get(verb, [])
            if "::" in item.qualname
            and item.language in {"c", "cpp"}
            and _core_path(item.path)
            and item.end_line - item.start_line >= 2
        ]
        if not native:
            continue

        def score(item: Definition) -> tuple[int, int, float, int, str]:
            owner = item.qualname.split("::")[-2].lower()
            on_topic = 0 if any(word in owner for word in words) else 1
            family = 0 if owner.startswith("index") else 1
            return (on_topic, family, -repo_map.ranks.get(item.path, 0.0), len(owner), item.path)

        return EntryPoint(phase=phase, definition=min(native, key=score), reason="base_class")
    vector_hits = [
        item
        for item in (vector_hits or [])
        if _core_path(item.path) and not is_backward(item.qualname)
        and not _side_file(item.path)
    ]
    if vector_hits:
        best = max(
            vector_hits,
            key=lambda item: (repo_map.ranks.get(item.path, 0.0), item.start_line),
        )
        return EntryPoint(phase=phase, definition=best, reason="vector")
    return None
