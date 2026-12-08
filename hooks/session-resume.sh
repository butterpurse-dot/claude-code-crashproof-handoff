#!/usr/bin/env bash
# session-resume.sh: SessionStart hook for the session-wrap skill (thin wrapper).
#
# The startup check lives in session_wrap.py (`check`) so it also runs on Windows
# without Bash. It prints (stdout becomes session context):
#   1. every MEMORY.md line tagged "READ FIRST FOR <PROJECT>" not marked superseded;
#   2. UNWRAPPED HEARTBEAT: handoffs still holding a heartbeat block (unfinished work);
#   3. warnings: two live pointers for one project, a pointer to a missing file;
#   4. for projects in <MEM>/session-wrap.conf: that project's rules and now files.
#
#   session-resume.sh [--dir | --json | --copilot-json]
#
# Needs python3 (or python). SESSION_WRAP_MEM overrides the memory dir;
# SESSION_WRAP_TOOL picks a tool's own memory dir. A missing helper exits 0, silent.
D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
S=""
for c in "$D/../skills/session-wrap/bin/session_wrap.py" \
         "$HOME/.agents/skills/session-wrap/bin/session_wrap.py" \
         "$HOME/.claude/skills/session-wrap/bin/session_wrap.py"; do
  [ -f "$c" ] && { S="$c"; break; }
done
[ -n "$S" ] || exit 0
PY="$(command -v python3 || command -v python)" || exit 0
exec "$PY" "$S" check "$@"
