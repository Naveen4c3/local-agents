#!/usr/bin/env bash
# ai-switch.sh - on-demand local AI stack controller
#
# Commands:
#   ai on                 start Ollama + tool-gate + Kiwix + preload model
#   ai off                unload models and stop stack
#   ai status             show stack status and RAM
#   ai ask "text"         one request; keep stack running
#   ai once "text"        one request; shut down afterwards
#   ai chat               interactive chat; /off exits and shuts down
#   ai                   toggle stack
#
# Environment:
#   AI_MODEL       default: lfm2.5-tools:latest
#   AI_KEEP_ALIVE  default: 10m
#   AI_ZIM         optional explicit ZIM path
#
# Services:
#   Ollama:    11434
#   Tool-gate: 11435
#   Kiwix:     8181

set -uo pipefail

MODEL="${AI_MODEL:-lfm2.5-tools:latest}"
KEEP_ALIVE="${AI_KEEP_ALIVE:-10m}"
OLLAMA="http://127.0.0.1:11434"
PROXY="http://127.0.0.1:11435"
KIWIX_PORT=8181

RUNTIME="${XDG_RUNTIME_DIR:-/tmp}"
KIWIX_PIDFILE="$RUNTIME/ai-switch-kiwix.pid"

say()  { printf '%s\n' "$*" >&2; }
out()  { printf '%s\n' "$*"; }
die()  { say "error: $*"; exit 1; }

