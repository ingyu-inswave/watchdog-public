"""main 이 빨갛거나 배포를 되돌렸을 때의 수리 이슈 하나(이슈 #20121, 설계서 6절).

부르는 쪽은 둘이다. `maincheck` 는 종류 `tests`, 머지 워커는 종류 `deploy` 로 부른다. 종류마다 칸이 따로라 서로 막지 않는다.

기록 파일 하나(`~/.watchdog/main-check.json`)에 두 프로세스가 쓴다. 그래서 고칠 때마다 잠그고 읽어 고쳐 갈아 끼운다(`update`). 이 잠금은
쓰는 순간만 쥔다 — 전체 시험을 도는 내내 쥐는 잠금은 `maincheck` 의 다른 파일이다. 이슈를 여닫는 동안은 종류마다 잠금을 하나 더 쥔다(`_one`).

어느 순간에 죽어도(배치의 시한은 SIGKILL 이다) 다음 부름이 이어 한다. 명령을 치기 전에 할 일을 칸에 적고 끝난 뒤에 지운다: 만들기 전에는 번호
없는 칸(`issue` 가 None), 띄우거나 사람을 부르기 전에는 `todo`.

이슈는 읽기 전용으로만 본다. 만들기와 띄우기, 로그, 알림은 모두 관제소 명령(`config.CLI_BIN`)이 한다. `main-check` 는 아직 배포되지 않은
main 의 코드로 돌 수 있어, 여기서 DB 를 쓰기로 열면 배포가 되돌린 스키마를 라이브 DB 에 깐다.
"""
import contextlib
import fcntl
import json
import os
import re
import sqlite3
import subprocess
import time
from typing import NamedTuple

import config
import deploymark
import scope
import tracker
import wdhome

DEFAULT_STATE = wdhome.path("main-check.json")      # 쓰는 쪽이 `~` 를 편다
KINDS = ("tests", "deploy")
REPO_KEY = "watchdog"
SAME_LIMIT = 3              # 같은 시험으로 이 번째 수리 이슈는 띄우지 않는다
SEEN_SEC = 7 * 86400        # 시험의 횟수는 초록을 지나도 이만큼 남는다 — 바로 지우면 빨강과 초록을 오가는 시험이 세션을 끝없이 부른다
CLI_TIMEOUT_SEC = 180       # `issue-launch` 가 판 짜기 권고에 두 번 보내면 90초씩이다
GIT_TIMEOUT_SEC = 60
NAMES_SHOWN = 5


def _now():
    return int(time.time())


# ── 기록 ──────────────────────────────────────────────────────────────

def load(path):
    """기록 → dict. 없거나 깨졌으면 빈 dict 다(첫 실행으로 다룬다)."""
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def update(path, change):
    """기록을 잠그고 읽어 `change(dict)` 로 고친 뒤 갈아 끼운다. 도중에 죽어도 앞 기록이 온전히 남는다."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".lock", "a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        state = load(path)
        change(state)
        text = json.dumps(state, ensure_ascii=False, indent=1)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)


def slot(state, kind):
    """그 종류의 수리 칸, 없으면 빈 dict. `issue`(만드는 중이면 None), `title`, `body`(만들 때까지만), `tests`, `blamed`,
    `sha`, `at`(만들기 시작한 시각), `prev`(앞 수리 이슈), 그리고 아직 안 한 일 `todo`(`launch` 띄우기, `stop` 사람 부르기, 다 했으면 없다)."""
    return (state.get("fix") or {}).get(kind) or {}


def _seen(state, kind):
    """`{시험: [수리 이슈 수, 마지막으로 센 시각]}`. 시험 수리의 횟수는 `SEEN_SEC` 이 지나면 없는 것이다."""
    got = (state.get("seen") or {}).get(kind) or {}
    return {k: v for k, v in got.items() if kind != "tests" or _now() - v[1] <= SEEN_SEC}


def _put(path, kind, new, count=()):
    """칸을 바꾸고 `count` 의 횟수를 하나씩 올린다(한 번의 쓰기)."""
    def change(s):
        seen = _seen(s, kind)
        seen.update({k: [seen.get(k, [0])[0] + 1, _now()] for k in count})
        s.setdefault("seen", {})[kind] = seen
        s.setdefault("fix", {})[kind] = new
    update(path, change)


@contextlib.contextmanager
def _one(path, kind):
    """그 종류를 여닫는 일은 한 번에 하나다 — 두 프로세스가 같은 `todo` 를 보고 두 번 띄우지 않게. 죽으면 저절로 풀린다."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(f"{path}.{kind}.lock", "a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield


# ── 이슈의 처지(읽기만) ───────────────────────────────────────────────

