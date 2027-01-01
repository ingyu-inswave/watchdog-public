"""한눈 알림(이슈 #20886) — 이 관제소의 처리 중 수, PC 부하, 결정 수를 켠 폰의 알림 한 장에 보낸다. 설계: specs/2027-01-01-glance-note-20886-design.md.

관제소끼리는 서로 모르므로 저마다 제 몫만 모으고(`facts`), 폰이 관제소별로 적어 두었다가 모아 그린다. 켠 폰은 표 `glance_phone` 의 한 행이다.
정도는 상태 표시줄의 답 그대로다 — 앱의 부하 띠와 알림이 다른 말을 하지 않게. 모르는 수는 0 으로 적지 않고 칸을 뺀다.

데몬 스레드 `glance`(`Worker`)가 20초마다 켠 폰을 본다. 지문(`mark`)이 바뀌었으면 그 폰에 보낸 지 5분 뒤에, 안 바뀌었어도 30분이면 보낸다.
모르게 된 것(못 센 처리 중 수, 아직 안 잰 PC)은 바뀐 것이 아니다."""
import datetime
import json
import math
import sys
import threading
import time

import applink
import apppush
import notify
import tracker

# 모두 안전 막이라 설정으로 빼지 않는다
RUN_KEEP_SEC = 60       # 센 처리 중 수를 다시 쓰는 동안 — 한 번 세는 데 CPU 0.2~0.9초가 든다
RUN_RETRY_SEC = 10      # 못 센 뒤 다시 세기까지 — 폰이 새로 고침을 되풀이해 눌러도 그때마다 세지 않는다

TICK_SEC = 20
NEAR_SEC = 3            # 새 세션 목록을 기다리는 동안의 간격
GAP_SEC = 300           # 한 폰에 보내는 간격, 진 뒤 다시 보내기까지, 스레드가 처리 중 수를 다시 세는 간격
ALIVE_SEC = 1800        # 안 바뀌어도 이만큼마다 보낸다 — 폰은 60분 동안 글이 없으면 「소식 없음」으로 적는다
SHOWN_SEC = 65 * 60    # 이 안에 글을 받은 폰만 PC 를 보이는 것으로 친다 — 폰이 회색으로 바꾸는 60분에 점검 한 번(5분)을 더했다
LIST_OLD_SEC = 30       # 콘솔이 떠 처음 셀 때 그대로 써도 되는 세션 목록의 나이
LIST_WAIT_SEC = 180     # 새 목록이 안 오면 있는 것으로 센다

_ASK = object()         # `facts` 의 `run` 을 안 줬다 — None 은 「모른다」다
_RUN = None             # 마지막으로 센 것 `(epoch 초, 수, 낌새)`, 못 셌으면 수가 None. 낌새(`menucount.issue_mark`)는 그 수에 확실히 든 것까지고, 모르면 None.
#                         끝점과 스레드가 함께 쓴다
_RUN_LOCK = threading.Lock()        # 폰 여럿이 함께 물어도 한 번만 센다


# ── 모으기 ───────────────────────────────────────────────────────────────────────────────────

def _count(conn, t, mark=None):
    """지금 세어 적어 둔다 → 수, 못 세면 None. `_RUN_LOCK` 을 쥔 채 부른다."""
    global _RUN
    try:
        import menucount        # 늦게 싣는다 — `shown` 만 쓰는 쪽이 화면 모듈을 끌고 오지 않게
        n = menucount.run_count(conn)
    except Exception as e:  # noqa: BLE001 — 못 세어도 나머지 값은 간다
        print(f"[glance] 처리 중 수를 못 셌다: {type(e).__name__}", file=sys.stderr)
        n = None
    _RUN = (t, n, mark)
    return n


def _run_now(conn, now):
    """처리 중 수, 못 세면 None. 세션 목록이 묵었을 수 있어 낌새는 안 적는다 — 스레드가 제 차례에 한 번 더 센다."""
    t = int(now.timestamp())        # 보낸 때(`sent_at`)도 초까지라 5분이 함께 찬다
    with _RUN_LOCK:
        if _RUN and 0 <= t - _RUN[0] < (RUN_RETRY_SEC if _RUN[1] is None else RUN_KEEP_SEC):
            return _RUN[1]
        return _count(conn, t)


