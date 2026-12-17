"""Drive a web page that holds a video (feature 007): open, play, full screen, read its state.

Nothing is ever typed into a page (FR-010): only a click on play and the player's «f» key. The page
address is never logged, printed or returned (FR-014): the probe reports a hash of the media
source, never the source itself.

`target` is "helper" (HelpServer's Chromium) or "mac" (Chrome on the persistent web profile).
"""

import json
import logging
import re
import shlex
import time

import websocket

from . import config as cfg
from . import mac, webjoin

log = logging.getLogger(__name__)

# Runs inside the page. Read-only: it reports, it never clicks or fills anything.
_VIDEO_JS = r"""
(() => {
  const findVideo = () => { let v = document.querySelector('video'); if (v) return v; for (const f of document.querySelectorAll('iframe')) { try { v = f.contentDocument && f.contentDocument.querySelector('video'); if (v) return v; } catch (e) {} } return null; };
  // the program a lesson belongs to: the last link of the page's breadcrumb (two or more links)
  const crumbs = [...document.querySelectorAll('nav a, [aria-label*="bread" i] a, [class*="breadcrumb" i] a')]
    .map(a => (a.textContent || '').trim()).filter(Boolean);
  const program = crumbs.length >= 2 ? crumbs[crumbs.length - 1] : '';
  const out = s => JSON.stringify(Object.assign({state: 'none', title: '', duration: 0, current: 0, sid: 0, program}, s));
  const hash = s => { let h = 0; for (const c of s) h = (h * 31 + c.charCodeAt(0)) | 0; return h; };
  const shown = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const meta = document.querySelector('meta[property="og:title"]');
  const vid = findVideo();
  // a video inside the lesson's own frame: that frame's title names the lesson (the page's is generic)
  const inner = vid && vid.ownerDocument !== document ? (vid.ownerDocument.title || '').trim() : '';
  const title = (inner || (meta && meta.content) || document.title || '').trim();
  const text = document.body ? document.body.innerText.slice(0, 3000) : '';
  const pw = [...document.querySelectorAll('input[type=password]')].some(shown);
  const v = vid;
  const wall = /sign in to (continue|watch|view)|log in to (continue|watch|view)|please (sign|log) in|تسجيل الدخول/i.test(text);
  if (pw || (!v && wall)) return out({state: 'signin', title});
  if (!v) return out({title});
  const d = isFinite(v.duration) ? v.duration : 0;
  const state = v.ended ? 'ended' : (v.paused ? 'paused' : 'playing');
  return out({state, title, duration: d, current: v.currentTime || 0, sid: hash(v.currentSrc || v.src || '')});
})()
"""

# One press on play: the page's own player, nothing else.
_PLAY_JS = r"""
(() => {
  const findVideo = () => { let v = document.querySelector('video'); if (v) return v; for (const f of document.querySelectorAll('iframe')) { try { v = f.contentDocument && f.contentDocument.querySelector('video'); if (v) return v; } catch (e) {} } return null; };
  const v = findVideo();
  if (!v) return 'none';
  const btn = document.querySelector('.vjs-big-play-button, .ytp-large-play-button, .plyr__control--overlaid, button[aria-label*="play" i]');
  v.muted = false; v.volume = 1;
  if (v.paused && !v.ended) { v.play().catch(() => { if (btn) btn.click(); }); }
  return 'ok';
})()
"""

# Before recording: stop and rewind, so the file starts with the video's first second.
_PREPARE_JS = r"""
(() => {
  const findVideo = () => { let v = document.querySelector('video'); if (v) return v; for (const f of document.querySelectorAll('iframe')) { try { v = f.contentDocument && f.contentDocument.querySelector('video'); if (v) return v; } catch (e) {} } return null; };
  const v = findVideo();
  if (!v) return 'none';
  v.pause();
  if (isFinite(v.duration)) v.currentTime = 0;
  return 'ok';
})()
"""

_FULLSCREEN_JS = r"""
(() => {
  const findVideo = () => { let v = document.querySelector('video'); if (v) return v; for (const f of document.querySelectorAll('iframe')) { try { v = f.contentDocument && f.contentDocument.querySelector('video'); if (v) return v; } catch (e) {} } return null; };
  const v = findVideo();
  return v ? v.requestFullscreen().then(() => 'ok', () => 'no') : 'none';
})()
"""


