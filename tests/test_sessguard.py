"""한 이슈에 산 세션은 하나 — 판정(이슈 #841 spec 9.1·9.2)."""
import datetime as dt
import io
import json
import os

import pytest

import sessguard
import tracker
from helpers import write_session

SID_A = "aaaaaaaa-1111-4222-8333-944455556666"
SID_B = "bbbbbbbb-1111-4222-8333-944455556666"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def reg(monkeypatch):
    """레지스트리 폴더와 살아 있는 pid 표 — {pid: 시작 시각}."""
    alive = {}
    monkeypatch.setattr(sessguard, "proc_start", alive.get)
    return sessguard.root(), alive


def _bind(conn, iid, sid, origin="launch"):
    if origin in ("launch", "repair"):
        tracker.add_session(conn, iid, "lbl", sid, sid[:8], origin=origin)
    else:
        tracker.attach_session(conn, iid, sid[:8], {"sid": sid}, origin=origin)


def _fake_stat(monkeypatch, text=None, exc=None):
    """`sessguard` 가 여는 `/proc/<pid>/stat` 을 가짜로 바꾼다 — 연 경로 목록을 돌려준다.

    `sessguard.open` 은 그 모듈 안에서만 builtin 을 가린다(`builtins.open` 을 바꾸면
    pytest·sqlite 까지 따라온다)."""
    seen = []

    def fake_open(path, *args, **kwargs):
        seen.append(path)
        if exc is not None:
            raise exc
        return io.BytesIO(text.encode())
    monkeypatch.setattr(sessguard, "open", fake_open, raising=False)
    return seen


def test_registry_rows_reads_only_live_json(reg):
    root, alive = reg
    write_session(root, SID_A, pid=11, proc_start="100", status="busy", sock="/s")
    write_session(root, SID_B, pid=12, proc_start="200")
    open(os.path.join(root, "11.0193ab.key"), "w").close()     # .key 파일은 섞여 있다
    alive[11] = "100"                                         # 12 는 프로세스가 없다
    rows = sessguard.registry_rows()
    assert [(r["bg"], r["status"], r["sock"]) for r in rows] == [("aaaaaaaa", "busy", "/s")]


def test_pid_reuse_is_not_alive(reg):
    """죽은 세션의 pid 를 남의 프로세스가 재사용하면 시작 시각이 다르다(Review Focus 1)."""
    root, alive = reg
    write_session(root, SID_A, pid=11, proc_start="100")
    alive[11] = "999"
    assert sessguard.registry_rows() == []


def test_unreadable_start_counts_as_alive(reg):
    """시작 시각을 못 읽으면 산 것으로 친다 — 틀리면 거절 쪽으로 틀린다."""
    root, alive = reg
    write_session(root, SID_A, pid=11, proc_start="100")
    alive[11] = ""
    assert [r["bg"] for r in sessguard.registry_rows()] == ["aaaaaaaa"]


def test_broken_file_is_skipped_but_unreadable_dir_refuses(reg, monkeypatch, tmp_path):
    """쓰는 중인 파일 하나는 건너뛰고, 폴더가 있는데 못 읽으면 RegistryError(Review Focus 2)."""
    root, alive = reg
    write_session(root, SID_A, pid=11, proc_start="100")
    with open(os.path.join(root, "13.json"), "w") as f:
        f.write('{"pid": 13, "sessionId": "cc')
    alive[11] = alive[13] = "100"
    assert [r["bg"] for r in sessguard.registry_rows()] == ["aaaaaaaa"]
    not_dir = tmp_path / "file-not-dir"
    not_dir.write_text("", encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(not_dir))
    with pytest.raises(sessguard.RegistryError):
        sessguard.registry_rows()


def test_missing_registry_dir_is_no_sessions(conn, monkeypatch, tmp_path):
    """폴더가 아예 없으면 산 세션이 없는 것이다 — Claude Code 로 세션을 한 번도 안 띄운 새 자리(이슈 #20089
    발견 #3). 옛 판은 RegistryError 라 띄우기가 409, 홈·이슈 화면에 경고가 떴다."""
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(tmp_path / "nope"))
    assert sessguard.registry_rows() == []
    iid = tracker.create(conn, "판", size="M")
    v = sessguard.check_start(conn, iid)
    assert v.ok and not v.error, v.reason


def test_proc_start_parses_the_real_self():
    """실제 /proc 로 한 번 잰다 — 이 테스트 프로세스 자신은 살아 있다."""
    start = sessguard.proc_start(os.getpid())
    assert start and start.isdigit()
    assert sessguard.proc_start(2 ** 22 + 12345) is None


