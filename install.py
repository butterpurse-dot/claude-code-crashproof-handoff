#!/usr/bin/env python3
"""Install, upgrade or remove the session-wrap skill. Python 3.9+, standard library only, no Bash needed.

    python install.py                  install or upgrade (same command; safe to re-run)
    python install.py --startup-check  also add the optional startup check (Claude Code + Copilot CLI hooks)
    python install.py --uninstall      remove it again (files move to a backup folder; handoffs are never touched)
    python install.py --dry-run        print what would change, change nothing

One skill, one listing per tool:
    ~/.agents/skills/session-wrap      the files (read by Copilot CLI, Codex and other .agents/skills tools)
    ~/.claude/skills/session-wrap      a link to it for Claude Code (a copy only where links are not allowed)
Anything replaced or removed goes to ~/.session-wrap/backup/<time>/, outside every skills folder.
"""
import argparse
import datetime
import filecmp
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills", "session-wrap")
SKILL_FILES = ("SKILL.md", "WRAP.md", "AGENTS.md", "config.example.json", "bin/session_wrap.py", "bin/shim.py")
NAME = "session-wrap"
# Personal skill folders each tool reads, from its docs (checked 2026-12):
#   Claude Code  code.claude.com/docs/en/skills          ~/.claude/skills
#   Copilot CLI  docs.github.com .../copilot-cli/.../add-skills  ~/.copilot/skills, ~/.agents/skills
#   Codex        code.visualstudio.com agent-skills-reference    ~/.agents/skills
READS = {
    "Claude Code": (".claude",),
    "Copilot CLI": (".copilot", ".agents"),
    "Codex and other .agents/skills tools": (".agents",),
}


