#!/usr/bin/env python3
"""Build the release ZIP from the committed tree.

    python tools/build_zip.py [--out dist] [--deny-file words.txt] [--allow-dirty]

Ships only files git tracks (so no local settings, credentials or chat history can slip in), plus REVISION (the
source commit). Refuses when the tree has uncommitted changes (REVISION must be the real source), when a tracked
file has a name that holds settings or secrets, or when any shipped text matches a key/token pattern, a real-looking
home path, or a word from --deny-file (your own host names, user names, emails: kept outside the repo).
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BAD_NAMES = {"settings.json", "settings.local.json", ".env", "MEMORY.md", "credentials.json", "hosts.yml"}
BAD_EXT = (".jsonl", ".pem", ".key", ".p12", ".sqlite", ".db", ".pyc")
FAKE = re.compile(r"fake|example|<[^>]*>", re.I)
SCANS = (
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----\s*\n\s*[A-Za-z0-9+/]{40}")),
    ("api key", re.compile(r"\b(?:sk|rk)-[A-Za-z0-9_-]{20,}|\bAKIA[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_-]{35}")),
    ("token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[abprs]-[A-Za-z0-9-]{10,})")),
    ("home path", re.compile(r"(?:/home/|/Users/|[A-Za-z]:\\\\?Users\\\\?)([A-Za-z0-9._-]+)")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    # LAN (RFC 1918) and carrier-grade / tailnet (100.64/10) addresses; documentation ranges pass
    ("private ip", re.compile(r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])|"
                              r"100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}(?![\d.]*\d)")),
)
OK_HOMES = {"x", "y", "you", "me", "user", "alice", "bob", "name", "runner"}
OK_EMAIL = re.compile(r"@(example\.(com|org)|users\.noreply\.github\.com)$|^noreply@", re.I)


def git(*args):
    return subprocess.run(["git", "-C", ROOT] + list(args), capture_output=True, text=True, check=True).stdout


def problems_in(rel, text, deny):
    found = []
    for label, pattern in SCANS:
        for match in pattern.finditer(text):
            hit = match.group(0)
            if FAKE.search(hit):
                continue
            if label == "home path" and match.group(1).lower() in OK_HOMES:
                continue
            if label == "email" and OK_EMAIL.search(hit):
                continue
            found.append("%s: %s %r" % (rel, label, hit[:40]))
    low = text.lower()
    found += ["%s: deny-list word %r" % (rel, w) for w in deny if w.lower() in low]
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    ap.add_argument("--deny-file", help="file with one private word per line (host names, user names, emails)")
    ap.add_argument("--allow-dirty", action="store_true", help="for tests: build from uncommitted changes")
    args = ap.parse_args(argv)

    sha = git("rev-parse", "HEAD").strip()
    dirty = bool(git("status", "--porcelain").strip())
    if dirty and not args.allow_dirty:
        sys.exit("build_zip: uncommitted changes; commit first so REVISION names the real source")
    deny = []
    if args.deny_file:
        with open(args.deny_file, encoding="utf-8") as handle:
            deny = [w.strip() for w in handle if w.strip() and not w.startswith("#")]
    with open(os.path.join(ROOT, ".claude-plugin", "plugin.json"), encoding="utf-8") as handle:
        meta = json.load(handle)
    files = [f for f in git("ls-files", "-z").split("\0") if f and os.path.isfile(os.path.join(ROOT, f))]

    problems = []
    for rel in files:
        base = os.path.basename(rel)
        if base in BAD_NAMES or base.endswith(BAD_EXT):
            problems.append("%s: file type never shipped" % rel)
            continue
        with open(os.path.join(ROOT, rel), "rb") as handle:
            text = handle.read().decode("utf-8", errors="replace")
        problems += problems_in(rel, text, deny)
    if problems:
        sys.exit("build_zip: refused, private data found:\n  " + "\n  ".join(problems))

    top = "session-wrap-%s" % meta["version"]
    revision = "source: %s\nrevision: %s%s\nbuilt: %s\n" % (
        meta.get("repository", ""), sha, " plus uncommitted changes (test build)" if dirty else "",
        datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    os.makedirs(args.out, exist_ok=True)
    out = os.path.join(args.out, "%s-%s.zip" % (top, sha[:7]))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in sorted(files):
            info = zipfile.ZipInfo.from_file(os.path.join(ROOT, rel), "%s/%s" % (top, rel))
            info.compress_type = zipfile.ZIP_DEFLATED
            with open(os.path.join(ROOT, rel), "rb") as handle:
                zf.writestr(info, handle.read())
        zf.writestr("%s/REVISION" % top, revision)
    with open(out, "rb") as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    print("ZIP %s\nsha256 %s\nfiles %d (+REVISION)\nrevision %s%s" % (out, digest, len(files), sha,
                                                                    " (dirty)" if dirty else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
