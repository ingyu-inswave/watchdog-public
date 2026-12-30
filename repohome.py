"""repohome — 저장소의 집, 곧 머지가 도는 PC(`repo.home`)를 보고 정한다(이슈 #20676). `bin/pc home` 이 묻고 콘솔이 답한다.

집을 바꾸는 순간에 옛 집의 워커가 돌면 두 PC 가 저마다 제 기준 브랜치에 머지한다. 그래서 **옛 집의 머지 잠금을 쥔 채** 바꾼다. 옛 집이 작업자면
창구의 `home` 하나를 이어 둔 동안 그 PC 가 잠금을 쥐고(`hold`), 적기 바로 앞에 아직 쥐고 있나를 물어본다. 작업자가 아는 집은 작은 사본의 것이라
새 집이 거기 닿을 때까지 잠금을 안 놓는다. 이 막이는 워커가 **잠금을 쥔 뒤에** 등록 표를 새로 읽어 제가 집인지 볼 때만 듣는다.

집이 될 PC 는 옛 집과 기준 브랜치가 같아야 한다 — 뒤처진 채 집이 되면 그 위에 머지가 쌓이고 push 가 거절된다.

**끊긴 집은 잠금 없이 옮긴다**(`adopt`). 대신 셋이 지킨다. ① 이슈를 옮길 때와 같은 판정이다(`pcmove.verdict` — 마지막 허가 뒤 20분, 사람이 고른 것). 옛 집의 워커는 허가가
9분 묵으면 올리지도 밀지도 않는다(`merge_worker.shut`). ② 집을 적기 앞에 격리 파일을 둔다. 돌아온 PC 는 그것을 비운 뒤에야 허가와 DB 를 받고, 그때 읽는 집은 새 집이다.
거기 남은 배치 push 세션은 집을 안 물으니 그 파일이 멈춘다(`_push_left`).
③ 새 집은 원격과 견주기 앞에 아무것도 안 올린다(`merge_worker._take_over`). 돌아온 옛 집의 기준 브랜치는 관제소 PC 에 남긴 뒤 새 집의 것으로 되감는다(`_settle_back`)."""
import contextlib
import json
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
AHEAD_SEC = 15 * 60                             # 넘겨받은 집이 이만큼 원격과 못 견주면 알린다
LEFT = "repo.home_left."                        # `setting` 의 열쇠 머리. 뒤는 `<집이던 PC>.<저장소>`, 값은 `{"at"}`, 아직 안 알린 옮김의 글 `"say"`, 되감는 도중의
                                                # `"kept"`·`"why"`·`"told"`
STUCK = "repo.home_stuck."                      # 뒤는 저장소, 값은 이번 끊김에 집을 못 옮긴다고 이미 알린 것 `{"pc", "tie", "why"}` 와 맡겨 본 PC 마다의 까닭 `whys`(관제소 PC 는 빈 이름)
MOVED = "repo.home_at."                         # `setting` 의 열쇠 머리 — 집을 옮긴 때(초). 옮긴 적이 없으면 행이 없다


class Refused(Exception):
    """집을 안 바꿨다 — 글이 그 까닭이다."""


def moved(key):
    """그 저장소의 집을 마지막으로 옮긴 때(초), 옮긴 적이 없으면 None. 옮기기 앞의 기록을 지금 것으로 읽지 않으려는 쪽이 본다. 못 읽었으면 `farside.Failed` 다 —
    옮긴 적이 없다고 답하면 되옮긴 관제소에서 옛 빨강이 지금 것이 된다."""
    import tracker
    try:
        with contextlib.closing(tracker.connect()) as conn:
            row = conn.execute("SELECT value FROM setting WHERE key=?", (MOVED + key,)).fetchone()
        return float(row[0]) if row else None
    except Exception as e:
        raise farside.Failed(f"집을 언제 옮겼는지 못 읽었다({e.__class__.__name__})") from e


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
    push = spec.get("push") or {}
    if push.get("how") != "batch":
        return ""
    import batch
    import farjobs
    item = batch.CATALOG.get(push.get("job") or "")
    if item is None or farjobs.place(item) == "home" and callable(item.get("far_text")):
        return ""
    return f"{key} 는 push 하는 배치 세션이 관제소 PC 에서만 되는 저장소라 집을 못 옮긴다 — 그 작업({push['job']})이 다른 PC 에서 도는 글을 갖춘 뒤 다시 한다"