def _pc(p):
    """`statusbar.glance_load` 의 하나를 약속한 꼴로."""
    if "x" not in p:
        return {"n": p["name"], "off": int((p["last"] or 0) * 1000)}
    out = {"n": p["name"], "x": math.floor(p["x"] * 10 + 0.5) / 10, "lv": p["lv"]}
    if p["mem"]:
        out["m"], out["mlv"] = p["mem"]
    if p["disk"] and p["disk"][1] == "stop":        # 디스크는 위험할 때만 말한다
        out["d"], out["dlv"] = p["disk"]
    return out


def facts(conn, now, run=_ASK):
    """폰에 보낼 값 `{"at", "run"?, "pcs", "dec"?, "dec_at"?}` — 칸의 뜻은 설계서 4.1. `now` 는 모으기 직전의 때(datetime)다. 폰은 더 이른 것을
    버리므로 모은 뒤의 때를 넘기지 않는다. `run` 을 주면 세지 않고 그것을 쓰고(None 이면 모르는 것이라 칸이 빠진다), 안 주면 60초 안에 센 것이나 지금 센 것이다.
    아직 안 잰 PC 는 `pcs` 에서 빠지고 이름이 `wait` 에 든다 — 그 칸은 폰에 안 간다."""
    return {**_facts(conn, now, run), **apppush.dec_count(conn)}


def _facts(conn, now, run=_ASK):
    """`facts` 에서 결정 수를 뺀 것 — 지문에 안 드는 수라 스레드는 보낼 때만 센다."""
    import boxstat
    import statusbar
    out = {"at": int(now.timestamp() * 1000)}
    if run is _ASK:
        run = _run_now(conn, now)
    if run is not None:
        out["run"] = run
    rows = statusbar.glance_load(boxstat.SAMPLER, now)
    out["pcs"] = [_pc(p) for p in rows if not p.get("wait")]
    if wait := [p["name"] for p in rows if p.get("wait")]:
        out["wait"] = wait
    return out


def _idle(p):
    return not ("off" in p or p["lv"] or p.get("mlv") or p.get("dlv"))


def doc(facts):
    """알림 글. `apppush.PLAIN_MAX` 를 넘으면 여유인 PC 를 뒤에서부터 빼고, 그래도 넘으면 나머지도 뒤에서부터 뺀다."""
    out = {"v": 1, "op": "glance", **facts, "pcs": list(facts["pcs"])}
    out.pop("wait", None)
    while out["pcs"] and len(apppush._plain(out)) > apppush.PLAIN_MAX:
        at = [i for i, p in enumerate(out["pcs"]) if _idle(p)] or [len(out["pcs"]) - 1]
        del out["pcs"][at[-1]]
    return out


def _was(old):
    """적어 둔 지문을 푼다. 비었거나 못 읽으면 None — 첫 글을 못 받은 폰으로 친다."""
    try:
        run, rows = json.loads(old)
        return [run, [p for p in rows if p[0]]]
    except (ValueError, TypeError, LookupError):
        return None


def mark(facts, old=""):
    """지문 — 처리 중 수와 PC 마다의 (이름, 부하의 정도, 메모리의 정도, 디스크가 위험한가, 못 읽나). 부하와 메모리의 숫자만 바뀐 것과 결정 수는 안 든다.
    `old` 는 그 폰에 앞서 보낸 지문이다. 처리 중 수를 모르는 글을 받은 폰은 앞의 수를 그대로 쓰므로 지문도 그 수를 잇는다."""
    run = facts.get("run", (_was(old) or [None])[0])
    return json.dumps([run, [[p["n"], p.get("lv", ""), p.get("mlv", ""), "d" in p, "off" in p] for p in facts["pcs"]]],
                      ensure_ascii=False, separators=(",", ":"))


def changed(facts, old):
    """`old`(그 폰에 보낸 지문)와 달라졌나. 모르게 된 것은 견주지 않는다 — 9 → 못 셈 → 9 가 두 번 바뀐 것이 되지 않게. 빈 `old` 는 첫 글을 못
    모은 폰이라 늘 달라진 것이다."""
    was = _was(old)
    if was is None:
        return True
    was[1] = [p for p in was[1] if p[0] not in facts.get("wait", ())]
    return json.loads(mark(facts, old)) != was


