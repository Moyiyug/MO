"""Bounded call trace from a public entry into native code. No model calls."""
from __future__ import annotations

import re

from collections import deque
from dataclasses import dataclass, field, replace
from typing import Literal

from .entries_util import is_backward
from ...models.mechanism import CodeLocation, MechanismEdge, Phase, UncoveredItem
from .bridge import bridge
from .entries import EntryPoint
from .repo_map import RepoMap
from .source import RepoSource, excerpt, language_of
from .symbols import Definition, Reference, SymbolIndex, is_trace_candidate

import re as _re

# Status and error plumbing (Status::ok, set_error_from_errno) is never the mechanism.
_NOISE_NAME = _re.compile(
    r"^(ok|okstatus|status|message|what|code|set_error\w*|\w*_error|\w*Error\w*|check\w*|__\w+"
    r"|mmap|munmap|ftruncate|madvise|open|close|fsync|lseek|remap_memory\w*"
    r"|min|max|abs|swap|getmillisecs|omp_\w*|simd\w*|get_\w*_enabled|Log::\w*|Log|Fatal|Warning|Info|Debug"
    # iterator / result-collector / interrupt / timer plumbing (FAISS ResultHandler, InterruptCallback)
    r"|begin|end|neutral|get|reset|call|\w*to_string|atomic_\w*|combine_atomic|get_period_hint|is_interrupted|check_period\w*|\w*timer\w*)$",
    _re.I,
)

# Generic off-topic helpers: logging/printing, debug dumps, colour/emoji console output,
# profiling timers, precision toggles, checkpoint cleanup, tokenizer tries. Matched on the
# word tokens of the function (and its class), never on a repo name.
_UTILITY_TOKENS = frozenset(
    {
        "print", "log", "logger", "logging", "debug", "dump", "colorstr", "emoji",
        "profile", "timer", "tqdm", "verbose", "plot", "plotting", "visualize", "warn",
        "warning", "autocast", "deterministic", "trie", "seed", "seeds", "cleanup", "unwrap",
        # distributed-launch / shell plumbing and EMA weight bookkeeping
        "ddp", "command", "ema", "reset",
    }
)
_UTILITY_EXACT = frozenset({
    # container/attribute housekeeping: clearing buffers, copying attributes
    "clear", "reset", "free", "release", "update_attr", "copy_attr", "set_epoch",
   "strip_optimizer", "time_sync", "time_synchronized", "colorstr"})
_WORD_SPLIT = _re.compile(r"[A-Z]+(?![a-z])\d*|[A-Z]?[a-z]+\d*|\d+")


def _name_tokens(name: str) -> set[str]:
    return {part.lower() for chunk in _re.split(r"[_\W]+", name) for part in _WORD_SPLIT.findall(chunk)}


def is_utility_symbol(qualname: str) -> bool:
    """True for logging/debug/profiling style helpers that are never the mechanism."""
    parts = [p for p in _re.split(r"::|\.", qualname or "") if p]
    if not parts:
        return False
    tail = parts[-1]
    if tail.lower() in _UTILITY_EXACT:
        return True
    tokens = _name_tokens(tail)
    if len(parts) > 1:
        tokens |= _name_tokens(parts[-2]) & {"trie", "logger", "timer", "profiler", "tqdm", "ema"}
    return bool(tokens & _UTILITY_TOKENS)


NOISE_CALLS = frozenset(
    {
        "assert",
        "printf",
        "fprintf",
        "throw",
        "malloc",
        "free",
        "memcpy",
        "memset",
        "lock",
        "unlock",
        "lock_guard",
        "unique_lock",
        "emplace_back",
        "push_back",
        "append",
        "extend",
        "size",
        "resize",
        "reserve",
        "len",
        "isinstance",
        "print",
        "logging",
        "warn",
        "LOG",
        "CHECK",
        "Log",
        "FAISS_THROW_IF_NOT",
        "FAISS_THROW_MSG",
        "_safe_call",
        "_check_call",
        "c_str",
        "c_array",
        "byref",
        "data",
    }
)


@dataclass
class StepDraft:
    step_id: str
    order: int
    phase: Phase
    qualname: str
    locations: list[CodeLocation]
    excerpt: str
    callees: list[str]
    params_candidates: list[str]
    status: Literal["confirmed", "unconfirmed"]
    candidates: list[str]
    loop: bool


@dataclass
class TracePlan:
    repo_slug: str
    phase: Phase
    entry: CodeLocation
    steps: list[StepDraft]
    edges: list[MechanismEdge]
    uncovered: list[UncoveredItem]
    files_read: set[str]
    functions_traced: int


@dataclass(frozen=True)
class TraceCaps:
    max_files: int
    max_functions: int
    max_depth: int
    max_steps: int
    snippet_chars: int


@dataclass
class TraceBudget:
    """Shared file and function counters across paths in one repository."""

    caps: TraceCaps
    files_read: set[str] = field(default_factory=set)
    functions_traced: int = 0
    # Per-path share, so the first path cannot spend the whole repo budget.
    path_limit: int | None = None
    path_start: int = 0

    def start_path(self, limit: int | None) -> None:
        self.path_limit = limit
        self.path_start = self.functions_traced

    def file_room(self, path: str) -> bool:
        return path in self.files_read or len(self.files_read) < self.caps.max_files

    def room(self) -> int:
        left = self.caps.max_functions - self.functions_traced
        if self.path_limit is not None:
            left = min(left, self.path_limit - (self.functions_traced - self.path_start))
        return max(0, left)

    def function_room(self) -> bool:
        if self.path_limit is not None and self.functions_traced - self.path_start >= self.path_limit:
            return False
        return self.functions_traced < self.caps.max_functions


def _location(item: Definition) -> CodeLocation:
    return CodeLocation(
        path=item.path,
        start_line=item.start_line,
        end_line=item.end_line,
        symbol=item.qualname,
        language=language_of(item.path),
    )


_MEANINGLESS_PARAMS = frozenset({"self", "cls", "this", "args", "kwargs"})


def _params(item: Definition) -> list[str]:
    text = item.signature
    start = text.find("(")
    end = text.rfind(")")
    if start < 0 or end <= start:
        return []
    found: list[str] = []
    for piece in text[start + 1 : end].split(","):
        token = piece.strip().split("=")[0].strip().split()
        if not token:
            continue
        name = token[-1].lstrip("*&")
        if name and name.isidentifier() and name not in found and name not in _MEANINGLESS_PARAMS:
            found.append(name)
    return found


