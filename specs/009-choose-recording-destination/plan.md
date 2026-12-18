# Implementation Plan: Choose Where Recordings Are Kept

**Branch**: `009-choose-recording-destination` | **Date**: 2026-12-18 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/009-choose-recording-destination/spec.md`

## Summary

Today every finished recording goes to a NAS over SFTP and web recording refuses to work without one. This feature adds a small destination layer with three kinds: `local` (a folder on the recording machine, no upload), `rclone` (any cloud or remote that the standard `rclone` tool can reach, configured once by the person), and `nas` (today's SFTP path, unchanged). One setting chooses the kind; a second setting says whether the copy on the recording machine is kept or deleted after a verified upload. Size verification stays mandatory before anything is deleted. A setup guide for an AI assistant asks the person the two questions and writes the settings.

## Technical Context

**Language/Version**: Python 3.12 (existing project), shell commands run on the recording machine through the existing SSH helper.

**Primary Dependencies**: no new Python packages. `rclone` is an optional external command-line tool installed on the recording machine only when the person picks the rclone destination.

**Storage**: files on the recording machine (local destination), the person's rclone remote, or the NAS. Settings live in `.env`.

**Testing**: pytest (existing suite of 313 tests must keep passing); new tests use a fake command runner, no real cloud, no real NAS.

**Target Platform**: Linux coordinating server and Linux recording machine (existing). Windows via WSL2 as already documented.

**Project Type**: single Python project (CLI + daemon).

**Performance Goals**: no added work during a recording; uploads run in the existing background worker, one at a time, at low priority on the recording machine.

**Constraints**: never overwrite a file; never delete before a verified size match; never print or log meeting links, page addresses, passcodes or cloud credentials; the private original project is not touched.

**Scale/Scope**: one destination per installation; per-program sub-folders preserved at every destination.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Result |
|-----------|--------|
| I. Never Miss a Lecture | Pass. A failed or missing destination never stops or discards a recording; local copy is kept and the person is alerted. |
| II. Meeting and Stream Only | Pass. No change to what is recorded. |
| III. Private by Default | **Needs amendment.** It says recordings must not be uploaded outside the person's own machines and NAS. A cloud upload through rclone is the person's own storage chosen on purpose, but it is outside that list. The shared edition's constitution is amended (version bump, task in tasks.md) so that a destination the person explicitly chose at setup is allowed. Secrets still never enter code, logs or git; rclone credentials stay in rclone's own configuration on the recording machine. |
| IV. Simplicity | Pass with note. One small module, no new Python dependency, reuse of the existing SSH helper. rclone is used instead of one integration per cloud service. |
| V. Verified End-to-End | Pass. Size comparison is required for every uploaded file. Any change to the recording path repeats the dry run (task in tasks.md). |
| VI. Isolation | Pass. Only the shared edition changes. |

Post-design re-check: same result; the only gate action is the Principle III amendment.

## Project Structure

### Documentation (this feature)

```text
specs/009-choose-recording-destination/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── destination-settings.md
├── checklists/requirements.md
└── tasks.md             # created by /speckit-tasks
```

### Source Code (repository root)

```text
src/course_recorder/
├── destination.py       # NEW: kind(), label(), names(), store_remote(), store_local(), keep_local(), check()
├── config.py            # settings names and defaults
├── helper.py            # unchanged NAS functions stay; small shared helpers reused
├── webrec.py            # use destination instead of NAS-only calls
├── daemon.py            # course archive step uses destination
├── sequence.py          # messages name the real destination
└── cli.py               # setup-check reports the chosen destination

tests/
└── test_destination.py  # NEW

docs/setup-with-ai.ar.md # NEW: AI-assisted setup guide
README.md                # destinations section (replaces "NAS required")
.env.example             # new settings
```

**Structure Decision**: one new module that hides the three kinds behind four functions, so callers stop asking "is there a NAS?" and ask "store this file". The NAS code is moved behind it without changing its behavior.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Constitution III amendment | Cloud upload was asked for by the person | Without it the feature breaks a MUST rule |
