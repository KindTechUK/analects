"""Nothing private or personal in what is about to be published (D65).

    uv run python scripts/release_check.py [--root DIR]

Scans every file git tracks (or every file under --root) for:
- the `private_terms:` in the local analects.yaml (`$ANALECTS_CONFIG`, else ~/.analects/analects.yaml, else an old ~/.kg/kg.yaml),
  where a person lists the words that mark their private work and their own names;
- an email address that is not a placeholder (`*.invalid`, `example.*`, GitHub's
  noreply) outside the captured public sources;
- a home directory path, a private key, or a token's shape;
- a graph, a backup of one, or a `.env` file.

Exits non-zero, naming each hit, if anything is found. CI runs it without a
analects.yaml, so there it checks the general rules only.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
#: Captured public pages keep their own words, emails included (a developer's
#: consultation address is part of the page).
CAPTURED = ("tests/golden/sources/",)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PLACEHOLDER = re.compile(r"@(?:[\w.-]+\.)?(?:invalid|example\.(?:com|org|net)|example)\b|"
                         r"noreply\.github\.com|@users\.noreply|@anthropic\.com", re.I)
PATTERNS = {
    "a home directory path": re.compile(r"/Users/[A-Za-z]|/home/[a-z][a-z0-9_-]+/"),
    "a private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "a GitHub token": re.compile(r"\b(?:ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{20,}"),
    "an API key": re.compile(r"\bsk-(?:ant|proj)-[A-Za-z0-9_-]{20,}"),
}
FORBIDDEN_FILES = re.compile(r"(^|/)(graph\.db(\.bak-[\w-]+)?|\.env)$")


def private_terms() -> list[str]:
    from analects.env import config_file
    path = config_file()
    if not path.exists():
        return []
    import yaml
    doc = yaml.safe_load(path.read_text()) or {}
    return [str(t) for t in doc.get("private_terms") or [] if str(t).strip()]


def files(root: Path) -> list[Path]:
    try:
        out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True,
                             check=True).stdout.split("\n")
        return [root / f for f in out if f]
    except (subprocess.CalledProcessError, FileNotFoundError):
        return [p for p in root.rglob("*") if p.is_file() and ".git" not in p.parts]


def check(root: Path, terms: list[str]) -> list[str]:
    hits = []
    words = [(t, re.compile(re.escape(t), re.I)) for t in terms]
    for path in files(root):
        rel = path.relative_to(root).as_posix()
        if FORBIDDEN_FILES.search(rel):
            hits.append(f"{rel}: a graph, a backup or a .env must never be published")
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        captured = rel.startswith(CAPTURED)
        for n, line in enumerate(text.splitlines(), 1):
            for term, rx in words:
                if rx.search(line):
                    hits.append(f"{rel}:{n}: a private term ({term!r})")
            for what, rx in PATTERNS.items():
                if rx.search(line):
                    hits.append(f"{rel}:{n}: {what}")
            if not captured:
                for m in EMAIL.finditer(line):
                    if not PLACEHOLDER.search(m.group(0)):
                        hits.append(f"{rel}:{n}: an email address ({m.group(0)})")
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT)
    args = ap.parse_args()
    terms = private_terms()
    hits = check(args.root, terms)
    for h in hits:
        print(h)
    print(f"release check: {len(hits)} finding(s); {len(terms)} private term(s) from analects.yaml",
          file=sys.stderr)
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
