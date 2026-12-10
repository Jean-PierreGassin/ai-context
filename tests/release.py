#!/usr/bin/env python3
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from typing import NamedTuple
from unittest import mock

sys.dont_write_bytecode = True
REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "resources" / "payload" / ".agents" / "skills" / "watch-pr" / "scripts" / "release.py"
AFTER_MERGE = SCRIPT.with_name("after-merge.py")
RELEASE = types.ModuleType("release_script")
sys.modules[RELEASE.__name__] = RELEASE
exec(compile(SCRIPT.read_text(), str(SCRIPT), "exec"), RELEASE.__dict__)


class Result(NamedTuple):
    returncode: int
    stdout: str
    stderr: str


REPOSITORY = "example/app"
SHA = "0123456789abcdef0123456789abcdef01234567"
SHORT_SHA = SHA[:7]
WORKFLOW = "11111111-2222-3333-4444-555555555555"
OTHER_WORKFLOW = "66666666-7777-8888-9999-000000000000"
HOLD_ID = "aaaaaaaa-0000-0000-0000-000000000001"
STAGING_HOLD_ID = "aaaaaaaa-0000-0000-0000-000000000002"
BUILD_ID = "aaaaaaaa-0000-0000-0000-000000000003"
WEB_ID = "aaaaaaaa-0000-0000-0000-000000000004"
WORKER_ID = "aaaaaaaa-0000-0000-0000-000000000005"
SETTINGS = "# release settings\nexample/other circleci approve=ship\nexample/app circleci approve=deploy never=deploy-staging  # production\n"
PIPELINE = "bbbbbbbb-0000-0000-0000-000000000001"
OTHER_PIPELINE = "bbbbbbbb-0000-0000-0000-000000000002"
JOBS_PATH = "api/v2/workflow/" + WORKFLOW + "/job"
APPROVE_PATH = "api/v2/workflow/" + WORKFLOW + "/approve/" + HOLD_ID
OTHER_JOBS_PATH = "api/v2/workflow/" + OTHER_WORKFLOW + "/job"
OTHER_APPROVE_PATH = "api/v2/workflow/" + OTHER_WORKFLOW + "/approve/" + HOLD_ID

STUB = """#!/usr/bin/env python3
import json
import os
import pathlib
import sys

name = os.path.basename(sys.argv[0])
directory = pathlib.Path(os.environ["RELEASE_STUB_DIRECTORY"])
with open(directory / "calls.log", "a") as log:
    log.write(json.dumps([name, *sys.argv[1:]]) + "\\n")
tokens = sorted(key for key in os.environ if key.startswith("CIRCLE") and "TOKEN" in key)
if tokens:
    (directory / (name + "-tokens.log")).write_text(" ".join(tokens))
path = sys.argv[2] if len(sys.argv) > 2 else ""
responses = json.loads((directory / (name + ".json")).read_text()).get(path)
if responses is None:
    sys.stderr.write("stub: no response for " + path + "\\n")
    sys.exit(4)
counter = directory / (name + "-" + "".join(c if c.isalnum() else "-" for c in path) + ".count")
served = int(counter.read_text()) if counter.exists() else 0
counter.write_text(str(served + 1))
response = responses[min(served, len(responses) - 1)]
sys.stdout.write(response if isinstance(response, str) else json.dumps(response))
"""


def job(job_id: str, name: str, status: str, kind: str = "build", dependencies: tuple[str, ...] = ()) -> dict[str, object]:
    item: dict[str, object] = {"id": job_id, "name": name, "status": status, "type": kind, "dependencies": list(dependencies), "project_slug": "gh/" + REPOSITORY}

    if kind == "approval":
        item["approval_request_id"] = job_id

    return item


