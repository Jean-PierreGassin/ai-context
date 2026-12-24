import json
import os
import subprocess
import time
from unittest import mock

import commit_line
from support import GuardCase


class CommitTest(GuardCase):
    def setUp(self) -> None:
        super().setUp()
        self.write({"policy.toml": '[repos."*"]\nmode = "enforce"\n'}, self.settings)

    def test_a_commit_runs_the_configured_checks(self) -> None:
        self.write({"commit": "lint Owner/* *.md,*.txt ! grep -n bad $FILES\n"}, self.settings)
        self.write({"app.txt": "bad\n"})
        self.assertRegex(str(self.decide("git commit -am x")), "deny.*bad")
        self.write({"app.txt": "fine\n"})
        self.expect("pass", "git commit -am x")

    def test_only_the_committed_files_are_checked(self) -> None:
        self.write({"a.ts": "const a = 1; // b\n", "b.ts": "const b = 1;\n", "app.txt": "two\n"})
        self.write({"sub/c.ts": "const a = 1; // b\n"})
        self.expect("pass", "git commit -am x", "git add b.ts && git commit -m x", "git commit --allow-empty -m x")
        self.expect(
            "deny",
            "git add -A && git commit -m x",
            "git commit -m x a.ts",
            "cd sub && git add c.ts && git commit -m x",
            'cd "$(git rev-parse --show-toplevel)" && git add a.ts && git commit -m x',
        )

    def test_a_commit_after_a_change_on_the_same_line_runs_alone(self) -> None:
        self.write({"b.ts": "const b = 1;\n", "app.txt": "two\n"})
        self.assertRegex(str(self.decide("git stash pop && git commit -am x")), "deny.*own command")
        self.expect(
            "deny",
            "printf 'const a = 1; // b' > a.ts && git add a.ts && git commit -m x",
            "cat > a.ts <<'EOF'\nconst a = 1; // b\nEOF\ngit add a.ts && git commit -m x",
            "sed -i s/two/three/ app.txt && git commit -am x",
            "git switch -c fix main && git commit -am x",
            "git diff > new.ts && git add new.ts && git commit -m x",
        )
        self.expect(
            "pass",
            "git status && git switch -c fix && git add b.ts && git commit -m x",
            "git add b.ts && git commit -m \"$(cat <<'EOF'\nx > y\nEOF\n)\"",
            "rex run -- git commit -am x",
            "git add b.ts && git commit -m a && git commit --allow-empty -m b",
            "git stash list && git remote -v && git ls-files && git commit --allow-empty -m x",
            "git log --oneline | head -3 && git diff --stat | wc -l && git commit --allow-empty -m x",
        )

    def test_a_first_commit_passes(self) -> None:
        self.git("init", "-q", str(self.folder / "new"))
        self.expect("pass", f"cd {self.folder}/new && git commit --allow-empty -m first")
        self.expect("pass", "cd - && git commit --allow-empty -m first")

    def test_no_one_keeps_a_finding(self) -> None:
        self.write({"a.ts": "const a = 1; // b\n"})
        self.git("add", "-A")
        finding = self.decide("git commit -m x")[1].splitlines()[1].split()[0]
        self.write({"agents-kept": f"{finding} the licence\n"}, self.repo / ".git")
        self.expect("deny", "git commit -m x")
        self.explain("A rule that is wrong is the user's to change", "git commit -m x")

    def test_an_edit_checks_only_that_file(self) -> None:
        self.write({"commit": "format * *.txt perl -pi -e s/bad/good/ $FILES\nlint * *.txt false\n"}, self.settings)
        self.commit({"old.ts": "const a = 1; // old\n"})
        self.write({"old.ts": "const a = 1; // old\nconst b = 2;\n", "new.ts": "const c = 1; // new\n"})
        self.write({"app.txt": "bad\n", "other.txt": "bad\n", ".gitignore": "kept.ts\n", "kept.ts": "// x\n"})

        self.assertEqual("", self.tool("commit", "old.ts").stdout.strip())
        self.assertIn("comment", self.tool("commit", "new.ts").stdout)
        self.assertEqual(
            "app.txt was formatted, so read it again before the next edit\nfalse",
            self.tool("commit", "app.txt").stdout.strip(),
        )
        self.assertEqual(
            ("good\n", "bad\n"), ((self.repo / "app.txt").read_text(), (self.repo / "other.txt").read_text())
        )
        self.assertEqual("false", self.tool("commit", "app.txt").stdout.strip())
        self.assertEqual("", self.tool("commit", "kept.ts").stdout.strip())

    def test_an_edit_is_formatted_by_the_project_formatter_that_owns_it(self) -> None:
        self.write({".prettierrc": "{}\n", "a.ts": "const bad = 1;\n"})
        self.write({"node_modules/.bin/prettier": '#!/bin/sh\nfor f; do :; done\nperl -pi -e s/bad/good/ "$f"\n'})
        (self.repo / "node_modules/.bin/prettier").chmod(0o755)
        said = self.tool("commit", "a.ts").stdout
        self.assertEqual(("const good = 1;\n", True), ((self.repo / "a.ts").read_text(), "a.ts was formatted" in said))
        self.write({"package.json": '{"lint-staged": {"**/*.{js,ts}": ["eslint --fix"]}}', "a.ts": "const bad = 1;\n"})
        self.write({"eslint.config.js": "export default []\n"})
        self.write(
            {
                "node_modules/.bin/eslint": '#!/bin/sh\nfor f; do :; done\ncase "$*" in *--fix*) perl -pi -e s/bad/fixed/ "$f";; esac\necho []\n'
            }
        )
        (self.repo / "node_modules/.bin/eslint").chmod(0o755)
        self.tool("commit", "a.ts")
        self.assertEqual("const fixed = 1;\n", (self.repo / "a.ts").read_text())

    def test_lint_lines_run_at_once_and_share_one_budget(self) -> None:
        wait = "for i in $(seq 50); do test -f {1} && break; sleep 0.1; done; test -f {1} && echo saw {1} $LINT_SECONDS"
        lines = [
            f"lint * *.txt touch {mine}; {wait.format(mine, other)}; false" for mine, other in (("a", "b"), ("b", "a"))
        ]
        self.write({"commit": "\n".join(lines) + "\n"}, self.settings)
        self.write({"app.txt": "two\n"})
        said = self.decide("git commit -am x")[1]
        self.assertRegex(said, r"saw b (39|40)\b")
        self.assertRegex(said, r"saw a (39|40)\b")

    def test_the_budget_is_shared_by_every_commit_in_a_command_and_ends_a_late_line(self) -> None:
        self.write({"commit": f"lint * *.txt sleep 2; echo $LINT_SECONDS >> {self.folder}/seen.txt\n"}, self.settings)
        self.write({"app.txt": "two\n"})
        self.expect("pass", "git commit -am x && git commit -am y")
        first, second = map(int, (self.folder / "seen.txt").read_text().split())
        self.assertEqual((40, True), (first, second <= first - 2))
        started = time.monotonic()
        late = f"sleep 30 & echo $! > {self.folder}/pid; wait"
        self.assertEqual(f"{late}\n{commit_line.TIMED_OUT}", commit_line.run(late, ".", [], started + 1))
        self.assertLess(time.monotonic() - started, 5)
        time.sleep(0.5)
        left = ["ps", "-o", "stat=", "-p", (self.folder / "pid").read_text().strip()]
        self.assertIn(subprocess.run(left, capture_output=True, text=True, check=False).stdout.strip()[:1], ("", "Z"))

    def test_checks_use_the_project_devbox_without_its_shell(self) -> None:
        env = {"PHP_INI_SCAN_DIR": "$PWD/ext", "PATH": "$PWD/devbox.d/bin:$PATH"}
        self.write({"devbox.json": json.dumps({"packages": {"php": "8.3"}, "env": env})}, self.folder)
        command = "php; echo $PHP_INI_SCAN_DIR; false"
        self.assertNotIn("devbox php", commit_line.run(command, str(self.repo), []))
        self.write({".devbox/nix/profile/default/bin/php": "#!/bin/sh\necho devbox php\n"}, self.folder)
        (self.folder / ".devbox/nix/profile/default/bin/php").chmod(0o755)
        said = commit_line.run(command, str(self.repo), []).splitlines()
        self.assertEqual(["devbox php", f"{self.folder}/ext"], said[1:])
        shell = self.home / "workspace/tixshell"
        (shell / "workspace").mkdir(parents=True)
        (self.folder / ".devbox").rename(shell / ".devbox")
        (self.folder / "devbox.json").rename(shell / "devbox.json")
        (shell / "workspace/thing").symlink_to(self.repo)

        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            said = commit_line.run(command, str(self.repo), []).splitlines()

        self.assertEqual(["devbox php", f"{shell}/ext"], said[1:])

    def test_a_commit_of_thousands_of_files_checks_every_one_in_parts(self) -> None:
        files = [f"vendor/some-library/src/components/generated/{number:05}/file.txt" for number in range(3000)]
        self.assertEqual("", commit_line.run(f"printf '%s\\n' $FILES >> {self.folder}/seen.txt", ".", files))
        self.assertEqual(sorted(files), sorted((self.folder / "seen.txt").read_text().splitlines()))
        localized = [f"docs/文档/{number:05}/说明文件.txt" for number in range(3900)]
        self.assertEqual("", commit_line.run(": $FILES", ".", localized))
        said = commit_line.run(": $FILES; echo found; false", ".", files)
        self.assertEqual(True, said.startswith(": $FILES; echo found; false\nfound") and said.count("found") > 2)
