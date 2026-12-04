"""pool — 무인 계정 풀의 계정 디렉터리(이슈 #1163 Task 3). 진짜 홈·진짜 로그인은 안 건드린다:
기준 디렉터리·기준 상태·풀 루트가 모두 tmp 이고, 로그인과 HTTP 는 가짜다."""
import importlib.machinery
import importlib.util
import json
import os
import stat
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import oauthusage
import pool

WD = Path(__file__).resolve().parents[1]


@pytest.fixture
def env(tmp_path, monkeypatch):
    """기준(`~/.claude` 자리)과 기준 상태(`~/.claude.json` 자리)와 풀 루트."""
    monkeypatch.setenv("WATCHDOG_POOL_ROOT", str(tmp_path / "accounts"))
    base = tmp_path / "home" / ".claude"
    base.mkdir(parents=True)
    for item in pool.LINKS:
        if item.endswith((".json", ".md")):
            (base / item).write_text("{}")
        else:
            (base / item).mkdir()
    state = tmp_path / "home" / ".claude.json"
    state.write_text(json.dumps({
        "oauthAccount": {"accountUuid": "personal-uuid", "emailAddress": "me@example.com"},
        "userID": "secret-user-id",
        "projects": {
            "/work/a": {"hasTrustDialogAccepted": True, "allowedTools": ["x"]},
            "/work/b": {"hasTrustDialogAccepted": False},
            "/work/c": {"hasTrustDialogAccepted": True},
        }}))
    return {"base": str(base), "state": str(state), "root": tmp_path / "accounts"}


def _prep(env, name="edge01"):
    return pool.prepare(name, base=env["base"], base_state=env["state"])


def _mode(p):
    return stat.S_IMODE(os.stat(p).st_mode)


def _creds(path, access):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump({"claudeAiOauth": {"accessToken": access, "refreshToken": "r-" + access,
                                     "expiresAt": int((time.time() + 3600) * 1000), "scopes": []}}, f)
    os.chmod(path, 0o600)


class FakeHttp:
    """Bearer 토큰 → 계정 uuid. 갱신 끝점(POST)과 쓰기를 부르면 시험이 깨지게 기록한다."""

    def __init__(self, uuids):
        self.uuids = uuids
        self.calls = []

    def __call__(self, method, url, headers=None, body=None, timeout=10):
        self.calls.append((method, url))
        if method != "GET":
            return 500, {}
        token = (headers or {}).get("Authorization", "").replace("Bearer ", "")
        if token not in self.uuids:
            return 401, {}
        return 200, {"account": {"uuid": self.uuids[token], "email": "a@example.com"}}


# ── 준비 ──────────────────────────────────────────────────────────────────

def test_prepare_links_and_modes(env):
    cfg = _prep(env)
    assert cfg == pool.config_dir("edge01") == str(env["root"] / "edge01" / "config")
    assert len(pool.LINKS) == 10 and "projects" in pool.LINKS
    for item in pool.LINKS:
        link = os.path.join(cfg, item)
        assert os.path.islink(link), item
        assert os.readlink(link) == os.path.join(env["base"], item)
    for d in (env["root"], env["root"] / "edge01", env["root"] / "edge01" / "config",
              env["root"] / "edge01" / "read"):
        assert _mode(d) == 0o700, d
    assert _mode(os.path.join(cfg, ".claude.json")) == 0o600
    # 따로 두는 것은 심링크가 아니다
    for own in ("sessions", "jobs", ".credentials.json", "history.jsonl"):
        assert not os.path.islink(os.path.join(cfg, own))


def test_prepare_skips_links_for_missing_base_items(env):
    os.rmdir(os.path.join(env["base"], "scripts"))
    cfg = _prep(env)
    assert not os.path.lexists(os.path.join(cfg, "scripts"))     # 없는 곳을 가리키는 심링크는 안 만든다
    assert pool.check("edge01", base=env["base"], http=FakeHttp({})) == [
        "실행용 자격증명 없음", "읽기용 자격증명 없음"]


def test_prepare_copies_trust_only(env):
    cfg = _prep(env)
    got = json.load(open(os.path.join(cfg, ".claude.json")))
    assert got == {"projects": {"/work/a": {"hasTrustDialogAccepted": True},
                                "/work/c": {"hasTrustDialogAccepted": True}}}
    assert "oauthAccount" not in got and "userID" not in got


