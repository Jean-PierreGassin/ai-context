#!/usr/bin/env python3
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "resources" / "payload" / ".agents" / "skills" / "review-code" / "scripts" / "attribute-findings.py"
FIXTURE = REPO_ROOT / "evals" / "skills" / "review-code" / "fixtures" / "improves-pre-existing-issue"
ROUNDED_LINE_TOTAL = 'round(item["price"] * item["quantity"], 2)'
VALUE_TEST = "import unittest\n\nimport app\n\n\nclass AppTest(unittest.TestCase):\n    def test_value(self):\n        self.assertEqual(app.VALUE, 2)\n"
RUN_VALUE_TEST = "python3 -m unittest tests/test_app.py"


def git(repo: pathlib.Path, *arguments: str) -> str:
    return subprocess.run(["git", *arguments], cwd=repo, check=True, capture_output=True, text=True).stdout


def write(repo: pathlib.Path, files: dict[str, str]) -> None:
    for path, content in files.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)


def finding(file: str, line: int, snippet: str, **extra: str) -> dict[str, object]:
    return {
        "file": file,
        "line": line,
        "snippet": snippet,
        "problem": "problem",
        "failure": "failure",
        "rule": "rule",
        "confidence": "confirmed",
        **extra,
    }


class AttributeFindingsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="attribute-findings-test-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-b", "main")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "user.email", "test@example.com")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def commit_base(self, files: dict[str, str]) -> None:
        write(self.repo, files)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "base")
        git(self.repo, "checkout", "-b", "feature")

    def commit_head(self, files: dict[str, str]) -> None:
        write(self.repo, files)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-m", "head")

    def attribute(self, findings: list[dict[str, object]]) -> dict[str, list[dict[str, object]]]:
        completed = subprocess.run(
            ["python3", str(SCRIPT), "main"],
            cwd=self.repo,
            input=json.dumps(findings),
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

        return json.loads(completed.stdout)

    def attributions(self, report: dict[str, list[dict[str, object]]]) -> dict[str, str]:
        groups = ("findings", "not_caused_by_this_change", "improvements", "unverified")

        return {f"{item['file']}:{item['line']}": item["attribution"] for group in groups for item in report[group]}

    def test_added_lines_with_a_new_problem_are_introduced(self) -> None:
        self.commit_base({"app.py": "VALUE = 1\n"})
        self.commit_head({"app.py": "VALUE = 1\nSECRET = \"hunter2\"\n", "new.py": "eval(source)\n"})
        write(self.repo, {"untracked.py": "exec(source)\n"})

        report = self.attribute([
            finding("app.py", 2, 'SECRET = "hunter2"'),
            finding("new.py", 1, "eval(source)"),
            finding("untracked.py", 1, "exec(source)"),
        ])

        self.assertEqual(
            self.attributions(report),
            {"app.py:2": "introduced", "new.py:1": "introduced", "untracked.py:1": "introduced"},
        )
        self.assertEqual(len(report["findings"]), 3)

    def test_untouched_problem_in_a_touched_file_is_pre_existing(self) -> None:
        self.commit_base({"app.py": "result = eval(user_input)\nVALUE = 1\n"})
        self.commit_head({"app.py": "result = eval(user_input)\nVALUE = 2\n"})

        report = self.attribute([finding("app.py", 1, "eval(user_input)")])

        self.assertEqual(report["findings"], [])
        self.assertEqual(self.attributions(report), {"app.py:1": "pre-existing"})

    def test_reducing_three_occurrences_to_one_is_an_improvement(self) -> None:
        self.commit_base({"orders.py": (FIXTURE / "base" / "orders.py").read_text()})
        self.commit_head({"orders.py": (FIXTURE / "head" / "orders.py").read_text()})

        report = self.attribute([finding("orders.py", 5, ROUNDED_LINE_TOTAL)])

        self.assertEqual(report["findings"], [])
        self.assertEqual(self.attributions(report), {"orders.py:5": "improved"})
        self.assertEqual(report["improvements"][0]["evidence"], {"base_count": 3, "head_count": 1, "on_added_line": True})

    def test_deleting_a_file_that_held_the_problem_is_an_improvement(self) -> None:
        self.commit_base({"a.py": "eval(source)\n", "b.py": "eval(source)\n"})
        git(self.repo, "rm", "-q", "b.py")
        git(self.repo, "commit", "-m", "head")

        report = self.attribute([finding("a.py", 1, "eval(source)")])

        self.assertEqual(self.attributions(report), {"a.py:1": "improved"})

    def test_renamed_file_keeps_its_old_code_pre_existing(self) -> None:
        body = "".join(f"def step_{number}():\n    return {number}\n\n" for number in range(10))
        self.commit_base({"old_name.py": f"result = eval(data)\n{body}"})
        git(self.repo, "mv", "old_name.py", "new_name.py")
        self.commit_head({"new_name.py": f"result = eval(data)\n{body}exec(code)\n"})

        report = self.attribute([
            finding("new_name.py", 1, "eval(data)"),
            finding("new_name.py", 32, "exec(code)"),
        ])

        self.assertEqual(self.attributions(report), {"new_name.py:1": "pre-existing", "new_name.py:32": "introduced"})

    def test_reproduction_that_fails_on_base_too_is_pre_existing(self) -> None:
        self.commit_base({"app.py": "VALUE = 1\n", "tests/test_app.py": VALUE_TEST})
        self.commit_head({"app.py": "VALUE = 1\nOTHER = 3\n"})
        marker = self.tmp / "unsafe-command-ran"

        report = self.attribute([
            finding("app.py", 2, "OTHER = 3", reproduction=RUN_VALUE_TEST),
            finding("app.py", 2, "OTHER = 3", reproduction=f"{RUN_VALUE_TEST}; touch {marker}"),
        ])

        reproduced, unsafe = report["not_caused_by_this_change"], report["findings"]
        self.assertEqual([item["reproduction_result"] for item in reproduced], ["fails on base too"])
        self.assertEqual([item["reproduction_result"] for item in unsafe], ["unverified: not a test command"])
        self.assertEqual(unsafe[0]["attribution"], "introduced")
        self.assertFalse(marker.exists())
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_reproduction_that_passes_on_base_is_introduced(self) -> None:
        self.commit_base({"app.py": "VALUE = 2\n"})
        self.commit_head({"app.py": "OFFSET = 1\nVALUE = 2 + OFFSET\n", "tests/test_app.py": VALUE_TEST})

        report = self.attribute([finding("app.py", 2, "VALUE = 2", reproduction=RUN_VALUE_TEST)])

        self.assertEqual(report["findings"][0]["reproduction_result"], "passes on base")
        self.assertEqual(report["findings"][0]["attribution"], "introduced")


if __name__ == "__main__":
    unittest.main()
