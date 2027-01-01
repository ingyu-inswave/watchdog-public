"""살펴보고 만드는 화면(`make_page`, 이슈 #20897 판 2)의 서버 몫 — 상태마다의 말과 단추, 누름의 답, 세션의 누름을 막는 자리. 진짜 세션은 안
띄우고 이슈는 시험 DB 에 진짜로 만든다."""
import json
import re
import time
from datetime import datetime, timedelta

import pytest

import ideabatch
import ideamake
import make_page as mp
import manylaunch
import newissue
import repos
import thoughts
import tidy
import tracker
import ui
from test_ideabatch import A, B, C, TA, TB, TC, items, live, one_text, ran, start, write  # noqa: F401 — live·ran 은 픽스처다
from test_ideamake import count, here, told  # noqa: F401 — told 는 픽스처다
from test_tidy import setting, thought

OK = {"state": "ok", "free": 3, "until": ""}
GO = ideamake.go
SEATS = mp._seats               # 아래 픽스처가 가리기 앞의 진짜


@pytest.fixture(autouse=True)
def hand(monkeypatch):
    """사람이 누른 것으로 친다. 만들기는 뒤 스레드 대신 그 자리에서 한다."""
    monkeypatch.setattr(tracker, "by_hand_now", lambda: True)
    monkeypatch.setattr(mp, "_seats", lambda: dict(OK))
    monkeypatch.setattr(repos, "check_pick", lambda conn, key, model=None: None)      # 시험 집에는 믿는 폴더가 없어 세션을 띄울 저장소가 없다
    monkeypatch.setattr(ideamake, "go", lambda bid, nos, launch, same: ideamake.work(bid, nos, launch) or True if same(ideabatch.load(bid)) else None)
    yield
    tracker.clear_src()


def put(bid, **over):
    """기록을 바로 고친다. `no` 가 있으면 그 건을."""
    with ideabatch.changing(bid) as b:
        no = over.pop("no", None)
        (b if no is None else b["items"][no - 1]).update(over)


def raws(*texts, many="each"):
    """받아쓴 그대로 선 묶음."""
    setting("thoughts.issue_text", "raw")
    at = (A, B, C)
    rids = [thought(t, at[k]) for k, t in enumerate(texts)]
    return rids, start(rids, many)


def draw(bid, **q):
    code, body, *_ = mp.get(f"/thoughts/make/{bid}", {k: [str(v)] for k, v in q.items()}, "tok")
    assert code == 200, body
    return body


def frag(bid):
    return draw(bid, frag=1)


def act(bid, do, **args):
    form = {"do": [do], **{k: v if isinstance(v, list) else [str(v)] for k, v in args.items()}}
    code, body, kind = mp.post(f"/thoughts/make/{bid}", form, "tok")
    assert kind == "application/json"
    return code, json.loads(body)


def fix(bid, no, **text):
    """화면처럼 고친다 — 지금 글의 `data-sum` 과 함께 제목과 글을 모두 보낸다. 콘솔은 빈 칸을 안 넘긴다."""
    it = next(it for it in (ideabatch.refresh(bid) or ideabatch.load(bid))["items"] if it["no"] == no)
    got = {"title": it["title"], "body": it["body"], **text}
    return act(bid, "edit", no=no, sum=ideabatch.mark(it), **{k: v for k, v in got.items() if v})


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", re.sub(r'<span class="msr[^>]*>[^<]*</span>', "", html))).strip()


def part(html, name):
    return re.search(rf'data-part="{name}"[^>]*>(.*?)<!--/{name}-->', html, re.S).group(1)


def row(html, no):
    return re.search(rf'<article [^>]*data-no="{no}".*?</article>', html, re.S).group(0)


def buttons(html):
    """{이름: 누를 수 있나}."""
    return {text(inner): "disabled" not in attrs for attrs, inner in re.findall(r"<button([^>]*)>(.*?)</button>", html, re.S)}


def filled(html):
    """채운 단추의 이름들."""
    return [text(inner) for cls, inner in re.findall(r'<(?:button|a)[^>]*class="([^"]*)"[^>]*>(.*?)</(?:button|a)>', html, re.S)
            if "btn" in cls.split() and not {"ghost", "danger"} & set(cls.split())]


