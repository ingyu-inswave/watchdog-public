"""서버의 판 문(이슈 #2294 판 D 작업 1, 3.2·3.3·2.4).

순수 `version_gate.check` 의 받기·거절 표, 루프백 서버에서 `health`·`me` 는 문 밖이고 나머지 API 는 426 평평한 본문으로
거절하는지, 거절돼도 토큰의 `last_version` 이 남는지, 폭 설정 0·5, 401 이 426 보다 먼저인지, 포털이 판 머리 없이 열리고
허용 최저 호환과 사람마다 콘솔 판을 보이는지를 잰다. 같은 프로세스에서 `release.COMPAT` 를 바꾸면 콘솔 쪽 판 머리도
따라 바뀌므로 콘솔 판 머리는 손으로 싣는다."""
import pytest

import release
import tracker

from server import conntoken, version_gate
from server_api_fixture import Running as ApiRunning
from test_server_portal import Running as PortalRunning

S = (5, 40)
LAG = 2
BODY_KEYS = {"error", "message", "server_version", "min_version", "console_version"}


def _check(value, s=S, lag=LAG):
    headers = {} if value is None else {version_gate.HEADER: value}
    return version_gate.check(headers, s, lag)


# ── 순수 검사 ─────────────────────────────────────────────────────────

def test_same_compat_and_cn_zero_accepted():
    assert _check("5.40") is None
    assert _check("5.0") is None


def test_release_only_behind_accepted():
    assert _check("5.7") is None


def test_compat_within_lag_accepted():
    assert _check("3.1") is None
    assert _check("4.99") is None


def test_compat_outside_lag_refused():
    assert _check("2.999") == (426, {"error": "upgrade_required",
                                     "message": "콘솔 판이 서버가 받는 폭 밖이다 — 호환 3 이상으로 올려라",
                                     "server_version": "5.40", "min_version": 3, "console_version": "2.999"})


@pytest.mark.parametrize("value, shown", [(None, ""), ("", ""), ("412", "412"), ("abc", "abc"), ("5.", "5."),
                                          ("5.4.1", "5.4.1"), ("  abc ", "abc")])
def test_missing_or_malformed_refused(value, shown):
    hit = _check(value)
    assert hit is not None
    code, body = hit
    assert code == 426 and set(body) == BODY_KEYS
    assert body["error"] == "upgrade_required" and body["min_version"] == 3
    assert body["console_version"] == shown


def test_release_hundreds_behind_same_compat_accepted():
    assert _check("5.1", s=(5, 900)) is None


def test_parse_and_minimum():
    assert version_gate.parse(" 5.40 ") == (5, 40)
    assert version_gate.parse("5.4.1") is None
    assert version_gate.minimum((1, 0), 2) == -1
    assert version_gate.text_of((5, 40)) == "5.40"


# ── HTTP ──────────────────────────────────────────────────────────────

OLD = {"X-Watchdog-Version": "1.0"}


@pytest.fixture
def api_run(monkeypatch):
    monkeypatch.setattr(release, "COMPAT", 5)
    r = ApiRunning()
    yield r
    r.close()


def test_health_and_me_answer_outside_lag(api_run):
    code, _, out = api_run.api.call("GET", "/health", headers=OLD)
    assert code == 200 and out["ok"] is True
    code, _, out = api_run.api.get("/me", headers=OLD)
    assert code == 200
    assert out["version"]["ok"] is False and out["version"]["min"] == 3 and out["version"]["console"] == "1.0"


