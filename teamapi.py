"""팀 서버를 부르는 얇은 클라이언트(이슈 #2294 판 B 2.5) — 콘솔 쪽에 남는 표준 라이브러리 HTTP 한 자리.

- **주소**는 사이트 설정 `[team] url` — 서버 사이트의 뿌리(예 `https://<도메인>/watchdog`)이고 끝점은 그 아래
  `/api/v1/` 이다. 비우면 팀 서버를 쓰지 않는다.
- **토큰**은 `[team] token_file`(기본 `~/.watchdog/team-token`)의 첫 줄 — 포털 「내 연결 토큰」에서 받은 `wdc_` 글이고
  권한은 600 이다. 요청마다 `Authorization: Bearer <토큰>` 으로 싣는다.
- **판 머리** `X-Watchdog-Version: <호환>.<발행>`(`release.compat()`·`release.number()`, 작업 레포 원본은 발행 0)을 모든
  요청에 싣는다(2.3 「판 머리」). 머리 글은 `teamver.headers()` 한 자리가 낸다.
- 응답마다 `teamver.observe` 가 판 상태(`team.link`)를 고친다(판 D 3.4).
- **새 칸은 `teamver.server_at_least(k)` 가 참일 때만 싣는다** — 요청에 칸을 더하는 커밋은 `release.COMPAT` 을 올리고(계약 골든이
  바뀐다), 서버가 그 판보다 옛것이면 모르는 칸이라 400 이 난다(판 D 3.2).
- `call(method, path, …)` → `(코드, 사전 또는 바이트, 머리)`. 응답이 JSON 이면 사전, 아니면 바이트. 머리는 소문자 이름의
  사전이다. 닿지 못하면(이름 풀기·연결·시간 초과·TLS) 코드 0 과 `{"error": "net", "message": <사유>}`.
  연결(TCP·TLS 맞잡기)은 `CONNECT_TIMEOUT`(2초)에서 끊고, 붙은 뒤의 읽기는 요청의 `timeout` 을 기다린다(spec 3.5).
- 재시도와 보낼 칸(밀린 쓰기 줄)은 넣지 않는다 — 판 C 몫이다.

출처 머리(`config.cli_src_headers`, `X-Watchdog-Src`)는 싣지 않는다 — 그것은 관제소 **콘솔**이 CLI 와 화면 폼을 가르는
머리이고, 팀 서버의 출처는 쓰기 본문의 `src` 칸이다(2.3 「출처」). 이 모듈은 서버 모듈(`server/`)을 싣지 않는다 — 서버와는
HTTP 계약으로만 만난다."""
import http.client
import json as _json
import os
import socket
import stat
import urllib.error
import urllib.parse
import urllib.request

import sitecfg
import teamver
import wdhome

API = "/api/v1"
DEFAULT_TOKEN_FILE = wdhome.path("team-token")
TOKEN_PREFIX = "wdc_"
TIMEOUT = 15
LIVE_DB = wdhome.path("tracker.db")     # 이 자리가 아닌 DB 로 뜬 콘솔은 사본이다(`is_copy`)
CONNECT_TIMEOUT = 2      # 연결(TCP·TLS 맞잡기) 상한 — 요청의 기다림 상한(`timeout`)과 따로 잰다(spec 3.5 「연결 2초」)


def _connect_cap(read):
    return min(CONNECT_TIMEOUT, read) if isinstance(read, (int, float)) and read > 0 else CONNECT_TIMEOUT


class _CapConnect:
    """연결만 `CONNECT_TIMEOUT` 으로 잡고, 붙은 뒤의 소켓은 요청의 상한(`timeout`)으로 되돌린다 — `urlopen(timeout=)` 하나로는
    연결과 읽기가 같은 상한이라, 매달린 서버에 30초 본문 요청이 연결에서도 30초를 쓴다(최종 리뷰 I2)."""

    def connect(self):
        read = self.timeout
        self.timeout = _connect_cap(read)
        try:
            super().connect()
        finally:
            self.timeout = read
        if self.sock is not None:
            self.sock.settimeout(read if isinstance(read, (int, float)) else None)


