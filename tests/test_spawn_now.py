"""판 밖 발견 즉시 발사 `issue-new --now`(이슈 #768).

spec `specs/2026-09-25-spawn-now-design.md`. 라이브 DB·발행·ssh 는
`tests/conftest.py` 의 autouse 가 막는다 — 이 파일은 따로 막지 않는다."""
import ast
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import console
import issues
import notifications
import notify
import tracker
from helpers import module_sources

SPAWN = "판밖발사"
ASKED = "요청발사"
SLOT = "wait:slot"


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


# ── 태그 상수 · 승계 ──────────────────────────────────────────────────

def test_tag_names():
    assert issues.SPAWN_TAG == SPAWN
    assert tracker.WAIT_SLOT_TAG == SLOT
    assert SLOT in issues.WAIT_TAGS


def test_chain_inheritance_drops_spawn_and_slot():
    """사슬 승계(인계 후속·분할)는 판 밖 발사 표식도 대기 표식도 안 물려준다
    — 물려받으면 사람이 나중에 띄운 후속 세션이 재귀 금지에 걸리고 상한에 섞인다."""
    assert issues._strip_wait(f"a,{SPAWN},{SLOT},b") == "a,b"
    assert issues._strip_wait("a,wait:push,b") == "a,b"


def test_is_spawned_reads_the_whole_tag():
    assert issues._is_spawned({"tags": f"x,{SPAWN}"}) is True
    assert issues._is_spawned({"tags": "x"}) is False
    assert issues._is_spawned({"tags": ""}) is False
    assert issues._is_spawned({"tags": None}) is False
    assert issues._is_spawned({"tags": f"{SPAWN}2"}) is False   # 부분 문자열이 아니다


def test_followup_form_child_does_not_inherit_spawn_or_slot(conn):
    """상세 화면 「후속」 폼(handle_followup)으로 만든 자식이 두 표식을 물려받으면
    사람이 만든 후속이 다음 tick 에 사람 판정 없이 뜬다(resume_on_slot 이 두
    태그로 고른다). 일반 태그는 그대로 승계한다."""
    parent = tracker.create(conn, "대기 중인 판 밖 발사", size="S",
                            tags=f"관제소,{SPAWN},{SLOT}")
    code, _body, loc = issues.handle_followup(
        parent, {"title": ["잔여"], "token": ["t"]})
    assert code == 200
    kid = int(loc.rsplit("/", 1)[1])
    assert _tags(conn, kid) == ["관제소"]


def test_done_transition_drops_wait_slot_but_keeps_spawn(conn):
    """완료 전이는 대기 표식만 뗀다 — 판 밖 발사 표식은 이력으로 남는다."""
    iid = tracker.create(conn, "닫는다", size="S", tags=f"{SPAWN},{SLOT}")
    assert tracker.update(conn, iid, state="done")
    assert _tags(conn, iid) == [SPAWN]


# ── 프롬프트 꼬리 ─────────────────────────────────────────────────────

RULE = "--size S --body-file <본문.md> --now"
FORBID = "이 세션은 `issue-new --now` 로 떴다"


@pytest.mark.parametrize("kw", [dict(next_pan=9), dict(scope="- 안: x"), dict()],
                         ids=["next_pan", "scope", "default"])
def test_do_tail_carries_the_spawn_rule_in_all_three_branches(kw):
    t = issues.followup_block(7, 70, True, **kw)
    assert RULE in t and FORBID not in t
    assert "묻지 말고 등록과 발사를 한 번에" in t and "발사한 번호는 종료 보고에 적어라" in t


@pytest.mark.parametrize("kw", [dict(perm_mode="plan"), dict(mode="design"),
                                dict(mode="probe")],
                         ids=["plan", "design", "probe"])
def test_probe_and_design_tails_have_no_spawn_rule(kw):
    """조사·설계 꼬리는 이미 「후속 이슈도 등록하지 마라」라 싣지 않는다."""
    t = issues.followup_block(7, 70, False, **kw)
    assert RULE not in t and FORBID not in t
    assert "--now" not in t


@pytest.mark.parametrize("kw", [dict(next_pan=9), dict(scope="- 안: x"), dict()],
                         ids=["next_pan", "scope", "default"])
def test_spawned_session_tail_forbids_now(kw):
    t = issues.followup_block(7, 70, False, spawned=True, **kw)
    assert FORBID in t and RULE not in t
    assert "등록만 남긴다" in t


def test_rule_paragraph_sits_between_handover_and_the_common_tail():
    """자기 절 자리 — 인계·멈출 때·결정 묻기 절 뒤, 예산 절 앞(이슈 #1674 제목 꼴)."""
    t = issues.followup_block(7, 70, False)
    assert (t.index("issue-wait-decision 7") < t.index("## 사람에게 물을 때") < t.index("## 판 밖 발견\n")
            < t.index(RULE) < t.index("## 예산"))


def test_auto_launch_prompt_marks_a_spawned_issue(conn, _isolate_dispatch_run_claude):
    """`_auto_launch` 는 발사 직전에 다시 읽은 행의 태그로 꼬리를 고른다."""
    iid = tracker.create(conn, "판 밖", size="S", tags=SPAWN)
    line = issues._auto_launch(conn, iid, {}, auto_next=False)
    assert line.startswith("launched"), line
    prompt = _isolate_dispatch_run_claude[-1][0][0]
    assert FORBID in prompt and RULE not in prompt


def test_auto_launch_prompt_for_a_plain_issue_carries_the_rule(
        conn, _isolate_dispatch_run_claude):
    iid = tracker.create(conn, "보통", size="M")
    line = issues._auto_launch(conn, iid, {}, auto_next=False)
    assert line.startswith("launched"), line
    prompt = _isolate_dispatch_run_claude[-1][0][0]
    assert RULE in prompt and FORBID not in prompt


def test_manual_launch_passes_spawned_from_the_issue_tags(conn, monkeypatch):
    """수동 발사(이슈 상세 사람 발사 폼)도 같은 태그로 꼬리를 고른다 — 사람이 판 밖 발사 이슈를
    다시 띄워도 그 세션은 --now 를 쓰지 않는다(서버 재귀 금지와 같은 선)."""
    iid = tracker.create(conn, "판 밖", size="S", tags=SPAWN)
    seen = {}
    real = issues.followup_block

    def spy(*a, **kw):
        seen.update(kw)
        return real(*a, **kw)
    monkeypatch.setattr(issues, "followup_block", spy)
    issues.handle_session_launch(iid, {"pf_force": ["1"]})
    assert seen.get("spawned") is True


# ── 서버 게이트(handle_spawn_api) ─────────────────────────────────────

SID = "cafe0001"


def _new(conn, title="판 밖 발견", size="S", sid=SID, **kw):
    """`bin/issue-new` 가 방금 등록한 이슈 — 출처 세션이 sid 다.

    `create(src=(…, ""))` 로 주지 않고 스레드에 심는다 — 빈 세션 칸은
    `_src_value` 가 스레드에 남은 값으로 채우는데, conftest 에 그 값을 지우는
    autouse 가 없어 앞 테스트의 `set_src` 가 새어 들어온다. `session=""` 를
    명시하면 지워진다(`tracker.set_src` 독스트링)."""
    tracker.set_src("cli", "issue-new", sid)
    try:
        return tracker.create(conn, title, size=size, **kw)
    finally:
        tracker.clear_src()


def _origin(conn, sid=SID):
    """발견 세션이 발사된 이슈 — 부모 옵션은 판 밖 발사와 다르게 둔다."""
    pid = tracker.create(conn, "발견처", size="M")
    tracker.add_session(conn, pid, "t", bg_id=sid, model="sonnet",
                        effort="low", ctx_max=25)
    return pid


