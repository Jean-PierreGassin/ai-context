import json
import subprocess
import tomllib

from support import TOOLS, ToolTest


class AgentsTest(ToolTest):
    def test_every_entry_has_its_files(self) -> None:
        home = TOOLS.parent
        table = tomllib.loads((TOOLS / "agents.toml").read_text())

        for name, agent in table.items():
            for source in [*agent["files"].values(), *(path[1:] for path in agent.get("settings", []))]:
                with self.subTest(name, source=source):
                    self.assertTrue((home / source).exists())

    def call(self, name: str, **given: str) -> dict:
        event = {"toolCall": {"name": name, "args": given}, "cwd": str(self.repo), "lastUserInput": "git push --force"}
        settings = json.loads((TOOLS.parent / "gemini/config/hooks.json").read_text())
        group = settings["ai-context"]["PreToolUse"][0]
        self.assertRegex(name, group["matcher"])
        done = subprocess.run(
            ["sh", "-c", group["hooks"][0]["command"]],
            input=json.dumps(event),
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
        )

        return json.loads(done.stdout or "{}")

    def test_antigravity_has_its_own_format(self) -> None:
        self.assertEqual("deny", self.call("run_command", CommandLine="make test")["decision"])
        (self.home / ".agents").mkdir()
        (self.home / ".agents/tools").symlink_to(TOOLS)
        self.assertEqual({}, self.call("run_command", CommandLine="make test"))
        self.assertEqual("force_ask", self.call("run_command", CommandLine="git push --force")["decision"])
        self.assertEqual("deny", self.call("run_command", CommandLine="git commit --no-verify")["decision"])
        self.git("clone", "-q", str(self.repo), str(self.home / "code"))

        for folder, wanted in {str(self.home): "deny", "~": "deny", "../home": "deny", "": None}.items():
            with self.subTest(folder):
                found = self.call("run_command", CommandLine="rm -rf code", Cwd=folder)
                self.assertEqual(wanted, found.get("decision"))

        self.assertEqual("deny", self.call("mcp_github_create_pull_request")["decision"])
        self.assertEqual("deny", self.call("call_mcp_tool", ToolName="merge_pull_request")["decision"])
        self.assertEqual({}, self.call("call_mcp_tool", ToolName="list_issues"))
