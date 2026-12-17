"""Join a meeting through the browser: Zoom after a removal (FR-015), Webex always (feature 004).

A separate Chrome instance with a throw-away profile (private by construction) is started on the
Mac with the DevTools port bound to localhost; the server reaches it through an SSH tunnel and
drives the web client: continue without mic/camera, type the display name, press Join. Webex draws
its preview and meeting inside iframes, so its scripts run in every frame of the tab.
"""

import base64
import json
import logging
import shlex
import socket
import subprocess
import time
import urllib.request
from contextlib import contextmanager

import websocket

from . import config as cfg
from . import helper, mac
from .links import parse_zoom, service, to_webclient

log = logging.getLogger(__name__)

PORT = 9333
PROFILE = "/tmp/cr-chrome-profile"

# Runs inside the page. Returns a short status string; called repeatedly until it says "joined".
_STEP_JS = r"""
(() => {
  const name = %s;
  const byText = (t) => [...document.querySelectorAll('button, a, [role=button]')]
    .find(b => (b.innerText || b.textContent || '').trim().toLowerCase().includes(t));
  const cont = byText('continue without microphone') || byText('continue without');
  if (cont) { cont.click(); return 'continued'; }
  const input = document.querySelector('#input-for-name, input[type=text]');
  if (input && !input.value) {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    set.call(input, name); input.dispatchEvent(new Event('input', {bubbles: true}));
    return 'named';
  }
  const join = byText('join');
  if (join && !join.disabled) { join.click(); return 'join-clicked'; }
  if (document.querySelector('.meeting-app, #wc-container-left, .footer__leave-btn')) {
    [...document.querySelectorAll('button')].filter(b => /^(got it|ok|close)$/i.test(b.innerText.trim())
      // Zoom toasts: a bare button around an <i aria-label="Close">; window close buttons
      // (whiteboard, panels) carry their own label and must stay untouched
      || !b.getAttribute('aria-label') && /^close$/i.test(b.querySelector(':scope > i[aria-label]')?.getAttribute('aria-label') || ''))
      .forEach(b => b.click());  // tips and banners over the lecture
    [...document.querySelectorAll('button')].filter(b => /^(mute my microphone|stop my video)$/i
      .test(b.getAttribute('aria-label') || '')).forEach(b => b.click());  // mic and camera off
    return 'joined';
  }
  const text = document.body ? document.body.innerText : '';
  if (/captcha/i.test(text)) return 'captcha';
  if (/sign in to join|must (be )?sign(ed)? in|only authenticated users|يجب تسجيل الدخول/i.test(text)) return 'signin';
  if (/not allowed to join|unable to join this meeting|you have been blocked/i.test(text)) return 'blocked';
  return 'waiting';
})()
"""


