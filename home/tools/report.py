import pathlib

from changes import added_lines, last_commit
from untracked import written_lines


def report(root: pathlib.Path, found: list[tuple[str, int, int, str]]) -> int:
    changed = added_lines(str(root), last_commit(str(root))) | written_lines(str(root))
    findings = [
        f"{path}:{start}: {text}"
        for path, start, end, text in dict.fromkeys(found)
        if set(range(start, end + 1)) & changed.get(path, {}).keys()
    ]
    print("\n".join(findings)) if findings else None

    return 1 if findings else 0
