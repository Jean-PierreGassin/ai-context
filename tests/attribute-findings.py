#!/usr/bin/env python3
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import ModuleType

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "resources" / "payload" / ".agents" / "skills" / "review-code" / "scripts" / "attribute-findings.py"
FIXTURE = REPO_ROOT / "evals" / "skills" / "review-code" / "fixtures" / "improves-pre-existing-issue"
ROUNDED_LINE_TOTAL = 'round(item["price"] * item["quantity"], 2)'
VALUE_TEST = "import unittest\n\nimport app\n\n\nclass AppTest(unittest.TestCase):\n    def test_value(self):\n        self.assertEqual(app.VALUE, 2)\n"
RUN_VALUE_TEST = "python3 -m unittest tests/test_app.py"
NEW_PACKAGE_TEST = "import unittest\n\nfrom newpkg import VALUE\n\n\nclass NewPackageTest(unittest.TestCase):\n    def test_value(self):\n        self.assertEqual(VALUE, 2)\n"
TREE_TEST = "import pathlib\nimport unittest\n\n\nclass TreeTest(unittest.TestCase):\n    def test_package_is_absent(self):\n        self.assertFalse(pathlib.Path(\"newpkg\").exists())\n"
DEPENDENCY_TEST = (
    "import pathlib\nimport unittest\n\n\nclass DependencyTest(unittest.TestCase):\n    def test_writes_into_a_dependency(self):\n"
    "        library = pathlib.Path(\"deps/lib.py\")\n        library.write_text(library.read_text() + \"WRITTEN = True\\n\")\n"
    "        self.fail(\"reproduced\")\n"
)
RUN_DEPENDENCY_TEST = "python3 -m unittest tests/test_dependency.py"
UNCLONABLE = "unverified: ignored folders cannot be cloned copy-on-write here"


def snapshot(repo: pathlib.Path) -> dict[str, bytes]:
    files = {}

    for directory, names, file_names in os.walk(repo):
        names[:] = [name for name in names if name != ".git"]

        for name in file_names:
            path = pathlib.Path(directory) / name
            files[str(path.relative_to(repo))] = os.readlink(path).encode() if path.is_symlink() else path.read_bytes()

    return files


