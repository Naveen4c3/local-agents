# Codebase Knowledge Graph (CKG) — local-ai

**Generated:** 2026-12-04
**Graph data:** [`knowledge-graph/graph.json`](knowledge-graph/graph.json) — **198 nodes, 474 edges**
**Interactive viewer:** [`knowledge-graph/viewer.html`](knowledge-graph/viewer.html) — pan, zoom, search, click a node
**Generator:** [`knowledge-graph/build_graph.py`](knowledge-graph/build_graph.py)

This document is the human-readable companion to the machine graph. It answers two
questions at three zoom levels:

1. **What things exist?** — files, features, functions, services, configs, external systems.
2. **How do they connect?** — calls, imports, configures, queries, runs, reads/writes.

| Zoom | Shows | Best for |
|---|---|---|
| **System** | Jan, proxy, Ollama, Kiwix, Exa, workspace, config | "What talks to what?" |
| **Modules** | Files + classes + system nodes | "Which file implements this feature?" |
| **Code** | Every function and constant + call edges | "What does this function call?" |

Open `viewer.html` and use the **System / Modules / Code / All** buttons. You can also
link directly to a view: `viewer.html#system`, `#modules`, `#code`, `#all`.

---

## 0. TL;DR — what connects to what

| Feature | Entry point | Implementation | Talks to | Result |
|---|---|---|---|---|
| `/wiki TOPIC` | `parse_command` → `run_command` | `tool_gate_proxy.py` → `wikipedia_lookup.py` | `kiwix-serve :8181` → Wikipedia ZIM | Grounded answer + `Source:` URL |
| `/web QUERY` (alias `/search`) | `parse_command` → `run_command` | `tool_gate_proxy.py` → `web_search.py` | Exa MCP `https://mcp.exa.ai/mcp` | Cited answer + `Sources:` list |
| `/read`, `/ls`, `/find`, `/info`, `/mkdir` | `parse_command` → `run_internal` | `tool_gate_proxy.py` → `file_action` | `~/AI-Workspace` | Deterministic file output |
| `/write REQUEST` | `parse_command` → `run_internal` | `tool_gate_proxy.py` → `ask_model` | Ollama `:11434` | Generated file on disk |
| `/edit PATH` | `parse_command` → `run_internal` | `tool_gate_proxy.py` → `ask_model` | Ollama `:11434` | Rewritten file + `.bak` |
| Normal chat | `filter_payload` → `Proxy._forward` | `tool_gate_proxy.py` | Ollama `:11434` | Prose; MCP tools stripped |
| Jan agent web | `filter_payload` keeps `web_search`/`web_fetch` | Jan built-in tools | Exa MCP | Browsing in normal chat |
| Stack control | `ai on/off/ask/chat` | `ai-switch.sh` | systemd, Ollama, proxy, Kiwix | Start/stop/preload/status |
| Quickshell sidebar wiki | direct CLI | `wikipedia_lookup.py` | Kiwix `:8181` | Context injection, no proxy |
| Quickshell model list | direct CLI | `show-installed-ollama-models.sh` | Ollama CLI | JSON model array |

**The one-sentence architecture:** Jan points at the proxy on `:11435`; the proxy
decides whether a message is a slash command (handled locally and deterministically)
or normal chat (tools stripped, forwarded to Ollama on `:11434`). MCP servers exist
but are not on the slash-command path.

---

## 1. How to read the graph

### 1.1 Node kinds

| Kind | Count | Meaning | Examples |
|---|---:|---|---|
| `file` | 8 | A source/unit file in the repo | `tool_gate_proxy.py`, `ai-switch.sh`, `ollama-tool-gate.service` |
| `feature` | 11 | A user-visible command or mode | `/wiki`, `/web`, `/read`, `normal chat` |
| `function` | 112 | A Python or bash function | `parse_command`, `lookup`, `cmd_on` |
| `class` | 4 | A Python class | `Proxy`, `McpSession`, `ArticleParser`, `McpError` |
| `constant` | 37 | Module-level configuration/state | `COMMANDS`, `WEB_TOOLS`, `WIKI_BUDGET`, `BASE`, `MCP_URL` |
| `external` | 12 | Process/service outside the repo | Jan, Ollama, kiwix-serve, Exa MCP, user |
| `service` | 2 | systemd user units | `ollama-tool-gate.service`, `ollama.service` |
| `port` | 3 | Listening ports | `11435` proxy, `11434` Ollama, `8181` Kiwix |
| `config` | 4 | Jan config snapshots | `settings.json`, `mcp_config.json`, assistant prompts |
| `doc` | 2 | Documentation | `guide.md`, `ARCHITECTURE.md` |
| `model` | 3 | LLM models | `lfm2.5-tools:latest`, `qwen2.5:3b-instruct`, Jan 4B |

