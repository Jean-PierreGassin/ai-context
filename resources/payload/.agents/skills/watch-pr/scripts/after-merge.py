#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib.util
import json
import pathlib
import sys
import types

RELEASE_SCRIPT = pathlib.Path(__file__).resolve().with_name("release.py")
TITLE_LENGTH = 40


def load_release() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("watch_pr_release", RELEASE_SCRIPT)

    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {RELEASE_SCRIPT}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    return module


def change_name(release: types.ModuleType, repository: str, commit: str) -> str:
    pulls = json.loads(release.gh(f"repos/{repository}/commits/{commit}/pulls") or "[]")
    merged = [pull for pull in pulls if pull.get("merged_at")]
    landed = [pull for pull in merged if str(pull.get("merge_commit_sha") or "").lower().startswith(commit.lower())]

    for pull in landed or merged:
        return f'#{pull["number"]} "{shortened(str(pull["title"]))}"'

    details = json.loads(release.gh(f"repos/{repository}/commits/{commit}"))
    subject = str(details["commit"]["message"]).partition("\n")[0].strip()

    return f'"{shortened(subject)}"' if subject else ""


def shortened(title: str) -> str:
    if len(title) <= TITLE_LENGTH:
        return title

    return (title[: TITLE_LENGTH + 1].rpartition(" ")[0] or title[:TITLE_LENGTH]).rstrip() + "…"


def named_change(release: types.ModuleType, repository: str, commit: str) -> str:
    try:
        return change_name(release, repository, commit)
    except (release.Refusal, ValueError, KeyError, TypeError) as error:
        print(f"Could not name the change at {commit[: release.SHORT_SHA_LENGTH]}: {error}", file=sys.stderr)
        return ""


def next_step(release: types.ModuleType, repository: str, commit: str) -> str:
    release.check_commit(commit)
    settings = release.find_settings(repository)

    label = repository.rpartition("/")[2]

    if settings is None:
        return f"No release configured for {label}."

    if settings.provider == release.DEPLOYS_ON_MERGE:
        name = named_change(release, repository, commit)
        return f"{label} {name or commit[: release.SHORT_SHA_LENGTH]} ships on merge; nothing to release."

    release.provider_for(settings)
    name = named_change(release, repository, commit)

    if name.startswith("#"):
        return f"Release {label} {name} to production?"

    return release.release_question(label, commit, name)


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="after-merge.py", description="Print the line to end the reply with after a merge, from the repository's release settings.", allow_abbrev=False)
    parser.add_argument("repository", help="owner/repo")
    parser.add_argument("commit", help="the merge commit on the default branch, 7 to 40 hex characters")
    options = parser.parse_args(arguments)
    release = load_release()

    try:
        print(next_step(release, options.repository, options.commit))
    except release.Refusal as refusal:
        print(f"Refused: {refusal}", file=sys.stderr)
        return release.REFUSED

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
