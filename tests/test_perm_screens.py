"""권한 요청이 지금·이슈·할 일·세션 화면에 서는 모양(이슈 #20020 구현 4).

지키는 것: subagent 의 요청(등록부 `busy`, 부모 기록에 열린 도구 없음)도 「권한 요청」이고 승인 화면으로 바로 간다 · 등록부만 아는
요청은 「권한 요청」이되 동작은 「열기」다 · 권한 요청이 열린 결정보다 앞이고 결정 수는 남는다 · 닫히거나 맥박이 끊긴 요청은 내려간다 ·
질문 카드는 그대로다 · 이 화면들에 승인 단추는 없다."""
import datetime as dt
import json
import os

import pytest
from helpers import write_session
from transcript_data import answer, lines, tool_use

import claude_run
import flow
import flow_view
import issues
import next_action as na
import next_view
import now_list
import permask
import sessguard
import sessionlist as sl
import todos
import tracker
import transcript

SID = "aaaaaaaa-1111-4222-8333-444444444444"
BG = SID[:8]
CMD = 'grep -rn "seen_at" --include=*.py /srv/app | head -50'
KEY = "KEYKEYKEYKEYKEYKEYKEY"
NOW = dt.datetime(2026, 12, 7, 15, 0, 0)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _at(sec):
    return (NOW - dt.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%S")


def _z(sec):
    return (NOW - dt.timedelta(hours=9, seconds=sec)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _session(conn, monkeypatch, *, status="busy", waiting_for="", rows=None, job=None, status_sec=180):
    """진행 이슈 하나와 산 세션 하나. 기본은 subagent 를 기다리는 세션이다 — 등록부 `busy`, 부모 기록은 assistant 글로 끝난다."""
    iid = tracker.create(conn, "권한 이슈", size="M", state="doing")
    conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin, attached_at)"
                 " VALUES (?,?,?,?,?,'launch','')", (iid, f"i{iid}", SID, _at(3600), BG))
    conn.commit()
    at = int((NOW - dt.timedelta(seconds=status_sec)).replace(tzinfo=sl.KST).timestamp() * 1000)
    write_session(os.environ["WATCHDOG_CLAUDE_SESSIONS"], SID, status=status, waiting_for=waiting_for, status_at=at)
    monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)
    d = os.path.join(os.environ["WATCHDOG_CLAUDE_PROJECTS"], "-x")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{SID}.jsonl"), "w", encoding="utf-8") as f:
        f.write(lines(rows or [answer("subagent 를 띄웠다", ts=_z(600))]))
    j = os.path.join(claude_run.JOBS_DIR, BG)
    os.makedirs(j, exist_ok=True)
    with open(os.path.join(j, "state.json"), "w", encoding="utf-8") as f:
        json.dump(job or {"state": "working", "tempo": "active"}, f)
    return iid


def _ask(conn, *, age=180, seen=2, state="pending", can_answer=0, tool="Bash", cmd=CMD, inp=None, url="", answered=None, key="h",
         reason=""):
    """요청 행과 첫 알림 원장 행 하나 → 요청 id. `seen` 초 전에 훅이 물었다."""
    cur = conn.execute(
        "INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, session_name, agent_type, tool_name, tool_input,"
        " command, state, can_answer, seen_at, answered_at, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (key, _at(age), "2026-12-10T15:00:00", SID, "s", "general-purpose", tool, json.dumps(inp or {"command": cmd}), cmd, state,
         can_answer, _at(seen) if seen is not None else None, answered, reason))
    conn.execute("INSERT INTO notification(at, kind, title, url, dedup) VALUES (?,'perm_ask','t',?,?)",
                 (_at(age), url or f"https://c/perm/{KEY}", f"perm_ask:{cur.lastrowid}"))
    conn.commit()
    return cur.lastrowid


def _srow(now=NOW):
    (rows, _n, _h), _s = sl._assembled(False, now)
    return next(r for r in rows if r["sid"] == SID)


