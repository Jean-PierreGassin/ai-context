from __future__ import annotations

import json
import os
import pathlib
import unittest

from support import ToolTest


class FinalCheckTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.evidence = self.folder / "evidence"
        self.write({"goal.md": "Say two.\n"}, self.evidence)
        self.reviewer("pass")

    def reviewer(self, verdict: str, *problems: str) -> None:
        answer = {"verdict": verdict, "seen": [], "problems": problems, "unsure": []}
        result = json.dumps({"structured_output": answer})
        self.program("claude", f"cat > {self.folder}/asked.txt\necho '{result}'")

    def check(self, *arguments: str) -> tuple[int, str]:
        done = self.tool("final_check", str(self.evidence), *arguments)
        self.assertEqual("", done.stderr)

        return done.returncode, done.stdout

    def change(self, files: dict[str, str]) -> None:
        self.commit(files)
        self.write({"run.txt": "$ cat app.txt\ntwo\n"}, self.evidence)

    def test_a_pass_belongs_to_one_commit(self) -> None:
        self.change({"app.txt": "two\n"})
        self.assertEqual((0, "final check: pass\n"), self.check())
        self.assertIn("final check passed", self.tool("risk").stdout)

        os.utime(self.evidence / "run.txt", (0, 0))
        self.commit({"app.txt": "three\n"})
        self.assertIn("final check missing", self.tool("risk").stdout)
        self.assertIn("run.txt is older than the commit", self.check()[1])

    def test_uncommitted_work_is_not_judged(self) -> None:
        self.change({"app.txt": "two\n"})
        self.write({"app.txt": "three\n"})

        self.assertIn("Commit everything first", self.check()[1])

    def test_open_style_findings_come_first(self) -> None:
        self.change({"a.ts": "const total = 1; // count\n"})

        self.assertIn("a.ts:1 comment", self.check()[1])

    def test_visible_changes_need_a_picture_and_its_target(self) -> None:
        self.change({"page.css": "p { color: red }\n"})
        self.assertIn("add result.png and the agreed target.png", self.check()[1])

        self.write({"result.png": "x"}, self.evidence)
        self.assertIn("result.png has no agreed target", self.check()[1])

        self.write({"target.md": "A red paragraph.\n"}, self.evidence)
        self.assertEqual(0, self.check()[0])

    def test_data_changes_need_every_difference_approved(self) -> None:
        self.write({"verify/owner-thing.md": "Data files: totals/*\n"}, self.settings)
        self.change({"totals/sum.py": "print(2)\n"})
        self.assertIn("Data changed: add old", self.check()[1])

        self.write({"old/out.txt": "a 1\nb 1\n", "new/out.txt": "a 1\nb 2\n", "input.txt": "x.csv\n"}, self.evidence)
        self.assertIn("Not in approved.txt: out.txt: +b 2", self.check()[1])

        self.write({"approved.txt": "out.txt: -b 1\nout.txt: +b 2\n"}, self.evidence)
        self.assertEqual(0, self.check()[0])

    def test_three_failed_rounds_stop_until_the_user_decides(self) -> None:
        self.change({"app.txt": "two\n"})
        self.reviewer("pass", "It prints one.")

        for _ in range(3):
            self.assertEqual((1, "final check: fail\n- It prints one.\n"), self.check())

        self.assertIn("final check: stopped", self.check()[1])
        self.reviewer("pass")
        self.assertEqual(0, self.check("--after-person")[0])

    def test_the_reviewer_sees_lost_recipe_lines_and_kept_findings(self) -> None:
        self.write({"verify/owner-thing.md": "Run it.\nCompare the totals.\n"}, self.settings)
        self.change({"app.txt": "two\n"})
        self.check()
        self.write({"verify/owner-thing.md": "Run it.\n"}, self.settings)
        self.write({"agents-kept": "abc12345 The name comes from the API.\n"}, self.repo / ".git")
        self.check()
        asked = pathlib.Path(self.folder, "asked.txt").read_text()

        self.assertIn("removed since the last passed check:\nCompare the totals.", asked)
        self.assertIn("abc12345 The name comes from the API.", asked)

    def test_no_answer_is_not_a_pass(self) -> None:
        self.change({"app.txt": "two\n"})
        self.program("claude", "exit 1")
        done = self.tool("final_check", str(self.evidence))

        self.assertIn("no answer", done.stderr)
        self.assertIn("final check missing", self.tool("risk").stdout)

    def test_codex_is_asked_when_claude_is_missing(self) -> None:
        self.change({"app.txt": "two\n"})
        os.remove(self.programs / "claude")
        answer = json.dumps({"verdict": "pass", "seen": [], "problems": [], "unsure": []})
        find_output = 'while [ "$1" != --output-last-message ]; do shift; done'
        self.program("codex", f"{find_output}\necho '{answer}' > \"$2\"")

        self.assertEqual(0, self.check()[0])


if __name__ == "__main__":
    unittest.main()
