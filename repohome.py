"""repohome — 저장소의 집, 곧 머지가 도는 PC(`repo.home`)를 보고 정한다(이슈 #20676). `bin/pc home` 이 묻고 콘솔이 답한다.

집을 바꾸는 순간에 옛 집의 워커가 돌면 두 PC 가 저마다 제 기준 브랜치에 머지한다. 그래서 **옛 집의 머지 잠금을 쥔 채** 바꾼다. 옛 집이 작업자면
창구의 `home` 하나를 이어 둔 동안 그 PC 가 잠금을 쥐고(`hold`), 적기 바로 앞에 아직 쥐고 있나를 물어본다. 작업자가 아는 집은 작은 사본의 것이라
새 집이 거기 닿을 때까지 잠금을 안 놓는다. 이 막이는 워커가 **잠금을 쥔 뒤에** 등록 표를 새로 읽어 제가 집인지 볼 때만 듣는다.

집이 될 PC 는 옛 집과 기준 브랜치가 같아야 한다 — 뒤처진 채 집이 되면 그 위에 머지가 쌓이고 push 가 거절된다."""
import contextlib
import os
import re
import time
import uuid

import farside
import gather

LOOK_SEC, FOLLOW_SEC, COPY_SEC = 20, 20, 25     # PC 하나 보기 · 기준 브랜치 맞추기 · 옛 집과 새 집의 작은 사본에 새 집이 닿기를 기다리기
LOGIN_SEC = 12                                  # 원격에 물어보는 시한
HOLD_SEC = 120                                  # 옛 집이 잠금을 쥐어 주는 가장 긴 시간
BEAT_SEC = 3


class Refused(Exception):
    """집을 안 바꿨다 — 글이 그 까닭이다."""


# ── 그 PC 에서 도는 쪽(창구의 `home`, 관제소 PC 는 바로) ──────────────────────

def look(key, push=False):
    """이 PC 의 그 저장소가 집이 될 만한가 → `{"home": 이 PC 가 아는 집, "base": 기준 브랜치의 커밋(없으면 빈 글), "on": 본체가 서 있는 브랜치,
    "dirty", "doing": 하던 git 작업이 있나, "busy": 머지 잠금을 누가 쥐었나(모르면 None), "login": 원격에 push 할 수 없는 까닭}`. 저장소가 없으면
    `Gone`. 원격에는 `push` 일 때만 묻는다."""
    repo = gather.rows().get(key)
    if not repo or not repo.path or not os.path.isdir(repo.path):
        raise farside.Gone("저장소가 없다")
    top, ref = repo.path, "refs/heads/" + repo.base
    where = gather._git(top, "rev-parse", "--absolute-git-dir").rstrip("\n")
    return {"home": repo.home, "base": gather._refs(top, ref).get(ref, ""),
            "on": gather._git(top, "symbolic-ref", "-q", "--short", "HEAD", ok=(0, 1)).strip(),
            "dirty": bool(gather._git(top, "status", "--porcelain", "--untracked-files=no")),
            "doing": any(os.path.lexists(os.path.join(where, x)) for x in gather._BUSY),
            "busy": busy(key), "login": _login(top) if push else ""}


def busy(key):
    """그 저장소의 머지 잠금을 누가 쥐고 있나, 못 읽으면 None. 잡아 보지 않는다 — 그 순간 막 뜬 워커가 못 잡고 나간다."""
    import merge_worker
    try:
        inode = str(os.stat(merge_worker.lock_path(key)).st_ino)
    except FileNotFoundError:
        return False
    try:
        with open("/proc/locks", encoding="ascii", errors="replace") as f:
            rows = [x.split() for x in f]
    except OSError:
        return None
    return any(len(r) >= 8 and r[1] == "FLOCK" and r[5].rsplit(":", 1)[-1] == inode for r in rows)


def _login(top):
    """원격에 push 할 수 없는 까닭, 할 수 있으면 빈 글. 새 이름 하나를 미는 시늉(`--dry-run`)만 한다 — 원격은 그대로다."""
    try:
        if not gather._git(top, "remote", "get-url", "--push", "origin", ok=(0, 2)).strip():
            return "원격 origin 이 없다"
        rc, _out, err = gather._run(top, ["push", "--dry-run", "--no-verify", "--no-signed", "origin",
                                          f"HEAD:refs/heads/home-check-{uuid.uuid4().hex[:8]}"], sec=LOGIN_SEC)
    except farside.Trouble as e:
        return e.why
    except (OSError, TimeoutError) as e:
        return str(e)
    said = [x.strip() for x in err.splitlines() if x.strip() and not x.lower().startswith(("warning", "hint", "to "))]
    return re.sub(r"//[^/@\s]+@", "//", said[0] if said else "git push 가 까닭 없이 졌다")[:200] if rc else ""     # 맨 앞줄이 원격의 말이다


