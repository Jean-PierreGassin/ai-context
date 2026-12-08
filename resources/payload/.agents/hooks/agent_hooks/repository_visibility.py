from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
import time

from agent_hooks import locations, repository
from agent_hooks.state import JsonStore

HOOK_NAME = "public-repo-guard"
GH_TIMEOUT_SECONDS = 3
CACHE_SECONDS = 24 * 60 * 60
DEFAULT_HOST = "github.com"
NOT_PUBLIC = {"PRIVATE", "INTERNAL"}
GH_REMOTE_ORDER = ("upstream", "github", "origin")
REMOTE_URL = re.compile(r"^(?:[a-z][\w+.-]*://)?(?:[^@/]+@)?([^/:@]+)(?::\d+)?[:/](.+?)(?:\.git)?/?$", re.IGNORECASE)
ITEM_URL = re.compile(r"^https?://([^/]+)/([^/]+/[^/]+)/(?:pull|issues)/\d+", re.IGNORECASE)


def qualified(host: str, name: str) -> str:
    return name if host.lower() == DEFAULT_HOST else host + "/" + name


def from_url(url: str) -> str:
    match = REMOTE_URL.match(url.strip())

    if not match or match.group(2).count("/") != 1:
        return ""

    return qualified(match.group(1), match.group(2))


def from_name(name: str) -> str:
    if "://" in name or "@" in name:
        return from_url(name)

    return name.strip().removeprefix(DEFAULT_HOST + "/")


def from_item_url(url: str) -> str:
    match = ITEM_URL.match(url)

    return qualified(match.group(1), match.group(2)) if match else ""


def gh_default(directory: str) -> str:
    entries = repository.git(directory, "config", "--get-regexp", r"^remote\..*\.(url|gh-resolved)$").splitlines()
    urls: dict[str, str] = {}
    resolved: list[str] = []

    for entry in entries:
        key, _, value = entry.partition(" ")
        name, _, setting = key.removeprefix("remote.").rpartition(".")

        if setting == "url":
            urls[name] = value
        else:
            resolved.append(name)

    names = [*resolved, *GH_REMOTE_ORDER, *urls]

    return next((from_url(urls[name]) for name in names if name in urls), "")


def asked(name: str) -> str:
    if not shutil.which("gh"):
        return ""

    try:
        completed = subprocess.run(
            ["gh", "repo", "view", name, "--json", "visibility", "--jq", ".visibility"],
            env={**os.environ, "GH_PROMPT_DISABLED": "1"},
            capture_output=True,
            text=True,
            timeout=GH_TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""

    return completed.stdout.strip().upper() if completed.returncode == 0 else ""


@functools.cache
def visibility(name: str) -> str:
    if not name:
        return ""

    store = JsonStore(HOOK_NAME, "visibility", locations.cache_directory(HOOK_NAME))
    cached = store.load().get(name)

    if isinstance(cached, dict) and time.time() - float(cached.get("checked", 0)) < CACHE_SECONDS:
        return str(cached.get("visibility", ""))

    found = asked(name)

    if found:
        store.update(lambda stored: stored.update({name: {"visibility": found, "checked": time.time()}}))

    return found


def is_private(name: str) -> bool:
    return visibility(name) in NOT_PUBLIC
