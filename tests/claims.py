#!/usr/bin/env python3
from __future__ import annotations

import importlib
import pathlib
import sys

sys.dont_write_bytecode = True
repository_root = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repository_root / "resources/payload/.agents/hooks"))
sys.path.insert(0, str(repository_root / "tests/third_party/andon"))
sys.modules["claim_check_hook"] = importlib.import_module("agent_hooks.third_party.andon.claim_check_hook")
andon = importlib.import_module("agent_hooks.andon")


def check_adapter() -> None:
    assert andon.completion_claims("Done.") == ["Done."]
    assert andon.markdown_code_spans("see `x`") == [(4, 7)]


def check_ready() -> None:
    claims = {
        "It's ready for review.": ["It's ready for review"],
        "The PR is ready to merge.": ["is ready"],
        "Ready for review.": ["Ready for review."],
        "Done and verified.": ["Done and verified."],
        "I checked it before, and the migration is done.": ["is done"],
        "Once you asked, I fixed it. The migration is done.": ["is done"],
    }
    statuses = [
        "The worktree is ready.",
        "The worktree is ready at /tmp/work, so I'll start there.",
        "The dev server is ready on port 8000.",
        "Your branch is ready. Next I write the test.",
        "Is it ready for review?",
        "Run `echo it's ready for review` to see it.",
        'That stop-hook flag was about my wording ("Once either is done"), not unfinished work.',
        "Once either is done, I'll approve the hold.",
        "When the migration is done, the reset can run.",
        "If the backfill is complete by then, I'll merge it.",
        "I'll report back after the deploy is finished.",
        "Wait until the suite is done before pushing.",
    ]
    expect_claims(claims, statuses)


def check_handoffs_and_states() -> None:
    claims = {
        "The change is ready for your review. Nothing is committed.": ["is ready"],
        "The branch is ready for you to merge.": ["is ready"],
        "I fixed the #42 one and have a question about #43.": ["I fixed the #42 one and have a question about #43"],
        "Bug #42 is fixed.": ["is fixed"],
        "**Service:** all review findings are fixed, the latest in abc123.": ["are fixed"],
        "PR #12 is now ready for review.": ["is now ready"],
        "I opened PR #12 and everything is done.": ["is done"],
        "Everything is Done.": ["is Done"],
        "I opened PR #12, everything is done.": ["is done"],
        "The bug in PR #12 is fixed.": ["is fixed"],
        "Everything is Done on my side.": ["is Done"],
    }
    statuses = [
        "PR [app#12](https://example.com/org/app/pull/12) is now Ready for review.",
        "All 4 review threads on #12 are resolved, with no replies posted.",
        "The ticket is now Done in the tracker.",
        "The release is Complete on the dashboard.",
    ]
    expect_claims(claims, statuses)


def expect_claims(claims: dict[str, list[str]], statuses: list[str]) -> None:
    for message, expected in claims.items():
        found = andon.completion_claims(message)
        assert found == expected, message + " found " + str(found)

    for message in statuses:
        found = andon.completion_claims(message)
        assert not found, message + " found " + str(found)


def main() -> int:
    check_adapter()
    check_ready()
    check_handoffs_and_states()

    claim_corpus = importlib.import_module("test_claim_corpus")
    tests = [getattr(claim_corpus, name) for name in dir(claim_corpus) if name.startswith("test_")]
    failed = []

    for test in tests:
        try:
            test()
        except AssertionError as error:
            failed.append(test.__name__ + ": " + str(error))

    if failed:
        print("\n".join("FAIL " + failure for failure in failed), file=sys.stderr)
        return 1

    print(f"claim corpus tests passed ({len(tests)} tests, {len(claim_corpus.CORPUS)} sentences)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
