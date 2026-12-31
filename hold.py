"""관제소 멈춤 — 배치, 5분 점검, 머지, 배포, 발사, 대기 일, 줄 펌프를 한꺼번에 세우는 스위치(이슈 #20676 판 8).

관제소를 옮기는 동안(`console_move`) 새 일이 시작되지 않게 한다. 화면과 이슈 쓰기는 그대로 되고 사람의 설정은 안 건드린다. 풀리면 저마다
다음 차례에 잇는다.

- `run/hold.json` 이 **있으면 멈춤이다.** 못 읽거나 깨졌어도 그렇다. 없으면 `stat` 한 번으로 끝난다.
- 새 일을 시작하는 쪽은 **제 일을 남이 볼 수 있게 적은 뒤에** `why()` 를 본다(발사는 `work` 행). 그러면 멈추기 직전에 지나간 발사도 `busy()` 에 보인다.
- 도는 것은 끊지 않는다. 다 끝났는지는 `busy()` 로 안다.
- 멈춤을 거는 이는 `grip()` 으로 배포 잠금도 쥔다. 다른 PC 의 머지 워커는 이 파일이 아니라 그 알림을 본다.

표준 라이브러리와 `wdhome` 만 싣는다 — 재는 쪽(`busy`)만 함수 안에서 나머지를 싣는다."""
import contextlib
import datetime
import fcntl
import glob
import json
import os
import re
import sqlite3
import tempfile
import time

import wdhome

NAME = "hold.json"
# `/proc` 에서 찾는 관제소의 짧은 프로그램. 뒤의 다섯은 저마다 떼어 띄우고 `work` 행도 잠금도 없이 DB 에 쓴다
PROGRAMS = ("batch.py", "tick.py", "merge_worker.py", "farjobs.py", "deploy-console", "console-copy", "issue_triage.py", "issuemap_names.py", "pcmove.py", "pcleave.py", "update-run")
LATE_SEC = 3600             # 임대가 끝난 지 이만큼 넘은 일은 하던 프로세스가 죽은 것으로 본다(`_work_rows`)
SAY_MAX = 200

_grips = 0                  # 이 프로세스가 쥔 `grip` 의 수 — 제가 쥔 배포 잠금을 「배포가 돈다」로 읽지 않게


def path(root=None):
    return os.path.join(root or wdhome.root(), "run", NAME)


def why(root=None):
    """멈춘 까닭 한 줄, 안 멈췄으면 빈 글. 던지지 않는다."""
    p = path(root)
    try:
        os.lstat(p)
    except FileNotFoundError:
        return ""
    except OSError as e:
        return f"멈춤 파일을 못 읽었다({e.strerror or type(e).__name__})"
    try:
        with open(p, encoding="utf-8") as f:
            said = json.load(f)["why"]
    except FileNotFoundError:
        return f"멈춤 파일을 못 읽었다({p})" if os.path.lexists(p) else ""        # 그사이 풀렸다
    except (OSError, ValueError, LookupError, TypeError, RecursionError):
        return f"멈춤 파일을 못 읽었다({p})"
    said = " ".join(said.split())[:SAY_MAX] if isinstance(said, str) else ""
    return said or "까닭을 안 적은 멈춤"


def refusal(said):
    """`why()` 의 글 → 띄우려던 사람에게 보일 한 줄."""
    return f"관제소가 멈춰 있어 지금은 새로 시작하지 않는다({said}). 따로 적어 두지 않았으니 풀린 뒤에 다시 한다"


def put(why, by, root=None):  # noqa: A002 — 부르는 쪽의 말이 `why` 다
    """멈춘다. 이미 멈춰 있으면 까닭을 바꿔 적는다."""
    if not (isinstance(why, str) and why.strip() and isinstance(by, str)):
        raise ValueError(f"멈춤에는 까닭이 있어야 한다: why={why!r} by={by!r}")
    p = wdhome.own_in_test(path(root))
    d = os.path.dirname(p)
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + NAME + ".", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "why": why, "by": by}, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def lift(root=None):
    """푼다 → 멈춰 있었나. 못 지웠으면 `OSError` 다."""
    try:
        os.unlink(wdhome.own_in_test(path(root)))
    except FileNotFoundError:
        return False
    return True


