"""DuckDuckGo Playwright browser searcher with clean httpx HTML fallback."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, quote_plus, unquote, urlparse, urlunparse

import httpx

from .config import NemOSINTConfig
from .logger import SessionLogger
from .models import SearchHit

try:
    from playwright.async_api import async_playwright
except ImportError:  # pragma: no cover - covered via monkeypatch in tests
    async_playwright = None  # type: ignore[assignment]

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
)
_CHALLENGE_MARKERS = (
    "anomaly-modal",
    "challenge-form",
    "unfortunately, bots use duckduckgo",
    "bots use duckduckgo too",
    "please complete the following challenge",
    "verify you are human",
    "g-recaptcha",
    "h-captcha",
    "cf-turnstile",
    "ddg-captcha",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _unwrap_ddg_url(raw_url: str) -> str:
    """Resolve DuckDuckGo redirect links (/l/?uddg=...) into target URLs."""
    url = raw_url.strip()
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    parsed = urlparse(url)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        uddg = parse_qs(parsed.query).get("uddg")
        if uddg and uddg[0]:
            return unquote(uddg[0])
    if parsed.path.startswith("/y.js") or "duckduckgo.com/y.js" in url:
        return ""
    if not parsed.scheme:
        return ""
    return url


def _normalize_dedupe_key(url: str) -> str:
    parsed = urlparse(url)
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/") or "/", "", parsed.query, ""))


def _detect_challenge(html_text: str, status_code: int | None = None) -> str | None:
    """Detect anti-bot / CAPTCHA pages without attempting any bypass."""
    if status_code in (403, 429):
        return f"http_{status_code}"
    lower = html_text.lower()
    for marker in _CHALLENGE_MARKERS:
        if marker in lower:
            return marker
    if status_code == 202 and ("anomaly" in lower or "challenge" in lower):
        return "http_202_challenge"
    return None


class _DDGHtmlParser(HTMLParser):
    """Parses both modern DuckDuckGo DOM and html.duckduckgo.com results."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._in_result = False
        self._result_depth = 0
        self._in_title = False
        self._title_depth = 0
        self._in_snippet = False
        self._snippet_depth = 0
        self._current_url = ""
        self._title_parts: list[str] = []
        self._snippet_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k: (v or "") for k, v in attrs}
        classes = set(attr_map.get("class", "").split())
        testid = attr_map.get("data-testid", "")

        if not self._in_result:
            is_modern = tag == "article" and testid == "result"
            is_html_ddg = (
                tag == "div"
                and ("result" in classes or "web-result" in classes)
                and "result--ad" not in classes
                and "results" not in classes
            )
            if is_modern or is_html_ddg:
                self._in_result = True
                self._result_depth = 1
                self._current_url = ""
                self._title_parts = []
                self._snippet_parts = []
                return

        if not self._in_result:
            return

        if tag not in _VOID_TAGS:
            self._result_depth += 1

        if not self._in_title and tag == "a" and (testid == "result-title-a" or "result__a" in classes):
            href = _unwrap_ddg_url(attr_map.get("href", ""))
            if href and not self._current_url:
                self._current_url = href
            self._in_title = True
            self._title_depth = 1
        elif self._in_title and tag not in _VOID_TAGS:
            self._title_depth += 1

        if not self._in_snippet and (testid == "result-snippet" or "result__snippet" in classes):
            self._in_snippet = True
            self._snippet_depth = 1
        elif self._in_snippet and tag not in _VOID_TAGS:
            self._snippet_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if not self._in_result or tag in _VOID_TAGS:
            return

        if self._in_title:
            self._title_depth -= 1
            if self._title_depth <= 0:
                self._in_title = False

        if self._in_snippet:
            self._snippet_depth -= 1
            if self._snippet_depth <= 0:
                self._in_snippet = False

        self._result_depth -= 1
        if self._result_depth <= 0:
            title = " ".join("".join(self._title_parts).split())
            snippet = " ".join("".join(self._snippet_parts).split())
            if self._current_url and title:
                self.results.append({"title": title, "url": self._current_url, "snippet": snippet})
            self._in_result = False
            self._in_title = False
            self._in_snippet = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
        elif self._in_snippet:
            self._snippet_parts.append(data)


