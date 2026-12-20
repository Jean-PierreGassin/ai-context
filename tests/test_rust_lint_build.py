import json
import time

from support import ToolTest


class RustBuildTest(ToolTest):
    def test_a_failed_build_fails_with_its_errors_and_no_clippy_skips(self) -> None:
        self.write({"Cargo.toml": "[package]\nname = 'thing'\n", "src/lib.rs": ""})
        error = json.dumps({"reason": "compiler-message", "message": {"level": "error", "rendered": "error: E0308\\n"}})
        locate = f'[ "$1" != locate-project ] || {{ echo "{self.repo}/Cargo.toml"; exit 0; }}'
        build = f"echo '{error}'\necho 'could not compile' >&2\nexit 101"
        self.program("cargo", f'[ "$2" != --version ] || exit 0\n{locate}\n{build}')
        done = self.tool("rust_lint", "clippy", "src/lib.rs")
        self.assertEqual((101, "error: E0308\ncould not compile\n"), (done.returncode, done.stderr))
        (self.repo / "host.txt").symlink_to("/etc/hostname")
        done = self.tool("rust_lint", "clippy", "host.txt")
        self.assertEqual((0, ""), (done.returncode, done.stderr))

        message = {"level": "error", "message": "mismatched types", "rendered": "E0308"}
        message["spans"] = [{"is_primary": True, "file_name": "src/other.rs", "line_start": 2, "line_end": 2}]
        elsewhere = json.dumps({"reason": "compiler-message", "message": message})
        self.program("cargo", f"[ \"$2\" != --version ] || exit 0\n{locate}\necho '{elsewhere}'\nexit 101")
        self.write({"src/other.rs": "half-finished"})
        done = self.tool("rust_lint", "clippy", "src/lib.rs")
        self.assertEqual(0, done.returncode)
        self.assertIn("files outside this commit do not build", done.stderr)
        self.commit({"src/other.rs": "unchanged since the last commit"}, "other")
        self.write({"notes/todo.md": "not rust, so it cannot break the build"})
        self.assertEqual(101, self.tool("rust_lint", "clippy", "src/lib.rs").returncode)
        self.write({"src/third.rs": "another agent's unfinished change in this workspace"})
        self.assertIn("files outside this commit do not build", self.tool("rust_lint", "clippy", "src/lib.rs").stderr)
        (self.repo / "src/third.rs").unlink()

        self.program(
            "cargo", f"[ \"$2\" != --version ] || exit 0\n{locate}\necho 'failed to run custom build' >&2\nexit 101"
        )
        self.assertEqual(0, self.tool("rust_lint", "clippy", "src/lib.rs").returncode)
        self.assertEqual(101, self.tool("rust_lint", "clippy", "src/lib.rs", "build.rs").returncode)

        self.write({"Cargo.toml": "[package\n"})
        self.program("cargo", "[ \"$2\" != --version ] || exit 0\necho 'unclosed table' >&2\nexit 101")
        done = self.tool("rust_lint", "clippy", "src/lib.rs", "Cargo.toml")
        self.assertEqual((101, "unclosed table\n"), (done.returncode, done.stderr))

        self.program("cargo", "exit 1")
        done = self.tool("rust_lint", "clippy", "src/lib.rs")
        self.assertEqual((1, True), (done.returncode, "clippy or its toolchain is missing for" in done.stderr))
        (self.programs / "cargo").unlink()
        done = self.tool("rust_lint", "clippy", "a.rs")
        self.assertEqual(
            (1, "rust_lint: cargo is missing, so install Rust from rustup.rs\n"), (done.returncode, done.stderr)
        )
        self.write({".cargo/bin/cargo": "#!/bin/sh\nexit 1\n"}, self.home)
        (self.home / ".cargo/bin/cargo").chmod(0o755)
        self.assertIn("clippy or its toolchain is missing", self.tool("rust_lint", "clippy", "a.rs").stderr)

    def test_broken_generated_code_skips_only_for_another_build_script(self) -> None:
        self.write({"Cargo.toml": "[package]\nname = 'thing'\n", "src/lib.rs": "", "src/third.rs": "unfinished"})
        locate = f'[ "$1" != locate-project ] || {{ echo "{self.repo}/Cargo.toml"; exit 0; }}'

        for place in ("/elsewhere/", ""):
            span = {
                "is_primary": True,
                "file_name": f"{place}target/debug/build/thing/0f3a/out/gen.rs",
                "line_start": 1,
            }
            message = {"level": "error", "message": "mismatched types", "rendered": "E0308", "spans": [span]}
            generated = json.dumps({"reason": "compiler-message", "message": message})
            self.program("cargo", f"[ \"$2\" != --version ] || exit 0\n{locate}\necho '{generated}'\nexit 101")
            self.assertEqual(101, self.tool("rust_lint", "clippy", "src/lib.rs").returncode)
            self.write({"dep/build.rs": "another agent's unfinished build script"})
            self.assertEqual(0, self.tool("rust_lint", "clippy", "src/lib.rs").returncode)
            (self.repo / "dep/build.rs").unlink()

    def test_a_virtual_workspace_root_is_checked_by_cargo(self) -> None:
        self.write({"Cargo.toml": "[workspace]\nmembers = ['missing']\n"})
        locate = f'[ "$1" != locate-project ] || {{ echo "{self.repo}/Cargo.toml"; exit 0; }}'
        metadata = "[ \"$1\" != metadata ] || { echo 'failed to load manifest' >&2; exit 101; }"
        self.program("cargo", f'[ "$2" != --version ] || exit 0\n{locate}\n{metadata}\nexit 0')
        done = self.tool("rust_lint", "clippy", "Cargo.toml")
        self.assertEqual((101, "failed to load manifest\n"), (done.returncode, done.stderr))
        self.program("cargo", f'[ "$2" != --version ] || exit 0\n{locate}\nexit 0')
        self.assertEqual((0, ""), (self.tool("rust_lint", "clippy", "Cargo.toml").returncode, ""))

    def test_a_cold_build_past_the_time_keeps_building_in_the_background(self) -> None:
        self.write({"Cargo.toml": "[package]\nname = 'a'\n", "src/lib.rs": "fn a() {}\n"})
        log = self.folder / "clippy.txt"
        self.program(
            "cargo",
            f'case "$1 $2" in *--version) exit 0;; locate-project*) echo "$PWD/Cargo.toml";; clippy*)\n'
            f"  echo start >> {log}; sleep 3; echo end >> {log};; esac",
        )
        self.environment["LINT_SECONDS"] = "1"
        done = self.tool("rust_lint", "clippy", "src/lib.rs")
        self.assertEqual((1, True), (done.returncode, "keeps building in the background" in done.stderr))
        self.tool("rust_lint", "clippy", "src/lib.rs")
        time.sleep(4)
        self.assertEqual(["start", "start", "start", "end"], log.read_text().splitlines())
