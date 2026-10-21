"""paper-qa 适配器（MO_Backend §7.3）。

PaperQA reads user-declared papers (materialized to local PDF/text by
``services/papers/materialize.py``) and answers research questions with
page-cited evidence. Configuration:

- LLM: the THINKING role writes the answer, the FAST role writes per-chunk
  evidence summaries (DeepSeek via LiteLLM in the default profiles).
- Embeddings: Qwen ``text-embedding-v4`` over DashScope's OpenAI-compatible
  endpoint when ``QWEN_API_KEY`` is set; otherwise PaperQA's sparse keyword
  embedding (works offline, lower recall).
- Prompts: answers and summaries in simplified Chinese; each evidence summary
  also returns a verbatim English quote, which is checked against the chunk.
- One ``Docs`` per paper set, cached in memory and pickled under
  ``paper_index_dir/docs`` so re-runs and further questions do not re-embed.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import pickle
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

logger = logging.getLogger("mo_api.paperqa")

from ...adapters.model_gateway.gateway import ModelGateway, get_model_gateway
from ...config import get_settings
from ...models.model import ModelRole
from .base import PaperAnswer, PaperContext, PaperResearchAdapter, PaperResearchError

DOCS_CACHE_VERSION = "pqa-docs-v1"
CHUNK_CHARS = 3000
CHUNK_OVERLAP = 300

# LiteLLM's local catalog may lack DeepSeek long-context metadata.
# Register deepseek-flash and deepseek-v4-pro (not a retired flash alias).
# 来源: https://api-docs.deepseek.com/quick_start/pricing

_DEEPSEEK_PRO_COST = {
    "max_input_tokens": 1_000_000,
    "max_output_tokens": 384_000,
    "max_tokens": 1_000_000,
    "input_cost_per_token": 4.35e-7,
    "output_cost_per_token": 8.7e-7,
    "supports_function_calling": True,
    "supports_parallel_function_calling": True,
    "supports_vision": False,
}
_DEEPSEEK_FLASH_COST = {
    "max_input_tokens": 1_000_000,
    "max_output_tokens": 384_000,
    "max_tokens": 1_000_000,
    "input_cost_per_token": 1.4e-7,
    "output_cost_per_token": 2.8e-7,
    "supports_function_calling": True,
    "supports_parallel_function_calling": True,
    "supports_vision": False,
}

_DEEPSEEK_V4_MODEL_COST = {
    "deepseek/deepseek-v4-pro": {**_DEEPSEEK_PRO_COST},
    "deepseek-v4-pro": {**_DEEPSEEK_PRO_COST},
    "deepseek/deepseek-flash": {**_DEEPSEEK_FLASH_COST},
    "deepseek-flash": {**_DEEPSEEK_FLASH_COST},
}

_DEEPSEEK_V4_MODEL_INFO = {
    "deepseek-v4-pro": {"mode": "chat", **_DEEPSEEK_PRO_COST},
    "deepseek-flash": {"mode": "chat", **_DEEPSEEK_FLASH_COST},
}


def _register_deepseek_v4_models() -> None:
    """Register DeepSeek long-context metadata in LiteLLM's local catalog.

    Idempotent: repeated calls are no-ops for keys already present.
    """
    try:
        import litellm
    except ImportError:
        return

    # 注册到 litellm.model_cost（paper-qa / lmi 的 max_input_tokens 查询入口）
    for key, info in _DEEPSEEK_V4_MODEL_COST.items():
        if key not in litellm.model_cost:
            litellm.model_cost[key] = info  # type: ignore[index]

    # 注册到 litellm.model_info（litellm 内部的 get_model_info 使用）
    if hasattr(litellm, "model_info"):
        for key, info in _DEEPSEEK_V4_MODEL_INFO.items():
            if key not in litellm.model_info:
                litellm.model_info[key] = info  # type: ignore[index]


def _sanitize_error(message: str) -> str:
    text = message or "paper research failed"
    text = re.sub(r"ghp_[A-Za-z0-9]+", "[REDACTED]", text)
    text = re.sub(r"sk-[A-Za-z0-9]{8,}", "[REDACTED]", text)
    text = re.sub(r"(?i)(token|api[_-]?key)\s*[:=]\s*\S+", r"\1=[REDACTED]", text)
    return text[:500]


def _doc_failure_code(exc: BaseException) -> str:
    text = str(exc).lower()
    if "429" in text or "too many requests" in text or "rate limit" in text:
        return "METADATA_RATE_LIMITED"
    if "quota" in text and ("403" in text or "401" in text or "refused" in text):
        return "EMBEDDING_QUOTA_EXHAUSTED"
    if "embedding" in text:
        return "EMBEDDING_FAILED"
    return "DOCUMENT_ADD_FAILED"


# ----------------------------------------------------------------- prompts

SYSTEM_PROMPT_ZH = (
    "你是严谨的论文精读助手，读者是想弄懂论文并对照代码实现的工程师。"
    "只根据给定的论文摘录作答，不使用摘录之外的知识。"
    "用简体中文；术语第一次出现时附英文原词，例如“分层可导航小世界图（HNSW）”。"
    "数字、公式、参数名和实验条件必须与摘录一致，不能推算、换算或补充摘录里没有的数字。"
)

SUMMARY_JSON_SYSTEM_ZH = (
    "阅读下面的论文摘录，提取能帮助回答问题的信息。"
    "你的结果会和其他摘录的结果一起交给另一个模型写最终答案。"
    "只输出 JSON：\n\n"
    '{{\n  "summary": "...",\n  "quote": "...",\n  "relevance_score": 0-10,\n'
    '  "measurement": null\n}}\n\n'
    "summary：简体中文，{summary_length}；直接陈述内容，不要以“摘录给出/摘录显示”开头；保留具体数字、公式、参数名和实验条件"
    "（数据集、指标、硬件），只写摘录里有的内容。\n"
    "quote：从摘录中逐字复制最能支撑 summary 的一到两句原文，保持原语言，"
    "不翻译、不改写、不加省略号，不超过 60 个英文单词。\n"
    "relevance_score：0 到 10 的整数，表示摘录与问题的相关程度。\n"
    "measurement：只有当 quote 报告了某个具名方法/模型在具名数据集上的具体实验数值时，"
    '写成 {{"model": "...", "dataset": "...", "metric": "...", "value": "...", "setting": "..."}}；'
    "model、dataset、value 从摘录原样复制，metric 写指标名（如 Recall、mAP、构建时间、内存），"
    "setting 写参数/硬件等条件，没有就留空字符串；其他情况一律为 null。\n"
    "摘录与问题无关时，summary 和 quote 留空，relevance_score 为 0。"
    "三个字段每次都必须输出。"
)

QA_RULES_ZH = (
    "写作要求：用简体中文。第一段用一到两句话直接给出结论；"
    "然后用以“- ”开头的列表分点展开，三到六点，每点一到三句，每点只讲一件事。"
    "每个句子末尾都要带引用键。数字和单位只能照抄上下文中出现过的，不换算、不估计；"
    "上下文没有的内容不要写，问题中上下文覆盖不到的部分写“论文摘录未涉及”。"
    "公式用纯文本书写（例如 l = floor(-ln(unif(0,1)) * mL)），不要用 LaTeX。"
    "不要输出标题，不要写总结段。\n\n"
)


def _qa_prompt(base: str) -> str:
    marker = "Answer ({answer_length}):"
    if marker in base:
        return base.replace(marker, QA_RULES_ZH + "回答（{answer_length}）：")
    return base + "\n\n" + QA_RULES_ZH


@dataclass
class PaperDoc:
    """One local paper file plus its citation identity."""

    path: str
    docname: str
    citation: str
    source_url: str = ""
    kind: str = "pdf"
    content_hash: str = ""


_CITE_GROUP = re.compile(r"\(([^()]*?\b(?:pages?|chunk)\s[^()]*?)\)")
_NUMBER = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)*)(\s?%|x|×)?")


_FOLD = {"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff"}


def _norm_map(text: str) -> tuple[str, list[int]]:
    """Lowercased text with collapsed whitespace and joined hyphen breaks.

    Returns the normalized string and, for each of its characters, the offset
    of the source character, so a match can be cut verbatim from the source.
    """
    out: list[str] = []
    pos: list[int] = []
    raw = text or ""
    i, n = 0, len(raw)
    while i < n:
        ch = raw[i]
        if ch == "-" and i + 1 < n and raw[i + 1] in "\r\n" and out and out[-1].isalnum():
            j = i + 1
            while j < n and raw[j].isspace():
                j += 1
            if j < n and raw[j].isalnum():
                i = j
                continue
        if ch.isspace():
            if out and out[-1] != " ":
                out.append(" ")
                pos.append(i)
            i += 1
            continue
        folded = _FOLD.get(ch, ch).lower()
        for piece in folded:
            out.append(piece)
            pos.append(i)
        i += 1
    while out and out[-1] == " ":
        out.pop()
        pos.pop()
    return "".join(out), pos


def _norm(text: str) -> str:
    return _norm_map(text)[0]


def verify_quote(quote: str, chunk: str) -> str:
    """Return the quote as it appears in ``chunk`` (verbatim) or "" when absent."""
    q = (quote or "").strip().strip('"“”')
    if len(q) < 12:
        return ""
    nq = _norm(q)
    nc, pos = _norm_map(chunk)
    start, size = -1, 0
    if nq and nq in nc:
        start, size = nc.index(nq), len(nq)
    else:
        match = SequenceMatcher(None, nc, nq, autojunk=False).find_longest_match(0, len(nc), 0, len(nq))
        if match.size >= max(40, int(len(nq) * 0.7)):
            start, size = match.a, match.size
    if start < 0 or not pos:
        return ""
    first = pos[start]
    last = pos[min(start + size, len(pos)) - 1]
    return re.sub(r"\s+", " ", (chunk or "")[first : last + 1]).strip()


_CLAIM_SPLIT = re.compile(r"(?<=[；;。])|(?<=[，,])(?=[^，,；;。]*\d)")
_CLAIM_NUMBER = re.compile(r"(?<![A-Za-z0-9_.])\d+(?:\.\d+)?(?![A-Za-z0-9_])")
MIXED_ROW_NOTE = "（⚠ 这几个数字在原文中不在同一行/同一句，可能是表格错位，请对照原文）"


_RESULT_NUMBER = re.compile(
    r"(?<![A-Za-z0-9_.=×x/∙·])(\d+\.\d+|\d+)(?![A-Za-z0-9_./×∙·])"
)


def _claim_numbers(text: str) -> list[str]:
    """Result-like numbers of a clause: decimals and percentages.

    Parameter settings (M=16), sizes (5M, 1024 维), dimensions (13×13), slash lists
    (94/95/370) and integers without a percent sign are conditions or deliberate
    aggregates, not table cells that can be stitched from different rows.
    """
    out = []
    for match in _RESULT_NUMBER.finditer(text or ""):
        n = match.group(1)
        tail = (text or "")[match.end(): match.end() + 2]
        if "." not in n and not tail.lstrip().startswith("%"):
            continue
        out.append(n)
    return list(dict.fromkeys(out))


def _table_like(line: str) -> bool:
    numbers = _CLAIM_NUMBER.findall(line)
    words = re.findall(r"[A-Za-z]{3,}", line)
    if len(numbers) < 2 or len(line) > 160 or re.search(r"[a-z]\.\s+[A-Z]", line):
        return False
    return len(words) <= len(numbers) + 3


def _source_units(chunk: str) -> list[str]:
    """Source lines plus prose sentences; a table-like line is a hard boundary (its own row)."""
    lines = [ln.strip() for ln in (chunk or "").splitlines() if ln.strip()]
    units: list[str] = list(lines)
    prose: list[str] = []

    def flush() -> None:
        if prose:
            units.extend(re.split(r"(?<=[.!?。])\s+(?=[A-Z(\[])", " ".join(prose)))
            prose.clear()

    for line in lines:
        if _table_like(line):
            flush()
        else:
            prose.append(line)
    flush()
    return units


_SUBJECT = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-+][A-Za-z0-9]+)*")
_STOP_SUBJECTS = {"map", "ap", "fps", "ms", "gb", "mb", "iou", "recall", "top", "and", "the", "vs", "data"}


def cross_row_claims(summary: str, chunk: str) -> list[str]:
    """Summary clauses that pin a table number on the wrong row's subject.

    PDF tables come out one row per line. For each result number (decimal or %),
    the clause's nearest preceding name (e.g. "VGG-M" in "VGG-M从59.2升至75.0") must
    appear on a table line that holds that number; when the name only appears on
    other table lines, the number was stitched from a different row.
    """
    lines = [ln.strip() for ln in (chunk or "").splitlines() if ln.strip()]
    table = [ln.lower() for ln in lines if _table_like(ln)]
    if not table:
        return []
    prose = [u.lower() for u in _source_units(chunk) if not _table_like(u)]
    flagged: list[str] = []
    for clause in re.split(r"(?<=[；;。，,、])", summary or ""):
        bad = False
        for match in _RESULT_NUMBER.finditer(clause):
            number = match.group(1)
            if "." not in number and not clause[match.end(): match.end() + 2].lstrip().startswith("%"):
                continue
            holders = [ln for ln in table if _has_number(ln, number)]
            if not holders:
                continue
            names = [m.group(0) for m in _SUBJECT.finditer(clause[: match.start()])]
            names = [n for n in names if n.lower() not in _STOP_SUBJECTS and len(n) >= 2]
            if not names:
                continue
            subject = names[-1].lower()
            if any(subject in ln for ln in holders):
                continue
            if any(subject in u and _has_number(u, number) for u in prose):
                continue  # the running text states it for this subject
            if any(subject in ln for ln in table):
                bad = True
                break
        if bad:
            flagged.append(clause.strip().rstrip("，,、"))
    return flagged


def _has_number(unit: str, number: str) -> bool:
    return re.search(rf"(?<![\d.]){re.escape(number)}(?![\d])", unit) is not None


_PREAMBLE = re.compile(r"^\s*(?:论文)?摘录(?:中)?(?:给出|报告|说明|显示|指出|列出|介绍|描述|提到|表明)(?:了)?[：:，,\s]*")


def strip_excerpt_preamble(summary: str) -> str:
    """'摘录给出 HNSW 的构建…' -> 'HNSW 的构建…' (the card already says it is from the paper).

    '摘录未说明…' stays: it is the honest 'not in this passage' answer.
    """
    text = _PREAMBLE.sub("", summary or "", count=1)
    return text if len(text) >= 4 else (summary or "")


def mark_cross_row_claims(summary: str, flagged: list[str]) -> str:
    out = summary
    for clause in flagged:
        body = clause.rstrip("；;。，,、")
        out = out.replace(body, body + MIXED_ROW_NOTE, 1)
    return out


def clean_measurement(raw: object, chunk: str, quote: str) -> dict[str, str] | None:
    """Keep a model-reported measurement only when the excerpt backs every part.

    The value's numbers must be in the verbatim quote, and the model and dataset
    names must appear in the chunk; otherwise the row stays a plain excerpt.
    """
    if not isinstance(raw, dict) or not quote:
        return None
    fields = {k: re.sub(r"\s+", " ", str(raw.get(k) or "")).strip()[:120] for k in ("model", "dataset", "metric", "value", "setting")}
    if not (fields["model"] and fields["dataset"] and fields["metric"] and fields["value"]):
        return None
    numbers = re.findall(r"\d+(?:\.\d+)?", fields["value"])
    quote_norm = _norm(quote)
    if not numbers or any(n not in quote_norm for n in numbers):
        return None
    chunk_norm = _norm(chunk)
    for key in ("model", "dataset"):
        if _norm(fields[key]) not in chunk_norm:
            return None
    return {k: v for k, v in fields.items() if v}


def best_sentence(summary: str, chunk: str, limit: int = 320) -> str:
    """Fallback quote: the chunk sentence sharing most terms with the summary."""
    sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", chunk or ""))
    terms = set(re.findall(r"[A-Za-z][A-Za-z\-]{2,}|\d+(?:\.\d+)?", summary or ""))
    if not terms:
        return ""
    best, score = "", 0
    for sentence in sentences:
        if len(sentence) < 30:
            continue
        hits = sum(1 for t in terms if t.lower() in sentence.lower())
        if hits > score:
            best, score = sentence, hits
    return best[:limit] if score >= 2 else ""


def _numbers(text: str) -> set[str]:
    found: set[str] = set()
    for match in _NUMBER.finditer(text or ""):
        value = match.group(1).replace(",", "")
        if value.isdigit() and len(value) == 1:
            continue  # single digits are list markers or counts in prose
        found.add(value)
    return found


def unsupported_numbers(answer: str, sources: list[str]) -> list[str]:
    """Numbers in ``answer`` (outside citations) that no source text contains."""
    body = _CITE_GROUP.sub(" ", answer or "")
    pool = _norm(" ".join(sources)).replace(",", "")
    return sorted(n for n in _numbers(body) if n not in pool)


def _pages(name: str) -> str | None:
    match = re.search(r"pages?\s+(\d+)(?:\s*-\s*(\d+))?", name or "")
    if not match:
        return None
    first, last = match.group(1), match.group(2)
    return first if not last or last == first else f"{first}-{last}"


def _section_for(raw_text: str, chunk: str, quote: str = "") -> str | None:
    """Nearest markdown heading before the quote (or the chunk start) in a text paper."""
    if not raw_text:
        return None
    index = -1
    if quote:
        index = raw_text.find(quote[:60])
    if index < 0:
        probe = (chunk or "").strip()[:80]
        index = raw_text.find(probe) if probe else -1
        if index >= 0 and quote:
            # The quote sits inside this chunk: move to its offset when found.
            inner = (chunk or "").find(quote[:60])
            if inner > 0:
                index += inner
    if index < 0:
        return None
    head = raw_text[:index]
    headings = re.findall(r"^#{1,4}\s+(.+)$", head, flags=re.MULTILINE)
    return headings[-1].strip()[:120] if headings else None


def _section_span(raw_text: str, chunk: str) -> str | None:
    """Headings covering a text chunk: the one before it plus any inside it."""
    first = _section_for(raw_text, chunk)
    inner = re.findall(r"^#{1,4}\s+(.+)$", chunk or "", flags=re.MULTILINE)
    names = [h.strip() for h in ([first] if first else []) + inner if h and h.strip()]
    names = list(dict.fromkeys(names))
    if not names:
        return None
    if len(names) == 1:
        return names[0][:60]
    return f"{_short_heading(names[0])} 至 {_short_heading(names[-1])}"


def _short_heading(name: str, limit: int = 28) -> str:
    name = name.strip()
    if len(name) <= limit:
        return name
    cut = name[:limit].rsplit(" ", 1)[0].rstrip(" :,-")
    return (cut or name[:limit]) + "…"


def zh_citations(answer: str, labels: dict[str, str] | None = None) -> str:
    """(Malkov2016 pages 4-5, Malkov2016 pages 6-6) -> （Malkov2016 第4–5、6页）.

    ``labels`` maps chunk names without pages ("Terven2023 chunk 15", text
    papers) to a readable section label ("Terven2023 § 9.1 YOLOv5").
    """
    labels = labels or {}

    def one(group: str) -> str:
        parts = [p.strip() for p in re.split(r"[,;，；]", group) if p.strip()]
        parts = [labels.get(p, p) for p in parts]
        by_doc: dict[str, list[str]] = {}
        for part in parts:
            match = re.match(r"(.+?)\s+pages?\s+(\d+)(?:\s*-\s*(\d+))?$", part)
            if match:
                first, last = match.group(2), match.group(3)
                label = first if not last or last == first else f"{first}–{last}"
                by_doc.setdefault(match.group(1).strip(), []).append(label)
            else:
                by_doc.setdefault(part, [])
        out = []
        for doc, pages in by_doc.items():
            uniq = list(dict.fromkeys(pages))
            out.append(f"{doc} 第{'、'.join(uniq)}页" if uniq else doc)
        return "（" + "；".join(out) + "）"

    text = _CITE_GROUP.sub(lambda m: one(m.group(1)), answer or "")
    return re.sub(r"[ \t]+（", "（", text)


_PQAC_GROUP = re.compile(
    r"[（(]\s*(pqac-[0-9a-f]{6,12}(?:\s*[,，、;；]\s*pqac-[0-9a-f]{6,12})*)\s*[)）]"
)
_PQAC = re.compile(r"pqac-[0-9a-f]{6,12}")


def resolve_context_keys(answer: str, names: dict[str, str]) -> str:
    """Replace raw ``pqac-…`` context keys the model left in the answer.

    PaperQA rewrites keys only in its exact ASCII form; models writing
    full-width brackets or no space leave raw keys behind.
    """

    def group(match: re.Match) -> str:
        keys = _PQAC.findall(match.group(1))
        labels = [names[k] for k in keys if k in names]
        return f"({', '.join(dict.fromkeys(labels))})" if labels else ""

    text = _PQAC_GROUP.sub(group, answer or "")
    return _PQAC.sub(lambda m: names.get(m.group(0), ""), text)


class PaperQAAdapter(PaperResearchAdapter):
    def __init__(
        self,
        model_gateway: ModelGateway | None = None,
        *,
        embedding_model: Any | None = None,
    ) -> None:
        self._gateway = model_gateway
        self._embedding_model = embedding_model
        self._docs: dict[str, Any] = {}
        self._docs_locks: dict[str, asyncio.Lock] = {}
        self.last_embedding_name: str | None = None

    def _ensure_gateway(self) -> ModelGateway:
        if self._gateway is None:
            self._gateway = get_model_gateway()
        return self._gateway

    def _llm_model_string(self, role: ModelRole = ModelRole.THINKING) -> str:
        """Return a LiteLLM provider/model string from a role slot (THINKING by default)."""
        profile = self._ensure_gateway().resolve_role(role)
        _register_deepseek_v4_models()
        return f"{profile.provider}/{profile.model_name}"

    def _resolve_embedding_model(self) -> Any | None:
        """Qwen text-embedding-v4 when QWEN_API_KEY is set; None → sparse."""
        if self._embedding_model is not None:
            return self._embedding_model
        if not os.environ.get("QWEN_API_KEY"):
            logger.info("PAPERQA_EMBEDDING_SPARSE (QWEN_API_KEY not set)")
            return None
        from ...adapters.embeddings.qwen_text_embedding import QwenTextEmbeddingModel

        settings = get_settings()
        self._embedding_model = QwenTextEmbeddingModel(
            name=str(getattr(settings, "paperqa_embedding_model", "text-embedding-v4")),
            dimension=int(getattr(settings, "paperqa_embedding_dimension", 1024)),
        )
        return self._embedding_model

    def _build_llm_config(self, llm_str: str) -> dict[str, Any]:
        """LiteLLM Router config for paper-qa/lmi.

        DeepSeek models use a 1M window regardless of catalog id. Match on
        provider, not a model-name substring, so flash and pro both qualify.
        Keys come from the provider's standard env var (DEEPSEEK_API_KEY) so
        they never sit inside the Settings object.
        """
        provider = llm_str.split("/", 1)[0].lower() if "/" in llm_str else ""
        if provider != "deepseek":
            return {}
        params: dict[str, Any] = {
            "model": llm_str,
            "timeout": 180,
        }
        base = os.environ.get("DEEPSEEK_BASE_URL", "").strip()
        if base:
            params["api_base"] = base
        return {
            "model_list": [{"model_name": llm_str, "litellm_params": params}],
            "max_input_tokens": 1_000_000,
            "max_output_tokens": 384_000,
        }

    def _settings(self, Settings: Any, *, embedding_name: str) -> Any:
        try:
            from paperqa.prompts import qa_prompt  # noqa: PLC0415
        except ImportError:  # stubbed paperqa in tests
            qa_prompt = ""

        settings = get_settings()
        llm = self._llm_model_string(ModelRole.THINKING)
        try:
            summary_llm = self._llm_model_string(ModelRole.FAST)
        except Exception:  # noqa: BLE001 - FAST slot optional
            summary_llm = llm
        llm_config = self._build_llm_config(llm)
        summary_config = self._build_llm_config(summary_llm)
        return Settings(
            llm=llm,
            summary_llm=summary_llm,
            embedding=embedding_name,
            llm_config=llm_config or None,
            summary_llm_config=summary_config or None,
            temperature=0.0,
            parsing={
                "use_doc_details": bool(getattr(settings, "paperqa_use_doc_details", False)),
                "multimodal": False,
                "reader_config": {"chunk_chars": CHUNK_CHARS, "overlap": CHUNK_OVERLAP},
            },
            answer={
                "evidence_k": int(getattr(settings, "paperqa_evidence_k", 12)),
                "answer_max_sources": int(getattr(settings, "paperqa_answer_max_sources", 6)),
                "evidence_summary_length": "80 到 150 字",
                "answer_length": "300 到 500 字",
                "evidence_relevance_score_cutoff": 3,
                "max_concurrent_requests": 6,
            },
            prompts={
                "system": SYSTEM_PROMPT_ZH,
                "summary_json_system": SUMMARY_JSON_SYSTEM_ZH,
                "qa": _qa_prompt(qa_prompt),
            },
        )

    # ------------------------------------------------------------ docs

    def _docs_key(self, docs: list[PaperDoc], embedding_name: str, dim: Any) -> str:
        basis = repr(
            (
                DOCS_CACHE_VERSION,
                CHUNK_CHARS,
                CHUNK_OVERLAP,
                embedding_name,
                dim,
                sorted((d.content_hash or _file_hash(d.path), d.docname, d.citation) for d in docs),
            )
        )
        return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:32]

    async def _load_docs(self, Docs: Any, docs: list[PaperDoc], pqa_settings: Any, embedding_model: Any, key: str) -> Any:
        lock = self._docs_locks.setdefault(key, asyncio.Lock())
        async with lock:
            if key in self._docs:
                return self._docs[key]
            cache_file = Path(get_settings().paper_index_dir) / "docs" / f"{key}.pkl"
            if cache_file.exists() and type(Docs).__module__ != "builtins" and getattr(Docs, "__module__", "").startswith("paperqa"):
                try:
                    loaded = pickle.loads(cache_file.read_bytes())  # noqa: S301 - our own cache file
                    if getattr(loaded, "texts", None):
                        self._docs[key] = loaded
                        return loaded
                except Exception:  # noqa: BLE001 - rebuild
                    logger.info("PAPERQA_DOCS_CACHE_UNREADABLE")
            collection = Docs()
            failed = 0
            codes: list[str] = []
            for doc in docs:
                try:
                    await collection.aadd(
                        doc.path,
                        citation=doc.citation or Path(doc.path).name,
                        docname=doc.docname or Path(doc.path).stem,
                        settings=pqa_settings,
                        embedding_model=embedding_model,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("paperqa aadd failed for %s: %s", Path(doc.path).name, _sanitize_error(str(exc)))
                    failed += 1
                    codes.append(_doc_failure_code(exc))
            if failed == len(docs):
                raise PaperResearchError(f"PAPERQA_ALL_DOCUMENTS_FAILED:{','.join(sorted(set(codes)))}")
            try:
                if not type(collection).__module__.startswith("paperqa"):
                    raise TypeError("not a paperqa Docs")
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                tmp = cache_file.with_suffix(".part")
                tmp.write_bytes(pickle.dumps(collection))
                tmp.replace(cache_file)
            except Exception as exc:  # noqa: BLE001 - cache is optional
                logger.info("PAPERQA_DOCS_CACHE_WRITE_FAILED %s", type(exc).__name__)
            self._docs[key] = collection
            return collection

    # ------------------------------------------------------------ query

    async def query_papers(
        self,
        doc_paths: list[str],
        question: str,
        *,
        task_id: str,
        papers: list[PaperDoc] | None = None,
    ) -> PaperAnswer:
        docs = list(papers or [])
        if not docs:
            docs = [
                PaperDoc(path=p, docname=Path(p).stem, citation=Path(p).name, source_url=p)
                for p in doc_paths
            ]
        if not docs:
            return PaperAnswer(answer="", contexts=[])

        try:
            from paperqa import Docs, Settings
        except ImportError as exc:
            raise PaperResearchError(
                "paper-qa is not installed; add paper-qa to requirements"
            ) from exc

        _register_deepseek_v4_models()
        index_dir = Path(get_settings().paper_index_dir) / task_id
        index_dir.mkdir(parents=True, exist_ok=True)

        embedding_model = self._resolve_embedding_model()
        embedding_name = getattr(embedding_model, "name", None) or "sparse"
        self.last_embedding_name = embedding_name
        pqa_settings = self._settings(Settings, embedding_name=embedding_name)
        key = self._docs_key(docs, embedding_name, getattr(embedding_model, "dimension", None))
        from ...adapters.model_gateway.cache_telemetry import call_site, install_litellm_callback

        install_litellm_callback()
        with call_site("paperqa.load"):
            collection = await self._load_docs(Docs, docs, pqa_settings, embedding_model, key)

        try:
            with call_site("paperqa.query"):
                session = await collection.aquery(
                    question,
                    settings=pqa_settings,
                    embedding_model=embedding_model,
                )
        except Exception as exc:
            raise PaperResearchError(_sanitize_error(str(exc))) from exc
        return self._to_answer(session, docs)

    def _to_answer(self, session: Any, docs: list[PaperDoc]) -> PaperAnswer:
        by_name = {d.docname: d for d in docs}
        raw_text_cache: dict[str, str] = {}
        contexts: list[PaperContext] = []
        sources: list[str] = []
        full_chunks: dict[str, str] = {}
        for ctx in getattr(session, "contexts", []) or []:
            raw = getattr(ctx, "text", "") or str(ctx)
            text_obj = raw if not isinstance(raw, str) else None
            chunk = str(getattr(text_obj, "text", raw)) if text_obj is not None else str(raw)
            chunk_name = str(getattr(text_obj, "name", "") or getattr(ctx, "name", "") or "")
            doc_obj = getattr(text_obj, "doc", None)
            docname = str(getattr(doc_obj, "docname", "") or chunk_name.split(" pages")[0].split(" chunk")[0])
            paper = by_name.get(docname)
            summary = str(getattr(ctx, "context", "") or "")
            extras = getattr(ctx, "model_extra", None) or {}
            quote = verify_quote(str(extras.get("quote") or ""), chunk) or best_sentence(summary, chunk)
            section = None
            if paper is not None and paper.kind == "text":
                if paper.path not in raw_text_cache:
                    try:
                        raw_text_cache[paper.path] = Path(paper.path).read_text("utf-8")
                    except OSError:
                        raw_text_cache[paper.path] = ""
                section = _section_for(raw_text_cache[paper.path], chunk, quote)
            summary = strip_excerpt_preamble(summary)
            mixed = cross_row_claims(summary, chunk)
            if mixed:
                summary = mark_cross_row_claims(summary, mixed)
            pages = _pages(chunk_name)
            locator_bits = [docname]
            if pages:
                locator_bits.append(f"第 {pages.replace('-', '–')} 页")
            if section:
                locator_bits.append(f"§ {section}")
            sources.append(chunk)
            full_chunks[chunk_name] = chunk
            contexts.append(
                PaperContext(
                    text=chunk[:2000],
                    source_name=(paper.source_url if paper and paper.source_url else docname) or "unknown",
                    locator=" · ".join(locator_bits),
                    summary=summary[:1200],
                    quote=quote[:400],
                    measurement=None if mixed else clean_measurement(extras.get("measurement"), chunk, quote),
                    mixed_row_claims=mixed,
                    pages=pages,
                    section=section,
                    score=int(getattr(ctx, "score", 0) or 0),
                    docname=docname,
                    chunk_name=chunk_name,
                )
            )
        names = {
            str(getattr(ctx, "id", "")): c.chunk_name or c.docname
            for ctx, c in zip(getattr(session, "contexts", []) or [], contexts, strict=False)
        }
        answer = resolve_context_keys(str(getattr(session, "answer", "") or ""), names)
        cannot = "i cannot answer" in answer.lower() or not answer.strip()
        labels: dict[str, str] = {}
        for c in contexts:
            if not c.chunk_name or c.pages:
                continue
            paper = by_name.get(c.docname)
            raw_text = raw_text_cache.get(paper.path, "") if paper is not None else ""
            span = _section_span(raw_text, full_chunks.get(c.chunk_name, c.text)) if raw_text else c.section
            if span:
                labels[c.chunk_name] = f"{c.docname} § {span}"
        return PaperAnswer(
            answer="" if cannot else zh_citations(answer, labels),
            contexts=contexts,
            cannot_answer=cannot,
            unsupported_numbers=[] if cannot else unsupported_numbers(answer, sources + [c.summary for c in contexts]),
        )


def _file_hash(path: str) -> str:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return path
