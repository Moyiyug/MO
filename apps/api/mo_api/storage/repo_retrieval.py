"""Search-first repository retrieval (default ``repo_retrieval_mode=search_first``).

Ingest no longer runs a neural embedder over every chunk. Each chunk gets a
cheap feature-hashed bag-of-identifiers vector (``LexicalHashEmbedder``) so the
existing Chroma publish/verify/GC path stays unchanged. Queries then:

1. rank the repo's chunks with BM25 over split identifiers, plus bonuses when a
   query term names a defined symbol (ctags-style ``def``/``class``/C++
   function heads) or a path segment. Chinese questions are expanded with a
   small zh->code glossary first;
2. embed only the top candidates (and the query) with the dense model, lazily
   and through the shared embedding cache, and blend the two rankings. When
   the keyword/symbol hit already covers the query, or no dense model is
   available, the dense step is skipped.

The dense model is the local ONNX MiniLM, or the optional cloud embedder.
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
from collections import Counter, OrderedDict
from dataclasses import dataclass
from typing import Any

import numpy as np

from ..adapters.embeddings.local_repo_embedding import (
    DIMENSION,
    EmbeddingIdentity,
)

LEXICAL_PREPROCESS_VERSION = "lexical-hash-ident-v1"

_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+(?:\.[0-9]+)?|[\u3400-\u9fff]+")
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+[0-9]*|[A-Z]+[0-9]*|[0-9]+")
_STOP = frozenset(
    """
    a an and are as at be by for from has have if in into is it its of on or the this to was were will with
    self cls def class return import none true false not elif else try except pass raise yield lambda while
    int void const auto static unsigned char bool float double long size_t std include define endif ifdef ifndef
    public private protected struct template typename namespace using new delete nullptr this inline virtual
    var let function null undefined
    """.split()
)


def split_identifier(token: str) -> list[str]:
    """``searchKnnCloserFirst`` -> [searchknncloserfirst, search, knn, closer, first]."""
    whole = token.lower()
    parts: list[str] = []
    pieces = [piece for piece in token.split("_") if piece]
    for piece in pieces:
        if len(pieces) > 1:
            parts.append(piece.lower())
        parts.extend(match.group(0).lower() for match in _CAMEL.finditer(piece))
    out = [whole] if len(whole) >= 2 else []
    for part in dict.fromkeys(parts):
        if len(part) >= 2 and part != whole:
            out.append(part)
    return out


def code_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    for match in _WORD.finditer(text or ""):
        word = match.group(0)
        if "\u3400" <= word[0] <= "\u9fff":
            if len(word) == 1:
                tokens.append(word)
            else:
                tokens.extend(word[i : i + 2] for i in range(len(word) - 1))
            continue
        for token in split_identifier(word):
            if token not in _STOP:
                tokens.append(token)
    return tokens


# Chinese research questions vs English code: map common concepts to the words
# code and docs actually use. Keys are matched as substrings of the question.
ZH_GLOSSARY: dict[str, tuple[str, ...]] = {
    "近邻": ("knn", "neighbor", "neighbors", "nearest"),
    "最近邻": ("knn", "nearest", "neighbor"),
    "邻居": ("neighbor", "neighbors", "links"),
    "搜索": ("search", "query", "find"),
    "检索": ("search", "query", "retrieve"),
    "查询": ("query", "search"),
    "插入": ("insert", "add", "addpoint"),
    "添加": ("add", "insert", "addpoint"),
    "删除": ("delete", "remove", "markdelete", "deleted"),
    "替换": ("replace", "replacedeleted"),
    "更新": ("update", "updatepoint"),
    "索引": ("index", "indexing"),
    "建图": ("build", "construction", "graph", "connect"),
    "构建": ("build", "construction", "construct"),
    "图": ("graph", "links", "layer"),
    "层": ("layer", "level", "layers"),
    "分层": ("layer", "level", "hierarchical"),
    "入口": ("entry", "enterpoint", "entrypoint", "main"),
    "距离": ("distance", "dist", "space", "l2", "ip"),
    "内积": ("inner", "product", "ip", "innerproduct"),
    "欧氏": ("l2", "euclidean", "distance"),
    "余弦": ("cosine", "normalize"),
    "向量": ("vector", "vectors", "embedding", "data"),
    "维度": ("dim", "dimension", "dimensions"),
    "参数": ("param", "params", "parameter", "ef", "m"),
    "序列化": ("save", "load", "serialize", "pickle", "saveindex", "loadindex"),
    "保存": ("save", "saveindex", "write"),
    "加载": ("load", "loadindex", "read"),
    "多线程": ("thread", "threads", "parallel", "mutex", "lock"),
    "并行": ("parallel", "thread", "threads"),
    "线程": ("thread", "threads", "mutex"),
    "锁": ("lock", "mutex"),
    "内存": ("memory", "alloc", "malloc", "resize"),
    "扩容": ("resize", "resizeindex", "capacity", "max", "elements"),
    "容量": ("capacity", "max", "elements", "resize"),
    "过滤": ("filter", "filterfunctor", "allowed"),
    "暴力": ("brute", "bruteforce", "exact"),
    "精确": ("exact", "brute", "bruteforce"),
    "召回": ("recall", "accuracy"),
    "绑定": ("binding", "bindings", "pybind", "python"),
    "接口": ("api", "interface", "binding"),
    "访问": ("visited", "visit", "list"),
    "启发": ("heuristic", "getneighborsbyheuristic"),
    "随机": ("random", "level", "seed", "generator"),
    "训练": ("train", "training", "epoch", "optimizer"),
    "损失": ("loss", "compute", "computeloss"),
    "推理": ("detect", "inference", "predict", "forward"),
    "检测": ("detect", "detection", "detectmultibackend"),
    "预测": ("predict", "pred", "inference"),
    "模型": ("model", "models"),
    "网络": ("model", "network", "backbone", "head"),
    "骨干": ("backbone",),
    "检测头": ("detect", "head"),
    "锚框": ("anchor", "anchors", "autoanchor"),
    "锚点": ("anchor", "anchors"),
    "非极大值抑制": ("nms", "non", "max", "suppression"),
    "抑制": ("nms", "suppression"),
    "数据增强": ("augment", "augmentations", "mosaic", "mixup", "hsv"),
    "增强": ("augment", "augmentation", "mosaic"),
    "数据集": ("dataset", "dataloader", "loadimagesandlabels"),
    "数据加载": ("dataloader", "dataloaders", "loader", "dataset"),
    "加载数据": ("dataloader", "dataloaders", "loader", "dataset"),
    "标签": ("label", "labels"),
    "评估": ("val", "evaluate", "metrics", "map"),
    "验证": ("val", "validate", "validation"),
    "指标": ("metrics", "map", "precision", "recall"),
    "精度": ("precision", "accuracy", "map"),
    "导出": ("export", "onnx", "tensorrt", "torchscript"),
    "部署": ("export", "deploy", "onnx"),
    "超参数": ("hyp", "hyperparameters", "hyps", "evolve"),
    "学习率": ("lr", "scheduler", "lr0", "lrf"),
    "优化器": ("optimizer", "sgd", "adam", "smartoptimizer"),
    "调度": ("scheduler", "lr"),
    "权重": ("weights", "checkpoint", "ckpt"),
    "断点": ("resume", "checkpoint"),
    "早停": ("earlystopping", "patience"),
    "指数移动平均": ("ema", "modelema"),
    "滑动平均": ("ema", "modelema"),
    "混合精度": ("amp", "autocast", "scaler"),
    "分布式": ("ddp", "distributed", "rank", "world"),
    "配置": ("config", "cfg", "yaml", "args"),
    "命令行": ("argparse", "parse", "opt", "args"),
    "日志": ("log", "logger", "logging", "callbacks"),
    "可视化": ("plot", "plots", "visualize"),
    "绘图": ("plot", "plots"),
    "缩放": ("scale", "letterbox", "resize"),
    "坐标": ("xyxy", "xywh", "coords", "box"),
    "边界框": ("box", "bbox", "xyxy", "boxes"),
    "交并比": ("iou", "bbox", "box"),
    "卷积": ("conv", "convolution"),
    "注意力": ("attention",),
    "缓存": ("cache",),
    "测试": ("test", "tests"),
    "安装": ("install", "setup", "pip", "requirements"),
    "依赖": ("requirements", "dependencies", "install"),
    "编译": ("build", "compile", "cmake", "setup"),
    "示例": ("example", "examples"),
    "用法": ("usage", "example"),
}


_ZH_FUNCTION_CHARS = frozenset("的是怎么如何什哪吗呢了在和与及中个这那有为把被对从到就都也还请一下些")


def expand_query(text: str) -> list[tuple[str, float]]:
    """Weighted query terms: literal tokens (1.0) then glossary expansions (0.6)."""
    weights: dict[str, float] = {}
    for token in code_tokens(text):
        if "\u3400" <= token[0] <= "\u9fff":
            continue  # matched through the glossary, not as code tokens
        weights[token] = max(weights.get(token, 0.0), 1.0)
    for key, terms in ZH_GLOSSARY.items():
        if key in (text or ""):
            for term in terms:
                weights[term] = max(weights.get(term, 0.0), 0.6)
    # Chinese bigrams still help on Chinese docs (README.zh-CN etc.); skip
    # bigrams made of question words and particles.
    for token in code_tokens(text):
        if "\u3400" <= token[0] <= "\u9fff" and not any(ch in _ZH_FUNCTION_CHARS for ch in token):
            weights[token] = max(weights.get(token, 0.0), 0.3)
    return list(weights.items())


_DEF_PATTERNS = (
    re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)", re.M),
    re.compile(r"^\s*class\s+([A-Za-z_]\w*)", re.M),
    re.compile(r"^\s*(?:template\s*<[^>]*>\s*)?(?:class|struct|enum(?:\s+class)?)\s+([A-Za-z_]\w*)\s*(?:[:{]|final)", re.M),
    # C/C++ function heads: "type name(args) [const] {" (also on the next line).
    re.compile(r"^[ \t]*(?:[\w:<>,\*&~ \t]+?[\s\*&])?([A-Za-z_~][\w:~]*)\s*\([^;{}()]*\)\s*(?:const\s*)?(?:override\s*)?(?:noexcept\s*)?\{", re.M),
    re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)", re.M),
    re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)", re.M),
    re.compile(r"^\s*m\.def\(\s*\"(\w+)\"", re.M),
    re.compile(r"\.def\(\s*\"(\w+)\"", re.M),
)
_NOT_FUNCS = frozenset({"if", "for", "while", "switch", "return", "sizeof", "catch", "else"})


def defined_symbols(text: str) -> set[str]:
    names: set[str] = set()
    for pattern in _DEF_PATTERNS:
        for match in pattern.finditer(text or ""):
            name = match.group(1).split("::")[-1].lstrip("~")
            if name and name not in _NOT_FUNCS:
                names.add(name)
    return names


def _path_tokens(locator: str) -> set[str]:
    path = (locator or "").split("#", 1)[0]
    out: set[str] = set()
    for segment in re.split(r"[/\\.\-]+", path):
        if segment:
            out.update(split_identifier(segment))
    return out


@dataclass
class LexicalHit:
    index: int
    score: float
    coverage: float


class LexicalIndex:
    """BM25 over split identifiers, with symbol-definition and path bonuses."""

    K1 = 1.2
    B = 0.75

    def __init__(self, documents: list[str], locators: list[str]) -> None:
        self.documents = documents
        self.locators = locators
        self._tf = [Counter(code_tokens(doc)) for doc in documents]
        self._len = [sum(tf.values()) or 1 for tf in self._tf]
        self._avg = (sum(self._len) / len(self._len)) if self._len else 1.0
        df: Counter[str] = Counter()
        for tf in self._tf:
            df.update(tf.keys())
        self._df = df
        self._symbols: list[set[str]] = []
        self._symbol_parts: list[set[str]] = []
        for doc in documents:
            names = defined_symbols(doc)
            self._symbols.append({name.lower() for name in names})
            parts: set[str] = set()
            for name in names:
                parts.update(split_identifier(name))
            self._symbol_parts.append(parts)
        self._paths = [_path_tokens(locator) for locator in locators]
        self.n = len(documents)

    def idf(self, term: str) -> float:
        df = self._df.get(term, 0)
        return math.log(1.0 + (self.n - df + 0.5) / (df + 0.5))

    def search(self, query: str, k: int) -> list[LexicalHit]:
        terms = expand_query(query)
        if not terms or not self.n:
            return []
        total_weight = sum(weight for _term, weight in terms) or 1.0
        idfs = {term: self.idf(term) for term, _w in terms}
        hits: list[LexicalHit] = []
        for index in range(self.n):
            tf = self._tf[index]
            length = self._len[index]
            score = 0.0
            covered = 0.0
            for term, weight in terms:
                idf = idfs[term]
                count = tf.get(term, 0)
                matched = False
                if count:
                    score += weight * idf * (count * (self.K1 + 1)) / (
                        count + self.K1 * (1 - self.B + self.B * length / self._avg)
                    )
                    matched = True
                if term in self._symbols[index]:
                    score += weight * idf * 2.5
                    matched = True
                elif term in self._symbol_parts[index]:
                    score += weight * idf * 0.8
                    matched = True
                if term in self._paths[index]:
                    score += weight * idf * 1.2
                    matched = True
                if matched:
                    covered += weight
            if score > 0:
                hits.append(LexicalHit(index, score, covered / total_weight))
        hits.sort(key=lambda hit: (-hit.score, hit.index))
        return hits[:k]


class LexicalHashEmbedder:
    """Feature-hashed identifier vector (384-d, L2). Microseconds per chunk, no model."""

    def __init__(self) -> None:
        seed = hashlib.sha256(LEXICAL_PREPROCESS_VERSION.encode("utf-8")).hexdigest()
        self.fingerprint_parts = EmbeddingIdentity(
            model_weights_hash=hashlib.sha256(f"weights:{seed}".encode()).hexdigest(),
            tokenizer_hash=hashlib.sha256(f"tokenizer:{seed}".encode()).hexdigest(),
            preprocess_version=LEXICAL_PREPROCESS_VERSION,
            dimension=DIMENSION,
            normalization="l2",
        )

    @property
    def fingerprint(self) -> str:
        return self.fingerprint_parts.digest()

    @staticmethod
    def _bucket(token: str) -> tuple[int, float]:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        value = int.from_bytes(digest, "little")
        return value % DIMENSION, (1.0 if (value >> 63) & 1 else -1.0)

    def _vector(self, text: str) -> np.ndarray:
        vector = np.zeros(DIMENSION, dtype=np.float32)
        for token, count in Counter(code_tokens(text)).items():
            slot, sign = self._bucket(token)
            vector[slot] += sign * (1.0 + math.log(count))
        norm = float(np.linalg.norm(vector))
        if norm == 0.0:
            vector[0] = 1.0
            return vector
        return vector / norm

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text).tolist() for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text).tolist()


_LEXICAL_FINGERPRINT: str | None = None


def lexical_fingerprint() -> str:
    global _LEXICAL_FINGERPRINT
    if _LEXICAL_FINGERPRINT is None:
        _LEXICAL_FINGERPRINT = LexicalHashEmbedder().fingerprint
    return _LEXICAL_FINGERPRINT


# --------------------------------------------------------------------------- per-collection index cache

_INDEX_CACHE: OrderedDict[tuple[str, str, int], tuple[LexicalIndex, list[dict[str, Any]]]] = OrderedDict()
_INDEX_LOCK = threading.Lock()
_INDEX_CACHE_MAX = 8


def load_collection_index(collection: Any, *, key_root: str, canonical: str) -> tuple[LexicalIndex, list[dict[str, Any]]]:
    """Build (or reuse) the lexical index of one published collection."""
    count = int(collection.count())
    key = (key_root, str(getattr(collection, "name", "")), count)
    with _INDEX_LOCK:
        cached = _INDEX_CACHE.get(key)
        if cached is not None:
            _INDEX_CACHE.move_to_end(key)
            return cached
    documents: list[str] = []
    metas: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = collection.get(
            where={"source_uri": canonical},
            include=["documents", "metadatas"],
            limit=1000,
            offset=offset,
        )
        page_docs = list(page.get("documents") or [])
        if not page_docs:
            break
        documents.extend(str(doc or "") for doc in page_docs)
        metas.extend(dict(meta or {}) for meta in (page.get("metadatas") or []))
        offset += len(page_docs)
        if offset >= count:
            break
    index = LexicalIndex(documents, [str(meta.get("locator", "")) for meta in metas])
    with _INDEX_LOCK:
        _INDEX_CACHE[key] = (index, metas)
        while len(_INDEX_CACHE) > _INDEX_CACHE_MAX:
            _INDEX_CACHE.popitem(last=False)
    return index, metas


@dataclass
class RankedChunk:
    index: int
    score: float  # 0..1, higher is better
    lexical_rank: int | None
    dense_rank: int | None


def blend(
    lexical: list[LexicalHit],
    dense_scores: dict[int, float] | None,
    n: int,
    *,
    dense_weight: float = 0.35,
) -> list[RankedChunk]:
    """Blend normalized BM25 with cosine of the candidates. No dense -> lexical order."""
    if not lexical:
        return []
    top = lexical[0].score or 1.0
    ranked: list[RankedChunk] = []
    dense_order: dict[int, int] = {}
    if dense_scores:
        for rank, (index, _score) in enumerate(sorted(dense_scores.items(), key=lambda kv: -kv[1])):
            dense_order[index] = rank
    for rank, hit in enumerate(lexical):
        lex = hit.score / top
        if dense_scores and hit.index in dense_scores:
            cos = max(0.0, min(1.0, dense_scores[hit.index]))
            score = (1 - dense_weight) * lex + dense_weight * cos
        else:
            score = lex
        ranked.append(RankedChunk(hit.index, score, rank, dense_order.get(hit.index)))
    ranked.sort(key=lambda item: (-item.score, item.lexical_rank or 0))
    return ranked[:n]


def lexical_is_confident(hits: list[LexicalHit], n: int) -> bool:
    """The keyword/symbol hit already covers the question; vectors would not help."""
    if not hits:
        return False
    top = hits[0]
    if top.coverage < 0.75:
        return False
    if len(hits) <= n:
        return True
    return hits[n].score <= top.score * 0.6
