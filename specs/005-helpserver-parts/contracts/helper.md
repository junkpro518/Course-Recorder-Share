# Contract: helper.py changes (feature 005)

| Function | Change |
|----------|--------|
| `record(course_id) -> str` | Starts ffmpeg writing 10-minute pieces `part-<run>-%03d.mkv` and `run-<run>.csv`; returns the run's piece pattern. |
| `closed(course_id) -> list[str]` | NEW. Full paths of closed pieces still on HelpServer, in recording order. |
| `remove(path) -> None` | NEW. Deletes one piece on HelpServer. |
| `parts(course_id) -> list[str]` | Unchanged meaning: every piece file still on HelpServer, in order. |
| `pull(path, local_path)` | Unchanged (size-checked copy, used at the end). |
| `start_pull(path, local_path) -> Popen` | NEW. Starts a background `ssh cat` into `<local>.part`. |
| `finish_pull(proc, path, local_path) -> Path or None` | NEW. None while running; raises on failure or size mismatch; renames on success. |
| `ssh_base()` | CHANGED: adds `ServerAliveInterval=15`, `ServerAliveCountMax=4`. |
| `closed()` | Returns absolute paths (the list file holds names relative to the course folder). |