def see(html):
    return re.search(r'data-see="(\w+)"', html).group(1)


def press(bid, launch=1):
    """화면에 선 단추대로 만든다."""
    html = frag(bid)
    b = re.search(r'<button[^>]*data-do="go"[^>]*>', html).group(0)
    return act(bid, "go", no=re.search(r'data-nos="([^"]*)"', b).group(1).split(","), launch=launch, see=see(html))


# ── 세션의 말 ───────────────────────────────────────────────────────────────

SAID = [
    (OK, 3, 3, 0, "이슈 3건 · 세션 3", "이슈 3건이 생긴다. 세션 3개가 지금 뜬다"),
    (OK, 7, 7, 0, "이슈 7건 · 세션 지금 3, 나중 4", "이슈 7건이 생긴다. 세션은 지금 3개, 4개는 자리가 나면 뜬다"),
    ({**OK, "free": 0}, 7, 7, 0, "이슈 7건 · 세션 지금 0, 나중 7", "이슈 7건이 생긴다. 세션 7개는 자리가 나면 뜬다"),
    ({"state": "acct", "free": 0, "until": "월요일 09:00"}, 7, 7, 0, "이슈 7건 · 세션 7 · 여유가 돌아오면",
     "이슈 7건이 생긴다. 세션 7개는 계정 여유가 돌아오는 월요일 09:00 뒤에 뜬다"),
    ({"state": "acct", "free": 0, "until": ""}, 7, 7, 0, "이슈 7건 · 세션 7 · 여유가 돌아오면", "이슈 7건이 생긴다. 세션 7개는 계정 여유가 돌아오면 뜬다"),
    ({"state": "slot", "free": 0, "until": ""}, 7, 7, 0, "이슈 7건 · 세션 지금 0, 나중 7", "이슈 7건이 생긴다. 세션 7개는 자리가 나면 뜬다"),
    ({"state": "unknown", "free": None, "until": ""}, 7, 7, 0, "이슈 7건 · 세션 7 · 차례대로",
     "이슈 7건이 생긴다. 세션 7개가 차례대로 뜬다. 지금 몇 개가 뜨는지는 알 수 없다"),
    ({"state": "off", "free": 0, "until": ""}, 7, 7, 0, "이슈 7건 · 세션은 안 뜬다",
     "이슈 7건이 생긴다. 이 관제소는 세션을 저절로 띄우지 않는다. 만들기만 된다"),
    ({"state": "stop", "free": 3, "until": ""}, 7, 7, 0, "이슈 7건 · 세션 지금 3, 나중 4",
     "이슈 7건이 생긴다. 세션은 지금 3개가 뜬다. 나머지 4개는 처리량 단계를 풀면 뜬다"),
    ({"state": "stop", "free": 0, "until": ""}, 7, 7, 0, "이슈 7건 · 세션 지금 0, 나중 7", "이슈 7건이 생긴다. 세션 7개는 처리량 단계를 풀면 뜬다"),
    (OK, 6, 7, 1, "이슈 6건 · 세션 지금 3, 나중 2", "이슈 6건이 생긴다. 세션은 지금 3개, 2개는 자리가 나면 뜬다. 1건은 저장소가 없어 안 뜬다"),
    (OK, 3, 3, 3, "이슈 3건 · 세션은 안 뜬다", "이슈 3건이 생긴다. 저장소를 골라야 세션이 뜬다"),
    ({"state": "off", "free": 0, "until": ""}, 1, 1, 0, "이슈 1건 · 세션 1", "이슈 1건이 생긴다. 세션 1개가 지금 뜬다"),      # 하나는 상한을 안 본다
    ({**OK, "free": 0}, 1, 7, 0, "이슈 1건 · 세션 지금 0, 나중 1", "이슈 1건이 생긴다. 세션 1개는 자리가 나면 뜬다"),      # 여럿에서 남은 하나는 앞지르지 않는다
    (OK, 0, 3, 0, "이슈로 만들 것이 없다", "이슈로 만들 것이 없다"),
]


