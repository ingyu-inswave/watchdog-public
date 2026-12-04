"""pool — 계정마다 읽기용 사슬로 사용량을 읽어 두고(`refresh`), 맥박 `accounts` 칸(`rows`)을 만든다(이슈 #1163
Task 4). 진짜 홈·진짜 끝점은 안 건드린다: 풀 루트·장부·마지막 맥박이 모두 tmp 이고, HTTP 는 가짜다."""
import datetime
import json
import os
import stat
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402
import dispatch  # noqa: E402
import executor  # noqa: E402
import oauthusage  # noqa: E402
import pool  # noqa: E402

NOW = 1_800_000_000.0
KEYS = {"name", "five_hour", "seven_day", "resets", "read_at", "running", "last_pick_at", "state"}
READ_TOKEN = "sk-ant-oat01-read-token"
EXEC_TOKEN = "sk-ant-oat01-exec-token"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    """풀 루트와 데몬 자리를 임시로."""
    monkeypatch.setenv("WATCHDOG_POOL_ROOT", str(tmp_path / "accounts"))
    monkeypatch.setattr(executor, "JOURNAL", str(tmp_path / "ex" / "journal.jsonl"))
    monkeypatch.setattr(executor, "LAST_BEAT", str(tmp_path / "ex" / "last-beat"))
    monkeypatch.setattr(config, "SESSION_TOKEN_DIR", str(tmp_path / "ex" / "session-tokens"))
    monkeypatch.setattr(dispatch, "_MACHINE_VALS", None)
    monkeypatch.setattr(executor, "docker_ok", lambda timeout=5: False)
    return tmp_path


def _creds(path, access, *, refresh="r-tok", expires=NOW + 3600):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path, "w") as f:
        json.dump({"claudeAiOauth": {"accessToken": access, "refreshToken": refresh,
                                     "expiresAt": int(expires * 1000), "scopes": []}}, f)
    os.chmod(path, 0o600)


def _account(name="edge01", *, read=READ_TOKEN, exec_=EXEC_TOKEN, read_refresh="r-read", read_expires=NOW + 3600):
    """계정 디렉터리 — prepare 는 기준 심링크까지 만들므로 여기선 자리와 두 사슬만 둔다."""
    os.makedirs(pool.config_dir(name), mode=0o700)
    os.makedirs(pool.read_dir(name), mode=0o700)
    _creds(pool.exec_creds(name), exec_)
    _creds(pool.read_creds(name), read, refresh=read_refresh, expires=read_expires)
    return name


class UsageHttp:
    """읽기용 토큰이면 사용량을 낸다. `status` 로 끝점 장애를, `refresh_status` 로 갱신 거절을 흉내 낸다.
    실행용 토큰으로 사용량을 부르면 시험이 깨진다(실행용 사슬로는 읽지 않는다)."""

    def __init__(self, five=10.0, seven=20.0, status=200, refresh_status=400):
        self.five, self.seven, self.status, self.refresh_status = five, seven, status, refresh_status
        self.calls = []

    def __call__(self, method, url, headers=None, body=None, timeout=10):
        token = (headers or {}).get("Authorization", "").replace("Bearer ", "")
        self.calls.append((method, url, token))
        assert token != EXEC_TOKEN, "실행용 사슬로 사용량을 읽었다"
        if method == "POST":
            return self.refresh_status, {}
        if token != READ_TOKEN:
            return 401, {}
        if self.status != 200:
            return self.status, {}
        return 200, {"limits": [
            {"kind": "session", "percent": self.five, "resets_at": "2026-10-21T15:00:00+00:00"},
            {"kind": "weekly_all", "percent": self.seven, "resets_at": "2026-10-25T00:00:00+00:00"}]}


def _iso(ts):
    return datetime.datetime.fromtimestamp(ts).isoformat(timespec="seconds")


def _row(name="edge01", **kw):
    got = {r["name"]: r for r in pool.rows(now=NOW, **kw)}
    return got[name]


# ── refresh ───────────────────────────────────────────────────────────────

