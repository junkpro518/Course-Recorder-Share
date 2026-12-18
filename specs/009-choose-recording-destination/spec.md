# Feature Specification: Choose Where Recordings Are Kept

**Feature Branch**: `009-choose-recording-destination`

**Created**: 2026-12-18

**Status**: Draft

**Input**: User description: "Today finished recordings are archived only to a NAS over SFTP, and web recording requires it. The person using the shared edition must be free to choose: (1) a plain folder on the recording machine only, no upload; (2) cloud/other storage through rclone (Google Drive, OneDrive, Dropbox, S3, etc.), configured once by the person. The existing NAS-over-SFTP keeps working unchanged. After a verified upload the person decides at project setup time, with an AI tool guiding the setup, whether the copy on the recording machine is deleted or kept. Verification of an upload must still compare sizes before anything is deleted."

## Clarifications

### Session 2026-12-18

- Q: Which destinations does the person get? → A: A folder on the recording machine, and cloud/other storage through rclone. (The existing NAS over SFTP stays as it is; no custom upload command.)
- Q: After a verified upload, what happens to the copy on the recording machine? → A: The person decides at project setup time, with an AI tool guiding the setup; it is a setting, not a per-recording question.
- Q: What is the default when that setting is absent? → A: Keep, except for people who already use the NAS, whose behavior today (the copy on the recording machine is removed after a verified NAS copy) is preserved so nothing changes for them.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Keep recordings only on the recording machine (Priority: P1)

A person without a NAS or a cloud account installs the shared edition. They choose "keep on this machine only". Every finished recording (course or web video) stays in a folder they named, with a clear name, and nothing is uploaded anywhere.

**Why this priority**: Without it, a person with no storage server cannot use web recording at all today. This is the smallest version that makes the system usable for everyone.

**Independent Test**: With no NAS and no cloud settings, record one short clip. The file exists in the chosen folder under its expected name, passes its quality check, and the system reports it as saved (not as an archive failure).

**Acceptance Scenarios**:

1. **Given** the destination is "this machine only", **When** a recording finishes, **Then** it is saved in the chosen folder, reported as saved, and no archive warning is raised.
2. **Given** a file with the same name is already in the folder, **When** a new recording finishes, **Then** the existing file is never overwritten; the new one gets a number added.
3. **Given** the chosen folder cannot be written to (missing, full, no permission), **When** a recording finishes, **Then** the person is alerted in plain language and the recording is kept in a safe fallback place, not lost.

---

### User Story 2 - Upload to cloud or other storage through rclone (Priority: P2)

A person has Google Drive, OneDrive, Dropbox, S3 or similar. They set up the storage once with the standard rclone tool, then name that storage and a folder in the project settings. Finished recordings are uploaded there and checked.

**Why this priority**: It covers the large majority of people who want an off-machine copy without owning a NAS, using one well-known tool instead of one integration per service.

**Independent Test**: With a configured rclone remote, record one clip. The file appears at the remote path with the same size as the local file, and the system reports it as archived.

**Acceptance Scenarios**:

1. **Given** a working rclone destination, **When** a recording finishes, **Then** the file is uploaded and the remote size is compared with the local size before the upload is reported as done.
2. **Given** the upload fails or the sizes differ, **When** the check runs, **Then** the local copy is kept (never deleted), the person is alerted, and the upload is retried later.
3. **Given** a file with the same name already exists at the destination, **When** uploading, **Then** it is never overwritten.

---

### User Story 3 - Decide about the local copy at setup time (Priority: P2)

When setting up the project (with an AI tool guiding the person step by step), the person is asked where recordings should be kept and whether the copy on the recording machine should be deleted after a verified upload or kept. The answer is stored in the settings and followed from then on.

**Why this priority**: It protects people from losing files or filling their disk, and it avoids surprising behavior. It matters only once an upload destination exists.

**Independent Test**: Set "delete after verified upload", record a clip to a destination, and confirm the local file is removed only after the size check passes. Then set "keep" and confirm the local file stays.

**Acceptance Scenarios**:

1. **Given** "delete after verified upload", **When** the upload is verified, **Then** the local copy is deleted; **When** the upload is not verified, **Then** it is kept.
2. **Given** "keep", **When** the upload is verified, **Then** the local copy stays.
3. **Given** the destination is "this machine only", **Then** the delete option has no effect and the file is never deleted.
4. **Given** the setting is missing and the destination is not the NAS, **Then** the safe default is used: the local copy is kept. (An existing NAS setup keeps its present behavior.)

---

### User Story 4 - Guided setup explains the choices (Priority: P3)

A new person follows the README and the AI-assisted setup guide. The guide asks where to keep recordings and whether to keep the local copy, fills in the settings, and checks that the choice works before the first real recording.

**Why this priority**: The feature is only useful if a non-expert can turn it on correctly.

**Independent Test**: Follow the guide on a clean copy for each of the three choices; the setup check reports the chosen destination as ready.

**Acceptance Scenarios**:

1. **Given** a clean copy of the project, **When** the person follows the guide and picks any destination, **Then** the setup check reports that destination as ready or tells them exactly what is missing.

---

### Edge Cases

