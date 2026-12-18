"""The scheduler: runs each course's steps on time and watches the recording.

One loop every 10 s: due steps (check/open/record/health/ask), a 30-second meeting watch while
recording, transfer retries, and Telegram button presses. Every failure alerts the user
(Principle I); course links never reach logs or Telegram (Principle III).
"""

import glob
import json
import shutil
import logging
import signal
import sys
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from . import config as cfg
from . import destination, helper, intake, mac, obs, reminder, sequence, telegram, webjoin, webrec, webvideo
from .mac import MacError
from .schedule import due_steps, short_margin, timing
from .links import service
from .sequence import SequenceStore
from .store import ACTIVE, Course, Store, new_id, safe_name, transition, unique_name

log = logging.getLogger("course-recorder")
TICK = 10
WATCH_EVERY = timedelta(seconds=30)
PULL_RETRY = timedelta(minutes=5)
PULL_GIVE_UP = timedelta(hours=1)

PROBLEM_FIX = {
    "unreachable": ("ما يرد (نايم أو طافي)", "صحّه وخلّه على الشاحن."),
    "locked": ("الشاشة مقفلة", "افتح قفل الماك."),
    "battery": ("مو على الشاحن", "وصّله بالشاحن."),
    "space": ("المساحة قليلة", "فضّ ٥ جيجا على الأقل."),
    "obs": ("OBS ما يستجيب", "افتح OBS وتأكد إن WebSocket شغّال."),
}


def now() -> datetime:
    return datetime.now(cfg.TZ)


_DAYS = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")


def when(t: datetime) -> str:
    """Weekday + date + time, so a wrong date in a reminder is obvious to the user."""
    return f"{_DAYS[t.weekday()]} {t:%d/%m}  ⏰ {t:%H:%M}"


def notify(text: str, photo: bytes | None = None, buttons=None) -> int | None:
    """Alerts must never crash the loop; failures are logged without secrets."""
    try:
        if photo:
            telegram.send_photo(photo, text, buttons)
            return None
        return telegram.send(text, buttons)
    except telegram.TelegramError as e:
        log.error("telegram: %s", e)
        return None


def snap(c: Course | None = None) -> bytes | None:
    if c is not None and c.recorder == "server":
        try:
            return webjoin.snapshot("helper", c.link)
        except Exception as e:
            log.warning("helper snapshot failed: %s", type(e).__name__)
            return None
    try:
        with obs.connect() as c:
            return obs.snapshot(c)
    except Exception as e:  # snapshot is best-effort decoration of an alert
        log.warning("snapshot failed: %s", type(e).__name__)
        return None


def mark(c: Course, step: str, ok: bool, error: str = "") -> None:
    c.steps[step] = {"done_at": now().isoformat(), "ok": ok, "error": error}


# --- steps ---

def readiness_problems() -> list[str]:
    if not mac.reachable():
        return ["unreachable"]
    problems = []
    mac.wake_display()
    if not mac.unlocked():
        problems.append("locked")
    if not mac.on_ac():
        problems.append("battery")
    if mac.free_gb() < cfg.MIN_FREE_GB:
        problems.append("space")
    if not mac.launch_obs():
        problems.append("obs")
    return problems


def do_check(c: Course) -> None:
    if c.status in ("opening", "recording", "stopping"):
        mark(c, "check", False, "superseded")  # a retry that came after recording began
        return
    if c.status in ("scheduled", "ready", "failed"):
        transition(c, "checking")
    problems = readiness_problems()
    t = now()
    if not problems:
        if c.steps.get("check_alerted"):
            notify(f"✅ الماك صار جاهز. دورة «{c.name}» ماشية.")
        transition(c, "ready")
        mark(c, "check", True)
        return
    text = "، ".join(PROBLEM_FIX[p][0] for p in problems)
    fix = " ".join(PROBLEM_FIX[p][1] for p in problems)
    if not c.steps.get("check_alerted"):
        notify(f"⚠️ الماك مو جاهز\n📚 «{c.name}» — تبدأ {c.start:%H:%M}\n❗ {text}\n👈 {fix}")
        c.steps["check_alerted"] = True
    transition(c, "failed")
    if t + cfg.CHECK_RETRY < c.start - cfg.RECORD_BEFORE:
        c.steps["check_retry_at"] = (t + cfg.CHECK_RETRY).isoformat()
    else:
        mark(c, "check", False, text)  # give up retrying; open/record still run (FR-016)


def course_seconds_left(c: Course) -> int:
    end = c.end or c.start + timedelta(hours=3)
    return max(int((end - now()).total_seconds()) + 3600, 1800)


def do_open(c: Course) -> None:
    transition(c, "opening")
    try:
        mac.keep_awake(course_seconds_left(c))
        comfort_steps(c)
        mac.ensure_record_dir()
        if not mac.launch_obs():
            raise MacError("obs")
        with obs.connect() as o:
            obs.ensure_scene(o)
        if service(c.link) == "webex":  # feature 004: Webex always joins in the private Chrome
            c.joined_via = "browser"
            status = webjoin.join(c.link, zoom_name(), timeout=90)
            with obs.connect() as o:
                obs.switch_to_browser(o)
            if status != "joined":
                join_problem(c, status)
        else:
            mac.open_meeting(c.link)
        mark(c, "open", True)
    except Exception as e:
        mark(c, "open", False, type(e).__name__)
        notify(f"❌ «{c.name}»: فشل فتح OBS أو رابط الدورة. تأكد إن الماك صاحي ومفتوح.")
        log.error("open failed: %s", e)
    # Stay in "opening" until record; admission is confirmed by the watch (FR-019).


def comfort_steps(c: Course) -> None:
    """Optional open steps; a failure is reported and never blocks the meeting (FR-029)."""
    try:
        if not mac.sleep_disabled():
            if mac.set_sleep_disabled(True):
                c.steps["sleep_toggled"] = True
            else:
                raise MacError("sleep shortcut")
    except MacError as e:
        log.warning("sleep shortcut: %s", e)
        notify(f"⚠️ «{c.name}»: ما قدرت أشغّل «وضع السكون». خلّ الماك مفتوح وعلى الشاحن.")
    if not mac.focus(True):
        log.warning("focus on failed (Shortcut missing?)")
    try:  # FR-028: Zoom renders no audio while the Mac output is muted / at zero
        vol, muted = mac.output_volume()
        if muted or vol < 10:
            c.steps["volume_before"] = [vol, muted]
            mac.set_output_volume(15, False)
    except (MacError, ValueError) as e:
        log.warning("volume: %s", e)


def restore_volume(c: Course) -> None:
    before = c.steps.pop("volume_before", None)
    if before:
        try:
            mac.set_output_volume(before[0], before[1])
        except MacError as e:
            log.warning("volume restore: %s", e)


def do_record(c: Course) -> None:
    try:
        with obs.connect() as o:
            obs.ensure_scene(o)
            if c.joined_via == "zoom" and mac.in_meeting():  # admission side effects run in watch
                obs.select_meeting_window(o, "zoom")
            obs.start(o)
            time.sleep(2)
            ok = obs.is_recording(o)
    except Exception as e:
        ok = False
        log.error("record failed: %s", e)
    if not ok:
        # Not marked done, so the next tick tries again (Principle I); alert once.
        if not c.steps.get("record_alerted"):
            c.steps["record_alerted"] = True
            notify(f"❌ «{c.name}»: ما قدرت أبدأ التسجيل. بظل أحاول. افتح OBS وتأكد إنه شغّال.")
        return
    if c.status != "opening":
        transition(c, "opening")
    transition(c, "recording")
    mark(c, "record", True)
    c.steps.setdefault("record_started_at", now().isoformat())  # kept from HelpServer after a takeover
    c.next_health_at = now() + timing(c)["health_every"]
    notify(f"🔴 بدأ التسجيل\n📚 «{c.name}»\n🎥 نافذة {app_name(c)} + صوت الاجتماع")


def ensure_recording() -> str:
    """Recording must be running; relaunch OBS if it crashed (FR-025). Returns a problem or ""."""
    try:
        with obs.connect() as o:
            if obs.is_recording(o):
                return ""
            obs.start(o)
            return "التسجيل كان واقف، شغّلته من جديد"
    except Exception as e:
        log.error("obs: %s", type(e).__name__)
    if not mac.launch_obs():
        return "OBS طايح وما قدرت أشغّله"
    with obs.connect() as o:
        obs.ensure_scene(o)
        obs.select_meeting_window(o, "zoom")
        obs.start(o)
    return "OBS طاح، شغّلته من جديد وكمّلت التسجيل"