# Chrome shows the player's bar on a full-screen video even without `controls`, so its parts are
# hidden by style too (presentation only; the page is not otherwise touched).
_HIDE_CONTROLS_JS = r"""
(() => {
  const findVideo = () => { let v = document.querySelector('video'); if (v) return v; for (const f of document.querySelectorAll('iframe')) { try { v = f.contentDocument && f.contentDocument.querySelector('video'); if (v) return v; } catch (e) {} } return null; };
  const v = findVideo();
  if (!v) return 'none';
  const doc = v.ownerDocument;
  if (!doc.getElementById('__cr_nobar')) {
    const s = doc.createElement('style');
    s.id = '__cr_nobar';
    s.textContent = 'video::-webkit-media-controls,video::-webkit-media-controls-enclosure,' +
      'video::-webkit-media-controls-panel{display:none!important;opacity:0!important}';
    (doc.head || doc.documentElement).appendChild(s);
  }
  v.controls = false;
  return 'ok';
})()
"""

# On the Mac the user keeps working, so the video is never made full screen there: it fills its own
# small browser window (a presentation change only; nothing is typed or sent).
_THEATER_JS = r"""
(() => {
  const findVideo = () => { let v = document.querySelector('video'); if (v) return v; for (const f of document.querySelectorAll('iframe')) { try { v = f.contentDocument && f.contentDocument.querySelector('video'); if (v) return v; } catch (e) {} } return null; };
  const v = findVideo();
  if (!v) return 'none';
  const doc = v.ownerDocument;
  if (!doc.getElementById('__cr_theater')) {
    const s = doc.createElement('style');
    s.id = '__cr_theater';
    s.textContent = 'html,body{overflow:hidden!important;background:#000!important}' +
      'video{position:fixed!important;inset:0!important;width:100vw!important;height:100vh!important;' +
      'max-width:none!important;max-height:none!important;object-fit:contain!important;' +
      'z-index:2147483647!important;background:#000!important}';
    (doc.head || doc.documentElement).appendChild(s);
  }
  v.controls = false;
  return 'ok';
})()
"""
THEATER_SIZE = (1280, 720)  # the picture area of the Mac's video window: 720p, small enough to work beside


class _Conn:
    """One SSH tunnel and one DevTools websocket, kept open while a sequence runs: opening them
    for every call costs several seconds, which made the end of a short video show up late."""

    def __init__(self, target: str, timeout: int = 30):
        self._cm = webjoin._tunnel(target)
        self.local, self.ws, self.n = self._cm.__enter__(), None, 0
        try:
            deadline = time.monotonic() + timeout
            while self.ws is None and time.monotonic() < deadline:
                try:
                    page = next(p for p in webjoin._targets(self.local) if p.get("type") == "page")
                    self.ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=10,
                                                          suppress_origin=True)
                except (OSError, StopIteration, ValueError):
                    time.sleep(1)
            if self.ws is None:
                raise OSError("no page")
        except BaseException:
            self.close()
            raise

    def call(self, method: str, params: dict) -> dict:
        self.n += 1
        return webjoin._call(self.ws, self.n, method, params)

    def send(self, method: str, params: dict) -> None:
        """No wait for the reply: a page load can answer long after it has begun."""
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))

    def close(self) -> None:
        if self.ws:
            try:
                self.ws.close()
            except (OSError, websocket.WebSocketException):
                pass
        self._cm.__exit__(None, None, None)


_conns: dict[str, _Conn] = {}


def close(target: str) -> None:
    """Drop the kept connection (end of a sequence, or after an error: the next call reconnects)."""
    conn = _conns.pop(target, None)
    if conn:
        conn.close()


def _conn(target: str) -> _Conn:
    if target not in _conns:
        _conns[target] = _Conn(target)
    return _conns[target]


def _cdp(target: str, method: str, params: dict) -> dict:
    """One DevTools call on the kept connection; a broken one is dropped, so the caller sees the
    error and the next call starts fresh."""
    try:
        return _conn(target).call(method, params)
    except (OSError, ValueError, websocket.WebSocketException):
        close(target)
        raise


def _eval(js: str, target: str, timeout: int = 15, gesture: bool = False):
    """Run `js` in the page; "gone" when the browser or tab is not there."""
    try:
        r = _cdp(target, "Runtime.evaluate", {"expression": js, "returnByValue": True,
                                              **({"userGesture": True} if gesture else {})})
    except (OSError, ValueError, websocket.WebSocketException):
        return "gone"
    return r.get("result", {}).get("value", "error")


