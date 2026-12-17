# Implementation Plan: Course Audio Recorder

**Branch**: `001-course-audio-recorder` | **Date**: | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/001-course-audio-recorder/spec.md`

## Summary

A small Python daemon on the server (systemd user service) owns the course schedule. At each
course's fire times it drives the Mac over Tailscale: SSH for checks, keep-awake, opening the
meeting link, and pulling the finished file; obs-websocket for configuring and running the OBS
recording (meeting-window video + Zoom/Chrome application audio, no mic, no desktop audio). A dedicated
Telegram bot sends alerts and the stop/continue buttons, read back by long polling. A CLI is the
only interface Claude uses; a Claude skill (`.claude/skills/course-recorder/SKILL.md`) turns an
announcement into a confirmed `course add` call and a Reminder-bot event.

## Technical Context

**Language/Version**: Python ≥3.12 (server; `uv` currently resolves 3.13)

**Primary Dependencies**: `obsws-python` (obs-websocket v5 client). Everything else is stdlib
(`urllib` for Telegram Bot API, `subprocess` for `ssh`/`rsync`, `json`, `zoneinfo`). Server tools
already installed: `ssh`, `rsync`, `ffmpeg`/`ffprobe`.

**Storage**: `data/courses.json` (atomic write-then-rename); recordings in `recordings/`. Both
git-ignored.

**Testing**: `pytest` for pure logic (link parsing, step timing, state transitions, file naming);
end-to-end dry run against the real Mac (quickstart.md) for everything that touches OBS/Zoom.

**Target Platform**: Server: Linux (Ubuntu, systemd user session with linger). Mac: macOS 27.0.1,
OBS 32.2.2, Zoom desktop, Google Chrome.

**Project Type**: CLI + background daemon

**Performance Goals**: Each step fires within 30 s of its scheduled time; alerts sent within 1 min.

**Constraints**: Tailscale-only traffic; no public ports; one recording at a time; secrets only in
`.env` (chmod 600).

**Scale/Scope**: One user, a few courses per week.

## Constitution Check

| Principle | Gate | Status |
|---|---|---|
| I. Never Miss a Lecture | Readiness check runs on the always-on server; every step verifies its result and alerts on failure; missed steps are caught up after a daemon restart | PASS |
| II. Meeting Only | OBS scene = meeting-window capture + application audio (Zoom, Chrome) only; global Desktop/Mic audio disabled; dry run checks for leaks | PASS |
| III. Private by Default | Links stored only in `data/courses.json` (git-ignored); recordings only on Mac + server; Telegram messages never contain the link; callbacks accepted only from the configured chat id | PASS |
| IV. Simplicity | One dependency; single daemon + CLI; no web UI, no database | PASS |
| V. Verified End-to-End | `course dryrun` + quickstart.md gate before first real course | PASS |
| VI. Isolation | Reminder bot used only via its MCP `create_event`; no edits outside this repo | PASS |

Post-design re-check: PASS (no new violations from research/data model).

## Project Structure

### Documentation (this feature)

```text
specs/001-course-audio-recorder/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── cli.md
│   └── telegram.md
└── tasks.md            # /speckit-tasks
```

### Source Code (repository root)

```text
src/course_recorder/
├── __init__.py
├── config.py      # .env loading, constants (Mac host, paths, offsets)
├── store.py       # courses.json load/save, Course model, state transitions
├── schedule.py    # fire-time computation, due-step selection, catch-up rules
├── links.py       # Zoom link parsing → zoommtg:// and web-client URLs
├── mac.py         # SSH helpers: reachable, unlocked, free space, caffeinate, open, in-meeting, pull
├── obs.py         # obs-websocket: ensure scene/sources, start/stop, status
├── telegram.py    # sendMessage, inline buttons, getUpdates long polling
├── daemon.py      # main loop: due steps + Telegram callbacks
└── cli.py         # course add|list|cancel|reschedule|status|dryrun|setup-check
tests/
├── test_links.py
├── test_schedule.py
└── test_store.py
deploy/
└── course-recorder.service   # systemd user unit
.claude/skills/course-recorder/SKILL.md
docs/mac-setup.ar.md           # Arabic setup steps for the user
data/        (git-ignored)
recordings/  (git-ignored)
```

**Structure Decision**: Single Python package with a CLI and a daemon entry point; systemd user
service (not Docker) because the daemon needs the user's SSH key and Tailscale host networking and
serves no web traffic, so the docker-compose/traefik template does not apply.

## Complexity Tracking

No constitution violations to justify.
