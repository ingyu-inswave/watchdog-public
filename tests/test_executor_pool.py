"""실행기 — 발사 직전 계정 고르기와 풀 소진 `held`(이슈 #1163 Task 5).

공용 실행기(`unattended`)이고 계정 디렉터리가 있으면 발사 셋(`launch`·`session`·`oneshot`)은 고른 계정의 문맥
(`claudedirs.account`) 안에서 처리기를 부른다. 후보가 없으면 처리기를 부르지 않고 `held` 다. 계정이 없거나 팀원
실행기면 지금 그대로다. 풀 루트·장부·토큰 자리는 모두 임시이고, 실 발사는 `dispatch._launch_now` 가짜가 막는다."""
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import claudedirs  # noqa: E402
import config  # noqa: E402
import dispatch  # noqa: E402
import executor  # noqa: E402
import pool  # noqa: E402

ID8 = "abcd1234"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_POOL_ROOT", str(tmp_path / "accounts"))
    monkeypatch.setattr(executor, "JOURNAL", str(tmp_path / "ex" / "journal.jsonl"))
    monkeypatch.setattr(executor, "LAST_BEAT", str(tmp_path / "ex" / "last-beat"))
    monkeypatch.setattr(config, "SESSION_TOKEN_DIR", str(tmp_path / "ex" / "session-tokens"))
    monkeypatch.setattr(dispatch, "_MACHINE_VALS", None)
    monkeypatch.setattr(executor, "docker_ok", lambda timeout=5: False)
    monkeypatch.setattr(executor, "check", lambda item, conf: None)     # 거절 규칙은 test_executor_daemon 몫
    return tmp_path


def _iso(ts):
    return pool._iso(ts)


def _account(name, five, seven, *, read_at=None, resets=None, exec_token="sk-ant-oat01-exec"):
    """계정 디렉터리 — 실행용 사슬(빈 토큰이 아니어야 `login` 이 아니다)과 마지막으로 읽은 사용량."""
    os.makedirs(pool.config_dir(name), mode=0o700)
    os.makedirs(pool.read_dir(name), mode=0o700)
    with open(pool.exec_creds(name), "w") as f:
        json.dump({"claudeAiOauth": {"accessToken": exec_token, "refreshToken": "r", "expiresAt": 0}}, f)
    with open(pool._usage_path(name), "w") as f:
        json.dump({"five_hour": five, "seven_day": seven, "resets": resets or {},
                   "read_at": read_at or _iso(time.time()), "tried_at": "", "error": ""}, f)
    return name


def _conf(**kw):
    c = {"console": "https://h.example.com/watchdog", "token": "wde_x", "ca": "", "max_sessions": 2,
         "allow_skip_perms": False, "wd_bin": "", "wd_dir": "", "ctx_cmd": "", "plugins": "", "repos": {},
         "unattended": True}
    c.update(kw)
    return c


def _item(wid=1, kind="launch", **payload):
    p = {"prompt": "hello", "seq": f"i5x{wid}", "cwd": "/tmp", "model": None, "once": False,
         "display": "", "effort": None, "skip_perms": False, "perm_mode": None}
    p.update(payload)
    return {"id": wid, "kind": kind, "payload": p, "issue_id": 5, "lease_until": ""}


def _fake_launch(monkeypatch):
    """처리기 안(같은 스레드)에서 본 계정 문맥을 모은다."""
    seen = []

    def fake(prompt, seq, cwd="~", **kw):
        seen.append(claudedirs.current())
        return ("lbl", 0, f"backgrounded · {ID8} · lbl")
    monkeypatch.setattr(dispatch, "_launch_now", fake)
    return seen


def _no_refresh(monkeypatch):
    def boom(name, **kw):
        raise AssertionError(f"갓 읽은 값인데 {name} 를 다시 읽었다")
    monkeypatch.setattr(pool, "refresh", boom)


class FakeClient:
    def __init__(self, hello_reply=None, beat_reply=None):
        self.reports, self.beats = [], []
        self.hello_reply = hello_reply or {"ok": True, "executor": "ex-a", "proto": 1}
        self.beat_reply = beat_reply or {"ok": True, "cancel": []}

    def hello(self, body):
        return self.hello_reply

    def report(self, wid, state, result, lease_sec=None):
        self.reports.append((wid, state, result))
        return {"ok": True, "state": state}

    def beat(self, body):
        self.beats.append(json.loads(json.dumps(body)))
        return self.beat_reply


# ── 고르기와 문맥 ─────────────────────────────────────────────────────────

def test_launch_runs_in_picked_account_dir(monkeypatch):
    _account("acct-a", 50, 10)
    _account("acct-b", 10, 10)
    _no_refresh(monkeypatch)
    seen = _fake_launch(monkeypatch)
    state, result = executor._execute(_item(), _conf())
    assert state == "done" and result["id8"] == ID8
    assert seen == [pool.config_dir("acct-b")]
    assert result["account"] == "acct-b"
    assert claudedirs.current() is None                     # 문맥은 처리기 둘레에서만
    picked = {row["name"]: row["last_pick_at"] for row in pool.rows()}
    assert picked["acct-b"] and picked["acct-a"] is None    # 고른 시각이 남아 동점 가르기에 쓰인다