def hold(key, conn):
    """부르는 쪽이 이음을 닫을 때까지 그 저장소의 머지 잠금을 쥔다. 한 바이트가 오면 한 바이트로 답한다 — 아직 쥐고 있다는 말이다."""
    import merge_worker
    lock = merge_worker.acquire_lock(key)
    if lock is None:
        raise farside.Failed("머지가 돌고 있다", "running")
    until = time.monotonic() + HOLD_SEC
    with lock:
        conn.start()
        with contextlib.suppress(OSError):
            while (left := until - time.monotonic()) > 0:
                conn.sock.settimeout(left)
                if not conn.sock.recv(1):
                    return
                conn.sock.sendall(b"!")


# ── 관제소 쪽 ───────────────────────────────────────────────────────────────

def _at(pc, key, push=False):
    """그 PC(빈 글이면 관제소 PC)의 `look`."""
    if not pc:
        return look(key, push)
    return farside.ask(pc, "home", {"repo": key, **({"push": True} if push else {})}, timeout=LOOK_SEC)[0]


def _told(key, name, e):
    """그 PC 를 못 본 까닭 → 한 문장."""
    if isinstance(e, farside.Away):
        return f"{name} 에 닿지 않는다({e.why}) — 이어진 뒤 다시 한다"
    if isinstance(e, farside.Gone):
        return f"{name} 에 저장소 {key} 가 없다 — `pc repo {key} {name}` 로 먼저 놓는다"
    return f"{name} 에서 저장소 {key} 를 못 봤다({e.why}) — 잠시 뒤 다시 한다"


def _unfit(key, name, base, got):
    """`look` 의 답으로 그 PC 가 집이 못 되는 까닭 한 문장, 되면 빈 글."""
    if not got.get("base"):
        return f"{name} 의 {key} 에 기준 브랜치 {base} 가 없다 — `pc repo {key} {name}` 로 먼저 맞춘다"
    if got.get("doing"):
        return f"{name} 의 {key} 에서 하던 git 작업이 안 끝났다 — 그 PC 에서 끝내거나 물린 뒤 다시 한다"
    if got.get("on") != base:
        return f"{name} 의 {key} 가 {got.get('on') or '브랜치 없는 자리'} 에 서 있다 — 그 PC 에서 {base} 브랜치로 바꾼 뒤 다시 한다"
    if got.get("dirty"):
        return f"{name} 의 {key} 에 커밋 안 한 것이 있다 — 그 PC 에서 커밋하거나 치운 뒤 다시 한다"
    if got.get("login"):
        return f"{name} 에서 {key} 의 원격에 push 할 수 없다({got['login']}) — 그 PC 에서 `gh auth login` 을 한 뒤 다시 한다"
    return ""


def _running(key, name, yes):
    return f"{name} 에서 {key} 의 머지가 돌고 있다 — 끝난 뒤 다시 한다" if yes else \
        f"{name} 에서 {key} 의 머지가 도는지 못 알아봤다 — 잠시 뒤 다시 한다"


def _stays(key, spec):
    """이 저장소의 집이 관제소 PC 여야 하는 까닭, 없으면 빈 글."""
    import config
    if config.SELF_REPO[0] == key:
        return f"{key} 는 관제소 저장소라 집을 못 옮긴다 — 머지 뒤 배포가 관제소 PC 에서 돌아야 한다"
    if spec.get("deploy"):
        return f"{key} 는 머지 뒤 배포 명령이 도는 저장소라 집을 못 옮긴다 — 그 명령이 관제소 PC 에서 돌아야 한다"
    if (spec.get("push") or {}).get("how") == "batch":
        return f"{key} 는 배치 세션이 push 하는 저장소라 아직 집을 못 옮긴다 — 그 세션이 관제소 PC 의 저장소에서 push 한다"
    return ""


def _taken(conn, key):
    """집어 둔 머지 요청이 있으면 그 까닭. 잠금이 비었는데 남은 행은 멈춘 워커의 것이라, 옛 집에서 재야 결과를 안다."""
    import tracker
    where, args = tracker._merge_repo_where(key)
    ids = [str(r[0]) for r in conn.execute(f"SELECT id FROM merge_request WHERE state='running'{where} ORDER BY id", args)]
    return f"{key} 의 머지 큐 {', '.join(ids)} 이 집힌 채 남아 있다 — 끝나거나 머지 화면에서 정리한 뒤 다시 한다" if ids else ""


