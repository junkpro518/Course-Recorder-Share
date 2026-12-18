"""Feature 009: the destination and the local-copy policy inside the recording flow."""

from course_recorder import cli, destination, helper, quality, webrec


def flow(monkeypatch, tmp_path, kind="rclone", keep=None, stored=True, kept=True, ok=True):
    env = {"RECORDING_DESTINATION": kind, "RCLONE_REMOTE": "gd:C", **({"KEEP_LOCAL_COPY": keep} if keep else {})}
    for k in ("NAS_SSH", "NAS_DIR", "RECORDING_DESTINATION", "KEEP_LOCAL_COPY", "RCLONE_REMOTE"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    calls = {"store": [], "keep": [], "delete": []}
    monkeypatch.setattr(webrec.cfg, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(helper, "stop", lambda rid: None)
    monkeypatch.setattr(helper, "parts", lambda rid: ["/h/web1-1/part-1-000.mkv"])
    monkeypatch.setattr(helper, "join_remote", lambda segs, out: None)
    monkeypatch.setattr(helper, "delete", lambda rid: calls["delete"].append(rid))
    monkeypatch.setattr(destination, "names", lambda folder: {})
    monkeypatch.setattr(destination, "store_remote", lambda p, rel: calls["store"].append((p, rel)) or stored)
    monkeypatch.setattr(destination, "keep_remote", lambda p, rel: calls["keep"].append((p, rel)) or kept)
    monkeypatch.setattr(quality, "check", lambda *a, **k: {"ok": ok, "problems": [], "measures": {"duration_s": 9.0}})
    r = webrec.ServerRec(join=None)
    seq, clip = type("S", (), {"id": "s1"})(), type("C", (), {"order": 1})()
    return r.stop_clip(seq, clip, "p/t", 9, 0.0)(), calls


def test_cloud_with_delete_policy_removes_the_work_copy_only_after_a_verified_store(monkeypatch, tmp_path):
    res, calls = flow(monkeypatch, tmp_path, keep="delete")
    assert res["archived"] is True and calls["store"] and calls["keep"] == [] and calls["delete"]


def test_cloud_with_keep_policy_keeps_the_copy_before_cleaning_up(monkeypatch, tmp_path):
    res, calls = flow(monkeypatch, tmp_path, keep="keep")
    assert calls["keep"] == [("/h/web1-1/final.mp4", "p/t.mp4")] and calls["delete"]


def test_a_copy_that_could_not_be_kept_is_never_lost(monkeypatch, tmp_path):
    res, calls = flow(monkeypatch, tmp_path, keep="keep", kept=False)
    assert calls["delete"] == []


def test_an_unverified_store_keeps_everything(monkeypatch, tmp_path):
    res, calls = flow(monkeypatch, tmp_path, keep="delete", stored=False)
    assert res["archived"] is False and calls["delete"] == [] and calls["keep"] == []


def test_a_failed_quality_check_keeps_the_work_folder(monkeypatch, tmp_path):
    res, calls = flow(monkeypatch, tmp_path, keep="delete", ok=False)
    assert calls["delete"] == []


def test_the_local_destination_never_asks_to_keep_or_delete(monkeypatch, tmp_path):
    res, calls = flow(monkeypatch, tmp_path, kind="local", keep="delete")
    assert calls["keep"] == [] and calls["store"] and calls["delete"]  # the file already left the work folder


def test_an_unreadable_destination_reports_where_without_saving_blind(monkeypatch, tmp_path):
    def boom(folder):
        raise helper.HelperError("x")
    flow_res, _ = flow(monkeypatch, tmp_path)
    monkeypatch.setattr(destination, "names", boom)
    r = webrec.ServerRec(join=None)
    seq, clip = type("S", (), {"id": "s1"})(), type("C", (), {"order": 1})()
    res = r.stop_clip(seq, clip, "p/t", 9, 0.0)()
    assert "التخزين السحابي" in res["error"]


def test_setup_check_shows_what_is_missing_for_the_destination(monkeypatch):
    monkeypatch.setenv("RECORDING_DESTINATION", "rclone")
    item = cli._check("x", "destination", destination.check)
    assert item["ok"] is False and "RCLONE_REMOTE" in item["detail"]


def test_the_not_saved_warning_names_the_real_destination(monkeypatch):
    from course_recorder import sequence
    monkeypatch.setenv("RECORDING_DESTINATION", "rclone")
    sent = []
    env = type("E", (), {"notify": lambda self, text, buttons=None: sent.append(text)})()
    clip = sequence.Clip(order=1, title="درس")
    res = {"file": "p/t.mp4", "duration_s": 60, "quality": {"ok": True, "problems": [], "measures": {}},
           "archived": False}
    sequence._apply_result(type("S", (), {"id": "s1"})(), env, clip, res)
    assert "التخزين السحابي" in sent[0] and "NAS" not in sent[0]
