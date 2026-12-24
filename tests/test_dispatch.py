import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
import dispatch

from helpers import (_REAL_AGENTS, _REAL_AGENTS_ALL, _REAL_RESUME_CLAUDE,  # noqa: E402
                      _REAL_RUN_CLAUDE, _REAL_STOP_SESSION)

# 이어 띄우기 cwd(이슈 #746 P50) — resume_claude 가 필수로 받는 값. build_argv
# 의 RESUME_CWD_RE 를 통과하는 절대경로면 무엇이든 된다(이 파일은 argv 조립·
# rc 판정만 잰다, isdir 검사는 codesend.send 몫).
RESUME_CWD = "/srv/u/proj"


@pytest.fixture(autouse=True)
def _use_real_run_claude(monkeypatch):
    """루트 conftest 의 `_isolate_dispatch_run_claude` 가 기본으로 `dispatch.
    run_claude` 를 무해한 스텁으로 막는다(세션 발사 안전장치, 2026-08-20).
    이 파일은 `run_claude` 자체의 구현(build_argv 로 만든 argv·rc 판정·bg id
    보존 등)을 검증하는 파일이라 스텁이 아니라 진짜 함수가 있어야 한다 —
    각 테스트가 `dispatch.subprocess.run` 을 개별로 막는데, **개별로 막는
    것에 기대는 것이 바로 루트 안전장치가 없애려는 구조다** — 새 테스트가
    하나 잊으면 진짜 함수가 진짜 ssh 를 탄다(2026-08-20 실측 사고와 같은
    모양). 그래서 진짜 함수를 되돌리는 대가로 `dispatch.subprocess.run` 을
    이 파일 전체에서 fail-closed 스텁으로 함께 막는다 — 관찰하려는 테스트는
    제 몸에서 다시 setattr 하면 이긴다(그게 기존 테스트들이 하는 일이다).
    최종 리뷰 반영(이슈 #113)."""
    def _blocked_run(*args, **kwargs):
        raise AssertionError(
            "test_dispatch.py 에서 실 subprocess.run 이 불렸다 — 이 파일은 "
            "진짜 run_claude 를 쓰므로 실 ssh 발사가 된다. 그 테스트가 "
            "dispatch.subprocess.run 을 직접 막아야 한다")

    monkeypatch.setattr(dispatch, "run_claude", _REAL_RUN_CLAUDE)
    # `agents` 도 같은 이유로 되돌린다(이슈 #106 리뷰 I-1) — 루트 스텁은
    # RuntimeError 를 던지므로, 되돌리지 않으면 rc≠0 갈래를 재는 테스트가
    # **제 스텁이 던진 예외로** 초록이 된다(가짜 그물). subprocess.run 은
    # 위 _blocked_run 이 계속 막으니 실 ssh 로 새지 않는다.
    monkeypatch.setattr(dispatch, "agents", _REAL_AGENTS)
    # resume_claude·agents_all(이슈 #746 P23)도 같은 이유로 되돌린다 — 이
    # 파일이 진짜 구현(argv 조립·rc 판정)을 잰다.
    monkeypatch.setattr(dispatch, "resume_claude", _REAL_RESUME_CLAUDE)
    monkeypatch.setattr(dispatch, "agents_all", _REAL_AGENTS_ALL)
    monkeypatch.setattr(dispatch.subprocess, "run", _blocked_run)


# home 동작(ntfy-restart·router-reboot·edgesquare-restart-slot)을 resolve 로 재는 셋은 판 C 가
# 개인 플러그인 트리의 home 플러그인 `tests/test_home_ops.py` 로 옮겼다 — 핵심에는 relay 셋만 남는다.

def test_resolve_soft():
    op = dispatch.resolve("relay-stop", {"track": "t1"})
    assert op["tier"] == "soft" and "argv" in op

def test_resolve_unknown_raises():
    try:
        dispatch.resolve("nope", {}); assert False
    except KeyError:
        pass

def test_resolve_badparam_raises():
    try:
        dispatch.resolve("relay-stop", {"track": "a b"}); assert False
    except ValueError:
        pass

