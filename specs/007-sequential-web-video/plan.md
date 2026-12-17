# Implementation Plan: Record Web Videos One After Another

**Branch**: `007-sequential-web-video` | **Date**: | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/007-sequential-web-video/spec.md`

## Summary

A new on-demand job, a **sequence**, owned by the daemon (so it survives this Claude session). The
user gives a page address to the Claude session (`course web <url> [--limit N] [--recorder mac|server]`);
the CLI writes a sequence record and the daemon runs it one video at a time:

1. Open the page in the recorder's own browser (HelpServer Chromium, or the Mac's private Chrome
   with the profile the user signs in to), find the main `<video>`, start it.
2. Make the video fill the screen (the player's own full-screen, same real key press already used
   for YouTube) so a capture of that browser window shows **only the video**: HelpServer's Xvfb
   screen is the browser; on the Mac, OBS captures the Chrome window.
3. Record with the existing recorder code (10-minute pieces on HelpServer; OBS on the Mac).
4. End is read from the video itself (`ended`, or the player loading the next source), never a timer.
5. Stop, join, name the file by the video's title, run the quality gate, archive like a course.
6. Find the next video from the page (next control → autoplay → list order), repeat.
7. Sign-in page → Telegram message + wait with reminders every 30 minutes; the user presses
   «سجّلت دخولي». Nothing is ever typed into a page.

Almost everything below the page-driving layer already exists (recording, joining, verifying,
archiving, destination question, Telegram). New code is: page driver, sequence state machine,
stronger quality gate, title naming, the CLI command and the bot buttons.

## Technical Context

**Language/Version**: Python ≥3.12 (existing).

**Primary Dependencies**: none new. DevTools over the existing SSH tunnel (`websocket-client`),
`obsws-python`, `ffmpeg`/`ffprobe` (already installed on both machines: `blackdetect`, `freezedetect`,
`volumedetect` filters are built in).

**Storage**: `data/sequences.json` (new, same flock pattern as `store.py`): one record per
sequence. Recordings and parts use the existing `recordings/` and `recordings/.parts/<id>/`.

**Testing**: pytest with browser/HelpServer/OBS faked (existing pattern in `tests/`); plus a real
dry run on a public page before real use (constitution V).

**Target Platform**: VPS (daemon, systemd user service) + HelpServer (Chromium, ffmpeg) + Mac (Chrome, OBS).

**Project Type**: single project (CLI + daemon).

**Performance Goals**: next video starts within 60 s of the previous end (SC/US2); stop within 30 s (SC-009).

**Constraints**: link never logged/printed/sent (FR-014); no credentials entered (FR-010); never
take a recorder from a scheduled course (FR-013); never restart the daemon during a recording.

**Scale/Scope**: one sequence at a time; tens of videos; each recorded in real time.

## Constitution Check

*GATE: pass before research; re-checked after design.*

| Principle | Status |
|---|---|
| I Reliability / never lose a recording | Pass. Each video is a saved, verified file before the next starts (FR-016); pieces survive restarts like courses. |
| II Meeting-only scope (amended 5.0.0: «a web page the user named») | Pass. Only the named page; mic never captured; HelpServer holds no sign-in. |
| III Privacy | Pass. Address kept private (`repr=False`, tunnel only, never in logs/Telegram); recordings not published; the MCP rule (006) is out of scope here. |
| IV Spec first | Pass. Spec, clarify, plan done; tasks next. |
| V Dry run before real use | **Gate, passed (T013, T024, T032)**: HelpServer — public 5 s clip, two clips in page order with a «next» button, stop during a clip; Mac — sign-in wait (the user pressed the button), then a 10 s clip recorded as the Chrome window alone with the browser's tab strip and address bar cut off. Quality «ممتازة» on each; no address in logs. Still to run for real: T035, T036. |
| VI Simplicity | Pass. Reuses recording/verify/archive; one new file for the driver, one for the sequence. |

No violations to justify.

### Assumptions added during implementation

- `webrec.py` (recorder adapters for a sequence: HelpServer and Mac behind one `Router`) is an extra module beyond the two named above; it keeps `sequence.py` free of recorder details and testable with fakes (Constitution VI).
- The NAS copy of each clip is tried once, right after the quality check; a failed copy is told to the user («نسخة الـ NAS ما انحفظت») and the file stays in the recordings folder. No retry loop (unlike courses).
- The destination question is asked once after the last clip and is not asked again after 24 hours.
- On the Mac the video fills its own normal window, never full screen; OBS captures that window and the browser's bars are cut off the picture. Full screen is used only on HelpServer's virtual screen.
- Recording starts a little before the video plays and stops a little after it ends; the quality check allows that slack at the start and end of a file (see spec Assumptions).

## Project Structure

### Documentation (this feature)

```text
specs/007-sequential-web-video/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── cli-and-bot.md
├── checklists/requirements.md
└── tasks.md            # /speckit-tasks
```

### Source Code (repository root)

```text
src/course_recorder/
├── webvideo.py     # NEW: page driver (find video, play, fullscreen, read state/title/duration,
│                   #      find next, detect sign-in) over DevTools; pure JS strings + thin calls
├── sequence.py     # NEW: Sequence/Clip records + store (data/sequences.json) + state machine step
├── quality.py      # NEW: quality gate (duration, black/frozen, audio level, size) on a file
├── cli.py          # + `course web` / `course web-status` / `course web-stop`
├── daemon.py       # + tick() advances the running sequence; bot buttons (signed-in, stop, redo)
├── webjoin.py      # reuse _page/_evaluate/_call; navigate() already sends the address by tunnel
├── helper.py       # reuse start/record/stop/parts/pull/archive
└── obs.py          # reuse window capture for the Mac
tests/
├── test_webvideo.py   # JS-result handling, title/next logic with fake pages
├── test_sequence.py   # state machine: next, loop stop, limit, sign-in wait, course priority
└── test_quality.py    # synthetic ffmpeg files: black stretch, silence, short file
```

**Structure Decision**: single project; three new modules so `daemon.py` (already 1474 lines)
only gains the glue.

## Phase 0/1 outputs

research.md (decisions), data-model.md, contracts/cli-and-bot.md, quickstart.md — see this folder.
