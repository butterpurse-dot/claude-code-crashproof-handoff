# session-wrap

Model-neutral end-of-session closeout: handoff memory, index tag, project state sync, resume prompt, and an optional
successor session in a user-chosen permission mode.

- Procedure for any agent: `WRAP.md`.
- Claude Code entry point: `SKILL.md` (a thin wrapper over WRAP.md).
- Deterministic helper: `python3 bin/session_wrap.py {paths,config,retag,successor,audit,pointers,autowrap-check,salvage}` (Python 3.9+, stdlib only). Agents call it as ~/.local/bin/session_wrap.py <cmd> (shim bin/shim.py, installed by claude-parity-sync; the rule-18 guard allows that form).
- User config: `~/.config/session-wrap/config.json` (successor `enabled`, `permission_mode`, `harness`, `max_gen`,
  per-project overrides). Example: `config.example.json`.
- Tests: `python3 -m unittest discover -s tests -v`.

Deployed on the fleet from host-a `~/.claude/skills/session-wrap` (this repo's working tree) by
`<tools-dir>/claude-parity-sync.sh` to every machine.

- Resume hook source: `hooks/session-resume.sh` (install to `~/.claude/hooks/` on host-a; parity sync spreads it).
- Auto trigger: settings.json PostToolUse + UserPromptSubmit hook `~/.local/bin/session_wrap.py autowrap-check`.
- Merged 2026-12-05 with the crashproof-handoff plugin (public repo <github-user>/claude-code-crashproof-handoff):
  this repo is the one source; the plugin is disabled on the fleet so only one `session-wrap` skill is listed.
