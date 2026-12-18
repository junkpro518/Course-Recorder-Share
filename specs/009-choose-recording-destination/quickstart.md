# Quickstart: validate the destination choice

Prerequisites: a working install of the shared edition and its tests (`uv run pytest`).

## 1. This machine only (no storage server)

1. Leave `NAS_SSH`, `NAS_DIR` and `RECORDING_DESTINATION` empty; optionally set `LOCAL_DIR`.
2. `uv run course setup-check` → the destination item is ready.
3. Record one short clip (a short web video). Expect the file in the folder, reported as saved, no archive warning.

## 2. rclone

1. On the recording machine: install rclone, run `rclone config` once to create a remote.
2. Set `RECORDING_DESTINATION=rclone` and `RCLONE_REMOTE=<remote>:<folder>`.
3. `uv run course setup-check` → ready.
4. Record one clip. Expect the file at the remote with the same size; the report says it was uploaded.

## 3. Local-copy policy

- With `KEEP_LOCAL_COPY=delete` and rclone: the copy on the recording machine disappears only after the size check passed.
- With `KEEP_LOCAL_COPY=keep`: it stays.
- Break the remote name on purpose: the upload fails, the local copy stays, one alert is sent.

## 4. Existing NAS install

Change nothing; run the existing tests and one clip; behavior is identical to before.

## 5. Guided setup

Give `docs/setup-with-ai.ar.md` to an AI assistant on a clean copy; it should ask the two questions, write the settings, and run the setup check.

Constitution V: after the change, repeat the dry run before trusting a real course.

## Validation notes (2026-12-18)

- Automated: 338 tests pass (313 existing + 25 new).
- Live on the recording machine, `local` destination with temporary files: the folder check passed, a file was stored with its size verified, a second file with the same name was refused (never overwritten), and a kept copy got a number added. Temporary files were removed.
- Not done yet: rclone against a real cloud (rclone is not installed on that recording machine) and a full recording dry run (constitution V, task T022). Both need the person to install rclone / start a test meeting.
