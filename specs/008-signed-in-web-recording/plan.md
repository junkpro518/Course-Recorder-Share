# Implementation Plan: Record Signed-In Website Videos on HelpServer

**Branch**: `008-signed-in-web-recording` | **Date**: | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/008-signed-in-web-recording/spec.md`

## Summary

Web-video sequences (feature 007) on HelpServer will run in the **same saved browser data the user signed in with** through HelpServer's screen sharing (`hs-screen`, built by HelpServer's own session), instead of the wiped private profile. Courses keep priority: starting a course or a sequence first closes `hs-screen` (its `stop` only touches its own processes), and `ready()` no longer counts `hs-screen`'s virtual screen as «taken». A project command opens the sign-in browser only when it is safe. A sign-in page met on HelpServer no longer moves the sequence to the Mac: it frees the screen, waits, and resumes (analysis fix). A sequence also gets **program folders** (one folder per program, local and NAS) and **non-video lessons are skipped**; per-video progress is shown on demand and a line is sent at each video's start and end. A constitution amendment (6.0.0) allows the *user* to sign in to website accounts on HelpServer; the system still never types a credential.

## Technical Context

**Language/Version**: Python 3.12 (existing project, `uv run`)

**Primary Dependencies**: no new ones; reuse `helper.py`, `webvideo.py`, `sequence.py`, `cli.py`, `daemon.py`, `quality.py`

**Storage**: `data/sequences.json` (add fields); the saved sign-in lives only on HelpServer in `~/.local/share/hs-screen-profile` (mode 700, owned by the HelpServer user)

**Testing**: `uv run pytest` (259 existing tests must still pass); live check on HelpServer (dry run, constitution V)

**Target Platform**: VPS (brain) controlling HelpServer (Debian, Xvfb :99, Chromium) over SSH/Tailscale; the Mac stays the fallback

**Project Type**: CLI + daemon (existing)

**Performance Goals**: sign-in browser closed within 60 s of a course readiness or sequence start (SC-007); no extra steps for the user after sign-in (SC-001)

**Constraints**: never modify HelpServer's tools (`hs-screen`, its scripts) — constitution VI; never enter a credential; never print the page address; courses outrank sequences outrank the sign-in browser

**Scale/Scope**: one site with several programs, one sequence at a time

## Constitution Check

*GATE: passed with one required amendment (task T001 of this plan).*

- I Never Miss a Lecture: PASS, strengthened — `start()` closes the sign-in browser, `ready()` stops reporting «display» for `hs-screen`'s screen (FR-007, FR-009).
- II Meeting and Stream Only: **needs amendment**. Text says HelpServer «MUST NOT enter any credential … on any page» and the Operating Constraints say «HelpServer never signs in to a meeting account». The system still never enters anything; the new text lets the **user** sign in to **website** accounts he named, by his own hands, on HelpServer; meeting accounts stay out. MAJOR change (a MUST NOT is relaxed): 5.0.0 → 6.0.0, user decision (recorded in 007's Assumptions) and confirmed («كمل الى النهاية»). The amendment is done through `/speckit-constitution` before any code.
- III Private by Default: PASS with a new sentence — the saved sign-in stays on HelpServer, never copied, logged or sent (FR-003).
- IV Simplicity: PASS — no new dependency; one new profile argument, one new CLI command, one folder field.
- V Verified End-to-End: PASS — a live dry run on HelpServer with the saved sign-in is a task (quickstart.md).
- VI Isolation: PASS — `hs-screen` is called, never edited; the profile directory is read by the browser and deleted only by the user's own `web-forget` (a path guard, as 007 does for the Mac).

Re-check after design: unchanged.

## Project Structure

### Documentation (this feature)

```text
specs/008-signed-in-web-recording/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/cli-and-bot.md
└── tasks.md          # /speckit-tasks
```

### Source Code (repository root)

```text
src/course_recorder/
├── helper.py      # start(persistent), close_signin(), ready() treats hs-screen's screen as free, forget_signin()
├── webvideo.py    # helper launch uses the saved profile; session-restore guard; program title probe
├── sequence.py    # Clip.program, program queue, skip non-video lessons, folder naming, progress line
├── cli.py         # `signin` / `signin-stop` commands; `web-forget` also clears HelpServer; `web --programs`
├── daemon.py      # tells the user when it closed the sign-in browser
└── config.py      # HELPER_SIGNIN_PROFILE, HELPER_SIGNIN_TOOL, SIGNIN_GUARD_MIN = 60
tests/
├── test_helper.py            # (new cases) close, ready, persistent flags
├── test_sequence.py          # (new cases) program folders, skip non-video, progress
└── test_cli.py               # (new cases) signin refusals, forget
docs/ , CLAUDE.md , AGENTS.md  # kept in sync
```

**Structure Decision**: the existing single project; no new modules.

## Complexity Tracking

No violations except the constitution amendment above (justified: it is the user's decision and the only way to record signed-in sites on the primary recorder).
