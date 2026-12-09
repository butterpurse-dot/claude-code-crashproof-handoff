# Session Wrap (model-neutral procedure)

Any agent (Claude, Codex, Gemini, opencode, DeepSeek, GLM, a free model) can follow this file. The deterministic steps
are one script, called `SW` below: `python3 "<this skill's folder>/bin/session_wrap.py" --tool <tool> <cmd>` (Windows:
`python` or `py -3`; Linux/macOS installs also get the shim `~/.local/bin/session_wrap.py`). `<tool>` is the tool you
run in (`claude`, `copilot`, `codex`, ...): each tool keeps its own handoffs, so their saved histories never mix. Content (handoff text, resume prompt) is written by the agent; paths, index tagging,
the successor on/off switch and the successor's permissions come from the script and the user's config.

Use at session end, at high context (~70%+), or when asked to "save context", "prepare handoff", "wrap up", "save the
session". §0 runs mid-session. §1 is universal; §2 routes by project (state tables are per-project: never write one
project's tables for another).

**Redact before ANY save** (heartbeat, handoff memory, `desk_rules.md`/`desk_now.md`, DB rows, resume prompt): strip API keys, tokens, passwords, private keys, wallet addresses, account balances, live position sizes, anything identifying live trading accounts. Write `<REDACTED — see vault>` or paraphrase ("live balance verified, not recorded here"). Naming WHERE the real value lives is fine; the value is not.

## Modes (owner 2026-12-08)
- **on-demand** (default): save the handoff (§0-§1, §3), run `SW verify --project <proj>`, show the user the resume
  prompt it prints and tell them to start a new top-level chat with it. Nothing else: the wrap does not start or
  archive chats, turn on remote control, change permissions, or write to an external service (§2 is skipped, §4-§5
  do not run; `SW successor` answers `SUCCESSOR OFF: on-demand mode`). Handoffs keep each tool's own file references:
  Claude Code file links (pass `--file <name>` to retag), Copilot full paths (pass `--file <full path>`).
- **auto**: the user sets `"mode": "auto"` in the config. Then Triggers, §2 and §4-§5 below apply. A config written
  before modes existed that sets `successor`, `auto_wrap` or `projects` counts as auto, so an upgrade changes nothing.

## Resume in the new chat (owner 2026-12-08: the old session is archived after the new one starts from the handoff, and the new one is not a child)
1. Check this chat is top-level: not a subagent, a forked branch, or a child session of the old chat (Claude desktop
   / Remote Control: `get_session` shows no parent, or `detached`). If it is a child, stop and tell the user.
2. Read the handoff, re-check its state (§1 rules: live reads only).
3. Archive the chat named on the prompt's `Previous chat:` line, if the tool can (Claude desktop / claude.ai:
   archive that session). Claude Code CLI-only sessions and Copilot have no archive action we could verify: tell
   the user in one line to archive or close the old chat. Never archive the chat you are in.

## Crash recovery (one selected export)
`SW recover --project <proj> --export <file the user picked>` reads only that file (Claude Code transcript `.jsonl`
or VS Code "Chat: Export Chat..." `.json`; anything else prints `UNSUPPORTED FORMAT` and writes nothing), removes
private details by pattern (keys, tokens, passwords, emails, home paths, IP addresses, user and host name), and saves
a new `project_<proj>_recovered_<time>.md` marked UNVERIFIED. It never changes the current handoff or the index.
Review it with the user; copy only what you verified into the handoff, then retag.

## User config (successor on/off and permissions)

`~/.config/session-wrap/config.json` (or `$SESSION_WRAP_CONFIG`). Every key is optional; per-project overrides win.
```json
{
  "mode": "auto",
  "successor": {"enabled": true, "harness": "claude-rc", "permission_mode": "bypassPermissions", "max_gen": 5},
  "projects": {"pma": {"successor": {"enabled": false}}}
}
```
- `enabled`: false turns off starting a new session (globally, or for one project).
- `permission_mode`: any mode the harness supports (Claude: `default`, `acceptEdits`, `plan`, `auto`, `bypassPermissions`).
  Passed through untouched. Built-in default when unset: `default`.
