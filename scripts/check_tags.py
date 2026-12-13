"""Source-tag check for any output file.

  stepN_report.md  -> 6 handoff sections + every statement tagged (check_report.py rules)
  other .md        -> every statement tagged
  state/*.json     -> every record has non-empty source_tags of valid tags
                      (quotes.json is exempt: each quote is its own source, Q###)

Usage: python scripts/check_tags.py state/step2_report.md state/insights.json [...]
"""
import re
import sys
from pathlib import Path

from check_report import check as check_md
from lib import TAG_RE, WorkflowError, load_json

EXEMPT_JSON = {"quotes.json", "spot_check.json", "run_status.json", "approvals.json"}


def check_file(path):
    p = Path(path)
    if not p.exists():
        return [f"missing file: {p}"]
    if p.suffix == ".md":
        return check_md(p.read_text(encoding="utf-8"), bool(re.match(r"step\d+_report\.md$", p.name)))
    if p.suffix == ".json":
        if p.name in EXEMPT_JSON:
            return []
        try:
            data = load_json(p)
        except WorkflowError as e:
            return [str(e)]
        errs = []
        for i, rec in enumerate(data if isinstance(data, list) else [data]):
            tags = rec.get("source_tags") if isinstance(rec, dict) else None
            if not tags:
                errs.append(f"record {i}: no source_tags")
            elif not all(isinstance(t, str) and TAG_RE.fullmatch(t) for t in tags):
                errs.append(f"record {i}: invalid tag in {tags}")
        return errs
    return [f"unsupported file type: {p.name}"]


def main(argv=None):
    files = list(sys.argv[1:] if argv is None else argv)
    if "--project" in files:  # accepted for a uniform CLI; file paths already name the project
        i = files.index("--project")
        del files[i:i + 2]
    if not files:
        print("usage: check_tags.py FILE [FILE ...]")
        return 2
    failed = 0
    for f in files:
        errs = check_file(f)
        if errs:
            failed += 1
            print(f"FAIL: {Path(f).name}: {len(errs)} problem(s)")
            for e in errs[:10]:
                print(f"  - {e}")
        else:
            print(f"OK: {Path(f).name}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
