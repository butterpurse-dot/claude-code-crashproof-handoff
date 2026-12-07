#!/usr/bin/env python3
"""session-wrap CLI (model-neutral helper).

Standard library only, Python 3.9 compatible.  Invoked as:
    python3 bin/session_wrap.py <cmd> ...

Commands: paths, config, retag, successor, audit, pointers, autowrap-check, salvage.
"""
from __future__ import annotations

import collections
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

PROJECT_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
HARNESSES = ("claude-rc", "command", "none")
TAG_RE = re.compile(r"^[A-Z0-9][A-Z0-9 ./_#-]*$")
PLACEHOLDER_RE = re.compile(r"\{(prompt|mode|project|title|gen)\}")

DEFAULT_SUCCESSOR = {
    "enabled": True,
    "harness": "claude-rc",
    "permission_mode": "default",
    "max_gen": 5,
    "command": [],
}

DEFAULT_AUTO_WRAP = {
    "enabled": True,
    "pct": 70,
    "window_tokens": 400000,
    "gate_cmd": [],
    "project_cmd": [],
}


class CliError(Exception):
    """A user-facing error: message goes to stderr, code is the exit status."""

    def __init__(self, message, code=2):
        super().__init__(message)
        self.message = message
        self.code = code


class BadConfig(Exception):
    """Raised while loading/validating the config file."""


# --------------------------------------------------------------------------- #
# config
# --------------------------------------------------------------------------- #
def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_successor(succ, where):
    if not isinstance(succ, dict):
        raise BadConfig("%s is not an object" % where)
    for key, val in succ.items():
        if key == "enabled":
            if not isinstance(val, bool):
                raise BadConfig("%s.enabled is not a bool" % where)
        elif key == "harness":
            if not isinstance(val, str) or val not in HARNESSES:
                raise BadConfig(
                    "%s.harness is not one of %s" % (where, ", ".join(HARNESSES))
                )
        elif key == "permission_mode":
            if not isinstance(val, str) or val == "":
                raise BadConfig("%s.permission_mode must be a non-empty string" % where)
        elif key == "max_gen":
            if not _is_int(val) or val < 0:
                raise BadConfig("%s.max_gen must be an int >= 0" % where)
        elif key == "command":
            if not isinstance(val, list) or any(
                not isinstance(item, str) for item in val
            ):
                raise BadConfig("%s.command must be a list of strings" % where)
        else:
            raise BadConfig("%s has unknown key %r" % (where, key))


def _validate_auto_wrap(aw, where):
    if not isinstance(aw, dict):
        raise BadConfig("%s is not an object" % where)
    for key, val in aw.items():
        if key == "enabled":
            if not isinstance(val, bool):
                raise BadConfig("%s.enabled is not a bool" % where)
        elif key == "pct":
            if not _is_int(val) or not 1 <= val <= 99:
                raise BadConfig("%s.pct must be an int 1..99" % where)
        elif key == "window_tokens":
            if not _is_int(val) or val < 1000:
                raise BadConfig("%s.window_tokens must be an int >= 1000" % where)
        elif key in ("gate_cmd", "project_cmd"):
            if not isinstance(val, list) or any(not isinstance(item, str) for item in val):
                raise BadConfig("%s.%s must be a list of strings" % (where, key))
        else:
            raise BadConfig("%s has unknown key %r" % (where, key))


def _validate_config(cfg):
    if not isinstance(cfg, dict):
        raise BadConfig("top-level value is not an object")
    if "memory_dir" in cfg and not isinstance(cfg["memory_dir"], str):
        raise BadConfig("memory_dir is not a string")
    if "successor" in cfg:
        _validate_successor(cfg["successor"], "successor")
    if "auto_wrap" in cfg:
        _validate_auto_wrap(cfg["auto_wrap"], "auto_wrap")
    if "projects" in cfg:
        projects = cfg["projects"]
        if not isinstance(projects, dict):
            raise BadConfig("projects is not an object")
        for name, pinfo in projects.items():
            if not isinstance(pinfo, dict):
                raise BadConfig("projects.%s is not an object" % name)
            if "successor" in pinfo:
                _validate_successor(pinfo["successor"], "projects.%s.successor" % name)
            if "auto_wrap" in pinfo:
                _validate_auto_wrap(pinfo["auto_wrap"], "projects.%s.auto_wrap" % name)


def _home(env):
    return env.get("HOME") or os.path.expanduser("~")


