"""요청 이슈의 머리 줄과 결정 링크(이슈 #20494 판 3 Task 6, 정한 것 10).

사본 행이 있는 이슈(팀원 요청)는 이슈 세션을 띄울 자리가 아니다. 머리의 「대기 — 아직 안 띄웠다 · 띄우기」·「세션 못 띄움」 줄과
「결정 N건이 답을 기다린다」 대신 요청 상태 한 줄을 세우고(받은 사람 「내가 답할 차례 · 요청 카드에서 답하기」, 물은 사람
「<받은 사람> 님의 답을 기다린다」), 링크는 `#ask-card` 다. 사슬 칸의 「결정에 답하기」, 메뉴 숫자(`menucount`), 만든 이슈 화면
(`made_view`)의 결정 링크도 요청 이슈면 요청 카드로 간다. 요청이 아닌 이슈의 머리는 그대로다."""
import re

import pytest

import askcard
import chain_state
import issues
import made_view
import menucount
import next_view
import tracker
from ask_copy_fixture import apply_changes, at, console, console_at, send_changes, set_state

ASK = 5101
CARD = f"/issues/{ASK}#ask-card"


def _names(conn):
    conn.executemany("INSERT INTO team_person(login, name, updated) VALUES (?, ?, 'x')", [("alice", "이상민"), ("bob", "박지훈")])
    conn.commit()


@pytest.fixture
def alice_db(tmp_path):
    c = console_at(tmp_path / "alice.db", "alice")
    _names(c)
    yield c
    c.close()


@pytest.fixture
def bob_db(tmp_path):
    c = console_at(tmp_path / "bob.db", "bob")
    _names(c)
    yield c
    c.close()


@pytest.fixture
def sent(alice_db, bob_db):
    changes = send_changes(ASK, "alice", "bob", 2)
    apply_changes(alice_db, changes, "alice")
    apply_changes(bob_db, changes, "bob")
    return changes


def head(conn, iid):
    return next_view.render_head_for(conn, iid, token="tok", registry=([], ""))


def text(html):
    html = re.sub(r"<script.*?</script>", "", html, flags=re.S)
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


LAUNCHY = ("아직 안 띄웠다", "세션 못 띄움", "내가 답해야 넘어간다", "답 기다림 외", "띄우기")


def _no_launch(line):
    t = text(line)
    assert not [w for w in LAUNCHY if w in t], t
    assert not re.search(r"결정 \d+건이 답을 기다린다", t), t
    assert "play_arrow" not in line and "#idec" not in line and 'class="rk-where"' not in line


def test_received_ask_head_has_no_launch_line(bob_db, sent):
    line, fold, out = head(bob_db, ASK)
    _no_launch(line)
    t = text(line)
    assert "내가 답할 차례" in t and "요청 카드에서 답하기" in t
    assert f'href="{CARD}"' in line and 'data-pact="id-go"' in line             # 떠 있는 메뉴 「이 화면」 칸도 카드로 간다
    assert (fold, out) == ("", False)                                          # 「옵션 바꿔 띄우기」 접이도 없다


def test_received_ask_head_on_the_full_page(sent, tmp_path, monkeypatch):
    """상세 쪽이 그린 머리와 조각(`todoline`)이 다시 그린 머리가 같은 갈래다."""
    import console as console_mod
    from helpers import LiveConsole
    c = console("bob")
    _names(c)
    apply_changes(c, sent, "bob")
    monkeypatch.setattr(console_mod, "_read_token", lambda: "tok")
    with LiveConsole() as h:
        code, page = h.get(f"/issues/{ASK}")
        assert code == 200
        line = page[page.index('id="launch"'):page.index('class="mp-slot"')]
        _no_launch(line)
        assert "내가 답할 차례" in text(line) and f'href="{CARD}"' in line
        code, frag = h.get(f"/issues/{ASK}/todoline?seen=none")
        assert code == 200 and "내가 답할 차례" in text(frag)
        _no_launch(frag)
    c.close()


def test_asker_head_says_waiting_for_teammate(alice_db, sent):
    line, fold, out = head(alice_db, ASK)
    _no_launch(line)
    t = text(line)
    assert "박지훈 님의 답을 기다린다" in t and "내가 답할 차례" not in t
    assert f'href="{CARD}"' in line and fold == ""
    # 되물음이 오면 물은 사람 차례다
    set_state(alice_db, ASK, "asked_back", turned_at=at(1))
    line, _fold, _out = head(alice_db, ASK)
    t = text(line)
    assert "박지훈 님이 되물었다" in t and "요청 카드에서 답하기" in t
    _no_launch(line)


def test_receiver_head_after_asking_back(bob_db, sent):
    set_state(bob_db, ASK, "asked_back", turned_at=at(1))
    line, _fold, _out = head(bob_db, ASK)
    t = text(line)
    assert "이상민 님의 설명을 기다린다" in t and "내가 답할 차례" not in t and f'href="{CARD}"' in line
    _no_launch(line)


