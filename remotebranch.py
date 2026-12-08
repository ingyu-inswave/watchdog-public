"""ref 전체 목록·팀원 판정·목록 소속 대조·손맛 값(이슈 #1374 — spec 5.6·5.8, 결정 28·29·38·40).

찾기 목록과 목록 소속 대조는 `gitlog.REV_RE` 거르기 **앞의** `for-each-ref` 전체를 쓴다 —
`codeview._branches` 는 `REV_RE` 에 안 맞는 이름을 빼서 `origin/for-kabangcard(SpringBoot3)` 같은
괄호 든 원격이 찾기 칸에 걸리지 않는다. `REV_RE` 는 넓히지 않는다(결정 38): 괄호 든 이름은 이
저장소 목록에 정확히 있을 때만 연다(`listed`). 이 모듈은 `codeview` 를 import 하지 않는다 —
`codeview` 가 이것을 import 한다.
"""
import datetime
import os
import re
import time
from dataclasses import dataclass

import gitlog
import ui

# ── 손맛 값(spec 5.8) — 한 곳에 둔다. JS 는 `data-*` 로 받는다 ──────────────────────
FIND_DELAY_MS = 0           # 거르기 지연 — 사용자 원문 「즉시」
FILE_FIND_DELAY_MS = 150    # 파일 찾기 요청 지연
FILE_FIND_MIN = 2           # 파일 찾기 최소 글자
FILE_FIND_ROWS = 8          # 파일 결과 줄 수
OPEN_ROWS = 5               # 묶음마다 펼친 줄 수(옛 `codeview.LANDING_OPEN_ROWS`)
FIND_OPEN_ROWS = 8          # 거를 때 펼친 줄 수
COMMIT_ROWS = 5             # 변경 화면 커밋 줄 수
FIND_OTHER_MAX = 60         # 칠 때 「다른 브랜치」 상한
LIST_FILTER_MIN = 20        # 「이 목록 거르기」가 서는 파일 수
DONE_HOLD_MS = 1000         # 끝 화면에 머무는 시간
STALE_SEC = 600             # 「오래됨」 기준 — 받기 캐시 60초의 열 배
SEEN_HISTORY = 20           # 본 기록 이력(브랜치마다)
COUNTS_MAX = 500            # 본 뒤 셈 캐시 상한(쌍)
LSREMOTE_TTL = 60           # `ls-remote` 캐시(초)
FILES_MAX = 300             # 파일 목록 상한(`gitlog.MAX_FILES` 와 같다)
POLL_MS = 1000              # 진행 화면·받기 상태 다시 읽기
FOLD_OTHER = 15             # 「다른 브랜치」 접이 수
SEEN_RETRY_MS = 2000        # 본 뒤 셈 「세는 중」 칸을 다시 묻는 간격(결정 81 「빠진 것만 2초 뒤 다시」)
SEEN_RETRY_MAX = 5          # 그 다시 묻기의 상한 — 본 커밋을 못 찾는 브랜치는 늘 빠지므로 끝없이 묻지 않는다
POLL_ERR_MAX = 5            # 진행 화면·받기 상태 읽기가 실패(끊김·5xx)한 뒤 다시 읽는 상한 — 간격은 `POLL_MS` 의 두 배씩

TRUNKS = ("main", "master", "develop", "HEAD")

# `codeview._REF_FMT` 다섯 칸 + 작성자·전체 이름. 전체 이름은 원격(`refs/remotes/`)인지 가른다 —
# `refname:short` 만으로는 `origin/x` 라는 로컬 브랜치와 원격이 안 갈린다.
_REF_FMT = ("%(refname:short)%1f%(objectname)%1f%(committerdate:iso-strict)%1f%(subject)%1f%(symref)"
            "%1f%(authorname)%1f%(refname)")
_REFS_TTL_SEC = 30
_REFS_CACHE = {}            # repo_path → (만료 monotonic, [RefRow])
_ME_TTL_SEC = 60
_ME_CACHE = {}              # repo_path → (만료 monotonic, user.name) — 이슈 #20060 판 4(요청마다 4번 묻던 값)
_COMMON_DIRS = {}           # repo_path → git common dir(찾은 것만) — 폴더마다 바뀌지 않는다(이슈 #20060 판 4)

# 목록 소속 대조에 넘길 수 있는 이름의 꼴 — `REV_RE` 의 부분 글자에 괄호만 더한 단일형이다(결정 38
# 「괄호 든 이름」). 그 밖의 글자(공백·`;`·`$`·한글 …)가 든 이름은 목록을 읽지도 않고 닫는다 — 「규약
# 밖이면 git 0회」 그물(`test_gitlog`·`test_codeview` 의 BAD_REVS)을 그대로 지키려는 것이다.
# `(?!-)` 로 `-` 시작(옵션 주입)을 잃지 않는다.
_LISTABLE_RE = re.compile(r"^(?!-)(?:[A-Za-z0-9_/^~()-]|\.(?!\.)){1,120}$")


