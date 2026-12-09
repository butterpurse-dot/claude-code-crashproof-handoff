"""Tests for bin/session_wrap.py.

Run from the repo root:
    python3 -m unittest discover -s tests -v
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join("bin", "session_wrap.py")

TAG_FOO = "\u2605READ FIRST FOR FOO (current)\u2605"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="swtest-")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.mem = os.path.join(self.tmp, "mem")
        self.config_file = os.path.join(self.tmp, "config.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers ----------------------------------------------------------
    def write_config(self, cfg):
        with open(self.config_file, "w", encoding="utf-8") as handle:
            json.dump(cfg, handle)

    def write_raw_config(self, text):
        with open(self.config_file, "w", encoding="utf-8") as handle:
            handle.write(text)

    def prompt_file(self, text="Resume the work."):
        path = os.path.join(self.tmp, "prompt.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def run_cli(self, *args, home=None, extra_env=None):
        env = dict(os.environ)
        env["HOME"] = home or self.home
        env["SESSION_WRAP_CONFIG"] = self.config_file
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, SCRIPT] + list(args),
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )

    def memory_file(self):
        return os.path.join(self.mem, "MEMORY.md")

    def read_memory(self):
        with open(self.memory_file(), "r", encoding="utf-8") as handle:
            return handle.read()


# --------------------------------------------------------------------------- #
# config / defaults
# --------------------------------------------------------------------------- #
class TestConfig(Base):
    def test_defaults_when_no_config_file(self):
        self.assertFalse(os.path.exists(self.config_file))
        proc = self.run_cli("paths", "--project", "foo")
        self.assertEqual(json.loads(proc.stdout)["memory_dir"],  # no ~/.claude: the tool-neutral dir
                         os.path.join(self.home, ".session-wrap", "memory"))
        os.makedirs(os.path.join(self.home, ".claude"))
        proc = self.run_cli("paths", "--project", "foo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        slug = re.sub(r"[^A-Za-z0-9]", "-", self.home)
        expected = os.path.join(self.home, ".claude", "projects", slug, "memory")
        self.assertEqual(data["memory_dir"], expected)
        self.assertEqual(data["memory_index"], os.path.join(expected, "MEMORY.md"))

        proc = self.run_cli("config", "--project", "foo")
        data = json.loads(proc.stdout)
        self.assertFalse(data["config_found"])
        self.assertEqual(data["mode"], "on-demand")
        self.assertEqual(
            data["successor"],
            {
                "enabled": True,
                "harness": "claude-rc",
                "permission_mode": "default",
                "max_gen": 5,
                "command": [],
            },
        )

    def test_top_level_override(self):
        self.write_config({"successor": {"max_gen": 2, "permission_mode": "acceptEdits"}})
        proc = self.run_cli("config", "--project", "foo")
        data = json.loads(proc.stdout)
        self.assertTrue(data["config_found"])
        self.assertEqual(data["successor"]["max_gen"], 2)
        self.assertEqual(data["successor"]["permission_mode"], "acceptEdits")
        self.assertEqual(data["successor"]["harness"], "claude-rc")

    def test_project_override_beats_top_level(self):
        self.write_config(
            {
                "successor": {"max_gen": 2, "enabled": True},
                "projects": {"foo": {"successor": {"max_gen": 7, "enabled": False}}},
            }
        )
        data = json.loads(self.run_cli("config", "--project", "foo").stdout)
        self.assertEqual(data["successor"]["max_gen"], 7)
        self.assertFalse(data["successor"]["enabled"])

    def test_other_project_unaffected(self):
        self.write_config(
            {
                "successor": {"max_gen": 2},
                "projects": {"foo": {"successor": {"max_gen": 7, "enabled": False}}},
            }
        )
        data = json.loads(self.run_cli("config", "--project", "bar").stdout)
        self.assertEqual(data["successor"]["max_gen"], 2)
        self.assertTrue(data["successor"]["enabled"])

    def test_bad_configs_exit_2(self):
        self.write_config({"successor": {"harness": "bogus"}})
        self.assertEqual(self.run_cli("paths", "--project", "foo").returncode, 2)

        self.write_config({"memory_dir": 5})
        self.assertEqual(self.run_cli("paths", "--project", "foo").returncode, 2)

        self.write_config({"successor": {"max_gen": "5"}})
        self.assertEqual(self.run_cli("paths", "--project", "foo").returncode, 2)

        self.write_config({"successor": {"enabled": "yes"}})
        self.assertEqual(self.run_cli("paths", "--project", "foo").returncode, 2)

        self.write_config({"successor": {"command": "echo"}})
        self.assertEqual(self.run_cli("paths", "--project", "foo").returncode, 2)

        self.write_raw_config("{not valid json")
        proc = self.run_cli("paths", "--project", "foo")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("session-wrap: bad config", proc.stderr)


# --------------------------------------------------------------------------- #
# paths / project name
# --------------------------------------------------------------------------- #
class TestPaths(Base):
    def test_slug_home_styles(self):
        for home, slug in (("/home/x", "-home-x"), ("/Users/y", "-Users-y")):
            proc = self.run_cli("--tool", "claude", "paths", "--project", "foo", home=home)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(
                data["memory_dir"],
                os.path.join(home, ".claude", "projects", slug, "memory"),
            )

    def test_memory_dir_override_with_tilde(self):
        self.write_config({"memory_dir": "~/mymem"})
        data = json.loads(self.run_cli("paths", "--project", "foo").stdout)
        self.assertEqual(data["memory_dir"], os.path.join(self.home, "mymem"))

    def test_bad_date_exit_2(self):
        for bad in ("2025131", "20251301", "20250230"):
            proc = self.run_cli("paths", "--project", "foo", "--date", bad)
            self.assertEqual(proc.returncode, 2, bad)

    def test_good_date(self):
        data = json.loads(
            self.run_cli("paths", "--project", "foo", "--date", "20260102").stdout
        )
        self.assertTrue(data["handoff"].endswith("project_foo_handoff_20260102.md"))

    def test_project_name_validation(self):
        proc = self.run_cli("paths", "--project", "Foo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(
            os.path.basename(data["handoff"]).startswith("project_foo_handoff_")
        )

        self.assertEqual(self.run_cli("paths", "--project", "../x").returncode, 2)
        self.assertEqual(self.run_cli("paths", "--project", "-bad").returncode, 2)


# --------------------------------------------------------------------------- #
# successor
# --------------------------------------------------------------------------- #
class TestSuccessor(Base):
    def test_disabled_starts_nothing(self):
        marker = os.path.join(self.tmp, "started.txt")
        code = "open(%r, 'w').write('x')" % marker
        self.write_config(
            {
                "successor": {
                    "enabled": False,
                    "harness": "command",
                    "command": [sys.executable, "-c", code],
                }
            }
        )
        prompt = self.prompt_file()
        proc = self.run_cli(
            "successor", "--project", "foo", "--prompt-file", prompt, "--gen", "1"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "SUCCESSOR OFF: disabled by config")
        self.assertFalse(os.path.exists(marker))
        self.assertFalse(
            os.path.exists(
                os.path.join(self.home, ".cache", "session-wrap", "foo-gen1.log")
            )
        )

    def test_claude_rc_permission_mode_verbatim(self):
        prompt_text = "Resume X."
        for mode in ("bypassPermissions", "acceptEdits"):
            self.write_config({"successor": {"permission_mode": mode}})
            prompt = self.prompt_file(prompt_text)
            proc = self.run_cli(
                "successor",
                "--project",
                "foo",
                "--prompt-file",
                prompt,
                "--gen",
                "2",
                "--parent",
                "ses123",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["action"], "claude-rc")
            self.assertEqual(data["permission_mode"], mode)
            self.assertIn(mode, data["spawn_request"])
            self.assertEqual(data["title"], "foo successor GEN 2")
            self.assertEqual(data["tags"], ["successor", "foo"])
            expected_prompt = prompt_text + "\n\n" + "\n".join(
                [
                    "SUCCESSOR GEN 2 of chain started by ses123.",
                    "Work the handoff's Next steps; claim on coord first; never "
                    "ask the owner. At your end run session-wrap (it spawns GEN 3 "
                    "only if real work remains).",
                    "If the handoff's next steps need the owner only, report and stop.",
                ]
            )
            self.assertEqual(data["prompt"], expected_prompt)
            self.assertIn("environment_id <ENV>", data["spawn_request"])
            self.assertIn('tags ["successor","foo"]', data["spawn_request"])
            self.assertIn("<<< " + expected_prompt + " >>>", data["spawn_request"])

    def test_parent_defaults_to_unknown(self):
        self.write_config({"successor": {}})
        prompt = self.prompt_file("R.")
        data = json.loads(
            self.run_cli(
                "successor", "--project", "foo", "--prompt-file", prompt, "--gen", "1"
            ).stdout
        )
        self.assertIn("chain started by unknown.", data["prompt"])

    def test_max_gen_boundary(self):
        self.write_config({"successor": {"max_gen": 3}})
        prompt = self.prompt_file()
        proc = self.run_cli(
            "successor", "--project", "foo", "--prompt-file", prompt, "--gen", "3"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        json.loads(proc.stdout)  # a real successor action, not an OFF line

        proc = self.run_cli(
            "successor", "--project", "foo", "--prompt-file", prompt, "--gen", "4"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "SUCCESSOR OFF: GEN 4 exceeds max_gen 3")

    def test_harness_none(self):
        self.write_config({"successor": {"harness": "none"}})
        prompt = self.prompt_file()
        proc = self.run_cli(
            "successor", "--project", "foo", "--prompt-file", prompt, "--gen", "1"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            proc.stdout.strip(),
            "SUCCESSOR OFF: harness none; resume prompt at "
            + os.path.abspath(prompt),
        )

    def test_missing_or_empty_prompt_file_exit_2(self):
        self.write_config({"successor": {}})
        missing = os.path.join(self.tmp, "nope.md")
        proc = self.run_cli(
            "successor", "--project", "foo", "--prompt-file", missing, "--gen", "1"
        )
        self.assertEqual(proc.returncode, 2)

        empty = os.path.join(self.tmp, "empty.md")
        open(empty, "w", encoding="utf-8").close()
        proc = self.run_cli(
            "successor", "--project", "foo", "--prompt-file", empty, "--gen", "1"
        )
        self.assertEqual(proc.returncode, 2)

    def test_command_substitution_dry_run(self):
        self.write_config(
            {
                "successor": {
                    "harness": "command",
                    "command": [
                        "prog",
                        "{project}",
                        "{gen}",
                        "{mode}",
                        "{title}",
                        "{prompt}",
                    ],
                }
            }
        )
        prompt = self.prompt_file("P body")
        proc = self.run_cli(
            "successor",
            "--project",
            "foo",
            "--prompt-file",
            prompt,
            "--gen",
            "2",
            "--dry-run",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["action"], "command")
        argv = data["argv"]
        self.assertEqual(argv[0], "prog")
        self.assertEqual(argv[1], "foo")
        self.assertEqual(argv[2], "2")
        self.assertEqual(argv[3], "default")
        self.assertEqual(argv[4], "foo successor GEN 2")
        self.assertTrue(argv[5].startswith("P body\n\nSUCCESSOR GEN 2"))

    def test_placeholder_in_prompt_not_expanded_twice(self):
        self.write_config({"successor": {"harness": "command", "permission_mode": "acceptEdits",
                                         "command": ["prog", "{prompt}"]}})
        prompt = self.prompt_file("keep {mode} and {project} literal")
        proc = self.run_cli("successor", "--project", "foo", "--prompt-file", prompt, "--gen", "1", "--dry-run")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = json.loads(proc.stdout)["argv"]
        self.assertTrue(argv[1].startswith("keep {mode} and {project} literal"), argv[1])

    def test_hermes_refused(self):
        self.write_config(
            {"successor": {"harness": "command", "command": ["hermes", "go"]}}
        )
        prompt = self.prompt_file()
        proc = self.run_cli(
            "successor",
            "--project",
            "foo",
            "--prompt-file",
            prompt,
            "--gen",
            "1",
            "--dry-run",
        )
        self.assertEqual(proc.returncode, 3)
        self.assertTrue(proc.stderr.startswith("REFUSED:"))

    def test_claude_and_hermes_refused_anywhere_in_argv(self):
        prompt = self.prompt_file()
        for command in (["claude", "-p", "{prompt}"], ["/usr/bin/claude", "{prompt}"], ["hermes", "{prompt}"],
                        ["fleet-run", "--class", "batch", "--", "claude", "{prompt}"],
                        ["fleet-run", "--", "/opt/x/hermes", "{prompt}"]):
            self.write_config({"successor": {"harness": "command", "command": command}})
            proc = self.run_cli("successor", "--project", "foo", "--prompt-file", prompt, "--gen", "1", "--dry-run")
            self.assertEqual(proc.returncode, 3, command)
            self.assertTrue(proc.stderr.startswith("REFUSED:"), proc.stderr)
        self.write_config({"successor": {"harness": "command", "command": ["codex", "exec", "{prompt}"]}})
        proc = self.run_cli("successor", "--project", "foo", "--prompt-file", prompt, "--gen", "1", "--dry-run")
        self.assertEqual(proc.returncode, 0, proc.stderr)
    def test_empty_command_exit_2(self):
        self.write_config({"successor": {"harness": "command", "command": []}})
        prompt = self.prompt_file()
        proc = self.run_cli(
            "successor",
            "--project",
            "foo",
            "--prompt-file",
            prompt,
            "--gen",
            "1",
            "--dry-run",
        )
        self.assertEqual(proc.returncode, 2)

    def test_detached_command_run_writes_log(self):
        self.write_config(
            {
                "successor": {
                    "harness": "command",
                    "command": [sys.executable, "-c", "print('ok')"],
                }
            }
        )
        prompt = self.prompt_file()
        proc = self.run_cli(
            "successor", "--project", "foo", "--prompt-file", prompt, "--gen", "1"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIsInstance(data["pid"], int)
        log = data["log"]
        deadline = time.time() + 5
        content = ""
        while time.time() < deadline:
            if os.path.exists(log):
                with open(log, "r", encoding="utf-8") as handle:
                    content = handle.read()
                if "ok" in content:
                    break
            time.sleep(0.05)
        self.assertIn("ok", content)


# --------------------------------------------------------------------------- #
# retag
# --------------------------------------------------------------------------- #
class TestRetag(Base):
    def _seed(self, text):
        self.write_config({"memory_dir": self.mem})
        os.makedirs(self.mem, exist_ok=True)
        with open(self.memory_file(), "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_replaces_in_place_and_removes_duplicates(self):
        self._seed(
            "# MEMORY\n"
            "## Projects (Current)\n"
            "- [a.md](a.md) \u2014 " + TAG_FOO + " old a\n"
            "- [keep.md](keep.md) \u2014 keep me\n"
            "- [b.md](b.md) \u2014 " + TAG_FOO + " old b\n"
            "tail line\n"
        )
        proc = self.run_cli(
            "retag", "--project", "foo", "--file", "new.md", "--hook", "fresh hook"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            proc.stdout.strip(), "RETAGGED foo -> new.md (removed 2 old line(s))"
        )
        expected = (
            "# MEMORY\n"
            "## Projects (Current)\n"
            "- [new.md](new.md) \u2014 " + TAG_FOO + " fresh hook\n"
            "- [keep.md](keep.md) \u2014 keep me\n"
            "tail line\n"
        )
        self.assertEqual(self.read_memory(), expected)

    def test_inserts_after_heading(self):
        self._seed("# MEMORY\n## Projects (Current)\n- other.md\n")
        proc = self.run_cli(
            "retag", "--project", "foo", "--file", "n.md", "--hook", "h"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        expected = (
            "# MEMORY\n"
            "## Projects (Current)\n"
            "- [n.md](n.md) \u2014 " + TAG_FOO + " h\n"
            "- other.md\n"
        )
        self.assertEqual(self.read_memory(), expected)

    def test_appends_when_no_heading(self):
        self._seed("hello\n")
        self.run_cli("retag", "--project", "foo", "--file", "n.md", "--hook", "h")
        expected = "hello\n- [n.md](n.md) \u2014 " + TAG_FOO + " h\n"
        self.assertEqual(self.read_memory(), expected)

    def test_idempotent(self):
        self._seed(
            "# M\n## Projects (Current)\n"
            "- [x.md](x.md) \u2014 " + TAG_FOO + "\n"
        )
        first = self.run_cli(
            "retag", "--project", "foo", "--file", "y.md", "--hook", "h"
        )
        with open(self.memory_file(), "rb") as handle:
            bytes_one = handle.read()
        second = self.run_cli(
            "retag", "--project", "foo", "--file", "y.md", "--hook", "h"
        )
        with open(self.memory_file(), "rb") as handle:
            bytes_two = handle.read()
        self.assertEqual(bytes_one, bytes_two)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(
            first.stdout.strip(), "RETAGGED foo -> y.md (removed 1 old line(s))"
        )

    def test_creates_dir_and_file_when_missing(self):
        self.write_config({"memory_dir": self.mem})
        self.assertFalse(os.path.exists(self.mem))
        proc = self.run_cli("retag", "--project", "foo", "--file", "n.md", "--hook", "")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            proc.stdout.strip(), "RETAGGED foo -> n.md (removed 0 old line(s))"
        )
        self.assertEqual(
            self.read_memory(), "- [n.md](n.md) \u2014 " + TAG_FOO + "\n"
        )

    def test_rejects_slash_in_file_name(self):
        self.write_config({"memory_dir": self.mem})
        proc = self.run_cli("retag", "--project", "foo", "--file", "a/b")
        self.assertEqual(proc.returncode, 2)


# --------------------------------------------------------------------------- #
# audit + importable main
# --------------------------------------------------------------------------- #
class TestMisc(Base):
    def test_audit_not_installed(self):
        proc = self.run_cli(
            "audit", "--help", extra_env={"PATH": ""}
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(
            proc.stderr.strip(), "session-wrap: handoff-audit not installed"
        )

    def test_main_importable(self):
        self.write_config({"successor": {"max_gen": 1}})
        spec = importlib.util.spec_from_file_location(
            "session_wrap_mod", os.path.join(ROOT, "bin", "session_wrap.py")
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        old_env = dict(os.environ)
        os.environ["HOME"] = self.home
        os.environ["SESSION_WRAP_CONFIG"] = self.config_file
        buffer = io.StringIO()
        try:
            with contextlib.redirect_stdout(buffer):
                code = module.main(["config", "--project", "foo"])
        finally:
            os.environ.clear()
            os.environ.update(old_env)
        self.assertEqual(code, 0)
        data = json.loads(buffer.getvalue())
        self.assertEqual(data["successor"]["max_gen"], 1)


if __name__ == "__main__":
    unittest.main()


class PointerTests(Base):
    def _file(self, rel, text=None):
        path = os.path.join(self.home, rel)
        if text is not None:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
        return path

    def _read(self, path):
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()

    def test_absent_files_skipped_not_created(self):
        proc = self.run_cli("pointers")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("SKIP .codex/AGENTS.md (absent)", proc.stdout)
        self.assertFalse(os.path.exists(self._file(".codex/AGENTS.md")))
        self.assertFalse(os.path.exists(self._file(".gemini/GEMINI.md")))

    def test_appends_once_and_is_idempotent(self):
        path = self._file(".codex/AGENTS.md", "keep me\nno newline at end")
        self.assertEqual(self.run_cli("pointers").returncode, 0)
        first = self._read(path)
        self.assertTrue(first.startswith("keep me\nno newline at end\n<!-- session-wrap:begin -->\n"), first)
        self.assertIn("~/.agents/skills/session-wrap/WRAP.md", first)
        self.assertTrue(first.endswith("<!-- session-wrap:end -->\n"))
        proc = self.run_cli("pointers")
        self.assertIn("OK .codex/AGENTS.md", proc.stdout)
        self.assertEqual(self._read(path), first)
        self.assertEqual(first.count("session-wrap:begin"), 1)

    def test_stale_block_refreshed_outside_text_kept(self):
        before = "top\n<!-- session-wrap:begin -->\nold text\n<!-- session-wrap:end -->\nbottom\n"
        path = self._file(".config/opencode/AGENTS.md", before)
        proc = self.run_cli("pointers")
        self.assertIn("UPDATED .config/opencode/AGENTS.md", proc.stdout)
        after = self._read(path)
        self.assertTrue(after.startswith("top\n<!-- session-wrap:begin -->\nSession wrap (any model)"), after)
        self.assertTrue(after.endswith("<!-- session-wrap:end -->\nbottom\n"), after)
        self.assertNotIn("old text", after)

    def test_rejects_arguments(self):
        self.assertEqual(self.run_cli("pointers", "x").returncode, 2)


class GateTests(Base):
    """Cases added at the merge gate for mutants that survived the first suite."""

    def test_empty_permission_mode_rejected(self):
        self.write_config({"successor": {"permission_mode": ""}})
        self.assertEqual(self.run_cli("config", "--project", "foo").returncode, 2)

    def test_max_gen_zero_allowed_negative_rejected(self):
        self.write_config({"successor": {"max_gen": 0}})
        proc = self.run_cli("config", "--project", "foo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["successor"]["max_gen"], 0)
        self.write_config({"successor": {"max_gen": -1}})
        self.assertEqual(self.run_cli("config", "--project", "foo").returncode, 2)

    def test_config_found_flag(self):
        proc = self.run_cli("config", "--project", "foo")
        self.assertFalse(json.loads(proc.stdout)["config_found"])
        self.write_config({})
        proc = self.run_cli("config", "--project", "foo")
        self.assertTrue(json.loads(proc.stdout)["config_found"])

    def test_flag_without_value_exit_2(self):
        proc = self.run_cli("config", "--project")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("missing value for --project", proc.stderr)

    def test_retag_appends_on_new_line_when_file_lacks_final_newline(self):
        self.write_config({"memory_dir": self.mem})
        os.makedirs(self.mem)
        with open(self.memory_file(), "w", encoding="utf-8") as handle:
            handle.write("# Index\n- other")
        proc = self.run_cli("retag", "--project", "foo", "--file", "h.md", "--hook", "x")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.read_memory(), "# Index\n- other\n- [h.md](h.md) — %s x\n" % TAG_FOO)

    def test_pointer_no_blank_line_when_file_ends_with_newline(self):
        path = os.path.join(self.home, ".gemini", "GEMINI.md")
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("keep\n")
        self.run_cli("pointers")
        with open(path, encoding="utf-8") as handle:
            self.assertTrue(handle.read().startswith("keep\n<!-- session-wrap:begin -->\n"))

    def test_claude_rc_output_keys_sorted(self):
        self.write_config({"successor": {"harness": "claude-rc"}})
        proc = self.run_cli("successor", "--project", "foo", "--prompt-file", self.prompt_file(), "--gen", "1")
        keys = list(json.loads(proc.stdout).keys())
        self.assertEqual(keys, sorted(keys))

    def test_command_runs_detached_in_own_session_and_reruns(self):
        cmd = [sys.executable, "-c", "import time; print('up', flush=True); time.sleep(3)"]
        self.write_config({"successor": {"harness": "command", "command": cmd}})
        for gen in ("1", "2"):  # second run: the log dir already exists
            proc = self.run_cli("successor", "--project", "foo", "--prompt-file", self.prompt_file(), "--gen", gen)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(list(out.keys()), sorted(out.keys()))
            self.assertEqual(os.getsid(out["pid"]), out["pid"])
            os.kill(out["pid"], 15)

    def test_json_outputs_sorted_and_missing_exe_named(self):
        self.write_config({"successor": {"harness": "command", "command": ["/nonexistent/agent-bin", "{prompt}"]}})
        outs = [self.run_cli("paths", "--project", "foo").stdout, self.run_cli("config", "--project", "foo").stdout,
                self.run_cli("successor", "--project", "foo", "--prompt-file", self.prompt_file(), "--gen", "1",
                             "--dry-run").stdout]
        for out in outs:
            self.assertEqual(out, json.dumps(json.loads(out), sort_keys=True) + "\n")
        proc = self.run_cli("successor", "--project", "foo", "--prompt-file", self.prompt_file(), "--gen", "1")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("cannot start /nonexistent/agent-bin", proc.stderr)

    def test_command_same_gen_not_started_twice(self):
        cmd = [sys.executable, "-c", "print('ok')"]
        self.write_config({"successor": {"harness": "command", "command": cmd}})
        first = self.run_cli("successor", "--project", "foo", "--prompt-file", self.prompt_file(), "--gen", "1")
        self.assertIn('"pid"', first.stdout)
        again = self.run_cli("successor", "--project", "foo", "--prompt-file", self.prompt_file(), "--gen", "1")
        self.assertEqual(again.returncode, 0)
        self.assertTrue(again.stdout.startswith("SUCCESSOR OFF: GEN 1 already started"), again.stdout)
        log = os.path.join(self.home, ".cache", "session-wrap", "foo-gen1.log")
        os.utime(log, (0, 0))  # an old log does not block a new start
        third = self.run_cli("successor", "--project", "foo", "--prompt-file", self.prompt_file(), "--gen", "1")
        self.assertIn('"pid"', third.stdout)

    def test_unknown_successor_key_rejected(self):
        self.write_config({"successor": {"enable": False}})
        self.assertEqual(self.run_cli("config", "--project", "foo").returncode, 2)

    def test_project_override_key_case_insensitive(self):
        self.write_config({"projects": {"FOO": {"successor": {"enabled": False}}}})
        proc = self.run_cli("successor", "--project", "foo", "--prompt-file", self.prompt_file(), "--gen", "1")
        self.assertEqual(proc.stdout.strip(), "SUCCESSOR OFF: disabled by config")

    def test_retag_tag_label_matches_existing_line(self):
        self.write_config({"memory_dir": self.mem})
        os.makedirs(self.mem)
        old = "- [old.md](old.md) \u2014 \u2605READ FIRST FOR MEMORYBRAIN / INFINITE-FOUNDATION (current)\u2605 x\n"
        with open(self.memory_file(), "w", encoding="utf-8") as handle:
            handle.write("# I\n" + old + "tail\n")
        proc = self.run_cli("retag", "--project", "memorybrain", "--file", "new.md",
                            "--tag", "memorybrain / infinite-foundation", "--hook", "h")
        self.assertIn("removed 1 old line", proc.stdout)
        self.assertEqual(self.read_memory(), "# I\n- [new.md](new.md) \u2014 \u2605READ FIRST FOR MEMORYBRAIN / "
                         "INFINITE-FOUNDATION (current)\u2605 h\ntail\n")

    def test_retag_rejects_bad_tag_and_multiline_hook(self):
        self.write_config({"memory_dir": self.mem})
        self.assertEqual(self.run_cli("retag", "--project", "foo", "--file", "a.md", "--tag", "x\ny").returncode, 2)
        self.assertEqual(self.run_cli("retag", "--project", "foo", "--file", "a.md", "--hook", "a\nb").returncode, 2)

    def test_retag_label_with_hash_and_superseded_hook(self):
        self.write_config({"memory_dir": self.mem})
        ok = self.run_cli("retag", "--project", "if", "--file", "a.md", "--tag", "INFINITE-FOUNDATION V1 / PR #338")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn("READ FIRST FOR INFINITE-FOUNDATION V1 / PR #338 (current)", self.read_memory())
        bad = self.run_cli("retag", "--project", "if", "--file", "a.md", "--hook", "old one Superseded")
        self.assertEqual(bad.returncode, 2)


class TaskTitleTest(unittest.TestCase):
    def test_task_title_is_readable_and_traceable(self):
        import re, subprocess, sys, tempfile, json as _j
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "c.json"); pf = os.path.join(d, "p.txt")
            open(cfg, "w").write(_j.dumps({"successor": {"enabled": True, "harness": "claude-rc", "permission_mode": "bypassPermissions", "max_gen": 5}}))
            open(pf, "w").write("Resume foo.")
            env = dict(os.environ, SESSION_WRAP_CONFIG=cfg)
            out = subprocess.run([sys.executable, os.path.join(ROOT, SCRIPT), "successor", "--project", "foo", "--prompt-file", pf, "--gen", "2",
                                  "--parent", "local_x", "--task", "  host-a   reboot proof "], capture_output=True, text=True, env=env)
            title = _j.loads(out.stdout)["title"]
            self.assertRegex(title, r"^foo: host-a reboot proof \(successor GEN 2, \d\d-\d\d \d\d:\d\d\)$")


class TestShim(Base):
    """bin/shim.py: the rule-18-allowed call form installed as ~/.local/bin/session_wrap.py."""

    def setUp(self):
        super().setUp()
        self.write_config({})
        self.skill_dir = os.path.join(self.home, ".claude", "skills")
        os.makedirs(self.skill_dir)
        os.symlink(ROOT, os.path.join(self.skill_dir, "session-wrap"))
        self.shim = os.path.join(ROOT, "bin", "shim.py")

    def shim_env(self, home=None, extra_env=None):
        env = dict(os.environ)
        env["HOME"] = home or self.home
        env["SESSION_WRAP_CONFIG"] = self.config_file
        if extra_env:
            env.update(extra_env)
        return env

    def test_shim_runs_real_script_both_ways(self):
        direct = self.run_cli("config", "--project", "x")
        self.assertEqual(direct.returncode, 0, direct.stderr)
        via_python = subprocess.run(
            [sys.executable, self.shim, "config", "--project", "x"],
            cwd=ROOT, env=self.shim_env(), capture_output=True, text=True,
        )
        self.assertEqual(via_python.returncode, 0, via_python.stderr)
        self.assertEqual(via_python.stdout, direct.stdout)
        os.chmod(self.shim, 0o755)
        executable = subprocess.run(
            [self.shim, "config", "--project", "x"],
            cwd=ROOT, env=self.shim_env(), capture_output=True, text=True,
        )
        self.assertEqual(executable.returncode, 0, executable.stderr)
        self.assertEqual(executable.stdout, direct.stdout)

    def test_shim_missing_skill_exits_nonzero(self):
        empty_home = os.path.join(self.tmp, "empty-home")
        os.makedirs(empty_home)
        proc = subprocess.run(
            [sys.executable, self.shim, "config", "--project", "x"],
            cwd=ROOT, env=self.shim_env(home=empty_home), capture_output=True, text=True,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("not found", proc.stderr)


# --------------------------------------------------------------------------- #
# SW-AUTOWRAP-01: autowrap-check and salvage (one test per contract line)
# --------------------------------------------------------------------------- #
class TestAutoWrap(Base):
    def setUp(self):
        super().setUp()
        self.transcript = os.path.join(self.tmp, "t.jsonl")
        self.gate = os.path.join(self.tmp, "gate.py")
        self.marker = os.path.join(self.home, ".local", "state", "session-wrap", "autowrap-s1")

    def write_transcript(self, used, path=None):
        lines = [{"type": "user", "message": {"content": "hi"}},
                 {"type": "assistant", "message": {"usage": {"input_tokens": 1, "cache_read_input_tokens": used - 1}}}]
        path = path or self.transcript
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(json.dumps(x) for x in lines) + "\n")
        return path

    def config(self, gate_rc=0, project_out=None, **aw):
        with open(self.gate, "w", encoding="utf-8") as handle:
            handle.write("import sys\nif sys.argv[1] == 'classify': print(%r)\nsys.exit(%d if sys.argv[1] == 'check' else 0)\n"
                         % (project_out or "", gate_rc))
        aw.setdefault("pct", 70)
        aw.setdefault("window_tokens", 1000)
        aw.setdefault("gate_cmd", [sys.executable, self.gate, "check", "{project}"])
        self.write_config({"auto_wrap": aw})

    def hook(self, payload, *args):
        env = dict(os.environ, HOME=self.home, SESSION_WRAP_CONFIG=self.config_file)
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run([sys.executable, SCRIPT, "autowrap-check"] + list(args), cwd=ROOT, env=env,
                              input=stdin, capture_output=True, text=True)

    def payload(self, path=None):
        return {"session_id": "s1", "transcript_path": path or self.transcript, "cwd": self.tmp,
                "hook_event_name": "PostToolUse"}

    def test_p1_triggers_on_context(self):
        self.config(); self.write_transcript(750)
        proc = self.hook(self.payload(), "--project", "foo")
        msg = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("context at 75% of 1000 tokens (limit 70%)", msg)
        self.assertTrue(os.path.exists(self.marker))

    def test_p2_triggers_on_budget_gate(self):
        self.config(gate_rc=75); self.write_transcript(100)
        proc = self.hook(self.payload(), "--project", "foo")
        msg = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("budget gate says stop", msg)
        self.assertNotIn("context at", msg)

    def test_p5_project_from_project_cmd(self):
        self.config(project_out="shop", project_cmd=[sys.executable, self.gate, "classify", "{cwd}"])
        self.write_transcript(900)
        proc = self.hook(self.payload())
        self.assertIn("for project shop:", proc.stdout)

    def test_n1_silent_below_limit(self):
        self.config(); self.write_transcript(690)
        proc = self.hook(self.payload(), "--project", "foo")
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))
        self.assertFalse(os.path.exists(self.marker))

    def test_n2_fires_once(self):
        self.config(); self.write_transcript(900)
        self.assertTrue(self.hook(self.payload(), "--project", "foo").stdout)
        self.assertEqual(self.hook(self.payload(), "--project", "foo").stdout, "")

    def test_n3_silent_for_subagents(self):
        self.config()
        path = self.write_transcript(900, os.path.join(self.tmp, "x", "subagents", "a.jsonl"))
        self.assertEqual(self.hook(self.payload(path), "--project", "foo").stdout, "")

    def test_n4_bad_auto_wrap_config(self):
        for bad in ({"pct": 0}, {"pct": 100}, {"window_tokens": 999}, {"colour": 1}):
            self.write_config({"auto_wrap": bad})
            self.assertEqual(self.run_cli("config", "--project", "foo").returncode, 2, bad)

    def test_e1_garbage_stdin(self):
        self.config()
        proc = self.hook("not json{", "--project", "foo")
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))


class TestSalvage(Base):
    def setUp(self):
        super().setUp()
        self.write_config({"memory_dir": self.mem})
        os.makedirs(self.mem)
        self.transcript = os.path.join(self.tmp, "t.jsonl")
        lines = [
            {"type": "user", "sessionId": "sid-9", "cwd": "/w", "message": {"content": "first ask"}},
            {"type": "user", "isCompactSummary": True, "message": {"content": [{"type": "text", "text": "SUMMARY-X"}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "answer one"}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "TOOL-OUT"}]}},
            {"type": "user", "message": {"content": "last ask"}},
        ]
        with open(self.transcript, "w", encoding="utf-8") as handle:
            handle.write("\n".join(json.dumps(x) for x in lines) + "\nnot json\n")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        for cmd in (["init", "-q", "-b", "main"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                                                   "--allow-empty", "-m", "c1"]):
            subprocess.run(["git", "-C", self.repo] + cmd, check=True, capture_output=True)
        self.out = os.path.join(self.mem, "project_foo_handoff_x.md")

    def salvage(self, *extra):
        return self.run_cli("salvage", "--project", "foo", "--transcript", self.transcript, "--out", self.out, *extra)

    def read_out(self):
        with open(self.out, encoding="utf-8") as handle:
            return handle.read()

    def test_p3_writes_draft(self):
        proc = self.salvage("--repo", self.repo)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("SALVAGED " + self.out, proc.stdout)
        self.assertIn("UNVERIFIED", proc.stdout)
        text = self.read_out()
        self.assertIn("RECOVERED DRAFT (UNVERIFIED", text)
        for want in ("SUMMARY-X", "last ask", "answer one", "branch: main", "session sid-9"):
            self.assertIn(want, text)
        self.assertNotIn(self.transcript, text)  # file name only, never the full path

    def test_p4_tag_refused_index_untouched(self):
        proc = self.salvage("--tag", "FOO")
        self.assertEqual(proc.returncode, 2)
        self.assertFalse(os.path.exists(os.path.join(self.mem, "MEMORY.md")))
        self.assertFalse(os.path.exists(self.out))

    def test_n5_missing_transcript(self):
        self.transcript = os.path.join(self.tmp, "nope.jsonl")
        self.assertEqual(self.salvage().returncode, 2)

    def test_e2_never_replaces_existing_file(self):
        with open(self.out, "w", encoding="utf-8") as handle:
            handle.write("OLD-TEXT\n")
        self.assertEqual(self.salvage().returncode, 2)
        self.assertEqual(self.read_out(), "OLD-TEXT\n")

    def test_e3_non_git_repo(self):
        proc = self.salvage("--repo", self.tmp + "/nogit")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("(git error", self.read_out())

    def test_e4_tool_results_are_not_prompts(self):
        self.salvage()
        prompts = self.read_out().split("## Last human prompts")[1].split("## Last assistant messages")[0]
        self.assertNotIn("TOOL-OUT", prompts)
        self.assertIn("first ask", prompts)
