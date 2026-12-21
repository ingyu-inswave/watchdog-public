"""새 대화 띄우기(이슈 #20544, 설계서 4.2) — `POST /talk/new`, 대화용 발사문 꼬리, 세션 이름, 못 띄움 기록, 설정 다섯.

세션은 띄우지 않는다 — `dispatch.run_claude` 대역이 받은 발사문과 칸을 본다."""
import base64
import json
import re
import sqlite3
import subprocess
import threading
import urllib.error
import urllib.request

import pytest

import batch
import claude_run
import config
import console
import defaults
import dispatch
import issue_file
import issues
import launchgate
import notify
import plainchat
import prompt_pieces
import repos
import sessguard
import team_fixture
import tracker
from helpers import FAKE_LAUNCH_CWD, LiveConsole, launch_from_registry

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
OK_OUT = "backgrounded · deadbeef · x"
SID = "aaaaaaaa-1111-4222-8333-944455556666"


@pytest.fixture(autouse=True)
def _rules(monkeypatch):
    """비밀값 규칙은 패턴만 쓴다 — 이 머신의 실제 비밀 값 파일을 시험이 읽지 않는다."""
    import teampromote
    monkeypatch.setattr(plainchat, "_rules", lambda: teampromote._secret_rules(values=[]))


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


class Runs(list):
    """`run_claude` 대역 — 부를 때마다 `{"prompt", "cwd", "display", …}` 를 쌓고 `out` 을 돌려준다. `out` 이 예외면 던진다."""
    rc, out = 0, OK_OUT

    def __call__(self, prompt, seq, **kw):
        self.append({"prompt": prompt, "seq": seq, **kw})
        if isinstance(self.out, Exception):
            raise self.out
        return (kw.get("display") or "x", self.rc, self.out)


@pytest.fixture
def runs(monkeypatch):
    r = Runs()
    monkeypatch.setattr(dispatch, "run_claude", r)
    monkeypatch.setattr(dispatch, "agents", lambda: [])      # 다시 띄우기는 산 목록을 먼저 본다
    return r


def _new(text="배포 로그 좀 봐 줘", files=(), nonce="nonce-0001", **fields):
    form = {"text": [text], "nonce": [nonce], "repo": ["none"], **{k: [v] for k, v in fields.items()}}
    return plainchat.handle_new(form, [{"name": "files", "filename": n, "data": d} for n, d in files])


def _chats(conn):
    return [r["id"] for r in conn.execute("SELECT id FROM issue WHERE kind='chat' ORDER BY id")]


def _tail(prompt):
    return prompt.partition(plainchat.TAIL_HEAD)[2]


# ── 발사문 ──────────────────────────────────────────────────────────────────

def test_prompt_is_the_human_text_then_the_four_point_tail(conn, runs):
    code, obj = _new("배포 로그 좀 봐 줘\n어제 것부터")
    iid = obj["id"]
    assert (code, obj) == (200, {"ok": True, "id": iid, "loc": f"/talk/{iid}"})
    prompt = runs[0]["prompt"]
    assert prompt.startswith("배포 로그 좀 봐 줘\n어제 것부터\n\n" + plainchat.TAIL_HEAD)
    tail = _tail(prompt)
    for word in ("이슈가 아니라 대화다", "한 문장", "워크트리", f"{{wd_bin}}/merge-request {iid} ", "기준 브랜치에 바로 커밋하지",
                 "대화에서 바로 묻는다", f"{{wd_bin}}/issue-ask {iid} ", "「이슈로 바꾸기」", f"{{wd_bin}}/talk-to-issue {iid} "):
        assert word in tail, word
    assert re.findall(r"^(\d)\. ", tail, re.M) == ["1", "2", "3", "4"]
    for word in ("issue-close", "합격선 안", "issue-report", "issue-followup", "## 예산"):
        assert word not in prompt, word


def test_human_placeholders_stay_as_typed(conn, runs):
    """사람이 쓴 `{wd_bin}` 은 실행기의 채우기를 지나도 글자 그대로고, 꼬리의 것은 채워진다."""
    _new("`{wd_bin}/issue-log` 가 뭐야? {{wd_dir}} 도")
    sent = prompt_pieces.fill_machine(runs[0]["prompt"])
    assert sent.startswith("`{wd_bin}/issue-log` 가 뭐야? {{wd_dir}} 도\n")
    assert f"{config.CLI_BIN}/merge-request" in _tail(sent) and "{wd_bin}" not in _tail(sent)


