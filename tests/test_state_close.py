"""이슈 #20018 판 3 — 화면에서 끝난 방식을 골라 닫고, 그 자리에서 취소한다(`POST /issues/<id>/state`).

폼 칸 `end`·`was`·`fmt=json` 이 하나도 없으면 종전 그대로다(행 메뉴와 목록이 그 길을 쓴다). 거절은 모두 아무것도 안 쓴다 —
행, 로그, 사건을 통째로 견준다. 취소 칸은 화면이 되보내는 값이라 서버가 다시 거른다."""
import json
import re

import pytest

import auth
import flow_view as fv
import issues
import tracker
import ui
from helpers import LiveConsole

SID = "ab12cd34"
T0, T1 = "2026-12-07T10:00:00", "2026-12-07T10:00:09"
REG = "[결정 필요] [판 밖 등록] 다른 화면도 깨졌다 — 1) 지금 등록 2) 기록만 남긴다 · 기본값(답 없으면): 2"
REG_TITLE = "[판 밖 등록] 다른 화면도 깨졌다"


@pytest.fixture(autouse=True)
def _clean():
    auth.clear()
    yield
    auth.clear()
    tracker.clear_src()


@pytest.fixture(autouse=True)
def sent(monkeypatch):
    got = []
    monkeypatch.setattr(issues, "_emit_unblocked", lambda rows, iid: got.append((rows, iid)))
    return got


@pytest.fixture
def clock(monkeypatch):
    """트래커 시계 — `clock(T1)` 로 옮긴다."""
    now = [T0]
    monkeypatch.setattr(tracker, "_now", lambda: now[0])
    return lambda t: now.__setitem__(0, t)


def _post(iid, **kw):
    """상태 폼 — 브라우저 폼 해석(`parse_qs`)처럼 빈 값은 칸째 빠진다."""
    return issues.handle_state(iid, {k: [v] for k, v in kw.items() if v != ""})


def _js(iid, **kw):
    code, body, loc = _post(iid, fmt="json", **kw)
    assert loc == ""
    return code, json.loads(body)


def _all(conn, iid):
    """이 이슈에 남은 것 전부 — 거절이 아무것도 안 썼는지 견준다."""
    return (tracker.get(conn, iid), [e["text"] for e in tracker.logs(conn, iid)],
            [tuple(r) for r in conn.execute("SELECT * FROM session_event WHERE issue_id=? ORDER BY id", (iid,))])


def _texts(conn, iid):
    return [e["text"] for e in tracker.logs(conn, iid)]


def _kinds(conn, iid):
    return [r[0] for r in conn.execute("SELECT kind FROM session_event WHERE issue_id=? ORDER BY id", (iid,))]


def _issue(conn, state="doing", tags="관제소,wait:merge,hold:no-launch,급함", rank=7):
    iid = tracker.create(conn, "닫을 이슈", size="M", tags=tags)
    tracker.update(conn, iid, state=state)
    conn.execute("UPDATE issue SET rank=? WHERE id=?", (rank, iid))
    conn.commit()
    return iid


def _tagset(conn, iid):
    return set(filter(None, (tracker.get(conn, iid)["tags"] or "").split(",")))


# ── 종전 길 ───────────────────────────────────────────────────────────

def test_without_the_new_fields_nothing_changes(conn):
    """`end`·`was` 가 없는 닫기 — 302, 종료 유형 빈칸, 로그 없음."""
    iid = _issue(conn)
    before = _texts(conn, iid)
    assert _post(iid, state="done", back="/issues") == (200, "", issues.safe_back("/issues"))
    row = tracker.get(conn, iid)
    assert (row["state"], row["end_kind"], row["rank"], row["tags"]) == ("done", "", None, "관제소,급함")
    assert _texts(conn, iid) == before


