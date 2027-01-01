"""사외 길 중계 허브 — 콘솔이 여는 웹소켓을 받아 쥐고, 폐기·끄기·스위치에 맞춰 닫는다(이슈 #2294 판 F 3.2·3.3).

- **연결 받기** `GET /relay/v1/connect`(`connect`) — 차례가 계약이다. 먼저 걸린 것이 답이다: 서버 스위치 꺼짐 403
  `relay_off` → 토큰 없음·폐기·사람 꺼짐 401 → 포털 허용 없음(이 토큰이 아님) 403 `relay_not_allowed` → 콘솔 판 426 →
  웹소켓 핸드셰이크 꼴 400 → 다른 토큰이 이미 쥐고 있음 409 `relay_taken` → 101. 연결의 주인은 토큰의 사람이고 콘솔이 보내는
  어떤 머리도 주인을 정하지 않는다.
- **허브** `HUB` — 사람(`user_id`) 하나에 산 연결(`Link`) 하나. 같은 토큰이 다시 오면 옛 연결을 닫고 바꾼다. 연결 하나가
  동시에 32 스트림(`Stream`)을 나른다. `Link.run()` 이 읽기 루프고 작은 타이머 스레드가 ping 과 죽은 연결 닫기를 맡는다.
- **훅** `on_token_revoked`·`on_person_off`·`on_logout`·`on_setting_saved` — 커밋 **뒤에** 부른다(사외 미리보기 표 `relayticket.BOOK` 도 같이 죽인다). 폐기·끄기는 `relay_grant`
  행을 지우고 연결을 닫는다. 로그아웃은 행과 연결을 두고 **그 로그인 세션이 연** 산 스트림만 `CANCEL logout` 한다(허용은 PC 에
  대한 것이고 로그아웃은 브라우저 하나에 대한 것이다 — 같은 사람의 다른 브라우저와 그 콘솔을 보는 손님의 요청은 산다).
- **문지기·넘기기** `gate`(`GET`·`POST` `/c/`, raw) — 브라우저 요청을 `/c/<아이디>/…` 에서 받아 그 사람 콘솔에 스트림으로 넘기고
  응답을 되돌려 쓴다. 차례(먼저 걸린 것이 답): 스위치 꺼짐 404 `reserved` → 공개 아이콘 → 아이디 대문자 308 → 로그인 없음 302 →
  남의 아이디·없는 아이디 404(같은 본문) → 같은 출처 아님 403(`fetch_ok`) → 격리 경로 이동이면 표 주소로 302 → 콘솔 연결 없음 503
  → 콘솔이 안 받을 꼴(`relayproto.req_clean`·`body_len`) 400·413 → 스트림 32 넘음 503. **표 갈래**
  (`/c/<아이디>/~<표>/…`, 이슈 #20059)는 아이디 대문자 308 뒤에 갈라진다 — 로그인·같은 출처를 보지 않고 `ticket_check`(표 없음·남의 표 404 → 60초마다 세션 생존 404 → 앞부분 밖 404 → 메서드 405)를 지난 뒤, 최상위 문서
  (`Sec-Fetch-Dest` 가 없어도 문서로 본다)면 쿠키 세션이 표의 세션이어야 하고(없으면 로그인 302, 같은 사람의 다른 세션이면 그
  세션의 새 표 302, 남이면 404), 그다음은 보통 길과 같은 콘솔 연결·스트림 차례다 — 다만 표 요청은 한 연결에서 24
  (`TICKET_MAX_STREAMS`)까지만 쥐고, 24 나 32 가 차 있으면 자리가 나기를 `TICKET_WAIT_SEC` 까지 기다린다. 표와 보는 사람(viewer)은 서명된 머리
  `X-Watchdog-Relay-Ticket`·`-Viewer` 로만 콘솔에 가고, 브라우저가 실은 같은 이름 머리는 `relayproto.request_headers` 가 지운다.
- **손님 길**(이슈 #20059 판 4) — 주인이 공유한(`server/share.py`) `/show/<열쇠>/` 하나를 남이 연다. 남의 아이디로 온 요청은
  최상위 문서 이동일 때만 산 공유를 찾아 손님의 표로 302 하고(`_ticket_for`) 나머지는 모두 없는 아이디와 같은 404 다. 여기서는
  `fetch_ok` 를 안 본다 — 자기 콘솔에서 누른 이동은 `Referer` 가 남의 접두라 막힌다. 손님의 표도 서명 칸·연결 찾기는 콘솔
  **주인**이고, 콘솔에는 `X-Watchdog-Relay-Guest: 1` 이 더 간다. 보기 공유의 `POST` 는 상태 경로(`STATE_SUB`) 말고는 403 이다.
  보는 사람은 남의 콘솔을 믿지 않으므로 **표 갈래의 콘솔 응답에는 모두**(주인의 표 포함 — 남의 화면에 틀로 뜰 수 있다) 서버가 격리
  줄을 붙이고, 손님이면 `no-store` 도 붙인다(`relayproto.ticket_response_headers`). 손님의 `Referer` 는 콘솔에 안 간다. 손님은 한
  연결에서 12(`GUEST_MAX_STREAMS`)까지만 쥔다 — 주인 몫이 늘 남는다.
- **손님을 끊는 차례가 계약이다** — DB 를 커밋하고 → 표를 버리고 → 열린 스트림을 끊는다(`start_share`·`end_share`·`kill_shares`·
  `on_person_off`·`on_logout`). 문지기는 거꾸로 스트림을 세운 **뒤에** 표가 아직 장부에 있나 다시 본다(`_pass`). 그래서 끄기가 그
  사이 어디에 끼어도 둘 중 하나가 잡는다. 공유를 찾은 뒤 표를 내기 전에 낀 끄기는 표의 첫 쓰기가 공유를 다시 보아 잡는다
  (`Ticket.checked` 0). 기한은 새 요청은 장부가, 열린 요청은 `Link.sweep` 이 끊는다.
- **로그인 없는 링크** `open_link`(`GET` `/s/<공유 열쇠>`, 판 4) — 산 링크면 보기 전용 손님 표로 302 하고, 나머지는 까닭과 상관없이 같은
  404 한 장이다(쿠키도 안 준다). 보는 사람은 `/s/` 아래에만 가는 쿠키 `wd_link` 로 가른다 — 표의 `sess` 가 `link:<그 값>` 이다.
- **확인 요청** `gate_options`(`OPTIONS` `/c/`, raw) — 표 주소에 온 CORS 확인 요청에 서버가 직접 204 로 답한다(콘솔에 안 간다).
- **허용** `grant`·`revoke_grant` — 포털 단추가 부르는 쓰기. 한 사람 한 행(`relay_grant`).
- **사내 주소 머리**(이슈 #20219 판 2) — `X-Watchdog-Relay-Lan`: `[server] lan_url` 이 있으면 101 응답에만 싣는다(공개
  `/api/v1/health` 에는 없다). `X-Watchdog-Relay-Direct`: 콘솔이 연결 요청에 실은 직접 주소를 `relayproto.clean_base` 로 걸러 그
  연결(`Link.direct`)에만 쥔다 — 메모리뿐이고 DB 에 쓰지 않는다(`direct_url`). `X-Watchdog-Relay-Origin`: 요청마다 그 요청이 들어온
  출처(`conf.origin_for(Host)`)를 넘기는 머리 맨 끝에 붙인다 — 브라우저가 실은 같은 이름은 `request_headers` 가 지운다.

`conntoken`·`webauth`·`people_srv` 가 맨 위에서 이 모듈을 싣는다. 그래서 이 모듈은 그것들을 `from server import conntoken`
꼴로 싣고 **속성은 부를 때만 읽는다**(`from server.x import y` 는 고리를 되돌려 `ImportError`) — `tests/test_server_relay.py`
가 각 모듈을 먼저 싣는 새 파이썬으로 잰다."""
import base64
import binascii
import json
import os
import queue
import re
import secrets
import select
import socket
import struct
import sys
import threading
import time
import traceback
import urllib.parse
from typing import NamedTuple

import people
import relayproto
import tracker

from server import app, conf, conntoken, db, relayticket, settings, share, version_gate, webauth

ENABLED_KEY = "relay.enabled"
ENABLED_CACHE_SEC = 2.0
_NONCE_RE = re.compile(r"^[0-9a-f]{32}$")


class HeadTooBig(Exception):
    """요청 머리가 중계 프레임 하나(64 KiB)에 안 들어간다."""


class Busy(Exception):
    """한 연결의 동시 스트림이 `MAX_STREAMS` 에 닿았다(표 요청은 자리를 기다리다 못 얻었다) — 브라우저에는 503."""


class Gone(Exception):
    """연결이 이미 닫혔다."""


class GuestOff(Exception):
    """손님의 표가 스트림을 여는 사이 죽었다(공유 끔·기한·로그아웃) — 브라우저에는 없는 경로와 같은 404."""


class Taken(Exception):
    """같은 사람의 다른 토큰이 이미 연결을 쥐고 있다 — `label` 은 그 토큰의 이름표."""

    def __init__(self, label):
        super().__init__(label)
        self.label = label


# ── 스위치 ────────────────────────────────────────────────────────────

_enabled_lock = threading.Lock()
_enabled_cache = {"path": None, "at": 0.0, "value": False}


def enabled(conn=None, *, fresh=False):
    """「도메인으로 열기」 스위치(`relay.enabled`) — 2초 캐시. **어떤 예외든 False 로 닫는다**(DB 를 못 열어도 연결 처리기가
    던져 소켓이 끊기지 않고 꺼짐 응답이 나가게). `fresh` 면 캐시를 건너뛴다."""
    now = time.monotonic()
    path = tracker.DB_PATH
    if not fresh:
        with _enabled_lock:
            c = _enabled_cache
            if c["path"] == path and now - c["at"] < ENABLED_CACHE_SEC:
                return c["value"]
    own = conn is None
    try:
        c2 = db.connect() if own else conn
        try:
            value = bool(settings.get(c2, ENABLED_KEY))
        finally:
            if own:
                c2.close()
    except Exception:  # noqa: BLE001 — 닫힘 쪽으로
        return False
    with _enabled_lock:
        _enabled_cache.update(path=path, at=now, value=value)
    return value


def _invalidate_enabled():
    with _enabled_lock:
        _enabled_cache.update(path=None, at=0.0, value=False)


# ── 스트림·연결·허브 ──────────────────────────────────────────────────

