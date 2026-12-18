"""`course` command (contracts/cli.md). JSON on stdout for Claude, one Arabic line on stderr.

Exit codes: 0 ok, 1 validation error, 2 Mac/OBS unreachable. Links are never printed.
"""

import argparse
import json
import shlex
import subprocess
import sys
import time
from datetime import datetime, timedelta
from urllib.parse import urlparse

from . import config as cfg
from . import destination, helper, mac, obs, telegram
from .links import parse_youtube, service
from .sequence import Sequence, SequenceStore, course_blocks
from .schedule import fire_times, overlaps, pick_recorder, short_margin
from .store import ACTIVE, Course, Store, new_id

DOC = "docs/mac-setup.ar.md"


def out(data: dict, arabic: str, code: int = 0) -> None:
    print(json.dumps(data, ensure_ascii=False, default=str))
    print(arabic, file=sys.stderr)
    sys.exit(code)


def parse_time(s: str) -> datetime:
    t = datetime.fromisoformat(s)
    return t if t.tzinfo else t.replace(tzinfo=cfg.TZ)


def public(c: Course) -> dict:
    """A course as shown to Claude/the user — without the link."""
    return {"id": c.id, "name": c.name, "start": c.start, "end": c.end, "status": c.status,
            "dry_run": c.dry_run, "source": c.source, "has_link": bool(c.link), "has_youtube": bool(c.youtube), "steps": {k: v for k, v in fire_times(c).items()},
            "recording": c.recording, "reminder_event_id": c.reminder_event_id,
            "recorder": c.recorder}


def cmd_add(store: Store, a) -> None:
    youtube = ""
    if getattr(a, "youtube", None):
        youtube = parse_youtube(a.youtube) or ""
        if not youtube:
            out({"error": "invalid", "detail": "youtube"}, "رابط اليوتيوب مو صحيح.", 1)
    try:
        c = Course(id=new_id(), name=a.name.strip(), start=parse_time(a.start),
                   end=parse_time(a.end) if a.end else None, link=a.link.strip(),
                   dry_run=getattr(a, "dry_run", False), youtube=youtube)
    except ValueError as e:
        out({"error": "invalid", "detail": str(e)}, f"البيانات فيها مشكلة: {e}", 1)
    t = datetime.now(cfg.TZ)
    if c.start < t - timedelta(hours=1):
        out({"error": "past"}, "موعد الدورة فات.", 1)
    others = store.all()
    recorder = pick_recorder(c, others, "mac" if getattr(a, "mac", False) else None)
    if recorder is None:
        other = next(o for o in others if o.status not in ("saved", "cancelled", "failed") and overlaps(c, o))
        out({"error": "overlap", "with": other.id},
            f"تتعارض مع «{other.name}» ({other.start:%Y-%m-%d %H:%M}). الماك وHelpServer مشغولين.", 1)
    c.recorder = recorder
    store.add(c)
    data = public(c)
    days = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
    msg = f"انجدولت «{c.name}» يوم {days[c.start.weekday()]} {c.start:%Y-%m-%d} الساعة {c.start:%H:%M}."
    if short_margin(c.start, t):
        data["warning"] = "late"
        msg += " الوقت ضيق: بفحص الماك الحين."
    if service(c.link) == "webex" and not cfg.WEBEX_TESTED:  # FR-009 (feature 004)
        data["webex_untested"] = True
        msg += " Webex للحين ما تجرّب على اجتماع حقيقي؛ لو الدورة مهمة سجّلها بنفسك احتياط."
    out(data, msg)


def cmd_list(store: Store, a) -> None:
    courses = store.all() if a.all else [
        c for c in store.all() if c.status not in ("saved", "cancelled")]
    out({"courses": [public(c) for c in sorted(courses, key=lambda c: c.start)]},
        f"{len(courses)} دورة.")


def _get(store: Store, course_id: str) -> Course:
    c = store.get(course_id)
    if c is None:
        out({"error": "not_found"}, "ما لقيت هالدورة.", 1)
    return c


def cmd_cancel(store: Store, a) -> None:
    c = _get(store, a.id)
    if c.status in ACTIVE or c.status == "saved":
        out({"error": "too_late", "status": c.status}, "الدورة بدأت تسجيلها، ما أقدر ألغيها.", 1)
    c.status = "cancelled"
    store.put(c)
    out(public(c), f"ألغيت «{c.name}».")


