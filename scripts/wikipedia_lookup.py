#!/usr/bin/env python3
"""Search the user's local Kiwix Wikipedia archive and return article excerpts."""

import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
from functools import lru_cache
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlencode
from urllib.request import urlopen

ARCHIVE = os.path.expanduser("~/Downloads/Wikipedia/wikipedia_en_all_maxi_2026-08.zim")
CONTENT = "wikipedia_en_all_maxi_2026-08"
BASE = "http://127.0.0.1:8181"
EXCERPT_CHARS = 12000
MAX_RESULTS = 2

# Sections that carry navigation rather than article content.
BOILERPLATE_SECTIONS = {
    "references", "external links", "see also", "further reading", "notes",
    "bibliography", "citations", "sources", "footnotes", "gallery", "media",
    "explanatory notes", "general references", "works cited",
}

# Pages that are usually not the article the user asked for.
LOW_VALUE_TITLES = (
    "list of",
    "bibliography",
    "timeline",
    "film",
    "public image",
    "awards and honours",
    "oath of office",
)

STOPWORDS = {
    "the", "a", "an", "of", "in", "on", "at", "to", "for", "and", "or", "is",
    "are", "was", "were", "be", "been", "being", "what", "who", "when",
    "where", "why", "how", "many", "much", "does", "do", "did", "can", "could",
    "would", "should", "tell", "me", "about", "give", "show", "explain",
    "there", "their", "its", "it", "this", "that", "these", "those", "page",
    "article", "wikipedia", "with", "has", "have", "had", "from", "by", "as",
    "which", "into", "than", "then", "also", "some", "any", "all", "more",
}

VOID_TAGS = {"img", "br", "hr", "meta", "link", "input", "source", "track", "wbr", "area", "base", "col", "embed", "param"}
SKIP_TAGS = {"script", "style", "nav", "noscript", "svg", "table", "sup", "button", "form", "select"}
# Infoboxes, sidebars and hatnotes contain metadata instead of article prose.
SKIP_CLASSES = (
    "navbox", "metadata", "infobox", "sidebar", "hatnote", "shortdescription",
    "ambox", "toc", "mw-editsection", "reference", "noprint", "vertical-navbox",
    "succession-box", "printfooter", "catlinks", "mw-jump-link",
)


