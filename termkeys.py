"""termkeys — 터미널을 허락한 기기(이슈 #20898, 설계서 `specs/2027-01-01-pc-attach-20898-design.md` 4절).

터미널은 여기 적힌 브라우저만 연다. 기기마다 32바이트 열쇠를 브라우저(IndexedDB, 꺼낼 수 없는 꼴)와 나눠 가지고, 관제소 쪽 사본은 DB 곁의
`term-devices.json`(0600)에 둔다. DB 에 두지 않는 까닭은 DB 가 백업과 사본 콘솔과 작업자 PC 로 퍼지기 때문이다.

**누가 부르나.** 걸음마다 부를 수 있는 쪽이 다르고, 그 판정은 `pair`·`api` 의 첫 줄에서 한다. 사실(중계인가, 어느 기기인가)은 콘솔이 재어 넘긴다.

| 길 | 걸음 | 부르는 쪽 |
|---|---|---|
| `POST /term/pair/<걸음>` | `FAR_STEPS` | 관제소 화면이면 어디서나(손님과 표로 온 요청은 빼고). 중계를 믿지 않아도 되는 것만 둔다 |
| 〃 | `NEAR_STEPS` | 직접 주소의 문이 켜져 있고 그 브라우저가 등록한 기기(`kind == "device"`)일 때만. 통과 쿠키와 명령의 토큰은 아니다 |
| `POST /api/term/<일>` | `API_ACTIONS` | 토큰 파일의 값을 실었고 중계가 아닐 때만(`watchdog term`) |

**받기(`Gate`).** 허락하는 쪽이 5분 연다. 새 기기는 공개 열쇠와 난수의 지문을 먼저 보내고(`hi`), 관제소의 것을 받은 뒤에 원본을 보낸다(`show`). 둘이 본 값
전체에서 낸 여섯 자리가 새 기기에 뜨고, 사람이 그것을 허락하는 쪽에 쳐 넣는다(`enter`). 지문을 먼저 받는 까닭은 중계가 제 값을 숫자에 맞춰 고르지
못하게 하려는 것이다. 청함은 받기 한 번에 셋이고 그만둔 것과 틀린 것도 센다 — 안 세면 안 맞을 때마다 다시 청해 본다. 새 기기도 제가 내놓은 원본을
5분에 셋까지만 센다(`web/termwire.js` `pairAsk`): 중계는 여기서 받은 숫자 하나를 쥐고 새 기기에 직접 답하며 맞을 때까지 뽑을 수 있고, 그것은 여기서
안 보인다. 그래서 중계가 속일 확률은 받기 한 번에 백만분의 여섯을 넘지 않는다.

**깨진 기기 파일.** 읽는 쪽은 아무도 안 허락한 것으로 본다. 다음에 고쳐 쓸 때 `term-devices.json.bad-<때>` 로 남기고 빈 목록에서 잇는다. 번호는 이어 간다.
`drop_all` 은 그것까지 지운다.

여섯 자리와 열쇠는 답, 로그, 예외 글, `repr` 어디에도 싣지 않는다. 열쇠가 이 모듈을 나가는 길은 `key_of` 하나다."""
import base64
import contextlib
import datetime
import fcntl
import glob
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time

import defaults
import devdoor  # 이름 다듬기를 함께 쓴다 — 둘 다 터미널에 찍히는 기기 이름이다
import putfile
import teamapi
import termcrypt
import tracker
import wdhome

SETTING = "term.on"
ENV = "WATCHDOG_TERM"               # `1` 이면 사본 DB 로 뜬 콘솔에서도 연다 — 시험만 쓴다. 설정이 꺼져 있으면 이것으로도 안 열린다
FILE_NAME = "term-devices.json"
BAD = ".bad-"                       # 깨져서 곁에 옮겨 둔 것 — 뒤에 때(epoch 초)가 붙는다
OPEN_SEC, ASKS = 300, 3             # 안전 막이라 코드 상수다(설정으로 안 뺀다)
ENDED_MAX = 8                       # 끝난 청함의 답을 이만큼 기억한다 — 새 기기가 `wait` 로 읽어 간다
LABEL_MAX = devdoor.LABEL_MAX
WAYS = ("direct", "domain")

