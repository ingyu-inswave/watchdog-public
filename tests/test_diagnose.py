"""이슈 진단 모델(`diagnose.of`, 이슈 #20018 판 3 작업 1) — 갈래마다 결론 두 문장, 근거 여섯 줄, 고치는 동작.

「누르면 바뀌는 것」은 적힌 글이 아니라 그 동작을 임시 DB 에 정말 한 뒤의 값과 견준다(`_press_launch`·`tracker.update`). 갈래와 재료는 손으로
짓지 않고 머리 줄이 쓰는 길(`next_view._prep`)로 모은다. 날짜는 오늘에서 센다(절대 날짜 금지)."""
import datetime as dt
import json

import pytest

import chain_state
import claude_run
import diagnose
import dispatch
import flow
import issues
import next_view as nv
import pan_ledger
import preflight
import reserve
import resvact
import team_fixture
import tracker
import work
from helpers import _REAL_RUN_CLAUDE

WD = "월화수목금토일"
DONE = "끝남 abc1234"


def _day(n):
    """부르는 때의 오늘에서 센다 — 모듈 상수로 잡으면 수집과 실행 사이에 자정이 지날 때 제품의 오늘과 어긋난다(#20138)."""
    return (dt.date.today() + dt.timedelta(days=n)).isoformat()


def _at(hour, minute=0):
    """오늘 그 시각. 07:30 은 08:00 앞이라 오늘 예약이 아직 올 수 있는 때다."""
    return dt.datetime.combine(dt.date.today(), dt.time(hour, minute))


def _wd(day):
    return f"{day[5:]}({WD[dt.date.fromisoformat(day).weekday()]})"


def _ts(hours=0):
    return (dt.datetime.now() - dt.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S")


def _hm(at):
    return diagnose._hm(at, _day(0))


def _pans(*states):
    n = len(states)
    return ("머리 글\n<!-- 이정표:시작 -->\n## 판 장부\n\n"
            + "".join(f"### 판 {k}/{n} — 판{k}\n크기: M\n" + (f"상태: {s}\n" if s else "") + "\n"
                      for k, s in enumerate(states, 1)) + "<!-- 이정표:끝 -->\n")


def _until(n, cond="이레 지켜보기"):
    return f"기다림 {_day(n)} — {cond}"


@pytest.fixture(autouse=True)
def _quiet(monkeypatch, tmp_path):
    """닿지 않는 자원은 없는 것으로 두고(네트워크를 두드리면 실패), 잡 폴더는 이 시험 것이다."""
    monkeypatch.setattr(preflight, "extract_resources", lambda body: [])
    monkeypatch.setattr(claude_run, "jobs_dir", lambda: str(tmp_path / "jobs"))
    # 등록된 저장소가 없는 임시 DB 라 띄우기가 모두 잠긴다 — 잠긴 저장소는 `test_locked_repo_promises_nothing` 이 잰다
    monkeypatch.setattr(issues, "repo_facts", lambda conn, row, rows=None: (None, []))
    nv._UNREACH.clear()


def _issue(conn, *, state="open", body="", tags="", rounds=0, age_h=3, title="이슈", **kw):
    iid = tracker.create(conn, title, size="S", body=body, tags=tags, **kw)
    if state != "open":
        tracker.update(conn, iid, state=state)
    for n in range(rounds):
        _round(conn, iid, f"b000000{n + 1}", age_h + rounds - n - 1)
    return iid


def _round(conn, iid, bg, age_h):
    tracker.add_session(conn, iid, "t", bg_id=bg)
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=? AND bg_id=?", (_ts(age_h), iid, bg))
    conn.commit()


def _job(tmp_path, bg, state, age_h=2):
    d = tmp_path / "jobs" / bg
    d.mkdir(parents=True)
    at = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=age_h)).strftime("%Y-%m-%dT%H:%M:%SZ")
    (d / "state.json").write_text(json.dumps({"state": state, "updatedAt": at}), encoding="utf-8")


def _log(conn, iid, text, age_h=0):
    lid = tracker.add_log(conn, iid, text)
    conn.execute("UPDATE issue_log SET at=? WHERE id=?", (_ts(age_h), lid))
    conn.commit()


def _merge(conn, iid, state, age_h=0):
    rid = tracker.merge_req_create(conn, iid, f"i{iid}-x", "초록")
    if state != "waiting":
        tracker.merge_req_mark(conn, rid, state)
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (_ts(age_h), rid))
    conn.commit()
    return rid


def _ctx(conn, iid, registry=((), ""), **kw):
    got, _frag = nv._prep(conn, iid, now=dt.datetime.now(), registry=registry, **kw)
    return got["issue"], got["launch"]


def _of(conn, iid, *, now=None, live=None, **kw):
    row, ctx = _ctx(conn, iid, **kw)
    if live is not None:                                   # 산 세션 — 등록부 파일 대신 `launch_ctx` 가 싣는 꼴과 그때의 갈래
        ctx["live"] = {"bg8": "b0000001", "n": 1, "idle": False, "status": "busy", "min": 3, "design": False, **live}
        ctx["turn"] = None if row["state"] == "done" else chain_state.kind_of(conn, row, live={iid})
    before = list(conn.iterdump())
    d = diagnose.of(conn, row, ctx, today=_day(0), now=now or _at(7, 30))
    assert list(conn.iterdump()) == before                 # 읽기만 한다
    assert tuple(e.name for e in d.ev) == ("판 장부", "이슈 상태", "산 세션", "열린 결정", "머지", "예약")
    assert sum(e.off for e in d.ev) <= 1 and all(e.value for e in d.ev)
    assert not (d.ok and any(e.off for e in d.ev))
    return d


def _ev(d, name):
    return next(e for e in d.ev if e.name == name)


def _off(d):
    return [e.name for e in d.ev if e.off]


def _labels(d):
    return [f"{f.kind} {f.label}" for f in d.fixes]


def _chg(fix):
    return {name: (a, b) for name, a, b in fix.changes}


def test_locked_repo_promises_nothing(conn, monkeypatch):
    """세션을 못 띄우는 저장소(이슈 #20028)면 띄우기가 잠긴다 — 바뀌는 것을 약속하지 않고 까닭을 말한다."""
    i = _issue(conn, state="doing", rounds=2)
    why = "세션 못 띄움 · 폴더 신뢰가 없다"
    monkeypatch.setattr(issues, "repo_facts", lambda conn, row, rows=None: ({"live": None, "key": "nt", "picked": "nt"}, []))      # 저장소가 정해진 이슈의 재료
    monkeypatch.setattr(diagnose.repo_pick, "blocked", lambda st: why)
    (fix,) = _of(conn, i).fixes
    assert (fix.kind, fix.changes, fix.hint) == ("launch", (), why)


def _press_launch(conn, iid):
    """머리 줄 「띄우기」를 정말 누른다 — 발사(`run_claude`)만 `conftest` 의 대역이다."""
    o = issues.manual_launch_opts(conn, iid)
    form = {k: [str(v)] for k, v in (
        ("model", o["model"]), ("effort", o["effort"]), ("ctx_max", o["ctx_max"]), ("skip_perms", o["skip_perms"]),
        ("notify", o["notify"]), ("perm_mode", o["perm_mode"] or "-"), ("mode", o["mode"]), ("quick", "1"),
        ("pf_seen", "unreach,blocked"))}
    tracker.set_src("web", "POST /시험", session="")
    try:
        code, _html, loc = issues.handle_session_launch(iid, form)
    finally:
        tracker.clear_src()
    assert "launched=" in loc, (code, loc)
    return tracker.sessions_for(conn, iid)[0]


def _label(row):
    return "닫힘" + (f"({row['end_kind']})" if row["end_kind"] else "") if row["state"] == "done" \
        else tracker.STATE_LABEL[row["state"]]


def _check_launch(conn, iid, fix):
    """띄우기 묶음의 뒤 값 = 정말 띄운 뒤의 DB 값. 안 적은 것은 안 바뀐다."""
    was, chg = tracker.get(conn, iid), _chg(fix)
    s = _press_launch(conn, iid)
    row = tracker.get(conn, iid)
    assert chg["세션"] == ("없음", f"{len(tracker.sessions_for(conn, iid))}회차")
    words = chg["옵션"][1]
    assert words.startswith(f"{s['model']} · ") and f"컨텍스트 {s['ctx_max']}%" in words
    assert ("권한 확인 생략" in words, "폰 알림" in words) == (bool(s["skip_perms"]), bool(s["notify"]))
    assert chg.get("이슈 상태", (_label(was),) * 2) == (_label(was), _label(row))
    if "담당" in chg:
        assert chg["담당"][0] == (was["assignee"] or "없음") and row["assignee"] == tracker.teamsync_for_issue(conn, iid).login(conn)
    else:
        assert row["assignee"] == was["assignee"]
    after = chain_state.kind_of(conn, row, live=set())     # 그 회차가 끝난 뒤 — 남은 예약이 있으면 예약으로 선다
    assert ("예약" in chg) == (after["kind"] in ("resv", "wait", "past")), (chg, after)
    return after


