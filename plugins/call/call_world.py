"""통화 중인 아르고가 아는 「관제소 전체」(이슈 #20871 설계 4.2, 4.3) — 이슈 목록의 묶음과 산 세션의 표를 1분마다 모아 통화 폴더의 파일 하나에 둔다.

상태 한 장(`call_brief.sheet`)과 읽기 도구 서버(`call_look`)가 같은 것을 읽는다. 도구 서버가 스스로 모으지 않는 까닭은 모으는 길이 읽기 연결을
줘도 쓰기 연결을 따로 열고 공유 캐시를 고치기 때문이다. 그 서버도 이 모듈을 실으니 맨 위에는 가벼운 것만 둔다."""
import datetime as dt
import glob
import json
import os
import shutil
import sys
import tempfile
import threading
import time

GROUPS = ("me", "run", "resv", "fresh", "done")
ROWS = 12                   # 묶음마다 담는 행. `n` 은 전체 수다
STALE_S = 180               # 이보다 낡은 묶음은 못 읽은 것이다
ASKS = 5                    # 다른 이슈의 기다리는 결정을 이슈 몇까지 싣나
_SWEEP_S = 2 * 3600         # 죽은 콘솔이 남긴 폴더
_FILE = "world.json"
_PREFIX = "wdlook-"


class Unscrubbed(Exception):
    """비밀값 규칙을 못 읽었다 — 거르지 못한 글은 내지 않는다."""


def rules():
    """비밀값 규칙, 못 읽으면 None. 처음 싣는 데 0.15초쯤이라 `World` 가 첫 물음 전에 부른다."""
    import secretgate
    return secretgate._rules()


def scrub(text):
    """비밀값의 꼴이 든 줄은 통째로 뺀다 — 상태 한 장과 읽기 도구가 같이 쓴다. 자르거나 한 줄로 잇기 전에 부른다(잘린 값은 꼴에 안 걸리고
    남는다). 규칙을 못 읽으면 `Unscrubbed`."""
    text = str(text or "")
    if not text:
        return ""
    import secretgate
    got = rules()
    if got is None:
        raise Unscrubbed
    text = text[:secretgate.SCAN_MAX]
    spans = []
    for start, end, rule, *_ in secretgate._Scan(got).matches(text):
        if rule == "secret:private-key":            # 규칙은 머리 줄만 집는다 — 끝 줄까지가 열쇠다
            tail = text.find("-----END", end)
            end = len(text) if tail < 0 else tail + 1
        spans.append((start, end))
    if not spans:
        return text
    out, at = [], 0
    for line in text.split("\n"):
        stop = at + len(line)
        if not any(a <= stop and b > at for a, b in spans):
            out.append(line)
        at = stop + 1
    return "\n".join(out)


def gather(conn):
    """`{묶음: {"n": 수, "rows": [{"iid", "title", "when", "fact"}]}}` — 이슈 목록 화면과 같은 판정이다. 못 모으면 None(세션 목록을 아직 못
    모은 것도 든다 — 그때의 목록은 도는 것이 빠진 목록이다)."""
    import issuegroup
    import menucount
    try:
        rows = [r for r in menucount._list_rows(conn)[1] if issuegroup.stands(r, "work")]
        now = dt.datetime.now()
        parts = issuegroup.split(rows, now)
        return {g: {"n": len(parts[g]), "rows": [{"iid": r["iid"], "title": r["title"], "when": issuegroup.when(r, g, now).text,
                                                  "fact": issuegroup.fact(r, g).text} for r in parts[g][:ROWS]]} for g in GROUPS}
    except Exception as e:  # noqa: BLE001 — 통화는 묶음 없이도 이어진다
        print(f"[call_world] 목록을 못 모았다: {type(e).__name__}", file=sys.stderr)
        return None


def waiting_elsewhere(conn, ids):
    """`ids`(이 통화의 이슈) 밖에서 이 사람의 답을 기다리는 결정 → `(결정 수, [(이슈 번호, 제목, 그 이슈의 수)], 못 실은 이슈 수)`. 판정은 화면의
    「답할 결정」과 같다(밀어 둔 것과 남의 요청의 물음은 뺀다). 1분 묶음(`gather`)에 안 싣고 상태 한 장을 지을 때 읽는다 — 첫마디는 첫 묶음이
    모이기 전에 나간다."""
    import tracker
    got = {i: n for i, n in tracker.open_decision_counts(conn, pending_only=True).items() if i not in ids}
    shown = sorted(got, reverse=True)[:ASKS]
    titles = tracker.issue_titles(conn, shown)
    return sum(got.values()), [(i, titles.get(i) or "", got[i]) for i in shown], len(got) - len(shown)


def read(folder, *, now=None):
    """폴더의 묶음. 없거나 못 읽거나 `STALE_S` 보다 낡았으면 None."""
    try:
        with open(os.path.join(folder, _FILE), encoding="utf-8") as f:
            got = json.load(f)
        if (time.time() if now is None else now) - got["at"] > STALE_S:
            return None
        return got
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _sweep():
    for path in glob.glob(os.path.join(tempfile.gettempdir(), _PREFIX + "*")):
        try:
            if time.time() - os.lstat(path).st_mtime > _SWEEP_S and not os.path.islink(path):
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass


class World:
    """통화 하나에 하나. `live()` 는 산 세션의 등록부 행을 주고 못 읽으면 None 이다."""

    def __init__(self, *, gather=gather, live=None, every=60.0, clock=time.time):
        self._gather, self._live, self._every, self._clock = gather, live, every, clock
        _sweep()
        self.folder = tempfile.mkdtemp(prefix=_PREFIX)
        self._now = None
        self._stop = threading.Event()
        self._lock = threading.Lock()      # 닫은 뒤에 쓰면 지운 폴더가 되살아난다
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, name="call-world", daemon=True)
        self._thread.start()

    def now(self):
        return self._now

    def close(self):
        """기다리지 않는다 — 모으는 중인 스레드는 끝나고 아무것도 안 쓴다."""
        self._stop.set()
        with self._lock:
            shutil.rmtree(self.folder, ignore_errors=True)

    def _run(self):
        while not self._stop.is_set():
            try:
                rules()             # 상태 한 장을 짓는 스레드가 규칙을 싣지 않게. 기억은 60초라 돌 때마다 부른다
                self._once()
            except Exception as e:  # noqa: BLE001 — 다음에 다시
                print(f"[call_world] 묶음을 못 적었다: {type(e).__name__}", file=sys.stderr)
            self._stop.wait(self._every)

    def _once(self):
        import tracker
        groups = live = None
        try:
            conn = tracker.connect()            # SQLite 연결은 연 스레드의 것이다
            try:
                groups = self._gather(conn)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001
            print(f"[call_world] 목록을 못 모았다: {type(e).__name__}", file=sys.stderr)
        try:
            live = self._live() if self._live else None
        except Exception as e:  # noqa: BLE001
            print(f"[call_world] 산 목록을 못 읽었다: {type(e).__name__}", file=sys.stderr)
        at, last = self._clock(), self._now
        if groups is None and last and last["groups"] is not None and at - last["at"] <= STALE_S:
            at, groups = last["at"], last["groups"]        # 한 번 진 것으로 본 것을 버리지 않는다. 낡음은 모은 때로 잰다
        got = {"at": at, "groups": groups, "live": None if live is None else list(live)}
        with self._lock:
            if self._stop.is_set():
                return
            fd, tmp = tempfile.mkstemp(dir=self.folder, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(got, f, ensure_ascii=False, default=str)
            os.replace(tmp, os.path.join(self.folder, _FILE))
            self._now = got
