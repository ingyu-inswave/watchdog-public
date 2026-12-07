"""이슈 #20018 판 2 — 상태만 말하던 자리가 예약을 예약이라고 한다(`reserve.row_date`·`state_word`).

기다림 인계가 보류를 안 쓰게 되어 예약 이슈의 저장된 상태는 「진행」이다. 그대로 두면 찾기와 프로젝트, 요건, 일정, 주간 보고가
몇 주 뒤 할 일을 지금 하는 일로 말한다. 사람 보류와 닫힌 이슈는 저장된 상태 그대로다. 날짜는 오늘에서 센다."""
import datetime
import sqlite3
import time

import pytest

import jump
import namesrc
import pan_ledger
import plan
import projects
import req_card
import requirement
import reserve
import search
import searchpreview
import searchq
import searchstream
import textindex
import tracker
from helpers import sync_index

DAY = (datetime.date.today() + datetime.timedelta(days=9)).isoformat()
LATE = (datetime.date.today() + datetime.timedelta(days=30)).isoformat()
WORD = f"예약 {DAY[5:]}"


def _body(*states):
    n = len(states)
    blocks = "".join(f"### 판 {k}/{n} — 판{k}\n크기: M\n상태: {s}\n\n" for k, s in enumerate(states, 1))
    return f"머리 글\n{pan_ledger.BEGIN}\n## 판 장부\n\n{blocks}{pan_ledger.END}\n"


BOOKED = _body("끝남 abc1234", f"기다림 {LATE} — 늦은 것", f"기다림 {DAY} — 이레 지켜보기")


def _issue(conn, title="예약바늘 트랙", state="doing", body=BOOKED, **kw):
    iid = tracker.create(conn, title, size="L", body=body, **kw)
    if state != "open":
        tracker.update(conn, iid, state=state)
    return iid


# ── 낱말(순수) ────────────────────────────────────────────────────────

@pytest.mark.parametrize("state,word", [("open", WORD), ("doing", WORD), ("hold", "보류"), ("done", "완료")],
                         ids=["open", "doing", "hold", "done"])
def test_only_an_open_issue_is_called_reserved(state, word):
    assert reserve.state_word({"state": state, "body": BOOKED}) == word
    assert reserve.row_date({"state": state, "body": BOOKED}) == (DAY if word == WORD else "")


@pytest.mark.parametrize("row", [
    {"state": "doing"}, {"state": "doing", "body": None}, {"state": "doing", "body": "장부 없는 글"},
    {"state": "doing", "body": _body("진행", f"기다림 {DAY} — 조건")}])
def test_without_a_reservation_the_stored_word_stands(row):
    assert reserve.state_word(row) == "진행" and reserve.row_date(row) == ""


def test_the_word_does_not_depend_on_today():
    """이름 색인은 한 번 지어 여러 날 쓴다 — 「내일」·「지난 예약」처럼 날이 바뀌면 거짓이 되는 말을 안 쓴다."""
    for delta in (-3, 0, 1):
        d = (datetime.date.today() + datetime.timedelta(days=delta)).isoformat()
        assert reserve.state_word({"state": "doing", "body": _body(f"기다림 {d} — 조건")}) == f"예약 {d[5:]}"


# ── 일정 ──────────────────────────────────────────────────────────────

def test_a_reservation_leaves_the_forecast_queue_and_says_its_date(conn):
    booked, off = _issue(conn), _issue(conn, "제외한 예약")
    tracker.set_sched(conn, off, "off")
    run = _issue(conn, "도는 일", body="")
    held = _issue(conn, "사람 보류", state="hold")
    _done, queue, rest = tracker.plan_rows(conn, "2000-01-01")
    assert [r["id"] for r in queue] == [run]
    assert {r["id"] for r in rest} == {booked, off, held}
    html = plan.render_page("tok", today=tracker.today_str())
    head = lambda iid: html.split(f'>#{iid}</a>', 1)[0].rsplit('<span class="id">', 1)[1]      # noqa: E731
    assert head(booked).startswith(f"{WORD} · ") and head(off).startswith(f"{WORD} · ") and head(held).startswith("보류 · ")
    back = [i for i in (booked, off, held) if f'/issues/{i}/sched' in html]
    assert back == [off]                                      # 「복귀」는 사람이 뺀 것에만 선다


# ── 찾기 ──────────────────────────────────────────────────────────────

