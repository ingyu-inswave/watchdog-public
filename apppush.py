"""발송처 `app`(이슈 #20594) — 핵심 note 한 건을 폰마다 잠가 보낸다. 길은 셋이다. ① `wp:` 주소를 알린 폰(옮긴 폰, 이슈 #20775)에는 관제소 자기 키로 바로 — 팀 서버는
`applink.fallback_on` 일 때만 부른다. ② 이 관제소에 Firebase 키가 있으면 폰 주소로 직접. ③ 그 키가 없거나 ② 가 지면 팀 서버 `/api/app/send` 로(폰의 허가증).
팀 서버와 구글은 글을 못 읽는다. 어느 폰이 어느 길로 가나는 `_routes`, 물러서기는 `_one` 이 정한다. ①과 ②를 함께 「직접 길」이라 부른다.

흐름은 `send_note` → `compose`(note 를 푼 글로) → `plan`(폰마다 갈 길을 고른다) → `send`(폰마다 스레드 하나: `seal` 로 잠그고 길마다 한 번) → `applink.push_results`(폰마다
결과)와 `app_tag`(폰에 서 있는 장)를 한 트랜잭션에 적기다. 울림·표지·갈아 끼우기 규칙은 웹 푸시(`plugins/webpush/wpsend.py` 의 `send_note`)와 같고, 함께 쓰는 판정은
`pushrules` 가 든다. 맨 위 카드(`wd.status`)는 만들지 않는다 — 앱은 글 없는 메시지로 바로 거둘 수 있어 그 자리가 필요 없다. 이것은 거두기에 쓰는 카드 이야기다.
한눈 알림(이슈 #20886, `glance`)은 이와 따로이고 켠 폰이 받은 값으로 스스로 그린다.

시한은 `SEND_SEC` 하나다. 폰마다 스레드가 따로 돌고 부르는 쪽은 그 시한까지만 기다린다 — 소켓 시한은 읽기 한 번에만 걸려, 이름 풀기가
멈추거나 답을 조금씩 흘리는 서버를 못 끊는다. 직접 길은 허가증 길이 남았으면 시한의 `OWN_SHARE` 까지만 쓴다. 못 끝낸 폰은 `net` 이고 그 스레드(데몬)는 DB 에 쓰지 않는다. 받을 서버에 닿지도 못한 폰은 안쪽 낱말 `unreached` 라 선 장을 안 적는다(기록에는 `net`).

거두기는 `clear`(표시만, 네트워크 없음)와 쓸기 끝의 `flush`(거둘 표지를 모아 `op: clear` 한 건)로 나뉜다. `app_tag.closing` 은 0 서 있다,
1 거둘 차례, 2 거뒀지만 결정 장의 울린 때(`rang_at`)가 아직 15분 간격에 든다. 2 가 없으면 답하자마자 온 다음 결정이 또 울린다.
다시 쓰는 표지(`wd.*`)는 거둘 장의 때를 함께 보낸다(`_close_item`) — 거두기가 늦게 닿거나 새 장을 적기 전에 나가도 새 장은 남는다.

`note` 와 `clear` 에는 열린 결정의 수와 센 때(`dec`·`dec_at`, `dec_count`)를 싣는다(이슈 #20766). 마지막에 폰이 받은 수(`app.dec_sent`)와
달라졌으면 거둘 것이 없어도 `flush` 가 `close` 가 빈 `clear` 를 보낸다.

비밀(잠그는 열쇠·허가증·폰 주소)과 서버가 준 글은 stderr·DB 어디에도 남기지 않는다. 남는 것은 폰 번호와 오류 낱말뿐이다.
`notify` 는 이 모듈을 함수 안에서 싣는다(이 모듈이 `applink` 를 거쳐 `notify` 를 싣는다)."""
import base64
import dataclasses
import datetime
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import applink
import config
import fcm
import notify
import pushrules
import sitecfg
import teamapi
import tracker
import wppush

SEND_PATH = "/api/app/send"
FIREBASE_ENV, WP_ENV = "WATCHDOG_FIREBASE_KEY", "WATCHDOG_APP_PUSH_KEY"      # 시험 콘솔이 그 길을 일부러 켜는 환경변수(`_own_gate`)
SEND_SEC = 5                 # 폰 하나의 시한 — 폰은 함께 보내므로 한 건 전체의 시한이기도 하다
OWN_SHARE = 0.6              # 직접 보내기가 쓰는 시한의 몫(허가증 길이 남은 폰만) — Firebase 가 막힌 망에서 시한을 다 써 허가증 길까지 죽지 않게
OPENSSL_SEC = 5
PLAIN_MAX = 2800             # 푼 글 바이트 상한 — 잠그면 base64 로 3,820자라 Firebase 상한 4,096바이트 안이다
BODY_KEEP = 600              # 본문에 남겨 둘 바이트 — 모자라면 단추, 거둘 표지 차례로 뺀다
TITLE_MAX = 200
URL_MAX = 1024               # 바이트
ACT_TITLE_MAX = 64
MAX_ACTS = 2
CLEAR_MAX = 100              # 거두기 한 건에 싣는 표지 수
REUSED = "wd."               # 다시 쓰는 표지의 머리(`wd.dec.*`·`wd.talk.*`·`wd.chat.*`·`wd.acct`) — `n…`·`i…`·`t…` 는 한 장에 한 번만 쓴다
DEFAULT_TITLE = "관제소"
TODO_HEAD = "할 일 · "
WATCH_TAG = "wd.watch"        # 이 일 지켜보기(이슈 #20791)의 한 장
WATCH_AGAIN = frozenset(("net", "unreached", "limit", "push"))     # 다시 하면 닿을 수 있는 까닭 — 지켜보기를 못 거둔 폰에 되풀이한다
WATCH_AGAIN_H = 1             # 그 되풀이의 끝(시간) — 앱은 60분 동안 글이 없으면 스스로 「소식이 끊겼다」로 바꾼다
WATCH_LEFT_KEY = "app.watch_left"     # 거두기를 못 받은 폰 — `<그 장의 때> <폰 번호,…>`. 다시 보낼 때 이미 거둔 폰을 뺀다. 쓸기는 콘솔과 `tick.py` 가 다 해서 DB 에 둔다
# 지켜보기의 글과 거두기는 모두 한 표지로 보내 꺼진 폰에는 마지막 것 하나만 밀려 있다(이슈 #20791). 30분마다 가는 글이 쌓여 Firebase 가 폰 하나에
# 맡아 두는 100건을 넘기면 밀린 글이 결정 알림까지 모두 버려진다. 표지에 관제소 이름표를 넣는다 — 폰 하나를 여러 관제소가 쓰고, 남의 글을 지우면 안 된다. Firebase 는 한 폰에
# 표지를 넷까지만 맡으니 관제소마다 하나를 넘기지 않는다
WATCH_FOLD = "wd-watch-"
WATCH_KEEP_SEC = 3600         # 도는 글을 맡아 두는 초 — 살아 있다는 글(30분)보다 길고, 앱이 끊겼다고 보는 60분을 넘기지 않는다
LAST_KEEP_SEC = 86400         # 끝난 글과 거두기 — 뒤따르는 글이 없어 길게 맡긴다
GLANCE_KEEP_SEC = 2100        # 한눈 알림(이슈 #20886)의 글을 맡아 두는 초 — 안 바뀌어도 30분마다 가니 밀리는 것은 많아야 몇 건이다. 표지 넷을 아끼려 표지는 안 쓴다
TAG_RE = re.compile(r"[A-Za-z0-9._:-]{1,64}")
MODES = ("quiet", "sound", "banner")
ACCT_ALWAYS_RING = "acct_switch_fail"
ACCT_SOUND_KIND = "acct_limit"      # 소리 표지(`notify.ACCT_SOUND_TAG`)가 실렸을 때만 울린다
DEC_SENT_KEY = "app.dec_sent"     # 마지막에 폰이 받은 열린 결정의 수 — 달라졌으면 쓸기 끝에 수만 싣는다(이슈 #20766)
DEC_TRY_KEY = "app.dec_try"        # 아무 폰도 못 받은 수와 그 때 — `<수> <때>`
DEC_RETRY_MIN = 60                 # 거둘 것 없이 수만 보내는 것은 같은 수를 이보다 자주 다시 안 보낸다
MAGIC = b"Salted__"
_MAC_LEN = 32


