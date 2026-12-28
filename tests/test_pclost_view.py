"""끊긴 PC 의 화면(이슈 #20676 판 7) — 앞일의 글, 두 단추와 물음, `/issues?pc=`, 거절이 서는 자리."""
import re
import time

import pytest

import defaults
import flow_view
import issuegroup
import pc_view
import pclink
import pclost_view as lv
import pcmove
import sessguard
import tracker
from test_pcleave import A, alive, conn, far_row, local, new, ready, site, two, wd  # noqa: F401 — 픽스처
from test_pcmove_facts import cap, hold, worker_known  # noqa: F401
from test_pcmove_mark import cut, link, lost  # noqa: F401


def box(conn, iid):  # noqa: F811
    return lv.detail(conn, "T", iid, time.time())


def press(conn, iid, choice, **more):  # noqa: F811
    met = pcmove.met_of(pcmove._link("w1"))                    # 방금 그린 화면의 표지
    return lv.handle({"pc": "w1", "issue": str(iid), "choice": choice, "met": met, **more}, token="T", by="나", now=time.time())


def text(h):
    return re.sub(r"\s+", " ", re.sub(r"<(style|script)>.*?</\1>|<[^>]+>", " ", h, flags=re.S))


def on(h):
    return re.findall(r'value="([\w-]+)" aria-pressed="true"', h)


def test_when_it_will_move_is_said_and_that_side_is_pressed(conn, lost):  # noqa: F811
    cap(A, 2)
    link(ago=600)
    got = box(conn, lost)
    assert re.search(r"\d\d:\d\d 에 옮긴다", text(got)) and on(got) == ["move"] and "꺼진 것을 봤나" not in got
    err, got, back = press(conn, lost, "wait")
    assert (err, back) == ("", f"/issues/{lost}") and on(got) == ["wait"] and "w1 이 켜지면 이어 간다" in text(got) and "이 이슈만 따로 골랐다" in got
    err, got, _b = press(conn, lost, "clear")
    assert not err and on(got) == ["move"] and "따로 골랐다" not in got


def test_a_session_that_may_not_stop_asks_first(conn, lost):  # noqa: F811
    link(ago=None)
    got = box(conn, lost)
    assert "꺼진 것을 봤나?" in got and "옮길지 고를 차례" in got and on(got) == []
    err, got, _b = press(conn, lost, "move")
    assert err == lv.ASK_FIRST and 'role="alert"' in got and lv.ASK_FIRST in got and tracker.pc_moves(conn, "w1") == []
    err, got, _b = press(conn, 0, "move")                       # PC 전체도 같다
    assert err == lv.ASK_FIRST
    err, got, _b = press(conn, lost, lv.SEEN)
    assert not err and on(got) == ["move"] and "꺼진 것을 봤다고 골라 다음 점검에 옮긴다" in text(got) and "꺼진 것을 봤나?" not in got
    assert tracker.pc_moves(conn, "w1")[0]["choice"] == pcmove.SEEN_OFF


def test_every_reason_has_words_and_its_buttons(conn, lost):  # noqa: F811
    cap(A, 2)
    link(ago=600)
    x = pcmove.facts(conn, time.time())["w1"]["issues"][lost]
    now = time.time()

    def g(**k):
        return lv.plan("w1", 7, {**x, **k}, now)
    for k, kind, can, ask, word in ((dict(), "soon", True, False, "옮긴다"), (dict(to=False), "wait", False, False, "기다린다"), (dict(hub=True), "hold", False, False, "기다린다"),
                                    (dict(on="sometimes"), "ask", True, False, "고를 차례"), (dict(terminal=True), "ask", True, True, "고를 차례"), (dict(hand=True, age=None), "ask", True, True, "고를 차례"),
                                    (dict(age="unknown"), "hold", False, False, "기다린다"), (dict(choice="wait"), "wait", True, False, "기다린다"),
                                    (dict(age=3000, stuck={"stuck": 1, "why": "자리가 차 있다"}), "stuck", True, False, "못 옮겼다")):
        got = g(**k)
        assert (got["kind"], got["can"], got["ask"]) == (kind, can, ask) and word in got["word"] and got["say"], (k, got)
    assert "자리가 차 있다" in g(age=3000, stuck={"stuck": 1, "why": "자리가 차 있다"})["say"]
    assert "#7 은" in g(terminal=True)["say"]


