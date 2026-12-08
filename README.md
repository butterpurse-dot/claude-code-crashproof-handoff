# crashproof-handoff

**A session-wrap skill and session-start hook for AI coding agents, taken from a setup that runs several long-lived projects at once.** Built on Claude Code; also installs on Gemini CLI, Codex CLI, opencode, DeepSeek Harness, Kilo Code, and any agent that reads an `AGENTS.md`.

This is not a "summarise the chat into a file" skill. It is a closeout routine with a resume guarantee, built up over months of use across several projects, with the lessons that cost real sessions left in.

## Works with

The skill is one `SKILL.md`; the resume step is one bash script. Each agent gets the thinnest wrapper it supports.

| Agent | Install | Resume at session start | What was tested |
|---|---|---|---|
| Claude Code | plugin, or `install.sh` | hook | Live on 2.1: hook fired, skill listed |
| Gemini CLI | extension | hook | 0.67: extension validates and links, skill listed. Hook command covered by tests, not run in a live session |
| Codex CLI | `install.sh codex` | hook (you approve it once) | 0.158: skill discovered. Hook not run in a live session |
| opencode | `install.sh opencode` | instruction in `AGENTS.md` | Live on 2.2 with a DeepSeek model, using project-level files: it ran the resume script, read the pointers, and listed the skill |
| DeepSeek Harness (DSH) | `install.sh dsh` | instruction in `~/.dsh/AGENTS.md` | Live on 0.2.1, headless profile: ran the resume script, read the pointers, listed the skill |
| Kilo Code (VS Code and CLI) | `install.sh kilo` | instruction in `~/.config/kilo/AGENTS.md` | 7.8: skill listed. Instruction not run in a live session |
| GitHub Copilot Chat in VS Code | `install.sh generic` | instruction in `~/.copilot/instructions/*.instructions.md` | Paths confirmed in VS Code 1.145; not run live. Needs agent mode to run the script |
| Continue (VS Code) | `install.sh generic` | rule in `~/.continue/rules/` | Not tested |
| Anything else | `install.sh generic` | instruction in `AGENTS.md` | Not tested |

The Claude Code extension for VS Code uses the same install as Claude Code.

**Models.** Nothing here is tied to a model. It has been run on Claude models and on DeepSeek (through opencode and DeepSeek Harness). In Copilot Chat or Continue, a bring-your-own-key model such as DeepSeek gets the same skill and instructions as any other.

Where an agent has no session-start hook, the resume step is an instruction the model has to follow, which is weaker than a hook.

Each tool keeps its own handoffs when it passes `--tool <name>` to the helper (the skill tells it to): Claude Code in its memory dir, any other tool in `~/.session-wrap/<tool>/memory`, so two tools' saved histories are never combined. Without `--tool`, every agent shares Claude Code's memory dir when `~/.claude` exists.

## What is different

| | What it does | Why it matters |
|---|---|---|
| **Read-first pointer chain** | Each wrap writes a dated handoff and tags its line in `MEMORY.md` as `★READ FIRST FOR <PROJECT> (current)★`; the previous one is marked superseded and stays on disk. | You get one live pointer per project and a history of every earlier handoff. Nothing is overwritten. |
| **Project-agnostic resume hook** | At session start the hook prints every live pointer, for every project, from any directory. | Adding a project means tagging one line. No per-project hook, and it still works when `MEMORY.md` grows past the 200-line auto-load limit. |
| **Rules carry forward** | Owner rules and paid-for lessons go into a short per-project rules file the moment they are given. The hook loads that file in full for that project. | A handoff gets rewritten; a rule should not have to be repeated. "Anything the owner said twice must now be in the rules file" is checked at wrap. |
| **10,000-character budget** | Hook context is cut at about 10,000 characters, so a project with a rules file gets rules, short state and only its own pointer. | The rules arrive whole instead of being cut off behind a list of other projects. |
| **Heartbeat** | Mid-session, after each sub-task and before any risky step, Claude writes a small `LIVE STATE` block into the handoff. | A crash, a killed terminal or an exhausted budget costs one step, not the session. |
| **Crash detection** | A clean wrap deletes the heartbeat block. The hook lists any handoff that still has one as `UNWRAPPED HEARTBEAT`. | The next session knows the last one never finished, and where its last known state is. |
| **Reconciliation gate** | Before a wrap counts as done, Claude lists every decision, open item and owner correction from the conversation and quotes the line where each landed, or marks it dropped with a reason. | "I think it's covered" is how things get lost. |
| **State-store routing** | The skill routes by project: one project's database, another's, or memory-only. It never writes one project's tables from another project's session. | Includes the gotchas that were learned the hard way (below). |
| **Redaction** | Keys, tokens, passwords, balances and personal data are stripped before any save. The handoff says where a value lives, never the value. | Handoffs get pasted, synced and committed. |
| **Tagging checks** | The hook warns when a project has two live pointers or a pointer to a missing file. | Both mistakes silently break the resume guarantee. |

