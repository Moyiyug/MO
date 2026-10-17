import asyncio

import httpx

from mo_api.adapters.paper_sources.http import SourceHttp
from mo_api.config import Settings
from mo_api.models.paper import PaperIds, PaperRecord
from mo_api.services.papers.fulltext_chain import candidate_urls, fetch_fulltext

PDF = b"%PDF-1.4 fake"


def _record(**kw):
    return PaperRecord(ids=PaperIds(arxiv_id="2501.13400"), title="t", abstract="a", **kw)


def _http(handler, sleeps, now=None):
    clock_t = [0.0]

    async def sleep(s):
        sleeps.append(s)
        clock_t[0] += s

    return SourceHttp(
        timeout_s=5, max_requests=50, transport=httpx.MockTransport(handler), sleep=sleep,
        clock=lambda: clock_t[0],
    )


def _settings(**kw):
    return Settings(_env_file=None, **kw)


def test_chain_order_and_optional_mirror():
    s = _settings(paper_scout_optional_mirrors=["xxx.itp.ac.cn"])
    urls = [u for _k, u in candidate_urls(_record(pdf_url="https://pub.example/p.pdf"), s)]
    assert urls[0] == "https://pub.example/p.pdf"
    assert urls[1:4] == [
        "https://arxiv.org/pdf/2501.13400",
        "https://export.arxiv.org/pdf/2501.13400",
        "https://cn.arxiv.org/pdf/2501.13400",
    ]
    assert urls[4] == "https://xxx.itp.ac.cn/pdf/2501.13400"
    assert urls[-1].startswith("https://ar5iv.labs.arxiv.org/html/")
    assert "xxx.itp.ac.cn" not in " ".join(u for _k, u in candidate_urls(_record(), _settings()))


def test_403_publisher_falls_through_without_retry():
    seen = []

    def handler(req):
        seen.append(str(req.url))
        if "pub.example" in req.url.host:
            return httpx.Response(403)
        return httpx.Response(200, content=PDF, headers={"content-type": "application/pdf"})

    sleeps = []
    http = _http(handler, sleeps)
    got = asyncio.run(fetch_fulltext(http, _record(oa_url="https://pub.example/x"), _settings(), sleep=lambda s: asyncio.sleep(0)))
    assert got and got[0] == "pdf"
    assert seen.count("https://pub.example/x") == 1
    assert seen[1] == "https://arxiv.org/pdf/2501.13400"


def test_429_backs_off_then_next_host_and_html_fallback():
    calls = {}

    def handler(req):
        calls[req.url.host] = calls.get(req.url.host, 0) + 1
        if req.url.host in {"arxiv.org", "export.arxiv.org", "cn.arxiv.org"}:
            return httpx.Response(429)
        return httpx.Response(200, text="<article class='ltx_document'>x</article>")

    sleeps = []
    http = _http(handler, sleeps)
    trace = []
    got = asyncio.run(fetch_fulltext(http, _record(), _settings(), sleep=lambda s: asyncio.sleep(0), trace=trace))
    assert got == ("arxiv_html", "<article class='ltx_document'>x</article>")
    assert calls["ar5iv.labs.arxiv.org"] == 1
    assert "arxiv.org:rate_limited" in trace


def test_all_fail_returns_none_for_abstract_fallback():
    http = _http(lambda req: httpx.Response(404), [])
    assert asyncio.run(fetch_fulltext(http, _record(), _settings(), sleep=lambda s: asyncio.sleep(0))) is None


def test_arxiv_hosts_share_one_gap_and_other_hosts_get_one_second():
    stamps = []

    def handler(req):
        return httpx.Response(404)

    sleeps = []
    http = _http(handler, sleeps)

    async def run():
        await http.get("https://arxiv.org/pdf/1", source="t")
        await http.get("https://cn.arxiv.org/pdf/1", source="t")
        await http.get("https://pub.example/a", source="t", gap_s=1.0)
        await http.get("https://pub.example/b", source="t", gap_s=1.0)

    asyncio.run(run())
    assert sleeps[0] == 3.0 and sleeps[1] == 1.0
