"""repos — 저장소 등록부·선언 읽기·검증·명세 조립·폴더 신뢰(팀 콘솔 P1, 이슈 #1153).

하위 설계 3(team-repos)의 3·4·7절을 코드로 옮긴다. 표(`repo`·`executor_repo`)는 `tracker.SCHEMA` 에
있고 읽고 쓰는 곳은 이 파일 하나다.

불변식:
- 선언은 **base 브랜치의 머지된 커밋본에서만** 읽는다(`git show <origin/base 끝 sha>:<자리>`).
  작업본·세션 브랜치 파일은 읽지 않는다 — 선언 속 명령은 무인으로 도니, 머지 리뷰를 안 거친
  글이 명령을 바꾸면 안 된다(4.1).
- 선언이 깨지면 그 저장소를 막는다. 마지막 정상본으로 계속 돌지 않는다(결정 R6) — 그래서
  `executor_repo.manifest_text` 에는 깨진 원문을 그대로 남긴다.
- 해제는 `enabled = 0` 이다. 행을 지우지 않는다(머지 기록·이슈 로그가 키를 가리킨다).
- 덮기 칸은 `gate.remote` 의 `config`·`off`·`sem` 문자열 셋뿐이고 **값은 읽지 않는다**(옛 remote-run 자리, 판 6 에서 걷었다 —
  사이트 설정에 남은 옛 줄이 저장소를 막지 않게 받기만 한다). 선언 속 명령은 덮지 못한다.
- `trusted` 는 DB 를 열지 않는다 — DB 없이 도는 CLI(`bin/repo bind`)도 부른다.
- 이 파일에는 특정 저장소 키나 개인 경로를 적지 않는다(새 핵심 파일 그물).
"""
import contextlib
import copy
import functools
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import tomllib

import cache
import config
import driver
import mirror
import repo_jobs
import teamrange
import tracker

KEY_RE = tracker.PROJECT_KEY_RE
DEFAULT_MANIFEST = ".watchdog/repo.toml"


def min_manifest(base="main"):
    """선언의 가장 작은 꼴(다섯 줄) — 화면의 안내와 새 이슈의 글이 같이 쓴다. 시험이 검증기에 넣어 본다. 시험 명령은 남의 저장소에
    있다고 짐작할 수 없어 예와 함께 바꾸라는 주석을 단다(이슈 #20089 작업 5)."""
    return f'schema = 1\n[repo]\nbase = "{base}"\n[gate]\ncmd = ["make", "test"]   # 머지 전에 돌릴 이 저장소의 시험 명령으로 바꾼다\n'


MIN_MANIFEST = min_manifest()
GIT_TIMEOUT = 15

# git 인자로 들어가는 값 — `-` 로 시작하면 옵션으로 읽히고, 공백·`:` 은 `<rev>:<path>` 를 흐린다.
_BASE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
# `action = "plugin"` 의 `run` — `<플러그인>.<잡 키>`. 플러그인 이름은 `plugin_registry.NAME_RE` 꼴.
_PLUGIN_RUN_RE = re.compile(r"^[a-z][a-z0-9_]*\.[A-Za-z0-9][A-Za-z0-9_-]*$")

NO_PATH = "이 실행기에 경로가 없다 — watchdog repo bind <경로>"

# 「저장소 없음」 표지(이슈 #20179) — 태그 `repo:none`. 표지는 저장소가 없다는 사실을 말하고, 그런 세션은 중립 작업
# 폴더(`config.NEUTRAL_DIR`)에서 뜬다(`launch_path`). 키 정규식을 통과하므로 예약어로 막는다 — 대소문자만 달라도 막는
# 까닭은 태그 거르기가 대소문자를 안 가려서다.
NO_REPO = "none"
NO_REPO_NAME = "저장소 없음"
# 이슈 없는 줄(이슈 없는 세션·권한 요청)의 범위 키(이슈 #20179 판 3) — 메뉴 숫자를 범위별로 나눌 때만 쓴다. 저장소 키 규칙(`KEY_RE`)에
# 안 맞아 등록 키와 안 겹치고, 「저장소 없음」(`NO_REPO`)·「안 정함」(빈 키)과도 다르다. 판정(`repo_key_for`)은 이 값을 내지 않는다.
NO_ISSUE = "-"
NO_ISSUE_NAME = "이슈 없음"


def reserved_key(key):
    """등록 키로 못 쓰는 키인가 — 「저장소 없음」 표지(`NO_REPO`)."""
    return isinstance(key, str) and key.lower() == NO_REPO


# ------------------------------------------------------------------ 등록부

def get(conn, key):
    r = conn.execute("SELECT * FROM repo WHERE key=?", (key,)).fetchone()
    return dict(r) if r else None


def rows(conn, *, enabled_only=False):
    """등록 순(rowid). 순서가 곧 「첫 키」라 기본 저장소가 등록 순을 따른다."""
    sql = "SELECT * FROM repo" + (" WHERE enabled=1" if enabled_only else "") + " ORDER BY rowid"
    return [dict(r) for r in conn.execute(sql)]