def do_health(c: Course) -> None:
    """Every 5 minutes: recording, Mac state, window, audio, host; message only on problems
    (FR-022, FR-025, FR-026)."""
    c.next_health_at = now() + timing(c)["health_every"]
    problems, ask_reason = [], ""
    try:
        mac.keep_awake(course_seconds_left(c))
        if p := ensure_recording():
            problems.append(p)
        if not mac.unlocked():
            problems.append("الماك انقفل، افتحه (التسجيل يوقف وهو مقفول)")
        if not mac.on_ac():
            problems.append("الماك مو على الشاحن")
        if mac.free_gb() < 2:
            problems.append("المساحة قربت تخلص")
        if c.joined_via == "zoom" and mac.unminimize_meeting():
            problems.append("نافذة الاجتماع كانت مصغّرة، رجّعتها")
        if c.joined_via == "browser":
            webjoin.state(link=c.link)  # also clears web-client tips (FR-021)
        else:
            mac.dismiss_zoom_popups()
        if obs.audio_peak(10) < 0.001:
            c.silent_checks += 1
            if c.silent_checks * timing(c)["health_every"] >= timedelta(minutes=10):
                ask_reason = "ما فيه صوت من ١٠ دقائق"
        else:
            c.silent_checks = 0
        if c.joined_via == "zoom":
            host = mac.host_name()
            first = c.steps.setdefault("host", host) if host else c.steps.get("host")
            if host and first and host != first:
                ask_reason = f"المضيف ({first}) طلع من الاجتماع"
                c.steps["host"] = host
    except Exception as e:
        problems.append("ما قدرت أفحص الماك (انقطع؟)")
        log.error("health failed: %s", e)
    if problems:
        notify(f"⚠️ «{c.name}»: " + "، ".join(problems), snap())
    if ask_reason and (c.next_ask_at is None or c.next_ask_at > now()):
        do_ask(c, ask_reason)


