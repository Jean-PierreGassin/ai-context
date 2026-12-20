import os
import shutil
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

    def test_the_orb_installs_what_ci_pins_and_the_latest_of_what_the_project_runs(self) -> None:
        workflows = {
            "iac": 'env:\n  TF: "1.11.4"\nwith:\n  terraform_version: ${{ env.TF }}\n  tflint_version: v0.66.0\n',
            "infra": "with:\n  tofu_version: ${{ env.TOFU }}\n",
        }

        for name, workflow in workflows.items():
            self.write(
                {".github/workflows/ci.yml": workflow, "infra/main.tf": "", "infra/Makefile": "fmt:\n\ttofu fmt\n"},
                self.home / "workspace" / name,
            )
            self.git("init", "-q", str(self.home / "workspace" / name))

        (self.programs / "git").symlink_to(shutil.which("git"))
        ignored = {
            ".gitignore": ".terraform/\n",
            ".terraform/m/main.tf": "",
            ".terraform/m/Makefile": "f:\n\tterraform fmt\n",
        }
        self.write(ignored, self.home / "workspace/infra")
        fetched = []

        def refuse_download(url: str, timeout: int) -> None:
            fetched.append(url)
            raise OSError(timeout)

        with (
            mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(self.programs)}),
            mock.patch("urllib.request.urlopen", refuse_download),
        ):
            installs.install_terraform_tools()

        self.assertRegex(fetched[0], r"releases\.hashicorp\.com/terraform/1\.11\.4/terraform_1\.11\.4_\w+\.zip$")
        self.assertRegex(fetched[1], r"tflint/releases/download/v0\.66\.0/tflint_\w+\.zip$")
        self.assertEqual(["https://github.com/opentofu/opentofu/releases/latest"], fetched[2:])

    def test_the_orb_ignores_formatters_named_in_gitignored_modules(self) -> None:
        project = self.home / "workspace/infra"
        self.write({".gitignore": ".terraform/\n", "main.tf": "", "Makefile": "f:\n\ttofu fmt\n"}, project)
        self.write({".terraform/m/main.tf": "", ".terraform/m/Makefile": "f:\n\tterraform fmt\n"}, project)
        self.write({"m/.tflint.hcl": 'plugin "aws" {\n  source = "github.com/x/aws"\n}\n'}, project)
        self.program("tflint", f'echo "$(pwd) $*" >> {self.folder}/tflint.txt')
        self.git("init", "-q", str(project))
        (self.programs / "git").symlink_to(shutil.which("git"))
        fetched = []

        def refuse_download(url: str, timeout: int) -> None:
            fetched.append(url)
            raise OSError(timeout)

        with (
            mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(self.programs)}),
            mock.patch("urllib.request.urlopen", refuse_download),
        ):
            installs.install_terraform_tools()

        self.assertEqual([], [url for url in fetched if "terraform/" in url or "hashicorp" in url])
        self.assertIn("https://github.com/opentofu/opentofu/releases/latest", fetched)
        init = f"{project / 'm'} --init --config={project / 'm/.tflint.hcl'}"
        self.assertEqual([init], (self.folder / "tflint.txt").read_text().splitlines())
