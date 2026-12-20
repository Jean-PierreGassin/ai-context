import json

from support import ToolTest


class TfErrorsTest(ToolTest):
    def test_a_tflint_error_refuses_only_for_a_file_in_the_commit(self) -> None:
        self.commit({"envs/a/main.tf": "one\n"})
        self.write({"envs/a/main.tf": "one\ntwo\n", "envs/a/wip.tf": "resource {\n"})

        for broken, refused in [("wip.tf", 0), ("main.tf", 1), (None, 1)]:
            where = {"range": {"filename": broken}} if broken else {}
            output = json.dumps({"issues": [], "errors": [{"message": "Unclosed block", **where}]})
            self.program("tflint", f"echo '{output}'\nexit 2")
            done = self.tool("tf_lint", "tflint", "envs/a/main.tf")
            self.assertEqual((refused, refused == 1), (done.returncode, "tflint failed in envs/a" in done.stderr))
