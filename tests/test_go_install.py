import os
import shutil
from unittest import mock

import installs
from support import ToolTest


class GoInstallTest(ToolTest):
    def test_orb_setup_installs_each_golangci_lint_once_and_again_when_built_with_an_older_go(self) -> None:
        for name in ("sudo", "uv"):
            self.program(name, "true")
        self.program("composer", f"echo composer >> {self.folder}/go.txt")
        self.program(
            "go",
            f'echo "$GOBIN $@" >> {self.folder}/go.txt; mkdir -p "$GOBIN"; built="$GOBIN/golangci-lint"\n'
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
        self.assertEqual("composer", calls[0])
        self.assertEqual(
            sorted(
                [f"{pinned} install {golangci}@v2.3.0", f"{bin_folder} install {golangci}@latest"]
                + [f"{pinned} install {golangci}@v2.3.0"]
            ),
            sorted(call for call in calls if " install " in call),
        )
        self.assertIn(" vet -json ./.", calls)

    def test_orb_setup_installs_the_newest_go_the_modules_ask_for_when_its_go_is_older(self) -> None:
        cases = [
            ("", ["1.26.7", "1.27", "1.9.3"], ["go1.27.0"]),
            ("", ["1.20", "1.19.3"], ["go1.21.0"]),
            ("go1.26.7", ["1.27"], ["go1.27.0"]),
            ("go1.27.5", ["1.27"], []),
        ]

        for at, (have, versions, expected) in enumerate(cases):
            home = self.home / str(at)
            self.program("go", f"echo {have}") if have else (self.programs / "go").unlink(missing_ok=True)

            for name, version in zip(("api", "cli", "old"), versions, strict=False):
                self.write({"go.mod": f"module m\n\ngo {version}\n", "main.go": ""}, home / name)

            fetched = []

            def refuse_download(url: str, timeout: int, into: list = fetched) -> None:
                into.append(url)
                raise OSError(timeout)

            with (
                mock.patch.dict(os.environ, {"HOME": str(home), "PATH": str(self.programs)}),
                mock.patch.object(installs, "repositories", lambda root=home: sorted(root.iterdir())),
                mock.patch("urllib.request.urlopen", refuse_download),
            ):
                installs.install_go_tools()

            self.assertEqual(expected, [url.split("/")[-1].split(".linux")[0] for url in fetched])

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
