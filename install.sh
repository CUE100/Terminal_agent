#!/usr/bin/env bash
set -euo pipefail

MODEL="${AT_OLLAMA_MODEL:-hf.co/Sulphate00/terminal-agent-qwen35-4b-gguf:Q4_K_M}"
INSTALL_DIR="$HOME/.local/bin"
BIN_PATH="$INSTALL_DIR/at-agent"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKIP_OLLAMA=0

for arg in "$@"; do
  case "$arg" in
    --no-ollama) SKIP_OLLAMA=1 ;;
    -h|--help)
      echo "Usage: ./install.sh [--no-ollama]"
      echo "  --no-ollama   Skip Ollama & model download (use AT_API_URL with llama-server or LM Studio)"
      exit 0
      ;;
  esac
done

echo ""
echo "  @ at-agent — local, safety-first macOS terminal assistant"
echo ""

# 1. Check Python 3
if ! command -v python3 >/dev/null 2>&1; then
  echo "  ✕ python3 is required (macOS includes Python 3 via Command Line Tools)."
  exit 1
fi

# 2. Check Ollama & existing model before downloading
if [ "$SKIP_OLLAMA" -eq 0 ]; then
  if ! command -v ollama >/dev/null 2>&1; then
    echo "  [1/3] Installing Ollama via Homebrew..."
    if command -v brew >/dev/null 2>&1; then
      HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ENV_HINTS=1 brew install --cask ollama --quiet
    else
      echo "        Install Ollama from ollama.com and re-run ./install.sh"
      echo "        (Or pass --no-ollama if you use llama-server / LM Studio.)"
      exit 1
    fi
  else
    echo "  [1/3] ✓ Ollama already installed."
  fi

  # Ensure Ollama daemon is running before checking/pulling models
  if ! ollama list >/dev/null 2>&1; then
    if [ -d "/Applications/Ollama.app" ]; then
      open -gja Ollama >/dev/null 2>&1 || true
    fi
    for _ in $(seq 1 15); do
      if ollama list >/dev/null 2>&1; then
        break
      fi
      sleep 0.5
    done
  fi

  # Check if model is already in Ollama, or exists locally as a .gguf file
  MODEL_BASE="${MODEL%%:*}"
  if ollama list 2>/dev/null | grep -qi "$MODEL_BASE"; then
    echo "  [2/3] ✓ Model already in Ollama — skipping download."
  else
    LOCAL_GGUF=""
    for candidate in "$SCRIPT_DIR"/*terminal-agent*.gguf "$HOME/Downloads"/*terminal-agent*.gguf "$HOME/Desktop"/*terminal-agent*.gguf; do
      if [ -f "$candidate" ]; then
        LOCAL_GGUF="$candidate"
        break
      fi
    done
    if [ -z "$LOCAL_GGUF" ] && command -v mdfind >/dev/null 2>&1; then
      LOCAL_GGUF="$(mdfind -name "terminal-agent" 2>/dev/null | grep -i '\.gguf$' | head -n 1 || true)"
    fi

    if [ -n "$LOCAL_GGUF" ] && [ -f "$LOCAL_GGUF" ]; then
      echo "  [2/3] ✓ Found local GGUF ($(basename "$LOCAL_GGUF")) — importing into Ollama..."
      TMP_MODELFILE="$(mktemp)"
      printf 'FROM %s\n' "$LOCAL_GGUF" > "$TMP_MODELFILE"
      ollama create "$MODEL" -f "$TMP_MODELFILE"
      rm -f "$TMP_MODELFILE"
    else
      echo "  [2/3] Downloading model (~2.82 GB)..."
      ollama pull "$MODEL"
    fi
  fi
else
  echo "  [1/3] ○ Skipped Ollama check (--no-ollama)."
  echo "  [2/3] ○ Skipped model download (--no-ollama)."
fi

# 3. Install CLI script
echo "  [3/3] Installing at-agent to $BIN_PATH..."
mkdir -p "$INSTALL_DIR"
if [ ! -f "$SCRIPT_DIR/at_agent.py" ]; then
  echo "  ✕ at_agent.py not found next to install.sh"
  exit 1
fi
cp "$SCRIPT_DIR/at_agent.py" "$BIN_PATH"
chmod +x "$BIN_PATH"

echo ""
echo "  ╭─ Ready ─────────────────────────────────────────────────────╮"
echo "  │ 1. Add to your shell profile (~/.zshrc):                    │"
echo "  │      export PATH=\"\$HOME/.local/bin:\$PATH\"                   │"
echo "  │      _at_agent() { \"\$HOME/.local/bin/at-agent\" \"\$@\"; }     │"
echo "  │      alias @='noglob _at_agent'                             │"
echo "  │ 2. Open a new Terminal tab and try:                         │"
echo "  │      @ list files in Downloads                              │"
echo "  │ 3. Safe: Moves & deletes ALWAYS ask [y/N] before running.   │"
echo "  ╰─────────────────────────────────────────────────────────────╯"
echo ""
