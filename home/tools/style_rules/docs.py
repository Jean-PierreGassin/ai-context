import pathlib
import re
import tomllib
from functools import cache

from style_rules.source import SourceFile


@cache
def parsed(text: str) -> dict:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}


def toml_at(path: pathlib.Path) -> dict:
    try:
        return parsed(path.read_text())
    except (OSError, UnicodeDecodeError):
        return {}


def manifest_above(root: pathlib.Path, folder: pathlib.Path, name: str, key: str = "") -> pathlib.Path | None:
    while folder.is_relative_to(root):
        if (folder / name).is_file() and (not key or key in toml_at(folder / name)):
            return folder / name

        folder = folder.parent

    return None


def is_published_crate(manifest: pathlib.Path, root: pathlib.Path) -> bool:
    publish = toml_at(manifest).get("package", {}).get("publish", True)

    if isinstance(publish, dict):
        workspace = manifest_above(root, manifest.parent, "Cargo.toml", "workspace")
        shared = toml_at(workspace) if workspace else {}
        publish = shared.get("workspace", {}).get("package", {}).get("publish", True)

    return publish is True or (isinstance(publish, list) and bool(publish))


def is_rust_library_doc(file: SourceFile, first: int, comment: str) -> bool:
    root = pathlib.Path(file.repo)
    code, offset = file.lexed.code, sum(len(line) + 1 for line in file.lines[: first - 1])
    unbracketed, before = code, ""

    while unbracketed != before:
        before, unbracketed = unbracketed, re.sub(r"\[[^\[\]]*\]", lambda found: " " * len(found[0]), unbracketed)

    signatures = [
        code[max(unbracketed.rfind(mark, 0, block.opening) for mark in ";{}") + 1 : block.opening]
        for block in file.blocks
        if block.opening < offset < block.closing
    ]
    is_in_body = any(re.search(r"\bfn\s+\w", signature) for signature in signatures)
    is_doc = re.match(r"///(?!/)|//!|/\*\*(?![*/])|/\*!", comment) and not is_in_body
    manifest = manifest_above(root, (root / file.path).parent, "Cargo.toml", "package") if is_doc else None

    if not manifest:
        return False

    inside = pathlib.Path(file.repo, file.path).relative_to(manifest.parent).as_posix()
    is_library_source = inside.startswith("src/") and not re.match(r"src/(?:main\.rs|bin/)", inside)
    has_library = "lib" in toml_at(manifest) or (manifest.parent / "src/lib.rs").is_file()

    return is_library_source and has_library and is_published_crate(manifest, root)


def is_go_library_doc(file: SourceFile, first: int) -> bool:
    root = pathlib.Path(file.repo)
    manifest = manifest_above(root, (root / file.path).parent, "go.mod")
    module = re.search(r"^module\s+(\S+)", manifest.read_text(), re.MULTILINE) if manifest else None
    is_fetchable = bool(module) and "." in module[1].split("/")[0]
    folders = pathlib.PurePosixPath(file.path).parts[:-1]
    is_public = not {"internal", "cmd"} & set(folders) and not file.path.endswith("_test.go")
    is_main = re.search(r"^package\s+main\b", file.lexed.code, re.MULTILINE)
    following = next((line for line in file.lines[first:] if not line.startswith("//")), "")

    return (
        is_fetchable and is_public and not is_main and bool(re.match(r"(?:func|type|var|const|package)\b", following))
    )


def is_published_doc(file: SourceFile, first: int, comment: str) -> bool:
    if file.path.endswith(".rs"):
        return is_rust_library_doc(file, first, comment)

    is_top_level = file.lines[first - 1].startswith("//")

    return file.path.endswith(".go") and is_top_level and is_go_library_doc(file, first)
