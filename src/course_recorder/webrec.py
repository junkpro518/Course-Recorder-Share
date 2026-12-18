"""Recorder adapters for a Sequence (feature 007): HelpServer's screen, or OBS on the Mac.

The step machine (`sequence.step`) only knows four calls: `begin`, `start_clip`, `stop_clip` and
`end`. `stop_clip` is quick (it stops the recorder) and returns a `finalize` function for the
background: collect the pieces, join them, name the file, check its quality, copy it to the chosen destination (feature 009).
A page address never reaches this module.
"""

import logging
import posixpath
import shutil
import time
from pathlib import Path

from . import config as cfg
from . import destination, helper, mac, obs, quality, webvideo
from .store import unique_name

log = logging.getLogger(__name__)


def _rid(seq, clip) -> str:
    return f"web{seq.id}-{clip.order}"  # HelpServer folder / local parts folder of this clip


def _name(path: str) -> str:
    return path.rsplit("/", 1)[1]


def _save(parts: list[Path], base: str, expected_s, lead_s, join, archive) -> tuple[dict, bool]:
    """Join the pieces into `recordings/<base>.mp4` (never overwriting), check it, archive it.
    `base` may be `<program>/<title>` (feature 008): the file goes into that program's folder."""
    folder, _, stem = base.rpartition("/")
    target_dir = cfg.RECORDINGS_DIR / folder if folder else cfg.RECORDINGS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    taken = {p.name for p in target_dir.iterdir()}
    mp4 = target_dir / unique_name(stem, ".mp4", taken)
    join(parts, mp4)
    if not mp4.exists() or mp4.stat().st_size == 0:
        return {"error": "ما قدرت أجمّع الملف"}, False
    q = quality.check(mp4, expected_s, lead_s=lead_s)
    rel = f"{folder}/{mp4.name}" if folder else mp4.name
    archived = bool(archive(mp4, rel))
    return ({"file": rel, "duration_s": q["measures"].get("duration_s"), "quality": q,
             "archived": archived}, q["ok"])


class ServerRec:
    """HelpServer: its virtual screen and Chromium; ffmpeg records screen + sound."""

    def __init__(self, join, notify=None):
        self.join, self.notify = join, notify

    def begin(self, seq) -> bool:
        ok, _reason = helper.ready()  # answers, not busy with a course, disk and memory enough
        if not ok:
            return False
        try:
            # the browser the user signed in with (feature 008); the sign-in browser is closed first
            if helper.start(persistent=True) and self.notify:
                self.notify("ℹ️ قفلت متصفح الدخول عشان التسجيل. دخولك محفوظ.")
        except Exception as e:
            log.error("helper start failed: %s", type(e).__name__)
            return False
        return True

    def start_clip(self, seq, clip) -> bool:
        rid = _rid(seq, clip)
        try:
            helper.record(rid, draw_mouse=False)  # a pointer in the picture is noise
            return helper.recording(rid)
        except Exception as e:
            log.error("helper record failed: %s", type(e).__name__)
            return False

    def stop_clip(self, seq, clip, base: str, expected_s, lead_s: float = 0.0):
        rid = _rid(seq, clip)
        try:
            helper.stop(rid)
        except Exception as e:  # the pieces are still on HelpServer; finalize tries to collect them
            log.warning("helper stop: %s", type(e).__name__)

        def finalize() -> dict:
            """The clip never comes to the VPS: HelpServer joins it, checks it (low priority) and
            copies it to the NAS; the VPS only reads the numbers."""
            segments = helper.parts(rid)
            if not segments:
                return {"error": "ما لقيت ملف التسجيل على HelpServer"}
            folder, _, stem = base.rpartition("/")
            try:
                taken = set(destination.names(folder))  # the destination is the only list of names now
            except Exception as e:
                log.warning("destination names: %s", type(e).__name__)
                return {"error": f"ما قدرت أقرأ مكان الحفظ ({destination.label()})"}
            name = unique_name(stem, ".mp4", taken)
            rel = f"{folder}/{name}" if folder else name
            final = posixpath.dirname(segments[0]) + "/final.mp4"
            helper.join_remote(segments, final)
            q = quality.check(Path(final), expected_s, lead_s=lead_s, run=helper.exec_args)
            if not q["measures"].get("duration_s"):
                return {"error": "ما قدرت أجمّع الملف", "quality": q}
            archived = destination.store_remote(final, rel)
            kept = True
            if archived and q["ok"] and destination.kind() != "local" and destination.keep_local():
                kept = destination.keep_remote(final, rel)  # the person chose to keep the copy here
            if q["ok"] and archived and kept:  # kept only when something is wrong, so it can be looked at
                try:
                    helper.delete(rid)
                except Exception as e:
                    log.warning("helper delete: %s", type(e).__name__)
            return {"file": rel, "duration_s": q["measures"].get("duration_s"), "quality": q,
                    "archived": archived}

        return finalize

    def end(self, seq) -> None:
        helper.cleanup()  # browser, screen and sound sinks; nothing stays on its disk