# ── 잠그기 ───────────────────────────────────────────────────────────────────────────────────

def _keys(key):
    """잠그는 열쇠 → (openssl 암호 글, 표식 열쇠). 열쇠는 글자 그대로 ASCII 바이트로 읽는다."""
    k = key.encode("ascii")
    return (hmac.new(k, b"wd-app-enc", hashlib.sha256).hexdigest().encode("ascii"),
            hmac.new(k, b"wd-app-mac", hashlib.sha256).digest())


def _openssl(way, password, data):
    """`openssl enc` 한 번. 암호는 파이프로만 넘긴다(명령 인자·환경변수·파일에 안 싣는다). 지면 None."""
    r, w = os.pipe()
    try:
        try:
            os.write(w, password)
        finally:
            os.close(w)
        p = subprocess.run(["openssl", "enc", way, "-aes-256-cbc", "-pbkdf2", "-iter", "1000", "-md", "sha256", "-pass", f"fd:{r}"],
                           input=data, capture_output=True, pass_fds=(r,), timeout=OPENSSL_SEC)
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        os.close(r)
    return p.stdout if p.returncode == 0 else None


def seal(key, plain):
    """푼 글(바이트) → 계약의 잠근 글(base64). `openssl` 을 못 돌리면 RuntimeError."""
    password, mk = _keys(key)
    body = _openssl("-e", password, plain)
    if not body or not body.startswith(MAGIC):
        raise RuntimeError("알림 글을 잠그지 못했다")
    return base64.b64encode(body + hmac.new(mk, body, hashlib.sha256).digest()).decode("ascii")


def unseal(key, sealed):
    """잠근 글 → 푼 글(바이트). 시험과 견본용. 꼴이나 표식이 틀리면 ValueError."""
    password, mk = _keys(key)
    raw = base64.b64decode(sealed, validate=True)            # binascii.Error 도 ValueError
    body, mac = raw[:-_MAC_LEN], raw[-_MAC_LEN:]
    if not body.startswith(MAGIC) or not hmac.compare_digest(hmac.new(mk, body, hashlib.sha256).digest(), mac):
        raise ValueError("잠근 글의 표식이 맞지 않는다")
    plain = _openssl("-d", password, body)
    if plain is None:
        raise ValueError("잠근 글을 풀지 못했다")
    return plain


# ── 푼 글 짓기 ───────────────────────────────────────────────────────────────────────────────

_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_BODY_CTRL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")                       # 본문의 줄바꿈은 남긴다
_URL_BAD = re.compile(r'[ "<>\\^`{|}]|%(?![0-9A-Fa-f]{2})')                # 주소에 못 쓰는 글자 — JSON 에서 늘어나는 `"`·`\` 도 여기서 없어진다


def _text(v):
    """사람 글 — UTF-8 로 못 쓰는 외로운 서로게이트를 뺀다."""
    return str(v or "").encode("utf-8", "ignore").decode("utf-8")


def _under(url, base):
    """`base` 아래면 그 뒤 경로(`/` 로 시작), 아니면 None. 바로 다음 글자가 `/`·`?`·`#` 이거나 끝일 때만 아래다."""
    if not base or not url.startswith(base) or url[len(base):len(base) + 1] not in ("", "/", "?", "#"):
        return None
    return "/" + url[len(base):].lstrip("/\\")               # `//남의.주소` 꼴이 되지 않게 앞 빗금은 하나만


def _outside_bases():
    """도메인·사내 주소로 연 관제소의 뿌리(`…/c/<아이디>`). 알림이 어느 쪽으로 바뀌어 왔든(`notify._outside_pair`) 알아본다. 못 읽으면
    빈 묶음 — 주소가 원래 꼴로 남을 뿐 알림은 간다."""
    try:
        rows = notify._ro_settings(notify.RELAY_OWNER_KEY, notify.RELAY_LAN_KEY)
        owner = rows.get(notify.RELAY_OWNER_KEY, "")
        if not owner:
            return ()
        import relay_client
        import relayreach
        return relay_client.outside_base(owner=owner), relayreach.lan_base(rows.get(notify.RELAY_LAN_KEY, ""), owner)
    except Exception as e:  # noqa: BLE001 — 주소 바꾸기가 알림을 막지 않는다
        print(f"[app] 도메인 주소를 못 읽었다: {type(e).__name__}", file=sys.stderr)
        return ()