def cmd_reschedule(store: Store, a) -> None:
    c = _get(store, a.id)
    if c.status in ACTIVE or c.status in ("saved", "cancelled"):
        out({"error": "too_late", "status": c.status}, "ما أقدر أغيّر موعد هالدورة الحين.", 1)
    try:
        updated = Course(**{**c.__dict__, "start": parse_time(a.start),
                            "end": parse_time(a.end) if a.end else None,
                            "status": "scheduled", "steps": {}})
    except ValueError as e:
        out({"error": "invalid", "detail": str(e)}, f"البيانات فيها مشكلة: {e}", 1)
    for other in store.all():
        if other.id != c.id and other.status not in ("saved", "cancelled", "failed") \
                and overlaps(updated, other):
            out({"error": "overlap", "with": other.id}, f"تتعارض مع «{other.name}».", 1)
    store.put(updated)
    out(public(updated), f"غيّرت موعد «{c.name}» إلى {updated.start:%Y-%m-%d %H:%M}.")


def cmd_set_reminder(store: Store, a) -> None:
    c = _get(store, a.id)
    c.reminder_event_id = a.event_id
    store.put(c)
    out(public(c), "ربطت الدورة بتذكيرها.")


def daemon_alive() -> bool:
    r = subprocess.run(["systemctl", "--user", "is-active", "course-recorder"],
                       capture_output=True, text=True)
    return r.stdout.strip() == "active"


def cmd_status(store: Store, a) -> None:
    current = [public(c) for c in store.all() if c.status in ACTIVE]
    data = {"daemon": daemon_alive(), "mac_reachable": mac.reachable(),
            "obs_port": mac.port_open(4455), "current": current}
    msg = "النظام شغّال." if data["daemon"] else "⚠️ البرنامج اللي يشغّل المواعيد واقف."
    out(data, msg)


# --- setup-check (US4) ---

def _check(name: str, anchor: str, fn) -> dict:
    try:
        r = fn()
    except Exception as e:
        ok, detail = False, type(e).__name__
    else:
        ok, detail = (bool(r[0]), r[1]) if isinstance(r, tuple) else (bool(r), "")
    return {"item": name, "ok": ok, "fix": f"{DOC}#{anchor}", "detail": detail}


def _obs_ready() -> bool:
    with obs.connect() as c:
        obs.ensure_scene(c)
        return True


def _accessibility() -> bool:
    """Reading UI elements needs Accessibility (not just Automation)."""
    mac.osascript('tell application "System Events" to get name of every window of process "Finder"',
                  timeout=15)
    return True


def _shortcuts() -> bool:
    names = set(mac.run("shortcuts list").splitlines())
    return {"CR Focus On", "CR Focus Off"} <= names


def cmd_setup_check(store: Store, a) -> None:
    items = [
        _check("الدخول للماك (SSH)", "ssh", mac.reachable),
        _check("الماك مفتوح (مو مقفول)", "power", mac.unlocked),
        _check("على الشاحن", "power", mac.on_ac),
        _check(f"مساحة ≥ {cfg.MIN_FREE_GB} جيجا", "power", lambda: mac.free_gb() >= cfg.MIN_FREE_GB),
        _check("Zoom و Chrome و OBS مثبتين", "zoom", lambda: mac.run(
            "test -d /Applications/zoom.us.app && test -d '/Applications/Google Chrome.app' "
            "&& test -d /Applications/OBS.app") is not None),
        _check("OBS WebSocket شغّال", "obs-websocket", mac.launch_obs),
        _check("كلمة سر OBS صحيحة والمشهد جاهز", "obs-websocket", _obs_ready),
        _check("صلاحية إمكانية الوصول", "accessibility", _accessibility),
        _check("اختصارات عدم الإزعاج", "focus", _shortcuts),
        _check("توكن تيليجرام", "telegram", lambda: cfg.env("TELEGRAM_BOT_TOKEN")),
        _check("رقم محادثة تيليجرام", "telegram", lambda: cfg.env("TELEGRAM_CHAT_ID")),
        _check("HelpServer متصل وجاهز (المسجّل الأساسي)", "helpserver", lambda: helper.ready()[0]),
        _check("أدوات التسجيل على HelpServer", "helpserver", lambda: helper.run(
            "command -v chromium && command -v ffmpeg && command -v Xvfb && command -v pactl") is not None),
        _check("مكان حفظ التسجيلات جاهز", "destination", destination.check),
        _check("إيميل الدخول لـ Webex (WEBEX_EMAIL)", "webex", lambda: cfg.env("WEBEX_EMAIL")),
    ]
    failed = [i for i in items if not i["ok"]]
    msg = "كل شي جاهز ✅" if not failed else "ناقص: " + "، ".join(i["item"] for i in failed)
    out({"items": items, "ready": not failed}, msg, 0 if not failed else 2)


