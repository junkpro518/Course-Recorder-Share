# Course-Recorder Constitution

## Core Principles

### I. Never Miss a Lecture

A missed or silent recording is the primary failure. Every scheduled step (readiness check of the recorder,
opening OBS and the course link, starting and stopping the recording, transferring the file) MUST
verify its own result, and every failure MUST alert the user on Telegram immediately with a
plain-Arabic action they can take. The readiness check MUST run from a machine that is awake
independently of the recorders, because a sleeping machine cannot report that it is asleep. Reliability
work takes priority over new features.

### II. Meeting and Stream Only

Recordings MUST contain only the picture and sound of what the user scheduled: a meeting window,
a YouTube stream or video, or a web page the user named (feature 006). The microphone MUST NOT
be captured, ever. On the Mac, notification sounds MUST be silenced (Do Not Disturb) for the
course and the conferencing client MUST join with the microphone muted; capture uses OBS's native
macOS capture; no virtual audio drivers (e.g. BlackHole) are installed.
On HelpServer (primary recorder, feature 003) the file holds the page's picture and its audio
only; HelpServer has no microphone input and joins meetings as a guest with microphone and camera
off. The system MUST NOT enter any credential, passcode or sign-in code on any page, on any
machine, ever. The user MAY sign in with his own hands, through HelpServer's screen-sharing
browser, to website accounts he named; that sign-in is kept in HelpServer's saved browser data
and used by web-video sequences (feature 008). Meeting accounts (Zoom, Webex and the like) MUST
NOT be signed in on HelpServer. The Mac rules above apply when the Mac records as the fallback.
Desktop apps are outside this principle until a later feature adds them.

### III. Private by Default

Course links and recordings MUST NOT be published, uploaded, or shared anywhere outside the
user's own machines (the Mac, the VPS, HelpServer) and the storage destination the user chose
at setup: a folder on the recording machine, their own NAS, or their own cloud storage
reached through rclone (feature 009). Nothing is sent to any other place, and the choice is
the user's alone. Cloud logins live only in rclone's own configuration on the recording machine and
are never copied, logged or committed by this project. Secrets (Telegram token, obs-websocket password, keys) live only in `.env`
(chmod 600) or the user's keychain, are provided by the user, and never enter git or logs.
Exception: a link the user writes in their own Reminder-bot reminder
notes may stay there; this project still never repeats it in its own messages or logs.
No MCP or agent interface of this project (feature 006) may return a link, passcode or token in
any response, log line or notification; such an interface accepts them as input only.
The sign-in the user makes on HelpServer (feature 008) stays on HelpServer only: it MUST NOT be
copied to another machine, logged, sent in any message or committed, and is deleted only when
the user asks.

### IV. Simplicity

Plain scripts and the fewest dependencies that do the job. No speculative features,
configurability, or abstractions that the current spec does not require. Reuse what the Mac and
server already provide (OBS, obs-websocket, SSH over Tailscale, the OS scheduler).

### V. Verified End-to-End

No real course is trusted to the system before a full dry run on a test link passes: scheduled
trigger → Mac check → OBS + link open → record → stop → file saved under the course name and
date. The dry-run output MUST be checked to contain the meeting's audio and no microphone or other
Mac sounds.
Any change to the recording path repeats this dry run.

### VI. Isolation

This project MUST NOT modify any other project. Integration with the Reminder bot happens only
through its MCP tools or messages to its session.

## Operating Constraints

- Recording hosts: **HelpServer** (primary; Linux machine on Tailscale, `ssh recorder`) and the user's
  Mac (`my-mac`, Tailscale `100.64.0.1`) as the fallback when HelpServer fails.
  Control host: the VPS, which never records. All talk over Tailscale only; nothing is exposed to
  the public internet. The system never signs in anywhere; the user may sign in to website
  accounts on HelpServer by his own hands; meeting accounts are never signed in there.
- Recordings are stored in this project's folder, named by course name and date, and kept at the
  destination the user chose at setup (a folder on the recording machine, rclone storage, or a NAS).
- Any step that needs the user's hands on the Mac is documented as short, plain-Arabic steps.
- All user-facing messages are in simple Arabic.

## Development Workflow

Spec Kit workflow per `CLAUDE.md` / `AGENTS.md`: specify → clarify → plan → agent context update →
checklist → tasks → tasks to issues → analyze → implement → converge. Behaviour not covered by the
spec is asked of the user when it affects product behaviour, security, or data; minor details are
recorded under Assumptions.

## Governance

This constitution overrides other practices in this project. Amendments are made through
`/speckit-constitution`, versioned semantically (MAJOR: principle removed or redefined; MINOR:
principle or section added; PATCH: wording), and dated. Every plan's Constitution Check and every
review MUST verify compliance with the principles above.

**Version**: 7.0.0 | **Ratified**: | **Last Amended**: 2026-12-18
