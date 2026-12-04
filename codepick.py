"""code-server 워크트리 선택 창(`/o`, 이슈 #1015) — 저장소 탭 × 최근 순 목록.

`/o/<슬러그>` 는 이름을 아는 사람(statusline)용이고, 여기는 이름을 모르는 사람용이다.
드로어 「바로가기」의 code-server 항목과 그 `g` 글자가 이리 온다. 고르면 이 탭이
그대로 code-server 로 넘어간다(`location.replace` — 뒤로 가기에 선택 창이 안 남는다).

**정렬은 reflog 본문의 시각이다 — 파일 수정 시각이 아니다.** 실측(2026-10-12):
`logs/HEAD`·`index` 의 mtime 은 저장소 이전·일괄 작업 때문에 워크트리 수십 개가
같은 분으로 뭉쳐 있었다. git 이 줄마다 적는 시각은 그런 일에 안 흔들린다. 첫 줄이
만든 때, 마지막 줄이 마지막 작업이고 둘 중 늦은 쪽으로 센다. 저장만 하고 스테이징
안 한 편집은 안 잡힌다(이슈 #1015 「밖」).

**묶음은 셋이다**: 본체 체크아웃(`git worktree list` 첫 줄 — 늘 맨 위) → 브랜치가
걸린 워크트리 → 「기타」(detached). detached 는 77개 중 49개가 게이트·리뷰·변이
테스트가 만든 것이라(실측) 섞으면 사람이 만든 작업 워크트리 사이에 끼어든다.

경로는 `codeopen` 과 같은 계약이다 — URL 에 실리는 경로는 `git worktree list` 의
값이지 입력이 아니다(이 화면은 입력을 아예 안 받는다).

**팀 모드는 보는 사람의 실행기 목록을 쓴다**(이슈 #1246, `render_team`). 콘솔은 팀원 PC 의 reflog 를 못 읽으니
시각이 없고, 정렬은 이름순이다. 탭은 저장소 키, 줄의 URL 은 그 사람의 `code.server_url` 로 짓는다.

**찾기 칸과 원격 묶음**(이슈 #1374 — spec 5.5, 결정 21·47·56·62·66). 칸 하나(`input.pkfind`, `name=q`)가 저장소마다의
칸을 브라우저에서 거른다(`web/codefind.js` 의 맞춤 규칙, `web/codepick.js`). 저장소 칸 순서는 받기 상태 줄 → 결과
문장 → 원격 보기 줄(+보관 줄) → 팀원 요약 줄(칠 때 숨김) → 워크트리 → 「기타 (detached)」 → 팀원 묶음 → 내 원격 브랜치
묶음(칠 때만)이다. 원격 쪽은 머지 저장소로 등록된 저장소에만 서고, 팀원 묶음은 팀원 브랜치가 있을 때만 선다(결정 9).
원격 보기 워크트리(`remoteview.path_for`)는 「기타」에서 빼 원격 보기 줄로 올린다(결정 62). 원격 줄 누르기·Enter·
「변경 보기」는 변경 화면 GET 이고 원격 보기를 바꾸는 것은 이름 붙은 단추(`remoteview.switch_form`)뿐이다(결정 91).
팀 모드는 찾기 칸과 워크트리 줄만 그린다(5.13).
"""
import datetime as _dt
import os
import re
import subprocess
import time

import auth
import codeopen
import codeseen
import codeview
import config
import fetchstate
import gitlog
import remotebranch
import remoteview
import tracker
import ui

# reflog 한 줄: `<old> <new> <이름> <메일> <epoch> <tz>\t<메시지>`
_TS_RE = re.compile(r"> (\d+) [+-]\d{4}\t")
# 마지막 줄을 찾으려고 끝에서 읽는 양 — 커밋 메시지 한 줄은 이보다 짧다.
_TAIL = 8192

def _gitdir(path):
    """워크트리 → gitdir. 본체는 `<경로>/.git` 디렉터리, 연결 워크트리는 `.git` 파일이
    가리키는 곳. 못 읽으면 None."""
    dot = os.path.join(path, ".git")
    if os.path.isdir(dot):
        return dot
    try:
        with open(dot, encoding="utf-8", errors="replace") as f:
            head = f.read(4096)
    except OSError:
        return None
    if not head.startswith("gitdir:"):
        return None
    gd = head[len("gitdir:"):].strip()
    return gd if os.path.isabs(gd) else os.path.normpath(os.path.join(path, gd))


def _reflog_span(gitdir):
    """(첫 줄 epoch, 마지막 줄 epoch) — 없거나 못 읽으면 (0, 0).

    본체의 reflog 는 몇 MB 일 수 있어 통째로 안 읽는다 — 머리 한 덩이와 꼬리 한 덩이만."""
    if not gitdir:
        return 0, 0
    try:
        with open(os.path.join(gitdir, "logs", "HEAD"), "rb") as f:
            head = f.read(_TAIL)
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - _TAIL))
            tail = f.read()
    except OSError:
        return 0, 0
    first = _TS_RE.search(head.decode("utf-8", "replace"))
    last = _TS_RE.findall(tail.decode("utf-8", "replace"))
    if not first:
        return 0, 0
    return int(first.group(1)), int(last[-1]) if last else int(first.group(1))