@pytest.mark.parametrize("kind", ["session", "oneshot"])
def test_other_launch_kinds_use_pool(monkeypatch, kind):
    _account("acct-a", 10, 10)
    _no_refresh(monkeypatch)
    seen = _fake_launch(monkeypatch)
    state, result = executor._execute(_item(kind=kind), _conf())
    assert seen == [pool.config_dir("acct-a")] and result.get("account") == "acct-a"


def test_last_pick_breaks_tie_between_launches(monkeypatch):
    _account("acct-a", 10, 10)
    _account("acct-b", 10, 10)
    _no_refresh(monkeypatch)
    seen = _fake_launch(monkeypatch)
    executor._execute(_item(1), _conf())
    executor._execute(_item(2), _conf())
    assert seen == [pool.config_dir("acct-a"), pool.config_dir("acct-b")]


def test_stale_value_refreshed_before_pick(monkeypatch):
    """값이 `FRESH_SEC` 보다 오래된 계정만 다시 읽는다 — 다시 읽은 값으로 고른다."""
    _account("acct-a", 10, 10, read_at=_iso(time.time() - pool.FRESH_SEC - 30))
    _account("acct-b", 20, 20)
    read = []

    def fake_refresh(name, **kw):
        read.append(name)
        with open(pool._usage_path(name), "w") as f:
            json.dump({"five_hour": 95, "seven_day": 10, "resets": {}, "read_at": _iso(time.time())}, f)
        return {}
    monkeypatch.setattr(pool, "refresh", fake_refresh)
    seen = _fake_launch(monkeypatch)
    executor._execute(_item(), _conf())
    assert read == ["acct-a"]
    assert seen == [pool.config_dir("acct-b")]


def test_refresh_error_does_not_stop_pick(monkeypatch):
    _account("acct-a", 10, 10, read_at=_iso(time.time() - pool.FRESH_SEC - 30))

    def boom(name, **kw):
        raise OSError("끝점")
    monkeypatch.setattr(pool, "refresh", boom)
    seen = _fake_launch(monkeypatch)
    state, result = executor._execute(_item(), _conf())
    assert seen == [pool.config_dir("acct-a")] and result["account"] == "acct-a"   # 앞 값은 아직 stale 이 아니다


def test_console_limits_and_off_list(monkeypatch):
    """콘솔이 준 문턱(`pool.five_hour_max`)과 끈 목록(`pool.off`)으로 고른다. 콘솔 목록은 로컬 off 파일을 쓰지 않는다."""
    _account("acct-a", 50, 10)
    _account("acct-b", 10, 10)
    _account("acct-c", 30, 10)
    _no_refresh(monkeypatch)
    seen = _fake_launch(monkeypatch)
    conf = _conf(pool={"five_hour_max": 40, "seven_day_max": 90, "off": ["acct-b"], "unattended": True})
    executor._execute(_item(), conf)
    assert seen == [pool.config_dir("acct-c")]
    assert not pool.is_off("acct-b")
    states = {row["name"]: row["state"] for row in executor.Daemon(conf, client=FakeClient()).account_rows()}
    assert states == {"acct-a": "near", "acct-b": "off", "acct-c": "ok"}


def test_local_off_file_excludes(monkeypatch):
    _account("acct-a", 10, 10)
    _account("acct-b", 20, 20)
    pool.set_off("acct-a", True)
    _no_refresh(monkeypatch)
    seen = _fake_launch(monkeypatch)
    executor._execute(_item(), _conf(pool={"off": []}))
    assert seen == [pool.config_dir("acct-b")]


# ── 풀 소진 ───────────────────────────────────────────────────────────────

def test_exhausted_reports_held_without_handler(monkeypatch):
    _account("acct-a", 85, 10, resets={"five_hour": "2099-10-21T15:00:00+00:00"})
    _account("acct-b", 10, 95, resets={"five_hour": "2099-10-21T13:00:00+00:00",
                                       "seven_day": "2099-10-21T14:00:00+00:00"})
    _no_refresh(monkeypatch)

    def boom(*a, **kw):
        raise AssertionError("풀 소진이면 처리기를 부르지 않는다")
    monkeypatch.setattr(dispatch, "_launch_now", boom)
    j, c = executor.Journal(executor.JOURNAL), FakeClient()
    executor.run_one(_item(7, token="wdt_tok"), _conf(), j, c)
    # a 는 5시간 창(15:00), b 는 7일 창(14:00)으로 막혔다 — b 의 5시간 재설정(13:00)은 b 를 풀지 않는다
    want = {"held": "pool-exhausted", "resets_at": "2099-10-21T14:00:00+00:00"}
    assert c.reports[-1] == (7, "held", want)
    assert j.seen(7)["state"] == "held" and j.seen(7)["result"] == want
    tokens = config.SESSION_TOKEN_DIR                            # 발사 표식도 토큰 파일도 남지 않는다
    assert not os.path.isdir(tokens) or os.listdir(tokens) == []


