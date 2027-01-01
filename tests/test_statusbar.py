"""상태 표시줄(`statusbar.py`·`GET /statusbar`, 이슈 #20109) — 문턱 표, 값 모으기, 칸·판 조각, 10분 바탕, 라우트."""
import datetime as dt
import json
import os
import re
import sqlite3
import time
from html.parser import HTMLParser

import pytest

import boxstat
import cache
import changes
import config
import console
import defaults
import helpers
import issues
import menucount as mc
import merge_progress
import merge_queue
import merge_worker
import notify
import permask
import plugin_registry
import relayproto
import sessionlist
import settings_page
import statusbar as sb
import teamapi
import teamver
import tracker

NOW = dt.datetime.now().replace(microsecond=0)
TS = NOW.timestamp()
GB = 1 << 30
EVIL = '<img src=x onerror=1>"&'
KEYS = ["scope", "dec", "turn", "perm", "sink", "sec", "merge", "sess", "batch", "acct", "infra", "conn", "ver", "cpu", "load", "temp", "mem", "disk"]


def iso(d=NOW, **back):
    return (d - dt.timedelta(**back)).strftime("%Y-%m-%dT%H:%M:%S")


_REAL_SINK_STATE = getattr(notify, "sink_state", None)         # 아래 `_quiet` 가 「정상」으로 덮는다


def real_sinks(monkeypatch, names=("x",)):
    """진짜 발송 판정 — 켠 발송처는 `names`, 등록된 것은 `x` 하나."""
    monkeypatch.setattr(notify, "sink_state", _REAL_SINK_STATE)
    monkeypatch.setattr(notify, "_SINKS", {"x": lambda *a, **k: None})
    monkeypatch.setattr(notify, "_SINKS_LOADED", True)
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", ",".join(names))


class Box:
    """가짜 수집기 — `boxstat.Sampler` 의 읽는 쪽 둘만."""

    def __init__(self, **over):
        self.asked = 0
        self.v = {"at": TS, "cores": 4, "cpu": 12.0, "core_pct": [10.0, 95.0, 0.0, None], "cpu_hist": [None, 5.0, 95.0, 12.0],
                  "load": (1.5, 2.0, 2.5), "temp": {"now": 60.0, "high": 80.0},
                  "mem": {"used": 48 * GB, "total": 64 * GB, "free": 16 * GB, "swap_used": 20 * GB, "swap_total": 80 * GB},
                  "disk": [{"path": "/", "pct": 62, "used": 600 * GB, "size": 1800 * GB, "avail": 900 * GB}],
                  "net": [{"dev": "eno1", "rx": 2048.0 * 1024, "tx": 1024.0, "rx_hist": [None, 2048.0 * 1024], "tx_hist": [None, 1024.0]}],
                  "procs": {"state": "off", "by_cpu": []}, **over}

    def view(self):
        return self.v

    def procs_wanted(self):
        self.asked += 1


class Clock:
    def __init__(self, t=TS):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    """조용한 콘솔 — 발송 정상, 플러그인 없음, 팀·사외 길 없음. 시험이 필요한 것만 켠다."""
    monkeypatch.setattr(notify, "sink_state", lambda conn, now=None: None)
    monkeypatch.setattr(plugin_registry, "FRAGMENTS", {s: [] for s in plugin_registry.FRAGMENT_SLOTS})
    monkeypatch.delitem(plugin_registry.PROVIDERS, "infra", raising=False)
    monkeypatch.setattr(teamapi, "url", lambda: "")
    monkeypatch.setattr(sessionlist, "_LIVE_N", (None, None))
    monkeypatch.setattr(sb, "_STAGE_MEMO", (None, {}))
    monkeypatch.setattr(sb, "_VER_MEMO", (None, None))
    monkeypatch.setattr(sb, "_VER_FAIL", [None, 0.0])
    monkeypatch.setattr(config, "DEPLOY_DIR", "")          # 배포 자리 없음 — 「버전」 칸은 「모름」(라이브 배포 사본을 읽지 않는다)
    tracker.connect().close()


def menu(dec=mc.Tally(0), turn=mc.Tally(0)):
    """메뉴 숫자 손잡이(`Counter.view`)의 답 — `...` 을 주면 아직 못 센 칸이다."""
    return lambda: {p: t for p, t in ((mc.DECISIONS, dec), (mc.ISSUES, turn)) if t is not ...}


def board(box=None, **kw):
    kw.setdefault("menu", menu())
    kw.setdefault("clock", Clock())
    kw.setdefault("seq", lambda: 0)
    return sb.Board(box or Box(), **kw)


def line(box=None, **kw):
    return board(box, **kw).reply()["line"]


def pane(key, box=None, **kw):
    return board(box, **kw).reply(key)["pane"]["html"]


def cls(html):
    return re.match(r'<a class="([^"]*)"', html).group(1).split()


def text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", re.sub(r'<span class="msr".*?</span>', "", html)).split())


# ── 문턱 ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("key, value, want", [
    ("cpu", 89, ""), ("cpu", 90, "warn"), ("cpu", 100, "warn"),
    ("load", 1.0, ""), ("load", 1.01, "warn"),
    ("temp", -1, ""), ("temp", 0, "warn"), ("temp", 9, "warn"), ("temp", 10, "stop"),
    ("mem", 89, ""), ("mem", 90, "warn"),
    ("disk", 85, ""), ("disk", 86, "warn"), ("disk", 94, "warn"), ("disk", 95, "stop"),
    ("acct", 79, ""), ("acct", 80, "warn"), ("acct", 94, "warn"), ("acct", 95, "stop"),
    ("batch", 3 * 3600, "warn"), ("batch", 3 * 3600 + 1, ""),
    ("sess", 120, ""), ("sess", 121, "warn"),
    ("cpu", None, ""), ("batch", None, "")])
def test_judge_boundaries(key, value, want):
    assert sb.judge(key, value) == want


def test_infra_screen_reads_the_same_disk_limit():
    assert console.DISK_WARN_PCT == sb.warn_at("disk") == 85


# ── 답의 꼴과 들고 있기 ───────────────────────────────────────────────────────

def test_reply_shape_and_quiet_console():
    got = board().reply()
    assert list(got) == ["at", "line", "asks", "turns", "pane"] and got["at"] == TS and got["asks"] == [] and got["pane"] is None
    assert got["turns"] == {}
    assert list(got["line"]) == KEYS
    ln = got["line"]
    assert [k for k in KEYS if not ln[k]] == ["sink", "acct", "infra", "conn"]          # 플러그인도 팀도 없는 콘솔
    assert all(v.startswith('<a class="sb-c') and v.endswith("</a>") for v in ln.values() if v)
    assert all(cls(ln[k]) == ["sb-c", "sb-hand", "sb-keep", "sb-zero"] for k in ("dec", "turn", "perm"))
    assert "sb-calm" in cls(ln["merge"]) and "쉼" in text(ln["merge"])
    assert "sb-calm" in cls(ln["batch"]) and "sb-calm" in cls(ln["temp"]) and "sb-calm" in cls(ln["mem"])
    assert "sb-calm" not in cls(ln["cpu"]) + cls(ln["load"]) + cls(ln["disk"])        # 좁아져도 남는 타워 칸


def test_reply_asks_follow_the_decision_tally():
    """탭의 「답할 것」(이슈 #20088) — 「결정」 칸과 같은 셈의 이슈 번호다. 4초 안에는 줄과 같은 답이고 판을 물어도 같다."""
    clock, tally = Clock(), [mc.Tally(8, [_dec(1, 5)], perms=1, iids=[3, 5, 9])]
    b = board(clock=clock, menu=lambda: {mc.DECISIONS: tally[0], mc.ISSUES: mc.Tally(0)})
    got = b.reply()
    assert got["asks"] == [3, 5, 9] and '<b class="sb-big">7</b>' in got["line"]["dec"]
    tally[0] = mc.Tally(0)
    assert b.reply("me")["asks"] == [3, 5, 9]
    clock.t += 4
    assert b.reply()["asks"] == []


def test_reply_asks_none_when_decisions_fail():
    """못 읽은 것을 「답할 것 없음」으로 말하지 않는다 — 셸은 앞 값을 둔다."""
    def boom():
        raise RuntimeError("x")
    for m in (menu(None), menu(...), None, boom):        # 60초 넘게 못 셌다 · 아직 못 셌다 · 손잡이 없음 · 손잡이가 던진다
        assert board(menu=m).reply()["asks"] is None


# ── 대화 신호 turns(이슈 #20156 판 2) ─────────────────────────────────────────

@pytest.mark.parametrize("kind, want", [
    ("busy", "run"), ("shell", "run"), ("waking", "run"), ("relay", "run"),
    ("card", "halt"), ("perm", "halt"), ("perm_term", "halt"), ("wait", "halt"), ("ask", "halt"), ("held", "halt"), ("limit", "halt"),
    ("idle", "wait"), ("merge", "wait"), ("push", "wait"), ("unknown", "wait"), ("loading", "wait"), ("무슨 낱말", "wait"), ("", "wait"),
    ("gone", "end"), ("new", "end")])
def test_turn_state_words(kind, want):
    """머리 상태(`transcript.now_line` 의 kind — 대화 면과 같은 값)를 네 낱말로 — 모르는 종류는 쉬는 쪽이다."""
    assert sb.turn_state(kind) == want


def _row(kind, **kw):
    return {"type": kind, "timestamp": "2026-12-10T00:00:00Z", **kw}


def _say(text):
    return _row("assistant", message={"content": [{"type": "text", "text": text}]})


def _use(name="Bash"):
    return _row("assistant", message={"content": [{"type": "tool_use", "id": "t", "name": name, "input": {}}]})


def _result():
    return _row("user", message={"content": [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]}, toolUseResult={})


def _human(text, **kw):
    return _row("user", message={"content": text}, **kw)


def test_talk_lines_counts_what_the_talk_face_draws():
    """사람 글 하나·답 글 하나·이어진 도구 한 묶음이 각각 한 줄이다. 도구 묶음은 글이 나오면 끝난다."""
    rows = [_human("시작"), _use(), _result(), _use("Read"), _result(), _say("됐다"), _use(), _result()]
    assert sb.transcript.talk_lines(rows, False) == (4, True)
    assert sb.transcript.talk_lines([_use(), _result()], True) == (0, True)          # 앞 조각에서 이어진 도구 묶음이다
    assert sb.transcript.talk_lines([_say("끝"), _use()], True) == (2, True)         # 글이 묶음을 끊어 새 묶음이 선다
    assert sb.transcript.talk_lines([_use(), _say("글"), _use()], False) == (3, True)


def test_talk_lines_skips_what_is_not_a_line():
    rows = [_human("메타", isMeta=True), _human("   "), _result(), _say("  "), _row("attachment", attachment={"type": "queued_command"}),
            _row("system"), _row("assistant", isSidechain=True, message={"content": [{"type": "text", "text": "곁가지"}]}), "깨진 줄"]
    assert sb.transcript.talk_lines(rows, False) == (0, False)
    assert sb.transcript.talk_lines([_human("글"), _say("답")], True) == (2, False)