def dial(address, timeout, source_address=None, fallback=None):
    """TCP 를 맺는다. 실패하면(이름 풀기 포함 `OSError`) `fallback(호스트, 포트)` 가 낸 `(호스트, 포트)` 로 한 번 더 맺고, 그것도
    실패하면 **처음 오류**를 던진다 — `fallback` 이 없거나 `None` 을 내면 처음 오류 그대로다. TCP 만 맺고 TLS 는 부르는 쪽 몫이라
    TLS 단계 실패는 여기서 물러서지 않는다(이슈 #20219 판 2 — 바깥 DNS 가 끊긴 날 사내 IP 로 잇는 한 자리)."""
    extra = () if source_address is None else (source_address,)
    try:
        return socket.create_connection(address, timeout, *extra)
    except OSError as first:
        target = fallback(*address) if fallback is not None else None
        if target is None:
            raise
        try:
            return socket.create_connection(target, timeout, *extra)
        except OSError:
            raise first from None


def _lan_target(host, port):
    """팀 서버 도메인으로 TCP 가 안 닿을 때 맺을 사내 `(호스트, 포트)` — `relay_client._lan_dial_target` 을 그대로 쓴다. 이
    모듈을 싣는 `relay_client` 와 서로 싣지 않게 늦게 싣는다(물러설 때만)."""
    import relay_client
    return relay_client._lan_dial_target(host, port)


class _HTTPConnection(_CapConnect, http.client.HTTPConnection):
    pass


