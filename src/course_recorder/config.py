"""Settings from `.env` plus the fixed timing rules from the spec."""

import os
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
DATA_FILE = ROOT / "data" / "courses.json"
RECORDINGS_DIR = ROOT / "recordings"
TZ = ZoneInfo("Asia/Riyadh")

# Step offsets relative to the course start (spec FR-003, FR-005, FR-006, FR-008).
CHECK_BEFORE = timedelta(minutes=20)
OPEN_BEFORE = timedelta(minutes=10)
RECORD_BEFORE = timedelta(minutes=5)
CHECK_RETRY = timedelta(minutes=2)
FIRST_ASK_AFTER = timedelta(minutes=60)
ASK_EVERY = timedelta(minutes=10)
HEALTH_EVERY = timedelta(minutes=5)
ADMIT_UNTIL_AFTER_START = timedelta(minutes=10)  # FR-019
REJOIN_GIVE_UP = timedelta(minutes=5)  # FR-015
YOUTUBE_PLAY_WITHIN = timedelta(minutes=2)  # spec 003 FR-015: the stream must play this soon, else the Mac

# Reminder-bot intake (feature 002).
SYNC_EVERY = timedelta(minutes=2)
SYNC_WINDOW = timedelta(days=7)
LINK_ASKS = (timedelta(minutes=60), timedelta(minutes=25))
LINK_MISSING_ALERT = timedelta(minutes=10)
LINK_ACCEPT_AFTER_START = timedelta(minutes=10)
SYNC_FAILURE_ALERT = timedelta(minutes=30)
COURSES_CATEGORY = "الدورات"

MIN_FREE_GB = 5
MAC_RECORD_DIR = "~/Movies/CourseRecorder"
ZOOM_BUNDLE = "us.zoom.xos"
CHROME_BUNDLE = "com.google.Chrome"

# Where a saved recording can be copied (FR-031): button key -> (Arabic label, folder).
DESTINATIONS = {  # "where should I keep it?" buttons: key -> (label, folder); edit to taste
    "courses": ("الدورات", Path.home() / "Documents/Courses"),
    "personal": ("الشخصي", Path.home() / "Documents/Personal"),
}
DEST_REASK_AFTER = timedelta(hours=24)

# Feature 009: where finished recordings are kept. Folder on the recording machine used by
# `local` and by a kept copy; the rest is chosen in `.env` (see `destination.py`).
LOCAL_DIR_DEFAULT = "~/Recordings"

# Feature 003: HelpServer records, the Mac is the fallback. The HelpServer dry run passed on
# (constitution V), so new courses go to HelpServer.
DEFAULT_RECORDER = "server"
# Webex (feature 004) joins through the browser on both machines; True once its dry run passes.
WEBEX_TESTED = False
HELPER_SSH = "recorder"
HELPER_AVAILABLE = Path.home() / "Documents/Proj/HelpServer/scripts/available.sh"
HELPER_DIR = "course-recorder"  # under HelpServer's home; parts leave right after the course
HELPER_MIN_FREE_GB, HELPER_MIN_MEM_GB = 5, 1.5
TAKEOVER_SILENCE = timedelta(minutes=3)  # FR-004a
COVER_SLACK = timedelta(minutes=2)  # FR-004f: HelpServer's pieces end this close to the stop = whole course
HELPER_OPEN_RETRY = 15  # seconds before the second join try on HelpServer
# Feature 005: HelpServer records in 10-minute pieces that leave its old disk during the course.
PIECE_SECONDS = 600
PIECE_COPY_ALERT = timedelta(minutes=30)  # pieces waiting this long → one alert
NAS_KEY = "id_ed25519_nas_recorder"  # on HelpServer; SFTP only
ARCHIVE_RETRY, ARCHIVE_GIVE_UP = timedelta(minutes=30), timedelta(hours=24)

# Feature 007: record web videos one after another (spec FR-004, FR-008, FR-010).
SEQUENCES_FILE = ROOT / "data" / "sequences.json"
WEB_STALL = 90  # seconds without progress → the clip failed
WEB_END_MARGIN = 60  # seconds (or 5 %) past the video's length → the clip is cut
WEB_END_MARGIN_PCT = 0.05
WEB_SIGNIN_REMIND = timedelta(minutes=30)  # sign-in wait never gives up; it reminds
WEB_PROFILE = "~/.cr-web-profile"  # the Mac's Chrome profile that keeps the user's sign-ins
WEB_COURSE_GUARD = timedelta(minutes=20)  # FR-013: no new clip when a course needs the recorder
BLACK_S, FREEZE_S, LEN_TOL_S, LEN_TOL_PCT, BAD_FRACTION = 2, 2, 2, 0.01, 0.10
WEB_AUTOPLAY_WAIT = 15  # seconds a page may take to move to its next video by itself
# Feature 008: the sign-in the user makes on HelpServer's screen (HelpServer's own `hs-screen` tool;
# called, never edited). `$HOME` expands on HelpServer, not here.
HELPER_SIGNIN_TOOL = "$HOME/.local/bin/hs-screen"
HELPER_SIGNIN_PROFILE = "$HOME/.local/share/hs-screen-profile"  # the saved sign-in
HELPER_SIGNIN_PIDS = "$HOME/.hs-screen/pids"  # first line: the virtual screen's pid
SIGNIN_GUARD_MIN = 60  # no sign-in browser when a HelpServer course is this close (FR-008)
WEB_STOP_SLACK_S = 30  # the file may run this much past the video: the site autoplays the next lesson and the stop lags; length check only
WEB_TAIL_S = 4  # the recorder stops a little after the video ends: a still last frame this long is normal


def mac_record_dir() -> str:
    return MAC_RECORD_DIR.replace("~", "/Users/" + env("MAC_USER", "macuser"))


def load_env(path: Path = ROOT / ".env") -> None:
    """Load KEY=VALUE lines into os.environ without overriding what is already set."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)
