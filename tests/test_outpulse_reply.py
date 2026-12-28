"""outpulse.py 의 줄 재료·5초 답 `/issues/pulse`·「출력 없음으로 볼 때까지」 설정(이슈 #20699 작업 2)."""
import datetime as dt
import json
import urllib.request

import pytest

import cache
import console
import defaults
import flow
import helpers
import issuegroup
import merge_progress
import outpulse as op
import people
import pulse_view
import relayproto
import sessionlist as sl
import tracker

NOW = dt.datetime(2026, 10, 12, 15, 0, 0)
AT = NOW.timestamp()
SID = "aaaaaaaa-1111-4222-8333-444444444444"


def ago(**kw):
    return (NOW - dt.timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%S")


def utc(**kw):
    """집계기 행의 시각 꼴 — `ago` 와 같은 순간."""
    return (NOW - dt.timedelta(**kw) - dt.timedelta(hours=9)).strftime("%Y-%m-%dT%H:%M:%SZ")


def facts(out=1000, quiet=5, **kw):
    """도는 도구가 없고 `quiet` 초 전에 마지막으로 움직인 기록."""
    base = dict(out=out, bars=(0,) * 9 + (out,), last=AT - quiet, moved=AT - quiet, first=AT - 3600, ended=None, tools=(), subs=())
    return op.Facts(**{**base, **kw})


@pytest.fixture
def seen(monkeypatch):
    """세션 id → 기록의 사실. 없는 id 는 못 읽는 기록이다."""
    table = {}
    monkeypatch.setattr(op, "facts", lambda sid, now: table.get(sid))
    monkeypatch.setattr(op, "_SHARED", {})
    monkeypatch.setattr(op, "_LIST", (None, None))
    return table


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def rnd(n, bg, sid, start, end=""):
    return sl.Round(7, n, 1, bg, sid, "launch", start, end)


def base(**kw):
    return dict({"key": "s-" + SID[:8], "sid": SID, "kind": "working", "live": True, "start": ago(minutes=36), "run": 30,
                 "prev_out": 5000, "prev_run": 60, "prev_missing": 0, "rounds": 2}, **kw)


def srow(iid, bg=SID[:8], group="work", kind="working", **kw):
    """세션 목록 행 — 흐름이 읽는 칸과 이 판의 `pulse`."""
    live = group == "work"
    p = kw.pop("pulse", base(key="s-" + bg, sid=bg, kind=kind, live=live))
    out = {"key": bg, "bg": bg, "sid": bg, "iid": iid, "title": "t", "n": 1, "gen": 1, "group": group, "kind": kind,
           "status": "고치는 중", "cost": "$1.0", "run": "36분", "bar": [], "start": ago(minutes=36), "ended_at": "", "live": live,
           "wait_min": None, "steps": None, "g": group, "ended": "" if live else "done", "last_state": "", "job": "", "job_at": "",
           "detail": "", "last_at": "", "flow_only": False, "pulse": p, **kw}
    if p is None:
        del out["pulse"]
    return out


def flow_rows(conn, srows):
    issues = tracker.collapse_chains(conn, tracker.list_issues(conn))
    for i in issues:                                              # 사슬 구성원은 `flow.collect` 가 붙인다
        i["_members"] = [{"id": m["id"], "state": m["state"], "done_at": m["done_at"]} for m in tracker.chain_of(conn, i["id"])]
    return flow.rows(issues, srows, tracker.merge_reqs(conn), {},
                     today="2026-10-12", now=NOW)


def merge_run(conn, iid, state="running"):
    rid = conn.execute("INSERT INTO merge_request (issue_id, repo, branch, base, state, created, updated) VALUES (?,?,?,?,?,?,?)",
                       (iid, "watchdog", f"b{iid}", "main", state, ago(minutes=2), ago(minutes=2))).lastrowid
    conn.commit()
    return rid


# ── 지난 회차의 몫 ──

def test_base_skips_same_session():
    """집계기 행은 세션마다 하나다 — 지금 세션을 이어 쓴 지난 회차를 출력까지 더하면 이번 출력을 두 번 센다. 시간은 회차마다 따로다."""
    mine = [rnd(1, "b1", "s1", ago(hours=9), ago(hours=6)), rnd(2, "b2", SID, ago(hours=6), ago(hours=3)),
            rnd(3, "b3", "s3", ago(hours=3), ago(minutes=36)), rnd(4, "b4", SID, ago(minutes=36))]
    mangru = {"s1": {"output_tokens": 100, "sub_output_tokens": 20, "last_activity_at": utc(hours=8)},
              SID: {"output_tokens": 9999, "sub_output_tokens": 0, "last_activity_at": utc(minutes=1)}}
    got = op.base_of(mine[-1], mine, mangru, NOW, live=True, kind="working", run_min=36, start=mine[-1].start)
    assert got == {"key": "s-b4", "sid": SID, "kind": "working", "live": True, "halt": False, "start": ago(minutes=36), "run": 36,
                   "prev_out": 120, "prev_run": 60 + 180, "prev_missing": 1, "rounds": 4}
    assert json.loads(json.dumps(got)) == got                       # 세션 목록 캐시가 JSON 으로 둔다


def test_base_counts_a_resumed_earlier_session_once():
    mine = [rnd(1, "b1", "s1", ago(hours=9), ago(hours=6)), rnd(2, "b2", "s1", ago(hours=6), ago(hours=3)),
            rnd(3, "b3", SID, ago(hours=1))]
    mangru = {"s1": {"output_tokens": 100, "last_activity_at": utc(hours=5)}}
    got = op.base_of(mine[-1], mine, mangru, NOW, live=True, kind="working", run_min=60, start=mine[-1].start)
    assert (got["prev_out"], got["prev_run"], got["prev_missing"]) == (100, 180 + 60, 0)


def test_base_without_earlier_rounds():
    r = rnd(1, "b1", SID, ago(hours=1))
    one = op.base_of(r, [r], {}, NOW, live=True, kind="working", run_min=60, start=r.start)
    free = op.base_of(r._replace(iid=None), [r], {}, NOW, live=True, kind="working", run_min=None, start="")
    for got in (one, free):
        assert (got["rounds"], got["prev_out"], got["prev_run"], got["prev_missing"]) == (1, None, None, 0)


# ── 줄 하나의 값 ──

def test_entry_adds_round_to_issue(seen):
    seen[SID] = facts(1000)
    e = op.entry(base(), AT, quiet_s=180)
    assert (e["round"], e["issue"], e["run"], e["irun"], e["missing"]) == (1000, 6000, 36, 96, 0)
    assert e["key"] == "s-aaaaaaaa" and e["live"] is True and e["last"] == AT - 5 and len(e["bars"]) == 10
    assert e["wait"] == {"k": "", "at": None} and e["gate"] is None
    one = op.entry(base(rounds=1, prev_out=None, prev_run=None), AT, quiet_s=180)
    assert one["issue"] is None and one["irun"] is None


def test_entry_without_usage(seen):
    for f in (None, facts(0, first=None, last=None, moved=None)):              # 기록이 없다 · 읽을 수 있는 줄이 하나도 없다
        seen[SID] = f
        e = op.entry(base(), AT, quiet_s=180)
        assert e["round"] is None and e["bars"] is None and e["issue"] is None and e["run"] == 36


def test_entry_run_stops_with_the_session(seen):
    """쉬거나 끝난 세션의 시간은 목록을 지을 때 잰 값이다 — 지금까지로 세면 쉬는 시간이 더해진다."""
    seen[SID] = facts(1000, quiet=4000)
    for kw in ({"kind": "idle"}, {"kind": "merge"}, {"kind": "next", "live": False}):
        e = op.entry(base(**kw), AT, quiet_s=180)
        assert e["run"] == 30 and e["wait"]["k"] == "" and e["live"] is False


def test_free_session_without_start_uses_the_first_line(seen):
    seen[SID] = facts(first=AT - 600)
    assert op.entry(base(start="", run=None), AT, quiet_s=180)["run"] == 10


def test_entry_is_none_when_nothing_is_known(seen):
    assert op.entry(None, AT, quiet_s=180) is None
    assert op.entry(base(live=False, run=None), AT, quiet_s=180) is None


# ── 게이트 ──

def band(cur=None, elapsed=88, normal=166, **kw):
    st = [{"name": n, "n": i, "state": s, "normal_sec": (cur or {}).get("normal_sec")}
          for i, (n, s) in enumerate((("준비", "done"), ("짧은점검", "run"), ("올리기", "todo")), 1)]
    return {"rid": 41, "issue": 7, "state": "running", "stages": st, "idx": 2, "total": 3, "current": cur,
            "elapsed_sec": elapsed, "normal": {"sec": normal}, **kw}


def cur(elapsed, normal):
    return {"name": "짧은점검", "n": 2, "elapsed_sec": elapsed, "started_epoch": AT - elapsed, "normal_sec": normal}


def test_gate_uses_the_stage_time():
    assert op.gate_of(band(cur(53, 100))) == {
        "key": "g-41", "stage": "짧은점검", "idx": 2, "total": 3, "pct": 53, "late_s": None, "elapsed_s": 53, "normal_s": 100,
        "segs": ["done", "run", "todo"]}


def test_gate_pct_falls_back_to_whole():
    g = op.gate_of(band(cur(30, None)))
    assert (g["pct"], g["elapsed_s"], g["normal_s"], g["late_s"]) == (53, 88, 166, None)
    g = op.gate_of(band(cur(30, None), normal=None))
    assert (g["pct"], g["late_s"], g["normal_s"]) == (None, None, None)


def test_gate_late():
    g = op.gate_of(band(cur(220, 100)))
    assert (g["pct"], g["late_s"]) == (99, 120)


def test_gate_wins_only_when_session_rests(conn, seen):
    seen[SID[:8]] = facts()
    iid = tracker.create(conn, "게이트", size="M")
    rid = merge_run(conn, iid)
    for kind, key in (("working", "s-" + SID[:8]), ("quiet", "s-" + SID[:8]), ("merge", f"g-{rid}"), ("idle", f"g-{rid}")):
        rows = flow_rows(conn, [srow(iid, kind=kind)])
        op.attach(conn, rows, AT)
        tk = rows[0]["tk"]
        assert tk["key"] == key, kind
        assert (tk["gate"] is not None) == (tk["wait"]["k"] == "gate") == key.startswith("g-")
        assert tk["round"] == 1000                                # 게이트 줄도 이번 회차의 출력을 든다


# ── 목록의 줄과 5초 답 ──

def world(conn, seen):
    """줄 다섯 — 일하는 것, 조용한 것, 끝난 세션 뒤의 게이트, 이슈 없는 세션, 머지를 기다리는 것."""
    ids = [tracker.create(conn, f"이슈 {n}", size="M") for n in range(4)]
    rid = merge_run(conn, ids[2])
    rows = [srow(ids[0], "aaaaaaa1"), srow(ids[1], "aaaaaaa2"), srow(ids[2], "aaaaaaa3", "ended", "next"),
            srow(None, "aaaaaaa4", pulse=base(key="s-aaaaaaa4", sid="aaaaaaa4", rounds=1, prev_out=None, prev_run=None)),
            srow(ids[3], "aaaaaaa5", kind="merge")]
    seen.update({"aaaaaaa1": facts(1000), "aaaaaaa2": facts(2000, quiet=300), "aaaaaaa3": facts(3000, quiet=900),
                 "aaaaaaa4": facts(4000), "aaaaaaa5": facts(5000, quiet=900)})
    cache.save("sl-list-0", [rows, [], 0])
    return rows, rid


def test_first_paint_and_reply_agree(conn, seen):
    """처음 그린 줄과 5초 답의 값이 같다. 답에는 글(`say`)이 더 실리는데 목록이 같은 때 짓는 글과 한 글자도 다르지 않아야 한다."""
    srows, rid = world(conn, seen)
    rows = flow_rows(conn, srows)
    op.attach(conn, rows, AT)
    want = {r["tk"]["key"]: r["tk"] for r in rows if "tk" in r}
    got = op.reply(tracker.connect, AT, None)
    assert got["state"] == "ready" and got["at"] == AT
    assert {e["key"]: {k: v for k, v in e.items() if k != "say"} for e in got["rows"]} == want
    assert all(e["say"] == pulse_view.said(want[e["key"]], AT) for e in got["rows"])
    assert set(want) == {"s-aaaaaaa1", "s-aaaaaaa2", f"g-{rid}", "s-aaaaaaa4", "s-aaaaaaa5"}
    assert want["s-aaaaaaa2"]["wait"]["k"] == "quiet" and want["s-aaaaaaa5"]["wait"]["k"] == ""


def test_a_session_the_ledger_has_not_timed_yet_takes_its_start_from_the_transcript(conn, seen):
    """갓 뜬 세션은 장부에 시작이 아직 없다 — 처리 중 줄의 첫 칸이 「모름」이 아니라 기록의 첫 줄부터 잰 시간이다(이슈 #20762)."""
    srows, _rid = world(conn, seen)
    rows = flow_rows(conn, srows)
    free = next(r for r in rows if r["iid"] is None)
    free["grp"]["at"]["run"] = ""
    op.attach(conn, rows, AT)
    assert free["tk"]["run"] is not None
    assert issuegroup.when(free, "run", dt.datetime.fromtimestamp(AT)).text.endswith("째")


def test_gate_of_a_chained_issue_finds_the_line_session(conn, seen):
    """요청은 앞 이슈 것이고 세션은 이어받은 이슈 것이다 — 줄은 하나라 5초 답도 그 세션의 출력을 실어야 한다."""
    a = tracker.create(conn, "앞", size="M")
    b = tracker.create(conn, "뒤", size="M")
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (a, b))
    conn.execute("UPDATE issue SET state='done', done_at=? WHERE id=?", (ago(hours=1), a))
    rid = merge_run(conn, a)
    srows = [srow(b, "aaaaaaa1", kind="merge")]
    seen["aaaaaaa1"] = facts(1000)
    cache.save("sl-list-0", [srows, [], 0])
    rows = flow_rows(conn, srows)
    op.attach(conn, rows, AT)
    got = {e["key"]: e for e in op.reply(tracker.connect, AT, None)["rows"]}
    assert rows[0]["tk"]["key"] == f"g-{rid}" and dict(got[f"g-{rid}"], say=None) == dict(rows[0]["tk"], say=None)