class ArticleParser(HTMLParser):
    """Collect article prose and headings as (kind, text, anchor) blocks."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.images = []
        self.stack = []
        self.skip_depth = 0
        self.capture = False
        self.current = []
        self.current_kind = None
        self.current_id = ""

    def _flush(self):
        if self.current_kind:
            text = " ".join("".join(self.current).split())
            if text:
                self.blocks.append((self.current_kind, text, self.current_id))
        self.current = []
        self.current_kind = None
        self.current_id = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").lower()
        tokens = classes.split()
        skip = tag in SKIP_TAGS or any(
            token == name or token.startswith(name + "-")
            for token in tokens for name in SKIP_CLASSES
        )
        if tag not in VOID_TAGS:
            self.stack.append((tag, skip))
        if skip:
            self.skip_depth += 1
        if tag == "div" and ("mw-parser-output" in classes or "mw-content-ltr" in classes):
            self.capture = True
        if not self.capture or self.skip_depth:
            return
        if tag == "img":
            src = attrs.get("src") or attrs.get("data-src")
            if src and not src.startswith("data:"):
                self.images.append(src)
        elif tag in ("h2", "h3", "h4", "p", "li", "dd"):
            self._flush()
            self.current_kind = "li" if tag == "dd" else tag
            self.current_id = attrs.get("id") or ""
        elif tag == "span" and "mw-headline" in classes and self.current_kind:
            self.current_id = self.current_id or attrs.get("id") or ""

    def handle_endtag(self, tag):
        if self.capture and not self.skip_depth and tag == self.current_kind:
            self._flush()
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                for _, was_skip in self.stack[index:]:
                    if was_skip:
                        self.skip_depth = max(0, self.skip_depth - 1)
                del self.stack[index:]
                break

    def handle_data(self, data):
        if self.capture and not self.skip_depth and self.current_kind:
            self.current.append(data)


def fetch(url):
    with urlopen(url, timeout=60) as response:
        return response.read().decode("utf-8", "replace")


def ensure_server():
    try:
        fetch(BASE + "/")
        return
    except Exception:
        pass
    server = shutil.which("kiwix-serve")
    if not server:
        raise RuntimeError("kiwix-serve is not installed. Install the Kiwix tools package, then try again.")
    if not os.path.isfile(ARCHIVE):
        raise RuntimeError("Wikipedia ZIM archive not found at " + ARCHIVE)
    subprocess.Popen([server, "--address=127.0.0.1", "--port=8181", ARCHIVE], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(60):
        time.sleep(1)
        try:
            fetch(BASE + "/")
            return
        except Exception:
            pass
    raise RuntimeError("Could not start kiwix-serve on 127.0.0.1:8181")


def normalize(text):
    text = re.sub(r"\s+", " ", text or "").strip().lower()
    text = re.sub(r"\s*\([^)]*\)", "", text)
    return re.sub(r"[^\w\s]", "", text).strip()


def clean_query(query):
    """Strip question phrasing so the search sees the topic, not the question."""
    q = re.sub(r"\s+", " ", query or "").strip()
    q = re.sub(r"^(?:please\s+)?use\s+wikipedia\s+(?:and\s+)?", "", q, flags=re.I)
    q = re.sub(r"^(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:tell\s+me|show\s+me|give\s+me|explain|look\s+up|search\s+for)\s+", "", q, flags=re.I)
    q = re.sub(r"^(?:about|who\s+is|who\s+was|who\s+are|what\s+is|what\s+was|what\s+are|where\s+is|where\s+was)\s+", "", q, flags=re.I)
    q = re.sub(r"^the\s+", "", q, flags=re.I)
    q = q.strip(" ?!.,:;\"'")
    return q or " ".join((query or "").split())


def split_topic(text):
    """First line may be the topic; the rest is the question about it."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return "", ""
    if len(lines) == 1:
        return lines[0], ""
    first = lines[0]
    looks_like_title = (
        len(first.split()) <= 10
        and not first.endswith("?")
        and not re.match(
            r"^(?:how|what|who|when|where|why|list|name|give|tell|explain|describe|show)\b",
            first,
            re.I,
        )
    )
    if looks_like_title:
        return first, "\n".join(lines[1:])
    return " ".join(lines), ""


def topic_candidates(topic):
    """Plausible article titles hidden inside a natural-language request."""
    base = clean_query(topic)
    candidates = []

    def add(value):
        value = (value or "").strip(" ?!.,:;\"'")
        if len(value) > 1 and value.lower() not in {c.lower() for c in candidates}:
            candidates.append(value)

    add(base)
    for pattern in (
        r"\b(?:page|article|entry|topic|wikipedia\s+page)\s+(?:of|about|on|for)\s+(.+)$",
        r"\b(?:about|regarding)\s+(.+)$",
    ):
        match = re.search(pattern, base, re.I)
        if match:
            add(match.group(1))
    # "how many sections are there in X" / "what does X say about Y"
    match = re.match(
        r"^(?:how\s+(?:many|much|long|old)|what|who|when|where|why|which|list|name|give|tell|explain|describe|show)\b.+?\b(?:of|about|in|on|for)\b\s+(.+)$",
        base,
        re.I,
    )
    if match:
        add(match.group(1))
    words = base.split()
    for index in range(1, min(7, len(words))):
        add(" ".join(words[index:]))
    return candidates


def relevance(title, query):
    t = normalize(title)
    q = normalize(query)
    if not t or not q:
        return -1
    if t == q:
        score = 100
    elif t.startswith(q):
        score = 45
    elif t in q:
        score = 40
    elif q in t:
        score = 20
    elif set(q.split()) and set(q.split()) <= set(t.split()):
        score = 12
    else:
        score = 0
    # Namespace pages (Category:, Portal:, ...) are never the article itself.
    if re.match(r"^(category|portal|wikipedia|template|file|help|talk|draft|module|special):", t):
        score -= 200
    if "disambiguation" in t:
        score -= 80
    for word in LOW_VALUE_TITLES:
        if word in t and word not in q:
            score -= 25
    score -= max(0, len(t.split()) - len(q.split())) * 0.5
    return score


