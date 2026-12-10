#!/usr/bin/env python3
from __future__ import annotations

import contextlib
import ctypes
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
from unittest import mock

sys.dont_write_bytecode = True
REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "resources" / "payload" / ".agents" / "skills" / "review-code" / "scripts" / "attribute-findings.py"
FIXTURE = REPO_ROOT / "evals" / "skills" / "review-code" / "fixtures" / "improves-pre-existing-issue"
GROUPS = ("findings", "not_caused_by_this_change", "improvements", "unverified", "unattributed")
ROUNDED_LINE_TOTAL = 'round(item["price"] * item["quantity"], 2)'
FILLER = "".join(f"STEP_{number} = {number}\n" for number in range(8))
VALUE_TEST = "import unittest\n\nimport app\n\n\nclass AppTest(unittest.TestCase):\n    def test_value(self):\n        self.assertEqual(app.VALUE, 2)\n"
RUN_VALUE_TEST = "python3 -m unittest tests/test_app.py"
PASSING_TEST = "import unittest\n\n\nclass PassingTest(unittest.TestCase):\n    def test_passes(self):\n        self.assertTrue(True)\n"
NEW_PACKAGE_TEST = "import unittest\n\nfrom newpkg import VALUE\n\n\nclass NewPackageTest(unittest.TestCase):\n    def test_value(self):\n        self.assertEqual(VALUE, 2)\n"
TREE_TEST = "import pathlib\nimport unittest\n\n\nclass TreeTest(unittest.TestCase):\n    def test_package_is_absent(self):\n        self.assertFalse(pathlib.Path(\"newpkg\").exists())\n"
DEPENDENCY_TEST = (
    "import pathlib\nimport unittest\n\n\nclass DependencyTest(unittest.TestCase):\n    def test_writes_into_a_dependency(self):\n"
    "        library = pathlib.Path(\"deps/lib.py\")\n        library.write_text(library.read_text() + \"WRITTEN = True\\n\")\n"
    "        self.fail(\"reproduced\")\n"
)
RUN_DEPENDENCY_TEST = "python3 -m unittest tests/test_dependency.py"
NESTED_DEPENDENCY_TEST = (
    "import pathlib\nimport unittest\n\n\nclass NestedTest(unittest.TestCase):\n    def test_reads_a_nested_dependency(self):\n"
    "        dependency = pathlib.Path(\"lib/vendor/dep.txt\")\n\n        if dependency.exists():\n            self.fail(dependency.read_text())\n"
)
GIT_PATH_REFUSING_RUNNER = (
    "#!/bin/sh\ncase \"$PWD\" in\n*/.git/*)\n    echo 'No tests found, exiting with code 1'\n    exit 1\n    ;;\nesac\n"
    "echo 'FAIL: value is wrong'\nexit 1\n"
)
UNCLONABLE = "unverified: ignored folders cannot be cloned copy-on-write here"
CLONE_NOFOLLOW = 1
DIFF_CONTEXT = SCRIPT.parent / "diff-context.py"
GH_STUB = """#!/usr/bin/env python3
import json
import os
import sys

arguments = sys.argv[1:]
responses_file = os.environ.get("GH_STUB_RESPONSES")
responses = json.loads(open(responses_file).read()) if responses_file else {}


def option(name):
    return arguments[arguments.index(name) + 1] if name in arguments else ""


cursor = next((argument.split("=", 1)[1] for argument in arguments if argument.startswith("cursor=")), "")
is_list = arguments[:2] == ["pr", "list"]
side = "--head" if "--head" in arguments else "--base"

if is_list:
    key = f"{side[2:]} {option(side)} {option('--state') or 'open'}"
elif arguments[:2] == ["pr", "view"]:
    key = f"view {arguments[2]}"
elif arguments[:2] == ["repo", "view"]:
    key = f"repo {arguments[2]}"
elif arguments[:2] == ["api", "user"]:
    key = "user"
else:
    key = f"threads {cursor}"

response = responses.get(key, {"stdout": "[]"} if is_list else {"status": 1, "stderr": "unexpected call"})
sys.stdout.write(response.get("stdout", ""))
sys.stderr.write(response.get("stderr", ""))
sys.exit(response.get("status", 0))
"""
PR_URL = "https://github.com/example/shop/pull/{}"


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
        "rule_source": "goal",
        "confidence": "confirmed",
        **extra,
    }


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


def filesystem_clones(directory: pathlib.Path) -> bool:
    source, target = directory / "clone-probe", directory / "clone-probe-copy"
    source.write_text("probe\n")

    if sys.platform == "darwin":
        cloned = ctypes.CDLL(None).clonefile(os.fsencode(source), os.fsencode(target), CLONE_NOFOLLOW) == 0
    else:
        cloned = subprocess.run(["cp", "--reflink=always", str(source), str(target)], capture_output=True).returncode == 0

    source.unlink()
    target.unlink(missing_ok=True)

    return cloned


def finished_process_id() -> int:
    process = subprocess.Popen(["python3", "-c", "pass"])
    process.wait()

    return process.pid


def pull_request(number: int, base: str, head: str, **fields: object) -> dict[str, object]:
    defaults = {"headRefOid": "", "state": "OPEN", "isCrossRepository": False}

    return {"number": number, "url": PR_URL.format(number), "baseRefName": base, "headRefName": head, **defaults, **fields}


def comment(author: str | None, body: str) -> dict[str, object]:
    return {"author": None if author is None else {"login": author}, "body": body}


def thread(identifier: str, resolved: bool, comments: list[dict[str, object]]) -> dict[str, object]:
    return {
        "id": identifier,
        "isResolved": resolved,
        "isOutdated": False,
        "path": "app.py",
        "line": 2,
        "comments": {"pageInfo": {"hasNextPage": False}, "nodes": comments},
    }


