#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib.util
import pathlib
import sys
import types

RELEASE_SCRIPT = pathlib.Path(__file__).resolve().with_name("release.py")


def load_release() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("watch_pr_release", RELEASE_SCRIPT)

    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {RELEASE_SCRIPT}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    return module


def next_step(release: types.ModuleType, repository: str, commit: str) -> str:
    release.check_commit(commit)
    settings = release.find_settings(repository)

    if settings is None:
        return f"No release is configured for {repository} in {release.settings_path()}."

    if settings.provider == release.DEPLOYS_ON_MERGE:
        return f"{repository} deploys on merge, so {commit[: release.SHORT_SHA_LENGTH]} ships to production without a release step."

    release.provider_for(settings)

    return release.release_question(repository, commit)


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
