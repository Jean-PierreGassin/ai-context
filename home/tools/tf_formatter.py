import pathlib
import re

RELEASES = {
    "terraform": "releases.hashicorp.com/terraform",
    "tofu": "github.com/opentofu/opentofu/releases",
    "tflint": "github.com/terraform-linters/tflint/releases",
}


def formatter(root: pathlib.Path, folder: str) -> str | None:
    places = ["[Tt]askfile*.y*ml", "tasks/*.y*ml", "*akefile", "[Jj]ustfile", ".justfile", ".circleci/config.yml"]
    places += [".github/workflows/*.y*ml", ".pre-commit-config.y*ml", "*lefthook.y*ml", ".githooks/*", ".gitlab-ci.yml"]
    command = r"(?:\b(tofu|terraform)|\$[({](\w+)[)}]|\{\{ *\.(\w+) *\}\})(?:[ \t]+-\S+)*[ \t]+fmt\b"
    named = r"\b(tofu|terraform)[_-]fmt\b()()"

    for up in [root / folder, *(root / folder).parents][: len(pathlib.Path(folder).parts) + 1]:
        text = "\n".join(
            path.read_text(errors="replace") for glob in places for path in up.glob(glob) if path.is_file()
        )

        for runs in [*re.finditer(command, text), *re.finditer(named, text)]:
            variable = re.search(rf"\b{runs[2] or runs[3]}\b[ \t]*[:?]?[:=][ \t]*[\"']?(tofu|terraform)\b", text)

            if tool := runs[1] or (variable and variable[1]):
                return "tofu" if re.search(r"--tf-path=\S*\btofu\b", text) else tool

    return None
