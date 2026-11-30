#!/usr/bin/env bash

# Prints the names of installed Ollama models as a JSON array.
# Exits non-zero when Ollama isn't reachable so the caller can retry later.

# `ollama` is often installed in ~/.local/bin, which may not be in PATH
# for processes started by the compositor.
ollama_bin="$(command -v ollama 2>/dev/null)"
if [ -z "$ollama_bin" ] && [ -x "$HOME/.local/bin/ollama" ]; then
    ollama_bin="$HOME/.local/bin/ollama"
fi

if [ -z "$ollama_bin" ]; then
    exit 1
fi

# Fails (non-zero) when the Ollama daemon isn't running
if ! list_output="$("$ollama_bin" list 2>/dev/null)"; then
    exit 1
fi

# Skip the header line
model_names="$(printf '%s\n' "$list_output" | tail -n +2 | awk 'NF {print $1}')"

# Build the JSON array
json_array="["
first=1
while IFS= read -r name; do
    [ -z "$name" ] && continue
    [ "$first" -eq 1 ] || json_array+=","
    first=0
    json_array+="\"${name//\"/\\\"}\""
done <<< "$model_names"
json_array+="]"

printf '%s\n' "$json_array"
