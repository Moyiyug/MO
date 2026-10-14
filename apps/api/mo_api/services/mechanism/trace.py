"""Bounded call trace from a public entry into native code. No model calls."""
from __future__ import annotations

import re

from collections import deque
from dataclasses import dataclass, field
from typing import Literal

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
    found = [
        item
        for item in index.by_name.get(ref.name, [])
        if is_trace_candidate(item.path) and item.qualname != caller.qualname
    ]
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
_PLUMBING_NAME = re.compile(r"^_?(re)?(alloc|allocate|resize|reserve|free|lock|unlock|grow)", re.I)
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
        for ref in index.calls_from(item.qualname):
            resolved = resolve_call(ref, item, index, repo_map.ranks, src)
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
                if ambiguous_resolution(ref, item, resolved, src):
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
        # Allocation/resize helpers go last so the algorithm (two_means) gets the budget.
        algo = [pair for pair in pairs if not _PLUMBING_NAME.search(pair[1].qualname.rsplit("::", 1)[-1])]
        if algo:
            pairs = algo
        kept = [
            (ref, callee)
            for ref, callee in pairs
            # Glue in the binding file (shape checks, ParallelFor) is not the mechanism.
            if not (depth >= 2 and _is_binding_file(src, callee.path))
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
                # Booster.update -> LGBM_BoosterUpdateOneIter: the namesake call is the path;
                # ResetTrainingData-style side calls would spend the budget first.
                verb = item.qualname.rsplit(".", 1)[-1].lower().strip("_")
                namesake = [pair for pair in native_bound if len(verb) > 3 and verb in pair[1].qualname.lower()]
                if namesake and native_bound[0] in namesake:
                    native_bound = namesake
                kept = native_bound[:2]
        added: list[str] = []
        # Claim budget in priority order, then put the batch at the queue front in that order.
        batch_start = len(queue)
        for ref, callee in kept[:3]:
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
