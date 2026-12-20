import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

oldest = (3, 12)

if sys.version_info < oldest:
    raise SystemExit(f"ai-context needs Python 3.12 or newer. `python3` is {sys.version.split()[0]} here.")

from home.codex import top_level_keys as codex  # noqa: E402, RUF100
from home.tools.changes import agents  # noqa: E402, RUF100

SOURCE = Path(__file__).resolve().parent / "home"
MANIFEST, SNAPSHOTS = (f".local/state/ai-context/{name}" for name in ("manifest.json", "minimal-snapshots"))
SETTINGS, HOOKS = ".claude/settings.json", ".codex/hooks.json"


def read_file(path):
    return (path.read_bytes(), path.stat().st_mode & 0o777) if path.exists() else None


def read_targets(home, paths):
    for path in [*paths, f"{SNAPSHOTS}/new"]:
        for target in (home / path, *(home / folder for folder in Path(path).parents[:-1])):
            if target.is_symlink() or (target.exists() and target.is_dir() == (target == home / path)):
                raise SystemExit(f"{target} is a symlink or not the expected type. Nothing was changed.")
    return {path: read_file(home / path) for path in paths}


def write_files(root, files):
    for path, content in files.items():
        if content is None:
            (root / path).unlink(missing_ok=True)
            continue
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.ai-context")
        temporary.write_bytes(content[0])
        temporary.chmod(content[1])
        temporary.replace(target)

    for folder in [root / folder for path in files for folder in Path(path).parents[:-1]]:
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()


def read_document(path):
    try:
        return codex.read(path) if path.suffix == ".toml" else json.loads(path.read_bytes())
    except ValueError as error:
        raise SystemExit(f"{path} is not valid JSON or text: {error}. Nothing was changed.") from error


def source_files():
    roots = [(Path(target), SOURCE / source) for tool in agents().values() for target, source in tool["files"].items()]
    walked = [(target, root, path) for target, root in roots for path in (root, *sorted(root.rglob("*")))]
    kept = [(target, root, path) for target, root, path in walked if "__pycache__" not in path.parts and path.is_file()]
    return {str(target / path.relative_to(root)): read_file(path) for target, root, path in kept}


def merge(current, ours):
    if isinstance(current, dict) and isinstance(ours, dict):
        return current | {key: merge(current[key], ours[key]) if key in current else ours[key] for key in ours}
    is_list = isinstance(current, list) and isinstance(ours, list)
    return current + [item for item in ours if item not in current] if is_list else ours


def unmerge(current, ours, before):
    for key in ours.keys() & current.keys():
        old, value, earlier = current[key], ours[key], before.get(key, type(ours[key])())

        if (types := {type(old), type(value), type(earlier)}) == {dict}:
            unmerge(old, value, earlier)
        elif types == {list}:
            old[:] = [item for item in old if item not in value or item in earlier]
        elif old == value:
            current[key] = earlier
        current.pop(key) if key not in before and old in ({}, [], value) else None


def undo_old_installer(home, documents):
    if not (record := next(home.glob(".local/state/ai-context/global/*/ownership.json"), None)):
        return {"files": [], "ours": {}, "before": {}}
    owned = read_document(record)
    documents.get(SETTINGS, {}).get("autoMode", {}).pop("allow", None)

    for hooks in [documents.get(path, {}).get("hooks", {}) for path in (SETTINGS, HOOKS)]:
        for event, groups in [*hooks.items()]:
            for group in groups:
                group["hooks"] = [hook for hook in group["hooks"] if ".agents/hooks/" not in hook.get("command", "")]
            unmerge(hooks, {event: [group for group in groups if not group["hooks"]]}, {})
    files = {*owned["owned_skill_paths"], *owned["installed_file_hashes"], str(record.relative_to(home))}
    ours = {SETTINGS: {"permissions": owned.get("owned_permissions", {})}}
    return {"files": sorted(files - {".claude/statusline.sh"}), "ours": ours, "before": {}}


def update(home, files):
    merged = [path for agent in agents().values() for path in agent.get("settings", [])]
    documents = {path: read_document(home / path) for path in (*merged, MANIFEST) if (home / path).exists()}
    previous = documents.pop(MANIFEST, None) or undo_old_installer(home, documents)
    unmerge(documents, previous["ours"], previous["before"])
    ours = {path: read_document(SOURCE / path[1:]) for path in merged if files}
    replaced = {path: {key: old[key] for key in ours[path] if key in old} for path, old in documents.items() if ours}
    before = read_targets(home, [*merged, MANIFEST, *previous["files"], *files])
    found = {path: before[path][0].decode() for path in files if before[path] and path not in previous["files"]}
    theirs = previous.get("theirs", {}) | found
    kept = {path: text for path, text in theirs.items() if path in files}
    manifest = {MANIFEST: {"files": [*files], "ours": ours, "before": replaced, "theirs": kept}} if files else {}
    after = dict.fromkeys(before) | {path: (text.encode(), 0o644) for path, text in theirs.items()} | files

    for path, document in (merge(documents, ours) | manifest).items():
        text = codex.write(home / path, document) if path.endswith(".toml") else json.dumps(document, indent=2) + "\n"
        after[path] = (text.encode(), before[path][1] if before[path] else 0o600)

    if not (changes := {path: content for path, content in after.items() if content != before[path]}):
        return print("Nothing to change.")
    saved = home / SNAPSHOTS / datetime.datetime.now(datetime.UTC).strftime("%Y%m%d-%H%M%S-%f")
    saved.mkdir(mode=0o700, parents=True)
    write_files(saved / "files", before)
    (saved / "paths.json").write_text(json.dumps([*before]))
    kept = 10

    for old in sorted(saved.parent.iterdir())[:-kept]:
        shutil.rmtree(old)
    write_files(home, changes)
    return print(f"Added, changed or removed {len(changes)} files.")


def rollback(home):
    if not (indexes := sorted((home / SNAPSHOTS).glob("*/paths.json"))):
        raise SystemExit("No snapshot to restore.")
    saved = indexes[-1].parent
    paths = read_targets(home, read_document(indexes[-1]))
    write_files(home, {path: read_file(saved / "files" / path) for path in paths})
    shutil.rmtree(saved)
    write_files(home, {f"{SNAPSHOTS}/{saved.name}": None})
    print(f"Restored the files from before {saved.name}.")


def main(arguments=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("install", "uninstall", "rollback"))
    parser.add_argument("--home", type=Path, default=Path.home())
    options = parser.parse_args(arguments)
    home = options.home.resolve()

    if options.command == "rollback":
        return rollback(home)
    setup(home, "hook", "uninstall") if options.command == "uninstall" else None
    update(home, source_files() if options.command == "install" else {})
    return setup(home, "setup") if options.command == "install" else None


def setup(home, *command):
    if (eng := home / ".agents/tools/eng.py").is_file():
        subprocess.run([sys.executable, "-B", str(eng), *command], env=os.environ | {"HOME": str(home)}, check=False)


if __name__ == "__main__":
    main()