def test_prepare_idempotent_keeps_creds(env):
    cfg = _prep(env)
    creds = os.path.join(cfg, ".credentials.json")
    _creds(creds, "exec-token")
    before = open(creds).read()
    # 계정이 로그인하며 쓴 신원은 지키고, 빠진 심링크만 채운다
    sp = os.path.join(cfg, ".claude.json")
    state = json.load(open(sp))
    state["oauthAccount"] = {"accountUuid": "acct-uuid"}
    json.dump(state, open(sp, "w"))
    os.remove(os.path.join(cfg, "skills"))
    assert _prep(env) == cfg
    assert open(creds).read() == before
    assert os.path.islink(os.path.join(cfg, "skills"))
    assert json.load(open(sp))["oauthAccount"] == {"accountUuid": "acct-uuid"}


def test_prepare_keeps_foreign_link(env, tmp_path):
    cfg = _prep(env)
    other = tmp_path / "other"
    other.mkdir()
    os.remove(os.path.join(cfg, "agents"))
    os.symlink(str(other), os.path.join(cfg, "agents"))
    _prep(env)
    assert os.readlink(os.path.join(cfg, "agents")) == str(other)    # 있던 것을 덮지 않는다
    probs = pool.check("edge01", base=env["base"], http=FakeHttp({}))
    assert "agents: 기준을 가리키는 심링크가 아니다" in probs


@pytest.mark.parametrize("bad", ["..", ".", "a b", "a" * 65, "", "-x", "a/b", "a\n", "a;b", "../x", "한글"])
def test_name_rules(env, bad):
    with pytest.raises(ValueError):
        pool.check_name(bad)
    with pytest.raises(ValueError):
        pool.config_dir(bad)
    with pytest.raises(ValueError):
        pool.prepare(bad, base=env["base"], base_state=env["state"])
    assert not env["root"].exists()


def test_name_rules_accept():
    for ok in ("edge01", "a", "A_b-c", "a" * 64):
        assert pool.check_name(ok) == ok


def test_config_dir_requires_safe_root(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_POOL_ROOT", str(tmp_path / "with space"))
    with pytest.raises(ValueError):
        pool.config_dir("edge01")


def test_names_sorted_and_filtered(env):
    for n in ("zeta", "alpha"):
        _prep(env, n)
    (env["root"] / "not a name").mkdir()
    (env["root"] / "file").write_text("x")
    assert pool.names() == ["alpha", "zeta"]
    assert pool.names(str(env["root"] / "nowhere")) == []


def test_off_flag(env):
    _prep(env)
    assert pool.is_off("edge01") is False
    pool.set_off("edge01", True)
    assert pool.is_off("edge01") is True and os.path.isfile(env["root"] / "edge01" / "off")
    pool.set_off("edge01", False)
    pool.set_off("edge01", False)       # 두 번 꺼도 된다
    assert pool.is_off("edge01") is False
    with pytest.raises(pool.PoolError):
        pool.set_off("ghost", True)


# ── 점검 ──────────────────────────────────────────────────────────────────

def _both(env, exec_tok="e-tok", read_tok="r-tok"):
    cfg = _prep(env)
    _creds(os.path.join(cfg, ".credentials.json"), exec_tok)
    _creds(pool.read_creds("edge01"), read_tok)
    return cfg


def test_check_clean(env):
    _both(env)
    assert pool.check("edge01", base=env["base"],
                      http=FakeHttp({"e-tok": "u-1", "r-tok": "u-1"})) == []


def test_check_reports_uuid_mismatch(env):
    _both(env)
    got = pool.check("edge01", base=env["base"], http=FakeHttp({"e-tok": "aaaaaaaa-1", "r-tok": "bbbbbbbb-2"}))
    assert got == ["두 사슬의 계정이 다르다(실행 aaaaaaaa · 읽기 bbbbbbbb)"]


def _unreachable(*a, **kw):
    raise urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))


def test_check_reports_unreachable_profile(env):
    """프로필 끝점에 못 닿으면 트레이스백 대신 문제 한 줄 — `executor account list` 가 죽지 않는다."""
    _both(env)
    got = pool.check("edge01", base=env["base"], http=_unreachable)
    assert got == ["두 사슬의 계정을 대조하지 못했다: URLError: <urlopen error [Errno 111] Connection refused>"]


