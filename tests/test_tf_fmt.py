import os
from unittest import mock

import installs
from support import ToolTest


class TfFmtTest(ToolTest):
    def test_fmt_reports_only_added_lines_and_leaves_the_file_alone(self) -> None:
        self.commit({"Makefile": "fmt:\n\ttofu fmt\n", "main.tf": "old\nold\n"})
        self.write({"main.tf": "old\nnew\nold\n"})
        self.program("tofu", "tr a-z A-Z")
        done = self.tool("tf_lint", "fmt", "main.tf")
        self.assertEqual(
            (1, ["main.tf:2: tofu fmt would reformat this line"]), (done.returncode, done.stdout.splitlines())
        )
        self.assertEqual("old\nnew\nold\n", (self.repo / "main.tf").read_text())

    def test_the_orb_installs_the_terraform_and_tofu_versions_ci_pins(self) -> None:
        for name, pin in [("iac", 'terraform_version: "1.11.4"'), ("infra", "tofu_version: 1.13.9")]:
            self.write({".github/workflows/ci.yml": f"with:\n  {pin}\n"}, self.home / "workspace" / name)
            self.git("init", "-q", str(self.home / "workspace" / name))

        fetched = []

        def refuse_download(url: str, timeout: int) -> None:
            fetched.append(url)
            raise OSError(timeout)

        with (
            mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(self.programs)}),
            mock.patch("urllib.request.urlopen", refuse_download),
        ):
            installs.install_terraform_tools()

        self.assertEqual(3, len(fetched))
        self.assertRegex(fetched[0], r"releases/latest/download/tflint_")
        self.assertRegex(fetched[1], r"releases\.hashicorp\.com/terraform/1\.11\.4/terraform_1\.11\.4_\w+\.zip$")
        self.assertRegex(fetched[2], r"opentofu/releases/download/v1\.13\.9/tofu_1\.13\.9_\w+\.zip$")