def _append(path, rows):
    with open(path, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def test_count_of_missing_file_is_zero(tmp_path):
    assert sb._count_of(str(tmp_path / "없다.jsonl")) == 0


def test_unreadable_transcript_keeps_the_last_count(monkeypatch, conn, tmp_path):
    a, b = _two_live(monkeypatch, conn, tmp_path)
    memo, bad, real = {}, str(tmp_path / f"{SID_B}.jsonl"), sb.sessfacts.get
    first = sb._turns(conn, NOW, memo, {})
    monkeypatch.setattr(sb.sessfacts, "get", lambda p, **k: None if p == bad else real(p, **k))
    assert sb._turns(conn, NOW, memo, {}) == first and set(memo["failed"]) == {b}


def test_unreadable_transcript_without_a_previous_value_still_tells_the_state(monkeypatch, conn, tmp_path):
    """줄 수를 못 읽어도 잰 상태는 싣는다(수는 0) — 빼면 셸이 「산 세션 없음」으로 읽는다."""
    a, b = _two_live(monkeypatch, conn, tmp_path)
    bad = tmp_path / f"{SID_B}.jsonl"
    bad.chmod(0)
    memo = {}
    got = sb._turns(conn, NOW, memo, {})
    assert got[b] == {"sid": SID_B[:8], "state": got[a]["state"], "n": 0} and set(memo["failed"]) == {b}


def test_unreadable_transcript_still_follows_the_registry(monkeypatch, conn, tmp_path):
    """못 읽는 동안에도 등록부의 busy → waiting 은 상태에 보이고, 수만 앞 값이다."""
    a, b = _two_live(monkeypatch, conn, tmp_path)
    rows = [_Reg(SID_A, SID_A[:8], "idle").row, _Reg(SID_B, SID_B[:8], "busy").row]
    _registry(monkeypatch, rows)
    memo = {}
    assert sb._turns(conn, NOW, memo, {})[b] == {"sid": SID_B[:8], "state": "run", "n": 2}
    bad = tmp_path / f"{SID_B}.jsonl"
    _append(str(bad), [_say("셋")])                                          # 늘었는데 못 읽는다
    bad.chmod(0)
    rows[1] = _Reg(SID_B, SID_B[:8], "waiting").row
    assert sb._turns(conn, NOW, memo, {})[b] == {"sid": SID_B[:8], "state": "halt", "n": 2}
    assert set(memo["failed"]) == {b}


class _Reg:
    """등록부 한 줄을 흉내 — `sessguard.registry_rows` 의 꼴."""

    def __init__(self, sid, bg, status):
        self.row = {"sid": sid, "bg": bg, "pid": 1, "status": status, "status_at": 0, "waiting_for": "", "started_at": 0, "sock": "",
                    "cwd": "", "kind": "bg", "spare": False}


SID_A, SID_B = "aaaaaaaa-1111-4222-8333-444444444444", "bbbbbbbb-1111-4222-8333-444444444444"


def test_turns_for_issues_with_live_sessions(monkeypatch, conn, tmp_path):
    """산 세션이 붙은 이슈만 싣는다 — 상태는 머리 상태에서, 줄 수는 받는 세션의 기록에서. 산 세션이 없는 이슈는 답에 없다."""
    a, b, c = (tracker.create(conn, t, size="S") for t in ("가", "나", "다"))
    tracker.add_session(conn, a, "t-a", claude_sid=SID_A, bg_id=SID_A[:8])
    tracker.add_session(conn, b, "t-b", claude_sid=SID_B, bg_id=SID_B[:8])
    path = tmp_path / f"{SID_A}.jsonl"
    _append(path, [_human("시작"), _say("답")])
    reg = [_Reg(SID_A, SID_A[:8], "waiting").row]                       # 가 — 권한 요청 기다림, 나 는 산 행이 없다
    monkeypatch.setattr(sb.sessguard, "registry_rows", lambda **k: reg)
    monkeypatch.setattr(sb.transcript, "path_for", lambda sid: str(path) if sid == SID_A else None)
    got = sb._turns(conn, NOW, {}, {})
    assert list(got) == [a] and got[a]["sid"] == SID_A[:8] and got[a]["n"] == 2
    assert got[a]["state"] == "halt"
    assert c not in got and b not in got


def _two_live(monkeypatch, conn, tmp_path):
    """산 세션이 붙은 이슈 둘(가·나) — 둘 다 쉬는 중이고 기록에 글이 둘씩 있다. (가, 나) 번호를 돌려준다."""
    a, b = (tracker.create(conn, t, size="S") for t in ("가", "나"))
    paths = {}
    for iid, sid in ((a, SID_A), (b, SID_B)):
        tracker.add_session(conn, iid, f"t-{iid}", claude_sid=sid, bg_id=sid[:8])
        paths[sid] = str(tmp_path / f"{sid}.jsonl")
        _append(paths[sid], [_human("시작"), _say("답")])
    reg = [_Reg(sid, sid[:8], "idle").row for sid in paths]
    monkeypatch.setattr(sb.sessguard, "registry_rows", lambda **k: reg)
    monkeypatch.setattr(sb.transcript, "path_for", lambda sid: paths.get(sid))
    return a, b


def _break_count(monkeypatch, bad):
    """`bad` 에 든 기록 자리를 셀 때 던지게 덧댄다 — 줄 수 세기가 깨진 기록 하나를 만난 것."""
    real = sb._count_of

    def count(path, *facts):
        if path in bad:
            raise ValueError("깨진 기록")
        return real(path, *facts)
    monkeypatch.setattr(sb, "_count_of", count)


def test_one_failing_issue_keeps_its_last_value_and_the_others(monkeypatch, conn, tmp_path):
    """이슈 하나의 셈이 던져도 다른 이슈는 그대로 서고, 그 이슈는 앞 짓기의 값을 싣는다 — 빼면 셸이 「산 세션 없음」으로 읽는다."""
    a, b = _two_live(monkeypatch, conn, tmp_path)
    memo = {}
    first = sb._turns(conn, NOW, memo, {})
    assert sorted(first) == [a, b] and first[a]["n"] == first[b]["n"] == 2 and memo["failed"] == {}
    _append(str(tmp_path / f"{SID_A}.jsonl"), [_say("셋")])                 # 가 는 늘고 나 는 깨진다
    _append(str(tmp_path / f"{SID_B}.jsonl"), [_say("셋")])
    bad = {str(tmp_path / f"{SID_B}.jsonl")}
    _break_count(monkeypatch, bad)
    got = sb._turns(conn, NOW, memo, {})
    assert got[a]["n"] == 3                                                  # 다른 이슈는 새 값
    assert got[b] == first[b] and set(memo["failed"]) == {b} and "깨진 기록" in memo["failed"][b]
    bad.clear()                                                              # 다시 나으면 새 값, 실패 기록은 비운다
    healed = sb._turns(conn, NOW, memo, {})
    assert healed[b]["n"] == 3 and memo["failed"] == {}


def test_failing_issue_without_a_previous_value_is_omitted(monkeypatch, conn, tmp_path):
    a, b = _two_live(monkeypatch, conn, tmp_path)
    _break_count(monkeypatch, {str(tmp_path / f"{SID_B}.jsonl")})
    memo = {}
    got = sb._turns(conn, NOW, memo, {})
    assert list(got) == [a] and set(memo["failed"]) == {b}


def test_failing_issue_is_told_once_and_cleared_when_it_recovers(monkeypatch, conn, tmp_path, capsys):
    """까닭은 이슈마다 한 번만 적고(5초마다 짓는다), 그 이슈가 다시 서면 적은 기억을 지워 다음 실패는 또 적는다."""
    a, b = _two_live(monkeypatch, conn, tmp_path)
    bad = {str(tmp_path / f"{SID_B}.jsonl")}
    _break_count(monkeypatch, bad)
    clock = Clock()
    br = board(clock=clock, connect=tracker.connect)
    for _ in range(2):
        got = br.reply()["turns"]
        clock.t += 5
    assert list(got) == [str(a)]                                             # 통째 null 이 아니다
    err = capsys.readouterr().err
    assert err.count(f"[statusbar] turns.{b}: ValueError: 깨진 기록") == 1 and "[statusbar] turns:" not in err
    healed = set(bad)
    bad.clear()
    assert sorted(br.reply()["turns"]) == [str(a), str(b)] and f"turns.{b}" not in br._told
    bad.update(healed)
    clock.t += 5
    br.reply()
    assert capsys.readouterr().err.count(f"turns.{b}:") == 1                  # 다시 깨지면 다시 적는다


def test_an_issue_whose_db_read_fails_hides_only_itself(monkeypatch, conn, tmp_path):
    """한 이슈를 읽는 사이 DB 가 잠겨 던져도 그 이슈만 접는다 — 먼저 짓는 이슈가 던져도 뒤의 이슈는 선다."""
    a, b = _two_live(monkeypatch, conn, tmp_path)
    real = sb.sessionchat.head_kind

    def locked(c, iid, *args, **kw):
        if iid == a:
            raise sqlite3.OperationalError("database is locked")
        return real(c, iid, *args, **kw)
    monkeypatch.setattr(sb.sessionchat, "head_kind", locked)
    memo = {}
    got = sb._turns(conn, NOW, memo, {})
    assert list(got) == [b] and got[b]["n"] == 2 and memo["failed"] == {a: "OperationalError: database is locked"}


def test_rows_read_at_once_are_the_rows_read_one_by_one(monkeypatch, conn, tmp_path):
    """산 이슈의 행을 한꺼번에 읽은 것(`_Read`)은 이슈마다, 세션마다 묻는 함수의 답과 글자까지 같다 — 회차 여럿, 요청 없음, 여섯 넘는 요청,
    오래 열려 있는 요청, 방금 답한 요청."""
    import permask
    a, b = _two_live(monkeypatch, conn, tmp_path)
    c = tracker.create(conn, "세션 없는 이슈", size="S")
    tracker.add_session(conn, a, "둘째", claude_sid="0" * 8 + SID_A[8:], bg_id="00000000")
    tracker.lease_add(conn, b, "relay", SID_B[:8], "")
    for sid, n in ((SID_A, 8), (SID_B, 2), ("남의 세션", 3)):
        for i in range(n):
            permask.open_request(conn, {"tool_name": "Bash", "tool_input": {"command": f"echo {i}"}, "session_id": sid, "watch": True})
    conn.execute("UPDATE perm_ask SET state='allow', answered_at=? WHERE id%3=2", (NOW.isoformat(timespec="seconds"),))
    for sid in (SID_A, SID_A, SID_B):
        tracker.add_session_ctl(conn, a, sid, "stop")
    conn.commit()
    at, sids = NOW.timestamp(), [SID_A, SID_B, "0" * 8 + SID_A[8:]]
    got = sb._Read(conn, [a, b, c], at)
    got.of(sids)
    assert got.sessions == {i: [{k: r[k] for k in ("id", "issue_id", "claude_sid", "bg_id")} for r in tracker.sessions_for(conn, i)]
                            for i in (a, b, c)} and len(got.sessions[a]) == 2
    assert got.leased == {i for i in (a, b, c) if tracker.leases_open(conn, i)}
    assert got.ctls == {s: tracker.session_ctls(conn, s) for s in sids} and len(got.ctls[SID_A]) == 2
    assert got.perms == {s: sb.sessionchat._perm_rows(conn, [s], at) for s in sids} and len(got.perms[SID_A]) >= 5


def test_finding_the_live_issues_does_not_scan_the_session_table(conn):
    said = []
    conn.set_trace_callback(said.append)
    sb._issue_ids(conn, [{"sid": SID_A, "bg": SID_A[:8]}, {"sid": SID_B, "bg": SID_B[:8]}])
    conn.set_trace_callback(None)
    plan = " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + said[0]))
    assert "idx_sess_sid" in plan and "idx_sess_bg" in plan and "SCAN" not in plan, plan


def test_more_live_issues_do_not_ask_more_sql(monkeypatch, conn, tmp_path):
    """산 이슈가 늘어도 상태를 재는 SQL 의 수는 그대로다(이슈 #20676)."""
    def asked(n):
        said = []
        iids = [tracker.create(conn, f"이슈 {i}", size="S") for i in range(n)]
        reg = []
        for iid in iids:
            sid = f"{iid:08x}-1111-4111-8111-{iid:012x}"
            tracker.add_session(conn, iid, f"t-{iid}", claude_sid=sid, bg_id=sid[:8])
            reg.append(_Reg(sid, sid[:8], "idle").row)
        monkeypatch.setattr(sb.sessguard, "registry_rows", lambda **k: reg)
        conn.set_trace_callback(said.append)
        got = sb._turns(conn, NOW, {}, {})
        conn.set_trace_callback(None)
        assert sorted(got) == iids
        return len(said)
    assert asked(2) == asked(9)


def test_a_malformed_row_does_not_drop_its_issue(monkeypatch, conn, tmp_path):
    """깨진 행(`message` 가 글)은 없는 셈이다 — 그 이슈도 나머지 이슈도 선다."""
    a, b = _two_live(monkeypatch, conn, tmp_path)
    _append(str(tmp_path / f"{SID_B}.jsonl"), [_row("user", message="글"), _say("셋")])
    memo = {}
    got = sb._turns(conn, NOW, memo, {})
    assert (got[a]["n"], got[b]["n"], memo["failed"]) == (2, 3, {})


def _registry(monkeypatch, rows, broken=()):
    """등록부를 갈아 끼운다 — `rows` 는 산 행 목록(바꾸면 다음 짓기에 보인다), `broken` 은 그 조회가 건너뛴 깨진 파일 이름."""
    def read(read_start=None, broken=None):
        if broken is not None:
            broken.extend(bad)
        return list(rows)
    bad = list(broken)
    monkeypatch.setattr(sb.sessguard, "registry_rows", read)


def test_broken_registry_file_is_unknown_not_gone(monkeypatch, conn, tmp_path):
    """등록부 파일이 쓰는 중·사라짐으로 깨져 그 세션 행이 빠졌으면 「끝났다」가 아니라 「모른다」다 — 앞 짓기의 값을 그대로 싣는다
    (`sessionchat._after_claim` 과 같은 갈래, 이슈 #1159). 빼면 셸이 `end` 로 읽고, 다음 짓기가 같은 값을 내면 사유가 안 갈린다."""
    a, b = _two_live(monkeypatch, conn, tmp_path)
    memo = {}
    first = sb._turns(conn, NOW, memo, {})
    rows = [_Reg(SID_A, SID_A[:8], "idle").row]                              # 나 의 등록부 파일이 깨졌다
    _registry(monkeypatch, rows, broken=[f"{SID_B}.json"])
    got = sb._turns(conn, NOW, memo, {})
    assert got[b] == first[b] and got[a] == first[a]
    _append(str(tmp_path / f"{SID_B}.jsonl"), [_say("셋")])                 # 다시 읽히면 새 값
    rows.append(_Reg(SID_B, SID_B[:8], "idle").row)
    _registry(monkeypatch, rows)
    healed = sb._turns(conn, NOW, memo, {})
    assert healed[b]["n"] == 3


def test_ended_session_drops_out_when_nothing_is_broken(monkeypatch, conn, tmp_path):
    """행이 빠졌고 깨진 파일이 없으면 정말 끝난 것 — 그 이슈를 빼 셸이 「세션이 끝났다」로 읽는다."""
    a, b = _two_live(monkeypatch, conn, tmp_path)
    memo = {}
    sb._turns(conn, NOW, memo, {})
    _registry(monkeypatch, [_Reg(SID_A, SID_A[:8], "idle").row])
    got = sb._turns(conn, NOW, memo, {})
    assert list(got) == [a] and b not in memo["last"]


def test_statusbar_does_not_reread_an_unchanged_transcript(monkeypatch, conn, tmp_path):
    """안 바뀐 기록은 열지 않고, 도는 턴에 줄이 붙은 기록은 꼬리를 다시 안 읽는다."""
    a, b = _two_live(monkeypatch, conn, tmp_path)
    mine, opened, tails = {str(tmp_path / f"{s}.jsonl") for s in (SID_A, SID_B)}, [], []
    real_open, real_tail = open, sb.sessfacts._tail
    monkeypatch.setattr("builtins.open", lambda f, *x, **k: (str(f) in mine and opened.append(str(f)), real_open(f, *x, **k))[1])
    monkeypatch.setattr(sb.sessfacts, "_tail", lambda f, size: tails.append(f.name) or real_tail(f, size))
    first = sb._turns(conn, NOW, {}, {})
    assert sorted(opened) == sorted(mine) and len(tails) == 2
    opened.clear()
    assert sb._turns(conn, NOW, {}, {}) == first and opened == []
    grown = str(tmp_path / f"{SID_A}.jsonl")
    with real_open(grown, "a", encoding="utf-8") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in (_use(), _result(), _say("또")))
    got = sb._turns(conn, NOW, {}, {})
    assert opened == [grown] and len(tails) == 2 and got[a]["n"] == first[a]["n"] + 2 and got[b] == first[b]


def test_turns_empty_when_nothing_lives(monkeypatch, conn):
    monkeypatch.setattr(sb.sessguard, "registry_rows", lambda **k: [])
    assert sb._turns(conn, NOW, {}, {}) == {}


def test_reply_turns_follow_the_gather_and_keys_are_text(monkeypatch):
    got = {7: {"sid": "abcd1234", "state": "run", "n": 3}}
    monkeypatch.setattr(sb, "_turns", lambda conn, now, memo, agents=None: got)
    assert board().reply()["turns"] == {"7": {"sid": "abcd1234", "state": "run", "n": 3}}


def test_reply_turns_none_when_gather_fails(monkeypatch, capsys):
    """못 지은 것을 「대화 신호 없음」으로 말하지 않는다 — 셸은 앞 값을 둔다. 까닭은 한 번만 적는다."""
    monkeypatch.setattr(sb, "_turns", lambda conn, now, memo, agents=None: sb.Fail("등록부 못 읽음"))
    clock = Clock()
    b = board(clock=clock)
    assert b.reply()["turns"] is None
    clock.t += 5
    assert b.reply()["turns"] is None
    assert capsys.readouterr().err.count("[statusbar] turns: 등록부 못 읽음") == 1

    def boom(conn, now, memo, agents=None):
        raise RuntimeError("x")
    monkeypatch.setattr(sb, "_turns", boom)
    assert board().reply()["turns"] is None


def test_board_hands_its_agents_handle_to_the_gather(monkeypatch):
    seen = []
    monkeypatch.setattr(sb, "_turns", lambda conn, now, memo, agents=None: seen.append(agents) or {})
    board(agents=lambda: {"x": 1}).reply()
    board().reply()
    assert seen == [{"x": 1}, None]


def test_unknown_pane_is_null_and_only_box_asks_processes():
    box = Box()
    b = board(box)
    assert b.reply("hand")["pane"] is None and b.reply("")["pane"] is None
    assert b.reply("me")["pane"]["key"] == "me" and b.reply("ops")["pane"]["key"] == "ops"
    assert box.asked == 0
    assert b.reply("box")["pane"]["key"] == "box"
    b.reply("box")                       # 앞 답을 다시 내도 물음은 이어진다 — 안 그러면 수집기가 15초 뒤 훑기를 끈다
    assert box.asked == 2


def test_same_answer_within_four_seconds_unless_change_number_moved(monkeypatch):
    clock, seq, n = Clock(), [0], []
    real = sb.ops
    monkeypatch.setattr(sb, "ops", lambda conn, now: n.append(1) or real(conn, now))
    b = board(clock=clock, seq=lambda: seq[0])
    first = b.reply()
    clock.t += 3.9
    assert b.reply()["line"] is first["line"] and b.reply("ops")["at"] == first["at"] and len(n) == 1
    seq[0] += 1
    assert b.reply()["at"] == clock.t and len(n) == 2
    clock.t += 4
    b.reply()
    assert len(n) == 3
    clock.t -= 100                       # 시계가 거꾸로 갔다
    b.reply()
    assert len(n) == 4


def test_late_request_with_an_older_number_uses_the_newer_answer():
    """번호는 요청 들머리에 잡힌다 — 줄을 서는 동안 뒤 요청이 새 번호로 지었으면 그 답을 쓴다. 되지으면 다음 요청이 또 짓는다."""
    nums = iter([("b", 7), ("b", 6), ("b", 7), ("b", 8)])
    b = board(seq=lambda: next(nums))
    got = [b.reply()["line"] for _ in range(4)]
    assert got[1] is got[0] and got[2] is got[0] and got[3] is not got[0]


# ── 한 갈래의 실패 ────────────────────────────────────────────────────────────

def test_one_failing_source_only_darkens_its_cell(monkeypatch, capsys):
    monkeypatch.setattr(merge_queue, "_halts", lambda conn, keys=None: 1 / 0)
    b = board()
    got = b.reply("ops")
    assert "못 읽음" in text(got["line"]["merge"]) and '<i class="sb-mk sb-off"></i>' in got["line"]["merge"]
    assert "sb-calm" not in cls(got["line"]["merge"])
    assert "못 읽음" not in "".join(text(v) for k, v in got["line"].items() if k != "merge")
    assert "머지 큐" in text(got["pane"]["html"]) and "못 읽음" in text(got["pane"]["html"])
    b.reply()
    assert capsys.readouterr().err.count("division by zero") == 1                  # 5초마다 묻는다 — 같은 실패는 한 번만 적는다


def test_drawing_failure_only_darkens_its_cell(monkeypatch):
    monkeypatch.setitem(sb._DRAW, "batch", lambda v, now, fresh: 1 / 0)
    ln = line()
    assert "못 읽음" in text(ln["batch"]) and "쉼" in text(ln["merge"])


def test_box_lives_when_the_database_does_not_open(monkeypatch):
    real_sinks(monkeypatch)

    def dead():
        raise OSError("DB 가 없다")
    got = board(connect=dead).reply("me")
    assert all("못 읽음" in text(got["line"][k]) for k in ("perm", "sink", "merge", "batch", "conn"))
    assert "DB 가 없다" in got["line"]["perm"] and "12%" in got["line"]["cpu"]
    assert "못 읽음" in text(got["pane"]["html"])


def _sink_says(b):
    got = b.reply("me")
    return text(got["line"]["sink"]), text(got["pane"]["html"]).split("알림 발송 ")[1]


def test_unreadable_sink_source_is_not_healthy(monkeypatch, tmp_path):
    """열리지만 읽히지 않는 DB 와 터지는 발송처 판정 — 「정상」이 아니라 「못 읽음」이다."""
    real_sinks(monkeypatch)
    assert _sink_says(board()) == ("", "발송처가 모두 동작한다 알림 설정 열기")         # 읽히면 정상이다
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a database " * 400)

    def junk():
        c = sqlite3.connect(f"file:{bad}?mode=ro", uri=True)
        c.row_factory = sqlite3.Row
        return c
    cell, box = _sink_says(board(connect=junk))
    assert cell == "알림 못 읽음" and box.startswith("못 읽음") and "동작한다" not in box
    monkeypatch.setattr(notify, "working_sinks", lambda *a: 1 / 0)
    cell, box = _sink_says(board())
    assert cell == "알림 못 읽음" and "division by zero" in box
    assert notify.sink_state is _REAL_SINK_STATE and helpers._REAL_SINK_HEALTH(None) is None       # 화면 머리 띠는 지금처럼 접는다


