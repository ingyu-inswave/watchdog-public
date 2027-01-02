"""sessguard — 한 이슈에 산 세션은 하나(이슈 #841 spec 9절).

세션을 시작하거나 깨우는 입구(수동·자동 발사, 머지 수리, 세션 대화와 /code 의 이어
깨우기, handoff-relay)가 `check_start` 를 부른다. 판정의 정본은 CLI 세션 레지스트리
(`~/.claude/sessions/<pid>.json`)와 `/proc` 다 — `claude agents` 의 상태 문자열이 아니다.
옛 가드(`issues.live_sessions_of`)는 working·blocked 만 세고 조회 실패를 통과시켜서,
쉬는 세션 위로 두 번째 세션이 떴다(#691 — 두 세션이 한 워크트리에서 28분 겹쳤다).

**조회 실패는 거절이다.** 레지스트리 폴더를 못 읽으면 `RegistryError` 이고 `check_start`
는 거절로 끝난다. 콘솔과 세션은 같은 머신이라(config.CLAUDE_RUN_SSH 주석) 폴더는 늘
있다 — 없으면 HOME 이 어긋난 것이고, 그때 통과시키면 가드가 조용히 꺼진다.

**정지와 인계 잠금도 이 모듈이 맡는다(spec 9.2·9.3).** `stop_confirm` 은 `claude stop` 을 보내고
레지스트리에서 사라질 때까지 기다린다. `resolve_leases` 는 열린 인계 잠금을 닫거나 정지·알림을
보낸다(정지는 관제소가 띄운 옛 세대에만). `clear_for_launch` 는 자동 발사 앞에서 쉬는 관제소
세션만 정지하고 통과시킨다.

**다른 PC 의 세션은 거울(`mirror`)에서 읽는다(이슈 #20676).** 닿는 PC(`away_why`)면 이 PC 의 것처럼 끄고 띄우고, 닿지
않는 PC 의 세션은 「없다」가 아니라 「모른다」이고, 그 세션이 묶인 이슈만 거절한다. 작업자 PC 에서 돌 때는 DB 에 제 이름(`owner.pc_name`)으로
적힌 세션이 이 PC 의 것이다.

이 모듈은 조정자를 모른다. 조정자에게만 붙는 규칙은 `coord` 가 이 위에 얹는다."""
import contextlib
import datetime as _dt
import fcntl
import json
import os
import sqlite3
import struct
import threading
import time
from typing import NamedTuple

import claude_run
import claudedirs
import dispatch
import driver
import mirror
import notify
import owner
import peersock
import quarantine
import relaylate
import tracker
import wdhome
import work
from config import OPS_SVC_BASE

BOUND_ORIGINS = ("launch", "inherit", "attach", "repair", "promote")   # promote — 팀으로 올린 새 번호(이슈 #20080)
DEFAULT_ROOT = "~/.claude/sessions"
STOP_WAIT_S = 15      # 「정지 후 발사」가 프로세스 소멸을 기다리는 상한(spec 9.2)
LEASE_STOP_S = 120    # 인계 잠금 — 관제소가 띄운 옛 세대가 이만큼 살아 있으면 정지를 한 번 보낸다(spec 9.3)
# 정지를 보낸 뒤 (LEASE_ALERT_S − LEASE_STOP_S)초가 더 지나도 옛 세대가 살아 있으면 사람에게 한 번
# 알린다(잠금은 둔다). 정지를 보낸 라운드에는 알리지 않는다 — 알림은 인계 시작 180초 전에는 안 나간다.
# 관제소가 띄우지 않은 옛 세대(사람 터미널)에는 정지를 보내지 않고, 인계 시작 LEASE_ALERT_S 초가
# 지나도 살아 있으면 한 번 알린다(spec 9.2 — 사람이 띄운 세션은 자동으로 멈추지 않는다).
# 정지·알림은 새 세대가 살아 있을 때만이다 — LEASE_STOP_S 가 지나도 새 세대가 없으면 잠금만 닫는다.
LEASE_ALERT_S = 180
# handoff-relay 허가가 넘겨준 옛 세대를 정지하는 데 쓰는 전체 시간 예산(이슈 #1384) — `bin/relay-guard` 가 15초에
# 끊는다. 예산이 바닥나면 다음 정지를 보내지 않고 거절해, 답이 끊겨 알림 없이 「못 물어봄」이 되는 일을 막는다.
# `claude stop` 한 번은 예산이 자르지 못한다(실측 0~1초, 상한은 `dispatch._stop_now` 의 15초).
RELAY_STOP_BUDGET_S = 10
# 넘기는 중 표식(이슈 #20300 새 세션으로 넘어가기)이 선 동안 다른 시작·깨우기가 받는 거절 사유.
RELAY_MARK_WHY = "새 세션으로 넘기는 중 — 끝나면 다시 한다"


class RegistryError(Exception):
    """레지스트리를 못 읽었다 — '없다'가 아니라 '못 물어봤다'다."""


class Verdict(NamedTuple):
    """`check_start` 의 답. 거절이면 `reason` 이 화면·로그에 그대로 나갈 문장이다.
    `live` 는 막은 산 세션들(`live_bound` 의 행), `lease` 는 걸려 있던 인계 잠금 행,
    `error` 는 레지스트리를 못 읽은 사유(그때만 채워진다)."""
    ok: bool
    reason: str = ""
    live: tuple = ()
    lease: dict = None
    error: str = ""


def root():
    """`peersock.root` 와 같은 환경변수 — 테스트가 한 임시 폴더를 둘 다에 쓴다.
    env → 계정 문맥(`claudedirs`) → 기본값 순서다."""
    return os.path.expanduser(os.environ.get("WATCHDOG_CLAUDE_SESSIONS")
                              or claudedirs.sub("sessions") or DEFAULT_ROOT)


def proc_start(pid):
    """`/proc/<pid>/stat` 22번째 칸(시작 시각). 프로세스가 없으면 None, 있는데 못
    읽으면 ''. 둘째 칸(comm)에 공백·괄호가 들어갈 수 있어 마지막 ')' 뒤부터 센다."""
    try:
        with open(f"/proc/{int(pid)}/stat", "rb", buffering=0) as f:
            st = f.read()
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return ""
    try:
        return st[st.rindex(b")") + 2:].split(None, 20)[19].decode("ascii", "replace")
    except (ValueError, IndexError):
        return ""


def registry_rows(read_start=None, broken=None):
    """모든 구동기의 **산** 세션 — Claude 는 등록부에서, 다른 구동기의 것은 `driver.live_rows` 에서 같은 칸으로 읽는다(이슈 #20632).
    다른 구동기에 못 물었으면 RegistryError 다. 아래는 Claude 등록부의 계약이다.

    레지스트리의 **산** 세션 — [{sid, bg, pid, proc_start, status, status_at, started_at, waiting_for, sock, cwd, kind, spare}].
    폴더가 없으면 빈 목록, 있는데 못 읽으면 RegistryError.

    `proc_start` 는 읽을 때 잰 `/proc` 시작 시각 글이고 못 읽었으면 빈 글이다 — 프로세스를 끝내는 쪽(이슈 #20300)이 죽이기
    직전 다시 재어 견준다(다르면 pid 를 재사용한 남의 프로세스다).

    `status_at` 은 등록부의 `statusUpdatedAt`(그 상태가 된 시각, epoch 밀리초)이고 없거나 깨졌으면 0 이다 —
    이슈 상세 머리 줄과 세션 칸이 「쉬는 중 · N분째」를 이 값 하나로 잰다(이슈 #1487 결정 7·21).
    `started_at` 은 `startedAt`(이 프로세스에서 세션이 선 때, epoch 밀리초 — 이어 띄우면 그때다)이고 없거나 깨졌으면 0 이다(이슈 #20111).
    `waiting_for` 는 등록부의 `waitingFor`(`status` 가 `waiting` 일 때 무엇을 기다리나 — 권한 요청이면 `permission prompt`, 2.1.337
    실측)이고 없으면 빈 글이다(이슈 #20020). `cwd` 는 세션이 지금 도는 폴더이고 없으면 빈 글이다(이슈 #20028).
    `name` 은 세션 이름(관제소가 띄운 세션은 `#<이슈> …`)이고 없으면 빈 글이다 — 닫힌 임시 조수의 늦은 세션을 이름으로 찾는다(이슈 #20111).
    `kind` 는 `bg`(백그라운드)·`interactive`(사람 터미널), `spare` 는 데몬이 미리 띄워 둔 예비 프로세스 표식이다(이슈 #20052). 예비도
    여기서는 빼지 않는다 — 일을 막 받은 세션을 죽은 것으로 세면 가드가 둘째 세션을 띄운다. 숨기는 것은 `sessionlist` 몫이다.

    산 것: pid 프로세스가 있고 시작 시각이 `procStart` 와 같다(다르면 pid 를 재사용한
    남의 프로세스다). 시작 시각을 못 읽으면 산 것으로 친다 — 틀리면 거절 쪽으로 틀린다.
    깨진 파일(쓰는 중·사라짐)은 건너뛴다 — 다음 조회가 본다. `.key` 파일이 섞여 있다.
    `broken` 에 목록을 주면 건너뛴 깨진 파일 이름을 거기 담는다(「없다」와 「못 읽었다」를 가르려는
    쪽 — 실행기 맥박의 끝남 판정, 이슈 #1159).

    **다른 PC 의 행**(이슈 #20676)은 이 PC 의 것 뒤에 선다. 그 행에만 `pc`(PC 이름)·`lost`(그 PC 가 닿지 않아 마지막 값이다)·`sock_ok`
    (그 PC 에서 잰 소켓 유무, 모르면 None)·`proc`(그 PC 의 `{"pid", "start"}`, 강제 종료 부탁에만 쓴다)가 있다. `pid` 는 0, `proc_start` 는 빈
    글이다 — 그 PC 의 pid 로 이 PC 의 남의 프로세스를 보거나 끄지 못하게. `sock` 은 `peersock.far` 의 글이고 `lost` 면 빈 글이다. 같은 세션
    번호는 하나만 낸다: 이 PC, 닿는 PC, 닿지 않는 PC 순이다.
    `mirror/` 를 못 훑으면 `RegistryError` 다.

    이 PC 의 행은 늘 등록부에서 읽는다. 자기 자신의 거울(`mirror.LOOP`)은 1초쯤 늦어 갓 뜬 세션을 못 본다 — 시작·정지·글 넣기를 정하는 자리가
    그것을 믿으면 세션이 둘이 된다. 그리기만 하는 자리는 `shown_rows` 를 쓴다."""
    pcs = _pcs()
    return _joined(_claude_rows(read_start, broken), pcs)        # 등록부 폴더가 없어 빈 목록이어도 다른 구동기의 행은 더한다


def shown_rows(broken=None):
    """**그리기만 하는 자리**의 `registry_rows` — 자기 자신의 거울이 살아 있으면 이 PC 의 행을 등록부 대신 거기서 읽는다(이슈 #20676). 모르면
    등록부를 읽고 `mirror.miss` 에 적는다. 세션을 띄우거나 끄거나 글을 넣을지 정하는 데 쓰지 마라."""
    pcs = _pcs()
    if not pcs:
        return registry_rows() if broken is None else registry_rows(broken=broken)
    if mirror.LOOP in pcs:
        got = mirror.live(mirror.LOOP)
        if not got.lost:
            return _joined([row for row in map(_cells, got.rows or ()) if row["bg"]], pcs, _maybe_shown)
        mirror.miss("registry")
    return _joined(_claude_rows(broken=broken), pcs, _maybe_shown)


class _Rows(list):
    """`registry_rows` 의 답. `pcs` 는 읽을 때 본 거울 폴더다 — 같은 답을 받아 든 `far_home` 이 폴더를 또 훑지 않는다."""
    pcs = None


def _joined(own, pcs, maybe=None):
    """이 PC 의 행에 다른 PC 와 다른 구동기의 행을 더한다. `maybe` 는 산 목록을 한 번도 못 읽은 PC 의 행을 내는 함수다(기본 `_maybe_alive`)."""
    far = _mirrored(pcs, maybe)
    rows = own + [{**r, "pid": 0, "proc_start": "", "sock": "" if more["lost"] else peersock.far(more["pc"], r["sock"]), **more,
                   "proc": {"pid": r["pid"], "start": r["proc_start"]}} for r, more, _job in _fresh_only(far, own)]
    try:
        others = driver.live_rows()
    except driver.DriverError as e:
        raise RegistryError(str(e)) from e
    out = _Rows(rows + [{k: v for k, v in r.items() if k not in driver.MORE_CELLS} for r in others])
    out.pcs = pcs
    return out


def _cells(r):
    row = {k: r[k] if type(r.get(k)) is type(v) else v for k, v in mirror.ROW_CELLS.items()}
    row["bg"] = row["bg"] or row["sid"][:8]
    return row


def _maybe_alive(pc):
    """산 목록을 한 번도 못 읽은 PC(깨진 `live.json` 을 새로 뜬 프로세스가 볼 때)의 행 — 이슈마다 가장 새 세션이다(이슈 #20676). 빈
    목록을 내면 앞서 돌던 세션이 전부 「끝났다」로 읽히고 종료 알림이 나간다."""
    since = (_dt.datetime.now() - _dt.timedelta(days=1)).isoformat(timespec="seconds")
    try:
        conn = tracker.connect()
        try:
            got = tracker.last_sessions_of_pc(conn, pc, BOUND_ORIGINS, since)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        raise RegistryError(f"{pc} 의 산 목록도 세션 기록도 못 읽었다 — {e}") from e
    return [{"sid": r["claude_sid"], "bg": r["bg_id"], "kind": "bg"} for r in got]


MAYBE_S = 5         # 그리는 자리가 `_maybe_alive` 의 답을 기억하는 초
_MAYBE = {}         # 상태 뿌리와 PC → (잰 때, 행들)


def _maybe_shown(pc):
    """그리는 자리의 `_maybe_alive` — 열어 둔 대화가 0.2초마다 산 목록을 읽어도 SQL 은 `MAYBE_S` 에 한 번이다."""
    key, now = (mirror.root(), pc), time.monotonic()
    hit = _MAYBE.get(key)
    if hit is None or now - hit[0] >= MAYBE_S:
        hit = _MAYBE[key] = (now, _maybe_alive(pc))
    return hit[1]


LATE_S = 10         # 갓 뜬 세션이 그 PC 의 산 목록에 서기까지
_LATE = {}          # 상태 뿌리, PC, 마지막으로 들은 때 → (잰 때, 행들)


def _late(pc, age):
    """그리는 자리 — 닿지 않는 PC 에서 마지막으로 들은 때(`age` 초 앞)쯤이나 그 뒤에 띄우거나 이어 띄운 세션의 행. 산 목록에 아직 없을 뿐 끝난 것을 본 적이
    없다. 닿지 않는 동안에는 새로 뜨지 않으니 끊긴 지 오래면 가끔만 다시 읽는다."""
    heard, now = time.time() - age, time.monotonic()
    key = (mirror.root(), pc, round(heard))
    hit = _LATE.get(key)
    if hit is None or now - hit[0] >= (MAYBE_S if age < 120 else 60):
        since = _dt.datetime.fromtimestamp(heard - LATE_S).isoformat(timespec="seconds")
        try:
            conn = tracker.connect()
            try:
                got = tracker.sessions_started_on(conn, pc, since)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001
            raise RegistryError(f"{pc} 에서 갓 뜬 세션이 있는지 못 읽었다 — {e}") from e
        for old in [k for k in _LATE if k[:2] == key[:2]]:
            _LATE.pop(old, None)
        hit = _LATE[key] = (now, [{"sid": r["claude_sid"], "bg": r["bg_id"], "kind": "bg"} for r in got])
    return hit[1]


def _pcs():
    try:
        got = mirror.pcs()
    except mirror.Unreadable as e:
        raise RegistryError(f"거울을 못 읽었다({mirror.root()}) — {e.strerror or e}") from e
    return [pc for pc in got if _far(pc)] if got and owner.pc_name() else got


def _far(pc):
    """DB 나 거울이 댄 PC 이름 → 그것이 이 PC 면 빈 글(작업자 PC 의 제 이름, `owner.pc_name`), 아니면 그대로."""
    return "" if pc and pc == owner.pc_name() else pc


