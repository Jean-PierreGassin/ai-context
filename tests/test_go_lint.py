import json
import shutil

from support import ToolTest


class GoLintTest(ToolTest):
    def without_system_tools(self) -> None:
        if not (self.programs / "git").exists():
            (self.programs / "git").symlink_to(shutil.which("git"))
        self.environment["PATH"] = str(self.programs)

    def setUp(self) -> None:
        super().setUp()
        self.write({"go.mod": "module example.com/a\n"})
        self.commit({"a/a.go": "package a\nvar x = 1\n"})
        self.write({"a/a.go": "package a\nvar x = 1\nvar y = 2\n", "b/b.go": "package b\n", "a/testdata/c.go": "x\n"})

    def test_go_vet_reports_only_new_lines_per_package(self) -> None:
        reports = {"printf": [{"posn": f"{self.repo}/a/a.go:{row}:1", "message": "bad"} for row in (2, 3)]}
        output = json.dumps({"example.com/a/a": reports}, indent="\t")
        excluded = 'echo "build constraints exclude all Go files" >&2; exit 1'
        self.program(
            "go",
            f'echo "$PWD $@ $GOTOOLCHAIN" >> {self.folder}/args.txt\ncase " $* " in *" ./b "*) {excluded};; esac\n'
            f"echo '# a' >&2\necho '{output}' >&2",
        )
        done = self.tool("go_lint", "lint", "a/a.go", "b/b.go", "a/testdata/c.go")
        self.assertEqual((1, ["a/a.go:3: printf bad"]), (done.returncode, done.stdout.splitlines()))
        self.assertIn("go vet skipped in", done.stderr)
        self.assertEqual(
            [
                f"{self.repo} vet -json ./a ./b local",
                f"{self.repo} vet -json ./a local",
                f"{self.repo} vet -json ./b local",
            ],
            (self.folder / "args.txt").read_text().splitlines(),
        )
        self.program("go", "echo 'vet: a/a.go:3:5: undefined: z' >&2\nexit 1")
        self.assertEqual("a/a.go:3: undefined: z", self.tool("go_lint", "lint", "a/a.go").stdout.strip())
        self.program("go", "echo 'vet: b/b.go:1:1: bad' >&2\nexit 1")
        self.assertIn("go vet skipped in", self.tool("go_lint", "lint", "a/a.go").stderr)
        self.program("go", "echo 'go: go.mod requires go >= 1.99 (running go 1.27; GOTOOLCHAIN=local)' >&2\nexit 1")
        done = self.tool("go_lint", "lint", "a/a.go")
        self.assertEqual((0, ""), (done.returncode, done.stdout))
        self.assertIn("go vet skipped in", done.stderr)
        self.assertIn("go.mod requires go >= 1.99", done.stderr)
        (self.programs / "go").unlink()
        self.without_system_tools()
        self.write({"m2/go.mod": "module example.com/m2\n", "m2/b.go": "package b\n"})
        done = self.tool("go_lint", "lint", "a/a.go", "b/b.go", "m2/b.go")
        self.assertEqual((0, "go_lint: go skipped, not installed or out of time\n"), (done.returncode, done.stderr))

    def test_golangci_runs_where_the_project_runs_it_or_has_a_config(self) -> None:
        self.write({"Taskfile.yml": "tasks:\n  lint:\n    cmds:\n      - golangci-lint run\n"})
        at = f"{self.repo}/a/a.go"
        rows = [
            ("typecheck", "a/a.go:3:5: undefined: z", "x", 1),
            ("govet", "printf: bad", at, 3),
            ("unused", "y is unused", at, 3),
            ("unused", "b is unused", f"{self.repo}/b/b.go", 1),
        ]
        issues = [
            {"FromLinter": name, "Text": text, "Pos": {"Filename": path, "Line": line}}
            for name, text, path, line in rows
        ]
        output = json.dumps({"Issues": issues})
        warned = "echo 'WARN The linter wsl is deprecated' >&2"
        self.program("golangci-lint", f"echo \"$@\" > {self.folder}/args.txt\n{warned}\necho '{output}'\nexit 1")
        vet = json.dumps(
            {"example.com/a/a": {"printf": [{"posn": f"{self.repo}/a/a.go:3:1", "message": "bad"}]}}, indent=1
        )
        self.program("go", f"echo '{vet}' >&2")
        done = self.tool("go_lint", "lint", "a/a.go")
        self.assertEqual(
            ["a/a.go:3: printf bad", "a/a.go:3: unused y is unused"],
            done.stdout.splitlines(),
        )
        args = (self.folder / "args.txt").read_text()
        self.assertIn("run --output.json.path=stdout --path-mode=abs", args)
        self.assertIn("--max-issues-per-linter=0 --max-same-issues=0 --output.text.path=stderr", args)
        (self.repo / "Taskfile.yml").unlink()
        self.write({".golangci.yml": 'version: "2"\n'})
        self.assertIn("unused y is unused", self.tool("go_lint", "lint", "a/a.go").stdout)
        self.program("golangci-lint", "echo 'unsupported version of the configuration' >&2\nexit 3")
        done = self.tool("go_lint", "lint", "a/a.go")
        self.assertEqual((1, ["a/a.go:3: printf bad"]), (done.returncode, done.stdout.splitlines()))
        self.assertIn("golangci-lint run skipped in", done.stderr)
        self.assertIn("unsupported version of the configuration", done.stderr)

    def test_a_golangci_config_in_a_module_subfolder_counts(self) -> None:
        self.write(
            {"svc/go.mod": "module example.com/svc\n", "svc/.golangci.yml": 'version: "2"\n', "svc/a/a.go": "x\n"}
        )
        found = json.dumps(
            {
                "Issues": [
                    {"FromLinter": "unused", "Text": "z", "Pos": {"Filename": f"{self.repo}/svc/a/a.go", "Line": 1}}
                ]
            }
        )
        self.program("golangci-lint", f"echo '{found}'")
        self.assertIn("svc/a/a.go:1: unused z", self.tool("go_lint", "lint", "svc/a/a.go").stdout)

    def test_settings_between_module_and_root_apply_to_it_only(self) -> None:
        self.program("gofmt", f'echo "$@" >> {self.folder}/args.txt')
        self.write({"go/Makefile": "fmt:\n\tgofmt -s -w .\n", "go/svc/go.mod": "module s\n", "go/svc/a.go": "x\n"})
        self.write({"m2/go.mod": "module m\n", "m2/b.go": "x\n"})
        self.tool("go_lint", "gofmt", "go/svc/a.go", "m2/b.go")
        self.assertEqual("-s -w go/svc/a.go", (self.folder / "args.txt").read_text().strip())

    def test_a_govet_line_shows_once_when_go_vet_reruns_per_package(self) -> None:
        self.write({".golangci.yml": 'version: "2"\n'})
        vet = json.dumps(
            {"example.com/a/a": {"printf": [{"posn": f"{self.repo}/a/a.go:3:1", "message": "bad"}]}}, indent=1
        )
        self.program(
            "go",
            f"[ $# -gt 3 ] && {{ echo 'build constraints exclude all Go files' >&2; exit 1; }}\n[ $3 = ./b ] && exit 1\necho '{vet}' >&2",
        )
        govet = {"FromLinter": "govet", "Text": "printf: bad", "Pos": {"Filename": f"{self.repo}/a/a.go", "Line": 3}}
        self.program("golangci-lint", f"echo '{json.dumps({'Issues': [govet]})}'")
        self.assertEqual(["a/a.go:3: printf bad"], self.tool("go_lint", "lint", "a/a.go", "b/b.go").stdout.splitlines())

    def test_golangci_reruns_per_package_when_one_cannot_load(self) -> None:
        self.write({".golangci.yml": 'version: "2"\n'})
        self.program("go", "true")
        unused = {"FromLinter": "unused", "Text": "y is unused", "Pos": {"Filename": f"{self.repo}/a/a.go", "Line": 3}}
        warm = json.dumps({"Issues": [unused], "Report": {"Error": "b"}})
        load_error = "echo '{\"Issues\": []}'; echo 'build constraints exclude all Go files' >&2; exit 7"
        self.program(
            "golangci-lint",
            f'case " $* " in *" ./a ./b "*) echo \'{warm}\'; exit 1;; *" ./b ") {load_error};; esac\n'
            f"echo '{json.dumps({'Issues': [unused]})}'",
        )
        done = self.tool("go_lint", "lint", "a/a.go", "b/b.go")
        self.assertEqual(["a/a.go:3: unused y is unused"], done.stdout.splitlines())
        self.assertIn("golangci-lint run skipped in", done.stderr)

    def test_gofmt_runs_where_the_project_does_with_its_flags(self) -> None:
        self.write({"Makefile": "fmt:\n\tgo fmt ./...\n"})
        path = self.environment["PATH"]
        self.without_system_tools()
        done = self.tool("go_lint", "gofmt", "a/a.go")
        self.environment["PATH"] = path
        self.assertEqual((0, "go_lint: gofmt skipped, not installed\n"), (done.returncode, done.stderr))
        self.write(
            {"Makefile": "GO ?= go\n\nfmt:\n\tgofumpt\n", ".golangci.yml": "formatters:\n  disable:\n    - gofmt\n"}
        )
        self.program("gofmt", f'echo "$@" > {self.folder}/args.txt')
        self.assertEqual(0, self.tool("go_lint", "gofmt", "a/a.go").returncode)
        self.assertFalse((self.folder / "args.txt").exists())
        self.write({"Makefile": "fmt:\n\t$(GO) fmt ./...\n"})
        self.tool("go_lint", "gofmt", "a/a.go", "a/testdata/c.go", "vendor/x/y.go")
        self.assertEqual("-w a/a.go", (self.folder / "args.txt").read_text().strip())
        self.write({"Makefile": "", ".pre-commit-config.yaml": "hooks:\n  - id: go-fmt\n"})
        self.tool("go_lint", "gofmt", "a/a.go")
        self.assertEqual("-w a/a.go", (self.folder / "args.txt").read_text().strip())
        self.write({".github/workflows/ci.yml": "steps:\n  - run: gofmt -s -w .\n"})
        self.tool("go_lint", "gofmt", "a/a.go")
        self.assertEqual("-s -w a/a.go", (self.folder / "args.txt").read_text().strip())
        self.write({".github/workflows/ci.yml": "", ".golangci.yml": "formatters:\n  enable: [gofmt]\n"})
        self.tool("go_lint", "gofmt", "a/a.go")
        self.assertEqual("-s -w a/a.go", (self.folder / "args.txt").read_text().strip())
