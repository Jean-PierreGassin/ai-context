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
