from __future__ import annotations

import json
import re
import shutil
from typing import Any

from agent_hooks import event, shell

MISSING_MODULE = re.compile(r"ModuleNotFoundError: No module named '([\w.]+)'")
PYTHON = re.compile(r"python(\d+(\.\d+)?)?")
MODULE_OPTION = "-m"
TEST_RUNNERS = {"pytest", "unittest", "nose2"}
PACKAGES = {
    "attr": "attrs",
    "bs4": "beautifulsoup4",
    "cv2": "opencv-python",
    "dateutil": "python-dateutil",
    "docx": "python-docx",
    "dotenv": "python-dotenv",
    "fitz": "pymupdf",
    "jwt": "pyjwt",
    "magic": "python-magic",
    "OpenSSL": "pyopenssl",
    "PIL": "pillow",
    "pptx": "python-pptx",
    "serial": "pyserial",
    "skimage": "scikit-image",
    "sklearn": "scikit-learn",
    "yaml": "pyyaml",
    "zmq": "pyzmq",
}
SHARED_INTERPRETER = "Don't pip install into the shared interpreter."


def runs_test_module(words: list[str]) -> bool:
    return any(option == MODULE_OPTION and module in TEST_RUNNERS for option, module in zip(words, words[1:]))


def runs_python(command_line: str) -> bool:
    pythons = [command for command in shell.commands(command_line) if PYTHON.fullmatch(command.name)]

    return bool(pythons) and not any(runs_test_module(command.words) for command in pythons)


def advice(module: str, has_uv: bool) -> str:
    name = PACKAGES.get(module, module)
    provider = "" if module in PACKAGES else " if " + module + " is the package that provides it"

    if has_uv:
        return "Python has no " + module + " module here. Run the script with `uv run --with " + name + " python ...`" + provider + ", which uses a throwaway environment. " + SHARED_INTERPRETER

    return (
        "Python has no " + module + " module here. Install " + name + provider + " into a throwaway environment instead: "
        '`venv="$(mktemp -d)" && python3 -m venv "$venv" && "$venv/bin/pip" install ' + name + '`, then run the script with "$venv/bin/python". ' + SHARED_INTERPRETER
    )


def context(hook_event: dict[str, Any]) -> str:
    command = str(hook_event.get("tool_input", {}).get("command", ""))
    output = str(hook_event.get("error") or "") + json.dumps(hook_event.get("tool_response") or "")
    modules = dict.fromkeys(match.split(".")[0] for match in MISSING_MODULE.findall(output))

    if not modules or not runs_python(command):
        return ""

    has_uv = shutil.which("uv") is not None

    return "\n".join(advice(module, has_uv) for module in modules)


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()
    found = context(hook_event)

    if found:
        event.add_context(str(hook_event.get("hook_event_name") or "PostToolUseFailure"), found)

    return 0
