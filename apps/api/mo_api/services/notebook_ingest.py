"""Notebook source ingestion: safe URL fetch, HTML/PDF/DOCX/text parsing, chunking, search.

Everything here is pure or network-bounded; persistence lives in notebook_service.
"""

from __future__ import annotations

import asyncio
import io
import ipaddress
import math
import re
import socket
import zipfile
from collections import Counter
from dataclasses import dataclass
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

import httpx

MAX_FETCH_BYTES = 3 * 1024 * 1024
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_SOURCE_CHARS = 400_000
FETCH_TIMEOUT_SECONDS = 12.0
MAX_REDIRECTS = 4
ALLOWED_PORTS = {80, 443, 8080, 8443}
CHUNK_CHARS = 900
CHUNK_OVERLAP = 120


class SourceIngestError(RuntimeError):
    """A user-facing ingestion failure; message is Chinese and safe to display."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ParsedSource:
    title: str
    text: str
    mime_type: str
    final_url: str | None = None


# --------------------------------------------------------------------------- URL safety


def _is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(ip.is_global) and not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_url_shape(url: str) -> tuple[str, int]:
    """Validate scheme/host/port without DNS. Returns (host, port)."""
    text = (url or "").strip()
    if len(text) > 2048:
        raise SourceIngestError("URL_INVALID", "网址过长。")
    try:
        parts = urlsplit(text)
    except ValueError as exc:
        raise SourceIngestError("URL_INVALID", "网址格式不正确。") from exc
    if parts.scheme not in {"http", "https"}:
        raise SourceIngestError("URL_INVALID", "只支持 http / https 网页。")
    if parts.username or parts.password:
        raise SourceIngestError("URL_INVALID", "网址中不能包含账号或密码。")
    host = (parts.hostname or "").strip().lower()
    if not host:
        raise SourceIngestError("URL_INVALID", "网址缺少域名。")
    if host in {"localhost"} or host.endswith((".localhost", ".local", ".internal", ".lan")):
        raise SourceIngestError("URL_BLOCKED", "出于安全原因，不能抓取内网或本机地址。")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise SourceIngestError("URL_INVALID", "网址端口不正确。") from exc
    if port not in ALLOWED_PORTS:
        raise SourceIngestError("URL_BLOCKED", "只允许常见网页端口（80/443/8080/8443）。")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not _is_public_ip(host):
            raise SourceIngestError("URL_BLOCKED", "出于安全原因，不能抓取内网或本机地址。")
    return host, port


def _is_fake_ip(value: str) -> bool:
    from mo_api.services import network_config

    return network_config.is_fake_ip(value)


def _trust_fake_ip() -> bool:
    from mo_api.services import network_config

    return network_config.trust_fake_ip()


async def _guard_host(host: str, port: int) -> None:
    """DNS guard, unless an explicit proxy resolves names remotely (HTTP CONNECT / SOCKS5h).

    Behind a proxy the local answer (often Clash TUN fake-ip) is not where the request goes, so only
    the hostname shape is checked: literal IPs and internal names are already refused by
    ``validate_url_shape``; single-label names (``nas``, ``router``) are refused here too.
    """
    from mo_api.services import network_config

    if network_config.effective_proxy():
        if "." not in host.strip("."):
            raise SourceIngestError("URL_BLOCKED", "出于安全原因，不能抓取内网或本机地址。")
        return
    await _resolve_public(host, port)


async def _resolve_public(host: str, port: int) -> None:
    loop = asyncio.get_running_loop()
    try:
        infos = await asyncio.wait_for(
            loop.getaddrinfo(host, port, type=socket.SOCK_STREAM), timeout=5.0
        )
    except (socket.gaierror, asyncio.TimeoutError, OSError) as exc:
        raise SourceIngestError(
            "URL_UNREACHABLE", "无法解析该网址的域名；请检查拼写，或改用「粘贴文本」添加内容。"
        ) from exc
    addresses = {str(info[4][0]) for info in infos}
    from mo_api.services import network_config

    blocked = "出于安全原因，不能抓取内网或本机地址。"
    if not addresses or any(network_config.is_always_blocked(a) for a in addresses):
        raise SourceIngestError("URL_BLOCKED", blocked)
    fake = {a for a in addresses if _is_fake_ip(a)}
    if fake:
        network_config.note_fake_ip_seen()
    if all(_is_public_ip(a) or a in fake for a in addresses):
        if fake and not _trust_fake_ip():
            raise SourceIngestError("URL_FAKE_IP_BLOCKED", network_config.message("fake_ip_blocked"))
        return
    if fake:  # fake-ip mixed with a private answer outside the known ranges
        odd = sorted(a for a in addresses if a not in fake and not _is_public_ip(a))
        raise SourceIngestError(
            "URL_FAKE_IP_BLOCKED",
            f"检测到 Clash fake-ip，但域名还解析到了未识别的内网地址 {', '.join(odd)}。"
            "如果这是你的 fake-ip 网段，请在「设置 → 网络」的「自定义 fake-ip 网段」中添加。",
        )
    raise SourceIngestError("URL_BLOCKED", blocked)


def _client() -> httpx.AsyncClient:
    from mo_api.services import network_config

    return httpx.AsyncClient(
        **network_config.httpx_kwargs(
            timeout=httpx.Timeout(FETCH_TIMEOUT_SECONDS, connect=6.0),
            follow_redirects=False,
            trust_env=False,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; MO-Notebook/1.0; +research source fetch)",
                "Accept": "text/html,application/xhtml+xml,text/plain,application/pdf;q=0.9,*/*;q=0.5",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            },
        )
    )


@dataclass
class FetchedBytes:
    data: bytes
    content_type: str
    charset: str | None
    final_url: str


async def fetch_bytes(
    url: str,
    *,
    client: httpx.AsyncClient | None = None,
    max_bytes: int | None = None,
    headers: dict[str, str] | None = None,
) -> FetchedBytes:
    """GET one public URL with SSRF guards (every redirect hop), size cap and timeout."""
    max_bytes = MAX_FETCH_BYTES if max_bytes is None else max_bytes
    current = url.strip()
    own_client = client is None
    http = client or _client()
    limit_label = f"{max_bytes // (1024 * 1024) or 1} MB"
    try:
        for _hop in range(MAX_REDIRECTS + 1):
            host, port = validate_url_shape(current)
            await _guard_host(host, port)
            try:
                async with http.stream("GET", current, headers=headers) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location:
                            raise SourceIngestError("URL_FETCH_FAILED", "网页重定向缺少目标地址。")
                        current = urljoin(current, location)
                        continue
                    if response.status_code >= 400:
                        raise SourceIngestError(
                            "URL_FETCH_FAILED",
                            f"网页返回 HTTP {response.status_code}，无法读取；可改用「粘贴文本」。",
                        )
                    declared = response.headers.get("content-length")
                    if declared and declared.isdigit() and int(declared) > max_bytes:
                        raise SourceIngestError("URL_TOO_LARGE", f"网页内容超过 {limit_label} 上限。")
                    buffer = bytearray()
                    async for piece in response.aiter_bytes():
                        buffer.extend(piece)
                        if len(buffer) > max_bytes:
                            raise SourceIngestError("URL_TOO_LARGE", f"网页内容超过 {limit_label} 上限。")
                    return FetchedBytes(
                        data=bytes(buffer),
                        content_type=response.headers.get("content-type", "").lower(),
                        charset=response.charset_encoding,
                        final_url=str(response.url),
                    )
            except SourceIngestError:
                raise
            except (httpx.ProxyError, httpx.ConnectError) as exc:
                from mo_api.services import network_config

                if network_config.classify_exception(exc) == "proxy_unreachable":
                    raise SourceIngestError(
                        "URL_PROXY_UNREACHABLE", network_config.message("proxy_unreachable")
                    ) from exc
                raise SourceIngestError(
                    "URL_UNREACHABLE",
                    "无法连接该网站：当前网络下可能无法访问。可以复制正文后用「粘贴文本」添加；"
                    + network_config.SETTINGS_HINT,
                ) from exc
            except httpx.TimeoutException as exc:
                raise SourceIngestError(
                    "URL_TIMEOUT",
                    "抓取超时：该网站在当前网络下可能无法访问（例如境外站点）。可以复制正文后用「粘贴文本」添加。",
                ) from exc
            except httpx.HTTPError as exc:
                raise SourceIngestError(
                    "URL_UNREACHABLE",
                    "无法连接该网站：当前网络下可能无法访问。可以复制正文后用「粘贴文本」添加。",
                ) from exc
        raise SourceIngestError("URL_FETCH_FAILED", "网页重定向次数过多。")
    finally:
        if own_client:
            await http.aclose()


async def fetch_url(url: str, *, client: httpx.AsyncClient | None = None) -> ParsedSource:
    """Fetch one public page with SSRF guards, size cap, timeout, and manual redirects."""
    fetched = await fetch_bytes(url, client=client)
    return _parse_fetched(fetched.data, fetched.content_type, fetched.charset, fetched.final_url)


def _decode(data: bytes, charset: str | None) -> str:
    for encoding in [charset, "utf-8", "gb18030", "latin-1"]:
        if not encoding:
            continue
        try:
            return data.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("utf-8", errors="replace")


def _parse_fetched(data: bytes, content_type: str, charset: str | None, final_url: str) -> ParsedSource:
    if "pdf" in content_type or data[:5] == b"%PDF-":
        title, text = parse_pdf(data)
        return ParsedSource(title=title or final_url, text=text, mime_type="application/pdf", final_url=final_url)
    raw = _decode(data, charset)
    if "html" in content_type or "<html" in raw[:2000].lower() or "<body" in raw[:5000].lower():
        title, text = html_to_text(raw)
        mime = "text/html"
    else:
        title, text = "", raw
        mime = content_type.split(";")[0] or "text/plain"
    text = normalize_text(text)
    if len(text) < 40:
        raise SourceIngestError(
            "URL_EMPTY",
            "没有从网页中提取到正文（可能需要登录或由脚本渲染）。可以复制正文后用「粘贴文本」添加。",
        )
    return ParsedSource(title=title or final_url, text=text, mime_type=mime, final_url=final_url)


# --------------------------------------------------------------------------- HTML


_SKIP_TAGS = {
    "script", "style", "noscript", "svg", "nav", "footer", "header", "aside", "form",
    "iframe", "button", "select", "template", "canvas",
}
_BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "li", "ul", "ol", "br", "tr", "table",
    "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "dd", "dt", "figcaption",
}
_VOID_TAGS = {"br", "img", "hr", "meta", "link", "input", "source", "wbr", "area", "base", "col", "embed", "param", "track"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.stack: list[str] = []
        self.title_parts: list[str] = []
        self.in_title = False
        self.parts: list[str] = []
        self.main_parts: list[str] = []
        self.main_depth = 0

    def handle_starttag(self, tag, attrs):  # noqa: ANN001
        tag = tag.lower()
        if tag in _VOID_TAGS:
            if tag == "br":
                self._emit("\n")
            return
        self.stack.append(tag)
        if tag in _SKIP_TAGS:
            self.skip_depth += 1
        if tag == "title" and not self.title_parts and "svg" not in self.stack:
            self.in_title = True
        if tag in {"article", "main"}:
            self.main_depth += 1
        if tag in _BLOCK_TAGS:
            self._emit("\n")
        if tag in {"h1", "h2", "h3"}:
            self._emit("\n## " if tag != "h1" else "\n# ")

    def handle_endtag(self, tag):  # noqa: ANN001
        tag = tag.lower()
        if tag in _VOID_TAGS:
            return
        # pop to the matching tag (tolerate malformed HTML)
        if tag in self.stack:
            while self.stack:
                top = self.stack.pop()
                if top in _SKIP_TAGS:
                    self.skip_depth = max(0, self.skip_depth - 1)
                if top in {"article", "main"}:
                    self.main_depth = max(0, self.main_depth - 1)
                if top == "title":
                    self.in_title = False
                if top == tag:
                    break
        if tag in _BLOCK_TAGS:
            self._emit("\n")

    def handle_data(self, data):  # noqa: ANN001
        if self.in_title:
            self.title_parts.append(data)
            return
        if self.stack and self.stack[-1] == "title":
            return  # later <title> elements (SVG icons) are neither title nor body
        if self.skip_depth:
            return
        self._emit(data)

    def _emit(self, text: str) -> None:
        self.parts.append(text)
        if self.main_depth:
            self.main_parts.append(text)


def html_to_text(html: str) -> tuple[str, str]:
    parser = _TextExtractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # pragma: no cover - HTMLParser is lenient
        pass
    title = normalize_text(unescape("".join(parser.title_parts))).replace("\n", " ")[:200]
    body = normalize_text("".join(parser.parts))
    main = normalize_text("".join(parser.main_parts))
    text = main if len(main) >= max(200, len(body) * 0.25) else body
    # drop very short boilerplate lines (menus, share buttons)
    lines = [_strip_permalink(line) for line in text.split("\n") if len(line.strip()) >= 2]
    return title, "\n".join(lines)


# "## Title#" / "Title¶" — permalink glyphs that docs sites append to headings.
_PERMALINK_GLYPH = re.compile(r"(?<=\S)\s*[¶🔗]+\s*$")
_HEADING_HASH = re.compile(r"(?<=\S)\s*#+\s*$")


def _strip_permalink(line: str) -> str:
    line = _PERMALINK_GLYPH.sub("", line)
    return _HEADING_HASH.sub("", line) if line.startswith("#") else line


def normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:MAX_SOURCE_CHARS]


# --------------------------------------------------------------------------- files


def parse_pdf(data: bytes) -> tuple[str, str]:
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:
                raise SourceIngestError("FILE_UNREADABLE", "PDF 已加密，无法解析。") from exc
        pages = []
        for index, page in enumerate(reader.pages[:300]):
            try:
                pages.append(page.extract_text() or "")
            except Exception:
                pages.append("")
            if sum(len(p) for p in pages) > MAX_SOURCE_CHARS:
                break
            del index
        title = ""
        try:
            title = str((reader.metadata or {}).get("/Title") or "").strip()
        except Exception:
            title = ""
    except SourceIngestError:
        raise
    except Exception as exc:
        raise SourceIngestError("FILE_UNREADABLE", "PDF 无法解析（文件可能损坏）。") from exc
    text = normalize_text("\n\n".join(pages))
    if len(text) < 20:
        raise SourceIngestError("FILE_EMPTY", "PDF 中没有可提取的文字（可能是扫描件）。")
    return title, text


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def parse_docx(data: bytes) -> tuple[str, str]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > 40 * 1024 * 1024:
                raise SourceIngestError("FILE_TOO_LARGE", "DOCX 内容过大。")
            xml = archive.read(info)
            title = ""
            try:
                core = ElementTree.fromstring(archive.read("docProps/core.xml"))
                for element in core.iter():
                    if element.tag.endswith("}title") and element.text:
                        title = element.text.strip()
            except KeyError:
                pass
        root = ElementTree.fromstring(xml)
    except SourceIngestError:
        raise
    except Exception as exc:
        raise SourceIngestError("FILE_UNREADABLE", "DOCX 无法解析（文件可能损坏）。") from exc
    paragraphs = []
    for paragraph in root.iter(f"{_W}p"):
        pieces = []
        for node in paragraph.iter():
            if node.tag == f"{_W}t" and node.text:
                pieces.append(node.text)
            elif node.tag == f"{_W}tab":
                pieces.append("\t")
        line = "".join(pieces).strip()
        if line:
            paragraphs.append(line)
    text = normalize_text("\n".join(paragraphs))
    if not text:
        raise SourceIngestError("FILE_EMPTY", "DOCX 中没有可提取的文字。")
    return title, text


def parse_upload(filename: str, data: bytes) -> ParsedSource:
    name = (filename or "上传文件").strip()[:200]
    lower = name.lower()
    if len(data) > MAX_UPLOAD_BYTES:
        raise SourceIngestError("FILE_TOO_LARGE", "文件超过 15 MB 上限。")
    if lower.endswith(".pdf") or data[:5] == b"%PDF-":
        title, text = parse_pdf(data)
        return ParsedSource(title=title or name, text=text, mime_type="application/pdf")
    if lower.endswith(".docx"):
        title, text = parse_docx(data)
        return ParsedSource(title=title or name, text=text, mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    if lower.endswith((".md", ".markdown", ".txt", ".text", ".csv", ".json", ".rst")):
        text = normalize_text(_decode(data, None))
        if not text:
            raise SourceIngestError("FILE_EMPTY", "文件是空的。")
        mime_type = "text/plain"
        if lower.endswith((".md", ".markdown")):
            mime_type = "text/markdown"
        elif lower.endswith(".csv"):
            mime_type = "text/csv"
        return ParsedSource(title=name, text=text, mime_type=mime_type)
    if lower.endswith((".html", ".htm")):
        title, text = html_to_text(_decode(data, None))
        text = normalize_text(text)
        if not text:
            raise SourceIngestError("FILE_EMPTY", "网页文件中没有正文。")
        return ParsedSource(title=title or name, text=text, mime_type="text/html")
    raise SourceIngestError("FILE_UNSUPPORTED", "暂不支持该文件类型；支持 PDF、DOCX、Markdown、TXT。")


# --------------------------------------------------------------------------- chunking & search


def _soft_cut(text: str, size: int) -> int:
    """Cut at the last whitespace/punctuation in the final 30% of the window, else at size."""
    window = text[:size]
    floor = int(size * 0.7)
    for index in range(len(window) - 1, floor, -1):
        if window[index].isspace() or window[index] in "。！？；，、.!?;,":
            return index + 1
    return size


def _word_start(text: str) -> str:
    """Drop a leading partial word so overlap text never begins mid-word (CJK is kept as-is)."""
    if not text or not text[0].isascii() or not text[0].isalnum():
        return text.lstrip()
    match = re.search(r"\s", text[:40])
    return text[match.end():].lstrip() if match else text


def chunk_text(text: str, *, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    text = text.strip()
    if not text:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n{1,}", text) if p.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        while len(paragraph) > size:
            cut = _soft_cut(paragraph, size)
            head, paragraph = paragraph[:cut].rstrip(), _word_start(paragraph[max(cut - overlap, 1):])
            if current:
                chunks.append(current)
                current = ""
            chunks.append(head)
        if len(current) + len(paragraph) + 1 <= size:
            current = f"{current}\n{paragraph}" if current else paragraph
        else:
            if current:
                chunks.append(current)
            tail = _word_start(current[-overlap:]) if current and overlap else ""
            current = f"{tail}\n{paragraph}" if tail and len(tail) + len(paragraph) < size else paragraph
    if current:
        chunks.append(current)
    return chunks[:2000]


_WORD = re.compile(r"[a-z0-9][a-z0-9_\-\.]*", re.IGNORECASE)
_CJK = re.compile(r"[\u4e00-\u9fff]+")
_STOP = {"the", "a", "an", "of", "and", "to", "in", "is", "for", "on", "with", "what", "how", "why", "are"}
_CJK_STOP = {"什么", "为什", "怎么", "如何", "这个", "那个", "一下", "请问", "我们", "你们", "是否", "可以"}


def tokenize(text: str) -> list[str]:
    tokens = [w.lower().strip(".-") for w in _WORD.findall(text)]
    tokens = [t for t in tokens if t and t not in _STOP]
    for run in _CJK.findall(text):
        if len(run) == 1:
            tokens.append(run)
            continue
        for index in range(len(run) - 1):
            gram = run[index:index + 2]
            if gram not in _CJK_STOP:
                tokens.append(gram)
    return tokens


def rank_chunks(query: str, chunks: list[str], *, limit: int) -> list[int]:
    """BM25-ish ranking; returns chunk indexes, best first."""
    if not chunks:
        return []
    query_terms = set(tokenize(query))
    if not query_terms:
        return list(range(min(limit, len(chunks))))
    docs = [Counter(tokenize(chunk)) for chunk in chunks]
    n = len(docs)
    avg = sum(sum(d.values()) for d in docs) / max(n, 1) or 1.0
    df = Counter(term for d in docs for term in query_terms if term in d)
    scores = []
    for index, doc in enumerate(docs):
        length = sum(doc.values()) or 1
        score = 0.0
        for term in query_terms:
            tf = doc.get(term, 0)
            if not tf:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            score += idf * (tf * 2.2) / (tf + 1.2 * (0.25 + 0.75 * length / avg))
        scores.append((score, -index))
    ranked = sorted(range(n), key=lambda i: scores[i], reverse=True)
    positive = [i for i in ranked if scores[i][0] > 0]
    return (positive or ranked)[:limit]
