"""팀 머지 큐의 bundle 자리와 끝점 — 팀 콘솔 P5(이슈 #1161, 하위 설계 4 의 4.2~4.4).

제출 bundle(개인 develop 묶음)과 M bundle(머지 실행기가 뜬 M)은 콘솔 디스크를 거쳐 실행기 사이를 오간다. 실행기는
바깥 연결을 받지 않으므로 둘 다 콘솔에 올리고 콘솔에서 받는다. 이 모듈이 받는 것(**팀 모드만**, 실행기 토큰만 —
개인 모드는 콘솔이 이 모듈로 보내지 않아 지금처럼 옛 사슬의 404 다):

- `POST /api/merge/submissions?repo=&base=&head=&src=&commits=&requests=&trigger=` — 본문은 제출 bundle 바이트.
  `team_queue.receive` 로 제출 줄을 만들고 `{"submission": <번호>}`. 열린 제출이 있으면 409(`submission` 에 그 번호).
  `head`·`src` 는 sha, `commits` 는 0 이상 정수, `requests` 는 개인 큐 요청 번호를 쉼표로 이은 글자(비어도 된다),
  `trigger` 는 `team_queue.TRIGGERS` 가운데 하나. `base` 는 등록부의 그 저장소 base 와 같아야 한다 — 착지가
  `refs/heads/<base>` 로 push 하므로, 제출이 다른 브랜치를 가리키게 두지 않는다.
- `GET  /api/merge/submissions/merged?repo=<r>` — 부른 실행기의 개인 큐 요청 가운데 `merged` 이고 아직 제출에 실리지
  않은(`submission` 없음) 것의 `[{"id", "sha"}]`(머지 sha 는 `detail` 의 첫 토큰, 줄인 꼴 그대로). 실행기가 제출 묶음에 든 요청을
  가르는 후보다(결정 T8a — 실행기 머신에는 콘솔 DB 가 없다). 남의 실행기 요청은 내지 않는다.
- `GET  /api/merge/submissions/open?repo=<r>` — 그 저장소의 열린(`waiting`·`approved`·`running`) 제출 번호
  `{"open": [<번호>…]}`. 그 저장소의 머지 실행기만. 머지 실행기가 끝난 제출의 팀 ref(`refs/watchdog/team/s<n>`·`m<n>`)를
  가려 지우는 재료다(4.3 4걸음 — 실패·취소는 콘솔이 정하므로 실행기가 따로 모른다).
- `GET  /api/merge/submissions/<번호>/bundle` — 제출 bundle. 그 저장소의 머지 실행기만.
- `POST /api/merge/submissions/<번호>/m?regate=<k>` — M bundle 올리기. 그 저장소의 머지 실행기만.
- `GET  /api/merge/submissions/<번호>/m[?regate=<k>]` — M bundle. 그 제출의 제출자 실행기만. `regate` 가 없으면
  그 제출의 지금 `regate_count`(게이트 페이로드에 재게이트 횟수가 없다, preflight F8).

본문 상한은 `BUNDLE_MAX`(50MB)이고, 넘는 요청은 콘솔 진입이 본문을 읽지 않고 413 으로 끊는다(뒷그물 — 크기는
bundle 을 뜬 실행기가 먼저 잰다). 글과 알림은 여기서 내지 않는다.

자리는 `BUNDLE_DIR` 아래 `s<번호>.bundle`(제출)과 `s<번호>-m<재게이트 횟수>.bundle`(M)이다. 본문은 임시 이름으로
다 받은 뒤 `os.replace` 로 옮긴다 — 받는 쪽은 반쯤 쓴 파일을 보지 않는다. 착지 예약 중에는 재게이트 횟수가 2 에
머물러 같은 `s<번호>-m2.bundle` 을 나중 M 이 덮는다(T5a) — 받기는 늘 지금 것을 내고, 옛 M 의 게이트 결과는
`team_queue.record_gate` 가 버린다.

제출 줄이 생긴 순간 머지 실행기가 그 제출의 준비를 받아 bundle 을 받으러 올 수 있다. 줄을 만들고 파일을 옮기는
사이를 `_PUBLISH` 하나로 묶고 받기도 같은 락을 거치게 해, 줄은 있는데 파일이 아직 없는 틈을 받기가 보지 않게 한다
(콘솔은 한 프로세스다).

정리(`prune`)는 팀 모드 1분 검사(`executor_api.sweep`)가 부른다. 제출이 끝나고(`landed`·`failed`·`canceled`)
`KEEP_DAYS` 일이 지나면 그 제출의 bundle 들을 지운다 — 기준은 끝난 상태의 `updated` 다(따로 칸을 두지 않는다).
"""
import datetime
import os
import pathlib
import re
import tempfile
import threading

