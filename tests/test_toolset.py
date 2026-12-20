import hashlib
from unittest import mock

import toolset
from support import ToolTest


class ToolsetTest(ToolTest):
    def fake_mise(self, body: str) -> bytes:
        tools = self.folder / "installs/ruff"
        tools.mkdir(parents=True)
        (tools / "ruff").write_text("#!/bin/sh\n")
        (tools / "ruff").chmod(0o755)
        script = f'#!/bin/sh\necho "$@ $MISE_LOCKED $MISE_GLOBAL_CONFIG_FILE" >> {self.folder}/mise.txt\n'
        script += f'[ "$1" = bin-paths ] && echo {tools}\n{body}\n'

        return script.encode()

    def install(self, served: bytes, pinned: bytes) -> list[str]:
        fetched = []

        def serve(url: str, **_: int) -> mock.MagicMock:
            fetched.append(url)
            return mock.MagicMock(__enter__=lambda _: mock.MagicMock(read=lambda: served))

        with (
            mock.patch.object(toolset, "SHARE", self.folder / "share"),
            mock.patch.object(toolset, "BIN", self.folder / "share/bin"),
            mock.patch.dict(toolset.MISE_SHA256, {toolset.target(): hashlib.sha256(pinned).hexdigest()}),
            mock.patch("urllib.request.urlopen", serve),
        ):
            toolset.install()

        return fetched

    def test_a_mise_that_fails_its_checksum_installs_nothing(self) -> None:
        good = self.fake_mise("true")

        with self.assertRaisesRegex(SystemExit, "does not match its pinned checksum"):
            self.install(good + b"# tampered\n", good)

        self.assertFalse((self.folder / "share/mise/bin/mise").exists())
        self.assertFalse((self.folder / "mise.txt").exists())

    def test_locked_tools_install_in_isolation_once_and_link_by_their_real_path(self) -> None:
        good = self.fake_mise("true")
        self.assertEqual(1, len(self.install(good, good)))
        self.assertEqual([], self.install(good, good))
        calls = (self.folder / "mise.txt").read_text().splitlines()
        self.assertEqual(f"install --locked 1 {self.folder}/share/mise/config/none.toml", calls[0])
        self.assertEqual(self.folder / "installs/ruff/ruff", (self.folder / "share/bin/ruff").resolve())
        self.assertTrue((self.folder / "share/mise/tools/mise.lock").is_file())