def test_add_unreachable_profile_drops_read_chain(env):
    written, out = [], []
    rc = pool.add("edge01", base=env["base"], base_state=env["state"],
                  login=_fake_login(env, {"config-tok": "u-1", "read-tok": "u-1"}, written), http=_unreachable,
                  say=out.append)
    assert rc == 1 and "대조하지 못해 읽기용 사슬을 지웠다(URLError" in "\n".join(out)
    assert not os.path.exists(pool.read_creds("edge01")) and os.path.exists(pool.exec_creds("edge01"))


def test_check_reports_missing_creds_and_trust(env, tmp_path):
    cfg = _prep(env)
    os.remove(os.path.join(cfg, ".claude.json"))
    got = pool.check("edge01", base=env["base"], http=FakeHttp({}))
    assert got == ["실행용 자격증명 없음", "읽기용 자격증명 없음", "폴더 신뢰 없음"]
    assert pool.check("ghost", base=env["base"]) == ["계정 디렉터리가 없다 — executor account add 로 만들어라"]


def test_check_does_not_refresh_exec_chain(env):
    """실행용 사슬은 실행기가 갱신하지 않는다(#814) — 만료돼도 파일이 그대로고 갱신 끝점도 안 부른다."""
    cfg = _both(env)
    ep = os.path.join(cfg, ".credentials.json")
    data = json.load(open(ep))
    data["claudeAiOauth"]["expiresAt"] = 1000
    json.dump(data, open(ep, "w"))
    before = open(ep).read()
    fake = FakeHttp({"e-tok": "u-1", "r-tok": "u-1"})
    got = pool.check("edge01", base=env["base"], http=fake)
    assert got == ["두 사슬의 계정을 대조하지 못했다: expired"]
    assert open(ep).read() == before
    assert not [c for c in fake.calls if c[0] != "GET"]


def test_check_exec_chain_401_does_not_write(env):
    cfg = _both(env)
    ep = os.path.join(cfg, ".credentials.json")
    before = open(ep).read()
    fake = FakeHttp({"r-tok": "u-1"})          # 실행용 토큰은 서버가 모른다 → 401
    got = pool.check("edge01", base=env["base"], http=fake)
    assert got and got[0].startswith("두 사슬의 계정을 대조하지 못했다")
    assert open(ep).read() == before
    assert not [c for c in fake.calls if c[0] != "GET"]


# ── 등록·제거 ────────────────────────────────────────────────────────────

def _fake_login(env, uuids_by_dir, written):
    """로그인 가짜: 받은 디렉터리에 자격증명을 쓴다. 토큰 = 디렉터리 끝 + 순번."""
    def login(d):
        tok = f"{os.path.basename(d)}-tok"
        written.append(d)
        _creds(os.path.join(d, ".credentials.json"), tok)
        os.chmod(os.path.join(d, ".credentials.json"), 0o644)
    return login


def test_add_ok(env):
    written, out = [], []
    uuids = {"config-tok": "u-1", "read-tok": "u-1"}
    rc = pool.add("edge01", base=env["base"], base_state=env["state"], login=_fake_login(env, uuids, written),
                  http=FakeHttp(uuids), say=out.append)
    assert rc == 0 and written == [pool.config_dir("edge01"), pool.read_dir("edge01")]
    assert _mode(pool.read_creds("edge01")) == 0o600 and _mode(pool.exec_creds("edge01")) == 0o600
    assert pool.check("edge01", base=env["base"], http=FakeHttp(uuids)) == []


def test_add_mismatch_drops_read_chain_and_retry_redoes_read_only(env):
    written, out = [], []
    bad = {"config-tok": "aaaaaaaa-1", "read-tok": "bbbbbbbb-2"}
    rc = pool.add("edge01", base=env["base"], base_state=env["state"], login=_fake_login(env, bad, written),
                  http=FakeHttp(bad), say=out.append)
    assert rc == 1 and "다르다" in "\n".join(out)
    assert not os.path.exists(pool.read_creds("edge01"))
    assert os.path.exists(pool.exec_creds("edge01"))             # 실행용은 둔다
    written.clear()
    good = {"config-tok": "u-1", "read-tok": "u-1"}
    rc = pool.add("edge01", base=env["base"], base_state=env["state"], login=_fake_login(env, good, written),
                  http=FakeHttp(good), say=out.append)
    assert rc == 0 and written == [pool.read_dir("edge01")]