class Who(NamedTuple):
    """스트림 하나를 누가 열었나 — 로그아웃·끄기·기한이 이것으로 끊을 스트림을 고른다."""
    sess: str                       # 로그인 세션(`login_session.id_hash`), 로그인 없는 링크면 그 표의 `sess`
    viewer_id: int = 0              # 보는 사람(로그인 없는 링크면 0)
    share: int = 0                  # 공유 번호 — 0 이면 주인의 요청
    until: float | None = None      # 손님 스트림이 끝나는 시각(epoch 초 — 표의 만료), 주인은 None


class Stream:
    """브라우저 요청 하나가 콘솔과 나누는 스트림. 문지기 스레드가 쥐고 쓴다.

    보내기(`send`·`send_body`·`send_end`)는 문지기 스레드가 부른다. 받기는 `Link.run()` 이 `q` 에 넣고 문지기 스레드가
    `get` 으로 꺼낸다. 큐 항목은 `("head", {"status", "reason", "headers"})` · `("body", bytes)` · `("end", None)` ·
    `("cancel", 사유)` · `("closed", 502 | None)`(연결이 끊겼다 — 머리를 아직 못 받았으면 502). 본문 조각은 쓴 만큼
    `consumed(n)` 로 알린다."""

    def __init__(self, link, sid, ticket=False, who=Who("")):
        self.link, self.id, self.ticket = link, sid, ticket
        self.sess, self.viewer_id, self.share, self.until = who
        self.q = queue.Queue()
        self.credit = relayproto.Credit()   # 서버 → 콘솔 요청 본문 창
        self.acker = relayproto.Acker()     # 콘솔 → 서버 응답 본문 확인
        self.head_seen = False
        self._unread = 0                    # 받았지만 아직 써 넘기지 않은 본문 바이트 — 읽기 루프가 더하고 문지기가 덜어
        self._unread_lk = threading.Lock()  # 둘이 함께 고치므로 잠근다(안 잠그면 고친 값을 서로 덮는다)

    def _take_unread(self, n):
        """읽기 루프가 받은 본문 `n` 바이트를 센다 → 창(`WINDOW`) 안이면 True(세었다), 넘으면 False(세지 않는다)."""
        with self._unread_lk:
            if self._unread + n > relayproto.WINDOW:
                return False
            self._unread += n
            return True

    def send(self, kind, payload=b""):
        """중계 프레임 하나(연결이 끊겼으면 `relayproto.Closed`)."""
        self.link.chan.send(kind, self.id, payload)

    def send_body(self, data, timeout):
        """요청 본문을 64 KiB 조각으로, 창이 허락하는 만큼만. 창이 `timeout` 안에 안 열리거나 닫혔으면 False."""
        view = memoryview(data)
        for i in range(0, len(view), relayproto.MAX_PAYLOAD):
            chunk = bytes(view[i:i + relayproto.MAX_PAYLOAD])
            if not self.credit.take(len(chunk), timeout):
                return False
            self.send(relayproto.REQ_BODY, chunk)
        return True

    def send_end(self):
        self.send(relayproto.REQ_END)

    def get(self, timeout=None):
        """다음 큐 항목 — 시간이 다 되면 `queue.Empty`."""
        return self.q.get(timeout=timeout)

    def consumed(self, n):
        """응답 본문 `n` 바이트를 브라우저에 써 넘겼다 — 256 KiB 쌓일 때마다 콘솔에 `WINDOW` 를 보낸다."""
        with self._unread_lk:
            self._unread = max(0, self._unread - n)
        inc = self.acker.consumed(n)
        if inc:
            try:
                self.send(relayproto.K_WINDOW, struct.pack(">I", inc))
            except relayproto.Closed:
                pass

    def cancel(self, why):
        """콘솔에 `CANCEL` 을 보내고(끊겼으면 삼킨다) 스트림을 놓는다. 큐 소비자는 `("cancel", why)` 를 받는다."""
        self._tell_cancel(why)
        self._end(("cancel", why))

    def _tell_cancel(self, why):
        try:
            self.send(relayproto.CANCEL, json.dumps({"why": why}).encode("utf-8"))
        except relayproto.Closed:
            pass

    def release(self):
        """다 쓴 스트림을 놓는다(되풀이해도 된다)."""
        self._end(None)

    def _end(self, item):
        if self.link._release(self) and item is not None:
            self.q.put(item)
        self.credit.cancel()

    def _fail(self):
        """연결이 끊겼다 — 기다리는 쪽을 깨운다."""
        self.q.put(("closed", None if self.head_seen else 502))
        self.credit.cancel()


