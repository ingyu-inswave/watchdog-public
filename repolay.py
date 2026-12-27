"""repolay — 저장소를 작업자 PC 에 놓는다(이슈 #20676 판 7). `bin/pc repo` 와 저장소 화면의 「놓기」가 이 몸통 하나를 쓴다.

    place(row, key)     폴더를 만들고(부탁 `repo_new`) 기준 브랜치를 보내고(`gather.lead`) 폴더 신뢰를 본다
    begin(row, key)     그 일을 콘솔 밖의 유닛으로 띄운다(`repolay.py go <저장소> <PC>`). 화면은 `look` 으로 읽는다
    look(pc, key)       `run/repo-lay/<PC>-<저장소>.json` 과 도는 프로세스가 있나를 함께 본 답

- **처음 보내기는 저장소 전체라 한 시간까지 간다.** 콘솔은 하루에도 여러 번 다시 뜨니 콘솔 안에서 돌리지 않는다.
- **도는 쪽이 `.lock` 을 쥔다.** 화면은 파일의 글이 아니라 그 잠금으로 도는지 안다: 끝을 못 적고 죽은 것은 `lost` 다. 둘째 누름은 도는 것에 붙는다.
- **있는 폴더는 안 덮는다**(`errand._repo_new`). 이미 저장소면 그대로 쓰고 모자란 커밋만 보낸다. 그래서 도중에 죽었거나 그만두었어도 다시 누르면 잇는다. 저절로 다시 하지는
  않는다 — 같은 까닭으로 한 시간을 또 쓴다.
- 그만두기는 `.stop` 파일이다. 도는 쪽이 1초마다 보고 스스로 그친다. 만든 폴더는 남는다.
- 사람이 할 일(폴더 신뢰)은 여기서 안 한다. 칠 명령(`trust_cmd`)만 준다.
"""
import contextlib
import fcntl
import json
import os
import re
import select
import shlex
import subprocess
import sys
import time

import config
import wdhome

SEND_SEC = 3600                 # 처음 보내기의 시한(`gather.FETCH_SEC`)
RUN_MAX_SEC = SEND_SEC + 1800
START_SEC = 30                  # 유닛이 떠서 잠금을 쥐기까지. 넘기면 못 뜬 것이다
HOLD_SEC = 3                    # 화면이 잠금을 살펴보는 한순간에 져도 다시 해 본다
TRUST_SEC = 40                  # 새 폴더가 거울에 닿기를 기다리는 시간
STEPS = ("make", "send", "trust")
_PC, _KEY = re.compile(r"[a-z0-9][a-z0-9-]{0,23}"), re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,31}")
_PROGRESS = re.compile(r"(remote: )?(Enumerating|Counting|Compressing|Writing|Resolving|Unpacking|Receiving|Updating)[^:]*:\s*(?:(\d+)%)?")
_SENT = re.compile(r"\), ([\d.]+) (bytes|[KMGT]iB)")


class Stuck(Exception):
    """못 놓았다. `how` 는 `refused`(안 했다)·`unsure`(됐는지 모른다)·`send`(못 보냈다)·`base`(기준 브랜치를 못 맞췄다)·`stopped`(그만두었다)·`busy`(이미 돈다)이고 글은 까닭이다."""

    def __init__(self, how, why):
        super().__init__(why)
        self.how, self.why = how, why


# ── 몸통 ────────────────────────────────────────────────────────────────────

def refuses(row, key):
    """놓을 것이 아니면 그 까닭, 놓을 수 있으면 빈 글. 그 PC 에 묻지 않는다."""
    import gather
    if row["ssh"] == "local":
        return "관제소 PC 다 — 놓을 것이 없다"
    if row["jobs"] != "session":
        return "세션을 돌리는 PC 가 아니다(설정 화면 「PC」 카드)"
    if row.get("leaving"):
        return "세션을 정리하는 중인 PC 다 — 정리를 취소한 뒤에 놓는다"
    repo = gather.rows().get(key)
    if not repo or not repo.enabled or not repo.path:
        return f"등록 안 됐거나 꺼진 저장소다 — {key}"
    if repo.home == row["name"]:
        return f"{key} 의 집이라 이미 거기 있어야 한다 — 기준 브랜치를 보낼 다른 자리가 없다"
    return ""


