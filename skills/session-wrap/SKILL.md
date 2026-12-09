---
name: session-wrap
description: Save a verified handoff for this session and give the user the prompt for their next chat (on-demand, the default), or run the automatic wrap if the user switched it on. Use when the user says "wrap up", "save context", "hand off", "/session-wrap", when the context is nearly full, or to recover a crashed chat from an export the user picks. Works in Claude Code, GitHub Copilot, Codex and any tool that reads SKILL.md.
---

# Session Wrap

The full procedure is `WRAP.md` in this skill's folder; this page is the short form.
The helper is `bin/session_wrap.py` in the same folder (Python 3.9+, standard library only). Below, `SW` means:

    python3 "<this skill's folder>/bin/session_wrap.py" --tool <tool>        (Windows: python or py -3)

`<tool>` is the tool you are running in: `claude`, `copilot`, `codex`, or another short name. Each tool keeps its own
handoffs, so the tools' saved histories are never combined; `SW check --dir` prints where this tool's handoffs live.

## Save (on-demand mode, the default)
1. `SW paths --project <project>` prints the handoff path. Write the handoff there from live reads, never from memory,
   with these sections: State (verified), In flight, NOT done / unproven, Next steps, Decisions / rules, How to resume
   (WRAP.md §1). Never write keys, passwords or other secrets into it.
2. Point the index at it: `SW retag --project <project> --file <file> --hook "<date time: one-line state>"`.
   Claude Code: pass the file name (the index keeps a file link). Copilot: pass the full path (the index keeps it as
   written).
3. Add a `## RESUME PROMPT` section with the prompt in a ``` fenced block (WRAP.md §3). Its last line names the chat
   to archive: `Previous chat: <tool> <session id, or title if the tool shows no id>`.
4. `SW verify --project <project>` must print `VERIFIED`. Show the user the prompt it prints and tell them: start a
   new top-level chat (not a subagent, branch or child of this one) and paste it.

In on-demand mode the wrap itself does not start or archive chats, turn on remote control, change permissions, or
write to any external service. Only the handoff files and the index change.

## Resume (in the new chat)
1. Make sure this chat is top-level. If you are running as a subagent, a forked branch or a child of another chat,
   stop and ask the user to start a new top-level chat with the prompt.
2. Read the handoff and re-check its state before working.
3. Then archive the previous chat named in the prompt, only if your tool has an archive action (for example the
   Claude desktop app or claude.ai: archive that session). If it has none, tell the user in one line to archive or
   close the old chat themselves. Never archive the chat you are in.

## Automatic mode (only when the user's config says `"mode": "auto"`)
Follow WRAP.md Triggers and §4-§5: the wrap starts a detached top-level successor in the configured permission mode,
checks it is live, then archives this session last. `SW successor` refuses in on-demand mode.

## Crash recovery
`SW recover --project <project> --export <the one chat export the user picked>` reads only that file, removes private
details, and saves a new draft marked UNVERIFIED. It never changes the current handoff or the index. If it prints
`UNSUPPORTED FORMAT`, tell the user which formats work. Review the draft with the user before copying anything into
the handoff.

## Startup check
`SW check` lists every current handoff pointer and warns about missing handoff files, duplicate pointers and
unfinished work (a heartbeat block left by a session that stopped without wrapping). `install.py --startup-check`
runs it at the start of each Claude Code and Copilot CLI session.
