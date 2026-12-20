import fnmatch
import json
import pathlib
import re

PRETTIER = [
    ".prettierrc",
    ".prettierrc.json",
    ".prettierrc.js",
    ".prettierrc.cjs",
    ".prettierrc.mjs",
    ".prettierrc.yaml",
]
PRETTIER += [".prettierrc.yml", ".prettierrc.toml", "prettier.config.js", "prettier.config.cjs", "prettier.config.mjs"]
SCRIPTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".css", ".scss", ".json", ".md")


def nearest(root: pathlib.Path, path: str, names: list[str]) -> pathlib.Path | None:
    start = (root / path).parent
    folders = [start, *start.parents][: len(start.relative_to(root).parts) + 1]

    return next((folder / name for folder in folders for name in names if (folder / name).exists()), None)


def expanded(glob: str) -> list[str]:
    braces = re.search(r"\{([^{}]*)\}", glob)

    if not braces:
        return [glob, glob.removeprefix("**/")]

    return [each for part in braces[1].split(",") for each in expanded(glob.replace(braces[0], part, 1))]


def staged_commands(root: pathlib.Path, path: str) -> list[str] | None:
    manifest = nearest(root, path, ["package.json"])
    folder = manifest.parent if manifest else root
    rc = folder / ".lintstagedrc.json" if (folder / ".lintstagedrc.json").is_file() else folder / ".lintstagedrc"

    try:
        listed = json.loads(rc.read_text()) if rc.is_file() else json.loads(manifest.read_text()).get("lint-staged")
    except (OSError, ValueError, AttributeError):
        return None

    relative = str((root / path).relative_to(folder))
    rows = listed.items() if isinstance(listed, dict) else []

    return (
        [
            command
            for glob, commands in rows
            if any(fnmatch.fnmatch(relative, each) for each in expanded(glob))
            for command in ([commands] if isinstance(commands, str) else commands)
        ]
        if isinstance(listed, dict)
        else None
    )


def project_formatter(root: str, path: str) -> str:
    base, suffix = pathlib.Path(root), pathlib.Path(path).suffix
    prettier = nearest(base, path, ["node_modules/.bin/prettier"]) if suffix in SCRIPTS else None
    choices = {
        ".php": [
            (nearest(base, path, ["pint.json"]), base / "vendor/bin/pint", ""),
            (
                nearest(base, path, [".php-cs-fixer.php", ".php-cs-fixer.dist.php"]),
                base / "vendor/bin/php-cs-fixer",
                " fix",
            ),
        ],
        ".py": [(nearest(base, path, ["ruff.toml", ".ruff.toml"]), base / ".venv/bin/ruff", " format")],
        ".go": [(base, pathlib.Path("gofmt"), " -w")],
    }.get(suffix, [])
    staged = staged_commands(base, path) if suffix in SCRIPTS else None
    eslint = nearest(base, path, ["node_modules/.bin/eslint"])
    choices += [(nearest(base, path, PRETTIER), prettier, " --write --log-level warn")] if prettier else []

    if staged is not None:
        uses = " ".join(staged)
        choices = [(base, prettier, " --write --log-level warn")] if prettier and "prettier" in uses else []
        choices += [(base, eslint, " --fix")] if eslint and re.search(r"\beslint\b.*--fix", uses) else []

    for config, program, arguments in choices:
        if config and (program.is_file() or program.name == "gofmt"):
            return f"{program}{arguments} $FILES"

    return ""