### 1.2 Edge kinds

| Kind | Count | Direction means | Example |
|---|---:|---|---|
| `contains` | 153 | file/class defines a function or constant | `tool_gate_proxy.py` → `parse_command()` |
| `calls` | 130 | source function invokes target function | `Proxy._forward` → `filter_payload()` |
| `instantiates` | 5 | source function creates a class instance | `build_result()` → `ArticleParser` |
| `uses` | 51 | function reads a constant | `filter_payload()` → `WEB_TOOLS` |
| `imports` | 5 | file/function imports another module | `wiki_answer()` → `wikipedia_lookup.py` |
| `handled-by` | 10 | feature dispatches to a handler | `/wiki` → `wiki_answer()` |
| `implemented-in` | 10 | feature is implemented in a file | `/web` → `web_search.py` |
| `recognizes` | 9 | `parse_command` knows the command | `parse_command()` → `/edit` |
| `requests` / `queries` | 19 | network request to a service | `web_search.py` → Exa MCP |
| `reads` / `writes` / `reads-writes` | 7 | filesystem access | `file_action()` → `~/AI-Workspace` |
| `runs` / `starts` / `stops` / `spawns` | 16 | process/service control | `ai-switch.sh` → `ollama.service` |
| `configures` / `instructs` / `registers` / `approves` | 8 | configuration relationship | `settings.json` → port 11435 |
| `documents` | 10 | documentation describes a target | `guide.md` → `tool_gate_proxy.py` |
| `mirrors` | 1 | duplicate implementation | `file_mcp_server.py` ↔ `tool_gate_proxy.py` |
| `alternative` | 4 | dormant/alternate path | `/wiki` → `kiwix_mcp_server.py` |
| `delegates` | 1 | wrapper delegates to implementation | cached `lookup()` → uncached `lookup()` |

### 1.3 Layers

- **system** — runtime processes, ports, external services, models.
- **module** — files, features, configs, docs.
- **code** — functions, classes, constants.

A node's `layer` and `kind` are in `graph.json`; the viewer uses them for presets and colors.

---

## 2. Zoom level 0 — the system map

```mermaid
flowchart LR
    U["User"] --> J["Jan (Flatpak)"]
    U --> AI["ai CLI<br/>~/.local/bin/ai"]

    J -->|"base_url :11435/v1"| P["tool_gate_proxy.py<br/>127.0.0.1:11435"]
    AI -->|"POST /v1/chat/completions"| P

    P -->|"normal chat + allowed tools"| O["Ollama<br/>127.0.0.1:11434"]
    P -->|"/wiki"| W["wikipedia_lookup.py"]
    P -->|"/web"| S["web_search.py"]
    P -->|"file commands"| WS[("~/AI-Workspace")]

    W -->|"HTTP search/content"| K["kiwix-serve<br/>127.0.0.1:8181"]
    K --> Z[("Wikipedia ZIM<br/>119 GB")]
    S -->|"MCP over HTTPS"| E["Exa MCP<br/>mcp.exa.ai"]

    J -->|"native web_search/web_fetch"| E

    subgraph MCP["MCP servers (registered, dormant for slash commands)"]
        FM["file_mcp_server.py"]
        KM["kiwix_mcp_server.py"]
    end
    FM --> WS
    KM --> W
    CFG["jan-config/mcp_config.json"] -.->|"registers"| FM
    CFG -.->|"registers"| KM

    SET["jan-config/settings.json"] -.->|"provider base_url"| P
    SET -.->|"selected model"| O
    SET -.->|"search provider: exa"| E
```

### 2.1 Request path (normal chat)

```mermaid
sequenceDiagram
    participant Jan
    participant Proxy as tool_gate_proxy.py
    participant Ollama
    Jan->>Proxy: POST /v1/chat/completions
    Proxy->>Proxy: parse_command(last user message)
    alt leading /command, round 0
        Proxy->>Proxy: run_command() locally
        Proxy-->>Jan: assistant-shaped SSE/JSON
    else normal chat
        Proxy->>Proxy: filter_payload() strips MCP tools
        Proxy->>Ollama: forward body
        Ollama-->>Proxy: stream
        Proxy-->>Jan: stream (chunked)
    end
```

### 2.2 The tool-gating rule

`filter_payload()` is the heart of the design:

- **Slash command** → keep only the tool(s) in `COMMANDS[command]`, force `tool_choice="required"`.
- **Normal chat** → remove all tools, **except** `web_search` / `web_fetch` when `WEB_HINT`
  matches the message (live info) and it is not a title-generation request.
- **Title generation** → no tools, cap `max_tokens` at 32.

This is why the model cannot accidentally call a file tool during normal chat, while
Jan agent mode can still browse.

---

## 3. Zoom level 1 — the module map

