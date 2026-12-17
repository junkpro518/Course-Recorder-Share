# Implementation Plan: Webex Meeting Support

**Branch**: `004-webex-support` | **Date**: | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/004-webex-support/spec.md`

## Summary

Webex courses join through the browser on both recorders: HelpServer's Chromium (already the
Zoom path) and the Mac's private Chrome (today only the Zoom removal path). The meeting service is
derived from the link. `webjoin` gets per-service page scripts (join, state, leave); Webex scripts
run in every Webex frame of the tab because the Webex web app draws the meeting inside iframes.
On the Mac a Webex course opens straight in the private Chrome (`joined_via = "browser"`), so the
existing browser watch, OBS browser-window capture and alerts apply unchanged.

## Technical Context

**Language/Version**: Python ≥3.12 (existing).

**Primary Dependencies**: existing (websocket-client for DevTools, obsws-python). Nothing new.

**Storage**: unchanged; `Course.link` may be a Webex link. The guest email is `WEBEX_EMAIL` in `.env`.

**Testing**: pytest; link parsing and service choice are pure; the page scripts are verified in the
live dry run (T-last), as for Zoom.

**Target Platform**: VPS daemon; HelpServer Chromium; Mac Chrome + OBS.

**Project Type**: single project (CLI + daemon).

**Performance Goals**: same as Zoom: inside the meeting by the course start.

**Constraints**: never sign in; link only through DevTools/`open` argument as today (FR-006);
page language English on HelpServer (state detection reads English labels).

**Scale/Scope**: occasional Webex courses.

## Constitution Check

- I (never miss a course): Webex courses get the same open/record/watch/takeover path; FR-009 tells
  the user it is untested until the dry run. ✅
- II (privacy, mic/camera off, guest): guest join, mic and camera off, no sign-in; the email is the
  user's own choice, kept in `.env`. ✅
- III (recordings stay on the user's machines): unchanged. ✅
- Spec-first: this plan follows spec + clarifications. ✅

## Project Structure

### Documentation (this feature)

```text
specs/004-webex-support/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/webjoin.md
└── checklists/
```

### Source Code (repository root)

```text
src/course_recorder/
├── links.py      # + service(url) -> "zoom" | "webex" | None
├── webjoin.py    # per-service scripts; Webex runs in every Webex frame; email for the guest form
├── daemon.py     # Mac open for Webex = private Chrome; texts name the service; FR-009 alert on add
├── cli.py        # add: FR-009 warning; setup-check: WEBEX_EMAIL set
└── config.py     # WEBEX_TESTED flag (False until the dry run passes)
tests/
├── test_links.py   # Webex link shapes
└── test_daemon.py  # Webex Mac open goes to the browser; Zoom unchanged
```

**Structure Decision**: no new module; Webex is a second service inside the existing browser path.

## Complexity Tracking

None.