def load_script() -> ModuleType:
    specification = importlib.util.spec_from_file_location("attribute_findings", SCRIPT)
    module = importlib.util.module_from_spec(specification)
    sys.modules[specification.name] = module
    specification.loader.exec_module(module)

    return module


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
        self.commit_head({"app.py": "VALUE = 1\nSECRET = \"hunter2\"\n", "new.py": "eval(source)\n", "spaced name.py": "compile(source)\n"})
        write(self.repo, {"untracked.py": "exec(source)\n"})

        report = self.attribute([
            finding("app.py", 2, 'SECRET = "hunter2"'),
            finding("new.py", 1, "eval(source)"),
            finding("spaced name.py", 1, "compile(source)"),
            finding("untracked.py", 1, "exec(source)"),
        ])

        self.assertEqual(
            self.attributions(report),
            {"app.py:2": "introduced", "new.py:1": "introduced", "spaced name.py:1": "introduced", "untracked.py:1": "introduced"},
        )
        self.assertEqual(len(report["findings"]), 4)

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

        report = self.attribute([finding("a.py", 1, "eval(source)"), finding("b.py", 1, "eval(source)")])

        self.assertEqual(self.attributions(report), {"a.py:1": "improved", "b.py:1": "improved"})
        self.assertEqual([item["evidence"]["base_count"] for item in report["improvements"]], [2, 1])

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
        marker = self.tmp / "unsafe-command-ran"
        self.commit_base({"app.py": "VALUE = 1\n", "tests/test_app.py": VALUE_TEST})
        self.commit_head({"app.py": "VALUE = 1\nOTHER = 3\nVALUE = 1\n", "make_marker.py": f"open({str(marker)!r}, 'w')\n"})
        unsafe_commands = [
            f"{RUN_VALUE_TEST}; touch {marker}",
            f"bash -c 'touch {marker} tests/'",
            "python3 tests/../make_marker.py",
            f"python3 {self.repo / 'tests' / '..' / 'make_marker.py'}",
        ]

        report = self.attribute([
            finding("app.py", 3, "VALUE = 1", reproduction=RUN_VALUE_TEST),
            *[finding("app.py", 2, "OTHER = 3", reproduction=command) for command in unsafe_commands],
        ])

        reproduced, unsafe = report["not_caused_by_this_change"], report["findings"]
        self.assertEqual([item["reproduction_result"] for item in reproduced], ["fails on base too"])
        self.assertEqual({item["reproduction_result"] for item in unsafe}, {"unverified: not a test command"})
        self.assertEqual({item["attribution"] for item in unsafe}, {"introduced"})
        self.assertEqual(len(unsafe), len(unsafe_commands))
        self.assertFalse(marker.exists())
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_reproduction_that_passes_on_base_is_introduced(self) -> None:
        self.commit_base({"app.py": "VALUE = 2\n"})
        self.commit_head({
            "app.py": "OFFSET = 1\nVALUE = 2 + OFFSET\n",
            "tests/test_app.py": VALUE_TEST,
            "tests/check.sh": "#!/bin/sh\ngrep -qx 'VALUE = 2' app.py\n",
        })
        (self.repo / "tests" / "check.sh").chmod(0o755)
        git(self.repo, "commit", "-qam", "make the check executable")

        report = self.attribute([
            finding("app.py", 2, "VALUE = 2", reproduction=RUN_VALUE_TEST),
            finding("app.py", 2, "VALUE = 2", reproduction="./tests/check.sh"),
        ])

        self.assertEqual([item["reproduction_result"] for item in report["findings"]], ["passes on base", "passes on base"])
        self.assertEqual({item["attribution"] for item in report["findings"]}, {"introduced"})

    def test_failing_on_base_does_not_hide_code_the_branch_adds(self) -> None:
        self.commit_base({"app.py": "VALUE = 2\n"})
        self.commit_head({"newpkg/__init__.py": "VALUE = 3\n", "tests/test_new.py": NEW_PACKAGE_TEST})

        report = self.attribute([finding("newpkg/__init__.py", 1, "VALUE = 3", reproduction="python3 -m unittest tests/test_new.py")])

        self.assertEqual(report["findings"][0]["reproduction_result"], "fails on base too")
        self.assertEqual(report["findings"][0]["attribution"], "introduced")

    def test_base_checkout_never_holds_head_only_paths(self) -> None:
        self.commit_base({".gitignore": "__pycache__/\n", "app.py": "VALUE = 2\n"})
        self.commit_head({"newpkg/__init__.py": "VALUE = 3\n", "tests/test_tree.py": TREE_TEST})
        write(self.repo, {"newpkg/__pycache__/cached.txt": "cached\n"})

        report = self.attribute([finding("newpkg/__init__.py", 1, "VALUE = 3", reproduction="python3 -m unittest tests/test_tree.py")])

        self.assertEqual(report["findings"][0]["reproduction_result"], "passes on base")

    def commit_dependency_writer(self) -> list[dict[str, object]]:
        self.commit_base({".gitignore": "deps/\n", "app.py": "VALUE = 1\n"})
        self.commit_head({"app.py": "VALUE = 1\nOTHER = 3\n", "tests/test_dependency.py": DEPENDENCY_TEST})
        write(self.repo, {"deps/lib.py": "LIBRARY = 1\n"})

        return [finding("app.py", 1, "VALUE = 1", reproduction=RUN_DEPENDENCY_TEST)]

    def test_reproduction_writing_into_a_dependency_leaves_the_checkout_untouched(self) -> None:
        findings = self.commit_dependency_writer()
        before = snapshot(self.repo)

        report = self.attribute(findings)

        self.assertEqual(snapshot(self.repo), before)
        self.assertIn(report["not_caused_by_this_change"][0]["reproduction_result"], {"fails on base too", UNCLONABLE})
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)

    def test_reproduction_is_unverified_when_dependencies_cannot_be_cloned(self) -> None:
        findings_file = self.tmp / "findings.json"
        findings_file.write_text(json.dumps(self.commit_dependency_writer()))
        before = snapshot(self.repo)
        script = load_script()
        script.clone_copy_on_write = lambda source, target: False
        output = io.StringIO()
        working_directory = os.getcwd()
        os.chdir(self.repo)

        try:
            with contextlib.redirect_stdout(output):
                script.main(["main", "--findings", str(findings_file)])
        finally:
            os.chdir(working_directory)

        report = json.loads(output.getvalue())
        self.assertEqual(report["not_caused_by_this_change"][0]["reproduction_result"], UNCLONABLE)
        self.assertEqual(snapshot(self.repo), before)
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
