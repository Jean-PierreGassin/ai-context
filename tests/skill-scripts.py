#!/usr/bin/env python3
"""Tests for reusable scripts shipped inside skills."""
from __future__ import annotations

import http.server
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

sys.dont_write_bytecode = True

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILLS_ROOT = REPO_ROOT / "resources" / "payload" / ".agents" / "skills"


def run(cmd: list[str], cwd: pathlib.Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(cmd, cwd=cwd, env=merged_env, capture_output=True, text=True)


def init_git_repo(path: pathlib.Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True, capture_output=True)


class SkillScriptsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="ai-context-skill-scripts-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_prove_tests_recognises_test_paths_by_segment(self) -> None:
        script = SKILLS_ROOT / "verify" / "scripts" / "prove-tests.py"
        specification = importlib.util.spec_from_file_location("prove_tests", script)
        prove_tests = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(prove_tests)
        test_paths = [
            "tests/test_app.py",
            "packages/api/__tests__/client.js",
            "spec/models/user_spec.rb",
            "src/Feature/PricingTest.php",
            "web/cart.spec.tsx",
            "web/cart.test.mjs",
            "lib/parse.test.cjs",
            "cmd/run_test.go",
        ]
        other_paths = ["latest/app.py", "contest/entry.py", "src/attestation.py", "docs/testing.md", "web/spectrum.ts"]

        self.assertEqual([path for path in test_paths if not prove_tests.is_test_path(path)], [])
        self.assertEqual([path for path in other_paths if prove_tests.is_test_path(path)], [])

    def test_prove_tests_passes_when_trunk_fails_and_restores_files(self) -> None:
        repo = self.tmp / "repo-prove"
        repo.mkdir()
        init_git_repo(repo)
        (repo / "app.py").write_text("VALUE = 1\n")
        (repo / "tests").mkdir()
        (repo / "tests" / "test_app.py").write_text(
            "import app\nassert app.VALUE == 2\n"
        )
        subprocess.run(["git", "add", "app.py"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "checkout", "-b", "feat/fix"], cwd=repo, check=True, capture_output=True)
        (repo / "app.py").write_text("VALUE = 2\n")

        script = SKILLS_ROOT / "verify" / "scripts" / "prove-tests.py"
        res = run(["python3", str(script), "--base", "main", "--", "python3", "tests/test_app.py"], cwd=repo)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("PASS:", res.stdout)
        self.assertEqual((repo / "app.py").read_text(), "VALUE = 2\n")

        # Now prove-tests should fail if the test still passes on trunk
        (repo / "tests" / "test_app.py").write_text("assert True\n")
        bad = run(["python3", str(script), "--base", "main", "--", "python3", "tests/test_app.py"], cwd=repo)
        self.assertEqual(bad.returncode, 1)
        self.assertEqual((repo / "app.py").read_text(), "VALUE = 2\n")

    def jira_stub(self, backlog: set[str], refusal: dict | None = None) -> tuple[http.server.HTTPServer, list[tuple[str, str, str]]]:
        posted: list[tuple[str, str, str]] = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def reply(self, status: int, body: dict | list | None) -> None:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                if body is not None:
                    self.wfile.write(json.dumps(body).encode())

            def do_GET(self) -> None:
                if self.path.startswith("/rest/agile/1.0/board?projectKeyOrId=WEB"):
                    self.reply(200, {"values": [{"id": 3, "name": "Old board"}, {"id": 4, "name": "WEB board"}]})
                    return
                if self.path.startswith("/rest/software/1.0/board/3/backlog"):
                    self.reply(400, {"errorMessages": ["The board does not support a backlog"]})
                    return
                key = self.path.split("key%3D", 1)[1].split("&", 1)[0] if "key%3D" in self.path else ""
                self.reply(200, {"isLast": True, "issues": [{"key": key}] if key in backlog else []})

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
                posted.append((self.path, body, self.headers["Authorization"]))
                if refusal:
                    self.reply(207, {"entries": [refusal]})
                    return
                backlog.clear()
                self.reply(204, None)

            def log_message(self, format: str, *args: object) -> None:
                return

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        config = self.tmp / "config" / "agents"
        config.mkdir(parents=True, exist_ok=True)
        (config / "write-ticket").write_text(f"jira-site http://127.0.0.1:{server.server_address[1]}\njira-email-command echo me@example.com\njira-token-command printf secret\n")

        return server, posted

    def to_board(self, key: str) -> subprocess.CompletedProcess[str]:
        return run(["python3", str(SKILLS_ROOT / "write-ticket" / "scripts" / "to-board.py"), key], cwd=self.tmp, env={"XDG_CONFIG_HOME": str(self.tmp / "config")})

    def test_to_board_moves_a_backlog_ticket_onto_its_board_with_the_configured_credentials(self) -> None:
        _, posted = self.jira_stub({"WEB-7"})

        moved = self.to_board("WEB-7")
        again = self.to_board("WEB-7")

        self.assertEqual((moved.returncode, moved.stdout), (0, "moved WEB-7 from the backlog onto WEB board\n"), moved.stderr)
        self.assertEqual(posted, [("/rest/agile/1.0/board/4/issue", '{"issues": ["WEB-7"]}', "Basic bWVAZXhhbXBsZS5jb206c2VjcmV0")])
        self.assertEqual((again.returncode, again.stdout), (0, "WEB-7 is in no board's backlog (checked WEB board)\n"), again.stderr)

    def test_to_board_reports_a_move_jira_refused(self) -> None:
        self.jira_stub({"WEB-7"}, {"issueKey": "WEB-7", "status": 403, "errors": ["You cannot schedule issues"]})

        refused = self.to_board("WEB-7")

        self.assertEqual((refused.returncode, refused.stdout), (1, ""))
        self.assertIn("Jira did not move WEB-7 onto WEB board: You cannot schedule issues", refused.stderr)

    def test_to_board_names_the_settings_it_needs_and_a_failing_command(self) -> None:
        missing = self.to_board("WEB-7")
        config = self.tmp / "config" / "agents"
        config.mkdir(parents=True)
        (config / "write-ticket").write_text("jira-site http://127.0.0.1:9\njira-email-command echo no such key >&2; false\njira-token-command printf secret\n")
        failing = self.to_board("WEB-7")

        self.assertEqual(missing.returncode, 1)
        self.assertIn("jira-site, jira-email-command and jira-token-command", missing.stderr)
        self.assertEqual(failing.returncode, 1)
        self.assertIn("jira-email-command failed: no such key", failing.stderr)

    def test_verify_http_checks_status_body_and_appended_logs(self) -> None:
        log_file = self.tmp / "app.log"
        log_file.write_text("INFO old error-free boot\nERROR old historical error\n")

        mode = {"emit_error": False, "status": 200}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if mode["emit_error"]:
                    with log_file.open("a") as fh:
                        fh.write("ERROR failed to render invoice\n")
                self.send_response(mode["status"])
                self.end_headers()
                self.wfile.write(b"ok-invoice-123")

            def log_message(self, format: str, *args: object) -> None:
                return

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            script = SKILLS_ROOT / "verify" / "scripts" / "verify-http.py"
            ok = run(
                [
                    "python3",
                    str(script),
                    "--url",
                    f"http://127.0.0.1:{port}/",
                    "--expect-status",
                    "200",
                    "--expect-body",
                    "invoice-123",
                    "--log-file",
                    str(log_file),
                ],
                cwd=self.tmp,
            )
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

            mode["emit_error"] = True
            bad_log = run(
                [
                    "python3",
                    str(script),
                    "--url",
                    f"http://127.0.0.1:{port}/",
                    "--log-file",
                    str(log_file),
                ],
                cwd=self.tmp,
            )
            self.assertEqual(bad_log.returncode, 1)
            self.assertIn("ERROR failed to render invoice", bad_log.stderr)

            mode["emit_error"] = False
            mode["status"] = 500
            bad_status = run(
                ["python3", str(script), "--url", f"http://127.0.0.1:{port}/", "--expect-status", "200"],
                cwd=self.tmp,
            )
            self.assertEqual(bad_status.returncode, 1)
        finally:
            server.shutdown()
            server.server_close()

    def test_verify_cli_checks_exit_and_streams(self) -> None:
        script = SKILLS_ROOT / "verify" / "scripts" / "verify-cli.py"
        ok = run(
            [
                "python3",
                str(script),
                "--expect-exit",
                "0",
                "--expect-stdout",
                "hello",
                "--forbid-stderr",
                "FATAL",
                "--",
                "python3",
                "-c",
                "print('hello world')",
            ],
            cwd=self.tmp,
        )
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

        bad = run(
            [
                "python3",
                str(script),
                "--forbid-stderr",
                "boom",
                "--",
                "python3",
                "-c",
                "import sys; sys.stderr.write('boom')",
            ],
            cwd=self.tmp,
        )
        self.assertEqual(bad.returncode, 1)

    def write_claude_stub(self) -> pathlib.Path:
        stub_bin = self.tmp / "bin"
        stub_bin.mkdir()
        claude = stub_bin / "claude"
        context = json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "Open notes.txt with Read first"}})
        events = [
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "cat notes.txt"}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "first line"}]}},
            {"type": "system", "subtype": "hook_response", "hook_name": "PostToolUse:Bash", "outcome": "success", "output": context, "stderr": ""},
            {"type": "system", "subtype": "hook_response", "hook_name": "Stop", "outcome": "success", "output": '{"systemMessage": "Checks passed"}', "stderr": "quiet hook"},
            {"type": "system", "subtype": "hook_response", "hook_name": "SessionStart:startup", "outcome": "error", "output": "", "stderr": "node missing"},
            {"type": "system", "subtype": "thinking_tokens", "estimated_tokens": 50},
        ]
        claude.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys, time\n"
            "state = os.environ['XDG_STATE_HOME']\n"
            f"json.dump({{'path': os.environ['PATH'], 'state': state, 'state_exists': os.path.isdir(state), 'cwd': os.getcwd(), 'arguments': sys.argv[1:]}}, open({str(self.tmp / 'record.json')!r}, 'w'))\n"
            "time.sleep(float(os.environ.get('STUB_SLEEP', '0')))\n"
            f"print('\\n'.join(json.dumps(event) for event in {events!r}))\n"
            "sys.exit(int(os.environ.get('STUB_EXIT', '0')))\n"
        )
        claude.chmod(0o755)
        (self.tmp / "settings.json").write_text("{}\n")

        return stub_bin

    def run_verify_hook(self, path: str, *options: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        script = SKILLS_ROOT / "verify" / "scripts" / "verify-hook.py"
        command = [sys.executable, str(script), "--settings", str(self.tmp / "settings.json"), *options, "--", "Show notes.txt"]

        return run(command, cwd=self.tmp, env={"PATH": path, **(env or {})})

    def test_verify_hook_keeps_the_caller_path_and_isolates_state(self) -> None:
        tools_bin = self.tmp / "tools"
        tools_bin.mkdir()
        caller_path = os.pathsep.join([str(self.write_claude_stub()), str(tools_bin), os.environ["PATH"]])
        caller_state = self.tmp / "caller-state"

        passed = self.run_verify_hook(caller_path, "--expect-output", "first line", env={"XDG_STATE_HOME": str(caller_state)})

        self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
        received = json.loads((self.tmp / "record.json").read_text())
        self.assertEqual(received["path"], caller_path)
        self.assertTrue(received["state_exists"])
        self.assertNotEqual(received["state"], str(caller_state))
        self.assertFalse(os.path.exists(received["state"]))
        self.assertFalse(os.path.exists(received["cwd"]))
        self.assertEqual(received["arguments"][-1], "Show notes.txt")
        self.assertIn("--include-hook-events", received["arguments"])
        self.assertFalse(caller_state.exists())

    def test_verify_hook_shows_hook_context_and_failures(self) -> None:
        path = os.pathsep.join([str(self.write_claude_stub()), os.environ["PATH"]])

        shown = self.run_verify_hook(path, "--expect-output", "Open notes.txt with Read first")

        self.assertEqual(shown.returncode, 0, shown.stdout + shown.stderr)
        self.assertIn("cat notes.txt", shown.stdout)
        self.assertIn("PostToolUse:Bash context: Open notes.txt with Read first", shown.stdout)
        self.assertIn("Stop message: Checks passed", shown.stdout)
        self.assertIn("SessionStart:startup error: node missing", shown.stdout)
        self.assertNotIn("quiet hook", shown.stdout)
        self.assertNotIn("thinking_tokens", shown.stdout)
        self.assertEqual(self.run_verify_hook(path, "--expect-output", "permissionDecision").returncode, 1)

    def test_verify_hook_reports_claude_failures(self) -> None:
        path = os.pathsep.join([str(self.write_claude_stub()), os.environ["PATH"]])
        failed = self.run_verify_hook(path, env={"STUB_EXIT": "3"})
        slow = self.run_verify_hook(path, "--timeout", "1", env={"STUB_SLEEP": "5"})
        absent = self.run_verify_hook(str(self.tmp / "empty"))

        self.assertEqual(failed.returncode, 1)
        self.assertIn("claude exited with 3", failed.stderr)
        self.assertEqual(slow.returncode, 1)
        self.assertIn("did not finish within 1 seconds", slow.stderr)
        self.assertEqual(absent.returncode, 1)
        self.assertIn("claude is not on PATH", absent.stderr)
        self.assertNotIn("Traceback", failed.stderr + slow.stderr + absent.stderr)

    def test_diff_and_pr_context(self) -> None:
        repo = self.tmp / "repo-pr"
        repo.mkdir()
        init_git_repo(repo)
        (repo / ".github").mkdir()
        (repo / ".github" / "pull_request_template.md").write_text("Template\n")
        (repo / "a.txt").write_text("one\n")
        subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "checkout", "-b", "feat/one"], cwd=repo, check=True, capture_output=True)
        (repo / "a.txt").write_text("two\n")
        subprocess.run(["git", "commit", "-am", "update a"], cwd=repo, check=True, capture_output=True)

        stub_bin = self.tmp / "stub-bin"
        stub_bin.mkdir()
        (stub_bin / "gh").write_text("#!/bin/sh\necho '[]'\n")
        (stub_bin / "gh").chmod(0o755)
        hermetic = {"PATH": f"{stub_bin}{os.pathsep}{os.environ['PATH']}", "XDG_STATE_HOME": str(self.tmp / "state")}
        diff_script = SKILLS_ROOT / "review-code" / "scripts" / "diff-context.py"
        diff_res = run(["python3", str(diff_script), "main"], cwd=repo, env=hermetic)
        self.assertEqual(diff_res.returncode, 0, diff_res.stderr)
        self.assertIn("Range: main...HEAD", diff_res.stdout)
        self.assertIn("update a", diff_res.stdout)

        pr_script = SKILLS_ROOT / "write-pr" / "scripts" / "pr-context.py"
        pr_res = run(["python3", str(pr_script), "main"], cwd=repo)
        self.assertEqual(pr_res.returncode, 0, pr_res.stderr)
        self.assertIn("Behind target: 0, Ahead: 1", pr_res.stdout)
        self.assertIn(".github/pull_request_template.md", pr_res.stdout)

    def test_review_gates_matches_path_filtered_workflows(self) -> None:
        repo = self.tmp / "repo-gates"
        workflows = repo / ".github" / "workflows"
        workflows.mkdir(parents=True)
        init_git_repo(repo)
        (workflows / "payments.yml").write_text(
            "name: Payments review\n"
            "on:\n"
            "  pull_request:\n"
            "    types: [opened]\n"
            "    paths:\n"
            "      - 'app/*/Payments/**'\n"
            "      - \"app/**/*Stripe*\"\n"
            "jobs:\n"
            "  route:\n"
            "    runs-on: ubuntu-latest\n"
        )
        (workflows / "push-only.yml").write_text(
            "on:\n"
            "  push:\n"
            "    paths:\n"
            "      - 'app/**'\n"
        )
        (workflows / "unfiltered.yml").write_text("on: pull_request\n")
        (repo / "README.md").write_text("base\n")
        subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "checkout", "-b", "feat/gates"], cwd=repo, check=True, capture_output=True)

        for path in ("app/Domain/Payments/Refund.php", "app/Billing/Deep/StripeClient.php", "app/A/B/Payments/Nested.php"):
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text("x\n")
        subprocess.run(["git", "add", "app/Domain"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "payments"], cwd=repo, check=True, capture_output=True)
        (repo / "big.txt").write_text("".join(f"{n}\n" for n in range(1200)))

        script = SKILLS_ROOT / "write-pr" / "scripts" / "review-gates.py"
        res = run(["python3", str(script), "main"], cwd=repo)
        self.assertEqual(res.returncode, 0, res.stderr)
        report = json.loads(res.stdout)

        self.assertEqual(report["lines_changed"], 1203)
        self.assertEqual(report["files_changed"], 4)
        self.assertEqual(
            report["path_gates"],
            [{
                "workflow": ".github/workflows/payments.yml",
                "name": "Payments review",
                "files": ["app/Billing/Deep/StripeClient.php", "app/Domain/Payments/Refund.php"],
            }],
        )

    def test_review_gates_reads_yaml_forms_and_target_workflows(self) -> None:
        repo = self.tmp / "repo-gates-yaml"
        workflows = repo / ".github" / "workflows"
        workflows.mkdir(parents=True)
        init_git_repo(repo)
        (workflows / "mapping.yml").write_text("on: {pull_request: {paths: ['src/**']}}\n")
        (workflows / "multiline.yml").write_text(
            "on:\n  pull_request:\n    paths: [\n      'lib/**',\n      'a,b/**'\n    ]\n"
        )
        (workflows / "split.yml").write_text(
            "on:\n  pull_request:\n    paths: ['src/**']\n  pull_request_target:\n    paths-ignore: ['docs/**', '.github/**']\n"
        )
        (workflows / "target.yml").write_text("on:\n  pull_request_target:\n    paths: ['src/**']\n")
        (workflows / "removed.yml").write_text("on:\n  pull_request:\n    paths: ['src/**']\n")
        (repo / "README.md").write_text("x\n")
        subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "checkout", "-b", "feat/yaml"], cwd=repo, check=True, capture_output=True)

        subprocess.run(["git", "rm", "-q", ".github/workflows/target.yml", ".github/workflows/removed.yml"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "remove workflows"], cwd=repo, check=True, capture_output=True)
        for path in ("src/é.py", "a,b/x.txt", "docs/guide.md"):
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text("x\n")
        (repo / "README.md").write_text("y\n")

        script = SKILLS_ROOT / "write-pr" / "scripts" / "review-gates.py"
        res = run(["python3", str(script), "main"], cwd=repo)
        self.assertEqual(res.returncode, 0, res.stderr)
        gates = {gate["workflow"].rsplit("/", 1)[1]: gate["files"] for gate in json.loads(res.stdout)["path_gates"]}

        self.assertEqual(gates.get("mapping.yml"), ["src/é.py"])
        self.assertEqual(gates.get("multiline.yml"), ["a,b/x.txt"])
        self.assertEqual(gates.get("split.yml"), ["README.md", "a,b/x.txt", "src/é.py"])
        self.assertEqual(gates.get("target.yml"), ["src/é.py"])
        self.assertNotIn("removed.yml", gates)

    def test_review_gates_reads_target_workflows_from_the_default_branch(self) -> None:
        repo = self.tmp / "repo-gates-default"
        workflows = repo / ".github" / "workflows"
        repo.mkdir()
        init_git_repo(repo)
        (repo / "README.md").write_text("x\n")
        subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "branch", "release"], cwd=repo, check=True, capture_output=True)
        workflows.mkdir(parents=True)
        (workflows / "target.yml").write_text("on:\n  pull_request_target:\n    paths: [on, 'src/**']\n")
        subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "workflow"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "update-ref", "refs/remotes/origin/main", "main"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "checkout", "-q", "-b", "feat/release", "release"], cwd=repo, check=True, capture_output=True)
        (repo / "on").write_text("x\n")

        script = SKILLS_ROOT / "write-pr" / "scripts" / "review-gates.py"
        res = run(["python3", str(script), "release"], cwd=repo)
        self.assertEqual(res.returncode, 0, res.stderr)
        gates = json.loads(res.stdout)["path_gates"]

        self.assertEqual(gates, [{"workflow": ".github/workflows/target.yml", "name": None, "files": ["on"]}])

    def test_review_gates_follows_github_filter_syntax(self) -> None:
        repo = self.tmp / "repo-gates-syntax"
        workflows = repo / ".github" / "workflows"
        workflows.mkdir(parents=True)
        init_git_repo(repo)
        (workflows / "same-indent.yml").write_text(
            "on:\n  pull_request:\n    paths:\n    - 'docs/**' # why\n"
        )
        (workflows / "flow.yml").write_text(
            "on:\n  \"pull_request\":\n    paths: ['src/**', \"!src/third/**\"] # inline\n"
        )
        (workflows / "ignore.yml").write_text(
            "on:\n  pull_request_target:\n    paths-ignore:\n      - 'docs/**'\n      - '*.md'\n"
        )
        (workflows / "classes.yml").write_text(
            "on:\n  pull_request:\n    paths:\n      - 'lib/*.[jt]s'\n      - 'colou?r.txt'\n"
        )
        (workflows / "events.yml").write_text("on: [pull_request, push]\n")
        for path in ("moved.txt", "src/third/x.js", "README.md"):
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text("x\n")
        subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "checkout", "-b", "feat/syntax"], cwd=repo, check=True, capture_output=True)

        (repo / "docs").mkdir()
        subprocess.run(["git", "mv", "moved.txt", "docs/moved.txt"], cwd=repo, check=True, capture_output=True)
        (repo / "src" / "third" / "x.js").write_text("y\n")
        (repo / "README.md").write_text("y\n")
        (repo / "lib").mkdir()
        for path in ("lib/a.ts", "lib/a.cs", "color.txt", "colouur.txt"):
            (repo / path).write_text("x\n")

        script = SKILLS_ROOT / "write-pr" / "scripts" / "review-gates.py"
        res = run(["python3", str(script), "main"], cwd=repo)
        self.assertEqual(res.returncode, 0, res.stderr)
        gates = {gate["workflow"].rsplit("/", 1)[1]: gate["files"] for gate in json.loads(res.stdout)["path_gates"]}

        self.assertEqual(gates.get("same-indent.yml"), ["docs/moved.txt"])
        self.assertNotIn("flow.yml", gates)
        self.assertEqual(gates.get("ignore.yml"), ["color.txt", "colouur.txt", "lib/a.cs", "lib/a.ts", "moved.txt", "src/third/x.js"])
        self.assertEqual(gates.get("classes.yml"), ["color.txt", "lib/a.ts"])
        self.assertNotIn("events.yml", gates)

    def test_safe_remove_worktree(self) -> None:
        repo = self.tmp / "repo-wt"
        repo.mkdir()
        init_git_repo(repo)
        (repo / "a.txt").write_text("one\n")
        subprocess.run(["git", "add", "a.txt"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

        wt = self.tmp / "wt-clean"
        subprocess.run(["git", "worktree", "add", "-b", "feat/wt", str(wt)], cwd=repo, check=True, capture_output=True)

        safe_remove = SKILLS_ROOT / "use-worktrees" / "scripts" / "safe-remove.sh"

        # Uncommitted change should refuse removal
        (wt / "dirty.txt").write_text("dirty\n")
        dirty_res = run(["bash", str(safe_remove), str(wt)], cwd=repo)
        self.assertEqual(dirty_res.returncode, 1)
        self.assertTrue(wt.exists())
        (wt / "dirty.txt").unlink()

        # Unmerged commit without upstream should refuse removal
        (wt / "a.txt").write_text("two\n")
        subprocess.run(["git", "commit", "-am", "unmerged"], cwd=wt, check=True, capture_output=True)
        unmerged_res = run(["bash", str(safe_remove), str(wt)], cwd=repo)
        self.assertEqual(unmerged_res.returncode, 1)
        self.assertTrue(wt.exists())

        # Merge into main, lock worktree, and verify safe-remove cleans it up even from outside the repo
        subprocess.run(["git", "merge", "--ff-only", "feat/wt"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "worktree", "lock", "--reason", "in use", str(wt)], cwd=repo, check=True, capture_output=True)
        ok_res = run(["bash", str(safe_remove), str(wt)], cwd=self.tmp)
        self.assertEqual(ok_res.returncode, 0, ok_res.stdout + ok_res.stderr)
        self.assertFalse(wt.exists())


if __name__ == "__main__":
    unittest.main()