# Webex web client (research R2). Labels are matched by visible English text or aria-label; the
# dry run fixes the exact ones. Returns "idle" when this frame has nothing to do.
_WEBEX_STEP_JS = r"""
(() => {
  const name = %s, email = %s;
  const label = (b) => (b.getAttribute('aria-label') || b.innerText || b.textContent || '').trim().toLowerCase();
  const buttons = () => [...document.querySelectorAll('button, a, [role=button]')].filter(b => !b.disabled);
  const byText = (re) => buttons().find(b => re.test(label(b)));
  const text = document.body ? document.body.innerText : '';
  if (byText(/^leave( meeting)?$|leave meeting/) && !byText(/^join meeting$/)) {
    [...document.querySelectorAll('button')].filter(b => /^(got it|ok|close|dismiss)$/i.test(b.innerText.trim()))
      .forEach(b => b.click());
    return 'joined';
  }
  if (/captcha|i'm not a robot/i.test(text)) return 'captcha';
  if (/sign in to (join|continue)|only (signed[- ]in|authenticated) users|must sign in/i.test(text)) return 'signin';
  if (/not allowed to join|you can't join this meeting|meeting is locked/i.test(text) && !/lobby/i.test(text)) return 'blocked';
  if (document.querySelector('input[type=password]') && /password/i.test(text)) return 'password';
  if (/host will let you in|waiting for the host|you're in the lobby|in the lobby/i.test(text)) return 'waiting';
  const browser = byText(/join from (this|your|the) browser|use (the )?web app|join from browser/);
  if (browser) { browser.click(); return 'browser'; }
  const set = (input, value) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value);
    input.dispatchEvent(new Event('input', {bubbles: true}));
    input.dispatchEvent(new Event('change', {bubbles: true}));
  };
  const field = (re) => [...document.querySelectorAll('input')].find(i =>
    re.test([i.type, i.name, i.id, i.placeholder, i.getAttribute('aria-label')].join(' ')));
  const mail = field(/e-?mail/i);
  if (mail && !mail.value) { if (!email) return 'noemail'; set(mail, email); return 'emailed'; }
  const who = field(/name/i);
  if (who && !who.value && who !== mail) { set(who, name); return 'named'; }
  const mute = byText(/^mute( audio)?$/);  // shown while the microphone is on
  if (mute) { mute.click(); return 'muted'; }
  const video = byText(/^stop video$|turn off video|stop (my )?video/);
  if (video) { video.click(); return 'video-off'; }
  const join = byText(/^join meeting$|^join$|^join now$/);
  if (join) { join.click(); return 'join-clicked'; }
  const next = byText(/^next$|join as (a )?guest|^continue$/);
  if (next) { next.click(); return 'next'; }
  return 'idle';
})()
"""

_WEBEX_STATE_JS = r"""
(() => {
  const text = document.body ? document.body.innerText : '';
  if (/meeting has ended|host (has )?ended the meeting|this meeting (has )?ended|meeting ended/i.test(text)) return 'ended';
  if (/removed you from (the|this) meeting|you('ve| have) been removed|expelled/i.test(text)) return 'removed';
  const label = (b) => (b.getAttribute('aria-label') || b.innerText || b.textContent || '').trim().toLowerCase();
  if ([...document.querySelectorAll('button')].some(b => /^leave( meeting)?$|leave meeting/.test(label(b)))) {
    [...document.querySelectorAll('button')].filter(b => /^(got it|ok|close|dismiss)$/i.test(b.innerText.trim()))
      .forEach(b => b.click());
    return 'in';
  }
  if (/host will let you in|waiting for the host|lobby/i.test(text)) return 'waiting';
  return 'unknown';
})()
"""

_WEBEX_LEAVE_JS = r"""
(() => {
  const label = (b) => (b.getAttribute('aria-label') || b.innerText || b.textContent || '').trim().toLowerCase();
  const all = [...document.querySelectorAll('button')];
  const confirm = all.find(b => label(b) === 'leave meeting' && b.closest('[role=dialog]'));
  if (confirm) { confirm.click(); return 'left'; }
  const btn = all.find(b => /^leave( meeting)?$|leave meeting/.test(label(b)));
  if (btn) { btn.click(); return 'asked'; }
  return 'none';  // not in this frame; another frame may hold the button
})()
"""

# A frame's answer counts in this order when frames disagree (research R3).
_FINAL = ("joined", "in", "ended", "removed", "signin", "blocked", "captcha", "password", "noemail",
          "left")


def _rank(status: str) -> int:
    return 3 if status in _FINAL else 2 if status == "waiting" else 0 if status in ("idle", "unknown", "error", "gone", "none") else 1


def _free_local_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _launch(url: str) -> None:
    mac.run(f"pkill -f {shlex.quote(PROFILE)} || true; rm -rf {PROFILE}; "
            f"open -na 'Google Chrome' --args --user-data-dir={PROFILE} "
            f"--remote-debugging-port={PORT} --no-first-run --no-default-browser-check "
            # audio without a click; no translate bubble over the lecture
            f"--autoplay-policy=no-user-gesture-required --disable-features=Translate --lang=en "
            f"--new-window {shlex.quote(url)}")


