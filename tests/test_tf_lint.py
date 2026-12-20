import json

from support import ToolTest


class TfLintTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.commit({"envs/a/main.tf": "one\ntwo\n"})
        self.write({"envs/a/main.tf": "one\nTWO\nthree\n"})
        self.environment |= {"XDG_CACHE_HOME": str(self.folder / "cache")}

    def fake_tflint(self, spans: list[tuple[int, int]], errors: list[str] | None = None) -> None:
        issues = [
            {
                "rule": {"name": "terraform_typed_variables"},
                "message": "no type",
                "range": {"filename": "envs/a/main.tf", "start": {"line": start}, "end": {"line": end}},
            }
            for start, end in spans
        ]
        output = json.dumps({"issues": issues, "errors": [{"message": text} for text in errors or []]})
        self.program("tflint", f"echo \"$@\" >> {self.folder}/args.txt\necho '{output}'\nexit 2")

    def test_tflint_uses_my_preset_without_a_project_config_and_reports_new_lines_only(self) -> None:
        self.fake_tflint([(1, 1), (2, 2), (1, 3)])
        done = self.tool("tf_lint", "tflint", "envs/a/main.tf")
        self.assertEqual(
            (1, ["envs/a/main.tf:2: terraform_typed_variables no type"]), (done.returncode, done.stdout.splitlines())
        )
        config = self.folder / "cache/ai-context/tflint/tflint.hcl"
        self.assertEqual(
            f"--chdir=envs/a --config={config} --format=json", (self.folder / "args.txt").read_text().strip()
        )
        self.assertIn('preset  = "all"', config.read_text())

    def test_a_new_line_in_a_sibling_file_outside_the_commit_is_not_reported(self) -> None:
        self.write({"envs/a/scratch.tf": "x\n"})
        issue = {
            "rule": {"name": "terraform_typed_variables"},
            "message": "no type",
            "range": {"filename": "envs/a/scratch.tf", "start": {"line": 1}, "end": {"line": 1}},
        }
        self.program("tflint", f"echo '{json.dumps({'issues': [issue]})}'")
        done = self.tool("tf_lint", "tflint", "envs/a/main.tf")
        self.assertEqual((0, ""), (done.returncode, done.stdout))
        self.assertEqual(1, self.tool("tf_lint", "tflint", "envs/a/main.tf", "envs/a/scratch.tf").returncode)

    def test_a_module_wide_finding_counts_only_in_a_new_module_on_its_first_file(self) -> None:
        self.write({"envs/a/main.tf": "ONE\n", "envs/b/a.tf": "", "envs/b/vars.tf": "x\n", "envs/b/out.tf": "y\n"})
        replies = [
            json.dumps(
                {
                    "issues": [
                        {
                            "rule": {"name": "terraform_required_version"},
                            "message": "required",
                            "range": {
                                "filename": path,
                                "start": {"line": at, "column": at},
                                "end": {"line": at, "column": at},
                            },
                        }
                    ]
                }
            )
            for path, at in (("envs/a/main.tf", 1), ("envs/b/terraform.tf", 0))
        ]
        self.program("tflint", f"case \"$*\" in *envs/b*) echo '{replies[1]}';; *) echo '{replies[0]}';; esac")
        done = self.tool("tf_lint", "tflint", "envs/a/main.tf", "envs/b/a.tf", "envs/b/vars.tf", "envs/b/out.tf")
        self.assertEqual(["envs/b/out.tf:1: terraform_required_version required"], done.stdout.splitlines())

    def test_the_project_tflint_config_is_used_alone_and_its_plugins_installed_first(self) -> None:
        self.write({".tflint.hcl": 'plugin "aws" {\n  source = "github.com/terraform-linters/tflint-ruleset-aws"\n}\n'})
        self.fake_tflint([])
        self.assertEqual(0, self.tool("tf_lint", "tflint", "envs/a/main.tf").returncode)
        config = self.repo / ".tflint.hcl"
        self.assertEqual(
            [f"--init --config={config}", f"--chdir=envs/a --config={config} --format=json"],
            (self.folder / "args.txt").read_text().splitlines(),
        )

    def test_a_tflint_error_refuses(self) -> None:
        self.fake_tflint([(2, 2)], ["Failed to load configurations"])
        done = self.tool("tf_lint", "tflint", "envs/a/main.tf")
        self.assertEqual(
            (1, "tf_lint: tflint failed in envs/a: Failed to load configurations\n"), (done.returncode, done.stderr)
        )

    def test_fmt_runs_whichever_tool_the_project_runs(self) -> None:
        self.program("tofu", f'echo "$@" > {self.folder}/args.txt')
        self.assertEqual(0, self.tool("tf_lint", "fmt", "envs/a/main.tf").returncode)
        self.assertFalse((self.folder / "args.txt").exists())
        self.write({".github/workflows/ci.yml": "steps:\n  - run: tofu fmt -check -recursive\n"})
        self.tool("tf_lint", "fmt", "envs/a/main.tf")
        self.assertEqual("fmt -no-color -", (self.folder / "args.txt").read_text().strip())
        (self.folder / "args.txt").unlink()
        self.write({".github/workflows/ci.yml": "steps:\n  - uses: dflook/tofu-fmt-check@v2\n"})
        self.tool("tf_lint", "fmt", "envs/a/main.tf")
        self.assertEqual("fmt -no-color -", (self.folder / "args.txt").read_text().strip())
        (self.folder / "args.txt").unlink()
        self.write({".github/workflows/ci.yml": "", "Makefile": ".PHONY: plan terraform\nterraform-fmt:\n\ttofu fmt\n"})
        self.tool("tf_lint", "fmt", "envs/a/main.tf")
        self.assertEqual("fmt -no-color -", (self.folder / "args.txt").read_text().strip())
        (self.folder / "args.txt").unlink()
        hook = "hooks:\n  - id: terraform_fmt\n    args: [--hook-config=--tf-path=tofu]\n"
        self.write({"Makefile": "", ".pre-commit-config.yaml": hook})
        self.tool("tf_lint", "fmt", "envs/a/main.tf")
        self.assertEqual("fmt -no-color -", (self.folder / "args.txt").read_text().strip())
        self.write({".pre-commit-config.yaml": ""})
        self.write({"Makefile": "", ".github/workflows/ci.yml": "steps:\n  - run: terraform fmt -check\n"})
        done = self.tool("tf_lint", "fmt", "envs/a/main.tf")
        self.assertEqual(
            (1, "tf_lint: terraform is not installed here, so install the version the project pins\n"),
            (done.returncode, done.stderr),
        )

    def test_fmt_finds_the_tool_in_the_folders_above_the_file(self) -> None:
        self.program("terraform", f'echo "$@" >> {self.folder}/args.txt')
        self.write({"envs/Makefile": "fmt:\n\tterraform -chdir=envs fmt -recursive\n", "other/main.tf": "x\n"})
        self.tool("tf_lint", "fmt", "envs/a/main.tf", "other/main.tf")
        self.assertEqual("fmt -no-color -", (self.folder / "args.txt").read_text().strip())
        self.write({".pre-commit-config.yaml": "hooks:\n  - id: terraform_fmt\n"})
        (self.folder / "args.txt").unlink()
        self.tool("tf_lint", "fmt", "envs/a/main.tf", "other/main.tf")
        self.assertEqual("fmt -no-color -\nfmt -no-color -", (self.folder / "args.txt").read_text().strip())
        self.program("tofu", f'echo "tofu $@" >> {self.folder}/args.txt')
        self.write({"envs/Makefile": "fmt:\n\ttofu fmt -recursive\n"})
        (self.folder / "args.txt").unlink()
        self.tool("tf_lint", "fmt", "envs/a/main.tf", "other/main.tf")
        calls = sorted((self.folder / "args.txt").read_text().splitlines())
        self.assertEqual(["fmt -no-color -", "tofu fmt -no-color -"], calls)

    def test_a_broken_or_missing_tool_refuses(self) -> None:
        (self.programs / "tflint").write_bytes(b"\x7fELF\x02\x01")
        (self.programs / "tflint").chmod(0o755)
        done = self.tool("tf_lint", "tflint", "envs/a/main.tf")
        self.assertEqual((1, "tf_lint: tflint could not run: Exec format error\n"), (done.returncode, done.stderr))
        (self.programs / "tflint").unlink()
        self.assertIn("tflint is not installed", self.tool("tf_lint", "tflint", "envs/a/main.tf").stderr)

    def test_tflint_stops_at_the_time_the_commit_check_gives_it(self) -> None:
        self.program("tflint", "sleep 3")
        self.environment["LINT_SECONDS"] = "1"
        done = self.tool("tf_lint", "tflint", "envs/a/main.tf")
        self.assertEqual((0, True), (done.returncode, "out of time" in done.stderr))

    def test_fmt_reads_every_name_the_task_runners_and_hooks_accept(self) -> None:
        self.program("tofu", f'echo "$@" >> {self.folder}/args.txt')

        for name in ("Justfile", ".justfile", "makefile", "GNUmakefile", "taskfile.yml", ".lefthook.yml"):
            self.write({name: "fmt:\n\ttofu fmt\n"})
            self.tool("tf_lint", "fmt", "envs/a/main.tf")
            self.write({name: ""})
        self.write({".pre-commit-config.yml": "hooks:\n  - id: tofu_fmt\n"})
        self.tool("tf_lint", "fmt", "envs/a/main.tf")
        self.assertEqual(7, len((self.folder / "args.txt").read_text().splitlines()))

    def test_fmt_follows_a_variable_naming_the_tool(self) -> None:
        self.program("tofu", f'echo "$@" >> {self.folder}/args.txt')
        self.write({"Makefile": "GO ?= go\nTF ?= tofu\nf:\n\t$(GO) fmt ./...\n\t$(TF) fmt\n"})
        self.tool("tf_lint", "fmt", "envs/a/main.tf")
        self.assertEqual("fmt -no-color -", (self.folder / "args.txt").read_text().strip())
