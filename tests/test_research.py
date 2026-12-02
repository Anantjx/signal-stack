from contextlib import contextmanager
import io
import json

import pytest
import requests

from app.crawler import robots
from app.crawler.company import Page, PublicAddressAdapter, collect_pages
from app.crawler.robots import PublicHTTP, Response, SearchError
from app.llm.llm import LLM
from app.services.research import extract_profile

HOST = "https://sample.test"


def test_crawl_uses_linked_sections_honors_robots_and_records_blocked_pages(monkeypatch):
    redirects = []
    calls = []
    monkeypatch.setattr(robots, "sleep", lambda _: None)
    routes = {
        "/robots.txt": (200, b"User-agent: *\nAllow: /\nDisallow: /billing/*\n", "text/plain"),
        "/": (200, b'<h1>Solar controls</h1><a href="/team/story">About us</a><a href="/catalog">Products</a>'
              b'<a href="/billing/plans">Pricing</a><div hidden>Private draft</div>', "text/html"),
        "/team/story": (200, b"<h1>Company history in Chile</h1>", "text/html"),
        "/catalog": (302, b"", "text/html"),
    }

    @contextmanager
    def transport(method, url, **kwargs):
        assert method == "GET" and kwargs["headers"]["User-Agent"].startswith("SignalStack/")
        assert not kwargs["allow_redirects"]
        path = url.removeprefix(HOST)
        calls.append(path)
        status, body, mime_type = routes[path]
        response = requests.Response()
        response.status_code = status
        response.raw = io.BytesIO(body)
        response.headers["Content-Type"] = mime_type
        if status == 302:
            response.headers["Location"] = "https://different-site.test/login"
            redirects.append(response.headers["Location"])
        with response:
            yield response

    pages, outcomes = collect_pages(f"{HOST}/", PublicHTTP(transport, {"sample.test"}))
    assert calls == ["/robots.txt", "/", "/team/story", "/catalog"]
    assert len(redirects) == 1
    assert [page.url for page in pages] == [f"{HOST}/", f"{HOST}/team/story"]
    assert "Private draft" not in pages[0].text
    assert {item["page"]: item["status"] for item in outcomes} == {
        "Homepage": "fetched", "About": "fetched", "Products": "blocked", "Pricing": "blocked",
    }
    assert "robots.txt" in outcomes[-1]["message"]


def test_research_follows_linked_nonprofit_programs(monkeypatch):
    routes = {
        f"{HOST}/": b'<h1>Example Foundation</h1><a href="/our-story">Our Story</a>'
                    b'<a href="/causes">All Causes</a><a href="/donate">Donate</a>',
        f"{HOST}/our-story": b"<h1>About Example Foundation</h1>",
        f"{HOST}/causes": b"<h1>Food distribution and education</h1>",
    }

    def fetch(http, url, hosts):
        return url, Response(routes[url], 200, content_type="text/html")

    monkeypatch.setattr("app.crawler.company.fetch_public", fetch)
    pages, outcomes = collect_pages(f"{HOST}/")
    assert [page.label for page in pages] == ["Homepage", "About", "Programs"]
    assert all(page["status"] == "fetched" for page in outcomes)


def test_public_transport_rejects_nonpublic_dns_addresses(monkeypatch):
    monkeypatch.setattr("app.crawler.company.socket.getaddrinfo", lambda *args, **kwargs: [
        (2, 1, 6, "", ("127.0.0.1", 443)),
    ])
    request = requests.Request("GET", f"{HOST}/").prepare()
    with pytest.raises(SearchError, match="public internet addresses"):
        PublicAddressAdapter().get_connection_with_tls_context(request, verify=True)


def test_only_grounded_facts_are_saved_and_inferences_keep_their_label():
    page = Page("Products", f"{HOST}/catalog", "We sell solar controllers. First installation costs $1200.")
    reply = {"facts": [
        {"fact": "Offering", "value": "solar controllers", "status": "VERIFIED", "page_id": 1,
         "quote": "We sell solar controllers."},
        {"fact": "Audience", "value": "Likely solar installers", "status": "ASSUMPTION", "page_id": 1,
         "quote": "We sell solar controllers."},
        {"fact": "Price", "value": "20", "status": "VERIFIED", "page_id": 1,
         "quote": "First installation costs $1200."},
        {"fact": "Country", "value": "Germany", "status": "VERIFIED", "page_id": 1, "quote": "Based in Germany."},
        {"fact": "Invented page", "value": "solar controllers", "status": "VERIFIED", "page_id": 2,
         "quote": "We sell solar controllers."},
    ]}
    facts = extract_profile(LLM(lambda *_: json.dumps(reply)), "Example Solar", [page])
    assert [(fact.fact, fact.status) for fact in facts] == [("Offering", "VERIFIED"), ("Audience", "ASSUMPTION")]
    assert facts[0].source_url == page.url and facts[0].evidence_snippet == "We sell solar controllers."
