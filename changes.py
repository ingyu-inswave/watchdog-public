"""화면 신선도 감시기 — DB 변경을 변경 번호(`seq`)와 낱말로 바꾼다(이슈 #20004 설계 2.3).

쓰기는 콘솔 한 프로세스에서만 일어나지 않는다 — batch·tick·merge_worker·CLI 가 DB 에 직접 쓴다. 그래서 쓰기
경로마다 알림을 다는 대신 **DB 를 보는 감시기 하나**를 둔다. 콘솔 안 데몬 스레드(`fresh-watcher`)가 전용 읽기
전용 sqlite 연결로 `POLL_S` 마다 `PRAGMA data_version` 을 읽는다. 이 값은 **다른 연결**의 커밋마다 바뀌므로 어느
프로세스의 쓰기든 잡는다. 바뀌었을 때만 아래를 묻는다.

- 이슈 행 변경: `search_journal`(이미 있는 트리거)에서 앞서 본 seq 뒤의 `tbl IN ('issue','issue+logs')` 행 → 낱말
  `issues` 와 이슈 번호.
- 결정 변경: 결정 테이블엔 트리거가 없어 열린 결정 집합(`id, issue_id, deferred_at IS NULL`)과 답 수
  (`COUNT(answered_at)`)를 앞 것과 비교한다 → 낱말 `decisions` 와 바뀐 이슈 번호. 밀어 두기는 `deferred_at` 만
  바꾸므로 집합에 그 칸을 넣어야 잡힌다.
- 권한 요청 변경(이슈 #20020): 열린 요청 집합(`perm_ask` 의 권한 요청 가운데 마감 전이고 훅의 맥박이 `PERM_STALE_S` 안인 것)을 앞
  것과 비교한다 → 낱말 `perms` 와 그 세션의 이슈 번호. 맥박이 끊기는 것은 쓰기가 아니라 시간이 지나는 일이라, 아는 요청이 있는 동안은
  커밋이 없어도 회차마다 시계로 다시 본다. 맥박을 적는 커밋은 집합을 안 바꾸니 낱말이 없다.
- 닿지 않는 PC 변경(이슈 #20676): `lost_from` 으로 건 함수가 내는 이름의 모음이 앞 것과 다르면 낱말 `issues` 와, 드나든 PC 에 세션이 있는
  안 끝난 이슈의 번호다. 끊기는 것은 쓰기가 아니라 시간이 지나는 일이라 커밋이 없어도 회차마다 본다. 끊겨 있는 동안은 모음이 그대로라 조용하다.
- 로그만 바뀐 것(`tbl='log'`)은 낱말을 만들지 않는다 — 세션이 쉼 없이 로그를 써서 화면이 쉼 없이 다시 받게 된다.

바뀐 것이 있으면 `seq` 를 하나 올리고 고리(최근 `KEEP` 건)에 `(seq, kinds, iids)` 를 넣고 기다리는 요청을 깨운다.
번호는 기동마다 0부터지만 기동 id(`BOOT`)를 함께 내서, 기동이 바뀐 걸 본 화면은 한 번 다시 받는다(`ALL`).
감시기가 예외로 넘어지면 연결을 버리고 `seq` 를 올려(`ALL`) 모든 화면이 한 번 다시 받게 한다. 감시기는 아무것도
쓰지 않는다.

표준 라이브러리만 쓰고 프로젝트 모듈을 import 하지 않는다 — `ui.py` 가 이 모듈을 import 한다.

미리 짓기 손잡이(이슈 #20060 판 3, 계획 작업 2) — 지어 둔 본문이 낡았는지는 `seq` 가 아니라 DB 번호 `dv_key()` =
(연결 회차, `data_version`)로 가른다. `seq` 는 로그·열람·머지 요청 쓰기에 오르지 않는다. `fail` 뒤 새 연결의 dv 는 옛 값과
겹칠 수 있어 연결을 열 때마다 회차(`_gen`)를 올린다. dv 나 닿지 않는 PC 가 바뀐 회차마다 `on_dv` 콜백(모듈 `on_change`)을 부른다.

재는 줄(이슈 #20060 설계 2.1) — `GET /fresh?move=` 는 화면이 자기 이동 시간을 싣는 질의다. `move_mark` 가 정해진
낱말과 범위 안 정수로 다시 짓고 콘솔 `_log` 가 `ops.log` 꼬리 ` move=` 로 남긴다. 답(`reply`)은 그대로다.
"""
import json
import os
import sqlite3
import threading
import time
import traceback
import urllib.parse
import uuid

