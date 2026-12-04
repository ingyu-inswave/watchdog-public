"""맥박 모으기 — 실행기 데몬이 15초마다 보내는 맥박 본문(이슈 #1159, 하위 설계 2 의 4.1·4.2).

**싣는 세션은 이 실행기가 `work` 로 띄운 것뿐이다**(`owned`, 장부의 발사 결과 줄에서 온다). 그 머신에서 사람이
손으로 띄운 세션은 올리지 않는다. 세션 칸은 지금 콘솔이 같은 머신에서 직접 읽던 자리를 같은 코드로 읽는다 —
`live` 는 레지스트리(`sessguard.registry_rows`), `state`·`tempo`·`detail`·`quiet_min` 은 잡 폴더
(`sessionlist.job_state`·`timeline_last`), `block` 은 세션 기록 꼬리(`transcript.tail_rows`·`block`),
`ctx_used`·`turns` 는 플러그인 `lib/ctx.py`, `last_text` 는 마지막 assistant 글(`transcript.items`).
공용 실행기가 계정 디렉터리에 띄운 세션(#1163)은 이 셋을 그 계정 문맥에서 읽는다(`collect` 의 `accounts`).

**세션 기록 증분**(`transcripts`)은 세션마다 바이트 offset 부터 마지막 줄바꿈까지다. 쓰는 중인 끝 줄은 다음
맥박으로 미룬다. 줄은 UTF-8 로 엄격하게 푼다 — 콘솔 거울은 `offset + len(data.encode())` 로 끝 자리를 세므로
글자를 바꿔 끼우면 바이트 offset 이 어긋난다. 못 푸는 줄은 싣지 않고 넘긴다(다음 증분의 offset 이 거울 끝보다
뒤라 콘솔이 `gap` 으로 다시 잇는다).

**크기**(F8): 맥박 하나를 보낼 바이트 그대로(`wire`) 재서 `limit` 아래로 둔다. JSON 이스케이프로 부푸는 몫(따옴표,
역사선)까지 든다. 장부 몫이 먼저고(정산이 밀리면 안 된다, 상한은 `executor.BEAT_JOURNAL_BYTES`), 세션·우편 칸이
그다음, 남은 자리를 세션 기록 증분이 쓴다. 증분은 남은 자리에서 줄 경계로 자르고 나머지는 다음 맥박이 같은
offset 에서 잇는다. 어떤 맥박에도 못 들어가는 한 줄은 건너뛴다(`gap`). 밀린 몫이 작은 세션부터 싣는다 — 큰
밀림 하나가 다른 세션의 증분을 막지 않게.

**끝난 세션**: 「끝남」은 되돌릴 수 없는 동작(장부의 끝남 표시, 토큰 파일 삭제)의 근거라 레지스트리 한 번 읽은
결과로 정하지 않는다. 레지스트리를 다 읽었는데 안 보인 맥박이 `ENDED_MISSES` 번 연달아 이어져야 끝남이고(셈은
`misses` 로 데몬이 들고 다닌다, 다시 보이면 처음부터), 그 전까지는 `live: null`(상태 모름)로 `sessions` 에 남는다.
레지스트리 폴더를 못 읽은 맥박(`RegistryError`)은 「못 물어봄」이라 세지도 지우지도 않는다.

깨진 레지스트리 파일(`<pid>.json`, Claude Code 가 고쳐 쓰는 중이거나 쓰다 실패함)은 그 pid 프로세스의 시작 시각과
파일 mtime 으로 귀속을 가른다(Claude Code 2.1.304 자체 판정과 같다). mtime 이 시작 시각(`ATTRIB_SLACK_SEC` 여유)
뒤면 산 프로세스 제 파일이고, 앞서거나 pid 가 죽었으면 죽은 세션이 남긴 낡은 파일이라(pid 를 남의 프로세스가
다시 썼을 수 있다) 무시한다. 시작 시각을 못 읽으면 귀속을 못 가른다. 안 보인 세션이 깨진 파일에 가려졌나는
세션마다 본다 — 그 세션이 마지막으로 보인 pid(`pids`, 데몬이 들고 다닌다)의 프로세스가 아직 살면 그 pid 파일만
본다. 제 파일이면 프로세스가 사는 동안 세지 않는다(상한 없음 — 되돌릴 수 없는 끝남보다 늦은 끝남이 싸다).
pid 를 모르거나(한 번도 안 보임, 데몬 재시작) 그 프로세스가 죽었으면, 다른 세션의 산 pid 가 아닌 깨진 파일이
남아 있을 때 그 세션 것일 수 있다고 본다. 귀속을 못 가른 이 두 경우만 세션마다 연달아 `TORN_HOLD_MAX` 맥박까지
버티고(셈은 `held`), 그 뒤로는 안 보인 것으로 센다 — 남의 깨진 파일 하나가 끝남과 발사 자리를 상한 없이 막지
않게. 끝난 세션은 마지막 증분을 싣는 맥박까지 `live: false` 로 남고, 그 증분을 다 실은 맥박이 `drop` 으로 돌려준다. 데몬은 그 맥박이 콘솔에 닿은 뒤에만 장부에 「끝남」을 적고 토큰 파일을 지운다.
막 띄운 세션은 레지스트리에 아직 없을 수 있어 `FINISH_GRACE_SEC` 안에서는 끝났다고 보지 않는다.

**붙음**(`attached`): 그 세션에 사람이 붙는 tmux 창구(`cc-<id8>`)가 있나 — 개인 모드 자동 정리의 attach 가드와 같은
판정(`claude_run.attached_ids`)이다. 콘솔의 팀 자동 정리는 이 칸이 명시적으로 false 일 때만 세션을 멈춘다. tmux 목록을
못 물어봤으면 null 이다(`tmux_attached`).

**슬롯**(`slots`, 하위 설계 4 의 9.4): 공용 실행기는 그 머신의 개발 슬롯 상태(`bin/dev-ls` 꼴 — 슬롯 이름, 포트, 브랜치,
주인)를 싣는다. 실행기는 제가 공용인지 모르므로 `executor.toml` 의 `slots_cmd` 가 켠다(preflight F16) — 비었으면(팀원
실행기, 기본) 빈 목록이다. 명령은 1분에 한 번만 돌리고(`SLOTS_EVERY_SEC`) 그 사이 맥박은 앞 값을 싣는다. 출력이 JSON
객체 목록이면 그대로, 아니면 빈 줄을 뺀 줄마다 `{"line": 글}` 이다. 핵심에는 저장소 고유 명령을 두지 않는다.

**워크트리**(`worktrees`, 이슈 #1246): 실행기 설정 `[repos]` 의 저장소마다 `git worktree list` 를 `codeopen` 과 같은
규칙으로 풀어 `{slug, path, repo, branch}` 목록으로 싣는다 — 팀 콘솔은 팀원 PC 의 워크트리를 git 으로 물을 수 없어 이
목록으로만 `/o/<슬러그>` 를 연다. 목록은 `WORKTREES_EVERY_SEC` 에 한 번만 다시 재고 `WORKTREES_MAX` 로 자른다. 장부보다
먼저 덜어 내지 않는다(본문 크기를 재기 전에 실린다). 같은 맥박에 `code_server_url`(실행기 설치가 정한 이 머신의
code-server 주소, 없으면 칸 없음)도 싣는다.

이 모듈은 파일을 읽고 tmux 목록과 슬롯 명령을 물을 뿐이다(콘솔 DB 도, 실행기 장부도 쓰지 않는다)."""
import datetime as dt
import importlib.util
import json
import os
import shlex
import subprocess
import time