def test_64kb_text_is_whole_and_fits_one_argument(conn, runs):
    text = ("가나다라마바사 " * 3000)[: 64 * 1024 // 3].strip() + " 끝"
    assert len(text.encode()) > 55 * 1024
    _code, obj = _new(text)
    assert runs[0]["prompt"].startswith(text) and tracker.get(conn, obj["id"])["body"] == text
    argv, _n = claude_run.build_argv(prompt_pieces.fill_machine(runs[0]["prompt"]), "i1x1", "/tmp", display="이름")
    assert max(len(a) for a in argv) < 128 * 1024          # 커널의 인자 하나 상한(MAX_ARG_STRLEN)


def test_text_over_the_limit_is_refused_before_anything_is_made(conn, runs):
    code, obj = _new("가" * (plainchat.TEXT_MAX // 3 + 1))
    assert code == 413 and not obj["ok"] and "파일로" in obj["error"]
    assert runs == [] and _chats(conn) == []


def test_text_that_looks_like_an_option_is_not_parsed_as_one(conn, runs):
    """발사문은 `claude` 의 위치 인자다 — 「-」로 시작하면 옵션으로 읽힌다."""
    _new("- 첫째 줄\n- 둘째 줄")
    assert not runs[0]["prompt"].startswith("-") and runs[0]["prompt"].strip().startswith("- 첫째 줄\n- 둘째 줄")


def test_files_only_is_enough_and_files_are_saved_before_launch(conn, runs, monkeypatch):
    seen = []

    def launch(c, iid, row, opts, prompt):
        seen.append([r["name"] for r in tracker.files_for(c, iid)])
        return issues.LaunchResult("ok", bg="deadbeef")

    real = issues._launch_core
    monkeypatch.setattr(issues, "_launch_core", lambda *a: launch(*a) and real(*a))
    code, obj = _new("", files=[("화면.png", PNG), ("a.log", b"line\n")])
    assert code == 200 and obj["ok"] and sorted(seen[0]) == ["a.log", "화면.png"]
    prompt, iid = runs[0]["prompt"], obj["id"]
    head = prompt.partition(plainchat.TAIL_HEAD)[0]
    for row in tracker.files_for(conn, iid):
        assert issue_file.path_for(iid, row["id"]) in head
    assert "첨부 이미지 1장" in head and "첨부 파일 1개" in head
    assert tracker.get(conn, iid)["title"].startswith("파일 2개")


def test_nothing_to_send_is_400_and_makes_no_row(conn, runs):
    code, obj = _new("  \n ")
    assert code == 400 and not obj["ok"] and obj["error"] and _chats(conn) == [] and runs == []


@pytest.mark.parametrize("bad", [{"repo": "../x"}, {"model": "gpt"}, {"effort": "huge"}, {"nonce": ""}, {"nonce": "a b"}])
def test_bad_fields_make_no_row(conn, runs, bad):
    code, obj = _new(**bad)
    assert code == 400 and not obj["ok"] and _chats(conn) == [] and runs == []


def test_missing_nonce_is_400(conn, runs):
    """빈 열쇠는 두 번 누름 막이를 끈다 — 칸이 아예 없어도 같다."""
    code, obj = plainchat.handle_new({"text": ["안녕하세요 여러분"], "repo": ["none"]}, [])
    assert code == 400 and not obj["ok"] and "열쇠" in obj["error"] and _chats(conn) == [] and runs == []


def test_one_bad_file_makes_no_row(conn, runs):
    code, obj = _new(files=[("빈.txt", b"")])
    assert code == 400 and "빈.txt" in obj["error"] and _chats(conn) == [] and runs == []


# ── 한 번만 ─────────────────────────────────────────────────────────────────

def test_same_nonce_twice_launches_once(conn, runs):
    a, b = _new(), _new()
    assert a == b and a[1]["ok"] and len(runs) == 1 and len(_chats(conn)) == 1


def test_same_nonce_from_two_threads_launches_once(conn, runs, monkeypatch):
    """둘째 요청은 첫 발사가 끝날 때까지 기다렸다가 같은 주소를 준다. 첨부도 겹치지 않는다."""
    started, go = threading.Event(), threading.Event()

    def slow(prompt, seq, **kw):
        started.set()
        assert go.wait(10)
        return runs(prompt, seq, **kw)

    monkeypatch.setattr(dispatch, "run_claude", slow)
    got = []
    ts = [threading.Thread(target=lambda: got.append(_new(files=[("a.log", b"x")]))) for _ in range(2)]
    ts[0].start()
    assert started.wait(10)
    ts[1].start()
    ts[1].join(0.3)
    assert ts[1].is_alive()                      # 아직 모르는 결과를 「됐다」고 답하지 않는다
    go.set()
    for t in ts:
        t.join(10)
    assert len(got) == 2 and got[0] == got[1] and got[0][1]["ok"]
    assert len(runs) == 1 and len(_chats(conn)) == 1 and len(tracker.files_for(conn, got[0][1]["id"])) == 1


def test_resent_nonce_of_a_chat_that_never_started_starts_it(conn, runs):
    """행만 서고 콘솔이 죽었다 — 화면이 같은 열쇠로 다시 보내면 그 대화를 띄운다."""
    iid, _made = plainchat.create(conn, "배포 로그 좀 봐 줘", repo="none", nonce="nonce-0001")
    code, obj = _new(files=[("a.log", b"x")])
    assert (code, obj["ok"], obj["id"]) == (200, True, iid)
    assert len(runs) == 1 and len(tracker.files_for(conn, iid)) == 1


def test_resent_nonce_of_a_failed_chat_tells_the_failure_without_a_second_try(conn, runs):
    runs.rc, runs.out = 1, "boom"
    a, b = _new(), _new()
    assert a == b and not a[1]["ok"] and a[1]["fail_kind"] == "glitch" and len(runs) == 1


def test_start_twice_launches_once(conn, runs):
    _code, obj = _new()
    assert plainchat.start(conn, obj["id"]) == {"ok": True, "id": obj["id"], "fail_kind": "", "error": ""}
    assert len(runs) == 1


# ── 이름·상한·폴더 ──────────────────────────────────────────────────────────

def test_session_is_named_after_the_chat(conn, runs):
    _code, obj = _new("lg타워 ip 바뀌었어? 확인해 줘")
    assert runs[0]["display"] == "lg타워 ip 바뀌었어?" == tracker.get(conn, obj["id"])["title"]
    _new("#20485 는 어떻게 됐어?", nonce="nonce-0002")
    assert runs[1]["display"] == "20485 는 어떻게 됐어?"        # 「#번호」로 시작하면 남의 이슈 세션 이름이 된다
    _new("이 함수가 왜 이렇게 느린지 한번 같이 봐 주면 좋겠는데 시간이 날 때 확인해 주세요 고마워요", nonce="nonce-0003")
    assert 0 < len(runs[2]["display"]) <= claude_run.DISPLAY_LIMIT


def test_session_cap_and_account_room_do_not_hold_a_new_chat(conn, runs, monkeypatch):
    """사람이 누른 것이다 — 자동 발사의 문 둘을 묻지도 않는다."""
    for name in ("block", "acct_block"):
        monkeypatch.setattr(launchgate, name, lambda *a, **k: pytest.fail("자동 발사의 문을 물었다"))
    assert _new()[1]["ok"] and len(runs) == 1


def test_repo_none_runs_in_the_neutral_folder(conn, runs, monkeypatch, tmp_path):
    neutral = tmp_path / "neutral"
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(neutral))
    launch_from_registry(monkeypatch, conn, tmp_path, key="edge")
    _new()
    _new(nonce="nonce-0002", repo="edge")
    assert [r["cwd"] for r in runs] == [str(neutral), str(tmp_path)]
    assert "repo:none" in tracker.get(conn, _chats(conn)[0])["tags"]


def test_untrusted_workspace_is_a_trust_failure(conn, runs):
    runs.rc, runs.out = 1, "Workspace not trusted. Run `claude` in it first."
    code, obj = _new()
    iid = obj["id"]
    assert code == 200 and obj["loc"] == f"/talk/{iid}" and not obj["ok"] and obj["fail_kind"] == "trust"
    row = plainchat.get(conn, iid)
    assert (row["fail_kind"], row["turn"], row["body"]) == ("trust", "", "배포 로그 좀 봐 줘")
    assert "not trusted" in row["fail_text"] and obj["error"] == row["fail_text"]
    runs.rc, runs.out = 0, OK_OUT
    assert plainchat.start(conn, iid)["ok"] and runs[1]["prompt"] == runs[0]["prompt"]
    row = plainchat.get(conn, iid)
    assert (row["fail_kind"], row["fail_text"], row["turn"]) == ("", "", "work")


def test_folder_refusals_before_the_cli(conn, runs, monkeypatch, tmp_path):
    """CLI 를 부르기 전에 관제소가 거절하는 폴더 — 신뢰가 없거나, 꺼졌거나, 등록에 없다. 다른 폴더를 고르면 풀리므로 모두 `trust`
    이고, 글은 남아 폴더를 바꿔 다시 띄운다."""
    launch_from_registry(monkeypatch, conn, tmp_path, key="edge")
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: False)
    a = _new(repo="edge")[1]
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: True)
    repos.set_enabled(conn, "edge", False)
    b = _new(repo="edge", nonce="nonce-0002")[1]
    c = _new(repo="gone", nonce="nonce-0003")[1]
    assert [x["fail_kind"] for x in (a, b, c)] == ["trust"] * 3 and runs == []
    assert len(_chats(conn)) == 3 and "꺼져 있다" in b["error"] and "등록되지 않았다" in c["error"]
    assert plainchat.get(conn, c["id"])["body"] == "배포 로그 좀 봐 줘"
    conn.execute("UPDATE issue SET tags='repo:none' WHERE id=?", (c["id"],))
    conn.commit()
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "neutral"))
    assert plainchat.start(conn, c["id"])["ok"] and runs[0]["prompt"].startswith("배포 로그 좀 봐 줘\n")