def test_the_old_path_still_swallows_unknown_states_and_issues(conn):
    iid = _issue(conn)
    before = _all(conn, iid)
    back = issues.safe_back("/issues")
    assert _post(iid, state="deleted", back="/issues") == (200, "", back) and _all(conn, iid) == before
    assert _post(987654, state="done", back="/issues") == (200, "", back)
    tracker.update(conn, iid, state="done", end_kind="절단")
    assert _post(iid, state="done", back="/issues") == (200, "", back)       # 이미 닫힌 이슈에 또 — 멱등
    assert tracker.get(conn, iid)["end_kind"] == "절단"


# ── 끝난 방식으로 닫기 ────────────────────────────────────────────────

@pytest.mark.parametrize("end,said", [("완료", "완료로 닫았다"), ("절단", "절단으로 닫았다"), ("인계", "인계로 닫았다")])
def test_close_records_how_it_ended(conn, clock, end, said):
    iid = _issue(conn)
    code, got = _js(iid, state="done", end=end, was="doing")
    row = tracker.get(conn, iid)
    assert (row["state"], row["end_kind"], row["rank"], row["tags"]) == ("done", end, None, "관제소,급함")
    assert _texts(conn, iid)[0] == f"[{end}] 화면에서 닫음" and _kinds(conn, iid)[-1] == "close"
    assert code == 200 and got == {"ok": True, "said": said, "undo": {
        "undo": "1", "state": "doing", "tags": "wait:merge,hold:no-launch", "rank": "7",
        "closed": str(conn.execute("SELECT MAX(id) FROM session_event WHERE issue_id=?", (iid,)).fetchone()[0]), "as": end,
        "resv": "", "resv_cond": "", "rc_until": "", "rc_since": "", "rc_note": ""}, "state": "done"}


def test_close_without_scripts_goes_back(conn):
    iid = _issue(conn)
    assert _post(iid, state="done", end="완료", was="doing", back="/issues") == (200, "", issues.safe_back("/issues"))
    row = tracker.get(conn, iid)
    assert (row["state"], row["end_kind"]) == ("done", "완료") and _texts(conn, iid)[0] == "[완료] 화면에서 닫음"


def test_close_tells_who_was_unblocked(conn, sent):
    iid = _issue(conn)
    kid = tracker.create(conn, "기다리던 것", size="M")
    assert tracker.add_dep(conn, kid, iid) is None
    _js(iid, state="done", end="완료", was="doing")
    assert sent == [([(kid, "기다리던 것")], iid)]


def test_json_without_end_closes_without_a_log_line(conn):
    """로그와 취소는 끝난 방식을 고른 닫기만 낸다 — 로그 줄이 없으면 취소 줄이 짝을 잃어 앞 회차의 닫기를 지운다."""
    iid = _issue(conn)
    before = _texts(conn, iid)
    code, got = _js(iid, state="done")
    assert (code, got["said"], got["undo"]) == (200, "닫았다", None) and _texts(conn, iid) == before


def test_other_moves_say_where_they_went_and_have_no_undo(conn):
    iid = _issue(conn)
    assert _js(iid, state="hold", was="doing") == (200, {"ok": True, "said": "보류로 바꿨다", "undo": None, "state": "hold"})
    assert _js(iid, state="open", was="hold") == (200, {"ok": True, "said": "보류를 풀었다 — 열림으로 갔다", "undo": None, "state": "open"})
    tracker.add_session(conn, iid, "t", bg_id=SID)
    _js(iid, state="hold", was="open")
    assert _js(iid, state="open", was="hold")[1]["said"] == "보류를 풀었다 — 진행으로 갔다"
    assert tracker.get(conn, iid)["state"] == "doing"


# ── 거절 — 아무것도 안 쓴다 ───────────────────────────────────────────

@pytest.mark.parametrize("js", [True, False])
@pytest.mark.parametrize("kw,code", [
    ({"state": "done", "end": "끝", "was": "doing"}, 400),          # 모르는 종료 유형
    ({"state": "done", "end": "끝"}, 400),
    ({"state": "open", "end": "완료", "was": "doing"}, 400),        # 닫는 것이 아닌데 종료 유형
    ({"state": "deleted", "was": "doing"}, 400),                    # 모르는 상태
    ({"state": "done", "end": "완료", "was": "open"}, 409),         # 그새 바뀐 상태
    ({"state": "done", "end": "완료", "was": "아무거나"}, 409),
    ({"state": "hold", "was": "open"}, 409)])
