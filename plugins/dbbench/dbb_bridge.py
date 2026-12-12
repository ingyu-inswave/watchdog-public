"""Java 다리와 말하는 쪽(이슈 #20183 설계 4.3~4.5) — 콘솔 하나에 다리 프로세스 하나, 요청 한 줄에 응답 한 줄.

`BRIDGE_VERSION` 은 `jdbc/DbBridge.java` 의 `VERSION` 과 같아야 한다. 설치 명령이 컴파일한 다리의 `--version` 이 이 값일 때만
`classes/VERSION` 에 도장을 찍고, `dbb_drivers.bridge_problem` 이 다르면 재설치를 안내한다.

`Bridge` 는 요청 스레드(콘솔 `ThreadingHTTPServer`)마다 `call` 을 받는다. 잠금 아래서 id 를 늘리고 줄을 쓰므로 같은 연결의 줄 차례가
곧 id 차례다. 읽는 스레드 하나가 stdout 줄을 id 로 대기 칸에 짝짓고, stderr 스레드 하나가 늘 비워 끝 20줄만 쥔다.
비밀번호는 요청 줄(stdin)로만 가고 파이썬은 요청 글을 어디에도 적지 않는다.
"""
import collections
import io
import json
import subprocess
import threading
import time

BRIDGE_VERSION = "2"
LINE_CAP = 32 * 1024 * 1024 + 1024 * 1024   # 다리 상한 32MiB 위로 1MiB — 넘는 줄은 다리 고장
GRACE_MS = 15_000
READY_MS = 20_000
IDLE_SEC = 900
JVM_FLAGS = ("-Xmx512m", "-XX:+UseSerialGC", "-Dfile.encoding=UTF-8")
CANCEL_WAIT_MS = 5_000
STOP_WAIT_SEC = 15                           # Java EOF_DRAIN_MS(5초) + SHUTDOWN_MS(5초) + 여유 5초
LATE_KEEP = 50
TAIL_LINES = 20
_ERR_LINE_MAX = 64 * 1024                    # stderr 한 줄 읽기 상한 — 줄바꿈 없는 긴 글이 메모리를 먹지 않게
RESPAWN_HELD_MSG = ("다른 연결에 반영 안 된 변경이나 도는 요청이 있어 새 엔진을 싣지 못한다 — "
                    "커밋·롤백하거나 요청이 끝난 뒤 다시 해 달라")


class BridgeError(Exception):
    """다리 오류의 뿌리."""


class BridgeUnavailable(BridgeError):
    """409 — 설치·판 문제(글이 설치 명령을 안내한다)."""


class BridgeDead(BridgeError):
    """502 — 다리 프로세스가 죽었거나 줄이 깨졌다."""


class BridgeTimeout(BridgeError):
    """504 — `exec_ms + grace_ms` 안에 답이 없었다. 답은 늦게 오면 `Bridge.late()` 에 든다."""

    def __init__(self, req_id: int, message: str = ""):
        super().__init__(message or f"다리 응답이 오지 않았다(요청 {req_id})")
        self.req_id = req_id


