"""Fail-fast gate: validate state files against schemas/ and check cross-file IDs.

Usage:
  python scripts/validate_state.py --step 3 [--project my-product]         # everything Step 3 needs (outputs of Steps 0-2)
  python scripts/validate_state.py quotes insights   # named files
Exit code 1 and a list of errors if anything is missing or invalid.
"""
import argparse
import re
import sys

from lib import ROOT, STEP_OUTPUTS, WorkflowError, category, id_field, load_config, load_schema, project_dirs, validate_state_file

ID_PREFIX = [("AC", r"^AC\d{2,}$"), ("PR", r"^PR\d{2,}$"), ("LP", r"^LP\d{2,}$"),
             ("CN", r"^CN\d{2,}$"), ("Q", r"^Q\d{3,}$"), ("T", r"^T\d{2,}$"),
             ("C", r"^C\d{3,}$"), ("S", r"^S\d{2,}$"), ("I", r"^I\d{2,}$"), ("V", r"^V\d{3,}$"), ("B", r"^B\d{3,}$")]


def kind_of(value):
    for prefix, pat in ID_PREFIX:
        if re.match(pat, value):
            return prefix
    return None


def reference_errors(loaded, root=ROOT):
    """Every ID referenced in *_id / *_ids / source_tags must exist in a loaded file."""
    own_field = {name: id_field(load_schema(name, root)) for name in loaded}
    known = {rec[own_field[name]] for name, recs in loaded.items() for rec in recs}
    loaded_kinds = {kind_of(v) for v in known}
    errs = []
    for name, recs in loaded.items():
        for rec in recs:
            for k, v in rec.items():
                if k == own_field.get(name):
                    continue
                vals = []
                if k.endswith("_id") and isinstance(v, str):
                    vals = [v]
                elif k.endswith("_ids") and isinstance(v, list):
                    vals = v
                elif k == "source_tags" and isinstance(v, list):
                    vals = [t.strip("[]") for t in v if t != "[ASSUMPTION]"]
                for ref in vals:
                    kind = kind_of(ref)
                    # only check kinds whose file is loaded; others are checked when that file is
                    if kind is not None and kind in loaded_kinds and ref not in known:
                        errs.append(f"state/{name}.json {rec.get(own_field.get(name))}.{k}: unknown id {ref}")
    return errs


def run(names, state_dir, root=ROOT, check_refs=True):
    loaded, errs = {}, []
    for name in names:
        try:
            data, e = validate_state_file(name, state_dir, root)
        except WorkflowError as ex:
            data, e = None, [str(ex)]
        errs.extend(e)
        if data is not None and not e:
            loaded[name] = data
    if check_refs and not errs:
        errs.extend(reference_errors(loaded, root))
    return loaded, errs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--step", type=int, help="validate the upstream files this step needs")
    ap.add_argument("--no-refs", action="store_true")
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    names = list(a.names)
    if a.step is not None:
        names += [n for s, outs in STEP_OUTPUTS.items() if s < a.step for n in outs]
    if not names:
        ap.error("give file names or --step")
    try:
        _, state_dir, _ = project_dirs(a.project)
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    loaded, errs = run(names, state_dir, check_refs=not a.no_refs)
    if a.step is not None and a.step >= 1:  # Step 1 on filters ads and quotes by the project's category
        try:
            category(load_config(project=a.project))
        except WorkflowError as e:
            errs.insert(0, str(e))
    if errs:
        print(f"FAIL: {len(errs)} problem(s) in {len(names)} file(s)")
        for e in errs[:25]:
            print(f"  - {e}")
        if len(errs) > 25:
            print(f"  ... and {len(errs) - 25} more")
        return 1
    print("OK: " + ", ".join(f"{n} ({len(loaded[n])} records)" for n in names))
    return 0


if __name__ == "__main__":
    sys.exit(main())