def _is_binding_file(src: RepoSource, path: str) -> bool:
    text = src.files.get(path, "")
    return "PYBIND11_" in text or "PyMethodDef" in text


def _core_native(path: str) -> bool:
    lowered = "/" + path.replace("\\", "/").lower()
    return not any(part in lowered for part in ("/demo", "/test", "/bench", "/example", "/tutorial", "/contrib/"))


def resolve_call(
    ref: Reference,
    caller: Definition,
    index: SymbolIndex,
    ranks: dict[str, float],
    src: RepoSource | None = None,
) -> list[Definition]:
    """Rank callees: same class, same file, included header, same directory, then rank. At most three."""
    if ref.name in NOISE_CALLS or len(ref.name) < 2 or _NOISE_NAME.match(ref.name):
        return []
    if is_utility_symbol(ref.name):
        return []
    found = [
        item
        for item in index.by_name.get(ref.name, [])
        if is_trace_candidate(item.path)
        and item.qualname != caller.qualname
        and not is_utility_symbol(item.qualname)
    ]
    if caller.language == "python" and src is not None:
        receiver = (ref.receiver or "").strip().rstrip(".")
        root = receiver.split(".")[0]
        if root and root in _external_modules(src, caller.path):
            # selective_scan_cuda.fwd(...) is this repo's own pybind11 extension:
            # m.def("fwd", &selective_scan_fwd) names the C++ function.
            module = _module_of(src, caller.path, root)
            target = _pybind_target(src, ref.name, module)
            if target:
                func, def_path = target
                native = [d for d in index.by_name.get(func, []) if d.language in {"c", "cpp"}
                          and d.end_line - d.start_line >= 2]
                if native:
                    return sorted(
                        native,
                        key=lambda d: (d.path != def_path, -(d.end_line - d.start_line), d.path),
                    )[:3]
            # torch.save(...) is not Detections.save: the receiver is a third-party module.
            return []
        if not receiver and not found:
            # _wrapped_flash_attn_forward = _flash_attn_forward (module-level alias).
            alias = re.search(
                rf"^\s*{re.escape(ref.name)}\s*=\s*([A-Za-z_]\w*)\s*$",
                src.files.get(caller.path, ""),
                re.M,
            )
            if alias:
                target = [d for d in index.by_name.get(alias.group(1), []) if d.path == caller.path]
                if target:
                    return target[:1]
        if receiver and any(d.language in {"c", "cpp"} and "::" in d.qualname for d in found):
            # self.llm_engine.update() is not AttentionScratchPad::update: Python reaches C++
            # methods only through a binding that names them.
            bound = _bound_names(src)
            if ref.name not in bound:
                found = [d for d in found if not (d.language in {"c", "cpp"} and "::" in d.qualname)]
        if root[:1].isupper() or (not receiver and ref.name[:1].islower()):
            inst = _instance_class(src, caller, ref.name) if not receiver else None
            if inst is not None:
                owners = [d for d in index.by_name.get(inst, []) if d.kind == "class" and d.path.endswith(".py")]
                for owner in owners[:1]:
                    prefix = owner.qualname + "."
                    call = [d for d in index.definitions if d.qualname in (prefix + "forward", prefix + "__call__")]
                    if call:
                        # model = DetectMultiBackend(...); model(im) runs forward().
                        return call[:1]
        if root[:1].isupper():
            owners = sorted(
                [d for d in index.by_name.get(root, []) if d.kind == "class" and d.path.endswith(".py")],
                key=lambda d: (d.path != caller.path, d.path.count("/"), d.path),
            )
            if owners and ref.name == "apply":
                # torch.autograd.Function: Cls.apply(...) runs Cls.forward.
                prefix = owners[0].qualname + "."
                fwd = [d for d in index.by_name.get("forward", []) if d.qualname.startswith(prefix)]
                if fwd:
                    return fwd[:1]
            if owners:
                found = [d for d in found if d.path.endswith(".py")]
    if caller.language in {"c", "cpp"}:
        # Native code never calls into Python demos; SIMD template instantiations are noise.
        found = [
            item
            for item in found
            if item.language in {"c", "cpp"} and "<" not in item.qualname and _core_native(item.path)
        ]
    if not found:
        return []

    includes = _included_stems(src, caller.path) if src is not None else set()

    bases = _base_owners(src, found) if src is not None and len(found) > 1 else set()

    def sort_key(item: Definition) -> tuple:
        # A bodiless interface declaration (virtual addPoint(...) = 0;) loses to a real override.
        stub = 1 if item.end_line - item.start_line < 2 and len(found) > 1 else 0
        size = item.end_line - item.start_line
        affinity = call_affinity(ref, caller, item, includes)
        native = _native_priority(caller, item, src) if src is not None else 0
        # Virtual dispatch: the base implementation (GBDT) explains more than a subclass (RF).
        derived = 0 if not bases or _owner(item.qualname).rsplit("::", 1)[-1] in bases else 1
        return (stub, 0 if affinity == 0 else 1, native, derived, affinity, -ranks.get(item.path, 0.0), -size, item.qualname)

    return sorted(found, key=sort_key)[:3]


_IMPORT_LINE = re.compile(r"^\s*import\s+([\w.]+)(?:\s+as\s+(\w+))?|^\s*from\s+([\w.]+)\s+import\s+(\w+)(?:\s+as\s+(\w+))?", re.M)
_EXT_CACHE: dict[tuple[int, str], set[str]] = {}


def _external_modules(src: RepoSource, path: str) -> set[str]:
    """Local names bound to third-party modules in one Python file (torch, np, cv2)."""
    key = (id(src), path)
    if key in _EXT_CACHE:
        return _EXT_CACHE[key]
    tops = {p.replace("\\", "/").split("/")[0].removesuffix(".py") for p in src.files}
    names: set[str] = set()
    for m in _IMPORT_LINE.finditer(src.files.get(path, "")):
        module = m.group(1) or m.group(3)
        top = module.split(".")[0]
        if not top or top in tops or module.startswith("."):
            continue
        if m.group(1):
            names.add(m.group(2) or top)
        elif m.group(4) and m.group(4)[:1].islower():
            names.add(m.group(5) or m.group(4))
    _EXT_CACHE[key] = names
    return names


_PYBIND_FREE = re.compile(r'\.def\(\s*"(\w+)"\s*,\s*&(?:\w+::)*(\w+)\s*[,)]')
_FREE_CACHE: dict[int, dict[str, str]] = {}


