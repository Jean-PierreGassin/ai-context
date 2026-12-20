import dataclasses
import json
import os
import pathlib
import re

from changes import agents, hook_answer


@dataclasses.dataclass
class Event:
    command_line: str
    directory: str
    is_opening_request: bool
    is_wrapped: bool
    session: str

    def answer(self, agent: str, decision: str, reason: str) -> str:
        if decision == "ask" and not agents()[agent].get("can_ask", True):
            decision, reason = "deny", f"{reason} Give the user the exact command to run themselves."

        if self.is_wrapped:
            return json.dumps({"decision": {"ask": "force_ask"}.get(decision, decision), "reason": reason})

        return hook_answer(permissionDecision=decision, permissionDecisionReason=reason)


def read(text: str) -> Event:
    event = json.loads(text)
    call = event.get("toolCall", {})
    given = call.get("args", event.get("tool_input", {}))
    command_line = given.get("CommandLine") or given.get("command") or ""
    connector = given.get("ToolName") or call.get("name") or event.get("tool_name", "")
    is_opening_request = bool(re.search("(create|update|merge|ready).*(pull|merge)_request", connector))

    cwd = event.get("cwd") or pathlib.Path.cwd()
    directory = str(pathlib.Path(cwd, os.path.expanduser(given.get("Cwd") or "")))  # noqa: PTH111, RUF100

    session = re.sub(r"\s", "", str(event.get("session_id") or event.get("conversationId") or ""))

    return Event(command_line, directory, is_opening_request, bool(call), session)
