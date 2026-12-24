import shutil
import subprocess

from support import TOOLS, GuardCase


class EngTest(GuardCase):
    def setUp(self) -> None:
        super().setUp()
        found = shutil.which("git") or "git"
        version = subprocess.run([found, "version"], capture_output=True, text=True, check=False).stdout.split()[-1]

        if tuple(int(part) for part in version.split(".")[:2]) < (2, 54):
            self.skipTest(f"git {version} has no config hooks")

        (self.programs / "git").symlink_to(found)
        self.write({"commit": "lint * *.txt echo bad $FILES; false\n"}, self.settings)
        command = f"python3 -B {TOOLS / 'eng.py'} hook pre-commit"
        self.git("config", "--global", "hook.ai-context.event", "pre-commit")
        self.git("config", "--global", "hook.ai-context.command", command)

    def commit_by_hand(self, text: str = "one\ntwo\n") -> subprocess.CompletedProcess[str]:
        self.write({"app.txt": text})
        self.git("add", "-A")
        command = ["git", "-C", str(self.repo), "commit", "-q", "-m", "by hand"]

        return subprocess.run(command, env=self.environment, capture_output=True, text=True, check=False)

    def test_a_commit_by_hand_is_refused_unless_the_repository_opts_out(self) -> None:
        refused = self.commit_by_hand()
        self.assertEqual(1, refused.returncode)
        self.assertIn("bad app.txt", refused.stderr)
        self.write({"policy.toml": '[repos."owner/*"]\nmode = "observe"\n'}, self.settings)
        done = self.commit_by_hand("one\ntwo\nthree\n")
        self.assertEqual(0, done.returncode)
        self.assertIn("(observe) echo bad", done.stderr)
        self.assertEqual(("pass", ""), self.decide("git commit -m x"))

    def test_a_commit_message_follows_git_commit_unless_the_repository_has_its_own(self) -> None:
        command = f"python3 -B {TOOLS / 'eng.py'} hook commit-msg"
        self.git("config", "--global", "hook.ai-context-message.event", "commit-msg")
        self.git("config", "--global", "hook.ai-context-message.command", command)
        self.write({"commit": ""}, self.settings)
        self.commit({"seed.txt": "seed\n"}, "DE-1 - Seed the history")
        self.git("switch", "-q", "-c", "de-234-ready-page")

        def commit(message: str) -> tuple[int, str]:
            self.write({"app.txt": message})
            self.git("add", "-A")
            done = subprocess.run(
                ["git", "-C", str(self.repo), "commit", "-q", "-m", message],
                env=self.environment,
                capture_output=True,
                text=True,
                check=False,
            )
            return done.returncode, done.stderr

        cases = [
            ("fix(tickets): DE-234 show a ready page", "type prefix"),
            ("Show a ready page\n\n- Adds a page", "does not start with 'DE-234 - '"),
            ("DE-234 - Show a ready page\n\nIt adds a page.", "not a bullet"),
            ("DE-234 - Show a ready page\n\n- Adds a page.", "ends with a full stop"),
            ("DE-234 - Show a ready page\n\n- Adds a page\n  for tickets\n\nAmp-Thread-ID: https://a/T-1", None),
        ]

        for message, expected in cases:
            with self.subTest(message=message):
                code, said = commit(message)
                self.assertEqual((1, True) if expected else (0, True), (code, expected in said if expected else True))

        self.git("switch", "-q", "-c", "php-84-upgrade")
        self.assertEqual(0, commit("Support UTF-8 file names")[0])
        self.git("switch", "-q", "-c", "jp/de-235-page")
        self.assertIn("does not start with 'DE-235 - '", commit("Show a page")[1])
        self.git("checkout", "-q", "--orphan", "fresh")
        self.assertIn("'DE-9 - '", commit("fix(tickets): DE-9 show a page")[1])
        self.write({"commitlint.config.js": "export default {}\n"})
        self.assertEqual(0, commit("fix(tickets): show a ready page")[0])

    def test_slow_analysis_waits_for_the_push(self) -> None:
        self.write({"commit": "lint * *.txt phpstan $FILES\n"}, self.settings)
        self.write({"policy.toml": '[repos."*"]\nmode = "enforce"\n'}, self.settings)
        self.program("phpstan", "echo slow $@; false")
        self.assertEqual(0, self.commit_by_hand().returncode)
        command = f"python3 -B {TOOLS / 'eng.py'} hook pre-push"
        self.git("config", "--global", "hook.ai-context-push.event", "pre-push")
        self.git("config", "--global", "hook.ai-context-push.command", command)
        push = ["git", "-C", str(self.repo), "push", "-q", "origin", "feature"]
        refused = subprocess.run(push, env=self.environment, capture_output=True, text=True, check=False)
        self.assertEqual((1, True), (refused.returncode, "slow app.txt" in refused.stderr))
        self.program("phpstan", "echo 'phpstan skipped, PHP is not installed here' >&2")
        passed = subprocess.run(push, env=self.environment, capture_output=True, text=True, check=False)
        self.assertEqual((0, True), (passed.returncode, "phpstan skipped, PHP is not installed" in passed.stderr))

    def test_the_project_hooks_still_run_and_a_repository_can_opt_out(self) -> None:
        self.write({"policy.toml": '[repos."*"]\nmode = "enforce"\n'}, self.settings)
        self.write({".husky/pre-commit": "#!/bin/sh\necho husky ran\n"})
        (self.repo / ".husky/pre-commit").chmod(0o755)
        self.git("config", "core.hooksPath", ".husky")
        done = self.commit_by_hand()
        self.assertEqual(1, done.returncode)
        self.assertIn("bad app.txt", done.stderr)
        self.git("config", "hook.ai-context.enabled", "false")
        done = self.commit_by_hand()
        self.assertEqual((0, "husky ran"), (done.returncode, done.stderr.strip()))

    def test_policy_observes_or_turns_off_one_tool_and_a_commit_never_rewrites(self) -> None:
        self.write(
            {"commit": "format * *.php perl -pi -e s/bad/good/ $FILES\nlint * *.txt echo bad $FILES; false\n"},
            self.settings,
        )
        policy = '[repos."owner/*"]\nmode = "enforce"\nobserve = ["echo"]\n'
        self.write({"policy.toml": policy}, self.settings)
        self.write({"a.php": "bad\n", "web/b.php": "bad\n", "web/pint.json": "{}\n"})
        done = self.commit_by_hand()
        self.assertEqual(1, done.returncode)
        self.assertIn("(observe) echo bad", done.stderr)
        self.assertIn("your formatter would reformat a.php:1; run eng.py fix", done.stderr)
        self.assertIn("(observe) round trip: your formatter would change web/b.php:1", done.stderr)
        self.assertEqual("bad\n", (self.repo / "a.php").read_text())
        self.write({"a.php": "good\n"})
        self.write({"policy.toml": policy.replace('observe = ["echo"]', 'off = ["echo"]')}, self.settings)
        allowed = self.commit_by_hand("one\nthree\n")
        self.assertEqual(0, allowed.returncode)
        self.assertNotIn("echo bad", allowed.stderr)
        self.write({"a.php": "bad\nbad\n", "web/b.php": "bad\nbad\n"})
        fixed = self.tool("eng", "fix")
        files = ((self.repo / "a.php").read_text(), (self.repo / "web/b.php").read_text())
        self.assertEqual(("good\ngood\n", "bad\nbad\n"), files)
        self.assertIn("left web/b.php: the project's formatter owns its layout", fixed.stdout)

    def test_one_install_sets_up_the_hook_and_tools_and_uninstall_removes_the_hook(self) -> None:
        home = self.folder / "fresh"
        home.mkdir()
        command = ["python3", "-B", str(TOOLS.parents[1] / "install.py")]
        told = self.environment | {"HOME": str(home)}

        def act(name: str) -> str:
            done = subprocess.run(
                [*command, name, "--home", str(home)], env=told, capture_output=True, text=True, check=True
            )
            return done.stdout

        said = act("install")
        self.assertIn("installed the ai-context commit and push hooks", said)
        self.assertIn("the locked tools are not installed", said)
        self.assertIn("eng.py hook pre-commit", (home / ".gitconfig").read_text())
        self.assertIn("eng.py hook pre-push", (home / ".gitconfig").read_text())
        self.assertIn("eng.py hook commit-msg", (home / ".gitconfig").read_text())
        act("uninstall")
        self.assertNotIn("ai-context", (home / ".gitconfig").read_text())
