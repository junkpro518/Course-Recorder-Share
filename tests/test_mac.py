from course_recorder import mac




def test_pull_reuses_a_complete_local_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(mac, "run", lambda cmd, **k: "5\n")
    monkeypatch.setattr(mac.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("copied again")))
    local = tmp_path / "a.mkv"
    local.write_bytes(b"12345")
    assert mac.pull("/m/a.mkv", local) == local
