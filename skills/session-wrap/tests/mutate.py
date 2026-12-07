#!/usr/bin/env python3
"""Small stdlib mutation run for bin/session_wrap.py: flip one operator or constant at a time in a temp copy and run the
unittest suite against it. A mutant that leaves every test green "survived". Usage: python3 tests/mutate.py
Prints one line per survivor and a final `MUTATION killed=K survived=S total=T`; exit 1 when any survived."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "bin", "session_wrap.py")
SWAPS = [(" == ", " != "), (" != ", " == "), (" > ", " >= "), (" >= ", " > "), (" < ", " <= "), ("not ", ""),
         (" and ", " or "), (" or ", " and "), ("True", "False"), ("False", "True"), ("return 0", "return 1"),
         ("return 3", "return 0"), ("+ 1", "- 1"), ("[0]", "[-1]")]


def string_spans(lines):
    """(row index -> [(start, end)]) of string-literal columns, so mutations never edit text inside a string."""
    spans = {}
    toks = tokenize.generate_tokens(iter(lines).__next__)
    for t in toks:
        if t.type == tokenize.STRING:
            (r1, c1), (r2, c2) = t.start, t.end
            for r in range(r1, r2 + 1):
                spans.setdefault(r - 1, []).append((c1 if r == r1 else 0, c2 if r == r2 else 10 ** 6))
    return spans


def mutants(lines):
    strings = string_spans(lines)
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith(("#", '"""', "import", "from", "def ", "class ")) or "sys.stderr.write" in line:
            continue
        for a, b in SWAPS:
            for m in re.finditer(re.escape(a), line):
                if any(lo <= m.start() < hi for lo, hi in strings.get(i, ())):
                    continue
                yield i, line[:m.start()] + b + line[m.end():], "%s -> %s" % (a.strip() or a, b.strip() or b)


def main():
    lines = open(SRC, encoding="utf-8").read().splitlines(keepends=True)
    killed = survived = 0
    work = tempfile.mkdtemp()
    try:
        shutil.copytree(os.path.join(ROOT, "tests"), os.path.join(work, "tests"))
        os.makedirs(os.path.join(work, "bin"))
        for i, new, what in mutants(lines):
            body = lines[:i] + [new] + lines[i + 1:]
            open(os.path.join(work, "bin", "session_wrap.py"), "w", encoding="utf-8").write("".join(body))
            try:
                r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-f"], cwd=work,
                                   capture_output=True, timeout=120)
                ok = r.returncode == 0
            except subprocess.TimeoutExpired:
                ok = False
            if ok:
                survived += 1
                print("SURVIVED line %d (%s): %s" % (i + 1, what, new.strip()))
            else:
                killed += 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("MUTATION killed=%d survived=%d total=%d" % (killed, survived, killed + survived))
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
