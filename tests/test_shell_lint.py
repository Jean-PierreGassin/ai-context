import json
import shutil

from support import ToolTest


class ShellLintTest(ToolTest):
    def fake_shellcheck(self, rows: list[tuple[int, int]]) -> None:
        comments = [{"line": row, "endLine": end, "code": 2086, "message": "Double quote"} for row, end in rows]
        output = json.dumps({"comments": comments})
        self.program("shellcheck", f"echo \"$@\" > {self.folder}/args.txt\necho '{output}'\nexit 1")

    def test_shellcheck_adds_my_checks_unless_the_project_has_its_own_rc(self) -> None:
        self.commit({"bin/a.sh": "one\ntwo\n"})
        self.write({"bin/a.sh": "one\nTWO\nthree\n"})
        self.fake_shellcheck([(1, 1), (2, 2), (1, 3), (3, 3)])
        done = self.tool("shell_lint", "shellcheck", "bin/a.sh")
        self.assertEqual(
            (1, ["bin/a.sh:2: SC2086 Double quote", "bin/a.sh:3: SC2086 Double quote"]),
            (done.returncode, done.stdout.splitlines()),
        )
        self.assertIn("--enable=add-default-case,avoid-nullary-conditions,deprecate-which,", self.read_args())
        self.assertIn(",require-double-brackets,require-variable-braces ", self.read_args())
        self.write({".shellcheckrc": "disable=SC2086\n"})
        self.tool("shell_lint", "shellcheck", "bin/a.sh")
        self.assertEqual("--format=json1 --external-sources --exclude=SC1091 bin/a.sh", self.read_args())

    def test_shfmt_runs_only_with_the_project_editorconfig_shfmt_keys(self) -> None:
        self.program("shfmt", f'echo "$@" >> {self.folder}/args.txt')
        self.write({"a.sh": "x\n", ".editorconfig": "[*.sh]\nindent_size = 4\n"})
        self.assertEqual(0, self.tool("shell_lint", "shfmt", "a.sh").returncode)
        self.assertFalse((self.folder / "args.txt").exists())
        self.write({".editorconfig": "[*.sh]\nindent_size = 4\nbinary_next_line = true\n"})
        self.assertEqual(0, self.tool("shell_lint", "shfmt", "a.sh").returncode)
        self.assertEqual("--apply-ignore --filename=a.sh", self.read_args())

    def test_shfmt_reports_only_added_lines_and_leaves_the_file_alone(self) -> None:
        self.commit({"a.sh": "old\nold\n", ".editorconfig": "[*.sh]\nbinary_next_line = true\n"})
        self.write({"a.sh": "old\nnew\nold\n"})
        self.program("shfmt", "tr a-z A-Z")
        done = self.tool("shell_lint", "shfmt", "a.sh")
        self.assertEqual((1, ["a.sh:2: shfmt would reformat this line"]), (done.returncode, done.stdout.splitlines()))
        self.assertEqual("old\nnew\nold\n", (self.repo / "a.sh").read_text())
        self.program("shfmt", "echo '<stdin>:3:1: arrays are a bash feature' >&2\nexit 1")
        self.assertEqual(0, self.tool("shell_lint", "shfmt", "a.sh").returncode)
        self.program("shfmt", "echo '<stdin>:2:1: arrays are a bash feature' >&2\nexit 1")
        done = self.tool("shell_lint", "shfmt", "a.sh")
        self.assertEqual((1, True), (done.returncode, "a.sh:2: shfmt cannot parse this line" in done.stdout))

    def test_shfmt_skips_files_outside_the_section_holding_the_shfmt_keys(self) -> None:
        self.program("shfmt", f'echo "$@" >> {self.folder}/args.txt')
        self.write(
            {
                "t/a.bats": "x\n",
                "bin/b.sh": "x\n",
                "lib/c.sh": "x\n",
                ".editorconfig": "root = true\n[*]\nindent_size = 4\n[bin/*.{sh,bash}]\nbinary_next_line = true\n",
            }
        )
        self.tool("shell_lint", "shfmt", "t/a.bats", "bin/b.sh", "lib/c.sh")
        self.assertEqual("--apply-ignore --filename=bin/b.sh", self.read_args())
        (self.folder / "args.txt").unlink()
        self.write({".editorconfig": "[{**.sh,t/{x,y/*}.bats}]\nbinary_next_line = true\n", "t/y/z.bats": "x\n"})
        self.tool("shell_lint", "shfmt", "t/a.bats", "lib/c.sh", "t/y/z.bats")
        self.assertEqual("--apply-ignore --filename=lib/c.sh\n--apply-ignore --filename=t/y/z.bats", self.read_args())
        (self.folder / "args.txt").unlink()
        self.write(
            {
                ".editorconfig": "[**/bin/*.sh]\nbinary_next_line = true\n[{x}.sh]\nbinary_next_line = true\n",
                "x.sh": "x\n",
            }
        )
        self.tool("shell_lint", "shfmt", "a.sh", "bin/b.sh", "x.sh")
        self.assertEqual("--apply-ignore --filename=bin/b.sh", self.read_args())
        (self.folder / "args.txt").unlink()
        self.write({".editorconfig": "[a{1..3}.sh]\nbinary_next_line = true\n", "a2.sh": "x\n", "a4.sh": "x\n"})
        self.tool("shell_lint", "shfmt", "a2.sh", "a4.sh")
        self.assertEqual("--apply-ignore --filename=a2.sh", self.read_args())

    def without_system_tools(self) -> None:
        (self.programs / "git").symlink_to(shutil.which("git"))
        self.environment["PATH"] = str(self.programs)

    def test_a_missing_tool_refuses_and_says_how_to_install_it(self) -> None:
        self.without_system_tools()
        self.write({"a.sh": "x\n"})
        done = self.tool("shell_lint", "shellcheck", "a.sh")
        self.assertEqual(1, done.returncode)
        self.assertIn("shellcheck is not installed here; the orb setup installs it", done.stderr)
        self.assertEqual(0, self.tool("shell_lint", "shfmt", "a.sh").returncode)

    def test_orb_setup_installs_shellcheck_and_shfmt_only_for_shell_repositories(self) -> None:
        self.without_system_tools()
        self.program("sudo", f"printf '%s\\n' \"$*\" >> {self.folder}/sudo.txt\nexit 1")
        self.program("uv", "true")
        self.tool("orb")
        self.assertFalse((self.folder / "sudo.txt").exists())
        self.write({"run": "#!/usr/bin/env bash\n", "README": "#!x\n", "data": ""}, self.home / "workspace/tools")
        (self.home / "workspace/tools/data").chmod(0)
        self.git("init", "-q", str(self.home / "workspace/tools"))
        self.tool("orb")
        calls = (self.folder / "sudo.txt").read_text().splitlines()
        self.assertIn("-n apt-get install -y -qq shellcheck shfmt", calls)
        self.assertIn("-n apt-get update -qq", calls)

    def test_a_new_bash_shebang_must_go_through_env(self) -> None:
        self.commit({"old.sh": "#!/bin/bash\nx\n"})
        bash, posix = "#!/usr/bin/bash\n", "#!/bin/sh\n"
        self.write({"old.sh": "#!/bin/bash\ny\n", "new.sh": bash, "posix.sh": posix, "env.sh": "#!/usr/bin/env bash\n"})
        self.fake_shellcheck([])
        done = self.tool("shell_lint", "shellcheck", "old.sh", "new.sh", "posix.sh", "env.sh")
        self.assertEqual(
            (1, ["new.sh:1: start the script with #!/usr/bin/env bash"]), (done.returncode, done.stdout.splitlines())
        )
        self.write({".shellcheckrc": "disable=SC2086\n"})
        self.assertEqual("", self.tool("shell_lint", "shellcheck", "new.sh").stdout)

    def test_a_failing_shellcheck_run_is_reported(self) -> None:
        self.write({"a.sh": "x\n"})
        self.program("shellcheck", "echo 'a.sh: no such file' >&2\nexit 2")
        done = self.tool("shell_lint", "shellcheck", "a.sh")
        self.assertEqual((2, "a.sh: no such file\n"), (done.returncode, done.stderr))

    def read_args(self) -> str:
        return (self.folder / "args.txt").read_text().strip()

    def test_extensionless_shell_scripts_are_checked_and_other_files_are_not(self) -> None:
        self.write(
            {
                "bin/tool": "#!/usr/bin/env bash\necho $1\n",
                "bin/run": "#!/bin/sh\necho $1\n",
                "bin/py": "#!/usr/bin/env python3\nprint(1)\n",
                "README.md": "# Read me\n",
                ".zshrc": "echo $1\n",
            }
        )
        self.fake_shellcheck([(2, 2)])
        done = self.tool("shell_lint", "shellcheck", "bin/tool", "bin/run", "bin/py", "README.md", ".zshrc")
        self.assertEqual(
            ["bin/tool:2: SC2086 Double quote", "bin/run:2: SC2086 Double quote"], done.stdout.splitlines()
        )
        (self.repo / "bin/link").symlink_to("tool")
        self.assertEqual("", self.tool("shell_lint", "shellcheck", "bin/link").stdout)
        only_readme = self.tool("shell_lint", "shellcheck", "README.md")
        self.assertEqual((0, ""), (only_readme.returncode, only_readme.stdout))