@pytest.mark.parametrize("room, n, first, norepo, seg, foot", SAID)
def test_what_is_said_before_pressing(room, n, first, norepo, seg, foot):
    assert mp.words(room, n, first, norepo) == {"seg": seg, "foot": foot}
    assert mp.words(manylaunch.Seats(room["state"], room["free"], room["until"]), n, first, norepo)["seg"] == seg


def test_the_room_says_when_in_words(monkeypatch):
    now = datetime(2027, 1, 1, 12, 0).astimezone()            # 금요일
    for day, want in ((datetime(2027, 1, 4, 9, 0), "월요일 09:00"), (datetime(2027, 1, 1, 18, 5), "오늘 18:05"), (datetime(2027, 1, 20, 9, 0), "1월 20일 09:00")):
        assert mp._when(day.astimezone().isoformat(), now.timestamp()) == want
    assert mp._when("", now.timestamp()) == mp._when("모름", now.timestamp()) == ""
    assert mp._when((now - timedelta(hours=1)).isoformat(), now.timestamp()) == ""      # 지난 때는 말하지 않는다
    monkeypatch.setattr(mp, "_seats", SEATS)
    code, body, kind = mp.get("/thoughts/make/room", {}, "tok")
    assert code == 200 and kind == "application/json" and set(json.loads(body)) == {"state", "free", "until"}


# ── 상태마다 ────────────────────────────────────────────────────────────────


def test_writing(ran):
    rids = [thought("디스크 알림을 켜자", A), thought("오타를 고치자", B)]
    bid = start(rids)
    html = frag(bid)
    assert 'data-phase="writing"' in html and "이슈는 아직 없다" in part(html, "lead") and "떠나도 계속 쓴다" in text(part(html, "lead"))
    assert buttons(part(html, "lead")) == {"기다리지 않고 받아쓴 그대로": True}
    assert "디스크 알림을 켜자" in row(html, 1) and "글 쓰는 중" in row(html, 1) and set(buttons(row(html, 1))) == {"저장소 고르기", "빼기"}
    assert buttons(part(html, "foot")) == {"2건 만들고 세션 시작": False} and "다 써지면 아래에서 만든다" in text(part(html, "foot"))


def test_ready_and_its_words(ran, live):
    rids = [thought("가", A), thought("나", B), thought("다", C)]
    bid = start(rids)
    write(ran[-1], ("첫째", TA), ("둘째", TB), ("셋째", TC), live=live)
    put(bid, gone=2)
    setting("newissue.primary", "launch")
    fix(bid, 1, body="- 하나\n- 둘(녹음 확인)\n끝")
    act(bid, "edit", no=1, repo="edge")
    html = frag(bid)
    assert 'data-phase="ready"' in html and "읽고 아래 단추를 누르면 생긴다" in part(html, "lead")
    assert "고른 것 가운데 2건은 이미 이슈이거나 글이 없어 빠졌다" in text(part(html, "lead"))
    assert row(html, 1).count('class="im-li"') == 2 and "<mark>(녹음 확인)</mark>" in row(html, 1) and "받아쓴 그대로" not in row(html, 1)
    assert buttons(row(html, 2)) == {"저장소 고르기": True, "고치기": True, "빼기": True}
    foot = part(html, "foot")
    assert "이슈 3건이 생긴다. 세션 1개가 지금 뜬다. 2건은 저장소가 없어 안 뜬다" in text(foot)
    assert buttons(foot) == {"만들기만": True, "3건 만들고 세션 시작": True} and filled(foot) == ["3건 만들고 세션 시작"]
    setting("newissue.primary", "save")
    assert filled(part(frag(bid), "foot")) == ["만들기만"]


