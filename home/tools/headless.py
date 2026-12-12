import json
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
    return subprocess.run(command, cwd=folder, input=text, capture_output=True, text=True, check=False)


def ask_claude(folder: str, text: str, schema: dict, budget: float) -> str:
    hook = {"matcher": ".*", "hooks": [{"type": "command", "command": ONLY_READS, "onFailure": "block"}]}
    command = ["claude", "-p", "--no-session-persistence", "--permission-mode", "dontAsk", "--output-format", "json"]
    command += ["--setting-sources", "user", "--settings", json.dumps({"hooks": {"PreToolUse": [hook]}})]
    command += ["--json-schema", json.dumps(schema), "--max-budget-usd", str(budget)]
    result = run(command, folder, text)

    return json.dumps(json.loads(result.stdout).get("structured_output")) if result.returncode == 0 else ""


def ask_codex(folder: str, text: str, schema: dict, pictures: list[str]) -> str:
    hook = f'[{{matcher=".*",hooks=[{{type="command",command={json.dumps(ONLY_READS)}}}]}}]'

    with tempfile.TemporaryDirectory() as scratch:
        shape, answer = pathlib.Path(scratch, "schema.json"), pathlib.Path(scratch, "answer.json")
        shape.write_text(json.dumps(schema))
        command = [
            "codex",
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--cd",
            scratch,
            "--sandbox",
            "workspace-write",
        ]
        command += ["-c", "sandbox_workspace_write.network_access=true", "-c", f"hooks.PreToolUse={hook}"]
        command += [
            "--dangerously-bypass-hook-trust",
            "--output-schema",
            str(shape),
            "--output-last-message",
            str(answer),
        ]
        command += [word for picture in pictures for word in ("--image", picture)]
        run([*command, "-"], folder, f"Work in {folder}.\n\n{text}")

        return answer.read_text() if answer.is_file() else ""


def ask(folder: str, text: str, schema: dict, pictures: list[str] | None = None, budget: float = 5) -> dict:
    asking = {
        "claude": lambda: ask_claude(folder, text, schema, budget),
        "codex": lambda: ask_codex(folder, text, schema, pictures or []),
    }
    answers = (ask_agent() for program, ask_agent in asking.items() if shutil.which(program))

    return next((json.loads(answer) for answer in answers if answer and answer != "null"), {})


def work(folder: str, text: str, budget: float) -> str:
    git_folder = try_git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")
    with_network = ["-c", "sandbox_workspace_write.network_access=true"]
    claude = ["claude", "-p", "--permission-mode", "auto", "--max-budget-usd", str(budget)]
    codex = ["codex", "exec", "--sandbox", "workspace-write", *with_network, "--add-dir", git_folder, "-"]

    results = (run(command, folder, text) for command in (claude, codex) if shutil.which(command[0]))

    return next((result.stdout.strip() for result in results if result.returncode == 0), "")