### 3.1 Code modules and their imports

```mermaid
flowchart LR
    P["tool_gate_proxy.py"]
    W["wikipedia_lookup.py"]
    S["web_search.py"]
    FM["file_mcp_server.py"]
    KM["kiwix_mcp_server.py"]
    AI["ai-switch.sh"]
    SM["show-installed-ollama-models.sh"]
    UNIT["ollama-tool-gate.service"]

    P -->|"imports inside wiki_answer()"| W
    P -->|"imports inside web_answer()"| S
    KM -->|"from wikipedia_lookup import lookup"| W
    P -.->|"mirrors file tools"| FM
    UNIT -->|"ExecStart"| P

    AI -->|"starts/stops"| UNIT
    AI -->|"HTTP :11435"| P
    AI -->|"API :11434"| O["Ollama"]
    AI -->|"spawns"| K["kiwix-serve"]
    SM -->|"ollama list"| O
```

### 3.2 The two independent entry points

```mermaid
flowchart TB
    subgraph JanPath["Jan → proxy path"]
        J["Jan"] --> P["tool_gate_proxy.py :11435"]
        P --> O["Ollama :11434"]
        P --> W["wikipedia_lookup.py"]
        P --> S["web_search.py"]
    end

    subgraph CLIPath["terminal path"]
        AI["ai-switch.sh"] --> P
        AI --> O
        AI --> K["kiwix-serve :8181"]
    end

    subgraph QSPath["Quickshell path (no proxy)"]
        Q1["AiChat.qml"] --> W
        Q2["Ai.qml"] --> SM["show-installed-ollama-models.sh"]
    end
```

### 3.3 Configuration graph

```mermaid
flowchart LR
    SET["settings.json"]
    MCP["mcp_config.json"]
    JA["jan-assistant.json"]
    LA["lfm2-tools-assistant.json"]

    SET -->|"Ollama base_url"| P["tool_gate_proxy.py :11435"]
    SET -->|"selectedModel"| M["lfm2.5-tools:latest"]
    SET -->|"searchProvider exa"| E["Exa MCP"]
    SET -->|"approvedServers"| MCP

    MCP -->|"files (active:false)"| FM["file_mcp_server.py"]
    MCP -->|"kiwix-wikipedia (active:false)"| KM["kiwix_mcp_server.py"]
    MCP -->|"flatpak-spawn --host"| FS["flatpak-spawn"]

    JA -->|"instructions"| J["Jan"]
    LA -->|"instructions"| J
    JA -.->|"describes"| F["/wiki, /web, /read, ..."]
```

---

## 4. Zoom level 2 — function call graphs

### 4.1 `tool_gate_proxy.py` — the dispatcher

```mermaid
flowchart TD
    F["Proxy._forward()"]
    F -->|"round 0 + command"| SC["Proxy._stream_command()"]
    F -->|"normal chat"| FP["filter_payload()"]
    F -->|"non-streaming command"| RC["run_command()"]

    SC --> RC
    RC --> WA["wiki_answer()"]
    RC --> WB["web_answer()"]
    RC --> RI["run_internal()"]

    WA --> WL["wikipedia_lookup.lookup()"]
    WA --> WC["wikipedia_lookup.context_for()"]
    WA --> SM["stream_model()"]
    WB --> SL["web_search.lookup()"]
    WB --> SC2["web_search.context_for()"]
    WB --> SM

    RI --> FA["file_action()"]
    RI --> AM["ask_model()"]
    RI --> WP["workspace_path()"]
    RI --> EC["extract_code()"]
    RI --> DH["drop_echoed_header()"]

    FP --> PC["parse_command()"]
    FP --> DF["directive_for()"]
    FP --> AD["add_directive()"]
    FP --> RU["rewrite_user()"]
    FP --> RA["rounds_after()"]

    AM --> O["Ollama :11434"]
    SM --> O
    WM["warm_model()"] --> O
    F --> WM
```

Key facts:

- `Proxy._forward()` intercepts **only** `POST /v1/chat/completions` on the first round
  (`rounds_after(...) == 0`) and when the system prompt does not look like title generation.
- `/wiki` and `/web` stream; file/write/edit commands are buffered and returned as one response.
- `ask_model()` uses Ollama's OpenAI-compatible `/v1/chat/completions`; `stream_model()`
  uses native `/api/chat` so it can set `keep_alive` and read timings.
- `warm_model()` starts loading the model in a background thread while the Wikipedia/Exa
  lookup runs, hiding cold-start latency.

### 4.2 `wikipedia_lookup.py` — Kiwix pipeline