def _pybind_free_defs(src: RepoSource) -> dict[str, str]:
    key = id(src)
    if key not in _FREE_CACHE:
        found: dict[str, str] = {}
        for path, text in src.files.items():
            if "PYBIND11_MODULE" not in text:
                continue
            for py, func in _PYBIND_FREE.findall(text):
                found.setdefault(py, func)
        _FREE_CACHE[key] = found
    return _FREE_CACHE[key]


_SIDE_PY = {"tf", "tflite", "export", "onnx", "coreml", "openvino", "hubconf", "logger", "logging", "log"}


def _side_py(path: str) -> bool:
    stem = path.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".py")
    return path.endswith(".py") and stem in _SIDE_PY


_BOUND_CACHE: dict[int, set[str]] = {}


def _bound_names(src: RepoSource) -> set[str]:
    key = id(src)
    if key not in _BOUND_CACHE:
        names: set[str] = set()
        for text in src.files.values():
            if "PYBIND11_MODULE" in text or "%module" in text or "PyMethodDef" in text:
                names.update(re.findall(r'\.def\w*\(\s*"(\w+)"', text))
                names.update(re.findall(r'\{\s*"(\w+)"\s*,', text))
        _BOUND_CACHE[key] = names
    return _BOUND_CACHE[key]


def _module_of(src: RepoSource, path: str, local: str) -> str:
    m = re.search(rf"^\s*import\s+([\w.]+)\s+as\s+{re.escape(local)}\b", src.files.get(path, ""), re.M)
    return m.group(1) if m else local


def _pybind_target(src: RepoSource, py_name: str, module: str) -> tuple[str, str] | None:
    """Which C++ function m.def("py_name", &f) binds, preferring the extension that
    setup.py builds under ``module`` (flash_attn_2_cuda -> csrc/flash_attn/flash_api.cpp)."""
    hits: list[tuple[str, str]] = []
    for path, text in src.files.items():
        if "PYBIND11_MODULE" not in text:
            continue
        for py, func in _PYBIND_FREE.findall(text):
            if py == py_name:
                hits.append((func, path))
    if not hits:
        return None
    setup = "\n".join(t for p, t in src.files.items() if p.replace("\\", "/").rsplit("/", 1)[-1] == "setup.py")
    for quote in ('"', "'"):
        at = setup.find(f"{quote}{module}{quote}")
        if at >= 0:
            window = setup[at : at + 4000]
            for func, path in hits:
                if path.replace("\\", "/") in window:
                    return func, path
    return hits[0]


def _instance_class(src: RepoSource, caller: Definition, var: str) -> str | None:
    rows = src.files.get(caller.path, "").splitlines()[caller.start_line - 1 : caller.end_line]
    pat = re.compile(rf"^\s*{re.escape(var)}\s*=\s*([A-Z]\w+)\s*\(")
    for row in rows:
        m = pat.match(row)
        if m:
            return m.group(1)
    return None


_BASE_RE = re.compile(r"\b(?:class|struct)\s+(\w+)\s*(?:final\s*)?:\s*(?:public|protected|private)?\s*(\w+)")


def _base_owners(src: RepoSource, found: list[Definition]) -> set[str]:
    """Owners among the candidates that another candidate owner derives from."""
    owners = {_owner(item.qualname).rsplit("::", 1)[-1] for item in found if "::" in item.qualname}
    if len(owners) < 2:
        return set()
    bases: set[str] = set()
    for item in found:
        for child, parent in _BASE_RE.findall(src.files.get(item.path, "")):
            if child in owners and parent in owners:
                bases.add(parent)
    return bases


_INCLUDE_RE = re.compile(r'#\s*include\s*[<"]([^>"]+)[>"]')


