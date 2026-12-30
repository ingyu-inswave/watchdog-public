"""이름 원천 — 이름 색인(`nameindex`)에 넣을 항목을 원천마다 만든다(이슈 #1409 T4, 계획 결정 1·2·15, 설계 4.2·4.7).

**색인기 쪽 모듈이다.** 부르는 곳은 색인기의 `names` 원천(`indexer._sync_names`) 하나이고, 검색 경로는 이 모듈을
싣지 않는다(설계 9.2 — 그물 `tests/test_talk.py`, `tests/test_namesrc.py`). 짓기·내걸기도 색인기가 한다.

**원천(계획 결정 2).** 원천마다 버전을 보고 바뀐 원천만 항목을 다시 만든다(`refresh`). 항목이 실제로 바뀌었을 때만
「다시 지을 것」을 알린다 — tracker 처럼 자주 쓰이는 원천은 버전이 늘 바뀌지만 이슈 제목이 그대로면 색인을 다시
짓지 않는다(짓기 약 1초).

  edge-files    edge develop 추적 파일(`git ls-tree -r -l`, 크기 포함 — 사본 묶음의 원본이 된다)     develop SHA
  edge-symbols  `SEARCH_DIR/symbols/<sha>.symbols` 의 T·M·F·D·S·X 행(낡았으면 가장 새 파일)            파일
  ddl           develop 의 postgreSQL DDL 의 `CREATE TABLE`                                           develop SHA
  config        develop 의 `application*.yml` 점 경로 키와 `ConfigKey.java` 의 `"edgesquare.…"` 줄      develop SHA
  issues        이슈 번호·제목(보관 중인 것은 뺀다 — 팔레트와 같은 절)                                 tracker 바뀜 일지의 이슈 줄·오늘
  screens       관제소 화면(`hotkeys.screens()`)                                                         매 회차
  docs          관제소 문서 제목(`docs_page.console_docs`, 묶음은 목록표 — 절 머리는 안 싣는다, 이슈 #2203)    파일·목록표 서명
  <키>-files    등록 저장소(`edge` 말고 — claude-home·관제소 저장소 …)의 추적 파일(세션 전사 `projects/` 빼고,
                백업 자리는 사본 자리 `backup`)                                                          HEAD
  <키>-defs     같은 저장소의 Python def(`git archive HEAD -- *.py` 를 `SEARCH_DIR` 안 임시 트리에)       HEAD
                (`parts()` 가 등록 표의 키마다 한 쌍씩 펼친다 — 지금은 `claude-files`·`claude-defs`, 관제소 저장소가
                따로 서면 `watchdog-files`·`watchdog-defs` 가 는다. 이슈 #2294 판 A)
  places        저장소 밖 허용 자리(`config.SEARCH_PLACES`)의 파일 이름, 자리마다 `PLACE_CAP`             `PLACE_EVERY_SEC`
                (바뀐 디렉터리만 다시 읽는다 — `walk_place` 의 `dirs`, 이슈 #2147)
  edge-changes  브랜치·워크트리에서 새로 생긴 파일 가운데 develop 에 없는 경로(#1722 D8, 변경분 목록)    (경로, 자리) 서명
"""
import collections
import hashlib
import os
import re
import shutil
import sqlite3
import threading
import time
import urllib.parse

import branchsearch
import cache as fragcache
import codecache
import codeview
import config
import docs_page
import fileview
import gitlog
import hotkeys
import nameindex
import reserve
import symbols
import textindex
import tracker
import ui
import workspan

Item = nameindex.Item

PLACE_CAP = 50_000                 # 자리마다 파일 상한 — 넘으면 그 자리 쪽지에 「잘림」
PLACE_EVERY_SEC = 60               # 밖 자리 재순회 주기
# 밖 자리 재순회에서 파일 목록·이름·경로는 그대로고 시각·크기만 바뀌었으면(`~/.watchdog` 의 tracker.db-shm·ops.log·
# search.db 는 1분마다 바뀐다) 이 시간이 지나기 전에는 다시 짓지 않는다. 짓기는 1.4~3초 파이썬 CPU 라 그동안 검색 요청이
# GIL 을 나눠 name 기여자 20ms 마감을 넘겼다(#1409 결정 이력 52 — 사본 콘솔에서 1분마다 짓기·멈춤 50~158ms 실측).
# 시각·크기는 순위의 뒤쪽 열쇠(⑨ 최근 갱신)와 사본 묶음에만 쓰여, 그만큼 늦게 따라와도 찾기 결과는 같다.
PLACE_META_REBUILD_SEC = 900
# 밖 자리 증분 걷기(이슈 #2147) — 이보다 최근에 mtime 이 바뀐 디렉터리는 칸을 기억해도 다음 걷기에서 다시 읽는다
# (파일 시스템 시각 눈금 안의 두 번째 바뀜은 mtime 을 안 바꿀 수 있다).
DIR_FRESH_NS = 2_000_000_000
# 시각·크기만의 변화를 위 창 안에서 따라가지 않는 원천 — 밖 자리, 그리고 이슈(tracker 가 몇 초마다 `updated` 를 고쳐
# 바쁜 날 회차마다 통째로 다시 지었다, #1409 결정 이력 61). 이슈의 시각은 순위 뒤쪽 열쇠(⑨ 최근 갱신)에만 쓰인다.
META_ONLY_PARTS = frozenset({"places", "issues"})
# 밖 자리를 걸을 때 늘 빼는 디렉터리 이름(설계 4.2, UX 결정 8). `build` 는 자리 뿌리가 아닌 곳의 것만 — 자리
# `kit`·`built-docs` 는 뿌리가 build 아래라 그대로 걷는다.
SKIP_DIRS = frozenset({"jobs", "jobs-archive", ".worktrees", "code-cache", "spk-venv", "node_modules", "talk", "backup",
                       "_wpack_", "build", ".git", "__pycache__"})