def _logs(conn, iid):
    return [r["text"] for r in conn.execute(
        "SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]


@pytest.fixture()
def sent(monkeypatch):
    """알림 대역 — (종류, 제목, 키워드) 를 모은다."""
    got = []
    monkeypatch.setattr(issues.notify, "emit",
                        lambda kind, title, **kw: got.append((kind, title, kw))
                        or True)
    return got


@pytest.fixture()
def live(monkeypatch):
    """살아 있는 세션 조회 대역 — `live["agents"]` 에 {bg_id: 행} 을 넣는다.
    None 을 넣으면 조회 실패다."""
    box = {"agents": {}}
    monkeypatch.setattr(issues, "_launch_agents", lambda: box["agents"])
    return box


def _running(conn, live, n, state="working"):
    """살아 있는(또는 state 의) 판 밖 발사 세션 n 개를 세운다."""
    agents = {}
    for i in range(n):
        other = tracker.create(conn, f"도는 판 밖 발사 {i}", size="S",
                               tags=SPAWN, state="doing")
        bg = f"bbbb{i:04d}"
        tracker.add_session(conn, other, "t", bg_id=bg)
        agents[bg] = {"id": bg, "state": state, "pid": "1"}
    live["agents"] = agents


def test_spawn_is_a_known_demand_kind():
    assert "spawn" in notify.KINDS and "spawn" not in notify.NOTICE_KINDS
    assert notifications.KIND_LABEL["spawn"] == "바로 띄움"


def test_launch_uses_the_fixed_spawn_options_not_the_parent_ones(
        conn, live, sent, _isolate_dispatch_run_claude):
    _origin(conn)
    iid = _new(conn)
    code, text = issues.handle_spawn_api(iid, SID)
    assert code == 200 and text == "launched · deadbeef (판 밖 즉시 발사)", text
    args, kw = _isolate_dispatch_run_claude[-1]
    assert (kw["model"], kw["effort"], kw["skip_perms"]) == ("opus", "medium", True)
    assert "사용량이 40% 를" in args[0]
    # 최종 리뷰 FR-I2 — 태그가 발사(_spawn_fire → _auto_launch) 전에 붙어야
    # 다시 읽은 행이 판 밖 발사 세션 금지 줄을 싣는다(끝까지 확인).
    assert FORBID in args[0] and RULE not in args[0]
    s = tracker.sessions_for(conn, iid)[0]
    assert (s["model"], s["effort"], s["ctx_max"], s["auto_next"],
            s["skip_perms"], s["notify"]) == ("opus", "medium", 40, 0, 1, 1)
    row = tracker.get(conn, iid)
    assert SPAWN in _tags(conn, iid) and row["owner"] == ""
    assert row["state"] == "doing"


def test_settings_change_the_launch(conn, live, sent, _isolate_dispatch_run_claude):
    tracker.setting_set(conn, "launch.spawn_model", "sonnet")
    tracker.setting_set(conn, "launch.spawn_ctx_max", "60")
    _origin(conn)                                   # 세션이 일하던 이슈가 있어야 세션이 찾은 것이다
    iid = _new(conn)
    issues.handle_spawn_api(iid, SID)
    args, kw = _isolate_dispatch_run_claude[-1]
    assert kw["model"] == "sonnet" and "사용량이 60% 를" in args[0]


def test_logs_both_issues_and_notifies_once(conn, live, sent):
    pid = _origin(conn)
    iid = _new(conn, title="널 체크 누락")
    issues.handle_spawn_api(iid, SID)
    assert any(l.startswith("[판 밖 발사] launched · deadbeef")
               and l.endswith(f"· 발견처 #{pid}") for l in _logs(conn, iid))
    assert any(l.startswith(f"[판 밖 발사] #{iid} 널 체크 누락 — launched")
               for l in _logs(conn, pid))
    spawn = [s for s in sent if s[0] == "spawn"]
    assert len(spawn) == 1
    _kind, title, kw = spawn[0]
    assert title == f"🚀 판 밖 발사 #{iid} 널 체크 누락"
    assert kw["body"] == f"발견처 #{pid} · opus·medium·40%"
    assert kw["dedup"] == f"spawn-{iid}" and kw["issue_id"] == iid
    assert kw["url"].endswith(f"/issues/{iid}")


def test_origin_prefers_the_launch_row_then_the_latest_attached(conn):
    assert issues._spawn_origin(conn, "") is None
    assert issues._spawn_origin(conn, "nobody00") is None
    a = tracker.create(conn, "붙인 것", size="M")
    tracker.attach_session(conn, a, "dddd0001", {}, origin="attach")
    b = tracker.create(conn, "나중에 붙인 것", size="M")
    tracker.attach_session(conn, b, "dddd0001", {}, origin="commit")
    assert issues._spawn_origin(conn, "dddd0001") == b
    c = tracker.create(conn, "발사된 것", size="M")
    tracker.add_session(conn, c, "t", bg_id="dddd0001")
    assert issues._spawn_origin(conn, "dddd0001") == c


def test_human_terminal_without_session_ids_may_spawn(conn, live, sent):
    """사람이 터미널에서 친 경우 — 등록·호출 세션이 둘 다 비었다. 발견처는 없고, 사람이 바란 일이라 값은
    세션 발사 기본값(모델 opus·effort 지정 안 함·컨텍스트 70%)이다(이슈 #20432)."""
    iid = _new(conn, sid="")
    code, text = issues.handle_spawn_api(iid, "")
    assert code == 200 and text.startswith("launched"), text
    assert not any("발견처" in l or "부탁받은 곳" in l for l in _logs(conn, iid))
    assert [s for s in sent if s[0] == "spawn"][0][2]["body"] == "opus·-·70%"


@pytest.mark.parametrize("kw, expect", [
    (dict(size="M"), "S 크기가 아니다"),
    (dict(state="doing"), "열린 이슈가 아니다"),
    (dict(sid="beef0002"), "등록한 세션의 호출이 아니다"),
    (dict(owner="me"), "담당이 정해진 이슈다"),
], ids=["size", "state", "other-session", "owner"])
def test_target_gate_refuses_and_changes_nothing(
        conn, live, sent, kw, expect, _isolate_dispatch_run_claude):
    iid = _new(conn, **kw)
    before = tracker.get(conn, iid)
    code, text = issues.handle_spawn_api(iid, SID)
    assert code == 409 and text.startswith("not-launched:") and expect in text
    assert text.endswith("아무것도 안 바꿨다")
    assert tracker.get(conn, iid) == before
    assert _logs(conn, iid) == [] and sent == []
    assert _isolate_dispatch_run_claude == []


def test_issue_with_a_session_is_refused(conn, live, sent):
    iid = _new(conn)
    tracker.add_session(conn, iid, "t", bg_id="aaaa1111")
    code, text = issues.handle_spawn_api(iid, SID)
    assert code == 409 and "이미 세션이 붙은 이슈다" in text


def test_missing_issue_is_404(conn, live):
    assert issues.handle_spawn_api(999999, SID) == (
        404, "not-launched: 없는 이슈다(#999999)")


def test_db_connect_failure_returns_500_and_says_registered(monkeypatch):
    """DB 연결 자체가 실패해도(sqlite3.Error) 등록은 이미 끝난 사실이다 —
    500 본문이 그걸 말해야 재시도하는 호출자가 중복 등록을 안 만든다
    (최종 리뷰 T4, 기존 fallback 경로에 그물이 없었다)."""
    def boom():
        raise sqlite3.Error("database is locked")
    monkeypatch.setattr(issues.tracker, "connect", boom)
    code, text = issues.handle_spawn_api(1, SID)
    assert code == 500
    assert "등록됐다" in text


def test_spawned_session_registers_but_never_launches(
        conn, live, sent, _isolate_dispatch_run_claude):
    mine = tracker.create(conn, "나는 판 밖 발사로 떴다", size="S", tags=SPAWN)
    tracker.add_session(conn, mine, "t", bg_id=SID)
    iid = _new(conn)
    code, text = issues.handle_spawn_api(iid, SID)
    assert (code, text) == (
        200, "not-launched: `--now` 로 뜬 세션은 다시 `--now` 로 띄우지 않는다 — 등록만 됐다")
    row = tracker.get(conn, iid)
    assert SPAWN not in _tags(conn, iid) and row["state"] == "open"
    assert _isolate_dispatch_run_claude == []
    assert [s for s in sent if s[0] == "spawn"] == []
    assert any(l.startswith(f"[판 밖 발사] #{iid}") and "not-launched" in l
               for l in _logs(conn, mine))


def test_recursion_guard_looks_at_attached_rows_too(conn, live, sent):
    """발견처는 발사 행을 먼저 보지만, 재귀 금지는 붙은 행 전부를 본다
    — 막는 쪽은 넓게 본다(spec §6.4 끝 문장)."""
    _origin(conn)                                   # 발사 행 — 판밖발사 아님
    spawned = tracker.create(conn, "붙인 판 밖 발사", size="S", tags=SPAWN)
    tracker.attach_session(conn, spawned, SID, {}, origin="attach")
    iid = _new(conn)
    assert issues.handle_spawn_api(iid, SID)[1].startswith("not-launched: `--now` 로 뜬")


def test_recursion_ban_wins_even_when_the_cap_is_also_full(
        conn, live, sent, _isolate_dispatch_run_claude):
    """재귀 금지가 동시 상한보다 먼저다(spec §6.2 게이트 순서, 최종 리뷰
    FR-I1) — 상한이 이미 찼어도 호출자가 판 밖 발사 세션이면 `wait:slot` 이
    아니라 재귀 금지 줄이 나가야 한다. 순서가 뒤집히면 판 밖 발사가 부른
    판 밖 발사가 대기 목록에 올라, 다음 tick 이 재귀 금지 없이 그걸 띄운다."""
    _running(conn, live, 2)
    mine = tracker.create(conn, "나는 판 밖 발사로 떴다", size="S", tags=SPAWN)
    tracker.add_session(conn, mine, "t", bg_id=SID)
    iid = _new(conn)
    code, text = issues.handle_spawn_api(iid, SID)
    assert (code, text) == (
        200, "not-launched: `--now` 로 뜬 세션은 다시 `--now` 로 띄우지 않는다 — 등록만 됐다")
    assert SLOT not in _tags(conn, iid)
    assert batch.resume_on_slot() == (0, "")
    assert _isolate_dispatch_run_claude == []


def test_cap_reached_marks_wait_slot_and_does_not_launch(
        conn, live, sent, _isolate_dispatch_run_claude):
    _running(conn, live, 2)
    pid = _origin(conn)
    iid = _new(conn)
    code, text = issues.handle_spawn_api(iid, SID)
    assert (code, text) == (
        200, "wait:slot — 바로 띄우기 동시 상한 2 — 자리가 나면 관제소가 띄운다")
    assert {SPAWN, SLOT} <= set(_tags(conn, iid))
    assert _isolate_dispatch_run_claude == [] and sent == []    # 대기는 안 알린다
    assert any(l.startswith(f"[판 밖 발사] #{iid}") and "wait:slot" in l
               for l in _logs(conn, pid))


def test_blocked_session_counts_as_alive(conn, live, sent):
    _running(conn, live, 2, state="blocked")
    iid = _new(conn)
    assert issues.handle_spawn_api(iid, SID)[1].startswith("wait:slot")


def test_dead_spawn_sessions_do_not_hold_the_cap(conn, live, sent):
    """죽은 세션이 남긴 doing 이 자리를 영원히 잠그면 안 된다."""
    _running(conn, live, 2, state="done")
    iid = _new(conn)
    assert issues.handle_spawn_api(iid, SID)[1].startswith("launched")


def test_sessions_that_ended_blocked_do_not_hold_the_cap(conn, live, sent):
    """막힌 채 끝난 세션은 목록에 `pid` 없이 blocked 로 남는다(이슈 #20150) — 자리를 차지하지 않는다."""
    _running(conn, live, 2, state="blocked")
    for a in live["agents"].values():
        a["pid"] = ""
    iid = _new(conn)
    assert issues.handle_spawn_api(iid, SID)[1].startswith("launched")


def test_agent_lookup_failure_does_not_block(conn, live, sent):
    """조회 실패(None)는 막지 않는다 — fail-open(spec §6.2-3·§11)."""
    _running(conn, live, 2)
    live["agents"] = None
    iid = _new(conn)
    assert issues.handle_spawn_api(iid, SID)[1].startswith("launched")


def test_cap_setting_is_read(conn, live, sent):
    tracker.setting_set(conn, "launch.spawn_cap", "3")
    _running(conn, live, 2)
    iid = _new(conn)
    assert issues.handle_spawn_api(iid, SID)[1].startswith("launched")


def test_launch_failure_logs_and_notifies_once(conn, live, sent, monkeypatch):
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda *a, **k: ("x", 1, "boom"))
    _origin(conn)
    iid = _new(conn, title="실패할 것")
    code, text = issues.handle_spawn_api(iid, SID)
    assert code == 200 and text.startswith("launch-failed: rc=1"), text
    assert any(l.startswith("[판 밖 발사 실패] launch-failed")
               for l in _logs(conn, iid))
    spawn = [s for s in sent if s[0] == "spawn"]
    assert len(spawn) == 1
    assert spawn[0][1] == f"⛔ 판 밖 발사 실패 #{iid} 실패할 것"
    assert spawn[0][2]["prio"] == 4 and spawn[0][2]["dedup"] == f"spawn-{iid}"


# ── 콘솔 라우트 ───────────────────────────────────────────────────────

def test_spawn_path_is_allowed_and_recognised():
    assert console.parse_issue_path("/issues/768/spawn") == (768, "spawn")
    assert console.is_spawn_call("/issues/768/spawn") is True
    assert console.is_spawn_call("/issues/768/attach") is False
    assert console.is_spawn_call("/issues/spawn") is False


def _post(monkeypatch, path, **headers):
    """소켓 없이 `do_POST` 를 태운다 — 응답은 `_send_plain`·`_send` 대역이 받는다."""
    h = console.Handler.__new__(console.Handler)
    h.headers = headers
    h.path = path
    out = {}
    h._send_plain = lambda code, body: out.update(code=code, body=body)
    h._send = lambda code, body: out.update(code=code, html=body)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    h.do_POST()
    return out


def test_route_passes_the_caller_session_and_answers_in_plain(monkeypatch):
    got, inval = [], []
    monkeypatch.setattr(console.issues, "handle_spawn_api",
                        lambda iid, sid: got.append((iid, sid))
                        or (200, "launched · deadbeef (판 밖 즉시 발사)"))
    monkeypatch.setattr(console, "invalidate_agents", lambda: inval.append(1))
    out = _post(monkeypatch, "/issues/768/spawn", **{
        "X-Watchdog-Token": "tok", "X-Watchdog-Src": "cli:issue-new",
        "X-Watchdog-Session": "cafe0001"})
    assert got == [(768, "cafe0001")]
    assert out == {"code": 200, "body": "launched · deadbeef (판 밖 즉시 발사)"}
    assert inval == [1]          # 떴을 수 있다 — 캐시가 새 세션을 가리면 안 된다


def test_route_without_session_header_passes_an_empty_caller(monkeypatch):
    got = []
    monkeypatch.setattr(console.issues, "handle_spawn_api",
                        lambda iid, sid: got.append((iid, sid)) or (200, "x"))
    monkeypatch.setattr(console, "invalidate_agents", lambda: None)
    _post(monkeypatch, "/issues/5/spawn", **{"X-Watchdog-Token": "tok"})
    assert got == [(5, "")]


def test_route_refuses_a_bad_token_in_plain(monkeypatch):
    got = []
    monkeypatch.setattr(console.issues, "handle_spawn_api",
                        lambda *a: got.append(a) or (200, ""))
    out = _post(monkeypatch, "/issues/768/spawn", **{"X-Watchdog-Token": "nope"})
    assert out == {"code": 403, "body": "토큰 불일치"} and got == []


# ── 대기 재개(resume_on_slot) ─────────────────────────────────────────

def _waiting(conn, title="대기", **kw):
    """상한에 걸려 기다리는 판 밖 발사 — 등록 세션은 SID."""
    return _new(conn, title=title, tags=f"{SPAWN},{SLOT}", **kw)


def _later(days):
    return (datetime.date.fromisoformat(tracker.today_str())
            + datetime.timedelta(days=days)).isoformat()


def test_slot_waiters_pick_only_untouched_open_issues_with_both_tags(conn):
    a = _waiting(conn, title="후보")
    _new(conn, title="표식 하나", tags=SPAWN)
    _new(conn, title="표식 하나 2", tags=SLOT)
    _waiting(conn, title="보류", state="hold")
    with_sess = _waiting(conn, title="세션 붙음")
    tracker.add_session(conn, with_sess, "t", bg_id="cccc0001")
    archived = _waiting(conn, title="보관")
    assert tracker.archive(conn, archived, _later(30))
    b = _waiting(conn, title="후보 2")
    assert [r["id"] for r in batch.slot_waiters(conn)] == [a, b]


def test_slot_waiters_excludes_an_issue_with_an_owner_verdict(
        conn, live, sent, _isolate_dispatch_run_claude):
    """사람이 판정 칸에서 담당을 확정한 이슈는 기계가 다시 안 띄운다
    (컨트롤러 룰링 F1a) — 병합(`tracker.merge_register` 가 태그를 합집합
    한다)·분할(크기를 바꾸며 태그는 남긴다)·수동 태그 편집이 두 표식을
    담당 있는 이슈에 남길 수 있어, 태그만 보면 그 판정을 건너뛴다."""
    owned = _waiting(conn, title="담당 있음", owner="me")
    assert batch.slot_waiters(conn) == []
    assert batch.resume_on_slot() == (0, "")
    assert (tracker.sessions_for(conn, owned) == []
            and _isolate_dispatch_run_claude == [])


def test_slot_waiters_excludes_a_non_s_size(conn):
    """병합·분할이 비 S 이슈에 두 표식을 남길 수 있다(컨트롤러 룰링 F1a)."""
    _waiting(conn, title="M 크기", size="M")
    assert batch.slot_waiters(conn) == []


def test_resume_fills_only_the_free_slots_in_id_order(
        conn, live, sent, _isolate_dispatch_run_claude):
    _running(conn, live, 1)                    # 상한 2 − 도는 1 = 빈 자리 1
    first = _waiting(conn, title="먼저")
    second = _waiting(conn, title="나중")
    n, summary = batch.resume_on_slot()
    assert n == 1 and summary.startswith(f"#{first} launched · deadbeef"), summary
    assert "판 밖 발사 재개" in summary
    assert SLOT not in _tags(conn, first) and SPAWN in _tags(conn, first)
    assert SLOT in _tags(conn, second)
    s = tracker.sessions_for(conn, first)[0]
    assert (s["model"], s["effort"], s["ctx_max"]) == ("opus", "medium", 40)
    assert [k for k, _t, _kw in sent] == ["spawn"]
    # 최종 리뷰 FR-I2 — 대기 재개 경로도 태그를 먼저 달고 나서 띄운다.
    prompt = _isolate_dispatch_run_claude[-1][0][0]
    assert FORBID in prompt and RULE not in prompt


def test_resume_does_nothing_when_full(conn, live, sent):
    _running(conn, live, 2)
    w = _waiting(conn)
    assert batch.resume_on_slot() == (0, "")
    assert SLOT in _tags(conn, w) and sent == []


def test_resume_skips_the_agents_lookup_when_there_are_no_waiters(
        conn, monkeypatch):
    """대기가 없으면 `claude agents --json` 조회 자체를 안 한다(최종 리뷰
    FR-M8) — idle tick 마다 그 조회를 부르는 비용을 아낀다. `slot_waiters`
    를 먼저 보고, 비었으면 상한 계산으로 안 간다."""
    def boom():
        raise AssertionError("대기가 없는데 agents 조회를 불렀다")
    monkeypatch.setattr(issues, "_launch_agents", boom)
    assert batch.resume_on_slot() == (0, "")


def test_resume_respects_the_cap_setting(conn, live, sent):
    tracker.setting_set(conn, "launch.spawn_cap", "3")
    _running(conn, live, 2)
    _waiting(conn)
    assert batch.resume_on_slot()[0] == 1


def test_resume_failure_drops_the_tag_and_notifies_once(conn, live, sent, monkeypatch):
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda *a, **k: ("x", 1, "boom"))
    w = _waiting(conn)
    n, summary = batch.resume_on_slot()
    assert n == 0 and "launch-failed" in summary
    assert SLOT not in _tags(conn, w)                  # 되달지 않는다
    assert any(l.startswith("[판 밖 발사 실패] launch-failed")
               for l in _logs(conn, w))
    assert [k for k, _t, _kw in sent] == ["spawn"]
    # 다음 tick 은 같은 건을 다시 집지 않는다 — 10분마다 알림이 쌓이지 않는다
    assert batch.resume_on_slot() == (0, "")
    assert [k for k, _t, _kw in sent] == ["spawn"]


