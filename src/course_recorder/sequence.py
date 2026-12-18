"""A Sequence: record web videos one after another (feature 007, data-model.md).

The page address of the user and of each clip is a private value: it is never in a repr, log
line, Telegram message or CLI output.
"""

import fcntl
import json
import logging
import os
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from . import config as cfg
from . import destination
from .store import safe_name
from .webvideo import Progress, clean_title, over_limit, video_ended

log = logging.getLogger(__name__)

STATES = (
    "queued", "opening", "waiting_signin", "recording", "finishing",
    "ended", "stopped", "ended_for_course", "failed",
)
TERMINAL = ("ended", "stopped", "ended_for_course", "failed")
ACTIVE = tuple(s for s in STATES if s not in TERMINAL)

_CLIP_TIMES = ("started_at", "ended_at")
_SEQ_TIMES = ("created_at", "ended_at", "signin_since", "signin_reminded_at")


@dataclass
class Clip:
    order: int  # 1-based
    title: str = ""  # from the page; empty → fallback name
    program: str = ""  # the program the lesson belongs to (feature 008); empty → saved flat in recordings/
    page: str = field(default="", repr=False)  # the clip's own page (loop guard); never logged
    sid: int = field(default=0, repr=False)  # hash of the video's source (loop guard); never the address
    file: str | None = None  # final name in recordings/
    expected_s: float | None = None  # the video's own length from the page
    duration_s: float | None = None  # recorded file length
    quality: dict | None = None  # {ok, problems[], measures} from quality.check
    partial: bool = False  # stopped by the user or cut by a failure
    archived: bool | None = None  # stored at the chosen destination (None: not tried yet)
    started_at: datetime | None = None
    ended_at: datetime | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in _CLIP_TIMES:
            if d[k] is not None:
                d[k] = d[k].isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Clip":
        d = dict(d)
        for k in _CLIP_TIMES:
            if d.get(k):
                d[k] = datetime.fromisoformat(d[k])
        return cls(**d)


@dataclass
class Sequence:
    id: str
    url: str = field(repr=False)  # the page the user named; never logged or sent
    recorder: str = "server"  # server | mac
    limit: int | None = None  # max clips; None = until the page has no next
    state: str = "queued"
    stop_requested: bool = False
    clips: list = field(default_factory=list)  # list[Clip], in recording order
    created_at: datetime | None = None
    ended_at: datetime | None = None
    signin_since: datetime | None = None
    signin_reminded_at: datetime | None = None
    summary: dict | None = None  # counts, failed, total seconds, reason it ended
    all_programs: bool = False  # feature 008: `url` is a page of program cards; record every program in order
    programs: list = field(default_factory=list, repr=False)  # the program pages found (private; never shown)
    program_index: int = 0  # which program of the run is being recorded (0-based)
    skipped: list = field(default_factory=list)  # lessons without a video: [{"program", "title"}]
    skipped_pages: list = field(default_factory=list, repr=False)  # their pages (private; loop guard)
    known: list = field(default_factory=list, repr=False)  # lesson paths already recorded in earlier runs (private); a programs run skips them
    queue: list | None = field(default=None, repr=False)  # the open program's lesson pages still to record (private); None = its list is not read yet

    def __post_init__(self):
        if self.state not in STATES:
            raise ValueError(f"unknown state {self.state}")
        if self.recorder not in ("server", "mac"):
            raise ValueError(f"unknown recorder {self.recorder}")
        if self.limit is not None and self.limit < 1:
            raise ValueError("limit must be at least 1")
        self.clips = [c if isinstance(c, Clip) else Clip.from_dict(c) for c in self.clips]

    @property
    def active(self) -> bool:
        return self.state in ACTIVE

    def to_dict(self) -> dict:
        d = asdict(self)
        d["clips"] = [c.to_dict() for c in self.clips]
        for k in _SEQ_TIMES:
            if d[k] is not None:
                d[k] = d[k].isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Sequence":
        d = dict(d)
        for k in _SEQ_TIMES:
            if d.get(k):
                d[k] = datetime.fromisoformat(d[k])
        return cls(**d)