def config_path(env):
    raw = env.get("SESSION_WRAP_CONFIG")
    if not raw:
        raw = os.path.join(_home(env), ".config", "session-wrap", "config.json")
    return os.path.abspath(os.path.expanduser(raw))


def load_config(env):
    path = config_path(env)
    if not os.path.exists(path):
        return path, {}, False
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        raise BadConfig(str(exc))
    try:
        cfg = json.loads(text)
    except ValueError as exc:
        raise BadConfig(str(exc))
    _validate_config(cfg)
    return path, cfg, True


def _effective(cfg, project, key, defaults):
    """Defaults, then the top-level `key` object, then projects.<project>.<key> merged over it."""
    eff = dict(defaults)
    top = cfg.get(key)
    if isinstance(top, dict):
        eff.update(top)
    projects = cfg.get("projects")
    if isinstance(projects, dict):
        pinfo = {str(k).lower(): v for k, v in projects.items()}.get(project)
        if isinstance(pinfo, dict):
            override = pinfo.get(key)
            if isinstance(override, dict):
                eff.update(override)
    return eff


def effective_successor(cfg, project):
    return _effective(cfg, project, "successor", DEFAULT_SUCCESSOR)


def resolve_memory_dir(cfg, env):
    configured = cfg.get("memory_dir")
    if configured:
        return os.path.abspath(os.path.expanduser(configured))
    home = _home(env)
    slug = re.sub(r"[^A-Za-z0-9]", "-", home)
    return os.path.join(
        os.path.abspath(home), ".claude", "projects", slug, "memory"
    )


# --------------------------------------------------------------------------- #
# argument parsing helpers
# --------------------------------------------------------------------------- #
def _opt_name(flag):
    return flag.lstrip("-").replace("-", "_")


def parse_opts(args, value_flags, bool_flags=(), multi_flags=()):
    """multi_flags (a subset of value_flags) may repeat; their option keeps a list of every value."""
    opts = {}
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in bool_flags:
            opts[_opt_name(arg)] = True
            index += 1
        elif arg in value_flags:
            if index + 1 >= len(args):
                raise CliError("session-wrap: missing value for %s" % arg)
            if arg in multi_flags:
                opts.setdefault(_opt_name(arg), []).append(args[index + 1])
            else:
                opts[_opt_name(arg)] = args[index + 1]
            index += 2
        else:
            raise CliError("session-wrap: unknown argument %s" % arg)
    return opts


def validate_project(raw):
    if not isinstance(raw, str):
        raise CliError("session-wrap: bad project name")
    project = raw.lower()
    if not PROJECT_RE.match(project):
        raise CliError("session-wrap: bad project name")
    return project


def validate_date(raw):
    if not re.match(r"^\d{8}$", raw):
        raise CliError("session-wrap: bad date")
    try:
        datetime.datetime.strptime(raw, "%Y%m%d")
    except ValueError:
        raise CliError("session-wrap: bad date")
    return raw


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #
def _handoff_path(mem, project, date):
    return os.path.join(mem, "project_%s_handoff_%s.md" % (project, date))


def cmd_paths(opts, cfg, env):
    project = opts["project"]
    date = opts.get("date")
    if date is None:
        date = datetime.date.today().strftime("%Y%m%d")
    else:
        date = validate_date(date)
    mem = resolve_memory_dir(cfg, env)
    result = {
        "memory_dir": mem,
        "memory_index": os.path.join(mem, "MEMORY.md"),
        "handoff": _handoff_path(mem, project, date),
    }
    print(json.dumps(result, sort_keys=True))
    return 0


def cmd_config(opts, cfg, env, path, found):
    project = opts["project"]
    result = {
        "config_path": path,
        "config_found": found,
        "memory_dir": resolve_memory_dir(cfg, env),
        "successor": effective_successor(cfg, project),
    }
    print(json.dumps(result, sort_keys=True))
    return 0


