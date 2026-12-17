# Feature Specification: HelpServer Records in 10-Minute Parts

**Feature Branch**: `005-helpserver-parts`


**Status**: Draft

**Input**: User description: "HelpServer recording in 10-minute parts (feature 005). Today HelpServer (spec 003) records a whole course into one file and the VPS copies it only after the course ends; HelpServer's disk is old, so a disk failure mid-course loses the whole recording. While recording on HelpServer, cut the recording into 10-minute parts; copy each finished part to the VPS during the course (size checked) and delete it from HelpServer right after; at the end copy the last part and join all parts losslessly into one final file as today. A rejoin still starts a new part. If HelpServer fails mid-course, the parts already copied are kept and joined with what the Mac records after takeover. Failed copies retry; a part is never deleted before its copy is verified. No change for the Mac recorder. Same privacy rules."

## Clarifications

### Session

- Clarify scan: no critical ambiguities (piece length already decided by the user; copy, retry, join and takeover rules follow spec 003). One minor default added under Assumptions (mid-course copy alert).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A long course survives a HelpServer failure (Priority: P1)

A 2-hour course records on HelpServer. Every 10 minutes the finished piece of the recording is
moved to the server and removed from HelpServer. If HelpServer's disk or machine fails at minute
95, everything up to minute 90 is already safe on the server; the Mac takes over (spec 003) and
the final file holds the saved pieces followed by the Mac's recording.

**Why this priority**: This is the whole point: HelpServer's disk is old, and today one failure
loses the full course.

**Independent Test**: Record a 25-minute test meeting on HelpServer; during the meeting, check
that the server already holds the first two pieces and HelpServer holds only the current one; after
the host ends the meeting, the final file is one continuous recording of the whole meeting.

**Acceptance Scenarios**:

1. **Given** a course recording on HelpServer, **When** 10 minutes of recording have passed, **Then** that piece is closed, a new piece starts with no gap, and the closed piece is copied to the server.
2. **Given** a piece was copied, **When** its copy on the server is verified to be complete, **Then** it is deleted from HelpServer; **and** a piece whose copy is not verified is never deleted.
3. **Given** the meeting ends, **When** the recording stops, **Then** the remaining pieces are copied and all pieces are joined into one file that plays continuously from start to end, with the same quality as before this feature.
4. **Given** HelpServer fails mid-course and the Mac takes over, **When** the course is saved, **Then** the final file holds all pieces already copied from HelpServer, followed by the Mac's recording, and the user is told it was joined from parts.

---

### User Story 2 - Copies that fail are retried without losing anything (Priority: P2)

The connection between the server and HelpServer drops for a few minutes during a course. Pieces
that could not be copied stay on HelpServer and are copied when the connection returns; the
recording itself never stops because of a failed copy.

**Why this priority**: Network blips on HelpServer happen; copying must not
endanger the recording.

**Independent Test**: During a test recording, block the copy for 15 minutes, then restore it; all
pieces arrive and the final file has no hole.

**Acceptance Scenarios**:

1. **Given** a piece copy fails, **When** the next check comes, **Then** the copy is tried again, and recording continues meanwhile.
2. **Given** several pieces are waiting, **When** the connection returns, **Then** they are copied oldest first.

---

### Edge Cases

- The meeting ends seconds after a piece starts → the last piece is very short; it is still joined.
- HelpServer is removed from the meeting and rejoins (spec 003) → recording continues into new pieces; the gap during the rejoin is the only gap.
- A piece is copied, but HelpServer cannot be reached to delete it → it is deleted at the next chance or by the end-of-course clean-up; it is never copied twice into the final file.
- The server restarts during a course → pieces already copied and recorded as copied are not lost or duplicated; copying resumes.
- HelpServer stops answering for good mid-course → the Mac takes over (spec 003); pieces still on HelpServer are fetched later if it comes back (as today), and the file is marked incomplete if they never come back.
- Dry runs use the same pieces behaviour.
- The Mac recorder is unchanged.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: While a course records on HelpServer, the recording MUST be cut into consecutive pieces of 10 minutes each (the last piece may be shorter), with no lost time between pieces.
- **FR-002**: Each finished piece MUST be copied from HelpServer to the server during the course, oldest first, within 2 minutes of its end when the connection works.
- **FR-003**: A copy MUST count as done only when its size on the server equals its size on HelpServer; only then is the piece deleted from HelpServer.
- **FR-004**: A failed copy MUST be retried at every later check until it succeeds or the course's existing give-up time (1 hour after stop, spec 003) passes; copying MUST never stop or pause the recording.
- **FR-005**: The system MUST remember, across server restarts, which pieces are already on the server, so no piece is lost or joined twice.
- **FR-006**: At the end of the course, the remaining pieces MUST be copied and all pieces joined, in recording order, into one final file without re-encoding, and verified as today.
- **FR-007**: A rejoin after removal or a restarted recording MUST continue into new pieces in the same order.
- **FR-008**: After a Mac takeover, the pieces already on the server MUST be placed before the Mac's recording in the final file (as spec 003 FR-004a does for whole parts).
- **FR-009**: The saved message MUST keep its current form; the "joined from N parts" note counts recording parts (joins and takeovers), not the 10-minute pieces.
- **FR-010**: Privacy rules are unchanged: no piece is published, and the meeting link is never logged or sent.

### Key Entities

- **Piece**: one 10-minute slice of a HelpServer recording; has an order, a size, and a state (recording, finished, copied, deleted from HelpServer).
- **Course recording** (existing): now holds the ordered list of its pieces and which are already on the server.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: If HelpServer fails at any moment of a course, at most the last 12 minutes of recording are lost (one 10-minute piece plus copy time).
- **SC-002**: During a course, HelpServer never holds more than 2 pieces when the connection works.
- **SC-003**: The final file of a 2-hour course plays continuously; total length differs from the recording time by under 2 seconds.
- **SC-004**: No piece is ever deleted from HelpServer without a complete copy on the server (0 cases across all test runs).

## Assumptions

- The user chose 10-minute pieces.
- The risk addressed is disk or machine failure, not space.
- Joining pieces without re-encoding gives the same quality as one long recording.
- The existing copy, join, verify, NAS archive and clean-up steps of spec 003 stay; this feature only moves copying earlier and cuts the recording into pieces.
- The Mac recorder keeps recording one file per part (no change).
- If a finished piece is still not copied 30 minutes after it ended, the user gets one Telegram alert for that course (recording continues); no other new messages.
