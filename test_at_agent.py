#!/usr/bin/env python3
"""Unit tests for at_agent.py (runs locally with zero network/Ollama needed)."""
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import at_agent


class TestAtAgent(unittest.TestCase):
    def test_parse_variants(self):
        self.assertEqual(at_agent.parse_model_output("CMD: ls Downloads"), ("cmd", "ls Downloads"))
        self.assertEqual(at_agent.parse_model_output("INSPECT: ls -la"), ("inspect", "ls -la"))
        self.assertEqual(
            at_agent.parse_model_output("<think>checking</think>\nASK: Which folder?"),
            ("ask", "Which folder?"),
        )
        kind, _ = at_agent.parse_model_output("line 1\nline 2")
        self.assertEqual(kind, "bad_format")

    def test_read_only_safety(self):
        self.assertTrue(at_agent.is_safe_read_only("find Downloads -name '*.mp4'")[0])
        self.assertTrue(at_agent.is_safe_read_only("find Downloads -name '*.mp4' 2>/dev/null")[0])
        self.assertTrue(at_agent.is_safe_read_only("git -C repo status")[0])
        self.assertFalse(at_agent.is_safe_read_only("find Downloads -name '*.mp4' -delete")[0])
        self.assertFalse(at_agent.is_safe_read_only("rm -rf Downloads/*.tmp")[0])
        self.assertFalse(at_agent.is_safe_read_only("ls > out.txt")[0])
        self.assertFalse(at_agent.is_safe_read_only("git reset --hard")[0])

    def test_classify_command(self):
        self.assertEqual(at_agent.classify_command("ls -lh Downloads"), "READ")
        self.assertEqual(at_agent.classify_command("find Downloads -type f 2>/dev/null"), "READ")
        self.assertEqual(at_agent.classify_command("mv Downloads/a.pdf Desktop/"), "MOVE")
        self.assertEqual(at_agent.classify_command("rm Downloads/old.tmp"), "DELETE")
        self.assertEqual(at_agent.classify_command("mkdir -p Projects/demo"), "WRITE")
        self.assertEqual(at_agent.classify_command("ls Downloads > out.txt"), "WRITE")

    def test_folder_listing_skips_system_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "Library").mkdir()
            Path(tmp, ".Trash").mkdir()
            Path(tmp, "Downloads").mkdir()
            Path(tmp, "Downloads", "clip.mp4").write_text("x", encoding="utf-8")
            Path(tmp, "Pictures", "Photos Library.photoslibrary").mkdir(parents=True)
            listing = at_agent.get_folder_listing(tmp)
            self.assertIn("./Downloads", listing)
            self.assertIn("./Downloads/clip.mp4", listing)
            self.assertIn("./Pictures/Photos Library.photoslibrary (photos library)", listing)
            self.assertNotIn("Library\n", listing)
            self.assertNotIn(".Trash", listing)

    def test_inspect_then_read_cmd_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "Downloads").mkdir()
            Path(tmp, "Downloads", "notes.txt").write_text("hello\n", encoding="utf-8")
            responses = iter([
                "INSPECT: ls Downloads",
                "CMD: ls Downloads",
            ])
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = at_agent.run_agent("list Downloads", cwd=tmp, llm_fn=lambda msgs: next(responses))
            self.assertEqual(rc, 0)
            self.assertIn("Inspecting (1/2): ls Downloads", buf.getvalue())

    def test_ask_then_delete_rejected_safely(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp, "Downloads", "junk.tmp")
            target.parent.mkdir()
            target.write_text("keep", encoding="utf-8")
            responses = iter([
                "ASK: Which folder should I delete .tmp files from?",
                "CMD: rm Downloads/junk.tmp",
            ])
            # Reply "Downloads", then reject deletion with "n", then skip feedback note ""
            with mock.patch("builtins.input", side_effect=["Downloads", "n", ""]):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = at_agent.run_agent("delete all tmp files", cwd=tmp, llm_fn=lambda msgs: next(responses))
            self.assertEqual(rc, 0)
            self.assertTrue(target.exists(), "File must NOT be deleted when user chooses N")

    def test_edit_command_before_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            created = Path(tmp, "edited.txt")
            responses = iter(["CMD: touch wrong.txt"])
            with mock.patch("builtins.input", side_effect=["e", "touch edited.txt"]):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = at_agent.run_agent("create file", cwd=tmp, llm_fn=lambda msgs: next(responses))
            self.assertEqual(rc, 0)
            self.assertTrue(created.exists())
            self.assertFalse(Path(tmp, "wrong.txt").exists())

    def test_auto_starts_ollama_when_down(self):
        with mock.patch.object(at_agent, "ollama_is_up", return_value=False), \
             mock.patch.object(at_agent, "start_ollama_silently", return_value=True) as start_mock, \
             mock.patch.object(at_agent, "ollama_has_model", return_value=True):
            self.assertIsNone(at_agent.ensure_backend_ready())
            start_mock.assert_called_once()

    def test_unified_cli_harness_runs_initial_and_loops_until_quit(self):
        with mock.patch.object(at_agent, "read_inline_line", side_effect=["/version", "/quit"]):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = at_agent.main(["/help"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("at-agent", out)
        self.assertIn(at_agent.VERSION, out)

    def test_logs_record_inspect_qa_cmd_and_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp, "logs.jsonl")
            mem_file = Path(tmp, "memory.json")
            Path(tmp, "Downloads").mkdir()
            Path(tmp, "Downloads", "demo.mp4").write_text("vid", encoding="utf-8")
            responses = iter([
                "INSPECT: ls Downloads",
                "ASK: Which folder should I search?",
                "CMD: ls Downloads",
            ])
            with mock.patch.object(at_agent, "LOGS_FILE", log_file), \
                 mock.patch.object(at_agent, "MEMORY_FILE", mem_file), \
                 mock.patch.object(at_agent, "STATE_DIR", Path(tmp)), \
                 mock.patch("builtins.input", side_effect=["Downloads"]):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = at_agent.run_agent("find videos", cwd=tmp, llm_fn=lambda msgs: next(responses))
            self.assertEqual(rc, 0)
            self.assertTrue(log_file.exists())
            rec = __import__("json").loads(log_file.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(rec["input"], "find videos")
            self.assertEqual(len(rec["inspects"]), 1)
            self.assertEqual(rec["qa"], [{"question": "Which folder should I search?", "reply": "Downloads"}])
            self.assertEqual(rec["final_cmd"], "ls Downloads")
            self.assertEqual(rec["action"], "auto_ran")
            self.assertIn("demo.mp4", rec["stdout"])

    def test_memory_suggestion_requires_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem_file = Path(tmp, "memory.json")
            with mock.patch.object(at_agent, "MEMORY_FILE", mem_file), \
                 mock.patch.object(at_agent, "STATE_DIR", Path(tmp)):
                # Rejected -> not saved
                with mock.patch("builtins.input", return_value="n"):
                    with redirect_stdout(io.StringIO()):
                        at_agent.maybe_propose_memory(["always save videos in Movies/Clips"])
                self.assertEqual(at_agent.load_memory(), [])
                # Approved -> saved
                with mock.patch("builtins.input", return_value="y"):
                    with redirect_stdout(io.StringIO()):
                        at_agent.maybe_propose_memory(["always save videos in Movies/Clips"])
                self.assertEqual(at_agent.load_memory(), ["always save videos in Movies/Clips"])

    def test_wrapped_multiline_renderer_clears_previous_rows(self):
        self.assertEqual(at_agent._cursor_row_for_text(2, "hello", cols=80), 0)
        self.assertEqual(at_agent._cursor_row_for_text(2, "a" * 78, cols=80), 0)
        self.assertEqual(at_agent._cursor_row_for_text(2, "a" * 79, cols=80), 1)
        self.assertEqual(at_agent._cursor_row_for_text(2, "line1\nline2", cols=80), 1)

        renderer = at_agent._InlinePromptRenderer()
        out = io.StringIO()
        renderer.render(out, "a" * 40, cols=40)
        self.assertEqual(renderer.prev_cursor_row, 1)
        out.truncate(0)
        out.seek(0)
        renderer.render(out, "a" * 41, cols=40)
        rendered = out.getvalue()
        self.assertTrue(rendered.startswith("\033[1A\r\033[J"))

        out.truncate(0)
        out.seek(0)
        renderer.render(out, "", cols=20)
        self.assertEqual(renderer.prev_cursor_row, 0)

    def test_targeted_listing_sees_files_first_on_inspect(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp, "Projects", "myapp")
            app_dir.mkdir(parents=True)
            (app_dir / "main.py").write_text("print(1)", encoding="utf-8")
            (app_dir / ".secret").write_text("hidden", encoding="utf-8")
            (app_dir / "node_modules").mkdir()
            captured_msgs = []

            def fake_llm(msgs):
                captured_msgs.append(msgs)
                return "CMD: ls Projects/myapp"

            with redirect_stdout(io.StringIO()):
                rc = at_agent.run_agent("inspect Projects/myapp", cwd=tmp, llm_fn=fake_llm)
            self.assertEqual(rc, 0)
            first_user_msg = captured_msgs[0][1]["content"]
            self.assertIn("./Projects/myapp/main.py", first_user_msg)
            self.assertNotIn(".secret", first_user_msg)
            self.assertNotIn("node_modules", first_user_msg)

    def test_find_write_flags_and_bind_host_and_inspect_timeout(self):
        self.assertFalse(at_agent.is_safe_read_only("find . -fprintf out.txt %p")[0])
        with mock.patch.dict(os.environ, {"OLLAMA_HOST": "0.0.0.0:11434"}):
            self.assertEqual(at_agent._parse_host_port(), ("localhost", 11434))

        with tempfile.TemporaryDirectory() as tmp:
            responses = iter(["INSPECT: find .", "CMD: ls ."])
            with mock.patch.object(
                at_agent,
                "run_shell",
                side_effect=[
                    at_agent.subprocess.TimeoutExpired(cmd="find .", timeout=10),
                    at_agent.subprocess.CompletedProcess(args=["bash"], returncode=0, stdout="", stderr=""),
                ],
            ):
                with redirect_stdout(io.StringIO()):
                    rc = at_agent.run_agent("list files", cwd=tmp, llm_fn=lambda msgs: next(responses))
            self.assertEqual(rc, 0)


    def test_model_presets_and_swapper(self):
        self.assertTrue(at_agent.is_safe_read_only("jq '.port' config.json")[0])
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp, "config.json")
            with mock.patch.object(at_agent, "CONFIG_FILE", cfg_file), \
                 mock.patch.object(at_agent, "STATE_DIR", Path(tmp)), \
                 mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("AT_OLLAMA_MODEL", None)
                self.assertEqual(at_agent.model_name(), at_agent.MODEL_PRESETS["4b"])
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(at_agent.dispatch_builtin(["/model", "9b"]), 0)
                self.assertEqual(at_agent.model_name(), at_agent.MODEL_PRESETS["9b"])
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(at_agent.dispatch_builtin(["/model", "custom:latest"]), 0)
                self.assertEqual(at_agent.model_name(), "custom:latest")
                with mock.patch.dict(os.environ, {"AT_OLLAMA_MODEL": "4b"}):
                    self.assertEqual(at_agent.model_name(), at_agent.MODEL_PRESETS["4b"])

if __name__ == "__main__":
    unittest.main()