import claude_run
import claudedirs
import codeinbox
import codeopen
import sessguard
import sessionlist
import transcript

PROTO = 1
VERSION = "2026.10.20"
# 맥박 하나의 상한(보낼 바이트 그대로) — 콘솔 상한 1 MiB(`executor_api.BEAT_MAX_BYTES` = 1,048,576)보다 48,576 바이트
# 작다. 잰 값이 보낼 바이트 그대로라 여유는 HTTP 머리 몫이 아니라 콘솔 쪽 상한이 바뀔 때를 위한 것이다(F8).
BEAT_LIMIT = 1_000_000
# offset 을 모르는 세션(데몬 재시작)은 이만큼의 꼬리 안 첫 줄부터 — 콘솔 거울이 세션마다 마지막 512KB 만 둔다.
TAIL_START_BYTES = 512 * 1024
FINISH_GRACE_SEC = 60           # 발사 결과 뒤 이 안에서는 레지스트리에 없어도 끝났다고 보지 않는다
ENDED_MISSES = 3                # 레지스트리에서 연달아 이만큼의 맥박 동안 안 보여야 끝남(맥박 15초 → 30초 넘게)
# 깨진 레지스트리 파일의 mtime 이 그 pid 프로세스 시작보다 이만큼 앞서도 그 프로세스 제 파일로 친다 — 시작 시각은
# 부팅 시각(초 단위)에 clock tick 을 얹어 얻어 1초 안쪽이 어긋난다. Claude Code 2.1.304 와 같은 2초다.
ATTRIB_SLACK_SEC = 2
# 귀속을 못 가른 깨진 파일로 「못 물어봄」을 버티는 맥박 수 상한(세션마다, 연달아). 15초 맥박이면 2분 반 — 그
# 뒤로는 안 보인 것으로 센다. 제 산 프로세스의 파일로 가려진 세션에는 상한이 없다.
TORN_HOLD_MAX = 10
OWN, UNSURE = "own", "unsure"   # 깨진 파일의 귀속 — 산 프로세스 제 파일 / 못 가름
try:
    _HZ = os.sysconf("SC_CLK_TCK")