```mermaid
flowchart TD
    L["lookup() cached wrapper"]
    L -->|"_lookup_uncached"| I["lookup() implementation"]
    I --> ES["ensure_server()"]
    I --> ST["split_topic()"]
    I --> TC["topic_candidates()"]
    I --> DA["direct_article()"]
    I --> SL["search_links()"]
    I --> BR["build_result()"]
    I --> RL["relevance()"]

    ES --> K["kiwix-serve :8181"]
    ES --> Z["ZIM archive"]
    DA --> MR["meta_redirect()"]
    DA --> K
    SL --> FE["fetch()"]
    SL --> K

    BR --> AP["ArticleParser"]
    BR --> RB["render_blocks()"]
    BR --> SS["split_sections()"]
    BR --> STG["strip_tags()"]

    C["context_for()"] --> IB["is_boilerplate()"]
    C --> SW["STOPWORDS"]
```

Pipeline in words:

1. `ensure_server()` probes `:8181`; if closed, spawns `kiwix-serve` with the ZIM.
2. `split_topic()` separates "article title" from "question about it".
3. `topic_candidates()` strips question phrasing and produces title guesses.
4. `direct_article()` tries an exact title, following HTTP redirects and meta-refresh
   stubs (up to 3), preserving `#fragment`.
5. If direct fetch fails, `search_links()` + `relevance()` rank Kiwix search results.
6. `build_result()` parses HTML into Markdown, intro, sections and images.
7. `context_for()` sends intro + two best-matching sections + outline, capped by budget.
8. The public `lookup()` is an `lru_cache(maxsize=16)` wrapper around the implementation.

### 4.3 `web_search.py` — Exa MCP client

```mermaid
flowchart TD
    L["lookup()"]
    L --> S["search()"]
    L --> F["fetch()"]
    L --> SR["_sources()"]
    S --> C["_call()"]
    F --> C
    C --> MS["McpSession"]
    MS --> I["initialize()"]
    MS --> CA["call()"]
    I --> PO["_post()"]
    CA --> PO
    PO --> E["Exa MCP<br/>https://mcp.exa.ai/mcp"]
    S --> SP["_split_results()"]
    F --> SP
    CF["context_for()"]
```

Key facts:

- One module-level `_SESSION` and `_LOCK` reuse the initialized MCP session and TLS connection.
- `_call()` retries once with a fresh session if the server expired it.
- `search()` calls `web_search_exa`; `fetch()` calls `web_fetch_exa`.
- `lookup()` adds a deduplicated `sources` list; `context_for()` budgets the model context.

### 4.4 `file_mcp_server.py` — dormant MCP file tools

```mermaid
flowchart TD
    M["main()"] --> H["handle()"]
    H -->|"initialize / ping"| R1["JSON-RPC response"]
    H -->|"tools/list"| TL["TOOLS"]
    H -->|"tools/call"| CT["call_tool()"]
    CT --> HD["HANDLERS"]
    HD --> DR["do_read()"]
    HD --> DW["do_write()"]
    HD --> DE["do_edit()"]
    HD --> DL["do_ls()"]
    HD --> DF["do_find()"]
    HD --> DI["do_info()"]
    HD --> DM["do_mkdir()"]

    DR --> RS["resolve()"]
    DW --> RS
    DE --> RS
    DL --> RS
    DF --> RS
    DI --> RS
    DM --> RS
    RS --> WS[("~/AI-Workspace")]
    DW --> SF["strip_fence()"]
    DE --> SF
```

This server is **not** on the slash-command path. `tool_gate_proxy.file_action()` implements
the same seven operations directly. Keep the two in sync if behavior changes.

### 4.5 `kiwix_mcp_server.py` — dormant MCP Wikipedia tool

```mermaid
flowchart TD
    M["main()"] --> H["handle()"]
    H -->|"tools/list"| T["search_wikipedia schema"]
    H -->|"tools/call"| CT["call_tool()"]
    CT --> L["wikipedia_lookup.lookup()"]
    L --> K["kiwix-serve :8181"]
```

### 4.6 `ai-switch.sh` — on-demand stack controller

```mermaid
flowchart TD
    MAIN["case dispatch"] --> ON["cmd_on()"]
    MAIN --> OFF["cmd_off()"]
    MAIN --> ST["cmd_status()"]
    MAIN --> ASK["cmd_ask()"]
    MAIN --> ONCE["cmd_once()"]
    MAIN --> CHAT["cmd_chat()"]

    ON --> SYS["systemctl --user start"]
    ON --> K1["start_kiwix()"]
    ON --> PR["preload()"]
    ON --> ML["model_loaded()"]

    OFF --> UM["unload_models()"]
    OFF --> K2["stop_kiwix()"]
    OFF --> SYS2["systemctl --user stop"]

    ST --> US["unit_state()"]
    ST --> PO["port_open()"]
    ST --> RAM["show_ram()"]

    ASK --> ON
    ASK --> AR["ask_raw()"]
    ONCE --> ON
    ONCE --> AR
    ONCE --> OFF
    CHAT --> ON
    CHAT --> AR
    CHAT --> OFF
    AR --> P["proxy :11435"]

    K1 --> FZ["find_zim()"]
    K1 --> WP["wait_port()"]
    K1 --> KS["kiwix-serve"]
    K2 --> KS
    PR --> O["Ollama :11434"]
    UM --> O
    ML --> O
```