def test_reply_never_builds_the_list(conn, seen, monkeypatch):
    world(conn, seen)

    def boom(*a, **k):
        raise AssertionError("5초 답이 목록을 지었다")
    for mod, name in ((sl, "_list_fetch"), (cache, "cached"), (cache, "cached_nowait"), (cache, "refresh")):
        monkeypatch.setattr(mod, name, boom)
    loads, load = [], cache.load
    monkeypatch.setattr(cache, "load", lambda *a, **k: loads.append(1) or load(*a, **k))
    assert op.reply(tracker.connect, AT, None)["rows"]
    assert op.reply(tracker.connect, AT + 5, None)["at"] == AT + 5
    assert len(loads) == 1                                        # 목록 파일이 그대로면 다시 풀지 않는다


def test_reply_shares_one_answer_for_two_seconds(conn, seen, monkeypatch):
    world(conn, seen)
    first = op.reply(tracker.connect, AT, None)
    assert op.reply(tracker.connect, AT + 1.5, None) is first
    monkeypatch.setattr(op, "quiet_s", lambda conn, viewer: 600)
    other = op.reply(tracker.connect, AT + 1.5, None)               # 기준이 다른 사람은 제 답을 받는다
    assert {e["key"]: e["wait"]["k"] for e in other["rows"]}["s-aaaaaaa2"] == ""