@contextmanager
def _tunnel(target: str):
    """Local port forwarded to the browser's DevTools on the Mac or HelpServer."""
    base, port = (helper.ssh_base(), helper.PORT) if target == "helper" else (mac._ssh_base(), PORT)
    local = _free_local_port()
    tunnel = subprocess.Popen(base[:-1] + ["-N", "-L", f"{local}:127.0.0.1:{port}", base[-1]],
                              stderr=subprocess.DEVNULL)
    try:
        yield local
    finally:
        tunnel.terminate()


def _targets(local: int) -> list[dict]:
    return json.load(urllib.request.urlopen(f"http://127.0.0.1:{local}/json", timeout=5))


@contextmanager
def _page(target: str = "mac", timeout: int = 20, svc: str = "zoom"):
    """A DevTools websocket to the meeting tab of the private Chrome on the Mac, or to the only
    tab of HelpServer's Chromium (feature 003), through an SSH tunnel; None when it is not there."""
    ws = None
    with _tunnel(target) as local:
        try:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline and ws is None:
                time.sleep(1.5)
                try:
                    page = next(p for p in _targets(local) if p.get("type") == "page"
                                and (target == "helper" or svc in p.get("url", "")))
                    ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=10,
                                                     suppress_origin=True)
                except (OSError, StopIteration, ValueError):
                    continue
            yield ws
        finally:
            if ws:
                ws.close()


def _frames_eval(local: int, js: str) -> str:
    """Run `js` in every frame of every Webex page/iframe target and return the best answer
    (research R3): out-of-process iframes are their own targets; the rest are frames of a target,
    reached through an isolated world each."""
    best = "gone"
    for t in _targets(local):
        if t.get("type") not in ("page", "iframe") or "webex" not in t.get("url", ""):
            continue
        try:
            ws = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=10, suppress_origin=True)
        except (OSError, ValueError, KeyError):
            continue
        try:
            n, frames = 1, []
            stack = [_call(ws, n, "Page.getFrameTree", {}).get("frameTree", {})]
            while stack:
                node = stack.pop()
                if node.get("frame"):
                    frames.append(node["frame"]["id"])
                stack.extend(node.get("childFrames", []))
            for fid in frames:
                n += 1
                ctx = _call(ws, n, "Page.createIsolatedWorld",
                            {"frameId": fid, "worldName": "cr", "grantUniveralAccess": True}).get("executionContextId")
                if ctx is None:
                    continue
                n += 1
                status = _call(ws, n, "Runtime.evaluate", {"expression": js, "contextId": ctx,
                                                           "returnByValue": True}) \
                    .get("result", {}).get("value", "error")
                if _rank(status) > _rank(best) or best == "gone":
                    best = status
                if _rank(best) == 3:
                    return best
        except (OSError, ValueError, websocket.WebSocketException):
            continue
        finally:
            ws.close()
    return best


def _call(ws, n: int, method: str, params: dict) -> dict:
    ws.send(json.dumps({"id": n, "method": method, "params": params}))
    while True:  # skip events until our reply arrives
        msg = json.loads(ws.recv())
        if msg.get("id") == n:
            return msg.get("result", {})


def _evaluate(js: str, until: tuple[str, ...] = (), timeout: int = 20, target: str = "mac",
              svc: str = "zoom", gesture: bool = False) -> str:
    """Run `js` in the meeting tab, repeating every 2 s until it returns one of `until` or time
    runs out. Returns the last value, or "gone" when the browser / tab is not there. `gesture`
    runs it as a user action (needed for full screen and for starting a video)."""
    status = "gone"
    deadline = time.monotonic() + timeout
    if svc == "webex":
        with _tunnel(target) as local:
            while True:
                time.sleep(1.5)
                try:
                    status = _frames_eval(local, js)
                except (OSError, ValueError):
                    status = "gone"
                if not until or status in until or time.monotonic() >= deadline:
                    return status
    with _page(target, timeout) as ws:
        n = 0
        while ws:
            n += 1
            status = _call(ws, n, "Runtime.evaluate", {"expression": js, "returnByValue": True,
                                                       **({"userGesture": True} if gesture else {})}) \
                .get("result", {}).get("value", "error")
            if not until or status in until or time.monotonic() >= deadline:
                break
            time.sleep(2)
    return status


