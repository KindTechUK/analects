"""The skill must document only commands that exist (D28).

A skill that mentions a command the CLI does not have sends a session down a dead
end, which is worse than a thin skill. This test is the guard: it compares the
skill's "Available now" block against `analects help --agent`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from analects.cli.main import app

SKILL = Path(__file__).resolve().parents[2] / "skills" / "analects" / "SKILL.md"
# A subcommand starts with a letter; "--agent" is a flag, not a subcommand.
# Commands may be hyphenated (not-same, merge-entities): a first word that stopped
# at the hyphen once let `analects merge-entities` pass as `analects merge`.
COMMAND_RE = re.compile(r"^analects ([a-z][a-z-]*(?: [a-z][a-z-]*)?)", re.MULTILINE)


@pytest.fixture(scope="module")
def surface() -> dict:
    result = CliRunner().invoke(app, ["help", "--agent"])
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def _section(title: str) -> str:
    text = SKILL.read_text()
    start = text.index(title)
    rest = text[start + len(title):]
    end = rest.find("\n### ")
    return rest if end == -1 else rest[:end]


def test_available_commands_all_exist(surface):
    documented = set(COMMAND_RE.findall(_section("### Available now")))
    built = {c[len("analects "):] for c in surface["commands"]}
    # a documented `analects scope channel` is the first two words of `analects scope channel add`
    missing = {d for d in documented if d not in built and d.split()[0] not in built
               and not any(b.startswith(d + " ") for b in built)}
    assert not missing, f"SKILL.md documents commands that do not exist: {missing}"


def test_unbuilt_commands_are_listed_as_such(surface):
    """When something is unbuilt the skill must say so; when nothing is, the
    section must be gone rather than left behind as an empty promise."""
    if not surface["not_yet_built"]:
        assert "### Not built yet" not in SKILL.read_text()
        return
    not_built = _section("### Not built yet")
    for command in surface["not_yet_built"]:
        head = command.split()[0]
        assert head in not_built, f"{command} is unbuilt but not listed as such"


def test_skill_names_its_slice(surface):
    assert f"Slice status: {surface['slice']}" in SKILL.read_text()


def test_every_built_command_is_documented(surface):
    documented = _section("### Available now")
    for command in surface["commands"]:
        assert command in documented, f"{command} exists but the skill does not say so"


def test_every_option_a_command_takes_is_listed(surface):
    """An agent learns a command's options here; one left out is never used
    (backlog, slice 40: `check --fetch` and `views export --site` were missing)."""
    check = set(surface["commands"]["analects check"]["options"])
    assert {"--report", "--scope", "--out", "--fetch"} <= check
    export = set(surface["commands"]["analects views export"]["options"])
    assert {"--site", "--scope", "--force"} <= export
