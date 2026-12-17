# Data Model: Course Audio Recorder

Stored in `data/courses.json` as `{"courses": [Course, ...]}`; written atomically.

## Course

| Field | Type | Rules |
|---|---|---|
| `id` | string | short unique id (8 hex chars) |
| `name` | string | 1–80 chars; used in file names after replacing `/` and control chars |
| `start` | ISO-8601 datetime with offset | required; stored in Asia/Riyadh unless given otherwise |
| `end` | ISO-8601 datetime or null | must be after `start` when present |
| `link` | string | required; never logged or sent to Telegram |
| `dry_run` | bool | dry-run courses use compressed offsets (see quickstart) |
| `status` | enum | see transitions |
| `steps` | map step → `{at, done_at, ok, error}` | `check`, `open`, `record`, `stop` (plus recurring `health`, `ask`) |
| `next_ask_at` | datetime or null | only when `end` is null |
| `recording` | object or null | `{mac_path, server_path, duration_s, verified, problems[]}` |
| `joined_via` | enum `zoom`/`browser` | starts `zoom`; set to `browser` after the one automatic rejoin |
| `admitted` | bool | seen inside the meeting at least once (FR-019) |
| `lost_since` | datetime or null | first moment outside the meeting; >5 min → stop and save (FR-015) |
| `silent_checks` | int | consecutive health checks without meeting audio (FR-022) |
| `late_notified` | bool | the one-time "running late" notice was sent (FR-007) |
| `reminder_event_id` | string or null | id from Reminder MCP `create_event` |

## Fire times (from `start` S and `end` E)

| Step | Time |
|---|---|
| `check` | S − 20 min (retries every 2 min until S − 5 on failure) |
| `open` | S − 10 min |
| `record` | S − 5 min |
| `health` | every 10 min while recording (FR-022) |
| `late notice` | once, at the first health check after E (if E is set and meeting still running) |
| `ask` | S + 60 min, then every 10 min (only if E is null), with snapshot |
| `stop` | when the meeting has actually ended (Zoom "ended" message or no rejoin within 5 min), or on user "stop" |
| `meeting watch` | every 30 s while `recording` (in-meeting + Zoom message classification) |

Catch-up rule: a step whose time passed while the daemon was down runs immediately, as long as
the course is still before its stop time; `open` and `record` are never skipped.

## Status transitions

```text
scheduled → checking → ready → opening → recording → stopping → saved
     │          │          │        │          │           │
     └──────────┴──────────┴────────┴──────────┴───────────┴─→ failed (alert sent; recording kept if any)
scheduled → cancelled   (CLI cancel; only before recording)
```

`checking → checking` on retry; `failed` at check stage returns to `ready` if a later retry passes.
At most one course may be in `opening`/`recording`/`stopping` at a time.
