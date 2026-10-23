"""Notebook source ingestion: SSRF guards, parsing, chunking, ranking."""

from __future__ import annotations

import httpx
import pytest

from mo_api.services import notebook_ingest as ingest
from mo_api.services.docx_writer import markdown_to_docx
from mo_api.services.notebook_ingest import SourceIngestError


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/a",
        "http://localhost/admin",
        "http://127.0.0.1/",
        "http://10.0.0.5/x",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "http://192.168.1.1/",
        "http://user:pw@example.com/",
        "http://example.com:22/",
        "http://printer.local/",
    ],
)
def test_validate_url_shape_blocks_unsafe_targets(url: str) -> None:
    with pytest.raises(SourceIngestError):
        ingest.validate_url_shape(url)


def test_validate_url_shape_accepts_public() -> None:
    assert ingest.validate_url_shape("https://example.com/page") == ("example.com", 443)


def test_html_to_text_prefers_article_and_drops_boilerplate() -> None:
    html = """<html><head><title>HNSW 简介</title><script>var x=1</script></head>
    <body><nav>首页 | 关于</nav><article><h1>HNSW</h1><p>HNSW 是一种分层可导航小世界图索引，
    常用于近似最近邻搜索。</p><p>参数 M 控制每层的连接数，efConstruction 影响建图质量。</p>
    <p>更多正文内容用于测试正文抽取的长度阈值，""" + "填充。" * 80 + """</p></article>
    <footer>版权所有</footer></body></html>"""
    title, text = ingest.html_to_text(html)
    assert title == "HNSW 简介"
    assert "分层可导航小世界图" in text
    assert "var x" not in text
    assert "版权所有" not in text
    assert "首页" not in text


@pytest.mark.asyncio
async def test_fetch_url_follows_redirect_and_blocks_private_hop(monkeypatch) -> None:
    async def fake_resolve(host: str, port: int) -> None:
        if host == "internal.example":
            raise SourceIngestError("URL_BLOCKED", "blocked")

    monkeypatch.setattr(ingest, "_resolve_public", fake_resolve)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "pub.example" and request.url.path == "/start":
            return httpx.Response(302, headers={"location": "https://pub.example/doc"})
        if request.url.host == "pub.example" and request.url.path == "/evil":
            return httpx.Response(302, headers={"location": "http://internal.example/secret"})
        body = "<html><head><title>Doc</title></head><body><main><p>" + "正文段落。" * 40 + "</p></main></body></html>"
        return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False) as client:
        parsed = await ingest.fetch_url("https://pub.example/start", client=client)
        assert parsed.title == "Doc"
        assert parsed.final_url == "https://pub.example/doc"
        with pytest.raises(SourceIngestError) as blocked:
            await ingest.fetch_url("https://pub.example/evil", client=client)
        assert blocked.value.code == "URL_BLOCKED"


@pytest.mark.asyncio
async def test_fetch_url_size_cap_and_timeout_messages(monkeypatch) -> None:
    async def ok_resolve(host: str, port: int) -> None:
        return None

    monkeypatch.setattr(ingest, "_resolve_public", ok_resolve)
    monkeypatch.setattr(ingest, "MAX_FETCH_BYTES", 1000)

    def big(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/plain"}, content=b"x" * 5000)

    async with httpx.AsyncClient(transport=httpx.MockTransport(big)) as client:
        with pytest.raises(SourceIngestError) as too_large:
            await ingest.fetch_url("https://pub.example/big", client=client)
    assert too_large.value.code == "URL_TOO_LARGE"

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(slow)) as client:
        with pytest.raises(SourceIngestError) as timeout:
            await ingest.fetch_url("https://blocked.example/", client=client)
    assert timeout.value.code == "URL_TIMEOUT"
    assert "粘贴文本" in timeout.value.message


def test_parse_upload_markdown_docx_and_unsupported() -> None:
    md = ingest.parse_upload("notes.md", "# 标题\n\n第一段。\n".encode())
    assert md.text.startswith("# 标题")
    docx_bytes = markdown_to_docx("# 报告\n\n这是一段**加粗**正文。\n\n- 要点一\n\n| A | B |\n|---|---|\n| 1 | 2 |", title="测试")
    parsed = ingest.parse_upload("report.docx", docx_bytes)
    assert "这是一段加粗正文。" in parsed.text
    assert "要点一" in parsed.text
    assert parsed.title == "测试"
    with pytest.raises(SourceIngestError) as unsupported:
        ingest.parse_upload("image.png", b"\x89PNG....")
    assert unsupported.value.code == "FILE_UNSUPPORTED"


