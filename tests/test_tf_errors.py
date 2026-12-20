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

    def test_a_broken_formatter_binary_refuses_with_one_line(self) -> None:
        self.write({"main.tf": "a = 1\n", "Makefile": "fmt:\n\ttofu fmt\n"})
        (self.programs / "tofu").write_bytes(b"\x7fELF\x02\x01")
        (self.programs / "tofu").chmod(0o755)
        done = self.tool("tf_lint", "fmt", "main.tf")
        self.assertEqual((1, "tf_lint: tofu could not run: Exec format error\n"), (done.returncode, done.stderr))