def test_refusals_write_nothing(conn, sent, js, kw, code):
    iid = _issue(conn)
    before = _all(conn, iid)
    if js:
        got_code, got = _js(iid, **kw)
        assert got["ok"] is False and got["said"] and "undo" not in got and "page" not in got
    else:
        got_code, body, loc = _post(iid, back="/issues", **kw)
        assert loc == "" and 'class="alert"' in body and f"/issues/{iid}" in body
    assert got_code == code and _all(conn, iid) == before and sent == []


def test_an_empty_end_is_unknown_not_absent(conn):
    iid = _issue(conn)
    before = _all(conn, iid)
    assert issues.handle_state(iid, {"state": ["done"], "end": [""]})[0] == 400 and _all(conn, iid) == before


def test_stale_says_what_it_is_now(conn):
    iid = _issue(conn, state="hold")
    code, got = _js(iid, state="done", end="완료", was="doing")
    assert code == 409 and "지금은 「보류」" in got["said"] and "아무것도 바꾸지 않았다" in got["said"]
    assert got["now"] == {"vals": {"state": "hold"}, "word": "보류", "same": False}


def test_stale_on_a_closed_issue_says_it_is_already_so(conn):
    iid = _issue(conn)
    tracker.update(conn, iid, state="done", end_kind="절단")
    code, got = _js(iid, state="done", end="완료")
    assert code == 409 and got["now"] == {"vals": {"state": "done"}, "word": "완료", "same": True}


@pytest.mark.parametrize("kw", [{"was": "done"}, {}, {"was": "doing"}])
def test_closing_a_closed_issue_keeps_how_and_when_it_ended(conn, clock, kw):
    """두 번 누르거나 두 화면에서 닫는다 — 앞 닫기의 종료 유형과 시각을 덮지 않는다(그 시각이 취소의 열쇠다)."""
    iid = _issue(conn)
    tracker.update(conn, iid, state="done", end_kind="절단")
    before = _all(conn, iid)
    clock(T1)
    assert _js(iid, state="done", end="완료", **kw)[0] == 409 and _all(conn, iid) == before


def test_a_missing_issue_is_not_found(conn):
    assert _js(987654, state="done", end="완료", was="doing")[0] == 404
    assert _post(987654, state="done", end="완료", was="doing")[0] == 404
    assert _js(987654, undo="1", state="doing", closed=T0)[0] == 404


@pytest.mark.parametrize("js", [True, False])
def test_a_change_between_the_read_and_the_write_wins(conn, monkeypatch, js):
    """읽은 뒤 쓰기 전에 다른 곳이 상태를 바꿨다 — 조건부 쓰기가 막고 로그도 안 남는다."""
    iid = _issue(conn)
    real = tracker.update

    def slow(c, i, **kw):
        if kw.get("expect"):
            other = tracker.connect()
            real(other, i, state="hold")
            other.close()
        return real(c, i, **kw)
    monkeypatch.setattr(tracker, "update", slow)
    logs = _texts(conn, iid)
    kw = {"state": "done", "end": "완료", "was": "doing"}
    code = _js(iid, **kw)[0] if js else _post(iid, **kw)[0]
    row = tracker.get(conn, iid)
    assert code == 409 and (row["state"], row["end_kind"], row["rank"]) == ("hold", "", 7)
    assert _texts(conn, iid) == logs and "close" not in _kinds(conn, iid)