def test_sink_warning_from_the_real_check(monkeypatch):
    real_sinks(monkeypatch, names=("gone",))
    cell, box = _sink_says(board())
    assert cell == "알림 못 보냄" and box.startswith("알림을 보낼 곳이 없다")


def test_reading_does_not_write(monkeypatch):
    monkeypatch.setattr(cache, "_refresh_async", lambda *a, **k: pytest.fail("세션 목록 갱신을 걸었다"))
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("쓰기 연결을 열었다"))
    b = board()
    for p in (None, *sb.BOXES):
        b.reply(p)


# ── 이스케이프 ────────────────────────────────────────────────────────────────

class _Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.keys, self.links = [], [], 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        assert not any(k.startswith("on") for k in a), attrs
        self.tags.append(tag)
        if tag in ("a", "button"):
            self.links += 1
            assert a.get("href") is None or a["href"].startswith("/"), a
            if "data-k" in a:
                self.keys.append(a["data-k"])


def test_outside_text_stays_text(monkeypatch, conn):
    """프로세스 이름·명령·멈춤 까닭·계정 이름·점검 글·팀 글은 남이 정하는 글이다."""
    _perm(conn, EVIL)
    monkeypatch.setattr(merge_queue, "_halts", lambda c, keys=None: {"edge": f"{iso()} · {EVIL}"})
    monkeypatch.setattr(notify, "sink_state", lambda c, now=None: {"why": "send_failed", "count": 2, "first": EVIL})
    _slot(monkeypatch, [_acc(EVIL, me=True, p5=96, p7=1)])
    helpers.fake_infra(monkeypatch, _snap([("x" + EVIL, "urgent", EVIL)]))
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "token", "since": EVIL, "server": EVIL}))
    monkeypatch.setattr(settings_page, "relay_state", lambda: ({"state": "down", "since": 0, "reason": EVIL}, True, "", "x"))
    box = Box(procs={"state": "ready", "by_cpu": [{"name": EVIL, "n": 3, "cpu": 50.0, "rss": GB}]},
              net=[{"dev": d, "rx": 1.0, "tx": 1.0, "rx_hist": [1.0], "tx_hist": [1.0]} for d in (EVIL, "eno1")])
    b = board(box, menu=menu(mc.Tally(1, [_dec(1, 5, EVIL, ask=EVIL)]), mc.Tally(1, [_turn(5, EVIL, EVIL)])))
    parts = list(b.reply()["line"].values()) + [b.reply(p)["pane"]["html"] for p in sb.BOXES]
    seen = _Tags()
    for h in parts:
        assert "<img" not in h
        seen.feed(h)
    seen.close()
    assert "img" not in seen.tags
    me = b.reply("me")["pane"]["html"]
    assert me.split("내 차례")[0].count("&lt;img") == 2 and me.split("내 차례")[1].split("권한 요청")[0].count("&lt;img") == 2
    assert "&lt;img" in b.reply("box")["pane"]["html"] and "&lt;img" in b.reply("ops")["pane"]["html"]


def test_every_focusable_in_a_pane_has_its_own_key(monkeypatch, conn):
    _perm(conn, "ls")
    _perm(conn, "pwd")
    monkeypatch.setattr(notify, "sink_state", lambda c, now=None: {"why": "no_sink", "count": 0, "first": ""})
    _slot(monkeypatch, [_acc("a1", me=True)])
    helpers.fake_infra(monkeypatch, _snap([]))
    _relay(monkeypatch, "up")
    b = board(menu=menu(mc.Tally(9, [_dec(1, 5), _dec(2, 5), dict(_dec(1, 5), key="card-1")]), mc.Tally(9, [_turn(1), _turn(5)])))
    for p in sb.BOXES:
        t = _Tags()
        t.feed(b.reply(p)["pane"]["html"])
        assert t.links and len(t.keys) == t.links == len(set(t.keys)), (p, t.keys)
        assert all(k.startswith(p + ".") for k in t.keys)


# ── 10분 바탕 ─────────────────────────────────────────────────────────────────

def test_fresh_remembers_when_a_warning_first_showed():
    clock = Clock()
    f = sb.Fresh(clock)
    assert f("a", {"w": None}) is False                 # 기동 뒤 처음 봤을 때 이미 켜져 있었다
    assert f("b", {}) is False
    clock.t += 5
    assert f("b", {"w": None}) is True
    clock.t += sb.FRESH_S - 1
    assert f("b", {"w": None}) is True and f("a", {"w": None}) is False
    clock.t += 1
    assert f("b", {"w": None}) is False
    assert f("b", {}) is False and f("b", {"w": None}) is True        # 꺼졌다 다시 켜지면 새 경고다


def test_fresh_uses_the_known_time_and_the_newest_warning():
    f = sb.Fresh(Clock())
    old, new = TS - sb.FRESH_S, TS - sb.FRESH_S + 1
    assert f("a", {"w": old}) is False and f("a", {"w": new}) is True
    assert f("a", {"w": old, "v": new}) is True and f("a", {"w": old}) is False
    assert f("a", {"w": None}) is False                     # 앞에서 안 시각을 잇는다
    assert f("a", {"w": None, "x": None}) is True


def test_future_time_is_not_fresh():
    f = sb.Fresh(Clock())
    assert f("a", {"w": TS + 1}) is False and f("a", {"w": TS}) is True


def test_fresh_holds_what_it_cannot_tell():
    clock = Clock()
    f = sb.Fresh(clock)
    assert f("a", {}, hold=("w",)) is False and f("a", {"w": None}) is False          # 기동 직후의 「잇는 중」은 꺼짐이 아니다
    assert f("a", {}) is False and f("a", {}, hold=("w",)) is False
    assert f("a", {"w": None}) is True                                               # 꺼진 것을 본 뒤다
    clock.t += sb.FRESH_S
    assert f("a", {}, hold=("w",)) is False and f("a", {"w": None}) is False


def _steps_of(b, clock, key, steps):
    """`steps` = [(지난 초, 바꾸는 함수)] 마다 그 칸에 10분 바탕이 있나."""
    out = []
    for sec, change in steps:
        clock.t += sec
        change()
        h = b.reply()["line"][key]
        out.append("sb-fresh" in cls(h) if h else None)
    return out


def test_long_offsite_outage_gets_old_although_the_client_keeps_retrying(monkeypatch):
    """다시 잇기마다 중계 스레드의 `since` 가 새로 찍힌다 — 그 시각으로 재면 하루 끊긴 길이 늘 새 경고다."""
    clock = Clock()
    b = board(clock=clock)
    go = lambda state, on=True: lambda: _relay(monkeypatch, state, on, since=clock.t)       # noqa: E731
    up, down, again = go("up"), go("down"), go("connecting")
    assert _steps_of(b, clock, "conn", [(0, up), (5, again), (5, down), (290, again), (5, down), (290, again), (5, down)]) == [
        False, False, True, False, True, False, True]
    assert _steps_of(b, clock, "conn", [(5, again), (5, down), (290, again), (5, down), (3600, down)]) == [False] * 5
    assert _steps_of(b, clock, "conn", [(5, up), (5, down)]) == [False, True]                  # 정말 이어졌다 끊기면 새 경고다
    assert _steps_of(b, clock, "conn", [(700, down), (5, go("up", False)), (5, down)]) == [False, None, True]      # 껐다 켠 것도


def test_offsite_outage_across_a_console_restart_is_old(monkeypatch):
    clock = Clock()
    b = board(clock=clock)
    seq = [(5, lambda s=s: _relay(monkeypatch, s, since=clock.t)) for s in ("off", "connecting", "down", "connecting", "down")]
    assert _steps_of(b, clock, "conn", seq) == [False] * 5


def test_second_failing_check_is_fresh_in_an_already_warning_cell(monkeypatch):
    clock = Clock()
    b = board(clock=clock)

    def bad(*names):
        def change():
            s = _snap([(n, "high", "x") for n in names])
            s["ts"] = clock.t
            helpers.fake_infra(monkeypatch, s)
        return change
    assert _steps_of(b, clock, "infra", [(0, bad()), (5, bad("a")), (3600, bad("a")), (5, bad("a", "b")), (595, bad("a", "b")), (5, bad("a", "b"))]) == [
        False, True, False, True, True, False]
    assert _steps_of(b, clock, "infra", [(5, bad("b")), (5, bad("a", "b")), (5, bad("b")), (5, bad())]) == [False, True, False, False]


def test_new_offsite_outage_is_fresh_next_to_an_old_team_warning(monkeypatch, conn):
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "blocked", "since": iso(hours=2), "server": "9.9"}))
    clock = Clock()
    b = board(clock=clock)
    assert _steps_of(b, clock, "conn", [(0, lambda: _relay(monkeypatch, "up")), (5, lambda: _relay(monkeypatch, "down")),
                                        (600, lambda: None)]) == [False, True, False]


class Team:
    """합류한 콘솔 — 진짜 `teamsync.status` 가 읽는 설정과 보낼 칸을 가짜 시계에 맞춰 바꾼다. 끊김은 `down` 뒤 60초까지고 그다음 다시 부르기
    전까지 상태가 「맞음」이다."""

    def __init__(self, conn, **back):
        import team_fixture
        import teamsync
        self.conn, self.ts, self.clock = team_fixture.joined(conn), teamsync, Clock()
        self.b = board(clock=self.clock)
        for key, sec in back.items():
            self.set(f"team.{key}", self.at(-sec))

    def at(self, sec=0):
        return iso(dt.datetime.fromtimestamp(self.clock.t + sec))

    def set(self, key, value):
        tracker.setting_set(self.conn, key, value)

    def down(self):
        self.ts.mark_down(self.conn, retry_after=60, now=self.at())

    def up(self):
        self.ts.mark_up(self.conn)
        self.set("team.last_pull", self.at())

    def push(self):
        self.ts.mark_up(self.conn)
        self.set("team.last_push", self.at())

    def hold_row(self):
        self.conn.execute("INSERT INTO sync_outbox(at, entity, row_id, issue_id, state) VALUES(?, 'issue', 1, 1, 'held')", (self.at(),))
        self.conn.commit()

    def rest(self):
        """아무 일 없음 — 시간만 간다."""

    def see(self, *steps):
        """[(지난 초, 한 일)] 마다 (칸의 글, 10분 바탕이 있나)."""
        out = []
        for sec, do in steps:
            self.clock.t += sec
            do()
            h = self.b.reply()["line"]["conn"]
            out.append((text(h).removeprefix("연결").strip(), "sb-fresh" in cls(h)))
        return out


def test_long_team_outage_is_fresh_from_minute_ten_to_twenty(conn):
    """경고가 켜진 때는 마지막 맞춤 + 10분이다 — 다시 부르기 전마다 잠깐 「맞음」이 되어도 새 경고가 되지 않는다."""
    t = Team(conn, last_pull=0)
    assert t.see((60, t.down), (500, t.down)) == [("끊김", False)] * 2             # 10분 안의 끊김은 경고가 아니다
    assert t.see((50, t.down), (500, t.down)) == [("끊김", True)] * 2              # 10분 10초, 18분 30초
    assert t.see((100, t.down), (61, t.rest), (5, t.down), (3600, t.down)) == [("끊김", False), ("", False), ("끊김", False), ("끊김", False)]
    assert t.see((5, t.up), (5, t.rest)) == [("", False)] * 2
    assert t.see((300, t.down), (310, t.down)) == [("끊김", False), ("끊김", True)]       # 이어졌다 다시 끊긴 것은 새 경고다


def test_old_stuck_pull_is_not_fresh_after_a_recent_push(conn):
    t = Team(conn, last_pull=5 * 3600, last_push=0)
    t.set("team.pull_fail", "받기 실패")
    assert t.see((0, t.rest), (60, t.down), (11 * 60 - 5, t.down), (8 * 60, t.down)) == [
        ("멈춤", False), ("멈춤", False), ("끊김", True), ("끊김", True)]                # 밀어 넣은 뒤 11분부터는 끊김 자체가 새 경고다
    assert t.see((5, t.push), (60, t.down), (500, t.down)) == [("멈춤", False)] * 3


def test_short_outage_next_to_an_old_held_row_is_not_fresh(conn):
    t = Team(conn, last_pull=0)
    assert t.see((0, t.rest), (5, t.hold_row)) == [("", False), ("막힌 줄", True)]
    assert t.see((7200, t.up), (60, t.down), (30, t.down)) == [("막힌 줄", False)] * 3            # 10분 안의 끊김은 경고가 아니다
    assert "sb-stop" not in cls(t.b.reply()["line"]["conn"])


def test_never_synced_outage_gets_old_between_retries(conn):
    """한 번도 못 맞춘 콘솔은 끊긴 때를 잴 데가 없어 처음 본 때로 잰다 — 다시 부르기 전의 「맞음」이 그 기억을 지우지 않는다."""
    t = Team(conn)
    assert t.see((0, t.rest), (5, t.down)) == [("", False), ("끊김", False)]          # 처음 봤을 때 끊겨 있었는지 모른다 — 오래된 것이다
    t.set("team.last_pull", t.at())
    assert t.see((5, t.up)) == [("", False)]
    t.set("team.last_pull", "")
    assert t.see((5, t.down), (61, t.rest), (5, t.down), (500, t.down)) == [("끊김", True), ("", False), ("끊김", True), ("끊김", True)]
    assert t.see((61, t.rest), (5, t.down), (61, t.rest), (5, t.down)) == [("", False), ("끊김", False)] * 2


def test_never_synced_outage_is_remembered_under_a_version_warning(monkeypatch, conn):
    """판 경고가 더 나빠 앞에 서도 맞추기 쪽의 기억은 남는다."""
    monkeypatch.setattr(teamapi, "url", lambda: "http://127.0.0.1:1")
    t = Team(conn)
    t.set(teamver.KEY, json.dumps({"state": "behind", "since": t.at(-7200), "server": "99.9"}))
    assert [f for _w, f in t.see((0, t.rest), (5, t.down), (61, t.rest), (5, t.down))] == [False] * 4


@pytest.mark.parametrize("back, want", [(9, True), (11, False)])
def test_timed_warnings_are_fresh_for_ten_minutes(monkeypatch, conn, back, want):
    monkeypatch.setattr(merge_queue, "_halts", lambda c, keys=None: {"edge": f"{iso(minutes=back)} · 큐 1 {merge_worker.GATE_HALT} — x"})
    _batch(conn, False, iso(minutes=back))
    _list(age=120 + back * 60)                      # 낡음은 120초를 넘긴 때 켜진다
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "blocked", "since": iso(minutes=back), "server": "9.9"}))
    ln = line()
    assert {k: "sb-fresh" in cls(ln[k]) for k in ("merge", "batch", "sess", "conn")} == dict.fromkeys(
        ("merge", "batch", "sess", "conn"), want)


def test_sink_warning_that_was_on_at_start_is_old(monkeypatch):
    bad, clock = {"why": "no_sink", "count": 0, "first": "x"}, Clock()
    state = [bad]
    monkeypatch.setattr(notify, "sink_state", lambda c, now=None: state[0])
    b = board(clock=clock)
    h = b.reply()["line"]["sink"]
    assert cls(h) == ["sb-c", "sb-stop"] and "못 보냄" in text(h)
    for state[0], want in ((None, None), (bad, True)):
        clock.t += 5
        h = b.reply()["line"]["sink"]
        assert (("sb-fresh" in cls(h)) if h else None) is want


# ── 내 몫 ─────────────────────────────────────────────────────────────────────

def _perm(conn, cmd, back=3, sid=""):
    at = NOW - dt.timedelta(minutes=back)
    rid, key, _exp, _n = permask.open_request(conn, {"tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": sid,
                                                     "watch": True}, now=at)
    conn.execute("UPDATE perm_ask SET seen_at=? WHERE id=?", (iso(), rid))
    conn.commit()
    return rid, key


def test_permission_cell_and_box(conn):
    for i in range(7):
        rid, _key = _perm(conn, f"echo 명령{i}", back=20 - i)
    b = board()
    got = b.reply("me")
    h = got["line"]["perm"]
    assert cls(h) == ["sb-c", "sb-hand", "sb-keep"] and '<b class="sb-big">7</b>' in h and 'href="/decisions"' in h
    p = got["pane"]["html"]
    assert "echo 명령0" in p and "echo 명령4" in p and "echo 명령5" not in p and "외 2건" in text(p)
    assert "20분째" in text(p)


def test_permission_requests_are_not_in_the_decision_cell(conn):
    """메뉴의 결정 수는 권한 요청까지 세지만 이 줄에서는 옆 칸이 센다(이슈 #20151)."""
    got = {mc.DECISIONS: mc.Tally(3, [], 2), mc.ISSUES: mc.Tally(0)}
    assert sb._tally(got, mc.DECISIONS) == mc.Tally(1, [])