class SequenceStore:
    """JSON file with a lock, like `store.Store`. Holds the user's page addresses → mode 600."""

    def __init__(self, path: Path):
        self.path = path

    def all(self) -> list[Sequence]:
        if not self.path.exists():
            return []
        return [Sequence.from_dict(d) for d in json.loads(self.path.read_text())["sequences"]]

    def get(self, seq_id: str) -> Sequence | None:
        return next((s for s in self.all() if s.id == seq_id), None)

    def active(self) -> Sequence | None:
        return next((s for s in self.all() if s.active), None)

    def _save_all(self, seqs: list[Sequence]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"sequences": [s.to_dict() for s in seqs]},
                                  ensure_ascii=False, indent=1))
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    @contextmanager
    def _lock(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path.with_suffix(".lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def add(self, seq: Sequence) -> None:
        """Only one sequence runs at a time (error `busy`)."""
        with self._lock():
            seqs = self.all()
            if seq.active and any(s.active for s in seqs):
                raise ValueError("busy")
            self._save_all(seqs + [seq])

    def put(self, seq: Sequence) -> None:
        """Save one sequence. A stop asked meanwhile (CLI/button) is never lost."""
        with self._lock():
            seqs = self.all()
            for i, s in enumerate(seqs):
                if s.id == seq.id:
                    seq.stop_requested = seq.stop_requested or s.stop_requested
                    seqs[i] = seq
            self._save_all(seqs)

    def request_stop(self, seq_id: str) -> bool:
        with self._lock():
            seqs = self.all()
            for s in seqs:
                if s.id == seq_id and s.active:
                    s.stop_requested = True
                    self._save_all(seqs)
                    return True
        return False


# --- the step machine ------------------------------------------------------------------------
#
# The daemon calls `step(seq, env)` every tick; each call does one small piece of work. Everything
# that touches a machine (browser, recorder, Telegram, clock) comes in through `Env`, so the
# machine is tested with fakes. Nothing in here logs or sends a page address.

REASON = {
    "no_next": "ما لقيت مقطع ثاني",
    "loop": "رجعت لمقطع سبق وسجّلته",
    "limit": "وصلت العدد اللي طلبته",
    "stop": "أوقفته بطلبك",
    "course": "لأن دورة قربت وتحتاج الجهاز",
    "disk": "المساحة قليلة",
    "recorder": "الجهاز اللي يسجّل ما اشتغل",
    "no_video": "ما لقيت فيديو في الصفحة",
    "signin": "الموقع يطلب تسجيل دخول",
    "error": "صار خطأ غير متوقع",
}
OPEN_WAIT = 60  # seconds to find a video on a page that is loading
META_WAIT = 15  # seconds to wait for the video's length before starting without it (live streams)
ERRORS_MAX = 6  # consecutive unreadable probes (about a minute) → the clip failed
END_POLL = 15  # seconds before a known end: poll fast so the file stops with the video


@dataclass
class Run:
    """In-memory working state; rebuilt empty after a restart (`recover`)."""
    session: bool = False  # the recorder's session (browser, screen) is up
    opened_at: datetime | None = None
    seen_at: datetime | None = None  # when the page first showed a video whose length is not known yet
    first_sid: int = 0
    progress: Progress | None = None
    t0: datetime | None = None  # when this clip began playing
    lead_s: float = 0.0  # recorder started this long before play
    errors: int = 0
    end_why: str = ""
    jobs: list = field(default_factory=list)  # [(clip order, future)]
    conclude: tuple | None = None  # (state, reason) waiting for the background jobs
    step_errors: int = 0  # consecutive unexpected errors in `step`
    signed: bool = False  # the user pressed «سجّلت دخولي»
    reopen: str = ""  # a page to open when the sequence moves to the Mac (private)
    ignore_order: int = 0  # a clip cut by a sign-in page: recording that video again is not a loop
    drill: int = 0  # steps taken from a program page down to its first lesson


@dataclass
class Env:
    now: Callable[[], datetime]
    notify: Callable[..., Any]
    web: Any  # webvideo-like: open_page probe prepare fullscreen find_and_play press_play_once current_url find_next
    rec: Any  # begin(seq) start_clip(seq, clip) stop_clip(seq, clip, base, expected_s)->finalizer end(seq)
    course_soon: Callable[[str, float], bool]  # (recorder, minutes) → a course needs it that soon
    disk_ok: Callable[[str], bool]
    submit: Callable[[Callable], Any]  # run in the background → future (done(), result())
    ask_destination: Callable[[Any], None]
    sleep: Callable[[float], None] = time.sleep
    runs: dict = field(default_factory=dict)


def clip_basename(seq: Sequence, clip: Clip) -> str:
    """FR-005: the video's title; no title → the sequence's date and the video's number. With a
    program (feature 008, FR-010) the name is `<program>/<title>`: one folder per program."""
    stem = safe_name(clip.title) if clip.title else f"{seq.created_at:%Y-%m-%d}_فيديو_{clip.order}"
    return f"{safe_name(clip.program)}/{stem}" if clip.program else stem


def _mmss(seconds: float | None) -> str:
    s = int(seconds or 0)
    return f"{s // 60}:{s % 60:02d}"


def _title(clip: Clip) -> str:
    return clip.title or f"فيديو {clip.order}"


STEP_ERRORS_MAX = 6


def safe_step(seq: Sequence, env: Env) -> None:
    """`step`, but an unexpected error is logged by type only (its text could hold a page address)
    and ends the sequence after a few in a row, with the user told."""
    run = env.runs.setdefault(seq.id, Run())
    try:
        step(seq, env)
        run.step_errors = 0
    except Exception as e:
        run.step_errors += 1
        log.error("sequence step failed: %s", type(e).__name__)
        if run.step_errors >= STEP_ERRORS_MAX and not run.conclude:
            if seq.clips and seq.state == "recording":
                try:
                    _end_clip(seq, env, run, True, "error")
                except Exception as e2:
                    log.error("sequence end failed: %s", type(e2).__name__)
            _conclude(seq, env, run, "failed", "error")


def step(seq: Sequence, env: Env) -> None:
    run = env.runs.setdefault(seq.id, Run())
    _reap(seq, env, run)
    if not seq.active or run.conclude:
        return
    if seq.stop_requested and seq.state in ("queued", "opening"):
        return _conclude(seq, env, run, "stopped", "stop")
    {"queued": _queued, "opening": _opening, "waiting_signin": _waiting_signin, "recording": _recording,
     "finishing": _finishing}.get(seq.state, lambda *a: None)(seq, env, run)


def _target(seq: Sequence) -> str:
    return "helper" if seq.recorder == "server" else "mac"


def _queued(seq, env, run):
    if env.course_soon(seq.recorder, cfg.WEB_COURSE_GUARD.total_seconds() / 60):
        return _conclude(seq, env, run, "ended_for_course", "course")
    if not env.disk_ok(seq.recorder):
        return _conclude(seq, env, run, "failed", "disk")
    if not run.session:
        if not env.rec.begin(seq):
            return _conclude(seq, env, run, "failed", "recorder")
        run.session = True
    if not env.web.open_page(run.reopen or seq.url, _target(seq)):
        return _conclude(seq, env, run, "failed", "recorder")
    run.reopen = ""
    seq.state, run.opened_at = "opening", env.now()
    if seq.all_programs and not seq.programs:  # the page of program cards: list them, start with the first
        seq.programs = env.web.list_programs(_target(seq))
        if not seq.programs:
            return _conclude(seq, env, run, "failed", "no_video")
        seq.program_index = 0
        _open_program(seq, env, run)


DRILL_MAX = 4  # clicks from a program page to its first lesson


def _path(url: str) -> str:
    return urlparse(url).path.rstrip("/")


def _next_lesson(seq, env, target, done, sid):
    """Programs mode: the program's own lesson list decides the next lesson, because a page's «next»
    link never sees the sections that start folded. With no list it is the page's «next» link."""
    if seq.queue is None:
        return env.web.find_next(target, done, sid)
    seen = {_path(u) for u in done} | set(seq.known)
    while seq.queue:
        url = seq.queue.pop(0)
        if _path(url) not in seen and env.web.open_page(url, target):
            return url
    return None


def _open_program(seq, env, run) -> bool:
    seq.queue = None
    if not env.web.open_page(seq.programs[seq.program_index], _target(seq)):
        _conclude(seq, env, run, "failed", "recorder")
        return False
    run.drill, run.opened_at, run.seen_at, seq.state = 1, env.now(), None, "opening"  # 1: going down to the first lesson
    return True


def _next_program(seq, env, run) -> bool:
    """FR-013: a program ran out of lessons; move to the next program's page when there is one."""
    if seq.program_index + 1 >= len(seq.programs):
        return False
    seq.program_index += 1
    return _open_program(seq, env, run) or True


def _read_lessons(seq, env, run, target) -> bool:
    """First look at a program page: read its whole lesson list and go to the first lesson not yet
    recorded. True when this step is done (a lesson, the next program or the end was chosen)."""
    urls = env.web.list_lessons(target)
    if not urls:
        return False
    seq.queue = urls
    done = {c.page for c in seq.clips if c.page} | set(seq.skipped_pages)
    if _next_lesson(seq, env, target, done, 0) is None:  # every lesson was recorded before
        if not _next_program(seq, env, run):
            _conclude(seq, env, run, "ended", "no_next")
        return True
    run.drill, run.opened_at, run.seen_at = 0, env.now(), None
    return True


def _opening(seq, env, run):
    target = _target(seq)
    if seq.programs and seq.queue is None and run.drill == 1 and _read_lessons(seq, env, run, target):
        return  # a program page may open on its first lesson already playing: the list decides, not the page
    p = env.web.probe(target)
    waited = (env.now() - (run.opened_at or env.now())).total_seconds()
    if p["state"] == "signin":
        return _need_signin(seq, env, run, env.web.current_url(target))
    if p["state"] in ("playing", "paused", "ended"):
        page = None
        if seq.clips and p["sid"] and p["sid"] == run.first_sid and not run.ignore_order:  # the video just recorded?
            page = env.web.current_url(target)
            if page == seq.clips[-1].page:  # the page has not moved yet
                if waited < OPEN_WAIT:
                    return
                return _conclude(seq, env, run, "ended", "no_next")
        run.seen_at = run.seen_at or env.now()
        if not p["duration"] and (env.now() - run.seen_at).total_seconds() < META_WAIT:
            return  # the page has not told the video's length yet
        page = env.web.current_url(target) if page is None else page
        if _seen(seq, page, p["sid"], run.ignore_order):  # FR-007: never the same video twice
            return _conclude(seq, env, run, "ended", "loop")
        return _start_clip(seq, env, run, p, page)
    if waited >= OPEN_WAIT:
        if seq.programs and 0 < run.drill <= DRILL_MAX:  # still on a program page: go down to its first lesson
            run.drill += 1
            if env.web.descend(target, {c.page for c in seq.clips if c.page} | set(seq.skipped_pages)) is None \
                    and not _next_program(seq, env, run):
                return _conclude(seq, env, run, "ended", "no_next")
            run.opened_at, run.seen_at = env.now(), None
            return
        if seq.clips or seq.skipped or seq.queue is not None:  # a later lesson without a video (reading, practice): skipped, not a failure
            return _skip_lesson(seq, env, run, p, target)
        return _conclude(seq, env, run, "failed", "no_video")


SKIPS_MAX = 25  # lessons without a video in a row: the list has run out of videos


def _skip_lesson(seq, env, run, p, target):
    """FR-011: a lesson page without a video is listed in the summary, not counted as a failure nor
    toward the limit; the sequence moves on to the next lesson of the page's list."""
    page = env.web.current_url(target)
    if page in seq.skipped_pages:  # already skipped and the page has not moved: nothing more to find
        return _conclude(seq, env, run, "ended", "no_next")
    seq.skipped.append({"program": clean_title(p.get("program", "")), "title": clean_title(p.get("title", ""))})
    if page:
        seq.skipped_pages.append(page)
    if len(seq.skipped) >= SKIPS_MAX and not seq.clips and seq.queue is None:  # a read lesson list is finite: no guard needed
        return _conclude(seq, env, run, "ended", "no_next")
    done = {c.page for c in seq.clips if c.page} | set(seq.skipped_pages)
    if _next_lesson(seq, env, target, done, 0) is None:
        if _next_program(seq, env, run):
            return
        return _conclude(seq, env, run, "ended", "no_next")
    run.opened_at, run.seen_at = env.now(), None


def _seen(seq: Sequence, page: str, sid: int, ignore: int = 0) -> bool:
    """The same page showing the same video as an earlier clip. A page that swaps its video without
    changing its address (a single-page site) is not a loop: the source differs."""
    return bool(page) and any(c.order != ignore and c.page == page and (not sid or not c.sid or c.sid == sid)
                           for c in seq.clips)


def _start_clip(seq, env, run, p, page=""):
    target = _target(seq)
    clip = Clip(order=len(seq.clips) + 1, title=clean_title(p["title"]), program=clean_title(p.get("program", "")),
                page=page, sid=p["sid"], expected_s=p["duration"] or None,
                started_at=env.now())
    env.web.prepare(target)  # nothing is saved before the recorder runs: a failure here just retries
    env.web.fullscreen(target)
    began = env.now()
    started = env.rec.start_clip(seq, clip)
    seq.clips.append(clip)
    if not started:
        clip.partial, clip.ended_at = True, env.now()
        clip.quality = {"ok": False, "problems": ["التسجيل ما بدأ"], "measures": {}}
        env.notify(f"⚠️ «{_title(clip)}»: التسجيل ما بدأ. تخطيته.")
        run.end_why, seq.state = "skipped", "finishing"
        return
    run.first_sid, run.progress, run.t0, run.errors, run.lead_s = p["sid"], Progress(), env.now(), 0, 0.0
    run.drill = 0  # a lesson was reached: later pages without a video are skipped, not drilled
    run.ignore_order = 0
    run.seen_at = None
    seq.state = "recording"
    env.web.find_and_play(target)  # if this fails the watch sees a paused video and presses play
    run.lead_s = (env.now() - began).total_seconds()
    where = "الماك" if seq.recorder == "mac" else "السيرفر"
    prog = f"البرنامج «{clip.program}» — " if clip.program else ""
    if clip.order == 1:
        env.notify(f"🔴 بدأت أسجّل من الموقع على {where}\n🎬 {prog}«{_title(clip)}»",
                   buttons=[[("⏹️ أوقف", f"web:stop:{seq.id}")]])
    else:
        env.notify(f"🎬 {prog}«{_title(clip)}» (رقم {clip.order})")
    if clip.expected_s and clip.expected_s <= END_POLL + 10:
        _recording(seq, env, run)  # a short video may end before the next tick: watch it now


def _recording(seq, env, run):
    target, clip = _target(seq), seq.clips[-1]
    if seq.stop_requested:
        return _end_clip(seq, env, run, True, "stop")
    if env.course_soon(seq.recorder, cfg.RECORD_BEFORE.total_seconds() / 60):
        return _end_clip(seq, env, run, True, "course")
    p = env.web.probe(target)
    elapsed = (env.now() - run.t0).total_seconds()
    if p["state"] in ("error", "none"):  # unreadable, or the page moved to one without a video
        run.errors += 1
        if run.errors >= ERRORS_MAX:
            env.notify(f"⚠️ «{_title(clip)}»: الصفحة وقفت تردّ. حفظت اللي سُجّل.")
            return _end_clip(seq, env, run, True, "page")
        return
    run.errors = 0
    if p["state"] == "signin":
        env.notify(f"⚠️ «{_title(clip)}»: الموقع طلب تسجيل دخول أثناء المقطع. حفظت اللي سُجّل.")
        return _end_clip(seq, env, run, True, "signin")
    dur = p["duration"] or 0
    if dur and 0 < dur - p["current"] <= END_POLL:  # close to the end: watch it closely
        for _ in range(END_POLL + 5):
            if video_ended(p, run.first_sid):
                break
            env.sleep(1)
            p = env.web.probe(target)
            if p["state"] in ("error", "none"):
                break
            if p["state"] == "paused":  # a question stop close to the end: press play, not wait
                env.web.press_play_once(target, run.progress)
    if video_ended(p, run.first_sid):
        return _end_clip(seq, env, run, False, "ended")
    if over_limit(dur, elapsed):
        env.notify(f"⚠️ «{_title(clip)}»: الفيديو ما انتهى في وقته. حفظت اللي سُجّل.")
        return _end_clip(seq, env, run, True, "limit_time")
    if p["state"] == "paused":
        env.web.press_play_once(target, run.progress)
    if run.progress.update(p["current"], elapsed) == "stalled":
        env.notify(f"⚠️ «{_title(clip)}»: الفيديو وقف ما يتقدّم. حفظت اللي سُجّل.")
        return _end_clip(seq, env, run, True, "stall")


def _end_clip(seq, env, run, partial: bool, why: str):
    clip = seq.clips[-1]
    clip.ended_at, clip.partial = env.now(), partial
    expected = clip.expected_s if not partial else None
    finalize = env.rec.stop_clip(seq, clip, clip_basename(seq, clip), expected, run.lead_s)
    run.jobs.append((clip.order, env.submit(finalize)))
    run.end_why, seq.state = why, "finishing"


def _finishing(seq, env, run):
    why = run.end_why
    if why == "stop" or seq.stop_requested:
        return _conclude(seq, env, run, "stopped", "stop")
    if why == "course" or env.course_soon(seq.recorder, cfg.WEB_COURSE_GUARD.total_seconds() / 60):
        return _conclude(seq, env, run, "ended_for_course", "course")
    if seq.limit is not None and len(seq.clips) >= seq.limit:
        return _conclude(seq, env, run, "ended", "limit")
    if not env.disk_ok(seq.recorder):
        return _conclude(seq, env, run, "failed", "disk")
    if why == "signin":  # cut by a sign-in page: wait for the user, then the same video again
        run.ignore_order = seq.clips[-1].order
        return _need_signin(seq, env, run, seq.clips[-1].page)
    done = {c.page for c in seq.clips if c.page} | set(seq.skipped_pages)
    if _next_lesson(seq, env, _target(seq), done, run.first_sid) is None:
        if _next_program(seq, env, run):
            return
        return _conclude(seq, env, run, "ended", "no_next")
    seq.state, run.opened_at, run.seen_at = "opening", env.now(), None


def _need_signin(seq, env, run, page: str):
    """FR-010/FR-006/FR-016: a sign-in page. The user signs in himself; nothing is ever typed. On the
    Mac he uses the saved profile there. On HelpServer the sequence stays, frees the virtual screen so
    he can open HelpServer's sign-in browser, and takes it back when he says he signed in."""
    target = _target(seq)
    seq.state, seq.signin_since, seq.signin_reminded_at = "waiting_signin", env.now(), env.now()
    run.signed = False
    if seq.recorder == "server":
        run.reopen = page or ""
        env.rec.end(seq)
        env.web.close(target)
        run.session = False
        env.notify(_SIGNIN_SERVER, buttons=_SIGNIN_BUTTONS(seq))
        return
    env.notify("🔐 الموقع يطلب تسجيل دخول. سجّل دخولك أنت في المتصفح على الماك، وأنا أنتظر. بعدها اضغط الزر.",
               buttons=_SIGNIN_BUTTONS(seq))


_SIGNIN_SERVER = ("🔐 الموقع يطلب تسجيل دخول. فضّيت شاشة HelpServer عشان تدخل أنت بنفسك.\n"
                  "قل لي «افتح الشاشة» وأفتحها لك. سجّل دخولك، وانتظر نصف دقيقة، وبعدها اضغط الزر.")


def _SIGNIN_BUTTONS(seq):
    return [[("✅ سجّلت دخولي", f"web:signed:{seq.id}")], [("⏹️ أوقف", f"web:stop:{seq.id}")]]


def _waiting_signin(seq, env, run):
    """No give-up time: it reminds every WEB_SIGNIN_REMIND. It ends only by the user's stop or a
    course that needs the Mac (FR-013)."""
    target = _target(seq)
    if seq.stop_requested:
        return _conclude(seq, env, run, "stopped", "stop")
    if env.course_soon(seq.recorder, cfg.WEB_COURSE_GUARD.total_seconds() / 60):
        return _conclude(seq, env, run, "ended_for_course", "course")
    if not run.session:  # HelpServer: the recorder's browser is closed while the user signs in (FR-016)
        if run.signed:
            run.signed = False
            if not env.rec.begin(seq):  # starts the saved profile; closes the user's sign-in browser first
                return _conclude(seq, env, run, "failed", "recorder")
            run.session = True
            if not env.web.open_page(run.reopen or seq.url, target):
                return _conclude(seq, env, run, "failed", "recorder")
            run.reopen = ""
            seq.state, run.opened_at, run.seen_at, seq.signin_since = "opening", env.now(), None, None
            return
        return _remind_signin(seq, env)
    if run.signed:
        run.signed = False
        env.web.reload(target)
        resume = True
    else:
        resume = env.web.probe(target)["state"] in ("playing", "paused", "ended")  # the page shows it itself
    if resume:
        seq.state, run.opened_at, run.seen_at, seq.signin_since = "opening", env.now(), None, None
        return
    _remind_signin(seq, env)


def _remind_signin(seq, env):
    if env.now() - (seq.signin_reminded_at or env.now()) >= cfg.WEB_SIGNIN_REMIND:
        seq.signin_reminded_at = env.now()
        env.notify("🔐 ما زلت أنتظر تسجيل دخولك عشان أكمل.", buttons=_SIGNIN_BUTTONS(seq))


def _conclude(seq, env, run, state: str, why: str):
    run.conclude = (state, why)
    _maybe_finish(seq, env, run)


def _reap(seq, env, run):
    for order, job in list(run.jobs):
        if not job.done():
            continue
        run.jobs.remove((order, job))
        clip = next((c for c in seq.clips if c.order == order), None)
        try:
            res = job.result()
        except Exception as e:  # a failed save must be told, never silent (constitution I)
            log.error("clip save failed: %s", type(e).__name__)
            res = {"error": "ما قدرت أحفظ الملف"}
        if clip:
            _apply_result(seq, env, clip, res)
    if run.conclude:
        _maybe_finish(seq, env, run)


def _apply_result(seq, env, clip: Clip, res: dict):
    clip.file, clip.duration_s = res.get("file"), res.get("duration_s")
    clip.quality, clip.archived = res.get("quality"), res.get("archived")
    t = _title(clip)
    if res.get("error") or not clip.file:
        clip.quality = clip.quality or {"ok": False, "problems": [res.get("error", "ما انحفظ ملف")], "measures": {}}
        env.notify(f"❌ «{t}»: {res.get('error', 'ما انحفظ ملف')}")
        return
    note = " (ناقص)" if clip.partial else ""
    nas = "" if clip.archived is not False else f"\n⚠️ ما انحفظ الملف في {destination.label()}."
    if clip.quality and clip.quality.get("ok"):
        env.notify(f"✅ «{t}» — {_mmss(clip.duration_s)}{note} — الجودة: ممتازة{nas}")
    else:
        probs = "، ".join((clip.quality or {}).get("problems", [])) or "فيه مشكلة"
        env.notify(f"⚠️ «{t}» — {_mmss(clip.duration_s)}{note}\n❗ {probs}{nas}",
                   buttons=[[("🔁 أعد هذا المقطع", f"web:redo:{seq.id}:{clip.order}")]])


def _maybe_finish(seq, env, run):
    if run.jobs or not run.conclude:
        return
    state, why = run.conclude
    saved = [c for c in seq.clips if c.file]
    bad = [c for c in seq.clips if not c.file or not (c.quality or {}).get("ok")]
    seq.state, seq.ended_at = state, env.now()
    seq.summary = {"recorded": len(saved), "problems": len(bad), "reason": why, "skipped": len(seq.skipped),
                   "total_s": int(sum(c.duration_s or 0 for c in saved))}
    try:
        env.web.close(_target(seq))
        env.rec.end(seq)
    except Exception as e:
        log.warning("recorder clean-up: %s", type(e).__name__)
    extra = f"، منها {len(bad)} فيها مشكلة" if bad else ""
    skipped = f"\n⏭️ تخطيت {len(seq.skipped)} درس بدون فيديو" if seq.skipped else ""
    env.notify(f"🏁 انتهى التسلسل — {REASON.get(why, why)}\n🎬 سجّلت {len(saved)} مقطع{extra}{skipped}\n"
               f"⏱️ المجموع {_mmss(seq.summary['total_s'])}")
    if saved:
        env.ask_destination(seq)
    env.runs.pop(seq.id, None)


def recover(seq: Sequence, env: Env) -> None:
    """After a restart (FR-016): a clip with no saved file is finished as partial from what the
    recorder holds, the user is told, and the sequence carries on."""
    if not seq.active:
        return
    # a HelpServer sequence waiting for sign-in has no browser up (its screen was freed for the user)
    up = (bool(seq.clips) or seq.state == "waiting_signin") and not (seq.recorder == "server" and seq.state == "waiting_signin")
    run = env.runs.setdefault(seq.id, Run(session=up))
    lost = [c for c in seq.clips if not c.file and c.quality is None]
    for clip in lost:
        clip.partial, clip.ended_at = True, clip.ended_at or env.now()
        finalize = env.rec.stop_clip(seq, clip, clip_basename(seq, clip), None, 0.0)
        run.jobs.append((clip.order, env.submit(finalize)))
    if lost:
        env.notify(f"⚠️ الخدمة انعادت أثناء التسجيل. «{_title(lost[-1])}» انحفظ ناقص، وأكمل بعده.")
    if seq.state in ("recording", "finishing"):
        run.end_why, seq.state = "restart", "finishing"


def course_blocks(courses: list, recorder: str, minutes: float, t: datetime) -> bool:
    """FR-013: does a course need this recorder within `minutes` (or already use it)? A HelpServer
    sequence yields to HelpServer courses; a Mac sequence to every course, since any of them can
    fall back to the Mac."""
    for c in courses:
        if recorder == "server" and c.recorder == "mac":
            continue
        if c.status in ("opening", "recording", "stopping"):
            return True
        if c.status in ("scheduled", "checking", "ready", "failed"):
            end = c.end or c.start + timedelta(hours=3)
            if end > t and c.start - t < timedelta(minutes=minutes):
                return True
    return False