def _flow_row(conn, iid, now=NOW):
    return flow.one(conn, iid, now=now)


# ── 판정 ──

def test_subagent_request_reads_as_permission_request(conn, monkeypatch):
    """이 이슈의 발단 — 등록부는 `busy`, 부모 기록엔 열린 도구가 없고, 승인 화면이 답을 기다린다."""
    iid = _session(conn, monkeypatch)
    assert _srow()["kind"] == "working"
    _ask(conn)
    s = _srow()
    assert (s["group"], s["kind"], s["wait_min"], s["status"]) == ("wait", "perm", 3, "권한 요청 · 답 기다림 3분")
    assert s["perm"]["path"] == f"/perm/{KEY}" and s["perm"]["line"] == CMD
    r = _flow_row(conn, iid)
    assert (r["bucket"], r["kind"], r["now"]) == ("me", "perm", "ask") and r["status"].endswith("권한 요청 3분")
    assert (r["action"]["kind"], r["action"]["label"], r["action"]["href"]) == ("perm", "승인 화면", f"/perm/{KEY}")


def test_registry_alone_says_permission_request_but_only_opens_the_session(conn, monkeypatch):
    """훅이 안 듣는 subagent 창 — 등록부가 `permission prompt` 를 기다린다고 한다. 주소가 없으니 동작은 「열기」다."""
    iid = _session(conn, monkeypatch, status="waiting", waiting_for="permission prompt", job={"state": "blocked", "tempo": "blocked"},
                   status_sec=240)
    s = _srow()
    assert (s["kind"], s["wait_min"], s["perm"]) == ("perm", 4, None)
    r = _flow_row(conn, iid)
    html = flow_view.action(r, token="t")
    assert r["action"]["kind"] == "reply" and r["now"] == "ask" and "열기" in html and "/perm/" not in html


def test_block_waiting_for_comes_after_the_card():
    kw = dict(live=True, state="blocked", asked=True)
    say = [answer("물음 아님")]
    assert transcript.block(say, status="waiting", waiting_for="permission prompt", **kw) == "perm"
    assert transcript.block(say, status="waiting", waiting_for="", **kw) == "ask"
    assert transcript.block(say, status="busy", waiting_for="permission prompt", **kw) == "busy"      # 낡은 까닭 글
    card = [tool_use("AskUserQuestion", "q", {"questions": []})]
    assert transcript.block(card, status="waiting", waiting_for="permission prompt", **kw) == "card"


def test_registry_rows_carry_waiting_for(monkeypatch):
    write_session(os.environ["WATCHDOG_CLAUDE_SESSIONS"], SID, status="waiting", waiting_for="permission prompt")
    monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)
    assert [r["waiting_for"] for r in sessguard.registry_rows()] == ["permission prompt"]


def test_permission_request_outranks_an_open_decision_and_keeps_its_count(conn, monkeypatch):
    iid = _session(conn, monkeypatch)
    did = tracker.add_decision(conn, iid, title="무엇으로 할까", body="b", options=["가", "나"])
    conn.execute("UPDATE issue_decision SET created=? WHERE id=?", (_at(1200), did))
    conn.commit()
    assert _srow()["kind"] == "decision"
    _ask(conn)
    r = _flow_row(conn, iid)
    assert r["action"]["kind"] == "perm" and r["decisions"] == 1 and r["action"]["dec_iid"] == iid
    d = na.decide([na.ask_hit(conn, r, NOW)])
    assert (d["hit"]["word"], d["hit"]["wait_min"], d["also"]) == ("권한 요청", 3, ["결정 1건"])
    html = now_list.row_html(d, {}, token="t")
    assert "결정 1건" in html and f'href="/issues/{iid}#idec"' in html and f'href="/perm/{KEY}"' in html


@pytest.mark.parametrize("kw", [{"seen": 61}, {"state": "expired", "reason": permask.DENIED_REASON, "answered": _at(60)},
                                {"state": "deny", "answered": _at(1)}, {"state": "allow", "answered": _at(1)}])
