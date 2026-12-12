"""팀 웹 푸시 서버(EdgeSquare 연계 API 「표준 웹 푸시(VAPID)」) 호출 — 설정 읽기와 다섯 호출 중 넷(공개키·구독·해지·발송).

계약은 EdgeSquare 저장소 `docs/dev/messaging-stage1/README.md` 「표준 웹 푸시(VAPID)」 절이다. 경로는 `<서버>/api/v2/messaging/web-push`
아래, 머리 `X-ESQ-Api-Token`(`WEB_PUSH` 범위 연계 API 토큰), 오류 본문은 `{"code": …}`. 모든 호출에 `edgeAppId`·`webAppId` 를
싣는다 — `webAppId` 를 빼면 같은 업무에 웹 앱이 둘 이상일 때 409 `WEB_APP_AMBIGUOUS` 다.

**토큰은 이 프로세스만 쥔다.** 부를 때마다 토큰 파일에서 한 줄을 읽고(빈 값이면 부르지 않는다), 머리로만 싣는다 — 반환값·
로그·예외 글에 싣지 않는다. 브라우저는 EdgeSquare 에 닿지 않고 관제소가 대신 부른다(`wppage`). 리다이렉트는 따르지 않는다
(토큰 머리가 다른 호스트로 넘어가지 않게).

설정은 사이트 설정 절 `[plugins.webpush]` 가 정본이고 env `WATCHDOG_WEBPUSH_<키 대문자>` 가 이긴다. 부를 때마다 읽는다(시험이 갈아
끼운다). 사내 서버 주소 같은 사이트 값은 기본값을 두지 않는다 — 비면 「설정 없음」으로 부르지 않는다.

트래커 DB 가 운영 자리가 아닌 프로세스(사본 콘솔)는 루프백이 아닌 서버를 부르지 않는다(`is_copy`, 이슈 #20140). 설정과 토큰 파일이 산
콘솔과 같아서, 부르면 사본의 건수로 지은 알림이 실제 폰에 선다.
"""
import http.client
import json
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request

import sitecfg
import teamapi
import tracker
import wdhome

API_PREFIX = "/api/v2/messaging/web-push"
TOKEN_HEADER = "X-ESQ-Api-Token"
TIMEOUT = 5                       # 발송처 시한(5초)
MAX_RESPONSE_BYTES = 64 * 1024
DEFAULT_TOKEN_NAME = "webpush-token"     # 상태 뿌리(`wdhome`) 아래 — 부를 때 푼다
KEYS = ("server", "edge_app_id", "web_app_id", "token_file", "device_prefix")
DEVICE_KEY_RE = re.compile(r"[A-Za-z0-9_.-]{1,50}")
DEVICE_RE = re.compile(r"[A-Za-z0-9]{4,16}")      # 브라우저가 짓는 난수 꼬리(8자) — 넉넉히 받되 글자는 좁게
PREFIX_MAX = 30


class Conf:
    """설정 다섯 칸. 토큰은 들지 않는다(부를 때 `token_file` 에서 읽는다)."""

    def __init__(self, server="", edge_app_id="", web_app_id="", token_file="", device_prefix=""):
        self.server = (server or "").rstrip("/")
        self.edge_app_id = edge_app_id or ""
        self.web_app_id = web_app_id or ""
        self.token_file = os.path.expanduser(token_file or wdhome.path(DEFAULT_TOKEN_NAME))
        self.device_prefix = device_prefix or default_prefix()

    def __repr__(self):
        return f"Conf(server={self.server!r}, edge_app_id={self.edge_app_id!r}, web_app_id={self.web_app_id!r})"

    def missing(self):
        """빠진 필수 칸 이름 목록 — 비면 부를 수 있다(토큰 파일은 부를 때 잰다)."""
        return [k for k in ("server", "edge_app_id", "web_app_id") if not getattr(self, k)]

    def app(self):
        return {"edgeAppId": self.edge_app_id, "webAppId": self.web_app_id}


def default_prefix():
    """기기 키 접두 기본값 — `wd-` + 호스트 이름(`[A-Za-z0-9-]` 만). 기기 키는 업무·웹 앱 안에서 팀 전체 고유라
    (남이 쓰면 409 `DEVICE_KEY_TAKEN`) 팀원 관제소끼리 겹치지 않게 호스트를 넣는다."""
    host = re.sub(r"[^A-Za-z0-9-]", "", socket.gethostname() or "") or "host"
    return ("wd-" + host)[:PREFIX_MAX]


