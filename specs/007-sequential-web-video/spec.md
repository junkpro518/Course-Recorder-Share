# Feature Specification: Record Web Videos One After Another

**Feature Branch**: `007-sequential-web-video` (spec directory only; no branch created yet)


**Status**: Draft

**Input**: User description: "Record web videos one after another on demand. When the user gives a website address (a lesson page, a video library, a playlist), the system opens it in a browser, finds the video, plays it and records only the video's own window — picture and sound, not the whole browser. When the video ends it stops, saves the file named after the video's title, then moves to the next video and records that too, until there is no next video. Quality must be excellent and verified. If the site needs a sign-in, the system never enters credentials: the user signs in himself. It is a command on demand, not a scheduled course."

## Clarifications

### Session

- Q: How does the user start a sequence, and where does he give the page address? → A: He tells the Claude session (the `course` command); the Telegram bot does not take addresses.
- Q: How long does the system wait at a sign-in page before stopping? → A: No fixed time: it tells the user, waits, and continues when he says he has signed in («سجّلت دخولي»); it ends only if he stops it or a scheduled course needs the recorder.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Record one web video, window only, named by its title (Priority: P1)

The user gives the system the address of a page that holds a video. The system opens the page, finds the video, starts it, and records only the video's own picture and sound — no browser tabs, address bar, page text or desktop around it. When the video ends the recording stops by itself, the file is named after the video's title, checked for quality, saved like a course recording, and the user is told in one Arabic line.

**Why this priority**: This is the whole value in its smallest form. Everything else (several videos, sign-in) builds on one video recorded cleanly.

**Independent Test**: Give a public page with a 3-minute video; the saved file shows only the video, has its sound, is as long as the video, and carries the video's title as its name.

**Acceptance Scenarios**:

1. **Given** a public page with one video, **When** the user gives its address, **Then** the video plays and is recorded without anything of the browser around it, and the recording stops when the video ends.
2. **Given** a recorded video whose title is «درس ١: المقدمة», **When** the file is saved, **Then** its name is that title (kept in Arabic, unsafe file characters replaced), and a second video with the same title gets a numbered name instead of overwriting.
3. **Given** a finished recording, **When** the quality check runs, **Then** the user is told it passed, or told exactly what failed (see FR-008) while the file is kept.
4. **Given** a page where the video must be started by pressing play, **When** the system opens it, **Then** it presses play and does not click anything else on the page (no ads, no pop-ups, no permission prompts).

---

### User Story 2 - Continue to the next videos until the sequence ends (Priority: P2)

After a video ends, the system moves to the next one by itself and records it the same way, one after another, until there is no next video. The system looks at the page to decide how to move: a «next» button, the page's own autoplay, or the list of videos shown on the page, taken in order. The user is told after each video and at the end, and can stop the sequence at any time.

**Why this priority**: This is what saves the user from sitting and starting every lesson by hand; it needs User Story 1 first.

**Independent Test**: Give a page with a list of 3 short videos; three files appear in the list's order, each named by its own title, and the system ends the sequence on its own with a one-line summary.

**Acceptance Scenarios**:

1. **Given** a sequence of 3 videos, **When** the first ends, **Then** the second starts within one minute and is recorded as its own file, and likewise the third.
2. **Given** the last video of the list, **When** it ends, **Then** the sequence ends and the user gets a summary (how many recorded, any that failed, total time).
3. **Given** a page whose «next» goes back to a video already recorded, **When** that happens, **Then** the system stops the sequence instead of recording in a loop.
4. **Given** a running sequence, **When** the user asks to stop, **Then** the current video's recording is saved as it is (marked partial) and no further video starts.
5. **Given** a user-set limit of N videos, **When** N have been recorded, **Then** the sequence ends even if more exist.

---

### User Story 3 - A site that needs the user to sign in (Priority: P3)

Some sites show their videos only to a signed-in user. The system never types a username, password or code. When it reaches a sign-in page (or a session that ended), it tells the user on Telegram, in plain Arabic, and waits. The user signs in himself on the Mac, in the browser the system uses, and the sequence carries on from the same video.

**Why this priority**: Real course sites usually need it, but public pages deliver value first and the sign-in step only adds a pause and a hand-off.

**Independent Test**: Use a page that shows a sign-in form first; the user is told, signs in by hand, and the first video then records without any further action.

**Acceptance Scenarios**:

1. **Given** a site that asks for sign-in, **When** the system reaches the sign-in page, **Then** nothing is typed, the user gets a Telegram message, and recording of that video has not started.
2. **Given** the user has signed in, **When** the page now shows the video, **Then** the sequence continues from that same video with no extra command.
3. **Given** a session that expires in the middle of a sequence, **When** the next video asks for sign-in again, **Then** the user is told again, and the videos already recorded stay saved.
4. **Given** the system is waiting for the user to sign in, **When** the user has not answered, **Then** it keeps waiting with no give-up time, reminding the user on Telegram every 30 minutes, until the user says he has signed in (a «سجّلت دخولي» button) or stops the sequence.
5. **Given** the system is waiting and a scheduled course needs the recorder (FR-013), **When** the course's readiness time comes, **Then** the sequence ends with a summary and what was recorded is kept.

