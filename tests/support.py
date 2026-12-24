import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

TOOLS = pathlib.Path(__file__).parents[1] / "home" / "tools"
sys.path.insert(0, str(TOOLS))


def write_files(root: pathlib.Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


class ToolTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name).resolve()
        self.home = self.folder / "home"
        self.settings = self.home / ".config" / "agents"
        self.state = self.home / ".local" / "state" / "agents"
        self.programs = self.folder / "bin"
        self.programs.mkdir()
        self.settings.mkdir(parents=True)
        outer = ("GIT_", "XDG_", "REX_", "AMP_")
        kept = {name: value for name, value in os.environ.items() if not name.startswith(outer)}
        roles = [f"GIT_{role}" for role in ("AUTHOR", "COMMITTER")]
        identity = {f"{role}_{key}": "t@example.com" for role in roles for key in ("NAME", "EMAIL")}
        python = pathlib.Path(sys.executable).parent
        self.environment = kept | identity | {"HOME": str(self.home), "PATH": f"{self.programs}:{python}:/usr/bin:/bin"}
        self.environment["ENG_MISE_URL"] = f"file://{self.folder}/no-mise"
        self.repo = self.folder / "thing"
        self.git("init", "-q", "-b", "main", str(self.repo), at=self.folder)
        self.commit({"app.txt": "one\n"}, "start")
        self.git("init", "-q", "--bare", str(self.folder / "owner" / "thing.git"), at=self.folder)
        self.git("remote", "add", "origin", str(self.folder / "owner" / "thing.git"))
        self.git("push", "-q", "origin", "main")
        self.git("remote", "set-head", "origin", "main")
        self.git("switch", "-q", "-c", "feature")

    def git(self, *arguments: str, at: pathlib.Path | None = None) -> str:
        command = ["git", "-C", str(at or self.repo), *arguments]
        done = subprocess.run(command, env=self.environment, capture_output=True, text=True, check=True)

        return done.stdout.strip()

    def write(self, files: dict[str, str], root: pathlib.Path | None = None) -> None:
        write_files(root or self.repo, files)

    def commit(self, files: dict[str, str], message: str = "change") -> str:
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

        return self.git("rev-parse", "HEAD")

    def program(self, name: str, body: str) -> None:
        path = self.programs / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def tool(self, name: str, *arguments: str, text: str = "") -> subprocess.CompletedProcess[str]:
        script = TOOLS / f"{name}.py" if name != "bloat" else TOOLS.parents[1] / "bloat.py"
        command = [sys.executable, "-B", str(script), *arguments]

        return subprocess.run(
            command, cwd=self.repo, env=self.environment, input=text, capture_output=True, text=True, check=False
        )

    def prints(self, wanted: str, *command: str, text: str = "") -> None:
        self.assertIn(wanted, self.tool(*command, text=text).stdout)


class GuardCase(ToolTest):
    def decide(self, command: str, agent: str = "claude", session: str = "", cwd: str = "") -> tuple[str, str]:
        event = {"tool_name": "Bash", "cwd": cwd or str(self.repo), "session_id": session}
        event["tool_input"] = {"command": command}
        done = self.tool("guard", agent, text=json.dumps(event))
        self.assertEqual("", done.stderr)
        output = json.loads(done.stdout or '{"hookSpecificOutput": {}}')["hookSpecificOutput"]

        return output.get("permissionDecision", "pass"), output.get("permissionDecisionReason", "")

    def expect(self, wanted: str, *commands: str) -> None:
        for command in commands:
            with self.subTest(command):
                self.assertEqual(wanted, self.decide(command)[0])

    def explain(self, wanted: str, command: str) -> None:
        self.assertIn(wanted, self.decide(command)[1])


class CheckCase(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.evidence = self.folder / "evidence"
        self.environment.setdefault("REX_BLOCK", "mine")
        self.write({"goal.md": "Say two.\n"}, self.evidence)
        self.reviewer()

    def finding(self, problem: str, severity: str = "important", status: str = "confirmed") -> dict:
        return {"place": "app.txt:1", "problem": problem, "status": status, "severity": severity, "proof": ""}

    def reviewer(
        self, *findings: dict, suspected: int = 1, is_changing_data: bool = False, earlier: list | None = None
    ) -> None:
        suspects = [{"place": "app.txt:1", "problem": "Maybe.", "how_to_show": "cat app.txt"}] * suspected
        self.answers = {
            "find": {"findings": suspects, "changes_data": is_changing_data},
            "verify": {"findings": [*findings], "earlier": earlier or [], "changes_data": is_changing_data},
        }

    def check(self, *arguments: str) -> tuple[int, str]:
        done = self.tool("final_check", str(self.evidence), *arguments)
        review, self.briefs = self.evidence / "review", {}

        if done.stdout.startswith("final check: review needed") and self.answers:
            self.briefs = {path.stem: path.read_text() for path in review.glob("*.md")}

            for name in sorted(self.briefs):
                kind, _, angle = name.partition("-")
                self.write({f"{angle or kind}.json": json.dumps(self.answers[kind])}, review)

            done = self.tool("final_check", str(self.evidence), *arguments)

        self.assertEqual("", done.stderr)

        return done.returncode, done.stdout

    def expect(self, wanted: str, *arguments: str) -> None:
        self.assertIn(wanted, self.check(*arguments)[1])

    def change(self, files: dict[str, str]) -> None:
        self.commit(files)
        (self.evidence / "run.txt").unlink(missing_ok=True)
        self.record("cat", "app.txt")

    def record(self, *command: str) -> str:
        done = self.tool("record", str(self.evidence), "--", *command)

        return done.stdout + done.stderr


class RexCase(ToolTest):
    def rex(
        self, *labels: str, home: str = "", size: tuple[int, int] = (224, 78), tab: str = "Window 0d615774"
    ) -> None:
        panes = [{"label": label, "block_id": f"old{at}"} for at, label in enumerate(labels)]
        layout = {"rect": [0, 0, 1, 1 / (len(panes) + 1)], "block_id": "mine"}

        for pane in panes:
            rect = [0, 0, 1, 1 / (len(panes) + 1)]
            layout = {"split": {"before": layout, "after": {"rect": rect, "block_id": pane["block_id"]}}}

        answers = {
            "block ls": {"blocks": panes},
            "session inspect": {
                "active_window_id": "tab",
                "windows": [{"window_id": "tab", "label": tab, "layers": [{"layout": layout}]}],
            },
            "block call": {"columns": size[0], "rows": size[1] // (len(panes) + 1)},
            "split": {"block_ids": ["new"]},
            "whoami": {"window_id": "tab", "session_id": "here"},
            "ls": {"sessions": [{"label": "start", "session_id": "here"}, {"label": home, "session_id": "home"}]},
            "new": {"session_id": "made"},
            "client ls": {"clients": [{"client_id": "mac", "info": {"kind": "app", "platform": "macos"}}]},
        }
        cases = "\n".join(f"'{words} '*) echo '{json.dumps(answer)}';;" for words, answer in answers.items())
        self.program("rex", f'echo "$*" >> {self.folder}/asked\ncase "$* " in\n{cases}\nesac')
        self.environment.setdefault("REX_BLOCK", "mine")

    def asked(self) -> str:
        return (self.folder / "asked").read_text()
