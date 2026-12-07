# `@` (`at-agent`) — Local, Safety-First Terminal Assistant for macOS

Type `@` followed by plain English right inside your Mac Terminal. Powered by an RL-trained **Qwen 3.5 4B (`Q4_K_M`, 2.82 GB)** model running **100% locally**—no cloud APIs, no subscriptions, and nothing ever moves, edits, or deletes without your `[y/N]` approval.

## Requirements

- **OS:** macOS (Apple Silicon recommended; 8 GB+ RAM)
- **Disk:** ~2.82 GB for the quantized model
- **Dependencies:** Zero Python packages (uses macOS's built-in Python 3 + Ollama, or any OpenAI-compatible local server like `llama-server` / LM Studio)

## Quick Start

```bash
chmod +x install.sh && ./install.sh
```

The installer checks whether Ollama and the model are already on your Mac (skipping the 2.82 GB download if already present), installs `at-agent` to `~/.local/bin`, and sets up the `@` command in your shell.

Open a new Terminal tab and try:

```bash
@ list all mp4 files
@ list my largest files in Downloads
@ move my resume pdf from Downloads to Desktop
@ delete all .mp4 files
```

## How Safety Works

1. **Read-only inspection (`INSPECT:`):** Up to 2 strictly read-only checks (`ls`, `find` without `-delete`/`-exec`, `du`, `wc`, `stat`, `git status`) to see exact filenames and avoid macOS traps (`Library`, `Photos Library.photoslibrary`, `.Trash`, `node_modules`).
2. **Automatic read-only, gated writes:** Safe read-only commands run immediately. Any move, edit, or delete pauses on a highlighted confirmation card (`Run this command? [y/N]`, defaulting to `N`).
3. **Clarifying questions (`ASK:`):** Broad or risky requests trigger a short question right in the terminal so you can narrow it down before any command is proposed.

## Benchmark Results (Terminal Copilot 220 Agent v4 — 72 Held-Out Tasks)

| Model | Mean Reward |
| --- | --- |
| Claude Opus 5.5 | 0.93 |
| Claude Sonnet 5.5 | 0.89 |
| **Qwen 3.5 4B @ step 31 (this model)** | **0.88** |
| Qwen 3.6 35B (base) | 0.73 |
| Qwen 3.5 4B (base) | 0.44 |
