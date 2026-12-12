"""트랜잭션 상태 기계(이슈 #20183 설계 5.1·5.2, 판 2) — 연결마다 반영 대기·모름·자동 롤백 시계·한 번 보일 알림·변경 목록을 쥔다.

사용자 요청은 모두 `Tx.call` 을 지나 다리(`dbb_bridge.Bridge`)로 간다. 다리는 늦은 답(`on_late`)과 다리 죽음(`on_dead`)을 알리고
반영 대기가 있으면(`held()`) 다리를 내리지 않는다. 잠금은 `RLock` 하나이고 **다리 호출은 늘 잠금 밖**이다 —
다리는 `_life` 를 쥔 채 `hold()` 를 부르므로 `held()` 는 잠금 없이 답한다(잡힌 연결 집합을 통째로 바꿔 끼운다).

「잡힘」 = 반영 대기(`pending`, 다리가 마지막으로 알린 값)이거나 모름(`unknown_id`, 시간 초과로 결과를 모르는 쓰기). 애매하면 반영 대기로 둔다.
잡힌 연결은 `<자리>/pending.json` 에 `{연결 id: 켜진 시각}` 으로 적어 두고, 관제소가 다시 뜨면 그 연결에 「다시 떠서 롤백됐다」를 한 번 보인다.
디스크는 첫 `Tx(...)` 때만 건드린다(import 는 아무것도 하지 않는다).
"""
import datetime
import json
import os
import threading
import time

import dbb_bridge
import dbb_store

IDLE_MS = 300_000
TX_MS = 30_000
SYNC_MS = 2 * 60 * 60 * 1000
CHANGES_MAX = 200
PENDING = "pending.json"                      # {연결 id: 켜진 시각 ISO}
TX_END_TEXT = {"commit": "앞선 변경 커밋됨", "rollback": "앞선 변경 롤백됨"}
STILL_OPEN_TEXT = "엔진이 트랜잭션이 아직 열려 있다고 한다 — 반영 대기 그대로"
ENGINE_ROLLBACK_TEXT = "엔진이 전체를 롤백했다 — 반영 안 된 변경이 모두 사라졌다"
LOST_TEXT = "다리가 멈춰 반영 안 된 변경이 사라졌다 — DB 가 롤백한다"
UNCERTAIN_TAIL = " · 앞 요청의 결과를 몰라 무엇이 되돌려졌는지는 확실하지 않다"
LATE_TEXT = {"not-run": "확인했다 — 앞 요청은 실행되지 않았다. 값은 그대로다",
             "failed": "확인했다 — 앞 요청은 실패했다",            # + ": <엔진 글>"
             "committed": "확인했다 — 늦게 온 커밋이 반영됐다", "rolled-back": "확인했다 — 늦게 온 롤백이 끝났다",
             "nothing": "확인했다 — 반영할 변경이 없었다", "done": "확인했다 — 앞 요청이 늦게 실행됐다. 반영 대기다"}
DDL_COMMITTED_TEXT = "엔진이 바로 커밋했다 — 롤백으로 되돌릴 수 없다"
DDL_COMMITTED_HELD_TAIL = " · 앞선 반영 대기도 함께 커밋됐다"
DDL_FAILED_COMMITTED_TEXT = "DDL 은 실패했지만 엔진이 앞선 변경을 이미 커밋했다"
DDL_FAILED_MAYBE_TEXT = "DDL 이 실패했다 — 앞선 변경이 커밋됐는지 엔진이 알려 주지 않아 반영 대기로 둔다"
AUTOCOMMIT_RESET_TEXT = "autocommit 이 켜져 있어 다시 껐다"
AUTOCOMMIT_COMMITTED_TAIL = " — 앞선 반영 대기는 엔진이 커밋했다"
_END_REASON = {"auto": "auto-rollback", "lost": "lost", "restart": "lost"}


# ---------------------------------------------------------------- 글