def test_resume_skips_a_candidate_another_tick_already_claimed(
        conn, live, sent, monkeypatch, _isolate_dispatch_run_claude):
    w = _waiting(conn)
    real = tracker.claim_issue_tag

    def claimed_elsewhere(c, iid, tag):
        real(c, iid, tag)                      # 다른 tick 이 먼저 뗐다
        return False
    monkeypatch.setattr(batch.tracker, "claim_issue_tag", claimed_elsewhere)
    assert batch.resume_on_slot() == (0, "")
    assert tracker.sessions_for(conn, w) == [] and _isolate_dispatch_run_claude == []


def test_resume_logs_the_origin_too(conn, live, sent):
    pid = _origin(conn)
    w = _waiting(conn, title="재개될 것")
    batch.resume_on_slot()
    assert any(l.startswith(f"[판 밖 발사] #{w} 재개될 것 — launched")
               for l in _logs(conn, pid))


def test_tick_calls_resume_on_slot_after_push_resume():
    src = open(batch.__file__, encoding="utf-8").read()
    # 끝의 진입 블록이다 — 첫 `if __name__` 은 머리의 모듈 별칭 자리라 함수 정의까지 담는다.
    main = src[src.rindex('if __name__ == "__main__":'):]
    # push 재개는 저장소별 감지(`scan_pushes`, 이슈 #1155)가 부른다.
    assert (main.index("scan_pushes(") < main.index("resume_on_slot(")
            < main.index("sweep_finished("))