## What the next session sees

Normal start, from any directory:

```
RESUME POINTERS (read the matching handoff BEFORE working on that project; memory dir /home/you/.claude/projects/-home-you/memory/):
- [project_shop_handoff_20260302.md](project_shop_handoff_20260302.md) — ★READ FIRST FOR SHOP (current)★ 03-02: checkout fix deployed, refunds still blocked on the payment provider
- [project_blog_handoff_20260214.md](project_blog_handoff_20260214.md) — ★READ FIRST FOR BLOG (current)★ 02-14: migration done, images not yet moved
```

After a session that died (run `bash demo.sh` to see the whole sequence in a temp dir):

```
UNWRAPPED HEARTBEAT (a session ended without /session-wrap; read the LIVE STATE block in): project_shop_handoff_20260302.md
```

## Lessons kept in the skill

These are in `SKILL.md` because each one cost a session:

- A guardrail hook that blocks dangerous commands usually greps the whole command. If your handoff text or SQL contains a literal blocked pattern (a destructive git command, say), the save itself is blocked. Paraphrase it.
- A multi-row `INSERT … VALUES` is atomic: one bad row drops all of them. Insert per row.
- A `CHECK`-constrained status column accepts its listed values only. Verify the schema before writing; notes about a schema go stale.
- For anything live, the external system of record is the truth, not the handoff. A wrap never flips a live setting.
- Do not remove the hook as a "duplicate" of `MEMORY.md` auto-loading. It adds the read-before-working instruction and survives the 200-line limit.

## Install

Use one method per agent, or the resume step runs twice.

### Any OS, one skill for Claude Code, Copilot and Codex (recommended)

Needs Python 3.9+; no Bash, so it also runs on Windows. From a clone or the release ZIP:

```
python3 install.py                   # Windows: py -3 install.py
python3 install.py --startup-check   # optional: startup check hook for Claude Code and Copilot CLI
python3 install.py --uninstall       # remove (moved to a backup folder; handoffs untouched)
```

It installs the skill once in `~/.agents/skills/session-wrap` (read by Copilot CLI, Codex and other `.agents/skills` tools) and links `~/.claude/skills/session-wrap` to it for Claude Code (a copy where links are not allowed), then prints how many times each tool lists it. Re-running it upgrades: every replaced file is backed up first to `~/.session-wrap/backup/<time>/`, an old copy in `~/.copilot/skills` (which Copilot CLI would list a second time) is moved there too, and your other startup hooks are kept. `--dry-run` shows what would change. The release ZIP adds `QUICKSTART.txt` (setup, use, removal) and `REVISION` (the source commit); build it with `python3 tools/build_zip.py`.

Modes:
- **on-demand** (default): "wrap up" saves the handoff, checks it (`verify`), and prints a prompt for your next chat. It starts and archives nothing, changes no permissions and writes to no external service. In the new chat the agent checks it is top-level (not a subagent or child of the old chat), reads the handoff, then archives the old chat if the tool can, or tells you to close it.
- **auto**: set `"mode": "auto"` in `~/.config/session-wrap/config.json` for the automatic successor and archive described in `WRAP.md`. A config written before modes existed keeps working as before.

Crash recovery: `session_wrap.py --tool <tool> recover --project <name> --export <file>` reads only the export you pick (Claude Code `.jsonl` transcript or VS Code "Chat: Export Chat..." `.json`; other formats are refused), removes private details by pattern, and saves a new draft marked UNVERIFIED. It never replaces the current handoff.

### Claude Code

```
/plugin marketplace add butterpurse-dot/claude-code-crashproof-handoff
/plugin install crashproof-handoff@crashproof-handoff
```

The plugin registers the hook; there is no settings edit. The skill is then `/crashproof-handoff:session-wrap`.

### Gemini CLI

```bash
gemini extensions install https://github.com/butterpurse-dot/claude-code-crashproof-handoff
```

The extension carries the skill and the hook.

### Codex CLI, opencode, anything else

```bash
git clone https://github.com/butterpurse-dot/claude-code-crashproof-handoff.git
```

```bash
bash claude-code-crashproof-handoff/install.sh codex
```

Replace `codex` with `opencode`, `kilo`, `dsh`, `generic`, or `claude` (a hand install for Claude Code, for when you want to edit the skill).

The installer copies two files (backing up any it would overwrite), creates the memory dir, and prints the one thing left to add:

- **claude, codex:** a `SessionStart` hook entry for `settings.json` or `~/.codex/hooks.json`.
- **opencode, kilo, dsh, generic:** a few lines for your `AGENTS.md` (or Copilot instructions file, or Continue rule) that tell the agent to run the resume script at the start of each session.

It never edits a settings or instructions file for you. `codex` and `generic` put the skill in `~/.agents/skills`, the shared folder that Codex, opencode, Gemini CLI, DeepSeek Harness and VS Code Copilot Chat all read.

