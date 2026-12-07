#!/usr/bin/env bash
set -euo pipefail

MODEL="${AT_OLLAMA_MODEL:-terminal-agent}"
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
    echo "  [1/3] Ollama not found."
    if command -v brew >/dev/null 2>&1; then
      echo "        Installing Ollama via Homebrew..."
      brew install --cask ollama
    else
      echo "        Install Ollama from ollama.com and re-run ./install.sh"
      echo "        (Or pass --no-ollama if you use llama-server / LM Studio.)"
      exit 1
    fi
  else
    echo "  [1/3] ✓ Ollama already installed."
  fi

  # Check if model already exists before pulling (~2.82 GB)
  MODEL_BASE="${MODEL%%:*}"
  if ollama list 2>/dev/null | grep -qi "$MODEL_BASE"; then
    echo "  [2/3] ✓ Model already downloaded ($MODEL) — skipping download."
  else
    echo "  [2/3] Downloading model ($MODEL, ~2.82 GB)..."
    ollama pull "$MODEL"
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
