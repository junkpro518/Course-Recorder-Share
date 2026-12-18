# Data Model: Choose Where Recordings Are Kept

## Destination (derived from settings, not stored in the data file)

| Field | Values | Notes |
|-------|--------|-------|
| kind | `local`, `rclone`, `nas` | From `RECORDING_DESTINATION`; default rules in research Decision 7 |
| local_dir | path on the recording machine | `LOCAL_DIR`, default `~/Recordings`; used by `local` and by a kept copy |
| remote | `name:folder` | `RCLONE_REMOTE`; required for `rclone` |
| nas | `NAS_SSH`, `NAS_DIR` | unchanged |
| keep_local | true / false | From `KEEP_LOCAL_COPY`; default rules in research Decision 6 |

## Saved recording (existing clip/course records, two small additions)

| Field | Meaning |
|-------|---------|
| archived | True only after a verified size match at the destination (existing field, now means "stored at the chosen destination"); for `local` it is True once the file is in its folder |
| destination | kind that stored it: `local`, `rclone` or `nas` (new, used for messages) |

States: recorded → checked → stored (verified) → local copy kept or deleted. A failed store keeps the file and retries later.

## Validation rules

- `RECORDING_DESTINATION` not in {local, rclone, nas} → setup check fails with a plain message.
- `rclone` requires `RCLONE_REMOTE` and the `rclone` command on the recording machine.
- `delete` is ignored for `local`.
- Names are checked against the destination listing before saving; a taken name gets a number.
