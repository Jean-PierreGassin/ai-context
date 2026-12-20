import json

from support import ToolTest


class HarnessTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.write({"policy.toml": '[repos."*"]\nmode = "enforce"\n'}, self.settings)
        self.write({"commit": "lint * *.txt echo bad $FILES; false\n"}, self.settings)

    def answer(self, harness: str, event_name: str, event: dict) -> dict | None:
        done = self.tool("harness", harness, event_name, text=json.dumps({"cwd": str(self.repo), **event}))
        self.assertEqual(0, done.returncode, done.stderr)

        return json.loads(done.stdout) if done.stdout.strip() else None

    def test_an_edit_hands_the_house_rule_findings_back_to_the_model(self) -> None:
        self.write({"new.ts": "const c = 1; // new\n"})
        found = self.answer("claude", "edit", {"tool_input": {"file_path": "new.ts"}})
        self.assertEqual("PostToolUse", found["hookSpecificOutput"]["hookEventName"])
        self.assertIn("comment", found["hookSpecificOutput"]["additionalContext"])
        codex = {"tool_input": {"command": "*** Begin Patch\n*** Update File: new.ts\n@@\n*** End Patch"}}
        self.assertIn("comment", str(self.answer("codex", "edit", codex)))
        self.assertIn(
            "comment", self.answer("antigravity", "edit", {"tool_input": {"path": "new.ts"}})["additionalContext"]
        )
        self.write({"clean.ts": "export const c = 1\n"})
        self.assertIsNone(self.answer("claude", "edit", {"tool_input": {"file_path": "clean.ts"}}))

    def test_a_turn_ends_only_once_its_blocking_findings_are_fixed(self) -> None:
        self.write({"app.txt": "two\n"})
        found = self.answer("claude", "turn", {})
        self.assertEqual("block", found["decision"])
        self.assertIn("bad app.txt", found["reason"])
        self.assertIsNone(self.answer("claude", "turn", {"stop_hook_active": True}))
        self.write({"policy.toml": '[repos."*"]\nmode = "observe"\n'}, self.settings)
        self.assertIsNone(self.answer("codex", "turn", {}))
        self.assertEqual("", self.tool("harness", "amp", "turn").stdout)