---

## 5. File-by-file catalog

### 5.1 `scripts/tool_gate_proxy.py` — 46 nodes

**Role:** the only endpoint Jan should use. OpenAI-compatible proxy on `127.0.0.1:11435`.

**Key nodes:**

| Node | Line | Role |
|---|---:|---|
| `LISTEN`, `UPSTREAM` | 21–22 | `:11435` listen, `:11434` upstream |
| `COMMANDS` | 25 | command → tool names (fallback path) |
| `WEB_TOOLS`, `WEB_HINT` | 40–50 | the only tools allowed in normal chat, and when |
| `parse_command()` | 79 | `/cmd args` → info dict; `/search` → `/web` |
| `file_action()` | 298 | `/read`, `/ls`, `/find`, `/info`, `/mkdir` |
| `WIKI_BUDGET`, `ANSWER_TOKENS`, `WEB_COUNT`, `WEB_FETCH` | 363–366 | runtime budgets |
| `wiki_answer()` | 378 | Kiwix lookup + stream + `Source:` |
| `web_answer()` | 422 | Exa lookup + stream + `Sources:` |
| `run_internal()` | 468 | `/write` and `/edit` generation, plus file dispatch |
| `run_command()` | 539 | route `/wiki`, `/web`, or buffered command |
| `directive_for()` | 548 | system-prompt directive per fallback round |
| `filter_payload()` | 626 | tool stripping/forcing, title handling |
| `Proxy._forward()` | 788 | intercept-or-proxy decision |
| `Proxy._stream_command()` | 751 | OpenAI SSE wrapper for local answers |
| `ask_model()` | 202 | non-streaming Ollama call |
| `stream_model()` | 227 | native `/api/chat` streaming |
| `warm_model()` | 280 | background model preload |

**Inbound:** Jan `:11435`, `ai-switch.sh`, systemd unit.
**Outbound:** Ollama `:11434`, `wikipedia_lookup.py`, `web_search.py`, `~/AI-Workspace`.

### 5.2 `scripts/wikipedia_lookup.py` — 37 nodes

**Role:** offline Wikipedia retrieval, parsing, ranking and context construction.

**Key nodes:** `ensure_server()` (132), `split_topic()` (171), `topic_candidates()` (193),
`direct_article()` (266), `search_links()` (303), `relevance()` (225),
`build_result()` (397), `context_for()` (504), cached `lookup()` (499) over
`lookup()` (447), `ArticleParser` (61).

**Inbound:** `tool_gate_proxy.wiki_answer()`, `kiwix_mcp_server.call_tool()`, Quickshell `AiChat.qml` CLI.
**Outbound:** `kiwix-serve :8181`, ZIM archive.

### 5.3 `scripts/web_search.py` — 22 nodes

**Role:** keyless live web search via Exa's MCP endpoint.

**Key nodes:** `McpSession` (42) with `_post()` (53), `initialize()` (129), `call()` (146);
`_call()` (218) session reuse; `search()` (235), `fetch()` (243), `lookup()` (270),
`_sources()` (284), `context_for()` (300), `main()` (322).

**Inbound:** `tool_gate_proxy.web_answer()`, CLI.
**Outbound:** Exa MCP HTTPS.

### 5.4 `scripts/file_mcp_server.py` — 21 nodes

**Role:** stdio MCP server with seven workspace tools, for clients other than the proxy.

**Key nodes:** `resolve()` (28), `strip_fence()` (37), `do_read/write/edit/ls/find/info/mkdir`
(60–147), `TOOLS` (150), `HANDLERS` (225), `call_tool()` (236), `handle()` (246), `main()` (281).

**Inbound:** Jan MCP config (`files`, `active:false` in snapshot), `flatpak-spawn --host`.
**Outbound:** `~/AI-Workspace`.
**Mirror:** duplicates `tool_gate_proxy.file_action()` plus write/edit behavior.

### 5.5 `scripts/kiwix_mcp_server.py` — 7 nodes

**Role:** stdio MCP server exposing one tool, `search_wikipedia`.

**Key nodes:** `call_tool()` (18), `handle()` (41), `main()` (92).
**Inbound:** Jan MCP config (`kiwix-wikipedia`, `active:false` in snapshot).
**Outbound:** `wikipedia_lookup.lookup()` → `kiwix-serve`.

### 5.6 `scripts/ai-switch.sh` — 26 nodes

