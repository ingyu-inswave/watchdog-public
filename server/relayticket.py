"""사외 길 표 장부 — 격리 경로(`/c/<아이디>/~<표>/…`)를 여는 표를 서버 메모리에 쥔다(이슈 #20059 판 1).

- **표** `Ticket` — 한 브라우저 세션(`sess` = `login_session.id_hash`)이 한 격리 접두(`prefix`)를 보는 열쇠. 값은 128비트
  무작위 16진(32자)이고 12시간(`relayproto.TICKET_TTL_SEC`) 뒤 죽는다. 같은 `(sess, user_id, prefix, share)` 에 산 표가 있으면
  새로 안 낸다 — 콘솔 주인이나 공유가 다르면 다른 표라, 보기 공유가 쓰기 공유로 바뀌어도 옛 표를 다시 쓰지 않는다.
- **손님 표**(판 4) — `share` 가 0 이 아니다. `user_id`·`login` 은 콘솔 **주인**의 것이고(서명과 연결 찾기가 주인을 본다) 보는
  사람은 `viewer_id` 다. 만료는 12시간과 공유 기한 중 이른 쪽, 로그인 없는 링크(`anon`)는 공유 기한 그대로다(표도 링크도 주소를
  가진 사람의 것이라 12시간에서 끊을 까닭이 없다). `checked` 는 0 으로 시작한다 — 첫 쓰기에서 공유가 산 줄 다시 보아, 공유를
  찾은 뒤 표를 내기 전에 낀 끄기를 닫는다. 링크 표는 공유 하나에 `LINK_TICKETS_MAX` 장까지고 넘으면 먼저 낸 것부터 버린다.
- **viewer** — `sha256(sess + "\\0" + prefix)` 앞 32자. 표가 만료돼 새로 나도 같은 세션·접두면 같다(콘솔이 보는 사람을 가르는 값).
- **죽는 자리** `drop_session`(그 세션 로그아웃)·`drop_user`(폐기·허용 바뀜 — 콘솔 주인 기준)·`drop_person`(사람 꺼짐 — 주인이거나
  보는 사람)·`drop_shares`(공유 끔)·`drop_all`(스위치 꺼짐). 부르는 쪽은
  `relay` 훅이다 — 이 모듈은 `relay` 를 싣지 않는다(고리 방지). 장부는 메모리뿐이라 서버를 다시 띄우면 비고, 손님은 문지기에서 다시 받는다.
- 잠금 하나(`threading.Lock`) — 안에서 다른 잠금을 잡지 않는다."""
import hashlib
import secrets
import threading
from dataclasses import dataclass

import relayproto

LINK_TICKETS_MAX = 300      # 로그인 없는 링크 공유 하나의 산 표 상한


@dataclass
class Ticket:
    value: str
    sess: str
    user_id: int
    login: str
    prefix: str
    expires: float
    checked: float          # 세션과 공유가 산 줄 마지막으로 확인한 시각(문지기가 고친다)
    viewer_id: int = 0      # 보는 사람(로그인한 손님·주인). 로그인 없는 링크면 0
    share: int = 0          # 공유 번호 — 0 이면 주인의 표
    write: bool = True      # POST 를 넘기나(손님은 공유가 정한다)
    anon: bool = False      # 로그인 없는 링크의 표 — 세션이 없다

    @property
    def viewer(self):
        return hashlib.sha256((self.sess + "\0" + self.prefix).encode()).hexdigest()[:32]

    @property
    def key(self):
        return self.sess, self.user_id, self.prefix, self.share


class Book:
    def __init__(self):
        self._lock = threading.Lock()
        self._by_value = {}     # 표 값 → Ticket
        self._by_key = {}       # `Ticket.key` → 표 값

    def issue(self, sess, user_id, login, prefix, now, *, viewer_id=0, share=0, write=True, anon=False, until=None):
        """같은 열쇠(`Ticket.key`)의 산 표를 돌려주고, 없거나 만료면 새로 낸다. `until` 은 공유의 기한(손님 표만)."""
        with self._lock:
            for old in [o for o in self._by_value.values() if o.expires <= now]:
                self._remove(old)                      # 만료된 표를 쓸어 낸다 — 안 쓸어 내면 접두마다 쌓인다
            value = self._by_key.get((sess, user_id, prefix, share))
            t = self._by_value.get(value) if value is not None else None
            if t is not None:
                return t
            expires = now + relayproto.TICKET_TTL_SEC
            if until is not None:
                expires = until if anon else min(expires, until)
            if anon:
                links = [o for o in self._by_value.values() if o.anon and o.share == share]   # 낸 차례(사전의 넣은 차례)
                for old in links[:max(0, len(links) - LINK_TICKETS_MAX + 1)]:
                    self._remove(old)
            t = Ticket(secrets.token_hex(16), sess, user_id, login, prefix, expires, 0 if share else now,
                       viewer_id, share, write, anon)
            self._by_value[t.value] = t
            self._by_key[t.key] = t.value
            return t

    def get(self, value, now):
        """산 표 또는 None — 만료된 표는 여기서 지운다."""
        with self._lock:
            t = self._by_value.get(value)
            if t is None:
                return None
            if t.expires <= now:
                self._remove(t)
                return None
            return t

    def drop_session(self, sess):
        """그 세션의 표만 죽인다 — 같은 사람의 다른 브라우저 표는 산다."""
        if not sess:
            return
        self._drop_where(lambda t: t.sess == sess)

    def drop_user(self, user_id):
        """콘솔 주인이 `user_id` 인 표 — 그 콘솔을 보는 손님의 표도 함께다."""
        self._drop_where(lambda t: t.user_id == user_id)

    def drop_person(self, user_id):
        """`user_id` 가 콘솔 주인이거나 보는 사람인 표."""
        if user_id:
            self._drop_where(lambda t: user_id in (t.user_id, t.viewer_id))

    def drop_shares(self, ids):
        """그 공유들의 표(0 은 공유가 아니다 — 주인의 표다)."""
        ids = {i for i in ids if i}
        if ids:
            self._drop_where(lambda t: t.share in ids)

    def drop_all(self):
        with self._lock:
            self._by_value.clear()
            self._by_key.clear()

    def __len__(self):
        with self._lock:
            return len(self._by_value)

    def reset_for_tests(self):
        self.drop_all()

    def _drop_where(self, pred):
        with self._lock:
            for t in [t for t in self._by_value.values() if pred(t)]:
                self._remove(t)

    def _remove(self, t):
        self._by_value.pop(t.value, None)
        if self._by_key.get(t.key) == t.value:
            del self._by_key[t.key]


BOOK = Book()
