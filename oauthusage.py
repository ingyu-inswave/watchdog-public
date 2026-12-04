"""Claude OAuth 사용량 읽기와 읽기용 사슬 갱신(무인 계정 풀, 이슈 #1163).

개인 `/infra/claude` 화면(`claude_usage.py`, 이슈 #279)이 쓰던 몸통을 핵심으로 옮겼다.
공용 실행기의 계정 풀이 같은 끝점을 부르는데 발행본에는 개인 층이 없어서다 — import 방향은
개인 -> 핵심 하나뿐이고, 이 모듈은 개인 층을 import 하지 않는다(`tests/test_all_plugins_off.py`).

출처는 Claude Code 의 `/usage` 가 쓰는 OAuth API 둘이다.
- `GET api.anthropic.com/api/oauth/usage` — `limits[]`(kind·percent·resets_at)가 정본,
  `five_hour`/`seven_day` 는 그 요약이다.
- `GET api.anthropic.com/api/oauth/profile` — 계정 uuid·이메일.
둘 다 `anthropic-beta` 헤더와 Bearer access token 이 필요하다. access token 은 8시간이라
만료 5분 전이면 refresh token 으로 갱신하고 **같은 파일에 되쓴다**(0600·원자). 갱신
끝점·client_id·User-Agent 는 claude 바이너리(2.1.258)에서 읽은 값이다(UA 없이 보내면
Cloudflare 1010 으로 403 — 토큰 문제가 아니다).

이 모듈은 자격증명 **경로**를 받는다 — 어느 사슬(읽기용·예비·개인 계정)인지는 호출자가 안다.
refresh 는 refresh token 을 회전시키므로 한 사슬을 두 곳이 갱신하면 늦은 쪽이 죽는다.
그래서 갱신하는 자리는 호출자가 정한다: 갱신해도 되는 사슬은 `read_only=False`, Claude Code 가
들고 있는 사슬(실행용·이 머신 홈)은 `read_only=True` 로 읽기만 한다.
"""
import fcntl
import json
import os
import tempfile
import time
import urllib.error
import urllib.request

TOKEN_URL = "https://platform.claude.com/v1/oauth/token"
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
PROFILE_URL = "https://api.anthropic.com/api/oauth/profile"
CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
BETA = "oauth-2025-04-20"
# platform.claude.com 은 Cloudflare 가 브라우저 서명으로 거른다 — Python-urllib
# 기본 UA 는 Error 1010(403 browser_signature_banned)로 막혀 만료 뒤 첫 refresh
# 부터 전 계정이 「refresh HTTP 403」 이 됐다(2026-09-03 실측, 이슈 #303). 형식은
# claude 2.1.258 바이너리의 `claude-cli/${VERSION} (external, cli)` 그대로.
USER_AGENT = "claude-cli/2.1.258 (external, cli)"
# 만료 이 안쪽이면 미리 갱신 — 곧 죽을 토큰으로 호출하면 한 번은 401 을 본다.
EXPIRY_SKEW_SEC = 300
# refresh 응답에 expires_in 이 없을 때의 수명 — 0 으로 두면 매 수집마다 회전한다.
DEFAULT_TTL_SEC = 8 * 3600