def idle_ms_from_env(env=None) -> int:
    """env `WATCHDOG_DBBENCH_IDLE_MS` 가 1000 이상 정수면 그 값, 아니면 `IDLE_MS`."""
    e = os.environ if env is None else env
    try:
        n = int(str(e.get("WATCHDOG_DBBENCH_IDLE_MS", "")).strip())
    except ValueError:
        return IDLE_MS
    return n if n >= 1000 else IDLE_MS


def span_text(ms) -> str:
    """300000 → 「5분」, 3000 → 「3초」, 90000 → 「1분 30초」."""
    m, s = divmod(max(0, int(round(ms / 1000))), 60)
    parts = [f"{m}분"] if m else []
    if s or not m:
        parts.append(f"{s}초")
    return " ".join(parts)


def auto_text(idle_ms, uncertain) -> str:
    text = f"자동 롤백했다 — {span_text(idle_ms)} 동안 손대지 않아 반영 안 된 변경을 되돌렸다"
    return text + UNCERTAIN_TAIL if uncertain else text


def restart_text(since_iso) -> str:
    try:
        shown = datetime.datetime.fromisoformat(str(since_iso)).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        shown = str(since_iso)
    return f"관제소가 다시 떠서 반영 안 된 변경이 롤백됐다(켜진 시각 {shown})"


def query_notice(kind, tx_end, result, was_held) -> str:
    """쿼리 한 번 뒤 결과 위에 보일 한 줄(규칙 4·5). 없으면 빈 글.

    `result` 는 성공이면 다리 결과, 오류면 오류 칸(`message` 가 있다)이다. 경로가 맨 위 `tx_pending` 을 합쳐 넘긴다 —
    「지금 안 잡힘」은 `not result.get("tx_pending")` 이다. `was_held` 는 보내기 전 그 연결이 잡혀 있었나.
    """
    r = result or {}
    failed = "message" in r or r.get("ok") is False
    if r.get("tx_open") is True:
        return STILL_OPEN_TEXT
    if kind == "tx-end" and was_held and not failed and not r.get("tx_pending"):   # 실패한 COMMIT 은 「커밋됨」이 아니다
        return TX_END_TEXT.get(tx_end, "")
    if r.get("autocommit_reset"):
        return AUTOCOMMIT_RESET_TEXT + (AUTOCOMMIT_COMMITTED_TAIL if r.get("committed_before") else "")
    if r.get("committed_before"):
        return DDL_FAILED_COMMITTED_TEXT
    if r.get("maybe_committed"):
        return DDL_FAILED_MAYBE_TEXT
    if kind == "ddl-autocommit" and not failed:
        return DDL_COMMITTED_TEXT + (DDL_COMMITTED_HELD_TAIL if was_held else "")
    return ""


# ---------------------------------------------------------------- 상태

class _Conn:
    __slots__ = ("pending", "unknown_id", "unknown_since", "last_applied_id", "idle_deadline", "busy", "notices",
                 "held_since", "changes", "changes_total", "writes_inflight", "rolling", "last_end_cause")

    def __init__(self):
        self.pending = False
        self.unknown_id = None
        self.unknown_since = None
        self.last_applied_id = 0
        self.idle_deadline = None
        self.busy = 0
        self.notices = []
        self.held_since = None
        self.changes = []                 # [(요청 id, 변경 dict)] — 앞이 오래된 것
        self.changes_total = 0
        self.writes_inflight = 0
        self.rolling = False
        self.last_end_cause = None        # auto·lost·restart — 알림 줄과 따로 둔다(화면이 알림을 먼저 꺼내도 end 가 읽는다)

    def held(self) -> bool:
        return self.pending or self.unknown_id is not None


class _Sent:
    __slots__ = ("conn_id", "op", "write", "change", "internal", "left")

    def __init__(self, conn_id, op, write, change, internal):
        self.conn_id = conn_id
        self.op = op
        self.write = write
        self.change = change
        self.internal = internal
        self.left = False                 # 시간 초과로 떠났다 — 늦은 답을 기다린다


