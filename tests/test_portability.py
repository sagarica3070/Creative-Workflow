"""The workflow must run the same in any agent and on any machine with Python 3.10+ (report_rules 36)."""
import io
import tokenize
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE = sorted((ROOT / "scripts").glob("*.py")) + sorted((ROOT / "tests").glob("*.py"))


def newer_than_310(src):
    """Syntax only Python 3.12+ accepts inside f-strings: the outer quote reused, a backslash, a comment."""
    out, stack = [], []
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        if t.type == getattr(tokenize, "FSTRING_START", -1):
            q = t.string.lstrip("rfbuRFBU")
            if stack and q[0] == stack[-1][0] and len(q) < 3:
                out.append(t.start[0])
            stack.append(q[0])
        elif t.type == getattr(tokenize, "FSTRING_END", -2):
            stack.pop()
        elif stack and t.type == tokenize.STRING and (t.string.lstrip("rfbuRFBU")[0] == stack[-1] or "\\" in t.string):
            out.append(t.start[0])
        elif stack and t.type == tokenize.COMMENT:
            out.append(t.start[0])
        elif stack and t.type != getattr(tokenize, "FSTRING_MIDDLE", -3) and "\\" in t.string:
            out.append(t.start[0])
    return out


class TestPortability(unittest.TestCase):
    def test_no_python_312_only_syntax(self):
        if not hasattr(tokenize, "FSTRING_START"):
            self.skipTest("older Python parses its own grammar; importing the scripts is the check there")
        bad = [f"{f.name}:{n}" for f in CODE for n in newer_than_310(f.read_text(encoding="utf-8"))]
        self.assertEqual(bad, [])

    def test_every_file_is_read_and_written_as_utf8(self):
        import ast
        bad = []
        for f in sorted((ROOT / "scripts").glob("*.py")):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                fn = node.func
                name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
                if name not in ("open", "read_text", "write_text"):
                    continue
                mode = next((a.value for a in node.args[1:2] if isinstance(a, ast.Constant)), "")
                mode = next((k.value.value for k in node.keywords if k.arg == "mode" and isinstance(k.value, ast.Constant)), mode)
                if "b" in str(mode) or any(k.arg == "encoding" for k in node.keywords):
                    continue
                if name == "write_text" and len(node.args) > 1 or name == "open" and len(node.args) > 2:
                    continue  # encoding given by position
                bad.append(f"{f.name}:{node.lineno}")
        self.assertEqual(bad, [], "pass encoding='utf-8' so Windows, macOS and Linux read files the same way")

    def test_scripts_run_with_the_same_python(self):
        """A script that starts another must use sys.executable, never 'python' or 'python3' (names differ by machine)."""
        import re
        bad = [f"{f.name}:{n}" for f in sorted((ROOT / "scripts").glob("*.py"))
               for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
               if re.search(r"subprocess\.\w+\(\s*\[\s*[\"']python3?[\"']", line)]
        self.assertEqual(bad, [])


class TestDoctor(unittest.TestCase):
    def test_reports_every_check_and_the_project_category(self):
        import sys
        sys.path.insert(0, str(ROOT / "scripts"))
        import doctor
        res = doctor.checks(project="demo-serum")
        names = [n for _, n, _ in res]
        for must in ("Python 3.10 or newer", "Workflow files present", "Can write to state/",
                     "Project demo-serum: product category"):
            self.assertIn(must, names)
        by = {n: ok for ok, n, _ in res}
        self.assertTrue(by["Python 3.10 or newer"] and by["Workflow files present"])
        self.assertTrue(by["Project demo-serum: product category"])
        self.assertFalse(dict((n, ok) for ok, n, _ in doctor.checks(project="no-such-project"))["Project no-such-project set up"])


class TestWholeRunWithoutClaude(unittest.TestCase):
    """Walk a whole run the way an agent without subagents or slash commands does: only next_step.py's
    output. Every file, script and SKILL.md section it names must exist, and nothing may need Claude."""

    CLAUDE_ONLY = (r"(?<!skills)/creative-run", r"mcp__", r"subagent_type", r"(?<![\w/])/clear\b", r"Agent tool", r"SendMessage")

    def states(self, steps):
        seq = []
        for i, step in enumerate(steps):
            base = {s: ("done" if j < i else "not_started") for j, s in enumerate(steps)}
            for status in ("not_started", "running", "awaiting_approval", "verifier_failed"):
                seq.append({"current_step": step, "steps": {**base, step: status}})
        seq.append({"current_step": "done", "steps": {s: "done" for s in steps}})
        return seq

    def test_every_instruction_resolves(self):
        import re
        import sys
        sys.path.insert(0, str(ROOT / "scripts"))
        import next_step
        from record_approval import CHECKPOINTS
        skill = (ROOT / ".claude" / "skills" / "creative-run" / "SKILL.md").read_text(encoding="utf-8")
        headings = re.findall(r"^## (\w[\w ]*)", skill, re.M)
        rows = next_step.run_order()
        for st in self.states(next_step.STEPS):
            if st["current_step"] != "done" and st["steps"][st["current_step"]] == "awaiting_approval" \
                    and not any(v[0] == st["current_step"] for v in CHECKPOINTS.values()):
                continue  # steps without a checkpoint never wait for approval
            text = "\n".join(next_step.plan("demo-serum", st, rows))
            where = f"{st['current_step']} {st['steps'].get(st['current_step'], '')}"
            for bad in self.CLAUDE_ONLY:
                self.assertIsNone(re.search(bad, text), f"{where}: {bad}")
            for agent in re.findall(r"\.claude/agents/([\w-]+)\.md", text):
                self.assertTrue((ROOT / ".claude" / "agents" / f"{agent}.md").exists(), f"{where}: {agent}")
            for script in re.findall(r"scripts/(\w+)\.py", text):
                self.assertTrue((ROOT / "scripts" / f"{script}.py").exists(), f"{where}: {script}")
            for section in ("COLLECT", "VERIFY", "EVIDENCE GATE", "Checkpoints"):
                if section.upper() in text.upper().replace("CHECKPOINT ", "CHECKPOINTS "):
                    self.assertTrue(any(h.upper().startswith(section.upper()) for h in headings), f"{where}: {section}")
            for cp in re.findall(r"approve (\w+) <", text):
                self.assertIn(cp, CHECKPOINTS, where)
            self.assertTrue(text.strip(), where)
