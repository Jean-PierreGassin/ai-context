import json
import os
import pathlib
import shutil
import subprocess

import eng
import installs
from installs import succeeds


def sign_in_to_jira() -> None:
    email, token = os.environ.get("ACLI_EMAIL", ""), os.environ.get("ACLI_API_TOKEN", "")
    sign_in_seconds = 60

    if not (email and token and shutil.which("acli")) or succeeds(["acli", "jira", "auth", "status"], sign_in_seconds):
        return

    site = os.environ.get("ACLI_SITE") or email.rpartition("@")[2].split(".")[0] + ".atlassian.net"
    succeeds(["acli", "jira", "auth", "login", "--site", site, "--email", email, "--token"], sign_in_seconds, token)


def put_amp_first_in_devbox() -> None:
    amp_bin = pathlib.Path.home() / ".amp/bin"
    workspace = pathlib.Path.home() / "workspace"

    for config in [workspace / "devbox.json", *workspace.glob("*/devbox.json")]:
        try:
            first = str(json.loads(config.read_text()).get("env", {}).get("PATH", "")).split(":")[0]
        except (OSError, ValueError, AttributeError):
            continue

        if not first.startswith("$PWD/") or not amp_bin.is_dir():
            continue

        relative = first.removeprefix("$PWD/")
        missing = [entry for entry in amp_bin.iterdir() if not os.path.lexists(config.parent / relative / entry.name)]
        (config.parent / relative).mkdir(parents=True, exist_ok=True)

        for entry in missing:
            (config.parent / relative / entry.name).symlink_to(entry)

        git_path = ["git", "-C", str(config.parent), "rev-parse", "--git-path", "info/exclude"]
        exclude = subprocess.run(git_path, capture_output=True, text=True, check=False).stdout.strip()

        if exclude and missing:
            (config.parent / exclude).parent.mkdir(parents=True, exist_ok=True)

            with (config.parent / exclude).open("a") as file:
                file.writelines(f"/{relative}/{entry.name}\n" for entry in missing)


if __name__ == "__main__":
    for step in (sign_in_to_jira, put_amp_first_in_devbox):
        try:
            step()
        except OSError:
            pass

    eng.install_hook(should_remove=False)
    installs.install_for(installs.languages())
