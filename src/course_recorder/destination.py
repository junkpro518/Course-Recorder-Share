"""Where finished recordings are kept (feature 009): a folder on the recording machine, any
rclone remote, or the NAS over SFTP.

Callers ask "store this file" and never ask "is there a NAS?". Every store is verified by size
before it is reported as done, a name already taken is never overwritten, and a failure returns
False (the file stays where it is) instead of raising into the recording path. Cloud logins live in
rclone's own configuration on the recording machine; nothing here asks for, stores or logs them.
"""

import json
import logging
import re
import shlex
from pathlib import Path

from . import config as cfg
from . import helper
from .helper import HelperError
from .store import unique_name

log = logging.getLogger(__name__)

KINDS = ("local", "rclone", "nas")
_LABELS = {"local": "المجلد على جهاز التسجيل", "rclone": "التخزين السحابي", "nas": "الـ NAS"}
_REMOTE_OK = re.compile(r"^[A-Za-z0-9_.-]+:[A-Za-z0-9_ ./@+\-\u0600-\u06FF]*$")


def _setting() -> str:
    return cfg.env("RECORDING_DESTINATION").strip().lower()


def kind() -> str:
    """The effective destination: the setting, else `nas` for an existing NAS install, else `local`."""
    if _setting() in KINDS:
        return _setting()
    return "nas" if cfg.env("NAS_SSH") and cfg.env("NAS_DIR") else "local"


def label() -> str:
    return _LABELS[kind()]


def keep_local() -> bool:
    """Keep the copy on the recording machine after a verified store? Never deletes when the
    recording machine IS the destination; an existing NAS install keeps its present behaviour."""
    k, v = kind(), cfg.env("KEEP_LOCAL_COPY").strip().lower()
    if k == "local" or v == "keep":
        return True
    if v == "delete":
        return False
    return k != "nas"


# --- paths on the recording machine --------------------------------------------------------

def _local_dir() -> str:
    return cfg.env("LOCAL_DIR").strip() or cfg.LOCAL_DIR_DEFAULT


def _lp(*parts: str) -> str:
    """A shell word for `<LOCAL_DIR>/<parts>` on the recording machine; `~/` expands there."""
    base = _local_dir().rstrip("/")
    tail = "/".join(p.strip("/") for p in parts if p)
    full = base + ("/" + tail if tail else "")
    if full.startswith("~/"):
        return '"$HOME"/' + shlex.quote(full[2:])
    return shlex.quote(full)


def _remote() -> str:
    return cfg.env("RCLONE_REMOTE").strip()


def _rc(rel: str = "") -> str:
    """The rclone path for `rel`, quoted for the shell."""
    r = _remote()
    base = r if r.endswith(":") else r.rstrip("/") + "/"
    return shlex.quote(base + rel.strip("/")) if rel else shlex.quote(r.rstrip("/") if not r.endswith(":") else r)


def _rclone_ready() -> bool:
    return bool(_REMOTE_OK.match(_remote()))


def _split(rel: str) -> tuple[str, str]:
    sub, _, leaf = rel.rpartition("/")
    return sub, leaf


# --- listing -------------------------------------------------------------------------------

def names(folder: str = "") -> dict[str, int]:
    """{file name: size} already at the destination folder; {} when the folder does not exist yet.
    Raises HelperError when the destination cannot be read, so nothing is saved blind."""
    k = kind()
    if k == "nas":
        return helper.nas_names(folder)
    if k == "local":
        out = helper.run(f"find {_lp(folder)} -maxdepth 1 -type f -printf '%f\\t%s\\n' 2>/dev/null; true")
        return {n: int(s) for n, _, s in (ln.rpartition("\t") for ln in out.splitlines()) if n and s.isdigit()}
    if not _rclone_ready():
        raise HelperError("RCLONE_REMOTE is not set correctly")
    try:
        out = helper.run(f"rclone lsjson --files-only {_rc(folder)}", timeout=300)
    except HelperError as e:
        if "directory not found" in str(e).lower() or "(3)" in str(e):
            return {}
        raise
    return {i["Name"]: int(i["Size"]) for i in json.loads(out or "[]")}


# --- store ---------------------------------------------------------------------------------