def add(conn, key, *, github, base, label="", project_key="", manifest_path=DEFAULT_MANIFEST, commit=True):
    """등록. 키 형식 위반·중복·빈 base·모르는 프로젝트는 ValueError. `commit=False` 면 부른 쪽이 연 트랜잭션 안에 남긴다."""
    if not isinstance(key, str) or not KEY_RE.fullmatch(key):
        raise ValueError(f"저장소 키 형식이 아니다: {key!r}")
    if reserved_key(key):
        raise ValueError(f"{key} 는 「{NO_REPO_NAME}」 표지라 저장소 키로 못 쓴다")
    if not isinstance(base, str) or not _BASE_RE.match(base):
        raise ValueError(f"base 브랜치 이름이 아니다: {base!r}")
    if not manifest_path or not isinstance(manifest_path, str):
        raise ValueError("선언 파일 자리가 비었다")
    pid = None
    if project_key:
        p = tracker.project_get(conn, project_key)
        if not p:
            raise ValueError(f"없는 프로젝트: {project_key}")
        pid = p["id"]
    if get(conn, key):
        raise ValueError(f"이미 등록된 저장소: {key}")
    now = tracker._now()
    conn.execute(
        "INSERT INTO repo (key, label, github, base, project_id, manifest_path, created, updated)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (key, label or "", github or "", base, pid, manifest_path, now, now))
    if commit:
        conn.commit()
    return get(conn, key)


def set_enabled(conn, key, on, *, commit=True):
    cur = conn.execute("UPDATE repo SET enabled=?, updated=? WHERE key=?",
                       (1 if on else 0, tracker._now(), key))
    if commit:
        conn.commit()
    if not cur.rowcount:
        raise ValueError(f"등록되지 않은 저장소: {key}")


def set_default(conn, project_key, repo_key):
    """프로젝트의 기본 저장소. 빈 `repo_key` 는 지정을 푼다."""
    p = tracker.project_get(conn, project_key)
    if not p:
        raise ValueError(f"없는 프로젝트: {project_key}")
    if repo_key and not get(conn, repo_key):
        raise ValueError(f"등록되지 않은 저장소: {repo_key}")
    conn.execute("UPDATE project SET default_repo=?, updated=? WHERE id=?",
                 (repo_key or "", tracker._now(), p["id"]))
    conn.commit()


# 「머지 안 받음」 주소 — 거절 응답에 그대로 실리고 사람이 열 주소라 http(s) 만 받는다(`issue.support_url` 과 같은 이유).
_REDIRECT_RE = re.compile(r"^https?://[^\s]+$")


def merge_redirect(conn, key):
    """「머지 안 받음」 주소(이슈 #1165 A6). 빈 값이면 머지 요청을 받는다 — 등록 행이 없어도 빈 값이다.
    값이 있으면 머지 요청만 거절한다(`merge_queue.handle_request_api`). 열람·잡·경로는 이 값을 보지 않는다."""
    r = conn.execute("SELECT merge_redirect FROM repo WHERE key=?", (key,)).fetchone()
    return (r["merge_redirect"] or "") if r else ""


def set_merge_redirect(conn, key, url):
    """「머지 안 받음」을 건다. 빈 `url` 은 푼다. 등록되지 않은 키·http(s) 가 아닌 주소는 ValueError."""
    url = (url or "").strip()
    if url and not _REDIRECT_RE.match(url):
        raise ValueError(f"http(s) 주소가 아니다: {url!r}")
    cur = conn.execute("UPDATE repo SET merge_redirect=?, updated=? WHERE key=?",
                       (url, tracker._now(), key))
    conn.commit()
    if not cur.rowcount:
        raise ValueError(f"등록되지 않은 저장소: {key}")


def set_home(conn, key, pc, *, commit=True):
    """저장소의 집을 정하고 적은 이름을 돌려준다(이슈 #20676). 빈 이름과 관제소 PC 의 이름은 빈 글로 적는다 — 관제소 PC 의 이름은 사람이 바꿀 수
    있고, 다른 PC 가 없는 구성에는 그 이름이 없다. 모르는 PC 와 등록되지 않은 저장소는 ValueError. 도는 머지가 있나는 부르는 쪽이 본다."""
    pc = (pc or "").strip()
    if pc:
        r = conn.execute("SELECT ssh FROM pc WHERE name=?", (pc,)).fetchone()
        if not r:
            raise ValueError(f"없는 PC: {pc}")
        if r["ssh"] == "local":
            pc = ""
    cur = conn.execute("UPDATE repo SET home=?, updated=? WHERE key=?", (pc, tracker._now(), key))
    if commit:
        conn.commit()
    if not cur.rowcount:
        raise ValueError(f"등록되지 않은 저장소: {key}")
    return pc


def _er(conn, key, executor_id):
    r = conn.execute("SELECT * FROM executor_repo WHERE executor_id=? AND repo_key=?",
                     (executor_id, key)).fetchone()
    return dict(r) if r else None


def bind(conn, key, executor_id, local_path, *, trusted=None, base="", commit=True):
    """`executor_repo` 행을 만들거나 경로를 바꾼다. 경로가 바뀌면 `manifest_sha` 를 비워 다음 탐침이
    선언을 다시 읽게 한다. `trusted` 를 주면(실행기가 로컬에서 잰 값) 함께 적는다. `base` 는 등록된 기본 브랜치가 비어 있을
    때만 채운다(팀 서버가 보낸 행, 이슈 #20028 결정 55). `commit=False` 면 부른 쪽이 연 트랜잭션 안에 남긴다."""
    if not get(conn, key):
        raise ValueError(f"등록되지 않은 저장소: {key}")
    path = (local_path or "").strip()
    old = _er(conn, key, executor_id)
    if old is None:
        conn.execute("INSERT INTO executor_repo (executor_id, repo_key, local_path) VALUES (?, ?, ?)",
                     (executor_id, key, path))
    elif old["local_path"] != path:
        conn.execute("UPDATE executor_repo SET local_path=?, manifest_sha='' "
                     "WHERE executor_id=? AND repo_key=?", (path, executor_id, key))
    if trusted is not None:
        conn.execute("UPDATE executor_repo SET trusted=? WHERE executor_id=? AND repo_key=?",
                     (1 if trusted else 0, executor_id, key))
    if base:
        conn.execute("UPDATE repo SET base=?, updated=? WHERE key=? AND base=''", (base, tracker._now(), key))
    if commit:
        conn.commit()


# `git@github.com:o/n.git` · `ssh://git@github.com/o/n.git` · `https://github.com/o/n(.git)` — 늘 GitHub 인 꼴.
_GH_RE = re.compile(r"^(?:git@github\.com:|ssh://git@github\.com/|https?://github\.com/)"
                    r"([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", re.IGNORECASE)
# ssh 별칭의 scp 꼴 `[<사용자>@]<별칭>:o/n(.git)`(이슈 #1267 T4 — `~/.ssh/config` 의 `Host github-team-merge` 처럼 키를
# 가르는 별칭). 별칭은 점 없는 두 글자 이상이다 — 점이 든 이름은 진짜 호스트(`git@gitlab.com:`)이고 한 글자는 드라이브(`C:`)다.
# 점 없는 이름이 늘 GitHub 인 것은 아니다(`git@nas:team/proj.git`) — `ssh -G` 로 풀어 github.com 일 때만 GitHub 다(`_alias_host`).
_ALIAS_RE = re.compile(r"^(?:[\w.-]+@)?([A-Za-z0-9_-]{2,}):(?!//)([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")
# 그 밖의 GitHub 주소 — 사용자·토큰(`https://<토큰>@github.com/…`)·포트·`git://`·`www.` 가 붙은 꼴. 경로만 쓰므로 주소의
# 자격 증명은 정체성에 들어가지 않는다.
_GH_HOSTS = ("github.com", "www.github.com")
_GH_SCHEMES = ("http", "https", "ssh", "git", "git+ssh", "ssh+git")
_GH_PATH_RE = re.compile(r"^/?([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


@functools.lru_cache(maxsize=64)
def _ssh_hostname(alias):
    """ssh 별칭 → `ssh -G <별칭>` 이 말하는 실제 호스트(소문자). ssh 가 없거나 실패하면 None(못 쟀다).

    `ssh -G` 는 설정만 풀어 찍고 접속하지 않는다. 설정에 없는 이름은 그 이름 그대로가 hostname 이다. `-` 로 시작하는 별칭은
    옵션으로 읽히므로 띄우지 않는다."""
    if alias.startswith("-"):
        return None
    try:
        p = subprocess.run(["ssh", "-G", alias], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    for line in (p.stdout or "").splitlines():
        key, _, val = line.strip().partition(" ")
        if key.lower() == "hostname" and val.strip():
            return val.strip().lower()
    return None


def _alias_host(alias):
    """별칭 판별기의 기본값 — 시험은 `resolve=` 로 주거나 루트 conftest 가 이 이름을 덮어 ssh 를 띄우지 않는다."""
    return _ssh_hostname(alias)


def github_name(url, resolve=None):
    """원격 주소 → 주소에 적힌 대소문자 그대로의 `owner/name`(화면 이름의 재료, 이슈 #20028 결정 10). 모르는 꼴이면 빈 문자열.

    `resolve` 는 ssh 별칭 → 호스트(None 은 못 쟀다) 판별기다. 안 주면 `_alias_host`(`ssh -G`)."""
    url = (url or "").strip()
    m = _GH_RE.match(url)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    if "://" in url:
        import urllib.parse
        try:
            u = urllib.parse.urlsplit(url)
            u.port                                              # 잘못된 포트는 ValueError
        except ValueError:
            return ""
        if u.scheme.lower() in _GH_SCHEMES and (u.hostname or "").lower() in _GH_HOSTS:
            m = _GH_PATH_RE.match(u.path)
            return f"{m.group(1)}/{m.group(2)}" if m and u.path.startswith("/") else ""
        return ""
    m = _SCP_RE.match(url)
    if m and m.group(1).lower() in _GH_HOSTS:
        m = _GH_PATH_RE.match(m.group(2))
        return f"{m.group(1)}/{m.group(2)}" if m else ""
    m = _ALIAS_RE.match(url)
    if m:
        host = (resolve or _alias_host)(m.group(1))
        # 못 쟀으면(ssh 없음·실패) 옛 판처럼 GitHub 별칭으로 읽는다 — #1267 T4 의 키 가르는 별칭이 그 꼴에 기대고, 판별이
        # 안 되는 자리에서 GitHub 저장소가 갑자기 「원격」으로 바뀌면 링크·PR 이 조용히 사라진다. 대가로 그 자리의 점 없는
        # 비-GitHub scp 호스트(`git@nas:…`)는 여전히 GitHub 로 잘못 읽힌다.
        if host is None or host in _GH_HOSTS:
            return f"{m.group(2)}/{m.group(3)}"
    return ""


def github_of(url, resolve=None):
    """원격 주소 → 소문자 `owner/name`(같은 저장소인지 댈 때). 모르는 꼴이면 빈 문자열."""
    return github_name(url, resolve).lower()


# GitHub 아닌 origin(이슈 #20089 작업 2). `scheme://` 꼴과 scp 꼴(`[<사용자>@]<호스트>:<경로>`) — 한 글자 호스트는 드라이브(`C:`)다.
_SCP_RE = re.compile(r"^(?:[^@/\s]+@)?([^@/:\s]{2,}):(?!//)(.+)$")


def _strip_repo_path(path):
    """끝 `/`·`/.git`·`.git` 을 뗀 저장소 경로."""
    path = path.rstrip("/")
    if path.endswith("/.git"):
        path = path[:-5]
    elif path.endswith(".git"):
        path = path[:-4]
    return path.rstrip("/")


def origin_id(url, cwd="", resolve=None):
    """origin 주소 → 등록 행의 `github` 칸에 적는 저장소 정체성. 모르는 꼴이면 빈 글.

    GitHub 면 지금 그대로 `github_name`(`소유자/이름`, 대소문자 그대로)이다. 아니면 꼴과 상관없이 같은 저장소가 같은 글이 되게
    접는다 — 원격 호스트는 `//<호스트[:포트]>/<경로>`(사용자·스킴은 버린다: `git@h:o/n.git` 과 `https://h/o/n` 이 같다), 이 PC 의
    맨 저장소는 절대 경로(`file://` 도 같다, 상대 경로는 `cwd` 기준). `.git`·끝 `/` 는 뗀다. 둘 다 `/` 로 시작해 GitHub 이름
    (`tracker.GH_SLUG_RE`)이 될 수 없다 — GitHub 이름을 전제하는 소비자는 `is_github` 로 가른다. 비교는 소문자로 한다(`by_origin`).
    `resolve` 는 `github_name` 의 ssh 별칭 판별기다."""
    url = (url or "").strip()
    if not url:
        return ""
    gh = github_name(url, resolve)
    if gh:
        return gh
    if "://" in url:
        import urllib.parse
        try:
            u = urllib.parse.urlsplit(url)
            port = u.port
        except ValueError:
            return ""
        path = _strip_repo_path(urllib.parse.unquote(u.path))
        if u.scheme.lower() == "file":
            return os.path.normpath(path) if path.startswith("/") else ""
        host = (u.hostname or "") + (f":{port}" if port else "")
        return f"//{host}/{path.lstrip('/')}" if host and path.strip("/") else ""
    m = _SCP_RE.match(url)
    if m:
        path = _strip_repo_path(m.group(2))
        return f"//{m.group(1)}/{path.lstrip('/')}" if path.strip("/") else ""
    if url.startswith(("/", "~")):
        path = os.path.expanduser(url)
    elif url.startswith(".") and cwd:
        path = os.path.join(cwd, url)
    else:
        return ""
    path = _strip_repo_path(os.path.normpath(path))
    return path if path.startswith("/") and path.strip("/") else ""


def is_github(ident):
    """등록 행의 `github` 칸이 GitHub 이름(`소유자/이름`)인가 — 링크·PR·`gh` 처럼 GitHub 를 전제하는 기능은 이때만 쓴다."""
    return bool(tracker.GH_SLUG_RE.match((ident or "").strip()))


def origin_word(ident):
    """화면의 칸 이름 — GitHub 이름(또는 빈 칸)이면 「GitHub」, 아니면 「원격」."""
    return "원격" if (ident or "").strip() and not is_github(ident) else "GitHub"


def by_origin(conn, origin):
    """체크아웃의 origin 주소로 등록 저장소 행을 찾는다 → `(행 사전, "")` 또는 `(None, 사유)`.
    `github` 칸(대소문자 무시)이 `origin_id` 와 같은 **켜진** 행 하나여야 한다 — 꺼진 행은 맞추지 않는다(해제는 `enabled=0`)."""
    gh = origin_id(origin).lower()
    matched = [r for r in rows(conn) if gh and (r.get("github") or "").strip().lower() == gh]
    hits = [r for r in matched if r["enabled"]]
    if len(hits) == 1:
        return hits[0], ""
    if len(hits) > 1:
        return None, f"같은 주소({gh})로 등록된 저장소가 여럿이다: " + ", ".join(r["key"] for r in hits)
    if matched:
        return None, f"등록은 있으나 꺼진 저장소다: {matched[0]['key']} (origin: {origin})"
    return None, f"등록되지 않은 저장소다 (origin: {origin})"


def pairs(conn, executor_id="local"):
    """`[(등록 행, 그 실행기의 executor_repo 행 또는 None)]` — 등록 순, 꺼진 저장소도 든다. 질의 둘이다(저장소 수와 무관)."""
    ers = {r["repo_key"]: dict(r) for r in
           conn.execute("SELECT * FROM executor_repo WHERE executor_id=?", (executor_id,))}
    return [(r, ers.get(r["key"])) for r in rows(conn)]


# ------------------------------------------------------------------ 화면 이름(이슈 #20028 결정 10)

def loose_manifest(text):
    """선언 원문을 검증 없이 푼 사전 — 비었거나 TOML 이 아니면 None. 깨진 선언에서도 이름과 push 방식은 읽어야 하는 화면
    몫이다. 명령을 여기서 꺼내 돌리지 마라(R6 — 깨진 선언은 막는다)."""
    if not text:
        return None
    try:
        return tomllib.loads(text)
    except (tomllib.TOMLDecodeError, TypeError):
        return None


def declared_label(er):
    """저장된 선언 사본의 `[repo] label` — 선언이 깨졌거나 저장소가 꺼졌어도 읽는다. 없으면 빈 글."""
    tbl = (loose_manifest((er or {}).get("manifest_text")) or {}).get("repo")
    label = tbl.get("label") if isinstance(tbl, dict) else ""
    return label if isinstance(label, str) else ""


def _own_name(row, declared):
    return declared or row.get("label") or row["key"]


def display_names(rows):
    """`[(repo 행, 선언 이름)]` → `{키: 화면 이름}`. 선언 이름(없으면 `repo.label`, 그것도 없으면 키)을 쓰고, 다른 저장소와
    겹치면 GitHub 저장소 이름, 그것도 겹치면 `소유자/이름` 이다. `github` 칸에 적힌 글자 그대로 쓰고 겹침은 대소문자 없이
    잰다. GitHub 주소가 없거나 주소까지 같으면 키로 가른다. 꺼진 저장소도 겹침에 든다 — 부르는 쪽이 다 넘긴다."""
    own = {r["key"]: _own_name(r, d) for r, d in rows}
    full = {r["key"]: (r.get("github") or "").strip() for r, _d in rows}
    low = {k: v.casefold() for k, v in own.items()}
    gh = {k: v.rsplit("/", 1)[-1] for k, v in full.items()}
    clash = {k for k in own if any(low[o] == low[k] for o in own if o != k)}
    out = {}
    for k in own:
        others = [o for o in own if o != k]
        if k not in clash:
            out[k] = own[k]
        elif gh[k] and not any(gh[o].casefold() == gh[k].casefold() or (o not in clash and low[o] == gh[k].casefold())
                               for o in others):
            out[k] = gh[k]
        elif "/" in full[k] and not any(full[o].casefold() == full[k].casefold() for o in others):
            out[k] = full[k]
        else:
            out[k] = k
    return out


def relabel(specs, pairs):
    """`specs`(키 → 명세)의 `label` 가운데 이름이 겹친 것만 `display_names` 로 고친다(그 자리에서). 안 겹치면 손대지 않는다 —
    이름이 없는 명세는 `spec_of` 가 이미 키로 채웠다. `pairs` 는 등록 전부의 `(등록 행, 실행기 행)` 이다."""
    named = [(row, declared_label(er)) for row, er in pairs]
    names = display_names(named)
    for row, declared in named:
        spec = specs.get(row["key"])
        if spec is not None and names[row["key"]] != _own_name(row, declared):
            spec["label"] = names[row["key"]]


# ------------------------------------------------------------------ 검사 글을 사람 말로(이슈 #20028 8.8절)

_SPEC_HEAD = "선언 오류: "          # `spec_of` 가 검증기 글 앞에 붙인다
_OVERRIDE_HEAD = "덮기 칸 밖"        # `_overrides_remote` 의 글 머리
_HUMAN = (
    (r"schema 밖 키: (.+)", "선언 파일에 모르는 항목 「{0}」이 있다"),
    (r"필수 키 없음: \[submit\] gate 에는 marks", "선언 파일의 submit 에 marks 가 없다"),
    (r"필수 키 없음: push\.job", "선언 파일에 배치 push 작업 이름(push.job)이 없다"),
    (r"필수 키 없음: (.+)", "선언 파일에 꼭 있어야 할 「{0}」이 없다"),
    (_OVERRIDE_HEAD, "이 PC 의 사이트 설정(site.toml)이 바꿀 수 없는 값을 바꾸려 한다. "
                     "고칠 곳은 선언이 아니라 사이트 설정이다"),
    (r"형식 오류: (\S+)", "선언 파일의 「{0}」 값이 틀렸다"),
    (r"키 중복: ", "선언 파일에 같은 이름의 작업이 둘 있다"),
    (r"base 불일치: 선언 (\S+) ≠ 등록 (\S+)", "선언은 기본 브랜치가 {0} 인데 등록은 {1} 다"),
    (r"TOML 오류", "선언 파일의 문법이 틀렸다"),
    (r"선언 파일이 없다", "선언 파일이 없다"),
    (r"origin/\S+ 를 못 읽었다", "기본 브랜치를 못 읽었다"),
)


def raw_error(err):
    """`spec_of` 의 사유에서 붙인 머리를 벗긴 검증기 원문."""
    return (err or "").removeprefix(_SPEC_HEAD)


def is_override_error(err):
    """사이트 설정 덮기(`[repos.<키>]`)가 틀린 사유인가 — 선언은 멀쩡하고 고칠 곳이 사이트 설정이다."""
    return raw_error(err).startswith(_OVERRIDE_HEAD)


def human_error(err):
    """검증기·탐침의 사유를 화면 글로 옮긴다. 표에 없으면 「선언 파일을 못 읽었다」 — 원문은 화면이 접어서 함께 둔다."""
    raw = raw_error(err)
    for pat, text in _HUMAN:
        m = re.match(pat, raw)
        if m:
            return text.format(*m.groups())
    return "선언 파일을 못 읽었다"


def store_probe(conn, executor_id, repo_key, measured, *, commit=True):
    """실행기가 잰 선언 값을 그 실행기의 `executor_repo` 행에 적고 그 행(사전)을 돌려준다.

    `measured` 는 `{"sha", "text", "error"}`(`measure`·`read_manifest` 의 세 값)이고 `trusted` 가 있으면 함께
    적는다. 셋이 다 비었으면 「재지 않았다」로 막는다(sha 가 있으면 빈 원문도 잰 값이다 — 판정이 거절한다).
    원문은 콘솔이 지금 규칙(`validate_manifest`)으로 판정한다 — 실행기의 판정을 믿지 않는다. 깨진 원문도
    그대로 남긴다(R6). 행이 없으면(묶기 전) ValueError. `commit=False` 면 커밋하지 않는다 — 부른 쪽이 연 트랜잭션
    안에 남긴다."""
    repo = get(conn, repo_key)
    if not repo:
        raise ValueError(f"등록되지 않은 저장소: {repo_key}")
    if _er(conn, repo_key, executor_id) is None:
        raise ValueError(f"이 실행기에 묶이지 않은 저장소: {repo_key}")
    m = measured or {}
    sha, text, err = str(m.get("sha") or ""), str(m.get("text") or ""), str(m.get("error") or "")
    if not err and not text and not sha:
        err = "선언을 재지 않았다"
    if not err:
        _m, err = validate_manifest(text, base=repo["base"])
    conn.execute(
        "UPDATE executor_repo SET manifest_sha=?, manifest_ok=?, manifest_text=?, manifest_error=?,"
        " reported_at=? WHERE executor_id=? AND repo_key=?",
        (sha, 0 if err else 1, text, err, tracker._now(), executor_id, repo_key))
    if "trusted" in m:
        conn.execute("UPDATE executor_repo SET trusted=? WHERE executor_id=? AND repo_key=?",
                     (1 if m["trusted"] else 0, executor_id, repo_key))
    if commit:
        conn.commit()
    return _er(conn, repo_key, executor_id)


def verdict_line(key, er):
    """`executor_repo` 행 하나의 선언 판정 한 줄 — `bin/repo` 의 `check_line` 과 같은 글이다."""
    er = er or {}
    if not er.get("local_path"):
        return f"{key}: {NO_PATH}"
    trust = "신뢰 예" if er.get("trusted") else "신뢰 아니오"
    if er.get("manifest_ok"):
        return f"{key}: 선언 정상 · {trust}"
    if manifest_absent(er):
        return f"{key}: 선언 없음 · 게이트 없음 · {trust}"
    return f"{key}: 선언 깨짐 · {trust} — {er.get('manifest_error') or '사유 없음'}"


# ------------------------------------------------------------------ API(POST /api/repos/<동작>)

def _form(form, name, default=""):
    """`parse_qs` 사전(값이 목록)의 첫 값. 값이 문자열인 사전도 받는다(테스트·내부 호출)."""
    v = (form or {}).get(name)
    if isinstance(v, (list, tuple)):
        v = v[0] if v else default
    return default if v is None else str(v).strip()


def _public(conn, repo):
    """응답용 저장소 한 건 — 프로젝트 키와 실행기별 자리·신뢰·선언 상태. 선언 원문은 싣지 않는다."""
    out = dict(repo)
    pid = out.pop("project_id", None)
    p = conn.execute("SELECT key FROM project WHERE id=?", (pid,)).fetchone() if pid else None
    out["project"] = p["key"] if p else ""
    out["executors"] = [
        {k: r[k] for k in ("executor_id", "local_path", "trusted", "manifest_sha", "manifest_ok",
                           "manifest_error", "reported_at")}
        for r in conn.execute("SELECT * FROM executor_repo WHERE repo_key=? ORDER BY executor_id",
                              (repo["key"],))]
    return out


def handle_api(action, form, *, by="cli:repo"):
    """POST /api/repos/<동작> → `(HTTP 코드, 사전)`. 오류는 400 `{"error"}`, 모르는 동작은 404.

    동작: add·list·show·check·enable·disable·set-default·bind·redirect(`url` 빈 값이면 푼다, 이슈 #1165). 쓰기 뒤에는 `config.repos_reload()` 로
    채운 사전을 버린다. `check` 는 `repo_probe` 일을 `work.run` 으로 돌려 `work` 에 행이 남게 한다(재기는 처리기,
    쓰기와 채운 사전 버리기는 그 기록 몫). `by` 는 그 행에 남는 시킨 곳이다."""
    if action not in ("add", "list", "show", "check", "enable", "disable", "set-default", "bind",
                      "redirect"):
        return 404, {"error": f"모르는 동작: {action}"}
    key = _form(form, "key")
    conn = tracker.connect()
    try:
        try:
            if action == "list":
                return 200, {"repos": [_public(conn, r) for r in rows(conn)]}
            if action == "add":
                add(conn, key, github=_form(form, "github"), base=_form(form, "base"),
                    label=_form(form, "label"), project_key=_form(form, "project"),
                    manifest_path=_form(form, "manifest_path") or DEFAULT_MANIFEST)
                config.repos_reload()
                return 200, {"repo": _public(conn, get(conn, key))}
            if action == "set-default":
                set_default(conn, _form(form, "project"), key)
                config.repos_reload()
                return 200, {"ok": True}
            repo = get(conn, key)
            if not repo:
                raise ValueError(f"등록되지 않은 저장소: {key}")
            if action == "check":
                payload = probe_payload(conn, key)
            if action == "show":
                return 200, {"repo": _public(conn, repo)}
            if action in ("enable", "disable"):
                set_enabled(conn, key, action == "enable")
                config.repos_reload()
                return 200, {"repo": _public(conn, get(conn, key))}
            if action == "redirect":
                set_merge_redirect(conn, key, _form(form, "url"))
                return 200, {"repo": _public(conn, get(conn, key))}
            if action == "bind":
                t = _form(form, "trusted")
                if t not in ("", "0", "1"):
                    raise ValueError("trusted 는 0·1 이다")
                bind(conn, key, _form(form, "executor_id") or "local", _form(form, "local_path"),
                     trusted=None if t == "" else t == "1")
                config.repos_reload()
                return 200, {"repo": _public(conn, get(conn, key))}
        finally:
            conn.close()
        # check — `work.run` 이 자기 연결을 연다(위 연결은 닫은 뒤다). 재기는 처리기, 쓰기는 그 기록 몫이
        # 하고(이슈 #1159), 응답은 그 뒤 적힌 행을 다시 읽는다.
        import dispatch  # noqa: F401 — `repo_probe` 처리기가 이 import 로 등록된다
        import work
        before = tracker._now()
        try:
            work.run("repo_probe", payload, requested_by=by)
        except work.Refused as e:
            return 400, {"error": str(e)}
        conn = tracker.connect()
        try:
            row = probe_view(conn, key)
        finally:
            conn.close()
        if payload.get("local_path") and (row.get("reported_at") or "") < before:
            # 기록 몫이 실패했다(`work` 가 삼킨다) — 응답은 앞 탐침의 행이다. 조용히 옛 값을 돌려주지 않게 한 줄.
            print(f"[repos] check {key}: 이번 탐침이 기록되지 않았다 — 앞 탐침의 행을 돌려준다",
                  file=sys.stderr, flush=True)
        row = {k: v for k, v in row.items() if k != "manifest_text"}
        return 200, {"repo_key": key, **row}
    except ValueError as e:
        return 400, {"error": str(e)}


# ------------------------------------------------------------------ 화면의 점검(받고 나서 잰다)

CHECK_FETCH_SEC = 20          # 다른 받기를 기다리는 시간까지 합친 상한 — 중계로 온 요청은 30초 안에 답 머리를 받아야 한다


def _fetch_runner(limit):
    """`fetchstate.fetch` 가 부를 git — 몇 번을 부르든 합쳐 `limit` 초다. 아무것도 묻지 않는다(터미널이 없는 새 세션, 비밀번호
    물음 끔). 시간이 넘으면 git 이 띄운 ssh 까지 묶음째 끝낸다: 먼저 SIGTERM 이라야 git 이 ref 잠금 파일을 지우고 간다."""
    end = time.monotonic() + limit
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "SSH_ASKPASS_REQUIRE": "never"}
    env.pop("SSH_ASKPASS", None)

    def run(path, *args):
        p = subprocess.Popen(["git", "-C", path, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=env,
                             start_new_session=True)
        try:
            out, _ = p.communicate(timeout=max(0, end - time.monotonic()))
        except subprocess.TimeoutExpired:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(p.pid, sig)
                    p.communicate(timeout=1)
                    break
                except ProcessLookupError:
                    break
                except subprocess.TimeoutExpired:
                    continue
            raise
        return p.returncode, out
    return run


def check_now(key, *, runner=None):
    """화면의 「점검 다시」(결정 52) — 원격에서 받고 나서 잰다. `(HTTP 코드, 사전)`.

    재기는 CLI 와 같은 `handle_api("check")` 이고, 받기가 실패하거나 시간이 넘어도 한다. 꺼졌거나 선언이 깨진 저장소도 받으므로
    명세를 묻는 `fetchstate.fetch_now` 를 쓰지 않는다. 사전은 `handle_api` 의 것에 둘을 더한다: `fetched`(받았나 — 폴더가 없어
    안 받았으면 None), `recorded`(이번에 잰 값이 적혔나 — 거짓이면 나머지는 앞 점검의 값이다)."""
    import fetchstate
    conn = tracker.connect()
    try:
        if not get(conn, key):
            return 400, {"error": f"등록되지 않은 저장소: {key}"}
        path = (_er(conn, key, "local") or {}).get("local_path") or ""
    finally:
        conn.close()
    fetched = None
    if path and os.path.isdir(path):
        try:
            rc, _out = fetchstate.fetch(key, path, runner or _fetch_runner(CHECK_FETCH_SEC), wait=CHECK_FETCH_SEC)
            fetched = rc == 0
        except Exception as e:  # noqa: BLE001 — 못 받아도 받아 둔 선언으로 잰다
            print(f"[repos] 점검 {key}: 못 받았다 — {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            fetched = False
    before = tracker._now()
    code, obj = handle_api("check", {"key": key}, by="web:repos")
    if code != 200:
        return code, obj
    return 200, {**obj, "fetched": fetched, "recorded": not path or (obj.get("reported_at") or "") >= before}


# 이슈가 속한 저장소를 적는 태그 머리(이슈 #1709) — `repo:<키>`. `issue-new --repo` 가 단다.
REPO_TAG_PREFIX = "repo:"


def repo_key_for(conn, issue_id=None):
    """이슈가 속한 저장소 키 — 세션을 띄울 자리(`launch_cwd`)와 `wait:push` 를 깨울 push(`batch.resume_on_push`)가
    같이 쓴다. 두 판정이 갈리면 「세션은 A 저장소에서 뜨는데 A 의 push 로는 안 깬다」가 생긴다.

    순서(하위 설계 3 의 6절, ⓪은 이슈 #1709): ⓪ 이슈 태그 `repo:<키>`(쉼표 구분 태그 중 첫 번째, 값 앞뒤 공백은
    지우고 빈 값은 건너뛴다) ① 이슈에 연결된 프로젝트를 **연결 순서**(`issue_project` rowid)로 읽어
    `default_repo` 가 빈 값이 아닌 첫 프로젝트의 키, 화면 보내기로 온 관제소 요청이면 관제소가 든 저장소(이슈 #20110).
    그 밖은 「안 정함」(빈 키)이다 — 사이트 기본(`merge.default_repo`·`config.MERGE_REPO_DEFAULT`)으로 떨어지지 않는다(이슈
    #20179 판 2). 이슈 없는 물음(`issue_id=None`)도 빈 키다. 프로젝트 이름순
    `tracker.projects_of_issue` 는 쓰지 않는다 — 첫 연결이 이긴다. 키가 등록됐는지는 보지 않는다(모르는 키면
    `launch_cwd` 가 거절한다). ⓪ 이 있는 까닭: 프로젝트 연결이 거의 없어 다른 저장소의 이슈 세션도 site 기본
    저장소에서 떴고, 그 cwd 가 머지 등록 저장소를 잘못 고르게 했다(큐 1426)."""
    return (issue_tag_repo(conn, issue_id) if issue_id is not None else "") or unpicked_key(conn, issue_id)[0]


def keys_of(conn, tags):
    """`repo_key_for` 를 여러 이슈에 한 번에 → {이슈: 키}. `tags` 는 {이슈: 태그 글}이다."""
    out = {i: tag_repo(t) for i, t in tags.items()}
    if all(out.values()):
        return out
    first = {}
    for r in conn.execute("SELECT ip.issue_id, p.default_repo FROM issue_project ip JOIN project p ON p.id=ip.project_id"
                          " WHERE p.default_repo<>'' ORDER BY ip.rowid"):
        first.setdefault(r[0], r[1])
    sent = {r[0] for r in conn.execute(_SENT, _SENT_ARGS)} if config.SELF_REPO[0] else ()
    return {i: key or first.get(i) or (config.SELF_REPO[0] if i in sent else "") for i, key in out.items()}


def scope_of(conn, iid):
    """센 것 하나의 범위 키(이슈 #20179 판 3) — 이슈가 없으면 `NO_ISSUE`, 있으면 `repo_key_for` 그대로(키·`NO_REPO`·「안 정함」 빈 키).
    판정 길은 `repo_key_for` 하나다 — 여기서 새로 정하지 않는다."""
    return NO_ISSUE if iid is None else repo_key_for(conn, iid)


def longest_match(cwd, entries):
    """`cwd` 나 그 조상이 `entries` 의 경로(`[(값, 경로)]`)와 같은 것 가운데 경로가 가장 긴 것의 값, 없으면 None. 둘 다 `realpath` 로
    풀어 견주고(`~` 는 편다), 폴더 이름만 겹치는 것(`aa`·`aa-fork`)은 남으로 본다. `realpath` 는 없는 경로에도 던지지 않는다 — 못 읽음은
    빈 `cwd`·빈 경로뿐이다. 세션 작업 폴더 → 저장소의 견주기 하나다(`dir_scope`·`repo_pick.repo_at`, 이슈 #20179 판 4)."""
    at, size, best = os.path.realpath(cwd) if cwd else "", 0, None
    for value, path in entries:
        root = os.path.realpath(os.path.expanduser(path)) if path else ""
        if root and len(root) > size and (at + "/").startswith(root.rstrip("/") + "/"):
            size, best = len(root), value
    return best


def dir_scope_fn(conn):
    """작업 폴더 → 범위 키 함수 — 등록 경로 표를 지금 한 번 읽어 쥔다(여러 폴더를 물을 때 질의 하나, 연결이 닫혀도 쓴다).
    함수의 규칙은 `dir_scope` 다."""
    entries = [(row["key"], (er or {}).get("local_path") or "") for row, er in pairs(conn)]
    neutral = [(NO_REPO, config.NEUTRAL_DIR)]

    def scope(cwd):
        if not cwd:
            return NO_ISSUE
        return longest_match(cwd, neutral) or longest_match(cwd, entries) or NO_REPO
    return scope


def dir_scope(conn, cwd):
    """이슈 없는 줄(세션·권한 요청)의 범위 — 세션이 도는 작업 폴더의 저장소다(이슈 #20179 판 4, 판단 55·57). 빈 `cwd`(폴더를 못 읽음)는
    `NO_ISSUE`, 중립 작업 폴더(`config.NEUTRAL_DIR`) 안은 `NO_REPO`(등록 경로가 그 폴더를 품어도 중립이 먼저다), 등록 경로
    (`pairs` 의 `local_path`, 꺼진 저장소도) 가운데 가장 긴 일치는 그 키, 어디에도 안 들면 `NO_REPO`."""
    return dir_scope_fn(conn)(cwd)


def scopes_of(conn, iids):
    """이슈 번호들 → `{번호: 범위 키}` — 겹침을 빼고 이슈마다 `scope_of` 를 한 번 부른다. 빈 목록은 빈 dict."""
    return {iid: scope_of(conn, iid) for iid in dict.fromkeys(iids)}


def scope_ids(conn, key):
    """범위 키 하나에 드는 이슈(`issue_task`) 번호 집합 — 목록 보기가 보는 저장소로 거르는 재료(이슈 #20179 판 4 작업 4). 「전체」(None)는
    거르지 않아 None 이다. 판정은 `scope_of`(= `repo_key_for`) 그대로를 이슈 전부에 질의 몇 번으로 한다 — 몇천 건을 이슈마다 물으면
    목록 하나에 질의가 만 번 가깝다. 갈래와 차례는 `repo_key_for` 의 ⓪ 꼬리표 → ① 프로젝트 기본(연결 차례 첫째) → 화면 보내기로 온 관제소
    요청(관제소가 든 저장소, 모르면 빈 키) → 「안 정함」 빈 키다. 같은 집합인지는 시험이 `scopes_of` 와 견준다."""
    if key is None:
        return None
    return {iid for iid, got in _scoped(conn, "SELECT id, tags FROM issue_task") if got == key}


def _scoped(conn, sql, args=()):
    """`sql`(이슈 `id`·`tags` 를 내는 질의)의 행마다 `(번호, 범위 키)` — `scope_ids` 의 판정 그대로(꼬리표 → 프로젝트 기본(연결 차례 첫째) →
    화면 보내기로 온 관제소 요청 → 「안 정함」 빈 키). 프로젝트 표는 질의 한 번으로 먼저 쥔다."""
    first = {}
    for r in conn.execute("SELECT ip.issue_id, p.default_repo FROM issue_project ip JOIN project p ON p.id=ip.project_id"
                          " WHERE p.default_repo<>'' ORDER BY ip.rowid"):
        first.setdefault(r[0], r[1])
    sent = {r[0] for r in conn.execute(_SENT, _SENT_ARGS)}
    self_key = None                      # 관제소가 든 저장소 — 맞는 이슈가 있을 때만 읽는다(빈 값이면 읽을 때마다 git 을 부른다)
    for r in conn.execute(sql, args):
        iid = r["id"]
        got = tag_repo(r["tags"]) or first.get(iid)
        if not got and iid in sent:
            if self_key is None:
                self_key = config.SELF_REPO[0] or ""
            got = self_key
        yield iid, got or ""


def open_counts(conn):
    """열린 이슈(보관 중인 것은 뺀다 — `unpicked_open` 과 같은 모집단) 수를 범위 키마다 — `{키: 수}`, 0 은 없다. 판정은 `scope_ids` 와
    같은 `_scoped` 이고 「안 정함」 빈 키 몫은 `unpicked_open` 과 같은 수다. 보는 저장소 고르개(이슈 #20179 판 4 작업 7)의 줄마다 「열린 이슈」."""
    clause, day = tracker.archive_visible()
    out = {}
    for _iid, got in _scoped(conn, "SELECT id, tags FROM issue_task WHERE state<>'done'" + clause, (day,)):
        out[got] = out.get(got, 0) + 1
    return out


def open_scopes(conn):
    """열린 이슈(보관 중인 것은 뺀다 — `open_counts`·`unpicked_open` 과 같은 모집단)마다 범위 키 — `{이슈 번호: 키}`. 판정은 `scope_ids` 와 같은
    `_scoped` 다. 정리 칸(이슈 #20179 판 5 작업 2)이 모든 보기에서 같은 열린 이슈를 읽는 길이다."""
    clause, day = tracker.archive_visible()
    return dict(_scoped(conn, "SELECT id, tags FROM issue_task WHERE state<>'done'" + clause, (day,)))


# 화면 보내기·화면 마킹 보내기로 온 관제소 요청 — 출처가 그 창이고 그 요청의 프로젝트에 묶였다(팀 포털 마킹 요청은 `repo:edge` 태그가 정한다).
# `config.SELF_REPO` 는 빈 값이면 읽을 때마다 git 을 불러 맞는 이슈에서만 읽는다
_SENT = ("SELECT i.id FROM issue_task i JOIN issue_project ip ON ip.issue_id=i.id JOIN project p ON p.id=ip.project_id"
         " WHERE ((i.src_kind=? AND i.src_detail=?) OR (i.src_kind=? AND i.src_detail=?)) AND p.key=?")
_SENT_ARGS = (*tracker.SCREEN_SEND_SRC, *tracker.MARK_SEND_SRC, tracker.SCREEN_SEND_PROJECT)


def unpicked_key(conn, issue_id=None):
    """저장소를 안 골랐을 때의 `(키, 출처)` — `repo_key_for` 의 ①. 출처는 `project`(프로젝트 기본)·`self`(화면 보내기로 온 관제소
    요청 — 관제소가 든 저장소)·`undecided`(둘 다 아니다 — 키는 빈 글, 「안 정함」). 사이트 기본으로 떨어지지 않는다(이슈 #20179 판 2)."""
    if issue_id is not None:
        r = conn.execute(
            "SELECT p.default_repo FROM issue_project ip JOIN project p ON p.id=ip.project_id"
            " WHERE ip.issue_id=? AND p.default_repo<>'' ORDER BY ip.rowid LIMIT 1",
            (issue_id,)).fetchone()
        if r:
            return r["default_repo"], "project"
        if conn.execute(_SENT + " AND i.id=?", (*_SENT_ARGS, issue_id)).fetchone() and config.SELF_REPO[0]:
            return config.SELF_REPO[0], "self"
    return "", "undecided"


def unpicked_open(conn):
    """「안 정함」 열린 이슈 수(보관 중인 것은 뺀다) — `repo_key_for` 가 빈 키를 내는 이슈다: `repo:` 태그도, 기본 저장소를 정한
    프로젝트 연결도 없고, 관제소 저장소로 가는 화면 요청도 아니다."""
    clause, day = tracker.archive_visible()
    by_project = {r[0] for r in conn.execute(
        "SELECT ip.issue_id FROM issue_project ip JOIN project p ON p.id=ip.project_id WHERE p.default_repo<>''")}
    sent = {r[0] for r in conn.execute(_SENT, _SENT_ARGS)}
    if sent and config.SELF_REPO[0]:
        by_project |= sent
    return sum(1 for r in conn.execute("SELECT id, tags FROM issue_task WHERE state<>'done'" + clause, (day,))
               if r["id"] not in by_project and not tag_repo(r["tags"]))


def project_defaults(conn):
    """`[(프로젝트 키, 이름, 기본 저장소 키 또는 빈 글)]` — 이름 순. 끝난 프로젝트는 기본을 정해 둔 것만 든다(그 이슈는 지금도 그쪽이
    먼저다)."""
    return [(r["key"], r["name"], r["default_repo"]) for r in conn.execute(
        "SELECT key, name, default_repo FROM project WHERE state='active' OR default_repo<>'' ORDER BY name")]


def tag_repo(tags):
    """태그열(쉼표 구분)의 첫 `repo:<키>` 의 키 — 없으면 ''. 빈 값은 건너뛴다(`repo_key_for` ⓪ 과 같은 읽기)."""
    for tag in (tags or "").split(","):
        tag = tag.strip()
        if tag.startswith(REPO_TAG_PREFIX):
            key = tag[len(REPO_TAG_PREFIX):].strip()
            if key:
                return NO_REPO if reserved_key(key) else key   # `repo:None` 도 「저장소 없음」 — 다른 키는 그대로
    return ""


def issue_tag_repo(conn, issue_id):
    """이슈 태그의 `repo:` 키만 — 프로젝트·site 기본값으로 내려가지 않는다(없으면 '')."""
    row = conn.execute("SELECT tags FROM issue WHERE id=?", (issue_id,)).fetchone()
    return tag_repo(row["tags"] if row else "")


def with_tag(tags, key):
    """태그열에 `repo:<키>` 를 붙인다(`tracker.norm_tags` 로 다듬는다)."""
    return tracker.norm_tags(f"{tags or ''},{REPO_TAG_PREFIX}{key}")


def missing_repo_refusal(lead):
    """`repo:` 를 못 정해 등록을 거절하는 한 줄 — 앞머리(`lead`)에 고칠 길과 등록된 저장소 키를 잇는다."""
    keys = " · ".join(config.MERGE_REPOS) or "(없음)"
    return (f"{lead} — 이슈 세션이 뜰 저장소 폴더는 `repo:` 태그가 정한다. "
            f"--repo <키> 를 줘라(저장소를 안 쓰는 일이면 `--repo {NO_REPO}` — 「{NO_REPO_NAME}」). 저장소 키: {keys}")


def resolve_new_repo(conn, *, sid, cli, parent_id, tags):
    """새 이슈에 달 `repo:` 태그 — `(태그열, 거절문)`. 거절문이 비면 통과다(이슈 #2005).

    순서: ① 태그에 이미 `repo:<키>` 가 있으면(`--repo`·`--tags`) 그대로 ② 부모(`parent_id`)에 `repo:` 가 있으면
    잇는다 — 어느 출처든 ③ `issue-new` CLI(`cli`)로 온 세션이면 그 세션이 묶인 이슈들(`requirement.bound_issues`)의
    `repo:` 키가 하나로 모일 때 잇고, 둘 이상으로 갈리면 거절한다 ④ 그래도 없고 세션이 보냈으면 — 묶인 세션이거나
    원장 밖 세션이면 — 저장소가 둘 이상 등록돼 있을 때 거절한다. 묶이지 않은 배치 세션(`tracker.owned_bg_ids`)은
    사람이 묻는 자리가 없어 그대로 통과한다. 웹 폼·사람 터미널(세션 id 없음)은 ② 말고는 그대로다.
    `cli` 의 뜻은 `requirement.resolve_new` 와 같다. 세션 기본 저장소(`repo_key_for` 의 ②③)는 건드리지 않는다 —
    태그 없는 이슈가 그 기본 저장소에서 뜨는 것이 고칠 구멍이었다."""
    import requirement
    if tag_repo(tags):
        return tags, ""
    if parent_id is not None:
        key = issue_tag_repo(conn, parent_id)
        if key:
            return with_tag(tags, key), ""
    sid = (sid or "").strip()
    if not cli or not sid:
        return tags, ""
    bound = requirement.bound_issues(conn, sid)
    keys = list(dict.fromkeys(k for k in (issue_tag_repo(conn, i) for i in bound) if k))
    if len(keys) == 1:
        return with_tag(tags, keys[0]), ""
    if len(keys) > 1:
        return tags, missing_repo_refusal(
            f"이 세션이 묶인 이슈들의 저장소가 갈린다({', '.join(keys)}) — 새 이슈를 어느 저장소에 둘지 모른다")
    if len(config.MERGE_REPOS) < 2:
        return tags, ""
    if bound:
        nums = ", ".join(f"#{i}" for i in bound)
        return tags, missing_repo_refusal(
            f"부모 이슈도 이 세션이 묶인 이슈({nums})도 `repo:` 태그가 없어 새 이슈의 저장소를 모른다")
    if sid in tracker.owned_bg_ids(conn):
        return tags, ""                        # 배치 세션 — 사람이 묻는 자리가 없다
    return tags, missing_repo_refusal("이 세션은 어느 이슈에도 묶여 있지 않아 새 이슈의 저장소를 모른다")


class NoLaunchRepo(RuntimeError):
    """세션을 띄울 저장소를 못 풀었다 — 글이 곧 사람에게 보일 사유다(발사 자리의 `except` 가 그대로 낸다). `why` 는 저장소 이름을
    따로 말하는 화면이 쓰는 짧은 까닭이다. 저장소 화면의 판정(`repo_state._session`)과 같은 말이다."""

    def __init__(self, text, why=""):
        super().__init__(text)
        self.why = why or text


class FarUnready(NoLaunchRepo):
    """다른 PC 에 지금 못 띄우지만 기다리면 풀릴 수 있다(이슈 #20676) — 닿지 않거나, 제 폴더를 아직 안 알려 왔거나, 앞의 띄우기가 됐는지
    모른다. 저절로 띄우는 자리는 실패로 세지 않고 다음 차례에 다시 본다 — `why` 가 그 줄에 적을 까닭이다."""


class PcUnread(NoLaunchRepo):
    """어느 PC 에 띄울지 못 읽었다(이슈 #20676) — 저장소나 폴더의 탓이 아니다."""


class UndecidedRepo(NoLaunchRepo):
    """이슈의 저장소를 안 정했다(판정이 빈 키 — 「안 정함」, 이슈 #20179 판 2). 사이트 기본으로 떨어지지 않으니 사람이 고를 때까지
    못 띄운다 — 발사 자리가 이 갈래를 따로 알아본다. `asked` 는 무인 발사 자리(`dispatch.launch_place(kind="auto")`)가 저장소를 묻는
    결정을 올렸거나 이미 열려 있을 때 그 결정 id 다 — 부르는 쪽은 그때 실패 글·알림을 따로 내지 않는다(카드 알림 하나만 간다)."""

    def __init__(self, text=None, *, asked=None):
        super().__init__(text or UNDECIDED_TEXT, UNDECIDED)
        self.asked = asked


_REGISTER = "watchdog repo add … 뒤 watchdog repo bind <경로>"
UNKNOWN = "등록되지 않은 저장소다"
UNDECIDED = "저장소를 안 정했다"                                   # 짧은 까닭(`NoLaunchRepo.why`)
UNDECIDED_TEXT = "저장소를 안 정한 이슈다 — 이슈 정보에서 저장소를 고른다"   # 사람에게 보일 사유
UNDECIDED_NAME = "안 정함"                                       # 빈 키를 부르는 이름
PICK_FIRST = "저장소를 안 정한 이슈다 — 저장소를 먼저 고른다"          # 사람 앞 띄우기의 거절 글(갈림길 2, 카드 없이)


@driver.asks_issue
def launch_cwd(conn, issue_id=None, *, repo=None, executor_id="local", claude_json=None):
    """세션을 띄울 폴더 — 이슈가 있으면 `repo_key_for` 가 고른 저장소, 없으면 부른 쪽이 밝힌 `repo`(없으면 「저장소 없음」의
    중립 작업 폴더)의 `launch_path`. 이슈 없는 발사는 사이트 기본 저장소로 떨어지지 않는다(이슈 #20179). 이슈와 `repo` 를 함께
    주면 `ValueError` 다 — 이슈의 저장소는 이슈가 정한다. 못 풀면 `NoLaunchRepo` 로 거절한다(하위 설계 3 의 6절 3·4). 폴백
    자리는 없다 — 홈으로 떨어지는 길을 두지 않는다."""
    if issue_id is not None:
        if repo is not None:
            raise ValueError("이슈와 저장소를 함께 주지 않는다 — 이슈의 저장소는 이슈가 정한다")
        key = repo_key_for(conn, issue_id)
    else:
        key = repo or NO_REPO
    return launch_path(conn, key, executor_id=executor_id, claude_json=claude_json)


def _neutral_path(conn, executor_id, claude_json, make=True):
    """「저장소 없음」의 자리 — 중립 작업 폴더(`config.NEUTRAL_DIR`). 다른 PC 면 그 PC 의 같은 자리이고(`_far_neutral`), 여기서는 폴더 신뢰를
    잰다. 없는 폴더는 `make` 일 때만 만든다 — 뜰 수 있나만 재는 읽기 길(`make=False`)은 디스크를 바꾸지 않는다(폴더 신뢰는 경로로
    재니 폴더가 없어도 답이 같다, 이슈 #20332)."""
    path = config.NEUTRAL_DIR
    if executor_id != "local":
        return _far_neutral(conn, executor_id)
    if make:
        try:
            os.makedirs(path, exist_ok=True)
        except OSError as e:
            raise NoLaunchRepo(f"중립 작업 폴더를 못 만들었다: {path} — {e.strerror or e}", "폴더가 없다") from e
    if untrusted(conn, path, claude_json):
        raise NoLaunchRepo(f"중립 작업 폴더의 폴더 신뢰가 없다: {path} — PC 의 그 폴더에서 claude 를 한 번 실행해 신뢰를 골라라",
                           "폴더 신뢰가 없다")
    return path


def _far_neutral(conn, pc):
    """다른 PC 의 중립 작업 폴더 — 신뢰는 갖출 것을 본 기록이 안다(`pcready.neutral`). 신뢰한 PC 면 관제소 PC 가 다시 세션을 받게 된 뒤에도 거기서 돌던
    일의 다음 회차가 뜬다. 신뢰가 없는 것은 관제소 PC 가 세션을 안 받을 때만 기다릴 까닭이다."""
    import pcpick               # 함수 안 — 이 모듈을 싣는다
    import pcready
    import sessguard
    trust = pcready.neutral(pc)
    if trust:
        return config.NEUTRAL_DIR
    if not pcpick.hub_only(conn):
        raise NoLaunchRepo(f"{pc} 에는 중립 작업 폴더가 없다 — 저장소 없는 세션은 관제소 PC 에서만 뜬다", "중립 폴더는 이 PC 에만 있다")
    if trust is None:
        raise FarUnready(f"{pc} 의 중립 작업 폴더를 Claude 가 신뢰하는지 아직 못 들어 기다린다",
                         f"{pc} 의 갖출 것을 다시 확인할 때까지({pcready.NEUTRAL} 신뢰를 아직 모른다){sessguard.WAIT_TAIL}")
    raise FarUnready(f"{pc} 에 중립 작업 폴더의 폴더 신뢰가 없다: {config.NEUTRAL_DIR} — 그 PC 의 그 폴더에서 claude 를 한 번 실행해 신뢰를 골라라",
                     f"{pc} 에 갖출 것이 모자라({pcready.NEUTRAL} 신뢰가 없다) 사람이 고칠 때까지{sessguard.WAIT_TAIL}")


def launch_path(conn, key, *, executor_id="local", claude_json=None, make=True):
    """저장소 `key` 에서 세션을 띄울 폴더 — 이 실행기에 묶인 글자 그대로다(`~` 는 대상 셸이 확장한다). 등록돼 있고 켜져 있고
    (`enabled=1`) 경로가 묶여 있어야 하고 아니면 `NoLaunchRepo` 다. 실행기가 `local` 이면 그 경로가 지금 있는 디렉터리인지(없는
    자리에서 띄우면 세션이 홈으로 떨어진다, P1 잔여 ②)와 Claude 의 폴더 신뢰가 있는지(없으면 CLI 가 띄우지 못한다)도 잰다. 신뢰는
    발사가 Claude 로 갈 때만 묻는다(`untrusted`).
    `claude_json` 은 `.claude.json` 자리(없으면 기본 자리). 「저장소 없음」(`NO_REPO`)은 등록 표를 보지 않고 중립 작업 폴더다.
    빈 키는 「안 정함」이라 등록 표와 상관없이 `UndecidedRepo` 다(이슈 #20179 판 2). `make=False` 는 뜰 수 있나만 재는 읽기 길이다 —
    중립 작업 폴더가 없어도 만들지 않는다(`_neutral_path`).
    다른 PC 의 이름(이슈 #20676)이면 그 PC 에 따로 묶은 경로, 없으면 이 PC 의 것과 같은 자리이고, 폴더와 신뢰는 그 PC 가 알려 온 것(`mirror.places`)을
    본다. 까닭은 PC 이름으로 시작한다."""
    if key == NO_REPO:
        return _neutral_path(conn, executor_id, claude_json, make)
    if not key:
        raise UndecidedRepo()
    repo = get(conn, key)
    if repo is None:
        if rows(conn):
            raise NoLaunchRepo(f"저장소 {key} 가 등록되지 않았다 — {_REGISTER}", UNKNOWN)
        raise NoLaunchRepo(f"등록된 저장소가 없다 — {_REGISTER}", UNKNOWN)
    if not repo["enabled"]:
        raise NoLaunchRepo(f"저장소 {key} 가 꺼져 있다", "꺼져 있다")
    er = _er(conn, key, executor_id)
    path = ((er or {}).get("local_path") or "").strip()
    if executor_id != "local":
        return _far_path(conn, key, executor_id, path or ((_er(conn, key, "local") or {}).get("local_path") or "").strip())
    where = executor_label(executor_id)
    if not path:
        raise NoLaunchRepo(f"이 실행기({where})에 {key} 저장소가 없다 — watchdog repo bind <경로>", "이 PC 에 묶은 폴더가 없다")
    if executor_id == "local":
        if not os.path.isdir(os.path.expanduser(path)):
            raise NoLaunchRepo(f"묶인 경로가 없다({where}): {path} — watchdog repo bind {path} 로 다시 묶어라", "폴더가 없다")
        if untrusted(conn, path, claude_json):
            raise NoLaunchRepo(f"저장소 {key} 의 폴더 신뢰가 없다({where}): {path} — PC 의 그 폴더에서 claude 를 한 번 실행해 신뢰를 골라라",
                               "폴더 신뢰가 없다")
    return path


def _far_path(conn, key, pc, path):
    if not path:
        raise NoLaunchRepo(f"{pc} 에 {key} 저장소가 없다 — watchdog repo bind <경로>", f"{pc} 에 묶은 폴더가 없다")
    there, trust = mirror.places(pc)
    asks = driver.launches_claude(conn)
    if there is None or asks and trust is None:
        raise FarUnready(f"{pc} 의 저장소 폴더와 폴더 신뢰를 아직 못 들어 기다린다", f"{pc} 의 폴더를 아직 몰라 기다린다")
    if path not in there:
        raise NoLaunchRepo(f"{pc} 에 {key} 저장소가 없다: {path}", f"{pc} 에 폴더가 없다")
    if asks and path not in trust:
        raise NoLaunchRepo(f"{pc} 에 {key} 저장소의 폴더 신뢰가 없다: {path} — 그 PC 의 그 폴더에서 claude 를 한 번 실행해 신뢰를 골라라",
                           f"{pc} 에 폴더 신뢰가 없다")
    return path


def launchable(conn, key, *, make=True):
    """저장소 `key` 의 세션을 어디서든 띄울 수 있나 — 관제소 PC 나 세션을 받는 작업자 가운데 하나라도 되면 그냥 돌아오고, 아니면 관제소 PC 의
    까닭으로 `NoLaunchRepo` 다(이슈 #20676). 관제소 PC 에서 뜨면 더 묻는 것이 없다."""
    try:
        launch_path(conn, key, make=make)
    except UndecidedRepo:
        raise
    except NoLaunchRepo:
        import pcpick           # 함수 안 — pcpick 이 이 모듈을 싣는다
        if not pcpick.elsewhere(conn, key):
            raise


def executor_label(executor_id):
    """거절 글에 실을 실행기 이름 — 「이 PC」(`local`)는 어느 PC 에서나 같은 id 라 그 PC 의 호스트 이름을, 그 밖은 id 를 낸다.
    같은 계정으로 팀 서버에 붙은 PC 가 둘이면 거절 줄이 팀 이슈 기록으로 서로 건너가므로, 이름이 없으면 어느 PC 가 거절했는지
    갈리지 않는다(이슈 #20468 — 12-16 #2522 의 거절은 노트북 시험 관제소가 냈는데 타워 것으로 읽혔다)."""
    if executor_id != "local":
        return executor_id
    try:
        return socket.gethostname() or executor_id
    except OSError:
        return executor_id


def launch_cwd_open(issue_id=None, *, repo=None, executor_id="local"):
    """`launch_cwd` — 연결이 없는 호출 자리용. DB 를 짧게 열고 닫는다(발사 동안 쥐지 않는다).
    DB 를 못 열거나 읽지 못하면 그것도 `NoLaunchRepo` 다 — 어느 저장소인지 모르는 채 띄우지 않는다."""
    try:
        conn = tracker.connect()
        try:
            return launch_cwd(conn, issue_id, repo=repo, executor_id=executor_id)
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as e:
        raise NoLaunchRepo(f"등록 표를 못 읽었다 — {e or e.__class__.__name__}") from e


# ------------------------------------------------------------------ 이슈의 저장소 고르기(이슈 #20028)

PICK_HEAD = "[저장소]"                              # 바꾼 기록 — `[저장소] A → B — <어디서>`
# 다시 고르기의 서버 규칙(이슈 #20179 판 2 작업 3, 설계 판단 41~43) — 저장소가 아니라 이슈가 막는 까닭이라 글 그대로 보인다.
MERGE_QUEUED = "머지 요청이 줄에 서 있다 — 머지되거나 빠진 뒤 바꾼다"
TEAM_ONLY = "팀 이슈는 팀 저장소 안에서만 바꾼다 — 서버 기록은 지우지 못한다"


class PickRefused(Exception):
    """저장소를 못 바꾼다 — 아무것도 안 썼다. `code` 는 HTTP 상태(404 없는 이슈, 400 모르는 키, 409 세션을 못 띄우는 저장소나
    이슈 규칙), `name` 은 화면 이름(모르면 키), `why` 는 짧은 까닭. `rule` 은 저장소가 아니라 이슈의 규칙(`MERGE_QUEUED`·
    `TEAM_ONLY`)이 막았다는 표지다 — 그때 `why` 는 「<저장소>에서 세션을 못 띄운다」에 끼우지 않고 그대로 보일 글이다."""

    def __init__(self, code, key, name, why, *, rule=False):
        super().__init__(f"{name}: {why}")
        self.code, self.key, self.name, self.why, self.rule = code, key, name, why, rule


class PickStale(PickRefused):
    """화면이 아는 앞 키와 지금 고른 키가 다르다(409) — `prev` 는 지금 키(없으면 빈 글)다. 이름은 부르는 쪽이 짓는다."""

    def __init__(self, key, prev):
        super().__init__(409, key, key, "그새 바뀌었다")
        self.prev = prev


def names(conn):
    """`{키: 화면 이름}` — 등록 전부."""
    return display_names([(row, declared_label(er)) for row, er in pairs(conn)])


def check_pick(conn, key, model=None):
    """골라도 되는 저장소인가 — 모르는 키이거나 거기서 세션을 못 띄우면 `PickRefused`. 「저장소 없음」(`NO_REPO`)은 등록 행이
    없어도 모르는 키가 아니다 — 중립 작업 폴더에서 못 띄울 때만 거절한다. `model` 은 거기서 띄울 모델이다(`driver.pick`) — 폴더 신뢰는
    Claude 로 뜰 때만 묻는다."""
    if key != NO_REPO and get(conn, key) is None:
        raise PickRefused(400, key, key, UNKNOWN)
    try:
        with driver.choosing(None, model) if model else contextlib.nullcontext():
            launchable(conn, key)
    except NoLaunchRepo as e:
        raise PickRefused(409, key, NO_REPO_NAME if key == NO_REPO else names(conn).get(key, key), e.why) from None


@driver.asks_issue
def check_launch(conn, iid):
    """이슈(인박스 조각도)가 지금 풀리는 저장소에서 세션을 띄울 수 있나 — 못 띄우면 `PickRefused`(409). 이슈를 만들거나 올린 **뒤에**
    거절하면 반쪽이 남으므로 그런 길은 쓰기 앞에서 부른다. 「안 정함」 이슈는 카드 없이 「저장소를 먼저 고른다」(`PICK_FIRST`, 이슈 규칙의
    거절이라 글 그대로 보인다 — 갈림길 2)."""
    try:
        launch_cwd(conn, iid)
    except UndecidedRepo:
        raise PickRefused(409, "", UNDECIDED_NAME, PICK_FIRST, rule=True) from None
    except NoLaunchRepo as e:
        import pcpick           # 함수 안 — `launchable` 과 같다
        key = repo_key_for(conn, iid)
        if pcpick.elsewhere(conn, key):
            return
        name = NO_REPO_NAME if key == NO_REPO else names(conn).get(key, key) or UNDECIDED_NAME
        raise PickRefused(409, key, name, e.why) from None


def swap_tag(tags, key):
    """태그열에서 `repo:` 를 모두 떼고 첫 `repo:` 가 있던 자리(없었으면 맨 끝)에 `key` 를 둔다. 빈 `key` 면 떼기만 한다."""
    parts = [t.strip() for t in (tags or "").split(",")]
    at = next((i for i, t in enumerate(parts) if t.startswith(REPO_TAG_PREFIX)), len(parts))
    new = [REPO_TAG_PREFIX + key] if key else []
    return tracker.norm_tags(",".join(
        t for t in parts[:at] + new + parts[at:] if t in new or not t.startswith(REPO_TAG_PREFIX)))


def team_pick_keys(conn, iid):
    """팀 이슈가 골라도 되는 저장소 키 — 등록된 팀 저장소(`repo.team`, 저장소 화면 판정의 `team`) 전부, 등록 순. 꺼졌거나 세션을
    못 띄우는 것도 든다(그 거절은 `check_pick` 몫이다). 팀 번호 이슈가 아니면(합류 안 한 콘솔도) None — 규칙이 없다. 「저장소
    없음」·「안 정함」(빈 키)은 어느 쪽이든 들지 않는다. `pick` 의 팀 규칙과 저장소를 묻는 결정 카드의 보기가 함께 쓴다."""
    if not teamrange.is_team_id(conn, "issue", iid):
        return None
    return [r["key"] for r in rows(conn) if r.get("team")]


def merge_queued(conn, iid):
    """이 이슈의 머지 요청이 줄에 서 있나(`tracker.MERGE_OPEN_STATES`) — 서 있으면 저장소를 다시 고르지 못한다."""
    marks = ",".join("?" * len(tracker.MERGE_OPEN_STATES))
    return conn.execute(f"SELECT 1 FROM merge_request WHERE issue_id=? AND state IN ({marks}) LIMIT 1",
                        (iid, *tracker.MERGE_OPEN_STATES)).fetchone() is not None


def merge_queued_repo(conn, iid):
    """줄에 선 머지 요청이 선 줄의 저장소 키 — 요청이 없으면 None. 요청 행의 `repo` 칸 그대로다: 칸이 빈 옛 행은 빈 글을 낸다(그 줄이
    기본 저장소라는 뜻이지만 여기서 기본 저장소를 읽지 않는다 — 이슈 판정 파일은 기본 저장소를 안 읽는다, `tests/test_no_default_judge.py`).
    요청이 여럿이면 먼저 선 것. 다시 고르기 화면이 「머지 요청이 X 줄에 있다」를 미리 말할 때 쓴다."""
    marks = ",".join("?" * len(tracker.MERGE_OPEN_STATES))
    r = conn.execute(f"SELECT repo FROM merge_request WHERE issue_id=? AND state IN ({marks}) ORDER BY id LIMIT 1",
                     (iid, *tracker.MERGE_OPEN_STATES)).fetchone()
    return None if r is None else r[0] or ""


def pick(conn, iid, key, *, where, undo=False, was=None):
    """이슈의 저장소를 `key` 로 바꾼다(빈 글이면 「안 고름」) → `{"prev": 앞 태그 키(없으면 빈 글), "key", "changed"}`.

    `repo:` 태그만 갈아 끼우고 로그 `[저장소] A → B — <where>` 한 줄을 같은 거래로 남긴다. 지금 값과 같으면 아무것도 안 쓴다.
    `was` 는 화면이 아는 앞 키다(안 고름은 빈 글, None 이면 안 견준다) — 지금 키와 다르면 `PickStale` 이고 아무것도 안 쓴다. 견주기와
    쓰기는 한 거래다(이슈 #20621). 못 바꾸면 `PickRefused`. `undo` 는 되돌리기다 — 마지막 `[저장소]` 로그가 바꾼 바로 그 앞 값이면 모르는 키나 못 띄우는 저장소라도
    되돌린다. 다시 고르기의 서버 규칙 둘(이슈 #20179 판 2) — 이 이슈의 머지 요청이 줄에 서 있으면(`merge_queued`) `MERGE_QUEUED`,
    팀 이슈가 팀 저장소(`team_pick_keys`) 밖으로 가면 `TEAM_ONLY`(둘 다 409) — 은 되돌리기에도 걸리고 저장소 검사보다 먼저다
    (팀 이슈에 모르는 키는 팀 규칙이 막는다). 산 세션은 막지 않는다 — 고르고, 화면이 「지금 폴더에서 계속 돈다」를
    말한다. 커밋하므로 거래 밖에서 부른다."""
    team_was, label = tracker.team_was(conn, iid), _pick_label(conn, iid)
    with conn:
        conn.execute("BEGIN IMMEDIATE")             # 태그를 읽고 쓰는 사이에 남의 태그 저장이 끼지 않게
        row = conn.execute("SELECT tags FROM issue WHERE id=?", (iid,)).fetchone()
        if row is None:
            raise PickRefused(404, key, label(key), "없는 이슈다")
        prev = tag_repo(row["tags"])
        if was is not None and prev != was:
            raise PickStale(key, prev)
        if prev == key:
            return {"prev": prev, "key": key, "changed": False}
        allowed = team_pick_keys(conn, iid)
        if merge_queued(conn, iid):
            raise PickRefused(409, key, label(key), MERGE_QUEUED, rule=True)
        if allowed is not None and key not in allowed:
            raise PickRefused(409, key, label(key), TEAM_ONLY, rule=True)
        if key and not (undo and last_pick(conn, iid).startswith(f"{PICK_HEAD} {label(key)} → {label(prev)} — ")):
            check_pick(conn, key)
        tracker.update(conn, iid, commit=False, tags=swap_tag(row["tags"], key))
        tracker.add_log(conn, iid, f"{PICK_HEAD} {label(prev)} → {label(key)} — {where}", commit=False)
        if key and tracker.NO_LAUNCH_TAG in (row["tags"] or "").split(","):
            _free_stop(conn, iid)
    tracker.team_gained(conn, iid, team_was)
    return {"prev": prev, "key": key, "changed": True}


def pick_default(conn, project_key, key):
    """화면에서 프로젝트의 기본 저장소를 정한다(빈 글이면 푼다) → 바뀌었나. 지금 값과 같으면 아무것도 안 쓴다 — 그 저장소가 그새 세션을
    못 띄우게 됐어도 그대로 두는 것은 된다. 없는 프로젝트는 `ValueError`, 못 고르는 저장소는 `PickRefused` 이고 그때도 쓴 것이 없다.
    커밋하므로 거래 밖에서 부른다. CLI(`set_default`)는 못 띄우는 저장소도 받는다."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        p = tracker.project_get(conn, project_key)
        if p and p["default_repo"] == key:
            return False
        if p and key:
            check_pick(conn, key)
        set_default(conn, project_key, key)
    return True


def _pick_label(conn, iid):
    """`[저장소]` 로그가 키를 부르는 이름 — 빈 키는 「안 고름(풀리는 저장소)」(프로젝트·화면 보내기 기본이 있을 때)이고 그것도
    없으면 「안 정함」, `NO_REPO` 는 「저장소 없음」. 옛 로그 「안 고름(<전체 기본>)」과는 글이 달라 배포 전에 고른 것의 되돌리기만
    못 맞춘다(이슈 #20179 판 2 — 받아들였다)."""
    named, base = {**names(conn), NO_REPO: NO_REPO_NAME}, unpicked_key(conn, iid)[0]
    return lambda k: named.get(k, k) if k else f"안 고름({named.get(base, base)})" if base else UNDECIDED_NAME


def picked_from(conn, iid, prev):
    """마지막 `[저장소]` 로그가 `prev` 를 지금 태그로 바꾼 것이면 그때(`issue_log.at`), 아니면 빈 글."""
    r = conn.execute("SELECT text, at FROM issue_log WHERE issue_id=? AND substr(text,1,?)=? ORDER BY id DESC LIMIT 1",
                     (iid, len(PICK_HEAD), PICK_HEAD)).fetchone()
    label = _pick_label(conn, iid)
    return r["at"] if r and r["text"].startswith(f"{PICK_HEAD} {label(prev)} → {label(issue_tag_repo(conn, iid))} — ") else ""


def last_pick(conn, iid):
    """마지막 `[저장소]` 로그 글 — 없으면 빈 글."""
    r = conn.execute("SELECT text FROM issue_log WHERE issue_id=? AND substr(text,1,?)=? ORDER BY id DESC LIMIT 1",
                     (iid, len(PICK_HEAD), PICK_HEAD)).fetchone()
    return r["text"] if r else ""


# ------------------------------------------------------------------ 저장소를 묻는 결정(이슈 #20179 판 2 작업 2)
# 「안 정함」 이슈의 무인 발사는 발사 자리에서 멈추고 이 카드 하나를 올린다. 카드는 제목 글자로 알아보고, 보기 글에 키를 실어 답에서
# 되읽는다(결정 표에 칸을 더하지 않는다 — 갈림길 3). 답은 재개 머리(`batch.resume_on_decision`)와 발사 자리가 `apply_repo_answer` 로 받는다.
# 저장소를 고르지 않은 답(「현 상태 유지」·글)은 「띄우지 마라」다(이슈 #20596) — 재개 머리가 「사람이 띄울 판」 표식으로 멈추고(`keep_stop`),
# 표식이 떨어진 채 닿는 무인 발사도 발사 자리(`dispatch.launch_place`)가 새 카드 없이 같은 멈춤으로 돌려보낸다.

ASK_TITLE = "세션을 띄울 저장소"
ASK_BG = "이 이슈는 어느 저장소 일인지 안 정해져 사람 없이 띄우지 않았다"
ASK_NONE = "저장소 없음 — 중립 작업 폴더에서 뜬다"
ASK_OPT = "{name} — repo:{key} 를 달고 그 저장소에서 뜬다"
_ASK_KEY_RE = re.compile(r" — repo:(\S+) 를 달고 그 저장소에서 뜬다$")
ASKED = "저장소를 묻는 결정을 올렸다"
ASK_LOG = "[발사 자리]"                     # 카드를 올린 기록 머리
NO_ASK_OPTS = "띄울 수 있는 저장소가 없다"   # 보기가 비어 카드를 올리지 않은 거절의 짧은 까닭
STOP_HEAD = "[발사 멈춤]"                   # 고르지 않은 답이 단 「사람이 띄울 판」의 기록 머리 — `diagnose.mark_by` 가 읽는다
STOP_FREE_LOG = "[발사 멈춤 풀림] 저장소가 정해졌다"


def asked_text(iid, seq):
    """카드를 올린(또는 이미 열린) 무인 발사의 거절 글."""
    return f"{UNDECIDED} — {ASKED}({iid}.{seq}), 답하면 그 저장소에서 뜬다"


def ask_options(conn, iid):
    """카드 보기 `[(키, 글)]` — 세션을 띄울 수 있는 등록 저장소마다 하나(등록 차례)와 「저장소 없음」(`NO_REPO`, 중립 작업 폴더). 팀
    이슈면 다시 고르기의 팀 규칙(`team_pick_keys`)이 허락하는 팀 저장소만 두고 「저장소 없음」은 두지 않는다 — 보기마다 `pick` 이 받고
    그 자리에서 뜬다. 못 띄우는 것(꺼짐·안 묶음·폴더 없음·신뢰 없음)은 빠진다."""
    allowed, named, out = team_pick_keys(conn, iid), names(conn), []
    for r in rows(conn):
        if allowed is not None and r["key"] not in allowed:
            continue
        try:
            launchable(conn, r["key"])
        except NoLaunchRepo:
            continue
        out.append((r["key"], ASK_OPT.format(name=named.get(r["key"], r["key"]), key=r["key"])))
    if allowed is None:
        try:
            launch_path(conn, NO_REPO, make=False)
            out.append((NO_REPO, ASK_NONE))
        except NoLaunchRepo:
            pass
    return out


def open_ask(conn, iid):
    """이 이슈에 답을 기다리는 저장소 카드 — 없으면 None(가장 최근 것)."""
    return conn.execute("SELECT * FROM issue_decision WHERE issue_id=? AND title=? AND state='open' ORDER BY id DESC LIMIT 1",
                        (iid, ASK_TITLE)).fetchone()


def ask_repo(conn, iid):
    """저장소를 묻는 카드를 올린다 → `(결정 id, seq, 새로 올렸나)`. 이미 열린 카드가 있으면 그것을 돌려주고 아무것도 안 쓴다. 올리면
    `wait:decision` 표식을 달고(답하면 재개가 띄운다) `[발사 자리]` 기록 한 줄을 남긴다. 권장도 기본값도 없다 — 기본값이 없어 자동 확정되지
    않는다. 폰 알림은 부르는 쪽(`dispatch.launch_place`) 몫이다. 커밋한다. 띄울 수 있는 보기가 없으면(`ask_options` 가 빈 목록 — 띄울
    팀 저장소가 없는 팀 이슈 등) 아무것도 안 쓰고 `UndecidedRepo` 가 아닌 보통의 `NoLaunchRepo` 다(발사 자리 거절 갈래가 받는다)."""
    row = open_ask(conn, iid)
    if row is not None:
        return row["id"], row["seq"], False
    opts = ask_options(conn, iid)
    if not opts:
        # 고를 보기가 없으면 카드는 「현 상태 유지」 하나뿐이라 물을 것이 없다(리뷰 Minor 1) — 카드 대신 보통의 발사 자리 거절이다
        raise NoLaunchRepo(f"{UNDECIDED} — {NO_ASK_OPTS}, 저장소를 묻는 결정을 올리지 않았다", NO_ASK_OPTS)
    did = tracker.add_decision(conn, iid, title=ASK_TITLE, body=ASK_BG, options=[t for _k, t in opts])
    seq = tracker.get_decision(conn, did)["seq"]
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    tracker.add_log(conn, iid, f"{ASK_LOG} {UNDECIDED} — 사람 없이 띄우지 않고 {ASKED}({iid}.{seq})")
    return did, seq, True


def answer_key(row):
    """답한 저장소 카드의 키 — 보기 글에서 되읽는다. 「저장소 없음」 보기는 `NO_REPO`, 「현 상태 유지」·글 답·모르는 글은 None(「안 정함」에
    두고 멈춘다 — `kept_card`)."""
    opts = tracker.decision_options(row)
    n = row["answer_opt"]
    if not n or not 1 <= n <= len(opts):
        return None
    text = opts[n - 1]
    if text == ASK_NONE:
        return NO_REPO
    m = _ASK_KEY_RE.search(text)
    return m.group(1) if m else None


def kept_card(conn, iid):
    """사람이 저장소를 고르지 않고 답해(「현 상태 유지」·글 답, `answer_key` 가 None) 무인 발사가 멈춘 이슈면 그 카드 행, 아니면 None(이슈
    #20596). 가장 최근에 답한 저장소 카드 하나로 정한다 — 그 뒤에 다른 결정에 답했어도 저장소는 여전히 모르니 멈춘 채다. 저장소가 정해졌거나
    (꼬리표·프로젝트 기본) 답을 기다리는 카드가 있으면 멈춘 것이 아니다."""
    d = conn.execute("SELECT * FROM issue_decision WHERE issue_id=? AND title=? AND state='answered'"
                     " ORDER BY answered_at DESC, id DESC LIMIT 1", (iid, ASK_TITLE)).fetchone()
    if d is None or answer_key(d) is not None or repo_key_for(conn, iid) or open_ask(conn, iid) is not None:
        return None
    return d


def kept_text(iid, seq):
    """멈춘 까닭 — 이슈 로그와 막힌 발사 줄이 같이 쓴다."""
    return f"저장소 카드({iid}.{seq})에 저장소를 고르지 않고 답했다 — 저장소를 고르거나 직접 띄우면 풀린다"


def last_answer(conn, iid, card):
    """`card`(답한 결정 행)가 이 이슈에서 가장 최근에 답한 결정인가. 세션이 스스로 정한 것(`session-decided`)은 답이 아니라 뺀다(이슈 #20836)."""
    d = conn.execute("SELECT id FROM issue_decision WHERE issue_id=? AND state='answered' AND COALESCE(answered_by,'')<>'session-decided'"
                     " ORDER BY answered_at DESC, id DESC LIMIT 1", (iid,)).fetchone()
    return d is not None and d["id"] == card["id"]


def keep_stop(conn, iid, *, once=False):
    """멈출 이슈(`kept_card`)면 「사람이 띄울 판」 표식을 달고 까닭 한 줄을 남긴다 → 카드 행, 멈출 것이 없으면 None. 표식이 이미 있으면 로그도 안
    남긴다. `once` 는 이 답으로 이미 멈춘 적이 있으면 손대지 않는다 — 그 뒤에 표식을 뗀 것은 사람이다(예약을 걸었다). 커밋한다."""
    d = kept_card(conn, iid)
    if d is None:
        return None
    if once and conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND substr(text,1,?)=? AND at>=? LIMIT 1",
                             (iid, len(STOP_HEAD), STOP_HEAD, d["answered_at"] or "")).fetchone():
        return d
    if tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG):
        tracker.add_log(conn, iid, f"{STOP_HEAD} {kept_text(iid, d['seq'])}")
    return d


def _free_stop(conn, iid):
    """저장소가 정해져 `keep_stop` 의 멈춤을 푼다 → 풀었나. 지금 선 표식을 그 멈춤이 달았을 때만이다(넘긴 세션·예약 취소·발사 실패가 단 표식은 둔다).
    커밋하지 않는다."""
    import diagnose     # 지연 import — diagnose 가 이 모듈을 싣는다
    if diagnose.mark_by(tracker.logs(conn, iid))[0] == "repo" and tracker.claim_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG, commit=False):
        tracker.add_log(conn, iid, STOP_FREE_LOG, commit=False)
        return True
    return False


def free_stops(conn):
    """저장소가 `pick` 아닌 길(태그 편집, 기본 저장소가 있는 프로젝트 연결)로 정해진 이슈의 멈춤을 푼다 → 푼 이슈 번호. 배치 tick 이 승인
    대기열을 고르기 앞에서 부른다. 커밋한다."""
    out = []
    for r in conn.execute(
            "SELECT id FROM issue_task WHERE state<>'done' AND instr(',' || tags || ',', ',' || ? || ',')>0 AND "
            + tracker.mine_clause(conn, "issue_task.id") +
            " AND EXISTS (SELECT 1 FROM issue_log l WHERE l.issue_id=issue_task.id AND substr(l.text,1,?)=?)",
            (tracker.NO_LAUNCH_TAG, len(STOP_HEAD), STOP_HEAD)).fetchall():
        if repo_key_for(conn, r["id"]) and _free_stop(conn, r["id"]):
            out.append(r["id"])
    conn.commit()
    return out


def apply_repo_answer(conn, iid):
    """답이 온 저장소 카드가 있고 그 뒤로 꼬리표가 안 붙었으면 답한 저장소로 고른다 → `pick` 의 값, 할 것이 없으면 None.

    가장 최근에 답한 저장소 카드 하나만 본다. 지금 꼬리표가 있거나 답한 뒤 `[저장소]` 기록이 있으면(이미 받았거나 사람이 따로 골랐다)
    아무것도 안 한다. 답의 출처는 가리지 않는다 — 꼬리표는 재개가 띄우지 않는 길에서도 붙는다. `pick` 이 거절하면(`PickRefused`)
    `NoLaunchRepo` 다(부르는 쪽은 그것만 받는다). 바꾸면 커밋하므로 거래 밖에서 부른다."""
    d = conn.execute("SELECT * FROM issue_decision WHERE issue_id=? AND title=? AND state='answered'"
                     " ORDER BY answered_at DESC, id DESC LIMIT 1", (iid, ASK_TITLE)).fetchone()
    if d is None or issue_tag_repo(conn, iid):
        return None
    key = answer_key(d)
    if key is None:
        return None
    if conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND substr(text,1,?)=? AND at>=? LIMIT 1",
                    (iid, len(PICK_HEAD), PICK_HEAD, d["answered_at"] or "")).fetchone():
        return None
    try:
        return pick(conn, iid, key, where=f"결정 {iid}.{d['seq']} 답")
    except PickRefused as e:
        raise NoLaunchRepo(f"결정 {iid}.{d['seq']} 답의 저장소({e.name})로 못 바꿨다 — {e.why}", e.why) from None


# ------------------------------------------------------------------ 선언 검증(순수)

class _Bad(Exception):
    pass


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _str_list(v, *, nonempty=False):
    return isinstance(v, list) and all(isinstance(x, str) for x in v) and (bool(v) or not nonempty)


def _keys(tbl, where, allowed, required=()):
    """표 꼴·schema 밖 키·필수 키를 본다. `where` 는 절 이름(최상위는 "")."""
    if not isinstance(tbl, dict):
        raise _Bad(f"형식 오류: {where} 는 표여야 한다")
    for k in tbl:
        if k not in allowed:
            raise _Bad(f"schema 밖 키: {where + '.' if where else ''}{k}")
    for k in required:
        if k not in tbl:
            raise _Bad(f"필수 키 없음: {where + '.' if where else ''}{k}")


def _type(ok, where, what):
    if not ok:
        raise _Bad(f"형식 오류: {where} 는 {what}이어야 한다")


_TASK_KEYS = ("key", "name", "action", "run", "prompt", "timeout", "lock")


def _tasks(items, where, *, extra=()):
    """`[[jobs]]`·`[[on.merge]]`·`[[on.push]]` 목록 하나. 키 형식·중복·action 별 규칙."""
    _type(isinstance(items, list), where, "표 목록")
    seen = set()
    for i, t in enumerate(items):
        w = f"{where}[{i}]"
        _keys(t, w, _TASK_KEYS + tuple(extra), ("key", "action"))
        key = t["key"]
        _type(isinstance(key, str) and bool(KEY_RE.fullmatch(key)), f"{w}.key", "키 형식 문자열")
        if key in seen:
            raise _Bad(f"키 중복: {where} 의 {key}")
        seen.add(key)
        if "name" in t:
            _type(isinstance(t["name"], str), f"{w}.name", "문자열")
        if "timeout" in t:
            _type(_is_int(t["timeout"]) and t["timeout"] > 0, f"{w}.timeout", "양의 정수")
        if "lock" in t:
            _type(isinstance(t["lock"], bool), f"{w}.lock", "참·거짓")
        action = t["action"]
        if action == "command":
            if "run" not in t:
                raise _Bad(f"필수 키 없음: {w}.run")
            _type(_str_list(t["run"], nonempty=True), f"{w}.run", "비지 않은 문자열 목록")
            if "prompt" in t:
                raise _Bad(f"형식 오류: {w}.prompt 는 action=command 에 쓰지 않는다")
        elif action == "session":
            if "prompt" not in t:
                raise _Bad(f"필수 키 없음: {w}.prompt")
            _type(isinstance(t["prompt"], str) and bool(t["prompt"].strip()), f"{w}.prompt",
                  "비지 않은 문자열")
            if "run" in t:
                raise _Bad(f"형식 오류: {w}.run 은 action=session 에 쓰지 않는다")
        elif action == "plugin":
            if "run" not in t:
                raise _Bad(f"필수 키 없음: {w}.run")
            _type(isinstance(t["run"], str) and bool(_PLUGIN_RUN_RE.match(t["run"])), f"{w}.run",
                  "<플러그인>.<잡 키> 꼴 문자열")
            if "prompt" in t:
                raise _Bad(f"형식 오류: {w}.prompt 는 action=plugin 에 쓰지 않는다")
        else:
            raise _Bad(f"형식 오류: {w}.action 은 command·session·plugin 중 하나여야 한다")
        if "when" in t:
            # 꼴 밖의 요일·시각은 그 작업만 조용히 빠지는 것이 아니라 선언 오류다(R6) — 빠지면 사람은 선언에
            # 적힌 시각을 믿고, 작업은 영영 안 돈다.
            _type(isinstance(t["when"], list), f"{w}.when", "표 목록")
            for j, slot in enumerate(t["when"]):
                ww = f"{w}.when[{j}]"
                _keys(slot, ww, ("dow", "at"), ("at",))
                _type(isinstance(slot["at"], str) and bool(repo_jobs.AT_RE.fullmatch(slot["at"])),
                      f"{ww}.at", "HH:MM(00:00~23:59) 문자열")
                if "dow" in slot:
                    _type(isinstance(slot["dow"], str), f"{ww}.dow", "문자열")
                    try:
                        repo_jobs.parse_dow(slot["dow"])
                    except ValueError as e:
                        raise _Bad(f"형식 오류: {ww}.dow — {e}") from None
        if "after" in t:
            _type(_is_int(t["after"]) and t["after"] >= 0, f"{w}.after", "0 이상의 정수")
        if "detach" in t:
            # 머지 줄 락 밖 분리 실행(이슈 #2380) — `on.merge` 만 받는다(`extra`). 락 안 실행이 필요한 `lock = true` 와는
            # 뜻이 반대이고, 분리 유닛은 `command` 만 돈다.
            _type(isinstance(t["detach"], bool), f"{w}.detach", "참·거짓")
            if t["detach"] and action != "command":
                raise _Bad(f"형식 오류: {w}.detach 는 action=command 에만 쓴다")
            if t["detach"] and t.get("lock"):
                raise _Bad(f"형식 오류: {w}.detach 와 lock = true 는 함께 쓰지 않는다")
        if "where" in t:
            # 도는 자리(이슈 #20676) — 안 적으면 저장소의 집이다. `on.merge` 는 머지가 돈 집에서 늘 도니 안 받는다(`extra`)
            if t["where"] not in ("home", "console"):
                raise _Bad(f"형식 오류: {w}.where 는 home·console 중 하나여야 한다")
        if "line" in t:
            # 무거운 시험 한 줄(이슈 #20701) — `[[jobs]]` 만 받는다(`extra`). 줄에 서는 동안 머지 락을 쥐고 있을 수 없어 `lock` 과 못 쓴다.
            _type(isinstance(t["line"], str) and bool(_PCRUN_KIND_RE.fullmatch(t["line"])), f"{w}.line", "pc-run 종류 이름")
            if action != "command":
                raise _Bad(f"형식 오류: {w}.line 은 action=command 에만 쓴다")
            if t.get("lock"):
                raise _Bad(f"형식 오류: {w}.line 과 lock = true 는 함께 쓰지 않는다")


_PCRUN_HERE_LOCK_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")                        # 「여기서 돈다」 잠금 파일 이름(`here-<이름>.lock`)
_PCRUN_KIND_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")             # `pcs.KIND_RE` 와 같은 식(repos 는 pcs 를 import 하지 않는다)
_PCRUN_NEED_RE = re.compile(r"(?:python|node|playwright|java)>=[0-9]+\.[0-9]+|[A-Za-z0-9_.-]{1,64}")
_PCRUN_SYNC_RE = re.compile(r"[a-z0-9_]{1,32}")
_PCRUN_ENVKEY_RE = re.compile(r"[A-Z_][A-Z0-9_]{0,63}")
_PCRUN_ENVVAL_RE = re.compile(r"(sync|site):([a-z0-9_]{1,32})")


def _pcrun(pc):
    """`[pcrun.kinds.<종류>]` — 무거운 일을 PC 로 보낼 때 종류마다 명령·메모리·필요한 것·맞출 것·환경(이슈 #20228 판 3)."""
    _keys(pc, "pcrun", ("kinds",), ("kinds",))
    ks = pc["kinds"]
    _type(isinstance(ks, dict) and bool(ks), "pcrun.kinds", "비지 않은 표")
    for name, k in ks.items():
        _type(bool(_PCRUN_KIND_RE.fullmatch(name)), "pcrun.kinds", "[a-z0-9][a-z0-9-]{0,31} 꼴 종류 이름의 표")
        w = f"pcrun.kinds.{name}"
        _keys(k, w, ("cmd", "mem_mb", "needs", "sync", "env", "results", "tower", "here_lock", "here_cmd", "usage"),
              ("cmd", "mem_mb"))
        c = k["cmd"]
        _type(_str_list(c, nonempty=True) and not c[0].startswith("/") and ".." not in c[0].split("/"),
              f"{w}.cmd", "비지 않은 문자열 목록(첫 칸은 절대경로·.. 없는 저장소 상대 경로)")
        _type(_is_int(k["mem_mb"]) and 256 <= k["mem_mb"] <= 65536, f"{w}.mem_mb", "256~65536 정수")
        if "needs" in k:
            _type(_str_list(k["needs"]) and all(_PCRUN_NEED_RE.fullmatch(x) for x in k["needs"]),
                  f"{w}.needs", "python·node·playwright·java>=M.N 이나 [A-Za-z0-9_.-]{1,64} 꼴 문자열 목록")
        if "results" in k:
            _type(isinstance(k["results"], bool), f"{w}.results", "참·거짓")
        if "tower" in k:
            _type(isinstance(k["tower"], bool), f"{w}.tower", "참·거짓")
        if "here_lock" in k:
            _type(isinstance(k["here_lock"], str) and bool(_PCRUN_HERE_LOCK_RE.fullmatch(k["here_lock"])),
                  f"{w}.here_lock", "[A-Za-z0-9_-]{1,32} 꼴 문자열")
        if "here_cmd" in k:
            # 이 머신에서 도는 몫은 `cmd` 대신 이 명령이다(이슈 #20701) — 빈 목록은 없는 것과 같다
            h = k["here_cmd"]
            _type(_str_list(h) and all(h) and (not h or not h[0].startswith("/") and ".." not in h[0].split("/")),
                  f"{w}.here_cmd", "빈 글 없는 문자열 목록 — 첫 단어는 저장소 상대 경로(`..` 없이)")
        if "usage" in k:
            _type(isinstance(k["usage"], str) and 0 < len(k["usage"]) <= 300 and "\n" not in k["usage"],
                  f"{w}.usage", "한 줄 문자열(1~300자) — 발사문에 `pc-run <종류> --out <자리> -- ` 뒤로 실리는 쓰는 법")
        if "sync" in k:
            _type(_str_list(k["sync"]) and all(_PCRUN_SYNC_RE.fullmatch(x) for x in k["sync"]),
                  f"{w}.sync", "[a-z0-9_]{1,32} 꼴 문자열 목록")
        if "env" in k:
            e = k["env"]
            _type(isinstance(e, dict) and all(_PCRUN_ENVKEY_RE.fullmatch(a) and isinstance(v, str)
                                              and _PCRUN_ENVVAL_RE.fullmatch(v) for a, v in e.items()),
                  f"{w}.env", "{대문자 이름 = \"sync:<이름>\" 또는 \"site:<이름>\"} 표")
            for a, v in e.items():
                kind, _, ref = v.partition(":")
                if kind == "sync" and ref not in k.get("sync", []):
                    raise _Bad(f"형식 오류: {w}.env 의 {a} 는 이 종류의 sync 에 없는 {ref} 를 가리킨다")


def _check(m, base):
    _keys(m, "", ("schema", "repo", "gate", "merge", "sync", "submit", "push", "deploy", "code", "jobs", "on", "pcrun",
                  "proof", "shared"),
          ("schema", "repo", "gate"))
    _type(_is_int(m["schema"]) and m["schema"] == 1, "schema", "1")

    _keys(m["repo"], "repo", ("label", "base"), ("base",))
    if "label" in m["repo"]:
        _type(isinstance(m["repo"]["label"], str), "repo.label", "문자열")
    _type(isinstance(m["repo"]["base"], str), "repo.base", "문자열")
    if m["repo"]["base"] != base:
        raise _Bad(f"base 불일치: 선언 {m['repo']['base']} ≠ 등록 {base}")

    g = m["gate"]
    _keys(g, "gate", ("cmd", "cwd", "marks", "slots", "remote", "timeout", "ledger", "skip_check", "all", "rerun", "quick",
                      "all_kind", "bundle"), ("cmd",))
    _type(_str_list(g["cmd"], nonempty=True), "gate.cmd", "비지 않은 문자열 목록")
    if "cwd" in g:
        _type(isinstance(g["cwd"], str), "gate.cwd", "문자열")
    if "marks" in g:
        _type(_str_list(g["marks"]), "gate.marks", "문자열 목록")
    if "slots" in g:
        _type(isinstance(g["slots"], bool), "gate.slots", "참·거짓")
    if "timeout" in g:
        # 머지 워커가 로컬 게이트에 거는 시한(초). 없으면 `merge_worker.GATE_TIMEOUT_SEC`(이슈 #1456)
        _type(_is_int(g["timeout"]) and g["timeout"] > 0, "gate.timeout", "양의 정수")
    if "ledger" in g:
        # 트리 단위 게이트 기록·생략을 켠다(이슈 #1527). 없으면 꺼짐
        _type(isinstance(g["ledger"], bool), "gate.ledger", "참·거짓")
    if "bundle" in g:
        # 줄에서 기다리던 머지를 한 게이트로 묶게 한다(이슈 #20701, `mergebundle`). 없으면 꺼짐
        _type(isinstance(g["bundle"], bool), "gate.bundle", "참·거짓")
    if "remote" in g:
        r = g["remote"]
        _keys(r, "gate.remote", ("client", "args", "local_share"), ("client", "args"))
        _type(isinstance(r["client"], str) and bool(r["client"]), "gate.remote.client",
              "비지 않은 문자열")
        _type(_str_list(r["args"]), "gate.remote.args", "문자열 목록")
        if "local_share" in r:
            # 아무도 읽지 않는다. 옛 선언에 남아 있을 수 있어 받아만 둔다 — 거절하면 그 저장소의 큐가 선다
            _type(_is_int(r["local_share"]) and r["local_share"] > 0, "gate.remote.local_share",
                  "양의 정수")
    if "skip_check" in g:
        # 게이트 생략 갈래(브랜치가 base 를 담았다)에서도 큐가 직접 도는 짧은 점검(이슈 #2285). marks 없이는 종료코드만
        # 믿게 되니 필수다 — `[submit]` 과 같은 이유.
        sc = g["skip_check"]
        _keys(sc, "gate.skip_check", ("cmd", "cwd", "marks", "timeout"), ("cmd", "marks"))
        _type(_str_list(sc["cmd"], nonempty=True), "gate.skip_check.cmd", "비지 않은 문자열 목록")
        if "cwd" in sc:
            _type(isinstance(sc["cwd"], str), "gate.skip_check.cwd", "문자열")
        _type(_str_list(sc["marks"], nonempty=True), "gate.skip_check.marks", "비지 않은 문자열 목록")
        if "timeout" in sc:
            _type(_is_int(sc["timeout"]) and sc["timeout"] > 0, "gate.skip_check.timeout", "양의 정수")
    for k in ("all", "rerun"):
        # `all` 은 앞 시험이 져도 끝까지 도는 전체 시험, `rerun` 은 진 시험만 다시 도는 명령이다(이슈 #20121)
        if k in g:
            _type(_str_list(g[k], nonempty=True), f"gate.{k}", "비지 않은 문자열 목록")
    if "quick" in g:
        # 머지마다 전체 시험 대신 도는 짧은 점검과, 전체 시험을 먼저 받을 요청을 고르는 두 칸(이슈 #20121,
        # `merge_worker._gate_quick`). 빨강이면 `rerun` 으로 기준 브랜치와 견주고 `all` 로 끝까지 도니 둘 다 있어야 한다.
        q = g["quick"]
        cells = ("cmd", "marks", "timeout", "full_paths", "full_grep")
        _keys(q, "gate.quick", cells, cells)
        _type(_str_list(q["cmd"], nonempty=True), "gate.quick.cmd", "비지 않은 문자열 목록")
        _type(_str_list(q["marks"], nonempty=True), "gate.quick.marks", "비지 않은 문자열 목록")
        _type(_is_int(q["timeout"]) and q["timeout"] > 0, "gate.quick.timeout", "양의 정수")
        fp = q["full_paths"]
        _type(_str_list(fp, nonempty=True) and all(x.strip() for x in fp), "gate.quick.full_paths",
              "빈 글 없는 비지 않은 문자열 목록")
        _type(isinstance(q["full_grep"], str) and bool(q["full_grep"]), "gate.quick.full_grep", "비지 않은 문자열")
        for k in ("all", "rerun"):
            if k not in g:
                raise _Bad(f"필수 키 없음: gate.{k}(gate.quick 이 쓴다)")
        # `remote` 는 함께 쓴다(이슈 #20228 판 3) — 짧은 점검이 로컬이든 PC 든 같은 `[gate.quick]` 이다.
        for k in ("skip_check", "ledger", "bundle"):     # 짧은 점검으로 머지하면 묶을 게이트가 없다
            if g.get(k):
                raise _Bad(f"형식 오류: gate.quick 은 gate.{k} 와 함께 쓰지 않는다")
    if "pcrun" in m:
        _pcrun(m["pcrun"])
    if "all_kind" in g:
        # main 점검의 전체 시험(`all`)을 보낼 pc-run 종류 이름(이슈 #20228 판 4, `maincheck._pcrun_argv`). 머지 게이트의
        # 전체 시험은 이 칸이 아니라 `[gate.remote]` 가 PC 로 보낸다.
        ak = g["all_kind"]
        _type(isinstance(ak, str) and "all" in g and ak in m.get("pcrun", {}).get("kinds", {}), "gate.all_kind",
              "gate.all 과 함께 쓰는, pcrun.kinds 에 선언한 종류 이름")

    if "merge" in m:
        # 이 경로를 바꾸는 브랜치는 머지하지 않고 보류한다(이슈 #20114, `merge_worker.hold_paths_reason`). git glob 꼴이고
        # `**` 가 폴더 여러 층이다. 빈 글은 모든 경로에 맞아 저장소 전체가 서므로 받지 않는다.
        _keys(m["merge"], "merge", ("hold_paths",))
        if "hold_paths" in m["merge"]:
            hp = m["merge"]["hold_paths"]
            _type(_str_list(hp) and all(x.strip() for x in hp), "merge.hold_paths", "빈 글 없는 문자열 목록")

    if "sync" in m:
        # 포크 저장소 — 머지 큐가 게이트 전에 원 저장소(`ref`)를 base 로 따라 받는다(이슈 #2420, `merge_worker.run_sync`).
        # `ref` 는 원격 추적 이름이다 — 충돌인지 재는 것도 브랜치가 충돌을 풀어 왔는지 재는 것도 이 이름으로 한다.
        sy = m["sync"]
        _keys(sy, "sync", ("cmd", "ref", "timeout"), ("cmd", "ref"))
        _type(_str_list(sy["cmd"], nonempty=True), "sync.cmd", "비지 않은 문자열 목록")
        _type(isinstance(sy["ref"], str) and bool(_BASE_RE.match(sy["ref"])) and "/" in sy["ref"].strip("/"),
              "sync.ref", "<원격>/<브랜치>")
        if "timeout" in sy:
            _type(_is_int(sy["timeout"]) and sy["timeout"] > 0, "sync.timeout", "양의 정수")

    if "shared" in m:
        # 모든 PC 의 세션이 함께 쓰는 저장소다(이슈 #20676, `gather.join`). `cmd` 는 받아 둔 다른 PC 의 커밋을 이 PC 의 기준 브랜치에
        # 합치는 명령이고, 뒤에 `<커밋> <저쪽 PC> <이 PC>` 가 붙는다. 저장소의 뿌리에서 돈다.
        _keys(m["shared"], "shared", ("cmd",), ("cmd",))
        _type(_str_list(m["shared"]["cmd"], nonempty=True) and all(x.strip() for x in m["shared"]["cmd"]), "shared.cmd",
              "빈 글 없는 비지 않은 문자열 목록")

    if "submit" in m:
        # 팀 제출 게이트(P5). 개인 모드는 이 절을 읽지 않지만 schema 안이라 막지는 않는다.
        sb = m["submit"]
        _keys(sb, "submit", ("gate", "cwd", "marks", "timeout"), ("gate",))
        _type(_str_list(sb["gate"], nonempty=True), "submit.gate", "비지 않은 문자열 목록")
        if "cwd" in sb:
            _type(isinstance(sb["cwd"], str), "submit.cwd", "문자열")
        # marks 없이 gate 만 있으면 종료코드 0 만 믿게 된다 — 판정 줄 없는 초록을 선언으로 못 낸다.
        if "marks" not in sb or not sb["marks"]:
            raise _Bad("필수 키 없음: [submit] gate 에는 marks 가 있어야 한다")
        _type(_str_list(sb["marks"]), "submit.marks", "문자열 목록")
        if "timeout" in sb:
            _type(_is_int(sb["timeout"]) and sb["timeout"] > 0, "submit.timeout", "양의 정수")

    if "push" in m:
        p = m["push"]
        _keys(p, "push", ("how", "job", "window", "after_merge"), ("how",))
        _type(p["how"] in ("batch", "direct", "none"), "push.how", "batch·direct·none 중 하나")
        if "job" in p:
            _type(isinstance(p["job"], str) and bool(p["job"]), "push.job", "비지 않은 문자열")
        elif p["how"] == "batch":
            raise _Bad("필수 키 없음: push.job(how=batch)")
        for k in ("window", "after_merge"):
            if k in p:
                _type(isinstance(p[k], bool), f"push.{k}", "참·거짓")

    if "deploy" in m:
        d = m["deploy"]
        _keys(d, "deploy", ("cmd", "cwd", "timeout"), ("cmd",))
        _type(_str_list(d["cmd"], nonempty=True), "deploy.cmd", "비지 않은 문자열 목록")
        if "cwd" in d:
            _type(isinstance(d["cwd"], str), "deploy.cwd", "문자열")
        if "timeout" in d:
            _type(_is_int(d["timeout"]) and d["timeout"] > 0, "deploy.timeout", "양의 정수")

    if "proof" in m:
        # 결과 리포트 증거 도구가 읽는 절(이슈 #20292) — 화면 항목이 잴 폭(데스크톱·폰). 읽는 곳은
        # `diff-report/proof.py` `repo_widths` 이고 머지 큐는 읽지 않는다. 거기도 같은 꼴만 받는다.
        _keys(m["proof"], "proof", ("widths",), ("widths",))
        w = m["proof"]["widths"]
        _type(isinstance(w, list) and bool(w) and all(_is_int(x) and x > 0 for x in w), "proof.widths",
              "비지 않은 양의 정수 목록")

    if "code" in m:
        _keys(m["code"], "code", ("snapshot_exclude",))
        if "snapshot_exclude" in m["code"]:
            _type(_str_list(m["code"]["snapshot_exclude"]), "code.snapshot_exclude", "문자열 목록")

    if "jobs" in m:
        _tasks(m["jobs"], "jobs", extra=("when", "line", "where"))
        for i, t in enumerate(m["jobs"]):
            if "line" in t:
                _type(t["line"] in m.get("pcrun", {}).get("kinds", {}), f"jobs[{i}].line", "pcrun.kinds 에 선언한 종류 이름")
    if "on" in m:
        _keys(m["on"], "on", ("merge", "push"))
        if "merge" in m["on"]:
            _tasks(m["on"]["merge"], "on.merge", extra=("detach",))
        if "push" in m["on"]:
            _tasks(m["on"]["push"], "on.push", extra=("after", "where"))
    # 작업 행의 키(`repo.<저장소>.<작업>`)에 트리거가 없다 — 절이 달라도 같은 키면 행 하나를 두 작업이 다툰다.
    seen = {}
    for where, items in (("jobs", m.get("jobs", [])), ("on.merge", m.get("on", {}).get("merge", [])),
                         ("on.push", m.get("on", {}).get("push", []))):
        for t in items:
            if t["key"] in seen:
                raise _Bad(f"키 중복: {seen[t['key']]} 와 {where} 의 {t['key']} — 작업 키는 절 사이에서도 하나다")
            seen[t["key"]] = where


def validate_manifest(text, *, base):
    """선언 원문 → `(정규화한 사전, "")` 또는 `(None, "<사유 한 줄>")`. 순수 함수.

    정규화는 빠진 선택 키를 채운다: `gate.cwd=""`·`gate.marks=[]`·`gate.slots=False`·
    `code.snapshot_exclude=[]`. `on.push[*].after` 는 채우지 않는다 — 빠졌으면 plugin 동작이 가리키는
    카탈로그 항목의 `after` 를 쓴다(P2 결정 6)."""
    try:
        m = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, TypeError) as e:
        return None, f"TOML 오류: {str(e).splitlines()[0] if str(e) else type(e).__name__}"
    try:
        _check(m, base)
    except _Bad as e:
        return None, str(e)
    m = copy.deepcopy(m)
    g = m["gate"]
    g.setdefault("cwd", "")
    g.setdefault("marks", [])
    g.setdefault("slots", False)
    m.setdefault("code", {}).setdefault("snapshot_exclude", [])
    return m, ""