def test_run_op_argv(monkeypatch):
    calls = {}
    def fake_run(argv, **kw):
        calls["argv"] = argv
        class R: stdout = "done"; stderr = ""; returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    out, rc = dispatch.run_op({"argv": ["echo", "hi"]})
    assert rc == 0 and out == "done" and calls["argv"] == ["echo", "hi"]

def test_run_op_unknown_call():
    # 글자 call(옛 CALLS 표의 꼴 — 판 C 가 표를 지웠다) → 조용한 soft-fail 아니라 rc=1 + 명시 메시지
    out, rc = dispatch.run_op({"call": "nonexistent"})
    assert rc == 1 and "미연결 call" in out

def test_run_op_empty_output_fallback(monkeypatch):
    def fake_run(argv, **kw):
        class R: stdout = ""; stderr = ""; returncode = 3
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    out, rc = dispatch.run_op({"argv": ["x"]})
    assert rc == 3 and "rc=3" in out          # 무출력이어도 원인 추적 가능

def test_run_claude(monkeypatch):
    seen = {}
    def fake_run(argv, **kw):
        seen["argv"] = argv
        class R: stdout = ""; stderr = ""; returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    name, rc, out = dispatch.run_claude("hello", 3)
    assert name == "subexec-3-hello" and rc == 0
    assert dispatch.claude_run.WRAPPER in seen["argv"]
    assert dispatch.claude_run.WRAPPER.strip("'").endswith("/subexec-claude-run")
    # effort·perms 기본 = 둘 다 안 붙임, resume 도 기본(이어 띄우기 아님) — 셋
    # 다 "-" 라 `[-2:]` 로는 우연히도 여전히 초록이 나온다(resume 슬롯 추가로
    # 한 칸씩 밀렸다, 이슈 #746 P5/P6) — `[-3:]` 로 셋 다 짚어 그 우연을 없앤다.
    assert seen["argv"][-3:] == ["-", "-", "-"]


def test_run_claude_passes_effort_and_skip_perms(monkeypatch):
    """발사 옵션(이슈 #45)이 build_argv 까지 그대로 흐르는지 — dispatch 가
    중간에서 떨어뜨리면 카드에서 고른 값이 조용히 무시된다."""
    seen = {}
    def fake_run(argv, **kw):
        seen["argv"] = argv
        class R: stdout = ""; stderr = ""; returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    dispatch.run_claude("hello", 3, effort="high", skip_perms=True)
    # resume 슬롯 추가로 한 칸 밀렸다(이슈 #746 P5/P6) — effort·perms 는 이제
    # 끝에서 세·두 번째, 마지막은 resume 기본("-").
    assert seen["argv"][-3:-1] == ["high", "skip"]
    assert seen["argv"][-1] == "-"


def test_run_claude_passes_perm_mode(monkeypatch):
    """perm_mode(이슈 #197)도 dispatch 를 그대로 지난다 — 떨어뜨리면 카드에서
    plan 을 골라도 구현 세션이 뜬다."""
    seen = {}
    def fake_run(argv, **kw):
        seen["argv"] = argv
        class R: stdout = ""; stderr = ""; returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    dispatch.run_claude("hello", 3, perm_mode="plan")
    # resume 슬롯 추가로 한 칸 밀렸다(이슈 #746 P5/P6) — perm_mode 는 이제
    # 마지막이 아니라 끝에서 두 번째다.
    assert seen["argv"][-2] == "plan"
    assert seen["argv"][-1] == "-"                # resume 기본

def test_run_claude_returns_launch_output_with_bg_id(monkeypatch):
    """bg id 는 발사 출력에 실려 온다 — 요약을 너무 짧게 자르거나 stderr 로
    덮으면 호출자가 세션을 조작할 열쇠를 잃는다."""
    def fake_run(argv, **kw):
        class R:
            stdout = "backgrounded · 0a1b2c3d · i7x1 제목\n  claude agents\n"
            stderr = ""
            returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    _name, rc, out = dispatch.run_claude("hello", 3)
    assert rc == 0 and dispatch.claude_run.parse_bg_id(out) == "0a1b2c3d"
    # 발사 하나에 `work` 행 하나(이슈 #1153) — 진짜 몸통을 지나 bg id 까지 결과에 남는다.
    import json
    import tracker
    conn = tracker.connect()
    try:
        rows = conn.execute("SELECT kind, state, result FROM work").fetchall()
    finally:
        conn.close()
    assert [(r["kind"], r["state"]) for r in rows] == [("launch", "done")]
    assert json.loads(rows[0]["result"])["id8"] == "0a1b2c3d"