class Look(NamedTuple):
    open: list          # 열려 있는 이슈들 — 수리 이슈, 또는 그것을 이어받은 후속
    reqs: list          # 그 이슈들의 머지 요청
    launched: bool      # 수리 이슈에 세션이 뜬 적 있나
    held: bool          # 사람이 수리 이슈를 보류로 두었나


@contextlib.contextmanager
def _db():
    conn = config._registry_ro(safe=True)
    if conn is None:
        raise sqlite3.OperationalError("관제소 DB 가 없다")
    try:
        yield conn
    finally:
        conn.close()


def _look(issue):
    """못 읽으면 `sqlite3.Error`. 「인계」로 닫힌 이슈는 그 후속이 같은 일을 쥐고 있으니 후속까지 따라간다."""
    is_open, reqs, ahead = [], [], [issue]
    with _db() as conn:
        rows = {r["id"]: r for r in tracker.track_of(conn, issue)}
        held = rows.get(issue, {}).get("state") == "hold"
        while ahead:
            i = ahead.pop(0)
            reqs += tracker.merge_reqs_for(conn, i)
            row = rows.pop(i, None)
            if row and row["state"] != "done":
                is_open.append(i)
            elif row and row["end_kind"] == "인계":
                ahead += [c for c, r in rows.items() if r["parent_id"] == i]
        return Look(is_open, reqs, bool(tracker.sessions_for(conn, issue)), held)


def _number(old):
    """칸의 이슈 번호. 만드는 중에 죽었거나 답을 잃은 칸이면 그때부터 같은 제목으로 생긴 이슈를 찾는다, 없으면 None."""
    if old["issue"] is not None:
        return old["issue"]
    with _db() as conn:
        got = tracker.recent_by_title(conn, old["title"], within_sec=_now() - old["at"])
        return None if got == old["prev"] else got          # `prev` 는 이미 아는 앞 수리 이슈다


def _landed_after(req, sha):
    """머지된 요청이 `sha` 에 안 들어 있나. 못 재면 들어 있다고 본다 — 다른 저장소에 들어간 수리(개인 플러그인)가 그렇다."""
    merged = re.match(r"[0-9a-f]{4,40}\b", req["detail"] or "")
    path = (config.merge_repo(req["repo"]) or {}).get("path")
    if not merged or not path:
        return False
    try:
        p = subprocess.run(["git", "-C", path, "merge-base", "--is-ancestor", merged[0], sha], capture_output=True,
                           timeout=GIT_TIMEOUT_SEC)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return p.returncode == 1


def _in_hand(look, sha):
    """아직 그 이슈의 일인가 — 열려 있거나, 닫혔지만 그 머지 요청이 줄에 있거나 `sha` 뒤에 들어왔다."""
    return bool(look.open) or any(r["state"] in tracker.MERGE_OPEN_STATES or (r["state"] == "merged" and _landed_after(r, sha))
                                  for r in look.reqs)


def _deployed(sha):
    """`sha` 를 담은 배포가 끝까지 지나 지금 떠 있으면 그 배포의 커밋, 아니면 "". 미완 표식이 있으면 되돌린 자리이거나 확인을 못 지난 자리이고,
    커밋 안 한 변경이 섞인 배포는 main 이 뜬다는 말이 아니다."""
    mark = deploymark.read()
    path = (config.merge_repo(REPO_KEY) or {}).get("path")
    if not mark or not path or mark["dirty"] or deploymark.pending():
        return ""
    got = deploymark.deployed_split(path, mark["sha"], [sha])
    return mark["sha"] if got and sha in got[0] else ""


# ── 관제소 명령 ───────────────────────────────────────────────────────

def _run(argv):
    """부른 세션의 id 를 물려주지 않는다 — 손으로 돌린 세션의 이슈와 요건에 수리 이슈가 달리거나 요건을 물으며 거절된다."""
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
    return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                          timeout=CLI_TIMEOUT_SEC, env=env)


def _cli(run, name, *args):
    """(됐나, stdout, 안 된 까닭 한 줄)."""
    try:
        p = (run or _run)([os.path.join(os.path.expanduser(config.CLI_BIN), name), *args])
    except (OSError, subprocess.SubprocessError) as e:
        return False, "", f"{name}: {type(e).__name__}: {e}"[:300]
    return p.returncode == 0, p.stdout or "", " ".join((p.stderr or "").split())[:300] or f"{name} 종료코드 {p.returncode}"


def _tell(run, title, body, issue=None):
    """사람을 부른다. 누르면 머지 큐 화면의 「main 점검」이 열린다 — 자동 수리 이슈는 이슈 목록이 아니라 그 자리에 선다(이슈 #20277).
    5분 tick(`tick._mainfix_told`)이 이 주소와 이슈 번호로 원장에서 찾아 같은 막힘을 두 번 알리지 않는다."""
    _cli(run, "notify", title, "--body", body, "--kind", "ask", "--prio", "4",
         "--url", f"{config.OPS_SVC_BASE}{scope.list_url('/merge', REPO_KEY)}#main-{REPO_KEY}",
         *(("--issue", str(issue)) if issue else ()))