def test_add_refuses_when_registered(env):
    _both(env)
    out = []
    assert pool.add("edge01", base=env["base"], base_state=env["state"], login=lambda d: pytest.fail("login"),
                    http=FakeHttp({}), say=out.append) == 1
    assert "이미 등록" in out[0]


def test_add_login_without_creds_fails(env):
    out = []
    rc = pool.add("edge01", base=env["base"], base_state=env["state"], login=lambda d: None,
                  http=FakeHttp({}), say=out.append)
    assert rc == 1 and "로그인이 끝나지 않았다" in out[-1]


def test_remove_refuses_with_live_session(env, tmp_path):
    _both(env)
    with pytest.raises(pool.PoolError, match="세션이 1개"):
        pool.remove("edge01", registry=lambda: [{"sid": "s"}])
    assert os.path.isdir(env["root"] / "edge01")


def test_remove_refuses_when_registry_unreadable(env):
    _both(env)

    def boom():
        raise OSError("denied")
    with pytest.raises(pool.PoolError, match="못 읽어"):
        pool.remove("edge01", registry=boom)
    assert os.path.isdir(env["root"] / "edge01")


def test_remove_runs_registry_in_account_context(env):
    import claudedirs
    _both(env)
    seen = []
    pool.remove("edge01", registry=lambda: seen.append(claudedirs.current()) or [])
    assert seen == [pool.config_dir("edge01")]


def test_remove_keeps_base(env):
    _both(env)
    pool.remove("edge01", registry=lambda: [])
    assert not os.path.exists(env["root"] / "edge01")
    for item in pool.LINKS:
        assert os.path.lexists(os.path.join(env["base"], item)), item     # 심링크를 따라 지우지 않는다
    with pytest.raises(pool.PoolError):
        pool.remove("edge01", registry=lambda: [])


def test_running_reads_account_sessions_dir(env, monkeypatch):
    """실제 등록부 경로 — 계정 config/sessions 의 산 세션이 보인다(레지스트리를 홈이 아니라 계정에서)."""
    monkeypatch.delenv("WATCHDOG_CLAUDE_SESSIONS", raising=False)
    cfg = _prep(env)
    assert pool.running("edge01") == []                    # sessions 가 없으면 빈 목록
    sess = os.path.join(cfg, "sessions")
    os.makedirs(sess)
    json.dump({"sessionId": "abcd1234ef", "pid": os.getpid(), "jobId": "j"}, open(os.path.join(sess, "x.json"), "w"))
    assert [r["sid"] for r in pool.running("edge01")] == ["abcd1234ef"]


# ── 다시 맞추기(등록 뒤 늘어난 저장소의 신뢰) ─────────────────────────────

def _trust_home(env, *paths):
    state = json.load(open(env["state"]))
    for p in paths:
        state["projects"][p] = {"hasTrustDialogAccepted": True}
    json.dump(state, open(env["state"], "w"))


def test_sync_refreshes_trust_and_links_without_login(env):
    """등록된 계정에 로그인 없이 기준의 새 신뢰와 빠진 심링크를 채운다. 신원은 옮기지 않고, 계정이 로그인하며 쓴
    신원과 두 사슬 자격증명은 바이트 그대로다(실행용 사슬 #814)."""
    cfg = _both(env)
    sp = os.path.join(cfg, ".claude.json")
    state = json.load(open(sp))
    state["oauthAccount"] = {"accountUuid": "acct-uuid"}
    json.dump(state, open(sp, "w"))
    os.remove(os.path.join(cfg, "skills"))
    _trust_home(env, "/work/d")
    creds = {p: (open(p, "rb").read(), os.stat(p).st_mtime_ns)
             for p in (pool.exec_creds("edge01"), pool.read_creds("edge01"))}
    got = pool.sync("edge01", base=env["base"], base_state=env["state"])
    assert got == {"links": ["skills"], "trust": ["/work/d"]}
    after = json.load(open(sp))
    assert after["projects"]["/work/d"] == {"hasTrustDialogAccepted": True}
    assert after["oauthAccount"] == {"accountUuid": "acct-uuid"} and "userID" not in after
    assert os.path.islink(os.path.join(cfg, "skills"))
    assert {p: (open(p, "rb").read(), os.stat(p).st_mtime_ns) for p in creds} == creds
    assert pool.sync("edge01", base=env["base"], base_state=env["state"]) == {"links": [], "trust": []}


