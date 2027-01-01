"""「통화하기」를 세우는 자리(이슈 #20896 판 2) — 단추가 서는 것은 `ideafrom.seed` 가 받는 것과 같아야 한다. 눌렀는데 「못 건다」가 나오는 단추도, 걸 수 있는데
없는 단추도 없다. 화면이 실제로 그린 것을 행의 갈래마다 seed 와 견준다."""
import hashlib
import re

import pytest

import apprec
import ideacall
import ideacall_page
import memos
import memounits
import thoughts_page
import thoughts_work
import tidy
import ui
import went
from test_ideafrom import act, finish, talk
from test_tidy import account, call, fail, ran, thought, topics          # noqa: F401 — 뒤의 둘은 픽스처다

Door = ideacall.Door


@pytest.fixture(autouse=True)
def _callable(monkeypatch):
    account("a1")
    monkeypatch.setattr(ui, "idea_on", lambda: True)


def listing(view=""):
    code, body, _ = thoughts_page.page("/thoughts", {"frag": ["1"], "view": [view]}, "tok")
    assert code == 200
    return body


def finished(rid):
    code, body, _ = ideacall_page.page("/thoughts/call/" + rid, {"frag": ["1"]}, "tok")
    assert code == 200
    return body


def rows(body):
    """{행의 rid: 그 행의 HTML} — 녹음·통화와 주제의 행. 이슈 행과 도는 묶음은 이어 갈 것이 아니다."""
    return {m[1]: m[0] for m in re.finditer(r'<article class="th-it[^"]*" id="[^"]*" data-rid="([^"]*)" data-kind="(?!issue|run)[^"]*".*?</article>', body, re.S)}


def lines(html):
    return re.findall(r'data-do="talk" data-ref="([^"]*)" data-line="([^"]*)"', html)


def agree(body, menu):
    got = rows(body)
    for ref, html in got.items():
        seed = Door.seed(ref)
        want = [] if "why" in seed else [(ref, ui.esc(seed["line"]))] * (2 if menu and not memounits.split_uid(ref) else 1)
        assert lines(html) == want, (ref, seed)
    return {ref: bool(lines(html)) for ref, html in got.items()}


def waiting():
    return apprec.new({"sha256": hashlib.sha256(b"w").hexdigest(), "size": 4, "name": "q.ogg", "title": "", "kind": "quick", "src": "quick",
                       "at": "261226_100000"}, "폰 1")["id"]


def scene():
    """갈래마다 하나씩 → `({이름: rid}, {이름: uid})`."""
    rec = {k: thought(k, f"270101_1{n:02d}000") for n, k in enumerate(("말", "일 아님", "이슈", "도는", "진", "정리"))}
    rec["통화"], rec["옮기는"] = call(), waiting()
    went.add([{"rid": rec["일 아님"], "act": "off"}])
    filed, = finish(tidy.start([rec["이슈"]], "acct:a1", "a"), "이슈로 간 것", times="01-01 10:20")
    act(filed, "issue")
    tidy.start([rec["도는"]], "acct:a1", "b")
    fail(tidy.start([rec["진"]], "acct:a1", "c"))
    one, two = finish(tidy.start([rec["정리"]], "acct:a1", "d"), "하나", "둘", times="01-01 10:50")
    _mid, (off, gone, busy, open_) = topics(notes="# 폰\n\n## 치움\n글\n\n## 묶임\n글\n\n## 묶는 중\n글\n\n## 남음\n글\n")
    act(off, "off")
    finish(tidy.start([gone, thought("새 말", "270101_160000")], "acct:a1", "e"), "합친 글", times="01-01 16:00")
    went.settle()
    tidy.start([busy, thought("또", "270101_170000")], "acct:a1", "f")
    return rec, {"하나": one, "둘": two, "이슈": filed, "치움": off, "묶임": gone, "묶는 중": busy, "남음": open_}


def test_the_button_stands_exactly_where_the_seed_is_taken(ran):
    rec, unit = scene()
    shown = agree(listing(), True) | agree(listing("done"), False)
    assert {k: shown[v] for k, v in rec.items()} == {"말": True, "일 아님": False, "이슈": False, "도는": False, "진": True, "정리": True,
                                                    "통화": True, "옮기는": False}
    assert {k: shown[v] for k, v in unit.items() if v in shown} == {"하나": True, "둘": True, "치움": False, "묶임": True, "묶는 중": False,
                                                                  "남음": True}
    for mid in {memounits.split_uid(u)[0] for u in unit.values()}:      # 메모 상세의 행도 같은 잣대다
        agree(thoughts_page.memo_part(mid, memos.load_meta(mid), thoughts_work.book(), "tok"), False)
    assert "이 아이디어로 통화하기</button>" in rows(listing())[rec["말"]]


def test_a_call_row_keeps_the_way_to_its_talk_first():
    rid = call()
    assert re.search(r'오간 말 보기</a><button type="button" class="th-lk" data-do="talk"[^>]*>통화하기</button><button[^>]*>오간 말 복사',
                     rows(listing())[rid])


def test_no_button_where_no_idea_call_can_be_made_or_the_book_is_unread(monkeypatch):
    rid = call()
    monkeypatch.setattr(ui, "idea_on", lambda: False)
    assert not lines(listing()) and not lines(finished(rid))
    monkeypatch.setattr(ui, "idea_on", lambda: True)
    monkeypatch.setattr(thoughts_work, "book", lambda: None)
    assert not lines(listing()) and not lines(finished(rid)) and "why" in Door.seed(rid)


def test_the_finished_page_follows_the_seed(ran, monkeypatch):
    rid = call()
    got = lines(finished(rid))
    assert got == [(rid, ui.esc(Door.seed(rid)["line"]))] and "이 아이디어로 통화하기</button>" in finished(rid)
    monkeypatch.setattr(ideacall_page, "_ears", lambda rid: "hear")      # 다시 듣는 중 — seed 는 받아도 곧 정리가 가져간다
    assert not lines(finished(rid))
    monkeypatch.setattr(ideacall_page, "_ears", lambda rid: "")
    mid = tidy.start([rid], "acct:a1", "o")
    assert not lines(finished(rid)) and "why" in Door.seed(rid)
    uid, = finish(mid, "글")
    assert lines(finished(rid))
    act(uid, "issue")
    assert not lines(finished(rid)) and "why" in Door.seed(rid)


def test_a_call_that_went_on_from_another_offers_the_same(ran):
    first = call()
    assert lines(finished(talk(first)))
