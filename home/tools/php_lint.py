import fnmatch
import hashlib
import json
import os
import pathlib
import shutil
import signal
import sys

from changes import root_of
from commit_line import TIMED_OUT
from devbox import missing_php
from php_findings import report
from phpstan_paths import phpstan_files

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


def rector(root: pathlib.Path, folder: pathlib.Path, files: list[str]) -> list[str]:
    calls = "".join(f"    (require {php_text(layer)})($config);\n" for layer in layers(root, "rector.php"))
    given = ", ".join(php_text(root / path) for path in files)
    paths = "\\Rector\\Configuration\\Parameter\\SimpleParameterProvider::provideArrayParameter('paths')"
    within = "fn (string $path): bool => str_starts_with($file . '/', rtrim($path, '/') . '/') || fnmatch($path, $file)"
    outside = f"fn (string $file): bool => $paths && !array_filter($paths, {within})"
    skip = f"    $paths = {paths};\n    $config->skip(array_values(array_filter([{given}], {outside})));\n"
    signature = "static function (\\Rector\\Config\\RectorConfig $config): void"
    (folder / "rector.php").write_text(f"<?php\n\nreturn {signature} {{\n{calls}{skip}}};\n")
    config = ["--config", str(folder / "rector.php")]

    return ["process", "--dry-run", "--no-progress-bar", *config, "--autoload-file", str(root / "vendor/autoload.php")]


def phpstan(root: pathlib.Path, folder: pathlib.Path) -> list[str]:
    includes = "".join(f"    - {path}\n" for path in layers(root, "phpstan.neon", *PHPSTAN_CONFIGS))
    unhidden = "    ignoreErrors!: []\n    reportUnmatchedIgnoredErrors: false\n"
    strict = f"parameters:\n{unhidden}    tmpDir: {folder / 'tmp'}\n" if folder.name == "strict" else ""
    (folder / "phpstan.neon").write_text(f"includes:\n{includes}{strict}")
    loads = [] if (root / "vendor/bin/phpstan").is_file() else ["--autoload-file", str(root / "vendor/autoload.php")]

    return ["analyse", "-c", str(folder / "phpstan.neon"), "--no-progress", "--memory-limit=4G", *loads]


def reason_to_skip(root: pathlib.Path, tool: str) -> str:
    composer = root / "composer.json"
    configs = {
        "pint": layers(root, "pint.json") or (composer.is_file() and "laravel/pint" in composer.read_text()),
        "rector": layers(root, "rector.php"),
        "phpstan": layers(root, "phpstan.neon", *PHPSTAN_CONFIGS),
    }

    reasons = [
        (not configs[tool], "the project has no config for it and you have no rules for it"),
        (
            tool != "pint" and not (root / "vendor/autoload.php").is_file(),
            "the project's vendor/ is missing, so run composer install to check it",
        ),
        (not shutil.which("php"), missing_php(str(root))),
    ]

    if reason := next((reason for applies, reason in reasons if applies), ""):
        return reason

    if not program(root, tool):
        package = {"pint": "laravel/pint"}.get(tool, f"{tool}/{tool}")
        raise SystemExit(f"php_lint: {tool} is missing, so install PHP and composer global require {package}")

    return ""


def main(arguments: list[str]) -> int:
    tools = {"pint": pint, "rector": rector, "phpstan": phpstan}
    tool, *files = arguments or [""]
    is_strict, tool = tool == "phpstan-strict", tool.removesuffix("-strict")
    root = pathlib.Path(root_of("."))

    if tool not in tools or not files:
        raise SystemExit("usage: php_lint.py pint|rector|phpstan|phpstan-strict <files>")
    signal.signal(signal.SIGALRM, lambda *_: sys.exit(f"php_lint: {tool} {TIMED_OUT}"))
    signal.alarm(int(os.environ.get("LINT_SECONDS", "0")))

    if reason := reason_to_skip(root, tool):
        print(f"php_lint: {tool} skipped, {reason}", file=sys.stderr)
        return 0

    cache = pathlib.Path(os.environ.get("XDG_CACHE_HOME", pathlib.Path.home() / ".cache"))
    digest_length = 16
    folder = cache / "ai-context" / "php" / hashlib.sha256(str(root).encode()).hexdigest()[:digest_length]
    folder = folder / "strict" if is_strict else folder
    folder.mkdir(parents=True, exist_ok=True)
    kept = {
        "pint": lambda: [path for path in files if not is_excluded(path, pint_config(root))],
        "rector": lambda: files,
        "phpstan": lambda: phpstan_files(
            root, [program(root, tool), "dump-parameters", "--json", *phpstan(root, folder)[1:3]], files
        ),
    }[tool]()
    options = rector(root, folder, kept) if tool == "rector" else tools[tool](root, folder)

    return report(root, tool, [program(root, tool), *options], kept)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
