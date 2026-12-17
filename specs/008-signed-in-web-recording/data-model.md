# Data Model: Record Signed-In Website Videos on HelpServer

Stored in `data/sequences.json` as in feature 007 (gitignored, flock-protected). Only additions are listed.

## Sequence (added fields)

| Field | Type | Notes |
|---|---|---|
| programs | list[str], `repr=False` | private queue of program page addresses still to do (empty for a single-page run); never logged/sent |
| program_index | int | which program of `programs` is running (0-based) |
| skipped | list[dict] | lessons skipped because they had no video: `{program, title}` (listed in the summary) |

## Clip (added fields)

| Field | Type | Notes |
|---|---|---|
| program | str | program title shown on the page; empty → folder named by the sequence's date |

## Rules

- File path: `recordings/<safe_name(program)>/<name>.mp4`; the NAS gets the same folder. A folder or file clash gets a number; nothing is overwritten.
- A skipped no-video lesson is not a Clip, not a failure, and does not count toward the limit.
- `programs` and every page address stay out of logs, messages and `web-status`.

## Saved sign-in (HelpServer)

Not stored by this project: it is the browser data directory `~/.local/share/hs-screen-profile` on HelpServer (mode 700). The project only starts a browser on it, and deletes the directory when the user asks (`web-forget`).

## Sign-in browser session

Owned by HelpServer's `hs-screen` (`~/.hs-screen/pids`, `until`). This project only reads its state (open or closed) and closes it; no copy of its state is kept.
