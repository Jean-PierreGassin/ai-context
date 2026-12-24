import re
from collections.abc import Iterator

from changes import try_git
from style_rules.blocks import Block
from style_rules.fragments import MODEL
from style_rules.functions import functions_in
from style_rules.source import Hit, SourceFile

FOUND = (
    "method on a model that is no scope or relationship"
    r" (move it to a query or an Action, or mark a parent's method #[\Override])"
)


def belongs_on_model(file: SourceFile, block: Block) -> bool:
    lines_above = 6
    framework = (
        r"__\w+|casts|boot|booting|booted|prunable|pruning|uniqueIds|toArray|preferredLocale|routeNotificationFor[A-Z]\w*"
        r"|new(?:Collection|EloquentBuilder|Factory|Pivot|UniqueId)|getRouteKey(?:Name)?"
        r"|resolve(?:RouteBinding(?:Query)?|ChildRouteBinding)|toSearchableArray|searchable(?:As|Using)"
        r"|shouldBeSearchable|makeAllSearchableUsing|getScoutKey(?:Name)?|getActivitylogOptions"
        r"|registerMedia(?:Collections|Conversions)|broadcast(?:On|As|With)"
    )
    relation = (
        r"BelongsTo(?:Many)?|HasMany(?:Through)?|HasOne(?:Through|OrMany|OrManyThrough)?"
        r"|Morph(?:One|Many|To|ToMany|OneOrMany)|Relation"
    )
    shapes = (
        rf"\bfunction (?:(?:{framework})\s*\(|scope[A-Z])",
        rf"\)\s*:\s*\??(?:\\?\w+\\)*(?:{relation})$",
        r"^public (?:static )?function \w+\(\)\s*:\s*\??string$",
    )
    attribute = r"#\[[^\n]*\b(?:Scope|Override)\b[^\n]*\]\s*(?:#\[[^\n]*\]\s*)*$"
    relationship = r"\breturn\s+\$this->(?:has(?:One|Many)|belongsTo|morph)\w*\("
    above = "\n".join(file.lexed.code[: block.start].split("\n")[-lines_above:])
    is_untyped = block.header.endswith(")")

    return bool(
        re.search("|".join(shapes), block.header)
        or re.search(attribute, above)
        or (is_untyped and re.search(relationship, file.lexed.code[block.start : block.closing]))
    )


def methods_on_models(file: SourceFile) -> Iterator[Hit]:
    if not file.path.endswith(".php") or not re.search(MODEL, file.lexed.code):
        return

    before = try_git(file.repo, "show", f"{file.base}:{file.real}")

    for block in functions_in(file):
        method = re.search(r"\bfunction &?(\w+)\s*\(", block.header)
        is_known = method and re.search(rf"\bfunction\s+&?{method[1]}\s*\(", before)

        if method and block.first in file.added and not is_known and not belongs_on_model(file, block):
            yield block.first, FOUND