PAIR_PREFIX, API_PREFIX = "/term/pair/", "/api/term/"
FAR_STEPS = ("state", "hi", "show", "wait", "quit", "drop")
NEAR_STEPS = ("open", "enter", "stop", "seen", "self")
API_ACTIONS = ("allow-open", "enter", "seen", "stop", "list", "drop", "off")

_clock = time.monotonic             # 받기의 시계(시험이 갈아 끼운다)


def on(conn):
    """PC 에 붙기가 켜져 있나. 모든 `/term` 길이 이것을 쓴다. 사본 DB 로 뜬 콘솔은 꺼진 것으로 친다 — 운영의 기기 파일이나 셸에 닿지 않게."""
    if not termcrypt.available():
        return False
    # 잣대는 `teamapi.is_copy` 하나다. 바깥 서버가 있어야 사본으로 치는 함수라 루프백이 아닌 주소를 준다
    if os.environ.get(ENV) != "1" and teamapi.is_copy(tracker.DB_PATH, "https://term.invalid"):
        return False
    return defaults.get(conn, SETTING) is True


# ── 기기 파일 ──────────────────────────────────────────────────────────────

def path():
    return wdhome.own_in_test(os.path.join(os.path.dirname(tracker.DB_PATH), FILE_NAME))


def _key(row):
    """행의 열쇠 32바이트, 꼴이 틀리면 None."""
    try:
        key = base64.b64decode(row["key"], validate=True)
    except (ValueError, TypeError, KeyError):
        return None
    return key if len(key) == termcrypt.KEY_LEN else None


def _good(row):
    return (isinstance(row, dict) and all(isinstance(row.get(k), str) for k in ("id", "label", "key", "way", "created"))
            and _key(row) is not None)


def _parse(raw):
    """파일의 글 → (행들, 마지막으로 쓴 번호). 한 줄이라도 꼴이 틀리면 통째로 깨진 것이다(`ValueError`) — 어디까지 믿을지 여기서 고르지 않는다."""
    got = json.loads(raw.decode("utf-8"))
    rows, last = (got.get("devs"), got.get("last", 0)) if isinstance(got, dict) else (None, 0)
    if not isinstance(rows, list) or not all(map(_good, rows)) or type(last) is not int or last < 0:
        raise ValueError("기기 파일의 꼴이 틀리다")
    return rows, max([last] + [int(r["id"]) for r in rows if re.fullmatch(r"[0-9]{1,9}", r["id"])])


