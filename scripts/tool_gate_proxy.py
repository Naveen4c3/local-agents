#!/usr/bin/env python3
"""Ollama proxy that only exposes tools for explicit slash commands.

Normal chat never sees MCP tool definitions, so the model cannot call a file
tool by accident. Jan's own `web_search` / `web_fetch` tools are the exception:
they stay available in normal chat so the desktop agent can look things up.

A message starting with /wiki, /web, /read, /write, /edit, /ls, /find, /info
or /mkdir is handled by the proxy itself. /web uses the keyless Exa MCP
endpoint, so it works the same in Jan and in `ai chat`.
"""

import json
import re
import sys
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LISTEN = ("127.0.0.1", 11435)
UPSTREAM = ("127.0.0.1", 11434)

# command -> tools, in the order the model must use them
COMMANDS = {
    "wiki": ("search_wikipedia",),
    "web": (),
    "read": ("read",),
    "write": ("write",),
    "edit": ("read", "edit"),
    "ls": ("ls",),
    "find": ("find",),
    "info": ("info",),
    "mkdir": ("mkdir",),
}

# Jan's built-in tools. These stay available during normal chat so the
# desktop agent can actually use the web search it advertises. Everything
# else (MCP file tools, RAG, etc.) remains slash-command only.
WEB_TOOLS = {"web_search", "web_fetch"}

HOP_HEADERS = {
    "host", "content-length", "transfer-encoding", "connection",
    "keep-alive", "accept-encoding", "upgrade", "proxy-connection",
}

FILE_PATTERN = re.compile(r"[`'\"]?([\w./-]+\.[A-Za-z0-9]{1,5})[`'\"]?")


def message_text(message):
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            part.get("text", "") for part in content
            if isinstance(part, dict) and part.get("type") in ("text", "input_text")
        )
    return ""


def last_user_index(messages):
    for index in range(len(messages) - 1, -1, -1):
        if messages[index].get("role") == "user":
            return index
    return -1


def parse_command(text):
    """Split '/edit file.py\\ninstruction' into its parts."""
    raw = (text or "").lstrip()
    if not raw.startswith("/"):
        return None
    head = raw.split(None, 1)
    if not head:
        return None
    command = head[0][1:].lower()
    if command == "search":
        command = "web"
    if command not in COMMANDS:
        return None
    rest = head[1] if len(head) > 1 else ""
    info = {"command": command, "rest": rest}
    if command in ("read", "info", "mkdir"):
        info["path"] = rest.strip()
    elif command == "ls":
        info["path"] = rest.strip().splitlines()[0].strip() if rest.strip() else "."
    elif command == "find":
        info["pattern"] = rest.strip().split()[0] if rest.strip() else "*"
    elif command == "edit":
        lines = rest.splitlines()
        info["path"] = lines[0].strip() if lines else ""
        info["instruction"] = "\n".join(lines[1:]).strip() or "Apply the requested change."
    elif command == "write":
        info["request"] = rest.strip()
        candidates = FILE_PATTERN.findall(rest)
        code_ext = {
            "py", "sh", "js", "ts", "rs", "go", "c", "h", "cpp", "java",
            "rb", "lua", "qml", "html", "css", "json", "yaml", "yml",
            "toml", "md",
        }
        preferred = next(
            (name for name in candidates
             if name.rsplit(".", 1)[-1].lower() in code_ext),
            "",
        )
        info["filename"] = preferred or (candidates[-1] if candidates else "")
        if not info["filename"]:
            special = re.search(
                r"\b(Makefile|Dockerfile|README|LICENSE|PKGBUILD)\b", rest
            )
            info["filename"] = special.group(1) if special else ""
    elif command == "wiki":
        lines = [line.strip() for line in rest.splitlines() if line.strip()]
        if len(lines) > 1 and not lines[0].endswith("?"):
            info["topic"] = lines[0]
            info["question"] = "\n".join(lines[1:]).strip()
        else:
            info["topic"] = rest.strip()
            info["question"] = ""
        info["query"] = rest.strip()
    elif command == "web":
        lines = [line.strip() for line in rest.splitlines() if line.strip()]
        info["query"] = "\n".join(lines)
    return info


def rounds_after(messages, index):
    return sum(
        1 for message in messages[index + 1:]
        if message.get("role") == "assistant" and message.get("tool_calls")
    )


def last_tool_content(messages):
    for message in reversed(messages):
        if message.get("role") == "tool":
            content = message.get("content")
            if isinstance(content, str):
                return content
    return ""