def cmd_telegram_init(store: Store, a) -> None:
    try:
        cid = telegram.find_chat_id()
    except telegram.TelegramError as e:
        out({"error": str(e)}, "تأكد إن التوكن مكتوب في .env.", 1)
    if not cid:
        out({"error": "no_start"}, "أرسل /start للبوت أول، وبعدها عيد الأمر.", 1)
    out({"line": f"TELEGRAM_CHAT_ID={cid}"}, f"حط هالسطر في .env:  TELEGRAM_CHAT_ID={cid}")


# --- dry run (US4, quickstart V4) ---

def cmd_dryrun(store: Store, a) -> None:
    """Start a compressed test course now, run the leak tests, wait for the result."""
    start = datetime.now(cfg.TZ) + timedelta(minutes=1)
    end = start + timedelta(minutes=a.minutes) if a.minutes else None
    c = Course(id=new_id(), name=a.name, start=start, end=end, link=a.link, dry_run=True,
               recorder="mac" if a.mac else "server")
    store.add(c)
    print(f"بدأت تجربة «{c.name}». انتظر لين يبدأ التسجيل…", file=sys.stderr)
    markers = []
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        c = store.get(c.id)
        if c.status == "recording":
            break
        time.sleep(5)
    else:
        out({"error": "never_recorded", "course": public(c)}, "التسجيل ما بدأ خلال ١٠ دقائق.", 2)
    t0 = datetime.fromisoformat(c.steps["record_started_at"])
    if c.recorder == "server":  # the Mac leak tests do not apply to HelpServer (no mic there)
        print("التسجيل شغّال على HelpServer. خلّ المضيف ينهي الاجتماع لما تخلص (End for all).",
              file=sys.stderr)
        while (c := store.get(c.id)).status not in ("saved", "failed"):
            time.sleep(5)
        out({"course": public(c)}, "انتهت تجربة HelpServer. افتح الملف وتأكد من الصورة والصوت.")
        return

    def at(label: str, cmd: str | None):
        if cmd:
            try:
                mac.run(cmd, timeout=30)
            except mac.MacError as e:
                label += f" — ما اشتغل ({e})"
        markers.append({"what": label, "second": int((datetime.now(cfg.TZ) - t0).total_seconds())})

    time.sleep(30)
    print("تكلّم الحين قريب من مايك الماك ١٠ ثواني (لازم ما يتسجّل).", file=sys.stderr)
    at("كلامك قرب المايك (لازم ما يتسجّل)", None)
    time.sleep(15)
    at("نافذة TextEdit فوق Zoom لمدة ٢٠ ثانية (لازم ما تطلع في الفيديو)", "open -a TextEdit")
    time.sleep(20)
    try:
        mac.run("killall TextEdit", timeout=15)
    except mac.MacError:
        pass
    print("خلّ المضيف ينهي الاجتماع لما تخلص (End for all).", file=sys.stderr)
    while True:
        c = store.get(c.id)
        if c.status in ("saved", "failed"):
            break
        time.sleep(5)
    out({"course": public(c), "markers": markers},
        "انتهت التجربة. اسمع الثواني المذكورة وتأكد إن ولا شي منها تسجّل.")


# --- feature 007: web videos one after another (contracts/cli-and-bot.md) ---

def _web_public(s: Sequence) -> dict:
    """A sequence as shown to the user — never with the page address."""
    cur = s.clips[-1] if s.clips else None
    if cur is None:
        clip_state = None
    elif cur.ended_at is None:
        clip_state = "playing"
    elif cur.quality is None:
        clip_state = "checking"
    else:
        clip_state = "failed" if cur.partial else "saved"
    playing = cur is not None and cur.ended_at is None and cur.started_at is not None
    return {"id": s.id, "state": s.state, "recorder": s.recorder, "limit": s.limit,
            "clip_state": clip_state,
            "elapsed_s": round((datetime.now(cfg.TZ) - cur.started_at).total_seconds()) if playing else None,
            "remaining": len(s.queue) if s.queue is not None else None,
            "stop_requested": s.stop_requested, "summary": s.summary,
            "programs_total": len(s.programs), "program_index": s.program_index if s.programs else None,
            "program": cur.program if cur else None, "current": cur.title if cur else None,
            "skipped": len(s.skipped),
            "clips": [{"order": c.order, "title": c.title, "duration_s": c.duration_s,
                       "quality_ok": (c.quality or {}).get("ok"), "partial": c.partial} for c in s.clips]}