def do_ask(c: Course, reason: str = "") -> None:
    c.next_ask_at = now() + timing(c)["ask_every"]
    mins = int((now() - c.start).total_seconds() // 60)
    if not reason:
        reason = "عدّت وقت نهايتها" if c.end and now() > c.end else f"صار لها {mins} دقيقة"
    notify(f"⏱️ أوقف ولا أكمّل؟\n📚 «{c.name}»\n🕐 {reason}", snap(c),
           [("أوقف", f"stop:{c.id}"), ("كمّل", f"continue:{c.id}")])


# --- meeting watch (FR-007, FR-015, FR-019) ---

def watch(c: Course) -> None:
    t = now()
    if c.joined_via == "browser":
        state = webjoin.state(link=c.link)
        if state == "waiting" and not c.admitted:
            state = "lobby"  # the browser's waiting room / lobby (feature 004)
        if state in ("waiting", "unknown", "gone"):
            state = "lost"
    else:
        state = mac.zoom_state() if mac.reachable() else "offline"

    if state == "in":
        c.steps.pop("probe_at", None)
        if c.steps.pop("early_end_since", None):
            notify(f"▶️ اجتماع «{c.name}» انفتح من جديد، ورجعت أسجّل.")
        hint = "zoom" if c.joined_via == "zoom" else "chrome"
        if not c.admitted:
            c.admitted = True
            with obs.connect() as o:
                obs.select_meeting_window(o, hint)
            if c.joined_via == "zoom":
                mac.set_speaker_view()
                if mac.ensure_muted() == "fixed":
                    notify(f"🔇 «{c.name}»: المايك كان مفتوح في Zoom، كتمته.")
        if c.lost_since:
            c.lost_since = None
        with obs.connect() as o:
            if obs.ensure_window_capture(o, hint):
                log.info("video re-pointed at the meeting window")
        if c.joined_via == "zoom":
            mac.dismiss_zoom_popups()
        return

    if state == "offline":
        if not c.steps.get("offline_alerted"):
            c.steps["offline_alerted"] = True
            notify(f"⚠️ «{c.name}»: الماك انقطع. OBS يكمّل يسجّل عليه، وبحفظ الملف لما يرجع.")
        return
    c.steps.pop("offline_alerted", None)

    if not c.admitted:  # waiting room / not admitted yet (FR-019)
        if t < c.start + cfg.ADMIT_UNTIL_AFTER_START:
            if t >= c.start and not c.steps.get("admit_alerted"):
                c.steps["admit_alerted"] = True
                notify(f"⚠️ «{c.name}» بدأت وما دخلت الاجتماع للحين (غرفة انتظار؟). بظل أحاول.", snap())
            if c.joined_via == "browser":  # Webex (feature 004): lobby waits, else join again
                last = c.steps.get("admit_retry_at")
                if state != "lobby" and (not last or t - datetime.fromisoformat(last) >= timedelta(minutes=1)):
                    c.steps["admit_retry_at"] = t.isoformat()
                    status = webjoin.join(c.link, zoom_name(), timeout=60)
                    if status not in ("joined", "waiting"):
                        join_problem(c, status)
                return
            prompt = mac.prejoin_prompt()
            if prompt == "passcode" and not c.steps.get("passcode_alerted"):
                c.steps["passcode_alerted"] = True
                notify(f"🔑 «{c.name}»: Zoom يطلب رمز الاجتماع. أرسل الرابط كامل بالرمز أو الرمز نفسه.")
            mac.dismiss_zoom_popups()
            if mac.has_meeting_window():
                # Preview / waiting room: press through the preview, never reopen the link.
                if clicked := mac.pass_preview():
                    log.info("passed Zoom preview: %s", clicked)
                return
            last = c.steps.get("admit_retry_at")
            if not last or t - datetime.fromisoformat(last) >= timedelta(minutes=2):
                c.steps["admit_retry_at"] = t.isoformat()
                mac.open_meeting(c.link)
            return
        if c.status == "opening":  # recording never started: nothing to save
            notify(f"❌ «{c.name}»: ما انقبلت في الاجتماع.", snap())
            mark(c, "record", False, "not admitted")  # don't start recording an empty meeting
            mac.focus(False)
            restore_sleep(c)
            transition(c, "failed")
            return
        return stop_and_save(c, f"❌ «{c.name}»: ما انقبلت في الاجتماع. وقفت التسجيل.", partial=True)

    if c.status == "opening":
        return  # before recording only admission matters (FR-019)

    if state == "ended":
        return end_or_wait(c, t)

    if c.lost_since is None:
        c.lost_since = t
    elif t - c.lost_since > cfg.REJOIN_GIVE_UP:
        return stop_and_save(c, f"⚠️ «{c.name}»: طلعت من الاجتماع وما قدرت أرجع ٥ دقائق. "
                                f"وقفت التسجيل وحفظته.", partial=True)

    if state == "gone":
        # Window closed with no message: ended or removed look the same. Rejoin in the app and
        # let Zoom's answer decide (in → it was a drop; "Unable to join" → removed; ended).
        probe = c.steps.get("probe_at")
        if not probe:
            c.steps["probe_at"] = t.isoformat()
            mac.open_meeting(c.link)
            return
        if t - datetime.fromisoformat(probe) > timedelta(minutes=2):
            return end_or_wait(c, t)
        return
    if state == "unknown" and mac.has_meeting_window():
        mac.pass_preview()  # the probe reopened the meeting: press through its preview
        return

    if state == "removed":
        if c.joined_via == "zoom":
            mac.dismiss_zoom_popups()
            status = webjoin.join(c.link, cfg.env("ZOOM_NAME", "متدرب"))
            if status == "joined":
                c.joined_via, c.lost_since = "browser", None
                c.steps.pop("probe_at", None)
                with obs.connect() as o:
                    obs.switch_to_browser(o)
                notify(f"↩️ انطردت من «{c.name}»\nدخلت من جديد من المتصفح، والتسجيل مستمر.")
            elif not c.steps.get("webjoin_alerted"):
                c.steps["webjoin_alerted"] = True
                notify(f"⚠️ انطردت من «{c.name}» وما قدرت أدخل من المتصفح ({status}).", snap(),
                       [("أوقف", f"stop:{c.id}"), ("ادخل من جديد", f"rejoin:{c.id}")])
        elif service(c.link) == "webex" and not c.steps.get("webex_rejoined"):
            c.steps["webex_rejoined"] = True  # one rejoin, then the alert below (feature 004)
            if webjoin.join(c.link, zoom_name(), timeout=60) == "joined":
                c.lost_since = None
                notify(f"↩️ انطردت من «{c.name}» ورجعت دخلت. التسجيل مستمر.")
            else:
                notify(f"⚠️ انطردت من «{c.name}» وما قدرت أرجع.", snap(),
                       [("أوقف", f"stop:{c.id}"), ("ادخل من جديد", f"rejoin:{c.id}")])
        elif not c.steps.get("removed_again_alerted"):
            c.steps["removed_again_alerted"] = True
            notify(f"⚠️ «{c.name}»: انطردت مرة ثانية. ما راح أدخل لحالي.", snap())
    elif state == "dropped":
        last = c.steps.get("reopen_at")
        if not last or t - datetime.fromisoformat(last) >= timedelta(minutes=1):
            c.steps["reopen_at"] = t.isoformat()
            reopen(c)
            if not c.steps.get("dropped_alerted"):
                c.steps["dropped_alerted"] = True
                notify(f"⚠️ «{c.name}»: انقطع الاتصال بالاجتماع. أحاول أرجع من Zoom.")
    elif state in ("unknown", "lost"):
        last = c.steps.get("unknown_alerted_at")
        if not last or t - datetime.fromisoformat(last) >= timedelta(minutes=10):
            c.steps["unknown_alerted_at"] = t.isoformat()
            notify(f"❓ «{c.name}»: طلعت من الاجتماع وما عرفت السبب.", snap(),
                   [("أوقف", f"stop:{c.id}"), ("ادخل من جديد", f"rejoin:{c.id}")])


def end_or_wait(c: Course, t: datetime) -> None:
    """The meeting ended. Before its announced end (e.g. a 40-minute free-plan cut), keep
    reopening the same link for 10 minutes in case the host restarts it (FR-027)."""
    early = c.end is not None and t < c.end - timedelta(minutes=5)
    since = c.steps.get("early_end_since")
    if early and (since is None or t - datetime.fromisoformat(since) < timedelta(minutes=10)):
        if since is None:
            c.steps["early_end_since"] = t.isoformat()
            notify(f"⏸️ اجتماع «{c.name}» انقفل قبل وقته. بحاول أرجع له ١٠ دقائق لو انفتح من جديد.")
        last = c.steps.get("reopen_at")
        if not last or t - datetime.fromisoformat(last) >= timedelta(minutes=1):
            c.steps["reopen_at"] = t.isoformat()
            c.steps.pop("probe_at", None)
            if c.recorder == "server":
                webjoin.join(c.link, zoom_name(), timeout=30, target="helper")
            else:
                reopen(c)
        return
    stop_and_save(c, f"🏁 اجتماع «{c.name}» انتهى. وقفت التسجيل.")


# --- stop, transfer, verify (FR-009) ---

# Saves a course mid-step; main() points it at the store. A save takes minutes (pull, join), and
# a restart during it must resume the save, not the recording.
persist = lambda c: None  # noqa: E731
# Every course in the store; main() points it at the store (takeover checks the Mac is free).
courses = lambda: []  # noqa: E731


def stop_and_save(c: Course, message: str, partial: bool = False) -> None:
    transition(c, "stopping")
    c.recording = {"partial": partial, "stop_pending": True}
    persist(c)
    notify(message)
    complete_stop(c)


def complete_stop(c: Course) -> None:
    """Stop OBS and collect every segment of this course. If the Mac is unreachable, stay in
    `stopping` and retry when it answers (Edge Cases; T041)."""
    if c.recorder == "server":
        return srv_complete_stop(c)
    try:
        with obs.connect() as o:
            if obs.is_recording(o):
                obs.stop(o)
    except Exception as e:
        if not mac.reachable():
            if not c.recording.get("offline_alerted"):
                c.recording["offline_alerted"] = True
                notify(f"⚠️ «{c.name}»: الماك مو متصل. بوقف التسجيل وأحفظه أول ما يرجع.")
            return
        log.error("stop failed: %s", e)
        notify(f"❌ «{c.name}»: ما قدرت أوقف OBS. وقّفه يدوياً، والملف في Movies/CourseRecorder.")
        restore_sleep(c)
        transition(c, "failed")
        return
    if c.joined_via == "browser":
        webjoin.leave_and_close(link=c.link)
    else:
        mac.leave_meeting()
        webjoin.leave_and_close()  # a private Chrome may remain from an earlier rejoin
    mac.focus(False)
    restore_sleep(c)
    restore_volume(c)
    started = datetime.fromisoformat(c.steps.get("record_started_at", c.start.isoformat()))
    segments = mac.recent_recordings(cfg.mac_record_dir(), started.timestamp() - 120)
    if not segments:
        notify(f"❌ «{c.name}»: ما لقيت ملف التسجيل على الماك.")
        transition(c, "failed")
        return
    base = f"{safe_name(c.name)}_{c.start:%Y-%m-%d}" + ("_تجربة" if c.dry_run else "")
    taken = mac.list_dir(cfg.mac_record_dir())
    named = []
    for i, src in enumerate(segments, 1):
        stem = base if len(segments) == 1 else f"{base}_جزء{i}"
        if src.rsplit("/", 1)[1].startswith(base):  # named already by a save cut short
            named.append(src)
            continue
        ext = "." + src.rsplit(".", 1)[1]
        dst = f"{cfg.mac_record_dir()}/{unique_name(stem, ext, taken)}"
        taken.add(dst.rsplit("/", 1)[1])
        try:
            mac.rename(src, dst)
        except MacError:
            dst = src
        named.append(dst)
    c.recording.update({"stop_pending": False, "segments": named, "base": base,
                        "stopped_at": now().isoformat(), "pull_attempts": 0,
                        "first_pull_at": now().isoformat()})
    try_pull(c)


def restore_sleep(c: Course) -> None:
    """Put «وضع السكون» back the way the user had it (FR-017)."""
    if not c.steps.pop("sleep_toggled", None):
        return
    try:
        if not mac.set_sleep_disabled(False):
            raise MacError("still on")
    except MacError:
        notify(f"⚠️ «{c.name}»: ما قدرت أرجّع «وضع السكون» زي ما كان. اضغطه يدوياً.")


def _duration(path) -> float:
    """Seconds in a media file; 0 when it cannot be read (a piece cut off mid-write)."""
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                            "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        return float(probe.stdout.strip())
    except ValueError:
        return 0.0


def _mac_parts_needed(c: Course, server_pieces: list) -> tuple[list, dict]:
    """The Mac parts to pull and the seconds to cut from the start of the first one (FR-004f).
    HelpServer's pieces cover its recording start up to the sum of their durations; a Mac part
    that repeats that is trimmed, or dropped when the coverage already reaches the stop."""
    segments = list(c.recording["segments"])
    started = c.steps.get("record_started_at")
    if not started or not server_pieces or not segments:
        return segments, {}
    covered_to = datetime.fromisoformat(started) + timedelta(seconds=sum(_duration(p) for p in server_pieces))
    if covered_to >= datetime.fromisoformat(c.recording["stopped_at"]) - cfg.COVER_SLACK:
        return [], {}
    began = (c.steps.get("record") or {}).get("done_at")
    overlap = (covered_to - datetime.fromisoformat(began)).total_seconds() if began else 0
    return segments, ({len(server_pieces): overlap} if overlap > 1 else {})


def try_pull(c: Course) -> None:
    """Pull all segments, join them into one MP4, verify (FR-009, FR-010)."""
    r = c.recording
    r["pull_attempts"] += 1
    parts_dir = cfg.RECORDINGS_DIR / ".parts" / c.id
    server_runs = c.steps.get("server_parts", [])
    trims: dict = {}
    # HelpServer's pieces come first (FR-004a); those copied during the course are already here
    before = [parts_dir / f"server-{n}" for n in c.steps.get("server_copied", [])]
    try:
        if c.recorder == "mac" and server_runs:
            if helper.available():
                try:
                    helper.stop(c.id)  # a silent HelpServer may still be recording (FR-004e)
                except Exception as e:
                    log.warning("helper stop before collecting: %s", type(e).__name__)
                before += [helper.pull(seg, parts_dir / f"server-{_name(seg)}")
                           for seg in _uncopied(c, helper.parts(c.id))]
            elif now() - datetime.fromisoformat(r["first_pull_at"]) < PULL_GIVE_UP:
                raise helper.HelperError("HelpServer offline; its part is still there")
            else:
                r["partial"] = True  # its part never came back
        if c.recorder == "server":
            parts = before + [helper.pull(seg, parts_dir / f"server-{_name(seg)}") for seg in r["segments"]]
        else:
            segments, trims = _mac_parts_needed(c, before)
            if r["segments"] and not segments:
                r["mac_dropped"] = True  # HelpServer's pieces already cover the whole course
            parts = before + [mac.pull(seg, parts_dir / _name(seg)) for seg in segments]
    except Exception as e:
        log.error("pull failed: %s", e)
        if now() - datetime.fromisoformat(r["first_pull_at"]) > PULL_GIVE_UP:
            where = "HelpServer" if c.recorder == "server" else "الماك"
            notify(f"❌ «{c.name}»: ما قدرت أنقل الملف للسيرفر ساعة كاملة. النسخة محفوظة على {where}.")
            transition(c, "failed")
        else:
            r["next_pull_at"] = (now() + PULL_RETRY).isoformat()
            if r["pull_attempts"] == 1:
                notify(f"⚠️ «{c.name}»: نقل الملف للسيرفر فشل. بعيد كل ٥ دقائق.")
        return
    taken = {p.name for p in cfg.RECORDINGS_DIR.iterdir()} if cfg.RECORDINGS_DIR.exists() else set()
    mp4 = cfg.RECORDINGS_DIR / unique_name(r["base"], ".mp4", taken)
    join(parts, mp4, reencode=bool(before) and c.recorder == "mac", **({"trims": trims} if trims else {}))
    report = verify(mp4, c)
    r.update(report)
    r["server_path"] = str(mp4)
    if report["verified"]:
        for p in parts:
            p.unlink()
        parts_dir.rmdir()
    transition(c, "saved")
    if c.recorder == "server" or server_runs:
        # its disk is old: recordings never stay there (FR-011b); each step on its own, so a
        # failed delete never leaves Chromium and Xvfb running
        for step in (lambda: helper.delete(c.id), helper.cleanup):
            try:
                step()
            except Exception as e:
                log.warning("helper clean-up: %s: %s", type(e).__name__, e)
    if c.recorder == "mac":
        quit_apps_unless_busy(c)
    archive(c)
    mins = int(report.get("duration_s", 0) // 60)
    note = " (ناقص)" if r.get("partial") else ""
    runs = len(server_runs) + (len(r["segments"]) if c.recorder == "mac" and not r.get("mac_dropped") else 0)
    if runs > 1:  # recording runs and takeovers, not the 10-minute pieces (feature 005)
        note += f" — كان على {runs} أجزاء وجمعتها"
    if report["verified"]:
        notify(f"💾 انحفظ التسجيل\n📚 «{c.name}»\n⏱️ {mins} دقيقة{note}")
    else:
        notify(f"⚠️ انحفظ التسجيل بس فيه مشكلة\n📚 «{c.name}»\n⏱️ {mins} دقيقة{note}\n❗ {'، '.join(report['problems'])}")
    if not c.dry_run:
        ask_destination(c)


def ask_destination(c: Course) -> None:
    """«وين أحفظه؟» with one button per destination; nothing is copied before a press (FR-031)."""
    keys = list(cfg.DESTINATIONS)
    rows = [[(cfg.DESTINATIONS[k][0], f"dest-{k}:{c.id}") for k in keys[i:i + 2]]
            for i in range(0, len(keys), 2)]
    c.recording["dest_msg"] = notify(f"📁 وين أحفظه؟\n📚 «{c.name}»\n\nنسخة تبقى في مجلد التسجيلات دايم.",
                                     buttons=rows)
    c.recording["dest_asked_at"] = now().isoformat()


def copy_to_destination(c: Course, key: str) -> str:
    """Copy the saved recording into the chosen folder; returns the reply for the user."""
    label, folder = cfg.DESTINATIONS[key]
    src = Path(c.recording["server_path"])
    if not src.exists() or not folder.is_dir():
        log.error("destination copy: missing %s", "file" if not src.exists() else "folder")
        notify(f"❌ «{c.name}»: ما قدرت أحطه في «{label}» — {'الملف' if not src.exists() else 'المجلد'} مو موجود.")
        return "ما قدرت."
    # The recording and its presentation PDFs; a file already there with the same name and size is
    # left alone, so a second press never makes a duplicate (FR-031).
    for f in [src, *sorted(src.parent.glob(f"{glob.escape(src.stem)}_العرض*.pdf"))]:
        dest = folder / f.name
        if not (dest.exists() and dest.stat().st_size == f.stat().st_size):
            dest = folder / unique_name(f.stem, f.suffix, {p.name for p in folder.iterdir()})
            shutil.copy2(f, dest)
        if f == src:
            c.recording["dest"] = str(dest)
    notify(f"✅ حطيت «{c.name}» في «{label}».\nونسخته باقية في مجلد التسجيلات.")
    return f"تمام، في {label}."


def quit_apps_unless_busy(c: Course) -> None:
    """Close OBS and Zoom after the course (FR-030), unless another course is about to start."""
    soon = [o for o in Store(cfg.DATA_FILE).all() if o.id != c.id
            and o.status in ("scheduled", "checking", "ready", "opening", "recording")
            and o.start - now() < timedelta(minutes=30)]
    if soon:
        return
    try:
        mac.quit_recording_apps()
    except Exception as e:
        log.warning("quit apps: %s", e)


def _format(p) -> dict:
    """Video size and frame rate, audio rate and channels: what the concat demuxer needs equal."""
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels",
                            "-of", "json", str(p)], capture_output=True, text=True)
    return {s.get("codec_type"): s for s in json.loads(probe.stdout or "{}").get("streams", [])}