PATH = "/fresh"
POLL_S = 0.5
KEEP = 256
WAIT_S = 20.0
WAIT_SLOTS = 8
ALL = "*"
BOOT = uuid.uuid4().hex[:8]
# 긴 대기 자리(`console._WAIT_SLOTS` 와 같은 꼴, 자기 몫). 못 잡으면 곧바로 `wait=0` 으로 답해 화면이 짧은 묻기로 내린다.
SLOTS = threading.BoundedSemaphore(WAIT_SLOTS)

PERM_STALE_S = 60                # `permask.SEEN_STALE_SEC` 와 같은 값(그물 `tests/test_changes.py`) — 이 모듈은 프로젝트 모듈을 못 싣는다

# 재는 줄(이슈 #20060) — 화면 낱말·이동 방식은 `web/fresh.js` 의 `F.pure.movePage`·`moveHow` 와 같은 글자다.
MOVE_PAGES = ("now", "issues", "issue", "talk", "merge", "decisions", "code", "other")
# 앞 넷은 위층 창(`web/fresh.js`)이다 — auto 는 그 스크립트가 스스로 건 다시 받기. `slot` 부터는 한 창 여러 칸 셸(`web/desk.js`, 이슈 #20088)이
# 보낸다: `slot` 은 안 보이던 산 칸을 부른 것, `slot-…` 은 칸 안에 문서가 새로 선 것(wake 는 쉬던 칸을 깨운 것)이다.
# `stage-…` 은 폰 단계 껍데기(`web/stage.js`, 이슈 #20200 판 2)다: open 새 단계 칸의 첫 그림, back 아래 단계가 보인 첫 그림 틀, tab 탭 맨 칸,
# lost 폰이 메모리 때문에 앱을 버렸다 되살린 알림(판 3 — page:other, paint·ttfb `-`). `stage-*` 줄은 꼬리 `live`(살아 있는 칸 수 0..99)를 달 수 있다.
# back·tab 의 잼: 드러난 칸이 산 칸(첫 그림을 이미 그렸다)이면 보인 뒤 첫 그림 틀(rAF, 한 틀쯤)까지, 쉬던 칸(상한으로 iframe 을 지웠다)·아직
# 안 실린 칸이면 그 칸 문서를 다시 실어 첫 그림까지(수백 ms)다 — 한 묶음에 둘이 섞이니 중앙값·p90 은 `live` 와 함께 읽는다
MOVE_HOWS = ("open", "back", "reload", "auto", "slot", "slot-open", "slot-back", "slot-reload", "slot-auto", "slot-wake",
             "stage-open", "stage-back", "stage-tab", "stage-lost")
MOVE_MAX_MS = 600000
MOVE_MAX_LEN = 120
_MOVE_KEYS = ["page", "how", "bf", "paint", "ttfb"]

_PERM_SQL = ("SELECT id, session_id, COALESCE(seen_at, created_at), expires_at FROM perm_ask"
             " WHERE can_answer=0 AND state='pending'")
_PERM_IID_SQL = "SELECT issue_id FROM issue_session WHERE claude_sid=? OR bg_id=? ORDER BY id DESC LIMIT 1"
# 그 PC 들의 세션이 붙은 이슈 — 끝난 이슈만 뺀다. 일반 대화는 `issue_task` 에 없으니 「끝난 것에 없다」로 물어야 함께 온다.
_PC_IID_SQL = ("SELECT DISTINCT s.issue_id FROM issue_session s WHERE s.pc IN (SELECT value FROM json_each(?))"
               " AND NOT EXISTS (SELECT 1 FROM issue_task t WHERE t.id=s.issue_id AND t.state='done')")
