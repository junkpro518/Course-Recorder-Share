# Research: Choose Where Recordings Are Kept

## Decision 1: use rclone for every cloud, not one integration per service

- **Decision**: call the standard `rclone` command on the recording machine.
- **Rationale**: one tool covers Google Drive, OneDrive, Dropbox, S3, SFTP and dozens more; the person logs in with rclone's own tool, so this project never touches cloud credentials (spec FR-005).
- **Alternatives considered**: separate Google Drive API code (needs OAuth handling inside the project, rejected); a free-form "upload command" (flexible but hard to verify and easy to break, not chosen by the person).

## Decision 2: where rclone runs

- **Decision**: on the recording machine (the helper), exactly where the NAS upload runs today. The coordinating server never stores or relays recordings for web clips; for course files that already reached the server, the file is streamed through the helper as the NAS path does.
- **Rationale**: keeps the existing rule "nothing passes the coordinating server" and keeps the cloud login on one machine.
- **Alternatives considered**: run rclone on the coordinating server (would force every web clip through it and keep a login there; rejected).

## Decision 3: upload verification

- **Decision**: after `rclone copyto`, read the remote file's size with `rclone lsjson` on that single path and compare with the local size. The upload is "done" only on an exact match.
- **Rationale**: same rule the NAS path uses (listing size equals local size); works for every remote type.
- **Alternatives considered**: `rclone check` (hash compare; many remotes lack hashes and it costs a second read, rejected); trusting rclone's exit code only (does not prove the final file, rejected).

## Decision 4: never overwrite

- **Decision**: before saving, list names in the target folder (`rclone lsf` / local `ls` / NAS listing) and use the existing `unique_name` helper to add a number.
- **Rationale**: reuses the current rule; works the same for all kinds.

## Decision 5: the "local" kind

- **Decision**: the person names a folder on the recording machine (default `~/Recordings`). A finished web clip is moved there after the quality check, with its program sub-folder. For courses, the file already reaches the project's `recordings/` folder; with `local` the archive step is a verified no-op (the file is already kept).
- **Rationale**: smallest change; no upload; nothing deleted.
- **Alternatives considered**: a second copy to another local folder (the existing per-recording buttons already do that, so out of scope).

## Decision 6: local-copy policy

- **Decision**: setting `KEEP_LOCAL_COPY` = `keep` or `delete`. Absent: `delete` when the kind is `nas` (today's behavior, FR-015), otherwise `keep`. `delete` only applies after a verified upload; it never applies to the `local` kind.
- **Rationale**: respects the person's setup-time decision and the "nothing changes for NAS users" requirement.

## Decision 7: destination default

- **Decision**: `RECORDING_DESTINATION` absent: `nas` if `NAS_SSH` and `NAS_DIR` are both set (existing installs), otherwise `local`.
- **Rationale**: existing users change nothing; new users with no settings can still record.

## Decision 8: constitution

- **Decision**: amend Principle III of the shared edition's constitution to allow a destination the person explicitly chose at setup. The private original is a separate project and is not changed.

## Decision 9: messages

- **Decision**: replace the fixed "NAS copy not saved" text with a label from `destination.label()` (this machine / cloud / NAS), in the same simple Arabic.