def test_nothing_would_launch_so_only_making_is_filled(monkeypatch):
    setting("newissue.primary", "launch")
    _rids, bid = raws("가", "나")
    foot = part(frag(bid), "foot")
    assert filled(foot) == ["만들기만"] and buttons(foot)["2건 만들고 세션 시작"] is False and "저장소를 골라야 세션이 뜬다" in text(foot)
    act(bid, "edit", no=1, repo="edge", fill=1)
    assert filled(part(frag(bid), "foot")) == ["2건 만들고 세션 시작"]
    monkeypatch.setattr(mp, "_seats", lambda: {"state": "off", "free": 0, "until": ""})
    foot = part(frag(bid), "foot")
    assert filled(foot) == ["만들기만"] and buttons(foot)["2건 만들고 세션 시작"] is False


def test_the_raw_text_says_so_and_a_script_stays_text():
    _rids, bid = raws("<script>alert(1)</script> 켜자", "둘째 생각")
    html = draw(bid)
    assert "<script>alert(1)" not in html and "&lt;script&gt;alert(1)" in html
    assert "이 건은 받아쓴 그대로다" in row(html, 1) and ui.esc("tok") in html


def test_a_session_that_failed(ran):
    bid = start([thought("가", A), thought("나", B)])
    with ideabatch.changing(bid) as b:
        ideabatch._freeze(b, ideabatch.FAILED)
    lead = part(frag(bid), "lead")
    assert "글을 못 썼다." in lead and "글 쓰는 세션이 끝나지 못했다" in lead and buttons(lead) == {"글 다시 쓰기": True}
    assert "이대로 만들어도 된다" in lead and "이 건은 받아쓴 그대로다" not in frag(bid)      # 첫 줄이 이미 말했다


def test_everything_dropped_and_back():
    _rids, bid = raws("가")
    assert act(bid, "out", no=1)[1]["ok"]
    html = frag(bid)
    assert 'data-phase="empty"' in html and "모두 뺐다" in html and "녹음은 그대로 있다" in html and buttons(row(html, 1)) == {"되돌리기": True}
    assert not any(buttons(part(html, "foot")).values())
    assert act(bid, "back", no=1)[1]["ok"] and 'data-phase="ready"' in frag(bid)


def test_some_failed(told, monkeypatch):
    _rids, bid = raws("가", "나", "다")
    act(bid, "edit", no=1, repo="none", fill=1)
    real = newissue.file
    monkeypatch.setattr(newissue, "file", lambda conn, **kw: newissue.Filed(None, "팀 서버가 답하지 않았다", 502) if kw["title"] == "나" else real(conn, **kw))
    assert press(bid)[0] == 200
    html = frag(bid)
    assert 'data-phase="part"' in html and "2건은 만들었고 1건은 못 만들었다." in part(html, "lead") and "또 생기지 않는다" in part(html, "lead")
    assert "못 만들었다. 팀 서버가 답하지 않았다" in text(row(html, 2)) and "im-err" in row(html, 2) and "고치기" in buttons(row(html, 2))
    assert "세션 뜸" in row(html, 1) and f'/issues/{items(bid)[0]["issue"]}"' in row(html, 1)
    foot = part(html, "foot")
    assert filled(foot) == ["안 된 1건 다시 만들기"] and "만든 2건은 그대로 둔다" in text(foot) and 'data-launch="1"' in foot and 'data-nos="2"' in foot
    monkeypatch.setattr(newissue, "file", real)
    assert press(bid)[1]["ok"] and count() == 3 and 'data-phase="done"' in frag(bid)


def test_done_counting_kept_and_wiped(told):
    rids, bid = raws("가", "나")
    press(bid, launch=0)
    html = frag(bid)
    assert 'data-phase="done"' in html and "이슈 2건을 만들었다." in part(html, "lead") and "세션 없이 만듦" in row(html, 1)
    assert 'data-soon="new"' in html and "data-seen=" in html and "세션은 띄우지 않았다" in text(part(html, "foot")) and "목록으로" in part(html, "foot")
    got = act(bid, "seen")[1]
    assert got["ok"] and 'data-soon="count"' in got["html"] and 'data-left="10"' in got["html"] and "data-seen=" not in got["html"]
    assert "녹음 2건을 10초 뒤 지운다. 이슈는 남는다" in text(got["strip"]) and buttons(got["strip"]) == {"남겨 두기": True}
    got = act(bid, "keep")[1]
    assert got["ok"] and "녹음 2건을 남겨 두었다" in text(got["strip"]) and buttons(got["strip"]) == {"지금 지우기": True} and here(*rids) == [True, True]
    got = act(bid, "wipe")[1]
    assert got["ok"] and "녹음 2건을 지웠다. 이슈는 그대로다" in text(got["strip"]) and not buttons(got["strip"]) and here(*rids) == [False, False]
    code, late = act(bid, "keep")
    assert code == 409 and not late["ok"] and late["message"]