def app_path(url):
    """관제소 주소(직접, 옮기기 전, 도메인, 사내)면 앱 경로, 아니면 그대로."""
    if not isinstance(url, str) or not url:
        return ""
    for base in config.console_bases():
        path = _under(url, base)
        if path is not None:
            return path
    if "/c/" in url:                                         # 설정을 읽고 무거운 모듈을 싣기 전에 거른다
        for base in _outside_bases():
            path = _under(url, base)
            if path is not None:
                return path
    return url


def _link(url):
    """note 의 주소 → 푼 글에 실을 주소. 앱 경로나 http(s) 절대 주소가 아니면(사용자 정보가 든 주소, 너무 긴 주소 포함) 빈 글."""
    url = app_path(_text(url))
    if not url or _CTRL.search(url):
        return ""
    url = _URL_BAD.sub(lambda m: "%%%02X" % ord(m.group()), url)
    if len(url.encode("utf-8")) > URL_MAX:
        return ""
    if url.startswith("/"):
        return "" if url.startswith("//") else url
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return ""
    return url if u.scheme in ("http", "https") and u.netloc and "@" not in u.netloc else ""


def _acts(note, url):
    """`view` 단추 둘까지. note 주소와 같은 것(몸통을 눌러도 같다)과 `http` 단추(토큰 머리를 싣는다)는 뺀다."""
    out = []
    for a in note.get("actions") or ():
        if not isinstance(a, dict) or a.get("action") != "view":
            continue
        u = _link(a.get("url"))
        if u and u != url:
            out.append({"t": _CTRL.sub(" ", _text(a.get("label"))).strip()[:ACT_TITLE_MAX] or "열기", "u": u})
    return out[:MAX_ACTS]


def _dec_ring_due():
    """결정 장이 울려도 되나 — 어느 결정 장이든 마지막으로 울린 때에서 `RING_GAP_MIN` 분이 지났다. 못 읽으면 울린다."""
    try:
        conn = tracker.connect()
        try:
            last = conn.execute("SELECT MAX(rang_at) FROM app_tag WHERE tag LIKE 'wd.dec.%'").fetchone()[0]
        finally:
            conn.close()
        return not last or last <= _ago(minutes=pushrules.RING_GAP_MIN)
    except Exception as e:  # noqa: BLE001 — 울림 판정이 알림을 막지 않는다
        print(f"[app] 결정 장이 울린 때를 못 읽었다: {type(e).__name__}", file=sys.stderr)
        return True


def _rings(note):
    slot, mode = note.get("slot") or "", note.get("mode")
    if slot == notify.ACCT_TAG:                              # 한도 카드는 받는 방식과 상관없이 종류와 소리 표지만 본다
        kind = note.get("kind")
        return kind == ACCT_ALWAYS_RING or (kind == ACCT_SOUND_KIND and notify.ACCT_SOUND_TAG in (note.get("tags") or ()))
    if slot.startswith(notify.DEC_TAG_PREFIX):
        return mode != "quiet" and _dec_ring_due()
    if mode in MODES:
        return mode != "quiet"
    cls = note.get("cls")
    return not cls or cls in ("todo", "reply", "loud")       # 갈래도 방식도 없는 것은 설정의 시험 알림 — 웹 푸시처럼 울린다


def _ask(url, body):
    """결정 알림에서 바로 답하는 칸(`phoneanswer.ask`) 또는 None. 못 지으면 종류만 남기고 칸 없이 보낸다."""
    try:
        import phoneanswer                                   # 결정 모듈을 싣는다 — 결정 알림에서만
        conn = tracker.connect()
        try:
            return phoneanswer.ask(conn, url, body)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 답하는 단추가 알림을 막지 않는다
        print(f"[app] 답하는 단추를 못 지었다: {type(e).__name__}", file=sys.stderr)
        return None


def compose(note):
    """발송 note → 푼 글(dict), JSON 으로 `PLAIN_MAX` 바이트 안. 넘치면 본문을 줄이고 `…` 를 붙인다. 바로 답할 수 있는 결정이면 칸 `ask` 가
    더 있다 — 옛 앱은 모르는 칸을 버리고 나머지로 그린다. 지켜보기(`watch`)의 칸 `live` 도 그렇다."""
    live = note.get("live")
    cls = note.get("cls")
    title = _text(note.get("title"))
    if not note.get("shaped"):                               # 손질된 제목은 갈래 머리가 이미 있다(`notifshape`)
        title = pushrules.strip_glyphs(title, note.get("kind", ""))
        if cls == "todo" and title:
            title = TODO_HEAD + title
    url = note.get("url")
    if cls == "reply" and note.get("url_auto") and url:
        url += "/talk"                                       # 핵심이 채운 `…/issues/<이슈>` 면 그 이슈의 대화 화면
    url = _link(url)
    tag = note.get("slot") or note.get("seq")
    if not isinstance(tag, str) or not TAG_RE.fullmatch(tag):
        tag = f"t{time.time_ns() // 1_000_000}"              # 원장 적재가 실패한 알림 — 빈 표지면 폰에서 서로 덮는다
    doc = {"v": 1, "op": "note", "tag": tag,
           "title": _CTRL.sub(" ", title).strip()[:TITLE_MAX] or DEFAULT_TITLE,
           "body": _BODY_CTRL.sub(" ", _text(note.get("body")).replace("\r\n", "\n")).strip(),
           "url": url, "ring": _rings(note), "at": datetime.datetime.now().astimezone().isoformat(timespec="milliseconds"),
           "acts": _acts(note, "" if live else url),         # 지켜보기의 「답하기」는 몸통과 같은 대화를 열어도 남는다
           "close": pushrules.same_target(note.get("seq")) if cls == "todo" else []}
    if tag.startswith(notify.DEC_TAG_PREFIX) and (ask := _ask(url, doc["body"])):
        doc["ask"] = ask
    if live:
        doc["live"] = live
    return _fit(doc)


