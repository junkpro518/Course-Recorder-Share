from course_recorder.links import parse_zoom, to_webclient, to_zoommtg


def test_meeting_link_with_password():
    z = parse_zoom("https://us06web.zoom.us/j/81234567890?pwd=AbC123.1")
    assert z.meeting_id == "81234567890"
    assert z.pwd == "AbC123.1"
    assert to_zoommtg(z) == "zoommtg://zoom.us/join?action=join&confno=81234567890&pwd=AbC123.1"
    assert to_webclient(z) == "https://app.zoom.us/wc/join/81234567890?pwd=AbC123.1"


def test_meeting_link_without_password():
    z = parse_zoom("https://zoom.us/j/123456789")
    assert z.meeting_id == "123456789"
    assert z.pwd == ""
    assert to_zoommtg(z) == "zoommtg://zoom.us/join?action=join&confno=123456789"
    assert to_webclient(z) == "https://app.zoom.us/wc/join/123456789"


def test_extra_query_params_are_ignored():
    z = parse_zoom("https://company.zoom.us/j/987654321?pwd=xyz&omn=111&from=addon")
    assert (z.meeting_id, z.pwd) == ("987654321", "xyz")


def test_web_client_link_is_understood():
    z = parse_zoom("https://app.zoom.us/wc/join/555666777?pwd=p")
    assert (z.meeting_id, z.pwd) == ("555666777", "p")


def test_registered_webinar_link_keeps_its_token():
    z = parse_zoom("https://us06web.zoom.us/w/84100000000?tk=Ab_c-D.EfG&uuid=WN_xyz")
    assert (z.meeting_id, z.pwd, z.tk) == ("84100000000", "", "Ab_c-D.EfG")
    assert to_zoommtg(z) == "zoommtg://zoom.us/join?action=join&confno=84100000000&tk=Ab_c-D.EfG"
    assert to_webclient(z) == "https://app.zoom.us/wc/join/84100000000?tk=Ab_c-D.EfG"


def test_token_and_passcode_go_together():
    z = parse_zoom("https://zoom.us/w/123456789?pwd=p1&tk=t1")
    assert to_zoommtg(z) == "zoommtg://zoom.us/join?action=join&confno=123456789&pwd=p1&tk=t1"
    assert to_webclient(z) == "https://app.zoom.us/wc/join/123456789?pwd=p1&tk=t1"


def test_personal_vanity_link_is_not_a_meeting_id():
    assert parse_zoom("https://company.zoom.us/my/teacher.name") is None


def test_non_zoom_links():
    assert parse_zoom("https://meet.google.com/abc-defg-hij") is None
    assert parse_zoom("https://evilzoom.us/j/123456789") is None
    assert parse_zoom("not a url") is None


def test_zoom_state_classification():
    from course_recorder.mac import classify

    assert classify("", True) == "in"
    assert classify("NOZOOM", False) == "dropped"
    assert classify("W:Zoom\nT:This meeting has been ended by host", False) == "ended"
    assert classify("T:أنهى المضيف هذا الاجتماع", False) == "ended"
    assert classify("T:You have been removed from this meeting by the host", False) == "removed"
    assert classify("T:تمت إزالتك من هذا الاجتماع", False) == "removed"
    assert classify("T:Reconnecting…", False) == "dropped"
    assert classify("W:Zoom Workplace", False) == "gone"  # meeting window closed, no message
    assert classify("T:Unable to join this meeting", False) == "removed"
    assert classify("W:Zoom Meeting\nW:Zoom Workplace", False) == "unknown"


def test_pick_meeting_window():
    from course_recorder.obs import pick_window

    items = [{"name": "[Zoom] Zoom Workplace", "value": "1"},
             {"name": "[Zoom] Zoom Meeting", "value": "2"},
             {"name": "[Google Chrome] Gmail", "value": "3"}]
    assert pick_window(items, "zoom")["value"] == "2"
    assert pick_window(items, "chrome") is None
    items.append({"name": "[Google Chrome] Zoom meeting on web", "value": "4"})
    items.append({"name": "[Google Chrome] Host's Zoom Meeting", "value": "5"})
    assert pick_window(items, "chrome")["value"] == "5"


def test_redact_links_in_errors():
    from course_recorder.mac import redact

    msg = "LSOpenURLsWithRole() failed for zoommtg://zoom.us/join?confno=1&pwd=secret (-10814)"
    assert "secret" not in redact(msg) and "<link>" in redact(msg)
    assert "secret" not in redact("open https://x.zoom.us/j/1?pwd=secret failed")


def test_rich_formatting_escapes_and_bolds():
    from course_recorder.telegram import rich

    out = rich("🔴 بدأ التسجيل\n📚 «A<b> & C»\nتفاصيل")
    assert out == "<b>🔴 بدأ التسجيل</b>\n📚 «<b>A&lt;b&gt; &amp; C</b>»\nتفاصيل"


def test_service_of_meeting_links():
    from course_recorder.links import service
    assert service("https://us06web.zoom.us/j/81234567890?pwd=x") == "zoom"
    for url in ("https://company.webex.com/meet/jdoe",
                "https://company.webex.com/company/j.php?MTID=m0123456789abcdef",
                "https://meetings.webex.com/join/abc",
                "https://web.webex.com/wbxmw/meeting/123"):
        assert service(url) == "webex", url
    for url in ("https://webex.com.evil.org/meet/x", "https://t.me/abc", "ftp://company.webex.com/x",
                "https://zoom.us/my/someone"):
        assert service(url) is None, url


def test_parse_youtube_accepts_the_usual_shapes_and_normalises():
    from course_recorder.links import parse_youtube
    want = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    for url in ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=5s", "https://youtu.be/dQw4w9WgXcQ?si=abc",
                "https://m.youtube.com/watch?v=dQw4w9WgXcQ", "https://www.youtube.com/live/dQw4w9WgXcQ?feature=share",
                "https://www.youtube.com/embed/dQw4w9WgXcQ"):
        assert parse_youtube(url) == want
    assert parse_youtube("https://www.youtube.com/@soadaa/live") == "https://www.youtube.com/@soadaa/live"


def test_parse_youtube_refuses_everything_else():
    from course_recorder.links import parse_youtube
    for url in ("https://zoom.us/j/123456789", "https://www.youtube.com/", "https://www.youtube.com/watch?v=short",
                "https://evil.example/watch?v=dQw4w9WgXcQ", "https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
                "javascript:alert(1)", "dQw4w9WgXcQ"):
        assert parse_youtube(url) is None