def trust_cmd(ssh, path):
    return f"ssh -t {ssh} {shlex.quote('cd ' + shlex.quote(path) + ' && claude')}"


def _origin(path):
    """이 PC 의 원격 origin 주소에서 자격을 뺀 것. 없으면 빈 글."""
    import consolecopy
    import errand
    p = subprocess.run(["git", "config", "--get", "remote.origin.url"], cwd=path, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=20)
    url = consolecopy.clean_url(p.stdout.strip())
    try:
        errand.TABLE["repo_new"].check({"repo": "x", "origin": url})
    except errand.Refused:
        return ""
    return url


def place(row, key, tell=lambda step, **facts: None, stop=lambda: False):
    """저장소 `key` 를 `row` 의 PC 에 놓는다 → `{"path", "made", "origin", "base", "sec", "trust": 신뢰하나(모르면 None)}`. 못 놓았으면 `Stuck`. `tell` 은 걸음마다, 보내는
    동안에는 1초에 한 번쯤 불린다. 다시 불러도 같은 결과다."""
    import errand
    import farside
    import gather
    name = row["name"]
    if why := refuses(row, key):
        raise Stuck("refused", why)
    repo = gather.rows()[key]
    try:
        tell("make")
        origin = _origin(repo.path)
        got = errand.call(name, "repo_new", {"repo": key, "origin": origin})
        out = {"path": str(got.get("path") or ""), "made": bool(got.get("made")), "origin": bool(origin), "base": repo.base}
        tell("send", **out)
        start = time.monotonic()
        _send(key, name, tell, stop)
        why = gather.lead(key, name, sec=gather.FETCH_SEC)
    except errand.Unsure as e:
        raise Stuck("unsure", e.reason) from None
    except errand.Refused as e:
        raise Stuck("refused", e.reason) from None
    except farside.Trouble as e:
        raise Stuck("send", e.why) from None
    except (OSError, subprocess.SubprocessError) as e:
        raise Stuck("send", f"이 PC 의 git 을 못 불렀다({e.__class__.__name__})") from None
    if why:
        raise Stuck("base", why)
    return {**out, "sec": time.monotonic() - start, "trust": trusted(name, out["path"])}


def trusted(pc, path):
    """그 PC 의 Claude 가 그 폴더를 신뢰하나, 모르면 None."""
    import mirror
    try:
        got = mirror.places(pc)[1]
    except mirror.Unreadable:
        return None
    return None if got is None else path in got


def _send(key, pc, tell, stop):
    """`gather.lead` 가 보낼 것을 먼저 진행을 읽으며 보낸다 — `lead` 는 다 간 것을 보고 그 PC 의 기준 브랜치만 옮긴다. 같은 ref 를 같은 잠금 아래에서 보낸다."""
    import farside
    import gather
    import owner
    repo, joins = gather._repo(key), False
    with contextlib.suppress(farside.Trouble):
        joins = bool(gather.shared(repo))
    if repo.home and not joins:
        with contextlib.suppress(farside.Trouble):      # 못 받으면 마지막으로 받은 것을 보낸다. 까닭은 `lead` 가 말한다
            gather.pull(key, repo.home, repo.base)
    ref = "refs/heads/" + repo.base if joins else gather._base_ref(repo)
    if stop():
        raise Stuck("stopped", "")
    if not (sha := gather._refs(repo.path, ref).get(ref)):
        return
    there = ref if ref.startswith("refs/pc/") else f"refs/pc/{owner.pc_name() or gather.hub_name()}/heads/{repo.base}"
    with gather._lock(f"{key}.{farside._named(pc)}", gather.ONE_SEC, gather.SENDING + "이다"):
        p = subprocess.Popen(["git", *gather.QUIET, "push", "--progress", "--atomic", "--no-verify", "--no-signed", "--no-follow-tags", "--recurse-submodules=no",
                              f"far:{key}", f"+{sha}:{there}"], cwd=repo.path, env={**farside.git_env(pc), "LC_ALL": "C.UTF-8"},
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)
        try:
            err = _watch(p, tell, stop)
        except BaseException:
            gather._end(p)
            raise
    if p.returncode:
        fault = farside.git_fault(pc, err)
        no = next((x for x in err.splitlines() if x.startswith("! [")), "")     # 거절의 까닭은 마지막 줄이 아니라 이 줄에 있다
        raise farside.Failed(f"{pc}: {no}") if no and type(fault) is farside.Failed and fault.code == "failed" else fault


