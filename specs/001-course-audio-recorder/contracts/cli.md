# CLI Contract: `course`

Run as `uv run course <command>` from the repo root. Output is JSON on stdout (for Claude) plus a
one-line Arabic summary on stderr. Exit code 0 = success, 1 = validation error, 2 = Mac/OBS
unreachable.

| Command | Arguments | Result |
|---|---|---|
| `add` | `--name TEXT --start ISO --link URL [--end ISO]` | `{"id", "name", "start", "end", "steps": {step: at}}`; refuses overlap with another course with the reason (exit 1, `{"error":"overlap","with":id}`) and start < now+21 min warns (`"warning":"late"`) |
| `list` | `[--all]` | upcoming (or all) courses without links |
| `cancel` | `ID` | allowed only before `recording` |
| `reschedule` | `ID --start ISO [--end ISO]` | recomputes steps |
| `set-reminder` | `ID EVENT_ID` | stores the Reminder bot event id |
| `telegram-init` | — | after the user sends `/start` to the bot, reads `getUpdates` and prints the chat id to put in `.env` |
| `status` | — | daemon alive, Mac readiness, OBS connection, current recording |
| `setup-check` | — | each Mac prerequisite pass/fail with the Arabic fix step (`docs/mac-setup.ar.md` anchor) |
| `dryrun` | `--link URL [--minutes N=3]` | schedules a dry-run course starting in ~2 min, waits, returns verification report |

Links are accepted on input but never printed back.