def _move_local(path: str, rel: str) -> bool:
    dst = _lp(rel)
    cmd = (f'src={shlex.quote(path)}; dst={dst}; mkdir -p "$(dirname "$dst")" && [ ! -e "$dst" ] '
           '&& s=$(stat -c %s "$src") && mv -n "$src" "$dst" && [ "$(stat -c %s "$dst")" = "$s" ]')
    try:
        helper.run(cmd, timeout=7200)
    except Exception as e:
        log.warning("local store: %s", type(e).__name__)
        return False
    return True


def store_remote(path: str, rel: str) -> bool:
    """The file is on the recording machine at `path`; store it as `rel` (may be `folder/file`).
    True only after the destination size matches."""
    k = kind()
    try:
        if k == "nas":
            return helper.archive_remote(path, rel)
        if k == "local":
            return _move_local(path, rel)
        if not _rclone_ready():
            return False
        sub, leaf = _split(rel)
        size = int(helper.run(f"stat -c %s {shlex.quote(path)}").strip())
        helper.run(f"nice -n 19 rclone copyto --ignore-existing {shlex.quote(path)} {_rc(rel)}", timeout=7200)
        return names(sub).get(leaf) == size
    except Exception as e:
        log.warning("store %s: %s", k, type(e).__name__)
        return False


def store_local(local_file: Path, rel: str) -> bool:
    """The file is on the coordinating server; store it through the recording machine."""
    k = kind()
    try:
        if k == "local":
            return local_file.exists() and local_file.stat().st_size > 0  # already kept in `recordings/`
        if not helper.available():
            return False
        if k == "nas":
            return helper.archive(local_file, rel)
        if not _rclone_ready():
            return False
        sub, leaf = _split(rel)
        size = local_file.stat().st_size
        taken = names(sub).get(leaf)
        if taken is not None:  # a retry of a finished upload is fine; a different file is never replaced
            return taken == size
        with open(local_file, "rb") as f:
            helper.run(f"nice -n 19 rclone rcat {_rc(rel)}", timeout=7200, stdin=f)
        return names(sub).get(leaf) == size
    except Exception as e:
        log.warning("store %s: %s", k, type(e).__name__)
        return False


def keep_remote(path: str, rel: str) -> bool:
    """Keep the verified file in the local folder on the recording machine (the person chose to keep
    the copy); never overwrites, a taken name gets a number."""
    sub, leaf = _split(rel)
    try:
        taken = set(helper.run(f"find {_lp(sub)} -maxdepth 1 -type f -printf '%f\\n' 2>/dev/null; true").split("\n"))
    except Exception:
        return False
    stem, dot, ext = leaf.rpartition(".")
    name = unique_name(stem or leaf, f".{ext}" if dot else "", taken)
    return _move_local(path, f"{sub}/{name}" if sub else name)


# --- readiness -----------------------------------------------------------------------------

def check() -> tuple[bool, str]:
    """(ready, what is missing) for the setup check; never contains a link, an address or a credential."""
    if _setting() and _setting() not in KINDS:
        return False, "قيمة RECORDING_DESTINATION غلط: استخدم local أو rclone أو nas"
    k = kind()
    if k == "nas":
        ok = bool(cfg.env("NAS_SSH") and cfg.env("NAS_DIR"))
        return ok, "" if ok else "NAS_SSH و NAS_DIR ناقصين في .env"
    try:
        if k == "local":
            helper.run(f"mkdir -p {_lp()} && test -w {_lp()}")
            return True, ""
        if not _remote():
            return False, "RCLONE_REMOTE ناقص في .env"
        if not _rclone_ready():
            return False, "RCLONE_REMOTE شكله غلط، لازم يكون اسم:مجلد مثل gdrive:Courses"
        try:
            helper.run("command -v rclone")
        except HelperError:
            return False, "برنامج rclone مو مثبّت على جهاز التسجيل"
        try:
            names("")
        except HelperError:
            return False, "ما قدرت أوصل لتخزين rclone، تأكد من الإعداد بأمر rclone config"
        return True, ""
    except Exception as e:
        log.warning("destination check: %s", type(e).__name__)
        return False, "جهاز التسجيل ما رد أو ما قدرت أكتب في مجلد الحفظ"