def test_permission_row_opens_the_approval_screen(conn, monkeypatch):
    rid, key = _perm(conn, "ls")
    monkeypatch.setattr(permask, "perm_path", lambda c, r: f"/perm/{key}" if r == rid else "")
    assert f'href="/perm/{key}"' in pane("me")
    monkeypatch.setattr(permask, "perm_path", lambda c, r: "")
    assert 'href="/sessions"' in pane("me")             # 승인 화면 주소를 모르면 그 세션을 보는 자리


def _dec(did, iid, title="이슈 제목", ask="어느 쪽으로 갈까", back=24):
    return {"key": str(did), "iid": iid, "title": title, "ask": ask, "since": iso(minutes=back), "href": f"/issues/{iid}/talk#dec-{did}"}


def _turn(iid, title="이슈 제목", word="구현 · 물음 3분째"):
    return {"key": f"issue-{iid}", "iid": iid, "title": title, "word": word, "href": f"/issues/{iid}"}


def _boxes(html):
    """판의 상자들 — {머리 글: 상자 html}, 왼쪽부터."""
    return {text(re.search(r'<a class="sb-bxh".*?</a>', x).group(0)): x for x in re.findall(r"<section.*?</section>", html)}


def test_decision_cell_and_box():
    rows = [dict(_dec(9, 3, "셋째 이슈", "카드 물음"), key="card-9", since=None, href="/issues/3/talk"), _dec(4, 1, "주간 보고", "언제 보낼까"),
            dict(_dec(5, 1, "주간 보고", "누구에게"), since="")]
    got = board(menu=menu(mc.Tally(3, rows))).reply("me")
    h = got["line"]["dec"]
    assert cls(h) == ["sb-c", "sb-hand", "sb-keep"] and '<b class="sb-big">3</b>' in h and 'href="/decisions"' in h
    assert "#1 주간 보고: 「언제 보낼까」 24분째" in h and "외" not in h
    boxes = _boxes(got["pane"]["html"])
    assert list(boxes) == ["결정 대기 3", "내 차례 0", "권한 요청 0", "알림 발송"]
    box = boxes["결정 대기 3"]
    assert text(box) == "결정 대기 3 #3 셋째 이슈 「카드 물음」 질문 카드 #1 주간 보고 「언제 보낼까」 24분째 #1 주간 보고 「누구에게」"
    assert 'data-k="me.dec.4" href="/issues/1/talk#dec-4"' in box and 'data-k="me.dec.card-9" href="/issues/3/talk"' in box


def test_turn_cell_and_box():
    free = {"key": "bg-aaaaaaaa", "iid": None, "title": "이슈 없는 물음", "word": "단계 모름 · 물음", "href": "/sessions?s=aaaaaaaa"}
    got = board(menu=menu(turn=mc.Tally(6, [_turn(12, "사진 옮기기"), free]))).reply("me")
    h = got["line"]["turn"]
    assert cls(h) == ["sb-c", "sb-hand", "sb-keep"] and '<b class="sb-big">6</b>' in h and 'href="/issues"' in h
    assert "내 차례 6건 — #12 사진 옮기기 · 이슈 없는 물음 외 4건" in h
    box = _boxes(got["pane"]["html"])["내 차례 6"]
    assert text(box) == "내 차례 6 #12 사진 옮기기 구현 · 물음 3분째 이슈 없는 물음 단계 모름 · 물음 외 4건 모두 보기"
    assert 'data-k="me.turn.issue-12" href="/issues/12"' in box


@pytest.mark.parametrize("handle, word, why", [
    (None, "세는 중", "아직"), (menu(..., ...), "세는 중", "아직"), (menu(None, None), "못 읽음", "60초 넘게"),
    (lambda: 1 / 0, "못 읽음", "division by zero")])
def test_uncounted_is_never_zero(handle, word, why):
    """못 셈과 아직 안 셈 — 거짓 0 이 없고, 같은 판의 권한 요청은 산다. 손잡이를 안 준 도구도 「세는 중」이다."""
    got = board(menu=handle).reply("me")
    boxes = _boxes(got["pane"]["html"])
    for key, name in (("dec", "결정 대기"), ("turn", "내 차례")):
        h = got["line"][key]
        assert text(h).endswith(word) and why in h and "sb-big" not in h and '<i class="sb-mk sb-off"></i>' in h
        assert text(boxes[name]).startswith(f"{name} {word} — ") and why in boxes[name]
    assert cls(got["line"]["perm"]) == ["sb-c", "sb-hand", "sb-keep", "sb-zero"] and "권한 요청 0" in boxes


def test_numbers_are_the_menu_numbers_and_follow_an_answer(conn, monkeypatch):
    """진짜 `Counter` — 줄의 수가 `/menu-counts` 와 같고, 답한 직후 변경 번호가 오르면 새 수다. 이슈 셈과 「묻는 창」은 건드리지 않는다."""
    a, b = helpers.new_issue(conn, "첫 <이슈>"), helpers.new_issue(conn, "둘째")
    for iid in (a, b):
        ln = f"{tracker.DECISION_PREFIX} 갈까 — 1) 예 2) 아니오"
        issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, ln), ln)
    conn.commit()
    monkeypatch.setattr(console, "_PREBUILD", None)
    asks = [{"iid": i, "bg": f"{i:08d}", "group": "wait", "kind": "ask", "title": "t", "wait_min": 3} for i in (a, b)]      # 물음이 함께 있어 두 칸에 선다
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([dict(x) for x in asks], [], 0), ""))
    c, seq = console.menu_counter(), [0]
    bd = board(menu=c.view, seq=lambda: seq[0])
    got = bd.reply()["line"]
    assert "sb-big\">2<" in got["dec"] and "세는 중" in text(got["turn"])
    c.tick()
    monkeypatch.setattr(mc, "issue_count", lambda *a: pytest.fail("표시줄이 이슈를 셌다"))
    tracker.defer_decision(conn, tracker.decisions(conn, a, state="open")[0]["id"], True)
    seq[0] += 1
    got = bd.reply("me")
    n = c.reply()["n"]
    assert (n[mc.DECISIONS], n[mc.ISSUES]) == (1, 2) and c._asked_at is None
    boxes = _boxes(got["pane"]["html"])
    assert "결정 대기 1" in boxes and "내 차례 2" in boxes
    assert "첫 " not in boxes["결정 대기 1"] and "첫 &lt;이슈&gt;" in boxes["내 차례 2"]


# ── 조수(이슈 #20111 판 3, 시안 결정 57) ─────────────────────────────────────────

def _sec_board(monkeypatch, **over):
    v = {"at": TS, "name": "조수", "sec": {"id": 7, "word": "쉬는 중", "since": None, "tail": "", "url": "/secretary/7"},
         "temps": [], "see": 0, "full": False, "busy": False, **over}
    monkeypatch.setattr(sb, "_sec", lambda conn, now: v)
    return line()["sec"]


def test_secretary_cell_three_shapes(monkeypatch):
    """쉬면 이름만, 작업 중이면 초록 점과 낱말, 볼 것이 있으면 채운 칸과 수(볼 것이 작업 중을 이긴다). 임시 조수가 있으면 위로
    펴지는 화살표. 링크는 `/secretary` 이고 `data-sec` 를 단다."""
    rest = _sec_board(monkeypatch)
    assert cls(rest) == ["sb-c"] and text(rest) == "조수" and 'data-sec role="button" href="/secretary"' in rest
    assert 'aria-label="조수"' in rest and "expand_less" not in rest and "mk ok" not in rest
    busy = _sec_board(monkeypatch, busy=True)
    assert '<i class="mk ok" aria-hidden="true"></i>' in busy and text(busy) == "조수 작업 중"
    assert 'class="sb-sub sb-sw">작업 중<' in busy and 'aria-label="조수 — 작업 중"' in busy
    see = _sec_board(monkeypatch, busy=True, see=2, temps=[{"id": 9}])
    assert cls(see) == ["sb-c", "sb-hand", "sb-keep"] and '<b class="sb-big">2</b>' in see and "mk ok" not in see
    assert '<span class="msr" aria-hidden="true">expand_less</span>' in see
    assert 'aria-label="조수 — 볼 것 2 · 대화 고르기"' in see


def test_secretary_cell_from_the_real_board(conn):
    """조수 이슈가 없는 콘솔 — 칸은 이름만으로 선다."""
    assert text(line()["sec"]) == "조수"


def test_secretary_cell_word_drops_first_when_narrow():
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "statusbar.css"),
              encoding="utf-8") as f:
        css = f.read()
    assert 'footer.sb.t1 [data-c="sec"] .sb-sw{display:none}' in css
    assert not re.search(r'\[data-c="sec"\][^{]*\.sb-lb\{display:none', css)       # 이름은 끝까지 남는다


def test_quiet_mine_pane():
    t = text(pane("me"))
    assert "결정 대기 0 답할 결정이 없다 결정 열기 내 차례 0 내 차례인 이슈가 없다 이슈 열기" in t
    assert "권한 요청 0 기다리는 권한 요청이 없다" in t and "발송처가 모두 동작한다" in t


# ── 머지 ──────────────────────────────────────────────────────────────────────

def _req(conn, state, repo="edge"):
    iid = tracker.create(conn, "머지할 이슈", size="S")
    rid = tracker.merge_req_create(conn, iid, f"b{iid}", "초록", repo=repo)
    conn.execute("UPDATE merge_request SET state=?, created=?, updated=? WHERE id=?", (state, iso(minutes=9), iso(minutes=2), rid))
    conn.commit()
    return rid


def test_merge_halt_wins_and_pane_lists_every_lane(conn):
    _req(conn, "approved")
    _req(conn, "waiting")
    tracker.setting_set(conn, merge_worker.halt_key("edge"), f"{iso(hours=1)} · 큐 7 #3 b {merge_worker.GATE_HALT} — 빨강 둘")
    got = board().reply("ops")
    h = got["line"]["merge"]
    assert cls(h) == ["sb-c", "sb-stop"] and text(h) == "머지 · EdgeSquare 줄 정지" and "빨강 둘" in h      # 판단 79(이슈 #20179 판 4)
    t = text(got["pane"]["html"])
    assert re.search(r"EdgeSquare 멈춤 게이트 실패 \S* ?\d\d:\d\d 대기 2", t), t
    for k in config.MERGE_REPOS:
        assert merge_queue._repo_label(k) in t


def test_merge_running_shows_step_and_reads_bands_only_then(conn, monkeypatch):
    calls, real = [], merge_progress.live_bands
    monkeypatch.setattr(merge_progress, "live_bands", lambda *a, **k: calls.append(1) or real(*a, **k))
    rid = _req(conn, "approved")
    clock = Clock()
    b = board(clock=clock)
    assert "대기 1" in text(b.reply()["line"]["merge"]) and calls == []
    conn.execute("UPDATE merge_request SET state='running' WHERE id=?", (rid,))
    conn.commit()
    tracker.merge_progress_reset(conn, rid, iso(minutes=2))
    clock.t += 5
    h = b.reply()["line"]["merge"]
    assert re.search(r"머지 \d+/\d+", text(h)) and '<i class="sb-mk sb-run"></i>' in h and "sb-calm" not in cls(h)
    clock.t += 5
    b.reply()
    assert len(calls) == 1                              # 단계 기록이 그대로면 다시 세지 않는다
    tracker.merge_stage_put(conn, rid, "pytest", seq=1, lane=0, started_at=iso(minutes=1), result="run")
    clock.t += 5
    assert "pytest" in b.reply("ops")["pane"]["html"] and len(calls) == 2


def test_merge_on_an_unreachable_home_says_unknown_not_running(conn, monkeypatch):
    """집이 안 닿으면 돌던 머지가 아직 도는지 모른다 — 「도는 중」도 「쉼」도 아니다(이슈 #20676)."""
    import pcmark
    _req(conn, "running")
    monkeypatch.setattr(pcmark, "lost_home", lambda repo: "w1 이 25초째 닿지 않는다 · 마지막 값")
    got = board().reply("ops")
    h, pane = got["line"]["merge"], got["pane"]["html"]
    assert text(h) == "머지 모름" and "sb-run" not in h and "sb-calm" not in cls(h) and "w1 이 25초째" in h
    assert "도는 중" not in h + pane and re.search(r"EdgeSquare 모름", text(pane))


def _halt(conn, *keys):
    for k in keys:
        tracker.setting_set(conn, merge_worker.halt_key(k), f"{iso(hours=1)} · 큐 7 #3 b {merge_worker.GATE_HALT} — 빨강")
    conn.commit()


def test_merge_fresh_memory_is_not_reset_by_another_scope():
    """시각을 못 읽은 줄 정지는 처음 본 때로 잰다 — 다른 범위(그 줄이 빠진 칸)를 그려도 그 기억을 지우지 않는다. 안 그러면 범위가 다른 두
    기기가 번갈아 물을 때마다 「막 켜짐」으로 되살아난다(작업 3 리뷰 Minor 2)."""
    clock, fail = Clock(), sb.Fail("x")
    fresh = sb.Fresh(clock)
    lane = {"key": "edge", "repo": "EdgeSquare", "halt": None, "run": None, "wait": 0}
    other = {"key": "claude", "repo": "claude-home", "halt": None, "run": None, "wait": 0}

    def drew(scope, halt):
        vals = {"dec": fail, "turn": fail, "perm": fail, "merge": [{**lane, "halt": halt}, other]}
        return "sb-fresh" in cls(sb._c_merge(sb._narrow(vals, scope)["merge"], None, fresh))
    halt = {"why": "gate", "at": "", "text": "빨강"}
    assert drew("edge", None) is False              # 칸을 한 번 본다 — 그 뒤에 켜진 것만 새것이다
    assert drew("edge", halt) is True
    clock.t += sb.FRESH_S + 1
    assert drew("claude", halt) is False            # 그 줄이 없는 범위
    assert drew("edge", halt) is False              # 처음 본 때를 기억한다
    assert drew(None, halt) is False


def test_merge_halt_mark_stands_wherever_the_icon_is_gone():
    """머지 칸은 관제소 묶음(ops)이라 아이콘이 t3 부터 빠진다(statusbar.css `footer.sb.t3 [data-g="ops"] .sb-c>.msr`) —
    줄 정지 ■ 도 t3 부터 서야 t3~t4 에 표지 없는 정지 칸이 없다(이슈 #20179 판 4, 작업 3 리뷰 Minor 1)."""
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "statusbar.css"),
              encoding="utf-8") as f:
        css = f.read()
    assert 'footer.sb.t3 [data-g="ops"] .sb-c>.msr{display:none}' in css
    assert 'footer.sb:not(.t3) [data-c="merge"].sb-stop>.sb-mk{display:none}' in css


def test_merge_cell_names_the_halted_lane_in_all_and_says_halt_in_a_scope(conn):
    """판단 79 — 「전체」에서 한 줄이 서면 「머지 · <줄> 줄 정지」, 둘 이상이면 「머지 · n줄 정지」, 저장소를 고른 동안은 「머지 정지」(첫 칸이
    범위를 말한다). 아이콘도 `report_problem` 이다. 고른 범위 밖 줄의 정지는 이 칸에 안 선다 — 첫 칸이 말한다."""
    _req(conn, "waiting", repo="claude")
    _halt(conn, "edge")
    b = board()
    h = b.reply()["line"]["merge"]
    assert cls(h) == ["sb-c", "sb-stop"] and text(h) == "머지 · EdgeSquare 줄 정지" and ">report_problem<" in h and "account_tree" not in h
    h = b.reply(scope="edge")["line"]["merge"]
    assert cls(h) == ["sb-c", "sb-stop"] and text(h) == "머지 정지" and ">report_problem<" in h
    h = b.reply(scope="claude")["line"]["merge"]
    assert "sb-stop" not in cls(h) and text(h) == "머지 대기 1" and "EdgeSquare" not in h and ">account_tree<" in h
    t = text(b.reply("ops", scope="claude")["pane"]["html"])
    assert "claude-home" in t and "EdgeSquare" not in t
    _halt(conn, "claude")
    assert text(board().reply()["line"]["merge"]) == "머지 · 2줄 정지"


def test_hand_cells_and_boxes_follow_the_scope():
    """결정·내 차례 칸은 `by`·행의 `repo` 로, 권한 칸은 행의 `scope` 로 거른다. 결정 칸은 범위 몫에서 그 범위의 권한 요청(`pby`)을 뺀다.
    그린 줄은 (접두, 범위)마다 따로 든다 — 같은 값을 다시 읽지 않는다."""
    turns = [dict(_turn(i, f"aa {i}"), repo="aa") for i in range(1, 7)] + [dict(_turn(9, "bb 9"), repo="bb")]
    decs = [dict(_dec(1, 1, "aa 결정"), repo="aa"), dict(_dec(2, 9, "bb 결정"), repo="bb")]
    turn = mc.Tally(8, turns[:5] + turns[6:], by={"aa": 7, "bb": 1})
    dec = mc.Tally(5, decs, perms=3, by={"aa": 2, "bb": 3}, pby={"aa": 1, "bb": 2})
    b = board(menu=menu(dec, turn))
    whole = b.reply("me")
    assert '<b class="sb-big">8</b>' in whole["line"]["turn"] and '<b class="sb-big">2</b>' in whole["line"]["dec"]
    assert "외 3건" in whole["line"]["turn"] and "#9 bb 9" not in whole["line"]["turn"]          # 「전체」는 앞 다섯
    got = b.reply("me", scope="bb")
    assert '<b class="sb-big">1</b>' in got["line"]["turn"] and "#9 bb 9" in got["line"]["turn"] and "aa 1" not in got["line"]["turn"]
    assert '<b class="sb-big">1</b>' in got["line"]["dec"] and "bb 결정" in got["line"]["dec"] and "aa 결정" not in got["line"]["dec"]
    boxes = _boxes(got["pane"]["html"])
    assert "내 차례 1" in boxes and "결정 대기 1" in boxes and "aa 1" not in boxes["내 차례 1"]
    got = b.reply("me", scope="aa")
    assert '<b class="sb-big">7</b>' in got["line"]["turn"] and "외 2건" in got["line"]["turn"]
    assert cls(b.reply(scope="cc")["line"]["turn"]) == ["sb-c", "sb-hand", "sb-keep", "sb-zero"]
    b._build = lambda seq: pytest.fail("다시 읽었다")
    assert b.reply(scope="bb")["line"] == b.reply(scope="bb")["line"] != b.reply()["line"]


