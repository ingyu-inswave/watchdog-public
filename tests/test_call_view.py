"""대화 면의 통화(이슈 #20871) — 끝난 통화가 흐름에 서는 꼴과 차례, 입구의 갈림."""
import re

import pytest

import calllog
import talkflow
import talkview
import tracker
import ui
from test_sessionchat_js import _node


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


def test_the_rule_for_a_call_the_app_holds_is_drawn_but_hidden():
    """다섯째와 여섯째 줄만 다르다 — 앱이 안 쥔 통화의 글은 그대로다. 보이고 감추는 것은 web/call.css 다."""
    import re
    lis = re.findall(r"<li( class=\"[\w-]+\")?>([^<]+)</li>", talkview.CALL_RULE)
    assert [t for c, t in lis if "tk-vapp" not in c][-1] == "화면이 켜져 있는 동안만 이어진다" and len(lis) == 7
    assert [t for c, t in lis if "tk-vapp" in c] == ["화면을 꺼도 이어진다. 이어폰을 두 번 터치하면 음소거다", "음소거를 길게 누르면 소리와 마이크를 바꾼다"]
    assert ".tk-crule:not(.app) .tk-vapp" in str(talkview.ui.CALL_CSS)


def test_a_message_from_a_call_says_so():
    import chatsched_view
    assert "통화에서 맡김" in chatsched_view.via_html({"via": "call"}) and chatsched_view.via_html({"via": ""}) == ""


def test_the_talk_root_carries_the_name_and_the_miss_setting(tmp_path):
    import people
    conn = tracker.connect(str(tmp_path / "t.db"))
    try:
        assert talkview.read_call(conn) == f'data-cbarge="voice" data-cmiss="sound" data-cname="{talkview.defaults.spec("call.name").default}" '
        people.pref_set(conn, "call.name", None, ' 별  "이" ')
        people.pref_set(conn, "call.miss", None, "text")
        assert talkview.read_call(conn) == 'data-cbarge="voice" data-cmiss="text" data-cname="별 &quot;이&quot;" '
        people.pref_set(conn, "call.name", None, "")
        assert 'data-cname="" ' in talkview.read_call(conn)
    finally:
        conn.close()


MEAN = [{"t": "시험을 돌린다", "k": ""}, {"t": "백업한 뒤 배포한다", "was": "100%로 배포한다", "k": "card"}]


def _ln(i, text="", who="me", **o):
    return {"id": i, "who": who, "text": text, "hand": "", "mid": "", "mean": [], "way": "", "exact": "", "own": 0, "heard": None, "at": "2027-01-01T10:00:00", "updated": "2027-01-01T10:01:00.5", **o}


def test_one_turn_is_drawn_once_at_its_last_line():
    """이어 한 말의 앞 줄에는 `way` 가 없다 — 같은 글이 된 앞 줄만 묶이고, 옛 기록은 하나씩 그대로다."""
    got = talkflow.call_turns([_ln(1, "운영에", hand="sent", mid="m1"), _ln(2, "네", who="call"), _ln(3, "배포해", hand="sent", mid="m1", way="sent", mean=MEAN),
                               _ln(4, "그리고"), _ln(5, "다시 해", way="answer", exact="그리고 다시 해 줘")])
    assert [(x["id"], x.get("heard_text")) for x in got] == [(2, None), (3, "운영에 배포해"), (5, "그리고 다시 해 줘")], "다시 들은 글은 앞 줄까지 통째로 옮긴 것이다"
    other = talkflow.call_turns([_ln(1, "앞말", hand="dropped", mid=""), _ln(2, "뒷말", hand="sent", mid="m2", way="sent")])
    assert [(x["id"], x["heard_text"], x["way"]) for x in other] == [(1, "앞말", ""), (2, "뒷말", "sent")]


def test_the_upper_half_of_a_past_bubble():
    ln = _ln(1, mean=MEAN, heard_text="시험 <돌리고> 100부터", exact="x")
    html = talkview._call_say(ln, "hold")
    assert "<b>다시 들은 말</b> 시험 &lt;돌리고&gt; 100부터" in html and 'data-ct="roll" aria-expanded="false"' in html
    assert html.count('class="mrow') == 2 and html.count("mrow chg") == 1 and "<s>100%로 배포한다</s>" in html
    assert html.count("카드로 묻는다") == 1, "섞인 차례에서만 그 줄에 붙는다"
    assert "카드로 묻는다" not in talkview._call_say(_ln(1, mean=MEAN[1:], heard_text="배포해"), "ask"), "모두 카드로 물을 일이면 다음 줄이 말한다"
    assert "<b>고쳐 적음</b>" in talkview._call_say({**ln, "typed": 1}, "sent"), "서버가 말풍선을 이어받아도 이름이 안 바뀐다"
    none = talkview._call_say(_ln(1, heard_text="취소"), "cancel")
    assert "<b>들린 말</b></span>" in none and '<span class="hd2 txt">취소</span>' in none and " disabled" in none and "data-ct" not in none
    assert 'data-ct="fix"' in talkview._call_say(ln, "sent", True)


@pytest.mark.parametrize("way, want", [("drop", "취소했다 · <time"), ("swap", "아래 말로 이어졌다"), ("answer", "답했다 · <time"), ("모르는것", "통화가 끝났다")])
def test_a_past_line_says_how_it_ended_and_has_no_button(way, want):
    it = {"said": _ln(1, "말", way=way, heard_text="말", mean=MEAN), "call_id": 7}
    html = talkview._call_line(it, "k")
    assert want in html and 'data-cof="7"' in html and "ln cln me turn" in html
    assert 'class="nb' not in html and 'data-ct="fix"' not in html
    assert not re.search(r'class="next [a-z]', html), "지난 통화는 노랑도 회색으로 선다"


