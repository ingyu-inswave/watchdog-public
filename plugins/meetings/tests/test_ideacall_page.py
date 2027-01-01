"""끝난 아이디어 통화의 쪽(`/thoughts/call/<rid>`, 이슈 #20896) — 상태마다의 글과 단추, 404, 알림의 주소."""
import html as html_
import re
import time

import pytest

import ideacall
import ideacall_page as ip
import memos
import memounits
import plugin_registry
import thoughts
import thoughts_page as tp
import tidy
import tracker
import went
from helpers import LiveConsole
from test_went import _memo

NOW = time.mktime((2027, 1, 1, 18, 30, 0, 0, 0, -1))
MID = "20270101-181300-ab"
LONG = "어, 이어폰만 끼고 <b>관제소</b>를 부리면 어떨까 싶은 건데, 이게 어디까지 말로 하고 어디서부터 화면을 봐야 되는지를 모르겠는 거야."


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(tp, "_now", lambda: NOW)
    monkeypatch.setattr(tidy, "reader", lambda: tidy._reader("acct", "edge03", 73))


def called(key="c1", why="user", mine=LONG, name="아르고", at=NOW - 1500):
    return ideacall.Door.keep({"key": key, "at": at, "secs": 440, "device": "폰", "name": name, "why": why,
                               "lines": [{"who": "me", "text": mine}, {"who": "call", "text": "담는 것은 말로 <i>하고</i>요."}]})


def draw(rid, **q):
    code, body, ctype = ip.page("/thoughts/call/" + rid, {k: [v] for k, v in q.items()}, "tok")
    assert code == 200 and ctype is None
    return body


def text(html):
    """조각에서 읽히는 글."""
    return " ".join(html_.unescape(re.sub(r"<[^>]+>", " ", re.sub(r'<div class="th-bar".*', "", html, flags=re.S))).split())


def memo(rid, notes="", status="처리중", recs=None, **meta):
    _memo(MID, notes, status=status, thoughts=recs or [rid], recs=recs or [rid], units=[], calls=["아르고"], who="edge03", who_kind="acct", at=int(NOW),
          **{"run": {"label": "x", "at": int(NOW), "rc": 0}, **meta})
    for r in recs or [rid]:
        thoughts.add_memo(r, MID, "edge03")
    return [memounits.uid(MID, u.key) for u in went.of_memo(MID)]


@pytest.fixture
def going(monkeypatch):
    monkeypatch.setattr(tidy, "_lost", lambda mid, meta, live: False)


@pytest.fixture
def lost(monkeypatch):
    monkeypatch.setattr(tidy, "_lost", lambda mid, meta, live: True)


@pytest.mark.parametrize("why,say", [("user", ""), ("idle", "말이 없어 통화를 끝냈다. "), ("long", "60분이 되어 통화를 끝냈다. "),
                                     ("moved", "다른 통화를 걸어 이 통화를 끝냈다. ")])
def test_tidying(going, why, say):
    rid = called(why=why)
    memo(rid)
    html = draw(rid, frag="1")
    assert f"정리하는 중 {say}edge03 계정이 읽는다 · 보통 1~3분. 떠나도 된다. 다 되면 폰으로 알린다" in text(html)
    assert 'data-kind="wait"' in html and 'role="status"' in html and 'data-do="issue"' not in html and 'data-do="tidy"' not in html
    assert '<details class="ca-log"' in html and "오간 말 2" in html and "글 복사" not in html      # 오간 말은 접혀 있다


def test_tidied_one_topic_is_whole_with_one_issue_button():
    rid = called()
    u, = memo(rid, "# 메모 제목\n\n## 이어폰만 끼고\n녹음: 01-01 18:05\n\n- 첫 줄\n- <u>둘째</u>\n\n### 아직 안 정한 것\n- (아르고) 되읽기\n\n## 액션 아이템\n- [ ] 먼저 해 본다\n", "완료")[:1]
    html = draw(rid, frag="1")
    assert "정리하는 중" not in html and "첫 줄" in html and ">아직 안 정한 것</h" in html and "(아르고) 되읽기" in html and "<u>" not in html
    assert html.count('data-do="issue"') == 2 and f'class="ca-bot"><button type="button" class="btn" data-do="issue" data-for="{u}">이슈로<' in html      # 제목 줄의 것은 폰에서 안 보인다
    assert 'aria-label="이슈로 — 이어폰만 끼고"' in html and "<li>먼저 해 본다</li>" in html
    copied = html_.unescape(re.search(r'data-copy="([^"]*)">글 복사', html).group(1))
    assert copied.startswith("이어폰만 끼고\n") and copied.endswith("할 일\n- 먼저 해 본다")


