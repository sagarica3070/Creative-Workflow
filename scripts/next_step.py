"""What to do next in a run, in plain words, for any AI agent or a person.

Claude Code runs the workflow through /creative-run (.claude/skills/creative-run/SKILL.md), which
starts one subagent per step. Agents without subagents or slash commands (Cursor, Copilot, Codex,
Gemini CLI...) run the same steps by following this script's output: it reads the run order from
SKILL.md itself (so there is one source of truth) and the run state from state/<project>/.

Usage: python scripts/next_step.py --project P
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import WorkflowError, load_config  # noqa: E402
from record_approval import CHECKPOINTS, STEP_NUMBER, STEPS, Tracker  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / ".claude" / "skills" / "creative-run" / "SKILL.md"


def run_order(skill_text=None):
    """{step: (agents, prompts, after)} from the '## Run order' table in SKILL.md."""
    text = skill_text if skill_text is not None else SKILL.read_text(encoding="utf-8")
    section = text.split("## Run order", 1)[1].split("\n## ", 1)[0]
    rows = {}
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 4 and cells[0] in STEPS:
            agents = [a.strip() for a in re.split(r",\s*then\s+", cells[1])]
            prompts = re.findall(r'"([^"]+)"', cells[2])
            rows[cells[0]] = (agents, prompts, cells[3])
    return rows


def agent_line(project, agent, prompt):
    if agent.startswith("COLLECT"):
        return ("Collect the data with scripts (no AI writing): follow the COLLECT section of "
                f"{SKILL.relative_to(ROOT).as_posix()}, with --project {project}.")
    name = agent.split()[0]
    fresh = " This must be a NEW chat, so the check is independent." if name == "verifier" else ""
    return (f"In a fresh chat or subagent, send: \"Read CLAUDE.md and .claude/agents/{name}.md and "
            f"follow them. Project: {project}. {prompt}\"{fresh}")


def plan(project, st, rows):
    step = st["current_step"]
    if step == "done":
        return [f"The run is complete. Briefs: state/{project}/briefs.json; "
                f"page: python scripts/readable.py --project {project} --step 5"]
    status = st["steps"][step]
    py = "python scripts/"
    out = [f"Project {project}: {step} is {status}."]
    if status == "awaiting_approval":
        cp = next(c for c, v in CHECKPOINTS.items() if v[0] == step)
        n = STEP_NUMBER[step]
        out += [f"1. Show the reviewer the page: {py}readable.py --project {project} --step {n}",
                f"2. Wait for the REVIEWER to decide in their own words. Never approve for them.",
                f"3. Record it: {py}record_approval.py --project {project} approve {cp} <IDs or all> "
                f"--notes \"<their words>\"",
                f"4. Then run this script again."]
        return out
    if status == "verifier_failed":
        n = STEP_NUMBER[step]
        return out + [f"The checker failed it more times than allowed. Show the reviewer: "
                      f"{py}report_section.py --project {project} verify {n}, and stop."]
    agents, prompts, after = rows[step]
    if len(prompts) < len(agents):  # COLLECT has no prompt of its own
        prompts = [""] * (len(agents) - len(prompts)) + prompts
    out.append(f"1. {py}record_approval.py --project {project} set {step} running")
    for i, (a, p) in enumerate(zip(agents, prompts), start=2):
        out.append(f"{i}. {agent_line(project, a, p)}")
    out.append(f"{len(agents) + 2}. After that: {after}  (VERIFY, EVIDENCE GATE and CHECKPOINT are "
               "sections of SKILL.md; follow them as written.)")
    out.append(f"{len(agents) + 3}. Then run this script again.")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        t = Tracker(cfg)
        if not t.status_path.exists():
            print(f"{a.project} has not started. 1. Run python scripts/doctor.py and fix any FAIL line. "
                  "2. Follow the 'start' command in SKILL.md: it asks the reviewer for brand, product, price, "
                  "target CPA, budget and region, proposes the product category, then runs "
                  f"python scripts/record_approval.py --project {a.project} init")
            return 0
        print(f"(Python on this machine: {sys.executable}. Use it wherever a command below says python.)")
        print("\n".join(plan(a.project, t.load_status(), run_order())))
        return 0
    except WorkflowError as e:
        print(f"next_step: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
