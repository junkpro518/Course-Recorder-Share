# Feature Specification: Reminder-Bot Intake

**Feature Branch**: `002-reminder-intake`
**Status**: Draft
**Input**: User description: "When the user creates a reminder in the Reminder bot under a dedicated category «🎥 الدورات», the Course Recorder picks it up automatically and schedules the recording (name = reminder title, start = reminder time, optional end, Zoom link in the reminder notes). The link may be missing at first (organisers often send it ~1 hour before): the course is still scheduled, the system watches for the link, and if still missing shortly before the readiness check it asks the user on the recording bot's Telegram. Edits, deletions or pauses of the reminder update or cancel the recording. The Reminder project must not be modified; integration only through its existing interface. User accepted that the link sits in their reminder notes."

## Clarifications

### Session

- Q: Where is the link written? → A: In the reminder's notes; it often arrives only ~1 hour before, so a course may be scheduled without it.
- Q: How does the system know a reminder is a course? → A: A dedicated category «🎥 الدورات».
- Q: Recurring reminders? → A: Every occurrence is recorded as its own course (own file).
- Q: When to ask for a missing link? → A: 60 and 25 minutes before start.
- Q: Moved to another category / marked done / deleted / paused before start? → A: Cancel the recording and notify with a «رجّعها» button that restores it (the restored course is then detached from the reminder).
- Q: Which course does a Telegram link belong to? → A: A reply to that course's request message; if only one course lacks a link, any link message; the newest link always wins (notes or reply).
- Q: End-time notation? → A: «النهاية 22:00» or «end 22:00» (24-hour) in the notes; optional. Window = occurrences within 7 days of each sync.
- Q: All-day reminder in the category? → A: Not scheduled; the bot asks the user to give it a time.
- Q: How does the recorder read the Reminder bot? → A: Reuse the Reminder bot's existing connection key already configured on the server, copied into this project's `.env` (user approved).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A course added in the Reminder bot gets recorded (Priority: P1)

The user adds a reminder in the Reminder bot, puts it in the «🎥 الدورات» category, and writes the
Zoom link in its notes. Within a few minutes the recording bot confirms: «انجدولت دورة … يوم …
الساعة …». From then on it behaves exactly like a course scheduled through Claude (feature 001).

**Why this priority**: This is the whole feature: scheduling without going through Claude.

**Independent Test**: Add a reminder in the category 30 minutes ahead with a test Zoom link; within
5 minutes the confirmation arrives, and `course list` shows the course.

**Acceptance Scenarios**:

1. **Given** a new reminder in «🎥 الدورات» with a time and a Zoom link in its notes, **When** the
   system next syncs, **Then** a course is scheduled with the reminder's title and time, and the
   recording bot confirms it (without the link).
2. **Given** a reminder outside the category, **Then** it is ignored.
3. **Given** the notes also say an end time (e.g. «النهاية 22:00»), **Then** the course gets that
   end time; otherwise it has none.

---

### User Story 2 - The link arrives later (Priority: P1)

The user adds the reminder without a link because the organisers will send it later. The course is
scheduled anyway. The link can be added to the reminder's notes, or sent to the recording bot as a
reply to its request. If the link is still missing 60 minutes before start, and again 25 minutes
before start, the recording bot asks for it.

**Why this priority**: The user said links often come only about an hour before.

**Independent Test**: Add a reminder with no link 70 minutes ahead; at start − 60 the request
arrives; reply with a link; the bot confirms the course is complete.

**Acceptance Scenarios**:

1. **Given** a course with no link, **When** start − 60 min arrives, **Then** the recording bot
   sends «دورة … ناقصها الرابط. أرسله رد على هالرسالة أو حطه في ملاحظات التذكير».
2. **When** the user replies to that message with a Zoom link, **Then** the course gets the link and
   the bot confirms.
3. **When** the user adds the link to the reminder's notes instead, **Then** the next sync picks it
   up and the bot confirms.
4. **Given** the link is still missing at start − 10 min, **Then** the bot alerts that the course
   cannot be opened, and keeps accepting a link until start + 10 min (a late link still opens and
   records).

---

### User Story 3 - Changes in the Reminder bot follow through (Priority: P2)

Changing the reminder's time, deleting it, or pausing it updates or cancels the scheduled
recording, as long as recording has not started.

**Why this priority**: Without it, a cancelled course would still be opened and recorded.

**Independent Test**: Change the time of a synced reminder; the course moves; delete it; the course
is cancelled and the bot says so.

**Acceptance Scenarios**:

1. **Given** a synced course, **When** the reminder's time changes, **Then** the course is
   rescheduled and the bot confirms the new time.
