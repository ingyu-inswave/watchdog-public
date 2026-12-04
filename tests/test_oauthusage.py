"""oauthusage — 사용량 읽기와 읽기용 사슬 갱신(이슈 #1163 Task 2). 네트워크는 전부 가짜 http."""
import json
import os
import stat

import pytest

import oauthusage

NOW = 1_800_000_000  # 고정 '지금'(초)

USAGE = {
    "five_hour": {"utilization": 82.0, "resets_at": "2026-09-02T09:20:00+00:00"},
    "seven_day": {"utilization": 17.0, "resets_at": "2026-09-03T15:00:00+00:00"},
    "limits": [
        {"kind": "session", "percent": 82, "severity": "warning",
         "resets_at": "2026-09-02T09:20:00.299071+00:00", "scope": None},
        {"kind": "weekly_all", "percent": 17, "severity": "normal",
         "resets_at": "2026-09-03T15:00:00+00:00", "scope": None},
        {"kind": "weekly_scoped", "percent": 32, "severity": "normal",
         "resets_at": "2026-09-03T15:00:00+00:00",
         "scope": {"model": {"id": None, "display_name": "Fable"}}},
    ],
    "extra_usage": {"is_enabled": False},
}
PROFILE = {"account": {"uuid": "u-1", "email": "a@example.com"}}


def _creds(access="acc", refresh="ref", expires_in=8 * 3600):
    return {"claudeAiOauth": {
        "accessToken": access, "refreshToken": refresh,
        "expiresAt": (NOW + expires_in) * 1000,
        "scopes": ["user:profile", "user:inference"]}}


def _write(dirpath, creds):
    os.makedirs(dirpath, exist_ok=True)
    p = os.path.join(str(dirpath), ".credentials.json")
    with open(p, "w") as f:
        json.dump(creds, f)
    return p


