"""커밋·범위 뷰 — `/git/<repo>/<rev>`(이슈 #331).

IntelliJ Git 로그 창의 대체는 code-server 8443 의 Git Graph·GitHD 다. 이
모듈은 그 창이 아니라, sha 가 보이는 자리에서 **폰으로 IDE 없이 읽는** 경량
커밋·범위 뷰다. 그래프·필터·이력·브랜치 조작은 여기 없다(spec D1).

**경로는 입력에서 오지 않는다** — `repo` 는 `config.MERGE_REPOS` 의 키이고
git 이 도는 경로는 그 값이다. `rev` 는 `REV_RE` 를 통과해야만 git 을 부르고,
호출은 항상 `<rev> --` 로 경로 자리를 닫는다(선행 `-` 는 정규식이 막는다).

diff-report 의 `git()` 은 쓰지 않는다 — 실패에 `SystemExit` 를 던지고 타임아웃이
없어 `ThreadingHTTPServer` 핸들러의 `except Exception` 을 뚫는다. I/O 는 여기
`_git` 한 곳(60초, `GitError`)이고 diff-report 에서는 순수 함수만 가져온다.
"""
import html
import os
import re
import subprocess
import sys
import threading

import config
import pathrule
import ui

# 리포트 렌더 함수는 관제소 트리 안 `diff-report/` 에서 싣는다(이슈 #1052) — 배포 사본도 그 자리를 함께 옮긴다.
DIFF_REPORT_DIR = os.path.join(config.WD_DIR, "diff-report")
if DIFF_REPORT_DIR not in sys.path:
    sys.path.append(DIFF_REPORT_DIR)
try:
    import diff_report as dr  # noqa: E402
except ImportError:  # 없는 머신 — 뷰만 죽고 입구 링크·머지 워커는 산다.
    # `commits.py`·`merge_queue.py`(→ `merge_worker.py`, 독립 서비스의
    # 진입점)가 이 모듈을 import 만 해도 살아야 한다 — diff-report 는 렌더
    # 갈래에서만 쓰는 뷰어 의존성이지 머지 실행의 의존성이 아니다.
    dr = None

GIT_TIMEOUT_SEC = 60          # merge_worker 와 같은 값
LOG_MAX = 200                 # 범위 뷰 커밋 목록 상한(spec D6)
# 파일 목록·diff 카드 상한(spec D6) — 3,864 파일 머지 커밋이 7.9MB·3,401개
# "본문 생략" 카드로 렌더된 실측이 계기. 호출부가 매번 `MAX_FILES` 를
# 다시 읽어(모듈 속성) 테스트가 monkeypatch 로 값을 줄여 재현할 수 있다.
MAX_FILES = 300
# 점은 연속 불가 — 구분자 `..`/`...` 가 부분 안에 숨지 못하게(`a..b..c` 는 404).
_PART = r"(?!-)(?:[A-Za-z0-9_/^~-]|\.(?!\.)){1,120}"
REV_RE = re.compile(rf"^{_PART}(?:\.\.\.?{_PART})?$")
_RANGE_RE = re.compile(rf"^({_PART})(\.\.\.?)({_PART})$")
SHA_RE = re.compile(r"^[0-9a-f]{7,64}$")
# GitHub 슬러그 → 레지스트리 키. 이슈 커밋 카드(`commits.py`)가 저장한
# `gh_repo` 를 뷰 링크로 바꿀 때 쓴다. 없는 슬러그는 링크 없음(fail-closed).
# 슬러그는 머지 저장소 행의 `github` 키다(이슈 #1051) — 행이 없거나 키가 없으면 링크도 없다.
GH_TO_KEY = {row["github"]: key for key, row in config.MERGE_REPOS.items() if row.get("github")}
# 역방향(뷰 → GitHub 보조 링크, spec 3e.2) — `_head_card` 가 커밋 permalink 를
# 만들 때 쓴다. 순환 import 를 피하려 `commits.commit_url` 은 함수 지역에서
# import 한다(commits.py 가 `import gitlog` 를 모듈 최상단에서 하기 때문).
KEY_TO_GH = {v: k for k, v in GH_TO_KEY.items()}


class GitError(Exception):
    """git 이 비0으로 끝났거나 시간 안에 안 끝났다 — 화면엔 사유 그대로."""


