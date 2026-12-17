# Feature Specification: Course Audio Recorder

**Feature Branch**: `001-course-audio-recorder`
**Status**: Draft
**Input**: User description: "Course recording skill. The user gives a course announcement (image or text) and its link (usually Zoom). The system registers the course in the user's Reminder bot, then automatically: ≥20 min before start verifies the Mac is awake and reachable (else immediate Telegram alert); 10 min before opens OBS and the course link on the Mac; 5 min before starts recording device audio only (mic never captured, no BlackHole). Stop 10 min after the end time, or if none, ask the user 1 hour after start whether to stop or continue. Save in the skill's folder named by course name and date. Mac-side setup documented as simple Arabic steps. Full dry run on a test link before the first real course. Links and recordings never published; secrets supplied by the user."

## Clarifications

### Session

- Q: Where does the scheduler run? → A: On the server; the Mac only records. Reminder bot only shows the course as an event.
- Q: What is the final file? → A: Video of the meeting plus the meeting app's audio only (no Mac system sounds such as notifications, no microphone).
- Q: How is the meeting joined, and what if the user is removed by mistake? → A: Zoom desktop app; if removed while the course is still running, the system rejoins automatically in a private browser window and alerts the user.
- Q: Delete the Mac copy after transfer to the server? → A: No, keep it.
- Q: Record the whole screen or only the meeting? → A: Only the meeting window; the user may use the Mac for other things during the course.

### Session (requirements-quality review with the user, 24 items)

- Q: How often to re-ask stop/continue for a course without an end? → A: Every 10 minutes after the first ask, each with a snapshot of the meeting window.
- Q: How to tell "removed", "meeting ended" and other drops apart? → A: Read Zoom's own on-screen message: host ended → stop and save; removed → rejoin in private browser; network drop / Zoom quit → rejoin in the Zoom app; unknown → snapshot + buttons "أوقف" / "ادخل من جديد". Needs one-time Accessibility permission.
- Q: When is the recording stopped? → A: Only when the meeting has actually ended, never just because the announced end time passed; past the announced end the system keeps recording and checks every 10 minutes, telling the user once with a snapshot.
- Q: Should the system check the recording during the course? → A: Yes, every 10 minutes; message the user only on a problem (with a snapshot).
- Q: Keep the lecture unobstructed? → A: Turn on Do Not Disturb during the course and restore it after; dismiss/decline Zoom pop-ups over the meeting (chat, unmute requests); keep speaker / shared-screen view.
- Q: Minimised meeting window? → A: The user may cover it with other apps; if it gets minimised, the system restores it and alerts.
- Q: Success measure? → A: All quickstart runs pass and the first 3 real courses record fully with no user intervention.
- Q: The dry run showed per-app audio capture of Zoom is silent. Which audio? → A: Record the Mac's whole output audio during the course; Do Not Disturb (Mac only, not shared to other devices) silences notifications; the microphone is never captured. Other sounds the user plays during a course would be recorded (accepted).
- Q: Health-check cadence? → A: Every 5 minutes in real courses (recording, presence in meeting, window, audio).
- Q: Buttons after a press? → A: Pressing any button removes all buttons of that message.
- Q: Telegram message style? → A: Rich (bold headline and names, one detail per line).
- Q: Use the user's «وضع السكون» Shortcut (prevents sleep, including with the lid closed; toggles)? → A: Yes — turn it on automatically at the open step only if it is off (checked via `SleepDisabled`), and restore it after the file is saved.
- Q: Keep the unrequested additions (camera off on join in setup guide; `_تجربة` suffix for dry-run files)? → A: Keep both.

### Session (save destination)

- Q: Which destinations get buttons? → A: All of them, labelled in Arabic: the folders in `DESTINATIONS`.
- Q: Move or copy? → A: The chosen place gets the recording directly; a permanent copy stays in `recordings/`.
- Q: No press? → A: It stays where it is and the user is reminded (once, after 24 hours — assumption).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Record a scheduled course automatically (Priority: P1)