SKIP_CHECK_TIMEOUT_DEFAULT = 300   # `[gate.skip_check]` timeout 기본(초, 이슈 #2285)
SYNC_TIMEOUT_DEFAULT = 300         # `[sync]` timeout 기본(초, 이슈 #2420)
SUBMIT_TIMEOUT_DEFAULT = 5400       # `[submit]` 이 있을 때 timeout 기본(초)
SUBMIT_TIMEOUT_FALLBACK = 1200      # `[submit]` 이 없어 `[gate]` 를 쓸 때 timeout(초)


def submit_of(m):
    """검증을 지난 선언 사전 → 제출 게이트 `{"cmd", "cwd", "marks", "timeout"}`. 순수 함수(DB·파일 0).

    `[submit]` 이 있으면 그 값(cwd 기본 "", timeout 기본 5400). 없으면 `[gate]` 의 `cmd`·`cwd`·`marks` 와
    timeout 1200. 실행기는 DB 가 없어 `spec_of` 를 못 부르니, `git show origin/<base>:<선언>` →
    `validate_manifest` → 이 함수로 읽는다. 돌려주는 목록은 사본이다."""
    sb = m.get("submit")
    if sb is not None:
        return {"cmd": list(sb["gate"]), "cwd": sb.get("cwd", ""), "marks": list(sb["marks"]),
                "timeout": sb.get("timeout", SUBMIT_TIMEOUT_DEFAULT)}
    g = m["gate"]
    return {"cmd": list(g["cmd"]), "cwd": g.get("cwd", ""), "marks": list(g.get("marks", [])),
            "timeout": SUBMIT_TIMEOUT_FALLBACK}


