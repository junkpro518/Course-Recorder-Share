# Feature Specification: HelpServer Recorder (primary) with Mac Fallback

**Feature Branch**: `003-server-recording-fallback`


**Status**: Draft

**Input**: User description: "Server-side recording fallback (feature 003). When the Mac cannot record a scheduled course — because it is already recording another course at the same time (overlap), or the Mac is asleep/off/unreachable at the readiness check and does not recover — the VPS server itself joins the meeting in a headless browser as the user's display name with mic and camera off, records the meeting screen and audio into recordings/ named «course name_date», detects the real meeting end, verifies the file, and then follows the same post-save flow (Telegram «وين أحفظه؟» buttons, FR-031). User decisions: server records only when the Mac is busy (not as a permanent backup, not as a replacement); Zoom first (web client), links via reminder notes. Constraints: at most one server recording at a time; never log/send the meeting link; no mic. Telegram alerts in simple Arabic when the server takes over and when it saves."

## Clarifications

### Session

> **Pivot (user, later the same day)**: HelpServer is the PRIMARY recorder for every course; the Mac
> is the fallback when HelpServer fails; the VPS stays the brain (schedule, Telegram, intake) and
> never records; final recordings are archived on the user's NAS; HelpServer's browser must look
> like a normal computer. Answers below that assumed "Mac first" are superseded by this pivot.

- Q: When the Mac is asleep at the check, when does the server take the course? → A: At the open time (start − 10 min), leaving 10 minutes to fix the Mac.
- Q: If the Mac fails during the recording, does the server continue? → A: Yes — the server joins and records the rest; both parts are joined into one file.
- Q: Which machine is "the server" for recording? → A: The helper server (HelpServer, Tailscale, managed by its own session); the VPS stays the brain that schedules and controls it.
- Q: If HelpServer is unreachable, does the VPS record instead? → A: No — the user is alerted only.
- Q: If HelpServer drops while recording? → A: Alert at once; when it is back and the course is still on, rejoin and continue; the parts are joined at the end.
- Q: Mac not ready at open time and HelpServer unavailable too? → A: Alert, then keep trying both every 2 minutes until the course's end; whichever comes back first records.
- Q: Where does the brain run? → A: On the VPS (scheduling, Telegram, intake); HelpServer records.
- Q: When does the Mac record? → A: Only when HelpServer fails (unavailable, cannot join, blocked/removed, or drops mid-course).
- Q: Where are final recordings kept? → A: On the NAS (plus the existing VPS copy needed for the «وين أحفظه؟» buttons).
- Q: Should HelpServer's browser look like a normal device? → A: Yes — full browser on a virtual screen, Arabic language, Riyadh time zone, normal screen size, joins under the user's name.
- Q: After a takeover, does recording switch back? → A: No. Whoever took over records to the end; the one that came back stops and leaves; earlier parts are kept and joined.
- Q: Does the server sign in to Zoom with the user's account? → A: No — it joins as a guest under the user's name; a meeting that needs sign-in triggers an immediate alert.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - HelpServer records every course (Priority: P1)

The user schedules a course as today. At the open time HelpServer — not the Mac — joins the
meeting as a guest under the user's name (mic and camera off) in a browser that looks like an
ordinary computer, records the meeting picture and sound, stops on the real end, and the file is
saved, archived on the NAS, and offered to the «وين أحفظه؟» buttons.

**Why this priority**: the user chose HelpServer as the main recorder; the Mac is only a backup.

**Independent Test**: a test meeting is recorded end to end by HelpServer with the Mac switched off.

**Acceptance Scenarios**:

1. **Given** a scheduled course and HelpServer free, **When** start − 20 min arrives, **Then** HelpServer's readiness is checked (Mac checked quietly as the backup).
2. **Given** HelpServer is ready, **When** start − 10 min arrives, **Then** it joins the meeting (a waiting room before the start is normal) and records by start − 5 min.
3. **Given** HelpServer is recording, **When** the host ends the meeting, **Then** it stops, the file is saved as «course name_date», verified, archived on the NAS, and «وين أحفظه؟» is asked.

---

### User Story 2 - The Mac takes over when HelpServer fails (Priority: P2)

HelpServer is off, out of resources, cannot join (sign-in wall, captcha, blocked, page error),
is removed and cannot rejoin, or stops answering mid-course. The Mac takes over with today's flow
(Zoom app + OBS) and records the rest; parts are joined.

**Why this priority**: without it a HelpServer failure loses the lecture (principle I).

**Independent Test**: block HelpServer before a test course → the Mac records it; cut HelpServer
mid-course → after 3 minutes the Mac joins and the final file is joined from both parts.