def atomic_write(path, content):
    directory = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".memory.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def retag_memory(mem_dir, project, name, hook, label=None):
    if "/" in name or "\n" in name:
        raise CliError("session-wrap: bad file name")
    label = (label if label is not None else project).strip().upper()
    if not TAG_RE.match(label):
        raise CliError("session-wrap: bad tag")
    if "\n" in hook or "\r" in hook:
        raise CliError("session-wrap: hook must be one line")
    if "superseded" in hook.lower():  # session-resume.sh hides any index line that says superseded
        raise CliError("session-wrap: hook must not say superseded")
    tag = "\u2605READ FIRST FOR %s (current)\u2605" % label
    hook = hook.strip()
    new_line = "- [%s](%s) \u2014 %s" % (name, name, tag)
    if hook:
        new_line += " " + hook
    new_line += "\n"

    os.makedirs(mem_dir, exist_ok=True)
    path = os.path.join(mem_dir, "MEMORY.md")
    content = ""
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8", newline="") as handle:
            content = handle.read()

    lines = content.splitlines(keepends=True)
    phrase = ("read first for %s (current)" % label).lower()
    removed = [i for i, line in enumerate(lines) if phrase in line.lower()]

    if removed:
        first = removed[0]
        removed_set = set(removed)
        out_lines = []
        for i, line in enumerate(lines):
            if i == first:
                out_lines.append(new_line)
            elif i in removed_set:
                continue
            else:
                out_lines.append(line)
    else:
        insert_at = len(lines)
        for i, line in enumerate(lines):
            if line.rstrip("\r\n") == "## Projects (Current)":
                insert_at = i + 1
                break
        out_lines = list(lines)
        if insert_at > 0 and not out_lines[insert_at - 1].endswith("\n"):
            out_lines[insert_at - 1] += "\n"
        out_lines.insert(insert_at, new_line)

    atomic_write(path, "".join(out_lines))
    return len(removed)


def cmd_retag(opts, cfg, env):
    project = opts["project"]
    if "file" not in opts:
        raise CliError("session-wrap: retag requires --file")
    name = opts["file"]
    hook = opts.get("hook", "")
    mem = resolve_memory_dir(cfg, env)
    removed = retag_memory(mem, project, name, hook, opts.get("tag"))
    print("RETAGGED %s -> %s (removed %d old line(s))" % (project, name, removed))
    return 0


def cmd_successor(opts, cfg, env):
    project = opts["project"]
    succ = effective_successor(cfg, project)

    if not succ["enabled"]:
        print("SUCCESSOR OFF: disabled by config")
        return 0

    if "gen" not in opts:
        raise CliError("session-wrap: successor requires --gen")
    try:
        gen = int(opts["gen"])
    except (TypeError, ValueError):
        raise CliError("session-wrap: bad gen")

    if gen > succ["max_gen"]:
        print("SUCCESSOR OFF: GEN %d exceeds max_gen %d" % (gen, succ["max_gen"]))
        return 0

    prompt_file = opts.get("prompt_file")
    if prompt_file is None:
        raise CliError("session-wrap: successor requires --prompt-file")
    if not os.path.isfile(prompt_file):
        raise CliError("session-wrap: prompt file not found: %s" % prompt_file)
    with open(prompt_file, "r", encoding="utf-8") as handle:
        text = handle.read()
    if not text.strip():
        raise CliError("session-wrap: prompt file empty: %s" % prompt_file)

    parent = opts.get("parent") or "unknown"
    task = " ".join((opts.get("task") or "").split())[:50]
    # owner 2026-11-21: a readable, traceable name: project, what it works on, GEN, when
    title = ("%s: %s (successor GEN %d, %s)" % (project, task, gen, time.strftime("%m-%d %H:%M"))
             if task else "%s successor GEN %d" % (project, gen))
    tags = ["successor", project]
    chain = "\n".join(
        [
            "SUCCESSOR GEN %d of chain started by %s." % (gen, parent),
            "Work the handoff's Next steps; claim on coord first; never ask the "
            "owner. At your end run session-wrap (it spawns GEN %d only if real "
            "work remains)." % (gen + 1),
            "If the handoff's next steps need the owner only, report and stop.",
        ]
    )
    prompt = text.rstrip() + "\n\n" + chain

    harness = succ["harness"]
    mode = succ["permission_mode"]

    if harness == "none":
        print(
            "SUCCESSOR OFF: harness none; resume prompt at %s"
            % os.path.abspath(prompt_file)
        )
        return 0

    if harness == "claude-rc":
        spawn_request = (
            "SPAWN REQUEST (owner rule 2026-11-15 16:06, session-wrap \u00a74). Call create_session with "
            'permission_mode %s, environment_id <ENV>, title "%s", '
            'tags ["successor","%s"], and prompt: <<< %s >>>. '
            "Then reply only with the new session id. Do nothing else."
            % (mode, title, project, prompt)
        )
        print(
            json.dumps(
                {
                    "action": "claude-rc",
                    "permission_mode": mode,
                    "title": title,
                    "tags": tags,
                    "prompt": prompt,
                    "spawn_request": spawn_request,
                },
                sort_keys=True,
            )
        )
        return 0

    # harness == "command"
    command = succ["command"]
    if not command:
        raise CliError("session-wrap: command harness requires a non-empty command")

    # One pass, so a placeholder that appears inside the prompt text is never expanded again.
    values = {"prompt": prompt, "mode": mode, "project": project, "title": title, "gen": str(gen)}
    argv = [PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], element) for element in command]

    # Checked on every element, so a wrapper (fleet-run ... -- claude) cannot slip one through. Claude successors go
    # only through the claude-rc harness (the Remote Control spawner); Hermes must never auto-start.
    names = {os.path.basename(element) for element in argv}
    if "hermes" in names:
        sys.stderr.write("REFUSED: hermes must never auto-start\n")
        return 3
    if "claude" in names:
        sys.stderr.write("REFUSED: start Claude successors with harness claude-rc, not command\n")
        return 3

    if opts.get("dry_run"):
        print(json.dumps({"action": "command", "argv": argv}, sort_keys=True))
        return 0

    home = _home(env)
    log_dir = os.path.join(home, ".cache", "session-wrap")
    os.makedirs(log_dir, exist_ok=True)
    log = os.path.join(log_dir, "%s-gen%d.log" % (project, gen))
    try:
        fresh = time.time() - os.path.getmtime(log) < 3600
    except OSError:
        fresh = False
    if fresh:
        print("SUCCESSOR OFF: GEN %d already started within the hour (log %s)" % (gen, log))
        return 0
    try:
        with open(log, "wb") as handle:
            proc = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
    except OSError as exc:
        raise CliError("session-wrap: cannot start %s: %s" % (argv[0], exc))

    print(
        json.dumps(
            {"action": "command", "argv": argv, "pid": proc.pid, "log": log},
            sort_keys=True,
        )
    )
    return 0


