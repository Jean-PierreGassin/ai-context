import os
import shutil
from unittest import mock

import installs
from support import ToolTest


class GoInstallTest(ToolTest):
    def test_orb_setup_installs_each_golangci_lint_once_and_again_when_built_with_an_older_go(self) -> None:
        for name in ("sudo", "uv", "php"):
            self.program(name, "true")
        self.program("composer", f"echo composer >> {self.folder}/go.txt")
        self.program(
            "go",
            f'[ "$1" = env ] && echo go1.26.7 && exit 0\necho "$GOBIN $@" >> {self.folder}/go.txt; mkdir -p "$GOBIN"; built="$GOBIN/golangci-lint"\n'
            'printf "#!/bin/sh\\necho built with go1.26.7\\n" > "$built"; chmod +x "$built"',
        )
        project = self.home / "workspace/repo"
        self.write(
            {"svc/go.mod": "module s\n", "svc/a.go": "", "a.php": "", ".tool-versions": "golangci-lint 2.3.0\n"},
            project,
        )
        self.git("init", "-q", str(project))
        self.environment["PATH"] = f"{self.home / '.local/bin'}:{self.environment['PATH']}"
        self.tool("orb")
        self.tool("orb")
        bin_folder, pinned = self.home / ".local/bin", self.home / ".local/share/golangci-lint/2.3.0"
        (pinned / "golangci-lint").write_text("#!/bin/sh\necho built with go1.20.1\n")
        self.tool("orb")
        golangci = "github.com/golangci/golangci-lint/v2/cmd/golangci-lint"
        calls = (self.folder / "go.txt").read_text().splitlines()
        self.assertIn("composer", calls)
        self.assertEqual(
            sorted(
                [
                    f"{pinned} install {golangci}@v2.3.0",
                    f"{bin_folder} install {golangci}@latest",
                    f"{pinned} install {golangci}@v2.3.0",
                ]
            ),
            sorted(call for call in calls if " install " in call),
        )
        self.assertNotIn(" vet -json ./.", calls)

    def test_orb_setup_never_installs_go_and_skips_golangci_lint_without_it(self) -> None:
        self.write({"go.mod": "module m\n\ngo 1.27\n", "main.go": ""}, self.home / "api")
        fetched = []

        with (
            mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(self.programs)}),
            mock.patch.object(installs, "repositories", lambda: [self.home / "api"]),
            mock.patch("urllib.request.urlopen", lambda url, **_: fetched.append(url)),
            mock.patch.object(installs, "succeeds", lambda command, *_, **__: fetched.append(command)),
        ):
            installs.install_go_tools()

        self.assertEqual([], fetched)

    def test_a_missing_or_older_golangci_lint_refuses_with_how_to_install_it(self) -> None:
        self.write({"go.mod": "module m\n", ".golangci.yml": 'version: "2"\n', "a.go": "package a\n"})
        self.program("go", "true")
        old = "a.go:1:1: could not import os (cannot decode, export data version 5 is greater than maximum 4)"
        golangci = "github.com/golangci/golangci-lint/v2/cmd/golangci-lint"
        newer = "cannot load config: the Go language version (go1.26) used to build golangci-lint is lower than 1.27"

        for said in (old, newer):
            self.program("golangci-lint", f"echo '{said}' >&2\nexit 1")
            done = self.tool("go_lint", "lint", "a.go")
            self.assertEqual((1, said), (done.returncode, done.stderr.removeprefix("go_lint: ").split(", so ")[0]))
            self.assertIn(f"GOBIN={self.programs} go install {golangci}@latest", done.stderr)
        (self.programs / "golangci-lint").unlink()
        (self.programs / "git").symlink_to(shutil.which("git"))
        self.environment["PATH"] = str(self.programs)
        done = self.tool("go_lint", "lint", "a.go")
        missing = (
            f"go_lint: golangci-lint is missing, so run GOBIN={self.home}/.local/bin go install {golangci}@latest\n"
        )
        self.assertEqual((1, missing), (done.returncode, done.stderr))
        (self.programs / "go").unlink()
        done = self.tool("go_lint", "lint", "a.go")
        self.assertEqual((1, "go_lint: go is missing, so install Go from go.dev/dl\n"), (done.returncode, done.stderr))

    def test_orb_setup_rebuilds_golangci_lint_built_with_an_older_go_than_the_one_on_path(self) -> None:
        self.program("go", f'[ "$1" = env ] && echo go1.27.5 || echo "$@" >> {self.folder}/go.txt')
        self.program("golangci-lint", "echo built with go1.26.7")
        (self.programs / "env").symlink_to(shutil.which("env"))
        self.write({"go.mod": "module m\n\ngo 1.26.7\n"}, self.home / "cli")

        with (
            mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(self.programs)}),
            mock.patch.object(installs, "repositories", lambda: [self.home / "cli"]),
        ):
            installs.install_go_tools()

        self.assertIn(
            "install github.com/golangci/golangci-lint/v2/cmd/golangci-lint@latest",
            (self.folder / "go.txt").read_text(),
        )
