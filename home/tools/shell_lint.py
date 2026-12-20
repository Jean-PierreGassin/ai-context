import json
import pathlib
import re
import shutil
import subprocess
import sys
import tomllib

from changes import rewritten_lines, root_of
from report import report


def folders_up(root: pathlib.Path, path: str) -> list[pathlib.Path]:
    folder = (root / path).parent

    return [folder, *folder.parents][: len(folder.relative_to(root).parts) + 1]


def has_own_shellcheckrc(root: pathlib.Path, path: str) -> bool:
    return any(
        (folder / name).is_file() for folder in folders_up(root, path) for name in (".shellcheckrc", "shellcheckrc")
    )


def brace_groups(tokens: list[str]) -> dict[int, str]:
    roles, open_groups = {}, []

    for at, token in enumerate(tokens):
        if token == "{":
            open_groups.append([at])
        elif token == "," and open_groups:
            open_groups[-1].append(at)
        elif token == "}" and open_groups:
            group = open_groups.pop()
            span = re.fullmatch(r"(-?\d+)\.\.(-?\d+)", "".join(tokens[group[0] + 1 : at]))
            low, high = sorted(map(int, span.groups())) if span else (1, 0)
            numbers = "|".join(map(str, range(low, high + 1)))
            roles |= {group[0]: "(?:", at: ")"} | dict.fromkeys(group[1:], "|") if len(group) > 1 else {}
            roles |= dict.fromkeys(range(group[0], at + 1), "") | {group[0]: f"(?:{numbers})"} if numbers else {}

    return roles


def section_matches(glob: str, relative: str) -> bool:
    tokens = re.findall(r"\*\*/|\*\*|\[[^]/]+\]|.", glob.removeprefix("/"))
    roles = brace_groups(tokens)
    wildcards = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    pattern = "".join(
        roles[at]
        if at in roles
        else wildcards.get(token)
        or (token.replace("[!", "[^", 1) if len(token) > 2 and token.startswith("[") else re.escape(token))
        for at, token in enumerate(tokens)
    )

    try:
        return re.fullmatch(pattern if "/" in glob else f"(?:.*/)?{pattern}", relative) is not None
    except re.error:
        return False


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

    return report(root, found)


def shfmt(root: pathlib.Path, files: list[str]) -> int:
    found = []

    for path in [path for path in files if has_shfmt_settings(root, path)]:
        before = (root / path).read_text(errors="replace")
        done = subprocess.run(
            ["shfmt", "--apply-ignore", f"--filename={path}"],
            input=before,
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

        if done.returncode:
            print(done.stderr.strip(), file=sys.stderr)
            return done.returncode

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

    if not shutil.which(tool):
        print(f"shell_lint: {tool} skipped, it is not installed here yet", file=sys.stderr)
        return 0

    layer = tomllib.loads(pathlib.Path(__file__).with_name("lint.toml").read_text())["shellcheck"]

    return shellcheck(root, files, layer) if tool == "shellcheck" else shfmt(root, files)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