def test_commit_binding_is_not_counted(conn, reg):
    root, alive = reg
    iid = tracker.create(conn, "판", size="M")
    tracker.attach_session(conn, iid, "aaaaaaaa", {"sid": SID_A}, origin="commit")
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    assert sessguard.check_start(conn, iid).ok


@pytest.mark.parametrize("origin", ["launch", "inherit", "attach", "repair"])
def test_bound_live_session_refuses(conn, reg, origin):
    root, alive = reg
    iid = tracker.create(conn, "판", size="M")
    _bind(conn, iid, SID_A, origin)
    write_session(root, SID_A, pid=11, status="idle")
    alive[11] = "100"
    v = sessguard.check_start(conn, iid)
    assert not v.ok and "aaaaaaaa(쉬는 중)" in v.reason
    assert v.live[0]["busy"] is False


def test_status_other_than_idle_is_busy(conn, reg):
    root, alive = reg
    iid = tracker.create(conn, "판", size="M")
    _bind(conn, iid, SID_A)
    write_session(root, SID_A, pid=11, status="compacting")
    alive[11] = "100"
    v = sessguard.check_start(conn, iid)
    assert not v.ok and v.live[0]["busy"] is True and "일하는 중" in v.reason


def test_caller_itself_is_allowed(conn, reg):
    root, alive = reg
    iid = tracker.create(conn, "판", size="M")
    _bind(conn, iid, SID_A)
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    assert sessguard.check_start(conn, iid, caller="aaaaaaaa").ok


def test_registry_failure_refuses(conn, monkeypatch):
    iid = tracker.create(conn, "판", size="M")

    def boom():
        raise sessguard.RegistryError("읽기 실패")
    v = sessguard.check_start(conn, iid, registry=boom)
    assert not v.ok and v.error == "읽기 실패" and "레지스트리" in v.reason


def test_open_lease_refuses_all_but_the_new_generation(conn, reg):
    root, alive = reg
    iid = tracker.create(conn, "판", size="M")
    _bind(conn, iid, SID_A)                       # 옛 세대 — 아직 살아 있다
    _bind(conn, iid, SID_B, origin="inherit")     # 새 세대
    write_session(root, SID_A, pid=11)
    write_session(root, SID_B, pid=12)
    alive[11] = alive[12] = "100"
    tracker.lease_add(conn, iid, "relay", "aaaaaaaa", "bbbbbbbb")
    v = sessguard.check_start(conn, iid)
    assert not v.ok and "인계 중" in v.reason and v.lease["new_bg"] == "bbbbbbbb"
    assert sessguard.check_start(conn, iid, caller="bbbbbbbb", wake=True).ok   # 새 세대를 이어 깨운다
    assert not sessguard.check_start(conn, iid, caller="aaaaaaaa").ok


def _open_lease(conn, reg):
    """옛 세대 A 와 새 세대 B 가 둘 다 산 채 A→B 인계 잠금이 열린 이슈 — iid."""
    root, alive = reg
    iid = tracker.create(conn, "판", size="M")
    _bind(conn, iid, SID_A)                       # 옛 세대 — 아직 살아 있다
    _bind(conn, iid, SID_B, origin="inherit")     # 새 세대
    write_session(root, SID_A, pid=11)
    write_session(root, SID_B, pid=12)
    alive[11] = alive[12] = "100"
    tracker.lease_add(conn, iid, "relay", "aaaaaaaa", "bbbbbbbb")
    return iid


def test_new_generation_starting_the_next_handoff_is_refused(conn, reg):
    """잠금이 열린 동안 새 세대가 또 인계를 시작하는 호출(wake 아님)은 거절이다 — 옛 세대 A 가
    아직 안 멎었다. 인계 셋은 호출자 자신만 살아 있을 때 허용한다(spec 9.3)."""
    iid = _open_lease(conn, reg)
    v = sessguard.check_start(conn, iid, caller="bbbbbbbb")
    assert not v.ok and "인계 중" in v.reason and v.lease["new_bg"] == "bbbbbbbb"


def test_waking_the_old_generation_is_refused_during_the_lease(conn, reg):
    iid = _open_lease(conn, reg)
    v = sessguard.check_start(conn, iid, caller="aaaaaaaa", wake=True)
    assert not v.ok and "인계 중" in v.reason