def _stream_tails(q):
    ctx = searchstream._Ctx(searchq.parse(q), "all", False, searchstream._Shared(), time.monotonic() + 5)
    return {it["key"]: it["tail"] for it in searchstream._text(ctx)[0] if it["kind"] == textindex.KIND_ISSUE}


def test_search_rows_say_reserved(conn):
    booked, held = _issue(conn), _issue(conn, "예약바늘 보류", state="hold")
    run = _issue(conn, "예약바늘 도는 일", body="")
    sync_index(["tracker"])
    assert _stream_tails("예약바늘") == {f"i:{booked}": WORD, f"i:{held}": "보류", f"i:{run}": "진행"}
    got = {r["href"]: r["detail"].split(" · ")[0] for r in search.search_all("예약바늘", code=False)["이슈"]}
    assert got == {f"/issues/{booked}": WORD, f"/issues/{held}": "보류", f"/issues/{run}": "진행"}


def test_search_words_read_one_query_and_fall_back_to_the_index(conn, monkeypatch):
    """행을 못 읽으면 색인의 상태로 선다. 열린 이슈가 없으면 DB 를 열지 않고, 쓰기 연결(`tracker.connect`)은 안 부른다."""
    booked, done = _issue(conn), _issue(conn, "예약바늘 끝난 일", state="done")
    sync_index(["tracker"])
    hits = textindex.search("예약바늘", kinds=(textindex.KIND_ISSUE,), limit=50).hits
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("쓰기 연결을 열었다"))
    opened = []
    real = sqlite3.connect

    class Spy:
        Error, Row = sqlite3.Error, sqlite3.Row

        @staticmethod
        def connect(*a, **k):
            opened.append(a)
            return real(*a, **k)
    monkeypatch.setattr(search, "sqlite3", Spy)
    assert search.issue_words(hits) == {f"i:{booked}": WORD, f"i:{done}": "완료"} and len(opened) == 1
    assert search.issue_words([h for h in hits if h.key == f"i:{done}"]) == {f"i:{done}": "완료"} and len(opened) == 1
    monkeypatch.setattr(tracker, "DB_PATH", tracker.DB_PATH + ".없음")
    assert search.issue_words(hits) == {f"i:{booked}": "진행", f"i:{done}": "완료"}


def test_name_index_jump_and_preview_say_reserved(conn):
    booked, held = _issue(conn), _issue(conn, "보류", state="hold")
    locs = {it.key: it.loc for it in namesrc.issue_items(conn)}
    assert locs[f"i:{booked}"] == f"#{booked} · {WORD}" and locs[f"i:{held}"] == f"#{held} · 보류"
    assert jump._issue(conn, booked)[1].startswith(f"이슈 · {WORD}") and jump._issue(conn, held)[1].startswith("이슈 · 보류")
    assert WORD in searchpreview._issue(booked) and "보류" in searchpreview._issue(held)


# ── 프로젝트와 요건 ────────────────────────────────────────────────────

def test_project_card_says_reserved(conn):
    rows = [tracker.get(conn, _issue(conn)), tracker.get(conn, _issue(conn, "사람 보류", state="hold"))]
    html = projects._issues_card({}, rows)
    assert f">{WORD}</span>" in html and ">보류</span>" in html and ">진행</span>" not in html


def test_requirement_card_and_digest_say_reserved(conn):
    req = tracker.create(conn, "요건", size="S", is_req=1)
    booked, held = _issue(conn, req_id=req), _issue(conn, "사람 보류", state="hold", req_id=req)
    assert {k["id"]: (k["status"], k["word"]) for k in requirement.card_data(conn, req)["issues"]} == {
        booked: ("doing", WORD), held: ("hold", "보류")}
    html = req_card._issues_block(requirement.card_data(conn, req))
    assert f">{WORD}</span>" in html and ">진행</span>" not in html
    out = requirement.digest(conn, req)
    assert f"[{WORD}]" in out and "[보류]" in out and "[진행]" not in out


def test_search_word_follows_the_issue_even_when_the_index_still_says_hold(conn):
    """보류에서 예약으로 옮긴 직후 — 색인은 아직 보류다."""
    import types
    iid = _issue(conn)
    hit = types.SimpleNamespace(kind=textindex.KIND_ISSUE, key=f"i:{iid}", meta={"state": "hold"})
    assert search.issue_words([hit]) == {f"i:{iid}": WORD}