def manifest(conn, key, executor_id="local"):
    """그 실행기에 저장된 선언 사본을 지금 규칙으로 검증한 사전. 탐침하지 않는다(부른 쪽이 `probe` 를 먼저
    부르거나 `config.merge_repo(key, fresh=True)` 를 지난다). 모르는 키·꺼짐·경로 없음·선언 오류면 None."""
    repo = get(conn, key)
    if not repo or not repo["enabled"]:
        return None
    er = _er(conn, key, executor_id)
    if not er or not (er["local_path"] or "").strip() or not er["manifest_ok"]:
        return None
    m, _err = validate_manifest(er["manifest_text"] or "", base=repo["base"])
    return m


# ------------------------------------------------------------------ 선언 읽기(git)

def _git(path, *args, offline=False):
    """(rc, stdout, 오류 한 줄). 예외를 내지 않는다. `offline` 이면 부분 복제에서 없는 객체를 원격에서 몰래 받지 않는다 — 받으면
    그 폴더의 `.git/config` 가 적은 명령까지 돈다."""
    try:
        r = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT,
                           env={**os.environ, "GIT_NO_LAZY_FETCH": "1"} if offline else None)
    except subprocess.TimeoutExpired:
        return 1, "", f"git 이 {GIT_TIMEOUT}초 안에 끝나지 않았다"
    except OSError as e:
        return 1, "", f"git 을 못 띄웠다({type(e).__name__})"
    first = (r.stderr.strip().splitlines() or [""])[0]
    return r.returncode, r.stdout, first