# ── 켠 폰 ────────────────────────────────────────────────────────────────────────────────────

def phone_act(conn, phone_id, data, now=None) -> tuple[int, dict]:
    """`POST /api/app/glance` 한 건 → (HTTP 코드, 답). 켜기, 새로 고침, 앱을 열 때가 모두 `on: true` 한 꼴이고 답에 지금 값을 싣는다."""
    on, pc = data.get("on"), data.get("pc")
    if type(on) is not bool or type(pc) is not bool:
        return 400, {"error": "input"}
    if not on:
        with applink.tx(conn):
            conn.execute("DELETE FROM glance_phone WHERE phone_id=?", (phone_id,))
        return 200, {"ok": True}
    now = now or datetime.datetime.now()
    at = now.isoformat(timespec="seconds")
    # 행을 먼저 적고 모은다 — 모으는 사이에 온 끄기가 지운 행을 되살리지 않게. `sent_at` 도 함께 적어 그 사이에 스레드가 따로 보내지 않는다
    with applink.tx(conn):
        conn.execute("INSERT INTO glance_phone(phone_id, pc, at, sent_at) SELECT id, ?, ?, ? FROM app_phone WHERE id=? AND off_at=''"
                     " ON CONFLICT(phone_id) DO UPDATE SET pc=excluded.pc, at=excluded.at", (pc, at, at, phone_id))
    got = facts(conn, now)
    with applink.tx(conn):        # 이 답이 그 폰의 첫 글이다
        conn.execute("UPDATE glance_phone SET sent_at=?, sent_print=? WHERE phone_id=?", (at, mark(got), phone_id))
    return 200, {"glance": {k: got[k] for k in ("at", "run", "pcs") if k in got}, **{k: got[k] for k in ("dec", "dec_at") if k in got}}


def shown(conn, now=None) -> bool:
    """이 관제소의 PC 부하를 보이는 폰이 있나 — 켠 폰 가운데 지금 보낼 수 있고(`applink.push_targets`) `SHOWN_SEC` 안에 글을 받은 폰만 친다.
    길이 막혀 못 받는 폰의 알림은 회색이라 PC 를 말하지 않는다. 그런 폰을 치면 과부하가 아무 데서도 안 울린다."""
    now = now or datetime.datetime.now()
    rows = conn.execute("SELECT sent_at FROM glance_phone WHERE pc=1"
                        f" AND phone_id IN (SELECT id FROM app_phone WHERE {applink.TARGET_WHERE})")
    return any(_within(now, r["sent_at"], SHOWN_SEC) for r in rows)


# ── 보내기 ───────────────────────────────────────────────────────────────────────────────────

def _within(now, at, sec):
    """`at`(ISO 글이나 datetime, 비었으면 거짓)에서 `sec` 초가 아직 안 지났나. 시계가 뒤로 갔으면 지난 것으로 친다."""
    if not at:
        return False
    at = datetime.datetime.fromisoformat(at) if isinstance(at, str) else at
    return 0 <= (now - at).total_seconds() < sec


