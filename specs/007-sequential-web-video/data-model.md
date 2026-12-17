# Data Model: Record Web Videos One After Another

Stored in `data/sequences.json` (gitignored, flock-protected like `data/courses.json`).

## Sequence

| Field | Type | Notes |
|---|---|---|
| id | str (8 hex) | |
| url | str, `repr=False` | the page the user named; never logged/sent |
| recorder | `server` \| `mac` | chosen at start; Mac when sign-in is needed |
| limit | int \| None | max clips; None = until the page has no next |
| state | see below | |
| stop_requested | bool | set by button/`web-stop` |
| clips | list[Clip] | in recording order |
| created_at / ended_at | datetime | Asia/Riyadh |
| signin_since / signin_reminded_at | datetime \| None | Sign-in wait |
| summary | dict \| None | counts, failed, total seconds, reason it ended |

### State transitions

```
queued → opening → recording ⇄ (finishing → next) → ended
                 ↘ waiting_signin ↗            ↘ stopped (user) / ended_for_course / failed
```

- `opening`: page opened, looking for the video.
- `waiting_signin`: sign-in page seen; no give-up time; reminders every 30 min.
- `recording`: current clip being captured.
- `finishing`: clip ended; stop, join, name, verify, archive.
- terminal: `ended` (no next / limit), `stopped` (user), `ended_for_course` (FR-013), `failed` (nothing could be recorded).

## Clip

| Field | Type | Notes |
|---|---|---|
| order | int | 1-based |
| title | str | from the page; may be empty → fallback name |
| page | str, `repr=False` | the clip's own page address (loop guard) |
| file | str \| None | final name in `recordings/` |
| expected_s | float \| None | the video's own length from the page |
| duration_s | float \| None | recorded file length |
| quality | `{ok, problems[], measures}` \| None | from `quality.check` |
| partial | bool | stopped by the user or cut by a failure |
| started_at / ended_at | datetime | |

## Rules

- A clip's `page` already present in the sequence ends it (loop guard).
- Names: `safe_name(title)` + date; a clash gets a number via `unique_name` (never overwritten).
- A failed quality check keeps the file and sets `quality.ok = false`; a re-record is a new Sequence
  with `limit=1` for that page (asked by the user).