def _pushing(key, spec, dead=""):
    """배치 push 세션이 살아 있어 못 옮기는 까닭, 없으면 빈 글. 그 세션은 뜬 PC 의 기준 브랜치에 origin 을 들이고 거기서 민다 — 도중에 집이 바뀌면
    그 머지가 새 집에 없다. 못 물었으면 도는 것으로 본다. `dead` 는 옮겨도 된다고 판정한 끊긴 집이다. 거기 남은 push 세션은 안 센다:
    끊긴 동안은 허가가 묵어 스스로 멈추고, 돌아오면 격리가 멈춘다(`_shut_out`)."""
    push = spec.get("push") or {}
    if push.get("how") != "batch":
        return ""
    import batch
    import dispatch
    lost = []

    def agents():
        try:
            return [a for a in dispatch.agents() if not (dead and a.get("lost") and a.get("pc") == dead)]
        except Exception:
            lost.append(1)
            raise
    jid = batch.catalog_job_id(push.get("job") or "")
    if when := batch._launch_unsure(jid):
        return f"{key} 의 push 세션이 도는지 못 알아봤다 — 띄우는 중이거나 떴는지 모른다. {when}"
    bg = batch.push_session_state(jid, agents=agents)[0]
    if bg:
        return f"{key} 의 push 세션 {bg} 이 살아 있다 — 끝난 뒤 다시 한다"
    return f"{key} 의 push 세션이 도는지 못 알아봤다 — 잠시 뒤 다시 한다" if lost else ""


def _push_mark(conn, spec):
    """배치 push 잡의 `(번호, 가장 새 이력 줄)`, 그런 저장소가 아니면 None. 여기 뒤에 선 띄우기를 `_write` 가 DB 를 쥔 채 다시 본다."""
    push = spec.get("push") or {}
    if push.get("how") != "batch":
        return None
    import batch
    import tracker
    jid = batch.catalog_job_id(push.get("job") or "")
    return (jid, tracker.batch_run_top(conn, jid)) if jid is not None else None


def _taken(conn, key):
    """집어 둔 머지 요청이나 배포를 기다리는 머지가 있으면 그 까닭. 잠금이 비었는데 남은 행은 멈춘 워커의 것이라, 옛 집에서 재야 결과를 안다."""
    import deployhold
    import mainfix
    import tracker
    where, args = tracker._merge_repo_where(key)
    ids = [str(r[0]) for r in conn.execute(f"SELECT id FROM merge_request WHERE state='running'{where} ORDER BY id", args)]
    if ids:
        return f"{key} 의 머지 큐 {', '.join(ids)} 이 집힌 채 남아 있다 — 끝나거나 머지 화면에서 정리한 뒤 다시 한다"
    if key == mainfix.REPO_KEY and deployhold.any_held(conn):       # 다른 PC 의 착지는 이 멈춤을 안 보고 배포한다 — 재지 않은 것이 딸려 나간다
        return f"{key} 의 배포가 main 전체 시험을 기다린다 — 머지 화면에서 멈춤이 풀린 뒤 다시 한다"
    return ""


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
    import pccode
    top, sha, ref = gather.rows()[key].path, gather.pull(key, old, base, sec=FOLLOW_SEC)["sha"], "refs/heads/" + base
    if gather._refs(top, ref).get(ref) == sha:
        return ""
    with pccode.no_deploy() as free:                    # 배포가 이 체크아웃을 복사하는 동안에는 안 옮기고, 옮기는 동안에는 배포가 못 시작한다
        if not free:
            raise Refused(f"관제소 PC 에서 배포가 도는 중이라 {key} 의 {base} 를 못 당긴다 — 배포가 끝난 뒤 다시 한다")
        return gather.follow_base(top, base, sha)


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
    stuck, reach = [x for x in ("" if c.old else _stays(key, c.spec), _pushing(key, c.spec), taken) if x], ""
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
    if new and row["leaving"]:
        raise Refused(f"{pc} 는 세션을 정리하는 중이라 집이 못 된다 — 다른 PC 를 고르거나 설정 화면 「PC」 카드에서 정리를 취소한 뒤 다시 한다")
    if why := new and _stays(key, c.spec):
        raise Refused(why)
    if why := _pushing(key, c.spec):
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
        mark = _push_mark(conn, c.spec)                 # 묻기 앞에 적는다 — 묻는 사이에 떴다 끝난 띄우기도 걸리게
        if why := _pushing(key, c.spec):
            raise Refused(why)
        _write(conn, c, new, still, was, mark)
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


