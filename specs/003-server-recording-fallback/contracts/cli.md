# CLI contract additions

- `course add ... [--mac]` — default recorder is HelpServer; `--mac` forces the Mac (testing).
- `course dryrun [--mac] ...` — dry run on HelpServer (default) or the Mac (constitution V).
- `course list` / `course status` — each course shows `"recorder": "server"|"mac"`.
- Overlap at add/sync: a course overlapping a HelpServer course goes to the Mac when free;
  otherwise refused as before.
