"""Web plugin for Grounded Kernel Harness (GKH).

Provides online research verbs:
  - k.search(query, budget=500): HTML search returning top 5 {title, url, snippet}.
  - k.fetch(url, budget=800): HTTP fetch with readable text extraction.

Stdlib-only (urllib, html.parser).
Honest unavailability: never fake results, never return empty list disguised as success.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import List, Dict, Any, Optional

from ..responses import Response
from ..receipts import CommandReceipt


_MANIFEST = {
    "name": "web",
    "purpose": "web online research: search HTML endpoint, fetch and extract readable page text",
}


def manifest() -> dict:
    return dict(_MANIFEST)


VERBS = {
    "search": "search(query, budget=500) — search web via HTML endpoint -> top 5 {title, url, snippet}",
    "fetch": "fetch(url, budget=800) — fetch web page, extract readable text, strip scripts/styles -> {url, title, text}",
}


_USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"
_MAX_FETCH_BYTES = 2 * 1024 * 1024  # 2MB


class _DuckDuckGoHTMLParser(HTMLParser):
    """Defensive HTML parser for DuckDuckGo HTML results."""

    def __init__(self):
        super().__init__()
        self.results: List[Dict[str, str]] = []
        self._current_result: Optional[Dict[str, str]] = None
        self._in_title = False
        self._in_snippet = False
        self._title_chunks: List[str] = []
        self._snippet_chunks: List[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]):
        attr_dict = {k.lower(): v for k, v in attrs if v is not None}
        classes = attr_dict.get("class", "").split()

        if tag == "div" and "result" in classes and "results_links" in classes:
            self._current_result = {"title": "", "url": "", "snippet": ""}
            self._title_chunks = []
            self._snippet_chunks = []

        elif tag == "a" and "result__snippet" in classes:
            self._in_snippet = True
            self._snippet_chunks = []

        elif tag == "a" and "result__url" in classes:
            href = attr_dict.get("href", "")
            if self._current_result is not None:
                if "uddg=" in href:
                    parsed = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                    href = parsed.get("uddg", [href])[0]
                self._current_result["url"] = href

        elif tag == "a" and "result__a" in classes:
            self._in_title = True
            self._title_chunks = []
            href = attr_dict.get("href", "")
            if self._current_result is not None and not self._current_result.get("url"):
                if "uddg=" in href:
                    parsed = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                    href = parsed.get("uddg", [href])[0]
                self._current_result["url"] = href

    def handle_endtag(self, tag: str):
        if tag == "a" and self._in_title:
            self._in_title = False
            if self._current_result is not None:
                self._current_result["title"] = " ".join("".join(self._title_chunks).split())

        elif (tag == "a" or tag == "div") and self._in_snippet:
            self._in_snippet = False
            if self._current_result is not None:
                self._current_result["snippet"] = " ".join("".join(self._snippet_chunks).split())

        elif tag == "div" and self._current_result is not None:
            if self._current_result.get("title") and self._current_result.get("url"):
                self.results.append(self._current_result)
                self._current_result = None

    def handle_data(self, data: str):
        if self._in_title:
            self._title_chunks.append(data)
        elif self._in_snippet:
            self._snippet_chunks.append(data)


class _HTMLTextExtractor(HTMLParser):
    """Extracts clean readable text from HTML, skipping scripts/styles/nav/footer."""

    _SKIP_TAGS = {"script", "style", "nav", "footer", "header", "svg", "noscript", "iframe"}

    def __init__(self):
        super().__init__()
        self.title = ""
        self.text_chunks: List[str] = []
        self._in_title = False
        self._title_chunks: List[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]):
        tag_lower = tag.lower()
        if tag_lower in self._SKIP_TAGS:
            self._skip_depth += 1
        elif tag_lower == "title":
            self._in_title = True
            self._title_chunks = []

    def handle_endtag(self, tag: str):
        tag_lower = tag.lower()
        if tag_lower in self._SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
        elif tag_lower == "title":
            self._in_title = False
            self.title = " ".join("".join(self._title_chunks).split())
        elif tag_lower in {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "br"}:
            if self._skip_depth == 0:
                self.text_chunks.append("\n")

    def handle_data(self, data: str):
        if self._in_title:
            self._title_chunks.append(data)
        elif self._skip_depth == 0:
            cleaned = data.strip()
            if cleaned:
                self.text_chunks.append(data)

    def get_clean_text(self) -> str:
        raw = "".join(self.text_chunks)
        lines = [line.strip() for line in raw.splitlines()]
        non_empty = [line for line in lines if line]
        return "\n".join(non_empty)


def _http_get(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 15) -> tuple[int, bytes, Dict[str, str], Optional[str]]:
    """Performs HTTP GET with stdlib urllib."""
    hdrs = {"User-Agent": _USER_AGENT}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            content = resp.read(_MAX_FETCH_BYTES)
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return status, content, resp_headers, None
    except urllib.error.HTTPError as err:
        try:
            body = err.read(_MAX_FETCH_BYTES)
        except Exception:
            body = b""
        return err.code, body, {}, f"HTTP {err.code}: {err.reason}"
    except urllib.error.URLError as err:
        return 0, b"", {}, f"URL Error: {err.reason if hasattr(err, 'reason') else err}"
    except Exception as ex:
        return 0, b"", {}, f"Network Error: {ex}"


def search(ctx, query: str, budget: int = 500) -> Response:
    """Executes online web search and returns top 5 results."""
    receipts: List[CommandReceipt] = []
    cwd = str(getattr(ctx.kernel, "_cwd", "."))

    if not query or not query.strip():
        payload = {
            "available": False,
            "reason": "empty search query",
            "query": query,
        }
        return ctx.respond(payload, receipts, budget=budget)

    search_url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote_plus(query)}"
    status, body, _, err = _http_get(search_url, timeout=15)

    receipt = CommandReceipt(
        argv=("web.search", query),
        cwd=cwd,
        returncode=0 if status == 200 else status or 1,
        stdout=f"HTTP {status}, {len(body)} bytes",
        stderr=err or "",
        started_at=datetime.now(timezone.utc).isoformat(),
        duration_ms=0,
        timed_out=False,
    )
    receipts.append(receipt)

    if status != 200 or not body:
        payload = {
            "available": False,
            "reason": err or f"search endpoint returned HTTP {status}",
            "query": query,
        }
        return ctx.respond(payload, receipts, budget=budget)

    try:
        html_text = body.decode("utf-8", errors="replace")
        parser = _DuckDuckGoHTMLParser()
        parser.feed(html_text)
        results = parser.results[:5]
    except Exception as ex:
        payload = {
            "available": False,
            "reason": f"HTML parse error: {ex}",
            "query": query,
        }
        return ctx.respond(payload, receipts, budget=budget)

    if not results:
        payload = {
            "available": False,
            "reason": "zero search results returned from endpoint",
            "query": query,
        }
        return ctx.respond(payload, receipts, budget=budget)

    payload = {
        "available": True,
        "query": query,
        "count": len(results),
        "results": results,
    }
    return ctx.respond(payload, receipts, budget=budget)


def fetch(ctx, url: str, budget: int = 800) -> Response:
    """Fetches web page and extracts readable text."""
    receipts: List[CommandReceipt] = []
    cwd = str(getattr(ctx.kernel, "_cwd", "."))

    if not url or not url.strip():
        payload = {
            "available": False,
            "reason": "empty URL",
            "url": url,
        }
        return ctx.respond(payload, receipts, budget=budget)

    parsed_url = urllib.parse.urlparse(url.strip())
    if parsed_url.scheme not in ("http", "https"):
        payload = {
            "available": False,
            "reason": f"unsupported URL scheme '{parsed_url.scheme}': only http and https allowed",
            "url": url,
        }
        return ctx.respond(payload, receipts, budget=budget)

    status, body, headers, err = _http_get(url, timeout=15)

    receipt = CommandReceipt(
        argv=("web.fetch", url),
        cwd=cwd,
        returncode=0 if status == 200 else status or 1,
        stdout=f"HTTP {status}, {len(body)} bytes",
        stderr=err or "",
        started_at=datetime.now(timezone.utc).isoformat(),
        duration_ms=0,
        timed_out=False,
    )
    receipts.append(receipt)

    if status != 200 or not body:
        payload = {
            "available": False,
            "reason": err or f"HTTP fetch returned status {status}",
            "url": url,
        }
        return ctx.respond(payload, receipts, budget=budget)

    content_type = headers.get("content-type", "")
    charset = "utf-8"
    if "charset=" in content_type:
        match = re.search(r"charset=([\w-]+)", content_type)
        if match:
            charset = match.group(1)

    try:
        html_text = body.decode(charset, errors="replace")
        extractor = _HTMLTextExtractor()
        extractor.feed(html_text)
        clean_text = extractor.get_clean_text()
        title = extractor.title or parsed_url.netloc
    except Exception as ex:
        payload = {
            "available": False,
            "reason": f"Text extraction error: {ex}",
            "url": url,
        }
        return ctx.respond(payload, receipts, budget=budget)

    if not clean_text:
        payload = {
            "available": False,
            "reason": "page contained no extractable readable text",
            "url": url,
            "title": title,
        }
        return ctx.respond(payload, receipts, budget=budget)

    char_limit = budget * 4  # ~4 chars per token budget
    text_truncated = clean_text[:char_limit] + ("\n... [truncated to budget]" if len(clean_text) > char_limit else "")

    payload = {
        "available": True,
        "url": url,
        "title": title,
        "text": text_truncated,
        "total_chars": len(clean_text),
    }
    return ctx.respond(payload, receipts, budget=budget)
