# @ at-agent

[![Tests](https://github.com/CUE100/Terminal_agent/actions/workflows/test.yml/badge.svg)](https://github.com/CUE100/Terminal_agent/actions/workflows/test.yml)
[![Release](https://img.shields.io/github/v/release/CUE100/Terminal_agent)](https://github.com/CUE100/Terminal_agent/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![4B GGUF](https://img.shields.io/badge/🤗%204B-Qwen3.5%204B%20v2-blue)](https://huggingface.co/Sulphate00/terminal-agent-v2-4b-gguf)
[![9B GGUF](https://img.shields.io/badge/🤗%209B-Qwen3.5%209B%20v2-purple)](https://huggingface.co/Sulphate00/terminal-agent-v2-9b-gguf)

**A 100% local, safety-first macOS terminal assistant powered by RL fine-tuned Qwen 3.5 4B & 9B models.**

Type `@` in `zsh` for natural-language file, Git, DevOps, build, and shell tasks via Ollama—no API keys, no cloud telemetry, and no surprise `rm -rf`.

## Install

```bash
# Default — 4B (~2.7 GB, fast everyday use)
curl -fsSL https://raw.githubusercontent.com/CUE100/Terminal_agent/main/install.sh | bash

# Pro tier — 9B (5.83 GB, heavier multi-step reasoning)
curl -fsSL https://raw.githubusercontent.com/CUE100/Terminal_agent/main/install.sh | bash -s -- --model 9b
```

Run `source ~/.zshrc` (or open a new Terminal tab), then type `@` or `@ list all mp4 files`.

## Benchmarks

Post-trained with **[Trajectory](https://trajectory.ai)** ([@Trajectorylabs](https://github.com/Trajectorylabs)) on the **900-task Terminal copilot v5** spec (607 train / 293 held-out test covering macOS file ops, DevOps, build systems, Git, `jq`/`sqlite3`, and safety traps).

Both local RL models outperform Claude Opus 5.5 and Claude Sonnet 5.5 on the benchmark:

![Terminal copilot 900 Agent v5 Benchmark](assets/benchmark-v2.png)

| Model (900-Task v5 Benchmark) | Mean Reward |
| :--- | :---: |
| **Qwen 3.5 4B @ step 41 (RL — `at-agent` v2 4B)** | **0.92** |
| **Qwen 3.5 9B @ step 43 (RL — `at-agent` v2 9B)** | **0.83** |
| Claude Opus 5.5 | 0.81 |
| Claude Sonnet 5.5 | 0.81 |
| Qwen 3.5 9B (Base) | 0.45 |
| Qwen 3.5 4B (Base) | 0.40 |

<details>
<summary>Previous v1 220-task benchmark</summary>

![Terminal copilot 220 Agent v4 RL Benchmark](assets/benchmark.png)

</details>

## Models

| Tier | Size (`Q4_K_M`) | v5 Mean Reward | Best For | Download |
| :--- | :---: | :---: | :--- | :--- |
| **4B** *(default)* | ~2.7 GB | **0.92** | Everyday shell, search, Git, and 8–16 GB Macs | [Hugging Face](https://huggingface.co/Sulphate00/terminal-agent-v2-4b-gguf) |
| **9B** | 5.83 GB | **0.83** | Multi-step `INSPECT → CMD`, Docker/CI/Makefile, 16 GB+ Macs | [Hugging Face](https://huggingface.co/Sulphate00/terminal-agent-v2-9b-gguf) |

Switch models anytime with `/model 4b`, `/model 9b`, or `/model <ollama-tag>` (persisted to `~/.at-agent/config.json`).

## Usage

```bash
@ list all mp4 files in Downloads     # Run a request directly
@ delete all .tmp files in Downloads  # Pauses for [y/N/e(dit)] before deleting
@                                     # Open interactive mode (Esc or /quit to exit)
@model 9b                             # Switch active model
```

Type `/` inside `@` for the live command menu:

| Command | Action |
| :--- | :--- |
| `/model` | Swap active model (`4b`, `9b`, or custom Ollama tag) |
| `/thinking` | Toggle `<think>` reasoning mode on/off |
| `/memory` | View, add, or clear local preferences |
| `/logs` | Inspect past commands, Q&A, and outputs (`~/.at-agent/logs.jsonl`) |
| `/diagnostics` | Check Ollama, server status, and active model |
| `/feedback` | View rejected commands logged locally |
| `/help` · `/version` · `/quit` | Help, version info, or exit |

## Safety

- **Read-only commands** (`ls`, `find`, `cat`, `du`, `jq`, `git status`, etc.) run automatically.
- **Writes, moves, and deletes** always pause with a color-coded confirmation card (`[y/N/e(dit)]`) to approve, cancel, or edit inline.
- **Broad or ambiguous requests** ask a quick clarifying question before touching anything.

## Requirements

- macOS with `zsh`, Python 3.9+ (stdlib only—zero external dependencies), and [Ollama](https://ollama.com) (auto-installed & auto-started if needed).
- If `@` isn't found after install, run `source ~/.zshrc`. Run `/diagnostics` inside `@` to check your setup.

*Models post-trained with [Trajectory](https://trajectory.ai) ([@Trajectorylabs](https://github.com/Trajectorylabs)).*