- `harness`: `claude-rc` (Claude Remote Control), `command` (any non-Claude CLI: set `"command": ["codex", "exec", "{prompt}"]`;
  placeholders `{prompt} {mode} {project} {title} {gen}`; a `claude` or `hermes` anywhere in it is refused), or `none`
  (save the resume prompt only).
- `max_gen`: chain cap (default 5). `memory_dir`: where handoffs live (default `~/.claude/projects/<home-slug>/memory`).
- `auto_wrap`: `{enabled, pct, window_tokens, gate_cmd, project_cmd}` for the AUTO-WRAP hook (see Triggers; `project_cmd` names the project from `{cwd}`, else the git top-level folder name); per-project override as for `successor`.
- `mode`: `on-demand` (default) or `auto` (see Modes).
- Unknown keys are an error (a typo never silently leaves the successor on). Project keys match case-insensitively.
- Check what applies: `SW config --project <proj>`.

## Triggers: when a wrap runs (owner 2026-12-05: "session wrap now needs to start running autonomously and smartly while ensuring no details are lost")
A wrap never waits for the owner to ask. It runs on the first of these:
1. **AUTO-WRAP line.** The hook `SW autowrap-check` (PostToolUse and UserPromptSubmit) injects one line
   `AUTO-WRAP (session-wrap): <reason> ...` when this session's context reaches `auto_wrap.pct` of
   `auto_wrap.window_tokens`, or when `auto_wrap.gate_cmd` (the budget gate) exits 75. It fires once per session.
   On that line: finish the current step only, start no new work, and run this whole procedure, §1 to §5.
2. The owner or a lead says "wrap", "hand off", "save the session" or "stop for budget".
3. The session's own work is done (no Next step it can act on).
**Budget stop** (gate exit 75): wrap fully (§1-§3, §5) but start no successor now: it would be blocked too.
Write `SUCCESSOR DEFERRED: budget gate` under `## In flight`; the next session that starts resumes from the pointer.
**A session that is already dead or will not wrap** (killed, SIGTERM for burn, crashed, no answer to "wrap now" within
10 min): the lead that finds it runs `SW salvage --project <proj> --transcript <its .jsonl> --repo <its repo>`
(model-free: git facts, last summary, last prompts and answers, redacted, saved as a new UNVERIFIED draft that never
replaces the current handoff), then reads the draft, copies what it can verify into the handoff, retags it, and does
§3-§4 for it (resume prompt, successor) and archives the dead session (§5). Never
rebuild a handoff by hand from memory, and never leave the resume prompt in a loose file (12-05: a successor got
no prompt because it sat untracked in the repo and was never delivered).

## 0. Heartbeat checkpoint — MID-SESSION (handoff memory ONLY)
After each completed sub-task, and BEFORE any long/risky step (big refactor, deploy, DB migration), refresh ONLY the project's current §1 handoff file (create it if none): a `## LIVE STATE (heartbeat)` block — what just finished, what is in flight, the next step. Replace the previous block, never append; target <15 lines written.
- Do NOT re-tag `MEMORY.md`, touch any database, or emit the resume prompt — those stay end-of-session (§1 tag, §2, §3). At wrap, fold the block into verified state and delete it.
- A crash at any point now costs at most one step of memory. The startup check (`SW check`) lists every handoff still holding the block as `UNWRAPPED HEARTBEAT` at next start, so an untagged first-heartbeat file is still found.

