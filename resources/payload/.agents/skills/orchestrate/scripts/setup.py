#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib
import os
import pathlib
import shutil
import sys

INSTALL_ROOT_DEPTH = 4
SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
intake = importlib.import_module("intake")
locations = importlib.import_module("agent_hooks.locations")
release_gate = importlib.import_module("agent_hooks.release_gate")
state = importlib.import_module("agent_hooks.state")

DECLINED = "declined_watching"


def settings_path() -> pathlib.Path:
    return locations.config_file(board.STATE_NAME)


def has_settings() -> bool:
    return settings_path().exists() or settings_path().is_symlink()


def signed_in_account() -> str:
    found = intake.run_json(["gh", "api", "user"])

    return str(found.get("login") or "") if isinstance(found, dict) else ""


def own_pulls(account: str) -> str:
    return "is:pr is:open user:" + account


def watching_lines(account: str) -> list[str]:
    return ['intake github "' + own_pulls(account) + '"', "intake issues " + account]


def watch_problem(account: str) -> str:
    sign_in = "sign in to GitHub by typing `! gh auth login` here, then start again"

    if not shutil.which("gh"):
        return "install the GitHub command-line tool (`gh`), then " + sign_in

    if not account:
        return "GitHub did not say who is signed in; check this machine is online, or " + sign_in

    return "" if intake.github_items(own_pulls(account)) is not None else "GitHub did not answer, so nothing was saved; start again in a minute"


def live_repositories(account: str) -> list[str]:
    deploys_on_merge = "auto"
    released = [fields[0] for line in locations.config_lines("release") if (fields := line.partition("#")[0].split())]
    owned = [repository for repository in dict.fromkeys(released) if repository.lower().startswith(account.lower() + "/")]

    return [repository for repository in owned if (release_gate.release_line(repository) or ("", ""))[0] == deploys_on_merge]


def starting_settings(account: str) -> str:
    live = ["category live-" + repository.partition("/")[2] + " L2 " + repository for repository in live_repositories(account)]
    lines = [
        "# New pull requests and issues in the repositories this account owns.",
        *watching_lines(account),
        "",
        "# L1 is pushed without asking, L2 waits for the user to read it, L3 is the user's decision.",
        *live,
        "category personal L1 " + account + "/*",
        "",
        "# Risky changes wait for the user whatever the repository.",
        "trigger database-migration L2 path *migrat*/*",
        "trigger ci-workflow L2 path .github/workflows/*",
        "trigger env-file L3 path *.env*",
    ]

    return "\n".join(lines) + "\n"


def explanation(account: str) -> list[str]:
    live = live_repositories(account)

    return [
        "set up: I watch for new pull requests in the GitHub repositories " + account + " owns",
        "set up: I start work on a new issue you write there when it is for active work (the repository had a push in the last 30 days), and show you anyone else's first",
        "set up: an ordinary finished change is pushed as a Draft pull request without asking you",
        "set up: a change waits for you to read it first when it touches database migrations or CI workflows" + (", or when merging it deploys production (" + ", ".join(live) + ")" if live else ""),
        "set up: a change to an env file is always your decision",
    ]


def create_settings(account: str) -> None:
    settings_path().parent.mkdir(parents=True, exist_ok=True)

    with open(settings_path(), "x", encoding="utf-8") as settings:
        settings.write(starting_settings(account))


def add_settings(lines: list[str]) -> None:
    existing = settings_path().read_text(encoding="utf-8") if settings_path().exists() else ""
    separator = "\n" if existing and not existing.endswith("\n") else ""
    settings_path().parent.mkdir(parents=True, exist_ok=True)

    with open(settings_path(), "a", encoding="utf-8") as settings:
        settings.write(separator + "\n".join(lines) + "\n")


def is_watching() -> bool:
    return any(intake.sources())


def answers() -> state.JsonStore:
    return state.JsonStore(board.STATE_NAME, "answers", locations.state_directory(board.STATE_NAME) / "setup")


def open_questions() -> list[str]:
    watch_question = [
        "ask: Nothing tells me about new work yet. Shall I watch the pull requests and issues in the GitHub repositories you own, and start on new issues you write for active work?",
        "  yes: setup.py watch",
        "  no: setup.py skip",
    ]

    return [] if is_watching() or answers().load().get(DECLINED) else watch_question


def check() -> int:
    if not os.environ.get("REX_BLOCK") or not shutil.which("rex"):
        print("needs: open this session in a Rex tab; the orchestrator runs every other session through Rex")
        return 1

    if not has_settings():
        account = signed_in_account()
        problem = watch_problem(account)

        if problem:
            print("needs: " + problem)
            return 1

        create_settings(account)
        print("\n".join(explanation(account)))

    print("\n".join(open_questions() or ["ready"]))

    return 0


def watch() -> int:
    if is_watching():
        print("setup: " + str(settings_path()) + " already says what to watch", file=sys.stderr)
        return 1

    account = signed_in_account()
    problem = watch_problem(account)

    if problem:
        print("setup: " + problem, file=sys.stderr)
        return 1

    add_settings(watching_lines(account))
    print("\n".join(explanation(account)[:2]))

    return 0


def skip() -> int:
    answers().update(lambda given: given.update({DECLINED: True}))
    print("set up: I will not watch GitHub, and will not ask again")

    return 0


def main(arguments: list[str]) -> int:
    options = argparse.ArgumentParser(description="Set this machine up for the orchestrator and print what only the user can answer.")
    commands = options.add_subparsers(dest="command")
    commands.add_parser("watch", help="watch the pull requests and issues in the repositories the signed-in GitHub account owns")
    commands.add_parser("skip", help="remember that the user does not want anything watched")
    chosen = options.parse_args(arguments)

    return {"watch": watch, "skip": skip}.get(chosen.command, check)()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