def test_the_strip_of_several_batches(told):
    got = []
    for name in ("가", "나"):
        setting("thoughts.issue_text", "raw")
        got.append(start([thought(name, A if name == "가" else B)]))
        press(got[-1], launch=0)
        ideamake.seen(got[-1])
    html = mp.strip([ideabatch.load(b) for b in got], time.time())
    assert [f'data-bid="{b}"' in html for b in got] == [True, True] and html.count("남겨 두기") == 2
    assert mp.strip([], time.time()) == ""


def test_cut_in_the_middle(told):
    """콘솔이 죽었다 — 끝이 없는 회차이고 쥔 데가 없다. 그 뒤 5분 일이 회차를 닫아도 끊겼다고 말한다."""
    _rids, bid = raws("가", "나")
    act(bid, "edit", no=1, repo="none", fill=1)
    press_nos = [1, 2]
    rnd = {"nos": press_nos, "launch": True, "at": 1, "end": 0, "cut": False, "made": [], "rids": [], "due": 0, "kept": False, "done": [], "stay": []}
    put(bid, rounds=[rnd])
    html = frag(bid)
    assert 'data-phase="cut"' in html and "만들다 끊겼다. 안 된 것만 다시 만든다" in text(part(html, "lead")) and "data-seen=" in html
    assert filled(part(html, "foot")) == ["안 된 2건 다시 만들기"]
    act(bid, "seen")
    assert ideabatch.load(bid)["rounds"][0]["cut"] and 'data-phase="cut"' in frag(bid)
    assert press(bid)[1]["ok"] and count() == 2 and 'data-phase="done"' in frag(bid)


def test_a_session_that_never_got_its_word_can_be_tried_again(told):
    """이슈는 생겼는데 세션을 띄우다 죽었다."""
    _rids, bid = raws("가", "나")
    act(bid, "edit", no=1, repo="none", fill=1)
    press(bid)
    put(bid, no=2, ses="")
    html = frag(bid)
    assert 'data-phase="part"' in html and "이슈는 모두 생겼고 세션 1개를 못 띄웠다." in part(html, "lead") and "세션을 띄우다 끊겼다" in row(html, 2)
    assert filled(part(html, "foot")) == ["안 뜬 세션 1개 띄우기"]
    press(bid)
    assert count() == 2 and told[-1] == ([items(bid)[1]["issue"]], 2) and 'data-phase="done"' in frag(bid)


def test_made_only_is_not_an_unfinished_session(told):
    _rids, bid = raws("가", "나")
    act(bid, "edit", no=1, repo="none", fill=1)
    press(bid, launch=0)
    assert 'data-phase="done"' in frag(bid) and told == []


def test_making(monkeypatch):
    _rids, bid = raws("가", "나")
    act(bid, "edit", no=1, repo="edge", fill=1)
    shown = frag(bid)
    monkeypatch.setattr(ideabatch, "running", lambda b: True)
    html = frag(bid)
    assert 'data-phase="making"' in html and "떠나도 끝까지 만든다" in text(part(html, "lead")) and "만드는 중 0/2" in text(part(html, "foot"))
    assert "차례를 기다림" in row(html, 2) and "고치기" not in buttons(row(html, 2))
    code, got = act(bid, "go", no=["1", "2"], launch=1, see=see(shown))      # 도는 중에 또 눌렀다
    assert code == 200 and got["ok"] and 'data-phase="making"' in got["html"] and count() == 0
    code, got = act(bid, "edit", no=1, title="늦은 고침")
    assert code == 409 and "만드는 중" in got["message"]


