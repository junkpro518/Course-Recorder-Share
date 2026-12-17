"""OBS control over obs-websocket (research R2).

Scene `CourseRecorder` holds two inputs:
- VIDEO: macOS Screen Capture in window mode on the meeting window (application mode fallback);
- MAC_AUDIO: macOS Audio Capture of the whole Mac output. Per-app capture of Zoom stays silent
 , so the Mac's
  output is recorded and Do Not Disturb silences notifications. The microphone is an input, never
  part of this capture; global Mic/Aux sources are muted.

The settings keys below ("type", "window", "application") are the mac-capture plugin's; T015
confirms them against GetInputDefaultSettings on the real Mac.
"""

import base64
import threading

import logging

import obsws_python as obsws

from . import config as cfg
from .mac import host

# obsws-python logs its connection parameters (including the password) at INFO level.
logging.getLogger("obsws_python").setLevel(logging.WARNING)

SCENE = "CourseRecorder"
VIDEO = "CR Meeting Window"
MAC_AUDIO = "CR Mac Audio"
_OLD_AUDIO = ("CR Zoom Audio", "CR Chrome Audio")  # per-app inputs from before the dry run

# screen_capture "type": 0 display, 1 window, 2 application; sck_audio_capture "type": 0 desktop, 1 application.
SCK_WINDOW, SCK_APPLICATION = 1, 2
AUDIO_DESKTOP = 0


def connect() -> obsws.ReqClient:
    return obsws.ReqClient(host=host(), port=4455, password=cfg.env("OBS_WS_PASSWORD"), timeout=10)


def _inputs(c) -> set[str]:
    return {i["inputName"] for i in c.get_input_list().inputs}


def ensure_scene(c) -> None:
    """Create or repair the recording scene and output settings. Safe to call every time."""
    if SCENE not in {s["sceneName"] for s in c.get_scene_list().scenes}:
        c.create_scene(SCENE)
    have = _inputs(c)
    if VIDEO not in have:
        c.create_input(SCENE, VIDEO, "screen_capture",
                       {"type": SCK_APPLICATION, "application": cfg.ZOOM_BUNDLE}, True)
    for old in _OLD_AUDIO:
        if old in have:
            c.remove_input(old)
    if MAC_AUDIO not in have:
        c.create_input(SCENE, MAC_AUDIO, "sck_audio_capture", {"type": AUDIO_DESKTOP}, True)
    c.set_input_settings(MAC_AUDIO, {"type": AUDIO_DESKTOP}, True)
    c.set_input_mute(MAC_AUDIO, False)
    special = c.get_special_inputs()
    for name in (special.desktop1, special.desktop2, special.mic1, special.mic2,
                 special.mic3, special.mic4):
        if name:
            c.set_input_mute(name, True)
    c.set_current_program_scene(SCENE)
    c.set_record_directory(cfg.mac_record_dir())
    # Both output modes: OBS may be in Simple or Advanced mode on the user's Mac.
    c.set_profile_parameter("SimpleOutput", "RecFormat2", "mkv")
    c.set_profile_parameter("AdvOut", "RecFormat2", "mkv")


def windows(c) -> list[dict]:
    """Windows the capture source can see: [{'name': ..., 'value': ...}]."""
    items = c.get_input_properties_list_property_items(VIDEO, "window").property_items
    return [{"name": i["itemName"], "value": i["itemValue"]} for i in items if i.get("itemEnabled", True)]


def pick_window(items: list[dict], app_hint: str) -> dict | None:
    """Choose the meeting window from the capture source's window list."""
    hints = {"zoom": ("Zoom Meeting", "اجتماع Zoom", "Zoom Webinar"),
             "chrome": ("Zoom", "Meeting", "اجتماع")}[app_hint]
    # Window names look like "[Zoom] Zoom Meeting" or "[zoom.us] …".
    owners = {"zoom": ("[zoom]", "[zoom.us]"), "chrome": ("[google chrome]",)}[app_hint]
    candidates = [i for i in items if i["name"].lower().startswith(owners)
                  and any(h.lower() in i["name"].lower() for h in hints)]
    if not candidates and app_hint == "zoom":
        # The meeting window may carry the meeting topic as its title.
        skip = ("zoom workplace", "settings", "الإعدادات")
        candidates = [i for i in items if i["name"].lower().startswith(owners)
                      and i["name"].split("] ", 1)[-1].strip().lower() not in skip + ("", "zoom")]
    # In the browser, the joined meeting tab is titled "<host>'s Zoom Meeting"; the pre-join page
    # is "Zoom meeting on web".
    candidates.sort(key=lambda i: "on web" in i["name"].lower())
    return candidates[0] if candidates else None