def has_far():
    """다른 PC 의 세션이 있을 수 있나 — 그 거울이 하나라도 있거나, 거울이 없어도 세션 행에 다른 PC 가 적혀 있나. 거울을 지웠다고 거기서 돌던
    세션이 이 PC 의 것이 되지는 않는다(이슈 #20676). 못 읽으면 `RegistryError`."""
    return _any_far(_pcs())


_TOLD = {}          # (상태 뿌리, DB 파일) → (`mirror/` 의 지문, 다른 PC 를 적은 행이 있나)


def _any_far(pcs):
    key = (mirror.root(), tracker.DB_PATH)
    if any(pc != mirror.LOOP for pc in pcs):
        _TOLD.pop(key, None)            # 지금부터 다른 PC 의 행이 적힐 수 있다 — 거울이 없어지면 다시 묻는다
        tracker.PC_WRITTEN.discard(tracker.DB_PATH)
        return True
    return _told_far(key)


def _told_far(key):
    """세션 행이나 발사 원장에 다른 PC 가 적혀 있나. SQL 은 프로세스에 한 번이고, `mirror/` 안의 폴더가 생기거나 없어졌을 때(폴더의 지문) 다시
    묻는다. 이 프로세스가 그런 행을 적었으면(`tracker.PC_WRITTEN`) 그때까지는 묻지 않고 참이다. 작업자 PC 는 제 이름의 행을 안 세고, 「없다」는 기억하지
    않는다 — 거기에는 새 PC 를 알려 줄 거울이 없다."""
    me = owner.pc_name()
    try:
        st = os.stat(key[0])
        mark = (st.st_mtime_ns, st.st_ino)
    except OSError:
        mark = None
    if not me and tracker.DB_PATH in tracker.PC_WRITTEN:
        tracker.PC_WRITTEN.discard(tracker.DB_PATH)
        _TOLD[key] = (mark, True)       # 아직 커밋 앞일 수 있어 안 묻는다. 거울이 바뀌면(그 PC 를 뺐다) 다시 묻는다
    hit = _TOLD.get(key)
    if hit is None or hit[0] != mark or me and not hit[1]:
        try:
            hit = _TOLD[key] = (mark, tracker.any_far_session() and (not me or _told_besides(me)))
        except Exception as e:  # noqa: BLE001 — 못 읽은 것은 「없다」가 아니다
            raise RegistryError(f"다른 PC 의 세션이 있는지 못 읽었다 — {e}") from e
    return hit[1]


def _told_besides(me):
    conn = tracker.connect()
    try:
        return any(conn.execute(f"SELECT 1 FROM {t} WHERE pc NOT IN ('', ?) LIMIT 1", (me,)).fetchone() for t in ("issue_session", "bg_launch"))
    finally:
        conn.close()


def _mirrored(pcs=None, maybe=None):
    """다른 PC 들의 산 목록 → `[(행, {"pc", "lost", "sock_ok"}, 잡 상태)]`. 행은 그 PC 가 말한 그대로다(pid 포함) — 밖으로 낼 때 지운다.
    닿는 PC 의 것이 앞이다. 그리는 자리(`_maybe_shown`)면 닿지 않는 PC 에서 갓 뜬 세션도 `lost` 로 낸다(`_late`). 산 목록을 한 번도 못 읽은 PC 는 거기서 돌고 있을 수 있는 세션을 `lost` 로 낸다(`_maybe_alive`). `pcs` 는 이미
    읽은 `_pcs` 의 값이다."""
    far, maybe = [], maybe or _maybe_alive
    for pc in _pcs() if pcs is None else pcs:
        if pc == mirror.LOOP:
            continue
        got = mirror.live(pc)
        rows = maybe(pc) if got.rows is None else got.rows
        if maybe is _maybe_shown and got.lost and got.rows is not None and got.age is not None:
            has = {r.get("bg") or (r.get("sid") or "")[:8] for r in rows}
            rows = rows + [r for r in _late(pc, got.age) if r["bg"] not in has]
        for r in rows:
            row, ok, job = _cells(r), r.get("sock_ok"), r.get("job_state")
            if row["bg"]:
                far.append((row, {"pc": pc, "lost": got.lost, "sock_ok": ok if isinstance(ok, bool) else None},
                            job if isinstance(job, str) else ""))
    held = {pc: _held_back(pc) for pc in dict.fromkeys(more["pc"] for _r, more, _job in far)}
    return sorted((x for x in far if not quarantine.still([x[0]], held[x[1]["pc"]])), key=lambda x: x[1]["lost"])


def _held_back(pc):
    """`pc` 에서 옮겨 간 세션 가운데 아직 멈춘 것을 못 본 것(`quarantine`) — 산 세션으로 안 센다. 허가도 콘솔도 못 받는다. 파일을 못 읽으면 어느 것인지 몰라 아무것도
    안 뺀다: 그 이슈는 거절된다."""
    try:
        return (quarantine.read(pc) or {}).get("sids", ())
    except quarantine.Unread:
        return ()


def _fresh_only(far, own):
    """`far` 에서 앞서 나온 세션 번호를 뺀 것 — 옮겨 온 세션의 옛 PC 가 닿지 않으면 거기 마지막 값이 남아 있다."""
    seen, out = {r["sid"] or r["bg"] for r in own}, []
    for x in far:
        key = x[0]["sid"] or x[0]["bg"]
        if key not in seen:
            seen.add(key)
            out.append(x)
    return out


_JOBS = {}          # 거울의 `<PC>/jobs` → {bg: (state.json 의 지문, 읽은 것 또는 None)}


_JOB_CELLS = ("state", "sessionId", "name", "cwd", "createdAt", "updatedAt")


def _read_job(path):
    """잡 상태에서 목록에 쓰는 칸만. 깨졌으면 `ValueError`, 못 읽으면 `OSError`."""
    d = mirror.read_json(path)
    if not isinstance(d, dict):
        raise ValueError("잡 상태의 꼴이 아니다")
    return {k: mirror.text(d[k]) if isinstance(d.get(k), str) else "" for k in _JOB_CELLS}


def _far_jobs(pc):
    """그 PC 거울의 잡 상태 → `({bg: _read_job 의 답 또는 None}, 못 읽었나)`. 안 바뀐 파일은 다시 안 읽고, 깨진 파일은 앞서 읽은 값이다(없으면
    None). 폴더를 못 훑으면 앞서 읽은 값과 참이다 — 한 PC 를 못 읽은 것이 이 PC 와 다른 PC 의 목록까지 막지 않는다."""
    top = os.path.join(mirror.root(), pc, "jobs")
    old, new = _JOBS.get(top) or {}, {}
    try:
        with os.scandir(top) as it:
            bgs = [e.name for e in it if claude_run.BG_ID_RE.match(e.name)]
    except FileNotFoundError:
        bgs = []
    except OSError:
        return {bg: got for bg, (_mark, got) in old.items()}, True
    for bg in bgs:
        path, hit = os.path.join(top, bg, "state.json"), old.get(bg)
        try:
            st = os.lstat(path)
            mark = (st.st_mtime_ns, st.st_size, st.st_ino)
            new[bg] = hit if hit and hit[0] == mark else (mark, _read_job(path))
        except FileNotFoundError:
            continue
        except (OSError, ValueError, RecursionError):
            new[bg] = (None, hit[1] if hit else None)      # 지문을 안 남긴다 — 다음에 다시 읽는다
    _JOBS[top] = new
    return {bg: got for bg, (_mark, got) in new.items()}, False


def _parked(bg, job, pc, lost):
    """물음을 남기고 프로세스가 꺼진 세션의 `dispatch.agents` 행 — `claude agents` 도 이런 세션을 pid 없이 계속 낸다. 무엇인지 못 읽은
    잡(None)은 모르는 세션이다."""
    d = job or dict.fromkeys(("state", "sessionId", "name", "cwd", "createdAt"), "")
    try:
        at = _dt.datetime.fromisoformat(d["createdAt"])
        started = (at - _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc)) // _dt.timedelta(milliseconds=1)
    except (ValueError, TypeError):
        started = 0
    return {**driver.agent_row({"bg": bg, "sid": d["sessionId"], "name": d["name"], "cwd": d["cwd"], "state": d["state"], "kind": "bg",
                                "started_at": started}), "pc": pc, "lost": lost or job is None}


def _newer_here(bg, job):
    """이 PC 에도 있는 잡이고 여기 것이 나중 것인가 — 옮겨 와 끝낸 세션의 옛 상태가 저쪽 거울에 남아 있다."""
    try:
        return _read_job(claude_run.job_here(bg, "state.json"))["updatedAt"] >= (job or {}).get("updatedAt", "")
    except (OSError, ValueError, RecursionError):
        return False


def far_agents(rows):
    """다른 PC 의 세션 → `dispatch.agents` 의 행에 `pc`·`lost` 를 단 것(이슈 #20676) — 산 세션과, 물음을 남기고 꺼진 세션(`_parked`, pid 가 빈
    글)이다. 꺼진 것은 잡 상태가 `blocked` 인 것만이다. `rows` 는 이 PC 의 그 행들이다(같은 번호는 뺀다). 그 명령처럼 사람 터미널 세션과 일을 안 받은 예비는 안 싣는다. `state` 는 잡 상태이고 모르면 빈 글이다. `pid` 는 있다는 표시일
    뿐이라 `<PC>:<번호>` 꼴이다 — 이 PC 의 프로세스로 읽히지 않는다. 거울을 못 읽으면 `RegistryError`."""
    pcs = [pc for pc in _pcs() if pc != mirror.LOOP]
    if not pcs:
        return []
    far = _mirrored(pcs)
    ids = {r["id"] for r in rows}
    jobs, said, blind = {}, {pc: mirror.live(pc) for pc in pcs}, set()
    for pc in pcs:              # 잡 폴더를 못 읽은 PC 의 세션은 모르는 세션이다. 읽은 적도 없으면 꺼진 세션 자리에 DB 의 마지막 세션이 선다
        jobs[pc], broken = _far_jobs(pc)
        if broken:
            blind.add(pc)
            jobs[pc] = jobs[pc] or {r["bg"]: {**dict.fromkeys(_JOB_CELLS, ""), "state": "blocked", "sessionId": r["sid"]} for r in _maybe_alive(pc)}

    def state(r, pc, job):      # 산 목록을 못 읽은 PC 의 세션(`_maybe_alive`)은 잡 파일의 상태를 쓴다
        return job if job or said[pc].rows is not None else (jobs[pc].get(r["bg"]) or {}).get("state", "")

    out = [{**driver.agent_row({**r, "state": state(r, more["pc"], job)}),
            "pid": f"{more['pc']}:{r['pid']}", "pc": more["pc"], "lost": more["lost"] or more["pc"] in blind}
           for r, more, job in _fresh_only(far, [{"sid": r["sid"], "bg": r["id"]} for r in rows])
           if r["kind"] == "bg" and r["bg"] not in ids and not (r["spare"] and not job)]
    ids |= {r["bg"] for r, _more, _job in far}
    parked = {}
    for pc in pcs:
        for bg, job in jobs[pc].items():
            if bg in ids or job is not None and job["state"] != "blocked":
                continue
            at = (job or {}).get("updatedAt", "")
            if (bg not in parked or at > parked[bg][0]) and not _newer_here(bg, job):
                parked[bg] = (at, pc, job)
    for bg in _moved_away(parked):          # 옮기기 전에 남긴 물음이다. 답은 새 PC 의 회차로 간다
        del parked[bg]
    return out + [_parked(bg, job, pc, said[pc].lost or pc in blind) for bg, (_at, pc, job) in parked.items()]


def _moved_away(bgs):
    if not bgs:
        return ()
    try:
        with contextlib.closing(tracker.connect()) as conn:
            return tracker.moved_bgs(conn, bgs)
    except Exception as e:  # noqa: BLE001
        raise RegistryError(f"옮겨 간 세션인지 못 읽었다 — {e}") from e


MOVED_WHY = "이 세션의 이슈는 다른 PC 로 옮겨 갔다 — 거기서 이어라"
LOST_TAIL = " — 그 PC 의 세션이 도는지 모른다"
UNSURE_TAIL = " — 다시 이어지면 확인한다"
WAIT_TAIL = " 기다린다"
UNLISTED_TAIL = " — 이 이슈는 사람이 띄워야 뜬다"
_CLOSED = " 에 지금 일을 시킬 수 없다"


def lost_why(pc):
    """`pc` 가 모르는 PC 면 그 까닭(사람에게 보일 글), 닿으면 빈 글. 이 PC(빈 글이나 제 이름)는 늘 빈 글이다."""
    if not _far(pc):
        return ""
    got = mirror.live(pc)
    if not got.lost:
        return ""
    import repo_state           # 함수 안 — 조사 도우미만 쓴다
    age = None if got.age is None or got.rows is None else max(0, int(got.age))
    at = ("받은 값이 없다" if age is None else f"{age}초 전 값" if age < 60 else f"{age // 60}분 전 값" if age < 3600
          else f"{age // 3600}시간 전 값")
    return f"{repo_state.josa(pc, '이', '가')} 닿지 않는다({at}){LOST_TAIL}"


class _Page:
    """목록 하나가 이슈마다의 판정(`launch_spots`)을 내는 동안 나눠 쓰는 것 — 한 번에 읽은 세션, 인계, 부탁, PC 의 형편과 폴더."""

    def __init__(self, conn, iids):
        self.sessions, self.leases = tracker.sessions_by_issue(conn, iids), tracker.leases_by_issue(conn, iids)
        self.asks, self.hub, self.away, self.table, self.facts = None, None, {}, None, None
        self.pcs, self.here, self.known, self.left, self.shown = None, None, None, None, None
        self.conn, self.iids, self._kinds, self.moves, self.chats = conn, iids, None, None, None

    def pc(self, name):
        """등록 표의 그 PC 행, 없으면 None. 표는 목록 하나에 한 번 읽는다."""
        if self.table is None:
            import pcs              # 함수 안 — `away_why` 와 같다
            self.table = {r["name"]: r for r in pcs.rows(self.conn)}
        return self.table.get(name)

    def kind(self, iid):
        """→ (이슈의 태그 글, 저장소 키). 처음 물을 때 목록의 것을 한 번에 읽는다. 이 목록의 이슈가 아니면 (None, None)이다."""
        if self._kinds is None:
            import repos            # 함수 안 — 고를 이슈가 있을 때만 쓴다
            tags = tracker.tags_by_issue(self.conn, self.iids)
            keys = repos.keys_of(self.conn, tags)
            self._kinds = {i: (tags[i], keys[i]) for i in tags}
        return self._kinds.get(iid, (None, None))

    def mirrored(self, sid, bg):
        """거울(자기 자신의 것은 빼고)이 그 세션을 아나 — 모르면 `mirror.pc_of` 의 답은 빈 글이다. 잡 폴더를 못 훑으면 아는 것으로 치고 하나씩
        묻는다. 거울을 못 읽으면 `mirror.Unreadable`."""
        if self.known is None:
            self.known = _known(mirror.pcs())
        return self.known is False or bool(sid and sid in self.known or bg and bg in self.known)


def _known(pcs):
    """PC 들의 거울에 산 행, 기록, 잡이 있는 세션의 sid 와 bg. 잡 폴더를 못 훑으면 False."""
    out = set()
    for pc in pcs:
        if pc == mirror.LOOP:
            continue
        for r in mirror.live(pc).rows or ():
            out.update((r.get("sid"), r.get("bg")))
        out.update(mirror._sessions(pc)[1])
        try:
            out.update(os.listdir(os.path.join(mirror.root(), pc, "jobs")))
        except FileNotFoundError:
            pass
        except OSError:
            return False
    return out


_PAGE = threading.local()


def _page():
    return getattr(_PAGE, "now", None)


def _leases(iid):
    """목록이 이미 읽은 그 이슈의 인계 잠금, 이슈 하나를 볼 때는 None(그때그때 읽는다)."""
    page = _page()
    return None if page is None else page.leases.get(iid, [])


