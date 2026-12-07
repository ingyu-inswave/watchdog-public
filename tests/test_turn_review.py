"""예약 판정 리뷰에서 나온 구멍(이슈 #20018 판 1) — 묵은 세션 목록, 사슬의 다른 구성원, 목록과 수의 짝.

고칠 때마다 반대 상태도 잰다 — 진짜 지난 예약과 끊김은 그대로 서고, 혼자 예약인 사슬은 예약에 남는다."""
import datetime as dt
import json
import os
import re
import time

import pytest

import cache
import chain_words
import flow
import issues
import made_view
import now_model
import pan_ledger
import sessguard
import sessionlist as sl
import todos_model
import tracker
from test_flow import _by, _one, _sess
from test_flow_turn import _day, _ledger, _t, _turn

BG = "11110000aaaa"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def cached(monkeypatch):
    """세션 목록 캐시를 손으로 쓴다 — `cached(rows, age_s)`. 배경 갱신은 걸지 않고 등록부도 읽지 않는다."""
    monkeypatch.setattr(cache, "_refresh_async", lambda *a, **k: None)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: pytest.fail("등록부를 다시 읽었다"))

    def put(rows, age_s=0, notes=()):
        cache.save("sl-list-0", [rows, list(notes), 0])
        p = cache._path("sl-list-0")
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        d["ts"] = time.time() - age_s
        with open(p, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.utime(p, (d["ts"], d["ts"]))
    put([])
    return put


def _rows(conn, **kw):
    got = flow.collect(conn, branches=False, **kw)
    return flow.rows(**{k: v for k, v in got.items() if k not in ("notes", "stale")})


def _session(conn, iid, *, ago_min, bg=BG):
    tracker.add_session(conn, iid, "t", bg_id=bg)
    at = (dt.datetime.now() - dt.timedelta(minutes=ago_min)).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE issue_session SET created=? WHERE bg_id=?", (at, bg))
    conn.commit()


def _woken(conn):
    """오늘 날짜로 기다리다 깨운 이슈 — 깨운 기록은 DB 에 바로 선다."""
    d = _day(0)
    i = tracker.create(conn, "트랙", size="M", body=_ledger(f"상태: 기다림 {d} — 재기"))
    tracker.update(conn, i, state="doing")
    tracker.add_log(conn, i, f"{pan_ledger.WAKE_TAG} 판 1 {d} — launched")
    return i


# ── 3. 묵은 세션 목록 ─────────────────────────────────────────────────────────

def test_session_newer_than_the_cached_list_is_not_a_past_reservation(conn, cached):
    i, other = _woken(conn), tracker.create(conn, "다 함", size="M", body=_ledger("상태: 끝남 abc1234"))
    _session(conn, i, ago_min=2)
    cached([], age_s=3 * 3600)
    for r in (_by(_rows(conn, include_doing=True), i), flow.one(conn, i)):
        assert (r["bucket"], r["status"], r["now"], r["turn"]) == ("run", flow.SESS_PENDING_TEXT, "", None)
    assert _by(_rows(conn), other)["turn"]["kind"] == "close"           # 목록째 「모른다」로 두지 않는다
    assert i not in [r["id"] for r in issues.list_rows(conn, state=issues.RESV_STATE)[0]]
    _same_as_made_view(conn)


def test_old_round_in_the_cached_list_does_not_call_for_a_relaunch(conn, cached):
    """묵은 목록의 끊긴 회차 뒤에 새 회차가 떴다 — 그 이슈를 다시 띄우라고 하지 않는다."""
    i = _woken(conn)
    _session(conn, i, ago_min=2)
    cached([_sess(i, "wait", "relaunch", bg="00001111bbbb")], age_s=3600)
    assert _by(_rows(conn), i)["bucket"] == "run"


def test_reserved_issue_launched_after_the_cached_list_reads_as_running(conn, cached):
    i = tracker.create(conn, "트랙", size="M", body=_ledger(f"상태: 기다림 {_day(6)} — 재기"))
    tracker.update(conn, i, state="doing")
    _session(conn, i, ago_min=2)
    cached([], age_s=3600)
    assert _by(_rows(conn), i)["bucket"] == "run"
    _same_as_made_view(conn)


def test_genuinely_past_reservation_still_shows(conn, cached):
    i = _woken(conn)
    _session(conn, i, ago_min=600)                                      # 목록을 모으기 전에 끝난 회차
    cached([], age_s=3600)
    assert (_by(_rows(conn), i)["bucket"], _by(_rows(conn), i)["turn"]["kind"]) == ("me", "past")


# ── 4. 예약 이슈의 사슬에 도는 것이 있다 ───────────────────────────────────────

def _parent_and_child(conn):
    a = tracker.create(conn, "예약 부모", size="M", body=_ledger(f"상태: 기다림 {_day(6)} — 재기"))
    b = tracker.create(conn, "도는 자식", size="S", parent_id=a)
    tracker.update(conn, b, state="doing")
    return a, b


def _same_as_made_view(conn):
    """만든 순의 상태 칸도 상태로 거른 목록과 같은 이슈를 싣는다."""
    for st in ("open", "doing", "hold", issues.RESV_STATE):
        made = made_view.fetch(made_view.params({"state": [st]}))["rows"]
        assert {r["id"] for r in made} == {r["id"] for r in issues.list_rows(conn, state=st)[0]}, st


def _sect_ids(html):
    out = {}
    for part in re.split(r'(?=<div class="sect" data-sect=)', html)[1:]:
        key = re.match(r'<div class="sect" data-sect="(\w+)"', part).group(1)
        out[key] = [int(x) for x in re.findall(r'data-key="issue-(\d+)"', part)]
    return out


@pytest.mark.parametrize("how", ["session", "merge"])
@pytest.mark.parametrize("state", ["open", "doing", "hold"])
def test_reserved_parent_with_a_busy_child_is_not_reserved_when_folded(conn, cached, how, state):
    a, b = _parent_and_child(conn)
    tracker.update(conn, a, state=state)
    if state == "hold":
        tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=a, detail="1:x")
    if how == "session":
        _session(conn, b, ago_min=5)
        cached([_sess(b, "work", "working", bg=BG, status="일하는 중")])
    else:
        rid = tracker.merge_req_create(conn, b, f"i{b}-x", "초록")
        tracker.merge_req_mark(conn, rid, "running")
    assert _by(_rows(conn), a)["bucket"] == "run"
    sects = _sect_ids(issues.render_issues_page("T"))
    assert "resv" not in sects and a in sects["doing" if state == "doing" else "wait"]
    # 상태로 거른 목록은 이슈마다 한 줄이라 부모 자신의 갈래로 선다 — 「보류」나 「진행」 목록에 예약 이슈가 서지 않는다
    assert [r["id"] for r in issues.list_rows(conn, state=issues.RESV_STATE)[0]] == [a]
    assert a not in [r["id"] for r in issues.list_rows(conn, state=state)[0]]
    _same_as_made_view(conn)


