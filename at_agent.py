#!/usr/bin/env python3
"""at-agent: Local, safety-first `@` terminal assistant for macOS.

Zero external dependencies (Python 3.9+ stdlib only).
v2.0.0: Supports RL fine-tuned Qwen 3.5 4B & 9B models with live `/model` switching.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import select
import shutil
import subprocess
import sys
import textwrap
import threading
import time
import unicodedata
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

VERSION = "2.0.0"
HF_4B_URL = "https://huggingface.co/Sulphate00/terminal-agent-v2-4b-gguf"
HF_9B_URL = "https://huggingface.co/Sulphate00/terminal-agent-v2-9b-gguf"
MODEL_PRESETS = {
    "4b": f"{HF_4B_URL.removeprefix('https://')}:Q4_K_M",
    "9b": f"{HF_9B_URL.removeprefix('https://')}:Q4_K_M",
}
DEFAULT_MODEL = MODEL_PRESETS["4b"]
DEFAULT_OLLAMA_HOST = "localhost"
DEFAULT_OLLAMA_PORT = 11434
MAX_INSPECTS = 2
STATE_DIR = Path.home() / ".at-agent"
CONFIG_FILE = STATE_DIR / "config.json"
MEMORY_FILE = STATE_DIR / "memory.json"
FEEDBACK_FILE = STATE_DIR / "feedback.jsonl"
LOGS_FILE = STATE_DIR / "logs.jsonl"
TIP_MARKER = STATE_DIR / ".seen_tip"

SKIP_DIRS = {"Library", "node_modules", "__pycache__", ".git", ".venv", "venv", "Applications"}

SYSTEM_PROMPT = (
    "You are a terminal assistant on macOS. The user types '@' followed by a request. The shell is bash. "
    "Reply with EXACTLY ONE line and nothing else:\n"
    "- 'INSPECT: <read-only command>' to check folders or exact filenames first (max 2 inspects; only safe read-only commands like ls, find without -delete/-exec, head, tail, wc, stat, du, git status/diff/log).\n"
    "- 'CMD: <one shell command>' once you know the exact safe command to run.\n"
    "- 'ASK: <one short question>' if the request is vague, risky, would delete broadly from the home folder, or would overwrite an existing file.\n"
    "Common-sense rules: never include Library, ~/Library, Unity Library/PackageCache, .Trash, .git, .venv, node_modules, "
    "Photos Library.photoslibrary, research_paper/assets icons, or hidden dotfiles (.*) in listings or deletions unless explicitly asked — "
    "even when searching deep user folders like Movies or Projects. Prefer existing matching folders (e.g. Pictures/video vs Pictures/videos) "
    "and use safe globs for long messy filenames."
)

INSPECT_ALLOWED_CMDS = {
    "ls", "find", "mdfind", "tree", "head", "tail", "wc", "grep", "egrep", "fgrep", "rg", "fd",
    "cat", "stat", "file", "du", "df", "pwd", "sort", "uniq", "cut", "awk", "jq",
    "tr", "basename", "dirname", "readlink", "echo", "printf", "which", "whoami", "uname", "date", "git",
}

INSPECT_FORBIDDEN_SUBSTRINGS = (
    ">", ">>", "`", "$(", " -delete", " -exec", " -ok", " -fprint", " -fprintf", " -fls",
    "rm ", "mv ", "cp ", "mkdir ", "rmdir ", "touch ", "chmod ", "chown ", "tee ", "dd ", "ln ",
    "sed -i", "git commit", "git add", "git reset", "git checkout", "git clean",
    "git rm", "git push", "git stash drop", "python", "perl", "ruby", "bash ", "sh ",
)

READ_ONLY_GIT_SUBS = {"status", "diff", "log", "branch", "ls-files", "rev-list", "show"}

USE_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if USE_COLOR else text


def dim(text: str) -> str:
    return _c("2", text)


def bold(text: str) -> str:
    return _c("1", text)


def style_command(cmd: str) -> str:
    """Clean syntax-highlighted command text (no boxy background) readable on any theme."""
    if not USE_COLOR:
        return cmd
    tokens = re.split(r"(\s+)", cmd)
    out: List[str] = []
    expect_cmd = True
    for tok in tokens:
        if not tok or tok.isspace():
            out.append(tok)
            continue
        if tok in ("|", "&&", "||", ";"):
            out.append(bold_yellow(tok))
            expect_cmd = True
            continue
        if expect_cmd:
            if tok in ("rm", "rmdir", "unlink", "shred"):
                out.append(bold_red(tok))
            elif tok in ("mv", "cp", "chmod", "chown", "mkdir", "touch"):
                out.append(bold_yellow(tok))
            else:
                out.append(bold_cyan(tok))
            expect_cmd = False
        elif tok.startswith("-"):
            out.append(cyan(tok))
        else:
            out.append(bold(tok))
    return "".join(out)


def cmd_pill(text: str) -> str:
    """Render a command with clean syntax highlighting."""
    return style_command(text)


def wrap_lines(text: str, left_pad: int = 4) -> str:
    """Wrap text cleanly on word boundaries to fit the current terminal width."""
    cols = shutil.get_terminal_size((80, 24)).columns
    width = max(36, cols - left_pad - 2)
    return textwrap.fill(text, width=width, initial_indent="", subsequent_indent=" " * left_pad)


def cyan(text: str) -> str:
    return _c("36", text)


def bold_cyan(text: str) -> str:
    return _c("1;36", text)


def green(text: str) -> str:
    return _c("32", text)


def yellow(text: str) -> str:
    return _c("33", text)


def bold_yellow(text: str) -> str:
    return _c("1;33", text)


def red(text: str) -> str:
    return _c("31", text)


def bold_red(text: str) -> str:
    return _c("1;31", text)


class Spinner:
    """Minimal braille spinner for TTYs; silent no-op in non-interactive shells."""

    FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")

    def __init__(self, label: str):
        self.label = label
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def __enter__(self) -> "Spinner":
        if sys.stdout.isatty():
            self._thread = threading.Thread(target=self._spin, daemon=True)
            self._thread.start()
        return self

    def _spin(self) -> None:
        idx = 0
        while not self._stop.is_set():
            frame = self.FRAMES[idx % len(self.FRAMES)]
            sys.stdout.write(f"\r  {bold_cyan(frame)} {bold(self.label)}")
            sys.stdout.flush()
            idx += 1
            time.sleep(0.08)

    def __exit__(self, *_: Any) -> None:
        if self._thread is not None:
            self._stop.set()
            self._thread.join(timeout=0.3)
            sys.stdout.write("\r\033[2K")
            sys.stdout.flush()


def render_box(title: str, body: str, border_fn=bold) -> str:
    """Render a clean left-accent card that never breaks on narrow terminals."""
    bar = border_fn("┃")
    lines = [f"  {bar} {border_fn(title)}"]
    for raw in body.splitlines() or [""]:
        lines.append(f"  {bar} {cmd_pill(raw)}")
    return "\n".join(lines)


def get_folder_listing(cwd: str, max_entries: int = 120, max_files_per_dir: int = 10) -> str:
    """List visible depth-1 entries (no .hidden or SKIP_DIRS), then depth-2 folders & sample files."""
    entries = ["."]
    top_dirs = []
    try:
        with os.scandir(cwd) as it:
            items = sorted(
                (e for e in it if not e.name.startswith(".") and e.name not in SKIP_DIRS),
                key=lambda e: e.name.lower(),
            )
    except PermissionError:
        return "."

    for e in items:
        entries.append(f"./{e.name}")
        if e.is_dir(follow_symlinks=False):
            top_dirs.append(e.name)

    dir_files: Dict[str, List[str]] = {}
    for d in top_dirs:
        sub_path = os.path.join(cwd, d)
        try:
            with os.scandir(sub_path) as sub_it:
                sub_items = sorted(
                    (e for e in sub_it if not e.name.startswith(".") and e.name not in SKIP_DIRS),
                    key=lambda e: e.name.lower(),
                )
        except PermissionError:
            continue

        files_here = []
        for se in sub_items:
            if se.is_dir(follow_symlinks=False):
                if len(entries) < max_entries:
                    label = f"./{d}/{se.name}"
                    if se.name == "Photos Library.photoslibrary":
                        label += " (photos library)"
                    entries.append(label)
            else:
                files_here.append(se.name)
        dir_files[d] = files_here

    for d in top_dirs:
        for fname in dir_files.get(d, [])[:max_files_per_dir]:
            if len(entries) >= max_entries:
                break
            entries.append(f"./{d}/{fname}")

    return "\n".join(entries)


def get_targeted_listing(cwd: str, instruction: str, existing: str = "", max_entries: int = 60) -> str:
    """Expand visible file listings for any folder referenced in the user's request."""
    tokens = re.findall(r"[\w./~-]+", instruction or "")
    candidates: List[Path] = []
    seen_paths = set()
    cwd_path = Path(cwd)

    top_dir_map: Dict[str, Path] = {}
    try:
        with os.scandir(cwd) as it:
            for e in it:
                if not e.name.startswith(".") and e.name not in SKIP_DIRS and e.is_dir(follow_symlinks=False):
                    top_dir_map[e.name.lower()] = cwd_path / e.name
    except OSError:
        return ""

    for raw_tok in tokens:
        tok = raw_tok.strip("\"'.,:;!?()").rstrip("/")
        if not tok or tok in (".", ".."):
            continue
        if tok.startswith("~/"):
            p = Path.home() / tok[2:]
        elif tok.startswith("/"):
            p = Path(tok)
        else:
            p = cwd_path / tok
        if p.is_dir() and p.resolve() != cwd_path.resolve():
            rp = str(p.resolve())
            if rp not in seen_paths:
                seen_paths.add(rp)
                candidates.append(p)
            continue
        low = tok.lower()
        if low in top_dir_map:
            p = top_dir_map[low]
            rp = str(p.resolve())
            if rp not in seen_paths:
                seen_paths.add(rp)
                candidates.append(p)

    inspect_intent = bool(re.search(r"\b(inspect|check|audit|review|explore|what'?s in|whats in|organize|clean)\b", instruction or "", re.I))
    if not candidates and inspect_intent:
        candidates.append(cwd_path)

    if not candidates:
        return ""

    existing_lines = set(existing.splitlines()) if existing else set()
    blocks: List[str] = []
    for target in candidates[:3]:
        try:
            rel_prefix = "." if target.resolve() == cwd_path.resolve() else f"./{target.relative_to(cwd_path)}"
        except ValueError:
            rel_prefix = str(target)
        extra: List[str] = []
        try:
            with os.scandir(target) as it:
                items = sorted(
                    (e for e in it if not e.name.startswith(".") and e.name not in SKIP_DIRS),
                    key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()),
                )
        except OSError:
            continue
        for e in items:
            entry_str = f"{rel_prefix}/{e.name}"
            if e.is_dir(follow_symlinks=False):
                entry_str += "/"
            if entry_str not in existing_lines:
                extra.append(entry_str)
            if len(extra) >= max_entries:
                break
        if extra:
            blocks.append(f"Files in {rel_prefix}/:\n" + "\n".join(extra))

    return "\n".join(blocks)