# repo 키·rev 가 해석되지 않는다 — 404 갈래. 클래스는 `pathrule` 에 있다(이슈 #2294 판 B — 경로 규칙과 한 클래스).
NotFound = pathrule.NotFound


def _run(repo_path, *args, timeout=None):
    """(rc, stdout, stderr). 타임아웃만 여기서 GitError — rc 판정은 호출부.

    `timeout` 은 **이 호출 하나의 상한**이다(기본 `GIT_TIMEOUT_SEC`). 인자로
    연 이유: 이 뷰는 사람이 커밋 하나를 보려고 기다리는 자리라 60초가 맞지만,
    `commits.py` 의 이슈 커밋 자동 수집은 **이슈 상세 한 장을 그리는 길목**
    에서 돈다 — 거기서 60초를 기다리면 화면이 통째로 멈춘다. 실측 스캔이
    0.2초라 상한은 100배 여유로 잡혀 있다(`commits.SCAN_TIMEOUT_SEC`)."""
    limit = GIT_TIMEOUT_SEC if timeout is None else timeout
    try:
        p = subprocess.run(["git", "-C", repo_path, *args], capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=limit)
    except subprocess.TimeoutExpired:
        raise GitError(f"git {' '.join(args[:2])} 가 {limit}초 안에 "
                       "안 끝났다 — code-server 에서 보라")
    return p.returncode, p.stdout, p.stderr or ""


def _git(repo_path, *args):
    rc, out, err = _run(repo_path, *args)
    if rc != 0:
        tail = err.strip().splitlines()
        raise GitError(tail[-1] if tail else f"종료코드 {rc}")
    return out


# 저장소 한 판의 경로 목록(`ls-tree -r`) — 통합검색(`search._develop_files`)과 글 속 경로 링크(`textlinks`, 이슈 #1638)가
# 같은 이 한 벌을 나눠 쓴다. 저장소마다 최근 sha 하나만 쥔다(EdgeSquare 한 판이 수만 줄이라 판을 쌓지 않는다).
_TREE_MEMO = {}                    # 저장소 자리 → (sha, 경로 목록)
_TREE_LOCK = threading.Lock()


def tree_files(repo_path, sha):
    """`sha` 판의 파일 경로 목록(저장소 기준 상대). `ls-tree` 가 실패하면 None — 빈 목록과 가른다.
    같은 (저장소, sha) 는 git 을 다시 부르지 않고 같은 목록 객체를 돌려준다(부르는 쪽은 고치지 마라)."""
    got = _TREE_MEMO.get(repo_path)
    if got is not None and got[0] == sha:
        return got[1]
    try:
        raw = _git(repo_path, "ls-tree", "-r", "--name-only", "-z", sha, "--")
    except (GitError, NotFound):
        return None
    files = [p for p in raw.split("\0") if p]
    with _TREE_LOCK:
        _TREE_MEMO[repo_path] = (sha, files)
    return files


def split_range(rev):
    m = _RANGE_RE.match(rev or "")
    return (m.group(1), m.group(3), m.group(2)) if m else None


def repo_spec(repo_key):
    spec = config.merge_repo(repo_key)
    if spec is None:
        raise NotFound(f"저장소 없음: {repo_key[:40]}")
    return spec


def resolve(repo_path, rev):
    """rev → 전체 sha. **rc 1 만 부재**(`--quiet` 계약 — merge_worker 의 같은
    자리 주석 참조) → NotFound. 128(손상)·124(타임아웃) 은 GitError 로 올려
    화면이 "조회 실패" 로 말하게 한다 — 부재로 뭉개면 거짓 진단이 된다."""
    rc, out, err = _run(repo_path, "rev-parse", "--verify", "--quiet",
                        f"{rev}^{{commit}}", "--")
    if rc == 1:
        raise NotFound(f"해석 안 됨: {rev[:60]}")
    if rc != 0:
        raise GitError(err.strip().splitlines()[-1] if err.strip() else f"종료코드 {rc}")
    return out.strip()


def _not_found(msg):
    body = ui.alert("커밋을 찾지 못했다", msg, "sha·브랜치 이름을 확인하라.")
    return 404, ui.page("커밋", body, active=NAV_HOME)


