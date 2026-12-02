"""Extract HTML and RSS evidence inside an approved source's site boundary."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from urllib.parse import urljoin, urlsplit

import feedparser
from bs4 import BeautifulSoup
from trafilatura import bare_extraction

from app.crawler.company import COMPANY_HTTP, fetch_public, public_html, site_hosts, visible_html
from app.crawler.robots import PublicHTTP, Response, SearchError
from app.crawler.urls import normalize_url

FEED_ENTRIES = 12


@dataclass(frozen=True)
class Collected:
    url: str
    title: str
    text: str
    kind: str
    published_at: date | None = None


def clean_text(value: str) -> str:
    return " ".join(value.split())


def _date(value: str) -> date | None:
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _html(url: str, response: Response, fallback_title: str) -> Collected:
    parsed = public_html(response)
    dated = parsed.select_one('meta[property="article:published_time"], meta[itemprop="datePublished"], '
                              'meta[name="govuk:first-published-at"], time[itemprop="datePublished"], '
                              'time.entry-date.published, time[data-testid="published-date"]')
    published = _date(dated.get("content", dated.get("datetime", ""))) if dated else None
    markup = visible_html(parsed)
    heading = parsed.find("h1") or parsed.title
    title = clean_text(heading.get_text(" ", strip=True)) if heading else ""
    article = bare_extraction(markup, url=url, include_comments=False, include_links=False, with_metadata=False)
    text = clean_text(article.text or "") if article else ""
    if not text:
        for boilerplate in parsed.select("nav, footer, aside, form"):
            if boilerplate.attrs is not None:
                boilerplate.decompose()
        root = parsed.find("main") or parsed.find("article") or parsed.body or parsed
        text = clean_text(root.get_text(" ", strip=True))
    if not text:
        raise SearchError("No readable article text was found.")
    return Collected(url, (title or fallback_title or url)[:250], text[:100_000], "html", published)


def _is_feed(response: Response) -> bool:
    content_type = response.content_type.lower()
    sample = response.content.lstrip(b"\xef\xbb\xbf \t\r\n")[:512].lower()
    is_xml = sample.startswith((b"<?xml", b"<rss", b"<feed", b"<rdf:"))
    return is_xml or any(kind in content_type for kind in ("/rss+xml", "/atom+xml", "/xml"))


def collect_source(url: str, title: str, *, http: PublicHTTP = COMPANY_HTTP,
                   approved: Callable[[], bool] = lambda: True) -> tuple[list[Collected], list[dict[str, str]]]:
    """Read an approved page or up to 12 RSS entries; never request external entry URLs."""
    hosts = site_hosts(url)
    final_url, response = fetch_public(http, url, hosts, approved)
    if not _is_feed(response):
        return [_html(final_url, response, title)], []

    feed = feedparser.parse(response.content)
    if not feed.version or (feed.bozo and not feed.entries):
        raise SearchError("The source did not return a readable RSS or Atom feed.")
    results: list[Collected] = []
    failures: list[dict[str, str]] = []
    seen = set()
    for entry in feed.entries[:FEED_ENTRIES]:
        if not approved():
            break
        entry_url = entry.get("link")
        if not entry_url:
            failures.append({"url": final_url, "error": "A feed entry has no public link."})
            continue
        try:
            entry_url = normalize_url(urljoin(final_url, entry_url))
        except ValueError:
            failures.append({"url": final_url, "error": "A feed entry has an invalid link."})
            continue
        if entry_url in seen:
            continue
        seen.add(entry_url)
        entry_title = clean_text(BeautifulSoup(entry.get("title", ""), "html.parser").get_text(" "))[:250] or title
        published_value = entry.get("published_parsed")  # Atom updated is not a publish date.
        published = date(*published_value[:3]) if published_value else None
        same_site = urlsplit(entry_url).hostname in hosts and urlsplit(entry_url).scheme == urlsplit(final_url).scheme
        if same_site and entry_url != final_url:
            try:
                article_url, article = fetch_public(http, entry_url, hosts, approved)
                item = _html(article_url, article, entry_title)
                results.append(Collected(item.url, item.title, item.text, item.kind, item.published_at or published))
                continue
            except (SearchError, ValueError) as error:
                failures.append({"url": entry_url, "error": str(error)})

        # The existing approved feed is the evidence for these words; no external HTTP request.
        summary = BeautifulSoup(entry.get("summary", ""), "html.parser")
        visible_html(summary)
        text = clean_text(summary.get_text(" ", strip=True))
        if text:
            results.append(Collected(entry_url, entry_title, text[:12_000], "rss", published))
        else:
            failures.append({"url": entry_url, "error": "No readable feed excerpt was available."})
    return results, failures
