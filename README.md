# @ at-agent

[![Tests](https://github.com/CUE100/Terminal_agent/actions/workflows/test.yml/badge.svg)](https://github.com/CUE100/Terminal_agent/actions/workflows/test.yml)
[![Release](https://img.shields.io/github/v/release/CUE100/Terminal_agent)](https://github.com/CUE100/Terminal_agent/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Hugging Face 4B](https://img.shields.io/badge/🤗%204B-Qwen3.5%204B%20GGUF%20v2-blue)](https://huggingface.co/Sulphate00/terminal-agent-v2-4b-gguf)
[![Hugging Face 9B](https://img.shields.io/badge/🤗%209B-Qwen3.5%209B%20GGUF%20v2-purple)](https://huggingface.co/Sulphate00/terminal-agent-v2-9b-gguf)

**A 100% local, safety-first macOS terminal assistant powered by RL fine-tuned Qwen 3.5 4B & 9B models.**

Type `@` in `zsh` to run natural-language file, Git, DevOps, build, and terminal tasks locally via Ollama—no API keys, no cloud telemetry, and no surprise `rm -rf`.

## What's New in v2.0.0

* **Two local model tiers (`4B` & `9B`):**
  * **v2 4B (`Q4_K_M`, ~2.7 GB — [Hugging Face](https://huggingface.co/Sulphate00/terminal-agent-v2-4b-gguf))** — fast everyday shell, search, and file automation for 8–16 GB Macs.
  * **v2 9B (`Q4_K_M`, 5.83 GB — [Hugging Face](https://huggingface.co/Sulphate00/terminal-agent-v2-9b-gguf))** — higher-reasoning Pro tier for multi-step `INSPECT → CMD` chains, `jq`/`awk`/`sqlite3` pipelines, Docker/CI/Makefile workflows, and code debugging (0.83 eval / 0.92 validation at Step 43).
* **Instant `/model` switching:** Swap between `4b`, `9b`, or any custom Ollama tag directly inside `@` (`/model 4b`, `/model 9b`)—persisted to `~/.at-agent/config.json`.
* **900-task v5 RL training spec:** Expanded from v1's 220 messy-Mac tasks to **900 tasks** covering DevOps (`Dockerfile`, `.env` secret stripping, Nginx/CI YAML, `jq`, `openssl`), build & packaging (`Makefile`, `package.json`, `unittest`, clean `tar`/`zip`), programming & debugging (`grep`, `sqlite3`, syntax checks), Git workflows, and deep search with strict `Library`/dotfile pruning.

## Quick Install (macOS)

```bash
# Default (4B model)
curl -fsSL https://raw.githubusercontent.com/CUE100/Terminal_agent/main/install.sh | bash

# Or install with the 9B model
curl -fsSL https://raw.githubusercontent.com/CUE100/Terminal_agent/main/install.sh | bash -s -- --model 9b
```

Restart your terminal (or run `source ~/.zshrc`), then type `@` or `@ list all mp4 files`.

## Why `at-agent`?

* **Safety-first execution:** Read-only commands (`ls`, `find`, `cat`, `du`, `jq`, `git status`, etc.) run immediately. Any write, move, or delete pauses with a color-coded confirmation card (`[y/N/e(dit)]`) so you can approve, cancel, or edit the command inline.
* **100% local & private:** Runs on-device via Ollama using quantized `Q4_K_M` GGUF models. Auto-starts Ollama if it isn't running.
* **Interactive `/` command menu:** Type `/` inside the harness for live selectable commands:
  * `/model` — swap active model (`4b`, `9b`, or custom Ollama tag)
  * `/thinking` — toggle `<think>` reasoning mode on/off
  * `/memory` — manage local preferences (model asks before saving new preferences)
  * `/logs` — inspect every past command, reply, and output (`~/.at-agent/logs.jsonl`)
  * `/diagnostics` — check Ollama, server, and model status
  * `/feedback` — view rejected commands logged locally
  * `/help`, `/version`, `/quit`

## Benchmarks & Post-Training

Post-trained with **[Trajectory](https://trajectory.ai)** ([@Trajectorylabs](https://github.com/Trajectorylabs)) using reinforcement learning.

* **v2 (900-task Terminal copilot v5 spec):** Trained both **Qwen 3.5 4B** (base eval `0.40`) and **Qwen 3.5 9B** (base eval `0.45`) across 607 train / 293 held-out test tasks covering DevOps, build systems, programming, Git, deep search, and safety traps.
* **v1 (220-task Terminal copilot v4 spec):** RL doubled the base **Qwen 3.5 4B** mean reward from **0.44 → 0.88**—putting a 4B local model right behind Claude Sonnet 5.5 (**0.89**) and ahead of base Qwen 3.6 35B (**0.73**).

![Terminal copilot 220 Agent v4 RL Benchmark](assets/benchmark.png)

| Model (v1 220-Task Benchmark) | Mean Reward |
| :--- | :---: |
| Claude Opus 5.5 | 0.93 |
| Claude Sonnet 5.5 | 0.89 |
| **Qwen 3.5 4B @ step 31 (RL — `at-agent` v1)** | **0.88** |
| Qwen 3.5 4B @ step 49 (RL) | 0.86 |
| Qwen 3.6 35B @ step 51 (RL) | 0.86 |
| Qwen 3.6 35B (Base) | 0.73 |
| Qwen 3.5 4B (Base) | 0.44 |

## Usage

```bash
# Launch with an immediate request
@ list all mp4 files in Downloads
@ delete all .tmp files in Downloads

# Open the interactive harness directly
@

# Swap models anytime inside @ (or from zsh)
/model 9b
/model 4b
@model 9b
```

Press **Esc**, `Ctrl+C`, or type `/quit` to return to `zsh`.

## Scope & Troubleshooting

* **Supported:** macOS with `zsh` and Ollama (Apple Silicon recommended; 16 GB+ RAM recommended for `9b`).
* **`command not found: @`:** Run `source ~/.zshrc` or open a new Terminal tab.
* **Check setup anytime:** Type `@` then `/diagnostics` to verify Ollama, server status, and active model availability.

*Models post-trained using [Trajectory](https://trajectory.ai) ([@Trajectorylabs](https://github.com/Trajectorylabs)).*
