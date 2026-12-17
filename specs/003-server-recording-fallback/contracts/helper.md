# HelpServer control contract (VPS → `ssh recorder`)

| Call | Effect | Result |
|------|--------|--------|
| `available()` | HelpServer `available.sh`, 5 s | bool |
| `start(link, name)` | Xvfb :99, null sink, Chromium private profile on the web-client URL (link via stdin) | — |
| `join(name)` / `state()` / `leave()` | webjoin page scripts over the DevTools tunnel | status string |
| `record(course_id)` | ffmpeg part-N.mkv in `~/course-recorder/<id>/` | part path |
| `recording()` | ffmpeg pid alive | bool |
| `stop()` | SIGINT ffmpeg, wait for exit | — |
| `snapshot()` | CDP screenshot | JPEG bytes |
| `parts(course_id)` / `pull(path, local)` / `delete(course_id)` | list, copy (size-checked), remove | — |
| `archive(local_file, name)` | stream the VPS file to the NAS through HelpServer's NAS key | bool |
| `cleanup()` | stop Chromium, Xvfb, unload sink, delete profile | — |

The meeting link never appears in a command line, log or message.