def test_reply_skips_the_bands_without_a_running_gate(conn, seen, monkeypatch):
    iid = tracker.create(conn, "차례", size="M")
    merge_run(conn, iid, "approved")
    seen["aaaaaaa1"] = facts()
    cache.save("sl-list-0", [[srow(iid, "aaaaaaa1")], [], 0])
    monkeypatch.setattr(merge_progress, "live_bands", lambda *a, **k: pytest.fail("도는 요청이 없다"))
    assert [e["key"] for e in op.reply(tracker.connect, AT, None)["rows"]] == ["s-aaaaaaa1"]


def test_reply_keeps_when_cache_empty(seen):
    assert op.reply(tracker.connect, AT, None) == {"state": "keep"}


def test_rows_from_an_older_cache_get_no_cell(conn, seen):
    iid = tracker.create(conn, "옛 캐시", size="M")
    srows = [srow(iid, pulse=None)]
    rows = flow_rows(conn, srows)
    op.attach(conn, rows, AT)
    assert "tk" not in rows[0] and rows[0]["lead"] == "work"
    cache.save("sl-list-0", [srows, [], 0])
    assert op.reply(tracker.connect, AT, None)["rows"] == []


def test_only_running_rows_get_a_cell(conn, seen):
    seen[SID[:8]] = facts()
    iid = tracker.create(conn, "내 차례", size="M")
    rows = flow_rows(conn, [srow(iid, group="wait", kind="ask")])
    op.attach(conn, rows, AT)
    assert rows[0]["bucket"] == "me" and "tk" not in rows[0]