def join(parts: list, out, reencode: bool = False, trims: dict | None = None) -> None:
    """One part: lossless remux. Several: ffmpeg concat demuxer, also lossless. After a takeover
    the parts come from two recorders, so only the parts unlike the first are re-encoded to its
    format before the lossless join. `trims` maps a part's index to the seconds cut
    from its start (FR-004f); a trimmed part is always re-encoded, so the cut is exact."""
    temps, trims = [], trims or {}
    if reencode and len(parts) > 1:
        ref = _format(parts[0])
        v, a = ref.get("video", {}), ref.get("audio", {})
        w, h, fps = v.get("width", 1920), v.get("height", 1080), v.get("r_frame_rate", "15")
        fitted = [parts[0]]
        for i, p in enumerate(parts[1:], 1):
            if _format(p) == ref and i not in trims:
                fitted.append(p)
                continue
            q = out.with_name(f"{out.stem}.fit{i}.mkv")
            cut = ["-ss", f"{trims[i]:.3f}"] if i in trims else []
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *cut, "-i", str(p), "-vf",
                            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps}",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-b:a", "128k", "-ar", str(a.get("sample_rate", 48000)),
                            "-ac", str(a.get("channels", 2)), str(q)], check=False)
            temps.append(q)
            fitted.append(q)
        parts = fitted
    if len(parts) == 1:
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(parts[0]), "-c", "copy", str(out)]
    else:
        listing = out.with_suffix(".txt")
        listing.write_text("".join(f"file '{str(p).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'\n"
                                   for p in parts))
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
               "-i", str(listing), "-c", "copy", str(out)]
    subprocess.run(cmd, check=False)
    out.with_suffix(".txt").unlink(missing_ok=True)
    for q in temps:
        q.unlink(missing_ok=True)


def verify(path, c: Course) -> dict:
    """Video + audio streams, duration within 2 min of the recorded span, audible sound."""
    problems = []
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "stream=codec_type:format=duration", "-of", "json", str(path)],
                           capture_output=True, text=True)
    info = json.loads(probe.stdout or "{}")
    kinds = {s.get("codec_type") for s in info.get("streams", [])}
    duration = float(info.get("format", {}).get("duration", 0) or 0)
    if "video" not in kinds:
        problems.append("ما فيه فيديو")
    if "audio" not in kinds:
        problems.append("ما فيه صوت")
    started = c.steps.get("record_started_at")
    if started:
        span = (datetime.fromisoformat(c.recording["stopped_at"])
                - datetime.fromisoformat(started)).total_seconds()
        if abs(span - duration) > 120:
            problems.append(f"المدة {int(duration // 60)} دقيقة بدل {int(span // 60)}")
    vol = subprocess.run(["ffmpeg", "-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    peak = next((float(line.split("max_volume:")[1].split()[0]) for line in vol.splitlines()
                 if "max_volume:" in line), -91.0)
    if peak <= -50:
        problems.append("الصوت صامت")
    return {"verified": not problems, "problems": problems, "duration_s": duration,
            "max_volume_db": peak}


# --- HelpServer recorder (feature 003): primary, with the Mac as the fallback ---

SRV_REASON = {
    "offline": "HelpServer ما يرد", "busy": "HelpServer يسجّل دورة ثانية",
    "disk": "مساحة HelpServer ما تكفي", "memory": "ذاكرة HelpServer ما تكفي",
    "display": "شاشة HelpServer الوهمية ماخذها برنامج ثاني",
    "signin": "الاجتماع يطلب تسجيل دخول بحساب", "captcha": "الاجتماع طلب تحقق إني مو روبوت",
    "blocked": "الاجتماع رفض دخول HelpServer", "error": "صفحة الاجتماع فيها خطأ",
    "gone": "متصفح HelpServer ما اشتغل", "removed": "انطرد HelpServer من الاجتماع وما قدر يرجع",
    "youtube_lost": "بث اليوتيوب وقف أو ما اشتغل",
    "dropped": "HelpServer انقطع ٣ دقائق", "not_in_meeting": "HelpServer ما دخل الاجتماع بعد ٥ دقائق من البداية",
    "failed": "HelpServer ما قدر يبدأ",
}


def zoom_name() -> str:
    return cfg.env("ZOOM_NAME", "متدرب")


def webex_note(link: str) -> str:
    """FR-009 (feature 004): until the Webex dry run passes, say so when a Webex course arrives."""
    if service(link) == "webex" and not cfg.WEBEX_TESTED:
        return "\n⚠️ Webex للحين ما تجرّب على اجتماع حقيقي. لو الدورة مهمة سجّلها بنفسك احتياط."
    return ""


def app_name(c: Course) -> str:
    return "Webex" if service(c.link) == "webex" else "Zoom"


def reopen(c: Course) -> None:
    """Open the meeting again on the Mac: the Zoom app, or the private Chrome for a browser join."""
    if c.joined_via == "browser":
        webjoin.join(c.link, zoom_name(), timeout=30)
    else:
        mac.open_meeting(c.link)


