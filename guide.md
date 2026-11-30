# Local AI Toolkit — Guide & Checkpoint

**Project folder:** `~/Projects/local-ai`
**Last updated:** 2026-11-30
**Purpose:** offline Wikipedia (`/wiki`), live web search (`/web`) and local file tools (`/read`, `/write`, `/edit`, `/ls`, `/find`, `/info`, `/mkdir`) for Jan, powered by Ollama — plus the exact steps to change, test and repair it.

---

## 1. What this setup can do

- Answer normal chat from the model's own knowledge.
- `/web QUERY` — search the live web with the keyless Exa MCP endpoint and answer with citations.
- Jan agents keep their built-in `web_search` / `web_fetch` tools during normal chat, so agent mode can browse.
- `/wiki TOPIC` — search the offline Kiwix Wikipedia archive and answer from the article, citing its `Source:` URL.
- `/read`, `/ls`, `/find`, `/info`, `/mkdir` — inspect and manage files under `~/AI-Workspace`.
- `/write REQUEST` — ask the model to generate a whole file and save it.
- `/edit PATH` (change on following lines) — read a file, rewrite it with the change, keep a `.bak` backup.
- Ask questions *about* a Wikipedia page, including its section outline (e.g. "how many subtopics …").
- Quickshell sidebar AI chat can use the same Wikipedia lookup directly (context injection, no tools).

The key design decision: **MCP and file tools are never left to the model.** A proxy reads the user message itself. No slash command → MCP tool definitions are stripped, except Jan's own `web_search` / `web_fetch`, which are passed through so agent mode can use the web. Slash command → the proxy performs the action and returns the result, using the model only for prose/code generation.

---

## 2. Folder map

### Moved / created (this is the place to edit)

```
~/Projects/local-ai/
├── guide.md                         ← this file
├── scripts/
│   ├── tool_gate_proxy.py           ← slash-command gate (port 11435)
│   ├── web_search.py                ← keyless live web search (Exa MCP)
│   ├── wikipedia_lookup.py          ← Kiwix search / article extraction
│   ├── kiwix_mcp_server.py          ← MCP server: search_wikipedia
│   ├── file_mcp_server.py           ← MCP server: read/write/edit/ls/find/info/mkdir
│   └── show-installed-ollama-models.sh
├── systemd/
│   └── ollama-tool-gate.service     ← real unit file (symlinked into systemd)
└── jan-config/                     ← SNAPSHOT COPIES ONLY (not live config)
    ├── settings.json
    ├── mcp_config.json
    ├── jan-assistant.json
    └── lfm2-tools-assistant.json
```

### Live locations that must stay where they are

| What | Path |
|---|---|
| Jan live config | `~/.var/app/ai.jan.Jan/data/Jan/data/` |
| Jan settings (model provider, approvals) | `…/data/settings.json` |
| Jan MCP servers | `…/data/mcp_config.json` |
| Jan assistant prompts | `…/data/assistants/jan/assistant.json`, `…/assistants/lfm2-tools/assistant.json` |
| Jan logs | `…/data/logs/app.log` |
| Service symlink | `~/.config/systemd/user/ollama-tool-gate.service` → `~/Projects/local-ai/systemd/ollama-tool-gate.service` |
| File workspace | `~/AI-Workspace` (override with `AGENT_WORKSPACE`) |
| Kiwix ZIM | `~/Downloads/Wikipedia/wikipedia_en_all_maxi_2026-08.zim` |
| Kiwix content id | `wikipedia_en_all_maxi_2026-08` |
| Quickshell edits | `~/.config/quickshell/ii/modules/common/Directories.qml`, `…/modules/ii/sidebarLeft/AiChat.qml`, `…/services/Ai.qml` |
| Cloud AI scripts (left in place) | `~/.config/quickshell/ii/scripts/ai/gemini-*.sh` |

`jan-config/` is a snapshot for reference and disaster recovery. Jan always reads the flatpak copies above; editing the snapshots changes nothing. Refresh them manually when you change live config.

---

## 3. Architecture