def _bucket(conn, iid):
    """이슈 목록(차례별)에서 이 이슈가 제 행으로 선 구획 — 없으면 None. 「일 아직」 행(이슈 #20134 판단 45)은 바로 아래 줄이 막는 것을
    담았는지 재고 진단과 같은 글(`diagnose.WAIT_MOVE`)로 돌려준다."""
    rows, _n, _s = flow.build(conn, now=dt.datetime.now())
    for n, r in enumerate(rows):
        if r["iid"] != iid:
            continue
        if r.get("work_wait"):
            left = r["work"]["blocking"]
            assert n + 1 < len(rows) and set(rows[n + 1]["member_ids"]) & set(left)       # 막는 것 줄 바로 위
            more = f"#{left[0]}" + (f" 외 {len(left) - 1}건" if len(left) > 1 else "")
            return diagnose.WAIT_MOVE.format(more=more)
        return dict((k, n) for k, n, _m in flow.BUCKETS)[r["bucket"]]
    return None


def _check_close(conn, iid, fix, end="완료"):
    """닫기 묶음의 앞뒤 값 = 닫기 앞뒤의 DB 와 이슈 목록."""
    was, chg, seen = tracker.get(conn, iid), _chg(fix), _bucket(conn, iid)
    assert tracker.update(conn, iid, state="done", end_kind=fix.pre or end)
    row = tracker.get(conn, iid)
    assert chg["이슈 상태"][0] == _label(was)
    assert chg["이슈 상태"][1] == (_label(row) if fix.pre else "닫힘")
    if "이슈 목록" in chg:
        assert chg["이슈 목록"][0] == seen
        assert chg["이슈 목록"][1] == (_bucket(conn, iid) or chg["이슈 목록"][1])
    free = [i for i, _t in tracker.done_facts(conn, iid).unblocked]
    assert chg["이어지는 일"][0] == "" and ("선행이 풀린다" in chg["이어지는 일"][1]) == bool(free)
    assert all(f"#{i}" in chg["이어지는 일"][1] for i in free)
    return chg


# ── 예약 ────────────────────────────────────────────────────────────────────

def test_dated_reservation_is_folded(conn, tmp_path, monkeypatch):                  # #2294 꼴
    iid = _issue(conn, state="doing", body=_pans(DONE, _until(6)), rounds=2)
    _merge(conn, iid, "merged", 2)
    _job(tmp_path, "b0000002", "done")
    d = _of(conn, iid)
    _row, ctx = _ctx(conn, iid)
    assert (d.first, d.second) == nv.turn_text(ctx, _day(0))
    assert d.first.endswith("에 다시 돈다 — 2판 중 1판 남음")
    assert not d.open and _off(d) == [] and _labels(d) == ["edit 예약 변경", "now 지금 띄우기"] and d.ok == "예약이 켜져 있고 막는 것이 없다"
    assert _ev(d, "판 장부")[1:3] == ("2판 중 1판 끝남", f"판 2/2 「판2」 — 기다림 {_day(6)[5:]}")
    assert _ev(d, "이슈 상태")[1:3] == ("진행", "화면은 「예약」으로 부른다")
    assert _ev(d, "산 세션").value == "없음" and _ev(d, "산 세션").note.startswith("2회차 세션(b0000002)이 ") \
        and _ev(d, "산 세션").note.endswith(" 에 끝남")
    assert _ev(d, "머지").value.endswith(" 착지") and _ev(d, "머지").note.endswith("열린 요청 없음")
    assert _ev(d, "예약").value == f"{_wd(_day(6))} 08:00 · 3회차" and "뜨면 먼저: 이레 지켜보기" in _ev(d, "예약").note
    monkeypatch.setattr(preflight, "extract_resources", lambda body: [{"kind": "tcp", "label": "h:1", "host": "h", "port": 1}])
    assert _of(conn, iid).ok == "예약이 켜져 있다"                                    # 본문 자원을 안 쟀으면 장담하지 않는다


@pytest.mark.parametrize("body", ["", _pans("", "")], ids=["no-ledger", "two-open"])
def test_row_reservation_evidence(conn, body):
    """장부 없이 적은 예약 — 근거 줄은 장부의 날짜라고 하지 않고, 조건이 비었으면 그 자리도 없다."""
    iid = _issue(conn, state="doing", body=body)
    tracker.resv_set(conn, iid, _day(6), "")
    d = _of(conn, iid)
    assert (d.kind, _off(d), d.ok) == ("resv", [], "예약이 켜져 있고 막는 것이 없다")
    assert _ev(d, "예약")[1:3] == (f"{_wd(_day(6))} 08:00 · 1회차", reserve.ROW_DATE)
    assert _ev(d, "판 장부").value == ("2판 중 0판 끝남" if body else "없음")
    tracker.resv_set(conn, iid, _day(6), "재기")
    assert _ev(_of(conn, iid), "예약").note == f"{reserve.ROW_DATE} · 뜨면 먼저: 재기"


@pytest.mark.parametrize("delta,woke", [(-3, ""), (0, "backstop"), (-1, "blocked: 자원")])
def test_launching_uses_up_a_past_row_reservation(conn, delta, woke):
    """장부 없는 예약은 띄우면 끝난다 — 장부의 기다림처럼 「다음 08:00 에 또 뜬다」고 하지 않는다."""
    iid = _issue(conn, state="doing", rounds=1)
    tracker.resv_set(conn, iid, _day(delta), "재기")
    if woke:
        tracker.resv_woke(conn, iid, _day(delta), woke)
    d = _of(conn, iid)
    assert d.kind == "past" and "예약" not in _chg(d.fixes[0])
    assert _check_launch(conn, iid, d.fixes[0])["kind"] == "idle" and tracker.get(conn, iid)["resv_at"] == ""


def test_booking_does_not_hide_the_last_record(conn):
    for body in ("", _pans(DONE, "")):
        iid = _issue(conn, state="doing", body=body)
        _log(conn, iid, "남은 일은 셋이다", 1)
        assert resvact.book(conn, iid, _day(6), "재기", was="")[0] == 200
        assert _of(conn, iid).record[1] == "남은 일은 셋이다"
        assert resvact.cancel(conn, iid, was=_day(6))[0] == 200
        assert _of(conn, iid).record[1] == "남은 일은 셋이다"


def test_held_row_reservation_comes_back_when_released(conn):
    iid = _issue(conn, state="hold")
    tracker.resv_set(conn, iid, _day(6), "")
    d = _of(conn, iid)
    assert d.second == f"{_day(6)[5:]} 예약은 보류를 풀 때까지 뜨지 않는다"
    assert _ev(d, "예약").value == f"{_wd(_day(6))} 08:00 · 멈춤"
    assert _chg(d.fixes[0])["예약"] == ("멈춤", f"{_wd(_day(6))} 08:00 에 1회차")


def test_reservation_that_would_be_blocked_says_so(conn):                          # #1393·#1556
    iid = _issue(conn, state="doing", body=_pans(_until(6)))
    bad = {"label": "/srv/none.sh", "ok": False, "detail": "경로 없음"}
    row, ctx = _ctx(conn, iid)
    ctx["pf"] = {"blocked": [], "unreach": [bad], "n_res": 1}
    d = diagnose.of(conn, row, ctx, now=_at(7, 30))
    assert _ev(d, "예약").note.startswith("떠도 막힌다 — /srv/none.sh: 경로 없음 · ") and d.ok == "" and not d.open
    ctx["pf"]["unreach"] = [dict(bad, local=True)]                                  # 로컬 주소만이면 자동 발사가 지나간다
    d = diagnose.of(conn, row, ctx, now=_at(7, 30))
    assert "떠도 막힌다" not in _ev(d, "예약").note and d.ok


def test_todays_reservation_after_the_hour_waits_for_the_next_run(conn):
    iid = _issue(conn, state="doing", body=_pans(_until(0)))
    assert "지났다" not in _ev(_of(conn, iid), "예약").note
    assert "오늘 08:00 은 지났다 · 다음 차례(10분 안) 에 뜬다" in _ev(_of(conn, iid, now=_at(10, 30)), "예약").note  # 10분 tick 이 깨운다 — 「다음 08:00」은 「다음 차례(10분 안)」(이슈 #20485 3-2)