def test_all_accounts_off_is_held_not_home_login(monkeypatch):
    """계정을 모두 끄면 후보가 없어 `held` — 실행기 머신의 `~/.claude` 로그인으로 몰래 떨어지지 않는다."""
    _account("acct-a", 10, 10)
    pool.set_off("acct-a", True)
    _no_refresh(monkeypatch)
    monkeypatch.setattr(dispatch, "_launch_now", lambda *a, **kw: pytest.fail("처리기"))
    state, result = executor._execute(_item(), _conf())
    assert (state, result) == ("held", {"held": "pool-exhausted", "resets_at": None})


def test_pool_disabled_unchanged(monkeypatch):
    seen = _fake_launch(monkeypatch)
    state, result = executor._execute(_item(), _conf())        # 공용 실행기지만 계정이 없다
    assert state == "done" and seen == [None] and "account" not in result
    _account("acct-a", 10, 10)
    state, result = executor._execute(_item(2), _conf(unattended=False))     # 팀원 실행기
    assert seen == [None, None] and "account" not in result


def test_non_launch_kind_untouched(monkeypatch):
    _account("acct-a", 99, 99)
    calls = []

    def fake_handler(payload):
        calls.append(claudedirs.current())
        return None, "done", {}
    monkeypatch.setattr(executor, "_handler", lambda kind, conf: fake_handler)
    state, result = executor._execute({"id": 1, "kind": "command", "payload": {}}, _conf())
    assert (state, result, calls) == ("done", {}, [None])


# ── 장부 ─────────────────────────────────────────────────────────────────

def test_held_journal_line_reruns_on_redelivery(monkeypatch):
    """콘솔이 `held` 를 5분 뒤 같은 일 번호로 다시 내준다 — 장부의 `held` 결과 줄은 「안 돈 일」이다. 다른 결과 줄은
    지금처럼 다시 실행하지 않는다."""
    _account("acct-a", 10, 10)
    _no_refresh(monkeypatch)
    seen = _fake_launch(monkeypatch)
    j, c = executor.Journal(executor.JOURNAL), FakeClient()
    j.start(9, "launch")
    j.result(9, "held", {"held": "pool-exhausted", "resets_at": None})
    j.mark_reported(9)
    executor.run_one(_item(9), _conf(), j, c)
    assert seen == [pool.config_dir("acct-a")]
    assert c.reports[-1][:2] == (9, "done") and j.seen(9)["state"] == "done"

    j.start(10, "launch")
    j.result(10, "failed", {"error": "x"})
    executor.run_one(_item(10), _conf(), j, c)
    assert len(seen) == 1 and c.reports[-1] == (10, "failed", {"error": "x"})


def test_journal_account_of(monkeypatch):
    j = executor.Journal(executor.JOURNAL)
    j.start(1, "launch")
    j.result(1, "done", {"id8": ID8, "account": "acct-a"})
    j.start(2, "launch")
    j.result(2, "done", {"id8": "bbbbbbbb"})
    j.start(3, "command")
    j.result(3, "done", {"id8": "cccccccc", "account": "acct-x"})
    assert j.account_of(ID8) == "acct-a"
    assert j.account_of("bbbbbbbb") is None                     # 계정 없이 띄운 세션
    assert j.account_of("cccccccc") is None                     # 세션을 띄우는 종류가 아니다
    assert j.account_of("dddddddd") is None
    j.start(4, "resume")
    j.result(4, "done", {"id8": ID8, "account": "acct-b"})      # 되살리며 계정이 바뀌었다 — 나중 줄
    assert executor.Journal(executor.JOURNAL).account_of(ID8) == "acct-b"


# ── 콘솔 답의 pool 칸 ─────────────────────────────────────────────────────

def test_daemon_keeps_pool_from_hello_and_beat():
    first = {"five_hour_max": 70.0, "seven_day_max": 85.0, "off": ["acct-a"], "unattended": True}
    d = executor.Daemon(_conf(unattended=None), client=FakeClient(
        hello_reply={"ok": True, "executor": "ex-a", "proto": 1, "unattended": True, "pool": first}))
    assert d.hello() is True
    assert d.conf["pool"] == first and d.conf["unattended"] is True
    second = dict(first, off=[])
    d.client.beat_reply = {"ok": True, "cancel": [], "pool": second}
    assert d.beat_once() is True
    assert d.conf["pool"] == second
    d.client.beat_reply = {"ok": True, "cancel": []}             # 칸이 없는 답(옛 콘솔)은 앞 값을 둔다
    d.beat_once()
    assert d.conf["pool"] == second


def test_pool_limits_defaults_and_bad_values():
    assert executor._pool_limits({}) == (80.0, 90.0)
    assert executor._pool_limits({"pool": {"five_hour_max": 60, "seven_day_max": 70}}) == (60.0, 70.0)
    assert executor._pool_limits({"pool": {"five_hour_max": "x", "seven_day_max": True}}) == (80.0, 90.0)
    assert executor._pool_limits({"pool": "깨짐"}) == (80.0, 90.0)