def meta_redirect(page):
    match = re.search(
        r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]*content=(["\'])(.*?)\1',
        page,
        re.I | re.S,
    )
    if not match:
        return None
    target = re.search(r"url\s*=\s*(.+)$", match.group(2), re.I)
    return target.group(1).strip().strip("'\"") if target else None


def direct_article(query):
    """Fetch the article whose title is exactly the query, following redirects."""
    slug = query.strip().replace(" ", "_")
    slug = slug[:1].upper() + slug[1:]
    url = f"{BASE}/content/{CONTENT}/A/{quote(slug, safe='(),:/-_')}"
    try:
        with urlopen(url, timeout=30) as response:
            page = response.read().decode("utf-8", "replace")
            final_url = response.geturl()
    except Exception:
        return None

    fragment = ""
    redirected = final_url.rstrip("/").lower() != url.rstrip("/").lower()
    for _ in range(3):
        target = meta_redirect(page)
        if not target:
            break
        redirected = True
        if "#" in target:
            target, fragment = target.split("#", 1)
        try:
            with urlopen(urljoin(final_url, target), timeout=30) as response:
                page = response.read().decode("utf-8", "replace")
                final_url = response.geturl()
        except Exception:
            return None

    match = re.search(r"<title>\s*(.*?)\s*</title>", page, re.S)
    title = html.unescape(" ".join(match.group(1).split())) if match else query
    if not redirected and normalize(title) != normalize(query):
        return None
    display = query.strip() if fragment else title
    source = final_url + (("#" + fragment) if fragment else "")
    return {"title": display, "url": source, "html": page, "fragment": fragment}


def search_links(query):
    search_url = BASE + "/search?" + urlencode({
        "content": CONTENT,
        "pattern": query,
        "format": "html",
        "pageLength": "6",
    })
    search_html = fetch(search_url)

    class Links(HTMLParser):
        def __init__(self):
            super().__init__()
            self.links = []
            self.in_link = False
            self.current = ""

        def handle_starttag(self, tag, attrs):
            if tag == "a":
                href = dict(attrs).get("href", "")
                if "/A/" in href or "/content/" in href:
                    self.in_link, self.current = True, href

        def handle_data(self, data):
            if self.in_link:
                self.current += "|" + data.strip()

        def handle_endtag(self, tag):
            if tag == "a" and self.in_link:
                self.links.append(self.current)
                self.in_link = False

    links = Links()
    links.feed(search_html)
    seen = set()
    results = []
    for link in links.links:
        href, _, title = link.partition("|")
        article_url = urljoin(BASE + "/", html.unescape(href))
        if not href or article_url in seen:
            continue
        seen.add(article_url)
        results.append({"title": " ".join(title.split()) or query, "url": article_url})
    return results


def render_blocks(blocks, limit=None):
    lines = []
    for kind, text, _anchor in blocks:
        if kind == "h2":
            lines.append("\n## " + text + "\n")
        elif kind == "h3":
            lines.append("\n### " + text + "\n")
        elif kind == "h4":
            lines.append("\n#### " + text + "\n")
        elif kind == "li":
            lines.append("- " + text)
        else:
            lines.append(text + "\n")
    body = "\n".join(lines).strip()
    return body[:limit] if limit else body


def split_sections(blocks):
    intro = []
    sections = []
    current = None
    for kind, text, anchor in blocks:
        if kind in ("h2", "h3", "h4"):
            current = {
                "level": int(kind[1]),
                "title": text,
                "anchor": anchor,
                "blocks": [],
            }
            sections.append(current)
        elif current is None:
            intro.append((kind, text, anchor))
        else:
            current["blocks"].append((kind, text, anchor))
    for section in sections:
        section["text"] = render_blocks(section.pop("blocks"), 2500)
    return intro, sections


def strip_tags(page):
    text = re.sub(r"(?is)<(script|style|nav|table)[^>]*>.*?</\1>", " ", page)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return " ".join(html.unescape(text).split())


def is_boilerplate(title):
    return normalize(title) in BOILERPLATE_SECTIONS


def build_result(item, excerpt_chars):
    try:
        page = item.get("html") or fetch(item["url"])
        parser = ArticleParser()
        parser.feed(page)
        blocks = parser.blocks

        fragment = item.get("fragment")
        if fragment and blocks:
            key = normalize(fragment.replace("_", " "))
            start = None
            for index, (kind, text, anchor) in enumerate(blocks):
                if kind in ("h2", "h3", "h4") and (
                    normalize(anchor) == key or normalize(text) == key
                ):
                    start = index
                    break
            if start is not None:
                end = len(blocks)
                for index in range(start + 1, len(blocks)):
                    if blocks[index][0] == "h2":
                        end = index
                        break
                blocks = blocks[start:end]

        text = render_blocks(blocks, excerpt_chars)
        if not text:
            text = strip_tags(page)[:excerpt_chars]
        if not text:
            return None
        intro, sections = split_sections(blocks)
        images = []
        for src in parser.images:
            image_url = urljoin(item["url"], html.unescape(src))
            if image_url not in images:
                images.append(image_url)
            if len(images) == 2:
                break
        return {
            "title": item["title"],
            "url": item["url"],
            "text": text,
            "intro": render_blocks(intro, 2000),
            "sections": sections,
            "images": images,
        }
    except Exception:
        return None


def lookup(query, excerpt_chars=EXCERPT_CHARS):
    ensure_server()
    topic, question = split_topic(query)
    candidates = topic_candidates(topic)

    # Prefer an exact title (e.g. "Narendra Modi", "Linux"). Kiwix's search
    # often buries or omits the main article behind related pages.
    for candidate in candidates:
        direct = direct_article(candidate)
        if direct:
            result = build_result(direct, excerpt_chars)
            if result:
                return {"results": [result], "topic": topic, "question": question}

    pool = []
    seen = set()
    for candidate in candidates[:2]:
        for item in search_links(candidate):
            if item["url"] in seen:
                continue
            seen.add(item["url"])
            pool.append(item)
    if not pool:
        raise RuntimeError("No matching Wikipedia articles found for: " + query)

    def score(item):
        return max(relevance(item["title"], candidate) for candidate in candidates)

    # Rank before fetching so only the best pages are downloaded.
    pool.sort(key=score, reverse=True)
    best_score = score(pool[0])
    # An exact title match is almost always the page the user means, so keep
    # the context focused on it instead of padding it with related pages.
    limit = 1 if best_score >= 60 else MAX_RESULTS
    selected = [item for item in pool if score(item) > -50][:limit]
    if not selected:
        selected = pool[:limit]

    results = []
    for item in selected:
        result = build_result(item, excerpt_chars)
        if result:
            results.append(result)
    if not results:
        raise RuntimeError("No matching Wikipedia articles found for: " + query)
    return {"results": results, "topic": topic, "question": question}


_lookup_uncached = lookup


@lru_cache(maxsize=16)
def lookup(query, excerpt_chars=EXCERPT_CHARS):
    """Cache repeat/follow-up lookups; the proxy process is long-lived."""
    return _lookup_uncached(query, excerpt_chars)


def context_for(result, question="", budget=5600):
    """Compose the excerpt the model reads: intro, outline, relevant sections."""
    parts = [f"## {result['title']}", f"Source: {result['url']}"]
    intro = result.get("intro") or ""
    if intro:
        parts.append("### Introduction\n" + intro[:1500])

    sections = [s for s in result.get("sections", []) if not is_boilerplate(s["title"])]
    words = set(re.findall(r"[a-z0-9]+", (question or "").lower())) - STOPWORDS
    scored = []
    for section in sections:
        heading = set(re.findall(r"[a-z0-9]+", section["title"].lower()))
        body = set(re.findall(r"[a-z0-9]+", (section.get("text") or "").lower()))
        score = 3 * len(words & heading) + len(words & body)
        if score:
            scored.append((score, section))
    scored.sort(key=lambda pair: pair[0], reverse=True)

    chosen = [section for _, section in scored[:2]]
    if not chosen:
        chosen = sections[:2]
    for section in chosen:
        body = (section.get("text") or "").strip()
        if body:
            parts.append(f"### {'#' * (section['level'] - 2)} {section['title']}\n{body}")

    # Keep the outline last: it can be long, and a tight budget should drop
    # headings before it drops the section text that actually answers the query.
    if sections:
        outline = []
        for section in sections:
            indent = "  " * max(0, section["level"] - 2)
            outline.append(f"{indent}- {section['title']}")
        parts.append(
            f"### Article sections ({len(sections)} headings)\n" + "\n".join(outline)
        )

    context = "\n\n".join(parts)
    return context[:budget]


def main(query):
    print(json.dumps(lookup(query), ensure_ascii=False))


if __name__ == "__main__":
    try:
        main(" ".join(sys.argv[1:]).strip())
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        sys.exit(1)
