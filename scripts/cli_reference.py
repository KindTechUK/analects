"""Write the CLI reference (docs/reference/cli.md) from the CLI itself.

    uv run python scripts/cli_reference.py          # write it
    uv run python scripts/cli_reference.py --check  # fail if it is out of date

Every command, its arguments and options, with the help each one carries in the
code, so the reference cannot say anything the CLI does not do.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import typer

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "reference" / "cli.md"


def _walk(cmd, path: list[str]):
    if hasattr(cmd, "commands"):
        for name in sorted(cmd.commands):
            sub = cmd.commands[name]
            if getattr(sub, "hidden", False):
                continue
            yield from _walk(sub, [*path, name])
    else:
        yield path, cmd


def _param(p) -> str:
    if type(p).__name__.endswith("Argument"):
        return f"`{p.human_readable_name.lower()}`"
    names = ", ".join(f"`{o}`" for o in (*p.opts, *p.secondary_opts))
    return names


def render() -> str:
    from analects.cli.main import app
    root = typer.main.get_command(app)
    out = ["# CLI reference", "",
           "Every `analects` command, generated from the CLI itself by "
           "`scripts/cli_reference.py`. `analects <command> --help` says the same, and "
           "`analects help --agent` gives the command surface as JSON for an agent.", ""]
    groups: dict[str, list] = {}
    for path, cmd in _walk(root, []):
        groups.setdefault(path[0], []).append((path, cmd))
    for top in sorted(groups):
        out.append(f"## `analects {top}`")
        out.append("")
        for path, cmd in groups[top]:
            if len(path) > 1:
                out.append(f"### `analects {' '.join(path)}`")
                out.append("")
            help_text = " ".join((cmd.help or "").split())
            if help_text:
                out.append(help_text)
                out.append("")
            params = [p for p in cmd.params if p.name not in ("help",)
                      and not getattr(p, "hidden", False)]
            if params:
                out.append("| | |")
                out.append("| --- | --- |")
                for p in params:
                    h = " ".join((getattr(p, "help", None) or "").split()).replace("|", "\\|")
                    out.append(f"| {_param(p)} | {h} |")
                out.append("")
    return "\n".join(out).rstrip() + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    text = render()
    if args.check:
        if not OUT.exists() or OUT.read_text() != text:
            print(f"{OUT.relative_to(ROOT)} is out of date: run "
                  "`uv run python scripts/cli_reference.py`", file=sys.stderr)
            return 1
        return 0
    OUT.write_text(text)
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