def join_problem(c: Course, status: str) -> None:
    """Alert once for a join page that needs the user (feature 004 CHK001, CHK003)."""
    texts = {
        "password": f"🔑 «{c.name}»: {app_name(c)} يطلب كلمة سر الاجتماع. أرسل الرابط كامل بكلمة السر.",
        "noemail": f"⚠️ «{c.name}»: Webex يطلب إيميل، والإيميل مو مضبوط في الإعدادات (WEBEX_EMAIL).",
        "signin": f"⚠️ «{c.name}»: الاجتماع يطلب تسجيل دخول بحساب. ما أسجّل دخول.",
        "captcha": f"⚠️ «{c.name}»: الاجتماع طلب تحقق إني مو روبوت.",
        "blocked": f"⚠️ «{c.name}»: الاجتماع رفض دخولي.",
    }
    if status in texts and not c.steps.get(f"join_{status}_alerted"):
        c.steps[f"join_{status}_alerted"] = True
        notify(texts[status], snap(c))


def course_over(c: Course) -> bool:
    return now() >= (c.end or c.start + timedelta(hours=3))


def mac_busy(c: Course) -> Course | None:
    """Another course the Mac is opening, recording or saving (FR-004d)."""
    return next((o for o in courses() if o.id != c.id and o.recorder == "mac"
                 and o.status in ACTIVE), None)


def stay_on_server(c: Course, reason: str, other: Course) -> None:
    """The Mac is busy with another course: keep this one on HelpServer, retry it every 2
    minutes, and tell the user once (FR-004d). The Mac takes it when it is free."""
    if not c.steps.get("mac_busy_alerted"):
        c.steps["mac_busy_alerted"] = True
        notify(f"⚠️ «{c.name}»: {SRV_REASON.get(reason, reason)}، والماك مشغول بـ«{other.name}».\n"
               "👈 ما أوقف الدورة الثانية. بظل أحاول على HelpServer كل دقيقتين.")
    if srv_waiting(c):
        return
    c.steps["srv_retry_at"] = (now() + cfg.CHECK_RETRY).isoformat()
    if c.status in ("opening", "recording") and reason in ("removed", "not_in_meeting") \
            and helper.available():
        webjoin.join(c.link, zoom_name(), timeout=30, target="helper")


def to_mac(c: Course, reason: str) -> None:
    """Hand the course to the Mac (FR-004, FR-004a, FR-004c); it never comes back (FR-003).
    The Mac's own steps then catch up at once (spec 001 FR-016)."""
    other = mac_busy(c)
    if other:
        return stay_on_server(c, reason, other)
    log.warning("takeover %s: %s (%s)", c.id, reason, c.status)
    mid = c.status == "recording"
    photo = snap(c) if reason not in ("offline", "dropped") else None
    try:
        if reason not in ("offline", "dropped"):
            if mid:
                helper.stop(c.id)  # its part is kept and joined at the end
            webjoin.leave_and_close("helper", c.link)
    except Exception as e:
        log.warning("helper stop on takeover: %s", type(e).__name__)
    # record_started_at stays: the final file spans both recorders (verify, FR-004a)
    drop_copy(c)
    keep = {k: c.steps[k] for k in ("server_parts", "server_copied", "record_started_at") if k in c.steps}
    keep["takeover"] = {"at": now().isoformat(), "reason": reason}
    c.recorder, c.steps, c.status = "mac", keep, "scheduled"
    c.admitted, c.lost_since, c.server_silent_since = False, None, None
    c.next_health_at = c.next_ask_at = None
    part = "ويكمّل التسجيل، وبجمع الجزئين بالنهاية" if mid else "ويسجّلها"
    notify(f"🔁 الماك استلم «{c.name}»\n📅 {when(c.start)}\n❗ {SRV_REASON.get(reason, reason)}\n"
           f"👈 الماك يدخل الاجتماع الحين {part}. خلّه صاحي وعلى الشاحن.", photo)


def srv_unready(c: Course, why: str) -> bool:
    """HelpServer is not ready: move to the Mac if it is, else alert once and retry both every
    2 minutes until the course end (FR-004, FR-004b). True when the course moved."""
    if not readiness_problems():
        to_mac(c, why)
        return True
    if not c.steps.get("both_alerted"):
        c.steps["both_alerted"] = True
        notify(f"⚠️ لا HelpServer ولا الماك جاهزين\n📚 «{c.name}» — {when(c.start)}\n"
               f"❗ {SRV_REASON.get(why, why)}، والماك ما يرد\n👈 صحّ الماك. بظل أجرّب الاثنين كل دقيقتين.")
    c.steps["srv_retry_at"] = (now() + cfg.CHECK_RETRY).isoformat()
    return False


def srv_waiting(c: Course) -> bool:
    retry = c.steps.get("srv_retry_at")
    return bool(retry) and now() < datetime.fromisoformat(retry)


def srv_check(c: Course) -> None:
    if srv_waiting(c):
        return
    if c.status in ("scheduled", "ready", "failed"):
        transition(c, "checking")
    ok, why = helper.ready()
    if ok:
        if c.steps.pop("both_alerted", None):
            notify(f"✅ HelpServer صار جاهز. «{c.name}» ماشية.")
        transition(c, "ready")
        mark(c, "check", True)
        return
    if course_over(c):
        mark(c, "check", False, why)
        transition(c, "failed")
        return
    srv_unready(c, why)


def srv_open(c: Course) -> None:
    if srv_waiting(c) or "check" not in c.steps:
        return  # the check must pass (or the course moved to the Mac) first
    status = "failed"
    for attempt in range(2):  # a slow browser start or a short network drop
        try:
            if attempt == 0:
                if helper.start():  # a sign-in browser was open: courses come first (feature 008)
                    notify("ℹ️ قفلت متصفح الدخول عشان الدورة. دخولك محفوظ.")
            status = webjoin.join(c.link, zoom_name(), timeout=90, target="helper")
            break
        except Exception as e:
            log.error("helper open failed: %s", type(e).__name__)
            time.sleep(cfg.HELPER_OPEN_RETRY)
    if status in ("signin", "captcha", "blocked", "gone", "failed", "error"):
        return to_mac(c, status)
    if status in ("password", "noemail"):
        join_problem(c, status)  # the Mac would hit the same page; the watch keeps trying
    if c.status != "opening":
        transition(c, "opening")
    c.admitted = status == "joined"
    mark(c, "open", True)


def srv_record(c: Course) -> None:
    if "open" not in c.steps or srv_waiting(c):
        return
    try:
        part = helper.record(c.id)
        time.sleep(3)
        ok = helper.recording(c.id)
    except Exception as e:
        log.error("helper record failed: %s", type(e).__name__)
        ok = False
    if not ok:
        return to_mac(c, "failed")
    c.steps.setdefault("server_parts", []).append(part)
    transition(c, "recording")
    mark(c, "record", True)
    c.steps["record_started_at"] = now().isoformat()
    c.next_health_at = now() + timing(c)["health_every"]
    notify(f"🔴 بدأ التسجيل على HelpServer\n📚 «{c.name}»\n📅 {when(c.start)}\n🎥 صفحة الاجتماع + صوت الاجتماع")


def _name(path: str) -> str:
    return path.rsplit("/", 1)[1]


def _uncopied(c: Course, paths: list[str]) -> list[str]:
    copied = set(c.steps.get("server_copied", []))
    return [p for p in paths if _name(p) not in copied]


# Course id → (copy process, piece on HelpServer, local file). Courses are re-read every tick,
# so a copy that spans ticks lives here; a daemon restart just starts it again.
_copies: dict = {}


def drop_copy(c: Course) -> None:
    job = _copies.pop(c.id, None)
    if job:
        job[0].kill()
        job[2].with_suffix(job[2].suffix + ".part").unlink(missing_ok=True)


def _recording(c: Course) -> bool:
    """No answer from HelpServer counts as still recording; the next watch asks again."""
    try:
        return helper.recording(c.id)
    except (helper.HelperError, subprocess.TimeoutExpired):
        return True


def srv_copy(c: Course) -> None:
    """Move closed 10-minute pieces off HelpServer's old disk during the course, one background
    copy at a time; a piece is deleted there only after its copy is complete (feature 005)."""
    copied = c.steps.setdefault("server_copied", [])
    try:
        job = _copies.get(c.id)
        if job:
            if helper.finish_pull(*job) is None:
                return
            del _copies[c.id]
            copied.append(_name(job[1]))
            persist(c)  # remembered before the delete, so a restart never loses or repeats it
            helper.remove(job[1])
        waiting = helper.closed(c.id)
        for path in waiting:
            if _name(path) in copied:
                helper.remove(path)  # copied earlier; that delete failed
        todo = _uncopied(c, waiting)
        if not todo:
            c.steps.pop("pieces_waiting_since", None)
            return
        local = cfg.RECORDINGS_DIR / ".parts" / c.id / f"server-{_name(todo[0])}"
        _copies[c.id] = (helper.start_pull(todo[0], local), todo[0], local)
    except Exception as e:
        _copies.pop(c.id, None)
        log.error("piece copy failed: %s", type(e).__name__)
    since = c.steps.setdefault("pieces_waiting_since", now().isoformat())
    if now() - datetime.fromisoformat(since) >= cfg.PIECE_COPY_ALERT and not c.steps.get("piece_alerted"):
        c.steps["piece_alerted"] = True
        notify(f"⚠️ «{c.name}»: أجزاء التسجيل ما انتقلت من HelpServer للسيرفر من ٣٠ دقيقة. "
               "التسجيل مستمر، وأكمّل المحاولة.")