def test_two_topics_have_their_own_buttons_and_a_filed_one_says_so():
    rid = called()
    a, b = memo(rid, "# 제목\n\n## 하나\n글\n\n## 둘\n글\n", "완료")
    html = draw(rid, frag="1")
    assert html.count('data-do="issue"') == 2 and "ca-bot" not in html and "ca-one" not in html
    conn = tracker.connect()
    iid = tracker.create(conn, "만든 것", size="S")
    conn.close()
    went.add([went.row(*went.find(a), "issue", issue=iid)])
    html = draw(rid, frag="1")
    assert html.count('data-do="issue"') == 1 and f'href="/issues/{iid}"' in html and f"#{iid}" in re.search(rf'id="{a}".*?</article>', html, re.S).group(0)
    assert f"이미 만든 이슈 #{iid} 는 남는다" in html


def test_a_topic_of_another_recording_is_left_out():
    """녹음과 묶어 정리했으면 이 통화가 든 주제만 선다."""
    rid, other = called(), called("c2", at=NOW - 9000)
    memo(rid, "# 제목\n\n## 이 통화\n녹음: 01-01 18:05\n\n글\n\n## 딴 것\n녹음: 01-01 16:00\n\n글\n", "완료", recs=[rid, other])
    html = draw(rid, frag="1")
    assert "이 통화" in html and "딴 것" not in html and "통화 1/1 18:05" in html


def test_failed(lost):
    rid = called()
    memo(rid, run={"label": "x", "at": int(NOW), "rc": 1, "why": "계정 <한도>가 찼다."})
    html = draw(rid, frag="1")
    assert "정리하지 못했다 계정 <한도>가 찼다. 오간 말은 아래에 그대로 있다" in text(html) and "<한도>" not in html
    assert f'action="/memos/{MID}/rerun"' in html and "다시 하기" in html and 'role="alert"' in html


@pytest.mark.parametrize("why,mine,keep,head,say", [
    ("user", "짧다.", False, "짧아서 그대로 남겼다", "필요하면 지금 정리할 수 있다"),
    ("net", "짧다.", False, "짧아서 그대로 남겼다", "필요하면 지금 정리할 수 있다"),
    ("net", LONG, False, "정리하지 않고 남겼다", "망이 끊겨 통화가 끝났다"),
    ("restart", LONG, True, "정리하지 않고 남겼다", "관제소가 다시 켜져 통화가 끝났다"),
    ("user", LONG, True, "정리하지 않고 남겼다", "끝나면 남기기만 하도록 설정했다"),
    ("moved", LONG, True, "정리하지 않고 남겼다", "끝나면 남기기만 하도록 설정했다"),
    ("user", LONG, False, "정리하지 않고 남겼다", "필요하면 지금 정리할 수 있다")])
def test_left_alone(monkeypatch, why, mine, keep, head, say):
    monkeypatch.setattr(ip, "_keeps", lambda: keep)
    html = draw(called(why=why, mine=mine), frag="1")
    assert f"{head} {say} " in text(html) and 'data-do="tidy">정리<' in html
    assert 'data-reader="acct:edge03"' in html and "<b>edge03</b> 계정이 읽는다" in html.split('data-th-bar')[0]      # 누가 읽나를 누르기 전에 본다


@pytest.mark.parametrize("why, mine, say", [("user", LONG, "읽을 계정을 몰라 정리하지 않았다"), ("idle", LONG, "말이 없어 통화를 끝냈다. 읽을 계정을 몰라 정리하지 않았다"),
                                            ("net", LONG, "망이 끊겨 통화가 끝났다"), ("user", "짧다.", "필요하면 지금 정리할 수 있다")])
def test_an_unknown_reader_is_told_and_can_still_be_tidied_by_hand(monkeypatch, why, mine, say):
    rid = called(why=why, mine=mine)
    thoughts.unread(rid)
    monkeypatch.setitem(plugin_registry.PROVIDERS, "call", Ears(rid, "end"))
    html = draw(rid, frag="1")
    assert f"남겼다 {say} " in text(html) and 'data-do="tidy">정리<' in html and 'data-kind="wait"' not in html


class Ears:
    """`call` 제공자 대역 — 마무리가 어디인가만 안다."""
    def __init__(self, rid, phase):
        self.hearing = lambda asked: phase if asked == rid else ""


@pytest.mark.parametrize("why,mine,keep,say", [
    ("user", LONG, False, "2분까지 걸린다. 끝나면 정리한다. 떠나도 된다"), ("moved", LONG, False, "2분까지 걸린다. 끝나면 정리한다. 떠나도 된다"),
    ("user", LONG, True, "2분까지 걸린다. 떠나도 된다"), ("net", LONG, False, "2분까지 걸린다. 떠나도 된다"),
    ("user", "짧다.", False, "2분까지 걸린다. 떠나도 된다")])