def _write(conn, c, new, still, was, mark=None):
    """DB 를 쥔 뒤에 옛 집에 아직 잠금을 쥐었나 묻는다 — 묻고 나서 DB 를 기다리면 그 사이에 뜬 옛 집의 워커가 옛 집을 읽는다. push 세션을 띄우는 쪽도 집을
    고르기 앞에 줄을 적으므로(`batch._open_launch`) 여기서 안 보이는 띄우기는 새 집을 읽는다."""
    import config
    import errand
    import repos
    import tracker
    try:
        errand._mark_used()         # 되옮기고 그 PC 를 지운 뒤에도 옮긴 때를 읽게 — 이 표시와 다른 PC 가 다 없으면 안 읽는 쪽이 있다
    except OSError as e:
        raise Refused(f"다른 PC 를 쓴다는 표시를 못 남겼다({e.strerror or e})") from None
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if not still():
            raise Refused(f"{was} 의 머지 잠금을 놓쳤다 — 다시 한다")
        if (repos.get(conn, c.key) or {}).get("home") != c.old:
            raise Refused(f"그사이 {c.key} 의 집이 바뀌었다 — `pc home {c.key}` 로 보고 다시 한다")
        if why := _taken(conn, c.key):
            raise Refused(why)
        if mark and tracker.batch_launch_since(conn, *mark):
            raise Refused(f"그사이 {c.key} 의 push 세션을 띄웠다 — 끝난 뒤 다시 한다")
        repos.set_home(conn, c.key, new, commit=False)
        conn.execute(tracker._SETTING_PUT, (MOVED + c.key, str(time.time()), tracker._now()))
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


# ── 끊긴 집 ─────────────────────────────────────────────────────────────────

class CameBack(Refused):
    """옮기는 사이에 옛 집이 돌아왔거나, 돌아왔는지 모른다. 아무것도 안 바뀌었다."""


def adopt(conn, key, old, new, now, *, sure=False):
    """끊긴 PC `old` 에 있던 집을 `new`(빈 글이면 관제소 PC)로 옮긴다 → 한 줄. 못 옮기면 `Refused` 이고 집은 그대로다. 옮길 때가 됐는지는 부르는 쪽이 `pcmove.verdict` 로 본다.
    `sure` 는 `pcmove._quiet` 의 것이다: 허가를 안 주는 PC 를 사람이 「옮긴다」로 옮긴다.

    새 집의 기준 브랜치는 관제소가 옛 집에서 받아 둔 끝이다. 거기 없는 착지는 원격에 있거나 옛 집에만 있다 — 새 집이 첫 일로 가른다(`merge_worker._take_over`). 집, 그 일의
    표시, 옛 집의 뒤처리(`LEFT`)를 한 트랜잭션으로 적으므로 어디서 죽어도 다음 점검이 잇는다."""
    import config
    import errand
    import merge_worker
    import pcmove
    import quarantine
    import repos
    import tracker
    c = _Case(conn, key)
    if not old or c.old != old:
        raise CameBack(f"그사이 {key} 의 집이 바뀌었다")
    if why := new and _stays(key, c.spec) or _pushing(key, c.spec, old):
        raise Refused(why)
    there, was = c.name(new), c.name(old)
    _ready(c, new, there, bool(c.spec.get("push")))
    want = _received(c)
    if not want:
        raise Refused(f"관제소 PC 가 {was} 의 {key} 를 받은 적이 없다 — {was} 가 켜지기를 기다린다")
    _match(c, new, there, want)
    text = f"{key} 의 집을 끊긴 {was} 에서 {pcmove.repo_state.josa(there, '으로', '로')} 옮겼다"
    try:
        errand._mark_used()
        with quarantine._alone(old, "move"):
            added = _shut_out(conn, old, sure, _push_left(c.spec, old))
            try:
                conn.commit()
                conn.execute("BEGIN IMMEDIATE")
                if (repos.get(conn, key) or {}).get("home") != old or _received(c) != want:
                    raise CameBack(f"그사이 {key} 의 집이 바뀌었거나 {was} 의 새 커밋이 왔다")
                repos.set_home(conn, key, new, commit=False)
                at = tracker._now()
                olds = [old, *(p for p in _get(conn, merge_worker.TAKEN + key).get("from", ()) if p != old)]       # 옛 집도 첫 일을 못 끝냈으면 그 앞 집의 것까지 물려준다
                conn.execute("DELETE FROM setting WHERE key IN (?, ?)", (STUCK + key, f"{LEFT}{new}.{key}"))
                conn.executemany(tracker._SETTING_PUT, [
                    (MOVED + key, str(time.time()), at), (f"{LEFT}{old}.{key}", json.dumps({"at": now, "say": text}, ensure_ascii=False), at),
                    (merge_worker.TAKEN + key, json.dumps({"from": olds, "to": new, "at": now, "base": want}, ensure_ascii=False), at)])
                conn.commit()
            except BaseException:
                conn.rollback()
                if added:                              # 집이 그대로라 돌아온 PC 의 push 세션을 멈추면 안 된다
                    with contextlib.suppress(OSError):
                        quarantine.remove(old, added)
                raise
    except OSError as e:
        raise Refused(f"옮긴다는 표시를 못 남겼다({e.strerror or e})") from None
    config.repos_reload()
    with contextlib.suppress(Exception):          # 집은 이미 옮겼다. 못 띄우거나 새 집이 아직 이 말을 못 들었으면 5분 점검이 띄운다
        import merge_queue
        merge_queue.spawn_worker(key)
    return text


