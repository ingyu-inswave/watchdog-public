"""「지금 업데이트」의 실행 기록·실행 전 검사·실행기 몸통(이슈 #20311, 설계서 `specs/2026-12-11-20253-pan4-update.md` 5절).

화면의 확인 창이 hard op `update-now`(`ops._core`)를 부르면 콘솔은 `precheck` 로 거른 뒤 `start` 로 실행기 `bin/update-run` 을
`systemd-run --user` 유닛으로 띄우고 곧바로 답한다 — 배포가 `console.service` 를 다시 켜므로 콘솔 cgroup 안에서 돌면 함께 죽는다.
실행기는 배포 락(`merge-deploy.lock`)을 EX 로 쥐고 네 단계(받기 · 설치 · 다시 켜기 · 확인)를 돈다(`run_steps`).

**실행 기록**은 `<상태 폴더>/update/run-<시각>.json`(곁에 전체 출력 `run-<시각>.log`)이다. 시각은 로컬 `YYYYMMDD-HHMMSS` 라 이름순이
곧 시간순이다. 단계마다 원자 쓰기(임시 파일 + `os.replace`)로 고쳐 쓰고 최근 `RUN_KEEP` 번만 둔다. 상태 폴더는 배포 사본 밖이라
콘솔이 다시 켜져도 남는다. 화면은 기록이 끝나지 않은 동안 `GET /update/run`(`RUN_PATH`, `reply`)을 2초마다 묻는다.

**저절로 깔기**(이슈 #20877)가 띄운 기록에는 `by`(`AUTO`)가 더해진다 — 사람이 누른 것에는 칸이 없다. 배포 락을 못 쥐고 물러난
기록에는 `cause`(`LOCK`)가 더해진다 — 「앞 실행이 실패였나」를 재는 길(`_last_failed`)은 이 기록을 건너뛴다.

**팀 갈래**(이슈 #20574)의 공개 설치는 받기 단계가 `git pull` 이 아니라 팀 버전 맞추기다 — 확인을 새로 돌려 팀 서버가 말한 번호를 받고,
공개 저장소의 그 태그가 서버가 말한 커밋일 때만 클론을 거기로 옮긴 뒤(`teamtake.take`) 설치에 `WD_UPDATE_TAKEN` 으로 알린다. 기록의
`channel`(`team`|`public`|"")이 그 갈래를 가르고 `retry`(앞 기록이 실패였나)는 「같은 버전을 다시 깔기」를 지나게 한다.
클론을 옮기면 이 파일도 바뀐다 — 옮긴 뒤에 쓸 모듈은 옮기기 전에 싣는다.

**확인은 rc 를 적은 뒤에만 판정한다**(5.1 의 7) — 콘솔은 재시작 때 이미 뜨지만 `DEPLOYED_FROM` 은 게이트 뒤에야 바뀐다.

`merge_worker` 는 함수 안에서 싣는다(콘솔이 `ops` 를 실을 때 무거운 모듈을 끌어오지 않게).
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

import config
import deploymark
import updateinfo
import wdhome

# 코드 상수(설계서 6절 — 안전 막이·외부 계약이라 설정으로 빼지 않는다)
RUN_KEEP = 10                 # 실행 기록 보존 — 최근 10번(판단 62)
LOG_TAIL = 40                 # 화면 로그 끝 줄 수
STEPS = ("받기", "설치", "다시 켜기", "확인")
UNIT_PREFIX = "watchdog-update-"
START_GRACE_S = 90            # 끝나지 않은 기록이 이보다 어리면 락을 아직 못 쥐었어도 도는 중으로 본다(띄운 직후의 틈)
SPAWN_TIMEOUT_S = 15          # systemd-run 을 기다리는 시한
PULL_TIMEOUT_S = 120          # (B) git pull 시한
CMD_TIMEOUT_S = 30 * 60       # 설치 명령(deploy-console·install --update) 시한
RUNTIME_MAX_S = PULL_TIMEOUT_S + CMD_TIMEOUT_S + 300   # 유닛의 안전망 — 실행기 안의 시한이 먼저 끊는다
KILL_GRACE_S = 10             # 시한을 넘긴 명령에 SIGTERM 뒤 SIGKILL 까지
STALE_S = RUNTIME_MAX_S + 60  # 끝나지 않은 기록이 이보다 늙었으면 락과 상관없이 도는 중이 아니다 — 유닛 상한이 실행기를 이미 끊었다
DEAD_WHY = "실행기가 끝을 적지 못하고 멈췄다 — 유닛이 끊겼거나 머신이 다시 켜졌다"
LOCK = "lock"                 # 기록의 `cause` — 배포 락을 못 쥐고 물러났다(이슈 #20877)
AUTO = "auto"                 # 기록의 `by` — 저절로 깔기(`autoupdate`)가 띄웠다

RUN_PATH = "/update/run"      # 콘솔 GET — 마지막 실행 기록(JSON)
MARKER = "UPDATE-STEP restart"   # 두 설치 명령이 재시작 직전에 찍는 표식 줄(5.1 의 4)
ERR_PREFIX = "! "             # 로그의 표준 오류 줄 머리 — 「까닭」을 고를 수 있게
CMD_PREFIX = "$ "             # 로그의 명령 머리 줄

RUNNING, DONE, FAILED = "running", "done", "failed"
STILL_SAME, STILL_PARTIAL = "same", "partial"

_ID_RE = re.compile(r"[0-9]{8}-[0-9]{6}")
_FILE_RE = re.compile(r"run-([0-9]{8}-[0-9]{6})\.json")
_SHORT = 8


# ── 자리·기록 ───────────────────────────────────────────────────────────

def run_dir():
    return updateinfo.state_dir()


def _check_id(run_id):
    if not (isinstance(run_id, str) and _ID_RE.fullmatch(run_id)):
        raise ValueError(f"실행 기록 id 꼴이 아니다: {run_id!r}")
    return run_id


def json_path(run_id):
    return os.path.join(run_dir(), f"run-{_check_id(run_id)}.json")


def log_path(run_id):
    return os.path.join(run_dir(), f"run-{_check_id(run_id)}.log")


def _now_iso(now=None):
    return updateinfo._now_iso(now)


def new_id(now=None):
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() if now is None else now))


def _tmp_for(run_id):
    return os.path.join(run_dir(), f".run-{run_id}.{os.getpid()}.{threading.get_ident()}.tmp")


def _dump(path, rec):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)


def read(run_id):
    """그 실행 기록 dict — 없거나 깨졌으면 None."""
    try:
        with open(json_path(run_id), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def new_run(kind, frm, to, issues, *, frm_full=None, to_full=None, now=None, **extra):
    """실행 기록을 만든다(state running, step 1) — 실행기를 띄우기 **전에**. 같은 id 가 이미 있으면 `FileExistsError`
    (같은 초에 둘째 요청이 들어온 것이다 — 덮어쓰지 않는다). `extra`(`channel`·`retry`)는 기록에 그대로 더한다."""
    run_id = new_id(now)
    rec = {"id": run_id, "kind": kind, "step": 1, "state": RUNNING, "started": _now_iso(now), "ended": "",
           "rc": None, "why": "", "from": frm, "to": to, "from_full": frm_full, "to_full": to_full,
           "issues": issues, "still": "", **extra}
    os.makedirs(run_dir(), mode=0o700, exist_ok=True)
    tmp = _tmp_for(run_id)
    _dump(tmp, rec)
    try:
        os.link(tmp, json_path(run_id))     # 있으면 실패한다 — 만들기가 원자이고 배타다
    finally:
        os.unlink(tmp)
    return rec


def update(run_id, **fields):
    """기록에 칸을 덧써 원자 쓰기 → 새 기록. 기록이 없으면 `FileNotFoundError`."""
    rec = read(run_id)
    if rec is None:
        raise FileNotFoundError(json_path(run_id))
    rec.update(fields)
    tmp = _tmp_for(run_id)
    _dump(tmp, rec)
    os.replace(tmp, json_path(run_id))
    return rec


def _ids():
    try:
        names = os.listdir(run_dir())
    except OSError:
        return []
    return sorted(m.group(1) for m in map(_FILE_RE.fullmatch, names) if m)


def latest():
    """가장 새 실행 기록 dict 또는 None."""
    for run_id in reversed(_ids()):
        rec = read(run_id)
        if rec is not None:
            return rec
    return None


def log_tail(run_id, n=LOG_TAIL):
    """그 실행 로그의 끝 `n` 줄(목록) — 없으면 빈 목록."""
    try:
        with open(log_path(run_id), encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    return lines[-n:] if n > 0 else []


def prune(keep=RUN_KEEP):
    """최근 `keep` 번의 기록·로그 짝만 둔다(짝 잃은 로그도 그 잣대로)."""
    d = run_dir()
    try:
        names = os.listdir(d)
    except OSError:
        return
    ids = sorted({m.group(1) for m in (re.fullmatch(r"run-([0-9]{8}-[0-9]{6})\.(?:json|log)", n) for n in names) if m})
    for run_id in ids[:-keep] if keep > 0 else ids:
        for p in (json_path(run_id), log_path(run_id)):
            try:
                os.unlink(p)
            except FileNotFoundError:
                pass
    # 쓰는 도중 죽은 프로세스가 남긴 임시 파일(`_tmp_for`) — 한 시간 넘은 것만 거둔다(도는 쓰기의 것은 몇 밀리초 산다)
    for n in names:
        if n.startswith(".run-") and n.endswith(".tmp"):
            p = os.path.join(d, n)
            try:
                if time.time() - os.path.getmtime(p) > 3600:
                    os.unlink(p)
            except OSError:
                pass


# ── 지금 상태 ───────────────────────────────────────────────────────────

def _lock_held():
    import merge_worker
    return merge_worker.deploy_running()


def _age_s(rec, now=None):
    return updateinfo._age_s(rec.get("started", ""), now)


def running(rec=None, *, lock_held=None, now=None):
    """업데이트가 도는 중인가 — 마지막 기록이 끝나지 않았고, 배포 락이 잡혀 있거나 기록이 `START_GRACE_S` 보다 어리다.
    오래된 채 끝나지 않은 기록에 락도 풀렸으면 실행기가 죽은 것이다 — 도는 중이 아니다."""
    rec = latest() if rec is None else rec
    if not rec or rec.get("ended") or rec.get("state") != RUNNING:
        return False
    age = _age_s(rec, now)
    if age >= STALE_S:
        return False     # 그 뒤에 잡힌 락은 다른 배포(머지 뒤 자동 배포)의 것이다 — 죽은 기록의 진행으로 그리지 않는다
    held = _lock_held() if lock_held is None else lock_held
    return bool(held) or age < START_GRACE_S


def settled(rec, *, lock_held=None, now=None):
    """보일 기록 — 끝을 못 적고 죽은 실행기(SIGKILL·OOM·재부팅·유닛 상한)의 기록은 「중간에 멈췄다」 실패로 읽는다. 파일은 쓰지
    않는다(읽는 길이다). 끝은 시작 시각으로 둔다 — 그 뒤 배포가 버전을 바꿨으면 실패 꼴이 걷힌다(`update_page._fail_shown`)."""
    if not rec or rec.get("ended") or rec.get("state") != RUNNING or running(rec, lock_held=lock_held, now=now):
        return rec
    return {**rec, "state": FAILED, "ended": rec.get("started") or "", "why": rec.get("why") or DEAD_WHY,
            "still": STILL_PARTIAL}


def _settled_records(now=None):
    """기록들, 새것부터 — `settled` 로 읽은 것. 새 기록은 앞 것이 안 돌 때만 생기므로 둘째부터는 지금 잡힌 락의 주인이 아니다."""
    newest = True
    for run_id in reversed(_ids()):
        rec = read(run_id)
        if rec is None:
            continue
        yield settled(rec, now=now) if newest else settled(rec, lock_held=False, now=now)
        newest = False


def history(n=RUN_KEEP, *, now=None):
    """끝난 실행 기록 최대 `n` 개, 새것부터 — 도는 것은 빠지고 끝을 못 적고 죽은 것은 실패로 든다."""
    return [r for r in _settled_records(now) if r.get("state") != RUNNING][:n]


def auto_deploying(*, lock_held=None, now=None):
    """머지 뒤 자동 배포(또는 손 배포)가 도는 중인가 — 배포 락이 잡혀 있고 이 화면의 실행 기록이 돌지 않는다(판단 64)."""
    held = _lock_held() if lock_held is None else lock_held
    return bool(held) and not running(lock_held=True, now=now)


def systemd_ok(which=shutil.which, runtime_dir=None, exists=os.path.exists):
    """systemd 사용자 유닛을 띄울 수 있나 — `systemd-run` 이 PATH 에 있고 사용자 버스(`$XDG_RUNTIME_DIR/bus`, 없으면
    `/run/user/<uid>/bus`)가 있다."""
    if not which("systemd-run"):
        return False
    rt = runtime_dir or os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return bool(exists(os.path.join(rt, "bus")))


def public_pinned(src):
    """공개 클론 HEAD 가 떨어져 있으면(사람이 `git checkout r<n>` 으로 고정했다) 그 발행 태그, 태그가 없으면 「떨어진 HEAD」.
    가지 위면 ""."""
    rc, _out, _err = updateinfo._git(src, "symbolic-ref", "-q", "HEAD")
    if rc != 1:                 # 0 = 가지 위 · 1 = 떨어짐 · 그 밖 = 저장소가 아니다(받기에서 드러난다)
        return ""
    rc, out, _err = updateinfo._git(src, "describe", "--tags", "--exact-match", "HEAD")
    tag = out.strip()
    return tag if rc == 0 and updateinfo._TAG_RE.fullmatch(tag) else "떨어진 HEAD"


def runner_path(kind):
    """실행기 자리 — (A) 머지 저장소(메인 체크아웃)의 `bin/update-run`(작성자 배포 사본에는 `bin/` 이 없다), (B) 공개 클론의
    `bin/update-run`(배포 사본의 `bin/` 은 install 이 도중에 바꾼다). 자리를 모르면 ""."""
    root = updateinfo.repo_path() if kind == updateinfo.AUTHOR else updateinfo.install_src() if kind == updateinfo.PUBLIC else ""
    return os.path.join(root, "bin", "update-run") if root else ""


def spawn_argv(run_id, kind, runner, env):
    """실행기를 콘솔 cgroup 밖의 제 유닛으로 띄우는 argv — 선례 `batch._spawn_repo_job`·`merge_queue.spawn_worker` 처럼
    `merge_queue._SPAWN_ENV_PREFIXES` 환경을 `--setenv` 로 넘긴다(안 넘기면 이름 있는 벌이 기본 벌의 상태 폴더에 쓴다)."""
    import merge_queue
    argv = ["systemd-run", "--user", "--collect", f"--unit={UNIT_PREFIX}{_check_id(run_id)}", "--quiet",
            f"--working-directory={os.path.dirname(os.path.dirname(runner))}",
            f"--property=RuntimeMaxSec={RUNTIME_MAX_S}"]
    for k, v in sorted(env.items()):
        if k.startswith(merge_queue._SPAWN_ENV_PREFIXES):
            argv.append(f"--setenv={k}={v}")
    # 유닛은 user manager 의 PATH 를 받는다 — 콘솔 유닛이 받은 PATH(3.11 python3·claude 자리, `units.py`)를 넘겨야 설치 명령이
    # 콘솔과 같은 python3·claude 를 찾는다(리뷰 Important 1)
    if env.get("PATH"):
        argv.append(f"--setenv=PATH={env['PATH']}")
    return argv + ["--", sys.executable, runner, "--run", run_id, "--kind", kind]


# ── 팀 갈래의 받을 수 있나 ──────────────────────────────────────────────

def _link_state():
    """팀 연결 상태(`teamver.state` 의 `state`) — 못 읽으면 ""."""
    try:
        import teamver
        import tracker
        c = tracker.connect()
        try:
            return teamver.state(c).get("state") or ""
        finally:
            c.close()
    except Exception:  # noqa: BLE001 — 연결 상태를 못 읽어도 검사는 저장값으로 이어 간다
        return ""


def _last_failed():
    """앞 실행이 실패였나 — 같은 버전을 다시 까는 길(「다시 시도」)을 지나게 한다. 끝을 못 적고 죽은 실행기의 기록도 실패로 읽는다.
    락에 밀려 물러난 기록(`cause` 가 `LOCK`)은 아무것도 깔아 보지 않았으므로 건너뛰고 그 앞 기록을 본다."""
    rec = next((r for r in _settled_records() if r.get("cause") != LOCK), None)
    return rec is not None and rec.get("state") == FAILED


def _team_block(retry):
    """팀 갈래에서 지금 업데이트를 못 돌리는 까닭 한 문장 — 돌려도 되면 "". 장면은 `updateinfo.team_case` 한 곳이 고른다:
    받을 수 있는 것(`new`·`early`·`srvoff-new`)만 지나고, 같음(`same`·`srvoff`)은 다시 시도일 때만 지난다. 막힘(`blocked`)은 연결을
    빼고 다시 골라 같은 잣대를 쓴다(올릴 버전이 있으면 그 길이 막힘을 푼다)."""
    import teamtake
    b = updateinfo.branch()
    rel = updateinfo.read_release(b["deploy_dir"])
    cur, chk = (rel["number"] if rel else None), updateinfo.read_check()
    scene = updateinfo.team_case(cur, chk, _link_state())
    if scene == "blocked":
        scene = updateinfo.team_case(cur, chk, "")
    team, n = chk["team"] or {}, chk["latest"]
    if scene in ("new", "early", "srvoff-new"):
        return ""
    if scene == "token":
        return "팀 연결이 끊겼다 — 포털에서 설치 명령을 새로 받는다"
    if scene in ("same", "srvoff"):
        return "" if retry else f"이 관제소가 이미 팀 버전 r{n} 이다 — 받을 것이 없다"
    if scene == "ahead":
        return f"이 관제소 r{cur} 이 팀 버전 r{n} 보다 새것이라 낮추지 않는다"
    if scene == "unknown":
        return "팀 버전을 아직 모른다 — 업데이트 확인을 누른다"
    why = teamtake._cannot(n, team)      # ghoff·bothoff·missing·mismatch — 까닭 글은 `teamtake` 의 것이다
    return _again_text(why) if why is not None else "팀 버전을 받을 수 없다"


def _again_text(exc):
    """`teamtake` 의 실패 글에서 「같은 명령을 다시 친다」를 이 화면의 말(「다시 시도한다」)로 바꾼다."""
    import installjoin
    return str(exc).replace(installjoin.AGAIN, "다시 시도한다")


# ── 실행 전 검사·띄우기(op `update-now`) ────────────────────────────────

def fixed_why():
    """기다려도 스스로는 안 풀리는 까닭 한 문장 — 없으면 "". 도는 중·배포 락·팀 버전처럼 때가 지나면 바뀌는 것은 안 본다(`precheck`)."""
    b = updateinfo.branch()
    kind = b["kind"]
    if kind == updateinfo.UNKNOWN:
        return "이 관제소의 버전을 모른다"
    if not systemd_ok():
        return "이 자리는 systemd 사용자 유닛이 없어 콘솔이 업데이트를 돌리지 못한다"
    if kind == updateinfo.PUBLIC:
        src = updateinfo.install_src()
        if not src or not os.path.isdir(src):
            return "공개 클론 자리를 모른다 — install.json 이 없거나 그 자리가 없다"
        if b["channel"] != updateinfo.TEAM:      # 팀 클론은 늘 태그 위의 떨어진 HEAD 라 고정을 보지 않는다
            tag = public_pinned(src)
            if tag:
                return f"이 설치는 {tag} 에 고정돼 있다 — 고정을 풀려면 명령으로"
    elif not updateinfo.repo_path():
        return "머지 저장소 자리를 모른다"
    runner = runner_path(kind)
    if not os.path.isfile(runner):
        return f"실행기가 없다 — {runner}"
    return ""


def precheck():
    """op 를 지금 돌리면 안 되는 까닭 한 문장 — 돌려도 되면 ""."""
    if running():
        return "업데이트가 이미 돌고 있다"
    if _lock_held():
        return "배포가 돌고 있다 — 끝난 뒤 다시 누른다"
    why = fixed_why()
    if why:
        return why
    b = updateinfo.branch()
    if b["kind"] == updateinfo.PUBLIC and b["channel"] == updateinfo.TEAM:
        return _team_block(_last_failed())
    return ""


def _release_issues(cur, latest_n, notes):
    """(B) 들어올 이슈 수 — 확인이 받은 발행 기록이 (cur, latest] 를 모두 덮을 때만 센다. 못 세면 None."""
    if cur is None or latest_n is None or latest_n <= cur or not notes:
        return None
    by = {e["rel"]: e for e in notes}
    want = range(cur + 1, latest_n + 1)
    if any(n not in by for n in want):
        return None
    return len({m["issue"] for n in want for m in by[n]["merges"]})


def targets(kind):
    """(from, to, issues, from_full, to_full) — 보이는 버전(작성자 sha 8자리·공개 「r<n>」)과 전체 값."""
    st = updateinfo.status()
    cur, lat = st.get("current") or {}, st.get("latest") or {}
    if kind == updateinfo.AUTHOR:
        frm_full, to_full = cur.get("sha") or "", lat.get("sha") or ""
        pend = st.get("pending") or {}
        issues = len(pend["issues"]) if isinstance(pend.get("issues"), list) else None
        return frm_full[:_SHORT], to_full[:_SHORT] or "최신", issues, frm_full, to_full or None
    n, m = cur.get("number"), lat.get("number")
    issues = _release_issues(n, m, updateinfo.read_check()["notes"])
    return (f"r{n}" if n is not None else "", f"r{m}" if m is not None else "최신", issues, n, m)


_START_LOCK = threading.Lock()   # 다른 초에 든 두 요청이 함께 검사를 지나는 틈 — 검사부터 기록 만들기까지를 한 줄로 세운다


def start(by=""):
    """op `update-now` 의 실행 — 다시 거르고(경합), 실행 기록을 만들고, 실행기를 띄우고 곧바로 답한다. → (요약, rc).
    `by` 는 사람이 아닌 띄운 쪽(`AUTO`)이다 — 비면 기록에 칸을 안 만든다."""
    with _START_LOCK:
        why = precheck()
        if why:
            return why, 1
        b = updateinfo.branch()
        kind = b["kind"]
        frm, to, issues, frm_full, to_full = targets(kind)
        runner = runner_path(kind)
        try:
            rec = new_run(kind, frm, to, issues, frm_full=frm_full, to_full=to_full, channel=b.get("channel") or "",
                          retry=_last_failed(), **({"by": by} if by else {}))
        except FileExistsError:
            return "업데이트가 이미 돌고 있다", 1
    prune()
    argv = spawn_argv(rec["id"], kind, runner, os.environ)
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=SPAWN_TIMEOUT_S, stdin=subprocess.DEVNULL)
        rc, err = p.returncode, (p.stderr or p.stdout or "")
    except (OSError, subprocess.SubprocessError) as e:
        rc, err = 1, f"{e.__class__.__name__}: {e}"
    if rc != 0:
        tail = [ln.strip() for ln in err.splitlines() if ln.strip()]
        why = "실행기를 띄우지 못했다" + (f" — {tail[-1][:300]}" if tail else f"(systemd-run rc={rc})")
        update(rec["id"], state=FAILED, ended=_now_iso(), rc=rc, why=why, still=STILL_SAME)
        return why, 1
    return "업데이트를 띄웠다 — 진행은 업데이트 화면에서", 0


# ── 판정 ────────────────────────────────────────────────────────────────

def current_version(kind, dst):
    """배포 자리에서 다시 잰 지금 버전 — (A) `DEPLOYED_FROM` sha · (B) `release.json` 번호. 못 재면 None."""
    if kind == updateinfo.AUTHOR:
        mark = deploymark.read(dst)
        return mark["sha"] if mark else None
    rel = updateinfo.read_release(dst)
    return rel["number"] if rel else None


def judge(rec, dst):
    """(state, why) — rc 가 기록에 적힌 뒤에만 부른다(5.1 의 7). rc ≠ 0 → 실패, rc 0 이고 다시 잰 버전이 목표(`to_full`)와 같으면
    끝남, 아니면 실패 「다시 잰 버전이 목표와 다르다」. 목표를 모르면(None) 다시 잰 버전이 있기만 하면 끝남이다."""
    if rec.get("rc") is None:
        raise ValueError("rc 를 기록에 적기 전에는 판정하지 않는다")
    if rec["rc"] != 0:
        return FAILED, ""
    now = current_version(rec.get("kind"), dst)
    target = rec.get("to_full")
    if now is not None and (target is None or now == target):
        return DONE, ""
    return FAILED, "다시 잰 버전이 목표와 다르다"


def _install_number():
    """`install.json` 의 `release`(「호환.발행」)의 발행 번호 — 없거나 깨졌으면 None."""
    try:
        with open(wdhome.path("install.json"), encoding="utf-8") as f:
            v = json.load(f).get("release")
    except (OSError, ValueError, AttributeError):
        return None
    try:
        return int(str(v).rsplit(".", 1)[-1])
    except ValueError:
        return None


def still_after_fail(kind, dst, frm):
    """실패 뒤 도는 버전이 그대로인가(판단 61) — "same"(「그대로다」) 또는 "partial"(「중간에 멈췄다」).

    (A) `DEPLOYED_FROM` sha 가 `frm` 그대로이고 미완 표식이 없다 → same. (B) 배포 사본 `release.json` 번호가 `install.json` 의 번호와
    같고 `frm` 그대로다 → same. 그 밖(못 잰 것 포함)은 partial — 틀린 안심을 주지 않는다."""
    if kind == updateinfo.AUTHOR:
        mark = deploymark.read(dst)
        same = bool(mark) and mark["sha"] == frm and not deploymark.pending(dst)
    else:
        rel = updateinfo.read_release(dst)
        inst = _install_number()
        same = bool(rel) and inst is not None and rel["number"] == inst == frm
    return STILL_SAME if same else STILL_PARTIAL


def last_error_line(log_text):
    """실행 로그에서 마지막 명령(머리 `$ `)의 마지막 표준 오류 줄(머리 `! `) — 못 고르면 ""(화면은 「까닭은 실행 로그에 있다」)."""
    lines = (log_text or "").splitlines()
    start_at = 0
    for i, ln in enumerate(lines):
        if ln.startswith(CMD_PREFIX):
            start_at = i + 1
    for ln in reversed(lines[start_at:]):
        if ln.startswith(ERR_PREFIX) and ln[len(ERR_PREFIX):].strip():
            return ln[len(ERR_PREFIX):].strip()[:300]
    return ""


# ── 실행기 몸통(`bin/update-run`) ───────────────────────────────────────

def take_lock():
    """배포 락을 EX·기다리지 않고 → 닫으면 풀리는 것 또는 None. 다른 PC 의 머지 워커에도 알린다(`merge_worker.tell_deploy`)."""
    import fcntl
    import merge_worker
    return merge_worker.tell_deploy(merge_worker._try_flock(merge_worker.deploy_lock_path(), fcntl.LOCK_EX))


def touch_stamp():
    """배포 세대 표식을 올린다 — 조상(실행기)이 락을 쥔 배포는 배포 쪽이 올리지 않는다(5.1 의 4)."""
    import merge_worker
    merge_worker._touch_deploy_stamp()


def execute(argv, cwd, timeout, on_line):
    """명령 하나를 돌려 줄마다 `on_line(stream, line)`(stream = "out"|"err") → rc. 시한을 넘기면 프로세스 그룹을 끊고 124.
    제 세션으로 띄운다 — 끊을 때 손주까지 닿게. 부모 사슬은 그대로라 `bin/deploy-console` 이 락을 쥔 조상(이 실행기)을 알아본다."""
    p = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace", bufsize=1, start_new_session=True)

    def pump(stream, name):
        for ln in stream:
            on_line(name, ln.rstrip("\n"))
        stream.close()

    readers = [threading.Thread(target=pump, args=(p.stdout, "out"), daemon=True),
               threading.Thread(target=pump, args=(p.stderr, "err"), daemon=True)]
    for t in readers:
        t.start()
    try:
        rc = p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        on_line("err", f"{timeout}초 안에 끝나지 않아 멈췄다")
        for sig, wait in ((signal.SIGTERM, KILL_GRACE_S), (signal.SIGKILL, None)):
            try:
                os.killpg(p.pid, sig)
            except OSError:
                pass
            try:
                p.wait(timeout=wait)
                break
            except subprocess.TimeoutExpired:
                continue
        rc = 124
    for t in readers:
        t.join(timeout=5)
    return rc


def _main_head(repo):
    spec = config.merge_repo(updateinfo.repo_key()) or {}
    return deploymark.ref_sha(repo, spec.get("base") or "main")


class _Log:
    """실행 로그 쓰기(줄마다 flush) + 표식 줄로 단계 넘기기 — 두 읽기 스레드가 함께 부르므로 잠근다."""

    def __init__(self, run_id):
        self.run_id = run_id
        self.lock = threading.Lock()
        self.f = open(log_path(run_id), "a", encoding="utf-8")
        self.restart_seen = False

    def write(self, line):
        with self.lock:
            self.f.write(line + "\n")
            self.f.flush()

    def on_line(self, stream, line):
        with self.lock:
            self.f.write((ERR_PREFIX + line if stream == "err" else line) + "\n")
            self.f.flush()
            if stream == "out" and line.strip() == MARKER and not self.restart_seen:
                self.restart_seen = True
                update(self.run_id, step=3)

    def text(self):
        with self.lock:
            self.f.flush()
        try:
            with open(log_path(self.run_id), encoding="utf-8", errors="replace") as f:
                return f.read()
        except OSError:
            return ""

    def close(self):
        self.f.close()


def _run(log, argv, cwd, timeout, executor):
    log.write(CMD_PREFIX + " ".join(argv))
    rc = executor(argv, cwd, timeout, log.on_line)
    log.write(f"= rc {rc}")
    return rc


def _finish_failed(run_id, kind, dst, frm_full, why, log=None):
    if not why and log is not None:
        why = last_error_line(log.text())
    try:
        still = still_after_fail(kind, dst, frm_full)
    except Exception:  # noqa: BLE001 — 못 쟀으면 안심을 주지 않는다
        still = STILL_PARTIAL
    return update(run_id, state=FAILED, ended=_now_iso(), why=why, still=still)


def _after_public(rec):
    """(B) 성공 뒤 — `check.json` 을 받은 번호 이상으로 고쳐 쓰고(이슈 #20428), 목표가 확인 창과 달라졌으면 들어온 이슈 수를 받은 범위로
    다시 센다 → 기록에 더할 칸. 끝남 판정은 이미 났으니 여기서 무엇이 깨져도 끝남을 실패로 바꾸지 않는다."""
    try:
        chk = updateinfo.note_installed(rec.get("to_full"))
    except Exception:  # noqa: BLE001 — 다음 저절로 확인이 고친다
        return {}
    if not rec.get("planned"):
        return {}
    return {"issues": _release_issues(rec.get("from_full"), rec.get("to_full"), chk.get("notes"))}


class _Stop(Exception):
    """받기 단계를 여기서 멈춘다 — `why` 는 기록의 까닭이고 `cause` 는 화면이 가르는 원인(`mismatch`)이다."""

    def __init__(self, why, cause=""):
        super().__init__(why)
        self.why, self.cause = why, cause


def _team_fresh(chk, since):
    """이번 받기가 새로 물은 확인인가 — 다른 확인이 잠금을 쥐고 60초를 넘기면 `check_now` 는 저장값을 내므로 시각(`at`)으로 가른다."""
    return bool(chk) and bool(chk.get("at")) and chk["at"] >= since


def _team_receive(run_id, rec, log, src, dst):
    """(B) 팀 갈래의 받기 — 새로 묻고 견주고 클론을 팀 버전으로 옮긴다 → 설치 명령. 못 받으면 `_Stop`.

    **이 안에서 클론(= 이 코드)이 바뀐다.** 옮긴 뒤에 부를 모듈은 옮기기 전에 싣는다 — 안 그러면 함수 안 `import` 가 새 버전의 파일을 싣는다."""
    import installjoin
    import installrec  # noqa: F401 — 확인이 이미 실었지만 옮긴 뒤 `note_installed`·`branch` 가 다시 찾지 않게 못 박는다
    import merge_worker  # noqa: F401
    import release  # noqa: F401
    import teamtake
    since = _now_iso()
    chk = updateinfo.check_now(wait=True)
    if not _team_fresh(chk, since):
        raise _Stop("팀 버전을 새로 묻지 못했다 — 다른 업데이트 확인이 끝나지 않았다")
    team, n = chk.get("team") or {}, chk.get("latest")
    if team.get("server") == "token":
        raise _Stop("팀 연결이 끊겼다 — 포털에서 설치 명령을 새로 받는다")
    down = team.get("server") == "down"
    if n is None:
        if down:
            raise _Stop(f"팀 서버에 닿지 못했다 — {team.get('server_error') or '까닭은 실행 로그에 있다'}")
        raise _Stop("팀 서버가 팀 버전을 말하지 않았다 — 발행본이 아니다" if team.get("server") == "none"
                    else "팀 버전을 모른다")
    cur = current_version(updateinfo.PUBLIC, dst)
    if cur is None:
        cur = rec.get("from_full")
    log.write(f"팀 버전 r{n}, 깔린 버전 r{cur}")
    if down:    # 서버가 안 닿아도 마지막으로 안 팀 버전과 그 커밋으로 이어 간다(결정 2) — 공개 저장소와의 견주기가 지킨다
        log.write(f"팀 서버에 닿지 못했다 — {team.get('server_error') or '까닭 모름'}. 마지막으로 안 팀 버전 r{n} 으로 이어 간다")
    if cur is not None and n < cur:
        raise _Stop(f"깔려 있는 r{cur} 이 팀 버전 r{n} 보다 새것이라 낮추지 않는다")
    if cur is not None and n == cur and not rec.get("retry"):
        raise _Stop(f"이 관제소가 이미 팀 버전 r{n} 이다 — 받을 것이 없다")
    if cur is None or n > cur:
        why = teamtake._cannot(n, team)
        if why is not None:
            raise _Stop(_again_text(why), "mismatch" if isinstance(why, teamtake.Mismatch) else "")
    got = {"to": f"r{n}", "to_full": n}
    if rec.get("to_full") not in (None, n):
        got["planned"] = rec.get("to")      # 확인 창이 보인 목표 — 그 사이 팀 버전이 바뀌어 받는 것과 다르다(이슈 #20428)
    update(run_id, **got)
    before = installjoin._commit(src, "HEAD")
    try:
        teamtake.take(src, n, team.get("commit") or "")
    except installjoin.Fail as e:
        raise _Stop(_again_text(e), "mismatch" if isinstance(e, teamtake.Mismatch) else "") from e
    log.write(f"클론 전: {before or '모름'}")
    log.write(f"클론 후: r{n} {installjoin._commit(src, 'HEAD') or '모름'}")
    return ["env", f"WD_UPDATE_TAKEN={n}", os.path.join(src, "bin", "install"), "--update"]


def run_steps(run_id, kind, *, executor=execute, lock=take_lock, stamp=touch_stamp, dst=None):
    """실행기의 네 단계 — 1 받기 → 2 설치 →(표식 줄을 보면) 3 다시 켜기 → 4 확인. 끝난 기록을 돌려준다.

    rc 를 먼저 적고(그 쓰기에는 state 가 아직 running 이다) 그 뒤에 판정한다. 어떤 예외든 기록을 failed 로 닫는다 —
    running 으로 남기지 않는다."""
    _check_id(run_id)
    dst = deploymark.deploy_dir() if dst is None else dst
    rec = read(run_id)
    if rec is None:
        raise FileNotFoundError(json_path(run_id))
    frm_full = rec.get("from_full")
    held = None
    log = None
    try:
        held = lock()
        if held is None:
            update(run_id, cause=LOCK)      # 실패가 아니라 밀린 것 — `_last_failed` 와 화면이 가른다
            return _finish_failed(run_id, kind, dst, frm_full, "다른 배포가 돌고 있다")
        log = _Log(run_id)
        # 1 받기
        log.write(f"# 단계 1 {STEPS[0]}")
        if kind == updateinfo.AUTHOR:
            repo = updateinfo.repo_path()
            head = _main_head(repo) if repo else ""
            if not head:
                return _finish_failed(run_id, kind, dst, frm_full, "머지 저장소 main 을 재지 못했다")
            update(run_id, to=head[:_SHORT], to_full=head)
            log.write(f"main {head}")
            cmd, cwd = [os.path.join(repo, "bin", "deploy-console")], repo
        elif kind == updateinfo.PUBLIC:
            src = updateinfo.install_src()
            if not src or not os.path.isdir(src):
                return _finish_failed(run_id, kind, dst, frm_full, "공개 클론 자리를 모른다 — install.json 이 없거나 그 자리가 없다")
            if rec.get("channel") == updateinfo.TEAM:
                try:
                    cmd, cwd = _team_receive(run_id, rec, log, src, dst), src
                except _Stop as e:
                    if e.cause:
                        update(run_id, cause=e.cause)
                    return _finish_failed(run_id, kind, dst, frm_full, e.why)
            else:
                tag = public_pinned(src)
                if tag:
                    return _finish_failed(run_id, kind, dst, frm_full, f"이 설치는 {tag} 에 고정돼 있다 — 고정을 풀려면 명령으로")
                rc = _run(log, ["git", "-C", src, "pull", "--ff-only"], src, PULL_TIMEOUT_S, executor)
                if rc != 0:
                    update(run_id, rc=rc)
                    return _finish_failed(run_id, kind, dst, frm_full, "", log)
                rel = updateinfo.read_release(src)
                if (rec.get("by") == AUTO and rel is not None and isinstance(frm_full, int) and rel["number"] <= frm_full):
                    # 클론이 다른 가지를 따르면 pull 은 0 인데 새 발행이 안 온다(이슈 #20877). 그대로 깔면 「끝남」이라 밤마다 되풀이하고,
                    # 가지가 더 옛것이면 저절로 내려간다. 목표(`to`)는 고쳐 쓰지 않는다 — 그 버전을 다시 안 까는 근거다
                    return _finish_failed(run_id, kind, dst, frm_full, f"클론에 {rec.get('to')} 이 없다 — 받은 것이 r{rel['number']} 다")
                if rel is not None:
                    got = {"to": f"r{rel['number']}", "to_full": rel["number"]}
                    if rec.get("to_full") not in (None, rel["number"]):
                        got["planned"] = rec.get("to")      # 확인 창이 보인 목표 — 그 사이 새 발행이 나와 받은 것과 다르다(이슈 #20428)
                    rec = update(run_id, **got)
                cmd, cwd = [os.path.join(src, "bin", "install"), "--update"], src
        else:
            return _finish_failed(run_id, kind, dst, frm_full, "이 관제소의 버전을 모른다")
        # 2 설치(표식 줄을 보면 `_Log.on_line` 이 3 다시 켜기로 넘긴다)
        update(run_id, step=2)
        log.write(f"# 단계 2 {STEPS[1]}")
        rc = _run(log, cmd, cwd, CMD_TIMEOUT_S, executor)
        if rc != 0:
            # 멈춘 단계(2 설치, 표식을 봤으면 3 다시 켜기)를 그대로 두고 rc 를 적은 뒤 닫는다 — 4 로 옮기면 화면이 설치·다시 켜기를
            # 끝난 단계로 그리고 「확인 단계에서 멈췄다」고 쓴다(사본 실측: rsync rc 23 이 그렇게 그려졌다)
            update(run_id, rc=rc)
            return _finish_failed(run_id, kind, dst, frm_full, "", log)
        # 4 확인 — rc 를 먼저 적는다
        rec = update(run_id, step=4, rc=rc)
        log.write(f"# 단계 4 {STEPS[3]}")
        state, why = judge(rec, dst)
        if state == DONE:
            stamp()
            done = {"state": DONE, "ended": _now_iso(), "why": "", "still": ""}
            if kind == updateinfo.PUBLIC:
                done.update(_after_public(rec))
            rec = update(run_id, **done)
        else:
            rec = _finish_failed(run_id, kind, dst, frm_full, why, log)
        return rec
    except Exception as e:  # noqa: BLE001 — 기록을 running 으로 남기지 않는다
        return _finish_failed(run_id, kind, dst, frm_full, f"실행기 오류: {e.__class__.__name__}: {e}"[:300])
    finally:
        if log is not None:
            log.close()
        if held is not None:
            held.close()
        try:
            prune()
        except OSError:
            pass


# ── 콘솔 GET /update/run ────────────────────────────────────────────────

def reply(with_log=False):
    """`{"run": 마지막 기록|None, "running": bool, "auto": 자동 배포 중, "log": [끝 줄들]}`(log 는 `with_log` 일 때만)."""
    held = _lock_held()
    rec = settled(latest(), lock_held=held)
    out = {"run": rec, "running": running(rec, lock_held=held) if rec else False,
           "auto": auto_deploying(lock_held=held)}
    if with_log:
        out["log"] = log_tail(rec["id"]) if rec else []
    return out