def test_a_request_nobody_waits_for_falls_off(conn, monkeypatch, kw):
    iid = _session(conn, monkeypatch)
    _ask(conn, **kw)
    assert _srow()["kind"] == "working" and _flow_row(conn, iid)["bucket"] == "run"


def test_a_dead_request_stays_only_while_the_registry_waits(conn, monkeypatch):
    iid = _session(conn, monkeypatch, status="waiting", waiting_for="permission prompt", status_sec=170)
    _ask(conn, seen=61)
    r = _flow_row(conn, iid)
    assert r["kind"] == "perm" and r["action"]["kind"] == "reply"


def test_the_answer_wins_over_a_registry_that_is_still_late(conn, monkeypatch):
    """본 세션의 요청 — 승인한 순간 등록부는 아직 `waiting` 이다(훅이 3초마다 묻는다). 그 사이에 만든 행과 캐시에 남은 행은 내려가고,
    답한 지 한참 뒤에도 등록부가 기다린다고 하면 그 말을 따른다."""
    _session(conn, monkeypatch, status="waiting", waiting_for="permission prompt",
             rows=[tool_use("Bash", "b", {"command": CMD}, ts=_z(180))], job={"state": "working", "tempo": "blocked"})
    _ask(conn, state="allow", answered=_at(1))
    assert (_srow()["group"], _srow()["kind"]) == ("work", "working")
    conn.execute("UPDATE perm_ask SET answered_at=?", (_at(30),))
    conn.commit()
    assert _srow()["kind"] == "perm"


def test_open_requests_are_put_on_rows_outside_the_list_cache(conn, monkeypatch):
    """10초 캐시에 든 행에도 그 자리에서 입고 벗는다 — 조각이 다시 받았는데 옛 상태가 서면 안 된다."""
    _session(conn, monkeypatch)
    (rows, _n, _h), _s = sl._assembled_base(False, NOW)
    cached = json.loads(json.dumps(rows))
    monkeypatch.setattr(sl, "_assembled_base", lambda more, now, wait=True: ((cached, [], 0), ""))
    assert _srow()["kind"] == "working"
    rid = _ask(conn)
    assert _srow()["kind"] == "perm"
    permask.close_terminal(conn, rid, "denied", now=NOW)
    assert _srow()["kind"] == "working"


def test_perm_ask_is_read_once_per_collect(conn, monkeypatch):
    _session(conn, monkeypatch)
    _ask(conn)
    calls = []
    real = permask.open_by_sid
    monkeypatch.setattr(permask, "open_by_sid", lambda *a, **k: calls.append(1) or real(*a, **k))
    _srow()
    assert len(calls) == 1


def test_question_card_is_unchanged(conn, monkeypatch):
    q = {"questions": [{"header": "h", "question": "어느 쪽?", "options": [{"label": "가"}, {"label": "나"}]}]}
    iid = _session(conn, monkeypatch, status="waiting", rows=[tool_use("AskUserQuestion", "q", q, ts=_z(60))])
    _ask(conn, can_answer=1, tool="AskUserQuestion", cmd="", inp=q, seen=None, url=f"https://c/issues/{iid}/talk#s-{BG}")
    r = _flow_row(conn, iid)
    assert (r["kind"], r["action"]["kind"], (r["session"] or {}).get("perm")) == ("card", "reply", None)
    _ask(conn, key="h2")                                     # 카드가 열린 세션의 subagent 요청 — 카드가 먼저다
    assert _flow_row(conn, iid)["kind"] == "card"


def test_issueless_session_goes_to_the_approval_page(conn, monkeypatch):
    _session(conn, monkeypatch)
    conn.execute("DELETE FROM issue_session")
    conn.commit()
    _ask(conn)
    r = next(x for x in flow.rows(**{k: v for k, v in flow.collect(conn, now=NOW).items() if k not in ("notes", "stale")})
             if x["free"])
    assert r["action"]["kind"] == "perm" and f'href="/perm/{KEY}"' in flow_view.action(r, token="t")