def few(names, n=NAMES_SHOWN):
    return ", ".join(names[:n]) + (f" 외 {len(names) - n}건" if len(names) > n else "")


def revert_note():
    """수리 이슈 본문의 「할 일」에 붙는 한 문단 — 머지를 되돌려도 그 이슈의 코드 단계는 「쓸 수 있음」 그대로라 로그로만 안다."""
    return ("머지를 되돌렸으면 그 머지의 이슈에 한 줄을 남긴다. 안 남기면 그 이슈는 코드가 들어가 있는 것으로 보인다: "
            f"`{config.CLI_BIN}/issue-log <되돌린 이슈> \"머지를 되돌렸다 — <되돌린 커밋>, <까닭>\"`")


# ── 여는 일과 비우는 일 ───────────────────────────────────────────────

def open_fix(kind, title, body, tests, sha, *, state_path, blamed=(), run=None):
    """`sha` 에서 난 고장의 수리 이슈를 하나만 둔다 → `{"issue": 번호 또는 None, "did": 무엇을 했나}`.

    - `kept` 앞 수리 이슈나 그 후속이 아직 그 일을 쥐고 있다(`_in_hand`). `noted` 는 거기에 새로 진 시험을 로그로 더한 것이다.
    - `new` 만들고 띄웠다. 앞 수리가 들어왔는데 또 지거나, 머지 없이 닫혔거나, 다른 시험이 진다.
    - `stop` 같은 시험으로 세 번째부터라 만들기만 하고 사람을 불렀다. 이슈를 열어 두어야 다음 차례들이 `kept` 로 조용하다.
    - `failed` 만들거나 띄우지 못해 사람을 불렀다. `issue` 가 None 이면 다시 부르면 된다.

    `tests` 는 시험 이름들이고, 비었으면(`deploy`) 종류 하나를 시험 하나처럼 센다. `blamed` 는 탓한 머지의 이슈 번호들이다."""
    if kind not in KINDS:
        raise ValueError(f"모르는 종류다: {kind!r}")
    tests = list(dict.fromkeys(tests))
    with _one(state_path, kind):
        old = slot(load(state_path), kind)
        if old:
            try:
                old, look = _find(kind, old, state_path)
            except sqlite3.Error as e:
                _tell(run, "수리 이슈를 못 열었다", f"앞 수리 이슈의 상태를 못 읽었다({e}) — {title}", old["issue"])
                return {"issue": None, "did": "failed"}
            if look and _in_hand(look, sha):
                return {"issue": old["issue"], "did": _keep(kind, old, look, tests, sha, state_path, run)}
        nth = 1 + max(_seen(load(state_path), kind).get(k, [0])[0] for k in tests or [kind])
        new = {"issue": None, "title": title, "body": body, "tests": tests, "sha": sha, "at": _now(),
               "prev": old.get("issue") or old.get("prev"), "blamed": list(dict.fromkeys(blamed)),
               "todo": "stop" if nth >= SAME_LIMIT else "launch"}
        _put(state_path, kind, new)
        return _make(kind, new, state_path, run)


def resume(kind, *, state_path, run=None):
    """앞 부름이 죽거나 콘솔에 못 닿아 남긴 일을 마저 한다 → `did`, 할 것이 없으면 None. 배포 수리는 다음 되돌림이 있어야 다시 불리니
    `main-check` 가 차례마다 이것으로 챙긴다. 그 커밋이 그새 배포됐으면 칸을 비운다 — 손으로 친 배포는 `settle` 을 안 부르고, 그대로 두면
    이미 풀린 고장의 세션이 뜬다."""
    if not slot(load(state_path), kind):
        return None
    with _one(state_path, kind):
        old = slot(load(state_path), kind)
        up = _deployed(old["sha"]) if old and kind == "deploy" else ""
        if up:
            _clear(kind, old, f"콘솔 배포가 지났다 — {up[:12]}", state_path, run)
            return None
        if not old.get("todo"):
            return None
        try:
            old, look = _find(kind, old, state_path)
        except sqlite3.Error:
            return None
        return _rest(kind, old, look, state_path, run) if look else _make(kind, old, state_path, run)["did"]


def _find(kind, old, state_path):
    """(번호를 채운 칸, `Look`). 만들어진 이슈가 없으면 `Look` 이 None 이다."""
    issue = _number(old)
    if issue is None:
        return old, None
    if old["issue"] is None:
        old = {**old, "issue": issue, "body": None}
        _put(state_path, kind, old, old["tests"] or [kind])
    return old, _look(issue)


