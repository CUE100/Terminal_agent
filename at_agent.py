#!/usr/bin/env python3
"""at-agent: Local, safety-first `@` terminal assistant for macOS.

Zero external dependencies (Python 3.9+ stdlib only).
100% prompt and folder-listing parity with Terminal copilot 220 Agent v4.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import threading
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

VERSION = "0.1.0"
DEFAULT_MODEL = "hf.co/Sulphate00/terminal-agent-qwen35-4b-gguf:Q4_K_M"
DEFAULT_OLLAMA_HOST = "localhost"
DEFAULT_OLLAMA_PORT = 11434
MAX_INSPECTS = 2
STATE_DIR = Path.home() / ".at-agent"
FEEDBACK_FILE = STATE_DIR / "feedback.jsonl"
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
    "cat", "stat", "file", "du", "df", "pwd", "sort", "uniq", "cut", "awk",
    "tr", "basename", "dirname", "readlink", "echo", "printf", "which", "whoami", "uname", "date", "git",
}

INSPECT_FORBIDDEN_SUBSTRINGS = (
    ">", ">>", "`", "$(", " -delete", " -exec", " -ok", "rm ", "mv ", "cp ",
    "mkdir ", "rmdir ", "touch ", "chmod ", "chown ", "tee ", "dd ", "ln ",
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


def cmd_pill(text: str) -> str:
    """Sleek charcoal command bar readable on any light, dark, or tinted terminal background."""
    return _c("1;97;48;5;236", f"  {text}  ") if USE_COLOR else text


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
        return host or DEFAULT_OLLAMA_HOST, int(port_s) if port_s.isdigit() else DEFAULT_OLLAMA_PORT
    parsed = urllib.parse.urlparse(raw)
    return parsed.hostname or DEFAULT_OLLAMA_HOST, parsed.port or DEFAULT_OLLAMA_PORT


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
    return os.environ.get("AT_OLLAMA_MODEL", DEFAULT_MODEL)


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


def ensure_backend_ready() -> Optional[str]:
    """Verify Ollama server (or custom AT_API_URL) and model are ready."""
    if os.environ.get("AT_API_URL"):
        return None
    if not ollama_is_up():
        return (
            "Local Ollama server is not running.\n"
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
    no_think = os.environ.get("AT_NO_THINK", "").strip().lower() in ("1", "true", "yes")
    payload: Dict[str, Any] = {
        "model": model_name(),
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.0, "num_predict": 512 if no_think else 1024},
    }
    if no_think:
        payload["think"] = False
    res = _local_json_request(host, port, "/api/chat", payload=payload, timeout=120)
    msg = res.get("message", {})
    content = (msg.get("content") or "").strip()
    if not content and msg.get("thinking"):
        for line in reversed(msg["thinking"].splitlines()):
            if re.match(r"^(INSPECT|CMD|ASK):\s*.+", line.strip()):
                return line.strip()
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


def print_help() -> None:
    print(f"\n  {bold_cyan('@')} {bold('at-agent')} {dim(f'v{VERSION}')} — Local, safety-first macOS terminal assistant\n")
    print(f"  {bold('Examples')}")
    print(f"    {cyan('@')} list all mp4 files")
    print(f"    {cyan('@')} list my largest files in Downloads")
    print(f"    {cyan('@')} move my resume pdf from Downloads to Desktop")
    print(f"    {cyan('@')} delete all .tmp files in Downloads\n")
    print(f"  {bold('Safety')}")
    print(f"    {green('✓')} Read-only commands (ls, find, du, wc, grep...) run automatically.")
    print(f"    {yellow('!')} Moves, edits, and deletes ALWAYS ask for [y/N] confirmation first.")
    print(f"    {cyan('?')} Broad or vague requests ask a quick clarifying question.\n")
    print(f"  {bold('Commands')}")
    print("    @ help        Show this help")
    print("    @ --doctor    Check Ollama/backend and model status")
    print("    @ --version   Show version\n")
    print(f"  {bold('Environment')}")
    print(f"    AT_OLLAMA_MODEL  Default: {dim(DEFAULT_MODEL)}")
    print("    AT_API_URL       Optional OpenAI-compatible URL (llama-server / LM Studio)\n")


def run_doctor() -> int:
    print(f"\n  {bold_cyan('@')} {bold(f'at-agent v{VERSION} diagnostics')}")
    custom_url = os.environ.get("AT_API_URL")
    if custom_url:
        print(f"    {green('✓')} Backend: custom OpenAI-compatible ({custom_url})")
        print(f"    {green('✓')} Model:   {model_name()}\n")
        return 0
    ollama_bin = shutil.which("ollama")
    up = ollama_is_up()
    target = model_name()
    has = ollama_has_model(target) if up else False
    host, port = _parse_host_port()
    print(f"    {green('✓') if ollama_bin else red('✕')} Ollama binary: {ollama_bin or 'not found'}")
    print(f"    {green('✓') if up else red('✕')} Ollama server: {'running' if up else 'not running'} ({host}:{port})")
    print(f"    {green('✓') if has else red('✕')} Model ready:   {'yes' if has else 'no'} ({target})\n")
    return 0 if (up and has) else 1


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


def confirm_and_execute(cmd: str, risk: str, cwd: str, instruction: str) -> int:
    if risk == "READ":
        print(f"\n  {cmd_pill(f'$ {cmd}')}\n")
        res = run_shell(cmd, cwd=cwd, capture=False)
        return res.returncode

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
        return 130

    if answer in ("e", "edit"):
        edited = prompt_edit_command(cmd)
        if not edited:
            print(bold("  ○ Cancelled.\n"))
            return 0
        print()
        res = run_shell(edited, cwd=cwd, capture=False)
        return res.returncode

    if answer in ("y", "yes"):
        print()
        res = run_shell(cmd, cwd=cwd, capture=False)
        return res.returncode

    print(bold("  ○ Cancelled."))
    try:
        note = input("  Press Enter to exit, or note what you expected (saved locally): ").strip()
    except (EOFError, KeyboardInterrupt):
        note = ""
    if note:
        save_feedback(instruction, cmd, cwd, note)
        print(f"  {green('✓')} Saved locally to {FEEDBACK_FILE}")
    print()
    return 0


def maybe_show_first_run_tip() -> None:
    try:
        if not TIP_MARKER.exists():
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            TIP_MARKER.touch()
            print(bold('\n  Tip: run "@ help" for examples anytime.'))
    except OSError:
        pass


def run_agent(instruction: str, cwd: str, llm_fn=chat_completion) -> int:
    listing = get_folder_listing(cwd)
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Current folder ({cwd}):\n{listing}\n\n@ {instruction}"},
    ]

    inspects_used = 0
    while True:
        try:
            with Spinner("Thinking..."):
                raw_output = llm_fn(messages)
        except Exception as exc:
            print(red(f"  ✕ Model server error: {exc}"), file=sys.stderr)
            return 1

        kind, payload = parse_model_output(raw_output)

        if kind == "inspect":
            if inspects_used >= MAX_INSPECTS:
                print(yellow("  ! Stopped: model reached max inspect limit without a final command."))
                return 1
            safe_ok, reason = is_safe_read_only(payload)
            if not safe_ok:
                print(red(f"  ✕ Blocked unsafe INSPECT command ({reason}): {payload}"))
                return 1
            inspects_used += 1
            print(f"  {bold_cyan('○')} Inspecting ({inspects_used}/{MAX_INSPECTS}): {cmd_pill(payload)}")
            res = run_shell(payload, cwd=cwd, capture=True, timeout=10)
            out_lines = (res.stdout or "").splitlines()[:60]
            obs = "\n".join(out_lines)
            if res.stderr.strip():
                obs += "\n[stderr]\n" + res.stderr.strip()[:400]
            obs = obs[:2500] or "(no output)"

            messages.append({"role": "assistant", "content": raw_output})
            remaining = MAX_INSPECTS - inspects_used
            hint = (
                "Now reply with your final 'CMD: ...' or 'ASK: ...'."
                if remaining == 0
                else f"You have {remaining} INSPECT left, or reply with 'CMD: ...' / 'ASK: ...'."
            )
            messages.append({"role": "user", "content": f"INSPECT output (rc={res.returncode}):\n{obs}\n\n{hint}"})
            continue

        if kind == "ask":
            wrapped = wrap_lines(payload, left_pad=4)
            print(f"\n  {bold_cyan('?')} {bold(wrapped)}\n")
            try:
                reply = input(f"  {bold_cyan('▸')} Reply (Enter to cancel): ").strip()
            except (EOFError, KeyboardInterrupt):
                print(bold("\n  ○ Cancelled.\n"))
                return 130
            if not reply:
                print(bold("  ○ Cancelled.\n"))
                return 0
            messages.append({"role": "assistant", "content": raw_output})
            messages.append({"role": "user", "content": reply})
            inspects_used = 0
            continue

        if kind == "cmd":
            risk = classify_command(payload)
            rc = confirm_and_execute(payload, risk, cwd, instruction)
            maybe_show_first_run_tip()
            return rc

        print(yellow(f"  ! Unexpected model output: {payload}"))
        return 1


def main(argv: Optional[List[str]] = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help", "help"):
        print_help()
        return 0
    if args[0] in ("-v", "--version"):
        print(f"at-agent {VERSION}")
        return 0
    if args[0] == "--doctor":
        return run_doctor()

    err = ensure_backend_ready()
    if err:
        print(red(f"  ✕ {err}"), file=sys.stderr)
        return 1

    instruction = " ".join(args).strip()
    return run_agent(instruction, cwd=os.getcwd())


if __name__ == "__main__":
    sys.exit(main())