class Link:
    """사람 하나의 산 연결."""

    def __init__(self, user_id, token_id, label, chan, *, login, prefix, conn_id, key, direct=""):
        self.user_id, self.token_id, self.label = user_id, token_id, label
        self.chan, self.login, self.prefix, self.conn_id, self.key = chan, login, prefix, conn_id, key
        self.direct = direct                # 콘솔이 알린 직접 주소(걸러진 값, 없거나 꼴이 틀리면 빈 값) — 메모리에만
        self.since = tracker._now()
        self.closed = False
        self.upgraded = False               # 101 을 다 썼다 — 그 전에는 이 소켓에 어떤 프레임도 쓰지 않는다(`mark_upgraded`)
        self.streams = {}
        self._next = 0
        self._opening = 0                   # 자리를 잡고 번호를 기다리는 요청 — 동시 스트림 32 에 함께 센다
        self._tickets = 0                   # 표 요청이 쥔 자리(번호를 기다리는 것 포함) — `TICKET_MAX_STREAMS` 상한
        self._guests = 0                    # 그중 손님의 표가 쥔 자리 — `GUEST_MAX_STREAMS` 상한
        self._lk = threading.Lock()
        self._cv = threading.Condition(self._lk)   # 스트림 자리가 나거나 연결이 닫히면 기다리는 표 요청을 깨운다
        self._req_lk = threading.Lock()     # 번호 매기기와 REQ 보내기를 한 순서로 묶는다. `_lk` 보다 먼저 잡는다
        self._end = threading.Event()

    # 스트림
    def open_stream(self, build=None, *, ticket=False, wait=0.0, who=Who("")):
        """새 스트림 — 연결이 닫혔으면 `Gone`, 동시 스트림이 32 에 닿았으면 `Busy`.

        `ticket` 이면(표 주소 요청, 이슈 #20059) 표 요청이 쥔 자리가 `TICKET_MAX_STREAMS` 에 닿았거나 32 전체가 차 있을 때
        `wait` 초까지 자리가 나기를 기다리고(깨어나 보니 아직 차 있으면 남은 시간만큼 더) 그래도 없으면 `Busy`, 기다리는 사이
        연결이 닫히면 `Gone`. 미리보기 한 장의 하위 자원이 몰려도 보통 요청 8 자리는 남는다. 보통 요청은 기다리지 않는다.
        `who` 가 손님이면(`who.share`) 손님이 쥔 자리가 `GUEST_MAX_STREAMS` 에 닿았을 때도 같은 꼴로 기다린다.

        `build(번호)` 가 낸 `REQ` 내용을 번호 순서대로 보낸다. 콘솔은 이 연결에서 본 번호 이하를 재전송으로 거절하므로 번호를
        받고 나서 잠금 밖에서 보내면 나란히 온 정상 요청이 뒤집혀 거절된다(이슈 #20053). `build` 나 보내기가 던지면 스트림을
        놓고 그대로 올린다. 본문은 이 잠금 밖에서 보낸다 — 느린 올리기가 다른 요청의 시작을 막지 않는다. 소켓 쓰기가 막힐 수
        있어 읽기 루프와 닫기가 쓰는 `_lk` 로는 묶지 않는다."""
        guest = bool(who.share)
        with self._lk:
            if self.closed:
                raise Gone()
            deadline = time.monotonic() + wait
            while ((ticket and self._tickets >= relayproto.TICKET_MAX_STREAMS)
                   or (guest and self._guests >= relayproto.GUEST_MAX_STREAMS)
                   or len(self.streams) + self._opening >= relayproto.MAX_STREAMS):
                left = deadline - time.monotonic() if ticket else 0
                if left <= 0:
                    raise Busy()
                self._cv.wait(left)
                if self.closed:
                    raise Gone()
            self._opening += 1
            if ticket:
                self._tickets += 1
            if guest:
                self._guests += 1
        with self._req_lk:
            with self._lk:
                self._opening -= 1
                if self.closed:
                    if ticket:
                        self._tickets -= 1
                    if guest:
                        self._guests -= 1
                    self._cv.notify_all()
                    raise Gone()
                self._next += 1
                s = Stream(self, self._next, ticket, who)
                self.streams[s.id] = s
            if build is not None:
                try:
                    s.send(relayproto.REQ, build(s.id))
                except BaseException:
                    s.release()
                    raise
            return s

    def _release(self, stream):
        with self._lk:
            gone = self.streams.pop(stream.id, None) is not None
            if gone:
                if stream.ticket:
                    self._tickets -= 1
                if stream.share:
                    self._guests -= 1
                # 보통 스트림이 놓여도 32 자리가 난다. 깬 요청이 아직 막혀 자리를 안 가져가도 다른 기다림이 그 자리를
                # 놓치지 않게 하나만 깨우지 않는다
                self._cv.notify_all()
            return gone

    def cancel_where(self, pred, why):
        """`pred(스트림)` 이 참인 산 스트림을 `CANCEL why` 로 끊는다(연결은 둔다).

        이쪽부터 놓아 브라우저로 나가는 길을 바로 끊고, 콘솔에 알리기는 따로 띄운 스레드가 한다 — 콘솔이 안 읽어 보내기가
        막혀도 끊기가 기다리지 않고, 부른 쪽(끄기 단추·로그아웃·타이머)과 다른 연결의 손님이 그 연결에 묶이지 않는다.

        먼저 놓는 대가로 틈이 하나 있다 — 32 자리가 다 찬 때 끊으면, 자리를 기다리던 요청이 `CANCEL` 보다 먼저 콘솔에 닿을 수 있다.
        콘솔은 아직 끊긴 스트림을 쥐고 있어 그 요청을 `busy` 로 돌려보내고, 브라우저는 503(`Retry-After: 2`)을 받는다."""
        with self._lk:
            hit = [s for s in self.streams.values() if pred(s)]
        for s in hit:
            s._end(("cancel", why))
        if hit:
            threading.Thread(target=lambda: [s._tell_cancel(why) for s in hit], daemon=True).start()

    def sweep(self, now):
        """기한(`until`, epoch 초)이 지난 손님 스트림을 끊는다 — 막히지 않는다(`cancel_where`)."""
        self.cancel_where(lambda s: s.until is not None and s.until <= now, "expired")

    def mark_upgraded(self):
        """101 을 다 썼다 → True. 쓰는 사이 이미 닫혔으면 False — 그 닫기는 101 전이라 프레임도 소켓도 건드리지 않았으니
        소켓 정리는 부른 쪽(`connect`) 몫이다."""
        with self._lk:
            if self.closed:
                return False
            self.upgraded = True
            return True

    # 닫기
    def close(self, why, *, graceful=True):
        """연결을 닫는다(되풀이해도 된다). close 프레임은 최대 1초만 시도하고 소켓을 `shutdown` 해 읽기 루프를 깨운다.

        101 전(`upgraded` 가 거짓)이면 프레임도 `shutdown` 도 하지 않는다 — 콘솔은 아직 HTTP 응답 머리를 읽는 중이라 close
        프레임은 머리 자리에 낀 쓰레기가 된다. 소켓은 `connect` 가 쥐고 있다가 HTTP 거절로 답한다."""
        with self._lk:
            first = not self.closed
            self.closed = True
            upgraded = self.upgraded
        if first and upgraded:
            if graceful:
                t = threading.Thread(target=self._send_close, args=(why,), daemon=True)
                t.start()
                t.join(1.0)
            self._shutdown_socket()
        self._finish()

    def _send_close(self, why):
        try:
            self.chan.close(1000, why)
        except Exception:  # noqa: BLE001 — 닫는 길은 던지지 않는다
            pass

    def _shutdown_socket(self):
        sock = getattr(self.chan, "sock", None)
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)          # close 전에 shutdown — 막힌 recv 가 깨어난다
        except OSError:
            pass

    def _finish(self):
        with self._lk:
            if self._end.is_set():
                return
            self._end.set()
            self.closed = True
            live = list(self.streams.values())
            self.streams.clear()
            self._cv.notify_all()               # 표 자리를 기다리던 요청은 `Gone` 으로 깬다
        for s in live:
            s._fail()
        HUB._drop(self)

    # 읽기 루프
    def run(self):
        """이 스레드가 읽기 루프다 — 연결이 끝나면 허브에서 빠지고 돌아온다."""
        timer = threading.Thread(target=self._timer, daemon=True)
        timer.start()
        try:
            while not self.closed:
                kind, sid, payload = self.chan.recv()
                self._dispatch(kind, sid, payload)
        except relayproto.Closed:
            pass
        except Exception:  # noqa: BLE001 — 읽기 루프의 마지막 그물: 자취는 서버 로그에
            print(f"[relay] link {self.login} 읽기 루프 예외:\n{traceback.format_exc()}", file=sys.stderr, flush=True)
        finally:
            self.close("ended", graceful=False)

    def _timer(self):
        """ping 을 `PING_SEC` 마다 보내고 `DEAD_SEC` 동안 아무것도 못 받으면 닫는다. 바퀴마다 기한이 지난 손님 스트림도 끊는다
        (`sweep` — 앞 ping 이 막혀 있어도 돈다).

        ping 은 따로 띄운 스레드가 보낸다 — 보내기 잠금을 남이 쥐었거나 콘솔이 안 읽어 보내기가 막혀도 이 타이머는 계속
        돌아 죽은 연결을 닫는다. 앞 ping 이 `DEAD_SEC` 넘게 안 나갔으면 받는 것이 있어도 죽은 연결로 본다(보낼 수 없는
        연결은 응답도 못 나른다)."""
        last_ping = time.monotonic()
        pinging = None                      # (보내는 스레드, 띄운 시각) — 아직 안 끝난 ping
        while not self._end.wait(min(5.0, relayproto.PING_SEC, relayproto.DEAD_SEC / 3)):
            now = time.monotonic()
            if now - self.chan.last_rx > relayproto.DEAD_SEC:
                self.close("dead", graceful=False)
                return
            self.sweep(time.time())
            if pinging is not None:
                if pinging[0].is_alive():
                    if now - pinging[1] > relayproto.DEAD_SEC:
                        self.close("ping_stuck", graceful=False)
                        return
                    continue
                pinging = None
            if now - last_ping >= relayproto.PING_SEC:
                last_ping = now
                t = threading.Thread(target=self._ping, daemon=True)
                t.start()
                pinging = (t, now)

    def _ping(self):
        try:
            self.chan.ping()
        except relayproto.Closed:
            self.close("ping_failed", graceful=False)

    def _protocol_violation(self, msg):
        self.chan.close(1002, msg)
        raise relayproto.Closed(1002, msg)

    def _dispatch(self, kind, sid, payload):
        if kind in (relayproto.REQ, relayproto.REQ_BODY, relayproto.REQ_END):
            self._protocol_violation("서버 → 콘솔 종류가 거꾸로 왔다")
        with self._lk:
            s = self.streams.get(sid)
        if s is None:                      # 이미 놓은 스트림의 늦은 프레임
            return
        if kind == relayproto.K_WINDOW:
            if len(payload) != 4:
                self._protocol_violation("WINDOW 내용이 4바이트가 아니다")
            s.credit.give(struct.unpack(">I", payload)[0])
        elif kind == relayproto.CANCEL:
            why = "console"
            try:
                got = json.loads(payload.decode("utf-8")).get("why")
                if isinstance(got, str) and got:
                    why = got[:40]
            except (ValueError, AttributeError):
                pass
            s._end(("cancel", why))
        elif kind == relayproto.RESP_HEAD:
            head = _parse_head(payload)
            if s.head_seen or head is None:
                s.cancel("bad_head")
                return
            s.head_seen = True
            s.q.put(("head", head))
        elif kind == relayproto.RESP_BODY:
            if not s.head_seen or not s._take_unread(len(payload)):
                s.cancel("bad_body")
                return
            s.q.put(("body", payload))
        elif kind == relayproto.RESP_END:
            if not s.head_seen:
                s.cancel("bad_end")
                return
            s.q.put(("end", None))


def _parse_head(payload):
    """`RESP_HEAD` JSON → `{"status", "reason", "headers"}`, 꼴이 틀리면 None."""
    try:
        d = json.loads(payload.decode("utf-8"))
        status, reason, headers = d["status"], d.get("reason", ""), d["headers"]
    except (ValueError, KeyError, AttributeError, UnicodeDecodeError, TypeError):
        return None
    if isinstance(status, bool) or not isinstance(status, int) or not 100 <= status <= 599 or not isinstance(reason, str):
        return None
    if not isinstance(headers, list) or not all(
            isinstance(h, list) and len(h) == 2 and all(isinstance(x, str) for x in h) for h in headers):
        return None
    return {"status": status, "reason": reason, "headers": headers}


class Hub:
    """사람 하나에 연결 하나."""

    def __init__(self):
        self._lock = threading.Lock()
        self._links = {}

    def claim(self, user_id, token_id, label, chan, *, login, prefix, conn_id, key, direct=""):
        """연결을 쥔다 — 같은 토큰의 옛 연결은 닫고 바꾸며, 다른 토큰이 살아 있으면 `Taken(이름표)`."""
        link = Link(user_id, token_id, label, chan, login=login, prefix=prefix, conn_id=conn_id, key=key, direct=direct)
        with self._lock:
            old = self._links.get(user_id)
            if old is not None and not old.closed and old.token_id != token_id:
                raise Taken(old.label)
            self._links[user_id] = link
        if old is not None:
            old.close("replaced")
        return link

    def get(self, user_id):
        with self._lock:
            link = self._links.get(user_id)
        # 101 전 연결은 아직 내지 않는다 — 문지기가 그 소켓에 REQ 를 쓰면 콘솔이 읽는 응답 머리가 깨진다
        return link if link is not None and link.upgraded and not link.closed else None

    def held(self, user_id):
        """그 사람의 산 연결 — 101 전 연결까지. 훅이 닫을 연결을 찾을 때 쓴다(101 을 쓰는 사이 바뀐 허용도 놓치지 않게)."""
        with self._lock:
            link = self._links.get(user_id)
        return link if link is not None and not link.closed else None

    def direct_of(self, login):
        """그 아이디(소문자)의 산 연결(101 을 다 쓴, 닫히지 않은)이 알린 직접 주소 — 연결이 없으면 None."""
        with self._lock:
            for link in self._links.values():
                if link.login.lower() == login and link.upgraded and not link.closed:
                    return link.direct
        return None

    def info(self, user_id):
        link = self.get(user_id)
        return {"label": link.label, "since": link.since} if link else None

    def cancel_where(self, pred, why):
        """모든 연결에서 `pred(스트림)` 이 참인 산 스트림을 끊는다(연결은 둔다)."""
        with self._lock:
            links = list(self._links.values())
        for l in links:
            l.cancel_where(pred, why)

    def close_user(self, user_id, why):
        with self._lock:
            link = self._links.get(user_id)
        if link is not None:
            link.close(why)

    def close_token(self, token_id, why):
        with self._lock:
            hit = [l for l in self._links.values() if l.token_id == token_id]
        for l in hit:
            l.close(why)

    def close_all(self, why):
        with self._lock:
            hit = list(self._links.values())
        for l in hit:
            l.close(why)

    def _drop(self, link):
        with self._lock:
            if self._links.get(link.user_id) is link:
                del self._links[link.user_id]


HUB = Hub()


def direct_url(login):
    """그 아이디의 콘솔이 연결 때 알린 직접 주소 — 산 연결이 없으면 None, 안 알렸거나 꼴이 틀렸으면 `""`."""
    return HUB.direct_of(login)


def reset_for_tests():
    """시험 사이에 허브와 스위치 캐시를 비운다."""
    HUB.close_all("reset")
    with HUB._lock:
        HUB._links.clear()
    _invalidate_enabled()
    relayticket.BOOK.reset_for_tests()


# ── 로그 ──────────────────────────────────────────────────────────────

_log_lock = threading.Lock()


def log_path():
    """`relay.log` — 서버 상태 디렉터리(DB 곁)."""
    return os.path.join(os.path.dirname(tracker.DB_PATH), "relay.log")