**Role:** on-demand controller behind `ai` (`~/.local/bin/ai` symlink).

**Key nodes:** `cmd_on()` (160), `cmd_off()` (217), `cmd_status()` (241), `ask_raw()` (277),
`cmd_ask()` (304), `cmd_once()` (312), `cmd_chat()` (330), `start_kiwix()` (100),
`stop_kiwix()` (129), `find_zim()` (90), `preload()` (71), `model_loaded()` (77),
`unload_models()` (197), `wait_port()` (42), `show_ram()` (230).

**Inbound:** user shell (`ai`), optional login autostart.
**Outbound:** systemd user units, Ollama API, proxy HTTP, kiwix-serve.

### 5.7 `scripts/show-installed-ollama-models.sh` — 1 node

**Role:** prints installed Ollama model names as a JSON array for Quickshell's model picker.
**Inbound:** Quickshell `Ai.qml`.
**Outbound:** `ollama list`.

### 5.8 `systemd/ollama-tool-gate.service` — 1 node

**Role:** user unit running the proxy.

- `After=ollama.service`, `Wants=ollama.service` (lines 3–4)
- `ExecStart=/usr/bin/python3 .../tool_gate_proxy.py` (line 9)
- `Restart=always`, `RestartSec=2` (lines 10–11)

**Inbound:** systemd user manager, `ai-switch.sh`.
**Outbound:** `tool_gate_proxy.py`, `ollama.service`.

### 5.9 `jan-config/*.json` — 4 nodes

| Config | What it connects to |
|---|---|
| `settings.json` | Ollama provider `base_url=http://localhost:11435/v1`; selected model `lfm2.5-tools:latest`; Exa web search; approved servers |
| `mcp_config.json` | Registers `files` → `file_mcp_server.py`, `kiwix-wikipedia` → `kiwix_mcp_server.py`; both `active:false` in this snapshot |
| `jan-assistant.json` | Instructs Jan about slash commands, `web_search`/`web_fetch`, citations |
| `lfm2-tools-assistant.json` | Same, tuned for the small LFM2.5 tools model |

> These are **snapshot copies**. Jan reads its live Flatpak config under
> `~/.var/app/ai.jan.Jan/data/Jan/data/`. Editing the snapshot does not change Jan.

### 5.10 Docs

- `guide.md` — documents all code modules, config, operations, troubleshooting.
- `ARCHITECTURE.md` — short Mermaid sketch of the user → Jan → proxy → sources flow.

---

## 6. Feature → file → function matrix

| Feature | Recognized by | Dispatched by | File | Key function(s) | External dependency |
|---|---|---|---|---|---|
| `/wiki` | `parse_command` | `run_command` | `tool_gate_proxy.py`, `wikipedia_lookup.py` | `wiki_answer`, `lookup`, `context_for` | `kiwix-serve :8181` |
| `/web` | `parse_command` | `run_command` | `tool_gate_proxy.py`, `web_search.py` | `web_answer`, `lookup`, `context_for` | Exa MCP |
| `/read` | `parse_command` | `run_internal` | `tool_gate_proxy.py` | `file_action` | `~/AI-Workspace` |
| `/write` | `parse_command` | `run_internal` | `tool_gate_proxy.py` | `run_internal`, `ask_model` | Ollama |
| `/edit` | `parse_command` | `run_internal` | `tool_gate_proxy.py` | `run_internal`, `ask_model` | Ollama |
| `/ls` | `parse_command` | `run_internal` | `tool_gate_proxy.py` | `file_action` | `~/AI-Workspace` |
| `/find` | `parse_command` | `run_internal` | `tool_gate_proxy.py` | `file_action` | `~/AI-Workspace` |
| `/info` | `parse_command` | `run_internal` | `tool_gate_proxy.py` | `file_action` | `~/AI-Workspace` |
| `/mkdir` | `parse_command` | `run_internal` | `tool_gate_proxy.py` | `file_action` | `~/AI-Workspace` |
| Normal chat | — | `filter_payload` | `tool_gate_proxy.py` | `filter_payload`, `Proxy._forward` | Ollama |
| Jan agent web | — | `filter_payload` | `tool_gate_proxy.py` | `filter_payload` | Exa MCP |

### 6.1 The `/wiki` path, node by node

```text
User message "/wiki black hole"
  → Jan POST :11435/v1/chat/completions
  → Proxy._forward
  → parse_command                     info = {command: "wiki", topic: "black hole"}
  → run_command
  → wiki_answer
  → wikipedia_lookup.lookup           (cached wrapper)
  → ensure_server                     probe :8181 / spawn kiwix-serve
  → topic_candidates / direct_article / search_links / relevance
  → build_result                      ArticleParser → blocks → markdown/sections
  → context_for                       intro + best sections + outline (budget 3200)
  → stream_model                      Ollama /api/chat
  → emit "\n\nSource: <url>"
  → Proxy._stream_command             OpenAI SSE chunks
```