def test_run_claude_nonzero_rc_leaves_stderr_trace(monkeypatch, capsys):
    """발사 실패 rc 를 버리는 호출자(meetings·memos 는 반환값을 아예 안 봄)가
    있어도 저널에 흔적은 남아야 한다 — wrapper 가 rc=2 로 죽던 2026-08-15 고착은
    어디에도 기록이 없어 두 번(08-14 밤 포함) 다 진단이 늦었다."""
    def fake_run(argv, **kw):
        class R: stdout = ""; stderr = "boom"; returncode = 2
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    name, rc, _out = dispatch.run_claude("hello", 3)
    err = capsys.readouterr().err
    assert rc == 2 and "rc=2" in err and name in err


def test_run_claude_ok_no_stderr_noise(monkeypatch, capsys):
    """정상 발사는 저널을 더럽히지 않는다(양 상태)."""
    def fake_run(argv, **kw):
        class R: stdout = "once · x · 로그"; stderr = ""; returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    dispatch.run_claude("hello", 3)
    assert capsys.readouterr().err == ""


def test_resume_claude_builds_the_resume_only_argv(monkeypatch):
    """이슈 #746 P23 — resume_claude 는 model·effort·perm_mode·skip_perms 를
    안 준다(스파이크 실측: 하나라도 더 있으면 저장된 옵션 대신 그 값이 이겨
    새 id 의 사본이 뜬다). argv 마지막 칸이 곧 sessionId 다. woke 줄을 실어
    성공 갈래(판정 P43)를 태운다 — argv 조립 자체는 성공·실패 갈래와 무관하다.
    판정 P50 — cwd 는 필수 인자이고 그대로 argv 의 cwd 슬롯에 실린다(세션
    자기 폴더에서 이어져야 한다, `~` 로 안 떨어진다)."""
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        class R:
            stdout = "woke session 0f0e0d0c with its saved options (…)"
            stderr = ""
            returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    sid = "0f0e0d0c-1111-4222-8333-944455556666"
    ok, out = dispatch.resume_claude(sid, "PUMA 이어 띄우기", RESUME_CWD)
    assert ok and out == "woke session 0f0e0d0c with its saved options (…)"
    assert seen["argv"][-1] == sid
    assert seen["argv"][-7] == RESUME_CWD                      # cwd 슬롯(P50)
    assert seen["argv"][-6:-1] == ["-", "bg", "-", "-", "-"]   # model·mode·display·effort·perms 전부 기본


def test_resume_claude_failure_is_reported_but_not_recorded(monkeypatch, capsys):
    """rc≠0 은 (False, 출력) 이고 저널에 흔적을 남긴다 — 오늘 그대로다(판정
    P43 은 rc==0 인데 woke 줄이 없는 갈래만 다룬다). `_record_bg_id` 는
    성공(rc==0 이고 woke 줄이 이 세션을 이름 붙일 때)일 때만 부른다."""
    def fake_run(argv, **kw):
        class R: stdout = ""; stderr = "no such session"; returncode = 1
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    sid = "0f0e0d0c-1111-4222-8333-944455556666"
    ok, out = dispatch.resume_claude(sid, "hi", RESUME_CWD)
    err = capsys.readouterr().err
    assert not ok and "no such session" in out
    assert "rc=1" in err and sid in err