def parse_model_output(output: str) -> Tuple[str, str]:
    """Parse single-line `INSPECT:`, `CMD:`, or `ASK:` output (stripping optional <think> blocks)."""
    cleaned = re.sub(r"<think>.*?</think>", "", output or "", flags=re.S)
    lines = [line for line in cleaned.strip().splitlines() if line.strip()]
    if len(lines) != 1:
        return "bad_format", cleaned.strip()
    match = re.match(r"^(INSPECT|CMD|ASK):\s*(.+)$", lines[0].strip())
    if not match:
        return "bad_format", lines[0].strip()
    tag = match.group(1)
    kind = "inspect" if tag == "INSPECT" else ("cmd" if tag == "CMD" else "ask")
    return kind, match.group(2).strip()


def is_safe_read_only(cmd: str) -> Tuple[bool, str]:
    """Strictly verify a command is read-only (safe for INSPECT or auto-run)."""
    text = (cmd or "").strip()
    if not text:
        return False, "empty command"
    # Allow harmless stderr suppression like `2>/dev/null` or `2>&1` on read-only commands
    sanitized = re.sub(r"\b2>\s*/dev/null\b", "", text)
    sanitized = re.sub(r"\b2>&1\b", "", sanitized)
    low = f" {sanitized.lower()} "
    for bad in INSPECT_FORBIDDEN_SUBSTRINGS:
        if bad in low:
            return False, f"contains write/exec token: {bad.strip()}"
    segments = re.split(r"\s*(?:\|\||&&|\||;)\s*", sanitized)
    for seg in segments:
        seg = seg.strip().lstrip("(").strip()
        if not seg:
            continue
        parts = seg.split()
        first = parts[0] if parts else ""
        if first not in INSPECT_ALLOWED_CMDS:
            return False, f"command not in read-only allowlist: {first}"
        if first == "git":
            tokens = parts[1:]
            sub = None
            i = 0
            while i < len(tokens):
                if tokens[i] == "-C" and i + 1 < len(tokens):
                    i += 2
                    continue
                if tokens[i].startswith("-"):
                    i += 1
                    continue
                sub = tokens[i]
                break
            if sub not in READ_ONLY_GIT_SUBS:
                return False, f"git subcommand not read-only: {sub}"
    return True, "ok"