@dataclass(frozen=True)
class RefRow:
    name: str       # refname:short — 로컬 `develop`, 원격 `origin/x`
    sha: str
    at: str         # 커밋 시각(iso-strict)
    subject: str
    author: str
    remote: bool
    short: str      # 원격이면 리모트 이름(`origin/`)을 뺀 이름, 로컬이면 name 그대로


def all_refs(spec):
    """`refs/heads`·`refs/remotes` 전부를 커밋 시각 역순으로. symref 줄(`origin/HEAD`)만 뺀다 —
    `REV_RE` 로 거르지 않는다. 저장소 경로별 30초 메모. 실패는 `gitlog.GitError`."""
    path = spec["path"]
    now = time.monotonic()
    hit = _REFS_CACHE.get(path)
    if hit and hit[0] > now:
        return hit[1]
    raw = gitlog._git(path, "for-each-ref", "--sort=-committerdate", f"--format={_REF_FMT}",
                      "refs/heads", "refs/remotes")
    rows = []
    for line in raw.splitlines():
        f = line.split("\x1f")
        if len(f) < 7 or f[4]:                                   # symref 는 뺀다
            continue
        name, full = f[0], f[6]
        remote = full.startswith("refs/remotes/")
        short = full[len("refs/remotes/"):].split("/", 1)[-1] if remote else name
        rows.append(RefRow(name=name, sha=f[1], at=f[2], subject=f[3], author=f[5],
                           remote=remote, short=short))
    _REFS_CACHE[path] = (now + _REFS_TTL_SEC, rows)
    return rows


def invalidate(path=None):
    """메모 비우기 — 받기 뒤에 부른다. `path` 가 없으면 전부."""
    if path is None:
        _REFS_CACHE.clear()
    else:
        _REFS_CACHE.pop(path, None)


def me(spec):
    """그 저장소의 `user.name`. 못 읽으면 "". 읽은 값만 저장소 경로마다 60초 기억한다(못 읽은 것은 다음에 다시 묻는다)."""
    path = spec["path"]
    now = time.monotonic()
    hit = _ME_CACHE.get(path)
    if hit and hit[0] > now:
        return hit[1]
    try:
        rc, out, _err = gitlog._run(path, "config", "user.name")
    except gitlog.GitError:
        return ""
    if rc != 0:
        return ""
    who = out.strip()
    _ME_CACHE[path] = (now + _ME_TTL_SEC, who)
    return who


def reset_memos():
    """바뀌지 않는다고 기억한 값(`user.name`·git common dir)을 비운다 — 같은 경로에서 그 값을 바꾸는 시험용."""
    _ME_CACHE.clear()
    _COMMON_DIRS.clear()


def _split(spec, rows):
    """(팀원, 내 원격) — 결정 28. 원격이고 trunk 밖이고 같은 이름 로컬이 없는 줄을 작성자로 가른다.
    `me` 가 빈 값이면 팀원으로 단정하지 않고 모두 내 원격 쪽에 둔다."""
    rows = all_refs(spec) if rows is None else rows
    local = {r.name for r in rows if not r.remote}
    who = me(spec)
    mates, mine = [], []
    for r in rows:
        if not r.remote or r.short in TRUNKS or r.short in local:
            continue
        (mates if who and r.author != who else mine).append(r)
    return mates, mine


def teammates(spec, rows=None):
    return _split(spec, rows)[0]


def mine_remote(spec, rows=None):
    return _split(spec, rows)[1]


def is_remote_only(spec, name):
    """결정 73 — `origin/*` 이고 같은 이름 로컬이 없다(trunk 포함 — 기준 자신은 호출부가 거른다)."""
    if not (name or "").startswith("origin/"):
        return False
    try:
        rows = all_refs(spec)
    except gitlog.GitError:
        return False
    local = {r.name for r in rows if not r.remote}
    return any(r.remote and r.name == name for r in rows) and name[len("origin/"):] not in local


def listed(spec, name):
    """`name` 이 이 저장소 ref 목록의 이름과 정확히 같다(목록 소속 대조, 결정 38). `-` 로 시작하거나
    괄호 든 단일형 꼴이 아니면 목록을 읽지 않고 False. 목록을 못 읽어도 False(닫힌다)."""
    if not name or not _LISTABLE_RE.match(name):
        return False
    try:
        return any(r.name == name for r in all_refs(spec))
    except gitlog.GitError:
        return False