@pytest.mark.parametrize("tag, value, ok", [
    ("wait:push", "다음 push 뒤 · 1회차", "기다리는 push 가 아직 안 끝났다"),
    ("wait:merge", "머지되면 · 1회차", "기다리는 머지가 아직 들어가지 않았다")])
def test_event_reservation(conn, tag, value, ok):
    up = _issue(conn, title="앞 이슈")
    iid = _issue(conn, tags=tag, parent_id=up) if tag == "wait:merge" else _issue(conn, tags=tag)
    d = _of(conn, iid)
    assert d.first == (f"#{up} {nv._hex_josa(f'#{up}')} 머지되면 돈다" if tag == "wait:merge" else "다음 push 뒤에 돈다")
    assert _ev(d, "예약").value == (f"#{up} " if tag == "wait:merge" else "") + value
    assert (d.ok, d.open, _labels(d)) == (ok, False, ["cancel 예약 취소", "now 지금 띄우기"])


def test_past_reservation_opens_on_the_reservation_row_and_launch_keeps_it(conn):
    iid = _issue(conn, state="doing", body=_pans(_until(-3)), rounds=1)
    d = _of(conn, iid)
    assert d.first == f"지난 예약 — {_day(-3)[5:]} 08:00 에 못 떴다" and d.open and _off(d) == ["예약"]
    assert _ev(d, "예약")[1:3] == (f"{_wd(_day(-3))} 08:00 · 지남", reserve.WHY_MISSED)
    assert _labels(d) == ["launch 다시 띄우기", "book 다시 예약"]
    fix = d.fixes[0]
    assert _chg(fix)["예약"] == ("", "다음 차례(10분 안) 에 또 뜬다")  # 10분 tick 이 깨운다 — 「다음 08:00」은 「다음 차례(10분 안)」(이슈 #20485 3-2)
    assert "이슈 상태" not in _chg(fix)                                             # 이미 진행이라 안 바뀐다
    _check_launch(conn, iid, fix)


def test_past_reservation_already_woken_leaves_nothing(conn):
    iid = _issue(conn, state="doing", body=_pans(_until(-3)))
    _log(conn, iid, f"{pan_ledger.WAKE_TAG} 판 1 {_day(-3)} — launched", 70)
    d = _of(conn, iid)
    assert d.first.endswith("에 떴는데 날짜가 그대로다") and _off(d) == ["예약"]
    assert "예약" not in _chg(d.fixes[0])


# ── 닫을 차례 ───────────────────────────────────────────────────────────────

def test_all_pans_done_preselects_finished(conn):                                  # #1520 꼴
    iid = _issue(conn, state="doing", body=_pans(DONE, "안 함 1.1", "끝남 def5678"), rounds=1)
    _merge(conn, iid, "merged", 2)
    d = _of(conn, iid)
    assert d.first == "다 끝났는데 안 닫혔다 — 3판 모두 끝남" and d.open and _off(d) == ["이슈 상태"] and d.ok == ""
    assert _ev(d, "판 장부")[1:3] == ("3판 모두 끝남", "마지막 판 3/3 「판3」 def5678")
    assert _ev(d, "예약")[1:3] == ("없음", "남은 판이 없어 필요 없다")
    fix, = d.fixes
    assert (fix.kind, fix.label, fix.pre) == ("close", "완료로 닫기", "완료") and "완료를 골라 뒀다" in fix.hint
    chg = _check_close(conn, iid, fix)
    assert chg == {"이슈 상태": ("진행", "닫힘(완료)"), "이슈 목록": ("내 차례", "최근 끝남"),
                   "이어지는 일": ("", "없음 — 이 이슈를 기다리던 이슈가 없다")}


def test_merged_but_open_asks_how_it_ended(conn):                                  # #1866 꼴
    iid = _issue(conn, state="open", rounds=1, age_h=9)
    _log(conn, iid, "머지 앞의 글", 8)
    _merge(conn, iid, "merged", 5)
    long = "남은 일: " + "가" * 700 + " 끝"
    _log(conn, iid, long, 4)
    _log(conn, iid, "[push] abc", 3)
    d = _of(conn, iid)
    assert d.first == "닫을지 정할 차례 — 머지는 들어갔다" and d.open and _off(d) == ["머지"]
    assert d.record == (f"머지 뒤 마지막 기록 {_hm(tracker.logs(conn, iid)[1]['at'])}", long)      # 자르지 않는다
    close, launch = d.fixes
    assert (close.kind, close.label, close.pre, close.hint) == ("close", "닫기", "", "끝난 방식을 고르면 닫을 수 있다")
    assert _chg(close)["이슈 상태"] == ("열림", "닫힘") and (launch.kind, launch.label) == ("launch", "다시 띄우기")
    _check_close(conn, iid, close, end="절단")


def test_merged_but_open_second_action_launches(conn):
    iid = _issue(conn, rounds=1, age_h=9)
    _log(conn, iid, "머지 앞의 글", 8)
    _merge(conn, iid, "merged", 5)
    d = _of(conn, iid)
    assert d.record is None                                                          # 머지 뒤에 남긴 글이 없다
    _check_launch(conn, iid, d.fixes[1])


def test_closing_frees_only_issues_with_no_other_predecessor(conn):
    iid = _issue(conn, state="doing", body=_pans(DONE))
    free, stuck = _issue(conn, title="풀린다"), _issue(conn, title="하나 더 남았다")
    for a, b in ((free, iid), (stuck, iid), (stuck, _issue(conn, title="다른 선행"))):
        assert tracker.add_dep(conn, a, b) is None
    chg = _check_close(conn, iid, _of(conn, iid).fixes[0])
    assert chg["이어지는 일"][1] == f"#{free} 의 선행이 풀린다"


def test_closing_with_only_a_stuck_dependent(conn):
    iid, stuck = _issue(conn, state="doing", body=_pans(DONE)), _issue(conn)
    tracker.add_dep(conn, stuck, iid)
    tracker.add_dep(conn, stuck, _issue(conn))
    chg = _check_close(conn, iid, _of(conn, iid).fixes[0])
    assert chg["이어지는 일"][1] == f"없음 — #{stuck} 은 다른 선행이 남았다"


def test_closing_inside_a_chain_moves_where_the_list_really_puts_it(conn):
    """사슬 안에서는 구획이 갈린다 — 열린 자식을 둔 부모(처음 이슈)는 일이 안 끝나 자식 줄 바로 위 「일 아직」 행으로(이슈 #20134 판단 45),
    열린 부모를 둔 자식은 부모 줄에 접힌다."""
    parent = _issue(conn, state="doing", body=_pans(DONE))
    child = _issue(conn, title="자식", parent_id=parent)
    chg = _check_close(conn, parent, _of(conn, parent).fixes[0])
    wait = diagnose.WAIT_MOVE.format(more=f"#{child}")
    assert chg["이슈 목록"] == ("내 차례", wait) and _bucket(conn, parent) == wait
    top = _issue(conn, title="열린 부모")
    leaf = _issue(conn, title="숨은 자식", state="doing", body=_pans(DONE), parent_id=top)
    chg = _check_close(conn, leaf, _of(conn, leaf).fixes[0])
    assert chg["이슈 목록"] == ("내 차례", f"#{top} 줄에 접힌다") and _bucket(conn, leaf) is None
    assert _bucket(conn, top) is not None


def test_closing_a_pinned_issue_does_not_promise_a_move(conn):
    iid = _issue(conn, state="doing", body=_pans(DONE))
    conn.execute("UPDATE issue SET pinned=1 WHERE id=?", (iid,))
    conn.commit()
    assert "이슈 목록" not in _check_close(conn, iid, _of(conn, iid).fixes[0])


def test_closing_with_an_unresolved_merge_failure_stays_my_turn(conn):
    iid = _issue(conn, state="doing", body=_pans(DONE))
    rid = tracker.merge_req_create(conn, iid, "i-other", "초록")
    tracker.merge_req_mark(conn, rid, "failed")
    chg = _check_close(conn, iid, _of(conn, iid).fixes[0])
    assert chg["이슈 목록"] == ("내 차례", "내 차례")


# ── 끊김 ────────────────────────────────────────────────────────────────────

B1 = "[판 밖 발사 실패] launch-failed: rc=2 refused: 담당이 아니다(담당 없음) — 후속 이슈는 등록됐다. 발사는 관제소에서"