_DEC_SQL = "SELECT id, issue_id, deferred_at IS NULL FROM issue_decision WHERE state='open'"


class Watcher:
    def __init__(self, path, *, keep=KEEP, boot=BOOT, clock=time.time, on_dv=None, lost=None):
        self._clock = clock
        self._lost = [] if lost is None else lost       # 닿지 않는 PC 의 이름들을 내는 함수(`lost_from`) — 없으면 안 본다
        self._gone = None               # 앞 회차의 그 이름들
        # dv 가 바뀐 회차마다 부르는 콜백 `fn(dv_key)` — 예외는 삼킨다. `start_thread` 는 모듈의 `_ON` 을 그대로 넘긴다.
        self.on_dv = [] if on_dv is None else on_dv
        self._gen = 0                   # 연결 회차 — 연결을 열 때마다 +1
        self._key = None                # (회차, dv) — 한 번에 갈아 끼워 잠금 없이 읽는다
        self._asks = []                 # 표에서 아직 pending 인 권한 요청 [(id, 세션 id, 맥박, 마감)]
        self._open_asks = None          # 앞 회차에 열려 있던 것 {id: 세션 id}
        self.path = path
        self.boot = boot
        self.seq = 0
        self._ring = []
        self._keep = keep
        self._cond = threading.Condition()
        self._lock = threading.Lock()
        self._conn = None
        self._dv = None
        self._jseq = None
        self._decs = None
        self._answered = None

    def _open(self):
        if self._conn is None:
            if not os.path.exists(self.path):
                raise FileNotFoundError(self.path)
            self._conn = sqlite3.connect(f"file:{urllib.parse.quote(self.path)}?mode=ro", uri=True, timeout=15,
                                         check_same_thread=False)
            self._gen += 1
        return self._conn

    def _push(self, kinds, iids):
        with self._cond:
            self.seq += 1
            self._ring.append((self.seq, frozenset(kinds), frozenset(iids)))
            del self._ring[:-self._keep]
            self._cond.notify_all()

    def poll(self):
        """한 회차. 바뀐 것이 있어 `seq` 를 올렸으면 True. 첫 회차(또는 `fail` 뒤 첫 회차)는 바탕만 잡는다.

        dv 나 닿지 않는 PC 가 바뀌었으면(dv 는 바탕을 잡는 회차도) `on_dv` 를 부른다 — `_lock` 을 놓은 뒤에 부른다. 콜백이 감시기를 다시
        불러도(`stamp(sync=True)`) 막히지 않고, 요청 스레드의 들머리 sync 를 붙잡지 않게."""
        with self._lock:
            was = self._key
            moved = self._poll()
            gone = self._pcs()
            key = self._key
        if key is not None and (key != was or gone):
            self._fire(key)
        return moved or gone

    def _pcs(self):
        """닿지 않는 PC 의 모음이 앞 회차와 달라졌나 — 달라졌으면 `seq` 를 올린다. 못 읽은 회차는 앞 값을 둔다."""
        try:
            now = frozenset(x for fn in self._lost for x in fn())
        except Exception:  # noqa: BLE001 — DB 감시까지 세우지 않는다
            return False
        was, self._gone = self._gone, now
        if was is None or was == now:
            return False
        try:
            iids = {x[0] for x in self._conn.execute(_PC_IID_SQL, (json.dumps(sorted(was ^ now)),))}
        except sqlite3.Error:
            iids = ()
        self._push({"issues"}, iids)
        return True

    def _fire(self, key):
        for fn in list(self.on_dv):
            try:
                fn(key)
            except Exception:  # noqa: BLE001 — 콜백이 넘어져도 감시기는 돈다
                traceback.print_exc()

    def dv_key(self):
        """(연결 회차, data_version) — 연결이 없거나 아직 한 번도 못 쟀으면 None."""
        return self._key

    def snap(self):
        """`begin` 몫 — 한 회차를 돌린 그 순간의 ((boot, seq), dv_key). `stamp(sync=True)` 와 같은 회차에서 둘을 함께 잡는다."""
        with self._lock:
            was, gone = self._key, False
            ok = True
            try:
                self._poll()
                gone = self._pcs()
            except Exception:  # noqa: BLE001 — 그리기를 막지 않는다. 다음 회차가 다시 잰다
                ok = False
            key = self._key
            with self._cond:
                st = self.boot, self.seq
        if key is not None and (key != was or gone):
            self._fire(key)
        # 못 잰 회차의 DB 번호는 None 이다 — 앞 회차 값을 내면 그 뒤 커밋을 못 본 채 지어 둔 본문이 「같은 DB」로 나간다
        return st, (key if ok else None)

    def _poll(self):
        c = self._open()
        dv = c.execute("PRAGMA data_version").fetchone()[0]
        if dv == self._dv:
            if not self._asks:
                return False
            kinds, iids = self._perm_diff(c)
            if kinds:
                self._push(kinds, iids)
            return bool(kinds)
        self._dv = dv
        self._key = self._gen, dv       # 「DB 바뀜」 — `_push` 는 낱말이 있을 때만 불려 로그·열람 커밋을 놓친다
        self._asks = [tuple(r) for r in c.execute(_PERM_SQL)]
        top = c.execute("SELECT COALESCE(MAX(seq),0) FROM search_journal").fetchone()[0]
        decs = {(r[0], r[1], bool(r[2])) for r in c.execute(_DEC_SQL)}
        answered = c.execute("SELECT COUNT(answered_at) FROM issue_decision").fetchone()[0]
        if self._jseq is None:
            self._jseq, self._decs, self._answered = top, decs, answered
            self._perm_diff(c)
            return False
        kinds, iids = self._perm_diff(c)
        rows = c.execute("SELECT seq, rid FROM search_journal WHERE seq > ? AND tbl IN ('issue','issue+logs')",
                         (self._jseq,)).fetchall()
        lo = c.execute("SELECT MIN(seq) FROM search_journal WHERE seq > ?", (self._jseq,)).fetchone()[0]
        if lo is not None and lo > self._jseq + 1:
            kinds.add(ALL)                      # 일지 앞이 잘렸다(`sj_prune`) — 무엇이 바뀌었는지 모른다
        if rows:
            kinds.add("issues")
            iids |= {r[1] for r in rows}
        diff = decs ^ self._decs
        if diff or answered != self._answered:
            kinds.add("decisions")
            iids |= {d[1] for d in diff}
        self._jseq, self._decs, self._answered = top, decs, answered
        if not kinds:
            return False
        self._push(kinds, iids)
        return True

    def _perm_diff(self, c):
        """열린 권한 요청이 앞 회차와 달라졌나 → (낱말 집합, 이슈 번호 집합). 첫 회차는 바탕만 잡는다."""
        t = self._clock()
        now, seen = (time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(x)) for x in (t, t - PERM_STALE_S))
        was, self._open_asks = self._open_asks, {i: s for i, s, beat, exp in self._asks if exp > now and beat >= seen}
        if was is None or was == self._open_asks:
            return set(), set()
        iids = set()
        for sid in {s for i, s in (was.items() ^ self._open_asks.items()) if s}:
            r = c.execute(_PERM_IID_SQL, (sid, sid[:8])).fetchone()
            if r is not None and r[0] is not None:
                iids.add(r[0])
        return {"perms"}, iids

    def fail(self):
        """회차가 넘어졌다 — 연결과 바탕을 버린다. 바탕을 잡은 뒤였으면 `ALL` 로 한 번 올려 화면이 다시 받게 한다.

        `_lock` 을 쥔다 — 요청 스레드도 `stamp(sync=True)` 로 같은 연결을 쓰니, 쓰는 도중에 닫지 않게."""
        with self._lock:
            had = self._jseq is not None
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error:
                    pass
            self._conn = self._dv = self._key = self._jseq = self._decs = self._answered = self._open_asks = None
            self._asks = []
        if had:
            self._push({ALL}, ())

    def stamp(self, sync=False):
        """(boot, seq). `sync` 면 먼저 한 회차를 돌려 스레드가 아직 못 본 커밋도 번호에 넣는다(그리기 직전 몫)."""
        if sync:
            try:
                self.poll()
            except Exception:  # noqa: BLE001 — 그리기를 막지 않는다. 다음 회차가 다시 잰다
                pass
        with self._cond:
            return self.boot, self.seq

    def since(self, seq, boot):
        """`seq` 뒤에 쌓인 것의 합. 기동이 다르거나 고리 밖·앞선 번호면 `kinds=[ALL]`."""
        with self._cond:
            out = {"boot": self.boot, "seq": self.seq, "kinds": [], "iids": []}
            if (boot != self.boot or seq < 0 or seq > self.seq
                    or (self._ring and seq < self._ring[0][0] - 1) or (not self._ring and seq < self.seq)):
                out["kinds"] = [ALL]
                return out
            k, i = set(), set()
            for s, kk, ii in self._ring:
                if s > seq:
                    k |= kk
                    i |= ii
            out["kinds"], out["iids"] = sorted(k), sorted(i)
            return out

    def wait(self, seq, boot, timeout):
        """번호가 `seq` 에서 움직이거나 기동이 다르면 True, `timeout` 초 동안 그대로면 False."""
        with self._cond:
            return self._cond.wait_for(lambda: boot != self.boot or self.seq != seq, timeout)