def _watch(p, tell, stop):
    """git 이 말하는 진행을 읽는다 → 진행이 아닌 줄들. 그만두라면 `Stuck`, 시한을 넘기면 `farside.Away`."""
    import farside
    fd, rest, left, until, said = p.stderr.fileno(), b"", [], time.monotonic() + SEND_SEC, 0.0
    now = None
    while True:
        if stop():
            raise Stuck("stopped", "")
        if time.monotonic() > until:
            raise farside.Away(f"{SEND_SEC // 60}분 안에 다 못 보냈다")
        if select.select([fd], [], [], 1)[0]:
            data = os.read(fd, 65536)
            if not data:
                break
            *lines, rest = re.split(rb"[\r\n]", rest + data)
            for raw in lines:
                text = raw.decode("utf-8", "replace").strip()
                if got := progress(text):
                    now = got
                elif text:
                    left.append(text)
        if now and time.monotonic() - said >= 1:
            said = time.monotonic()
            tell("send", **now)
    p.stderr.close()
    p.wait(timeout=30)
    if text := rest.decode("utf-8", "replace").strip():
        left.append(text)
    return "\n".join(left[-40:])


def progress(line):
    """git 의 진행 한 줄 → `{"phase": count|write|unpack, "pct", "sent"}`, 진행이 아니면 None. `pct` 는 보내는 동안에만 있다."""
    m = _PROGRESS.match(line)
    if not m:
        return None
    if m[1]:                                    # 저쪽의 말 — 다 받아서 푸는 중이다
        return {"phase": "unpack", "pct": 100} if m[2] in ("Resolving", "Unpacking", "Updating") else {"phase": "count"}
    if m[2] != "Writing":
        return {"phase": "count"}
    sent = _SENT.search(line)
    return {"phase": "write", "pct": int(m[3] or 0), **({"sent": f"{sent[1]}{sent[2].replace('iB', 'B').replace('bytes', 'B')}"} if sent else {})}


# ── 상태 파일 ───────────────────────────────────────────────────────────────

def _file(pc, key, ext="json"):
    if not _PC.fullmatch(pc) or not _KEY.fullmatch(key):
        raise ValueError("PC 나 저장소의 이름이 아니다")
    return wdhome.path("run", "repo-lay", f"{pc}-{key}.{ext}")


def _write(pc, key, rec):
    path = wdhome.own_in_test(_file(pc, key))
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({**rec, "pc": pc, "repo": key, "tick": time.time()}, f, ensure_ascii=False)
    os.replace(tmp, path)


def _read(pc, key):
    """적어 둔 것, 없거나 못 읽거나 다른 짝의 것(`a-b`+`c` 와 `a`+`b-c` 는 이름이 같다)이면 None."""
    try:
        with open(_file(pc, key), encoding="utf-8") as f:
            got = json.load(f)
        good = (got["pc"], got["repo"]) == (pc, key) and all(type(got[k]) in (int, float) for k in ("at", "tick")) and isinstance(got["state"], str) and got["step"] in ("start", *STEPS)
        return got if good else None
    except (OSError, ValueError, LookupError, TypeError):
        return None