def away_why(pc):
    """`pc` 에 지금 일을 시킬 수 없는 까닭(PC 이름으로 시작한다), 시킬 수 있으면 빈 글 — 「닿는 PC」의 잣대다. 산 목록이 새것이어도(`lost_why`)
    부탁의 길은 닫혀 있을 수 있다: 배포 뒤 코드를 맞추는 몇 초, 부탁을 모르는 짝. 길은 다리의 상태 파일(`pclink.links`)이 말한다."""
    page = _page()
    if page is None:
        return _away_why(pc)
    if pc not in page.away:
        page.away[pc] = _away_why(pc)
    return page.away[pc]


def _away_why(pc):
    why = lost_why(pc)
    if why or not _far(pc):
        return why
    import pclink               # 함수 안 — 다른 PC 를 만질 때만 쓴다
    row = next((r for r in pclink.links() if r["name"] == pc), None)
    head = f"{pc}{_CLOSED}"
    if row is not None and row["alive"] and row["state"] == pclink.HELD:
        return f"{head} — {row['why']}"
    if row is None or not row["alive"] or row["state"] != pclink.LINKED:
        why = row and row["alive"] and not row["state"] and row["why"]          # 도는 다리의 상태 파일이 깨졌다
        return f"{head} — {why or '다리가 이어지지 않았다'}"
    road = row["errand"] if isinstance(row.get("errand"), dict) else {}
    return "" if road.get("up") is True else f"{head} — 부탁을 받을 준비가 안 됐다" + (f"({road['why']})" if road.get("why") else "")


def unlisted(conn, pc):
    """`pc` 가 등록 표에 없거나 세션을 더 안 받게 됐나 — 어느 쪽이든 그 다리는 돌아오지 않는다. 표를 읽고만 답한다. 못 읽으면 `RegistryError` 다. 닿는지는 `away_why` 에 따로 묻는다."""
    try:
        return _no_worker(_pc_row(conn, pc))
    except Exception as e:  # noqa: BLE001 — 못 읽은 것은 「지웠다」가 아니다
        import repo_state           # 함수 안 — 조사 도우미만 쓴다
        raise RegistryError(f"{repo_state.josa(pc, '이', '가')} 등록된 PC 인지 못 읽었다 — {e}") from e


def _pc_row(conn, pc):
    import pcs                  # 함수 안 — `away_why` 와 같다
    page = _page()
    return pcs.get(conn, pc) if page is None else page.pc(pc)


def _no_worker(row):
    return row is None or row["jobs"] != "session" and row["ssh"] != "local"


def leaving_hold(conn, iid, pc, rows=None):
    """`pc` 가 세션을 그만 받는 중(`pcleave`)이라 이슈 `iid` 를 거기 새로 안 띄우는 까닭, 아니면 빈 글. 사람이 눌러도 기다린다: 커밋 안 한 변경이 거기 있어
    다른 PC 로 보내지도 않는다. 이 이슈의 산 세션이 거기 있으면 그 세션을 잇는 것이라 빈 글이다. 못 읽으면 `RegistryError`."""
    if not pc:
        return ""
    try:
        row = _pc_row(conn, pc)
    except Exception as e:  # noqa: BLE001 — `unlisted` 와 같다
        raise RegistryError(f"{pc} 가 세션을 받는지 못 읽었다 — {e}") from e
    if not (row and row["leaving"]) or iid is not None and any(s.get("pc") == pc for s in live_bound(conn, iid, registry_rows() if rows is None else rows)):
        return ""
    import repo_state           # 함수 안 — 조사 도우미만 쓴다
    return f"{repo_state.josa(pc, '이', '가')} 세션을 정리하는 중이라{WAIT_TAIL}"


def no_more(conn, iid, pc):
    """`pc` 로 프로세스를 띄우는 일을 보내기 바로 앞에 다시 묻는다 → 보내면 안 되는 까닭, 되면 빈 글(`dispatch._takes`). 자리를 고른 뒤에 빼기(`pcleave`)가 시작했거나
    다리를 끊었을 수 있다. 끊었으면 인계도 안 된다. 다 뺐거나 행이 없으면 다리까지 내려간 뒤라 보내는 길이 거절한다."""
    import pcs                  # 함수 안 — `away_why` 와 같다
    try:
        row = pcs.get(conn, pc)
    except Exception as e:  # noqa: BLE001 — `unlisted` 와 같다
        raise RegistryError(f"{pc} 가 세션을 받는지 못 읽었다 — {e}") from e
    if row is None or not row["leaving"]:
        return ""
    return unlisted_why(pc) if _no_worker(row) else leaving_hold(conn, iid, pc)


def moved_off(conn, pc, iid, bg=""):
    """이슈 `iid` 나 세션 `bg` 의 이슈를 그새 옮겨 `pc` 의 일이 아니면 까닭, 아니면 빈 글(`dispatch._takes`). 새로 띄우는 것은 지금 도는 일의 행이 선 때까지 옮긴 것만 본다:
    옮긴 뒤 자리를 기다리는 이슈를 사람이 다른 PC 에 띄우는 것은 막지 않는다."""
    if bg:
        return MOVED_WHY if tracker.moved_bgs(conn, [bg]) else ""
    m = conn.execute("SELECT pc, to_pc, done_at FROM pc_move WHERE issue_id=? AND done_at<>'' ORDER BY done_at DESC, id DESC LIMIT 1", (iid,)).fetchone() if pc and iid is not None else None
    if m is None or m["to_pc"] == pc or not m["to_pc"] and m["pc"] != pc:       # 갈 곳을 안 정한 옮김이면 새 회차는 아무 데나 간다
        return ""
    asked = conn.execute("SELECT created FROM work WHERE id=?", (work.current_id(),)).fetchone()
    if asked and asked[0] > m["done_at"]:
        return ""
    import repo_state           # 함수 안 — 조사 도우미만 쓴다
    return f"그새 이 이슈를 {repo_state.josa(m['to_pc'] or '관제소 PC', '으로', '로')} 옮겨{WAIT_TAIL}"


def unlisted_why(pc):
    """등록에서 지웠거나 세션을 더 안 받게 된 PC 에서 마지막 회차가 돈 이슈를 저절로 띄우지 않는 까닭."""
    import repo_state           # 함수 안 — 조사 도우미만 쓴다
    return f"{repo_state.josa(pc, '은', '는')} 세션을 받는 PC 로 등록돼 있지 않다{UNLISTED_TAIL}"


def home_pc(sid="", bg=""):
    """산 목록에 없는 세션이 사는 다른 PC, 이 PC 의 것이면 빈 글 — 세션 행과 발사 원장, 거기 없으면 기록과 잡이 거울에만 있는 PC 다.
    다른 PC 가 없으면(`has_far`) DB 를 안 연다. 못 읽으면 `RegistryError`."""
    if not has_far():
        return ""
    try:
        conn = tracker.connect()
        try:
            pc = tracker.pc_of_session(conn, sid=sid, bg=bg)
        finally:
            conn.close()
        return _far(pc) if pc else _record_pc(sid, bg)
    except Exception as e:  # noqa: BLE001 — 거울이든 DB 든 못 읽은 것은 「이 PC 의 것」이 아니다
        raise RegistryError(f"세션이 어느 PC 의 것인지 못 읽었다 — {e}") from e


def _record_here(sid):
    import transcript           # 함수 안 — 이 갈래만 쓴다
    return transcript.path_here(sid) is not None


def _records_here():
    """이 PC 에 Claude 기록이 있는 세션 번호 전부. 폴더를 못 훑으면 `OSError` 다 — 「없다」가 아니다."""
    import transcript           # 함수 안 — `_record_here` 와 같다
    found = set()
    try:
        with os.scandir(transcript.projects_root()) as projects:
            dirs = [p.path for p in projects if not p.name.startswith(".") and p.is_dir()]
    except FileNotFoundError:
        return found
    for d in dirs:
        try:
            with os.scandir(d) as entries:
                found.update(e.name[:-6] for e in entries if e.name.endswith(".jsonl"))
        except FileNotFoundError:
            pass                # 그새 지워졌다
    return found


def _mine(sid, bg):
    """그 세션의 기록(번호를 모르면 잡)이 이 PC 에 있나. 못 훑으면 `OSError`. 목록은 폴더를 한 번만 훑어 나눠 쓴다(`_Page`)."""
    if not sid:
        return dispatch._job_dir_exists(bg)
    page = _page()
    if page is None:
        return _record_here(sid) or sid in _records_here()
    if page.here is None:
        page.here = _records_here()
    return sid in page.here


def _record_pc(sid, bg):
    """기록과 잡이 거울에만 있는 PC, 이 PC 에도 있으면 빈 글. 거울에 먼저 묻는다 — 거울에 없으면 이 PC 에 있든 없든 답이 빈 글이라 이 PC 의
    폴더를 안 훑는다. 거울을 못 읽어도 이 PC 에 기록이 있으면 이 PC 의 것이다."""
    page = _page()
    try:
        if page is not None and not page.mirrored(sid, bg):
            return ""
        pc = _far(mirror.pc_of(sid, bg))
    except mirror.Unreadable:
        if _mine(sid, bg):
            return ""
        raise
    return "" if not pc or _mine(sid, bg) else pc


def elsewhere(sid="", bg=""):
    """그 세션이 있는 다른 PC, 이 PC 의 것이거나 모르는 번호면 빈 글(이슈 #20676) — 끝난 세션도 답한다. 이 PC 에서 도는 것이 먼저이고, 그다음 다른
    PC 의 산 목록(닿는 PC 가 앞), 끝으로 `home_pc` 다. 끄기·이어 띄우기·우편 앞에서 묻는다. 다른 PC 가 없으면 폴더 하나만 보고
    끝난다(`has_far`). 못 읽으면 `RegistryError` 인데, 거울을 못 읽어도 이 PC 에서 도는 것은 이 PC 의 것이다. 다른 구동기에는 안 묻는다 — 거기가 깨졌다고 이 PC 의 Claude 세션까지 막지 않는다."""
    try:
        if not (sid or bg) or not has_far():
            return ""
    except RegistryError:
        if alive_here(sid, bg):
            return ""
        raise
    s = {"bg_id": bg or sid[:8], "claude_sid": sid}
    if _row_of(s, _claude_rows()) is not None:
        return ""
    far = _mirrored()
    r = _row_of(s, [row for row, _more, _job in far])
    return home_pc(sid, bg) if r is None else next(more["pc"] for row, more, _job in far if row is r)


def row_pc(sid="", bg=""):
    """세션 행과 발사 원장의 `pc` 칸에 적을 값 — `elsewhere` 이고, 못 읽었으면 빈 글이다. 적기가 발사나 붙이기를 지게 하지 않는다. 빈 글로 적힌
    다른 PC 의 세션은 뒤에 `home_pc`·`far_home` 이 기록으로 다시 찾는다. 작업자 PC 에서 부르면 거기 있는 세션의 값은 그 PC 의 이름이다(칸의 빈
    글은 관제소 PC 다)."""
    try:
        pc = elsewhere(sid, bg)
    except RegistryError:
        return ""
    if pc:
        return pc
    me = owner.pc_name()
    return me if me and (alive_here(sid, bg) or dispatch._job_dir_exists(bg or sid[:8]) or sid and _record_here(sid)) else ""


def elsewhere_why(pc):
    """`elsewhere` 가 찾은 PC 의 세션을 여기서 못 건드리는 까닭(사람에게 보일 글), 빈 글이면 빈 글. 끝난 세션에도 쓰니 「돈다」고 하지 않는다."""
    return pc and (lost_why(pc) or f"이 세션은 {pc} 에 있다 — 여기서는 볼 수만 있다")


def where(sid="", bg=""):
    """→ `(그 세션이 있는 PC, 거절)`. 이 PC 면 `("", None)`, 닿는 PC 면 `(이름, None)` 이고 부탁(`errand.call`)으로 시킨다. 거절은 `(코드, 응답)`
    이다: 닿지 않는 PC(`away_why`)면 409 `{"error": 글, "elsewhere": PC}`, 어느 PC 의 것인지 못 읽었으면 502."""
    try:
        pc = elsewhere(sid, bg)
    except RegistryError as e:
        return "", (502, {"error": f"세션 목록을 못 물어봤다: {e}"})
    why = away_why(pc)
    return pc, (409, {"error": why, "elsewhere": pc}) if why else None


def elsewhere_answer(sid="", bg=""):
    """세션을 건드리는 화면 처리기의 거절 `(코드, 응답)`, 이 PC 나 닿는 PC 의 세션이면 None(이슈 #20676, `where`). 무엇이든 쓰거나 끄기 전에
    묻는다. 뒤에서 이 PC 의 파일이나 프로세스를 바로 만지는 자리는 `here_only` 로 묻는다."""
    return where(sid, bg)[1]


def here_only(sid="", bg=""):
    """이 PC 의 세션에만 하는 일의 거절 `(코드, 응답)`, 이 PC 의 세션이면 None — 닿는 PC 의 것이어도 거절한다. 꼴은 `where` 와 같다."""
    try:
        pc = elsewhere(sid, bg)
    except RegistryError as e:
        return 502, {"error": f"세션 목록을 못 물어봤다: {e}"}
    return (409, {"error": elsewhere_why(pc), "elsewhere": pc}) if pc else None


def _row_of(s, rows):
    """세션 행 `s`(`issue_session`)의 산 등록부 행 또는 None — bg 나 sid 로 맞춘다."""
    bg, sid = s["bg_id"], s.get("claude_sid") or ""
    return next((x for x in rows if x["bg"] == bg or (sid and x["sid"] == sid)), None)


def _far_in(rows):
    """`has_far` — 산 등록부 행 `rows` 를 읽을 때 본 거울 폴더로 답한다. 그것을 모르는 목록(시험 대역, None)이면 지금 훑는다."""
    pcs = getattr(rows, "pcs", None)
    return has_far() if pcs is None else _any_far(pcs)


def stop_elsewhere(conn, iid, rows, live):
    """이 이슈의 산 세션을 끄거나 이슈를 닫기 전에 묻는다 → (PC, 까닭), 다 끌 수 있으면 ("", ""). `live` 는 `live_bound` 의 값이다. 산 세션이나
    묶인 세션이 하나라도 닿지 않는 PC(`away_why`)에 있으면 까닭이 있다 — 부르는 쪽은 하나도 끄지 않는다. 다른 PC 가 없으면 SQL 이 없다.
    사람이 누른 띄우기면 등록에서 지운 PC 의 세션은 안 센다(`_kept`)."""
    for pc in dict.fromkeys(s["pc"] for s in live if s.get("pc")):
        if why := away_why(pc):
            return pc, why
    if not _far_in(rows):
        return "", ""
    bound = _bound(conn, iid)
    return _lost(conn, iid, rows, _kept(conn, iid, rows, bound)[0] if tracker.pressed() else bound)


class _Away(NamedTuple):
    """다른 PC 때문에 여기서 새로 띄우면 안 되는 까닭 — `kind` 는 `live`(거기 산 세션이 있다)·`lost`(모르는 PC)·`home`(가장 새 세션이 거기서
    끝났다)·`unlisted`(그 PC 를 등록에서 지웠다)·`unsure`(앞의 띄우기가 됐는지 모른다, `_sent`)·
    `away`(앞 회차가 돈 PC 나 고른 PC 에 지금 일을 못 시킨다)·`full`(자리가 없거나 받는 PC 가 잠깐 못 받는다, `pcpick`)·`error`(어느 PC 의 것인지 못 읽었다), 그런 것이 없으면 빈 글이다. `left` 는 산 세션을 셀 묶인 세션들이다(`_kept`) — None 이면 다 센다."""
    kind: str = ""
    pc: str = ""
    why: str = ""
    left: list = None


class Spot(NamedTuple):
    """이슈의 새 세션이 뜰 자리 — `pc`(빈 글이면 관제소 PC), 거기인 까닭 `why`(빈 글이면 고를 것이 없었다), 저절로 띄우는 길이 기다릴 까닭 `hold`.
    사람이 누른 띄우기(`tracker.pressed`)는 `hold` 를 안 보고 `pc` 로 간다(`FirmSpot` 은 본다)."""
    pc: str = ""
    why: str = ""
    hold: str = ""
    firm = False

    @property
    def held(self):
        """지금 여기에 못 띄우는 까닭 — 사람이 누른 것이면 `firm` 일 때만이다."""
        return self.hold if self.firm or not tracker.pressed() else ""


