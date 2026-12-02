"""Fetch a bounded set of public pages on the submitted company website."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from ipaddress import IPv6Address, ip_address
import re
import socket
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
import trafilatura

from app.crawler.robots import PublicHTTP, Response, SearchError
from app.crawler.urls import normalize_url

SECTIONS = {
    "About": ("about", "about-us", "who-we-are", "our-story", "company"),
    "Products": ("products", "product", "services", "solutions", "offerings", "what-we-do"),
    "Programs": ("programs", "our-programs", "programmes", "our-programmes", "initiatives", "our-initiatives",
                 "causes", "our-causes", "all-causes"),
    "Pricing": ("pricing", "prices", "plans", "rates", "fees"),
}
FALLBACK_SECTIONS = ("About", "Products", "Pricing")
RESTRICTED_PATH = re.compile(r"(?:^|/)(?:log-?in|sign-?in|sign-?up|auth|account|checkout)(?:/|$)", re.IGNORECASE)


class PublicAddressAdapter(HTTPAdapter):
    """Connect to the checked IP while preserving HTTP Host, TLS SNI and certificate checks."""

    def get_connection_with_tls_context(self, request: requests.PreparedRequest, verify: bool | str,
                                        proxies: dict[str, str] | None = None,
                                        cert: str | tuple[str, str] | None = None) -> Any:
        host_params, pool_kwargs = self.build_connection_pool_key_attributes(request, verify, cert)
        hostname = host_params["host"]
        parts = urlsplit(request.url or "")
        port = parts.port or (443 if parts.scheme == "https" else 80)
        if port != (443 if parts.scheme == "https" else 80):
            raise SearchError("Only standard HTTP and HTTPS ports are allowed for company research.", blocked=True)
        try:
            addresses = [ip_address(record[4][0]) for record in socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)]
        except (OSError, ValueError) as error:
            raise SearchError(f"Could not resolve public website {hostname}.") from error
        if not addresses or any(not address.is_global or address.is_multicast
                                or (isinstance(address, IPv6Address) and (address.ipv4_mapped or address.sixtofour))
                                for address in addresses):
            raise SearchError("Company research only allows public internet addresses.", blocked=True)
        host_params["host"] = str(next((address for address in addresses if address.version == 4), addresses[0]))
        request.headers["Host"] = parts.netloc
        if parts.scheme == "https":
            pool_kwargs.update(server_hostname=hostname, assert_hostname=hostname)
        return self.poolmanager.connection_from_host(**host_params, pool_kwargs=pool_kwargs)


@contextmanager
def _public_request(method: str, url: str, **kwargs: Any) -> Iterator[requests.Response]:
    with requests.Session() as session:
        session.trust_env = False
        adapter = PublicAddressAdapter()
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        with session.request(method, url, **kwargs) as response:
            yield response


COMPANY_HTTP = PublicHTTP(_public_request, set())


@dataclass(frozen=True)
class Page:
    label: str
    url: str
    text: str
    description: str = ""


def site_hosts(url: str) -> set[str]:
    host = urlsplit(url).hostname or ""
    apex = host.removeprefix("www.")
    return {apex, f"www.{apex}"}


def fetch_public(http: PublicHTTP, url: str, hosts: set[str],
                 approved: Callable[[], bool] | None = None) -> tuple[str, Response]:
    """Fetch within a single site's approved scope, checking robots after each redirect."""
    for _ in range(4):
        parts = urlsplit(url)
        if parts.hostname not in hosts:
            raise SearchError("The page redirected outside the permitted public site.", blocked=True)
        if approved is not None and not approved():
            raise SearchError("The source is no longer approved.", blocked=True)
        if RESTRICTED_PATH.search(unquote(parts.path)):
            raise SearchError("The page leads to a login or account flow.", blocked=True)
        response = http.fetch("GET", url, redirects=True, site_hosts=hosts)
        if response.status == 200:
            return url, response
        if not response.location:
            raise SearchError("The site returned a redirect without a destination.")
        target = normalize_url(urljoin(url, response.location))
        if parts.scheme == "https" and urlsplit(target).scheme != "https":
            raise SearchError("The site redirected from HTTPS to an insecure URL.", blocked=True)
        url = target
    raise SearchError("The page exceeded the redirect limit.")