class FakeHttp:
    """(method, url, headers, body) -> (status, json). 호출을 기록한다."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, method, url, headers=None, body=None, timeout=10):
        self.calls.append((method, url, headers or {}, body))
        r = self.routes[url]
        return r(headers, body) if callable(r) else r

    def token_calls(self):
        return [c for c in self.calls if c[1] == oauthusage.TOKEN_URL]


def test_refresh_rewrites_same_file_0600(tmp_path):
    p = _write(tmp_path, _creds(expires_in=60))          # 만료 5분 안쪽 -> 갱신
    os.chmod(p, 0o644)
    http = FakeHttp({oauthusage.TOKEN_URL: (200, {
        "access_token": "acc-new", "refresh_token": "ref-new", "expires_in": 3600})})
    tok, reason = oauthusage.ensure_token(p, now=NOW, http=http)
    assert (tok, reason) == ("acc-new", None)
    got = json.load(open(p))["claudeAiOauth"]
    assert got["accessToken"] == "acc-new" and got["refreshToken"] == "ref-new"
    assert got["expiresAt"] == (NOW + 3600) * 1000
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    assert os.path.exists(os.path.join(str(tmp_path), ".credentials.lock"))   # 잠금은 파일 옆
    assert not [n for n in os.listdir(tmp_path) if n.endswith(".tmp")]    # 임시 파일 잔재 없음


def test_refresh_saves_refresh_token_deadline(tmp_path):
    """서버가 준 refresh 체인 마감(남은 초)을 Claude Code 와 같은 필드로 되쓴다(이슈 #1367)."""
    p = _write(tmp_path, _creds(expires_in=60))
    http = FakeHttp({oauthusage.TOKEN_URL: (200, {
        "access_token": "acc-new", "refresh_token": "ref-new", "expires_in": 3600,
        "refresh_token_expires_in": 86400})})
    oauthusage.ensure_token(p, now=NOW, http=http)
    assert json.load(open(p))["claudeAiOauth"]["refreshTokenExpiresAt"] == (NOW + 86400) * 1000


def test_refresh_without_deadline_keeps_old_value(tmp_path):
    """응답에 마감이 없으면 있던 값을 지우지 않는다."""
    data = _creds(expires_in=60)
    data["claudeAiOauth"]["refreshTokenExpiresAt"] = 123
    p = _write(tmp_path, data)
    http = FakeHttp({oauthusage.TOKEN_URL: (200, {"access_token": "acc-new", "expires_in": 3600})})
    oauthusage.ensure_token(p, now=NOW, http=http)
    assert json.load(open(p))["claudeAiOauth"]["refreshTokenExpiresAt"] == 123


def test_invalid_grant_is_relogin(tmp_path):
    p = _write(tmp_path, _creds(expires_in=-10))
    before = open(p).read()
    http = FakeHttp({oauthusage.TOKEN_URL: (400, {"error": "invalid_grant"})})
    assert oauthusage.ensure_token(p, now=NOW, http=http) == (None, "relogin")
    assert open(p).read() == before


def test_transient_http_reason(tmp_path):
    p = _write(tmp_path, _creds(expires_in=-10))
    http = FakeHttp({oauthusage.TOKEN_URL: (503, {})})
    assert oauthusage.ensure_token(p, now=NOW, http=http) == (None, "refresh HTTP 503")


def test_fresh_token_no_refresh_call(tmp_path):
    p = _write(tmp_path, _creds(expires_in=3600))
    http = FakeHttp({})
    assert oauthusage.ensure_token(p, now=NOW, http=http) == ("acc", None)
    assert http.calls == []


def test_read_only_expired_never_calls_token_endpoint(tmp_path):
    """실행용 사슬 같은 읽기 전용 자리 — 만료여도 갱신 끝점을 부르지 않고 파일도 그대로다."""
    p = _write(tmp_path, _creds(expires_in=-10))
    before = open(p).read()
    http = FakeHttp({})
    assert oauthusage.ensure_token(p, now=NOW, http=http, read_only=True) == (None, "expired")
    assert http.calls == [] and open(p).read() == before


def test_read_only_emptied_chain(tmp_path):
    p = _write(tmp_path, {"claudeAiOauth": {"accessToken": "", "refreshToken": "", "expiresAt": 0}})
    assert oauthusage.ensure_token(p, now=NOW, http=FakeHttp({}), read_only=True) == (None, "emptied")


def test_broken_file_reason(tmp_path):
    tok, reason = oauthusage.ensure_token(str(tmp_path / "none.json"), now=NOW, http=FakeHttp({}))
    assert tok is None and reason.startswith("자격증명 파일을 못 읽는다")


def test_read_usage_parses_limits(tmp_path):
    p = _write(tmp_path, _creds())
    http = FakeHttp({oauthusage.USAGE_URL: (200, USAGE)})
    got = oauthusage.read_usage(p, now=NOW, http=http)
    assert got == {"five_hour": 82.0, "seven_day": 17.0,
                   "resets": {"five_hour": "2026-09-02T09:20:00.299071+00:00",
                              "seven_day": "2026-09-03T15:00:00+00:00"}}
    assert isinstance(got["five_hour"], float)
    m, url, headers, _ = http.calls[0]
    assert (m, url) == ("GET", oauthusage.USAGE_URL)
    assert headers["Authorization"] == "Bearer acc" and headers["anthropic-beta"] == oauthusage.BETA


def test_read_usage_falls_back_to_summary_keys(tmp_path):
    p = _write(tmp_path, _creds())
    old = {k: USAGE[k] for k in ("five_hour", "seven_day")}
    got = oauthusage.read_usage(p, now=NOW, http=FakeHttp({oauthusage.USAGE_URL: (200, old)}))
    assert got["five_hour"] == 82.0 and got["seven_day"] == 17.0
    assert got["resets"]["five_hour"] == "2026-09-02T09:20:00+00:00"


def test_read_usage_missing_window_is_error_not_zero(tmp_path):
    """한 칸이 응답에 없으면 0% 로 읽지 않는다 — 여유 있는 계정으로 보이면 안 된다."""
    p = _write(tmp_path, _creds())
    http = FakeHttp({oauthusage.USAGE_URL: (200, {"five_hour": USAGE["five_hour"]})})
    with pytest.raises(oauthusage.UsageError):
        oauthusage.read_usage(p, now=NOW, http=http)


def test_read_usage_dead_chain_raises_reason(tmp_path):
    p = _write(tmp_path, _creds(expires_in=-10))
    http = FakeHttp({oauthusage.TOKEN_URL: (400, {"error": "invalid_grant"})})
    with pytest.raises(oauthusage.UsageError) as e:
        oauthusage.read_usage(p, now=NOW, http=http)
    assert e.value.reason == "relogin"


def test_read_usage_401_refreshes_once_and_retries(tmp_path):
    p = _write(tmp_path, _creds())
    seq = iter([(401, {}), (200, USAGE)])
    http = FakeHttp({oauthusage.USAGE_URL: lambda h, b: next(seq),
                     oauthusage.TOKEN_URL: (200, {"access_token": "acc2", "expires_in": 3600})})
    assert oauthusage.read_usage(p, now=NOW, http=http)["five_hour"] == 82.0
    assert len(http.token_calls()) == 1


def test_read_usage_http_error_reason(tmp_path):
    p = _write(tmp_path, _creds())
    with pytest.raises(oauthusage.UsageError) as e:
        oauthusage.read_usage(p, now=NOW, http=FakeHttp({oauthusage.USAGE_URL: (503, {})}))
    assert e.value.reason == "usage HTTP 503"


def test_profile_uuid(tmp_path):
    p = _write(tmp_path, _creds())
    http = FakeHttp({oauthusage.PROFILE_URL: (200, PROFILE)})
    assert oauthusage.profile_uuid(p, http=http) == "u-1"
    with pytest.raises(oauthusage.UsageError):
        oauthusage.profile_uuid(p, http=FakeHttp({oauthusage.PROFILE_URL: (500, {})}))


def test_constants_unchanged():
    assert oauthusage.TOKEN_URL == "https://platform.claude.com/v1/oauth/token"
    assert oauthusage.USAGE_URL == "https://api.anthropic.com/api/oauth/usage"
    assert oauthusage.PROFILE_URL == "https://api.anthropic.com/api/oauth/profile"
    assert oauthusage.CLIENT_ID == "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
    assert oauthusage.BETA == "oauth-2025-04-20"
    assert oauthusage.USER_AGENT == "claude-cli/2.1.258 (external, cli)"
