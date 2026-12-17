"""Dedicated Telegram bot: alerts, buttons, long polling (research R6, contracts/telegram.md).

Only the configured chat is ever messaged or listened to.
"""

import html
import json
import mimetypes
import re
import secrets
import urllib.request

from . import config as cfg


class TelegramError(RuntimeError):
    pass


def _url(method: str) -> str:
    token = cfg.env("TELEGRAM_BOT_TOKEN")
    if not token:
        raise TelegramError("TELEGRAM_BOT_TOKEN missing")
    return f"https://api.telegram.org/bot{token}/{method}"


def _call(method: str, payload: dict, timeout: int = 30) -> dict:
    req = urllib.request.Request(_url(method), data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.load(r)
    except OSError as e:  # never include the URL: it carries the token
        raise TelegramError(f"{method} failed: {type(e).__name__}") from None
    if not body.get("ok"):
        raise TelegramError(f"{method}: {body.get('description')}")
    return body["result"]


def _keyboard(buttons: list | None) -> dict | None:
    """One row of (text, data) pairs, or a list of such rows."""
    if not buttons:
        return None
    rows = buttons if isinstance(buttons[0], list) else [buttons]
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


def rich(text: str) -> str:
    """Telegram HTML: first line is the bold headline, «course names» are bold, lines after a
    blank line stay as plain detail lines. Everything is escaped first."""
    lines = html.escape(text, quote=False).split("\n")
    lines[0] = f"<b>{lines[0]}</b>"
    body = "\n".join(lines)
    return re.sub(r"«([^»\n]+)»", r"«<b>\1</b>»", body)


def chat_id() -> str:
    cid = cfg.env("TELEGRAM_CHAT_ID")
    if not cid:
        raise TelegramError("TELEGRAM_CHAT_ID missing")
    return cid


def send(text: str, buttons: list[tuple[str, str]] | None = None) -> int:
    """Send a message; returns its id (replies to it are matched back, feature 002)."""
    payload = {"chat_id": chat_id(), "text": rich(text), "parse_mode": "HTML"}
    if kb := _keyboard(buttons):
        payload["reply_markup"] = kb
    return _call("sendMessage", payload)["message_id"]


def send_photo(jpeg: bytes, caption: str, buttons: list[tuple[str, str]] | None = None) -> None:
    """Multipart upload of an in-memory JPEG (meeting-window snapshot)."""
    boundary = secrets.token_hex(16)
    fields = {"chat_id": chat_id(), "caption": rich(caption), "parse_mode": "HTML"}
    if kb := _keyboard(buttons):
        fields["reply_markup"] = json.dumps(kb)
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    ctype = mimetypes.types_map[".jpg"]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; '
                 f'filename="snapshot.jpg"\r\nContent-Type: {ctype}\r\n\r\n'.encode() + jpeg + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(_url("sendPhoto"), data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = json.load(r)
    except OSError as e:
        raise TelegramError(f"sendPhoto failed: {type(e).__name__}") from None
    if not body.get("ok"):
        raise TelegramError(f"sendPhoto: {body.get('description')}")


def clear_buttons(message_id: int) -> None:
    """Remove the inline keyboard once any of its buttons was pressed."""
    _call("editMessageReplyMarkup", {"chat_id": chat_id(), "message_id": message_id,
                                     "reply_markup": {"inline_keyboard": []}})


def answer_callback(callback_id: str, text: str) -> None:
    _call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text})


def set_commands() -> None:
    """The bot's command menu (FR-033)."""
    _call("setMyCommands", {"commands": [{"command": "snap", "description": "لقطة من المحاضرة الشغالة"}]})


def poll(offset: int, timeout: int = 20) -> tuple[list[dict], int]:
    """Long-poll button presses and text messages from the user's chat; other chats ignored.

    Returns ([{"type": "press", "id", "data"} | {"type": "text", "text", "reply_to"}], next_offset).
    """
    updates = _call("getUpdates", {"offset": offset, "timeout": timeout,
                                   "allowed_updates": ["callback_query", "message"]},
                    timeout=timeout + 10)
    events = []
    for u in updates:
        offset = max(offset, u["update_id"] + 1)
        q = u.get("callback_query")
        if q and str(q["message"]["chat"]["id"]) == chat_id():
            events.append({"type": "press", "id": q["id"], "data": q.get("data", ""),
                           "message_id": q["message"]["message_id"]})
        m = u.get("message")
        if m and str(m["chat"]["id"]) == chat_id() and m.get("text"):
            events.append({"type": "text", "text": m["text"],
                           "reply_to": (m.get("reply_to_message") or {}).get("message_id")})
        d = m.get("document") if m and str(m["chat"]["id"]) == chat_id() else None
        if d:
            events.append({"type": "file", "file_id": d["file_id"], "name": d.get("file_name", ""),
                           "mime": d.get("mime_type", ""), "size": d.get("file_size", 0)})
    return events, offset


def download(file_id: str) -> bytes:
    """A file the user sent to the bot (FR-035). The URL carries the token: never logged."""
    path = _call("getFile", {"file_id": file_id})["file_path"]
    try:
        with urllib.request.urlopen(_url("x").replace("/bot", "/file/bot", 1).removesuffix("/x") + "/" + path,
                                    timeout=120) as r:
            return r.read()
    except OSError as e:
        raise TelegramError(f"download failed: {type(e).__name__}") from None


def find_chat_id() -> str | None:
    """For `course telegram-init`: the chat that sent /start to the bot."""
    # poll() narrows allowed_updates to button presses; widen it again to see /start.
    for u in reversed(_call("getUpdates", {"timeout": 0, "allowed_updates": ["message", "callback_query"]})):
        msg = u.get("message") or {}
        if msg.get("text", "").startswith("/start"):
            return str(msg["chat"]["id"])
    return None