def navigate(url: str) -> bool:
    """Open the meeting in HelpServer's Chromium; the link only travels through the tunnel."""
    with _page("helper", 30) as ws:
        if ws:  # no wait for the reply: it can lag well behind the page load
            ws.send(json.dumps({"id": 1, "method": "Page.navigate", "params": {"url": url}}))
            time.sleep(1)
            return True
    return False


def snapshot(target: str = "helper", link: str = "") -> bytes | None:
    """JPEG of the browser tab (alerts when joining fails, FR-004c)."""
    with _page(target, 15, service(link) or "zoom") as ws:
        if ws:
            data = _call(ws, 1, "Page.captureScreenshot", {"format": "jpeg", "quality": 60}).get("data")
            return base64.b64decode(data) if data else None
    return None


def join(link: str, name: str, timeout: int = 90, target: str = "mac") -> str:
    """Open the web client in a private browser and press through to the meeting. Returns the
    last page status ("joined", "captcha", "signin", "blocked", "waiting", or an error)."""
    z = parse_zoom(link)
    url = to_webclient(z) if z else link  # a Webex link opens as it is
    if target == "helper":
        if not navigate(url):
            return "gone"
    else:
        _launch(url)
    if service(link) == "webex":
        js = _WEBEX_STEP_JS % (json.dumps(name), json.dumps(cfg.env("WEBEX_EMAIL")))
        return _evaluate(js, until=_FINAL, timeout=timeout, target=target, svc="webex")
    return _evaluate(_STEP_JS % json.dumps(name), until=("joined", "captcha", "signin", "blocked"),
                     timeout=timeout, target=target)


_STATE_JS = r"""
(() => {
  const text = document.body ? document.body.innerText : '';
  if (/ended by (the )?host|meeting has (been )?ended|this meeting has been ended/i.test(text)) return 'ended';
  if (/removed from (this|the) meeting/i.test(text)) return 'removed';
  if (document.querySelector('.footer__leave-btn, .meeting-app, #wc-container-left')) {
    [...document.querySelectorAll('button')].filter(b => /^(got it|ok|close)$/i.test(b.innerText.trim())
      // Zoom toasts: a bare button around an <i aria-label="Close">; window close buttons
      // (whiteboard, panels) carry their own label and must stay untouched
      || !b.getAttribute('aria-label') && /^close$/i.test(b.querySelector(':scope > i[aria-label]')?.getAttribute('aria-label') || ''))
      .forEach(b => b.click());
    [...document.querySelectorAll('button')].filter(b => /^(mute my microphone|stop my video)$/i
      .test(b.getAttribute('aria-label') || '')).forEach(b => b.click());  // mic and camera off
    return 'in';
  }
  if (/waiting for the host|please wait|host will let you in/i.test(text)) return 'waiting';
  return 'unknown';
})()
"""

_LEAVE_JS = r"""
(() => {
  const byText = (t) => [...document.querySelectorAll('button')]
    .find(b => (b.innerText || '').trim().toLowerCase() === t);
  const confirm = byText('leave meeting') || byText('leave');
  const btn = document.querySelector('.footer__leave-btn');
  if (confirm && !btn) { confirm.click(); return 'left'; }
  if (btn) { btn.click(); const c = byText('leave meeting'); if (c) { c.click(); return 'left'; } return 'asked'; }
  return 'left';
})()
"""


def state(target: str = "mac", link: str = "") -> str:
    """Meeting state in the private browser: in / ended / removed / waiting / unknown / gone
    (FR-007, FR-015). Also clears web-client tips over the lecture (FR-021)."""
    if service(link) == "webex":
        return _evaluate(_WEBEX_STATE_JS, timeout=15, target=target, svc="webex")
    return _evaluate(_STATE_JS, timeout=15, target=target)