def pick_web_window(items: list[dict], title: str = "") -> dict | None:
    """Feature 007: the Chrome window that shows the web video (not a meeting). Names look like
    "[Google Chrome] <tab title>"; the window whose name holds the video's title wins, else the
    only/first Chrome window."""
    chrome = [i for i in items if i["name"].lower().startswith("[google chrome]")]
    if title:
        named = [i for i in chrome if title.lower() in i["name"].lower()]
        if named:
            return named[0]
    return chrome[0] if chrome else None


def select_web_window(c, title: str = "", crop_top: int = 0) -> bool:
    """Point the video source at the web video's Chrome window; whole-Chrome capture if it is not
    listed yet. True when a single window is captured."""
    item = pick_web_window(windows(c), title)
    if item:
        c.set_input_settings(VIDEO, {"type": SCK_WINDOW, "window": item["value"],
                                     "show_cursor": False}, True)
    else:
        c.set_input_settings(VIDEO, {"type": SCK_APPLICATION, "application": cfg.CHROME_BUNDLE,
                                     "show_cursor": False}, True)
    fit_to_canvas(c, crop_top if item else 0)  # the browser's tab strip and address bar are cut off
    return item is not None


def fit_to_canvas(c, crop_top: int = 0) -> None:
    """Scale the meeting window to fit the whole video frame (it is usually larger than the
    canvas and would otherwise be cropped)."""
    v = c.get_video_settings()
    item_id = c.get_scene_item_id(SCENE, VIDEO).scene_item_id
    c.set_scene_item_transform(SCENE, item_id, {
        "positionX": 0, "positionY": 0, "alignment": 5,
        "boundsType": "OBS_BOUNDS_SCALE_INNER", "boundsAlignment": 0,
        "boundsWidth": v.base_width, "boundsHeight": v.base_height,
        "cropTop": max(0, int(crop_top)), "cropBottom": 0, "cropLeft": 0, "cropRight": 0})


def select_meeting_window(c, app_hint: str = "zoom") -> bool:
    """Point the video source at the meeting window; fall back to whole-application capture."""
    item = pick_window(windows(c), app_hint)
    if item:
        c.set_input_settings(VIDEO, {"type": SCK_WINDOW, "window": item["value"],
                                     "show_cursor": False}, True)
        fit_to_canvas(c)
        return True
    bundle = cfg.ZOOM_BUNDLE if app_hint == "zoom" else cfg.CHROME_BUNDLE
    c.set_input_settings(VIDEO, {"type": SCK_APPLICATION, "application": bundle,
                                 "show_cursor": False}, True)
    fit_to_canvas(c)
    return False


def ensure_window_capture(c, app_hint: str = "zoom") -> bool:
    """Re-point the video at the meeting window if it fell back to whole-app mode (renders black)
    because the window was not listed yet when recording started."""
    if c.get_input_settings(VIDEO).input_settings.get("type") == SCK_WINDOW:
        return False
    return select_meeting_window(c, app_hint)


def switch_to_browser(c) -> None:
    """After a browser rejoin: record Chrome's meeting window; audio is the whole Mac (FR-015)."""
    select_meeting_window(c, "chrome")


def start(c) -> None:
    if not is_recording(c):
        c.start_record()


def stop(c) -> str:
    """Stop and return the recorded file's path on the Mac."""
    return c.stop_record().output_path


def is_recording(c) -> bool:
    return bool(c.get_record_status().output_active)


def snapshot(c, width: int = 1280) -> bytes:
    """JPEG of the meeting window only (never the desktop). Height omitted keeps aspect ratio."""
    data = c.send("GetSourceScreenshot", {"sourceName": VIDEO, "imageFormat": "jpg",
                                          "imageWidth": width, "imageCompressionQuality": 80})
    return base64.b64decode(data.image_data.split(",", 1)[1])


def audio_peak(seconds: float = 10) -> float:
    """Highest linear peak (0–1) of the recorded audio over a short window (FR-022)."""
    # The window capture carries the meeting's own sound too; the desktop capture
    # stayed silent while the window capture had Zoom's audio (the file had sound).
    peaks = {MAC_AUDIO: 0.0, VIDEO: 0.0}
    done = threading.Event()

    def on_input_volume_meters(data):
        for i in data.inputs:
            if i["inputName"] in peaks:
                for channel in i["inputLevelsMul"]:
                    peaks[i["inputName"]] = max(peaks[i["inputName"]], channel[1])

    ev = obsws.EventClient(host=host(), port=4455, password=cfg.env("OBS_WS_PASSWORD"),
                           subs=obsws.Subs.INPUTVOLUMEMETERS)
    try:
        ev.callback.register(on_input_volume_meters)
        done.wait(seconds)
    finally:
        ev.disconnect()
    # both sources carrying the meeting would double its sound; the log shows whether they do
    logging.getLogger(__name__).info("audio peaks: desktop %.3f, window %.3f",
                                     peaks[MAC_AUDIO], peaks[VIDEO])
    return max(peaks.values())