def log_line(login, kind, detail=""):
    """한 줄을 덧붙인다 — `<시각> <아이디> <종류> <내용>`. 쓰지 못해도 요청을 막지 않는다(stderr 한 줄)."""
    clean = " ".join(str(detail).split())
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {login} {kind} {clean}".rstrip() + "\n"
    try:
        with _log_lock, open(log_path(), "a", encoding="utf-8") as f:
            f.write(line)
    except OSError as e:
        print(f"[relay] relay.log 를 쓰지 못했다: {e}", file=sys.stderr, flush=True)


# ── 허용 ──────────────────────────────────────────────────────────────

def grant_of(conn, user_id):
    """그 사람이 허용한 토큰 id, 없으면 None."""
    r = conn.execute("SELECT token_id FROM relay_grant WHERE user_id=?", (user_id,)).fetchone()
    return r["token_id"] if r is not None else None


def grant(conn, user_id, token_id):
    """`user_id` 의 살아 있는 토큰 `token_id` 로 허용 행을 쓴다 → 행이 바뀌었나. 남의 토큰·폐기된 토큰·없는 토큰은
    `ValueError`. 다른 토큰으로 바뀌면 옛 토큰의 산 연결을 닫는다(커밋 뒤)."""
    with db.tx(conn):
        tok = conn.execute("SELECT t.label, t.scope, u.github_login AS login FROM conn_token t JOIN user u ON u.id=t.user_id"
                           " WHERE t.id=? AND t.user_id=? AND t.revoked_at=''", (token_id, user_id)).fetchone()
        if tok is None:
            raise ValueError(f"허용할 수 있는 내 토큰이 아니다: {token_id}")
        if tok["scope"] == conntoken.ASK:
            raise ValueError(f"요청 토큰은 「도메인으로 열기」를 허용할 수 없다: {token_id}")
        before = grant_of(conn, user_id)
        changed = before != token_id
        if changed:
            conn.execute("INSERT OR REPLACE INTO relay_grant(user_id, token_id, granted_at) VALUES (?, ?, ?)",
                         (user_id, token_id, tracker._now()))
    if changed:
        relayticket.BOOK.drop_user(user_id)
        live = HUB.held(user_id)
        if live is not None and live.token_id != token_id:
            live.close("grant_changed")
    log_line(tok["login"], "grant", tok["label"])
    return changed


def revoke_grant(conn, user_id):
    """허용 행을 지우고 산 연결을 닫는다 → 지울 행이 있었나."""
    with db.tx(conn):
        row = conn.execute("SELECT r.token_id, t.label, u.github_login AS login FROM relay_grant r"
                           " LEFT JOIN conn_token t ON t.id=r.token_id LEFT JOIN user u ON u.id=r.user_id"
                           " WHERE r.user_id=?", (user_id,)).fetchone()
        if row is not None:
            conn.execute("DELETE FROM relay_grant WHERE user_id=?", (user_id,))
    if row is None:
        return False
    relayticket.BOOK.drop_user(user_id)
    HUB.close_user(user_id, "revoked")
    log_line(row["login"] or str(user_id), "revoke", row["label"] or "")
    return True


# ── 훅 ────────────────────────────────────────────────────────────────

def _delete_grants(where, arg):
    """`where=arg` 인 허용 행을 지우고 지운 행의 사람 id 목록을 돌려준다(표를 죽일 사람)."""
    conn = db.connect()
    try:
        with db.tx(conn):
            users = [r["user_id"] for r in conn.execute(
                f"SELECT user_id FROM relay_grant WHERE {where}=?", (arg,))]
            conn.execute(f"DELETE FROM relay_grant WHERE {where}=?", (arg,))
        return users
    finally:
        conn.close()


def on_token_revoked(token_id):
    """연결 토큰 `token_id` 가 폐기됐다 — 그 토큰의 허용 행을 지우고 연결을 닫는다."""
    for uid in _delete_grants("token_id", token_id):
        relayticket.BOOK.drop_user(uid)
    HUB.close_token(token_id, "revoked")


def on_person_off(user_id):
    """사람 `user_id` 가 꺼졌다 — 허용 행을 지우고 연결을 닫는다. 그 사람이 낸·받은 공유를 지우고, 그 사람이 주인이거나 보는
    사람인 표와 그 사람이 남의 콘솔에 열어 둔 요청을 끊는다.

    행을 못 지워도(DB 오류) 나머지는 다 하고 나서 예외를 올린다 — 허용 행을 못 지웠다고 공유까지 남기면 사람을 다시 켰을 때 기한
    안의 공유가 되살고, 메모리 쪽(표·스트림·연결)은 행과 상관없이 끊는다."""
    ids = []
    try:
        try:
            _delete_grants("user_id", user_id)
        finally:
            ids = _drop_shares_of(user_id)
    finally:
        relayticket.BOOK.drop_person(user_id)
        HUB.cancel_where(lambda s: s.share and s.viewer_id == user_id, "person_off")
        kill_shares(ids)
        HUB.close_user(user_id, "person_off")


def _drop_shares_of(user_id):
    conn = db.connect()
    try:
        return share.drop_person(conn, user_id)
    finally:
        conn.close()


def on_logout(user_id, sess=""):
    """사람 `user_id` 의 로그인 세션 `sess`(`login_session.id_hash`)가 로그아웃했다 — 허용 행과 연결은 두고 **그 세션의** 표와 산
    스트림만 끊는다(`CANCEL logout`, 남의 콘솔을 손님으로 보던 것 포함). 같은 사람의 다른 브라우저와 그 콘솔의 손님은 산다."""
    if not sess:                      # 세션 없는 스트림(빈 값)을 쓸어 담지 않는다
        return
    relayticket.BOOK.drop_session(sess)
    HUB.cancel_where(lambda s: s.sess == sess, "logout")


def kill_shares(ids):
    """그 공유들의 표를 버리고 열린 손님 요청을 끊는다 — 행을 지운 트랜잭션을 커밋한 **뒤에** 부른다(차례는 모듈 머리 주석)."""
    ids = {i for i in ids if i}
    if ids:
        relayticket.BOOK.drop_shares(ids)
        HUB.cancel_where(lambda s: s.share in ids, "share_off")


def start_share(conn, owner_id, **fields):
    """주인이 공유 하나를 켠다(`share.add` 의 칸 그대로, 꼴 밖이면 `share.Bad`) → 새 행. 같은 받는 사람의 옛 공유를 바꾼 것이면 커밋
    뒤에 옛 공유의 표와 열린 요청을 끊는다 — 안 끊으면 쓰기를 보기로 낮춰도 옛 쓰기 표가 남는다. `end_share` 처럼 `db.tx` 를 스스로 연다."""
    with db.tx(conn):
        row = share.add(conn, owner_id, now=time.time(), **fields)
    kill_shares(row["replaced"])
    log_line(row["owner_login"], "share", f"{row['kind']} {row['name']}")
    return row


def end_share(conn, owner_id, share_id):
    """주인이 공유 하나를 끈다 → 끌 것이 있었나(남의 것·없는 번호는 False). 커밋 뒤에 그 공유의 표와 열린 요청이 끊긴다.
    `db.tx` 를 스스로 연다 — 바깥 트랜잭션 안에서 부르면 `RuntimeError`(커밋 전에 끊으면 그 틈에 산 행을 읽고 다시 열린다)."""
    with db.tx(conn):
        row = share.remove(conn, owner_id, share_id)
    if row is None:
        return False
    kill_shares([row["id"]])
    log_line(row["owner_login"], "share-off", row["name"])
    return True


def on_setting_saved(key):
    """서버 설정 `key` 가 저장됐다 — 스위치가 꺼졌으면 산 연결을 모두 닫는다."""
    if key != ENABLED_KEY:
        return
    _invalidate_enabled()
    if not enabled(fresh=True):
        relayticket.BOOK.drop_all()
        HUB.close_all("off")


# ── 연결 받기 ─────────────────────────────────────────────────────────

class _Deny(Exception):
    def __init__(self, code, error, message, **extra):
        super().__init__(message)
        self.code, self.error, self.message, self.extra = code, error, message, extra


def _bearer(headers):
    scheme, _, rest = (headers.get("Authorization") or "").strip().partition(" ")
    return rest.strip() if scheme.lower() == "bearer" else ""


def _handshake_fields(headers):
    """웹소켓 핸드셰이크 머리 검사 → `(Sec-WebSocket-Key, 콘솔 난수)`. 틀리면 400 `bad_request`."""
    def bad(msg):
        return _Deny(400, "bad_request", msg)
    if "websocket" not in (headers.get("Upgrade") or "").lower():
        raise bad("Upgrade: websocket 이 아니다")
    if "upgrade" not in (headers.get("Connection") or "").lower():
        raise bad("Connection: Upgrade 가 아니다")
    if (headers.get("Sec-WebSocket-Version") or "").strip() != "13":
        raise bad("Sec-WebSocket-Version 은 13 이어야 한다")
    key = (headers.get("Sec-WebSocket-Key") or "").strip()
    try:
        ok = len(base64.b64decode(key, validate=True)) == 16
    except (binascii.Error, ValueError):
        ok = False
    if not ok:
        raise bad("Sec-WebSocket-Key 꼴이 틀리다")
    nonce = (headers.get("X-Watchdog-Relay-Nonce") or "").strip()
    if not _NONCE_RE.match(nonce):
        raise bad("X-Watchdog-Relay-Nonce 는 16진 32자여야 한다")
    return key, nonce


def _admit(req):
    """연결을 받을지 가른다 → `(who, ws_key, console_nonce)`. 못 받으면 `_Deny`. 차례는 모듈 머리 주석."""
    try:
        conn = db.connect()
    except Exception:  # noqa: BLE001 — DB 를 못 열면 스위치처럼 닫힌 쪽
        conn = None
    try:
        if not enabled(conn):
            raise _Deny(403, "relay_off", "팀 서버의 「도메인으로 열기」 스위치가 꺼져 있다")
        who = conntoken.lookup(conn, _bearer(req.headers))
        if who is None:
            raise _Deny(401, "unauthorized", "연결 토큰이 없거나 폐기됐다")
        conntoken.touch(conn, who["id"], req.headers.get(version_gate.HEADER) or "")
        if who["scope"] == conntoken.ASK or grant_of(conn, who["user_id"]) != who["id"]:      # 요청 토큰은 허용 행이 있어도 안 받는다
            raise _Deny(403, "relay_not_allowed", "포털에서 이 PC 의 「도메인으로 열기」를 허용하지 않았다",
                        portal=conf.public_url() + "/token")
        hit = version_gate.check(req.headers, app.version_pair(), settings.get(conn, "team.version_lag"))
        if hit:
            body = dict(hit[1])
            raise _Deny(hit[0], body.pop("error"), body.pop("message"), **body)
        ws_key, console_nonce = _handshake_fields(req.headers)
        return who, ws_key, console_nonce
    finally:
        if conn is not None:
            conn.close()


