import fnmatch
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys

from changes import root_of

PHPSTAN_CONFIGS = ("phpstan-baselined.neon", "phpstan.neon", "phpstan.neon.dist", "phpstan.dist.neon")


def program(root: pathlib.Path, name: str) -> str:
    composer = [pathlib.Path.home() / folder / "vendor/bin" / name for folder in (".config/composer", ".composer")]
    places = [root / "vendor/bin" / name, *composer]

    return next((str(place) for place in places if place.is_file()), shutil.which(name) or "")


def layers(root: pathlib.Path, user: str, *project: str) -> list[pathlib.Path]:
    own = [root / name for name in project or [user] if (root / name).is_file()][:1]

    return [path for path in [pathlib.Path(__file__).with_name("php") / user] if path.is_file()] + own


def php_text(path: pathlib.Path) -> str:
    return "'" + str(path).replace("\\", "\\\\").replace("'", "\\'") + "'"


def layered(user: dict, project: dict) -> dict:
    nested = {key: layered(user[key], value) for key, value in project.items() if isinstance(user.get(key), dict)}

    return user | project | nested


def pint_config(root: pathlib.Path) -> dict:
    found = [json.loads(path.read_text()) for path in layers(root, "pint.json")]

    return layered(*found) if len(found) > 1 else next(iter(found), {})


def is_excluded(path: str, config: dict) -> bool:
    folders = [folder.strip("/") + "/" for folder in config.get("exclude", [])]
    names = [pattern for pattern in config.get("notName", []) if fnmatch.fnmatch(pathlib.Path(path).name, pattern)]
    paths = [pattern for pattern in config.get("notPath", []) if pattern in path or fnmatch.fnmatch(path, pattern)]

    return path.startswith(tuple(folders)) or bool(names or paths)


def pint(root: pathlib.Path, folder: pathlib.Path) -> list[str]:
    if not layers(root, "pint.json"):
        return []

    (folder / "pint.json").write_text(json.dumps(pint_config(root), indent=2))

    return ["--config", str(folder / "pint.json")]


def rector(root: pathlib.Path, folder: pathlib.Path) -> list[str]:
    calls = "".join(f"    (require {php_text(layer)})($config);\n" for layer in layers(root, "rector.php"))
    signature = "static function (\\Rector\\Config\\RectorConfig $config): void"
    (folder / "rector.php").write_text(f"<?php\n\nreturn {signature} {{\n{calls}}};\n")
    config = ["--config", str(folder / "rector.php")]

    return ["process", "--dry-run", "--no-progress-bar", *config, "--autoload-file", str(root / "vendor/autoload.php")]


def phpstan(root: pathlib.Path, folder: pathlib.Path) -> list[str]:
    includes = "".join(f"    - {path}\n" for path in layers(root, "phpstan.neon", *PHPSTAN_CONFIGS))
    (folder / "phpstan.neon").write_text(f"includes:\n{includes}")
    loads = [] if (root / "vendor/bin/phpstan").is_file() else ["--autoload-file", str(root / "vendor/autoload.php")]

    return ["analyse", "-c", str(folder / "phpstan.neon"), "--no-progress", *loads]


def reason_to_skip(root: pathlib.Path, tool: str) -> str:
    composer = root / "composer.json"
    configs = {
        "pint": layers(root, "pint.json") or composer.is_file() and "laravel/pint" in composer.read_text(),
        "rector": layers(root, "rector.php"),
        "phpstan": layers(root, "phpstan.neon", *PHPSTAN_CONFIGS),
    }

    if not configs[tool]:
        return "the project has no config for it and you have no rules for it"

    if tool != "pint" and not (root / "vendor/autoload.php").is_file():
        return "it needs the project's vendor/"

    return "" if shutil.which("php") and program(root, tool) else "it is not installed here yet"


def main(arguments: list[str]) -> int:
    tools = {"pint": pint, "rector": rector, "phpstan": phpstan}
    tool, *files = arguments or [""]
    root = pathlib.Path(root_of("."))

    if tool not in tools or not files:
        raise SystemExit("usage: php_lint.py pint|rector|phpstan <files>")

    if reason := reason_to_skip(root, tool):
        print(f"php_lint: {tool} skipped, {reason}", file=sys.stderr)
        return 0

    cache = pathlib.Path(os.environ.get("XDG_CACHE_HOME", pathlib.Path.home() / ".cache"))
    digest_length = 16
    folder = cache / "ai-context" / "php" / hashlib.sha256(str(root).encode()).hexdigest()[:digest_length]
    folder.mkdir(parents=True, exist_ok=True)
    kept = [path for path in files if tool != "pint" or not is_excluded(path, pint_config(root))]

    if not kept:
        return 0

    return subprocess.run([program(root, tool), *tools[tool](root, folder), *kept], cwd=root, check=False).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
