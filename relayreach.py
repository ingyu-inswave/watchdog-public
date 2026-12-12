"""알림·링크 물러서기(이슈 #20219 판 3) — 팀 서버 도메인이 안 닿는 날 링크를 어느 주소로 낼지 고른다.

- **세 자리, 차례는 도메인 → 사내 → 직접**(`RUNGS`). 사외 길이 이어져(스위치 켜짐 + `relay_client.CLIENT` 상태 `up`) 있고
  도메인이 닿으면 `domain`, 도메인이 안 닿고 팀 서버 사내 주소(`team.lan_url`)가 닿으면 `lan`, 그 밖은 모두 `direct`
  (`pick`). 사외 길이 끊겼으면 재지 않고 `direct` 다 — 도메인·사내 주소 모두 사외 길의 `/c/` 를 거치기 때문이다.
- **재기**는 팀 서버 `GET <뿌리>/api/v1/health` 하나다. 200 이고 JSON 객체의 `server` 가 `SERVER_NAME` 일 때만 닿은 것으로 본다
  (502·로그인 HTML·다른 서버는 못 닿음). 도메인은 도메인 이름으로 잇고(`relay_client._lan_dial_target` 물러서기를 타지 않는다 —
  타면 도메인이 죽어도 산 것으로 보인다), 사내는 사내 IP 로 잇되 TLS 이름은 도메인으로 확인한다. 프록시는 타지 않는다(직접 소켓).
  도메인이 닿으면 사내는 재지 않는다.
- **메모리와 칸의 몫** 마지막 잰 값은 모듈 사전 `_LAST` 에 두고 `rung_now` 가 지금 사외 길 상태와 엮어 바로 낸다(화면은 요청마다
  이것을 본다 — 연결이 끊긴 순간 다음 재기를 기다리지 않고 `direct`). 칸 `relay.reach`(`KEY`)는 다른 프로세스(알림)가 읽는
  사본이다 — 바뀔 때만 쓰고(`record`) `since` 를 지금으로 찍는다. 스레드 `relay-reach` 가 `PERIOD_SEC`(30초)마다 재고 쓴다 —
  도메인이 살아나면 늦어도 30초 안에 `domain` 으로 돌아온다. 스위치가 켜졌는데 사외 길이 아직 `up` 이 아니면 `QUICK_SEC`(2초)
  간격으로 보고, 그 `direct` 는 `GRACE_SEC`(60초)를 이어간 뒤에야 칸에 쓴다(`_loop` — 기동 직후 알림이 직접 주소로 새지 않게).

`relay_client` 는 맨 위에서 `notify` 를 싣는다 — 여기서는 함수 안에서만 싣는다."""
import http.client
import json
import socket
import sqlite3
import ssl
import sys
import threading
import time
import urllib.parse

import notify
import relayproto
import teamapi
import tracker

KEY = notify.RELAY_REACH_KEY     # 칸 `{"rung", "since"}` — 정본 이름은 `notify`(알림이 이 모듈 없이 읽는다)
RUNGS = ("domain", "lan", "direct")
PERIOD_SEC = 30.0                # 재기 주기 — 도메인이 살아난 뒤 돌아오기까지의 상한
QUICK_SEC = 2.0                  # 스위치 켜짐 + 사외 길 안 이어짐 동안의 회차 간격(재기가 없어 싸다)
GRACE_SEC = 60.0                 # 「켜짐인데 안 이어짐」의 `direct` 를 칸에 쓰기까지 기다리는 시간(기동·잠깐 끊김)
PROBE_SEC = 2.0                  # 재기 한 번의 연결·읽기 상한
SERVER_NAME = "watchdog-server"  # 팀 서버 `server/app.py` 의 `SERVER_NAME`(서버 모듈은 싣지 않는다 — 시험이 글로 맞춘다)
HEALTH_PATH = "/api/v1/health"
BODY_MAX = 64 * 1024

_LAST = {"domain": None, "lan": None}   # 마지막 잰 값 — None 은 아직 안 잼
stop_event = threading.Event()          # 스레드를 멈춘다(시험)