def lose_zoom(c: Course, why: str) -> None:
    """HelpServer cannot stay in the Zoom meeting. After it was inside, and when the course has a
    YouTube stream, it moves to the stream and the same recording goes on; otherwise, or when the
    stream does not play, the Mac takes over (FR-015, FR-004c)."""
    if c.youtube and c.admitted and c.status == "recording" and not c.via_youtube:
        try:
            webjoin.leave("helper", c.link)  # the Zoom page goes away with the navigation anyway
        except Exception as e:
            log.warning("leave zoom before youtube: %s", type(e).__name__)
        try:
            playing = webjoin.watch_youtube(c.youtube)
        except Exception as e:
            log.warning("youtube switch: %s", type(e).__name__)
            playing = False
        if playing:
            c.via_youtube, c.lost_since = True, None
            notify(f"🔁 انقطع الزوم عن «{c.name}»\n📅 {when(c.start)}\n"
                   "👈 حوّلت HelpServer لبث اليوتيوب. التسجيل مستمر بدون قطع.")
            return
        log.warning("youtube for %s did not play; the Mac takes over", c.id)
    to_mac(c, why)


def srv_watch_youtube(c: Course, t: datetime) -> None:
    """HelpServer is on the YouTube stream (FR-015): keep the recording going while it plays; a
    stream that ended ends the course, one that stays dead for 5 minutes hands it to the Mac."""
    state = webjoin.youtube_state()
    if state != "in":
        log.info("helper %s: youtube %s (%s)", c.id, state, c.status)
    if state == "in":
        c.lost_since = None
        if not _recording(c):
            c.steps.setdefault("server_parts", []).append(helper.record(c.id))  # FR-011c
        return
    if state == "ended":
        return stop_and_save(c, f"🏁 بث اليوتيوب لـ«{c.name}» انتهى. وقفت التسجيل.")
    c.lost_since = c.lost_since or t
    if t - c.lost_since > cfg.REJOIN_GIVE_UP:
        return to_mac(c, "youtube_lost")


def srv_watch(c: Course) -> None:
    """Every 30 s: HelpServer answers, ffmpeg runs, and the meeting state (FR-004a, FR-007)."""
    t = now()
    if not helper.available():
        c.server_silent_since = c.server_silent_since or t
        n = c.steps["silent_watches"] = c.steps.get("silent_watches", 0) + 1
        log.warning("helper %s: no answer #%d (%d s)", c.id, n, (t - c.server_silent_since).total_seconds())
        if t - c.server_silent_since >= cfg.TAKEOVER_SILENCE:
            return to_mac(c, "dropped")
        return
    c.server_silent_since = None
    c.steps.pop("silent_watches", None)
    if c.status == "recording":
        srv_copy(c)
    if c.via_youtube:
        return srv_watch_youtube(c, t)
    state = webjoin.state("helper", c.link)
    if state != "in":  # why HelpServer left a meeting was unknown
        log.info("helper %s: %s (%s)", c.id, state, c.status)
    if state == "in":
        c.admitted, c.lost_since = True, None
        c.steps.pop("early_end_since", None)
        if c.status == "recording" and not _recording(c):
            c.steps.setdefault("server_parts", []).append(helper.record(c.id))  # FR-011c
        return
    if not c.admitted:
        if t >= c.start + timedelta(minutes=5) and state != "waiting":
            return to_mac(c, "not_in_meeting")
        if t >= c.start + cfg.ADMIT_UNTIL_AFTER_START:
            return to_mac(c, "not_in_meeting")
        if state in ("gone", "unknown"):
            webjoin.join(c.link, zoom_name(), timeout=30, target="helper")
        return
    if c.status == "opening":
        return
    if state == "ended" or c.steps.get("early_end_since"):  # reopening reads "unknown"
        return end_or_wait(c, t)
    if state == "removed":
        if c.steps.get("srv_rejoined"):
            return lose_zoom(c, "removed")
        c.steps["srv_rejoined"] = True
        if webjoin.join(c.link, zoom_name(), timeout=60, target="helper") != "joined":
            return lose_zoom(c, "removed")
        notify(f"↩️ انطرد HelpServer من «{c.name}» ورجع دخل. التسجيل مستمر.")
        return
    c.lost_since = c.lost_since or t
    if t - c.lost_since > cfg.REJOIN_GIVE_UP:
        return lose_zoom(c, "removed")
    webjoin.join(c.link, zoom_name(), timeout=30, target="helper")


def srv_complete_stop(c: Course) -> None:
    """Stop ffmpeg, leave the meeting, collect the parts; wait if HelpServer is offline."""
    if not helper.available():
        if not c.recording.get("offline_alerted"):
            c.recording["offline_alerted"] = True
            notify(f"⚠️ «{c.name}»: HelpServer مو متصل. بوقف التسجيل وأحفظه أول ما يرجع.")
        return
    drop_copy(c)
    try:
        helper.stop(c.id)
        webjoin.leave("helper", c.link)
        segments = _uncopied(c, helper.parts(c.id))
    except Exception as e:
        log.error("helper stop failed: %s", type(e).__name__)
        segments = []
        c.recording["partial"] = bool(c.steps.get("server_copied"))  # its last pieces are unknown
    if not segments and not c.steps.get("server_copied"):
        notify(f"❌ «{c.name}»: ما لقيت ملف التسجيل على HelpServer.")
        transition(c, "failed")
        return
    base = f"{safe_name(c.name)}_{c.start:%Y-%m-%d}" + ("_تجربة" if c.dry_run else "")
    c.recording.update({"stop_pending": False, "segments": segments, "base": base,
                        "stopped_at": now().isoformat(), "pull_attempts": 0,
                        "first_pull_at": now().isoformat()})
    try_pull(c)


def archive(c: Course) -> None:
    """Permanent copy at the chosen destination; never blocks saving or the buttons (FR-008a)."""
    r = c.recording
    if not r.get("server_path") or c.dry_run:
        return
    a = r.setdefault("archive", {"done": False, "tries": 0, "first_try": now().isoformat()})
    a["tries"] += 1
    path = Path(r["server_path"])
    if destination.store_local(path, path.name):
        a.update(done=True, at=now().isoformat())
        return
    if now() - datetime.fromisoformat(a["first_try"]) >= cfg.ARCHIVE_GIVE_UP:
        a["next_try"] = None
        notify(f"⚠️ «{c.name}»: ما قدرت أحط نسخة في {destination.label()} يوم كامل. الملف محفوظ في مجلد التسجيلات.")
    else:
        a["next_try"] = (now() + cfg.ARCHIVE_RETRY).isoformat()


SRV_STEPS = {"check": srv_check, "open": srv_open, "record": srv_record}


# --- Web videos one after another (feature 007) ---

_BG = ThreadPoolExecutor(max_workers=1)  # finished clips are joined, checked and copied here, one at a time
_web_env: sequence.Env | None = None


def _disk_ok(recorder: str) -> bool:
    free = shutil.disk_usage(cfg.ROOT).free / 1e9
    if recorder == "mac":
        try:
            free = min(free, mac.free_gb())
        except MacError:
            return False
    return free >= cfg.MIN_FREE_GB


def _course_soon(recorder: str, minutes: float) -> bool:
    return sequence.course_blocks(Store(cfg.DATA_FILE).all(), recorder, minutes, now())


def _quit_mac_apps() -> None:
    if not _course_soon("mac", 30):
        try:
            mac.quit_recording_apps()
        except Exception as e:
            log.warning("quit apps: %s", type(e).__name__)


def web_env() -> sequence.Env:
    global _web_env
    if _web_env is None:
        rec = webrec.Router(webrec.ServerRec(join, notify), webrec.MacRec(join, readiness_problems, _quit_mac_apps))
        _web_env = sequence.Env(now=now, notify=notify, web=webvideo, rec=rec, course_soon=_course_soon,
                                disk_ok=_disk_ok, submit=_BG.submit, ask_destination=ask_web_destination)
    return _web_env


def web_tick(sstore: SequenceStore) -> None:
    seq = sstore.active()
    if seq is not None:
        sequence.safe_step(seq, web_env())
        sstore.put(seq)


def web_recover(sstore: SequenceStore) -> None:
    """At start: a sequence that was running goes on; a clip cut by the restart is saved partial."""
    for seq in sstore.all():
        if seq.active:
            sequence.recover(seq, web_env())
            sstore.put(seq)


def ask_web_destination(seq) -> None:
    """«وين أحفظه؟» once, after the last clip, listing what was saved (FR-006)."""
    keys = list(cfg.DESTINATIONS)
    rows = [[(cfg.DESTINATIONS[k][0], f"web:dest:{k}:{seq.id}") for k in keys[i:i + 2]]
            for i in range(0, len(keys), 2)]
    names = "\n".join(f"• {c.program + ' — ' if c.program else ''}{c.title or 'فيديو ' + str(c.order)}"
                      for c in seq.clips if c.file)
    if not any((cfg.RECORDINGS_DIR / c.file).exists() for c in seq.clips if c.file):
        notify(f"📁 انحفظت على الـNAS وعلى HelpServer فقط (ما فيه نسخة على هذا السيرفر):\n{names}")
        return
    notify(f"📁 وين أحفظها؟\n{names}\n\nنسخة تبقى في مجلد التسجيلات دايم.", buttons=rows)