2. **When** the reminder is deleted or paused, **Then** the course is cancelled and the bot confirms.
3. **Given** recording already started, **Then** reminder changes do not stop it; the recording ends
   when the meeting ends (feature 001).

### Edge Cases

- Recurring reminder (e.g. weekly course) → each upcoming occurrence within the next 7 days becomes
  its own course; the link in the notes applies to every occurrence until changed.
- Two reminders overlap → the second is not scheduled and the bot says which one it clashes with.
- The notes contain a non-Zoom link → it is used as-is (opened in the browser).
- The Reminder bot is unreachable → existing courses keep their schedule; the user is alerted once
  if the sync has failed for more than 30 minutes.
- A reminder added less than 20 minutes before start → scheduled immediately with the short-margin
  warning (feature 001 FR-018).
- The same reminder is seen again on every sync → never scheduled twice.
- A reply to the bot that is not a link → the bot says it needs a Zoom link.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-101**: The system MUST check the Reminder bot at least every 5 minutes for reminders in the
  «🎥 الدورات» category and schedule each new upcoming occurrence (within the next 7 days) as a
  course, named after the reminder title, starting at the reminder time.
- **FR-102**: The link MUST be taken from the reminder's notes (first URL found); an end time MUST be
  taken from the notes when written as «النهاية HH:MM» (or "end HH:MM").
- **FR-103**: A course MAY be scheduled without a link. While it has none, the recording bot MUST ask
  for it at start − 60 min and start − 25 min, and alert at start − 10 min that it cannot be opened.
- **FR-104**: The link MUST be accepted either from the reminder notes (next sync) or as a reply to the
  recording bot's request message, until start + 10 min. A late link triggers the open and record
  steps immediately.
- **FR-105**: Each synced course MUST remember which reminder (and occurrence) it came from, so it is
  never scheduled twice and later changes can be applied.
- **FR-106**: A change of the reminder's time MUST reschedule the course; deleting, pausing,
  marking done or moving the reminder out of the category MUST cancel it; both only before
  recording starts. Each change is confirmed; a cancel carries a «رجّعها» button that restores the
  course detached from the reminder.
- **FR-111**: The newest link wins: a changed link in the notes, or a later Telegram reply, replaces
  the previous one. A link message that is not a reply applies only when exactly one course lacks
  a link.
- **FR-112**: An all-day reminder in the category MUST NOT be scheduled; the bot asks for a time once.
- **FR-107**: The system MUST NOT modify the Reminder project and MUST use only the Reminder bot's
  existing interface for reading.
- **FR-108**: Links MUST NOT appear in the recording bot's messages or in logs (feature 001 FR-004).
- **FR-109**: If the Reminder bot cannot be read for more than 30 minutes, the user MUST be alerted
  once; scheduled courses are unaffected.
- **FR-110**: The «🎥 الدورات» category MUST exist in the Reminder bot (created once if missing).

### Key Entities

- **Course** (from feature 001) gains: source (`claude` or `reminder`), reminder event id,
  occurrence date, and "link missing" state.
- **Reminder occurrence**: event id, title, date-time, notes, category, active/paused.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-101**: A reminder added in the category appears as a scheduled course within 5 minutes, with
  a confirmation message.
- **SC-102**: 100% of courses whose link arrives up to start + 10 min are opened and recorded.
- **SC-103**: Deleting or moving a reminder is reflected within 5 minutes; 0 recordings of cancelled
  courses.
- **SC-104**: 0 duplicate courses from repeated syncs.

## Assumptions

- The user accepts the link being stored in their reminder notes and possibly shown back to them by
  the Reminder bot in their private chat. This amends feature 001's privacy
  rule for this one path, and only for the user's own Reminder bot.
- The Reminder bot runs on the same server and its existing MCP interface (`list_events`,
  `upcoming_events`, `list_categories`, `create_category`) is reachable from the recording service.
- Reminder events have a single time; the end time, if any, comes from the notes.
- Courses scheduled through Claude (feature 001) are not affected.
- Times are Asia/Riyadh.

## Dependency status

Probe of the Reminder MCP over HTTP: `list_events` / `upcoming_events` return only id, title,
time, recurrence and status as plain text — **no category and no notes**. FR-101/FR-102 therefore
need a read-only extension of the Reminder interface. Requested from the Reminder project via
the planning session (user approved); this project does not modify Reminder. Planning resumes once the
response format is known.

**Resolved:** Reminder MCP 1.2.0 returns `structuredContent` for `list_events` and
`upcoming_events` with `category {id,name,emoji}`, `notes`, `at` (ISO with offset),
`occurrence_date`, `recurrence`, `paused`, `completed`. Category name is «الدورات» (emoji separate).
Verified live over HTTP.
