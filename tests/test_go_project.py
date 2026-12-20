import json

from support import ToolTest


class GoProjectTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.commit(
            {"go.mod": "module example.com/a\n", "a/a.go": "package a\n", "a/old.go": "package a\nfunc old()\n"}
        )
        self.write({"a/a.go": "package a\nvar y = 2\n"})
        self.program("go", "true")

    def fake_golangci(self, path: str) -> None:
        output = json.dumps(
            {
                "Issues": [
                    {
                        "FromLinter": "unused",
                        "Text": "old is unused",
                        "Pos": {"Filename": f"{self.repo}/{path}", "Line": 2},
                    }
                ],
                "Report": {"Linters": [{"Name": "typecheck"}]},
            }
        )
        self.program("golangci-lint", f"echo \"$@\" >> {self.folder}/args.txt\necho '{output}'\nexit 1")

    def test_golangci_uses_the_config_path_the_project_passes(self) -> None:
        self.fake_golangci("a/a.go")
        self.write({".golangci.ci.yml": 'version: "2"\n'})
        self.assertEqual("", self.tool("go_lint", "lint", "a/a.go").stdout)
        self.assertFalse((self.folder / "args.txt").exists())
        self.write(
            {
                "build/golangci.yml": 'version: "2"\n',
                ".github/workflows/ci.yml": "- uses: golangci/golangci-lint-action@v8\n  with:\n    args: -c build/golangci.yml\n",
            }
        )
        self.assertEqual(["a/a.go:2: unused old is unused"], self.tool("go_lint", "lint", "a/a.go").stdout.splitlines())
        self.assertIn(f"-c {self.repo}/build/golangci.yml", (self.folder / "args.txt").read_text())
        self.write(
            {
                "svc/go.mod": "module s\n",
                "svc/s.go": "package s\n",
                "svc/Makefile": "l:\n\tgolangci-lint run -c s.yml\n",
                "svc/s.yml": "x\n",
            }
        )
        self.tool("go_lint", "lint", "svc/s.go")
        self.assertIn(f"-c {self.repo}/svc/s.yml", (self.folder / "args.txt").read_text().splitlines()[-1])
        self.write(
            {
                "web/go.mod": "module w\n",
                "web/w.go": "package w\n",
                "web/.golangci.yml": 'version: "2"\n',
                "Makefile": "l:\n\tgolangci-lint run -c x.yml\n",
            }
        )
        self.tool("go_lint", "lint", "web/w.go")
        self.assertNotIn("-c", (self.folder / "args.txt").read_text().splitlines()[-1].split())

    def test_an_old_finding_in_a_sibling_file_is_not_a_load_failure(self) -> None:
        self.write({".golangci.yml": 'version: "2"\n', "b/b.go": "package b\n"})
        self.fake_golangci("a/old.go")
        done = self.tool("go_lint", "lint", "a/a.go", "b/b.go")
        self.assertEqual((0, "", ""), (done.returncode, done.stdout, done.stderr))
        self.assertEqual(1, len((self.folder / "args.txt").read_text().splitlines()))

    def test_a_config_named_by_a_hook_counts_and_one_naming_no_file_falls_back(self) -> None:
        self.fake_golangci("a/a.go")
        self.write({".golangci.yml": 'version: "2"\n', "Makefile": "l:\n\t$(GOLANGCI_LINT) run -c $(CFG)\n"})
        self.write(
            {
                ".github/workflows/ci.yml": "steps:\n  - uses: golangci/golangci-lint-action@v8\n  - uses: goreleaser/goreleaser-action@v6\n    with:\n      args: --config g.yml\n",
                "g.yml": "x\n",
            }
        )
        self.tool("go_lint", "lint", "a/a.go")
        self.assertNotIn("-c", (self.folder / "args.txt").read_text().split())
        self.write({".pre-commit-config.yaml": "- id: golangci-lint\n  args: [--config=hook.yml]\n", "hook.yml": "x\n"})
        self.tool("go_lint", "lint", "a/a.go")
        self.assertIn(f"-c {self.repo}/hook.yml", (self.folder / "args.txt").read_text().splitlines()[-1])

    def test_a_broken_package_gets_its_note_when_another_package_has_a_finding(self) -> None:
        self.write({"b/b.go": "package b\n"})
        old = json.dumps(
            {"example.com/a/a": {"printf": [{"posn": f"{self.repo}/a/a.go:1:1", "message": "old"}]}}, indent=1
        )
        broken = "echo '# example.com/a/b' >&2; echo 'vet: b/c.go:1:1: undefined: z' >&2; exit 1"
        self.program(
            "go",
            f'case " $* " in *" ./a ./b "*) echo \'{old}\' >&2; {broken};; *" ./b "*) {broken};; esac\necho \'{old}\' >&2\nexit 1',
        )
        self.assertIn("go vet skipped in", self.tool("go_lint", "lint", "a/a.go", "b/b.go").stderr)

    def test_gofmt_reads_only_the_nearest_golangci_config(self) -> None:
        self.program("gofmt", f'echo "$@" > {self.folder}/args.txt')
        self.write({".golangci.yml": "formatters:\n  enable: [gofmt]\n", "svc/go.mod": "module s\n", "svc/s.go": "x\n"})
        self.write({"svc/.golangci.yml": "formatters:\n  enable: [gofumpt]\n"})
        self.tool("go_lint", "gofmt", "svc/s.go")
        self.assertFalse((self.folder / "args.txt").exists())

    def test_a_load_error_without_vet_output_still_reruns_and_notes(self) -> None:
        self.write({"b/b.go": "package b\n"})
        new = json.dumps(
            {"example.com/a/a": {"printf": [{"posn": f"{self.repo}/a/a.go:2:1", "message": "bad"}]}}, indent=1
        )
        load_error = "echo 'b/wip.go:3:8: no required module provides package x' >&2; exit 1"
        self.program("go", f'case " $* " in *" ./b "*) {load_error};; esac\necho \'{new}\' >&2\nexit 1')
        done = self.tool("go_lint", "lint", "a/a.go", "b/b.go")
        self.assertEqual(
            (["a/a.go:2: printf bad"], True), (done.stdout.splitlines(), "go vet skipped in" in done.stderr)
        )

    def test_a_type_error_on_an_unchanged_line_of_a_committed_file_notes_the_package(self) -> None:
        self.program("go", "echo '# example.com/a/a' >&2; echo 'vet: a/a.go:1:9: undefined: old' >&2; exit 1")
        self.assertIn("go vet skipped in", self.tool("go_lint", "lint", "a/a.go").stderr)

    def test_a_format_the_project_sends_to_stdout_keeps_the_findings(self) -> None:
        self.write({".golangci.yml": 'version: "2"\n'})
        self.fake_golangci("a/a.go")
        fake = self.programs / "golangci-lint"
        fake.write_text(fake.read_text().replace("exit 1", "echo 'a/a.go:2:1  unused  old is unused'\nexit 1"))
        self.assertEqual(["a/a.go:2: unused old is unused"], self.tool("go_lint", "lint", "a/a.go").stdout.splitlines())

    def test_golangci_runs_at_the_version_the_project_pins(self) -> None:
        self.write({".golangci.yml": 'version: "2"\n'})
        self.fake_golangci("a/a.go")
        pinned = self.home / ".local/share/golangci-lint/2.1.6/golangci-lint"
        self.write({str(pinned): f"#!/bin/sh\necho pinned >> {self.folder}/args.txt\n"})
        pinned.chmod(0o755)
        self.tool("go_lint", "lint", "a/a.go")
        self.write(
            {".github/workflows/ci.yml": "- uses: golangci/golangci-lint-action@v8\n  with:\n    version: v2.1.6\n"}
        )
        self.tool("go_lint", "lint", "a/a.go")
        self.assertEqual("pinned", (self.folder / "args.txt").read_text().splitlines()[-1])
        self.assertNotIn("pinned", (self.folder / "args.txt").read_text().splitlines()[0])

    def test_orb_setup_installs_each_pinned_golangci_lint_once(self) -> None:
        for name in ("composer", "sudo", "uv"):
            self.program(name, "true")
        self.program(
            "go",
            f'echo "$GOBIN $@" >> {self.folder}/go.txt; mkdir -p "$GOBIN"; install /dev/null "$GOBIN/golangci-lint"',
        )
        project = self.home / "workspace/repo"
        self.write({"svc/go.mod": "module s\n", ".tool-versions": "golangci-lint 2.3.0\n"}, project)
        self.git("init", "-q", str(project))
        self.environment["PATH"] = f"{self.home / '.local/bin'}:{self.environment['PATH']}"
        self.tool("orb")
        self.tool("orb")
        bin_folder, pinned = self.home / ".local/bin", self.home / ".local/share/golangci-lint/2.3.0"
        golangci = "github.com/golangci/golangci-lint/v2/cmd/golangci-lint"
        self.assertEqual(
            sorted([f"{pinned} install {golangci}@v2.3.0", f"{bin_folder} install {golangci}@latest"]),
            sorted((self.folder / "go.txt").read_text().splitlines()),
        )

    def test_go_vet_stops_at_the_time_the_commit_check_gives_it(self) -> None:
        self.program("go", "sleep 3")
        self.environment["LINT_SECONDS"] = "1"
        done = self.tool("go_lint", "lint", "a/a.go")
        self.assertEqual((0, True), (done.returncode, "out of time" in done.stderr))

    def test_pins_and_settings_in_every_name_and_a_folder_among_them(self) -> None:
        self.fake_golangci("a/a.go")
        self.write({".githooks/pre-commit.d/x": "", "Justfile": "lint:\n  golangci-lint run\n"})
        self.write({".tool-versions": "golangci-lint 2.0.2\n"})
        pinned = self.home / ".local/share/golangci-lint/2.0.2/golangci-lint"
        self.write({str(pinned): f"#!/bin/sh\necho pinned >> {self.folder}/args.txt\n"})
        pinned.chmod(0o755)
        done = self.tool("go_lint", "lint", "a/a.go")
        self.assertEqual((1, "a/a.go:2: unused old is unused"), (done.returncode, done.stdout.strip()))
        self.assertNotIn("pinned", (self.folder / "args.txt").read_text())
