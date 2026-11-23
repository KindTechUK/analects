"""Regenerate docs/decisions/README.md from the ADR files. Run after adding an ADR."""
import pathlib, re

ADR = pathlib.Path(__file__).resolve().parents[1] / "docs" / "decisions"
AREAS = ["foundations", "writes", "scoring", "time", "schema", "identity", "evidence",
         "reading", "surfaces", "build", "findings"]
INTRO = {
    "findings": ["Decisions forced by one real source rather than by the engine. Each pack's",
                 "`FINDINGS.md` summarises the ones about its sources.", ""],
}


def render() -> tuple[str, int]:
    """The index as it should read, and how many ADRs it lists."""
    rows = []
    for f in sorted(ADR.glob("D*.md")):
        t = f.read_text()
        title = re.match(r"# (D\d+[a-z]?) — (.+)", t)
        status = re.search(r"\*\*Status:\*\* (.+)", t).group(1)
        area = re.search(r"\*\*Area:\*\* (.+)", t).group(1).strip()
        rows.append((title.group(1), title.group(2), status, area, f.name))

    out = ["# Architecture Decision Records", "",
           "One file per decision. The IDs (D6a, D18c, …) are stable: code comments, tests",
           "and commit messages cite them.", "",
           "**The rules:**", "",
           "- An accepted ADR's decision is never rewritten. To change it, write a new ADR",
           "  and mark the old one `Superseded by` or `Amended by`; an amended passage may be",
           "  struck through with a pointer, never deleted. The history stays visible.",
           "- A slice's decisions are written as ADRs in the same commit as the code.",
           "- A large change starts as a PR adding an ADR with `Status: Proposed`, stating",
           "  the alternatives it rejects and its open questions. It is accepted, whole or",
           "  in parts, by the slice that builds it (D47 is the example). See",
           "  [`../../AGENTS.md`](../../AGENTS.md).",
           "- For what is true *now*, read [the design](../reference/design.md); it links here.",
           "- New ADRs start from [`TEMPLATE.md`](TEMPLATE.md). Regenerate this index with",
           "  `uv run python scripts/adr_index.py`.", ""]
    for area in AREAS + sorted({r[3] for r in rows} - set(AREAS)):
        group = [r for r in rows if r[3] == area]
        if not group:
            continue
        out += [f"## {area.capitalize()}", "", *INTRO.get(area, []), "| ID | Decision | Status |", "| --- | --- | --- |"]
        for did, title, status, _, name in sorted(group, key=lambda r: (int(re.search(r"\d+", r[0]).group()), r[0])):
            mark = "~~" if status.startswith("Superseded by") else ""
            out.append(f"| [{did}]({name}) | {mark}{title}{mark} | {status} |")
        out.append("")
    return "\n".join(out), len(rows)


if __name__ == "__main__":
    text, n = render()
    (ADR / "README.md").write_text(text)
    print(f"{n} ADRs indexed")
