from __future__ import annotations

import datetime
import html
import pathlib
import re
import string
from dataclasses import dataclass

NEEDS_USER = "Needs you"
IN_PROGRESS = "In progress"
MERGED = "Merged"


@dataclass(frozen=True)
class Item:
    name: str
    about: str = ""
    area: str = ""
    pull_requests: tuple[str, ...] = ()
    progress: tuple[tuple[str, str], ...] = ()


def pull_request_link(reference: str) -> str:
    found = re.fullmatch(r"([\w.-]+/([\w.-]+))#(\d+)", reference)

    if not found:
        return html.escape(reference)

    repository, name, number = found.groups()

    return '<a href="https://github.com/' + repository + "/pull/" + number + '">' + name + " #" + number + "</a>"


def place(item: Item, tag: str) -> str:
    where = ", ".join(map(pull_request_link, item.pull_requests)) or html.escape(item.area)

    return "<" + tag + ' class="repo">' + where + "</" + tag + ">"


def icon(name: str) -> str:
    return '<svg aria-hidden="true"><use href="#' + name + '"/></svg>'


def step(name: str, text: str) -> str:
    styles = {"done": ' class="d"', "now": ' class="n"'}

    return "<li" + styles.get(name, "") + ">" + icon(name) + '<div><span class="hide">' + name.capitalize() + ": </span>" + html.escape(text) + "</div></li>"


def tile(item: Item) -> str:
    about = '<p class="about">' + html.escape(item.about) + "</p>" if item.about else ""
    steps = "".join(step(name, text) for name, text in item.progress if text)

    return '<article class="tile"><h3>' + html.escape(item.name) + "</h3>" + about + place(item, "p") + ("<ul>" + steps + "</ul>" if steps else "") + "</article>"


def row(item: Item, icon_name: str) -> str:
    return '<div class="row">' + icon(icon_name) + "<b>" + html.escape(item.name) + "</b><span>" + html.escape(item.about) + "</span>" + place(item, "span") + "</div>"


def section(name: str, items: list[Item]) -> str:
    heading = "<h2>" + html.escape(name) + "</h2>\n"

    if name in (NEEDS_USER, IN_PROGRESS):
        emphasis = ' class="you"' if name == NEEDS_USER else ""
        return "<section" + emphasis + ">\n" + heading + '<div class="tiles">\n' + "\n".join(map(tile, items)) + "\n</div>\n</section>"

    style, icon_name = ("merged", "done") if name == MERGED else ("rows", "next")

    return '<section class="' + style + '">\n' + heading + "\n".join(row(item, icon_name) for item in items) + "\n</section>"


def page(sections: dict[str, list[Item]], made_at: datetime.datetime) -> str:
    template = string.Template(pathlib.Path(__file__).with_name("brief.html").read_text(encoding="utf-8"))
    listed = "\n".join(section(name, items) for name, items in sections.items() if items)
    all_clear = '<p class="clear">All clear</p>'

    return template.substitute(weekday=made_at.strftime("%A"), date=str(made_at.day) + made_at.strftime(" %B"), content=listed or all_clear)