class Tx:
    """연결마다 트랜잭션 상태. `bridge` 는 인자 없는 함수(→ `Bridge`), `place` 기본 `dbb_store.base_dir()`.

    `tick_every` 초마다 똑딱 스레드가 `tick()` 을 부른다(0 이면 스레드 없음 — 시험이 직접 부른다).
    """

    def __init__(self, bridge, *, idle_ms=None, clock=time.monotonic, wall=time.time, place=None, tick_every=1.0):
        self._bridge = bridge
        self._idle_ms = idle_ms_from_env() if idle_ms is None else idle_ms
        self._clock = clock
        self._wall = wall
        self._place = dbb_store.base_dir() if place is None else place
        self._lock = threading.RLock()
        self._conns = {}
        self._sent = {}
        self._held_ids = frozenset()      # 잠금 없이 읽는다 — 잠금 아래서 통째로 바꿔 끼운다
        self._stop = threading.Event()
        self._load_restart()
        if tick_every:
            threading.Thread(target=self._tick_loop, args=(tick_every,), daemon=True, name="dbbench-tx").start()

    # ------------------------------------------------------------ 바깥 얼굴

    def call(self, conn_id, op, *, conn=None, exec_ms, write, change=None, on_id=None, **args) -> dict:
        """사용자 요청 하나 — 다리 응답 dict 전체(ok 참·거짓 모두)를 돌려준다. 다리 예외에는 `unknown`(결과를 모르는 쓰기)을 단다."""
        bridge = self._bridge()
        with self._lock:
            cs = self._conn(conn_id)
            cs.busy += 1
            if write:
                cs.writes_inflight += 1
            if cs.held():
                cs.idle_deadline = self._clock() + self._idle_ms / 1000
        box = {}

        def wrapped(rid):
            with self._lock:
                self._sent[rid] = _Sent(conn_id, op, write, change, internal=False)
                box["rid"] = rid
            if on_id is not None:
                on_id(rid)
        keep = False
        try:
            resp = bridge.call(op, conn_id=conn_id, conn=conn, exec_ms=exec_ms, on_id=wrapped, **args)
        except dbb_bridge.BridgeTimeout as e:
            keep = True
            e.unknown = bool(write)
            self._left(cs, conn_id, e.req_id, write)
            raise
        except dbb_bridge.BridgeDead as e:
            e.unknown = bool(write) and "rid" in box          # 줄을 쓰기 전에 죽었으면 보내지 않은 것이다
            raise
        except dbb_bridge.BridgeError as e:
            e.unknown = False
            raise
        else:
            with self._lock:
                self._apply(cs, box.get("rid", resp.get("id", 0)), resp, write=write, change=change)
                self._sync_held()
            return resp
        finally:
            with self._lock:
                cs.busy -= 1
                if write:
                    cs.writes_inflight -= 1
                rid = box.get("rid")
                if rid is not None and not keep:
                    self._sent.pop(rid, None)
                if cs.held():
                    cs.idle_deadline = self._clock() + self._idle_ms / 1000

    def end(self, conn_id, op) -> dict:
        """사용자 commit·rollback. 응답에 `reason` 을 단다 — 반영할 것이 없었으면 까닭(`auto-rollback`·`lost`·`nothing`), 아니면 None."""
        resp = dict(self.call(conn_id, op, write=True, exec_ms=TX_MS))
        reason = None
        if resp.get("ok") and not (resp.get("result") or {}).get("was_pending"):
            with self._lock:
                cs = self._conns.get(conn_id)
                reason = _END_REASON.get(cs.last_end_cause if cs else None, "nothing")
        resp["reason"] = reason
        return resp

    def rollback_quiet(self, conn_id) -> bool:
        """연결을 고치거나 지우기 전 내부 롤백(알림 없음). 실패·시간 초과·다리 오류면 False."""
        resp = self._internal(conn_id, "rollback", TX_MS)
        return bool(resp and resp.get("ok"))

    def state(self, conn_id) -> dict:
        """띠를 그릴 한 연결의 상태 — 알림은 꺼낸다(한 번만 보인다)."""
        with self._lock:
            cs = self._conns.get(conn_id)
            if cs is None:
                return {"pending": False, "unknown": False, "unknown_since": None, "idle_ms_left": None,
                        "notices": [], "changes": [], "changes_total": 0}
            notices, cs.notices = cs.notices, []
            left = None
            if cs.held() and cs.idle_deadline is not None:
                left = max(0, int(round((cs.idle_deadline - self._clock()) * 1000)))
            return {"pending": bool(cs.pending), "unknown": cs.unknown_id is not None, "unknown_since": cs.unknown_since,
                    "idle_ms_left": left, "notices": notices, "changes": [dict(c) for _rid, c in cs.changes],
                    "changes_total": cs.changes_total}

    def snapshot(self, conn_id=None) -> dict:
        """잡힌 연결과 알림 있는 연결 전부(+ `conn_id`)의 `state`."""
        with self._lock:
            ids = [cid for cid, cs in self._conns.items() if cs.held() or cs.notices]
            if conn_id is not None and conn_id not in ids:
                ids.append(conn_id)
            return {"conns": {cid: self.state(cid) for cid in ids}}

    def held(self) -> set:
        """반영 대기이거나 모름인 연결 id. 잠금을 잡지 않는다(다리가 `_life` 를 쥔 채 부른다)."""
        return set(self._held_ids)

    def tick(self, now=None) -> list:
        """기한이 지난 잡힌 연결에 내부 rollback 을 보낸다(데몬 스레드). 보낸 연결 id 를 돌려준다."""
        now = self._clock() if now is None else now
        fire = []
        with self._lock:
            for cid, cs in self._conns.items():
                if (cs.held() and cs.busy == 0 and not cs.rolling and cs.idle_deadline is not None
                        and now >= cs.idle_deadline):
                    cs.rolling = True
                    fire.append((cid, cs.unknown_id is not None))
        for cid, uncertain in fire:
            threading.Thread(target=self._auto_rollback, args=(cid, uncertain), daemon=True,
                             name="dbbench-autorb").start()
        return [cid for cid, _u in fire]

    def on_late(self, resp) -> None:
        """시간 초과로 떠난 요청의 늦은 답(다리 읽는 스레드가 잠금 없이 부른다)."""
        rid = resp.get("id")
        with self._lock:
            sent = self._sent.pop(rid, None)
            if sent is None:
                return
            cs = self._conns.get(sent.conn_id)
            if cs is None:
                return
            self._apply(cs, rid, resp, write=sent.write, change=None)
            if sent.write and not sent.internal:
                outcome = _late_outcome(sent.op, resp)
                text = LATE_TEXT[outcome]
                if outcome == "failed":
                    msg = str((resp.get("error") or {}).get("message") or "")
                    text = f"{text}: {msg}" if msg else text
                self._notice(cs, "late", text)
                if outcome in ("not-run", "failed"):
                    self._drop_change(cs, rid)
                elif outcome == "done":
                    self._attach(cs, rid, sent.change, resp.get("result") or {})
            self._sync_held()

    def on_dead(self) -> None:
        """다리가 뜻밖에 끝났다(읽는 스레드가 걸린 요청을 깨우기 전에 부른다). 잡힌 연결과 쓰기가 돌던 연결에 알림을 단다."""
        with self._lock:
            for cs in self._conns.values():
                held = cs.held()
                if held or cs.writes_inflight > 0:
                    sure = held and cs.unknown_id is None and cs.writes_inflight == 0   # 커밋·쓰기가 돌던 중이면 모름(5.2)
                    self._notice(cs, "lost", LOST_TEXT if sure else LOST_TEXT + UNCERTAIN_TAIL)
                    cs.last_end_cause = "lost"
                cs.pending = False
                cs.unknown_id = None
                cs.unknown_since = None
                cs.changes = []
                cs.changes_total = 0
            for rid in [rid for rid, s in self._sent.items() if s.left]:
                del self._sent[rid]           # 죽은 다리의 늦은 답은 오지 않는다
            self._sync_held()

    def drop(self, conn_id) -> None:
        """지운 연결을 잊는다."""
        with self._lock:
            self._conns.pop(conn_id, None)
            for rid in [rid for rid, s in self._sent.items() if s.conn_id == conn_id]:
                del self._sent[rid]
            self._sync_held()

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------ 안쪽

    def _conn(self, conn_id) -> _Conn:
        cs = self._conns.get(conn_id)
        if cs is None:
            cs = self._conns[conn_id] = _Conn()
        return cs

    def _now_iso(self) -> str:
        return datetime.datetime.fromtimestamp(self._wall()).isoformat(timespec="seconds")

    def _notice(self, cs, kind, text):
        cs.notices.append({"kind": kind, "text": text})

    def _apply(self, cs, rid, resp, *, write, change):
        """잠금 아래 — 답 하나를 반영한다. 옛 답의 `tx_pending` 은 버리고, 모름은 그 id 이상의 답이 풀어 준다."""
        was_held = cs.held()
        if rid > cs.last_applied_id:
            cs.last_applied_id = rid
            if "tx_pending" in resp:
                cs.pending = bool(resp.get("tx_pending"))
        if cs.unknown_id is not None and rid >= cs.unknown_id:
            cs.unknown_id = None
            cs.unknown_since = None
        if not resp.get("ok") and (resp.get("error") or {}).get("rolled_back") and was_held:
            self._notice(cs, "engine", ENGINE_ROLLBACK_TEXT)
        if resp.get("ok") and write and change is not None and cs.pending:
            self._attach(cs, rid, change, resp.get("result") or {})
        if not cs.held():
            cs.changes = []
            cs.changes_total = 0

    def _attach(self, cs, rid, change, result, *, unknown=False):
        """변경 목록에 붙인다 — 이미 있으면(모름으로 붙었던 것) `unknown` 표지만 뗀다. `sql` 이 비면 다리 결과로 채운다."""
        for _rid, c in cs.changes:
            if _rid == rid:
                c.pop("unknown", None)
                return
        if change is None or not cs.held():
            return
        c = dict(change)
        if c.get("sql") is None and result.get("sql") is not None:
            c["sql"] = result["sql"]
        if unknown:
            c["unknown"] = True
        cs.changes.append((rid, c))
        cs.changes_total += 1
        if len(cs.changes) > CHANGES_MAX:
            del cs.changes[:len(cs.changes) - CHANGES_MAX]

    def _drop_change(self, cs, rid):
        n = len(cs.changes)
        cs.changes = [(r, c) for r, c in cs.changes if r != rid]
        if len(cs.changes) < n:
            cs.changes_total = max(0, cs.changes_total - 1)

    def _left(self, cs, conn_id, rid, write):
        """시간 초과로 떠났다. 쓰기이고 아직 늦은 답으로 풀리지 않았으면 모름으로 두고 `tx_state` 로 다시 맞춘다."""
        with self._lock:
            sent = self._sent.get(rid)
            if sent is None:
                return                        # 그 사이 늦은 답이 왔다
            sent.left = True
            if not write:
                return
            cs.unknown_id = rid if cs.unknown_id is None else max(cs.unknown_id, rid)
            if cs.unknown_since is None:
                cs.unknown_since = self._now_iso()
            self._attach(cs, rid, sent.change, {}, unknown=True)
            self._sync_held()
        threading.Thread(target=self._internal, args=(conn_id, "tx_state", SYNC_MS), daemon=True,
                         name="dbbench-sync").start()

    def _internal(self, conn_id, op, exec_ms, then=None):
        """내부 요청(다시 맞추기·자동 롤백·조용한 롤백) — 활동이 아니라 시계를 다시 걸지 않는다. 다리 오류면 None."""
        box = {}

        def on_id(rid):
            with self._lock:
                self._sent[rid] = _Sent(conn_id, op, False, None, internal=True)
                box["rid"] = rid
        keep = False
        try:
            resp = self._bridge().call(op, conn_id=conn_id, exec_ms=exec_ms, on_id=on_id)
        except dbb_bridge.BridgeTimeout as e:
            keep = True
            with self._lock:
                sent = self._sent.get(e.req_id)
                if sent is not None:
                    sent.left = True
            return None
        except dbb_bridge.BridgeError:
            return None
        finally:
            if not keep and "rid" in box:
                with self._lock:
                    self._sent.pop(box["rid"], None)
        with self._lock:
            cs = self._conns.get(conn_id)
            if cs is not None:
                self._apply(cs, box.get("rid", resp.get("id", 0)), resp, write=False, change=None)
                if then is not None:
                    then(cs, resp)
                self._sync_held()
        return resp

    def _auto_rollback(self, conn_id, uncertain):
        def then(cs, resp):
            if resp.get("ok") and (resp.get("result") or {}).get("was_pending"):
                self._notice(cs, "auto", auto_text(self._idle_ms, uncertain))
                cs.last_end_cause = "auto"
        resp = None
        try:
            resp = self._internal(conn_id, "rollback", SYNC_MS, then=then)
        finally:
            with self._lock:
                cs = self._conns.get(conn_id)
                if cs is not None:
                    cs.rolling = False
                    if (resp is None or not resp.get("ok")) and cs.held():
                        cs.idle_deadline = self._clock() + self._idle_ms / 1000

    def _tick_loop(self, every):
        while not self._stop.wait(every):
            try:
                self.tick()
            except Exception:          # noqa: BLE001 — 똑딱 스레드는 죽지 않는다
                pass

    # ------------------------------------------------------------ pending.json

    def _sync_held(self):
        """잠금 아래 — 잡힘이 바뀌었으면 `held_since`·시계·`pending.json` 을 고친다."""
        old = self._held_ids
        now = frozenset(cid for cid, cs in self._conns.items() if cs.held())
        if now == old:
            return
        for cid in now - old:
            cs = self._conns[cid]
            cs.held_since = self._now_iso()
            cs.last_end_cause = None
            if cs.idle_deadline is None:
                cs.idle_deadline = self._clock() + self._idle_ms / 1000
        for cid in old - now:
            cs = self._conns.get(cid)
            if cs is not None:
                cs.held_since = None
                cs.idle_deadline = None
        self._held_ids = now
        self._write_pending({cid: self._conns[cid].held_since for cid in sorted(now)})

    def _write_pending(self, data):
        try:
            dbb_store.ensure_dir(self._place)
            dbb_store._write(self._place, PENDING, data)
        except OSError:
            pass                              # 파일을 못 써도 요청은 그대로 간다 — 재시작 알림 하나를 잃을 뿐이다

    def _load_restart(self):
        p = os.path.join(self._place, PENDING)
        try:
            with open(p, "rb") as f:
                raw = f.read()
        except FileNotFoundError:
            return
        except OSError:
            return
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            data = None
        if isinstance(data, dict):
            for cid, since in data.items():
                cs = self._conn(str(cid))
                self._notice(cs, "restart", restart_text(since))
                cs.last_end_cause = "restart"
        self._write_pending({})


def _late_outcome(op, resp) -> str:
    if not resp.get("ok"):
        return "not-run" if (resp.get("error") or {}).get("expired") else "failed"
    if op in ("commit", "rollback"):
        if not (resp.get("result") or {}).get("was_pending"):
            return "nothing"
        return "committed" if op == "commit" else "rolled-back"
    return "done"