class _Grip:
    def __init__(self, lock):
        global _grips
        self.lock = lock
        _grips += 1

    def hush(self):
        """알림만 거두고 잠금은 쥔 채 둔다. DB 를 내려놓기 앞에 부른다 — 그 뒤로 이것은 DB 를 안 연다."""
        import merge_worker
        if isinstance(told := self.lock, merge_worker._DeployTold):
            told.over.set()
            told.beat.join()
            told._say(merge_worker.tracker.deploy_hush)
            self.lock = told.lock

    def close(self):
        global _grips
        if self.lock is not None:
            lock, self.lock = self.lock, None
            _grips -= 1
            lock.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


class _Late:
    """알림을 먼저 내고 나중에 쥐는 잠금."""
    lock = None

    def close(self):
        if self.lock is not None:
            self.lock.close()


def grip(wait=0):
    """배포 잠금을 `wait` 초까지 기다려 쥔다 → `close()` 가 있는 것, 머지나 배포가 안 끝났으면 None. 멈춤(`put`)을 건 뒤에 부른다.

    이 PC 의 도는 머지가 끝난 뒤에 쥔다 — 먼저 쥐면 그 머지가 착지하고 배포에 진다. 다른 PC 의 머지 워커는 잠금이 아니라 알림을 보고 다음 행을 안
    집으므로, 알림은 기다리기 앞에 낸다."""
    import merge_worker
    end, late = time.monotonic() + wait, _Late()
    told = merge_worker.tell_deploy(late)
    try:
        while True:
            if not _merges(None, jobs=False):
                late.lock = merge_worker._try_flock(merge_worker.deploy_lock_path())
                if late.lock is not None:
                    break
            if time.monotonic() >= end:
                told.close()
                return None
            time.sleep(0.2)
        if told is not late:                    # 기다리는 동안 끝난 배포가 제 알림으로 덮고 지웠다
            told._say(merge_worker.tracker.deploy_say, told.sha)
    except BaseException:
        told.close()
        raise
    return _Grip(told)


# ── 아직 도는 것 ──────────────────────────────────────────────────────────

def _locked(p):
    """남이 쥔 잠금인가. 파일을 만들지 않고, 잡아 본 것은 곧 놓는다."""
    try:
        fd = os.open(p, os.O_RDONLY | os.O_CLOEXEC)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


def _work_rows(conn):
    """안 끝난 일 → `(아직 돌 수 있는 것, 묵은 것)`. 끝을 못 적고 죽은 일의 행은 몇 달도 남는다. 다른 PC 에 번호를 달아 시킨 것은 그 PC 의 장부가
    남는 동안(`errand.KEEP_SEC`) 정산될 수 있고, 나머지는 임대가 끝난 지 `LATE_SEC` 까지만 돌 수 있다. 때를 못 읽으면 도는 것으로 친다."""
    import errand
    now, live, old = datetime.datetime.now(), [], []
    for r in conn.execute("SELECT id, kind, issue_id, state, payload, lease_until, updated FROM work "
                          "WHERE state IN ('leased','started','uncertain') ORDER BY id"):
        try:
            cells = json.loads(r["payload"] or "{}")
            pc, ask = cells.get("pc") or "", cells.get("ask")
        except (ValueError, AttributeError):
            pc, ask = "", None

        def ago(at):
            try:
                return (now - datetime.datetime.fromisoformat(at).replace(tzinfo=None)).total_seconds()
            except (ValueError, TypeError):
                return 0
        going = ago(r["lease_until"] or r["updated"]) < LATE_SEC or bool(ask) and ago(r["updated"]) < errand.KEEP_SEC
        (live if going else old).append(
            f"일 {r['id']} {r['kind']}" + (f" 이슈 #{r['issue_id']}" if r["issue_id"] else "") + (f" ({pc})" if pc else "")
            + (" — 했는지 모른다" if r["state"] == "uncertain" else "") + ("" if going else f" — {str(r['updated'])[:10]} 부터 그대로다"))
    return live, old


def _works(conn):
    return _work_rows(conn)[0]


def stale(conn):
    """끝을 못 적은 채 묵은 일들 `[한 줄]`. 옮기기를 막지 않는다 — 사람에게 보이기만 한다."""
    return _work_rows(conn)[1]


