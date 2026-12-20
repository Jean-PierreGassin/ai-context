import contextlib
import io
import json
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import write_files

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
    "claude/settings.json": json.dumps(OUR_SETTINGS),
    "codex/hooks.json": json.dumps({"hooks": {"PreToolUse": [OUR_GROUP]}}),
    "codex/config.toml": "sandbox = 1\n",
    "codex/rules/review.rules": "rule",
    "claude/CLAUDE.md": "@~/.agents/AGENTS.md\n",
    "gemini/config/hooks.json": json.dumps({"ai-context": {"PreToolUse": [OUR_GROUP]}}),
}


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
        self.enterContext(mock.patch.object(install, "SOURCE", self.source))

    def act(self, command="install"):
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            install.main([command, "--home", str(self.home)])
        return output.getvalue()

    def write(self, files):
        write_files(self.home, files)

    def read(self, path):
        return (self.home / path).read_text()

    def read_settings(self):
        return json.loads(self.read(SETTINGS))

    def assert_refused(self, message):
        before = [*self.home.rglob("*")]
        self.assertRaisesRegex(SystemExit, message, self.act)
        self.assertEqual([*self.home.rglob("*")], before)

    def test_an_old_python_is_named(self):
        with mock.patch("sys.version_info", (3, 11)), self.assertRaisesRegex(SystemExit, "needs Python 3.12"):
            runpy.run_path(install.__file__)

    def test_empty_home_and_back(self):
        self.act()
        for path, text in {
            ".agents/AGENTS.md": "rules",
            ".codex/AGENTS.md": "rules",
            ".gemini/AGENTS.md": "rules",
            ".claude/CLAUDE.md": "@~/.agents/AGENTS.md\n",
            ".agents/skills/plan/SKILL.md": "plan",
            ".claude/skills/plan/SKILL.md": "plan",
            ".agents/tools/guard.py": "guard",
            ".codex/config.toml": "sandbox = 1\n",
            ".codex/rules/review.rules": "rule",
        }.items():
            self.assertEqual(self.read(path), text)
        self.act("uninstall")
        self.assertEqual([path for path in read_tree(self.home) if not path.startswith(".local/state")], [".local"])

    def test_install_removes_dropped_files(self):
        self.write({".agents/tools/guard.py": "theirs"})
        self.act()
        (self.source / "tools/guard.py").unlink()
        (self.source / "skills/plan/SKILL.md").unlink()
        write_files(self.source, {"claude/settings.json": json.dumps({"permissions": {"allow": ["Pull"]}})})
        self.act()
        self.assertFalse((self.home / ".agents/skills").exists())
        self.assertEqual(self.read_settings(), {"permissions": {"allow": ["Pull"]}})
        self.assertEqual(self.read(".agents/tools/guard.py"), "theirs")
        self.act("uninstall")

    def test_uninstall_restores_others(self):
        theirs = {"model": "haiku", "theme": "dark", "hooks": {"PreToolUse": [OTHER_GROUP]}}
        theirs["permissions"] = {"allow": ["Push", "Theirs"], "deny": []}
        files = {".claude/skills/other/SKILL.md": "other", ".claude/CLAUDE.md": "their rules"}
        self.write(files | {SETTINGS: json.dumps(theirs)})
        (self.home / SETTINGS).chmod(0o600)
        self.act()
        merged = self.read_settings()
        self.assertEqual((merged["model"], merged["permissions"]["allow"]), ("opus", ["Push", "Theirs"]))
        self.assertEqual(merged["hooks"]["PreToolUse"], [OTHER_GROUP, OUR_GROUP])
        self.assertEqual((self.home / SETTINGS).stat().st_mode & 0o777, 0o600)
        self.act("uninstall")
        self.assertEqual(self.read_settings(), theirs)
        self.assertEqual({path: self.read(path) for path in files}, files)

    def test_uninstall_keeps_later_changes(self):
        self.act()
        settings = self.read_settings() | {"model": "sonnet", "hooks": {"PreToolUse": [OUR_GROUP, OTHER_GROUP]}}
        self.write({SETTINGS: json.dumps(settings)})
        self.act("uninstall")
        self.assertEqual(self.read_settings(), {"model": "sonnet", "hooks": {"PreToolUse": [OTHER_GROUP]}})

    def test_own_choices_stay(self):
        config = '# mine\nmodel = "x"\nsandbox = 2 # why\n\n[a]\nsandbox = 3\n'
        self.write({".codex/config.toml": config, SETTINGS: '{"statusLine": "mine"}'})
        self.act()
        self.assertEqual(self.read_settings()["statusLine"], "mine")
        self.assertEqual(self.read(".codex/config.toml"), config.replace("sandbox = 2 # why", "sandbox = 1"))
        self.assertIn("Nothing", self.act())
        self.act("uninstall")
        self.assertEqual(self.read(".codex/config.toml"), config)

    def test_a_file_it_cannot_merge_stops_it(self):
        for name, text, message in (
            (".codex/hooks.json", "{broken", "not valid JSON"),
            (".codex/config.toml", "[sandbox]\n", "cannot take these keys"),
        ):
            self.write({name: text})
            self.assert_refused(message)
            (self.home / name).unlink()

    def test_rollback_steps_back(self):
        self.write({".agents/AGENTS.md": "mine", SETTINGS: '{"model":"haiku"}'})
        original = read_tree(self.home)
        self.act()
        installed = read_tree(self.home)
        self.assertIn("Nothing", self.act())
        self.assertEqual(read_tree(self.home), installed)
        self.assertEqual(next((self.home / install.SNAPSHOTS).iterdir()).stat().st_mode & 0o777, 0o700)
        self.act("uninstall")
        self.act("rollback")
        self.assertEqual(read_tree(self.home), installed)
        self.act("rollback")
        self.assertEqual(read_tree(self.home), original)
        self.assertRaisesRegex(SystemExit, "No snapshot", self.act, "rollback")

    def test_ten_snapshots_stay(self):
        for number in range(12):
            write_files(self.source, {"AGENTS.md": f"rules {number}"})
            self.act()
        self.assertEqual(len(list((self.home / install.SNAPSHOTS).iterdir())), 10)
        self.act("rollback")
        self.assertEqual(self.read(".agents/AGENTS.md"), "rules 10")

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
        self.write(old | {SETTINGS: json.dumps(settings)})
        original = read_tree(self.home)
        self.act()
        self.assertEqual([(self.home / path).exists() for path in old], [False, False, True, False])
        merged = self.read_settings()
        self.assertEqual(merged["permissions"]["allow"], ["Theirs", "Push"])
        self.assertEqual(merged["autoMode"], {"allow": ["ours"], "environment": ["kept"]})
        self.assertEqual(merged["hooks"], {"PreToolUse": [OTHER_GROUP, OUR_GROUP]})
        self.act("rollback")
        self.assertEqual(read_tree(self.home), original)

    def test_a_symlink_stops_it(self):
        for name in (".claude", ".codex/AGENTS.md"):
            link = self.home / name
            link.parent.mkdir(exist_ok=True)
            link.symlink_to(self.source)
            self.assert_refused("symlink")
            link.unlink()