def copy_web_to_destination(seq, key: str) -> str:
    label, folder = cfg.DESTINATIONS[key]
    files = [cfg.RECORDINGS_DIR / c.file for c in seq.clips if c.file]
    if not folder.is_dir() or not all(f.exists() for f in files):
        log.error("web destination copy: missing %s", "folder" if not folder.is_dir() else "file")
        notify(f"❌ ما قدرت أحطها في «{label}» — {'المجلد' if not folder.is_dir() else 'ملف'} مو موجود.")
        return "ما قدرت."
    for f in files:  # a program's videos keep their program folder (feature 008)
        sub = folder / f.parent.relative_to(cfg.RECORDINGS_DIR)
        sub.mkdir(parents=True, exist_ok=True)
        dest = sub / f.name  # a file already there with the same name and size is left alone
        if not (dest.exists() and dest.stat().st_size == f.stat().st_size):
            shutil.copy2(f, sub / unique_name(f.stem, f.suffix, {p.name for p in sub.iterdir()}))
    notify(f"✅ حطيت {len(files)} مقطع في «{label}».\nونسخها باقية في مجلد التسجيلات.")
    return f"تمام، في {label}."


def handle_web_press(callback_id: str, data: str) -> None:
    """`web:stop:<id>` and `web:dest:<key>:<id>` (contracts/cli-and-bot.md)."""
    _, action, rest = data.split(":", 2)
    sstore = SequenceStore(cfg.SEQUENCES_FILE)
    if action == "stop":
        ok = sstore.request_stop(rest)
        answer(callback_id, "تمام، أوقف بعد حفظ المقطع." if ok else "التسلسل واقف من قبل.")
    elif action == "dest":
        key, _, seq_id = rest.partition(":")
        seq = sstore.get(seq_id)
        if seq is None or key not in cfg.DESTINATIONS:
            answer(callback_id, "ما لقيت التسجيل.")
            return
        answer(callback_id, copy_web_to_destination(seq, key))
    elif action == "signed":
        seq, run = sstore.get(rest), web_env().runs.get(rest)
        if seq is None or seq.state != "waiting_signin" or run is None:
            answer(callback_id, "ما أنتظر تسجيل دخول الحين.")
            return
        run.signed = True
        answer(callback_id, "تمام، أكمل.")
    elif action == "redo":
        seq_id, _, order = rest.partition(":")
        answer(callback_id, redo_web_clip(sstore, seq_id, order))
    else:
        answer(callback_id, "")


def redo_web_clip(sstore: SequenceStore, seq_id: str, order: str) -> str:
    """«أعد هذا المقطع»: a new one-clip sequence for that clip's page (it costs the video's full time)."""
    seq = sstore.get(seq_id)
    clip = next((c for c in (seq.clips if seq else []) if str(c.order) == order), None)
    if clip is None or not clip.page:
        return "ما أقدر أعيد هذا المقطع."
    new = sequence.Sequence(id=new_id(), url=clip.page, recorder=seq.recorder, limit=1, created_at=now())
    try:
        sstore.add(new)
    except ValueError:
        return "فيه تسلسل شغّال. انتظره أو أوقفه."
    notify("🔁 أعيد تسجيل المقطع.")
    return "تمام، أعيد التسجيل."


# --- Telegram buttons (FR-008) ---

def answer(callback_id: str, text: str) -> None:
    """Old button presses can't be answered any more; that must not block the action."""
    try:
        telegram.answer_callback(callback_id, text)
    except telegram.TelegramError as e:
        log.warning("answer_callback: %s", e)


def handle_press(store: Store, callback_id: str, data: str, message_id: int | None = None) -> None:
    if message_id:
        try:  # any press consumes the whole question
            telegram.clear_buttons(message_id)
        except telegram.TelegramError as e:
            log.warning("clear_buttons: %s", e)
    if data.startswith("web:"):
        return handle_web_press(callback_id, data)
    action, _, course_id = data.partition(":")
    c = store.get(course_id)
    if action == "restore":
        if c is None or c.status != "cancelled" or c.start + cfg.LINK_ACCEPT_AFTER_START < now():
            answer(callback_id, "ما أقدر أرجّعها الحين.")
            return
        c.status, c.detached, c.steps = "scheduled", True, {}
        store.put(c, restore=True)
        answer(callback_id, "رجّعتها.")
        notify(f"↩️ رجّعت «{c.name}» — {c.start:%Y-%m-%d} الساعة {c.start:%H:%M}.")
        return
    if action.startswith("dest-"):
        key = action.removeprefix("dest-")
        if c is None or not (c.recording or {}).get("server_path") or key not in cfg.DESTINATIONS:
            answer(callback_id, "ما لقيت التسجيل.")
            return
        answer(callback_id, copy_to_destination(c, key))
        store.put(c)
        return
    if c is None or c.status != "recording":
        answer(callback_id, "التسجيل واقف من قبل.")
        return
    replies = {"stop": "تمام، أوقف الحين.", "continue": "تمام، أكمّل.",
               "rejoin": "أحاول أدخل من جديد."}
    answer(callback_id, replies.get(action, ""))
    if action == "stop":
        stop_and_save(c, f"⏹️ وقّفت تسجيل «{c.name}» بطلبك.")
    elif action == "continue":
        c.next_ask_at = now() + timing(c)["ask_every"]
    elif action == "rejoin":
        reopen(c)
        c.lost_since = now()
    store.put(c)


# --- Reminder-bot intake (feature 002) ---

INTAKE_FILE = cfg.DATA_FILE.with_name("intake.json")


def _intake_state() -> dict:
    try:
        return json.loads(INTAKE_FILE.read_text())
    except (OSError, ValueError):
        return {"overlap_notified": [], "needs_time_notified": []}


def sync(store: Store) -> None:
    """Pull reminders in «الدورات» and apply adds/reschedules/link changes/cancels."""
    state = _intake_state()
    t = now()
    try:
        if not state.get("category_ok"):
            reminder.ensure_category()
            state["category_ok"] = True
        items = reminder.upcoming()
    except reminder.ReminderError as e:
        log.error("reminder sync: %s", e)
        last = datetime.fromisoformat(state.get("last_ok", t.isoformat()))
        if t - last > cfg.SYNC_FAILURE_ALERT and not state.get("failure_alerted"):
            state["failure_alerted"] = True
            notify("⚠️ ما قدرت أقرأ بوت التذكير من ٣٠ دقيقة. الدورات المجدولة ما تأثرت.")
        state.setdefault("last_ok", last.isoformat())
        _save_intake(state)
        return
    state["last_ok"], state["failure_alerted"] = t.isoformat(), False
    for a in intake.plan_sync(items, store.all(), t):
        apply_sync_action(store, a, state)
    _save_intake(state)


def _save_intake(state: dict) -> None:
    INTAKE_FILE.parent.mkdir(parents=True, exist_ok=True)
    INTAKE_FILE.write_text(json.dumps(state, ensure_ascii=False))


def apply_sync_action(store: Store, a: dict, state: dict) -> None:
    kind = a["kind"]
    if kind == "add":
        c = a["course"]
        store.add(c)
        note = "" if c.link else " ناقصها الرابط، بطلبه منك قبلها بساعة."
        if short_margin(c.start, now()):
            note += " الوقت ضيق: بفحص الماك الحين."
        if a.get("with_name"):
            who = "الماك" if c.recorder == "mac" else "HelpServer"
            note += f" تتعارض مع «{a['with_name']}»، فبيسجّلها {who}."
        notify(f"📥 انجدولت دورة من التذكير\n📚 «{c.name}»\n📅 {when(c.start)}{note}{webex_note(c.link)}")
        return
    if kind in ("overlap", "needs_time"):
        key = "|".join(a["key"])
        bucket = state.setdefault(f"{kind}_notified", [])
        if key not in bucket:
            bucket.append(key)
            notify(f"⚠️ «{a['name']}» تتعارض مع «{a['with_name']}». ما أقدر أسجّل دورتين مع بعض."
                   if kind == "overlap" else
                   f"⚠️ «{a['name']}» في تصنيف الدورات بس ما لها وقت. حط لها وقت عشان أسجّلها.")
        return
    c = store.get(a["course_id"])
    if c is None:
        return
    if kind == "reschedule":
        c.start, c.end, c.occurrence_date = a["start"], a["end"], a["occurrence_date"]
        c.status, c.steps, c.link_ask_ids = "scheduled", {}, []
        notify(f"🔁 تغيّر موعد الدورة\n📚 «{c.name}»\n📅 {when(c.start)}")
    elif kind == "link":
        c.link = a["link"]
        notify(f"✅ وصل رابط «{c.name}».{webex_note(c.link)}")
    elif kind == "youtube":
        c.youtube = a["youtube"]
        notify(f"✅ وصل رابط اليوتيوب لـ«{c.name}». يستخدمه HelpServer لو انقطع الزوم.")
    elif kind == "cancel":
        c.status = "cancelled"
        notify(f"🗑️ ألغيت تسجيل «{c.name}» (انحذف تذكيره أو توقف أو تغيّر تصنيفه).",
               buttons=[("رجّعها", f"restore:{c.id}")])
    store.put(c)