def workspace_path(path):
    import os
    path = os.path.expanduser(str(path or "").strip())
    root = os.path.expanduser(os.environ.get("AGENT_WORKSPACE", "~/AI-Workspace"))
    if path and not os.path.isabs(path):
        path = os.path.join(root, path)
    return os.path.normpath(path) if path else root


def extract_code(text):
    """Return the first fenced block, or the whole text when unfenced."""
    raw = (text or "").strip()
    marker = raw.find("```")
    if marker >= 0:
        after = raw.find("\n", marker)
        if after >= 0:
            end = raw.find("```", after)
            if end >= 0:
                return raw[after + 1:end].strip("\n")
    return raw


def drop_echoed_header(code, *junk):
    """Remove a leading line where the model echoed the file name or path."""
    lines = code.splitlines()
    while lines:
        first = lines[0].strip().strip("`")
        if not first:
            lines.pop(0)
            continue
        if first in junk or first.lower().startswith(("file:", "file name:", "current content", "requested change")):
            lines.pop(0)
            continue
        break
    return "\n".join(lines).strip("\n")


def language_of(name):
    import os
    ext = os.path.splitext(name)[1].lstrip(".").lower()
    return {
        "py": "python", "js": "javascript", "ts": "typescript", "sh": "bash",
        "rs": "rust", "go": "go", "c": "c", "h": "c", "cpp": "cpp",
        "json": "json", "yaml": "yaml", "yml": "yaml", "html": "html",
        "css": "css", "md": "markdown",
    }.get(ext, ext)