### Edge Cases

- An ad or an intro plays before the video: it is not part of the recording; the system waits for the real video, and tells the user if it cannot tell the two apart.
- The video never starts, or the page shows an error: the system tells the user after a short wait and ends that video as failed; the next one is tried if the page offers it.
- The site pauses the video («هل ما زلت تشاهد؟», a quality popup, a stall): the system resumes it; time spent paused is not recorded as video.
- The video is protected so that its picture records as black or its sound as silence: the quality check fails it, the user is told, and no attempt is made to get around the protection.
- A live stream (no end): out of scope here; it belongs to the stream recording of features 003 and 006.
- Two videos with the same title in one sequence: both are saved, the second numbered.
- A title that is empty or unreadable: the file is named with the sequence's date and the video's number instead.
- A scheduled course is about to start on the same recorder: the sequence never takes the recorder's time (FR-013).
- The recorder, the machine or the network drops in the middle: videos already saved are kept; the unfinished one is reported, and the user can ask to record it again.
- Free disk space is too low: the sequence stops before starting the next video and says so.
- The page has no recognisable video or next control: the user is told what was found and nothing is recorded.

## Requirements *(mandatory)*

### Functional Requirements

**One video (User Story 1)**

- **FR-001**: The system MUST accept, as an on-demand command, a page address, with an optional limit on the number of videos and an optional choice of recorder; it MUST NOT be a scheduled course. The user gives the command to the Claude session (the `course` command); the Telegram bot does not take page addresses, and the address is never sent to Telegram.
- **FR-002**: The system MUST open the page in a browser, find the main video, and start it playing, pressing play when needed and doing nothing else on the page.
- **FR-003**: The recording MUST contain only the video's own picture and sound: no browser tabs, address bar, page text, other windows, desktop, or notifications. The microphone MUST NOT be captured (constitution II).
- **FR-004**: The recording MUST stop when the video ends, detected from the video itself (the player reaching its end or the next video loading), not from a fixed timer; a safety limit of the video's own length plus 60 seconds (or 5 percent if larger), or no playback progress for 90 seconds, MUST end a video that never finishes as failed, and say so.
- **FR-005**: The file MUST be named after the video's title as the page shows it, in Arabic as written, with characters unsafe in file names replaced; an existing name is never overwritten (a number is added); when no title can be read, the name is the sequence's date and the video's number.
- **FR-006**: Each saved file MUST be handled like a course recording: verified, copied to the NAS archive, kept in the recordings folder, and the user MUST be asked «وين أحفظه؟» — once for the whole sequence, after its last video, not once per video.

**Many videos (User Story 2)**

- **FR-007**: After a video ends, the system MUST move to the next one by looking at the page: the page's «next» control, the page's own autoplay, or the list of videos shown on the page taken in order; it MUST record the videos in that order, MUST NOT record the same video twice, and MUST skip a clip that fails (the page error, no start, stall, or a failed quality check), tell the user at once on Telegram with the reason, and carry on to the next one; a failed clip counts toward the user's limit; and MUST end the sequence when there is no next video, the user's limit is reached, the user stops it, or the sequence loops back to a video already recorded.

**Quality (all stories)**

