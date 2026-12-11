#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
import unittest

REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]
HOOKS = REPOSITORY_ROOT / "resources" / "payload" / ".agents" / "hooks"


class ChangeProofTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="ai-context-change-proof-")
        self.addCleanup(temporary.cleanup)
        self.root = pathlib.Path(temporary.name).resolve()
        self.checkout = self.root / "billing"
        self.state = self.root / "state"
        self.environment = {
            **os.environ,
            "XDG_STATE_HOME": str(self.state),
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        self.checkout.mkdir()
        self.git("init", "-q", "-b", "main")
        self.commit("README.md", "billing\n")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("switch", "-q", "-c", "rounding")
        self.commit("round.py", "print(1)\n")

    def git(self, *arguments: str) -> str:
        return subprocess.run(["git", "-C", str(self.checkout), *arguments], env=self.environment, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name: str, text: str) -> None:
        (self.checkout / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")

    def after_tool(self, tool: str, tool_input: dict[str, str], stdout: str = "", **fields: object) -> None:
        event = {"hook_event_name": "PostToolUse", "session_id": "s", "cwd": str(self.checkout), "tool_name": tool, "tool_input": tool_input, "tool_response": {"stdout": stdout}, **fields}
        ran = subprocess.run(["sh", str(HOOKS / "change-proof.sh")], input=json.dumps(event, separators=(",", ":")), env=self.environment, capture_output=True, text=True, check=False)
        self.assertEqual((ran.returncode, ran.stdout, ran.stderr), (0, "", ""))

    def proven(self) -> set[str]:
        stored = self.state / "agents" / "verify-changes" / "proofs.json"

        return set(json.loads(stored.read_text()).get(self.git("rev-parse", "HEAD"), {})) if stored.exists() else set()

    def review(self, findings: list[dict[str, str]]) -> str:
        script = REPOSITORY_ROOT / "resources" / "payload" / ".agents" / "skills" / "review-code" / "scripts" / "attribute-findings.py"
        ran = subprocess.run(["python3", str(script), "origin/main"], input=json.dumps({"findings": findings}), cwd=self.checkout, env=self.environment, capture_output=True, text=True, check=False)
        self.assertEqual(ran.returncode, 0, ran.stderr)

        return "checked\n" + ran.stdout + "\n## rounding\n"

    def test_running_the_changed_file_proves_only_the_clean_commit_it_ran_on(self) -> None:
        for command in ("cat round.py", "python3 -m pytest round.py", "git log", "curl -s https://example.com", "curl -s https://www.test.com/"):
            self.after_tool("Bash", {"command": command})

        self.assertEqual(self.proven(), set())
        (self.checkout / "round.py").write_text("print(2)\n")
        self.after_tool("Bash", {"command": "python3 round.py"})
        self.assertEqual(self.proven(), set())
        self.git("checkout", "-q", "round.py")
        self.after_tool("Bash", {"command": "python3 round.py"})
        self.assertEqual(self.proven(), {"runtime"})
        self.commit("round.py", "print(3)\n")
        self.assertEqual(self.proven(), set())

    def test_running_only_the_changed_tests_proves_nothing(self) -> None:
        (self.checkout / "tests").mkdir()
        self.commit("tests/round_check.py", "print(1)\n")

        self.after_tool("Bash", {"command": "python3 tests/round_check.py"})

        self.assertEqual(self.proven(), set())

    def test_a_request_to_the_local_app_counts_as_seeing_it_run(self) -> None:
        self.after_tool("Bash", {"command": "curl -s http://localhost:8000/invoices"})

        self.assertEqual(self.proven(), {"runtime"})

    def test_a_configured_command_counts_whatever_address_it_asks(self) -> None:
        (self.root / "config" / "agents").mkdir(parents=True)
        (self.root / "config" / "agents" / "verify-changes").write_text("evidence data-command \\bcurl .*ddev\\.site\n")

        for tool, asked in (("Bash", {"command": "curl -s https://billing.ddev.site/invoices"}), ("mcp__browser__navigate", {"url": "https://billing.ddev.site/invoices"})):
            with self.subTest(tool=tool):
                shutil.rmtree(self.state, ignore_errors=True)
                self.after_tool(tool, asked)
                self.assertEqual(self.proven(), {"runtime"})

    def test_opening_a_page_counts_only_for_the_local_app(self) -> None:
        self.after_tool("mcp__browser__navigate", {"url": "https://example.com/docs"})
        self.assertEqual(self.proven(), set())
        self.after_tool("mcp__browser__navigate", {"url": "http://localhost:8000/invoices"})
        self.assertEqual(self.proven(), {"runtime"})

    def test_a_run_that_failed_or_has_not_finished_proves_nothing(self) -> None:
        unfinished: list[object] = ["Exit code 1", {"stdout": "", "interrupted": True}, {"stdout": "", "backgroundTaskId": "b1"}]

        for response in unfinished:
            with self.subTest(response=response):
                self.after_tool("Bash", {"command": "python3 round.py"}, tool_response=response)
                self.assertEqual(self.proven(), set())

    def test_a_run_from_another_folder_counts_for_the_checkout_it_runs(self) -> None:
        for command in ("python3 " + str(self.checkout / "round.py"), str(self.checkout / "round.py") + " 1"):
            with self.subTest(command=command):
                shutil.rmtree(self.state, ignore_errors=True)
                self.after_tool("Bash", {"command": command}, cwd=str(self.root))
                self.assertEqual(self.proven(), {"runtime"})

    def test_only_an_independent_reviewer_with_nothing_left_to_fix_proves_a_review(self) -> None:
        command = {"command": "python3 ~/.agents/skills/review-code/scripts/attribute-findings.py origin/main < findings.json"}
        clean = self.review([])
        finding = {"file": "round.py", "line": 1, "snippet": "print(1)", "problem": "Prints", "failure": "Prints", "rule": "quiet", "rule_source": "goal", "confidence": "confirmed"}

        self.after_tool("Bash", command, clean)
        self.after_tool("Bash", command, clean, agent_type="general-purpose")
        misplaced = [{**finding, "snippet": "absent()"}, {**finding, "line": "1-2"}]

        for findings in ([finding], *([each] for each in misplaced)):
            self.after_tool("Bash", command, self.review(findings), agent_type="code-reviewer")

        self.assertEqual(self.proven(), set())
        self.after_tool("Bash", command, clean, agent_type="code-reviewer")
        self.assertEqual(self.proven(), {"review"})

    def test_a_review_of_uncommitted_work_proves_nothing(self) -> None:
        (self.checkout / "round.py").write_text("print(2)\n")

        self.after_tool("Bash", {"command": "python3 attribute-findings.py origin/main"}, self.review([]), agent_type="code-reviewer")

        self.assertEqual(self.proven(), set())

    def test_a_screenshot_taken_after_the_commit_proves_how_it_looks(self) -> None:
        image = self.root / "page.png"
        image.write_bytes(b"png")
        hour_ago = time.time() - 3600
        os.utime(image, (hour_ago, hour_ago))

        self.after_tool("Read", {"file_path": str(image)})
        self.after_tool("Read", {"file_path": str(self.checkout / "round.py")})
        self.assertEqual(self.proven(), set())
        os.utime(image)
        self.after_tool("Read", {"file_path": str(image)})
        self.assertEqual(self.proven(), {"visual"})

    def test_an_image_that_is_part_of_the_repository_is_no_screenshot(self) -> None:
        self.commit("logo.png", "png")

        self.after_tool("Read", {"file_path": str(self.checkout / "logo.png")})

        self.assertEqual(self.proven(), set())

    def test_passing_the_handoff_proves_the_commit_it_checked(self) -> None:
        subprocess.run(["sh", str(HOOKS / "verify-changes.sh"), "handoff"], cwd=self.checkout, env=self.environment, check=True, capture_output=True)

        self.assertEqual(self.proven(), {"handoff"})


if __name__ == "__main__":
    unittest.main()