def _received(c):
    """관제소 PC 가 옛 집에서 마지막으로 받은 기준 브랜치의 끝, 받은 적이 없으면 빈 글."""
    ref = f"refs/pc/{c.old}/heads/{c.base}"
    return gather._refs(gather.rows()[c.key].path, ref).get(ref, "")


def _match(c, new, there, want):
    """새 집의 기준 브랜치를 `want` 까지 당긴다. 안 되면 `Refused`. 거기만의 커밋이 있으면 안 당겨진다 — 모든 PC 가 함께 쓰는 저장소는 합쳐서 `want` 를 담으면 된다."""
    try:
        if cmd := gather.shared(repo := gather._repo(c.key)):
            hub, far, ref = "refs/heads/" + c.base, f"refs/pc/{c.old}/heads/{c.base}", f"refs/pc/{new}/heads/{c.base}"
            why = "" if gather._holds(repo.path, hub, far) else gather._join(repo, cmd, want, c.old, "hub", gather.MERGE_SEC)
            if new and not why:
                why = gather.lead(c.key, new, sec=FOLLOW_SEC)
                gather.pull(c.key, new, c.base, sec=FOLLOW_SEC)
            if gather._holds(repo.path, ref if new else hub, far):
                return
        elif new:
            why = gather.lead(c.key, new, sec=FOLLOW_SEC)
            if gather.tip(c.key, new, c.base) == want:
                return
        else:
            import pccode
            top, ref = gather.rows()[c.key].path, "refs/heads/" + c.base
            with pccode.no_deploy() as free:
                why = gather.follow_base(top, c.base, want) if free else "배포가 도는 중이다"
            if gather._refs(top, ref).get(ref) == want:
                return
    except farside.Trouble as e:
        why = e.why
    raise Refused(_apart(c, there, why or "그사이 움직였다"))


def _push_left(spec, old):
    """끊긴 집 `old` 에 남은 배치 push 세션 → 격리의 줄들. 그 세션은 허가만 보고 집은 안 물어, 돌아온 PC 가 허가를 다시 받으면 이어서 민다."""
    push = spec.get("push") or {}
    if push.get("how") != "batch":
        return []
    import batch
    import dispatch
    rows = [a for a in dispatch.agents() if a.get("pc") == old]
    bg = batch.push_session_state(batch.catalog_job_id(push.get("job") or ""), agents=lambda: rows)[0]
    return [{"sid": a.get("sid") or "", "bg": bg, "issue": 0} for a in rows if bg and a.get("id") == bg]