except (AttributeError, ValueError, OSError):
    _HZ = 100
LAST_TEXT_CHARS = 400
DELIVERED_MAX = 50              # 우편 칸에 싣는 집힌 우편 수(최근 것)
_SEP = 2                        # `json.dumps` 의 목록 구분자 ", " 바이트
_SKIP_READ = 64 * 1024

SLOTS_EVERY_SEC = 60            # 슬롯 명령을 다시 돌리는 간격(맥박은 15초 — 그 사이는 앞 값)
SLOTS_TIMEOUT_SEC = 20
SLOTS_MAX_ROWS = 200            # 슬롯 칸 상한(줄 수·줄 글자) — 맥박 상한을 슬롯이 먹지 않게
SLOTS_LINE_CHARS = 300
_SLOTS_MEMO = {}                # 명령 → (잰 시각(monotonic), 슬롯 칸)

WORKTREES_EVERY_SEC = 60        # 워크트리 목록을 다시 재는 간격 — 저장소마다 git 한 번이라 맥박(15초)마다 치지 않는다
WORKTREES_MAX = 300             # 워크트리 칸 상한 — 콘솔도 같은 수로 자른다(`executor_api.WORKTREES_MAX`)
_WT_MEMO = {}                   # 저장소 묶음 → (잰 시각(monotonic), 줄 목록)

_USAGE_MEMO = {}                # 세션 기록 경로 → (크기, mtime_ns, (ctx_used, turns))
_USAGE_MEMO_MAX = 256
_CTX = None


def wire(body):
    """맥박을 보낼 바이트 — 데몬 클라이언트(`executor.Client`)가 이 함수로 직렬화한다. 크기는 늘 이것으로 잰다."""
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def _esc_len(s):
    """글 `s` 가 JSON 문자열 안에서 차지하는 바이트(따옴표 둘 빼고)."""
    return len(wire(s)) - 2


# ── 세션 칸 ───────────────────────────────────────────────────────────────

