import fnmatch
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys

from changes import root_of

DEFAULTS = {
    "pint.json": '{"preset": "laravel"}',
    "rector.php": """<?php

use Rector\\Config\\RectorConfig;
use Rector\\Set\\ValueObject\\SetList;

return static function (RectorConfig $config): void {
    $config->sets([SetList::DEAD_CODE]);
};
""",
    "phpstan.neon": "parameters:\n    level: 5\n",
}


def program(root: pathlib.Path, name: str) -> str:
    composer = [pathlib.Path.home() / folder / "vendor/bin" / name for folder in (".config/composer", ".composer")]
    places = [root / "vendor/bin" / name, *composer]

    return next((str(place) for place in places if place.is_file()), shutil.which(name) or "")


def php_text(path: pathlib.Path) -> str:
    return "'" + str(path).replace("\\", "\\\\").replace("'", "\\'") + "'"


def layered(user: dict, project: dict) -> dict:
    nested = {key: layered(user[key], value) for key, value in project.items() if isinstance(user.get(key), dict)}

    return user | project | nested


def pint_config(root: pathlib.Path) -> dict:
    own = root / "pint.json"
    project = json.loads(own.read_text()) if own.is_file() else {}

    return layered(json.loads(DEFAULTS["pint.json"]), project)


def is_excluded(path: str, config: dict) -> bool:
    folders = [folder.strip("/") + "/" for folder in config.get("exclude", [])]
    names = [pattern for pattern in config.get("notName", []) if fnmatch.fnmatch(pathlib.Path(path).name, pattern)]
    paths = [pattern for pattern in config.get("notPath", []) if pattern in path or fnmatch.fnmatch(path, pattern)]

    return path.startswith(tuple(folders)) or bool(names or paths)


def pint(root: pathlib.Path, folder: pathlib.Path) -> list[str]:
    (folder / "pint.json").write_text(json.dumps(pint_config(root), indent=2))

    return ["--config", str(folder / "pint.json")]


def rector(root: pathlib.Path, folder: pathlib.Path) -> list[str]:
    layers = [folder / "user-rector.php", *[path for path in [root / "rector.php"] if path.is_file()]]
    calls = "".join(f"    (require {php_text(layer)})($config);\n" for layer in layers)
    signature = "static function (\\Rector\\Config\\RectorConfig $config): void"
    (folder / "rector.php").write_text(f"<?php\n\nreturn {signature} {{\n{calls}}};\n")
    config = ["--config", str(folder / "rector.php")]

    return ["process", "--dry-run", "--no-progress-bar", *config, "--autoload-file", str(root / "vendor/autoload.php")]


def phpstan(root: pathlib.Path, folder: pathlib.Path) -> list[str]:
    names = ("phpstan-baselined.neon", "phpstan.neon", "phpstan.neon.dist", "phpstan.dist.neon")
    own = [root / name for name in names if (root / name).is_file()][:1]
    includes = "".join(f"    - {path}\n" for path in [folder / "user-phpstan.neon", *own])
    (folder / "phpstan.neon").write_text(f"includes:\n{includes}")
    loads = [] if (root / "vendor/bin/phpstan").is_file() else ["--autoload-file", str(root / "vendor/autoload.php")]

    return ["analyse", "-c", str(folder / "phpstan.neon"), "--no-progress", *loads]


def main(arguments: list[str]) -> int:
    tools = {"pint": pint, "rector": rector, "phpstan": phpstan}
    tool, *files = arguments or [""]
    root = pathlib.Path(root_of("."))
    needs_project = tool != "pint" and not (root / "vendor/autoload.php").is_file()

    if tool not in tools or not files:
        raise SystemExit("usage: php_lint.py pint|rector|phpstan <files>")

    if needs_project or not shutil.which("php") or not program(root, tool):
        reason = "it needs the project's vendor/" if needs_project else "it is not installed here yet"
        print(f"php_lint: {tool} skipped, {reason}", file=sys.stderr)
        return 0

    cache = pathlib.Path(os.environ.get("XDG_CACHE_HOME", pathlib.Path.home() / ".cache"))
    digest_length = 16
    folder = cache / "ai-context" / "php" / hashlib.sha256(str(root).encode()).hexdigest()[:digest_length]
    folder.mkdir(parents=True, exist_ok=True)

    for name, text in DEFAULTS.items():
        (folder / f"user-{name}").write_text(text)

    kept = [path for path in files if tool != "pint" or not is_excluded(path, pint_config(root))]

    if not kept:
        return 0

    return subprocess.run([program(root, tool), *tools[tool](root, folder), *kept], cwd=root, check=False).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