```
          Jan (Flatpak ai.jan.Jan)
      Ollama provider base_url
      http://localhost:11435/v1
                  │
                  ▼
        tool_gate_proxy.py  (127.0.0.1:11435)
                  │
      ┌───────────┴────────────┐
      │                        │
 no leading /command      leading /command
      │                        │
 keep web_search/web_fetch  run locally, return
 strip all other tools      assistant-shaped text
 forward to Ollama 11434          │
                      ┌───────────┼───────────────┐
                      │           │               │
           wikipedia_lookup.py  web_search.py   file operations
                      │           │            (~/AI-Workspace)
             kiwix-serve     Exa MCP (https)
             127.0.0.1:8181
                      │
       wikipedia_en_all_maxi_2026-08.zim
```

- Ollama listens on `127.0.0.1:11434`.
- The proxy listens on `127.0.0.1:11435` and is the only endpoint Jan should use.
- `kiwix-serve` is started automatically by `wikipedia_lookup.py` if port 8181 is closed. First start can take ~20 s because the ZIM is large (~127 GB).
- `/web` and Jan's native web tools call the public Exa MCP endpoint `https://mcp.exa.ai/mcp`; Exa's keyless mode needs no API key. Override with `EXA_MCP_URL` and set `EXA_API_KEY` only if you have one.
- The MCP servers (`files`, `kiwix-wikipedia`) are still registered in Jan so the tools exist for other clients / future use. They are **not needed** for slash commands, because the proxy handles those itself. You can disable them without breaking `/wiki` or the file commands.

---

## 4. Slash command reference

| Command | Example | Behaviour |
|---|---|---|
| `/wiki TOPIC` | `/wiki black hole` | Searches Kiwix, answers from the article, appends `Source: <URL>` |
| `/wiki TOPIC` + question lines | `/wiki Primordial black holes`⏎`how many subtopics are there` | First line is the article; the rest is the question |
| `/web QUERY` (alias `/search`) | `/web latest fedora release` | Live web search via Exa MCP; answers with inline citations and a Sources list |
| `/read PATH` | `/read python.py` | Prints the file |
| `/write REQUEST` | `/write a shell script backup.sh that tars Documents into /tmp` | Generates content and saves it |
| `/edit PATH` + instruction lines | `/edit python.py`⏎`Add comments explaining every step.` | Reads, rewrites, saves `python.py.bak` |
| `/ls [PATH]` | `/ls` | Lists a directory (default: workspace root) |
| `/find [PATTERN]` | `/find *.py` | Recursive search from the workspace root |
| `/info PATH` | `/info python.py` | Type, size, mtime, mode |
| `/mkdir PATH` | `/mkdir projects/demo` | Creates directories |

Missing arguments return a short usage line. Relative paths resolve under `AGENT_WORKSPACE` (default `~/AI-Workspace`).

---

## 5. Editing the gate proxy

File: `~/Projects/local-ai/scripts/tool_gate_proxy.py`

### Request flow