def test_how_each_session_stands():
    _rids, bid = raws("가")
    press(bid, launch=0)
    for ses, why, want in (("wait", "", "자리를 기다림"), ("acct", "", "계정 여유를 기다림"), ("stop", "", "처리량 단계를 풀 때까지 기다림"), ("none", "", "세션 없이 만듦"),
                           ("none", "<까닭>", "세션 없이 만듦. &lt;까닭&gt;"), ("norepo", "", "저장소가 없어 세션은 안 뜸"), ("fail", "한도가 찼다", "세션이 아직 안 떴다. 한도가 찼다")):
        put(bid, no=1, ses=ses, why=why)
        assert want in row(frag(bid), 1), ses


def test_a_recording_already_inside_another_issue():
    rids, bid = raws("가", "나", many="one")
    press(bid, launch=0)
    made = items(bid)[0]["issue"]
    again = start([rids[0]])
    assert f"#{made}</a> 에도 들었다" in row(frag(again), 1)


# ── 누르기 ──────────────────────────────────────────────────────────────────


def test_only_a_person_presses(monkeypatch):
    rids, bid = raws("가")
    shown = see(frag(bid))
    monkeypatch.setattr(tracker, "by_hand_now", lambda: False)
    before = ideabatch.load(bid)
    for do in ("go", "seen", "keep", "wipe", "edit", "out", "back", "raw", "rewrite"):
        code, got = act(bid, do, no="1", launch=1, see=shown, title="세션이 고침")
        assert code == 403 and not got["ok"] and "사람이 화면에서" in got["message"]
    assert count() == 0 and ideabatch.load(bid) == before and here(*rids) == [True]


def test_no_such_batch():
    for path in ("20270101-000000-abcdef", "없는것", "..%2f", "20270101-000000-abcdef/x"):
        for q in ({}, {"frag": ["1"]}):
            assert mp.get(f"/thoughts/make/{path}", q, "tok")[0] == 404
        assert act(path, "go", no="1")[0] == 404


def test_a_broken_record_is_not_called_missing():
    _rids, bid = raws("가")
    with open(ideabatch._path(bid), "w", encoding="utf-8") as f:
        f.write("{")
    code, body, *_ = mp.get(f"/thoughts/make/{bid}", {}, "tok")
    assert code == 500 and "기록을 읽지 못했다" in body
    assert act(bid, "seen")[0] == 409


def test_edit_saves_and_never_overwrites_another_window():
    _rids, bid = raws("가")
    mark = re.search(r'data-sum="(\w+)"', row(frag(bid), 1)).group(1)
    code, got = act(bid, "edit", no=1, title="  고친  제목 ", body="한 줄\r\n둘째", sum=mark)
    assert code == 200 and (items(bid)[0]["title"], items(bid)[0]["body"]) == ("고친 제목", "한 줄\n둘째") and "고친 제목" in row(got["html"], 1)
    code, got = act(bid, "edit", no=1, title="옛 창의 제목", body="옛 창의 글", sum=mark)
    assert code == 409 and got["now"]["title"] == "고친 제목" and got["now"]["body"] == "한 줄\n둘째" and "다른 창" in got["message"]
    assert items(bid)[0]["title"] == "고친 제목"
    assert act(bid, "edit", no=1, title="고친 제목", body="한 줄\n둘째", sum=mark)[1]["ok"]      # 답을 잃고 다시 보낸 같은 글
    assert act(bid, "edit", no=1, title="이긴 글", body="나", sum=got["now"]["sum"])[1]["ok"] and items(bid)[0]["title"] == "이긴 글"
    code, got = fix(bid, 1, title=" ")
    assert code == 409 and "제목" in got["message"] and items(bid)[0]["title"] == "이긴 글"
    assert fix(bid, 1, body="")[1]["ok"] and items(bid)[0]["body"] == ""