def cmd_web(store: Store, a) -> None:
    url = a.url.strip()
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.netloc:
        out({"error": "bad_url"}, "العنوان مو صحيح. لازم يبدأ بـ http أو https.", 1)
    if a.limit is not None and a.limit < 1:
        out({"error": "invalid", "detail": "limit"}, "العدد لازم يكون ١ أو أكثر.", 1)
    seqs = SequenceStore(cfg.SEQUENCES_FILE)
    if seqs.active():
        out({"error": "busy"}, "فيه تسلسل شغّال. أوقفه أول (course web-stop) أو انتظره.", 1)
    ready = {"server": helper.available, "mac": mac.reachable}
    recorder = (a.recorder if ready[a.recorder]() else None) if a.recorder \
        else next((r for r in ("server", "mac") if ready[r]()), None)
    if recorder is None:
        out({"error": "recorder_unavailable"}, "ما فيه جهاز يسجّل الحين (HelpServer والماك ما يردون).", 2)
    t = datetime.now(cfg.TZ)
    if course_blocks(store.all(), recorder, cfg.WEB_COURSE_GUARD.total_seconds() / 60, t):
        out({"error": "course_soon"}, "فيه دورة تحتاج الجهاز خلال ٢٠ دقيقة. جرّب بعدها.", 1)
    programs = bool(getattr(a, "programs", False))
    known = sorted({urlparse(c.page).path.rstrip("/") for s in seqs.all() for c in s.clips if c.file and c.page and not c.partial}) \
        if programs else []  # a programs run skips lessons already recorded (resume); a cut clip is not «recorded»
    seq = Sequence(id=new_id(), url=url, recorder=recorder, limit=a.limit, created_at=t,
                   all_programs=programs, known=known)
    try:
        seqs.add(seq)
    except ValueError:
        out({"error": "busy"}, "فيه تسلسل شغّال. أوقفه أول (course web-stop) أو انتظره.", 1)
    where = "الماك" if recorder == "mac" else "السيرفر"
    out({"id": seq.id, "recorder": recorder, "state": seq.state},
        f"تمام. بدأ التسلسل على {where}. بتوصلك رسائل التقدم في تيليجرام.")


def cmd_web_status(store: Store, a) -> None:
    seqs = SequenceStore(cfg.SEQUENCES_FILE)
    s = seqs.get(a.id) if a.id else (seqs.active() or next(iter(reversed(seqs.all())), None))
    if s is None:
        out({"error": "not_found"}, "ما لقيت تسلسل.", 1)
    out(_web_public(s), f"الحالة: {s.state} — {len(s.clips)} مقطع.")


def cmd_web_stop(store: Store, a) -> None:
    if not SequenceStore(cfg.SEQUENCES_FILE).request_stop(a.id):
        out({"error": "not_found"}, "ما لقيت تسلسل شغّال بهذا الرقم.", 1)
    out({"id": a.id, "stop_requested": True}, "تمام. بيحفظ المقطع الحالي ويوقف.")


def cmd_web_forget(store: Store, a) -> None:
    """Delete the saved web sign-ins on the Mac and on HelpServer; only when the user asks (FR-010,
    feature 008 FR-005). Says what was really removed."""
    if SequenceStore(cfg.SEQUENCES_FILE).active():
        out({"error": "busy"}, "فيه تسلسل شغّال. أوقفه أول.", 1)
    path = cfg.WEB_PROFILE.replace("~", "/Users/" + cfg.env("MAC_USER", "macuser"))
    if not path.endswith("/.cr-web-profile"):  # never an `rm -rf` on anything else
        out({"error": "bad_profile"}, "مسار الملف مو متوقع. ما حذفت شي.", 1)
    removed, failed = [], []
    try:
        if helper.forget_signin():  # stops the sign-in browser first; False when nothing was saved there
            removed.append("helpserver")
    except (helper.HelperError, subprocess.TimeoutExpired):
        failed.append("HelpServer")
    try:
        mac.run(f"rm -rf {shlex.quote(path)}")
        removed.append("mac")
    except mac.MacError:
        failed.append("الماك")
    if failed:
        out({"error": "unreachable", "removed": removed},
            f"{' و'.join(failed)} ما رد. حذفت من: {'، '.join(removed) or 'ولا جهاز'}. جرّب الباقي بعدين.", 2)
    out({"removed": removed, "forgotten": True},
        "تمام. حذفت تسجيلات الدخول المحفوظة للمواقع على HelpServer والماك.")


