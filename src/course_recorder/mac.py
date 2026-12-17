"""Everything done on the Mac goes through SSH over Tailscale (research R3–R5)."""

import re
import shlex
import socket
import subprocess
import time
from pathlib import Path

from . import config as cfg
from .links import parse_zoom, to_webclient, to_zoommtg


class MacError(RuntimeError):
    pass


def _ssh_base() -> list[str]:
    key = str(Path(cfg.env("SSH_KEY", "~/.ssh/course_recorder_ed25519")).expanduser())
    return ["ssh", "-i", key, "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
            "-o", "ConnectTimeout=8", f"{cfg.env('MAC_USER', 'macuser')}@{host()}"]


def host() -> str:
    return cfg.env("MAC_HOST", "100.64.0.1")


def run(cmd: str, timeout: int = 30) -> str:
    """Run a shell command on the Mac; raise MacError on failure or timeout."""
    try:
        p = subprocess.run(_ssh_base() + [cmd], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise MacError("timeout") from e
    if p.returncode != 0:
        raise MacError(redact(p.stderr.strip()) or f"exit {p.returncode}")
    return p.stdout


def redact(text: str) -> str:
    """Errors from `open` echo the URL; links must never reach logs (FR-004)."""
    return re.sub(r"\b[a-z][a-z0-9+.-]*://\S+", "<link>", text, flags=re.I)


def osascript(script: str, timeout: int = 20) -> str:
    return run(f"osascript -e {shlex.quote(script)}", timeout=timeout).strip()


# --- readiness (FR-003) ---

def reachable() -> bool:
    try:
        run("true", timeout=12)
        return True
    except MacError:
        return False


def unlocked() -> bool:
    out = run("ioreg -n Root -d1 -a")
    return not re.search(r"<key>CGSSessionScreenIsLocked</key>\s*<true/>", out)


def on_ac() -> bool:
    return "AC Power" in run("pmset -g batt")


def free_gb() -> float:
    fields = run("df -k ~ | tail -1").split()
    return int(fields[3]) / 1024 / 1024


def port_open(port: int, timeout: float = 3) -> bool:
    try:
        with socket.create_connection((host(), port), timeout=timeout):
            return True
    except OSError:
        return False


# --- actions ---

def ensure_record_dir() -> None:
    run(f"mkdir -p {shlex.quote(cfg.mac_record_dir())}")


def keep_awake(seconds: int) -> None:
    """Detached so it survives the SSH session (research R5)."""
    run(f"nohup caffeinate -dimsu -t {int(seconds)} >/dev/null 2>&1 &")


def launch_obs(wait: int = 60) -> bool:
    """Open OBS and wait for its websocket. OBS 32 shows a blocking "Run in Safe Mode?" prompt
    when it finds crash sentinels from a previous run, so they are cleared before launching, and
    an OBS stuck on that prompt (running, websocket closed) is restarted."""
    if port_open(4455):
        return True
    sentinels = "~/Library/Application\\ Support/obs-studio/.sentinel/run_*"
    run(f"if pgrep -xq OBS; then killall OBS; sleep 3; pkill -9 -x OBS; fi; "
        f"rm -f {sentinels}; open -a OBS")
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if port_open(4455):
            return True
        time.sleep(3)
    return False


def open_meeting(link: str) -> None:
    z = parse_zoom(link)
    if z:
        run(f"open {shlex.quote(to_zoommtg(z))}")
    else:
        run(f"open -a 'Google Chrome' {shlex.quote(link)}")


def in_meeting() -> bool:
    """Zoom holds UDP media sockets only while in a meeting (research R4). For the browser
    fallback the daemon instead looks for the meeting window in OBS's window list, because
    Chrome also uses UDP for ordinary browsing."""
    try:
        out = run("lsof -nP -a -c zoom.us -iUDP 2>/dev/null || true")
    except MacError:
        return False
    return len(out.strip().splitlines()) > 1


_ZOOM_TEXTS = """
tell application "System Events"
  if not (exists process "zoom.us") then return "NOZOOM"
  set out to ""
  repeat with w in windows of process "zoom.us"
    set out to out & "W:" & (name of w) & linefeed
    try
      repeat with t in (static texts of w)
        set out to out & "T:" & (value of t) & linefeed
      end repeat
    end try
  end repeat
  return out
end tell
"""

_ENDED = re.compile(r"ended by (the )?host|meeting has ended|has not started|waiting for the host|"
                    r"أنهى المضيف|انتهى الاجتماع|تم إنهاء|لم يبدأ|في انتظار المضيف", re.I)
# Verified: after a removal, rejoining in the app shows "Unable to join this meeting".
_REMOVED = re.compile(r"removed from|unable to join this meeting|تمت إزالتك|تم إخراجك|أزالك|تعذر الانضمام",
                      re.I)
# Any titled Zoom window other than the home window and Settings is the meeting.
_MEETING_WINDOW = re.compile(r"^W:(?!missing value$|Zoom Workplace$|Zoom$|Settings$|الإعدادات$).+$", re.M)
_DROPPED = re.compile(r"reconnecting|connecting|إعادة الاتصال|جارٍ الاتصال|جار الاتصال", re.I)


def classify(texts: str, in_call: bool) -> str:
    """Map Zoom's on-screen texts to: in / ended / removed / dropped / unknown (FR-015)."""
    if in_call:
        return "in"
    if texts.strip() == "NOZOOM":
        return "dropped"
    if _ENDED.search(texts):
        return "ended"
    if _REMOVED.search(texts):
        return "removed"
    if _DROPPED.search(texts):
        return "dropped"
    if not _MEETING_WINDOW.search(texts):
        # Verified: both a host ending the meeting and a removal just close the
        # meeting window with no lasting message. The daemon tells them apart by rejoining.
        return "gone"
    return "unknown"


def zoom_state() -> str:
    in_call = in_meeting()
    if in_call:
        return "in"
    try:
        texts = osascript(_ZOOM_TEXTS)
    except MacError:
        return "unknown"
    return classify(texts, False)



_CLICK_DESC = """
on clickDesc(el, prefixes)
\t-- Walks UI elements level by level: `entire contents` returns nothing for Zoom's windows.
\ttell application "System Events"
\t\ttry
\t\t\tset kids to UI elements of el
\t\ton error
\t\t\treturn ""
\t\tend try
\t\trepeat with k in kids
\t\t\ttry
\t\t\t\tif role of k is "AXButton" then
\t\t\t\t\tset d to (description of k) as text
\t\t\t\t\trepeat with p in prefixes
\t\t\t\t\t\tif d starts with (p as text) then
\t\t\t\t\t\t\tclick k
\t\t\t\t\t\t\treturn d
\t\t\t\t\t\tend if
\t\t\t\t\tend repeat
\t\t\t\tend if
\t\t\tend try
\t\t\tset found to my clickDesc(k, prefixes)
\t\t\tif found is not "" then return found
\t\tend repeat
\tend tell
\treturn ""
end clickDesc
"""


def _zoom_windows_script(body: str) -> str:
    """Run `body` for each Zoom window `w` (with its name `n`); collects the `out` string.
    Zoom's buttons carry no name, only an accessibility description."""
    return _CLICK_DESC + """
tell application "System Events"
	tell process "zoom.us"
		set out to ""
		repeat with w in windows
			set n to ""
			try
				set n to name of w
			end try
""" + body + """
		end repeat
		return out
	end tell
end tell"""


def pass_preview() -> str:
    """On Zoom's pre-join preview: camera off, mic muted, then Join (FR-005). Returns what was
    clicked, "" if no preview was showing."""
    script = _zoom_windows_script("""
			if n is not "" and n is not "Zoom Workplace" and n is not "Zoom" and n is not "Settings" then
				set out to out & my clickDesc(w, {"Video, turn off"}) & ";"
				set out to out & my clickDesc(w, {"Audio, turn off"}) & ";"
				delay 0.5
				set out to out & my clickDesc(w, {"Join"})
			end if""")
    try:
        return osascript(script, timeout=40).strip(";")
    except MacError:
        return ""


def prejoin_prompt() -> str:
    """Zoom prompts that block joining (FR-023): returns "passcode" when a passcode is asked
    (cannot be solved here), "named" after typing ZOOM_NAME into a name prompt, else ""."""
    try:
        texts = osascript(_ZOOM_TEXTS)
    except MacError:
        return ""
    if re.search(r"passcode|meeting password|رمز المرور|كلمة مرور الاجتماع", texts, re.I):
        return "passcode"
    if not re.search(r"your name|اسمك", texts, re.I):
        return ""
    name = cfg.env("ZOOM_NAME", "Guest").replace('"', "")
    script = f"""
tell application "System Events" to tell process "zoom.us"
  repeat with w in windows
    repeat with f in (text fields of w)
      try
        if (value of f as text) is "" then set value of f to "{name}"
      end try
    end repeat
  end repeat
end tell"""
    try:
        osascript(script)
        pass_preview()
        return "named"
    except MacError:
        return ""


def host_name() -> str:
    """Name of the current host from the Participants panel, toggled through its toolbar button
    (an accessibility click: no focus is taken from what the user is doing) (FR-026c)."""
    script = _CLICK_DESC + """
on scan(el, lvl)
  tell application "System Events"
    set out to ""
    try
      set kids to UI elements of el
    on error
      return ""
    end try
    repeat with k in kids
      set label to ""
      try
        set label to (description of k) as text
      end try
      try
        set label to label & " " & ((value of k) as text)
      end try
      if label contains "(Host" or label contains "مضيف" then set out to out & label & linefeed
      if lvl < 12 then set out to out & my scan(k, lvl + 1)
    end repeat
    return out
  end tell
end scan
tell application "System Events"
  tell process "zoom.us"
    set w to (first window whose name is not "Zoom Workplace" and name is not "" and name is not "Settings")
    my clickDesc(w, {"Participants", "open the participants list", "المشاركون"})
    delay 1.5
    set res to ""
    repeat with x in windows
      set res to res & my scan(x, 0)
    end repeat
    my clickDesc(w, {"Participants", "close the participants list", "المشاركون"})
    return res
  end tell
end tell"""
    try:
        out = osascript(script, timeout=60)
    except MacError:
        return ""
    line = next((x for x in out.splitlines() if x.strip() and "me)" not in x and "أنا" not in x), "")
    return re.split(r"\s*\(", line.strip())[0].strip() if line else ""


def leave_meeting() -> None:
    """Leave the Zoom meeting when the recording stops (US3/AC2): Leave, then confirm."""
    script = _zoom_windows_script("""
\t\t\tif n is not "" and n is not "Zoom Workplace" and n is not "Zoom" and n is not "Settings" then
\t\t\t\tset out to out & my clickDesc(w, {"Leave", "End"})
\t\t\tend if""")
    confirm = _zoom_windows_script("""
\t\t\tset out to out & my clickDesc(w, {"Leave Meeting", "Leave meeting", "مغادرة الاجتماع"})""")
    try:
        osascript(script, timeout=40)
        time.sleep(1.5)
        osascript(confirm, timeout=40)
    except MacError:
        pass


def has_meeting_window() -> bool:
    """A meeting, waiting-room or preview window is open (so the link must not be reopened:
    Zoom would ask "Join new meeting?")."""
    try:
        return bool(_MEETING_WINDOW.search(osascript(_ZOOM_TEXTS)))
    except MacError:
        return False


def unminimize_meeting() -> bool:
    """Restore a minimised Zoom meeting window; True if one was restored (FR-021)."""
    script = """
tell application "System Events" to tell process "zoom.us"
  set restored to false
  repeat with w in windows
    if value of attribute "AXMinimized" of w is true then
      set value of attribute "AXMinimized" of w to false
      set restored to true
    end if
  end repeat
  return restored
end tell"""
    try:
        return osascript(script) == "true"
    except MacError:
        return False


def dismiss_zoom_popups() -> None:
    """Close Zoom dialogs over the lecture (FR-021): keep muted when asked to unmute, cancel a
    "Join new meeting?" prompt, close chat/notification pop-ups. Matched by description."""
    script = _zoom_windows_script("""
			set out to out & my clickDesc(w, {"Stay Muted", "Later", "Remind me later", "Not Now", "Cancel", "Dismiss", "Got it", "Continue", "OK", "ابق مكتوماً", "لاحقاً", "ليس الآن", "إلغاء", "فهمت", "متابعة", "حسناً"})""")
    try:
        osascript(script, timeout=40)
    except MacError:
        pass


def set_speaker_view() -> bool:
    """Speaker view keeps the lecturer / shared screen large (FR-021). Menu names in both UI
    languages; confirmed in the dry run."""
    script = """
tell application "System Events" to tell process "zoom.us"
  repeat with m in {"View", "عرض"}
    try
      repeat with itemName in {"Speaker View", "Speaker", "عرض المتحدث", "المتحدث"}
        try
          click menu item itemName of menu 1 of menu bar item m of menu bar 1
          return "ok"
        end try
      end repeat
    end try
  end repeat
  return "none"
end tell"""
    try:
        return osascript(script) == "ok"
    except MacError:
        return False


def ensure_muted() -> str:
    """If Zoom's toolbar says the mic or camera is on, turn it off (FR-005).
    Returns muted / fixed / unknown."""
    script = _zoom_windows_script("""
			if n is not "" and n is not "Zoom Workplace" and n is not "Zoom" and n is not "Settings" then
				set out to out & my clickDesc(w, {"Audio, turn off", "Mute audio", "Video, turn off", "Stop video"})
				set out to out & "|seen"
			end if""")
    try:
        out = osascript(script, timeout=40)
    except MacError:
        return "unknown"
    if "seen" not in out:
        return "unknown"
    return "fixed" if out.replace("|seen", "").strip() else "muted"


def wake_display() -> None:
    """`caffeinate -u` declares user activity, which turns the display on (FR-003)."""
    run("caffeinate -u -t 2")


SLEEP_SHORTCUT = "وضع السكون"  # the user's own toggle; prevents sleep even with the lid closed


def sleep_disabled() -> bool:
    return bool(re.search(r"SleepDisabled\s+1", run("pmset -g")))


def set_sleep_disabled(want: bool) -> bool:
    """Toggle the user's Shortcut only if needed; True when the state is as wanted (FR-017)."""
    if sleep_disabled() == want:
        return True
    run(f"shortcuts run {shlex.quote(SLEEP_SHORTCUT)}", timeout=30)
    time.sleep(2)
    return sleep_disabled() == want


def quit_recording_apps() -> None:
    """Quit OBS and Zoom only (FR-030): their own Quit menu item via Accessibility (a clean
    quit, so OBS leaves no crash sentinel); a plain kill only if that did not work."""
    # OBS's UI may be Arabic on this Mac, so its item name is a guess; the kill below covers it.
    for proc, item in (("OBS", "Quit OBS"), ("zoom.us", "Quit Zoom Workplace")):
        script = f"""
tell application "System Events"
  if exists process "{proc}" then
    tell process "{proc}"
      click menu item "{item}" of menu 1 of menu bar item 2 of menu bar 1
    end tell
  end if
end tell"""
        try:
            osascript(script)
        except MacError:
            pass
    time.sleep(5)
    try:
        run("pgrep -xq OBS && killall OBS; pgrep -xq zoom.us && killall zoom.us; true")
    except MacError:
        pass


def output_volume() -> tuple[int, bool]:
    out = osascript('set v to get volume settings\nreturn (output volume of v as text) & "," & '
                    '(output muted of v as text)')
    vol, muted = out.split(",")
    return int(vol), muted.strip() == "true"


def set_output_volume(volume: int, muted: bool) -> None:
    osascript(f"set volume output volume {int(volume)} {'with' if muted else 'without'} output muted")


def focus(on: bool) -> bool:
    """Run the user's 'CR Focus On/Off' Shortcut (research R4b)."""
    name = "CR Focus On" if on else "CR Focus Off"
    try:
        run(f"shortcuts run {shlex.quote(name)}", timeout=20)
        return True
    except MacError:
        return False


# --- files (FR-009) ---

def list_dir(path: str) -> set[str]:
    out = run(f"ls -1 {shlex.quote(path)} 2>/dev/null || true")
    return set(out.split("\n")) - {""}


def recent_recordings(folder: str, since_epoch: float) -> list[str]:
    """MKV files in the record folder written since the recording started, oldest first."""
    # find, not a shell glob: the Mac's zsh aborts on a pattern with no matches.
    q = shlex.quote(folder)
    out = run(f"find {q} -maxdepth 1 -type f \\( -name '*.mkv' -o -name '*.mp4' -o -name '*.mov' \\) "
              f"-exec stat -f '%m\t%N' {{}} + 2>/dev/null; true")
    files = []
    for line in out.splitlines():
        mtime, _, path = line.partition("\t")
        if path and int(mtime) >= since_epoch:
            files.append((int(mtime), path))
    return [path for _, path in sorted(files)]


def rename(src: str, dst: str) -> None:
    run(f"mv -n {shlex.quote(src)} {shlex.quote(dst)}")


def pull(mac_path: str, local_path: Path) -> Path:
    """Copy one file from the Mac; streams over SSH so Arabic names and spaces need no escaping
    on the remote rsync. Verifies the size matches."""
    local_path.parent.mkdir(parents=True, exist_ok=True)
    q = shlex.quote(mac_path)
    size = int(run(f"stat -f %z {q}").strip())
    if local_path.exists() and local_path.stat().st_size == size:
        return local_path  # already copied, e.g. by hand after a slow night (FR-009)
    tmp = local_path.with_suffix(local_path.suffix + ".part")
    with open(tmp, "wb") as f:
        p = subprocess.run(_ssh_base() + [f"cat {q}"], stdout=f, stderr=subprocess.PIPE,
                           timeout=3600)
    if p.returncode != 0 or tmp.stat().st_size != size:
        tmp.unlink(missing_ok=True)
        raise MacError(p.stderr.decode().strip() or "size mismatch")
    tmp.replace(local_path)
    return local_path