def probe(target: str) -> dict:
    """The page's video state: {state: playing|paused|ended|signin|none|error, title, duration,
    current, sid, program}. A dead browser, a busy page or an unreadable answer is `error`, never an end."""
    try:
        data = json.loads(_eval(_VIDEO_JS, target))
        if not isinstance(data, dict):
            raise ValueError
    except (ValueError, TypeError, OSError, websocket.WebSocketException):
        return {"state": "error", "title": "", "duration": 0, "current": 0, "sid": 0, "program": ""}
    return data


_SEP = re.compile(r"\s+[|—]\s+")  # the site's name hangs after "|" or a long dash


def clean_title(title: str) -> str:
    """The video's own title: spaces tidied, the trailing site name trimmed."""
    t = re.sub(r"\s+", " ", title or "").strip()
    t = re.sub(r"\s+-\s+YouTube$", "", t)
    parts = _SEP.split(t)
    return " | ".join(parts[:-1]) if len(parts) >= 2 else t


def video_ended(p: dict, first_sid: int) -> bool:
    """FR-004: the video ended, played to its length, or the page moved to another source."""
    if p.get("state") in ("error", "none", "signin"):
        return False  # an unreadable page is not an end
    if p.get("state") == "ended":
        return True
    if p.get("sid") not in (None, first_sid):
        return True
    dur, cur = p.get("duration") or 0, p.get("current") or 0
    return dur > 0 and cur >= dur - 0.5


def over_limit(duration: float, elapsed: float) -> bool:
    """Safety limit: the clip runs 60 s (or 5 %, whichever is more) past the video's own length."""
    if not duration:
        return False
    return elapsed > duration + max(cfg.WEB_END_MARGIN, cfg.WEB_END_MARGIN_PCT * duration)


class Progress:
    """Tracks the clock position: no movement for `WEB_STALL` seconds is a stall (FR-004)."""

    def __init__(self):
        self.last = None
        self.since = 0.0
        self.pressed = False  # play pressed once already

    def update(self, current: float, now: float) -> str:
        if self.last is None or current != self.last:
            if self.last is not None:
                self.pressed = False  # the clock moved: a later pause (a lesson's question stop) gets its own press
            self.last, self.since = current, now
            return "ok"
        return "stalled" if now - self.since >= cfg.WEB_STALL else "ok"


def press_play_once(target: str, progress: Progress) -> bool:
    """A paused video gets one press on play per pause: a pause that survives the press is left alone
    (the stall rule ends the clip). True if pressed now."""
    if progress.pressed:
        return False
    progress.pressed = True
    _eval(_PLAY_JS, target, gesture=True)
    return True


def prepare(target: str) -> bool:
    """Pause and rewind the video; the recorder starts, then play is pressed (file = the video)."""
    return _eval(_PREPARE_JS, target, gesture=True) == "ok"


def current_url(target: str) -> str:
    """The page's own address: private, only for the loop guard (never logged or sent)."""
    value = _eval("location.href", target, 10)
    return value if isinstance(value, str) and value not in ("gone", "error") else ""


