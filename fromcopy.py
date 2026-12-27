"""사본으로 관제소를 켜기(이슈 #20676 판 8, 설계서 11.5절) — 관제소 PC 가 죽었을 때 사본 PC 에서 친다.

    bin/console-move --from-copy [--copy <사본 폴더>] [--at <DB 벌>]    # 끊겼으면 같은 명령이 이어서 한다
                                 [--dead <PC>]                         # 관제소의 주소를 모를 때: 그 PC 가 꺼진 것을 사람이 봤다
    bin/console-move --undo                                            # 발사를 풀기 앞이면 그만두고 작업자로 남는다
    bin/console-move --go                                              # 안 닿는 작업자를 더 안 기다리고 푼다

차례: 사본을 검사한다(여기까지는 아무것도 안 쓴다) → 코드, 저장소, 자료를 놓는다 → 발사를 멈춘 채 앉는다(`seat`: 관점, 번호 건너뛰기) → 콘솔을 켠다 →
작업자의 산 세션을 이슈에 되묶는다 → 돌다 끊긴 머지를 git 과 견준다 → 멈춤을 푼다. 장부는 `move/copy.json` 이고 화면의 「구성」 줄이 읽는다.

- **앉기 바로 앞마다 옛 관제소가 정말 답하지 않나 묻는다**(`_dead`). 자료를 놓는 동안에도, 끊긴 명령을 며칠 뒤 이을 때도 그 PC 는 돌아와 있을 수 있다.
  앉은 뒤에는 제 콘솔이 답하니 묻지 않는다.
- 그만두면 이 PC 의 번호를 앉기 앞의 것으로 되돌린다. 큰 번호를 남기면 살아 있는 옛 관제소가 그것을 듣고 물러난다(`ownerask`).
- 죽은 관제소 PC 는 안 기다린다. 다른 작업자는 이름을 대며 기다린다 — 거기서 도는 세션을 모른 채 풀면 한 이슈에 세션이 둘 뜬다.
- `--go` 로 안 기다린 작업자의 세션은 그 PC 의 새 목록이 온 뒤 5분 점검이 한 번 묶는다(`late`). 장부의 `passed` 가 비면 끝이다.
- 작업자의 ssh 대상이 죽은 PC 의 `~/.ssh/config` 에만 있던 별칭이면 사본 요약에 적힌 주소와 사용자로 고친다(`_aim`). 포트나 프록시가 있으면 말만 한다.
- 걸음은 배포 사본의 코드로 새 프로세스가 한다(`--step`). 사이트 설정은 프로세스마다 한 번 읽힌다.
- 비밀값은 파일로만 옮긴다. 장부와 글에는 이름만 적는다."""
import argparse
import contextlib
import fcntl
import json
import os
import pwd
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

import consolecopy_restore as cr
import copywatch
import deploymark
import front
import hold
import homefiles
import owner
import seat
import sitecfg
import wdhome

HOLD_WHY = "사본으로 켠 관제소가 세션과 머지를 맞춰 보는 중"
POLL_SEC = 5
SPARE_BYTES = 2 << 30       # 놓을 것 말고 남겨 둘 자리 — `console_move` 의 재 보기와 같다
_sleep = time.sleep
STEPS = ("start", "sessions", "merges", "go")
Refused = cr.Refused


# ── 장부 ────────────────────────────────────────────────────────────────────

def _at(*parts):
    return wdhome.own_in_test(wdhome.path("move", *parts))


def _load():
    """끊긴 것까지의 장부, 없으면 None. 있는데 못 읽으면 `Refused`."""
    raw = seat._bytes(_at("copy.json"))
    if raw is None:
        return None
    try:
        got = json.loads(raw)
        if isinstance(got["steps"], list):
            return got
    except (ValueError, LookupError, TypeError):
        pass
    raise Refused(f"{_at('copy.json')} 를 못 읽는다. 무엇인지 보고 옮긴 뒤 다시 한다")


def _save(book):
    seat._put(_at("copy.json"), json.dumps(book, ensure_ascii=False, indent=1).encode())


def _did(book, name):
    return any(s["name"] == name for s in book["steps"])


def _mark(book, name):
    book["steps"].append({"name": name, "done_at": time.time()})
    _save(book)