def test_resume_claude_records_the_woken_id_from_the_woke_line(monkeypatch):
    """판정 P43 — 성공은 `parse_woke_id(stdout+stderr) == session_id[:8]` 뿐이다
    (스파이크 실측 문구 「woke session <id8> with its saved options (…)」가 **이
    세션**을 이름 붙일 때). 성공하면 그 id8 로 `_record_bg_id` 를 정확히 한 번
    부른다."""
    recorded = []
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: recorded.append((bg, via)))

    def fake_run(argv, **kw):
        class R:
            stdout = "woke session 0f0e0d0c with its saved options (--dangerously-skip-permissions, …)"
            stderr = ""
            returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    sid = "0f0e0d0c-1111-4222-8333-944455556666"
    ok, _out = dispatch.resume_claude(sid, "hi", RESUME_CWD)
    assert ok
    assert recorded == [("0f0e0d0c", "resume")]


def test_resume_claude_old_wrapper_output_is_a_failure_and_records_the_stray(monkeypatch):
    """판정 P43(T8 리뷰 W4) — `~/bin/subexec-claude-run` 옛 사본은 resume 슬롯을
    통째로 무시하고 `$HOME` 에 이 프롬프트를 든 **새** 세션을 rc=0 으로 띄운다
    (woke 줄 없이 `backgrounded · <다른 id8> · …` 만 남는다). 그 rc=0 을 더는
    성공으로 접지 않는다 — 실패로 갈고, 그 고아 세션의 id8 을 "resume-stray"
    로 원장에 남겨 자동 정리가 거둬 가게 한다(여기서 멈추지는 않는다, 정리
    정책은 sweep 몫). P18 양 상태: 고아 id 는 기록되지만 `session_id[:8]` 로는
    아무것도 안 남는다."""
    recorded = []
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: recorded.append((bg, via)))

    def fake_run(argv, **kw):
        class R:
            stdout = "backgrounded · aaaaaaaa · subexec-171-resume\n  claude agents\n"
            stderr = ""
            returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    sid = "0f0e0d0c-1111-4222-8333-944455556666"
    ok, msg = dispatch.resume_claude(sid, "hi", RESUME_CWD)
    assert not ok
    assert "woke session" in msg and "0f0e0d0c" in msg   # 빠진 확인 줄의 이름
    assert "aaaaaaaa" in msg                              # 고아 id 도 이름 붙는다
    assert "backgrounded" in msg                          # 출력 head 도 실린다
    # 양 상태(P18): 고아는 기록되지만 요청한 세션 id8 로는 아무것도 안 남는다.
    assert recorded == [("aaaaaaaa", "resume-stray")]
    assert "0f0e0d0c" not in [bg for bg, _via in recorded]


def test_resume_claude_woke_line_for_a_different_session_is_a_failure(monkeypatch):
    """woke 줄이 있어도 **다른** 세션 id8 을 이름 붙이면 실패다 — 요청한
    세션이 깼다는 확인이 아니다. 판정 P43 은 `session_id[:8]` 일치까지
    요구한다(그냥 "woke 줄이 있다"가 아니라)."""
    recorded = []
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: recorded.append((bg, via)))

    def fake_run(argv, **kw):
        class R:
            stdout = "woke session bbbbbbbb with its saved options (…)"
            stderr = ""
            returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    sid = "0f0e0d0c-1111-4222-8333-944455556666"
    ok, msg = dispatch.resume_claude(sid, "hi", RESUME_CWD)
    assert not ok and "0f0e0d0c" in msg
    assert recorded == []                                 # 남의 woke id 를 우리 원장에 적지 않는다


def test_resume_claude_woke_line_on_stderr_only_is_success(monkeypatch):
    """CLI 가 확인 줄을 stderr 로 낼 수도 있다 — stdout 에 다른 안내가 먼저
    찍혀도(옛 `p.stdout or p.stderr` 는 stdout 이 비어있지 않으면 stderr 를
    통째로 버린다) 두 스트림을 합쳐서 찾아야 한다. 출력요약에도 stderr 내용이
    실려야 한다 — 합치지 않으면 안 보인다."""
    recorded = []
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: recorded.append((bg, via)))

    def fake_run(argv, **kw):
        class R:
            stdout = "안내: 세션 준비 중"
            stderr = "woke session 0f0e0d0c with its saved options (…)"
            returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    sid = "0f0e0d0c-1111-4222-8333-944455556666"
    ok, out = dispatch.resume_claude(sid, "hi", RESUME_CWD)
    assert ok and "woke session" in out
    assert recorded == [("0f0e0d0c", "resume")]