import auth
import tracker

BUNDLE_MAX = 52428800           # 50MB — 제출·M bundle 본문 상한(전역 제약)
KEEP_DAYS = 7                   # 끝난 제출의 bundle 을 두는 날 수
BUNDLE_DIR = os.path.expanduser("~/.watchdog/merge-bundles")
API = auth.MERGE_BUNDLE_API
MERGED_API = API + "/merged"    # 제출 후보(결정 T8a) — 실행기 토큰, GET 만
OPEN_API = API + "/open"        # 열린 제출 번호(4.3 팀 ref 정리) — 그 저장소의 머지 실행기, GET 만
END_STATES = ("landed", "failed", "canceled")
CHUNK = 1024 * 1024

_SHA_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# 개인 큐 `merged` 줄의 머지 sha — `merge_worker` 는 `rev-parse --short` 로 줄여 적는다. 실행기가 git 으로 푼다.
_ABBREV_RE = re.compile(r"[0-9a-f]{7,64}")
_SUB_RE = re.compile(r"^/([0-9]{1,9})/(bundle|m)$")
_FILE_RE = re.compile(r"^s([0-9]+)(?:-m[0-9]+)?\.bundle$")
_TMP_PREFIX = ".upload-"
_PUBLISH = threading.Lock()


class ApiError(Exception):
    def __init__(self, code, msg, **extra):
        super().__init__(msg)
        self.code = code
        self.extra = extra


def owns(path):
    return path == API or path.startswith(API + "/")


def path_for(sid, regate=None):
    """제출 bundle(`regate` 없음) 또는 M bundle(`regate` = 재게이트 횟수)의 자리."""
    name = f"s{int(sid)}.bundle" if regate is None else f"s{int(sid)}-m{int(regate)}.bundle"
    return pathlib.Path(BUNDLE_DIR) / name


# ── 정리 ─────────────────────────────────────────────────────────────────────

def _cutoff(now):
    at = datetime.datetime.strptime(now or tracker._now(), "%Y-%m-%dT%H:%M:%S")
    return at - datetime.timedelta(days=KEEP_DAYS)


def prune(conn, now=None):
    """끝난 지 `KEEP_DAYS` 일 지난 제출의 bundle 과, 그만큼 묵은 받다 만 임시 파일을 지운다 → 지운 파일 수.
    디렉터리에 있는 파일만 본다(제출 표 전체를 훑지 않는다). 줄이 없는 bundle 은 건드리지 않는다."""
    d = pathlib.Path(BUNDLE_DIR)
    if not d.is_dir():
        return 0
    cutoff = _cutoff(now)
    limit = cutoff.strftime("%Y-%m-%dT%H:%M:%S")
    by_sid = {}
    stale_tmp = []
    for f in d.iterdir():
        m = _FILE_RE.match(f.name)
        if m:
            by_sid.setdefault(int(m.group(1)), []).append(f)
        elif f.name.startswith(_TMP_PREFIX):
            try:
                if f.stat().st_mtime < cutoff.timestamp():
                    stale_tmp.append(f)
            except FileNotFoundError:
                pass
    gone = stale_tmp
    if by_sid:
        ph = ",".join("?" * len(by_sid))
        ends = ",".join("?" * len(END_STATES))
        done = [r[0] for r in conn.execute(
            f"SELECT id FROM merge_submission WHERE id IN ({ph}) AND state IN ({ends}) AND updated<?",
            (*by_sid, *END_STATES, limit))]
        gone += [f for sid in done for f in by_sid[sid]]
    n = 0
    for f in gone:
        try:
            f.unlink()
            n += 1
        except FileNotFoundError:
            pass
    return n