_IDLE = Watcher("", boot=BOOT)   # 감시기를 안 띄운 프로세스(시험·도구) — seq 0 에 머문다
_W = None
# `on_change` 로 건 콜백. 띄운 감시기는 이 목록 자체를 `on_dv` 로 쥔다 — 감시기 앞뒤 어느 쪽에서 걸어도 닿는다.
_ON = []
_LOST = []                       # `lost_from` 으로 건 함수 — `_ON` 과 같이 감시기가 목록 자체를 쥔다
# 요청 들머리에 잡은 번호(`begin`). 화면은 DB 를 다 읽은 뒤에 `<body>` 를 그리므로, 그 끝에서 재면 그리는 사이에
# 커밋된 쓰기를 「본 것」으로 싣고도 그리지 않는다 — 첫 긴 대기가 그 쓰기를 영영 안 민다.
_REQ = threading.local()


def current():
    """띄운 감시기, 없으면 빈 감시기 `_IDLE`."""
    return _W if _W is not None else _IDLE


def stamp():
    """(boot, seq) — 셸이 그리는 화면이 `<body>` 에 싣는다.

    요청 안이면 `begin` 이 들머리에 잡은 값을 그대로 낸다. 요청 밖(CLI·시험)이면 지금 잰다. 감시기가 없으면 파일을
    열지 않고 `(BOOT, 0)`."""
    held = getattr(_REQ, "held", None)
    if held is not None:
        return held
    if _W is None:
        return BOOT, 0
    return _W.stamp(sync=True)