def render_page(repo_key, rev, known_of=None):
    """(status, html). 404 갈래는 여기서, 200 갈래는 Task 2·3 의 렌더러.

    `known_of(ids) -> set` 는 **이슈 번호 중 실존하는 것만 돌려주는 함수**다
    (이슈 #715). 여기서 직접 확인하지 않는 이유는 순서 때문이다 — 확인할
    번호는 커밋 제목에서 나오는데 그 제목은 이 모듈이 git 에서 읽고, 이
    모듈은 git 전용이라 tracker 를 import 하지 않는다. 그래서 확인하는
    **함수**를 호출부(console)가 넣어 준다. 안 넣으면 확인 없이 전부 링크한다."""
    rev = (rev or "").strip()
    try:
        spec = _spec_with_key(repo_spec(repo_key), repo_key)
        if not REV_RE.match(rev):
            # 괄호 든 이름은 그 저장소 ref 목록에 정확히 있을 때만 단일 rev 로 연다(이슈 #1374 결정
            # 38). 범위(`a..b`)는 `REV_RE` 를 지난 값만 아래 `split_range` 가 가른다. 함수 안 import —
            # `remotebranch` 가 이 모듈을 import 한다.
            import remotebranch
            if not remotebranch.listed(spec, rev):
                raise NotFound("허용되지 않는 rev: " + rev[:60])
        if dr is None:
            # 형식이 틀린 rev 는 위에서 이미 404 로 끝났다 — git 조회가 실제로
            # 필요한 요청만 여기서 "조회 실패" 로 떨어진다(GitError → 호출부
            # `except Exception` 이 "커밋 조회 실패: …" 페이지로 보여준다).
            raise GitError(f"diff-report 모듈을 못 찾았다: {DIFF_REPORT_DIR}")
        rng = split_range(rev)
        if rng:
            return _render_range(spec, rev, *rng, known_of=known_of)
        return _render_commit(spec, resolve(spec["path"], rev),
                              known_of=known_of)
    except NotFound as e:
        return _not_found(str(e))


# 이 화면의 **내비 홈**(코드리뷰 라운드 2 애드덤, 2026-09-05). 옛 값은
# `"/work"` 였는데 이슈 #354 가 그 화면을 접으며 `ui.GROUP` 에서 빼, `/git/
# <repo>/<rev>` 가 아무 탭도 안 켜는 화면이 됐다 — 하필 **판정 회차 카드의
# 「이 회차가 만진 코드」 링크가 닿는 곳**이라, 근거를 따라가는 사람이
# `/verdict` → `/ai/s/<id>`(켜짐) → `/git/…`(안 켜짐)로 연달아 떨어졌다.
#
# `/code` 를 고른 이유 — **진입점이 아니라 주제로 고른다.** 여기로 들어오는
# 문은 넷(코드 탐색·머지 큐·판정 회차 카드·이슈 커밋 카드)이라 링크하는 쪽으로
# 정하면 임의 선택이 된다(판정에서 눌렀는데 「머지 큐」가 켜지는 식). 주제로
# 보면 답은 하나다: 커밋·범위 뷰는 "이 코드가 어떻게 생겼나"를 답하는
# 코드 읽기 화면이고, 그 질문의 등재 자리가 `/code` 다. 둘은 저장소 키·ref
# 모델도 공유한다(`codeview` 가 `gitlog` 를 최상단 import, `gitlog` 는
# 렌더에서 `codeview` 를 되부른다 — 한 하위체계다). `active` 의 뜻이 "이
# 화면이 어느 등재 항목에 속하나" 이지 "누가 링크하나" 가 아닌 것은
# `ai_sessions` 애드덤과 같은 규칙이다.
NAV_HOME = "/code"

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_HEAD_FMT = "%H%x1f%h%x1f%an%x1f%aI%x1f%P%x1f%s%x1f%b"


def rev_list(repo_path, *revs):
    """`git rev-list <revs…>` → 그 범위에 **실제로** 든 전체 sha 목록(소문자).

    `load_range_commits` 와 갈리는 자리다 — 저건 화면에 그릴 목록이라
    `--no-merges` 로 걸러 상한(LOG_MAX)까지만 읽지만, 이건 "범위가 무엇을
    담고 있나"를 재는 자다: 하나라도 빠뜨리면 판정이 그 차이를 못 본다.
    실패는 GitError/NotFound 로 올린다(호출부가 fail-closed 로 접는다)."""
    raw = _git(repo_path, "rev-list", *revs, "--")
    return [ln.strip().lower() for ln in raw.splitlines() if ln.strip()]