class FirmSpot(Spot):
    """사람이 눌러도 `hold` 를 기다리는 자리 — 세션을 안 받는 관제소 PC 인데 세션 PC 를 모두 빼 두었거나 저장소가 있는 세션 PC 가 없다. 관제소 PC 를 고르면 거기 뜬다."""
    __slots__ = ()
    firm = True


LAST_WHY = "앞 회차가 돈 PC"


def launch_spot(conn, iid, pick=None, rows=None, repo=None):
    """이 이슈의 새 세션이 뜰 자리(`Spot`) — 사람이 고른 `pick`(None 이면 안 골랐다), 앞 회차가 돈 PC, 자리가 남은 PC(`pcpick.pick`) 차례다. 앞 회차가
    있으면 관제소 PC 였어도 고르지 않고(세션을 안 받게 된 관제소 PC 는 `_seat`), 그 PC 의 자리가 차면 저절로 띄우는 길은 거기를 기다린다. 앞 회차의 PC 는 닿지 않아도 그 이름이다. 사람이 누른
    띄우기는 등록에서 지운 PC 의 회차를 건너뛴다(`_kept`). 다른 PC 가 없으면 SQL 이 없다. 못 읽으면 `RegistryError`. `rows` 는 이미 읽은 산 등록부 행이고
    `repo` 는 띄우면서 정할 저장소 키다."""
    if pick is not None:
        return Spot(_picked(pick))
    if not _far_in(rows):
        return Spot()
    pc, why = _seat(conn, iid, rows, repo=repo)
    if pc and tracker.pressed() and away_why(pc) and unlisted(conn, pc):
        rows = registry_rows() if rows is None else rows
        pc, why = _seat(conn, iid, rows, _kept(conn, iid, rows, _bound(conn, iid))[0], repo)
    if pc is None:
        return _choose(conn, iid, rows, repo)
    return Spot(pc, why, _home_full(conn, iid, pc, rows))


def talk(conn, iid):
    """일반 대화인가. 목록 하나가 이슈마다 물을 때는 한 번만 읽는다."""
    page = _page()
    if page is None:
        return tracker.is_chat(tracker.get(conn, iid))
    if page.chats is None:
        page.chats = {r[0] for r in conn.execute("SELECT id FROM issue WHERE kind=? AND id IN (SELECT value FROM json_each(?))",
                                                 (tracker.CHAT_KIND, json.dumps(list(page.iids))))}
    return iid in page.chats


LIVE_HERE_WHY = "이 이슈의 산 세션이 관제소 PC 에 있다"


def _seat(conn, iid, rows, bound=None, repo=None):
    """→ (다음 회차가 이을 PC, 까닭), 새로 고를 이슈면 (None, ""). `_ran` 의 답이되, 관제소 PC 가 세션을 안 받게 됐으면 거기 남긴 것이 없는 이슈(`pcpick.stays`)는
    산 세션이 거기 없을 때 새로 고른다. 산 세션을 못 읽으면 `RegistryError` 다 — 모르는 채 다른 PC 에 띄우면 둘이 된다."""
    home = _ran(conn, iid, rows, bound)
    if home != "":
        return home, LAST_WHY if home else ""
    import pcpick               # 함수 안 — `_by_facts` 와 같다
    page = _page()
    try:                        # 관제소 PC 가 세션을 받으면 이슈의 태그도 안 읽는다
        if page is not None:
            page.facts = page.facts or pcpick.Facts(conn, rows)
        if not (pcpick.hub_only(conn) if page is None else page.facts.alone):
            return "", ""
    except sqlite3.Error as e:
        raise RegistryError(f"관제소 PC 가 세션을 받는지 못 읽었다 — {e}") from e

    why = _by_facts(conn, iid, rows, lambda m, f, tags, key: m.stays(conn, iid, f, repo or key, tags, lambda: talk(conn, iid)))
    if why != "":
        return "", why or ""
    rows = registry_rows() if rows is None else rows
    if any(not s.get("pc") for s in live_bound(conn, iid, rows, bound)):
        return "", LIVE_HERE_WHY
    return None, ""


def launch_pc(conn, iid, pick=None, rows=None, repo=None):
    """`launch_spot` 의 PC 이름, 관제소 PC 면 빈 글."""
    return launch_spot(conn, iid, pick, rows, repo).pc


def _choose(conn, iid, rows, repo=None):
    """앞 회차가 없는 이슈가 뜰 자리. 목록 하나가 이슈마다 물을 때는 PC 의 형편을 한 번만 읽는다."""
    return _by_facts(conn, iid, rows, lambda m, f, tags, key: m.pick(conn, iid, repo or key, facts=f, tags=tags))


def _home_full(conn, iid, home, rows, bound=None):
    """앞 회차의 PC `home`(빈 글이면 관제소 PC)에 자리가 날 때까지 기다릴 까닭, 자리가 있거나 사람이 누른 것이면 빈 글. 이 이슈의 산 세션이 거기
    있으면 그 자리를 잇는 것이라 안 기다린다. 닿지 않는 PC 의 자리는 안 센다 — 그 까닭은 `away_why` 가 말한다."""
    if tracker.pressed() or away_why(home):
        return ""

    def own():
        return {x for s in (_bound(conn, iid) if bound is None else bound) for x in (s["bg_id"], s.get("claude_sid")) if x}
    return _by_facts(conn, iid, rows, lambda m, f, tags, key: m.full(conn, iid, home, f, own, repo=key, tags=tags))


@driver.asks_issue
def _by_facts(conn, iid, rows, ask):
    """`ask(pcpick, 형편, 태그 글, 저장소 키)` 의 답 — 뒤의 둘은 목록이 이미 읽은 것이고, 이슈 하나를 볼 때는 None 이다."""
    import pcpick               # 함수 안 — 다른 PC 가 있을 때만 쓴다. pcpick 이 이 모듈을 싣는다
    page = _page()
    try:
        if page is None:
            return ask(pcpick, pcpick.Facts(conn, rows), None, None)
        page.facts = page.facts or pcpick.Facts(conn, rows)
        return ask(pcpick, page.facts, *(page.kind(iid) if page.facts.far else (None, None)))
    except RegistryError:
        raise
    except Exception as e:  # noqa: BLE001 — 못 읽은 것은 「관제소 PC」가 아니다
        raise RegistryError(f"어느 PC 에 자리가 있는지 못 읽었다 — {e}") from e


def busy(e):
    """못 읽은 까닭이 DB 가 잠깐 잠긴 것인가 — 다음 차례에 다시 읽으면 된다."""
    while e is not None:
        if isinstance(e, sqlite3.OperationalError) and ("locked" in str(e) or "busy" in str(e)):
            return True
        e = e.__cause__
    return False


def launch_spots(conn, iids):
    """`launch_places` 의 PC 이름만 → {이슈: (뜰 PC, `_Away`)}."""
    return {i: (spot.pc, away) for i, (spot, away) in launch_places(conn, iids).items()}


def launch_places(conn, iids):
    """목록의 띄우기 단추가 쓰는 판정 → {이슈: (`Spot`, `_Away`)} — 사람이 누르면 `launch_pc` 가 고를 자리와 까닭, 그때 막을 까닭이다. 이슈 화면과 누른 뒤의
    가드와 같은 함수이고, 읽는 것은 이슈가 몇이든 한 번씩이다. 다른 PC 가 없으면 SQL 도 등록부 읽기도 없이 빈 사전이다. 못 읽으면 `RegistryError`."""
    if not iids or not may_block():
        return {}
    rows, out = registry_rows(), {}
    try:
        with _paged(_Page(conn, iids)), tracker.hand_press(preview=True):
            for iid in iids:
                out[iid] = launch_spot(conn, iid, rows=rows), _away(conn, iid, rows, None)
    except sqlite3.Error as e:
        raise RegistryError(f"이슈의 세션을 못 읽었다 — {e}") from e
    return out


@contextlib.contextmanager
def _paged(page):
    before, _PAGE.now = _page(), page
    try:
        yield
    finally:
        _PAGE.now = before


def far_blocks(conn, iids):
    """→ 이슈 번호를 받아 `far_block` 을 답하는 함수. `iids` 의 세션과 PC 의 형편을 한 번만 읽어 나눠 쓴다 — 여럿을 잇따라 거르는 자리(승인 대기열)의
    것이다. 띄우기 앞의 물음은 그때그때 `far_block` 이다."""
    rows, page = registry_rows(), _Page(conn, iids)

    def ask(iid):
        with _paged(page):
            return far_block(conn, iid, rows)
    return ask


def _picked(pc):
    """고른 PC 의 이름(`dispatch.pick_pc` 의 값이나 폼의 글자) → 관제소 PC 면 빈 글."""
    return "" if pc == dispatch.CONSOLE_PC else _far(pc)


def _kept(conn, iid, rows, bound):
    """→ (`bound` 에서 닿지 않고 등록에서도 지운 PC 의 세션을 뺀 것, 저절로 띄우는 길을 막는 그런 PC). 그 PC 는 돌아올 일이 없어 기다릴 수 없다:
    사람이 누르면 띄우고(`tracker.pressed`), 저절로는 그 뒤에 관제소가 띄운 회차가 있을 때만 띄운다 — 그 회차는 가드가 옛 세션이 끝난 것을 봤거나
    사람이 눌러서 떴다. 인계로 넘긴 세대는 안 막는다(`far_home` 과 같다). 못 읽으면 `RegistryError`."""
    def at(s):
        r = _row_of(s, rows)
        return r.get("pc", "") if r is not None else _far(s["pc"]) if s["pc"] else _record_pc(s.get("claude_sid") or "", s["bg_id"])
    page = _page()
    if page is not None and page.pcs is None:
        page.pcs = _pcs()
    gone = {pc for pc in {*(_pcs() if page is None else page.pcs), *(_far(s["pc"]) for s in bound)} - {"", mirror.LOOP}
            if away_why(pc) and unlisted(conn, pc)}
    if not gone or not bound:
        return bound, ""
    over = tracker.lease_handed_off(conn, iid, to={s["bg_id"] for s in bound}, leases=_leases(iid))
    left, block, ran = [], "", False
    try:
        for s in bound:                 # 새것부터다
            if (pc := at(s)) not in gone:
                left.append(s)
                ran = ran or s["origin"] == "launch"
            elif not ran and s["bg_id"] not in over:
                block = block or pc
    except Exception as e:  # noqa: BLE001 — `home_pc` 와 같다
        raise RegistryError(f"세션이 어느 PC 의 것인지 못 읽었다 — {e}") from e
    return left, block


def _away(conn, iid, rows, there="", *, bound=None, skip=(), wake=False, pick=None, over=()):
    """이 이슈의 새 세션을 `there`(빈 글이면 이 PC, None 이면 `launch_pc` 가 고를 자리)에서 띄우는 것을 다른 PC 가 막나 → `_Away`. `pick` 은 사람이
    고른 PC 이고 앞 회차의 PC 와 달라도 된다. 닿는 PC 의 산 세션은 이 PC 의 것과 같이 `live_bound` 가 센다. 발사 문(`launchgate`)과 가드(`check_start`)와
    끄기 앞의 물음(`start_elsewhere`)이 모두 이 하나로 판정한다. 갈리면 문은 지나가고 가드가 거절해, 잠깐 끊긴 PC 하나가 이슈에 「사람이 띄울
    판」을 단다(이슈 #20676). `skip` 은 안 세는 산 세션이고 `wake` 면 `home` 을 안 본다. `over` 는 방금 정지를 확인한 세션이다 — 산 목록에 없는
    것이 「아직 안 보인다」가 아니라 끝난 것이다. 다른 PC 가 없으면 이슈의 SQL 이 없다."""
    pick, there = pick and _picked(pick), there and _picked(there)
    try:
        far = _far_in(rows)
    except RegistryError as e:
        return _Away("error", "", str(e))
    if not far:
        return _sent(conn, iid, rows, bound, {*skip, *over}, wake, hub=False) if _asking() else _Away()
    every = _bound(conn, iid) if bound is None else bound
    try:
        left, gone = (every, "") if wake else _kept(conn, iid, rows, every)
    except RegistryError as e:
        return _Away("error", "", str(e))
    return _away_of(conn, iid, rows, there, every, left, gone, skip, wake, pick, over)._replace(left=left)


def _away_of(conn, iid, rows, there, every, bound, gone, skip, wake, pick, over=()):
    """`_away` 의 몸 — 다른 PC 가 있을 때. `every` 는 묶인 세션 전부, `bound`·`gone` 은 `_kept` 의 값이다."""
    live = [s for s in live_bound(conn, iid, rows, bound) if s["bg"] not in skip]
    pc = next((s["pc"] for s in live if s.get("pc") and not s["lost"] and away_why(s["pc"])), "")
    if pc:                      # 눈에 보이는 산 세션이 먼저다 — 옛 회차의 끊긴 PC 를 대면 어디서 이을지 못 찾는다
        return _Away("live", pc, _live_why(live, bound))
    pc, why = _lost(conn, iid, rows, bound)
    if why:
        return _Away("lost", pc, why)
    sent = _sent(conn, iid, rows, every, {*skip, *over}, wake)
    if sent.why or wake:
        return sent
    if gone and not tracker.pressed():
        return _Away("unlisted", gone, unlisted_why(gone))
    if pick is None:
        try:
            home = _seat(conn, iid, rows, bound)[0]
            spot = _choose(conn, iid, rows) if home is None and there is None else None
        except RegistryError as e:
            return _Away("error", "", str(e))
        if home is None:            # 앞 회차가 없다 — `there` 가 어디든 막을 것이 없다
            if spot is None:
                return _Away()
            if spot.held:
                return _Away("full", "", spot.held)
            home = spot.pc
        elif there is not None:
            repairing = bool(skip) and not tracker.repair_line(conn, iid, every).isdisjoint(skip)     # 수리 세션(과 그 세대) 자신의 인계
            return _Away() if home == there or repairing else _Away("home", home, _home_why(home, there))
        else:
            try:
                hold = _home_full(conn, iid, home, rows, bound)
            except RegistryError as e:
                return _Away("error", "", str(e))
            if hold:
                return _Away("full", home, hold)
        pick = home
    if why := away_why(pick or ""):
        return _Away("away", pick, why)
    try:
        hold = leaving_hold(conn, iid, pick or "", rows)
    except RegistryError as e:
        return _Away("error", "", str(e))
    return _Away("full", pick, hold) if hold else _Away()


SEEN_SEC = 15           # 방금 띄운 세션이 거울에 보일 때까지. 보통 1~3초다


def _looped():
    """이 PC 의 띄우기도 다리를 지나나(`[pc] loopback_errand`) — 그러면 이 PC 의 것도 떴는지 모를 수 있다."""
    import pclink               # 함수 안 — `away_why` 와 같다
    return pclink.loopback_errand()


def _asking():
    """다른 PC 가 없는 지금도 떴는지 모르는 띄우기가 있을 수 있나 — 자기 다리를 지나거나, 다리를 끄고 다른 PC 를 지우기 전에 보낸 것이다."""
    return _looped() or dispatch.errand.used()