def test_record_bg_id_is_the_one_place_that_writes_the_ledger():
    """`_record_launch`(새 발사)와 `resume_claude`(이어 띄우기)가 같은
    `_record_bg_id` 를 공유한다 — `tracker.bg_launch_add` 는 멱등(INSERT OR
    IGNORE)이라 이미 있는 id 를 다시 적어도 안전하다(판정 P41). `_record_bg_id`
    는 `tracker` 를 함수 안에서 지연 import 하므로(dispatch 모듈 attribute 가
    아니다) 진짜(격리된 임시) DB 로 왕복까지 재야 확인된다."""
    import tracker
    dispatch._record_bg_id("0f0e0d0c", "resume")
    dispatch._record_bg_id("0f0e0d0c", "resume")          # 두 번째도 안전(멱등)
    dispatch._record_bg_id("", "resume")                  # 빈 값은 아예 안 쓴다
    conn = tracker.connect()
    try:
        rows = conn.execute("SELECT bg_id, via FROM bg_launch").fetchall()
    finally:
        conn.close()
    assert [tuple(r) for r in rows] == [("0f0e0d0c", "resume")]


def test_agents_all_raises_when_query_failed(monkeypatch):
    """`agents()` 와 같은 계약 — 못 물어본 것을 '없다'로 접지 않는다."""
    def fake_run(argv, **kw):
        class R: stdout = ""; stderr = "connection refused"; returncode = 1
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError):
        dispatch.agents_all()


def test_agents_all_passes_the_all_flag_and_parses_rows(monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        class R:
            stdout = ('[{"id":"0a1b2c3d","sessionId":"0a1b2c3d-x","name":"n",'
                      '"kind":"background","cwd":"/x","status":"","state":"done"}]')
            stderr = ""
            returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    rows = dispatch.agents_all()
    assert [r["id"] for r in rows] == ["0a1b2c3d"]
    assert seen["argv"][-3:] == ["agents", "--json", "--all"]


def test_agents_raises_when_query_failed(monkeypatch):
    """rc≠0·비JSON 을 빈 목록으로 접으면 살아 있는 세션이 전부 '종료됨'이 된다."""
    def fake_run(argv, **kw):
        class R: stdout = ""; stderr = "connection refused"; returncode = 1
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError):
        dispatch.agents()


def test_agents_parses_rows(monkeypatch):
    def fake_run(argv, **kw):
        class R:
            stdout = ('[{"id":"0a1b2c3d","sessionId":"0a1b2c3d-x","name":"n",'
                      '"kind":"background","cwd":"/x","status":"busy",'
                      '"state":"working"}]')
            stderr = ""
            returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    rows = dispatch.agents()
    assert [r["id"] for r in rows] == ["0a1b2c3d"]


def test_stop_session_judges_by_output_not_rc(monkeypatch):
    """`claude stop` 은 없는 id 에도 rc=0 이다 — rc 만 보면 안 멈춘 것을
    멈췄다고 말한다(실측)."""
    monkeypatch.setattr(dispatch, "stop_session", _REAL_STOP_SESSION)

    def make(stdout):
        def fake_run(argv, **kw):
            class R: pass
            R.stdout, R.stderr, R.returncode = stdout, "", 0
            return R()
        return fake_run
    monkeypatch.setattr(dispatch.subprocess, "run", make("stopped 0a1b2c3d"))
    ok, _out = dispatch.stop_session("0a1b2c3d")
    assert ok
    monkeypatch.setattr(dispatch.subprocess, "run",
                        make("No job matching '0a1b2c3d'."))
    ok, out = dispatch.stop_session("0a1b2c3d")
    assert not ok and "No job" in out


# ---- 이름 있는 벌의 발사 settings env(이슈 #20204 판 3 작업 4)
def _launch_argv(monkeypatch, **kw):
    """`_launch_now` 가 내보내는 argv — `subprocess.run` 을 가로채 받는다(루트 conftest 가 `run_claude` 의 발사를
    막는 것과 상관없이 몸통을 바로 부른다)."""
    seen = {}

    def fake_run(argv, **_kw):
        seen["argv"] = argv
        class R: stdout = "backgrounded · abcd1234 · x\n"; stderr = ""; returncode = 0
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    dispatch._launch_now("hello", 3, **kw)
    return seen["argv"]


