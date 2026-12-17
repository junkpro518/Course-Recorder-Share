# Data Model: HelpServer Records in 10-Minute Parts

## Course (existing) — new fields under `steps`

| Field | Type | Meaning |
|-------|------|---------|
| `server_copied` | list[str] | Names of HelpServer pieces already copied to the VPS, in recording order. Persisted after every copy (FR-005). |
| `piece_alerted` | bool | The 30-minute "pieces waiting" alert was sent (once per course). |

`steps["server_parts"]` (existing) stays a list of recording runs, used only to count runs for the
saved message. The pieces still on HelpServer are found at pull time with `helper.parts(c.id)`
minus `server_copied`; after a takeover that list may be empty (everything already copied).

## Piece (on HelpServer, not stored as an entity)

- Name `part-<run>-<NNN>.mkv` under `~/course-recorder/<course id>/`.
- Closed when listed in `run-<run>.csv`.
- States: recording → closed → copied (name in `server_copied`, file in `recordings/.parts/<id>/`) → deleted on HelpServer.
- Rule: deleted on HelpServer only after the copy's size equals the original's.
