#!/usr/bin/env python3
"""Installed as ~/.local/bin/session_wrap.py by claude-parity-sync (WRAP_SETUP).

The rule-18 guard allows commands whose real path is under <tools-dir> or ~/.local/bin, so agents call the skill
through this file. Works both as `~/.local/bin/session_wrap.py <cmd>` and `python3 ~/.local/bin/session_wrap.py <cmd>`.
"""
import os
import runpy
import sys

TARGET = os.path.join(os.path.expanduser("~"), ".claude", "skills", "session-wrap", "bin", "session_wrap.py")

if __name__ == "__main__":
    if not os.path.isfile(TARGET):
        sys.exit("session_wrap shim: %s not found (skill not synced to this machine)" % TARGET)
    sys.argv[0] = TARGET
    runpy.run_path(TARGET, run_name="__main__")
