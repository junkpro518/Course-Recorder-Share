# Contract: links + webjoin (feature 004 additions)

## links.service(url) -> "zoom" | "webex" | None

- `zoom` when `parse_zoom(url)` succeeds; `webex` when the host is `webex.com` or a subdomain and the
  scheme is http(s); otherwise None.

## webjoin.join(link, name, timeout, target) -> status

Unchanged signature. For a Webex link:

- Opens the link itself (no rewrite), on HelpServer through `Page.navigate`, on the Mac through the
  private Chrome launch (as for Zoom today).
- Steps (repeated every 2 s until a final status): press "Join from (this|your) browser"; fill name
  and email (`WEBEX_EMAIL`); press "Join as a guest"/"Next"; in the preview ensure muted and video
  stopped; press "Join meeting".
- Returns `joined`, `waiting` (lobby), `signin`, `password`, `blocked`, `captcha`, or `gone`.
  `password` is new: the page asks for a meeting password the link does not carry.

## webjoin.state(target, link) -> "in" | "waiting" | "ended" | "removed" | "unknown" | "gone"

- Same values as for Zoom. `link` (optional) selects the service's page script; default Zoom.

## webjoin.leave_and_close(target, link)

- Presses Webex "Leave" / "Leave meeting" then closes the browser exactly as for Zoom.
