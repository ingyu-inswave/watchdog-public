"""받기 번호·상태·결과(이슈 #1374 — spec 5.3, 결정 16·17·64·65·88·94, C28).

받기는 머지 큐와 **같은 명령**(`git fetch -q origin`, `--prune` 없음 — 결정 64)이고 같은 저장소별 캐시
(`merge-push-pending-<키>`, 60초 SWR)를 함께 쓴다. 받기 한 번은 늘 `merge_queue.push_pending` 의 fetch
한 줄을 지나 여기 `fetch` 로 온다 — 그래서 `push_pending_cached`(/merge 화면)·`push_pending_peek`(열 때 받기 `kick` —
이슈 목록·`/code`·`/o`·원격 변경 화면 — 와 머지 큐 조각)·`handle_push`(push 단추, 캐시 없음)·`fetch_now`(「가져오기」)가 모두 **한 수열**로 센다.

기록은 메모리에만 둔다(저장소마다 번호·성공 시각·시도 시각·실패 한 줄·마지막 받기 하나의 결과). 이력은
남기지 않는다 — 콘솔이 다시 켜지면 번호가 0 부터라 옛 `fetched=` 문장은 서지 않는다(결정 17).
이 모듈은 `merge_queue`·`codeview` 를 머리에서 import 하지 않는다(`merge_queue` 가 이것을 import 하고,
`codeview` 는 화면 조각을 `SCREENS` 에 등록한다) — 쓰는 자리에서 함수 안 import 한다.
"""
import datetime
import hashlib
import os
import threading
from dataclasses import dataclass, field

import cache
import config
import gitlog
import remotebranch
import ui

TTL_SEC = 60                # = merge_queue.PUSH_PENDING_TTL(시험이 같음을 잰다)
_FETCH_ARGS = ("fetch", "-q", "origin")
_ERR_MAX = 160

_MU = threading.Lock()      # _STATE·_LOCKS 를 지킨다(짧게만 쥔다)
_LOCKS = {}                 # repo_key → 받기 잠금(같은 저장소 받기를 줄 세운다)
_STATE = {}                 # repo_key → dict(no, ok_at, tried_at, err, miss_at, held_at, head, fail_head, running, result)
_HEAD_PATHS = {}            # 폴더 → `FETCH_HEAD` 자리(찾은 것만) — 폴더마다 바뀌지 않는다(이슈 #20060 판 4, 요청마다 12번 묻던 값)

# `screen` 이름 → 조각 함수(repo_key, 질의 dict) → JSON 에 더할 칸. /o·랜딩·변경 화면이 import 때 등록한다.
SCREENS = {}


@dataclass(frozen=True)
class Result:
    """마지막 받기 하나 — 끝이 바뀐 원격(`changed`)·새로 생긴 원격(`new`), 이름은 `origin/x` 꼴."""
    no: int = 0
    changed: list = field(default_factory=list)
    new: list = field(default_factory=list)
    how: str = ""           # "open"(열 때 받기·머지 큐) · "now"(「가져오기」)
    at: str = ""            # 받기가 끝난 시각
    ok: bool = False

    def __getitem__(self, i):                      # 앞 네 칸은 튜플처럼도 읽힌다
        return (self.no, self.changed, self.new, self.how)[i]


def _now():
    return datetime.datetime.now()


def _iso(dt):
    return dt.isoformat(timespec="seconds")


def _reset():
    """메모리 기록 비우기 — 콘솔 재시작과 같다(시험용)."""
    with _MU:
        _STATE.clear()
        _LOCKS.clear()
    _HEAD_PATHS.clear()


def _st(repo_key):
    """그 저장소의 기록(_MU 를 쥔 채 부른다)."""
    return _STATE.setdefault(repo_key, {"no": 0, "ok_at": "", "tried_at": "", "err": "", "miss_at": "", "held_at": "",
                                        "head": "", "fail_head": "", "running": False, "result": Result()})


def _lock(repo_key):
    with _MU:
        return _LOCKS.setdefault(repo_key, threading.Lock())


