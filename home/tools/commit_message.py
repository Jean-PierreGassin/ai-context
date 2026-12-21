import pathlib
import re
import sys

import policy
from changes import try_git

KEY = r"[A-Z][A-Z0-9]+-\d+"
SKIPPED = re.compile(r"^(Merge |Revert |fixup! |squash! |amend! )")


def has_own_format(root: str) -> bool:
    base = pathlib.Path(root)
    hooks = try_git(root, "rev-parse", "--git-path", "hooks/commit-msg")
    hooks_path = try_git(root, "config", "core.hooksPath")
    hooks_files = [base / hooks, *([base / hooks_path / "commit-msg"] if hooks_path else [])]
    own = ("commitlint.config.*", ".commitlintrc*", ".czrc", ".cz.toml", ".husky/commit-msg", ".githooks/commit-msg")
    package = base / "package.json"
    lefthook = [path for path in base.glob("*lefthook.y*ml") if "commit-msg" in path.read_text(errors="ignore")]

    return (
        any(path for name in own for path in base.glob(name))
        or any(path.is_file() for path in hooks_files)
        or (package.is_file() and "commitlint" in package.read_text(errors="ignore"))
        or bool(lefthook)
    )


def ticket_key(root: str, message: str) -> str:
    subjects = try_git(root, "log", "-500", "--format=%s").splitlines()
    starts = [re.match(r"(?:\w+(?:\([^)]*\))?!?:\s*)?\[?([A-Z][A-Z0-9]+)-\d+", subject) for subject in subjects]
    projects = {found[1] for found in starts if found}
    subject = next((line for line in message.splitlines() if not line.startswith("#")), "")
    branch = try_git(root, "branch", "--show-current")
    keys = [*re.findall(r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9]+-\d+)", branch), *re.findall(rf"\b{KEY}\b", subject)]

    plain = [*re.findall(rf"\b{KEY}\b", branch), *re.findall(rf"^(?:\w+(?:\([^)]*\))?!?:\s*)?\[?({KEY})\b", subject)]

    if not projects:
        return next(iter(plain), "")

    return next((key.upper() for key in keys if key.upper().split("-")[0] in projects), "")


def problems(message: str, key: str) -> list[str]:
    lines = [line.rstrip() for line in message.split("# ------------------------ >8")[0].splitlines()]
    lines = [line for line in lines if not line.startswith("#")]

    while lines and not lines[-1]:
        lines.pop()

    if not lines or SKIPPED.match(lines[0]):
        return []

    subject, body = lines[0], lines[2:]
    trailers = next(
        (index for index in range(len(body)) if all(re.match(r"^[\w-]+: \S", line) for line in body[index:])), None
    )
    body = body[:trailers] if trailers is not None and (trailers == 0 or not body[trailers - 1]) else body
    found = []

    if re.match(r"^\w+(\([^)]*\))?!?: ", subject):
        found.append(f"the subject starts with a type prefix such as fix(scope): {subject}")

    if key and not subject.startswith(f"{key} - "):
        found.append(f"the subject does not start with '{key} - ': {subject}")

    if subject.endswith("."):
        found.append("the subject ends with a full stop")

    if len(lines) > 1 and lines[1]:
        found.append("the second line is not blank")

    for number, line in enumerate(body):
        if line and not line.startswith(("- ", "  ")):
            found.append(f"body line {number + 1} is not a bullet: {line}")

        ends_bullet = number + 1 == len(body) or not body[number + 1].startswith("  ")

        if line.endswith(".") and ends_bullet and line.startswith(("- ", "  ")):
            found.append(f"body line {number + 1} ends with a full stop")

    return found


def check(root: str, path: str) -> int:
    chosen = policy.of(root)

    if "commit-message" in chosen.get("off", []) or has_own_format(root):
        return 0

    message = pathlib.Path(root, path).read_text()
    found = problems(message, ticket_key(root, message))
    is_observed = chosen["mode"] == "observe" or "commit-message" in chosen.get("observe", [])

    if found:
        prefix = "(observe) " if is_observed else ""
        lines = [f"{prefix}commit message: {problem}" for problem in found]
        print(
            "\n".join(
                [
                    *lines,
                    "Write it as: KEY - What the change accomplishes, a blank line, then one bullet per change without a full stop.",
                ]
            ),
            file=sys.stderr,
        )

    return 1 if found and not is_observed else 0
