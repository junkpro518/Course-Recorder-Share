---
name: course-recorder
description: Schedule automatic recording of an online course (Zoom or Webex) — HelpServer records, the user's Mac is the fallback. Use when the user sends a course announcement (image or text) and/or a meeting link to record, or asks to list, cancel, reschedule, or test course recordings ("سجّل الدورة", "عندي دورة", "الغ تسجيل", "وش الدورات الجاية").
---

# تسجيل الدورات

All commands run from `<project folder>` as `uv run course …`. They print
JSON on stdout and one Arabic line on stderr. Talk to the user in short, simple Saudi Arabic.

**Privacy:** never repeat the meeting link or passcode back to the user, in Reminder notes, or
anywhere else. Recordings stay on the user's machines only: HelpServer (10-minute pieces
moved off it during the course, the rest right after), the Mac, `recordings/` on the VPS, and the NAS archive.

**Recorders (feature 003):** each course has `recorder` = `server` (HelpServer) or `mac`. Since the
HelpServer dry run passed, new courses default to HelpServer (`cfg.DEFAULT_RECORDER`); an overlapping
course goes to the other machine automatically. When HelpServer fails, the Mac takes over by
itself and the user is told on Telegram.

**Webex (feature 004):** Webex links (`*.webex.com`) are accepted everywhere a Zoom link is. Both
machines join Webex in a browser as a guest (name + the `WEBEX_EMAIL` from `.env`). Until the Webex
dry run passes (`cfg.WEBEX_TESTED`), `course add` returns `webex_untested: true` — tell the user
Webex is not yet tested and suggest a manual backup recording if the course matters.

**Scheduling:** any course the user sends is scheduled right away without asking «أجدولها؟»; ask
only when the date or time is unclear.

## Before the first course

After any change to `.env`, restart the service first (`systemctl --user restart course-recorder`) —
it reads `.env` only at start. Then run `uv run course setup-check`. If `ready` is false, tell the user which items are missing and
give the matching steps from `docs/mac-setup.ar.md` (simplify them). Do not schedule a real course
until a dry run has passed (see below).

## Schedule a course (announcement + link)

1. Read the announcement (image or text). Extract: course name (short, ≤80 chars), date, start
   time, end time if stated, and the link. Times are Asia/Riyadh unless the announcement says
   another zone — then convert and show both.
2. If the date or start time is missing or unclear, ask. Never guess. Always compute the weekday
   with `date -d YYYY-MM-DD +%A` (never from memory) and check it matches the announcement's day;
   if they disagree, ask before scheduling.
3. Confirm in Arabic, e.g.:
   «دورة **{name}** — {day} {date}
   تبدأ {start} وتنتهي {end أو "بدون وقت نهاية"}
   أفحص الماك {start−20د}، أفتح الرابط {start−10د}، أبدأ التسجيل {start−5د}، وأوقف لما ينتهي الاجتماع فعلاً.
   أجدولها؟»
4. After the user confirms:
   `uv run course add --name "…" --start 2030-01-01T18:00 [--end 2030-01-01T20:00] --link "…" [--youtube "…"]`
   - Add `--youtube` when the announcement gives a YouTube link for the same course: if Zoom is lost
     mid-course, HelpServer moves to the stream and keeps the same recording (spec 003 FR-015). Never from
     Telegram; in a reminder, put the link in the notes. Never repeat it to the user.
   - `error: overlap` → tell the user which course it clashes with; only one recording at a time.
   - `warning: late` → tell the user the margin is short and the Mac is being checked now.
5. Register it in the Reminder bot so it shows in their reminders:
   `mcp__reminder__create_event` with `title` "🎥 {name}", the date, `time` = start,
   `session_name` "تسجيل الدورات", and notes "تسجيل تلقائي" (no link). Then
   `uv run course set-reminder {id} {event_id}`.

## Courses added in the Reminder bot (feature 002)

Reminders in the Reminder bot's «🎥 الدورات» category are picked up automatically every 2
minutes (`source: reminder` in `course list`); the link comes from the reminder notes, or the
recording bot asks for it 60 and 25 minutes before. Deleting/pausing/moving the reminder cancels
the course (with a «رجّعها» button). So when the user asks you to "register a course in the
reminder", you can create the event with `category: "الدورات"` and the link in `notes`, and skip
`course add` — the sync will schedule it. Don't do both.

## Record web videos one after another (feature 007)

When the user gives a **website link** with a video (not Zoom/Webex/YouTube-live) and asks to record it
("سجّل الفيديو من هذا الموقع", "سجّل الدروس كلها"), run:

```
uv run course web --url "<link>" [--limit N] [--recorder server|mac]
uv run course web-status [ID]
uv run course web-stop ID
uv run course web-forget      # only when the user asks: deletes the Mac's saved site sign-ins
```

- The system opens the page, records only the video (picture + sound) full screen, names each file
  after the video's title, then moves to the next video by looking at the page (a «next» button, the
  page's own autoplay, or its list). It stops when there is no next video, the limit is reached, the
  user stops it, or a course needs the recorder. A failed video is skipped and the user is told.
- Progress, the quality result and the destination question («وين أحفظها؟») come on Telegram.
- **Sign-in:** the user signs in himself on the Mac; the system never types anything. It waits with no
  time limit and reminds every 30 minutes. Never ask the user for a password.
- **Privacy:** never repeat the page address back; recordings are never published. The output of
  `course web` and `web-status` has no address; keep it that way.
- Only one sequence runs at a time (`busy`). Never restart the daemon while one runs without asking.

## List / cancel / reschedule

- List: `uv run course list` (add `--all` for past ones). Show name, date, time, status in Arabic.
- Cancel: `uv run course cancel {id}`, then `mcp__reminder__delete_event` for its
  `reminder_event_id`.
- Reschedule: `uv run course reschedule {id} --start … [--end …]`, delete the old Reminder event,
  create a new one, and `set-reminder` again.
- `error: too_late` → the recording already started; it stops by itself when the meeting ends.

## Dry run (required before the first real course, and after changes to recording)

1. Ask the user to start a Zoom (or Webex) meeting from their phone as host and send you the link.
2. Run `uv run course dryrun --link "…" --minutes 3` (HelpServer; add `--mac` to test the Mac;
   run in the background; it waits).
3. Relay the stderr prompts to the user (speak near the Mac mic; end the meeting at the end).
4. Report: the file name, duration, verification problems, and the `markers` list as
   "اسمع الثانية X: ما لازم تسمع …". The user confirms nothing leaked.

## Status

`uv run course status` — whether the scheduler service runs, the Mac answers, and what is
recording now. If the service is down: `systemctl --user restart course-recorder`.

What happens during a course (for answering questions): alerts come from the project's own
Telegram bot; it checks every 5 minutes and only messages on problems; it stops only when the
meeting really ends; for courses without an end time it asks «أوقف ولا أكمّل؟» after 1 hour and
then every 10 minutes, with a snapshot of the meeting window.