class MacRec:
    """The Mac: OBS captures the Chrome window of the web profile, with the Mac's sound."""

    def __init__(self, join, readiness, quit_apps):
        self.join, self.readiness, self.quit_apps = join, readiness, quit_apps
        self._volume = None

    def begin(self, seq) -> bool:
        if self.readiness():  # unreachable, locked, not charging, low space, OBS missing
            return False
        try:
            mac.keep_awake(6 * 3600)
            mac.ensure_record_dir()
            with obs.connect() as o:
                obs.ensure_scene(o)
            vol, muted = mac.output_volume()  # a muted Mac records a silent file
            if muted or vol < 10:
                self._volume = (vol, muted)
                mac.set_output_volume(15, False)
        except Exception as e:
            log.error("mac begin failed: %s", type(e).__name__)
            return False
        return True

    def start_clip(self, seq, clip) -> bool:
        try:
            with obs.connect() as o:
                obs.select_web_window(o, clip.title, webvideo.crop_top_px("mac"))
                obs.start(o)
                time.sleep(2)
                return obs.is_recording(o)
        except Exception as e:
            log.error("obs start failed: %s", type(e).__name__)
            return False

    def stop_clip(self, seq, clip, base: str, expected_s, lead_s: float = 0.0):
        path = None
        try:
            with obs.connect() as o:
                if obs.is_recording(o):
                    path = obs.stop(o)
        except Exception as e:
            log.warning("obs stop: %s", type(e).__name__)
        rid = _rid(seq, clip)

        def finalize() -> dict:
            src = path
            if not src:  # after a restart: the newest file OBS wrote since the clip began
                since = clip.started_at.timestamp() - 120 if clip.started_at else 0
                found = mac.recent_recordings(cfg.mac_record_dir(), since)
                src = found[-1] if found else None
            if not src:
                return {"error": "ما لقيت ملف التسجيل على الماك"}
            pdir = cfg.RECORDINGS_DIR / ".parts" / rid
            parts = [mac.pull(src, pdir / _name(src))]
            res, ok = _save(parts, base, expected_s, lead_s, self.join,
                            lambda f, name: destination.store_local(f, name))
            if ok:
                shutil.rmtree(pdir, ignore_errors=True)
            return res

        return finalize

    def end(self, seq) -> None:
        if self._volume:
            try:
                mac.set_output_volume(*self._volume)
            except Exception as e:
                log.warning("volume restore: %s", type(e).__name__)
            self._volume = None
        webvideo.close_browser("mac")  # the web profile's own Chrome; the user's Chrome is another process
        self.quit_apps()  # OBS closes unless a course is about to start


class Router:
    """One recorder object for the machine: the sequence's `recorder` picks HelpServer or the Mac."""

    def __init__(self, server: ServerRec, mac_rec: MacRec):
        self._by = {"server": server, "mac": mac_rec}

    def begin(self, seq) -> bool:
        return self._by[seq.recorder].begin(seq)

    def start_clip(self, seq, clip) -> bool:
        return self._by[seq.recorder].start_clip(seq, clip)

    def stop_clip(self, seq, clip, base, expected_s, lead_s=0.0):
        return self._by[seq.recorder].stop_clip(seq, clip, base, expected_s, lead_s)

    def end(self, seq) -> None:
        self._by[seq.recorder].end(seq)
