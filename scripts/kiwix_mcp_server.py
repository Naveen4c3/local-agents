#!/usr/bin/env python3
"""Read-only MCP bridge to the local Kiwix Wikipedia ZIM."""

import json
import sys

from wikipedia_lookup import lookup


SERVER_INFO = {"name": "kiwix-wikipedia", "version": "1.1.0"}
PROTOCOL_VERSION = "2024-11-05"


def tool_result(text, is_error=False):
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def call_tool(name, arguments):
    if name == "search_wikipedia":
        query = str(arguments.get("query", "")).strip()
        if not query:
            return tool_result("Provide a non-empty search query.", True)
        try:
            data = lookup(query)
            sections = []
            for item in data["results"]:
                images = "\n".join(
                    f"![{item['title']}]({url})" for url in item.get("images", [])
                )
                sections.append(
                    f"## {item['title']}\nSource: {item['url']}\n"
                    f"Cite as: [{item['title']}]({item['url']})\n\n{item['text']}"
                    + (f"\n\n{images}" if images else "")
                )
            return tool_result("\n\n---\n\n".join(sections))
        except Exception as exc:
            return tool_result(f"Kiwix lookup failed: {exc}", True)
    return tool_result(f"Unknown tool: {name}", True)


def handle(message):
    method = message.get("method")
    request_id = message.get("id")
    if method == "notifications/initialized" or method == "notifications/cancelled":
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
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "tools": [
                    {
                        "name": "search_wikipedia",
                        "description": "Search the user's local offline Wikipedia archive. Call this ONLY when the user message starts with /wiki.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {"query": {"type": "string", "description": "The topic or question to search for, taken from the text after /wiki."}},
                            "required": ["query"],
                        },
                    },
                ]
            },
        }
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