class _HTTPSConnection(_CapConnect, http.client.HTTPSConnection):
    """https 는 도메인으로 TCP 가 안 닿으면 사내 IP 로 맺는다 — TLS 이름 확인(SNI·인증서)은 그대로 도메인(`self.host`)이다.
    프록시 터널이면 맺는 곳이 프록시라 물러서지 않는다(이슈 #20219 판 2, `/lan-login` 의 코드 받기)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._create_connection = self._dial

    def _dial(self, address, timeout, source_address=None):
        return dial(address, timeout, source_address, None if self._tunnel_host else _lan_target)


_CAPPED = {http.client.HTTPConnection: _HTTPConnection, http.client.HTTPSConnection: _HTTPSConnection}


class _CapDoOpen:
    def do_open(self, http_class, req, **kw):
        return super().do_open(_CAPPED.get(http_class, http_class), req, **kw)


class _HTTPHandler(_CapDoOpen, urllib.request.HTTPHandler):
    pass


class _HTTPSHandler(_CapDoOpen, urllib.request.HTTPSHandler):
    pass


def opener(*handlers):
    """팀 서버로 가는 이음의 여는 것 — 도메인이 안 닿으면 사내 주소로 물러서는 처리기에 `handlers` 를 더한다(`apppush` 도 쓴다)."""
    return urllib.request.build_opener(_HTTPHandler, _HTTPSHandler, *handlers)


def _open(req, timeout):
    return opener().open(req, timeout=timeout)


COPY_OF = "copy-of"


class NotConfigured(Exception):
    """사이트 설정에 `[team] url` 이 없다."""


def url():
    """서버 사이트의 뿌리(끝 `/` 없음) — 없으면 빈 값."""
    v = sitecfg.get("team.url")
    return str(v).strip().rstrip("/") if isinstance(v, str) else ""


def is_live_db(db):
    """`db` 가 운영 자리(`LIVE_DB`)의 트래커 DB 인가."""
    return os.path.realpath(db) == os.path.realpath(LIVE_DB)


def is_copy(db, base=None):
    """`db` 로 도는 콘솔이 바깥 서버에 이으면 안 되는 사본인가 — DB 가 운영 자리(`LIVE_DB`)가 아니고 서버가 루프백이 아니다. `base` 는
    서버 주소이고 안 주면 팀 서버다.

    운영 DB 를 떠 간 사본에는 합류·사외 길 설정이 그대로 있고 토큰 파일도 같아, 이으면 산 콘솔 행세를 한다. 동기화(`teamsync`,
    이슈 #20029)와 사외 길(`relay_client`, 이슈 #2406), 웹 푸시(`plugins/webpush`, 이슈 #20140)가 이 잣대 하나를 쓴다.
    상태 뿌리를 통째로 돌린 자리는 DB 가 그 안에 있어 운영으로 보이므로, 사본에서 세운 자리(`console-copy --restore`)에는 표지 `copy-of` 를 두고 그것을 본다. 시험 서버(루프백)와 주소 없음은 사본이어도 거짓."""
    base = url() if base is None else base
    if not base or is_live_db(db) and not os.path.lexists(wdhome.path(COPY_OF)):
        return False
    try:
        return not sitecfg.is_loopback(urllib.parse.urlsplit(base).hostname)
    except ValueError:
        return True


def token_file():
    v = sitecfg.get("team.token_file")
    return os.path.expanduser(str(v).strip() if isinstance(v, str) and v.strip() else DEFAULT_TOKEN_FILE)


def read_token(path=None):
    """토큰 파일 첫 줄 → 글. 파일이 없으면 FileNotFoundError(부르는 쪽이 안내한다), 비었으면 빈 값."""
    with open(path or token_file(), encoding="utf-8") as f:
        return (f.readline() or "").strip()


def loose_mode(path=None):
    """토큰 파일을 주인 밖(그룹·남)이 읽을 수 있나 — 600 이 아니면 그 권한 글(예 `644`), 괜찮으면 빈 값."""
    try:
        mode = stat.S_IMODE(os.stat(path or token_file()).st_mode)
    except OSError:
        return ""
    return f"{mode:o}" if mode & 0o077 else ""


def version_header():
    return teamver.mine_text()


def portal_url(path="/token"):
    return url() + path


def call(method, path, *, json=None, data=None, ctype=None, query=None, headers=None, timeout=TIMEOUT):
    """서버 끝점 하나를 부른다 → `(코드, 사전 또는 바이트, 머리)`. `path` 는 `/api/v1` 아래 경로(`/me`).
    `json` 은 JSON 으로, `data` 는 날 바이트로 싣는다(`ctype` 은 그 `Content-Type`). 토큰 파일이 없으면 토큰 없이 보낸다
    — 서버가 401 `no_token` 으로 답한다. `[team] url` 이 비었으면 NotConfigured. 답은 `teamver.observe` 가 보고
    판 상태를 고친다(예외를 내지 않는다)."""
    code, body, hdrs = _send(method, path, json=json, data=data, ctype=ctype, query=query, headers=headers,
                             timeout=timeout)
    teamver.observe(code, hdrs, body)
    return code, body, hdrs


def _send(method, path, *, json=None, data=None, ctype=None, query=None, headers=None, timeout=TIMEOUT):
    """`call` 의 몸통 — 요청 하나를 보내고 답을 그대로 낸다(판 상태는 보지 않는다)."""
    base = url()
    if not base:
        raise NotConfigured("사이트 설정에 [team] url 이 없다")
    full = base + API + path
    if query:
        full += "?" + urllib.parse.urlencode(query)
    h = {"Accept": "application/json", **teamver.headers()}
    try:
        tok = read_token()
    except OSError:
        tok = ""
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    body = None
    if json is not None:
        body = _json.dumps(json, ensure_ascii=False).encode("utf-8")
        h["Content-Type"] = "application/json; charset=utf-8"
    elif data is not None:
        body = data
        if ctype:
            h["Content-Type"] = ctype
    h.update(headers or {})
    req = urllib.request.Request(full, data=body, method=method, headers=h)
    try:
        with _open(req, timeout) as r:
            code, raw, hdrs = r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        code, raw, hdrs = e.code, e.read(), e.headers
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
        reason = getattr(e, "reason", None) or e
        return 0, {"error": "net", "message": str(reason)}, {}
    out_h = {k.lower(): v for k, v in (hdrs.items() if hdrs is not None else [])}
    if (out_h.get("content-type") or "").startswith("application/json"):
        try:
            return code, _json.loads(raw.decode("utf-8")), out_h
        except (UnicodeDecodeError, ValueError):
            pass
    return code, raw, out_h


# ── watchdog team check ───────────────────────────────────────────────
# 실패마다 한 줄 — 무엇이 틀렸고 **무엇을 고칠지**. 안내의 자리 글자(사이트 파일·토큰 파일·포털 주소)는 이 PC 의 실제 값이다.

def check():
    """`GET /api/v1/me` 로 연결을 잰다 → `(종료 코드, 줄 목록)`. 닿으면 「서버 <주소>, 나 <아이디>, 세대 <epoch>,
    순번 <head>」 뒤에 판 줄 「판: 이 콘솔 r<Cn>(호환 <Ck>), 서버 r<Sn>(호환 <Sk>), 허용 호환 <m> 이상 — <판정>」(판 D 3.4)이
    붙는다 — 판정이 「갱신 필요」(`me.version.ok` 가 거짓)면 1, 「맞음」·「서버가 옛 판」이면 0. 닿지 못했거나 거절되면 1 과
    고칠 것 한 줄(토큰 파일 권한 경고가 앞에 붙을 수 있다)."""
    site = sitecfg.site_path()
    base = url()
    if not base:
        return 1, [f"팀 서버 주소가 없다 — 사이트 설정 {site} 에 [team] 절과 url = \"https://<서버 도메인>/watchdog\" 을 적어라"
                   "(주소는 팀 서버를 띄운 사람에게 묻는다)"]
    path = token_file()
    portal = portal_url()
    try:
        tok = read_token(path)
    except FileNotFoundError:
        return 1, [f"연결 토큰 파일이 없다: {path} — 포털 {portal} 에서 이 PC 이름으로 토큰을 발급받아 그 파일 첫 줄에 두고 "
                   f"chmod 600 {path}"]
    except OSError as e:
        return 1, [f"연결 토큰 파일을 못 읽는다: {path} ({e.strerror or e}) — 파일 주인과 권한(600)을 고쳐라"]
    if tok.startswith("wda_"):
        return 1, [f"연결 토큰 파일 {path} 에 요청 토큰(wda_)이 들어 있다 — 요청 토큰은 팀원 요청 전용이다. 포털 {portal} 에서 "
                   "연결 토큰(wdc_)을 받아 첫 줄에 붙여 넣어라"]
    if not tok.startswith(TOKEN_PREFIX) or tok == TOKEN_PREFIX:
        return 1, [f"연결 토큰 파일 {path} 의 첫 줄이 {TOKEN_PREFIX} 로 시작하는 토큰이 아니다 — 포털 {portal} 에서 새로 "
                   "받아 첫 줄에 그대로 붙여 넣어라"]
    lines = []
    loose = loose_mode(path)
    if loose:
        lines.append(f"경고: 연결 토큰 파일 권한이 {loose} 다 — chmod 600 {path}")
    code, body, _h = call("GET", "/me")
    err = body.get("error", "") if isinstance(body, dict) else ""
    if code == 0:
        why = body.get("message", "") if isinstance(body, dict) else ""
        return 1, lines + [f"서버에 닿지 못했다: {base} ({why}) — [team] url 이 맞는지({site}), 서버가 떠 있는지, "
                           "이 PC 에서 그 주소로 갈 수 있는지(사내망·VPN) 보라"]
    if code == 401:
        return 1, lines + [f"서버가 이 토큰을 받지 않는다({err or 401} — 폐기됐거나, 주인이 꺼졌거나, 다른 서버의 토큰) — "
                           f"포털 {portal} 에서 새로 받아 {path} 첫 줄을 바꿔라"]
    if code == 426 and isinstance(body, dict):
        return 1, lines + [f"이 콘솔의 버전({body.get('console_version') or version_header()})이 서버가 받는 폭 밖이다"
                           f"(서버 {body.get('server_version')}, 받는 최저 호환 {body.get('min_version')}) — 콘솔을 새 버전으로 올려라"]
    if code == 404:
        return 1, lines + [f"그 주소에 팀 서버 API 가 없다({base}{API}/me 가 404) — [team] url 이 서버 사이트의 뿌리"
                           f"(예 https://<서버 도메인>/watchdog)인지 보라({site})"]
    if code != 200 or not isinstance(body, dict) or not {"login", "epoch", "head"} <= set(body):
        detail = f"{err} {body.get('message', '')}".strip() if isinstance(body, dict) else "JSON 이 아닌 응답"
        return 1, lines + [f"서버가 {code} 로 답했다({detail}) — [team] url 이 팀 서버를 가리키는지 보고, 그대로면 서버를 "
                           "띄운 사람에게 이 줄을 전하라"]
    lines.append(f"서버 {base}, 나 {body['login']}, 세대 {body['epoch']}, 순번 {body['head']}")
    rc, line = _version_line(body.get("version") if isinstance(body.get("version"), dict) else {})
    lines.append(line)
    return rc, lines


def _version_line(v):
    """`me.version` → `(종료 코드, 버전 줄)`. 「갱신 필요」만 1 이다."""
    s = teamver.parse(v.get("server") or "")
    ck, cn = teamver.mine()
    rc = 0
    if v.get("ok") is False:
        verdict, rc = "갱신 필요", 1
    elif s and ck > s[0]:
        verdict = "서버가 옛 버전"
    elif s and teamver.judge(s, (ck, cn)) == "behind" and ck >= s[0]:
        verdict = f"맞음(새 버전 r{s[1]} 이 있다)"
    else:
        verdict = "맞음"
    srv = f"서버 r{s[1]}(호환 {s[0]})" if s else "서버 버전 모름"
    return rc, f"버전: 이 콘솔 r{cn}(호환 {ck}), {srv}, 허용 호환 {v.get('min')} 이상 — {verdict}"