def test_blocked_launch_quotes_the_log(conn):                                      # #2423 꼴
    iid = _issue(conn)
    _log(conn, iid, B1, 5)
    d = _of(conn, iid)
    assert (d.first, d.second) == ("띄울 차례 — 자동 발사가 막혀 한 번도 안 돌았다", "")
    assert d.open and _off(d) == ["산 세션"] and _ev(d, "산 세션").value == "띄운 적 없음"
    assert _ev(d, "산 세션").note.endswith(
        "자동 발사가 막힌 뒤 아무도 안 띄웠다 — launch-failed: rc=2 refused: 담당이 아니다(담당 없음) — 후속 이슈는 등록됐다")
    assert _ev(d, "예약")[1:3] == ("없음", "자동 발사는 다시 시도하지 않는다") and d.record[1] == B1
    assert _labels(d) == ["launch 띄우기", "book 예약 띄우기"]
    fix = d.fixes[0]
    assert _chg(fix)["이슈 상태"] == ("열림", "진행")
    _check_launch(conn, iid, fix)


def test_blocked_launch_quote_is_not_the_clipped_one(conn):
    iid, why = _issue(conn), "launch-blocked: 프리플라이트 실패 — " + "/길다" * 60
    _log(conn, iid, f"[발사 실패] {why}\n둘째 줄", 5)
    assert _ev(_of(conn, iid), "산 세션").note.endswith(f"— {why}")


def test_blocked_launch_with_a_push_wait_will_run_again(conn):
    """띄워도 `wait:push` 는 안 떨어진다 — 다음 push 가 회차를 하나 더 띄운다."""
    iid = _issue(conn, tags="wait:push")
    _log(conn, iid, "[push 재개 실패] launch-blocked: 막힘", 5)
    fix = _of(conn, iid).fixes[0]
    assert _chg(fix)["예약"] == ("", "다음 push 뒤에 또 뜬다")
    assert _check_launch(conn, iid, fix)["kind"] == "wait"


def test_blocked_launch_with_an_older_date_will_run_again(conn):
    iid = _issue(conn, state="doing", body=_pans(_until(6)), tags=tracker.NO_LAUNCH_TAG)
    _log(conn, iid, "[발사 실패] launch-blocked: 막힘", 0)
    d = _of(conn, iid)
    assert d.first.startswith("띄울 차례")
    assert _ev(d, "예약").note == f"{_day(6)[5:]} 이 와도 안 뜬다 — 사람이 띄울 판"
    assert _chg(d.fixes[0])["예약"] == ("", f"{_day(6)[5:]} 에 또 뜬다")              # 띄우면 표식이 떨어진다
    assert _check_launch(conn, iid, d.fixes[0])["kind"] == "resv"


def test_cut_round(conn, tmp_path):                                                # #20017 꼴
    iid = _issue(conn, rounds=2)
    _job(tmp_path, "b0000002", "working")
    d = _of(conn, iid)
    assert d.first == "띄울 차례 — 2회차가 일하다 끊겼다" and _off(d) == ["산 세션"]
    assert _ev(d, "산 세션").note == "2회차 세션(b0000002)이 작업 중에 사라졌다"
    _check_launch(conn, iid, d.fixes[0])


def test_awaited_merge_that_will_not_come_marks_the_reservation_row(conn):
    up = _issue(conn, title="닫힌 앞 이슈", state="done")
    iid = _issue(conn, tags="wait:merge", parent_id=up)
    conn.execute("UPDATE issue SET updated=?, done_at=CASE WHEN id=? THEN ? END WHERE id IN (?,?)",
                 (_ts(5), up, _ts(5), up, iid))
    conn.commit()
    d = _of(conn, iid)
    assert d.first == f"띄울 차례 — 기다리던 머지가 안 옴 · #{up} 머지 요청 없음" and _off(d) == ["예약"] and f"#{up}" in _ev(d, "예약").note
    assert "예약" not in _chg(d.fixes[0])


# ── 어긋나지 않은 갈래 ──────────────────────────────────────────────────────

def test_never_launched_is_waiting(conn):
    d = _of(conn, iid := _issue(conn))
    assert d.first == "대기 — 아직 안 띄웠다" and not d.open and d.ok and _ev(d, "예약")[1:3] == ("없음", "내가 띄워야 돈다")
    assert d.fixes[0].label == "띄우기"
    _check_launch(conn, iid, d.fixes[0])


def test_ended_round_is_waiting(conn, tmp_path):
    iid = _issue(conn, state="doing", rounds=2)
    _job(tmp_path, "b0000002", "done")
    d = _of(conn, iid)
    assert (d.first, d.second) == ("띄울 차례 · 2회차 끝남", "3회차를 띄울 차례다") and not d.open
    assert d.fixes[0].label == "다시 띄우기"


def test_idle_issue_in_the_approval_queue_runs_by_itself(conn):
    iid = _issue(conn)
    tracker.set_src("web", "시험", session="")
    tracker.update(conn, iid, owner="claude")
    tracker.clear_src()
    assert [r["id"] for r in tracker.launch_queue(conn)] == [iid]
    assert _ev(_of(conn, iid), "예약")[1:3] == ("승인 대기열", "자리가 나면 관제소가 띄운다")


def test_hand_over_without_launch(conn):
    iid = _issue(conn, state="doing", body=_pans(_until(6)), tags=tracker.NO_LAUNCH_TAG, rounds=1)
    d = _of(conn, iid)
    assert d.first == "사람이 띄울 판 — 넘긴 세션이 띄우지 말라고 했다" and not d.open and _off(d) == []
    assert "띄우면 이 표시는 떨어진다" in d.second and not d.second.startswith("사람이 띄울 판")
    assert _ev(d, "예약").note == f"{_day(6)[5:]} 이 와도 안 뜬다 — 사람이 띄울 판"
    assert _chg(d.fixes[0])["예약"] == ("", f"{_day(6)[5:]} 에 또 뜬다")
    _check_launch(conn, iid, d.fixes[0])


def test_mark_left_by_a_failed_launch_is_my_turn(conn):
    """승인 대기열의 실패가 단 표식인데 실패 말이 없는 줄 — 사슬 판정은 「사람이 띄울 판」이지만 넘긴 세션이 없다."""
    iid = _issue(conn, tags=tracker.NO_LAUNCH_TAG)
    _log(conn, iid, f"{issues.LAUNCH_READY_FAIL_HEAD} launch-skipped: 산 세션{issues.LAUNCH_READY_FAIL_TAIL}", 2)
    d = _of(conn, iid)
    assert d.first == "띄울 차례 — 자동 발사가 막혀 한 번도 안 돌았다" and "관제소가 띄우다 실패했다" in d.second and d.ok == ""
    assert _ev(d, "이슈 상태").note == "자동 발사가 막혔다"


def test_archived(conn):
    iid = _issue(conn)
    tracker.archive(conn, iid, _day(8))
    d = _of(conn, iid)
    assert d.first == f"보관 — {_day(8)[5:]} 까지 숨겼다" and not d.open and _off(d) == []


def _recheck(conn, iid, at, since=None):
    """다시 챙길 날을 그대로 박는다 — `recheck_set` 은 오늘 이하를 거절해 당일·지난 날을 못 만든다."""
    assert tracker.recheck_restore(conn, iid, at, since or _day(-50), "제품 담당 확인", log=False)


@pytest.mark.parametrize("delta", [7, 0, -8], ids=["ahead", "today", "past"])
def test_recheck_says_when_and_that_nothing_launches(conn, delta):
    """이슈 #20147 4.2 「이슈 진단」 — 미룸·당일·지남. 세션은 저절로 안 뜬다."""
    iid = _issue(conn)
    at = _day(delta)
    _recheck(conn, iid, at)
    d = _of(conn, iid)
    first = {7: f"{_wd(at)}에 다시 챙긴다", 0: "챙길 차례 — 오늘이 다시 챙길 날이다",
             -8: f"챙길 차례 — 다시 챙길 날 {_wd(at)}에서 8일 지났다"}[delta]
    second = "그날 내 차례에 선다. 세션은 저절로 안 뜬다" if delta > 0 else "닫거나 날짜를 다시 잡는다. 세션은 저절로 안 뜬다"
    assert (d.first, d.second) == (first, second)
    if delta > 0:
        assert _ev(d, "이슈 상태").note == f"{_wd(at)}에 다시 챙긴다"


@pytest.mark.parametrize("delta", [7, -8], ids=["ahead", "past"])
def test_recheck_with_a_running_session_says_it_works(conn, delta):
    """다시 챙길 날이 걸려도 산 세션이 있으면 둘째 줄이 그 세션을 말한다 — 「세션은 저절로 안 뜬다」만 말하면 도는 세션을 숨긴다."""
    iid = _issue(conn, state="doing", rounds=1)
    at = _day(delta)
    _recheck(conn, iid, at)
    d = _of(conn, iid, live={})
    first = f"{_wd(at)}에 다시 챙긴다" if delta > 0 else f"챙길 차례 — 다시 챙길 날 {_wd(at)}에서 8일 지났다"
    assert (d.first, d.second) == (first, "도는 중 — 1회차 세션(b0000001)이 일한다 · 마지막 움직임 3분 전")
    assert _of(conn, iid, live={"idle": True}).second.startswith("쉬는 중 — ")


