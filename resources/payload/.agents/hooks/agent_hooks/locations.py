from __future__ import annotations

import os
import pathlib


def config_file(hook_name: str) -> pathlib.Path:
    config_home = os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")

    return pathlib.Path(config_home) / "agents" / hook_name


def config_lines(hook_name: str) -> list[str]:
    config = config_file(hook_name)

    return config.read_text(encoding="utf-8").splitlines() if config.is_file() else []


def state_directory(hook_name: str) -> pathlib.Path:
    state_home = os.environ.get("XDG_STATE_HOME", pathlib.Path.home() / ".local" / "state")

    return pathlib.Path(state_home) / "agents" / hook_name


def cache_directory(hook_name: str) -> pathlib.Path:
    cache_home = os.environ.get("XDG_CACHE_HOME", pathlib.Path.home() / ".cache")

    return pathlib.Path(cache_home) / "agents" / hook_name