The user sends Claude a course announcement (image or text) plus the course link. Claude extracts
the course name, date, start time and, if present, end time, confirms them with the user in
Arabic, and schedules the recording. At the scheduled times the system checks the Mac, opens
the recorder and the course link, records the meeting (video + the meeting's audio), stops, and saves the file under
the course name and date. The user does nothing else.

**Why this priority**: This is the whole purpose of the feature; every other story supports it.

**Independent Test**: Schedule a course on a test meeting link starting ~25 minutes from now with
an end time; without touching the Mac, confirm a file named after the course and date appears in
the recordings folder and plays back the meeting's video and audio.

**Acceptance Scenarios**:

1. **Given** an announcement with name, date, start and end time and a link, **When** the user
   sends them, **Then** Claude replies in Arabic with the extracted details and the planned times
   (check, open, start, stop) and schedules them after the user confirms.
2. **Given** a scheduled course and an awake Mac, **When** start time minus 10 minutes arrives,
   **Then** the recorder and the course link are open on the Mac.
3. **Given** the above, **When** start time minus 5 minutes arrives, **Then** recording is active,
   capturing the meeting's video and the meeting app's audio only.
4. **Given** a course with an end time, **When** the host ends the meeting (before or after the
   announced end), **Then** recording stops within 1 minute and the file is saved as
   `<course name>_<YYYY-MM-DD>` in the recordings folder.
6. **Given** the announced end time has passed and the meeting is still running, **Then**
   recording continues, the user gets one "الدورة تأخرت، كمّلت التسجيل" message with a snapshot,
   and the meeting is re-checked every 10 minutes.
5. **Given** a course is scheduled, **Then** it also appears as an event in the user's Reminder bot.

---

### User Story 2 - Get warned when the Mac is not ready (Priority: P1)

At least 20 minutes before a course, the system checks that the Mac is awake, reachable, and that
the recorder is controllable. If anything fails, the user gets an immediate Telegram message in
simple Arabic saying what to do (e.g. "الماك نايم، صحّه").

**Why this priority**: A sleeping Mac silently means a lost lecture; the warning is the only
recovery path.

**Independent Test**: Put the Mac to sleep, schedule a test course 21 minutes ahead, and confirm a
Telegram alert arrives within 1 minute of the check time.

**Acceptance Scenarios**:

1. **Given** the Mac is asleep or offline at check time, **Then** the user receives a Telegram
   alert within 1 minute.
2. **Given** the user wakes the Mac after an alert, **Then** the system re-checks and, once ready,
   tells the user the course is back on track; later steps proceed normally.
3. **Given** any later step fails (link not opened, recording not started, stop or save failed),
   **Then** the user receives a Telegram alert naming the failed step.

---

### User Story 3 - Decide when to stop a course with no end time (Priority: P2)

For a course without a known end time, one hour after the start the user gets a Telegram message
with a snapshot of the meeting asking "أوقف التسجيل ولا أكمّل؟" with two buttons. Stop ends and
saves the recording; Continue keeps recording and asks again 10 minutes later. Independently of
the answers, the recording stops by itself when the meeting actually ends.

**Why this priority**: Common case for announcements without an end time; without it the
recording would run indefinitely or stop too early.

**Independent Test**: Schedule a test course with no end time; at start + 60 minutes confirm the
question arrives; press Stop and confirm the file is saved.

**Acceptance Scenarios**:

1. **Given** a course without an end time, **When** start + 60 minutes arrives, **Then** the user
   gets the stop/continue question.
2. **When** the user presses Stop, **Then** recording stops within 1 minute and the file is saved.
3. **When** the user presses Continue, **Then** recording continues and the question is asked
   again 10 minutes later.
4. **When** the user does not answer, **Then** recording continues and the question is repeated
   every 10 minutes.
5. **When** the host ends the meeting, **Then** recording stops and is saved without waiting for
   an answer.

---

### User Story 4 - One-time Mac setup and end-to-end dry run (Priority: P1)

Before the first real course, the user follows short Arabic setup steps on the Mac, then the
system performs a full dry run on a test link and reports whether the saved file contains device
audio and no microphone audio.

**Why this priority**: Required by the constitution before any real course is trusted to the
system.

**Independent Test**: Run the dry run while playing known audio on the Mac and speaking into the
mic; the saved file contains the played audio and not the spoken voice.

**Acceptance Scenarios**:

1. **Given** setup is incomplete, **When** the user asks to schedule a course, **Then** Claude
   says which setup step is missing and gives its Arabic instructions.
2. **Given** setup is complete, **When** the dry run finishes, **Then** Claude reports pass/fail
   with evidence (file name, duration, audio present, mic absent).

### Edge Cases

- Announcement missing date or start time → Claude asks the user instead of guessing.
- Announcement time zone differs from the user's → convert and show both in the confirmation.
- Two courses overlap → the second is refused with the reason; only one recording can run at a time.
- Mac goes offline mid-recording → the user is alerted; the recorder keeps recording locally, and
  the stop/save steps run when the Mac is back (or the partial file is fetched later).
- Meeting ends earlier than planned → Zoom's "host ended the meeting" message → stop and save (FR-015).
- Meeting runs past the announced end → keep recording until it really ends (FR-007).
- The meeting has a waiting room or needs a passcode → the passcode from the link/announcement is
  used; the user is told if the meeting did not admit the Mac.
- The course is cancelled or rescheduled → the user can cancel or change it and all its scheduled
  steps are updated.
- Not enough free space on the Mac → caught in the 20-minute check and alerted.
- A file with the same name already exists (same course, same day) → a numeric suffix is added.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Claude MUST extract course name, date, start time, optional end time, and link from
  an announcement given as image or text, and MUST confirm them with the user before scheduling.
- **FR-002**: The system MUST register each scheduled course as an event in the user's Reminder bot.
- **FR-003**: The system MUST check the Mac's readiness at least 20 minutes before start, from a
  machine that stays awake independently of the Mac. Ready means: reachable, screen unlocked,
  display awake, on AC power, ≥5 GB free, and the recorder controllable. A failed check is retried
  every 2 minutes until start − 5 minutes; the user is alerted on the first failure and told when
  it recovers.
- **FR-004**: On any failed check or step, the system MUST send the user a Telegram message within
  1 minute, in simple Arabic, naming the problem and the action to take. Alerts and logs MUST NOT
  contain the course link or passcode.
- **FR-005**: The system MUST open the recorder and the course link on the Mac 10 minutes before
  start, with the meeting's microphone muted.
- **FR-006**: The system MUST start recording 5 minutes before start, capturing the meeting's video
  and the Mac's output audio (the meeting). The video MUST be limited to the meeting window (other
  windows, notifications and the desktop are not recorded). The microphone MUST NOT be captured,
  and notification sounds are silenced by Do Not Disturb (Mac only) for the course.