def test_open_merge_and_open_dep_and_open_decision(conn):
    merging, dep, ask = _issue(conn, state="doing"), _issue(conn, body=_pans(_until(6))), _issue(conn, state="doing")
    rid = _merge(conn, merging, "waiting")
    d = _of(conn, merging)
    assert (d.first, d.second) == (f"머지 큐 {rid} 대기", "내가 승인해야 들어간다") and _ev(d, "머지").value == f"{rid} 대기"
    up = _issue(conn, title="앞")
    tracker.add_dep(conn, dep, up)
    d = _of(conn, dep)
    assert d.first == f"선행 #{up} 기다림" and f"이 와도 안 뜬다 — 선행 #{up} 가 안 끝났다" in _ev(d, "예약").note
    tracker.add_decision(conn, ask, title="고를 것", body="b", options=["가", "나"])
    d = _of(conn, ask)
    assert d.first == f"결정 {ask}.1 답 기다림" and _ev(d, "열린 결정")[1:3] == ("1건", f"{ask}.1 「고를 것」") and d.fixes == ()
    assert not d.open


def test_running_session(conn):
    iid = _issue(conn, state="doing", rounds=1)
    d = _of(conn, iid, live={})
    assert (d.first, d.second) == ("도는 중 — 1회차 세션(b0000001)이 일한다", "마지막 움직임 3분 전")
    assert not d.open and d.fixes == () and d.record is None and d.ok == "세션이 살아 있고 나를 기다리는 물음이 없다"
    assert _ev(d, "산 세션").value == "1회차 세션(b0000001)" and _ev(d, "예약")[1:3] == ("필요 없음", "세션이 살아 있다")
    assert _of(conn, iid, live={"min": 0}).second == "마지막 움직임 방금" and _of(conn, iid, live={"min": None}).second == ""
    assert _of(conn, iid, live={"idle": True}).first.startswith("쉬는 중 — ")
    assert _of(conn, iid, live={"design": True}).first.startswith("설계 끝 — ")


def test_resting_session_stopped_by_the_round_backstop(conn):
    """쉬는 세션의 이어가기가 회차 백스톱에 걸렸으면 「이상 없음」이 아니다(이슈 #20075) — 머리 줄 까닭 줄과 같은 잣대(마지막 세션 행 뒤의
    `issues.BACKSTOP_TAG` 로그)로 멈췄다고 말하고 처음부터 편다. 일하는 세션·설계 끝 세션·백스톱 뒤 다시 띄운 회차는 그 로그를 안 본다."""
    iid = _issue(conn, state="doing", rounds=2)
    _log(conn, iid, f"{issues.BACKSTOP_TAG} 마지막 머지 착지 뒤 회차 12회 — 발사 안 함(발사는 관제소에서)", age_h=1)
    at = _hm(tracker.logs(conn, iid)[0]["at"])
    d = _of(conn, iid, live={"idle": True, "n": 2})
    assert (d.first, d.second) == ("백스톱으로 멈춤 — 회차가 너무 많아 이어가기를 막았다",
                                   "2회차 세션(b0000001)이 쉬는 채 남았다. 내가 멈추고 3회차를 띄워야 이어진다")
    assert d.open and d.ok == "" and _off(d) == ["산 세션"] and d.fixes == ()
    assert _ev(d, "산 세션").note.endswith(f"쉬는 중 · {at} 이어가기가 회차 백스톱에 막혔다")
    assert _ev(d, "예약")[1:3] == ("없음", "내가 띄워야 돈다")
    assert _of(conn, iid, live={"design": True, "n": 2}).first.startswith("백스톱으로 멈춤 — ")
    d = _of(conn, iid, live={"n": 2})                                    # 이어가기가 막힌 뒤 세션이 다시 일한다 — 지금 할 일은 없다
    assert d.first.startswith("도는 중 — ") and d.ok == "세션이 살아 있고 나를 기다리는 물음이 없다"
    _round(conn, iid, "b0000009", 0)                                     # 사람이 백스톱 뒤에 다시 띄웠다 — 백스톱은 지난 일
    d = _of(conn, iid, live={"idle": True, "n": 3, "bg8": "b0000009"})
    assert d.first.startswith("쉬는 중 — ") and d.ok == "세션이 살아 있고 나를 기다리는 물음이 없다" and not d.open
    other = _issue(conn, state="doing", rounds=1)                        # 다른 「못 띄움」 줄은 산 세션이면 당연한 것이다
    _log(conn, other, "[재발사 차단] 산 세션이 있다", age_h=1)
    assert _of(conn, other, live={"idle": True}).ok == "세션이 살아 있고 나를 기다리는 물음이 없다"


def test_closed_issue(conn, tmp_path):
    iid = _issue(conn, rounds=1)
    _job(tmp_path, "b0000001", "done")
    tracker.update(conn, iid, state="done", end_kind="완료")
    d = _of(conn, iid)
    at = _hm(tracker.get(conn, iid)["done_at"])
    assert (d.first, d.second) == (f"끝났다 — 완료 · {at}", "") and d.ok == "닫혔고 남은 판도 도는 세션도 없다"
    assert _ev(d, "이슈 상태")[1:3] == ("닫힘(완료)", at) and d.fixes == () and d.record is None and not d.open
    left = _issue(conn, body=_pans(DONE, ""))
    tracker.update(conn, left, state="done")
    d = _of(conn, left)
    assert d.first == f"끝났다 — {_hm(tracker.get(conn, left)['done_at'])}" and "안 끝난 판이 1판 있다" in d.ok
    assert _of(conn, iid, live={}).first.startswith("도는 중 — ")                     # 닫힌 뒤에도 세션이 일한다
    d = _of(conn, iid, live={"idle": True})                                          # 닫고 턴을 끝낸 세션이 남았다
    assert d.first.startswith("끝났다 — 완료") and d.second == "1회차 세션(b0000001)이 아직 떠 있다" and d.fixes == ()


# ── 보류 ────────────────────────────────────────────────────────────────────

def _hold(conn, iid, kind="web", session=""):
    tracker.set_src(kind, "시험", session=session)
    tracker.update(conn, iid, state="hold")
    tracker.clear_src()


@pytest.mark.parametrize("rounds, after", [(0, "열림"), (1, "진행")])
def test_human_hold_pauses_the_reservation(conn, rounds, after):                   # #1568 꼴
    iid = _issue(conn, state="doing", body=_pans(_until(6)), rounds=rounds)
    _hold(conn, iid)
    d = _of(conn, iid)
    assert (d.first, d.second) == ("보류 — 내가 미뤄 뒀다", f"{_day(6)[5:]} 예약은 보류를 풀 때까지 뜨지 않는다")
    assert not d.open and _off(d) == [] and d.ok == "내가 세운 보류가 예약보다 앞선다. 고칠 것은 없다"
    assert _ev(d, "이슈 상태").value == "보류" and _ev(d, "이슈 상태").note.startswith("내가 ")
    assert _ev(d, "예약").value == f"{_wd(_day(6))} 08:00 · 멈춤"
    fix, = d.fixes
    assert (fix.kind, fix.label) == ("unhold", "보류 풀기")
    assert _chg(fix) == {"이슈 상태": ("보류", after), "예약": ("멈춤", f"{_wd(_day(6))} 08:00 에 {rounds + 1}회차")}
    assert tracker.update(conn, iid, state=tracker.released_state(conn, iid))
    row = tracker.get(conn, iid)
    assert _label(row) == after and reserve.of(conn, row).at == _day(6)


@pytest.mark.parametrize("kind, session, who", [
    ("web", "", "내가"), ("session", "a45f1d94", "세션 a45f1d94 가"), ("batch", "", "관제소 batch 가")])
def test_hold_names_who_set_it(conn, kind, session, who):
    iid = _issue(conn, state="doing")
    _hold(conn, iid, kind, session)
    d = _of(conn, iid)
    at = conn.execute("SELECT at FROM session_event WHERE issue_id=? AND kind='hold_on'", (iid,)).fetchone()[0]
    assert _ev(d, "이슈 상태").note == f"{who} {_hm(at)} 에 세웠다"
    assert d.first == ("보류 — 내가 미뤄 뒀다" if who == "내가" else f"보류 — {who} 세웠다")
    assert _chg(d.fixes[0]) == {"이슈 상태": ("보류", "열림")} and d.second == "풀 때까지 뜨지 않는다"


def test_hold_without_a_record(conn):
    iid = _issue(conn)
    conn.execute("UPDATE issue SET state='hold' WHERE id=?", (iid,))
    conn.commit()
    assert _ev(_of(conn, iid), "이슈 상태").note == "누가 세웠는지 기록이 없다"