@pytest.mark.parametrize("wake", [False, True])
def test_lease_without_a_new_generation_opens_for_nobody(conn, reg, wake):
    """새 세대 id 가 빈 잠금은 아무도 통과시키지 않는다 — caller 가 빈 값이면 `'' == ''` 로 열려 버린다."""
    root, alive = reg
    iid = tracker.create(conn, "판", size="M")
    _bind(conn, iid, SID_A)
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    tracker.lease_add(conn, iid, "relay", "aaaaaaaa", "")
    v = sessguard.check_start(conn, iid, wake=wake)
    assert not v.ok and "인계 중" in v.reason


def test_caller_exemption_removes_only_the_caller(conn, reg):
    """caller 는 자기만 뺀다 — 같은 이슈의 다른 산 세션은 그대로 센다."""
    root, alive = reg
    iid = tracker.create(conn, "판", size="M")
    _bind(conn, iid, SID_A)
    _bind(conn, iid, SID_B, origin="inherit")
    write_session(root, SID_A, pid=11)
    write_session(root, SID_B, pid=12)
    alive[11] = alive[12] = "100"
    v = sessguard.check_start(conn, iid, caller="aaaaaaaa")
    assert not v.ok and [s["bg"] for s in v.live] == ["bbbbbbbb"]


def test_waking_the_new_generation_still_counts_a_third_session(conn, reg):
    """잠금 중 새 세대를 깨워도 빠지는 것은 옛 세대 A 와 자기 B 뿐이다 — 셋째 산 세션 C 는 센다."""
    root, alive = reg
    iid = _open_lease(conn, reg)
    sid_c = "cccccccc-1111-4222-8333-944455556666"
    _bind(conn, iid, sid_c)
    write_session(root, sid_c, pid=13)
    alive[13] = "100"
    v = sessguard.check_start(conn, iid, caller="bbbbbbbb", wake=True)
    assert not v.ok and [s["bg"] for s in v.live] == ["cccccccc"]


# ── 위 테스트가 못 박지 않는 자리 ─────────────────────────────────────────
# `/proc` 의 22번째 칸과 comm 처리, bg·sid 한쪽으로만 이어지는 행, 깨진 입력, 시작 시각이
# 없는 행. `proc_start` 를 잘못 읽으면 실제 세션이 전부 죽은 것으로 세어져 가드가 조용히
# 꺼진다(fail-open) — 그래서 이 자리들은 실제 /proc 한 번이 아니라 가짜 입력으로 못 박는다.

def test_proc_start_is_field_22_counted_after_the_last_paren(monkeypatch):
    """둘째 칸(comm)에 공백·괄호가 있어도 22번째 칸이다 — 실제 /proc 한 번으로는 칸 번호가 안 박힌다."""
    stat = "4242 (a b) (c)) S " + " ".join(str(n) for n in range(1, 19)) + " 5555 666\n"
    seen = _fake_stat(monkeypatch, stat)
    assert sessguard.proc_start(4242) == "5555"
    assert seen == ["/proc/4242/stat"]


@pytest.mark.parametrize("how", ["denied", "no_paren", "truncated"])
def test_proc_start_unreadable_is_empty_not_none(monkeypatch, how):
    """있는데 못 읽으면 '' 다 — None(프로세스 없음)으로 접으면 산 세션이 죽은 것으로 세어진다."""
    if how == "denied":
        _fake_stat(monkeypatch, exc=PermissionError(13, "denied"))
    elif how == "no_paren":
        _fake_stat(monkeypatch, "not a stat line")
    else:
        _fake_stat(monkeypatch, "4242 (x) S 1 2 3")
    assert sessguard.proc_start(4242) == ""


@pytest.mark.parametrize("claude_sid, bg", [("", "aaaaaaaa"), (SID_A, "zzzzzzzz")],
                         ids=["bg-only", "sid-only"])
def test_binding_matches_the_registry_by_bg_or_by_sid(conn, reg, claude_sid, bg):
    """spec 9.1 — `jobId` 가 bg id 와 같거나 `sessionId` 가 claude_sid 와 같으면 그 세션이다.
    세션 uuid 를 못 구한 발사(claude_sid 빔)와 bg id 가 어긋난 행도 한쪽으로 이어진다."""
    root, alive = reg
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "lbl", claude_sid, bg)
    write_session(root, SID_A, pid=11)                       # jobId 는 aaaaaaaa
    alive[11] = "100"
    v = sessguard.check_start(conn, iid)
    assert not v.ok and [s["bg"] for s in v.live] == [bg]


