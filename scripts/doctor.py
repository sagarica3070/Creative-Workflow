"""Check that this machine and folder can run the workflow, whatever AI agent is driving it.

Run it first, in any agent (Claude Code, Cursor, Copilot, Codex, Gemini CLI) or by hand:
  python scripts/doctor.py                 # machine, files, key present (no credits)
  python scripts/doctor.py --project P     # also that project's settings
  python scripts/doctor.py --online        # also test the Firecrawl key (1 credit)
Prints one PASS/FAIL line per check and exits 1 if any check fails. Never prints the key.
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECT_FIELDS = ("brand", "product", "product_url", "currency", "target_cpa", "test_budget", "region")
AGENTS = ("step0-truth", "step1-research", "step2-insight", "step3-strategy", "step4-concept", "step5-brief", "verifier")


def checks(project=None, online=False):
    out = []
    add = lambda ok, name, detail="": out.append((bool(ok), name, detail))
    v = sys.version_info
    add(v >= (3, 10), "Python 3.10 or newer", f"{v.major}.{v.minor} at {sys.executable}; use this command for every script")
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        "₹ “quote” é".encode(sys.stdout.encoding or "utf-8")
        add(True, "Customer text prints safely (UTF-8)")
    except Exception as e:  # noqa: BLE001
        add(False, "Customer text prints safely (UTF-8)", f"{e}; set PYTHONUTF8=1 and retry")
    missing = [p for p in ("settings.json", "CLAUDE.md", "AGENTS.md", "docs/workflow.md", "docs/report_rules.md",
                           ".claude/skills/creative-run/SKILL.md", "schemas")
               if not (ROOT / p).exists()]
    missing += [f".claude/agents/{a}.md" for a in AGENTS if not (ROOT / ".claude" / "agents" / f"{a}.md").exists()]
    add(not missing, "Workflow files present", ", ".join(missing) or "skill, 7 step instructions, rules, schemas")
    for d in ("state", "raw", "projects"):
        try:
            (ROOT / d).mkdir(exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=ROOT / d, delete=True):
                pass
            add(True, f"Can write to {d}/")
        except OSError as e:
            add(False, f"Can write to {d}/", str(e))
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import collect
        collect.api_key()
        add(True, "Firecrawl key found (.env or environment)", "value not shown")
        if online:
            code = collect.main(["check"] + (["--project", project] if project else []))
            add(code == 0, "Firecrawl key works (1 credit)")
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        add(False, "Firecrawl key found (.env or environment)", str(e))
    if project:
        pj = ROOT / "projects" / project / "project.json"
        if not pj.exists():
            add(False, f"Project {project} set up", f"{pj.relative_to(ROOT).as_posix()} missing: start the project first")
        else:
            import lib
            cfg = lib.load_config(project=project)
            gaps = [f for f in PROJECT_FIELDS if cfg.get(f) in (None, "")]
            add(not gaps, f"Project {project}: business details", ", ".join(gaps) or "all present")
            try:
                c = lib.category(cfg)
                add(True, f"Project {project}: product category", c["name"])
            except lib.WorkflowError as e:
                add(False, f"Project {project}: product category", str(e))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    ap.add_argument("--online", action="store_true")
    a = ap.parse_args(argv)
    res = checks(a.project, a.online)
    for ok, name, detail in res:
        print(f"{'PASS' if ok else 'FAIL'}: {name}{(' - ' + detail) if detail else ''}")
    bad = sum(not ok for ok, _, _ in res)
    print(f"{len(res) - bad} of {len(res)} checks passed" + ("" if not bad else "; fix the FAIL lines, then run again"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