def jobs(hold: str, web: str = "blocked", worker: str = "blocked", staging: str = "on_hold") -> dict[str, object]:
    return {
        "items": [
            job(BUILD_ID, "build", "success"),
            job(STAGING_HOLD_ID, "deploy-staging", staging, "approval", (BUILD_ID,)),
            job(HOLD_ID, "deploy", hold, "approval", (BUILD_ID,)),
            job(WEB_ID, "deploy-web", web, dependencies=(HOLD_ID,)),
            job(WORKER_ID, "deploy-worker", worker, dependencies=(WEB_ID,)),
        ],
        "next_page_token": None,
    }


def workflow(workflow_id: str, pipeline_id: str, created_at: str, branch: str = "main", revision: str = SHA) -> dict[str, list[object]]:
    return {
        "api/v2/workflow/" + workflow_id: [{"id": workflow_id, "pipeline_id": pipeline_id, "created_at": created_at, "status": "on_hold"}],
        "api/v2/pipeline/" + pipeline_id: [{"id": pipeline_id, "vcs": {"branch": branch, "revision": revision}}],
    }


def github(status: str = "behind") -> dict[str, list[str]]:
    return {
        "repos/" + REPOSITORY: ["main\n"],
        "repos/" + REPOSITORY + "/commits/" + SHORT_SHA: [SHA + "\n"],
        "repos/" + REPOSITORY + "/compare/main..." + SHA: [status + "\n"],
        "repos/" + REPOSITORY + "/commits/" + SHA + "/statuses": ["https://app.circleci.com/workflow/" + WORKFLOW + "/job/" + BUILD_ID + "\nhttps://ci.example.com/build/1\n"],
        "repos/" + REPOSITORY + "/commits/" + SHA + "/check-runs": ["https://app.circleci.com/workflow/" + WORKFLOW + "?utm_source=github-checks-link\n" + json.dumps({"workflow-id": WORKFLOW}) + "\n"],
    }


class ReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="ai-context-release-test-"))
        self.stubs = self.root / "stubs"
        self.bin = self.root / "bin"
        self.config = self.root / "config"
        self.stubs.mkdir()
        self.bin.mkdir()
        (self.config / "agents").mkdir(parents=True)
        (self.config / "agents" / "release").write_text(SETTINGS)

        for name in ("gh", "circleci"):
            (self.bin / name).write_text(STUB)
            (self.bin / name).chmod(0o755)

        self.serve(github(), {JOBS_PATH: [jobs("on_hold")], APPROVE_PATH: [{"message": "Accepted."}]})

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def serve(self, gh_responses: dict[str, list[object]], circleci_responses: dict[str, list[object]]) -> None:
        (self.stubs / "gh.json").write_text(json.dumps(gh_responses))
        (self.stubs / "circleci.json").write_text(json.dumps({**workflow(WORKFLOW, PIPELINE, "2026-01-01T10:00:00Z"), **circleci_responses}))

    def release(self, *arguments: str, timeout: float = 30) -> Result:
        environment = {
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            "HOME": str(self.root),
            "XDG_CONFIG_HOME": str(self.config),
            "RELEASE_STUB_DIRECTORY": str(self.stubs),
            "CIRCLECI_CLI_TOKEN": "must-not-reach-the-cli",
            "CIRCLE_TOKEN": "must-not-reach-the-cli",
        }
        stdout, stderr = io.StringIO(), io.StringIO()

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.dict(os.environ, environment))
            stack.enter_context(mock.patch.object(RELEASE, "INTERVAL_SECONDS", 0))
            stack.enter_context(mock.patch.object(RELEASE, "TIMEOUT_SECONDS", timeout))
            stack.enter_context(contextlib.redirect_stdout(stdout))
            stack.enter_context(contextlib.redirect_stderr(stderr))
            returncode = RELEASE.main(list(arguments or (REPOSITORY, SHORT_SHA)))

        return Result(returncode, stdout.getvalue(), stderr.getvalue())

    def test_the_script_takes_only_a_repository_and_a_commit(self) -> None:
        result = subprocess.run(["python3", "-I", "-B", str(SCRIPT), REPOSITORY, SHORT_SHA, "--timeout", "1"], capture_output=True, text=True, timeout=60)

        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("unrecognized arguments: --timeout 1", result.stderr)

    def test_a_commit_that_is_not_hex_is_refused(self) -> None:
        result = self.release(REPOSITORY, "release")

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("release is not a commit SHA of 7 to 40 hex characters", result.stderr)
        self.assertEqual(self.calls("gh") + self.calls("circleci"), [])

    def calls(self, name: str) -> list[list[str]]:
        log = self.stubs / "calls.log"
        lines = log.read_text().splitlines() if log.exists() else []

        return [call[1:] for call in map(json.loads, lines) if call[0] == name]

    def approvals(self) -> list[list[str]]:
        return [call for call in self.calls("circleci") if "/approve/" in call[1]]

    def test_a_commit_off_the_default_branch_is_refused(self) -> None:
        self.serve(github("diverged"), {JOBS_PATH: [jobs("on_hold")]})

        result = self.release()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("is not on main", result.stderr)
        self.assertEqual(self.calls("circleci"), [])

    def test_a_repository_without_a_settings_line_is_refused(self) -> None:
        result = self.release("example/unlisted", SHORT_SHA)

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("No release line for example/unlisted in " + str(self.config / "agents" / "release"), result.stderr)
        self.assertEqual(self.calls("gh") + self.calls("circleci"), [])

    def test_a_missing_settings_file_is_refused(self) -> None:
        (self.config / "agents" / "release").unlink()

        result = self.release()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("No release line for example/app", result.stderr)

    def test_an_approve_job_listed_under_never_is_refused(self) -> None:
        (self.config / "agents" / "release").write_text("example/app circleci approve=deploy-staging never=deploy-staging\n")

        result = self.release()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("deploy-staging is listed under never=", result.stderr)
        self.assertEqual(self.approvals(), [])

    def test_an_unknown_provider_is_refused(self) -> None:
        (self.config / "agents" / "release").write_text("example/app jenkins approve=deploy\n")

        result = self.release()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("jenkins is not a supported provider", result.stderr)

    def test_only_the_job_named_exactly_is_approved(self) -> None:
        self.serve(github(), {JOBS_PATH: [jobs("on_hold"), jobs("success", "success", "success")], APPROVE_PATH: [{"message": "Accepted."}]})

        result = self.release()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.approvals(), [["api", APPROVE_PATH, "-X", "POST"]])
        self.assertIn("deploy: approved\n", result.stdout)
        self.assertNotIn("deploy-staging", result.stdout)

    def test_the_cli_never_gets_a_token_from_the_environment(self) -> None:
        self.serve(github(), {JOBS_PATH: [jobs("on_hold"), jobs("success", "success", "success")], APPROVE_PATH: [{"message": "Accepted."}]})

        result = self.release()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotEqual(self.calls("circleci"), [])
        self.assertFalse((self.stubs / "circleci-tokens.log").exists())

    def test_a_missing_job_is_refused(self) -> None:
        (self.config / "agents" / "release").write_text("example/app circleci approve=deploy-prod\n")

        result = self.release()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("No approval job named deploy-prod", result.stderr)
        self.assertEqual(self.approvals(), [])

    def test_a_job_that_is_not_on_hold_is_refused(self) -> None:
        self.serve(github(), {JOBS_PATH: [jobs("blocked")]})

        result = self.release()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("deploy is blocked, not on hold", result.stderr)
        self.assertIn("Once it is on hold, ask the user again with exactly: Release example/app at " + SHORT_SHA + " to production?", result.stderr)
        self.assertNotIn("Run this again", result.stderr)
        self.assertEqual(self.approvals(), [])

    def test_a_build_job_with_the_approve_name_is_refused(self) -> None:
        listed = jobs("on_hold")
        listed["items"][2]["type"] = "build"
        self.serve(github(), {JOBS_PATH: [listed]})

        result = self.release()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("No approval job named deploy", result.stderr)

    def test_an_already_approved_job_is_reported_not_approved_again(self) -> None:
        self.serve(github(), {JOBS_PATH: [jobs("success", "success", "success")]})

        result = self.release()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("deploy: already approved\n", result.stdout)
        self.assertEqual(self.approvals(), [])

    def test_the_deploy_jobs_are_followed_until_they_finish(self) -> None:
        sequence = [
            jobs("on_hold"),
            jobs("on_hold"),
            jobs("success", "running"),
            jobs("success", "running"),
            jobs("success", "success", "queued"),
            jobs("success", "success", "success"),
        ]
        self.serve(github(), {JOBS_PATH: sequence, APPROVE_PATH: [{"message": "Accepted."}]})

        result = self.release()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "example/app " + SHORT_SHA + " is on main; CircleCI workflow " + WORKFLOW + ".",
                "deploy: approved",
                "deploy-web: blocked",
                "deploy-worker: blocked",
                "deploy-web: running",
                "deploy-web: success",
                "deploy-worker: queued",
                "deploy-worker: success",
                "Released example/app " + SHORT_SHA + ": deploy-web, deploy-worker succeeded.",
            ],
        )
        self.assertEqual(len(self.approvals()), 1)

    def test_a_failed_deploy_job_fails_the_release(self) -> None:
        sequence = [jobs("on_hold"), jobs("success", "failed", "not_run")]
        self.serve(github(), {JOBS_PATH: sequence, APPROVE_PATH: [{"message": "Accepted."}]})

        result = self.release()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], "Release of example/app " + SHORT_SHA + " failed: deploy-web failed, deploy-worker not_run.")

    def test_a_deploy_job_behind_another_hold_is_reported_not_approved(self) -> None:
        listed = [jobs("on_hold"), jobs("success", "success", "blocked")]

        for response in listed:
            response["items"][4]["dependencies"] = [WEB_ID, STAGING_HOLD_ID]

        self.serve(github(), {JOBS_PATH: listed, APPROVE_PATH: [{"message": "Accepted."}]})

        result = self.release()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], "Release of example/app " + SHORT_SHA + " waits on another approval: deploy-worker blocked.")
        self.assertEqual(len(self.approvals()), 1)

    def test_a_deploy_job_still_running_at_the_timeout_is_reported(self) -> None:
        self.serve(github(), {JOBS_PATH: [jobs("on_hold"), jobs("success", "running")], APPROVE_PATH: [{"message": "Accepted."}]})
        result = self.release(REPOSITORY, SHORT_SHA, timeout=0)

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("still running: deploy-web running", result.stdout.splitlines()[-1])

    def serve_two(self, first: dict[str, object], second: dict[str, object], second_created: str, second_branch: str = "main") -> None:
        responses = github()
        responses["repos/" + REPOSITORY + "/commits/" + SHA + "/check-runs"] = ["https://app.circleci.com/workflow/" + OTHER_WORKFLOW + "\n"]
        self.serve(
            responses,
            {
                JOBS_PATH: [first, jobs("success", "success", "success")],
                OTHER_JOBS_PATH: [second, jobs("success", "success", "success")],
                APPROVE_PATH: [{"message": "Accepted."}],
                OTHER_APPROVE_PATH: [{"message": "Accepted."}],
                **workflow(OTHER_WORKFLOW, OTHER_PIPELINE, second_created, second_branch),
            },
        )

    def test_an_approved_workflow_means_already_released(self) -> None:
        self.serve_two(jobs("success", "success", "success"), jobs("on_hold"), "2026-01-02T10:00:00Z")

        result = self.release()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("deploy: already approved\n", result.stdout)
        self.assertIn("CircleCI workflow " + WORKFLOW, result.stdout)
        self.assertEqual(self.approvals(), [])

    def test_a_branch_pipeline_at_the_same_sha_is_ignored(self) -> None:
        self.serve_two(jobs("on_hold"), jobs("on_hold"), "2026-01-02T10:00:00Z", "feature")

        result = self.release()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.approvals(), [["api", APPROVE_PATH, "-X", "POST"]])

    def test_a_rerun_approves_only_the_newest_hold(self) -> None:
        self.serve_two(jobs("on_hold"), jobs("on_hold"), "2026-01-02T10:00:00Z")

        result = self.release()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.approvals(), [["api", OTHER_APPROVE_PATH, "-X", "POST"]])

    def test_two_newest_holds_are_refused(self) -> None:
        self.serve_two(jobs("on_hold"), jobs("on_hold"), "2026-01-01T10:00:00Z")

        result = self.release()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("deploy is in more than one newest workflow", result.stderr)
        self.assertEqual(self.approvals(), [])

    def test_a_newer_workflow_still_building_blocks_an_older_hold(self) -> None:
        self.serve_two(jobs("on_hold"), jobs("blocked"), "2026-01-02T10:00:00Z")

        result = self.release()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("deploy is blocked, not on hold, in workflow " + OTHER_WORKFLOW, result.stderr)
        self.assertEqual(self.approvals(), [])

    def test_a_commit_without_a_workflow_is_refused(self) -> None:
        responses = github()
        responses["repos/" + REPOSITORY + "/commits/" + SHA + "/statuses"] = [""]
        responses["repos/" + REPOSITORY + "/commits/" + SHA + "/check-runs"] = ["https://ci.example.com/run/2\n"]
        self.serve(responses, {})

        result = self.release()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("No CircleCI workflow reported on " + SHORT_SHA, result.stderr)

    def test_a_repository_that_deploys_on_merge_has_nothing_to_release(self) -> None:
        (self.config / "agents" / "release").write_text(SETTINGS + "example/app-service auto\n")

        result = self.release("example/app-service", SHORT_SHA)

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("example/app-service deploys on merge, so there is nothing to release.", result.stderr)
        self.assertEqual(self.calls("gh") + self.calls("circleci"), [])

    def test_a_deploy_on_merge_line_with_options_is_refused(self) -> None:
        (self.config / "agents" / "release").write_text("example/app auto approve=deploy\n")

        result = self.release()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("The line for example/app in " + str(self.config / "agents" / "release") + " takes no options with auto", result.stderr)
        self.assertEqual(self.calls("gh") + self.calls("circleci"), [])


    def test_a_repository_released_by_tag_has_nothing_to_release(self) -> None:
        (self.config / "agents" / "release").write_text(SETTINGS + "example/ui tag\n")

        result = self.release("example/ui", SHORT_SHA)

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("example/ui releases with a version tag, so there is nothing to release.", result.stderr)
        self.assertEqual(self.calls("gh") + self.calls("circleci"), [])