def test_hostile_registry_files_are_skipped(reg):
    """깨진 JSON 말고도 건너뛴다 — 객체가 아닌 JSON, 숫자가 아닌 pid, `.key` 이름의 정상 JSON."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = alive[21] = "100"
    junk = {"12.json": "[1, 2]", "13.json": '"text"',
            "14.json": json.dumps({"pid": "abc", "sessionId": SID_B}),
            "11.0193ab.key": json.dumps({"pid": 21, "sessionId": SID_B, "procStart": "100"})}
    for name, body in junk.items():
        with open(os.path.join(root, name), "w", encoding="utf-8") as f:
            f.write(body)
    assert [r["bg"] for r in sessguard.registry_rows()] == ["aaaaaaaa"]


def test_row_without_procstart_counts_as_alive(reg):
    """비교할 시작 시각이 레지스트리에 없으면 산 것으로 친다 — 틀리면 거절 쪽으로 틀린다."""
    root, alive = reg
    write_session(root, SID_A, pid=11, proc_start="")
    alive[11] = "100"
    assert [r["bg"] for r in sessguard.registry_rows()] == ["aaaaaaaa"]


def test_interactive_session_without_job_id_counts(conn, reg):
    """spec 9.1 — 대화형 세션은 레지스트리에 `jobId` 가 없을 수 있다. sessionId 앞 8자를 bg 로 읽어,
    claude_sid 도 모르는 채 붙은 대화형 세션까지 산 세션으로 센다."""
    root, alive = reg
    iid = tracker.create(conn, "판", size="M")
    tracker.attach_session(conn, iid, "aaaaaaaa", {}, origin="attach")
    with open(os.path.join(root, "11.json"), "w", encoding="utf-8") as f:
        json.dump({"pid": 11, "sessionId": SID_A, "procStart": "100", "status": "idle",
                   "kind": "interactive"}, f)
    alive[11] = "100"
    v = sessguard.check_start(conn, iid)
    assert not v.ok and [s["bg"] for s in v.live] == ["aaaaaaaa"]


def test_registry_rows_carries_proc_start(reg):
    """등록부 행에 읽을 때 잰 시작 시각이 실린다 — 강제 이어달리기가 죽이기 앞에 pid 재사용을 다시 잰다(이슈 #20300)."""
    root, alive = reg
    write_session(root, SID_A, pid=11, proc_start="100")
    write_session(root, SID_B, pid=12, proc_start="200")
    alive[11] = "100"
    alive[12] = ""          # 못 읽은 시작 시각은 빈 글
    rows = {r["bg"]: r for r in sessguard.registry_rows()}
    assert rows["aaaaaaaa"]["proc_start"] == "100"
    assert rows["bbbbbbbb"]["proc_start"] == ""


def test_relay_mark_refuses_start(conn, reg):
    """넘기는 중 표식이 선 동안 다른 시작·깨우기는 거절이다 — 넘기는 일 자신(`relay_ok`)만 통과한다(이슈 #20300)."""
    iid = tracker.create(conn, "판", size="M")
    assert sessguard.check_start(conn, iid).ok
    tracker.relay_begin(conn, iid, {})
    v = sessguard.check_start(conn, iid)
    assert v.ok is False and v.reason == sessguard.RELAY_MARK_WHY
    assert sessguard.check_start(conn, iid, wake=True).ok is False
    assert sessguard.check_start(conn, iid, relay_ok=True).ok


def test_relay_mark_refuses_clear_for_launch(conn, reg):
    iid = tracker.create(conn, "판", size="M")
    tracker.relay_begin(conn, iid, {})
    assert sessguard.clear_for_launch(conn, iid) == (False, sessguard.RELAY_MARK_WHY)


def test_stale_relay_mark_does_not_refuse(conn, reg):
    """300초 넘게 안 바뀐 표식(스레드가 죽었다)은 가드가 무시한다 — 표식 하나가 그 이슈를 영영 막지 않는다."""
    iid = tracker.create(conn, "판", size="M")
    rid = tracker.relay_begin(conn, iid, {})
    old = (dt.datetime.now() - dt.timedelta(seconds=tracker.RELAY_STALE_SEC + 1)).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE session_ctl SET updated=? WHERE id=?", (old, rid))
    conn.commit()
    assert sessguard.check_start(conn, iid).ok


def test_finished_relay_mark_does_not_refuse(conn, reg):
    iid = tracker.create(conn, "판", size="M")
    for end in ("done", "failed"):
        rid = tracker.relay_begin(conn, iid, {})
        tracker.relay_set(conn, rid, end)
        assert sessguard.check_start(conn, iid).ok
