"""HelpServer control (feature 003): the primary recorder, driven from the VPS over `ssh recorder`.

A virtual screen (Xvfb :99) shows a full Chromium on a private profile; the meeting plays into a
private null sink and ffmpeg records the screen plus that sink. Chromium starts on about:blank and
the meeting link is sent through DevTools (webjoin, target "helper"), so it never appears on a
command line, in a file, or in a log (FR-012).
"""

import shlex
import subprocess
from pathlib import Path
from urllib.parse import quote

from . import config as cfg

DISPLAY = ":99"
SIZE = "1920x1080"
PORT = 9334
PROFILE = "/tmp/cr-helper-profile"
SINK = "cr_meeting"  # the meeting's sound; recorded
SILENCE = "cr_silence"  # a silent default input, so the web client can join audio muted
_ENV = "export XDG_RUNTIME_DIR=/run/user/1000; "
# Browser and screen are tracked by pid files: matching them by name (pkill -f) would also
# match, and kill, the very SSH shell that runs the command.
_PIDS = f"~/{cfg.HELPER_DIR}/.pids"
_KILL = (f"[ -f {_PIDS} ] && kill $(cat {_PIDS}) 2>/dev/null; rm -f {_PIDS}; sleep 1; "
         f"rm -rf {PROFILE}; ")
# Xvfb's lock names the display's owner; ours is in .pids (other projects share HelpServer)
_LOCK = f"/tmp/.X{DISPLAY.lstrip(':')}-lock"
# The user's sign-in browser (feature 008, `hs-screen`) shares the screen; its owner is not "taken"
# because a course or sequence closes it first (`start`).
_OWNER = f"\"$(tr -d ' ' < {_LOCK})\""
_SCREEN_TAKEN = (f"[ -e {_LOCK} ] && ! grep -qxF {_OWNER} {_PIDS} 2>/dev/null "
                 f"&& ! grep -qxF {_OWNER} {cfg.HELPER_SIGNIN_PIDS} 2>/dev/null")


class HelperError(RuntimeError):
    pass


def ssh_base() -> list[str]:
    # keep-alive: a copy over a dead link ends in about a minute instead of hanging (feature 005)
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=4", cfg.HELPER_SSH]


def run(cmd: str, timeout: int = 60, stdin=None) -> str:
    p = subprocess.run(ssh_base() + [_ENV + cmd], stdin=stdin, capture_output=True, timeout=timeout)
    if p.returncode != 0:
        err = p.stderr.decode(errors="replace").strip()[:200]
        raise HelperError(f"helper command failed ({p.returncode}): {err}")
    return p.stdout.decode(errors="replace")


