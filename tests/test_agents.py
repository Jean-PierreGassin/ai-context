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
        event["conversationId"] = "c"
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
        self.assertEqual("force_ask", self.call("run_command", CommandLine="npm publish")["decision"])
        self.assertEqual("deny", self.call("run_command", CommandLine="git commit --no-verify")["decision"])
        self.git("clone", "-q", str(self.repo), str(self.home / "code"))

        for folder, wanted in {str(self.home): "deny", "~": "deny", "../home": "deny", "": None}.items():
            with self.subTest(folder):
                found = self.call("run_command", CommandLine="rm -rf code", Cwd=folder)
                self.assertEqual(wanted, found.get("decision"))

        code = str(self.home / "code")
        self.assertEqual({}, self.call("run_command", CommandLine="git init made", Cwd=code))
        self.git("init", "-q", f"{code}/made")
        self.assertEqual({}, self.call("run_command", CommandLine="rm -rf made", Cwd=code))
        self.assertEqual("deny", self.call("mcp_github_create_pull_request")["decision"])
        self.assertEqual("deny", self.call("call_mcp_tool", ToolName="merge_pull_request")["decision"])
        self.assertEqual({}, self.call("call_mcp_tool", ToolName="list_issues"))

    def amp(self, command: str, workdir: str = "", answer: str = "no", tool: str = "shell_command") -> dict:
        (self.folder / "harness.ts").write_text("""
const [plugin, tool, input, answer] = process.argv.slice(2)
let handle
const helpers = {
  shellCommandFromToolCall: (e) => (e.tool === 'shell_command' ? { command: e.input.command } : null),
  filePathFromURI: (uri) => uri,
  isPluginUINotAvailableError: (error) => error === 'no ui',
}
;(await import(plugin)).default({ on: (_, h) => (handle ??= h), system: { workspaceRoot: null }, helpers })
const confirm = async () => { if (answer === 'none') throw 'no ui'; return answer === 'yes' }
console.log(JSON.stringify(await handle({ tool, input: JSON.parse(input) }, { ui: { confirm } })))
""")
        plugin = TOOLS.parent / "amp/plugins/ai-context/index.ts"
        given = json.dumps({"command": command, "workdir": workdir or str(self.repo)})
        arguments = ["bun", str(self.folder / "harness.ts"), str(plugin), tool, given, answer]
        done = subprocess.run(arguments, env=self.environment, capture_output=True, text=True, check=True)

        return json.loads(done.stdout)

    @unittest.skipUnless(shutil.which("bun"), "needs bun")
    def test_amp_plugin_asks_the_guard(self) -> None:
        self.environment["PATH"] += f":{pathlib.Path(shutil.which('bun')).parent}"
        self.assertRegex(self.amp("make test")["message"], r"\(exit 2\)(.|\n)*guard.py.*No suc")
        (self.home / ".agents").mkdir()
        (self.home / ".agents/tools").symlink_to(TOOLS)
        self.git("clone", "-q", str(self.repo), str(self.home / "code"))

        self.assertEqual({"action": "allow"}, self.amp("make test"))
        self.assertEqual("reject-and-continue", self.amp("git commit --no-verify")["action"])
        self.assertEqual("reject-and-continue", self.amp("rm -rf code", str(self.home))["action"])
        self.assertEqual({"action": "allow"}, self.amp("rm -rf code"))
        self.assertEqual({"action": "allow"}, self.amp("npm publish", answer="yes"))
        self.assertEqual("The user said no.", self.amp("npm publish")["message"])
        self.assertIn("exact command", self.amp("npm publish", answer="none")["message"])
        self.assertEqual("reject-and-continue", self.amp("", tool="mcp__github__create_pull_request")["action"])
        self.assertEqual({"action": "allow"}, self.amp("", tool="mcp__github__list_issues"))

    @unittest.skipUnless(shutil.which("bun"), "needs bun")
    def test_a_job_thread_only_reads_until_it_hands_in(self) -> None:
        self.environment["PATH"] += f":{pathlib.Path(shutil.which('bun')).parent}"
        (self.home / ".agents").mkdir()
        (self.home / ".agents/tools").symlink_to(TOOLS)
        finish, answer = "python3 run_job.py brief --answer", str(self.folder / "answer.json")
        (self.state / "jobs/reading").mkdir(parents=True)
        (self.state / "jobs/reading/T-job.json").write_text(json.dumps({"answer": answer, "finish": finish}))
        (self.folder / "lock.ts").write_text("""
const handlers = [], [plugin, calls] = process.argv.slice(2)
const helpers = { shellCommandFromToolCall: (e) => (e.tool === 'shell_command' ? { command: e.input.command } : null) }
;(await import(plugin)).default({ on: (name, handler) => name === 'tool.call' && handlers.push(handler), system: { workspaceRoot: null }, helpers })
if (handlers.length !== 1) throw new Error('Amp lets a call through when any one handler allows it')
const decide = async (call) => ((await handlers[0](call, {})).action === 'allow' ? 'allowed' : 'refused')
console.log(JSON.stringify(await Promise.all(JSON.parse(calls).map(decide))))
""")
        calls = {
            ("T-job", "shell_command", "git log -1"): "allowed",
            ("T-job", "shell_command", "echo hi > app.txt"): "refused",
            ("T-job", "create_file", str(self.repo / "app.txt")): "refused",
            ("T-job", "edit_file", answer): "refused",
            ("T-job", "create_file", answer): "allowed",
            ("T-job", "shell_command", finish): "allowed",
            ("T-job", "shell_command", f"{finish} --draft"): "refused",
            ("T-job", "shell_command", "python3 ~/.agents/tools/run_job.py new-work --prompt --draft"): "allowed",
            ("T-job", "shell_command", "python3 x;touch${IFS}app.txt;run_job.py brief --prompt"): "refused",
            (
                "T-job",
                "shell_command",
                f"python3 {self.home}/.agents/tools/run_job.py brief --budget 1 --prompt",
            ): "allowed",
            ("T-job", "shell_command", "python3 run_job.py brief --prompt"): "refused",
            ("T-job", "Task", ""): "allowed",
            ("T-job", "Read", str(self.repo / ".env")): "refused",
            ("T-job", "shell_command", "git commit --no-verify -m x"): "refused",
            ("T-other", "shell_command", "git commit --no-verify -m x"): "refused",
            ("T-other", "shell_command", "echo hi > app.txt"): "allowed",
        }
        events = [
            {
                "thread": {"id": thread},
                "tool": tool,
                "input": {"command": value, "path": value, "workdir": str(self.repo)},
            }
            for thread, tool, value in calls
        ]
        plugin = TOOLS.parent / "amp/plugins/ai-context/index.ts"
        arguments = ["bun", str(self.folder / "lock.ts"), str(plugin), json.dumps(events)]
        done = subprocess.run(arguments, env=self.environment, capture_output=True, text=True, check=True)

        self.assertEqual(list(calls.values()), json.loads(done.stdout))

    def test_work_stops_at_the_first_agent_that_succeeds(self) -> None:
        self.program("codex", f"cat > /dev/null; touch {self.folder}/codex-ran; echo second")
        script = "import headless; print(repr(headless.work('.', 'Fix it.', 1)))"
        runs = {"exit 0": "''", "echo first": "'first'", "exit 1": "'second'"}

        for body, wanted in runs.items():
            with self.subTest(body):
                (self.folder / "codex-ran").unlink(missing_ok=True)
                self.program("claude", f"cat > /dev/null; {body}")
                done = subprocess.run(
                    ["python3", "-c", script],
                    cwd=TOOLS,
                    env=self.environment,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertEqual(wanted, done.stdout.strip())
                self.assertEqual(body == "exit 1", (self.folder / "codex-ran").exists())