@pytest.mark.parametrize("sent", [{"title": "덮는 제목"}, {"body": "덮는 글"}, {"title": "덮는 제목", "body": "덮는 글", "repo": "none"}, {}])
def test_text_that_does_not_say_what_it_was_written_over_is_refused(sent):
    """`sum` 이 없으면 어느 글을 고친 것인지 모른다 — 다른 창이 방금 저장한 글을 말없이 덮는다. 둘 다 지운 글은 칸이 하나도 안 온다."""
    _rids, bid = raws("가")
    fix(bid, 1, title="다른 창의 제목", body="다른 창의 글")
    code, got = act(bid, "edit", no=1, **sent)
    it = items(bid)[0]
    assert code == 409 and (it["title"], it["body"], it["repo"]) == ("다른 창의 제목", "다른 창의 글", "")
    assert got["now"] == {"title": "다른 창의 제목", "body": "다른 창의 글", "sum": ideabatch.mark(it)} and "저장하지 않았다" in got["message"]


def test_a_text_left_blank_is_said():
    """글을 다 지우면 제목만으로 이슈가 된다 — 그 건이 그렇게 말한다."""
    _rids, bid = raws("가")
    assert mp.BLANK not in row(frag(bid), 1)
    fix(bid, 1, body="")
    assert mp.BLANK in row(frag(bid), 1)


def test_making_what_was_not_on_the_screen_is_refused():
    """다른 창에서 글이 바뀌었다 — 사람이 못 읽은 글로 이슈가 생기지 않는다."""
    _rids, bid = raws("가", "나")
    old = see(frag(bid))
    fix(bid, 2, title="다른 창에서 고침")
    code, got = act(bid, "go", no=["1", "2"], launch=0, see=old)
    assert code == 409 and "다시 읽고" in got["message"] and count() == 0 and "다른 창에서 고침" in got["html"]
    assert act(bid, "go", no=["1", "2"], launch=0, see=see(got["html"]))[0] == 200 and count() == 2
    code, got = act(bid, "go", no=["1", "2"], launch=0, see=old)            # 답을 잃고 다시 눌렀다
    assert code == 200 and got["ok"] and count() == 2 and len(ideabatch.load(bid)["rounds"]) == 1


def test_raw_and_rewrite(ran, live):
    bid = start([thought("가", A), thought("나", B)])
    got = act(bid, "raw")[1]
    assert got["ok"] and 'data-phase="ready"' in got["html"] and "글 다시 쓰기" in got["html"]
    code, got = act(bid, "rewrite", who="acct:남의 계정", see=see(frag(bid)))
    assert code == 409 and got["message"] and len(ran) == 1
    fix(bid, 1, title="고쳐 둔 글")
    assert 'data-edited="1"' in part(frag(bid), "lead")                      # 누르면 고친 글도 바뀐다고 묻는다
    assert act(bid, "rewrite", who=tidy.reader()["key"], see=see(frag(bid)))[1]["ok"] and len(ran) == 2 and 'data-phase="writing"' in frag(bid)


def test_text_that_was_all_erased_is_saved_as_empty():
    """콘솔의 폼 읽기는 빈 칸을 아예 안 넘긴다."""
    _rids, bid = raws("가")
    fix(bid, 1, body="지울 글")
    mark = re.search(r'data-sum="(\w+)"', row(frag(bid), 1)).group(1)
    assert act(bid, "edit", no=1, title="제목", sum=mark)[0] == 200 and (items(bid)[0]["title"], items(bid)[0]["body"]) == ("제목", "")
    mark = re.search(r'data-sum="(\w+)"', row(frag(bid), 1)).group(1)
    code, got = act(bid, "edit", no=1, body="글만", sum=mark)
    assert code == 409 and "제목" in got["message"] and items(bid)[0]["body"] == ""


def test_text_changed_just_before_the_making_starts(monkeypatch):
    """견준 뒤 만들기가 잠그기 전에 다른 창의 고침이 들어왔다 — 잠근 뒤에 한 번 더 견준다. 여기서는 진짜 `go` 를 부른다."""
    _rids, bid = raws("가")
    shown = see(frag(bid))

    def late(bid, nos, launch, same):
        ideabatch.edit(bid, 1, title="막 고친 제목")
        return GO(bid, nos, launch, same)
    monkeypatch.setattr(ideamake, "go", late)
    code, got = act(bid, "go", no="1", launch=0, see=shown)
    assert code == 409 and "막 고친 제목" in got["html"] and count() == 0 and not ideabatch.running(bid) and not ideabatch.load(bid)["rounds"]