def test_the_page_of_one_pc_says_what_became_of_it(conn, lost, monkeypatch):  # noqa: F811
    cap(A, 2)
    link(ago=600)
    head, ids = lv.picked("T", "w1", time.time())
    assert "부터" in text(head) and "이슈 1개를 옮긴다" in text(head) and ids == {lost} and on(head) == ["move"]
    head, ids = lv.picked("T", "nowhere-pc", time.time())
    assert "nowhere-pc 이라는 PC 가 없다" in text(head) and ids == set()
    assert "관제소 PC 다" in text(lv.picked("T", conn.execute("SELECT name FROM pc WHERE ssh='local'").fetchone()[0], time.time())[0])
    hold(monkeypatch)
    link(state=pclink.LINKED, alive=True)
    alive("w1")
    head, ids = lv.picked("T", "w1", time.time())
    assert "이어져 있다" in text(head) and lost in ids and "<form" not in head
    link(state=pclink.HELD, alive=True)
    assert "옮긴 세션을 멈추는 중이다" in text(lv.picked("T", "w1", time.time())[0]) and "옮긴 세션을 멈추는 중이다" in text(lv.bands("T", time.time(), "pc"))
    link(state=pclink.HELD, alive=True, why="옮긴 세션이 안 멈춘다: aaaaaaaa(권한이 없다)")
    assert "옮긴 세션이 안 멈춘다: aaaaaaaa(권한이 없다)" in text(lv.bands("T", time.time(), "set"))
    conn.execute("DELETE FROM pc WHERE name='w1'")
    conn.commit()
    head, ids = lv.picked("T", "w1", time.time())
    assert "등록에서 뺀 PC" in text(head) and lost in ids


def test_a_moved_issue_says_from_where_to_where(conn, lost):  # noqa: F811
    cap(A, 2)
    link(ago=3000)
    pcmove.mark(conn, lost, "w1", "w2", time.time())
    assert "w1 에서 w2 로 옮겨 왔다" in text(box(conn, lost))
    rows = [{"iid": lost, "bucket": "run"}]
    lv.attach(conn, rows, time.time())
    assert rows[0]["lostpc"] == {"moved": "w1 에서 w2 로 옮겨 왔다", "why": ""}
    from test_flow_view import NOW, _tpl
    row = _tpl(lost, "run")
    lv.attach(conn, [row], time.time())
    lv.attach(conn, [row], time.time())
    assert text(flow_view.row_html(row, token="T", now=NOW)).count("w1 에서 w2 로 옮겨 왔다") >= 1 and row["note"].count("w1 에서 w2 로 옮겨 왔다") == 1
    head, ids = lv.picked("T", "w1", time.time())
    assert lost in ids and "w2 로 옮긴 이슈" in text(head)
    err, got, _b = press(conn, lost, "wait")
    assert "이미 옮겼다" in err and err in got


def test_a_row_of_a_lost_pc_waits_for_the_console_to_move_it(conn, lost):  # noqa: F811
    cap(A, 2)
    link(ago=600)
    row = {"iid": lost, "bucket": "run", "lost": True, "member_ids": []}
    me = {"iid": lost, "bucket": "me", "lost": True}
    lv.attach(conn, [row, me], time.time())
    assert flow_view.slot_of(row) == "pc" and flow_view.slot_of(me) == "me" and "옮긴다" in row["pc_short"]
    assert issuegroup.group_of(row) == "resv" and issuegroup.fact(row, "resv") == ("다른 PC 로 옮긴다", "")