### 6.2 The `/web` path, node by node

```text
User message "/web latest fedora release"
  → Jan POST :11435/v1/chat/completions
  → Proxy._forward
  → parse_command                     info = {command: "web", query: "..."}
  → run_command
  → web_answer
  → web_search.lookup                 count=4, fetch_count=0
  → search → _call → McpSession       JSON-RPC tools/call web_search_exa
  → _split_results                    Title/URL/Published/Highlights blocks
  → _sources                          deduplicated sources
  → web_search.context_for            budgeted Markdown context
  → stream_model                      Ollama /api/chat
  → emit "\n\nSources: ..."
  → Proxy._stream_command             OpenAI SSE chunks
```

### 6.3 The file-command paths

```text
/read /ls /find /info /mkdir
  → parse_command → run_internal → file_action → workspace_path → filesystem
  → emit plain text (buffered)

/write REQUEST
  → parse_command → run_internal → ask_model (Ollama) → extract_code
  → drop_echoed_header → write file → emit fenced code + path

/edit PATH + instruction
  → parse_command → run_internal → read file → ask_model (Ollama)
  → extract_code → drop_echoed_header → copy .bak → write file → emit diff summary
```

---

## 7. Querying `graph.json`

The file is plain JSON:

```json
{
  "meta": { "node_count": 198, "edge_count": 474, ... },
  "nodes": [{ "id": "...", "label": "...", "kind": "...", "layer": "...",
              "file": "...", "line": 123, "description": "...", "degree": 7 }],
  "edges": [{ "source": "...", "target": "...", "kind": "...",
              "label": "...", "evidence": "..." }]
}
```

Useful `jq` recipes:

```bash
# Everything connected to the proxy file
jq -r '.edges[] | select(.source=="file:scripts/tool_gate_proxy.py") |
       "\(.kind) -> \(.target)"' knowledge-graph/graph.json

# All functions in wikipedia_lookup.py with line numbers
jq -r '.nodes[] | select(.file=="scripts/wikipedia_lookup.py" and .kind=="function") |
       "\(.line)\t\(.label)"' knowledge-graph/graph.json | sort -n

# Who calls lookup()?
jq -r '.edges[] | select(.target|startswith("fn:wikipedia_lookup.lookup")) |
       "\(.source) --\(.kind)--> \(.target)"' knowledge-graph/graph.json

# All cross-file calls
jq -r '. as $g | $g.edges[] | select(.kind=="calls") |
       (.source as $s | .target as $t |
        ($g.nodes[] | select(.id==$s) | .file) as $sf |
        ($g.nodes[] | select(.id==$t) | .file) as $tf |
        select($sf != $tf) | "\($s) -> \($t)")' knowledge-graph/graph.json
```

Or with Python:

```python
import json
g = json.load(open("knowledge-graph/graph.json"))
by_id = {n["id"]: n for n in g["nodes"]}
out = [e for e in g["edges"] if e["source"] == "file:scripts/tool_gate_proxy.py"]
for e in out:
    print(e["kind"], "->", by_id[e["target"]]["label"])
```

---

## 8. Non-obvious relationships and design insights

1. **The proxy is the single chokepoint.** Jan's `base_url` must be
   `http://localhost:11435/v1`. If it points at `:11434`, slash commands reach the model
   as literal text and no gating happens.

2. **MCP servers are not on the slash-command path.** `files` and `kiwix-wikipedia` are
   registered in Jan but `active:false` in the snapshot. The proxy implements the same
   operations itself. The MCP servers are for other clients / future use.

3. **Two file-tool implementations exist.** `tool_gate_proxy.file_action()` and
   `file_mcp_server.do_*` overlap. Behavior changes must be applied in both places or the
   dormant MCP path will drift. The graph marks this with a `mirrors` edge.

4. **`wikipedia_lookup.lookup()` is cached.** The public function at line 499 is an
   `lru_cache(maxsize=16)` wrapper over the implementation at line 447. This works because
   the proxy process is long-lived. The graph has two `lookup` nodes and a `delegates` edge.

5. **Imports are lazy and function-local.** `wiki_answer()` imports `wikipedia_lookup`
   inside the function; `web_answer()` imports `web_search` inside the function. This keeps
   proxy startup fast and avoids loading Kiwix/Exa code for file-only chats. The graph shows
   function → file `imports` edges, not just file → file.

6. **`warm_model()` overlaps lookup with model load.** For `/wiki`, `/web`, `/write` and
   `/edit`, `Proxy._forward` starts a background `/api/generate` before running the command,
   so the model is warm by the time `stream_model()` or `ask_model()` needs it.