def load_commit(repo_path, sha):
    raw = _git(repo_path, "log", "-1", f"--format={_HEAD_FMT}", sha, "--")
    f = raw.rstrip("\n").split("\x1f")
    if len(f) < 7:
        raise GitError("커밋 머리를 못 읽었다")
    return {"sha": f[0], "short": f[1], "author": f[2], "at": f[3],
            "parents": f[4].split(), "subject": f[5], "body": f[6].strip()}


def name_status(repo_path, range_args):
    """`diff --name-status -z` → {새 경로: (상태문자, 옛경로|None)}. 리네임/복사는
    `R100\\0old\\0new\\0` 라 두 경로를 먹는다 — 옛 경로가 없으면(A/M/D 등) None.

    옛 경로를 버리지 않는 이유: `render_diffs` 가 R/C 파일의 본문을 새 경로만으로
    조회하면 git 이 리네임 짝을 못 찾아 **신규 파일 전체 추가**로 렌더한다(내용이
    하나도 안 바뀐 순수 리네임도 초록 줄 한 화면이 뜬다) — `diff_report.file_diff`
    가 옛+새 pathspec 을 함께 주는 것과 같은 이유로 여기도 짝을 보존한다."""
    fields = _git(repo_path, "diff", "--name-status", "-z", *range_args, "--").split("\0")
    out, i = {}, 0
    while i < len(fields):
        st = fields[i]
        if not st:
            i += 1
            continue
        if st[0] in "RC" and i + 2 < len(fields):
            out[fields[i + 2]] = (st[0], fields[i + 1])
            i += 3
        elif i + 1 < len(fields):
            out[fields[i + 1]] = (st[0], None)
            i += 2
        else:
            break
    return out


def changed_files(repo_path, base, ref):
    """`base...ref` 에서 바뀐 파일 목록. **삭제는 뺀다**(`--diff-filter=d`) —
    스냅샷엔 `ref` 의 파일만 있으므로 삭제된 경로를 rg 인자로 넘기면
    'No such file' 로 rc 2 가 되어 **검색 전체**가 죽는다. 한 칸 필터가 이
    함수의 급소다.

    `base`·`ref` 는 호출부가 `REV_RE` 를 통과시킨 값이어야 한다 — 둘이 한 argv
    칸(`base...ref`)으로 붙기 때문에 검증 없이 받으면 `--output=<경로>` 가
    rc 0 으로 그 경로에 파일을 만든다(실측 2026-09-07). 경로 자리는 `--` 로 닫는다.
    """
    raw = _git(repo_path, "diff", "--name-only", "--diff-filter=d",
               f"{base}...{ref}", "--")
    return [ln for ln in raw.splitlines() if ln]


def link_issues(subject_escaped, known_ids=None):
    """커밋 제목의 이슈 참조를 링크로 — 판정은 `ui.link_refs` 가 한다.

    `known_ids` 는 **실존하는 이슈 번호 집합**이고, 밖의 번호는 글자로 남는다.
    폐기된 번호가 링크에서 빠지는 것이 맞는 동작이다 — 커밋 제목은 이력이라
    고치지 않으므로, 그 번호를 누르면 없는 이슈로 떨어진다.

    이 모듈은 git 전용이라 tracker 를 모른다. 확인은 tracker 를 아는 호출부가
    해서 `render_page(known_of=…)` 로 흘려 넣는다."""
    return ui.link_refs(subject_escaped, known_ids)


def _known(known_of, *texts):
    """본문들에 든 이슈 번호 중 실존하는 것만(확인 함수가 없으면 None).

    쿼리는 화면 한 장에 **한 번**이다 — 행마다 부르면 목록이 길수록 N+1 이다."""
    if known_of is None:
        return None
    ids = set()
    for t in texts:
        ids |= ui.issue_refs(t)
    return known_of(ids) if ids else set()


def _pill_status(st):
    kind = {"A": "ok", "D": "bad", "R": "warn"}.get(st, "idle")
    return ui.pill(kind, st or "M")