def threads_page(threads: list[dict[str, object]], next_cursor: str | None) -> dict[str, object]:
    page_info = {"hasNextPage": next_cursor is not None, "endCursor": next_cursor}
    review_threads = {"pageInfo": page_info, "nodes": threads}

    return {"stdout": json.dumps({"data": {"repository": {"pullRequest": {"reviewThreads": review_threads}}}})}


def listed(*pull_requests: dict[str, object]) -> dict[str, object]:
    return {"stdout": json.dumps(list(pull_requests))}


class AttributeFindingsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="attribute-findings-test-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.stub_bin = self.tmp / "stub-bin"
        self.stub_bin.mkdir()
        (self.stub_bin / "gh").write_text(GH_STUB)
        (self.stub_bin / "gh").chmod(0o755)
        self.state_home = self.tmp / "state"
        environment = {"XDG_STATE_HOME": str(self.state_home), "PATH": f"{self.stub_bin}{os.pathsep}{os.environ['PATH']}"}
        patched_environment = mock.patch.dict(os.environ, environment)
        patched_environment.start()
        self.addCleanup(patched_environment.stop)
        os.environ.pop("GH_STUB_RESPONSES", None)
        git(self.repo, "init", "-b", "main")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "user.email", "test@example.com")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def respond(self, responses: dict[str, dict[str, object]]) -> None:
        responses_file = self.tmp / "gh-responses.json"
        responses_file.write_text(json.dumps(responses))
        os.environ["GH_STUB_RESPONSES"] = str(responses_file)

    def head_sha(self) -> str:
        return git(self.repo, "rev-parse", "HEAD").strip()

    def diff_context(self, *arguments: str) -> str:
        completed = subprocess.run(["python3", str(DIFF_CONTEXT), "main", *arguments], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

        return completed.stdout

    def add_remote(self) -> None:
        git(self.repo, "remote", "add", "origin", "https://github.com/example/shop.git")

    def commit_stacked_part(self, overrides: dict[str, dict[str, object]] | None = None) -> None:
        self.commit_base({"app.py": "VALUE = 1\n"})
        self.add_remote()
        git(self.repo, "checkout", "-b", "part-2")
        self.commit_head({"app.py": "VALUE = 1\nSECRET = 1\n"})
        part_two = pull_request(12, "part-1", "part-2", headRefOid=self.head_sha())
        self.respond({
            "head part-2 open": listed(part_two),
            "view 12": {"stdout": json.dumps(part_two)},
            "repo github.com/example/shop": {"stdout": json.dumps({"defaultBranchRef": {"name": "main"}})},
            "head part-1 all": listed(pull_request(11, "main", "part-1"), pull_request(99, "main", "part-1", isCrossRepository=True)),
            "head main all": listed(pull_request(5, "release", "main", state="MERGED")),
            "base part-2 open": listed(pull_request(13, "part-2", "part-3"), pull_request(98, "part-2", "part-3", isCrossRepository=True)),
            "threads ": threads_page(
                [
                    thread("THREAD_A", False, [comment(None, "This column is never read"), comment("author", "Part three reads it")]),
                    thread("THREAD_RESOLVED", True, [comment("bot", "Already settled")]),
                ],
                "page-2",
            ),
            "threads page-2": threads_page([thread("THREAD_B", False, [comment("bot", "The lock is never released")])], None),
            **(overrides or {}),
        })

    def saved_context(self) -> pathlib.Path:
        return self.state_home / "agents" / "review-code" / f"{self.head_sha()}.json"

    def commit_base(self, files: dict[str, str]) -> None:
        write(self.repo, files)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "base")
        git(self.repo, "checkout", "-b", "feature")

    def commit_head(self, files: dict[str, str]) -> None:
        write(self.repo, files)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-m", "head")

    def attribute(self, findings: list[object] | dict[str, object], *arguments: str) -> dict[str, list[dict[str, object]]]:
        completed = subprocess.run(
            ["python3", str(SCRIPT), "main", *arguments],
            cwd=self.repo,
            input=json.dumps(findings),
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

        return json.loads(completed.stdout)

    def attributions(self, report: dict[str, list[dict[str, object]]]) -> dict[str, str]:
        return {f"{item['file']}:{item['line']}": item["attribution"] for group in GROUPS[:-1] for item in report[group]}

    def reproduction_results(self, report: dict[str, list[dict[str, object]]]) -> list[str]:
        return [item["reproduction_result"] for group in GROUPS[:-1] for item in report[group] if "reproduction_result" in item]

    def scratch_root(self) -> pathlib.Path:
        return self.repo.parent / f".{self.repo.name}.attribution-tmp"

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

    def test_diff_settings_do_not_change_the_attribution(self) -> None:
        self.commit_base({"app.py": f"result = eval(user_input)\n{FILLER}VALUE = 1\n"})
        self.commit_head({"app.py": f"result = eval(user_input)\n{FILLER}VALUE = 1\nSECRET = 1\n"})
        findings = [finding("app.py", 1, "eval(user_input)"), finding("app.py", 11, "SECRET = 1")]

        for setting in ("diff.noprefix", "diff.mnemonicPrefix"):
            with self.subTest(setting=setting):
                git(self.repo, "config", setting, "true")
                report = self.attribute(findings)
                git(self.repo, "config", "--unset", setting)

                self.assertEqual(self.attributions(report), {"app.py:1": "pre-existing", "app.py:11": "introduced"})

    def test_untouched_problem_in_a_touched_file_is_pre_existing(self) -> None:
        self.commit_base({"app.py": f"result = eval(user_input)\n{FILLER}VALUE = 1\n"})
        self.commit_head({"app.py": f"result = eval(user_input)\n{FILLER}VALUE = 2\n"})

        report = self.attribute([finding("app.py", 1, "eval(user_input)")])

        self.assertEqual(report["findings"], [])
        self.assertEqual(self.attributions(report), {"app.py:1": "pre-existing"})

    def test_code_next_to_a_change_is_introduced(self) -> None:
        self.commit_base({"app.py": f"{FILLER}result = eval(user_input)\nVALUE = 1\n{FILLER}"})
        self.commit_head({"app.py": f"{FILLER}result = eval(user_input)\nVALUE = 2\n{FILLER}"})

        report = self.attribute([finding("app.py", 9, "eval(user_input)")])

        self.assertEqual(self.attributions(report), {"app.py:9": "introduced"})

    def test_removing_a_guard_is_introduced_whichever_line_is_cited(self) -> None:
        self.commit_base({"purge.py": f"{FILLER}def purge(confirmed):\n    if not confirmed:\n        return\n    delete_everything()\n{FILLER}"})
        self.commit_head({"purge.py": f"{FILLER}def purge(confirmed):\n    delete_everything()\n{FILLER}"})

        report = self.attribute([
            finding("purge.py", 10, "if not confirmed:"),
            {**finding("purge.py", 10, "if not confirmed:"), "line": None},
            finding("purge.py", 10, "delete_everything()"),
        ])

        self.assertEqual([item["attribution"] for item in report["findings"]], ["introduced", "introduced", "introduced"])

    def test_reducing_three_occurrences_to_one_is_an_improvement(self) -> None:
        self.commit_base({"orders.py": (FIXTURE / "base" / "orders.py").read_text()})
        self.commit_head({"orders.py": (FIXTURE / "head" / "orders.py").read_text()})

        report = self.attribute([finding("orders.py", 5, ROUNDED_LINE_TOTAL)])

        self.assertEqual(report["findings"], [])
        self.assertEqual(self.attributions(report), {"orders.py:5": "improved"})
        evidence = report["improvements"][0]["evidence"]
        self.assertEqual((evidence["base_count"], evidence["head_count"], evidence["on_added_line"]), (3, 1, False))

    def test_a_finding_on_an_added_line_is_never_an_improvement(self) -> None:
        base = "".join(f"def step_{number}(item):\n    return {ROUNDED_LINE_TOTAL}\n\n\n" for number in range(3))
        self.commit_base({"orders.py": base})
        self.commit_head({"orders.py": f"def line_total(item):\n    return {ROUNDED_LINE_TOTAL}\n"})

        report = self.attribute([finding("orders.py", 2, ROUNDED_LINE_TOTAL)])

        self.assertEqual(self.attributions(report), {"orders.py:2": "introduced"})

    def test_counts_stay_within_the_cited_file(self) -> None:
        self.commit_base({"a.py": "eval(source)\n", "b.py": f"eval(source)\n{FILLER}eval(source)\n"})
        self.commit_head({"b.py": f"eval(source)\n{FILLER}"})

        report = self.attribute([finding("a.py", 1, "eval(source)"), finding("b.py", 1, "eval(source)")])

        self.assertEqual(self.attributions(report), {"a.py:1": "pre-existing", "b.py:1": "improved"})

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

    def test_findings_without_a_file_pass_and_malformed_ones_do_not_stop_the_batch(self) -> None:
        self.commit_base({"app.py": "VALUE = 1\n"})
        self.commit_head({"app.py": "VALUE = 1\nSECRET = 1\n"})
        branch_level = {"problem": "The branch does not ship alone", "failure": "Deploying it first breaks the client", "rule": "ship alone", "confidence": "confirmed"}

        report = self.attribute([branch_level, "not a finding", {"file": 7}, {"file": "app.py", "line": "two"}, finding("app.py", 2, "SECRET = 1")])

        self.assertEqual([item.get("problem") for item in report["findings"]], ["The branch does not ship alone", "problem"])
        self.assertEqual(report["findings"][0]["attribution"], "introduced")
        self.assertEqual(len(report["unattributed"]), 3)

    def test_reproduction_that_fails_the_same_way_on_base_is_pre_existing(self) -> None:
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

    def test_reproduction_that_fails_differently_on_base_is_unverified(self) -> None:
        self.commit_base({"app.py": "VALUE = 0\n", "tests/test_app.py": VALUE_TEST})
        self.commit_head({"app.py": "VALUE = 1\n"})

        report = self.attribute([finding("app.py", 1, "VALUE = 1", reproduction=RUN_VALUE_TEST)])

        self.assertEqual(self.reproduction_results(report), ["unverified: fails differently on base"])
        self.assertEqual(report["findings"][0]["attribution"], "introduced")

    def test_reproduction_with_a_test_new_on_the_branch_is_never_pre_existing(self) -> None:
        self.commit_base({"app.py": "VALUE = 1\n"})
        self.commit_head({"app.py": "VALUE = 1\nVALUE = 1\n", "tests/test_app.py": VALUE_TEST})

        report = self.attribute([finding("app.py", 2, "VALUE = 1", reproduction=RUN_VALUE_TEST)])

        self.assertEqual(self.reproduction_results(report), ["unverified: test file is new on this branch"])
        self.assertEqual(report["findings"][0]["attribution"], "introduced")

    def test_a_new_test_the_reproduction_does_not_run_leaves_it_comparable(self) -> None:
        self.commit_base({"app.py": "VALUE = 1\n", "tests/test_app.py": VALUE_TEST, "other/check.py": "CHECKED = True\n"})
        self.commit_head({"app.py": "VALUE = 1\nVALUE = 1\n", "tests/test_other.py": VALUE_TEST, "other/test_extra.py": VALUE_TEST})

        report = self.attribute([
            finding("app.py", 2, "VALUE = 1", reproduction=RUN_VALUE_TEST),
            finding("app.py", 2, "VALUE = 1", reproduction="python3 -m unittest discover -s tests"),
            finding("app.py", 2, "VALUE = 1", reproduction="python3 -m unittest discover -s other"),
        ])

        results = {item["reproduction"]: item["reproduction_result"] for group in GROUPS[:-1] for item in report[group]}
        self.assertEqual(
            results,
            {
                RUN_VALUE_TEST: "fails on base too",
                "python3 -m unittest discover -s tests": "unverified: test file is new on this branch",
                "python3 -m unittest discover -s other": "unverified: test file is new on this branch",
            },
        )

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

    def test_base_that_cannot_load_the_test_is_unverified(self) -> None:
        self.commit_base({"app.py": "VALUE = 2\n", "tests/test_new.py": NEW_PACKAGE_TEST})
        self.commit_head({"newpkg/__init__.py": "VALUE = 3\n"})

        report = self.attribute([finding("newpkg/__init__.py", 1, "VALUE = 3", reproduction="python3 -m unittest tests/test_new.py")])

        self.assertEqual(self.reproduction_results(report), ["unverified: base could not load the test"])
        self.assertEqual(report["findings"][0]["attribution"], "introduced")

    def test_base_checkout_never_holds_head_only_paths(self) -> None:
        self.commit_base({".gitignore": "__pycache__/\n", "app.py": "VALUE = 2\n"})
        self.commit_head({"newpkg/__init__.py": "VALUE = 3\n", "tests/test_tree.py": TREE_TEST})
        write(self.repo, {"newpkg/__pycache__/cached.txt": "cached\n"})

        report = self.attribute([finding("newpkg/__init__.py", 1, "VALUE = 3", reproduction="python3 -m unittest tests/test_tree.py")])

        self.assertEqual(report["findings"][0]["reproduction_result"], "passes on base")

    def expected_clone_result(self) -> str:
        return "fails on base too" if filesystem_clones(self.repo.parent) else UNCLONABLE

    def test_nested_ignored_folders_are_cloned_for_the_run(self) -> None:
        self.commit_base({".gitignore": "vendor/\n", "lib/code.py": "VALUE = 1\n", "app.py": "VALUE = 1\n", "tests/test_nested.py": NESTED_DEPENDENCY_TEST})
        self.commit_head({"app.py": f"VALUE = 1\n{FILLER}OTHER = 1\n"})
        write(self.repo, {"lib/vendor/dep.txt": "dependency\n"})

        report = self.attribute([finding("app.py", 1, "VALUE = 1", reproduction="python3 -m unittest tests/test_nested.py")])

        self.assertEqual(self.reproduction_results(report), [self.expected_clone_result()])

    def commit_dependency_writer(self) -> list[dict[str, object]]:
        self.commit_base({".gitignore": "deps/\n", "app.py": "VALUE = 1\n", "tests/test_dependency.py": DEPENDENCY_TEST})
        self.commit_head({"app.py": f"VALUE = 1\n{FILLER}OTHER = 3\n"})
        write(self.repo, {"deps/lib.py": "LIBRARY = 1\n"})

        return [finding("app.py", 1, "VALUE = 1", reproduction=RUN_DEPENDENCY_TEST)]

    def test_reproduction_writing_into_a_dependency_leaves_the_checkout_untouched(self) -> None:
        findings = self.commit_dependency_writer()
        before = snapshot(self.repo)

        report = self.attribute(findings)

        self.assertEqual(snapshot(self.repo), before)
        self.assertEqual(self.reproduction_results(report), [self.expected_clone_result()])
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
        self.assertEqual(self.reproduction_results(report), [UNCLONABLE])
        self.assertEqual(snapshot(self.repo), before)
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)

    def commit_git_path_refusing_runner(self) -> list[dict[str, object]]:
        self.commit_base({"app.py": "VALUE = 1\n", "tests/runner.sh": GIT_PATH_REFUSING_RUNNER})
        (self.repo / "tests" / "runner.sh").chmod(0o755)
        git(self.repo, "commit", "-qam", "make the runner executable")
        self.commit_head({"app.py": f"VALUE = 1\n{FILLER}OTHER = 1\n"})

        return [finding("app.py", 1, "VALUE = 1", reproduction="./tests/runner.sh")]

    def test_scratch_worktrees_sit_outside_git_paths_and_stale_ones_are_cleared(self) -> None:
        findings = self.commit_git_path_refusing_runner()
        stale = self.scratch_root() / f"{finished_process_id()}-crashed"
        write(stale, {"leftover.txt": "left behind\n"})

        report = self.attribute(findings)

        self.assertEqual(self.reproduction_results(report), ["fails on base too"])
        self.assertFalse(self.scratch_root().exists())
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)

    def test_reproduction_is_unverified_without_a_writable_folder_next_to_the_checkout(self) -> None:
        findings = self.commit_git_path_refusing_runner()
        self.tmp.chmod(0o555)

        try:
            report = self.attribute(findings)
        finally:
            self.tmp.chmod(0o755)

        self.assertEqual(self.reproduction_results(report), ["unverified: no writable folder next to the checkout"])
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)

    def test_missing_dependency_folders_lead_the_report(self) -> None:
        self.commit_base({
            ".gitignore": "node_modules/\n.pnp.cjs\n",
            "composer.lock": "{}\n",
            "web/package-lock.json": "{}\n",
            "tools/yarn.lock": "\n",
            "app.py": "VALUE = 1\n",
        })
        self.commit_head({"app.py": "VALUE = 1\nSECRET = 1\n"})
        write(self.repo, {"web/node_modules/.package-lock.json": "{}\n", "tools/.pnp.cjs": "\n"})

        report = self.attribute([finding("app.py", 2, "SECRET = 1")])

        self.assertEqual(next(iter(report)), "could_not_run")
        self.assertEqual(report["could_not_run"], ["vendor/ is missing for composer.lock"])
        self.assertIn("Missing dependencies:\n  vendor/ is missing for composer.lock\n", self.diff_context())

    def test_a_complete_checkout_has_nothing_it_could_not_run(self) -> None:
        self.commit_base({".gitignore": "vendor/\n", "composer.lock": "{}\n", "app.py": "VALUE = 1\n"})
        self.commit_head({"app.py": "VALUE = 1\nSECRET = 1\n"})
        write(self.repo, {"vendor/autoload.php": "<?php\n"})

        report = self.attribute([finding("app.py", 2, "SECRET = 1")])

        self.assertEqual(report["could_not_run"], [])
        self.assertNotIn("Missing dependencies", self.diff_context())

    def test_diff_context_lists_the_stack_and_unresolved_threads_and_saves_them(self) -> None:
        self.commit_stacked_part()

        for arguments in ((), ("--pr", "12")):
            with self.subTest(arguments=arguments):
                output = self.diff_context(*arguments)

                self.assertIn(f"Pull request: #12 {PR_URL.format(12)} (part-2 into part-1)", output)
                self.assertIn(f"Stack below:\n  #11 open part-1 into main {PR_URL.format(11)}\n", output)
                self.assertIn(f"Stack above:\n  #13 open part-3 into part-2 {PR_URL.format(13)}\n  #98 open part-3 into part-2 {PR_URL.format(98)}\n", output)
                self.assertIn("Unresolved review threads: 2\n  THREAD_A app.py:2\n    ghost: This column is never read\n    author: Part three reads it\n", output)
                self.assertIn("  THREAD_B app.py:2\n    bot: The lock is never released\n", output)
                self.assertNotIn("THREAD_RESOLVED", output)

        saved = json.loads(self.saved_context().read_text())
        self.assertEqual([item["number"] for item in saved["stack"]["below"]], [11])
        self.assertEqual([item["number"] for item in saved["stack"]["above"]], [13, 98])
        self.assertEqual([item["id"] for item in saved["threads"]], ["THREAD_A", "THREAD_B"])

    def test_every_unresolved_thread_needs_a_verdict(self) -> None:
        self.commit_stacked_part()
        self.diff_context()
        verdicts = [
            {"id": "THREAD_A", "verdict": "answered", "reason": "The next part of the stack reads the column"},
            {"id": "THREAD_B", "verdict": "holds", "reason": ""},
        ]

        report = self.attribute({"findings": [finding("app.py", 2, "SECRET = 1")], "threads": verdicts})

        self.assertEqual([(item["id"], item["verdict"]) for item in report["threads"]], [("THREAD_A", "answered")])
        self.assertEqual([(item["thread"], item["error"]) for item in report["unverified"]], [("THREAD_B", "no verdict with a reason")])
        self.assertEqual(report["unverified"][0]["comments"], [{"author": "bot", "body": "The lock is never released"}])

    def test_threads_are_checked_without_running_diff_context_first(self) -> None:
        self.commit_stacked_part()

        report = self.attribute([finding("app.py", 2, "SECRET = 1")])

        self.assertEqual([item["thread"] for item in report["unverified"]], ["THREAD_A", "THREAD_B"])
        self.assertTrue(self.saved_context().is_file())

    def test_head_given_as_head_still_finds_the_branch_pull_request(self) -> None:
        self.commit_stacked_part()

        report = self.attribute([finding("app.py", 2, "SECRET = 1")], "--head", "HEAD")

        self.assertEqual([item["thread"] for item in report["unverified"]], ["THREAD_A", "THREAD_B"])

    def test_context_saved_for_another_branch_at_the_same_commit_is_not_reused(self) -> None:
        self.commit_stacked_part()
        saved = self.saved_context()
        saved.parent.mkdir(parents=True)
        saved.write_text(json.dumps({"head_sha": self.head_sha(), "branch": "other", "pull_request": None, "stack": {"below": [], "above": []}, "threads": []}))

        report = self.attribute([finding("app.py", 2, "SECRET = 1")])

        self.assertEqual([item["thread"] for item in report["unverified"]], ["THREAD_A", "THREAD_B"])

    def test_pr_option_finds_threads_from_a_detached_checkout(self) -> None:
        self.commit_stacked_part()
        git(self.repo, "checkout", "--detach")

        without_option = self.attribute([finding("app.py", 2, "SECRET = 1")])
        with_option = self.attribute([finding("app.py", 2, "SECRET = 1")], "--pr", "12")

        self.assertEqual(without_option["unverified"], [])
        self.assertEqual([item["thread"] for item in with_option["unverified"]], ["THREAD_A", "THREAD_B"])

    def test_stack_below_shows_closed_pull_requests_and_stops_at_a_merged_one(self) -> None:
        self.commit_stacked_part({
            "head part-1 all": listed(pull_request(9, "part-0", "part-1", state="CLOSED"), pull_request(6, "part-0", "part-1", state="CLOSED")),
            "head part-0 all": listed(pull_request(8, "older", "part-0", state="MERGED")),
            "head older all": listed(pull_request(7, "main", "older")),
        })

        output = self.diff_context()

        self.assertIn(f"Stack below:\n  #9 closed part-1 into part-0 {PR_URL.format(9)}\n  #8 merged part-0 into older {PR_URL.format(8)}\n", output)
        self.assertNotIn("#7", output)
        self.assertNotIn("#6", output)

    def test_a_long_lived_base_lists_only_its_open_pull_request(self) -> None:
        releases = [pull_request(number, "main", "part-1", state="MERGED") for number in (40, 30, 20)]
        self.commit_stacked_part({"head part-1 all": listed(*releases[:1], pull_request(50, "main", "part-1"), *releases[1:])})

        output = self.diff_context()

        self.assertIn(f"Stack below:\n  #50 open part-1 into main {PR_URL.format(50)}\n", output)

        for number in (40, 30, 20):
            self.assertNotIn(f"#{number} ", output)

    def test_a_stack_lookup_that_reaches_its_limit_is_flagged(self) -> None:
        built_on_it = [pull_request(number, "part-2", f"part-3-{number}") for number in range(100, 150)]
        self.commit_stacked_part({"base part-2 open": listed(*built_on_it)})

        output = self.diff_context()

        self.assertIn("Stack lookup reached the 50 pull request limit for: base part-2\n", output)
        self.assertEqual(json.loads(self.saved_context().read_text())["stack"]["limit_reached"], ["base part-2"])

    def test_unpushed_commits_still_show_the_branch_pull_request(self) -> None:
        pushed_sha = "0" * 40
        self.commit_stacked_part({"head part-2 open": listed(pull_request(12, "part-1", "part-2", headRefOid=pushed_sha))})

        report = self.attribute([finding("app.py", 2, "SECRET = 1")])

        self.assertEqual([item["thread"] for item in report["unverified"]], ["THREAD_A", "THREAD_B"])
        self.assertIn(f"  Its head {pushed_sha} is not this checkout's HEAD {self.head_sha()}\n", self.diff_context())

    def test_a_fork_pull_request_with_the_same_branch_name_is_not_this_branch(self) -> None:
        fork = pull_request(12, "part-1", "part-2", headRefOid="0" * 40, isCrossRepository=True)
        self.commit_stacked_part({"head part-2 open": listed(fork)})

        report = self.attribute([finding("app.py", 2, "SECRET = 1")])

        self.assertEqual(report["unverified"], [])
        self.assertIn("Pull request: none for this branch", self.diff_context())

    def test_a_github_remote_on_an_alternative_host_name_is_looked_up(self) -> None:
        self.commit_base({"app.py": "VALUE = 1\n"})
        self.commit_head({"app.py": "VALUE = 1\nSECRET = 1\n"})
        git(self.repo, "remote", "add", "origin", "ssh://git@ssh.github.com:443/example/shop.git")
        self.respond({
            "head feature open": listed(pull_request(20, "main", "feature", headRefOid=self.head_sha())),
            "repo github.com/example/shop": {"stdout": json.dumps({"defaultBranchRef": {"name": "main"}})},
            "threads ": threads_page([], None),
        })

        self.assertIn(f"Pull request: #20 {PR_URL.format(20)} (feature into main)", self.diff_context())

    def test_a_remote_on_another_host_has_no_pull_request_to_look_up(self) -> None:
        self.commit_base({"app.py": "VALUE = 1\n"})
        self.commit_head({"app.py": "VALUE = 1\nSECRET = 1\n"})
        git(self.repo, "remote", "add", "origin", "git@git.example.com:team/shop.git")
        not_github = "none of the git remotes configured for this repository point to a known GitHub host."
        self.respond({"head feature open": {"status": 1, "stderr": not_github}})

        report = self.attribute([finding("app.py", 2, "SECRET = 1")])

        self.assertEqual(report["could_not_run"], [])
        self.assertIn("Pull request: none for this branch", self.diff_context())

    def test_pr_option_checks_verdicts_against_the_threads_the_reviewer_saw(self) -> None:
        self.commit_stacked_part()
        self.diff_context("--pr", "12")
        responses_file = pathlib.Path(os.environ["GH_STUB_RESPONSES"])
        later_threads = threads_page([thread("THREAD_LATER", False, [comment("bot", "Raised after the review")])], None)
        self.respond({**json.loads(responses_file.read_text()), "threads ": later_threads})
        verdicts = [{"id": identifier, "verdict": "fixed", "reason": "The branch removed it"} for identifier in ("THREAD_A", "THREAD_B")]

        report = self.attribute({"findings": [], "threads": verdicts}, "--pr", "12")

        self.assertEqual(report["unverified"], [])
        self.assertEqual([item["id"] for item in report["threads"]], ["THREAD_A", "THREAD_B"])

    def test_an_unreadable_saved_context_is_fetched_again_and_replaced_whole(self) -> None:
        self.commit_stacked_part()
        self.saved_context().parent.mkdir(parents=True)
        self.saved_context().write_text("{")

        report = self.attribute([finding("app.py", 2, "SECRET = 1")])

        self.assertEqual([item["thread"] for item in report["unverified"]], ["THREAD_A", "THREAD_B"])
        self.assertEqual(sorted(path.name for path in self.saved_context().parent.iterdir()), [self.saved_context().name])
        self.assertEqual(json.loads(self.saved_context().read_text())["pull_request"]["number"], 12)

    def test_a_short_snippet_is_evidence_only_as_a_whole_line(self) -> None:
        self.commit_base({"app.py": "VALUE = 1\n"})
        self.commit_head({"app.py": "VALUE = 1\nSECRET = 1\nRESULT = compute_total(price, quantity)\n"})

        report = self.attribute([
            finding("app.py", 2, "="),
            finding("app.py", 2, "SECRET"),
            finding("app.py", 2, "SECRET = 1"),
            finding("app.py", 3, "compute_total(price, quantity)"),
        ])

        self.assertEqual(
            [(item["snippet"], item["confidence"]) for item in report["findings"]],
            [("=", "plausible"), ("SECRET", "plausible"), ("SECRET = 1", "confirmed"), ("compute_total(price, quantity)", "confirmed")],
        )

    def test_a_failure_message_that_mentions_not_found_is_still_evidence(self) -> None:
        users_test = "import unittest\n\nimport app\n\n\nclass UsersTest(unittest.TestCase):\n    def test_user(self):\n        if \"a\" not in app.USERS:\n            self.fail(\"user not found\")\n"
        self.commit_base({"app.py": "USERS = [\"a\"]\n", "tests/test_users.py": users_test})
        self.commit_head({"app.py": "USERS = []\n"})

        report = self.attribute([finding("app.py", 1, "USERS = [\"b\"]", reproduction="python3 -m unittest tests/test_users.py")])

        self.assertEqual(self.reproduction_results(report), ["passes on base"])
        self.assertEqual(report["findings"][0]["confidence"], "confirmed")

    def test_a_test_the_head_cannot_load_is_no_evidence(self) -> None:
        broken_test = "import missing_module\n"
        self.commit_base({"app.py": "VALUE = 1\n", "tests/test_broken.py": broken_test})
        self.commit_head({"app.py": "VALUE = 1\nSECRET = 1\n", "tests/test_new_broken.py": broken_test})

        report = self.attribute([
            finding("app.py", 2, "SECRET = 2", reproduction="python3 -m unittest tests/test_broken.py"),
            finding("app.py", 2, "SECRET = 2", reproduction="python3 -m unittest tests/test_new_broken.py"),
        ])

        self.assertEqual(self.reproduction_results(report), ["unverified: head could not load the test"] * 2)
        self.assertEqual([(item["confidence"], item.get("downgraded")) for item in report["findings"]], [("plausible", "no code evidence")] * 2)

    def test_a_repository_without_a_remote_has_no_pull_request_to_look_up(self) -> None:
        self.commit_base({"app.py": "VALUE = 1\n"})
        self.commit_head({"app.py": "VALUE = 1\nSECRET = 1\n"})
        self.respond({"head feature open": {"status": 1, "stderr": "no git remotes found"}})

        report = self.attribute([finding("app.py", 2, "SECRET = 1")])

        self.assertEqual(report["could_not_run"], [])
        self.assertIn("Pull request: none for this branch", self.diff_context())

    def test_a_failed_pull_request_lookup_is_reported(self) -> None:
        self.commit_base({"app.py": "VALUE = 1\n"})
        self.commit_head({"app.py": "VALUE = 1\nSECRET = 1\n"})
        self.add_remote()
        self.respond({"head feature open": {"status": 1, "stderr": "HTTP 502"}})

        report = self.attribute([finding("app.py", 2, "SECRET = 1")])

        self.assertEqual(report["could_not_run"], ["pull request lookup: gh pr list failed: HTTP 502"])
        self.assertIn("Pull request: lookup failed: gh pr list failed: HTTP 502", self.diff_context())

    def test_a_missing_gh_is_reported(self) -> None:
        self.commit_base({"app.py": "VALUE = 1\n"})
        self.commit_head({"app.py": "VALUE = 1\nSECRET = 1\n"})
        self.add_remote()
        bare_bin = self.tmp / "bare-bin"
        bare_bin.mkdir()

        for tool in ("git", "python3"):
            (bare_bin / tool).symlink_to(shutil.which(tool))

        os.environ["PATH"] = str(bare_bin)
        report = self.attribute([finding("app.py", 2, "SECRET = 1")])

        self.assertEqual(report["could_not_run"], ["pull request lookup: gh is not installed"])

    def commit_evidence_change(self) -> None:
        self.commit_base({
            "app.py": f"VALUE = 1\n{FILLER}{FILLER}",
            "guard.py": "def purge(confirmed):\n    if not confirmed:\n        return\n    delete_everything()\n",
            "tests/test_app.py": VALUE_TEST,
            "tests/test_passing.py": PASSING_TEST,
        })
        self.commit_head({
            "app.py": f"VALUE = 1\n{FILLER}{FILLER}SECRET = 1\n",
            "guard.py": "def purge(confirmed):\n    delete_everything()\n",
        })

    def test_confirmed_needs_code_evidence(self) -> None:
        self.commit_evidence_change()
        secret_line = 18

        def labelled(problem: str, item: dict[str, object]) -> dict[str, object]:
            return {**item, "problem": problem}

        report = self.attribute([
            labelled("at the line", finding("app.py", secret_line, "SECRET = 1")),
            labelled("near the line", finding("app.py", secret_line - 3, "SECRET = 1")),
            labelled("far from the line", finding("app.py", 2, "SECRET = 1")),
            labelled("snippet absent", finding("app.py", secret_line, "SECRET = 2")),
            labelled("no snippet", {**finding("app.py", secret_line, ""), "snippet": None}),
            labelled("removed line", finding("guard.py", 2, "if not confirmed:")),
            labelled("branch level", {"failure": "failure", "rule": "rule", "rule_source": "goal", "confidence": "confirmed"}),
            labelled(
                "branch level reproduced",
                {"failure": "failure", "rule": "rule", "rule_source": "goal", "confidence": "confirmed", "reproduction": RUN_VALUE_TEST},
            ),
            labelled("reproduction passes on head", {**finding("app.py", secret_line, "SECRET = 2"), "reproduction": "python3 -m unittest tests/test_passing.py"}),
            labelled("plausible", {**finding("app.py", 2, "SECRET = 1"), "confidence": "plausible"}),
        ])

        confidences = {item["problem"]: (item["confidence"], item.get("downgraded")) for item in report["findings"] + report["not_caused_by_this_change"]}
        self.assertEqual(
            confidences,
            {
                "at the line": ("confirmed", None),
                "near the line": ("confirmed", None),
                "far from the line": ("plausible", "no code evidence"),
                "snippet absent": ("plausible", "no code evidence"),
                "no snippet": ("plausible", "no code evidence"),
                "removed line": ("confirmed", None),
                "branch level": ("plausible", "no code evidence"),
                "branch level reproduced": ("confirmed", None),
                "reproduction passes on head": ("plausible", "no code evidence"),
                "plausible": ("plausible", None),
            },
        )

    def test_confirmed_needs_a_rule_source_that_opens(self) -> None:
        self.commit_evidence_change()
        rules = self.tmp / "rules.md"
        rules.write_text("# Rules\n\n- Keep secrets out of code\n")
        secret_line = 18
        patched_environment = mock.patch.dict(os.environ, {"HOME": str(self.tmp), "RULES_HOME": str(self.tmp)})
        patched_environment.start()
        self.addCleanup(patched_environment.stop)

        def sourced(source: object) -> dict[str, object]:
            return {**finding("app.py", secret_line, "SECRET = 1"), "problem": str(source), "rule_source": source}

        report = self.attribute([
            sourced("goal"),
            sourced(f"{rules}:3"),
            sourced("~/rules.md:3"),
            sourced("$RULES_HOME/rules.md:3"),
            sourced("app.py:1"),
            sourced("rules"),
            sourced(f"{rules}:9"),
            sourced(f"{self.tmp}/missing.md:1"),
            sourced(None),
        ])

        confidences = {item["problem"]: (item["confidence"], item.get("downgraded")) for item in report["findings"]}
        self.assertEqual(
            confidences,
            {
                "goal": ("confirmed", None),
                f"{rules}:3": ("confirmed", None),
                "~/rules.md:3": ("confirmed", None),
                "$RULES_HOME/rules.md:3": ("confirmed", None),
                "app.py:1": ("confirmed", None),
                "rules": ("plausible", "rule source not cited"),
                f"{rules}:9": ("plausible", "rule source not cited"),
                f"{self.tmp}/missing.md:1": ("plausible", "rule source not cited"),
                "None": ("plausible", "rule source not cited"),
            },
        )

    def test_diff_context_lists_the_names_the_branch_adds(self) -> None:
        self.commit_base({"app.php": "<?php\n"})
        self.commit_head({
            "app.php": "<?php\nconst int RETRY_LIMIT = 3;\n$dismissedExpired = 1;\n$same = $dismissedExpired == 2;\nfunction loadTickets() {}\nclass TicketLoader {}\n",
            "page.js": "const distributionEvent = 1;\nit('records the upload', () => {});\n",
            "tool.py": "def load_rows():\n    row_count = 1\n",
        })

        output = self.diff_context()

        expected = [
            "app.php:2 RETRY_LIMIT",
            "app.php:3 dismissedExpired",
            "app.php:4 same",
            "app.php:5 loadTickets",
            "app.php:6 TicketLoader",
            "page.js:1 distributionEvent",
            "page.js:2 records the upload",
            "tool.py:1 load_rows",
            "tool.py:2 row_count",
        ]
        self.assertIn("Names added:\n" + "".join(f"  {name}\n" for name in expected), output)
        self.assertEqual(json.loads(self.saved_context().read_text())["names"], expected)

    def test_every_added_name_needs_a_verdict(self) -> None:
        self.commit_base({"app.php": "<?php\n"})
        self.commit_head({"app.php": "<?php\n$expiredUpload = 1;\n$dismissedRecent = 2;\n$openRecent = 3;\n"})
        verdicts = [
            {"name": "app.php:2 expiredUpload", "verdict": "fits", "reason": "Names the upload it holds"},
            {"name": "app.php:3 dismissedRecent", "verdict": "raised", "reason": "No noun"},
            {"name": "app.php:4 openRecent", "verdict": "fits", "reason": " "},
        ]

        report = self.attribute({"findings": [], "names": verdicts})

        self.assertEqual(
            [(item["name"], item["error"]) for item in report["unjudged_names"]],
            [("app.php:4 openRecent", "no naming verdict with a reason")],
        )

    def test_a_listed_personal_rule_is_set_aside_on_someone_elses_pull_request(self) -> None:
        rules = self.tmp / "rules.md"
        rules.write_text("# Rules\n\n- One link per line\n- Name what it holds\n")
        formatting = self.tmp / "formatting.md"
        formatting.write_text("- Brace every if\n")
        config = self.tmp / "config"
        (config / "agents").mkdir(parents=True)
        (config / "agents" / "review-code").write_text(f"# personal style\nset-aside {rules}:3\nset-aside {formatting}\n")
        os.environ["XDG_CONFIG_HOME"] = str(config)

        def sourced(source: str) -> dict[str, object]:
            return {**finding("app.py", 2, "SECRET = 1"), "problem": source, "rule_source": source}

        findings = [sourced(f"{rules}:3"), sourced(f"{formatting}:1"), sourced(f"{rules}:4"), sourced("goal")]
        self.commit_stacked_part()
        responses = json.loads(pathlib.Path(os.environ["GH_STUB_RESPONSES"]).read_text())

        for author, set_aside in (("someone", [f"{rules}:3", f"{formatting}:1"]), ("me", [])):
            with self.subTest(author=author):
                self.saved_context().unlink(missing_ok=True)
                self.respond({
                    **responses,
                    "view 12": {"stdout": json.dumps(pull_request(12, "part-1", "part-2", headRefOid=self.head_sha(), author={"login": author}))},
                    "user": {"stdout": json.dumps({"login": "me"})},
                })

                report = self.attribute(findings, "--pr", "12")

                self.assertEqual([item["problem"] for item in report["set_aside"]], set_aside)
                self.assertEqual(
                    [item["problem"] for item in report["findings"]],
                    [item["problem"] for item in findings if item["problem"] not in set_aside],
                )


if __name__ == "__main__":
    unittest.main()