def test_refresh_writes_usage_json(env):
    _account()
    got = pool.refresh("edge01", now=NOW, http=UsageHttp(five=12.5, seven=40))
    path = os.path.join(str(env / "accounts" / "edge01"), "usage.json")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert json.load(open(path)) == got
    assert got["five_hour"] == 12.5 and got["seven_day"] == 40.0
    assert got["resets"] == {"five_hour": "2026-10-21T15:00:00+00:00", "seven_day": "2026-10-25T00:00:00+00:00"}
    assert got["read_at"] == _iso(NOW) and got["error"] == ""
    row = _row()
    assert row["state"] == "ok" and row["five_hour"] == 12.5 and row["read_at"] == _iso(NOW)


def test_refresh_failure_keeps_last_values(env):
    _account()
    pool.refresh("edge01", now=NOW - 60, http=UsageHttp(five=30))
    got = pool.refresh("edge01", now=NOW, http=UsageHttp(status=503))
    assert got["five_hour"] == 30.0 and got["read_at"] == _iso(NOW - 60) and got["error"] == "usage HTTP 503"
    assert _row()["state"] == "ok"           # 30분 안의 값이면 아직 믿는다


def test_refresh_network_error_counts_as_failure(env):
    _account()

    def down(method, url, headers=None, body=None, timeout=10):
        raise ConnectionRefusedError("닿지 않는다")
    got = pool.refresh("edge01", now=NOW, http=down)
    assert got["read_at"] is None and "닿지 않는다" in got["error"]
    assert _row()["state"] == "stale"        # 한 번도 못 읽었다


def test_read_chain_emptied_marks_login(env):
    """읽기용 사슬이 `invalid_grant` 로 비워졌다(두 토큰 "" · expiresAt 0) — 실행용 사슬은 멀쩡해도 login."""
    _account(read="", read_refresh="", read_expires=0)
    exec_before = open(pool.exec_creds("edge01")).read()
    h = UsageHttp()
    got = pool.refresh("edge01", now=NOW, http=h)
    assert got["error"] == "relogin"
    assert _row()["state"] == "login"
    assert open(pool.exec_creds("edge01")).read() == exec_before      # 실행용 사슬은 건드리지 않는다
    assert all(token != EXEC_TOKEN for _m, _u, token in h.calls)


def test_read_chain_refresh_rejected_marks_login(env):
    """만료된 읽기용 사슬의 갱신을 서버가 거절(400)했다 — 일시 장애가 아니라 login."""
    _account(read_expires=NOW - 10)
    pool.refresh("edge01", now=NOW, http=UsageHttp(refresh_status=400))
    assert _row()["state"] == "login"


def test_read_chain_transient_refresh_is_not_login(env):
    _account(read_expires=NOW - 10)
    got = pool.refresh("edge01", now=NOW, http=UsageHttp(refresh_status=503))
    assert got["error"] == "refresh HTTP 503"
    assert _row()["state"] == "stale"        # 읽은 적이 없어 stale, login 은 아니다


def test_exec_chain_emptied_marks_login(env):
    """사용량은 읽히는데 실행용 `config/.credentials.json` 의 accessToken 이 빈 글 — 띄우면 바로 /login 이다."""
    _account(exec_="")
    exec_before = open(pool.exec_creds("edge01")).read()
    pool.refresh("edge01", now=NOW, http=UsageHttp())
    row = _row()
    assert row["state"] == "login" and row["five_hour"] == 10.0
    assert open(pool.exec_creds("edge01")).read() == exec_before      # 읽기만 한다(#814)


def test_exec_chain_missing_marks_login(env):
    _account()
    os.remove(pool.exec_creds("edge01"))
    pool.refresh("edge01", now=NOW, http=UsageHttp())
    assert _row()["state"] == "login"


def test_stale_after_30min(env):
    """마지막 성공 읽기가 31분 전이고 이번 읽기도 실패 → stale."""
    _account()
    pool.refresh("edge01", now=NOW - 31 * 60, http=UsageHttp())
    pool.refresh("edge01", now=NOW, http=UsageHttp(status=500))
    assert _row()["state"] == "stale"
    pool.refresh("edge01", now=NOW, http=UsageHttp())
    assert _row()["state"] == "ok"


