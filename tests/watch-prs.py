#!/usr/bin/env python3
"""Tests for the watch-pr skill's PR watcher, against a stubbed gh."""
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
from datetime import datetime, timezone
from unittest import mock

sys.dont_write_bytecode = True

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "resources" / "payload" / ".agents" / "skills" / "watch-pr" / "scripts" / "watch-prs.py"
START = 1_800_000_000.0
TRIGGER = "@coderabbitai review"

GH_STUB = r'''#!/usr/bin/env python3
import json
import os
import pathlib
import sys

arguments = sys.argv[1:]
log = pathlib.Path(os.environ["GH_STUB_LOG"])
with log.open("a") as handle:
    handle.write(json.dumps(arguments) + "\n")
scenario = json.loads(pathlib.Path(os.environ["GH_STUB_SCENARIO"]).read_text())

if scenario.get("fail"):
    sys.stderr.write(scenario["fail"] + "\n")
    sys.exit(1)


def field(name):
    for index, argument in enumerate(arguments[:-1]):
        if argument in ("-F", "-f") and arguments[index + 1].startswith(name + "="):
            return arguments[index + 1].split("=", 1)[1]
    return ""


def posts(owner, name, number):
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    return sum(1 for call in calls if call[:3] == ["pr", "comment", number] and owner + "/" + name in call)


def page(connection, offset):
    items = (connection or {}).get("nodes") or []
    end = offset + scenario.get("page_size", 100)
    return {"nodes": items[offset:end], "pageInfo": {"hasNextPage": end < len(items), "endCursor": str(end)}}


resolved = pathlib.Path(os.environ["GH_STUB_COUNTERS"]) / "resolved"


def resolved_threads():
    return set(resolved.read_text().split()) if resolved.exists() else set()


if arguments[:2] == ["api", "graphql"] and "unresolveReviewThread" in field("query"):
    resolved.write_text("".join(item + "\n" for item in resolved_threads() - {field("threadId")}))
    print(json.dumps({"data": {"unresolveReviewThread": {"thread": {"id": field("threadId"), "isResolved": False}}}}))
elif arguments[:2] == ["api", "graphql"] and "resolveReviewThread" in field("query"):
    if scenario.get("refuse_resolve"):
        sys.stderr.write("GraphQL: Resource not accessible by integration (resolveReviewThread)\n")
        sys.exit(1)
    with resolved.open("a") as handle:
        handle.write(field("threadId") + "\n")
    print(json.dumps({"data": {"resolveReviewThread": {"thread": {"id": field("threadId"), "isResolved": True}}}}))
elif arguments[:2] == ["api", "graphql"]:
    owner, name, number, query, after = field("owner"), field("name"), field("number"), field("query"), field("after")
    phases = scenario["prs"][owner + "/" + name + "#" + number]
    phase = min(posts(owner, name, number), len(phases) - 1)
    counter = pathlib.Path(os.environ["GH_STUB_COUNTERS"]) / (owner + "-" + name + "-" + number + "-" + str(phase))
    count = int(counter.read_text()) if counter.exists() else 0
    if after:
        count = max(count - 1, 0)
    else:
        counter.write_text(str(count + 1))
    snapshot = json.loads(json.dumps(phases[phase][min(count, len(phases[phase]) - 1)]))
    commit = snapshot["commits"]["nodes"][0]["commit"]
    if commit.get("statusCheckRollup"):
        commit["statusCheckRollup"]["contexts"] = page(commit["statusCheckRollup"]["contexts"], int(after or 0) if "contexts(" in query else 0)
    for item in snapshot["reviewThreads"]["nodes"]:
        item["isResolved"] = item["isResolved"] or item["id"] in resolved_threads()
    snapshot["reviewThreads"] = page(snapshot["reviewThreads"], int(after or 0) if "reviewThreads(" in query else 0)
    print(json.dumps({"data": {"viewer": {"login": scenario.get("viewer", "me")}, "repository": {"pullRequest": snapshot}}}))
elif arguments[:2] == ["pr", "comment"]:
    comment_calls = sum(1 for line in log.read_text().splitlines() if json.loads(line)[:2] == ["pr", "comment"])
    if comment_calls <= scenario.get("stall_comments", 0):
        import time
        time.sleep(5)
    if scenario.get("refuse_comment"):
        sys.stderr.write("HTTP 403: Resource not accessible\n")
        sys.exit(1)
else:
    sys.stderr.write("unexpected gh call: " + " ".join(arguments) + "\n")
    sys.exit(1)
'''