def _base_sha(local_path, base, offline=False):
    """(sha, 오류). `origin/<base>` 의 끝 커밋."""
    if not os.path.isdir(local_path):
        return "", f"경로가 없다: {local_path}"
    rc, out, err = _git(local_path, "rev-parse", "--verify", "--quiet", f"origin/{base}^{{commit}}", offline=offline)
    sha = out.strip()
    if rc != 0 or not sha:
        return "", f"origin/{base} 를 못 읽었다" + (f": {err}" if err else "")
    return sha, ""


NOT_HERE = "선언 파일의 내용을 이 PC 에 아직 안 받았다"
# 선언 파일이 그 커밋에 **정말** 없을 때만 내는 글 머리 — 깨짐이 아니라 게이트 없는 저장소다(이슈 #20089 작업 5, `manifest_absent`).
# 파일은 있는데 못 읽은 것(git 일시 실패)은 이 글을 내지 않는다 — 없는 것으로 읽으면 게이트 없이 머지한다.
ABSENT = "선언 파일이 없다"


def read_manifest(local_path, base, manifest_path, *, offline=False):
    """`(sha, 원문, 오류)`. 선언은 `origin/<base>` 끝 커밋본에서만 읽는다 — sha 를 먼저 재고 그 sha 의
    파일을 읽어, 두 git 호출 사이에 base 가 움직여도 sha 와 원문이 어긋나지 않는다. git 실패도 오류 글로.
    `offline` 이면 원격에 안 간다. 부분 복제라 파일은 있는데 내용이 없으면 오류가 `NOT_HERE` 다. 못 읽었으면 그 커밋의 나무에
    파일이 있는지 따로 재서, 없을 때만 `ABSENT` 머리 글이고 있으면 「선언 파일을 못 읽었다」다."""
    sha, err = _base_sha(local_path, base, offline)
    if err:
        return "", "", err
    rc, out, gerr = _git(local_path, "show", f"{sha}:{manifest_path}", offline=offline)
    if rc == 0:
        return sha, out, ""
    listed, name, _err = _git(local_path, "ls-tree", "--name-only", sha, "--", manifest_path, offline=offline)
    if listed == 0 and not name.strip():
        return sha, "", f"{ABSENT}: origin/{base}:{manifest_path}" + (f" ({gerr})" if gerr else "")
    if offline:
        return sha, "", NOT_HERE
    return sha, "", f"선언 파일을 못 읽었다: origin/{base}:{manifest_path}" + (f" ({gerr})" if gerr else "")