def test_stale_from_handwritten_usage_json(env):
    _account()
    with open(os.path.join(str(env / "accounts" / "edge01"), "usage.json"), "w") as f:
        json.dump({"five_hour": 5, "seven_day": 5, "resets": {}, "read_at": _iso(NOW - 31 * 60)}, f)
    assert _row()["state"] == "stale"
    assert pool.STALE_SEC == 1800 and pool.FRESH_SEC == 180 and pool.READ_EVERY_SEC == 300


@pytest.mark.parametrize("five,seven,state", [(79.9, 89.9, "ok"), (80, 10, "near"), (10, 90, "near"),
                                              (85, 95, "near")])
def test_near_thresholds(env, five, seven, state):
    _account()
    pool.refresh("edge01", now=NOW, http=UsageHttp(five=five, seven=seven))
    assert _row()["state"] == state


def test_near_uses_given_thresholds(env):
    _account()
    pool.refresh("edge01", now=NOW, http=UsageHttp(five=60, seven=10))
    assert _row(near=(50, 90))["state"] == "near"


def test_off_wins(env):
    _account(read="", read_refresh="", read_expires=0)
    pool.refresh("edge01", now=NOW, http=UsageHttp())
    pool.set_off("edge01", True)
    assert _row()["state"] == "off"


def test_rows_have_no_secrets(env):
    _account("edge01")
    _account("edge03")
    pool.refresh("edge01", now=NOW, http=UsageHttp())
    got = pool.rows(now=NOW, running={"edge01": 2}, picks={"edge03": "2026-10-21T09:00:00"})
    assert [r["name"] for r in got] == ["edge01", "edge03"]
    for r in got:
        assert set(r) == KEYS
    assert got[0]["running"] == 2 and got[0]["last_pick_at"] is None
    assert got[1]["running"] == 0 and got[1]["last_pick_at"] == "2026-10-21T09:00:00"
    assert got[1]["state"] == "stale" and got[1]["five_hour"] is None and got[1]["resets"] == {}
    text = json.dumps(got)
    assert "sk-ant" not in text and "r-read" not in text and "example.com" not in text


def test_rows_empty_without_accounts(env):
    assert pool.rows(now=NOW) == []


def test_enabled(env):
    assert pool.enabled({"unattended": True}) is False      # 계정이 없다
    _account()
    assert pool.enabled({"unattended": True}) is True
    assert pool.enabled({"unattended": False}) is False
    assert pool.enabled({}) is False


# ── 데몬 ─────────────────────────────────────────────────────────────────

class FakeClient:
    def __init__(self, unattended=None):
        self.unattended = unattended
        self.beats = []

    def hello(self, body):
        out = {"ok": True, "executor": "ex-a", "proto": 1}
        if self.unattended is not None:
            out["unattended"] = self.unattended
        return out

    def beat(self, body):
        self.beats.append(json.loads(json.dumps(body)))
        return {"ok": True, "cancel": []}


def _conf(**kw):
    c = {"console": "https://h.example.com/watchdog", "token": "wde_x", "ca": "", "max_sessions": 2,
         "allow_skip_perms": False, "wd_bin": "", "wd_dir": "", "ctx_cmd": "", "plugins": "", "repos": {}}
    c.update(kw)
    return c


@pytest.mark.parametrize("reply,want", [(True, True), (False, False), (None, False)])
def test_hello_reply_sets_unattended(reply, want):
    d = executor.Daemon(_conf(), client=FakeClient(unattended=reply))
    assert d.hello() is True
    assert d.conf["unattended"] is want