- **FR-008**: Each file MUST pass a quality check before it counts as recorded well: the picture is the video only and full-size (at the video's own displayed size, up to 1080p), moves smoothly at the video's own frame rate with no black or frozen stretch longer than 2 seconds that the video itself does not have; the sound is present for the whole video, clear (no clipping or dropouts), and at normal playback level when the video has sound; and the file's length is within 2 seconds, or 1 percent, whichever is larger, of the video's own length. A file that fails is kept, is clearly marked, and the user is told which check failed and can ask for that video to be recorded again.
- **FR-009**: A video protected so that it records black or silent MUST be reported as failed by FR-008; the system MUST NOT try to bypass the protection, a paywall, or a viewing limit.

**Sign-in and recorders (User Story 3)**

- **FR-010**: The system MUST NEVER enter a username, password, code, cookie or any credential on any page. On a sign-in page or an ended session it MUST tell the user on Telegram and wait, with no give-up time, reminding him every 30 minutes; it MUST continue from the same video when the user presses «سجّلت دخولي» (or the page itself shows the video), and MUST end the sequence only when the user stops it or a scheduled course needs the recorder (FR-013), keeping what was recorded. The sign-in the user makes is kept in a saved browser profile on the Mac only, so it lasts between videos; it is never copied or logged, and it is deleted only when the user asks (`course web-forget`).
- **FR-011**: A public page SHOULD be recorded on HelpServer with the Mac as the fallback (spec 003 rules); a page that needs sign-in MUST be recorded on the Mac, in the browser profile the system uses, where the user signs in himself. The user can choose the recorder explicitly.

**Control and privacy (all stories)**

- **FR-012**: The user MUST be told on Telegram when the sequence starts, after each video (one line: its title, length, quality result), on any problem, and at the end (summary), and MUST be able to stop it at any time by a button or a command; stopping saves the current video as it is, marked partial, and starts none after it.
- **FR-013**: The sequence MUST NOT take a recorder's time from a scheduled course: it never starts a video that would run into a course's readiness check on the same recorder, and it ends with a summary saying what remains.
- **FR-014**: The page address MUST NOT appear in any log, message, notification or status output (spec 001 FR-012; constitution III); the video's title may be shown. Recordings are never published.
- **FR-015**: The system MUST check free disk space before each video (the same readiness rule as courses) and stop with a clear message when it is too low.
- **FR-016**: Videos already saved MUST survive a restart of the service, a dropped network or a stopped recorder; the unfinished video is reported, never silently lost (constitution I).

### Key Entities

- **Sequence**: one run of the command: the page, the chosen recorder, the optional limit, its state (running, waiting for sign-in, stopped, ended), its videos, and its summary. Holds the address privately.
- **Video (clip)**: one recorded video: order in the sequence, title, file name, length, quality result (passed or the failed check), whether partial.
- **Sign-in wait**: the pause when a page asks the user to sign in: since when, when the user was last reminded, and whether he has said he signed in.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A public sequence of 3 videos is recorded with no step by the user after the command, producing 3 files in the page's order, each named by its own title.
- **SC-002**: In every saved file, 100% of sampled frames show only the video (no browser tabs, address bar or desktop).
- **SC-003**: The file is never shorter than the video's own length (beyond 2 seconds or 1 percent) and never longer by more than the recorder's start and stop slack (about 6 seconds in all: a still frame before play and after the end, no lost second of the video), for at least 95% of videos in a 10-video test; the rest are reported, not silently accepted.
- **SC-004**: Every video that has sound has audible sound for its whole length in the file; none is silent, clipped or carries the microphone or other computer sounds.
- **SC-005**: No file contains a black or frozen stretch longer than 2 seconds that the source video does not have, or it is marked failed and the user told.
- **SC-006**: After the user signs in once, a sequence of at least 5 videos continues to the end with no further action from the user.
- **SC-007**: Searching every log, message and status output of a test sequence for the page address finds nothing.
- **SC-008**: Across a test that overlaps a sequence with a scheduled course, the course is recorded in full every time.
- **SC-009**: After the user asks to stop, the current video is saved and no further video starts within 30 seconds.

## Assumptions

- Recording takes the video's own playing time (a one-hour video takes one hour); the system plays at normal speed and does not download or speed up videos.
- Only what the user is allowed to watch is recorded: the user's own access, no paywall, protection or limit is bypassed.
- Sign-in is only ever done by the user, on the Mac, in the browser profile the system uses; HelpServer holds no sign-in (constitution II).
- The video's own sound is recorded; the microphone and computer notification sounds are not (constitution II; on the Mac, Do Not Disturb as for courses).
- The recorder starts a little before the video plays and stops a little after it ends. So the file may be longer than the video by that slack, and a still first or last frame of that length is not a fault; the file is never shorter than the video (beyond max(2 s, 1 %)), and a still stretch inside the video is still a fault.
- A page video whose length the page does not report (a live stream) is recorded until it ends or the user stops it; only the stall rule (FR-004) protects it.
- On the Mac the video is never made full screen (the user keeps working): the video fills its own normal Chrome window, the recorder captures that window alone and cuts the browser's tab strip and address bar off the picture, so the page address is not in the recording. Full screen is used only on HelpServer's virtual screen.
- User decision: sign-in may happen on HelpServer instead of the Mac. That needs a constitution amendment (principle II: no sign-in on HelpServer), a persistent profile there, and a way for the user to see and use HelpServer's screen; it is a separate feature, not part of 007. Until then a sign-in page moves the sequence to the Mac (FR-011). **Superseded by feature 008:** sign-in now happens on HelpServer by the user's own hands, and a sign-in page no longer moves a HelpServer sequence to the Mac.
- One sequence runs at a time; a second command while one runs is refused with a clear message.
- Live streams and YouTube/Zoom/Webex are out of scope; they belong to features 003, 004 and 006.
- Only the page the user named is opened; the system does not follow links to other sites.
- A re-record of a failed video is asked for by the user (a button or the command), not done automatically, because it costs the video's full playing time again.
- Constitution check: allowed by principle II («a web page the user named», amended 5.0.0); principles I, III, V (a dry run on a public page before real use), and VI are respected (FR-014, FR-016, SC-007).
- The Telegram bot is the user's interface for progress and stop, as for courses; an MCP front for this command is left to feature 006.
