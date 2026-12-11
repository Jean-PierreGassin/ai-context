from __future__ import annotations

import dataclasses
import datetime
import difflib
import importlib
import pathlib
import re
import sys

INSTALL_ROOT_DEPTH = 4
SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
intake = importlib.import_module("intake")
locations = importlib.import_module("agent_hooks.locations")

HOURS_KEYWORD = "work-hours"
DAYS_OFF_KEYWORD = "days-off"
KEYWORDS = (HOURS_KEYWORD, DAYS_OFF_KEYWORD)


@dataclasses.dataclass(frozen=True)
class WorkHours:
    opens: datetime.time
    closes: datetime.time
    days_off: frozenset[datetime.date] = frozenset()

    def is_work_day(self, day: datetime.date) -> bool:
        saturday = 5

        return day.weekday() < saturday and day not in self.days_off

    def is_open(self, moment: datetime.datetime) -> bool:
        return self.is_work_day(moment.date()) and self.opens <= moment.time() < self.closes

    def next_opening(self, moment: datetime.datetime) -> datetime.datetime:
        day = moment.date()

        while not self.is_work_day(day) or datetime.datetime.combine(day, self.opens) <= moment:
            day += datetime.timedelta(days=1)

        return datetime.datetime.combine(day, self.opens)


@dataclasses.dataclass(frozen=True)
class Pause:
    line: str
    status: int


def parsed_hours(words: list[str]) -> tuple[WorkHours | None, str]:
    usage = HOURS_KEYWORD + " needs <HH:MM> <HH:MM>, the start before the end"
    clock = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
    start_and_end = 2

    if len(words) != start_and_end or not all(clock.fullmatch(word) for word in words):
        return None, usage

    opens, closes = (datetime.time.fromisoformat(word) for word in words)

    return (WorkHours(opens, closes), "") if opens < closes else (None, usage)


def is_date(text: str) -> bool:
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False

    return True


def parsed_days_off(words: list[str]) -> tuple[frozenset[datetime.date], str]:
    if len(words) != 1:
        return frozenset(), DAYS_OFF_KEYWORD + " needs <path>"

    path = pathlib.Path(words[0]).expanduser()

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return frozenset(), "could not read " + str(path)

    days_by_line = {number: line.split()[0] for number, line in enumerate(lines, start=1) if line.strip() and not line.lstrip().startswith("#")}
    unreadable = next((number for number, day in days_by_line.items() if not is_date(day)), None)

    if unreadable:
        return frozenset(), str(path) + " line " + str(unreadable) + " does not start with YYYY-MM-DD"

    return frozenset(datetime.date.fromisoformat(day) for day in days_by_line.values()), ""


def intended_keyword(written: str) -> str:
    misspelling_similarity = 0.75

    if written.startswith("#"):
        return ""

    return next(iter(difflib.get_close_matches(written.lower(), KEYWORDS, n=1, cutoff=misspelling_similarity)), "")


def configured() ->tuple[WorkHours | None, list[str]]:
    parsers = {HOURS_KEYWORD: parsed_hours, DAYS_OFF_KEYWORD: parsed_days_off}
    settings, problems = {}, []

    for number, line in enumerate(locations.config_lines(board.STATE_NAME), start=1):
        written = next(iter(line.split(maxsplit=1)), "")
        keyword = intended_keyword(written)

        if not keyword:
            continue

        value, problem = parsers[keyword](intake.words_of(line)[1:])
        problem = keyword + " is already set on an earlier line" if keyword in settings else problem
        problem = "unknown setting " + written + ", did you mean " + keyword if written != keyword else problem
        settings.setdefault(keyword, value)
        problems += ["line " + str(number) + ": " + problem] if problem else []

    hours = settings.get(HOURS_KEYWORD)

    if problems or not hours:
        return None, problems

    return dataclasses.replace(hours, days_off=settings.get(DAYS_OFF_KEYWORD, frozenset())), []


def wake_up_cron(opening: datetime.datetime) -> str:
    cron_fires_early_every_minutes = 30
    minute = datetime.timedelta(minutes=1)
    wake_up = opening + minute

    if wake_up.minute % cron_fires_early_every_minutes == 0:
        wake_up += minute

    return " ".join(str(part) for part in (wake_up.minute, wake_up.hour, wake_up.day, wake_up.month, "*"))


def pause_at(moment: datetime.datetime) -> Pause | None:
    hours, problems = configured()

    if problems:
        return Pause("not running, fix " + str(locations.config_file(board.STATE_NAME)) + ": " + "; ".join(problems), 1)

    if hours is None or hours.is_open(moment):
        return None

    opening = hours.next_opening(moment)

    return Pause("outside work hours until " + opening.strftime("%A %Y-%m-%d %H:%M") + board.SEPARATOR + "wake-up cron " + wake_up_cron(opening), 0)