def public_html(response: Response) -> BeautifulSoup:
    media_type = response.content_type.split(";", 1)[0].strip().lower()
    if media_type not in {"text/html", "application/xhtml+xml"}:
        raise SearchError("The page did not return HTML.")
    if re.search(rb'"isAccessibleForFree"\s*:\s*(?:false|"false")|challenge-platform|px-captcha',
                 response.content, re.IGNORECASE):
        raise SearchError("The page indicates a paywall or automated access challenge.", blocked=True)
    parsed = BeautifulSoup(response.content, "html.parser")
    if re.search(r"this (?:post|article) is (?:for paying subscribers|available to subscribers) only",
                 parsed.get_text(" ", strip=True), re.IGNORECASE):
        raise SearchError("The publisher marks this article as subscriber-only.", blocked=True)
    return parsed


def _section_urls(home: str, soup: BeautifulSoup, hosts: set[str]) -> dict[str, str]:
    best: dict[str, tuple[int, str]] = {}
    for link in soup.select("a[href]"):
        try:
            target = normalize_url(urljoin(home, link["href"]))
        except ValueError:
            continue
        parts = urlsplit(target)
        if (parts.hostname not in hosts or target == home or RESTRICTED_PATH.search(unquote(parts.path))
                or (urlsplit(home).scheme == "https" and parts.scheme != "https")):
            continue
        label = re.sub(r"[^\w]+", "-", link.get_text(" ", strip=True).casefold()).strip("-")
        segments = [unquote(segment).lower() for segment in parts.path.strip("/").split("/")]
        for category, aliases in SECTIONS.items():
            score = 2 if label in aliases else 0
            if any(segment in aliases for segment in segments):
                score += 1
            if score and (category not in best or score > best[category][0]):
                best[category] = (score, target)
    return {category: best[category][1] for category in SECTIONS if category in best}


def visible_html(soup: BeautifulSoup) -> str:
    for tag in soup.select("script, style, template, noscript, [hidden], [aria-hidden='true'], [style]"):
        if tag.attrs is None:
            continue
        style = re.sub(r"\s+", "", tag.get("style", "").lower())
        if (tag.name not in {"script", "style", "template", "noscript"} and not tag.has_attr("hidden")
                and tag.get("aria-hidden") != "true" and not re.search(r"(?:display:none|visibility:hidden)", style)):
            continue
        tag.decompose()
    return str(soup)


def _extract(soup: BeautifulSoup) -> str:
    article = trafilatura.extract(visible_html(soup), include_links=False, include_comments=False) or ""
    rendered = soup.get_text(" ", strip=True)
    # Short or navigation-heavy pricing pages can be missed by main-text extraction.
    text = article if len(article) >= max(200, 0.7 * len(rendered)) else rendered
    return " ".join(text.split())[:4200]


def collect_pages(website: str, http: PublicHTTP | None = None) -> tuple[list[Page], list[dict[str, str]]]:
    """Read the homepage and linked sections, keeping a record of actual access failures."""
    hosts = site_hosts(website)
    client = http or COMPANY_HTTP
    pending = {"Homepage": website}
    pages: list[Page] = []
    outcomes: list[dict[str, str]] = []
    fetched: dict[str, tuple[str, BeautifulSoup]] = {}

    while pending:
        label = next(iter(pending))
        url = pending.pop(label)
        try:
            if url not in fetched:
                actual, response = fetch_public(client, url, hosts)
                soup = public_html(response)
                fetched[url] = fetched[actual] = (actual, soup)
            actual, soup = fetched[url]
            meta = soup.find("meta", attrs={"name": "description"})
            description = " ".join(meta.get("content", "").split())[:360] if meta else ""
            text = _extract(soup)
            if not text:
                raise SearchError("No readable text was found on the page.")
            if label == "Homepage":
                pending.update(_section_urls(actual, soup, hosts))
            if all(page.url != actual for page in pages):
                pages.append(Page(label, actual, text, description))
            outcomes.append({"page": label, "url": actual, "status": "fetched"})
        except (SearchError, ValueError) as error:
            status = "blocked" if isinstance(error, SearchError) and error.blocked else "unavailable"
            outcomes.append({"page": label, "url": url, "status": status, "message": str(error)})
            if label == "Homepage":
                pending.update({key: urljoin(website, f"/{key.lower()}") for key in FALLBACK_SECTIONS})
    return pages, outcomes