def _shut_out(conn, old, sure, sids):
    """`old` 를 멈출 세션 `sids` 와 함께 격리하고 아직 끊겨 있나 다시 본다 → 이번에 더한 줄. 돌아왔으면 격리를 거두고 `CameBack` 이다. 차례의 까닭은 `pcmove.mark` 에 있다. 멈출 세션이 없는
    격리면 돌아온 PC 는 새 산 목록 하나로 풀린다."""
    import pcmove
    import pcs
    import quarantine
    link = pcmove._link(old)
    if why := pcmove._quiet(old, link, pcmove._said(conn, 0, old, link), sure):
        raise CameBack(f"{old}: {why}")
    had = [quarantine._key(s) for s in (quarantine.read(old) or {}).get("sids", ())]
    added = [s for s in sids if quarantine._key(s) not in had]
    quarantine.add(old, sids, target=(pcs.get(conn, old) or {})["ssh"])
    link = pcmove._link(old)
    if why := pcmove._quiet(old, link, pcmove._said(conn, 0, old, link), sure):
        quarantine.remove(old, added)      # 이슈를 옮기며 적은 줄이 있으면 파일은 남는다
        raise CameBack(f"{old}: {why}")
    return added


def _takers(conn, old, key, now):
    """집을 맡겨 볼 PC 들 — 갖출 것을 갖춘 세션 PC, 맨 끝이 관제소 PC(빈 글)다."""
    import pcready
    import pcs
    import sessguard
    return [*(r["name"] for r in pcs.rows(conn) if r["jobs"] == "session" and r["ssh"] != "local" and r["name"] != old and not r["leaving"]
              and not pcs.is_off(r, now) and not sessguard.away_why(r["name"]) and pcready.takes(r["name"], key)[0]), ""]


def busy_with(conn, got):
    """`tend` 가 할 일이 있나. DB 만 본다. 돌아온 옛 집을 맞추는 일(`LEFT`)은 그 PC 가 끊긴 동안 할 것이 없다 — 옮겼다고 아직 못 알린 것만 센다."""
    import merge_worker
    lost = [pc for pc, f in got.items() if f["lost"] is True]
    if conn.execute(f"SELECT 1 FROM repo WHERE enabled=1 AND home IN ({','.join('?' * len(lost))}) UNION ALL SELECT 1 FROM setting WHERE key LIKE ? OR key LIKE ? LIMIT 1",
                    (*lost, merge_worker.FOUND + "%", merge_worker.TAKEN + "%")).fetchone():
        return True
    return any(left.removeprefix(LEFT).partition(".")[0] not in lost or json.loads(value).get("say")
               for left, value in conn.execute("SELECT key, value FROM setting WHERE key LIKE ?", (LEFT + "%",)).fetchall())


