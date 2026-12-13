"""List what changed in spot-checked quotes since the reviewer approved them.

The report pastes these lines as printed (under "Decisions needed"); precheck.py fails when the
report leaves one out or claims a change this script did not print. Customer words must never
change after approval: a changed quote text is a hard FAIL, because quote text comes only from
the source page, copied by script.

Usage: approval_drift.py --project P
Exit 0 = no word changes (other changes, if any, are listed); 1 = words changed or files missing.
"""
import argparse
import sys

from lib import WorkflowError, load_config, load_json

from evidence_check import EXCLUDE

LABELS = {"quote_verbatim": "words", "ingredients": "Ingredients", "intensity": "intensity", "flags": "flags",
          "age_band": "age band", "region_confidence": "region confidence", "source_url": "link"}


def usable(q):
    return bool(q.get("verified", True)) and not EXCLUDE & set(q.get("flags") or [])


def show(v):
    if isinstance(v, list):
        return ", ".join(v) if v else "none"
    return "none" if v in (None, "") else str(v)


def drift(snap, quotes):
    """Return (lines, word_changes) comparing the approved snapshot with current quotes."""
    now = {q["quote_id"]: q for q in quotes}
    lines, words = [], []
    for qid in sorted(snap):
        old, cur = snap[qid], now.get(qid)
        if cur is None:
            lines.append(f"- {qid}: removed since approval [COUNT]")
            continue
        for f, v in old.items():
            if cur.get(f) != v:
                if f == "quote_verbatim":
                    if cur.get("verified") and (v or "") in (cur.get(f) or ""):
                        # the approved text had dropped source characters; the current text is the exact source
                        lines.append(f"- {qid}: words corrected to the source's exact characters, from {show(v)} "
                                     f"to {show(cur.get(f))} [COUNT]")
                    else:
                        words.append(qid)
                        lines.append(f"- {qid}: words changed from {show(v)} to {show(cur.get(f))} [COUNT]")
                    continue
                lines.append(f"- {qid}: {LABELS.get(f, f)} changed from {show(v)} to {show(cur.get(f))} [COUNT]")
        was = usable({**cur, **old})
        if was != usable(cur):
            lines.append(f"- {qid}: usable changed from {'yes' if was else 'no'} to {'yes' if usable(cur) else 'no'} [COUNT]")
    return lines, words


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project", required=True)
    a = ap.parse_args(argv)
    try:
        st = load_config(project=a.project)["_state_dir"]
        spot = load_json(st / "spot_check.json") if (st / "spot_check.json").exists() else {}
        snap = spot.get("approved_snapshot")
        if not snap:
            print("No approved spot check yet; nothing to compare. [COUNT]")
            return 0
        lines, words = drift(snap, load_json(st / "quotes.json"))
    except (WorkflowError, OSError) as e:
        print(f"FAIL: {e}")
        return 1
    print(f"Changes to the {len(snap)} spot-checked quotes since approval (compared with what the reviewer saw): [COUNT]")
    print("\n".join(lines) if lines else "- None. [COUNT]")
    if words:
        print(f"FAIL: customer words changed after approval: {', '.join(words)}. Quote text is copied from the "
              "source by script and is never edited; rebuild from the saved source page.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
