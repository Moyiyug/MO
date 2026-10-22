"""Local ONNX sentence embedder for the paper scout's coarse 'same field' filter.

Primary model: bge-small-en-v1.5 (Xenova int8 export, ~34 MB; CLS pooling). Fallback:
multilingual-e5-small (Xenova int8, ~118 MB; mean pooling, 'passage: ' prefix). Files are fetched
once into ``<runtime_dir>/models`` from hf-mirror.com first, then huggingface.co. Nothing here
needs an API key. numpy, onnxruntime and tokenizers come in with chromadb.
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_HOSTS = ("hf-mirror.com", "huggingface.co")
MAX_TOKENS = 512


@dataclass(frozen=True)
class ModelSpec:
    name: str
    repo: str
    onnx_files: tuple[str, ...]  # tried in order (int8 first)
    pooling: str  # cls | mean
    prefix: str = ""


BGE_SMALL = ModelSpec(
    "bge-small-en-v1.5", "Xenova/bge-small-en-v1.5", ("onnx/model_quantized.onnx", "onnx/model.onnx"), "cls"
)
E5_SMALL = ModelSpec(
    "multilingual-e5-small",
    "Xenova/multilingual-e5-small",
    ("onnx/model_quantized.onnx", "onnx/model.onnx"),
    "mean",
    "passage: ",
)


def download_model(spec: ModelSpec, dest: Path, hosts=DEFAULT_HOSTS, fetch=None) -> Path | None:
    """Fetch tokenizer.json and an ONNX file. ``fetch(url) -> bytes | None`` is injectable for tests."""
    dest.mkdir(parents=True, exist_ok=True)
    fetch = fetch or _http_fetch
    tok = dest / "tokenizer.json"
    model = dest / "model.onnx"
    if tok.exists() and model.exists() and model.stat().st_size > 1000:
        return dest
    for remote, target in [("tokenizer.json", tok), *[(f, model) for f in spec.onnx_files]]:
        if target.exists() and target.stat().st_size > 1000:
            continue
        for host in hosts:
            data = fetch(f"https://{host}/{spec.repo}/resolve/main/{remote}")
            if data and len(data) > 1000:
                tmp = target.with_suffix(target.suffix + ".part")
                tmp.write_bytes(data)
                os.replace(tmp, target)
                break
        if target == model and target.exists():
            break
    return dest if tok.exists() and model.exists() else None


def _http_fetch(url: str) -> bytes | None:
    try:
        import httpx

        with httpx.stream("GET", url, timeout=60, follow_redirects=True) as response:
            if response.status_code != 200:
                return None
            return b"".join(response.iter_bytes())
    except Exception:
        return None


class PaperEmbedder:
    """Lazy, thread-limited. ``embed_documents`` returns L2-normalised vectors."""

    def __init__(self, model_dir: Path, spec: ModelSpec, threads: int = 2):
        self._dir = model_dir
        self._spec = spec
        self._threads = threads
        self._lock = threading.Lock()
        self._session = None
        self._tokenizer = None

    @property
    def name(self) -> str:
        return self._spec.name

    def _load(self):
        if self._session is not None:
            return
        import onnxruntime as ort
        from tokenizers import Tokenizer

        options = ort.SessionOptions()
        options.intra_op_num_threads = self._threads
        options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(self._dir / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        tok = Tokenizer.from_file(str(self._dir / "tokenizer.json"))
        tok.enable_truncation(MAX_TOKENS)
        tok.enable_padding()
        self._tokenizer = tok

    def embed_query(self, text: str) -> list[float]:
        """e5 models expect ``query: `` on the query side and ``passage: `` on documents."""
        prefix = "query: " if self._spec.prefix == "passage: " else self._spec.prefix
        return self.embed_documents([text], prefix=prefix)[0]

    def embed_documents(self, texts: list[str], batch: int = 16, prefix: str | None = None) -> list[list[float]]:
        import numpy as np

        with self._lock:
            self._load()
            names = {item.name for item in self._session.get_inputs()}
            out: list[list[float]] = []
            for start in range(0, len(texts), batch):
                chunk = [(self._spec.prefix if prefix is None else prefix) + (t or "") for t in texts[start : start + batch]]
                enc = self._tokenizer.encode_batch(chunk)
                ids = np.array([e.ids for e in enc], dtype=np.int64)
                mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
                feed = {"input_ids": ids, "attention_mask": mask}
                if "token_type_ids" in names:
                    feed["token_type_ids"] = np.zeros_like(ids)
                hidden = self._session.run(None, feed)[0]
                if self._spec.pooling == "cls":
                    vec = hidden[:, 0]
                else:
                    vec = (hidden * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
                vec = vec / np.linalg.norm(vec, axis=1, keepdims=True)
                out.extend(row.tolist() for row in vec)
            return out


def load_paper_embedder(runtime_dir: str, hosts=DEFAULT_HOSTS, fetch=None):
    """bge-small first, multilingual-e5-small as a fallback. None when neither can be obtained."""
    root = Path(runtime_dir) / "models"
    for spec in (BGE_SMALL, E5_SMALL):
        folder = download_model(spec, root / f"{spec.name}-int8", hosts=hosts, fetch=fetch)
        if folder is not None:
            return PaperEmbedder(folder, spec)
    return None