def test_the_state_and_its_log_land_together(conn, monkeypatch):
    """로그를 못 쓰면 닫히지도 않는다 — 까닭 없이 닫힌 이슈가 안 남는다."""
    import sqlite3
    iid = _issue(conn)
    before = _all(conn, iid)

    def broken(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    with monkeypatch.context() as m:
        m.setattr(tracker, "add_log", broken)
        code, got = _js(iid, state="done", end="완료", was="doing")
    assert code == 500 and got["ok"] is False and "locked" in got["said"] and _all(conn, iid) == before


# ── 판 밖 등록 경고 ───────────────────────────────────────────────────

def test_register_warning_hands_over_to_the_page(conn):
    iid = _issue(conn)
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, REG), REG)
    conn.commit()
    before = _all(conn, iid)
    kw = {"state": "done", "end": "절단", "was": "doing"}
    assert _js(iid, **kw) == (200, {"ok": False, "page": True, "asks": {"n": 1, "title": REG_TITLE}}) and _all(conn, iid) == before
    # 화면은 같은 폼을 보통으로 보낸다 — 경고 화면의 「그래도 완료」가 끝난 방식과 그릴 때의 상태를 되싣는다
    code, body, loc = _post(iid, back="/issues", **kw)
    assert code == 200 and loc == "" and "그래도 완료" in body and _all(conn, iid) == before
    again = dict(re.findall(r'name="(\w+)" value="([^"]*)"', body))
    assert (again["end"], again["was"], again["confirm_register"]) == ("절단", "doing", "1")
    assert 'data-close-ask="/issues"' in body and ui.CLOSEASK_JS in body        # 되돌리기는 스크립트가 다음 화면으로 넘긴다(이슈 #20619)
    code, got = _js(iid, **{k: v for k, v in again.items() if k != "token"})
    assert code == 200 and got["undo"]["as"] == "절단"
    row = tracker.get(conn, iid)
    assert (row["state"], row["end_kind"]) == ("done", "절단") and "[절단] 화면에서 닫음" in [r["text"] for r in tracker.logs(conn, iid)]
    assert _js(iid, **got["undo"])[0] == 200 and tracker.get(conn, iid)["state"] == "doing"
    # 까닭을 적은 닫기와 끝난 방식이 없는 폼은 되돌릴 칸이 없어 보통 폼이다
    for kw in ({"state": "done", "end": "절단", "was": "doing", "why": "안 한다"}, {"state": "done"}):
        body = _post(iid, back="/issues", **kw)[1]
        assert "그래도 완료" in body and "data-close-ask" not in body


def test_register_warning_says_how_many_and_the_first_title(conn):
    """제목은 첫 물음의 한 줄이고 120자에서 자른다."""
    iid = _issue(conn)
    for title in ("가" * 200 + "\n둘째 줄", "뒤 물음"):
        tracker.add_decision(conn, iid, title=title, body="[결정 필요] [판 밖 등록] 다른 화면도 깨졌다")
    conn.commit()
    asks = _js(iid, state="done", end="완료", was="doing")[1]["asks"]
    assert asks == {"n": 2, "title": "가" * 120}


def test_stale_comes_before_the_register_warning(conn):
    iid = _issue(conn)
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, REG), REG)
    conn.commit()
    assert _js(iid, state="done", end="완료", was="open")[0] == 409
    assert _js(iid, state="done", end="끝", was="doing")[0] == 400


# ── 닫기 취소 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("was", ["open", "doing", "hold"])
def test_undo_brings_everything_back(conn, clock, was):
    iid = _issue(conn, state=was)
    before = tracker.get(conn, iid)
    undo = _js(iid, state="done", end="절단", was=was)[1]["undo"]
    clock(T1)
    code, got = _js(iid, **undo)
    assert code == 200 and got["ok"] is True and got["undo"] is None and got["said"].startswith("닫기를 취소했다")
    row = tracker.get(conn, iid)
    for k in ("state", "end_kind", "rank", "done_at", "started_at", "owner", "pinned"):
        assert row[k] == before[k], k
    assert _tagset(conn, iid) == set(before["tags"].split(","))
    assert _texts(conn, iid)[:2] == ["[닫기 취소] 화면에서 되돌림", "[절단] 화면에서 닫음"]
    assert "reopen" in _kinds(conn, iid)


# 장부 없는 예약(이슈 #20018)