def _ctx():
    global _CTX
    if _CTX is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude-plugin", "lib", "ctx.py")
        spec = importlib.util.spec_from_file_location("plugin_ctx", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _CTX = mod
    return _CTX


def _usage(path):
    """(맥락 크기, 사용자 턴 수) — 기록 파일이 그대로면 앞서 잰 값(파일 전체를 읽으므로 맥박마다 다시 읽지 않는다)."""
    try:
        st = os.stat(path)
    except OSError:
        return None, None
    key = (st.st_size, st.st_mtime_ns)
    hit = _USAGE_MEMO.get(path)
    if hit is not None and hit[0] == key:
        return hit[1]
    try:
        ctx = _ctx()
        usage, _model, turns = ctx.read_usage(path)
        val = (ctx.occupancy(usage) if usage else None, turns)
    except (OSError, ImportError):              # 기록이 사라졌거나 플러그인 사본이 없는 설치
        return None, None
    except Exception:                           # noqa: BLE001 — 낯선 줄 하나가 맥박 전체를 넘어뜨리지 않게, 그 세션만 비운다
        val = (None, None)
    if len(_USAGE_MEMO) >= _USAGE_MEMO_MAX:
        _USAGE_MEMO.clear()
    _USAGE_MEMO[path] = (key, val)
    return val


def _mins(now, then):
    return int((now - then).total_seconds() // 60) if then else None


def _last_text(rows):
    ans = [i for i in transcript.items(rows) if i["kind"] == "answer"]
    return ans[-1]["text"][:LAST_TEXT_CHARS] if ans else ""


# 사람이 붙는 창구 목록 — 개인 모드(`claude_run.tmux_ls_argv`)와 같은 형식이되 이 머신에서 바로 묻는다(ssh 없음).
TMUX_LS = ("tmux", "ls", "-F", "#{session_name}|#{session_created}|#{session_attached}")
TMUX_TIMEOUT_SEC = 5


def _tmux_ls():
    p = subprocess.run(TMUX_LS, capture_output=True, text=True, timeout=TMUX_TIMEOUT_SEC)
    return p.returncode, p.stdout


def tmux_attached(run=None):
    """`cc-<id8>` 창구가 있는 id8 집합, 못 물어봤으면 None. tmux 가 없는 머신(실행 파일 없음)과 서버가 없는
    rc 1 은 「창구가 없다」(빈 집합)다 — 개인 모드 `dispatch.tmux_sessions` 와 같은 계약. 그 밖의 실패·시간 초과는 모름."""
    try:
        rc, out = (run or _tmux_ls)()
    except FileNotFoundError:
        return set()
    except (OSError, subprocess.SubprocessError):
        return None
    if rc == 1:
        return set()
    if rc != 0:
        return None
    return claude_run.attached_ids(claude_run.parse_tmux_ls(out or ""))


def _session(id8, o, sid, job, reg, live, path, now, attached=None):
    """4.1 의 세션 한 칸. 잡 폴더·세션 기록 읽기는 `sessionlist.collect` 와 같은 규칙이다."""
    jd = job if isinstance(job, dict) else {}
    tempo = sessionlist.JOB_BROKEN if job == sessionlist.JOB_BROKEN else str(jd.get("tempo") or "")
    rows = transcript.tail_rows(path) if path else []
    block, block_min = "", None
    if live:
        if path:
            block = transcript.block(rows, live=True, status=(reg or {}).get("status", ""),
                                     state="blocked" if tempo == "blocked" else "", asked=True)
            last = next((r.get("timestamp") for r in reversed(rows) if r.get("timestamp")), "")
            block_min = _mins(now, sessionlist.utc_to_kst(last))
        else:
            block = None
    t_at, t_state = sessionlist.timeline_last(id8) if jd else ("", "")
    ctx_used, turns = _usage(path) if path else (None, None)
    issue, wid = o.get("issue"), o.get("work")
    return {"sid": sid, "id8": id8,
            "issue": issue if isinstance(issue, int) and not isinstance(issue, bool) else None,
            "work": wid if isinstance(wid, int) and not isinstance(wid, bool) else None,
            "live": live,
            "state": sessionlist.JOB_BROKEN if job == sessionlist.JOB_BROKEN else str(jd.get("state") or ""),
            "status": str((reg or {}).get("status") or ""),
            "block": block, "block_min": block_min, "tempo": tempo, "detail": str(jd.get("detail") or ""),
            "quiet_min": _mins(now, sessionlist.utc_to_kst(t_at)) if (live and jd and t_at) else None,
            "last_state": t_state,
            "sub": "local_agent" in ((jd.get("inFlight") or {}).get("kinds") or []),
            "updated": str(jd.get("updatedAt") or ""),
            "ctx_used": ctx_used, "turns": turns, "cwd": str(jd.get("cwd") or ""),
            "last_text": _last_text(rows),
            "limit_resets": (transcript.limit_hit(rows) or {}).get("resets", ""),   # block 과 따로 — 끝난 세션도 채운다
            "attached": None if attached is None else id8 in attached}


def _delivered(sid):
    """그 세션 우편함에서 집힌 우편 id(오래된 것부터, 최근 `DELIVERED_MAX` 개)."""
    if not codeinbox.SID_RE.match(sid or ""):
        return []
    try:
        names = os.listdir(os.path.join(codeinbox.root(), sid, "delivered"))
    except OSError:
        return []
    mids = sorted(n[:-5] for n in names if n.endswith(".json") and codeinbox.MSG_RE.match(n[:-5]))
    return mids[-DELIVERED_MAX:]


def _young(at, now):
    """발사 결과가 `FINISH_GRACE_SEC` 안인가. 시각을 모르면 오래된 것으로 친다."""
    try:
        t = dt.datetime.fromisoformat(str(at)) if at else None
    except ValueError:
        t = None
    return t is not None and (now - t).total_seconds() < FINISH_GRACE_SEC


def _find_reg(registry, id8, sid):
    return next((r for r in registry or () if r["bg"] == id8 or (sid and r["sid"] == sid)), None)


def _boot_time():
    """부팅 시각(epoch 초, `/proc/stat` 의 `btime`). 못 읽으면 None."""
    try:
        with open("/proc/stat", encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("btime "):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def _started(ticks):
    """`sessguard.proc_start` 값(부팅 뒤 clock tick) → 프로세스 시작 epoch 초. 못 가르면 None.

    `/proc/<pid>` 의 ctime 은 쓰지 않는다 — procfs 가 그 inode 를 처음 만든 때라 시작보다 몇 분씩 늦을 수 있고(이
    머신 555 프로세스 실측 최대 336초), 그러면 제 파일이 시작보다 앞서 보여 산 세션을 끝낸다."""
    boot = _boot_time()
    if boot is None or not ticks:
        return None
    try:
        return boot + int(ticks) / _HZ
    except ValueError:
        return None


def _owner(name):
    """깨진 레지스트리 파일 `<pid>.json` 의 귀속 → (pid, OWN | UNSURE), 무시할 파일이면 None.

    무시: 이름이 pid 가 아님, pid 가 죽음, mtime 이 그 pid 프로세스 시작보다 `ATTRIB_SLACK_SEC` 넘게 앞섬(죽은 세션이
    남긴 파일 — pid 를 남의 프로세스가 다시 썼다). 시작 시각이나 mtime 을 못 읽으면(그새 사라짐) UNSURE."""
    stem = name[:-5]
    if not stem.isdigit():
        return None
    pid = int(stem)
    ticks = sessguard.proc_start(pid)
    if ticks is None:
        return None
    try:
        mtime = os.stat(os.path.join(sessguard.root(), name)).st_mtime
    except OSError:
        return pid, UNSURE
    start = _started(ticks)
    if start is None:
        return pid, UNSURE
    return (pid, OWN) if mtime >= start - ATTRIB_SLACK_SEC else None


def _registry():
    """(산 세션 행, 깨진 파일 {pid: OWN | UNSURE}). 폴더를 못 읽으면 (None, None)."""
    broken = []
    try:
        rows = sessguard.registry_rows(broken=broken)
    except sessguard.RegistryError:
        return None, None
    return rows, dict(filter(None, map(_owner, broken)))


def _alive(known):
    """마지막으로 본 (pid, 시작 시각)의 그 프로세스가 아직 사나. 시작 시각을 못 가르면 산 것으로 친다."""
    pid, start = known
    cur = sessguard.proc_start(pid)
    return cur is not None and not (cur and start and cur != start)


def _cover(known, broken, claimed):
    """안 보인 세션을 깨진 파일이 가리나 → None(안 가림 — 다 읽은 것으로 센다) · OWN · UNSURE.

    제 프로세스(`known`)가 살면 그 pid 파일만 본다 — 귀속 그대로다. pid 를 모르거나 그 프로세스가 죽었으면(새 pid 로
    다시 떴을 수 있다) 다른 세션의 산 pid(`claimed`)가 아닌 깨진 파일이 하나라도 있으면 UNSURE 다."""
    if known and _alive(known):
        return broken.get(known[0])
    return UNSURE if any(p not in claimed for p in broken) else None


# ── 세션 기록 증분 ─────────────────────────────────────────────────────────

def _start_offset(path, size, known):
    """이번 증분의 시작 자리. 아는 offset 이 파일보다 크면(파일이 바뀌었다) 처음부터. 모르면 꼬리 안 첫 줄부터."""
    if known is not None:
        return known if 0 <= known <= size else 0
    if size <= TAIL_START_BYTES:
        return 0
    pos = size - TAIL_START_BYTES
    with open(path, "rb") as f:
        f.seek(pos - 1)
        if f.read(1) == b"\n":
            return pos
        nl = _next_newline(f, pos)
    return nl + 1 if nl is not None else size


def _next_newline(f, pos):
    """`pos` 부터 첫 줄바꿈의 절대 자리, 없으면 None."""
    f.seek(pos)
    while True:
        chunk = f.read(_SKIP_READ)
        if not chunk:
            return None
        i = chunk.find(b"\n")
        if i >= 0:
            return pos + i
        pos += len(chunk)


def _increment(path, start, size, avail, ever):
    """`start` 부터 줄 경계로 자른 증분 하나. → (증분 시작 자리, 글, 새 offset, 끝까지 다 실었나).

    `avail` 은 이번 맥박에서 이 증분의 글이 쓸 수 있는 바이트(이스케이프 뒤), `ever` 는 어떤 맥박에서든 쓸 수 있는
    최대 바이트다. `ever` 를 넘는 줄과 UTF-8 로 못 푸는 줄은 맨 앞에 올 때 건너뛰고 그 뒤에서 다시 읽는다(뒤에 오면
    거기서 멈춘다 — 다음 맥박에서 맨 앞이 된다). 읽는 창은 `ever + 1` 바이트다: 원본 바이트는 이스케이프 뒤보다
    길지 않으므로 그보다 긴 줄은 어떤 맥박에도 못 들어간다."""
    pos = start
    with open(path, "rb") as f:
        while True:
            f.seek(pos)
            buf = f.read(min(size - pos, ever + 1))
            to_eof = pos + len(buf) >= size
            parts, used, i, nl, skip_to = [], 0, 0, -1, None
            while True:
                nl = buf.find(b"\n", i)
                if nl < 0:
                    break
                try:
                    s = buf[i:nl + 1].decode("utf-8")
                    n = _esc_len(s)
                except UnicodeDecodeError:
                    s, n = None, None
                if s is None or n > ever:
                    if not parts:
                        skip_to = pos + nl + 1
                    break
                if used + n > avail:
                    break
                parts.append(s)
                used += n
                i = nl + 1
            if skip_to is not None:
                pos = skip_to
                continue
            if not parts and buf and nl < 0 and not to_eof:
                # 맨 앞 한 줄이 창보다 길다 — 그 줄 끝 뒤에서 다시. 끝이 아직 없으면 쓰는 중인 끝 줄이다
                end = _next_newline(f, pos + len(buf))
                if end is None:
                    return pos, "", pos, True
                pos = end + 1
                continue
            return pos, "".join(parts), pos + i, to_eof and buf.find(b"\n", i) < 0


# ── 슬롯(공용 실행기만) ─────────────────────────────────────────────────────

def _slot_rows(out):
    try:
        got = json.loads(out)
    except ValueError:
        got = None
    if isinstance(got, list) and all(isinstance(r, dict) for r in got):
        return got[:SLOTS_MAX_ROWS]
    lines = [ln.rstrip()[:SLOTS_LINE_CHARS] for ln in out.splitlines() if ln.strip()]
    return [{"line": ln} for ln in lines[:SLOTS_MAX_ROWS]]


def slots(cmd, *, now=None):
    """맥박 `slots` 칸 — `cmd`(`executor.toml` 의 `slots_cmd`, 글자면 셸 없이 나눈다)의 출력. 비었으면 빈 목록. 같은 명령은
    `SLOTS_EVERY_SEC` 에 한 번만 돌리고, 실패(없는 명령·0 아닌 종료·시간 초과)면 앞 값을 둔다(처음이면 빈 목록) —
    실패도 그 간격을 쉰다. 예외를 내지 않는다."""
    if not cmd:
        return []
    key = cmd if isinstance(cmd, str) else repr(cmd)
    at = time.monotonic() if now is None else now
    hit = _SLOTS_MEMO.get(key)
    if hit is not None and at - hit[0] < SLOTS_EVERY_SEC:
        return list(hit[1])
    rows = list(hit[1]) if hit is not None else []
    try:
        # 나누기도 안에서 — 짝이 안 맞는 따옴표(ValueError)가 맥박 전체를 대체 본문으로 떨어뜨리면 안 된다
        argv = shlex.split(cmd) if isinstance(cmd, str) else [str(a) for a in cmd]
        done = subprocess.run(argv, capture_output=True, text=True, timeout=SLOTS_TIMEOUT_SEC)
        if done.returncode == 0:
            rows = _slot_rows(done.stdout or "")
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        pass
    _SLOTS_MEMO[key] = (at, rows)
    return list(rows)


def worktrees(repos, *, now=None):
    """맥박 `worktrees` 칸 — `repos`(실행기 설정 `[repos]`, 키 → 체크아웃)의 워크트리 줄(`codeopen.worktree_rows`),
    `WORKTREES_MAX` 까지. 같은 묶음은 `WORKTREES_EVERY_SEC` 에 한 번만 다시 잰다. 저장소가 없으면 빈 목록 —
    빈 목록도 싣는다(콘솔은 「워크트리 없음」으로 덮는다). 예외를 내지 않는다(못 재면 앞 값, 처음이면 빈 목록)."""
    items = tuple(sorted((k, v) for k, v in (repos or {}).items() if isinstance(k, str) and isinstance(v, str)))
    if not items:
        return []
    at = time.monotonic() if now is None else now
    hit = _WT_MEMO.get(items)
    if hit is not None and at - hit[0] < WORKTREES_EVERY_SEC:
        return list(hit[1])
    try:
        rows = codeopen.worktree_rows(dict(items))[:WORKTREES_MAX]
    except (OSError, ValueError):
        rows = list(hit[1]) if hit is not None else []
    _WT_MEMO[items] = (at, rows)
    return list(rows)


# ── 맥박 ─────────────────────────────────────────────────────────────────

def collect(owned, offsets, journal, *, limit=BEAT_LIMIT, now=None, misses=None, held=None, pids=None,
            attached=None, slot_rows=None, accounts=None, worktree_rows=None, code_url=""):
    """맥박 본문을 모은다. → `{"beat", "offsets": {sid: 새 offset}, "drop": [id8…], "misses", "held", "pids"}`.

    - `owned`: 장부가 아는 이 실행기의 세션 id8 → `{work, issue, sid?, at?}`(`at` 은 발사 결과 시각).
    - `offsets`: sid → 콘솔에 이미 보낸 세션 기록 끝 바이트. 없으면 꼬리 안 첫 줄부터.
    - `journal`: 실을 장부 줄(`{work, state, result}`). 넘치면 뒤에서부터 덜어 낸다 — 덜어 낸 줄은 본문에 없으니
      데몬이 보고된 것으로 적지 않고 다음 맥박이 싣는다.
    - `misses`: id8 → 레지스트리를 다 읽고도 연달아 안 보인 맥박 수(앞 맥박이 돌려준 값). 보이면 빠진다.
    - `held`: id8 → 안 보이는데 귀속을 못 가른 깨진 파일 탓에 「못 물어봄」으로 버틴 연달은 맥박 수. 보이거나 다
      읽으면 빠진다. `TORN_HOLD_MAX` 를 넘는 맥박부터는 안 보인 것으로 센다. 폴더를 못 읽은 맥박과 제 산 프로세스
      파일에 가려진 맥박은 그대로 둔다.
    - `pids`: id8 → 마지막으로 보인 (pid, 시작 시각). 깨진 파일이 그 세션 것인지 가르는 데 쓴다.
    - `attached`: 사람이 붙는 창구가 있는 id8 집합(`tmux_attached`). None 이면 세션 칸의 `attached` 가 null(모름).
    - `slot_rows`: 맥박 `slots` 칸(`slots`). None 이면 빈 목록.
    - `worktree_rows`: 맥박 `worktrees` 칸(`worktrees`). None 이면 칸을 싣지 않는다(콘솔이 앞 목록을 둔다).
      `WORKTREES_MAX` 로 자른다.
    - `code_url`: 맥박 `code_server_url` 칸. 비면 칸을 싣지 않는다.
    - `accounts`: id8 → 그 세션을 띄운 계정 디렉터리(이슈 #1163, 공용 실행기의 계정 풀). 그 세션의 등록부·잡 폴더·세션
      기록은 그 계정 문맥(`claudedirs.account`)에서 읽는다. 없는 id8 은 홈이다. None·빈 사전이면 지금과 같다. 등록부는
      계정마다 따로 읽어, 한 계정 등록부를 못 읽은 것(`RegistryError`)은 그 계정 세션만 「못 물어봄」으로 둔다.
      등록부 폴더(`<dir>/sessions`)가 없는 계정은 빈 등록부다 — 지운 계정의 세션도 끝남으로 넘어간다(막 띄운
      세션은 `_young` 이 지킨다).
    본문의 `sessions`·`slots` 는 늘 있다(빈 목록 포함). `offsets`·`drop`·`misses`·`held`·`pids` 는 이 본문이 콘솔에 닿은
    뒤에만 쓴다(200)."""
    now = now or dt.datetime.now()
    misses, held, pids, accounts = misses or {}, held or {}, pids or {}, accounts or {}
    known = {i: pids[i] for i in owned if pids.get(i)}
    regs = {}                       # 계정 디렉터리(홈은 None) → (산 세션 행, 깨진 파일, 그 계정 세션의 산 pid)
    for d in sorted({accounts.get(i) for i in owned}, key=lambda d: d or ""):
        if d is not None and not os.path.isdir(os.path.join(d, "sessions")):
            registry, broken = [], {}       # 등록부 폴더가 없는 계정(지운 계정 포함)은 「없음」 — `pool.running` 과 같은 규칙
        else:
            with claudedirs.account(d):
                registry, broken = _registry()
        regs[d] = (registry, broken, {i: k[0] for i, k in known.items()
                                      if accounts.get(i) == d and broken and _alive(k)})
    new_held, new_pids = {}, {}
    where = codeinbox.where_all()
    sessions, inbox, files, drop, new_misses = [], [], [], [], {}
    for id8 in sorted(owned):
        acct = accounts.get(id8)
        registry, broken, alive = regs[acct]
        with claudedirs.account(acct):          # 잡 폴더·세션 기록도 그 계정 디렉터리에서
            o = owned[id8] or {}
            job = sessionlist.job_state(id8)
            sid = str(o.get("sid") or (job.get("sessionId") if isinstance(job, dict) else "") or "")
            reg = _find_reg(registry, id8, sid)
            sid = sid or (reg or {}).get("sid", "")
            n, counted = 0, False
            if reg is not None:
                cur = sessguard.proc_start(reg["pid"])
                if cur is not None:
                    new_pids[id8] = (reg["pid"], cur)
            elif id8 in known:
                new_pids[id8] = known[id8]
            if reg is None:
                k = int(held.get(id8) or 0)
                cover = None if registry is None else _cover(
                    known.get(id8), broken, {p for i, p in alive.items() if i != id8})
                whole = registry is not None and cover is None
                if cover == UNSURE:
                    k = min(k + 1, TORN_HOLD_MAX + 1)
                counted = whole or (cover == UNSURE and k > TORN_HOLD_MAX)     # 못 물어본 맥박은 세지 않는다
                if k and not whole:                                 # 다 읽은 맥박이 끼면 처음부터
                    new_held[id8] = k
                n = int(misses.get(id8) or 0) + (1 if counted else 0)
                if n:
                    new_misses[id8] = n
            ended = reg is None and counted and n >= ENDED_MISSES and not _young(o.get("at"), now)
            live = True if reg is not None else (False if ended else None)
            if not sid:
                if ended:
                    drop.append(id8)
                continue
            path = transcript.path_for(sid)
            sessions.append(_session(id8, o, sid, job, reg, live, path, now, attached))
            if path:
                files.append((id8, sid, path, ended))
            elif ended:
                drop.append(id8)
            w, got = where.get(sid), _delivered(sid)
            if w or got:
                inbox.append({"sid": sid, "delivered": got, "where": w or {}})

    journal = list(journal)
    body = {"proto": PROTO, "version": VERSION, "sessions": sessions, "transcripts": [], "inbox": inbox,
            "journal": journal, "accounts": [], "slots": list(slot_rows or [])}
    if worktree_rows is not None:
        body["worktrees"] = list(worktree_rows)[:WORKTREES_MAX]
    if code_url:
        body["code_server_url"] = code_url
    size = len(wire(body))
    while size > limit and journal:
        last = journal.pop()
        size -= len(wire(last)) + (_SEP if journal else 0)
    ever_base = len(wire(dict(body, journal=[])))

    pending = []
    for id8, sid, path, ended in files:
        try:
            fsize = os.path.getsize(path)
            start = _start_offset(path, fsize, offsets.get(sid))
        except OSError:
            continue
        pending.append((fsize - start, id8, sid, path, ended, fsize, start))
    new_offsets = {}
    for _n, id8, sid, path, ended, fsize, start in sorted(pending, key=lambda p: (p[0], p[2])):
        sep = _SEP if body["transcripts"] else 0
        head = len(wire({"sid": sid, "offset": fsize, "data": ""}))     # offset 은 파일 크기를 안 넘는다
        avail = limit - size - sep - head
        ever = limit - ever_base - head
        if ever <= 0:                       # 세션·우편 칸만으로 상한이 찼다 — 이번엔 증분을 싣지 않는다
            new_offsets[sid] = start
            continue
        try:
            lead, data, new, caught = _increment(path, start, fsize, avail, ever)
        except OSError:
            new_offsets[sid] = start
            continue
        if data:
            entry = {"sid": sid, "offset": lead, "data": data}
            body["transcripts"].append(entry)
            size += sep + len(wire(entry))
        new_offsets[sid] = new
        if ended and caught:
            drop.append(id8)
    return {"beat": body, "offsets": new_offsets, "drop": sorted(drop), "misses": new_misses, "held": new_held,
            "pids": new_pids}