def _make(kind, new, state_path, run):
    """번호 없는 칸의 이슈를 만들고 `todo` 를 한다 → `open_fix` 의 결과."""
    title = new["title"]
    _ok, out, why = _cli(run, "issue-new", title, "--size", "S", "--tags", f"repo:{REPO_KEY},{tracker.REPAIR_TAG}",
                       "--body", new["body"])      # 자동 수리 이슈 꼬리표(이슈 #20277) — 이슈 목록에서 빠진다
    made = re.match(r"#(\d+)\b", out)
    if not made:
        _tell(run, "수리 이슈를 못 만들었다", f"{title} — {why}")
        return {"issue": None, "did": "failed"}
    new = {**new, "issue": int(made[1]), "body": None}
    _put(state_path, kind, new, new["tests"] or [kind])
    return {"issue": new["issue"], "did": _finish(kind, new, state_path, run)}


def _keep(kind, old, look, tests, sha, state_path, run):
    """앞 수리 이슈가 쥐고 있다 → `did`. 새로 진 시험을 적고, 앞 부름이 못 끝낸 일이 있으면 마저 한다.

    배포 수리는 이번에 되돌린 커밋으로 바꿔 적는다 — 그 앞 커밋을 손으로 배포한 것은 이번 고장이 풀린 것이 아니다(`_deployed`)."""
    if kind == "deploy" and sha and sha != old["sha"]:
        old = {**old, "sha": sha}
        _put(state_path, kind, old)
    did, fresh = "kept", [t for t in tests if t not in old["tests"]]
    if fresh:
        to = look.open[0] if look.open else old["issue"]
        ok, _out, _why = _cli(run, "issue-log", str(to), f"[main 빨강] {sha[:12]} 에서 새로 진다: {few(fresh)}")
        did = "noted" if ok else "failed"
        if ok:
            old = {**old, "tests": old["tests"] + fresh}
            _put(state_path, kind, old, fresh)
    return _rest(kind, old, look, state_path, run) or did


def _rest(kind, old, look, state_path, run):
    """칸에 남은 `todo` 를 한다 → `did`, 할 것이 없으면 None. 이미 닫혔거나, 사람이 보류로 두었거나, 세션이 있으면(띄운 뒤 적기 전에 죽었거나
    사람이 띄웠다) 지우기만 한다."""
    if not old.get("todo"):
        return None
    if old["issue"] in look.open and not look.launched and not look.held:
        return _finish(kind, old, state_path, run)
    _put(state_path, kind, {**old, "todo": None})
    return None


def _finish(kind, new, state_path, run):
    """만든 이슈를 탓한 이슈에 알리고 `todo` 를 한다 → `did`. 여기서 죽으면 `todo` 가 남아 다음 부름이 처음부터 다시 한다."""
    issue, title = new["issue"], new["title"]
    for who in new["blamed"]:
        _cli(run, "issue-log", str(who), f"[수리 이슈] #{issue} {title} — 이 이슈의 머지를 까닭으로 본다({new['sha'][:12]})")
    if new["todo"] == "stop":
        _tell(run, "같은 수리가 되풀이된다 — 사람이 봐야 한다",
              f"같은 고장의 수리 이슈가 {SAME_LIMIT}번째거나 그 뒤라 세션을 띄우지 않았다: {title}", issue)
        did = "stop"
    else:
        ok, _out, why = _cli(run, "issue-launch", str(issue))
        if not ok:
            _tell(run, "수리 세션을 못 띄웠다", f"{why} — {title}", issue)
        did = "new" if ok else "failed"
    _put(state_path, kind, {**new, "todo": None})
    return did


def settle(kind, line, *, state_path, run=None):
    """그 종류의 고장이 풀렸다 → 비운 수리 이슈 번호, 칸이 비어 있었으면 None. 그 일을 쥔 이슈가 열려 있으면 `line` 을 로그로 남긴다.

    배포 수리는 횟수도 비운다. 시험 수리의 횟수는 남아 `SEEN_SEC` 뒤에 없어진다."""
    if not slot(load(state_path), kind):
        return None
    with _one(state_path, kind):
        return _clear(kind, slot(load(state_path), kind), line, state_path, run)


def _clear(kind, old, line, state_path, run):
    """`settle` 의 몸 — 그 종류의 잠금을 쥔 채 부른다."""
    issue, is_open = old.get("issue"), []
    try:
        issue = _number(old) if old else None
        is_open = _look(issue).open if issue else []
    except sqlite3.Error:
        pass                                                # 로그를 못 남겨도 풀린 것은 풀린 것이다
    for i in is_open:
        _cli(run, "issue-log", str(i), line)

    def change(s):
        s.get("fix", {}).pop(kind, None)
        if kind == "deploy":
            s.get("seen", {}).pop(kind, None)
    update(state_path, change)
    return issue