def manifest_absent(er):
    """`executor_repo` 행이 「묶은 폴더의 기본 브랜치에 선언 파일이 없다」인가 — 깨짐이 아니라 게이트 없이 도는 저장소다(이슈 #20089
    작업 5, 결정 20089.2). 행은 지금처럼 `manifest_ok=0` 에 `ABSENT` 머리 글이다. 있는데 틀리면 거짓이고 지금처럼 막힌다."""
    er = er or {}
    return (bool((er.get("local_path") or "").strip()) and not er.get("manifest_ok")
            and raw_error(er.get("manifest_error") or "").startswith(ABSENT + ":"))


# ------------------------------------------------------------------ 폴더 신뢰

def _default_claude_json():
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~"),
                        ".claude.json")


TRUST_RETRY_S = 0.2


def untrusted(conn, path, claude_json=None):
    """폴더 신뢰가 없어 `path` 에서 못 띄우나 — 신뢰는 Claude 의 것이라, 지금 발사가 다른 구동기로 가면(`driver.launches_claude`) 묻지
    않는다(이슈 #20632)."""
    return not trusted(path, claude_json) and driver.launches_claude(conn)


def trusted(path, claude_json):
    """Claude Code 가 `path` 를 신뢰하나. `claude_json` 은 `.claude.json` 자리(None 이면 기본 자리).

    규칙은 `bin/install` 이 쓰던 그대로다: realpath 를 먼저, 안 푼 경로를 다음으로 보고, 각각 조상을
    오르되 git 저장소 안이면 그 루트에서 멈춘다. `hasTrustDialogAccepted is True` 만 신뢰다.
    파일이 없거나 깨졌으면 False. DB 를 열지 않는다.
    깨져 보이면 잠깐 뒤 한 번 더 읽는다 — 쓰는 중에 읽은 것을 「신뢰 없음」으로 보면 무인 발사가 거절된다."""
    return trusted_by(trusts(claude_json) or {}, path)


