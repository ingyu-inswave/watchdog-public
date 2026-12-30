"""OpenCode 새 판 따라가기(이슈 #20731 판 4, 설계서 5.6) — 밤마다 도는 배치 「OpenCode 새 판 받기」.

배치가 부르는 `run` 은 등록부에 가장 새 판만 묻는다. 새 판이 있으면 받기와 점검(`follow`)을 제 유닛으로 띄우고 바로 돌아온다. 배치 tick 은
`batch.service`(oneshot, 3분에 끊긴다) 안이라 100MB 받기와 120초 점검 두 번이 들어가지 않고 뒤 잡도 밀린다. 떼어 낸 쪽은 끝에 이력 한 줄을 더 적는다.

    ar_follow.py follow <판>

받기와 점검과 판 바꾸기는 `bin/apirun-opencode` 하나가 한다. 여기는 부르고 종료 코드를 읽는다. 처음 받기는 사람이 한다 — 쓰는 판이 없으면 아무것도 안 한다.
"""
import contextlib
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import ar_conf          # 관제소 자리를 `sys.path` 에 넣는다 — 핵심 모듈보다 먼저다
import ar_rest
import ar_set
import claude_run
import config
import repos
import tracker

KEY = "apirun-follow"
NAME = "OpenCode 새 판 받기"
TAG = "opencode-새판"            # 이 잡이 연 이슈를 다시 찾는 표지
LOG_HEAD = "[OpenCode 새 판]"
STATE, LOG = "follow.json", "follow.log"
INSTALLER = ar_conf.INSTALLER
PROBE_RC = 3                    # `apirun-opencode install` 이 점검에서 졌을 때의 종료 코드
CHECK_SEC = 40                  # 배치 tick 안에서 도는 묻기
INSTALL_SEC = 900               # 받기와 점검 한 번
PATIENT = ("--probe-deadline", "240")      # 기다리는 사람이 없는 밤이라 오래 준다. 부하가 큰 때 기본 45초로는 쓰던 판도 진다
STOP_SEC = 40                   # SIGTERM 뒤 점검이 띄운 것을 치우는 시간(`apirun-opencode` 가 20초를 준다)
UNIT = config.unit_name("watchdog-api-follow")
LOG_MAX = 1 << 20
ISSUE_LINES, LINE_MAX = 20, 300
DAY = 86400
_VER_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?")      # `apirun-opencode` 의 판 꼴
_now = time.time


def top():
    return ar_conf.root("opencode")


def current():
    try:
        return os.path.basename(os.readlink(os.path.join(top(), "current")))
    except OSError:
        return ""


def newer(a, b):
    """판 `a` 가 `b` 보다 새 것인가(semver 의 차례 — 붙은 꼬리가 없는 것이 뒤다)."""
    def order(v):
        core, _, pre = v.partition("-")
        return (tuple(int(x) for x in core.split(".")), not pre,
                tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"[.-]", pre)))
    return order(a) > order(b)