def test_hearing_again_waits_and_moves_on(monkeypatch, going, why, mine, keep, say):
    """다시 듣는 중 → 정리하는 중. 두 칸 다 `data-kind="wait"` 라 쪽이 저절로 다시 받는다."""
    monkeypatch.setattr(ip, "_keeps", lambda: keep)
    rid = called(why=why, mine=mine)
    monkeypatch.setitem(plugin_registry.PROVIDERS, "call", Ears(rid, "hear"))
    html = draw(rid, frag="1")
    assert f"말한 것을 다시 듣는 중 {say} " in text(html) and 'data-kind="wait"' in html and 'data-do="tidy"' not in html
    monkeypatch.setitem(plugin_registry.PROVIDERS, "call", Ears(rid, "end"))
    html = draw(rid, frag="1")
    assert ('data-kind="wait"' in html and "정리하는 중" in text(html)) is (why in ("user", "moved") and mine == LONG and not keep)
    memo(rid)
    html = draw(rid, frag="1")
    assert "정리하는 중" in text(html) and "edge03 계정이 읽는다" in text(html) and 'data-kind="wait"' in html


def test_a_tidy_that_starts_while_the_page_is_drawn_is_not_missed(monkeypatch, going):
    """마무리를 묻는 것이 먼저다. 항목을 읽은 뒤에 물으면 그 사이에 뜬 정리를 놓치고, 저절로 다시 받지 않는 칸이 선다."""
    rid = called()
    ears = Ears(rid, "end")
    monkeypatch.setitem(plugin_registry.PROVIDERS, "call", ears)
    real = thoughts.load_meta

    def load(asked):
        got = real(asked)
        ears.hearing = lambda _rid: ""          # 항목을 읽자마자 마무리가 끝났다
        return got

    monkeypatch.setattr(thoughts, "load_meta", load)
    assert 'data-kind="wait"' in draw(rid, frag="1")


def test_a_tidy_that_never_started_says_why():
    rid = called()
    thoughts.untidied(rid, "정리 <세션>을 띄우지 못했다.")
    html = draw(rid, frag="1")
    assert "정리하지 못했다 정리 <세션>을 띄우지 못했다. 오간 말은 아래에 그대로 있다" in text(html) and "<세션>" not in html
    assert 'data-do="tidy">다시 하기<' in html and 'role="alert"' in html


def test_every_end_the_call_can_have_has_its_words():
    """통화 방이 적는 까닭은 모두 쪽이 안다. 사람이 끝낸 것만 까닭이 없다."""
    assert set(ip.WHY) | set(ip.ENDED) == {"idle", "long", "net", "gone", "hidden", "engine", "moved", "off", "restart"}


def test_keeps_reads_the_setting():
    assert ip._keeps() is False
    conn = tracker.connect()
    tracker.setting_set(conn, "idea.end", "keep")
    conn.close()
    assert ip._keeps() is True


def test_talk_is_escaped_and_named():
    html = draw(called(name=""), frag="1")
    assert "&lt;b&gt;관제소" in html and "<b>관제소" not in html and "<i>하고" not in html and "통화 답 </span>담는" in html
    assert re.search(r'data-copy="나: [^"]*\n통화: 담는 ', html) and "상대" not in html


def test_shell_has_the_time_and_length():
    html = draw(called())
    assert "아이디어 통화" in html and "오늘 18:05 · 7분 20초" in text(html) and "data-th-list" in html


@pytest.mark.parametrize("rid", ["", "a" * 32, "../x", "zz"])
def test_missing_is_404(rid):
    assert ip.page("/thoughts/call/" + rid, {}, "")[0] == 404


def test_a_recording_is_not_a_call():
    rid = "b" * 32
    thoughts._write_meta({"id": rid, "at": 1, "secs": 1, "arrived": 1, "made": 1, "phone": "", "ext": "", "memos": []}) if thoughts.make_call(
        rid, {"at": 1, "secs": 1, "device": "", "name": "", "why": ""}, "나: 글") else None
    assert thoughts.load_meta(rid) and ip.page("/thoughts/call/" + rid, {}, "")[0] == 404


def test_routes_send_the_call_page_before_the_sound():
    import urllib.error
    import urllib.request
    rid = called()
    with LiveConsole() as base:
        base = base if isinstance(base, str) else base.base
        assert "오간 말" in urllib.request.urlopen(f"{base}/thoughts/call/{rid}?frag=1").read().decode()
        assert 'id="ic"' in urllib.request.urlopen(f"{base}/thoughts/call").read().decode()      # 거는 쪽은 접두 행보다 먼저다
        for path in ("/thoughts/call/" + "a" * 32, f"/thoughts/{rid}/audio"):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + path)
            assert e.value.code == 404, path


def test_notice_of_one_call_opens_its_page(monkeypatch):
    rid = called()
    memo(rid)
    meta = memos.load_meta(MID)
    assert memos.page_of(MID, meta) == f"/thoughts/call/{rid}"
    assert memos.page_of(MID, {**meta, "recs": [rid, "a" * 32]}) == f"/memos/{MID}" == memos.page_of(MID, {**meta, "calls": None})
    said = []
    monkeypatch.setattr(memos.prompt_pieces, "plain_notify", lambda line, url: said.append(url) or "")
    monkeypatch.setattr(memos.dispatch, "run_claude", lambda *a, **k: ("x", 0, ""))
    monkeypatch.setattr(memos.dispatch, "launch_place_open", lambda **k: ("/tmp", ""))
    memos.launch(MID)
    assert said[0].endswith(f"/thoughts/call/{rid}")