def _gates(conn):
    import pcs
    return [f"게이트 {r['id']} {r.get('label') or ''} ({r.get('pc') or '이 PC'})" for r in pcs.live_runs(conn, time.time())
            if r["state"] == "running" and r.get("caller") in ("merge", "batch")]


def _merges(_conn, jobs=True):
    import merge_worker
    out = []
    for p in sorted(glob.glob(os.path.join(glob.escape(merge_worker.LOCK_DIR), "*.lock"))):
        name = os.path.basename(p)
        if m := re.fullmatch(r"merge-worker\.(.+)\.lock", name):
            what = f"머지 {m[1]}"
        elif jobs and (m := re.fullmatch(r"repo-job\.(\d+)\.lock", name)):
            what = f"저장소 작업 {m[1]}"
        else:
            continue
        if _locked(p):
            out.append(what)
    return out


def _homes(_conn):
    import config
    import mergehome
    out = []
    for repo, spec in sorted(config.MERGE_REPOS.items()):
        if spec.get("home"):
            got = mergehome._look(repo, spec["home"])
            if got is not False:
                out.append(f"머지 {repo} ({spec['home']})" + ("" if got is True else " — 도는지 모른다"))
    return out


def _deploy(_conn):
    import merge_worker
    return ["배포"] if not _grips and _locked(merge_worker.deploy_lock_path()) else []


def _copy(_conn):
    return ["사본 회차"] if _locked(wdhome.path("console-copy", "send.lock")) else []


def _ours(root, pid):
    """그 프로세스가 이 상태 뿌리의 것인가. 못 읽으면 우리 것으로 친다 — 이 PC 의 다른 관제소는 제 `WATCHDOG_HOME` 을 갖고 돈다."""
    try:
        with open(os.path.join(root, pid, "environ"), "rb") as f:
            env = dict(x.split(b"=", 1) for x in f.read().split(b"\0") if b"=" in x)
    except OSError:
        return True
    there = os.fsdecode(env.get(b"WATCHDOG_HOME") or b"")
    home = os.fsdecode(env.get(b"HOME") or b"") or os.path.expanduser("~")
    return os.path.realpath(there or wdhome.DEFAULT.replace("~", home, 1)) == os.path.realpath(wdhome.root())


def _programs(_conn):
    import worktree_procs
    root, out = worktree_procs.proc_root(), []
    for pid in sorted(filter(str.isdigit, os.listdir(root)), key=int):
        if int(pid) == os.getpid():
            continue
        try:
            if os.stat(os.path.join(root, pid)).st_uid != os.getuid():
                continue
            with open(os.path.join(root, pid, "cmdline"), "rb") as f:
                argv = [os.fsdecode(a) for a in f.read().split(b"\0")]
        except OSError:                 # 그사이 끝났다
            continue
        # 스크립트로 도는 것만이다 — 인자에 그 이름이 든 편집기나 grep 이 아니다
        name = next((os.path.basename(a) for a in argv[:4] if a and not a.startswith("-") and os.path.basename(a) in PROGRAMS), "")
        if name and re.match(r"python|bash|sh$|" + re.escape(name), os.path.basename(argv[0])) and _ours(root, pid):
            out.append(f"프로그램 {name} (pid {pid})")
    return out


_SOURCES = (("대기 일", _works), ("시험 자리", _gates), ("머지 잠금", _merges), ("다른 PC 의 머지", _homes), ("배포 잠금", _deploy),
            ("사본 잠금", _copy), ("프로그램", _programs))


def busy(conn):
    """아직 도는 것들 `[한 줄]`. 못 잰 것도 「모른다」 한 줄로 든다. **빈 목록만 「다 끝났다」다.**

    띄우는 쪽이 멈춤을 보고 지나간 뒤 유닛이 뜨기까지의 틈이 있어, 멈춘 뒤 몇 초를 두고 두 번 이어 비어야 끝난 것으로 친다."""
    out = []
    for what, look in _SOURCES:
        try:
            out += look(conn)
        except Exception as e:  # noqa: BLE001 — 하나를 못 재도 나머지를 말한다
            if isinstance(e, sqlite3.Error):
                with contextlib.suppress(sqlite3.Error):
                    conn.rollback()
            out.append(f"{what}: 도는지 모른다({type(e).__name__}: {e})"[:SAY_MAX])
    return out