def _hold(pc, key, sec=HOLD_SEC):
    """도는 표시를 쥔다 → 파일, 다른 것이 돌고 있으면 None."""
    path = wdhome.own_in_test(_file(pc, key, "lock"))
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    f, until = open(path, "a"), time.monotonic() + sec
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except BlockingIOError:
            if time.monotonic() >= until:
                f.close()
                return None
            time.sleep(0.1)


def running(pc, key):
    """놓는 프로세스가 도나."""
    try:
        with open(_file(pc, key, "lock")) as f:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return False


def look(pc, key, ssh=None):
    """→ 마지막으로 놓은 일의 기록에 `state` 를 다시 매긴 것, 한 적이 없으면 None. `state` 는 `run`·`lost`(끝을 못 적고 사라졌다)·`failed`·`stopped`·`done` 이다. `ssh` 를 주면
    같은 이름으로 다시 등록한 다른 PC 의 기록은 안 읽는다."""
    got = _read(pc, key)
    if got is None or ssh is not None and got.get("ssh") != ssh:
        return None
    if got["state"] == "run" and not running(pc, key) and not (got["step"] == "start" and time.time() - got["at"] < START_SEC):
        got = _read(pc, key) or got                 # 잠금을 살핀 사이에 끝을 적었을 수 있다
        if got["state"] == "run":
            got["state"] = "lost"
    return got


def stop(pc, key):
    """도는 것에 그만두라고 한다 → 돌고 있었나."""
    if (look(pc, key) or {}).get("state") != "run":
        return False
    with open(wdhome.own_in_test(_file(pc, key, "stop")), "w"):
        pass
    return True


# ── 띄우기 ──────────────────────────────────────────────────────────────────

def begin(row, key):
    """유닛으로 띄운다 → 못 띄운 까닭, 띄웠거나 이미 돌고 있으면 빈 글."""
    pc = row["name"]
    if why := refuses(row, key):
        return why
    if (look(pc, key, row["ssh"]) or {}).get("state") == "run":
        return ""
    _fresh(row, key)
    if why := _spawn(pc, key):
        _write(pc, key, {**(_read(pc, key) or {}), "state": "failed", "how": "refused", "why": why})
    return why


def _fresh(row, key):
    with contextlib.suppress(FileNotFoundError):
        os.unlink(wdhome.own_in_test(_file(row["name"], key, "stop")))
    _write(row["name"], key, {"ssh": row["ssh"], "at": time.time(), "state": "run", "step": "start"})


def _spawn(pc, key):
    import claude_run
    import consolecopy as cc
    child = [sys.executable, os.path.abspath(__file__), "go", key, pc]
    if not claude_run.systemd_user_ok():
        import merge_queue
        return "" if merge_queue._spawn_detached(config.WD_DIR, child, log_path=_file(pc, key, "log"), who="repolay.begin") else "보내는 프로세스를 못 띄웠다"
    argv = ["systemd-run", "--user", "--quiet", "--collect", f"--property=RuntimeMaxSec={RUN_MAX_SEC}", "--property=Nice=10",
            *(f"--setenv={k}" for k in sorted(os.environ) if (k.startswith(cc._ENV_PREFIX) or k in cc._ENV_MORE) and not k.endswith(cc._ENV_NOT)),
            f"--working-directory={config.WD_DIR}", "--", *child]
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return f"보내는 유닛을 못 띄웠다({e.__class__.__name__})"
    return "" if p.returncode == 0 else f"보내는 유닛을 못 띄웠다({(p.stderr or p.stdout or '').strip()[:150] or p.returncode})"