def _plain(doc):
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _fit(doc):
    """푼 글을 `PLAIN_MAX` 바이트 안으로. 답하는 칸 `ask` 를 가장 먼저 뺀다(없으면 앱이 지금 꼴로 그린다). 본문 자리가 `BODY_KEEP` 도 안 남으면
    단추, 거둘 표지 차례로 뒤에서부터 뺀다. 지켜보기의 칸 `live` 는 빼지 않는다 — 제목과 주소는 상한(200자, 1,024바이트)이 있어 그 둘만으로는 넘치지 않는다."""
    body = doc["body"]
    if len(_plain(doc)) <= PLAIN_MAX or (doc.pop("ask", None) and len(_plain(doc)) <= PLAIN_MAX):
        return doc
    doc["body"] = ""
    while len(_plain(doc)) > PLAIN_MAX - BODY_KEEP and (doc["acts"] or doc["close"]):
        (doc["acts"] or doc["close"]).pop()
    lo, hi = 0, len(body)
    while lo < hi:                                           # 들어가는 가장 긴 앞부분 — JSON 이 늘리는 글자가 있어 재어 본다
        mid = (lo + hi + 1) // 2
        doc["body"] = body[:mid] + "…"
        lo, hi = (mid, hi) if len(_plain(doc)) <= PLAIN_MAX else (lo, mid - 1)
    doc["body"] = body if lo == len(body) else body[:lo].rstrip() + "…"
    return doc


# ── 폰마다 보내기 ────────────────────────────────────────────────────────────────────────────

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """허가증을 다른 주소로 넘기지 않는다 — 3xx 는 그대로 오류가 된다."""

    def redirect_request(self, *a, **kw):
        return None


_WORDS = {401: "permit", 404: "old_server", 410: "gone", 413: "size", 429: "limit"}
_NAMED = {502: "push", 503: "no_key"}        # 앞단 서버도 내는 코드라 본문 낱말이 맞을 때만 우리 서버의 답으로 읽는다


def _word(code, raw):
    """오류 답 → `push_err` 낱말. 본문은 정해 둔 낱말과 견주기만 하고 어디에도 싣지 않는다."""
    if code in _WORDS:
        return _WORDS[code]
    if code in _NAMED:
        try:
            said = json.loads(raw.decode("utf-8")).get("error")
        except (ValueError, AttributeError, RecursionError):
            said = ""
        return _NAMED[code] if said == _NAMED[code] else "unreached"      # 앞단이 낸 502·503 — 우리 서버가 받기 전이다
    if code == 504:
        return "net"                                          # 앞단이 기다리다 끊은 것 — 서버가 받았을 수 있다
    return "unreached" if 300 <= code < 400 else "push"