class Installer:
    def __init__(self, home, dry_run):
        self.home = home
        self.dry = dry_run
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.backup_root = os.path.join(home, ".session-wrap", "backup", stamp)
        self.canonical = self.skill_dir(".agents")
        self.script = os.path.join(self.canonical, "bin", "session_wrap.py")
        self.notes = []

    def skill_dir(self, top):
        return os.path.join(self.home, top, "skills", NAME)

    def say(self, msg):
        print(("(dry run) " if self.dry else "") + msg)

    # -- safe file moves ---------------------------------------------------
    def backup(self, path):
        """Move path (file, folder or link) into the backup folder, keeping its place under home."""
        rel = os.path.relpath(path, self.home)
        dst = os.path.join(self.backup_root, rel)
        self.say("backed up %s -> %s" % (path, dst))
        if not self.dry:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(path, dst)

    def copy_file(self, src, dst):
        if os.path.isfile(dst) and not os.path.islink(dst) and filecmp.cmp(src, dst, shallow=False):
            return
        if os.path.lexists(dst):
            self.backup(dst)
        self.say("wrote %s" % dst)
        if not self.dry:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)

    def write_text(self, dst, text):
        if os.path.isfile(dst):
            with open(dst, "r", encoding="utf-8") as handle:
                if handle.read() == text:
                    return
            self.backup(dst)
        self.say("wrote %s" % dst)
        if not self.dry:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)

    # -- skill -------------------------------------------------------------
    def is_ours(self, path):
        skill = os.path.join(path, "SKILL.md")
        try:
            with open(skill, "r", encoding="utf-8") as handle:
                head = handle.read(2000)
        except OSError:
            return False
        return re.search(r"^name:\s*%s\s*$" % NAME, head, re.M) is not None

    def install_skill(self, tools):
        if os.path.islink(self.canonical) or os.path.isfile(self.canonical):
            self.backup(self.canonical)
        if os.path.isdir(self.canonical) and not self.is_ours(self.canonical):
            self.backup(self.canonical)
        # a file that changed is backed up before it is replaced
        for rel in SKILL_FILES:
            self.copy_file(os.path.join(SRC, rel), os.path.join(self.canonical, rel))
        if "claude" in tools:
            self.link_claude()
        # Copilot CLI reads ~/.copilot/skills AND ~/.agents/skills: a second copy there would list twice
        dup = self.skill_dir(".copilot")
        if not self.aliases_canonical(dup) and os.path.lexists(dup) and (self.is_ours(dup) or os.path.islink(dup)):
            self.backup(dup)

    def aliases_canonical(self, path):
        """True when path's skills folder IS the canonical one (one skills folder links to the other)."""
        return os.path.realpath(os.path.dirname(path)) == os.path.realpath(os.path.dirname(self.canonical))

    def link_claude(self):
        entry = self.skill_dir(".claude")
        if self.aliases_canonical(entry):  # backing entry up here would move the canonical install away
            self.say("%s is the same folder as %s: no link needed" % (os.path.dirname(entry), os.path.dirname(self.canonical)))
            return
        if os.path.lexists(entry):
            if os.path.realpath(entry) == os.path.realpath(self.canonical) and (os.path.islink(entry) or _is_junction(entry)):
                return
            self.backup(entry)
        self.say("linked %s -> %s" % (entry, self.canonical))
        if self.dry:
            return
        os.makedirs(os.path.dirname(entry), exist_ok=True)
        try:
            os.symlink(self.canonical, entry, target_is_directory=True)
            return
        except (OSError, NotImplementedError):
            pass
        if os.name == "nt":  # a directory junction needs no admin rights or developer mode
            if subprocess.run(["cmd", "/c", "mklink", "/J", entry, self.canonical],
                              capture_output=True).returncode == 0:
                return
        shutil.copytree(self.canonical, entry)
        self.notes.append("Claude Code got a copy (links not allowed here): re-run install.py after an upgrade.")

    def install_shim(self):
        if os.name == "nt":
            return
        dst = os.path.join(self.home, ".local", "bin", "session_wrap.py")
        self.copy_file(os.path.join(SRC, "bin", "shim.py"), dst)
        if not self.dry:
            os.chmod(dst, 0o755)

    def refresh_old_hook(self):
        """install.sh 1.x put session-resume.sh here and the user wired it by hand: keep that hook working."""
        old = os.path.join(self.home, ".claude", "hooks", "session-resume.sh")
        if os.path.isfile(old):
            self.copy_file(os.path.join(os.path.dirname(os.path.dirname(SRC)), "hooks", "session-resume.sh"), old)

    # -- optional startup check ---------------------------------------------
    def claude_hook(self):
        return {"type": "command", "command": sys.executable,
                "args": [self.script, "--tool", "claude", "check", "--json"], "timeout": 10}

    def edit_claude_settings(self, add):
        path = os.path.join(self.home, ".claude", "settings.json")
        data = {}
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
            except ValueError as exc:
                self.notes.append("NOT changed %s: it is not valid JSON (%s)" % (path, exc))
                return
            if not isinstance(data, dict):
                self.notes.append("NOT changed %s: top level is not an object" % path)
                return
        hooks = data.get("hooks") if isinstance(data.get("hooks"), dict) else {}
        groups = hooks.get("SessionStart") if isinstance(hooks.get("SessionStart"), list) else []
        kept = []
        for group in groups:  # every other hook is kept exactly as it was
            if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                handlers = [h for h in group["hooks"] if not _is_our_hook(h)]
                if handlers:
                    kept.append(dict(group, hooks=handlers))
            else:
                kept.append(group)
        if add:
            kept.append({"hooks": [self.claude_hook()]})
        if kept == groups:
            return
        new = dict(data)
        new_hooks = dict(hooks)
        if kept:
            new_hooks["SessionStart"] = kept
        else:
            new_hooks.pop("SessionStart", None)
        if new_hooks:
            new["hooks"] = new_hooks
        else:
            new.pop("hooks", None)
        if os.path.isfile(path):
            self.say("backed up %s -> %s" % (path, os.path.join(self.backup_root, ".claude", "settings.json")))
            if not self.dry:
                dst = os.path.join(self.backup_root, ".claude", "settings.json")
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(path, dst)
        self.say("updated %s (SessionStart startup check %s)" % (path, "added" if add else "removed"))
        if not self.dry:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".session-wrap.tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(new, handle, indent=2)
                handle.write("\n")
            os.replace(tmp, path)

    def copilot_hook_text(self):
        args = [sys.executable, self.script, "--tool", "copilot", "check", "--copilot-json"]
        bash = " ".join(shlex.quote(a) for a in args)
        pwsh = "& " + " ".join("'%s'" % a.replace("'", "''") for a in args)
        return json.dumps({"version": 1, "hooks": {"sessionStart": [
            {"type": "command", "bash": bash, "powershell": pwsh, "timeoutSec": 10}]}}, indent=2) + "\n"

    # -- report ----------------------------------------------------------------
    def listings(self):
        """How many session-wrap skills each tool will list (1 is right)."""
        return {tool: len({os.path.realpath(self.skill_dir(top)) for top in tops if self.is_ours(self.skill_dir(top))})
                for tool, tops in READS.items()}  # two linked folders are one copy

    def plugin_installed(self):
        path = os.path.join(self.home, ".claude", "plugins", "installed_plugins.json")
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return "crashproof-handoff" in handle.read()
        except OSError:
            return False


