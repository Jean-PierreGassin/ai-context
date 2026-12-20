import fnmatch
import pathlib
import shlex
from concurrent.futures import ThreadPoolExecutor

import policy
import roundtrip
import style
from changes import repository, setting, try_git
from commit_line import TIMED_OUT, run
from report import changed
from shell_lint import is_shell_script

HERE = pathlib.Path(__file__).resolve().parent
TOOLS = f"python3 -B {shlex.quote(str(HERE))}"
BUILT_IN = [
    *(f"lint * *.php {TOOLS}/php_lint.py {tool} $FILES" for tool in ("pint", "rector", "phpstan", "phpstan-strict")),
    f"lint * *.py {TOOLS}/lint.py ruff $FILES",
    f"lint * *.go {TOOLS}/go_lint.py gofmt $FILES",
    f"lint * *.go {TOOLS}/go_lint.py lint $FILES",
    f"lint * *.tf,*.tfvars {TOOLS}/tf_lint.py fmt $FILES",
    f"lint * *.tf,*.tfvars {TOOLS}/tf_lint.py tflint $FILES",
    f"lint * * {TOOLS}/shell_lint.py shfmt $FILES",
    f"lint * * {TOOLS}/shell_lint.py shellcheck $FILES",
    f"lint * *.rs,*Cargo.toml {TOOLS}/rust_lint.py clippy $FILES",
    f"lint * *.ts,*.tsx,*.js,*.jsx,*.mjs,*.cjs,*.vue {TOOLS}/eslint_lint.py $FILES",
]
SLOW = {"phpstan", "phpstan-strict", "rector", "golangci-lint", "clippy"}
INTRO = (
    "Fix each that this commit caused, and leave findings that were already there."
    " A rule that is wrong is the user's to change in ai-context."
)


def lines(phase: str) -> list[str]:
    retired = {line.replace(TOOLS, "python3 ~/.agents/tools") for line in BUILT_IN}
    retired |= {"format * *.php python3 ~/.agents/tools/php_lint.py pint $FILES"}
    own = [line for line in setting("commit") if line not in retired | set(BUILT_IN)]

    return [line for line in (BUILT_IN if phase == "lint" else []) + own if line.split(maxsplit=1)[0] == phase]


def planned(phase: str, root: str, files: list[str]) -> list[tuple[str, list[str]]]:
    name, matches, off = repository(root), [], policy.of(root)["off"]

    for line in lines(phase):
        _, repository_glob, path_glob, command = line.split(maxsplit=3)
        paths = [path for path in files if any(fnmatch.fnmatch(path, glob) for glob in path_glob.split(","))]
        paths = [path for path in paths if "shell_lint.py" not in command or is_shell_script(pathlib.Path(root), path)]

        if paths and fnmatch.fnmatch(name, repository_glob.lower()) and policy.name_of(command) not in off:
            matches.append((command, paths))

    return matches


def hook_is_on(root: str, event: str = "pre-commit") -> bool:
    return {"pre-commit": "ai-context", "pre-push": "ai-context-push"}[event] in try_git(
        root, "hook", "list", event
    ).splitlines()


def in_tier(command: str, tier: str) -> bool:
    return tier == "all" or (policy.name_of(command) in SLOW) == (tier == "slow")


def run_lint(root: str, files: list[str], deadline: float, environment: dict, tier: str) -> list[tuple[str, str]]:
    with ThreadPoolExecutor() as pool:
        plan = [(command, paths) for command, paths in planned("lint", root, files) if in_tier(command, tier)]
        skips: list[str] = []
        found = list(pool.map(lambda each: run(each[0], root, each[1], deadline, environment, skips), plan))

    return [
        ("timed out" if TIMED_OUT in text else policy.name_of(command), text)
        for (command, _), text in zip(plan, found, strict=True)
        if text
    ] + [("skipped", text) for text in dict.fromkeys(skips)]


def findings(root: str, files: list[str], start: str, deadline: float, tier: str = "all") -> list[tuple[str, str]]:
    found = run_lint(root, files, deadline, {"AI_CONTEXT_BASE": start}, tier)

    if tier == "slow":
        return settle(root, found)

    lines = changed(root, start)
    rules = style.open_findings(root, {path: lines[path] for path in files if path in lines}, start)

    found += [("house-rules", text) for text in rules if "house-rules" not in policy.of(root)["off"]]

    return settle(root, found + roundtrip.verdicts(root, planned("format", root, files), lines))


def settle(root: str, found: list[tuple[str, str]]) -> list[tuple[str, str]]:
    active, settled = policy.contradicted(root), []

    for name, text in found:
        lines = text.splitlines()
        hits = {line: label for line in lines for mine, label in active if mine in line}
        rest = [line for line in lines if line not in hits]
        settled += [(name, "\n".join(rest))] if len(rest) > (1 if hits and name != "house-rules" else 0) else []
        settled += [
            ("contradicted", f"{line} (the project's {label} contradicts it, so the project's wins)")
            for line, label in hits.items()
        ]

    return settled


def blocking(root: str, found: list[tuple[str, str]]) -> list[str]:
    rules = policy.of(root)

    never = {"round-trip", "contradicted", "timed out", "skipped", *rules["observe"]}

    return [text for name, text in found if rules["mode"] == "enforce" and name not in never]


def explain(root: str, files: list[str]) -> list[str]:
    rules = policy.of(root)
    found = [
        f"{root} ({repository(root)}): {rules['mode']}"
        + "".join(f", {key}: {', '.join(rules[key])}" for key in ("observe", "off") if rules[key])
    ]
    found.append(f"commit hook: {'on' if hook_is_on(root) else 'off, so only agent commits are checked'}")
    found.append(f"push hook: {'on' if hook_is_on(root, 'pre-push') else 'off, so slow checks run only at turn end'}")

    for command, paths in planned("lint", root, files):
        most = 5
        shown = ", ".join(paths[:most]) + (f" and {len(paths) - most} more" if len(paths) > most else "")
        when = "push and turn end" if policy.name_of(command) in SLOW else "edit, commit and turn end"
        found.append(f"{policy.name_of(command)} ({when}): {shown}")

    formatted = [path for path in files if planned("format", root, [path])]
    found += [
        f"your formatter: {path} ({'the project owns layout, so check only' if policy.project_formats(root, path) else 'yours applies'})"
        for path in formatted
    ]

    found += [
        f"contradicted: your {mine} gives way to the project's {label}" for mine, label in policy.contradicted(root)
    ]

    return [*found, "house-rules (style.py): every changed source file, on added lines"]