1. `Proxy._forward()` reads the JSON body of `POST /v1/chat/completions`.
2. It finds the last user message and calls `parse_command()`.
3. If there is a command and this is the first round (`rounds_after(...) == 0`), it calls `run_internal(info, model)` and returns a normal assistant response (streaming or not).
4. Otherwise it calls `filter_payload()`: no command → `tools`/`tool_choice` are removed; command not intercepted (e.g. Jan's title-generation request) → only the allowed tool is kept and `tool_choice` is forced.
5. Everything else is proxied to `127.0.0.1:11434` chunk by chunk.

### Function map

| Function | Role |
|---|---|
| `COMMANDS` | maps command → tool names (used by the legacy tool path) |
| `parse_command(text)` | splits `/cmd args` into `info` fields (`path`, `pattern`, `topic`, `question`, `request`, `filename`, `instruction`) |
| `run_internal(info, model)` | the real dispatcher for every command |
| `file_action(command, info)` | `read`, `ls`, `find`, `info`, `mkdir` |
| `wiki_answer(info, model)` | lookup + summary + `Source:` + optional section outline |
| `web_answer(info, model)` | live Exa search + optional page fetch + summary + Sources |
| `WEB_TOOLS` | `web_search` / `web_fetch`, the only tools passed through in normal chat |
| `workspace_path(path)` | resolves relative paths under `AGENT_WORKSPACE` |
| `ask_model(...)` | non-streaming call to Ollama used for prose/code generation |
| `USAGE` | per-command help text |
| `directive_for`, `rewrite_user`, `filter_payload` | fallback path for requests that are not intercepted |

### Add a new command (recipe)

Example: `/grep PATTERN`.

1. Add `"grep": ("grep",)` to `COMMANDS` (only needed for the fallback tool path).
2. Add a `parse_command` branch that fills `info["pattern"]` (and `info["path"]` if needed).
3. Add a `USAGE["grep"]` entry.
4. Add the handler in `run_internal` (or extend `file_action`).
5. Restart the service: `systemctl --user restart ollama-tool-gate.service`.
6. Test with a direct request (section 10).
7. Update this guide's command table.

No change is needed in Jan, MCP config, or the model prompt for a command that is fully handled by the proxy.

### Notes

- The proxy intentionally ignores `/v1/models` and other endpoints; it only intercepts chat completions.
- Jan's title-generation request contains the word "title" in the system prompt and is deliberately excluded from interception.
- Normal chat keeps only `web_search` / `web_fetch` from Jan's `tools` array and sets `tool_choice` to `auto`; every other tool is removed. Title generation never receives web tools.
- `max_tokens` is supported by `ask_model`; `/wiki` and `/web` ask for up to 900 tokens.
- Responses are OpenAI-shaped, so any OpenAI-compatible client can use port 11435.

---

## 6. Wikipedia lookup internals

File: `~/Projects/local-ai/scripts/wikipedia_lookup.py`

### Pipeline

1. `ensure_server()` — probes `http://127.0.0.1:8181`, starts `kiwix-serve` with the ZIM if needed.
2. `split_topic(text)` — two-line input: first line is the topic, rest is the question.
3. `topic_candidates(topic)` — strips question wording (`what is`, `tell me`), extracts the entity after "page of / article about", and trims leading words, producing several title guesses.
4. `direct_article(candidate)` — fetches `/content/<id>/A/<Title>`, follows HTTP redirects **and** meta-refresh stubs (up to 3), and remembers `#fragment`.
5. `search_links()` + `relevance()` — fallback search, with exact/prefix/contains scoring and penalties for `Category:`, `Portal:`, `(disambiguation)` and low-value titles.
6. `build_result()` — parses the HTML into heading/prose/list blocks, returns:
   - `title`, `url`, `text` (Markdown with `##` headings)
   - `intro`, `sections` (level, title, anchor, text), `images`
   - a `strip_tags()` fallback for unusual pages
7. `context_for(result, question)` — builds the model context: intro + section outline **with a heading count** + the two most relevant section bodies, capped at ~5600 chars.

### Return shape

```json
{
  "results": [{"title": "...", "url": "...", "text": "...", "intro": "...",
               "sections": [{"level": 2, "title": "Formation", "anchor": "...", "text": "..."}],
               "images": ["..."]}],
  "topic": "...",
  "question": "..."
}
```

### CLI

```bash
python3 ~/Projects/local-ai/scripts/wikipedia_lookup.py "what is operation paul bunyan"
```

Prints JSON. The Quickshell sidebar uses exactly this interface.

### Tuning relevance

- `LOW_VALUE_TITLES`, the `disambiguation` penalty and namespace penalties live in `relevance()`.
- `BOILERPLATE_SECTIONS` controls which headings are hidden from the outline.
- `EXCERPT_CHARS` caps the full rendered text; `context_for(budget=...)` caps what the model reads.
- Add a special case in `topic_candidates()` if a query shape keeps selecting the wrong article.

---

## 6b. Live web search (`/web`)

File: `~/Projects/local-ai/scripts/web_search.py`

- Speaks MCP (Streamable HTTP) to the public Exa endpoint `https://mcp.exa.ai/mcp`; Exa's keyless mode means **no API key is required**.
- `search(query, count)` calls `web_search_exa`; `fetch(urls)` calls `web_fetch_exa`; `lookup()` combines them; `context_for()` builds a compact, budgeted context for the model.
- `web_answer()` in the proxy runs the lookup, asks the model to summarise with inline citations, and appends a `Sources:` list.
- Environment overrides: `EXA_MCP_URL`, `EXA_API_KEY` (optional), `WEB_SEARCH_TIMEOUT` (default 40 s per request).
- Jan's own tools are named exactly `web_search` and `web_fetch`. The proxy passes those two through in normal chat, so Jan agent mode can browse even though MCP file tools stay blocked.

```bash
python3 ~/Projects/local-ai/scripts/web_search.py "latest fedora release" --count 3 --fetch 1
python3 ~/Projects/local-ai/scripts/web_search.py --json "python 3.15 release"
```

The first command prints readable context plus sources; `--json` returns `{query, results, fetched, sources}`.

---

## 7. MCP servers

### `file_mcp_server.py`

Tools: `read`, `write`, `edit`, `ls`, `find`, `info`, `mkdir`.

- Workspace: `AGENT_WORKSPACE` env var, default `~/AI-Workspace`.
- Relative paths resolve inside the workspace; absolute paths are allowed.
- `write`/`edit` strip a surrounding Markdown fence and normalise literal `\n` when the content has no real newlines.
- `edit` copies the old file to `<file>.bak` before writing.
- Errors come back as `isError: true` instead of crashing the server.

### `kiwix_mcp_server.py`

Single tool: `search_wikipedia(query)`. Output is Markdown with `Source:` and `Cite as:` lines plus up to two images.

### Registering a server in Jan

Edit `~/.var/app/ai.jan.Jan/data/Jan/data/mcp_config.json` **while Jan is closed**:

```json
"files": {
  "command": "/usr/bin/flatpak-spawn",
  "args": ["--host", "/usr/bin/python3",
           "/home/naveen/Projects/local-ai/scripts/file_mcp_server.py"],
  "env": {"PYTHONUNBUFFERED": "1", "AGENT_WORKSPACE": "/home/naveen/AI-Workspace"},
  "type": "stdio",
  "active": true
}
```

The `flatpak-spawn --host` wrapper is required because Jan runs inside Flatpak and must start the host's Python. Afterwards, approve the server in Jan (`tool-approval` → `approvedServers`) or through the UI.

To disable a server, set `"active": false` — do not delete the entry unless you also remove its approval.

---

## 8. Jan configuration

Live files are under `~/.var/app/ai.jan.Jan/data/Jan/data/`.

### Ollama endpoint (critical)

`settings.json` → `model-provider` → provider `Ollama`:

- `base_url` must be `http://localhost:11435/v1`
- the matching setting (`key: "base-url"`) in `settings[].controller_props.value` must be the same string

If it points at `11434`, Jan talks to Ollama directly: slash commands still reach the model as literal text and no tool gating happens.

### Approvals and tools

- `tool-approval` → `state.approvedServers` should contain `files` and `kiwix-wikipedia`.
- `tool-availability` → `state.disabledTools` is `[]`.
- `mcpSettings.toolCallTimeoutSeconds` is `60`.
- `setting-web-search` → `state.webSearchEnabled` must be `true`. Provider `exa` is keyless (Jan calls `https://mcp.exa.ai/mcp`); an API key is optional.
- Web search is a built-in Jan tool, not an MCP server, so it does **not** appear in `mcp_config.json` or need server approval.

### Assistant prompts

- `assistants/jan/assistant.json` → `instructions`
- `assistants/lfm2-tools/assistant.json` → `instructions`

Current behaviour: answer normal questions with a direct answer plus useful detail; slash commands are listed; `/wiki` may only use the supplied excerpts; no tool talk in normal chat. Do not add a literal `{{current_date}}` placeholder — Jan does not always expand it and small models echo the text.

### Editing safely

1. Close Jan: `flatpak kill ai.jan.Jan`
2. Edit the JSON.
3. Copy the result into `~/Projects/local-ai/jan-config/` if you want a durable snapshot.
4. Relaunch: `flatpak run ai.jan.Jan`
5. Check `logs/app.log` for `MCP server … initialized successfully`.

Jan rewrites its settings on change, not only on exit, so avoid editing `settings.json` while it is running.

---

## 9. Quickshell integration

- `modules/common/Directories.qml` defines:

  ```qml
  property string localAiPath: FileUtils.trimFileProtocol(`${Directories.home}/Projects/local-ai`)
  ```

- `modules/ii/sidebarLeft/AiChat.qml` runs:
  `python3 <localAiPath>/scripts/wikipedia_lookup.py <query>` and injects the returned text as chat context. This is separate from Jan: no tools, no proxy.
- `services/Ai.qml` runs `<localAiPath>/scripts/show-installed-ollama-models.sh` to populate the model list.
- The Gemini scripts (`gemini-translate.sh`, `gemini-categorize-wallpaper.sh`) are cloud services and stay in the quickshell repo.
- `~/.config/illogical-impulse/installed_listfile` still lists the old `scripts/ai/show-installed-ollama-models.sh` path. That file is only the installer manifest; a quickshell update may recreate the script there, but the QML now uses `localAiPath`, so the recreated copy is ignored. You can delete it if it appears.

If the project folder is ever moved, update `localAiPath` and the systemd symlink.

---

## 10. Operations and health checks

### Service

```bash
systemctl --user status ollama-tool-gate.service
systemctl --user restart ollama-tool-gate.service   # after editing the proxy
journalctl --user -u ollama-tool-gate.service -f    # live command log
```

After changing the unit file (or its symlink target): `systemctl --user daemon-reload`.

### Ports

```bash
ss -ltnp | grep -E '11434|11435|8181'
```

- `11434` ollama
- `11435` proxy
- `8181` kiwix-serve

If 11435 is occupied by an old process, kill that PID and restart the service. Avoid `pkill -f tool_gate_proxy.py` — the pattern can match and kill the invoking shell.

### Quick proxy test

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:11435/v1/models
# expect 200
```

### End-to-end test (no Jan needed)

```bash
python3 - <<'PY'
import json, urllib.request
def ask(user, stream=False):
    body = {"model": "lfm2.5-tools:latest", "stream": stream,
            "messages": [{"role": "user", "content": user}]}
    req = urllib.request.Request(
        "http://127.0.0.1:11435/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    data = json.load(urllib.request.urlopen(req, timeout=900))
    return data["choices"][0]["message"].get("content") or ""
print(ask("/wiki black hole")[:400])
print(ask("/web latest fedora release")[:400])
print(ask("/read python.py")[:200])
print(ask("/ls")[:200])
PY
```

Expected: `/wiki` ends with `Source: http://127.0.0.1:8181/...`; `/web` cites live URLs and lists Sources; file commands print real data.

### Negative test (must never call a tool)

Send `"what is in python.py?"` or `"save this as hello.py"` with `"tools": [...]` in the body. The proxy strips the tools, and the response should be ordinary prose with no `tool_calls`.

### Kiwix

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8181/
ls -lh ~/Downloads/Wikipedia/wikipedia_en_all_maxi_2026-08.zim
```

The first `/wiki` after a reboot may take ~20 s while `kiwix-serve` starts.

### Ollama

```bash
ollama list
curl -s http://127.0.0.1:11434/api/tags | head -c 200
```

---

## 11. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `/read` answered in prose instead of showing a file | Jan is pointed at `:11434`, or the proxy is down. Check `base_url` and `systemctl --user status ollama-tool-gate.service`. |
| Jan agent says it has no internet / never calls web search | Jan's `web_search` / `web_fetch` were being stripped by the proxy. The proxy now keeps those two in normal chat; restart `ollama-tool-gate.service` and confirm `tools` contains `web_search` in the request. |
| `/web` returns `Web search failed` | Check internet access to `https://mcp.exa.ai/mcp`; set `WEB_SEARCH_TIMEOUT` higher or `EXA_MCP_URL` to another MCP endpoint. |
| `/web` answers but cites nothing | The model ignored the citation instruction; the `Sources:` list is appended by the proxy regardless. |
| Jan never calls any tool for normal messages | Expected by design. Commands are handled by the proxy; normal chat has no tools. |
| `Wikipedia lookup failed: No matching …` | Try an exact article title or fewer words. Check kiwix-serve and the ZIM path. |
| Wrong Wikipedia article chosen | Improve the query with the full title; adjust `relevance()` penalties or `topic_candidates()` in `wikipedia_lookup.py`. |
| `/wiki` slow on first use | `kiwix-serve` cold start (~20 s on this archive). Subsequent calls are fast. |
| `/wiki` answer misses sections | Ask about them explicitly (`… sections`, `… outline`, `how many subtopics`). The proxy appends the real outline for such questions. |
| Answers feel short | The 1.2B model limits detail. `/wiki` answers are grounded; normal chat benefits from a larger model (see §12). Check that the assistant prompt still asks for detail. |
| `/write` saved literal `\n` | The proxy normalises literal escapes when there are no real newlines; verify `strip_fence()` in `file_mcp_server.py` and regenerate. |
| `/edit` changed the wrong thing | It rewrites the whole file. Restore from `<file>.bak` and give a more specific instruction. |
| Jan MCP server fails to start | Check `flatpak-spawn --host /usr/bin/python3 <script>` manually; confirm script paths in `mcp_config.json` and read `logs/app.log`. |
| Jan ignores new config | Jan was running while you edited. Close it, re-apply, relaunch. |
| Port 11435 already in use | `ss -ltnp \| grep 11435`, kill the PID, `systemctl --user restart ollama-tool-gate.service`. |
| `ai on` fails: `Unit ollama-tool-gate.service not found` | The unit symlink is missing. Recreate it: `ln -sfn ~/Projects/local-ai/systemd/ollama-tool-gate.service ~/.config/systemd/user/ollama-tool-gate.service && systemctl --user daemon-reload`. |
| `ai status` shows an empty "loaded models" list | Fixed 2026-11-30: the status helper used shell-conflicting single quotes in its Python one-liner. |

---

## 12. Known limitations and possible next steps

- **Model knowledge.** `lfm2.5-tools:latest` is 1.2B parameters. Normal chat can be shallow or factually loose (e.g. it calls rajma "red lentils"). `/wiki` avoids this by grounding answers in the archive.
- **Better chat model.** Because the proxy handles all commands itself, the selected model no longer needs tool support. `qwen2.5:3b-instruct` (already installed) gives richer normal answers; it is slower. Switch in Jan's model selector — no config edits needed.
- **Context budget.** `context_for()` sends ~5600 chars (~1400 tokens). Ollama's default `num_ctx` is 4096 tokens, so there is room, but do not raise the budget blindly.
- **Search heuristics.** Kiwix ranking is title-based; unusual questions may still need an explicit title. `topic_candidates()` is the place to add patterns.
- **Whole-file edits.** `/edit` regenerates the entire file; for large files a diff-based approach would be safer.
- **No auth.** The proxy binds to `127.0.0.1` only; do not expose port 11435.
- **Ideas:** `/grep`, `/run` (execute a script), `/append`, per-command model choice, section-level `/wiki` output, OpenCode pointing at 11435.

---

## 13. Changelog — work completed 2026-11-18/19

- Replaced prompt-based tool gating with a deterministic proxy: no tools without a slash command.
- Moved all command handling into the proxy (`/wiki`, `/read`, `/write`, `/edit`, `/ls`, `/find`, `/info`, `/mkdir`), including streaming and non-streaming responses.
- Wrote the 7-tool file MCP server and the single-tool Kiwix MCP server.
- Rewrote the Wikipedia lookup:
  - follows HTTP and meta-refresh redirects, extracts redirected sections
  - handles plurals and natural-language topics
  - keeps headings, builds intro/outline/section context
  - penalises disambiguation, portal and category pages
- Made `/wiki` answer in detail and append the article outline for structure questions.
- Updated Jan: Ollama base URL → `:11435`, `files` server added, old `filesystem` server disabled, approvals and timeout set, prompts rewritten for detail.
- Added the `ollama-tool-gate` user service and made it start at login.
- Moved the AI scripts, unit and config snapshots to `~/Projects/local-ai`; updated the systemd symlink, Jan MCP paths and the three Quickshell references.
- Adjusted prompts to remove the `{{current_date}}` line that small models echoed.

---

## 14. One-minute recovery card

```bash
# proxy down
systemctl --user restart ollama-tool-gate.service
journalctl --user -u ollama-tool-gate.service -n 20 --no-pager

# Jan misbehaving
flatpak kill ai.jan.Jan
# check base_url is http://localhost:11435/v1 in settings.json
flatpak run ai.jan.Jan

# kiwix not responding
ss -ltnp | grep 8181
python3 ~/Projects/local-ai/scripts/wikipedia_lookup.py "linux"

# restore config snapshot (compare first, then copy)
diff ~/.var/app/ai.jan.Jan/data/Jan/data/mcp_config.json \
     ~/Projects/local-ai/jan-config/mcp_config.json
```

Keep this guide next to the scripts and update it whenever a command, path or config key changes.

---

## 15. On-demand switch — what uses RAM/CPU

`scripts/ai-switch.sh` (symlinked to `~/.local/bin/ai`) starts and stops the stack so nothing idles in the background:

```bash
ai on                 # start ollama + gate proxy, preload lfm2.5-tools (10m keep-alive)
ai ask "question"     # one request through the proxy (starts the stack if needed)
ai once "question"    # request, then stop everything and free RAM
ai chat               # interactive; /off or Ctrl-D stops everything
ai status             # services, loaded models, process RSS, free RAM
ai off                # unload models, stop kiwix + proxy + ollama
ai                    # toggle
```

Environment: `AI_MODEL`, `AI_KEEP_ALIVE`, `AI_WIKI=1` (start kiwix in `on`).

To make it truly on-demand, disable login autostart once:

```bash
systemctl --user disable ollama.service ollama-tool-gate.service
```

Jan's own `llamacpp` models do not need these services. Jan's **Ollama provider** (`:11435`) does — run `ai on` before using it.

### Measured cost on this laptop (i3-1005G1, 7.5 GiB RAM)

| Component | RAM | CPU / time |
|---|---|---|
| `ollama serve` idle | 30–45 MiB RSS (~200 MiB cgroup incl. cache) | negligible |
| `llama-server` 1.2B Q4 (`lfm2.5-tools`) | **~810 MiB** @4k ctx, ~860 MiB @8k | ~31 tok/s; 6–11 s cold load |
| `llama-server` 3B Q4 (`qwen2.5:3b`) | **~2.0 GiB** @4k ctx | slower, 2 cores saturated |
| `tool_gate_proxy.py` | ~20 MiB | negligible |
| `kiwix-serve` | ~30 MiB idle → ~350 MiB after an article | ~17 s cold start; mostly file-backed/reclaimable |
| Jan GUI idle | **~0.9 GiB** cgroup (Jan 180 + WebKit 320 + network 70 + worker 50 + 2 MCP servers ~35) | ~5 s startup |
| Jan 4B `llamacpp` model | **+4.2 GiB** @8k ctx (scope 4.9 GiB) | ~47 s load on 2 cores |
| MCP servers (`files`, `kiwix`) | ~35 MiB total, only while Jan is open | — |

Other notes:

- Ollama unloads the model itself after `keep_alive`; `ai off` unloads immediately and stops the servers.
- Model files stay in page cache after unload. `free`'s *available* is the real number; page cache is reclaimed on demand.
- Disk (not RAM): Kiwix ZIM 119 GB, Ollama models 6.9 GB, Jan models 2.9 GB.
- Stopping Jan frees ~0.9 GiB before any model is even loaded — terminal-only use avoids that entirely.
- Ollama loads one model per request; `ai off` unloads every model listed by `/api/ps`.