def _tips(path):
    """`refs/remotes/origin/*` 끝 — {`origin/x`: sha}, 커밋 시각 역순. 못 뜨면 None. **`runner` 로 뜨지 않는다** —
    머지 큐 시험이 `_git` 호출 순서(fetch, rev-list)를 잰다. 없는 경로는 git 을 띄우지 않는다."""
    if not path or not os.path.isdir(path):
        return None
    try:
        rc, out, _err = gitlog._run(path, "for-each-ref", "--sort=-committerdate",
                                    "--format=%(refname)%1f%(objectname)%1f%(symref)", "refs/remotes/origin")
    except gitlog.GitError:
        return None
    if rc != 0:
        return None
    tips = {}
    for line in out.splitlines():
        f = line.split("\x1f")
        if len(f) < 3 or f[2] or not f[0].startswith("refs/remotes/"):
            continue                                       # symref(origin/HEAD) 는 뺀다
        tips[f[0][len("refs/remotes/"):]] = f[1]
    return tips


def _first_line(text):
    line = next((x.strip() for x in (text or "").splitlines() if x.strip()), "")
    return line[:_ERR_MAX]


def fetch(repo_key, path, runner, *, wait=None):
    """받기 한 번 — `runner(path, "fetch", "-q", "origin")` 의 (rc, 출력)을 그대로 돌려준다.

    저장소별 잠금 안에서 앞 끝을 뜨고 → 「받는 중」 → 받기(ref 잠금 충돌이면 한 번 더) → 뒤 끝을 뜨고 →
    번호 +1·시각·결과를 적고 → ref 메모를 비운다. `runner` 가 던지면 실패로 적고 그대로 던진다
    (`push_pending` 이 받아 fail-open 으로 접는다).

    `wait`(초)를 주면 다른 받기가 쥔 잠금을 그만큼만 기다린다 — 사람이 요청을 붙들고 있는 길(저장소 점검, 이슈 #20028)의 몫이다.
    못 쥐면 못 받은 것으로 적고 `TimeoutError` 다. 기다리는 사이 그 받기가 성공했으면 방금 받은 것이라 다시 받지 않는다."""
    lock, asked = _lock(repo_key), _iso(_now())
    if not lock.acquire(blocking=False):
        if not lock.acquire(timeout=-1 if wait is None else max(0, wait)):
            with _MU:
                st = _st(repo_key)
                st["miss_at"] = st["miss_at"] or _iso(_now())
            raise TimeoutError("다른 받기가 끝나지 않았다")
        if wait is not None and state(repo_key)["ok_at"] >= asked:
            lock.release()
            return 0, ""
    try:
        before = _tips(path)
        head = _fetch_head(path)
        got_at = _written_at(head)                          # 실패한 받기가 `FETCH_HEAD` 를 비우므로 치기 전에 읽는다
        with _MU:
            st = _st(repo_key)
            if st["miss_at"] and got_at > max(st["miss_at"], st["fail_head"]):
                st["miss_at"] = ""                          # 못 받은 뒤 콘솔 밖에서 받았다 — 이번에 실패하면 여기서 새로 센다
            st["held_at"] = (st["held_at"] if st["miss_at"] else max(st["ok_at"], got_at)) or got_at
            st["running"], st["head"] = True, head
        rc, out, exc = 1, "", None
        try:
            rc, out = runner(path, *_FETCH_ARGS)
            if rc != 0 and "cannot lock ref" in (out or ""):
                rc, out = runner(path, *_FETCH_ARGS)
        except BaseException as e:                          # noqa: BLE001 — 적고 다시 던진다
            exc = e
        after = _tips(path)
        changed, new = [], []
        if before is not None and after is not None:
            changed = [n for n, sha in after.items() if n in before and before[n] != sha]
            new = [n for n in after if n not in before]
        now = _iso(_now())
        ok = exc is None and rc == 0
        with _MU:
            st = _st(repo_key)
            st["no"] += 1
            st["tried_at"] = now
            if ok:
                st["ok_at"], st["err"], st["miss_at"], st["fail_head"] = now, "", "", ""
            else:
                st["fail_head"] = _written_at(head)         # ref 잠금 실패는 `FETCH_HEAD` 를 채운 채 남긴다 — 밖에서 받은 것이 아니다
                st["miss_at"] = st["miss_at"] or now
                st["err"] = _first_line(f"{exc.__class__.__name__}: {exc}" if exc is not None else out) \
                    or f"종료코드 {rc}"
            st["result"] = Result(no=st["no"], changed=changed, new=new, how="open", at=now, ok=ok)
            st["running"] = False
        remotebranch.invalidate(path)
        if exc is not None:
            raise exc
        return rc, out
    finally:
        lock.release()