# ── 판정 ──────────────────────────────────────────────────

def pick(relay_up, domain_ok, lan_ok):
    """세 값 → 자리 이름. 사외 길이 끊겼으면 무엇이 닿든 `direct`."""
    if not relay_up:
        return "direct"
    if domain_ok:
        return "domain"
    return "lan" if lan_ok else "direct"


def health_ok(status, body):
    """`/api/v1/health` 응답이 팀 서버의 것인가 — 200 이고 JSON 객체의 `server` 가 `SERVER_NAME`."""
    if status != 200:
        return False
    try:
        v = json.loads(body)
    except (ValueError, TypeError):
        return False
    return isinstance(v, dict) and v.get("server") == SERVER_NAME


def rung_now(on, state):
    """지금 낼 자리 — 사외 길 스위치·상태는 지금 값, 도메인·사내는 마지막 잰 값(안 쟀으면 도메인 참·사내 거짓)."""
    d, l = _LAST.get("domain"), _LAST.get("lan")
    return pick(bool(on) and state == "up", True if d is None else d, False if l is None else l)


def lan_base(lan, owner):
    """사내 주소로 여는 내 콘솔 뿌리 `<사내 주소>/c/<아이디 소문자>` — 하나라도 없으면 `""`."""
    base = relayproto.clean_base(lan)
    who = str(owner or "").strip().lower()
    if not base or not who:
        return ""
    return f"{base}/c/{who}"


# ── 재기 ──────────────────────────────────────────────────

def _split(url):
    """https 뿌리 → `(호스트, 포트, 끝 / 없는 경로)`, 꼴이 틀리면 `None`."""
    base = relayproto.clean_base(url)
    if not base:
        return None
    u = urllib.parse.urlsplit(base)
    if u.scheme != "https" or not u.hostname:
        return None
    return u.hostname, u.port or 443, u.path.rstrip("/")


def _get(dial_host, port, tls_host, path, timeout):
    """`dial_host:port` 로 TCP 를 맺고 `tls_host` 이름으로 TLS 를 확인해 `GET path` 하나 → `(상태, 본문 앞 64 KiB)`."""
    raw = socket.create_connection((dial_host, port), timeout)
    try:
        sock = ssl.create_default_context().wrap_socket(raw, server_hostname=tls_host)
    except BaseException:
        raw.close()
        raise
    with sock:
        sock.sendall(f"GET {path} HTTP/1.1\r\nHost: {tls_host}\r\nAccept: application/json\r\n"
                     "Connection: close\r\n\r\n".encode("ascii"))
        resp = http.client.HTTPResponse(sock)
        try:
            resp.begin()
            return resp.status, resp.read(BODY_MAX)
        finally:
            resp.close()


def _probe(dial_host, port, tls_host, path, get):
    try:
        status, body = (get or _get)(dial_host, port, tls_host, path + HEALTH_PATH, PROBE_SEC)
    except Exception:  # noqa: BLE001 — 못 닿음·TLS·시한·응답 꼴 모두 「안 닿음」
        return False
    return health_ok(status, body)


def probe_domain(team_url, *, get=None):
    """도메인이 닿나 — 도메인 이름으로 잇는다(사내 물러서기를 타지 않는다)."""
    t = _split(team_url)
    if t is None:
        return False
    host, port, path = t
    return _probe(host, port, host, path, get)


def probe_lan(team_url, lan, *, get=None):
    """사내 주소가 닿나 — 사내 호스트·포트로 잇고 TLS 이름은 도메인으로 확인한다."""
    t, l = _split(team_url), _split(lan)
    if t is None or l is None:
        return False
    lan_host, lan_port, lan_path = l
    return _probe(lan_host, lan_port, t[0], lan_path, get)


def _link():
    """지금 사외 길 `(스위치 켜짐, 상태)` — 클라이언트가 없으면 상태 `off`."""
    import relay_client
    on, _owner = relay_client._read_switch()
    cl = relay_client.CLIENT
    return on, (cl.status().get("state") if cl is not None else "off")