def _env_slot(argv):
    import base64
    import json
    return json.loads(base64.b64decode(argv[-1]).decode("utf-8"))


def test_named_instance_bg_launch_carries_home_and_tree(monkeypatch, tmp_path):
    """① 이름 있는 벌의 bg 발사는 열 번째 자리(b64env)에 그 벌 뿌리와 트리를 싣는다 — 트리는 `WD_DIR` 이 아니라
    세션이 부르는 `CLI_ROOT` 를 편 자리다."""
    import config
    base = _launch_argv(monkeypatch)
    root = tmp_path / "pub-home"
    monkeypatch.setenv("WATCHDOG_HOME", str(root))
    monkeypatch.setattr(config, "INSTANCE", "pub")
    monkeypatch.setattr(config, "CLI_ROOT", "~/wd-pub")
    argv = _launch_argv(monkeypatch)
    assert len(argv) == len(base) + 1
    assert argv[:-1] == base
    assert _env_slot(argv) == {"WATCHDOG_HOME": str(root),
                               "WATCHDOG_TREE": os.path.realpath(os.path.expanduser("~/wd-pub"))}


def test_named_instance_caller_env_wins(monkeypatch, tmp_path):
    """호출자가 준 `extra_env` 값이 이긴다 — 벌 값은 빈 칸만 채운다."""
    import config
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "pub-home"))
    monkeypatch.setattr(config, "INSTANCE", "pub")
    argv = _launch_argv(monkeypatch, extra_env={"WATCHDOG_HOME": "/x/y", "TOK": "t"})
    env = _env_slot(argv)
    assert env["WATCHDOG_HOME"] == "/x/y" and env["TOK"] == "t"
    assert env["WATCHDOG_TREE"] == os.path.realpath(os.path.expanduser(config.CLI_ROOT))


def test_default_instance_launch_has_no_env_slot(monkeypatch):
    """② 기본 벌(`INSTANCE == ""`)은 열 번째 자리가 없다 — argv 가 지금과 글자 그대로 같다."""
    import config
    monkeypatch.setattr(config, "INSTANCE", "")
    assert dispatch.instance_env() is None
    argv = _launch_argv(monkeypatch)
    want, _ = dispatch.claude_run.build_argv("hello", 3)
    assert argv == want


def test_named_instance_once_launch_has_no_env_slot(monkeypatch, tmp_path):
    """③ once(1턴)는 이름 있는 벌이어도 자리가 없다 — 콘솔 env 를 그대로 물려받는다."""
    import config
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "pub-home"))
    monkeypatch.setattr(config, "INSTANCE", "pub")
    argv = _launch_argv(monkeypatch, once=True)
    want, _ = dispatch.claude_run.build_argv("hello", 3, once=True)
    assert argv == want


# ---- 세션이 끊을 선(이슈 #20692)
def test_ctx_max_rides_the_session_env(monkeypatch, tmp_path):
    """상한 % 는 토큰으로 바뀌어 세션 env 에 실린다. 안 주거나 once 면 자리가 없다."""
    import config
    monkeypatch.setattr(config, "INSTANCE", "")
    base = _launch_argv(monkeypatch)
    for pct, want in ((40, "400000"), (70, "700000")):
        argv = _launch_argv(monkeypatch, ctx_max=pct)
        assert argv[:-1] == base and _env_slot(argv) == {"ESQ_CTX_BUDGET": want}
    assert _launch_argv(monkeypatch, ctx_max=40, once=True) == _launch_argv(monkeypatch, once=True)
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "pub-home"))
    monkeypatch.setattr(config, "INSTANCE", "pub")
    assert set(_env_slot(_launch_argv(monkeypatch, ctx_max=40))) == {"ESQ_CTX_BUDGET", "WATCHDOG_HOME", "WATCHDOG_TREE"}