def test_api_refuses_outside_lag_with_flat_body(api_run):
    code, hdrs, out = api_run.api.get("/changes?after=0", headers=OLD)
    assert code == 426 and set(out) == BODY_KEYS
    assert out["error"] == "upgrade_required" and out["min_version"] == 3 and out["console_version"] == "1.0"
    assert out["server_version"] == f"5.{release.number()}"   # 발행 트리면 release.json 의 번호
    assert hdrs["X-Watchdog-Server-Version"] == f"5.{release.number()}"
    code, hdrs, out = api_run.api.post("/issues", {"fields": {"title": "팀 일", "size": "S"}, "projects": ["team"]},
                                       headers=OLD)
    assert code == 426 and set(out) == BODY_KEYS
    assert hdrs["X-Watchdog-Server-Version"] == f"5.{release.number()}"
    c = api_run.db()
    try:
        assert c.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 0
    finally:
        c.close()


def test_refused_request_still_records_last_version(api_run):
    code, _, _ = api_run.api.get("/changes?after=0", headers=OLD)
    assert code == 426
    c = api_run.db()
    try:
        row = c.execute("SELECT t.last_version FROM conn_token t JOIN user u ON u.id=t.user_id"
                        " WHERE u.github_login='alice'").fetchone()
    finally:
        c.close()
    assert row["last_version"] == "1.0"


def test_lag_setting_0_and_5(api_run):
    tracker.setting_set(api_run.conn, "team.version_lag", "0")
    code, _, _ = api_run.api.get("/changes?after=0", headers={"X-Watchdog-Version": "4.0"})
    assert code == 426
    code, _, _ = api_run.api.get("/changes?after=0", headers={"X-Watchdog-Version": "5.0"})
    assert code == 200
    tracker.setting_set(api_run.conn, "team.version_lag", "5")
    code, _, _ = api_run.api.get("/changes?after=0", headers={"X-Watchdog-Version": "0.0"})
    assert code == 200


def test_401_before_version_gate(api_run):
    code, _, out = api_run.api.call("GET", "/changes?after=0", token="", who="nobody",
                                    headers={"X-Watchdog-Version": "0.0"})
    assert code == 401 and out["error"] == "no_token"


def test_epoch_check_after_version_gate(api_run):
    """426 이 410 보다 먼저다 — 세대가 틀려도 판이 폭 밖이면 426."""
    code, _, out = api_run.api.get("/changes?after=0", headers={**OLD, "X-Watchdog-Epoch": "other-epoch"})
    assert code == 426 and out["error"] == "upgrade_required"


# ── 포털 ──────────────────────────────────────────────────────────────

@pytest.fixture
def portal(monkeypatch):
    monkeypatch.setattr(release, "COMPAT", 5)
    r = PortalRunning()
    yield r
    r.close()


def test_portal_screens_200_without_version_header(portal):
    cl = portal.login(portal.alice)
    for path in ("/", "/people"):
        code, _, _ = cl.get(path)
        assert code == 200, path


def test_root_shows_minimum_compat(portal):
    _, _, text = portal.login(portal.alice).get("/")
    assert "허용 최저 호환 <code>3</code>" in text


def _person_meta(text, login):
    """사람 화면에서 그 사람 줄의 `meta` 글."""
    start = text.index(f"<b>{login}</b>")
    meta = text.index('<p class="meta">', start)
    return text[meta:text.index("</p>", meta)]


def test_people_console_version_column(portal):
    ids = [conntoken.issue(portal.conn, portal.alice, label)[0] for label in ("pc1", "pc2")]
    with portal.conn:
        portal.conn.execute("UPDATE conn_token SET last_version=? WHERE id=?", ("4.10", ids[0]))
        portal.conn.execute("UPDATE conn_token SET last_version=? WHERE id=?", ("5.2", ids[1]))
    cl = portal.login(portal.alice)
    _, _, text = cl.get("/people")
    alice = _person_meta(text, "alice")
    assert "콘솔 판 4.10" in alice and "갱신 필요" not in alice
    assert "콘솔 판 —" in _person_meta(text, "bob")
    with portal.conn:
        portal.conn.execute("UPDATE conn_token SET last_version=? WHERE id=?", ("2.9", ids[1]))
    _, _, text = cl.get("/people")
    alice = _person_meta(text, "alice")
    assert "콘솔 판 2.9" in alice and "갱신 필요" in alice
