---
name: session-wrap
description: Project-aware end-of-session closeout for ANY project, run autonomously - triggered by an AUTO-WRAP hook line (context limit or budget gate), by "wrap"/"save context"/"hand off", or when the work is done. Writes the verified handoff + read-first pointer, syncs the project state store, writes the resume prompt, starts the successor session with that prompt (permission mode from the user config), then archives this session. Also salvages a killed session from its transcript. Auto-checkpoints mid-session. The one session-wrap skill (merged with the crashproof-handoff plugin 2026-12-05).
---

# Session Wrap (Claude entry point)

The procedure is model-neutral and lives next to this file: read `WRAP.md` in this skill's folder
(`~/.claude/skills/session-wrap/WRAP.md`) and follow every section, §0 to Completion.

`<MEM>` (the memory dir WRAP.md writes to) = the dir printed by `echo "${SESSION_WRAP_MEM:-$([ -d ~/.claude ] && echo ~/.claude/projects/$(printf %s "$HOME" | tr / -)/memory || echo ~/.session-wrap/memory)}"`.

Claude specifics:
- The successor's permission mode and the on/off switch come from `~/.config/session-wrap/config.json`
  (`~/.local/bin/session_wrap.py config --project <proj>`). Never pick a mode yourself.
- With harness `claude-rc`, use the Remote Control session tools as described in WRAP.md "Adapter: claude-rc".
- Never start `claude -p` or SDK runs for a successor; the script refuses any `claude` in the `command` harness.
- An `AUTO-WRAP (session-wrap)` line in context means: finish the current step, then run this skill now (WRAP.md "Triggers").
- Archive this session last: `get_session` (no id) gives its own id for `archive_session` (WRAP.md §5).