def conf(env=None):
    """지금 설정 — env `WATCHDOG_WEBPUSH_<KEY>` 가 사이트 설정 `[plugins.webpush] <key>` 를 이긴다."""
    env = os.environ if env is None else env
    sec = sitecfg.section("webpush")
    vals = {}
    for k in KEYS:
        v = env.get(f"WATCHDOG_WEBPUSH_{k.upper()}")
        vals[k] = str(v if v is not None else sec.get(k, "") or "")
    return Conf(**vals)


def is_copy(c):
    """이 서버를 부르면 안 되는 사본 DB 프로세스인가 — 잣대는 팀 동기화·사외 길과 같다(`teamapi.is_copy`)."""
    return teamapi.is_copy(tracker.DB_PATH, c.server)


def read_token(path):
    """토큰 파일 첫 줄 — 없거나 못 읽거나 비면 빈 글. 내용은 어디에도 찍지 않는다."""
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def device_key(c, device):
    """기기 키 — `<접두>-<브라우저 난수>`. 꼴이 틀리면 None."""
    if not isinstance(device, str) or not DEVICE_RE.fullmatch(device):
        return None
    key = f"{c.device_prefix}-{device}"
    return key if DEVICE_KEY_RE.fullmatch(key) else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


class Result(dict):
    """호출 결과 `{status, code, data}` — status 0 은 부르지 못했다(설정·토큰 없음·사본 DB·연결 실패). `code` 는 서버 오류 코드나
    관제소가 붙인 사유 낱말, `data` 는 성공 본문(dict). 토큰·끝점·구독 키는 들지 않는다."""

    @property
    def ok(self):
        return 200 <= self["status"] < 300


def _res(status, code="", data=None):
    return Result(status=status, code=code, data=data or {})


def call(c, method, sub, query=None, body=None, timeout=TIMEOUT):
    """연계 API 한 번. 설정이 비면 `NO_CONFIG`, 사본 DB 면 `COPY_DB`, 토큰이 비면 `NO_TOKEN`, 연결 실패면 `UNREACHABLE`(status 0)."""
    if c.missing():
        return _res(0, "NO_CONFIG")
    if is_copy(c):
        return _res(0, "COPY_DB")
    token = read_token(c.token_file)
    if not token:
        return _res(0, "NO_TOKEN")
    url = c.server + API_PREFIX + sub
    if query:
        url += "?" + urllib.parse.urlencode(query)
    headers = {TOKEN_HEADER: token, "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        try:
            with _OPENER.open(req, timeout=timeout) as r:
                status, raw = r.status, r.read(MAX_RESPONSE_BYTES)
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read(MAX_RESPONSE_BYTES)      # 오류 본문을 읽다 끊겨도 아래에서 받는다
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        # 예외 글에는 주소가 들 수 있어 종류만 남긴다
        print(f"[webpush] {method} {sub} 연결 실패: {type(e).__name__}", file=sys.stderr)
        return _res(0, "UNREACHABLE")
    try:
        obj = json.loads(raw) if raw else {}
    except ValueError:
        obj = {}
    if not isinstance(obj, dict):
        obj = {}
    if 200 <= status < 300:
        return _res(status, "", obj)
    code = obj.get("code") if isinstance(obj.get("code"), str) else ""
    return _res(status, code[:64])


def vapid_key(c=None):
    """공개키 — 성공이면 `data.publicKey`(브라우저 구독의 applicationServerKey, base64url)."""
    c = c or conf()
    return call(c, "GET", "/vapid-key", query=c.app())


def put_subscription(c, key, subscription):
    """구독 등록·갈아 끼우기 — 성공 `data.created`(새 구독이면 참)."""
    return call(c, "PUT", "/subscriptions", body=dict(c.app(), deviceKey=key, subscription=subscription))


def delete_subscription(c, key):
    """구독 해지 — 204."""
    return call(c, "DELETE", "/subscriptions", query=dict(c.app(), deviceKey=key))


def send(c, body):
    """발송 — 성공 `data.eventId`(문자열)·`data.candidateCount`. `body` 는 업무 칸을 뺀 몸통(이 함수가 붙인다)."""
    return call(c, "POST", "/send", body=dict(body, **c.app()))