## Use

- **End of session:** say "wrap up", "save context" or "prepare handoff", or call the skill by name (`/session-wrap`; Claude plugin: `/crashproof-handoff:session-wrap`).
- **During the session:** the skill tells the agent when to write a heartbeat. Say "checkpoint" to force one.
- **Next session:** nothing. The hook, or the `AGENTS.md` instruction, prints the pointers. In on-demand mode, paste the prompt the wrap printed into a new top-level chat.

To make heartbeats start from the first message, add one line to your `CLAUDE.md`, `GEMINI.md` or `AGENTS.md`:

```
After each completed sub-task and before any risky step, write a heartbeat as described in the session-wrap skill.
```

## Make it yours

The skill is meant to be edited. Three places:

1. **§2 routes.** (Hand install only: a plugin update overwrites its copy of the skill, so install by hand if you plan to edit it.) Add a route per project you own that keeps state in a database (automatic mode only): where it lives, how to connect, and its gotchas. `examples/state-store.sql` has working tables for the Postgres route.
2. **Rules files.** Copy `examples/session-wrap.conf` into the memory dir and list the projects whose rules must always load.
3. **Resume prompt.** Put your own standing instructions in the last line of the template.

## How it is laid out

- Memory dir: `~/.claude/projects/<your-home-as-a-slug>/memory/` for Claude Code, `~/.session-wrap/<tool>/memory/` for another tool, `~/.session-wrap/memory/` with no tool and no `~/.claude`. Print it with `python3 <skill>/bin/session_wrap.py --tool <tool> check --dir`; override with `SESSION_WRAP_MEM` or `memory_dir` in the config.
- `MEMORY.md` there is the index. `project_<proj>_handoff_<YYYYMMDD>.md` are the handoffs. `<proj>_rules.md` and `<proj>_now.md` are the always-loaded files.
- One memory dir for all projects is deliberate: the pointers reach you whichever directory you start in.
- The startup check is `session_wrap.py check` (Python standard library; git only to match a worktree). `hooks/session-resume.sh` is a thin Bash wrapper around it for the plugin and older installs. No network.

## Limits

- **Heartbeats and the gate depend on the model following the skill.** The hook is plain code with tests; the skill is instructions.
- **Redaction is an instruction for handoffs and a pattern scanner for crash recovery.** Patterns miss things; check a handoff or draft before you paste it anywhere public.
- **Tested:** `python3 -m pytest skills/session-wrap/tests tests/test_portable.py` (clean install, upgrade, single listing per tool, save and resume, crash recovery, ZIP; fake data, a temp home, no Bash on the PATH), the hook wrapper (`bash tests/test.sh`), the installer for all six targets, the example tables with the skill's `INSERT`s on PostgreSQL 16, and each agent as listed under "Works with".
- **Written for Claude Code first.** A few lines in the skill describe Claude behaviour (`MEMORY.md` auto-loading and its 200-line limit). They are harmless elsewhere.
- **Weaker models follow the heartbeat and the gate less reliably.** Not measured.
- **Windows:** `install.py` and the helper use no Bash and no fixed user paths, but have not been run on a real Windows machine. VS Code's own Copilot agent reads `~/.copilot/skills`; whether it also reads `~/.agents/skills` is not confirmed. VS Code's older Local agent harness reads `~/.claude/skills` and `~/.agents/skills` as well and shows a same-name skill from each folder, so it will likely list session-wrap twice (not run live).
- **Mileage:** the pointer chain, hook, rules files and state-store routing have months of use. The heartbeat, crash detection, reconciliation gate, redaction rule, tagging checks, plugin packaging and the non-Claude installs are new.

## Files

```
skills/session-wrap/SKILL.md     the skill (every tool)
skills/session-wrap/WRAP.md      the full procedure
skills/session-wrap/bin/         session_wrap.py: paths, retag, verify, check, recover, successor, ...
install.py                       install, upgrade, uninstall on any OS (recommended)
QUICKSTART.txt                   setup, use and removal, shipped in the ZIP
tools/build_zip.py               builds the release ZIP from the committed tree
tests/test_portable.py           install/upgrade/listing/save/resume/recovery/ZIP tests
hooks/session-resume.sh          SessionStart hook (thin wrapper around session_wrap.py check)
hooks/hooks.json                 registers the hook for the Claude plugin and the Gemini extension
.claude-plugin/                  Claude Code plugin and marketplace manifests
gemini-extension.json            Gemini CLI extension manifest
examples/session-wrap.conf       force-load config for rules files
examples/state-store.sql         example Postgres state store
install.sh                       older Bash installer for claude, codex, opencode, kilo, dsh or generic
tests/test.sh                    hook tests
demo.sh                          prints what the hook shows after a clean wrap and after a killed session
```

## License

MIT