def _stem(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()


def _included_stems(src: RepoSource, path: str) -> set[str]:
    return {_stem(name) for name in _INCLUDE_RE.findall(src.files.get(path, ""))}


def _owner(qualname: str) -> str:
    for sep in ("::", "."):
        if sep in qualname:
            return qualname.rsplit(sep, 1)[0]
    return ""


def call_affinity(ref: Reference, caller: Definition, item: Definition, includes: set[str]) -> int:
    """0 same class (implicit/this receiver), 1 same file, 2 included header/same stem,
    3 same directory, 4 nothing ties the callee to the caller."""
    owner = _owner(item.qualname)
    receiver = (ref.receiver or "").strip()
    implicit = receiver in {"", "this", "self", "this->", "cls"}
    if owner and owner == _owner(caller.qualname) and implicit:
        return 0
    if owner and receiver and not implicit and re.split(r"::|\.", owner)[-1].lower() == receiver.lower():
        return 0
    if item.path == caller.path:
        return 1
    if _stem(item.path) in includes or _stem(item.path) == _stem(caller.path):
        return 2
    if item.path.rsplit("/", 1)[0] == caller.path.rsplit("/", 1)[0]:
        return 3
    return 4


_MEMBER_POINTER_RE = re.compile(r"&\s*(?:\w+(?:<[^<>;(){}]*>)?::)+(\w+)\b")


def _pointer_refs(item: Definition, src: RepoSource) -> list[Reference]:
    text = src.files.get(item.path, "")
    if not text or item.language not in {"c", "cpp"}:
        return []
    lines = text.splitlines()[item.start_line - 1 : item.end_line]
    found: list[Reference] = []
    for offset, line in enumerate(lines):
        for name in _MEMBER_POINTER_RE.findall(line):
            found.append(Reference(name=name, path=item.path, line=item.start_line + offset,
                                   enclosing=item.qualname, receiver=None))
    return found


_PLUMBING_OWNER = re.compile(r"(Monitor|Timer|Profiler|Logger|Log|Tracker|Mutex|Lock|Stats)$")
_MACRO_NAME = re.compile(r"^[A-Z][A-Z0-9_]{3,}$")
_PLUMBING_NAME = re.compile(
    r"^_?(re)?(alloc|allocate|resize|reserve|free|lock|unlock|grow)|(?-i:^\w*?(Validate|validate|Check|check)(?:[A-Z]|_[a-z]))"
    # Re-reading the configuration each iteration (this->Configure()) is setup, not the algorithm.
    r"|(?-i:^(Configure|LoadConfig|SaveConfig|Initialize[A-Z]\w*)$)"
    # Python run-dir / device / logging setup (yolov5 detect.run -> increment_path) is not the path.
    r"|(?-i:^(increment_path|select_device|print_args|colorstr|check_\w+|set_logging|init_seeds)$)", re.I
)
_PY_SETUP_NAME = re.compile(r"^_?(add_valid|add_data|set_|reset_|free_|init_|update_params)")
_LIB_CALL = re.compile(r"\b_?LIB\.\w+\s*\(")


def _native_priority(caller: Definition, callee: Definition, src: RepoSource) -> int:
    """From Python, the call that crosses into C/C++ (or wraps a ctypes _LIB call) leads
    to the algorithm; argument/config helpers do not."""
    if caller.language != "python":
        return 0
    if callee.language in {"c", "cpp"}:
        return 0
    if callee.kind == "class":
        return 1
    rows = src.files.get(callee.path, "").splitlines()[callee.start_line - 1 : callee.end_line]
    return 0 if _LIB_CALL.search("\n".join(rows)) else 1


def ambiguous_resolution(ref: Reference, caller: Definition, ranked: list[Definition], src: RepoSource | None) -> bool:
    """Same-name callee with nothing tying it to the caller while other owners exist
    (FAISS invlists->clear resolving to OperatingPoints::clear)."""
    if not ranked:
        return False
    includes = _included_stems(src, caller.path) if src is not None else set()
    affinity = call_affinity(ref, caller, ranked[0], includes)
    owners = {_owner(item.qualname) for item in ranked}
    if affinity == 0:
        return False
    if caller.language == "python" and src is not None and len(ranked) > 1:
        # bst.update(...) from Python: the only same-name method that reaches the native
        # library is the one on the path (the others are callbacks/wrappers).
        reaching = [item for item in ranked if item.kind != "class" and _native_priority(caller, item, src) == 0]
        if len(reaching) == 1 and reaching[0] is ranked[0]:
            return False
    if len(owners) > 1 and src is not None and _typed_receiver_pick(ref, caller, ranked, src) is ranked[0]:
        # appr_alg is declared HierarchicalNSW<...>*: the static type picks the owner.
        return False
    if len(owners) > 1 and src is not None and _base_default(ref, ranked, src):
        # GBDT::TrainOneIter is the base implementation DART/RF build on: the default path.
        return False
    if len(owners) > 1:
        # Several classes define it (template/virtual dispatch): name-located only.
        return True
    if affinity < 3:
        return False
    # A lone project definition of a container-style name is usually std::/stdlib.
    receiver = (ref.receiver or "").strip()
    return ref.name in _GENERIC_METHODS and receiver not in {"", "this", "self"}


def _class_bases(src: RepoSource) -> dict[str, set[str]]:
    cached = getattr(src, "_mo_class_bases", None)
    if cached is not None:
        return cached
    bases: dict[str, set[str]] = {}
    for text in src.files.values():
        if "class" not in text and "struct" not in text:
            continue
        for child, parent in _BASE_RE.findall(text):
            bases.setdefault(child, set()).add(parent)
    try:
        object.__setattr__(src, "_mo_class_bases", bases)
    except Exception:
        pass
    return bases


def _is_or_derives(cls: str, owner: str, src: RepoSource) -> bool:
    bases = _class_bases(src)
    todo, seen = [cls], set()
    while todo:
        cur = todo.pop()
        if cur == owner:
            return True
        if cur in seen:
            continue
        seen.add(cur)
        todo.extend(bases.get(cur, ()))
    return False


def _receiver_type(ref: Reference, caller: Definition, src: RepoSource) -> str | None:
    receiver = re.sub(r"(->|\.)$", "", (ref.receiver or "").strip())
    if not receiver.isidentifier() or receiver in {"this", "self", "cls"}:
        return None
    text = src.files.get(caller.path, "")
    stem = caller.path.rsplit(".", 1)[0]
    for ext in (".h", ".hpp", ".hh"):
        # Members are declared in the class header (gbdt.h for gbdt.cpp).
        text += "\n" + src.files.get(stem + ext, "")
    if not re.search(r"\b" + re.escape(receiver) + r"\s*;", text):
        # Inherited members live in an included project header (gbm_ in xgboost/learner.h).
        for header in _included_headers(src, caller.path):
            body = src.files.get(header, "")
            if re.search(r"\b" + re.escape(receiver) + r"\s*;", body):
                text += "\n" + body
    smart = re.search(
        r"(?:unique_ptr|shared_ptr)\s*<\s*(?:const\s+)?(?:\w+::)*(\w+)[^;]*?>\s*" + re.escape(receiver) + r"\s*[;=,)]", text
    )
    if smart:
        return smart.group(1)
    for found in re.finditer(
        r"\b(\w+)\s*(?:<[^;{}()]*?>)?\s*[*&]?\s*\b" + re.escape(receiver) + r"\s*[;=,)]", text
    ):
        if found.group(1) not in {"return", "auto", "const", "delete", "new", "if", "else", "unique_ptr", "shared_ptr"}:
            return found.group(1)
    return None


def _included_headers(src: RepoSource, path: str) -> list[str]:
    """Project headers named by the #include lines of path (matched on the path suffix)."""
    names = _INCLUDE_RE.findall(src.files.get(path, ""))
    out: list[str] = []
    for name in names:
        name = name.replace("\\", "/")
        for candidate in src.files:
            if candidate == name or candidate.endswith("/" + name):
                out.append(candidate)
    return out


_REGISTER_RE = re.compile(r"\b\w*REGISTER\w*\(\s*(\w+)\s*,\s*\"(\w+)\"")
_DEFAULT_RE = re.compile(r"set_default\(\s*\"(\w+)\"\s*\)")


def _registry_default(owners: set[str], src: RepoSource) -> str | None:
    """Factory dispatch (GradientBooster::Create(booster)): the class registered under the
    parameter's declared default name (XGBOOST_REGISTER_GBM(GBTree, "gbtree") + set_default("gbtree"))."""
    cached = getattr(src, "_mo_registry", None)
    if cached is None:
        registered: dict[str, str] = {}
        found_defaults: set[str] = set()
        for text in src.files.values():
            if "REGISTER" in text:
                registered.update(dict(_REGISTER_RE.findall(text)))
            if "set_default" in text:
                found_defaults.update(_DEFAULT_RE.findall(text))
        cached = (registered, found_defaults)
        try:
            object.__setattr__(src, "_mo_registry", cached)
        except Exception:
            pass
    names = {cls: name for cls, name in cached[0].items() if cls in owners}
    defaults = cached[1]
    picks = [cls for cls, name in names.items() if name in defaults]
    return picks[0] if len(picks) == 1 else None


def _split_args(text: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in text:
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    out.append(cur.strip())
    return out


_IFDEF_TYPEDEF_RE = re.compile(r"#\s*if(n?)def\s+(\w+)(.*?)#\s*else(.*?)#\s*endif", re.S)


def _macro_defined(name: str, src: RepoSource) -> bool:
    """Defined by the build config (setup.py -DNAME, CMake add_definitions/-DNAME)."""
    for path, text in src.files.items():
        base = path.rsplit("/", 1)[-1].lower()
        if (base in {"setup.py", "cmakelists.txt", "meson.build", "pyproject.toml"} or base.endswith(".cmake")) \
                and re.search(r"-D" + re.escape(name) + r"\b", text):
            return True
    return False


def _resolve_typedef(name: str, text: str, src: RepoSource) -> str:
    """typedef A Alias; under #ifdef M / #else picks the branch the build config enables."""
    pattern = re.compile(r"typedef\s+(?:typename\s+)?(\w+)\s+" + re.escape(name) + r"\s*;")
    for neg, macro, yes, no in _IFDEF_TYPEDEF_RE.findall(text):
        a, b = pattern.search(yes), pattern.search(no)
        if a and b:
            on = _macro_defined(macro, src) != bool(neg)
            return (a if on else b).group(1)
    found = pattern.findall(text)
    return found[0] if len(set(found)) == 1 else name


def template_dispatch(ref: Reference, caller: Definition, src: RepoSource) -> list[str] | None:
    """D::create_split() inside AnnoyIndex<S, T, Distance, ...> (typedef Distance D): the
    concrete owners the template parameter takes at the instantiation sites, in source
    order. None when the call is not qualified by a template parameter of the caller's class."""
    if caller.language not in {"c", "cpp"} or "::" not in caller.qualname:
        return None
    text = src.files.get(caller.path, "")
    lines = text.splitlines()
    if not 0 < ref.line <= len(lines):
        return None
    qual = re.search(r"\b(\w+)\s*::\s*(?:template\s+)?" + re.escape(ref.name) + r"\b", lines[ref.line - 1])
    if not qual:
        return None
    cls = _owner(caller.qualname).rsplit("::", 1)[-1]
    decl = re.search(r"template\s*<([^{};]*?)>\s*class\s+" + re.escape(cls) + r"\b", text)
    if not decl:
        return None
    params = [re.sub(r"\s*=.*$", "", item).split()[-1] for item in _split_args(decl.group(1)) if item.split()]
    alias = qual.group(1)
    param = alias
    if alias not in params:
        typedef = re.search(r"typedef\s+(\w+)\s+" + re.escape(alias) + r"\s*;", text[decl.end():])
        param = typedef.group(1) if typedef else alias
    if param not in params:
        return None
    pos = params.index(param)
    sites: dict[str, list[str]] = {}
    inst = re.compile(r"\b" + re.escape(cls) + r"\s*<([^;{}()]*?)>\s*(?:\(|\*|;|\w)")
    for path, body in src.files.items():
        if cls + "<" not in body.replace(" <", "<") or not _core_native(path):
            continue
        for found in inst.finditer(body):
            args = _split_args(found.group(1))
            if len(args) != len(params) or any(arg in params for arg in args):
                continue  # the template's own declarations (AnnoyIndex<S, T, D, ...>)
            sites.setdefault(path, []).append(_resolve_typedef(args[pos].split("::")[-1], body, src))
    # The Python extension's own instantiations are the ones Python reaches (annoymodule.cc,
    # not the Go/Lua bindings that pick the single-threaded policy).
    python_sites = [path for path in sites if _is_binding_file(src, path)]
    chosen = [name for path in (python_sites or list(sites)) for name in sites[path]]
    types: list[str] = []
    counts: dict[str, int] = {}
    for concrete in chosen:
        if concrete not in types:
            types.append(concrete)
        counts[concrete] = counts.get(concrete, 0) + 1
    # The type instantiated most often (Angular: the no-metric default and metric="angular")
    # leads; ties keep source order.
    types.sort(key=lambda name: -counts[name])
    return types or None


_TEMPLATE_CALL = re.compile(r"^template\s+(\w+)\s*(?:<.*>)?$")


def _untyped_py_method(ref: Reference, caller: Definition, resolved: list[Definition]) -> bool:
    """A Python call on an attribute of unknown type (``self.net.forward``) that the name
    matches in several unrelated classes: nothing ties it to any of them."""
    if caller.language != "python":
        return False
    receiver = (ref.receiver or "").strip()
    if not receiver or receiver in {"self", "cls", "super()"}:
        return False
    owners = {_owner(d.qualname) for d in resolved if d.kind != "class"}
    return len(owners) >= 3


def _own_calls(index: SymbolIndex, item: Definition) -> list[Reference]:
    """Calls inside this definition's body. Same-qualname definitions in other bindings
    (AnnoyIndex::build in annoygomodule.h) must not leak their calls in; and
    `Policy::template build<S, T>(...)` is a call to build."""
    out: list[Reference] = []
    for ref in index.calls_from(item.qualname):
        if ref.path != item.path or not item.start_line <= ref.line <= item.end_line:
            continue
        found = _TEMPLATE_CALL.match(ref.name)
        if found:
            ref = replace(ref, name=found.group(1))
        out.append(ref)
    return out


def _size(item: Definition) -> int:
    return item.end_line - item.start_line


def _heaviest_callee(item: Definition, index: SymbolIndex, ranks: dict[str, float], src: RepoSource,
                     seen: set[str]) -> Definition | None:
    """One-level lookahead: the largest project function item would hand off to."""
    best: Definition | None = None
    for ref in _own_calls(index, item):
        resolved = resolve_call(ref, item, index, ranks, src)
        if resolved and resolved[0].qualname not in seen and (best is None or _size(resolved[0]) > _size(best)):
            best = resolved[0]
    return best


def _typed_receiver_pick(ref: Reference, caller: Definition, ranked: list[Definition], src: RepoSource):
    """The candidate whose owner is the receiver's declared type (or a base of it)."""
    if caller.language not in {"c", "cpp"}:
        return None
    rtype = _receiver_type(ref, caller, src)
    if not rtype:
        return None
    hits = [item for item in ranked
            if "::" in item.qualname and _is_or_derives(rtype, _owner(item.qualname).rsplit("::", 1)[-1], src)]
    exact = [item for item in hits if _owner(item.qualname).rsplit("::", 1)[-1] == rtype]
    if exact and exact[0].end_line - exact[0].start_line >= 2:
        return exact[0]
    if not hits:
        # Declared as an interface (unique_ptr<TreeLearner>): the one override among the
        # candidates is the implementation (SerialTreeLearner::Train).
        overrides = [item for item in ranked if "::" in item.qualname
                     and _is_or_derives(_owner(item.qualname).rsplit("::", 1)[-1], rtype, src)
                     and not _ACCEL_PATH.search(item.path)]
        if len({_owner(item.qualname) for item in overrides}) == 1:
            return overrides[0]
        default = _registry_default({_owner(item.qualname).rsplit("::", 1)[-1] for item in overrides}, src)
        if default:
            return next(item for item in overrides if _owner(item.qualname).rsplit("::", 1)[-1] == default)
        return None
    owners = {_owner(item.qualname) for item in hits}
    return hits[0] if len(owners) == 1 else None


def _base_default(ref: Reference, ranked: list[Definition], src: RepoSource) -> bool:
    """The pick is a real (non-stub) implementation every other candidate owner derives from."""
    top = ranked[0]
    if top.end_line - top.start_line < 2 or "::" not in top.qualname:
        return False
    base = _owner(top.qualname).rsplit("::", 1)[-1]
    others = {_owner(item.qualname).rsplit("::", 1)[-1] for item in ranked[1:]} - {base}
    accel = {_owner(item.qualname).rsplit("::", 1)[-1] for item in ranked[1:] if _ACCEL_PATH.search(item.path)}
    others -= accel
    return bool(others) and all(_is_or_derives(other, base, src) for other in others)


# Device-specific overrides (CUDA/NCCL/GPU) are not the default CPU path.
_ACCEL_PATH = re.compile(r"(^|/)(cuda|gpu|nccl|metal|rocm|hip)(/|_)", re.I)


_GENERIC_METHODS = {
    "clear", "size", "reset", "resize", "reserve", "push_back", "emplace_back", "insert",
    "erase", "find", "begin", "end", "get", "set", "count", "empty", "data", "swap",
    "append", "update", "pop", "add", "copy",
}


def _step(
    order: int,
    phase: Phase,
    repo_slug: str,
    item: Definition,
    src: RepoSource,
    caps: TraceCaps,
    *,
    status: Literal["confirmed", "unconfirmed"] = "confirmed",
    candidates: list[str] | None = None,
    extra_params: list[str] | None = None,
    loop: bool = False,
) -> StepDraft:
    location = _location(item)
    params = _params(item)
    for name in extra_params or []:
        if name not in params and name not in _MEANINGLESS_PARAMS:
            params.append(name)
    return StepDraft(
        step_id=f"{repo_slug}:{phase}:{order}",
        order=order,
        phase=phase,
        qualname=item.qualname,
        locations=[location],
        excerpt=excerpt(src, location, caps.snippet_chars),
        callees=[],
        params_candidates=params,
        status=status,
        candidates=list(candidates or []),
        loop=loop,
    )


def trace_path(
    entry: EntryPoint,
    src: RepoSource,
    index: SymbolIndex,
    repo_map: RepoMap,
    binding_kind,
    caps: TraceCaps,
    *,
    repo_slug: str,
    budget: TraceBudget,
) -> TracePlan:
    """Walk from the public entry through the binding bridge, then BFS the calls."""
    steps: list[StepDraft] = []
    uncovered: list[UncoveredItem] = []
    seen: set[str] = set()
    weak: dict[str, list[str]] = {}
    descend_ok: set[str] = set()
    ctx_type: dict[str, str] = {}
    queue: deque[tuple[Definition, int, list[str], bool]] = deque()

    def remember(path: str) -> bool:
        if not budget.file_room(path):
            return False
        budget.files_read.add(path)
        return True

    def enqueue(
        item: Definition,
        depth: int,
        extra: list[str] | None = None,
        loop: bool = False,
        front: bool = False,
    ) -> bool:
        if item.qualname in seen:
            return False
        if depth > caps.max_depth:
            uncovered.append(
                UncoveredItem(
                    what=item.qualname,
                    reason="side_branch",
                    hint=_location(item),
                )
            )
            return False
        if not budget.function_room():
            uncovered.append(UncoveredItem(what=item.qualname, reason="cap_functions"))
            return False
        if not remember(item.path):
            uncovered.append(UncoveredItem(what=item.qualname, reason="cap_files"))
            return False
        seen.add(item.qualname)
        budget.functions_traced += 1
        entry_row = (item, depth, list(extra or []), loop)
        if front:
            queue.appendleft(entry_row)
        else:
            queue.append(entry_row)
        return True

    # An entry that is already a native method (AnnoyIndex::build) needs no bridge.
    # SWIG still bridges: a virtual Index::add must list its overrides as candidates.
    native_entry = (
        binding_kind == "cpython"
        and "::" in entry.definition.qualname
        and entry.definition.language in {"c", "cpp"}
    )
    hit = None if native_entry else bridge(entry.definition, src, index, binding_kind)
    enqueue(entry.definition, 1, list(hit.py_args) if hit is not None else None)
    if hit is not None and hit.native:
        status_names = [item.qualname for item in hit.native[:3]]
        for offset, native in enumerate(hit.native):
            extra = list(hit.py_args) if offset == 0 else None
            enqueue(native, 2, extra)
        if len(hit.native) > 1 and steps:
            pass

    while queue and len(steps) < caps.max_steps:
        item, depth, extra, in_loop = queue.popleft()
        status: Literal["confirmed", "unconfirmed"] = "confirmed"
        candidate_names: list[str] = []
        if hit is not None and len(hit.native) > 1 and item.qualname in {native.qualname for native in hit.native}:
            status = "unconfirmed"
            candidate_names = [native.qualname for native in hit.native[:3]]
        if item.qualname in weak:
            status = "unconfirmed"
            candidate_names = weak[item.qualname]
        step = _step(
            len(steps) + 1,
            entry.phase,
            repo_slug,
            item,
            src,
            caps,
            status=status,
            candidates=candidate_names,
            extra_params=extra,
            loop=in_loop,
        )
        if item.qualname in weak and item.qualname not in descend_ok:
            # Located by name only: do not explain its callees as if they were on the path.
            steps.append(step)
            continue
        pairs = []
        typed_names: set[str] = set()
        for ref in _own_calls(index, item):
            resolved = resolve_call(ref, item, index, repo_map.ranks, src)
            if resolved and entry.phase != "train" and is_backward(resolved[0].name) and not is_backward(item.name):
                # A forward path that also registers its gradient kernel: not the path.
                continue
            if resolved:
                rtype = ctx_type.get(item.qualname)
                implicit = (ref.receiver or "").strip() in {"", "this", "this->", "self"}
                if item.language in {"c", "cpp"}:
                    typed = _typed_receiver_pick(ref, item, resolved, src)
                    if typed is not None:
                        typed_names.add(typed.qualname)
                    if typed is not None and typed is not resolved[0]:
                        resolved = [typed] + [r for r in resolved if r is not typed]
                    if typed is resolved[0]:
                        ctx_type[resolved[0].qualname] = _receiver_type(ref, item, src) or ""
                    elif rtype and implicit and _owner(resolved[0].qualname).rsplit("::", 1)[-1] == rtype:
                        # this->addPointNoExceptions() inside a base method reached through a
                        # HierarchicalNSW* receiver dispatches to HierarchicalNSW's override.
                        ctx_type[resolved[0].qualname] = rtype
                        pairs.append((ref, resolved[0]))
                        continue
                    elif rtype and implicit:
                        ctx_type.setdefault(resolved[0].qualname, rtype)
                if item.language in {"c", "cpp"}:
                    tpl = template_dispatch(ref, item, src)
                    if tpl:
                        everyone = [d for d in index.by_name.get(ref.name, []) if "::" in d.qualname]
                        ordered: list[Definition] = []
                        for concrete in tpl:
                            # Euclidean inherits side() from Minkowski: walk to the defining base.
                            own = [d for d in everyone if _owner(d.qualname).rsplit("::", 1)[-1] == concrete] or [
                                d for d in everyone if _is_or_derives(concrete, _owner(d.qualname).rsplit("::", 1)[-1], src)]
                            for d in own[:1]:
                                if d not in ordered:
                                    ordered.append(d)
                        if ordered:
                            resolved = ordered
                            if len(ordered) == 1:
                                # One instantiation site: the template argument is known.
                                typed_names.add(ordered[0].qualname)
                                weak.pop(ordered[0].qualname, None)
                            else:
                                # Several instantiations (one per metric): honest 未确认, but the
                                # candidates are the instantiated types and the walk continues
                                # down the first (default) one.
                                weak[ordered[0].qualname] = [d.qualname for d in ordered[:3]]
                                descend_ok.add(ordered[0].qualname)
                            pairs.append((ref, ordered[0]))
                            continue
                if _untyped_py_method(ref, item, resolved):
                    # self.net.forward(im) on a cv2.dnn net: the name alone matches every
                    # nn.Module.forward in the repo (AutoShape.forward), which is not this call.
                    continue
                if ambiguous_resolution(ref, item, resolved, src):
                    receiver = (ref.receiver or "").strip()
                    if (
                        item.language in {"c", "cpp"}
                        and receiver not in {"", "this", "this->"}
                        and (
                            # A call result (gpair_.Grad()->Data()) has a type the index
                            # cannot see, so a same-name match elsewhere proves nothing.
                            "(" in receiver
                            or call_affinity(ref, item, resolved[0], _included_stems(src, item.path)) == 4
                        )
                    ):
                        # gpair_.Grad()->Data() matched to MMAPFile::Data in an unrelated file:
                        # nothing ties it to the caller, so it is not shown as a step at all.
                        continue
                    weak[resolved[0].qualname] = [r.qualname for r in resolved]
                    includes = _included_stems(src, item.path)
                    base_pick = _owner(resolved[0].qualname).rsplit("::", 1)[-1] in _base_owners(
                        src, list(index.by_name.get(ref.name, []))
                    )
                    if base_pick or call_affinity(ref, item, resolved[0], includes) <= 2:
                        # Same file/header family: plausible enough to keep walking down.
                        descend_ok.add(resolved[0].qualname)
                pairs.append((ref, resolved[0]))
        # Work handed to threads/callbacks as a member pointer (&Cls::thread_build) is a call
        # the reference index cannot see; it is usually where the real work happens.
        dispatched: set[str] = set()
        if item.language == "python":
            for ref, callee in pairs:
                # model(im) on `model = DetectMultiBackend(...)`: the forward pass is the path.
                if not ref.receiver and callee.name in ("forward", "__call__"):
                    dispatched.add(callee.qualname)
        for ref in _pointer_refs(item, src):
            resolved = resolve_call(ref, item, index, repo_map.ranks, src)
            if resolved and all(resolved[0].qualname != p[1].qualname for p in pairs):
                pairs.append((ref, resolved[0]))
                dispatched.add(resolved[0].qualname)
        # Larger bodies first: the core algorithm outranks short shape/argument helpers.
        pairs.sort(
            key=lambda pair: (
                pair[1].qualname not in dispatched,
                # A call on a typed member (tree_learner_->Train) hands off to the next subsystem.
                pair[1].qualname not in typed_names or pair[1].qualname.startswith(_owner(item.qualname) + "::"),
                _native_priority(item, pair[1], src),
                _is_binding_file(src, pair[1].path),
                -repo_map.ranks.get(pair[1].path, 0.0),
                -(pair[1].end_line - pair[1].start_line),
            )
        )
        if item.language in {"c", "cpp"}:
            # new Tree(...) is a constructor call and FAISS_THROW_IF_NOT is a macro the
            # regex fallback can mistake for a definition: neither is an algorithm step.
            pairs = [pair for pair in pairs
                     if pair[1].kind != "class" and not _MACRO_NAME.match(pair[1].qualname.rsplit("::", 1)[-1])
                     # monitor_.Start("UpdateOneIter") is profiling, not the algorithm.
                     and not _PLUMBING_OWNER.search(_owner(pair[1].qualname))]
        if item.language == "python" and not _side_py(item.path):
            # DetectMultiBackend.forward also dispatches to TF/ONNX export backends: not the path.
            pairs = [pair for pair in pairs if not _side_py(pair[1].path)]
        # Allocation/resize helpers go last so the algorithm (two_means) gets the budget.
        algo = [pair for pair in pairs if not _PLUMBING_NAME.search(pair[1].qualname.rsplit("::", 1)[-1].rsplit(".", 1)[-1])]
        if algo:
            pairs = algo
        kept = [
            (ref, callee)
            for ref, callee in pairs
            # Glue in the binding file (shape checks, ParallelFor) is not the mechanism.
            if not (
                depth >= 2
                and _is_binding_file(src, callee.path)
                # Python -> pybind11 target (selective_scan_cuda.fwd -> selective_scan_fwd)
                # is the crossing itself, not glue.
                and not (item.language == "python" and callee.language in {"c", "cpp"})
            )
        ]
        # Depth first along the best three callees: the reader follows one call chain
        # down to the algorithm instead of a breadth of helpers.
        # One-line accessors/locks teach nothing and would eat the function budget.
        substantive = [pair for pair in kept if pair[1].end_line - pair[1].start_line > 3]
        if substantive:
            kept = substantive
        if item.language == "python":
            # From Python, follow the calls that reach native code (the per-iteration
            # update inside the training loop first); config/shape helpers wait.
            native_bound = [pair for pair in kept if _native_priority(item, pair[1], src) == 0]
            if native_bound:
                native_bound.sort(key=lambda pair: (not pair[0].in_loop, pair[1].language == "python"))
                # train(): the per-iteration call (Booster.update inside the boosting loop) is
                # the mechanism; setup calls before the loop (add_valid) are not training steps.
                # Data registration (add_valid / set_* / reset_*) is setup, not the mechanism.
                core = [pair for pair in native_bound if not _PY_SETUP_NAME.match(pair[1].qualname.rsplit(".", 1)[-1])]
                if core:
                    native_bound = core
                looped = [pair for pair in native_bound if pair[0].in_loop]
                if looped and any(not pair[0].in_loop for pair in native_bound):
                    native_bound = looped
                # Booster.update -> LGBM_BoosterUpdateOneIter: the namesake call is the path;
                # ResetTrainingData-style side calls would spend the budget first.
                verb = item.qualname.rsplit(".", 1)[-1].lower().strip("_")
                namesake = [pair for pair in native_bound if len(verb) > 3 and verb in pair[1].qualname.lower()]
                if namesake and native_bound[0] in namesake:
                    native_bound = namesake
                kept = native_bound[:2]
        # Name-only matches that cannot be walked (MMAPFile::Data for gpair_.Grad()->Data())
        # go after the confirmed hand-offs (gbm_->DoBoost).
        kept.sort(key=lambda pair: pair[1].qualname in weak and pair[1].qualname not in descend_ok)
        # With little budget left, follow the core callee down (create_split -> two_means)
        # instead of spending the last slot on light siblings (side, _split_imbalance) - but
        # only when the next level down outweighs every sibling it would cost.
        # model(im) called three times (warmup, augment, plain) is one hand-off, not three.
        unique: dict[str, tuple] = {}
        for pair in kept:
            unique.setdefault(pair[1].qualname, pair)
        kept = list(unique.values())
        width = 3
        room = budget.room()
        if 1 < room <= 3 and len(kept) >= room:
            child = _heaviest_callee(kept[0][1], index, repo_map.ranks, src, seen)
            siblings = [callee for _ref, callee in kept[1:3]]
            if child is not None and all(_size(child) > _size(other) for other in siblings[room - 2:]):
                width = room - 1
        added: list[str] = []
        # Claim budget in priority order, then put the batch at the queue front in that order.
        batch_start = len(queue)
        for ref, callee in kept[:width]:
            if enqueue(callee, depth + 1, loop=ref.in_loop, front=False):
                added.append(callee.qualname)
            elif depth + 1 > caps.max_depth:
                uncovered.append(
                    UncoveredItem(
                        what=ref.name,
                        reason="side_branch",
                        hint=CodeLocation(
                            path=ref.path,
                            start_line=ref.line,
                            end_line=ref.line,
                            language=language_of(ref.path),
                        ),
                    )
                )
        if len(queue) > batch_start:
            fresh = [queue.pop() for _ in range(len(queue) - batch_start)]
            for row in fresh:
                queue.appendleft(row)
        step.callees.extend(added)
        steps.append(step)
    # Functions already counted against the cap still get explained; only those
    # left in the queue after max_steps are reported as uncovered.
    for pending, _depth, _extra, _loop in queue:
        uncovered.append(UncoveredItem(what=pending.qualname, reason="cap_functions"))

    return TracePlan(
        repo_slug=repo_slug,
        phase=entry.phase,
        entry=_location(entry.definition),
        steps=steps,
        edges=build_edges(steps),
        uncovered=uncovered,
        files_read=set(budget.files_read),
        functions_traced=budget.functions_traced,
    )


def merge_small_steps(
    steps: list[StepDraft], max_steps: int, *, snippet_chars: int = 2400
) -> list[StepDraft]:
    """Fold short, non-loop steps into the previous one, then renumber."""
    if not steps:
        return []
    merged: list[StepDraft] = [steps[0]]
    for step in steps[1:]:
        span = max((loc.end_line - loc.start_line + 1) for loc in step.locations) if step.locations else 1
        if span <= 15 and not step.loop and merged:
            previous = merged[-1]
            previous.locations = [*previous.locations, *step.locations]
            joined = previous.excerpt
            if step.excerpt:
                joined = f"{joined}\n{step.excerpt}" if joined else step.excerpt
            previous.excerpt = joined[:snippet_chars]
            for name in [*step.callees, step.qualname]:
                if name not in previous.callees:
                    previous.callees.append(name)
            continue
        merged.append(step)
    if len(merged) > max_steps:
        merged = merged[:max_steps]
    prefix = steps[0].step_id.rsplit(":", 1)[0]
    phase = steps[0].phase
    for order, step in enumerate(merged, start=1):
        step.order = order
        step.phase = phase
        step.step_id = f"{prefix}:{order}"
    return merged


def build_edges(steps: list[StepDraft]) -> list[MechanismEdge]:
    """Connect successive steps, and point a loop step back at its caller."""
    edges: list[MechanismEdge] = []
    by_order = {step.order: step for step in steps}
    for step in steps:
        nxt = by_order.get(step.order + 1)
        if nxt is not None:
            edges.append(MechanismEdge(source=step.step_id, target=nxt.step_id, kind="next"))
        if not step.loop:
            continue
        caller = next((other for other in steps if step.qualname in other.callees), None)
        if caller is None:
            caller = by_order.get(step.order - 1)
        if caller is not None:
            edges.append(MechanismEdge(source=step.step_id, target=caller.step_id, kind="loop"))
    return edges


async def indirect_candidates(store, src: RepoSource, index: SymbolIndex, name: str, cls: str | None):
    """Overrides of a virtual name, plus vector hits, capped at three."""
    from .entries import vector_candidates

    ordered: list[Definition] = []
    seen: set[tuple[str, str, int]] = set()

    def add(item: Definition) -> None:
        key = (item.path, item.qualname, item.start_line)
        if key in seen or len(ordered) >= 3:
            return
        seen.add(key)
        ordered.append(item)

    for item in index.by_name.get(name, []):
        add(item)
    query = f"{cls or ''} {name}".strip()
    for item in await vector_candidates(store, src.source_uri, src, index, query):
        add(item)
    return ordered
