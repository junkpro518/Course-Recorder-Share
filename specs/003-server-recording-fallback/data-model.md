# Data Model: HelpServer Recorder with Mac Fallback

## Course (extended)
- `recorder`: `"server"` (HelpServer, default) | `"mac"`. Set at add/sync (overlap → Mac) or at a
  takeover (→ Mac). Never switches back (FR-003).
- `steps.server_parts`: HelpServer part paths (kept across a takeover; pulled first and joined
  before the Mac's segments, re-encoded to one 1080p stream).
- `steps.takeover`: `{"at": iso, "reason": "offline"|"busy"|"disk"|"memory"|"signin"|"captcha"|"blocked"|"error"|"gone"|"failed"|"removed"|"dropped"|"not_in_meeting"}`.
- `steps.record_started_at`: first recording start, kept across a takeover (verify spans both).
- `server_silent_since`: first failed HelpServer watch during recording (cleared on success).
- `recording.archive`: `{"done": bool, "tries": n, "first_try": iso, "next_try": iso|null, "at": iso}`.

## Rules
- One course per machine at a time (schedule.overlaps per recorder).
- States unchanged: scheduled → checking → opening → recording → stopping → saved | failed | cancelled.