def miss(repo_key):
    """`(못 받기 시작한 시각, 그때 들고 있던 것을 받은 시각)` — 마지막 성공 뒤 첫 실패다. 못 받은 적이 없으면 `("", "")`. 이 시각 뒤에
    로컬 `origin/*` 을 읽은 값은 모두 그 전에 받아 둔 것이다. 이 콘솔 밖(사람의 터미널)에서 그 뒤에 받았으면 못 받은 것이 아니다.
    git 을 부르지 않는다 — 화면을 그리는 길이 부른다."""
    with _MU:
        st = _STATE.get(repo_key)
        got = (st["miss_at"], st["held_at"], st["head"], st["fail_head"]) if st else ("", "", "", "")
    return ("", "") if not got[0] or _written_at(got[2]) > max(got[0], got[3]) else got[:2]


def state(repo_key):
    """{"state": run|ok|fail|none, "fetch_no", "ok_at", "tried_at", "err"} — 메모리 기록 그대로."""
    with _MU:
        st = _STATE.get(repo_key)
        if st is None:
            return {"state": "none", "fetch_no": 0, "ok_at": "", "tried_at": "", "err": ""}
        if st["running"]:
            kind = "run"
        elif not st["no"]:
            kind = "none"
        else:
            kind = "ok" if st["result"].ok else "fail"
        return {"state": kind, "fetch_no": st["no"], "ok_at": st["ok_at"], "tried_at": st["tried_at"],
                "err": st["err"]}


def result(repo_key):
    with _MU:
        st = _STATE.get(repo_key)
        return st["result"] if st else Result()


def _fetch_head(path):
    """그 폴더의 `FETCH_HEAD` 자리, 못 찾으면 빈 글. 찾은 자리는 프로세스 동안 기억한다(못 찾은 것은 다시 묻는다)."""
    if not path or not os.path.isdir(path):
        return ""
    hit = _HEAD_PATHS.get(path)
    if hit:
        return hit
    try:
        rc, out, _err = gitlog._run(path, "rev-parse", "--git-path", "FETCH_HEAD")
    except gitlog.GitError:
        return ""
    p = out.strip()
    if rc != 0 or not p:
        return ""
    p = p if os.path.isabs(p) else os.path.join(path, p)
    _HEAD_PATHS[path] = p
    return p


def _written_at(head):
    """`FETCH_HEAD` 를 쓴 시각 — 실패한 받기는 그 파일을 비우고 끝나므로 빈 파일은 받은 적이 없는 것으로 친다."""
    try:
        st = os.stat(head)
    except OSError:
        return ""
    return _iso(datetime.datetime.fromtimestamp(st.st_mtime)) if st.st_size else ""


def _fetch_head_at(path):
    return _written_at(_fetch_head(path))


def last_ok_at(repo_key, path):
    """결정 65 — 메모리의 마지막 성공 시각, 없으면(재시작 직후) `FETCH_HEAD` 수정 시각, 그것도 없으면 ""."""
    return state(repo_key)["ok_at"] or _fetch_head_at(path)


def age_sec(repo_key, path):
    at = last_ok_at(repo_key, path)
    dt, _has_time = ui._parse_ts(at)
    return None if dt is None else (_now() - dt).total_seconds()


def kick(repo_key):
    """열 때 받기(결정 16) — 캐시가 60초보다 낡았거나 없으면 뒤에서 받는다. GET 을 붙잡지 않는다."""
    import merge_queue
    merge_queue.push_pending_peek(repo_key)


def fetch_now(repo_keys):
    """「가져오기」 — 저장소마다 같은 캐시 키를 동기로 다시 채운다(끝날 때까지 기다린다). {키: 받기 번호}."""
    import merge_queue
    out = {}
    for k in repo_keys:
        if config.merge_repo(k) is None:
            continue
        cache.cached(merge_queue.push_pending_key(k), lambda k=k: list(merge_queue.push_pending(k)),
                     fresh=True, ttl=TTL_SEC)
        with _MU:
            st = _STATE.get(k)
            if st and st["result"].no == st["no"] and st["no"]:
                r = st["result"]
                st["result"] = Result(no=r.no, changed=r.changed, new=r.new, how="now", at=r.at, ok=r.ok)
            out[k] = st["no"] if st else 0
    return out


# ── 화면 글 ─────────────────────────────────────────────────────────────────

_SPIN = '<span class="msr spin" aria-hidden="true">progress_activity</span>'


def _path(repo_key):
    spec = config.merge_repo(repo_key)
    return spec["path"] if spec else ""