def test_sync_never_refreshes_exec_chain_even_when_expired(env, monkeypatch):
    """실행용 사슬(#814)이 만료여도 sync 는 갱신 끝점을 부르지 않는다 — 1시간 유효 픽스처로는 갱신이 안 일어나
    `ensure_token` 을 불러도 초록이라, 만료로 두고 네트워크를 부르면 기록한다."""
    cfg = _both(env)
    for p in (pool.exec_creds("edge01"), pool.read_creds("edge01")):
        c = json.load(open(p))
        c["claudeAiOauth"]["expiresAt"] = int((time.time() - 60) * 1000)
        json.dump(c, open(p, "w"))
    calls = []

    def boom(req, *a, **kw):
        calls.append(getattr(req, "full_url", req))
        raise OSError("sync 가 네트워크를 불렀다")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    before = {p: open(p, "rb").read() for p in (pool.exec_creds("edge01"), pool.read_creds("edge01"))}
    os.remove(os.path.join(cfg, "skills"))
    assert pool.sync("edge01", base=env["base"], base_state=env["state"])["links"] == ["skills"]
    assert calls == []
    assert {p: open(p, "rb").read() for p in before} == before


def test_sync_leaves_unreadable_account_state_alone(env):
    """계정 `.claude.json` 이 쓰는 중이거나 깨져 못 읽히면 덮어쓰지 않는다 — 계정이 로그인하며 쓴 신원을 지우지 않게."""
    cfg = _both(env)
    sp = os.path.join(cfg, ".claude.json")
    with open(sp, "w") as f:
        f.write('{"oauthAccount": {"accountUuid": "acct-uu')
    raw = open(sp, "rb").read()
    _trust_home(env, "/work/d")
    with pytest.raises(pool.PoolError, match="못 읽어 건드리지 않는다"):
        pool.sync("edge01", base=env["base"], base_state=env["state"])
    assert open(sp, "rb").read() == raw


def test_check_reads_exec_chain_read_only_only(env, monkeypatch):
    """실행용 사슬(#814)은 읽기 전용 확인 뒤에도 갱신 길(`ensure_token` 의 읽기 전용 아닌 부름)을 타지 않는다 —
    확인과 프로필 GET 사이에 만료 경계가 걸려도 사슬을 갱신하지 않게."""
    _both(env)
    seen = []
    real = oauthusage.ensure_token

    def spy(creds_path, **kw):
        seen.append((creds_path, bool(kw.get("read_only"))))
        return real(creds_path, **kw)
    monkeypatch.setattr(oauthusage, "ensure_token", spy)
    assert pool.check("edge01", base=env["base"], http=FakeHttp({"e-tok": "u-1", "r-tok": "u-1"})) == []
    exec_calls = [ro for p, ro in seen if p == pool.exec_creds("edge01")]
    assert exec_calls and all(exec_calls)


def test_cli_list_survives_unreadable_executor_conf(env, capsys, monkeypatch):
    """실행기 설정이 권한으로 안 열려도 `account list` 는 traceback 없이 저장소별 신뢰만 건너뛴다."""
    import config
    cli = _cli()
    _home_base(env, monkeypatch)
    pool.prepare("edge01")

    def denied(*a, **kw):
        raise PermissionError(13, "Permission denied", config.EXECUTOR_CONF_PATH)
    monkeypatch.setattr(config, "executor_conf", denied)
    assert cli.cmd_account(["list"]) in (0, 1)
    err = capsys.readouterr().err
    assert "저장소별 신뢰는 안 본다" in err and "Traceback" not in err


def test_sync_refuses_unknown_account(env):
    with pytest.raises(pool.PoolError, match="그런 계정이 없다"):
        pool.sync("ghost", base=env["base"], base_state=env["state"])
    assert not os.path.exists(env["root"] / "ghost")


def test_check_reports_missing_trust_per_repo(env):
    """신뢰가 한 건이라도 있으면 「정상」이던 점검 — 실행기 설정 `[repos]` 의 경로마다 대조해 빠진 저장소를 낸다."""
    _prep(env)
    repos = {"org/a": "/work/a", "org/d": "/work/d", "org/a-sub": "/work/a/pkg"}
    probs = pool.check("edge01", base=env["base"], http=FakeHttp({}), repo_paths=repos)
    assert [p for p in probs if p.startswith("폴더 신뢰")] == [
        "폴더 신뢰 없음: org/d (/work/d) — executor account sync edge01"]
    _trust_home(env, "/work/d")
    pool.sync("edge01", base=env["base"], base_state=env["state"])
    probs = pool.check("edge01", base=env["base"], http=FakeHttp({}), repo_paths=repos)
    assert not [p for p in probs if p.startswith("폴더 신뢰")]