## 1. Handoff memory — ALWAYS (any project)
Get the path: `SW paths --project <proj>` (JSON: `memory_dir`, `memory_index`, `handoff`). Write/update the `handoff` file: verified state (key SHAs, what landed, OPEN decisions, ordered next-work, mandates). Then tag it in the index: `SW retag --project <proj> --tag "<LABEL>" --file <handoff file name> --hook "<date time node: one-line state>"`. LABEL is the exact text the project's current line already uses after `READ FIRST FOR` (e.g. `TRADINGAGENTS`, `MEMORYBRAIN / INFINITE-FOUNDATION`); omit `--tag` only when it equals the project name. The command deletes every older `(current)` line with that label (superseded handoffs are not indexed, by index policy) and writes the new one in its place, so exactly one is current. `removed 0` on a project that already had a current line means the label is wrong: fix it and rerun.
- The startup check `SW check` (SessionStart hook via `install.py --startup-check`) is PROJECT-AGNOSTIC: it injects EVERY line matching `READ FIRST FOR <ANY-PROJECT> (current)` at session start → tagging the line IS the resume guarantee for ANY project (no per-project hook needed). Keep it: it adds the "read the handoff BEFORE working" instruction and survives MEMORY.md growing past the 200-line load limit. (Briefly removed 2026-09-19 as a "duplicate", restored at user's request.) A harness without that hook reads `memory_index` itself at start.

**Required sections (owner 2026-11-15: "detailed and written meticulously").** Every current handoff has these headings, filled from live reads, never from memory:
1. `## State (verified)`: repo path(s), branch, HEAD SHA, what landed/deployed, each with the command or file that proved it.
2. `## In flight`: every running job, branch, worktree, timer or agent: where it runs, its id or pid, how to check it, what "done" looks like.
3. `## NOT done / unproven`: everything open, failing (exact error text) or claimed but unverified. Never omit this, even when it is empty.
4. `## Next steps`: ordered, each one concrete enough to start without asking.
5. `## Decisions / rules`: owner decisions and new rules from this session, with dates (also copy rules into the project's rules file).
6. `## How to resume`: exact paths, commands and files to read first.
Include the date and time, the node, and ids (SHAs, story ids). Check with `SW audit` (runs `handoff-audit`: it lists every handoff on the machine that misses a section, lacks ids, or is older than the project's last session); fix every FAIL for your project before you end.

**Rules carry forward.** Any new owner rule, standing guidance, working command or paid-for lesson goes into that project's always-loaded rules file the moment it is given, not only into a handoff. Trading desk: `desk_rules.md` in `memory_dir`, force-loaded by the startup check (`session-wrap.conf`). Keep it short; replace rather than append. Check at wrap: anything the owner had to repeat this session must now be in it. Also rewrite `desk_now.md` (current state and next steps, kept short: hook context is cut at about 10,000 characters).

## 2. Project state-store sync (automatic mode only: it writes to a database)
In on-demand mode skip this section. In auto mode, detect the project from cwd and the work this session; if the
project keeps its handoffs in a database too (example schema: `examples/state-store.sql`), write the resume prompt
and new decisions there, one INSERT per row, credentials from the client's own password file, never inline. State
tables are per project: never write one project's tables for another. A project with no store is memory-only: the
§1 handoff is the record.

## 3. Write the RESUME PROMPT (the input for the successor session in §4)
After saving, write a fenced resume prompt for the next session and save it to a file (e.g. next to the handoff as `<handoff>.resume.txt`); §4 hands that file to the successor. Also output it in chat as a record. The SessionStart hook already injects the handoff pointer, so this prompt adds only: reload-checks + the OPEN decision(s). Template:
```
Resume <project>. Read memory <handoff-file> first, then skill /<project-map-skill>.
Verified state: <1-line: key SHA + what's live + the gated/blocked thing>.
First: 1) /context — <any reload-check, e.g. measure newly-loaded plugin cost>; 2) <confirm-loaded check>.
Then my decision on <OPEN FORK>: [PICK ONE] (a) <rec> (b) … (c) …
Verify before claiming anything is done.
Previous chat: <tool> <session id, or its title if the tool shows no id>
```
The `Previous chat:` line is required: `SW verify` fails without it. Keep it SHORT — pointers + decisions, not a state dump (state lives in the handoff memory + DB; don't duplicate → context pollution). Also paste this prompt into the handoff memory under a `## RESUME PROMPT` heading so it's queryable, not lost in chat.

## 4. Successor session (automatic mode only; on-demand stops after §3 and `SW verify`) (owner 2026-11-15 16:06: "sessionwrap on getting triggered should open a no permissions remote enabled session. I don't want to type into a new session"; 2026-11-16: the user chooses the permissions and can turn this off)
By default every wrap ends by starting the next session itself, already given the §3 prompt, in the permission mode from the user config. The owner never opens or types into it. Do it with tools, never by asking the owner.

1. **Should a successor exist?**
   - Spawn when the handoff has `## Next steps` that this project can act on without the owner.
   - Do NOT spawn when the only open items are owner-only (money, logins) or other owners' rows. Then report, list the blockers, and stop.
   - Chain guard: if this session is itself a successor (its first prompt says `SUCCESSOR GEN n`) and it changed nothing (no commit, deploy or file write besides the handoff), do not spawn. A chain that does no work stops.
   - The harness's own lineage limit also applies (Claude: `get_session` (no id) → `lineage.depth`/`limit`; if depth ≥ limit − 1, do not spawn; say so).
2. **Ask the script:** `SW successor --project <proj> --prompt-file <resume file> --gen <n+1> --parent <this session id> --task "<first next step, plain words, <= 50 chars>"`.
   The title it prints (owner 2026-11-21: "proper traceable naming easy to read and understand") reads e.g. `shop: host-a reboot proof (successor GEN 2, 11-21 00:50)`: project, what it works on, GEN, when. Use it unchanged.
   - `SUCCESSOR OFF: ...` (switched off in config, past `max_gen`, or harness `none`): do not spawn. Record the line in the handoff and stop.
   - harness `command`: the script starts it detached and prints `pid` and `log` (the same GEN is not started twice within an hour). Verify the log shows the agent started.
   - harness `claude-rc`: the script prints JSON (`permission_mode`, `title`, `tags`, `prompt`, `spawn_request`). Follow **Adapter: claude-rc** below with exactly those values.
3. **Record:** successor id (or pid), node, mode and GEN go under `## In flight` in the handoff, and into the final chat line.
4. **The prompt is delivered, not filed.** The successor's first message IS the §3 resume prompt (plus the script's chain
   lines). A successor that starts without it, or a prompt left only in a file, is a failed wrap (§4 verify checks it).
- Never route around a refusal (classifier denial, lineage limit, an owner "no", `REFUSED:` from the script). A failed spawn is reported, not worked around.

### Adapter: claude-rc (Claude Code Remote Control; needs the session tools `list_sessions`, `get_session`, `create_session`, `send_message`, `list_events`)
**Why it works this way (proved 2026-11-15 16:12, do not re-learn):**
- `create_session` cannot give a child a mode above its parent ("permission_mode bypassPermissions exceeds parent session's auto").
- A bridge started WITHOUT `--settings` forces its sessions into `auto`, whatever its `--permission-mode`. So every existing remote-control lineage is `auto`.
- A bridge started WITH `--settings /etc/claude-rc/bypass-settings.json` (root-owned, 444) creates a root session in bypassPermissions.
- Each node therefore runs one spawner bridge, `rc-successor.service` (user unit, `~/successor`, name `<host>-successor`, MemoryMax 4G). Its root session `<host>-successor` is bypass and creates successors in any mode up to bypassPermissions. Installed on host-a and host-b; host-e, host-c and host-d do not have one yet.

Steps (in order):
1. **Idempotent.** `list_sessions mine` (limit 30): if a non-archived session with the script's `title` was created in the last 60 min, it exists already. Verify it (step 5) and stop.
2. **Pick the node** by headroom: `<tools-dir>/fleet-run --status`. Use the node with the larger `avail`; prefer host-b when host-a free < 1 GB. The successor works in the project's directory on that node. If the project lives on one node only, use that node.
3. **Find the spawner root** (needed only when `permission_mode` is above this session's own mode):
   - `list_sessions mine`: title `<node>-successor`, origin `claude_code_cli`, not archived. `get_session` must show `permission_mode bypassPermissions` and `connection_status connected`.
   - If it is missing or disconnected: `ssh <node> systemctl --user restart rc-successor.service` (or locally), wait 30 s, list again.
   - Several roots: use the newest connected one; archive the older ones.
4. **Create the successor (via the spawner root, so it never hangs off this session, which §5 archives):**
   - If the spawner root is live (step 3), `send_message` it exactly the script's `spawn_request`, `<ENV>` replaced by
     the environment id below. Its reply is the new session id.
   - Environment id = the project's bridge env on the chosen node: this session's own `environment_id` when it runs in
     the project's folder; else from `list_environments` (name `<node>:<dir>:<hex>`, newest); else the spawner's env.
     The prompt is pasted as text (never `@path`).
   - Only if no spawner root can be brought up: `create_session` directly with the script's `permission_mode`, `title`,
     `tags`, `prompt` and that environment id (refused when the mode is above this session's). It is unproven whether a
     direct child survives its parent's archive, so then keep this session open and say so (§5).
5. **Verify live within 3 min.** Do not claim "spawned" without these:
   - `list_sessions mine` shows the title.
   - `get_session <id>`: `permission_mode` = the configured mode, `connection_status` connected, status_bucket not `failed`.
   - `list_events <id>` kinds [assistant] has at least 1 event, and kinds [user] limit 5 shows the resume prompt as its first user message.
   - On failure: retry once via the other node's spawner. On second failure: record `SUCCESSOR FAILED: <exact error>` in the handoff and tell the owner in one line.

### Adapter: claude-desktop (Claude desktop app session; owner 2026-11-16, 2026-11-21)
Owner 2026-11-21 00:44: "new session that would start after session wrap must not be a child thread, but a new code thread with bypass permissions and remote control turned on".
Owner 2026-11-21 11:34: no detail lost; threads consolidated in their topic group; the wrapped chat goes to archive; the new chat starts with "zero permissions" and Remote Control on; never a cloud session. "Zero permissions" means bypassPermissions: it comes from the config's permission_mode, never chosen by the agent.
Use it when this session has the desktop tools `start_session`, `detach_session`, `set_session_permission_mode`, `set_remote_control` and `get_session`. Prefer it over claude-rc when both exist.
Run the wrap in a turn the owner's (or the starting session's) own message started (lesson 2026-11-21, fleet-sessions GEN 1): in a turn an automated event started, `start_session` refuses with "Start sessions only on the user's own words". If the wrap falls due in such a turn, finish the handoff (§1-§3) there and start the successor in the next turn a message starts; step 6 covers the case where none comes.
1. `start_session` with `initiation` "user_asked" (the wrap itself is the user's request), `context` "fresh", the script's `title`, `prompt` = the resume prompt text, `background` = 2-3 lines of goal and constraints. **The project's own folder** (owner 2026-11-21: "same folder as earlier", "lives in the right folders"): the folder where the handoff's project lives on this node (its repo or lead worktree; fleet tools: the home folder). That is normally this session's folder (`get_session self` -> `cwd`, `use_worktree` false); if this session sits in another project's folder, pass that project's folder as `cwd` instead and say so. Never a new worktree. `permission_mode`: the script's mode if it is not above this session's own (`get_session self`); otherwise this session's own mode (start_session refuses a higher one; step 3 raises it). Never pass target "cloud" (owner 2026-11-21 11:34: a cloud session cannot drive fleet machines without approval cards); the successor runs locally on this node.
2. **Never leave it as a child thread.** Call `detach_session` on the new id at once, before anything else. A child is archived with its parent.
3. If its mode is below the script's: `set_session_permission_mode` <id> to the script's mode (bypassPermissions by default).
4. set_remote_control <id> enabled true. File it in the sidebar section of its project (list_sections, then move_sessions with that section_id; create the section named after the project if none exists). In the same move_sessions call file this wrapped thread and every non-archived session linked to it (list_sessions linked true) into that section, so the topic's threads stay together. move_sessions refuses scheduled-task runs ("they show under their task"); that is not a failure.
5. Verify with `get_session <id>`: `permissionMode` = the script's mode, `remoteControlState` on, `parentSessionId` absent or `detached` true, `cwd` = this session's `cwd`, `title` = the script's title, and the session has run its first turn. Quote these in the final line.
6. If `start_session` says this turn cannot start a session because it is a Remote Control turn, use **Adapter: claude-rc** (the spawner root creates top-level sessions). If it refuses because an automated event started this turn (a background-task notification, a side-session or CI event, a scheduled wake), do not use claude-rc or any other spawner: that routes around the app's refusal. Propose the successor instead: `start_session` with `initiation` "own_initiative", the same title and prompt (one click by the owner starts it); write the card's task_id into the handoff's Successor line and keep this thread open (§5, successor not live). A classifier or owner refusal is reported, never routed around.
7. Follow-ups found during the wrap go into the handoff's Next steps or a fleet job, not into own_initiative session cards: the owner reads a card as an approval request (owner 2026-11-21).

## 5. Close this thread (owner 2026-11-16 16:18: "The main thread needs to get archived if that is the right thing to do")
After §4 is verified, archive this session when ALL of these hold: the successor is live and detached (or no successor is needed), the handoff names every open item, and this session has no job still running that only it watches (background shells, waits, subagents). Remove its watchdog entries first. Then archive as the last action, after the final chat line: desktop `archive_session` "self"; claude-rc / Remote
Control `get_session` with no id (its `ccr.id`, e.g. `session_01...`) then `archive_session` with that id. A session that
never archives (the wrapped one left running) is a gap: the next wrap or the lead that finds it archives it.
Owner 2026-11-21 11:34: "the wrapped chat goes to archive" - archiving is the default end of every wrap; the conditions in this section (including the next line) are the only reasons to keep it open.
Do not archive while the owner is mid-conversation in this thread, or when the successor failed: then say in one line why it stays open.

## Completion (verify, quote results)
- **Reconciliation gate — run FIRST, mandatory.** Scan the whole conversation (not just memory) and list every decision, open item, owner correction and mandate from this session. For EACH, quote it + where it landed (handoff-memory line, rules-file line, or DB row) or mark `DROPPED: <one-line reason>`. "I think it's covered" is not allowed — point to the line or mark it dropped. Anything unaccounted → write it now (refresh §3 if an OPEN decision changed), then re-list.
- §1: `SW retag` printed `RETAGGED` (with `removed 1` or more unless the project is new); `SW audit` has no FAIL for this project.
- §2: for a DB project, `SELECT max(created_at) FROM session_handoff;` ≈ now + the row counts you wrote. For memory-only, say so.
- §3: the resume prompt is emitted AND saved into the handoff memory; `SW verify --project <proj>` printed VERIFIED.
- §4: successor id (or pid) + the configured permission mode + live proof (claude-rc: connected + ≥1 assistant event quoted from `get_session`/`list_events`), or the documented reason no successor was started (`SUCCESSOR OFF` line, owner-only items, chain guard, lineage cap, SUCCESSOR FAILED). The successor is top-level (detached), not a child of this thread.
- §5: this thread archived as the last action, or the one-line reason it stays open.
