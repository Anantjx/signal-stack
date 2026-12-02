"""Shared, robots-aware transport for public discovery requests."""

import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from threading import Lock
from time import monotonic, sleep
from urllib.parse import unquote, urlsplit
from urllib.robotparser import RobotFileParser

import requests

AGENT = "SignalStack"


class SearchError(RuntimeError):
    def __init__(self, message: str, *, blocked: bool = False, status_code: int | None = None) -> None:
        super().__init__(message)
        self.blocked = blocked
        self.status_code = status_code


@dataclass
class Response:
    content: bytes
    status: int
    location: str | None = None
    content_type: str = ""


@dataclass
class Domain:
    lock: Lock = field(default_factory=Lock)
    rules: dict[str, tuple[RobotFileParser, float]] = field(default_factory=dict)
    next_request: float = 0
    blocked_until: float = 0
    interval: float = 2


class PublicHTTP:
    """Pace each domain, honor robots and never follow redirects or challenges."""

    def __init__(self, transport: Callable[..., requests.Response] = requests.request,
                 allowed_hosts: set[str] | None = None) -> None:
        self.domains: dict[str, Domain] = {}
        self.lock = Lock()
        self.transport = transport
        self.allowed_hosts = allowed_hosts if allowed_hosts is not None else {"lite.duckduckgo.com", "news.google.com"}

    @staticmethod
    def _retry_after(value: str) -> float:
        try:
            return float(int(value))
        except ValueError:
            try:
                return (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
            except (ValueError, TypeError, OverflowError):
                return 60

    def _request(self, domain: Domain, method: str, url: str, data: dict[str, str] | None) -> Response:
        host = urlsplit(url).hostname
        now = monotonic()
        if now < domain.blocked_until:
            raise SearchError(f"{host} is in a cooldown after blocking or throttling requests.", blocked=True)
        wait = domain.next_request - now
        if wait > 30:
            raise SearchError(f"{host} requires a crawl delay longer than the per-run wait budget.", blocked=True)
        sleep(max(0, wait))
        contact = os.getenv("CRAWLER_CONTACT", "").strip()
        user_agent = f"{AGENT}/0.2" + (f" ({contact})" if contact else "")
        try:
            with self.transport(method, url, data=data, headers={"User-Agent": user_agent},
                                stream=True, timeout=(4, 10), allow_redirects=False) as result:
                code = result.status_code
                if code in {202, 401, 403, 418, 429, 451}:
                    domain.blocked_until = monotonic() + max(60, self._retry_after(result.headers.get("Retry-After", "")))
                    raise SearchError(f"{host} blocked or throttled the request (HTTP {code}).", blocked=True, status_code=code)
                if code != 200:
                    return Response(b"", code, result.headers.get("Location"))
                content = bytearray()
                deadline = monotonic() + 12
                for chunk in result.iter_content(chunk_size=32768):
                    content.extend(chunk)
                    if len(content) > 2 * 1024 * 1024 or monotonic() > deadline:
                        raise SearchError(f"{host} exceeded the discovery response limits.")
                return Response(bytes(content), code, content_type=result.headers.get("Content-Type", ""))
        except requests.RequestException as error:
            raise SearchError(f"{host} could not be reached ({type(error).__name__}).") from error
        finally:
            domain.next_request = monotonic() + domain.interval

    def _rules(self, domain: Domain, origin: str) -> RobotFileParser:
        cached = domain.rules.get(origin)
        if cached and monotonic() < cached[1]:
            return cached[0]
        url = f"{origin}/robots.txt"
        response = self._request(domain, "GET", url, None)
        parser = RobotFileParser(url)
        if response.status == 200 and not response.content.lstrip(b"\xef\xbb\xbf \t\n\r").startswith(b"<"):
            parser.parse(response.content.decode("utf-8-sig", errors="replace").splitlines())
        elif response.status in {404, 410}:
            parser.allow_all = True
        else:
            raise SearchError(f"Could not read a usable robots.txt at {url} (HTTP {response.status}).")
        rate = parser.request_rate(AGENT)
        rate_delay = rate.seconds / rate.requests if rate and rate.requests > 0 else 0
        domain.interval = max(domain.interval, parser.crawl_delay(AGENT) or 0, rate_delay)
        domain.next_request = monotonic() + domain.interval
        domain.rules[origin] = (parser, monotonic() + 1800)
        return parser

    @staticmethod
    def _allows(parser: RobotFileParser, url: str) -> bool:
        # Python 3.11 robotparser parses groups but uses first-match literal paths.
        # Apply longest-match precedence and wildcard/end anchors to its parsed rules.
        parts = urlsplit(url)
        path = unquote(parts.path + (f"?{parts.query}" if parts.query else ""))
        groups = [entry for entry in parser.entries if entry.applies_to(AGENT)]
        if not groups and parser.default_entry is not None:
            groups = [parser.default_entry]
        matches = []
        for group in groups:
            for rule in group.rulelines:
                pattern = unquote(rule.path)
                stem = re.escape(pattern.removesuffix("$")).replace(r"\*", ".*")
                if re.match(stem + ("$" if pattern.endswith("$") else ""), path):
                    matches.append((len(pattern.removesuffix("$").replace("*", "")), rule.allowance))
        return max(matches)[1] if matches else parser.can_fetch(AGENT, url)

    def fetch(self, method: str, url: str, data: dict[str, str] | None = None, *,
              redirects: bool = False, site_hosts: set[str] | None = None) -> Response:
        parts = urlsplit(url)
        hosts = self.allowed_hosts if site_hosts is None else site_hosts
        if parts.scheme not in {"https", "http"} or parts.hostname not in hosts:
            raise SearchError("The URL is outside the permitted public site.")
        origin = f"{parts.scheme}://{parts.netloc}"
        with self.lock:
            domain = self.domains.setdefault(parts.hostname, Domain())
        with domain.lock:
            if not self._allows(self._rules(domain, origin), url):
                raise SearchError(f"robots.txt disallows {origin}{parts.path} for {AGENT}.", blocked=True)
            response = self._request(domain, method, url, data)
            if response.status != 200 and not (redirects and response.status in {301, 302, 303, 307, 308}):
                raise SearchError(f"{origin}{parts.path} returned HTTP {response.status}.", status_code=response.status)
            return response