def _deny(handler, code, error, message, **extra):
    handler._send(app.error_response(code, error, message, **extra))


def _write_101(handler, ws_key, conn_id, server_nonce, login, prefix, lan=""):
    """101 응답 — `lan`(서버의 사내 주소)이 있을 때만 `X-Watchdog-Relay-Lan` 줄을 싣는다."""
    lan_line = f"{relayproto.H_LAN}: {lan}\r\n" if lan else ""
    head = (f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {relayproto.ws_accept(ws_key)}\r\n"
            f"X-Watchdog-Relay-Conn: {conn_id}\r\nX-Watchdog-Relay-Nonce: {server_nonce}\r\n"
            f"X-Watchdog-Relay-Login: {login}\r\nX-Watchdog-Relay-Prefix: {prefix}\r\n{lan_line}"
            f"{app.VERSION_HEADER}: {app.version()}\r\n\r\n")
    handler.wfile.write(head.encode("utf-8"))


def _still_valid(link):
    """`claim` 과 훅 사이 경합을 닫는다 — 스위치와 허용을 캐시 없이 다시 읽는다."""
    try:
        conn = db.connect()
        try:
            return enabled(conn, fresh=True) and grant_of(conn, link.user_id) == link.token_id
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return False


def connect(handler, req):
    """`GET /relay/v1/connect` — raw 행."""
    try:
        who, ws_key, console_nonce = _admit(req)
    except _Deny as d:
        return _deny(handler, d.code, d.error, d.message, **d.extra)
    except Exception:  # noqa: BLE001 — 연결을 응답 없이 끊지 않는다
        print(f"[relay] connect 예외:\n{traceback.format_exc()}", file=sys.stderr, flush=True)
        return _deny(handler, 503, "unavailable", "서버 안에서 뜻밖의 오류가 났다 — 잠시 뒤 다시")
    conn_id, server_nonce = relayproto.nonce_hex(8), relayproto.nonce_hex(16)
    prefix = conf.base_path() + "/c/" + who["login"].lower()
    lan = conf.lan_url()                         # 꼴은 `app.start_problem` 이 띄우기 전에 쟀다
    direct = relayproto.clean_base(req.headers.get(relayproto.H_DIRECT))   # 꼴이 틀리면 빈 값 — 연결은 그대로 받는다
    chan = relayproto.Channel(handler.connection, client=False)
    try:
        link = HUB.claim(who["user_id"], who["id"], who["label"], chan, login=who["login"], prefix=prefix,
                         conn_id=conn_id,
                         key=relayproto.conn_key(who["token_hash"], conn_id, server_nonce, console_nonce),
                         direct=direct)
    except Taken as t:
        return _deny(handler, 409, "relay_taken", f"다른 PC({t.label})가 도메인 주소를 쓰고 있다", label=t.label)
    handler.close_connection = True              # 이 소켓은 이제 웹소켓이다 — 요청 반복 루프로 돌아가지 않는다
    # 101 을 쓰기 전에 닫혔으면(claim 과 훅의 경합, 같은 토큰의 새 연결) close 프레임이 아니라 HTTP 거절로 답한다 — 콘솔은
    # 101 을 받기 전에는 HTTP 응답 머리만 읽는다. `close` 는 101 전 연결에 프레임을 쓰지 않는다.
    if not _still_valid(link):
        link.close("revoked")
    if link.closed:
        return _refuse_before_101(handler, req)
    try:
        _write_101(handler, ws_key, conn_id, server_nonce, who["login"], prefix, lan)   # 자리 인자 — 시험이 `*a` 로 감싼다
    except OSError:
        link.close("handshake_failed", graceful=False)
        return None
    if not link.mark_upgraded():                 # 101 을 쓰는 사이 닫혔다 — 프레임 없이 끊는다(101 뒤 깨끗한 끊김)
        link._shutdown_socket()
        return None
    link.run()
    return None


def _refuse_before_101(handler, req):
    """101 을 쓰기 전에 닫힌 연결의 HTTP 거절. 까닭은 문을 다시 재어 고른다(스위치·토큰·허용이 바뀌었으면 그 응답 — 콘솔이
    그 코드로 다시 걸 간격을 정한다). 막는 것이 없으면(같은 토큰의 새 연결이 자리를 바꿨다) 503."""
    try:
        _admit(req)
    except _Deny as d:
        return _deny(handler, d.code, d.error, d.message, **d.extra)
    except Exception:  # noqa: BLE001 — 아래 503 으로
        pass
    return _deny(handler, 503, "unavailable", "연결을 받는 사이 닫혔다 — 잠시 뒤 다시")


# ── 문지기와 넘기기 `/c/<아이디>/…` ───────────────────────────────────

# 로그인 없이 내는 공개 아이콘(설치형 앱 manifest 가 가리킨다) — 콘솔 `console.ASSET_STATIC` 의 `console-icon*` 와 같은 집합·같은
# Content-Type 이다(서버는 콘솔 모듈을 싣지 못해 따로 적고, `tests/test_server_relay.py` 가 같음을 잰다).
ICON_TYPES = {
    "console-icon.svg": "image/svg+xml",
    "console-icon-192.png": "image/png",
    "console-icon-512.png": "image/png",
    "console-icon-team.svg": "image/svg+xml",
    "console-icon-team-192.png": "image/png",
    "console-icon-team-512.png": "image/png",
}
ICON_NAMES = tuple(ICON_TYPES)
NO_LINK_MESSAGE = "이 콘솔은 지금 팀 서버에 이어져 있지 않다 — 그 PC 의 관제소 설정에서 「도메인으로 열기」가 켜져 이어졌는지 확인한다"
GUEST_NO_LINK = "보여 주는 사람의 PC 가 이어져 있지 않다 — 잠시 뒤 다시 연다"      # 손님에게는 주인 PC 의 설정을 말하지 않는다
GUEST_ENDS = ("share_off", "expired", "person_off", "logout")   # 서버가 손님 스트림을 끊은 까닭 — 답은 모두 같은 404
BODY_STALL_SEC = 30          # 요청 본문을 보내다 콘솔이 창을 안 열어 주는 한도
BODY_IDLE_SEC = 30           # 브라우저가 요청 본문을 보내다 멈춘 한도(읽기 한 번마다) — 없으면 멈춘 브라우저가 문지기
                             # 스레드와 스트림 자리를 영영 쥔다. 전체 한도가 아니라 멈춤 한도라 느린 망의 큰 올리기는 끊지 않는다
_IDLE_POLL_SEC = 1.0         # 큐를 기다리는 사이 브라우저가 떠났는지 보는 주기
TICKET_RECHECK_SEC = 60      # 표 갈래가 표 세션이 아직 산 줄 다시 보는 주기(이슈 #20059)


def fetch_ok(method, headers, prefix, base):
    """같은 출처 판정(설계 3.6) — 브라우저가 보내는 `Sec-Fetch-*` 와 `Referer` 로 다른 사이트가 시킨 요청을 거른다.

    `none`(주소창·북마크)은 통과, `cross-site`·`same-site` 는 최상위 이동(`GET`+`navigate`)만, `same-origin` 은 `Referer` 가
    이 사람 접두 아래이거나 포털(접두 `/c/` 밖)일 때만. `Sec-Fetch-Site` 가 없으면 거절한다.

    `Referer` 가 아예 없는 `same-origin` 은 화면을 통째로 여는 `GET`(`navigate`+`document`)만 받는다 — 주소창으로 연 화면이
    `pushState` 등으로 주소 기록을 바꾸면 크롬이 「뒤로」 요청을 그렇게 보낸다(이슈 #20062). `iframe` 도 `navigate` 라
    `Sec-Fetch-Dest` 까지 봐야 같은 출처의 다른 앱이 틀에 띄워 읽는 길이 안 열린다."""
    site = (headers.get("Sec-Fetch-Site") or "").strip().lower()
    if site == "none":
        return True
    if site in ("cross-site", "same-site"):
        return method == "GET" and (headers.get("Sec-Fetch-Mode") or "").strip().lower() == "navigate"
    if site != "same-origin":
        return False
    referer = (headers.get("Referer") or "").strip()
    if not referer:
        return (method == "GET" and (headers.get("Sec-Fetch-Mode") or "").strip().lower() == "navigate"
                and (headers.get("Sec-Fetch-Dest") or "").strip().lower() == "document")
    path = urllib.parse.urlsplit(referer).path
    if path == prefix or path.startswith(prefix + "/"):
        return True
    return path.startswith(base + "/") and not path.startswith(base + "/c/")


class _Out:
    """응답을 쓰기 시작했나 — 시작한 뒤에는 오류 응답을 덧쓰지 못한다."""
    started = False


def _text(code, message, headers=()):
    return app.Response(code, (message + "\n").encode("utf-8"), headers=tuple(headers))


def _not_found():
    """남의 아이디와 없는 아이디가 같은 본문이다 — 누가 있는지 새지 않게."""
    return _text(404, "없는 경로다")


def _asset_path(name):
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", name)


def _icon_response(name):
    try:
        with open(_asset_path(name), "rb") as f:
            data = f.read()
    except OSError:
        return _not_found()
    return app.Response(200, data, ICON_TYPES[name], (("Cache-Control", "public, max-age=86400"),))


def _header_ok(k, v):
    """콘솔이 낸 머리를 그대로 쓰기 전 마지막 점검 — 줄 바꿈이 든 값(머리 주입)·latin-1 밖 글자·빈 이름은 버린다."""
    if not k or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", k):
        return False
    if "\r" in v or "\n" in v:
        return False
    try:
        v.encode("latin-1")
    except UnicodeEncodeError:
        return False
    return True


def _browser_gone(handler):
    """브라우저가 연결을 닫았나(읽을 것이 있는데 EOF) — 쓰지 않는 사이에도 떠남을 안다."""
    # select.select 는 fd >= 1024 에서 ValueError 를 던져 거짓 「떠남」이 되므로 poll 을 쓴다.
    try:
        conn = handler.connection
        poller = select.poll()
        poller.register(conn.fileno(), select.POLLIN)
        return bool(poller.poll(0)) and conn.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


