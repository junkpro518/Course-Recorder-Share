"""Quality gate on small synthetic files made by ffmpeg (no real recording needed)."""

import shutil
import subprocess

import pytest

from course_recorder import quality

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def make(path, video="testsrc=size=1280x720:rate=15", audio="sine=frequency=440:sample_rate=44100",
         seconds=12, extra=()):
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"{video}:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"{audio}:duration={seconds}", "-c:a", "aac"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", *extra, str(path)]
    subprocess.run(cmd, check=True)
    return path


def test_good_file_passes(tmp_path):
    f = make(tmp_path / "good.mp4")
    r = quality.check(f, expected_s=12)
    assert r["ok"] is True, r
    assert r["problems"] == []
    assert r["measures"]["duration_s"] == pytest.approx(12, abs=1)


def test_black_stretch_fails(tmp_path):
    # 4 s of picture, then 6 s of black, then 2 s of picture: 50 % black, over the 2 s rule
    f = tmp_path / "black.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc=size=1280x720:rate=15:duration=12", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=12", "-vf", "drawbox=enable='between(t,4,10)':x=0:y=0:w=iw:h=ih:color=black:t=fill",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(f)], check=True)
    r = quality.check(f, expected_s=12)
    assert r["ok"] is False
    assert any("أسود" in p for p in r["problems"])


def test_silent_audio_fails(tmp_path):
    f = make(tmp_path / "silent.mp4", audio="anullsrc=r=44100:cl=stereo")
    r = quality.check(f, expected_s=12)
    assert r["ok"] is False
    assert any("صوت" in p for p in r["problems"])


def test_no_audio_stream_fails(tmp_path):
    f = make(tmp_path / "mute.mp4", audio=None)
    r = quality.check(f, expected_s=12)
    assert r["ok"] is False
    assert any("صوت" in p for p in r["problems"])


def test_short_file_fails_length(tmp_path):
    f = make(tmp_path / "short.mp4", seconds=6)
    r = quality.check(f, expected_s=12)
    assert r["ok"] is False
    assert any("المدة" in p for p in r["problems"])


def test_unknown_expected_length_skips_length_rule(tmp_path):
    f = make(tmp_path / "good.mp4")
    assert quality.check(f, expected_s=None)["ok"] is True


def test_tiny_picture_fails(tmp_path):
    f = make(tmp_path / "small.mp4", video="testsrc=size=320x180:rate=15")
    r = quality.check(f, expected_s=12, source_height=1080)
    assert r["ok"] is False
    assert any("الدقة" in p for p in r["problems"])


def test_unreadable_file_fails(tmp_path):
    f = tmp_path / "broken.mp4"
    f.write_bytes(b"not a video")
    r = quality.check(f, expected_s=12)
    assert r["ok"] is False


def test_still_head_before_play_is_not_a_freeze(tmp_path):
    # 4 s of one frame (the paused first frame), then 8 s of moving picture
    f = tmp_path / "head.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc=size=1280x720:rate=15:duration=8", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=12", "-vf", "tpad=start_duration=4:start_mode=clone",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(f)], check=True)
    assert quality.check(f, expected_s=None)["ok"] is False  # without the lead it is a freeze
    assert quality.check(f, expected_s=None, lead_s=4.0)["ok"] is True


def test_file_far_longer_than_the_video_fails(tmp_path):
    f = make(tmp_path / "long.mp4", seconds=60)
    r = quality.check(f, expected_s=12)
    assert r["ok"] is False and any("المدة" in p for p in r["problems"])


def test_start_and_stop_slack_is_allowed(tmp_path):
    f = make(tmp_path / "slack.mp4", seconds=17)  # 12 s video + 3 s lead + 2 s tail
    assert quality.check(f, expected_s=12, lead_s=3.0)["ok"] is True


def test_still_last_frame_is_not_a_freeze(tmp_path):
    f = tmp_path / "tail.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc=size=1280x720:rate=15:duration=8", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=11", "-vf", "tpad=stop_duration=3:stop_mode=clone",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(f)], check=True)
    assert quality.check(f, expected_s=None)["ok"] is True


def test_silent_head_and_tail_are_not_a_silence_fault(tmp_path):
    # 3 s of nothing before the sound and 4 s after it: the recorder's start and stop slack
    f = tmp_path / "edges.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc=size=1280x720:rate=15:duration=17", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=10", "-af", "adelay=3000|3000,apad=pad_dur=4",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", "17", str(f)], check=True)
    assert quality.check(f, expected_s=None, lead_s=3.0)["ok"] is True


def test_long_silence_inside_the_video_still_fails(tmp_path):
    f = tmp_path / "gap.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc=size=1280x720:rate=15:duration=30", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=30", "-af", "volume=enable='between(t,10,20)':volume=0",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(f)], check=True)
    r = quality.check(f, expected_s=None, lead_s=2.0)
    assert r["ok"] is False and any("صمت" in p for p in r["problems"])