def test_closed_ask_issue_keeps_the_done_head(bob_db, sent):
    bob_db.execute("UPDATE issue SET state='done', done_at=? WHERE id=?", (at(0), ASK))
    bob_db.commit()
    line, _fold, _out = head(bob_db, ASK)
    assert "끝남 · " in text(line) and "내가 답할 차례" not in text(line)


def test_plain_issue_head_unchanged(alice_db, sent):
    iid = tracker.create(alice_db, "보통 이슈", size="S")
    assert askcard.head(alice_db, iid) is None
    line, fold, out = head(alice_db, iid)
    t = text(line)
    assert "대기 — 아직 안 띄웠다" in t and "play_arrow" in line and "#ask-card" not in line
    assert fold and out is True
    # 결정이 있는 보통 이슈 — 일반 결정 길 그대로
    tracker.add_decision(alice_db, iid, title="내 물음", body="b", options=())
    line, _fold, _out = head(alice_db, iid)
    assert "#ask-card" not in line and "요청 카드" not in text(line) and "내가 답할 차례" not in text(line)


def test_chain_and_menu_links_go_to_the_card(bob_db, sent):
    # 메뉴 숫자 「답할 결정」 — 요청 이슈 행은 요청 카드, 보통 이슈 행은 대화 면의 결정
    plain = tracker.create(bob_db, "보통 이슈", size="S")
    did = tracker.add_decision(bob_db, plain, title="내 물음", body="b", options=())
    rows = menucount.decision_count(bob_db).rows
    hrefs = {r["iid"]: r["href"] for r in rows}
    assert hrefs[ASK] == CARD and hrefs[plain] == f"/issues/{plain}/talk#dec-{did}"
    # 사슬 칸 「결정에 답하기」
    st = chain_state.build(bob_db, ASK, work=True)
    issues.chain_mark_asks(bob_db, st)
    html = issues._chain_state_lines(st, iid=ASK)
    assert "결정에 답하기" in html and f'href="{CARD}"' in html and "#idec" not in html
    st = chain_state.build(bob_db, plain, work=True)
    issues.chain_mark_asks(bob_db, st)
    html = issues._chain_state_lines(st, iid=plain)
    assert "#ask-card" not in html


def test_made_peek_decision_links_go_to_the_card(sent, monkeypatch):
    c = console("bob")
    _names(c)
    apply_changes(c, sent, "bob")
    plain = tracker.create(c, "보통 이슈", size="S")
    tracker.add_decision(c, plain, title="내 물음", body="b", options=())
    c.close()
    code, html = made_view.render_peek(ASK)
    assert code == 200 and f'href="{CARD}"' in html and "#idec" not in html
    code, html = made_view.render_peek(plain)
    assert code == 200 and f'href="/issues/{plain}#idec"' in html


def test_timeline_decision_group_goes_to_the_card(bob_db, sent):
    """이슈 기록의 결정 묶음(「결정 필요 N건 · 답 대기 N」)과 대화 면 이력 줄 — 요청이면 결정 대기·결정 카드 대신 요청 카드로 간다."""
    import talkview
    import timeline
    evs = timeline.events(bob_db, ASK)
    html = timeline.render("tok", ASK, evs, log_item=lambda r: "", dec_log=lambda lid: "")
    assert "결정 필요 2건" in html and html.count(f'href="{CARD}"') == 2 and "요청 카드에서 답하기" in html
    assert "결정 대기에서 답하기" not in html and "data-jump=" not in html
    (ev,) = [e for e in evs if e["kind"] == "dec_q"]
    _ic, _tone, talk = talkview._dec_q(ASK, ev)
    assert talk.count(f'href="{CARD}"') == 2 and talkview.DEC_Q_LINK not in talk and "data-dec=" not in talk
    # 보통 이슈는 그대로 — 결정 대기(`#d<id>`)와 결정 카드(`#dec-<id>`)
    plain = tracker.create(bob_db, "보통 이슈", size="S")
    did = tracker.add_decision(bob_db, plain, title="내 물음", body="b", options=())
    evs = timeline.events(bob_db, plain)
    html = timeline.render("tok", plain, evs, log_item=lambda r: "", dec_log=lambda lid: "")
    assert f'href="#d{did}" data-jump="{did}">결정 대기에서 답하기' in html and "#ask-card" not in html
    (ev,) = [e for e in evs if e["kind"] == "dec_q"]
    assert f'href="#dec-{did}"' in talkview._dec_q(plain, ev)[2] and "#ask-card" not in talkview._dec_q(plain, ev)[2]


def test_full_page_has_no_decision_queue_jump_on_an_ask(sent, monkeypatch):
    import console as console_mod
    from helpers import LiveConsole
    c = console("bob")
    _names(c)
    apply_changes(c, sent, "bob")
    monkeypatch.setattr(console_mod, "_read_token", lambda: "tok")
    with LiveConsole() as h:
        code, page = h.get(f"/issues/{ASK}")
        assert code == 200 and page.count("결정 물음 <span") == 2
        assert ">답하기</a>" not in page and 'class="jump" data-jump' not in page   # 셸 스크립트 주석의 같은 낱말은 뺀다
        assert page.count(f'<a class="jump" href="{CARD}">요청 카드에서 답하기</a>') == 2
    c.close()