def _sent(conn, iid, rows, bound, skip, wake, *, hub=True):
    """다리로 보낸 띄우기 가운데 떴는지 모르는 것(`unsure`), 도는 중인 것, 떴는데 아직 이 이슈의 회차가 아닌 것(거울에 보여도 산 세션으로 못
    센다. 부른 쪽이 적거나 정산이 끝낼 때까지다), 막 떠서 아직 거울에 안 보이는 것 → `_Away`. 거울에 없다는 것만으로는 「안 떴다」가 아니다. 이어 띄우기는 이 이슈의 세션을 깨운 것만 센다. 같은 세션을 다시 깨우는 것은 `skip` 이
    뺀다. 띄운 뒤에 관제소가 멈춘 세션(`tracker.stopped_after`)은 목록에 없는 것이 끝난 것이다. 관제소 PC 의 띄우기와 이어 띄우기(`_hub_hold`)도 센다: 옮긴 이슈의 회차와 사람의 띄우기가 겹친다. `hub=False` 는 다른 PC 가 없을 때이고, 그때 `wake` 면 새로 띄우기만 본다."""
    now, just = _dt.datetime.now(), (_dt.datetime.now() - _dt.timedelta(seconds=SEEN_SEC)).isoformat(timespec="seconds")
    if (page := _page()) is None:
        got = tracker.errands_open(conn, iid, just)
    else:
        if page.asks is None:
            page.asks = tracker.errands_open(conn, None, just)
        got = [r for r in page.asks if r["kind"] == "resume" or r["issue_id"] == iid]
    seen, moved, ids = {r["bg"] for r in rows or ()} | {(r.get("sid") or "")[:8] for r in rows or ()}, None, None

    def own():
        nonlocal ids
        if ids is None:
            ids = {x for s in (_bound(conn, iid) if bound is None else bound) for x in (s["bg_id"], (s.get("claude_sid") or "")[:8])}
        return ids
    if hub and (why := _hub_hold(conn, iid, skip, seen, own)):
        return _Away("unsure", "", why)
    if not got:
        return _Away()
    mine = own()
    for r in got:
        p, woke = r["payload"], r["kind"] == "resume"
        bg = (p.get("session_id") or "")[:8] if woke else str(r["result"].get("id8") or "")
        if not p.get("pc") or woke and (wake and not hub or bg not in mine) or bg and bg in skip:
            continue
        if not woke and p["pc"] != mirror.LOOP:
            if moved is None and page is not None:
                page.moves = tracker.moves_by_issue(conn, page.iids) if page.moves is None else page.moves
                moved = page.moves.get(iid, {})
            moved = tracker.moves_done(conn, iid) if moved is None else moved
            if (r["created"] or "") <= moved.get(p["pc"], ""):     # 옮긴 뒤로는 안 기다린다 — 떴어도 격리가 멈춘다
                continue
        name = pc_label(p["pc"])
        did = f"세션 {bg} 를 이어 띄" if woke else "띄"
        if r["state"] == "done":
            if not woke and r["loose"] and bg not in mine:
                return _Away("unsure", p["pc"], f"{name} 에 방금 띄웠다 — 이 이슈의 회차로 적을 때까지{WAIT_TAIL}")
            if bg in seen or p["pc"] == mirror.LOOP and (not hub or _ended(bg, r["created"])) or tracker.stopped_after(conn, bg, r["id"]):
                continue
            return _Away("unsure", p["pc"], f"{name} 에 방금 {did}웠다 — 산 목록에 보일 때까지{WAIT_TAIL}")
        if r["state"] != "uncertain" and (r["lease_until"] or "") > now.isoformat(timespec="seconds"):
            return _Away("unsure", p["pc"], f"{name} 에 {did}우는 중이라{WAIT_TAIL}")
        return _Away("unsure", p["pc"], unsure_why(p["pc"], did))
    return _Away()


LAUNCHED_SEC = 60           # 떴다고 답한 뒤 회차 행이 서기까지 — 보통 1초 안이다


def hub_launches(conn, iid=None):
    """다리를 안 지난 띄우기와 이어 띄우기(관제소 PC 의 것) 가운데 도는 중이거나 방금 됐거나 됐는지 모르는 것 → 새것부터 `[{issue_id, kind, state, created, updated, bg,
    loose}]`. `loose` 는 그 회차가 아직 이슈에 없다는 것이다 — 세션 번호를 모르면 띄우기 시작한 뒤에 선 회차가 있나로 가른다. `iid` 가 None 이면 모든 이슈의 것이다. 이어
    띄우기(`resume`) 행에는 이슈가 없어 늘 다 주고, 부르는 쪽이 세션으로 고른다."""
    mine, who = ("w.issue_id IS NOT NULL", ()) if iid is None else ("w.issue_id=?", (int(iid),))
    head = "SELECT w.id, w.issue_id, w.kind, w.state, w.created, w.updated, COALESCE(CASE WHEN json_valid({0}) THEN {1} END,'') AS bg FROM work w WHERE "
    new, woke = head.format("w.result", "json_extract(w.result,'$.id8')"), head.format("w.payload", "substr(json_extract(w.payload,'$.session_id'),1,8)")
    ran = f" AND NOT {tracker._ASKED} AND (w.state IN ('leased','started') AND w.lease_until>=? OR w.state IN ('done','uncertain') AND w.updated>=?)"
    now, late, just = work._now(), work._now(-LAUNCHED_SEC), work._now(-SEEN_SEC)
    return [dict(r) for r in conn.execute(
        f"SELECT x.*, NOT EXISTS (SELECT 1 FROM issue_session s WHERE s.issue_id=x.issue_id AND s.bg_id<>'' AND CASE WHEN x.bg<>'' THEN s.bg_id=x.bg ELSE s.created>=x.created END)"
        f" AS loose FROM ({new}{mine} AND w.kind IN ('launch','session'){ran}"
        f" UNION ALL {woke}w.executor_id='local' AND w.state IN ('leased','started','uncertain') AND w.kind='resume'{ran}"
        f" UNION ALL {woke}w.id > (SELECT MAX(id) FROM work) - 500 AND w.state='done' AND w.kind='resume' AND NOT {tracker._ASKED} AND w.updated>=?) x ORDER BY x.id DESC",
        (*who, now, late, now, late, just))]


def _hub_hold(conn, iid, skip, seen, mine):
    """관제소 PC 의 띄우기나 이어 띄우기 때문에 기다릴 까닭, 없으면 빈 글 — 그 세션은 회차가 서거나 산 목록(`seen`)에 보이기 전이라 산 세션으로 안 세진다. `skip` 의 세션은
    안 센다. `mine()` 은 이 이슈의 세션 번호들이다."""
    if (page := _page()) is None:
        got = hub_launches(conn, iid)
    else:
        if page.hub is None:
            page.hub = hub_launches(conn)
        got = page.hub
    just = work._now(-SEEN_SEC)
    for r in got:
        bg, woke = r["bg"], r["kind"] == "resume"
        if bg and bg in skip or (bg not in mine() if woke else r["issue_id"] != iid):
            continue
        did = f"세션 {bg} 를 이어 띄" if woke else "띄"
        if r["state"] in ("leased", "started"):
            return f"관제소 PC 에 {did}우는 중이라{WAIT_TAIL}"
        if not woke and r["loose"]:
            return (f"관제소 PC 에 방금 띄웠다 — 이 이슈의 회차로 적을 때까지{WAIT_TAIL}" if r["state"] == "done" else
                    f"관제소 PC 에 띄우다 답이 끊겨, 떴는지 보일 때까지{WAIT_TAIL}")
        if not bg or bg in seen or r["updated"] < just and not (woke and r["state"] == "uncertain") or _ended(bg, r["created"]):
            continue
        return (f"관제소 PC 에 {did}우다 답이 끊겨, 떴는지 보일 때까지{WAIT_TAIL}" if r["state"] == "uncertain" else
                f"관제소 PC 에 방금 {did}웠다 — 산 목록에 보일 때까지{WAIT_TAIL}")
    return ""


def _ended(bg, since):
    """`since` 뒤에 관제소 PC 에서 뜬 세션이 벌써 끝났나 — 잡 기록이 그렇게 말할 때만 참이다. 산 목록에 없는 것이 「아직 안 보인다」인지 가른다."""
    import sessionwake          # 함수 안 — sessionwake 가 이 모듈을 싣는다
    return sessionwake.ended_since(sessionwake.job_state(bg), _dt.datetime.fromisoformat(since).timestamp())


LAUNCH_LOCK = "launch.lock"  # `run/` 아래 — 이슈 번호가 자리(바이트)인 잠금 하나


def launch_mark(conn, iid):
    """`launch_alone` 이 그 뒤에 선 띄우기와 이어 띄우기를 셀 자리 — 가장 새 일의 번호. 가드를 묻기 앞에서 잰다."""
    return conn.execute("SELECT COALESCE(MAX(id),0) FROM work").fetchone()[0]


def launch_alone(conn, iid, run, *, again=None, always=False, mark=None, skip=()):
    """한 이슈의 띄우기 `run()` 을 한 번에 하나만 한다 → (물러설 까닭, `run` 의 답). 가드를 함께 지난 둘은 서로의 일 기록이 서기 전이라 가드로는 안 갈린다: 잠금을 쥔 채 다시
    묻고(`again` 이 `check_start` 의 답을 주거나, `mark` 뒤에 선 띄우기가 있나) 바로 띄운다. 쥔 프로세스가 죽으면 풀린다. `skip` 은 안 세는 세션(부른 세션)이다.

    다른 PC 가 없으면 `check_start` 가 띄우는 중인 것을 안 센다(목록 화면도 부르는 함수라 SQL 을 안 늘린다). 그래서 `mark` 쪽을 늘 묻고, `always` 면 이어 `again` 도
    묻는다(이슈 #20910). 차례가 이래야 진 쪽의 까닭이 먼저 뜬 쪽의 산 세션이나 인계 잠금이 아니라 늘 「기다린다」(`waits`)이고, 실패로 안 세진다."""
    def woken():
        """`mark` 뒤에 이 이슈의 세션을 이어 띄웠나 — 벌써 산 목록에 보여 `_sent` 가 안 세는 것이다."""
        got = {r[0] for r in conn.execute("SELECT substr(json_extract(payload,'$.session_id'),1,8) FROM work WHERE id>? AND kind='resume'"
                                          " AND state NOT IN ('refused','failed') AND json_valid(payload)", (mark,))}
        got -= set(skip)
        return bool(got) and any(s["bg_id"] in got or (s.get("claude_sid") or "")[:8] in got for s in _bound(conn, iid))

    def newer():
        why = _sent(conn, iid, registry_rows(), None, set(skip), False).why
        if not why and (conn.execute("SELECT 1 FROM work WHERE issue_id=? AND kind IN ('launch','session') AND id>? AND state NOT IN ('refused','failed') LIMIT 1",
                                     (int(iid), mark or 0)).fetchone() or mark is not None and woken()):
            why = f"그새 같은 이슈를 띄웠다 — 형편을 다시 볼 때까지{WAIT_TAIL}"
        return Verdict(not why, why)

    fd = None
    try:
        try:
            far = has_far()
            fd = _launch_lock(iid)
            if fd is None:
                return f"같은 이슈를 먼저 띄우는 일이 있다 —{WAIT_TAIL}", None
            v = again() if far and again else newer()
            if v.ok and always and not far:
                v = again()
        except (RegistryError, sqlite3.Error, OSError) as e:        # 아직 안 띄웠다
            return f"같은 이슈를 띄우는 일이 있는지 못 읽어({e}){WAIT_TAIL}", None
        return ("", run()) if v.ok else (v.reason, None)
    finally:
        if fd is not None:
            os.close(fd)


def outrun(why):
    """`launch_alone`·`wake_alone` 의 까닭 `why` 가 같은 이슈의 다른 띄우기에 진 것뿐인가 — 다른 PC 가 없는데 기다리면 풀리는 까닭이다. 다른 PC 가 있으면(못 읽어도) 끊긴
    PC 일 수 있어 거짓이다."""
    try:
        return waits(why) and not has_far()
    except RegistryError:
        return False


RUNS_WHY = "그 세션은 이미 돌고 있다"


def wake_alone(sid, run, *, once=False):
    """세션 `sid` 의 이어 띄우기 `run()` 을, 그 세션이 묶인 이슈마다의 띄우기 잠금(`launch_alone` 의 것)을 쥔 채 가드(`coord.check_wake`)를 다시 묻고 한다 → (물러설 까닭,
    `run` 의 답). 까닭이 `waits` 면 글을 든 채 다시 부르면 된다. 잠금은 번호 차례로 쥐고 하나라도 남이 쥐었으면 다 놓고 물러나 서로 안 기다린다. `once` 면 그 세션이 이 PC 에서 이미
    돌 때 `RUNS_WHY` 다. 조정 이슈는 제 칸과 제 잠금이 있어 안 쥔다. 이슈가 없는 세션이면 `run()` 뿐이다. 다른 PC 가 없으면 가드가 띄우는 중인 것을 안 세어 여기서 센다
    (`launch_alone` 과 같다, 이슈 #20910)."""
    bg, fds = sid[:8], []
    try:
        try:
            import coord        # 함수 안 — coord 가 이 모듈을 싣는다
            with contextlib.closing(tracker.connect()) as conn:
                mine = [iid for iid in sorted({r["issue_id"] for r in tracker.issues_of_session(conn, bg) if r["origin"] in BOUND_ORIGINS})
                        if not coord.is_coord(tracker.get(conn, iid))]
                for iid in mine:
                    fd = _launch_lock(iid)
                    if fd is None:
                        return f"#{iid} 의 세션을 먼저 띄우는 일이 있다 —{WAIT_TAIL}", None
                    fds.append(fd)
                if fds and (why := coord.check_wake(conn, bg, resume=True)):
                    return why, None
                if fds and not has_far():
                    rows = registry_rows()
                    if why := next((w for iid in mine if (w := _sent(conn, iid, rows, None, {bg}, True).why)), ""):
                        return why, None
                if fds and once:
                    rows = registry_rows()
                    if any(r["sid"] == sid and not r.get("pc") for r in rows):
                        return RUNS_WHY, None
                    if why := _hub_hold(conn, 0, (), (), lambda: {bg}):     # 다른 프로세스가 방금 깨워 아직 안 보인다
                        return why, None
        except (RegistryError, sqlite3.Error, OSError) as e:        # 아직 안 띄웠다
            return f"같은 이슈를 띄우는 일이 있는지 못 읽어({e}){WAIT_TAIL}", None
        return "", run()
    finally:
        for fd in fds:
            os.close(fd)


def _launch_lock(iid):
    """이슈의 띄우기 잠금 → 쥔 파일의 번호, 남이 쥐었으면 None. 여는 자리마다의 잠금(OFD)이라 같은 프로세스의 다른 스레드와도 갈린다."""
    path = wdhome.own_in_test(wdhome.path("run", LAUNCH_LOCK))
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.fcntl(fd, fcntl.F_OFD_SETLK, struct.pack("hhqqi4x", fcntl.F_WRLCK, os.SEEK_SET, int(iid), 1, 0))
        return fd
    except OSError as e:
        os.close(fd)
        if isinstance(e, (BlockingIOError, PermissionError)):
            return None
        raise


def unsure_why(pc, did="띄"):
    """다리로 보낸 띄우기가 됐는지 몰라 정산(`errand.settle`) 전에는 새로 안 띄우는 까닭."""
    return f"{pc_label(pc)} 에 {did}웠는지 모른다{UNSURE_TAIL}"


def pc_label(pc):
    """사람에게 보일 PC 이름 — 자기 자신에게 놓은 다리는 이 PC 다."""
    return "이 PC" if pc == mirror.LOOP else pc


def start_elsewhere(conn, iid, rows, there="", *, skip=(), pick=None):
    """산 세션을 다 끈 뒤에도 `check_start` 가 다른 PC 때문에 거절할 이슈인가 → (PC, 까닭), 아니면 ("", ""). 끄고 띄우는 길이 끄기 **앞에서** 묻는다 —
    끈 뒤에 거절을 받으면 세션만 잃는다. 못 읽으면 `RegistryError`. `skip` 은 안 세는 산 세션(부른 세션)이다. 다른 PC 가 없으면 SQL 이 없다."""
    mine = live_bound(conn, iid, rows) if there is None and _far_in(rows) else ()
    off = {x for s in mine if not s.get("pc") and s["bg"] not in skip for x in (s["bg"], s["sid"]) if x}
    if off:                     # 끈 뒤의 자리를 묻는다 — 세션을 안 받는 관제소 PC 의 이슈는 산 세션이 없어지면 새로 고른다(`_seat`)
        rows = [r for r in rows if r.get("pc") or off.isdisjoint((r["bg"], r["sid"]))]
    got = _away(conn, iid, rows, there, skip=skip, pick=pick, over=off)
    if got.kind == "error":
        raise RegistryError(got.why)
    return got.pc, got.why


def far_block(conn, iid, rows=None, pick=None):
    """발사 문이 묻는 까닭 — `launch_pc` 가 고를 자리(`pick` 은 사람이 고른 PC)에서 띄우면 안 되는 까닭이다. `rows` 를 안 주면 다른 PC 가 있을 때만 산
    목록을 읽는다. 못 읽으면 `RegistryError`."""
    return far_hold(conn, iid, rows, pick)[1]