def test_the_lost_pc_row_stands_reserved_and_the_filter_keeps_only_that_pc(conn, lost):  # noqa: F811
    from test_flow_view import NOW, _tpl
    cap(A, 2)
    link(ago=600)
    rows = [_tpl(lost, "run", lost=True, pc="w1", pc_note="", pc_short=""), _tpl(lost + 1000, "run", grp={"group": "work", "kind": "working"})]
    lv.attach(conn, rows, time.time())
    where = lambda h: {k: re.findall(r'data-key="([^"]+)"', sec) for k, sec in re.findall(r'<section [^>]*id="wf-g-(\w+)"(.*?)</section>', h, re.S)}  # noqa: E731
    h = flow_view.render_list(rows, token="T", now=NOW)
    # 관제소가 옮길 것은 이슈마다 예약에 선다 — 내가 고를 것만 PC 하나에 한 줄이다(`test_group_view`)
    assert where(h) == {"me": [], "run": [f"issue-{lost + 1000}"], "resv": [f"issue-{lost}"]} and "다른 PC 로 옮긴다" in h
    h = flow_view.render_list(rows, token="T", now=NOW, pick=frozenset({lost}))
    assert where(h) == {"resv": [f"issue-{lost}"]}                          # PC 의 형편은 위의 띠가 말한다
    assert "이 PC 의 열린 이슈가 없다" in flow_view.render_list(rows, token="T", now=NOW, pick=frozenset())
    assert "옮긴다" not in flow_view.render_list(rows[1:], token="T", now=NOW)


def test_a_short_cut_changes_nothing_on_the_screen(conn, lost, monkeypatch):  # noqa: F811
    real = pcmove.facts
    monkeypatch.setattr(pcmove, "facts", lambda *a, **k: {pc: {**f, "heard": 40} for pc, f in real(*a, **k).items()})
    row = {"iid": lost, "bucket": "run", "lost": True}
    lv.attach(conn, [row], time.time())
    assert "lostpc" not in row and box(conn, lost) == "" and lv.bands("T", time.time(), "pc") == ""


def test_pc_card_and_status_page_show_the_band_and_come_back_there(conn, lost):  # noqa: F811
    cap(A, 2)
    link(ago=600)
    for at, back in (("set", "/settings#sec-pc"), ("pc", "/infra/pc")):
        h = lv.bands("T", time.time(), at)
        assert f'name="at" value="{at}"' in h and "이슈 1개 보기" in h
        assert press(conn, 0, "wait", at=at)[2] == back
    assert press(conn, 0, "wait", at="//evil")[2] == lv.href("w1")
    assert "고를 수 없는 값이다" in press(conn, 0, "rm")[1] and "고를 수 없는 값이다" in press(conn, "x", "wait")[1]


def test_without_another_session_pc_nothing_is_read(site, monkeypatch):  # noqa: F811
    sql = []
    c = tracker.connect()
    c.execute("DELETE FROM pc WHERE ssh<>'local'")
    c.commit()
    os_want = pclink.wanted(c)
    pclink._put_want(os_want)
    c.set_trace_callback(sql.append)
    rows = [{"iid": 1, "bucket": "run"}]
    lv.attach(c, rows, time.time())
    assert lv.detail(c, "T", 1, time.time()) == "" and rows == [{"iid": 1, "bucket": "run"}] and sql == []
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 열었다"))
    assert pc_view._lost_bands("T", [{"ssh": "local", "jobs": "session"}, {"ssh": "x", "jobs": "run"}], time.time(), "pc") == ""
    c.close()


