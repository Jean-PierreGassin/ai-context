from support import ToolTest


class TfFmtTest(ToolTest):
    def test_fmt_reports_only_added_lines_and_leaves_the_file_alone(self) -> None:
        self.commit({"Makefile": "fmt:\n\ttofu fmt\n", "main.tf": "old\nold\n"})
        self.write({"main.tf": "old\nnew\nold\n"})
        self.program("tofu", "tr a-z A-Z")
        done = self.tool("tf_lint", "fmt", "main.tf")
        self.assertEqual(
            (1, ["main.tf:2: tofu fmt would reformat this line"]), (done.returncode, done.stdout.splitlines())
        )
        self.assertEqual("old\nnew\nold\n", (self.repo / "main.tf").read_text())