- **FR-007**: The system MUST stop recording only when the meeting has actually ended (Zoom shows
  that the host ended it, or the meeting cannot be rejoined per FR-015). The announced end time
  does not stop the recording: once it has passed, the system tells the user once (with a
  snapshot) that the course is running late and keeps checking every 10 minutes.
- **FR-008**: When no end time is known, the system MUST ask the user at start + 60 minutes to stop
  or continue (with a snapshot of the meeting window), act on the answer, and repeat the question
  every 10 minutes while recording continues.
  Only the user's own Telegram chat can answer; an answer for a course that is no longer recording
  gets a short "already stopped" reply and changes nothing.
- **FR-009**: The system MUST save each recording in this project's recordings folder named
  `<course name>_<YYYY-MM-DD>`, and MUST verify the saved file has a video and an audio stream,
  a duration within 2 minutes of the recorded span, and audible sound (peak level above −50 dB).
  If the transfer to the server fails it is retried every 5 minutes for 1 hour and the user is
  alerted; the Mac copy remains the source until a verified server copy exists. A recording cut
  short by a failure is still saved under the same naming rule and reported as partial.
  A file already on the server with exactly the size of the Mac file is reused, not copied again
 .
- **FR-010**: The output MUST be a single video file of the meeting with the meeting's audio.
- **FR-015**: When the Mac is no longer in the meeting, the system MUST identify why from Zoom's
  on-screen message and act within 2 minutes, keeping the recording running meanwhile:
  - host ended the meeting → stop, save, tell the user the course ended;
  - removed by the host → rejoin in a private browser window (from then on the browser's meeting
    window and audio are recorded) and alert the user — at most once per course, later removals
    only alert;
  - network drop or Zoom quit → rejoin in the Zoom app and alert;
  - anything else → send a snapshot with buttons "أوقف" / "ادخل من جديد".
  If no rejoin gets in within 5 minutes, stop, save and tell the user.