def test_put_back_after_making_is_not_a_failure():
    """뺐던 건을 만든 뒤에 되돌렸다 — 못 만든 것이 아니고, 이미 이슈인 것이 있으니 「이슈는 아직 없다」도 아니다."""
    _rids, bid = raws("가", "나")
    act(bid, "out", no=2)
    press(bid, launch=0)
    html = act(bid, "back", no=2)[1]["html"]
    assert 'data-phase="ready"' in html and "1건은 이미 이슈다" in part(html, "lead") and "아직 없다" not in part(html, "lead")
    assert press(bid, launch=0)[0] == 200 and count() == 2


def test_stopped_before_the_round_was_written():
    """DB 를 못 열어 회차도 못 적고 멈췄다 — 까닭은 건에 있고 단추 둘이 다시 선다."""
    _rids, bid = raws("가")
    put(bid, no=1, why=ideamake.STOPPED.format("OperationalError"))
    html = frag(bid)
    assert 'data-phase="ready"' in html and "만들다 멈췄다(OperationalError)" in row(html, 1) and "만들기만" in buttons(part(html, "foot"))


def test_the_routes_do_not_overlap():
    assert mp.takes("/thoughts/make/20270101-000000-abcdef") and mp.takes("/thoughts/make/1")
    assert not any(map(mp.takes, ("/thoughts/make", "/thoughts/make/", "/thoughts/make/text", "/thoughts/make/again", "/thoughts/make/delete", "/thoughts/make/a/b", "/thoughts/x")))


# ── 시작 ────────────────────────────────────────────────────────────────────


def test_start_answers_with_the_page(ran, monkeypatch):
    rid = thought("가", A)
    form = {"pick": [rid], "many": ["each"], "who": [tidy.reader()["key"]]}
    monkeypatch.setattr(ui, "shown_scope", lambda: "edge")
    monkeypatch.setattr(newissue, "_pick_parts", lambda: ([{"key": "edge", "name": "엣지", "can_launch": True, "other": "", "state": "ok", "path": "~/edge"}], {"edge": "팀"}))
    code, body, kind = mp.post_start("/thoughts/make", form, "tok")
    got = json.loads(body)
    assert code == 200 and kind == "application/json" and got["href"] == ui.addr(f"/thoughts/make/{got['id']}") and items(got["id"])[0]["repo"] == "edge"
    html = frag(got["id"])
    assert "엣지" in row(html, 1) and "팀 이슈가 된다. 팀 기록은 지우지 못한다" in row(html, 1)
    assert json.loads(mp.post_start("/thoughts/make", form, "tok")[1])["id"] == got["id"] and len(ran) == 1
    code, body, _ = mp.post_start("/thoughts/make", {**form, "pick": [thought("나", B)], "who": ["acct:남"]}, "tok")
    got = json.loads(body)
    assert code == 409 and got["error"] == "who" and got["reader"] and "data-th-if" in got["who_html"]
    assert mp.post_start("/thoughts/make", {"many": ["each"]}, "tok")[0] == 409
    assert mp.post_start("/thoughts/make", {**form, "many": ["셋씩"]}, "tok")[0] == 400


def test_the_sound_of_a_recording_still_answers():
    rid = thought("가", A)
    with open(thoughts._path(rid, "audio.ogg"), "wb") as f:       # `thought` 는 글만 둔다
        f.write(b"OggS")
    assert mp.get(f"/thoughts/{rid}/audio", {}, "tok")[0] == 200 and mp.get("/thoughts/없다/audio", {}, "tok")[0] == 404
    assert thoughts.load_meta(rid)


def test_the_page_carries_the_repo_sheet_and_the_seed(monkeypatch):
    _rids, bid = raws("가")
    html = draw(bid)
    assert "data-im-repos" in html and 'class="rk-picks' in html and f'data-seed="b-{bid}-1"' in html and "새 이슈 창" not in frag(bid)
    assert newissue._SEED_REF.fullmatch(f"b-{bid}-1")
