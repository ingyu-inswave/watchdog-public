"""사외 길 표 장부 — 격리 경로(`/c/<아이디>/~<표>/…`)를 여는 표를 서버 메모리에 쥔다(이슈 #20059 판 1).

- **표** `Ticket` — 한 브라우저 세션(`sess` = `login_session.id_hash`)이 한 격리 접두(`prefix`)를 보는 열쇠. 값은 128비트
  무작위 16진(32자)이고 12시간(`relayproto.TICKET_TTL_SEC`) 뒤 죽는다. 같은 `(sess, prefix)` 에 산 표가 있으면 새로 안 낸다.
- **viewer** — `sha256(sess + "\\0" + prefix)` 앞 32자. 표가 만료돼 새로 나도 같은 세션·접두면 같다(콘솔이 보는 사람을 가르는 값).
- **죽는 자리** `drop_session`(그 세션 로그아웃)·`drop_user`(폐기·사람 꺼짐·허용 바뀜)·`drop_all`(스위치 꺼짐). 부르는 쪽은
  `relay` 훅이다 — 이 모듈은 `relay` 를 싣지 않는다(고리 방지). 장부는 메모리뿐이라 서버를 다시 띄우면 비고, 손님은 문지기에서 다시 받는다.
- 잠금 하나(`threading.Lock`) — 안에서 다른 잠금을 잡지 않는다."""
import hashlib
import secrets
import threading
from dataclasses import dataclass

import relayproto


@dataclass
class Ticket:
    value: str
    sess: str
    user_id: int
    login: str
    prefix: str
    expires: float
    checked: float          # 세션이 산 줄 마지막으로 확인한 시각(문지기가 고친다)

    @property
    def viewer(self):
        return hashlib.sha256((self.sess + "\0" + self.prefix).encode()).hexdigest()[:32]


class Book:
    def __init__(self):
        self._lock = threading.Lock()
        self._by_value = {}     # 표 값 → Ticket
        self._by_key = {}       # (sess, prefix) → 표 값

    def issue(self, sess, user_id, login, prefix, now):
        """`(sess, prefix)` 의 산 표를 돌려주고, 없거나 만료면 새로 낸다."""
        with self._lock:
            for old in [o for o in self._by_value.values() if o.expires <= now]:
                self._remove(old)                      # 만료된 표를 쓸어 낸다 — 안 쓸어 내면 접두마다 쌓인다
            value = self._by_key.get((sess, prefix))
            t = self._by_value.get(value) if value is not None else None
            if t is not None:
                return t
            t = Ticket(secrets.token_hex(16), sess, user_id, login, prefix,
                       now + relayproto.TICKET_TTL_SEC, now)
            self._by_value[t.value] = t
            self._by_key[(sess, prefix)] = t.value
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
        self._drop_where(lambda t: t.user_id == user_id)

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
        if self._by_key.get((t.sess, t.prefix)) == t.value:
            del self._by_key[(t.sess, t.prefix)]


BOOK = Book()