def far_hold(conn, iid, rows=None, pick=None, *, room=True):
    """→ `far_block` 의 `(닿지 않아 기다릴 PC, 까닭)`. 닿지 않아서가 아니면 PC 가 빈 글이다. `room=False` 면 닿는 PC 가 지금 새 세션을 못 받는 것(자리가
    찼다, 빼 두었다)을 안 센다 — 산 세션에 글을 넣거나 뒤의 일을 기다리게 거는 데는 상관없다."""
    got = _gate(conn, iid, rows, pick)
    if got.kind == "full" and not room:
        return "", ""
    return got.pc if got.kind in ("lost", "away") else "", got.why


def running_hold(conn, iid, rows):
    """이 이슈의 세션이 다른 PC 에서 돌고 있을지 모르는 까닭, 없으면 빈 글 — 띄우지 않고 세션이 끝나기만 기다리는 쪽이 묻는다. 거기서 끝난 것을 알면 그 PC 에
    지금 일을 못 시켜도(`away`), 새로 띄울 자리가 없어도(`full`) 기다릴 것이 없다. 못 읽으면 `RegistryError`."""
    got = _gate(conn, iid, rows)
    return "" if got.kind in ("away", "full") else got.why


def far_at(conn, iid):
    """→ `far_block` 의 `(PC, 까닭)` — 어떤 까닭이든 그 PC 를 댄다. 맡겨 둔 것(`farwait`)이 무엇을 기다리나다."""
    got = _gate(conn, iid)
    return got.pc, got.why


def may_block():
    """다른 PC 나 떴는지 모르는 띄우기가 이슈를 막을 수 있나 — 거짓이면 산 목록도 SQL 도 볼 것이 없다. 못 읽으면 `RegistryError`."""
    return has_far() or _asking()


def _gate(conn, iid, rows=None, pick=None):
    if rows is None:
        if not may_block():
            return _Away()
        rows = registry_rows()
    got = _away(conn, iid, rows, None, pick=pick)
    if got.kind == "error":
        raise RegistryError(got.why)
    return got


def wait_why(pc):
    """`pc` 가 닿을 때까지 줄에 세워 두는 까닭."""
    import repo_state           # 함수 안 — 조사 도우미만 쓴다
    return f"{repo_state.josa(pc, '이', '가')} 닿지 않아{WAIT_TAIL}"


def lost_hold(conn, iid, rows, bound=None):
    """이 이슈에 묶인 세션이 모르는 PC 에 있으면 거절 사유, 아니면 빈 글(이슈 #20676). 마지막 값에 그 세션이 없어도 세션 행의 `pc` 가 그
    PC 면 거절이다 — 끊기기 직전에 뜬 세션은 거기 안 실린다. 인계로 넘긴 옛 세대는 마지막 값에 살아 있을 때만 센다(`_broken_driver_hold`
    와 같다). 세션이 다른 곳에 살아 있는 것이 보이면 그 PC 는 안 묻는다. `bound` 는 이미 읽은 `_bound` 의 값이다."""
    return _lost(conn, iid, rows, bound)[1]


def _lost(conn, iid, rows, bound=None):
    """`lost_hold` 의 몸 → (PC, 까닭), 없으면 ("", "")."""
    gone = None
    for i, s in enumerate(_bound(conn, iid) if bound is None else bound):
        r = _row_of(s, rows)
        pc = r.get("pc") if r is not None else s.get("pc")
        why = lost_why(pc) if pc else ""
        if why and r is None:
            gone = tracker.lease_handed_off(conn, iid, leases=_leases(iid)) if gone is None else gone
        if why and (r is not None or s["bg_id"] not in gone):
            return pc, why if i == 0 else f"옛 회차({s['bg_id']})의 PC {why}"
    return "", ""


def far_home(conn, iid, rows=None, bound=None):
    """이 이슈의 **가장 새** 묶인 세션이 있는 다른 PC, 이 PC 면 빈 글(이슈 #20676). 끝난 세션도 답한다: 그 세션의 워크트리와 하던 일이 그 PC 에
    있어, 여기서 새로 띄우면 같은 일이 두 곳에서 갈린다. 묶인 새 세대에게 인계로 넘긴 세대는 뺀다(뒤에 다시 살아나 붙을 수 있다). 새 세대가
    안 뜬 인계는 넘긴 것이 아니다. `rows` 는 이미 읽은 산 등록부 행이고 안 주면 다른 PC 가 나왔을 때만 이 PC 의 등록부를 읽는다. 다른 PC 가
    없으면 SQL 도 없이 빈 글이다. 못 읽으면 `RegistryError`.

    머지 수리 세션과 그 인계 세대(`tracker.repair_line`)는 앞 회차로 안 친다 — 수리는 브랜치가 있는 PC 에서 뜰 뿐 하던 일의 자리가 아니다.
    산 수리 세션은 `live_bound` 가 그대로 센다."""
    return _ran(conn, iid, rows, bound) or ""


def _ran(conn, iid, rows=None, bound=None):
    """`far_home` 의 몸 — 앞 회차가 없으면 None 이고, 빈 글은 관제소 PC 에서 돌았다는 뜻이다. 둘을 안 가르면 관제소 PC 에 워크트리가 있는 이슈가 다른 PC 로
    간다. 다른 PC 가 없으면 묻지 않고 빈 글이다."""
    if not _far_in(rows):
        return ""
    bound = _bound(conn, iid) if bound is None else bound
    repair = tracker.repair_line(conn, iid, bound, _leases(iid))
    bound = [s for s in bound if s["bg_id"] not in repair]
    if not bound:
        at = _went(conn, iid)
        return _far(at["moved_to"]) if at else None
    gone = tracker.lease_handed_off(conn, iid, to={s["bg_id"] for s in bound}, leases=_leases(iid))
    if (at := _went(conn, iid)) and at["moved_at"] > (bound[0].get("created") or ""):
        return _far(at["moved_to"])
    s = next((s for s in bound if s["bg_id"] not in gone), bound[0])
    try:
        pc = _far(s["pc"]) if s["pc"] else _record_pc(s.get("claude_sid") or "", s["bg_id"])
    except Exception as e:  # noqa: BLE001 — `home_pc` 와 같다
        raise RegistryError(f"세션이 어느 PC 의 것인지 못 읽었다 — {e}") from e
    if rows is None and not pc:
        return ""
    r = _row_of(s, _claude_rows() if rows is None else rows)
    return pc if r is None else r.get("pc", "")


def _went(conn, iid):
    """이 이슈의 회차 가운데 가장 나중에 옮긴 것의 행, 옮긴 적이 없으면 None. 새 회차가 뜨기 전에는 그 행만 작업 폴더가 어디 있는지 안다."""
    page = _page()
    got = [r for r in (tracker.sessions_for(conn, iid) if page is None else page.sessions.get(iid, ())) if r.get("moved_at")]
    return max(got, key=lambda r: r["moved_at"], default=None)


FAR_HEAD = "이 이슈의 마지막 세션이 "
LIVE_TAIL = " 에서 이어라"


def _live_why(live, bound=()):
    """산 세션이 있어 새로 안 띄우는 까닭. `live` 는 `live_bound` 의 값이고, 다른 PC 의 것이 있으면 어디서 이을지를 붙인다. `bound`(`_bound` 의 행)가 옮긴 회차라고
    말하는 산 세션은 사람이 다시 켠 것이라 끄라고 한다 — 켜 둔 동안 새 회차가 안 뜬다."""
    far = next((s["pc"] for s in live if s.get("pc") and away_why(s["pc"])), "")
    moved = {r["bg_id"] for r in bound if r.get("moved_at")}
    if back := [s for s in live if s["bg"] in moved]:
        return (f"이 이슈에 산 세션이 있다 — {describe(live)}. {', '.join(s['bg'] for s in back)} 은 이 이슈를 다른 PC 로 옮긴 뒤 다시 켠 세션이다. "
                f"{', '.join(dict.fromkeys(s.get('pc') or '관제소 PC' for s in back))} 에서 꺼라" + (f". 꺼질 때까지{WAIT_TAIL}" if far else ""))
    return f"이 이슈에 산 세션이 있다 — {describe(live)}" + (
        f". {far} 의 세션은 여기서 볼 수만 있다. 이어서 하려면 {far}{LIVE_TAIL}" if far else "")


def is_far_why(why):
    """다른 PC 때문인 까닭인가 — `_away`·`away_why`·`wait_why`·`repos.FarUnready` 의 글이다."""
    return bool(why) and (why.startswith(FAR_HEAD) or _CLOSED in why or why.endswith((LOST_TAIL, LIVE_TAIL, UNSURE_TAIL, WAIT_TAIL, UNLISTED_TAIL)))


def waits(why):
    """`is_far_why` 가운데 두고 기다리면 풀리는 까닭인가 — 저절로 하는 자리가 실패로 세지 않고 다음 차례를 기다린다. 거기서 끝난 세션(`FAR_HEAD`)과
    등록에서 지운 PC(`UNLISTED_TAIL`)는 기다려도 안 풀린다."""
    return is_far_why(why) and FAR_HEAD not in why and UNLISTED_TAIL not in why


def far_start_why(pc):
    """`far_home` 이 `pc` 인 이슈를 여기서 새로 띄우지 않는 까닭(사람에게 보일 글). 닿지 않는 PC 면 `lost_why` 의 글이다."""
    return lost_why(pc) or (f"{FAR_HEAD}{pc} 에 있어 여기서 새로 띄우지 않는다 — 이어서 하려면 {pc} 에서 그 세션을 잇고, "
                            "여기서 따로 하려면 새 이슈로 띄워라")


def _home_why(home, there):
    """마지막 세션이 `home` 에 있어 `there` 에서 새로 띄우지 않는 까닭 — 빈 글은 관제소 PC 다."""
    return far_start_why(home) if home else f"{FAR_HEAD}관제소 PC 에 있어 {there} 에서 새로 띄우지 않는다"


SETTLE_NS = 100_000_000       # 수정 시각이 이만큼 지나기 전에 읽은 등록부 파일은 기억하지 않는다
_FILES = {}                   # 등록부 파일 → ((수정 시각, 크기, inode), `_read_row` 의 답)
_now_ns = time.time_ns


def _file_row(path):
    """등록부 파일 하나의 `_read_row`. 지문이 그대로면 다시 풀지 않는다(이슈 #20676). 받은 쪽은 고치지 않는다.

    `busy` 와 `idle` 은 길이가 같아 크기로는 안 갈리고, 파일 시스템의 시각은 몇 ms 눈금이다. 갓 쓴 파일을 기억하면 같은 눈금에 다시 쓴 것을
    영영 못 본다."""
    now = _now_ns()
    try:
        st = os.stat(path)
        mark = (st.st_mtime_ns, st.st_size, st.st_ino)
        hit = _FILES.get(path)
        if hit and hit[0] == mark:
            return hit[1]
        with open(path, encoding="utf-8") as f:
            r = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(r, dict):
        return None
    got = _read_row(r)
    if now - st.st_mtime_ns > SETTLE_NS:
        if len(_FILES) >= 1024:             # 꺼진 세션의 파일이 쌓인다
            _FILES.clear()
        _FILES[path] = (mark, got)
    return got


def _read_row(r):
    """등록부 파일의 사전 → `(procStart, registry_rows 의 행)`. `pid` 가 없으면 0 이고 `proc_start` 는 아직 빈 글이다."""
    at = {}
    for k in ("pid", "statusUpdatedAt", "startedAt"):
        try:
            at[k] = int(r.get(k) or 0)
        except (TypeError, ValueError):
            at[k] = 0
    sid = str(r.get("sessionId") or "")
    return str(r.get("procStart") or ""), {
        "sid": sid, "bg": str(r.get("jobId") or sid[:8]), "pid": at["pid"], "proc_start": "",
        "status": str(r.get("status") or ""), "status_at": at["statusUpdatedAt"], "started_at": at["startedAt"],
        "waiting_for": str(r.get("waitingFor") or ""),
        "sock": str(r.get("messagingSocketPath") or ""), "cwd": str(r.get("cwd") or ""),
        "kind": str(r.get("kind") or ""), "spare": r.get("spare") is True, "name": str(r.get("name") or "")}


def _claude_rows(read_start=None, broken=None):
    """`registry_rows` 의 Claude 몫 — Claude Code 등록부 폴더만 읽는다(이슈 #20632). 프로세스 시작 시각은 늘 다시 읽는다."""
    d = root()
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".json"))
    except FileNotFoundError:
        # 폴더가 없으면 산 세션이 없는 것이다 — Claude Code 가 세션을 한 번도 안 띄운 새 자리다(이슈 #20089).
        # 있는데 못 읽는 것(권한·폴더 아님)은 「없다」가 아니라 「모른다」라 아래처럼 거절한다.
        # 이 갈래는 열린 쪽으로 진다 — Claude Code 가 등록부 자리(`root()`)를 옮기면 「산 세션은 하나」 가드가 소리 없이
        # 풀린다. ~/.claude/sessions 가 아직 없는 새 설치에서 발사가 막히지 않는 쪽을 고른 값이라 받아들인다.
        return []
    except OSError as e:
        raise RegistryError(f"{d}: {e.strerror or e}") from e
    out = []
    for n in names:
        got = _file_row(f"{d}/{n}")
        if got is None:
            if broken is not None:
                broken.append(n)
            continue
        start = _started(got, read_start)
        if start is not None:
            out.append({**got[1], "proc_start": start})
    return out


def _started(got, read_start=None):
    """등록부 파일의 값(`_file_row`)이 산 프로세스의 것이면 그 시작 시각, 아니면 None."""
    want, row = got
    if row["pid"] <= 0:
        return None
    start = (read_start or proc_start)(row["pid"])
    return None if start is None or start and want and start != want else start


HERE_S = 0.5            # 등록부의 번호 찾아보기를 기억하는 초 — 파일이 생기거나 없어지면 그 전에 다시 짓는다
_HERE = (None, 0.0, {})  # ((폴더, 수정 시각), 지은 때, {세션 번호나 bg: [파일]})


def alive_here(sid="", bg=""):
    """그 세션이 이 PC 의 등록부에 살아 있나 — 거울에서 그 세션의 것을 찾은 자리가 쓰기 앞에서 묻는다(이슈 #20676). 다른 PC 가 같은 번호를 올려도
    여기서 도는 세션의 기록과 작은 파일은 이 PC 의 것이다. 등록부를 못 읽으면 거짓이다."""
    global _HERE
    d, now = root(), time.monotonic()
    try:
        mark = (d, os.stat(d).st_mtime_ns)
        at, built, files = _HERE
        if at != mark or now - built >= HERE_S:
            files = {}
            for p in (f"{d}/{n}" for n in os.listdir(d) if n.endswith(".json")):
                got = _file_row(p)
                for k in {got[1]["sid"], got[1]["bg"]} - {""} if got else ():
                    files.setdefault(k, []).append(p)
            _HERE = (mark, now, files)
    except OSError:
        return False
    return any((got := _file_row(p)) is not None and _started(got) is not None for p in files.get(sid or bg, ()))


def in_terminal(row):
    """등록부 행이 사람 터미널에 켜져 있는 세션인가(이슈 #20544) — 관제소는 이런 세션을 스스로 끄지 않는다. 사람이 그 앞에
    앉아 있을 수 있다. 사람이 화면에서 확인하고 끄는 길은 `termend` 하나다(이슈 #20729)."""
    return bool(row) and row.get("kind") == "interactive"


def terminal_bg(bg, registry=None):
    """bg id 가 가리키는 세션이 지금 사람 터미널에 켜져 있나. 관제소가 이어 띄웠던 세션도 사람이 터미널에서 다시 열면 그렇다 — 누가 처음
    띄웠는지로는 못 가른다. 등록부를 못 읽으면 `RegistryError` 가 오른다."""
    return any(in_terminal(r) and bg in (r["bg"], r["sid"][:8]) for r in (registry or registry_rows)())