def _callee(node):
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")


def _auto_launch_sites():
    """저장소에서 `_auto_launch` 를 부르는 호출문 [(모듈, 바깥 함수)]와 호출이 아닌 언급 [(모듈, 줄)] — AST 라서
    정의·주석·독스트링 속 언급은 저절로 빠진다(주석의 「호출문 기준」). 함수 값으로 넘기는 자리가 생기면 두
    번째 목록에 잡힌다."""
    calls, refs = [], []
    for path in module_sources():
        mod = os.path.basename(path)[:-3]
        tree = ast.parse(open(path, encoding="utf-8").read())
        funcs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        called = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and _callee(n.func) == "_auto_launch":
                called.add(id(n.func))
                outer = next((f.name for f in funcs if f.lineno <= n.lineno <= f.end_lineno), "?")
                calls.append((mod, outer))
        refs += [(mod, n.lineno) for n in ast.walk(tree)
                 if isinstance(n, (ast.Name, ast.Attribute)) and _callee(n) == "_auto_launch"
                 and id(n) not in called]
    return calls, refs


def test_launch_queue_comment_lists_the_spawn_site():
    """발사 자리 목록은 `tracker.launch_queue` 주석 한 곳이 SOT 다(이슈 #759). 자리가 늘어도 낡지 않게 실제
    호출문의 이름과 수를 주석에 맞대 본다 — 조각 발사(이슈 #841)가 열째로 들어올 때 주석이 아홉에 머물렀다."""
    import inspect
    src = inspect.getsource(tracker.launch_queue)
    assert "issues._spawn_fire" in src
    assert "issues.handle_spawn_api" in src and "batch.resume_on_slot" in src
    calls, refs = _auto_launch_sites()
    assert refs == [], f"함수 값으로 넘기는 자리가 생겼다 — 「호출문 기준」 세기가 안 맞는다: {refs}"
    for mod, func in calls:
        assert f"{mod}.{func}" in src, f"launch_queue 주석에 호출 자리 {mod}.{func} 가 없다"
    words = {9: "아홉", 10: "열", 11: "열하나", 12: "열둘", 13: "열셋", 14: "열넷", 15: "열다섯", 16: "열여섯"}
    assert len(calls) in words, "주석의 수 표기(위 words)를 늘려라"
    assert f"자리는 {words[len(calls)]}이다" in src, f"호출문이 {len(calls)}곳인데 주석의 수가 다르다"


