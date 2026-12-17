# Data Model: Webex Meeting Support

No stored fields change.

- **Course.link**: may now be a Webex link; the service is derived with `links.service(link)`
  ("zoom" | "webex" | None) and never stored.
- **Course.joined_via**: for a Webex course recorded on the Mac it is `"browser"` from the open step
  (Zoom courses keep `"zoom"` until a removal moves them to the browser).
- **Settings**: `WEBEX_EMAIL` in `.env` (guest form email); `cfg.WEBEX_TESTED` (code constant).