def trusts(claude_json):
    """`.claude.json` 의 폴더별 기록 — 파일이 없으면 빈 사전이고, 못 읽었으면 None 이다. `trusted_by` 에 준다. 받은 사전은 고치지 않는다
    (수백 KB 라 안 바뀌었으면 앞서 푼 값을 나눠 쓴다, `cache.read_json`)."""
    for wait in (TRUST_RETRY_S, 0):
        try:
            projects = cache.read_json(claude_json or _default_claude_json()).get("projects") or {}
            return projects if isinstance(projects, dict) else None
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, AttributeError):
            time.sleep(wait)
    return None


def trusted_by(projects, path):
    """`trusted` 의 판정 — `projects` 는 `trusts` 의 답이다."""
    def walk(start):
        root, q = None, start
        while True:
            if os.path.exists(os.path.join(q, ".git")):
                root = q
                break
            if os.path.dirname(q) == q:
                break
            q = os.path.dirname(q)
        p = start
        while True:
            entry = projects.get(p)
            if isinstance(entry, dict) and entry.get("hasTrustDialogAccepted") is True:
                return True
            if p == root or os.path.dirname(p) == p:
                return False
            p = os.path.dirname(p)

    p = os.path.normpath(os.path.expanduser(path))
    return walk(os.path.realpath(p)) or walk(p)


