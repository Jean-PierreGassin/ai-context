import re


def brace_groups(tokens: list[str]) -> dict[int, str]:
    roles, open_groups = {}, []

    for at, token in enumerate(tokens):
        if token == "{":
            open_groups.append([at])
        elif token == "," and open_groups:
            open_groups[-1].append(at)
        elif token == "}" and open_groups:
            group = open_groups.pop()
            span = re.fullmatch(r"(-?\d+)\.\.(-?\d+)", "".join(tokens[group[0] + 1 : at]))
            low, high = sorted(map(int, span.groups())) if span else (1, 0)
            numbers = "|".join(map(str, range(low, high + 1)))
            roles |= {group[0]: "(?:", at: ")"} | dict.fromkeys(group[1:], "|") if len(group) > 1 else {}
            roles |= dict.fromkeys(range(group[0], at + 1), "") | {group[0]: f"(?:{numbers})"} if numbers else {}

    return roles


def section_matches(glob: str, relative: str) -> bool:
    tokens = re.findall(r"\*\*/|\*\*|\[[^]/]+\]|.", glob.removeprefix("/"))
    roles = brace_groups(tokens)
    wildcards = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    pattern = "".join(
        roles[at]
        if at in roles
        else wildcards.get(token)
        or (token.replace("[!", "[^", 1) if len(token) > 2 and token.startswith("[") else re.escape(token))
        for at, token in enumerate(tokens)
    )

    try:
        return re.fullmatch(pattern if "/" in glob else f"(?:.*/)?{pattern}", relative) is not None
    except re.error:
        return False