def tend(conn, got, now):
    """옮기는 유닛이(`pcmove.run`) `pcmove.facts` 의 답 `got` 을 들고 부른다 — 끊긴 집을 옮기고, 돌아온 옛 집을 맞추고, 넘겨받은 집이 본 것을 알린다. 저장소 하나가 져도 나머지는 한다."""
    import sys
    for one, what in [*((_adopt_or_say, r["key"]) for r in conn.execute("SELECT key, home FROM repo WHERE enabled=1 AND COALESCE(home, '')<>'' ORDER BY key").fetchall()
                        if (got.get(r["home"]) or {}).get("lost") is True),
                      *((_settle_back, r["key"]) for r in conn.execute("SELECT key FROM setting WHERE key LIKE ? ORDER BY key", (LEFT + "%",)).fetchall()),      # 옮긴 것을 알린 뒤 맞춘다
                      (_tell_taken, "")]:
        try:
            one(conn, what, got, now)
        except Exception as e:  # noqa: BLE001 — 다음 점검이 다시 한다
            with contextlib.suppress(Exception):
                conn.rollback()
            print(f"[집] {what}: {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)


def _alert(title, body, gist, kind="blocked"):
    """`kind` 는 `merge`(머지 갈래의 소식) 아니면 `blocked`(사람이 풀 막힘)다. 종류를 글자로 적어야 알림 꼴의 그물이 읽는다."""
    import notify
    notify.emit("merge" if kind == "merge" else "blocked", title, body=body, url="/merge", about="", gist=gist)


def _put(conn, key, value):
    import tracker
    conn.execute(tracker._SETTING_PUT, (key, json.dumps(value, ensure_ascii=False), tracker._now()))
    conn.commit()


def _get(conn, key):
    row = conn.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else {}


def _adopt_or_say(conn, key, got, now):
    import pcmove
    import pclink
    import repos
    import sessguard
    pc = repos.get(conn, key)["home"]
    f = got[pc]
    link = f["link"]
    blind = link is not None and not pclink.sees_moved(link)            # 도는 다리가 옛 코드라 격리 파일을 모른다
    # 세션의 칸(`terminal`·`old`)은 안 본다: 집에서 올리는 것은 워커이고 워커는 스스로 허가와 집을 본다
    what, why = pcmove.verdict({**{k: f[k] for k in ("lost", "age", "hub", "on", "hand", "pc_choice", "lent")}, **({"age": "unknown"} if blind else {}),
                                "choice": "", "to": True, "terminal": False, "old": False})
    j = pcmove.repo_state.josa
    if what == pcmove.ASKING:
        return _say_stuck(conn, key, pc, link, why, f"{pcmove.why_text(why, pc)}. 「PC」 카드에서 {j(pc, '을', '를')} 「옮긴다」로 고르면 저장소의 집도 옮긴다")
    if what != pcmove.MOVING:
        return None
    whys, to = {}, ""
    try:
        for to in _takers(conn, pc, key, now):
            try:
                adopt(conn, key, pc, to, now, sure=f["age"] is None)
            except CameBack:
                return None
            except Refused as e:
                whys[to] = str(e)
                continue
            return _tell_moved(conn, f"{LEFT}{pc}.{key}", pc, key)
    except (farside.Trouble, sessguard.RegistryError) as e:
        whys[to] = getattr(e, "why", None) or str(e)
    return _say_stuck(conn, key, pc, link, "nowhere", "집을 받을 PC 가 없다 — " + " / ".join(dict.fromkeys(whys.values())), whys)


def _tell_moved(conn, left, pc, key):
    """집을 옮겼다고 알린다. 글은 옮기는 트랜잭션이 `LEFT` 에 적어 두므로, 알리기 앞에 죽었으면 다음 점검이 알린다."""
    import pcmove
    if not (text := (mark := _get(conn, left)).pop("say", "")):
        return
    _alert("저장소의 집을 옮겼다", f"{text}. {pcmove.repo_state.josa(pc, '이', '가')} 끊겨 거기서 하던 머지는 새 집이 이어서 한다. 발행은 안 옮긴다", f"{key} 의 머지가 다른 PC 에서 이어진다", "merge")
    _put(conn, left, mark)


def _say_stuck(conn, key, pc, link, why, text, whys=None):
    """집을 못 옮긴다고 알린다 — 같은 끊김의 같은 까닭은 한 번이다. PC 마다의 까닭은 견주지 않고 점검마다 새로 적는다(`repos_pcs.head` 가 그린다)."""
    import pcmove
    mark = {"pc": pc, "tie": pcmove._tie(link), "why": why}
    old, now = _get(conn, STUCK + key), {**mark, **({"whys": whys} if whys else {})}
    if {k: v for k, v in old.items() if k != "whys"} == mark:
        if old != now:
            _put(conn, STUCK + key, now)
        return
    _alert(f"{key} 의 머지가 섰다", f"집인 {pcmove.repo_state.josa(pc, '이', '가')} 끊겼다. {text}", f"{key} 의 머지와 push 가 {pcmove.repo_state.josa(pc, '을', '를')} 기다린다")
    _put(conn, STUCK + key, now)


def _settle_back(conn, left, got, now):
    """돌아온 옛 집의 기준 브랜치를 새 집의 것에 맞춘다. 앞서 있거나 갈라졌으면 그 끝을 관제소 PC 의 `refs/pc/<PC>/left/<끝>/<기준 브랜치>` 에 남긴 뒤 되감는다. 격리가 끝나고 보통으로
    이어진 뒤에만 한다. 끝날 때까지 점검마다 다시 하고, 같은 까닭이 두 번 이어지면 한 번 알린다."""
    import merge_worker
    import pclink
    import pcs
    import quarantine
    import repos
    pc, _, key = left.removeprefix(LEFT).partition(".")
    _tell_moved(conn, left, pc, key)
    mark, row, repo = _get(conn, left), pcs.get(conn, pc), repos.get(conn, key)
    if row is None or row["jobs"] != "session" or not repo or (repo["home"] or "") == pc:
        conn.execute("DELETE FROM setting WHERE key=?", (left,))
        conn.commit()
        return
    f = got.get(pc)
    if not f or f["lost"] is not False or not f["link"] or f["link"]["state"] != pclink.LINKED or quarantine.holding(pc, row["ssh"]):
        return
    if not repo["enabled"] or _get(conn, merge_worker.TAKEN + key):
        return                                          # 새 집의 끝이 아직 정해지지 않았다
    base = repo["base"] or "main"
    try:
        why = _rewind(conn, left, mark, pc, key, base)
    except farside.Trouble as e:
        why = e.why
    said = re.sub(r"[0-9a-f]*[0-9][0-9a-f]*", "", why)
    if not why:
        if kept := mark.get("kept"):
            rows = _reqs(conn, kept["lost"])
            _alert("돌아온 집을 맞췄다", f"{pc} 의 {key} 기준 브랜치 {base} 에 새 집에 없는 커밋이 {kept['n']}개 있었다. 되감고 관제소 PC 의 {kept['ref']} 에 남겼다. "
                   + (f"그 가운데 머지됐다고 적힌 {len(rows)}건이 새 집에 없다: {_named(rows)}. 아직 다시 등록하지 않았으면 그 브랜치를 다시 등록한다" if rows else
                      "거기서 하던 머지는 새 집이 다시 했으니 보통은 볼 것이 없다"),
                   f"{key} 의 머지 {len(rows)}건이 새 집에 없다 — 다시 등록한다" if rows else f"{pc} 에만 있던 {key} 커밋 {kept['n']}개를 따로 남겼다")
        conn.execute("DELETE FROM setting WHERE key=?", (left,))
        conn.commit()
        return
    if mark.get("why") == said and mark.get("told") != said:
        _alert("돌아온 집을 못 맞췄다", f"{pc} 의 {key} 기준 브랜치 {base} 가 새 집과 다르다. {why}. 그 PC 에서 풀면 다음 점검이 맞춘다", f"{pc} 의 {key} 를 새 집에 못 맞춘다 — 거기서 봐야 한다")
        mark["told"] = said
    _put(conn, left, {**mark, "why": said})


def _reqs(conn, ids):
    import tracker
    return [r for r in (tracker.merge_req(conn, i) for i in ids) if r]


def _named(rows):
    return ", ".join(f"큐 {r['id']}(#{r['issue_id']} {r['branch']})" for r in rows)


def _only_there(conn, key, path, pc, sha, goal):
    """`pc` 에서 착지했다고 적혔는데 되감을 끝 `sha` 에만 있고 새 집의 끝 `goal` 에는 없는 요청들. 브랜치를 다시 등록해 들어간 것은 뺀다."""
    import merge_worker

    def held(row, ref):
        return merge_worker._is_in(path, row, [ref])
    return [r["id"] for r in merge_worker.landed_by(conn, key, pc)
            if merge_worker._gone(path, r, [goal]) and held(r, sha)]


def _rewind(conn, left, mark, pc, key, base):
    """→ 못 맞춘 까닭, 맞췄으면 빈 글. 되감기 앞에 남긴 자리를 `mark["kept"]` 로 적는다. 모든 PC 가 함께 쓰는 저장소는 PC 마다 제 커밋이 있어 되감지 않고 합친다."""
    import errand
    repo = gather._repo(key)
    if gather.shared(repo):
        return gather.lead(key, pc, sec=FOLLOW_SEC)
    sha = gather.pull(key, pc, base, sec=FOLLOW_SEC)["sha"]
    if repo.home:
        gather.pull(key, repo.home, base, sec=FOLLOW_SEC)
    ref = gather._base_ref(repo)
    if not (goal := gather._refs(repo.path, ref).get(ref)):
        return f"새 집의 {base} 를 아직 못 받았다"
    if sha == goal:
        return ""
    ahead = int(gather._git(repo.path, "rev-list", "--count", f"{goal}..{sha}", "--"))
    if not ahead:
        why = gather.lead(key, pc, sec=FOLLOW_SEC)
        return "" if gather.tip(key, pc, base) == goal else why or "그사이 움직였다"
    keep = f"refs/pc/{pc}/left/{sha[:12]}/{base}"
    gather._git(repo.path, "update-ref", keep, sha)
    mark["kept"] = {"n": ahead, "ref": keep, "lost": _only_there(conn, key, repo.path, pc, sha, goal)}
    _put(conn, left, mark)
    gather.push(key, pc, [ref], sec=FOLLOW_SEC)
    try:
        return str(errand.call(pc, "base", {"repo": key, "sha": goal, "back": sha}, timeout=gather.FOLLOW_SEC).get("why") or "")
    except errand.Unsure as e:
        return f"되감았는지 모른다({e.reason})"
    except errand.Refused as e:
        return e.reason


def tell_found(conn):
    """넘겨받은 집이 본 것(`merge_worker.FOUND`)을 알린다."""
    import config
    import merge_worker
    for name, value in conn.execute("SELECT key, value FROM setting WHERE key LIKE ? ORDER BY key", (merge_worker.FOUND + "%",)).fetchall():
        key, job = name.removeprefix(merge_worker.FOUND), json.loads(value)
        olds = " · ".join(job["from"])
        # 배치가 미는 저장소는 두 쪽에 저마다 커밋이 있는 것이 평소 모습이고 그 배치 세션이 합친다
        if job["apart"] and ((config.merge_repo(key) or {}).get("push") or {}).get("how") != "batch":
            _alert(f"{key} 의 기준 브랜치가 갈라졌다", f"{olds} 에서 집을 넘겨받고 원격과 견주니 여기에만 있는 커밋이 {job['apart'][0]}개, 원격에만 있는 커밋이 {job['apart'][1]}개다. "
                   "저절로 합치지 않는다. 사람이 합친 뒤에야 push 가 된다", f"{key} 를 원격과 합쳐야 push 가 된다")
        if rows := _reqs(conn, job["lost"]):
            later = "그 PC 가 켜지면 관제소가 그 커밋을 따로 남기고 다시 알린다"
            with contextlib.suppress(gather.Failed):
                if gather.shared(gather.rows()[key]):
                    later = "모든 PC 가 함께 쓰는 저장소라, 그 PC 가 켜지면 관제소가 그 커밋을 합친다"
            _alert(f"{key} 의 머지 {len(rows)}건을 잃었다", f"{olds} 에서 머지됐다고 적혔는데 새 집에도 원격에도 커밋이 없다: {_named(rows)}. "
                   f"{later}. 급하면 그 브랜치를 다시 등록한다",
                   f"{key} 의 머지 {len(rows)}건이 새 집에 없다 — 다시 등록하거나 옛 PC 를 켠다")
            for r in rows:
                merge_worker._log(conn, r["issue_id"], f"[머지 잃음] {r['branch']} (큐 {r['id']}) — {olds} 에서 집을 옮겼는데 이 머지의 커밋이 새 집에도 원격에도 없다")
        conn.execute("DELETE FROM setting WHERE key=? AND value=?", (name, value))
        conn.commit()


def _tell_taken(conn, _what, _got, now):
    """넘겨받은 집이 본 것을 알리고, 원격과 못 견준 채 오래된 집을 한 번 알린다."""
    import merge_worker
    tell_found(conn)
    for name, value in conn.execute("SELECT key, value FROM setting WHERE key LIKE ? ORDER BY key", (merge_worker.TAKEN + "%",)).fetchall():
        key, job = name.removeprefix(merge_worker.TAKEN), json.loads(value)
        if now - job["at"] > AHEAD_SEC and not job.get("told"):
            _alert(f"{key} 의 머지가 섰다", job.get("why") or f"{' · '.join(job['from'])} 에서 집을 넘겨받은 PC 가 아직 첫 일을 못 했다", f"{key} 의 새 집이 아직 머지를 못 돌린다")
            conn.execute("UPDATE setting SET value=? WHERE key=? AND value=?", (json.dumps({**job, "told": now}, ensure_ascii=False), name, value))     # 알리는 사이에 새 집이 끝냈으면 되살리지 않는다
            conn.commit()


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
