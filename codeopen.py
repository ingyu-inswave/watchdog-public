"""워크트리 슬러그 → code-server 열기 URL 리다이렉트(`/o/<슬러그>`).

**존재 이유**: statusline 이 낼 수 있는 폭은 한 줄 몇 칸인데, code-server 의 열기
URL 은 workspace + payload 가 URL-encode 돼 200자를 넘는다(`bin/esq-open` 계약).
그래서 짧은 것(슬러그)만 statusline 에 싣고 긴 URL 은 여기서 조립해 302 로 넘긴다.

**계약 — 경로는 입력에서 오지 않는다**: 슬러그는 `git worktree list` 로 얻은
허용목록의 *키*로만 쓰이고, `Location` 에 실리는 절대경로는 그 목록의 *값*이다.
입력을 경로에 이어 붙이면 그 헤더가 곧 open-redirect·traversal 표면이 된다
(슬러그 정규식이 `/`·`:`·공백·제어문자를 이미 떨어뜨리지만, 그건 두 번째 그물이다).

**이름조각으로도 푼다**: EdgeSquare 의 `bin/wt` 와 같은 규약 — 정확히 일치하는
슬러그가 없으면 접두가 유일할 때만 푼다. 둘 이상이면 열지 않고 후보를 보여 준다
(아무거나 열면 사람이 엉뚱한 워크트리를 자기 것으로 믿는다).

**팀 모드는 콘솔 장비의 `git worktree list` 를 보지 않는다**(이슈 #1246). 팀원 워크트리는 그 사람 PC(실행기)에
있어 콘솔이 git 으로 물을 수 없다. 실행기가 맥박에 실은 목록(`executor.worktrees`)을 쓰고, 그것도 **보는 사람이
가진 실행기의 것만** 쓴다 — 열리는 곳이 그 워크트리가 있는 PC 의 code-server(그 실행기가 맥박에 실은 주소)라,
남의 경로를 내 code-server 에 넘기면 없는 폴더가 열린다. 같은 까닭으로 콘솔 전체 주소 `config.CODE_SERVER_BASE` 도 팀 모드에선
안 본다(`local_base`). 해석 규칙(정확 일치 → 접두 유일, 모호하면 안 연다)과 「경로는 목록의 값」 계약은 그대로다.
"""
import os
import re
import subprocess
import urllib.parse

import config

# 허용 문자 — `/`(traversal·URL 경계) · `:`(스킴) · 공백 · 제어문자를 전부 뺀다.
# 길이 상한은 워크트리 이름 관례(브랜치명)보다 넉넉하되 무한하지 않게.
# **점만으로 된 이름은 뺀다**: `.` 은 `.claude` 같은 실제 워크트리 이름 때문에
# 허용 문자인데, 그대로 두면 `..` 이 규약을 통과해 목록 조회까지 간다(그물이 잡은
# 자리). 지금은 키가 없어 안 열리지만, 경로 조립이 한 번이라도 늘면 그게 표면이다.
SLUG_RE = re.compile(r"^(?!\.+$)[A-Za-z0-9._+@-]{1,64}$")

GIT_TIMEOUT = 5


def _repos():
    # 없는 저장소를 여기서 걸러내지 않는다 — `git -C <없는 경로>` 가 0 아닌 코드로
    # 떨어져 `worktree_map` 이 이미 건너뛴다. 두 겹으로 두면 **뒤 겹이 그물에
    # 안 잡히는 가드**가 된다(isdir 을 지워도 35건이 전부 초록이었다, 리뷰 후 실측).
    return tuple(config.CODE_OPEN_REPOS)