def test_permission_cell_follows_the_scope(conn, monkeypatch):
    rows = [{"id": i, "iid": None, "scope": "aa" if i < 7 else "bb", "who": "w", "line": f"명령 {i}", "created": iso(minutes=3),
             "path": "/sessions"} for i in range(1, 9)]
    monkeypatch.setattr(permask, "waiting", lambda conn, now=None: [dict(r) for r in rows])
    b = board()
    assert '<b class="sb-big">8</b>' in b.reply()["line"]["perm"]
    got = b.reply("me", scope="bb")
    assert '<b class="sb-big">2</b>' in got["line"]["perm"] and "명령 7" in got["line"]["perm"] and "명령 1" not in got["line"]["perm"]
    got = b.reply("me", scope="aa")
    p = _boxes(got["pane"]["html"])["권한 요청 6"]
    assert "명령 5" in p and "명령 6" not in p and "외 1건" in text(p)
    assert "sb-zero" in cls(b.reply(scope="cc")["line"]["perm"])


def test_scope_cell_is_first_and_says_what_follows(conn):
    """판단 61·78 — 맨 앞 칸이 보는 저장소다. 「전체」는 이름만, 저장소를 고르면 「다른 n」(이슈·결정 두 칸의 범위 밖 몫, 판단 64)과 다른 줄의
    문제·정지가 빨간 글로 붙는다. 툴팁이 「결정·내 차례·권한·머지 칸이 따라간다」를 말한다."""
    assert list(sb.CELLS)[0] == "scope"
    turn = mc.Tally(5, [], by={"edge": 2, "claude": 3}, bad=2, bad_by={"claude": 1, "edge": 1})
    dec = mc.Tally(4, [], perms=1, by={"edge": 1, "claude": 3}, pby={"claude": 1})
    _halt(conn, "claude")
    b = board(menu=menu(dec, turn))
    h = b.reply()["line"]["scope"]
    assert text(h) == "전체" and "sb-stop" not in cls(h) and ">source<" in h
    assert "결정·내 차례·권한·머지 칸이 따라간다" in h and 'aria-label="보는 저장소 전체' in h
    h = b.reply(scope="edge")["line"]["scope"]
    assert text(h) == "EdgeSquare · 다른 6 · claude-home 문제 1 · claude-home 줄 정지"
    assert h.count('class="sb-n sb-dg"') == 2 and "결정·내 차례·권한·머지 칸이 따라간다" in h
    h = b.reply(scope="claude")["line"]["scope"]
    assert text(h) == "claude-home · 다른 3 · EdgeSquare 문제 1"                     # 고른 줄의 정지는 머지 칸이 말한다
    assert text(b.reply(scope="")["line"]["scope"]) == "안 정함 · 다른 9 · EdgeSquare 문제 1 · claude-home 문제 1 · claude-home 줄 정지"
    assert text(b.reply(scope="none")["line"]["scope"]).startswith("저장소 없음 · 다른 9")


@pytest.mark.parametrize("handle, tail", [(menu(None, None), "· 다른 ?"), (menu(..., ...), "")])
def test_scope_cell_never_shows_a_false_other_count(handle, tail):
    """못 셈은 「다른 ?」(판단 75 — 판 3 의 「?」 그대로), 아직 안 셈은 아무것도 안 붙인다. 거짓 0 이 없다."""
    h = board(menu=handle).reply(scope="edge")["line"]["scope"]
    assert text(h) == f"EdgeSquare {tail}".strip()


def test_route_draws_the_remembered_scope(conn, monkeypatch):
    """라우트가 요청 쿠키의 기억한 범위로 그린다 — 잠시 보기(`?repo=`)는 따르지 않는다(판단 47)."""
    import repos
    from test_transfer import _raw
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)
    repos.add(conn, "edge", github="own/edge", base="main")
    conn.commit()
    monkeypatch.setattr(sb, "BOARD", board())
    with helpers.LiveConsole() as c:
        assert text(json.loads(c.get(sb.PATH)[1])["line"]["scope"]) == "전체"
        code, _h, body = _raw(c, sb.PATH + "?repo=all", {"Cookie": "wd_repo_8097=edge"})
    assert code == 200 and text(json.loads(body)["line"]["scope"]).startswith("EdgeSquare")


# ── 세션 ──────────────────────────────────────────────────────────────────────

def _list(age=5, live=3, notes=()):
    cache.save("sl-list-0", [[{"live": True, "bg": f"b{i}", "sid": f"s{i}"} for i in range(live)] + [{"live": False}], list(notes), 0])
    os.utime(cache._path("sl-list-0"), (TS - age, TS - age))


def test_session_cell_fresh_stale_failed_and_missing(monkeypatch):
    h = line()["sess"]
    assert "모으는 중" in text(h)
    _list(age=5)
    h = line()["sess"]
    assert cls(h) == ["sb-c", "sb-calm"] and text(h) == "세션 3"
    _list(age=120)
    assert text(line()["sess"]) == "세션 3"
    _list(age=24 * 60)
    got = board().reply("ops")
    h = got["line"]["sess"]
    assert cls(h) == ["sb-c", "sb-staled"] and text(h) == "세션 24분 전" and "산 세션 3개" in h
    assert "산 세션 3 24분 전 값" in text(got["pane"]["html"])
    assert "새로고침 중" not in h + got["pane"]["html"] and "아직 다시 모으지 않았다" in h        # 표시줄은 갱신을 걸지 않는다
    monkeypatch.setattr(sessionlist, "list_busy", lambda: True)
    got = board().reply("ops")
    assert "(새로고침 중)" in got["line"]["sess"] and "값 · 새로고침 중" in text(got["pane"]["html"])
    _list(age=5)
    monkeypatch.setitem(cache._FAILS, "sl-list-0", (1, "등록부 <깨짐>"))
    h = line()["sess"]
    assert "sb-staled" in cls(h) and text(h) == "세션 갱신 실패" and "등록부 &lt;깨짐&gt;" in h


@pytest.mark.parametrize("age, err, chip, warn", [
    (59, "", None, False), (60, "", "보임", False), (120, "", "보임", False), (121, "", "감춤", True), (90, "갱신 오류", "감춤", True),
    (5, "갱신 오류", "감춤", True)])
def test_screen_chip_hides_only_while_the_bar_warns(monkeypatch, age, err, chip, warn):
    """칸이 감추는 낡음 칩(`on-bar`)과 세션 칸의 ◆ 는 같은 문턱이다 — 어느 나이에도 둘 다 조용하지 않다."""
    _list(age=age)
    if err:
        monkeypatch.setitem(cache._FAILS, "sl-list-0", (1, err))
    monkeypatch.setattr(cache, "cached_nowait", lambda *a, **k: (([], [], 0), age, err or None, False))
    note = sessionlist._assembled_base(False, None, wait=False)[1]
    assert (None if not note else "감춤" if "on-bar" in note else "보임") == chip
    assert ("sb-mk sb-wr" in line()["sess"]) is warn


def test_session_tip_says_the_issue_rows_are_old_too():
    _list(age=24 * 60)
    assert "이슈 행의 세션 상태도 그때 값이다" in line()["sess"]
    _list(age=5)
    assert "그때 값" not in line()["sess"]


def test_session_count_unknown_when_registry_was_unreadable():
    _list(age=5, notes=[[sessionlist.REGISTRY_FAIL, "x", "y"]])
    h = line()["sess"]
    assert text(h) == "세션 모름" and "sb-off" in h


def test_list_age_never_starts_a_refresh(monkeypatch):
    monkeypatch.setattr(cache, "_refresh_async", lambda *a, **k: pytest.fail("갱신을 걸었다"))
    assert sessionlist.list_age(TS) == (None, "") and sessionlist.list_live_n() is None
    _list(age=500, live=2)
    assert sessionlist.list_age(TS) == (500, "") and sessionlist.list_live_n() == 2
    assert sessionlist.list_age(TS - 1000) == (None, "")                        # 시계가 거꾸로 갔다
    monkeypatch.setattr(cache, "load", lambda *a, **k: pytest.fail("그대로인 파일을 다시 풀었다"))
    assert sessionlist.list_live_n() == 2
    monkeypatch.setitem(cache._FAILS, "sl-list-0", (3, "왜"))
    assert sessionlist.list_age(TS) == (500, "왜")


# ── 배치 ──────────────────────────────────────────────────────────────────────

def _batch(conn, ok, at):
    jid = conn.execute("SELECT id FROM batch_job WHERE key='j1'").fetchone()
    if jid is None:
        conn.execute("INSERT INTO batch_job(key, name, created, updated) VALUES('j1', '잡', ?, ?)", (iso(), iso()))
        jid = conn.execute("SELECT id FROM batch_job WHERE key='j1'").fetchone()
    conn.execute("INSERT INTO batch_run(job_id, at, slot, ok, detail) VALUES(?,?,?,?,'')", (jid[0], at, at, int(ok)))
    conn.commit()


def test_batch_cell(conn):
    _batch(conn, True, iso(minutes=1))
    _batch(conn, False, iso(hours=30))                  # 24시간 밖
    assert cls(line()["batch"]) == ["sb-c", "sb-calm"]
    _batch(conn, False, iso(hours=5))
    got = board().reply("ops")
    assert "sb-calm" in cls(got["line"]["batch"]) and "실패 1 / 2번" in text(got["pane"]["html"])
    assert "5시간 전" in text(got["pane"]["html"])
    _batch(conn, False, iso(hours=2))
    got = board().reply("ops")
    h = got["line"]["batch"]
    assert cls(h) == ["sb-c"] and text(h) == "배치 실패" and "sb-mk sb-wr" in h
    assert "실패 2 / 3번" in text(got["pane"]["html"])


# ── 계정 ──────────────────────────────────────────────────────────────────────

def _acc(name, me=False, p5=10, p7=20, back=60):
    return {"name": name, "me": me, "p5": p5, "p7": p7, "at": TS - back}


def _slot(monkeypatch, rows):
    monkeypatch.setitem(plugin_registry.FRAGMENTS, sb.ACCT_SLOT, [("p", rows if callable(rows) else lambda: rows)])


def test_account_cell_is_gone_without_claude(conn, monkeypatch, tmp_path):
    """구동기를 API 만으로 두면 계정 칸이 없다(이슈 #20632)."""
    helpers.fake_driver(monkeypatch, tmp_path)
    _slot(monkeypatch, [_acc("edge01", me=True)])
    defaults.put(conn, "driver.on", "both")
    assert sb._acct()
    defaults.put(conn, "driver.on", "api")
    assert sb._acct() is None


def test_account_slot_is_open_to_plugins():
    assert sb.ACCT_SLOT == "statusbar.accounts" and sb.ACCT_SLOT in plugin_registry.FRAGMENT_SLOTS


def test_account_cell_marks_only_my_account(monkeypatch):
    _slot(monkeypatch, [_acc("edge01", me=True, p5=41, p7=63), _acc("edge02", p7=96)])
    got = board().reply("ops")
    h = got["line"]["acct"]
    assert cls(h) == ["sb-c", "sb-calm"] and text(h) == "계정 01" and h.count('class="sb-gm') == 2 and "edge02 5시간 10% · 7일 96%" in h
    assert '<b class="sb-num sb-dg">96</b>' in got["pane"]["html"] and "01 지금" in text(got["pane"]["html"])
    _slot(monkeypatch, [_acc("edge01", me=True, p5=41, p7=80)])
    h = line()["acct"]
    assert cls(h) == ["sb-c"] and "80%" in text(h) and "sb-mk sb-wr" in h
    _slot(monkeypatch, [_acc("edge01", me=True, p5=95, p7=None)])
    h = line()["acct"]
    assert cls(h) == ["sb-c", "sb-stop"] and "95%" in text(h) and "7일 모름" in h


def test_account_value_time_shows_after_twenty_minutes(monkeypatch):
    _slot(monkeypatch, [_acc("a1", me=True, back=20 * 60)])
    assert text(line()["acct"]) == "계정 1"
    _slot(monkeypatch, [_acc("a1", me=True, back=20 * 60 + 1), _acc("a2")])
    at = (NOW - dt.timedelta(seconds=20 * 60 + 1)).strftime("%H:%M")
    got = board().reply("ops")
    assert at in text(got["line"]["acct"]) and text(got["pane"]["html"]).count(at + " 값") == 1


def test_account_names_stay_whole_when_they_do_not_share_a_stem(monkeypatch):
    _slot(monkeypatch, [_acc("edge01", me=True), _acc("home01")])
    assert "edge01" in text(line()["acct"]) and "home01" in text(pane("ops"))


def test_account_slot_empty_broken_or_odd(monkeypatch, capsys):
    _slot(monkeypatch, [])
    assert line()["acct"] == "" and "계정" not in text(pane("ops"))

    def boom():
        raise RuntimeError("x")
    _slot(monkeypatch, boom)
    b = board()
    assert "못 읽음: RuntimeError: x" in b.reply()["line"]["acct"]
    b._kept = None
    b.reply()
    assert capsys.readouterr().err.count("RuntimeError: x") == 1                     # 5초마다 묻는다 — 같은 실패는 한 번만 적는다
    _slot(monkeypatch, [{"name": "a", "me": True, "p5": "90", "p7": True}, None, "글"])
    assert "5시간 모름 · 7일 모름" in line()["acct"]


# ── 현황 ──────────────────────────────────────────────────────────────────────

def _snap(bad, age=10, ok=("ntfy",)):
    return {"ts": TS - age, "checks": [{"name": n, "ok": True, "severity": "urgent", "detail": f"{n} 정상"} for n in ok]
            + [{"name": n, "ok": False, "severity": s, "detail": d} for n, s, d in bad]}


@pytest.mark.parametrize("bad, want, word", [
    ([], ["sb-c", "sb-calm"], "현황"),
    ([("dev", "high", "무응답")], ["sb-c"], "현황 dev"),
    ([("dev", "high", "무응답"), ("wg", "urgent", "끊김")], ["sb-c", "sb-stop"], "현황 wg 외 1"),
    ([("dev", "odd", "무응답")], ["sb-c"], "현황 dev"),
    # 이 머신의 디스크는 디스크 칸이 말한다. 다른 호스트와 못 잰 것은 남는다
    ([("disk", "high", "디스크 임계 초과: self 86%")], ["sb-c", "sb-calm"], "현황"),
    ([("disk", "high", "디스크 임계 초과: self 86%, lig 91%")], ["sb-c"], "현황 disk"),
    ([("disk", "high", "디스크 임계 초과: lig 91%")], ["sb-c"], "현황 disk"),
    ([("disk", "high", "디스크 임계 초과: self 86% / 못 쟀다: lig")], ["sb-c"], "현황 disk"),
    ([("disk", "high", "디스크 못 쟀다: self")], ["sb-c"], "현황 disk"),
    ([("disk", "high", "모르는 꼴")], ["sb-c"], "현황 disk"),
    # 92% 점검(`disk_urgent`)도 이 머신만 넘치면 디스크 칸이 말하고, 다른 호스트가 같이 넘치면 현황이 말한다(위험 줄이다)
    ([("disk_urgent", "urgent", "디스크 임계 초과: self 93%")], ["sb-c", "sb-calm"], "현황"),
    ([("disk_urgent", "urgent", "디스크 임계 초과: self 93%, lig-x1 97%")], ["sb-c", "sb-stop"], "현황 disk_urgent")])
def test_infra_cell(monkeypatch, bad, want, word):
    helpers.fake_infra(monkeypatch, _snap(bad))
    got = board().reply("ops")
    assert (cls(got["line"]["infra"]), text(got["line"]["infra"])) == (want, word)
    t = text(got["pane"]["html"])
    assert "ntfy 정상" in t and all(d in t for _n, _s, d in bad)