@pytest.mark.parametrize("out, rc", [("", 0), (RuntimeError("timeout"), 0), ("ssh: no route", 255)])
def test_other_failures_are_glitches(conn, runs, out, rc):
    runs.rc, runs.out = rc, out
    obj = _new(files=[("a.log", b"x")])[1]
    assert not obj["ok"] and obj["fail_kind"] == "glitch" and obj["error"]
    maybe = not rc                                   # 떴는지 모르면 그렇게 말한다 — 다시 누르면 둘이 될 수 있다
    assert ("떠 있을 수도 있다" in obj["error"]) == maybe
    assert any(r["text"].startswith(issues.LAUNCH_FAIL_HEAD) for r in tracker.logs(conn, obj["id"]))
    runs.rc, runs.out = 0, OK_OUT
    assert plainchat.start(conn, obj["id"])["ok"]
    assert "첨부 파일 1개" in runs[-1]["prompt"]


LEAK = "hunter2-very-secret 이 비번이야, 접속이 왜 안 돼?"


def _argv(prompt, ssh, monkeypatch):
    """실제 명령줄 — 접두를 짧게 둬 200자 안에 라벨과 발사문이 들게 한다(긴 접두가 새는 것을 우연히 가리지 않게)."""
    monkeypatch.setattr(claude_run, "SSH", ["ssh", "h"] if ssh else ["sh", "-c", "eval"])
    monkeypatch.setattr(claude_run, "WRAPPER", "w")
    return claude_run.build_argv(prompt, "i1x1", "/w", display="이름")[0]