class AfterMergeTests(unittest.TestCase):
    GH_STUB = """#!/usr/bin/env python3
import json
import os
import pathlib
import sys

directory = pathlib.Path(os.environ["AFTER_MERGE_STUB_DIRECTORY"])
with open(directory / "gh.log", "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
responses = json.loads((directory / "gh.json").read_text())
endpoint = sys.argv[2] if len(sys.argv) > 2 else ""
if endpoint not in responses:
    sys.stderr.write("HTTP 404: Not Found (" + endpoint + ")\\n")
    sys.exit(1)
sys.stdout.write(json.dumps(responses[endpoint]))
"""

    def setUp(self) -> None:
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="ai-context-after-merge-test-"))
        self.settings = self.root / "config" / "agents" / "release"
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text(SETTINGS + "example/app-service AUTO  # merging to main deploys it\n")
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.bin / "gh").write_text(self.GH_STUB)
        (self.bin / "circleci").write_text("#!/bin/sh\necho called >>\"$0.log\"\nexit 4\n")

        for name in ("gh", "circleci"):
            (self.bin / name).chmod(0o755)

        self.serve({})

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def serve(self, responses: dict[str, object]) -> None:
        (self.root / "gh.json").write_text(json.dumps(responses))

    def pulls(self, repository: str, commit: str, *pulls: dict[str, object]) -> dict[str, object]:
        return {"repos/" + repository + "/commits/" + commit + "/pulls": list(pulls)}

    def gh_calls(self) -> list[list[str]]:
        log = self.root / "gh.log"

        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def after_merge(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        environment = {
            **os.environ,
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            "HOME": str(self.root),
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "AFTER_MERGE_STUB_DIRECTORY": str(self.root),
        }
        result = subprocess.run(["python3", "-I", "-B", str(AFTER_MERGE), *arguments], capture_output=True, text=True, env=environment, timeout=60)
        self.assertFalse((self.bin / "circleci.log").exists(), "the next step never calls CircleCI")

        return result

    def test_a_circleci_repository_asks_the_release_question_naming_the_pull_request(self) -> None:
        self.serve(self.pulls(REPOSITORY, SHA, {"number": 12, "title": "Add the refund screen", "merge_commit_sha": SHA, "merged_at": "2026-01-01T10:00:00Z"}))

        result = self.after_merge(REPOSITORY, SHA)

        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, 'Release app #12 "Add the refund screen" to production?\n', ""))

    def test_a_repository_that_deploys_on_merge_asks_nothing_and_names_the_pull_request(self) -> None:
        self.serve(self.pulls("Example/App-Service", SHORT_SHA, {"number": 7, "title": "Retry failed webhooks", "merge_commit_sha": SHA, "merged_at": "2026-01-01T10:00:00Z"}))

        result = self.after_merge("Example/App-Service", SHORT_SHA)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'App-Service #7 "Retry failed webhooks" ships on merge; nothing to release.\n')
        self.assertNotIn("?", result.stdout)

    def test_the_merged_pull_request_whose_merge_commit_is_the_commit_is_named(self) -> None:
        self.serve(
            self.pulls(
                REPOSITORY,
                SHORT_SHA,
                {"number": 11, "title": "An open PR that contains the commit", "merge_commit_sha": "f" * 40, "merged_at": None},
                {"number": 12, "title": "Add the refund screen", "merge_commit_sha": SHA, "merged_at": "2026-01-01T10:00:00Z"},
            )
        )

        result = self.after_merge(REPOSITORY, SHORT_SHA)

        self.assertEqual(result.stdout, 'Release app #12 "Add the refund screen" to production?\n')

    def test_a_commit_without_a_pull_request_is_named_by_its_subject(self) -> None:
        self.serve({**self.pulls(REPOSITORY, SHORT_SHA), "repos/" + REPOSITORY + "/commits/" + SHORT_SHA: {"sha": SHA, "commit": {"message": "Hotfix the login redirect\n\nPushed directly."}}})

        result = self.after_merge(REPOSITORY, SHORT_SHA)

        self.assertEqual((result.returncode, result.stdout), (0, 'Release app "Hotfix the login redirect" at ' + SHORT_SHA + " to production?\n"))

    def test_a_long_title_is_shown_in_full(self) -> None:
        title = "session-name: move a tab started outside any repository into the area it starts working in"
        subject = "Hotfix the login redirect that sent people back to the old checkout page after signing in"
        self.serve(
            {
                **self.pulls(REPOSITORY, SHORT_SHA, {"number": 186, "title": title, "merge_commit_sha": SHA, "merged_at": "2026-01-01T10:00:00Z"}),
                **self.pulls(REPOSITORY, "fedcba9"),
                "repos/" + REPOSITORY + "/commits/fedcba9": {"sha": "fedcba9" + "0" * 33, "commit": {"message": subject + "\n\nPushed directly."}},
            }
        )

        self.assertEqual(self.after_merge(REPOSITORY, SHORT_SHA).stdout, 'Release app #186 "' + title + '" to production?\n')
        self.assertEqual(self.after_merge(REPOSITORY, "fedcba9").stdout, 'Release app "' + subject + '" at fedcba9 to production?\n')

    def test_a_deploy_on_merge_commit_that_cannot_be_named_is_named_by_its_sha(self) -> None:
        result = self.after_merge("example/app-service", SHORT_SHA)

        self.assertEqual((result.returncode, result.stdout), (0, "app-service " + SHORT_SHA + " ships on merge; nothing to release.\n"))

    def test_a_failed_lookup_still_gives_the_plain_line_and_says_why(self) -> None:
        result = self.after_merge(REPOSITORY, SHORT_SHA)

        self.assertEqual((result.returncode, result.stdout), (0, "Release app at " + SHORT_SHA + " to production?\n"))
        self.assertIn("Could not name the change at " + SHORT_SHA + ": gh api repos/example/app/commits/" + SHORT_SHA, result.stderr)
        self.assertIn("HTTP 404", result.stderr)

    def test_a_repository_released_by_tag_asks_nothing_and_names_the_pull_request(self) -> None:
        self.settings.write_text("example/ui Tag  # publishes on a version tag\n")
        self.serve(self.pulls("example/ui", SHORT_SHA, {"number": 9, "title": "Add the date picker", "merge_commit_sha": SHA, "merged_at": "2026-01-01T10:00:00Z"}))

        result = self.after_merge("example/ui", SHORT_SHA)

        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, 'ui #9 "Add the date picker" is merged; it ships with the next version tag.\n', ""))

    def test_an_unlisted_repository_has_no_release_configured(self) -> None:
        result = self.after_merge("example/unlisted", SHORT_SHA)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "No release configured for unlisted.\n")
        self.assertEqual(self.gh_calls(), [])

    def test_a_missing_settings_file_configures_no_release(self) -> None:
        self.settings.unlink()

        result = self.after_merge(REPOSITORY, SHORT_SHA)

        self.assertEqual((result.returncode, result.stdout), (0, "No release configured for app.\n"))

    def test_a_malformed_line_is_refused(self) -> None:
        for line, refusal in (
            ("example/app circleci\n", "needs exactly one approve=<job>"),
            ("example/app\n", "needs exactly one approve=<job>"),
            ("example/app auto approve=deploy\n", "takes no options with auto"),
            ("example/app tag approve=deploy\n", "takes no options with tag"),
            ("example/app jenkins approve=deploy\n", "jenkins is not a supported provider"),
        ):
            with self.subTest(line=line):
                self.settings.write_text(line)

                result = self.after_merge(REPOSITORY, SHORT_SHA)

                self.assertEqual((result.returncode, result.stdout), (1, ""))
                self.assertIn("Refused: ", result.stderr)
                self.assertIn(refusal, result.stderr)
                self.assertEqual(self.gh_calls(), [])

    def test_running_it_leaves_no_bytecode_in_the_skill(self) -> None:
        skill = self.root / "skill"
        skill.mkdir()
        shutil.copy(AFTER_MERGE, skill)
        shutil.copy(SCRIPT, skill)
        environment = {key: value for key, value in os.environ.items() if not key.startswith("PYTHON")}
        environment.update({"PATH": str(self.bin) + os.pathsep + os.environ["PATH"], "XDG_CONFIG_HOME": str(self.root / "config"), "AFTER_MERGE_STUB_DIRECTORY": str(self.root)})

        result = subprocess.run(["python3", str(skill / AFTER_MERGE.name), "example/unlisted", SHORT_SHA], capture_output=True, text=True, env=environment, timeout=60)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(path.name for path in skill.iterdir()), sorted([AFTER_MERGE.name, SCRIPT.name]))

    def test_a_commit_that_is_not_hex_is_refused(self) -> None:
        result = self.after_merge(REPOSITORY, "main")

        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertIn("main is not a commit SHA of 7 to 40 hex characters", result.stderr)
        self.assertEqual(self.gh_calls(), [])

if __name__ == "__main__":
    unittest.main()