def _next_item(handler, stream, pre, deadline):
    """스트림 큐의 다음 항목. `deadline`(monotonic)이 지나면 None, 기다리는 사이 브라우저가 떠나면 `("gone", None)`."""
    while True:
        if pre:
            return pre.pop(0)
        left = None if deadline is None else deadline - time.monotonic()
        if left is not None and left <= 0:
            return None
        try:
            return stream.get(timeout=_IDLE_POLL_SEC if left is None else min(_IDLE_POLL_SEC, left))
        except queue.Empty:
            if _browser_gone(handler):
                return ("gone", None)


def _content_length(headers):
    """`Content-Length` → 정수, 없으면 None, 꼴이 틀리면 -1. 받지 않을 만큼 긴 값은 앞 13자리만 읽는다 — 크기 판정(12자리)은 같고,
    수천 자리에서 `int` 가 던지지 않는다."""
    raw = headers.get("Content-Length")
    if raw is None:
        return None
    raw = raw.strip()
    return int(raw.lstrip("0")[:13] or "0") if raw.isascii() and raw.isdigit() else -1


def _first_segment(tail):
    seg = tail.split("?", 1)[0].split("/")
    return "/" + seg[1] if len(seg) > 1 and seg[1] else "/"


def gate(handler, req):
    """`GET`·`POST` `/c/` — raw 행. 문지기 차례는 모듈 머리 주석. 예상 밖 예외는 503 으로 답한다(`_dispatch` 는 raw 행을
    감싸지 않아 던지면 소켓이 응답 없이 끊긴다 — 콘솔이 「못 닿음」으로 오인한다)."""
    out = _Out()
    handler.close_connection = True
    try:
        _gate(handler, req, out)
    except OSError:                       # 브라우저가 이미 떠났다
        pass
    except Exception:  # noqa: BLE001
        print(f"[relay] gate 예외:\n{traceback.format_exc()}", file=sys.stderr, flush=True)
        if not out.started:
            try:
                handler._send(_text(503, "서버 안에서 뜻밖의 오류가 났다 — 잠시 뒤 다시"))
            except OSError:
                pass


def _fetch_note(headers):
    """⑥ 거절 줄의 까닭 — 판정이 읽은 `Sec-Fetch-*` 세 값과 `Referer` 가 있었나(주소는 남기지 않는다)."""
    def h(k):
        return (headers.get(k) or "-").strip().lower() or "-"
    ref = "ref" if (headers.get("Referer") or "").strip() else "noref"
    return f"site={h('Sec-Fetch-Site')} mode={h('Sec-Fetch-Mode')} dest={h('Sec-Fetch-Dest')} {ref}"


def _deny_log(login, method, tail, code, why):
    """문지기가 콘솔에 넘기지 않고 돌려보낸 요청 한 줄(이슈 #20064) — `deny <방법> <첫 칸> <코드> <까닭>`. 거절이 기록에 없으면
    사외 길에서 무엇이 막혔는지 콘솔 기록(닿은 요청만 남는다)으로는 가를 수 없다. 로그인 전 차례(①~⑤)는 남기지 않는다."""
    log_line(login, "deny", f"{method} {_first_segment(tail)} {code} {why}")


def _gate(handler, req, out):
    method = req.method
    if not enabled():                                                  # ① 스위치 꺼짐(아이콘보다 먼저 — B5)
        return handler._send(app.error_response(404, "reserved", "아직 열지 않은 자리다"))
    query = urllib.parse.urlsplit(handler.path).query
    rest = req.path[len("/c/"):]
    idseg, _, after = rest.partition("/")
    tail = "/" + after                                                 # 접두를 뗀 앱 경로(빈 값이면 `/`)
    if not idseg:
        return handler._send(_not_found())
    if method == "GET" and tail.startswith("/assets/") and tail[len("/assets/"):] in ICON_TYPES:   # ② 공개 아이콘
        return handler._send(_icon_response(tail[len("/assets/"):]))
    if idseg != idseg.lower() and people.LOGIN_RE.fullmatch(idseg):    # ③ 아이디는 소문자 — 로그인 전에도 같은 응답
        lower = "/c/" + idseg.lower() + rest[len(idseg):] + ("?" + query if query else "")
        return handler._send(app.Response(308, b"", headers=(("Location", lower),)))
    split = relayproto.split_ticket(tail)
    if split is not None:                                              # 표 갈래 — ④ 로그인·⑥ 같은 출처를 보지 않는다
        return _gate_ticket(handler, out, method, idseg, split[0], split[1], query)
    ident = webauth.session_ident(handler.headers)                     # ④ 로그인 — 세션 해시까지 한 번에 읽는다
    if ident is None:
        nxt = urllib.parse.quote(req.path + ("?" + query if query else ""), safe="")
        return handler._send(app.Response(302, b"", headers=(("Location", "/login?next=" + nxt),)))
    user_id, login, sess = ident
    if login.lower() != idseg:                                         # ⑤ 남의 아이디·없는 아이디(같은 404) — 공유받은 미리보기의
        # 최상위 이동만 손님의 표로 간다. 격리 문서를 여는 `GET` 뿐이라 같은 출처를 안 봐도 남이 시킨 쓰기가 되지 않는다
        t = _ticket_for(ident, idseg, tail, time.time()) if _top_document(method, handler.headers) else None
        return handler._send(_not_found() if t is None else _ticket_redirect(idseg, t.value, tail, query))
    prefix = handler.base + "/c/" + idseg
    if not fetch_ok(method, handler.headers, prefix, handler.base):    # ⑥ 같은 출처
        _deny_log(idseg, method, tail, 403, _fetch_note(handler.headers))
        return handler._send(_text(403, "다른 사이트가 시킨 요청이라 받지 않는다"))
    if method == "GET" and _navigate(handler.headers) and relayproto.isolated_prefix(tail) is not None:
        t = _ticket_for(ident, idseg, tail, time.time())               # 격리 경로로의 이동 — 쿠키 대신 표 주소로 돌려보낸다
        return handler._send(_not_found() if t is None else _ticket_redirect(idseg, t.value, tail, query))
    return _pass(handler, out, idseg, user_id, method, tail + ("?" + query if query else ""), _first_segment(tail),
                 who=Who(sess, user_id))


def _ticket_for(ident, idseg, path, now):
    """로그인한 사람에게 낼 표 — 주인이면 주인의 표, 남이면 산 공유의 손님 표, 아니면 None. `path` 는 질의를 뗀 앱 경로고, 격리
    경로가 아니거나 앞부분 밖으로 새면 누구에게도 안 낸다."""
    iso = relayproto.isolated_prefix(path)
    if iso is None or not relayproto.under_prefix(path, iso):
        return None
    user_id, login, sess = ident
    if login.lower() == idseg:
        return relayticket.BOOK.issue(sess, user_id, login, iso, now, viewer_id=user_id)
    if not iso.startswith("/show/"):
        return None
    row = share.for_viewer(idseg, iso[len("/show/"):-1], user_id, now)
    return None if row is None else guest_ticket(row, iso, sess, now, viewer_id=user_id)


def guest_ticket(row, prefix, sess, now, *, viewer_id=0, anon=False):
    """공유 행(`share.for_viewer`·`by_link`)의 손님 표. 콘솔 주인 칸은 행의 주인이고, 로그인 없는 링크(`anon`)는 행이 무엇이든
    못 쓴다."""
    return relayticket.BOOK.issue(sess, row["owner_id"], row["owner_login"], prefix, now, viewer_id=viewer_id,
                                  share=row["id"], write=bool(row["can_write"]) and not anon, anon=anon,
                                  until=row["expires"])


def _navigate(headers):
    return (headers.get("Sec-Fetch-Mode") or "").strip().lower() == "navigate"


def _top_document(method, headers):
    """최상위 문서 이동인가 — 표 주소를 주소창·새 탭에 연 것."""
    return (method == "GET" and _navigate(headers)
            and (headers.get("Sec-Fetch-Dest") or "").strip().lower() == "document")


def _ticket_redirect(idseg, value, rest, query):
    """표 주소 `/c/<아이디>/~<표><나머지>[?질의]` 로 302 — 본문 없음, 캐시 안 함(접두는 `Handler.send_header` 가 붙인다)."""
    loc = "/c/" + idseg + "/~" + value + rest + ("?" + query if query else "")
    return app.Response(302, b"", headers=(("Location", loc), ("Cache-Control", "no-store")))


def ticket_check(idseg, value, rest, method, now, on_stale=None):
    """표 주소 요청의 검사 — 문지기와 사전 요청(OPTIONS)이 함께 쓴다. 통과면 `(표, 나머지 경로)`, 아니면 거절 `app.Response`.

    차례(먼저 걸린 것이 답): 표가 없거나 낡았거나 다른 아이디의 표 → `on_stale(나머지)` 가 있으면 그 답, 없으면 404 →
    `TICKET_RECHECK_SEC` 가 지났으면(손님 표는 첫 요청부터) 표 세션이 산 줄 다시 보고 죽었으면 로그아웃과 같이 그 세션의 표와 열린
    요청을(`on_logout`), 공유가 죽었으면 그 공유의 표와 열린 요청을 끊고(`kill_shares`) 404. DB 오류는 공유면 죽은 것으로 보고
    끊고, 세션이면 표만 버린다(산 주인의 열린 요청을 끊지 않는다) → 나머지가 표의 앞부분 밖 404 → `GET` 이 아니고 `/show/` 앞부분의 `POST` 도 아니면 405 → 보기만 허용된 손님의 `POST` 면 403(`_may_post`). `method` 는 사전
    요청이면 그 요청이 물은 메서드다."""
    t = relayticket.BOOK.get(value, now)
    if t is None or t.login.lower() != idseg:
        return on_stale(rest) if on_stale is not None else _not_found()
    if now - t.checked > TICKET_RECHECK_SEC:
        live = t.anon or webauth.session_alive(t.sess)
        if not live:
            if live is None:                # DB 오류 — 새 요청만 막는다. 산 세션일 수 있어 열린 요청은 둔다
                relayticket.BOOK.drop_session(t.sess)
            else:
                on_logout(t.viewer_id, t.sess)
            return _not_found()
        if t.share and not share.alive(t.share, now):
            kill_shares([t.share])
            return _not_found()
        t.checked = now
    if not relayproto.under_prefix(rest, t.prefix):
        return _not_found()
    if not (method == "GET" or (method == "POST" and t.prefix.startswith("/show/"))):
        allow = "GET, POST" if t.prefix.startswith("/show/") else "GET"
        return _text(405, "이 주소가 받지 않는 메서드다", (("Allow", allow),))
    if method == "POST" and not _may_post(t, rest):
        return _text(403, "보기만 허용된 공유다")
    return t, rest


