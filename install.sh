#!/usr/bin/env bash
set -euo pipefail

HF_4B_URL="https://huggingface.co/Sulphate00/terminal-agent-v2-4b-gguf"
HF_9B_URL="https://huggingface.co/Sulphate00/terminal-agent-v2-9b-gguf"
MODEL_4B="${HF_4B_URL#https://}:Q4_K_M"
MODEL_9B="${HF_9B_URL#https://}:Q4_K_M"
MODEL="${AT_OLLAMA_MODEL:-$MODEL_4B}"
MODEL_TIER="4b"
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
        4b|4B) MODEL="$MODEL_4B"; MODEL_TIER="4b" ;;
        9b|9B) MODEL="$MODEL_9B"; MODEL_TIER="9b" ;;
        *) MODEL="$1"; MODEL_TIER="$1" ;;
      esac
      ;;
    -h|--help)
      echo "Usage: ./install.sh [--model 4b|9b|<ollama-tag>] [--no-ollama]"
      exit 0
      ;;
  esac
  shift
done

echo ""
echo "  @ at-agent v2 — local, safety-first macOS terminal assistant (4B & 9B)"
echo ""

if ! command -v python3 >/dev/null 2>&1; then
  echo "  ✕ python3 is required."
  exit 1
fi

if [ "$SKIP_OLLAMA" -eq 0 ]; then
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

  if ollama list 2>/dev/null | grep -qi "^${MODEL}[[:space:]]"; then
    echo "  [2/3] ✓ Model ($MODEL) already in Ollama — skipping download."
  else
    LOCAL_GGUF=""
    for c in \
      "$HOME/trajectory/models-v2/gguf"/*-"${MODEL_TIER}"-*.gguf \
      "${SCRIPT_DIR:-/nonexistent}"/*at-agent*"${MODEL_TIER}"*.gguf \
      "${SCRIPT_DIR:-/nonexistent}"/*terminal-agent*"${MODEL_TIER}"*.gguf \
      "$HOME/Downloads"/*at-agent*"${MODEL_TIER}"*.gguf \
      "$HOME/Desktop"/*at-agent*"${MODEL_TIER}"*.gguf \
      "$HOME/.cache/huggingface/hub"/models--*terminal*agent*/snapshots/*/*.gguf; do
      [ -f "$c" ] && LOCAL_GGUF="$c" && break
    done
    if [ -n "$LOCAL_GGUF" ]; then
      echo "  [2/3] ✓ Found local GGUF ($(basename "$LOCAL_GGUF")) — importing into Ollama as $MODEL..."
      TMP_MF="$(mktemp)"
      printf 'FROM %s\nPARAMETER temperature 0\n' "$LOCAL_GGUF" > "$TMP_MF"
      ollama create "$MODEL" -f "$TMP_MF"
      rm -f "$TMP_MF"
    else
      echo "  [2/3] Downloading model $MODEL..."
      ollama pull "$MODEL"
    fi
  fi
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