class Worker:
    """한눈 알림 한 회차. 보낸 때와 지문은 표에 있어 콘솔이 다시 떠도 이어 간다.

    `send(글, 폰 번호들) -> 받은 폰 번호들`, `facts(conn, now, run)` 은 결정 수를 뺀 값, `mark(conn)` 은 이슈 셈의 낌새, `lists` 는 세션 목록
    손잡이(`menucount.SessionList`)다."""

    def __init__(self, send, *, facts=_facts, mark=None, lists=None):
        self._send, self._facts, self._mark, self._lists = send, facts, mark, lists
        self.waiting = False        # 새 세션 목록을 기다린다 — 고리가 곧 다시 부른다
        self._want = None           # 다시 세기로 한 `(이 때보다 늦게 모은 목록이라야 한다, 그때의 낌새)`
        self._failed = {}           # 폰 번호: 못 보낸 때

    def once(self, conn, now) -> str:
        """`idle` 켠 폰이 없다 · `same` 보낼 것이 없다 · `wait` 새 세션 목록을 기다린다 · `sent` 한 폰이라도 받았다 · `fail` 아무도 못 받았다."""
        self.waiting = False
        rows = conn.execute("SELECT phone_id, sent_at, sent_print FROM glance_phone"
                            f" WHERE phone_id IN (SELECT id FROM app_phone WHERE {applink.TARGET_WHERE})").fetchall()
        self._failed = {r["phone_id"]: self._failed[r["phone_id"]] for r in rows if r["phone_id"] in self._failed}
        if not rows:
            return "idle"
        # 보낼 때가 된 폰이 없으면 세지도 모으지도 않는다
        due = [r for r in rows if not _within(now, r["sent_at"], GAP_SEC) and not _within(now, self._failed.get(r["phone_id"]), GAP_SEC)]
        if not due:
            return "same"
        run = self._run(conn, now)
        if self.waiting:
            return "wait"
        got = self._facts(conn, now, run)
        due = [r for r in due if changed(got, r["sent_print"]) or not _within(now, r["sent_at"], ALIVE_SEC)]
        if not due:
            return "same"
        took = self._send(doc({**got, **apppush.dec_count(conn)}), {r["phone_id"] for r in due})
        at = now.isoformat(timespec="seconds")
        with applink.tx(conn):
            for r in due:
                if r["phone_id"] not in took:
                    self._failed[r["phone_id"]] = now
                    continue
                self._failed.pop(r["phone_id"], None)
                # 보내는 사이 폰이 새로 고쳤으면 그 답이 더 새것이라 덮지 않는다
                conn.execute("UPDATE glance_phone SET sent_at=?, sent_print=? WHERE phone_id=? AND sent_at=? AND sent_print=?",
                             (at, mark(got, r["sent_print"]), r["phone_id"], r["sent_at"], r["sent_print"]))
        return "sent" if took else "fail"

    def _run(self, conn, now):
        """처리 중 수, 모르면 None. 낌새가 바뀌었을 때만, 5분에 한 번까지 다시 센다. 세션 목록은 보는 창이 없으면 아무도 새로 안 모아, 세기 전에 새것을 청해
        받는다(`livewatch.Worker._look` 과 같다)."""
        import menucount
        t = int(now.timestamp())
        sign = (self._mark or menucount.issue_mark)(conn)
        with _RUN_LOCK:
            last = _RUN
        n = last and last[1]
        if last and (0 <= t - last[0] < GAP_SEC or (n is not None and last[2] == sign)):
            self._want = None
            return n
        if self._want is None:
            self._want = (t if last else t - LIST_OLD_SEC), sign        # 기다리는 사이 또 바뀌어도 미루지 않는다 — 바쁠 때 영영 못 센다
        need, sign = self._want
        lists = self._lists or menucount.SessionList
        started = lists.started()
        fresh = started is not None and started >= need
        if not fresh and 0 <= t - need < LIST_WAIT_SEC:
            if not lists.busy() and (started is None or t - started >= menucount.LIST_GAP_S):
                lists.refresh()
            self.waiting = True
            return n
        self._want = None
        with _RUN_LOCK:
            return _count(conn, t, sign if fresh else None)      # 묵은 목록으로 셌으면 낌새를 비워 5분 뒤 다시 센다


def _phones(doc, ids):
    """`Worker` 의 진짜 보내기. 발송처에서 앱을 뺐으면 안 보낸다(지켜보기와 같다)."""
    return apppush.glance(doc, ids) if "app" in notify.enabled_sinks() else set()


def _loop(worker, *, wait=time.sleep):
    wait(TICK_SEC)              # 수집기가 첫 값을 잴 동안
    while True:
        try:
            conn = tracker.connect()
            try:
                worker.once(conn, datetime.datetime.now().replace(microsecond=0))
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 고리는 죽지 않는다, 다음 회차로
            print(f"[glance] 회차 실패 — {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        wait(NEAR_SEC if worker.waiting else TICK_SEC)


def start_thread(send=_phones):
    """콘솔이 뜰 때 부른다 — 데몬 스레드 `glance`."""
    th = threading.Thread(target=_loop, args=(Worker(send),), name="glance", daemon=True)
    th.start()
    return th
