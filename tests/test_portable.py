"""Portable session-wrap: install, upgrade, single listing, save/resume, crash recovery, ZIP. Fake data only.

Run from the repo root:  python3 -m unittest discover -s tests -p "test_*.py" -v
Every run uses a temp HOME and a PATH with no bash and no git, so nothing here needs Bash.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALL = os.path.join(ROOT, "install.py")
SW_SRC = os.path.join(ROOT, "skills", "session-wrap", "bin", "session_wrap.py")
SECTIONS = ("## State (verified)", "## In flight", "## NOT done / unproven", "## Next steps",
            "## Decisions / rules", "## How to resume")


def sha(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="swport-")
        self.home = os.path.join(self.tmp, "home")
        self.nobin = os.path.join(self.tmp, "nobin")  # PATH without bash or git
        os.makedirs(self.home)
        os.makedirs(self.nobin)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("SESSION_WRAP", "CLAUDE"))}
        env.update(HOME=self.home, USERPROFILE=self.home, PATH=self.nobin, PWD=self.home)
        env.update(extra)
        return env

    def run_py(self, *args, **extra):
        return subprocess.run([sys.executable] + list(args), cwd=self.home, env=self.env(**extra),
                              capture_output=True, text=True, encoding="utf-8")

    def install(self, *args):
        return self.run_py(INSTALL, *args)

    def sw(self, *args, **extra):
        return self.run_py(SW_SRC, *args, **extra)

    def path(self, *parts):
        return os.path.join(self.home, *parts)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def listed(self, top):
        """1 when a session-wrap skill is visible in ~/<top>/skills (link followed), else 0."""
        return int(os.path.isfile(self.path(top, "skills", "session-wrap", "SKILL.md")))


class TestInstall(Base):
    def test_clean_install(self):
        os.makedirs(self.path(".claude"))
        proc = self.install()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        canonical = self.path(".agents", "skills", "session-wrap")
        for rel in ("SKILL.md", "WRAP.md", "bin/session_wrap.py"):
            self.assertTrue(os.path.isfile(os.path.join(canonical, rel)), rel)
        entry = self.path(".claude", "skills", "session-wrap")
        self.assertEqual(os.path.realpath(entry), os.path.realpath(canonical))
        self.assertFalse(os.path.exists(self.path(".claude", "settings.json")))  # no hook unless asked
        self.assertIn("Mode: on-demand", proc.stdout)
        self.assertFalse(os.path.exists(self.path(".session-wrap", "backup")))  # nothing to back up

    def test_single_listing_per_tool(self):
        self.install()
        self.assertEqual(self.listed(".claude"), 1)                          # Claude Code
        self.assertEqual(self.listed(".copilot") + self.listed(".agents"), 1)  # Copilot CLI reads both
        self.assertEqual(self.listed(".agents"), 1)                          # Codex and .agents readers
        self.assertNotIn("<-- check", self.install().stdout)

    @unittest.skipIf(os.name == "nt", "symlinked skills folders")
    def test_linked_skills_folders_keep_the_install(self):
        for link, target in ((".claude", ".agents"), (".agents", ".claude"), (".copilot", ".agents")):
            with self.subTest(link=link, target=target):
                shutil.rmtree(self.home)
                os.makedirs(self.path(target, "skills"))
                os.makedirs(self.path(link))
                os.symlink(self.path(target, "skills"), self.path(link, "skills"), target_is_directory=True)
                for _ in range(2):  # first install, then a re-run
                    proc = self.install()
                    self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                    self.assertNotIn("backed up", proc.stdout)
                    self.assertNotIn("<-- check", proc.stdout)
                    for top in (".claude", ".agents"):
                        self.assertEqual(self.listed(top), 1, top)
                self.assertFalse(os.path.exists(self.path(".session-wrap", "backup")))

    def test_rerun_is_a_no_op(self):
        self.install()
        proc = self.install()
        self.assertNotIn("backed up", proc.stdout)
        self.assertNotIn("wrote", proc.stdout)

    def test_upgrade_backs_up_and_removes_duplicates(self):
        old = "---\nname: session-wrap\ndescription: old\n---\nOLD SKILL\n"
        self.write(self.path(".claude", "skills", "session-wrap", "SKILL.md"), old)   # 1.x real copy
        self.write(self.path(".agents", "skills", "session-wrap", "SKILL.md"), old)   # 1.x codex copy
        self.write(self.path(".copilot", "skills", "session-wrap", "SKILL.md"), old)  # would list twice
        self.write(self.path(".claude", "hooks", "session-resume.sh"), "#!/bin/bash\necho old\n")
        proc = self.install()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.listed(".claude"), 1)
        self.assertEqual(self.listed(".copilot") + self.listed(".agents"), 1)
        self.assertNotIn("OLD SKILL", self.read(self.path(".agents", "skills", "session-wrap", "SKILL.md")))
        self.assertIn("check", self.read(self.path(".claude", "hooks", "session-resume.sh")))
        backups = self.path(".session-wrap", "backup")
        saved = []
        for root, _dirs, files in os.walk(backups):
            for name in files:
                saved.append(self.read(os.path.join(root, name)))
        self.assertEqual(sum("OLD SKILL" in t for t in saved), 3)
        self.assertIn("echo old", "".join(saved))
        self.assertNotIn("skills", os.path.relpath(backups, self.home))  # backups never inside a skills folder

    def test_startup_check_preserves_other_hooks(self):
        settings = self.path(".claude", "settings.json")
        other = {"type": "command", "command": "echo mine"}
        original = {"model": "x", "hooks": {
            "SessionStart": [{"hooks": [other, {"type": "command", "command": "bash ~/.claude/hooks/session-resume.sh"}]}],
            "Stop": [{"hooks": [{"type": "command", "command": "echo stop"}]}]}}
        self.write(settings, json.dumps(original))
        for _ in range(2):  # twice: still exactly one entry of ours
            proc = self.install("--startup-check")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(self.read(settings))
        self.assertEqual(data["model"], "x")
        self.assertEqual(data["hooks"]["Stop"], original["hooks"]["Stop"])
        handlers = [h for g in data["hooks"]["SessionStart"] for h in g["hooks"]]
        self.assertIn(other, handlers)
        ours = [h for h in handlers if "session_wrap.py" in " ".join(h.get("args", []))]
        self.assertEqual(len(ours), 1)
        self.assertFalse(any("session-resume.sh" in h.get("command", "") for h in handlers))
        self.assertEqual(ours[0]["command"], sys.executable)  # exec form: no shell, no Bash
        backup = [os.path.join(r, f) for r, _d, fs in os.walk(self.path(".session-wrap", "backup"))
                  for f in fs if f == "settings.json"]
        self.assertTrue(any(json.loads(self.read(b)) == original for b in backup))
        hook = json.loads(self.read(self.path(".copilot", "hooks", "session-wrap.json")))
        entry = hook["hooks"]["sessionStart"][0]
        self.assertIn("--copilot-json", entry["bash"])
        self.assertTrue(entry["powershell"].startswith("& "))

    def test_bad_settings_left_alone(self):
        settings = self.path(".claude", "settings.json")
        self.write(settings, "{not json")
        proc = self.install("--startup-check")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("NOT changed", proc.stdout)
        self.assertEqual(self.read(settings), "{not json")

    def test_uninstall_keeps_handoffs_and_other_hooks(self):
        self.write(self.path(".claude", "settings.json"),
                   json.dumps({"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}}))
        self.install("--startup-check")
        mem = self.path(".session-wrap", "copilot", "memory")
        self.write(os.path.join(mem, "MEMORY.md"), "keep\n")
        proc = self.install("--uninstall")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        for top in (".claude", ".agents", ".copilot"):
            self.assertEqual(self.listed(top), 0, top)
        self.assertFalse(os.path.exists(self.path(".copilot", "hooks", "session-wrap.json")))
        data = json.loads(self.read(self.path(".claude", "settings.json")))
        self.assertEqual(data["hooks"]["SessionStart"], [{"hooks": [{"type": "command", "command": "echo mine"}]}])
        self.assertEqual(self.read(os.path.join(mem, "MEMORY.md")), "keep\n")

    def test_dry_run_changes_nothing(self):
        self.install("--dry-run", "--startup-check")
        self.assertEqual(os.listdir(self.home), [])


class TestSaveResume(Base):
    def handoff(self, mem, name, prompt="Resume shop. Read the handoff first.\nPrevious chat: claude s-123"):
        body = "# shop handoff\n\n" + "\n\nx\n\n".join(SECTIONS) + "\n\nx\n\n## RESUME PROMPT\n```\n%s\n```\n" % prompt
        path = os.path.join(mem, name)
        self.write(path, body)
        return path

    def test_claude_save_verify_check(self):
        mem = json.loads(self.sw("--tool", "claude", "paths", "--project", "shop").stdout)["memory_dir"]
        name = "project_shop_handoff_20260101.md"
        self.handoff(mem, name)
        self.assertEqual(self.sw("--tool", "claude", "retag", "--project", "shop", "--file", name,
                                 "--hook", "01-01 fake").returncode, 0)
        index = self.read(os.path.join(mem, "MEMORY.md"))
        self.assertIn("](%s)" % name, index)  # Claude keeps a file link
        proc = self.sw("--tool", "claude", "verify", "--project", "shop")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("VERIFIED " + os.path.join(mem, name), proc.stdout)
        self.assertIn("Previous chat: claude s-123", proc.stdout)
        out = self.sw("--tool", "claude", "check").stdout
        self.assertIn("READ FIRST FOR SHOP (current)", out)
        self.assertNotIn("WARN", out)

    def test_copilot_full_path_and_separate_history(self):
        os.makedirs(self.path(".claude"))
        cmem = json.loads(self.sw("--tool", "copilot", "paths", "--project", "shop").stdout)["memory_dir"]
        lmem = json.loads(self.sw("--tool", "claude", "paths", "--project", "shop").stdout)["memory_dir"]
        self.assertNotEqual(cmem, lmem)
        full = self.handoff(cmem, "project_shop_handoff_20260101.md")
        self.assertEqual(self.sw("--tool", "copilot", "retag", "--project", "shop", "--file", full).returncode, 0)
        self.assertIn("](%s)" % full, self.read(os.path.join(cmem, "MEMORY.md")))  # full path kept as written
        self.assertEqual(self.sw("--tool", "copilot", "verify", "--project", "shop").returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(lmem, "MEMORY.md")))  # Claude's history untouched
        self.assertEqual(self.sw("--tool", "claude", "verify", "--project", "shop").returncode, 1)
        out = json.loads(self.sw("--tool", "copilot", "check", "--copilot-json").stdout)
        self.assertIn("READ FIRST FOR SHOP", out["additionalContext"])

    def test_path_with_spaces(self):
        mem = self.path(".session-wrap", "copilot", "memory")
        full = self.handoff(os.path.join(self.home, "my docs (x)"), "project_shop_handoff_20260101.md")
        self.sw("--tool", "copilot", "retag", "--project", "shop", "--file", full)
        self.assertIn("](<%s>)" % full, self.read(os.path.join(mem, "MEMORY.md")))
        self.assertEqual(self.sw("--tool", "copilot", "verify", "--project", "shop").returncode, 0)

    def test_verify_catches_broken_saves(self):
        mem = self.path(".session-wrap", "codex", "memory")
        path = self.handoff(mem, "project_shop_handoff_20260101.md")
        self.sw("--tool", "codex", "retag", "--project", "shop", "--file", os.path.basename(path))
        self.write(path, self.read(path).replace("## In flight\n", ""))
        out = self.sw("--tool", "codex", "verify", "--project", "shop").stdout
        self.assertIn("FAIL missing section ## In flight", out)
        self.write(path, self.read(path).replace("Previous chat: claude s-123", "Verify first."))
        self.assertIn("FAIL resume prompt has no 'Previous chat:' line",
                      self.sw("--tool", "codex", "verify", "--project", "shop").stdout)
        self.write(path, self.read(path).replace("## RESUME PROMPT", "## Notes"))
        self.assertIn("FAIL no fenced block", self.sw("--tool", "codex", "verify", "--project", "shop").stdout)
        os.remove(path)
        proc = self.sw("--tool", "codex", "verify", "--project", "shop")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("does not open", proc.stdout)

    def test_check_reports_missing_duplicate_unfinished(self):
        mem = self.path(".session-wrap", "codex", "memory")
        self.write(os.path.join(mem, "MEMORY.md"),
                   "- [a](project_a_handoff_1.md) \u2014 \u2605READ FIRST FOR A (current)\u2605\n"
                   "- [b](project_a_handoff_2.md) \u2014 \u2605READ FIRST FOR A (current)\u2605\n")
        self.write(os.path.join(mem, "project_a_handoff_1.md"), "x\n## LIVE STATE (heartbeat)\nstep 3\n")
        out = self.sw("--tool", "codex", "check").stdout
        self.assertIn("WARN two live handoff pointers", out)
        self.assertIn("WARN pointer to a missing file: project_a_handoff_2.md", out)
        self.assertIn("UNWRAPPED HEARTBEAT", out)

    def test_on_demand_starts_nothing(self):
        prompt = os.path.join(self.tmp, "p.txt")
        self.write(prompt, "go")
        proc = self.sw("successor", "--project", "shop", "--gen", "1", "--prompt-file", prompt)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("SUCCESSOR OFF: on-demand mode", proc.stdout)

    def test_old_config_keeps_auto(self):
        cfg = os.path.join(self.tmp, "c.json")
        prompt = os.path.join(self.tmp, "p.txt")
        self.write(prompt, "go")
        self.write(cfg, json.dumps({"successor": {"harness": "none"}}))
        proc = self.sw("successor", "--project", "shop", "--gen", "1", "--prompt-file", prompt, SESSION_WRAP_CONFIG=cfg)
        self.assertNotIn("on-demand", proc.stdout)
        self.write(cfg, json.dumps({"mode": "on-demand", "successor": {"harness": "none"}}))
        proc = self.sw("successor", "--project", "shop", "--gen", "1", "--prompt-file", prompt, SESSION_WRAP_CONFIG=cfg)
        self.assertIn("on-demand", proc.stdout)


class TestRecover(Base):
    SECRETS = ("sk-ant-api03-FAKEFAKEFAKEFAKEFAKE1234", "ghp_FAKEfakeFAKEfakeFAKEfake1234", "alice@example.com",
               "/home/alice/project", "C:\\Users\\alice\\repo", "hunter2pass", "192.0.2.10",
               "MIIEFAKEKEYBODY")

    def setUp(self):
        super().setUp()
        self.mem = self.path(".session-wrap", "claude", "memory")
        self.current = os.path.join(self.mem, "project_shop_handoff_20260101.md")
        self.write(self.current, "CURRENT HANDOFF\n")
        self.write(os.path.join(self.mem, "MEMORY.md"), "- [c](project_shop_handoff_20260101.md) \u2014 "
                                                         "\u2605READ FIRST FOR SHOP (current)\u2605\n")
        self.before = (sha(self.current), sha(os.path.join(self.mem, "MEMORY.md")))
        self.leak = ("key sk-ant-api03-FAKEFAKEFAKEFAKEFAKE1234 token ghp_FAKEfakeFAKEfakeFAKEfake1234 mail "
                     "alice@example.com in /home/alice/project and C:\\Users\\alice\\repo password=hunter2pass "
                     "host 192.0.2.10 -----BEGIN RSA PRIVATE KEY-----\nMIIEFAKEKEYBODY\n-----END RSA PRIVATE KEY-----")

    def recover(self, export, *extra):
        return self.sw("--tool", "claude", "recover", "--project", "shop", "--export", export, *extra,
                       SESSION_WRAP_MEM=self.mem)

    def assert_untouched(self):
        self.assertEqual((sha(self.current), sha(os.path.join(self.mem, "MEMORY.md"))), self.before)

    def draft_of(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        path = proc.stdout.split()[1]
        self.assertTrue(os.path.basename(path).startswith("project_shop_recovered_"), path)
        return path, self.read(path)

    def test_claude_jsonl(self):
        export = os.path.join(self.tmp, "chat.jsonl")
        rows = [{"type": "user", "sessionId": "s-1", "cwd": "/home/alice/project",
                 "message": {"role": "user", "content": "build the cart " + self.leak}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "cart done " + self.leak}]}}]
        self.write(export, "\n".join(json.dumps(r) for r in rows) + "\n")
        path, text = self.draft_of(self.recover(export))
        self.assertIn("UNVERIFIED", text)
        self.assertIn("claude-code-jsonl", text)
        self.assertIn("build the cart", text)
        self.assertIn("cart done", text)
        for secret in self.SECRETS:
            self.assertNotIn(secret, text)
        self.assertNotIn(self.tmp, text)  # no full path of the export
        self.assert_untouched()
        path2, _ = self.draft_of(self.recover(export))  # a second run never overwrites the first draft
        self.assertNotEqual(path, path2)

    def test_vscode_export(self):
        export = os.path.join(self.tmp, "chat.json")
        data = {"initialLocation": "panel", "responderUsername": "GitHub Copilot", "requests": [
            {"requestId": "r1", "message": {"text": "add login " + self.leak, "parts": []},
             "response": [{"value": "login added "}, {"kind": "markdownContent", "content": {"value": "and tested"}},
                          {"kind": "toolInvocationSerialized", "value": "IGNORED-TOOL"}]},
            {"requestId": "r2", "message": "old string message", "response": []}]}
        self.write(export, json.dumps(data))
        _path, text = self.draft_of(self.recover(export))
        self.assertIn("vscode-chat-json", text)
        self.assertIn("add login", text)
        self.assertIn("old string message", text)
        self.assertIn("login added and tested", text)
        self.assertNotIn("IGNORED-TOOL", text)
        for secret in self.SECRETS:
            self.assertNotIn(secret, text)
        self.assert_untouched()

    def test_secret_across_the_cut_is_removed(self):
        export = os.path.join(self.tmp, "chat.jsonl")
        key, tok = "sk-ant-api03-FAKEFAKEFAKEFAKEFAKE1234", "ghp_FAKEfakeFAKEfakeFAKEfake1234"
        rows = [{"type": "user", "message": {"role": "user", "content": "p" * 390 + " " + key + " end"}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "a" * 790 + " " + tok}]}}]
        self.write(export, "\n".join(json.dumps(r) for r in rows) + "\n")
        _path, text = self.draft_of(self.recover(export))
        for fragment in ("sk-ant", "ghp_"):
            self.assertNotIn(fragment, text)

    def test_unsupported_formats_write_nothing(self):
        cases = {"events.jsonl": '{"type":"session.start","data":{}}\n{"type":"user.message","data":{"content":"x"}}\n',
                 "other.json": '{"messages": []}', "notes.txt": "just text"}
        for name, body in cases.items():
            export = os.path.join(self.tmp, name)
            self.write(export, body)
            proc = self.recover(export)
            self.assertEqual(proc.returncode, 3, name)
            self.assertIn("UNSUPPORTED FORMAT", proc.stderr)
        self.assertEqual(sorted(os.listdir(self.mem)), ["MEMORY.md", "project_shop_handoff_20260101.md"])
        self.assert_untouched()

    def test_tag_refused(self):
        export = os.path.join(self.tmp, "chat.jsonl")
        self.write(export, json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n")
        self.assertEqual(self.recover(export, "--tag", "SHOP").returncode, 2)
        self.assert_untouched()


class TestZip(unittest.TestCase):
    def test_private_ip_scan(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        try:
            import build_zip
        finally:
            sys.path.pop(0)
        ip = lambda *parts: ".".join(map(str, parts))  # no literal LAN address in a shipped file
        lan = (ip(192, 168, 1, 5), ip(10, 0, 0, 7), ip(100, 100, 1, 2), ip(172, 20, 3, 4))
        hits = build_zip.problems_in("f", " x ".join(lan), [])
        self.assertEqual(len(hits), 4, hits)
        self.assertEqual(build_zip.problems_in("f", "192.0.2.10 8.8.8.8 100.1.2.3 172.15.0.1 v10.1.2.3.4", []), [])

    def test_zip_contents(self):
        out = tempfile.mkdtemp(prefix="swzip-")
        try:
            proc = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build_zip.py"), "--out", out,
                                   "--allow-dirty"], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            zips = [f for f in os.listdir(out) if f.endswith(".zip")]
            self.assertEqual(len(zips), 1)
            with zipfile.ZipFile(os.path.join(out, zips[0])) as zf:
                names = zf.namelist()
                top = names[0].split("/")[0]
                for need in ("LICENSE", "QUICKSTART.txt", "REVISION", "install.py",
                             "skills/session-wrap/SKILL.md", "skills/session-wrap/bin/session_wrap.py"):
                    self.assertIn("%s/%s" % (top, need), names)
                self.assertRegex(zf.read("%s/REVISION" % top).decode(), r"[0-9a-f]{40}")
                for name in names:
                    base = os.path.basename(name)
                    self.assertNotIn(base, ("settings.json", "settings.local.json", ".env", "MEMORY.md"))
                    self.assertFalse(base.endswith((".jsonl", ".pem", ".key")), name)
        finally:
            shutil.rmtree(out, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