def spawn_jvm(java: str, classpath: str):
    """다리 JVM 을 띄운다. 접속 정보·비밀번호는 argv 에 싣지 않는다(stdin 줄로만 간다)."""
    return subprocess.Popen([java, *JVM_FLAGS, "-cp", classpath, "DbBridge"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)


def installed_problem(site_java: str = ""):
    """기본 설치 점검 — `dbb_drivers.bridge_problem(engines=…)`. 띄우기 직전에만 부른다(jar 해시를 잰다)."""
    def check(engines):
        import dbb_drivers                 # dbb_drivers 가 이 모듈을 import 한다 — 늦게 불러 고리를 피한다
        return dbb_drivers.bridge_problem(site_java=site_java, engines=tuple(engines))
    return check


def engines_on_disk():
    """기본 「띄울 때 classpath 에 실릴 엔진」 — jar 가 다 있는 엔진(`dbb_drivers.engine_status` 의 ready)."""
    import dbb_drivers
    return frozenset(k for k, v in dbb_drivers.engine_status().items() if v.get("ready"))


def _buffered(stream):
    """bufsize=0 Popen 의 파이프는 raw 라 readline 이 한 바이트씩 읽는다 — 버퍼를 씌운다."""
    if isinstance(stream, io.RawIOBase):
        return io.BufferedReader(stream, 1 << 16)
    return stream


def _write_all(stream, data: bytes) -> None:
    """다 쓸 때까지 되풀이한다 — bufsize=0 파이프의 `write` 는 큰 줄의 일부만 쓰고 쓴 바이트 수를 돌려줄 수 있다."""
    view = memoryview(data)
    while view:
        n = stream.write(view)
        if not n:                        # None(막힘)·0 — 더 쓸 수 없다
            raise BrokenPipeError("다리 stdin 에 더 쓸 수 없다")
        view = view[n:]


def _encode(req: dict) -> bytes:
    try:
        text = json.dumps(req, ensure_ascii=False, separators=(",", ":"))
        return (text + "\n").encode("utf-8")
    except UnicodeEncodeError:           # 짝 없는 서로게이트 — \u 이스케이프로 보낸다(다리 JSON 이 푼다)
        return (json.dumps(req, separators=(",", ":")) + "\n").encode("ascii")


class _Waiter:
    __slots__ = ("event", "resp", "err", "proc")

    def __init__(self, proc):
        self.event = threading.Event()
        self.resp = None
        self.err = None
        self.proc = proc


class Bridge:
    """다리 프로세스 하나와 그 줄 주고받기. 늦게 띄우고(첫 `call`), 죽으면 다음 `call` 이 다시 띄우고, 쉬면 내린다.

    `spawn()` 은 Popen 꼴(stdin·stdout·stderr 파이프, `poll`·`kill`·`wait`)을 돌려준다.
    `problem(engines)` 은 띄우기 직전에 불러 글을 돌려주면 띄우지 않는다(`BridgeUnavailable`) — 기본은 `installed_problem(site_java)`.
    `engines_ready()` 는 띄우는 순간 classpath 에 실릴 엔진 집합이다 — 그 뒤 깐 엔진의 요청이 오면 다리를 EOF 로 내리고 다시 띄운다.
    `idle_every` 는 쉼 점검 간격(초, 기본 `min(60, idle_sec / 4)`, 0 이면 점검 스레드를 안 띄운다 — 시험이 직접 부른다).

    트랜잭션 쪽(`dbb_tx`)과 잇는 고리 셋(판 2):
    `hold()` 는 반영 대기·모름인 연결이 있으면 참이다. 참이면 쉼으로 내리지 않고 새 엔진을 싣자고 다시 띄우지 않는다(기본 늘 거짓).
    `idle_check` 는 잠금 없이 부르지만 새 엔진 갈래(`_ensure`)는 **`_life` 를 쥔 채** 부른다 — 그래서 `hold()` 는 잠금 없이
    답하거나, `bridge.call` 을 부르는 동안 쥐는 잠금을 잡지 않아야 한다(아니면 그 잠금 ↔ `_life` 로 서로 막힌다).
    `on_late(resp)` 는 늦은 답이 늦은 표에 든 뒤 읽는 스레드가 잠금 없이 부른다. `on_dead()` 는 쥔 다리가 뜻밖에 끝났을 때
    프로세스마다 한 번 읽는 스레드가 잠금 없이, 걸린 요청을 깨우기 전에 부른다 — `stop()`·`idle_check()`·띄우기 실패는 부르지 않는다.
    `on_dead` 가 끝나야 걸린 요청이 깨므로 `on_dead` 도 `bridge.call` 을 부르는 동안 쥐는 잠금에 막히면 안 된다(막히면 그 요청은
    제 시한에야 `BridgeTimeout` 으로 풀린다). `on_late`·`on_dead` 의 예외는 삼킨다.

    `on_down()`(이슈 #20190 — SSH 터널을 다리 수명에 묶는 고리)은 다리 프로세스가 내려간 뒤 잠금 없이 부른다:
    `idle_check()` 가 참일 때(stdin 을 닫은 뒤), `stop()` 이 쥔 프로세스를 내렸을 때(쥔 것이 없었으면 안 부른다),
    쥔 다리가 뜻밖에 끝났을 때(`on_dead` 뒤, 걸린 요청을 깨운 뒤). 새 엔진을 싣자고 다시 띄우는 `_ensure` 갈래와 띄우기 실패는
    부르지 않는다 — 다시 띄우는 요청은 방금 보장한 터널로 붙어야 한다(그 갈래는 고리 없는 `_halt()` 를 쓴다).
    부르는 순간 다음 요청이 이미 새 프로세스를 자리에 앉혔으면 부르지 않는다(새 다리가 쓸 터널을 내리지 않게).
    다리 잠금을 쥔 채 부르지 않으므로 `on_down` 이 오래 막혀도(터널 묶음의 잠금은 열기를 5초까지 기다린다)
    요청 줄은 막히지 않는다 — 막히는 것은 부른 스레드(쉼 점검·`stop()` 을 부른 쪽·끝난 프로세스의 읽는 스레드)뿐이다. 예외는 삼킨다.
    """

    def __init__(self, spawn, *, grace_ms=GRACE_MS, ready_ms=READY_MS, idle_sec=IDLE_SEC, line_cap=LINE_CAP,
                 clock=time.monotonic, wall_ms=lambda: int(time.time() * 1000),
                 problem=None, engines_ready=engines_on_disk, site_java="", idle_every=None,
                 hold=None, on_late=None, on_dead=None, on_down=None):
        self._spawn = spawn
        self._grace_ms = grace_ms
        self._ready_ms = ready_ms
        self._idle_sec = idle_sec
        self._line_cap = line_cap
        self._clock = clock
        self._wall_ms = wall_ms
        self._problem = problem or installed_problem(site_java)
        self._engines_ready = engines_ready
        self._idle_every = min(60, idle_sec / 4) if idle_every is None else idle_every
        self._hold = hold or (lambda: False)
        self._on_late = on_late
        self._on_dead = on_dead
        self._on_down = on_down
        self._lock = threading.Lock()       # id·대기 칸·프로세스 자리 — 짧게만 쥔다(읽는 스레드도 쥔다)
        self._wlock = threading.Lock()      # 줄 쓰기 — id 받기와 쓰기를 한 덩이로 묶어 id 차례 = 줄 차례
        self._life = threading.Lock()       # 띄우기·다시 띄우기와 요청 줄 쓰기
        self._proc = None
        self._ready = False
        self._engines = frozenset()
        self._next_id = 0
        self._waiters = {}
        self._ignore = set()                # 떠나며 보낸 cancel 의 id — 답은 버린다
        self._lost = set()                  # 읽는 스레드보다 먼저 죽음을 알고 자리를 비운 프로세스 — EOF 에 on_dead 를 부른다
        self._late = collections.OrderedDict()
        self._tail = collections.deque(maxlen=TAIL_LINES)
        self._inflight = 0
        self._last = clock()
        self._idle_thread = None

    # ------------------------------------------------------------ 바깥 얼굴

    def call(self, op: str, *, conn_id: str | None = None, conn: dict | None = None, exec_ms: int = 30_000,
             on_id=None, **args) -> dict:
        """요청 한 줄을 보내고 응답 dict 전체(ok 참·거짓 모두)를 돌려준다. on_id(req_id) 는 줄을 쓰기 직전에 부른다.

        넘으면 cancel 을 보내고(기다리지 않는다) `BridgeTimeout`, 다리가 죽으면 `BridgeDead`, 설치 문제면 `BridgeUnavailable`.
        """
        engine = (conn or {}).get("engine") or None
        fields = dict(args)
        if conn_id is not None:
            fields["conn_id"] = conn_id
        if conn is not None:
            fields["conn"] = conn
        with self._lock:
            self._inflight += 1
        try:
            with self._life:
                proc = self._ensure(engine)
                rid, w = self._post(proc, op, fields, exec_ms, on_id)
            return self._wait(proc, rid, w, exec_ms + self._grace_ms, cancel_on_timeout=True)
        finally:
            with self._lock:
                self._inflight -= 1
                self._last = self._clock()

    def cancel(self, req_id: int) -> dict:
        """그 요청 id 하나에 cancel 을 보내고 5초 기다린다. 다리가 없으면 띄우지 않고 `state: "none"`.

        답의 `state` 는 다리가 그 id 를 어디서 찾았는지다(`running`·`queued`·`none`). `running` 이 끊었다는 뜻은 아니다 —
        메타데이터 동작과 연결을 여는 중에는 다리가 끊지 못하고 기한·네트워크 시한이 끝낸다.
        """
        with self._lock:
            proc = self._proc if self._ready else None
        if proc is None or proc.poll() is not None:
            return {"id": None, "ok": True, "result": {"state": "none"}, "tx_pending": False}
        rid, w = self._post(proc, "cancel", {"req_id": req_id}, CANCEL_WAIT_MS, None)
        return self._wait(proc, rid, w, CANCEL_WAIT_MS, cancel_on_timeout=False)

    def stderr_tail(self) -> list[str]:
        with self._lock:
            return list(self._tail)

    def late(self) -> dict[int, dict]:
        """시간 초과로 떠난 뒤 온 답(가장 최근 50개)."""
        with self._lock:
            return dict(self._late)

    def alive(self) -> bool:
        with self._lock:
            proc = self._proc if self._ready else None
        return proc is not None and proc.poll() is None

    def idle_check(self, now: float | None = None) -> bool:
        """진행 중 요청이 0 이고 마지막 요청이 끝난 지 idle_sec 이 지났으면 stdin 을 닫고 True(다리가 EOF 에 롤백·정리하고 끝난다).

        반영 대기·모름이 있으면(`hold()`) 내리지 않는다 — 다리를 내리면 그 변경이 롤백된다(설계 4.5).
        """
        now = self._clock() if now is None else now
        if self._hold():
            return False
        with self._lock:
            proc = self._proc
            if proc is None or not self._ready or self._inflight or now - self._last < self._idle_sec:
                return False
            self._proc, self._ready = None, False
        self._close_stdin(proc)
        self._went_down()
        return True

    def pid(self) -> int | None:
        """지금 쥔 다리 프로세스의 pid(통합 시험의 SIGTERM·SIGKILL 용). 없거나 대역이면 None."""
        with self._lock:
            proc = self._proc
        return getattr(proc, "pid", None) if proc is not None else None

    def stop(self) -> None:
        """stdin 닫기 → 15초 기다림(다리의 EOF 마무리 5초 + 연결 정리 5초 + 여유) → kill. 걸린 요청은 EOF 로 `BridgeDead` 를 받는다(다리가 그 전에 답하면 그 답).

        쥔 프로세스를 내렸으면 `on_down` 을 부른다.
        """
        if self._halt():
            self._went_down()

    # ------------------------------------------------------------ 수명

    def _halt(self) -> bool:
        """`stop()` 의 몸통 — 고리를 부르지 않는다. 쥔 프로세스가 있었으면 참."""
        with self._lock:
            proc = self._proc
            self._proc, self._ready = None, False
        if proc is None:
            return False
        self._stop_proc(proc)
        return True

    def _went_down(self):
        """`on_down` 을 부른다 — 그 사이 다음 요청이 새 프로세스를 자리에 앉혔으면 부르지 않는다."""
        with self._lock:
            if self._proc is not None:
                return
        self._notify(self._on_down)

    def _ensure(self, engine):
        """`_life` 아래서 부른다. 쓸 수 있는 다리 프로세스를 돌려준다(없으면 띄운다)."""
        with self._lock:
            proc = self._proc if self._ready else None
        if proc is not None and proc.poll() is None:
            if engine is None or engine in self._engines:
                return proc
            msg = self._problem((engine,))
            if msg:
                raise BridgeUnavailable(msg)
            if engine not in frozenset(self._engines_ready()):
                return proc                     # 점검은 됐다는데 jar 가 안 보인다 — 다시 띄워도 같으니 그대로 보낸다
            with self._lock:
                busy = self._inflight > 1       # 이 요청 말고도 도는 요청이 있다
            if busy or self._hold():            # 내리면 다른 연결의 반영 대기가 롤백되고 도는 요청이 깨진다
                raise BridgeUnavailable(RESPAWN_HELD_MSG)
            self._halt()                        # 새로 깐 jar 는 띄울 때만 classpath 에 실린다 — on_down 은 부르지 않는다(이 요청의 터널)
            return self._start()
        if proc is not None:
            self._discard(proc, lost=True)      # 끝난 다리 — 읽는 스레드가 아직 EOF 를 못 봤을 수 있다
        msg = self._problem((engine,) if engine else ())
        if msg:
            raise BridgeUnavailable(msg)
        return self._start()

    def _start(self):
        engines = frozenset(self._engines_ready())
        try:
            proc = self._spawn()
        except OSError as e:
            raise BridgeDead(f"다리를 띄우지 못했다: {e}") from None
        with self._lock:
            self._proc, self._ready, self._engines = proc, False, engines
            self._last = self._clock()
        err_done = threading.Event()
        threading.Thread(target=self._read_loop, args=(proc, err_done), daemon=True, name="dbbench-out").start()
        threading.Thread(target=self._err_loop, args=(proc, err_done), daemon=True, name="dbbench-err").start()
        secs = f"{self._ready_ms / 1000:g}초"
        try:
            rid, w = self._post(proc, "ping", {}, self._ready_ms, None)
            resp = self._wait(proc, rid, w, self._ready_ms, cancel_on_timeout=False)
        except BridgeTimeout:
            self._discard(proc)
            raise BridgeDead(f"다리가 {secs} 안에 준비되지 않았다") from None
        except BridgeDead as e:
            self._discard(proc)
            raise BridgeDead(f"다리가 {secs} 안에 준비되지 않았다 — {e}") from None
        version = (resp.get("result") or {}).get("version") if resp.get("ok") else None
        if version != BRIDGE_VERSION:
            self._discard(proc)
            import dbb_drivers
            raise BridgeUnavailable(f"다리 판이 맞지 않는다(응답 {version!r}, 필요 {BRIDGE_VERSION!r}). "
                                    f"{dbb_drivers.install_hint()}")
        with self._lock:
            if self._proc is proc:
                self._ready = True
            self._last = self._clock()
        self._start_idle_thread()
        return proc

    def _start_idle_thread(self):
        if not self._idle_every or self._idle_thread is not None:
            return
        self._idle_thread = threading.Thread(target=self._idle_loop, daemon=True, name="dbbench-idle")
        self._idle_thread.start()

    def _idle_loop(self):
        nap = threading.Event()
        while True:
            nap.wait(self._idle_every)
            try:
                self.idle_check()
            except Exception:          # noqa: BLE001 — 점검 스레드는 죽지 않는다
                pass

    def _discard(self, proc, *, lost=False):
        """그 프로세스를 버린다 — 자리를 비우고 kill. 걸린 요청은 읽는 스레드가 EOF 에 깨운다.

        `lost` 는 쥔 다리가 뜻밖에 끝난 것을 읽는 스레드보다 먼저 알았다는 뜻이다 — 준비된 다리였으면 EOF 에 `on_dead` 를 부르게 적는다.
        """
        with self._lock:
            if self._proc is proc:
                if lost and self._ready:
                    self._lost.add(proc)
                self._proc, self._ready = None, False
        self._kill(proc)

    def _stop_proc(self, proc):
        self._close_stdin(proc)
        try:
            proc.wait(timeout=STOP_WAIT_SEC)
        except subprocess.TimeoutExpired:
            self._kill(proc)

    def _close_stdin(self, proc):
        with self._wlock:
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass

    @staticmethod
    def _kill(proc):
        try:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=STOP_WAIT_SEC)
        except (OSError, subprocess.TimeoutExpired):
            pass

    # ------------------------------------------------------------ 줄 주고받기

    def _post(self, proc, op, fields, exec_ms, on_id, ignore=False):
        """잠금 아래 id 를 늘리고 대기 칸을 만든 뒤 on_id(id) → 줄 쓰기. (id, 대기 칸) 을 돌려준다."""
        with self._wlock:
            with self._lock:
                if self._proc is not proc:
                    raise BridgeDead("다리가 끝났다")
                self._next_id += 1
                rid = self._next_id
                w = None
                if ignore:
                    self._ignore.add(rid)
                else:
                    w = _Waiter(proc)
                    self._waiters[rid] = w
            req = {"id": rid, "op": op, "deadline": self._wall_ms() + exec_ms, **fields}
            try:
                if on_id is not None:
                    on_id(rid)
                data = _encode(req)
            except BaseException:
                self._forget(rid)
                raise
            try:
                _write_all(proc.stdin, data)
                proc.stdin.flush()
            except (OSError, ValueError):
                self._forget(rid)
                self._discard(proc, lost=True)
                raise BridgeDead("다리에 요청 줄을 쓰지 못했다") from None
        return rid, w

    def _forget(self, rid):
        with self._lock:
            self._waiters.pop(rid, None)
            self._ignore.discard(rid)

    def _wait(self, proc, rid, w, wait_ms, *, cancel_on_timeout):
        if not w.event.wait(wait_ms / 1000):
            with self._lock:
                if not w.event.is_set():
                    self._waiters.pop(rid, None)        # 대기 칸이 떠났다 — 늦은 답은 늦은 표로 간다
            if not w.event.is_set():
                if cancel_on_timeout:
                    try:
                        self._post(proc, "cancel", {"req_id": rid}, CANCEL_WAIT_MS, None, ignore=True)
                    except BridgeError:
                        pass
                raise BridgeTimeout(rid, f"다리 응답이 {wait_ms / 1000:g}초 안에 오지 않았다")
        if w.err is not None:
            raise BridgeDead(w.err)
        return w.resp

    def _read_loop(self, proc, err_done):
        r = _buffered(proc.stdout)
        cap = self._line_cap
        try:
            while True:
                try:
                    line = r.readline(cap + 1)
                except (OSError, ValueError):
                    line = b""
                if not line or not line.endswith(b"\n"):
                    if len(line) > cap:
                        self._broken(proc, "응답 한 줄이 상한을 넘었다", kill=True)
                    else:
                        self._broken(proc, self._eof_message(proc, err_done), kill=False)
                    return
                try:
                    resp = json.loads(line)
                except ValueError:
                    resp = None
                if not isinstance(resp, dict) or not isinstance(resp.get("id"), int):
                    self._broken(proc, "다리 응답이 JSON 이 아니다", kill=True)
                    return
                rid = resp["id"]
                late = False
                with self._lock:
                    w = self._waiters.pop(rid, None)
                    if w is not None:
                        w.resp = resp
                        w.event.set()
                    elif rid in self._ignore:
                        self._ignore.discard(rid)
                    else:
                        self._late[rid] = resp
                        while len(self._late) > LATE_KEEP:
                            self._late.popitem(last=False)
                        late = True
                if late:
                    self._notify(self._on_late, resp)
        finally:
            try:
                r.close()
            except (OSError, ValueError):
                pass

    def _eof_message(self, proc, err_done):
        # stderr 스레드가 마지막 줄을 아직 못 읽었을 수 있다 — 프로세스가 끝나고 stderr 가 비기를 잠깐 기다린다
        try:
            proc.wait(timeout=0.2)
        except (subprocess.TimeoutExpired, OSError):
            pass
        err_done.wait(0.2)
        with self._lock:
            last = self._tail[-1] if self._tail else ""
        return f"다리가 끝났다 — {last}" if last else "다리가 끝났다"

    def _broken(self, proc, message, *, kill):
        """읽는 스레드가 그 프로세스의 끝(EOF·상한·JSON 아님)을 만났다. 프로세스마다 한 번 온다.

        쥔 준비된 다리였거나 먼저 알아챈 쪽이 `_lost` 에 적었으면 뜻밖의 죽음 — 잠금 밖에서 `on_dead()` 를 **먼저** 부르고
        대기 칸을 깨운다(깨어난 쓰기 요청이 제 「도는 쓰기」 수를 줄이기 전에 `dbb_tx` 가 그 연결을 보게).
        `stop()`·`idle_check()`·띄우기 실패는 자리를 먼저 비우고 `_lost` 에 적지 않으므로 부르지 않는다.
        뜻밖의 죽음이면 대기 칸을 깨우고 프로세스를 거둔 뒤 `on_down()` 도 부른다(`_went_down`).
        """
        with self._lock:
            current = (self._proc is proc and self._ready) or proc in self._lost
            self._lost.discard(proc)
            if self._proc is proc:
                self._proc, self._ready = None, False
            gone = [(rid, w) for rid, w in self._waiters.items() if w.proc is proc]
            for rid, _w in gone:
                del self._waiters[rid]          # 늦은 답이 짝지을 칸은 없다 — 이 프로세스는 끝났다
        if current:
            self._notify(self._on_dead)
        for _rid, w in gone:
            w.err = message
            w.event.set()
        if kill or proc.poll() is None:
            self._kill(proc)
        if current:
            self._went_down()

    @staticmethod
    def _notify(fn, *args):
        if fn is None:
            return
        try:
            fn(*args)
        except Exception:              # noqa: BLE001 — 받는 쪽 결함이 읽는 스레드를 죽이지 않게
            pass

    def _err_loop(self, proc, err_done):
        r = _buffered(proc.stderr)
        try:
            while True:
                try:
                    raw = r.readline(_ERR_LINE_MAX)
                except (OSError, ValueError):
                    return
                if not raw:
                    return
                text = raw.decode("utf-8", "replace").rstrip("\r\n")
                with self._lock:
                    self._tail.append(text)
        finally:
            err_done.set()
            try:
                r.close()
            except (OSError, ValueError):
                pass