def test_blocked_row_gets_a_cell_only_while_it_runs(conn, seen):
    """닫혔는데 뒷일이 남은 이슈는 `bucket` 이 `run` 이어도 세션이 끝났으면 뒷일 줄에 선다 — 끝난 세션의 「0분」이 거기 서면 안 된다. 세션이 돌면
    「처리 중」의 행이라 칸이 선다(이슈 #20762)."""
    iid = tracker.create(conn, "막힌 이슈", size="M")
    rows = flow_rows(conn, [srow(iid)])
    ran, ended = dict(rows[0], blocked=True), dict(rows[0], blocked=True, closed=True, session=None, grp={})
    op.attach(conn, [ran, ended], AT)
    assert "tk" in ran and "tk" not in ended


def test_attach_failure_leaves_every_row_alone(conn, seen, monkeypatch, capsys):
    srows, _rid = world(conn, seen)
    rows = flow_rows(conn, srows)
    monkeypatch.setattr(op, "facts", lambda sid, now: facts(quiet=300) if sid != "aaaaaaa4" else 1 / 0)
    op.attach(conn, rows, AT)
    assert not any("tk" in r for r in rows) and not any(r["why"] == "조용함" for r in rows)
    assert "ZeroDivisionError" in capsys.readouterr().err


def test_quiet_row_reads_as_quiet(conn, seen):
    seen[SID[:8]] = facts(quiet=240)
    iid = tracker.create(conn, "조용", size="M")
    rows = flow_rows(conn, [srow(iid)])
    before = rows[0]["why"]
    assert rows[0]["lead"] == "work" and before == "고치는 중"
    op.attach(conn, rows, AT)
    assert (rows[0]["lead"], rows[0]["why"]) == ("quiet", "조용함")
    assert rows[0]["tk"]["wait"] == {"k": "quiet", "at": AT - 240}