def test_infra_does_not_say_the_same_local_disk_twice(monkeypatch):
    """85%·92% 점검이 둘 다 이 머신만 넘쳤다고 하면 더 급한 92% 글 한 줄만 남는다(상자와 풍선 모두)."""
    same = [("disk", "high", "디스크 임계 초과: self 93%"), ("disk_urgent", "urgent", "디스크 임계 초과: self 93%")]
    helpers.fake_infra(monkeypatch, _snap(same))
    got = board().reply("ops")
    assert text(got["line"]["infra"]) == "현황" and "sb-calm" in cls(got["line"]["infra"])
    assert text(got["pane"]["html"]).count("디스크 임계 초과: self 93%") == 1
    assert "disk_urgent" in text(got["pane"]["html"]) and "disk " not in text(got["line"]["infra"])
    assert [r["name"] for r in sb._infra(NOW)["rows"]] == ["ntfy", "disk_urgent"]
    # 한쪽이 다른 호스트나 못 잰 것까지 말하면 글이 다르니 둘 다 남는다
    for other in ("디스크 임계 초과: self 93%, lig-x1 90%", "디스크 임계 초과: self 93% / 못 쟀다: lig-x1"):
        helpers.fake_infra(monkeypatch, _snap([("disk", "high", other), same[1]]))
        assert [r["name"] for r in sb._infra(NOW)["rows"]] == ["ntfy", "disk", "disk_urgent"]
    # 92% 점검만 실패해도(85% 점검이 아직 정상으로 찍힌 낡은 순간) 줄을 지우지 않는다
    helpers.fake_infra(monkeypatch, _snap([same[1]], ok=("ntfy", "disk")))
    assert [r["name"] for r in sb._infra(NOW)["rows"]] == ["ntfy", "disk", "disk_urgent"]


@pytest.mark.parametrize("snap", [None, {}, {"ts": "x", "checks": [{"name": "a", "ok": False}]},
                                  {"ts": TS + 999, "checks": [{"name": "a", "ok": True}]}])
def test_infra_without_a_readable_snapshot_is_unknown(monkeypatch, snap):
    helpers.fake_infra(monkeypatch, snap)
    h = line()["infra"]
    assert '<i class="sb-mk sb-off"></i>' in h and "sb-calm" not in cls(h)


def test_infra_stale_snapshot_does_not_speak_for_now(monkeypatch):
    helpers.fake_infra(monkeypatch, _snap([("wg", "urgent", "끊김")], age=config.SNAPSHOT_STALE_SEC + 60))
    h = line()["infra"]
    assert text(h) == f"현황 {(config.SNAPSHOT_STALE_SEC + 60) // 60}분 전" and "sb-stop" not in cls(h) and "sb-off" in h


# ── 연결 ──────────────────────────────────────────────────────────────────────

def _relay(monkeypatch, state, on=True, since=TS - 3600):
    monkeypatch.setattr(settings_page, "relay_state",
                        lambda: ({"state": state, "since": since, "reason": "까닭", "next_try": None}, on, "나", "https://t"))


@pytest.mark.parametrize("state, on, want, word", [
    ("up", False, None, ""), ("up", True, ["sb-c", "sb-conn", "sb-calm"], "연결"),
    ("connecting", True, ["sb-c", "sb-conn", "sb-calm"], "연결 잇는 중"),
    ("down", True, ["sb-c", "sb-conn", "sb-stop"], "연결 끊김"), ("token_refused", True, ["sb-c", "sb-conn", "sb-stop"], "연결 끊김")])
def test_offsite_part(monkeypatch, state, on, want, word):
    _relay(monkeypatch, state, on)
    h = line()["conn"]
    assert h == "" if want is None else (cls(h), text(h)) == (want, word)
    if want:
        assert 'href="/settings"' in h and "도메인" in text(pane("ops"))


@pytest.mark.parametrize("kind, want, word", [("behind", ["sb-c", "sb-conn"], "연결 뒤처짐"), ("blocked", ["sb-c", "sb-conn", "sb-stop"], "연결 멈춤"),
                                              ("token", ["sb-c", "sb-conn", "sb-stop"], "연결 끊김"), ("ok", None, "")])
def test_team_version_part(monkeypatch, conn, kind, want, word):
    """합류하지 않았어도 판 상태는 뜬다 — 화면 머리 띠(`teamver.band`)와 같은 조건이다."""
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    st = {"state": kind, "since": iso(hours=2), "server": "99.9", "min": 1}
    tracker.setting_set(conn, teamver.KEY, json.dumps(st))
    got = board().reply("ops")
    h = got["line"]["conn"]
    if want is None:
        assert h == ""
        return
    # 뒤처짐·멈춤은 올릴 일이라 업데이트 화면으로, 끊김은 연결 일이라 팀 화면으로(이슈 #20310)
    assert (cls(h), text(h)) == (want, word) and f'href="{"/team" if kind == "token" else "/update"}"' in h
    assert teamver.words(st)[0] in text(got["pane"]["html"])
    tracker.setting_set(conn, "team.state", "left")
    assert line()["conn"] == ""                         # 떠난 콘솔은 서버를 더 안 불러 막힘이 풀린 것을 모른다


def _sync(monkeypatch, st):
    import teamsync
    monkeypatch.setattr(teamsync, "status", lambda conn, now=None: st)
    monkeypatch.setattr(tracker, "_teamsync", lambda conn: teamsync)


@pytest.mark.parametrize("over, want, word", [
    ({}, ["sb-c", "sb-conn", "sb-calm"], "연결"),
    # 10분 안의 끊김은 아직 경고가 아니다
    ({"state": "down", "state_label": "끊김", "last_pull": iso(minutes=9)}, ["sb-c", "sb-conn", "sb-calm"], "연결 끊김"),
    ({"state": "down", "state_label": "끊김", "warn": True}, ["sb-c", "sb-conn", "sb-stop"], "연결 끊김"),
    ({"state": "refused", "state_label": "연결 거절"}, ["sb-c", "sb-conn", "sb-stop"], "연결 연결 거절"),
    ({"pull_stuck": True, "warn": True}, ["sb-c", "sb-conn", "sb-stop"], "연결 멈춤"),
    ({"held": [1], "warn": True}, ["sb-c", "sb-conn"], "연결 막힌 줄"),
    ({"state": "copy", "state_label": "사본", "warn": True}, ["sb-c", "sb-conn", "sb-calm"], "연결 사본")])
def test_team_sync_part(monkeypatch, over, want, word):
    st = {"joined": True, "state": "ok", "state_label": "맞음", "last_pull": iso(hours=2), "last_push": "", "held": [], "pending": [], "outbox": 4,
          "pull_stuck": False, "warn": False, **over}
    _sync(monkeypatch, st)
    got = board().reply("ops")
    h = got["line"]["conn"]
    assert (cls(h), text(h)) == (want, word) and "보낼 것 4" in h and "보낼 것 4" in text(got["pane"]["html"])


def test_team_tip_names_every_team_warning(monkeypatch, conn):
    """화면 머리의 팀 띠와 팀 한 줄을 칸에서 감춘다 — 팀 경고가 둘이면 풍선이 둘 다 말한다."""
    monkeypatch.setattr(teamapi, "url", lambda: "http://127.0.0.1:1")
    t = Team(conn, last_pull=0)
    t.set(teamver.KEY, json.dumps({"state": "behind", "since": t.at(-7200), "server": "99.9"}))
    t.hold_row()
    h = t.b.reply()["line"]["conn"]
    assert text(h) == "연결 뒤처짐" and "서버 API 가 바뀌었다" in h and "막힌 줄 1" in h


@pytest.mark.parametrize("over, says", [({}, ("맞춤 ", "보낼 것 7")), ({"state": "down", "state_label": "끊김"}, ("끊김 · 마지막 맞춤", "보낼 것 7"))])
def test_version_warning_does_not_swallow_the_team_line(monkeypatch, conn, over, says):
    """감춘 「팀 서버 —」 한 줄의 글은 판 경고가 앞에 서도 풍선과 판에 남는다."""
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "behind", "since": iso(hours=2), "server": "99.9"}))
    _sync(monkeypatch, {"joined": True, "state": "ok", "state_label": "맞음", "last_pull": iso(minutes=3), "last_push": "", "held": [], "pending": [],
                        "outbox": 7, "pull_stuck": False, "warn": False, **over})
    got = board().reply("ops")
    h, p = got["line"]["conn"], text(got["pane"]["html"])
    assert text(h) == "연결 뒤처짐" and "sb-stop" not in cls(h)
    for words in (h, p):
        assert all(s in words for s in ("서버 API 가 바뀌었다", *says))
    assert got["pane"]["html"].count('data-k="ops.conn.update"') == 1 and 'data-k="ops.conn.team"' not in got["pane"]["html"]


@pytest.mark.parametrize("kind", ["behind", "blocked", "token", "ok"])
def test_pane_prints_how_to_recover_the_team_link(monkeypatch, conn, kind):
    """화면 머리의 팀 띠를 칸에서 감추니 갱신 명령과 토큰 안내를 고르고 복사할 곳이 판이다 — 풍선의 글은 고를 수 없다."""
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    monkeypatch.setattr(teamver, "_update_cmd", lambda: "cd '/x/<내 클론>' && git pull && bin/install")
    st = {"state": kind, "since": iso(hours=2), "server": "99.9", "min": 98}
    tracker.setting_set(conn, teamver.KEY, json.dumps(st))
    html = pane("ops")
    codes = re.findall(r"<code[^>]*>(.*?)</code>", html)
    if kind == "ok":
        assert "sb-note" not in html and codes == []
        return
    assert codes == ([] if kind == "token" else ["cd &#x27;/x/&lt;내 클론&gt;&#x27; &amp;&amp; git pull &amp;&amp; bin/install"])
    why = teamver.words(st)[1]
    assert bool(why) == (kind != "behind") and sb.ui.esc(why) in html
    for row in re.findall(r'<span class="sb-kv([^"]*)"><span class="sb-k"></span><span class="sb-v"><(?:code|span)[^>]*>(?:cd |포털|이 콘솔)', html):
        assert row == " sb-wide sb-note"                                            # 줄임표가 아니라 줄을 바꾼다
    assert html.count(" sb-wide sb-note") == {"behind": 1, "blocked": 2, "token": 1}[kind]


def test_recovery_lines_stay_under_a_worse_sync_state(monkeypatch, conn):
    """맞추기 쪽이 더 나빠 앞에 서도 판 경고의 명령이 제 줄 밑에 남는다."""
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "behind", "since": iso(hours=2), "server": "99.9"}))
    _sync(monkeypatch, {"joined": True, "state": "refused", "state_label": "연결 거절", "last_pull": iso(minutes=3), "last_push": "", "held": [],
                        "pending": [], "outbox": 0, "pull_stuck": False, "warn": False})
    got = board().reply("ops")
    assert text(got["line"]["conn"]) == "연결 연결 거절"
    assert re.search(r"서버 API 가 바뀌었다.*?<code[^>]*>[^<]*bin/install --update</code>", got["pane"]["html"])


def test_one_unreadable_link_leaves_the_other_warning(monkeypatch, conn, capsys):
    """팀과 도메인은 따로 못 읽는다 — 한쪽의 예외가 다른 쪽 경고를 ○ 로 덮으면, 화면 머리의 팀 띠도 감춘 때라 말하는 곳이 없다."""
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "blocked", "since": iso(hours=2), "server": "99.9"}))
    monkeypatch.setattr(settings_page, "relay_state", lambda: 1 / 0)
    b = board()
    got = b.reply("ops")
    h, p = got["line"]["conn"], text(got["pane"]["html"])
    assert (cls(h), text(h)) == (["sb-c", "sb-conn", "sb-stop"], "연결 멈춤") and "도메인으로 열기 — 못 읽음: division by zero" in h
    assert "팀 팀 이슈 맞추기가 멈췄다" in p and "도메인 못 읽음 — division by zero" in p
    b._kept = None
    b.reply()
    assert capsys.readouterr().err.count("division by zero") == 1                    # 한쪽만 못 읽어도 저널에 한 번 적는다

    _relay(monkeypatch, "down")
    monkeypatch.setattr(teamver, "state", lambda conn: {}["x"])
    got = board().reply("ops")
    h, p = got["line"]["conn"], text(got["pane"]["html"])
    assert (cls(h), text(h)) == (["sb-c", "sb-conn", "sb-stop"], "연결 끊김") and "팀 못 읽음" in p and "도메인 " + settings_page.RELAY_STATE_WORDS["down"].partition(" — ")[0] in p

    monkeypatch.setattr(settings_page, "relay_state", lambda: 1 / 0)
    h = line()["conn"]
    assert text(h) == "연결 못 읽음" and "sb-off" in h and "sb-calm" not in cls(h)


def test_version_warning_survives_an_unreadable_sync_state(monkeypatch, conn):
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "blocked", "since": iso(hours=2), "server": "99.9"}))
    monkeypatch.setattr(tracker, "_teamsync", lambda conn: 1 / 0)
    got = board().reply("ops")
    assert text(got["line"]["conn"]) == "연결 멈춤" and "못 읽음 — division by zero" in text(got["pane"]["html"])


def test_unreadable_moment_does_not_make_an_old_warning_new(monkeypatch):
    clock, bad = Clock(), lambda: monkeypatch.setattr(settings_page, "relay_state", lambda: 1 / 0)
    down = lambda: _relay(monkeypatch, "down")          # noqa: E731
    assert _steps_of(board(clock=clock), clock, "conn", [(0, lambda: _relay(monkeypatch, "up")), (5, down), (700, down), (5, bad), (5, down)]) == [
        False, True, False, False, False]


def test_worst_part_names_the_connection_cell(monkeypatch, conn):
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "behind", "since": iso(hours=2), "server": "99.9"}))
    _relay(monkeypatch, "down")
    h = line()["conn"]
    assert "sb-stop" in cls(h) and 'href="/settings"' in h and "서버 API 가 바뀌었다" in h


# ── 타워 ──────────────────────────────────────────────────────────────────────

def test_box_cells_and_thresholds():
    ln = line(Box(cpu=96.4, load=(4.1, 1.0, 1.0), temp={"now": 91.0, "high": 80.0}, mem={"used": 58 * GB, "total": 64 * GB, "free": 6 * GB},
                  disk=[{"path": "/", "pct": 86, "used": 1, "size": 1800 * GB, "avail": 244 * GB}]))
    assert [text(ln[k]) for k in ("cpu", "load", "temp", "mem", "disk")] == ["CPU 96%", "부하 4.1", "온도 91°", "메모리 91%", "디스크 86%"]
    assert cls(ln["temp"]) == ["sb-c", "sb-stop"] and "sb-mk sb-dg" in ln["temp"]
    assert all("sb-mk sb-wr" in ln[k] and "sb-stop" not in cls(ln[k]) for k in ("cpu", "load", "mem", "disk"))
    assert "244G 남음" in ln["disk"] and "1.8T" in ln["disk"] and 'style="--v:100%"' in ln["load"]


def test_shown_number_and_mark_agree():
    """89.6% 는 「90%」로 보인다 — 보이는 수로 판정해야 표지와 어긋나지 않는다."""
    assert "sb-mk sb-wr" in line(Box(cpu=89.6))["cpu"] and "sb-mk" not in line(Box(cpu=89.4))["cpu"]
    assert "sb-mk" not in line(Box(load=(4.04, 0, 0)))["load"]


def test_box_pane():
    box = Box(procs={"state": "ready", "by_cpu": [{"name": "pytest", "n": 18, "cpu": 1140.4, "rss": 8 * GB}, {"name": "qemu", "n": 1, "cpu": 3.0, "rss": GB}]})
    t = text(pane("box", box))
    assert "CPU · 4코어" in t and "1.5 / 4 2.0 2.5" in t and "60° / 80" in t
    assert "메모리 48.0G / 64.0G" in t and "남음 16.0G" in t and "swap 20.0G / 80.0G" in t and "62% 900G 남음" in t
    assert "받음 2.0M" in t and "보냄 1.0K" in t
    assert "pytest ×18 1140% 8.0G qemu 3% 1.0G" in t
    assert "코어 90% 넘은 코어 1 개 메모리" in t and pane("box", box).count('style="--v:') >= 4
    assert "실행·대기 작업 수 평균, 1분 값이 코어 수 4 를 넘으면 주의" in t
    assert "재는 중" in text(pane("box"))                # 프로세스 순위는 물은 뒤 몇 초 걸린다


def test_box_links_go_to_perf_tab():
    """타워 칸과 타워 판 상자 머리는 현황의 성능 탭(`/infra`) 판으로 간다(이슈 #20163, 사용자 답 20163.4)."""
    href = lambda h: re.search(r'href="([^"]*)"', h).group(1)       # noqa: E731
    ln = line()
    assert {k: href(ln[k]) for k in ("cpu", "load", "temp", "mem", "disk")} == {
        "cpu": "/infra#cpu", "load": "/infra#cpu", "temp": "/infra#cpu", "mem": "/infra#mem", "disk": "/infra#disk"}
    assert all("누르면 성능" in ln[k] and "누르면 현황" not in ln[k] for k in ("cpu", "load", "temp", "mem", "disk"))
    box = Box(procs={"state": "ready", "by_cpu": [{"name": "x", "n": 1, "cpu": 1.0, "rss": GB}]})
    heads = re.findall(r'<a class="sb-bxh" data-k="([^"]*)" href="([^"]*)"', pane("box", box))
    assert heads == [("box.cpu", "/infra#cpu"), ("box.mem", "/infra#mem"), ("box.net", "/infra#net"), ("box.procs", "/infra#procs")]