**Acceptance Scenarios**:

1. **Given** HelpServer is not ready at start − 20 min, **When** the Mac is ready, **Then** the course moves to the Mac at once and the user is told.
2. **Given** HelpServer reports sign-in/captcha/blocked/error while joining, **When** detected, **Then** the Mac opens the meeting immediately and the user is told why.
3. **Given** HelpServer is recording, **When** it stops answering for 3 minutes in a row, **Then** the Mac joins and records the rest; at the end both parts are joined; if HelpServer returns it does not resume.
4. **Given** neither is ready, **When** the open time arrives, **Then** the user is alerted and both are retried every 2 minutes until the course end; the first ready one records.

---

### User Story 3 - Two courses at the same time (Priority: P3)

Two courses overlap: HelpServer records the one that starts first and the Mac records the other.

**Why this priority**: rarer than failures, but it was the original trigger (21/10).

**Independent Test**: two overlapping test meetings → both saved with meeting audio.

**Acceptance Scenarios**:

1. **Given** course A is on HelpServer, **When** an overlapping course B is added, **Then** B is assigned to the Mac and the user is told; a third overlapping course is refused.

---

### Edge Cases

- HelpServer has too little memory or disk (below FR-011e) → it is not ready → Mac (FR-004).
- The host removes HelpServer's participant → rejoin once; if refused → Mac takes over.
- The meeting ends earlier/later than announced → spec 001 end rules (real end only; ask at the announced end; every 10 minutes).
- Parts overlap by a few seconds at a takeover → keep both, join in time order, trim nothing.
- The VPS daemon restarts while HelpServer records → recording continues; the daemon re-attaches from stored state.
- The NAS is unreachable after saving → the VPS copy stays; the archive copy is retried every 30 minutes for a day, then the user is alerted.
- A course whose overlapping partner is on the Mac and HelpServer then fails → the Mac keeps its own course; the user is alerted that the other course has no recorder.
- Dry runs can target either recorder.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Every course MUST have a recorder: "server" (HelpServer, default) or "mac".
- **FR-002**: A course that overlaps a HelpServer course MUST be assigned to the Mac if no Mac course overlaps it; otherwise it is refused with the existing overlap alert.
- **FR-003**: Whoever takes over a course records it to the end; there is no switching back. The one that came back stops recording and leaves the meeting; its earlier parts are kept.
- **FR-004**: If HelpServer is not ready at the readiness check (start − 20 min, retried every 2 min), the course MUST move to the Mac as soon as the Mac is ready, and the user is told.
- **FR-004a**: If HelpServer stops answering for 3 consecutive minutes while recording (every 30-second watch fails), the Mac MUST join and record the rest; parts from both are joined in time order into one «course name_date» file (marked as joined from two recorders; partial if minutes are missing). Every failed watch MUST be logged (count and elapsed time, never the link). Silence only means the VPS cannot reach HelpServer, not that it stopped: its recorder keeps running on its own.
- **FR-004e**: After a takeover for silence, HelpServer is left recording (it may be fine; stopping it on return would lose the minutes before the Mac starts). When the course stops, HelpServer's still-running recording MUST be stopped cleanly before its pieces are collected, so its last piece is complete. FR-003's "the one that came back stops" is met at that moment.
- **FR-004f**: When the parts are joined after a takeover, HelpServer's pieces count as covering the time from its recording start to the sum of their durations. A Mac part is trimmed by the time it overlaps that coverage, and dropped when the coverage already reaches the stop time within 2 minutes. The final file never repeats a minute (a saved file much longer than the recorded span is a defect).
- **FR-004b**: If neither is ready at the open time, the user MUST be alerted and both retried every 2 minutes until the course end (announced end, or start + 3 h); the first ready one records.
- **FR-004c**: If HelpServer cannot get in (sign-in required, captcha, blocked, page error) or is removed and its single rejoin fails, the Mac MUST open the meeting immediately and the user is told the reason with a snapshot of HelpServer's screen.
- **FR-005**: HelpServer MUST join at start − 10 min under the user's display name, as a guest (never signing in), with microphone and camera off, and start recording by start − 5 min.
- **FR-005a**: HelpServer's browser MUST present as an ordinary computer: a full (non-headless) browser on a virtual screen of normal size, Asia/Riyadh time zone, no automation banners; page language English, because the join/end detection reads English labels (Arabic labels would break it).
- **FR-006**: HelpServer's recording MUST contain only the meeting picture and the meeting audio; no microphone input exists there.
- **FR-007**: HelpServer MUST detect in-meeting, waiting room, removed and ended states, and follow spec 001's end rules (FR-007/FR-008/FR-015/FR-026a).
- **FR-008**: After stopping, the file MUST be pulled to the VPS `recordings/` as «course name_date», verified, archived on the NAS, deleted from HelpServer, and then «وين أحفظه؟» (spec 001 FR-031) asked.
- **FR-008a**: The NAS copy is a permanent archive; failure to reach the NAS MUST NOT block saving or the buttons (retry every 30 min for 24 h, then alert).
- **FR-009**: The user MUST be alerted in Arabic, with course name, weekday and time, on: takeover by the Mac (with reason), recording start, any failure, save.
- **FR-004d**: A course MUST NOT move to the Mac while the Mac is opening, recording or saving another course. It stays on HelpServer, which is retried every 2 minutes, and the user is told once; the Mac takes it as soon as it is free. A failed HelpServer join (for example a DevTools timeout) is retried once after 15 seconds before any move.
- **FR-010**: If HelpServer is not in the meeting 5 minutes after the start (and no takeover happened yet), the Mac MUST take over (FR-004c) and the user is alerted with the reason.
- **FR-011**: HelpServer records at most one course at a time; the Mac records at most one.
- **FR-011a**: HelpServer's availability MUST be checked before each server step with its `available.sh` (5 s limit). The VPS itself never records.
- **FR-011d**: After each course HelpServer MUST be left clean: browser, virtual screen, audio sink and private browser profile stopped/removed; parts deleted once pulled.
- **FR-011e**: HelpServer is "ready" when it answers, is not recording another course, has ≥ 5 GB free disk and ≥ 1.5 GB free memory, and its virtual screen :99 is not held by another program. The recorder only ever stops the processes it started itself (`.pids`); if :99 is taken when opening, opening fails and the Mac takes over.
- **FR-012**: The meeting link MUST NOT appear in any log or message, nor in HelpServer's process list, shell history or files that outlive the course.
- **FR-013**: `course list` and `status` MUST show each course's recorder.
- **FR-014**: A dry run MUST be able to target HelpServer or the Mac (constitution V).
- **FR-015**: A course MAY have a YouTube link (the live stream of the same course), taken from any youtube.com / youtu.be link in the reminder notes or given with `course add --youtube`; it is never taken from Telegram messages. When HelpServer was inside the Zoom meeting and then the meeting is lost (removed and the single rejoin fails, or outside it for longer than the rejoin limit) and a YouTube link exists, HelpServer MUST leave Zoom and open the YouTube link in the same browser, start the stream playing with sound, and keep the same ffmpeg recording running (no cut), and the user is told. If the stream is not playing within 2 minutes, the Mac takes over (FR-004c). It does not apply when HelpServer never got into the meeting or when the VPS lost contact with HelpServer. While on YouTube the watch checks the stream is playing; a stream that ended follows the same end rules as a meeting that ended (spec 001 FR-007). The YouTube link follows FR-012.