# ── 접면 리뷰 수리(이슈 #768) ──────────────────────────────────────────

def _followup_id(text):
    """`handle_handoff_api` 응답 첫 줄(`followup #<id> — <url>`)의 새 이슈 번호
    — `tests/test_issue262.py` 의 같은 이름 헬퍼와 같은 계약."""
    return int(text.splitlines()[0].split("#")[1].split(" ")[0])


# F1b — 병합이 판 밖 발사 표식 둘을 지운다 --------------------------------

def test_merge_drops_spawn_and_slot_tags_but_keeps_others(conn):
    """대기 중인 판 밖 발사를 보통 이슈와 병합하면 두 표식이 빠진다 — 병합
    이슈는 새 사람 판단물이라 대기 상태를 그대로 물려주면 다음 tick 이
    사람 심사 없이 그걸 띄운다. 일반 태그는 그대로 합집합된다."""
    a = _waiting(conn, title="대기 중인 판 밖 발사")
    b = tracker.create(conn, "보통 이슈", size="S", tags="관제소")
    new_id, err = tracker.merge_register(conn, [a, b], "병합", "본문")
    assert err is None
    tags = tracker.get(conn, new_id)["tags"].split(",")
    assert SPAWN not in tags and SLOT not in tags
    assert "관제소" in tags


# F2 — 기계 재개(wait:push/wait:merge) 자식은 판밖발사 표식을 물려받는다 ---

def test_handoff_wait_merge_child_of_spawned_parent_inherits_spawn_tag(
        conn, monkeypatch):
    """부모가 판 밖 발사이고 자식이 wait:merge 로 뜨면(=사람 없는 tick 이
    나중에 띄운다) 자식도 판밖발사를 물려받는다 — 안 물려주면 그 tick 이
    재귀 금지 밖에서 새 판 밖 발사 사슬을 연다."""
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: pytest.fail("wait:merge 인데 발사됐다"))
    iid = tracker.create(conn, "판 밖 부모", tags=SPAWN, size="S")
    code, text = issues.handle_handoff_api(iid, "코드 후속", "본문",
                                           wait_merge="1")
    assert code == 200
    kid = _followup_id(text)
    tags = tracker.get(conn, kid)["tags"].split(",")
    assert SPAWN in tags and "wait:merge" in tags


def test_handoff_wait_push_child_of_spawned_parent_inherits_spawn_tag(
        conn, monkeypatch):
    """같은 승계를 wait_push 축으로도 잰다."""
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: pytest.fail("wait:push 인데 발사됐다"))
    iid = tracker.create(conn, "판 밖 부모", tags=SPAWN, size="S")
    code, text = issues.handle_handoff_api(iid, "후속", "", wait_push="1")
    assert code == 200
    kid = _followup_id(text)
    tags = tracker.get(conn, kid)["tags"].split(",")
    assert SPAWN in tags and "wait:push" in tags


def test_handoff_registered_only_child_of_spawned_parent_does_not_inherit_spawn_tag(conn):
    """`--no-launch`(launch="0")로 **등록만** 된 후속은 부모가 판 밖 발사여도
    표식을 물려받지 않는다 — spec 이 보호하는 경우는 사람이 나중에 후속을
    띄우는 것뿐이다. 이슈 #1481 뒤로 대기 플래그 없는 보통 후속은 곧바로
    뜨므로(아래 시험) 「등록만」 장면은 이 갈래뿐이다."""
    iid = tracker.create(conn, "판 밖 부모", tags=SPAWN, size="S")
    code, text = issues.handle_handoff_api(iid, "그냥 후속", "본문", launch="0")
    assert code == 200
    kid = _followup_id(text)
    tags = tracker.get(conn, kid)["tags"].split(",")
    assert SPAWN not in tags and tracker.NO_LAUNCH_TAG in tags


def test_handoff_plain_child_of_spawned_parent_launches_with_spawn_tag(
        conn, monkeypatch):
    """대기 플래그 없는 보통 후속은 곧바로 뜬다(이슈 #1481) — 사람 손 없이
    기계가 태우는 길이라 판밖발사 표식을 물려받는다(재귀 금지가 그 세션에도
    걸린다)."""
    seen = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, nid, *a, **kw: seen.append(nid) or "launched · x")
    iid = tracker.create(conn, "판 밖 부모", tags=SPAWN, size="S")
    code, text = issues.handle_handoff_api(iid, "그냥 후속", "본문")
    assert code == 200
    kid = _followup_id(text)
    assert seen == [kid]
    assert SPAWN in tracker.get(conn, kid)["tags"].split(",")


def test_handoff_wait_merge_child_of_a_plain_parent_has_no_spawn_tag(
        conn, monkeypatch):
    """부모가 판 밖 발사가 아니면 wait:merge 자식이어도 표식을 안 만든다."""
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: pytest.fail("wait:merge 인데 발사됐다"))
    iid = tracker.create(conn, "보통 부모", size="S")
    code, text = issues.handle_handoff_api(iid, "코드 후속", "본문",
                                           wait_merge="1")
    assert code == 200
    kid = _followup_id(text)
    assert SPAWN not in tracker.get(conn, kid)["tags"].split(",")


def test_handoff_wait_merge_downgraded_child_launches_with_spawn_tag(
        conn, monkeypatch):
    """머지가 이미 끝나 `wait:merge` 가 다운그레이드되면(`_merge_already_landed`)
    자식은 보통 갈래로 흘러 **곧바로** 뜬다(이슈 #1481 — 발사분 auto_next 를 안
    본다). 그래서 판밖발사 표식은 다운그레이드 **뒤** 값(do_launch)으로 물려준다
    — 대기 표식은 남지 않는다(최종 리뷰 FR-M3 의 「다운그레이드 뒤 확정」)."""
    monkeypatch.setattr(issues, "_merge_already_landed", lambda *a: True)
    seen = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, nid, *a, **kw: seen.append(nid) or "launched · x")
    iid = tracker.create(conn, "판 밖 부모", tags=SPAWN, size="S")
    code, text = issues.handle_handoff_api(iid, "코드 후속", "본문",
                                           wait_merge="1")
    assert code == 200
    assert "wait:merge 생략" in text
    kid = _followup_id(text)
    tags = tracker.get(conn, kid)["tags"].split(",")
    assert seen == [kid]
    assert SPAWN in tags and "wait:merge" not in tags


def test_handoff_wait_merge_downgraded_no_launch_child_drops_spawn_tag(
        conn, monkeypatch):
    """다운그레이드에 `--no-launch` 까지 겹치면 등록만 된 자식이다 — 표식을
    물려주면 재귀 금지가 아무도 안 지킬 표식을 붙든다(FR-M3)."""
    monkeypatch.setattr(issues, "_merge_already_landed", lambda *a: True)
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: pytest.fail("--no-launch 인데 발사됐다"))
    iid = tracker.create(conn, "판 밖 부모", tags=SPAWN, size="S")
    code, text = issues.handle_handoff_api(iid, "코드 후속", "본문",
                                           wait_merge="1", launch="0")
    assert code == 200
    kid = _followup_id(text)
    tags = tracker.get(conn, kid)["tags"].split(",")
    assert SPAWN not in tags and "wait:merge" not in tags


# ── 재수리(최종 리뷰 재검토) ───────────────────────────────────────────

