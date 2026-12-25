#!/usr/bin/env bash
set -euo pipefail

HF_4B_URL="https://huggingface.co/Sulphate00/terminal-agent-v2-4b-gguf"
HF_9B_URL="https://huggingface.co/Sulphate00/terminal-agent-v2-9b-gguf"
MODEL_4B="${HF_4B_URL#https://}:Q4_K_M"
MODEL_9B="${HF_9B_URL#https://}:Q4_K_M"
MODEL_CHOICE=""
CUSTOM_MODEL="${AT_OLLAMA_MODEL:-}"
REPO_RAW="${AT_REPO_RAW:-https://raw.githubusercontent.com/CUE100/Terminal_agent/main}"
INSTALL_DIR="$HOME/.local/bin"
BIN_PATH="$INSTALL_DIR/at-agent"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
SKIP_OLLAMA=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --no-ollama) SKIP_OLLAMA=1 ;;
    --model)
      shift
      case "${1:-4b}" in
        1|4|4b|4B) MODEL_CHOICE="4b" ;;
        2|9|9b|9B) MODEL_CHOICE="9b" ;;
        3|both|BOTH|all|ALL) MODEL_CHOICE="both" ;;
        *) CUSTOM_MODEL="$1"; MODEL_CHOICE="custom" ;;
      esac
      ;;
    -h|--help)
      echo "Usage: ./install.sh [--model 4b|9b|both|<ollama-tag>] [--no-ollama]"
      exit 0
      ;;
  esac
  shift
done