def _hm(raw):
    """결정 40 꼴에서 「오늘 」만 뗀 시각 — 괄호 안·「HH:MM 에 받은」 자리."""
    return remotebranch.when(raw, now=_now()).removeprefix("오늘 ")


def status_html(repo_key, *, notes=True):
    """결정 88 의 상태 글 하나 — 받는 중 / 「마지막 받기 <상대>(<시각>)」(10분 넘으면 「오래됨」 알약).
    `notes` 면 그 아래 줄(받는 중 안내, 실패면 결정 65 의 주의 줄)을 함께 낸다 — /o 맨 위 상태 줄은 notes,
    팀원 묶음 소제목은 글만(`notes=False`). 상대 시각 칸은 `.fsrel[data-at]` 이라 쪽이 1분마다 다시 적는다."""
    st = state(repo_key)
    ok_at = last_ok_at(repo_key, _path(repo_key))
    if st["state"] == "run":
        out = f'<span class="fst">{_SPIN}origin 에서 받는 중</span>'
        if notes:
            below = (f"아래는 {ui.esc(_hm(ok_at))} 에 받은 목록이다" if ok_at else "아래는 받아 둔 목록이다")
            out += f'<p class="fsnote" role="status">{below} — 끝나면 이 자리에서 바뀐다</p>'
        return out
    if ok_at:
        rel = ui.ago(ok_at, now=_now())
        out = (f'<span class="fst" title="이 콘솔이 origin 에서 마지막으로 받기에 성공한 시각">마지막 받기 '
               f'<span class="fsrel" data-at="{ui.esc(ok_at)}">{ui.esc(rel)}</span>({ui.esc(_hm(ok_at))})</span>')
        age = age_sec(repo_key, _path(repo_key))
        if age is not None and age > remotebranch.STALE_SEC:
            out += " " + ui.pill("warn", "오래됨")
    else:
        out = '<span class="fst">받은 기록이 없다</span>'
    if notes and st["state"] == "fail":
        kept = f"아래는 {ui.esc(_hm(ok_at))} 에 받아 둔 판이다" if ok_at else "아래는 이 장비에 받아 둔 판이다"
        out += (f'<p class="fsfail" role="status" title="{ui.esc(st["err"])}">{ui.icon("warning")}'
                f'origin 에 못 닿았다({ui.esc(remotebranch.when(st["tried_at"], now=_now()))} 시도). {kept}</p>')
    return out


def parse_fetched(raw):
    """`"edge:12,claude:3"` → {"edge": 12, "claude": 3}. 등록 밖 키·숫자 아닌 값은 버린다."""
    out = {}
    for part in (raw or "").split(","):
        k, sep, n = part.partition(":")
        if sep and n.isdigit() and config.merge_repo(k) is not None:
            out[k] = int(n)
    return out


def _change_link(repo_key, name):
    import codeview
    short = name.split("/", 1)[-1]
    return f'<a href="{ui.esc(ui.base() + codeview.url(repo_key, name, "changes"))}">{ui.esc(short)}</a>'


def sentence_html(repo_key, fetched_no, *, ahead_count=0):
    """결정 17 의 결과 문장 — `fetched_no` 가 그 저장소의 마지막 받기 번호일 때만. 열 때 받기는 팀원 브랜치가
    움직였을 때만. 실패한 받기는 문장 없이 상태 글의 주의 줄이 말한다. `ahead_count` 는 「본 뒤 올라온 것」
    수(부르는 화면이 센다) — 바뀐 것이 없을 때 그 수가 어디서 왔는지 한 마디를 붙인다."""
    r = result(repo_key)
    if fetched_no is None or not r.no or r.no != fetched_no or not r.ok:
        return ""
    spec = config.merge_repo(repo_key)
    mates, mine = set(), set()
    if spec is not None:
        try:
            rows = remotebranch.all_refs(spec)
            mates = {x.name for x in remotebranch.teammates(spec, rows)}
            mine = {x.name for x in remotebranch.mine_remote(spec, rows)}
        except gitlog.GitError:
            pass
    n = sum(1 for x in r.changed if x in mates)
    m = sum(1 for x in r.new if x in mates)
    if r.how != "now" and not (n or m):
        return ""
    how = "가져오기" if r.how == "now" else "열 때 받기"
    head = f"<b>받았다 — {ui.esc(remotebranch.when(r.at, now=_now()))}({how})</b>. "
    moved = list(r.changed) + list(r.new)
    if moved:
        names = ", ".join(_change_link(repo_key, x) + ("(내 것)" if x in mine else "") for x in moved[:3])
        if len(moved) > 3:
            names += f" 외 {len(moved) - 3}개"
        body = f"이번 받기로 커밋이 온 팀원 브랜치 {n}개. 끝이 바뀐 원격 브랜치: {names}"
        if m:
            body += f". 처음 받은 팀원 브랜치 {m}개"
    else:
        body = "이번 받기로 끝이 바뀐 원격 브랜치는 없다"
        if ahead_count:
            body += f" — 아래 「본 뒤 올라온 것 {int(ahead_count)}개」는 그 앞 받기들로 온 것이다"
    return f'<p class="fsres" role="status">{ui.icon("check_circle")}{head}{body}</p>'