def render_diffs(repo_path, range_args, files, status):
    """파일마다 (path, diff_html, truncated, shown, first_line). 전체 예산을 넘긴
    파일은 diff_html="" · truncated=True 로 남긴다(머리만 그린다).

    `status` 는 `name_status()` 반환값 — R/C 파일은 옛 경로를 `:(literal)` pathspec
    으로 새 경로와 **함께** 준다(옛 경로 먼저, `diff_report.file_diff` 와 같은 순서).
    새 경로만 주면 git 이 리네임 짝을 못 찾아 신규 파일 전체 추가로 렌더한다."""
    out, total = [], 0
    for _a, _d, path in files:
        if total >= dr.MAX_TOTAL_LINES:
            out.append((path, "", True, 0, None))
            continue
        _st, old = status.get(path, ("M", None))
        specs = ([f":(literal){old}", f":(literal){path}"] if old and old != path
                 else [f":(literal){path}"])
        text = _git(repo_path, "diff", *range_args, "--", *specs)
        body, trunc, shown = dr.render_diff(text, min(dr.MAX_FILE_LINES,
                                                     dr.MAX_TOTAL_LINES - total))
        total += shown
        out.append((path, body, trunc, shown, dr.first_hunk_line(text)))
    return out


def render_files(files, status, diffs, spec_path, more=0, blob_of=None):
    """`files` 는 이미 `MAX_FILES` 로 잘린 목록 — `more` 는 잘려 나간 개수
    (0 이면 상한 미도달). 잘렸으면 pill 이 `{len(files)}+`, 꼬리에 상한 안내.

    `blob_of(path) -> url` 이 있으면 경로 텍스트가 그 링크(코드 탐색 blob 뷰),
    diff 앵커는 옆에 `diff↓` 로 남는다 — 없으면 옛 `#f-…` 링크 그대로."""
    first = {p: ln for p, _b, _t, _s, ln in diffs}
    rows = []
    for a, d, path in files:
        st, _old = status.get(path, ("M", None))
        # code-server 주소가 없으면 열기 링크를 안 그린다(이슈 #1050 — 빈 base 는 상대 URL 이 된다). 팀 모드는
        # 콘솔 장비 경로라 보는 사람의 워크트리가 아니다 — 주소가 비고 링크도 없다(`codeopen.local_base`, 이슈 #1246).
        base = _local_base()
        code = dr.code_url(base, spec_path, path, first.get(path)) if base else ""
        name = ui.esc(path)
        if blob_of:
            name = f'<a href="{ui.addr(html.escape(blob_of(path), quote=True))}">{name}</a> <a href="#f-{dr.slug(path)}">diff↓</a>'
        else:
            name = f'<a href="#f-{dr.slug(path)}">{name}</a>'
        rows.append(
            '<div class="row"><div class="row-main"><div class="row-name">'
            f'{_pill_status(st)} {name}</div>'
            f'<div class="row-detail">+{a} −{d}'
            + (f' · <a href="{ui.addr(html.escape(code, quote=True))}" target="_blank" '
               f'rel="noreferrer">code-server 열기{f" · {first[path]}행" if first.get(path) else ""}</a>'
               if code else "")
            + '</div></div></div>')
    pill_text = f"{len(files)}+" if more else str(len(files))
    tail = (f'<p class="meta">상한 {len(files)}까지 표시 — 나머지 {more}개는 '
            'code-server 에서.</p>' if more else "")
    return (f'<div class="card"><div class="card-head"><span class="card-title">파일</span>'
            f'{ui.pill("idle", pill_text)}</div><div class="rows">{"".join(rows)}</div>{tail}</div>')


def render_diff_cards(diffs, mem=""):
    """본문이 아예 없는(`diff_html==""`·`truncated`) 파일 — 전체 예산을 넘겨
    `render_diffs` 가 애초에 조회를 안 한 것 — 은 카드 하나씩 만들지 않고
    꼬리 한 줄로 접는다(3,864 파일 머지 커밋에서 3,401개 "본문 생략" 카드가
    나온 실측이 계기). 본문이 있는 파일(파일별 600줄 컷만 맞은 경우)은
    기존대로 카드 + 잘림 마커를 유지한다.

    `mem` 은 이 화면의 펼침 기억 자리(`commit/<저장소>/<sha>`)다 — 파일 카드들을 모두 펼치기 범위로 감싼다(이슈 #20681, `web/foldall.js`)."""
    cards = []
    omitted = 0
    for i, (path, body, trunc, shown, _ln) in enumerate(diffs):
        if not body and trunc:
            omitted += 1
            continue
        head = ui.esc(path) + (f' <span class="pill warn">잘림 · {shown}줄</span>' if trunc else "")
        content = (f'<div class="diff">{ui.as_written(body)}</div>' if body else
                   '<p class="meta">전체 예산을 넘겨 본문을 생략했다.</p>')
        if trunc and body:
            content += '<p class="meta">잘림 — 전체는 code-server 에서.</p>'
        cards.append(dr.fold(f"t{i}", head, content, fid=f"f-{dr.slug(path)}",
                             open_=(i == 0 and len(diffs) <= 20), attrs=ui.fold_keep(path)))
    if omitted:
        cards.append(f'<p class="meta">그 외 {omitted} 파일은 전체 예산을 넘겨 '
                     '본문을 생략했다 — code-server 에서.</p>')
    if not cards:
        return ""
    return (f'<div data-foldmem="{ui.esc(mem)}" data-foldbox="files">' + ui.foldall_btn("files", cls="solo") + "".join(cards)
            + f'</div><script>{ui.FOLDALL_JS}</script>')