@contextlib.contextmanager
def _alone():
    fd = os.open(seat._folder(_at()) + "/copy.lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("앞에 친 명령이 아직 돈다") from None
        yield
    finally:
        os.close(fd)


# ── 다른 프로세스 ───────────────────────────────────────────────────────────

def call(code, words, ask):
    """시험이 가는 이음매. `code` 의 프로그램 하나 → 답 사전. 못 했으면 `Refused`."""
    p = subprocess.run([sys.executable, *words], cwd=code, input=json.dumps(ask), capture_output=True, text=True, timeout=1800)
    try:
        got = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Refused(f"{' '.join(words)} 이 답 없이 끝났다(rc={p.returncode}) — {(p.stderr.strip().splitlines() or [''])[-1][:300]}") from None
    if not got.get("ok"):
        raise Refused(f"{' '.join(words)}: {got.get('why')}")
    return got


def _seat(book, verb, **ask):
    return call(book["code"], ["seat.py", verb], ask)


def alive(root):
    """관제소가 답하는 자리, 없으면 빈 글. 두드릴 주소가 없으면 None — 다리의 소켓만으로는 관제소가 죽었는지 다리가 끊겼는지 모른다."""
    doors = copywatch.doors(copywatch.site(root))
    return next((f"{d[1]}" for d in doors if copywatch.answers(d)), "" if any(d[0] == "tcp" for d in doors) else None)


def _dead(root, old, said, again):
    """옛 관제소가 꺼졌나. 아니거나 모르면 `Refused`. `said` 는 사람이 `--dead` 로 댄 이름이고 `again` 은 그것을 붙일 명령이다."""
    if said and said != old:
        raise Refused(f"--dead 의 이름이 다르다 — 앞의 관제소는 {old} 다")
    where = alive(root)
    if where:
        raise Refused(f"관제소가 {where} 에서 답한다 — 사본으로 켜면 관제소가 둘이 된다. 옮기려면 그 PC 에서 bin/console-move 를 친다")
    if where is None and not said:
        raise Refused(f"사본에 관제소의 주소가 없어 {old} 의 관제소가 꺼졌는지 못 봤다. 꺼진 것을 봤으면 이렇게 친다: {again} --dead {old}")


def _sat():
    """이 PC 가 관제소인가. 주인 파일이 없는 PC 는 아니다."""
    return owner.state().here and os.path.lexists(owner.path())


# ── 그만두기 ────────────────────────────────────────────────────────────────

def _drop():
    """앉기 앞까지 놓은 것과 장부를 걷고 멈춤을 푼다. 장부가 맨 뒤라 끊겨도 다시 하면 된다. 배포 사본과 저장소는 남긴다."""
    hold.lift()
    for n in ("in", "db"):
        shutil.rmtree(_at(n), ignore_errors=True)
    for n in ("copy-go", "copy.json"):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(_at(n))


def _heard():
    """새 번호를 들은 다른 PC 들."""
    out = []
    for n in seat._hub_runs():
        if re.fullmatch(r"link-.+\.json", n) and n != "link-loopback.json" and copywatch._json(wdhome.path("run", n)).get("met"):
            out.append(n[5:-5])
    return out


def give_up():
    """끝나지 않은 사본 켜기를 그만둔다 → 그런 것이 있었나. 발사를 풀기 시작했거나 다른 PC 가 새 번호를 들었으면 `Refused`."""
    book = _load()
    if not book or book.get("end"):
        return False
    ahead = "앞으로만 마칠 수 있다: bin/console-move --from-copy"
    with _alone():
        sit = seat._book("sit")
        if _did(book, "go") or (sit or {}).get("going") or not sit and _sat():
            raise Refused(f"벌써 발사를 풀기 시작했다. {ahead}")
        if sit and (far := _heard()):
            raise Refused(f"{', '.join(far)} 이 벌써 번호 {book['gen']} 의 관제소를 따른다. 지금 그만두면 옛 관제소가 스스로 물러나 관제소가 하나도 없다. {ahead}. 그 뒤 --back 으로 되가져온다")
        if sit:
            book.pop("ready", None)             # 되돌리면 받은 자리가 비니, 끊긴 뒤 다시 켜면 처음부터 놓는다
            _save(book)
            _seat(book, "rise", gen=book["gen"] + 1, unsaid=True)
        _drop()
    return True


# ── 검사 ────────────────────────────────────────────────────────────────────

def _db_dir(copy, at):
    return copy.at("db", "keep", at) if at else copy.at("db", "cur")


def _weigh(*tops):
    """파일이나 폴더들의 바이트. 없는 것은 0 이다."""
    size = 0
    for top in tops:
        for d, _dirs, files in os.walk(top) if os.path.isdir(top) else [(os.path.dirname(top), [], [os.path.basename(top)])]:
            for n in files:
                with contextlib.suppress(OSError):
                    size += os.lstat(os.path.join(d, n)).st_size
    return size


def _need(copy, at, binds):
    """이 PC 에 놓을 바이트. DB 는 받은 것, 관점을 뒤집을 것, 그때의 WAL 로 세 벌이고 없던 저장소는 객체와 펼친 파일이다. 여기 있는 저장소는 ref 만 받아 안 센다."""
    me = os.path.expanduser("~")
    size = 3 * _weigh(*(os.path.join(_db_dir(copy, at), n) for n in {"tracker.db", *copy.paths("dbs")})) + _weigh(*(copy.at("state", n) for n in copy.paths("trees")))
    for key, g in copy.repos.items():
        if not os.path.lexists(os.path.join(_repo_place(copy, key, binds, me), ".git")):
            size += _weigh(g)
            with contextlib.suppress(Refused):          # 깨진 저장소는 놓을 때 말하고 지나간다
                if base := _base(copy, key):
                    rows = (ln.split(None, 4) for ln in cr.git(g, "ls-tree", "-r", "-l", base)[1].splitlines())
                    size += sum(int(r[3]) for r in rows if r[3].isdigit())
    return size


def _free(path):
    """`path` 가 설 디스크에 빈 바이트. 시험이 가는 이음매."""
    while not os.path.isdir(path):
        path = os.path.dirname(path)
    return shutil.disk_usage(path).free


def checked(copy, at):
    """사본이 온전하고 놓을 자리가 있나 → `{"old", "new", "ssh_old", "minutes", "copy_at", "binds"}`. 모자라면 모두 대며 `Refused`. 아무것도 안 쓴다."""
    m, bad = copy.m, list(copy.gaps)
    if at and at not in copy.keeps():
        raise Refused(f"그런 벌이 없다: {at}. 있는 것: {', '.join(copy.keeps()) or '없음'}")
    dbs, d = copy.paths("dbs"), _db_dir(copy, at)
    for n in sorted({"tracker.db", *dbs}):
        path = os.path.join(d, n)
        if not os.path.isfile(path):
            bad.append(f"DB {n} 이 없다")
        elif why := cr.check_db(path):
            bad.append(f"DB {n} 이 깨졌다({why}) — `--at <벌>` 로 다른 벌을 쓴다: {', '.join(copy.keeps()) or '벌이 없다'}")
    bad += [f"상태 {n} 이 없다" for n in sorted(copy.paths("trees")) if not os.path.isdir(copy.at("state", n))]
    for n in ("token", "site.toml", "pc-ssh-key", "tls.crt", "tls.key"):
        if not (os.path.isfile(copy.at("secrets", n)) and os.path.getsize(copy.at("secrets", n))):
            bad.append(f"비밀값 {n} 이 없다")
    try:
        cr.code_at(copy)
    except Refused as e:
        bad.append(str(e))
    if bad:
        raise Refused("이 사본으로는 못 켠다. 아무것도 안 바꿨다:\n  " + "\n  ".join(bad))
    path = os.path.join(d, "tracker.db")
    with contextlib.closing(sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)) as c:
        rows = {name: (ssh, jobs) for name, ssh, jobs in c.execute("SELECT name, ssh, jobs FROM pc")}
        got = c.execute("SELECT value FROM setting WHERE key='copy.pc'").fetchone()
        old, new = next((n for n, r in rows.items() if r[0] == "local"), ""), m.get("copy_pc") or (got[0] if got else "")
        binds = dict(c.execute("SELECT repo_key, local_path FROM executor_repo WHERE executor_id=? AND local_path<>''", (f"pc:{new}",)))
    if not old or new not in rows or new == old:
        raise Refused(f"사본의 PC 표로는 어느 PC 에서 켜는지 모른다(관제소 {old or '없음'}, 사본 PC {new or '없음'})")
    need, free = _need(copy, at, binds) + SPARE_BYTES, min(_free(wdhome.root()), _free(os.path.expanduser("~")))
    if free < need:
        raise Refused(f"이 PC 의 디스크가 모자란다. 아무것도 안 바꿨다: {free / (1 << 30):.1f}GB 비었고 {need / (1 << 30):.1f}GB 가 든다(여유 {SPARE_BYTES >> 30}GB 를 더한 것)")
    when = min([os.path.getmtime(path), *([m["at"]] if isinstance(m.get("at"), (int, float)) and not at else [])])
    if at:
        when = min(when, time.mktime(time.strptime(at, "%Y%m%d-%H%M%S")))
    user = os.path.basename((copy.home or "").rstrip("/")) or pwd.getpwuid(os.getuid()).pw_name
    return {"old": old, "new": new, "copy_at": when, "minutes": max(0, int((time.time() - when) // 60) + 1), "binds": binds,
            "ssh_old": m.get("reach") or f"{user}@{m.get('host') or old}"}


# ── 놓기 ────────────────────────────────────────────────────────────────────

def local_values(root, m):
    """이 PC 만의 사이트 값 → `(값, 할 말들)`. 죽은 PC 의 주소가 여기 없으면 이 PC 안에 묶고 직접 주소는 그 주소로 남긴다: 그 PC 가 돌아와 앞문이 된다."""
    conf, notes, out = copywatch.site(root), [], {}
    c = conf.get("console") or {}
    bind, port = str(c.get("bind") or ""), c.get("port") or 8097
    ahead = re.fullmatch(r"https://(\[[^\]]+\]|[^:/]+)(?::\d+)?", str(c.get("redirect") or ""))
    direct = ahead[1].strip("[]") if ahead else bind
    if direct and direct not in ("127.0.0.1", "::1", "localhost", "0.0.0.0", "::"):
        if front.here(direct):
            out["console"] = {"bind": direct, "redirect": None}
        else:
            host = f"[{direct}]" if ":" in direct else direct
            out["console"] = {"bind": "127.0.0.1", "redirect": c.get("redirect") or f"https://{host}:{port}"}
            notes.append(f"직접 주소 {direct} 는 이 PC 에 없다. 도메인 주소로 열거나 이 PC 에서 https://127.0.0.1:{port} 로 연다")
    if c.get("python") and not os.path.isfile(os.path.expanduser(str(c["python"]))):
        out.setdefault("console", {})["python"] = sys.executable
        notes.append(f"콘솔의 파이썬 {c['python']} 이 이 PC 에 없어 {sys.executable} 로 켠다")
    if res := (conf.get("pc") or {}).get("resources"):
        out["pc"] = {"resources": res}
    if push := (conf.get("plugins") or {}).get("webpush"):
        name = re.sub(r"[^A-Za-z0-9-]", "", str(m.get("host") or "")) or "host"
        out["plugins"] = {"webpush": {"device_prefix": push.get("device_prefix") or ("wd-" + name)[:30]}}
    return out, notes


def _lay(book, src, to, mark=None):
    """코드 폴더 하나를 `to` 에. 있던 것은 옆으로 옮긴다. 끝난 것은 장부에 적어 다시 안 한다."""
    if to in book["laid"]:
        return
    seat._home(os.path.relpath(to, os.path.expanduser("~")))          # 시험의 막이
    new = f"{to}.new-{book['gen']}"
    shutil.rmtree(new, ignore_errors=True)
    os.makedirs(os.path.dirname(to), exist_ok=True)
    shutil.copytree(src, new, symlinks=True)
    if mark:
        with open(os.path.join(new, deploymark.FILE), "w", encoding="utf-8") as f:
            json.dump(mark, f)
    if os.path.lexists(to):
        seat._aside(to, f"{to}.was-{book['gen']}")
        book["notes"].append(f"있던 {to} 는 {to}.was-{book['gen']} 로 옮겼다")
    os.rename(new, to)
    book["laid"].append(to)
    _save(book)


def _refs(gitdir, repo, old, new):
    """사본의 ref 를 받는다. 죽은 PC 의 브랜치는 `refs/pc/<그 PC>/` 아래로 가고, 이 PC 의 브랜치는 안 건드린다."""
    cr.git(repo, "fetch", "-q", "--no-tags", "--no-write-fetch-head", gitdir, f"+refs/heads/*:refs/pc/{old}/heads/*", f"+refs/handoff/*:refs/pc/{old}/handoff/*",
           "+refs/wip/*:refs/wip/*", "+refs/pc/*:refs/pc/*", f"^refs/wip/{new}/*", f"^refs/pc/{new}/*")
    cr.git(repo, "fetch", "-q", "--no-tags", "--no-write-fetch-head", gitdir, "refs/handoff/*:refs/handoff/*", ok=(0, 1))       # 여기 것이 앞서면 그대로 둔다


def _repo_place(copy, key, binds, me):
    return os.path.expanduser(binds.get(key) or cr.place(copy, me, copy.repo(key).get("path") or os.path.join("git", key)))


def _base(copy, key):
    """새로 복제할 때 펼칠 브랜치, 하나도 없으면 None."""
    have = cr.branches(copy.repos[key])
    return next((b for b in (copy.repo(key).get("base"), "main", "master", "develop", *have) if b in have), None)


def _repos(book, copy):
    me = os.path.expanduser("~")
    for key, g in copy.repos.items():
        info = copy.repo(key)
        to = _repo_place(copy, key, book["binds"], me)
        try:
            if not os.path.lexists(os.path.join(to, ".git")):
                cr.need_empty(to)
                base = _base(copy, key)
                if base is None:
                    raise Refused("브랜치가 하나도 없다")
                cr.grow(cr.Row(key, g, "", "", base, None, None, 0, None), to, info.get("url") or "")
                _refs(g, to, book["from"], book["to"])
                for b in cr.branches(g):
                    if b != base:
                        cr.git(to, "update-ref", "-d", f"refs/heads/{b}")
            else:
                _refs(g, to, book["from"], book["to"])
        except (Refused, OSError) as e:
            book["notes"].append(f"저장소 {key} 를 못 놓았다 — {e}")


def _fill(copy, at, dirs):
    """사본에서 `seat` 이 받을 꼴을 짓는다 → 할 말들."""
    notes, me = [], os.path.expanduser("~")
    for n in copy.paths("dbs"):
        seat._put(os.path.join(dirs["home"], n), b"")
        shutil.copyfile(os.path.join(_db_dir(copy, at), n), os.path.join(dirs["home"], n))
    for n, p in copy.paths("trees").items():
        if not os.path.isabs(p):
            shutil.copytree(copy.at("state", n), os.path.normpath(os.path.join(dirs["home"], p)), symlinks=True, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns(cr.PARTIAL))
    for n, p in copy.paths("secrets").items():
        data = seat._bytes(copy.at("secrets", n))
        if n == "site.local.toml" or data is None:
            continue                            # 이 PC 만의 값은 새로 짓는다(`local_values`)
        if not os.path.isabs(p):
            to = cr.place(copy, dirs["home"], os.path.join(copy.home or "/", p)) if copy.home else os.path.join(dirs["home"], p)
        elif copy.home and p.startswith(copy.home.rstrip("/") + "/"):
            rel = os.path.relpath(p, copy.home)
            to = os.path.join(dirs["out"], rel)
            if n == "known_hosts":
                had = seat._bytes(os.path.join(me, rel)) or b""
                data = had + (b"\n" if had and not had.endswith(b"\n") else b"") + b"".join(ln + b"\n" for ln in data.splitlines() if ln not in had.splitlines())
        else:
            notes.append(f"비밀값 {n} 의 자리({p})가 홈 밖이라 안 놓았다")
            continue
        seat._put(to, data)
    for n in os.listdir(dirs["home"]):          # 사본에서 세운 자리의 사본이면 섞여 있다
        if n in seat.NEVER or homefiles.side_of(n, homefiles.SIDES) in ("pc", "pc>mirror", "home>mirror"):
            p = os.path.join(dirs["home"], n)
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
    return notes


def _ssh(target):
    """이 PC 의 `ssh -G` 가 푼 설정 `{키: 값}`. 접속하지 않는다. 못 풀면 빈 사전. 시험이 가는 이음매."""
    try:
        p = subprocess.run(["ssh", "-G", "--", target], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return {}
    conf = {}
    for k, _, v in (ln.partition(" ") for ln in (p.stdout.splitlines() if p.returncode == 0 else ())):
        conf.setdefault(k, v)
    return conf


ODD = {"proxy": "다른 PC 를 거쳐(ProxyJump, ProxyCommand) 닿는다", "hostkeyalias": "호스트 키를 다른 이름(HostKeyAlias)으로 찾는다"}


def _target(name, target, was, old):
    """작업자의 ssh 대상을 여기서 쓸 것으로 → `(대상, 할 말)`. `was` 는 죽은 관제소 PC `old` 에서 풀린 뜻이다(`consolecopy.ways`). 주소와 사용자로 못 옮기는 것은 말만 한다."""
    import pcs                  # 함수 안 — 검사에서 거절될 때는 안 싣는다
    here, bare = _ssh(target), target.rpartition("@")[2].lower()
    at, odd = here.get("hostname") or bare, was.get("odd") or ""
    if (at, here.get("user"), here.get("port", "22")) == (was["host"], was["user"], was["port"]) and odd in ("", cr.ssh_odd(here)):
        return target, ""
    new, head = f"{was['user']}@{was['host']}", f"작업자 {name} 의 ssh 대상 {target} 은 {old} 에서 "
    why = (ODD.get(odd, odd) if odd else f"포트 {was['port']} 로 닿는다" if was["port"] != "22" else f"{new} 인데 여기서는 {at} 로 풀린다" if at not in (bare, was["host"])
           else "" if pcs._SSH_RE.fullmatch(new) else f"{new} 로 풀려 대상으로 못 적는다")
    if why:
        return target, f"{head}{why}. 못 닿으면 이 PC 의 ~/.ssh/config 에 {target.rpartition('@')[2]} 을 같은 뜻으로 적는다"
    return new, f"{head}{new} 로 풀렸다. 여기서는 달라 등록을 {new} 로 고쳤다"


def _aim(db, m, old, new):
    """받은 DB 의 작업자 행이 이 PC 에서도 같은 PC 를 가리키게 한다 → 할 말들. 두 관제소의 행은 관점을 뒤집을 때 바뀐다."""
    notes, said = [], m.get("ssh") if isinstance(m.get("ssh"), dict) else {}
    with contextlib.closing(sqlite3.connect(db)) as c, c:
        for name, target in c.execute("SELECT name, ssh FROM pc WHERE ssh<>'local' AND name NOT IN (?, ?)", (old, new)).fetchall():
            was = said.get(name)
            if not isinstance(was, dict) or not all(isinstance(was.get(k), str) and was[k] for k in ("host", "user", "port")):
                continue
            to, note = _target(name, target, was, old)
            if to != target:
                c.execute("UPDATE pc SET ssh=? WHERE name=?", (to, name))
            notes += [note] if note else []
    return notes


def unit_texts(code, site_path):
    """`code` 의 템플릿으로 지은 유닛의 글. 시험이 가는 이음매."""
    p = subprocess.run([sys.executable, "-c", "import json, seat; print(json.dumps(seat.unit_texts()))"], cwd=code, capture_output=True, text=True, timeout=120,
                       env={**os.environ, "WATCHDOG_SITE": site_path})
    if p.returncode:
        raise Refused(f"유닛을 못 지었다 — {(p.stderr.strip().splitlines() or ['까닭 모름'])[-1][:300]}")
    return json.loads(p.stdout.strip().splitlines()[-1])


def _prepare(book, copy, tree):
    """앉기 앞까지. 끊기면 처음부터 다시 한다 — 여기까지는 이 PC 의 관제소 자리를 안 건드린다."""
    conf, me = copywatch.site(copy.root), os.path.expanduser("~")
    deploy = os.path.abspath(os.path.expanduser(str((conf.get("paths") or {}).get("deploy_dir") or os.path.join(me, "watchdog"))))
    _lay(book, tree, deploy, {"sha": copy.m["code"], "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "dirty": False})
    book["code"] = deploy
    for n, p in copy.paths("trees").items():
        if os.path.isabs(p):
            _lay(book, copy.at("state", n), cr.place(copy, me, p))
    _repos(book, copy)
    shutil.rmtree(_at("in"), ignore_errors=True)
    dirs = _seat(book, "stage")
    book["notes"] += _fill(copy, book["at_keep"], dirs)
    for n in (aims := _aim(os.path.join(dirs["home"], "tracker.db"), copy.m, book["from"], book["to"])):
        _say(f"  {n}")                      # 못 닿는 작업자를 기다리기 앞에 보여야 한다
    book["notes"] += aims
    local, said = local_values(copy.root, copy.m)
    book["notes"] += said
    with tempfile.TemporaryDirectory(dir=_at()) as tmp:
        path = os.path.join(tmp, "site.toml")
        shutil.copyfile(copy.at("secrets", "site.toml"), path)
        sitecfg.write_local(local, path)
        texts = unit_texts(deploy, path)
    for n, text in texts.items():
        seat._put(os.path.join(dirs["units"], n), text.encode(), 0o644)
    was = copy.m.get("units")
    if not isinstance(was, dict):
        was = {n: {"enabled": True} for n in homefiles.UNITS if n.endswith(".timer")}
        book["notes"].append("사본이 어느 타이머가 켜져 있었는지 몰라 핵심의 타이머를 모두 켠다")
    if gone := sorted(n for n, u in was.items() if u.get("enabled") and n not in texts):
        book["notes"].append(f"이 코드에 없는 유닛은 안 켠다: {', '.join(gone)}")
    book["ask"] = {"gen": book["gen"], "owner": (copy.m.get("owner") or {}).get("name") or copy.m.get("host") or book["from"], "alone": True, "skip": book["minutes"], "local": local,
                   "turn": {"old": book["from"], "new": book["to"], "ssh_old": book["ssh_old"], "sessions": True}, "on": sorted(n for n, u in was.items() if u.get("enabled") and n in texts)}
    book["ready"] = True
    _save(book)


# ── 배포 사본의 코드로 도는 걸음 ────────────────────────────────────────────

def step_sessions(ask):
    """닿는 작업자와 이 PC 의 산 세션을 이슈에 되묶는다 → `{"waiting": [{"pc", "why"}], "tied": [글], "loose": [글]}`. 여러 번 불러도 한 번이다."""
    import hubturn
    import mirror
    import pcs
    import sessguard
    import tracker
    waiting, tied, loose = [], [], []
    with contextlib.closing(tracker.connect()) as conn:
        far = [r["name"] for r in pcs.rows(conn) if r["ssh"] != "local" and r["jobs"] == "session" and r["name"] != ask["dead"]]
        for pc in ["", *far]:
            if pc:
                got = mirror.live(pc)
                rows = got.rows
                if rows is None or got.lost or got.age is None or got.age > time.time() - ask["since"]:
                    waiting.append({"pc": pc, "why": "다리가 끊겨 있다" if rows is not None and got.lost else "산 세션의 목록이 아직 안 왔다"})
                    continue
            else:
                try:
                    rows = [{**sessguard._cells(r), "name": r.get("name") or ""} for r in sessguard.registry_rows() if not r.get("pc")]
                except sessguard.RegistryError as e:
                    raise Refused(f"이 PC 의 산 세션을 못 읽었다 — {e}") from None
            done, left = hubturn.adopt(conn, pc, rows)
            tied += [f"#{r['issue']} {pc or ask['here']} {r['bg']}" for r in done]
            loose += [f"{pc or ask['here']} {r['name'] or r['bg'] or r['sid']}: {r['why']}" for r in left]
    return {"waiting": waiting, "tied": tied, "loose": loose}


def late(conn):
    """5분 점검이 부른다(`pclink.tend`). 안 기다리고 켠 작업자의 새 목록이 왔으면 거기 산 세션을 이슈에 묶고 장부에서 뺀다. 등록에서 지운 PC 는 그냥 뺀다."""
    import hubturn
    import mirror
    import pcs
    book = _load()
    if not book or book.get("end") != "done" or not book.get("passed"):
        return
    left = []
    for pc in book["passed"]:
        if pcs.get(conn, pc) is None:
            continue
        got = mirror.live(pc)
        if got.rows is None or got.lost or got.age is None or got.age > time.time() - book["since"]:
            left.append(pc)
            continue
        done, loose = hubturn.adopt(conn, pc, got.rows, before=book["since"] - 1)
        for text in [f"#{r['issue']} {pc} {r['bg']} 을 묶었다" for r in done] + [f"{pc} {r['name'] or r['bg'] or r['sid']} 을 못 묶었다: {r['why']}" for r in loose]:
            print(f"[사본으로 켜기] 안 기다린 PC 의 세션 {text}", file=sys.stderr, flush=True)
    if left != book["passed"]:
        _save({**book, "passed": left})


def step_merges(_ask):
    """이 PC 가 집인 저장소의 「도는 중」 머지를 git 과 견준다 → `{"landed": [번호], "back": [번호], "unknown": [글], "away": [글]}`. 머지를 다시 돌리지 않는다."""
    import config
    import merge_worker as mw
    import tracker
    out = {"landed": [], "back": [], "unknown": [], "away": []}
    with contextlib.closing(tracker.connect()) as conn:
        homes = dict(conn.execute("SELECT key, home FROM repo"))
        rows = [dict(r) for r in conn.execute("SELECT * FROM merge_request WHERE state='running' ORDER BY id")]
        for key in sorted({mw._repo_key(r) for r in rows}):
            mine = [r for r in rows if mw._repo_key(r) == key]
            if homes.get(key):
                out["away"] += [f"{key} 큐 {r['id']}: 집이 {homes[key]} 다" for r in mine]
                continue
            lock = mw.acquire_lock(key)
            if lock is None:
                raise Refused(f"저장소 {key} 의 머지 잠금을 못 쥐었다")
            with lock:
                blocked = mw.settle_uncertain(conn, key)["blocked"]
                for r in mine:
                    now = tracker.merge_req(conn, r["id"])
                    if now["state"] == "running":
                        spec = config.merge_repo(key)
                        verdict, sha = mw._measure_git(spec["path"], now["base"], now["branch"], head=now["head_sha"], **mw._pc_kw(now)) if spec else ("unknown", "")
                        if verdict == "merged":
                            mw._late_merged(conn, now, sha, now["base"], now["branch"])
                        elif verdict == "failed" and key not in blocked:
                            mw._put_back(conn, now["id"], mw.REAPED)
                        now = tracker.merge_req(conn, r["id"])
                    if now["state"] == "running":
                        out["unknown"].append(blocked.get(key) or f"{key} 큐 {r['id']}: git 으로 못 쟀다")
                    else:
                        out["landed" if now["state"] == "merged" else "back"].append(r["id"])
    return out


def step_resume(ask):
    """멈춘 동안 착지로 밝혀진 머지를 기다리던 이슈를 깨운다. 이미 깬 이슈는 두 번 안 깨운다."""
    import merge_worker as mw
    import tracker
    with contextlib.closing(tracker.connect()) as conn:
        for rid in ask["landed"]:
            row = tracker.merge_req(conn, rid)
            mw._resume_waiters(conn, row, (row["detail"] or "").split(" ")[0])
    return {}


CHILD = {"sessions": step_sessions, "merges": step_merges, "resume": step_resume}


# ── 차례 ────────────────────────────────────────────────────────────────────

def _say(text):
    print(text, flush=True)


def _wait(book):
    """작업자를 기다린다. 닿거나, 등록이 지워지거나, `--go` 가 오면 끝난다."""
    seen, told = None, set()
    while True:
        got = call(book["code"], ["fromcopy.py", "--step", "sessions"], {"dead": book["from"], "here": book["to"], "since": book["since"]})
        for word, rows in (("되묶었다", got["tied"]), ("못 묶었다", got["loose"])):
            for r in rows:
                if (word, r) not in told:
                    told.add((word, r))
                    _say(f"  세션 {word}: {r}")
        book["loose"], waiting = got["loose"], got["waiting"]
        go = os.path.lexists(_at("copy-go"))
        if waiting != seen:
            seen, book["waiting"] = waiting, waiting
            _save(book)
            for w in waiting if not go else ():
                _say(f"  기다린다: {w['pc']} — {w['why']}")
            if waiting and not go:
                _say("  닿게 하거나, 설정의 「PC」 카드에서 그 PC 의 등록을 지우거나, 다른 터미널에서 bin/console-move --go 를 친다")
        if not waiting or go:
            book["passed"], book["waiting"] = [w["pc"] for w in waiting], []
            return
        _sleep(POLL_SEC)


def _still(root, book, dead, again):
    """앉기 바로 앞의 `_dead`. 거절하면 앞서 끊긴 명령이 건 멈춤도 푼다 — 앉다 만 것이 있으면 반쯤 바뀐 자리라 그만둘 때까지 둔다."""
    try:
        _dead(root, book["from"], dead, again)
    except Refused as e:
        if not seat._book("sit"):
            hold.lift()
        raise Refused(f"{e}. 그만두려면 bin/console-move --undo") from None


def run(root, at="", dead="", again="bin/console-move --from-copy"):
    copy, book = cr.Copy(root), _load()
    if book and not book.get("end") and not _sat() and copy.m.get("at") != book.get("made"):       # 그 뒤 관제소가 살아서 사본을 더 보냈다
        if seat._book("sit"):
            raise Refused("앉다 만 뒤에 새 사본이 왔다. 묵은 것으로 잇지 않는다: bin/console-move --undo 로 그만둔 뒤 다시 친다")
        at, book = at or book["at_keep"], None
        _drop()
    if book and not book.get("end") and at and at != book["at_keep"]:
        raise Refused(f"DB 벌 {book['at_keep'] or '방금 것'} 으로 켜던 것이 있다 — --at 없이 다시 쳐 잇는다")
    if not book or book.get("end"):
        o = owner.state()
        if o.error:
            raise Refused(o.error)
        if _sat():
            raise Refused("이 PC 가 벌써 관제소다")
        plan = checked(copy, at)
        _dead(root, plan["old"], dead, again)
        if sit := seat._book("sit"):            # 옮기다 꺼졌던 PC 다. 되돌릴 옛 관제소가 이제 없다
            if sit["done"]:
                raise Refused("이 PC 는 관제소가 됐다가 물러난 자리다 — bin/console-move --join 을 먼저 친다")
            call(os.path.dirname(os.path.abspath(__file__)), ["seat.py", "rise"], {"gen": max(sit["gen"], o.gen, seat._seen_gen()) + 1})
        gen = max(int((copy.m.get("owner") or {}).get("gen") or 0), o.gen, seat._seen_gen()) + 1
        book = {"at": time.time(), "from": plan["old"], "to": plan["new"], "copy_at": plan["copy_at"], "steps": [], "waiting": [], "end": "", "gen": gen, "at_keep": at, "root": root, "made": copy.m.get("at"),
                "minutes": plan["minutes"], "ssh_old": plan["ssh_old"], "binds": plan["binds"], "laid": [], "notes": []}
        with contextlib.suppress(FileNotFoundError):
            os.unlink(_at("copy-go"))
        _save(book)
        if copy.m.get("failed"):
            book["notes"].append(f"마지막 회차가 다 못 보낸 것이 있다: {', '.join(map(str, copy.m['failed']))}")
    elif not _sat():
        _still(root, book, dead, again)
    _say(f"사본({time.strftime('%m-%d %H:%M', time.localtime(book['copy_at']))})으로 {book['to']} 에서 관제소를 켠다. 앞의 관제소 {book['from']}")
    if not book.get("ready"):
        if why := cr.check_db(os.path.join(_db_dir(copy, book["at_keep"]), "tracker.db")):
            raise Refused(f"사본의 DB 가 깨졌다({why})")
        _prepare(book, copy, cr.unpack(root, seat._home(".local", "share", "watchdog-pc", "from-copy")))
        if not _sat():
            _still(root, book, dead, again)     # 놓는 데 몇 분이 걸렸다
    if not _did(book, "go"):
        hold.put(HOLD_WHY, "console-move")          # 첫 프로세스가 뜨기 앞부터 푸는 때까지
    if not _did(book, "start"):
        got = _seat(book, "sit", **book["ask"])
        book["since"] = book.get("since") or time.time()
        _save(book)
        if short := ((got.get("turned") or {}).get("skip") or {}).get("short"):
            book["notes"].append(f"번호를 다 못 건너뛴 표: {', '.join(short)}")
        book["notes"] += [n for n in got.get("notes") or [] if n not in book["notes"]]
        _seat(book, "start")
        _seat(book, "smoke")
        _mark(book, "start")
        _say("  콘솔이 떴다. 발사는 멈춰 있다")
    if not _did(book, "sessions"):
        _wait(book)
        _mark(book, "sessions")
    if not _did(book, "merges"):
        book["merges"] = call(book["code"], ["fromcopy.py", "--step", "merges"], {})
        _mark(book, "merges")
        for word, key in (("착지했다", "landed"), ("안 들어가 대기로 돌렸다", "back"), ("모른다", "unknown"), ("그 PC 가 돌아와야 안다", "away")):
            for r in book["merges"][key]:
                _say(f"  머지 {r}: {word}")
    if not _did(book, "go"):
        _seat(book, "go", lift=False)
        _mark(book, "go")
    hold.lift()
    if not book.get("end"):
        if book["merges"]["landed"]:
            call(book["code"], ["fromcopy.py", "--step", "resume"], {"landed": book["merges"]["landed"]})
        book["end"] = "done"
        _save(book)
    for n in book["notes"]:
        _say(f"  알림: {n}")
    if book.get("passed"):
        _say(f"  안 기다린 PC: {', '.join(book['passed'])} — 거기서 돌던 이슈를 그 PC 가 이어지기 앞에 다시 띄우면 세션이 둘이 된다. 이어지면 5분 점검이 이슈에 묶는다")
    _say(f"켰다. {book['from']} 이 돌아오면 그 PC 에서 bin/console-move --join 을 쳐 작업자로 받는다")
    return 0


def main(argv):
    if argv[:1] == ["--step"]:
        ask = json.loads(sys.stdin.read() or "{}")
        try:
            with contextlib.redirect_stdout(sys.stderr):
                got = {"ok": True, **CHILD[argv[1]](ask)}
        except (Refused, OSError, sqlite3.Error, ValueError) as e:
            got = {"ok": False, "why": str(e)[:300]}
        print(json.dumps(got, ensure_ascii=False), flush=True)
        return 0 if got["ok"] else 1
    ap = argparse.ArgumentParser(prog="console-move")
    ap.add_argument("--from-copy", action="store_true")
    ap.add_argument("--go", action="store_true")
    ap.add_argument("--copy")
    ap.add_argument("--at", default="")
    ap.add_argument("--dead", metavar="PC", default="")
    a = ap.parse_args(argv)
    try:
        book = _load()
        if a.go:
            if not book or book.get("end"):
                raise Refused("사본으로 켜던 것이 없다")
            seat._put(_at("copy-go"), b"")
        root = book["root"] if book and not book.get("end") and not a.copy else cr.find_root(a.copy)
        if root is None:
            raise Refused(f"이 PC 에 사본이 없다: {a.copy or cr.DEFAULT_ROOT}")
        try:
            with _alone():
                return run(root, a.at, a.dead, " ".join(["bin/console-move --from-copy", *(["--copy", shlex.quote(a.copy)] if a.copy else []), *(["--at", shlex.quote(a.at)] if a.at else [])]))
        except Refused as e:
            if a.go and "아직 돈다" in str(e):
                print("기다리던 명령이 이어서 푼다")
                return 0
            raise
    except (Refused, front.Failed, sitecfg.SiteError, seat.Failed, OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"못 했다: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    sys.exit(main(sys.argv[1:]))