@pytest.mark.parametrize("fact,halt,want,k", [
    (dict(quiet=1200, ended=AT - 1200), False, ("work", "시험을 기다린다"), "tool"),        # 백그라운드 명령 20분째
    (dict(quiet=5), False, ("work", "시험을 기다린다"), ""),                                # 한 턴이 길어 잡 타임라인만 멈췄다
    (dict(quiet=1200, ended=AT - 1200), True, ("quiet", "조용함 20분"), "quiet"),           # 턴을 마치고 쉰다
    (dict(quiet=1900, ended=AT - 1900), False, ("quiet", "조용함 20분"), "quiet"),          # 상한 30분을 넘었다
])
def test_mark_follows_the_record_when_the_list_says_quiet(conn, seen, fact, halt, want, k):
    """세션 목록은 잡 타임라인이 15분 멎으면 조용하다고 한다 — 한 줄에서 표지와 칸이 반대로 말하면 안 된다."""
    seen[SID[:8]] = facts(**fact)
    iid = tracker.create(conn, "긴 시험", size="M")
    p = base(sid=SID[:8], kind="quiet", halt=halt)
    rows = flow_rows(conn, [srow(iid, kind="quiet", status="조용함 20분째", detail="시험을 기다린다", pulse=p)])
    assert (rows[0]["lead"], rows[0]["why"]) == ("quiet", "조용함 20분")
    op.attach(conn, rows, AT)
    assert (rows[0]["lead"], rows[0]["why"]) == want and rows[0]["tk"]["wait"]["k"] == k


