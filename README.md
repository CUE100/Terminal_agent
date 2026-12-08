# @ at-agent

[![Tests](https://github.com/CUE100/Terminal_agent/actions/workflows/test.yml/badge.svg)](https://github.com/CUE100/Terminal_agent/actions/workflows/test.yml)
[![Release](https://img.shields.io/github/v/release/CUE100/Terminal_agent)](https://github.com/CUE100/Terminal_agent/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Hugging Face](https://img.shields.io/badge/🤗%20Model-Qwen3.5--4B%20GGUF-blue)](https://huggingface.co/Sulphate00/terminal-agent-qwen35-4b-gguf)

**A 100% local, safety-first macOS terminal assistant powered by an RL fine-tuned Qwen 3.5 4B model.**

Type `@` in `zsh` to run natural-language file and terminal tasks locally via Ollama—no API keys, no cloud telemetry, and no surprise `rm -rf`.

## Quick Install (macOS)

```bash
curl -fsSL [https://raw.githubusercontent.com/CUE100/Terminal_agent/main/install.sh](https://raw.githubusercontent.com/CUE100/Terminal_agent/main/install.sh) | bash
```

Restart your terminal (or run `source ~/.zshrc`), then type `@` or `@ list all mp4 files`.

---

## Why `at-agent`?

* **Safety-first execution:** Read-only commands (`ls`, `find`, `cat`, `du`, etc.) run immediately. Any write, move, or delete pauses with a color-coded confirmation card (`[y/N/e(dit)]`) so you can approve, cancel, or edit the command inline.
* **100% local & private:** Runs on-device via Ollama using a quantized `Q4_K_M` GGUF ([`Sulphate00/terminal-agent-qwen35-4b-gguf`](https://huggingface.co/Sulphate00/terminal-agent-qwen35-4b-gguf)). Auto-starts Ollama if it isn't running.
* **Interactive `/` command menu:** Type `/` inside the harness for live selectable commands:
  * `/thinking` — toggle `<think>` reasoning mode on/off
  * `/memory` — manage local preferences (model asks before saving new preferences)
  * `/logs` — inspect every past command, reply, and output (`~/.at-agent/logs.jsonl`)
  * `/diagnostics` — check Ollama, server, and model status
  * `/feedback` — view rejected commands logged locally
  * `/help`, `/version`, `/quit`

---

## Benchmarks & Post-Training

Post-trained with **[Trajectory](https://trajectory.ai)** ([@Trajectorylabs](https://github.com/Trajectorylabs)) using reinforcement learning on **Terminal copilot 220 Agent v4**.

RL doubled the base **Qwen 3.5 4B** mean reward from **0.44 → 0.88**—putting a 4B local model right behind Claude Sonnet 5.5 (**0.89**) and ahead of base Qwen 3.6 35B (**0.73**).

![Terminal copilot 220 Agent v4 RL Benchmark](assets/benchmark.png)

| Model | Mean Reward |
| :--- | :---: |
| Claude Opus 5.5 | 0.93 |
| Claude Sonnet 5.5 | 0.89 |
| **Qwen 3.5 4B @ step 31 (RL — `at-agent`)** | **0.88** |
| Qwen 3.5 4B @ step 49 (RL) | 0.86 |
| Qwen 3.6 35B @ step 51 (RL) | 0.86 |
| Qwen 3.6 35B (Base) | 0.73 |
| Qwen 3.5 4B (Base) | 0.44 |

---

## Usage

```bash
# Launch with an immediate request
@ list all mp4 files in Downloads
@delete all .tmp files

# Or open the interactive harness directly
@
```

Press **Esc**, `Ctrl+C`, or type `/quit` to return to `zsh`.

## Scope & Troubleshooting

* **Supported:** macOS with `zsh` and Ollama (Apple Silicon recommended).
* **`command not found: @`:** Run `source ~/.zshrc` or open a new Terminal tab.
* **Check setup anytime:** Type `@` then `/diagnostics` to verify Ollama, server status, and model availability.

---

*Model post-trained using [Trajectory](https://trajectory.ai) ([@Trajectorylabs](https://github.com/Trajectorylabs)).*
