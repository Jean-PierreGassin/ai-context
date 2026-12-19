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
        self.assertEqual({"action": "allow"}, self.amp("npm publish", answer="yes"))
        self.assertEqual("The user said no.", self.amp("npm publish")["message"])
        self.assertIn("exact command", self.amp("npm publish", answer="none")["message"])
        self.assertEqual("reject-and-continue", self.amp("", tool="mcp__github__create_pull_request")["action"])
        self.assertEqual({"action": "allow"}, self.amp("", tool="mcp__github__list_issues"))

    def ask_amp(self, answer: str) -> dict:
        self.program(
            "amp",
            f'cat > {self.folder}/asked.txt; echo "$AI_CONTEXT_WAY" > {self.folder}/way.txt\n'
            f"printf '%s' '{answer}' > \"$AI_CONTEXT_ANSWER\"",
        )
        script = "import headless, json; s = headless.strict_object({'n': {'type': 'integer'}});"
        script += "print(json.dumps(headless.ask('.', 'Count.', s, headless.Way(('a.png',), is_cheap=True))))"
        done = subprocess.run(
            ["python3", "-c", script], cwd=TOOLS, env=self.environment, capture_output=True, text=True, check=True
        )

        return json.loads(done.stdout)

    def test_amp_answers_when_it_is_the_only_agent(self) -> None:
        self.assertEqual({"n": 2}, self.ask_amp('{"n": 2}'))
        self.assertEqual("cheap read", (self.folder / "way.txt").read_text().strip())
        self.assertIn("Picture: a.png", (self.folder / "asked.txt").read_text())

        for wrong in ('{"n": "2"}', '{"n": 2, "m": 1}', "{}", "not json"):
            with self.subTest(wrong):
                self.assertEqual({}, self.ask_amp(wrong))

    @unittest.skipUnless(shutil.which("bun"), "needs bun")
    def test_amp_reviewer_only_reads(self) -> None:
        (self.home / ".agents").mkdir()
        (self.home / ".agents/tools").symlink_to(TOOLS)
        schema, answer = self.folder / "schema.json", self.folder / "answer.json"
        schema.write_text(json.dumps({"type": "object", "properties": {"n": {"type": "integer"}}}))
        (self.folder / "reviewer.ts").write_text("""
const handlers = {}, tools = {}
const amp = { on: (n, h) => (handlers[n] = h), registerTool: (t) => (tools[t.name] = t),
  createAgent: (config) => ({ definition: config }), registerAgentMode: () => {} }
;(await import(process.argv[2])).default(amp)
const calls = JSON.parse(process.argv[3])
const results = await Promise.all(calls.map((call) => handlers['tool.call'](call)))
await tools.submit_answer.execute({ n: 3 })
console.log(JSON.stringify(results.map((result) => result.action)))
""")
        calls = [
            {"tool": "shell_command", "input": {"command": "git log -1", "workdir": str(self.repo)}},
            {"tool": "shell_command", "input": {"command": "echo hi > app.txt", "workdir": str(self.repo)}},
            {"tool": "Read", "input": {"path": str(self.repo / ".env")}},
            {"tool": "submit_answer", "input": {"n": 3}},
        ]
        plugin = TOOLS.parent / "amp/plugins/review.ts"
        given = {"AI_CONTEXT_ANSWER": str(answer), "AI_CONTEXT_SCHEMA": str(schema), "AI_CONTEXT_WAY": "read"}
        done = subprocess.run(
            ["bun", str(self.folder / "reviewer.ts"), str(plugin), json.dumps(calls)],
            env=self.environment
            | given
            | {"PATH": f"{self.environment['PATH']}:{pathlib.Path(shutil.which('bun')).parent}"},
            capture_output=True,
            text=True,
            check=True,
        )

        allowed, refused = "allow", "reject-and-continue"
        self.assertEqual([allowed, refused, refused, allowed], json.loads(done.stdout))
        self.assertEqual({"n": 3}, json.loads(answer.read_text()))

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
