"""Existing tests describe a NAS install (feature 005); feature 009 makes the destination a setting,
so tests start from that same install unless a test sets its own destination."""

import pytest


@pytest.fixture(autouse=True)
def _nas_install(monkeypatch):
    monkeypatch.setenv("NAS_SSH", "u@nas:22")
    monkeypatch.setenv("NAS_DIR", "/share/recordings/")
    for k in ("RECORDING_DESTINATION", "KEEP_LOCAL_COPY", "LOCAL_DIR", "RCLONE_REMOTE"):
        monkeypatch.delenv(k, raising=False)
