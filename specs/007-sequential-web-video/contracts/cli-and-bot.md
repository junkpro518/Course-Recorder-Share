# Contracts: CLI and Telegram bot

All CLI commands print JSON on stdout and one Arabic line on stderr (existing convention).
**No command, log line, or message ever contains the page address.**

## CLI

| Command | Effect | stdout |
|---|---|---|
| `course web --url URL [--limit N] [--recorder server\|mac]` | create a sequence; the daemon starts it within a tick | `{id, recorder, state}` |
| `course web-status [ID]` | state, current clip title, clips done, quality results | `{id, state, clips:[{order,title,duration_s,quality_ok,partial}]}` |
| `course web-stop ID` | ask the sequence to stop after saving the current clip | `{id, stop_requested:true}` |
| `course web-forget` | delete the Mac's persistent web profile (sign-ins) | `{forgotten:true}` |

Errors (JSON `error`): `busy` (a sequence already runs), `course_soon` (a course needs the recorder
within 20 min), `bad_url`, `recorder_unavailable`.

## Telegram messages (text in Arabic, buttons)

| When | Text (shape) | Buttons |
|---|---|---|
| start | «بدأت أسجّل من الموقع على {الماك/السيرفر}» | «أوقف» |
| clip saved | «✅ {title} — {mm:ss} — الجودة: ممتازة / ⚠️ {problem}» | «أعد هذا المقطع» when ⚠️ |
| sign-in needed | «الموقع يطلب تسجيل دخول. سجّل دخولك على الماك ثم اضغط الزر» (+ every 30 min) | «سجّلت دخولي» «أوقف» |
| problem | one line, what and what next | «أوقف» |
| end | summary: how many recorded / failed / total time / why it ended | — |
| destination | the existing «وين أحفظه؟» buttons, once, after the last clip | existing |

Callback data: `web:stop:<id>`, `web:signed:<id>`, `web:redo:<id>:<order>`. The title may appear;
the address never.