def test_releasing_a_hold_whose_day_has_passed_waits_for_the_next_run(conn):
    for n, now in ((-3, _at(7, 30)), (0, _at(10, 30))):
        iid = _issue(conn, state="doing", body=_pans(_until(n)))
        _hold(conn, iid)
        assert _chg(_of(conn, iid, now=now).fixes[0])["예약"] == ("멈춤", "다음 차례(10분 안) 에 1회차")  # 10분 tick 이 깨운다 — 「다음 08:00」은 「다음 차례(10분 안)」(이슈 #20485 3-2)


def test_releasing_a_hold_that_still_will_not_run(conn):
    iid = _issue(conn, state="doing", body=_pans(_until(6)), tags=tracker.NO_LAUNCH_TAG)
    _hold(conn, iid)
    assert _chg(_of(conn, iid).fixes[0])["예약"] == ("멈춤", "저절로 안 뜬다 — 사람이 띄울 판")


def test_releasing_a_hold_on_an_event_wait(conn):
    iid = _issue(conn, state="doing", tags="wait:push")
    _hold(conn, iid)
    d = _of(conn, iid)
    assert d.second == "push 예약은 보류를 풀 때까지 뜨지 않는다" and _ev(d, "예약").value == "push 기다림 · 멈춤"
    assert _chg(d.fixes[0])["예약"] == ("멈춤", "다음 push 뒤 1회차")


# ── 모름과 조정 이슈 ────────────────────────────────────────────────────────

@pytest.mark.parametrize("mk", [
    lambda c: _issue(c, rounds=1), lambda c: _issue(c, state="doing", body=_pans(DONE)),
    lambda c: _issue(c, state="hold"), lambda c: _issue(c, state="done"), lambda c: _issue(c, body=_pans(_until(6)))])
def test_unreadable_registry_has_no_buttons(conn, mk):
    iid = mk(conn)
    d = _of(conn, iid, registry=(None, "/x/sessions: 권한 없음"))
    assert d.first == "모른다 — 세션이 살았는지 못 읽었다" and d.fixes == () and d.open and _off(d) == [] and d.ok == ""
    assert _ev(d, "산 세션")[1:3] == ("못 읽음", "/x/sessions: 권한 없음")


def test_unreadable_registry_still_tells_the_date(conn):
    d = _of(conn, _issue(conn, body=_pans(_until(6))), registry=(None, "x"))
    assert _ev(d, "예약").value == f"{_wd(_day(6))} 08:00 · 1회차"


def test_coordinator_issue_has_no_buttons(conn):
    d = _of(conn, _issue(conn, tags=tracker.COORD_TAG))
    assert d.first.startswith("조정 이슈") and d.fixes == () and not d.open


# ── 마지막 기록 ─────────────────────────────────────────────────────────────

def test_record_skips_machine_lines_and_keeps_the_tail(conn):
    iid = _issue(conn)
    text = "머리 " + "나" * 500 + " 꼬리"
    _log(conn, iid, text, 9)
    for n, head in enumerate(diagnose.MACHINE):
        _log(conn, iid, f"{head} 기계 줄", 8 - n)
    label, got = _of(conn, iid).record
    assert label == f"마지막 기록 {_hm(tracker.logs(conn, iid)[len(diagnose.MACHINE)]['at'])}"
    assert len(got) == diagnose.RECORD_MAX == 400 and got.startswith("…") and got.endswith("나 꼬리")
    short = _issue(conn)
    _log(conn, short, "가" * 400)
    assert _of(conn, short).record[1] == "가" * 400
    assert _of(conn, _issue(conn)).record is None


def test_rolled_back_deploy_does_not_hide_the_last_record(conn):
    iid = _issue(conn)
    _log(conn, iid, "남은 것: 폰 확인", 9)
    _log(conn, iid, "[배포 되돌림] watchdog — rc=5 · 되돌림: /infra — 직전 배포로 돌려놓았다", 8)
    _log(conn, iid, "[수리 이슈] #7 배포한 콘솔이 안 떠서 되돌렸다 — 이 이슈의 머지를 까닭으로 본다(0123456789ab)", 7)
    assert _of(conn, iid).record[1] == "남은 것: 폰 확인"


# ── 단추 글과 못 누르는 띄우기 ──────────────────────────────────────────────

def test_launch_label_follows_the_warning(conn):
    iid, up = _issue(conn), _issue(conn, title="앞")
    tracker.add_dep(conn, iid, up)
    assert _of(conn, iid).fixes[0].label == "그래도 띄우기"                           # 선행 미완 경고가 섰다


def test_migrating_issue_cannot_launch(conn):
    fix, = _of(conn, _issue(conn, tags=tracker.MIGRATE_HOLD_TAG)).fixes
    assert fix.changes == () and "옮기는 중" in fix.hint


@pytest.fixture
def team(conn, monkeypatch):
    """합류한 콘솔(나는 alice)과 진짜 발사 문턱 — `work.run` 만 대역이다."""
    team_fixture.joined(conn)
    at = _ts()
    conn.execute("INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
                 " VALUES('edge', 'edge', 'org/edge', 'develop', 1, 1, ?, ?)", (at, at))
    conn.executemany("INSERT INTO team_person(login, disabled, updated) VALUES(?, 0, ?)", [("alice", at), ("bob", at)])
    conn.commit()
    monkeypatch.setattr(dispatch, "run_claude", _REAL_RUN_CLAUDE)
    monkeypatch.setattr(work, "run", lambda *a, **kw: ("nm", 0, "backgrounded · def45678 · stub"))
    return conn


@pytest.mark.parametrize("who, want", [("bob", ("bob", "나")), ("", ("없음", "나")), ("alice", None)])
def test_launching_a_team_issue_takes_it_over(team, who, want):                    # #2423 꼴
    team_fixture.team_issue(team, 150, title="팀 일", size="S", tags="repo:edge", assignee=who)
    d = _of(team, 150)
    assert _chg(d.fixes[0]).get("담당") == want
    _check_launch(team, 150, d.fixes[0])


def test_reservation_of_someone_elses_issue_does_not_run_here(team):
    team_fixture.team_issue(team, 150, size="S", tags="repo:edge", assignee="bob", body=_pans(_until(6)))
    d = _of(team, 150)
    assert _ev(d, "예약").note == f"{_day(6)[5:]} 이 와도 안 뜬다 — 담당이 아니다(담당 bob)" and d.ok == ""


def test_console_that_left_the_team_cannot_launch(team):
    team_fixture.team_issue(team, 150, size="S", tags="repo:edge", assignee="bob")
    tracker.setting_set(team, "team.state", "left")
    fix, = _of(team, 150).fixes
    assert fix.changes == () and fix.hint


# ── 창에서 하는 동작 — 바뀌는 것의 뒤 값은 정말 하고 난 뒤의 값이다 ─────────

PLACES = {"ledger": lambda n: {"body": _pans(DONE, _until(n))}, "row": lambda n: {}}


def _reserved(conn, place, n=6, **kw):
    iid = _issue(conn, state="doing", **PLACES[place](n), **kw)
    if place == "row":
        tracker.resv_set(conn, iid, _day(n), "이레 지켜보기")
    return iid


def _plan(conn, iid, do, now=None):
    row, ctx = _ctx(conn, iid)
    before = list(conn.iterdump())
    p = diagnose.plan(conn, row, ctx, do, today=_day(0), now=now or _at(7, 30))
    assert list(conn.iterdump()) == before
    return p


def _check_moved(conn, iid, chg, was_bucket):
    """「이슈 목록」 줄의 앞뒤 = 정말 하기 앞뒤의 묶음. 줄이 없으면 안 옮겼다."""
    assert chg.get("이슈 목록", (was_bucket,) * 2) == (was_bucket, _bucket(conn, iid)), chg


def _check_book(conn, iid, fix, at):
    chg, seen, old, rounds = _chg(fix), _bucket(conn, iid), reserve.of(conn, tracker.get(conn, iid)), len(tracker.sessions_for(conn, iid))
    assert resvact.book(conn, iid, at, "", was=old.at if old else "")[0] == 200
    row = tracker.get(conn, iid)
    new = reserve.of(conn, row)
    was = f"{_wd(old.at)} 08:00" + (" · 지남" if old.past else "") if old else "없음"
    assert chg["예약"][0] == ("" if was == chg["예약"][1] else was)
    assert chg["예약"][1] == f"{_wd(new.at)} 08:00" + (f" · 판 {new.pan}" if new.at != at else "")
    assert chain_state.kind_of(conn, row, live=set())["kind"] == "resv" and chg["뜨는 것"][1].startswith(f"{rounds + 1}회차 · ")
    _check_moved(conn, iid, chg, seen)
    return chg


