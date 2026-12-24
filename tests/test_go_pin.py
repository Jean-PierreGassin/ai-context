import time

from go_project import golangci_pin
from support import ToolTest


class GoPinTest(ToolTest):
    def test_every_mise_form_of_a_pin_counts(self) -> None:
        forms = ['golangci-lint = "2.1.6"', '"golangci-lint" = "2.1.6"', '"aqua:golangci/golangci-lint" = "2.1.6"']
        forms += ['golangci-lint = { version = "2.1.6" }']

        for form in forms:
            self.write({"go.mod": "module m\n", "mise.toml": f"[tools]\n{form}\n"})
            self.assertEqual("2.1.6", golangci_pin(self.repo, self.repo), form)

        self.write({"mise.toml": '[tools]\ngolangci-lint = "latest"\n'})
        self.assertIsNone(golangci_pin(self.repo, self.repo))

    def test_a_pinned_golangci_keeps_building_when_it_runs_out_of_time(self) -> None:
        self.write({".golangci.yml": 'version: "2"\n', ".tool-versions": "golangci-lint 2.4.0\n"})
        self.write({"go.mod": "module m\n", "a.go": "package m\n"})
        self.program("go", "true")
        pinned, log = self.home / ".local/share/golangci-lint/2.4.0/golangci-lint", self.folder / "pinned.txt"
        self.write({str(pinned): f"#!/bin/sh\necho start >> {log}; sleep 2; echo end >> {log}\n"})
        pinned.chmod(0o755)
        self.environment["LINT_SECONDS"] = "1"
        self.assertIn("keeps building in the background", self.tool("go_lint", "lint", "a.go").stderr)
        deadline = time.monotonic() + 10

        while "end" not in log.read_text() and time.monotonic() < deadline:
            time.sleep(0.1)

        self.assertEqual(["start", "start", "end"], log.read_text().split())