- No destination is configured at all: the default is "this machine only"; the system never refuses to record because no storage server exists.
- The rclone tool is not installed or the named storage does not exist: the setup check says so in plain language; a recording is never discarded because of it.
- The upload is interrupted halfway or the destination is out of space: the local copy is kept and the person is alerted once, not repeatedly.
- The local disk is full: the existing low-disk alert still applies and recording stops safely.
- File and folder names with Arabic or unsafe characters: the existing safe-name rules apply to every destination.
- A person changes the destination later: new recordings follow the new setting; earlier files are not moved automatically.
- A destination that is unreachable during a course: the course recording is never interrupted; the upload is retried afterwards.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The person MUST be able to choose where finished recordings are kept: (a) a folder on the recording machine only, (b) cloud or other storage through rclone, or (c) the existing NAS over SFTP, which keeps working exactly as today.
- **FR-002**: When no destination is configured, the system MUST default to "this machine only" and MUST record and save normally.
- **FR-003**: Web-video recording MUST NOT require a NAS or any upload; it MUST work with any of the destinations.
- **FR-004**: For "this machine only", the person MUST be able to name the folder; recordings are saved there with the project's normal safe names, in per-program folders when the source has several programs.
- **FR-005**: For rclone, the person MUST be able to name the rclone storage and a folder inside it. The system MUST NOT ask for, type, log or store cloud passwords or tokens itself; the person configures rclone once with its own tool.
- **FR-006**: An upload MUST be reported as done only after the destination size matches the local file size.
- **FR-007**: A file MUST NEVER be overwritten at any destination; a name already taken gets a number added.
- **FR-008**: The person MUST be able to choose, in the settings, whether the local copy is deleted after a verified upload or kept. When the setting is absent the default MUST be "keep", except that an existing NAS setup keeps its present behavior (FR-015).
- **FR-009**: The local copy MUST NEVER be deleted unless the upload was verified (FR-006) and the setting says delete. A failed or unverified upload keeps the local copy and alerts the person.
- **FR-010**: When the destination is "this machine only", nothing MUST ever be deleted by this feature.
- **FR-011**: A failed upload of a course recording MUST be retried later without blocking new recordings. A failed upload of a web clip stays on the recording machine (never deleted) and the person is told in plain language, with the existing redo button. Either way the person is alerted once per problem.
- **FR-012**: The setup check MUST report the chosen destination as ready or name exactly what is missing (folder not writable, rclone not installed, storage name unknown), without printing meeting links, passcodes or page addresses.
- **FR-013**: Meeting links, passcodes, page addresses, and cloud credentials MUST NOT appear in logs, alerts or reports produced by this feature.
- **FR-014**: The README and the setup guide MUST explain the three destinations and include an AI-assisted setup procedure that asks the person where to keep recordings and whether to keep the local copy, writes the settings, and runs the setup check.
- **FR-015**: Existing behavior for people who already use the NAS MUST NOT change: same settings, same checks, same results.
- **FR-016**: Messages that say a copy was or was not saved MUST name the real destination type (this machine, cloud, NAS) instead of always saying "NAS".

### Key Entities

- **Destination**: where finished recordings are kept. One of: this machine only, rclone storage, NAS. Has a name/location and a readiness state.
- **Local-copy policy**: delete after a verified upload, or keep. Chosen at setup; default keep.
- **Saved recording**: a finished, quality-checked file with a name, a local location, an optional remote location, and a state: saved locally, uploaded and verified, upload failed.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: On a clean copy with no storage settings, a person records one clip and finds the file in the chosen folder with no manual steps beyond naming the folder.
- **SC-002**: In tests with a working rclone storage, 100% of uploaded files have a destination size equal to the local size before being reported as done.
- **SC-003**: In tests of failed or mismatched uploads, 100% keep the local copy and alert the person.
- **SC-004**: With the policy set to delete, the local copy is removed in 100% of verified uploads and in 0% of unverified uploads; with the policy set to keep, in 0% of cases.
- **SC-005**: A person following the guide completes setup for any of the three destinations in under 15 minutes and the setup check reports it as ready.
- **SC-006**: Existing NAS users see no change: the existing tests for the NAS path continue to pass unchanged.
- **SC-007**: No test output, log or alert from this feature contains a meeting link, passcode, page address or cloud credential.

## Assumptions

- The shared edition only is changed. The private original project keeps its NAS-only behavior and is not touched.
- "Recording machine" means the machine that records (the helper machine in the shared edition); uploads happen from there, as the NAS upload does today, and nothing is copied through the coordinating server.
- rclone is a standard tool the person installs and configures once with its own commands; this project never handles cloud logins.
- The custom upload command idea was not chosen and is out of scope.
- The delete-or-keep choice is made once at setup (with the AI-guided setup), not asked on every recording; the older per-recording "where should I keep it?" buttons for extra local folders keep working.
- A safe fallback place on the recording machine exists for files whose destination fails, so nothing is lost.
- Moving already-saved files when the destination changes is out of scope.
- A clip recorded on the Mac fallback is pulled to the coordinating server first (as today); with the `local` destination it stays in that server's `recordings/` folder.
- Windows behavior follows the existing note: the WSL2 path is the supported one; native Windows is not part of this feature.