def _no_leak(text):
    b64 = base64.b64encode(LEAK.encode()).decode()
    assert text and "hunter2" not in text and b64[:12] not in text and "subexec" not in text, text


@pytest.mark.parametrize("ssh", [True, False])
@pytest.mark.parametrize("exc", [lambda argv: subprocess.TimeoutExpired(argv, 20), lambda argv: subprocess.CalledProcessError(1, argv)])
def test_launch_exceptions_do_not_spill_the_first_text(conn, runs, monkeypatch, ssh, exc):
    """`subprocess` 예외의 글은 명령줄 전체다 — 라벨에 첫 글의 낱말이 맨글자로, 뒤에 발사문 base64 가 있다."""
    runs.out = exc(_argv(LEAK, ssh, monkeypatch))
    assert "hunter2" in str(runs.out)[:200]
    _code, obj = _new(LEAK)
    assert not obj["ok"] and obj["fail_kind"] == "glitch" and "떠 있을 수도 있다" in obj["error"]
    _no_leak(obj["error"])
    _no_leak(plainchat.get(conn, obj["id"])["fail_text"])
    logs = [r["text"] for r in tracker.logs(conn, obj["id"]) if r["text"].startswith(issues.LAUNCH_FAIL_HEAD)]
    assert len(logs) == 1
    _no_leak(logs[0])
    _no_leak(issues._auto_launch(conn, obj["id"], None))            # 사건이 깨우는 길의 결과 줄도 기록에 남는다


