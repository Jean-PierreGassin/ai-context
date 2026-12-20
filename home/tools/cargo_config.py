import hashlib
import json
import os
import pathlib
import tomllib

from changes import try_git


def manifest(path: pathlib.Path, root: pathlib.Path, table: str) -> pathlib.Path | None:
    folders = [path.parent, *path.parent.parents]
    cargos = [folder / "Cargo.toml" for folder in (folders[: folders.index(root) + 1] if root in folders else [])]

    return next((cargo for cargo in cargos if cargo.is_file() and f"[{table}" in cargo.read_text()), None)


def project_flags(cargo: pathlib.Path, root: pathlib.Path) -> list[str]:
    lints = tomllib.loads(cargo.read_text()).get("lints", {})
    workspace = manifest(cargo, root, "workspace") if lints.get("workspace") else None
    lints = tomllib.loads(workspace.read_text()).get("workspace", {}).get("lints", {}) if workspace else lints
    named = [
        (setting if isinstance(setting, dict) else {"level": setting}, f"{tool}::{name}".removeprefix("rust::"))
        for tool, table in lints.items()
        if isinstance(table, dict)
        for name, setting in table.items()
    ]
    flags = {"allow": "-A", "expect": "-A", "warn": "-W", "deny": "-D", "forbid": "-F"}

    return [
        f"{flags[level['level']]}{name}" for level, name in sorted(named, key=lambda pair: pair[0].get("priority", 0))
    ]


def layer_flags(cargo: pathlib.Path, layer: dict) -> list[str]:
    folder = cargo.parent
    has_only_a_library = (folder / "src/lib.rs").is_file() and not (folder / "src/main.rs").is_file()
    has_bins = (folder / "src/bin").is_dir() or "bin" in tomllib.loads(cargo.read_text())
    library = layer["library"] if has_only_a_library and not has_bins else []
    levels = [("-W", layer["warn"] + library), ("-D", layer["deny"]), ("-A", layer["allow"])]

    return [f"{flag}{name}" for flag, names in levels for name in names]


def clippy_config(cargo: pathlib.Path, root: pathlib.Path, layer: dict) -> pathlib.Path:
    digest_length = 16
    cache = pathlib.Path(os.environ.get("XDG_CACHE_HOME", pathlib.Path.home() / ".cache"))
    folder = cache / "ai-context" / "lint" / hashlib.sha256(str(cargo).encode()).hexdigest()[:digest_length]
    folder.mkdir(parents=True, exist_ok=True)
    places = [cargo.parent, *cargo.parent.parents][: len(cargo.parent.relative_to(root).parts) + 1]
    own = [place / name for place in places for name in ("clippy.toml", ".clippy.toml") if (place / name).is_file()]
    text = own[0].read_text() if own else ""
    keys = tomllib.loads(text)
    added = "".join(f"{key} = {json.dumps(value)}\n" for key, value in layer["config"].items() if key not in keys)
    generated, wanted = folder / "clippy.toml", f"{added}\n{text}"

    if not generated.is_file() or generated.read_text() != wanted:
        generated.write_text(wanted)

    return folder


def targets(cargo: pathlib.Path, root: pathlib.Path) -> list[str]:
    package = tomllib.loads(cargo.read_text())
    has_library = (cargo.parent / "src/lib.rs").is_file() or "lib" in package
    lock = (manifest(cargo, root, "workspace") or cargo).parent / "Cargo.lock"
    is_lock_tracked = bool(try_git(str(root), "ls-files", "--", str(lock)))
    locked = ["--locked"] * is_lock_tracked

    return [
        "--package",
        package["package"]["name"],
        *locked,
        *["--lib"] * has_library,
        "--bins",
        "--tests",
        "--examples",
    ]


def is_generated(path: pathlib.Path) -> bool:
    parts = path.parts

    return "out" in parts and "build" in parts[: parts.index("out")]


def crates_of(root: pathlib.Path, files: list[str]) -> list[pathlib.Path]:
    virtual = [root / path for path in files if path.endswith("Cargo.toml") and (root / path).is_file()]
    virtual = [cargo for cargo in virtual if "[package" not in cargo.read_text()]

    return list(dict.fromkeys(filter(None, [*(manifest(root / path, root, "package") for path in files), *virtual])))


def is_reported(code: str, path: pathlib.Path, crate: pathlib.Path) -> bool:
    helpers = crate / "tests"
    parts = path.relative_to(helpers).parts if path.is_relative_to(helpers) else ()
    is_shared_helper = code == "dead_code" and len(parts) > 1 and not (helpers / parts[0] / "main.rs").is_file()

    return (code != "unreachable_pub" or path.is_relative_to(crate / "src")) and not is_shared_helper


def is_broken_elsewhere(
    cargo: pathlib.Path, root: pathlib.Path, paths: list[str | None], edited: set[str], files: list[str]
) -> bool:
    workspace = (manifest(cargo, root, "workspace") or cargo).parent
    is_shared = any(path.endswith((".rs", "Cargo.toml")) and (root / path).is_relative_to(workspace) for path in edited)

    return all(is_edited_elsewhere(path, edited, is_shared=is_shared and path not in files) for path in paths)


def is_edited_elsewhere(path: str | None, edited: set[str], *, is_shared: bool) -> bool:
    if path and is_generated(pathlib.Path(path)):
        return any(pathlib.Path(each).name == "build.rs" for each in edited)

    return path in edited or (bool(path) and (path.startswith("/") or is_shared))


def outside_commit(root: pathlib.Path, files: list[str]) -> tuple[set[str], bool]:
    staged, unstaged, untracked = (
        set(try_git(str(root), *how).splitlines())
        for how in (
            ["diff", "--name-only", "--cached"],
            ["diff", "--name-only"],
            ["ls-files", "--others", "--exclude-standard"],
        )
    )
    is_build_changed = any(pathlib.Path(path).name in ("build.rs", "Cargo.toml") for path in staged | set(files))

    return (unstaged | untracked) - set(files), is_build_changed