# ------------------------------------------------------------------ 탐침

def _no_path(key, executor_id):
    """그 실행기에 경로가 없는 저장소의 탐침 결과 모양 — 행을 만들지 않는다."""
    return {"executor_id": executor_id, "repo_key": key, "local_path": "", "trusted": 0,
            "manifest_sha": "", "manifest_ok": 0, "manifest_text": "",
            "manifest_error": NO_PATH, "reported_at": ""}


def measure(local_path, base, manifest_path, *, claude_json=None, known_sha="", known_text=""):
    """탐침의 재기 몫 — `{"sha", "text", "error", "trusted"}`. DB 를 열지 않는다(실행기 머신에서 돈다).

    `origin/<base>` sha 를 먼저 읽어 `known_sha`(저장된 값)와 같고 `known_text` 가 있으면 git 으로 선언을
    다시 읽지 않고 그 원문을 돌려준다(신뢰만 다시 잰다). 판정은 쓰는 쪽(`store_probe`)이 지금 규칙으로 다시
    한다 — 검증 규칙이 바뀐 배포 뒤 base 가 움직이기 전까지 옛 판정이 남지 않게. 읽기 실패(`git show` 일시
    실패·파일 없음)는 sha 를 남기지 않는다 — 남기면 base 가 움직이기 전까지 위 지름길이 저장된 실패를
    되풀이한다. 다음 탐침이 다시 읽고, 그동안은 막힌다(R6). 검증 실패는 원문과 sha 를 남긴다(같은 원문은
    같은 판정이다)."""
    is_trusted = trusted(local_path, claude_json)
    sha, err = _base_sha(local_path, base)
    if err:
        return {"sha": "", "text": "", "error": err, "trusted": is_trusted}
    if sha == known_sha and known_text:
        return {"sha": sha, "text": known_text, "error": "", "trusted": is_trusted}
    sha, text, err = read_manifest(local_path, base, manifest_path)
    if err:
        sha, text = "", ""
    return {"sha": sha, "text": text, "error": err, "trusted": is_trusted}


def probe(conn, key, executor_id="local", *, claude_json=None):
    """신뢰와 선언을 재(`measure`) `executor_repo` 행을 갱신하고(`store_probe`) 그 행(사전)을 돌려준다 —
    재기와 쓰기를 한 머신에서 잇는 콘솔 쪽 길(개인 모드, `config.merge_repo(fresh=True)`). 실행기에서는 둘이
    갈린다(`dispatch._h_repo_probe` 와 기록 몫 `_rec_repo_probe`).

    경로가 없는 실행기는 행을 만들지 않고 사유를 담은 사전만 돌려준다. 모르는 키는 ValueError."""
    repo = get(conn, key)
    if not repo:
        raise ValueError(f"등록되지 않은 저장소: {key}")
    er = _er(conn, key, executor_id)
    if not er or not er["local_path"]:
        return _no_path(key, executor_id)
    m = measure(er["local_path"], repo["base"], repo["manifest_path"], claude_json=claude_json,
                known_sha=er["manifest_sha"], known_text=er["manifest_text"])
    return store_probe(conn, executor_id, key, m)


def probe_payload(conn, key, executor_id="local"):
    """`repo_probe` 일의 페이로드 — 재기 몫이 DB 없이 쓸 값(`repo_key`·`local_path`·`base`·`manifest_path`).
    경로는 그 실행기의 `executor_repo` 행 값(없으면 빈 값 — 재기 몫이 「경로 없음」만 싣는다). 모르는 키는
    ValueError."""
    repo = get(conn, key)
    if not repo:
        raise ValueError(f"등록되지 않은 저장소: {key}")
    er = _er(conn, key, executor_id) or {}
    return {"repo_key": key, "local_path": er.get("local_path") or "", "base": repo["base"],
            "manifest_path": repo["manifest_path"]}


def probe_view(conn, key, executor_id="local"):
    """탐침이 적은 행 — `probe` 가 돌려주는 것과 같은 모양(경로가 없으면 「경로 없음」 사전)."""
    er = _er(conn, key, executor_id)
    return er if er and er["local_path"] else _no_path(key, executor_id)


def manifest_sha(conn, key, executor_id="local"):
    """그 실행기에 저장된 선언 사본의 `origin/<base>` 커밋(없으면 빈 값)."""
    er = _er(conn, key, executor_id)
    return (er or {}).get("manifest_sha") or ""


# ------------------------------------------------------------------ 명세 조립

# 옛 remote-run 의 자리 셋(설정·킬 스위치·세마포어) — 이슈 #20228 판 6 에서 읽는 코드를 걷었다. 사이트 설정에 남은 옛 줄이
# 「덮기 칸 밖」 으로 그 저장소의 머지를 막지 않게 받기만 하고(문자열 검사까지), 명세에는 싣지 않는다.
_OVERRIDE_REMOTE = ("config", "off", "sem")


def _overrides_remote(overrides):
    """덮기 사전을 검사한다 — `gate.remote` 의 옛 자리 셋(`_OVERRIDE_REMOTE`)만 받고 값은 버린다. 칸 밖이면 _Bad."""
    if not isinstance(overrides or {}, dict):
        raise _Bad("덮기 칸 밖: 표가 아니다")
    for k, v in (overrides or {}).items():
        if k != "gate" or not isinstance(v, dict):
            raise _Bad(f"덮기 칸 밖: {k}")
        for gk, gv in v.items():
            if gk != "remote" or not isinstance(gv, dict):
                raise _Bad(f"덮기 칸 밖: gate.{gk}")
            for rk, rv in gv.items():
                if rk not in _OVERRIDE_REMOTE:
                    raise _Bad(f"덮기 칸 밖: gate.remote.{rk}")
                if not isinstance(rv, str):
                    raise _Bad(f"덮기 칸 밖: gate.remote.{rk} 는 문자열이어야 한다")


def spec_of(repo_row, er_row, overrides):
    """등록 행 + 실행기 행(선언 사본) + 덮기 → 지금 명세 사전 모양(`label`·`path`·`github`·`base`·
    `gate`·`gate_cwd`·`gate_marks`·`gate_timeout`(선언에 있을 때만)·`gate_ledger`(없으면 False)·`gate_bundle`(선언에 있을 때만, 이슈 #20701)·`remote`·`skip_check`(선언에 있을 때만, 이슈 #2285)·`sync`(선언에 있을 때만, 이슈 #2420)·`hold_paths`(선언에 있을 때만, 이슈 #20114)·`gate_all`·`gate_rerun`·`quick`(선언에 있을 때만, 이슈 #20121)·`slots`·`submit`·`push`·`deploy`·`home`(집이 작업자 PC 일 때만, 이슈 #20676)). `(명세, "")` 또는 `(None, 사유)`.
    `code`·`jobs`·`on` 은 명세에 넣지 않는다(P1 은 검증만)."""
    repo_row = dict(repo_row)
    er_row = dict(er_row) if er_row else None
    if not repo_row.get("enabled"):
        return None, "꺼진 저장소"
    if not er_row or not er_row.get("local_path"):
        return None, NO_PATH
    if manifest_absent(er_row):
        return _bare_spec(repo_row, er_row, overrides)
    if not er_row.get("manifest_ok"):
        return None, "선언 오류: " + (er_row.get("manifest_error") or "")
    m, err = validate_manifest(er_row.get("manifest_text") or "", base=repo_row["base"])
    if m is None:
        return None, "선언 오류: " + err
    try:
        _overrides_remote(overrides)
    except _Bad as e:
        return None, str(e)
    g = m["gate"]
    spec = {
        # 이름이 없으면 키다(이슈 #20089) — 빈 이름표는 `/merge` 줄 이름과 머지 로그를 빈칸으로 만들었다(CLI 로 등록한 저장소).
        "label": m["repo"].get("label") or repo_row.get("label") or repo_row["key"],
        "path": er_row["local_path"],
        "github": repo_row.get("github") or "",
        "base": repo_row["base"],
        "gate": list(g["cmd"]),
        "gate_cwd": g["cwd"],
        "gate_marks": tuple(g["marks"]),
        "slots": g["slots"],
        "gate_ledger": g.get("ledger", False),
        "submit": submit_of(m),
    }
    if "timeout" in g:
        spec["gate_timeout"] = g["timeout"]
    if "bundle" in g:
        spec["gate_bundle"] = g["bundle"]
    if "remote" in g:
        spec["remote"] = {"client": g["remote"]["client"], "args": list(g["remote"]["args"])}
    if "skip_check" in g:
        sc = g["skip_check"]
        spec["skip_check"] = {"cmd": list(sc["cmd"]), "cwd": sc.get("cwd", ""), "marks": tuple(sc["marks"]),
                              "timeout": sc.get("timeout", SKIP_CHECK_TIMEOUT_DEFAULT)}
    for k in ("all", "rerun"):
        if k in g:
            spec[f"gate_{k}"] = list(g[k])
    if "quick" in g:
        q = g["quick"]
        spec["quick"] = {"cmd": list(q["cmd"]), "marks": tuple(q["marks"]), "timeout": q["timeout"],
                         "full_paths": tuple(q["full_paths"]), "full_grep": q["full_grep"]}
    if "pcrun" in m:
        spec["pcrun"] = {"kinds": {n: {"cmd": list(k["cmd"]), "mem_mb": k["mem_mb"], "needs": tuple(k.get("needs", ())),
                                       "sync": tuple(k.get("sync", ())), "env": dict(k.get("env", {})),
                                       "results": bool(k.get("results", False)),
                                       "tower": bool(k.get("tower", True)), "here_lock": k.get("here_lock", ""),
                                       "here_cmd": list(k.get("here_cmd", [])), "usage": k.get("usage", "")}
                                   for n, k in m["pcrun"]["kinds"].items()}}
    if m.get("merge", {}).get("hold_paths"):
        spec["hold_paths"] = tuple(m["merge"]["hold_paths"])
    if "sync" in m:
        sy = m["sync"]
        spec["sync"] = {"cmd": list(sy["cmd"]), "ref": sy["ref"], "timeout": sy.get("timeout", SYNC_TIMEOUT_DEFAULT)}
    p = m.get("push")
    if p and p["how"] != "none":
        spec["push"] = {"how": p["how"], "window": p.get("window", False)}
        for k in ("job", "after_merge"):
            if k in p:
                spec["push"][k] = p[k]
    if "deploy" in m:
        spec["deploy"] = {k: m["deploy"][k] for k in ("cmd", "cwd", "timeout") if k in m["deploy"]}
    return {**spec, **_home_of(repo_row)}, ""


def _home_of(repo_row):
    """명세에 실을 집(이슈 #20676) — 관제소 PC 면 칸이 없다. 칸이 없는 옛 작은 사본도 같다."""
    home = repo_row.get("home") or ""
    return {"home": home} if home else {}


def _bare_spec(repo_row, er_row, overrides):
    """선언이 없는 저장소의 명세(이슈 #20089 작업 5, 결정 20089.2) — 게이트 없이(`gate` 빈 목록) 등록된 기준 브랜치로 머지한다.
    기준 브랜치는 등록 때 origin 기본 브랜치로 정해 행에 적은 값이다(`repo_add._default_branch`), 비었으면 `main`. push·배포·작업은
    선언이 없으니 없다. 사이트 설정 덮기가 틀렸으면 선언이 있을 때처럼 막는다."""
    try:
        _overrides_remote(overrides)
    except _Bad as e:
        return None, str(e)
    return {"label": repo_row.get("label") or repo_row["key"], "path": er_row["local_path"], "github": repo_row.get("github") or "",
            "base": repo_row.get("base") or "main", "gate": [], "gate_cwd": "", "gate_marks": (), "slots": False,
            "gate_ledger": False, "submit": None, "no_manifest": True, **_home_of(repo_row)}, ""