def test_a_leaving_pc_offers_to_move_now(conn, two, monkeypatch):  # noqa: F811
    import pcleave
    import pcs
    new(conn, A, pc="w1")
    alive("w1", far_row(A))
    away = [""]
    monkeypatch.setattr(sessguard, "away_why", lambda pc: away[0])
    pcleave.start(conn, "w1", delete=True, now=time.time())
    row = pcs.get(conn, "w1")

    def body():
        f = {"leave": pcleave.view(conn, pcs.get(conn, "w1"))}
        return pc_view._leave_body("T", {**dict(row), "reach": True}, f, time.time())
    h = body()
    assert "지금 옮긴다" in h and 'name="how" value="move"' in h and 'name="del" value="1"' in h        # 끝난 뒤 지우기로 한 것은 그대로 둔다
    pcs.handle_form("leave", {"name": ["w1"], "how": ["move"], "del": ["1"]}, by="나", now=time.time())
    h = body()
    assert 'value="move"' not in h and "「지금 옮긴다」를 골랐다" in h
    away[0] = "w1 이 닿지 않는다"                                # 닿지 않는 동안에는 못 멈춘다
    h = body()
    assert "다시 닿으면 옮긴다" in h and "하나씩 멈추고" not in h and lv.href("w1") in h
    pcs.handle_form("leave", {"name": ["w1"], "how": ["wait"], "del": ["1"]}, by="나", now=time.time())
    h = body()
    assert "지금 옮긴다" not in h and "세션을 못 멈춘다" in h and lv.href("w1") in h


# ── 두 세션을 막는 물음 ─────────────────────────────────────────────────────

B = "bbbbbbbb-0000-4000-8000-000000000002"


@pytest.fixture
def mixed(conn, lost):  # noqa: F811
    """w1 에 스스로 멈추는 이슈 하나(`lost`)와 물어야 하는 이슈 하나(옛 훅)."""
    cap(A, 2)
    other = new(conn, B, pc="w1")
    conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
    conn.commit()
    cut("w1", far_row(A), far_row(B))
    link(ago=600, met="m1", back="b1")
    return lost, other


def verdicts(conn):  # noqa: F811
    return pcmove.found(pcmove.facts(conn, time.time()))["w1"]


def test_a_mixed_pc_keeps_asking_and_can_be_moved_as_a_whole(conn, mixed):  # noqa: F811
    safe, other = mixed
    assert verdicts(conn) == {safe: (pcmove.NOTHING, "early"), other: (pcmove.ASKING, "old")}
    h = lv.bands("T", time.time(), "pc")
    assert "꺼진 것을 봤나?" in h and on(h) == []
    err, h, _b = press(conn, 0, "move")
    assert err == lv.ASK_FIRST and "꺼진 것을 봤나?" in h and tracker.pc_moves(conn, "w1") == []
    err, h, _b = press(conn, 0, lv.SEEN)
    assert not err and on(h) == ["move"] and "꺼진 것을 봤나?" not in h and verdicts(conn)[other] == (pcmove.MOVING, "asked")
    assert not press(conn, other, "wait")[0]                   # 이슈에서 기다리게 고른 것은 PC 전체의 물음에 안 든다
    assert "꺼진 것을 봤나?" not in lv.bands("T", time.time(), "pc") and not press(conn, 0, "move")[0]
    assert "꺼진 것을 봤나?" in box(conn, other)


def test_move_chosen_while_all_were_safe_does_not_cover_what_turns_unsafe(conn, lost):  # noqa: F811
    cap(A, 2)
    link(ago=600, met="m1", back="b1")
    assert not press(conn, 0, "move")[0] and verdicts(conn)[lost] == (pcmove.NOTHING, "early")
    cap(A, 1)
    link(ago=3000, met="m1", back="b1")
    assert verdicts(conn)[lost] == (pcmove.ASKING, "old")
    h = lv.bands("T", time.time(), "pc")
    assert "꺼진 것을 봤나?" in h and on(h) == [] and "꺼진 것을 봤나?" in box(conn, lost)
    with pytest.raises(pcmove.CameBack, match="꺼진 것을 본 사람이 없다"):
        pcmove.mark(conn, lost, "w1", "w2", "t", sure=True)