def _head_card(c, spec, is_merge, extra_title="", *, known_ids):
    subject = link_issues(ui.esc(c["subject"]), known_ids=known_ids)
    parents = " ".join(f'<a href="{ui.base()}/git/{spec["key"]}/{p}"><code>{p[:8]}</code></a>'
                       for p in c["parents"])
    merge_pill = ui.pill("warn", "머지 커밋 — base 대비") if is_merge else ""
    body_html = f'<pre class="meta">{ui.esc(c["body"])}</pre>' if c["body"] else ""
    graph_url = _codeopen_url(spec["path"])
    graph_link = (f'<a href="{ui.addr(html.escape(graph_url, quote=True))}" target="_blank" rel="noreferrer">'
                  f'{ui.icon("open_in_new")} code-server 그래프</a>' if graph_url else "")
    gh_slug = KEY_TO_GH.get(spec.get("key"))
    gh_link = ""
    if gh_slug:
        from commits import commit_url  # 순환 import 회피 — 함수 지역 import
        url = commit_url(gh_slug, c["sha"])
        if url:
            gh_link = (f' · <a href="{ui.addr(html.escape(url, quote=True))}" target="_blank" '
                      f'rel="noopener">GitHub</a>')
    links_html = graph_link + (gh_link if graph_link else gh_link.removeprefix(" · "))
    tail_meta = f'<p class="meta">{links_html}</p>' if links_html else ""
    # 제목은 여러 줄을 허용한다(`.card-title.wrap`, #760 G5-2) — 이 화면의 핵심 정보인데 한 줄
    # 말줄임이면 폰에서 거의 늘 잘리고, 본문 없는 머지 커밋은 전문을 볼 자리가 어디에도 없다.
    return (f'<div class="card"><div class="card-head"><span class="card-title wrap">'
            f'{ui.icon("commit")} {subject}{extra_title}</span>{merge_pill}</div>'
            f'<p class="meta"><code title="{ui.esc(c["sha"])}">{ui.esc(c["short"])}</code> · '
            f'{ui.esc(c["author"])} · {ui.ts(c["at"])}'
            f'{" · 부모 " + parents if parents else ""}</p>{body_html}'
            f'{tail_meta}</div>')


def _codeopen_url(path):
    import codeopen
    return codeopen.url_for(path)


def _local_base():
    import codeopen  # 순환 import 회피 — `_codeopen_url` 과 같다
    return codeopen.local_base()


def _spec_with_key(spec, key):
    spec = dict(spec)
    spec["key"] = key
    return spec


def _render_commit(spec, sha, known_of=None):
    import codeview  # 순환 회피 — codeview 가 gitlog 를 최상단에서 import 한다
    repo_path = spec["path"]
    c = load_commit(repo_path, sha)
    is_merge = len(c["parents"]) >= 2
    base = f"{sha}^1" if is_merge else (f"{sha}^" if c["parents"] else EMPTY_TREE)
    range_args = [base, sha]
    all_files = dr.numstat_rows(_git(repo_path, "diff", "--numstat", "-z", *range_args, "--"))
    status = name_status(repo_path, range_args)
    files = all_files[:MAX_FILES]
    more = len(all_files) - len(files)
    diffs = render_diffs(repo_path, range_args, files, status)

    def blob_of(p):
        return codeview.url(spec["key"], sha, "blob", p)

    body = (_head_card(c, spec, is_merge,
                       known_ids=_known(known_of, c["subject"]))
            + render_files(files, status, diffs, repo_path, more, blob_of=blob_of)
            + render_diff_cards(diffs, f"commit/{spec['key']}/{c['sha']}"))
    return 200, ui.page(f"커밋 {c['short']}", body, active=NAV_HOME,
                        subtitle=f'{spec["label"]} · {len(all_files)} 파일')