SKIP_REL = (".cache/session-proof",)          # 자리 뿌리 기준 상대 경로로 빼는 곳
# 밖 자리에서 이름으로 넣지 않는 컴파일 산출물 확장자(`build/` 를 빼는 것과 같은 뜻 — 소스가 아니라 소스에서 나온 것).
# `~/Downloads` 에 푼 고객사 패치 묶음의 `.class` 4천여 개가 같은 이름의 `.java` 옆에서 `ClusterSse` 결과를 덮었다
# (#1409 결정 이력 53 — T11 캡처 `t11-1280-light-ClusterSse.png`). 저장소 추적 파일은 그대로다.
SKIP_EXT = frozenset({".class", ".pyc", ".pyo", ".o", ".obj"})
# 저장소 갈래(`<키>-files`·`<키>-defs`)가 추적 파일 가운데 이름 색인에 넣지 않는 것 — claude-home 의 세션 전사
# (uuid 이름 2천여 개, 코드 아님). 모든 저장소 갈래가 같은 꼴이라 같은 표를 쓴다(다른 저장소엔 그 경로가 없다)
CLAUDE_SKIP = ("projects/",)
# 저장소 갈래 추적 파일 가운데 사본 자리(claude-home 의 것 — 「사본까지」를 켜야 보인다, UX 결정 8)
CLAUDE_COPY = (".local/evolving-ui-backups/", "skills/.trash/")
COPY_PLACE = "backup"
COPY_PLACES = (COPY_PLACE,)
DDL_DIR = "webapp-manager/src/main/resources/db/ddl/postgreSQL/"
YML_RE = re.compile(r"^webapp-manager/src/main/resources/application[^/]*\.ya?ml$")
CONFIGKEY_TAIL = "/ConfigKey.java"
CONFIGKEY_ROOT = "webapp-manager/src/main/java/"
_CREATE = re.compile(r"^\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"`]?(\w+)", re.I | re.M)
_CFG_STR = re.compile(r'"(edgesquare\.[A-Za-z0-9_.\-]+)"')
_YML_KEY = re.compile(r"^(\s*)([A-Za-z0-9_.\-\[\]]+)\s*:(?:\s|$)")
SYMBOL_SUB = {"T": "T", "M": "M", "F": "F", "D": "D", "S": "S", "X": "screen"}
DEFS_TREE_PREFIX = ".namedefs-"
DEFS_TREE_STALE_SEC = 600

# 저장소 갈래 자리 — `parts()` 가 등록 저장소(`edge` 말고) 키마다 `<키>-files`·`<키>-defs` 로 펼친다
REPO_FILES_SLOT = "<repo>-files"
REPO_DEFS_SLOT = "<repo>-defs"
PERSONAL_PARTS = ("edge-files", "edge-symbols", "ddl", "config", "issues", "screens", "docs",
                  REPO_FILES_SLOT, REPO_DEFS_SLOT, "places", "edge-changes")

Part = collections.namedtuple("Part", "version items error ms note")


def repo_keys():
    """이름 색인에 파일·def 갈래를 두는 등록 저장소 키 — `edge`(develop 기준 특수 갈래들이 따로 있다)를 뺀 등록 순.
    체크아웃 자리가 없는 행은 읽을 수 없으니 뺀다."""
    return [k for k, spec in config.MERGE_REPOS.items() if k != "edge" and (spec or {}).get("path")]


def repo_part(name):
    """`<키>-files`·`<키>-defs` 갈래 이름 → (저장소 키, "files"|"defs"). 그 꼴이 아니면 None(`edge-files` 는 따로다)."""
    key, dash, kind = name.rpartition("-")
    if dash and kind in ("files", "defs") and key and key != "edge":
        return key, kind
    return None


def parts():
    """등록하는 이름 원천(계획 결정 15). 저장소 갈래는 등록 표의 키마다 펼친다."""
    keys = repo_keys()
    out = []
    for p in PERSONAL_PARTS:
        if p == REPO_FILES_SLOT:
            out += [f"{k}-files" for k in keys]
        elif p == REPO_DEFS_SLOT:
            out += [f"{k}-defs" for k in keys]
        else:
            out.append(p)
    return tuple(out)


# ── 저장소 ─────────────────────────────────────────────────────────────────────

def _repo(key):
    spec = config.merge_repo(key)
    if spec is None or not spec.get("path"):
        raise LookupError(f"{key} 저장소가 등록돼 있지 않다")
    return spec


def _head(key, rev=None):
    """(spec, 전체 SHA). 못 읽으면 예외(그 원천의 error 가 된다)."""
    spec = _repo(key)
    return spec, gitlog.resolve(spec["path"], rev or spec["base"])


def ls_tree(path, sha):
    """`git ls-tree -r -l -z` → [(경로, 크기 또는 None)]. 크기가 없는 것(링크 아닌 하위 모듈 등)은 None."""
    rc, out, err = gitlog._run(path, "ls-tree", "-r", "-l", "-z", sha)
    if rc != 0:
        raise gitlog.GitError("git ls-tree 실패: " + ((err or "").strip().splitlines() or [f"종료코드 {rc}"])[-1])
    rows = []
    for rec in out.split("\0"):
        if not rec:
            continue
        meta, _tab, p = rec.partition("\t")
        bits = meta.split()
        if len(bits) < 4 or bits[1] != "blob":
            continue
        rows.append((p, int(bits[3]) if bits[3].isdigit() else None))
    return rows


def _show(path, sha, rel):
    rc, out, err = gitlog._run(path, "show", f"{sha}:{rel}")
    if rc != 0:
        raise gitlog.GitError(f"git show {rel} 실패: " + ((err or "").strip().splitlines() or [f"종료코드 {rc}"])[-1])
    return out


def _base(p):
    return p.rsplit("/", 1)[-1]


def repo_files(repo_key, base, rows, *, skip=(), copy=()):
    """ls-tree 행 → 파일 항목. `skip` 머리의 경로는 빼고, `copy` 머리의 경로는 사본 자리(`COPY_PLACE`)다."""
    out = []
    for p, size in rows:
        if any(p.startswith(s) for s in skip):
            continue
        place = COPY_PLACE if any(p.startswith(c) for c in copy) else ""
        out.append(Item(f"f:{repo_key}:{p}", "file", repo_key, _base(p), p, p,
                        codeview.url(repo_key, base, "blob", p), None, None, size, place))
    return out


def ddl_items(base, sha, rows, show):
    """develop 의 postgreSQL DDL 의 `CREATE TABLE` → 테이블 항목(키 `t:<이름>`, 먼저 나온 파일·줄)."""
    out = {}
    for p, _size in sorted(rows):
        if not (p.startswith(DDL_DIR) and p.endswith(".sql") and "/" not in p[len(DDL_DIR):]):
            continue
        text = show(p)
        for m in _CREATE.finditer(text):
            name = m.group(1)
            key = "t:" + name.lower()
            if key in out:
                continue
            line = text.count("\n", 0, m.start(1)) + 1
            out[key] = Item(key, "name", "table", name, p, f"{p}:{line}",
                            codeview.url("edge", base, "blob", p) + f"#L{line}", line)
    return list(out.values())


def yml_keys(text):
    """yml 원문 → [(점 경로 키, 줄)] — 들여쓰기 쌓기로 읽는 작은 파서(목록 항목·여러 줄 글은 건너뛴다)."""
    out, stack, block = [], [], None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split(" #", 1)[0].rstrip() if not raw.lstrip().startswith("#") else ""
        if not line.strip() or line.strip() == "---":
            if line.strip() == "---":
                stack, block = [], None
            continue
        ind = len(line) - len(line.lstrip(" "))
        if block is not None and ind > block:
            continue
        block = None
        if line.lstrip().startswith("- "):
            continue
        m = _YML_KEY.match(line)
        if not m:
            continue
        while stack and stack[-1][0] >= ind:
            stack.pop()
        stack.append((ind, m.group(2)))
        key = ".".join(k for _i, k in stack)
        out.append((key, n))
        rest = line[m.end():].strip()
        if rest in ("|", ">", "|-", ">-", "|+", ">+"):
            block = ind
    return out


def config_items(base, rows, show):
    """설정 키 항목(키 `k:<키>`) — `ConfigKey.java` 선언 줄이 있으면 그 줄, 없으면 yml 의 그 줄(B25)."""
    out = {}
    for p, _size in sorted(rows):
        if p.startswith(CONFIGKEY_ROOT) and p.endswith(CONFIGKEY_TAIL):
            text = show(p)
            for n, ln in enumerate(text.splitlines(), 1):
                for m in _CFG_STR.finditer(ln):
                    key = "k:" + m.group(1)
                    if key not in out:
                        out[key] = Item(key, "name", "config", m.group(1), p, f"{p}:{n}",
                                        codeview.url("edge", base, "blob", p) + f"#L{n}", n)
    for p, _size in sorted(rows):
        if not YML_RE.match(p):
            continue
        for k, n in yml_keys(show(p)):
            key = "k:" + k
            if key not in out:
                out[key] = Item(key, "name", "config", k, p, f"{p}:{n}",
                                codeview.url("edge", base, "blob", p) + f"#L{n}", n)
    return list(out.values())


def symbol_items(repo_key, base, sha, rows, *, stale=False):
    """심볼 행 `(이름, 종류, 경로, 줄)` → 이름 항목. 낡은 색인이면 링크는 그 SHA 로 연다."""
    ref = sha if stale else base
    out = []
    for name, kind, path, line in rows:
        sub = SYMBOL_SUB.get(kind)
        if sub is None:
            continue
        out.append(Item(f"s:{repo_key}:{path}:{line}:{name}", "name", sub, name, path, path,
                        codeview.url(repo_key, ref, "blob", path) + f"#L{line}", int(line)))
    return out


def edge_symbol_file(develop):
    """(경로, SHA, 낡았나) — 지금 develop 의 심볼 파일, 없으면 가장 새로 지은 파일. 하나도 없으면 None."""
    sdir = textindex.symbols_dir()
    want = os.path.join(sdir, develop + textindex.SYMBOLS_SUFFIX) if develop else None
    if want and os.path.exists(want):
        return want, develop, False
    best = None
    try:
        names = os.listdir(sdir)
    except OSError:
        return None
    for name in names:
        sha = name[:-len(textindex.SYMBOLS_SUFFIX)]
        if not (name.endswith(textindex.SYMBOLS_SUFFIX) and codecache.SHA40.match(sha)):
            continue
        p = os.path.join(sdir, name)
        try:
            m = os.stat(p).st_mtime_ns
        except OSError:
            continue
        if best is None or m > best[0]:
            best = (m, p, sha)
    return (best[1], best[2], True) if best else None


def python_defs(repo_path, sha, *, skip=()):
    """`git archive <sha> -- *.py` 를 `SEARCH_DIR` 안 임시 트리에 풀어 `symbols` 의 `*.py` 레인만 돌린다 →
    [(이름, "D", 경로, 줄)]. 트리는 짓고 지운다(저장소·워크트리에는 아무것도 쓰지 않는다)."""
    lanes = [(g, pat, k) for g, pat, k in symbols._LANES if g == "*.py"]
    _prune_defs_trees(config.SEARCH_DIR)
    os.makedirs(config.SEARCH_DIR, mode=0o700, exist_ok=True)
    tree = os.path.join(config.SEARCH_DIR, f"{DEFS_TREE_PREFIX}{sha[:12]}.{os.getpid()}.{threading.get_ident()}")
    try:
        os.makedirs(tree, mode=0o700)
        codecache.archive(repo_path, sha, tree, ("*.py",))
        rows = []
        if any(files for _r, _d, files in os.walk(tree)):
            for glob, pat, kind in lanes:
                rows += symbols._parse(symbols._rg(tree, glob, pat), pat, kind)
        one = {}.setdefault        # 같은 글자(경로·줄)는 한 벌만 든다(이슈 #20670)
        return [tuple([one(x, x) for x in r]) for r in rows if not any(r[2].startswith(s) for s in skip)]
    finally:
        shutil.rmtree(tree, ignore_errors=True)


def _prune_defs_trees(root):
    now = time.time()
    try:
        names = os.listdir(root)
    except OSError:
        return
    for name in names:
        if name.startswith(DEFS_TREE_PREFIX):
            p = os.path.join(root, name)
            try:
                if now - os.stat(p).st_mtime > DEFS_TREE_STALE_SEC:
                    shutil.rmtree(p, ignore_errors=True)
            except OSError:
                pass


# ── tracker·화면 ───────────────────────────────────────────────────────────────

def _work_index(conn):
    """일 색인(`workspan.index`) — 이름 색인의 읽기 전용 연결은 행 꼴이 튜플이라(`_tracker_ro`) 일 색인이 이름으로 읽도록 잠깐 `sqlite3.Row` 로 바꾼다.
    일 층이 터져도 이슈 갈래 전체가 실패하면 안 된다 — 닫힌 처음 이슈가 지금 낱말(「완료」)로 서는 쪽이 낫다(`workspan.safe_index` 가 stderr 한 줄을 남긴다)."""
    prev = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        return workspan.safe_index(conn, "namesrc.issue_items")
    finally:
        conn.row_factory = prev


def issue_items(conn, day=None):
    """이슈 항목(키 `i:<번호>`, 종류 rec). 보관 중인 이슈는 팔레트(`palette.items`)와 같은 절로 뺀다 — 끝난
    이슈는 남긴다(제목으로 찾는 것이 이 원천의 몫이다, 결정 이력 29). 본문은 예약(`reserve.state_word`)을 알 열림·진행만
    읽는다(장부 없는 예약의 날짜 `resv_at` 은 짧아 다 읽는다) — 끝난 이슈 2천여 건의 본문까지 읽으면 5ms 가 20ms 다(2026-12-07 실측)."""
    clause, d = tracker.archive_visible(day)
    rows = conn.execute("SELECT id, title, state, updated, CASE WHEN state IN ('open','doing') THEN body END, resv_at"
                        " FROM issue_task WHERE 1=1" + clause, (d,)).fetchall()
    works = _work_index(conn) if any(r[2] == "done" for r in rows) else {}       # 일 색인 한 번(2.6k 건 59ms) — 닫힌 처음 이슈의 낱말(이슈 #20134 판단 49)
    out = []
    for r in rows:
        iid, title = int(r[0]), r[1] or ""
        state = (workspan.pill_word(works[iid], iid) if r[2] == "done" and iid in works else None) \
            or reserve.state_word({"state": r[2], "body": r[4], "resv_at": r[5]})
        out.append(Item(f"i:{iid}", "rec", "issue", title, "", f"#{iid} · {state}" if state else f"#{iid}",
                        f"/issues/{iid}", None, r[3]))
    return out


def screen_items():
    """관제소 화면 항목(키 `a:<경로>`, 종류 act). 메뉴 밖 화면 「프로젝트」(이슈 #2348 판 2 — 메뉴에서 빠져 검색 창이
    입구다)와 고치기 화면 「내 메뉴」 항목을 끝에 더한다(이슈 #1647 설계 6.4 끝 — 0칸에서도. 팔레트 화면 목록에는
    넣지 않는다). 묶음 꼬리는 그 화면이 든 묶음의 지금 이름이다(`ui.group_label_of`, 이슈 #20514 판단 62)."""
    rows = hotkeys.screens()
    out, seen = [], set()
    fnames = ui.factory_names()
    for p, label, _g in rows:
        if p in seen:
            continue
        seen.add(p)
        group = ui.group_label_of(p)
        out.append(Item(f"a:{p}", "act", "screen", label, p, group, p))
        # 바꾼 화면은 공장 이름으로도 찾힌다(이슈 #20485 판 3 판단 7·62) — 「지금 → 이슈」 꼴의 별칭 항목
        if fnames.get(p) not in (None, label):
            out.append(Item(f"a:{p}#공장", "act", "screen", f"{fnames[p]} → {label}", p, group, p))
    # 프로젝트는 메뉴에 서지 않는다(이슈 #2348 판 2) — 입구는 이 행과 상세 머리 「모든 프로젝트」 줄이다. 화면 모듈
    # (`projects`)을 import 하지 않도록 아래 「내 메뉴」처럼 글자로 적는다.
    if "/projects" not in seen:
        out.append(Item("a:/projects", "act", "screen", "고객과 프로젝트", "/projects", ui.group_label_of("/projects"), "/projects"))
    # 메뉴 밖 화면(이슈 #20436 토큰 사용량) — 검색 창이 입구다. 목록은 팔레트와 같은 `hotkeys.search_only()`
    out += [Item(f"a:{p}", "act", "screen", label, p, group, p) for p, label, group in hotkeys.search_only() if p not in seen]
    # 「지금」은 이슈 화면으로 합쳐 메뉴에서 빠졌다(#20145 판 2 판단 45) — 손에 밴 「지금」으로 찾으면 이슈가 나온다.
    if "/issues" in seen:
        out.append(Item("a:/issues#지금", "act", "screen", "지금 → 이슈", "/issues", ui.group_label_of("/issues"), "/issues"))
    # 경로 글자는 `mymenu_page.PATH` 와 같다 — 이 모듈이 화면 모듈을 import 하지 않도록 글자로 적고 시험이 같은지 잰다.
    out.append(Item("a:/settings/menu", "act", "screen", "내 메뉴", "/settings/menu", "설정", "/settings/menu"))
    # 설정 화면의 카드 하나(이슈 #20433) — 화면 이름만으로는 「탭」으로 찾을 수 없다. 약어 둘은
    # 이름 앞머리에 두어야 한다 — 뒤에 있으면 머리글자가 같은 코드 이름(`massDeployInfo`)에 밀려 「전체」 목록에서
    # 잘린다(사본 콘솔 실측).
    card = "/settings#sec-desk"
    out.append(Item(f"a:{card}", "act", "screen", "데스크톱 창 — 탭으로 · 한 화면씩", "/settings", "설정", card))
    out += [Item(f"a:{card}:{w}", "act", "screen", f"{w} → 데스크톱 창", "/settings", "설정", card) for w in ("MDI", "SDI")]
    return out


# ── 관제소 문서(이슈 #2203) ──────────────────────────────────────────────────────
#
# 문서 제목만 싣는다(계획 Task 6 결정, 문서 설계 6.3). 제목은 첫 글자부터 떠야 하고 본문 색인을 못 읽을 때도 나와야
# 한다. 절 머리는 본문 색인의 등급 0·1 이 이미 낸다 — 여기에도 실으면 같은 키의 행이 두 기여자에서 겹쳐 온다. 매뉴얼
# 제목은 싣지 않는다(본문 색인의 첫 단계 절이 문서 행 몫을 한다).

def doc_items(root):
    """관제소 문서 항목(키 `doc:<파일>`, 종류 doc, 갈래 = 묶음 키, 위치 = 종류 낱말)."""
    groups, _why = docs_page.hub_groups(docs_page.console_docs(root), root)
    out = []
    for group, mine in groups:
        word = group.get("word") or "문서"
        for d in mine:
            out.append(Item(f"doc:{d['name']}", "doc", group["key"], d["title"], "", word,
                            docs_page.doc_href(d["name"])))
    return out


def _docs_version():
    """문서 폴더의 서명 — 문서 이름과 파일 서명(`(mtime_ns, size, ino)`), 목록표 서명. 같으면 다시 읽지 않는다.
    폴더를 못 읽으면 예외(지난 항목을 그대로 두고 오류를 단다 — 「없음」과 「못 봤음」을 가른다)."""
    root = docs_page.index_root()
    bits = []
    for name in sorted(os.listdir(root)):
        try:
            st = os.stat(os.path.join(root, name))
        except OSError:
            continue
        bits.append(f"{name}:{st.st_mtime_ns}:{st.st_size}:{st.st_ino}")
    return f"{root}|" + "|".join(bits)


# ── 밖 자리 ────────────────────────────────────────────────────────────────────

def _display(abspath):
    home = os.path.expanduser("~")
    if abspath == home or abspath.startswith(home + os.sep):
        return "~" + abspath[len(home):]
    return abspath


def _skip_abs():
    """밖 자리에서 늘 빼는 관제소 기계 자리(실제 경로) — 본문 색인 폴더와 화면 조각 캐시 폴더. 캐시 폴더는 해시 이름
    파일(`ss3-….json` 등)이 몇 분마다 새로 생겨 그때마다 이름 색인 전체를 다시 짓게 했다(이슈 #2147 실측: 6분에 두 번).
    사본 콘솔이어도 라이브 캐시 폴더는 뺀다."""
    return {os.path.realpath(p) for p in (config.SEARCH_DIR, fragcache.CACHE_DIR, fragcache.LIVE_CACHE_DIR) if p}


def _scan_dir(name, root, root_real, rel, here, skip_abs, secret_paths, secret_names):
    """디렉터리 하나의 이름순 칸 → [("d", 상대 경로) | ("f", 항목)]. 못 읽으면 None."""
    try:
        it = os.scandir(here)
    except OSError:
        return None
    with it:
        ents = sorted(it, key=lambda e: e.name)
    out = []
    for e in ents:
        r = f"{rel}/{e.name}" if rel else e.name
        try:
            if e.is_symlink():
                continue
            if e.is_dir(follow_symlinks=False):
                if e.name in SKIP_DIRS or r in SKIP_REL or os.path.join(here, e.name) in skip_abs:
                    continue
                if fileview.is_secret(os.path.join(here, e.name), e.stat(follow_symlinks=False),
                                      paths=secret_paths, names=secret_names, top=not rel):
                    continue
                out.append(("d", r))
                continue
            if not e.is_file(follow_symlinks=False) or os.path.splitext(e.name)[1].lower() in SKIP_EXT:
                continue
            st = e.stat(follow_symlinks=False)
            if fileview.is_secret(os.path.join(here, e.name), st, paths=secret_paths, names=secret_names,
                                  top=not rel):
                continue
        except OSError:
            continue
        disp = _display(os.path.join(root, r))
        out.append(("f", Item(f"x:{name}:{r}", "file", name, e.name, disp, disp,
                              "/f/" + urllib.parse.quote(name, safe="") + "/" + urllib.parse.quote(r),
                              None, int(st.st_mtime), st.st_size, name)))
    return out


def walk_place(name, root, *, cap=PLACE_CAP, dirs=None, seen=None):
    """자리 하나를 걷는다 → (항목, 잘렸나). 심볼릭 링크는 따라가지도 넣지도 않는다(`/f/` 가 링크를 403 으로
    막는다). 늘 빼는 디렉터리 이름(`SKIP_DIRS`)과 자리 기준 경로(`SKIP_REL`)는 들어가지 않는다.

    `dirs`(지난 걷기의 디렉터리 표, (자리, 실제 경로) → ((inode, mtime_ns), 칸))를 주면 mtime 이 그대로인 디렉터리는 다시
    읽지 않고 지난 칸을 쓴다(이슈 #2147) — 이름이 들고 나거나 바뀌면 그 디렉터리의 mtime 이 바뀐다. 그 칸의 파일 시각·
    크기는 지난 값으로 남는다(부르는 쪽이 `PLACE_META_REBUILD_SEC` 마다 `dirs` 없이 걸어 따라간다). 자리 뿌리는 늘 다시
    읽는다 — 뿌리 바로 아래 파일의 비밀 판정은 권한 비트(`top`)를 보는데 chmod 는 디렉터리 mtime 을 안 바꾼다. `seen` 을
    주면 이번에 본 디렉터리를 같은 꼴로 거기 적는다(다음 걷기의 `dirs`). 나오는 항목과 순서는 `dirs` 유무와 같다."""
    out, stack = [], [""]
    skip_abs = _skip_abs()
    # 비밀 그물은 `/f/`·미리보기와 같은 표 하나다(`fileview.is_secret`, #1409 결정 이력 60)
    secret_paths, secret_names = fileview._secret_paths(), fileview.secret_names()
    try:
        root_real = os.path.realpath(root)
        if not os.path.isdir(root_real):
            return out, False
    except OSError:
        return out, False
    while stack:
        rel = stack.pop()
        here = os.path.join(root_real, rel) if rel else root_real
        ents = None
        try:
            st = os.lstat(here)
        except OSError:
            continue
        sig = (st.st_ino, st.st_mtime_ns)
        if rel and dirs is not None:
            got = dirs.get((name, here))
            if got is not None and got[0] == sig:
                ents = got[1]
        if ents is None:
            # 서명은 읽기 **전에** 잰다 — 읽는 사이 바뀌면 다음 걷기에서 서명이 달라 다시 읽는다
            ents = _scan_dir(name, root, root_real, rel, here, skip_abs, secret_paths, secret_names)
            if ents is None:
                continue
            if time.time_ns() - st.st_mtime_ns < DIR_FRESH_NS:
                # 막 바뀐 디렉터리 — 같은 시각 눈금 안에서 한 번 더 바뀌면 mtime 이 그대로일 수 있어 다음에도 다시 읽는다
                sig = None
        if seen is not None:
            seen[(name, here)] = (sig, ents)
        for tag, v in ents:
            if tag == "d":
                stack.append(v)
                continue
            if len(out) >= cap:
                return out, True
            out.append(v)
    return out, False


def place_items(places, *, cap=PLACE_CAP, dirs=None, seen=None):
    """자리 표(이름 → 절대 경로) → (항목, 잘린 자리 이름 목록). `dirs`·`seen` 은 `walk_place` 와 같다."""
    out, cut = [], []
    for name, root in sorted(places.items()):
        got, trimmed = walk_place(name, root, cap=cap, dirs=dirs, seen=seen)
        out += got
        if trimmed:
            cut.append(name)
    return out, cut


# ── 브랜치·워크트리 새 파일(이슈 #1722 D8) ────────────────────────────────────────

def change_items(man, develop, develop_paths):
    """변경분 목록(`branchsearch.Manifest`) → 새 파일 이름 항목. 브랜치는 `A`, 워크트리는 `?`·`A` 이고 `develop_paths`
    (develop `develop` 의 추적 경로)에 없는 경로만 — 바뀐 파일(`M`)은 develop 이름 행이 이미 나온다. 경로마다 항목 하나,
    그 경로를 넣은 자리들을 `places`(줄 칸 없음, `branchsearch.place_order` 로 대표가 맨 앞)로 단다. 열쇠 `bf:<경로>`,
    여는 곳·시각은 대표 자리의 것이다."""
    by_path = {}
    for slot in man.slots:
        new = ("?", "A") if slot.get("kind") == "worktree" else ("A",)
        for path, f in (man.files.get(slot["slot"]) or {}).items():
            if f.get("st") in new and path not in develop_paths:
                by_path.setdefault(path, []).append(branchsearch.place(slot, path, man))
    out = []
    for path in sorted(by_path):
        places = sorted(by_path[path], key=branchsearch.place_order)
        out.append(Item(branchsearch.file_key(path), "file", branchsearch.BRANCH_SUB, _base(path), path, path,
                        places[0]["href"], None, places[0]["when"], None, "", tuple(places)))
    return out


def _changes_version(cache, memo):
    """`edge-changes` 의 버전 — develop SHA 와 (경로, 자리 이름·종류·커밋·ref) 줄들의 서명. ref 를 넣는 것은 워크트리가 같은
    HEAD 의 다른 브랜치로 바뀌면(또는 detach) 링크가 바뀌어서다. 워크트리 파일의 수정 시각은
    넣지 않는다(결정 1722.8 — 60초마다 이름 색인 전체를 다시 짓지 않게). 항목은 `cache["changes-items"]` 에 둔다.
    이름 원천은 5초마다 돌므로 목록 객체(`load_manifest` 는 파일이 그대로면 같은 객체)와 develop 이 그대로면 지난
    계산을 쓰고, develop 경로 목록(`ls-tree`)은 develop SHA 마다 한 번 읽는다."""
    man = branchsearch.load_manifest()
    if man is None:
        raise FileNotFoundError("브랜치 변경분 목록이 아직 없다(색인기 changes 원천이 짓는다)")
    develop = _develop(cache)[1]
    seen = memo.changes_seen
    if seen is not None and seen[0] is man and seen[1] == develop:
        cache["changes-items"] = seen[2]
        return seen[3]
    if memo.edge_paths is None or memo.edge_paths[0] != develop:
        memo.edge_paths = (develop, frozenset(p for p, _size in _edge_ctx(cache)[2]))
    items = change_items(man, develop, memo.edge_paths[1])
    lines = sorted(f"{it.path}\t{p['label']}\t{p['kind']}\t{p.get('sha') or ''}\t{p.get('ref') or ''}" for it in items for p in it.places)
    ver = hashlib.sha1("\n".join([develop, *lines]).encode("utf-8")).hexdigest()
    memo.changes_seen = (man, develop, items, ver)
    cache["changes-items"] = items
    return ver


# ── 원천 표와 회차 ─────────────────────────────────────────────────────────────

class Memo:
    """원천마다 마지막 (버전, 항목). 색인기 스레드 하나가 들고 산다(`indexer._NAMES`)."""

    def __init__(self):
        self.parts = {}            # 이름 → Part
        self.segs = {}             # 이름 → `nameindex.Segment` — 갈래 항목 목록 객체가 그대로인 동안 다시 쓴다(이슈 #2150)
        self.place_at = None       # 밖 자리를 마지막으로 걸은 시각(monotonic)
        self.built = 0             # 지은 회수(시험·쪽지용)
        self.built_at = None       # 마지막으로 지은 시각(monotonic)
        self.edge_paths = None     # (develop SHA, 그 추적 경로 집합) — `edge-changes` 가 develop 에 있는 경로를 뺀다
        self.changes_seen = None   # (목록 객체, develop SHA, 항목, 버전) — `_changes_version`
        self.place_dirs = None     # 밖 자리 디렉터리 표 — `walk_place` 의 `dirs`(이슈 #2147)
        self.place_full_at = None  # 밖 자리를 디렉터리 표 없이 다 읽은 마지막 시각(monotonic)
        self.tracker = None        # 이슈 갈래가 들고 사는 tracker 읽기 연결 `{"ident", "conn", "token"}`(이슈 #2147)
        self.issues_seen = None    # (연결 표, data_version, 일지 끝 번호, 오늘, 버전) — `_issues_version`


def _develop(cache):
    """(spec, develop SHA) — 회차마다 한 번 읽는다. 실패도 기억해 같은 회차의 다른 원천이 같은 이유로 실패한다."""
    if "edge" not in cache:
        try:
            cache["edge"] = _head("edge")
        except Exception as e:                                   # noqa: BLE001
            cache["edge"] = e
    got = cache["edge"]
    if isinstance(got, Exception):
        raise got
    return got


def _edge_ctx(cache):
    spec, sha = _develop(cache)
    if "edge-rows" not in cache:
        cache["edge-rows"] = ls_tree(spec["path"], sha)
    return spec, sha, cache["edge-rows"]


def _repo_ctx(cache, key):
    """(spec, HEAD SHA) — 등록 저장소(`edge` 말고) 하나를 회차마다 한 번 읽는다."""
    ck = f"repo:{key}"
    if ck not in cache:
        spec, sha = _head(key, "HEAD")
        cache[ck] = (spec, sha)
    return cache[ck]


def _version(name, cache, memo, now, tconn):
    """원천의 지금 버전 — 지난 회차와 같으면 항목을 다시 만들지 않는다. None 은 「늘 다시 읽고 견준다」."""
    if name in ("edge-files", "ddl", "config"):
        return _develop(cache)[1]
    if name == "edge-symbols":
        try:
            develop = _develop(cache)[1]
        except Exception:                                        # noqa: BLE001 — develop 을 못 읽어도 낡은 파일로
            develop = None
        got = edge_symbol_file(develop)
        if got is None:
            raise FileNotFoundError("심볼 색인이 아직 없다(색인기 symbols 원천이 짓는다)")
        try:
            st = os.stat(got[0])
        except OSError as e:
            raise FileNotFoundError(str(e)) from e
        cache["symfile"] = got
        return f"{got[1]}:{st.st_mtime_ns}:{st.st_size}:{develop}"
    rp = repo_part(name)
    if rp:
        return _repo_ctx(cache, rp[0])[1]
    if name == "places":
        if memo.place_at is not None and now - memo.place_at < PLACE_EVERY_SEC and "places" in memo.parts \
                and memo.parts["places"].error is None:
            return memo.parts["places"].version
        return f"walk:{now}"
    if name == "edge-changes":
        return _changes_version(cache, memo)
    if name == "issues":
        return _issues_version(tconn, memo)
    if name == "docs":
        return _docs_version()
    return None                                                  # screens


ISSUE_JOURNAL_TBLS = ("issue", "issue+logs")


def _issues_version(conn, memo):
    """이슈 갈래의 버전(이슈 #2147) — 지난 회차 뒤 tracker 에 이슈 행 쓰기가 없었으면 지난 버전을 그대로 내어 이슈 표를 안
    읽는다. 견주는 것은 오래 사는 연결의 `PRAGMA data_version`(어느 표든 남이 커밋하면 바뀐다)과 바뀜 일지
    `search_journal`(이슈 #2142 — `issue` 표의 INSERT·UPDATE·DELETE 는 트리거가 빠짐없이 적는다) 뒤쪽이다. 보관 절
    (`archive_visible`)이 오늘 날짜를 보므로 날이 바뀌어도 새 버전이다. 일지가 없거나(옛 DB) 잘려 틈이 보이거나 연결이
    갈렸으면 새 버전 — 다시 읽고 견준다. 견줄 수 없는 연결(시험 대역)이면 None(「늘 다시 읽고 견준다」)."""
    try:
        dv = conn.execute("PRAGMA data_version").fetchone()[0]
    except (AttributeError, sqlite3.Error):
        return None
    w = memo.tracker
    token = w["token"] if w is not None and w["conn"] is conn else f"c{id(conn)}"
    day = tracker.today_str()
    seen = memo.issues_seen
    if seen is not None and seen[0] == token and seen[1] == dv and seen[3] == day:
        return seen[4]
    try:
        row = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'search_journal'").fetchone()
        head = row[0] if row else 0
        hit = None
        if seen is not None and seen[0] == token and seen[3] == day and seen[2] is not None and head >= seen[2]:
            hit = conn.execute(
                "SELECT 1 FROM search_journal WHERE seq > ? AND seq <= ? AND tbl IN (?, ?) LIMIT 1",
                (seen[2], head, *ISSUE_JOURNAL_TBLS)).fetchone()
            low = conn.execute("SELECT min(seq) FROM search_journal").fetchone()[0]
            gap = head > seen[2] and (low is None or low > seen[2] + 1)
            if hit is None and not gap:
                memo.issues_seen = (token, dv, head, day, seen[4])
                return seen[4]
    except sqlite3.OperationalError:                             # 일지 표가 없는 옛 DB
        memo.issues_seen = None
        return None
    ver = f"j:{token}:{head}:{day}:{dv}"
    memo.issues_seen = (token, dv, head, day, ver)
    return ver


def _tracker_conn(memo):
    """이슈 갈래의 tracker 읽기 전용 연결 — memo 가 들고 산다(회차마다 열면 스키마를 다시 읽는다, 이슈 #2147). 파일이
    갈렸으면(경로·inode) 새로 연다. 쓰기는 없고 회차 사이 읽기 트랜잭션을 쥐지 않는다(sqlite3 는 SELECT 에 트랜잭션을
    열지 않는다)."""
    path = tracker.DB_PATH
    st = os.stat(path)
    ident = (path, st.st_dev, st.st_ino)
    w = memo.tracker
    if w is not None and w["ident"] == ident:
        return w["conn"]
    _drop_tracker(memo)
    memo.tracker = {"ident": ident, "conn": _tracker_ro(), "token": f"{os.getpid()}:{time.monotonic_ns()}"}
    return memo.tracker["conn"]


def _drop_tracker(memo):
    w, memo.tracker = memo.tracker, None
    if w is not None:
        try:
            w["conn"].close()
        except sqlite3.Error:
            pass


def _items(name, cache, tconn):
    """원천 하나의 (항목, 쪽지)."""
    if name == "edge-files":
        spec, sha, rows = _edge_ctx(cache)
        return repo_files("edge", spec["base"], rows), None
    if name == "ddl":
        spec, sha, rows = _edge_ctx(cache)
        return ddl_items(spec["base"], sha, rows, lambda p: _show(spec["path"], sha, p)), None
    if name == "config":
        spec, sha, rows = _edge_ctx(cache)
        return config_items(spec["base"], rows, lambda p: _show(spec["path"], sha, p)), None
    if name == "edge-symbols":
        path, sha, stale = cache["symfile"]
        ix = symbols.load(path)
        if ix is None:
            raise FileNotFoundError(path)
        base = (config.merge_repo("edge") or {}).get("base", "develop")
        return symbol_items("edge", base, sha, ix.rows, stale=stale), ({"ref": sha} if stale else None)
    rp = repo_part(name)
    if rp and rp[1] == "files":
        spec, sha = _repo_ctx(cache, rp[0])
        return repo_files(rp[0], spec["base"], ls_tree(spec["path"], sha),
                          skip=CLAUDE_SKIP, copy=CLAUDE_COPY), None
    if rp:
        spec, sha = _repo_ctx(cache, rp[0])
        rows = python_defs(spec["path"], sha, skip=CLAUDE_SKIP + CLAUDE_COPY)
        return symbol_items(rp[0], spec["base"], sha, rows), None
    if name == "issues":
        return issue_items(tconn), None
    if name == "screens":
        return screen_items(), None
    if name == "docs":
        return doc_items(docs_page.index_root()), None
    if name == "places":
        memo, now = cache["memo"], cache["now"]
        full = memo.place_dirs is None or memo.place_full_at is None \
            or now - memo.place_full_at >= PLACE_META_REBUILD_SEC
        seen = {}
        got, cut = place_items(fileview.places(), dirs=None if full else memo.place_dirs, seen=seen)
        memo.place_dirs = seen
        if full:
            memo.place_full_at = now
        return got, ({"cut": cut} if cut else None)
    if name == "edge-changes":
        return cache["changes-items"], None
    raise KeyError(name)


def refresh(memo, *, now=None, conn_factory=None):
    """원천을 한 번씩 본다 → 바뀐 원천이 있었나(참이면 색인을 다시 지을 것). 실패한 원천은 지난 항목을 그대로
    두고 `error` 를 남긴다 — 한 원천의 실패가 다른 원천이나 색인을 막지 않는다."""
    now = time.monotonic() if now is None else now
    cache, changed = {"memo": memo, "now": now}, False
    tconn, own = None, False
    want = parts()
    for gone in [n for n in memo.parts if n not in want]:
        del memo.parts[gone]
        changed = True
    try:
        for name in want:
            old = memo.parts.get(name)
            t0 = time.monotonic()
            try:
                if name == "issues" and tconn is None:
                    if conn_factory is not None:
                        tconn, own = conn_factory(), True
                    else:
                        tconn = _tracker_conn(memo)
                ver = _version(name, cache, memo, now, tconn)
                if old is not None and old.error is None and ver is not None and ver == old.version:
                    continue
                items, note = _items(name, cache, tconn)
                if name == "places":
                    memo.place_at = now
            except Exception as e:                               # noqa: BLE001 — 원천 하나의 실패는 그 원천만
                if name == "issues" and not own:
                    _drop_tracker(memo)                          # 망가진 연결이면 다음 회차가 새로 연다
                    memo.issues_seen = None
                memo.parts[name] = Part(old.version if old else None, old.items if old else [],
                                        f"{type(e).__name__}: {e}", round((time.monotonic() - t0) * 1000, 1),
                                        old.note if old else None)
                continue
            ms = round((time.monotonic() - t0) * 1000, 1)
            if name in META_ONLY_PARTS and old is not None and old.error is None and old.items != items \
                    and _same_names(old.items, items) and memo.built_at is not None \
                    and now - memo.built_at < PLACE_META_REBUILD_SEC:
                # 시각·크기만 바뀌었다 — 지난 항목을 그대로 두어 다시 짓지 않는다(위 PLACE_META_REBUILD_SEC). 제목·상태(loc)·
                # 이름·경로가 바뀌거나 항목이 들고 나면 `_same_names` 가 거짓이라 바로 다시 짓는다
                memo.parts[name] = Part(ver, old.items, None, ms, note)
                continue
            if old is None or old.items != items:
                changed = True
            else:
                items = old.items                                # 버전만 바뀌고 항목이 같다 — 같은 목록 객체라 조각을 다시 쓴다
            memo.parts[name] = Part(ver, items, None, ms, note)
    finally:
        if tconn is not None and own:
            tconn.close()
    return changed


def _same_names(a, b):
    """두 항목 목록이 시각·크기 말고는 같은가(키·이름·경로·주소·자리)."""
    if len(a) != len(b):
        return False
    return all(x._replace(when=None, size=None) == y._replace(when=None, size=None) for x, y in zip(a, b))


def _tracker_ro():
    path = tracker.DB_PATH
    if not os.path.exists(path):
        raise FileNotFoundError(f"tracker DB 가 없다: {path}")
    conn = sqlite3.connect(f"file:{urllib.parse.quote(path)}?mode=ro", uri=True, timeout=5)
    return conn


def all_items(memo):
    out = []
    for name in parts():
        p = memo.parts.get(name)
        if p is not None:
            out += p.items
    return out


def build(memo, *, asof):
    """원천 항목 전부로 색인을 짓고 게으른 표까지 채운다(내걸기는 부르는 쪽). `info` 에 원천별 개수·오류·낡은 심볼
    SHA 를 단다 — 흘려보내기가 신선도 안내에 읽는다."""
    segs, want = [], parts()
    for gone in [n for n in memo.segs if n not in want or n not in memo.parts]:
        del memo.segs[gone]                                      # 갈래가 빠졌으면 조각도 버린다
    for name in want:
        p = memo.parts.get(name)
        if p is None:
            continue
        seg = memo.segs.get(name)
        if seg is None or seg.src is not p.items or seg.copy_places != frozenset(COPY_PLACES):
            seg = memo.segs[name] = nameindex.Segment(p.items, copy_places=COPY_PLACES).warm()
        segs.append(seg)
    ix = nameindex.NameIndex(segments=segs, built_at=time.time(), asof=asof, copy_places=COPY_PLACES).warm()
    ix.info = summary(memo)
    memo.built += 1
    memo.built_at = time.monotonic()
    return ix


def summary(memo):
    out = {}
    for name in parts():
        p = memo.parts.get(name)
        if p is None:
            continue
        row = {"items": len(p.items), "ms": p.ms}
        if p.error:
            row["error"] = p.error
        if p.note:
            row.update(p.note)
        out[name] = row
    return out
