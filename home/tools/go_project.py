import os
import pathlib
import re
import shutil

PINNED = pathlib.Path.home() / ".local/share/golangci-lint"
GOLANGCI_PACKAGE = "github.com/golangci/golangci-lint/v2/cmd/golangci-lint"
AUTOLOADED = [".golangci.yml", ".golangci.yaml", ".golangci.toml", ".golangci.json"]
SETTINGS = ["[Tt]askfile*.y*ml", "tasks/*.y*ml", "[Mm]akefile", "GNUmakefile", "[Jj]ustfile", ".justfile"]
SETTINGS += [".github/workflows/*.y*ml", ".pre-commit-config.y*ml", "*lefthook.y*ml", ".githooks/*", ".gitlab-ci.yml"]
SETTINGS += [".circleci/config.yml"]


def folders(root: pathlib.Path, module: pathlib.Path) -> list[pathlib.Path]:
    return [module, *module.parents][: len(module.relative_to(root).parts) + 1]


def project_files(root: pathlib.Path, module: pathlib.Path, places: list[str]) -> list[pathlib.Path]:
    return sorted(
        {path for folder in folders(root, module) for glob in places for path in folder.glob(glob) if path.is_file()}
    )


def project_text(root: pathlib.Path, module: pathlib.Path, places: list[str] = SETTINGS) -> str:
    return "\n".join(f"{path.name}\n{path.read_text(errors='replace')}" for path in project_files(root, module, places))


def modules(root: pathlib.Path, files: list[str]) -> dict[pathlib.Path, list[str]]:
    found: dict[pathlib.Path, list[str]] = {}

    for path in files:
        ups = [(root / path).parent, *(root / path).parents]

        if module := next((up for up in ups if (up / "go.mod").is_file() and up.is_relative_to(root)), None):
            found.setdefault(module, []).append(path)

    return found


def passed_config(folder: pathlib.Path, path: pathlib.Path) -> pathlib.Path | None:
    flag = r"[\s\[,\"'](?:-c|--config)(?:[ \t]+|=)[\"']?([^\s\"',\]]+)"
    chosen = rf"(?i)golangci[^\n]*?{flag}|golangci[^\n]*(?:\n[ \t]+(?![ \t-])[^\n]*)*?\n[ \t]+args:[^\n]*?{flag}"
    named = (folder / (given[1] or given[2]) for given in re.finditer(chosen, path.read_text(errors="replace")))

    return next((config for config in named if config.is_file()), None)


def golangci_config(root: pathlib.Path, module: pathlib.Path) -> list[str] | None:
    for folder in folders(root, module):
        settings = sorted(path for glob in SETTINGS for path in folder.glob(glob) if path.is_file())

        if config := next((found for path in settings if (found := passed_config(folder, path))), None):
            return ["-c", str(config)]

        if any((folder / name).is_file() for name in AUTOLOADED):
            return []

    return [] if "golangci" in project_text(root, module) else None


def golangci_text(root: pathlib.Path, module: pathlib.Path) -> str:
    nearest = (folder / name for folder in folders(root, module) for name in AUTOLOADED if (folder / name).is_file())

    match golangci_config(root, module):
        case ["-c", config]:
            return pathlib.Path(config).read_text(errors="replace")
        case _:
            return next(nearest, pathlib.Path(os.devnull)).read_text(errors="replace")


def golangci_pin(root: pathlib.Path, module: pathlib.Path) -> str | None:
    version = r"v?(2\.[1-9]\d*(?:\.\d+)?)\b"
    step = r"golangci[^\n]*(?:\n[ \t]+(?![ \t-])[^\n]*)*?\n[ \t]+(?:version|rev):[ \t]*[\"']?"
    assigned = r"\"?[ \t]*=?[ \t]*(?:\{[ \t]*version[ \t]*=[ \t]*)?\"?"
    pins = rf"(?i){step}{version}|golangci-lint(?:/v2)?(?:/cmd/golangci-lint)?(?:@|{assigned}){version}"
    pins += rf"|golangci[\w-]*version\W+{version}"
    places = [*SETTINGS, ".tool-versions", "mise.toml", ".mise.toml", "go.mod"]

    for folder in folders(root, module):
        text = "\n".join(
            path.read_text(errors="replace") for glob in places for path in sorted(folder.glob(glob)) if path.is_file()
        )

        if found := re.search(pins, text):
            return next(group for group in found.groups() if group)

    return None


def golangci_binary(root: pathlib.Path, module: pathlib.Path) -> str:
    pinned = PINNED / str(golangci_pin(root, module)) / "golangci-lint"

    return str(pinned) if pinned.is_file() else "golangci-lint"


def golangci_install(root: pathlib.Path, module: pathlib.Path) -> str:
    pin = golangci_pin(root, module)
    on_path = pathlib.Path(shutil.which("golangci-lint") or pathlib.Path.home() / ".local/bin/golangci-lint").parent
    folder, version = {None: (on_path, "latest")}.get(pin, (PINNED / str(pin), f"v{pin}"))

    return f"GOBIN={folder} go install {GOLANGCI_PACKAGE}@{version}"
