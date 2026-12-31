"""대화 면의 통화(이슈 #20871) — 끝난 통화가 흐름에 서는 꼴과 차례, 입구의 갈림."""
import calllog
import talkflow
import talkview
import tracker


def _flow(conn, iid):
    f = talkflow.build(conn, iid, registry=())
    return f, talkview.render_items(iid, f, token="")


def _issue(conn):
    return tracker.create(conn, "통화 시험", size="S")


def test_ended_call_folds_and_keeps_its_lines(tmp_path):
    conn = tracker.connect(str(tmp_path / "t.db"))
    try:
        iid = _issue(conn)
        before = talkview.calllog.stamp(conn, iid)
        cid = calllog.open_call(conn, iid, None, "폰")
        calllog.add_line(conn, cid, "me", "어디까지 <됐어>?")
        cut = calllog.add_line(conn, cid, "call", "시안을 그리는 중이에요.")
        calllog.set_line(conn, cut, heard=3)
        gone = calllog.add_line(conn, cid, "me", "그거 해 줘")
        calllog.set_line(conn, gone, hand="dropped")
        f, _rows = _flow(conn, iid)
        assert not [x for x in f["items"] if x["kind"].startswith("call")], "도는 통화는 화면이 제 상태로 그린다"
        calllog.close_call(conn, cid, "idle")
        f, rows = _flow(conn, iid)
        kinds = [x["kind"] for x in f["items"] if x["kind"].startswith("call")]
        assert kinds == ["call", "callline", "callline", "callline"]
        html = "".join(rows)
        assert f'data-cf="{cid}" aria-expanded="false"' in html and html.count(f'data-cof="{cid}"') == 3
        assert "통화 0:0" in html and "오간 말 3 · 말이 없어 끝났다" in html and "맡긴 일" not in html
        assert "어디까지 &lt;됐어&gt;?" in html and "취소함" in html
        assert '시안을<span class="rest"> 그리는 중이에요.</span><span class="cut">여기까지 말하고 멎었다</span>' in html
        assert calllog.stamp(conn, iid) != before
        assert all(talkflow.people_only(x) for x in f["items"] if x["kind"].startswith("call")), "조수 창에도 선다"
    finally:
        conn.close()


def test_a_joined_request_counts_as_one_handed_job(tmp_path):
    conn = tracker.connect(str(tmp_path / "t.db"))
    try:
        iid = _issue(conn)
        cid = calllog.open_call(conn, iid, None, "폰")
        for text in ("운영에", "배포해 줘"):
            calllog.set_line(conn, calllog.add_line(conn, cid, "me", text), hand="sent", mid="c1")
        calllog.close_call(conn, cid, "user")
        assert "맡긴 일 1" in "".join(_flow(conn, iid)[1])
    finally:
        conn.close()


def test_entry_only_where_a_call_can_be_made(monkeypatch):
    form = lambda **kw: talkview._form_html("t", 7, "", "", **kw)
    assert "tk-callb" not in form(voice=True) and "tk-chint" not in form(voice=True)
    h = form(voice=True, call=True)
    assert h.index('data-act="call"') < h.index('data-act="voice"'), "통화는 마이크 왼쪽이다"
    monkeypatch.setattr(talkview.ui, "call_on", lambda: False)
    assert not talkview.call_on({"id": 7, "tags": ""})


def test_a_message_from_a_call_says_so():
    import chatsched_view
    assert "통화에서 맡김" in chatsched_view.via_html({"via": "call"}) and chatsched_view.via_html({"via": ""}) == ""


def test_the_talk_root_carries_the_name_and_the_miss_setting(tmp_path):
    import people
    conn = tracker.connect(str(tmp_path / "t.db"))
    try:
        assert talkview.read_call(conn) == 'data-cbarge="voice" data-cmiss="sound" data-cname="보미" '
        people.pref_set(conn, "call.name", None, ' 별  "이" ')
        people.pref_set(conn, "call.miss", None, "text")
        assert talkview.read_call(conn) == 'data-cbarge="voice" data-cmiss="text" data-cname="별 &quot;이&quot;" '
        people.pref_set(conn, "call.name", None, "")
        assert 'data-cname="" ' in talkview.read_call(conn)
    finally:
        conn.close()