### Key Entities

- **Course**: gains `recorder` ("server" | "mac"), set at add/sync (overlap) or at a takeover; and an optional `youtube` link and a `via_youtube` flag (FR-015).
- **Recording sources**: ordered parts per recorder (`server` / `mac`) used to build the final file; takeover time and reason.
- **Archive**: NAS location of the final file and its copy status.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A test meeting is recorded completely by HelpServer with the Mac off; the file has the meeting audio and picture.
- **SC-002**: When HelpServer is blocked before the start, the Mac is recording no later than the course start.
- **SC-003**: When HelpServer drops mid-course, the final file is missing no more than 4 minutes.
- **SC-004**: A 90-minute HelpServer recording completes without running out of memory or disk.
- **SC-005**: No meeting link appears in logs, process lists or Telegram messages.
- **SC-006**: Every saved recording is on the NAS within 24 hours, or the user was alerted.

## Assumptions

- HelpServer stays awake and online (sleep disabled); the VPS stays the brain.
- Zoom's web client is the first target; Webex (planned next) uses the same flow through its web page.
- The Mac fallback reuses spec 001's Mac flow unchanged.
- NAS access needs a dedicated limited key that the user approves and HelpServer's session creates; until then the archive step alerts and the VPS copy remains.
- HelpServer resources allow one recording at a time; files leave it right after the course.
- YouTube may refuse or challenge an automated browser on a server address; FR-015 is first proven with a dry run on a real stream, and a failure there falls back to the Mac like any other.
- Constitution amendment (MAJOR): primary recorder becomes HelpServer; recordings may be stored on the user's NAS.
