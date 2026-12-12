"""이슈 #20018 판 2 — 상태만 말하던 자리가 예약을 예약이라고 한다(`reserve.row_date`·`state_word`).

기다림 인계가 보류를 안 쓰게 되어 예약 이슈의 저장된 상태는 「진행」이다. 그대로 두면 찾기와 프로젝트, 요건, 일정, 주간 보고가
몇 주 뒤 할 일을 지금 하는 일로 말한다. 사람 보류와 닫힌 이슈는 저장된 상태 그대로다. 예약은 판 장부에 있거나 이슈 행의 칸에 있고
(`place`), 어느 화면도 둘을 가르지 않는다. 날짜는 오늘에서 센다."""
import datetime
import sqlite3
import types
import time

import pytest

import chain_state
import hold_review
import issue_summary
import issues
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
import sessionlist
import textindex
import timeline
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


def _issue(conn, title="예약바늘 트랙", state="doing", body=BOOKED, place="ledger", **kw):
    """`place` 가 row 면 장부 없이 이슈 행에 같은 날짜를 적는다."""
    iid = tracker.create(conn, title, size="L", body="장부 없는 글" if place == "row" else body, **kw)
    if state != "open":
        tracker.update(conn, iid, state=state)
    if place == "row":
        assert tracker.resv_set(conn, iid, DAY, "이레 지켜보기")
    return iid


@pytest.fixture(params=["ledger", "row"])
def place(request):
    return request.param


# ── 낱말(순수) ────────────────────────────────────────────────────────

@pytest.mark.parametrize("state,word", [("open", WORD), ("doing", WORD), ("hold", "보류"), ("done", "완료")],
                         ids=["open", "doing", "hold", "done"])
def test_only_an_open_issue_is_called_reserved(state, word):
    for row in ({"state": state, "body": BOOKED}, {"state": state, "body": "", "resv_at": DAY}, {"state": state, "resv_at": DAY},
                {"state": state, "body": BOOKED, "resv_at": LATE}, {"state": state, "body": _body("진행", "진행"), "resv_at": DAY}):
        assert reserve.state_word(row) == word and reserve.row_date(row) == (DAY if word == WORD else "")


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
        assert reserve.state_word({"state": "doing", "resv_at": d, "resv_woke": "backstop"}) == f"예약 {d[5:]}"


# ── 일정 ──────────────────────────────────────────────────────────────

def test_a_reservation_leaves_the_forecast_queue_and_says_its_date(conn, place):
    booked, off = _issue(conn, place=place), _issue(conn, "제외한 예약", place=place)
    tracker.set_sched(conn, off, "off")
    run = _issue(conn, "도는 일", body="")
    held = _issue(conn, "사람 보류", state="hold", place=place)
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


def test_search_rows_say_reserved(conn, place):
    booked, held = _issue(conn, place=place), _issue(conn, "예약바늘 보류", state="hold", place=place)
    run = _issue(conn, "예약바늘 도는 일", body="")
    sync_index(["tracker"])
    assert _stream_tails("예약바늘") == {f"i:{booked}": WORD, f"i:{held}": "보류", f"i:{run}": "진행"}
    got = {r["href"]: r["detail"].split(" · ")[0] for r in search.search_all("예약바늘", code=False)["이슈"]}
    assert got == {f"/issues/{booked}": WORD, f"/issues/{held}": "보류", f"/issues/{run}": "진행"}


def test_search_words_read_one_query_and_fall_back_to_the_index(conn, monkeypatch):
    """행을 못 읽으면 색인의 상태로 선다. 열린·닫힌 이슈가 없으면 DB 를 열지 않고, 쓰기 연결(`tracker.connect`)은 안 부른다.
    닫힌 줄도 일 상태(닫힌 처음 이슈의 「닫힘 · 일 아직」, 이슈 #20134 판단 49)를 읽으려고 같은 읽기 전용 연결 하나를 연다."""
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
    assert search.issue_words([h for h in hits if h.key == f"i:{done}"]) == {f"i:{done}": "완료"} and len(opened) == 2     # 닫힌 줄도 읽는다(일 상태)
    assert search.issue_words([]) == {} and len(opened) == 2                                                          # 줄이 없으면 열지 않는다
    monkeypatch.setattr(tracker, "DB_PATH", tracker.DB_PATH + ".없음")
    assert search.issue_words(hits) == {f"i:{booked}": "진행", f"i:{done}": "완료"}


def test_name_index_jump_and_preview_say_reserved(conn, place):
    booked, held = _issue(conn, place=place), _issue(conn, "보류", state="hold", place=place)
    locs = {it.key: it.loc for it in namesrc.issue_items(conn)}
    assert locs[f"i:{booked}"] == f"#{booked} · {WORD}" and locs[f"i:{held}"] == f"#{held} · 보류"
    assert jump._issue(conn, booked)[1].startswith(f"이슈 · {WORD}") and jump._issue(conn, held)[1].startswith("이슈 · 보류")
    assert WORD in searchpreview._issue(booked) and "보류" in searchpreview._issue(held)


