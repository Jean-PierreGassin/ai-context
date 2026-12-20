import pathlib

from policy import PRETTIER

SCRIPTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".css", ".scss", ".json", ".md")


def nearest(root: pathlib.Path, path: str, names: list[str]) -> pathlib.Path | None:
    start = (root / path).parent
    folders = [start, *start.parents][: len(start.relative_to(root).parts) + 1]

    return next((folder / name for folder in folders for name in names if (folder / name).exists()), None)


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
    choices += [(nearest(base, path, PRETTIER), prettier, " --write --log-level warn")] if prettier else []

    for config, program, arguments in choices:
        if config and (program.is_file() or program.name == "gofmt"):
            return f"{program}{arguments} $FILES"

    return ""
