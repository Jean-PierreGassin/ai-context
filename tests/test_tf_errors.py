import json

from support import ToolTest


class TfErrorsTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.commit({"envs/a/main.tf": "one\n"})
        self.write({"envs/a/main.tf": "one\ntwo\n", "envs/a/wip.tf": "resource {\n", "envs/a/a.tfvars": "a = 1\n"})

    def fake_tflint(self, broken: str, until: str) -> None:
        error = json.dumps({"errors": [{"message": "Unclosed block", "range": {"filename": broken}}]})
        issue = json.dumps(
            {
                "issues": [
                    {
                        "rule": {"name": "r"},
                        "message": "m",
                        "range": {"filename": "DIR/main.tf", "start": {"line": 2}, "end": {"line": 2}},
                    }
                ]
            }
        )
        found = f"echo '{issue}' | sed \"s|DIR|$D|\"; exit 2"
        self.program("tflint", f"D=${{1#--chdir=}}\nif {until}; then {found}; fi\necho '{error}'\nexit 2")

    def test_a_tflint_error_refuses_only_for_a_file_in_the_commit(self) -> None:
        for broken in ("envs/a/main.tf", "", "envs/a/a.tfvars"):
            self.fake_tflint(broken, "false")
            done = self.tool("tf_lint", "tflint", "envs/a/main.tf", "envs/a/a.tfvars")
            self.assertEqual(
                (1, True),
                (done.returncode, "tflint failed in envs/a: " in done.stderr and "Unclosed block" in done.stderr),
            )

    def test_a_broken_file_outside_the_commit_is_left_out_and_the_commit_still_checked(self) -> None:
        cases = [
            ("envs/a/wip.tf", '[ ! -e "$D/wip.tf" ]'),
            ("envs/mod/main.tf", 'case "$*" in *call-module-type=none*) true;; *) false;; esac'),
        ]

        for broken, until in cases:
            self.fake_tflint(broken, until)
            done = self.tool("tf_lint", "tflint", "envs/a/main.tf")
            self.assertEqual((1, "envs/a/main.tf:2: r m\n"), (done.returncode, done.stdout))
        self.assertEqual(
            ["a.tfvars", "main.tf", "wip.tf"], sorted(path.name for path in (self.repo / "envs").glob("*/*"))
        )

    def test_a_refusal_names_the_file_line_and_both_parts_of_the_error(self) -> None:
        error = {
            "summary": "Module not found",
            "message": "",
            "range": {"filename": "envs/a/main.tf", "start": {"line": 3}},
        }
        self.program("tflint", f"echo '{json.dumps({'errors': [error]})}'\nexit 2")
        done = self.tool("tf_lint", "tflint", "envs/a/main.tf")
        self.assertEqual("tf_lint: tflint failed in envs/a: envs/a/main.tf:3: Module not found\n", done.stderr)

    def test_a_committed_tfvars_tflint_would_not_load_is_passed_to_it(self) -> None:
        self.fake_tflint("envs/a/prod.tfvars", 'case "$*" in *--var-file=prod.tfvars*) false;; esac')
        done = self.tool("tf_lint", "tflint", "envs/a/main.tf", "envs/a/prod.tfvars")
        self.assertEqual(
            (1, True), (done.returncode, "tflint failed in envs/a: " in done.stderr and "Unclosed block" in done.stderr)
        )

    def test_a_folder_tflint_cannot_check_at_all_refuses(self) -> None:
        self.fake_tflint("envs/mod/main.tf", "false")
        done = self.tool("tf_lint", "tflint", "envs/a/main.tf")
        self.assertEqual(
            (1, "tf_lint: tflint could not check envs/a, because envs/mod/main.tf is broken\n"),
            (done.returncode, done.stderr),
        )

    def test_a_broken_formatter_binary_refuses_with_one_line(self) -> None:
        self.write({"main.tf": "a = 1\n", "Makefile": "fmt:\n\ttofu fmt\n"})
        (self.programs / "tofu").write_bytes(b"\x7fELF\x02\x01")
        (self.programs / "tofu").chmod(0o755)
        done = self.tool("tf_lint", "fmt", "main.tf")
        self.assertEqual((1, "tf_lint: tofu could not run: Exec format error\n"), (done.returncode, done.stderr))
