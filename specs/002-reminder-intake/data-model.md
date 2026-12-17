# Data Model: Reminder-Bot Intake

## Course (additions to feature 001)

| Field | Type | Rules |
|---|---|---|
| `source` | `claude` / `reminder` | default `claude` |
| `reminder_event_id` | string or null | (exists) reminder event id for `reminder` courses |
| `occurrence_date` | `YYYY-MM-DD` or null | identity with `reminder_event_id` |
| `link` | string | may be `""` = missing (only for `reminder` courses) |
| `link_ask_ids` | list[int] | Telegram message ids of link requests |

## Steps

| Step | Time | Condition |
|---|---|---|
| `link_ask_60` | S − 60 min | link missing |
| `link_ask_25` | S − 25 min | link missing |
| `link_missing_alert` | S − 10 min | link missing |
| `open`, `record` | as 001 | held while link missing, until S + 10 |

## intake.json

`{"last_ok": ISO, "failure_alerted": bool, "overlap_notified": [key, ...]}`