# ── 끝점 ─────────────────────────────────────────────────────────────────────

def _one(query, key, *, required=True):
    v = (query.get(key) or [""])[0]
    if required and not v:
        raise ApiError(400, f"{key} 가 비었다")
    return v


def _sha(query, key):
    v = _one(query, key)
    if not _SHA_RE.fullmatch(v):
        raise ApiError(400, f"{key} 는 sha 여야 한다")
    return v


def _requests(text):
    if not text:
        return []
    parts = text.split(",")
    if not all(p.isdecimal() and len(p) <= 9 for p in parts):
        raise ApiError(400, "requests 는 요청 번호를 쉼표로 이은 것이어야 한다")
    return [int(p) for p in parts]


def _regate(query, default):
    v = _one(query, "regate", required=default is None)
    if not v:
        return default
    import team_queue
    if not v.isdecimal() or int(v) > team_queue.REGATE_MAX:
        raise ApiError(400, f"regate 는 0~{team_queue.REGATE_MAX} 이어야 한다")
    return int(v)


def _receive_body(body, length):
    """본문을 `BUNDLE_DIR` 의 임시 파일로 다 받는다 → 그 자리. 끊기면 지우고 400."""
    if length <= 0:
        raise ApiError(400, "bundle 본문이 비었다")
    os.makedirs(BUNDLE_DIR, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=_TMP_PREFIX, suffix=".tmp", dir=BUNDLE_DIR)
    try:
        left = length
        with os.fdopen(fd, "wb") as out:
            while left:
                chunk = body.read(min(CHUNK, left))
                if not chunk:
                    raise ApiError(400, "본문이 끊겼다")
                out.write(chunk)
                left -= len(chunk)
    except BaseException:
        _unlink(tmp)
        raise
    return tmp


def _unlink(p):
    try:
        os.unlink(p)
    except FileNotFoundError:
        pass


def _merge_executor(conn, repo):
    import team_queue
    return team_queue.merge_executor_of(conn, {"key": repo})


def merged_unsubmitted(conn, executor_id, repo):
    """그 실행기·저장소의 `merged` 이고 제출에 아직 실리지 않은 개인 큐 요청 — `[{"id", "sha"}]`, 번호 순. 머지 sha 는
    `detail` 의 첫 토큰이고 `merge_worker` 가 줄여 적은 꼴(`rev-parse --short`, 7자 이상) 그대로 낸다 — 푸는 것은
    실행기의 git 이다(`team_merge_exec.requests_in_bundle`). 16진 7~64자가 아니면(`?` 따위) 뺀다."""
    rows = conn.execute("SELECT id, detail FROM merge_request WHERE executor=? AND repo=? AND state='merged'"
                        " AND submission IS NULL ORDER BY id", (executor_id, repo)).fetchall()
    out = []
    for rid, detail in rows:
        sha = ((detail or "").split() or [""])[0]
        if _ABBREV_RE.fullmatch(sha):
            out.append({"id": rid, "sha": sha})
    return out


def _submission(conn, sid):
    sub = tracker.sub_get(conn, sid)
    if sub is None:
        raise ApiError(404, f"없는 제출: {sid}")
    return sub


def _upload(conn, eid, uid, query, body, length):
    import repos
    import team_queue
    repo = _one(query, "repo")
    row = repos.get(conn, repo)
    if row is None:
        raise ApiError(404, f"등록되지 않은 저장소: {repo}")
    base = _one(query, "base")
    if base != row["base"]:
        raise ApiError(400, f"base 가 등록부({row['base']})와 다르다: {base}")
    head, src = _sha(query, "head"), _sha(query, "src")
    commits = _one(query, "commits")
    if not commits.isdecimal() or len(commits) > 9:
        raise ApiError(400, "commits 는 0 이상 정수여야 한다")
    requests = _requests(_one(query, "requests", required=False))
    trigger = _one(query, "trigger")
    if trigger not in team_queue.TRIGGERS:
        raise ApiError(400, f"trigger 는 {'·'.join(team_queue.TRIGGERS)} 중 하나여야 한다")
    tmp = _receive_body(body, length)
    try:
        with _PUBLISH:
            try:
                sid = team_queue.receive(conn, executor_id=eid, user_id=uid, repo=repo, base=base, head_sha=head,
                                         src_origin_sha=src, commits=int(commits), requests=requests,
                                         trigger=trigger, bundle_name="")
            except team_queue.Conflict as e:
                raise ApiError(409, str(e), submission=e.submission)
            dest = path_for(sid)
            os.replace(tmp, dest)
            tracker.sub_set(conn, sid, bundle=dest.name)
    finally:
        _unlink(tmp)
    return 200, {"submission": sid}


