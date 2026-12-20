from support import ToolTest


class GoFmtTest(ToolTest):
    def test_gofmt_reports_only_added_lines_and_leaves_the_file_alone(self) -> None:
        self.commit({"go.mod": "module a\n", "Makefile": "fmt:\n\tgo fmt ./...\n", "a/a.go": "old\nold\n"})
        self.write({"a/a.go": "old\nnew\nold\n"})
        self.program("gofmt", "tr a-z A-Z")
        done = self.tool("go_lint", "gofmt", "a/a.go")
        self.assertEqual((1, ["a/a.go:2: gofmt would reformat this line"]), (done.returncode, done.stdout.splitlines()))
        self.assertEqual("old\nnew\nold\n", (self.repo / "a/a.go").read_text())