def _bound(conn, iid):
    """이슈에 묶인 세션 행 — bg 마다 최신 하나. commit 묶음은 뺀다(커밋 메시지로 우연히 붙음). 모두 끝난 것을 보고 뺀 PC 에서 돈 것도 뺀다: 다음 회차는
    그 PC 를 안 기다리고 새로 고른다(`tracker.pcs_left`). 다른 PC 로 옮긴 회차(`moved_at`)도 뺀다. 그 뒤에 다시 살아난 것은 안 뺀다(`_back`) — 격리가 아직 멈추는
    중인 것(`_held_one`)은 살아난 것이 아니다."""
    seen, out, page = set(), [], _page()
    for r in tracker.sessions_for(conn, iid) if page is None else page.sessions.get(iid, ()):
        bg = r.get("bg_id") or ""
        if not bg or r.get("origin") not in BOUND_ORIGINS or bg in seen:
            continue
        seen.add(bg)
        out.append(r)
    if any(r.get("pc") or r.get("moved_at") for r in out):
        if page is None or page.left is None:
            left = tracker.pcs_left(conn)
            if page is not None:
                page.left = left
        else:
            left = page.left
        out = [r for r in out if not (r.get("moved_at") and _held_one(r)) and (
            not (r.get("moved_at") or r.get("pc") and (r.get("created") or "") < left.get(r["pc"], "")) or _back(r))]
    return out


def _held_one(s):
    return bool(quarantine.still([{"sid": s.get("claude_sid"), "bg": s["bg_id"]}], [x for x in _held_back(s["pc"]) if x["bg"] or x["sid"]])) if s.get("pc") else False


def _back(s):
    """뺀 PC 에서 돌던 세션 `s` 가 산 목록에 있나 — 같은 PC 를 다시 더한 뒤 이어 띄웠다. 끊긴 PC 의 마지막 목록에 있어도, 거울을 못 읽어도 참이다."""
    bg, sid, page = s["bg_id"], s.get("claude_sid") or "", _page()
    if alive_here(sid, bg):
        return True
    got = None if page is None else page.shown
    if got is None:
        try:
            got = {x for pc in mirror.pcs() if pc != mirror.LOOP for r in mirror.live(pc).rows or () for x in (r.get("bg") or (r.get("sid") or "")[:8], r.get("sid"))}
        except mirror.Unreadable:
            return True
        if page is not None:
            page.shown = got
    return bg in got or bool(sid) and sid in got


def live_bound(conn, iid, rows, bound=None):
    """묶인 세션 가운데 레지스트리에 산 것 — [{bg, sid, status, busy, cwd, sock, kind}]. 대화형 세션도 센다. 다른 PC 의 세션에만
    `pc`·`lost` 가 더 있고 그 `sock` 은 `<PC>!<그 PC 의 자리>` 다(`peersock.far` — 글은 그 PC 에 시켜 넣는다).
    쉬는 중은 status 가 `idle` 일 때뿐이다 — 다른 값이면 일하는 중으로 친다(spec 9.1).
    `cwd` 는 세션이 도는 폴더, `sock` 은 세션 수신 소켓이다 — `rows` 에 없으면(`sessionlist.live_rows`) 빈 글이다. `bound` 는 이미 읽은
    `_bound` 의 값이다."""
    out = []
    for s in _bound(conn, iid) if bound is None else bound:
        bg, sid = s["bg_id"], s.get("claude_sid") or ""
        r = _row_of(s, rows)
        if r is not None:
            out.append({"bg": bg, "sid": r["sid"] or sid, "status": r["status"],
                        "busy": r["status"] != "idle", "cwd": r.get("cwd") or "", "sock": r.get("sock") or "",
                        "kind": r.get("kind") or "", **({"pc": r["pc"], "lost": r["lost"]} if r.get("pc") else {})})
    return out


def describe(live):
    return ", ".join(f'{s["bg"]}({"일하는 중" if s["busy"] else "쉬는 중"}{", " + s["pc"] if s.get("pc") else ""})' for s in live)


def _broken_driver_hold(conn, iid, skip):
    """켰는데 못 실은 구동기의 API 회차가 걸린 이슈면 거절 사유, 아니면 빈 글(이슈 #20632). 그 구동기의 산 세션은 `registry_rows`
    에 안 실려 「없다」로 읽힌다(던지면 Claude 발사와 끄기까지 막힌다). DB 에는 세션이 끝났다는 표시가 없어 인계로 넘긴 옛 세대만
    뺀다. 플러그인을 빼거나 끈 관제소는 실패 기록이 없어 막지 않는다."""
    held = [s["bg_id"] for s in _bound(conn, iid) if s.get("driver") == driver.API and s["bg_id"] not in skip]
    held = [bg for bg in held if bg not in tracker.lease_handed_off(conn, iid)] if held else []
    return _broken_why(f"이 이슈의 세션({', '.join(held)})이") if held else ""


def _broken_why(what):
    """켠 API 구동기를 못 실었으면 `what` 이 살았는지 모른다는 사유, 아니면 빈 글. 실렸거나 실패 기록이 없으면(플러그인을 빼거나
    끈 관제소) 빈 글이다."""
    try:
        if driver.API in driver.loaded():
            return ""
    except driver.DriverError as e:
        return str(e)
    import plugin_registry
    why = plugin_registry.driver_failures()
    return f"구동기 「{driver.LABELS[driver.API]}」 가 실리지 못해 {what} 살았는지 모른다 — {why}" if why else ""


def api_sessions_unseen():
    """켠 API 구동기를 못 실었고 원장에 API 발사가 있으면 참 — 그 세션의 흔적을 「끝났다」로 지우지 않는다. 원장을 못 읽어도 참이다."""
    if not _broken_why("API 세션이"):
        return False
    try:
        conn = tracker.connect()
        try:
            return tracker.has_driver_launch(conn, driver.API)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return True


def _unseen_why(conn, bg):
    """등록부에 없는 `bg` 를 「끝났다」로 읽으면 안 되는 사유 — 그 세션의 PC 가 닿지 않거나, 발사 원장의 구동기가 API 인데 그 구동기를
    못 실었을 때만이다."""
    try:
        why = lost_why(tracker.pc_of_session(conn, bg=bg)) if has_far() else ""
    except RegistryError as e:
        why = str(e)
    if why:
        return why
    if tracker.driver_of_bg(conn, bg) != driver.API:
        return ""
    return _broken_why(f"세션 {bg} 이")


def _stop_unseen_why(bg):
    """`stop_confirm` 의 `_unseen_why` — 쥔 DB 접속이 없어 여기서 연다. 원장을 못 읽으면 「API 가 아니다」로 접지 않는다."""
    try:
        why = lost_why(home_pc(bg=bg))
    except RegistryError as e:
        why = str(e)
    if why:
        return why
    try:
        conn = tracker.connect()
        try:
            if tracker.driver_of_bg(conn, bg) != driver.API:
                return ""       # Claude 세션은 플러그인 상태를 안 본다
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        pass
    return _broken_why(f"세션 {bg} 이")


def check_start(conn, iid, caller="", *, wake=False, registry=None, now=None, stop=None, alert=None, relay_ok=False,
                there="", pick=None, over=()):
    """이 이슈에 세션을 시작하거나 깨워도 되나 — Verdict.

    caller 는 시작·깨우기의 당사자(이어 깨울 세션, 인계를 부른 세션)의 bg id 다 — 자기는
    세지 않는다. `wake` 는 이미 있는 세션을 이어 깨우는 호출이면 True 다(이어 깨우기 입구).
    발사와 인계 입구(handoff-relay·합격선 안 이어가기·조정자 세대 교체)는 기본값을 쓴다.

    열린 인계 잠금이 있는 동안(spec 9.3)에는 `wake` 이고 caller 가 새 세대(`new_bg`)일 때만
    통과하고, 그때만 아직 살아 있는 옛 세대를 세지 않는다(정지 확인은 잠금 정리 몫). 나머지는
    모두 「인계 중」 거절이다 — 새 세대가 다음 인계를 시작하는 호출(`wake=False`)도 옛 세대가
    멎기 전에는 거절이고, 새 세대 id 가 빈 잠금은 아무도 통과시키지 않는다. 잠금이 없으면
    `wake` 는 판정에 영향이 없다.

    판정에 앞서 그 이슈의 열린 잠금을 먼저 정리한다(`resolve_leases`, spec 9.3) — 옛 세대가
    이미 사라졌으면 잠금이 닫혀 통과한다(새 세대가 120초가 지나도 없으면 잠금만 닫히고, 살아 있는
    옛 세대는 산 세션으로 남아 거절 사유가 된다). 관제소가 띄운 옛 세대면 잠금이 120초 넘게 묵었을 때
    정지가, 그 정지를 보낸 지 60초가 지나도 안 멎었으면 알림이, 관제소 밖 옛 세대면 180초가
    지났을 때 알림만 이 호출에서 나갈 수 있다. `now`·`stop`·`alert` 는 그
    정리에 그대로 넘어가는 인자다. 레지스트리 조회(`registry`)는 호출 때 풀어서
    (`registry or registry_rows`) 테스트의 monkeypatch 가 따라온다.

    묶인 세션의 PC 가 닿지 않으면 거절한다(`lost_hold`, 이슈 #20676) — 그 이슈만이고 다른 이슈는 지나간다. 부른 세션 자신도 뺀 적 없이
    본다: 닿지 않는 PC 의 세션은 이어 깨울 수도 없다.

    가장 새 묶인 세션이 새 세션이 뜰 PC(`there`, 빈 글이면 이 PC)가 아닌 데 있으면 끝났어도 거절한다(`far_home`, 이슈 #20676). 있는 세션을
    깨우는 `wake=True` 는 새로 띄우는 것이 아니라 안 본다 — 다른 PC 의 세션을 깨우는 것은 `dispatch` 의 처리기가 막는다. `there=None` 은
    `dispatch.launch_place` 가 고를 자리에서 띄운다는 뜻이고(`run_claude` 에 그 PC 를 주는 쪽만 쓴다), `pick` 은 사람이 고른 PC 다. 그때는 그 PC 가
    닿는지만 본다. 앞의 띄우기가 됐는지 모르면 어느 PC 든 거절한다(`_sent`). 가장 새 세션의 PC 가 닿지 않고 등록에도 없으면 사람이 누른 것
    (`tracker.pressed`)만 지나간다.

    넘기는 중 표식(`tracker.relay_active`, 이슈 #20300 새 세션으로 넘어가기)이 서 있으면 잠금 판정 앞에서
    `RELAY_MARK_WHY` 로 거절한다 — 끄고 띄우는 사이의 틈에 다른 입구(자동 발사·깨우기·조수 시작)가 세션을 띄우지 않게.
    넘기는 일 자신만 `relay_ok=True` 로 지나간다. 300초 넘게 안 바뀐 표식은 낡은 것이라 막지 않는다.

    `over` 는 부른 쪽이 방금 정지를 확인한 세션이다(`_away`). 산 세션인지는 그대로 본다."""
    registry = registry or registry_rows
    resolve_leases(conn, iid=iid, registry=registry, stop=stop, alert=alert, now=now)
    try:
        rows = registry()
    except RegistryError as e:
        return Verdict(False, f"세션 레지스트리를 못 읽었다 — {e}", error=str(e))
    if not relay_ok and tracker.relay_active(conn, iid):
        return Verdict(False, RELAY_MARK_WHY)
    leases = tracker.leases_open(conn, iid)
    lease = leases[-1] if leases else None
    if lease and not (wake and caller and caller == lease["new_bg"]):
        new = lease["new_bg"]
        only = f"새 세대 {new} 를 깨우는 것 말고는 거절한다" if new else "새 세대가 기록되지 않아 모두 거절한다"
        unseen = _unseen_why(conn, lease["old_bg"]) or _unseen_why(conn, new)       # 깨진 구동기 때문에 안 풀리는 잠금
        return Verdict(False, f'인계 중(옛 세대 {lease["old_bg"]} 정지 확인 전) — {only}' + (f". {unseen}" if unseen else ""),
                       lease=lease)
    if wake and caller and _far_or_unknown(rows) and any(r["bg_id"] == caller and r.get("moved_at") for r in tracker.sessions_for(conn, iid)):
        return Verdict(False, MOVED_WHY, lease=lease)
    bound = _bound(conn, iid)
    skip = {caller} | ({lease["old_bg"]} if lease else set())
    away = _away(conn, iid, rows, there, bound=bound, skip=skip, wake=wake, pick=pick, over=over)
    if away.kind == "lost":     # 산 세션 목록보다 먼저 — 멈추고 띄우는 길(`clear_for_launch`)이 모르는 세션에 정지를 보내지 않게
        return Verdict(False, away.why, lease=lease)
    live = tuple(s for s in live_bound(conn, iid, rows, bound if away.left is None else away.left) if s["bg"] not in skip)
    if live:
        return Verdict(False, _live_why(live, bound), live=live, lease=lease)
    if away.why:
        return Verdict(False, away.why, lease=lease, error=away.why if away.kind == "error" else "")
    why = _broken_driver_hold(conn, iid, skip)
    if why:
        return Verdict(False, why, lease=lease)
    return Verdict(True, lease=lease)


def stop_confirm(bg, *, stop=None, registry=None, wait_s=None, sleep=None, clock=None):
    """`claude stop` 을 보내고 레지스트리에서 그 세션이 사라질 때까지 기다린다 — (멈췄나, 사유).

    `claude stop` 은 없는 id 에도 rc 0 이라(claude_run.stopped_ok) 출력과 레지스트리로
    판정한다. 이미 사라졌으면 출력과 무관하게 멈춘 것이다. 출력이 정지를 말하지 않는데
    살아 있으면 기다리지 않고 실패다. 레지스트리에서는 **bg id 로만** 그 세션을 찾는다 —
    산 세션 판정(`check_start`)은 sessionId 로도 이어서, 둘이 어긋난 세션은 여기서
    「사라졌다」여도 살아 있을 수 있다. 정지 뒤 발사하는 호출자는 `check_start` 를 다시
    불러야 한다(`clear_for_launch` 가 그렇게 한다).

    `wait_s`·`sleep`·`clock` 은 `None` 으로 받아 부를 때 `STOP_WAIT_S`·`time.sleep`·
    `time.monotonic` 으로 푼다 — 함수 기본 인자로 얼리면 테스트의 monkeypatch 가 안 따라와
    실제로 15초를 잔다."""
    stop = stop or dispatch.stop_session
    registry = registry or registry_rows
    wait_s = STOP_WAIT_S if wait_s is None else wait_s
    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    try:
        said_ok, out = stop(bg)
    except Exception as e:  # noqa: BLE001 — ssh 시간 초과도 '못 멈췄다'로 접는다
        said_ok, out = False, str(e) or e.__class__.__name__
    deadline = clock() + wait_s
    while True:
        try:
            alive = any(r["bg"] == bg for r in registry())
        except RegistryError as e:
            return False, f"정지 확인 중 레지스트리를 못 읽었다 — {e}"
        if not alive:
            why = _stop_unseen_why(bg)         # 못 실은 구동기의 세션은 살아 있어도 등록부에 없다
            return (False, f"정지를 확인하지 못했다 — {why}") if why else (True, "정지 확인")
        if not said_ok:
            return False, f"claude stop 이 멈췄다고 하지 않았다 — {(out or '')[:120]}"
        if clock() >= deadline:
            return False, f"{wait_s}초 안에 프로세스가 안 사라졌다"
        sleep(0.5)


def open_lease(conn, iid, kind, old_bg, new_bg):
    """인계 잠금을 남긴다 — 새 세대 발사에 성공한 뒤에만 부른다(spec 9.3)."""
    lid = tracker.lease_add(conn, iid, kind, old_bg, new_bg)
    tracker.add_log(conn, iid, f"[인계 잠금] {kind} — {old_bg or '?'} → {new_bg} "
                               "(옛 세대 정지 확인 전까지 다른 시작·깨움 거절)")
    return lid


def _age_s(since, now):
    t0 = _dt.datetime.fromisoformat(since[:19])
    t1 = _dt.datetime.fromisoformat((now or tracker._now())[:19])
    return (t1 - t0).total_seconds()


def _alert_lease(lease, why):
    notify.emit("launch_blocked", f"⛔ 인계 잠금이 안 풀린다: #{lease['issue_id']}",
                body=why, url=f"{OPS_SVC_BASE}/issues/{lease['issue_id']}", prio=4,
                issue_id=lease["issue_id"], tags=["no_entry"],
                # 종류 기본은 기록이라 이상 갈래로 올린다 — 이슈 알림이라 손질이 `#N <이슈 제목>` 을 짓는다(이슈 #20415 판 3)
                lane="alert", about="", gist="인계 잠금이 안 풀린다 — 새 세션이 못 뜬다")