def test_quiet_reserved_chain_stays_reserved(conn, cached):
    a, b = _parent_and_child(conn)
    tracker.update(conn, b, state="open")
    assert _by(_rows(conn), a)["bucket"] == "resv"
    assert _sect_ids(issues.render_issues_page("T"))["resv"] == [a]
    assert [r["id"] for r in issues.list_rows(conn, state=issues.RESV_STATE)[0]] == [a]


# ── 5. 할 일 화면의 수와 그 링크가 여는 목록 ─────────────────────────────────────

def test_folded_counts_match_the_lists_they_open(conn, cached):
    wait = _ledger(f"상태: 기다림 {_day(6)} — 재기")
    for n in range(3):
        i = tracker.create(conn, f"기계 보류 {n}", size="M", body=wait)
        tracker.update(conn, i, state="hold")
        tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=i, detail="1:x")
    mine = tracker.create(conn, "내 보류", size="M")
    tracker.update(conn, mine, state="hold")
    tracker.create(conn, "열린 예약", size="M", body=wait)
    tracker.create(conn, "그냥 열림", size="M")
    m = todos_model.mine_issues(conn)

    def shown(**kw):
        return len(re.findall(r'data-key="issue-\d+"', issues.render_issues_page("T", **kw)))
    assert (m["hold_n"], m["none_n"]) == (1, 1)
    assert (shown(state="hold"), shown(state="open", owner="none")) == (1, 1)


