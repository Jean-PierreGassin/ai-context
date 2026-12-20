import fnmatch
import pathlib
import re
import sys
import tomllib

from changes import SETTINGS, repository
from formatters import PRETTIER, staged_commands


def of(root: str) -> dict:
    path = SETTINGS / "policy.toml"
    name = repository(root)
    chosen = {
        "mode": "enforce"
        if any(fnmatch.fnmatch(name, glob) for glob in ("jean-pierregassin/*", "tixelrocks/*"))
        else "observe"
    }
    chosen |= {"off": ["phpstan-strict"], "observe": []}

    try:
        repos = tomllib.loads(path.read_text()).get("repos", {}) if path.is_file() else {}
    except (OSError, ValueError) as error:
        print(f"policy.toml is unreadable, so the defaults apply: {error}", file=sys.stderr)
        repos = {}

    for glob, section in repos.items():
        if fnmatch.fnmatch(name, glob.lower()):
            chosen |= section

    return chosen


def contradicted(root: str) -> list[tuple[str, str]]:
    base = pathlib.Path(root)
    names = (
        "eslint.config.*",
        ".eslintrc*",
        "rector.php",
        ".php-cs-fixer*.php",
        "pint.json",
        "*ruff.toml",
        "pyproject.toml",
    )
    configs = [path for name in names for glob in (name, f"*/{name}") for path in base.glob(glob) if path.is_file()]
    text = "\n".join(path.read_text(errors="replace") for path in configs)
    quote = "[\"']?"
    pairs = [
        ("ternary (use if, match or a guard)", "SimplifyIfElseToTernaryRector", "rector SimplifyIfElseToTernaryRector"),
        (
            "ternary on a null check (use ?? or ?->)",
            "SimplifyIfElseToTernaryRector",
            "rector SimplifyIfElseToTernaryRector",
        ),
        ("curly Expected {", rf"{quote}curly{quote}\s*:\s*\[\s*{quote}\w+{quote}\s*,\s*{quote}multi", "curly: multi"),
        (
            "consistent-type-definitions",
            rf"consistent-type-definitions{quote}\s*:\s*\[[^]]*{quote}type{quote}",
            "type over interface",
        ),
    ]

    return [(mine, label) for mine, pattern, label in pairs if re.search(pattern, text)]


def name_of(command: str) -> str:
    words = command.split()
    script = next((word for word in words if word.endswith(".py")), "")

    if not script:
        return pathlib.Path(words[0]).name

    after = words[words.index(script) + 1 : words.index(script) + 2]
    stem = pathlib.Path(script).stem
    sub = after[0] if after and after[0] != "$FILES" else ""
    return (
        {("go_lint", "lint"): "golangci-lint", ("tf_lint", "fmt"): "terraform-fmt"}.get((stem, sub))
        or sub
        or stem.removesuffix("_lint")
    )


def project_formats(root: str, path: str) -> bool:
    base, suffix = pathlib.Path(root), pathlib.Path(path).suffix
    start = (base / path).parent
    folders = [start, *start.parents][: len(start.relative_to(base).parts) + 1]
    names = {
        ".php": ["pint.json", ".php-cs-fixer.php", ".php-cs-fixer.dist.php", ".php_cs", ".php_cs.dist"],
        ".py": ["ruff.toml", ".ruff.toml", ".style.yapf", ".black"],
        ".rs": ["rustfmt.toml", ".rustfmt.toml"],
        ".go": ["go.mod"],
        ".tf": [".terraform.lock.hcl"],
    }.get(suffix, [])
    names += PRETTIER if suffix in (".ts", ".tsx", ".js", ".jsx", ".vue", ".css", ".scss", ".json", ".md") else []

    if any((folder / name).is_file() for folder in folders for name in names):
        return True

    manifests = {".py": ("pyproject.toml", "[tool.ruff"), ".php": ("composer.json", "laravel/pint")}
    manifests |= dict.fromkeys((".ts", ".tsx", ".js", ".jsx", ".vue"), ("package.json", '"prettier"'))
    manifest, marker = manifests.get(suffix, ("", ""))

    is_staged = suffix in (".ts", ".tsx", ".js", ".jsx", ".vue") and re.search(
        r"\bprettier\b|\beslint\b.*--fix", " ".join(staged_commands(base, path) or [])
    )

    return bool(is_staged) or (
        bool(manifest)
        and any(
            (folder / manifest).is_file() and marker in (folder / manifest).read_text(errors="replace")
            for folder in folders
        )
    )