# Runs inside the page: finds the next video of the SAME site and moves to it. `DONE` is the list of
# pages already recorded (the browser's own addresses; they never leave the browser). It only clicks
# a link or button: nothing is typed (FR-010).
_NEXT_JS = r"""
((DONE) => {
  const here = location.origin, strip = u => String(u).split('#')[0];
  const done = new Set(DONE.map(strip)); done.add(strip(location.href));
  const shown = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const same = a => { try { return new URL(a.href, location.href).origin === here; } catch (e) { return false; } };
  const label = e => ((e.getAttribute('aria-label') || '') + ' ' + (e.getAttribute('title') || '') + ' ' + (e.innerText || '')).trim();
  const NEXT = /^(next( (lesson|video|lecture|episode|chapter|class|clip))?|التالي|الدرس التالي|الفيديو التالي|المقطع التالي|الحلقة التالية|المحاضرة التالية)\s*[>›»→]?$/i;
  const go = e => { if (e.tagName === 'A' && e.href) { location.href = e.href; } else { e.click(); } return true; };
  const all = [...document.querySelectorAll('a[href], button, [role=button]')].filter(shown);
  // sibling pages first: links to pages one level beside this one (a lesson list). When the page has
  // such a list, only it is used, so the site's side menu (other sections) is never mistaken for «next».
  const segs = p => p.replace(/\/+$/, '').split('/');
  const mine = segs(location.pathname);
  if (mine.length >= 4) {
    const sib = [];
    for (const a of all) {
      if (a.tagName !== 'A') continue;
      let u; try { u = new URL(a.href, location.href); } catch (e) { continue; }
      const q = segs(u.pathname);
      if (u.origin === here && q.length === mine.length && q.slice(0, -1).join('/') === mine.slice(0, -1).join('/')
          && !sib.some(x => x.pathname === u.pathname)) sib.push(u);
    }
    if (sib.length >= 2) {
      const nxt = sib.find(u => !done.has(strip(u.href)));
      if (nxt) { location.href = nxt.href; return 'list'; }
      return 'none';
    }
  }
  const rel = document.querySelector('a[rel~=next][href]');
  if (rel && same(rel) && !done.has(strip(rel.href))) { go(rel); return 'button'; }
  const btn = all.find(e => NEXT.test(label(e)) && (e.tagName !== 'A' || (same(e) && !done.has(strip(e.href)))) && !e.disabled && e.getAttribute('aria-disabled') !== 'true');
  if (btn) { go(btn); return 'button'; }
  const groups = new Map();
  for (const a of all) {
    if (a.tagName !== 'A' || !same(a) || /^#|^javascript:/i.test(a.getAttribute('href') || '')) continue;
    const box = a.closest('ul, ol, nav, [class*=playlist i], [class*=lesson i], [class*=episode i], [class*=curriculum i], [class*=chapter i]') || a.parentElement;
    if (!groups.has(box)) groups.set(box, []);
    groups.get(box).push(a);
  }
  let best = [...groups.values()].filter(g => g.length >= 3).sort((x, y) => y.length - x.length)[0];
  if (best) { const nxt = best.find(a => !done.has(strip(a.href))); if (nxt) { go(nxt); return 'list'; } }
  return 'none';
})
"""


def find_next(target: str, done_pages: set[str], last_sid: int = 0) -> str | None:
    """Move to the next video of the site by looking at the page: the page's own autoplay (the video's
    source already changed), a «next» control, or the page's list in order, skipping pages already
    recorded. Returns how it moved ("autoplay", "button", "list") or None when there is no next."""
    p = probe(target)
    if last_sid and p["state"] in ("playing", "paused") and p["sid"] not in (0, last_sid):
        return "autoplay"
    pages = json.dumps(sorted(done_pages))
    how = _eval(f"({_NEXT_JS.strip()})({pages})", target, 10, gesture=True)
    if how in ("button", "list"):
        return how
    deadline = time.monotonic() + cfg.WEB_AUTOPLAY_WAIT  # no control: the page may still move by itself
    while time.monotonic() < deadline:
        time.sleep(1)
        p = probe(target)
        if p["state"] in ("playing", "paused") and last_sid and p["sid"] not in (0, last_sid):
            return "autoplay"
    return None


# A lesson's own question stops pause the video before its end. Without this the file keeps a still,
# silent stretch until the next check (10-30 s each). This presses play again at once, as the
# play button would; it never touches an ended video and never answers or types anything.
_RESUME_JS = r"""
(() => {
  const findVideo = () => { let v = document.querySelector('video'); if (v) return v; for (const f of document.querySelectorAll('iframe')) { try { v = f.contentDocument && f.contentDocument.querySelector('video'); if (v) return v; } catch (e) {} } return null; };
  const v = findVideo();
  if (!v) return 'none';
  if (v.__crResume) return 'ok';
  v.__crResume = true;
  v.addEventListener('pause', () => {
    setTimeout(() => {
      const d = isFinite(v.duration) ? v.duration : 0;
      if (v.paused && !v.ended && (!d || v.currentTime < d - 0.5)) v.play().catch(() => {});
    }, 500);
  });
  return 'ok';
})()
"""


def find_and_play(target: str) -> bool:
    """Press play on the page's video, and keep it playing through the lesson's own pauses.
    False when the page has no video."""
    ok = _eval(_PLAY_JS, target, gesture=True) == "ok"
    if ok:
        _eval(_RESUME_JS, target, gesture=True)
    return ok


def _profile() -> str:
    return cfg.WEB_PROFILE.replace("~", "/Users/" + cfg.env("MAC_USER", "macuser"))


