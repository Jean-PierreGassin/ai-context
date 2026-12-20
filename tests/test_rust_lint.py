import json

from support import ToolTest


class RustLintTest(ToolTest):
    def fake_cargo(self, spans: list[tuple[str, int, int, str]], code: int = 0) -> None:
        lines = [
            json.dumps(
                {
                    "reason": "compiler-message",
                    "message": {
                        "level": "warning",
                        "code": {"code": lint},
                        "message": "todo",
                        "spans": [{"is_primary": True, "file_name": path, "line_start": row, "line_end": end}],
                    },
                }
            )
            for path, row, end, lint in spans
        ]
        output = "".join(f"echo '{line}'\n" for line in lines)
        record = (
            f'echo "$@" > {self.folder}/cargo-args.txt\ncat "$CLIPPY_CONF_DIR/clippy.toml" > {self.folder}/clippy.txt'
            f'\necho "$PWD $RUSTUP_AUTO_INSTALL" > {self.folder}/env.txt'
        )
        locate = f'[ "$1" != locate-project ] || {{ echo "{self.repo}/Cargo.toml"; exit 0; }}'
        self.program("cargo", f'[ "$2" != --version ] || exit 0\n{locate}\n{record}\n{output}exit {code}')

    def test_the_project_lints_and_clippy_config_win_over_the_layer(self) -> None:
        workspace = '[workspace]\nmembers = ["core"]\n[workspace.lints.clippy]\n'
        workspace += 'pedantic = { level = "allow", priority = -1 }\ntodo = "allow"\n'
        self.write({"Cargo.toml": workspace, "clippy.toml": "too-many-arguments-threshold = 6\n"})
        self.write({"core/Cargo.toml": "[package]\nname = 'core'\n[lints]\nworkspace = true\n", "core/src/lib.rs": ""})
        self.fake_cargo([])
        self.assertEqual(0, self.tool("rust_lint", "clippy", "core/src/lib.rs").returncode)
        arguments = (self.folder / "cargo-args.txt").read_text()
        self.assertIn(f"--no-deps --manifest-path {self.repo}/core/Cargo.toml -- -Wclippy::pedantic", arguments)
        self.assertIn("-Wunreachable_pub -Dunsafe_code", arguments)
        self.assertTrue(
            arguments.strip().endswith("-Aclippy::too_many_lines -Aclippy::pedantic -Aclippy::todo --cap-lints=warn")
        )
        config = (self.folder / "clippy.txt").read_text()
        self.assertIn("allow-unwrap-in-tests = true\n", config)
        self.assertIn("too-many-arguments-threshold = 6", config)
        self.assertNotIn("too-many-arguments-threshold = 4", config)

        self.write({"core/src/main.rs": ""})
        self.tool("rust_lint", "clippy", "core/src/lib.rs")
        self.assertNotIn("unreachable_pub", (self.folder / "cargo-args.txt").read_text())

    def test_only_findings_on_added_lines_are_reported_once(self) -> None:
        self.write({"Cargo.toml": '[workspace]\nmembers = ["core"]\n', "core/Cargo.toml": "[package]\nname = 'core'\n"})
        self.commit({"core/src/lib.rs": "fn a() {}\nfn b() {}\n"})
        self.write({"core/src/lib.rs": "fn a() {}\nfn c() {}\n", "core/src/unstaged.rs": "fn d() {}\n"})
        todo = "clippy::todo"
        self.fake_cargo(
            [("core/src/lib.rs", 1, 1, todo), ("core/src/lib.rs", 2, 2, todo), ("core/src/lib.rs", 2, 2, todo)]
            + [("core/src/unstaged.rs", 1, 1, todo)]
        )
        done = self.tool("rust_lint", "clippy", "core/src/lib.rs", "notes.md")
        self.assertEqual((1, ["core/src/lib.rs:2: clippy::todo todo"]), (done.returncode, done.stdout.splitlines()))

    def test_spans_unreachable_pub_and_where_clippy_runs(self) -> None:
        self.write({"core/Cargo.toml": "[package]\nname = 'core'\n", "core/src/lib.rs": ""})
        self.commit({"core/src/x.rs": "a\nb\nc\n"})
        self.write({"core/src/x.rs": "a\nB\nc\n", "core/tests/t.rs": "h\n"})
        self.write({"core/tests/support/mod.rs": "h\n", "core/tests/flow/main.rs": "h\n"})
        self.fake_cargo(
            [("core/src/x.rs", 1, 3, "clippy::too_many_arguments"), ("core/src/x.rs", 1, 3, "clippy::todo")]
            + [("core/tests/t.rs", 1, 1, "dead_code"), ("core/tests/t.rs", 1, 1, "unreachable_pub")]
            + [("core/tests/support/mod.rs", 1, 1, "dead_code"), ("core/tests/flow/main.rs", 1, 1, "dead_code")]
        )
        done = self.tool(
            "rust_lint",
            "clippy",
            "core/src/x.rs",
            "core/tests/t.rs",
            "core/tests/support/mod.rs",
            "core/tests/flow/main.rs",
        )
        self.assertEqual(
            [
                "core/src/x.rs:1: clippy::too_many_arguments todo",
                "core/tests/t.rs:1: dead_code todo",
                "core/tests/flow/main.rs:1: dead_code todo",
            ],
            done.stdout.splitlines(),
        )
        self.assertEqual(f"{self.repo}/core 0", (self.folder / "env.txt").read_text().strip())
        self.assertIn("--package core --lib --bins --tests --examples", (self.folder / "cargo-args.txt").read_text())
        self.commit({"core/Cargo.lock": "version = 4\n"}, "lock")
        self.tool("rust_lint", "clippy", "core/src/x.rs")
        self.assertIn("--package core --locked --lib", (self.folder / "cargo-args.txt").read_text())

    def test_orb_setup_adds_clippy_with_rustup_when_cargo_lacks_it(self) -> None:
        for name in ("composer", "sudo", "uv"):
            self.program(name, "true")

        self.program("cargo", "exit 1")
        self.program("rustup", f'echo "$@" >> {self.folder}/rustup.txt')
        self.write(
            {"src/main.rs": "", "Cargo.toml": "[package]\nname = 'g'\n", "z/Cargo.toml": "[package]\nname = 'z'\n"},
            self.home / "workspace/game",
        )
        self.git("init", "-q", str(self.home / "workspace/game"))
        self.tool("orb")
        self.assertEqual(["component add clippy"], (self.folder / "rustup.txt").read_text().splitlines())
        self.program("cargo", f'echo "$*" >> {self.folder}/cargo.txt\ncase "$*" in *game/Cargo.toml*) exit 101;; esac')
        self.tool("orb")
        self.assertEqual(1, len((self.folder / "rustup.txt").read_text().splitlines()))
        warmed = [
            call for call in (self.folder / "cargo.txt").read_text().splitlines() if call.startswith("clippy --quiet")
        ]
        self.assertIn(f"--manifest-path {self.home / 'workspace/game/Cargo.toml'}", " ".join(warmed))
        order = [call.split("--manifest-path ")[1].split()[0] for call in warmed if "--manifest-path" in call]
        self.assertEqual(
            [str(self.home / "workspace/game/z/Cargo.toml"), str(self.home / "workspace/game/Cargo.toml")], order[:2]
        )

    def test_clippy_stops_at_the_time_the_commit_check_gives_it(self) -> None:
        self.write({"Cargo.toml": "[package]\nname = 'a'\n", "src/lib.rs": "fn a() {}\n"})
        self.program("cargo", '[ "$2" != --version ] || exit 0\nexec tail -f /dev/null')
        self.environment["LINT_SECONDS"] = "1"
        done = self.tool("rust_lint", "clippy", "src/lib.rs")
        self.assertEqual((1, True), (done.returncode, "out of time" in done.stderr and "commit again" in done.stderr))

    def test_orb_setup_installs_the_toolchain_each_checkout_pins(self) -> None:
        for name in ("composer", "sudo", "uv"):
            self.program(name, "true")

        self.program("rustup", f'echo "$(pwd) $*" >> {self.folder}/rustup.txt')
        pinned, plain = self.home / "workspace/game", self.home / "workspace/site"
        self.write({"rust-toolchain.toml": '[toolchain]\nchannel = "1.100.0"\n', "src/main.rs": ""}, pinned)
        self.write({"README.md": ""}, plain)

        for project in (pinned, plain):
            self.git("init", "-q", str(project))

        self.tool("orb")
        calls = (self.folder / "rustup.txt").read_text().splitlines()
        self.assertEqual([f"{pinned} toolchain install"], [call for call in calls if "toolchain install" in call])