@contextlib.contextmanager
def _held(key, home, name):
    """옛 집의 머지 잠금을 쥔다 → 아직 쥐고 있나를 답하는 함수."""
    if not home:
        import merge_worker
        lock = merge_worker.acquire_lock(key)
        if lock is None:
            raise Refused(_running(key, name, True))
        with lock:
            yield lambda: True
        return
    try:
        sock = farside.stream(home, "home", {"repo": key, "hold": True}, timeout=LOOK_SEC)
    except farside.Trouble as e:
        raise Refused(_running(key, name, True) if e.code == "running" else _told(key, name, e)) from None

    def still():
        try:
            sock.settimeout(BEAT_SEC)
            sock.sendall(b"?")
            return sock.recv(1) == b"!"
        except OSError:
            return False
    with sock:
        yield still


def _follow(key, old, new, base):
    """새 집의 기준 브랜치를 옛 집의 것까지 당긴다 → 못 당긴 까닭."""
    if new:
        return gather.lead(key, new, sec=FOLLOW_SEC)
    return gather.follow_base(gather.rows()[key].path, base, gather.pull(key, old, base, sec=FOLLOW_SEC)["sha"])


class _Case:
    """등록 행 하나와 거기 얽힌 이름들."""

    def __init__(self, conn, key):
        import config
        import repos
        row = repos.get(conn, key)
        if not row:
            raise Refused(f"등록되지 않은 저장소다: {key} — `repo list` 에 있는 이름을 준다")
        self.key, self.base, self.old, self.hub = key, row["base"] or "main", row["home"] or "", gather.hub_name()
        if not row["enabled"]:
            raise Refused(f"{key} 는 꺼진 저장소다 — `repo enable {key}` 로 켠 뒤 다시 한다")
        self.spec = config.MERGE_REPOS.get(key)
        if self.spec is None:
            raise Refused(f"{key} 의 선언을 못 읽는다({config.repo_problem(key)}) — `repo check {key}` 로 먼저 고친다")

    def name(self, pc):
        """화면에 적을 이름. 이름을 안 지은 관제소 PC 는 「관제소 PC」다."""
        return pc or (self.hub if self.hub != gather.HUB else "관제소 PC")


def show(conn, key):
    """→ `{"home": 이름, "hub": 관제소 PC 인가, "reach": 안 닿는 까닭, "stuck": [지금 못 옮기는 까닭]}`. 닿았는데 못 읽었으면 `"unseen"` 에 그
    까닭이 더 있다."""
    c = _Case(conn, key)
    taken = _taken(conn, key)
    stuck, reach = [x for x in ("" if c.old else _stays(key, c.spec), taken) if x], ""
    seen = {}
    try:
        if (got := _at(c.old, key).get("busy")) is not False:
            at = len(stuck) - bool(got and taken)               # 도는 것을 확인했으면 그 행의 말보다 앞이다
            stuck.insert(at, _running(key, c.name(c.old), got))
    except farside.Trouble as e:
        if isinstance(e, farside.Away):
            reach = e.why
        else:
            seen["unseen"] = e.why
        stuck.append(_told(key, c.name(c.old), e))
    return {"home": c.name(c.old), "hub": not c.old, "reach": reach, "stuck": stuck, **seen}


