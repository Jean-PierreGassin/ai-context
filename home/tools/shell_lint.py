import json
import pathlib
import re
import shutil
import subprocess
import sys
import tomllib

from changes import rewritten_lines, root_of
from editorconfig import section_matches
from report import report


def folders_up(root: pathlib.Path, path: str) -> list[pathlib.Path]:
    folder = (root / path).parent

    return [folder, *folder.parents][: len(folder.relative_to(root).parts) + 1]


def first_line(file: pathlib.Path) -> str:
    shebang_bytes = 200

    try:
        with file.open("rb") as handle:
            return handle.readline(shebang_bytes).decode(errors="replace")
    except OSError:
        return ""


def is_shell_script(root: pathlib.Path, path: str) -> bool:
    file = root / path
    is_named = file.suffix in (".sh", ".bash", ".bats")

    return is_named or not file.suffix and bool(re.match(r"#!\s*\S*/(?:env\s+)?(?:ba|da|k)?sh\b", first_line(file)))


def has_own_shellcheckrc(root: pathlib.Path, path: str) -> bool:
    return any(
        (folder / name).is_file() for folder in folders_up(root, path) for name in (".shellcheckrc", "shellcheckrc")
    )


def has_shfmt_settings(root: pathlib.Path, path: str) -> bool:
    keys = (
        r"^\s*(?:language_dialect|shell_variant|simplify|binary_next_line|case_indent|switch_case_indent"
        r"|space_redirects|keep_padding|function_next_line|block_next_line|minify)\s*="
    )

    for folder in folders_up(root, path):
        config = folder / ".editorconfig"
        text = config.read_text(errors="replace") if config.is_file() else ""
        sections = re.split(r"^\s*\[(.+)\]\s*$", text, flags=re.MULTILINE)
        relative = (root / path).relative_to(folder).as_posix()
        pairs = zip(sections[1::2], sections[2::2], strict=True)

        if any(section_matches(glob, relative) and re.search(keys, body, re.MULTILINE) for glob, body in pairs):
            return True

        if re.search(r"^\s*root\s*=\s*true\s*$", sections[0], re.MULTILINE | re.IGNORECASE):
            return False

    return False


def shellcheck(root: pathlib.Path, files: list[str], layer: dict) -> int:
    found = []

    for path in files:
        enable = [] if has_own_shellcheckrc(root, path) else [f"--enable={','.join(layer['enable'])}"]
        done = subprocess.run(
            ["shellcheck", "--format=json1", "--external-sources", "--exclude=SC1091", *enable, path],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

        if done.returncode not in (0, 1):
            print(done.stderr.strip(), file=sys.stderr)
            return done.returncode

        comments = json.loads(done.stdout or "{}").get("comments", [])
        found += [(path, each["line"], each["line"], f"SC{each['code']} {each['message']}") for each in comments]

        if enable and re.match(r"#!\s*/(?:usr/)?bin/bash\b", first_line(root / path)):
            found.append((path, 1, 1, "start the script with #!/usr/bin/env bash"))

    return report(root, found)


def shfmt(root: pathlib.Path, files: list[str]) -> int:
    found = []

    for path in files:
        before = (root / path).read_text(errors="replace")
        done = subprocess.run(
            ["shfmt", "--apply-ignore", f"--filename={path}"],
            input=before,
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

        unparsed = re.search(r":(\d+):\d+: (.*)", done.stderr)

        if done.returncode and not unparsed:
            print(done.stderr.strip(), file=sys.stderr)
            return done.returncode

        if unparsed:
            found.append((path, int(unparsed[1]), int(unparsed[1]), f"shfmt cannot parse this line: {unparsed[2]}"))
            continue

        found += [
            (path, n, n, "shfmt would reformat this line") for n in rewritten_lines(before, done.stdout) if done.stdout
        ]

    return report(root, found)


def main(arguments: list[str]) -> int:
    tool, *given = arguments or [""]
    root = pathlib.Path(root_of("."))
    files = [str((pathlib.Path(path).parent.resolve() / pathlib.Path(path).name).relative_to(root)) for path in given]

    if tool not in ("shellcheck", "shfmt") or not files:
        raise SystemExit("usage: shell_lint.py shellcheck|shfmt <files>")

    scripts = [path for path in files if not (root / path).is_symlink() and (root / path).is_file()]
    scripts = [path for path in scripts if is_shell_script(root, path)]
    scripts = [path for path in scripts if tool == "shellcheck" or has_shfmt_settings(root, path)]

    if not scripts:
        return 0

    if not shutil.which(tool):
        raise SystemExit(
            f"shell_lint: {tool} is not installed here; the orb setup installs it, or run apt-get install {tool}"
        )

    layer = tomllib.loads(pathlib.Path(__file__).with_name("lint.toml").read_text())["shellcheck"]

    return shellcheck(root, scripts, layer) if tool == "shellcheck" else shfmt(root, scripts)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