def _load():
    """(행들, 마지막으로 쓴 번호, 깨졌으면 그 바이트 아니면 None). 깨진 파일은 아무도 안 허락한 것으로 본다. 파일을 못 읽은 것(권한, 디스크)은
    올린다: 빈 것으로 알고 덮어쓰면 허락한 기기가 사라진다."""
    try:
        with open(path(), "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return [], 0, None
    try:
        return *_parse(raw), None
    except ValueError:
        return [], 0, raw


def _used(raw):
    """깨진 파일 뒤에 이어 갈 번호. 연 기록(`term_log`)이 가리키는 기기가 바뀌지 않게, 깨진 글의 `id`·`last` 칸에서 읽히는 수와 연 기록의 수 가운데 가장
    큰 것이다. 다른 칸의 숫자(허락한 때, 열쇠)는 번호가 아니다. 연 기록은 부르는 쪽이 넘기지 않고 여기서 읽는다 — 파일이 그 DB 곁에 있고, 부르는 자리마다
    챙기면 하나가 빠진다. DB 를 못 읽는 콘솔은 `on` 에서 이미 꺼진 것이라 그때는 글의 수만 본다."""
    seen = [int(n) for n in re.findall(rb'"(?:id|last)"\s*:\s*"?([0-9]{1,9})(?![0-9])', raw)]
    try:
        with contextlib.closing(tracker.connect_ro(tracker.DB_PATH)) as conn:
            seen += [int(r[0]) for r in conn.execute("SELECT DISTINCT dev FROM term_log") if re.fullmatch(r"[0-9]{1,9}", r[0])]
    except sqlite3.Error:
        pass
    return max(seen, default=0)


def _aside(at, raw):
    """깨진 파일을 곁에 남긴다(0600). 먼저 남긴 것은 덮지 않는다. 기록에는 이름만 적는다 — 글에는 열쇠가 들었을 수 있다."""
    when = int(time.time())
    while os.path.lexists(f"{at}{BAD}{when}"):
        when += 1
    with putfile.whole(f"{at}{BAD}{when}") as f:
        f.write(raw)
    print(f"[termkeys] 기기 파일이 깨져 {FILE_NAME}{BAD}{when} 로 옮기고 빈 목록에서 잇는다 — 허락을 다시 받아야 한다", file=sys.stderr, flush=True)


@contextlib.contextmanager
def _change(*, wipe=False):
    """읽고 고쳐 쓰는 동안 혼자 쥔다. 콘솔과 다른 프로세스가 함께 적어도 앞 줄이 안 사라진다. 몸통이 `box` 의 `rows`·`last` 를 바꾸면 통째로 갈아 끼운다.
    깨진 파일은 곁에 남기고 빈 목록에서 잇는다. `wipe` 면 안 바뀌었어도 새로 적고, 깨진 것을 남기지 않고 전에 남긴 것까지 지운다."""
    at = path()
    lock = os.open(at + ".lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        rows, last, broken = _load()
        if broken is not None:
            last = _used(broken)
            if not wipe:
                _aside(at, broken)
        elif not rows and not last:             # 파일이 없다(처음이거나, 관제소를 옮기며 두고 왔다) — 연 기록의 번호를 다시 쓰지 않는다
            last = _used(b"")
        box = {"rows": list(rows), "last": last}
        yield box
        if wipe or broken is not None or box["rows"] != rows:
            with putfile.whole(at) as f:
                f.write(json.dumps({"devs": box["rows"], "last": box["last"]}, ensure_ascii=False, indent=1).encode("utf-8"))
        if wipe:
            for old in glob.glob(glob.escape(at + BAD) + "*"):
                os.unlink(old)
    finally:
        os.close(lock)


def _free(label, rows):
    label, taken = devdoor._clean_label(label), {r["label"] for r in rows}
    got, n = label, 1
    while got in taken:
        n += 1
        tail = f" {n}"
        got = label[:LABEL_MAX - len(tail)].rstrip() + tail
    return got


def free_label(label):
    """그 이름, 이미 있으면 번호를 붙인 이름. 글자를 다듬는다(제어 글자, 방향 글자, 길이)."""
    return _free(label, _load()[0])


def _shown(row):
    return {k: row[k] for k in ("id", "label", "way", "created")}


def _add(key, label, way):
    """허락을 적고 그 줄(열쇠 없이)을 준다. 번호는 다시 쓰지 않는다 — 연 기록이 가리키는 기기가 바뀌지 않게."""
    if len(key) != termcrypt.KEY_LEN or way not in WAYS:
        raise ValueError("기기의 열쇠나 길의 꼴이 틀리다")
    with _change() as box:
        box["last"] += 1
        row = {"id": str(box["last"]), "label": _free(label, box["rows"]), "key": base64.b64encode(key).decode("ascii"), "way": way,
               "created": datetime.datetime.now().isoformat(timespec="seconds")}
        box["rows"].append(row)
    return _shown(row)


def devices():
    """허락한 기기들 — `id`·`label`·`way`·`created`. 열쇠는 싣지 않는다."""
    return [_shown(r) for r in _load()[0]]


def key_of(dev_id):
    """그 기기의 열쇠, 허락한 기기가 아니면 None."""
    return next((_key(r) for r in _load()[0] if r["id"] == dev_id), None)


def drop(dev_id):
    """허락을 끊는다 → 있던 기기인가. 열린 채널과 셸을 닫는 것은 부르는 쪽 몫이다."""
    with _change() as box:
        had = len(box["rows"])
        box["rows"] = [r for r in box["rows"] if r["id"] != dev_id]
        return len(box["rows"]) < had


def drop_all():
    """모두 끊는다 → 끊은 수. 파일이 어떤 꼴이든 새로 적고, 곁에 옮겨 둔 깨진 파일도 지운다 — 거기에도 열쇠가 있다."""
    with _change(wipe=True) as box:
        had, box["rows"] = len(box["rows"]), []
        return had


# ── 받기 ───────────────────────────────────────────────────────────────────

class _Ask:
    """산 청함 하나. 원본이 와서 지문이 맞아야 `code`·`key` 가 생긴다 — 그 전에는 견줄 숫자가 없다."""
    __slots__ = ("rid", "commit", "pair", "n", "label", "way", "code", "key", "at")

    def __init__(self, commit, label, way):
        self.rid, self.commit, self.label, self.way = secrets.token_urlsafe(16), commit, label, way
        self.pair, self.n = termcrypt.Pair(), secrets.token_bytes(termcrypt.NONCE_LEN)
        self.code = self.key = self.at = None


class Gate:
    """받기 하나 — 콘솔 메모리에만 있다. 콘솔이 다시 뜨면 닫힌 것이다."""

    def __init__(self):
        self._lock = threading.RLock()
        self._until = None          # None 이면 닫혔다
        self._left = 0              # 남은 청함
        self._ask = None
        self._ended = {}            # rid → 허락한 기기 번호, 안 됐으면 빈 글

    def _end(self, dev_id=""):
        """산 청함을 끝낸다. 남은 청함이 없으면 받기도 닫는다."""
        ask, self._ask = self._ask, None
        if ask is not None:
            ask.pair.close()
            self._ended[ask.rid] = dev_id
            while len(self._ended) > ENDED_MAX:
                del self._ended[next(iter(self._ended))]
        if self._left <= 0:
            self._until = None

    def _live(self):
        """받기가 열려 있나 — 5분이 지났으면 여기서 닫는다."""
        if self._until is not None and _clock() >= self._until:
            self.stop()
        return self._until is not None

    def _sec(self):
        return max(1, round(self._until - _clock())) if self._live() else 0

    def open(self):
        """받기를 열고 남은 초를 준다. 이미 열렸으면 그대로다 — 다시 열어 청함을 더 얻지 못한다(더 하려면 `stop` 뒤에 연다)."""
        with self._lock:
            if not self._live():
                self._until, self._left = _clock() + OPEN_SEC, ASKS
            return self._sec()

    def stop(self):
        with self._lock:
            self._left = 0
            self._end()
            self._until = None

    def state(self):
        """열렸나, 남은 초, 남은 청함. 마지막 청함이 숫자를 기다리는 동안도 열린 것이다(남은 청함은 0). 청함으로 세지 않는다."""
        with self._lock:
            return {"open": self._live(), "left": self._sec(), "left_tries": self._left}

    def hi(self, commit, label="", way="domain"):
        """새 기기가 지문을 보낸다 → `{"rid","pub","n"}`, 못 받으면 None. 앞의 청함은 끝난다. `label`·`way` 는 콘솔이 본 그 기기의 이름과 온 길이다."""
        with self._lock:
            if not self._live() or self._left <= 0 or not isinstance(commit, bytes) or len(commit) != 32:
                return None
            fresh = _Ask(commit, label, way)
            self._end()
            self._left -= 1
            self._ask = fresh
            return {"rid": fresh.rid, "pub": fresh.pair.pub, "n": fresh.n}

    def _mine(self, rid):
        """`rid` 가 산 청함이면 그것."""
        ask = self._ask if self._live() else None
        return ask if ask is not None and isinstance(rid, str) and hmac.compare_digest(ask.rid.encode(), rid.encode("utf-8", "replace")) else None

    def show(self, rid, pub, n):
        """새 기기가 지문의 원본을 보낸다. 안 맞으면 그 청함은 끝난다. 답을 잃고 같은 것을 다시 보내면 다시 참이다."""
        with self._lock:
            ask = self._mine(rid)
            if ask is None:
                return False
            try:
                if not hmac.compare_digest(termcrypt.commit(pub, n), ask.commit):
                    raise termcrypt.Bad("지문이 안 맞는다")
                if ask.code is None:
                    tr = (pub, n, ask.pair.pub, ask.n)
                    ask.key = termcrypt.device_key(ask.pair.shared(pub), termcrypt.transcript(*tr))
                    ask.at = time.time()
                    ask.code = termcrypt.digits(*tr)
            except termcrypt.Bad:
                self._end()
                return False
            return True

    def wait(self, rid):
        """새 기기가 묻는다 — `wait`, 허락됐으면 `ok` 와 기기 번호, 끝났거나 모르는 것이면 `no`."""
        with self._lock:
            if self._mine(rid) is not None:
                return {"s": "wait", "id": ""}
            dev_id = self._ended.get(rid, "") if isinstance(rid, str) else ""
            return {"s": "ok" if dev_id else "no", "id": dev_id}

    def quit(self, rid):
        """새 기기가 「그만」을 눌렀다 — 제 청함만 끝낸다. 센 청함은 안 돌려준다. 이미 끝났거나 남의 것이면 아무 일도 없다."""
        with self._lock:
            if self._mine(rid) is not None:
                self._end()

    def seen(self):
        """숫자가 떠 있는 새 기기 — 뜬 때(epoch 초), 남은 청함, 이름, 온 길. 없으면 None."""
        with self._lock:
            ask = self._ask if self._live() else None
            return None if ask is None or ask.code is None else {"at": ask.at, "left_tries": self._left, "label": ask.label, "way": ask.way}

    def enter(self, code, label="", way=""):
        """허락하는 쪽이 친 숫자. `ok` 허락했다(받기를 닫는다) · `no` 틀렸다(그 청함은 끝난다) · `none` 숫자가 뜬 기기가 없다 · `shut` 닫혔다.
        이름과 길을 안 주면 그 기기의 것이다. 파일에 못 적으면 예외를 올리고 청함은 그대로 산다."""
        with self._lock:
            if not self._live():
                return "shut"
            ask = self._ask
            if ask is None or ask.code is None:
                return "none"
            typed = re.sub(r"[\s-]", "", code) if isinstance(code, str) else ""
            if not hmac.compare_digest(typed.encode("utf-8", "replace"), ask.code.encode("ascii")):
                self._end()
                return "no"
            row = _add(ask.key, label or ask.label, way or ask.way)
            self._left = 0
            self._end(row["id"])
            return "ok"


GATE = Gate()


def _allow_self(pub, n, label):
    """직접 주소의 등록한 브라우저가 자신을 허락한다 — 중계가 없는 길이라 숫자를 견주지 않는다."""
    mine = secrets.token_bytes(termcrypt.NONCE_LEN)
    with termcrypt.Pair() as pair:
        key = termcrypt.device_key(pair.shared(pub), termcrypt.transcript(pub, n, pair.pub, mine))
        row = _add(key, label, "direct")
        return {"id": row["id"], "pub": _b64(pair.pub), "n": _b64(mine)}


# ── 길의 몸통 ──────────────────────────────────────────────────────────────
# 토큰을 재고 답을 쓰는 것은 `console.Handler` 다(`_post_term_pair`·`_post_api_term`). 여기서는 (코드, 객체)를 낸다.

OFF = (404, {"error": "PC 에 붙기가 꺼져 있다"})
ODD = (400, {"error": "본문의 꼴이 틀리다"})
NOT_HERE = (403, {"error": "허락은 직접 주소에 등록한 기기나 관제소 PC 의 `watchdog term allow` 에서만 한다"})
NO_DEVICE = (404, {"error": "허락한 기기가 아니다"})


def is_pair_path(p):
    return p.startswith(PAIR_PREFIX) and p[len(PAIR_PREFIX):] in FAR_STEPS + NEAR_STEPS


def is_api_path(p):
    return p.startswith(API_PREFIX) and p[len(API_PREFIX):] in API_ACTIONS


def _b64(data):
    return base64.b64encode(data).decode("ascii")


def _raw(body, name):
    """본문 칸의 바이트. 꼴이 틀리면 빈 바이트 — 길이는 받는 쪽이 잰다."""
    value = body.get(name)
    try:
        return base64.b64decode(value, validate=True) if isinstance(value, str) else b""
    except ValueError:
        return b""


def _text(body, name):
    value = body.get(name)
    return value if isinstance(value, str) else ""


def _seen_now():
    return {**GATE.state(), "seen": GATE.seen()}


def _entered(code, label):
    said, now = GATE.enter(code, label), GATE.state()
    return 200, {"s": said, "open": now["open"], "left_tries": now["left_tries"]}


def _with_stuck(out, stuck):
    """끝났는지 모르는 셸이 있으면 답에 그 PC 들을 `stuck` 으로 싣는다. 끊은 것은 되돌리지 않는다."""
    return {**out, "stuck": stuck} if stuck else out


def _dropped(dev_id):
    if not drop(dev_id):
        return NO_DEVICE
    import termdoor  # 함수 안 — 그쪽이 이 모듈을 부른다
    return 200, _with_stuck({"id": dev_id}, termdoor.end_device(dev_id))


def pair(step, data, *, relay, near, label):
    """`POST /term/pair/<걸음>` → (코드, 객체). `near` 는 허락하는 쪽인지 재는 함수(`console.Handler._term_near`), `label` 은 부른 브라우저의 이름이다."""
    if step not in FAR_STEPS and (step not in NEAR_STEPS or relay or not near()):
        return NOT_HERE
    try:
        body = json.loads(data or b"{}")
    except ValueError:
        return ODD
    if not isinstance(body, dict):
        return ODD
    if step == "state":
        return 200, GATE.state()
    if step == "hi":
        commit = _raw(body, "commit")
        if len(commit) != 32:
            return ODD
        got = GATE.hi(commit, label, "domain" if relay else "direct")
        return (409, {"error": "받기가 열려 있지 않다"}) if got is None else (200, {"rid": got["rid"], "pub": _b64(got["pub"]), "n": _b64(got["n"])})
    if step == "show":
        return 200, {"ok": GATE.show(_text(body, "rid"), _raw(body, "pub"), _raw(body, "n"))}
    if step == "wait":
        return 200, GATE.wait(_text(body, "rid"))
    if step == "quit":
        GATE.quit(_text(body, "rid"))
        return 200, {}
    if step == "drop":
        return _dropped(_text(body, "id"))
    if step == "open":
        return 200, {"open": True, "left": GATE.open()}
    if step == "stop":
        GATE.stop()
        return 200, GATE.state()
    if step == "seen":
        return 200, _seen_now()
    if step == "enter":
        return _entered(_text(body, "code"), _text(body, "label"))
    try:                                                                    # self
        return 200, _allow_self(_raw(body, "pub"), _raw(body, "n"), _text(body, "label") or label)
    except termcrypt.Bad:
        return ODD


def api(action, form, *, trusted):
    """`POST /api/term/<일>` → (코드, 객체). `trusted` 는 토큰 파일의 값을 실었고 중계가 아닌가다. `form` 은 `parse_qs` 사전."""
    if not trusted or action not in API_ACTIONS:
        return 403, {"error": "토큰 파일의 값이 필요하다"}
    cell = lambda name: (form.get(name) or [""])[0].strip()  # noqa: E731
    if action == "allow-open":
        return 200, {"open": True, "left": GATE.open()}
    if action == "seen":
        return 200, _seen_now()
    if action == "enter":
        return _entered(cell("code"), cell("label"))
    if action == "stop":
        GATE.stop()
        return 200, GATE.state()
    if action == "list":
        return 200, {"devices": devices()}
    if action == "drop":
        return _dropped(cell("id"))
    had = drop_all()
    import termdoor  # 함수 안 — 그쪽이 이 모듈을 부른다
    return 200, _with_stuck({"dropped": had}, termdoor.end_all("device"))
