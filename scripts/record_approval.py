"""Run tracking: state/<project>/run_status.json and state/<project>/approvals.json.

Approvals live in files, never in chat. Agents read approved IDs with `show`.

  init                         create run_status.json (all steps not_started, current step0)
  status                       print current step and every step's status
  set STEP STATUS              mark a step running / awaiting_approval / verifier_failed / done
  retry STEP                   count a verifier retry for STEP; exit 1 if the one retry is used up
  approve CHECKPOINT IDS|all [--notes TEXT]
                               record a human decision, mark the step done, move to the next step
  show CHECKPOINT              print approved IDs in force (latest record); exit 1 if none

Checkpoints: sources (step1a), spot_check (step1b), insights (step2), concepts (step3), briefs (step5).
approve only works while that step is awaiting_approval. IDs must be among the checkpoint's
candidates; the rest are recorded as rejected. spot_check: approved = sampled tags marked
correct; the rest count as errors and the spot check must pass settings.spot_check_max_error_rate.

Usage: python scripts/record_approval.py [--project my-product] approve insights I01,I03 --notes "..."
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from lib import WorkflowError, load_config, load_json, load_schema, validate, write_json
from spot_check import score as spot_score

STEPS = ["step0", "step1a", "step1b", "step2", "step3", "step4", "step5"]
STEP_NUMBER = {"step0": 0, "step1a": 1, "step1b": 1, "step2": 2, "step3": 3, "step4": 4, "step5": 5}
STATUSES = ["not_started", "running", "awaiting_approval", "verifier_failed", "done"]
# checkpoint -> (step it closes, next step, candidate file, id field, candidate filter)
CHECKPOINTS = {
    "sources": ("step1a", "step1b", "source_plan.json", "source_id", None),
    "spot_check": ("step1b", "step2", "spot_check.json", None, None),
    "insights": ("step2", "step3", "insights.json", "insight_id", lambda r: r.get("decision") != "park"),
    "concepts": ("step3", "step4", "concepts.json", "concept_id", None),
    "briefs": ("step5", "done", "briefs.json", "brief_id", None),
}
MAX_RETRIES = 1


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SNAP_FIELDS = ("quote_verbatim", "ingredients", "intensity", "flags", "age_band", "region_confidence", "source_url")


def snapshot(quotes_path, ids):
    """What the reviewer saw for each sampled quote, so later edits can be detected."""
    if not quotes_path.exists():
        return {}
    by = {q["quote_id"]: q for q in load_json(quotes_path)}
    return {i: {f: by[i].get(f) for f in SNAP_FIELDS} for i in ids if i in by}


class Tracker:
    def __init__(self, cfg):
        self.cfg = cfg
        self.dir = Path(cfg["_state_dir"])
        self.status_path = self.dir / "run_status.json"
        self.approvals_path = self.dir / "approvals.json"

    def load_status(self):
        st = load_json(self.status_path)
        errs = validate(st, load_schema("run_status"))
        if errs:
            raise WorkflowError(f"run_status.json invalid: {errs[0]}")
        return st

    def save_status(self, st):
        st["updated_at"] = now()
        errs = validate(st, load_schema("run_status"))
        if errs:
            raise WorkflowError(f"refusing to write invalid run_status: {errs[0]}")
        write_json(self.status_path, st)

    def approvals(self):
        return load_json(self.approvals_path) if self.approvals_path.exists() else []

    def init(self):
        if self.status_path.exists():
            raise WorkflowError(f"{self.status_path} already exists; use status or resume")
        self.dir.mkdir(parents=True, exist_ok=True)
        Path(self.cfg["_raw_dir"]).mkdir(parents=True, exist_ok=True)
        st = {"project": self.cfg["_project_name"], "current_step": "step0",
              "steps": {s: "not_started" for s in STEPS}, "verifier_retries": {}, "updated_at": ""}
        self.save_status(st)
        if not self.approvals_path.exists():
            write_json(self.approvals_path, [])
        return st

    def set(self, step, status):
        if step not in STEPS or status not in STATUSES:
            raise WorkflowError(f"step must be one of {STEPS}, status one of {STATUSES}")
        st = self.load_status()
        if status == "running" and st["steps"].get(step) == "done":
            raise WorkflowError(f"{step} is done (approved or finished); use `reopen {step}` so its approval and every "
                                "later step are reopened too")
        st["steps"][step] = status
        if status in ("running", "awaiting_approval", "verifier_failed"):
            st["current_step"] = step
        elif status == "done" and st["current_step"] == step:
            later = STEPS[STEPS.index(step) + 1:]
            st["current_step"] = later[0] if later else "done"
        self.save_status(st)
        return st

    def reopen(self, step, reason):
        """Re-run a finished step: its checkpoint approval and every later one is superseded (the reviewer must
        approve the new output), later steps go back to not_started, and its fix-round count starts again."""
        if step not in STEPS:
            raise WorkflowError(f"step must be one of {STEPS}")
        later = STEPS[STEPS.index(step):]
        st = self.load_status()
        for s in later:
            st["steps"][s] = "not_started"
            st.setdefault("verifier_retries", {}).pop(s, None)
        st["steps"][step] = "running"
        st["current_step"] = step
        log = self.approvals()
        gone = [c for c, (cstep, *_rest) in CHECKPOINTS.items() if cstep in later and self.show(c) is not None]
        for c in gone:
            log.append({"checkpoint": c, "approved_ids": [], "rejected_ids": [], "result": "superseded",
                        "notes": f"{step} re-run: {reason}", "timestamp": now()})
        errs = validate(log, load_schema("approvals"))
        if errs:
            raise WorkflowError(f"refusing to write invalid approvals: {errs[0]}")
        write_json(self.approvals_path, log)
        # A checker verdict or fix log about the old output must not describe the new one (pages and the
        # "skip VERIFY 1 if it already passed" rule read these files): move them aside, never delete.
        nums = sorted({STEP_NUMBER[s] for s in later})
        old = [f for n in nums for f in (self.dir / f"verify_step{n}.md", self.dir / f"fixlog_step{n}.md") if f.exists()]
        if old:
            dest = self.dir / "superseded" / now().replace(":", "")[:15]
            dest.mkdir(parents=True, exist_ok=True)
            for f in old:
                f.rename(dest / f.name)
        self.save_status(st)
        return gone

    def retry(self, step):
        st = self.load_status()
        used = st.setdefault("verifier_retries", {}).get(step, 0)
        if used >= self.cfg.get("verifier_max_retries", MAX_RETRIES):
            st["steps"][step] = "verifier_failed"
            st["current_step"] = step
            self.save_status(st)
            return False
        st["verifier_retries"][step] = used + 1
        self.save_status(st)
        return True

    def candidates(self, checkpoint):
        _, _, fname, id_field, keep = CHECKPOINTS[checkpoint]
        data = load_json(self.dir / fname)
        if checkpoint == "spot_check":
            return list(data["sample"])
        return [r[id_field] for r in data if keep is None or keep(r)]

    def approve(self, checkpoint, ids, notes=""):
        if checkpoint not in CHECKPOINTS:
            raise WorkflowError(f"checkpoint must be one of {list(CHECKPOINTS)}")
        step, nxt, *_ = CHECKPOINTS[checkpoint]
        st = self.load_status()
        if st["steps"][step] != "awaiting_approval":
            raise WorkflowError(f"{step} is {st['steps'][step]}, not awaiting_approval; nothing to approve")
        cands = self.candidates(checkpoint)
        approved = cands if ids == ["all"] else ids
        unknown = [i for i in approved if i not in cands]
        if unknown:
            raise WorkflowError(f"not candidates for {checkpoint}: {unknown}; candidates: {cands}")
        if not approved and checkpoint != "spot_check":
            raise WorkflowError("approve at least one ID")
        rejected = [c for c in cands if c not in approved]
        result = "approved"
        if checkpoint == "spot_check":
            spot_path = self.dir / "spot_check.json"
            spot = load_json(spot_path)
            rate, ok = spot_score(spot["sample"], rejected, self.cfg["spot_check_max_error_rate"])
            spot.update({"errors": rejected, "error_rate": round(rate, 4), "passed": ok,
                         "approved_snapshot": snapshot(self.dir / "quotes.json", spot["sample"])})
            write_json(spot_path, spot)
            result = "approved" if ok else "failed"
        rec = {"checkpoint": checkpoint, "approved_ids": approved, "rejected_ids": rejected,
               "notes": notes, "result": result, "timestamp": now()}
        log = self.approvals()
        log.append(rec)
        errs = validate(log, load_schema("approvals"))
        if errs:
            raise WorkflowError(f"refusing to write invalid approvals: {errs[0]}")
        write_json(self.approvals_path, log)
        if result == "approved":
            st["steps"][step] = "done"
            st["current_step"] = nxt
            self.save_status(st)
        return rec

    def show(self, checkpoint):
        recs = [r for r in self.approvals() if r["checkpoint"] == checkpoint]
        if not recs or recs[-1].get("result", "approved") != "approved":
            return None
        return recs[-1]["approved_ids"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("status")
    p = sub.add_parser("set")
    p.add_argument("step")
    p.add_argument("status")
    p = sub.add_parser("reopen")
    p.add_argument("step")
    p.add_argument("--reason", required=True)
    p = sub.add_parser("retry")
    p.add_argument("step")
    p = sub.add_parser("approve")
    p.add_argument("checkpoint")
    p.add_argument("ids", help='comma-separated IDs, or "all"')
    p.add_argument("--notes", default="")
    p = sub.add_parser("show")
    p.add_argument("checkpoint")
    a = ap.parse_args(argv)
    try:
        t = Tracker(load_config(project=a.project))
        if a.cmd == "init":
            st = t.init()
            print(f"created run_status.json for {st['project']}; current step0")
        elif a.cmd == "status":
            st = t.load_status()
            print(f"{st['project']}: current {st['current_step']} (updated {st['updated_at']})")
            print("  " + ", ".join(f"{k}={v}" for k, v in st["steps"].items()))
        elif a.cmd == "set":
            st = t.set(a.step, a.status)
            print(f"{a.step}={a.status}; current {st['current_step']}")
        elif a.cmd == "reopen":
            gone = t.reopen(a.step, a.reason)
            print(f"{a.step} reopened; later steps reset; approvals to redo: {', '.join(gone) or 'none'}")
        elif a.cmd == "retry":
            if t.retry(a.step):
                print(f"retry allowed for {a.step}")
            else:
                print(f"FAIL: {a.step} already retried; set verifier_failed")
                return 1
        elif a.cmd == "approve":
            ids = [i.strip() for i in a.ids.split(",") if i.strip()]
            rec = t.approve(a.checkpoint, ids, a.notes)
            print(f"{a.checkpoint}: {rec['result']}; approved {len(rec['approved_ids'])}, "
                  f"rejected {len(rec['rejected_ids'])}" +
                  (f" ({', '.join(rec['rejected_ids'][:10])})" if rec["rejected_ids"] else ""))
            if rec["result"] != "approved":
                print("FAIL: spot check error rate above limit; Step 1 tagging must be redone")
                return 1
        elif a.cmd == "show":
            ids = t.show(a.checkpoint)
            if ids is None:
                print(f"FAIL: no approval in force for {a.checkpoint}")
                return 1
            print(",".join(ids))
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