def cmd_signin(store: Store, a) -> None:
    """Open HelpServer's sign-in browser for the user — only when it is safe (feature 008 FR-008)."""
    if not helper.available():
        out({"error": "offline"}, "HelpServer ما يرد. جرّب بعدين.", 2)
    seq = SequenceStore(cfg.SEQUENCES_FILE).active()
    if seq is not None and not (seq.recorder == "server" and seq.state == "waiting_signin"):
        out({"error": "busy"}, "فيه تسلسل يسجّل على HelpServer الحين. ما أفتح الشاشة وسطه.", 1)
    t = datetime.now(cfg.TZ)
    if course_blocks(store.all(), "server", cfg.SIGNIN_GUARD_MIN, t):
        out({"error": "course_soon", "minutes": cfg.SIGNIN_GUARD_MIN},
            f"فيه دورة على HelpServer خلال {cfg.SIGNIN_GUARD_MIN} دقيقة. ما أفتح الشاشة الحين.", 1)
    try:
        helper.open_signin(a.minutes)
    except (helper.HelperError, subprocess.TimeoutExpired):
        out({"error": "open_failed"}, "ما قدرت أفتح الشاشة. تأكد من إعداد hs-screen على HelpServer.", 2)
    out({"ok": True, "minutes": a.minutes},
        "فتحت لك متصفح HelpServer. افتحه من الماك، سجّل دخولك، وانتظر نصف دقيقة قبل ما تقفله أو تقول لي.")


def cmd_signin_stop(store: Store, a) -> None:
    helper.close_signin()
    out({"ok": True}, "قفلت متصفح الدخول. دخولك المحفوظ باقي.")


def main() -> None:
    cfg.load_env()
    p = argparse.ArgumentParser(prog="course")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add")
    s.add_argument("--name", required=True)
    s.add_argument("--start", required=True)
    s.add_argument("--end")
    s.add_argument("--link", required=True)
    s.add_argument("--youtube", help="the same course live on YouTube; HelpServer switches to it if Zoom is lost")
    s.add_argument("--mac", action="store_true", help="record on the Mac instead of HelpServer")
    s = sub.add_parser("list")
    s.add_argument("--all", action="store_true")
    s = sub.add_parser("cancel")
    s.add_argument("id")
    s = sub.add_parser("reschedule")
    s.add_argument("id")
    s.add_argument("--start", required=True)
    s.add_argument("--end")
    s = sub.add_parser("set-reminder")
    s.add_argument("id")
    s.add_argument("event_id")
    sub.add_parser("status")
    sub.add_parser("setup-check")
    sub.add_parser("telegram-init")
    s = sub.add_parser("dryrun")
    s.add_argument("--link", required=True)
    s.add_argument("--minutes", type=int, default=3, help="announced length; 0 = no end time")
    s.add_argument("--mac", action="store_true", help="test the Mac instead of HelpServer")
    s.add_argument("--name", default="تجربة")
    s = sub.add_parser("web", help="record the videos of a web page one after another")
    s.add_argument("--url", required=True)
    s.add_argument("--limit", type=int, help="most videos to record (default: until the page has no next)")
    s.add_argument("--recorder", choices=("server", "mac"))
    s.add_argument("--programs", action="store_true",
                   help="the page lists programs: record every program, one folder each")
    s = sub.add_parser("web-status")
    s.add_argument("id", nargs="?")
    s = sub.add_parser("web-stop")
    s.add_argument("id")
    sub.add_parser("web-forget")
    s = sub.add_parser("signin", help="open HelpServer's sign-in browser for you (feature 008)")
    s.add_argument("--minutes", type=int, default=30)
    sub.add_parser("signin-stop")
    a = p.parse_args()
    handler = {"add": cmd_add, "list": cmd_list, "cancel": cmd_cancel,
               "reschedule": cmd_reschedule, "set-reminder": cmd_set_reminder,
               "status": cmd_status, "setup-check": cmd_setup_check,
               "telegram-init": cmd_telegram_init, "dryrun": cmd_dryrun,
               "web": cmd_web, "web-status": cmd_web_status, "web-stop": cmd_web_stop,
               "web-forget": cmd_web_forget, "signin": cmd_signin, "signin-stop": cmd_signin_stop}[a.cmd]
    handler(Store(cfg.DATA_FILE), a)