def test_daemon_beat_carries_accounts(env):
    _account()
    pool.refresh("edge01", now=time.time(), http=UsageHttp(five=33))
    d = executor.Daemon(_conf(unattended=True), client=FakeClient())
    body = d.beat_body()
    assert body["accounts"] == pool.rows()
    assert body["accounts"][0]["five_hour"] == 33.0 and body["accounts"][0]["state"] == "ok"
    d.beat_once()
    assert d.client.beats[-1]["accounts"] == pool.rows()
    off = executor.Daemon(_conf(unattended=False), client=FakeClient())
    assert off.beat_body()["accounts"] == []
    assert executor.Daemon(_conf(), client=FakeClient()).beat_body()["accounts"] == []


def test_daemon_beat_counts_running_sessions_per_account(env, monkeypatch):
    """맥박 계정 줄의 `running` 은 그 계정 디렉터리 등록부에 산 세션 수다(콘솔 풀 화면의 「도는 일」) — 끝에서 끝
    `tests/live/pool-e2e.sh` 가 늘 0 으로 잡았다. 한 계정 등록부를 못 읽어도 다른 계정 줄과 맥박은 간다."""
    monkeypatch.delenv("WATCHDOG_CLAUDE_SESSIONS", raising=False)
    _account("edge01")
    _account("edge03")
    _account("edge05")
    reg = os.path.join(pool.config_dir("edge01"), "sessions")
    os.makedirs(reg)
    with open(os.path.join(reg, f"{os.getpid()}.json"), "w") as f:
        json.dump({"pid": os.getpid(), "sessionId": "abcd1234-ef", "jobId": "abcd1234"}, f)
    os.makedirs(os.path.join(pool.config_dir("edge05"), "sessions"), mode=0o000)
    try:
        d = executor.Daemon(_conf(unattended=True), client=FakeClient())
        got = {r["name"]: r["running"] for r in d.beat_body()["accounts"]}
    finally:
        os.chmod(os.path.join(pool.config_dir("edge05"), "sessions"), 0o700)
    assert got == {"edge01": 1, "edge03": 0, "edge05": 0}


def test_daemon_beat_omits_accounts_when_rows_break(env, monkeypatch):
    """줄을 못 만들면 칸을 빼고 보낸다 — 빈 목록을 보내면 콘솔이 그 실행기의 계정 줄을 지운다."""
    _account()

    def boom(**kw):
        raise OSError("디스크")
    monkeypatch.setattr(pool, "rows", boom)
    body = executor.Daemon(_conf(unattended=True), client=FakeClient()).beat_body()
    assert "accounts" not in body and "journal" in body


def test_usage_loop_reads_each_account_and_survives_errors(env, monkeypatch):
    _account("edge01")
    _account("edge03")
    seen = []

    def fake_refresh(name, **kw):
        seen.append(name)
        if name == "edge01":
            raise RuntimeError("깨짐")
        return {}
    monkeypatch.setattr(pool, "refresh", fake_refresh)
    d = executor.Daemon(_conf(unattended=True), client=FakeClient())
    waits = []
    d.wait = lambda sec: waits.append(sec) or len(waits) >= 2
    d.usage_loop()
    assert seen == ["edge01", "edge03", "edge01", "edge03"]
    assert waits == [pool.READ_EVERY_SEC, pool.READ_EVERY_SEC]


def test_usage_loop_idle_when_pool_disabled(env, monkeypatch):
    seen = []
    monkeypatch.setattr(pool, "refresh", lambda name, **kw: seen.append(name))
    d = executor.Daemon(_conf(unattended=True), client=FakeClient())    # 계정이 없다
    d.wait = lambda sec: True
    d.usage_loop()
    assert seen == []


def test_usage_thread_only_for_unattended():
    """팀원 실행기·hello 답에 칸이 없는 콘솔이면 사용량 고리를 띄우지 않는다(네트워크를 타는 새 스레드 없음)."""
    on = executor.Daemon(_conf(unattended=True), client=FakeClient())
    assert [f.__name__ for f in on.loops()] == ["beat_loop", "poll_loop", "usage_loop"]
    for conf in (_conf(unattended=False), _conf()):
        d = executor.Daemon(conf, client=FakeClient())
        assert [f.__name__ for f in d.loops()] == ["beat_loop", "poll_loop"]