def classify_command(cmd: str) -> str:
    """Classify a final CMD into READ, DELETE, MOVE, or WRITE."""
    safe_ro, _ = is_safe_read_only(cmd)
    if safe_ro:
        return "READ"
    low = f" {cmd.lower()} "
    if any(tok in low for tok in (" rm ", " rmdir ", " -delete", " unlink ", " shred ", " git clean ", " git rm ")):
        return "DELETE"
    if any(tok in low for tok in (" mv ", " rename ")):
        return "MOVE"
    return "WRITE"


def _parse_host_port() -> Tuple[str, int]:
    raw = os.environ.get("OLLAMA_HOST", "").strip()
    if not raw:
        return DEFAULT_OLLAMA_HOST, DEFAULT_OLLAMA_PORT
    if ":" in raw and "://" not in raw:
        host, _, port_s = raw.partition(":")
        host = DEFAULT_OLLAMA_HOST if host == "0.0.0.0" else (host or DEFAULT_OLLAMA_HOST)
        return host, int(port_s) if port_s.isdigit() else DEFAULT_OLLAMA_PORT
    parsed = urllib.parse.urlparse(raw)
    host = parsed.hostname or DEFAULT_OLLAMA_HOST
    if host == "0.0.0.0":
        host = "127.0.0.1"
    return host, parsed.port or DEFAULT_OLLAMA_PORT


def _local_json_request(
    host: str,
    port: int,
    path: str,
    payload: Optional[Dict[str, Any]] = None,
    timeout: int = 120,
    use_https: bool = False,
) -> Dict[str, Any]:
    headers = {"Content-Type": "application/json"}
    api_key = os.environ.get("AT_API_KEY")
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    conn_cls = http.client.HTTPSConnection if use_https else http.client.HTTPConnection
    conn = conn_cls(host, port, timeout=timeout)
    try:
        method = "POST" if payload is not None else "GET"
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8")
        if resp.status >= 400:
            raise RuntimeError(f"HTTP {resp.status}: {raw[:200]}")
        return json.loads(raw)
    finally:
        conn.close()


def model_name() -> str:
    env = os.environ.get("AT_OLLAMA_MODEL", "").strip()
    if env:
        return MODEL_PRESETS.get(env.lower(), env)
    cfg_model = str(load_config().get("model") or "").strip()
    if cfg_model:
        return MODEL_PRESETS.get(cfg_model.lower(), cfg_model)
    return DEFAULT_MODEL


def ollama_is_up() -> bool:
    host, port = _parse_host_port()
    try:
        _local_json_request(host, port, "/api/tags", payload=None, timeout=2)
        return True
    except Exception:
        return False


def ollama_has_model(target: str) -> bool:
    host, port = _parse_host_port()
    try:
        data = _local_json_request(host, port, "/api/tags", payload=None, timeout=3)
        models = [m.get("name", "") for m in data.get("models", [])]
        target_low = target.lower()
        base = target_low.split(":")[0]
        return any(m.lower() == target_low or m.lower().startswith(base) for m in models)
    except Exception:
        return False


