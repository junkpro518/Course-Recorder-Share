# Tasks: Choose Where Recordings Are Kept

**Input**: Design documents from `/specs/009-choose-recording-destination/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/destination-settings.md

Format: `- [ ] T### [P?] [US?] Description with file path`. All paths are in the shared edition repo.

## Phase 1: Setup

- [X] T001 Amend Principle III in `.specify/memory/constitution.md` (version bump, Last Amended 2026-12-18): a destination the person explicitly chose at setup (folder on the recording machine, or cloud through rclone) is allowed; secrets still never in code, logs or git; keep the rest of the wording.
- [X] T002 [P] Add the settings `RECORDING_DESTINATION`, `LOCAL_DIR`, `RCLONE_REMOTE`, `KEEP_LOCAL_COPY` with comments to `.env.example` and a default for the local folder in `src/course_recorder/config.py`.

## Phase 2: Foundational (blocks all stories)

- [X] T003 [P] Write tests for `kind()`, default rules (NAS set → `nas`, else `local`), `label()` and `keep_local()` (default `delete` for `nas`, `keep` otherwise; `delete` ignored for `local`) in `tests/test_destination.py`.
- [X] T004 Create `src/course_recorder/destination.py` with `kind()`, `label()`, `keep_local()` and a `check()` skeleton per `contracts/destination-settings.md`; make T003 pass.

## Phase 3: User Story 1 - Keep recordings only on the recording machine (P1)

**Goal**: with no NAS and no cloud, every recording is saved and reported as saved.
**Independent test**: no NAS settings; a fake-runner web clip ends in the local folder, `archived` true, no warning.

- [X] T005 [P] [US1] Tests in `tests/test_destination.py`: `store_remote` for `local` moves the file into `LOCAL_DIR/<rel>` never overwriting (a taken name gets a number), `names()` lists the folder, an unwritable folder returns False and keeps the file.
- [X] T006 [US1] Implement `names()` and `store_remote()` for `local` in `src/course_recorder/destination.py` (commands run on the recording machine through `helper.run`).
- [X] T007 [US1] Implement `store_local()` for `local` (course files already in `recordings/`: verified no-op returning True) in `src/course_recorder/destination.py`.
- [X] T008 [US1] In `src/course_recorder/webrec.py` replace `helper.nas_names` / `helper.archive_remote` / `helper.archive` calls with `destination.names` / `destination.store_remote` / `destination.store_local`; keep the Mac path and helper path behavior for `nas` identical.
- [X] T009 [US1] In `src/course_recorder/daemon.py` `archive()` use `destination.store_local`; the give-up message names `destination.label()`.
- [X] T010 [P] [US1] In `src/course_recorder/sequence.py` `_apply_result` use the destination label in the "not saved" warning instead of the fixed NAS text; add/adjust the test in `tests/test_sequence.py`.
- [X] T011 [US1] In `src/course_recorder/cli.py` setup-check replace "NAS archive configured" with a destination item using `destination.check()`; adjust `tests/test_cli.py`.

## Phase 4: User Story 2 - Upload through rclone (P2)

**Goal**: the same flow with any rclone remote, verified by size.
**Independent test**: a fake runner standing in for rclone returns matching sizes → archived true; mismatch → False, file kept.

- [X] T012 [P] [US2] Tests in `tests/test_destination.py`: rclone `names()` parses `lsjson`, `store_remote` runs `copyto` then compares size, mismatch or error returns False, never overwrites, no credential or link appears in any command output or log record.
- [X] T013 [US2] Implement `names()` / `store_remote()` / `store_local()` for `rclone` (copy from the recording machine; the server-side file is streamed through the helper with `rclone rcat`) in `src/course_recorder/destination.py`.
- [X] T014 [US2] Extend `check()` for `rclone` (command present on the recording machine, `RCLONE_REMOTE` set and reachable) with plain-language reasons; tests in `tests/test_destination.py`.

## Phase 5: User Story 3 - Local-copy policy (P2)

**Goal**: delete or keep the recording-machine copy after a verified store, as set at setup.
**Independent test**: delete policy + verified store removes the work copy; unverified keeps it.

- [X] T015 [P] [US3] Tests in `tests/test_webrec.py`: delete only when quality ok AND stored AND policy delete; keep policy leaves the file in `LOCAL_DIR`; failed store keeps the file; `local` kind never deletes.
- [X] T016 [US3] In the `finalize` of `src/course_recorder/webrec.py` apply `destination.keep_local()`: when keeping, move the final file to `LOCAL_DIR/<rel>` before the work folder is removed; when deleting, remove the work folder only after a verified store (existing NAS behavior preserved).

## Phase 6: User Story 4 - Guided setup (P3)

**Goal**: a newcomer can choose and verify a destination with an AI assistant.
**Independent test**: the guide lists the two questions and the exact settings; the setup check reports the destination.

- [X] T017 [P] [US4] Write `docs/setup-with-ai.ar.md`: a short Arabic procedure for an AI assistant: ask where to keep recordings (this machine / cloud via rclone / NAS), ask whether to keep or delete the recording-machine copy after a verified upload, write the settings in `.env`, run `uv run course setup-check`, and never ask for or store cloud passwords.
- [X] T018 [P] [US4] Update `README.md`: replace "NAS required for web recording" with a destinations section (three kinds, the two policy settings, link to the guide); update the setup notes.
- [X] T019 [P] [US4] Sync `CLAUDE.md` and `AGENTS.md` (Never list and overview mention the chosen destination) per section 8.

## Phase 7: Polish & cross-cutting

- [X] T020 Run the full test suite (`uv run pytest`) and confirm all 313 existing tests plus the new ones pass.
- [X] T021 Scan the diff and the new docs for personal names, hosts, links and credentials (denylist as for the shared edition).
- [ ] T022 Constitution V dry run on the recording machine: one short clip with `local`, and (if rclone is available) one with `rclone`; record results in `quickstart.md` notes. (Partly done: `local` verified live on the recording machine; rclone live test and a full dry run are waiting for the user.)
- [X] T023 Commit on the feature branch; open a pull request only when the user asks.

## Dependencies

- T001–T002 first; T003–T004 block everything else.
- US1 (T005–T011) is the MVP; US2 and US3 build on `destination.py` and `webrec.py`; US4 documents the finished behavior.
- Tasks in the same file run in order: `destination.py` (T004, T006, T007, T013, T014), `webrec.py` (T008, T016).

## Implementation strategy

1. MVP: Phase 1–3 (everything works with no NAS).
2. Add rclone (Phase 4), then the policy (Phase 5).
3. Docs and guide (Phase 6), then polish.
