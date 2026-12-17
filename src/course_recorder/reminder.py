"""Read-only client for the Reminder bot's MCP endpoint (feature 002, research R1).

Stateless JSON-RPC over streamable HTTP: the server answers as server-sent events; the result is
in the last `data:` line. Only the bot's existing tools are used; nothing in Reminder is changed
except creating the «الدورات» category through its own tool.
"""

import json
import urllib.request

from . import config as cfg


class ReminderError(RuntimeError):
    pass


def call(tool: str, args: dict | None = None) -> dict:
    url = cfg.env("REMINDER_MCP_URL")
    if not url:
        raise ReminderError("REMINDER_MCP_URL missing")
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": tool, "arguments": args or {}}}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode()
    except OSError as e:  # never include the URL: it carries the key
        raise ReminderError(f"{tool} failed: {type(e).__name__}") from None
    lines = [line[5:].strip() for line in raw.splitlines() if line.startswith("data:")]
    msg = json.loads(lines[-1] if lines else raw)
    if "error" in msg or msg.get("result", {}).get("isError"):
        raise ReminderError(f"{tool}: error")
    return msg["result"]


def upcoming() -> list[dict]:
    """Next occurrence of every active event, shaped like `upcoming_events` items.

    Built from `list_events` (`next.at`): `upcoming_events` was seen to skip the
    rest of the current day, which cancelled a course scheduled for that evening."""
    events = call("list_events").get("structuredContent", {}).get("events", [])
    items = []
    for e in events:
        nxt = e.get("next") or {}
        if e.get("paused") or e.get("completed") or not nxt.get("at"):
            continue
        items.append({**e, "occurrence_date": nxt["date"], "at": nxt["at"]})
    return items


def ensure_category() -> None:
    text = call("list_categories")["content"][0]["text"]
    if cfg.COURSES_CATEGORY not in text:
        call("create_category", {"name": cfg.COURSES_CATEGORY, "emoji": "🎥"})