class UsageError(Exception):
    """사용량·프로필을 못 읽었다. `reason` 은 `ensure_token` 의 사유(`relogin`·`expired`·
    `emptied`·`refresh HTTP n`·파일 결함 글)이거나 `usage HTTP n`·`profile HTTP n`·응답 결함 글이다.
    `relogin`·`emptied` 만 그 사슬이 죽었다는 뜻이고 나머지는 일시 장애일 수 있다."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


# ── HTTP ────────────────────────────────────────────────────────────────

def http(method, url, headers=None, body=None, timeout=10):
    """(status, json|{}) — 4xx/5xx 도 예외 없이 상태로 돌려준다. 테스트는
    같은 시그니처의 가짜를 끼운다."""
    data = body.encode() if isinstance(body, str) else body
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    try:
        return status, json.loads(raw) if raw else {}
    except ValueError:
        return status, {}


def auth_headers(token):
    return {"Authorization": f"Bearer {token}", "anthropic-beta": BETA,
            "Accept": "application/json"}


# ── 자격증명 파일 ─────────────────────────────────────────────────────────

def load_creds(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_creds(path, data):
    """원자 저장 + 0600 — Claude Code 와 같은 파일 형식·권한을 지킨다."""
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".credentials.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except FileNotFoundError:
            pass
        raise


def emptied(data):
    """Claude Code 가 refresh 거절(invalid_grant) 뒤 비운 자리 — refresh 토큰이
    없으면 누구도 되살릴 수 없는 체인이다(2.1.285 `s3n`: 두 토큰 "" · expiresAt 0)."""
    o = data.get("claudeAiOauth") if isinstance(data, dict) else None
    return isinstance(o, dict) and not o.get("refreshToken")


def _refresh_locked(path, now, http):
    """잠금 안에서 파일을 **다시 읽고** 아직 만료면 refresh — 스레드와 프로세스가 같은
    refresh token 으로 겹쳐 POST 하면 늦은 쪽이 invalid_grant 를 받아 멀쩡한 계정이
    '재로그인' 으로 보인다(리뷰 I3). 잠금은 파일 옆 `.credentials.lock`(프로세스 간 flock)."""
    creds = load_creds(path)
    oauth = creds["claudeAiOauth"]
    exp = (oauth.get("expiresAt") or 0) / 1000
    if exp > now + EXPIRY_SKEW_SEC:
        return oauth["accessToken"], None
    refresh = oauth.get("refreshToken")
    if not refresh:
        return None, "relogin"
    # scope 는 claude 2.1.258 이 보내는 그대로 — 빼면 서버가 기본 scope 로
    # 좁힌 토큰을 줄 수 있다(리뷰 I1 — 서버 동작은 미실측, 바이너리 형식만 실측).
    body = json.dumps({"grant_type": "refresh_token", "refresh_token": refresh,
                       "client_id": CLIENT_ID,
                       "scope": " ".join(oauth.get("scopes") or [])})
    status, got = http("POST", TOKEN_URL,
                       {"Content-Type": "application/json",
                        "Accept": "application/json",
                        "User-Agent": USER_AGENT}, body)
    if status in (400, 401):
        return None, "relogin"
    if status != 200 or not got.get("access_token"):
        # 일시 장애(5xx·429·빈 본문)는 재로그인이 아니다 — 등록 명령을 띄우면
        # 사용자가 멀쩡한 계정을 지우고 다시 넣는다(리뷰 I4).
        return None, f"refresh HTTP {status}"
    oauth["accessToken"] = got["access_token"]
    if got.get("refresh_token"):
        oauth["refreshToken"] = got["refresh_token"]
    ttl = int(got.get("expires_in") or DEFAULT_TTL_SEC)
    oauth["expiresAt"] = int((now + ttl) * 1000)
    # refresh 체인의 절대 마감(남은 초) — Claude Code 2.1.312 와 같은 필드로 되쓴다. 안 쓰면 풀 사본엔
    # Claude Code 가 마지막에 쓴 낡은 값이 남는다. 갱신해도 마감은 안 늘어난다(이슈 #1367 실측)
    try:
        rt_left = int(got.get("refresh_token_expires_in") or 0)
    except (TypeError, ValueError):
        rt_left = 0
    if rt_left > 0:
        oauth["refreshTokenExpiresAt"] = int((now + rt_left) * 1000)
    if got.get("scope"):
        oauth["scopes"] = str(got["scope"]).split()
    save_creds(path, creds)
    return oauth["accessToken"], None


def ensure_token(creds_path, *, now=None, http=http, force=False, read_only=False):
    """(access_token|None, reason|None). reason: relogin(refresh 거절) ·
    expired(읽기 전용인데 만료) · emptied(읽기 전용인데 비워진 사슬) ·
    `refresh HTTP n`(일시 실패) · 파일 결함.
    read_only=True 면 만료여도 갱신 끝점을 부르지 않고 파일도 안 건드린다.
    force=True 는 만료 시각과 무관하게 refresh(usage 401 뒤 1회 재시도용)."""
    now = now if now is not None else time.time()
    try:
        creds = load_creds(creds_path)
        oauth = creds["claudeAiOauth"]
        token = oauth["accessToken"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        return None, f"자격증명 파일을 못 읽는다: {e}"
    exp = (oauth.get("expiresAt") or 0) / 1000
    if exp > now + EXPIRY_SKEW_SEC and not force:
        return token, None
    if read_only:
        return None, "emptied" if emptied(creds) else "expired"
    lock_path = os.path.join(os.path.dirname(creds_path), ".credentials.lock")
    with open(lock_path, "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            if force:
                # 재읽기에서 '아직 유효' 로 돌아오지 않게 만료로 간주시킨다 —
                # 잠금 안에서 다른 쪽이 이미 갱신했으면 그 새 토큰이 돌아온다.
                fresh_exp = (load_creds(creds_path)["claudeAiOauth"].get("expiresAt") or 0) / 1000
                if fresh_exp > exp:
                    return load_creds(creds_path)["claudeAiOauth"]["accessToken"], None
                creds["claudeAiOauth"]["expiresAt"] = 0
                save_creds(creds_path, creds)
            return _refresh_locked(creds_path, now, http)
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)


# ── 읽기 ────────────────────────────────────────────────────────────────

# (결과 키, limits[] 의 kind, 요약 키)
_WINDOWS = (("five_hour", "session", "five_hour"), ("seven_day", "weekly_all", "seven_day"))


def _window(usage, kind, key):
    """(퍼센트 float 0~100, resets_at 문자열) — `limits[]` 가 정본, 없으면 요약 키.
    둘 다 없으면 None: 칸이 없는 것을 0% 로 읽으면 여유 있는 계정으로 보인다."""
    for lim in usage.get("limits") or []:
        if isinstance(lim, dict) and lim.get("kind") == kind \
                and isinstance(lim.get("percent"), (int, float)):
            return _clamp(lim["percent"]), str(lim.get("resets_at") or "")
    w = usage.get(key)
    if isinstance(w, dict) and isinstance(w.get("utilization"), (int, float)):
        return _clamp(w["utilization"]), str(w.get("resets_at") or "")
    return None


def _clamp(pct):
    return max(0.0, min(100.0, float(pct)))


def _get(url, creds_path, now, http):
    """인증 GET — 401 이면 refresh 1회 뒤 다시(expiresAt 은 미래인데 서버가 폐기한 토큰,
    Claude Code 와 같다). (status, json). 토큰을 못 얻으면 UsageError."""
    token, reason = ensure_token(creds_path, now=now, http=http)
    if token is None:
        raise UsageError(reason)
    status, body = http("GET", url, auth_headers(token))
    if status == 401:
        token, reason = ensure_token(creds_path, now=now, http=http, force=True)
        if token is None:
            raise UsageError(reason)
        status, body = http("GET", url, auth_headers(token))
    if status == 401:
        raise UsageError("relogin")
    return status, body


def read_usage(creds_path, *, now=None, http=http):
    """`{"five_hour": float, "seven_day": float, "resets": {"five_hour": iso, "seven_day": iso}}`
    — 퍼센트는 0~100. 못 읽으면 UsageError(`reason` 참고). 이 사슬은 갱신해도 되는 사슬이어야
    한다(읽기용 사슬); 실행용 사슬로 부르지 마라."""
    now = now if now is not None else time.time()
    status, usage = _get(USAGE_URL, creds_path, now, http)
    if status != 200 or not isinstance(usage, dict):
        raise UsageError(f"usage HTTP {status}")
    out = {"resets": {}}
    for result_key, kind, key in _WINDOWS:
        got = _window(usage, kind, key)
        if got is None:
            raise UsageError(f"usage 응답에 {result_key} 칸이 없다")
        out[result_key], out["resets"][result_key] = got
    return out


def profile_uuid(creds_path, *, now=None, http=http):
    """이 사슬이 가리키는 계정의 uuid — 실행용·읽기용 두 사슬이 같은 계정인지 대조하는 데 쓴다."""
    now = now if now is not None else time.time()
    status, prof = _get(PROFILE_URL, creds_path, now, http)
    return profile_uuid_of(status, prof)


def profile_uuid_of(status, prof):
    """프로필 응답(status, json)의 계정 uuid — 못 읽으면 UsageError. 토큰을 따로 얻는 쪽(갱신하면 안 되는 사슬)이 쓴다."""
    uuid = str(((prof or {}).get("account") or {}).get("uuid") or "") if isinstance(prof, dict) else ""
    if status != 200 or not uuid:
        raise UsageError(f"profile HTTP {status}" if status != 200 else "profile 응답에 uuid 가 없다")
    return uuid
