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

**다른 PC 의 세션은 거울(`mirror`)에서 읽는다(이슈 #20676).** 여기서는 볼 수만 있다 — 그 행에는 쓸 수 있는 pid 와 소켓이 없다. 닿지
않는 PC 의 세션은 「없다」가 아니라 「모른다」이고, 그 세션이 묶인 이슈만 거절한다.

이 모듈은 조정자를 모른다. 조정자에게만 붙는 규칙은 `coord` 가 이 위에 얹는다."""
import datetime as _dt
import json
import os
import time
from typing import NamedTuple

import claude_run
import claudedirs
import dispatch
import driver
import mirror
import notify
import tracker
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
    (그 PC 에서 잰 소켓 유무, 모르면 None)가 있고, `pid` 는 0, `proc_start`·`sock` 은 빈 글이다 — 그 PC 의 pid 와 소켓 경로로 이 PC 의
    남의 프로세스를 끄거나 거기 글을 넣지 못하게 여기서 지운다. 같은 세션 번호는 하나만 낸다: 이 PC, 닿는 PC, 닿지 않는 PC 순이다.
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
    rows = own + [{**r, "pid": 0, "proc_start": "", "sock": "", **more} for r, more, _job in _fresh_only(far, own)]
    try:
        others = driver.live_rows()
    except driver.DriverError as e:
        raise RegistryError(str(e)) from e
    out = _Rows(rows + [{k: v for k, v in r.items() if k != "state"} for r in others])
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


def _pcs():
    try:
        return mirror.pcs()
    except mirror.Unreadable as e:
        raise RegistryError(f"거울을 못 읽었다({mirror.root()}) — {e.strerror or e}") from e


def has_far():
    """다른 PC 의 세션이 있을 수 있나 — 그 거울이 하나라도 있거나, 거울이 없어도 세션 행에 다른 PC 가 적혀 있나. 거울을 지웠다고 거기서 돌던
    세션이 이 PC 의 것이 되지는 않는다(이슈 #20676). 못 읽으면 `RegistryError`."""
    return _any_far(_pcs())


_TOLD = {}          # (상태 뿌리, DB 파일) → (`mirror/` 의 지문, 다른 PC 를 적은 행이 있나)


def _any_far(pcs):
    key = (mirror.root(), tracker.DB_PATH)
    if any(pc != mirror.LOOP for pc in pcs):
        _TOLD.pop(key, None)            # 지금부터 다른 PC 의 행이 적힐 수 있다 — 거울이 없어지면 다시 묻는다
        return True
    return _told_far(key)


def _told_far(key):
    """세션 행이나 발사 원장에 다른 PC 가 적혀 있나. SQL 은 프로세스에 한 번이고, `mirror/` 안의 폴더가 생기거나 없어졌을 때(폴더의 지문) 다시
    묻는다. 이 프로세스가 그런 행을 적었으면(`tracker.PC_WRITTEN`) 묻지 않고 참이다."""
    if tracker.DB_PATH in tracker.PC_WRITTEN:
        return True
    try:
        st = os.stat(key[0])
        mark = (st.st_mtime_ns, st.st_ino)
    except OSError:
        mark = None
    hit = _TOLD.get(key)
    if hit is None or hit[0] != mark:
        try:
            hit = _TOLD[key] = (mark, tracker.any_far_session())
        except Exception as e:  # noqa: BLE001 — 못 읽은 것은 「없다」가 아니다
            raise RegistryError(f"다른 PC 의 세션이 있는지 못 읽었다 — {e}") from e
    return hit[1]


def _mirrored(pcs=None, maybe=None):
    """다른 PC 들의 산 목록 → `[(행, {"pc", "lost", "sock_ok"}, 잡 상태)]`. 행은 그 PC 가 말한 그대로다(pid 포함) — 밖으로 낼 때 지운다.
    닿는 PC 의 것이 앞이다. 산 목록을 한 번도 못 읽은 PC 는 거기서 돌고 있을 수 있는 세션을 `lost` 로 낸다(`_maybe_alive`). `pcs` 는 이미
    읽은 `_pcs` 의 값이다."""
    far, maybe = [], maybe or _maybe_alive
    for pc in _pcs() if pcs is None else pcs:
        if pc == mirror.LOOP:
            continue
        got = mirror.live(pc)
        for r in maybe(pc) if got.rows is None else got.rows:
            row, ok, job = _cells(r), r.get("sock_ok"), r.get("job_state")
            if row["bg"]:
                far.append((row, {"pc": pc, "lost": got.lost, "sock_ok": ok if isinstance(ok, bool) else None},
                            job if isinstance(job, str) else ""))
    return sorted(far, key=lambda x: x[1]["lost"])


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
    return out + [_parked(bg, job, pc, said[pc].lost or pc in blind) for bg, (_at, pc, job) in parked.items()]


LOST_TAIL = " — 그 PC 의 세션이 도는지 모른다"


def lost_why(pc):
    """`pc` 가 모르는 PC 면 그 까닭(사람에게 보일 글), 닿으면 빈 글. 이 PC(빈 글)는 늘 빈 글이다."""
    if not pc:
        return ""
    got = mirror.live(pc)
    if not got.lost:
        return ""
    import repo_state           # 함수 안 — 조사 도우미만 쓴다
    age = None if got.age is None or got.rows is None else max(0, int(got.age))
    at = ("받은 값이 없다" if age is None else f"{age}초 전 값" if age < 60 else f"{age // 60}분 전 값" if age < 3600
          else f"{age // 3600}시간 전 값")
    return f"{repo_state.josa(pc, '이', '가')} 닿지 않는다({at}){LOST_TAIL}"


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
        return pc or _record_pc(sid, bg)
    except Exception as e:  # noqa: BLE001 — 거울이든 DB 든 못 읽은 것은 「이 PC 의 것」이 아니다
        raise RegistryError(f"세션이 어느 PC 의 것인지 못 읽었다 — {e}") from e


def _record_pc(sid, bg):
    """기록과 잡이 거울에만 있는 PC, 이 PC 에도 있으면 빈 글."""
    import transcript           # 함수 안 — 이 갈래만 쓴다
    mine = transcript.path_here(sid) is not None if sid else dispatch._job_dir_exists(bg)
    return "" if mine else mirror.pc_of(sid, bg)


def elsewhere(sid="", bg=""):
    """그 세션이 있는 다른 PC, 이 PC 의 것이거나 모르는 번호면 빈 글(이슈 #20676) — 끝난 세션도 답한다. 이 PC 에서 도는 것이 먼저이고, 그다음 다른
    PC 의 산 목록(닿는 PC 가 앞), 끝으로 `home_pc` 다. 끄기·이어 띄우기·우편 앞에서 묻는다. 다른 PC 가 없으면 폴더 하나만 보고
    끝난다(`has_far`). 못 읽으면 `RegistryError` 다. 다른 구동기에는 안 묻는다 — 거기가 깨졌다고 이 PC 의 Claude 세션까지 막지 않는다."""
    if not (sid or bg) or not has_far():
        return ""
    s = {"bg_id": bg or sid[:8], "claude_sid": sid}
    if _row_of(s, _claude_rows()) is not None:
        return ""
    far = _mirrored()
    r = _row_of(s, [row for row, _more, _job in far])
    return home_pc(sid, bg) if r is None else next(more["pc"] for row, more, _job in far if row is r)


def row_pc(sid="", bg=""):
    """세션 행과 발사 원장의 `pc` 칸에 적을 값 — `elsewhere` 이고, 못 읽었으면 빈 글이다. 적기가 발사나 붙이기를 지게 하지 않는다. 빈 글로 적힌
    다른 PC 의 세션은 뒤에 `home_pc`·`far_home` 이 기록으로 다시 찾는다."""
    try:
        return elsewhere(sid, bg)
    except RegistryError:
        return ""


def elsewhere_why(pc):
    """`elsewhere` 가 찾은 PC 의 세션을 여기서 못 건드리는 까닭(사람에게 보일 글), 빈 글이면 빈 글. 끝난 세션에도 쓰니 「돈다」고 하지 않는다."""
    return pc and (lost_why(pc) or f"이 세션은 {pc} 에 있다 — 여기서는 볼 수만 있다")


def elsewhere_answer(sid="", bg=""):
    """세션을 건드리는 화면 처리기의 거절 `(코드, 응답)`, 이 PC 의 세션이면 None(이슈 #20676). 다른 PC 에 있으면 409
    `{"error": 글, "elsewhere": PC}`, 어느 PC 의 것인지 못 읽었으면 502 다. 무엇이든 쓰거나 끄기 전에 묻는다."""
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
    """이 이슈의 산 세션을 끄거나 이슈를 닫기 전에 묻는다 → (PC, 까닭), 여기서 해도 되면 ("", ""). `live` 는 `live_bound` 의 값이다. 하나라도
    다른 PC 에 있거나 묶인 세션이 닿지 않는 PC 에 있으면 까닭이 있다 — 부르는 쪽은 하나도 끄지 않는다. 다른 PC 가 없으면 SQL 이 없다."""
    pc = next((s["pc"] for s in live if s.get("pc")), "")
    if pc:
        return pc, elsewhere_why(pc)
    return _lost(conn, iid, rows) if _far_in(rows) else ("", "")


class _Away(NamedTuple):
    """다른 PC 때문에 여기서 새로 띄우면 안 되는 까닭 — `kind` 는 `live`(거기 산 세션이 있다)·`lost`(모르는 PC)·`home`(가장 새 세션이 거기서
    끝났다)·`error`(어느 PC 의 것인지 못 읽었다), 그런 것이 없으면 빈 글이다."""
    kind: str = ""
    pc: str = ""
    why: str = ""


def _away(conn, iid, rows, there="", *, bound=None, skip=(), wake=False):
    """이 이슈의 새 세션을 `there`(빈 글이면 이 PC)에서 띄우는 것을 다른 PC 가 막나 → `_Away`. 발사 문(`launchgate`)과 가드(`check_start`)와
    끄기 앞의 물음(`start_elsewhere`)이 모두 이 하나로 판정한다. 갈리면 문은 지나가고 가드가 거절해, 잠깐 끊긴 PC 하나가 이슈에 「사람이 띄울
    판」을 단다(이슈 #20676). `skip` 은 안 세는 산 세션이고 `wake` 면 `home` 을 안 본다. 다른 PC 가 없으면 이슈의 SQL 이 없다."""
    try:
        if not _far_in(rows):
            return _Away()
    except RegistryError as e:
        return _Away("error", "", str(e))
    bound = _bound(conn, iid) if bound is None else bound
    live = [s for s in live_bound(conn, iid, rows, bound) if s["bg"] not in skip]
    pc = next((s["pc"] for s in live if s.get("pc") and not s["lost"]), "")
    if pc:                      # 눈에 보이는 산 세션이 먼저다 — 옛 회차의 끊긴 PC 를 대면 어디서 이을지 못 찾는다
        return _Away("live", pc, _live_why(live))
    pc, why = _lost(conn, iid, rows, bound)
    if why:
        return _Away("lost", pc, why)
    if wake or not bound:
        return _Away()
    try:
        home = far_home(conn, iid, rows, bound)
    except RegistryError as e:
        return _Away("error", "", str(e))
    return _Away() if home == there else _Away("home", home, _home_why(home, there))


def start_elsewhere(conn, iid, rows, there="", *, skip=()):
    """산 세션을 다 끈 뒤에도 `check_start` 가 다른 PC 때문에 거절할 이슈인가 → (PC, 까닭), 아니면 ("", ""). 끄고 띄우는 길이 끄기 **앞에서** 묻는다 —
    끈 뒤에 거절을 받으면 세션만 잃는다. 못 읽으면 `RegistryError`. `skip` 은 안 세는 산 세션(부른 세션)이다. 다른 PC 가 없으면 SQL 이 없다."""
    got = _away(conn, iid, rows, there, skip=skip)
    if got.kind == "error":
        raise RegistryError(got.why)
    return got.pc, got.why


def far_block(conn, iid, rows=None):
    """발사 문이 묻는 `start_elsewhere` 의 까닭 — `rows` 를 안 주면 다른 PC 가 있을 때만 산 목록을 읽는다. 못 읽으면 `RegistryError`."""
    if rows is None:
        if not has_far():
            return ""
        rows = registry_rows()
    return start_elsewhere(conn, iid, rows)[1]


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
            gone = tracker.lease_handed_off(conn, iid) if gone is None else gone
        if why and (r is not None or s["bg_id"] not in gone):
            return pc, why if i == 0 else f"옛 회차({s['bg_id']})의 PC {why}"
    return "", ""


def far_home(conn, iid, rows=None, bound=None):
    """이 이슈의 **가장 새** 묶인 세션이 있는 다른 PC, 이 PC 면 빈 글(이슈 #20676). 끝난 세션도 답한다: 그 세션의 워크트리와 하던 일이 그 PC 에
    있어, 여기서 새로 띄우면 같은 일이 두 곳에서 갈린다. 묶인 새 세대에게 인계로 넘긴 세대는 뺀다(뒤에 다시 살아나 붙을 수 있다). 새 세대가
    안 뜬 인계는 넘긴 것이 아니다. `rows` 는 이미 읽은 산 등록부 행이고 안 주면 다른 PC 가 나왔을 때만 이 PC 의 등록부를 읽는다. 다른 PC 가
    없으면 SQL 도 없이 빈 글이다. 못 읽으면 `RegistryError`."""
    if not _far_in(rows):
        return ""
    bound = _bound(conn, iid) if bound is None else bound
    if not bound:
        return ""
    gone = tracker.lease_handed_off(conn, iid, to={s["bg_id"] for s in bound})
    s = next((s for s in bound if s["bg_id"] not in gone), bound[0])
    try:
        pc = s["pc"] or _record_pc(s.get("claude_sid") or "", s["bg_id"])
    except Exception as e:  # noqa: BLE001 — `home_pc` 와 같다
        raise RegistryError(f"세션이 어느 PC 의 것인지 못 읽었다 — {e}") from e
    if rows is None and not pc:
        return ""
    r = _row_of(s, _claude_rows() if rows is None else rows)
    return pc if r is None else r.get("pc", "")


FAR_HEAD = "이 이슈의 마지막 세션이 "
LIVE_TAIL = " 에서 이어라"


def _live_why(live):
    """산 세션이 있어 새로 안 띄우는 까닭. `live` 는 `live_bound` 의 값이고, 다른 PC 의 것이 있으면 어디서 이을지를 붙인다."""
    far = next((s["pc"] for s in live if s.get("pc")), "")
    return f"이 이슈에 산 세션이 있다 — {describe(live)}" + (
        f". {far} 의 세션은 여기서 볼 수만 있다. 이어서 하려면 {far}{LIVE_TAIL}" if far else "")


def is_far_why(why):
    """`_away` 가 낸 까닭인가."""
    return bool(why) and (why.startswith(FAR_HEAD) or why.endswith((LOST_TAIL, LIVE_TAIL)))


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
    """등록부 행이 사람 터미널에 켜져 있는 세션인가(이슈 #20544) — 관제소는 이런 세션을 끄지 않는다. 사람이 그 앞에 앉아 있다."""
    return bool(row) and row.get("kind") == "interactive"


def terminal_bg(bg, registry=None):
    """bg id 가 가리키는 세션이 지금 사람 터미널에 켜져 있나. 관제소가 이어 띄웠던 세션도 사람이 터미널에서 다시 열면 그렇다 — 누가 처음
    띄웠는지로는 못 가른다. 등록부를 못 읽으면 `RegistryError` 가 오른다."""
    return any(in_terminal(r) and bg in (r["bg"], r["sid"][:8]) for r in (registry or registry_rows)())


def _bound(conn, iid):
    """이슈에 묶인 세션 행 — bg 마다 최신 하나. commit 묶음은 뺀다(커밋 메시지로 우연히 붙음)."""
    seen, out = set(), []
    for r in tracker.sessions_for(conn, iid):
        bg = r.get("bg_id") or ""
        if not bg or r.get("origin") not in BOUND_ORIGINS or bg in seen:
            continue
        seen.add(bg)
        out.append(r)
    return out


def live_bound(conn, iid, rows, bound=None):
    """묶인 세션 가운데 레지스트리에 산 것 — [{bg, sid, status, busy, cwd, sock, kind}]. 대화형 세션도 센다. 다른 PC 의 세션에만
    `pc`·`lost` 가 더 있고 그 `sock` 은 빈 글이다(여기서 글을 넣을 수 없다).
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
                there=""):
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
    깨우는 `wake=True` 는 새로 띄우는 것이 아니라 안 본다 — 다른 PC 의 세션을 깨우는 것은 `dispatch` 의 처리기가 막는다.

    넘기는 중 표식(`tracker.relay_active`, 이슈 #20300 새 세션으로 넘어가기)이 서 있으면 잠금 판정 앞에서
    `RELAY_MARK_WHY` 로 거절한다 — 끄고 띄우는 사이의 틈에 다른 입구(자동 발사·깨우기·조수 시작)가 세션을 띄우지 않게.
    넘기는 일 자신만 `relay_ok=True` 로 지나간다. 300초 넘게 안 바뀐 표식은 낡은 것이라 막지 않는다."""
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
    bound = _bound(conn, iid)
    skip = {caller} | ({lease["old_bg"]} if lease else set())
    away = _away(conn, iid, rows, there, bound=bound, skip=skip, wake=wake)
    if away.kind == "lost":     # 산 세션 목록보다 먼저 — 멈추고 띄우는 길(`clear_for_launch`)이 모르는 세션에 정지를 보내지 않게
        return Verdict(False, away.why, lease=lease)
    live = tuple(s for s in live_bound(conn, iid, rows, bound) if s["bg"] not in skip)
    if live:
        return Verdict(False, _live_why(live), live=live, lease=lease)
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

    다른 PC 의 옛 세대(이슈 #20676)에는 여기서 정지를 보낼 수 없어 관제소 밖 옛 세대처럼 180초에 한 번 알린다. 옛 세대나 새 세대의 PC 가
    닿지 않으면 도는지 모르니 잠금을 그대로 둔다."""
    leases = tracker.leases_open(conn, iid)
    if not leases:
        return []
    registry = registry or registry_rows
    try:
        rows = registry()
    except RegistryError as e:
        return [f"잠금 정리 못 함 — 레지스트리: {e}"]
    alive = {r["bg"] for r in rows}
    away = {r["bg"]: r["pc"] for r in rows if r.get("pc")}
    lost = {r["bg"] for r in rows if r.get("lost")}
    stop = stop or dispatch.stop_session
    alert = alert or _alert_lease
    owned = tracker.owned_bg_ids(conn)
    done = []
    for L in leases:
        old, new = L["old_bg"], L["new_bg"]
        if old not in alive:
            if _unseen_why(conn, old):      # 못 실은 구동기의 세션 — 끝났는지 모르니 잠금을 둔다
                continue
            # 동시에 닫은 쪽이 있으면 건너뛴다
            if tracker.lease_mark(conn, L["id"], "closed_at", at=now):
                tracker.add_log(conn, L["issue_id"],
                                f"[인계 잠금] 닫음 — 옛 세대 {old or '?'} 정지 확인")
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
                                "[인계 잠금] 새 세대가 살아 있지 않아 잠금을 닫는다 — 옛 세대는 그대로"
                                f"({old} → {new or '?'})")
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
    막지 않는다. `gone` 을 주면(인계) 넘겨준 옛 세대이기도 해야 한다. 다른 PC 의 세션은 여기서 멈출 수 없어 늘 막는다."""
    return any(s["busy"] or s.get("pc") or s["bg"] not in owned or (gone is not None and s["bg"] not in gone) for s in live)


def clear_for_launch(conn, iid, caller="", *, owned=None, registry=None, stop=None, now=None,
                     wait_s=None, sleep=None, clock=None, budget_s=None, there=""):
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

    정지를 다 확인한 뒤 같은 인자로 `check_start` 를 다시 불러, 아직 산 세션이 있으면 그
    사유로 거절한다. `stop_confirm` 은 bg id 로만 사라졌는지 보는데 산 세션 판정은
    sessionId 로도 잇는다(spec 9.1) — DB 의 bg id 와 레지스트리 jobId 가 어긋난 세션은
    정지 확인이 통과해도 살아 있다. 가드는 닫히는 쪽으로 틀려야 한다."""
    def verdict():
        return check_start(conn, iid, caller, registry=registry, stop=stop, now=now, there=there)

    v = verdict()
    if v.ok:
        return True, ""
    if v.error or not v.live:
        return False, v.reason
    owned = tracker.owned_bg_ids(conn) if owned is None else owned
    gone = tracker.lease_handed_off(conn, iid) if caller else None
    if in_the_way(v.live, owned, gone):
        return False, v.reason
    try:
        away = start_elsewhere(conn, iid, (registry or registry_rows)(), there, skip={caller})[1]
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
    after = verdict()
    if not after.ok:
        return False, after.reason
    names = ", ".join(s["bg"] for s in v.live)
    tracker.add_log(conn, iid, f"[정지 후 인계] 인계로 넘겨준 옛 세대 {names} 가 다시 쉬고 있어 정지 확인"
                               f" — {caller} 의 인계를 잇는다" if caller else
                    f"[정지 후 발사] 쉬는 관제소 세션 {names} 정지 확인")
    return True, "stopped"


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