def alert_relay_refused(iid, caller, why):
    """인계 허가를 거절했다고 사람에게 한 번 알린다(이슈 #1384) — 알렸나. 거절당한 세션은 턴을 끝내고 사람을
    기다리므로(재시도가 없다) 알리지 않으면 막은 세션이 사라진 뒤에도 그 이슈가 멎어 있다. 같은 이슈 알림이
    몰리면 `notify` 의 몰림·간격 규칙이 접는다."""
    try:
        return bool(notify.emit(
            "launch_blocked", f"⛔ 인계가 거부됐다: #{iid}",
            body=(f"{caller} 의 handoff-relay 를 거절했다 — {why}. 그 세션은 턴을 끝내고 기다린다"
                  "(막은 세션을 정리한 뒤 그 세션에 다시 하라고 말하라)"),
            url=f"{OPS_SVC_BASE}/issues/{iid}", prio=4, issue_id=iid, tags=["no_entry"],
            lane="alert", about="", gist="인계 요청을 거절했다 — 막은 세션을 정리해야 한다"))
    except Exception:  # noqa: BLE001 — 알림 실패가 거절 답을 죽이면 안 된다
        return False


def _alert_once(conn, L, alert, now, why):
    """잠금 L 의 옛 세대에 사람 알림을 한 번만 보낸다 — 그 옛 세대의 열린 잠금 전부에 표를 찍고, 처음
    찍었으면 보내고 True(`tracker.lease_mark_old`)."""
    if not tracker.lease_mark_old(conn, L["old_bg"], "alerted_at", at=now):
        return False
    try:
        alert(L, why)
    except Exception:  # noqa: BLE001 — 알림 실패가 정리를 죽이면 안 된다
        pass
    return True


def resolve_leases(conn, *, iid=None, registry=None, stop=None, alert=None, now=None):
    """열린 잠금을 정리한다 — 한 일(사람용 줄) 목록. 레지스트리를 못 읽으면 아무것도 안 한다.

    옛 세대가 사라졌으면 닫는다. 잠금이 LEASE_STOP_S 를 넘었는데 새 세대(`new_bg`)가 레지스트리에
    없으면(기동 중 죽음) 옛 세대를 끄지도 알리지도 않고 잠금만 닫는다 — 끄면 그 이슈에 아무도 없다
    (handoff-relay 의 STOP-SKIPPED 와 같은 판단). 그 전에는 새 세대가 아직 뜨는 중일 수 있어 둔다.
    새 세대가 살아 있으면 옛 세대를 누가 띄웠는지(`tracker.owned_bg_ids`)로 갈린다.

    - 관제소가 띄운 옛 세대: LEASE_STOP_S 가 지나도 살아 있으면 `claude stop` 을 한 번 보낸다 —
      먹었는지는 다음 정리가 레지스트리로 본다. **정지를 보낸 라운드에는 알리지 않는다.** 정지를
      보낸 지 LEASE_ALERT_S − LEASE_STOP_S 초가 지나도 살아 있을 때 사람에게 한 번 알리고 잠금은
      둔다(5분 점검이 부르면 첫 정리가 흔히 180초를 넘는데, 그때 정지와 알림을 한꺼번에 내면 방금
      정지한 세션을 두고 사람을 부르게 된다).
    - 관제소 밖 옛 세대(사람 터미널 — `bin/issue-followup` 은 대화형 세션 id 를 caller 로 보낸다):
      정지를 보내지 않는다(spec 9.2). 잠금 시작 LEASE_ALERT_S 가 지나도 살아 있으면 사람에게 한 번
      알린다 — `stop_sent_at` 은 비운 채 `alerted_at` 만 찍고 잠금은 둔다.

    정지를 이미 보낸 잠금은 소유와 무관하게 첫 갈래의 알림 규칙을 따른다. 표는 나이를 재는 것과
    같은 `now` 로 찍는다. 부르는 곳: 핵심 tick(`tick.py`) 5분 점검, `check_start`.

    정지와 알림은 잠금이 아니라 **옛 세대마다 한 번**이다 — 조정자 세대 교체는 열린 조정 이슈마다 잠금을
    남겨 옛 세대 하나가 잠금을 여럿 쥔다(spec 9.4). 처음 보내는 잠금이 그 옛 세대의 열린 잠금 전부에 표를
    함께 찍으므로(`tracker.lease_mark_old`) 같은 회차의 나머지 잠금도, 이 이슈만 정리한 `check_start` 뒤의
    5분 점검도 같은 옛 세대에 다시 보내지 않는다. 닫기는 잠금마다 따로다.

    다른 PC 의 옛 세대(이슈 #20676)는 일을 시킬 수 있으면(`away_why`) 이 PC 의 것과 같고, 없으면 관제소 밖 옛 세대처럼 180초에 한 번 알린다. 옛 세대나
    새 세대의 PC 가 닿지 않으면 도는지 모르니 잠금을 그대로 둔다. 새 세대가 비어 있고(허가만 받았다) 이 PC 에 못 보낸 그 옛 세대의 이어달리기
    기록(`relaylate`)이 남아 있어도 둔다. 기록 폴더를 못 읽으면 있는지 모르니 두되, 잠금이 기록의 수명(`relaylate.KEEP_SEC`, 사흘)을 넘으면 더 안 기다린다."""
    leases = tracker.leases_open(conn, iid)
    if not leases:
        return []
    registry = registry or registry_rows
    try:
        rows = registry()
    except RegistryError as e:
        return [f"잠금 정리 못 함 — 레지스트리: {e}"]
    alive = {r["bg"] for r in rows}
    away = {r["bg"]: r["pc"] for r in rows if r.get("pc") and away_why(r["pc"])}
    lost = {r["bg"] for r in rows if r.get("lost")}
    stop = stop or dispatch.stop_session
    alert = alert or _alert_lease
    owned = tracker.owned_bg_ids(conn)
    done = []
    for L in leases:
        old, new = L["old_bg"], L["new_bg"]
        unread = ""
        if not new:
            kept = relaylate.waiting(old)
            if kept:            # 이 PC 의 새 세대가 떴는데 기록만 못 왔다 — 보내고 나서 정리한다
                relaylate.kick()
                continue
            if kept is None:
                if _age_s(L["started"], now) < relaylate.KEEP_SEC:
                    continue
                unread = " — 못 보낸 이어달리기 기록 폴더를 사흘째 못 읽어 더 안 기다린다"
        if old not in alive:
            if _unseen_why(conn, old):      # 못 실은 구동기의 세션 — 끝났는지 모르니 잠금을 둔다
                continue
            # 동시에 닫은 쪽이 있으면 건너뛴다
            if tracker.lease_mark(conn, L["id"], "closed_at", at=now):
                tracker.add_log(conn, L["issue_id"],
                                f"[인계 잠금] 닫음 — 옛 세대 {old or '?'} 정지 확인{unread}")
                done.append(f"#{L['issue_id']} 잠금 닫음")
            continue
        if old in lost or new in lost:
            continue
        age = _age_s(L["started"], now)
        if age >= LEASE_STOP_S and new not in alive:
            if _unseen_why(conn, new):      # 새 세대가 살았는지 모른다 — 잠금을 두고 옛 세대도 안 끈다
                continue
            if tracker.lease_mark(conn, L["id"], "closed_at", at=now):
                tracker.add_log(conn, L["issue_id"],
                                f"[인계 잠금] 새 세대가 {'살아 있지' if new else '기록되지'} 않아 잠금을 닫는다 — 옛 세대는 그대로"
                                f"({old} → {new or '?'}){unread}")
                done.append(f"#{L['issue_id']} 잠금 닫음(새 세대 없음)")
            continue
        sent = L["stop_sent_at"]    # 이 라운드가 읽은 값 — 이 라운드에 보내는 정지는 안 보인다
        if sent:
            waited = _age_s(sent, now)
            why = (f"옛 세대 {old} 이 정지를 보낸 지 {int(waited)}초가 지나도 안 멈췄다 — "
                   "잠금을 두었다(그 세션을 손으로 정지하라)")
            if waited >= LEASE_ALERT_S - LEASE_STOP_S and _alert_once(conn, L, alert, now, why):
                done.append(f"#{L['issue_id']} 사람에게 알림")
        elif old not in owned or old in away:
            what = f"{away[old]} 에서 도는" if old in away else "관제소가 띄운"
            tail = "세션이라" if old in away else "세션이 아니라"
            why = (f"옛 세대 {old} 이 인계 시작 {int(age)}초가 지나도 살아 있다 — {what} "
                   f"{tail} 정지를 보내지 않았다. 잠금을 두었다(그 세션을 손으로 정지하라)")
            if age >= LEASE_ALERT_S and _alert_once(conn, L, alert, now, why):
                done.append(f"#{L['issue_id']} 사람에게 알림")
        elif age >= LEASE_STOP_S and tracker.lease_mark_old(conn, old, "stop_sent_at", at=now):
            try:
                stop(old)
            except Exception:  # noqa: BLE001 — 결과는 다음 정리가 레지스트리로 본다
                pass
            done.append(f"#{L['issue_id']} 옛 세대 {old} 정지 보냄")
    return done


def in_the_way(live, owned, gone=None):
    """산 세션 `live`(`live_bound`)가 자동 발사를 막나 — 모두 쉬는 관제소 세션(`owned`, `tracker.owned_bg_ids`)이면 멈추고 띄우므로
    막지 않는다. `gone` 을 주면(인계) 넘겨준 옛 세대이기도 해야 한다. 닿지 않는 PC 의 세션은 멈출 수 없어 늘 막는다."""
    return any(s["busy"] or s.get("pc") and away_why(s["pc"]) or s["bg"] not in owned or (gone is not None and s["bg"] not in gone) for s in live)


def clear_for_launch(conn, iid, caller="", *, owned=None, registry=None, stop=None, now=None,
                     wait_s=None, sleep=None, clock=None, budget_s=None, there="", pick=None, here=False):
    """자동 발사 앞 가드 — (통과?, 사유). spec 9.2 자동 발사 줄.

    `caller` 가 빈 진짜 자동 발사는 산 세션이 모두 **쉬는 관제소 세션**(`tracker.owned_bg_ids`)이면
    하나씩 정지를 확인하고 통과한다 — 결정을 물은 세션은 턴만 끝내고 15~60분 살아 있어서
    (spec 5절), 정지 없이는 결정 재개가 늘 막힌다. 일하는 세션·사람이 띄운 세션·인계 잠금·조회
    실패는 거절이다. `wait_s`·`sleep`·`clock` 은 `stop_confirm` 으로 그대로 넘어간다.

    `caller` 가 있으면(인계 — handoff-relay 허가·합격선 안 이어가기) 인계 셋은 호출자 자신만 살아 있을
    때 허용하므로(spec 9.3, 9.2 표 relay 줄) 호출자 말고 산 세션이 있으면 거절이고, 잠금 중이면 「인계
    중」이다. 예외는 하나다(이슈 #1384): 산 세션이 모두 쉬는 관제소 세션이면서 **이 이슈의 닫힌 인계
    잠금이 넘겨준 옛 세대**(`tracker.lease_handed_off`)면 정지를 확인하고 통과한다 — 인계로 일을 넘겨준
    세대가 이어 깨우기로 되살아나 쉬고 있으면, 정지 없이는 그 뒤 인계가 사람이 올 때까지 막힌다. 일하는
    세션·사람이 띄운 세션·넘겨준 적 없는 세션이 하나라도 있으면 아무도 정지하지 않고 거절이다.

    `budget_s` 는 정지 전체(보내기와 기다리기)에 쓸 시간 상한이다 — 남은 시간만큼만 기다리고, 바닥나면 남은
    세션에 정지를 보내지 않고 거절한다. 시간 제한이 있는 호출자(handoff-relay 허가)가 준다.

    `there` 는 새 세션이 뜰 PC 다(`check_start`). 부른 세션의 PC 에서 새 세대를 띄우는 handoff-relay 허가만 준다.

    `here` 는 앞 회차가 어느 PC 에서 돌았든 관제소 PC 에서 띄우는 것이다(머지 수리 — 고칠 브랜치가 여기 있다, 이슈 #20676). 다른 PC 의 회차는
    끝난 것이 확실해야 한다: 닿지 않아 모르거나 떴는지 모르면 거절이고, 거기 산 세션은 쉬고 있어도 끄지 않고 거절이다.

    정지를 다 확인한 뒤 같은 인자로 `check_start` 를 다시 불러, 아직 산 세션이 있으면 그
    사유로 거절한다. `stop_confirm` 은 bg id 로만 사라졌는지 보는데 산 세션 판정은
    sessionId 로도 잇는다(spec 9.1) — DB 의 bg id 와 레지스트리 jobId 가 어긋난 세션은
    정지 확인이 통과해도 살아 있다. 가드는 닫히는 쪽으로 틀려야 한다."""
    pick = dispatch.CONSOLE_PC if here else pick

    def verdict(over=()):
        return check_start(conn, iid, caller, registry=registry, stop=stop, now=now, there=there, pick=pick, over=over)

    v = verdict()
    if v.ok:
        return True, ""
    if v.error or not v.live:
        return False, v.reason
    owned = tracker.owned_bg_ids(conn) if owned is None else owned
    gone = tracker.lease_handed_off(conn, iid) if caller else None
    if in_the_way(v.live, owned, gone) or here and any(s.get("pc") for s in v.live):
        return False, v.reason
    try:
        away = start_elsewhere(conn, iid, (registry or registry_rows)(), there, skip={caller}, pick=pick)[1]
    except RegistryError as e:
        return False, f"세션 레지스트리를 못 읽었다 — {e}"
    if away:                    # 끄고 나서 아래의 `verdict` 가 거절하면 세션만 잃는다(이슈 #20676)
        return False, away
    clock = clock or time.monotonic
    t0 = clock()
    for s in v.live:
        w = wait_s
        if budget_s is not None:
            left = budget_s - (clock() - t0)
            if left <= 0:
                return False, f"{budget_s}초 안에 정지를 다 확인하지 못했다 — {s['bg']} 는 정지를 보내지 않았다"
            w = min(STOP_WAIT_S if wait_s is None else wait_s, left)
        ok, why = stop_confirm(s["bg"], stop=stop, registry=registry,
                               wait_s=w, sleep=sleep, clock=clock)
        if not ok:
            return False, f"쉬는 세션 {s['bg']} 을 멈추지 못했다 — {why}"
    after = verdict({s["bg"] for s in v.live})
    if not after.ok:
        return False, after.reason
    names = ", ".join(s["bg"] for s in v.live)
    tracker.add_log(conn, iid, f"[정지 후 인계] 인계로 넘겨준 옛 세대 {names} 가 다시 쉬고 있어 정지 확인"
                               f" — {caller} 의 인계를 잇는다" if caller else
                    f"[정지 후 발사] 쉬는 관제소 세션 {names} 정지 확인")
    return True, "stopped"


def _far_or_unknown(rows):
    try:
        return _far_in(rows)
    except RegistryError:
        return True


def check_wake(conn, bg, *, resume, skip=()):
    """세션 대화·/code 가 세션 bg 에 글을 넣거나(resume=False) 이어 깨우기(resume=True)
    전에 — '' 이면 통과, 아니면 거절 사유(spec 9.2 이어 깨우기 줄).

    그 세션이 묶인 열린 이슈마다 본다. 깨울 때만 `check_start(caller=bg, wake=True)` 를 탄다 —
    글 넣기는 새 세션을 만들지 않으므로 이 층에서는 늘 통과다. `wake=True` 라서 인계 잠금이
    열린 동안에도 새 세대를 이어 깨우는 것은 통과한다(spec 9.3). skip 의 이슈 번호는 건너뛴다 —
    위층(`coord.check_wake`)이 따로 판정한다."""
    for r in tracker.issues_of_session(conn, bg):
        if (r["origin"] not in BOUND_ORIGINS or r["state"] == "done"
                or r["issue_id"] in skip):
            continue
        if resume:
            v = check_start(conn, r["issue_id"], caller=bg, wake=True)
            if not v.ok:
                return f"#{r['issue_id']}: {v.reason}"
    return ""
