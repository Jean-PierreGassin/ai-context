import json
import os
import pathlib
import re

PROFILE = ".devbox/nix/profile/default/bin"


def project_of(root: str) -> pathlib.Path | None:
    start = pathlib.Path(root).resolve()

    return next((folder for folder in [start, *start.parents] if (folder / "devbox.json").is_file()), None)


def environment(root: str, path: str) -> dict[str, str]:
    project = project_of(root)

    if os.environ.get("DEVBOX_SHELL_ENABLED") or not project or not (project / PROFILE).is_dir():
        return {"PATH": path}

    try:
        declared = json.loads((project / "devbox.json").read_text()).get("env", {})
    except (OSError, ValueError):
        declared = {}

    known = {"PWD": str(project), "PATH": path}
    expanded = {
        name: re.sub(r"\$\{?(\w+)\}?", lambda found: known.get(found[1], os.environ.get(found[1], "")), str(value))
        for name, value in declared.items()
    }

    return expanded | {"PATH": f"{project / PROFILE}{os.pathsep}{expanded.get('PATH', path)}"}


def missing_php(root: str) -> str:
    project = project_of(root)
    is_declared = project and re.search(r'"php"\s*:', (project / "devbox.json").read_text(errors="replace"))

    if is_declared:
        return f"PHP comes from the devbox in {project}, so run devbox install there"

    return "PHP is not installed here, so install PHP to check PHP files"