def test_chunk_and_rank_prefers_relevant_chunk() -> None:
    text = "\n".join(["无关段落讲天气和饮食。" * 20, "hnswlib 的 M 参数决定图的出度，ef 决定搜索宽度。" * 5, "其它内容。" * 50])
    chunks = ingest.chunk_text(text, size=300, overlap=40)
    assert len(chunks) >= 3
    best = ingest.rank_chunks("hnswlib 的 M 参数是什么", chunks, limit=1)[0]
    assert "M 参数" in chunks[best]


@pytest.mark.parametrize("trust", [False, True])
def test_fake_ip_dns_only_trusted_when_opted_in(monkeypatch: pytest.MonkeyPatch, trust: bool) -> None:
    import asyncio
    import socket

    async def fake_getaddrinfo(host, port, type=0):  # noqa: A002 - mirrors loop signature
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.18.0.7", port))]

    monkeypatch.setattr(ingest, "_trust_fake_ip", lambda: trust)

    async def run() -> None:
        loop = asyncio.get_running_loop()
        monkeypatch.setattr(loop, "getaddrinfo", fake_getaddrinfo)
        await ingest._resolve_public("example.org", 443)

    if trust:
        asyncio.run(run())
    else:
        with pytest.raises(SourceIngestError) as info:
            asyncio.run(run())
        assert info.value.code == "URL_FAKE_IP_BLOCKED"
    # A literal fake-range IP is never accepted, even when trusted.
    with pytest.raises(SourceIngestError):
        ingest.validate_url_shape("http://198.18.0.7/")


def test_chunk_text_never_starts_or_ends_mid_word() -> None:
    words = " ".join(f"word{i:04d}" for i in range(600))
    chunks = ingest.chunk_text(words + "\n" + " ".join(words.split()[:50]))
    assert len(chunks) > 3
    for chunk in chunks:
        assert chunk.split()[0].startswith("word") and len(chunk.split()[0]) == 8
        assert len(chunk.split()[-1]) == 8


def test_html_title_ignores_svg_titles() -> None:
    html = (
        "<html><head><title>Guide to YOLOv5</title></head><body><main>"
        "<svg><title>GitHub</title></svg><svg><title>OpenAI</title></svg><p>Body text here.</p>"
        "</main></body></html>"
    )
    title, text = ingest.html_to_text(html)
    assert title == "Guide to YOLOv5"
    assert "GitHub" not in text and "Body text here." in text


def test_html_headings_drop_permalink_glyphs() -> None:
    html = '<main><h1>Guide to YOLOv5<a href="#g">#</a></h1><h2>Install¶</h2><p>Use C# for bindings.</p><p>I love C#</p><p>pip install x</p></main>'
    _, text = ingest.html_to_text(html)
    assert "# Guide to YOLOv5\n" in text + "\n" and "## Install" in text and not text.count("Install¶")
    assert "C# for bindings." in text and "I love C#" in text


def test_docx_export_uses_real_heading_styles() -> None:
    import io
    import zipfile

    data = markdown_to_docx("# 一级\n\n## 二级章节\n\n### 三级\n\n正文 [S1.2]", title="笔记本")
    archive = zipfile.ZipFile(io.BytesIO(data))
    assert "word/styles.xml" in archive.namelist()
    styles = archive.read("word/styles.xml").decode()
    for style_id in ("Title", "Heading1", "Heading2", "Heading3"):
        assert f'w:styleId="{style_id}"' in styles
    assert '<w:outlineLvl w:val="0"/>' in styles
    rels = archive.read("word/_rels/document.xml.rels").decode()
    assert "styles.xml" in rels


def test_docx_export_unescapes_markdown_and_has_table_grid():
    import io
    import zipfile

    from mo_api.services.docx_writer import markdown_to_docx

    data = markdown_to_docx("# Real\\-Time\n\n得分 0\\.85\n\n| a | b |\n|---|---|\n| 1 | 2 |")
    xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
    assert "Real-Time" in xml and "0.85" in xml
    assert "\\-" not in xml and "\\." not in xml
    assert "<w:tblGrid>" in xml and xml.count("<w:gridCol ") == 2


def test_docx_export_resolves_over_escaped_inline_code():
    import io
    import zipfile

    from mo_api.services.docx_writer import markdown_to_docx

    data = markdown_to_docx("- 用 \\`build\\_targets\\` 筛选，\\`conf\\_thres\\` 过滤")
    xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
    assert "build_targets" in xml and "conf_thres" in xml
    assert "\\" not in xml
