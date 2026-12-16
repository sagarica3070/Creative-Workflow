"""Copy the shareable workflow (skill, agents, scripts, schemas, rules, tests) into a clean folder
that is its own git repo, check it, commit it, and push it if a remote is set.

Never copied: raw/, state/, .env, real project configs; refuses if a shared file names a real project. Run it again after any change to publish
the newer version as a new commit (history is kept; nothing is force-pushed).

Usage:
  python scripts/publish_skill.py [--out dist/creative-run] [--message "what changed"] [--no-push]
  python scripts/publish_skill.py --remote https://github.com/<you>/<repo>.git   # first time only
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Only these paths are published. Everything else (raw/, state/, other projects, .env) stays local.
SHARE = [
    ".claude/skills", ".claude/agents", "scripts", "schemas", "tests",
    "docs/workflow.md", "docs/report_rules.md",
    "settings.json", "CLAUDE.md", "README.md", ".gitignore",
    "AGENTS.md", ".cursor/commands", ".github/prompts", "examples",  # other AI agents; sample run
    "projects/demo-serum/project.json",  # made-up test project the tests use
]
DEMO_PROJECT = "demo-serum"


def private_names():
    """Brand and product names of the real projects in projects/: none may appear in a shared file."""
    names = set()
    for f in (ROOT / "projects").glob("*/project.json"):
        if f.parent.name == DEMO_PROJECT:
            continue
        cfg = json.loads(f.read_text(encoding="utf-8"))
        names |= {f.parent.name} | {str(cfg.get(k, "")) for k in ("brand", "product")}
    return {n.lower() for n in names if len(n) >= 4}
KEEP_DIRS = ["projects", "state", "raw"]  # published empty, so the layout is there
# Added to the published .gitignore: whoever clones it and runs the workflow for a client must not push
# that client's quotes, state or settings by accident. (This private repo keeps tracking its own projects.)
USER_DATA_IGNORE = """
# Your research and run data stay on your machine (customer quotes, results, project settings)
/raw/*
!/raw/.gitkeep
/state/*
!/state/.gitkeep
/projects/*
!/projects/.gitkeep
!/projects/demo-serum/
"""
SKIP = {"__pycache__", ".pytest_cache"}
SECRET = re.compile(r"fc-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_\w{20,}")  # real-looking keys only


def env_values():
    """Values in the local .env, so the real key is caught even if its format changes."""
    env = ROOT / ".env"
    if not env.exists():
        return []
    vals = [l.split("=", 1)[1].strip().strip("\"'") for l in env.read_text(encoding="utf-8").splitlines() if "=" in l]
    return [v for v in vals if len(v) >= 8]


def files_to_share():
    for rel in SHARE:
        p = ROOT / rel
        if p.is_file():
            yield p
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and not (SKIP & set(f.parts)) and f.suffix != ".pyc":
                    yield f
        else:
            sys.exit(f"publish_skill: missing {rel}")


def git(out, *args, check=True):
    r = subprocess.run(["git", "-C", str(out), *args], capture_output=True, text=True)
    if check and r.returncode:
        sys.exit(f"publish_skill: git {' '.join(args)} failed: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="dist/creative-run")
    ap.add_argument("--message", default="Update workflow")
    ap.add_argument("--remote", help="set or change the GitHub remote (origin)")
    ap.add_argument("--no-push", action="store_true")
    a = ap.parse_args()
    out = (ROOT / a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not (out / ".git").exists():
        git(out, "init", "-b", "main")

    # Replace the folder's contents with exactly the shared set (deleted files disappear too).
    for item in out.iterdir():
        if item.name != ".git":
            shutil.rmtree(item) if item.is_dir() else item.unlink()
    leaks, n, secrets, private = [], 0, env_values(), private_names()
    for f in files_to_share():
        rel = f.relative_to(ROOT)
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dest)
        n += 1
        try:
            text = f.read_text(encoding="utf-8")
            if SECRET.search(text) or any(v in text for v in secrets):
                leaks.append(str(rel))
            low = text.lower()
            named = sorted(p for p in private if p in low)
            if named:
                leaks.append(f"{rel} names a real project ({', '.join(named)})")
        except UnicodeDecodeError:
            pass
    for d in KEEP_DIRS:
        (out / d).mkdir(exist_ok=True)
        (out / d / ".gitkeep").touch()
    gi = out / ".gitignore"
    gi.write_text(gi.read_text(encoding="utf-8").rstrip("\n") + "\n" + USER_DATA_IGNORE, encoding="utf-8")
    if leaks:
        sys.exit(f"publish_skill: possible secret or real project data in {leaks}; nothing committed")

    # The published copy must work on its own: run its tests there.
    t = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                       cwd=out, capture_output=True, text=True)
    if t.returncode:
        sys.exit("publish_skill: tests fail in the published copy; nothing committed\n"
                 + t.stderr.strip()[-800:])

    git(out, "add", "-A")
    if not git(out, "status", "--porcelain"):
        print(f"publish_skill: {n} files, no changes since the last publish")
    else:
        git(out, "commit", "-q", "-m", a.message)
        print(f"publish_skill: {n} files, committed: {a.message}")

    if a.remote:
        has = git(out, "remote", check=False)
        git(out, "remote", "set-url" if "origin" in has.split() else "add", "origin", a.remote)
    if a.no_push:
        return print("publish_skill: not pushed (--no-push)")
    if "origin" not in git(out, "remote", check=False).split():
        return print("publish_skill: no remote yet; rerun with --remote <url>")
    git(out, "push", "-u", "origin", "main")
    print("publish_skill: pushed to " + git(out, "remote", "get-url", "origin"))


if __name__ == "__main__":
    main()