def _launch_mac() -> None:
    """Chrome on the Mac's persistent web profile (keeps the user's sign-ins). It starts on a
    blank page; the address travels through DevTools, never on a command line."""
    mac.run(f"open -na 'Google Chrome' --args --user-data-dir={shlex.quote(_profile())} "
            f"--remote-debugging-port={webjoin.PORT} --no-first-run --no-default-browser-check "
            "--autoplay-policy=no-user-gesture-required --disable-features=Translate --lang=en "
            "--new-window about:blank")


def open_page(url: str, target: str) -> bool:
    """Open the page. The address only travels through the DevTools tunnel."""
    if target == "mac":
        _launch_mac()
    close(target)  # a fresh connection for a fresh browser
    try:
        _conn(target).send("Page.navigate", {"url": url})
    except (OSError, ValueError, websocket.WebSocketException):
        close(target)
        return False
    time.sleep(1)
    close(target)  # the first call on the connection that sent the navigation hangs for 10 s
    return True


def reload(target: str) -> bool:
    """Load the current page again (after the user signed in)."""
    try:
        _cdp(target, "Page.reload", {})
    except (OSError, ValueError, websocket.WebSocketException):
        return False
    return True


def theater(target: str) -> bool:
    """Mac: the video fills its own normal window, which the user can work beside (the recorder
    cuts the browser's tab strip and address bar off the picture). True when the page has a video."""
    ok = _eval(_THEATER_JS, target, gesture=True) == "ok"
    _eval(_HIDE_CONTROLS_JS, target)
    w, h = THEATER_SIZE
    try:
        win = _cdp(target, "Browser.getWindowForTarget", {})["windowId"]
        _cdp(target, "Browser.setWindowBounds", {"windowId": win, "bounds": {"windowState": "normal", "width": w, "height": h + 120}})
        _, bars = window_ui_px(target)  # then exactly 16:9 of picture under the browser's own bars
        _cdp(target, "Browser.setWindowBounds", {"windowId": win, "bounds": {"width": w, "height": h + round(bars)}})
    except (OSError, ValueError, KeyError, websocket.WebSocketException):
        log.warning("web video window size failed")  # the window keeps its size
    time.sleep(0.5)
    return ok


def window_ui_px(target: str) -> tuple[float, float]:
    """(scale, height in points of the browser's own bars: tabs, address bar). The recorder cuts
    this many pixels (points × scale) off the top of the window picture."""
    raw = _eval("JSON.stringify([devicePixelRatio, outerHeight - innerHeight])", target)
    try:
        scale, bars = json.loads(raw)
        return float(scale), max(0.0, float(bars))
    except (TypeError, ValueError):
        return 1.0, 0.0


def crop_top_px(target: str) -> int:
    scale, bars = window_ui_px(target)
    return round(bars * scale)


def close_browser(target: str) -> None:
    """End of a Mac sequence: close the web profile's own Chrome (never the user's normal one)."""
    try:
        _cdp(target, "Browser.close", {})
    except (OSError, ValueError, websocket.WebSocketException):
        pass
    close(target)


def fullscreen(target: str) -> bool:
    """HelpServer: the page's video fills its virtual screen (the player's «f» key as a real key
    press, else the browser's own request). The Mac never goes full screen: `theater`."""
    if target == "mac":
        return theater(target)
    if _eval("!!document.fullscreenElement", target) is True:
        return True
    try:
        _eval(_HIDE_CONTROLS_JS, target)  # SC-002: nothing but the picture
        _cdp(target, "Page.bringToFront", {})  # on the Mac a page in the background is refused full screen
        for kind in ("keyDown", "keyUp"):
            _cdp(target, "Input.dispatchKeyEvent",
                 {"type": kind, "key": "f", "code": "KeyF", "windowsVirtualKeyCode": 70,
                  **({"text": "f"} if kind == "keyDown" else {})})
        time.sleep(0.5)
        if _eval("!!document.fullscreenElement", target) is True:
            return True
        _eval(_FULLSCREEN_JS, target, gesture=True)
        time.sleep(1.5)  # macOS animates into full screen: the recorder must see the settled picture
        return _eval("!!document.fullscreenElement", target) is True
    except (OSError, ValueError, websocket.WebSocketException):
        log.warning("web video full screen failed")  # the picture is just smaller
        return False


