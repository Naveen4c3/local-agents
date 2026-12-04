#!/usr/bin/env python3
"""Build the Codebase Knowledge Graph (CKG) for the local-ai project.

Outputs:
    knowledge-graph/graph.json     machine-readable nodes + edges
    knowledge-graph/viewer.html    self-contained interactive viewer

The Python/bash structure is extracted with the AST / regexes; semantic
cross-file edges (who calls whom, what configures what, what talks to which
service) are curated below so the graph stays accurate instead of guessing.

Run from anywhere:
    python3 knowledge-graph/build_graph.py
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = Path(__file__).resolve().parent
SCRIPTS = ROOT / "scripts"

# ---------------------------------------------------------------------------
# node helpers
# ---------------------------------------------------------------------------

NODES: dict[str, dict] = {}
EDGES: list[dict] = []
_EDGE_KEYS: set[tuple[str, str, str]] = set()
FUNCTION_INDEX: dict[tuple[str, str], str] = {}
CLASS_INDEX: dict[tuple[str, str], str] = {}


def add_node(node_id: str, label: str, kind: str, layer: str, **extra) -> str:
    if node_id in NODES:
        NODES[node_id].update({k: v for k, v in extra.items() if v is not None})
        return node_id
    node = {"id": node_id, "label": label, "kind": kind, "layer": layer}
    node.update({k: v for k, v in extra.items() if v is not None})
    NODES[node_id] = node
    return node_id


def add_edge(source: str, target: str, kind: str, label: str = "", evidence: str = "") -> None:
    key = (source, target, kind)
    if key in _EDGE_KEYS:
        return
    _EDGE_KEYS.add(key)
    edge = {"source": source, "target": target, "kind": kind}
    if label:
        edge["label"] = label
    if evidence:
        edge["evidence"] = evidence
    EDGES.append(edge)


def F(stem: str, name: str) -> str:
    return f"fn:{stem}.{name}"


def M(stem: str, cls: str, name: str) -> str:
    return f"fn:{stem}.{cls}.{name}"


def C(stem: str, name: str) -> str:
    return f"const:{stem}.{name}"


def FILE(path: str) -> str:
    return f"file:{path}"


def FEAT(name: str) -> str:
    return f"feat:{name}"


# ---------------------------------------------------------------------------
# curated descriptions
# ---------------------------------------------------------------------------

FILE_DESCRIPTIONS = {
    "scripts/tool_gate_proxy.py": (
        "The single OpenAI-compatible chokepoint on :11435. Intercepts slash commands "
        "on the first round, otherwise strips tool definitions and proxies to Ollama."
    ),
    "scripts/wikipedia_lookup.py": (
        "Kiwix HTTP client, HTML article parser, title relevance ranker and budgeted "
        "context builder for offline Wikipedia."
    ),
    "scripts/web_search.py": (
        "Minimal MCP Streamable-HTTP client for Exa's keyless web_search_exa and "
        "web_fetch_exa tools."
    ),
    "scripts/file_mcp_server.py": (
        "Dormant stdio MCP server exposing seven workspace file tools. Slash commands "
        "are handled by the proxy instead; this mirrors that logic for other clients."
    ),
    "scripts/kiwix_mcp_server.py": (
        "Dormant stdio MCP server exposing one tool, search_wikipedia, backed by "
        "wikipedia_lookup.lookup."
    ),
    "scripts/ai-switch.sh": (
        "On-demand stack controller behind the `ai` command: starts/stops Ollama, the "
        "proxy and kiwix-serve, preloads models, and sends one-shot/chat requests."
    ),
    "scripts/show-installed-ollama-models.sh": (
        "Prints installed Ollama model names as a JSON array for the Quickshell model list."
    ),
    "systemd/ollama-tool-gate.service": (
        "User unit that runs the proxy, ordered after ollama.service with Restart=always."
    ),
    "jan-config/settings.json": (
        "Snapshot of Jan's live settings: Ollama provider points at :11435, Exa web "
        "search is enabled, and files/kiwix servers are approved."
    ),
    "jan-config/mcp_config.json": (
        "Snapshot of Jan's MCP registrations. The project's files and kiwix-wikipedia "
        "servers are present but active:false in this snapshot."
    ),
    "jan-config/jan-assistant.json": (
        "Model-facing instructions for the 'agent' assistant: slash-command list, "
        "web_search/web_fetch guidance and citation rules."
    ),
    "jan-config/lfm2-tools-assistant.json": (
        "Model-facing instructions for the LFM2.5 Tools assistant (smaller, tool-oriented)."
    ),
    "guide.md": "The operational manual: architecture, commands, config, tests, troubleshooting.",
    "ARCHITECTURE.md": "Short Mermaid sketch of the user → Jan → proxy → sources flow.",
}

FUNCTION_DESCRIPTIONS = {
    # tool_gate_proxy
    "tool_gate_proxy.parse_command": "Splits `/cmd args` into an info dict; aliases /search to /web.",
    "tool_gate_proxy.filter_payload": (
        "Rewrites the request's tools: keeps only the allowed slash-command tool, or "
        "web_search/web_fetch for live-info chat, or nothing."
    ),
    "tool_gate_proxy.run_internal": (
        "Deterministic dispatcher for file, write and edit commands; uses ask_model for "
        "generated content."
    ),
    "tool_gate_proxy.file_action": "Implements /read, /ls, /find, /info and /mkdir directly on the workspace.",
    "tool_gate_proxy.wiki_answer": "lookup → context_for → stream_model → Source line and optional outline.",
    "tool_gate_proxy.web_answer": "web_search.lookup → context_for → stream_model → Sources list.",
    "tool_gate_proxy.stream_model": "Streams Ollama /api/chat tokens through the emit() callback.",
    "tool_gate_proxy.ask_model": "Non-streaming Ollama /v1/chat/completions call used for file generation.",
    "tool_gate_proxy.warm_model": "Background /api/generate call that preloads the model while a lookup runs.",
    "tool_gate_proxy.workspace_path": "Resolves relative paths under AGENT_WORKSPACE (default ~/AI-Workspace).",
    "tool_gate_proxy.directive_for": "Builds the system-prompt directive for each tool round of the fallback path.",
    "tool_gate_proxy.rewrite_user": "Rewrites /edit input so path and instruction are separated for the model.",
    "tool_gate_proxy.add_directive": "Appends a directive to the system message, creating one if absent.",
    "tool_gate_proxy.run_command": "Routes /wiki and /web to streaming handlers; buffers everything else.",
    "tool_gate_proxy.wiki_structure_question": "Detects outline/section/count questions so the real outline is appended.",
    "tool_gate_proxy.extract_code": "Pulls the first fenced block out of a model reply.",
    "tool_gate_proxy.drop_echoed_header": "Removes a leading filename/header line the model echoed.",
    "tool_gate_proxy.language_of": "Maps a file extension to a Markdown fence language.",
    "tool_gate_proxy.Proxy._forward": (
        "Reads the body, handles a first-round slash command internally, otherwise "
        "filters tools and streams the upstream Ollama response."
    ),
    "tool_gate_proxy.Proxy._stream_command": "Wraps a slash-command answer in OpenAI SSE chunks.",
    "tool_gate_proxy.Proxy._respond_text": "Returns a complete non-streaming OpenAI chat-completion object.",
    # wikipedia_lookup
    "wikipedia_lookup.ensure_server": "Probes :8181 and starts kiwix-serve with the ZIM archive if needed.",
    "wikipedia_lookup.split_topic": "Splits two-line input into an article topic and a question about it.",
    "wikipedia_lookup.topic_candidates": "Generates plausible article titles from natural-language phrasing.",
    "wikipedia_lookup.direct_article": "Exact-title fetch that follows HTTP and meta-refresh redirects, keeping #fragment.",
    "wikipedia_lookup.search_links": "Kiwix HTML-search fallback that collects article links.",
    "wikipedia_lookup.relevance": "Scores title matches and penalises namespaces, disambiguation and low-value pages.",
    "wikipedia_lookup.build_result": "Parses HTML into markdown text, intro, sections and images.",
    "wikipedia_lookup.context_for": "Composes intro + best-matching sections + outline within a character budget.",
    "wikipedia_lookup.lookup": "Cached orchestration: ensure server → candidates → direct fetch → search → rank → build.",
    "wikipedia_lookup.is_boilerplate": "True for navigation-only sections (references, see also, ...).",
    "wikipedia_lookup.render_blocks": "Renders parser blocks as Markdown with heading levels.",
    "wikipedia_lookup.split_sections": "Groups blocks into intro and heading-delimited sections.",
    "wikipedia_lookup.strip_tags": "Fallback plain-text extraction for unusual pages.",
    "wikipedia_lookup.ArticleParser": "HTML parser that collects prose, headings, anchors and images.",
    # web_search
    "web_search.McpSession._post": "JSON-RPC POST with keep-alive, session id, retry and SSE/JSON decoding.",
    "web_search.McpSession.initialize": "MCP initialize + notifications/initialized handshake.",
    "web_search.McpSession.call": "Calls an MCP tool and returns its text content.",
    "web_search._call": "Reuses one initialised Exa MCP session; resets it once on failure.",
    "web_search.search": "Calls web_search_exa and parses result blocks.",
    "web_search.fetch": "Calls web_fetch_exa and parses page blocks.",
    "web_search.lookup": "search (+ optional fetch) then builds a deduplicated sources list.",
    "web_search.context_for": "Builds a budgeted Markdown context of results and fetched pages.",
    "web_search._split_results": "Parses Exa's Title/URL/Published/Highlights text blocks.",
    "web_search._sources": "Deduplicates result and fetched-page URLs into sources.",
    # file_mcp_server
    "file_mcp_server.resolve": "Resolves relative paths under AGENT_WORKSPACE.",
    "file_mcp_server.strip_fence": "Removes a model-added code fence and normalises literal \\n escapes.",
    "file_mcp_server.do_edit": "Copies the old file to .bak, then writes the complete new content.",
    "file_mcp_server.do_write": "Writes generated content, creating parent directories.",
    "file_mcp_server.call_tool": "Dispatches an MCP tool name to its HANDLERS entry, wrapping errors.",
    "file_mcp_server.handle": "JSON-RPC initialize/ping/tools.list/tools.call dispatcher.",
    # kiwix_mcp_server
    "kiwix_mcp_server.call_tool": "Runs search_wikipedia via wikipedia_lookup.lookup and formats Markdown.",
    "kiwix_mcp_server.handle": "JSON-RPC initialize/ping/tools.list/tools.call dispatcher.",
}

BASH_DESCRIPTIONS = {
    "ai-switch.cmd_on": "Starts ollama.service, ollama-tool-gate.service, kiwix and preloads the model.",
    "ai-switch.cmd_off": "Unloads all models, stops kiwix, the proxy and Ollama.",
    "ai-switch.cmd_status": "Shows unit states, ports, loaded models, process RSS and free RAM.",
    "ai-switch.cmd_ask": "Starts the stack, sends one request through the proxy and keeps it running.",
    "ai-switch.cmd_once": "Starts the stack, sends one request, then shuts everything down.",
    "ai-switch.cmd_chat": "Interactive loop over the proxy; /off exits and shuts down.",
    "ai-switch.ask_raw": "POSTs an OpenAI-shaped request to the proxy on :11435.",
    "ai-switch.start_kiwix": "Finds a ZIM and launches kiwix-serve on :8181, recording its PID.",
    "ai-switch.stop_kiwix": "Stops only the kiwix-serve process recorded in the PID file.",
    "ai-switch.find_zim": "Returns AI_ZIM or the first *.zim under ~/Downloads/Wikipedia.",
    "ai-switch.preload": "Calls Ollama /api/generate with keep_alive to load the model.",
    "ai-switch.model_loaded": "Checks /api/ps for the configured model.",
    "ai-switch.unload_models": "Calls /api/generate keep_alive=0 for every loaded model.",
    "ai-switch.wait_port": "Polls a TCP port until it opens or the retry budget runs out.",
    "ai-switch.jan_running": "Detects Jan by process name or systemd scope.",
    "ai-switch.show_ram": "Prints used/available RAM and swap from free -m.",
}

# ---------------------------------------------------------------------------
# Python extraction
# ---------------------------------------------------------------------------


def _first_doc_line(node: ast.AST) -> str:
    doc = ast.get_docstring(node) or ""
    return doc.strip().splitlines()[0].strip() if doc.strip() else ""


def _iter_imports(node: ast.AST):
    for child in ast.walk(node):
        if isinstance(child, ast.Import):
            for alias in child.names:
                yield "import", alias.name, alias.asname or alias.name.split(".")[0]
        elif isinstance(child, ast.ImportFrom):
            module = child.module or ""
            for alias in child.names:
                yield "from", module, alias.asname or alias.name


def parse_python(path: Path) -> None:
    rel = path.relative_to(ROOT).as_posix()
    stem = path.stem
    file_id = FILE(rel)
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    add_node(
        file_id, path.name, "file", "module",
        file=rel, description=FILE_DESCRIPTIONS.get(rel, f"Python module in {rel}."),
    )

    # name -> node id (last definition wins, matching Python semantics)
    local_defs: dict[str, str] = {}
    module_aliases: dict[str, str] = {}
    imported_names: dict[str, tuple[str, str]] = {}
    for kind, module, alias in _iter_imports(tree):
        if kind == "import":
            module_aliases[alias] = module.split(".")[0]
        else:
            imported_names[alias] = (module.split(".")[0], module.split(".")[-1] if "." in module else alias)
            if module:
                imported_names[alias] = (module.split(".")[0], alias)

    def add_function(node: ast.AST, parent: str | None = None, cls: str | None = None) -> str:
        name = node.name
        if cls:
            node_id = f"fn:{stem}.{cls}.{name}"
            label = f"{cls}.{name}"
            qual = f"{stem}.{cls}.{name}"
        else:
            base = f"fn:{stem}.{name}"
            node_id = base
            label = f"{name}()"
            qual = f"{stem}.{name}"
            # duplicate module-level names (wikipedia_lookup.lookup)
            if node_id in NODES:
                NODES[base]["label"] = f"{name}() (impl)"
                node_id = f"{base}#{node.lineno}"
                label = f"{name}() (cached)" if name == "lookup" else f"{name}() (L{node.lineno})"
        desc = (
            FUNCTION_DESCRIPTIONS.get(qual)
            or _first_doc_line(node)
            or f"Function in {path.name}."
        )
        add_node(
            node_id, label, "function", "code",
            file=rel, line=node.lineno, description=desc,
        )
        add_edge(parent or file_id, node_id, "contains", "defines")
        if not cls:
            local_defs[name] = node_id
        return node_id

    class_methods: dict[str, dict[str, str]] = {}
    function_nodes: list[tuple[ast.AST, str, str | None]] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            class_id = f"class:{stem}.{node.name}"
            add_node(
                class_id, node.name, "class", "code",
                file=rel, line=node.lineno,
                description=_first_doc_line(node) or f"Class in {path.name}.",
            )
            add_edge(file_id, class_id, "contains", "defines")
            CLASS_INDEX[(stem, node.name)] = class_id
            class_methods[node.name] = {}
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    method_id = add_function(sub, class_id, node.name)
                    class_methods[node.name][sub.name] = method_id
                    function_nodes.append((sub, method_id, node.name))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node_id = add_function(node, file_id)
            function_nodes.append((node, node_id, None))
            FUNCTION_INDEX[(stem, node.name)] = node_id
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and re.fullmatch(r"[A-Z][A-Z0-9_]*", target.id):
                    const_id = C(stem, target.id)
                    add_node(
                        const_id, target.id, "constant", "code",
                        file=rel, line=node.lineno,
                        description=f"Module constant in {path.name}.",
                    )
                    add_edge(file_id, const_id, "contains", "defines")

    # second pass: calls, imports and constant use inside functions/methods
    def resolve_call(call: ast.Call, cls: str | None) -> str | None:
        func = call.func
        if isinstance(func, ast.Name):
            if func.id in local_defs:
                return local_defs[func.id]
            if (stem, func.id) in CLASS_INDEX:
                return CLASS_INDEX[(stem, func.id)]
            if func.id in imported_names:
                mod, name = imported_names[func.id]
                return FUNCTION_INDEX.get((mod, name))
        elif isinstance(func, ast.Attribute):
            if isinstance(func.value, ast.Name):
                owner = func.value.id
                if owner == "self" and cls:
                    return class_methods.get(cls, {}).get(func.attr)
                if owner in module_aliases:
                    return FUNCTION_INDEX.get((module_aliases[owner], func.attr))
        return None

    def walk_function(node: ast.AST, node_id: str, cls: str | None) -> None:
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                target = resolve_call(child, cls)
                if target and target != node_id:
                    kind = "instantiates" if target.startswith("class:") else "calls"
                    add_edge(node_id, target, kind, f"L{child.lineno}")
            elif isinstance(child, ast.Import):
                for alias in child.names:
                    mod = alias.name.split(".")[0]
                    if FILE(f"scripts/{mod}.py") in NODES:
                        add_edge(node_id, FILE(f"scripts/{mod}.py"), "imports", f"L{child.lineno}")
            elif isinstance(child, ast.ImportFrom):
                mod = (child.module or "").split(".")[0]
                if FILE(f"scripts/{mod}.py") in NODES:
                    add_edge(node_id, FILE(f"scripts/{mod}.py"), "imports", f"L{child.lineno}")
            elif isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
                const_id = C(stem, child.id)
                if const_id in NODES and const_id != node_id:
                    add_edge(node_id, const_id, "uses", f"L{child.lineno}")

    for node, node_id, cls in function_nodes:
        walk_function(node, node_id, cls)

    # imports at module level also link the file itself
    for kind, module, _alias in _iter_imports(tree):
        mod = module.split(".")[0]
        target = FILE(f"scripts/{mod}.py")
        if target in NODES:
            add_edge(file_id, target, "imports", "module import")


# ---------------------------------------------------------------------------
# Bash extraction
# ---------------------------------------------------------------------------


def parse_bash(path: Path) -> None:
    rel = path.relative_to(ROOT).as_posix()
    stem = path.stem
    src = path.read_text(encoding="utf-8")
    file_id = FILE(rel)
    add_node(
        file_id, path.name, "file", "module",
        file=rel, description=FILE_DESCRIPTIONS.get(rel, f"Shell script in {rel}."),
    )
    for match in re.finditer(r"^([A-Za-z_][A-Za-z0-9_]*)\(\)\s*\{", src, re.M):
        name = match.group(1)
        node_id = F(stem, name)
        line = src[: match.start()].count("\n") + 1
        add_node(
            node_id, f"{name}()", "function", "code",
            file=rel, line=line,
            description=BASH_DESCRIPTIONS.get(f"{stem}.{name}", f"Shell function in {path.name}."),
        )
        add_edge(file_id, node_id, "contains", "defines")


# ---------------------------------------------------------------------------
# curated nodes
# ---------------------------------------------------------------------------


def curated_nodes() -> None:
    external = [
        ("ext:user", "User", "external", "system", "Person using Jan or the `ai` CLI."),
        ("ext:jan", "Jan (Flatpak ai.jan.Jan)", "external", "system", "Desktop chat UI; its Ollama provider points at the proxy."),
        ("ext:ollama", "Ollama :11434", "external", "system", "Local model runtime and OpenAI-compatible API."),
        ("ext:kiwix-serve", "kiwix-serve :8181", "external", "system", "Local HTTP server for the offline Wikipedia ZIM."),
        ("ext:exa-mcp", "Exa MCP (mcp.exa.ai)", "external", "system", "Public keyless MCP endpoint used for live web search."),
        ("ext:ai-workspace", "~/AI-Workspace", "external", "system", "Default sandbox for file read/write/edit commands."),
        ("ext:zim", "Wikipedia ZIM archive", "external", "system", "119 GB offline Wikipedia archive served by kiwix-serve."),
        ("ext:quickshell-aichat", "Quickshell AiChat.qml", "external", "system", "Sidebar chat; runs wikipedia_lookup.py directly, no proxy."),
        ("ext:quickshell-ai", "Quickshell Ai.qml", "external", "system", "Model picker; runs show-installed-ollama-models.sh."),
        ("ext:ai-cli", "ai CLI (~/.local/bin/ai)", "external", "system", "Symlink to scripts/ai-switch.sh."),
        ("ext:systemd", "systemd --user", "external", "system", "User service manager for Ollama and the proxy."),
        ("ext:flatpak-spawn", "flatpak-spawn --host", "external", "system", "Lets the Flatpak Jan process start host Python MCP servers."),
        ("ext:ollama-model-lfm2", "lfm2.5-tools:latest", "model", "system", "Default 1.2B model selected in Jan and preloaded by ai-switch."),
        ("ext:ollama-model-qwen", "qwen2.5:3b-instruct", "model", "system", "Optional larger chat model."),
        ("ext:jan-model", "Jan-v3.5-4B (llamacpp)", "model", "system", "Jan's built-in local model, independent of Ollama."),
        ("port:11435", "port 11435", "port", "system", "Proxy listen port; the only endpoint Jan should use."),
        ("port:11434", "port 11434", "port", "system", "Ollama listen port."),
        ("port:8181", "port 8181", "port", "system", "kiwix-serve listen port."),
    ]
    for node_id, label, kind, layer, desc in external:
        add_node(node_id, label, kind, layer, description=desc)

    services = [
        ("svc:ollama-tool-gate", "ollama-tool-gate.service", "Runs tool_gate_proxy.py; Restart=always, After/Wants ollama.service."),
        ("svc:ollama", "ollama.service", "User unit for the Ollama daemon."),
    ]
    for node_id, label, desc in services:
        add_node(node_id, label, "service", "system", description=desc)

    configs = [
        ("cfg:settings", "jan-config/settings.json", "Jan settings snapshot (provider base_url, model, web search, approvals)."),
        ("cfg:mcp", "jan-config/mcp_config.json", "Jan MCP server registrations snapshot."),
        ("cfg:jan-assistant", "jan-config/jan-assistant.json", "Assistant instructions snapshot for 'agent'."),
        ("cfg:lfm2-assistant", "jan-config/lfm2-tools-assistant.json", "Assistant instructions snapshot for 'LFM2.5 Tools'."),
    ]
    for node_id, label, desc in configs:
        add_node(node_id, label, "config", "module", description=desc)

    docs = [
        ("doc:guide", "guide.md", "Operational manual and recovery card."),
        ("doc:architecture", "ARCHITECTURE.md", "Short Mermaid system sketch."),
    ]
    for node_id, label, desc in docs:
        add_node(node_id, label, "doc", "module", description=desc)

    features = [
        ("wiki", "/wiki", "Offline Wikipedia lookup, grounded answer and Source URL."),
        ("web", "/web", "Live Exa web search, cited answer and Sources list."),
        ("read", "/read", "Print a workspace file."),
        ("write", "/write", "Generate and save a complete file."),
        ("edit", "/edit", "Rewrite a file from an instruction, keeping a .bak."),
        ("ls", "/ls", "List a workspace directory."),
        ("find", "/find", "Recursive glob search from the workspace root."),
        ("info", "/info", "Show type, size, mtime and mode."),
        ("mkdir", "/mkdir", "Create a workspace directory."),
        ("chat", "normal chat", "No leading command: tools are stripped except web tools for live-info prompts."),
        ("agent-web", "Jan web_search / web_fetch", "Jan's native web tools, passed through in normal chat when live info is wanted."),
    ]
    for name, label, desc in features:
        add_node(FEAT(name), label, "feature", "module", description=desc)


# ---------------------------------------------------------------------------
# curated edges
# ---------------------------------------------------------------------------


def curated_edges() -> None:
    P = "scripts/tool_gate_proxy.py"
    W = "scripts/wikipedia_lookup.py"
    S = "scripts/web_search.py"
    FM = "scripts/file_mcp_server.py"
    KM = "scripts/kiwix_mcp_server.py"
    AI = "scripts/ai-switch.sh"
    MODELS = "scripts/show-installed-ollama-models.sh"

    # --- system / user / config -------------------------------------------
    add_edge("ext:user", "ext:jan", "uses", "types a prompt")
    add_edge("ext:user", "ext:ai-cli", "uses", "runs ai on/ask/chat")
    add_edge("ext:jan", "port:11435", "connects", "Ollama provider base_url")
    add_edge("port:11435", FILE(P), "served-by", "proxy listen socket")
    add_edge("ext:ai-cli", FILE(AI), "symlink", "~/.local/bin/ai")
    add_edge("ext:systemd", "svc:ollama-tool-gate", "manages", "user unit")
    add_edge("ext:systemd", "svc:ollama", "manages", "user unit")
    add_edge("svc:ollama-tool-gate", FILE(P), "runs", "ExecStart", "systemd/ollama-tool-gate.service:9")
    add_edge(FILE("systemd/ollama-tool-gate.service"), "svc:ollama-tool-gate", "defines", "unit file")
    add_edge(FILE("systemd/ollama-tool-gate.service"), FILE(P), "execs", "ExecStart")
    add_edge("svc:ollama-tool-gate", "svc:ollama", "orders", "After/Wants", "systemd/ollama-tool-gate.service:3-4")
    add_edge("svc:ollama", "port:11434", "listens", "Ollama API")
    add_edge(FILE(P), "port:11435", "listens", "LISTEN", "tool_gate_proxy.py:21")
    add_edge("ext:kiwix-serve", "port:8181", "listens", "kiwix HTTP")
    add_edge("ext:kiwix-serve", "ext:zim", "serves", "ZIM archive")
    add_edge("ext:ollama", "ext:ollama-model-lfm2", "loads", "default model")
    add_edge("ext:ollama", "ext:ollama-model-qwen", "loads", "optional model")
    add_edge("ext:jan", "ext:jan-model", "runs", "llamacpp")

    # --- Jan config -------------------------------------------------------
    add_edge("cfg:settings", "ext:jan", "configures", "live settings snapshot")
    add_edge("cfg:settings", "port:11435", "configures", "base_url http://localhost:11435/v1")
    add_edge("cfg:settings", "ext:ollama-model-lfm2", "selects", "selectedModel")
    add_edge("cfg:settings", "ext:exa-mcp", "configures", "searchProvider: exa (keyless)")
    add_edge("cfg:settings", "cfg:mcp", "approves", "approvedServers: files, kiwix-wikipedia")
    add_edge("cfg:jan-assistant", "ext:jan", "instructs", "agent instructions")
    add_edge("cfg:lfm2-assistant", "ext:jan", "instructs", "lfm2-tools instructions")
    add_edge("cfg:jan-assistant", FEAT("wiki"), "describes", "slash-command list")
    add_edge("cfg:jan-assistant", FEAT("web"), "describes", "slash-command list")
    add_edge("cfg:jan-assistant", FEAT("agent-web"), "describes", "web_search/web_fetch guidance")
    add_edge("cfg:lfm2-assistant", FEAT("wiki"), "describes", "slash-command list")
    add_edge("cfg:lfm2-assistant", FEAT("agent-web"), "describes", "web_search/web_fetch guidance")
    add_edge("cfg:mcp", FILE(FM), "registers", "server 'files' (active:false)", "jan-config/mcp_config.json:78-91")
    add_edge("cfg:mcp", FILE(KM), "registers", "server 'kiwix-wikipedia' (active:false)", "jan-config/mcp_config.json:65-77")
    add_edge("cfg:mcp", "ext:flatpak-spawn", "launches-via", "Flatpak → host Python")
    add_edge("ext:flatpak-spawn", FILE(FM), "starts", "host /usr/bin/python3")
    add_edge("ext:flatpak-spawn", FILE(KM), "starts", "host /usr/bin/python3")

    # --- primary data flow ------------------------------------------------
    add_edge(FILE(P), "ext:ollama", "forwards", "chat completions to :11434")
    add_edge(FILE(P), FILE(W), "imports", "inside wiki_answer()", "tool_gate_proxy.py:380")
    add_edge(FILE(P), FILE(S), "imports", "inside web_answer()", "tool_gate_proxy.py:424")
    add_edge(FILE(W), "ext:kiwix-serve", "queries", "search + /content HTTP", "wikipedia_lookup.py:127-151")
    add_edge(FILE(S), "ext:exa-mcp", "queries", "MCP Streamable HTTP", "web_search.py:30,53-105")
    add_edge(FILE(P), "ext:ai-workspace", "reads-writes", "file_action + /write + /edit")
    add_edge(FILE(FM), "ext:ai-workspace", "reads-writes", "all seven tools")
    add_edge(FILE(KM), FILE(W), "imports", "lookup", "kiwix_mcp_server.py:7")
    add_edge(FILE(KM), "ext:kiwix-serve", "queries", "via wikipedia_lookup")
    add_edge(FILE(P), "ext:ollama-model-lfm2", "generates-with", "ask_model / stream_model")
    add_edge("ext:jan", "ext:exa-mcp", "queries", "native web_search/web_fetch")

    # --- dormant MCP mirrors ---------------------------------------------
    add_edge(FILE(FM), FILE(P), "mirrors", "same seven file tools, separate implementations")
    add_edge(FEAT("read"), FILE(FM), "alternative", "MCP tool read (dormant)")
    add_edge(FEAT("write"), FILE(FM), "alternative", "MCP tool write (dormant)")
    add_edge(FEAT("edit"), FILE(FM), "alternative", "MCP tool edit (dormant)")
    add_edge(FEAT("wiki"), FILE(KM), "alternative", "MCP tool search_wikipedia (dormant)")

    # --- features → handlers ---------------------------------------------
    add_edge(FEAT("wiki"), F("tool_gate_proxy", "wiki_answer"), "handled-by", "run_command")
    add_edge(FEAT("web"), F("tool_gate_proxy", "web_answer"), "handled-by", "run_command")
    for name in ("read", "ls", "find", "info", "mkdir"):
        add_edge(FEAT(name), F("tool_gate_proxy", "file_action"), "handled-by", "run_internal")
    add_edge(FEAT("write"), F("tool_gate_proxy", "run_internal"), "handled-by", "ask_model + direct write")
    add_edge(FEAT("edit"), F("tool_gate_proxy", "run_internal"), "handled-by", "ask_model + .bak + write")
    add_edge(FEAT("chat"), F("tool_gate_proxy", "filter_payload"), "handled-by", "strips tools")
    add_edge(FEAT("agent-web"), F("tool_gate_proxy", "filter_payload"), "passes-through", "WEB_TOOLS")
    add_edge(FEAT("wiki"), FILE(W), "implemented-in", "wikipedia_lookup.py")
    add_edge(FEAT("web"), FILE(S), "implemented-in", "web_search.py")
    for name in ("read", "write", "edit", "ls", "find", "info", "mkdir", "chat"):
        add_edge(FEAT(name), FILE(P), "implemented-in", "tool_gate_proxy.py")
    add_edge(FEAT("agent-web"), "ext:exa-mcp", "queries", "Jan native tools")
    for name in ("wiki", "web", "read", "write", "edit", "ls", "find", "info", "mkdir"):
        add_edge(F("tool_gate_proxy", "parse_command"), FEAT(name), "recognizes", "COMMANDS")

    # --- ops --------------------------------------------------------------
    add_edge(FILE(AI), "svc:ollama", "starts-stops", "systemctl --user")
    add_edge(FILE(AI), "svc:ollama-tool-gate", "starts-stops", "systemctl --user")
    add_edge(FILE(AI), "ext:kiwix-serve", "starts-stops", "kiwix-serve PID file")
    add_edge(FILE(AI), "port:11435", "requests", "POST /v1/chat/completions")
    add_edge(FILE(AI), "ext:ollama", "queries", "/api/ps, /api/generate")
    add_edge(FILE(AI), "ext:ollama-model-lfm2", "preloads", "AI_MODEL default")
    add_edge(FILE(MODELS), "ext:ollama", "queries", "ollama list")
    add_edge("ext:quickshell-aichat", FILE(W), "runs", "python3 wikipedia_lookup.py")
    add_edge("ext:quickshell-ai", FILE(MODELS), "runs", "model list refresh")
    add_edge(FILE(MODELS), "ext:quickshell-ai", "returns", "JSON array")

    # --- docs -------------------------------------------------------------
    for target in (FILE(P), FILE(W), FILE(S), FILE(FM), FILE(KM), FILE(AI),
                   "cfg:settings", "cfg:mcp", "svc:ollama-tool-gate"):
        add_edge("doc:guide", target, "documents", "guide.md")
    add_edge("doc:architecture", FILE(P), "documents", "system sketch")

    # --- code-level facts that AST calls cannot see -----------------------
    add_edge(F("tool_gate_proxy", "ask_model"), "ext:ollama", "requests", "POST /v1/chat/completions")
    add_edge(F("tool_gate_proxy", "stream_model"), "ext:ollama", "requests", "POST /api/chat (NDJSON)")
    add_edge(F("tool_gate_proxy", "warm_model"), "ext:ollama", "requests", "POST /api/generate keep_alive")
    add_edge(M("tool_gate_proxy", "Proxy", "_forward"), "ext:ollama", "proxies", "HTTP/1.1 chunked")
    add_edge(F("tool_gate_proxy", "wiki_answer"), FILE(W), "calls", "lookup + context_for")
    add_edge(F("tool_gate_proxy", "web_answer"), FILE(S), "calls", "lookup + context_for")
    add_edge("fn:wikipedia_lookup.lookup#499", "fn:wikipedia_lookup.lookup",
             "delegates", "_lookup_uncached (lru_cache wrapper)")
    add_edge(M("web_search", "McpSession", "_post"),
             "ext:exa-mcp", "requests", "JSON-RPC over HTTPS")
    add_edge(M("web_search", "McpSession", "call"), "ext:exa-mcp", "calls", "tools/call")
    add_edge(F("web_search", "search"), "ext:exa-mcp", "calls", "web_search_exa")
    add_edge(F("web_search", "fetch"), "ext:exa-mcp", "calls", "web_fetch_exa")
    add_edge(F("kiwix_mcp_server", "call_tool"), "fn:wikipedia_lookup.lookup#499", "calls", "lookup(query)")
    add_edge("fn:wikipedia_lookup.lookup",
             "ext:kiwix-serve", "queries", "direct_article + search_links")
    add_edge(F("wikipedia_lookup", "ensure_server"), "ext:kiwix-serve", "spawns", "if :8181 is closed")
    add_edge(F("wikipedia_lookup", "ensure_server"), "ext:zim", "reads", "ARCHIVE path")
    add_edge(F("wikipedia_lookup", "direct_article"), "ext:kiwix-serve", "queries", "/content/<id>/A/<Title>")
    add_edge(F("wikipedia_lookup", "search_links"), "ext:kiwix-serve", "queries", "/search?pattern=...")
    add_edge(F("file_mcp_server", "resolve"), "ext:ai-workspace", "resolves", "AGENT_WORKSPACE")
    add_edge(F("file_mcp_server", "do_edit"), "ext:ai-workspace", "writes", "file + .bak")
    add_edge(F("file_mcp_server", "do_write"), "ext:ai-workspace", "writes", "new file")
    add_edge(F("file_mcp_server", "do_read"), "ext:ai-workspace", "reads", "file")
    add_edge(F("tool_gate_proxy", "workspace_path"), "ext:ai-workspace", "resolves", "AGENT_WORKSPACE")

    # --- bash control flow (regex extraction cannot infer calls) ----------
    B = lambda name: F("ai-switch", name)  # noqa: E731
    add_edge(B("cmd_on"), B("start_kiwix"), "calls", "start kiwix")
    add_edge(B("cmd_on"), B("preload"), "calls", "load model")
    add_edge(B("cmd_on"), B("model_loaded"), "calls", "check /api/ps")
    add_edge(B("cmd_on"), B("jan_running"), "calls", "warn if Jan is open")
    add_edge(B("cmd_on"), B("wait_port"), "calls", "wait for 11434/11435")
    add_edge(B("cmd_on"), "svc:ollama", "starts", "systemctl --user start")
    add_edge(B("cmd_on"), "svc:ollama-tool-gate", "starts", "systemctl --user start")
    add_edge(B("cmd_off"), B("unload_models"), "calls", "free RAM")
    add_edge(B("cmd_off"), B("stop_kiwix"), "calls", "stop kiwix")
    add_edge(B("cmd_off"), B("show_ram"), "calls", "report")
    add_edge(B("cmd_off"), "svc:ollama-tool-gate", "stops", "systemctl --user stop")
    add_edge(B("cmd_off"), "svc:ollama", "stops", "systemctl --user stop")
    add_edge(B("cmd_status"), B("unit_state"), "calls", "unit state")
    add_edge(B("cmd_status"), B("port_open"), "calls", "port probes")
    add_edge(B("cmd_status"), B("kiwix_up"), "calls", "kiwix probe")
    add_edge(B("cmd_status"), B("ollama_up"), "calls", "ollama probe")
    add_edge(B("cmd_status"), B("show_ram"), "calls", "RAM report")
    add_edge(B("cmd_ask"), B("cmd_on"), "calls", "ensure stack")
    add_edge(B("cmd_ask"), B("ask_raw"), "calls", "send request")
    add_edge(B("cmd_once"), B("cmd_on"), "calls", "ensure stack")
    add_edge(B("cmd_once"), B("ask_raw"), "calls", "send request")
    add_edge(B("cmd_once"), B("cmd_off"), "calls", "shut down")
    add_edge(B("cmd_chat"), B("cmd_on"), "calls", "ensure stack")
    add_edge(B("cmd_chat"), B("ask_raw"), "calls", "per line")
    add_edge(B("cmd_chat"), B("cmd_off"), "calls", "on exit")
    add_edge(B("cmd_chat"), B("cmd_status"), "calls", "/status")
    add_edge(B("ask_raw"), "port:11435", "requests", "POST /v1/chat/completions")
    add_edge(B("start_kiwix"), B("kiwix_up"), "calls", "already running?")
    add_edge(B("start_kiwix"), B("find_zim"), "calls", "locate archive")
    add_edge(B("start_kiwix"), B("wait_port"), "calls", "wait for :8181")
    add_edge(B("start_kiwix"), "ext:kiwix-serve", "spawns", "nohup kiwix-serve")
    add_edge(B("stop_kiwix"), "ext:kiwix-serve", "stops", "PID file")
    add_edge(B("preload"), "ext:ollama", "requests", "/api/generate")
    add_edge(B("model_loaded"), "ext:ollama", "requests", "/api/ps")
    add_edge(B("unload_models"), "ext:ollama", "requests", "/api/generate keep_alive=0")
    add_edge(B("find_zim"), "ext:zim", "reads", "AI_ZIM or ~/Downloads/Wikipedia/*.zim")
    add_edge(B("wait_port"), B("port_open"), "calls", "poll")
    add_edge(FILE(AI), B("cmd_on"), "dispatches", "case on|start")
    add_edge(FILE(AI), B("cmd_off"), "dispatches", "case off|stop")
    add_edge(FILE(AI), B("cmd_status"), "dispatches", "case status")
    add_edge(FILE(AI), B("cmd_ask"), "dispatches", "case ask")
    add_edge(FILE(AI), B("cmd_once"), "dispatches", "case once")
    add_edge(FILE(AI), B("cmd_chat"), "dispatches", "case chat")


# ---------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------


def build() -> dict:
    curated_nodes()

    python_files = sorted(SCRIPTS.glob("*.py"))
    bash_files = sorted(SCRIPTS.glob("*.sh"))

    # First register all files so import targets resolve.
    for path in python_files:
        rel = path.relative_to(ROOT).as_posix()
        add_node(
            FILE(rel), path.name, "file", "module",
            file=rel, description=FILE_DESCRIPTIONS.get(rel, f"Python module in {rel}."),
        )
    for path in bash_files:
        rel = path.relative_to(ROOT).as_posix()
        add_node(
            FILE(rel), path.name, "file", "module",
            file=rel, description=FILE_DESCRIPTIONS.get(rel, f"Shell script in {rel}."),
        )
    add_node(
        FILE("systemd/ollama-tool-gate.service"),
        "ollama-tool-gate.service",
        "file",
        "module",
        file="systemd/ollama-tool-gate.service",
        description=FILE_DESCRIPTIONS["systemd/ollama-tool-gate.service"],
    )

    # Pre-index top-level functions in every file so cross-module call edges
    # resolve regardless of parse order.
    for path in python_files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        seen: set[str] = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                base = f"fn:{path.stem}.{node.name}"
                if node.name in seen:
                    FUNCTION_INDEX[(path.stem, node.name)] = f"{base}#{node.lineno}"
                else:
                    FUNCTION_INDEX[(path.stem, node.name)] = base
                seen.add(node.name)

    for path in python_files:
        parse_python(path)
    for path in bash_files:
        parse_bash(path)

    curated_edges()

    # degree + validate
    degree = {node_id: 0 for node_id in NODES}
    missing = []
    for edge in EDGES:
        if edge["source"] not in NODES or edge["target"] not in NODES:
            missing.append((edge["source"], edge["target"], edge["kind"]))
            continue
        degree[edge["source"]] += 1
        degree[edge["target"]] += 1
    if missing:
        print("WARNING: dropped edges with missing endpoints:")
        for item in missing:
            print("  ", item)
        EDGES[:] = [
            e for e in EDGES
            if e["source"] in NODES and e["target"] in NODES
        ]
    for node_id, node in NODES.items():
        node["degree"] = degree.get(node_id, 0)

    graph = {
        "meta": {
            "project": "local-ai",
            "title": "Local AI Toolkit — Codebase Knowledge Graph",
            "generated_by": "knowledge-graph/build_graph.py",
            "node_count": len(NODES),
            "edge_count": len(EDGES),
            "layers": ["system", "module", "code"],
            "kinds": sorted({n["kind"] for n in NODES.values()}),
        },
        "nodes": sorted(NODES.values(), key=lambda n: (n["layer"], n["kind"], n["label"])),
        "edges": sorted(EDGES, key=lambda e: (e["kind"], e["source"], e["target"])),
    }
    return graph


def write_outputs(graph: dict) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    graph_path = OUT_DIR / "graph.json"
    graph_path.write_text(json.dumps(graph, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    template = (OUT_DIR / "viewer_template.html").read_text(encoding="utf-8")
    data = json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")
    html = template.replace("__GRAPH_JSON__", data)
    (OUT_DIR / "viewer.html").write_text(html, encoding="utf-8")

    print(f"nodes: {graph['meta']['node_count']}  edges: {graph['meta']['edge_count']}")
    print(f"wrote {graph_path.relative_to(ROOT)}")
    print(f"wrote {(OUT_DIR / 'viewer.html').relative_to(ROOT)}")


if __name__ == "__main__":
    write_outputs(build())