def _put_m(sub, query, body, length):
    if sub["state"] not in ("approved", "running"):
        raise ApiError(409, f"끝난 제출이다: #{sub['id']} {sub['state']}")
    k = _regate(query, None)
    tmp = _receive_body(body, length)
    try:
        with _PUBLISH:
            os.replace(tmp, path_for(sub["id"], k))
    finally:
        _unlink(tmp)
    return 200, {"submission": sub["id"], "regate": k}


def _file(path):
    with _PUBLISH:                       # 줄을 만들고 파일을 옮기는 중이면 끝날 때까지 기다린다
        if not path.is_file():
            raise ApiError(404, f"bundle 이 없다: {path.name}")
    return 200, path


def handle(method, path, query, principal, *, body=None, length=0):
    """`(HTTP 코드, 응답)`. 응답은 JSON 사전이거나, 받기면 내줄 bundle 의 `pathlib.Path` 다. `body` 는 POST 본문을
    읽을 파일 꼴(콘솔의 `rfile`), `length` 는 그 길이(상한은 진입이 이미 갈랐다). `query` 는 `parse_qs` 사전."""
    if getattr(principal, "via", "") != "executor" or not principal.executor_id:
        return 401, {"error": "실행기 토큰이 필요하다"}
    eid = principal.executor_id
    conn = tracker.connect()
    try:
        if path == API:
            if method != "POST":
                raise ApiError(405, "제출 올리기는 POST 다")
            return _upload(conn, eid, principal.user_id, query, body, length)
        if path == MERGED_API:
            if method != "GET":
                raise ApiError(405, "머지된 요청 목록은 받기만 한다")
            return 200, {"merged": merged_unsubmitted(conn, eid, _one(query, "repo"))}
        if path == OPEN_API:
            if method != "GET":
                raise ApiError(405, "열린 제출 목록은 받기만 한다")
            repo = _one(query, "repo")
            if eid != _merge_executor(conn, repo):
                raise ApiError(403, "그 저장소의 머지 실행기만 본다")
            ph = ",".join("?" * len(tracker.SUB_OPEN_STATES))
            return 200, {"open": [r[0] for r in conn.execute(
                f"SELECT id FROM merge_submission WHERE repo=? AND state IN ({ph}) ORDER BY id",
                (repo, *tracker.SUB_OPEN_STATES))]}
        m = _SUB_RE.match(path[len(API):])
        if not m:
            raise ApiError(404, f"없는 끝점: {path}")
        sub = _submission(conn, int(m.group(1)))
        what = m.group(2)
        if what == "bundle":
            if method != "GET":
                raise ApiError(405, "제출 bundle 은 받기만 한다")
            if eid != _merge_executor(conn, sub["repo"]):
                raise ApiError(403, "그 저장소의 머지 실행기만 받는다")
            return _file(path_for(sub["id"]))
        if method == "POST":
            if eid != _merge_executor(conn, sub["repo"]):
                raise ApiError(403, "그 저장소의 머지 실행기만 올린다")
            return _put_m(sub, query, body, length)
        if eid != sub["executor"]:
            raise ApiError(403, "그 제출의 제출자 실행기만 받는다")
        return _file(path_for(sub["id"], _regate(query, sub["regate_count"])))
    except ApiError as e:
        return e.code, {"error": str(e), **e.extra}
    finally:
        conn.close()