def _porcelain(repo):
    """`git worktree list --porcelain` → [(경로, 브랜치 또는 "")] — git 이 낸 순서 그대로(첫 줄이 본체).
    git 실패는 빈 목록이다(실패한 git 의 부분 출력을 믿지 않는다)."""
    try:
        r = subprocess.run(
            ["git", "-C", repo, "worktree", "list", "--porcelain"],
            capture_output=True, text=True, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    out, path, branch = [], None, ""
    for line in r.stdout.splitlines() + [""]:
        if line.startswith("worktree "):
            if path:
                out.append((path, branch))
            path, branch = line[len("worktree "):].strip() or None, ""
        elif line.startswith("branch "):
            branch = line[len("branch "):].strip().removeprefix("refs/heads/")
        elif line == "" and path:
            out.append((path, branch))
            path = None
    return out


def _usable(path):
    """목록에 실을 워크트리면 그 슬러그, 아니면 None.

    **없어진 워크트리는 뺀다.** `git worktree list` 는 디렉터리가 사라져도(`git worktree remove` 없이 지운 경우)
    `prunable` 표식과 함께 항목을 계속 낸다 — 그대로 302 를 내면 "열렸다"는 착시만 주고 code-server 는 없는
    폴더를 연다. 자매 도구 `bin/wt` 가 같은 결함으로 지적받고 넣은 검사고(`bin/wt`: "없는 경로를 확정으로 내주지
    않는다"), `esq-open` 의 `[ -e "$ARG" ]` 도 같은 자리다.

    **이름이 규약을 벗어난 워크트리도 뺀다** — 애초에 URL 로 못 가리킨다. 목록에 넣으면 접두 해석에서만 이겨 404
    사유가 거짓말이 된다."""
    if not path or not os.path.isdir(path):
        return None
    slug = os.path.basename(path.rstrip("/"))
    return slug if SLUG_RE.match(slug) else None


def worktree_map(repos=None):
    """슬러그 → 절대경로 목록. 같은 슬러그에 둘 이상이면 그대로 여러 개 담는다
    (여기서 하나로 접으면 모호함이 조용히 사라져 엉뚱한 곳이 열린다)."""
    out = {}
    for repo in (repos if repos is not None else _repos()):
        for path, _branch in _porcelain(repo):
            slug = _usable(path)
            if slug:
                out.setdefault(slug, []).append(path)
    return out


def worktree_rows(repos):
    """실행기 맥박의 `worktrees` 칸(이슈 #1246) — `{저장소 키: 체크아웃 경로}` → [{slug, path, repo, branch, main}].

    `worktree_map` 과 같은 규칙으로 거른다(없어진 디렉터리·규약 밖 이름은 빠진다). 슬러그가 겹쳐도 모두 싣는다 —
    하나로 접으면 콘솔이 모호함을 모른 채 엉뚱한 것을 연다. `branch` 는 콘솔이 「code-server」 바로가기를 브랜치로
    찾는 데 쓴다(detached 는 빈 값). `main` 은 `git worktree list` 첫 줄(본체 체크아웃 — 선택 창의 ★). 같은 경로는 한 번만 싣는다(같은 저장소를 두 키로 묶은 경우)."""
    out, seen = [], set()
    for key, top in sorted((repos or {}).items()):
        if not isinstance(key, str) or not isinstance(top, str) or not top:
            continue
        for i, (path, branch) in enumerate(_porcelain(os.path.expanduser(top))):
            slug = _usable(path)
            if slug and path not in seen:
                seen.add(path)
                out.append({"slug": slug, "path": path, "repo": key, "branch": branch, "main": i == 0})
    return out


def branch_map(repos=None):
    """브랜치명 → 워크트리 절대경로 목록(이슈 #341). `worktree_map` 은 슬러그
    (디렉터리 basename)→경로라 브랜치를 모른다 — porcelain 의 `branch refs/heads/…`
    행을 `worktree` 행과 짝짓는다. detached 는 `branch` 행이 없어 빠진다.
    없어진 디렉터리는 `worktree_map` 과 같은 이유로 뺀다."""
    out = {}
    for repo in (repos if repos is not None else _repos()):
        try:
            r = subprocess.run(
                ["git", "-C", repo, "worktree", "list", "--porcelain"],
                capture_output=True, text=True, timeout=GIT_TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode != 0:
            continue
        path = None
        for line in r.stdout.splitlines() + [""]:
            if line.startswith("worktree "):
                path = line[len("worktree "):].strip() or None
            elif line.startswith("branch ") and path:
                name = line[len("branch "):].strip()
                if name.startswith("refs/heads/"):
                    name = name[len("refs/heads/"):]
                if os.path.isdir(path):
                    out.setdefault(name, []).append(path)
            elif line == "":
                path = None
    return out


def resolve(slug, repos=None):
    """(경로, 후보 슬러그 목록). 못 풀면 경로는 None.

    정확 일치 → 접두 유일 순. 모호하거나 없으면 fail-closed."""
    if not slug or not SLUG_RE.match(slug):
        return None, []
    return _pick(slug, worktree_map(repos))


def _pick(slug, wt):
    """`resolve` 의 판정 — 슬러그 → 경로 목록 `wt` 에서 정확 일치, 없으면 접두 유일. 팀 갈래도 같은 판정을 쓴다."""
    hit = wt.get(slug)
    if hit and len(hit) == 1:
        return hit[0], []
    if hit:                                   # 같은 이름의 워크트리가 여러 저장소에
        return None, [slug]                   # 있다 — 이름만으론 못 가른다
    pref = sorted(k for k in wt if k.startswith(slug))
    if len(pref) == 1 and len(wt[pref[0]]) == 1:
        return wt[pref[0]][0], []
    return None, pref


def url(slug):
    """슬러그 → 관제소 안 열기 주소 `/o/<슬러그>`(이슈 #1119 — 화면 입구가 code-server 바로가기를 단다).
    라우트(`console.py` 의 `/o/` 갈래)와 짝인 정본이다. 호출부는 슬러그를 허용목록(`livediff.worktrees`)에서
    얻은 값으로만 넘긴다 — 지어 낸 이름은 404 다."""
    return "/o/" + urllib.parse.quote(slug or "", safe="")


def local_base():
    """콘솔 장비 경로를 여는 code-server 주소 — 개인 모드의 `config.CODE_SERVER_BASE`. **팀 모드는 빈 값이다**
    (이슈 #1246): 콘솔 장비 경로(본체 체크아웃·콘솔 쪽 워크트리)는 보는 사람의 워크트리가 아니고, 팀원이 여는
    code-server 는 각자 PC 에 있다. 빈 값이면 그 링크(「편집↗」·「code-server 그래프」)를 아예 안 그린다."""
    return "" if config.is_team() else config.CODE_SERVER_BASE


def url_for(path, base=None):
    """절대경로 → code-server 열기 URL. 인자는 허용목록의 값이어야 한다.

    `base` 를 안 주면 `local_base()`. 주소가 비면 None — 빈 base 로 상대 URL 을 지으면
    관제소 자기 경로(`/?folder=…`)로 가는 깨진 링크가 된다(이슈 #1050)."""
    base = local_base() if base is None else base
    if not base:
        return None
    q = urllib.parse.urlencode({"folder": path})
    return f"{base.rstrip('/')}/?{q}"


def open_url(slug, repos=None):
    """(URL, 후보 슬러그 목록). 못 풀면 URL 은 None."""
    path, cands = resolve(slug, repos)
    return (url_for(path) if path else None), cands


# ── 팀 모드(이슈 #1246) ─────────────────────────────────────────────────────

TEAM_MEMO_SEC = 2          # 한 화면이 행마다 묻는 몫을 접는 짧은 기억 — 맥박(15초)보다 훨씬 짧다
_TEAM_MEMO = {}            # 사람 id → (잰 시각(monotonic), 줄 목록)
REPO_MAX = 64              # 맥박 줄의 저장소 키·브랜치 길이 상한 — 넘으면 빈 값(브랜치로 찾는 링크만 빠진다)
BRANCH_MAX = 255

NO_BASE_MSG = ("이 워크트리의 code-server 주소가 없다 — 그 실행기 머신에서 `executor install` 을 다시 돌려 code-server 를"
               " 갖추거나, 실행기가 하나뿐이면 설정 화면의 「내 code-server 주소」"
               "(`watchdog user pref <아이디> code.server_url <URL>`)로 적어라")


def viewer():
    """지금 요청의 로그인 사람 id(없으면 None). `auth` 는 늦게 싣는다 — 이 모듈은 화면 여러 곳이 싣는 바닥이다."""
    import auth
    return auth.current().user_id


def _clean_row(item):
    """맥박이 실어 온 한 줄을 다시 잰다(콘솔이 받을 때 한 번, 읽을 때 한 번) — 슬러그는 규약 안, 경로는 절대경로이고
    제어문자가 없어야 한다. 못 쓰면 None. 저장소 키·브랜치는 글이고 상한 안일 때만 둔다(아니면 빈 값)."""
    if not isinstance(item, dict):
        return None
    slug, path = item.get("slug"), item.get("path")
    if not (isinstance(slug, str) and SLUG_RE.match(slug)):
        return None
    if not (isinstance(path, str) and path.startswith("/") and len(path) <= 4096
            and not any(ord(ch) < 32 or ord(ch) == 127 for ch in path)):
        return None
    repo, branch = item.get("repo"), item.get("branch")
    return {"slug": slug, "path": path,
            "repo": repo if isinstance(repo, str) and len(repo) <= REPO_MAX else "",
            "branch": branch if isinstance(branch, str) and len(branch) <= BRANCH_MAX else "",
            "main": item.get("main") is True}


def team_view(uid):
    """보는 사람 `uid` 의 워크트리 줄 [{slug, path, repo, branch, main, base}] — 폐기 안 됐고 꺼지지 않은 실행기의 맥박
    목록이다. `base` 는 그 줄을 열 code-server 주소다.

    - 주소는 **실행기마다**다(`executor.code_server_url`, 맥박이 덮는다) — 실행기 둘을 가진 사람의 두 PC 는 주소가 다르고,
      다시 설치해 주소가 바뀌면 다음 맥박이 링크를 따라간다.
    - 사람 설정 `code.server_url` 은 손으로 적는 덮어쓰기다. 그 사람의 산 실행기(폐기 안 된 것)가 **하나뿐일 때만**
      쓴다 — 둘 이상이면 어느 PC 의 주소인지 모르니 실행기 주소를 쓴다.
    - 꺼진 실행기(`executor_api.state_of` 가 offline — 마지막 맥박이 `OFFLINE_SEC` 넘게 지났거나 bye 뒤)의 목록은
      버린다. 그 PC 의 code-server 도 닿지 않고, 목록이 옛것이라 지운 워크트리를 열게 된다.
    - 주소가 없는 줄도 싣는다(`base` 가 빈 값) — 슬러그 모호함은 전체로 따지고, 링크만 안 그린다."""
    if uid is None:
        return []
    import time
    now = time.monotonic()
    hit = _TEAM_MEMO.get(uid)
    if hit is not None and now - hit[0] < TEAM_MEMO_SEC:
        return [dict(r) for r in hit[1]]
    import json
    import executor_api
    import people
    import tracker
    conn = tracker.connect()
    try:
        exs = conn.execute("SELECT worktrees, code_server_url, last_beat, bye_at FROM executor"
                           " WHERE user_id=? AND revoked_at='' ORDER BY id", (uid,)).fetchall()
        override = people.pref_get(conn, "code.server_url", uid, "")
    finally:
        conn.close()
    if not (len(exs) == 1 and people.code_url_ok(override)):
        override = ""
    stamp = tracker._now()
    rows = []
    for ex in exs:
        if executor_api.state_of(ex, stamp) == "offline":
            continue
        base = override or (ex["code_server_url"] if people.code_url_ok(ex["code_server_url"]) else "")
        try:
            items = json.loads(ex["worktrees"] or "[]")
        except (TypeError, ValueError):
            continue
        for item in items if isinstance(items, list) else ():
            row = _clean_row(item)
            if row is not None:
                row["base"] = base
                rows.append(row)
    _TEAM_MEMO[uid] = (now, rows)
    return [dict(r) for r in rows]


def _team_row(slug, rows):
    """(줄, 후보 슬러그 목록) — `resolve` 의 팀 갈래. 경로 출처는 `rows`(보는 사람의 실행기 목록)뿐이다. 같은 경로가
    두 줄이면(같은 체크아웃을 두 실행기가 실음) 처음 줄이다."""
    if not slug or not SLUG_RE.match(slug):
        return None, []
    wt, by_path = {}, {}
    for r in rows:
        wt.setdefault(r["slug"], []).append(r["path"])
        by_path.setdefault(r["path"], r)
    path, cands = _pick(slug, wt)
    return (by_path[path] if path else None), cands


def team_open(slug, uid):
    """(URL, 후보 목록, 주소 있음) — 팀 모드 `/o/<슬러그>`. 풀린 줄의 실행기에 주소가 없으면 URL 은 None 이고 셋째가
    False."""
    row, cands = _team_row(slug, team_view(uid))
    if row is None:
        return None, cands, True
    if not row["base"]:
        return None, cands, False
    return url_for(row["path"], row["base"]), cands, True


def team_edit_slug(repo, branch, uid):
    """팀 모드 「code-server」 바로가기의 슬러그 — 보는 사람의 실행기 목록에서 (저장소 키, 브랜치)를 잡은 워크트리가
    정확히 하나이고, 그 슬러그가 `/o/` 에서 바로 그 줄로 풀리며, 그 줄의 code-server 주소가 있을 때만. 아니면 "".
    남의 워크트리는 목록에 없으니 링크도 없다."""
    if not branch or not repo:
        return ""
    rows = team_view(uid)
    hits = [r for r in rows if r["repo"] == repo and r["branch"] == branch]
    if len(hits) != 1 or not hits[0]["base"]:
        return ""
    row, _ = _team_row(hits[0]["slug"], rows)
    return hits[0]["slug"] if row is not None and row["path"] == hits[0]["path"] else ""