def _wake(conn, iid):
    """그날 아침의 깨우기를 정말 돌린다 → 뜬 세션 행."""
    import batch
    at = reserve.of(conn, tracker.get(conn, iid)).at
    batch.wake_waiting_pans(now=f"{at}T08:00:00", conn=conn)
    return tracker.sessions_for(conn, iid)[0]


@pytest.mark.parametrize("mk", [
    lambda c: _issue(c), lambda c: _issue(c, state="doing", rounds=2), lambda c: _issue(c, state="doing", body=_pans(DONE, ""), rounds=1),
    lambda c: _issue(c, body=_pans("", "")), lambda c: _issue(c, tags=tracker.NO_LAUNCH_TAG),
    lambda c: _issue(c, state="doing", body=_pans(_until(6)), tags=tracker.NO_LAUNCH_TAG)],
    ids=["first", "ended", "one-pan", "two-pans", "manual", "manual-dated"])
def test_booking_promises_tomorrow_and_where_the_row_goes(conn, mk):
    iid = mk(conn)
    d = _of(conn, iid)
    assert _labels(d)[1] == "book 예약 띄우기"
    chg = _check_book(conn, iid, d.fixes[1], _day(1))
    assert chg["예약"][1] == f"{_wd(_day(1))} 08:00" and chg["이슈 목록"][1] == "예약"


def test_booking_a_blocked_launch(conn):
    iid = _issue(conn)
    _log(conn, iid, B1, 5)
    assert _check_book(conn, iid, _of(conn, iid).fixes[1], _day(1))["이슈 목록"] == ("내 차례", "예약")
    assert _of(conn, iid).kind == "resv"


def test_booking_a_wait_that_will_not_come_drops_the_stale_wait(conn):
    up = _issue(conn, title="닫힌 앞 이슈", state="done")
    iid = _issue(conn, tags="wait:merge", parent_id=up)
    conn.execute("UPDATE issue SET updated=?, done_at=CASE WHEN id=? THEN ? END WHERE id IN (?,?)", (_ts(5), up, _ts(5), up, iid))
    conn.commit()
    fix = _of(conn, iid).fixes[1]
    assert resvact.book(conn, iid, _day(1), "", was="")[0] == 200
    assert fix.kind == "book" and _of(conn, iid).kind == "resv"


def test_booking_again_after_a_missed_date(conn):
    iid = _issue(conn, state="doing", body=_pans(_until(-3)), rounds=1)
    chg = _check_book(conn, iid, _of(conn, iid).fixes[1], _day(1))
    assert chg["예약"] == (f"{_wd(_day(-3))} 08:00 · 지남", f"{_wd(_day(1))} 08:00") and chg["이슈 목록"] == ("내 차례", "예약")


@pytest.mark.parametrize("place", PLACES)
def test_changing_starts_from_the_date_it_has(conn, place):
    iid = _reserved(conn, place, rounds=1)
    chg = _chg(_of(conn, iid).fixes[0])
    assert chg["예약"] == ("", f"{_wd(_day(6))} 08:00") and "이슈 목록" not in chg
    _check_book(conn, iid, _of(conn, iid).fixes[0], _day(6))


def test_another_waiting_pan_that_comes_first_is_the_answer(conn):
    """두 판이 함께 기다리면 늦춘 판보다 다른 판이 먼저 뜬다 — 창은 그 날짜를 말한다."""
    iid = _issue(conn, state="doing", body=_pans(_until(3), _until(6)))
    p = _plan(conn, iid, "edit")
    assert (p.old.pan, p.other.at, p.other.pan) == (1, _day(6), 2)
    assert resvact.book(conn, iid, _day(9), "", was=_day(3))[0] == 200
    assert reserve.of(conn, tracker.get(conn, iid))[:3] == (_day(6), "이레 지켜보기", 2)
    assert _plan(conn, _issue(conn), "book").other is None


def test_what_will_run_ignores_the_manual_only_settings(conn):
    """자동 길은 설정의 권한 모드를 안 보고 방향은 본다(이슈 #20611) — 「뜨는 것」은 그날 정말 뜨는 옵션이고, 「지금 띄우기」는 손 발사의 옵션이다."""
    for k, v in (("launch.perm_mode", "plan"), ("launch.mode", "probe"), ("launch.skip_perms", "1"), ("launch.ctx_max", "25")):
        tracker.setting_set(conn, k, v)
    iid = _reserved(conn, "row")
    d = _of(conn, iid)
    will, hand = _chg(d.fixes[0])["뜨는 것"][1], _chg(d.fixes[1])["옵션"][1]
    assert "권한 모드" not in will and "조사만" in will and will.endswith("권한 확인 생략") and "권한 모드 plan" in hand
    s = _wake(conn, iid)
    assert tracker.get(conn, iid)["launch_mode"] == "probe"
    assert will == f"1회차 · {s['model']} · {s['effort'] or 'effort 기본'} · 컨텍스트 {s['ctx_max']}% · 조사만" + (" · 폰 알림" if s["notify"] else "") \
        + (" · 권한 확인 생략" if s["skip_perms"] else "")


@pytest.mark.parametrize("place", PLACES)
def test_canceling_leaves_it_for_a_person(conn, place):
    iid = _reserved(conn, place, rounds=1)
    fix, seen = _plan(conn, iid, "cancel").fix, _bucket(conn, iid)
    assert _chg(fix)["예약"] == (f"{_wd(_day(6))} 08:00", "없음 — 내가 띄울 때까지 안 뜬다") and _chg(fix)["이슈 목록"] == ("예약", "대기")
    assert resvact.cancel(conn, iid, was=_day(6))[0] == 200
    _check_moved(conn, iid, _chg(fix), seen)
    d = _of(conn, iid)
    assert d.kind == "manual" and d.first == "사람이 띄울 판 — 내가 띄울 때까지 안 뜬다" and "세션이" not in d.first + d.second + d.ok
    assert d.second.endswith(f"에 예약({_day(6)[5:]})을 취소했다. 띄우면 이 표시는 떨어진다")
    assert _ev(d, "이슈 상태").note == "예약을 취소했다" and d.ok == "예약을 취소해 저절로 뜨지 않는다" and not d.open
    assert _labels(d) == ["launch 다시 띄우기", "book 예약 띄우기"]


def test_a_later_hand_over_takes_the_mark_back(conn):
    """취소한 뒤 다시 넘긴 세션이 단 표식이면 그 세션이 했다고 말한다."""
    iid = _issue(conn, tags=tracker.NO_LAUNCH_TAG)
    _log(conn, iid, f"{reserve.CANCEL_HEAD} 12-13", 5)
    _log(conn, iid, "[잔여] 남은 일", 2)
    assert "넘긴 세션이" in _of(conn, iid).first


def test_canceling_an_event_reservation(conn):
    iid = _issue(conn, tags="wait:push")
    fix, seen = _of(conn, iid).fixes[0], _bucket(conn, iid)
    assert _chg(fix)["예약"] == ("다음 push 뒤", "없음 — 내가 띄울 때까지 안 뜬다")
    assert resvact.cancel(conn, iid, was="")[0] == 200
    _check_moved(conn, iid, _chg(fix), seen)
    assert _of(conn, iid).kind == "manual"


def test_canceling_supersedes_an_older_launch_failure(conn):
    """막힌 이슈에 예약을 걸었다 취소했다 — 「끊김」이 되살아나지 않고 사람이 띄울 판이다. 취소한 뒤의 실패는 선다."""
    iid = _issue(conn)
    _log(conn, iid, B1, 5)
    assert resvact.book(conn, iid, _day(6), "", was="")[0] == 200 and resvact.cancel(conn, iid, was=_day(6))[0] == 200
    assert _of(conn, iid).kind == "manual" and _bucket(conn, iid) == "대기"
    tracker.add_log(conn, iid, B1)
    assert (_of(conn, iid).kind, _of(conn, iid).code, _bucket(conn, iid)) == ("broken", "B1", "내 차례")
    other = _issue(conn)                                     # 표식이 떨어졌으면 취소가 실패를 가리지 않는다
    _log(conn, other, B1, 5)
    tracker.add_log(conn, other, f"{reserve.CANCEL_HEAD} 12-13")
    assert _of(conn, other).code == "B1"


def test_launching_before_a_ledger_date_keeps_it(conn):
    iid = _reserved(conn, "ledger", rounds=1)
    chg = _chg(_of(conn, iid).fixes[1])
    assert chg["예약"] == ("", f"{_wd(_day(6))} 08:00 그대로 — 그때 또 뜬다") and chg["먼저 잴 것"] == ("", "이레 지켜보기")
    _press_launch(conn, iid)
    assert chg["세션"] == ("없음", "2회차") and reserve.of(conn, tracker.get(conn, iid)).at == _day(6)