def available() -> bool:
    """HelpServer's own check (its rule: before every use, 5-second limit)."""
    try:
        return subprocess.run([str(cfg.HELPER_AVAILABLE)], timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _dir(course_id: str = "") -> str:
    return f"~/{cfg.HELPER_DIR}" + (f"/{course_id}" if course_id else "")


def ready() -> tuple[bool, str]:
    """(ready, reason) per FR-011e: answers, not recording, enough disk and memory."""
    if not available():
        return False, "offline"
    try:
        out = run("df -BG --output=avail ~ | tail -1; free -m | awk '/^Mem/{print $7}'; "
                  f"for f in {_dir()}/*/ffmpeg.pid; do [ -f \"$f\" ] && kill -0 $(cat \"$f\") 2>/dev/null && echo BUSY; done; "
                  f"{_SCREEN_TAKEN} && echo DISPLAY; true")
    except (HelperError, subprocess.TimeoutExpired):
        return False, "offline"
    lines = out.split()
    if "BUSY" in lines:
        return False, "busy"
    if "DISPLAY" in lines:
        return False, "display"
    disk_gb, mem_gb = float(lines[0].rstrip("G")), int(lines[1]) / 1024
    if disk_gb < cfg.HELPER_MIN_FREE_GB:
        return False, "disk"
    if mem_gb < cfg.HELPER_MIN_MEM_GB:
        return False, "memory"
    return True, ""


def close_signin() -> bool:
    """Close the sign-in browser the user may have open (feature 008, FR-007) with HelpServer's own
    tool (it only touches its own processes). True when one was open; the saved sign-in stays."""
    t, pids = cfg.HELPER_SIGNIN_TOOL, cfg.HELPER_SIGNIN_PIDS
    out = run(f"[ -f {pids} ] && kill -0 $(head -1 {pids}) 2>/dev/null && echo OPEN; "
              f"{t} stop >/dev/null 2>&1; true")
    return "OPEN" in out


def open_signin(minutes: int) -> str:
    """Start the user's sign-in browser (HelpServer's tool, unchanged). Whole minutes only."""
    return run(f"{cfg.HELPER_SIGNIN_TOOL} start --minutes {int(minutes)}", timeout=40)


def forget_signin() -> bool:
    """Remove the saved sign-in on HelpServer; only when the user asks (FR-005). True when it existed."""
    prof = cfg.HELPER_SIGNIN_PROFILE
    if not prof.endswith("/hs-screen-profile"):  # never an `rm -rf` on anything else
        raise HelperError("unexpected sign-in profile path")
    close_signin()
    return "GONE" in run(f"[ -d {prof} ] && rm -rf {prof} && echo GONE; true")


def start(persistent: bool = False) -> bool:
    """Virtual screen, audio sinks and a full Chromium that presents as an ordinary computer
    (FR-005a): Riyadh time, normal screen size, English page language (the page scripts read English labels); DevTools on localhost only.
    A course uses a private profile that is wiped; a web-video sequence (`persistent`) uses the
    profile the user signed in with, which is never wiped (feature 008). The sign-in browser is closed
    first, so a course or sequence never waits for it. Returns whether one was closed."""
    closed = close_signin()
    profile = cfg.HELPER_SIGNIN_PROFILE if persistent else PROFILE
    # a killed browser leaves its lock files; ours is already stopped by _KILL
    unlock = (f"rm -f {profile}/SingletonLock {profile}/SingletonCookie {profile}/SingletonSocket; "
              if persistent else "")
    run(f"mkdir -p {_dir()} && chmod 700 {_dir()}; "
        + _KILL + unlock +
        # a screen killed hard leaves a stale lock; only a dead owner's lock is cleared
        f"[ -e {_LOCK} ] && ! kill -0 $(tr -d ' ' < {_LOCK}) 2>/dev/null && rm -f {_LOCK}; "
        f"if [ -e {_LOCK} ]; then echo 'screen {DISPLAY} is taken' >&2; exit 1; fi; "
        f"(nohup Xvfb {DISPLAY} -screen 0 {SIZE}x24 -nolisten tcp >/dev/null 2>&1 & echo $! >> {_PIDS}); "
        f"pactl list short sinks | grep -q '{SINK}' || pactl load-module module-null-sink sink_name={SINK} >/dev/null; "
        f"pactl list short sinks | grep -q '{SILENCE}' || pactl load-module module-null-sink sink_name={SILENCE} >/dev/null; "
        "sleep 1; "
        f"(DISPLAY={DISPLAY} TZ=Asia/Riyadh LANG=en_US.UTF-8 PULSE_SINK={SINK} PULSE_SOURCE={SILENCE}.monitor "
        # --test-type hides the "unsupported command-line flag" bar that --no-sandbox puts over
        # the lecture
        f"nohup chromium --no-sandbox --test-type --user-data-dir={profile} --remote-debugging-port={PORT} "
        "--remote-debugging-address=127.0.0.1 --no-first-run --no-default-browser-check "
        "--autoplay-policy=no-user-gesture-required --use-fake-ui-for-media-stream "
        f"--window-size={SIZE.replace('x', ',')} --window-position=0,0 --start-fullscreen --lang=en-US "
        "--disable-blink-features=AutomationControlled --disable-features=Translate "
        "--hide-crash-restore-bubble "
        # no window manager on the virtual screen: Chromium would think the window is hidden
        # and freeze the page
        "--disable-backgrounding-occluded-windows --disable-renderer-backgrounding "
        "--disable-background-timer-throttling "
        f"about:blank >/dev/null 2>&1 & echo $! >> {_PIDS})")
    return closed


def record(course_id: str, draw_mouse: bool = True) -> str:
    """Start ffmpeg on the next recording run of this course, cut into 10-minute pieces
    `part-<run>-NNN.mkv` (feature 005). ffmpeg adds each piece to `run-<run>.csv` once it is
    closed; a keyframe is forced on every cut so the pieces join without re-encoding.
    Returns the run's piece pattern on HelpServer."""
    d = _dir(course_id)
    out = run(f"mkdir -p {d} && cd {d} && r=$(($(ls run-*.csv 2>/dev/null | wc -l)+1)); "
              "touch run-$r.csv; "
              f"(nohup ffmpeg -nostdin -loglevel error -f x11grab -framerate 15 -video_size {SIZE} "
              f"{'' if draw_mouse else '-draw_mouse 0 '}-i {DISPLAY} -f pulse -i {SINK}.monitor -c:v libx264 -preset veryfast -crf 28 "
              "-pix_fmt yuv420p -c:a aac -b:a 128k "
              f"-force_key_frames 'expr:gte(t,n_forced*{cfg.PIECE_SECONDS})' "
              f"-f segment -segment_time {cfg.PIECE_SECONDS} -reset_timestamps 1 "
              "-segment_format matroska -segment_list run-$r.csv -segment_list_type csv "
              "part-$r-%03d.mkv > ffmpeg.log 2>&1 & echo $! > ffmpeg.pid); "
              "echo $PWD/part-$r-%03d.mkv")
    return out.strip()


def recording(course_id: str) -> bool:
    """Whether ffmpeg runs; raises when HelpServer does not answer, so a dropped link is never
    taken for a stopped recording."""
    out = run(f"kill -0 $(cat {_dir(course_id)}/ffmpeg.pid) 2>/dev/null && echo yes || echo no", timeout=20)
    return out.strip() == "yes"


def stop(course_id: str) -> None:
    """SIGINT lets ffmpeg write a clean file; wait up to 20 s."""
    run(f"p=$(cat {_dir(course_id)}/ffmpeg.pid 2>/dev/null) && kill -INT $p 2>/dev/null; "
        "for i in $(seq 20); do kill -0 $p 2>/dev/null || break; sleep 1; done; true", timeout=40)


def parts(course_id: str) -> list[str]:
    out = run(f"ls -1 {_dir(course_id)}/part-*.mkv 2>/dev/null | sort -V; true")
    return [line for line in out.splitlines() if line.strip()]


def closed(course_id: str) -> list[str]:
    """Closed pieces still on HelpServer, in recording order (the list files name them)."""
    out = run(f"cd {_dir(course_id)} 2>/dev/null && for f in $(cut -d, -f1 run-*.csv 2>/dev/null); "
              'do [ -f "$f" ] && echo "$PWD/$f"; done | sort -V; true')
    return [line for line in out.splitlines() if line.strip()]


def remove(path: str) -> None:
    run(f"rm -f {shlex.quote(path)}")


def start_pull(path: str, local_path: Path) -> subprocess.Popen:
    """Copy one piece in the background, so the daemon loop never waits on it (feature 005)."""
    local_path.parent.mkdir(parents=True, exist_ok=True)
    with open(local_path.with_suffix(local_path.suffix + ".part"), "wb") as f:
        return subprocess.Popen(ssh_base() + [f"cat {shlex.quote(path)}"], stdout=f,
                                stderr=subprocess.DEVNULL)


def finish_pull(proc: subprocess.Popen, path: str, local_path: Path) -> Path | None:
    """None while the copy runs; the size must match, as in pull()."""
    if proc.poll() is None:
        return None
    tmp = local_path.with_suffix(local_path.suffix + ".part")
    size = int(run(f"stat -c %s {shlex.quote(path)}").strip())
    if proc.returncode != 0 or tmp.stat().st_size != size:
        tmp.unlink(missing_ok=True)
        raise HelperError("piece copy failed or size mismatch")
    tmp.rename(local_path)
    return local_path


def pull(path: str, local_path: Path) -> Path:
    """Copy one part to the VPS over SSH; the size must match."""
    local_path.parent.mkdir(parents=True, exist_ok=True)
    q = shlex.quote(path)
    size = int(run(f"stat -c %s {q}").strip())
    tmp = local_path.with_suffix(local_path.suffix + ".part")
    with open(tmp, "wb") as f:
        p = subprocess.run(ssh_base() + [f"cat {q}"], stdout=f, stderr=subprocess.PIPE, timeout=3600)
    if p.returncode != 0 or tmp.stat().st_size != size:
        tmp.unlink(missing_ok=True)
        raise HelperError("pull failed or size mismatch")
    tmp.rename(local_path)
    return local_path


def delete(course_id: str) -> None:
    run(f"rm -rf {_dir(course_id)}")


def cleanup() -> None:
    """Leave HelpServer clean after a course (FR-011d)."""
    run(_KILL +
        f"for m in $(pactl list short modules | grep -E 'sink_name=({SINK}|{SILENCE})' | cut -f1); "
        "do pactl unload-module $m; done; true")


def archive(local_file: Path, name: str) -> bool:
    """Stream a saved recording to the NAS through HelpServer's limited NAS key (R10); nothing
    is stored on HelpServer's disk. The key allows SFTP only, and sftp cannot upload a pipe, so
    curl's SFTP client reads the file from stdin; the NAS listing must then show the same size.
    `name` may be `<folder>/<file>` (feature 008): the folder is created on the NAS when missing.
    False when the NAS is not configured or the copy failed."""
    nas, nas_dir = cfg.env("NAS_SSH"), cfg.env("NAS_DIR")
    if not nas or not nas_dir:
        return False
    folder = f"sftp://{nas}{quote(nas_dir.rstrip('/') + '/')}"
    sub, _, leaf = name.rpartition("/")
    key = f"~/.ssh/{cfg.NAS_KEY}"
    curl = f"curl -sS --fail --connect-timeout 8 --key {key} --pubkey {key}.pub"
    try:
        with open(local_file, "rb") as f:
            run(f"{curl} --ftp-create-dirs -T - {shlex.quote(folder + quote(name))}", timeout=7200, stdin=f)
        listing = run(f"{curl} {shlex.quote(folder + (quote(sub) + '/' if sub else ''))}")
    except (HelperError, subprocess.TimeoutExpired, OSError):
        return False
    size = str(local_file.stat().st_size)
    return any(line.endswith(" " + leaf) and line.split()[4] == size
               for line in listing.splitlines())


def exec_args(args: list[str], timeout: int = 3600) -> subprocess.CompletedProcess:
    """Run a command line ON HelpServer at the lowest priority (a recording may be running there)
    and return stdout/stderr as text. Used for the quality check of a clip that stays there."""
    cmd = "nice -n 19 ionice -c3 " + shlex.join(args)
    return subprocess.run(ssh_base() + [_ENV + cmd], capture_output=True, text=True, timeout=timeout)


def _nas_curl() -> tuple[str, str]:
    nas, nas_dir = cfg.env("NAS_SSH"), cfg.env("NAS_DIR")
    key = f"~/.ssh/{cfg.NAS_KEY}"
    curl = f"curl -sS --fail --connect-timeout 8 --key {key} --pubkey {key}.pub"
    return curl, f"sftp://{nas}{quote(nas_dir.rstrip('/') + '/')}"


def nas_names(folder: str = "") -> dict[str, int]:
    """{file name: size} of a NAS folder, read through HelpServer. {} when the folder is missing."""
    if not cfg.env("NAS_SSH") or not cfg.env("NAS_DIR"):
        raise HelperError("NAS is not configured")
    curl, base = _nas_curl()
    url = base + (quote(folder) + "/" if folder else "")
    try:
        out = run(f"{curl} {shlex.quote(url)}")
    except HelperError:
        return {}
    return {" ".join(p[8:]): int(p[4]) for p in (line.split() for line in out.splitlines()) if len(p) >= 9}


def join_remote(segments: list[str], out: str) -> None:
    """Join a clip's pieces ON HelpServer, losslessly, into `out` (an absolute path there)."""
    if len(segments) == 1:
        run(f"nice -n 19 ffmpeg -y -loglevel error -i {shlex.quote(segments[0])} -c copy {shlex.quote(out)}",
            timeout=7200)
        return
    lst = out + ".txt"
    body = "".join(f"file '{s}'\n" for s in segments)
    run(f"printf %b {shlex.quote(body)} > {shlex.quote(lst)} && nice -n 19 ffmpeg -y -loglevel error "
        f"-f concat -safe 0 -i {shlex.quote(lst)} -c copy {shlex.quote(out)}; rm -f {shlex.quote(lst)}",
        timeout=7200)


def archive_remote(path: str, name: str) -> bool:
    """Copy a file that is on HelpServer to the NAS from there (nothing passes the VPS); the NAS
    listing must show the same size. `name` may be `<folder>/<file>`. False on any failure."""
    if not cfg.env("NAS_SSH") or not cfg.env("NAS_DIR"):
        return False
    curl, base = _nas_curl()
    sub, _, leaf = name.rpartition("/")
    q = shlex.quote(path)
    try:
        size = run(f"stat -c %s {q}").strip()
        run(f"{curl} --ftp-create-dirs -T {q} {shlex.quote(base + quote(name))}", timeout=7200)
        listing = run(f"{curl} {shlex.quote(base + (quote(sub) + '/' if sub else ''))}")
    except (HelperError, subprocess.TimeoutExpired, OSError):
        return False
    return any(line.endswith(" " + leaf) and line.split()[4] == size for line in listing.splitlines())
