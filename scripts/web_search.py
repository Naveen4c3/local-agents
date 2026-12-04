#!/usr/bin/env python3
"""Keyless web search for the local AI stack.

Uses Exa's public MCP endpoint (no API key needed) so the same search works
inside Jan and from `ai chat` / `ai ask` in a terminal.

CLI:
    python3 web_search.py "latest fedora release" [--count 5] [--fetch 1]

Prints JSON:
    {"query": "...", "results": [...], "fetched": [...], "sources": [...]}

Environment:
    EXA_MCP_URL        override the MCP endpoint
    EXA_API_KEY        optional; sent as x-api-key when set
    WEB_SEARCH_TIMEOUT seconds per HTTP request (default 40)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from urllib.parse import urlparse

MCP_URL = os.environ.get("EXA_MCP_URL", "https://mcp.exa.ai/mcp")
TIMEOUT = float(os.environ.get("WEB_SEARCH_TIMEOUT", "40"))
UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120 Safari/537.36"
)


class McpError(RuntimeError):
    pass


class McpSession:
    """Minimal MCP Streamable-HTTP client (initialize + tools/call)."""

    def __init__(self, url: str = MCP_URL, timeout: float = TIMEOUT):
        self.url = url
        self.timeout = timeout
        self.session_id = None
        self._next_id = 0
        self._conn = None

    # -- transport -----------------------------------------------------
    def _post(self, payload: dict) -> dict | None:
        self._next_id += 1
        payload.setdefault("jsonrpc", "2.0")
        if "id" in payload and payload["id"] is None:
            payload["id"] = self._next_id

        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": UA,
            "Connection": "keep-alive",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        api_key = os.environ.get("EXA_API_KEY")
        if api_key:
            headers["x-api-key"] = api_key

        target = urlparse(self.url)
        path = (target.path or "/") + (("?" + target.query) if target.query else "")
        body = json.dumps(payload).encode("utf-8")
        for attempt in (0, 1):
            if self._conn is None:
                cls = HTTPSConnection if target.scheme == "https" else HTTPConnection
                self._conn = cls(target.netloc, timeout=self.timeout)
            try:
                self._conn.request("POST", path, body=body, headers=headers)
                response = self._conn.getresponse()
                raw = response.read().decode("utf-8", "replace")
                if response.will_close:
                    # Server declined keep-alive; reconnect cleanly next call
                    # instead of paying for a failed request first.
                    self._conn.close()
                    self._conn = None
                break
            except (OSError, HTTPException) as exc:  # stale keep-alive: retry once
                self._conn.close()
                self._conn = None
                if attempt:
                    raise McpError(str(exc)) from exc
        if response.status >= 400:
            raise McpError(f"HTTP {response.status}: {raw[:300]}")
        self.session_id = response.headers.get("Mcp-Session-Id") or self.session_id
        content_type = response.headers.get("Content-Type", "")

        if not raw.strip():
            return None
        if "text/event-stream" in content_type or raw.lstrip().startswith("event:"):
            return self._parse_sse(raw)
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return self._parse_sse(raw)

    @staticmethod
    def _parse_sse(raw: str) -> dict | None:
        messages = []
        for line in raw.splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if not data or data == "[DONE]":
                continue
            try:
                messages.append(json.loads(data))
            except json.JSONDecodeError:
                continue
        if not messages:
            return None
        for message in messages:
            if "error" in message or "result" in message:
                return message
        return messages[-1]

    # -- protocol ------------------------------------------------------
    def initialize(self) -> None:
        result = self._post(
            {
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "local-ai", "version": "1.0"},
                },
            }
        )
        if not result or "error" in result:
            raise McpError(f"initialize failed: {result}")
        # Notification: no response expected.
        self._post({"method": "notifications/initialized"})

    def call(self, name: str, arguments: dict) -> str:
        result = self._post(
            {
                "id": None,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        )
        if not result:
            raise McpError("empty MCP response")
        if "error" in result:
            raise McpError(str(result["error"]))
        payload = result.get("result") or {}
        if payload.get("isError"):
            raise McpError(_content_text(payload) or "tool returned an error")
        return _content_text(payload)

    def __enter__(self) -> "McpSession":
        self.initialize()
        return self

    def __exit__(self, *_exc) -> None:
        return None


def _content_text(result: dict) -> str:
    parts = []
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text":
            parts.append(item.get("text") or "")
    return "\n".join(parts).strip()


def _split_results(text: str) -> list[dict]:
    """Exa returns 'Title: ...\\nURL: ...\\nPublished: ...\\nHighlights: ...' blocks."""
    blocks = re.split(r"\n\s*---+\s*\n", text or "")
    results = []
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        title = re.search(r"^Title:\s*(.+)$", block, re.M)
        url = re.search(r"^URL:\s*(\S+)", block, re.M)
        published = re.search(r"^Published:\s*(.+)$", block, re.M)
        if not title or not url:
            continue
        body = block
        marker = re.search(r"^Highlights:\s*$", block, re.M)
        if marker:
            body = block[marker.end():].strip()
        else:
            body = re.sub(
                r"^(?:Title|URL|Published|Author|Score):.*$", "", block, flags=re.M
            ).strip()
        results.append(
            {
                "title": title.group(1).strip(),
                "url": url.group(1).strip(),
                "published": (published.group(1).strip() if published else ""),
                "text": body,
            }
        )
    if not results and text.strip():
        # Unknown format: keep the raw text so the model still sees it.
        results.append({"title": "Web results", "url": "", "published": "", "text": text})
    return results


_LOCK = threading.RLock()
_SESSION = None


def _call(name: str, arguments: dict) -> str:
    """Reuse one initialised MCP session (and its TLS connection) across calls."""
    global _SESSION
    with _LOCK:
        for attempt in (0, 1):
            if _SESSION is None:
                session = McpSession()
                session.initialize()
                _SESSION = session
            try:
                return _SESSION.call(name, arguments)
            except McpError:
                _SESSION = None  # expired session: start over once
                if attempt:
                    raise


def search(query: str, count: int = 5) -> dict:
    raw = _call(
        "web_search_exa",
        {"query": query, "numResults": max(1, min(int(count), 10))},
    )
    return {"query": query, "results": _split_results(raw), "raw": raw}


def fetch(urls: list[str], max_chars: int = 3000) -> list[dict]:
    urls = [url for url in urls if url]
    if not urls:
        return []
    raw = _call(
        "web_fetch_exa",
        {"urls": urls, "maxCharacters": max(1, int(max_chars))},
    )
    pages = []
    for block in re.split(r"\n\s*---+\s*\n", raw):
        block = block.strip()
        if not block:
            continue
        url = re.search(r"^URL:\s*(\S+)", block, re.M)
        title = re.search(r"^Title:\s*(.+)$", block, re.M)
        pages.append(
            {
                "url": url.group(1).strip() if url else "",
                "title": title.group(1).strip() if title else "",
                "text": block,
            }
        )
    if not pages and raw.strip():
        pages.append({"url": urls[0], "title": "", "text": raw})
    return pages


def lookup(query: str, count: int = 5, fetch_count: int = 1) -> dict:
    data = search(query, count=count)
    pages = []
    if fetch_count > 0:
        urls = [result["url"] for result in data["results"] if result.get("url")]
        try:
            pages = fetch(urls[:fetch_count])
        except Exception:
            pages = []  # search results alone are still useful
    data["fetched"] = pages
    data["sources"] = _sources(data)
    return data


def _sources(data: dict) -> list[dict]:
    seen = set()
    sources = []
    for result in data.get("results") or []:
        url = (result.get("url") or "").strip()
        if url and url not in seen:
            seen.add(url)
            sources.append({"title": result.get("title") or url, "url": url})
    for page in data.get("fetched") or []:
        url = (page.get("url") or "").strip()
        if url and url not in seen:
            seen.add(url)
            sources.append({"title": page.get("title") or url, "url": url})
    return sources


def context_for(data: dict, budget: int = 3500, per_result: int = 600) -> str:
    lines = [f"Web search results for: {data.get('query', '')}", ""]
    for index, result in enumerate((data.get("results") or [])[:8], 1):
        lines.append(f"[{index}] {result.get('title') or 'Untitled'}")
        if result.get("url"):
            lines.append(f"URL: {result['url']}")
        if result.get("published"):
            lines.append(f"Published: {result['published']}")
        text = (result.get("text") or "").strip()
        if text:
            lines.append(text[:per_result])
        lines.append("")
    if data.get("fetched"):
        lines.append("Fetched page content:")
        for page in data["fetched"]:
            lines.append(f"URL: {page.get('url') or ''}")
            lines.append((page.get("text") or "").strip()[:2600])
            lines.append("")
    context = "\n".join(lines).strip()
    return context[:budget]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Keyless web search (Exa MCP)")
    parser.add_argument("query", nargs="*", help="search query")
    parser.add_argument("--count", type=int, default=5)
    parser.add_argument("--fetch", type=int, default=1, dest="fetch_count")
    parser.add_argument("--json", action="store_true", help="print structured JSON")
    args = parser.parse_args(argv)

    query = " ".join(args.query).strip()
    if not query:
        parser.error("a search query is required")
    try:
        data = lookup(query, count=args.count, fetch_count=args.fetch_count)
    except McpError as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    if args.json:
        data.pop("raw", None)
        print(json.dumps(data, indent=2))
    else:
        print(context_for(data))
        if data["sources"]:
            print("\nSources:")
            for source in data["sources"]:
                print(f"- {source['title']} — {source['url']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
