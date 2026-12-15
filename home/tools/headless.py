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


def run(
    command: list[str], folder: str, text: str, given: dict | None = None, seconds: float | None = None
) -> str | None:
    no_pane = {name: value for name, value in os.environ.items() if name != "REX_BLOCK"} | (given or {})

    try:
        done = subprocess.run(
            command, cwd=folder, env=no_pane, input=text, capture_output=True, text=True, check=False, timeout=seconds
        )
    except subprocess.TimeoutExpired:
        return None

    return done.stdout.strip() if done.returncode == 0 else None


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
    output = run(command, folder, text)

    return json.dumps(json.loads(output).get("structured_output")) if output else ""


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


def fits(value: object, schema: dict) -> bool:
    kind = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int}[schema["type"]]

    if (
        not isinstance(value, kind)
        or isinstance(value, bool) != (kind is bool)
        or ("enum" in schema and value not in schema["enum"])
    ):
        return False

    if isinstance(value, dict):
        return value.keys() == schema["properties"].keys() and all(
            fits(value[key], part) for key, part in schema["properties"].items()
        )

    return not isinstance(value, list) or all(fits(item, schema["items"]) for item in value)


def ask_amp(folder: str, text: str, schema: dict, way: Way) -> str:
    seconds_per_dollar = 120

    with tempfile.TemporaryDirectory() as scratch:
        shape, answer = pathlib.Path(scratch, "schema.json"), pathlib.Path(scratch, "answer.json")
        shape.write_text(json.dumps(schema))
        kind = " ".join(name for name, wanted in (("cheap", way.is_cheap), ("read", not way.runs_code)) if wanted)
        given = {"AI_CONTEXT_ANSWER": str(answer), "AI_CONTEXT_SCHEMA": str(shape), "AI_CONTEXT_WAY": kind}
        pictures = "".join(f"\nPicture: {picture}" for picture in way.pictures)
        command = ["amp", "-m", "ai-context", "--plugin-ready-timeout", "30"]
        command += ["--label", "ai-context", "-x"]
        run(command, folder, f"Work in {folder}.{pictures}\n\n{text}", given, way.budget * seconds_per_dollar)
        try:
            found = json.loads(answer.read_text())
        except (OSError, ValueError):
            return ""

        return json.dumps(found) if fits(found, schema) else ""


def ask(folder: str, text: str, schema: dict, way: Way | None = None) -> dict:
    asking = {"claude": ask_claude, "codex": ask_codex, "amp": ask_amp}
    answers = (
        ask_agent(folder, text, schema, way or Way()) for name, ask_agent in asking.items() if shutil.which(name)
    )

    return next((json.loads(answer) for answer in answers if answer and answer != "null"), {})


def work(folder: str, text: str, budget: float) -> str:
    git_folder = try_git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")
    claude = ["claude", "-p", "--permission-mode", "auto", "--max-budget-usd", str(budget)]
    codex = ["codex", "exec", "--sandbox", "workspace-write", "--add-dir", git_folder]
    codex += ["-c", "sandbox_workspace_write.network_access=true", "-"]

    results = (run(command, folder, text) for command in (claude, codex, ["amp", "-x"]) if shutil.which(command[0]))

    return next((output for output in results if output is not None), "")