# ── 화면 ──

def test_every_screen_links_to_the_approval_page_and_none_approves(conn, monkeypatch):
    iid = _session(conn, monkeypatch)
    _ask(conn)
    now_html = now_list.render(now_list.gather(conn, now=NOW), token="t")
    flow_html = flow_view.action(_flow_row(conn, iid), token="t")
    monkeypatch.setattr(sl, "list_state", lambda note: "ok")
    head = next_view.render_line_for(conn, iid, token="t", now=NOW)
    todo = todos.render_fragment("t", part="top", now=NOW)
    for name, html in (("지금", now_html), ("이슈 목록", flow_html), ("이슈 상세", head), ("할 일", todo)):
        assert f'href="/perm/{KEY}"' in html and "승인 화면" in html, name
        assert "/answer" not in html and "권한 창" not in html, name
    for name, html in (("지금", now_html), ("이슈 상세", head), ("할 일", todo)):
        assert "권한 요청" in html and "3분" in html and "grep -rn" in html, name
    assert "권한 요청이 답을 기다린다 · 3분째" in head


def test_approval_links_carry_the_console_prefix(conn, monkeypatch):
    import config
    iid = _session(conn, monkeypatch)
    _ask(conn)
    r = _flow_row(conn, iid)
    d = na.decide([na.ask_hit(conn, r, NOW)])
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    want = f'href="/watchdog/perm/{KEY}"'
    assert want in flow_view.action(r, token="t") and want in now_list.row_html(d, {}, token="t")
    assert want in next_view._main_action(d, token="t")[0]


def test_sessions_page_row_opens_with_the_command_and_the_link(conn, monkeypatch):
    _session(conn, monkeypatch)
    _ask(conn)
    html = sl.render_steps_fragment({"s": [BG]}, token="t", now=NOW)
    assert f'href="/perm/{KEY}"' in html and "승인 화면" in html and "grep -rn" in html


def test_issue_list_and_detail_pills_say_permission_request(conn, monkeypatch):
    iid = _session(conn, monkeypatch)
    _ask(conn)
    monkeypatch.setattr(permask, "_now", lambda: NOW)
    assert issues._live_by_issue(conn, {BG: {"state": "working", "sid": SID}}) == {iid: "perm"}
    reg = issues.with_perm_asks(conn, sessguard.registry_rows())
    row = tracker.sessions_for(conn, iid)[0]
    assert "권한 요청" in issues._session_row(iid, "t", row, {}, "x", reg=reg)
    conn.execute("UPDATE perm_ask SET seen_at=?", (_at(61),))
    conn.commit()
    assert issues._live_by_issue(conn, {BG: {"state": "working", "sid": SID}}) == {iid: "working"}


def test_a_design_round_stuck_on_a_request_is_not_design_done(conn, monkeypatch):
    iid = _session(conn, monkeypatch)
    _ask(conn)
    got = {"issue": tracker.get(conn, iid), "sess": "ok", "next": na.decide([na.ask_hit(conn, _flow_row(conn, iid), NOW)])}
    ctx = dict(next_view._blank_ctx(got), live={"design": True, "idle": True})
    assert next_view._branch(ctx, got) == "other"


def test_one_line_cuts_long_commands_and_names_other_tools():
    row = {"command": "echo  a\n" + "b" * 300, "tool_name": "Bash", "tool_input": "{}"}
    got = permask.one_line(row)
    assert got.startswith("echo a b") and got.endswith("…") and len(got) == permask.BODY_HEAD + 1
    assert permask.one_line({"command": "", "tool_name": "Write", "tool_input": '{"file_path": "/a/b.py"}'}) == "Write /a/b.py"
    assert permask.one_line({"command": "", "tool_name": "Write", "tool_input": "{잘림"}) == "Write"