# ── 6. 표시 이슈 뒤에 숨은 구성원의 차례 ────────────────────────────────────────

def test_hidden_open_member_whose_turn_is_mine_stands_on_both_screens(conn, cached):
    a = tracker.create(conn, "앞 판", size="S")
    past = tracker.create(conn, "지난 예약", size="M", parent_id=a, body=_ledger(f"상태: 기다림 {_day(-3)} — 재기"))
    idle = tracker.create(conn, "그냥 뒤 판", size="S", parent_id=a)
    got = _rows(conn)
    assert [(r["iid"], r["bucket"]) for r in got] == [(past, "me"), (a, "wait")]
    assert got[0]["status"].startswith("지난 예약") and got[0]["action"]["iid"] == past
    now = now_model.build(conn)
    assert [r["iid"] for r in now["stall"]] == [past]
    row = flow.one(conn, past, exc=True)                                # 누른 행의 패널은 그 이슈 것이다
    assert (row["iid"], row["bucket"]) == (past, "me")
    assert flow.one(conn, idle, exc=True)["iid"] == a and flow.one(conn, past)["iid"] == a


def test_hidden_member_does_not_repeat_the_displayed_row(conn, cached):
    a = tracker.create(conn, "앞 판", size="M", body=_ledger("상태: 끝남 abc1234"))
    b = tracker.create(conn, "뒤 판", size="S", parent_id=a)
    tracker.update(conn, b, state="doing")                              # 세션 없는 진행 — 차례별은 종전대로 안 세운다
    assert [r["iid"] for r in _rows(conn)] == [a]
    tracker.archive(conn, b, _day(9))
    assert [r["iid"] for r in _rows(conn, include_doing=True)] == [a]


def test_childs_cut_round_stands_beside_a_parent_to_close(conn, cached):
    """표시 행은 자식 회차의 bg 를 들지만 「닫을 차례」라고만 말한다 — 같은 회차라고 거르면 자식의 끊긴 회차가 어디에도 없다."""
    a = tracker.create(conn, "앞 판", size="M", body=_ledger("상태: 끝남 abc1234"))
    b = tracker.create(conn, "뒤 판", size="S", parent_id=a)
    tracker.update(conn, b, state="doing")
    _session(conn, b, ago_min=300)
    cached([_sess(b, "wait", "relaunch", bg=BG, status="끊김")])
    got = {r["iid"]: r for r in _rows(conn, include_doing=True)}
    assert got[a]["turn"] and got[a]["status"].startswith("닫을 차례") and got[a]["bg8"] == got[b]["bg8"] == BG[:8]
    assert got[b]["now"] == "stall"


# ── 7·8. 글 ─────────────────────────────────────────────────────────────────

def test_unknown_line_names_everything_it_did_not_judge():
    for w in ("도는 중", "끊김", "지난 예약", "닫을 차례"):
        assert w in chain_words.UNKNOWN_LINE


def test_paused_reservation_row_starts_with_hold():
    import flow_view
    r = _one([_t(1, _turn("held", "보류", "10-20 예약 멈춤"), "hold")])
    assert (r["bucket"], r["status"]) == ("wait", "보류 · 10-20 예약 멈춤")
    assert flow_view.word_rest(r, "대기") == ("보류", "10-20 예약 멈춤")
    assert _one([_t(1, _turn("held", "보류"), "hold")])["status"] == "대기 · 보류"      # 멈춘 예약이 없는 보류는 종전대로
    assert sl.REGISTRY_FAIL