# The YouTube watch page of HelpServer's Chromium (FR-015). One script both nudges the player
# (consent wall, ads, sound on, play) and reports what it sees. Overlay texts are read
# from the player only: comments and chat on the page often say "ended" too.
_YOUTUBE_JS = r"""
(() => {
  const text = document.body ? document.body.innerText : '';
  if (/not a bot|unusual traffic|sign in to confirm|verify it.s you/i.test(text)) return 'blocked';
  [...document.querySelectorAll('button')].filter(b => /^(accept all|i agree|reject all)$/i
    .test((b.innerText || '').trim())).forEach(b => b.click());  // consent wall
  document.querySelector('.ytp-ad-skip-button, .ytp-skip-ad-button, .ytp-ad-skip-button-modern')?.click();
  const v = document.querySelector('video.html5-main-video, video');
  const shown = (document.querySelector('#movie_player') || {}).innerText || '';
  if (/live (stream|event) (has )?ended|stream (has )?ended|video unavailable|private video/i.test(shown)) return 'ended';
  if (!v) return 'waiting';
  if (v.ended) return 'ended';
  v.muted = false; v.volume = 1;
  if (v.paused) { v.play().catch(() => {}); return 'starting'; }
  const t = v.currentTime, before = window.__crT;
  window.__crT = t;
  return (before === undefined || t > before) && v.readyState >= 3 ? 'playing' : 'stalled';
})()
"""


def _youtube_status(until: tuple[str, ...], timeout: int) -> str:
    """Run the player script until it says one of `until` or `timeout` seconds pass. A busy page
    answers late, so a timeout is not an end."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            status = _evaluate(_YOUTUBE_JS, until=until, timeout=20, target="helper", gesture=True)
        except (websocket.WebSocketException, OSError):
            status = "error"
        if status in until or time.monotonic() >= deadline:
            return status
        time.sleep(3)


def _youtube_fullscreen() -> None:
    """Full screen with the player's own «f» key, sent as a real key press (a script click on the
    button is refused); the page otherwise shows the video beside recommendations and comments."""
    if _evaluate("!!document.fullscreenElement", timeout=5, target="helper") is not False:
        return
    with _page("helper", 10) as ws:
        if ws:
            for n, kind in enumerate(("keyDown", "keyUp"), 1):
                _call(ws, n, "Input.dispatchKeyEvent", {"type": kind, "key": "f", "code": "KeyF",
                                                       "windowsVirtualKeyCode": 70,
                                                       **({"text": "f"} if kind == "keyDown" else {})})


def watch_youtube(url: str, timeout: int | None = None) -> bool:
    """Open the stream in HelpServer's Chromium and wait for it to play (FR-015). The Zoom page
    goes away with the navigation; the recording on HelpServer is untouched. The link only
    travels through the tunnel."""
    if not navigate(url):
        return False
    status = _youtube_status(("playing", "blocked", "ended"),
                             timeout or int(cfg.YOUTUBE_PLAY_WITHIN.total_seconds()))
    if status == "playing":
        try:
            _youtube_fullscreen()
        except (websocket.WebSocketException, OSError) as e:
            log.warning("youtube full screen: %s", type(e).__name__)  # the picture is just smaller
    return status == "playing"


def youtube_state() -> str:
    """The stream tab as the meeting-state names: in (playing) / ended / unknown / gone."""
    try:
        status = _evaluate(_YOUTUBE_JS, timeout=15, target="helper", gesture=True)
    except (websocket.WebSocketException, OSError):
        return "unknown"
    return {"playing": "in", "ended": "ended", "gone": "gone"}.get(status, "unknown")


def leave(target: str = "mac", link: str = "") -> None:
    """Press Leave in the meeting page; the browser stays open."""
    if service(link) == "webex":
        _evaluate(_WEBEX_LEAVE_JS, until=("left",), timeout=10, target=target, svc="webex")
    else:
        _evaluate(_LEAVE_JS, until=("left",), timeout=10, target=target)


def leave_and_close(target: str = "mac", link: str = "") -> None:
    """Leave the meeting, then close the private browser and delete its profile (FR-012)."""
    try:
        leave(target, link)
    except Exception:
        pass
    if target == "helper":
        try:
            helper.cleanup()
        except Exception:
            pass
        return
    try:
        mac.run(f"pkill -f {shlex.quote(PROFILE)} || true; sleep 1; rm -rf {PROFILE}")
    except mac.MacError:
        pass