def test_handoff_log_failure_after_wait_tag_still_carries_spawn_tag(
        conn, monkeypatch, _isolate_dispatch_run_claude):
    """`[인계]` 로그 기록이 실패해도(sqlite3.OperationalError) 판밖발사
    표식은 이미 커밋돼 있어야 한다(재수리 — 최종 리뷰 재검토 Important 1)
    — 표식이 대기 표식(`_inherit_child`)보다 **늦게** 붙으면, 그 사이
    실패가 warn 200 으로 빠질 때 대기 표식만 남은 자식이 생긴다.
    `batch.resume_on_merge` 는 `wait:merge` 만 보고 재개하므로, 그 세션은
    재귀 금지 없이(FORBID 없는 RULE 프롬프트로) 뜬다 — "대기 표식이
    있으면 판밖발사도 있다"를 이 함수가 어디서 멈추든 지키려면 판밖발사를
    대기 표식보다 먼저 커밋해야 한다(fail-closed)."""
    real_add_log = tracker.add_log

    def boom(c, i, text, **kw):
        if text.startswith("[인계]"):
            raise sqlite3.OperationalError("database is locked")
        return real_add_log(c, i, text, **kw)
    monkeypatch.setattr(tracker, "add_log", boom)
    iid = tracker.create(conn, "판 밖 부모", tags=SPAWN, size="S")
    code, text = issues.handle_handoff_api(iid, "코드 후속", "본문",
                                           wait_merge="1")
    assert code == 200 and "warn:" in text
    kid = _followup_id(text)
    tags = tracker.get(conn, kid)["tags"].split(",")
    assert SPAWN in tags and "wait:merge" in tags
    # 실제로 재개됐을 때의 프롬프트까지 — FORBID 여야 한다(RULE 이면
    # 재귀 금지가 뚫린 것이다).
    line = issues._auto_launch(conn, kid, {}, auto_next=False)
    assert line.startswith("launched"), line
    prompt = _isolate_dispatch_run_claude[-1][0][0]
    assert FORBID in prompt and RULE not in prompt


def test_handoff_child_launched_in_the_same_call_inherits_spawn_tag(
        conn, live, sent, _isolate_dispatch_run_claude):
    """부모가 판 밖 발사이고 마지막 발사의 auto_next 가 켜져 있으면, 대기
    플래그 없는 보통 후속도 **이 호출 안에서 곧바로** 발사된다(do_launch
    갈래) — 그 경로도 판밖발사 표식을 물려받고 프롬프트가 FORBID 여야
    한다(최종 리뷰 재검토 Minor 3 — `or do_launch` 를 지워도 전체 스위트가
    그대로 초록이던 실측 커버리지 공백을 메운다)."""
    iid = tracker.create(conn, "판 밖 부모", tags=SPAWN, size="S")
    tracker.add_session(conn, iid, "t", bg_id="feed0002", auto_next=1)
    code, text = issues.handle_handoff_api(iid, "그냥 후속", "본문")
    assert code == 200 and "launched" in text, text
    kid = _followup_id(text)
    assert SPAWN in tracker.get(conn, kid)["tags"].split(",")
    prompt = _isolate_dispatch_run_claude[-1][0][0]
    assert FORBID in prompt and RULE not in prompt


def test_spawn_inherited_child_is_covered_by_the_recursion_ban(
        conn, live, sent, monkeypatch):
    """물려받은 판밖발사 표식이 실제로 재귀 금지를 발동시키는지 끝까지
    잰다 — 그 자식에 세션을 하나 붙이고, 그 세션이 새 S 이슈를 등록해
    즉시 발사를 부르면 서버가 거절해야 한다."""
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: pytest.fail("wait:merge 인데 발사됐다"))
    iid = tracker.create(conn, "판 밖 부모", tags=SPAWN, size="S")
    _code, text = issues.handle_handoff_api(iid, "코드 후속", "본문",
                                            wait_merge="1")
    kid = _followup_id(text)
    bg = "feed0001"
    tracker.attach_session(conn, kid, bg, {}, origin="attach")
    new_iid = _new(conn, sid=bg)
    assert issues.handle_spawn_api(new_iid, bg)[1].startswith(
        "not-launched: `--now` 로 뜬")


# F7 — 막힌 발사는 launch_blocked 로만 한 번 알린다 ------------------------

def test_blocked_spawn_alerts_once_via_launch_blocked_only(
        conn, live, sent, monkeypatch):
    """`_auto_launch` 의 프리플라이트 차단은 `launch_blocked` 를 이미 보낸다
    — `_spawn_notify` 가 같은 막힘에 `spawn` 실패 알림까지 겹쳐 보내면 안
    된다(접면 리뷰 F7)."""
    monkeypatch.setattr(issues.preflight, "check_body",
                        lambda body: ([], "강제 차단(F7 테스트)"))
    iid = _new(conn)
    code, text = issues.handle_spawn_api(iid, SID)
    assert code == 200 and text.startswith("launch-blocked:"), text
    kinds = [k for k, _t, _kw in sent]
    assert kinds == ["launch_blocked"]


# F8 — 다른 경로로 뜬 발사도 wait:slot 을 뗀다 -----------------------------

def test_manual_launch_of_a_waiting_issue_clears_wait_slot(conn):
    """사람 발사 폼으로 뜬 대기 중 판 밖 발사 건은 `wait:slot` 이 낡게 남으면 안
    된다(접면 리뷰 F8) — `_mark_doing` 이 `wait:decision` 과 같이 뗀다.
    `판밖발사` 표식은 이력으로 남는다."""
    iid = _waiting(conn, title="다른 경로로 뜬 대기")
    issues.handle_session_launch(iid, {"pf_force": ["1"]})
    tags = _tags(conn, iid)
    assert SLOT not in tags and SPAWN in tags


# F9 — 빈 호출 세션은 issue-new CLI 등록분만 띄운다 ------------------------

def test_empty_caller_refused_when_issue_was_not_registered_by_the_cli(
        conn, live, sent, _isolate_dispatch_run_claude):
    """웹 폼 등 issue-new CLI 가 아닌 경로로 만든 S 이슈는, 등록·호출
    세션이 둘 다 비어 있어도(src_session 비교만으로는 통과) 사람 터미널
    호출을 안 믿는다(접면 리뷰 F9) — 시간 창은 없다.

    `src=("web", ...)` 을 명시한다 — 이 프로세스 자신이 세션 안에서 도는
    바람에(`CLAUDE_CODE_SESSION_ID` 가 실제로 있다) `clear_src()` 뒤 인자
    없는 `create()` 는 `_src_now()` 의 환경 유도가 그 값을 주워 담아
    src_session 이 안 빈다 — 웹 폼처럼 **명시 출처**로 만든 경로를 그대로
    재현해야 이 환경에서도 src_session 이 진짜로 빈다."""
    tracker.clear_src()
    iid = tracker.create(conn, "웹에서 만든 판 밖 후보", size="S",
                         src=("web", "빠른등록"))
    before = tracker.get(conn, iid)
    code, text = issues.handle_spawn_api(iid, "")
    assert code == 409 and text.startswith("not-launched:"), text
    assert f"issue-new 로 등록한 이슈만 띄운다(#{iid})" in text
    assert text.endswith("아무것도 안 바꿨다")
    assert tracker.get(conn, iid) == before
    assert _logs(conn, iid) == [] and sent == []
    assert _isolate_dispatch_run_claude == []


# F11 — 발사 cwd 는 등록 저장소 자리다 --------------------------------------

def test_spawn_launch_uses_the_registered_repo(
        conn, live, sent, _isolate_dispatch_run_claude, monkeypatch, tmp_path):
    """기본 저장소를 등록해 구별되는 경로에 묶으면 실제 발사 호출의 `cwd` 도 그 경로여야 한다(접면 리뷰 F11 ·
    이슈 #1155) — 판 밖 발사는 부모가 없어(`_spawn_opts` 에 cwd 가 없다) `_auto_launch` 가 매번 등록 표에서
    새로 고른다."""
    from helpers import launch_from_registry
    (tmp_path / "spawn-cwd-check").mkdir()
    cwd = launch_from_registry(monkeypatch, conn, tmp_path / "spawn-cwd-check")
    iid = _new(conn, tags="repo:edge")  # 꼬리표 없는 이슈는 「안 정함」(이슈 #20179 판 2)
    issues.handle_spawn_api(iid, SID)
    _args, kw = _isolate_dispatch_run_claude[-1]
    assert kw["cwd"] == cwd


def test_spawn_waits_for_room_when_the_account_is_low(conn, live, sent):
    import acctroom
    acctroom.publish([{"name": "a1", "weekly_pct": 95, "resets_at": None, "active": True}])
    _origin(conn)
    iid = _new(conn)
    code, text = issues.handle_spawn_api(iid, SID)
    assert code == 200 and text == "wait:slot — 계정 여유가 없다(a1 주간 95%, 기준 90%) — 여유가 돌아오면 관제소가 띄운다"
    assert {SPAWN, SLOT} <= set(_tags(conn, iid))