def test_check_links_go_to_check_tab(monkeypatch):
    """현황 칸과 「현황 · 연결」 상자는 점검 상태를 보이니 점검 탭(`/infra/check`)으로 간다."""
    helpers.fake_infra(monkeypatch, _snap([("dev", "high", "무응답")]))
    got = board().reply("ops")
    assert 'href="/infra/check"' in got["line"]["infra"]
    assert '<a class="sb-bxh" data-k="ops.infra" href="/infra/check">' in got["pane"]["html"]


def test_limits_has_psi():
    assert sb.judge("psi", 10) == "warn" and sb.judge("psi", 9) == "" and sb.warn_at("psi") == 10


def test_swap_in_cell_tip_and_pane():
    """swap 은 메모리 칸의 풍선과 판의 메모리 상자에 선다 — swap 이 없으면 판에 「없음」(이슈 #20163)."""
    assert "swap 20.0G / 80.0G(25%)" in line()["mem"]
    no = {"used": 48 * GB, "total": 64 * GB, "free": 16 * GB, "swap_used": 0, "swap_total": 0}
    assert "swap 없음" in line(Box(mem=no))["mem"] and "swap 없음" in text(pane("box", Box(mem=no)))
    old = {"used": 48 * GB, "total": 64 * GB, "free": 16 * GB}                     # 스왑 줄이 없는 값(옛 수집기)도 그린다
    assert "swap 없음" in text(pane("box", Box(mem=old)))


def test_every_disk_in_pane_fullest_in_cell():
    """디스크가 여럿이면 판은 모두, 줄 칸은 가장 찬 것 하나와 풍선의 모두(이슈 #20163)."""
    disks = [{"path": "/", "pct": 76, "used": 1, "size": 1800 * GB, "avail": 420 * GB},
             {"path": "/mnt/hparchive", "pct": 91, "used": 1, "size": 911 * GB, "avail": 80 * GB}]
    box = Box(disk=disks)
    t = text(pane("box", box))
    assert "디스크 / 76% 420G 남음" in t and "디스크 hparchive 91% 80.0G 남음" in t and 'title="/mnt/hparchive"' in pane("box", box)
    h = line(box)["disk"]
    assert text(h) == "디스크 91%" and "sb-mk sb-wr" in h
    assert "디스크 2개 — / 76%" in h and "/mnt/hparchive 91%" in h and "가장 찬 /mnt/hparchive" in h


def test_load_tip_says_how_it_is_counted():
    h = line()["load"]
    assert "load average" in h and "코어 수 4 를 넘으면" in h and "1분 값 ÷ 코어 수" in h


def test_network_sums_devices_and_lists_them():
    dev = lambda d, rx: {"dev": d, "rx": rx, "tx": 0.0, "rx_hist": [rx], "tx_hist": [0.0]}
    t = text(pane("box", Box(net=[dev("eno1", 3.0 * 1024), dev("wlp0", 1024.0)])))
    assert "받음 4.0K" in t and "eno1 받음 3.0K 보냄 0B" in t and "wlp0 받음 1.0K" in t
    assert "장치 없음" in text(pane("box", Box(net=[])))
    first = {"dev": "eno1", "rx": None, "tx": None, "rx_hist": [None], "tx_hist": [None]}
    assert "네트워크 · 8분 받음 재는 중 보냄 재는 중" in text(pane("box", Box(net=[first])))


@pytest.mark.parametrize("over, word, why", [
    ({"at": None, "cpu": None, "load": None, "temp": None, "mem": None, "disk": None, "cpu_hist": []}, "재는 중", "첫 값"),
    ({"at": TS - 31}, "못 읽음", "수집기 응답 없음, 마지막 값")])
def test_box_without_current_values(over, word, why):
    got = board(Box(**over)).reply("box")
    for k in ("cpu", "load", "temp", "mem", "disk"):
        assert word in text(got["line"][k]) and "sb-off" in got["line"][k] and why in got["line"][k], k
    p = got["pane"]["html"]
    assert p.count("<section") == 4 and why in text(p) and 'class="sb-base"' in p and "<path" not in p


def test_missing_single_values():
    ln = line(Box(cpu=None, cpu_hist=[None]))
    assert "재는 중" in text(ln["cpu"]) and "1.5" in ln["load"]                   # 사용률은 두 표본의 차다
    assert "못 읽음" in text(line(Box(cpu=None))["cpu"])
    assert line(Box(temp=None))["temp"] == "" and "센서 없음" in text(pane("box", Box(temp=None)))
    h = line(Box(temp={"now": 99.0, "high": None}))["temp"]                        # 센서가 기준을 안 주면 판정하지 않는다
    assert "sb-calm" in cls(h) and "sb-mk" not in h
    assert "sb-mk" not in line(Box(cores=None, load=(99.0, 1, 1)))["load"]


@pytest.mark.parametrize("key", ["load", "mem", "disk"])
def test_unread_value_says_why_in_words(key):
    h = line(Box(**{key: None}))[key]
    assert "못 읽음: 이번 표본에서 못 읽었다" in h and "NoneType" not in h


def test_dots_are_one_path_per_colour():
    svg = sb.dots("sb-cpu sb-mini", [None, 0, 1, 50, 100, 95], rows=4, width=96, tone=lambda v: sb.judge("cpu", v))
    assert svg.count("<path") == 2 and svg.count("<circle") == 0 and 'viewBox="0 0 96 16"' in svg
    d = dict(re.findall(r'<path class="(\S+)" d="([^"]*)"', svg))
    n = {c: v.count("h0") for c, v in d.items()}
    assert n == {"sb-k": 1 + 2, "sb-wr": 4 + 4}
    assert d["sb-wr"].startswith("M94.5 14h0")                                      # 오른쪽 끝이 지금이고 바닥에서 쌓는다
    assert sb.dots("x", [5] * 500, rows=4, width=96).count("14h0") == 32                 # 폭에 드는 것만
    assert 'preserveAspectRatio="xMaxYMid slice"' in svg and "vector-effect" not in svg


def test_pane_graphs_fill_the_box_with_eight_minutes():
    """표본 96개가 그림 폭을 꽉 채우고, 그림은 상자 폭으로 늘고 준다 — 넓은 상자에서 왼쪽이 비지 않는다."""
    h = pane("box", Box(cpu_hist=[50.0] * boxstat.KEEP))
    svgs = re.findall(r"<svg.*?</svg>", h)
    assert len(svgs) == 3
    for s in svgs:
        assert f'viewBox="0 0 {3 * boxstat.KEEP} ' in s and 'preserveAspectRatio="none"' in s
        assert s.count("<path") == s.count('vector-effect="non-scaling-stroke"')
    assert "M1.5 22h0" in svgs[0] and f"M{3 * boxstat.KEEP - 1.5:g} 22h0" in svgs[0]


# ── 이름 ──────────────────────────────────────────────────────────────────────

def test_box_name_is_the_dashboard_machine_name(monkeypatch):
    monkeypatch.setattr(config, "dash_machine_names", lambda: {})
    assert sb.box_name() == "이 머신"
    monkeypatch.setattr(config, "dash_machine_names", lambda: {"local": "타워"})
    assert sb.box_name() == "타워" and "타워 CPU" in line()["cpu"]


# ── 라우트 ────────────────────────────────────────────────────────────────────

def test_route_hands_over_the_menu_counter(conn, monkeypatch):
    """콘솔이 `BOARD` 에 꽂은 손잡이는 부를 때의 `console.MENU` 를 본다."""
    monkeypatch.setattr(sb, "BOARD", board(menu=sb.BOARD.menu))
    monkeypatch.setattr(console, "MENU", mc.Counter({mc.ISSUES: lambda: mc.Tally(4, [_turn(12)]), mc.DECISIONS: lambda: mc.Tally(0)}))
    console.MENU._count(mc.ISSUES)
    with helpers.LiveConsole() as c:
        got = json.loads(c.get(sb.PATH + "?pane=me")[1])
    assert 'sb-big">4<' in got["line"]["turn"] and "me.turn.issue-12" in got["pane"]["html"] and "sb-zero" in got["line"]["dec"]
    assert console.MENU._asked_at is None


def test_route_answers_json_without_an_audit_line(tmp_path, monkeypatch):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    monkeypatch.setattr(sb, "BOARD", board())
    import urllib.request
    with helpers.LiveConsole() as c:
        with urllib.request.urlopen(c.base + sb.PATH + "?pane=ops", timeout=10) as r:
            assert r.status == 200 and r.headers["Cache-Control"] == "no-store"
            assert r.headers["Content-Type"] == "application/json; charset=utf-8"
            got = json.load(r)
        assert list(got["line"]) == KEYS and got["pane"]["key"] == "ops"
        code, body = c.get(sb.PATH + "?pane=zzz")
        assert code == 200 and json.loads(body)["pane"] is None
        c.get("/fresh")
        helpers.log_lines(str(log), 1)              # 줄은 응답 뒤에 선다(이슈 #20143)
    assert [ln.split()[3] for ln in log.read_text().splitlines()] == [changes.PATH]


def test_owner_through_the_domain_gets_the_same_answer(relay_srv, monkeypatch):
    """도메인으로 연 주인 — 직접 연 것과 같은 값이고 링크만 그 주소의 접두를 단다. 창 둘이 번갈아 물어도 서로의 링크를 안 받는다."""
    monkeypatch.setattr(sb, "BOARD", board())
    links = lambda got: re.findall(r'href="([^"]*)"', "".join(got["line"].values()) + got["pane"]["html"])       # noqa: E731
    with helpers.LiveConsole() as c:
        for key in sb.BOXES:
            for _turn in range(2):
                direct = json.loads(c.get(f"{sb.PATH}?pane={key}")[1])
                code, headers, body = helpers.relay_request(relay_srv, "GET", f"{sb.PATH}?pane={key}")
                assert code == 200 and headers["content-type"] == "application/json; charset=utf-8"
                assert headers["cache-control"] == "no-store"
                got = json.loads(body)
                assert links(direct) and all(x.startswith("/") and not x.startswith(helpers.RELAY_PREFIX) for x in links(direct))
                assert links(got) == [helpers.RELAY_PREFIX + x for x in links(direct)]
                assert json.loads(json.dumps(got).replace(helpers.RELAY_PREFIX, "")) == direct


def test_second_address_does_not_age_a_fresh_warning(monkeypatch):
    """같은 값을 접두마다 한 번씩 그린다 — 두 번째로 그린 줄에서도 막 켜진 경고는 막 켜진 것이고, 값은 다시 읽지 않는다."""
    clock = Clock()
    b = board(clock=clock)
    _relay(monkeypatch, "up", since=clock.t)
    b.reply()
    clock.t += 5
    _relay(monkeypatch, "down", since=clock.t)
    first = b.reply()["line"]["conn"]
    monkeypatch.setattr(b, "_build", lambda seq: pytest.fail("다시 읽었다"))
    try:
        config.set_request_base(helpers.RELAY_PREFIX)
        second = b.reply()["line"]["conn"]
    finally:
        config.set_request_base(None)
    assert cls(first) == cls(second) and second != first and second.replace(helpers.RELAY_PREFIX, "") == first


@pytest.mark.parametrize("who", [{relayproto.H_TICKET: "0123456789abcdef" * 2},
                                 {relayproto.H_TICKET: "0123456789abcdef" * 2, relayproto.H_GUEST: "1"},
                                 {relayproto.H_GUEST: "1"}], ids=["표", "손님의 표", "표 없는 손님"])
def test_route_is_closed_to_tickets_and_guests(relay_srv, monkeypatch, who):
    monkeypatch.setattr(sb, "BOARD", None)
    code, headers, body = helpers.relay_request(relay_srv, "GET", sb.PATH + "?pane=box", who)
    assert code == 404 and body == b"" and "application/json" not in headers.get("content-type", "")


# ── 「버전」 칸(이슈 #20310, 설계서 #20253 판 4 판단 26) ──────────────────────────────────────────────────

import subprocess  # noqa: E402

import deploymark  # noqa: E402
import updateinfo  # noqa: E402


def _git(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.fixture
def ver_home(tmp_path, monkeypatch):
    """배포 자리·상태 폴더를 임시로 — 망과 공개 클론 git 에 닿으면 넘어진다(칸은 저장값만 읽는다)."""
    dst = tmp_path / "deploy"
    dst.mkdir()
    monkeypatch.setattr(config, "DEPLOY_DIR", str(dst))
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wdhome"))

    def boom(*a, **k):
        raise AssertionError("상태 표시줄이 망·공개 클론 git 에 닿았다")
    monkeypatch.setattr(updateinfo, "_fetch", boom)
    monkeypatch.setattr(updateinfo, "_git", boom)
    deploymark.reset_for_tests()
    yield dst
    deploymark.reset_for_tests()


def _release(dst, n, published="2026-12-09"):
    (dst / "release.json").write_text(json.dumps({"number": n, "compat": 1, "source": "a" * 40, "published": published}), encoding="utf-8")


def _checked(latest, error=""):
    updateinfo._write_check({"latest": latest, "notes": None, "at": "2026-12-11T14:22:00+09:00", "error": error,
                             "ok_at": "" if error else "2026-12-11T14:22:00+09:00"})


def test_version_cell_unknown_says_unknown_and_opens_the_update_screen(ver_home):
    h = line()["ver"]
    assert text(h) == "버전 모름" and 'href="/update"' in h and "sb-off" in h and "sb-calm" not in cls(h)


@pytest.mark.parametrize("latest, error, want, warn", [
    (None, "", "버전 r80", False),                          # 아직 확인 안 함
    (80, "", "버전 r80", False),                            # 최신
    (82, "", "버전 r80 · 새 버전 r82", True),               # 새 버전을 안다(판단 26)
    (82, "공개 저장소에 닿지 못했다", "버전 r80 · 새 버전 r82", True),     # 닿지 못해도 마지막으로 안 최신을 그대로
])
def test_version_cell_public_reads_only_the_stored_check(ver_home, latest, error, want, warn):
    _release(ver_home, 80)
    if latest is not None or error:
        _checked(latest, error)
    h = line()["ver"]
    assert text(h) == want and 'href="/update"' in h
    assert ("sb-wr" in h) is warn
    assert (error in h) if error else "확인 못 함" not in h


def test_version_cell_public_new_version_is_fresh_then_old(ver_home):
    """새 버전은 막 켜진 경고다 — 칸이 처음 볼 때 이미 있던 것은 오래된 것이고, 그 뒤 새로 안 것은 10분 동안 바탕을 갖는다."""
    _release(ver_home, 80)
    clock = Clock()
    b = board(clock=clock)
    assert "sb-fresh" not in cls(b.reply()["line"]["ver"])
    _checked(81)
    clock.t += 5
    assert "sb-fresh" in cls(b.reply()["line"]["ver"])
    clock.t += sb.FRESH_S + 5
    assert "sb-fresh" not in cls(b.reply()["line"]["ver"])


def test_broken_release_file_is_unknown(ver_home):
    (ver_home / "release.json").write_text("{not json", encoding="utf-8")
    assert text(line()["ver"]) == "버전 모름"


@pytest.fixture
def author(ver_home, tmp_path, monkeypatch):
    """(A) 작성자 관제소 — 관제소가 든 저장소(시험 자리 `claude`)를 임시 git 저장소(c1 → c2 → c3)로."""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    shas = []
    for i in range(3):
        (r / "f.txt").write_text(f"{i}\n")
        _git(r, "add", ".")
        _git(r, "commit", "-q", "-m", f"c{i + 1}")
        shas.append(_git(r, "rev-parse", "HEAD"))
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(r))
    assert updateinfo.repo_key() == "claude"

    def mark(sha, dirty=False):
        (ver_home / "DEPLOYED_FROM").write_text(json.dumps({"sha": sha, "at": "2026-12-11T13:26:00+09:00", "dirty": dirty}), encoding="utf-8")
    return shas, mark


def _merged(conn, sha, branch):
    iid = tracker.create(conn, f"이슈 {branch}", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo="claude", base="main")
    tracker.merge_req_mark(conn, rid, "merged", f"{sha[:9]} 머지됨")
    return rid


def test_version_cell_author_counts_what_the_merge_pill_counts(conn, author):
    (c1, c2, c3), mark = author
    for sha, b in ((c1, "one"), (c2, "two"), (c3, "three")):
        _merged(conn, sha, b)
    mark(c1)
    base = config.MERGE_REPOS["claude"].get("base") or "main"
    h = line()["ver"]
    pill = merge_queue.deploy_marks(tracker.merge_reqs(conn), [])["claude"]["pre"]
    assert pill == 2
    assert text(h) == f"버전 {base} {c1[:8]} · 배포 전 2" and "sb-wr" in h and 'href="/update"' in h
    assert "12-11 13:26 배포" in h
    # 양 상태 — 배포가 c3 까지 오면 수가 빠지고 sha 만 남는다(기억한 값이 아니라 새 표로 다시 잰다)
    mark(c3, dirty=True)
    h = line()["ver"]
    assert text(h) == f"버전 {base} {c3[:8]}" and "sb-wr" not in h and "커밋 안 된 변경 포함" in h and "최신" in h


