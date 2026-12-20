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

    def test_a_commit_by_hand_is_refused_only_where_my_rules_enforce(self) -> None:
        done = self.commit_by_hand()
        self.assertEqual(0, done.returncode)
        self.assertIn("Observe only, nothing blocks here", done.stderr)
        self.write({"enforce": "owner/*\n"}, self.settings)
        refused = self.commit_by_hand("one\ntwo\nthree\n")
        self.assertEqual(1, refused.returncode)
        self.assertIn("bad app.txt", refused.stderr)
        self.assertEqual(("pass", ""), self.decide("git commit -m x"))

    def test_the_project_hooks_still_run_and_a_repository_can_opt_out(self) -> None:
        self.write({"enforce": "*\n"}, self.settings)
        self.write({".husky/pre-commit": "#!/bin/sh\necho husky ran\n"})
        (self.repo / ".husky/pre-commit").chmod(0o755)
        self.git("config", "core.hooksPath", ".husky")
        done = self.commit_by_hand()
        self.assertEqual(1, done.returncode)
        self.assertIn("bad app.txt", done.stderr)
        self.git("config", "hook.ai-context.enabled", "false")
        done = self.commit_by_hand()
        self.assertEqual((0, "husky ran"), (done.returncode, done.stderr.strip()))
