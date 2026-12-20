import fnmatch
import pathlib
import shlex
from concurrent.futures import ThreadPoolExecutor

from changes import repository, setting, try_git
from commit_line import run
from shell_lint import is_shell_script

HERE = pathlib.Path(__file__).resolve().parent
TOOLS = f"python3 -B {shlex.quote(str(HERE))}"
BUILT_IN = [
    *(f"lint * *.php {TOOLS}/php_lint.py {tool} $FILES" for tool in ("pint", "rector", "phpstan")),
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
    name, matches = repository(root), []

    for line in lines(phase):
        _, repository_glob, path_glob, command = line.split(maxsplit=3)
        paths = [path for path in files if any(fnmatch.fnmatch(path, glob) for glob in path_glob.split(","))]
        paths = [path for path in paths if "shell_lint.py" not in command or is_shell_script(pathlib.Path(root), path)]

        if paths and fnmatch.fnmatch(name, repository_glob.lower()):
            matches.append((command, paths))

    return matches


def enforces(root: str) -> bool:
    return any(
        fnmatch.fnmatch(repository(root), glob.lower())
        for glob in setting("enforce") or ("jean-pierregassin/*", "tixelrocks/*")
    )


def hook_is_on(root: str) -> bool:
    return "ai-context" in try_git(root, "hook", "list", "pre-commit").splitlines()


def run_lint(root: str, files: list[str], deadline: float, environment: dict | None = None) -> list[str]:
    with ThreadPoolExecutor() as pool:
        plan = planned("lint", root, files)
        found = pool.map(lambda each: run(each[0], root, each[1], deadline, environment), plan)

    return [finding for finding in found if finding]


def tool_of(command: str) -> str:
    words = command.split()
    script = next((word for word in words if word.endswith(".py")), words[0])
    name = pathlib.Path(script).stem

    return " ".join([name, *words[words.index(script) + 1 : words.index(script) + 2]]).replace(" $FILES", "")


def explain(root: str, files: list[str]) -> list[str]:
    found = [f"{root} ({repository(root)}): {'enforce' if enforces(root) else 'observe, nothing blocks'}"]
    found.append(f"commit hook: {'on' if hook_is_on(root) else 'off, so only agent commits are checked'}")

    for command, paths in planned("lint", root, files):
        most = 5
        shown = ", ".join(paths[:most]) + (f" and {len(paths) - most} more" if len(paths) > most else "")
        found.append(f"{tool_of(command)}: {shown}")

    return [*found, "house rules (style.py): every changed source file, on added lines"]