def stamp(offset: float) -> str:
    return datetime.fromtimestamp(START + offset, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def person(login: str, bot: bool = False) -> dict:
    return {"__typename": "Bot" if bot else "User", "login": login}


def check_run(name: str, status: str = "COMPLETED", conclusion: str | None = "SUCCESS", required: bool = False, run_id: int | None = None, url: str = "") -> dict:
    return {
        "__typename": "CheckRun",
        "databaseId": run_id,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "isRequired": required,
        "detailsUrl": url or "https://ci.example/" + name,
    }


def status_context(context: str, state: str, description: str = "", required: bool = False) -> dict:
    return {
        "__typename": "StatusContext",
        "context": context,
        "state": state,
        "description": description,
        "isRequired": required,
        "targetUrl": "https://ci.example/" + context,
        "createdAt": stamp(0),
    }


def comment(identifier: str, login: str, offset: float, body: str = "Looks fine", bot: bool = False, updated: float | None = None) -> dict:
    return {
        "id": identifier,
        "author": person(login, bot),
        "createdAt": stamp(offset),
        "updatedAt": stamp(offset if updated is None else updated),
        "body": body,
        "url": "https://github.com/example/app/pull/12#" + identifier,
    }


def review(identifier: str, login: str, state: str, offset: float, head: str = "aaa", bot: bool = False, body: str = "", inline: int = 0) -> dict:
    return {
        "id": identifier,
        "author": person(login, bot),
        "state": state,
        "body": body,
        "submittedAt": stamp(offset),
        "url": "https://github.com/example/app/pull/12#" + identifier,
        "commit": {"oid": head},
        "comments": {"totalCount": inline},
    }


def thread(identifier: str, comments: list[dict], resolved: bool = False, path: str = "src/app.py") -> dict:
    return {"id": identifier, "isResolved": resolved, "path": path, "comments": {"totalCount": len(comments), "nodes": comments}}


def inline(identifier: str, login: str, offset: float, opened_on: str, bot: bool = True, body: str = "Keep rows with a null date.", updated: float | None = None) -> dict:
    return {**comment(identifier, login, offset, body, bot, updated), "commit": {"oid": opened_on}}


def pull(
    number: int = 12,
    head: str = "aaa",
    state: str = "OPEN",
    mergeable: str = "MERGEABLE",
    checks: list[dict] | None = None,
    comments: list[dict] | None = None,
    reviews: list[dict] | None = None,
    threads: list[dict] | None = None,
    decision: str | None = None,
    expected: list[str] | None = None,
    draft: bool = False,
    author: str = "me",
    base_checks: bool | None = None,
) -> dict:
    rollup = None if checks is None else {"contexts": {"nodes": checks}}
    protection = {"requiredStatusCheckContexts": expected} if expected else None
    base = {"branchProtectionRule": protection, "rules": {"nodes": [{"parameters": {}}]}}

    if base_checks is not None:
        base["target"] = {"statusCheckRollup": {"state": "SUCCESS"} if base_checks else None}

    return {
        "number": number,
        "author": person(author),
        "isDraft": draft,
        "baseRef": base,
        "url": "https://github.com/example/app/pull/" + str(number),
        "state": state,
        "mergeable": mergeable,
        "headRefOid": head,
        "reviewDecision": decision,
        "commits": {"nodes": [{"commit": {"oid": head, "statusCheckRollup": rollup}}]},
        "comments": {"nodes": comments or []},
        "reviews": {"nodes": reviews or []},
        "reviewThreads": {"nodes": threads or []},
    }


def draft(**fields) -> dict:
    return pull(draft=True, **fields)


def hold_on_parent_workflow(required: bool = False) -> list[dict]:
    return [
        check_run("lint", required=required),
        check_run("deploy", status="IN_PROGRESS", conclusion=None),
        status_context("ci/example: deploy/hold-staging", "PENDING", "Your job is on hold"),
    ]


CURRENT_RATE_LIMIT = (
    "<!-- This is an auto-generated comment: rate limited by coderabbit.ai -->\n\n"
    "> [!WARNING]\n> ## Review limit reached\n> \n"
    "> You've used all free reviews for now.\n> \n"
    "> **Next included review available in 8 minutes.**\n"
)
OLD_RATE_LIMIT = (
    "### Rate Limit Exceeded\n\nYou have exceeded the limit for the number of files or commits that can be reviewed per hour. "
    "Please wait **9 minutes and 55 seconds** before requesting another review.\n\n\n"
    "<!-- This is an auto-generated comment by CodeRabbit -->"
)
REPLY_HEADER = "<!-- coderabbit-ai-generated:v1 -->\n\n<!-- This is an auto-generated reply by CodeRabbit -->\n<details>\n"
REPLY_FOOTER = "\n\n> Note: CodeRabbit is an incremental review system and does not re-review already reviewed commits.\n\n</dd>\n</dl>\n</details>"
ACTION_PERFORMED = REPLY_HEADER + "<summary>Action performed</summary>\n<dl>\n<dd>\n<br>\n\nReview triggered." + REPLY_FOOTER
ALREADY_REVIEWED = REPLY_HEADER + "<summary>Action not completed</summary>\n<dl>\n<dd>\n<br>\n\nAlready reviewed the last commit." + REPLY_FOOTER
REVIEW_FINISHED = REPLY_HEADER + "<summary>Action performed</summary>\n<dl>\n<dd>\n<br>\n\nReview finished." + REPLY_FOOTER
UNTHROTTLED = "review-settle 0s\nreview-cooldown 0s\nreview-budget 1000\n"
MINUTE = 60
REPLY_RATE_LIMIT = (
    REPLY_HEADER + "<summary>Action not completed</summary>\n<dl>\n<dd>\n<br>\n\n"
    "Review rate limited. More included reviews will be available in 18 minutes." + REPLY_FOOTER
)
SUMMARY = (
    "<!-- coderabbit-ai-generated:v1 -->\n\n<!-- This is an auto-generated comment: summarize by coderabbit.ai -->\n"
    "<!-- walkthrough_start -->\n\n## Walkthrough\n\nThe export now keeps rows with a null date.\n\n<!-- walkthrough_end -->"
)
ACTIONABLE_REVIEW = (
    "<!-- coderabbit-ai-generated:v1 -->\n\n<!-- actionable-findings-layout:v1 -->\n\n## Actionable comments\n\n"
    "<details>\n<summary>1 Assert the boundary, not one ID. (tests/ExportTest.php:76-78)</summary>\n</details>"
)
OLD_ACTIONABLE_REVIEW = "**Actionable comments posted: 2**\n\n<details>\n<summary>Nitpick comments (1)</summary>\n</details>"
PRE_MERGE_REVIEW = (
    "<!-- coderabbit-ai-generated:v1 -->\n\n\n\n---\n\n**Failed pre-merge checks (1)**\n\n- `Linked Issues check`\n\n"
    "<details>\n<summary>Prompt to fix all issues</summary>\n</details>"
)
PRE_MERGE_PROMPT_REVIEW = (
    "<!-- coderabbit-ai-generated:v1 -->\n\n\n\n---\n\n<details>\n<summary>Prompt to fix all issues</summary>\n<dl>\n<dd>\n\n```\n"
    "Verify each finding against current code.\n\nFailed pre-merge checks:\n- Description check:\n"
    "Rewrite the description to match the final diff.\n```\n</dd>\n</dl>\n</details>"
)
CODEX_LIMIT = (
    "You have reached your Codex usage limits for code reviews. You can see your limits in the [Codex usage dashboard](https://example.com/usage).\n"
    "To continue using code reviews, you can upgrade your account or add credits to your account."
)
COPILOT_UNABLE = "Copilot was unable to review this pull request because the user who requested the review has insufficient remaining quota."
SOURCERY_LIMIT = "Sorry @someone, you've used your 10,000 reviewed lines for this month.\n\nReviews resume on 4 January 2027."
VERCEL_PREVIEW = "[vc]: #c29tZS1kYXRh:eyJwcm9qZWN0cyI6W119\nThe latest updates on your projects. Learn more about [Vercel for GitHub](https://example.com/vercel)."
VERCEL_AUTHORIZE = "@someone is attempting to deploy a commit to the **Example** Team on [Vercel](https://example.com/vercel).\n\nA member of the Team first needs to [authorize it](https://example.com/authorize)."
CODECOV_REPORT ="## [Codecov](https://example.com/codecov) Report\n:x: Patch coverage is 42.00% with 7 lines in your changes missing coverage."
BASE_SHA = "0" * 40
REVIEWED_SHA = "1" * 40
FIXED_SHA = "2" * 40
NO_ACTIONABLE = "No actionable comments were generated in the recent review."


def reviewed_summary(start: str, end: str, status: str = NO_ACTIONABLE) -> str:
    return (
        "<!-- coderabbit-ai-generated:v1 -->\n\n<!-- This is an auto-generated comment: summarize by coderabbit.ai -->\n"
        "<!-- recent_review_status_start -->\n\n" + status + "\n\n<!-- recent_review_status_end -->\n"
        "<!-- walkthrough_start -->\n\n## Walkthrough\n\nThe export keeps rows with a null date.\n\n<!-- walkthrough_end -->\n"
        "<!-- recent_review_start -->\n<details>\n<dl>\n<dd>\n<br>\n\n"
        "Reviewing files that changed from the base of the PR and between " + start + " and " + end + ".\n\n"
        "</dd>\n</dl>\n</details>\n<!-- recent_review_end -->"
    )


class FakeClock:
    def __init__(self) -> None:
        self.current = START

    def now(self) -> float:
        return self.current

    def sleep(self, seconds: float) -> None:
        self.current += max(seconds, 0.0)


class WatchPrsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="ai-context-watch-prs-"))
        stub_bin = self.tmp / "bin"
        stub_bin.mkdir()
        (stub_bin / "gh").write_text(GH_STUB)
        (stub_bin / "gh").chmod(0o755)
        self.log = self.tmp / "gh-calls"
        self.log.write_text("")
        self.scenario = self.tmp / "scenario.json"
        self.counters = self.tmp / "counters"
        self.counters.mkdir()
        self.config = self.tmp / "config"
        (self.config / "agents").mkdir(parents=True)
        self.state = self.tmp / "state"
        self.environment = {
            "PATH": str(stub_bin) + os.pathsep + os.environ["PATH"],
            "HOME": str(self.tmp / "home"),
            "XDG_CONFIG_HOME": str(self.config),
            "XDG_STATE_HOME": str(self.state),
            "GH_STUB_LOG": str(self.log),
            "GH_STUB_SCENARIO": str(self.scenario),
            "GH_STUB_COUNTERS": str(self.counters),
            "CLAUDE_CODE_SESSION_ID": "session-a",
        }
        patcher = mock.patch.dict(os.environ, self.environment)
        patcher.start()
        self.addCleanup(patcher.stop)
        specification = importlib.util.spec_from_file_location("watch_prs", SCRIPT)
        self.module = importlib.util.module_from_spec(specification)
        sys.modules[specification.name] = self.module
        self.addCleanup(sys.modules.pop, specification.name, None)
        specification.loader.exec_module(self.module)
        self.clock = FakeClock()
        self.calls: list[tuple[float, list[str]]] = []

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def given(
        self,
        prs: dict[str, list],
        viewer: str = "me",
        fail: str = "",
        refuse_comment: bool = False,
        stall_comments: int = 0,
        page_size: int = 100,
        refuse_resolve: bool = False,
    ) -> None:
        phases = {key: value if isinstance(value[0], list) else [value] for key, value in prs.items()}
        scenario = {
            "prs": phases,
            "viewer": viewer,
            "fail": fail,
            "refuse_comment": refuse_comment,
            "stall_comments": stall_comments,
            "page_size": page_size,
            "refuse_resolve": refuse_resolve,
        }
        self.scenario.write_text(json.dumps(scenario))
        for counter in self.counters.iterdir():
            counter.unlink()

    def watch(self, *arguments: str) -> tuple[int, list[str], str]:
        real_run = subprocess.run

        def recording_run(command, *args, **kwargs):
            self.calls.append((self.clock.now(), list(command)))
            return real_run(command, *args, **kwargs)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(self.module.subprocess, "run", recording_run), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = self.module.main(list(arguments), clock=self.clock)
        return status, out.getvalue().splitlines(), err.getvalue()

    def unthrottled(self) -> None:
        (self.config / "agents" / "watch-pr").write_text(UNTHROTTLED)

    def posts(self) -> list[tuple[float, list[str]]]:
        return [(time, command) for time, command in self.calls if command[1:3] == ["pr", "comment"]]

    def logged_calls(self) -> list[list[str]]:
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def resolutions(self, mutation: str = "resolveReviewThread") -> list[str]:
        calls = [call for call in self.logged_calls() if any(value.startswith("query=") and "{ " + mutation + "(" in value for value in call)]

        return [value.split("=", 1)[1] for call in calls for value in call if value.startswith("threadId=")]

    def settled_pull(self, summary: str, thread_comments: list[dict], reviews: list[dict] | None = None, summary_updated: float = 60, author: str = "me") -> dict:
        first_review = review("R1", "coderabbitai", "COMMENTED", -600, head=REVIEWED_SHA, bot=True, body=ACTIONABLE_REVIEW, inline=1)

        return pull(
            author=author,
            head=FIXED_SHA,
            checks=[check_run("lint")],
            expected=["lint"],
            comments=[comment("C0", "coderabbitai", -900, summary, bot=True, updated=summary_updated)],
            reviews=[first_review, *(reviews or [])],
            threads=[thread("T1", thread_comments, path="src/export.py")],
        )

    def assert_only_triggers_posted(self) -> None:
        for call in self.logged_calls():
            if call[:2] == ["api", "graphql"]:
                continue
            self.assertEqual(call[:2], ["pr", "comment"], call)
            self.assertEqual(call[-2:], ["--body", TRIGGER], call)

    def test_a_failed_check_is_an_event(self) -> None:
        self.given({"example/app#12": [pull(checks=[check_run("lint", conclusion="FAILURE"), check_run("tests")])]})
        status, lines, _ = self.watch("example/app#12")
        self.assertEqual(status, 0)
        self.assertEqual(lines, ["example/app#12: check failed: lint (failure) https://ci.example/lint"])

    def test_an_errored_status_is_an_event(self) -> None:
        self.given({"example/app#12": [pull(checks=[status_context("ci/example: build", "ERROR")])]})
        status, lines, _ = self.watch("12", "-R", "example/app")
        self.assertEqual(status, 0)
        self.assertEqual(lines, ["example/app#12: check failed: ci/example: build (error) https://ci.example/ci/example: build"])

    def test_a_check_failing_later_is_an_event(self) -> None:
        running = pull(checks=[check_run("lint", status="IN_PROGRESS", conclusion=None)])
        self.given({"example/app#12": [running, running, pull(checks=[check_run("lint", conclusion="TIMED_OUT")])]})
        status, lines, _ = self.watch("https://github.com/example/app/pull/12")
        self.assertEqual(status, 0)
        self.assertEqual(lines, ["example/app#12: check failed: lint (timed_out) https://ci.example/lint"])

    def test_new_feedback_from_others_is_an_event(self) -> None:
        old_thread = thread("T1", [comment("RC1", "alice", 0)])
        start = pull(threads=[old_thread])
        later = pull(
            reviews=[review("R1", "alice", "CHANGES_REQUESTED", 60)],
            comments=[comment("C1", "helper", 60, bot=True)],
            threads=[
                thread("T1", [comment("RC1", "alice", 0), comment("RC2", "alice", 60)]),
                thread("T2", [comment("RC3", "bob", 60)], path="src/other.py"),
            ],
        )
        self.given({"example/app#12": [start, later]})
        status, lines, _ = self.watch("example/app#12")
        self.assertEqual(status, 0)
        self.assertEqual(
            sorted(lines),
            sorted(
                [
                    "example/app#12: review (changes_requested) by alice https://github.com/example/app/pull/12#R1",
                    "example/app#12: comment by helper https://github.com/example/app/pull/12#C1",
                    "example/app#12: review comment by alice on src/app.py https://github.com/example/app/pull/12#RC2",
                    "example/app#12: unresolved thread by bob on src/other.py https://github.com/example/app/pull/12#RC3",
                ]
            ),
        )

    def test_own_feedback_and_old_feedback_are_not_events(self) -> None:
        old = [comment("C0", "alice", -600)]
        start = pull(comments=old, reviews=[review("R0", "alice", "COMMENTED", -600)], threads=[thread("T0", [comment("RC0", "alice", -600)])])
        later = pull(
            comments=[*old, comment("C1", "me", 60)],
            reviews=[review("R0", "alice", "COMMENTED", -600), review("R1", "me", "COMMENTED", 60)],
            threads=[thread("T0", [comment("RC0", "alice", -600), comment("RC1", "me", 60)]), thread("T1", [comment("RC2", "me", 60)])],
        )
        self.given({"example/app#12": [start, later]})
        status, lines, err = self.watch("example/app#12", "--timeout", "10m")
        self.assertEqual(status, 3, err)
        self.assertEqual(lines, [])
        self.assertIn("no event", err)

    def test_feedback_between_runs_is_reported_after_a_restart(self) -> None:
        first = comment("C1", "alice", 60)
        between = comment("C2", "bob", 120)
        self.given({"example/app#12": [pull(), pull(comments=[first]), pull(comments=[first, between])]})
        status, lines, _ = self.watch("example/app#12")
        self.assertEqual((status, lines), (0, ["example/app#12: comment by alice https://github.com/example/app/pull/12#C1"]))
        status, lines, _ = self.watch("example/app#12")
        self.assertEqual((status, lines), (0, ["example/app#12: comment by bob https://github.com/example/app/pull/12#C2"]))
        status, lines, _ = self.watch("example/app#12", "--timeout", "5m")
        self.assertEqual((status, lines), (3, []))

    def test_reset_starts_from_a_fresh_baseline(self) -> None:
        self.given({"example/app#12": [pull()]})
        self.assertEqual(self.watch("example/app#12", "--timeout", "5m")[0], 3)
        self.given({"example/app#12": [pull(comments=[comment("C1", "alice", 60)])]})
        status, lines, _ = self.watch("example/app#12", "--reset", "--timeout", "5m")
        self.assertEqual((status, lines), (3, []))

    def test_a_failure_is_reported_once_until_it_fails_again(self) -> None:
        failing = pull(checks=[check_run("lint", conclusion="FAILURE")])
        running = pull(checks=[check_run("lint", status="IN_PROGRESS", conclusion=None)])
        self.given({"example/app#12": [failing]})
        self.assertEqual(self.watch("example/app#12")[0], 0)
        self.assertEqual(self.watch("example/app#12", "--timeout", "5m")[0], 3)
        self.given({"example/app#12": [running, failing]})
        status, lines, _ = self.watch("example/app#12")
        self.assertEqual((status, lines), (0, ["example/app#12: check failed: lint (failure) https://ci.example/lint"]))
        self.assertEqual(self.watch("example/app#12", "--reset")[0], 0)

    def test_reviewer_acknowledgements_and_summaries_are_not_events(self) -> None:
        summary = comment("C0", "coderabbitai", -600, SUMMARY, bot=True)
        start = pull(comments=[summary])
        later = pull(
            comments=[
                comment("C0", "coderabbitai", -600, SUMMARY + "\n\nRefreshed.", bot=True, updated=60),
                comment("C1", "coderabbitai", 30, ACTION_PERFORMED, bot=True),
                comment("C2", "coderabbitai", 40, ALREADY_REVIEWED, bot=True),
                comment("C3", "coderabbitai", 50, REPLY_RATE_LIMIT, bot=True),
                comment("C4", "coderabbitai", 55, CURRENT_RATE_LIMIT, bot=True),
                comment("C5", "coderabbitai", 58, OLD_RATE_LIMIT, bot=True),
                comment("C6", "chatgpt-codex-connector", 58, CODEX_LIMIT, bot=True),
                comment("C7", "sourcery-ai", 58, SOURCERY_LIMIT, bot=True),
                comment("C8", "vercel", 58, VERCEL_PREVIEW, bot=True),
                comment("C9", "vercel", 59, VERCEL_AUTHORIZE, bot=True),
            ],
            reviews=[
                review("R2", "coderabbitai", "APPROVED", 70, bot=True),
                review("R3", "copilot-pull-request-reviewer", "COMMENTED", 70, bot=True, body=COPILOT_UNABLE),
            ],
        )
        self.given({"example/app#12": [start, later]})
        status, lines, _ = self.watch("example/app#12", "--timeout", "10m")
        self.assertEqual((status, lines), (3, []))

    def test_other_bot_comments_are_events_unless_configured_as_noise(self) -> None:
        later = pull(comments=[comment("C1", "codecov", 60, CODECOV_REPORT, bot=True), comment("C2", "deploy-bot", 60, "Deploy preview ready at https://example.com", bot=True)])
        self.given({"example/app#12": [pull(), later]})
        status, lines, _ = self.watch("example/app#12")
        self.assertEqual((status, len(lines)), (0, 2))
        (self.config / "agents" / "watch-pr").write_text("noise ^Deploy preview ready\n")
        self.given({"example/app#12": [pull(), later]})
        status, lines, _ = self.watch("example/app#12", "--reset")
        self.assertEqual((status, lines), (0, ["example/app#12: comment by codecov https://github.com/example/app/pull/12#C1"]))

    def test_reviewer_findings_and_inline_comments_are_events(self) -> None:
        later = pull(
            reviews=[
                review("R1", "coderabbitai", "COMMENTED", 60, bot=True, body=ACTIONABLE_REVIEW, inline=1),
                review("R2", "coderabbitai", "COMMENTED", 70, bot=True, body=OLD_ACTIONABLE_REVIEW),
                review("R3", "coderabbitai", "COMMENTED", 80, bot=True, inline=1),
                review("R4", "coderabbitai", "COMMENTED", 80, bot=True, body=PRE_MERGE_REVIEW),
                review("R5", "coderabbitai", "COMMENTED", 80, bot=True, body=PRE_MERGE_PROMPT_REVIEW),
            ],
            threads=[thread("T1", [comment("RC1", "coderabbitai", 60, "Keep rows with a null date.", bot=True)])],
        )
        self.given({"example/app#12": [pull(), later]})
        status, lines, _ = self.watch("example/app#12")
        self.assertEqual(status, 0)
        self.assertEqual(
            sorted(lines),
            sorted(
                [
                    "example/app#12: review (commented) by coderabbitai https://github.com/example/app/pull/12#R1",
                    "example/app#12: review (commented) by coderabbitai https://github.com/example/app/pull/12#R2",
                    "example/app#12: review (commented) by coderabbitai https://github.com/example/app/pull/12#R3",
                    "example/app#12: review (commented) by coderabbitai https://github.com/example/app/pull/12#R4",
                    "example/app#12: review (commented) by coderabbitai https://github.com/example/app/pull/12#R5",
                    "example/app#12: unresolved thread by coderabbitai on src/app.py https://github.com/example/app/pull/12#RC1",
                ]
            ),
        )

    def test_a_merge_conflict_is_an_event(self) -> None:
        self.given({"example/app#12": [pull(mergeable="UNKNOWN"), pull(mergeable="CONFLICTING")]})
        status, lines, _ = self.watch("example/app#12")
        self.assertEqual((status, lines), (0, ["example/app#12: merge conflict with the base branch"]))
        self.assertEqual(self.watch("example/app#12", "--timeout", "5m")[0], 3)
        self.given({"example/app#12": [pull(mergeable="UNKNOWN"), pull(mergeable="CONFLICTING")]})
        self.assertEqual(self.watch("example/app#12", "--timeout", "5m")[0], 3)
        self.given({"example/app#12": [pull(mergeable="MERGEABLE"), pull(mergeable="CONFLICTING")]})
        self.assertEqual(self.watch("example/app#12")[0], 0)
        self.given({"example/app#12": [pull(head="bbb", mergeable="CONFLICTING")]})
        self.assertEqual(self.watch("example/app#12")[0], 0)

    def test_merged_and_closed_are_events(self) -> None:
        self.given({"example/app#12": [pull(), pull(state="MERGED", mergeable="CONFLICTING")], "example/app#13": [pull(number=13), pull(number=13, state="CLOSED")]})
        status, lines, _ = self.watch("example/app#12", "example/app#13")
        self.assertEqual(status, 0)
        self.assertEqual(lines, ["example/app#12: merged", "example/app#13: closed"])

    def test_a_merged_pr_is_reported_once_and_then_skipped(self) -> None:
        self.given({"example/app#12": [pull(state="MERGED")], "example/app#13": [pull(number=13)]})
        self.assertEqual(self.watch("example/app#12", "example/app#13", "--timeout", "5m")[:2], (0, ["example/app#12: merged"]))
        graphql_before = len(self.calls)
        status, lines, _ = self.watch("example/app#12", "example/app#13", "--timeout", "5m")
        self.assertEqual((status, lines), (3, []))
        self.assertTrue(all("number=12" not in command for _, command in self.calls[graphql_before:]))
        self.assertEqual(self.watch("example/app#12")[:2], (0, ["nothing left to watch: every pull request is merged or closed"]))

    def test_checks_and_threads_past_the_first_page_are_read(self) -> None:
        checks = [check_run("a"), check_run("b"), check_run("c", required=True, conclusion="FAILURE")]
        self.given({"example/app#12": [pull(checks=checks)]}, page_size=2)
        self.assertEqual(self.watch("example/app#12")[:2], (0, ["example/app#12: check failed: c (failure) https://ci.example/c"]))
        old = [thread(f"T{index}", [comment(f"RC{index}", "alice", -600)], resolved=True) for index in range(3)]
        replied = [*old[:2], thread("T2", [comment("RC2", "alice", -600), comment("RC9", "bob", 60)], resolved=True)]
        self.given({"example/app#12": [pull(threads=old), pull(threads=replied)]}, page_size=2)
        status, lines, _ = self.watch("example/app#12", "--reset")
        self.assertEqual((status, lines), (0, ["example/app#12: review comment by bob on src/app.py https://github.com/example/app/pull/12#RC9"]))

    def test_duplicate_check_names_and_reruns_are_kept_apart(self) -> None:
        self.given({"example/app#12": [pull(checks=[check_run("build", conclusion="FAILURE", run_id=1), check_run("build", run_id=2)])]})
        self.assertEqual(self.watch("example/app#12")[0], 0)
        self.assertEqual(self.watch("example/app#12", "--timeout", "5m")[0], 3)
        rerun = check_run("build", conclusion="FAILURE", run_id=3, url="https://ci.example/build-rerun")
        self.given({"example/app#12": [pull(checks=[rerun, check_run("build", run_id=2)])]})
        self.assertEqual(self.watch("example/app#12")[:2], (0, ["example/app#12: check failed: build (failure) https://ci.example/build-rerun"]))
        self.given({"example/app#13": [pull(number=13, checks=[check_run("test", conclusion="FAILURE"), check_run("test")])]})
        self.assertEqual(self.watch("example/app#13")[0], 0)
        self.assertEqual(self.watch("example/app#13", "--timeout", "5m")[0], 3)

    def test_the_baseline_survives_a_gh_failure_and_a_refused_post(self) -> None:
        self.given({"example/app#12": [pull(), pull(comments=[comment("C1", "alice", 60)])]})
        real_fetch = self.module.fetch
        fetches = []

        def failing_after_one(pull_request, clock):
            fetches.append(pull_request)
            if len(fetches) > 1:
                raise self.module.WatchError("gh api graphql failed")
            return real_fetch(pull_request, clock)

        with mock.patch.object(self.module, "fetch", failing_after_one):
            self.assertEqual(self.watch("example/app#12")[0], 2)
        self.assertEqual(self.watch("example/app#12")[:2], (0, ["example/app#12: comment by alice https://github.com/example/app/pull/12#C1"]))
        self.given({"example/app#13": [[draft(number=13)], [draft(number=13), draft(number=13, comments=[comment("C2", "alice", 600)])]]}, refuse_comment=True)
        self.assertEqual(self.watch("example/app#13", "--request-review")[0], 2)
        self.given({"example/app#13": [draft(number=13, comments=[comment("C2", "alice", 600)])]})
        self.assertEqual(self.watch("example/app#13")[:2], (0, ["example/app#13: comment by alice https://github.com/example/app/pull/12#C2"]))

    def test_events_print_before_saving_and_a_failed_save_is_a_warning(self) -> None:
        self.given({"example/app#12": [pull(), pull(comments=[comment("C1", "alice", 60)])]})

        def denied(path, data):
            raise PermissionError("denied")

        with mock.patch.object(self.module, "write_state", denied):
            status, lines, err = self.watch("example/app#12")
        self.assertEqual((status, lines), (0, ["example/app#12: comment by alice https://github.com/example/app/pull/12#C1"]))
        self.assertIn("watch-prs: warning: could not save", err)
        self.assertNotIn("Traceback", err)

    def test_each_watcher_keeps_its_own_baseline(self) -> None:
        self.given({"example/app#12": [pull()]})
        self.assertEqual(self.watch("example/app#12", "--timeout", "5m")[0], 3)
        self.assertEqual(self.watch("example/app#12", "--state-key", "other", "--timeout", "5m")[0], 3)
        self.given({"example/app#12": [pull(comments=[comment("C1", "alice", 900)])]})
        self.assertEqual(self.watch("example/app#12")[0], 0)
        self.assertEqual(self.watch("example/app#12", "--state-key", "other")[0], 0)
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "other"}):
            self.assertEqual(self.watch("example/app#12", "--timeout", "5m")[0], 3)

    def test_feedback_posted_during_a_slow_fetch_is_still_new(self) -> None:
        self.given({"example/app#12": [pull(), pull(comments=[comment("C1", "alice", 30)])]})
        real_fetch = self.module.fetch

        def slow_fetch(pull_request, clock):
            snapshot = real_fetch(pull_request, clock)
            self.clock.current += 120
            return snapshot

        with mock.patch.object(self.module, "fetch", slow_fetch):
            status, lines, _ = self.watch("example/app#12")
        self.assertEqual((status, lines), (0, ["example/app#12: comment by alice https://github.com/example/app/pull/12#C1"]))

    def test_an_old_item_sliding_into_the_window_is_not_new(self) -> None:
        recent = [comment(f"C{index}", "alice", -60 + index) for index in range(1, 4)]
        self.given({"example/app#12": [pull(comments=recent), pull(comments=[comment("C0", "alice", -7200), *recent[1:]])]})
        status, lines, _ = self.watch("example/app#12", "--timeout", "5m")
        self.assertEqual((status, lines), (3, []))

    def test_until_green_waits_for_checks_and_settled_reviews(self) -> None:
        open_thread = [thread("T0", [comment("RC0", "alice", -60)])]
        running = pull(checks=[check_run("lint", status="IN_PROGRESS", conclusion=None)], threads=open_thread)
        green_with_thread = pull(checks=[check_run("lint")], threads=open_thread)
        green = pull(checks=[check_run("lint")], threads=[thread("T0", [comment("RC0", "alice", -60)], resolved=True)])
        self.given({"example/app#12": [running, green_with_thread, green]})
        status, lines, _ = self.watch("example/app#12", "--until-green")
        self.assertEqual((status, lines), (0, ["example/app#12: green: checks passed and reviews settled"]))

    def test_until_green_on_a_draft_says_it_can_be_marked_ready(self) -> None:
        self.given({"example/app#12": [pull(checks=[check_run("lint")], draft=True)]})
        status, lines, _ = self.watch("example/app#12", "--until-green")
        self.assertEqual((status, lines), (0, ["example/app#12: green: checks passed and reviews settled; still a Draft, so ask the user whether to mark it Ready"]))

    def test_until_green_in_a_merge_allowed_repository_says_to_merge(self) -> None:
        (self.config / "agents" / "merge-allowed").write_text("# merged without asking\nExample/App\n")

        for draft in (True, False):
            with self.subTest(draft=draft):
                self.given({"example/app#12": [pull(checks=[check_run("lint")], draft=draft)]})
                status, lines, _ = self.watch("example/app#12", "--until-green", "--reset")
                self.assertEqual(
                    (status, lines),
                    (0, ["example/app#12: green: checks passed and reviews settled; the repository is merge-allowed, so mark it Ready and merge it"]),
                )

    def test_until_green_ignores_a_hold_and_the_workflow_waiting_on_it(self) -> None:
        self.given({"example/app#12": [pull(checks=hold_on_parent_workflow())]})
        status, lines, _ = self.watch("example/app#12", "--until-green")
        self.assertEqual((status, lines), (0, ["example/app#12: green: checks passed and reviews settled"]))
        self.assertEqual(self.watch("example/app#12", "--until-green", "--timeout", "5m")[0], 3)

    def test_until_green_needs_required_checks_and_no_requested_changes(self) -> None:
        optional_running = check_run("docs", status="IN_PROGRESS", conclusion=None)
        self.given({"example/app#12": [pull(checks=[check_run("lint", required=True), optional_running], decision="CHANGES_REQUESTED")]})
        status, _, _ = self.watch("example/app#12", "--until-green", "--timeout", "5m")
        self.assertEqual(status, 3)
        self.given({"example/app#12": [pull(checks=[check_run("lint", required=True), optional_running])]})
        status, lines, _ = self.watch("example/app#12", "--until-green")
        self.assertEqual((status, lines), (0, ["example/app#12: green: checks passed and reviews settled"]))

    def test_a_bot_thread_settled_by_a_clean_review_of_the_head_is_resolved_and_green(self) -> None:
        opened = [inline("RC1", "coderabbitai", -600, REVIEWED_SHA)]
        before = self.settled_pull(reviewed_summary(BASE_SHA, REVIEWED_SHA, "Actionable comments posted: 1"), opened, summary_updated=-600)
        after = self.settled_pull(reviewed_summary(REVIEWED_SHA, FIXED_SHA), opened)
        self.given({"example/app#12": [before, after]})
        status, lines, _ = self.watch("example/app#12", "--until-green")
        self.assertEqual(
            (status, lines),
            (
                0,
                [
                    "example/app#12: resolved coderabbitai's thread on src/export.py: it reviewed 2222222 with no actionable comments https://github.com/example/app/pull/12#RC1",
                    "example/app#12: green: checks passed and reviews settled",
                ],
            ),
        )
        self.assertEqual(self.resolutions(), ["T1"])
        self.assertEqual(self.watch("example/app#12", "--until-green", "--timeout", "5m")[:2], (3, []))
        self.assertEqual(self.resolutions(), ["T1"])

    def test_a_bot_thread_stays_open_without_every_settling_signal(self) -> None:
        clean = reviewed_summary(REVIEWED_SHA, FIXED_SHA)
        opened = inline("RC1", "coderabbitai", -600, REVIEWED_SHA)
        head_findings = review("R2", "coderabbitai", "COMMENTED", -120, head=FIXED_SHA, bot=True, body=ACTIONABLE_REVIEW, inline=1)
        cases = {
            "a person replied": self.settled_pull(clean, [opened, inline("RC2", "alice", -300, REVIEWED_SHA, bot=False)]),
            "the review of the head has findings": self.settled_pull(clean, [opened], [head_findings]),
            "the summary of the head has findings": self.settled_pull(reviewed_summary(REVIEWED_SHA, FIXED_SHA, "Actionable comments posted: 1"), [opened]),
            "the head was not reviewed": self.settled_pull(reviewed_summary(BASE_SHA, REVIEWED_SHA), [opened]),
            "the thread was opened on the head": self.settled_pull(clean, [inline("RC1", "coderabbitai", -600, FIXED_SHA)]),
            "another bot reviewed the head": self.settled_pull(clean, [inline("RC1", "copilot-pull-request-reviewer", -600, REVIEWED_SHA)]),
            "someone else authored the PR": self.settled_pull(clean, [opened], author="alice"),
        }

        for label, snapshot in cases.items():
            with self.subTest(label):
                self.log.write_text("")
                self.given({"example/app#12": [snapshot]})
                status, lines, err = self.watch("example/app#12", "--until-green", "--reset", "--timeout", "5m")
                opener = snapshot["reviewThreads"]["nodes"][0]["comments"]["nodes"][0]["author"]["login"]
                self.assertEqual((status, lines), (3, []))
                self.assertIn(f"green is held by an unresolved thread by {opener} on src/export.py https://github.com/example/app/pull/12#RC1", err)
                self.assertEqual(self.resolutions(), [])

    def test_a_bot_edit_in_a_thread_it_settled_is_not_an_event(self) -> None:
        before = self.settled_pull(reviewed_summary(BASE_SHA, REVIEWED_SHA), [inline("RC1", "coderabbitai", -600, REVIEWED_SHA)], summary_updated=-600)
        addressed = inline("RC1", "coderabbitai", -600, REVIEWED_SHA, body="Keep rows with a null date.\n\nAddressed in commit 2222222.", updated=30)
        self.given({"example/app#12": [before, self.settled_pull(reviewed_summary(REVIEWED_SHA, FIXED_SHA), [addressed])]})
        status, lines, _ = self.watch("example/app#12", "--until-green")
        self.assertEqual((status, lines[-1]), (0, "example/app#12: green: checks passed and reviews settled"))
        self.assertEqual(len(lines), 2, lines)

    def test_a_reply_landing_while_the_thread_is_resolved_reopens_it_and_is_reported(self) -> None:
        opened = inline("RC1", "coderabbitai", -600, REVIEWED_SHA)
        clean = reviewed_summary(REVIEWED_SHA, FIXED_SHA)
        replied = self.settled_pull(clean, [opened, inline("RC2", "alice", 30, REVIEWED_SHA, bot=False)])
        self.given({"example/app#12": [self.settled_pull(clean, [opened]), replied]})
        status, lines, _ = self.watch("example/app#12", "--until-green")
        self.assertEqual(status, 0)
        self.assertEqual(
            lines[1:],
            [
                "example/app#12: reopened the thread on src/export.py: a comment arrived while it was being resolved",
                "example/app#12: review comment by alice on src/export.py https://github.com/example/app/pull/12#RC2",
            ],
        )
        status, lines, err = self.watch("example/app#12", "--until-green", "--timeout", "5m")
        self.assertEqual((status, lines), (3, []))
        self.assertIn("green is held by an unresolved thread by coderabbitai on src/export.py https://github.com/example/app/pull/12#RC1", err)
        self.assertEqual((self.resolutions(), self.resolutions("unresolveReviewThread")), (["T1"], ["T1"]))

    def test_a_refused_resolve_exits_2_without_green(self) -> None:
        opened = [inline("RC1", "coderabbitai", -600, REVIEWED_SHA)]
        self.given({"example/app#12": [self.settled_pull(reviewed_summary(REVIEWED_SHA, FIXED_SHA), opened)]}, refuse_resolve=True)
        status, lines, err = self.watch("example/app#12", "--until-green")
        self.assertEqual((status, lines), (2, []))
        self.assertIn("watch-prs: GraphQL: Resource not accessible by integration (resolveReviewThread)", err)

    def test_an_edited_bot_comment_is_an_event_once(self) -> None:
        report = comment("C1", "codecov", -600, CODECOV_REPORT, bot=True)
        summary = comment("C2", "coderabbitai", -600, SUMMARY, bot=True)
        finding = inline("RC1", "coderabbitai", -600, "aaa")
        start = pull(comments=[report, summary], threads=[thread("T1", [finding])])
        later = pull(
            comments=[
                comment("C1", "codecov", -600, CODECOV_REPORT.replace("42.00", "40.00"), bot=True, updated=60),
                comment("C2", "coderabbitai", -600, SUMMARY + "\n\n" + OLD_ACTIONABLE_REVIEW, bot=True, updated=60),
            ],
            threads=[thread("T1", [inline("RC1", "coderabbitai", -600, "aaa", body="Keep rows with a null date and time.", updated=60)])],
        )
        self.given({"example/app#12": [start, later]})
        status, lines, _ = self.watch("example/app#12")
        self.assertEqual(status, 0)
        self.assertEqual(
            sorted(lines),
            [
                "example/app#12: comment by codecov https://github.com/example/app/pull/12#C1",
                "example/app#12: comment by coderabbitai https://github.com/example/app/pull/12#C2",
                "example/app#12: review comment by coderabbitai on src/app.py https://github.com/example/app/pull/12#RC1",
            ],
        )
        self.assertEqual(self.watch("example/app#12", "--timeout", "5m")[:2], (3, []))

    def test_an_old_edit_is_not_new_to_a_baseline_saved_before_edits_counted(self) -> None:
        self.given({"example/app#12": [pull(comments=[comment("C1", "codecov", -7200, CODECOV_REPORT, bot=True, updated=-3600)])]})
        self.assertEqual(self.watch("example/app#12", "--timeout", "5m")[0], 3)
        path = self.module.baseline_path(self.module.Pull("github.com", "example", "app", 12), "session-a")
        saved = json.loads(path.read_text())
        path.write_text(json.dumps({**saved, "comments": ["C1"]}))
        self.assertEqual(self.watch("example/app#12", "--timeout", "5m")[:2], (3, []))

    def test_a_cancelled_required_check_is_an_event(self) -> None:
        checks = [check_run("lint", required=True, conclusion="CANCELLED"), check_run("tests", required=True), check_run("docs", conclusion="CANCELLED")]
        self.given({"example/app#12": [pull(checks=checks)]})
        status, lines, _ = self.watch("example/app#12", "--until-green")
        self.assertEqual((status, lines), (0, ["example/app#12: check cancelled: lint (cancelled) https://ci.example/lint"]))

    def test_until_green_waits_an_interval_after_checks_register_on_a_new_head(self) -> None:
        self.given({"example/app#12": [pull(head="bbb", checks=[check_run("lint")])]})
        status, _, _ = self.watch("example/app#12", "--until-green", "--timeout", "20s")
        self.assertEqual(status, 3)
        self.given({"example/app#12": [pull(head="ccc", checks=[check_run("lint")])]})
        before = self.clock.now()
        status, lines, _ = self.watch("example/app#12", "--until-green", "--timeout", "5m")
        self.assertEqual((status, lines), (0, ["example/app#12: green: checks passed and reviews settled"]))
        self.assertGreaterEqual(self.clock.now() - before, 30)

    def test_until_green_waits_for_every_expected_required_check(self) -> None:
        self.given({"example/app#12": [pull(checks=[check_run("lint", required=True)], expected=["lint"])]})
        before = self.clock.now()
        status, lines, _ = self.watch("example/app#12", "--until-green")
        self.assertEqual((status, lines, self.clock.now()), (0, ["example/app#12: green: checks passed and reviews settled"], before))
        self.given({"example/app#12": [pull(head="bbb", checks=[check_run("lint", required=True)], expected=["lint", "tests"])]})
        status, _, _ = self.watch("example/app#12", "--until-green", "--timeout", "5m")
        self.assertEqual(status, 3)

    def test_until_green_is_not_reported_without_checks_or_without_the_flag(self) -> None:
        self.given({"example/app#12": [pull()]})
        self.assertEqual(self.watch("example/app#12", "--until-green", "--timeout", "5m")[0], 3)
        self.given({"example/app#12": [pull(checks=[check_run("lint")])]})
        self.assertEqual(self.watch("example/app#12", "--timeout", "5m")[0], 3)

    def test_until_green_without_ci_needs_only_settled_reviews(self) -> None:
        self.given({"example/app#12": [draft(base_checks=False)]})
        status, lines, _ = self.watch("example/app#12", "--until-green", "--timeout", "5m")
        self.assertEqual((status, lines), (0, ["example/app#12: green: checks passed and reviews settled; still a Draft, so ask the user whether to mark it Ready"]))
        self.given({"example/app#12": [pull(head="bbb", base_checks=False, decision="CHANGES_REQUESTED")]})
        self.assertEqual(self.watch("example/app#12", "--until-green", "--timeout", "5m")[0], 3)

    def test_until_green_waits_for_checks_when_the_base_branch_has_them(self) -> None:
        self.given({"example/app#12": [pull(base_checks=True)]})
        self.assertEqual(self.watch("example/app#12", "--until-green", "--timeout", "5m")[0], 3)
        self.given({"example/app#12": [pull(head="bbb", base_checks=False, expected=["lint"])]})
        self.assertEqual(self.watch("example/app#12", "--until-green", "--timeout", "5m")[0], 3)

    def test_ignored_checks_never_block_or_count(self) -> None:
        (self.config / "agents" / "watch-pr").write_text("# approval jobs\n*hold*\n")
        checks = [check_run("lint"), status_context("ci/example: approve-release", "PENDING"), check_run("flaky-e2e", conclusion="FAILURE"), status_context("ci/example: hold-prod", "PENDING")]
        self.given({"example/app#12": [pull(checks=checks)]})
        status, lines, _ = self.watch("example/app#12", "--until-green", "--ignore-check", "ci/example: approve-*", "--ignore-check", "flaky-e2e")
        self.assertEqual((status, lines), (0, ["example/app#12: green: checks passed and reviews settled"]))

    def test_one_pr_failing_exits_while_another_sits_on_a_hold(self) -> None:
        self.given(
            {
                "example/app#12": [pull(checks=hold_on_parent_workflow())],
                "example/app#13": [pull(number=13, checks=[check_run("lint", status="IN_PROGRESS", conclusion=None)]), pull(number=13, checks=[check_run("lint", conclusion="FAILURE")])],
            }
        )
        status, lines, _ = self.watch("example/app#12", "example/app#13")
        self.assertEqual((status, lines), (0, ["example/app#13: check failed: lint (failure) https://ci.example/lint"]))

    def test_request_review_leaves_a_ready_pr_to_the_reviewer(self) -> None:
        limited = comment("C0", "coderabbitai", 30, CURRENT_RATE_LIMIT, bot=True)
        self.given({"example/app#12": [pull(), pull(comments=[limited])]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--timeout", "1h")
        self.assertEqual((status, lines, self.posts()), (3, [], []))

    def test_request_review_posts_the_trigger_once_per_head(self) -> None:
        self.unthrottled()
        self.given({"example/app#12": [draft(head="aaa")]})
        first = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        second = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual((first[0], second[0]), (3, 3))
        self.assertEqual(first[1], ["example/app#12: requested a review with @coderabbitai review on aaa"])
        self.assertEqual(second[1], [])
        self.assertEqual([command for _, command in self.posts()], [["gh", "pr", "comment", "12", "-R", "example/app", "--body", TRIGGER]])
        self.given({"example/app#12": [draft(head="bbb")]})
        self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual(len(self.posts()), 1)
        self.given({"example/app#12": [draft(head="bbb", comments=[comment("C1", "coderabbitai", 60, REVIEW_FINISHED, bot=True)])]})
        self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual(len(self.posts()), 2)
        self.assert_only_triggers_posted()

    def test_a_refused_trigger_exits_2_and_is_tried_again_next_run(self) -> None:
        self.unthrottled()
        self.given({"example/app#12": [draft()]}, refuse_comment=True)
        status, lines, err = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual((status, lines), (2, []))
        self.assertIn("watch-prs: HTTP 403", err)
        self.assertEqual(len(self.posts()), 1)
        self.given({"example/app#12": [draft()]})
        self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual(len(self.posts()), 2)

    def test_a_stalled_trigger_that_landed_is_kept(self) -> None:
        self.unthrottled()
        landed = comment("C9", "me", 1, TRIGGER)
        self.given({"example/app#12": [[draft()], [draft(comments=[landed])]]}, stall_comments=1)
        with mock.patch.object(self.module, "GH_TIMEOUT_SECONDS", 0.3):
            status, lines, _ = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual((status, lines), (3, ["example/app#12: requested a review with @coderabbitai review on aaa"]))
        self.assertEqual(len(self.posts()), 1)

    def test_a_stalled_trigger_that_did_not_land_is_retried_once(self) -> None:
        self.unthrottled()
        self.given({"example/app#12": [draft()]}, stall_comments=1)
        with mock.patch.object(self.module, "GH_TIMEOUT_SECONDS", 0.3):
            status, lines, _ = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual((status, lines), (3, ["example/app#12: requested a review with @coderabbitai review on aaa"]))
        self.assertEqual(len(self.posts()), 2)
        self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual(len(self.posts()), 2)
        self.assert_only_triggers_posted()

    def test_a_trigger_stalling_twice_exits_2_and_releases_its_claim(self) -> None:
        self.unthrottled()
        self.given({"example/app#12": [draft()]}, stall_comments=2)
        with mock.patch.object(self.module, "GH_TIMEOUT_SECONDS", 0.3):
            status, _, err = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual(status, 2)
        self.assertIn("watch-prs: gh pr comment did not answer within 0.3s", err)
        self.assertEqual(len(self.posts()), 2)
        self.given({"example/app#12": [draft()]})
        self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual(len(self.posts()), 3)

    def test_request_review_skips_a_head_the_reviewer_already_reviewed(self) -> None:
        self.given({"example/app#12": [draft(reviews=[review("R0", "coderabbitai", "COMMENTED", -60, bot=True)])]})
        status, _, _ = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual(status, 3)
        self.assertEqual(self.posts(), [])

    def test_a_burst_of_pushes_requests_one_review_once_the_branch_settles(self) -> None:
        checks = [check_run("lint")]
        burst = [draft(head=head, checks=checks) for head in ("h1", "h2", "h3", "h4")]
        answered = draft(head="h4", checks=checks, comments=[comment("C1", "coderabbitai", 31 * MINUTE, REVIEW_FINISHED, bot=True)])
        self.given({"example/app#12": [burst, [answered]]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--interval", "5m", "--max-interval", "5m", "--timeout", "1h")
        expected = ["example/app#12: requested a review with @coderabbitai review on h4", "example/app#12: coderabbitai finished reviewing h4 with 0 findings"]
        self.assertEqual((status, lines), (0, expected))
        self.assertEqual([time - START for time, _ in self.posts()], [30 * MINUTE])

    def test_request_review_waits_for_checks_to_finish(self) -> None:
        running = draft(checks=[check_run("lint", status="IN_PROGRESS", conclusion=None)])
        self.given({"example/app#12": [[running] * 5 + [draft(checks=[check_run("lint")])]]})
        self.watch("example/app#12", "--request-review", "--interval", "5m", "--max-interval", "5m", "--timeout", "1h")
        self.assertEqual([time - START for time, _ in self.posts()], [25 * MINUTE])

    def test_a_new_head_waits_for_the_per_pr_cooldown(self) -> None:
        finished = comment("C1", "coderabbitai", 20 * MINUTE, REVIEW_FINISHED, bot=True)
        self.given({"example/app#12": [[draft(head="aaa")], [draft(head="aaa", comments=[finished]), draft(head="bbb", comments=[finished])]]})
        options = ("example/app#12", "--request-review", "--interval", "5m", "--max-interval", "5m", "--timeout", "2h")
        self.assertEqual(self.watch(*options)[1][-1], "example/app#12: coderabbitai finished reviewing aaa with 0 findings")
        self.watch(*options)
        self.assertEqual([time - START for time, _ in self.posts()], [15 * MINUTE, 75 * MINUTE])

    def test_request_review_shares_an_hourly_budget_across_pull_requests(self) -> None:
        (self.config / "agents" / "watch-pr").write_text("review-budget 1\n")
        self.given({"example/app#12": [draft()], "example/app#13": [draft(number=13)]})
        self.watch("example/app#12", "example/app#13", "--request-review", "--interval", "5m", "--max-interval", "5m", "--timeout", "2h")
        self.assertEqual([(time - START, command[3]) for time, command in self.posts()], [(15 * MINUTE, "12"), (75 * MINUTE, "13")])

    def test_a_rate_limit_on_any_pull_request_pauses_every_request(self) -> None:
        limited = comment("C0", "coderabbitai", 0, CURRENT_RATE_LIMIT.replace("8 minutes", "40 minutes"), bot=True)
        self.given({"example/app#12": [draft()], "example/app#13": [pull(number=13, comments=[limited])]})
        self.watch("example/app#12", "example/app#13", "--request-review", "--interval", "5m", "--max-interval", "5m", "--timeout", "1h")
        self.assertEqual([time - START for time, _ in self.posts()], [41 * MINUTE])

    def test_a_rate_limit_on_someone_elses_pull_request_pauses_nothing(self) -> None:
        limited = comment("C0", "coderabbitai", 0, CURRENT_RATE_LIMIT.replace("8 minutes", "40 minutes"), bot=True)
        self.given({"example/app#12": [draft()], "example/app#13": [pull(number=13, author="alice", comments=[limited])]})
        self.watch("example/app#12", "example/app#13", "--request-review", "--interval", "5m", "--max-interval", "5m", "--timeout", "1h")
        self.assertEqual([time - START for time, _ in self.posts()], [15 * MINUTE])

    def test_a_skipped_review_is_reported_once_and_never_requested_again(self) -> None:
        skip_reply = REPLY_HEADER.removesuffix("<details>\n") + "\nReview skipped: 245 files exceed the limit of 150."
        skipped = comment("C1", "coderabbitai", 16 * MINUTE, skip_reply, bot=True)
        self.given({"example/app#12": [[draft(head="aaa")], [draft(head="aaa", comments=[skipped])]]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--interval", "5m", "--max-interval", "5m", "--timeout", "1h")
        self.assertEqual(status, 0)
        self.assertEqual(lines[-1], "example/app#12: the reviewer skipped the review (https://github.com/example/app/pull/12#C1); not requesting it again on this pull request")
        self.given({"example/app#12": [draft(head="bbb", comments=[skipped])]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--interval", "5m", "--max-interval", "5m", "--timeout", "3h")
        self.assertEqual((status, lines, len(self.posts())), (3, [], 1))

    def test_a_skip_line_lost_to_a_failed_post_is_reported_next_run(self) -> None:
        self.unthrottled()
        skip_reply = REPLY_HEADER.removesuffix("<details>\n") + "\nReview skipped: 245 files exceed the limit of 150."
        self.given({"example/app#12": [draft(head="aaa")]})
        self.watch("example/app#12", "--request-review", "--timeout", "5m")
        skipped = draft(head="aaa", comments=[comment("C1", "coderabbitai", 400, skip_reply, bot=True)])
        self.given({"example/app#12": [skipped], "example/app#13": [draft(number=13)]}, refuse_comment=True)
        self.assertEqual(self.watch("example/app#12", "example/app#13", "--request-review", "--timeout", "5m")[0], 2)
        self.given({"example/app#12": [skipped]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual((status, lines[-1:]), (0, ["example/app#12: the reviewer skipped the review (https://github.com/example/app/pull/12#C1); not requesting it again on this pull request"]))

    def test_findings_are_held_until_the_review_finishes_then_reported_together(self) -> None:
        acknowledged = comment("C1", "coderabbitai", 15 * MINUTE, ACTION_PERFORMED, bot=True)
        finished = comment("C1", "coderabbitai", 15 * MINUTE, REVIEW_FINISHED, bot=True, updated=35 * MINUTE)
        findings = review("R1", "coderabbitai", "COMMENTED", 25 * MINUTE, bot=True, body=ACTIONABLE_REVIEW, inline=1)
        opened = thread("T1", [inline("RC1", "coderabbitai", 25 * MINUTE, "aaa")])
        human = comment("C2", "alice", 30 * MINUTE)
        reviewing = draft(comments=[acknowledged], reviews=[findings], threads=[opened])
        asked = draft(comments=[acknowledged, human], reviews=[findings], threads=[opened])
        done = draft(comments=[finished, human], reviews=[findings], threads=[opened])
        self.given({"example/app#12": [[draft()], [reviewing, reviewing, asked, done]]})
        options = ("example/app#12", "--request-review", "--interval", "5m", "--max-interval", "5m", "--timeout", "1h")
        status, lines, _ = self.watch(*options)
        self.assertEqual(status, 0)
        self.assertEqual(
            lines[1:],
            [
                "example/app#12: comment by alice https://github.com/example/app/pull/12#C2",
                "example/app#12: coderabbitai is still reviewing aaa: push nothing until its review is in",
            ],
        )
        status, lines, _ = self.watch(*options)
        self.assertEqual(status, 0)
        self.assertEqual(
            lines,
            [
                "example/app#12: coderabbitai finished reviewing aaa with 2 findings: settle all of them, then push once",
                "example/app#12: review (commented) by coderabbitai https://github.com/example/app/pull/12#R1",
                "example/app#12: unresolved thread by coderabbitai on src/app.py https://github.com/example/app/pull/12#RC1",
            ],
        )

    def test_green_waits_for_the_requested_review(self) -> None:
        checks = [check_run("lint")]
        finished = comment("C1", "coderabbitai", 20 * MINUTE, REVIEW_FINISHED, bot=True)
        self.given({"example/app#12": [[draft(checks=checks)], [draft(checks=checks), draft(checks=checks, comments=[finished])]]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--until-green", "--interval", "5m", "--max-interval", "5m", "--timeout", "1h")
        self.assertEqual(status, 0)
        self.assertEqual(lines[-1], "example/app#12: " + self.module.GREEN_DRAFT)
        self.assertEqual([time - START for time, _ in self.posts()], [15 * MINUTE])
        self.assertGreaterEqual(self.clock.now(), START + 20 * MINUTE)

    def test_an_edited_draft_skip_summary_is_not_an_answer(self) -> None:
        self.unthrottled()
        draft_skipped = SUMMARY.replace("## Walkthrough", "## Review skipped\n\nDraft detected.")
        summary = comment("C0", "coderabbitai", -3600, draft_skipped, bot=True, updated=60)
        finished = comment("C1", "coderabbitai", 20, REVIEW_FINISHED, bot=True)
        self.given({"example/app#12": [[draft(head="aaa")], [draft(head="bbb", comments=[summary, finished])]]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual((status, len(self.posts())), (0, 2))
        self.assertNotIn("skipped", " ".join(lines))

    def test_a_summary_edited_to_cover_a_review_answers_the_request(self) -> None:
        self.unthrottled()
        checks = [check_run("lint")]
        summary = comment("C0", "coderabbitai", -3600, reviewed_summary(BASE_SHA, REVIEWED_SHA), bot=True, updated=30)
        self.given({"example/app#12": [[draft(head=REVIEWED_SHA, checks=checks)], [draft(head=REVIEWED_SHA, checks=checks, comments=[summary])]]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--until-green", "--timeout", "30m")
        self.assertEqual((status, lines[-1]), (0, "example/app#12: " + self.module.GREEN_DRAFT))

    def test_a_clean_review_in_the_summary_is_reported_once_as_zero_findings(self) -> None:
        self.unthrottled()
        checks = [check_run("lint")]
        summary = comment("C0", "coderabbitai", -3600, reviewed_summary(BASE_SHA, REVIEWED_SHA), bot=True, updated=30)
        self.given({"example/app#12": [[draft(head=REVIEWED_SHA, checks=checks)], [draft(head=REVIEWED_SHA, checks=checks, comments=[summary])]]})
        options = ("example/app#12", "--request-review", "--timeout", "30m")
        status, lines, _ = self.watch(*options)
        self.assertEqual((status, lines[1:]), (0, ["example/app#12: coderabbitai finished reviewing 1111111 with 0 findings"]))
        self.assertEqual(self.watch(*options)[:2], (3, []))

    def test_a_clean_review_and_green_are_reported_together(self) -> None:
        self.unthrottled()
        checks = [check_run("lint")]
        summary = comment("C0", "coderabbitai", -3600, reviewed_summary(BASE_SHA, REVIEWED_SHA), bot=True, updated=30)
        self.given({"example/app#12": [[draft(head=REVIEWED_SHA, checks=checks)], [draft(head=REVIEWED_SHA, checks=checks, comments=[summary])]]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--until-green", "--timeout", "30m")
        expected = ["example/app#12: coderabbitai finished reviewing 1111111 with 0 findings", "example/app#12: " + self.module.GREEN_DRAFT]
        self.assertEqual((status, lines[1:]), (0, expected))

    def test_a_head_the_summary_already_reviewed_is_not_requested(self) -> None:
        self.unthrottled()
        summary = comment("C0", "coderabbitai", -3600, reviewed_summary(BASE_SHA, REVIEWED_SHA), bot=True, updated=-60)
        self.given({"example/app#12": [draft(head=REVIEWED_SHA, checks=[check_run("lint")], comments=[summary])]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--until-green", "--timeout", "30m")
        self.assertEqual((status, lines, self.posts()), (0, ["example/app#12: " + self.module.GREEN_DRAFT], []))

    def test_a_finished_review_is_reported_once_per_request(self) -> None:
        self.unthrottled()
        checks = [check_run("lint")]
        acknowledged = comment("C1", "coderabbitai", 1, ACTION_PERFORMED, bot=True)
        summary = comment("C0", "coderabbitai", -3600, reviewed_summary(BASE_SHA, REVIEWED_SHA), bot=True, updated=30)
        edited = comment("C0", "coderabbitai", -3600, reviewed_summary(BASE_SHA, REVIEWED_SHA), bot=True, updated=900)
        self.given({"example/app#12": [[draft(head=REVIEWED_SHA, checks=checks)], [draft(head=REVIEWED_SHA, checks=checks, comments=[summary, acknowledged])]]})
        options = ("example/app#12", "--request-review", "--timeout", "30m")
        self.assertEqual(self.watch(*options)[1][-1], "example/app#12: coderabbitai finished reviewing 1111111 with 0 findings")
        self.assertEqual(self.watch(*options, "--reset")[:2], (3, []))
        self.given({"example/app#12": [draft(head=REVIEWED_SHA, checks=checks, comments=[edited, acknowledged])]})
        self.assertEqual(self.watch(*options)[:2], (3, []))
        self.assertEqual(len(self.posts()), 1)

    def test_a_push_after_a_clean_review_is_not_held_as_still_reviewing(self) -> None:
        self.unthrottled()
        acknowledged = comment("C1", "coderabbitai", 1, ACTION_PERFORMED, bot=True)
        summary = comment("C0", "coderabbitai", -3600, reviewed_summary(BASE_SHA, REVIEWED_SHA), bot=True, updated=30)
        reviewed = draft(head=REVIEWED_SHA, checks=[check_run("lint")], comments=[summary, acknowledged])
        pushed = draft(head=FIXED_SHA, checks=[check_run("lint", conclusion="FAILURE")], comments=[summary, acknowledged])
        self.given({"example/app#12": [[draft(head=REVIEWED_SHA, checks=[check_run("lint")])], [reviewed, pushed]]})
        options = ("example/app#12", "--request-review", "--timeout", "30m")
        self.assertEqual(self.watch(*options)[1][-1], "example/app#12: coderabbitai finished reviewing 1111111 with 0 findings")
        self.assertEqual(self.watch(*options)[1], ["example/app#12: check failed: lint (failure) https://ci.example/lint"])

    def test_the_finished_line_names_the_head_that_was_reviewed(self) -> None:
        self.unthrottled()
        self.given({"example/app#12": [draft(head="aaa")]})
        self.assertEqual(self.watch("example/app#12", "--request-review", "--timeout", "5m")[0], 3)
        self.given({"example/app#12": [draft(head="bbb", comments=[comment("C1", "coderabbitai", 400, REVIEW_FINISHED, bot=True)])]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual(status, 0)
        self.assertEqual(lines[-1], "example/app#12: coderabbitai finished reviewing aaa with 0 findings")

    def test_a_held_green_names_a_review_not_requested_yet(self) -> None:
        checks = [check_run("lint", required=True), check_run("docs", status="IN_PROGRESS", conclusion=None)]
        self.given({"example/app#12": [draft(checks=checks)]})
        status, lines, err = self.watch("example/app#12", "--request-review", "--until-green", "--timeout", "1h")
        self.assertEqual((status, lines, self.posts()), (3, [], []))
        self.assertIn("example/app#12: green is held by a review of aaa not requested yet: its checks are still running", err)

    def test_a_timeout_says_what_holds_green(self) -> None:
        sonar = inline("RC1", "sonarqubecloud", -600, BASE_SHA, body="Remove this unused import.")
        self.given({"example/app#12": [pull(head=REVIEWED_SHA, checks=[check_run("lint")], threads=[thread("T1", [sonar], path="src/export.py")])]})
        status, lines, err = self.watch("example/app#12", "--until-green", "--timeout", "10m")
        self.assertEqual((status, lines), (3, []))
        held = "example/app#12: green is held by an unresolved thread by sonarqubecloud on src/export.py https://github.com/example/app/pull/12#RC1"
        self.assertEqual(err.splitlines(), [held, "watch-prs: no event within 10m"])

    def test_an_optional_failing_check_does_not_hold_green_forever(self) -> None:
        checks = [check_run("lint", required=True), check_run("docs", conclusion="FAILURE")]
        self.given({"example/app#12": [draft(checks=checks)]})
        options = ("example/app#12", "--request-review", "--until-green", "--timeout", "1h")
        self.assertEqual(self.watch(*options)[1], ["example/app#12: check failed: docs (failure) https://ci.example/docs"])
        status, lines, _ = self.watch(*options)
        self.assertEqual((status, lines, self.posts()), (0, ["example/app#12: " + self.module.GREEN_DRAFT], []))

    def test_an_old_request_file_without_a_seen_time_still_settles(self) -> None:
        state = self.state / "agents" / "watch-pr"
        state.mkdir(parents=True)
        (state / "example-app-12.json").write_text(json.dumps({"head": "aaa", "posted": None, "reposted": None, "reported": None}))
        self.given({"example/app#12": [draft()]})
        self.watch("example/app#12", "--request-review", "--interval", "5m", "--max-interval", "5m", "--timeout", "1h")
        self.assertEqual([time - START for time, _ in self.posts()], [15 * MINUTE])

    def test_a_request_answered_before_the_upgrade_is_not_reported_again(self) -> None:
        state = self.state / "agents" / "watch-pr"
        state.mkdir(parents=True)
        (state / "example-app-12.json").write_text(json.dumps({"head": "aaa", "posted": START - MINUTE, "reposted": None, "reported": None}))
        self.given({"example/app#12": [draft(comments=[comment("C1", "coderabbitai", 60, REVIEW_FINISHED, bot=True)])]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertNotIn("finished reviewing", " ".join(lines))

    def test_a_finished_line_lost_to_a_failed_post_is_reported_next_run(self) -> None:
        self.unthrottled()
        self.given({"example/app#12": [draft(head="aaa")]})
        self.watch("example/app#12", "--request-review", "--timeout", "5m")
        pushed = draft(head="bbb", comments=[comment("C1", "coderabbitai", 400, REVIEW_FINISHED, bot=True)])
        self.given({"example/app#12": [pushed]}, refuse_comment=True)
        self.assertEqual(self.watch("example/app#12", "--request-review", "--timeout", "5m")[0], 2)
        self.given({"example/app#12": [pushed]})
        self.assertIn("example/app#12: coderabbitai finished reviewing aaa with 0 findings", self.watch("example/app#12", "--request-review", "--timeout", "5m")[1])

    def test_still_reviewing_names_the_head_under_review(self) -> None:
        self.unthrottled()
        self.given({"example/app#12": [draft(head="aaa")]})
        self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.given({"example/app#12": [draft(head="bbb", checks=[check_run("lint", conclusion="FAILURE")])]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual(lines[-1], "example/app#12: coderabbitai is still reviewing aaa: push nothing until its review is in")

    def test_a_reviewer_reply_without_a_request_has_no_finished_header(self) -> None:
        running = [check_run("lint", status="IN_PROGRESS", conclusion=None)]
        answer = comment("C1", "coderabbitai", 30, "The export keeps rows with a null date on purpose.", bot=True)
        self.given({"example/app#12": [[draft(checks=running), draft(checks=running, comments=[answer])]]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--timeout", "1h")
        self.assertEqual((status, lines, self.posts()), (0, ["example/app#12: comment by coderabbitai https://github.com/example/app/pull/12#C1"], []))

    def test_request_review_skips_a_repository_marked_unreviewed(self) -> None:
        (self.config / "agents" / "watch-pr").write_text("unreviewed Example/App\n" + UNTHROTTLED)
        self.given({"example/app#12": [draft(checks=[check_run("lint")])], "example/other#13": [draft(number=13)]})
        status, lines, _ = self.watch("example/app#12", "example/other#13", "--request-review", "--until-green", "--timeout", "5m")
        self.assertEqual(status, 0)
        self.assertIn("example/app#12: green: checks passed and reviews settled; still a Draft, so ask the user whether to mark it Ready", lines)
        self.assertEqual([command for _, command in self.posts()], [["gh", "pr", "comment", "13", "-R", "example/other", "--body", TRIGGER]])

    def test_request_review_posts_the_first_configured_trigger(self) -> None:
        (self.config / "agents" / "review-triggers").write_text("# bots\n/review\n@coderabbitai review\n")
        self.unthrottled()
        self.given({"example/app#12": [draft()]})
        self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual([command[-1] for _, command in self.posts()], ["/review"])

    def test_a_trigger_that_is_not_configured_is_refused(self) -> None:
        self.given({"example/app#12": [pull()]})
        status, _, err = self.watch("example/app#12", "--request-review", "--trigger", "please review this")
        self.assertEqual(status, 2)
        self.assertIn("not a configured review trigger", err)
        self.assertEqual(self.posts(), [])

    def test_no_request_review_never_posts(self) -> None:
        self.given({"example/app#12": [pull(comments=[comment("C0", "coderabbitai", 60, CURRENT_RATE_LIMIT, bot=True)])]})
        self.watch("example/app#12", "--timeout", "30m")
        self.assertEqual(self.posts(), [])

    def test_rate_limit_waits_are_parsed(self) -> None:
        wait = self.module.rate_limit_wait
        self.assertEqual(wait(CURRENT_RATE_LIMIT), 480)
        self.assertEqual(wait(OLD_RATE_LIMIT), 595)
        self.assertEqual(wait(REPLY_RATE_LIMIT), 1080)
        self.assertIsNone(wait(SUMMARY))
        self.assertEqual(wait("Rate limited. Please wait **1 hour, 2 minutes and 3 seconds** before requesting another review."), 3723)
        self.assertEqual(wait("Review limit reached. **Next included review available in 45 seconds.**"), 45)
        self.assertEqual(wait("Review limit reached. Next included review available in 1.5 hours."), 5400)
        self.assertEqual(wait("Review limit reached. Next included review available in about 8 minutes."), 480)
        self.assertEqual(wait("Review limit reached. Next review available in about 8 minutes."), 480)
        self.assertIsNone(wait("The export will be available in 8 minutes."))
        self.assertIsNone(wait(SUMMARY.replace("keeps rows with a null date", "adds a login rate limit: after five failures the page says try again in 15 minutes")))
        self.assertIsNone(wait("Looks good to me"))

    def test_a_summary_about_rate_limits_is_not_a_rate_limit_notice(self) -> None:
        about = SUMMARY.replace("keeps rows with a null date", "adds a login rate limit: after five failures the page says please wait 15 minutes")
        before = comment("C0", "coderabbitai", -3600, SUMMARY, bot=True)
        edited = comment("C0", "coderabbitai", -3600, about, bot=True, updated=30)
        self.given({"example/app#12": [[draft(comments=[before])], [draft(comments=[edited])]]})
        status, _, _ = self.watch("example/app#12", "--request-review", "--timeout", "1h")
        self.assertEqual((status, len(self.posts())), (3, 1))

    def test_a_failed_landing_check_releases_the_claim_with_a_warning(self) -> None:
        self.unthrottled()
        self.given({"example/app#12": [draft()]}, stall_comments=1)
        with mock.patch.object(self.module, "GH_TIMEOUT_SECONDS", 0.3), mock.patch.object(self.module.Reviewer, "landed", side_effect=self.module.WatchError("gh api graphql failed")):
            status, _, err = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual(status, 2)
        self.assertEqual(err.count("warning"), 1, err)
        self.given({"example/app#12": [draft()]})
        self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual(len(self.posts()), 2)

    def test_a_rate_limit_edited_into_an_old_comment_reposts_once_after_the_wait(self) -> None:
        self.unthrottled()
        summary = comment("C0", "coderabbitai", -3600, SUMMARY, bot=True)
        limited = comment("C0", "coderabbitai", -3600, CURRENT_RATE_LIMIT, bot=True, updated=30)
        reviewed = draft(comments=[limited], reviews=[review("R1", "coderabbitai", "COMMENTED", 700, bot=True, body=ACTIONABLE_REVIEW, inline=1)])
        self.given({"example/app#12": [[draft(comments=[summary])], [draft(comments=[limited])], [reviewed]]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--timeout", "1h")
        self.assertEqual(status, 0)
        posts = self.posts()
        self.assertEqual(len(posts), 2)
        self.assertGreaterEqual(posts[1][0], START + 30 + 480 + self.module.RATE_LIMIT_MARGIN_SECONDS)
        self.assertEqual(
            lines,
            [
                "example/app#12: requested a review with @coderabbitai review on aaa",
                "example/app#12: the reviewer is rate limited; requesting again in 9m",
                "example/app#12: requested the review again after the rate limit",
                "example/app#12: coderabbitai finished reviewing aaa with 1 finding: settle all of them, then push once",
                "example/app#12: review (commented) by coderabbitai https://github.com/example/app/pull/12#R1",
            ],
        )
        self.assert_only_triggers_posted()

    def test_a_new_rate_limit_comment_is_absorbed_and_survives_a_restart(self) -> None:
        self.unthrottled()
        notice = comment("C1", "coderabbitai", 20, OLD_RATE_LIMIT, bot=True)
        reply = comment("C2", "alice", 40)
        self.given({"example/app#12": [[draft()], [draft(comments=[notice]), draft(comments=[notice, reply])], [draft(comments=[notice, reply])]]})
        status, lines, _ = self.watch("example/app#12", "--request-review")
        self.assertEqual(status, 0)
        self.assertEqual(len(lines), 3, lines)
        self.assertTrue(lines[1].startswith("example/app#12: the reviewer is rate limited; requesting again in "), lines)
        self.assertEqual(lines[2], "example/app#12: comment by alice https://github.com/example/app/pull/12#C2")
        self.assertEqual(len(self.posts()), 1)
        status, lines, _ = self.watch("example/app#12", "--request-review", "--timeout", "1h")
        self.assertEqual(status, 3)
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(lines[1], "example/app#12: requested the review again after the rate limit")
        posts = self.posts()
        self.assertEqual(len(posts), 2)
        self.assertGreaterEqual(posts[1][0], START + 20 + 595 + self.module.RATE_LIMIT_MARGIN_SECONDS)
        self.assert_only_triggers_posted()

    def test_a_second_rate_limit_is_reported_without_posting_again(self) -> None:
        self.unthrottled()
        limited = comment("C0", "coderabbitai", 30, CURRENT_RATE_LIMIT, bot=True)
        limited_again = comment("C0", "coderabbitai", 30, CURRENT_RATE_LIMIT, bot=True, updated=1200)
        self.given({"example/app#12": [[draft()], [draft(comments=[limited])], [draft(comments=[limited]), draft(comments=[limited_again])]]})
        status, lines, _ = self.watch("example/app#12", "--request-review", "--timeout", "1h")
        self.assertEqual(status, 0)
        self.assertEqual(lines[-1], "example/app#12: the reviewer is still rate limited after the review was requested again; not requesting again")
        self.assertEqual(len(self.posts()), 2)
        status, lines, _ = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual((status, lines), (3, []))
        self.assertEqual(len(self.posts()), 2)

    def test_a_rate_limit_longer_than_the_timeout_never_reposts(self) -> None:
        self.unthrottled()
        limited = comment("C0", "coderabbitai", 30, CURRENT_RATE_LIMIT, bot=True)
        self.given({"example/app#12": [[draft()], [draft(comments=[limited])]]})
        status, _, _ = self.watch("example/app#12", "--request-review", "--timeout", "5m")
        self.assertEqual(status, 3)
        self.assertEqual(len(self.posts()), 1)

    def test_the_timeout_exits_3(self) -> None:
        self.given({"example/app#12": [pull(checks=hold_on_parent_workflow())]})
        status, lines, err = self.watch("example/app#12", "--timeout", "2h")
        self.assertEqual((status, lines), (3, []))
        self.assertIn("watch-prs: no event within 2h", err)
        self.assertAlmostEqual(self.clock.now(), START + 7200, places=3)
        graphql_calls = [time for time, command in self.calls if command[1:3] == ["api", "graphql"]]
        gaps = [later - earlier for earlier, later in zip(graphql_calls, graphql_calls[1:])]
        self.assertEqual(gaps[0], 30)
        self.assertLessEqual(max(gaps), 300)
        self.assertGreater(max(gaps), 30)

    def test_a_gh_failure_exits_2_with_its_message(self) -> None:
        self.given({"example/app#12": [pull()]}, fail="GraphQL: Could not resolve to a PullRequest")
        status, _, err = self.watch("example/app#12")
        self.assertEqual(status, 2)
        self.assertIn("watch-prs: GraphQL: Could not resolve to a PullRequest", err)
        self.assertEqual(len(self.calls), self.module.GH_ATTEMPTS)

    def test_the_command_line_rejects_bad_arguments_and_times_out(self) -> None:
        environment = {**os.environ, **self.environment}
        self.given({"example/app#12": [pull()]})
        cases = [[], ["12"], ["example/app"], ["--timeout", "soon", "example/app#12"], ["--interval", "5s", "--timeout", "1s", "example/app#12"]]
        for arguments in cases:
            completed = subprocess.run([sys.executable, "-B", str(SCRIPT), *arguments], env=environment, capture_output=True, text=True)
            self.assertEqual(completed.returncode, 2, arguments)
            self.assertIn("watch-prs", completed.stderr, arguments)
        self.given({"example/app#12": [pull()]})
        completed = subprocess.run([sys.executable, "-B", str(SCRIPT), "--timeout", "0.2", "--interval", "10s", "example/app#12"], env=environment, capture_output=True, text=True)
        self.assertEqual(completed.returncode, 3, completed.stderr)


if __name__ == "__main__":
    unittest.main()
