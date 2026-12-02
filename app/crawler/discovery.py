"""DuckDuckGo and Google News discovery adapters; publisher pages are not fetched."""

from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlencode, urlsplit

import feedparser
from bs4 import BeautifulSoup
from duckduckgo_search import DDGS
from duckduckgo_search.exceptions import DuckDuckGoSearchException

from app.crawler.robots import PublicHTTP, Response, SearchError
from app.crawler.urls import normalize_url


@dataclass(frozen=True)
class Hit:
    url: str
    title: str
    snippet: str
    origin: str
    publisher: str | None = None
    publisher_url: str | None = None
    published_at: date | None = None


def _plain(value: str, limit: int) -> str:
    return " ".join(BeautifulSoup(value, "html.parser").get_text(" ", strip=True).split())[:limit]


def _valid_url(value: str) -> str | None:
    try:
        return normalize_url(value)
    except ValueError:
        return None


class GuardedDuckDuckGo(DDGS):
    """Use the pinned package's Lite parser with Signal Stack's own HTTP transport."""

    def __init__(self, http: PublicHTTP) -> None:
        # The Lite parser needs no browser client or other superclass instance state.
        self.http = http

    def _get_url(self, method: str, url: str, **kwargs: Any) -> Response:
        response = self.http.fetch(method, url, kwargs.get("data"))
        body = response.content.lower()
        if b"id=\"challenge-form\"" in body or b"anomaly-modal" in body:
            raise SearchError("DuckDuckGo returned a bot challenge.", blocked=True)
        if b"result-link" not in body and b"no results" not in body and b"no more results" not in body:
            raise SearchError("DuckDuckGo Lite returned an unrecognized results page.")
        return response


class SearchProviders:
    def __init__(self, http: PublicHTTP | None = None) -> None:
        self.http = http or PublicHTTP()

    def duckduckgo(self, query: str) -> list[Hit]:
        try:
            rows = GuardedDuckDuckGo(self.http).text(query, backend="lite")[:10]
        except DuckDuckGoSearchException as error:
            cause = error.args[0] if error.args else None
            if isinstance(cause, SearchError):
                raise cause from error
            raise SearchError("DuckDuckGo search could not be completed.") from error

        hits = []
        for row in rows:
            url = _valid_url(row.get("href", ""))
            title = _plain(row.get("title", ""), 250)
            if url and title:
                hits.append(Hit(url, title, _plain(row.get("body", ""), 480) or title, "DuckDuckGo"))
        return hits

    def google_news(self, query: str) -> list[Hit]:
        params = urlencode({"q": query, "hl": "en", "gl": "US", "ceid": "US:en"})
        response = self.http.fetch("GET", f"https://news.google.com/rss/search?{params}", redirects=True)
        if response.status != 200:
            raise SearchError(f"Google News RSS redirected (HTTP {response.status}); search stopped.", blocked=True,
                              status_code=response.status)
        feed = feedparser.parse(response.content)
        if not feed.version or (feed.bozo and not feed.entries):
            raise SearchError("Google News returned an unreadable RSS feed.")

        hits = []
        for entry in feed.entries[:8]:
            url = _valid_url(entry.get("link", ""))
            title = _plain(entry.get("title", ""), 250)
            if not url or not title:
                continue
            source = entry.get("source", {})
            published = entry.get("published_parsed")
            publisher_url = _valid_url(source.get("href", ""))
            hits.append(Hit(
                url, title, _plain(entry.get("summary", ""), 480) or title, "Google News RSS",
                _plain(source.get("title", ""), 160) or None, publisher_url,
                date(*published[:3]) if published else None,
            ))
        return hits


def hostname(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")
