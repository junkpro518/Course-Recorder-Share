# Implementation Plan: HelpServer Records in 10-Minute Parts

**Branch**: `005-helpserver-parts` | **Date**: | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/005-helpserver-parts/spec.md`

## Summary

HelpServer's ffmpeg writes the recording as 10-minute pieces (ffmpeg segment muxer, keyframe
forced on every boundary, one list file per recording run that names each piece once it is
closed). Every 30-second HelpServer watch, the VPS starts or checks one background copy of the
oldest closed piece into the course's local parts folder (size checked), records each copied name
in the course, and only then deletes it on HelpServer. At the end the open piece is closed (SIGINT
as today), the rest is copied, and all local pieces are joined losslessly with the existing concat
join. A Mac takeover puts the copied pieces before the Mac's part, as spec 003 does now.

## Technical Context

**Language/Version**: Python ≥3.12 on the VPS (existing); shell on HelpServer.

**Primary Dependencies**: none new (ffmpeg's segment muxer is built in).

**Storage**: `data/courses.json`: `steps["server_copied"]` (copied piece names, ordered).
Local copies in `recordings/.parts/<id>/` (existing folder).

**Testing**: pytest with HelpServer calls faked (existing pattern in `tests/test_server.py`).

**Target Platform**: VPS (systemd user service) + HelpServer (Debian, ffmpeg).

**Project Type**: single project (CLI + daemon).

**Performance Goals**: one copy of ≤ ~250 MB per 10 minutes over Tailscale; well under 2 minutes.

**Constraints**: never stop or pause ffmpeg for copying; never delete before a size match; never
restart the daemon during a course.

**Scale/Scope**: a 2-hour course = 12 pieces.

## Constitution Check

| Principle | Status |
|-----------|--------|
| I. Never Miss a Lecture | ✅ the feature limits a HelpServer failure loss to ≤ one piece |
| II. Meeting Only | ✅ unchanged capture (page picture + meeting audio) |
| III. Private by Default | ✅ pieces only move HelpServer → VPS over SSH; nothing logged but names |
| IV. Simplicity | ✅ ffmpeg's own segment muxer + existing pull/join; no new dependency |
| V. Verified End-to-End | ✅ HelpServer dry run of ≥ 25 minutes before relying on it |
| VI. Isolation | ✅ only this project changes |

Post-design re-check: unchanged, no violations.

## Project Structure

### Documentation (this feature)

```text
specs/005-helpserver-parts/
├── plan.md  research.md  data-model.md  quickstart.md
├── contracts/helper.md
├── checklists/requirements.md
└── tasks.md
```

### Source Code (repository root)

```text
src/course_recorder/
├── config.py   # CHANGED: PIECE_SECONDS = 600, PIECE_COPY_ALERT = 30 min
├── helper.py   # CHANGED: record() writes pieces + list file; closed() lists closed pieces;
│               #          remove(path) deletes one piece; parts() returns all remaining pieces
└── daemon.py   # CHANGED: srv_copy() in the HelpServer watch; try_pull()/to_mac() use copied
                #          pieces first; one alert if a piece waits 30 minutes
tests/test_server.py  # CHANGED: piece copy, delete-after-verify, restart safety, takeover order
```

**Structure Decision**: existing single project; no new modules.

## Complexity Tracking

None.
