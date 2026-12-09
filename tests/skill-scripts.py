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

    def write_claude_stub(self, stub_bin: pathlib.Path, record: pathlib.Path) -> None:
        stub_bin.mkdir()
        claude = stub_bin / "claude"
        claude.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            "state = os.environ['XDG_STATE_HOME']\n"
            f"json.dump({{'path': os.environ['PATH'], 'state': state, 'state_exists': os.path.isdir(state), 'cwd': os.getcwd(), 'arguments': sys.argv[1:]}}, open({str(record)!r}, 'w'))\n"
            "print(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'Bash', 'input': {'command': 'sleep 30'}}]}}))\n"
            "print(json.dumps({'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': 'Run the wait with run_in_background'}]}}))\n"
            "print(json.dumps({'type': 'system', 'subtype': 'hook_response', 'hook_name': 'SessionStart:startup', 'outcome': 'error', 'stderr': 'node missing'}))\n"
            "print(json.dumps({'type': 'system', 'subtype': 'hook_response', 'hook_name': 'Stop', 'outcome': 'success', 'stderr': 'quiet hook'}))\n"
            "print(json.dumps({'type': 'system', 'subtype': 'thinking_tokens', 'estimated_tokens': 50}))\n"
        )
        claude.chmod(0o755)

    def test_verify_hook_keeps_the_caller_path_and_isolates_state(self) -> None:
        script = SKILLS_ROOT / "verify" / "scripts" / "verify-hook.py"
        stub_bin = self.tmp / "bin"
        tools_bin = self.tmp / "tools"
        record = self.tmp / "record.json"
        settings = self.tmp / "settings.json"
        self.write_claude_stub(stub_bin, record)
        tools_bin.mkdir()
        settings.write_text("{}\n")
        caller_path = os.pathsep.join([str(stub_bin), str(tools_bin), os.environ["PATH"]])
        caller_state = self.tmp / "caller-state"

        passed = run(
            ["python3", str(script), "--settings", str(settings), "--expect-output", "run_in_background", "--", "Run sleep 30"],
            cwd=self.tmp,
            env={"PATH": caller_path, "XDG_STATE_HOME": str(caller_state)},
        )
        self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
        self.assertIn("sleep 30", passed.stdout)
        self.assertIn("SessionStart:startup error: node missing", passed.stdout)
        self.assertNotIn("quiet hook", passed.stdout)
        self.assertNotIn("thinking_tokens", passed.stdout)
        received = json.loads(record.read_text())
        self.assertEqual(received["path"], caller_path)
        self.assertTrue(received["state_exists"])
        self.assertNotEqual(received["state"], str(caller_state))
        self.assertFalse(os.path.exists(received["state"]))
        self.assertFalse(os.path.exists(received["cwd"]))
        self.assertEqual(received["arguments"][-1], "Run sleep 30")
        self.assertIn(str(settings), received["arguments"])
        self.assertFalse(caller_state.exists())

        missing = run(
            ["python3", str(script), "--settings", str(settings), "--expect-output", "permissionDecision", "--", "Run sleep 30"],
            cwd=self.tmp,
            env={"PATH": caller_path},
        )
        self.assertEqual(missing.returncode, 1)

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

        diff_script = SKILLS_ROOT / "review-code" / "scripts" / "diff-context.py"
        diff_res = run(["python3", str(diff_script), "main"], cwd=repo)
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
