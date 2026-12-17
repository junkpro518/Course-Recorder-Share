# Feature Specification: Record Signed-In Website Videos on HelpServer

**Feature Branch**: `008-signed-in-web-recording`


**Status**: Draft

**Input**: User description: "Record signed-in website videos on HelpServer. The user signs in once by himself through the HelpServer screen-sharing browser, then web-video sequences (feature 007) on HelpServer reuse that saved sign-in instead of a clean browser, so sites that need sign-in record on HelpServer. Courses keep priority over the sign-in browser. Recordings of a site with several programs go into one folder per program, and each recording is followed to its end by the system, with progress and result reported per video. Never type credentials; never print the page address."

## Clarifications

### Session

No question to the user was needed: the two open points below are settled by rules the project already has (constitution VI, spec 007) and by the user's decisions of and.

- Q: FR-008 says the sign-in browser «refuses to open» during a course. That tool belongs to HelpServer's own session, and this project must not modify it (constitution VI). Who enforces the refusal? → A: This project gives the user its own command to open the sign-in browser (it checks first, then calls HelpServer's tool unchanged). The tool itself stays untouched; if the user opens it directly, FR-007 still closes it before any course or sequence. So a course is safe either way.
- Q: May the sign-in browser and a recording use the same saved browser data at the same moment? → A: No. They never run together: the recorder uses the saved data only after the sign-in browser is closed (FR-007), and the sign-in browser never opens while a recording uses it (FR-008).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A sequence on HelpServer uses the sign-in the user made (Priority: P1)

The user opens HelpServer's screen from the Mac, signs in to a site himself, and closes it. Later he gives the system the page address (spec 007's `course web`). The system records on HelpServer in the same browser data the user signed in with, so the site shows the videos without asking to sign in again, and the first video records with no further step from the user.

**Why this priority**: Without it, any site that needs sign-in cannot be recorded on HelpServer, and the Mac is tied up for hours.

**Independent Test**: Sign in by hand on a site that shows videos only to signed-in users, close the screen, run a one-video sequence on HelpServer: the video records and no sign-in wait is raised.

**Acceptance Scenarios**:

1. **Given** the user signed in on HelpServer's screen and closed it, **When** he starts a sequence on HelpServer for that site, **Then** the first video plays and is recorded with no sign-in message.
2. **Given** a saved sign-in that has expired, **When** the site shows its sign-in page, **Then** nothing is typed, the sequence stays on HelpServer (it does not move to the Mac), it frees the virtual screen so the user can open the sign-in browser, the user is told on Telegram, and the system waits as spec 007 FR-010 says; after the user signs in again and presses «سجّلت دخولي», the sequence takes the screen back and continues from the same video.
3. **Given** nothing was saved yet, **When** a sequence reaches a sign-in page, **Then** the same wait applies and the message tells the user how to open HelpServer's screen.
4. **Given** the user asks to forget saved sign-ins, **When** it is done, **Then** none remains on HelpServer or the Mac.

---

### User Story 2 - Courses always win over the sign-in browser (Priority: P1)

HelpServer's screen sharing and the recording use the same virtual screen. When a course (or a sequence) needs the recorder, any open sign-in browser is closed first, so the course is never skipped or delayed because the user left it open.

**Why this priority**: Never missing a lecture is the project's first principle.

**Independent Test**: Leave the sign-in browser open, let a test course reach its readiness time on HelpServer: the browser closes, the course records on HelpServer, not on the Mac.

**Acceptance Scenarios**:

1. **Given** the sign-in browser is open, **When** a course's readiness time comes, **Then** it is closed, the user is told in one Arabic line, and the course is recorded on HelpServer.
2. **Given** the sign-in browser is open and the user starts a sequence, **When** it starts, **Then** the browser is closed first (the user's sign-in is kept) and the user is told.
3. **Given** the user tries to open the sign-in browser while a course or sequence is recording or about to start, **When** he does, **Then** it refuses with a plain reason and nothing is disturbed.

---

### User Story 3 - One folder per program, and each video followed to its end (Priority: P2)

On a site made of several programs (each with weeks and lessons), the user gives the system the programs page. It records the video lessons of each program in order and saves them in a folder named after that program. For every video the system reports when it starts, how far it is, and its quality result when it ends, so the user (or the Claude session) can follow every recording until it is done.

**Why this priority**: It turns a long manual job (dozens of lessons) into one command with a tidy result, but needs Story 1 first.

**Independent Test**: Give a site with 2 programs of 2 videos each: two folders appear, named after the programs, each with its videos in order; the status shows the current video and elapsed time during the run, and a line arrives after each video.

**Acceptance Scenarios**:

1. **Given** a site with several programs, **When** the sequence runs, **Then** each program's videos are saved in a folder named after that program, in the page's order, locally and in the NAS archive.
2. **Given** a lesson that has no video (reading, rules, practice), **When** the system reaches it, **Then** it is skipped and listed in the summary; it is not a failure.
3. **Given** a running sequence, **When** the user asks for status, **Then** it shows the program, the video's title, its state (playing, checking, saved, failed), elapsed time and how many remain, and never the page address.
4. **Given** a video fails its quality check, **When** it ends, **Then** the user is told at once with the reason, the file is kept, and the next video continues.
5. **Given** a program's name is empty or unreadable, **When** its first video is saved, **Then** its folder is named by the order number instead.

### Edge Cases

- The user leaves the sign-in browser open for a long time: it closes by itself (30 minutes); the sign-in he made stays.
- The Tailscale connection to HelpServer's screen drops while the user is signed in there: the browser keeps running until its own limit; nothing is lost.
- HelpServer is off or taken by a course when a sequence starts: the sequence waits or moves to the Mac as spec 003/007 rules say; it never takes the recorder from a course.
- A lesson page opens a video the user has already recorded in the same sequence: it is not recorded twice (spec 007 FR-007).
- Two programs have the same name: the second folder is numbered, nothing is overwritten.
- A program name has characters unsafe in file names: they are replaced, Arabic kept as written.
- The site logs the user out because the same account is open in two places: the sequence meets a sign-in page and waits (Story 1 scenario 2).
- The disk is nearly full: the sequence stops before the next video and says so (spec 007 FR-015).

## Requirements *(mandatory)*

### Functional Requirements

**Sign-in kept on HelpServer (Story 1)**

- **FR-001**: The system MUST NEVER type or enter any username, password, code, cookie or other credential on any page, on any machine. Signing in is only ever done by the user with his own hands.
- **FR-002**: A sequence recorded on HelpServer MUST use the same saved browser data the user signed in with through HelpServer's screen sharing, so a site that remembers the sign-in shows its videos without asking again. Other recordings of HelpServer (courses, public pages) MUST NOT depend on, read or change that saved data.
- **FR-003**: The saved sign-in MUST stay on HelpServer only: never copied to another machine, logged, sent in a message, or committed; it is protected for the user's account alone.
- **FR-004**: When a sequence meets a sign-in page, it MUST wait as spec 007 FR-010 says (no give-up time, a reminder every 30 minutes, continue when the user says he signed in), and the message MUST tell the user in plain Arabic how to open HelpServer's screen; the page address is not in the message.
- **FR-005**: The user's command to forget saved sign-ins (spec 007 `course web-forget`) MUST also remove the sign-in saved on HelpServer, and say what it removed.
- **FR-006**: A sequence on a site that needs sign-in MUST be recorded on HelpServer, and a sign-in page met on HelpServer MUST NOT move it to the Mac (this replaces spec 007 FR-011's move); the Mac stays the fallback only when HelpServer fails (spec 003), where the user signs in on the Mac as in spec 007.
- **FR-016**: While a HelpServer sequence waits for the user to sign in, it MUST release the virtual screen (end the recorder's browser and screen), so the sign-in browser can open; when the user says he signed in, it MUST close the sign-in browser, take the screen and the saved sign-in back, and continue from the same video. The waiting state does not count as «recording» for FR-008.

**Courses first (Story 2)**

- **FR-007**: Before a course's readiness check, and before a sequence starts, on HelpServer the system MUST close the sign-in browser if it is open, tell the user in one Arabic line, and only then continue. A closed sign-in browser keeps the user's saved sign-in.
- **FR-008**: The project's own command for opening the sign-in browser MUST refuse while a course or a sequence is recording, or when a scheduled course's readiness time on HelpServer is within the next 60 minutes, and say why. It calls HelpServer's screen-sharing tool without changing it; opening that tool directly is still made safe by FR-007. (The 60-minute margin is the project's course-preparation window; it covers the virtual screen start and the checks.)
- **FR-009**: A course MUST be recorded on HelpServer, not moved to the Mac, because of an open sign-in browser; the sign-in browser MUST never be the reason a course is skipped, late or short.

**Folders and following (Story 3)**

- **FR-010**: On a site with several programs, the system MUST save each program's videos in a folder named after the program as the page shows it, locally and in the NAS archive, in the page's order; unsafe characters are replaced, Arabic is kept, and an existing folder or file is never overwritten (a number is added).
- **FR-011**: Lessons without a video MUST be skipped, listed in the final summary, and not counted as failures.
- **FR-012**: For every video the system MUST report: a line when it starts (program, title, position), progress available on demand (state, elapsed time, videos remaining), and a line when it ends (title, length, quality result of spec 007 FR-008).
- **FR-013**: A video that fails its quality check, a page error, or a stall MUST be reported at once with the reason and skipped; the sequence continues; the file (if any) is kept.
- **FR-014**: All of spec 007's rules keep applying: no page address in any log, message or status; recordings never published; one sequence at a time; stop at any time; no fixed give-up time while waiting for sign-in.
- **FR-015**: The destination question («وين أحفظها؟») MUST be asked once per sequence after its last video, as in spec 007 FR-006, and the answer applies to all folders.
- **FR-017**: In a programs run, the lessons of a program MUST come from the program page's own full list (folded sections opened, page scrolled), not only from each page's «next» link, so no lesson in a folded section is missed; lessons already recorded in earlier runs MUST be skipped (resume), and a program whose lessons are all recorded MUST be passed over. Addresses stay private.
- **FR-018**: A clip recorded on HelpServer MUST be joined, quality-checked (at the lowest priority) and copied to the NAS ON HelpServer, and MUST NOT be copied to the VPS. The VPS reads only the numbers. A file name already on the NAS MUST never be overwritten. A clip that fails its check or its NAS copy stays on HelpServer to be looked at. The destination question is skipped when no local copy exists.

### Key Entities

- **Saved sign-in (HelpServer)**: the browser data the user created by signing in through HelpServer's screen; one per HelpServer; holds no credential the system knows; removable on request.
- **Sign-in browser session**: one opening of HelpServer's screen by the user: since when, when it auto-closes, who closed it (the user, the time limit, a course, a sequence).
- **Program folder**: the folder of one program: its name, the order of its videos, how many recorded, skipped or failed.
- **Sequence / Video**: as in spec 007, with the program the video belongs to.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: After the user signs in once on HelpServer's screen, a one-video sequence on a site that needs sign-in records on HelpServer with zero steps by the user and no sign-in message.
- **SC-002**: With the sign-in browser left open, a test course at its readiness time is recorded in full on HelpServer, never skipped, late or moved to the Mac, in every one of 3 trials.
- **SC-003**: Searching every log, message, status output and recorded file name of a test sequence for the page address, a username, a password or a session value finds nothing.
- **SC-004**: In a test with 2 programs of 2 videos, 100% of the videos are in the folder named after their program, in the page's order, locally and in the NAS archive.
- **SC-005**: For every video of a test sequence the user receives a start line and an end line with its quality result, and the status shows its progress within 30 seconds of asking.
- **SC-006**: After «forget», a new sequence on the same site waits for sign-in (nothing remained saved), on HelpServer and on the Mac.
- **SC-007**: The sign-in browser closes within 60 seconds of a sequence start or a course's readiness time, in every trial.

## Assumptions

- The screen sharing (`hs-screen`) already exists, built by HelpServer's own session: it opens a browser on HelpServer's virtual screen, reachable only over Tailscale with a password the user chose, with its own persistent browser data, and closes by itself after 30 minutes. This feature does not rebuild it; it connects the recorder to its saved data and handles the clash over the virtual screen.
- **Constitution**: principle II («MUST NOT enter any credential … on any page» on HelpServer) and the operating constraint «HelpServer never signs in to a meeting account» are about the *system* entering credentials. The user signing in with his own hands on a *website* account is a different act and needs an explicit amendment before the plan: the system never signs in; the user may, on HelpServer, on websites he named; meeting accounts stay out. The plan must include this amendment (MAJOR/MINOR per governance), recorded in the constitution's Sync Impact Report. It also adds the privacy rule of FR-003.
- Spec 007's note «HelpServer holds no sign-in» is superseded by this feature once the amendment is approved.
- The program a video belongs to is read from the page (its parent title), not guessed; when a site shows no program title, one folder named by the sequence's date is used.
- The user, or the Claude session on his behalf, follows each video through the per-video lines and the on-demand status; the system itself does not need a human to be watching.
- The Claude browser extension on HelpServer's browser is a tool for the Claude session to explore pages; it is not part of the recorder and is not required by this feature.
- Recording takes the video's own playing time; the site's lessons are played at normal speed; no paywall, protection or limit is bypassed.
- One sequence at a time; courses outrank sequences, which outrank the sign-in browser.
- The sign-in is the user's own account and own access; the system does not share or publish the account, the lessons or the recordings.