# ── CLI ───────────────────────────────────────────────────────────────────

def _cli():
    path = str(WD / "bin" / "executor")
    spec = importlib.util.spec_from_loader("executor_cli", importlib.machinery.SourceFileLoader("executor_cli", path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_cli_account_list_on_off_remove(env, capsys, monkeypatch):
    cli = _cli()
    monkeypatch.setattr(pool, "check", lambda name, **kw: ["폴더 신뢰 없음"])    # 네트워크 없이
    assert cli.cmd_account(["list"]) == 0
    assert "풀에 계정이 없다" in capsys.readouterr().out
    _prep(env)
    assert cli.cmd_account(["off", "edge01"]) == 0 and pool.is_off("edge01")
    assert cli.cmd_account(["list"]) == 0
    out = capsys.readouterr().out
    assert "edge01" in out and "꺼짐" in out and "폴더 신뢰 없음" in out
    assert cli.cmd_account(["on", "edge01"]) == 0 and not pool.is_off("edge01")
    assert cli.cmd_account(["on", "ghost"]) == 1
    assert cli.cmd_account(["on", "../x"]) == 1
    assert cli.cmd_account(["remove", "edge01"]) == 0 and not os.path.exists(env["root"] / "edge01")
    assert cli.cmd_account(["bogus"]) is None and cli.cmd_account([]) is None
    assert cli.cmd_account(["add"]) is None


def test_cli_account_list_points_console_off_to_screen(env, capsys, monkeypatch):
    """`list` 의 켜짐·꺼짐은 셸 off 파일만 본다 — 콘솔에서 끈 것은 화면에서 본다는 한 줄을 붙인다."""
    cli = _cli()
    monkeypatch.setattr(pool, "check", lambda name, **kw: [])
    _prep(env)
    assert cli.cmd_account(["list"]) == 0
    assert "콘솔 끔은 화면(/infra/claude)에서" in capsys.readouterr().out


def _home_base(env, monkeypatch):
    """CLI 는 기준 인자를 안 넘긴다 — 진짜 홈 대신 시험 기준을 보게."""
    monkeypatch.setattr(pool, "_base", lambda base: env["base"])
    monkeypatch.setattr(pool, "_base_state", lambda base_state: env["state"])


def test_cli_account_sync_all_and_list_per_repo_trust(env, capsys, monkeypatch):
    import config
    cli = _cli()
    _home_base(env, monkeypatch)
    for name in ("edge01", "edge03"):
        pool.prepare(name)
    os.makedirs(os.path.dirname(config.EXECUTOR_CONF_PATH), exist_ok=True)
    with open(config.EXECUTOR_CONF_PATH, "w") as f:
        f.write('console = "https://h.example.com"\ntoken = "wde_x"\n[repos]\n"org/a" = "/work/a"\n"org/d" = "/work/d"\n')
    assert cli.cmd_account(["list"]) == 0
    out = capsys.readouterr().out
    assert out.count("폴더 신뢰 없음: org/d (/work/d)") == 2 and "org/a (" not in out
    _trust_home(env, "/work/d")
    assert cli.cmd_account(["sync"]) == 0                        # 이름 없이 — 모든 계정
    out = capsys.readouterr().out
    assert "edge01: 신뢰 1건" in out and "edge03: 신뢰 1건" in out
    assert cli.cmd_account(["sync", "edge01"]) == 0
    assert "edge01: 이미 맞다" in capsys.readouterr().out
    assert cli.cmd_account(["sync", "ghost"]) == 1
    assert cli.cmd_account(["list"]) == 0
    assert "폴더 신뢰 없음" not in capsys.readouterr().out


def test_cli_account_add_registered_points_to_sync(env, capsys, monkeypatch):
    cli = _cli()
    _home_base(env, monkeypatch)
    _both(env)
    assert cli.cmd_account(["add", "edge01"]) == 1
    assert "executor account sync edge01" in capsys.readouterr().out


def test_cli_main_routes_account(env, capsys):
    cli = _cli()
    assert cli.main(["executor", "account", "list"]) == 0
    assert cli.main(["executor", "account", "nope"]) == 2