def test_launching_before_a_row_date_uses_it_up(conn):
    iid = _reserved(conn, "row")
    chg = _chg(_of(conn, iid).fixes[1])
    assert chg["예약"] == (f"{_wd(_day(6))} 08:00", "쓴 것으로 끝난다")
    _press_launch(conn, iid)
    assert reserve.of(conn, tracker.get(conn, iid)) is None


@pytest.mark.parametrize("n", [3, -1])
def test_a_booked_day_over_a_waiting_pan(conn, n):
    """기다림 판이 섞인 장부 위의 예약 — 그날까지 그 판도 안 뜬다. 먼저 띄우면 예약은 끝나고 그 판이 제 날짜로 돌아온다."""
    import batch
    iid = _issue(conn, state="doing", body=_pans(DONE, _until(n), "", ""))
    p = _plan(conn, iid, "book")
    assert _chg(p.fix)["예약"] == ("없음", f"{_wd(_day(1))} 08:00") and p.other is None
    assert resvact.book(conn, iid, _day(6), "재기", was="")[0] == 200
    assert _of(conn, iid).first.startswith(_day(6)[5:]) and _plan(conn, iid, "edit").other is None
    batch.wake_waiting_pans(now=f"{_day(max(n, 0))}T08:00:00", conn=conn)
    assert tracker.sessions_for(conn, iid) == [] and tracker.get(conn, iid)["resv_at"] == f"{_day(6)}T08:00"     # 새로 쓰는 꼴은 늘 시각을 붙인다(이슈 #20485 3-2)
    when = _day(n)[5:] if n > 0 else "다음 차례(10분 안)"  # 10분 tick 이 깨운다 — 「다음 08:00」은 「다음 차례(10분 안)」(이슈 #20485 3-2)
    assert _chg(_of(conn, iid).fixes[1])["예약"] == (f"{_wd(_day(6))} 08:00", f"쓴 것으로 끝난다 · 판 2 의 기다림은 {when} 에 깨운다")
    _press_launch(conn, iid)
    batch.wake_waiting_pans(now=f"{_day(max(n, 1))}T08:00:00", conn=conn)
    assert pan_ledger.pan_woken(conn, iid, 2, _day(n))


def test_launching_before_a_row_date_does_not_promise_a_pan_already_woken(conn):
    iid = _issue(conn, state="doing", body=_pans(DONE, _until(-1), "", ""))
    tracker.resv_set(conn, iid, _day(6), "")
    tracker.add_log(conn, iid, f"{pan_ledger.WAKE_TAG} 판 2 {_day(-1)} — launched")
    assert _chg(_of(conn, iid).fixes[1])["예약"][1] == "쓴 것으로 끝난다"


def test_launching_before_an_event_keeps_waiting_for_it(conn):
    push = _issue(conn, tags="wait:push")
    assert _chg(_of(conn, push).fixes[1])["예약"] == ("", "다음 push 뒤에 또 뜬다")
    _press_launch(conn, push)
    assert "wait:push" in tracker.get(conn, push)["tags"]


def test_a_blank_condition_is_not_something_to_measure(conn):
    iid = _issue(conn, state="doing", body=_pans(_until(6, reserve.COND_BLANK)))
    assert "먼저 잴 것" not in _chg(_of(conn, iid).fixes[1])


def test_windows_say_why_they_cannot(conn):
    """주소로 바로 열 수 있는 창이라 지금 할 수 없으면 까닭을 말한다."""
    plain, done, held = _issue(conn), _issue(conn, state="done"), _issue(conn, state="hold")
    for iid, do, why in ((plain, "edit", "지금은 예약이 없다"), (plain, "cancel", "지금은 예약이 없다"), (done, "now", "닫힌 이슈다"),
                         (done, "book", "닫힌 이슈다"), (held, "book", "사람이 보류했다"), (held, "cancel", "지금은 예약이 없다")):
        fix = _plan(conn, iid, do).fix
        assert fix.changes == () and fix.hint.startswith(why), (do, fix)


def _wake_job(conn):
    import batch
    batch.ensure_catalog_jobs(conn)
    return tracker.batch_job_by_key(conn, "pan-wake")["id"]


@pytest.mark.parametrize("how", ["off", "no-schedule", "deleted"])
def test_reservations_do_not_run_when_the_waker_is_off(conn, how):
    """「판 깨우기」가 안 돌면 그날이 와도 안 뜬다 — 예약 줄이 어긋남이고 결론이 그렇게 말한다."""
    iid, jid = _reserved(conn, "ledger"), _wake_job(conn)
    assert _of(conn, iid).kind == "resv" and _off(_of(conn, iid)) == []
    conn.execute({"off": "UPDATE batch_job SET enabled=0 WHERE id=?", "no-schedule": "DELETE FROM batch_schedule WHERE job_id=?",
                  "deleted": "DELETE FROM batch_job WHERE id=?"}[how], (jid,))
    conn.commit()
    d = _of(conn, iid)
    assert d.first == f"{_day(6)[5:]} 이 와도 안 뜬다 — 판 깨우기가 꺼져 있다" and d.open and _off(d) == ["예약"] and d.ok == ""
    assert _ev(d, "예약").note == f"{_day(6)[5:]} 이 와도 안 뜬다 — 판 깨우기가 꺼져 있다"
    assert _labels(d) == ["edit 예약 변경", "now 지금 띄우기"]
    assert _chg(d.fixes[1])["예약"][1] == f"{_wd(_day(6))} 08:00 그대로 — 판 깨우기가 꺼져 있다"
    assert _plan(conn, _issue(conn), "book").stop == "판 깨우기가 꺼져 있다"
    missed = _issue(conn, state="doing", body=_pans(_until(-3)), rounds=1)
    d = _of(conn, missed)
    assert "다음 08:00" not in d.second + _ev(d, "예약").note + str(_chg(d.fixes[0])) and "판 깨우기가 꺼져 있다" in d.second
    _hold(conn, iid)
    assert _chg(_of(conn, iid).fixes[0])["예약"] == ("멈춤", "저절로 안 뜬다 — 판 깨우기가 꺼져 있다")


@pytest.mark.parametrize("state, why", [("wait", resvact.TEAM_RISING), ("promoting", resvact.TEAM_RISING), ("held", resvact.TEAM_STUCK)])
def test_an_issue_on_its_way_to_the_team_says_why_it_cannot_be_booked(team, state, why):
    iid = _issue(team)
    team.execute("INSERT INTO team_pending(issue_id, at, op_id, body, state) VALUES(?, '', 'op', '{}', ?)", (iid, state))
    team.commit()
    fix = _of(team, iid).fixes[1]
    assert (fix.kind, fix.changes, fix.hint) == ("book", (), why) and _plan(team, iid, "book").fix.hint == why
    assert _of(team, _issue(team)).fixes[1].changes


def test_team_issue_is_booked_only_where_the_ledger_can_hold_it(team):
    """팀 이슈는 남은 판이 하나일 때만 — 이슈 행의 칸은 이 PC 에만 남는다. 담당이 비었으면 거는 사람이 담당이 된다."""
    team_fixture.team_issue(team, 150, size="S", tags="repo:edge", assignee="")
    fix = _of(team, 150).fixes[1]
    assert (fix.kind, fix.changes, fix.hint) == ("book", (), resvact.TEAM_NO_PAN)
    team_fixture.team_issue(team, 151, size="S", tags="repo:edge", assignee="", body=_pans(""))
    fix = _of(team, 151).fixes[1]
    assert _chg(fix)["담당"] == ("없음", "나")
    _check_book(team, 151, fix, _day(1))
    assert tracker.get(team, 151)["assignee"] == "alice"
    team_fixture.team_issue(team, 152, size="S", tags="repo:edge", assignee="bob", body=_pans(_until(6)))
    edit, now = _of(team, 152).fixes
    assert edit.changes == () and edit.hint == "담당이 아니다(담당 bob)" and _chg(now)["담당"] == ("bob", "나")


# ── 그물 ────────────────────────────────────────────────────────────────────

def test_every_chain_kind_has_a_conclusion(conn):
    """갈래가 늘면 여기가 짚는다 — 위 시험들이 만든 갈래의 모음이 `chain_state.KINDS` 다."""
    src = open(diagnose.__file__, encoding="utf-8").read()
    body = src[src.index("def _conclude"):src.index("def _idle_first")]
    assert [k for k in chain_state.KINDS if k != "idle" and f'"{k}"' not in body] == []


def test_next_view_is_not_loaded_at_import():
    heads = [ln for ln in open(diagnose.__file__, encoding="utf-8") if ln.startswith(("import ", "from "))]
    assert heads and not any("next_view" in ln for ln in heads)
