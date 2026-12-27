"""운영 DB 지킴이(이슈 #1837) — 관제소 프로세스가 트래커 DB 파일을 sqlite 밖에서 못 열게 하고, 깨졌는지 잰다.

**왜 막나**(2026-11-16 장애): SQLite 는 「누가 쓰고 있나」를 POSIX 파일 잠금으로 안다. 그 잠금은 같은 프로세스가 같은 파일을
열었다 **닫기만 해도** 모두 풀린다. 콘솔이 `/f/` 로 `tracker.db` 를 내려 주자 콘솔의 잠금이 풀렸고, 교대하던 머지 워커가 자기가
마지막이라고 보고 `-wal`·`-shm` 을 지웠다. 콘솔은 옛 색인을 쥔 채 새 WAL 을 덮어써 모두가 `file is not a database` 를 받았다.
재현은 `tests/test_dbguard.py`, 경위는 `specs/2026-12-17-tracker-db-1837.md`.

- 막이(`guard`): `sys.addaudithook` 의 `open` 사건을 본다 — `open`·`os.open`·`shutil.copy` 가 다 지나는 자리이고 sqlite 의 C
  코드는 안 지난다. 감사 훅은 뗄 수 없어 프로세스에 하나만 걸고 막을 파일 표만 늘린다. DB 사본은 `state_backup`(backup API)로 뜬다.
- 점검(`check`): **자식 프로세스**에서 잰다(`probe`). 색인과 WAL 머리는 sqlite 밖에서 읽어야 하는데, 부르는 프로세스에서
  읽으면 그 프로세스의 잠금을 이 점검이 풀어 버린다.
- 바로 알림(`alarm`): 콘솔이 DB 깨짐 오류를 만나면 5분 점검을 안 기다리고 알린다."""
import json
import os
import sqlite3
import struct
import subprocess
import sys
import threading
import time
import urllib.parse

SUFFIXES = ("", "-wal", "-shm")
PROBE_TIMEOUT_SEC = 30
# 안전 막이(되풀이 막이)라 설정이 아니라 상수다 — 깨진 동안 요청마다 오류가 나므로 한 프로세스가 이 간격에 한 번만 알린다.
ALARM_GAP_SEC = 1800
_BROKEN = ("file is not a database", "disk image is malformed", "malformed database schema", "disk i/o error")
_WAITING = ("locked", "busy")      # 바쁜 DB 의 보통 대기 — 점검이 실패로 치지 않는다

_names = set()          # 막을 파일의 이름 — 열기마다 도는 훅이라 이름부터 싸게 거른다
_paths = set()          # 막을 파일의 실제 경로
_hooked = False
_lock = threading.Lock()
_alarm_at = None
_alarm_on = False       # 콘솔만 켠다 — CLI·timer 는 저마다 새 프로세스라 간격 막이가 안 듣고, 5분 점검이 따로 본다


class LiveDbOpen(PermissionError):
    """운영 DB 파일을 sqlite 밖에서 열려 했다."""


def _hook(event, args):
    if event != "open" or not _names:
        return
    p = args[0]
    if isinstance(p, bytes):
        p = os.fsdecode(p)
    if not isinstance(p, str) or os.path.basename(p) not in _names:     # 정수 fd 는 이미 열린 것이다
        return
    if os.path.realpath(p) in _paths:
        print(f"[dbguard] 운영 DB 파일 열기를 거절했다: {p}", file=sys.stderr)    # 부른 쪽이 OSError 로 삼켜도 흔적이 남는다
        raise LiveDbOpen(f"운영 DB 파일({p})을 sqlite 밖에서 열 수 없다 — 닫는 순간 이 프로세스의 SQLite 잠금이 풀려 DB 가 "
                         "깨진다(이슈 #1837). 사본은 state_backup 처럼 sqlite backup() 으로 뜬다")


def guard(path):
    """`path`(트래커 DB)와 곁 파일을 이 프로세스에서 sqlite 밖으로 못 열게 한다. 여러 번 불러도 같다."""
    global _hooked
    real = os.path.realpath(path)
    if real in _paths:
        return
    with _lock:
        for s in SUFFIXES:
            _paths.add(real + s)
            _names.update((os.path.basename(real) + s, os.path.basename(path) + s))
        if not _hooked:
            _hooked = True
            sys.addaudithook(_hook)


def is_broken(e):
    """이 예외가 DB 깨짐인가 — 잠금 대기·표 없음 같은 보통 오류와 가른다."""
    return isinstance(e, sqlite3.DatabaseError) and any(m in str(e).lower() for m in _BROKEN)


# ── 점검(자식 프로세스에서 돈다) ──────────────────────────────────────────

def _head(path, n):
    try:
        with open(path, "rb") as f:
            return f.read(n)
    except OSError:
        return b""


def salts_differ(wal, shm):
    """WAL 머리와 색인 머리가 다른 세대인가(순수). 색인의 프레임 수가 0이면 되감기 직후라 다를 수 있다 — 정상이다."""
    if len(wal) < 32 or len(shm) < 48:
        return False
    return struct.unpack("=I", shm[16:20])[0] > 0 and wal[16:24] != shm[32:40]


def _fd_links(pid):
    try:
        return {os.readlink(f"/proc/{pid}/fd/{n}") for n in os.listdir(f"/proc/{pid}/fd")}
    except OSError:
        return set()                    # 끝났거나 남의 프로세스다


def _posix_locks():
    """`/proc/locks` 의 `{(pid, inode)}`. 표가 없으면 None."""
    try:
        with open("/proc/locks", encoding="ascii", errors="replace") as f:
            rows = [x.split() for x in f]
    except OSError:
        return None
    return {(r[4], r[5].rsplit(":", 1)[-1]) for r in rows if len(r) >= 8 and r[1] == "POSIX"}