pull_or_import_model() {
  local target_model="$1"
  local tier="$2"
  if ollama list 2>/dev/null | grep -qi "^${target_model}[[:space:]]"; then
    echo "  [2/3] ✓ Model ($target_model) already in Ollama — skipping download."
    return 0
  fi
  local local_gguf=""
  for c in \
    "$HOME/trajectory/models-v2/gguf"/*-"${tier}"-*.gguf \
    "${SCRIPT_DIR:-/nonexistent}"/*at-agent*"${tier}"*.gguf \
    "${SCRIPT_DIR:-/nonexistent}"/*terminal-agent*"${tier}"*.gguf \
    "$HOME/Downloads"/*at-agent*"${tier}"*.gguf \
    "$HOME/Desktop"/*at-agent*"${tier}"*.gguf \
    "$HOME/.cache/huggingface/hub"/models--*terminal*agent*/snapshots/*/*.gguf; do
    [ -f "$c" ] && local_gguf="$c" && break
  done
  if [ -n "$local_gguf" ]; then
    echo "  [2/3] ✓ Found local GGUF ($(basename "$local_gguf")) — importing into Ollama as $target_model..."
    local tmp_mf
    tmp_mf="$(mktemp)"
    printf 'FROM %s\nPARAMETER temperature 0\n' "$local_gguf" > "$tmp_mf"
    ollama create "$target_model" -f "$tmp_mf"
    rm -f "$tmp_mf"
  else
    echo "  [2/3] Downloading model $target_model..."
    ollama pull "$target_model"
  fi
}

set_default_model_in_config() {
  local active_model="$1"
  python3 - "$active_model" <<'PY_EOF'
import json, sys
from pathlib import Path

model = sys.argv[1]
cfg_dir = Path.home() / ".at-agent"
cfg_file = cfg_dir / "config.json"
cfg = {"thinking": True}
if cfg_file.exists():
    try:
        cfg.update(json.loads(cfg_file.read_text(encoding="utf-8")))
    except Exception:
        pass
cfg["model"] = model
cfg_dir.mkdir(parents=True, exist_ok=True)
cfg_file.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
PY_EOF
}

echo ""
echo "  @ at-agent v2 — local, safety-first macOS terminal assistant (4B & 9B)"
echo ""

if ! command -v python3 >/dev/null 2>&1; then
  echo "  ✕ python3 is required."
  exit 1
fi

ACTIVE_MODEL="$MODEL_4B"

if [ "$SKIP_OLLAMA" -eq 0 ]; then
  if [ -z "$MODEL_CHOICE" ]; then
    if [ -n "$CUSTOM_MODEL" ]; then
      MODEL_CHOICE="custom"
    elif [ -r /dev/tty ]; then
      echo "  Choose which model(s) to download:"
      echo "    1) 4B   (~2.7 GB) — Default · 0.92 v5 score · fast everyday use"
      echo "    2) 9B   (5.83 GB) — Pro tier · 0.83 v5 score · heavier reasoning"
      echo "    3) Both (~8.5 GB) — Install 4B + 9B (swap anytime with /model)"
      echo ""
      printf "  Select [1/2/3] (default: 1): " > /dev/tty
      IFS= read -r raw_choice < /dev/tty || raw_choice="1"
      case "${raw_choice:-1}" in
        2|9|9b|9B) MODEL_CHOICE="9b" ;;
        3|both|BOTH|all|ALL) MODEL_CHOICE="both" ;;
        *) MODEL_CHOICE="4b" ;;
      esac
      echo ""
    else
      MODEL_CHOICE="4b"
    fi
  fi

  if ! command -v ollama >/dev/null 2>&1; then
    echo "  [1/3] Installing Ollama via Homebrew..."
    if command -v brew >/dev/null 2>&1; then
      HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ENV_HINTS=1 brew install --cask ollama --quiet
    else
      echo "        Install Ollama from ollama.com and re-run."
      exit 1
    fi
  else
    echo "  [1/3] ✓ Ollama already installed."
  fi

  if ! ollama list >/dev/null 2>&1; then
    [ -d "/Applications/Ollama.app" ] && open -gja Ollama >/dev/null 2>&1 || true
    for _ in $(seq 1 15); do
      ollama list >/dev/null 2>&1 && break
      sleep 0.5
    done
  fi

  case "$MODEL_CHOICE" in
    4b)
      pull_or_import_model "$MODEL_4B" "4b"
      ACTIVE_MODEL="$MODEL_4B"
      ;;
    9b)
      pull_or_import_model "$MODEL_9B" "9b"
      ACTIVE_MODEL="$MODEL_9B"
      ;;
    both)
      pull_or_import_model "$MODEL_4B" "4b"
      pull_or_import_model "$MODEL_9B" "9b"
      ACTIVE_MODEL="$MODEL_4B"
      ;;
    custom)
      pull_or_import_model "$CUSTOM_MODEL" "$CUSTOM_MODEL"
      ACTIVE_MODEL="$CUSTOM_MODEL"
      ;;
  esac
  set_default_model_in_config "$ACTIVE_MODEL"
else
  echo "  [1/3] ○ Skipped Ollama check (--no-ollama)."
  echo "  [2/3] ○ Skipped model download (--no-ollama)."
fi

echo "  [3/3] Installing at-agent and configuring @ in ~/.zshrc..."
mkdir -p "$INSTALL_DIR"
if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/at_agent.py" ]; then
  cp "$SCRIPT_DIR/at_agent.py" "$BIN_PATH"
else
  curl -fsSL "$REPO_RAW/at_agent.py" -o "$BIN_PATH"
fi
chmod +x "$BIN_PATH"

RC_FILE="$HOME/.zshrc"
touch "$RC_FILE"
if ! grep -qF "# >>> at-agent >>>" "$RC_FILE" 2>/dev/null; then
  cat >> "$RC_FILE" <<'ZSH_EOF'

# >>> at-agent >>>
export PATH="$HOME/.local/bin:$PATH"
_at_agent() { "$HOME/.local/bin/at-agent" "$@"; }
alias @='noglob _at_agent'
command_not_found_handler() {
  if [[ "$1" == @* ]]; then
    local first="${1#@}"
    shift
    "$HOME/.local/bin/at-agent" ${first:+"$first"} "$@"
    return $?
  fi
  print -u2 "zsh: command not found: $1"
  return 127
}
# <<< at-agent <<<
ZSH_EOF
fi

echo ""
echo "  ╭─ Ready (at-agent v2) ───────────────────────────────────────╮"
echo "  │ 1. Run:   source ~/.zshrc   (or open a new Terminal tab)    │"
echo "  │ 2. Try:   @ list files in Downloads                         │"
echo "  │ 3. Swap:  /model 4b   or   /model 9b   inside @             │"
echo "  │ 4. Safe:  Moves & deletes ALWAYS ask [y/N] before running.  │"
echo "  ╰─────────────────────────────────────────────────────────────╯"
echo ""