def test_spawn_held_by_the_account_at_the_last_moment_waits_for_a_slot(conn, live, sent, monkeypatch):
    """문 앞 검사 뒤 발사 바로 앞에서 계정 여유에 막혀도(스냅숏이 그새 바뀌었다) 자리 대기로 둔다 — 줄 꼬리
    「여유가 돌아오면 관제소가 띄운다」를 `resume_on_slot` 이 지킨다(이슈 #20259 최종 리뷰 I2)."""
    import launchgate
    answers = iter([None, "계정 여유가 없다(a1 주간 95%, 기준 90%)"])   # 판 밖 발사 문 · `_auto_launch` 안
    monkeypatch.setattr(launchgate, "acct_block", lambda *a, **k: next(answers))
    _origin(conn)
    iid = _new(conn)
    code, text = issues.handle_spawn_api(iid, SID)
    assert code == 200 and text.endswith("(여유가 돌아오면 관제소가 띄운다)")
    assert {SPAWN, SLOT} <= set(_tags(conn, iid))


# ── 사람이 바란 즉시 발사(이슈 #20432) ──────────────────────────────────

MID = "c0f9869f1"


def _general(conn):
    """세션 발사 기본값을 「세션이 찾아 띄울 때」 공장값(opus·medium·40)과 세 칸 모두 다르게 둔다."""
    for key, val in (("model", "sonnet"), ("effort", "high"), ("ctx_max", "30")):
        tracker.setting_set(conn, f"launch.{key}", val)


def _ask(conn, title="부탁한 일", **kw):
    """조수가 사람 글을 받아 등록한 이슈 — 세션이 다른 이슈에 붙어 있어도 사람 글 번호가 이긴다."""
    return _new(conn, title=title, src_mid=MID, **kw)


def _fired(calls):
    args, kw = calls[-1]
    return kw["model"], kw["effort"], args[0]


def test_asked_issue_launches_with_the_general_defaults(conn, live, sent, _isolate_dispatch_run_claude):
    _general(conn)
    pid = _origin(conn)
    iid = _ask(conn)
    code, text = issues.handle_spawn_api(iid, SID)
    assert code == 200 and text == "launched · deadbeef (요청 즉시 발사)", text
    model, effort, prompt = _fired(_isolate_dispatch_run_claude)
    assert (model, effort) == ("sonnet", "high") and "사용량이 30% 를" in prompt
    assert FORBID in prompt and RULE not in prompt                 # 되풀이 막이는 그대로다
    s = tracker.sessions_for(conn, iid)[0]
    assert (s["model"], s["effort"], s["ctx_max"], s["notify"]) == ("sonnet", "high", 30, 1)
    assert ASKED in _tags(conn, iid) and SPAWN not in _tags(conn, iid)
    logs = _logs(conn, iid)
    assert any(l.startswith("[요청으로 띄움] launched") and l.endswith(f"· 대화 {MID} · 부탁받은 곳 #{pid}") for l in logs), logs
    assert not any("판 밖" in l for l in logs + _logs(conn, pid))
    _kind, title, kw = [x for x in sent if x[0] == "spawn"][0]
    assert title == f"🚀 요청으로 띄움 #{iid} 부탁한 일"
    assert kw["body"] == f"부탁받은 곳 #{pid} · sonnet·high·30%"


@pytest.mark.parametrize("asked, want", [
    (True, "[발사 옵션] sonnet·high — 요청으로 띄움 · 모델 「세션 발사 기본값」, effort 「세션 발사 기본값」 · 컨텍스트 30%"),
    (False, "[발사 옵션] opus·medium — 세션이 찾아 띄움 · 모델 「세션이 찾아 띄울 때」 설정, effort 「세션이 찾아 띄울 때」 설정 · 컨텍스트 40%"),
], ids=["asked", "found"])
def test_launch_option_line_names_the_values_and_where_they_came_from(conn, live, sent, asked, want):
    _general(conn)
    _origin(conn)
    iid = _ask(conn) if asked else _new(conn)
    issues.handle_spawn_api(iid, SID)
    assert [l for l in _logs(conn, iid) if l.startswith("[발사 옵션]")] == [want]


def test_preset_values_beat_the_asked_defaults(conn, live, sent, _isolate_dispatch_run_claude):
    """판에 정한 값은 누가 바랐든 이긴다(이슈 #1400)."""
    _general(conn)
    _origin(conn)
    iid = _ask(conn)
    tracker.update(conn, iid, launch_model="opus", launch_effort="low")
    issues.handle_spawn_api(iid, SID)
    assert _fired(_isolate_dispatch_run_claude)[:2] == ("opus", "low")


@pytest.mark.parametrize("gate", ["slot", "acct"])
@pytest.mark.parametrize("asked", [True, False], ids=["asked", "found"])
def test_values_are_the_same_after_waiting(conn, live, sent, monkeypatch, _isolate_dispatch_run_claude, gate, asked):
    """자리나 계정 여유를 기다렸다 떠도 처음 정한 값이다 — 기다리는 동안 목록 갈래(`asker`)를 옮겨도 표식이 답한다."""
    import launchgate
    _general(conn)
    _origin(conn)
    if gate == "slot":
        _running(conn, live, 2)
    else:
        monkeypatch.setattr(launchgate, "acct_block", lambda *a, **k: "계정 여유가 없다")
    iid = _ask(conn) if asked else _new(conn)
    assert issues.handle_spawn_api(iid, SID)[1].startswith("wait:slot")
    tag = ASKED if asked else SPAWN
    assert {tag, SLOT} <= set(_tags(conn, iid)) and _isolate_dispatch_run_claude == []
    head = "[요청 발사] wait:slot" if asked else "[판 밖 발사] wait:slot"     # 안 떴으니 「띄움」이라 적지 않는다
    assert any(l.startswith(head) for l in _logs(conn, iid))
    conn.execute("UPDATE issue SET asker=? WHERE id=?", ("auto" if asked else "me", iid))
    conn.commit()
    live["agents"] = {}
    monkeypatch.setattr(launchgate, "acct_block", lambda *a, **k: None)
    n, summary = batch.resume_on_slot()
    assert n == 1 and ("요청 발사 재개" if asked else "판 밖 발사 재개") in summary, summary
    want = ("sonnet", "high", 30) if asked else ("opus", "medium", 40)
    s = tracker.sessions_for(conn, iid)[0]
    assert (s["model"], s["effort"], s["ctx_max"]) == want
    assert tag in _tags(conn, iid) and SLOT not in _tags(conn, iid)


def test_asked_sessions_fill_the_same_cap(conn, live, sent):
    """동시 상한은 누가 바랐나를 안 가른다 — 기계에 동시에 도는 세션 수를 막는 것이다."""
    _running(conn, live, 2)
    for r in issues._spawn_rows(conn):
        tracker.update(conn, r["id"], tags=ASKED)
    assert issues._spawn_live_count(conn, live["agents"]) == 2
    _origin(conn)
    assert issues.handle_spawn_api(_new(conn), SID)[1].startswith("wait:slot")


def test_asked_session_cannot_use_now_again(conn, live, sent, _isolate_dispatch_run_claude):
    mine = tracker.create(conn, "부탁으로 떴다", size="S", tags=ASKED)
    tracker.add_session(conn, mine, "t", bg_id=SID)
    iid = _new(conn)
    assert issues.handle_spawn_api(iid, SID)[1].startswith("not-launched: `--now` 로 뜬")
    assert not {ASKED, SPAWN} & set(_tags(conn, iid)) and _isolate_dispatch_run_claude == []


def test_asked_launch_failure_has_its_own_head(conn, live, sent, monkeypatch):
    import next_view
    import pan_check
    monkeypatch.setattr(issues.dispatch, "run_claude", lambda *a, **k: ("x", 1, "boom"))
    iid = _ask(conn)
    issues.handle_spawn_api(iid, SID)
    assert any(l.startswith("[요청 발사 실패] launch-failed") for l in _logs(conn, iid))
    assert [t for k, t, _kw in sent if k == "spawn"] == [f"⛔ 요청 발사 실패 #{iid} 부탁한 일"]
    assert issues.ASKED_FAIL_HEAD in next_view.AUTO_MISS_HEADS and issues.ASKED_FAIL_HEAD in pan_check.LAUNCH_MISS_HEADS