class _TextExtractor(HTMLParser):
    """Lightweight HTML-to-text extractor skipping script/style tags."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "noscript", "svg"):
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript", "svg") and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            stripped = data.strip()
            if stripped:
                self._chunks.append(stripped)

    def text(self, max_chars: int = 500) -> str:
        joined = " ".join(self._chunks)
        if len(joined) <= max_chars:
            return joined
        return joined[: max_chars - 3].rsplit(" ", 1)[0].rstrip() + "..."


def parse_ddg_html(html_text: str) -> list[dict[str, str]]:
    """Parse DuckDuckGo HTML into title/url/snippet dictionaries."""
    parser = _DDGHtmlParser()
    parser.feed(html_text)
    parser.close()
    return parser.results


def extract_page_excerpt(html_text: str, max_chars: int = 500) -> str:
    """Extract a clean short text excerpt from an HTML document."""
    parser = _TextExtractor()
    parser.feed(html_text[:200_000])
    parser.close()
    return parser.text(max_chars=max_chars)


class DDGBrowserSearcher:
    """Searches DuckDuckGo using Playwright Chromium with optional httpx HTML fallback."""

    def __init__(self, config: NemOSINTConfig, logger: SessionLogger | None = None) -> None:
        self.config = config
        self.logger = logger

    def _log(self, stage: str, message: str, data: dict[str, Any] | None = None) -> None:
        if self.logger is not None:
            self.logger.log_event(stage, message, data)

    async def search(self, queries: list[str], max_results_per_query: int | None = None) -> list[SearchHit]:
        """Execute DuckDuckGo searches across queries and return deduplicated SearchHit entries."""
        clean_queries = [q.strip() for q in queries if q and q.strip()]
        limit = max_results_per_query if max_results_per_query is not None else self.config.ddg_max_results
        if not clean_queries or limit <= 0:
            return []

        seen_urls: set[str] = set()
        hits, pw_unavailable_reason = await self._search_playwright(clean_queries, limit, seen_urls)

        if pw_unavailable_reason is not None:
            self._log("ddg_browser_unavailable", "Could not start Playwright Chromium",
                      {"reason": pw_unavailable_reason})
            if self.config.allow_http_fallback:
                self._log(
                    "ddg_fallback",
                    "Playwright unavailable; falling back to httpx DuckDuckGo HTML parsing",
                    {"reason": pw_unavailable_reason},
                )
                hits = await self._search_httpx(clean_queries, limit, seen_urls)
            else:
                self._log(
                    "ddg_error",
                    "Playwright unavailable and HTTP fallback is disabled",
                    {"reason": pw_unavailable_reason},
                )
                return []

        if self.config.ddg_fetch_pages and hits:
            await self._populate_excerpts(hits)

        self._log("ddg_complete", "DuckDuckGo search finished", {"total_hits": len(hits)})
        return hits

    def _collect_hits(
        self,
        query: str,
        raw_items: list[dict[str, str]],
        limit: int,
        seen_urls: set[str],
    ) -> list[SearchHit]:
        collected: list[SearchHit] = []
        for item in raw_items:
            url = item["url"]
            key = _normalize_dedupe_key(url)
            if key in seen_urls:
                continue
            seen_urls.add(key)
            hit = SearchHit(
                query=query,
                title=item["title"],
                url=url,
                snippet=item.get("snippet", ""),
                source="duckduckgo",
                page_excerpt="",
                timestamp=_utc_now_iso(),
            )
            collected.append(hit)
            self._log("ddg_hit", "Collected DuckDuckGo hit", {"query": query, "url": url, "title": hit.title})
            if len(collected) >= limit:
                break
        return collected

    async def _search_playwright(
        self,
        queries: list[str],
        limit: int,
        seen_urls: set[str],
    ) -> tuple[list[SearchHit], str | None]:
        if async_playwright is None:
            return [], "playwright package not installed"

        hits: list[SearchHit] = []
        timeout_ms = int(self.config.request_timeout * 1000)

        try:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(headless=self.config.headless)
                try:
                    context = await browser.new_context(user_agent=_USER_AGENT)
                    page = await context.new_page()
                    page.set_default_timeout(timeout_ms)

                    for query in queries:
                        self._log("ddg_query", "Running Playwright DuckDuckGo query", {"query": query})
                        search_url = f"https://duckduckgo.com/?q={quote_plus(query)}&ia=web"
                        try:
                            response = await page.goto(search_url, wait_until="domcontentloaded")
                            status = response.status if response is not None else None
                            try:
                                await page.wait_for_selector(
                                    "article[data-testid='result'], .result__a, #links",
                                    timeout=min(timeout_ms, 8000),
                                )
                            except Exception:
                                pass

                            html_text = await page.content()
                            challenge = _detect_challenge(html_text, status)
                            if challenge:
                                self._log(
                                    "blocked",
                                    "Anti-bot or CAPTCHA challenge detected; stopping search",
                                    {"query": query, "reason": challenge, "url": search_url},
                                )
                                break

                            if status is not None and status >= 400:
                                self._log("ddg_error", "DuckDuckGo returned an HTTP error",
                                          {"query": query, "http_status": status})
                                continue
                            parsed = parse_ddg_html(html_text)
                            if not parsed:
                                # Retry once against static HTML endpoint if JS view produced no nodes.
                                html_url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
                                resp_html = await page.goto(html_url, wait_until="domcontentloaded")
                                html_status = resp_html.status if resp_html is not None else None
                                html_text = await page.content()
                                challenge = _detect_challenge(html_text, html_status)
                                if challenge:
                                    self._log(
                                        "blocked",
                                        "Anti-bot or CAPTCHA challenge detected; stopping search",
                                        {"query": query, "reason": challenge, "url": html_url},
                                    )
                                    break
                                if html_status is not None and html_status >= 400:
                                    self._log("ddg_error", "DuckDuckGo returned an HTTP error",
                                              {"query": query, "http_status": html_status})
                                    continue
                                parsed = parse_ddg_html(html_text)

                            hits.extend(self._collect_hits(query, parsed, limit, seen_urls))
                        except Exception as exc:
                            self._log(
                                "ddg_error",
                                "Playwright query failed",
                                {"query": query, "error": type(exc).__name__},
                            )
                finally:
                    await browser.close()
        except Exception as exc:
            return [], type(exc).__name__

        return hits, None

    async def _search_httpx(
        self,
        queries: list[str],
        limit: int,
        seen_urls: set[str],
    ) -> list[SearchHit]:
        hits: list[SearchHit] = []
        headers = {"User-Agent": _USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
        async with httpx.AsyncClient(
            timeout=self.config.request_timeout,
            follow_redirects=True,
            headers=headers,
        ) as client:
            for query in queries:
                self._log("ddg_query", "Running httpx fallback DuckDuckGo query", {"query": query})
                url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
                try:
                    resp = await client.get(url)
                    challenge = _detect_challenge(resp.text, resp.status_code)
                    if challenge:
                        self._log(
                            "blocked",
                            "Anti-bot or CAPTCHA challenge detected in HTTP fallback; stopping search",
                            {"query": query, "reason": challenge, "url": url},
                        )
                        break
                    if resp.status_code >= 400:
                        self._log(
                            "ddg_error",
                            "DuckDuckGo HTTP fallback returned error status",
                            {"query": query, "http_status": resp.status_code},
                        )
                        continue
                    parsed = parse_ddg_html(resp.text)
                    hits.extend(self._collect_hits(query, parsed, limit, seen_urls))
                except Exception as exc:
                    self._log(
                        "ddg_error",
                        "DuckDuckGo HTTP fallback query failed",
                        {"query": query, "error": type(exc).__name__},
                    )
        return hits

    async def _populate_excerpts(self, hits: list[SearchHit]) -> None:
        sem = asyncio.Semaphore(min(5, max(1, self.config.site_concurrency)))
        headers = {"User-Agent": _USER_AGENT}
        timeout = min(self.config.request_timeout, 10.0)

        async def _fetch_one(client: httpx.AsyncClient, hit: SearchHit) -> None:
            async with sem:
                try:
                    resp = await client.get(hit.url)
                    ctype = resp.headers.get("content-type", "").lower()
                    if resp.status_code != 200 or ("html" not in ctype and "text/plain" not in ctype):
                        return
                    if _detect_challenge(resp.text, resp.status_code):
                        return
                    hit.page_excerpt = extract_page_excerpt(resp.text, max_chars=500)
                except Exception as exc:
                    self._log(
                        "ddg_excerpt_error",
                        "Failed fetching page excerpt",
                        {"url": hit.url, "error": type(exc).__name__},
                    )

        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=headers) as client:
            await asyncio.gather(*(_fetch_one(client, h) for h in hits))
