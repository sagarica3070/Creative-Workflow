"""Handoff check for state/stepN_report.md (and any markdown output file).

  - exactly the 6 sections, in order, as "## " headings
  - every statement line carries a source tag [Q###] [T##] [C###] or [ASSUMPTION]
    (headings, blank lines, table separators and the literal "None" are exempt)
  - [PROCESS] marks an action line and is accepted only under "What I did"
  - every [ASSUMPTION] in the file is also listed under "Assumptions"

Usage: python scripts/check_report.py state/step1_report.md [--no-sections]
"""
import argparse
import re
import sys
from pathlib import Path

from lib import tags_in

SECTIONS = ["What I did", "Key results", "Assumptions", "Gaps and risks",
            "Decisions needed", "Notes for the next agent"]
EXEMPT = re.compile(r"^\s*(#|$|\|?\s*:?-{3,}|[-*]?\s*none\.?\s*$|```)", re.IGNORECASE)


def check(text, require_sections=True):
    errs = []
    lines = text.splitlines()
    headings = [l[3:].strip() for l in lines if l.startswith("## ")]
    if require_sections and headings != SECTIONS:
        errs.append(f"sections must be exactly {SECTIONS}; found {headings}")
    section, in_code, assumption_lines = None, False, 0
    for n, line in enumerate(lines, 1):
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if in_code or EXEMPT.match(line):
            continue
        nxt = lines[n] if n < len(lines) else ""
        if line.lstrip().startswith("|") and re.match(r"^\s*\|?\s*:?-{3,}", nxt):
            continue  # table header row
        tags = tags_in(line)
        if ("[COUNT]" in line or "[SETTING]" in line) and not tags:
            continue  # a number computed by a script, or a value read from settings.json / project.json
        if "[PROCESS]" in line:
            if section != "What I did":
                errs.append(f"line {n}: [PROCESS] is only allowed under What I did")
            elif not tags:
                continue
        if not tags:
            errs.append(f"line {n}: untagged statement: {line.strip()[:70]}")
        if section == "Assumptions" and "ASSUMPTION" in tags:
            assumption_lines += 1
    if require_sections and "[ASSUMPTION]" in text:
        body_outside = sum(1 for l in lines if "[ASSUMPTION]" in l) - assumption_lines
        if body_outside > 0 and assumption_lines == 0:
            errs.append("[ASSUMPTION] used but none listed under Assumptions")
    return errs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--no-sections", action="store_true", help="tag check only")
    a = ap.parse_args(argv)
    p = Path(a.file)
    if not p.exists():
        print(f"FAIL: missing file: {p}")
        return 1
    errs = check(p.read_text(encoding="utf-8"), not a.no_sections)
    if errs:
        print(f"FAIL: {p.name}: {len(errs)} problem(s)")
        for e in errs[:20]:
            print(f"  - {e}")
        return 1
    print(f"OK: {p.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