def ask_model(system, user, model, temperature=0.2, max_tokens=None):
    payload = {
        "model": model,
        "stream": False,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    if max_tokens:
        payload["max_tokens"] = max_tokens
    connection = HTTPConnection(*UPSTREAM, timeout=900)
    try:
        connection.request(
            "POST", "/v1/chat/completions",
            body=json.dumps(payload),
            headers={"Content-Type": "application/json", "Accept-Encoding": "identity"},
        )
        data = json.loads(connection.getresponse().read().decode())
    finally:
        connection.close()
    return (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""


def file_action(command, info):
    """Run /read, /ls, /find, /info and /mkdir deterministically."""
    import fnmatch
    import os
    import stat
    import time

    path = workspace_path(info.get("path") or ".")
    if command == "read":
        if not os.path.isfile(path):
            return f"Not a file: `{path}`"
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return f"{path}\n\n" + handle.read(100000)
    if command == "ls":
        if not os.path.isdir(path):
            return f"Not a directory: `{path}`"
        rows = []
        for name in sorted(os.listdir(path)):
            full = os.path.join(path, name)
            if os.path.isdir(full):
                rows.append(f"[DIR] {name}/")
            else:
                rows.append(f"[FILE] {name} ({os.path.getsize(full)} bytes)")
        return f"{path}\n" + ("\n".join(rows) or "(empty)")
    if command == "find":
        pattern = info.get("pattern") or "*"
        if not os.path.isdir(path):
            return f"Not a directory: `{path}`"
        hits = []
        for current, dirs, names in os.walk(path):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in names:
                if fnmatch.fnmatch(name, pattern):
                    hits.append(os.path.join(current, name))
                    if len(hits) >= 200:
                        break
            if len(hits) >= 200:
                break
        return "\n".join(hits) if hits else f"No files match {pattern} in {path}"
    if command == "info":
        if not os.path.exists(path):
            return f"Does not exist: `{path}`"
        details = os.stat(path)
        kind = "directory" if stat.S_ISDIR(details.st_mode) else "file"
        return (
            f"path: {path}\ntype: {kind}\nsize: {details.st_size} bytes\n"
            f"modified: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(details.st_mtime))}\n"
            f"mode: {stat.filemode(details.st_mode)}"
        )
    os.makedirs(path, exist_ok=True)
    return f"Directory ready: `{path}`"


WIKI_STRUCTURE_WORDS = re.compile(
    r"\b(?:section|sections|subtopic|subtopics|sub-section|subsections|"
    r"subsection|subsections|heading|headings|outline|table\s+of\s+contents|"
    r"contents|structure|organized|organised|divided)\b",
    re.I,
)


def wiki_structure_question(text):
    return bool(WIKI_STRUCTURE_WORDS.search(text or ""))


def wiki_answer(info, model):
    """Search the offline archive here, then let the model summarise it."""
    import wikipedia_lookup

    topic = (info.get("topic") or info.get("query") or "").strip()
    question = (info.get("question") or "").strip()
    if not topic:
        return "Give me a topic after /wiki, for example `/wiki linux`."
    try:
        data = wikipedia_lookup.lookup(topic)
    except Exception as exc:
        return f"Wikipedia lookup failed: {exc}"
    results = data.get("results") or []
    if not results:
        return "No matching Wikipedia article was found."
    result = results[0]
    asked = question or topic
    context = wikipedia_lookup.context_for(result, asked)
    answer = ask_model(
        "You answer questions using the offline Wikipedia excerpts in the user "
        "message. Write a useful, detailed Markdown answer: start with a direct "
        "one or two sentence answer, then add the important details, names, "
        "dates, numbers and examples found in the excerpts. Use short "
        "paragraphs and bullet points when listing things. Do not invent facts "
        "that are not in the excerpts; if something is missing, say so briefly.",
        f"Question: {asked}\n\n{context}",
        model,
        temperature=0.3,
        max_tokens=900,
    )

    sections = [
        section for section in result.get("sections", [])
        if not wikipedia_lookup.is_boilerplate(section["title"])
    ]
    asks_outline = bool(
        wiki_structure_question(asked)
        or (
            re.search(r"how\s+many", asked, re.I)
            and re.search(r"\b(?:page|article|topic)\b", asked, re.I)
        )
    )
    if sections and asks_outline:
        bullets = []
        for section in sections:
            indent = "  " * max(0, section["level"] - 2)
            bullets.append(f"{indent}- {section['title']}")
        answer = (
            answer.rstrip()
            + f"\n\n**Sections in the article ({len(sections)}):**\n"
            + "\n".join(bullets)
        )

    cleaned = re.sub(r"(?i)\bsource:\s*\S+", "", answer).strip()
    cleaned = re.sub(r"(?i)^(?:answer|response)\s*:\s*", "", cleaned).strip()
    return (cleaned or context) + "\n\nSource: " + result["url"]


def web_answer(info, model):
    """Search the live web (keyless Exa MCP), then let the model summarise it."""
    import time
    import web_search

    query = (info.get("query") or "").strip()
    if not query:
        return USAGE["web"]
    try:
        data = web_search.lookup(query, count=5, fetch_count=1)
    except Exception as exc:
        return f"Web search failed: {exc}"
    if not data.get("results"):
        return f"No web results found for: {query}"

    context = web_search.context_for(data)
    today = time.strftime("%Y-%m-%d")
    answer = ask_model(
        "You answer questions using live web search results included in the "
        f"user message. Today is {today}. Write a useful Markdown answer: give "
        "a direct answer first, then the important details, names, dates and "
        "numbers found in the results. Use only facts from those results; if "
        "something is missing, say so briefly. Cite sources inline as "
        "[short title](URL) right after the claims they support. Never invent "
        "a URL.",
        f"Question: {query}\n\n{context}",
        model,
        temperature=0.3,
        max_tokens=900,
    )

    sources = data.get("sources") or []
    if sources:
        answer = answer.rstrip() + "\n\nSources:\n" + "\n".join(
            f"- [{source['title']}]({source['url']})" for source in sources[:6]
        )
    return answer.strip()


USAGE = {
    "wiki": "Usage: `/wiki TOPIC` — for example `/wiki linux`.",
    "web": "Usage: `/web QUERY` — for example `/web latest fedora release`.",
    "read": "Usage: `/read PATH` — for example `/read python.py`.",
    "info": "Usage: `/info PATH` — for example `/info python.py`.",
    "mkdir": "Usage: `/mkdir PATH` — for example `/mkdir projects/demo`.",
    "write": "Usage: `/write REQUEST` — for example `/write a script backup.sh that tars Documents`.",
    "edit": (
        "Usage: `/edit PATH` with the change on the following lines, e.g.\n"
        "```\n/edit python.py\nAdd comments explaining every step.\n```"
    ),
}


def run_internal(info, model):
    """Every slash command is carried out here, without model tool calls."""
    import os
    import shutil

    command = info["command"]
    if command in ("read", "info", "mkdir", "edit") and not info.get("path"):
        return USAGE[command]
    if command == "write" and not info.get("request"):
        return USAGE["write"]
    if command == "wiki":
        return wiki_answer(info, model)
    if command == "web":
        return web_answer(info, model)
    if command in ("read", "ls", "find", "info", "mkdir"):
        return file_action(command, info)

    if command == "write":
        name = info["filename"] or "untitled.txt"
        generated = ask_model(
            "You generate file contents. Output ONLY the complete file content "
            "inside one fenced code block. Do not ask questions or explain.",
            f"File name: {name}\nRequest: {info['request']}",
            model,
        )
        code = drop_echoed_header(extract_code(generated), name)
        if not code.strip():
            return "I could not generate content for that request."
        path = workspace_path(name)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(code + "\n")
        lang = language_of(name)
        fence = f"```{lang}" if lang else "```"
        lines = code.count("\n") + 1
        return f"{fence}\n{code}\n```\n\nSaved to `{path}` ({lines} lines)."

    path = workspace_path(info["path"])
    if not os.path.isfile(path):
        return f"File not found: `{path}`. Use /write to create it."
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        current = handle.read()[:20000]
    generated = ask_model(
        "You rewrite files. Apply the requested change to the file and output "
        "ONLY the complete updated file inside one fenced code block. The "
        "change must be visible in the output. Keep every other line. Do not "
        "explain.",
        f"File: {path}\n\nCurrent content:\n```\n{current}\n```\n\n"
        f"Requested change: {info['instruction']}",
        model,
        temperature=0.2,
    )
    code = drop_echoed_header(extract_code(generated), path)
    if not code.strip():
        return "I could not generate the updated file, so nothing was changed."
    shutil.copy2(path, path + ".bak")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(code + "\n")
    lang = language_of(path)
    fence = f"```{lang}" if lang else "```"
    return (
        f"{fence}\n{code}\n```\n\nUpdated `{path}` "
        f"({len(current.splitlines())} -> {len(code.splitlines())} lines). "
        f"Backup: `{path}.bak`."
    )


def directive_for(info, round_number, messages=()):
    """Instruction injected into the system prompt for this step."""
    command = info["command"]
    if command == "wiki":
        if round_number == 0:
            return (
                "Active command /wiki. Call search_wikipedia once with "
                f"query={info['query']!r}. Do not answer from memory yet."
            )
        return (
            "The Wikipedia tool already ran. Answer using only the excerpts "
            "above and finish with one line `Source: <URL>` copied from the "
            "Source line of those excerpts."
        )
    if command == "read":
        return f"Active command /read. Call read with path={info['path']!r}."
    if command == "info":
        return f"Active command /info. Call info with path={info['path']!r}."
    if command == "mkdir":
        return f"Active command /mkdir. Call mkdir with path={info['path']!r}."
    if command == "ls":
        return f"Active command /ls. Call ls with path={info['path']!r}."
    if command == "find":
        return (
            "Active command /find. Call find with "
            f"pattern={info['pattern']!r} and path='.'."
        )
    if command == "write":
        name = info["filename"] or "(choose a sensible name)"
        return (
            "Active command /write. You write the file content yourself. "
            f"Call write with path={name!r} and content set to the complete "
            f"file for this request: {info['request']!r}"
        )
    if command == "edit":
        if round_number == 0:
            return (
                f"Active command /edit on {info['path']!r}. First call read "
                f"with path={info['path']!r} so you can see the current file."
            )
        if round_number == 1:
            current = last_tool_content(messages)[:6000]
            return (
                f"Now call edit with path={info['path']!r}. content must be the "
                "COMPLETE updated file: take the current file content below, "
                f"apply this change: {info['instruction']!r}, and keep all other "
                "lines. Never put the change instruction itself into content.\n\n"
                f"Current file content:\n{current}"
            )
        return "The edit is complete. Briefly confirm what changed."
    return None


def rewrite_user(info):
    """Edit needs its path separated from the instruction; keep the rest raw."""
    if info["command"] == "edit":
        return f"File: {info['path']}\nRequested change: {info['instruction']}"
    return None


def add_directive(body, directive):
    if not directive:
        return
    messages = body.get("messages") or []
    for message in messages:
        if message.get("role") == "system":
            content = message.get("content")
            if isinstance(content, str):
                message["content"] = content.rstrip() + "\n\n" + directive
            elif isinstance(content, list):
                content.append({"type": "text", "text": directive})
            else:
                message["content"] = directive
            return
    messages.insert(0, {"role": "system", "content": directive})
    body["messages"] = messages


def filter_payload(raw):
    try:
        body = json.loads(raw)
    except Exception:
        return raw, None, ()
    if not isinstance(body, dict):
        return raw, None, ()
    messages = body.get("messages") or []
    index = last_user_index(messages)
    info = parse_command(message_text(messages[index])) if index >= 0 else None
    allowed = ()
    if info:
        steps = COMMANDS[info["command"]]
        round_number = rounds_after(messages, index)
        if round_number < len(steps):
            allowed = (steps[round_number],)
        add_directive(body, directive_for(info, round_number, messages))
        rewritten = rewrite_user(info)
        if rewritten:
            messages[index]["content"] = rewritten
    system_text = " ".join(
        message_text(message) for message in messages
        if message.get("role") == "system"
    ).lower()
    title_request = "title" in system_text

    tools = body.get("tools") or []
    if isinstance(tools, list):
        if info:
            kept = [
                tool for tool in tools
                if isinstance(tool, dict)
                and tool.get("function", {}).get("name") in allowed
            ]
        elif title_request:
            kept = []  # never let title generation trigger a web call
        else:
            kept = [
                tool for tool in tools
                if isinstance(tool, dict)
                and tool.get("function", {}).get("name") in WEB_TOOLS
            ]
        if not kept:
            body.pop("tools", None)
            body.pop("tool_choice", None)
        else:
            body["tools"] = kept
            body["tool_choice"] = "required" if info else "auto"
    return json.dumps(body).encode(), (info or {}).get("command"), allowed


class Proxy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        return

    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def _send(self, status, headers, payload):
        self.send_response(status)
        for key, value in headers:
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _respond_text(self, text, model, stream):
        import time

        created = int(time.time())
        if not stream:
            payload = {
                "id": "chatcmpl-gate",
                "object": "chat.completion",
                "created": created,
                "model": model,
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": text},
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            }
            self._send(200, [("Content-Type", "application/json")], json.dumps(payload).encode())
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        def frame(payload):
            data = ("data: " + json.dumps(payload) + "\n\n").encode()
            self.wfile.write(f"{len(data):X}\r\n".encode() + data + b"\r\n")
            self.wfile.flush()

        base = {
            "id": "chatcmpl-gate",
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
        }
        frame({**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}]})
        frame({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
        done = b"data: [DONE]\n\n"
        self.wfile.write(f"{len(done):X}\r\n".encode() + done + b"\r\n")
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()

    def _forward(self):
        raw = self._read_body()
        command = None
        allowed = ()
        if self.command == "POST" and self.path.startswith("/v1/chat/completions"):
            try:
                parsed = json.loads(raw)
            except Exception:
                parsed = None
            if isinstance(parsed, dict):
                messages = parsed.get("messages") or []
                index = last_user_index(messages)
                info = parse_command(message_text(messages[index])) if index >= 0 else None
                system_text = " ".join(
                    message_text(message) for message in messages
                    if message.get("role") == "system"
                ).lower()
                if (
                    info
                    and "title" not in system_text
                    and rounds_after(messages, index) == 0
                ):
                    model = parsed.get("model", "")
                    sys.stderr.write(f"tool-gate /{info['command']} handled internally\n")
                    sys.stderr.flush()
                    self._respond_text(run_internal(info, model), model, bool(parsed.get("stream")))
                    return
            raw, command, allowed = filter_payload(raw)
        headers = {
            key: value for key, value in self.headers.items()
            if key.lower() not in HOP_HEADERS
        }
        headers["Content-Length"] = str(len(raw))
        headers["Accept-Encoding"] = "identity"
        connection = HTTPConnection(*UPSTREAM, timeout=900)
        try:
            connection.request(self.command, self.path, body=raw or None, headers=headers)
            response = connection.getresponse()
        except Exception as exc:
            payload = json.dumps({"error": {"message": f"tool gate: upstream unavailable: {exc}"}}).encode()
            self._send(502, [("Content-Type", "application/json")], payload)
            return

        if command:
            sys.stderr.write(
                f"tool-gate /{command} -> {list(allowed) or 'no tools'}\n"
            )
            sys.stderr.flush()

        self.send_response(response.status)
        for key, value in response.getheaders():
            if key.lower() in HOP_HEADERS:
                continue
            self.send_header(key, value)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        try:
            while True:
                chunk = response.read(2048)
                if not chunk:
                    break
                self.wfile.write(f"{len(chunk):X}\r\n".encode() + chunk + b"\r\n")
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            connection.close()

    do_GET = _forward
    do_POST = _forward
    do_PUT = _forward
    do_DELETE = _forward
    do_HEAD = _forward

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,PUT,DELETE,OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()


def main():
    server = ThreadingHTTPServer(LISTEN, Proxy)
    server.daemon_threads = True
    sys.stderr.write(f"tool-gate listening on {LISTEN[0]}:{LISTEN[1]} -> {UPSTREAM[0]}:{UPSTREAM[1]}\n")
    sys.stderr.flush()
    server.serve_forever()


if __name__ == "__main__":
    main()