def test_version_cell_author_recounts_after_a_new_merge(conn, author):
    """머지가 하나 더 오면 열쇠가 바뀌어 다시 센다 — 같은 열쇠면 머지 요청을 다시 읽지 않는다."""
    (c1, c2, c3), mark = author
    _merged(conn, c2, "two")
    mark(c1)
    clock = Clock()
    b = board(clock=clock)
    assert text(b.reply()["line"]["ver"]).endswith("배포 전 1")
    real = updateinfo.author_pending
    calls = []
    sb_mp = pytest.MonkeyPatch()
    try:
        sb_mp.setattr(updateinfo, "author_pending", lambda c, m: calls.append(1) or real(c, m))
        clock.t += sb.KEEP_S + 1
        assert text(b.reply()["line"]["ver"]).endswith("배포 전 1") and calls == []
        _merged(conn, c3, "three")
        clock.t += sb.KEEP_S + 1
        assert text(b.reply()["line"]["ver"]).endswith("배포 전 2") and calls == [1]
    finally:
        sb_mp.undo()


def test_version_cell_author_without_a_count_still_says_the_version(author, monkeypatch):
    """배포 전 수를 못 세도(DB 를 못 열었다) 칸은 sha 를 말한다 — 「못 읽음」으로 접지 않는다."""
    (c1, _c2, _c3), mark = author
    mark(c1)
    b = board(connect=lambda: (_ for _ in ()).throw(sqlite3.OperationalError("잠김")))
    h = b.reply()["line"]["ver"]
    assert text(h).endswith(c1[:8]) and "못 쟀다" in h and "못 읽음" not in text(h)


def test_version_cell_author_does_not_remember_a_failed_count(conn, author, monkeypatch):
    """배포 전 수를 못 잰 결과는 기억하지 않는다 — 60초 쉰 뒤 같은 열쇠로 다시 잰다(한때의 git 실패가 다음 머지까지 굳지 않게)."""
    (c1, c2, _c3), mark = author
    _merged(conn, c2, "two")
    mark(c1)
    real = updateinfo.author_pending
    calls = []
    fail = [True]
    monkeypatch.setattr(updateinfo, "author_pending",
                        lambda c, m: calls.append(1) or ({"merges": 0, "issues": [], "over": False, "err": True} if fail[0] else real(c, m)))
    now = [1000.0]
    monkeypatch.setattr(sb.time, "monotonic", lambda: now[0])
    line()
    assert calls == [1]
    line()
    assert calls == [1]                     # 60초 안 — 다시 두드리지 않는다
    fail[0] = False
    now[0] += 61
    assert text(line()["ver"]).endswith("배포 전 1") and calls == [1, 1]


def test_version_cell_reading_does_not_write(author, conn, monkeypatch):
    (c1, c2, _c3), mark = author
    _merged(conn, c2, "two")
    mark(c1)
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("쓰기 연결을 열었다"))
    assert "배포 전 1" in text(line()["ver"])


def test_version_cell_stands_in_the_ops_group_after_the_team():
    import desk
    ops = desk.BAR["ops"][1]
    assert ops[-1] == "ver" and ops[-2] == "conn" and sb.CELLS["ver"][0] == "/update"
    assert "tag" in open(os.path.join(os.path.dirname(sb.__file__), "assets", "msr-icons.txt"), encoding="utf-8").read().split()


# ── 팀 갈래의 「버전」 칸과 「팀」 칸(이슈 #20574) ───────────────────────────

@pytest.fixture
def team_home(ver_home, tmp_path, monkeypatch):
    """팀 갈래 공개 설치 r95 — 설치 기록(`team`)과 release.json. 칸은 저장값만 읽는다(`ver_home` 이 망·git 을 막는다)."""
    home = tmp_path / "wdhome"
    home.mkdir()
    (home / "install.json").write_text(json.dumps({"src": "/x/clone", "channel": "team"}), encoding="utf-8")
    _release(ver_home, 95)
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    return ver_home


def _team_checked(latest=97, *, server="ok", take="ok", own=None):
    at = "2026-12-21T09:00:00+09:00"
    updateinfo._write_check({"channel": "team", "latest": latest, "notes": None, "at": at, "error": "", "ok_at": at,
                             "team": {"commit": "b" * 40, "own": own if own is not None else latest, "known_at": at, "server": server,
                                      "server_error": "", "take": take, "take_error": "", "public_commit": ""}})


def _link(conn, state):
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": state, "since": iso(hours=2), "server": "5.96", "min": 1}))


@pytest.mark.parametrize("kw, want, tone", [
    ({}, "버전 r95 · 팀 버전 r97", "sb-wr"),                                          # new
    ({"own": 96}, "버전 r95 · 팀 버전 r97", "sb-wr"),                                 # early
    ({"server": "down"}, "버전 r95 · 팀 버전 r97", "sb-wr"),                          # srvoff-new — 서버에 안 닿아도 받을 수 있다
    ({"take": "down"}, "버전 r95 · 팀 버전 r97 아직 못 받음", "sb-sub"),               # ghoff
    ({"take": "down", "server": "down"}, "버전 r95 · 팀 버전 r97 아직 못 받음", "sb-sub"),   # bothoff
    ({"take": "missing"}, "버전 r95 · 팀 버전 받을 수 없음", "sb-dg"),
    ({"take": "mismatch"}, "버전 r95 · 팀 버전 받을 수 없음", "sb-dg"),
    ({"latest": 94, "take": ""}, "버전 r95 · 팀 버전 r94", "sb-sub"),                  # ahead
    ({"latest": 95, "take": ""}, "버전 r95", ""),                                     # same
    ({"latest": 95, "take": "", "server": "down"}, "버전 r95", ""),                   # srvoff
    ({"latest": None, "take": "", "server": "none"}, "버전 r95", ""),                 # unknown
    ({"server": "token", "take": ""}, "버전 r95", "")])                               # token
def test_team_version_cell_says_the_team_version(team_home, kw, want, tone):
    _team_checked(**{"latest": 97, **kw})
    h = line()["ver"]
    assert text(h) == want and 'href="/update"' in h
    # 정도 색은 한 곳에만 — 주황 sb-wr 은 받을 수 있을 때, 빨강 sb-dg 는 받을 수 없을 때, 회색 sb-sub 은 기다리면 될 때
    assert [t for t in ("sb-wr", "sb-dg", "sb-sub") if t in h] == ([tone] if tone else [])
    assert "새 버전 r" not in text(h)


def test_team_version_cell_tip_speaks_team_words(team_home):
    _team_checked(take="mismatch")
    assert "공개 저장소의 r97 이 팀 서버가 알려 준 커밋과 다르다" in line()["ver"]
    _team_checked(take="missing")
    assert "공개 저장소에 그 발행이 없다" in line()["ver"]
    _team_checked(take="down")
    assert "공개 저장소에 닿지 못했다" in line()["ver"]
    _team_checked()
    assert "팀이 새 버전 r97 을 열었다" in line()["ver"] and "누르면 업데이트" in line()["ver"]


def test_team_version_cell_blocked_picks_second_line_without_link(team_home, conn):
    """426 은 「팀」 칸이 맡고, 「버전」 칸의 둘째 줄은 멈춤을 빼고 고른다 — 받을 수 있으면 주황, 못 받으면 그 까닭의 색."""
    _link(conn, "blocked")
    _team_checked()
    assert text(line()["ver"]) == "버전 r95 · 팀 버전 r97" and "sb-wr" in line()["ver"]
    _team_checked(take="down")
    h = line()["ver"]
    assert text(h) == "버전 r95 · 팀 버전 r97 아직 못 받음" and "sb-wr" not in h
    _team_checked(latest=95, take="")
    assert text(line()["ver"]) == "버전 r95"
    _link(conn, "token")                                       # 끊김은 「팀」 칸이 맡고 「버전」 칸은 번호만 말한다
    _team_checked(server="token", take="")
    assert text(line()["ver"]) == "버전 r95"
    _team_checked()                                            # 확인이 통한 뒤에 폐기됐어도 끊김이다 — 받을 수 있다고 말하지 않는다
    assert text(line()["ver"]) == "버전 r95"
    _link(conn, "ok")                                          # 200 을 받아 풀리면 팀 버전을 다시 말한다
    assert text(line()["ver"]) == "버전 r95 · 팀 버전 r97"


def test_team_version_cell_new_team_version_is_fresh_then_old(team_home):
    _team_checked(latest=95, take="")
    clock = Clock()
    b = board(clock=clock)
    assert "sb-fresh" not in cls(b.reply()["line"]["ver"])
    _team_checked()
    clock.t += 5
    assert "sb-fresh" in cls(b.reply()["line"]["ver"])
    clock.t += sb.FRESH_S + 5
    assert "sb-fresh" not in cls(b.reply()["line"]["ver"])


def test_team_channel_conn_cell_leaves_behind_to_the_version_cell(team_home, conn):
    """팀 갈래는 「뒤처짐」을 「팀」 칸이 말하지 않는다(버전 칸이 맡는다). 멈춤·끊김은 그대로이고 끊김의 링크도 /update(결정 17)."""
    _team_checked()
    _link(conn, "behind")
    assert line()["conn"] == ""
    for state, word in (("blocked", "연결 멈춤"), ("token", "연결 끊김")):
        _link(conn, state)
        h = line()["conn"]
        assert text(h) == word and "sb-stop" in cls(h) and 'href="/update"' in h


def test_public_channel_conn_cell_still_speaks_behind_and_links_team_for_token(ver_home, conn, monkeypatch):
    """공개 갈래(설치 기록 없음·public)는 팀 주소가 있어도 옛 칸 그대로 — 뒤처짐을 말하고 끊김은 /team 으로 잇는다."""
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    _release(ver_home, 95)
    _link(conn, "behind")
    h = line()["conn"]
    assert text(h) == "연결 뒤처짐" and 'href="/update"' in h
    _link(conn, "token")
    assert 'href="/team"' in line()["conn"]


# ── 폰 ＋ 단추의 부하(이슈 #20679) — `/menu-counts` 의 `load` ────────────────────

def _phone(**over):
    return sb.phone_load(Box(**{"cores": 24, **over}), NOW)


@pytest.mark.parametrize("one, lv", [(9.8, ""), (51.6, "warn"), (24.0, ""), (24.04, "")])
def test_phone_load_level_is_the_box_level(one, lv):
    """정도는 `box()` 의 답 그대로다 — 24.04 는 화면에 24.0 으로 보이므로 넘지 않았다."""
    got = _phone(load=(one, 38.44, 29.25))
    assert got["lv"] == sb.box(Box(cores=24, load=(one, 38.44, 29.25)), NOW)["load"]["level"] == lv
    assert got["cores"] == 24 and got["l"] == [round(one, 1), 38.4, round(29.25, 1)]
    assert got["box"] == sb.box_name() and got["o"] == [] and "fail" not in got


def test_phone_load_uses_the_site_box_name(monkeypatch):
    monkeypatch.setattr(config, "dash_machine_names", lambda: {"local": "서버실"})
    assert _phone()["box"] == "서버실"
    assert _phone(at=None)["box"] == "서버실"


@pytest.mark.parametrize("over, word, why", [
    ({"at": None, "cpu": None, "load": None, "temp": None, "mem": None, "disk": None, "cpu_hist": []}, "재는 중", "첫 값"),
    ({"at": TS - 31}, "못 읽음", "수집기 응답 없음")])
def test_phone_load_whole_box_failure(over, word, why):
    got = _phone(**over)
    assert got["fail"][0] == word and why in got["fail"][1]
    assert got["o"] == [] and set(got) == {"box", "fail", "o"}


def test_phone_load_without_a_core_count_fails_only_the_load():
    got = _phone(cores=None, mem={"used": 92, "total": 100, "free": 8})
    assert got["fail"] == ["못 읽음", "코어 수를 못 읽었다"]
    assert set(got) == {"box", "fail", "o"} and got["o"] == [["mem", "메모리", "92%", "warn"]]
    assert _phone(load=None)["fail"] == ["못 읽음", "이번 표본에서 못 읽었다"]


def _disk(path, pct):
    return {"path": path, "pct": pct, "used": 1, "size": 2 * GB, "avail": GB}


def test_phone_load_other_troubles_are_ordered_by_severity():
    got = _phone(mem={"used": 92, "total": 100, "free": 8}, disk=[_disk("/data", 40), _disk("/", 96)])
    assert got["o"] == [["disk", "디스크 /", "96%", "stop"], ["mem", "메모리", "92%", "warn"]]


def test_phone_load_names_every_trouble_in_key_order():
    over = dict(cpu=95.2, temp={"now": 80.0, "high": 80.0}, mem={"used": 92, "total": 100, "free": 8}, disk=[_disk("/data", 87)])
    assert _phone(**over)["o"] == [["temp", "온도", "80°", "warn"], ["disk", "디스크 /data", "87%", "warn"],
                                   ["mem", "메모리", "92%", "warn"], ["cpu", "CPU", "95%", "warn"]]
    assert _phone(temp={"now": 91.0, "high": 80.0})["o"] == [["temp", "온도", "91°", "stop"]]


def test_phone_load_unread_values_go_last_and_measuring_is_left_out():
    got = _phone(mem=None, disk=None, cpu=None, temp={"now": 91.0, "high": 80.0})
    assert got["o"] == [["temp", "온도", "91°", "stop"], ["disk", "디스크", "못 읽음", "off"],
                        ["mem", "메모리", "못 읽음", "off"], ["cpu", "CPU", "못 읽음", "off"]]
    assert _phone(cpu=None, cpu_hist=[None], temp=None)["o"] == []        # 첫 표본의 사용률은 「재는 중」, 센서 없는 온도


def test_menu_counts_carries_the_load(monkeypatch):
    monkeypatch.setattr(boxstat, "SAMPLER", Box(at=time.time(), cores=24, load=(51.6, 38.4, 29.3)))   # 라우트는 지금 시각으로 낡음을 잰다
    with helpers.LiveConsole() as c:
        got = json.loads(c.get(mc.PATH)[1])
    assert got["load"]["lv"] == "warn" and got["load"]["l"] == [51.6, 38.4, 29.3] and "s" in got


@pytest.mark.parametrize("who", [{relayproto.H_TICKET: "0123456789abcdef" * 2},
                                 {relayproto.H_TICKET: "0123456789abcdef" * 2, relayproto.H_GUEST: "1"},
                                 {relayproto.H_GUEST: "1"}], ids=["표", "손님의 표", "표 없는 손님"])
def test_menu_counts_has_no_load_over_a_ticket(relay_srv, monkeypatch, who):
    """링크 표면에는 `load` 열쇠 자체가 없다 — 표로 온 요청이 `/menu-counts` 에 닿지 못하면 그것도 같다."""
    monkeypatch.setattr(boxstat, "SAMPLER", Box(cores=24))
    code, _headers, body = helpers.relay_request(relay_srv, "GET", mc.PATH, who)
    assert b'"load"' not in body, code


# ── 통화 칸(이슈 #20871) ──────────────────────────────────────────────────────

def test_call_cell_of_an_idea_call_has_no_number(monkeypatch):
    """아이디어 통화의 `iid` 0 은 이슈 번호가 아니다(이슈 #20896). 끝낸 뒤 10초에는 「통화 중」이라고 안 한다."""
    import calldoor
    said = [{"call": "c", "iid": 0, "idea": True, "device": "폰", "secs": 3, "state": "listen"}]
    monkeypatch.setattr(calldoor, "now", lambda: (200, said[0]))
    cell = line()["call"]
    assert 'href="/thoughts/call"' in cell and "폰에서 아이디어 통화 중" in cell and "#0" not in cell and "/issues" not in cell
    said[0]["left"] = 0
    cell = line()["call"]
    assert "폰에서 통화를 끝냈다" in cell and "통화 중" not in cell and "#0" not in cell


def test_call_cell_shows_a_call_held_elsewhere(monkeypatch):
    """다른 기기의 통화는 `GET /call/now` 와 같은 값으로 줄 끝 칸에 선다. 조수면 번호 없이 「조수와」, 통화가 없으면 칸도 없다.
    이 창이 쥔 통화는 `web/callbar.js` 가 그린다."""
    import calldoor
    said = [{"call": "c", "iid": 20870, "device": "폰", "secs": 3, "state": "listen"}]
    monkeypatch.setattr(calldoor, "now", lambda: (200, said[0]))
    got = line()
    assert list(got) == [*KEYS, "call"]
    assert 'href="/issues/20870/talk"' in got["call"] and "폰에서 통화 중 · #20870" in got["call"]
    said[0] = {**said[0], "device": "데스크톱", "sec": True}
    cell = line()["call"]
    assert "데스크톱에서 조수와 통화 중" in cell and "#20870<" not in cell
    said[0] = {}
    assert list(line()) == KEYS
    monkeypatch.setattr(calldoor, "now", lambda: (404, {"error": "off"}))
    assert list(line()) == KEYS
