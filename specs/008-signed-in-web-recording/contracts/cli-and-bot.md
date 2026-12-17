# Contract: CLI and bot messages

JSON on stdout, one Arabic line on stderr (as every `course` command). No command or message ever contains a page address, a username, a password or a session value.

## `uv run course signin [--minutes N]`

Open HelpServer's sign-in browser for the user (calls `hs-screen start`, unchanged).

- Refuses when: a course or sequence is recording on HelpServer → `{"error":"busy"}`; a HelpServer course's readiness time is within 60 minutes → `{"error":"course_soon","minutes":M}`; HelpServer offline → `{"error":"offline"}`.
- OK: `{"ok":true,"minutes":N}` and the line tells the user to open the screen from the Mac (`open vnc://…`, the Tailscale address only).

## `uv run course signin-stop`

Close the sign-in browser (calls `hs-screen stop`). The saved sign-in stays. `{"ok":true}`.

## `uv run course web --url … [--programs] [--limit N] [--recorder server|mac]`

- `--programs`: the page is a programs page; run each program in order, one folder per program.
- On HelpServer the sequence first closes the sign-in browser (FR-007).
- Unchanged otherwise (spec 007 contract).

## `uv run course web-status [ID]`

Adds to each running sequence: `program`, current clip `title`, `state` (playing/checking/saved/failed), `elapsed_s`, `remaining` (when known), `skipped` count. No address.

## `uv run course web-forget`

Stops the sign-in browser, then removes the saved sign-in on HelpServer and on the Mac. `{"removed":["helpserver","mac"]}` (what was actually removed). Only when the user asks.

## Telegram lines (Arabic, short)

- Start of a video: `🎬 البرنامج «…» — «…» (٣ من ؟)`.
- End of a video: existing line (title, length, quality) — a failure names the reason.
- When the sign-in browser was closed by a course or sequence: `ℹ️ قفلت متصفح الدخول عشان {الدورة|التسجيل}. دخولك محفوظ.`
- Sign-in wait: existing message (spec 007) plus how to open the screen: `سجّل دخولك من شاشة HelpServer (اطلب مني أفتحها).`