_LIST_FMT = "%H%x1f%h%x1f%an%x1f%aI%x1f%s"


def load_range_commits(repo_path, rev):
    """범위의 커밋 목록(LOG_MAX+1 개 읽어 오버플로우 판정).

    rev 는 A..B 또는 A...B 형태여야 함. log_range() 로 A..B 로 변환 후
    git log 에 준다. 반환은 (rows, more) — more 는 행 개수 > LOG_MAX 일 때."""
    raw = _git(repo_path, "log", "--no-merges", "-n", str(LOG_MAX + 1),
               f"--format={_LIST_FMT}", dr.log_range(rev), "--")
    rows = []
    for line in raw.splitlines():
        f = line.split("\x1f")
        if len(f) >= 5:
            rows.append({"sha": f[0], "short": f[1], "author": f[2], "at": f[3],
                         "subject": f[4]})
    more = len(rows) > LOG_MAX
    return rows[:LOG_MAX], more


def _commit_rows(rows, key, *, known_ids):
    """커밋 목록 행 렌더링."""
    out = "".join(
        '<div class="row"><div class="row-main"><div class="row-name">'
        f'<a href="{ui.base()}/git/{key}/{r["sha"]}"><code>{ui.esc(r["short"])}</code></a> '
        f'{link_issues(ui.esc(r["subject"]), known_ids=known_ids)}</div>'
        f'<div class="row-detail">{ui.esc(r["author"])} · {ui.ts(r["at"])}</div></div></div>'
        for r in rows)
    return f'<div class="rows">{out}</div>'


def _render_range(spec, rev, a, b, sep, known_of=None):
    """범위(A..B 또는 A...B) 뷰 — 커밋 목록 + 파일 합집합 + diff."""
    import codeview  # 순환 회피 — codeview 가 gitlog 를 최상단에서 import 한다
    repo_path = spec["path"]
    resolve(repo_path, a)
    b_sha = resolve(repo_path, b)
    rows, more_commits = load_range_commits(repo_path, rev)
    range_args = [dr.diff_range(rev)]
    all_files = dr.numstat_rows(_git(repo_path, "diff", "--numstat", "-z", *range_args, "--"))
    status = name_status(repo_path, range_args)
    files = all_files[:MAX_FILES]
    more_files = len(all_files) - len(files)
    diffs = render_diffs(repo_path, range_args, files, status)
    known = _known(known_of, *(r["subject"] for r in rows))
    count = f"{LOG_MAX}+" if more_commits else str(len(rows))
    tail = (f'<p class="meta">상한 {LOG_MAX}까지 표시 — 이후는 code-server 그래프에서.</p>'
            if more_commits else "")
    graph = _codeopen_url(repo_path)                 # code-server 주소를 안 정한 관제소면 None — 링크 줄을 안 그린다
    glink = (f'<p class="meta"><a href="{ui.addr(html.escape(graph, quote=True))}" target="_blank" rel="noreferrer">'
             f'{ui.icon("open_in_new")} code-server 그래프</a></p>' if graph else "")
    head = (f'<div class="card"><div class="card-head"><span class="card-title">'
            f'{ui.icon("difference")} {ui.esc(a)} → {ui.esc(b)}</span>'
            f'{ui.pill("idle", f"커밋 {count}건")}</div>'
            f'{_commit_rows(rows, spec["key"], known_ids=known)}{tail}{glink}</div>')

    def blob_of(p):
        return codeview.url(spec["key"], b_sha, "blob", p)

    body = (head + render_files(files, status, diffs, repo_path, more_files, blob_of=blob_of)
            + render_diff_cards(diffs, f"commit/{spec['key']}/{rev}"))
    # 카드 머리와 같은 「a → b」 꼴(#760 G5-13) — 「…」 를 구분자로 쓰면 잘린 글로 읽혔고,
    # 12자 넘는 ref(브랜치 이름)는 표시 없이 잘렸다. 자른 쪽 끝에만 「…」 를 단다.
    def cut(r):
        return r if len(r) <= 12 else r[:12] + "…"
    page = ui.page(f"범위 {cut(a)} → {cut(b)}", body, active=NAV_HOME,
                   subtitle=f'{spec["label"]} · {len(all_files)} 파일')
    return 200, page