def change(conn, key, pc):
    """집을 `pc` 로 바꾼다 → 한 줄. 못 바꾸면 `Refused` 이고 아무것도 안 바뀐다."""
    import pcs
    c, row = _Case(conn, key), pcs.get(conn, pc)
    if row is None and pc != c.hub:
        raise Refused(f"그런 PC 가 없다: {pc} — `pc list` 에 있는 이름을 준다")
    new = "" if row is None or row["ssh"] == "local" else pc
    if new == c.old:
        return f"{key} 의 집은 이미 {c.name(new)} 에 있다"
    if new and row["jobs"] != "session":
        raise Refused(f"{pc} 에서는 세션을 안 돌려 집이 못 된다 — 설정 화면 「PC」 카드에서 세션도 받게 한 뒤 다시 한다")
    if why := new and _stays(key, c.spec):
        raise Refused(why)
    if why := _taken(conn, key):
        busy = False
        with contextlib.suppress(farside.Trouble):
            busy = _at(c.old, key).get("busy")
        raise Refused(_running(key, c.name(c.old), True) if busy else why)      # 도는 게이트의 행을 멈춘 것처럼 말하지 않는다
    there, was = c.name(new), c.name(c.old)
    push = bool(c.spec.get("push"))
    _ready(c, new, there, push)
    now = _see(c, c.old, was)
    if now.get("busy") is not False:
        raise Refused(_running(key, was, now.get("busy")))
    try:
        why = _follow(key, c.old, new, c.base)
    except farside.Trouble as e:
        raise Refused(_apart(c, there, e.why)) from None
    if why:
        raise Refused(_apart(c, there, why))
    with _held(key, c.old, was) as still:
        if _ready(c, new, there)["base"] != _see(c, c.old, was).get("base"):
            raise Refused(_apart(c, there, "그사이 움직였다"))
        _write(conn, c, new, still, was)
        late = _unheard(c, c.old, lambda home: home != c.old) if c.old else ""
    deaf = _unheard(c, new, lambda home: home == new) if new else ""
    if not deaf:
        with contextlib.suppress(Exception):      # 집은 이미 옮겼다 — 못 띄우면 5분 점검이 띄운다
            _begin(conn, key)
    import repo_state       # 함수 안 — 조사 도우미만 쓴다
    return f"{key} 의 집을 {was} 에서 {repo_state.josa(there, '으로', '로')} 바꿨다{late}{deaf}"


def _see(c, pc, name, push=False):
    try:
        return _at(pc, c.key, push)
    except farside.Trouble as e:
        raise Refused(_told(c.key, name, e)) from None


def _ready(c, pc, name, push=False):
    got = _see(c, pc, name, push)
    if why := _unfit(c.key, name, c.base, got):
        raise Refused(why)
    return got


def _apart(c, name, why):
    return f"{name} 의 {c.key} 가 지금 집과 기준 브랜치 {c.base} 가 다르다({why}) — 맞춘 뒤 다시 한다"


def _write(conn, c, new, still, was):
    """DB 를 쥔 뒤에 옛 집에 아직 잠금을 쥐었나 묻는다 — 묻고 나서 DB 를 기다리면 그 사이에 뜬 옛 집의 워커가 옛 집을 읽는다."""
    import config
    import repos
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if not still():
            raise Refused(f"{was} 의 머지 잠금을 놓쳤다 — 다시 한다")
        if (repos.get(conn, c.key) or {}).get("home") != c.old:
            raise Refused(f"그사이 {c.key} 의 집이 바뀌었다 — `pc home {c.key}` 로 보고 다시 한다")
        if why := _taken(conn, c.key):
            raise Refused(why)
        repos.set_home(conn, c.key, new, commit=False)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    config.repos_reload()


def _begin(conn, key):
    """기다리는 요청이 있으면 새 집에서 바로 돌린다. 새 집이 못 들은 동안 온 요청의 띄우기는 거기서 거절당했다. 못 띄우면 5분 점검이 띄운다."""
    import merge_queue
    import tracker
    if tracker.merge_req_next(conn, key):
        merge_queue.spawn_worker(key)


def _unheard(c, pc, heard):
    """작업자 `pc` 의 작은 사본에 새 집이 닿을 때까지 기다린다 → 못 들었으면 덧붙일 말. `heard` 는 거기가 아는 집을 받아 들었나를 답한다."""
    until = time.monotonic() + COPY_SEC
    while time.monotonic() < until:
        with contextlib.suppress(farside.Trouble):
            if heard(_at(pc, c.key).get("home")):
                return ""
        time.sleep(1)
    import repo_state       # 함수 안 — 조사 도우미만 쓴다
    return f". {repo_state.josa(pc, '은', '는')} 아직 이 말을 못 들었다 — 이어져 있으면 곧 듣는다"


def handle_api(form):
    """`POST /api/pcs/home`(`repo`, 바꿀 때 `pc`) → `(코드, 사전)`."""
    import tracker
    key, pc = form.get("repo") or "", form.get("pc") or ""
    if not isinstance(key, str) or not isinstance(pc, str):
        return 400, {"error": "칸 값이 맞지 않는다"}
    with contextlib.closing(tracker.connect()) as conn:
        try:
            return 200, {"text": change(conn, key, pc)} if pc else show(conn, key)
        except Refused as e:
            return 400, {"error": str(e)}
        except farside.Trouble as e:
            return 400, {"error": f"저장소 {key} 의 집을 못 봤다({e.why}) — 잠시 뒤 다시 한다"}