def _is_junction(path):
    try:
        return os.path.isjunction(path)  # Python 3.12+
    except AttributeError:
        return False


def _is_our_hook(handler):
    if not isinstance(handler, dict):
        return False
    text = " ".join([str(handler.get("command", ""))] + [str(a) for a in handler.get("args", []) or []])
    return "session-resume.sh" in text or ("session_wrap.py" in text and " check" in text)


def _config_mode(home):
    path = os.environ.get("SESSION_WRAP_CONFIG") or os.path.join(home, ".config", "session-wrap", "config.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            cfg = json.load(handle)
    except (OSError, ValueError):
        return "on-demand", None
    if not isinstance(cfg, dict):
        return "on-demand", path
    if "mode" in cfg:
        return cfg["mode"], path
    return ("auto" if any(k in cfg for k in ("successor", "auto_wrap", "projects")) else "on-demand"), path


def main(argv=None):
    ap = argparse.ArgumentParser(description="Install, upgrade or remove the session-wrap skill.")
    ap.add_argument("--uninstall", action="store_true", help="remove the skill, link, shim and startup check")
    ap.add_argument("--startup-check", action="store_true", help="add the optional startup check hooks")
    ap.add_argument("--no-claude", action="store_true", help="do not add the Claude Code link")
    ap.add_argument("--dry-run", action="store_true", help="print what would change, change nothing")
    args = ap.parse_args(argv)

    home = os.path.expanduser("~")
    inst = Installer(home, args.dry_run)
    tools = () if args.no_claude else ("claude",)

    if args.uninstall:
        for path in (inst.skill_dir(".claude"), inst.canonical, inst.skill_dir(".copilot")):
            if os.path.lexists(path) and (inst.is_ours(path) or os.path.islink(path) or _is_junction(path)):
                inst.backup(path)
        shim = os.path.join(home, ".local", "bin", "session_wrap.py")
        if os.path.isfile(shim):
            with open(shim, "r", encoding="utf-8", errors="replace") as handle:
                if "session_wrap shim" in handle.read():
                    inst.backup(shim)
        inst.edit_claude_settings(add=False)
        hook = os.path.join(home, ".copilot", "hooks", "session-wrap.json")
        if os.path.isfile(hook):
            inst.backup(hook)
        print("Removed. Handoffs and MEMORY.md were not touched. Backups: %s" % inst.backup_root)
        return 0

    inst.install_skill(tools)
    inst.install_shim()
    inst.refresh_old_hook()
    if args.startup_check:
        if "claude" in tools:
            inst.edit_claude_settings(add=True)
        inst.write_text(os.path.join(home, ".copilot", "hooks", "session-wrap.json"), inst.copilot_hook_text())

    mode, cfg_path = _config_mode(home)
    print("")
    print("session-wrap installed: %s" % inst.canonical)
    for tool, count in (inst.listings().items() if not args.dry_run else ()):
        print("  %-38s lists it %d time(s)%s" % (tool, count, "" if count == 1 else "  <-- check"))
    if inst.plugin_installed():
        print("  WARN the crashproof-handoff Claude plugin is also installed: Claude Code would list the skill twice."
              " Remove one (claude plugin uninstall crashproof-handoff, or re-run with --no-claude).")
    print("Mode: %s%s" % (mode, " (from %s)" % cfg_path if cfg_path else " (default; no config file)"))
    if mode == "on-demand":
        print("  Say 'wrap up' or /session-wrap: it saves a handoff and prints the prompt for your next chat."
              " Nothing is started, archived or sent anywhere.")
    for note in inst.notes:
        print("NOTE " + note)
    print("Startup check by hand: %s %s --tool <claude|copilot|codex> check" % (
        os.path.basename(sys.executable), inst.script))
    if any(n.startswith("NOT changed") for n in inst.notes):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