7. **Web tools are conditionally passed through.** `filter_payload()` only keeps
   `web_search`/`web_fetch` when `WEB_HINT` matches the user message (URL, "latest", "news",
   "price", "weather", etc.) and the request is not title generation. Normal chat otherwise
   has no tools at all.

8. **Two different web paths share one provider.** `/web` goes through
   `web_search.py` → Exa MCP. Jan's native `web_search`/`web_fetch` also go to Exa directly.
   The proxy only controls whether the native tools are offered; it does not proxy their
   execution.

9. **Quickshell bypasses the proxy.** `AiChat.qml` runs `wikipedia_lookup.py` as a CLI and
   injects the result as context. No tools, no proxy, no Jan. `Ai.qml` runs
   `show-installed-ollama-models.sh` for the model picker.

10. **`ai-switch.sh` is an alternate front end, not an alternate stack.** `ai ask` and
    `ai chat` still POST to `:11435`, so they exercise the same proxy logic as Jan.
    `ai web` simply sends `/web ...` through the proxy.

11. **Config snapshots are not live config.** `jan-config/*.json` is for reference and
    disaster recovery. Jan reads the Flatpak copies. The graph links the snapshots to the
    systems they describe, not to a live file watcher.

12. **The proxy binds to loopback only.** `LISTEN = ("127.0.0.1", 11435)`. There is no auth;
    do not expose the port.

---

## 9. Regenerating and extending the graph

### 9.1 Rebuild

```bash
cd ~/Projects/local-ai
python3 knowledge-graph/build_graph.py
```

This rewrites:

- `knowledge-graph/graph.json`
- `knowledge-graph/viewer.html` (from `viewer_template.html`)

It extracts Python definitions with `ast` and bash functions with a regex, then applies
the curated semantic edges in `build_graph.py` (`curated_edges()`).

### 9.2 When you add a feature

1. Add the code (e.g. a `/grep` handler).
2. Add a `feature` node and curated edges in `build_graph.py`:
   - `FEAT("grep")` → handler function
   - `FEAT("grep")` → implementing file
   - `parse_command()` → `FEAT("grep")`
   - external dependency, if any
3. Run the generator.
4. Update this document's feature matrix.

The AST pass automatically picks up new functions, classes, constants, `calls`, `uses`,
and `imports` edges. Curated edges are only needed for relationships the AST cannot infer
(features, configs, services, external systems, mirrors, delegates).

### 9.3 Viewer tips

- `viewer.html#system` — runtime overview.
- `viewer.html#modules` — files, classes, config, external systems.
- `viewer.html#code` — functions and classes (constants excluded for clarity).
- `viewer.html#all` — everything, including constants.
- Scroll to zoom; drag background to pan; drag a node to pin it; double-click a node to unpin.
- Click a node to see outgoing/incoming edges; click a neighbor in the panel to jump.
- Search matches labels, ids, descriptions and file paths. Press Enter to jump to the first hit.
- Legend chips toggle node kinds; presets reset the selection.

---

## 10. Graph health checks

```bash
# JSON validity + counts
python3 -m json.tool knowledge-graph/graph.json > /dev/null
python3 -c 'import json; g=json.load(open("knowledge-graph/graph.json")); print(g["meta"])'

# No self-loops / missing endpoints (the builder drops them and warns)
python3 -c 'import json; g=json.load(open("knowledge-graph/graph.json")); print([e for e in g["edges"] if e["source"]==e["target"]])'

# Orphan nodes (should be empty)
python3 -c 'import json; g=json.load(open("knowledge-graph/graph.json")); print([n["id"] for n in g["nodes"] if n["degree"]==0])'
```

Expected current state:

- 198 nodes, 474 edges.
- No self-loops, no missing endpoints, no orphans.
- 112 functions, 4 classes, 37 constants, 8 files, 11 features, 12 external nodes.

---

## 11. One-page mental model

```text
                         ┌──────────────────────────────┐
                         │  Jan / ai CLI / Quickshell   │
                         └──────────────┬───────────────┘
                                        │ :11435
                         ┌──────────────▼───────────────┐
                         │  tool_gate_proxy.py          │
                         │  parse_command → dispatch    │
                         │  filter_payload → strip      │
                         └───┬──────────┬──────────┬────┘
                             │          │          │
                    /wiki    │   /web   │  files   │ normal chat
                             ▼          ▼          ▼
                  wikipedia_lookup  web_search   workspace   Ollama :11434
                             │          │
                             ▼          ▼
                     kiwix-serve :8181  Exa MCP
                             │
                             ▼
                     Wikipedia ZIM (119 GB)
```

Everything else — MCP servers, systemd units, config snapshots, assistant prompts,
Quickshell scripts — hangs off that spine.
