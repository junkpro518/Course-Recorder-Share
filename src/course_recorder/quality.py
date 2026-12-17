"""Quality gate for a recorded web video (feature 007, FR-008, research R5).

`check` never edits or deletes the file: a failed check keeps it and says what is wrong, in Arabic.
"""

import json
import re
import subprocess
from pathlib import Path

from . import config as cfg

MIN_HEIGHT = 720
SILENCE_DB = -50  # a track whose loudest sample is quieter than this is silent


def _run(args: list[str], timeout: int = 3600) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def _probe(path: Path, run=_run) -> dict:
    p = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)])
    return json.loads(p.stdout) if p.returncode == 0 and p.stdout.strip() else {}


def _covered(stderr: str, key: str, total: float) -> float:
    """Seconds covered by `<key>_start/_end/_duration` lines of a detect filter."""
    secs = sum(float(m) for m in re.findall(rf"{key}_duration:\s*([\d.]+)", stderr))
    # a stretch that runs to the end of the file has a start but no end line
    starts = len(re.findall(rf"{key}_start", stderr))
    ends = len(re.findall(rf"{key}_end", stderr))
    if starts > ends:
        last = [float(m) for m in re.findall(rf"{key}_start:\s*([\d.]+)", stderr)][-1]
        secs += max(0.0, total - last)
    return secs


def _frozen(stderr: str, total: float, head: float, tail: float, key: str = "freeze") -> float:
    """Seconds frozen (or silent: `key="silence"`), not counting the first `head` seconds (the
    recorder starts a little before play is pressed) nor the last `tail` seconds (it stops a little
    after the video ends)."""
    starts = [float(m) for m in re.findall(rf"{key}_start:\s*([\d.]+)", stderr)]
    ends = [float(m) for m in re.findall(rf"{key}_end:\s*([\d.]+)", stderr)]
    ends += [total] * (len(starts) - len(ends))  # a stretch that runs to the end has no end line
    stop = total - tail
    return sum(max(0.0, min(e, stop) - max(s, head)) for s, e in zip(starts, ends))


def check(path: Path, expected_s: float | None, source_height: int | None = None,
          lead_s: float = 0.0, run=_run) -> dict:
    """{ok, problems[], measures}. `expected_s` is the video's own length (None: not known);
    `source_height` the page video's height, so a small source is not blamed (None: 720 is the bar);
    `lead_s` how long the recorder ran before play (that head of the file may be still, and the
    file may be that much longer than the video). `run` runs ffprobe/ffmpeg: by default here; on
    HelpServer for a file that stays there (then `path` is the file's path over there)."""
    path = Path(path)
    problems: list[str] = []
    info = _probe(path, run)
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    try:
        duration = float(info.get("format", {}).get("duration", 0))
    except (TypeError, ValueError):
        duration = 0.0
    measures: dict = {"duration_s": duration}
    if not video or duration <= 0:
        return {"ok": False, "problems": ["الملف ما ينقرأ أو ما فيه صورة"], "measures": measures}

    if expected_s:
        # never shorter than the video; longer only by the recorder's start and stop slack
        tol = max(cfg.LEN_TOL_S, cfg.LEN_TOL_PCT * expected_s)
        if duration < expected_s - tol or duration > expected_s + lead_s + cfg.WEB_STOP_SLACK_S + tol:
            problems.append(f"المدة ما تطابق الفيديو ({int(duration)} ثانية بدل {int(expected_s)})")

    height = int(video.get("height", 0))
    measures["height"] = height
    if height < min(source_height or MIN_HEIGHT, MIN_HEIGHT):
        problems.append(f"الدقة منخفضة ({height})")

    f = run(["ffmpeg", "-nostats", "-i", str(path), "-an", "-vf",
              f"blackdetect=d={cfg.BLACK_S}:pic_th=0.98,freezedetect=n=-60dB:d={cfg.FREEZE_S}",
              "-f", "null", "-"]).stderr
    black = _covered(f, "black", duration)
    frozen = _frozen(f, duration, lead_s + 0.5 if lead_s else 0.0, cfg.WEB_TAIL_S)
    measures["black_s"], measures["frozen_s"] = round(black, 1), round(frozen, 1)
    if black > cfg.BAD_FRACTION * duration:
        problems.append(f"فيه جزء أسود ({int(black)} ثانية)")
    if frozen > cfg.BAD_FRACTION * duration:
        problems.append(f"فيه جزء متجمّد ({int(frozen)} ثانية)")

    if not audio:
        problems.append("ما فيه صوت")
    else:
        a = run(["ffmpeg", "-nostats", "-i", str(path), "-vn", "-af",
                  "volumedetect,silencedetect=n=-50dB:d=3", "-f", "null", "-"]).stderr
        m = re.search(r"max_volume: (-?[\d.]+|-inf) dB", a)
        peak = float(m.group(1)) if m and m.group(1) != "-inf" else -100.0
        silent = _frozen(a, duration, lead_s + 0.5 if lead_s else 0.0, cfg.WEB_TAIL_S, "silence")
        measures["max_db"], measures["silent_s"] = peak, round(silent, 1)
        if peak <= SILENCE_DB:
            problems.append("الصوت صامت")
        elif silent > cfg.BAD_FRACTION * duration:
            problems.append(f"فيه صمت طويل ({int(silent)} ثانية)")

    return {"ok": not problems, "problems": problems, "measures": measures}
