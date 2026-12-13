import fcntl
import hashlib
import pathlib
import shlex
import shutil
import subprocess
import sys

from changes import STATE, try_git


def digest(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def seal_of(run: pathlib.Path) -> pathlib.Path:
    return STATE / "recorded" / hashlib.sha256(str(run.resolve()).encode()).hexdigest()


def sealed_commits(run: pathlib.Path) -> list[str] | None:
    seal = seal_of(run)
    sealed, *commits = seal.read_text().splitlines() if seal.is_file() else [""]

    return commits if sealed == digest(run) else None


def problems(run: pathlib.Path, commit: str) -> list[str]:
    if not run.is_file():
        return []

    commits = sealed_commits(run)

    if commits is None:
        return ["run.txt was not written by record.py alone: delete it and record the commands. Notes go in notes.txt."]

    if commit not in commits:
        return ["run.txt is older than the commit: record a run of this commit, with nothing uncommitted."]

    return []


def record(run: pathlib.Path, command: list[str]) -> int:
    commit = try_git(".", "rev-parse", "HEAD") or "none"
    commit += " with uncommitted changes" if try_git(".", "status", "--porcelain") else ""
    entry = [f"$ {shlex.join(command)}\ncommit {commit}\n"]

    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace"
    ) as process:
        for line in process.stdout or ():
            print(line, end="", flush=True)
            entry.append(line)

    seal = seal_of(run)
    seal.parent.mkdir(parents=True, exist_ok=True)

    with seal.with_suffix(".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)

        commits = sealed_commits(run) if run.exists() else []

        if commits is None:
            raise SystemExit("run.txt was changed by hand. Delete it and record the commands again.")

        run.parent.mkdir(parents=True, exist_ok=True)

        with run.open("a") as file:
            file.write("".join([*entry, f"\nexit {process.returncode}\n\n"]))

        seal.write_text("\n".join([digest(run), *commits, commit]))

    return process.returncode


if __name__ == "__main__":
    match sys.argv[1:]:
        case [folder, "--", *command] if command and shutil.which(command[0]):
            sys.exit(record(pathlib.Path(folder, "run.txt"), command))
        case [_, "--", program, *_]:
            sys.exit(f"{program}: no such program")
        case _:
            sys.exit("usage: record.py <evidence folder> -- <command>")