def _may_post(t, rest):
    """그 표로 이 경로에 `POST` 할 수 있나 — `/show/` 앞부분이고, 쓰기가 허용됐거나 대리의 쿠키 상태 끝점이다(글자 그대로)."""
    return t.prefix.startswith("/show/") and (t.write or rest == t.prefix + relayproto.STATE_SUB)


def _gate_ticket(handler, out, method, idseg, value, rest, query):
    """표 갈래 — `ticket_check` 를 지나면 최상위 문서만 쿠키 세션을 대조하고 보통 길과 같은 차례로 넘긴다."""
    headers = handler.headers
    top = _top_document(method, headers)
    now = time.time()

    def reissue(path):                    # 쓸 수 없는 표 — 로그인한 주인·공유받은 손님의 최상위 문서만 새 표를 받는다
        ident = webauth.session_ident(headers) if top else None
        new = None if ident is None else _ticket_for(ident, idseg, path, now)
        return _not_found() if new is None else _ticket_redirect(idseg, new.value, path, query)

    got = ticket_check(idseg, value, rest, method, now, on_stale=reissue)
    if isinstance(got, app.Response):
        return handler._send(got)
    t, rest = got
    if not t.anon and (headers.get("Sec-Fetch-Dest") or "").strip().lower() in ("", "document"):
        # 최상위 문서는 표의 세션이어야 한다 — `Sec-Fetch-Dest` 를 안 싣는 브라우저(옛 Safari·일부 웹뷰)도 문서로 본다(fail-closed,
        # `fetch_ok` 와 같은 쪽). 로그인 없는 링크의 표는 세션이 없어 대조할 것이 없다
        ident = webauth.session_ident(headers)
        if ident is None:                 # 표를 뗀 주소로 로그인을 보낸다 — 돌아오면 그 세션의 표를 새로 받는다
            nxt = urllib.parse.quote("/c/" + idseg + rest + ("?" + query if query else ""), safe="")
            return handler._send(app.Response(302, b"", headers=(("Location", "/login?next=" + nxt),)))
        if ident[2] != t.sess:            # 다른 세션이 열었다 — 그 세션이 볼 수 있으면 자기 표로, 아니면 404
            mine = _ticket_for(ident, idseg, rest, now)
            return handler._send(_not_found() if mine is None else _ticket_redirect(idseg, mine.value, rest, query))
    extra = [[relayproto.H_TICKET, t.value], [relayproto.H_VIEWER, t.viewer]]
    if t.share:
        extra.append([relayproto.H_GUEST, "1"])
        if top:
            share.touch(t.share, now)
    return _pass(handler, out, idseg, t.user_id, method, rest + ("?" + query if query else ""), _first_segment(rest), extra,
                 who=Who(t.sess, t.viewer_id, t.share, t.expires if t.share else None), ticket=t)


def _no_link(guest):
    return _text(503, GUEST_NO_LINK if guest else NO_LINK_MESSAGE, (("Retry-After", "5"),))


def _pass(handler, out, login, user_id, method, target, log_seg, extra=(), *, who, ticket=None):
    """⑦ 콘솔 연결부터 끝까지 — 보통 길과 표 갈래가 함께 쓴다. `login` 은 주소의 아이디 마디(거절 로그 몫), `log_seg` 는
    `relay.log` 에 적을 첫 마디(표는 이미 뗐다 — 거절 로그도 이것만 적는다).
    `user_id` 는 콘솔 주인, `who` 는 연 사람이다. `extra` 는 걸러진 브라우저 머리 뒤에 붙이는 `[이름, 값]` 목록이다(표 갈래의
    표·viewer·손님 — 브라우저가 실은 같은 이름은 `request_headers` 가 지운다). `ticket`(표 갈래의 표)이면 스트림 자리
    (표 24·손님 12·전체 32)를 `TICKET_WAIT_SEC` 까지 기다린다 — 보통 길은 기다리지 않는다.

    손님이면 표가 아직 장부에 있나 두 번 다시 본다. 스트림이 선 뒤 `REQ` 앞에서 — 표 검사와 자리 기다림(10초까지) 사이에 낀 끄기는
    콘솔에 닿지 않는다. `REQ` 뒤에서 — 그 틈에 낀 끄기의 `CANCEL` 은 `REQ` 보다 먼저 나갔을 수 있어 콘솔이 요청을 쥐고 남으므로
    다시 보낸다. 둘 다 스트림이 선 뒤라, 그보다 늦은 끄기는 이 스트림을 찾아 끊는다."""
    guest = bool(who.share)

    def off():
        return guest and relayticket.BOOK.get(ticket.value, time.time()) is not ticket

    def build(sid):
        if off():
            raise GuestOff()
        return _req_payload(link, sid, method, target, user_id, body, headers)

    def gone():
        _deny_log(login, method, log_seg, 404, "share_off")
        return handler._send(_not_found())

    link = HUB.get(user_id)                                            # ⑦ 콘솔 연결
    if link is None:
        _deny_log(login, method, log_seg, 503, "no_link")
        return handler._send(_no_link(guest))
    # 콘솔이 거절로 셀 요청은 여기서 끝낸다 — 넘기면 세 번 만에 콘솔이 연결을 닫아 손님 하나가 주인의 화면을 모두 끊는다. 실제로 넘길
    # 값(거른 머리, 서명할 길이 글)을 콘솔과 같은 함수로 잰다
    # 출처 머리는 늘 맨 끝 한 줄 — 서명·`req_clean` 앞에 붙여 콘솔과 같은 값으로 잰다
    headers = (relayproto.request_headers(list(handler.headers.items()), guest=guest) + [[k, v] for k, v in extra]
               + [[relayproto.H_ORIGIN, conf.origin_for(handler.headers.get("Host"))]])
    if not relayproto.req_clean(method, target, headers):
        _deny_log(login, method, log_seg, 400, "bad_req")
        return handler._send(_text(400, "요청 경로나 머리의 꼴이 틀리다"))
    if handler.headers.get("Transfer-Encoding") is not None:
        return handler._send(_text(411, "본문 길이(Content-Length)가 있어야 한다 — 조각 전송은 받지 않는다"))
    n = _content_length(handler.headers)
    if n is not None and n < 0:
        return handler._send(_text(400, "Content-Length 가 정수가 아니다"))
    body = "none" if n is None else f"length:{n}"
    if relayproto.body_len(body) == -1:
        _deny_log(login, method, log_seg, 413, "too_long")
        return handler._send(_text(413, "본문이 너무 크다"))
    refused = None
    # 통화 소리 조각(이슈 #20871)과 터미널의 잠근 글(이슈 #20898)은 초에 여러 번이라 잘 간 것은 `relay.log` 에 안 남긴다. 거절은 남긴다 — 도메인 길의 끊김을 나중에 본다
    quiet = target.startswith(("/call/up/", "/term/up/", "/term/down/"))
    try:
        stream = link.open_stream(                                     # ⑧ 스트림 32(표는 24, 손님은 12) — REQ 까지 보낸다
            build, ticket=ticket is not None, wait=relayproto.TICKET_WAIT_SEC if ticket is not None else 0.0, who=who)
    except GuestOff:
        return gone()
    except Busy:
        _deny_log(login, method, log_seg, 503, "busy")
        busy = "동시에 열 수 있는 요청을 넘었다 — 잠시 뒤 다시" if ticket else "동시에 열 수 있는 요청(32)을 넘었다 — 잠시 뒤 다시"
        return handler._send(_text(503, busy, (("Retry-After", "2"),)))
    except Gone:
        _deny_log(login, method, log_seg, 503, "gone")
        return handler._send(_no_link(guest))
    except HeadTooBig:
        refused = _text(431, "요청 머리가 너무 크다")
    except relayproto.Closed:
        refused = _text(502, "콘솔과의 연결이 끊겼다")
    if refused is not None:
        log_line(link.login, "req", f"{method} {log_seg} {refused.code} 0")
        return handler._send(refused)
    if off():
        stream.cancel("share_off")
        return gone()
    status, nbytes = 0, 0
    try:
        status, nbytes = _forward(handler, stream, target, n, out)
    except BaseException:
        stream.cancel("internal")
        raise
    finally:
        stream.release()
        if not quiet or status != 200:
            log_line(link.login, "req", f"{method} {log_seg} {status} {nbytes}")


def _req_payload(link, sid, method, target, user_id, body, headers):
    """스트림 `sid` 의 `REQ` 내용(서명 포함). 프레임 하나에 안 들어가면 `HeadTooBig`. `body`(길이 글)와 `headers` 는 `_pass` 가 콘솔의
    판정으로 잰 그 값이다."""
    sig = relayproto.sign(link.key, conn_id=link.conn_id, stream=sid, method=method, target=target,
                          user_id=user_id, login=link.login, prefix=link.prefix, body=body, headers=headers)
    payload = json.dumps({"v": 1, "method": method, "target": target, "headers": headers, "user_id": user_id,
                          "login": link.login, "prefix": link.prefix, "body": body, "sig": sig},
                         ensure_ascii=False).encode("utf-8")
    if len(payload) > relayproto.MAX_PAYLOAD:
        raise HeadTooBig()
    return payload


