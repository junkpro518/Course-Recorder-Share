# Implementation Plan: HelpServer Recorder (primary) with Mac Fallback

**Branch**: `003-server-recording-fallback` | **Date**: | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/003-server-recording-fallback/spec.md`

## Summary

Every course is recorded by **HelpServer** (Linux, `ssh recorder`); the Mac's
existing flow (Zoom app + OBS) becomes the fallback when HelpServer is not ready, cannot get in,
or drops mid-course. The VPS stays the brain. Over SSH it starts a virtual screen (Xvfb
1920x1080), a private PipeWire/Pulse null sink and a full (non-headless) Chromium that presents as
an ordinary computer (Arabic, Asia/Riyadh, normal screen), with a localhost DevTools port reached
through an SSH tunnel; `webjoin.py`'s page scripts drive the web client; ffmpeg on HelpServer
records the screen plus the sink's monitor. On a real end the VPS stops ffmpeg, pulls the file into
`recordings/`, deletes it on HelpServer, verifies, archives it on the NAS (streamed through
HelpServer's NAS key, nothing stored on its disk), and asks «وين أحفظه؟».

## Technical Context

**Language/Version**: Python ≥3.12 on the VPS (existing). HelpServer runs no Python: shell only.

**Primary Dependencies**: existing (obsws-python, websocket-client); HelpServer packages
: chromium, xvfb, ffmpeg,
pulseaudio-utils (pactl over the existing pipewire-pulse).

**Storage**: `data/courses.json` gains `recorder`; parts on HelpServer under
`~/course-recorder/<course id>/` until pulled; final file in `recordings/`.

**Testing**: pytest; HelpServer calls faked like Mac calls (`helper.run` raises in tests).

**Target Platform**: VPS (Ubuntu, systemd user service) + HelpServer (Debian 13 x86_64, no GUI).

**Project Type**: single project (CLI + daemon).

**Performance Goals**: one 1080p meeting at 15 fps, ~1.5 GB/hour; Chromium + ffmpeg < 2 GB RAM.

**Constraints**: one recording per machine at a time; HelpServer disk is a weak HDD → files leave
it right after the course; availability check (5 s) before every server step; the VPS never records.

**Scale/Scope**: a handful of courses per week.

## Constitution Check

| Principle | Status |
|-----------|--------|
| I. Never Miss a Lecture | ✅ the feature exists for this; every server step verifies and alerts |
| II. Meeting Only (4.0.0) | ✅ server file = meeting page picture + meeting audio; no mic device; guest, mic/cam off |
| III. Private by Default | ✅ link only passed in the SSH command's stdin, never logged; file stays on HelpServer→VPS |
| IV. Simplicity | ✅ shell on HelpServer; reuses webjoin page scripts, join/verify, Telegram flow |
| V. Verified End-to-End | ✅ `course dryrun --server` before any real course relies on it |
| VI. Isolation | ✅ nothing in other projects changes; HelpServer packages installed by its own session |
| Ops: HelpServer primary, Mac fallback, VPS never records | ✅ routing in daemon steps |
| III: NAS archive | ✅ the user's own NAS, via a limited key created by HelpServer's session |

Post-design re-check: unchanged, no violations.

## Project Structure

### Documentation (this feature)

```text
specs/003-server-recording-fallback/
├── plan.md  research.md  data-model.md  quickstart.md
├── contracts/cli.md  contracts/helper.md
├── checklists/requirements.md
└── tasks.md
```

### Source Code (repository root)

```text
src/course_recorder/
├── helper.py      # NEW: HelpServer control — available, start (Xvfb+sink+Chromium), record,
│                  #      stop, snapshot, list/pull/delete parts, cleanup
├── webjoin.py     # CHANGED: _evaluate/join/state/leave take a target (Mac default | helper)
├── daemon.py      # CHANGED: recorder routing (server default), Mac takeover on HelpServer
│                  #      failure (check/join/drop), two-source join, pull/delete, NAS archive
├── intake.py      # CHANGED: overlap with a HelpServer course → assign the Mac when free
├── cli.py         # CHANGED: add --server, dryrun --server, list/status show recorder
├── store.py       # CHANGED: Course.recorder
└── schedule.py    # CHANGED: per-recorder overlap (one course per machine at a time)
tests/  test_helper.py (new), test_daemon.py, test_intake.py, test_cli.py
```

**Structure Decision**: single project; one new module for the new host, mirroring `mac.py`.

## Complexity Tracking

None.