def _resv(conn, iid):
    r = tracker.get(conn, iid)
    return r["resv_at"], r["resv_cond"], r["resv_woke"]


@pytest.mark.parametrize("close", [
    lambda iid, conn: _js(iid, state="done", end="완료", was="doing"), lambda iid, conn: _post(iid, state="done", back="/issues"),
    lambda iid, conn: tracker.update(conn, iid, state="done", title="고침")], ids=["end", "form", "update"])
def test_every_close_clears_the_row_reservation(conn, close):
    """몇 달 뒤 다시 연 이슈가 옛 날짜로 뜨면 안 된다. 이미 닫힌 이슈에 또 쓰는 것은 닫기가 아니다."""
    iid = _issue(conn)
    tracker.resv_set(conn, iid, "2026-12-20", "조건")
    tracker.resv_woke(conn, iid, "2026-12-20", "backstop")
    close(iid, conn)
    assert tracker.get(conn, iid)["state"] == "done" and _resv(conn, iid) == ("", "", "")
    tracker.update(conn, iid, state="open")
    assert _resv(conn, iid) == ("", "", "")


@pytest.mark.parametrize("state", ["open", "hold"])
def test_other_moves_keep_the_row_reservation(conn, state):
    iid = _issue(conn)
    tracker.resv_set(conn, iid, "2026-12-20", "조건")
    tracker.update(conn, iid, state=state)
    assert _resv(conn, iid) == ("2026-12-20", "조건", "")


@pytest.mark.parametrize("cond", ["이레 지켜보기", ""])
def test_undo_brings_the_row_reservation_back(conn, cond):
    iid = _issue(conn)
    tracker.resv_set(conn, iid, "2026-12-20", cond)
    undo = _js(iid, state="done", end="완료", was="doing")[1]["undo"]
    assert (undo["resv"], undo["resv_cond"]) == ("2026-12-20", cond)
    assert _js(iid, **undo)[0] == 200 and _resv(conn, iid) == ("2026-12-20", cond, "")


def test_undo_cleans_the_condition_and_ignores_one_without_a_date(conn):
    a, b = _issue(conn), _issue(conn)
    undo = [_js(i, state="done", end="완료", was="doing")[1]["undo"] for i in (a, b)]
    assert _js(a, **{**undo[0], "resv": "2026-12-20", "resv_cond": " 첫 줄\r\n둘째 줄 "})[0] == 200
    assert _js(b, **{**undo[1], "resv_cond": "조건만"})[0] == 200
    assert _resv(conn, a) == ("2026-12-20", "첫 줄 둘째 줄", "") and _resv(conn, b) == ("", "", "")


def test_undo_without_rank_or_tags(conn):
    """순위도 떨어진 태그도 없던 이슈 — 빈 칸은 폼에서 사라진다."""
    iid = _issue(conn, tags="관제소", rank=None)
    undo = _js(iid, state="done", end="완료", was="doing")[1]["undo"]
    assert (undo["tags"], undo["rank"]) == ("", "")
    assert _js(iid, **undo)[0] == 200
    row = tracker.get(conn, iid)
    assert (row["state"], row["tags"], row["rank"]) == ("doing", "관제소", None)


def test_undo_keeps_a_negative_rank(conn):
    iid = _issue(conn, rank=-3)                                # 「다음으로」가 주는 순위(`tracker.make_next`)
    assert _js(iid, **_js(iid, state="done", end="완료", was="doing")[1]["undo"])[0] == 200
    assert tracker.get(conn, iid)["rank"] == -3


def test_undo_without_scripts_goes_back(conn):
    iid = _issue(conn)
    undo = _js(iid, state="done", end="완료", was="doing")[1]["undo"]
    assert _post(iid, back="/issues", **undo) == (200, "", issues.safe_back("/issues"))
    assert tracker.get(conn, iid)["state"] == "doing"


