#!/usr/bin/env python3
"""Tests for reusable scripts shipped inside skills."""
from __future__ import annotations

import http.server
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import threading
import time
import unittest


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

    def test_handoff_state_and_lock(self) -> None:
        repo = self.tmp / "my-app"
        repo.mkdir()
        init_git_repo(repo)
        (repo / "README.md").write_text("hi\n")
        subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

        wt = self.tmp / "my-app-wt"
        subprocess.run(["git", "worktree", "add", "-b", "feat/demo", str(wt)], cwd=repo, check=True, capture_output=True)

        lock_script = SKILLS_ROOT / "handoff" / "scripts" / "handoff-finish.sh"
        lock_res = run(["bash", str(lock_script), "lock", str(wt), "ABC-1 - Demo", "sess-123"], cwd=repo)
        self.assertEqual(lock_res.returncode, 0, lock_res.stderr)

        state_script = SKILLS_ROOT / "handoff" / "scripts" / "handoff-state.py"
        state_home = self.tmp / "state"
        state_res = run(["python3", str(state_script)], cwd=wt, env={"XDG_STATE_HOME": str(state_home)})
        self.assertEqual(state_res.returncode, 0, state_res.stderr)
        self.assertIn("Branch: feat/demo @", state_res.stdout)
        self.assertIn("handoff: owned by ABC-1 - Demo; previous session sess-123 stopped", state_res.stdout)
        handoff_dir = state_home / "agents" / "handoff"
        self.assertIn(f"Handoff path: {handoff_dir / 'my-app-wt-feat-demo-'}", state_res.stdout)

        paths = set()
        for session_id in ("aaaaaaaa-1111-2222-3333-444455556666", "bbbbbbbb-1111-2222-3333-444455556666"):
            res = run(
                ["python3", str(state_script)],
                cwd=wt,
                env={"XDG_STATE_HOME": str(state_home), "CLAUDE_CODE_SESSION_ID": session_id},
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            line = next(row for row in res.stdout.splitlines() if row.startswith("Handoff path: "))
            path = pathlib.Path(line.removeprefix("Handoff path: "))
            self.assertIn(session_id[:8], path.name)
            self.assertNotIn(session_id, path.name)
            paths.add(path)
        self.assertEqual(len(paths), 2)

        handoff_dir.mkdir(parents=True)
        taken = run(["python3", str(state_script)], cwd=wt, env={"XDG_STATE_HOME": str(state_home), "CLAUDE_CODE_SESSION_ID": "sess-aaa"})
        taken_path = pathlib.Path(next(r for r in taken.stdout.splitlines() if r.startswith("Handoff path: ")).removeprefix("Handoff path: "))
        taken_path.write_text("another task's note\n")
        again = run(["python3", str(state_script)], cwd=wt, env={"XDG_STATE_HOME": str(state_home), "CLAUDE_CODE_SESSION_ID": "sess-aaa"})
        again_path = pathlib.Path(next(r for r in again.stdout.splitlines() if r.startswith("Handoff path: ")).removeprefix("Handoff path: "))
        self.assertNotEqual(again_path, taken_path)
        self.assertFalse(again_path.exists())

    def test_handoff_start_and_retire_sessions(self) -> None:
        old_full = "0ld5e55f-1111-2222-3333-444455556666"
        store = self.tmp / "agents.json"
        store.write_text(json.dumps([{"id": old_full[:8], "sessionId": old_full, "name": "ABC-1 - Demo - old", "startedAt": 0}]))
        old_proc = subprocess.Popen(["python3", "-c", "import time; time.sleep(120)", old_full], start_new_session=True)
        self.addCleanup(old_proc.kill)
        fake = self.tmp / "fake-claude"
        fake.write_text(
            """#!/usr/bin/env python3
import json, os, pathlib, subprocess, sys, time, uuid
store = pathlib.Path(os.environ["FAKE_STORE"])
rows = json.loads(store.read_text())
args = sys.argv[1:]
if args[:1] == ["agents"]:
    print(json.dumps(rows))
elif args[:1] == ["--bg"]:
    full = str(uuid.uuid4())
    name = args[args.index("--name") + 1]
    rows.append({"id": full[:8], "sessionId": full, "name": name, "startedAt": int(time.time() * 1000)})
    store.write_text(json.dumps(rows))
    pathlib.Path(os.environ["FAKE_PROMPT"]).write_text(args[-1])
    pathlib.Path(os.environ["FAKE_ARGS"]).write_text(json.dumps(args))
    subprocess.Popen(["python3", "-c", "import time; time.sleep(120)", full], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
elif args[:1] == ["rm"]:
    store.write_text(json.dumps([r for r in rows if r["id"] != args[1]]))
"""
        )
        fake.chmod(0o755)
        handoff = self.tmp / "note.md"
        handoff.write_text("continue\n")
        prompt_file = self.tmp / "prompt.txt"
        jobs = self.tmp / "jobs"
        env = {
            "HANDOFF_CLAUDE_BIN": str(fake),
            "HANDOFF_JOBS_DIR": str(jobs),
            "HANDOFF_WAIT_SECONDS": "5",
            "FAKE_STORE": str(store),
            "FAKE_PROMPT": str(prompt_file),
            "FAKE_ARGS": str(self.tmp / "args.json"),
            "HANDOFF_RETIRE_DELAY": "0",
            "CLAUDE_CODE_SESSION_ID": "",
        }
        script = SKILLS_ROOT / "handoff" / "scripts" / "handoff-finish.sh"

        started = run(["bash", str(script), "start", "ABC-1 - Demo - next", "haiku", str(handoff), old_full], cwd=self.tmp, env=env)
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertRegex(started.stdout, r"^started [0-9a-f]{8} \(ABC-1 - Demo - next\)")
        prompt = prompt_file.read_text()
        self.assertTrue(prompt.startswith(f"Read `{handoff}`"))
        self.assertIn(f"bash {script} retire 0ld5e55f", prompt)
        self.assertIn("without asking", prompt)
        self.assertIn("Start your first reply by restating the note's Last session section", prompt)
        self.assertNotIn(old_full, prompt)
        args = json.loads((self.tmp / "args.json").read_text())
        self.assertEqual(args[args.index("--permission-mode") + 1], "auto")

        retire_log = pathlib.Path(f"{handoff}.retire.log")
        for _ in range(100):
            if old_proc.poll() is not None and "retired 0ld5e55f" in (retire_log.read_text() if retire_log.exists() else ""):
                break
            time.sleep(0.1)
        self.assertIsNotNone(old_proc.poll(), "old session process still running")
        self.assertIn("retired 0ld5e55f", retire_log.read_text())
        self.assertNotIn("0ld5e55f", store.read_text())

        again = run(["bash", str(script), "retire", "0ld5e55f"], cwd=self.tmp, env=env)
        self.assertEqual(again.returncode, 0, again.stderr)

        taken = run(["bash", str(script), "start", "ABC-1 - Demo - next", "haiku", str(handoff), old_full], cwd=self.tmp, env=env)
        self.assertEqual(taken.returncode, 1)
        self.assertIn("already titled", taken.stderr)

        new_short = started.stdout.split()[1]
        full = next(r["sessionId"] for r in json.loads(store.read_text()) if r["id"] == new_short)
        (jobs / new_short).mkdir(parents=True)
        (jobs / new_short / "state.json").write_text('{"bridgeSessionId": "cse_demo", "name": "ABC-1 - Demo - next"}')

        refused = run(["bash", str(script), "retire", new_short], cwd=self.tmp, env={**env, "CLAUDE_CODE_SESSION_ID": full})
        self.assertEqual(refused.returncode, 1)
        self.assertIn("refusing", refused.stderr)

        retired = run(["bash", str(script), "retire", new_short], cwd=self.tmp, env=env)
        self.assertEqual(retired.returncode, 0, retired.stderr)
        self.assertIn(f"retired {new_short}", retired.stdout)
        self.assertIn('archive "ABC-1 - Demo - next" in the Claude app', retired.stdout)
        self.assertEqual(store.read_text(), "[]")

        store.write_text("not json")
        unreadable = run(["bash", str(script), "retire", "abcdef12"], cwd=self.tmp, env=env)
        self.assertEqual(unreadable.returncode, 1)
        self.assertIn("could not read claude agents", unreadable.stderr)
        leftover = subprocess.run(["pgrep", "-f", full], capture_output=True, text=True)
        self.assertEqual(leftover.stdout.strip(), "")

    def test_handoff_retire_removes_session_whose_worktree_is_handed_off(self) -> None:
        repo = self.tmp / "repo"
        repo.mkdir()
        init_git_repo(repo)
        subprocess.run(["git", "commit", "--allow-empty", "-m", "init"], cwd=repo, check=True, capture_output=True)
        worktree = self.tmp / "wt"
        subprocess.run(["git", "worktree", "add", "-b", "wt", str(worktree)], cwd=repo, check=True, capture_output=True)
        other = self.tmp / "other-wt"
        subprocess.run(["git", "worktree", "add", "-b", "other", str(other)], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "worktree", "lock", "--reason", "release freeze", str(other)], cwd=repo, check=True, capture_output=True)

        store = self.tmp / "agents.json"
        jobs = self.tmp / "jobs"
        sessions = {"0ld5e55f": worktree, "0th3r5e5": other}
        store.write_text(json.dumps([{"id": s, "sessionId": f"{s}-1111-2222-3333-444455556666", "name": s, "startedAt": 0} for s in sessions]))
        for short, path in sessions.items():
            (jobs / short).mkdir(parents=True)
            (jobs / short / "state.json").write_text(json.dumps({"name": short, "worktreePath": str(path), "worktreeBranch": path.name, "state": "stopped"}))
        script = SKILLS_ROOT / "handoff" / "scripts" / "handoff-finish.sh"
        lock = run(["bash", str(script), "lock", str(worktree), "ABC-1 - Demo - next", "0ld5e55f"], cwd=repo)
        self.assertEqual(lock.returncode, 0, lock.stderr)

        # Mirrors the real `claude rm`: it keeps a session whose recorded worktree is locked by something else.
        fake = self.tmp / "fake-claude"
        fake.write_text(
            """#!/usr/bin/env python3
import json, os, pathlib, subprocess, sys
store = pathlib.Path(os.environ["FAKE_STORE"])
rows = json.loads(store.read_text())
args = sys.argv[1:]
if args[:1] == ["agents"]:
    print(json.dumps(rows))
elif args[:1] == ["rm"]:
    state = json.loads((pathlib.Path(os.environ["HANDOFF_JOBS_DIR"]) / args[1] / "state.json").read_text())
    path = state.get("worktreePath")
    if path:
        listing = subprocess.run(["git", "-C", path, "worktree", "list", "--porcelain"], capture_output=True, text=True).stdout
        block = next(b for b in listing.split("\\n\\n") if b.startswith(f"worktree {os.path.realpath(path)}\\n"))
        if "\\nlocked" in block:
            print(f"kept {args[1]} — its worktree is still at {path}")
            sys.exit(1)
    store.write_text(json.dumps([r for r in rows if r["id"] != args[1]]))
"""
        )
        fake.chmod(0o755)
        env = {"HANDOFF_CLAUDE_BIN": str(fake), "HANDOFF_JOBS_DIR": str(jobs), "FAKE_STORE": str(store), "CLAUDE_CODE_SESSION_ID": ""}

        retired = run(["bash", str(script), "retire", "0ld5e55f"], cwd=self.tmp, env=env)
        self.assertEqual(retired.returncode, 0, retired.stdout + retired.stderr)
        self.assertIn("retired 0ld5e55f", retired.stdout)
        self.assertNotIn("0ld5e55f", store.read_text())
        self.assertTrue(worktree.is_dir())
        listing = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout
        self.assertIn("locked handoff: owned by ABC-1 - Demo - next", listing)

        kept = run(["bash", str(script), "retire", "0th3r5e5"], cwd=self.tmp, env=env)
        self.assertEqual(kept.returncode, 1)
        self.assertIn("0th3r5e5", store.read_text())
        self.assertEqual(json.loads((jobs / "0th3r5e5" / "state.json").read_text())["worktreePath"], str(other))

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
        subprocess.run(["git", "worktree", "lock", "--reason", "handoff", str(wt)], cwd=repo, check=True, capture_output=True)
        ok_res = run(["bash", str(safe_remove), str(wt)], cwd=self.tmp)
        self.assertEqual(ok_res.returncode, 0, ok_res.stdout + ok_res.stderr)
        self.assertFalse(wt.exists())


if __name__ == "__main__":
    unittest.main()
