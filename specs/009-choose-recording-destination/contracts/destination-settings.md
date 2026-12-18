# Contract: destination settings and module interface

## `.env` settings

| Name | Required | Values | Default |
|------|----------|--------|---------|
| `RECORDING_DESTINATION` | no | `local` \| `rclone` \| `nas` | `nas` if `NAS_SSH` and `NAS_DIR` are set, else `local` |
| `LOCAL_DIR` | no | folder path on the recording machine | `~/Recordings` |
| `RCLONE_REMOTE` | with `rclone` | `remote-name:folder/path` (remote created by the person with `rclone config`) | none |
| `KEEP_LOCAL_COPY` | no | `keep` \| `delete` | `delete` for `nas`, `keep` otherwise |
| `NAS_SSH`, `NAS_DIR` | with `nas` | unchanged | none |

No password or token is ever a setting of this project.

## `destination` module (Python)

- `kind() -> str`: the effective kind.
- `label() -> str`: short Arabic label for messages (this machine / cloud / NAS).
- `keep_local() -> bool`: the effective policy (never True/False meaning "delete" for `local`).
- `names(folder: str) -> dict[str, int]`: file names and sizes already at the destination folder; `{}` when missing.
- `store_remote(path: str, rel: str) -> bool`: the file is on the recording machine at `path`; store it as `rel` (may be `folder/file`); True only after a verified size match.
- `store_local(local_file: Path, rel: str) -> bool`: the file is on the coordinating server; store it through the recording machine; same verification.
- `check() -> tuple[bool, str]`: readiness for the setup check; the string names what is missing; contains no link, address or credential.

## Behavior guarantees

1. A name already present is never overwritten.
2. A local copy is deleted only after `store_*` returned True and `keep_local()` is False.
3. Failure returns False, never raises into the recording path, and keeps the file.
4. No function logs or returns a meeting link, a page address, a passcode or a credential.