def _post(server, body, timeout):
    """팀 서버에 한 번 — 됐으면 빈 글, 아니면 오류 낱말. 이음은 `teamapi` 의 것이라 도메인이 안 닿는 날 사내 주소로 물러선다."""
    try:
        req = urllib.request.Request(server.rstrip("/") + SEND_PATH, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": "watchdog-console"})
        with teamapi.opener(_NoRedirect).open(req, timeout=timeout) as r:
            return "" if r.status == 200 else "push"
    except urllib.error.HTTPError as e:
        with e:
            try:
                raw = e.read(4096)
            except Exception:  # noqa: BLE001 — 본문을 못 읽어도 코드로 가른다
                raw = b""
        return _word(e.code, raw)
    except urllib.error.URLError:                                 # 거절·이름 풀기·연결 시한·TLS 악수 실패 — 받을 서버에 닿지 못했다
        return "unreached"
    except Exception:  # noqa: BLE001 — 읽기 시한·끊김·꼴이 틀린 주소는 요청이 나간 뒤일 수 있어 「못 닿았다」로 닫지 않는다
        return "net"


def _direct(sender, addr, data, high, timeout, kept):
    """폰 주소로 직접 한 번 → `(낱말, 폰에 닿았을 수 있나)`. 낱말은 `fcm.FcmError.code` 그대로고 됐으면 빈 글이다."""
    try:
        sender.send(addr, data, high=high, timeout=timeout, **kept)
        return "", False
    except fcm.FcmError as e:
        return e.code, e.maybe
    except Exception:  # noqa: BLE001 — 뜻밖의 예외 글엔 폰 주소가 들 수 있어 싣지 않는다. 나갔는지는 모른다
        return "push", True


def _one(phone, sender, cid, plain, high, start, kept):
    """폰 하나 — 직접 길(`phone["own"]`)이 먼저고, 지면(폰이 죽었다는 `gone` 도) 허가증 길(`phone["team"]`)로 한 번 더. 두 길이 아는 폰 주소는
    같다고 할 수 없다(앱이 팀 서버와 이 관제소에 따로 알린다) — 한 길의 `gone` 은 그 길의 주소가 죽었다는 것뿐이다.

    돌려주는 낱말(빈 글이 성공)은 이렇게 정한다. ① 어느 길이든 닿으면 빈 글. ② 폰이 죽었다(`gone`)는 **갈 수 있는 길이 모두** 그렇게 답했을 때만이다 —
    길이 하나뿐인 폰은 그 길의 답 그대로다. ③ 직접 길이 `gone` 이었으면 허가증 길의 결과가 남고, 직접 길이 다른 까닭으로 졌으면 허가증 길이 `gone` 이어도
    직접 길의 낱말이 남는다(이 관제소의 길이라 고칠 곳도 여기다). 직접 길의 `gone` 은 낱말과 따로 `phone["dead"]` 에 남긴다(그 주소로는 다시 안 걸고, 앱이 새로 받는다). ④ 어느 길이든 「받았을 수 있다」면 `net` 이다 — 부르는 쪽이 선 장을 적어야 거둘 수 있다."""
    try:
        sealed = seal(phone["seal_key"], plain)
    except Exception:  # noqa: BLE001 — 잠그지 못하면 보내지 않는다(잠그지 않은 글을 대신 보내는 길은 없다)
        return "push"
    end, word, maybe = start + SEND_SEC, "unreached", False
    if phone["own"]:
        left = (start + SEND_SEC * OWN_SHARE if phone["team"] else end) - time.monotonic()
        if left > 0:
            word, maybe = _direct(sender, phone["addr"], {"c": cid, "s": sealed}, high, left, kept)
            phone["dead"] = word == "gone"
            if not word or (word == "gone" and not phone["team"]):
                return word
            if phone["team"]:
                print(f"[app] 폰 {phone['id']}: 직접 보내기 {word} — 팀 서버로 보낸다", file=sys.stderr)
    left = end - time.monotonic()
    if phone["team"] and left > 0:
        again = _post(phone["server"], {"permit": phone["permit"], "c": cid, "s": sealed, "high": high, **kept}, left)
        if not phone["own"] or word in ("gone", "unreached") or again in ("", "net"):      # 직접 길이 안 갔거나 `gone` 이면 허가증 길의 결과가 곧 결과다
            return again
    elif phone["team"] and word == "gone":
        return "unreached"                                       # 허가증 길을 못 해 봤다 — 죽었다고 단정하지 않는다
    return "net" if maybe else word


def _loopback(server):
    """폰이 알린 팀 서버가 루프백(시험 서버)인가 — 표지 파일 없이도 보낸다(`teamapi.is_copy` 의 면제와 같다)."""
    try:
        return sitecfg.is_loopback(urllib.parse.urlsplit(server).hostname)
    except ValueError:
        return False


def _own_gate(marked, env=FIREBASE_ENV):
    """이 콘솔이 폰에 직접 보내도 되나(`env` 가 어느 직접 길인지 가른다 — 하나를 줬다고 다른 길이 열리지 않는다) — 빈 글이면 된다, `skip` 은 말없이 건너뛴다, `relink` 는 폰 행에 적는다. 루프백이 아닌 서버로 보내는 것과 같게 본다.

    사본 DB(운영 자리가 아닌 DB)는 건너뛴다. 예외는 `env` 를 준 프로세스(시험 콘솔이 일부러 켠다)인데, 그래도 표지가 **제 것**이어야
    한다 — 상태 뿌리에 다른 DB(`teamapi.LIVE_DB`)가 있으면 그 표지는 그 DB 의 것이고, 운영 DB 를 베낀 DB 는 이름표까지 같아 견주기로는 못 가른다.

    사본에서 세운 상태 뿌리(표지 `copy-of`)도 사본이다(`teamapi.is_copy`) — 거기엔 DB 와 표지와 비밀 키가 모두 제자리에 놓인다."""
    if teamapi.is_copy(tracker.DB_PATH, wppush.AUDIENCE):
        if not os.environ.get(env):
            return "skip"
        marked = marked and not os.path.exists(teamapi.LIVE_DB)
    return "" if marked else "relink"


def _routes(conn, sender, only=None):
    """`(보낼 폰, 표지 탓에 안 보내는 폰)` — 보낼 폰의 행에 갈 길 `own`(직접)·`team`(허가증)과 직접 길의 보내는 이 `sender` 를 적는다. `only` 는 폰 번호 하나. 둘 다 막혔고 하나라도 `relink` 면 뒤의 것이다.

    행이 `held` 인 폰(`applink.set_push` 가 다른 폰을 이으며 붙든 것)은 표지가 맞아도 두 길 모두 붙든다 — 루프백 서버의 면제만 그대로다. `relink` 가 적힌
    폰은 표지가 다시 맞으면 저절로 나간다(파일을 한순간 못 읽은 것으로 모든 폰이 멎지 않게).

    옮긴 폰(`wp:` 주소, 죽은 표지 `!wp:` 도)의 허가증 길은 `applink.fallback_on` 일 때만 연다. 산 `wp:` 주소는 늘 직접 길로 간다 — 키를 못 읽어도 보내 보아
    까닭이 폰 행에 남는다. 보내는 이는 지금 키를 쥔 사본(`frozen`)이다.

    그 밖의 폰(Firebase 주소)의 직접 길은 키가 있을 때 간다. 키가 없어도 다른 길이 없는 폰은 직접 길로 보내 본다 — 네트워크 앞에서 바로 지고 그 까닭(`no_key`·`key`)이 폰 행에
    남아, 알림이 말없이 빠지지 않는다. 허가증이 있는 폰은 오류 없이 그 길로만 간다."""
    rows = [dict(r) for r in applink.push_targets(conn) if only is None or r["id"] == only]
    if not rows:
        return [], []
    marked = applink.marker_ok(conn)
    own = _own_gate(marked) if any(p["addr"] and not wppush.is_wp(p["addr"]) for p in rows) else "skip"
    ready = own == "" and sender.ready()
    own_wp = _own_gate(marked, WP_ENV) if any(wppush.is_wp(p["addr"]) for p in rows) else "skip"
    wp_sender = applink.WP_SENDER.frozen() if own_wp == "" else None
    back = applink.fallback_on(conn)
    phones, held = [], []
    for p in rows:
        team = mine = "skip"
        wp = wppush.is_wp(p["addr"])
        gate = own_wp if wp else own
        sure = marked and p["push_err"] != "held"                  # 붙든 폰(`applink.set_push` 가 건 것)은 표지가 맞아도 제 `set_push` 가 풀 때까지 붙든다
        if p["permit"] and (back or not wp) and not teamapi.is_copy(tracker.DB_PATH, p["server"]):
            team = "" if sure or _loopback(p["server"]) else "relink"
        if p["addr"] and not fcm.is_dead(p["addr"]):
            mine = gate if sure or gate == "skip" else "relink"
        p["team"], p["own"] = team == "", mine == "" and (wp or ready or team != "")
        p["sender"] = wp_sender if wp else sender
        if p["team"] or p["own"]:
            phones.append(p)
        elif "relink" in (team, mine):
            held.append(p)
    return phones, held


@dataclasses.dataclass(frozen=True, repr=False)      # 폰 행에 비밀이 들어 글로 찍히면 안 된다
class Plan:
    """고른 길 한 벌 — 폰 행과 보내는 이를 쥐고 있어, 뒤에 키가 바뀌거나 폰 주소가 비워져도 고른 때의 길로 간다."""
    phones: list      # 보낼 폰(`_routes`)
    stuck: list       # 표지 탓에 안 보내는 폰
    cid: str          # 이 관제소의 이름표


def plan(conn, only=None):
    """지금 폰마다 갈 길을 골라 둔다 → `Plan`. `only` 는 폰 번호 하나(그 폰에만).

    막이 둘이다. ① 사본 DB(`teamapi.is_copy`)는 루프백이 아닌 서버로도, 폰에 직접으로도 보내지 않는다 — 운영 폰에 산 콘솔 행세를 하게 된다(말없이 건너뛴다).
    ② 보낼 자격(허가증·폰 주소·열쇠)이 DB 안에 있어 운영 DB 가 다른 PC·뿌리에 통째로 놓이면 ①을 피한다 — DB 밖 표지 파일(`applink.marker_ok`)이
    이 DB 의 이름표와 다르면 루프백 서버 말고는 한 건도 안 보내고 그 폰에 `relink` 를 적는다(보내기·거두기·시험 알림이 모두 이 길이다).
    앱을 열면 폰이 길을 다시 알리고(`applink.set_push`) 표지가 다시 쓰여 풀린다. 직접 길의 예외 하나는 `_own_gate` 에 있다."""
    phones, stuck = _routes(conn, applink.SENDER, only)
    return Plan(phones, stuck, applink.console_id(conn) if phones else "")


def send(plan, doc, high, kept=None):
    """고른 길로 보낼 폰 모두에 한 건씩 함께 보내고 `[(폰 번호, 허가증, 폰 주소, 낱말, 직접 길로 주소가 죽었다고 들었나)]`(빈 낱말이 성공)을 돌려준다. DB 에 적기는 부르는 쪽 몫이다(`record`).
    보낼 폰이 없으면 빈 목록. 같은 계획으로 여러 번 보내도 된다.

    `kept` 는 꺼진 폰에 맡기는 법이다. `{"ttl": 초}` 는 그만큼만 맡아 두고, `{"ttl": 초, "fold": 표지의 머리}` 는 같은 표지의 앞 글도 바꿔 쓴다. 표지에는 여기서
    이 관제소의 이름표를 붙인다. 안 주면 보내는 길의 기본값(하루, 표지 없음)이다."""
    phones = [dict(p) for p in plan.phones]      # `_one` 이 행에 결과를 적는다 — 계획은 그대로 둔다
    held = [(p["id"], p["permit"], p["addr"], "relink", False) for p in plan.stuck]
    if not phones:
        return _held(held)
    plain, start, done = _plain(doc), time.monotonic(), {}
    kept = dict(kept or {})
    if "fold" in kept:
        kept["fold"] += plan.cid
    end = start + SEND_SEC

    def run(p):
        done[p["id"]] = _one(p, p["sender"], plan.cid, plain, high, start, kept)

    threads = [threading.Thread(target=run, args=(p,), name="app-push", daemon=True) for p in phones]
    for t in threads:
        t.start()
    for t in threads:
        t.join(max(0, end - time.monotonic()))
    got = [(p["id"], p["permit"], p["addr"], done.get(p["id"], "net"), p.get("dead", False)) for p in phones]      # 시한 뒤에 늦게 온 답은 안 읽는다
    for pid, _, _, word, _ in got:
        if word:
            print(f"[app] 폰 {pid}: {word}", file=sys.stderr)
    return got + _held(held)


def _deliver(doc, high, only=None, kept=None):
    """지금 길을 골라 바로 보낸다 — `plan` 과 `send` 를 잇는다. `only` 는 폰 번호 하나."""
    conn = tracker.connect()
    try:
        chosen = plan(conn, only)
    finally:
        conn.close()
    return send(chosen, doc, high, kept)


def _pick(chosen, ids):
    """고른 계획에서 `ids` 의 폰만 남긴다."""
    return dataclasses.replace(chosen, phones=[p for p in chosen.phones if p["id"] in ids], stuck=[p for p in chosen.stuck if p["id"] in ids])


def _held(held):
    """표지가 없어 안 보낸 폰의 결과(`relink`) — 한 줄만 남긴다."""
    for pid, _, _, word, _ in held:
        print(f"[app] 폰 {pid}: {word}", file=sys.stderr)
    return held


def _db(what, fn):
    """보낸 뒤의 적기 — 지면 한 줄만 남기고 지나간다(이미 폰에 간 알림을 「못 보냈다」로 바꾸지 않는다). 됐으면 True."""
    try:
        conn = tracker.connect()
        try:
            with applink.tx(conn):
                fn(conn)
        finally:
            conn.close()
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[app] {what}: {type(e).__name__}", file=sys.stderr)
        return False


def record(results, fn=None):
    """폰마다 결과와 선 장(`fn(conn)`, 없으면 결과만)을 한 트랜잭션에 적는다 — 잠긴 DB 를 두 번 기다리지 않는다."""
    shown = [(i, p, a, "net" if w == "unreached" else w, d) for i, p, a, w, d in results]       # 안쪽 낱말은 사람 눈에 가지 않는다

    def write(conn):
        applink.push_results(conn, shown)
        if fn is not None:
            fn(conn)
    if results:
        _db("보낸 결과를 못 적었다", write)


_record = record


# ── 열린 결정의 수 ───────────────────────────────────────────────────────────────────────────

def dec_count(conn):
    """폰이 위젯에 보일 열린 결정의 수(이슈 #20766) → `{"dec": 수, "dec_at": 에포크 밀리초}`. 결정 메뉴의 수와 같은 셈이다. 때는 세기
    전에 잰다 — 폰은 더 늦게 센 것만 받는데, 뒤에 재면 세는 사이의 변화를 모르는 수가 더 새것이 된다. 못 세면 `{}` 다."""
    try:
        import menucount
        at = time.time_ns() // 1_000_000
        return {"dec": menucount.decision_count(conn).n, "dec_at": at}
    except Exception as e:  # noqa: BLE001 — 세기가 알림을 막지 않는다
        print(f"[app] 결정 수를 못 셌다: {type(e).__name__}", file=sys.stderr)
        return {}


def _count_for_phones():
    """보낼 폰이 있을 때만 센다. 어디서 지든 `{}` — 그 뒤의 보내기는 수 없이 간다."""
    try:
        conn = tracker.connect()
        try:
            return dec_count(conn) if _routes(conn, applink.SENDER)[0] else {}
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[app] 결정 수를 셀지 못 정했다: {type(e).__name__}", file=sys.stderr)
        return {}


def _sent_count(conn, count):
    """폰이 받은 수를 적는다. 커밋은 부르는 쪽."""
    if count:
        conn.execute(tracker._SETTING_PUT, (DEC_SENT_KEY, str(count["dec"]), tracker._now()))


# ── 발송처 ───────────────────────────────────────────────────────────────────────────────────

def _ago(**delta):
    return (pushrules.now_dt() - datetime.timedelta(**delta)).isoformat(timespec="seconds")


def _stood(conn, tag, at, ring):
    """폰에 선 장을 적는다 — `at` 은 그 장의 글에 실린 때 그대로고, 울렸으면 울린 때이기도 하다. 거둘 차례였던 표지면 다시 선 것으로 돌린다.
    같은 표지를 함께 보낸 다른 프로세스가 더 늦은 때를 먼저 적었으면 그 때를 둔다(폰도 늦은 장을 남긴다). 커밋은 부르는 쪽."""
    conn.execute("INSERT INTO app_tag(tag,at,rang_at,closing) VALUES(?,?,?,0) ON CONFLICT(tag) DO UPDATE SET closing=0,"
                 " at=MAX(app_tag.at,excluded.at), rang_at=MAX(app_tag.rang_at,excluded.rang_at)", (tag, at, at if ring else ""))


def send_note(note):
    """알림 발송처 `app` — `notify._dispatch` 가 부른다. 폰 하나라도 서버가 받았으면 True. 보내기가 끝나야 돌아온다
    (배치처럼 바로 끝나는 프로세스는 남은 스레드를 버린다). `net` 뿐이면 False 지만 선 장은 적는다 — 서버가 받고 답만 늦었을 수 있고,
    안 적으면 폰에 뜬 그 장을 아무도 안 거둔다."""
    doc, count = compose(note), _count_for_phones()
    if count:
        doc = _fit({**doc, **count})
    results = _deliver(doc, doc["ring"])
    words = {r[3] for r in results}

    def write(conn):
        if words & {"", "net"}:                              # `unreached` 뿐이면 폰에 갔을 리 없어 선 장도 울린 때도 적지 않는다
            _stood(conn, doc["tag"], doc["at"], doc["ring"])
        if "" in words:                                      # 갈아 끼운 앞 장 — 못 받은 폰이 있으면 거두기에 맡기고, 아무도 안 받았으면 그대로 둔다
            marks = ",".join("?" * len(doc["close"]))
            conn.execute((f"DELETE FROM app_tag WHERE tag IN ({marks})" if words == {""}
                          else f"UPDATE app_tag SET closing=1 WHERE closing=0 AND tag IN ({marks})"), doc["close"])
            _sent_count(conn, count)
    _record(results, write)
    return "" in words


def tell(phone_id, *, tag, title, body, url):
    """폰 하나에 울리는 `note` 한 건 → 서버가 받았으면 True. 폰이 누른 답을 못 넣었을 때 쓴다(`phoneanswer.flush`, 이슈 #20790). `app_tag` 에는 안
    적는다 — 그 표는 모든 폰의 장을 한 벌로 보는데 이 장은 한 폰에만 섰다."""
    doc = compose({"title": title, "body": body, "url": url, "slot": tag, "shaped": True, "mode": "banner"})
    conn = tracker.connect()
    try:
        chosen = plan(conn, phone_id)
    finally:
        conn.close()
    results = send(chosen, doc, doc["ring"])
    record(results)
    return any(r[3] == "" for r in results)


def epoch_ms(at):
    """ISO 시각 → 에포크 밀리초. 지역 시각이 없는 글은 이 PC 의 시각으로 읽는다."""
    return round(datetime.datetime.fromisoformat(at).timestamp() * 1000)


def watch(face, *, wid, iid, since, until, ring, only=None):
    """지켜보기의 글(`livewatch.Face`) 한 장을 모든 폰에, `only` 면 그 폰에만 보낸다(이슈 #20791) → 서버가 하나라도 받았으면 True. 자는 폰에도 닿게
    늘 높은 우선이고, 소리는 `ring` 일 때만이다. `since`·`until` 은 ISO 시각. 한 폰에만 보낸 장도 `app_tag` 에 적는다 — 거둘 때를 그 장의 때까지 늦춰야
    그 폰에서도 내려간다. `SEND_SEC` 까지 걸리니 트랜잭션 안에서 부르지 않는다."""
    base = config.OPS_SVC_BASE.rstrip("/")
    doc = compose(notify.outside_links({
        "title": face.title, "body": face.body, "url": f"{base}/issues/{iid}/talk", "slot": WATCH_TAG, "shaped": True,
        "mode": "sound" if ring else "quiet", "actions": [{"action": "view", "label": t, "url": base + u} for t, u in face.acts],
        "live": {"id": wid, "since": epoch_ms(since), "step": face.step, "tone": face.tone, "chip": face.chip, "until": epoch_ms(until),
                 "ends": face.ends, "pub": face.title, "act": face.act, "act_t": face.act_t, "word": face.word}}))
    results = _deliver(doc, True, only, {"ttl": LAST_KEEP_SEC if face.ends else WATCH_KEEP_SEC, "fold": WATCH_FOLD})
    words = {r[3] for r in results}
    record(results, (lambda conn: _stood(conn, WATCH_TAG, doc["at"], ring)) if words & {"", "net"} else None)
    return "" in words


def glance(doc, ids):
    """한눈 알림의 글(`glance.doc`, 이슈 #20886)을 `ids` 의 폰에만 보낸다 → 받은 폰 번호들. 보통 급하기라 자는 폰을 안 깨우고, 폰이 스스로 거두는 장이라
    `app_tag` 에 안 적는다. `SEND_SEC` 까지 걸린다."""
    conn = tracker.connect()
    try:
        chosen = _pick(plan(conn), ids)
    finally:
        conn.close()
    results = send(chosen, doc, False, {"ttl": GLANCE_KEEP_SEC})
    record(results)
    return {r[0] for r in results if not r[3]}


# ── 거두기 ───────────────────────────────────────────────────────────────────────────────────

def mark_clear(conn, tag):
    """그 표지를 거둘 차례로 적는다. 커밋은 부르는 쪽."""
    conn.execute("UPDATE app_tag SET closing=1 WHERE tag=? AND closing=0", (tag,))


def watch_clear():
    """지켜보기의 장을 모든 폰에서 바로 거둔다. 못 받은 폰에는 다음 쓸기가 다시 보낸다. `SEND_SEC` 의 두 배까지 걸린다."""
    clear(WATCH_TAG)
    flush()


def clear(seq):
    """거두기 함수(`retract.sweep` 이 부른다) — 보낸 적 있는 표지면 거둘 차례로 표시만 한다. 보내기는 쓸기 끝의 `flush` 몫이라, 폰이 안
    닿아도 원장 거두기를 막지 않게 True 다. DB 에 못 적었을 때만 False — 다음 쓸기가 다시 부른다. 결정 행 `n<id>` 는 이슈마다
    한 장(`wd.dec.<이슈>`)에 실려 여기 없고, 그 장은 `flush` 가 열린 결정이 남았나를 보고 거둔다."""
    return _db("거둘 표지를 못 적었다", lambda c: mark_clear(c, str(seq)))


def _mark_over(conn):
    """거둘 차례를 정한다 — 열린 결정이 없는 결정 장, 사람이 이미 본 답 카드. 쓸기가 더 안 보는 묵은 행과 간격이 끝난 울린 때는 지운다.
    지켜보기의 장(`WATCH_TAG`)은 어느 쪽도 아니다 — 거둘 때는 `livewatch` 가 정한다."""
    import retract
    conn.execute("DELETE FROM app_tag WHERE at<? OR (closing=2 AND rang_at<=?)",
                 (_ago(days=retract.WINDOW_DAYS), _ago(minutes=pushrules.RING_GAP_MIN)))
    for r in conn.execute("SELECT tag, at FROM app_tag WHERE closing=0 AND tag LIKE 'wd.%'").fetchall():
        m = pushrules.DEC_RE.fullmatch(r["tag"])
        if not pushrules.dec_open(conn, m.group(1)) if m else pushrules.talk_over(conn, r["tag"], r["at"]):
            conn.execute("UPDATE app_tag SET closing=1 WHERE tag=? AND at=?", (r["tag"], r["at"]))


def _close_item(tag, at):
    """거둘 표지 → 계약의 `close` 칸. 다시 쓰는 표지는 `[표지, 그 장의 때(에포크 밀리초)]` — 폰은 그보다 나중 장을 지우지 않는다."""
    if not tag.startswith(REUSED):
        return tag
    return [tag, epoch_ms(at)]


def _clear_watch(at):
    """거둘 차례인 지켜보기의 장(때 `at`)을 거둔다. 못 받은 폰이 남으면 행을 두고 다음 쓸기가 그 폰에만 다시 보낸다 — 계속 서는 알림이라 사람이 못 치운다.
    아무도 못 받았으면 모두에게 다시 보낸다. 남은 폰이 없거나 그 장이 한 시간을 넘겼으면 행을 지운다. 지금 보낼 길이 없는 폰은 남겨 둔다 — 보내는
    것이 없고, 길이 다시 나면 받는다.

    다른 거두기와 한 건에 싣지 않는다 — 같은 표지(`WATCH_FOLD`)의 뒤 글이 이 글을 바꿔 쓰면 함께 실은 것도 사라진다. 새로 지켜보는 일이 있으면 안
    보낸다. 앞 장을 거두는 글이 꺼진 폰에 맡긴 새 글을 지우기 때문이고, 앞 장은 새 글이 덮는다."""
    conn = tracker.connect()
    try:
        if conn.execute("SELECT 1 FROM live_watch WHERE state='on'").fetchone():
            return
        of, _, ids = tracker.setting_get(conn, WATCH_LEFT_KEY).partition(" ")
        chosen = plan(conn)
    finally:
        conn.close()
    left = {int(i) for i in ids.split(",")} if of == at and ids else None
    if left is not None:
        chosen = _pick(chosen, left)
    results = send(chosen, {"v": 1, "op": "clear", "close": [_close_item(WATCH_TAG, at)]}, False,
                   {"ttl": LAST_KEEP_SEC, "fold": WATCH_FOLD})
    again = {r[0] for r in results if r[3] in WATCH_AGAIN}
    if left is None and all(r[3] for r in results):
        _record(results)
        return
    left = again if left is None else left - {r[0] for r in results} | again

    def write(c):
        going = left and at > _ago(hours=WATCH_AGAIN_H)
        c.execute(tracker._SETTING_PUT, (WATCH_LEFT_KEY, f"{at} {','.join(map(str, sorted(left)))}" if going else "", tracker._now()))
        if not going:
            c.execute("DELETE FROM app_tag WHERE tag=? AND at=? AND closing=1", (WATCH_TAG, at))
    if results:
        _record(results, write)
    else:                                                    # 남은 폰에 지금 길이 없다 — 적을 결과가 없어도 묵은 행은 지운다
        _db("거둔 표지를 못 지웠다", write)


def flush():
    """쓸기 끝에 한 번 — 거둘 표지를 `CLEAR_MAX` 개, `PLAIN_MAX` 바이트까지 모아 `op: clear` 한 건으로 보낸다(남은 것은 다음 쓸기). 폰 하나라도 받으면 그 행을 지우고(울린 때가 아직
    쓰이는 결정 장은 `closing=2`), 아니면 다음 쓸기가 다시 보낸다. 거둘 표지가 없어도 열린 결정의 수가 마지막에 폰이 받은 것과 다르면
    `close` 가 빈 `clear` 를 보낸다 — 이슈 하나의 결정 둘 가운데 하나만 답하면 결정 장은 남아 거둘 것이 없다(이슈 #20766). 아무도 못 받은
    같은 수는 `DEC_RETRY_MIN` 뒤에 다시 보낸다 — 허가증이 거두어진 폰은 보낼 대상에 남아, 쓸기마다 되풀이하면 끝이 없다.
    지켜보기의 장은 따로 먼저 거둔다(`_clear_watch`)."""
    conn = tracker.connect()
    try:
        with applink.tx(conn):
            _mark_over(conn)
        rows = [(r["tag"], r["at"]) for r in conn.execute(
            "SELECT tag, at FROM app_tag WHERE closing=1 ORDER BY at, tag LIMIT ?", (CLEAR_MAX,))]
        sent = tracker.setting_get(conn, DEC_SENT_KEY)
        tried, _, tried_at = tracker.setting_get(conn, DEC_TRY_KEY).partition(" ")
    finally:
        conn.close()

    for row in [r for r in rows if r[0] == WATCH_TAG]:
        rows.remove(row)
        _clear_watch(row[1])
    count = _count_for_phones()

    def doc():
        return {"v": 1, "op": "clear", "close": [_close_item(*r) for r in rows], **count}
    while len(_plain(doc())) > PLAIN_MAX:
        rows.pop()
    if not rows:
        n = str(count.get("dec", sent))
        if n == sent or (n == tried and tried_at > _ago(minutes=DEC_RETRY_MIN)):
            return
    results = _deliver(doc(), False)
    gone = rows if any(not r[3] for r in results) else ()
    gap = _ago(minutes=pushrules.RING_GAP_MIN)

    def write(c):
        for tag, at in gone:                                 # 보내는 사이 다시 선 장(closing=0)은 건드리지 않는다
            c.execute("UPDATE app_tag SET closing=2 WHERE tag=? AND at=? AND closing=1 AND tag LIKE 'wd.dec.%' AND rang_at>?", (tag, at, gap))
            c.execute("DELETE FROM app_tag WHERE tag=? AND at=? AND closing=1", (tag, at))
        if any(not r[3] for r in results):
            _sent_count(c, count)
        elif count and results:
            c.execute(tracker._SETTING_PUT, (DEC_TRY_KEY, f"{count['dec']} {_ago()}", tracker._now()))
    _record(results, write)


clear.flush = flush