# Runs on a page of program cards: the program pages, in page order (a link two levels under /programs/:
# one level deeper are the lessons).
_PROGRAMS_JS = r"""
(() => {
  const seen = new Set(), out = [];
  for (const a of document.querySelectorAll('a[href*="/programs/"]')) {
    const u = new URL(a.href, location.href);
    const m = u.pathname.match(/\/programs\/[^\/]+\/[^\/]+\/?$/);
    if (!m || u.origin !== location.origin || seen.has(u.pathname)) continue;
    const r = a.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    seen.add(u.pathname); out.push(u.href);
  }
  return JSON.stringify(out);
})()
"""


def list_programs(target: str, wait: int = 60) -> list[str]:
    """The program pages of the open page of cards, in order. The cards appear a little after the page
    loads, so it looks again for up to `wait` seconds. They are the browser's own addresses: kept
    private in the sequence, never logged or sent (FR-014)."""
    deadline = time.monotonic() + wait
    while True:
        try:
            data = json.loads(_eval(_PROGRAMS_JS, target))
        except (ValueError, TypeError):
            data = []
        found = [u for u in data if isinstance(u, str)] if isinstance(data, list) else []
        if found or time.monotonic() >= deadline:
            return found
        time.sleep(2)


# A program page keeps most of its lessons in sections that start folded, and lists the rest lazily.
# Opening the folded sections and scrolling shows them; nothing is typed (FR-010). Only links that lie
# UNDER the page's own path are lessons of this program (the side menu's other sections are not).
_LESSONS_JS = r"""
(() => {
  for (const b of document.querySelectorAll('[aria-expanded=false]')) { try { b.click(); } catch (e) {} }
  for (const e of [document.scrollingElement, ...document.querySelectorAll('*')]) {
    if (e && e.scrollHeight > e.clientHeight + 50) e.scrollTop = e.scrollHeight;
  }
  const pm = location.pathname.match(/^(.*\/programs\/[^\/]+\/[^\/]+)/);
  const base = (pm ? pm[1] : location.pathname.replace(/\/$/, '')) + '/', seen = new Set(), out = [];
  for (const a of document.querySelectorAll('a[href]')) {
    let u; try { u = new URL(a.href, location.href); } catch (e) { continue; }
    if (u.origin !== location.origin || !u.pathname.startsWith(base)) continue;
    if (!/\/programs\/[^\/]+\/[^\/]+\/[^\/]+\/?$/.test(u.pathname) || seen.has(u.pathname)) continue;
    seen.add(u.pathname); out.push(u.href);
  }
  return JSON.stringify(out);
})()
"""


def list_lessons(target: str, wait: int = 45) -> list[str]:
    """Every lesson page of the open program page, in page order, after its sections are opened and the
    page scrolled. It looks again until the list stops growing (3 looks in a row) or `wait` seconds pass.
    The addresses are the browser's own: kept private in the sequence, never logged or sent."""
    deadline = time.monotonic() + wait
    best: list[str] = []
    stable = 0
    while True:
        try:
            data = json.loads(_eval(_LESSONS_JS, target))
        except (ValueError, TypeError):
            data = []
        found = [u for u in data if isinstance(u, str)] if isinstance(data, list) else []
        if len(found) > len(best):
            best, stable = found, 0
        elif best:
            stable += 1
        if (best and stable >= 3) or time.monotonic() >= deadline:
            return best
        time.sleep(4)


# On a program (or month) page: open the first link that lies UNDER the page's own path, i.e. its first
# lesson. The page's side menu (other sections) is never under it. Click only; nothing typed (FR-010).
_DESCEND_JS = r"""
((DONE) => {
  const done = new Set(DONE.map(u => String(u).split('#')[0]));
  const here = location.pathname.replace(/\/+$/, '');
  const shown = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  for (const a of document.querySelectorAll('a[href]')) {
    let u; try { u = new URL(a.href, location.href); } catch (e) { continue; }
    if (u.origin !== location.origin || !u.pathname.startsWith(here + '/') || !shown(a)) continue;
    if (done.has(u.href.split('#')[0])) continue;
    location.href = u.href; return 'child';
  }
  return 'none';
})
"""


def descend(target: str, done_pages: set[str]) -> str | None:
    """Go down one level from a program page to its first lesson not yet done; None when there is none."""
    r = _eval(f"({_DESCEND_JS})({json.dumps(sorted(done_pages))})", target, gesture=True)
    return r if r == "child" else None