- **FR-021**: During a course the system MUST keep the lecture unobstructed: turn on Do Not
  Disturb on the Mac (restored afterwards), dismiss or decline Zoom pop-ups covering the meeting
  (chat, unmute requests), keep speaker or shared-screen view, and restore the meeting window if
  it is minimised (with an alert).
- **FR-022**: While recording, the system MUST check every 5 minutes that recording is active,
  the Mac is in the meeting, the meeting window is visible to the recorder, and meeting audio is
  arriving; it messages the user only when a check fails, with a snapshot of the meeting window.
- **FR-016**: If the scheduler was not running at a step's time, the step MUST run as soon as it is
  back, provided the course has not passed its stop time; opening and starting the recording are
  never skipped.
- **FR-017**: The system MUST keep the Mac and its display awake from the open step until the
  recording is saved, including courses without an end time. It turns on the user's «وضع السكون»
  Shortcut if sleep is not already disabled, verifies it took effect, and restores the previous
  state after saving (never toggles it when the user had it on).
- **FR-019**: After opening the meeting, the system MUST get the Mac into the meeting; if it is
  still not in at the course start (waiting room, not admitted, wrong passcode) it alerts the user
  and keeps trying until start + 10 minutes.
- **FR-020**: Cancelling or rescheduling a course MUST also update or delete its Reminder bot event.
- **FR-023**: Before joining, the system MUST get past Zoom's own prompts without the user: the
  pre-join preview (camera off, mic muted, Join), a display-name prompt (types `ZOOM_NAME`), an
  update prompt (Later), "Join new meeting?" (Cancel). A passcode prompt cannot be solved: the user
  is alerted at once to send the passcode. "Host has not started" and waiting rooms are waited out.
