# Implementation Plan: Reminder-Bot Intake

**Branch**: `002-reminder-intake` | **Date**: | **Spec**: [spec.md](spec.md)

## Summary

The existing daemon (feature 001) gains a sync step every 2 minutes: it calls the Reminder bot's
MCP endpoint over HTTP (`upcoming_events`, structured content), keeps occurrences in category
«الدورات» within the next 7 days, and creates / reschedules / cancels courses keyed by
`(event id, occurrence date)`. Courses may lack a link; the daemon asks for it on the recording
bot at S−60 and S−25, accepts it from the reminder notes or as a Telegram reply, and holds the
open/record steps until a link exists (up to S+10).

## Technical Context

**Language/Version**: Python ≥3.12 (same package)
**Primary Dependencies**: none new — stdlib `urllib` for MCP JSON-RPC over streamable HTTP (SSE
`data:` lines), existing Telegram module.
**Storage**: `data/courses.json` (new Course fields); `data/intake.json` for sync bookkeeping
(last success, notified overlaps).
**Testing**: pytest with fake Reminder payloads; live read-only probe of the Reminder endpoint.
**Target Platform / Project Type**: unchanged (daemon + CLI on the server).
**Constraints**: never modify the Reminder project; never echo links (FR-108); `REMINDER_MCP_URL`
lives in `.env`.

## Constitution Check

| Principle | Status |
|---|---|
| I. Never Miss a Lecture | Missing-link asks + late-link catch-up; sync failure alert (FR-109) — PASS |
| II. Meeting Only | Unchanged recording path — PASS |
| III. Private by Default (v2.1.0 exception) | Link read from the user's own reminder notes; never repeated in our messages/logs — PASS |
| IV. Simplicity | One new module (`reminder.py`) + pure `intake.py`; no new dependency — PASS |
| V. Verified End-to-End | Quickstart adds a reminder-driven run — PASS |
| VI. Isolation | Read-only use of Reminder MCP; category created through its own `create_category` tool — PASS |

## Project Structure

```text
src/course_recorder/
├── reminder.py   # MCP client: upcoming(), categories(), create_category()
├── intake.py     # pure: parse_notes(), plan_sync(items, courses, now) -> actions
├── daemon.py     # + sync every 2 min, link asks, Telegram replies with links
├── store.py      # + source, occurrence_date; link may be ""
├── schedule.py   # + hold open/record while link missing (≤ S+10); link_ask steps
└── telegram.py   # send() returns message_id; poll() also returns text replies
tests/test_intake.py
```

**Structure Decision**: extend the 001 package; no new service.

## Complexity Tracking

None.