def run(row, key, hear=lambda step, **facts: None):
    """잠금을 쥐고 놓는다 → `place` 의 답. 걸음과 끝을 상태 파일에 적어 화면이 누가 놓든 같은 것을 본다. 이미 돌고 있으면 `Stuck("busy")`."""
    pc = row["name"]
    if (held := _hold(pc, key)) is None:
        raise Stuck("busy", "이미 놓는 중이다")
    with held:
        old = _read(pc, key) or {}
        if old.get("state") != "run" or old.get("step") != "start" or old.get("ssh") != row["ssh"]:
            _fresh(row, key)
        rec = {"ssh": row["ssh"], "at": (_read(pc, key) or {}).get("at") or time.time(), "state": "run", "step": "make"}
        flag = wdhome.own_in_test(_file(pc, key, "stop"))

        def tell(step, **facts):
            rec.update(facts, step=step)
            _write(pc, key, rec)
            hear(step, **facts)
        try:
            got = place(row, key, tell, lambda: os.path.exists(flag))
        except Stuck as e:
            rec.update(state="stopped" if e.how == "stopped" else "failed", how=e.how, why=e.why)
            raise
        except BaseException as e:
            rec.update(state="failed", how="broken", why=f"놓다가 멈췄다({e.__class__.__name__})")
            raise
        else:
            rec.update({k: got[k] for k in ("path", "sec", "trust")}, step="trust", state="done", pct=100)
            return got
        finally:
            _write(pc, key, rec)
            with contextlib.suppress(FileNotFoundError):
                os.unlink(flag)


# ── 유닛 ────────────────────────────────────────────────────────────────────

def _go(key, pc):
    import pcready
    import tracker
    with contextlib.closing(tracker.connect_ro()) as conn:
        import pcs
        row = pcs.get(conn, pc)
        label = _label(conn, key)
    if row is None:
        sys.exit(f"그런 PC 가 없다 — {pc}")
    try:
        got = run(row, key)
    except Stuck as e:
        if e.how not in ("busy", "stopped"):
            _tell_end(pc, key, f"{pc} 에 {label} 저장소를 못 놓았다", e.why)
        return 0 if e.how in ("busy", "stopped") else 1
    except Exception:
        _tell_end(pc, key, f"{pc} 에 {label} 저장소를 못 놓았다", "놓다가 멈췄다. 저장소 화면에서 다시 놓는다")
        raise
    until = time.monotonic() + TRUST_SEC                # 새 폴더가 거울에 닿아야 신뢰를 안다
    while not _seen(pc, got["path"]) and time.monotonic() < until:
        time.sleep(2)
    with contextlib.suppress(Exception):                # 갖출 것의 기록이 이 저장소를 알게 — 못 보면 5분 점검이 본다
        pcready.refresh(pc)
    trust = trusted(pc, got["path"])
    _tell_end(pc, key, f"{pc} 에 {label} 저장소를 놓았다", "이 저장소의 이슈가 거기서도 뜬다" if trust else "폴더 신뢰는 아직 모른다. 저장소 화면에서 확인한다" if trust is None
              else "한 번 할 일이 남았다. 그 PC 의 그 폴더에서 claude 를 켜고 폴더 신뢰를 고른다")
    return 0


def _seen(pc, path):
    import mirror
    with contextlib.suppress(mirror.Unreadable):
        return path in (mirror.places(pc)[0] or ())
    return False


def _label(conn, key):
    import repos
    return repos.display_names([(row, repos.declared_label(er)) for row, er in repos.pairs(conn)]).get(key, key)


def _tell_end(pc, key, title, body):
    import notify
    notify.emit("other", title, body=body[:300], url=f"{config.OPS_SVC_BASE}/repos#repo-{key}", lane="result", about="", gist=body, dedup=f"repo-lay:{pc}:{key}:{int((_read(pc, key) or {}).get('at') or 0)}")


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "go":
        sys.exit("go <저장소> <PC>")
    import owner
    owner.require("저장소 놓기")
    sys.exit(_go(sys.argv[2], sys.argv[3]))