def ask_for_link(c: Course, text: str) -> None:
    msg_id = notify(text)
    if msg_id:
        c.link_ask_ids.append(msg_id)


def do_link_ask(c: Course, step: str) -> None:
    mark(c, step, True)
    ask_for_link(c, f"🔗 «{c.name}» تبدأ الساعة {c.start:%H:%M} وناقصها الرابط. "
                    f"أرسله رد على هالرسالة، أو حطه في ملاحظات التذكير.")


def do_link_missing(c: Course) -> None:
    mark(c, "link_missing", True)
    ask_for_link(c, f"❌ «{c.name}» تبدأ بعد ١٠ دقائق وما عندي رابط. أرسله وأفتحها على طول.")


def do_link_expired(c: Course) -> None:
    mark(c, "link_expired", False, "no link")
    notify(f"❌ «{c.name}»: ما وصلني الرابط، فما سجّلتها.")
    c.status = "failed"


def send_snaps(store: Store) -> None:
    """/snap: a screenshot of each running course (FR-033)."""
    running = [c for c in store.all() if c.status in ("opening", "recording")]
    if not running:
        notify("ما فيه محاضرة شغالة الحين.")
    for c in running:
        if photo := snap(c):
            notify(f"📸 «{c.name}» — {now():%H:%M}", photo)
        else:
            notify(f"⚠️ ما قدرت آخذ لقطة من «{c.name}».")


def handle_text(store: Store, text: str, reply_to: int | None) -> None:
    """A link sent to the bot: reply to a request → that course; otherwise the only course
    still lacking a link. The newest link always wins (FR-104, FR-111)."""
    if text.strip().split("@")[0] in ("/snap", "لقطة"):
        return send_snaps(store)
    t = now()
    # not admitted yet while opening/recording: the first link was wrong, a new one replaces it (FR-034)
    stuck = lambda c: c.status in ("opening", "recording") and not c.admitted
    open_courses = [c for c in store.all() if c.source == "reminder"
                    and (c.status in ("scheduled", "checking", "ready", "failed") or stuck(c))
                    and t <= c.start + cfg.LINK_ACCEPT_AFTER_START]
    target = next((c for c in open_courses if reply_to and reply_to in c.link_ask_ids), None)
    if target is None and not reply_to:
        lacking = [c for c in open_courses if not c.link or stuck(c)]
        target = lacking[0] if len(lacking) == 1 else None
    if target is None:
        return
    link, _ = intake.parse_notes(text, target.start)
    if not link:
        notify("أحتاج رابط Zoom أو Webex.")
        return
    target.link = link
    if target.status == "failed" and "link_expired" not in target.steps:
        target.status = "scheduled"
    store.put(target)
    notify(f"✅ وصل رابط «{target.name}».{webex_note(link)}")


PDF_MAX_BYTES = 20_000_000  # Telegram's own limit for bots


def handle_file(store: Store, f: dict) -> None:
    """A PDF sent to the bot is saved next to the recording of the running course, else of the one
    that started most recently within 12 hours (FR-035)."""
    if f["mime"] != "application/pdf" and not f["name"].lower().endswith(".pdf"):
        return notify("أقبل ملفات PDF بس.")
    if f["size"] > PDF_MAX_BYTES:
        return notify("الملف كبير. الحد ٢٠ ميجا.")
    t = now()
    courses = [c for c in store.all() if c.status in ("opening", "recording")] or sorted(
        (c for c in store.all() if c.start <= t <= c.start + timedelta(hours=12)),
        key=lambda c: c.start, reverse=True)
    if not courses:
        return notify("ما لقيت دورة شغالة أو بدأت قبل قليل أحفظ الملف معها.")
    c = courses[0]
    try:
        data = telegram.download(f["file_id"])
    except Exception as e:
        log.error("pdf download: %s", type(e).__name__)
        return notify("⚠️ ما قدرت أنزّل الملف من تيليجرام. أرسله مرة ثانية.")
    cfg.RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    taken = {p.name for p in cfg.RECORDINGS_DIR.iterdir()}
    out = cfg.RECORDINGS_DIR / unique_name(f"{safe_name(c.name)}_{c.start:%Y-%m-%d}_العرض", ".pdf", taken)
    out.write_bytes(data)
    notify(f"📎 انحفظ الملف مع «{c.name}».")


# --- loop ---

STEPS = {"check": do_check, "open": do_open, "record": do_record,
         "health": do_health, "ask": do_ask,
         "link_ask_60": lambda c: do_link_ask(c, "link_ask_60"),
         "link_ask_25": lambda c: do_link_ask(c, "link_ask_25"),
         "link_missing": do_link_missing, "link_expired": do_link_expired}


def tick(store: Store, last_watch: dict) -> None:
    for c in store.all():
        t = now()
        try:
            recorder = c.recorder
            for step in due_steps(c, t):
                fresh = store.get(c.id)  # the CLI may have cancelled it meanwhile
                if fresh is None or fresh.status == "cancelled" or c.recorder != recorder:
                    break  # a takeover re-plans the steps on the next tick
                if c.recorder == "server" and step == "health":
                    c.next_health_at = t + timing(c)["health_every"]  # Mac checks don't apply
                elif c.recorder == "server" and step in SRV_STEPS:
                    SRV_STEPS[step](c)
                else:
                    STEPS[step](c)
                store.put(c)
            watching = c.status == "recording" or (c.status == "opening" and "open" in c.steps)
            if watching and t - last_watch.get(c.id, t - WATCH_EVERY) >= WATCH_EVERY:
                last_watch[c.id] = t
                (srv_watch if c.recorder == "server" else watch)(c)
                store.put(c)
            reachable = helper.available if c.recorder == "server" else mac.reachable
            if c.status == "stopping" and c.recording and c.recording.get("stop_pending") \
                    and reachable():
                complete_stop(c)
                store.put(c)
            if c.status == "stopping" and c.recording and c.recording.get("next_pull_at") \
                    and datetime.fromisoformat(c.recording["next_pull_at"]) <= t:
                try_pull(c)
                store.put(c)
            r = c.recording or {}
            if c.status == "saved" and r.get("dest_asked_at") and not r.get("dest") \
                    and not r.get("dest_reasked") \
                    and t - datetime.fromisoformat(r["dest_asked_at"]) >= cfg.DEST_REASK_AFTER:
                if r.get("dest_msg"):
                    try:
                        telegram.clear_buttons(r["dest_msg"])
                    except telegram.TelegramError as e:
                        log.warning("clear_buttons: %s", e)
                r["dest_reasked"] = True
                ask_destination(c)
                store.put(c)
            a = r.get("archive") or {}
            if c.status == "saved" and not a.get("done") and a.get("next_try") \
                    and datetime.fromisoformat(a["next_try"]) <= t:
                archive(c)
                store.put(c)
        except Exception:
            log.exception("course %s step failed", c.id)
            notify(f"❌ «{c.name}»: صار خطأ غير متوقع في النظام. شيك على الماك.")
            store.put(c)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # systemd stop/restart is a clean exit
    cfg.load_env()
    global persist, courses
    store = Store(cfg.DATA_FILE)
    persist, courses = store.put, store.all
    sstore = SequenceStore(cfg.SEQUENCES_FILE)
    offset, last_watch, last_sync = 0, {}, 0.0
    log.info("daemon started")
    try:
        web_recover(sstore)
    except Exception as e:
        log.error("web recover failed: %s", type(e).__name__)
    if cfg.env("TELEGRAM_BOT_TOKEN") and cfg.env("TELEGRAM_CHAT_ID"):
        try:
            telegram.set_commands()
        except telegram.TelegramError as e:
            log.error("telegram: %s", e)
    while True:
        started = time.monotonic()
        if cfg.env("REMINDER_MCP_URL") and started - last_sync >= cfg.SYNC_EVERY.total_seconds():
            last_sync = started
            try:
                sync(store)
            except Exception:
                log.exception("sync failed")
        tick(store, last_watch)
        try:
            web_tick(sstore)
        except Exception as e:  # the courses above must never wait on a web sequence's trouble
            log.error("web tick failed: %s", type(e).__name__)
        if cfg.env("TELEGRAM_BOT_TOKEN") and cfg.env("TELEGRAM_CHAT_ID"):
            try:
                events, offset = telegram.poll(offset, timeout=5)
                for e in events:
                    if e["type"] == "press":
                        handle_press(store, e["id"], e["data"], e.get("message_id"))
                    elif e["type"] == "file":
                        handle_file(store, e)
                    else:
                        handle_text(store, e["text"], e["reply_to"])
            except Exception as e:
                log.error("telegram poll: %s", type(e).__name__)
        time.sleep(max(0, TICK - (time.monotonic() - started)))