def test_handoff_child_follows_the_mark_of_its_parent(conn, monkeypatch):
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **kw: pytest.fail("wait:merge 인데 발사됐다"))
    iid = tracker.create(conn, "부탁 부모", tags=ASKED, size="S")
    _code, text = issues.handle_handoff_api(iid, "코드 후속", "본문", wait_merge="1")
    tags = _tags(conn, _followup_id(text))
    assert ASKED in tags and SPAWN not in tags and "wait:merge" in tags


def test_chain_merge_and_form_child_drop_the_asked_mark(conn):
    assert issues._strip_wait(f"a,{ASKED},{SLOT},b") == "a,b"
    a = tracker.create(conn, "대기 중인 부탁", size="S", tags=f"관제소,{ASKED},{SLOT}")
    _c, _b, loc = issues.handle_followup(a, {"title": ["잔여"], "token": ["t"]})
    assert _tags(conn, int(loc.rsplit("/", 1)[1])) == ["관제소"]
    b = tracker.create(conn, "보통 이슈", size="S", tags="관제소")
    new_id, err = tracker.merge_register(conn, [a, b], "병합", "본문")
    assert err is None and _tags(conn, new_id) == ["관제소"]


def test_steward_leaves_asked_issues_alone(conn):
    import steward
    plain = tracker.create(conn, "보통", size="S")
    asked = tracker.create(conn, "부탁", size="S", tags=ASKED)
    ids = {r["id"] for r in steward._candidate_rows(conn)}
    assert asked not in ids and plain in ids


def test_throughput_level_scales_the_spawn_cap(conn, live, sent):
    tracker.setting_set(conn, "launch.pace", "high")                      # 기준 2 → 4, 도는 3
    _running(conn, live, 3)
    assert issues.handle_spawn_api(_new(conn, tags=SPAWN), SID)[1].startswith("launched")     # 표식 없는 새 이슈는 사람이 바란 일(기준값)이라 판 밖 발사 표식을 단다
    tracker.setting_set(conn, "launch.pace", "low")                       # 2 → 1
    assert issues.handle_spawn_api(_new(conn, title="둘째", tags=SPAWN), SID)[1] == (
        "wait:slot — 처리량 단계 낮음(바로 띄우기 동시 1) — 자리가 나면 관제소가 띄운다")


def test_picked_high_number_is_the_spawn_cap(conn, live, sent):
    """높음의 바로 띄우기 수를 사람이 정하면 그 수까지 띄운다(이슈 #20610) — 기준 2 의 두 배(4)를 넘어 도는 6 에도 뜬다."""
    tracker.setting_set(conn, "launch.pace", "high")
    tracker.setting_set(conn, "launch.spawn_high", "7")
    _running(conn, live, 6)
    assert issues.handle_spawn_api(_new(conn, tags=SPAWN), SID)[1].startswith("launched")


def test_resume_stops_midway_when_memory_runs_out(conn, live, sent, monkeypatch):
    """무제한으로 풀어 둔 재개는 건마다 메모리를 다시 본다(이슈 #20610 리뷰 1) — 셋째부터 모자라면 거기서 멈추고 나머지는 표식을 단 채 기다린다."""
    tight = [False]
    monkeypatch.setattr(issues.pace, "mem_tight", lambda: tight[0])
    monkeypatch.setattr(issues.pace, "OPEN_TICK_MAX", 99)                  # 막이만 본다
    tracker.setting_set(conn, "launch.pace", "high")
    tracker.setting_set(conn, "launch.high_open", "spawn")
    ids = [_waiting(conn, title=f"대기 {i}") for i in range(9)]
    real, done = issues._spawn_fire, []

    def fire(*a, **kw):
        done.append(1)
        tight[0] = len(done) >= 5
        return real(*a, **kw)
    monkeypatch.setattr(issues, "_spawn_fire", fire)
    assert batch.resume_on_slot()[0] == 5                                  # 정한 수(기준 2 의 두 배 4)는 이미 넘었다
    assert [SLOT in _tags(conn, i) for i in ids] == [False] * 5 + [True] * 4


def test_resume_without_a_limit_launches_four_more_per_tick(conn, live, sent, monkeypatch):
    """무제한의 tick 몫(이슈 #20610 리뷰 2) — 방금 뜬 세션은 메모리를 아직 안 쥐므로 한 tick 은 넷까지만 더 띄운다."""
    monkeypatch.setattr(issues.pace, "mem_tight", lambda: False)
    tracker.setting_set(conn, "launch.pace", "high")
    tracker.setting_set(conn, "launch.high_open", "both")
    _running(conn, live, 6)
    for i in range(7):
        _waiting(conn, title=f"대기 {i}")
    assert batch.resume_on_slot()[0] == 4


def test_asked_launch_uses_the_base_cap_even_when_stopped(conn, live, sent):
    tracker.setting_set(conn, "launch.pace", "stop")
    _running(conn, live, 1)
    assert issues.handle_spawn_api(_new(conn, tags=ASKED), SID)[1].startswith("launched")      # 조수가 부탁받은 일은 기준 2
    assert issues.handle_spawn_api(_new(conn, title="판 밖", tags=SPAWN), SID)[1] == (
        "wait:slot — 처리량 단계 멈춤(바로 띄우기 동시 0) — 자리가 나면 관제소가 띄운다")


def test_resume_under_stop_runs_only_asked_waiters_at_the_base_cap(conn, live, sent):
    """멈춤이면 찾은 일은 기다리고, 조수가 부탁받은 일은 기준값(2)으로 뜬다(D7)."""
    tracker.setting_set(conn, "launch.pace", "stop")
    _running(conn, live, 1)
    found = _waiting(conn, title="찾은 것")
    asked = _new(conn, title="부탁받은 것", tags=f"{ASKED},{SLOT}")
    n, summary = batch.resume_on_slot()
    assert n == 1 and f"#{asked} launched" in summary and f"#{found}" not in summary
    assert SLOT in _tags(conn, found) and SLOT not in _tags(conn, asked)


def test_plain_human_issue_uses_the_base_cap_when_stopped(conn, live, sent):
    """표식 없는 새 이슈(사람이 바란 일, `_is_asked`)도 멈춤에서 기준값(2)으로 뜬다."""
    tracker.setting_set(conn, "launch.pace", "stop")
    _running(conn, live, 1)
    assert issues.handle_spawn_api(_new(conn), SID)[1].startswith("launched")


def test_asked_launch_rides_the_high_level(conn, live, sent):
    """높음이면 부탁받은 일도 기계 길과 같은 상한(기준 2 → 4)을 받는다 — 판 밖 발사만 먼저 뜨지 않게(최종 리뷰 I1)."""
    tracker.setting_set(conn, "launch.pace", "high")
    _running(conn, live, 2)
    assert issues.handle_spawn_api(_new(conn, tags=ASKED), SID)[1].startswith("launched")


def test_resume_gives_asked_waiters_the_high_cap(conn, live, sent):
    """높음에서 자리를 기다리는 부탁받은 일은 판 밖 발사와 같은 상한 4 로 센다 — 기준 2 로 세어 건너뛰지 않는다."""
    tracker.setting_set(conn, "launch.pace", "high")
    _running(conn, live, 2)
    asked = _new(conn, title="부탁받은 것", tags=f"{ASKED},{SLOT}")
    found = _waiting(conn, title="찾은 것")
    n, summary = batch.resume_on_slot()
    assert n == 2 and f"#{asked} launched" in summary and f"#{found} launched" in summary, summary


def test_resume_follows_the_level(conn, live, sent):
    tracker.setting_set(conn, "launch.pace", "high")                      # 기준 2 → 4, 도는 2 → 자리 2
    _running(conn, live, 2)
    for i in range(3):
        _waiting(conn, title=f"대기 {i}")
    assert batch.resume_on_slot()[0] == 2


def test_resume_under_stop_skips_the_agents_lookup_without_asked_waiters(conn, monkeypatch):
    tracker.setting_set(conn, "launch.pace", "stop")
    _waiting(conn)
    monkeypatch.setattr(issues, "_launch_agents", lambda: (_ for _ in ()).throw(AssertionError("멈춤인데 조회했다")))
    assert batch.resume_on_slot() == (0, "")
