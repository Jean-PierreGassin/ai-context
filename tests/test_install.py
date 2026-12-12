import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import install

SETTINGS = ".claude/settings.json"
OTHER_GROUP = {"hooks": [{"command": "other"}]}
OLD_HOOK = {"command": 'sh "$HOME/.agents/hooks/old.sh"'}
OUR_GROUP = {"matcher": "Bash", "hooks": [{"command": "guard.py"}]}
OUR_SETTINGS = {
    "model": "opus",
    "attribution": {"commit": ""},
    "permissions": {"allow": ["Push"], "ask": ["Send"]},
    "autoMode": {"allow": ["ours"]},
    "hooks": {"PreToolUse": [OUR_GROUP]},
}
FILES = {
    "AGENTS.md": "rules",
    "skills/plan/SKILL.md": "plan",
    "tools/guard.py": "guard",
    "claude/statusline.sh": "status",
    "claude/settings.json": json.dumps(OUR_SETTINGS),
    "codex/hooks.json": json.dumps({"hooks": {"PreToolUse": [OUR_GROUP]}}),
    "codex/config.toml": "sandbox = 1\n",
}


def write_files(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def read_tree(root):
    paths = [path for path in root.rglob("*") if "minimal-snapshots" not in str(path)]
    return {str(path.relative_to(root)): (path.stat().st_mode, path.is_file() and path.read_bytes()) for path in paths}


class InstallTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / "source"
        self.home = Path(folder.name) / "home"
        self.home.mkdir()
        write_files(self.source, FILES)
        patch = mock.patch.object(install, "SOURCE", self.source)
        patch.start()
        self.addCleanup(patch.stop)

    def run_command(self, command):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            install.main([command, "--home", str(self.home)])
        return output.getvalue()

    def read_settings(self):
        return json.loads((self.home / SETTINGS).read_text())

    def assert_refused(self, message):
        before = [*self.home.rglob("*")]
        self.assertRaisesRegex(SystemExit, message, self.run_command, "install")
        self.assertEqual([*self.home.rglob("*")], before)

    def test_empty_home_gets_every_file_and_back(self):
        self.run_command("install")
        for path, text in {
            ".agents/AGENTS.md": "rules",
            ".codex/AGENTS.md": "rules",
            ".claude/CLAUDE.md": "@~/.agents/AGENTS.md\n",
            ".agents/skills/plan/SKILL.md": "plan",
            ".claude/skills/plan/SKILL.md": "plan",
            ".agents/tools/guard.py": "guard",
            ".agents/claude/statusline.sh": "status",
            ".codex/config.toml": "sandbox = 1\n",
        }.items():
            self.assertEqual((self.home / path).read_text(), text)
        self.run_command("uninstall")
        self.assertEqual([path for path in read_tree(self.home) if not path.startswith(".local/state")], [".local"])

    def test_install_removes_what_the_source_dropped(self):
        write_files(self.home, {".agents/tools/guard.py": "theirs"})
        self.run_command("install")
        (self.source / "tools/guard.py").unlink()
        (self.source / "skills/plan/SKILL.md").unlink()
        write_files(self.source, {"claude/settings.json": json.dumps({"permissions": {"allow": ["Pull"]}})})
        self.run_command("install")
        self.assertFalse((self.home / ".agents/skills").exists())
        self.assertEqual(self.read_settings(), {"permissions": {"allow": ["Pull"]}})
        self.assertEqual((self.home / ".agents/tools/guard.py").read_text(), "theirs")
        self.run_command("uninstall")

    def test_uninstall_restores_others(self):
        theirs = {"model": "haiku", "theme": "dark", "hooks": {"PreToolUse": [OTHER_GROUP]}}
        theirs["permissions"] = {"allow": ["Push", "Theirs"], "deny": []}
        files = {".claude/skills/other/SKILL.md": "other", ".claude/CLAUDE.md": "their rules"}
        write_files(self.home, files | {SETTINGS: json.dumps(theirs)})
        (self.home / SETTINGS).chmod(0o600)
        self.run_command("install")
        merged = self.read_settings()
        self.assertEqual((merged["model"], merged["permissions"]["allow"]), ("opus", ["Push", "Theirs"]))
        self.assertEqual(merged["hooks"]["PreToolUse"], [OTHER_GROUP, OUR_GROUP])
        self.assertEqual((self.home / SETTINGS).stat().st_mode & 0o777, 0o600)
        self.run_command("uninstall")
        self.assertEqual(self.read_settings(), theirs)
        self.assertEqual({path: (self.home / path).read_text() for path in files}, files)

    def test_uninstall_keeps_later_changes(self):
        self.run_command("install")
        settings = self.read_settings() | {"model": "sonnet", "hooks": {"PreToolUse": [OUR_GROUP, OTHER_GROUP]}}
        write_files(self.home, {SETTINGS: json.dumps(settings)})
        self.run_command("uninstall")
        self.assertEqual(self.read_settings(), {"model": "sonnet", "hooks": {"PreToolUse": [OTHER_GROUP]}})

    def test_a_machine_keeps_its_own_choices(self):
        config = '# mine\nmodel = "x"\nsandbox = 2 # why\n\n[a]\nsandbox = 3\n'
        theirs = {"statusLine": {"command": "mine"}}
        write_files(self.home, {".codex/config.toml": config, SETTINGS: json.dumps(theirs)})
        write_files(self.source, {"claude/settings.json": json.dumps({"statusLine": {"command": "ours"}})})
        self.run_command("install")
        self.assertEqual(self.read_settings(), theirs)
        merged = config.replace("sandbox = 2 # why", "sandbox = 1")
        self.assertEqual((self.home / ".codex/config.toml").read_text(), merged)
        self.assertIn("Nothing", self.run_command("install"))
        self.run_command("uninstall")
        self.assertEqual((self.home / ".codex/config.toml").read_text(), config)

    def test_a_file_it_cannot_merge_stops_it(self):
        for name, text, message in (
            (".codex/hooks.json", "{broken", "not valid JSON"),
            (".codex/config.toml", "[sandbox]\n", "cannot take these keys"),
        ):
            write_files(self.home, {name: text})
            self.assert_refused(message)
            (self.home / name).unlink()

    def test_rollback_steps_back_one_at_a_time(self):
        write_files(self.home, {".agents/AGENTS.md": "mine", SETTINGS: '{"model":"haiku"}'})
        original = read_tree(self.home)
        self.run_command("install")
        installed = read_tree(self.home)
        self.assertIn("Nothing", self.run_command("install"))
        self.assertEqual(read_tree(self.home), installed)
        snapshot = next((self.home / install.SNAPSHOTS).iterdir())
        self.assertEqual(snapshot.stat().st_mode & 0o777, 0o700)
        self.run_command("uninstall")
        self.run_command("rollback")
        self.assertEqual(read_tree(self.home), installed)
        self.run_command("rollback")
        self.assertEqual(read_tree(self.home), original)
        self.assertRaisesRegex(SystemExit, "No snapshot", self.run_command, "rollback")

    def test_only_the_newest_ten_snapshots_stay(self):
        for number in range(12):
            write_files(self.source, {"AGENTS.md": f"rules {number}"})
            self.run_command("install")
        self.assertEqual(len(list((self.home / install.SNAPSHOTS).iterdir())), 10)
        self.run_command("rollback")
        self.assertEqual((self.home / ".agents/AGENTS.md").read_text(), "rules 10")

    def test_it_replaces_the_old_installer(self):
        owned = {
            "owned_skill_paths": [".agents/skills/old/SKILL.md"],
            "installed_file_hashes": {".agents/hooks/old.sh": "1", ".claude/statusline.sh": "1"},
            "owned_permissions": {"allow": ["Old"], "ask": [], "deny": []},
        }
        settings = {
            "permissions": {"allow": ["Old", "Theirs"]},
            "autoMode": {"allow": ["old"], "environment": ["kept"]},
            "hooks": {"Stop": [{"hooks": [OLD_HOOK]}], "PreToolUse": [{"hooks": [OLD_HOOK, *OTHER_GROUP["hooks"]]}]},
        }
        old = {".agents/skills/old/SKILL.md": "old", ".agents/hooks/old.sh": "old", ".claude/statusline.sh": "old"}
        old[".local/state/ai-context/global/abc/ownership.json"] = json.dumps(owned)
        write_files(self.home, old | {SETTINGS: json.dumps(settings)})
        original = read_tree(self.home)
        self.run_command("install")
        self.assertEqual([(self.home / path).exists() for path in old], [False, False, True, False])
        merged = self.read_settings()
        self.assertEqual(merged["permissions"]["allow"], ["Theirs", "Push"])
        self.assertEqual(merged["autoMode"], {"allow": ["ours"], "environment": ["kept"]})
        self.assertEqual(merged["hooks"], {"PreToolUse": [OTHER_GROUP, OUR_GROUP]})
        self.run_command("rollback")
        self.assertEqual(read_tree(self.home), original)

    def test_a_symlink_stops_before_any_write(self):
        for name in (".claude", ".codex/AGENTS.md"):
            with self.subTest(name):
                link = self.home / name
                link.parent.mkdir(exist_ok=True)
                link.symlink_to(self.source)
                self.assert_refused("symlink")
                link.unlink()