def begin():
    """요청 들머리 — 지금 번호를 잡아 둔다(sync). 앞선 POST 가 커밋한 자기 쓰기는 여기서 이미 잡히고(깜빡임 없음),
    그리는 사이에 커밋된 쓰기는 번호 밖이라 첫 긴 대기가 곧바로 민다. DB 번호(`dv_key`)도 같은 회차에서 함께 잡는다."""
    _REQ.held = _REQ.dv = None
    if _W is None:
        _REQ.held = BOOT, 0
        return
    _REQ.held, _REQ.dv = _W.snap()


def end():
    """요청 끝 — 잡아 둔 번호를 버린다(같은 스레드의 다음 요청·도구에 새지 않게)."""
    _REQ.held = _REQ.dv = None


def dv_key():
    """DB 번호 (연결 회차, data_version) — 미리 짓기가 지어 둔 본문이 낡았는지 가른다(이슈 #20060 판 3).

    요청 안이면 `begin` 이 번호(`held`)와 같은 회차에 잡은 값을 낸다. 요청 밖이면 감시기의 지금 값(sync 없음),
    감시기가 없으면 None."""
    if getattr(_REQ, "held", None) is not None:
        return getattr(_REQ, "dv", None)
    return None if _W is None else _W.dv_key()


def on_change(fn):
    """dv 나 닿지 않는 PC 가 바뀐 회차마다 `fn(dv_key)` 를 부르게 건다. 감시기를 띄우기 전에 걸어도 된다. 예외는 감시기가 삼킨다."""
    _ON.append(fn)
    return fn