@pytest.mark.parametrize("how", ["facts", "issues"])
def test_move_is_not_taken_when_it_could_not_be_read(conn, lost, monkeypatch, how):  # noqa: F811
    cap(A, 2)
    link(ago=600)
    real = pcmove.facts

    def facts(*a, **k):
        if how == "facts":
            raise OSError("못 읽었다")
        return {pc: {**f, "issues": None if f["lost"] else {}} for pc, f in real(*a, **k).items()}
    monkeypatch.setattr(pcmove, "facts", facts)
    err, h, _b = press(conn, 0, "move")
    assert err == lv.UNREAD and err in h and tracker.pc_moves(conn, "w1") == []
    assert press(conn, 0, "wait")[0] == ""                     # 기다리는 것은 모를 때도 받는다


def test_an_unsafe_issue_with_nowhere_to_go_is_asked_too(conn, mixed, monkeypatch):  # noqa: F811
    real = pcmove._issues
    monkeypatch.setattr(pcmove, "_issues", lambda *a: {i: {**x, "to": i != mixed[1]} for i, x in real(*a).items()})
    assert press(conn, 0, "move")[0] == lv.ASK_FIRST and "꺼진 것을 봤나?" in lv.bands("T", time.time(), "pc")


def test_a_box_drawn_in_an_earlier_loss_decides_nothing(conn, lost):  # noqa: F811
    link(ago=None, met="m1", back="b1")
    old = re.search(r'name="met" value="([^"]*)"', box(conn, lost))[1]
    assert old == "m1"
    link(ago=None, met="m2", back="b2")
    for v in (lv.SEEN, "wait", "clear"):
        err, h, _b = press(conn, lost, v, met=old)
        assert "그사이 w1 의 형편이 바뀌었다" in err and err in h and 'value="m2"' in h, v
    assert tracker.pc_moves(conn, "w1") == []
    form = {"pc": "w1", "issue": "0", "choice": lv.SEEN}
    assert "형편이 바뀌었다" in lv.handle(form, token="T", by="나", now=time.time())[0]            # 표지가 없는 폼도 낡은 것이다
    assert not press(conn, lost, lv.SEEN)[0]


def test_what_was_seen_off_moves_at_the_next_check(conn, lost):  # noqa: F811
    cap(A, 1)
    link(ago=600)
    press(conn, lost, lv.SEEN)
    now = time.time()
    x = pcmove.facts(conn, now)["w1"]["issues"][lost]
    soon = pcmove.due_text(pcmove.due(pcmove.MOVE_SEC, now, pcmove.last_check(now)), now)
    assert lv.plan("w1", lost, x, now)["word"] == f"{soon} 옮긴다" != f"{lv.due(x, now)} 옮긴다"


def test_a_box_with_buttons_comes_before_the_line_of_a_move(conn, lost, monkeypatch):  # noqa: F811
    cap(A, 2)
    link(ago=600)
    real = pcmove.facts

    def facts(*a, **k):
        got = real(*a, **k)
        return {"w0": {**got["w1"], "issues": {}, "moved": [lost]}, **got}
    monkeypatch.setattr(pcmove, "facts", facts)
    monkeypatch.setattr(lv, "_moves", lambda conn, pc, back=False: {lost: "w1"} if pc == "w0" else {})
    assert "<form" in box(conn, lost)


def test_the_link_says_why_a_choice_will_not_be_taken(conn, lost, monkeypatch):  # noqa: F811
    hold(monkeypatch)
    link(ago=600, holds=None)
    h = box(conn, lost)
    assert "다리가 옛 코드라" in h and "<form" not in h and "다리가 옛 코드라" in lv.bands("T", time.time(), "pc")
    link(ago=600, state=pclink.REFUSED, why="로그인 거절")
    assert "다리에 답한다. 켜져 있다" in box(conn, lost)