def test_an_old_line_keeps_its_old_look():
    html = talkview._call_line({"said": _ln(1, "그거 해 줘", hand="dropped", heard_text="그거 해 줘"), "call_id": 7}, "k")
    assert '<div class="b"><span class="tx">그거 해 줘</span>' in html and "취소함" in html and "sa-tb" not in html
    held = talkview._call_line({"said": _ln(1, "말", hand="hold", way="hold", heard_text="말"), "call_id": 7, "stand": True}, "k")
    assert 'data-cw="1"' in held and "data-cof" not in held, "마저 세는 말은 접히지 않는다"


def _own(line, icon="more", cls="", menu="", ln=None, lad=None):
    html = (f'<div class="ln mine" data-k="m:c1" data-h="0123456789" data-mid="c1"><span class="msr">person</span><div><span class="who">내 글</span><div class="txt">넘긴 글 전문</div>'
            f'<div class="sa-line{cls}">{line}</div></div><div class="sa-side"><time>10:01</time><button type="button" class="sa-one" data-sa="{icon}" aria-label="이름" title="이름"></button></div>'
            f'<div class="sa-menu" role="menu" hidden>{menu}</div></div>')
    return talkview._call_own(html, ln or _ln(1, mean=MEAN, heard_text="들린 말", way="sent"), lad)


@pytest.mark.parametrize("line, icon, want", [
    ("받음", "stop", ("s-sent", "맡았다 · <time>10:01</time>", "<span>멈춤</span>", "fix")),
    ("읽음", "stop", ("s-work", "하는 중", "<span>멈춤</span>", "fix")),
    ("답함 6.5초", "more", ("s-done", "답했다", "more_horiz", "roll")),
    ("아래 글로 바꿨다", "more", ("s-swapsent", "아래 말로 바꿔 맡았다", "more_horiz", "roll")),
    ("이 글은 빼라고 보냈다", "more", ("s-pulled", "이 글은 빼라고 보냈다", "more_horiz", "roll")),
    ("답함 6.1초 · 멈춤은 늦었다", "more", ("s-pulled", "답함 6.1초 · 멈춤은 늦었다", "more_horiz", "roll"))])
def test_the_handed_message_takes_over_the_bubble(line, icon, want):
    html = _own(line, icon)
    s, text, btn, tap = want
    assert f'class="sa-tb {s}"' in html and text in html and btn in html and f'data-ct="{tap}"' in html
    assert html.startswith('<div class="ln mine turn"') and "넘긴 글 전문" not in html and "백업한 뒤 배포한다" in html
    assert 'data-h="0123456789"' not in html, "꼴이 바뀌었으니 줄의 지문도 바뀐다"


def test_a_handed_message_that_failed_or_went_as_heard():
    bad = _own("전달 안 됨 · 세션이 답하지 않는다", cls=" bad", menu='<button data-sa="resend">다시 보내기</button>')
    assert 'class="next bad"' in bad and "시작하지 못했다" in bad and '<span class="ns">세션이 답하지 않는다</span>' in bad and '<span>다시 보내기</span>' in bad
    raw = _own("받음", "stop", ln=_ln(1, heard_text="들린 말", way="sent"))
    assert talkview.CALL_RAW_SENT in raw and '<span class="hd2 txt">들린 말</span>' in raw


def test_server_and_browser_say_the_same_thing():
    """도는 말풍선의 글(`NEXT`)과 서버가 그리는 글(`CALL_NEXT`)은 같은 상태에서 같다 — 이어받을 때 글이 바뀌면 화면이 달라진 줄 안다.
    도는 동안에만 뜻이 있는 것 셋은 다르다: 남은 초, 말로 고칠 수 있다는 까닭, 사람을 기다리는 `held`(끝난 통화에서는 안 맡긴 것이다)."""
    js = _node("var window = {}; var document = {};\n"
                          + ui.TALKCALL_JS + "\nconsole.log(JSON.stringify({n: window.WDTalkCall.NEXT, raw: window.WDTalkCall.turn({s: 'sent', sub: 'raw', mean: [], heard: ''}, {now: 0, on: true}).ns}));")
    py, js_next = talkview.CALL_NEXT, js["n"]
    shared = (set(py) & set(js_next)) - {"held"}
    assert set(calllog.WAYS) - {"hear", "catch"} <= set(py) and set(calllog.WAYS) <= set(js_next)
    for s in sorted(shared):
        icon, line, sub = py[s]
        mine = js_next["answered" if s == "answer" else s] + ["", ""]
        assert (icon, line) == (mine[0], mine[1].replace("#", "곧")), s
        assert sub == mine[2] or s in ("hold", "talkover"), s
    assert js["raw"] == talkview.CALL_RAW_SENT


def test_the_end_of_handed_work_does_not_claim_it_was_done():
    """아는 것은 일하던 차례가 끝나 답이 섰다는 것까지다. 확인 카드만 올린 배포 부탁에 「끝냈다」가 서면 배포된 줄 안다."""
    cell = re.search(r"done:\['check_circle','([^']+)'", ui.CALLWAIT_JS).group(1)
    assert (talkview.CALL_NEXT["done"][1], cell) == ("답했다 · @", "답이 나왔다")