def test_waiting_reservation_and_unread_record_keep_the_list_words(conn, seen):
    iid = tracker.create(conn, "예약", size="M")
    rows = flow_rows(conn, [srow(iid, kind="quiet", status="조용함 20분째")])
    op.attach(conn, rows, AT)                                   # 기록을 못 읽었다 — 목록의 말이 정본이다
    assert (rows[0]["lead"], rows[0]["tk"]["round"]) == ("quiet", None)
    seen[SID[:8]] = facts()
    rows = flow_rows(conn, [srow(iid, kind="quiet", status="조용함 20분째")])
    rows[0].update(lead="wait", why="예약 12-23 09:00")
    op.attach(conn, rows, AT)
    assert (rows[0]["lead"], rows[0]["why"]) == ("wait", "예약 12-23 09:00")


# ── 세션 목록이 싣는 재료 ──

def test_session_list_carries_the_base(conn, monkeypatch):
    iid = tracker.create(conn, "회차 둘", size="M")
    for bg, sid, start in (("b0000001", "s1", ago(hours=5)), (SID[:8], SID, ago(minutes=36))):
        conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin, attached_at)"
                     " VALUES (?,?,?,?,?,'launch','')", (iid, bg, sid, start, bg))
    conn.commit()
    monkeypatch.setattr(sl, "_registry", lambda notes, shown=False: [])
    monkeypatch.setattr(sl, "sessionref_by_id", lambda sids: {
        "s1": {"output_tokens": 700, "sub_output_tokens": 50, "last_activity_at": utc(hours=4)}})
    rows, _notes = sl.list_rows(conn, now=NOW)
    p = next(r for r in rows if r["bg"] == SID[:8])["pulse"]
    assert (p["key"], p["sid"], p["prev_out"], p["prev_run"], p["rounds"]) == ("s-aaaaaaaa", SID, 750, 60, 2)
    assert p["live"] is False and p["kind"] not in op.BUSY


def test_busy_kinds_are_the_working_group():
    """일하는 중 묶음의 종류는 도는 것과 쉬는 것으로 갈린다 — 새 종류가 생기면 여기서 정한다."""
    assert op.REST == tuple(sl.RESTING) and set(sl.STILL) - set(sl.RESTING) <= set(op.BUSY)


# ── 설정 ──

def test_quiet_setting(conn):
    s = defaults.spec("issues.pulse_quiet_min")
    assert (s.group, s.kind, [v for v, _n in s.options], s.default, s.scope) == ("ui", "select", ["2", "3", "5", "10"], "3", "person")
    assert "issues.pulse_quiet_min" in people.PERSON_KEYS
    assert op.quiet_s(conn, None) == 180
    tracker.setting_set(conn, "issues.pulse_quiet_min", "5")
    assert op.quiet_s(conn, None) == 300
    assert op.quiet_s(None, None) == 180                            # 못 읽으면 공장값


# ── 라우트 ──

def test_route_is_json_and_unlogged(tmp_path, monkeypatch):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    monkeypatch.setattr(op, "reply", lambda make, now, viewer: {"state": "ready", "at": 1.0, "rows": []})
    with helpers.LiveConsole() as c:
        with urllib.request.urlopen(c.base + op.DATA_PATH, timeout=10) as r:
            assert r.status == 200 and r.headers["Cache-Control"] == "no-store"
            assert r.headers["Content-Type"] == "application/json; charset=utf-8"
            assert json.load(r) == {"state": "ready", "at": 1.0, "rows": []}
        c.get("/fresh")
        helpers.log_lines(str(log), 1)
    assert op.DATA_PATH not in log.read_text() and op.DATA_PATH in console.CORE_HAND_ADDRS


@pytest.mark.parametrize("who", [{relayproto.H_TICKET: "0123456789abcdef" * 2}, {relayproto.H_GUEST: "1"}], ids=["표", "손님"])
def test_route_is_closed_to_tickets_and_guests(relay_srv, who, monkeypatch):
    monkeypatch.setattr(op, "reply", lambda *a: pytest.fail("답을 지었다"))
    code, headers, body = helpers.relay_request(relay_srv, "GET", op.DATA_PATH, who)
    assert code == 404 and body == b"" and "application/json" not in headers.get("content-type", "")