def _label(repo):
    """탭 이름 — 머지 큐 등록 이름(`claude-home`)이 있으면 그것, 없으면 폴더 이름."""
    real = os.path.realpath(repo)
    for spec in config.MERGE_REPOS.values():
        p = spec.get("path")
        if p and os.path.realpath(os.path.expanduser(p)) == real:
            return spec.get("label") or os.path.basename(real)
    return os.path.basename(real.rstrip("/"))


def _list(repo):
    """[(경로, 브랜치 또는 "")] — `git worktree list` 순서 그대로(첫 줄이 본체).
    git 실패는 빈 목록(부분 출력을 믿지 않는다 — `codeopen.worktree_map` 과 같다)."""
    try:
        r = subprocess.run(["git", "-C", repo, "worktree", "list", "--porcelain"],
                           capture_output=True, text=True, timeout=codeopen.GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    out, path, branch = [], None, ""
    for line in r.stdout.splitlines() + [""]:
        if line.startswith("worktree "):
            path, branch = line[len("worktree "):].strip() or None, ""
        elif line.startswith("branch "):
            branch = line[len("branch "):].strip().removeprefix("refs/heads/")
        elif line == "" and path:
            out.append((path, branch))
            path = None
    return out


def repo_rows(repo):
    """한 저장소의 줄 [{slug, branch, ts, kind, url, path}] — kind 는 main·branch·other·view, 이미 표시 순서다.
    view 는 등록 저장소의 원격 보기 워크트리다(결정 62 — 화면이 「기타」에서 빼 원격 보기 줄로 올린다). 없어진
    워크트리·규약 밖 이름은 빠진다(`codeopen` 과 같은 이유)."""
    rows = []
    for i, (path, branch) in enumerate(_list(repo)):
        slug = os.path.basename(path.rstrip("/"))
        if not os.path.isdir(path) or not codeopen.SLUG_RE.match(slug):
            continue
        born, last = _reflog_span(_gitdir(path))
        kind = "main" if i == 0 else ("branch" if branch else "other")
        if kind != "main" and remoteview.key_of_path(path):
            kind = "view"           # 자리로 알아본다(5.1) — 셸에서 브랜치를 붙여도 원격 보기 줄이다
        rows.append({"slug": slug, "branch": branch, "ts": max(born, last),
                     "kind": kind, "url": codeopen.url_for(path), "path": path})
    order = {"main": 0, "branch": 1, "other": 2, "view": 3}
    # ts 0(reflog 없음)은 묶음 끝 — 내림차순이라 -ts 가 0 이면 저절로 뒤다.
    rows.sort(key=lambda r: (order[r["kind"]], -r["ts"], r["slug"]))
    return rows


def _key_of(repo):
    """code-server 저장소 경로 → 머지 저장소 키(realpath 비교). 등록 밖이면 None — 원격 묶음이 서지 않는다."""
    real = os.path.realpath(os.path.expanduser(repo))
    for key, spec in list(config.MERGE_REPOS.items()):
        p = (spec or {}).get("path")
        if p and os.path.realpath(os.path.expanduser(p)) == real and remoteview.path_for(key):
            return key
    return None


def repo_keys(repos=None):
    """/o 가 그리는 저장소 가운데 머지 저장소로 등록된 것의 키 — 열 때 받기(`fetchstate.kick`)를 띄울 자리."""
    out = []
    for repo in (repos if repos is not None else config.CODE_OPEN_REPOS):
        k = _key_of(repo)
        if k and k not in out and os.path.isdir(repo):
            out.append(k)
    return out


def tabs(repos=None):
    """[(탭 이름, 줄 목록)] — `config.CODE_OPEN_REPOS` 순서. 줄이 없는 저장소는 빠진다."""
    return [(t["label"], t["rows"]) for t in _tabs(repos)]


def _tabs(repos=None):
    out = []
    for repo in (repos if repos is not None else config.CODE_OPEN_REPOS):
        rows = repo_rows(repo)
        if rows:
            out.append({"label": _label(repo), "rows": rows, "key": _key_of(repo)})
    return out


def _when(ts):
    if not ts:
        return ""
    return ui.ago(_dt.datetime.fromtimestamp(ts).isoformat(timespec="seconds"))


def team_tabs(rows):
    """팀 모드 탭 [(탭 이름, 줄 목록)] — `rows` 는 보는 사람의 실행기 목록(`codeopen.team_view`, 줄마다 열 주소 `base`).
    주소가 없는 줄은 열 곳이 없어 빠진다. 저장소 키 순, 줄은 본체 → 브랜치 → 「기타」(detached) 안에서 이름순(시각을
    모른다)."""
    by_repo = {}
    for r in rows:
        if not r["base"]:
            continue
        kind = "main" if r["main"] else ("branch" if r["branch"] else "other")
        by_repo.setdefault(r["repo"], []).append(
            {"slug": r["slug"], "branch": r["branch"], "ts": 0, "kind": kind,
             "url": codeopen.url_for(r["path"], r["base"])})
    order = {"main": 0, "branch": 1, "other": 2}
    out = []
    for key in sorted(by_repo):
        spec = config.merge_repo(key) if key else None
        label = (spec or {}).get("label") or key or "기타"
        out.append((label, sorted(by_repo[key], key=lambda x: (order[x["kind"]], x["slug"]))))
    return out


def render_team(uid, q=""):
    """팀 모드 선택 창 — 보는 사람의 실행기 목록으로. 줄은 있는데 열 주소가 하나도 없으면 안내 한 장.
    `q` 는 찾기 칸의 처음 값(결정 78 — 팀 모드에도 선다, spec 5.13)."""
    rows = codeopen.team_view(uid)
    tabs_ = team_tabs(rows)
    if rows and not tabs_:
        return ui.page("code-server 열기", ui.alert("code-server 주소가 없다", codeopen.NO_BASE_MSG, ""))
    return render(tab_list=tabs_, team=True, q=q,
                  empty="내 실행기가 올린 워크트리 목록이 비었다 — 실행기가 떠 있고 저장소를 묶었는지 보라.")


# ── 원격 묶음(이슈 #1374) ────────────────────────────────────────────────────

_SEP = "\x1f"


def _short(name):
    n = name or ""
    return n[len("origin/"):] if n.startswith("origin/") else n


def _f(*fields):
    """거를 칸(`data-f`) — 칸 사이는 \x1f(`codefind.js` 가 같은 글자로 가른다)."""
    return ui.esc(_SEP.join(str(x or "").replace(_SEP, " ") for x in fields))


def _changes(key, name):
    """원격 브랜치 변경 화면의 앱 경로(결정 45·91 — 줄 누르기·Enter·「변경 보기」가 가는 곳, GET)."""
    return codeview.url(key, name, "changes")


def _token():
    return auth.page_token()


def _fetch_form(key, *, running=False, back="/o", cls="pkfetch", back_attr=""):
    """「지금 받기」 — POST `/code/fetch`(그 저장소 하나, `key` 가 비면 등록 저장소 모두). `back` 은 쪽이 친 값을 따라
    고친다(/o 는 `codepick.js` 가 `form.pkfetch`, /code 랜딩은 `codefind.js` 가 `back_attr` 을 단 칸을)."""
    dis = ' disabled aria-busy="true"' if running else ""
    return (f'<form method="post" action="{ui.url("/code/fetch")}" class="{cls}">'
            f'<input type="hidden" name="token" value="{ui.esc(_token())}">'
            f'<input type="hidden" name="repo" value="{ui.esc(key)}">'
            f'<input type="hidden" name="back" value="{ui.esc(back)}"{back_attr}>'
            f'<button class="btn sm ghost" type="submit" title="origin 에서 지금 받는다 — 끝날 때까지 기다린다"{dis}>'
            f'{ui.icon("refresh")} 지금 받기</button></form>')


def _spin_pill(kind, text):
    return ui.pill(kind, text, "progress_activity").replace('class="msr"', 'class="msr spin"', 1)


class _Remote:
    """한 저장소의 원격 쪽 — ref 목록·팀원/내 원격·본 기록·셈·받은 시각·방금 받음."""

    def __init__(self, key, *, fetched_no=None):
        self.key = key
        self.spec = dict(config.merge_repo(key) or {}, key=key)
        self.err = ""
        try:
            self.refs = remotebranch.all_refs(self.spec)
        except gitlog.GitError as e:
            self.refs, self.err = [], str(e)
        self.by_name = {r.name: r for r in self.refs}
        mates, mine = remotebranch._split(self.spec, self.refs) if self.refs else ([], [])
        conn = tracker.connect()
        try:
            self.seen = codeseen.latest(conn, key)
        finally:
            conn.close()
        self.counts = self._counts(mates + mine)
        self.ahead = {n for n, c in self.counts.items() if isinstance(c, codeseen.Counts) and c.k in ("new", "forced")}
        res = fetchstate.result(key)
        self.fresh = (set(res.changed) | set(res.new)) if (res.ok and res.no and res.no == fetched_no) else set()
        self.fetched_no = fetched_no
        self.got = remotebranch.fetched_map(self.spec, [r.name for r in mates + mine])
        self.mates = remotebranch.sort_teammates(mates, fresh=self.fresh, ahead=self.ahead, fetched=self.got)
        self.mine = mine

    def _counts(self, rows):
        """{이름: Counts | "wait"(예산 넘어 「세는 중」) | "err"(본 커밋을 못 셈)} — 본 기록이 있는 줄만. 캐시에
        있는 것을 먼저 싣고, 없는 것은 `codeseen.COUNTS_BUDGET_SEC` 안에서 센다(결정 81)."""
        out, todo = {}, []
        for r in rows:
            s = self.seen.get(r.name)
            if s is None:
                continue
            hit = codeseen.cached_counts(self.spec, s.sha, r.sha)
            if hit is not None:
                out[r.name] = hit
            else:
                todo.append(r)
        t0 = time.monotonic()
        for r in todo:
            if time.monotonic() - t0 >= codeseen.COUNTS_BUDGET_SEC:
                out[r.name] = "wait"
                continue
            try:
                out[r.name] = codeseen.compute_counts(self.spec, self.seen[r.name].sha, r.sha)
            except gitlog.GitError:
                out[r.name] = "err"
        return out

    def seen_html(self, name):
        c = self.counts.get(name)
        if isinstance(c, codeseen.Counts):
            return codeseen.counts_html(c)
        if c == "wait":
            return f'<span class="seenc wait" data-seen-b="{ui.esc(name)}">세는 중</span>'
        if c == "err":
            return '<span class="seenc" title="본 기록의 커밋을 이 저장소에서 못 찾았다">본 커밋을 못 찾았다</span>'
        return '<span class="seenc">아직 안 봄</span>'

    def got_html(self, r):
        at = self.got.get(r.name)
        if at:
            return (f'<span title="이 콘솔이 origin 에서 이 브랜치의 새 커밋을 받은 시각">'
                    f'받음 {ui.esc(remotebranch.when(at))}</span>')
        return (f'<span title="받은 기록이 없어 마지막 커밋 시각을 적었다">'
                f'커밋 {ui.esc(remotebranch.when(r.at))}</span>')


def _remote_row(rm, r, view, *, mine=False, back="/o", new_tab=False, lead=""):
    """원격 줄(결정 45·57) — 줄 = 변경 화면, 굵은 곁 링크 「변경 보기」, 조용한 단추 「원격 보기 바꿔 열기」(지금 원격
    보기이고 끝이 같으면 바꾸지 않는 「code-server 에서 열기」 — 결정 14), 잘리지 않는 상태 글과 말줄임하는 작성자·제목.
    /code 랜딩(결정 57 — 같은 모양·같은 동작)은 `back="/code"`·`new_tab`(단추가 새 탭에서 연다)·`lead`(친 동안
    둘째 줄 앞에 서는 저장소 이름, 결정 59)를 준다."""
    key = rm.key
    is_view = bool(view and view["head_known"] and (view["cur"] or {}).get("branch") == r.name)
    tags = ""
    if mine:
        tags += ui.pill("idle", "내 것") + " "
    if is_view:
        tags += ui.pill("ok", "원격 보기") + " "
    if r.name in rm.fresh:
        tags += ui.pill("ok", "방금 받음") + " "
    if is_view and (view["cur"] or {}).get("sha") == r.sha:
        btn = (f'<a class="btn sm quiet" href="{ui.esc(ui.url("/o/" + remoteview.slug(key)))}" '
               f'title="지금 원격 보기 그대로 code-server 를 연다(바꾸지 않는다)">code-server 에서 열기</a>')
    else:
        btn = remoteview.switch_form(key, r.name, r.sha, back, label="원격 보기 바꿔 열기", new_tab=new_tab)
    chg = _changes(key, r.name)
    tip = "변경 화면 — 본 뒤 올라온 파일부터. 원격 보기는 그대로다"
    return (f'<div class="row pkrow pkremote" data-ref="{ui.esc(r.name)}" data-repo="{ui.esc(key)}" data-nav="push" '
            f'data-href="{ui.esc(ui.url(chg))}" data-f="{_f(r.short, r.author, r.subject)}">'
            f'<a class="row-main" href="{ui.esc(ui.url(chg))}" title="{tip}">'
            f'<div class="row-name">{tags}<span data-fi="0">{ui.esc(r.short)}</span></div>'
            f'<div class="row-detail pksplit">{lead}<span class="fix">{rm.seen_html(r.name)} · {rm.got_html(r)} ·&nbsp;</span>'
            f'<span class="ell"><span data-fi="1">{ui.esc(r.author)}</span> · '
            f'<span data-fi="2">{ui.esc(r.subject)}</span></span></div></a>'
            f'<a class="pkside" href="{ui.esc(ui.url(chg))}" title="{tip}">변경 보기</a>{btn}</div>')


def _group(gid, title, rows_html, *, sub="", right="", open_n=0, find_open=0, typing_only=False, label="",
           anchor="", kind="remote", sub_tip="", after_head="", idle_max=0, find_max=0, over=""):
    """거르는 묶음 하나 — 머리 `open_n` 줄과 나머지 접이(칠 때는 `find_open` 줄, `codefind.js` 가 옮긴다). /o 의
    원격 묶음과 /code 랜딩의 묶음(`kind="local"` 은 이름만 맞춘다)이 같이 쓴다. `idle_max` 는 안 칠 때 보이는 줄 수
    상한(그 밖의 줄은 부르는 쪽이 `data-more hidden` 으로 그린다 — 접이 수는 그 앞까지만), `find_max` 는 칠 때 상한이고
    넘으면 `over`(안에 `<span data-fovern>`)가 선다(결정 46·83). `after_head` 는 소제목 바로 아래 한 덩이다."""
    head, rest = rows_html[:open_n] if open_n else rows_html, rows_html[open_n:] if open_n else []
    n_rest = len(rest[:idle_max - open_n]) if idle_max else len(rest)
    fold = (f'<details class="fold" data-ffold{"" if n_rest else " hidden"}><summary>{ui.icon("expand_more")}'
            f'{ui.esc(label)} <span data-fmore>{n_rest}</span>개 더</summary>'
            f'<div data-fbody>{"".join(rest)}</div></details>') if open_n else ""
    attrs = (f' data-open="{open_n}" data-find-open="{find_open}"'
             + (f' data-find-max="{find_max}"' if find_max else "")
             + (" data-ftyping hidden" if typing_only else "") + (f' id="{anchor}"' if anchor else ""))
    tip = f' title="{ui.esc(sub_tip)}"' if sub_tip else ""
    sub_html = f' <span class="sub"{tip}>{ui.esc(sub)}</span>' if sub else ""
    over_html = f'<p class="meta pkover" data-fover hidden>{over}</p>' if over else ""
    return (f'<div class="pkgrp" data-g="{gid}" data-fgrp="{kind}"{attrs}>'
            f'<div class="sect"><span class="t">{ui.esc(title)}</span>{sub_html}<span class="grow"></span>'
            f'<span class="right"><span class="cnt" data-fcnt>{len(rows_html)}개</span>{right}</span></div>'
            f'{after_head}<div data-fhead>{"".join(head)}</div>{fold}{over_html}</div>')


def _groups_html(rm, view):
    """팀원 묶음(팀원 브랜치가 있을 때만 — 결정 9) + 내 원격 브랜치 묶음(칠 때만 — 결정 21). 받기 조각 `group_html`."""
    out = ""
    if rm.mates:
        rows = [_remote_row(rm, r, view) for r in rm.mates]
        out += _group("mates", "팀원 브랜치", rows, sub="본 뒤 올라온 것 먼저, 그다음 받은 순",
                      right=" " + fetchstate.status_html(rm.key, notes=False),
                      open_n=remotebranch.OPEN_ROWS, find_open=remotebranch.FIND_OPEN_ROWS, label="팀원 브랜치",
                      anchor=f"pkmates-{rm.key}")
    if rm.mine:
        rows = [_remote_row(rm, r, view, mine=True) for r in rm.mine]
        out += _group("mine", "내 원격 브랜치", rows, open_n=remotebranch.FIND_OPEN_ROWS,
                      find_open=remotebranch.FIND_OPEN_ROWS, typing_only=True, label="내 원격 브랜치")
    return out


def _summary_html(rm):
    """결정 56 — 「팀원 브랜치 N개 — (방금 받음 F개 ·) 본 뒤 올라온 것 K개 · 아직 안 본 것 M개」, 이름은 변경 화면 링크."""
    if not rm.mates:
        return ""
    got = [r for r in rm.mates if r.name in rm.fresh]
    up = [r for r in rm.mates if r.name in rm.ahead]
    never = sum(1 for r in rm.mates if r.name not in rm.seen)
    head = (f"팀원 브랜치 {len(rm.mates):,}개 — " + (f"방금 받음 {len(got):,}개 · " if got else "")
            + f"본 뒤 올라온 것 {len(up):,}개 · 아직 안 본 것 {never:,}개")
    names = got + [r for r in up if r.name not in rm.fresh]
    links = " · ".join((ui.pill("ok", "방금 받음") + " " if r.name in rm.fresh else "")
                       + f'<a href="{ui.esc(ui.url(_changes(rm.key, r.name)))}">{ui.esc(r.short)}</a>' for r in names)
    detail = f'<div class="row-detail">{links}</div>' if links else ""
    return (f'<div class="row pksum"><div class="row-main"><div class="row-name">{ui.esc(head)}</div>{detail}</div>'
            f'<a class="pkside" href="#pkmates-{ui.esc(rm.key)}" title="목록 끝의 팀원 브랜치 묶음으로 내려간다">'
            f'목록으로</a></div>')


def _state_html(rm):
    """받기 상태 줄(결정 47·88 — 「원격 브랜치 목록」 + 상태 글 + 「지금 받기」, 실패·받는 중 안내는 그 아래 줄) +
    결과 문장(결정 17). 받기 조각 `state_html`."""
    running = fetchstate.state(rm.key)["state"] == "run"
    return (f'<div class="pkstate"><span class="t">원격 브랜치 목록</span>'
            f'{fetchstate.status_html(rm.key, notes=True)}<span class="grow"></span>'
            f'{_fetch_form(rm.key, running=running)}</div>'
            + fetchstate.sentence_html(rm.key, rm.fetched_no, ahead_count=len(rm.ahead)))


def _commit_line(key, sha):
    """(작성자, 제목) — 원격 보기의 지금 커밋. 못 읽으면 ("", "")."""
    path = (config.merge_repo(key) or {}).get("path") or ""
    try:
        rc, out, _e = gitlog._run(path, "log", "-1", "--format=%an%x1f%s", sha, "--")
    except gitlog.GitError:
        return "", ""
    a, _s, subj = out.strip().partition("\x1f")
    return (a, subj) if rc == 0 else ("", "")


def _view_html(rm, view):
    """원격 보기 줄(결정 62·66·97·12)과 보관 줄(결정 11). 원격 보기가 없고 진행·실패 기록도 없으면 빈 글(결정 8)."""
    key = rm.key
    if not (view["exists"] or view["job"] or view["failure"]):
        return ""
    cur, prev, job, fail = view["cur"] or {}, view["prev"], view["job"], view["failure"]
    slug = remoteview.slug(key)
    badge, side = "", ""
    if job:
        to = ui.esc(_short(job.get("branch")))
        page = f"/o/remote-view/{key}?job={int(job['no'])}"
        if job["state"] == "run":
            badge = _spin_pill("idle", f"바꾸는 중 — {_short(job.get('branch'))} 로") + " "
            side = f'<a class="pkside" href="{ui.esc(ui.url(page))}" title="진행 화면을 다시 연다">진행 보기</a>'
        else:
            badge = ui.pill("warn", f"확인 기다림 — {_short(job.get('branch'))} 로", "warning") + " "
            side = (f'<a class="pkside" href="{ui.esc(ui.url(page))}" title="진행 화면을 다시 연다 — {to} 로 바꿀지 고르기를 '
                    f'기다린다">진행 보기</a>')
    elif fail:
        badge = ui.pill("bad", f"바꾸지 못함 — {_short(fail.get('branch'))} · {remotebranch.when(fail.get('at'))}",
                        "report_problem") + " "
        last = remoteview.load(key).get("last_job") or {}
        if last.get("state") == "failed":
            side = (f'<a class="pkside" href="{ui.esc(ui.url(f"/o/remote-view/{key}?job={int(last["no"])}"))}" '
                    f'title="실패 화면을 다시 연다">까닭 보기</a>')
    cur_name = _short(cur.get("branch"))
    gone = ""
    if view["exists"] and view["head_known"]:
        name = cur_name
        if fetchstate.gone(key, cur.get("branch")):
            gone = " " + ui.pill("warn", "origin 에서 지워짐")
        author, subj = _commit_line(key, cur["sha"])
        r = rm.by_name.get(cur.get("branch"))
        when = rm.got_html(r) if r is not None else ""
        bits = [ui.esc(author) if author else "", f'<code>{ui.esc(cur["sha"][:10])}</code>', when]
    elif view["exists"] and view["head"]:
        name, author, subj = f"원격 보기 HEAD {view['head'][:10]} — 브랜치를 모른다", "", ""
        bits = ["사람이 셸에서 원격 보기를 옮겼거나 바꾸기 기록이 없다 — 어느 원격 줄도 지금 원격 보기로 치지 않는다"]
    elif view["exists"]:
        name, author, subj, bits = "원격 보기 — HEAD 를 못 읽었다", "", "", []
    else:
        name, author, subj, bits = "원격 보기 아직 없음", "", "", ["처음 바꾸기가 만든다"]
    prev_name = _short((prev or {}).get("branch"))
    if prev:
        p_gone = " " + ui.pill("warn", "origin 에서 지워짐") if view["prev_gone"] else ""
        bits.append(f'바로 전에 연 브랜치 <span data-fi="3">{ui.esc(prev_name)}</span>{p_gone}')
    back_btn = ""
    if prev and not job:
        if view["prev_ok"]:
            r = rm.by_name.get(prev.get("branch"))
            back_btn = remoteview.switch_form(key, prev.get("branch"), r.sha if r is not None else prev.get("sha"),
                                              "/o", label="직전으로", ic="undo")
        else:
            back_btn = (f'<button class="btn sm quiet" type="button" disabled '
                        f'title="남긴 커밋 {ui.esc((prev.get("sha") or "")[:10])} 이 이 저장소에 없다">'
                        f'{ui.icon("undo")} 직전으로</button>')
    f = _f(name if view["head_known"] else cur_name, author, subj, prev_name)
    detail = " · ".join(b for b in bits if b)
    main_inner = (f'<div class="row-name">{badge}<span data-fi="0">{ui.esc(name)}</span>{gone}</div>'
                  f'<div class="row-detail">{detail}</div>')
    if view["exists"]:
        row = (f'<div class="row pkrow pkview" data-slug="{ui.esc(slug)}" '
               f'data-href="{ui.esc(ui.url("/o/" + slug))}" data-f="{f}">'
               f'<a class="row-main" href="{ui.esc(ui.url("/o/" + slug))}" '
               f'title="지금 커밋 그대로 code-server 를 연다(바꾸지 않는다)">{main_inner}</a>{side}{back_btn}</div>')
    else:
        row = f'<div class="row pkview" data-f="{f}"><div class="row-main">{main_inner}</div>{side}</div>'
    keep = ""
    if view["keeps"]:
        ks = remoteview.keeps(key)
        k = ks[0] if ks else None
        last_txt = (f"가장 최근: {_short(k.branch)} 에서 {len(k.files):,}파일 · {remotebranch.when(k.at)}"
                    if k else "")
        keep = (f'<a class="row pkrow pkkeep" data-nav="push" data-f="{f}" '
                f'href="{ui.esc(ui.url(f"/o/remote-view/{key}/stash"))}">{ui.icon("inventory_2")}'
                f'<div class="row-main"><div class="row-name">보관한 편집 {int(view["keeps"]):,}묶음</div>'
                f'<div class="row-detail">{ui.esc(last_txt)}</div></div><span class="meta">보기</span></a>')
    return (f'<div class="pkgrp" data-g="view" data-fgrp="remote">'
            f'<div class="sect"><span class="t">원격 보기</span><span class="grow"></span>'
            f'<span class="right">팀원 브랜치를 읽는 워크트리 하나</span></div>'
            f'<div data-fhead>{row}{keep}</div></div>')


# ── 워크트리 줄 ─────────────────────────────────────────────────────────────

def _wt_row(r, n):
    """워크트리 줄 — code-server URL 을 가진 `<a>`(결정 43: 본체는 알약 「본체」)."""
    num = f'<span class="pknum">{n}</span>' if n <= 9 else '<span class="pknum"></span>'
    main = ui.pill("idle", "본체") + " " if r["kind"] == "main" else ""
    dim = " pkdim" if r["kind"] == "other" else ""
    # 브랜치가 이름을 되풀이할 뿐이면(`<슬러그>`·EnterWorktree 가 짓는 `worktree-<슬러그>`)
    # 둘째 줄을 안 낸다 — 같은 글자를 두 번 읽게 할 뿐이다.
    same = r["branch"] in (r["slug"], "worktree-" + r["slug"])
    branch = (f'<div class="row-detail"><span data-fi="1">{ui.esc(r["branch"])}</span></div>'
              if r["branch"] and not same else "")
    return (f'<a class="row pkrow pkwt{dim}" href="{ui.addr(ui.esc(r["url"]))}" data-slug="{ui.esc(r["slug"])}" '
            f'data-f="{_f(r["slug"], r["branch"])}">{num}'
            f'<div class="row-main"><div class="row-name">{main}<span data-fi="0">{ui.esc(r["slug"])}</span>'
            f'</div>{branch}</div><span class="meta">{ui.esc(_when(r["ts"]))}</span></a>')


def _wt_groups(rows):
    """워크트리 묶음 + 「기타 (detached)」 묶음. 번호는 이 순서의 워크트리 줄에만(원격 줄 제외)."""
    wt = [r for r in rows if r["kind"] in ("main", "branch")]
    other = [r for r in rows if r["kind"] == "other"]
    out, n = "", 0

    def grp(gid, title, items):
        nonlocal n
        html = []
        for r in items:
            n += 1
            html.append(_wt_row(r, n))
        return (f'<div class="pkgrp" data-g="{gid}" data-fgrp="local"><div class="sect"><span class="t">{title}</span>'
                f'<span class="grow"></span><span class="right"><span class="cnt" data-fcnt>{len(items)}개</span>'
                f'</span></div><div data-fhead>{"".join(html)}</div></div>')
    if wt:
        out += grp("wt", "워크트리", wt)
    if other:
        out += grp("other", "기타 (detached)", other)
    return out


def _empty_html(key, *, team):
    """결정 44 — 칠 때 이 저장소에 걸린 것이 없으면 머리를 걷고 이것만 선다. 팀 모드는 받기 글·단추가 없다(5.13)."""
    if team or not key:
        return ('<div class="pkempty" data-fempty hidden role="status">'
                '<p>「<span data-fq></span>」 — 워크트리 이름 어디에도 없다.</p></div>')
    return ('<div class="pkempty" data-fempty hidden role="status">'
            '<p>「<span data-fq></span>」 — 워크트리·브랜치 이름, 작성자, 마지막 커밋 제목 어디에도 없다.</p>'
            f'<p class="stamp">{fetchstate.status_html(key, notes=False)}. 방금 올린 브랜치면 받아 와야 보인다.</p>'
            f'{_fetch_form(key)}</div>')


def _tab_inner(label):
    return f'{ui.esc(label)}<span class="pkcnt"></span>'


def _pane(ti, t, *, team, fetched):
    key = None if team else t.get("key")
    body = _empty_html(key, team=team) + '<p class="pkother meta" hidden></p>'
    attrs = ""
    if key:
        rm = _Remote(key, fetched_no=fetched.get(key))
        view = remoteview.view_state(key)
        poll = f"/code/fetch-state?repo={key}&screen=o"
        counts = f"/code/seen-counts?repo={key}"
        attrs = (f' data-key="{ui.esc(key)}" data-fetchpoll="{ui.esc(poll)}" '
                 f'data-since="{int(fetchstate.state(key)["fetch_no"])}" data-poll-ms="{remotebranch.POLL_MS}" '
                 f'data-err-max="{remotebranch.POLL_ERR_MAX}" '
                 f'data-seencounts="{ui.esc(counts)}" data-retry-ms="{remotebranch.SEEN_RETRY_MS}" '
                 f'data-retry-max="{remotebranch.SEEN_RETRY_MAX}"')
        body += (f'<div data-fhide-empty><div data-fs-slot="state_html">{_state_html(rm)}</div></div>'
                 + _view_html(rm, view)
                 + f'<div data-fs-slot="summary_html" data-fhide-typing>{_summary_html(rm)}</div>'
                 + _wt_groups(t["rows"])
                 + f'<div data-fs-slot="group_html">{_groups_html(rm, view)}</div>')
    else:
        body += _wt_groups(t["rows"])
    return f'<div class="rows pkpane" data-i="{ti}"{attrs}>{body}</div>'


def fetch_fragment(key, q):
    """받기 조각(`fetchstate.SCREENS["o"]`, spec 5.3) — 끝난 받기 뒤 /o 저장소 칸의 네 자리. 친 값은 쪽이 다시 건다."""
    res = fetchstate.result(key)
    rm = _Remote(key, fetched_no=res.no)
    view = remoteview.view_state(key)
    spec = config.merge_repo(key) or {}
    label = spec.get("label") or _label(spec.get("path") or key)
    return {"state_html": _state_html(rm), "summary_html": _summary_html(rm), "group_html": _groups_html(rm, view),
            "tabs_html": _tab_inner(label)}


fetchstate.SCREENS["o"] = fetch_fragment


_STYLE = ('<style>'
          '.pktabs{display:flex;gap:6px;margin-bottom:8px}'
          '.pktab{flex:1;padding:8px;border:1px solid var(--border);border-radius:8px;'
          'background:none;color:inherit;font:inherit;cursor:pointer}'
          '.pktab.on{background:var(--accent);color:var(--accent-ink);border-color:var(--accent);font-weight:600}'
          '.pkcnt{font-weight:400;font-variant-numeric:tabular-nums}'
          '.pkfindbar{display:flex;align-items:center;gap:8px;margin:0 0 8px}'
          '.pkfindbar label{font-size:12px;color:var(--muted);flex:none}'
          '.pkfindbar input{flex:1;min-width:0;margin:0}'
          '.pkpane{display:none}.pkpane.on{display:block}'
          # 거른 줄은 `hidden` 속성으로 숨는다 — `.pkrow{display:flex}` 가 UA 의 [hidden] 를 이기므로 되찾는다
          '.pkpane [hidden]{display:none!important}'
          '.pkpane .grow{flex:1}.pkpane .sect{flex-wrap:wrap}.pkpane .sect .t{white-space:nowrap}'
          '.pkpane .sect .sub{flex:none;text-align:left;font-weight:400}'
          '@media (max-width:599px){.pkpane .sect .sub{flex-basis:100%;order:2}}'
          '.pkpane .sect .right{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;font-weight:400}'
          '.pkrow{display:flex;align-items:center;gap:10px;text-decoration:none;color:inherit}'
          '.pkrow.on{outline:2px solid var(--accent);outline-offset:-2px}'
          '.pknum{width:1.2em;text-align:right;opacity:.6;font-variant-numeric:tabular-nums}'
          '.pkdim{opacity:.6}'
          '.pkempty{padding:16px 12px}.pkempty p{margin:0 0 8px}'
          '.pkother{margin:6px 12px}'
          '</style>')
# 원격 쪽 부품의 꼴 — 원격 묶음이 서는 쪽에만 싣는다(팀 모드 HTML 에 그 이름이 없다, 5.13).
_STYLE_REMOTE = ('<style>'
          '.pkstate{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;padding:8px 12px;font-size:12.5px}'
          '.pkstate>.t{font-weight:700;color:var(--muted)}'
          '.pkstate>p{flex-basis:100%;order:1;margin:0}.pkstate>form,.pkempty>form{margin:0}'
          '.pkpane>[data-fs-slot]>.fsres,[data-fs-slot="state_html"]>.fsres{margin:0 12px 6px}'
          '.pkremote,.pkview{flex-wrap:wrap}'
          '.pkremote>.row-main,.pkview>.row-main{flex:1 1 260px;min-width:0}'
          '.pkremote .row-name,.pkview .row-name{overflow-wrap:anywhere}'
          '.pksplit{display:flex;min-width:0}'
          '.pksplit .fix{flex:none;white-space:nowrap}'
          '.pksplit .ell{flex:1 1 0;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}'
          '@media (max-width:599px){.pksplit{display:block}.pksplit .fix{white-space:normal}.pksplit .ell{display:block}}'
          '.pkside{flex:none;font-size:12.5px;font-weight:600;color:var(--accent);text-decoration:none;padding:4px 6px;'
          'border-radius:6px}'
          '.pkside:hover{background:var(--surface-2)}'
          '@media (pointer:coarse){.pkside{min-height:44px;display:inline-flex;align-items:center}}'
          '.pkpane .rvform{display:inline;margin:0}'
          '.pkpane details.fold>summary{padding:8px 12px;cursor:pointer;color:var(--muted);font-size:12.5px;'
          'border-top:1px solid var(--border);list-style:none}'
          '.pkpane details.fold>summary::-webkit-details-marker{display:none}'
          '.pksum .row-detail a{color:var(--accent)}'
          '</style>')


def render(repos=None, *, tab_list=None, empty="등록된 저장소에서 워크트리 목록을 못 읽었다.", q="", fetched="",
           team=False):
    """선택 창 한 장. 워크트리 줄은 code-server URL 을 가진 `<a>` 라 폰에선 누르면 끝이고, 키보드는
    `codepick.js` 가 맡는다(←→ 탭 · ↑↓ 줄 · Enter/Space 열기 · 1~9 바로 열기 · 찾기 칸).
    `tab_list` 를 주면 저장소를 묻지 않고 그 탭을 그린다(팀 모드 — `team` 이면 찾기 칸과 워크트리 줄만, 5.13).
    `q` 는 찾기 칸의 처음 값(쪽이 그 값으로 거른다, 결정 78), `fetched` 는 「지금 받기」 뒤 한 번 실리는
    `<키>:<받기 번호>,…`(결정 17)."""
    if tab_list is None:
        ts = _tabs(repos)
    else:
        ts = [{"label": label, "rows": rows, "key": None} for label, rows in tab_list]
    if not ts:
        return ui.page("code-server 열기",
                       ui.alert("열 워크트리가 없다", empty, ""))
    got = {} if team else fetchstate.parse_fetched(fetched)
    remote = not team and any(t.get("key") for t in ts)
    heads = [f'<button type="button" class="pktab" role="tab" data-i="{ti}" data-label="{ui.esc(t["label"])}">'
             f'{_tab_inner(t["label"])}</button>' for ti, t in enumerate(ts)]
    panes = [_pane(ti, t, team=team, fetched=got) for ti, t in enumerate(ts)]
    ph = "워크트리·브랜치 이름 일부, 작성자, 커밋 제목" if remote else "워크트리 이름 일부"
    find = (f'<div class="pkfindbar"><label for="pkq">찾기</label>'
            f'<input id="pkq" class="pkfind" name="q" type="search" autocomplete="off" spellcheck="false" '
            f'value="{ui.esc(q)}" placeholder="{ph}" data-delay="{remotebranch.FIND_DELAY_MS}" '
            f'aria-describedby="pkkeys"></div>')
    keys = ("찾기 칸에서: 위·아래 화살표 고르기 · Enter 열기(워크트리는 code-server"
            + (", 브랜치는 변경 화면" if remote else "") + ") · Esc 비우기. 칸 밖에서: Enter/Space 열기 · "
            "1~9 워크트리 바로 열기 · 좌·우 화살표 저장소 · / 찾기 칸")
    scripts = f'<script>{ui.CODEFIND_JS}</script>'
    if remote:
        scripts += f'<script>{ui.FETCHPOLL_JS}</script>'
    body = ('<div class="card pick">'
            f'<div class="pktabs" role="tablist">{"".join(heads)}</div>'
            f'{find}{"".join(panes)}'
            f'<p class="meta" id="pkkeys">{keys}</p>'
            '</div>'
            f'{_STYLE}{_STYLE_REMOTE if remote else ""}{scripts}<script>{ui.CODEPICK_JS}</script>')
    return ui.page("code-server 열기", body)