def measure(link=None):
    """사외 길(`link` — 안 주면 `_link()` 로 읽는다)이 이어졌을 때만 재서 `_LAST` 를 고친 뒤 지금 자리를 낸다. 끊긴 동안은 옛 값을
    둔다."""
    import relay_client
    on, state = link if link is not None else _link()
    if on and state == "up":
        team = teamapi.url()
        d = probe_domain(team)
        _LAST["domain"] = d
        _LAST["lan"] = (not d) and probe_lan(team, relay_client.lan_url())
    return rung_now(on, state)


# ── 칸 ────────────────────────────────────────────────────

def _read(conn):
    try:
        v = json.loads(tracker.setting_get(conn, KEY) or "{}")
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def read(conn=None):
    """칸 `relay.reach` 의 사전 `{"rung", "since"}` — 없거나 꼴이 틀리거나 못 읽으면 `{}`."""
    if conn is not None:
        return _read(conn)
    try:
        c = tracker.connect()
        try:
            return _read(c)
        finally:
            c.close()
    except (sqlite3.Error, OSError):
        return {}


def record(rung, *, force=False, now=None):
    """자리를 칸에 쓴다 — 지금 칸과 같으면(그리고 `force` 가 아니면) 쓰지 않는다. 썼으면 참. 예외를 내지 않는다."""
    if rung not in RUNGS:
        return False
    try:
        c = tracker.connect()
        try:
            c.execute("PRAGMA busy_timeout=2000")
            if not force and _read(c).get("rung") == rung:
                return False
            tracker.setting_set(c, KEY, json.dumps({"rung": rung, "since": now or tracker._now()}))
            return True
        finally:
            c.close()
    except Exception as e:  # noqa: BLE001 — 칸을 못 써도 스레드는 산다
        print(f"[relayreach] 칸을 못 썼다: {e}", file=sys.stderr)
        return False


# ── 스레드 ────────────────────────────────────────────────

def _loop(*, clock=time.monotonic, wait=None):
    """재기 회차를 돈다. 칸 쓰기 규칙(이슈 #20219 판 3 최종 리뷰):

    - 스위치가 켜졌는데 사외 길이 아직 `up` 이 아니면(콘솔이 막 떠 잇는 중, 잠깐 끊김) 그 `direct` 는 그 상태가 `GRACE_SEC` 를
      이어간 뒤에야 쓴다 — 기동 직후 첫 회차가 `direct` 를 써 30초 동안 알림이 직접 주소로 나가던 것을 막는다. 그동안은 `QUICK_SEC`
      간격으로 다시 본다(이어지지 않았으면 재기가 없어 싸다). 사외 길이 `up` 이 되면 잰 값을 쓰고 기다림을 처음부터 다시 잰다.
    - 스위치가 꺼져 생긴 `direct`, 잰 `domain`·`lan` 은 바로 쓴다(바뀔 때만).
    - 첫 쓰기는 같은 값이어도 쓴다(`since` 를 이 기동으로) — 써질 때까지. 위의 미룸도 첫 쓰기에 똑같이 걸린다."""
    wait = wait or stop_event.wait
    first = True
    held_since = None   # 「켜짐인데 안 이어짐」을 처음 본 때(`clock`) — 이어지면 None
    while not stop_event.is_set():
        quick = False
        try:
            on, state = _link()
            quick = bool(on) and state != "up"
            rung = measure((on, state))
            if quick:
                if held_since is None:
                    held_since = clock()
                hold = clock() - held_since < GRACE_SEC
            else:
                held_since, hold = None, False
            if not hold:
                if first:
                    first = not record(rung, force=True)
                else:
                    record(rung)
        except Exception as e:  # noqa: BLE001 — 회차 하나가 넘어져도 다음 회차는 돈다
            print(f"[relayreach] 회차를 못 마쳤다: {e}", file=sys.stderr)
        wait(QUICK_SEC if quick else PERIOD_SEC)


def start_thread():
    """데몬 스레드 `relay-reach` 를 띄운다."""
    t = threading.Thread(target=_loop, name="relay-reach", daemon=True)
    t.start()
    return t