# ── origin 에서 지워짐 ──────────────────────────────────────────────────────

def _short(branch):
    b = branch or ""
    return b[len("origin/"):] if b.startswith("origin/") else b


def _gone_key(repo_key, short):
    return f"rv-lsremote-{repo_key}-{hashlib.sha1(short.encode()).hexdigest()[:12]}"


def gone(repo_key, branch):
    """결정 64 — `git ls-remote --heads origin refs/heads/<브랜치>` 를 60초 SWR 로. 출력이 비면 True, 있으면
    False. 아직 값이 없거나(뒤에서 묻는 중) 물음이 실패했으면 None — 판정하지 않는다."""
    spec = config.merge_repo(repo_key)
    short = _short(branch)
    if spec is None or not short or not remotebranch._LISTABLE_RE.match(short):
        return None
    path = spec["path"]

    def ask():
        try:
            rc, out, _err = gitlog._run(path, "ls-remote", "--heads", "origin", f"refs/heads/{short}",
                                        timeout=30)
        except gitlog.GitError:
            return {"ok": False}
        return {"ok": rc == 0, "empty": not out.strip()}
    got = cache.cached_nowait(_gone_key(repo_key, short), ask, ttl=remotebranch.LSREMOTE_TTL)
    if not got or not isinstance(got[0], dict) or not got[0].get("ok"):
        return None
    return bool(got[0].get("empty"))


# ── 주소 몸 ─────────────────────────────────────────────────────────────────

def state_json(q):
    """GET `/code/fetch-state` 몸 — (code, dict). `repo` 를 모르면 404. 끝났고 `fetch_no > since` 면
    `SCREENS[screen]` 의 조각 칸을 덧붙인다(받는 중에는 조각이 없다)."""
    first = lambda k: (q.get(k) or [""])[0]  # noqa: E731
    key = first("repo")
    if config.merge_repo(key) is None:
        return 404, {"error": "모르는 저장소"}
    raw = first("since")
    since = int(raw) if raw.isdigit() else 0
    obj = state(key)
    fn = SCREENS.get(first("screen"))
    if fn is not None and obj["state"] in ("ok", "fail") and obj["fetch_no"] > since:
        try:
            obj.update(fn(key, q))
        except Exception as e:                              # noqa: BLE001 — 조각 하나가 상태 JSON 을 죽이지 않게
            obj["frag_err"] = _first_line(f"{e.__class__.__name__}: {e}")
    return 200, obj


def _with_fetched(back, value):
    """`back` 의 질의에서 옛 `fetched` 를 걷고 `fetched=<value>` 를 붙인다 — 다른 칸은 글자 그대로."""
    head, hsep, frag = back.partition("#")
    path, _qsep, query = head.partition("?")
    keep = [p for p in query.split("&") if p and p.split("=", 1)[0] != "fetched"]
    if value:
        keep.append(f"fetched={value}")
    return path + ("?" + "&".join(keep) if keep else "") + (hsep + frag)


def handle_post(form):
    """POST `/code/fetch` 몸 — 받기가 끝날 때까지 기다린 뒤 돌아갈 앱 경로(`fetched=<키>:<번호>,…`).
    `repo` 가 없으면 등록 저장소 모두, `back` 은 `auth.safe_next` 를 그대로 지나는 값만(아니면 `/code`)."""
    import auth
    raw_back = (form.get("back") or [""])[0]
    back = raw_back if raw_back and auth.safe_next(raw_back) == raw_back else "/code"
    repo = (form.get("repo") or [""])[0]
    keys = [repo] if repo else list(config.MERGE_REPOS)
    got = fetch_now(keys)
    return _with_fetched(back, ",".join(f"{k}:{n}" for k, n in got.items()))