def test_retry_after_an_unrecorded_launch_attaches_instead_of_launching(conn, runs, monkeypatch):
    real = tracker.add_session

    def broken(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(tracker, "add_session", broken)
    obj = _new(model="fable")[1]
    iid = obj["id"]
    assert not obj["ok"] and plainchat.get(conn, iid)["fail_bg"] == "deadbeef"
    again = plainchat.start(conn, iid)                              # 아직 못 적는다 — 그래도 새로 띄우지 않는다
    assert not again["ok"] and len(runs) == 1 and plainchat.get(conn, iid)["fail_bg"] == "deadbeef"
    monkeypatch.setattr(tracker, "add_session", real)
    assert plainchat.start(conn, iid)["ok"] and len(runs) == 1
    rows, row = tracker.sessions_for(conn, iid), plainchat.get(conn, iid)
    assert [(r["bg_id"], r["model"], r["origin"]) for r in rows] == [("deadbeef", "fable", "launch")]
    assert (row["fail_kind"], row["fail_bg"], row["turn"]) == ("", "", "work")


def _live_row(conn, iid, *, bg="deadbeef", sid=SID, name=None, late=1, pid="7"):
    made = plainchat._parse(tracker.get(conn, iid)["created"]).timestamp() * 1000
    return {"id": bg, "sid": sid, "name": plainchat.session_name(tracker.get(conn, iid)["title"]) if name is None else name,
            "kind": "background", "cwd": "", "state": "working", "status": "", "pid": pid, "startedAt": str(int(made) + late)}


def _broken_after_attach(monkeypatch):
    """세션 행까지 적은 뒤 발사가 예외로 진다 — 떴는데 못 띄움으로 남는다."""
    def boom(*a, **k):
        raise RuntimeError("add_session 뒤의 탈")
    monkeypatch.setattr(tracker, "src_mid_now", boom)


def test_retry_does_not_launch_over_an_attached_live_session(conn, runs, monkeypatch):
    with monkeypatch.context() as m:
        _broken_after_attach(m)
        iid = _new()[1]["id"]
    assert plainchat.get(conn, iid)["fail_kind"] == "glitch" and len(tracker.sessions_for(conn, iid)) == 1 and len(runs) == 1

    def unread():
        raise RuntimeError("ssh")
    monkeypatch.setattr(dispatch, "agents", unread)
    res = plainchat.start(conn, iid)                                # 모르면 띄우지 않는다
    row = plainchat.get(conn, iid)
    assert (res["ok"], res["error"], row["fail_kind"], row["turn"]) == (False, plainchat.UNSURE_TEXT, "glitch", "") and len(runs) == 1
    monkeypatch.setattr(dispatch, "agents", lambda: [_live_row(conn, iid, name="")])
    assert plainchat.start(conn, iid)["ok"] and len(runs) == 1
    row = plainchat.get(conn, iid)
    assert (row["fail_kind"], row["fail_text"], row["turn"]) == ("", "", "work") and len(tracker.sessions_for(conn, iid)) == 1


def test_retry_launches_when_the_attached_session_is_dead(conn, runs, monkeypatch):
    with monkeypatch.context() as m:
        _broken_after_attach(m)
        iid = _new()[1]["id"]
    monkeypatch.setattr(dispatch, "agents", lambda: [_live_row(conn, iid, pid="")])     # 목록에 남은 죽은 행
    assert plainchat.start(conn, iid)["ok"] and len(runs) == 2


def test_retry_attaches_a_session_that_was_never_recorded(conn, runs, monkeypatch):
    """발사가 시한을 넘겨 번호를 못 남겼는데 세션은 떠 있다 — 이름으로 찾아 붙인다. 남의 세션은 붙이지 않는다."""
    runs.out = RuntimeError("timeout")
    iid, other = _new()[1]["id"], _new("다른 이야기를 하자", nonce="nonce-0002")[1]["id"]
    runs.out = OK_OUT
    monkeypatch.setattr(dispatch, "agents", lambda: [_live_row(conn, iid)])
    assert plainchat.start(conn, iid)["ok"] and len(runs) == 2
    assert [s["bg_id"] for s in tracker.sessions_for(conn, iid)] == ["deadbeef"]
    strangers = [_live_row(conn, other, bg="deadbeef"),             # 이미 다른 대화에 붙었다
                 _live_row(conn, other, bg="0000000a", late=-1000), _live_row(conn, other, bg="0000000b", name="딴 이름"),
                 _live_row(conn, other, bg="0000000c", pid="")]
    monkeypatch.setattr(dispatch, "agents", lambda: strangers)
    runs.out = "backgrounded · 0000000d · x"
    assert plainchat.start(conn, other)["ok"] and len(runs) == 3


def test_launch_cut_off_by_a_restart_is_checked_too(conn, runs, monkeypatch):
    """띄우는 도중 콘솔이 죽어 「작업 중」만 남은 대화를 같은 열쇠로 다시 보냈다."""
    iid, _m = plainchat.create(conn, "배포 로그 좀 봐 줘", repo="none", nonce="nonce-0001")
    plainchat._set(conn, iid, turn="work", turn_at=plainchat._ts())
    monkeypatch.setattr(dispatch, "agents", lambda: [_live_row(conn, iid)])
    assert _new()[1] == {"ok": True, "id": iid, "loc": f"/talk/{iid}"} and runs == []
    assert [s["bg_id"] for s in tracker.sessions_for(conn, iid)] == ["deadbeef"]


def test_chat_cannot_be_archived_while_it_is_starting(conn, runs, monkeypatch):
    def launch(prompt, seq, **kw):
        c = tracker.connect()
        try:
            with pytest.raises(plainchat.Refused):
                plainchat.archive(c, _chats(c)[0])
        finally:
            c.close()
        return runs(prompt, seq, **kw)
    monkeypatch.setattr(dispatch, "run_claude", launch)
    assert _new()[1]["ok"] and len(runs) == 1


def test_start_refuses_what_is_not_a_chat(conn, runs):
    with pytest.raises(plainchat.Refused) as e:
        plainchat.start(conn, 999999)
    assert e.value.code == 404
    iid, _m = plainchat.create(conn, "안녕하세요 여러분", repo="none", nonce="n")
    plainchat.promote(conn, iid, "이슈 제목")
    with pytest.raises(plainchat.Refused):
        plainchat.start(conn, iid)
    assert runs == []


# ── 모델·effort ─────────────────────────────────────────────────────────────

def test_model_and_effort_order(conn, runs):
    """고른 값, 설정 `chat.*`, 세션 발사 기본값 차례. 고른 값은 다시 띄울 때도 남는다."""
    tracker.setting_set(conn, "launch.model", "sonnet")
    tracker.setting_set(conn, "launch.effort", "low")
    tracker.setting_set(conn, "launch.ctx_max", "55")
    _new()
    tracker.setting_set(conn, "chat.model", "opus")
    tracker.setting_set(conn, "chat.effort", "high")
    _new(nonce="nonce-0002")
    runs.rc = 1
    iid = _new(nonce="nonce-0003", model="fable", effort="max")[1]["id"]
    runs.rc = 0
    plainchat.start(conn, iid)
    assert [(r["model"], r["effort"]) for r in runs] == [("sonnet", "low"), ("opus", "high"), ("fable", "max"), ("fable", "max")]
    assert tracker.sessions_for(conn, iid)[0]["ctx_max"] == 55


# ── 꼬리의 갈래 ─────────────────────────────────────────────────────────────

def test_tail_of_a_team_repo_goes_through_an_issue(conn, runs):
    team_fixture.joined(conn)
    repos.add(conn, "edge", github="acme/edge", base="develop")
    conn.execute("UPDATE repo SET team=1 WHERE key='edge'")
    conn.commit()
    iid, _m = plainchat.create(conn, "로그인 화면이 하얗게 떠요", repo="edge", nonce="n1")
    tail = plainchat.tail(iid)
    order = [tail.index(w) for w in (f"{{wd_bin}}/talk-to-issue {iid} ", f"{{wd_bin}}/issue-promote-ask {iid}",
                                     "{wd_bin}/commit-renumber ", "{wd_bin}/merge-request <새 번호> ")]
    assert order == sorted(order) and f"merge-request {iid} " not in tail
    other, _m = plainchat.create(conn, "관제소 화면 글자가 작아요", repo="watchdog", nonce="n2")
    assert f"{{wd_bin}}/merge-request {other} " in plainchat.tail(other)


def test_promote_hint_setting_turns_the_fourth_point(conn):
    iid, _m = plainchat.create(conn, "관제소 화면 글자가 작아요", repo="none", nonce="n")
    assert plainchat.promote_hint(conn) is True and "한 번 권한다" in plainchat.tail(iid)
    tracker.setting_set(conn, "chat.promote_hint", "0")
    assert plainchat.promote_hint(conn) is False
    assert "한 번 권한다" not in plainchat.tail(iid) and "권하지 않는다" in plainchat.tail(iid)


def test_issue_tail_is_untouched_and_a_promoted_chat_gets_it(conn):
    iid, _m = plainchat.create(conn, "관제소 화면 글자가 작아요", repo="none", nonce="n")
    assert issues._tail_mode(tracker.get(conn, iid)) == "chat"
    plainchat.promote(conn, iid, "글자 크기 고치기")
    row = tracker.get(conn, iid)
    assert issues._tail_mode(row) == "do" and "issue-close" in issues.followup_block(iid, 70, 0, mode=issues._tail_mode(row))


# ── 사건 깨우기(`issues._auto_launch`)와 이름을 고치는 다른 길 ──────────────

@pytest.fixture
def quiet(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append((kind, title)) or True)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    return sent


def test_merge_wakes_a_chat_with_the_chat_tail_and_name(conn, runs, quiet):
    """본문의 주소(사람이 물어본 것)를 두드려 막지도, 이슈 발사문을 싣지도 않는다."""
    iid, _m = plainchat.create(conn, "http://127.0.0.1:1/x 이 왜 안 열려? 고쳐 줘", repo="none", nonce="n")
    src = tracker.create(conn, "머지될 이슈", size="S")
    tracker.add_dep(conn, iid, src)
    tracker.add_log(conn, iid, "[머지] 로그인 고침을 올렸다")
    conn.execute("UPDATE issue SET tags=tags||? WHERE id=?", ("," + batch.WAIT_MERGE_TAG, iid))
    conn.commit()
    assert batch.resume_on_merge(src, "a1b2c3d4e5f60718", branch="b", conn=conn)[0] == 1
    run, title = runs[0], tracker.get(conn, iid)["title"]
    assert run["display"] == title and "#" not in title
    head, _sep, tail = run["prompt"].partition(plainchat.TAIL_HEAD)
    assert _sep and "대화에서 바로 묻는다" in tail
    assert "이 왜 안 열려? 고쳐 줘" in head and "로그인 고침을 올렸다" in head
    for word in ("issue-close", "합격선", "issue-report", "리포트:"):
        assert word not in head, word
    assert not any("프리플라이트" in r["text"] for r in tracker.logs(conn, iid))


def test_wake_prompt_of_a_huge_first_text_still_fits(conn, runs):
    iid, _m = plainchat.create(conn, "가" * (plainchat.TEXT_MAX // 3), repo="none", nonce="n")
    for i in range(12):
        tracker.add_log(conn, iid, "나" * 900)
    prompt = issues.session_prompt(tracker.get(conn, iid))
    assert len(prompt.encode()) < 90 * 1024 and "{wd_bin}/issue" in prompt


def test_relay_facts_name_has_no_number(conn):
    iid, _m = plainchat.create(conn, "배포 얘기를 좀 하자", repo="none", nonce="n")
    facts = json.loads(issues.handle_api_relay_facts(iid)[1])
    assert facts["next_name"] == "배포 얘기를 좀 하자" and facts["pan"] is None


def _state(tmp_path, monkeypatch, name):
    d = tmp_path / "jobs" / SID[:8]
    d.mkdir(parents=True)
    monkeypatch.setattr(claude_run, "JOBS_DIR", str(tmp_path / "jobs"))
    (d / "state.json").write_text(json.dumps({"name": name, "nameSource": "auto"}), encoding="utf-8")
    return lambda: json.loads((d / "state.json").read_text(encoding="utf-8"))


def test_attach_names_the_session_after_the_chat(conn, monkeypatch, tmp_path):
    """붙이기가 대화를 주로 삼으면 `#번호` 대신 대화 이름이다. 이슈를 떼고 대화가 남아도 같다."""
    iid, _m = plainchat.create(conn, "배포 얘기를 좀 하자", repo="none", nonce="n")
    state = _state(tmp_path, monkeypatch, "#77 옛 이름")
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(claude_run, "session_meta", lambda bg, agents=None: {"sid": SID, "name": "x"})
    out = issues._attach_core(iid, SID[:8], "attach", "")
    assert out["code"] == 200 and out["renamed"] and (state()["name"], state()["nameSource"]) == ("배포 얘기를 좀 하자", "user")
    other = tracker.create(conn, "다른 이슈", size="S")
    issues._attach_core(other, SID[:8], "attach", "")
    out = issues._attach_core(other, SID[:8], "", "1")
    assert out["primary"] == iid and state()["name"] == "배포 얘기를 좀 하자"


def test_set_session_name_contract(tmp_path, monkeypatch):
    state = _state(tmp_path, monkeypatch, "가")
    path = tmp_path / "jobs" / SID[:8] / "state.json"
    assert claude_run.set_session_name(SID[:8], "나") and state()["name"] == "나"
    before = path.stat().st_mtime_ns
    assert claude_run.set_session_name(SID[:8], "나") and path.stat().st_mtime_ns == before      # 이미 그 이름이면 안 건드린다
    assert not claude_run.set_session_name(SID[:8], "") and not claude_run.set_session_name("not-hex!", "나")
    path.write_text("[]", encoding="utf-8")
    assert not claude_run.set_session_name(SID[:8], "다")


# ── 처음 폴더와 설정 ────────────────────────────────────────────────────────

@pytest.fixture
def two_repos(conn, monkeypatch, tmp_path):
    launch_from_registry(monkeypatch, conn, tmp_path, key="edge")
    repos.add(conn, "claude", github="example-org/claude", base="main")
    repos.bind(conn, "claude", "local", str(tmp_path))
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "neutral"))


def _used(conn, repo, nonce):
    plainchat.create(conn, "배포 얘기를 좀 하자", repo=repo, nonce=nonce)


def test_pick_repo(conn, two_repos, tmp_path):
    pick = plainchat.pick_repo
    assert (pick(conn, "edge"), pick(conn, None), pick(conn, ""), pick(conn, "none")) == ("edge", "none", "none", "none")
    _used(conn, "edge", "a")
    _used(conn, "claude", "b")
    assert (pick(conn, "edge"), pick(conn, None)) == ("edge", "claude")
    repos.set_enabled(conn, "claude", False)
    assert (pick(conn, "claude"), pick(conn, None)) == ("edge", "edge")     # 꺼진 저장소는 안 준다 — 그 앞에 쓴 폴더
    repos.set_enabled(conn, "claude", True)
    _used(conn, "none", "c")
    assert (pick(conn, None), pick(conn, "edge")) == ("none", "edge")
    tracker.setting_set(conn, "chat.start_dir", "last")
    assert pick(conn, "edge") == "none"
    tracker.setting_set(conn, "chat.start_dir", "none")
    assert pick(conn, "edge") == "none"
    assert not (tmp_path / "neutral").exists()                              # 고르기만으로 폴더를 만들지 않는다


def test_settings(conn):
    got = {k: (defaults.spec(k).label, defaults.spec(k).default, [lb for _v, lb in defaults.spec(k).options])
           for k in defaults.keys("chat")}
    same = "세션 발사 기본값과 같게"
    assert got == {
        "chat.start_dir": ("새 대화의 폴더", "scope", ["보고 있는 저장소", "마지막에 쓴 폴더", "저장소 없음"]),
        "chat.model": ("새 대화의 모델", "", [same, *claude_run.MODELS]),
        "chat.effort": ("새 대화의 effort", "", [same, *claude_run.EFFORT_LEVELS]),
        "chat.outside": ("관제소 밖에서 연 세션", "both", ["함께 보인다", "터미널만 보인다", "보이지 않는다"]),
        "chat.promote_hint": ("코드를 고치기 시작하면 이슈로 바꾸기 권하기", "1", ["권한다", "권하지 않는다"]),
        "chat.answer_push": ("안 보고 있을 때 온 답의 폰 알림", "1", ["보낸다", "보내지 않는다"])}
    # 폰 하단 끝 단추는 「화면·동작」 카드로 옮겼다(이슈 #20564 판단 18) — 열쇠와 저장값은 그대로
    assert defaults.spec("chat.phone_slot").group == "ui"
    assert dict(defaults.GROUPS)["chat"] == "대화"
    assert plainchat.answer_push(conn) is True
    tracker.setting_set(conn, "chat.answer_push", "0")
    assert plainchat.answer_push(conn) is False


# ── 라우트 ──────────────────────────────────────────────────────────────────

def _post(base, fields, files=(), ctype=None, path="/talk/new"):
    b, out = "----wdtest", []
    for k, v in fields.items():
        out.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for name, data in files:
        out.append(f'--{b}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n\r\n'.encode() + data + b"\r\n")
    body = b"".join(out) + f"--{b}--\r\n".encode()
    req = urllib.request.Request(base + path, data=body, method="POST",
                                 headers={"Content-Type": ctype or f"multipart/form-data; boundary={b}"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_route(conn, runs, monkeypatch):
    r = console.POST_ROUTES.resolve("POST", "/talk/new")
    assert (r.auth, r.body, r.resp, r.name) == ("field", "multipart", "json", "/talk/new")
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    cleared = []
    monkeypatch.setattr(console, "invalidate_agents", lambda: cleared.append(1))
    form = {"text": "배포 로그\r\n좀 봐 줘", "repo": "none", "nonce": "nonce-0001"}
    with LiveConsole() as c:
        assert _post(c.base, form)[0] == 403 and _post(c.base, {**form, "token": "x"})[0] == 403
        assert _post(c.base, {**form, "token": "tok"}, ctype="text/plain")[0] == 400
        assert _chats(conn) == [] and runs == []
        code, obj = _post(c.base, {**form, "token": "tok"}, [("a.log", b"line\n")])
    iid = _chats(conn)[0]
    assert (code, obj) == (200, {"ok": True, "id": iid, "loc": f"/talk/{iid}"}) and cleared
    assert runs[0]["prompt"].startswith("배포 로그\n좀 봐 줘\n\n첨부 파일 1개") and runs[0]["cwd"] == FAKE_LAUNCH_CWD