def _inode(path):
    try:
        return str(os.stat(path).st_ino)
    except OSError:
        return ""


def _sees_ours(pid, real):
    """그 프로세스에게도 `real` 이 우리 DB 파일인가. 가상 PC 나 컨테이너는 마운트가 달라 같은 경로가 제 파일이다(이슈 #20740).

    쥔 색인이 아니라 본 DB 를 견준다 — 지워진 색인은 우리 것이어도 지금 색인과 inode 가 다르다."""
    def file(p):
        try:
            st = os.stat(p)
            return st.st_dev, st.st_ino
        except OSError:
            return None
    return file(f"/proc/{pid}/root{real}") == file(real)


def lost_locks(path):
    """DB 를 쥔 프로세스 가운데 잠금을 잃었거나 지워진 색인을 쥔 것 `[(pid, 까닭)]` — 깨지기 전 단계다. `/proc` 이 없으면 [].

    fd 의 링크 글자는 그 프로세스의 마운트에서 본 경로라, 글자가 맞으면 같은 파일을 보는지까지 견준다(`_sees_ours`).
    막 열거나 닫는 연결은 잠금 없이 보인다. 그래서 색인을 쥔 것을 본 **뒤에** 잠금 표를 읽고, 그다음에도 그대로 쥐고 있는 것만 센다."""
    real = os.path.realpath(path)
    shm, gone = real + "-shm", real + "-shm (deleted)"
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return []
    links = {p: _fd_links(p) for p in pids}
    links = {p: got for p, got in links.items() if got & {shm, gone} and _sees_ours(p, real)}
    out = [(int(p), "지워진 색인을 쥐고 있다") for p, got in links.items() if gone in got]
    for p in [p for p, got in links.items() if shm in got and gone not in got]:
        if shm not in _fd_links(p):
            continue
        need, held = {(p, _inode(real)), (p, _inode(shm))}, _posix_locks()
        if held is not None and not need <= held and shm in _fd_links(p):
            out.append((int(p), "DB 잠금이 풀렸다"))
    return out


def _read_problem(path):
    """새 연결로 읽어 본 문제 글, 성하거나 잠금 대기면 "". 못 연 것도 문제다 — 정상으로 치면 가짜 초록이 된다."""
    try:
        conn = sqlite3.connect(f"file:{urllib.parse.quote(path)}?mode=ro", uri=True, timeout=5)
        try:
            n = conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error as e:
        return "" if any(w in str(e).lower() for w in _WAITING) else f"읽기 실패: {e}"
    return "" if n else "읽기 실패: 표가 하나도 없다"


def probe(path, tries=3, gap=0.4):
    """`path` 의 문제 글 목록. 빈 목록이면 성하다. 세대 어긋남과 잠금 빠짐은 쓰는 도중 잠깐 보일 수 있어 **잴 때마다** 나온 것만 센다.

    sqlite 로 먼저 읽는다 — 전원이 꺼진 뒤 아무도 안 연 DB 는 옛 색인이 남아 있고, 첫 연결이 그것을 다시 짓는다."""
    bad = _read_problem(path)
    seen = None
    for i in range(tries):
        if i:
            time.sleep(gap)
        now = {f"프로세스 {pid}: {why}" for pid, why in lost_locks(path)}
        if salts_differ(_head(path + "-wal", 32), _head(path + "-shm", 48)):
            now.add("WAL 과 색인이 다른 세대다")
        seen = now if seen is None else seen & now
        if not seen:
            break
    return ([bad] if bad else []) + sorted(seen)


def check(path):
    """자식으로 `probe` 를 돌린 결과. 못 쟀으면 그 까닭 한 줄이 문제로 나온다(못 잰 것은 정상이 아니다)."""
    try:
        p = subprocess.run([sys.executable, os.path.abspath(__file__), path], capture_output=True, text=True,
                           timeout=PROBE_TIMEOUT_SEC)
        got = json.loads(p.stdout)
        return [str(x) for x in got]
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired) as e:
        return [f"DB 점검을 못 돌렸다: {type(e).__name__}"]


# ── 바로 알림 ─────────────────────────────────────────────────────────────

def _send(text):
    try:
        import config
        import notify
        notify.emit_detail("watch_fail", "🔴 관제소 DB 깨짐", body=text, url=f"{config.OPS_SVC_BASE}/infra/check",
                           prio=5, tags=["rotating_light"], actions=[], about="관제소 DB 깨짐", gist=text)
    except Exception as e:  # noqa: BLE001 — 알림 실패가 요청 처리를 막지 않는다
        print(f"[dbguard] DB 깨짐 알림 실패: {type(e).__name__}: {e}", file=sys.stderr)


def enable_alarm():
    """이 프로세스에서 바로 알림을 켠다(콘솔 시작 때)."""
    global _alarm_on
    _alarm_on = True


def alarm(e, now=None, spawn=True):
    """DB 깨짐 오류면 알린다 → 알렸나. 요청 스레드를 안 세우려고 따로 띄운다."""
    global _alarm_at
    if not _alarm_on or not is_broken(e):
        return False
    now = time.monotonic() if now is None else now
    with _lock:
        if _alarm_at is not None and now - _alarm_at < ALARM_GAP_SEC:
            return False
        _alarm_at = now
    text = f"{e} · 복원은 docs/components.md 「복원」"
    if spawn:
        threading.Thread(target=_send, args=(text,), name="db-alarm", daemon=True).start()
    else:
        _send(text)
    return True


if __name__ == "__main__":
    import dbdoor
    dbdoor.beside("dbguard")              # DB 파일 곁에서 돈다 — DB 문을 안 지난다(이슈 #20676)
    print(json.dumps(probe(sys.argv[1]), ensure_ascii=False))