def test_undo_keeps_what_the_issue_gained_since(conn):
    """닫은 뒤 붙은 태그와, 닫은 뒤 사람이 끌어 놓은 순위는 남는다."""
    iid = _issue(conn)
    undo = _js(iid, state="done", end="완료", was="doing")[1]["undo"]
    tracker.update(conn, iid, tags="관제소,급함,새태그")
    tracker.reorder(conn, [iid])
    assert _js(iid, **undo)[0] == 200
    assert _tagset(conn, iid) == {"관제소", "급함", "새태그", "wait:merge", "hold:no-launch"}
    assert tracker.get(conn, iid)["rank"] == 1


def test_undo_takes_only_the_tags_a_close_drops(conn):
    iid = _issue(conn)
    undo = _js(iid, state="done", end="완료", was="doing")[1]["undo"]
    assert _js(iid, **{**undo, "tags": "wait:push,조정,위임대기, wait:merge ,<b>"})[0] == 200
    assert _tagset(conn, iid) == {"관제소", "급함", "wait:push", "wait:merge"}


@pytest.mark.parametrize("bad", [
    {"state": "done"}, {"state": "deleted"}, {"state": ""}, {"rank": "첫째"}, {"rank": "1.5"}, {"rank": "٣"},
    {"rank": "9" * 30}, {"closed": ""}, {"resv": "내일"}, {"resv": "20261220"}, {"resv": "2026-02-30"}])
def test_undo_refuses_values_it_did_not_give(conn, bad):
    iid = _issue(conn)
    undo = _js(iid, state="done", end="완료", was="doing")[1]["undo"]
    before = _all(conn, iid)
    assert _js(iid, **{**undo, **bad})[0] == 400 and _all(conn, iid) == before
    assert _post(iid, **{**undo, **bad})[0] == 400 and _all(conn, iid) == before


def test_undo_only_while_it_is_the_same_close(conn, clock):
    iid = _issue(conn)
    undo = _js(iid, state="done", end="완료", was="doing")[1]["undo"]
    tracker.update(conn, iid, state="open")                    # 그새 다른 곳에서 다시 열었다
    before = _all(conn, iid)
    code, got = _js(iid, **undo)
    assert code == 409 and "지금은 「열림」" in got["said"] and _all(conn, iid) == before
    clock(T1)
    tracker.update(conn, iid, state="done", end_kind="절단")   # 다시 닫혔다 — 남의 닫기를 풀지 않는다
    before = _all(conn, iid)
    assert _js(iid, **undo)[0] == 409 and _post(iid, **undo)[0] == 409 and _all(conn, iid) == before


def test_undo_survives_the_team_sync(conn):
    """팀 이슈는 동기화가 닫은 시각을 서버 값으로 덮는다(`teamapply._ISSUE_SERVER_COLS`) — 그래도 취소된다."""
    iid = _issue(conn)
    undo = _js(iid, state="done", end="완료", was="doing")[1]["undo"]
    conn.execute("UPDATE issue SET done_at=? WHERE id=?", ("2026-12-07T10:00:03", iid))
    conn.commit()
    assert _js(iid, **undo)[0] == 200 and tracker.get(conn, iid)["state"] == "doing"


def test_undo_leaves_a_teammates_other_close_alone(conn):
    """팀원이 다시 열고 다르게 닫은 것 — 동기화는 닫기 사건을 안 남겨 끝난 방식으로 가른다."""
    iid = _issue(conn)
    undo = _js(iid, state="done", end="완료", was="doing")[1]["undo"]
    conn.execute("UPDATE issue SET end_kind='절단' WHERE id=?", (iid,))
    conn.commit()
    before = _all(conn, iid)
    assert _js(iid, **undo)[0] == 409 and _all(conn, iid) == before


