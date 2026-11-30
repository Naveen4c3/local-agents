#!/usr/bin/env python3
"""MCP file tools with one explicit slash command per tool.

Every tool is named after the command that authorises it (/read -> read,
/write -> write, ...), and every description says that it must only be used
for that command. Relative paths resolve inside the workspace.
"""

import fnmatch
import json
import os
import shutil
import stat
import sys
import time

SERVER_INFO = {"name": "files", "version": "1.0.0"}
PROTOCOL_VERSION = "2024-11-05"
ROOT = os.path.expanduser(os.environ.get("AGENT_WORKSPACE", "~/AI-Workspace"))
MAX_READ = 100_000
MAX_FIND = 200


def tool_result(text, is_error=False):
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def resolve(path):
    path = os.path.expanduser(str(path or "").strip())
    if not path:
        raise ValueError("A path is required.")
    if not os.path.isabs(path):
        path = os.path.join(ROOT, path)
    return os.path.normpath(path)


def strip_fence(text):
    """Drop a surrounding Markdown code fence if the model added one."""
    body = text.strip("\n")
    # Small models sometimes send one long line with literal \n sequences.
    if "\n" not in body and "\\n" in body:
        body = body.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", "\t")
    if not body.lstrip().startswith("```"):
        return body
    lines = body.splitlines()
    if len(lines) < 2:
        return body
    if not lines[0].strip().startswith("```"):
        return body
    end = len(lines)
    while end > 1 and not lines[end - 1].strip():
        end -= 1
    if end > 1 and lines[end - 1].strip() == "```":
        lines = lines[1:end - 1]
    else:
        lines = lines[1:]
    return "\n".join(lines)


def do_read(args):
    path = resolve(args.get("path"))
    if not os.path.isfile(path):
        return tool_result(f"Not a file: {path}", True)
    if os.path.getsize(path) > MAX_READ:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return tool_result(handle.read(MAX_READ) + "\n[truncated]")
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return tool_result(handle.read())


def do_write(args):
    path = resolve(args.get("path"))
    content = strip_fence(str(args.get("content", "")))
    os.makedirs(os.path.dirname(path) or ROOT, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)
    lines = content.count("\n") + (1 if content else 0)
    return tool_result(f"Wrote {len(content)} characters ({lines} lines) to {path}")


def do_edit(args):
    path = resolve(args.get("path"))
    if not os.path.isfile(path):
        return tool_result(f"Not a file: {path}. Use /write to create it.", True)
    content = strip_fence(str(args.get("content", "")))
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        old = handle.read()
    if content == old:
        return tool_result(f"No change: {path} already has that content.")
    backup = path + ".bak"
    shutil.copy2(path, backup)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)
    return tool_result(
        f"Updated {path} ({len(old)} -> {len(content)} characters). Backup: {backup}"
    )


def do_ls(args):
    path = resolve(args.get("path") or ".")
    if not os.path.isdir(path):
        return tool_result(f"Not a directory: {path}", True)
    rows = []
    for name in sorted(os.listdir(path)):
        full = os.path.join(path, name)
        if os.path.isdir(full):
            rows.append(f"[DIR]  {name}/")
        else:
            rows.append(f"[FILE] {name} ({os.path.getsize(full)} bytes)")
    return tool_result(f"{path}\n" + ("\n".join(rows) or "(empty)"))


def do_find(args):
    base = resolve(args.get("path") or ".")
    pattern = str(args.get("pattern") or "*").strip() or "*"
    if not os.path.isdir(base):
        return tool_result(f"Not a directory: {base}", True)
    hits = []
    for current, dirs, names in os.walk(base):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in names:
            if fnmatch.fnmatch(name, pattern):
                hits.append(os.path.join(current, name))
                if len(hits) >= MAX_FIND:
                    break
        if len(hits) >= MAX_FIND:
            break
    return tool_result("\n".join(hits) if hits else f"No files match {pattern} in {base}")


def do_info(args):
    path = resolve(args.get("path"))
    if not os.path.exists(path):
        return tool_result(f"Does not exist: {path}", True)
    details = os.stat(path)
    kind = "directory" if stat.S_ISDIR(details.st_mode) else "file"
    return tool_result(
        f"path: {path}\ntype: {kind}\nsize: {details.st_size} bytes\n"
        f"modified: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(details.st_mtime))}\n"
        f"mode: {stat.filemode(details.st_mode)}"
    )


def do_mkdir(args):
    path = resolve(args.get("path"))
    os.makedirs(path, exist_ok=True)
    return tool_result(f"Directory ready: {path}")


TOOLS = [
    {
        "name": "read",
        "description": "SLASH COMMAND ONLY: call this tool only when the user message starts with /read. Reads and returns a file. Never call it for questions about a file.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "File path from the /read command."}},
            "required": ["path"],
        },
    },
    {
        "name": "write",
        "description": "SLASH COMMAND ONLY: call this tool only when the user message starts with /write. Saves content that YOU generate for the /write request. The user gives the file name in the request.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File name or path from the /write request."},
                "content": {"type": "string", "description": "The complete file content you generated."},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit",
        "description": "SLASH COMMAND ONLY: call this tool only when the user message starts with /edit. Replaces a whole file with the updated content you produce. Call read first, then edit. A .bak copy is kept.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path from the /edit command."},
                "content": {"type": "string", "description": "The complete updated file content."},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "ls",
        "description": "SLASH COMMAND ONLY: call this tool only when the user message starts with /ls. Lists a directory.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Directory path; use . when none is given."}},
            "required": ["path"],
        },
    },
    {
        "name": "find",
        "description": "SLASH COMMAND ONLY: call this tool only when the user message starts with /find. Finds files by glob pattern such as *.py.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Directory to search; use . when none is given."},
                "pattern": {"type": "string", "description": "Glob pattern from the /find command."},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "info",
        "description": "SLASH COMMAND ONLY: call this tool only when the user message starts with /info. Shows size, type and modification time of a path.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Path from the /info command."}},
            "required": ["path"],
        },
    },
    {
        "name": "mkdir",
        "description": "SLASH COMMAND ONLY: call this tool only when the user message starts with /mkdir. Creates a directory.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Directory path from the /mkdir command."}},
            "required": ["path"],
        },
    },
]

HANDLERS = {
    "read": do_read,
    "write": do_write,
    "edit": do_edit,
    "ls": do_ls,
    "find": do_find,
    "info": do_info,
    "mkdir": do_mkdir,
}


def call_tool(name, arguments):
    handler = HANDLERS.get(name)
    if not handler:
        return tool_result(f"Unknown tool: {name}", True)
    try:
        return handler(arguments or {})
    except Exception as exc:
        return tool_result(f"{name} failed: {exc}", True)


def handle(message):
    method = message.get("method")
    request_id = message.get("id")
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": message.get("params", {}).get("protocolVersion", PROTOCOL_VERSION),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = message.get("params", {})
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": call_tool(params.get("name", ""), params.get("arguments") or {}),
        }
    if request_id is not None:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
    return None


def main():
    for line in sys.stdin:
        message = {}
        try:
            message = json.loads(line)
            response = handle(message)
        except Exception as exc:
            request_id = message.get("id") if isinstance(message, dict) else None
            response = {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32603, "message": str(exc)},
            }
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