@contextlib.contextmanager
def locked(name):
    """`opencode/<name>` 을 기다리지 않고 잠근다 → 잡았나."""
    with open(os.path.join(top(), name), "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


# ---------------------------------------------------------------- 상태 — 벌어진 때와 알린 것. 깨졌거나 없으면 빈 것부터 다시 센다

def _read():
    try:
        with open(os.path.join(top(), STATE), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict):
        return {}
    kinds = {"behind": (int, float), "unasked": (int, float), "told_behind": bool, "told_unasked": bool, "going": str, "reported": dict}
    return {k: v for k, v in d.items() if k in kinds and isinstance(v, kinds[k])}


@contextlib.contextmanager
def _state():
    """읽어서 고치게 주고, 끝나면 0600 으로 한 번에 갈아 끼운다."""
    d = _read()
    yield d
    fd, tmp = tempfile.mkstemp(prefix=".follow-", dir=top())
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(tmp, os.path.join(top(), STATE))


def _caught_up(d):
    d.pop("behind", None)
    d.pop("told_behind", None)


def _nag(kind, title, body):
    """`kind`(behind, unasked)가 설정한 날을 넘었으면 그 벌어짐에 한 번 알린다. 못 알렸으면 다음 회차가 다시 한다."""
    days = ar_set.value("api.follow_days")
    with _state() as d:
        since = d.get(kind)
        if since is None or d.get(f"told_{kind}") or _now() - since <= days * DAY:
            return
        if ar_rest.tell(title, body.format(days=days), "OpenCode 판", dedup=f"{KEY}:{kind}:{int(since)}", path="/batch"):
            d[f"told_{kind}"] = True


def _nag_behind():
    _nag("behind", "OpenCode 가 옛 판에 머문다",
         f"쓰는 판 {current()} 이 {{days}}일 넘게 가장 새 판을 따라가지 못했다. 까닭은 배치 화면의 「{NAME}」 이력에 있다.")


# ---------------------------------------------------------------- 받기 명령 부르기

def _call(args, sec):
    """(종료 코드, 나온 글). `sec` 을 넘기면 SIGTERM 을 보내 띄운 것을 치울 틈을 주고 코드 자리에 None 이다.

    출력은 파일로 받는다 — 파이프면 죽인 뒤에도 남은 손자가 쥐고 있어 읽기가 안 끝난다."""
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as out:
        p = subprocess.Popen([sys.executable, INSTALLER, *args], stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             env={**os.environ, "PYTHONUNBUFFERED": "1"})
        try:
            rc = p.wait(sec)
        except subprocess.TimeoutExpired:
            rc = None
        finally:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(STOP_SEC)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
        out.seek(0)
        return rc, out.read()


def _last(text):
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    return lines[-1].removeprefix("apirun-opencode: ")[:LINE_MAX] if lines else "나온 글이 없다"


# ---------------------------------------------------------------- 배치 갈래

def run():
    """배치 러너 → `(ok, 한 줄)`. 받지 않는다."""
    cur = current()
    if not cur:
        return True, "받은 판이 없어 아무것도 안 했다. 처음 받기는 손으로 한다(`apirun-opencode install`)"
    rc, out = _call(["check"], CHECK_SEC)
    latest = out.strip().rpartition("\n")[2].strip()
    if rc or not _VER_RE.fullmatch(latest):
        why = f"{CHECK_SEC}초 안에 답이 없다" if rc is None else _last(out)
        safe = why.replace("{", "{{").replace("}", "}}")   # 알림 글이 `.format(days=…)` 을 지난다
        with _state() as d:
            d.setdefault("unasked", _now())
        _nag("unasked", "OpenCode 새 판을 묻지 못하고 있다", f"{{days}}일 넘게 가장 새 판을 묻지 못했다. 쓰는 판은 {cur} 다. 마지막 까닭: {safe}")
        return False, f"가장 새 판을 묻지 못했다 — {why}"
    with _state() as d:
        d.pop("unasked", None)
        d.pop("told_unasked", None)
        if not newer(latest, cur):
            _caught_up(d)
            d.pop("going", None)
            return True, f"가장 새 판이다({cur})"
        d.setdefault("behind", _now())
        unfinished = "going" in d            # 앞 회차가 끝을 못 적었다 — 알림은 그쪽 몫이었다
        d["going"] = latest
    if unfinished:
        _nag_behind()
    ok, detail = spawn(latest)
    if not ok:
        _nag_behind()
    return ok, f"{detail}(쓰는 판 {cur})"


def spawn(ver):
    """`follow` 를 제 유닛으로 띄우고 바로 `(띄웠나, 한 줄)`. systemd 사용자 인스턴스가 없으면 떼어 띄운다(`usagescan.run_batch` 와 같은 길)."""
    import merge_queue          # 지연 import — merge_queue 가 batch 를 거쳐 이 모듈에 닿는다
    log = os.path.join(top(), LOG)
    with contextlib.suppress(OSError):
        if os.path.getsize(log) > LOG_MAX:
            os.replace(log, log + ".1")
    child = [sys.executable, os.path.join(ar_conf.HERE, "ar_follow.py"), "follow", ver]
    said = f"새 판 {ver} 받기를 시작했다"
    try:
        if not claude_run.systemd_user_ok():
            if not merge_queue._spawn_detached(config.WD_DIR, child, log_path=log, who="ar_follow.spawn"):
                return False, f"새 판 {ver} 받기를 못 띄웠다"
            return True, said
        subprocess.run(["systemctl", "--user", "reset-failed", UNIT], capture_output=True, timeout=30)
        state = subprocess.run(["systemctl", "--user", "is-active", UNIT], capture_output=True, text=True, timeout=30)
        if (state.stdout or "").strip() in ("active", "activating", "deactivating"):
            return True, "앞서 띄운 받기가 아직 돈다"
        argv = ["systemd-run", "--user", f"--unit={UNIT}", "--collect", f"--working-directory={config.WD_DIR}",
                f"--property=StandardOutput=append:{log}", f"--property=StandardError=append:{log}", "--property=Nice=10",
                f"--property=RuntimeMaxSec={3 * (INSTALL_SEC + STOP_SEC) + 300}"]
        argv += [f"--setenv={k}={v}" for k, v in sorted(os.environ.items()) if k.startswith(merge_queue._SPAWN_ENV_PREFIXES)]
        p = subprocess.run([*argv, "--", *child], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"새 판 {ver} 받기를 못 띄웠다 — {e}"[:200]
    if p.returncode:
        return False, f"새 판 {ver} 받기를 못 띄웠다(rc={p.returncode}) — {_last(p.stderr or p.stdout or '')}"[:200]
    return True, said


# ---------------------------------------------------------------- 떼어 낸 갈래

def follow(ver):
    """`ver` 을 받아 쓰는 판으로 올려 보고, 결과를 이 잡의 이력에 적는다."""
    with locked(".follow-lock") as got:
        if not got:
            print("앞서 띄운 받기가 아직 돈다")
            return
        try:
            ok, detail = _adopt(ver)
        except Exception as e:  # noqa: BLE001 — 끝을 이력에 남긴다
            ok, detail = False, f"새 판 {ver} 을 올리다 멈췄다 — {type(e).__name__}: {e}"[:300]
        with _state() as d:
            d.pop("going", None)
        if not ok:
            _nag_behind()
        print(detail)
        import batch            # 지연 import — 배치가 이 플러그인을 싣는다
        batch.note_child_run(KEY, ok, detail)


def _adopt(ver):
    prev = current()
    if not prev or not newer(ver, prev):      # 그사이 사람이 올렸다. 내리지 않는다
        with _state() as d:
            _caught_up(d)
        return True, f"가장 새 판이다({prev})"
    args = ["install", "--version", ver, *PATIENT]
    rc, out = _call(args, INSTALL_SEC)
    if rc == PROBE_RC:                        # 밤의 부하로 한 번 질 수 있다. 받은 것은 남아 점검만 다시 돈다
        print(out)
        rc, out = _call(args, INSTALL_SEC)
    print(out)
    if rc == 0:
        with _state() as d:
            _caught_up(d)
        _say_green(ver)
        prune(prev)
        return True, f"{ver} 으로 올렸다(앞 판 {prev})"
    if rc == PROBE_RC:
        prune(ver)                            # 내리 지는 동안 진 판이 쌓이지 않게 이번 것만 남긴다
        # 쓰던 판도 지면 새 판 탓이 아니다(상자가 안 뜨는 PC, 넘치는 부하). 오래 이러면 `_nag_behind` 가 말한다
        if _call(["probe", *PATIENT], INSTALL_SEC)[0] == PROBE_RC:
            return False, f"{ver} 이 점검에서 졌는데 쓰는 판 {prev} 도 진다. 새 판 탓인지 가릴 수 없어 이슈를 열지 않았다"
        return False, f"{ver} 이 점검에서 졌다. 쓰는 판은 {prev} 다 — #{_report(ver, prev, out)}"
    why = f"{INSTALL_SEC}초 안에 안 끝나 끊었다" if rc is None else _last(out)
    return False, f"{ver} 을 받지 못했다 — {why}"


# ---------------------------------------------------------------- 이슈 — 판마다 한 번만 말한다

def _mine(conn):
    """이 잡이 연 이슈들, 새 것부터."""
    return [dict(r) for r in conn.execute("SELECT id, title, state FROM issue_task WHERE instr(',' || tags || ',', ?) > 0 ORDER BY id DESC",
                                          (f",{TAG},",))]


def _said(conn, iid, head):
    return any(r["text"].startswith(head) for r in tracker.logs(conn, iid))


def _report(ver, cur, out):
    """점검에서 진 판을 알린다 → 그 판을 적은 이슈 번호. 이미 적었으면(닫혔거나 지웠어도) 아무것도 안 더한다. 열린 것이 있으면 한 줄만 더한다."""
    title = f"OpenCode 새 판 {ver} 이 점검에서 졌다"
    line = f"{LOG_HEAD} {ver} 도 점검에서 졌다"
    with contextlib.closing(tracker.connect()) as conn:
        mine = _mine(conn)
        iid = next((i["id"] for i in mine if i["title"] == title or _said(conn, i["id"], line)), None) or _read().get("reported", {}).get(ver)
        if not iid and (still := next((i["id"] for i in mine if i["state"] != "done"), None)):
            tracker.add_log(conn, still, f"{line}. 쓰는 판은 {cur} 그대로다.", src=("batch", NAME))
            iid = still
        if not iid:
            tags = repos.with_tag(TAG, config.SELF_REPO[0]) if config.SELF_REPO[0] else TAG
            # 담당이 사람이라 저절로 뜨지 않는다
            iid = tracker.create(conn, title, body=_body(ver, cur, out), tags=tags, owner="me", size="S", src=("batch", NAME))
            if not iid:
                raise RuntimeError("점검에서 진 이슈를 만들지 못했다")
    with _state() as d:
        d.setdefault("reported", {})[ver] = iid
    return iid


def _body(ver, cur, out):
    lines = out.splitlines()
    bad = [x for x in lines if x.startswith(("실패", "점검 "))] or [x for x in lines if x.strip()][-ISSUE_LINES:]
    return "\n".join([
        f"밤마다 도는 「{NAME}」가 새 판을 받아 점검했는데 두 번 다 졌다. 쓰는 판은 그대로다.", "",
        f"- 새 판: {ver}", f"- 쓰는 판: {cur}",
        "- 고칠 곳: 관제소 저장소의 `plugins/apirun/`",
        f"- 다시 돌리기: `{INSTALLER} install --version {ver}`", "",
        "## 점검에서 진 줄", "", "```",
        *(x[:LINE_MAX] for x in bad[:ISSUE_LINES]), "```"])


def _say_green(ver):
    """점검 실패 이슈가 열린 채 새 판이 통과했으면 한 줄을 남긴다. 닫는 것은 사람이다."""
    head = f"{LOG_HEAD} {ver} 은 점검을 통과해 올렸다"
    with contextlib.closing(tracker.connect()) as conn:
        for i in _mine(conn):
            if i["state"] != "done" and not _said(conn, i["id"], head):
                tracker.add_log(conn, i["id"], f"{head}. 더 고칠 것이 없으면 이 이슈를 닫는다.", src=("batch", NAME))
                return


# ---------------------------------------------------------------- 묵은 판 치우기

def _running():
    """이 사용자가 볼 수 있는 프로세스의 (실행 파일의 (장치, inode), 명령줄의 인자)."""
    files, args = set(), set()
    for pid in filter(str.isdigit, os.listdir("/proc")):
        with contextlib.suppress(OSError):
            st = os.stat(f"/proc/{pid}/exe")
            files.add((st.st_dev, st.st_ino))
        with contextlib.suppress(OSError), open(f"/proc/{pid}/cmdline", "rb") as f:
            args.update(f.read().split(b"\0"))
    return files, args


def prune(prev):
    """판마다 100MB 가 넘어 묵은 것을 지운다. 남기는 것은 쓰는 판, `prev`(올렸으면 손으로 되돌릴 앞 판, 졌으면 다음 밤에 다시 잴 그 판), 지금 도는 것이 있는 판이다.
    세션은 판을 적어 두지 않고 서버를 띄울 때마다 `current` 를 다시 푼다(`ar_box.argv`). 그래서 쉬다가 다시 뜨는 세션은 옛 판이 필요 없고,
    살아 있는 것만 본다 — 상자를 띄운 bwrap 의 명령줄과 그 안 서버의 실행 파일이다. 판 꼴이 아닌 이름은 건드리지 않는다."""
    with locked(".lock") as got:          # `apirun-opencode` 의 받기 잠금. 쥔 쪽이 있으면 다음에 한다
        if not got:
            return
        keep = {current(), prev}
        files, args = _running()
        for name in os.listdir(top()):
            d = os.path.join(top(), name)
            if name in keep or not _VER_RE.fullmatch(name) or os.path.islink(d) or not os.path.isdir(d):
                continue
            binary = os.path.join(d, "opencode")
            with contextlib.suppress(OSError):
                st = os.stat(binary)
                if (st.st_dev, st.st_ino) in files or os.fsencode(os.path.realpath(binary)) in args:
                    continue
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "follow" or not _VER_RE.fullmatch(sys.argv[2]):
        sys.exit("ar_follow.py follow <판>")
    follow(sys.argv[2])
