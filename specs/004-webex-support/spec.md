# Feature Specification: Webex Meeting Support

**Feature Branch**: `004-webex-support`
**Status**: Draft
**Input**: User description: "Webex meeting support (feature 004): record courses whose link is a Cisco Webex meeting the same way Zoom courses are recorded — HelpServer primary, Mac fallback, guest join under the user's name, no sign-in, same alerts and takeover; links arrive from announcements or the Reminder bot."

## Clarifications

### Session

- Q: Which email does the Webex guest form receive? → A: A specific Gmail address the user gave; it lives in the private settings file (`.env`), not in the repository.
- Q: A Webex course arrives before Webex has passed a live test — what happens? → A: Record it normally and alert the user that Webex is not yet tested, so they can record it themselves as a backup if it matters.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A Webex course is recorded like a Zoom course (Priority: P1)

The user sends a course announcement whose meeting link is a Webex link (or puts it in a Reminder
bot note). The system schedules it, and at the course time HelpServer joins the Webex meeting as a
guest under the user's name, with microphone and camera off, records the meeting picture and sound,
stops when the meeting really ends, and delivers the file with the usual «وين أحفظه؟» buttons.

**Why this priority**: Without it, any Webex course is silently not recorded — the core value.

**Independent Test**: Schedule a short test Webex meeting hosted by the user; the system joins,
records 3 minutes, stops when the host ends the meeting, and the saved file has picture and sound.

**Acceptance Scenarios**:

1. **Given** a course whose link is a Webex meeting link, **When** the open time comes and HelpServer is ready, **Then** HelpServer joins as a guest under the user's name with mic and camera off and starts recording.
2. **Given** the host has a lobby, **When** the system waits to be admitted, **Then** it behaves as for a Zoom waiting room (waits, alerts if not admitted, never records an empty lobby as the course).
3. **Given** a Webex course is recording, **When** the host ends the meeting, **Then** the recording stops and is saved and delivered as for Zoom.
4. **Given** a Reminder-bot note or announcement holding a Webex link among other links, **When** the course is synced or added, **Then** the Webex link is taken as the meeting link.

---

### User Story 2 - The Mac takes over a Webex course (Priority: P2)

When HelpServer fails for a Webex course (not ready, cannot join, removed, not inside 5 minutes
after the start, or dropped 3 minutes mid-course), the Mac joins the same Webex meeting in its
private browser window as a guest and records it, exactly as the Zoom takeover rules say.

**Why this priority**: HelpServer is still untested against real meetings; the Mac fallback keeps
Webex courses safe meanwhile.

**Independent Test**: Run the test Webex meeting with HelpServer marked unavailable; the Mac joins
in the browser and records with picture and sound.

**Acceptance Scenarios**:

1. **Given** a Webex course and HelpServer not ready, **When** the open time comes, **Then** the Mac joins the meeting in its private browser and records it, and the user is told why.
2. **Given** HelpServer dropped mid-course, **When** the Mac takes over, **Then** the two parts are joined into one file as for Zoom.

---

### Edge Cases

- The Webex meeting requires signing in or a registration form before joining → treated as a failed join ("needs sign-in"), alert with a snapshot; the system never signs in.
- The Webex page asks for a meeting password not present in the link → treated as a failed join with a clear alert asking the user for the password.
- The Webex page offers "download the app" → the system always continues in the browser.
- A Webex event/webinar link (not a meeting room) → joined the same way if the browser page allows guest join; otherwise failed join with alert.
- The host removes the guest → one rejoin attempt in the browser on the same machine, then (HelpServer) Mac takeover or (Mac) an alert with Stop / Rejoin buttons.
- `WEBEX_EMAIL` is not set → `setup-check` reports it, and a Webex join that reaches the email field is a failed join with an Arabic alert naming the missing setting.
- A link that is neither Zoom nor Webex (Teams, Meet) → accepted as today for intake but the user is told it cannot be recorded automatically (unchanged behavior).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST recognize Webex meeting links (any `*.webex.com` meeting, personal-room, join and event link) in announcements, `course add`, and Reminder-bot notes, and store them as the course link.
- **FR-002**: For a Webex course, HelpServer MUST join through the Webex browser client as a guest, never signing in, with microphone and camera off, under the same display name used for Zoom.
- **FR-003**: When the Webex guest form asks for an email, the system MUST give the email the user chose for this (kept in the private settings file, never in code, specs or logs).
- **FR-004**: The system MUST detect for Webex the same meeting states as for Zoom — joined, lobby/waiting, ended, removed, needs sign-in/blocked — and apply the same alerts, waits, stop rules and takeover rules (feature 003).
- **FR-005**: The Mac fallback for a Webex course MUST join in the private browser window (not a Webex app) and record that window and the Mac's sound.
- **FR-006**: The meeting link MUST never be printed, logged, sent to Telegram or placed on a command line, as for Zoom.
- **FR-007**: All user-facing alerts for Webex courses MUST be in Arabic and use the same wording as Zoom where the situation is the same; where the meeting app is named, it says Webex.
- **FR-008**: Zoom courses MUST behave exactly as before.
- **FR-009**: Until a Webex dry run has passed, when a Webex course is added the system MUST still schedule it and MUST tell the user in Arabic that Webex is not yet tested, suggesting they record it themselves as a backup if it matters.

### Key Entities

- **Course**: unchanged fields; the link may now be a Webex link. The meeting service (Zoom or Webex) is derived from the link, not stored separately.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A test Webex meeting is joined, recorded and saved with picture and audible sound on HelpServer, and separately on the Mac fallback.
- **SC-002**: The system is inside the Webex meeting by the course start in the dry run (joined within the same 10-minute open window as Zoom).
- **SC-003**: Ending the Webex meeting stops the recording within 2 minutes.
- **SC-004**: The meeting link appears in no log line, Telegram message or process list during a Webex dry run.
- **SC-005**: All existing Zoom tests still pass.

## Assumptions

- Webex's browser client lets guests join meetings without an account for the courses the user attends; meetings that force sign-in are out of scope (failed-join alert).
- The same display name as Zoom is used.
- No Webex desktop app is installed or needed on either machine.
- The page language on HelpServer stays English, as for Zoom, so state detection reads English labels.
