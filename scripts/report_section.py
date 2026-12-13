"""Print one section of a report, or the PASS/FAIL lines of a verify file, so the main
session never reads whole files.

  python scripts/report_section.py --project P latest "Decisions needed"   # newest stepN_report.md
  python scripts/report_section.py --project P step2 "Decisions needed"
  python scripts/report_section.py --project P verify 2                    # verify_step2.md summary
Exit 1 if the file or section is missing; for verify, exit 1 unless the overall result is PASS.
"""
import argparse
import re
import sys

from lib import WorkflowError, project_dirs


def section(text, name):
    out, on = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            if on:
                break
            on = line[3:].strip().lower() == name.lower()
            continue
        if on:
            out.append(line)
    return "\n".join(out).strip() if on or out else None


def verify_summary(text):
    lines = [l.strip() for l in text.splitlines() if re.search(r"\b(PASS|FAIL)\b", l)]
    overall = next((l for l in reversed(lines) if re.search(r"overall", l, re.I)), lines[-1] if lines else "")
    return lines, "PASS" in overall and "FAIL" not in overall


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    ap.add_argument("which", help='"latest", "stepN", or "verify"')
    ap.add_argument("arg", help="section name, or step number for verify")
    a = ap.parse_args(argv)
    try:
        _, state, _ = project_dirs(a.project)
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    if a.which == "verify":
        p = state / f"verify_step{a.arg}.md"
        if not p.exists():
            print(f"FAIL: {p.name} missing")
            return 1
        lines, ok = verify_summary(p.read_text(encoding="utf-8"))
        print("\n".join(lines[:20]))
        print(f"OVERALL: {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1
    if a.which == "latest":
        reports = sorted(state.glob("step*_report.md"), key=lambda p: int(re.findall(r"\d+", p.name)[0]))
        if not reports:
            print("no reports yet")
            return 1
        p = reports[-1]
    else:
        p = state / f"{a.which}_report.md"
    if not p.exists():
        print(f"FAIL: {p.name} missing")
        return 1
    body = section(p.read_text(encoding="utf-8"), a.arg)
    if body is None:
        print(f"FAIL: no '{a.arg}' section in {p.name}")
        return 1
    print(f"[{p.name}] {a.arg}:\n{body or 'None'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