# --------------------------------------------------------------------------- #
# auto-wrap: hook check and model-free salvage
# --------------------------------------------------------------------------- #
TAIL_BYTES = 2 * 1024 * 1024
GATE_TIMEOUT = 10
GATE_STOP = 75
GIT_TIMEOUT = 20
TOKEN_KEYS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
ASSISTANT_KEEP = 5
ASSISTANT_CUT = 800
PROMPT_KEEP = 8
PROMPT_CUT = 400
STATUS_LINES = 30
SID_BAD_RE = re.compile(r"[^A-Za-z0-9._-]")


def _git_out(repo, *args):
    """stdout of `git -C repo args`; raises RuntimeError(first error line) on any failure."""
    try:
        proc = subprocess.run(
            ["git", "-C", repo] + list(args), stdin=subprocess.DEVNULL, capture_output=True,
            encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT, env=dict(os.environ, LC_ALL="C"),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(str(exc))
    if proc.returncode != 0:
        first, _, _ = (proc.stderr.strip() or proc.stdout.strip()).partition("\n")
        raise RuntimeError(first or "exit %d" % proc.returncode)
    return proc.stdout


def _project_from_cwd(cwd):
    """Lowercased basename of the git top level of cwd; None when cwd is empty or not in a git work tree."""
    if not cwd:
        return None
    try:
        top = _git_out(str(cwd), "rev-parse", "--show-toplevel").strip()
    except RuntimeError:
        return None
    return os.path.basename(top).lower()


def _expand_cmd(cmd, env, **values):
    """`~` at the start of an element is the home dir; {project} and {cwd} are replaced."""
    home = _home(env)
    argv = []
    for item in cmd:
        if item == "~" or item.startswith("~/"):
            item = home + item[1:]
        for key, val in values.items():
            item = item.replace("{%s}" % key, val)
        argv.append(item)
    return argv


def _project_from_cmd(project_cmd, cwd, env):
    """First stdout line of project_cmd ({cwd} replaced), e.g. the budget gate's own classifier; None on any failure."""
    if not project_cmd or not cwd:
        return None
    try:
        proc = subprocess.run(
            _expand_cmd(project_cmd, env, cwd=str(cwd)), stdin=subprocess.DEVNULL, capture_output=True,
            encoding="utf-8", errors="replace", timeout=GATE_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    name = proc.stdout.strip().partition("\n")[0].strip().lower()
    return name if proc.returncode == 0 and PROJECT_RE.match(name) else None


def _gate_says_stop(gate_cmd, project, env):
    """Run the budget gate (output discarded). Only exit status GATE_STOP is a stop."""
    if not gate_cmd:
        return False
    argv = _expand_cmd(gate_cmd, env, project=project)
    try:
        proc = subprocess.run(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=GATE_TIMEOUT
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == GATE_STOP


def _read_tail(path):
    with open(path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(max(0, size - TAIL_BYTES))
        return handle.read().decode("utf-8", errors="replace")


def _usage_dicts(path):
    """Yield message.usage of the assistant lines in the transcript tail, newest first.
    Split on "\\n" only (str.splitlines also splits on U+2028). A cut first line is bad JSON and is skipped."""
    for line in reversed(_read_tail(path).split("\n")):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict) or obj.get("type") != "assistant":
            continue
        message = obj.get("message")
        usage = message.get("usage") if isinstance(message, dict) else None
        if isinstance(usage, dict):
            yield usage


def _autowrap_check(args, env, stdin):
    opts = parse_opts(args, ("--project",))
    data = json.loads(stdin.read())
    if not isinstance(data, dict):
        return 0
    transcript = str(data.get("transcript_path") or "")
    if not transcript:
        return 0
    if "/subagents/" in transcript:
        return 0
    if not os.path.isfile(transcript):
        return 0
    sid = SID_BAD_RE.sub("_", str(data.get("session_id") or ""))
    if not sid:
        return 0
    marker = os.path.join(_home(env), ".local", "state", "session-wrap", "autowrap-" + sid)
    if os.path.exists(marker):
        return 0
    _path, cfg, _found = load_config(env)
    project = opts.get("project")
    if project is None:
        top = _effective(cfg, "", "auto_wrap", DEFAULT_AUTO_WRAP)
        project = _project_from_cmd(top["project_cmd"], data.get("cwd"), env) or _project_from_cwd(data.get("cwd"))
    if project is None:
        return 0
    project = validate_project(project)
    aw = _effective(cfg, project, "auto_wrap", DEFAULT_AUTO_WRAP)
    if not aw["enabled"]:
        return 0

    usage = next(_usage_dicts(transcript), {})
    used = sum(v for v in (usage.get(k) for k in TOKEN_KEYS) if _is_int(v))
    pct_used = used * 100 // aw["window_tokens"]
    reasons = []
    if pct_used >= aw["pct"]:
        reasons.append("context at %d%% of %d tokens (limit %d%%)" % (pct_used, aw["window_tokens"], aw["pct"]))
    if _gate_says_stop(aw["gate_cmd"], project, env):
        reasons.append("budget gate says stop")
    if not reasons:
        return 0

    try:
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w"):
            pass
    except OSError:
        pass
    message = (
        "AUTO-WRAP (session-wrap): %s. Finish the current step only, then run skill session-wrap now for project %s: "
        "handoff, resume prompt, successor (none on a budget stop), then archive this session. Start no new work." % ("; ".join(reasons), project)
    )
    event = str(data.get("hook_event_name") or "PostToolUse")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": message}}))
    return 0


def cmd_autowrap_check(args, env, stdin):
    """Hook entry (PostToolUse, UserPromptSubmit). A hook must never fail the session: every error exits 0, silent."""
    try:
        return _autowrap_check(args, env, stdin)
    except Exception:
        return 0


def _msg_texts(obj):
    """Text of message.content: a string is one text; a list gives the text of its {type: text} blocks."""
    message = obj.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [str(b.get("text", "")) for b in content if isinstance(b, dict) and b.get("type") == "text"]
    return []


def _has_tool_result(obj):
    message = obj.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


def _scan_transcript(path):
    """(info, human prompts, assistant text blocks) from a transcript jsonl; bad lines are skipped."""
    info = {"session_id": None, "cwd": None, "summary": None}
    answers = collections.deque(maxlen=ASSISTANT_KEEP)
    prompts = collections.deque(maxlen=PROMPT_KEEP)
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="\n") as handle:
            for line in handle:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                for key, field in (("session_id", "sessionId"), ("cwd", "cwd")):
                    if info[key] is None and isinstance(obj.get(field), str):
                        info[key] = obj[field]
                kind = obj.get("type")
                if obj.get("isCompactSummary"):
                    info["summary"] = "\n".join(_msg_texts(obj))
                elif kind == "assistant":
                    answers.extend(t[:ASSISTANT_CUT] for t in _msg_texts(obj) if t.strip())
                elif kind == "user" and not _has_tool_result(obj):
                    text = "\n".join(_msg_texts(obj))
                    if text.strip():
                        prompts.append(text[:PROMPT_CUT])
    except OSError as exc:
        raise CliError("session-wrap: cannot read transcript: %s" % exc)
    return info, list(prompts), list(answers)


def _git_fact(repo, *args):
    try:
        return _git_out(repo, *args).strip()
    except RuntimeError as exc:
        return "(git error: %s)" % exc


def _repo_facts(repo):
    try:
        unpushed = _git_out(repo, "log", "--oneline", "@{u}..HEAD").strip()
    except RuntimeError:
        unpushed = ""
    lines = [
        "- repo: %s" % repo,
        "  - branch: %s" % _git_fact(repo, "rev-parse", "--abbrev-ref", "HEAD"),
        "  - HEAD: %s" % _git_fact(repo, "rev-parse", "--short", "HEAD"),
        "  - uncommitted (git status --short, first %d lines):" % STATUS_LINES,
    ]
    lines += ["      " + t for t in _git_fact(repo, "status", "--short").splitlines()[:STATUS_LINES]]
    lines.append("  - unpushed (git log --oneline @{u}..HEAD; empty when no upstream or git failed):")
    lines += ["      " + t for t in unpushed.splitlines()]
    return lines


def _numbered(items):
    return ["%d. %s" % (n, " ".join(t.split())) for n, t in enumerate(items, 1)]


def _salvage_text(project, stamp, info, transcript, repos, prompts, answers):
    lines = [
        "# %s handoff (SALVAGED %s from session %s, model-free)" % (project, stamp, info["session_id"] or "unknown"),
        "",
        "## State (verified)",
        "",
        "Git facts, read by script at %s:" % stamp,
        "",
    ]
    if not repos:
        lines.append("(no --repo given: no git state read)")
    for repo in repos:
        lines += _repo_facts(repo)
    lines += [
        "",
        "## In flight",
        "",
        "unknown: salvaged after the session stopped; check running jobs before acting",
        "",
        "## NOT done / unproven",
        "",
        "everything below comes from the transcript and is unverified",
        "",
        "## Next steps",
        "",
        "1. Verify state, then continue from the last summary and prompts below.",
        "",
        "## Decisions / rules",
        "",
        info["summary"] or "none found",
        "",
        "## How to resume",
        "",
        "- Transcript: %s" % transcript,
        "- Working directory: %s" % (info["cwd"] or "unknown"),
        "",
        "Last human prompts:",
    ]
    lines += _numbered(prompts)
    lines += ["", "Last assistant messages:"]
    lines += _numbered(answers)
    return "\n".join(lines) + "\n"


def cmd_salvage(opts, cfg, env):
    project = opts["project"]
    if "transcript" not in opts:
        raise CliError("session-wrap: salvage requires --transcript")
    transcript = os.path.abspath(os.path.expanduser(opts["transcript"]))
    if not os.path.isfile(transcript):
        raise CliError("session-wrap: transcript not found: %s" % transcript)
    info, prompts, answers = _scan_transcript(transcript)
    now = datetime.datetime.now()
    mem = resolve_memory_dir(cfg, env)
    out = opts.get("out")
    if out is None:
        out = _handoff_path(mem, project, now.strftime("%Y%m%d"))
    out = os.path.abspath(os.path.expanduser(out))
    repos = [os.path.expanduser(r) for r in opts.get("repo", [])]
    text = _salvage_text(project, now.strftime("%Y-%m-%d %H:%M"), info, transcript, repos, prompts, answers)
    try:
        if os.path.exists(out):
            with open(out, "r", encoding="utf-8", newline="") as handle:
                text += "\n---\n\n" + handle.read()
        os.makedirs(os.path.dirname(out), exist_ok=True)
        atomic_write(out, text)
    except OSError as exc:
        raise CliError("session-wrap: cannot write %s: %s" % (out, exc))
    if "tag" in opts or "hook" in opts:
        name = os.path.basename(out)
        hook = opts.get("hook", "salvaged %s" % now.strftime("%Y-%m-%d"))
        removed = retag_memory(mem, project, name, hook, opts.get("tag"))
        print("RETAGGED %s -> %s (removed %d old line(s))" % (project, name, removed))
    print("SALVAGED %s" % out)
    return 0


POINTER_FILES = (".codex/AGENTS.md", ".gemini/GEMINI.md", ".config/opencode/AGENTS.md")
POINTER_BEGIN = "<!-- session-wrap:begin -->"
POINTER_END = "<!-- session-wrap:end -->"
POINTER_BLOCK = (POINTER_BEGIN + "\nSession wrap (any model): at session end, at high context, or when asked to wrap up, save "
                 "context or hand off, follow ~/.claude/skills/session-wrap/WRAP.md.\n" + POINTER_END + "\n")
POINTER_RE = re.compile(re.escape(POINTER_BEGIN) + r".*?" + re.escape(POINTER_END) + r"\n?", re.S)


def cmd_pointers(env):
    """Put (or refresh) a marked WRAP.md pointer block in each non-Claude tool's global instructions that already exists.
    A missing file is never created; text outside the block is never changed."""
    home = _home(env)
    for rel in POINTER_FILES:
        path = os.path.join(home, rel)
        if not os.path.isfile(path):
            print("SKIP %s (absent)" % rel)
            continue
        with open(path, "r", encoding="utf-8", newline="") as handle:
            text = handle.read()
        if POINTER_RE.search(text):
            new = POINTER_RE.sub(lambda _m: POINTER_BLOCK, text, count=1)
        else:
            new = text + ("" if text.endswith("\n") or not text else "\n") + POINTER_BLOCK
        if new == text:
            print("OK %s" % rel)
        else:
            atomic_write(path, new)
            print("UPDATED %s" % rel)
    return 0


def cmd_audit(args, env):
    exe = shutil.which("handoff-audit")
    if exe is None:
        home = _home(env)
        candidate = os.path.join(home, ".local", "bin", "handoff-audit")
        if os.path.isfile(candidate):
            exe = candidate
    if exe is None:
        sys.stderr.write("session-wrap: handoff-audit not installed\n")
        return 2
    try:
        result = subprocess.run([exe] + list(args))
    except OSError:
        sys.stderr.write("session-wrap: handoff-audit not installed\n")
        return 2
    return result.returncode


# --------------------------------------------------------------------------- #
# dispatch
# --------------------------------------------------------------------------- #
_OPTS = {
    "paths": (("--project", "--date"), ()),
    "config": (("--project",), ()),
    "retag": (("--project", "--file", "--hook", "--tag"), ()),
    "successor": (
        ("--project", "--prompt-file", "--gen", "--parent", "--task"),
        ("--dry-run",),
    ),
    "salvage": (("--project", "--transcript", "--repo", "--out", "--tag", "--hook"), ()),
}
_MULTI = {"salvage": ("--repo",)}


def _dispatch(argv):
    env = os.environ
    command = argv[0]
    rest = argv[1:]

    if command == "audit":
        return cmd_audit(rest, env)
    if command == "autowrap-check":
        return cmd_autowrap_check(rest, env, sys.stdin)
    if command == "pointers":
        if rest:
            sys.stderr.write("session-wrap: pointers takes no arguments\n")
            return 2
        return cmd_pointers(env)

    if command not in _OPTS:
        sys.stderr.write("session-wrap: unknown command %s\n" % command)
        return 2

    try:
        cfg_path, cfg, found = load_config(env)
    except BadConfig as exc:
        sys.stderr.write(
            "session-wrap: bad config %s: %s\n" % (config_path(env), exc)
        )
        return 2

    value_flags, bool_flags = _OPTS[command]
    opts = parse_opts(rest, value_flags, bool_flags, _MULTI.get(command, ()))
    opts["project"] = validate_project(opts.get("project"))

    if command == "paths":
        return cmd_paths(opts, cfg, env)
    if command == "config":
        return cmd_config(opts, cfg, env, cfg_path, found)
    if command == "retag":
        return cmd_retag(opts, cfg, env)
    if command == "salvage":
        return cmd_salvage(opts, cfg, env)
    return cmd_successor(opts, cfg, env)


def main(argv):
    if not argv:
        sys.stderr.write("session-wrap: no command given\n")
        return 2
    try:
        return _dispatch(list(argv))
    except CliError as exc:
        sys.stderr.write(exc.message + "\n")
        return exc.code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
