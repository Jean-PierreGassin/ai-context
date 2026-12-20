import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import time
import tomllib

from background import keep_building
from cargo_config import (
    clippy_config,
    crates_of,
    is_broken_elsewhere,
    is_reported,
    layer_flags,
    outside_commit,
    project_flags,
    targets,
)
from changes import root_of
from report import report


def ask_cargo(arguments: list[str], cargo: pathlib.Path, environment: dict, deadline: float) -> tuple | None:
    if (seconds := deadline - time.monotonic()) <= 0:
        return None

    options = {"cwd": cargo.parent, "env": environment, "text": True, "start_new_session": True}
    process = subprocess.Popen(["cargo", *arguments], stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options)

    for stop in (signal.SIGTERM, signal.SIGINT):
        signal.signal(stop, lambda *_: (os.killpg(process.pid, signal.SIGKILL), sys.exit(1)))

    try:
        stdout, stderr = process.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)

        if arguments[0] == "clippy":
            keep_building(["cargo", *arguments], options["cwd"], options["env"])

        return None

    return process.returncode, stdout, stderr


def run_clippy(root: pathlib.Path, cargo: pathlib.Path, layer: dict, deadline: float) -> tuple | None:
    environment = os.environ | {"RUSTUP_AUTO_INSTALL": "0"}
    version = ask_cargo(["clippy", "--version"], cargo, environment, deadline)
    located = ask_cargo(["locate-project", "--workspace", "--message-format", "plain"], cargo, environment, deadline)

    if version and version[0]:
        raise SystemExit(f"rust_lint: clippy or its toolchain is missing for {cargo}, so add it with rustup there")

    if not version or not located:
        return None

    if located[0] or "package" not in tomllib.loads(cargo.read_text()):
        metadata = ["metadata", "--no-deps", "--format-version", "1"]
        checked = located if located[0] else ask_cargo(metadata, cargo, environment, deadline)
        return checked and (checked[0], "", checked[2], cargo.parent)

    flags = layer_flags(cargo, layer) + project_flags(cargo, root)
    command = ["clippy", "--quiet", *targets(cargo, root), "--message-format", "json", "--no-deps"]
    command += ["--manifest-path", str(cargo), "--", *flags, "--cap-lints=warn"]
    environment |= {"CLIPPY_CONF_DIR": str(clippy_config(cargo, root, layer))}
    ran = ask_cargo(command, cargo, environment, deadline)

    return ran and (*ran, pathlib.Path(located[1].strip()).parent)


def clippy(root: pathlib.Path, cargo: pathlib.Path, layer: dict, deadline: float) -> tuple[int, list, list, str]:
    if not (ran := run_clippy(root, cargo, layer, deadline)):
        raise SystemExit(
            f"rust_lint: clippy ran out of time on {cargo}, likely a cold build; it keeps building in the background, so commit again in a few minutes"
        )

    returncode, stdout, stderr, workspace = ran
    found, errors = [], []

    for message in (json.loads(line) for line in stdout.splitlines() if line.startswith("{")):
        said = message.get("message") if message.get("reason") == "compiler-message" else None
        primary = [span for span in (said or {}).get("spans", []) if span["is_primary"]][:1]
        path = (workspace / primary[0]["file_name"]).resolve() if primary else None
        code = path and ((said.get("code") or {}).get("code") or said["level"])

        if said and said["level"] == "error":
            location = path and (path.relative_to(root) if path.is_relative_to(root) else path)
            errors.append((location and str(location), said["rendered"]))

        if path and path.is_relative_to(root) and is_reported(code, path, cargo.parent):
            text = f"{code} {said['message']}"
            end = primary[0]["line_end" if code == "clippy::too_many_arguments" else "line_start"]
            found.append((str(path.relative_to(root)), primary[0]["line_start"], end, text))

    return returncode, found, errors, stderr.strip()


def main(arguments: list[str]) -> int:
    tool, *given = arguments or [""]
    root = pathlib.Path(root_of("."))
    rust = [pathlib.Path(path) for path in given if path.endswith((".rs", "Cargo.toml"))]
    files = [str((path.parent.resolve() / path.name).relative_to(root)) for path in rust]

    if tool != "clippy" or not given:
        raise SystemExit("usage: rust_lint.py clippy <files>")

    if not files:
        return 0

    os.environ["PATH"] += f"{os.pathsep}{pathlib.Path.home() / '.cargo/bin'}"

    if not shutil.which("cargo"):
        raise SystemExit("rust_lint: cargo is missing, so install Rust from rustup.rs")

    layer = tomllib.loads(pathlib.Path(__file__).with_name("lint.toml").read_text())["clippy"]
    guard_seconds = float(os.environ.get("LINT_SECONDS", "30"))
    found, deadline = [], time.monotonic() + guard_seconds

    edited_elsewhere, is_build_changed = outside_commit(root, files)

    for cargo in crates_of(root, files):
        try:
            failed, crate_found, errors, said = clippy(root, cargo, layer, deadline)
        except tomllib.TOMLDecodeError as error:
            print(f"rust_lint: clippy skipped for {cargo}, its TOML is not TOML 1.0: {error}", file=sys.stderr)
            continue

        if (
            failed
            and is_broken_elsewhere(cargo, root, [path for path, _ in errors], edited_elsewhere, files)
            and (errors or not is_build_changed)
        ):
            print(f"rust_lint: clippy skipped for {cargo}, files outside this commit do not build", file=sys.stderr)
            continue

        if failed:
            print("".join(text for _, text in errors) + said, file=sys.stderr)
            return failed

        found += [each for each in crate_found if each[0] in files]

    return report(root, found)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