def _git_common_dir(path):
    """그 폴더의 git common dir, 못 찾으면 "". 찾은 값은 프로세스 동안 기억한다(못 찾은 것은 다시 묻는다)."""
    hit = _COMMON_DIRS.get(path)
    if hit:
        return hit
    rc, out, _err = gitlog._run(path, "rev-parse", "--git-common-dir")
    if rc != 0 or not out.strip():
        return ""
    d = out.strip()
    d = d if os.path.isabs(d) else os.path.join(path, d)
    _COMMON_DIRS[path] = d
    return d


def _fetched_in(gitdir, name):
    """`<gitdir>/logs/refs/remotes/<name>` 끝에서부터 메시지가 `fetch` 로 시작하는 첫 줄의 시각(로컬 iso 초) 또는 ""."""
    log = os.path.join(gitdir, "logs", "refs", "remotes", *name.split("/"))
    try:
        with open(log, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return ""
    for line in reversed(lines):
        head, _tab, msg = line.partition("\t")
        if not msg.startswith("fetch"):
            continue
        parts = head.split()
        if len(parts) < 2:
            continue
        try:
            ts = int(parts[-2])
        except ValueError:
            continue
        return datetime.datetime.fromtimestamp(ts).isoformat(timespec="seconds")
    return ""


def fetches_since(spec, name, iso):
    """결정 31 설명 줄의 「그 뒤 이 콘솔이 N번 받았고(시각들)」 — 원격 추적 ref `name` 의 reflog 에서 메시지가
    `fetch` 로 시작하고 시각이 `iso`(로컬 iso 초) 뒤인 줄의 시각들(오래된 것 → 새것). 그 ref 를 옮긴 받기만 든다.
    목록에 있는 원격 이름만 파일을 연다. 못 읽으면 []."""
    since = _epoch(iso)
    try:
        if not since or not any(r.remote and r.name == name for r in all_refs(spec)):
            return []
        gitdir = _git_common_dir(spec["path"])
    except gitlog.GitError:
        return []
    if not gitdir:
        return []
    log = os.path.join(gitdir, "logs", "refs", "remotes", *name.split("/"))
    try:
        with open(log, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        head, _tab, msg = line.partition("\t")
        parts = head.split()
        if not msg.startswith("fetch") or len(parts) < 2:
            continue
        try:
            ts = int(parts[-2])
        except ValueError:
            continue
        if ts > since:
            out.append(datetime.datetime.fromtimestamp(ts).isoformat(timespec="seconds"))
    return out


def fetched_at(spec, name):
    """결정 29 — 원격 추적 ref 의 reflog(`<git-common-dir>/logs/refs/remotes/<name>`) 맨 끝에서부터
    메시지가 `fetch` 로 시작하는 첫 줄의 시각(로컬 iso 초). 없으면 "". 목록에 있는 원격 이름만
    파일을 연다 — 입력이 경로가 되지 않게."""
    return fetched_map(spec, [name]).get(name, "")


def fetched_map(spec, names):
    """`fetched_at` 여럿을 한 번에 — {이름: 시각}(목록에 없는 이름은 빠진다). `git-common-dir` 은 한 번만 묻는다
    (/o·랜딩이 원격 줄 수백 개를 그린다)."""
    try:
        remote = {r.name for r in all_refs(spec) if r.remote}
        want = [n for n in names if n in remote]
        if not want:
            return {}
        gitdir = _git_common_dir(spec["path"])
    except gitlog.GitError:
        return {}
    if not gitdir:
        return {}
    return {n: _fetched_in(gitdir, n) for n in want}


def _epoch(raw):
    dt, _has_time = ui._parse_ts(raw)
    return dt.timestamp() if dt is not None else 0.0


def sort_teammates(rows, *, fresh, ahead, fetched):
    """결정 29 — 방금 받음(`fresh`) → 본 뒤 올라온 것(`ahead`) → 받은 시각(`fetched[name]`, 없으면
    커밋 시각) 내림차순."""
    return sorted(rows, key=lambda r: (r.name not in fresh, r.name not in ahead,
                                       -_epoch(fetched.get(r.name) or r.at)))


def when(raw, *, now=None):
    """결정 40 — 「오늘 HH:MM · 어제 HH:MM · MM-DD HH:MM」(해가 다르면 연도를 붙인다). 못 읽으면 원문."""
    dt, has_time = ui._parse_ts(raw)
    if dt is None or not has_time:
        return ui.fmt_dt(raw, now=now)
    now = now or datetime.datetime.now()
    days = (now.date() - dt.date()).days
    if days == 0:
        return dt.strftime("오늘 %H:%M")
    if days == 1:
        return dt.strftime("어제 %H:%M")
    return ui.fmt_dt(raw, now=now)