def test_undo_keeps_this_rounds_handoff(conn):
    """취소한 닫기는 회차의 끝이 아니다. 취소 뒤 다시 닫으면 끝이고, 그보다 앞의 닫기는 그대로 끝이다."""
    iid = _issue(conn)
    issues._log_continue_body(conn, iid, "이번 회차의 일")
    conn.commit()
    for _ in range(2):
        undo = _js(iid, state="done", end="인계", was="doing")[1]["undo"]
        assert issues._current_handoff(iid) is None
        assert _js(iid, **undo)[0] == 200
        assert issues._current_handoff(iid)["body"] == "이번 회차의 일"
    tracker.add_log(conn, iid, "[완료] 앞 회차가 닫았다")
    assert _js(iid, **_js(iid, state="done", end="완료", was="doing")[1]["undo"])[0] == 200
    assert issues._current_handoff(iid) is None


def test_undo_twice_is_refused(conn):
    iid = _issue(conn)
    undo = _js(iid, state="done", end="완료", was="doing")[1]["undo"]
    assert _js(iid, **undo)[0] == 200
    before = _all(conn, iid)
    assert _js(iid, **undo)[0] == 409 and _all(conn, iid) == before


def test_undo_lands_in_one_piece(conn, monkeypatch):
    """태그 없이 다시 열린 순간이 있으면 승인 대기열이 「사람이 띄울 판」을 집는다 — 마지막 쓰기가 죽으면 모두 없던 일이다."""
    import sqlite3
    iid = _issue(conn, state="open")
    undo = _js(iid, state="done", end="완료", was="open")[1]["undo"]
    before = _all(conn, iid)

    def broken(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    with monkeypatch.context() as m:
        m.setattr(tracker, "add_log", broken)
        assert _js(iid, **undo)[0] == 500
    assert _all(conn, iid) == before


def test_undo_and_close_drop_the_session_list_cache(conn, monkeypatch):
    import sessionlist
    n = []
    monkeypatch.setattr(sessionlist, "drop_list_cache", lambda **k: n.append(k))
    iid = _issue(conn)
    undo = _js(iid, state="done", end="완료", was="doing")[1]["undo"]
    assert len(n) == 1
    _js(iid, **undo)
    assert len(n) == 2
    _js(iid, **undo)                                           # 거절
    assert len(n) == 2
    # 둘 다 비우기 전 세션 목록을 쥐게 한다 — 작업 탭이 다시 받은 목록이 알림·빈 세션 칸으로 밀리지 않게(이슈 #20314)
    assert n == [{"keep": True}, {"keep": True}]


# ── 세션 ──────────────────────────────────────────────────────────────

def _as_session():
    tracker.set_src("web", "POST /issues/1/state", "")
    auth.bind(None, caller=auth.CALLER_SESSION)


@pytest.mark.parametrize("js", [True, False])
def test_a_session_is_refused_before_anything_else(conn, js):
    """모르는 종료 유형이나 낡은 상태보다 세션 거절이 먼저다."""
    iid = _issue(conn)
    closed = _issue(conn)
    undo = _js(closed, state="done", end="완료", was="doing")[1]["undo"]
    before = _all(conn, iid), _all(conn, closed)
    _as_session()
    for target, kw, word in (
            (iid, {"state": "done", "end": "완료", "was": "doing"}, "닫지 못한다"),
            (iid, {"state": "done", "end": "끝", "was": "open"}, "닫지 못한다"),
            (iid, {"state": "hold", "was": "open"}, "보류는 사람만"),
            (closed, undo, "닫지 못한다"), (closed, {**undo, "state": "hold"}, "보류는 사람만"),
            (closed, {**undo, "rank": "x"}, "닫지 못한다")):
        if js:
            code, got = _js(target, **kw)
            assert got["ok"] is False and word in got["said"]
        else:
            code, body, loc = _post(target, **kw)
            assert loc == "" and word in body
        assert code == 409
    assert (_all(conn, iid), _all(conn, closed)) == before



# ── 매주 하는 일(이슈 #20152 판 3) — 닫기 취소는 기한을 그대로 둔다 ──────────────

def _weekly(conn, monkeypatch, due):
    """반복 `목` 이 걸린 이슈. 기준일은 금요일 2026-12-11 — 다시 열면 기한이 12/17 로 옮겨 갈 날이다."""
    monkeypatch.setattr(tracker, "today_str", lambda: "2026-12-11")
    iid = _issue(conn, state="open", tags="", rank=None)
    conn.execute("UPDATE issue SET due=? WHERE id=?", (due, iid))
    conn.commit()
    tracker.repeat_put(conn, iid, days="목")
    return iid


@pytest.mark.parametrize("due", ["2026-12-10", "2026-12-24", None])    # 안 끝낸 지난 차례 · 이미 끝낸 뒤의 차례 · 기한 없음
@pytest.mark.parametrize("way", ["json", "form"])
def test_undo_close_keeps_weekly_due(conn, monkeypatch, due, way):
    """판·진단의 닫기(`end` 로 닫고 답의 `undo` 를 되보낸다)를 되돌려도 기한이 바이트 그대로다 — 다시 열기가 아니다."""
    iid = _weekly(conn, monkeypatch, due)
    undo = _js(iid, state="done", end="완료", was="open")[1]["undo"]
    if way == "json":
        assert _js(iid, **undo)[0] == 200
    else:
        assert _post(iid, back="/issues", **{k: v for k, v in undo.items()})[0] == 200
    row = tracker.get(conn, iid)
    assert (row["state"], row["due"]) == ("open", due)


@pytest.mark.parametrize("due", ["2026-12-10", "2026-12-24"])
def test_side_sheet_undo_close_keeps_weekly_due(conn, monkeypatch, due):
    """설정 시트의 닫기(web/idhead.js — `undo_any=1`·`end=완료` 로 `/state`)를 되돌려도 기한이 그대로다."""
    iid = _weekly(conn, monkeypatch, due)
    code, got = _js(iid, state="done", was="open", undo_any="1", end="완료")
    assert code == 200
    assert _js(iid, **got["undo"])[0] == 200
    row = tracker.get(conn, iid)
    assert (row["state"], row["due"]) == ("open", due)


def test_side_sheet_reopen_still_moves_weekly_due(conn, monkeypatch):
    """진짜 다시 열기(닫힌 이슈를 설정 시트에서 「열림」으로)는 지금처럼 오늘부터 센다(판단 32)."""
    iid = _weekly(conn, monkeypatch, "2026-12-03")
    tracker.update(conn, iid, state="done")
    assert _js(iid, state="open", was="done", undo_any="1")[0] == 200
    assert tracker.get(conn, iid)["due"] == "2026-12-17"


# ── 라우트와 글자 ─────────────────────────────────────────────────────

def test_over_the_wire(conn, monkeypatch):
    """진짜 폼 해석을 지난다 — 빈 칸(순위·태그)이 빠져도 취소가 선다."""
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    iid = _issue(conn, tags="", rank=None)
    with LiveConsole() as c:
        def post(**kw):
            status, _loc, body = c.post(f"/issues/{iid}/state", {"fmt": "json", **kw}, token="tok")
            return status, json.loads(body)
        assert post(state="done", end="완료", was="open")[0] == 409
        status, got = post(state="done", end="완료", was="doing")
        assert status == 200 and got["ok"]
        assert post(**got["undo"]) == (200, {"ok": True, "said": "닫기를 취소했다 — 진행으로 돌아갔다", "undo": None, "state": "doing"})
        assert c.post(f"/issues/{iid}/state", {"state": "done", "end": "인계", "was": "doing"}, token="tok")[0] == 302
    assert tracker.get(conn, iid)["end_kind"] == "인계"


@pytest.mark.parametrize("state,want", [("hold", "보류 풀기"), ("doing", "열림"), ("done", "열림")])
def test_releasing_a_hold_is_called_that(conn, state, want):
    """판의 「상태」 줄 — 보류를 여는 것은 푸는 것이라 「보류 풀기」로 부른다(이슈 #20018)."""
    iid = _issue(conn, state=state)
    _code, h = fv.render_panel("TOK", iid)
    line = h[h.index('data-pl="state"'):]
    labels = dict(re.findall(r'<option value="(\w+)"[^>]*>([^<]+)</option>', line[:line.index("</select>")]))
    assert labels["open"] == want and state not in labels