def _forward(handler, stream, target, n, out):
    """`REQ` 를 보낸 스트림을 끝까지 나른다(본문 → 응답) → `(브라우저에 낸 상태, 써 넘긴 응답 본문 바이트)`."""
    guest = bool(stream.share)

    def answer(resp):
        handler._send(resp)
        return resp.code, 0

    def fail(code, message, headers=()):
        return answer(_text(code, message, headers))

    pre = []                              # 본문을 보내는 사이 콘솔이 먼저 답한 항목
    try:
        sent = 0
        prev = handler.connection.gettimeout() if n else None
        if n:
            handler.connection.settimeout(BODY_IDLE_SEC)
        try:
            while n is not None and sent < n:
                chunk = handler.rfile.read(min(relayproto.MAX_PAYLOAD, n - sent))
                if not chunk:             # 브라우저가 본문을 다 보내기 전에 떠났다
                    stream.cancel("gone")
                    return 0, 0
                sent += len(chunk)
                if not stream.send_body(chunk, BODY_STALL_SEC):
                    while True:           # 창이 닫혔다 — 콘솔의 답(거절·끊김)이 큐에 있나, 없으면 창이 안 열린 것
                        try:
                            pre.append(stream.get(timeout=0))
                        except queue.Empty:
                            break
                    if not pre:
                        stream.cancel("body_stall")
                        return fail(504, "콘솔이 요청 본문을 받아 가지 않는다")
                    break
            else:
                stream.send_end()
        finally:
            if n:
                handler.connection.settimeout(prev)
    except TimeoutError:                  # 브라우저가 본문을 보내다 `BODY_IDLE_SEC` 넘게 멈췄다
        stream.cancel("body_timeout")
        return fail(408, "요청 본문이 오다 멈췄다 — 다시 보낸다")
    except relayproto.Closed:
        return fail(502, "콘솔과의 연결이 끊겼다")
    item = _next_item(handler, stream, pre, time.monotonic() + relayproto.RESP_HEAD_TIMEOUT)
    if item is None:
        stream.cancel("timeout")
        return fail(504, "콘솔이 제때 답하지 않았다")
    kind, val = item
    if kind == "gone":
        stream.cancel("gone")
        return 0, 0
    if kind == "cancel" and val == "off":     # 콘솔이 사외 길을 끄는 사이 온 요청 — 연결 없음과 같은 답
        return answer(_no_link(guest))
    if kind == "cancel" and val == "busy":    # 콘솔 쪽 스트림 자리가 찼다 — 서버 쪽 자리 없음과 같은 답
        return fail(503, "동시에 열 수 있는 요청을 넘었다 — 잠시 뒤 다시", (("Retry-After", "2"),))
    if kind == "cancel" and guest and val in GUEST_ENDS:      # 기다리는 사이 공유가 끝났다 — 다음 요청이 받을 답과 같다
        return answer(_not_found())
    if kind in ("closed", "cancel"):
        return fail(502, "콘솔과의 연결이 끊겼거나 콘솔이 요청을 거절했다")
    if kind != "head" or val["status"] < 200:
        stream.cancel("bad_head")
        return fail(502, "콘솔의 응답 머리가 틀리다")
    status = val["status"]
    # 길이를 단 응답은 잘려도 브라우저가 모자란 길이로 안다 — RST 는 길이가 없을 때만 쓴다(RST 는 커널에 남은 본문까지 버린다)
    has_len = any(str(k).lower() == "content-length" for k, _v in val["headers"])
    try:
        handler.send_response(status)
        path = target.split("?", 1)[0]
        heads = (relayproto.ticket_response_headers(val["headers"], path, guest=guest) if stream.ticket
                 else relayproto.response_headers(val["headers"], path))
        for k, v in heads:
            if _header_ok(k, v):
                handler.send_raw_header(k, v)
        out.started = True
        handler.end_headers()
        nbytes = 0
        while True:
            kind, val = _next_item(handler, stream, pre, None)
            if kind == "body":
                handler.wfile.write(val)
                nbytes += len(val)
                stream.consumed(len(val))
            elif kind == "gone":
                stream.cancel("gone")
                break
            elif kind == "end":
                break
            else:                         # cancel · closed — 본문이 중간에 끊겼다
                if not has_len:
                    _abort(handler)
                break
    except OSError:                       # 브라우저에 쓰다 끊겼다
        stream.cancel("gone")
        return status, 0
    return status, nbytes


def _abort(handler):
    """브라우저 연결을 끝 표시 없이 RST 로 끊는다. 이 서버의 응답은 HTTP/1.0 이라 `Content-Length` 가 없으면 본문 끝이 곧
    연결 닫힘이다 — 보통대로 닫으면(FIN) 브라우저와 앞단 nginx 가 잘린 본문을 다 받은 것으로 안다. 소켓을 여기서 닫아야
    요청 처리 뒤 서버가 하는 `shutdown(SHUT_WR)`(FIN)보다 RST 가 먼저 나간다(그 `shutdown` 은 닫힌 소켓에 던지고 삼켜진다)."""
    try:
        handler.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        handler.connection.close()
    except OSError:
        pass


PREFLIGHT_MAX_AGE = "600"


def gate_options(handler, req):
    """`OPTIONS` `/c/` — raw 행. 표 주소(`/c/<아이디>/~<표>/…`)에 온 브라우저의 확인 요청(CORS preflight)에 서버가 직접
    답한다. 콘솔에는 보내지 않는다. 확인 요청은 쿠키가 없고 불투명 출처(`Origin: null`)에서 오므로 로그인을 보지 않는다.

    차례(먼저 걸린 것이 답): 스위치 꺼짐 404 `reserved` → 표 주소가 아님 404 → `ticket_check`(아이디는 ③ 처럼 소문자로 잰다,
    308 은 내지 않는다 — 확인 요청은 이동을 따르지 않는다). 메서드는 요청이 물은 `Access-Control-Request-Method`(없으면
    `GET`)로 재고 도우미의 거절(404·405)을 그대로 낸다. 지나면 204 와 허용 머리 넷."""
    handler.close_connection = True
    try:
        got = _preflight(handler, req)
        if isinstance(got, app.Response):
            return handler._send(got)
        handler.send_response(204)            # 204 에는 Content-Length 를 싣지 않는다(RFC 9110 8.6) — `_send` 를 안 쓴다
        for k, v in got:
            handler.send_header(k, v)
        handler.end_headers()
    except OSError:                       # 브라우저가 이미 떠났다
        pass
    except Exception:  # noqa: BLE001 — 던지면 소켓이 응답 없이 끊긴다(`gate` 와 같은 그물)
        print(f"[relay] gate_options 예외:\n{traceback.format_exc()}", file=sys.stderr, flush=True)
        try:
            handler._send(_text(503, "서버 안에서 뜻밖의 오류가 났다 — 잠시 뒤 다시"))
        except OSError:
            pass


def _preflight(handler, req):
    """확인 요청의 답 — 거절이면 `app.Response`, 지나면 204 에 실을 머리 목록."""
    if not enabled():
        return app.error_response(404, "reserved", "아직 열지 않은 자리다")
    idseg, _, after = req.path[len("/c/"):].partition("/")
    if idseg != idseg.lower() and people.LOGIN_RE.fullmatch(idseg):
        idseg = idseg.lower()
    split = relayproto.split_ticket("/" + after) if idseg else None
    if split is None:
        return _not_found()
    asked = (handler.headers.get("Access-Control-Request-Method") or "GET").strip()
    got = ticket_check(idseg, split[0], split[1], asked, time.time())
    if isinstance(got, app.Response):
        return got
    t, _ = got
    headers = [("Access-Control-Allow-Origin", "*"),
               ("Access-Control-Allow-Methods", "GET, POST" if _may_post(t, split[1]) else "GET"),
               ("Access-Control-Max-Age", PREFLIGHT_MAX_AGE)]
    names = [x.strip() for x in (handler.headers.get("Access-Control-Request-Headers") or "").split(",")]
    names = [x for x in names if _header_ok(x, "")]
    if names:
        headers.insert(2, ("Access-Control-Allow-Headers", ", ".join(names)))
    return headers


# ── 로그인 없는 링크 `/s/<공유 열쇠>` ─────────────────────────────────

LINK_COOKIE = "wd_link"
_LINK_HEADERS = (("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"))      # 주소가 곧 열쇠다 — 남기지도 흘리지도 않는다
_LINK_GONE = ('<!doctype html><html lang="ko"><head><meta charset="utf-8">'
              '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark">'
              '<title>열 수 없는 링크</title></head>'
              '<body style="font:16px/1.6 system-ui,sans-serif;margin:0;padding:48px 16px;text-align:center">'
              '<p>없거나 끝난 링크다 — 보낸 사람에게 다시 받는다</p></body></html>').encode("utf-8")


def open_link(req):
    """`GET` `/s/<공유 열쇠>[/]` — 로그인 없이 산 링크 공유의 보기 전용 표 주소로 302. 열쇠 꼴은 `share.by_link` 가 본다.

    못 여는 것은 모두 같은 404 다 — 쿠키는 열린 링크에만 주므로 머리로도 갈리지 않는다. 주소로 온 질의는 잇지 않고(공유의 첫 경로가
    정한다), 조각(`#`)은 브라우저가 302 뒤에도 잇는다."""
    if not enabled():
        return app.error_response(404, "reserved", "아직 열지 않은 자리다")
    now = time.time()
    row = share.by_link(req.path[len("/s/"):].removesuffix("/"), now)
    if row is None:
        return app.Response(404, _LINK_GONE, "text/html; charset=utf-8", _LINK_HEADERS)
    headers = _LINK_HEADERS
    browser = webauth.cookie_get(req.headers, LINK_COOKIE)
    if not relayproto.TICKET_RE.fullmatch(browser):
        browser = secrets.token_hex(16)
        headers += (("Set-Cookie", f"{LINK_COOKIE}={browser}; Path={conf.base_path()}/s/; HttpOnly; SameSite=Lax"
                                   + ("; Secure" if conf.cookie_secure() else "")),)
    prefix = f"/show/{row['show_key']}/"
    t = guest_ticket(row, prefix, "link:" + browser, now, anon=True)
    loc = f"/c/{row['owner_login'].lower()}/~{t.value}{prefix}{row['path']}"
    return app.Response(302, b"", headers=(("Location", loc),) + headers)


def routes():
    """서버 라우트 표에 더할 행 — `app.default_routes` 가 싣는다. `/c/` 행은 문지기(`gate`)와 표 주소의 확인 요청(`gate_options`)이고,
    `/s/` 는 로그인 없는 링크(`open_link`)다."""
    return [app.Route("GET", "/relay/v1/connect", connect, raw=True, slot=True, name="relay-connect"),
            app.Route("GET", "/c/", gate, prefix=True, raw=True, slot=True, name="relay-forward-get"),
            app.Route("POST", "/c/", gate, prefix=True, raw=True, slot=True, name="relay-forward-post"),
            app.Route("OPTIONS", "/c/", gate_options, prefix=True, raw=True, slot=True, name="relay-forward-options"),
            app.Route("GET", "/s/", open_link, prefix=True, name="relay-link")]