def lost_from(fn):
    """닿지 않는 PC 의 이름들을 내는 `fn()` 을 건다(이슈 #20676). 회차마다(0.5초, 요청 들머리) 부르니 싸야 한다."""
    _LOST.append(fn)
    return fn


def _loop(w, *, sleep=time.sleep):
    while True:
        try:
            w.poll()
        except Exception:  # noqa: BLE001 — 감시기는 죽지 않는다. 연결을 버리고 화면을 한 번 다시 받게 한다
            traceback.print_exc()
            w.fail()
        sleep(POLL_S)


def start_thread(path):
    """감시기를 세우고 데몬 스레드 `fresh-watcher` 로 돌린다."""
    global _W
    _W = Watcher(path, on_dv=_ON, lost=_LOST)
    th = threading.Thread(target=_loop, args=(_W,), name="fresh-watcher", daemon=True)
    th.start()
    return th


def move_mark(raw):
    """`/fresh?move=` 값을 정해진 낱말과 범위 안 정수로 다시 짓는다 — 받은 글을 되울리지 않는다.
    빈 값이면 `""`, 꼴이 틀리면 `"bad"` 하나."""
    if not raw:
        return ""
    if len(raw) > MOVE_MAX_LEN:
        return "bad"
    cells = [c.partition(":") for c in raw.split(",")]
    keys = [k for k, _, _ in cells]
    if keys not in (_MOVE_KEYS, _MOVE_KEYS + ["live"]):
        return "bad"
    page, how, bf, paint, ttfb, *rest = (v for _, _, v in cells)
    if page not in MOVE_PAGES or how not in MOVE_HOWS or bf not in ("0", "1"):
        return "bad"
    live = ""
    if rest:                                             # 꼬리 live 는 `stage-*` 줄에서만(판 3 — 살아 있는 칸 수)
        v = rest[0]
        if not how.startswith("stage-") or not (v.isascii() and v.isdigit() and len(v) <= 2):
            return "bad"
        live = f",live:{int(v)}"
    if how == "stage-lost" and (page, paint, ttfb) != ("other", "-", "-"):   # 앱 버려짐 줄은 칸이 없어 그림·첫바이트가 없다
        return "bad"
    ms = []
    for v in (paint, ttfb):
        if v == "-":
            ms.append(v)
        elif v.isascii() and v.isdigit() and len(v) <= 6 and int(v) <= MOVE_MAX_MS:   # isdecimal 은 전각 숫자를 받는다
            ms.append(str(int(v)))
        else:
            return "bad"
    return f"page:{page},how:{how},bf:{bf},paint:{ms[0]},ttfb:{ms[1]}{live}"


def reply(q, w=None, slots=None, *, budget=WAIT_S):
    """`GET /fresh` 의 답 `(code, dict | None)`. `q` 는 `parse_qs` 꼴.

    곧바로 묻기(`wait` 없음)는 `since` 뒤의 합 + `wait=1`. 긴 대기(`wait=1`)는 자리를 못 잡으면 곧바로 `wait=0`
    (화면은 짧은 묻기로 내린다), 잡으면 `budget` 초까지 기다려 안 바뀌면 `(304, None)`."""
    w = current() if w is None else w
    slots = SLOTS if slots is None else slots
    raw = (q.get("since") or [""])[0]
    seq = int(raw) if raw.isdecimal() and len(raw) < 12 else -1
    boot = (q.get("boot") or [""])[0]
    if (q.get("wait") or [""])[0] != "1":
        return 200, dict(w.since(seq, boot), wait=1)
    if not slots.acquire(blocking=False):
        return 200, dict(w.since(seq, boot), wait=0)
    try:
        if not w.wait(seq, boot, budget):
            return 304, None
        return 200, dict(w.since(seq, boot), wait=1)
    finally:
        slots.release()