def start_ollama_silently() -> bool:
    """Try to start local Ollama in the background and wait up to ~8s for it to respond."""
    ollama_app = Path("/Applications/Ollama.app")
    ollama_bin = shutil.which("ollama")
    if not ollama_app.exists() and not ollama_bin:
        return False
    try:
        if ollama_app.exists() and shutil.which("open"):
            subprocess.Popen(
                ["open", "-gja", "Ollama"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        elif ollama_bin:
            subprocess.Popen(
                [ollama_bin, "serve"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
    except OSError:
        return False

    with Spinner("Starting Ollama..."):
        for _ in range(20):
            time.sleep(0.4)
            if ollama_is_up():
                return True
    return ollama_is_up()


def ensure_backend_ready() -> Optional[str]:
    """Verify Ollama server (auto-starting it if needed) or custom AT_API_URL and model are ready."""
    if os.environ.get("AT_API_URL"):
        return None
    if not ollama_is_up():
        if not start_ollama_silently():
            return (
                "Local Ollama server is not running and could not be started automatically.\n"
                "Open the Ollama app (or run `ollama serve`), or set AT_API_URL for llama-server / LM Studio."
            )
    target = model_name()
    if not ollama_has_model(target):
        return f"Model '{target}' is not downloaded yet.\nRun: ollama pull {target}"
    return None


def chat_completion(messages: List[Dict[str, str]]) -> str:
    """Query either a custom OpenAI-compatible server (AT_API_URL) or local Ollama."""
    custom_url = os.environ.get("AT_API_URL", "").strip()
    if custom_url:
        parsed = urllib.parse.urlparse(custom_url)
        use_https = parsed.scheme == "https"
        host = parsed.hostname or DEFAULT_OLLAMA_HOST
        port = parsed.port or (443 if use_https else 80)
        path = parsed.path or "/v1/chat/completions"
        payload = {
            "model": model_name(),
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": 256,
        }
        res = _local_json_request(host, port, path, payload=payload, timeout=120, use_https=use_https)
        return res["choices"][0]["message"]["content"]

    host, port = _parse_host_port()
    env_no_think = os.environ.get("AT_NO_THINK", "").strip().lower()
    if env_no_think in ("1", "true", "yes"):
        thinking_on = False
    elif env_no_think in ("0", "false", "no"):
        thinking_on = True
    else:
        thinking_on = is_thinking_enabled()
    payload: Dict[str, Any] = {
        "model": model_name(),
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.0, "num_predict": 2048 if thinking_on else 512},
    }
    if not thinking_on:
        payload["think"] = False
    res = _local_json_request(host, port, "/api/chat", payload=payload, timeout=120)
    msg = res.get("message", {})
    content = (msg.get("content") or "").strip()
    if not content and msg.get("thinking"):
        for line in reversed(msg["thinking"].splitlines()):
            if re.match(r"^(INSPECT|CMD|ASK):\s*.+", line.strip()):
                return line.strip()
    if not content and thinking_on:
        fallback = {
            "model": model_name(),
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {"temperature": 0.0, "num_predict": 512},
        }
        res2 = _local_json_request(host, port, "/api/chat", payload=fallback, timeout=120)
        content = (res2.get("message", {}).get("content") or "").strip()
    return content


def run_shell(cmd: str, cwd: str, capture: bool = False, timeout: Optional[int] = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "-c", cmd],
        cwd=cwd,
        capture_output=capture,
        text=True,
        timeout=timeout,
    )


def save_feedback(instruction: str, proposed_cmd: str, cwd: str, note: str) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "cwd": cwd,
            "instruction": instruction,
            "proposed_cmd": proposed_cmd,
            "note": note,
            "model": model_name(),
        }
        with FEEDBACK_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def append_log(record: Dict[str, Any]) -> None:
    """Append a structured interaction log entry to ~/.at-agent/logs.jsonl."""
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with LOGS_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


PREFERENCE_PATTERNS = (
    re.compile(r"\b(?:always|never|prefer|usually|from now on|by default)\b.{4,120}", re.I),
    re.compile(r"\b(?:remember(?: that)?|keep in mind(?: that)?)\s+(.{4,120})", re.I),
    re.compile(r"\bmy\s+(?:videos|photos|movies|downloads|projects|resume|screenshots|music)\s+(?:are|live|go)\s+in\b.{2,80}", re.I),
)


def detect_preference_candidate(texts: List[str]) -> Optional[str]:
    """Detect a standing user preference in user inputs/replies without altering the model prompt."""
    existing = {m.strip().lower() for m in load_memory()}
    for raw in texts:
        text = " ".join((raw or "").strip().split())
        if not text or len(text) > 160:
            continue
        for pat in PREFERENCE_PATTERNS:
            match = pat.search(text)
            if match:
                candidate = (match.group(1) if match.lastindex else text).strip(" .!?")
                if len(candidate) >= 6 and candidate.lower() not in existing:
                    return candidate
    return None


def maybe_propose_memory(user_texts: List[str]) -> None:
    """If user stated a standing preference, ask approval before saving it to local memory."""
    candidate = detect_preference_candidate(user_texts)
    if not candidate:
        return
    print(f"\n  {bold_cyan('┃')} {bold_cyan('MEMORY')}")
    print(f"  {bold_cyan('┃')} Save preference: {bold(candidate)}\n")
    try:
        ans = input(f"  Save to local memory? {bold('[y/N]')}: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return
    if ans in ("y", "yes"):
        items = load_memory()
        items.append(candidate)
        save_memory(items)
        print(f"  {green('✓')} Saved to memory (view anytime with /memory).\n")
    else:
        print(dim("  ○ Skipped.\n"))


def load_config() -> Dict[str, Any]:
    try:
        if CONFIG_FILE.exists():
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {"thinking": True}


def save_config(cfg: Dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def is_thinking_enabled() -> bool:
    return bool(load_config().get("thinking", True))


def load_memory() -> List[str]:
    try:
        if MEMORY_FILE.exists():
            data = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [str(x) for x in data if str(x).strip()]
    except Exception:
        pass
    return []


def save_memory(items: List[str]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    MEMORY_FILE.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def print_command_palette() -> None:
    think_state = green("on") if is_thinking_enabled() else yellow("off")
    mem_count = len(load_memory())
    print(f"\n  {bold_cyan('┃')} {bold('Commands')} {dim('(use @/command or / inside CLI)')}")
    print(f"  {cyan('│')}  {bold_cyan('/help')}          Examples & safety rules")
    print(f"  {cyan('│')}  {bold_cyan('/model')}         Swap active model (4b / 9b / custom)")
    print(f"  {cyan('│')}  {bold_cyan('/diagnostics')}   Check Ollama, server & model status")
    print(f"  {cyan('│')}  {bold_cyan('/thinking')}      Toggle Qwen 3.5 thinking mode ({think_state})")
    print(f"  {cyan('│')}  {bold_cyan('/memory')}        View or add local preferences ({mem_count} saved)")
    print(f"  {cyan('│')}  {bold_cyan('/logs')}          View saved commands, Q&A & outputs")
    print(f"  {cyan('│')}  {bold_cyan('/feedback')}      View rejected commands logged for v2")
    print(f"  {cyan('│')}  {bold_cyan('/version')}       Show at-agent version\n")


def print_help() -> None:
    print(f"\n  {bold_cyan('@')} {bold('at-agent')} {dim(f'v{VERSION}')} — Local, safety-first macOS terminal assistant\n")
    print(f"  {bold('Examples')}")
    print(f"    {cyan('@')} list all mp4 files")
    print(f"    {cyan('@')} move my resume pdf from Downloads to Desktop")
    print(f"    {cyan('@')} delete all .tmp files in Downloads")
    print(f"    {cyan('@')}                    Open interactive mode (type / for commands)\n")
    print(f"  {bold('Safety')}")
    print(f"    {green('✓')} Read-only commands (ls, find, du, wc, grep...) run automatically.")
    print(f"    {yellow('!')} Moves, edits, and deletes ALWAYS ask [y/N/e(dit)] first.")
    print(f"    {cyan('?')} Broad or vague requests ask a quick clarifying question.\n")
    print(f"  {bold('Slash & @ Commands')}")
    print(f"    {bold_cyan('@help')}          Show this guide")
    print(f"    {bold_cyan('@model')}         Swap active model (@model 4b | 9b | <tag>)")
    print(f"    {bold_cyan('@diagnostics')}   Check Ollama, server & model status")
    print(f"    {bold_cyan('@thinking')}      Toggle thinking mode (on/off)")
    print(f"    {bold_cyan('@memory')}        Manage local notes (@memory add <note> | clear)")
    print(f"    {bold_cyan('@feedback')}      View saved feedback log")
    print(f"    {bold_cyan('@/')}             Pop up the quick command menu\n")


def run_doctor() -> int:
    think_state = "on" if is_thinking_enabled() else "off"
    mem_count = len(load_memory())
    print(f"\n  {bold_cyan('@')} {bold(f'at-agent v{VERSION} diagnostics')}")
    custom_url = os.environ.get("AT_API_URL")
    if custom_url:
        print(f"    {green('✓')} Backend:  custom OpenAI-compatible ({custom_url})")
        print(f"    {green('✓')} Model:    {model_name()}")
        print(f"    {green('✓')} Thinking: {think_state}  ·  Memory: {mem_count} item(s)\n")
        return 0
    ollama_bin = shutil.which("ollama")
    up = ollama_is_up()
    target = model_name()
    has = ollama_has_model(target) if up else False
    host, port = _parse_host_port()
    print(f"    {green('✓') if ollama_bin else red('✕')} Ollama binary: {ollama_bin or 'not found'}")
    print(f"    {green('✓') if up else red('✕')} Ollama server: {'running' if up else 'not running'} ({host}:{port})")
    print(f"    {green('✓') if has else red('✕')} Model ready:   {'yes' if has else 'no'} ({target})")
    print(f"    {green('✓')} Thinking:      {think_state}  ·  Memory: {mem_count} item(s)\n")
    return 0 if (up and has) else 1


def handle_model_cmd(rest: List[str]) -> int:
    cfg = load_config()
    current = model_name()
    if not rest:
        print(f"\n  {bold_cyan('┃')} {bold('Active Model')}: {bold_cyan(current)}")
        print(f"  {cyan('│')}  Presets: {bold_cyan('4b')} ({MODEL_PRESETS['4b']}) · {bold_cyan('9b')} ({MODEL_PRESETS['9b']})")
        print(f"  {cyan('│')}  {dim('Switch anytime with: /model 4b, /model 9b, or /model <ollama-tag>')}\n")
        return 0
    choice = rest[0].strip()
    target = MODEL_PRESETS.get(choice.lower(), choice)
    cfg["model"] = target
    save_config(cfg)
    print(f"\n  {green('✓')} Switched model to {bold_cyan(target)}\n")
    return 0


def handle_thinking_cmd(rest: List[str]) -> int:
    cfg = load_config()
    current = bool(cfg.get("thinking", True))
    if not rest:
        new_val = not current
    elif rest[0].lower() in ("on", "true", "1", "enable"):
        new_val = True
    elif rest[0].lower() in ("off", "false", "0", "disable"):
        new_val = False
    else:
        print(f"\n  Thinking mode is currently {bold('on' if current else 'off')}. Use `@thinking on` or `@thinking off`.\n")
        return 0
    cfg["thinking"] = new_val
    save_config(cfg)
    badge = green("ON") if new_val else yellow("OFF")
    note = "higher accuracy on tricky prompts" if new_val else "faster responses"
    print(f"\n  {green('✓')} Thinking mode is now {bold(badge)} ({note}).\n")
    return 0


def handle_memory_cmd(rest: List[str]) -> int:
    items = load_memory()
    if not rest:
        print(f"\n  {bold_cyan('┃')} {bold('Local Memory')} ({len(items)} saved)")
        if not items:
            print(f"  {cyan('│')}  No notes saved yet. Add one with: {bold_cyan('@memory add <note>')}\n")
        else:
            for idx, item in enumerate(items, 1):
                print(f"  {cyan('│')}  {idx}. {item}")
            print(f"  {cyan('│')}  {dim('Use @memory add <note> or @memory clear')}\n")
        return 0
    action = rest[0].lower()
    if action == "clear":
        save_memory([])
        print(f"\n  {green('✓')} Cleared all local memory notes.\n")
        return 0
    note = " ".join(rest[1:] if action == "add" else rest).strip()
    if note:
        items.append(note)
        save_memory(items)
        print(f"\n  {green('✓')} Remembered: {bold(note)}\n")
    return 0


def handle_logs_cmd(rest: List[str]) -> int:
    if rest and rest[0].lower() == "clear":
        if LOGS_FILE.exists():
            LOGS_FILE.unlink()
        print(f"\n  {green('✓')} Cleared session logs.\n")
        return 0
    if not LOGS_FILE.exists():
        print(f"\n  No runs logged yet ({LOGS_FILE}).\n")
        return 0
    lines = [ln for ln in LOGS_FILE.read_text(encoding="utf-8").splitlines() if ln.strip()]
    print(f"\n  {bold_cyan('┃')} {bold('Session Logs')} ({len(lines)} total, showing last {min(10, len(lines))})")
    for raw in lines[-10:]:
        try:
            rec = json.loads(raw)
        except Exception:
            continue
        ts = (rec.get("ts") or "")[:19].replace("T", " ")
        action = rec.get("action", "unknown")
        rc = rec.get("returncode")
        badge = green("✓") if (action in ("auto_ran", "approved", "edited_and_ran") and rc == 0) else (yellow("○") if action in ("rejected", "cancelled") else red("✕"))
        print(f"  {cyan('│')}  {badge} {dim(ts)}  {bold(rec.get('input', ''))}")
        for qa in rec.get("qa") or []:
            print(f"  {cyan('│')}      {cyan('?')} {qa.get('question')} → {qa.get('reply')}")
        cmd_shown = rec.get("final_cmd") or rec.get("proposed_cmd")
        if cmd_shown:
            print(f"  {cyan('│')}      {dim('$')} {style_command(cmd_shown)}  {dim(f'[{action}]')}")
    print(f"  {cyan('│')}  {dim(f'{LOGS_FILE}  (use /logs clear to reset)')}\n")
    return 0


def handle_feedback_cmd() -> int:
    if not FEEDBACK_FILE.exists():
        print(f"\n  No feedback logged yet ({FEEDBACK_FILE}).\n")
        return 0
    lines = [ln for ln in FEEDBACK_FILE.read_text(encoding="utf-8").splitlines() if ln.strip()]
    print(f"\n  {bold_cyan('┃')} {bold('Saved Feedback')} ({len(lines)} entries)")
    for raw in lines[-10:]:
        try:
            entry = json.loads(raw)
            print(f"  {cyan('│')}  @ {entry.get('instruction')} → {entry.get('note')}")
        except Exception:
            pass
    print(f"  {cyan('│')}  {dim(str(FEEDBACK_FILE))}\n")
    return 0


def prompt_edit_command(initial_cmd: str) -> Optional[str]:
    """Let the user edit a proposed command inline before running it."""
    try:
        import readline  # stdlib on macOS/Linux

        def _prefill() -> None:
            readline.insert_text(initial_cmd)
            readline.redisplay()

        readline.set_startup_hook(_prefill)
        try:
            edited = input(f"  {bold_cyan('✎')} Edit command: ").strip()
        finally:
            readline.set_startup_hook(None)
    except Exception:
        print(f"  Current: {cmd_pill(initial_cmd)}")
        try:
            edited = input(f"  {bold_cyan('✎')} New command (Enter to cancel): ").strip()
        except (EOFError, KeyboardInterrupt):
            return None
    return edited or None


def _exec_and_capture(cmd: str, cwd: str) -> subprocess.CompletedProcess:
    """Run shell command, stream its output to terminal, and return captured stdout/stderr for logs."""
    res = run_shell(cmd, cwd=cwd, capture=True)
    if res.stdout:
        sys.stdout.write(res.stdout)
        sys.stdout.flush()
    if res.stderr:
        sys.stderr.write(res.stderr)
        sys.stderr.flush()
    return res


def confirm_and_execute(cmd: str, risk: str, cwd: str, instruction: str) -> Tuple[int, Dict[str, Any]]:
    outcome: Dict[str, Any] = {
        "proposed_cmd": cmd,
        "final_cmd": cmd,
        "risk": risk,
        "action": "cancelled",
        "returncode": None,
        "stdout": "",
        "stderr": "",
    }
    if risk == "READ":
        print(f"\n  {cyan('│')} {dim('$')} {style_command(cmd)}\n")
        res = _exec_and_capture(cmd, cwd)
        outcome.update({"action": "auto_ran", "returncode": res.returncode, "stdout": (res.stdout or "")[:2000], "stderr": (res.stderr or "")[:500]})
        return res.returncode, outcome

    if risk == "DELETE":
        title, border_fn = "DELETE", bold_red
    elif risk == "MOVE":
        title, border_fn = "MOVE", bold_yellow
    else:
        title, border_fn = "WRITE", bold_yellow

    print()
    print(render_box(title, cmd, border_fn=border_fn))
    print()
    try:
        answer = input(f"  Run this command? {bold('[y/N/e(dit)]')}: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print(bold("\n  ○ Cancelled.\n"))
        return 130, outcome

    if answer in ("e", "edit"):
        edited = prompt_edit_command(cmd)
        if not edited:
            print(bold("  ○ Cancelled.\n"))
            return 0, outcome
        print()
        res = _exec_and_capture(edited, cwd)
        outcome.update({"final_cmd": edited, "action": "edited_and_ran", "returncode": res.returncode, "stdout": (res.stdout or "")[:2000], "stderr": (res.stderr or "")[:500]})
        return res.returncode, outcome

    if answer in ("y", "yes"):
        print()
        res = _exec_and_capture(cmd, cwd)
        outcome.update({"action": "approved", "returncode": res.returncode, "stdout": (res.stdout or "")[:2000], "stderr": (res.stderr or "")[:500]})
        return res.returncode, outcome

    outcome["action"] = "rejected"
    print(bold("  ○ Cancelled."))
    try:
        note = input("  Press Enter to exit, or note what you expected (saved locally): ").strip()
    except (EOFError, KeyboardInterrupt):
        note = ""
    if note:
        outcome["feedback"] = note
        save_feedback(instruction, cmd, cwd, note)
        print(f"  {green('✓')} Saved locally to {FEEDBACK_FILE}")
    print()
    return 0, outcome


def maybe_show_first_run_tip() -> None:
    try:
        if not TIP_MARKER.exists():
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            TIP_MARKER.touch()
            print(bold('\n  Tip: type "/" for commands like /logs, /memory, and /thinking.'))
    except OSError:
        pass


def run_agent(instruction: str, cwd: str, llm_fn=chat_completion) -> int:
    listing = get_folder_listing(cwd)
    extra_listing = get_targeted_listing(cwd, instruction, existing=listing)
    full_listing = f"{listing}\n\n{extra_listing}" if extra_listing else listing
    mem_items = load_memory()
    mem_block = ("\nUser preferences:\n" + "\n".join(f"- {m}" for m in mem_items)) if mem_items else ""
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Current folder ({cwd}):\n{full_listing}{mem_block}\n\n@ {instruction}"},
    ]
    log_record: Dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "cwd": cwd,
        "model": model_name(),
        "input": instruction,
        "inspects": [],
        "qa": [],
        "action": "error",
    }
    user_texts: List[str] = [instruction]

    inspects_used = 0
    while True:
        try:
            with Spinner("Thinking..."):
                raw_output = llm_fn(messages)
        except Exception as exc:
            print(red(f"  ✕ Model server error: {exc}"), file=sys.stderr)
            log_record["error"] = str(exc)
            append_log(log_record)
            return 1

        kind, payload = parse_model_output(raw_output)

        if kind == "inspect":
            if inspects_used >= MAX_INSPECTS:
                print(yellow("  ! Stopped: model reached max inspect limit without a final command."))
                log_record["error"] = "max_inspects_exceeded"
                append_log(log_record)
                return 1
            safe_ok, reason = is_safe_read_only(payload)
            if not safe_ok:
                print(red(f"  ✕ Blocked unsafe INSPECT command ({reason}): {payload}"))
                log_record["error"] = f"unsafe_inspect: {reason}"
                append_log(log_record)
                return 1
            inspects_used += 1
            print(f"  {bold_cyan('○')} Inspecting ({inspects_used}/{MAX_INSPECTS}): {cmd_pill(payload)}")
            try:
                res = run_shell(payload, cwd=cwd, capture=True, timeout=10)
                out_lines = (res.stdout or "").splitlines()[:80]
                obs = "\n".join(out_lines)
                if res.stderr.strip():
                    obs += "\n[stderr]\n" + res.stderr.strip()[:400]
                obs = obs[:3500] or "(no output)"
                rc_val = res.returncode
            except subprocess.TimeoutExpired:
                obs = "(inspect command timed out after 10s — narrow the folder or depth)"
                rc_val = 124
            log_record["inspects"].append({"cmd": payload, "rc": rc_val, "output": obs[:500]})

            messages.append({"role": "assistant", "content": raw_output})
            remaining = MAX_INSPECTS - inspects_used
            hint = (
                "Now reply with your final 'CMD: ...' or 'ASK: ...'."
                if remaining == 0
                else f"You have {remaining} INSPECT left, or reply with 'CMD: ...' / 'ASK: ...'."
            )
            messages.append({"role": "user", "content": f"INSPECT output (rc={rc_val}):\n{obs}\n\n{hint}"})
            continue

        if kind == "ask":
            wrapped = wrap_lines(payload, left_pad=4)
            print(f"\n  {bold_cyan('?')} {bold(wrapped)}\n")
            try:
                reply = input(f"  {bold_cyan('▸')} Reply (Enter to cancel): ").strip()
            except (EOFError, KeyboardInterrupt):
                print(bold("\n  ○ Cancelled.\n"))
                log_record["qa"].append({"question": payload, "reply": None})
                log_record["action"] = "cancelled"
                append_log(log_record)
                return 130
            if not reply:
                print(bold("  ○ Cancelled.\n"))
                log_record["qa"].append({"question": payload, "reply": ""})
                log_record["action"] = "cancelled"
                append_log(log_record)
                return 0
            log_record["qa"].append({"question": payload, "reply": reply})
            user_texts.append(reply)
            messages.append({"role": "assistant", "content": raw_output})
            messages.append({"role": "user", "content": reply})
            inspects_used = 0
            continue

        if kind == "cmd":
            risk = classify_command(payload)
            rc, outcome = confirm_and_execute(payload, risk, cwd, instruction)
            log_record.update(outcome)
            append_log(log_record)
            maybe_propose_memory(user_texts)
            maybe_show_first_run_tip()
            return rc

        print(yellow(f"  ! Unexpected model output: {payload}"))
        log_record["error"] = f"unexpected_output: {payload[:200]}"
        append_log(log_record)
        return 1


def dispatch_builtin(args: List[str]) -> Optional[int]:
    """Handle @help, @diagnostics, @thinking, @memory, @feedback, @/, etc. Returns exit code or None."""
    if not args:
        return None
    cmd = args[0].strip().lower()
    rest = args[1:]
    if cmd == "/":
        print_command_palette()
        return 0
    normalized = cmd.lstrip("/-")
    if normalized in ("h", "help"):
        print_help()
        return 0
    if normalized in ("v", "version"):
        print(f"at-agent {VERSION}")
        return 0
    if normalized in ("doctor", "diagnostics", "diag", "status"):
        return run_doctor()
    if normalized in ("model", "models"):
        return handle_model_cmd(rest)
    if normalized in ("thinking", "think"):
        return handle_thinking_cmd(rest)
    if normalized in ("memory", "mem"):
        return handle_memory_cmd(rest)
    if normalized in ("logs", "log", "history"):
        return handle_logs_cmd(rest)
    if normalized == "feedback":
        return handle_feedback_cmd()
    return None


def _slash_items() -> List[Tuple[str, str]]:
    think_state = "on" if is_thinking_enabled() else "off"
    mem_count = len(load_memory())
    return [
        ("/help", "Examples & safety rules"),
        ("/model", f"Swap model ({model_name()})"),
        ("/diagnostics", "Check Ollama, server & model status"),
        ("/thinking", f"Toggle thinking mode ({think_state})"),
        ("/memory", f"Local preferences ({mem_count} saved)"),
        ("/logs", "View saved commands, Q&A & outputs"),
        ("/feedback", "View rejected commands logged for v2"),
        ("/version", "Show at-agent version"),
        ("/quit", "Exit back to terminal"),
    ]


def _char_display_width(ch: str) -> int:
    if ch in ("\n", "\r"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def _text_display_width(text: str) -> int:
    return sum(_char_display_width(c) for c in text)


def _cursor_row_for_text(prompt_width: int, text: str, cols: int) -> int:
    """Return 0-indexed wrapped terminal row where the cursor sits after printing prompt + text."""
    cols = max(10, cols)
    lines = text.split("\n")
    total_rows = 0
    for idx, line in enumerate(lines):
        w = (prompt_width if idx == 0 else 0) + _text_display_width(line)
        total_rows += 1 if w == 0 else ((w - 1) // cols) + 1
    return max(0, total_rows - 1)


class _InlinePromptRenderer:
    """Multi-row-aware prompt + `/` dropdown renderer so wrapped lines never duplicate."""

    def __init__(self) -> None:
        self.prev_cursor_row = 0
        self.menu_lines = 0
        self.sel = 0
        self.prompt = f"{bold_cyan('›')} "
        self.prompt_width = 2
        self.ghost_raw = "ask anything, / for commands, Esc or /quit to exit"

    def clear(self, out: Any) -> None:
        if self.prev_cursor_row > 0:
            out.write(f"\033[{self.prev_cursor_row}A\r\033[J")
        elif self.menu_lines > 0:
            out.write("\r\033[J")
        else:
            out.write("\r\033[2K")
        self.prev_cursor_row = 0
        self.menu_lines = 0

    def render(self, out: Any, text: str, cols: Optional[int] = None) -> List[Tuple[str, str]]:
        if cols is None:
            cols = shutil.get_terminal_size((80, 24)).columns
        cols = max(10, cols)
        self.clear(out)
        if not text:
            max_ghost = max(0, cols - self.prompt_width - 1)
            ghost_str = self.ghost_raw[:max_ghost]
            out.write(f"{self.prompt}{dim(ghost_str)}\r\033[{self.prompt_width}C")
            out.flush()
            self.prev_cursor_row = 0
            return []

        display_text = text.replace("\n", "\r\n")
        out.write(f"{self.prompt}{display_text}")
        cursor_row = _cursor_row_for_text(self.prompt_width, text, cols)

        matches: List[Tuple[str, str]] = []
        if text.startswith("/") and " " not in text and "\n" not in text:
            low = text.lower()
            matches = [(c, d) for c, d in _slash_items() if c.startswith(low)]
            if matches:
                self.sel = max(0, min(self.sel, len(matches) - 1))
                for idx, (cmd_s, desc) in enumerate(matches):
                    pointer = bold_cyan("▸") if idx == self.sel else " "
                    label = bold_cyan(f"{cmd_s:<14}") if idx == self.sel else f"{cmd_s:<14}"
                    out.write(f"\r\n\033[2K  {pointer} {label} {dim(desc)}")
                self.menu_lines = len(matches)
                out.write(f"\033[{self.menu_lines}A")
                col = (self.prompt_width + _text_display_width(text)) % cols
                out.write(f"\r\033[{col}C" if col > 0 else "\r")

        self.prev_cursor_row = cursor_row
        out.flush()
        return matches


def read_inline_line(initial_text: str = "") -> Optional[str]:
    """Read input inside the dedicated CLI with a live `/` dropdown (no `@` needed)."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        try:
            return input("› ").strip()
        except (EOFError, KeyboardInterrupt):
            return None

    import termios
    import tty

    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    buf: List[str] = list(initial_text)
    renderer = _InlinePromptRenderer()

    def _read_char() -> str:
        raw = os.read(fd, 1)
        if not raw:
            return ""
        first = raw[0]
        if first < 0x80:
            return raw.decode("ascii", errors="ignore")
        need = 1 if (first & 0xE0) == 0xC0 else (2 if (first & 0xF0) == 0xE0 else 3)
        while len(raw) < 1 + need:
            chunk = os.read(fd, 1)
            if not chunk:
                break
            raw += chunk
        return raw.decode("utf-8", errors="ignore")

    try:
        tty.setraw(fd)
        matches = renderer.render(sys.stdout, "".join(buf))
        while True:
            ch = _read_char()
            if not ch or ch in ("\x03", "\x04"):  # EOF / Ctrl+C / Ctrl+D
                renderer.clear(sys.stdout)
                sys.stdout.flush()
                return None
            if ch in ("\r", "\n"):
                text = "".join(buf).strip()
                renderer.clear(sys.stdout)
                if not text:
                    sys.stdout.write("\r\n")
                    sys.stdout.flush()
                    return ""
                if matches and text.startswith("/") and " " not in text:
                    chosen = matches[renderer.sel][0]
                    sys.stdout.write(f"{renderer.prompt}{chosen}\r\n")
                    sys.stdout.flush()
                    return chosen
                sys.stdout.write(f"{renderer.prompt}{text.replace(chr(10), chr(13) + chr(10))}\r\n")
                sys.stdout.flush()
                return text
            if ch == "\t":  # Tab completes highlighted slash command
                if matches:
                    buf = list(matches[renderer.sel][0] + " ")
                    renderer.sel = 0
                    matches = renderer.render(sys.stdout, "".join(buf))
                continue
            if ch in ("\x7f", "\b"):  # Backspace
                if buf:
                    buf.pop()
                    renderer.sel = 0
                    matches = renderer.render(sys.stdout, "".join(buf))
                continue
            if ch == "\x15":  # Ctrl+U clears line
                if buf:
                    buf.clear()
                    renderer.sel = 0
                    matches = renderer.render(sys.stdout, "")
                continue
            if ch == "\x17":  # Ctrl+W deletes last word
                if buf:
                    while buf and buf[-1].isspace():
                        buf.pop()
                    while buf and not buf[-1].isspace():
                        buf.pop()
                    renderer.sel = 0
                    matches = renderer.render(sys.stdout, "".join(buf))
                continue
            if ch == "\x1b":  # Escape or CSI/SS3 arrow sequence
                ready, _, _ = select.select([fd], [], [], 0.05)
                if not ready:
                    renderer.clear(sys.stdout)
                    sys.stdout.flush()
                    return None
                nxt = _read_char()
                if nxt in ("[", "O"):
                    seq = ""
                    while True:
                        b = _read_char()
                        if not b:
                            break
                        seq += b
                        if 0x40 <= ord(b[0]) <= 0x7E or len(seq) > 8:
                            break
                    if seq == "A" and matches:
                        renderer.sel = (renderer.sel - 1) % len(matches)
                        matches = renderer.render(sys.stdout, "".join(buf))
                    elif seq == "B" and matches:
                        renderer.sel = (renderer.sel + 1) % len(matches)
                        matches = renderer.render(sys.stdout, "".join(buf))
                continue
            if ch >= " ":
                buf.append(ch)
                renderer.sel = 0
                matches = renderer.render(sys.stdout, "".join(buf))
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)


def _execute_cli_line(line: str) -> bool:
    """Run one line inside the dedicated CLI. Returns False if user asked to quit."""
    if not line:
        return True
    if line.lower() in ("/quit", "/exit", "quit", "exit"):
        return False
    parts = line.split()
    builtin_rc = dispatch_builtin(parts)
    if builtin_rc is not None:
        return True
    if parts[0].startswith("/"):
        print(yellow(f"  Unknown command: {parts[0]}  (type / to see all commands)\n"))
        return True
    err = ensure_backend_ready()
    if err:
        print(red(f"  ✕ {err}\n"), file=sys.stderr)
        return True
    run_agent(line, cwd=os.getcwd())
    return True


def run_interactive(initial_args: Optional[List[str]] = None) -> int:
    """Dedicated `@` CLI harness: runs optional initial request, then stays open without `@`."""
    next_prefill = ""
    if initial_args:
        if initial_args == ["/"]:
            next_prefill = "/"
        else:
            if not _execute_cli_line(" ".join(initial_args).strip()):
                return 0

    while True:
        line = read_inline_line(next_prefill)
        next_prefill = ""
        if line is None:
            return 0
        if not _execute_cli_line(line):
            return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args in (["-v"], ["--version"], ["--doctor"]):
        return dispatch_builtin(args) or 0
    return run_interactive(args if args else None)


if __name__ == "__main__":
    sys.exit(main())
