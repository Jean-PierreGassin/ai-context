import dataclasses
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

from changes import try_git

ONLY_READS = f'"{sys.executable}" -B "{pathlib.Path(__file__).with_name("read_only.py")}"'


def strict_object(properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": [*properties], "additionalProperties": False}


def run(command: list[str], folder: str, text: str) -> subprocess.CompletedProcess[str]:
    no_pane = {name: value for name, value in os.environ.items() if name != "REX_BLOCK"}

    return subprocess.run(command, cwd=folder, env=no_pane, input=text, capture_output=True, text=True, check=False)


@dataclasses.dataclass
class Way:
    pictures: tuple[str, ...] = ()
    budget: float = 5
    is_cheap: bool = False
    runs_code: bool = False


def ask_claude(folder: str, text: str, schema: dict, way: Way) -> str:
    hooks = [{"matcher": ".*", "hooks": [{"type": "command", "command": ONLY_READS, "onFailure": "block"}]}]
    reading = ["--permission-mode", "dontAsk", "--settings", json.dumps({"hooks": {"PreToolUse": hooks}})]
    command = ["claude", "-p", "--no-session-persistence", "--output-format", "json", "--setting-sources", "user"]
    command += ["--permission-mode", "auto"] if way.runs_code else reading
    command += ["--model", "sonnet"] if way.is_cheap else []
    command += ["--json-schema", json.dumps(schema), "--max-budget-usd", str(way.budget)]
    result = run(command, folder, text)

    return json.dumps(json.loads(result.stdout).get("structured_output")) if result.returncode == 0 else ""


def ask_codex(folder: str, text: str, schema: dict, way: Way) -> str:
    hook = f'[{{matcher=".*",hooks=[{{type="command",command={json.dumps(ONLY_READS)}}}]}}]'

    with tempfile.TemporaryDirectory() as scratch:
        shape, answer = pathlib.Path(scratch, "schema.json"), pathlib.Path(scratch, "answer.json")
        shape.write_text(json.dumps(schema))
        command = ["codex", "exec", "--ephemeral", "--skip-git-repo-check"]
        command += ["--cd", folder if way.runs_code else scratch, "--sandbox", "workspace-write"]
        command += ["-c", "sandbox_workspace_write.network_access=true"]
        command += [] if way.runs_code else ["--dangerously-bypass-hook-trust", "-c", f"hooks.PreToolUse={hook}"]
        command += ["-c", "model_reasoning_effort=low"] if way.is_cheap else []
        command += ["--output-schema", str(shape), "--output-last-message", str(answer)]
        command += [word for picture in way.pictures for word in ("--image", picture)]
        run([*command, "-"], folder, f"Work in {folder}.\n\n{text}")

        return answer.read_text() if answer.is_file() else ""


def ask(folder: str, text: str, schema: dict, way: Way | None = None) -> dict:
    asking = {"claude": ask_claude, "codex": ask_codex}
    answers = (
        ask_agent(folder, text, schema, way or Way()) for name, ask_agent in asking.items() if shutil.which(name)
    )

    return next((json.loads(answer) for answer in answers if answer and answer != "null"), {})


def work(folder: str, text: str, budget: float) -> str:
    git_folder = try_git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")
    claude = ["claude", "-p", "--permission-mode", "auto", "--max-budget-usd", str(budget)]
    codex = ["codex", "exec", "--sandbox", "workspace-write", "--add-dir", git_folder]
    codex += ["-c", "sandbox_workspace_write.network_access=true", "-"]

    results = (run(command, folder, text) for command in (claude, codex) if shutil.which(command[0]))

    return next((result.stdout.strip() for result in results if result.returncode == 0), "")