# ── 프로젝트와 요건 ────────────────────────────────────────────────────

def test_project_card_says_reserved(conn, place):
    rows = [tracker.get(conn, _issue(conn, place=place)), tracker.get(conn, _issue(conn, "사람 보류", state="hold", place=place))]
    html = projects._issues_card({}, rows)
    assert f">{WORD}</span>" in html and ">보류</span>" in html and ">진행</span>" not in html


def test_requirement_card_and_digest_say_reserved(conn, place):
    req = tracker.create(conn, "요건", size="S", is_req=1)
    booked, held = _issue(conn, req_id=req, place=place), _issue(conn, "사람 보류", state="hold", req_id=req, place=place)
    assert {k["id"]: (k["status"], k["word"]) for k in requirement.card_data(conn, req)["issues"]} == {
        booked: ("doing", WORD), held: ("hold", "보류")}
    html = req_card._issues_block(requirement.card_data(conn, req))
    assert f">{WORD}</span>" in html and ">진행</span>" not in html
    out = requirement.digest(conn, req)
    assert f"[{WORD}]" in out and "[보류]" in out and "[진행]" not in out


def test_timeline_summary_and_launch_prompt_say_reserved(conn, place):
    """기록의 후속 줄, 요약 재료의 자기 상태와 관계 넷(선행과 후행은 칸을 골라 읽는 질의다), 발사문의 같은 프로젝트 이슈 목록."""
    top, me = _issue(conn, "부모", place=place), _issue(conn, "나", place=place)
    kid, dep, after = _issue(conn, "후속", place=place), _issue(conn, "선행", place=place), _issue(conn, "후행", place=place)
    assert tracker.set_parent(conn, me, top) is None and tracker.set_parent(conn, kid, me) is None
    assert tracker.add_dep(conn, me, dep) is None and tracker.add_dep(conn, after, me) is None
    (e,) = [e for e in timeline.events(conn, me) if e["kind"] == "child"]
    assert f">{WORD}</span>" in timeline._child_line(e)
    text, _basis = issue_summary.summary_input(issue_summary.snapshot(conn, me))
    assert f"- 상태: {WORD}\n" in text
    for rel, iid, name in (("부모", top, "부모"), ("후속", kid, "후속"), ("선행", dep, "선행"), ("후행", after, "후행")):
        assert f"- {rel}: #{iid} {name} [{WORD}]" in text
    pid = tracker.project_create(conn, "resv", "예약 프로젝트")
    assert tracker.set_issue_projects(conn, me, [pid]) and tracker.set_issue_projects(conn, kid, [pid])
    assert f"- #{kid} 후속 ({WORD})" in issues._projects_context(tracker.get(conn, me))[0]


def test_search_word_follows_the_issue_even_when_the_index_still_says_hold(conn, place):
    """보류에서 예약으로 옮긴 직후 — 색인은 아직 보류다."""
    iid = _issue(conn, place=place)
    hit = types.SimpleNamespace(kind=textindex.KIND_ISSUE, key=f"i:{iid}", meta={"state": "hold"})
    assert search.issue_words([hit]) == {f"i:{iid}": WORD}


# ── 세션 목록, 보류 재고, 사슬 ──────────────────────────────────────────

def test_next_round_is_not_offered_for_a_reservation(conn, place):
    """예약이면 그날 관제소가 띄운다 — 다시 띄울 후보가 아니다. 사람 보류는 예약이 아니다."""
    day = tracker.today_str()
    assert sessionlist.next_turn(conn, tracker.get(conn, _issue(conn, place=place)), False, day) == (False, WORD)
    assert sessionlist.next_turn(conn, tracker.get(conn, _issue(conn, state="hold", place=place)), False, day) == (True, "")


def test_a_held_issue_with_a_date_is_not_reviewed(conn, place):
    booked, held = _issue(conn, state="hold", place=place), _issue(conn, state="hold", body="")
    conn.execute("UPDATE issue SET updated='2000-01-01T00:00:00'")
    conn.commit()
    assert [r["id"] for r, _d, _t in hold_review.candidates(conn)] == [held] and booked != held


def test_chain_says_where_the_date_is_written(conn, place):
    k = chain_state.kind_of(conn, tracker.get(conn, _issue(conn, place=place)), live=set())
    assert (k["kind"], k["word"], k["short"]) == ("resv", WORD, "뜨면 먼저: 이레 지켜보기")
    assert k["why"] == ("판 3/3" if place == "ledger" else reserve.ROW_DATE) + " · 뜨면 먼저: 이레 지켜보기"
    held = chain_state.kind_of(conn, tracker.get(conn, _issue(conn, state="hold", place=place)), live=set())
    assert (held["kind"], held["short"]) == ("held", f"{DAY[5:]} 예약 멈춤")


def test_chain_without_a_condition_has_no_dangling_separator(conn):
    iid = _issue(conn, place="row")
    tracker.resv_set(conn, iid, DAY, "")
    k = chain_state.kind_of(conn, tracker.get(conn, iid), live=set())
    assert (chain_state.row_text(k), k["why"]) == (WORD, reserve.ROW_DATE)
