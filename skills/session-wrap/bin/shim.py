#!/usr/bin/env python3
"""Installed as ~/.local/bin/session_wrap.py by install.py (Linux/macOS).

The rule-18 guard allows commands whose real path is under <tools-dir> or ~/.local/bin, so agents call the skill
through this file. Works both as `~/.local/bin/session_wrap.py <cmd>` and `python3 ~/.local/bin/session_wrap.py <cmd>`.
"""
import os
import runpy
import sys

CANDIDATES = [os.path.join(os.path.expanduser("~"), d, "skills", "session-wrap", "bin", "session_wrap.py")
              for d in (".agents", ".claude")]
TARGET = next((c for c in CANDIDATES if os.path.isfile(c)), CANDIDATES[-1])

if __name__ == "__main__":
    if not os.path.isfile(TARGET):
        sys.exit("session_wrap shim: %s not found (skill not installed on this machine)" % " or ".join(CANDIDATES))
    sys.argv[0] = TARGET
    runpy.run_path(TARGET, run_name="__main__")