# ── 대화 화면, 하단의 수, 알림 ──────────────────────────────────────────────

def test_the_talk_screen_has_one_line_that_opens_the_same_box(conn, lost):  # noqa: F811
    cap(A, 2)
    link(ago=600)
    h = lv.talk_box(conn, "T", lost, time.time())
    assert h.startswith("<details") and "<script" not in h and f'data-pcm-box="w1/{lost}"' in h and re.search(r"\d\d:\d\d 에 옮긴다 고르기", text(h))
    before = lv.mark(conn, "w1", lost)
    press(conn, lost, "wait")
    assert lv.mark(conn, "w1", lost) != before and "w1 을 기다린다 고르기" in text(lv.talk_box(conn, "T", lost, time.time()))
    assert lv.talk_box(conn, "T", lost + 1000, time.time()) == ""


def test_a_pc_waiting_for_my_choice_counts_as_one(conn, mixed):  # noqa: F811
    rows = [{"iid": i, "key": f"issue-{i}", "free": False, "bucket": "run", "lost": True, "kind": "work", "repo": "edge"} for i in mixed]
    lv.attach(conn, rows, time.time())
    assert [r["key"] for r in flow_view.me_order(rows)] == ["pc:w1"] and flow_view.tab_counts(rows)["work"]["n"] == 1
    press(conn, 0, lv.SEEN)
    lv.attach(conn, rows, time.time())
    assert flow_view.me_order(rows) == [] and flow_view.tab_counts(rows)["work"]["n"] == 0


def test_the_buttons_of_the_alert_only_point(conn, mixed):  # noqa: F811
    import selfcheck
    url = "https://h/issues?pc=w1"

    def acts():
        return [(a["label"], a["url"]) for a in selfcheck._pick_actions(pcmove.facts(conn, time.time())["w1"], url)]
    assert acts() == [("옮긴다", url + "&pick=move"), ("기다린다", url + "&pick=wait"), ("이슈 보기", url)]
    press(conn, mixed[1], "wait")
    assert acts() == [("기다린다", url + "&pick=wait"), ("이슈 보기", url)]
    press(conn, 0, "wait")
    assert acts() == [] and all(lv.SEEN not in u for _l, u in acts())


def test_a_moved_issue_that_could_not_be_launched_says_why_everywhere(conn, lost, monkeypatch):  # noqa: F811
    """옮긴 PC 가 돌아온 뒤에도 뜰 때까지 말한다."""
    cap(A, 2)
    pcmove.mark(conn, lost, "w1", "w2", "2026-12-26T10:00:00", more='{"launch": 1, "failed": "로그인이 풀렸다"}')
    why = "로그인이 풀렸다. 고친 뒤 사람이 띄운다"
    monkeypatch.setattr(pcmove, "_unstarted", lambda c: [(tracker.pc_moves(c, "w1")[0], "로그인이 풀렸다", True)])
    for _again in range(2):
        assert "w1 에서 w2 로 옮겨 왔다" in text(box(conn, lost)) and why in text(box(conn, lost))
        row = {"iid": lost, "bucket": "wait"}
        lv.attach(conn, [row], time.time())
        assert row["note"] == ["w1 에서 w2 로 옮겨 왔다 · 다음 회차를 못 띄웠다"] and why in lv.row_box(row, "T", time.time()) and row["bucket"] == "me"
        head, ids = lv.picked("T", "w1", time.time())
        assert why in text(head) and lost in ids
        hold(monkeypatch)
        link(state=pclink.LINKED, alive=True)
        alive("w1")


def test_a_choice_wakes_the_menu_number(conn, lost):  # noqa: F811
    before = lv.tally_mark(conn)
    assert before[0] == ("w1",) and before == lv.tally_mark(conn)
    press(conn, lost, "wait")
    assert lv.tally_mark(conn) != before