- **FR-024**: During the course the system MUST dismiss Zoom notices over the lecture ("This meeting
  is being recorded" → Continue/Got it; unmute/start-video requests → stay muted / later).
- **FR-025**: The 5-minute health check MUST also cover: OBS not running or crashed (relaunch,
  rebuild the scene, start a new segment; segments are joined at the end), the Mac locked, on
  battery, or under 2 GB free — each alerts the user with a snapshot.
- **FR-026**: The system MUST ask "أوقف ولا أكمّل؟" (with snapshot, every 10 minutes, any button
  removes the buttons) also when (a) the announced end time has passed, (b) there was no meeting
  audio for 10 minutes, or (c) the host left the meeting while others stay.
- **FR-027**: When a meeting ends before its announced end time (e.g. a 40-minute free-plan limit),
  the system MUST keep probing the same link for up to 10 minutes and continue recording if the
  host reopens it; only then is the recording stopped and saved.
- **FR-028**: At the open step the Mac's output MUST be audible to the meeting app: if it is muted
  or below 10%, set it to 15% unmuted and restore the previous level after the recording is
  saved.
- **FR-029**: A failure of an optional comfort step at open (sleep Shortcut, Do Not Disturb, volume)
  MUST NOT stop the meeting from being opened; it is reported and the open step continues.
 
- **FR-030**: After a course's recording is saved, the system MUST quit OBS and Zoom on the Mac —
  and nothing else. If another course starts within 30 minutes they
  stay open.
- **FR-031**: After a real (non-dry-run) recording is saved on the server, the bot MUST ask
  «وين أحفظه؟» with one Arabic button per destination: (the folders listed in `DESTINATIONS`, `config.py`). Nothing is copied before a
  press. A press copies the file there; the server copy in `recordings/` and the Mac copy stay
  (permanent). With no press, the file stays and the question is sent once more after 24 hours.
  A press copies the recording **and** the course's presentation PDFs
  (`<recording name>_العرض*.pdf` in `recordings/`). A file already in the folder with the same name
  and size is not copied again, so a repeated press never makes a `_2` duplicate; a press after a
  PDF was added later copies only what is missing.
- **FR-032**: A Zoom webinar link (`https://<sub>.zoom.us/w/<id>?tk=<token>`, sent after the user
  registers) MUST be opened like a meeting link: the app gets `confno=<id>&tk=<token>`, the browser
  `app.zoom.us/wc/join/<id>?tk=<token>`. The token is the user's registration and is as private as
  a passcode (FR-012).
- **FR-033**: Sending `/snap` (or «لقطة») to the recording bot MUST reply with a current
  screenshot of each course that is opening or recording (HelpServer's page or the Mac's OBS view),
  captioned with the course name and time. With no course running, the bot says so; when a
  screenshot cannot be taken, it says that instead of staying silent. The command is listed in the
  bot's menu.
- **FR-034**: A link sent to the bot while a reminder course is opening or recording but has not
  been admitted yet (`admitted` false) MUST replace the course's link, and the watch then opens the
  new link within its next 30 s check.
- **FR-035**: A PDF sent to the bot (from the user's chat only, at most 20 MB) MUST be saved in
  `recordings/` as `<course>_<date>_العرض.pdf` next to the recording of the course that is
  opening or recording, else the course that started most recently within the last 12 hours; the bot
  confirms with the course name, or says no course matched. Other file types are refused with a
  short message. Like recordings it is never published (FR-012).
- **FR-018**: A course scheduled less than 20 minutes before its start MUST run the readiness
  check immediately and the user MUST be warned that the margin is short.
- **FR-011**: The user MUST be able to list, cancel, and reschedule scheduled courses through Claude.
- **FR-012**: Course links and recordings MUST NOT be sent to any service other than the user's Mac,
  the server, and the meeting itself; secrets MUST be supplied by the user and stored only in `.env`.
- **FR-013**: The project MUST provide simple Arabic setup steps for every Mac-side prerequisite.
- **FR-014**: The system MUST support a dry-run mode on a test link that verifies meeting audio
  present and microphone/system sounds absent.

### Key Entities

- **Course**: name, date, start time, optional end time, link (and passcode if any), time zone,
  status (scheduled / checking / recording / saved / failed / cancelled).
- **Scheduled Step**: course, step type (check, open, start, health, ask, stop), fire time, result.
- **Recording**: course, file name, location, duration, verification result.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: All quickstart validations pass, and the first 3 real courses each produce a saved
  recording from 5 minutes before start until the meeting actually ended (or the user stopped it),
  with no user intervention.
- **SC-002**: When the Mac is not ready, the user is alerted within 1 minute of the check time, at
  least 20 minutes before start.
- **SC-003**: Scheduling a course from an announcement takes the user under 1 minute (send
  announcement + link, confirm).
- **SC-004**: 0 recordings contain the user's microphone or Mac notification sounds, verified in the dry run.
- **SC-005**: Any failed step is reported to the user within 1 minute of the failure.

## Assumptions

- The Mac is `my-mac`, reachable over Tailscale; the user keeps it plugged in and
  logged in during courses.
- Times are in Asia/Riyadh unless the announcement says otherwise.
- Meetings are joined through the Zoom desktop app with "join audio by computer" and "mute mic on
  join" enabled by the user; the fallback after removal is a private browser window; other
  platforms open in a browser.
- Recording requires the Mac to stay unlocked and the meeting window not minimised; the user may
  use other apps meanwhile.
- After a recording is transferred to the server and verified, the Mac copy is kept.
- The recordings folder lives inside this project and is git-ignored.
- One course records at a time.
- No automatic deletion of recordings on server or Mac; the user prunes old files.
- "The skill's folder" in the brief means this project's folder (the project is the skill);
  recordings go to `recordings/` at its root.
- The user keeps the Mac unlocked during a course; covering the meeting window with other apps is
  fine.
- The user grants Accessibility permission once (needed to read Zoom's messages and dismiss
  pop-ups).
- Decided (user, via the planning session): the server is the scheduler and controller;
  the Mac only records. The Reminder bot only shows the course as an event; it does not fire the
  steps (per the Reminder maintainer: per-event approval, ~1 min latency, no button callbacks).
- Alerts and stop/continue buttons use a dedicated Telegram bot for this project.
