import json
import pathlib
import shutil
import subprocess
import tomllib
import unittest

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

    def amp(self, command: str, workdir: str = "", answer: str = "no", tool: str = "shell_command") -> dict:
        (self.folder / "harness.ts").write_text("""
const [plugin, tool, input, answer] = process.argv.slice(2)
let handle
const helpers = {
  shellCommandFromToolCall: (e) => (e.tool === 'shell_command' ? { command: e.input.command, dir: e.input.workdir } : null),
  filePathFromURI: (uri) => uri,
  isPluginUINotAvailableError: (error) => error === 'no ui',
}
;(await import(plugin)).default({ on: (_, handler) => (handle = handler), system: { workspaceRoot: null }, helpers })
const confirm = async () => { if (answer === 'none') throw 'no ui'; return answer === 'yes' }
console.log(JSON.stringify(await handle({ tool, input: JSON.parse(input) }, { ui: { confirm } })))
""")
        plugin = TOOLS.parent / "amp/plugins/ai-context.ts"
        given = json.dumps({"command": command, "workdir": workdir or str(self.repo)})
        arguments = ["bun", str(self.folder / "harness.ts"), str(plugin), tool, given, answer]
        done = subprocess.run(arguments, env=self.environment, capture_output=True, text=True, check=True)

        return json.loads(done.stdout)

    @unittest.skipUnless(shutil.which("bun"), "needs bun")
    def test_amp_plugin_asks_the_guard(self) -> None:
        self.environment["PATH"] += f":{pathlib.Path(shutil.which('bun')).parent}"
        self.assertEqual("The guard is broken. Ask the user.", self.amp("make test")["message"])
        (self.home / ".agents").mkdir()
        (self.home / ".agents/tools").symlink_to(TOOLS)
        self.git("clone", "-q", str(self.repo), str(self.home / "code"))

        self.assertEqual({"action": "allow"}, self.amp("make test"))
        self.assertEqual("reject-and-continue", self.amp("git commit --no-verify")["action"])
        self.assertEqual("reject-and-continue", self.amp("rm -rf code", str(self.home))["action"])
        self.assertEqual({"action": "allow"}, self.amp("rm -rf code"))
        self.assertEqual({"action": "allow"}, self.amp("git push --force", answer="yes"))
        self.assertEqual("The user said no.", self.amp("git push --force")["message"])
        self.assertIn("exact command", self.amp("git push --force", answer="none")["message"])
        self.assertEqual("reject-and-continue", self.amp("", tool="mcp__github__create_pull_request")["action"])
        self.assertEqual({"action": "allow"}, self.amp("", tool="mcp__github__list_issues"))