port_open() {
    (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null
}

wait_port() {
    local port=$1 tries=${2:-150} i
    for ((i=0; i<tries; i++)); do
        port_open "$port" && return 0
        sleep 0.2
    done
    return 1
}

ollama_up() {
    curl -fsS --max-time 2 "$OLLAMA/api/version" >/dev/null 2>&1
}

proxy_up() {
    curl -fsS --max-time 2 "$PROXY/v1/models" >/dev/null 2>&1
}

kiwix_up() {
    port_open "$KIWIX_PORT"
}

jan_running() {
    pgrep -x Jan >/dev/null 2>&1 ||
        systemctl --user list-units --type=scope --no-legend 2>/dev/null |
        grep -q 'ai\.jan\.Jan'
}

# ---------------------------------------------------------------- preload

preload() {
    curl -fsS --max-time 900 "$OLLAMA/api/generate" \
        -d "$(python3 -c 'import json,sys; print(json.dumps({"model":sys.argv[1],"prompt":"","stream":False,"keep_alive":sys.argv[2]}))' "$MODEL" "$KEEP_ALIVE")" \
        >/dev/null
}

model_loaded() {
    ollama_up || return 1

    curl -fsS --max-time 3 "$OLLAMA/api/ps" 2>/dev/null |
        MODEL="$MODEL" python3 -c '
import json, os, sys
ms = json.load(sys.stdin).get("models", [])
sys.exit(0 if any(m.get("name") == os.environ["MODEL"] for m in ms) else 1)
' 2>/dev/null
}

# ---------------------------------------------------------------- kiwix

find_zim() {
    if [ -n "${AI_ZIM:-}" ] && [ -f "$AI_ZIM" ]; then
        printf '%s\n' "$AI_ZIM"
        return 0
    fi

    find "$HOME/Downloads/Wikipedia" -maxdepth 1 -type f \
        -name '*.zim' -print 2>/dev/null | sort | head -1
}

start_kiwix() {
    if kiwix_up; then
        say "Kiwix already running on port $KIWIX_PORT."
        return 0
    fi

    command -v kiwix-serve >/dev/null 2>&1 ||
        die "kiwix-serve not installed"

    local zim
    zim="$(find_zim)"

    [ -n "$zim" ] && [ -f "$zim" ] ||
        die "no ZIM file found; set AI_ZIM or put it in ~/Downloads/Wikipedia"

    say "Starting Kiwix..."
    nohup kiwix-serve --address=127.0.0.1 \
        --port="$KIWIX_PORT" "$zim" \
        >/dev/null 2>&1 &

    local pid=$!
    printf '%s\n' "$pid" > "$KIWIX_PIDFILE"

    wait_port "$KIWIX_PORT" 150 ||
        die "Kiwix failed to start"

    say "Kiwix ready on port $KIWIX_PORT."
}

stop_kiwix() {
    [ -f "$KIWIX_PIDFILE" ] || return 0

    local pid
    pid="$(cat "$KIWIX_PIDFILE" 2>/dev/null)"

    if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
        local cmd
        cmd="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)"

        if [[ "$cmd" == *kiwix-serve* ]] &&
           [[ "$cmd" == *"--port=$KIWIX_PORT"* ]]; then
            kill "$pid" 2>/dev/null || true

            for ((i=0; i<25; i++)); do
                kill -0 "$pid" 2>/dev/null || break
                sleep 0.2
            done

            kill -0 "$pid" 2>/dev/null &&
                kill -9 "$pid" 2>/dev/null || true

            say "Kiwix stopped."
        fi
    fi

    rm -f "$KIWIX_PIDFILE"
}

# ---------------------------------------------------------------- start

cmd_on() {
    jan_running && say "note: Jan is open; stopping the stack may interrupt its Ollama provider."

    if ! systemctl --user is-active --quiet ollama.service; then
        systemctl --user start ollama.service ||
            die "could not start ollama.service"
    fi

    wait_port 11434 150 ||
        die "Ollama failed to start"

    if ! systemctl --user is-active --quiet ollama-tool-gate.service; then
        systemctl --user start ollama-tool-gate.service ||
            die "could not start ollama-tool-gate.service"
    fi

    wait_port 11435 150 ||
        die "tool-gate failed to start"

    start_kiwix

    if model_loaded; then
        say "$MODEL already loaded."
        return 0
    fi

    say "Loading $MODEL (keep_alive $KEEP_ALIVE)..."
    local t0=$SECONDS

    preload || die "model failed to load"

    say "Model ready in $((SECONDS-t0))s."
    say "Use: ai ask \"...\" | ai chat | ai off"
}

# ---------------------------------------------------------------- stop

unload_models() {
    ollama_up || return 0

    local names
    names="$(curl -fsS --max-time 3 "$OLLAMA/api/ps" 2>/dev/null |
        python3 -c '
import sys,json
print("\n".join(m["name"] for m in json.load(sys.stdin).get("models",[])))
' 2>/dev/null || true)"

    while IFS= read -r m; do
        [ -n "$m" ] || continue

        curl -fsS --max-time 15 "$OLLAMA/api/generate" \
            -d "$(python3 -c 'import json,sys; print(json.dumps({"model":sys.argv[1],"prompt":"","keep_alive":0}))' "$m")" \
            >/dev/null 2>&1 &&
            say "Unloaded $m."
    done <<< "$names"
}

cmd_off() {
    unload_models
    stop_kiwix

    systemctl --user stop ollama-tool-gate.service 2>/dev/null || true
    systemctl --user stop ollama.service 2>/dev/null || true

    say "Stack stopped."
    show_ram
}

# ---------------------------------------------------------------- status

show_ram() {
    free -m | awk '/^Mem:/{printf "RAM: used %.0f MiB, available %.0f MiB\n", $3, $7}'
    free -m | awk '/^Swap:/{if ($3 > 0) printf "Swap: %.0f MiB in use\n", $3}'
}

unit_state() {
    local state
    state="$(systemctl --user is-active "$1" 2>/dev/null)"
    printf '%s' "${state:-inactive}"
}

cmd_status() {
    out "model     : $MODEL (keep_alive $KEEP_ALIVE)"
    out "ollama    : $(unit_state ollama.service) ($(port_open 11434 && echo up || echo down))"
    out "tool-gate : $(unit_state ollama-tool-gate.service) ($(port_open 11435 && echo up || echo down))"
    out "kiwix     : 8181 $(kiwix_up && echo up || echo down)"
    out ""

    if ollama_up; then
        out "loaded models:"
        curl -fsS --max-time 3 "$OLLAMA/api/ps" 2>/dev/null |
            python3 -c '
import sys,json
ms=json.load(sys.stdin).get("models",[])
if not ms:
    print("  (none)")
for m in ms:
    print("  %s  %.0f MiB  ctx=%s  expires=%s" % (m["name"], m["size"]/2**20, m.get("context_length"), m.get("expires_at","")))
' 2>/dev/null || true
    else
        out "loaded models: (Ollama is down)"
    fi

    out ""
    out "processes:"

    ps -eo rss,pcpu,args --sort=-rss |
        grep -E '[o]llama|[l]lama-server|[t]ool_gate_proxy|[k]iwix-serve|[f]ile_mcp_server|[k]iwix_mcp_server' |
        awk '{printf "  %7.1f MiB  %4s%%  %s\n", $1/1024, $2, substr($0, index($0,$3))}' |
        head -10 || true

    out ""
    show_ram
}

# ---------------------------------------------------------------- requests

ask_raw() {
    python3 - "$PROXY" "$MODEL" "$1" <<'PY'
import json, sys, urllib.request

proxy, model, text = sys.argv[1], sys.argv[2], sys.argv[3]

body = {
    "model": model,
    "messages": [{"role": "user", "content": text}],
    "stream": False
}

req = urllib.request.Request(
    proxy + "/v1/chat/completions",
    data=json.dumps(body).encode(),
    headers={"Content-Type": "application/json"},
)

try:
    with urllib.request.urlopen(req, timeout=900) as r:
        d = json.load(r)
    print(d["choices"][0]["message"].get("content") or "")
except Exception as e:
    sys.exit(f"request failed: {e}")
PY
}

cmd_ask() {
    local text="$*"
    [ -n "$text" ] || die 'usage: ai ask "your sentence"'

    cmd_on
    ask_raw "$text"
}

cmd_once() {
    local text="$*"
    [ -n "$text" ] || die 'usage: ai once "your sentence"'

    cmd_on

    local result rc
    result="$(ask_raw "$text")"
    rc=$?

    cmd_off

    printf '%s\n' "$result"
    return "$rc"
}

# ---------------------------------------------------------------- chat

cmd_chat() {
    cmd_on

    local line
    while IFS= read -r -p "ai> " line; do
        case "$line" in
            "")
                continue
                ;;
            /off|/bye|/quit|/exit|/stop)
                break
                ;;
            /status)
                cmd_status
                ;;
            /help)
                say "Commands: /off /bye /quit /exit /stop /status /help"
                say "Proxy commands: /web QUERY, /wiki TOPIC, /read PATH, /ls, /find, /info, /mkdir"
                ;;
            *)
                ask_raw "$line"
                ;;
        esac
    done

    say "Closing chat..."
    cmd_off
}

# ---------------------------------------------------------------- usage

usage() {
    cat <<'EOF'
Usage:
  ai on
  ai off
  ai status
  ai ask "text"
  ai web "query"
  ai once "text"
  ai chat
  ai

Chat commands:
  /off /bye /quit /exit /stop  exit and shut down
  /status                      show stack status
  /help                        show commands
EOF
}

# ---------------------------------------------------------------- main

case "${1:-toggle}" in
    on|start)
        cmd_on
        ;;
    off|stop)
        cmd_off
        ;;
    status)
        cmd_status
        ;;
    ask)
        shift
        cmd_ask "$@"
        ;;
    web)
        shift
        cmd_ask "/web $*"
        ;;
    once)
        shift
        cmd_once "$@"
        ;;
    chat)
        cmd_chat
        ;;
    toggle)
        if ollama_up || proxy_up || kiwix_up; then
            cmd_off
        else
            cmd_on
        fi
        ;;
    -h|--help|help)
        usage
        ;;
    *)
        usage
        exit 1
        ;;
esac
