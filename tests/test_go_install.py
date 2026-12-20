import os
from unittest import mock

import installs
from support import ToolTest


class GoInstallTest(ToolTest):
    def test_orb_setup_installs_each_pinned_golangci_lint_once(self) -> None:
        for name in ("composer", "sudo", "uv"):
            self.program(name, "true")
        self.program(
            "go",
            f'echo "$GOBIN $@" >> {self.folder}/go.txt; mkdir -p "$GOBIN"; install /dev/null "$GOBIN/golangci-lint"',
        )
        project = self.home / "workspace/repo"
        self.write({"svc/go.mod": "module s\n", "svc/a.go": "", ".tool-versions": "golangci-lint 2.3.0\n"}, project)
        self.git("init", "-q", str(project))
        self.environment["PATH"] = f"{self.home / '.local/bin'}:{self.environment['PATH']}"
        self.tool("orb")
        self.tool("orb")
        bin_folder, pinned = self.home / ".local/bin", self.home / ".local/share/golangci-lint/2.3.0"
        golangci = "github.com/golangci/golangci-lint/v2/cmd/golangci-lint"
        calls = (self.folder / "go.txt").read_text().splitlines()
        self.assertEqual(
            sorted([f"{pinned} install {golangci}@v2.3.0", f"{bin_folder} install {golangci}@latest"]),
            sorted(call for call in calls if " install " in call),
        )
        self.assertIn(" vet -json ./.", calls)

    def test_orb_setup_installs_the_newest_go_the_modules_ask_for(self) -> None:
        for name, version in [("api", "1.26.7"), ("cli", "1.27"), ("old", "1.9.3")]:
            self.write({"go.mod": f"module m\n\ngo {version}\n", "main.go": ""}, self.home / "workspace" / name)
            self.git("init", "-q", str(self.home / "workspace" / name))

        fetched = []

        def refuse_download(url: str, timeout: int) -> None:
            fetched.append(url)
            raise OSError(timeout)

        with (
            mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(self.programs)}),
            mock.patch("urllib.request.urlopen", refuse_download),
        ):
            installs.install_go_tools()

        self.assertEqual(1, len(fetched))
        self.assertRegex(fetched[0], r"^https://go\.dev/dl/go1\.27\.0\.\w+-\w+\.tar\.gz$")

    def test_a_golangci_lint_older_than_go_refuses(self) -> None:
        self.write({"go.mod": "module m\n", ".golangci.yml": 'version: "2"\n', "a.go": "package a\n"})
        self.program("go", "true")
        old = "a.go:1:1: could not import os (cannot decode, export data version 5 is greater than maximum 4)"
        self.program("golangci-lint", f"echo '{old}' >&2\nexit 1")
        done = self.tool("go_lint", "lint", "a.go")
        self.assertEqual((1, True), (done.returncode, "older than this Go" in done.stderr))
