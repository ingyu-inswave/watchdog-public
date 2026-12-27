"""briefing — 일일 브리핑의 사실 수집·렌더·발행 층(이슈 #559 Task 1+2).

관제소(watchdog)에 평일 «개시»(직전 마감 이후 성과 + 오늘 제안)와 평일
«마감»(오늘 성과와 평가) 브리핑을 세우는 3단 파이프라인 중 **1·3단이 여기 산다**
(시각은 관제소 배치 화면 `/batch` 가 정본이다)
(2단은 세션이 직접 쓰는 `note.json` — 이 파일 밖).

    1. `briefing.py collect --slot <close|open>` → 사실을 잰다      (Task 1)
    2. 세션이 사실을 읽고 판단을 `briefing.py note --slot <...>` 의 표준 입력으로 보낸다
    3. `briefing.py publish --slot <...>` → HTML 리포트 + 폰 알림    (Task 2)

배치 세션은 셋을 `bin/briefing` 으로 콘솔에 시킨다(이슈 #20676) — DB 와 산출물은 콘솔이 도는 PC 의 것이다.

콘솔 라우트(`/briefing/<날짜>/<슬롯>` — `gscreens.py`)·비서 「브리핑」 줄
(`assist.py`)·배치 등록(`gjobs.py`)은 이 파일의 몫이 아니다. `collect` 가 쓰는
`facts.json` 의 스키마는 그 파일들과 `publish` 모두의 계약이라 필드를 함부로
늘리거나 줄이지 않는다.

**표준 라이브러리만** — watchdog 전체 규칙 그대로(`CLAUDE.md`), 서드파티 금지.

**`~/.watchdog/tracker.db` 연결은 갈린다.** `collect` 는 항상 읽기 전용을
연다(`_connect_ro`) — 관제소 워커·훅·세션이 함께 쓰는 살아 있는 파일이라
쓰기 핸들 하나가 곧 잠금 경합이고, 집계는 아무것도 쓸 이유가 없다
(`ai_sessions.search_sessions`·`state_backup` 이 이미 쓰는 `mode=ro` 와 같은
관용구). `publish` 는 알림 원장에 적재하려고 `tracker.connect()`(쓰기)를
쓴다 — 집계 경로의 읽기 전용 연결을 쓰기로 바꾸지 않는다.

**이슈 분모는 표가 아니라 뷰 `issue_task`**(`kind <> 'idea'`) — 콘솔 화면이
전부 이 뷰를 읽는다. 단, `session_event`/`batch_run` 이 가리키는 **특정 id 의
제목**을 조회할 때는 `tracker.get`(단건, `WHERE id=?`)을 쓴다 — 그 이벤트가
가리키는 이슈가 조각(kind='idea')이어도 제목을 잃으면 안 되기 때문이다
(`recent.py:_titles` 와 같은 이유).

**리포트 HTML 에 `<script>`·이벤트 핸들러 속성이 있으면 안 된다** — 콘솔과
같은 오리진에서 `REPORT_VIEW_HEADERS`/`REPORT_CSP`(`issue_report.py`) 아래
서빙된다. 로그·제목·커밋 제목처럼 사람·도구가 쓴 자유 문자열은 전부 `_esc`
(=`html.escape`)를 거친다 — `console.py` 리포트(와 #742 에서 걷은 옛 야간 리포트)와
같은 규율.

**알림은 `notify.emit_detail(...)` 만 부른다** — `publish.publish()` 를 직접
부르지 않는다(그물: `tests/test_notify_net.py`). 우회하면 그 알림은 알림함에
안 남고 조용시간·음소거·중복 억제도 안 탄다.
"""
import argparse
import datetime
import html
import json
import os
import re
import subprocess
import sys
import tempfile

# 스크립트로 돌 때(배치 잡 `day-open`·`day-close` 의 세션이 `python3 <배포 사본>/plugins/google/briefing.py …`
# 로 부른다) 관제소 루트(`tools/watchdog`)를 핵심 import 앞에 얹는다. 콘솔·테스트 프로세스에서는 이미 있다.
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import briefing_paths  # noqa: E402
import config  # noqa: E402
import notify  # noqa: E402
import askcopy  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
import wdhome  # noqa: E402
import claudedirs  # noqa: E402

FACTS_SCHEMA = 2

# 목록 상한(종류마다 20건) — 넘치면 `counts` 가 진실을 든다. `counts` 는 항상
# 자르기 **전** 전체 건수로 채운다.
LIST_CAP = 20

# 하루치 이벤트/이슈를 다 담기엔 넉넉한 상한 — 실제 상한은 아래에서 파이썬
# 쪽 시각 필터(`until`)로 다시 자른다. `tracker.events` 는 하한(`since`)만
# 받고 상한을 안 받는다.
_EVENTS_FETCH_CAP = 5000

# 산출물 자리의 정본은 `briefing_paths`(Task 3) 다 — gscreens.py(옛 console.py)·`assist.briefing_row` 가
# 리포트를 **읽을** 때 보는 그 모듈과 같은 `BRIEFING_DIR`/`slot_dir` 를 써야
# 테스트 격리(`_isolate_briefing_dir` — 판 G 부터 google `tests/isolate.py`, 옛 루트 conftest)가
# 이 모듈에도 닿는다. 여기서 따로 선언하면(예전엔 그랬다) 그 격리가 안
# 닿아 테스트가 라이브 `~/.watchdog/briefing/` 에 쓴다(리뷰 Critical, 실측:
# `facts.json` 이 실제로 오염됐다) — 그래서 `briefing_paths` 를 **모듈**로
# import 해 매 호출마다 그 모듈의 현재 속성을 본다(`from ... import
# BRIEFING_DIR` 로 이름만 떼 오면 import 시점 값에 얼어붙어 monkeypatch 를
# 무력화한다).

# 워크트리 아카이브 — `worktree_archive.ARCHIVE_DIR` 과 같은 경로 상수를
# **이 모듈이 다시 선언한다**(그 모듈을 import 하지 않는다 — 읽기만 하는
# 이 파일이 삭제·정리 기능까지 지닌 모듈에 의존할 이유가 없다). 테스트는
# 이 이름을 직접 monkeypatch 한다.
WORKTREE_ARCHIVE_DIR = wdhome.path("worktree-archive")

# 휴일 가드·데이터 — **항상 홈 절대경로**로 연다(워크트리에서 실행해도 같은
# 파일을 봐야 한다). `config.CLAUDE_HOME_PATH` 는 `WATCHDOG_CLAUDE_HOME` 로
# 워크트리 경로를 가리킬 수 있어 여기 쓰면 안 된다 — `holiday_guard.py` 자신도
# 같은 이유로 `Path.home()` 을 쓴다.
HOLIDAY_GUARD = os.path.expanduser("~/.claude/tools/holidays/holiday_guard.py")
HOLIDAYS_YAML = os.path.expanduser(
    "~/.claude/tools/holidays/korean-holidays.yaml")

# git 두 곳(브리프 원문 verbatim) — `ref` 는 그 저장소의 기준 브랜치.
REPOS = (("EdgeSquare", "~/git/EdgeSquare", "develop"),
         ("claude-home", "~/.claude", "main"))

# git 작성자 필터 — 메일과 이름 둘 다 잡아야 한다(스쿼시 머지·워크트리 커밋이 한글
# 작성자로 남는다). `--author` 는 여러 번 주면 OR. 값은 site.toml `[me]` 다(이슈 #1051).
# 둘 다 비면 git 활동을 안 모은다(`_all_repo_git_facts`) — 필터 없는 `git log` 는 남의 커밋까지 센다.
AUTHOR_FILTERS = tuple(f"--author={v}" for v in (config.ME_EMAIL, config.ME_NAME) if v)


# 프로젝트 메모리 색인 — `⏸`·`잔여` 줄이 「너만 풀 수 있는 것」의
# 근거다(이슈 #602). `REPOS` 의 저장소마다 하나(이슈 #1051 — 경로에서 Claude 프로젝트 슬러그를
# 짓는다). `WATCHDOG_MEMORY_INDEXES`(os.pathsep 구분)로 덮고,
# 테스트는 conftest 전역 autouse 가 없는 경로로 끊는다. 읽는 코드는 이
# 이름을 호출 시점에 모듈 속성으로 본다.
_MEMORY_INDEX_DEFAULTS = tuple(
    f"~/.claude/projects/{claudedirs.project_slug(path)}/memory/MEMORY.md" for _l, path, _r in REPOS)


def _memory_indexes_from_env(env):
    raw = env.get("WATCHDOG_MEMORY_INDEXES")
    if raw:
        return tuple(p for p in raw.split(os.pathsep) if p)
    return tuple(os.path.expanduser(p) for p in _MEMORY_INDEX_DEFAULTS)


MEMORY_INDEXES = _memory_indexes_from_env(os.environ)

# claude-home 자동 동기화 커밋 제외 패턴 — 제목이 `auto-sync(` 로 시작하거나
# `sync <호스트>:` 꼴. 안 빼면 활동량이 부푼다.
_AUTO_SYNC_RE = re.compile(r"^(?:auto-sync\(|sync [^:]+:)")

# 기계가 스스로 열고 스스로 닫는 이슈의 제목 패턴(옛 nightly.py/docs_stale.py
# 가 쓰던 문자열 그대로 — 두 트랙은 143 으로 옮겨 #742 에서 걷었지만 그 이슈들은
# 트래커에 남는다 — "야간 풀테스트 실패 %s" % day,
# "매뉴얼 낡음 델타 %s" % day, day 는 YYYY-MM-DD). 빼지 않고 `machine: true`
# 로만 표시한다 — 빼면 콘솔 화면과 숫자가 어긋나고, 안 가르면 과장이다.
_MACHINE_TITLE_RE = re.compile(
    r"^(?:야간 풀테스트 실패|매뉴얼 낡음 델타) \d{4}-\d{2}-\d{2}$")

# `wait:merge`/`wait:push` 판정 — 태그는 쉼표로 이어붙인 자유 문자열이라
# 부분 문자열이 아니라 쉼표로 쪼개 정확히 비교한다(`wait:merge-later` 는
# 걸리면 안 된다).
_WAIT_TAGS = {"wait:merge", "wait:push"}

# git log 파싱용 구분자 — 커밋 제목·경로에 나타날 일이 없는 제어문자.
_SEP = "\x1f"

_SHORTSTAT_RE = re.compile(
    r"(\d+) files? changed(?:, (\d+) insertions?\(\+\))?"
    r"(?:, (\d+) deletions?\(-\))?")

_BULLET_RE = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+(.*)")

# 끝난 정황 「흔적 없음」 문턱 — 만든 지 이 일수를 넘긴 이슈만 후보로 올린다.
# 오늘 만든 이슈가 흔적이 없다는 이유로 「닫을 후보」에 오르면 안 된다.
NO_TRACE_MIN_AGE_DAYS = 7

_AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
_ARCHIVE_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-(.+)$")
_MEMORY_MARK_RE = re.compile(r"⏸|잔여")
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
_ISSUE_NO_RE = re.compile(r"#(\d+)")
_MEMORY_TEXT_MAX = 200
# 자른 끝에 걸린 참조 — 알림함(`notifications._CUT_REF_RE`)과 같은 규칙이다.
_CUT_REF_RE = re.compile(r"#\d*$")


# ── 경로 ─────────────────────────────────────────────────────────────────

def today():
    return datetime.date.today().isoformat()


def facts_path(day, slot):
    """집계 산출물 — `briefing_paths.slot_dir` 위에 `facts.json` 만 얹는다.
    디렉터리 자체의 정본은 그 모듈이라 여기서 다시 선언하지 않는다."""
    return os.path.join(briefing_paths.slot_dir(day, slot), "facts.json")


def note_path(day, slot):
    """세션이 쓰는 판단 파일 — `facts_path` 와 같은 디렉터리, 같은 이유로
    `briefing_paths.slot_dir` 위에만 얹는다(경로를 따로 조립하지 않는다)."""
    return os.path.join(briefing_paths.slot_dir(day, slot), "note.json")


def _issue_url(iid):
    return f"{config.OPS_SVC_BASE}/issues/{iid}"


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


# ── 근무일 헬퍼(korean-holidays.yaml, 줄 단위 정규식 — 서드파티 yaml 없음) ──

_HOLIDAY_LINE_RE = re.compile(r"^\s*'?(\d{4}-\d{2}-\d{2})'?\s*:")


def _load_holidays():
    try:
        with open(HOLIDAYS_YAML, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return set()
    out = set()
    for line in text.splitlines():
        m = _HOLIDAY_LINE_RE.match(line)
        if m:
            out.add(m.group(1))
    return out


def is_workday(d):
    """토·일이 아니고 공휴일 목록에 없으면 참. `d` 는 `datetime.date`."""
    if d.weekday() >= 5:
        return False
    return d.isoformat() not in _load_holidays()


def previous_workday(d):
    """`d` **이전**(당일 제외)의 가장 가까운 근무일."""
    cur = d - datetime.timedelta(days=1)
    while not is_workday(cur):
        cur -= datetime.timedelta(days=1)
    return cur


# ── 휴일 가드(subprocess — import 금지, TZ 를 부르는 쪽 프로세스까지 바꾼다) ─

def _run_holiday_guard(timeout=20):
    """(rc, stdout 첫 줄). 테스트는 이 함수를 막는다."""
    p = subprocess.run([sys.executable, HOLIDAY_GUARD], capture_output=True,
                       text=True, timeout=timeout)
    out = (p.stdout or "").strip()
    first_line = out.splitlines()[0] if out else ""
    return p.returncode, first_line


def _holiday_status():
    """(skip, reason, guard) — 계약을 그대로 지킨다: rc==1 이면서 stdout 첫
    줄이 `skip:` 으로 시작할 때만 휴일이다. rc==2(파일 없음)·rc==1인데
    `skip:` 없음(가드가 깨졌다)·예외(타임아웃 등)는 전부 **접지 않고
    진행**한다 — `rc != 0` 으로 접으면 가드가 사라진 날부터 매일이
    공휴일이 되어 브리핑이 조용히 영영 안 온다."""
    try:
        rc, first_line = _run_holiday_guard()
    except Exception as e:                                    # noqa: BLE001
        return False, "", f"error: {e.__class__.__name__}"
    if rc == 1 and first_line.startswith("skip:"):
        return True, first_line[len("skip:"):].strip(), "ok"
    if rc == 0:
        return False, "", "ok"
    if rc == 2:
        return False, "", "missing"
    return False, "", f"broken(rc={rc})"


# ── DB(읽기 전용) ────────────────────────────────────────────────────────

def _connect_ro():
    """`tracker.DB_PATH` 를 읽기 전용으로 연다 — 호출 시점에 그 모듈 속성을
    읽으므로 테스트의 `monkeypatch.setattr(tracker, "DB_PATH", ...)` 가
    그대로 먹힌다."""
    return tracker.connect_ro(busy=5)


# ── done: session_event(close/report) ───────────────────────────────────

def _issue_event_entry(conn, row, with_detail):
    iid = row["issue_id"]
    issue = tracker.get(conn, iid) if iid is not None else None
    if issue:
        title = issue["title"]
    elif iid is None:
        title = "(이슈 없음)"
    else:
        title = "(삭제됨)"
    entry = {"id": iid, "title": title, "at": row["at"]}
    if with_detail:
        entry["detail"] = row["detail"] or ""
    else:
        entry["machine"] = bool(issue and _MACHINE_TITLE_RE.match(title))
        # 종료 유형(이슈 #703 Task 7) — `tracker.get` 이 이미 이슈 행 전체를
        # 읽어 온 참이라(바로 위 `issue` 변수) `end_kind` 는 새 쿼리 없이
        # 공짜다. 삭제된 이슈(issue is None)는 ""(=미상 갈래) — 다른 값으로
        # 추측하지 않는다.
        entry["end_kind"] = issue["end_kind"] if issue else ""
    return entry


def _closed_rows(conn, since, until):
    """`session_event` `kind='close'`, 창 [since, until). `launch`·
    `auto_launch`·`attach`·`cleanup`·`batch_run` 은 안 센다 — `recent.py:_rows`
    가 이미 같은 이유로 같은 선택을 했다.

    각 행에 `end_kind`(위 `_issue_event_entry`, 공짜)와 **그 이슈의 최신
    `issue_report.verdict`**(이슈 #703 Task 7)를 담는다. verdict 는 다른
    표(`issue_report`)라 공짜가 아니다 — 행마다 조회하면 N+1 이 되므로 루프
    **뒤**에 `tracker.latest_verdicts_map` 한 번으로 일괄 채운다(행 수와
    무관하게 쿼리 2개 추가: 위 이벤트 조회 + 이 배치 조회)."""
    out = []
    for r in tracker.events(conn, limit=_EVENTS_FETCH_CAP,
                            kinds=("close",), since=since):
        if r["at"] >= until:
            continue
        out.append(_issue_event_entry(conn, r, with_detail=False))
    verdicts = tracker.latest_verdicts_map(
        conn, [e["id"] for e in out if e["id"] is not None])
    for e in out:
        e["verdict"] = verdicts.get(e["id"], "")
    return out


def _report_rows(conn, since, until):
    out = []
    for r in tracker.events(conn, limit=_EVENTS_FETCH_CAP,
                            kinds=("report",), since=since):
        if r["at"] >= until:
            continue
        out.append(_issue_event_entry(conn, r, with_detail=True))
    return out


# ── done/ahead: merge_request ───────────────────────────────────────────

def _merge_rows(conn, since, until):
    """창 [since, until) 에 종결된 머지(성공·실패). `updated` 는 항상
    `YYYY-MM-DDTHH:MM:SS` 인 `tracker._now()` 계약이라 문자열 비교가 곧 시각
    비교다. 개시 창이 두 날짜에 걸치게 되어 날짜 앞 10자 비교를 버렸다(#602 D2)."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM merge_request WHERE updated>=? AND updated<?"
        " AND state IN ('merged','failed') ORDER BY id DESC", (since, until))]


def _merge_entry(r):
    return {"id": r["issue_id"], "branch": r["branch"], "repo": r["repo"],
            "state": r["state"], "sha": r["detail"] or "", "at": r["updated"]}


def _merges_failed_entry(r):
    return {"id": r["issue_id"], "branch": r["branch"], "repo": r["repo"],
            "at": r["updated"], "detail": r["detail"] or ""}


# ── done: batch_run(ok=0) ───────────────────────────────────────────────

def _batch_failed_rows(conn, since, until):
    """`tracker.batch_run_failures` 를 통해서만 받는다 — 이 표 조인을 직접
    쓰면 `test_batch_eff_net.py` 의 closed-world 그물(그 표 이름을 아는
    모듈은 `batch.py`·`tracker.py` 뿐)을 깬다. 조인·필터는 그 함수 안에
    있다."""
    return tracker.batch_run_failures(conn, since, until)


def _batch_failed_entry(r):
    return {"key": r["key"], "slot": r["slot"] or "", "at": r["at"],
            "detail": r["detail"] or ""}


# ── done: worktree-archive 디렉터리 훑기 ────────────────────────────────

def _archived_at(archive_dir):
    """보관 디렉터리 `meta.json` 의 `archived_at` 앞 19자 — 못 읽으면 ""."""
    try:
        with open(os.path.join(archive_dir, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return ""
    if not isinstance(meta, dict):
        return ""
    at = str(meta.get("archived_at") or "")[:19]
    return at if _AT_RE.match(at) else ""


def _worktrees_archived(since, until):
    """`<날짜>-<브랜치>` 보관 디렉터리 중 창 안에 보관된 것. 시각은
    `worktree_archive` 가 쓰는 `meta.json` 의 `archived_at` 으로 가르고, 못
    읽으면 이름의 날짜가 창의 날짜 범위 안일 때 넣는다(놓치기보다 겹치는 편).
    충돌 접미사 `-2` 가 브랜치 끝에 섞이는 드문 행은 1차처럼 감수한다."""
    try:
        names = sorted(os.listdir(WORKTREE_ARCHIVE_DIR))
    except OSError:
        return []
    lo, hi = since[:10], until[:10]
    out = []
    for name in names:
        m = _ARCHIVE_NAME_RE.match(name)
        if not m or not (lo <= m.group(1) <= hi):
            continue
        path = os.path.join(WORKTREE_ARCHIVE_DIR, name)
        at = _archived_at(path)
        if at and not (since <= at < until):
            continue
        out.append({"branch": m.group(2), "dir": path})
    return out


# ── done: git 두 저장소 ──────────────────────────────────────────────────

def _git(path, *args, timeout=60):
    """(rc, stdout+stderr). 테스트는 이 함수를 막는다(실 저장소를 안 탄다) —
    `merge_queue._git`/`gitlog._git` 과 같은 관용구."""
    p = subprocess.run(["git", "-C", path, *args], capture_output=True,
                       text=True, encoding="utf-8", errors="replace",
                       timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _parse_log_lines(out):
    rows = []
    for ln in out.splitlines():
        if not ln.strip():
            continue
        parts = ln.split(_SEP)
        if len(parts) != 3:
            continue
        sha, subject, at = parts
        rows.append({"sha": sha, "subject": subject, "at": at})
    return rows


def _sum_shortstat(out):
    f = ins = d = 0
    for ln in out.splitlines():
        m = _SHORTSTAT_RE.search(ln)
        if m:
            f += int(m.group(1))
            ins += int(m.group(2) or 0)
            d += int(m.group(3) or 0)
    return f, ins, d


def _repo_git_facts(path, ref, since, until, exclude_auto_sync):
    """REPOS 한 항목의 git 절 + (제외 뒤 남은) 커밋 수. `path` 는 이미
    `expanduser` 된 절대경로. 저장소나 ref 가 없어도 죽지 않고 `error` 를
    담아 돌아온다.

    **필터링은 전부 파이썬 쪽에서 한다**(git `--invert-grep` 을 안 쓴다) —
    커밋 목록·통계 합산이 항상 같은 판정을 보게 하려면 한 쿼리로 받은
    커밋을 스스로 가르는 것이 `--grep`/`--invert-grep` 조합을 두 번(목록·
    shortstat) 똑같이 맞추는 것보다 어긋날 여지가 적다. 통계는 남긴 커밋의
    sha 를 `--no-walk` 로 지정해 한 번 더 묻는다 — 걷지 않고 그 커밋들만
    보므로 남긴 목록과 통계가 항상 같은 집합을 잰다."""
    out = {"ref": ref, "measured_at": _now()}
    if not os.path.isdir(path):
        out["error"] = f"경로 없음: {path}"
        return out, 0
    rc, sha_out = _git(path, "rev-parse", "--verify", ref)
    if rc != 0:
        out["error"] = f"ref 없음: {ref}"
        return out, 0
    head_sha = sha_out.strip()
    rc, log_out = _git(
        path, "log", ref, "--no-merges", f"--since={since}",
        f"--until={until}", *AUTHOR_FILTERS,
        f"--pretty=format:%H{_SEP}%s{_SEP}%ad",
        "--date=format:%Y-%m-%dT%H:%M:%S")
    rows = _parse_log_lines(log_out) if rc == 0 else []
    if exclude_auto_sync:
        kept = [r for r in rows if not _AUTO_SYNC_RE.match(r["subject"])]
    else:
        kept = rows
    excluded = len(rows) - len(kept)
    files_changed = insertions = deletions = 0
    if kept:
        shas = [r["sha"] for r in kept]
        rc2, stat_out = _git(path, "log", "--no-walk", "--shortstat",
                            "--pretty=format:", *shas)
        if rc2 == 0:
            files_changed, insertions, deletions = _sum_shortstat(stat_out)
    out.update({
        "head_sha": head_sha,
        "commits": kept[:LIST_CAP],
        "files_changed": files_changed,
        "insertions": insertions,
        "deletions": deletions,
        "excluded_auto_sync": excluded,
    })
    return out, len(kept)


def _all_repo_git_facts(since, until):
    git, total = {}, 0
    if not AUTHOR_FILTERS:
        return git, total       # 작성자를 모른다 — 남의 커밋까지 세느니 절을 비운다
    for label, path, ref in REPOS:
        gf, kept_n = _repo_git_facts(os.path.expanduser(path), ref, since,
                                     until, exclude_auto_sync=(label == "claude-home"))
        git[label] = gf
        total += kept_n
    return git, total


# ── ahead: issue_task population 조회(뷰 — 표 직독 아님) ─────────────────

def _issues_due_rows(conn, day_str):
    """`state<>'done'` 이고 `due` 또는 `promised` 가 `day_str` 이하(지난
    것 포함). 기준 시각은 `about` 이 아니라 `day_str`(=--day, 오늘)."""
    # 보관분은 「앞으로」에서 뺀다(이슈 #712) — 마감이 지났어도 사람이 그
    # 날짜까지 안 보기로 정한 것이라, 브리핑이 매일 다시 들이밀면 안 된다.
    # 오늘은 `tracker.today_str()` 이 아니라 인자로 받은 `day_str` 이다 —
    # 이 함수의 다른 두 절과 같은 기준선이어야 --day 가 통째로 먹는다.
    arch, arch_day = tracker.archive_visible(day_str)
    rows = conn.execute(
        "SELECT * FROM issue_task WHERE state<>'done' AND ("
        "(due IS NOT NULL AND due<>'' AND due<=?) OR"
        " (promised IS NOT NULL AND promised<>'' AND promised<=?))"
        + arch + " ORDER BY id DESC", (day_str, day_str, arch_day))
    return [{"id": r["id"], "title": r["title"], "due": r["due"] or "",
            "promised": r["promised"] or "", "url": _issue_url(r["id"])}
           for r in rows]


def _stale_days(updated, today_date):
    upd = (updated or "")[:10]
    if not upd:
        return None
    try:
        upd_date = datetime.date.fromisoformat(upd)
    except ValueError:
        return None
    return (today_date - upd_date).days


def _issues_stale_rows(conn, today_date):
    """`state IN ('open','doing','hold')` 이고 `updated` 경과일이
    `tracker.STALE_DAYS` **초과**(경계 미포함 — `tracker.is_stale` 의
    "정확히 STALE_DAYS 는 아직 아니다" 계약과 같은 기준선으로 맞춘다;
    안 맞추면 콘솔 다른 화면과 같은 날 "정체" 판정이 갈린다)."""
    # 보관분은 정체가 아니다(이슈 #712) — 안 건드리기로 정하고 치운 것을
    # "N일째 안 건드렸다"로 세면 보관이 곧 잔소리가 된다. 기준일은
    # `today_date`(이 함수가 이미 받는 값)에서 딴다.
    arch, arch_day = tracker.archive_visible(today_date.isoformat())
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE state IN ('open','doing','hold')"
        " AND is_req=0" + arch + " ORDER BY id DESC", (arch_day,))]
    out = []
    for r in rows:
        days = _stale_days(r.get("updated"), today_date)
        if days is not None and days > tracker.STALE_DAYS:
            out.append({"id": r["id"], "title": r["title"],
                        "updated": r["updated"], "days": days,
                        "url": _issue_url(r["id"])})
    return out


def _issues_waiting_rows(conn, day=None):
    # 보관분은 대기 목록에서 뺀다(이슈 #712) — wait 태그가 붙은 채 보관됐다면
    # 기다리는 주체가 사람이 아니라 달력이다. 이 함수만 날짜 인자가 없어
    # `day` 를 새로 받는다(기본값은 오늘) — SQL 안에서 시계를 읽으면 가짜-오늘
    # 테스트가 이 절만 못 민다.
    arch, arch_day = tracker.archive_visible(day)
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE state<>'done' AND tags<>''"
        + arch + " ORDER BY id DESC", (arch_day,))]
    out = []
    for r in rows:
        tagset = set((r.get("tags") or "").split(","))
        if tagset & _WAIT_TAGS:
            out.append({"id": r["id"], "title": r["title"],
                        "tags": r["tags"], "url": _issue_url(r["id"])})
    return out


def _decisions_open_rows(conn):
    out = []
    skip = askcopy.not_to_answer(conn)       # 남의 요청의 물음은 브리핑 열린 결정에 안 든다(이슈 #20494 판 2, M-3)
    for r in tracker.decisions(conn, state="open"):
        if r["issue_id"] in skip:
            continue
        out.append({"addr": f'{r["issue_id"]}.{r["seq"]}',
                    "issue": r["issue_id"], "title": r["title"],
                    "created": r["created"], "url": _issue_url(r["issue_id"])})
    return out


def _untriaged_new_rows(conn, since, until, day=None):
    """창 [since, until) 안에 **새로 생긴** 미판정 이슈만(이슈 #703 Task 7,
    컨트롤러 R6). `owner` 가 빈 이슈 전체를 실으면(2026-09-19 실측 43건)
    «개시» 브리핑이 소급분을 매일 몇 건씩 나눠 실어야 다 훑기까지 몇 주가
    걸린다 — 이 함수가 없으면 그 43건이 그대로 새는 것이 이슈 #703 이
    막으려던 바로 그 증상이다. 그래서 창(=간밤, `open_window`)으로 먼저
    좁힌다.

    `owner==''` 만으로는 `tracker.triage_chip` 의 판정과 어긋난다 — 그
    함수는 `state='hold'` 를 owner 확인보다 먼저 보고(사람이 이미 보류를
    결정했으므로 "미판정" 이 아니다), `state='done'` 은 아예 안 걸러 낸다
    (그 함수는 화면 호출부가 완료 행을 이미 따로 거른다는 전제 위에 있다
    — `issues.py` 의 `chip_badge` 게이트, 이 파일엔 그 전제가 없어 직접
    걸러야 한다). 판정 로직을 두 곳에 흩지 않으려고 `triage_chip` 을
    그대로 부른다 — 열린 결정·미종결 dep 은 owner 가 비어 있으면 그
    함수의 판정 순서(2번이 owner 부터 본다) 자체가 안 본다."""
    # 보관분 제외(이슈 #712 · 머지 전 리뷰 I4). 이 모듈의 다른 네 절은 이미
    # 가리고, 안 가리는 두 절(`_flow`·`_closed_in_window`)엔 왜 안 가리는지가
    # 적혀 있는데 여기만 비어 있었다 — 판단한 자리가 아니라 안 본 자리였다.
    # 오늘 만들어 오늘 치운 이슈가 저녁 브리핑의 「새로 생긴 미판정」에
    # 서면, 사람은 방금 치운 것을 그날 저녁에 다시 읽는다.
    # `day` 를 받는다(재리뷰 Minor) — 같은 호출부의 다른 네 절은 전부
    # `day_date` 를 받는데 여기만 벽시계를 읽으면, `--day` 로 지난 날을
    # 소급 생성할 때 이 절만 기준선이 어긋난다.
    arch, arch_day = tracker.archive_visible(day)
    # 조정 이슈와 그 조각은 미판정이 아니다(이슈 #841 최종 리뷰 I-1) — 사람이 판정 칸을 누르는 대상이 아니라
    # (조각은 조정자의 원장과 `coord-launch`, 조정 이슈는 조정자가 맡는다) 「새로 생긴 미판정」에 서면 사람이
    # 할 수 없는 일을 읽게 된다.
    tree, tree_args = tracker.without_coord_clause(coords=True)
    out = []
    for r in conn.execute(
            "SELECT * FROM issue_task WHERE created>=? AND created<? AND is_req=0"
            + arch + tree + " ORDER BY created", (since, until, arch_day, *tree_args)):
        row = dict(r)
        if row["state"] == "done":
            continue
        chip, _why = tracker.triage_chip(row, [], [])
        if chip == "untriaged":
            out.append({"id": row["id"], "title": row["title"],
                        "created": row["created"], "url": _issue_url(row["id"])})
    return out


# ── ahead: 인계 워크트리 훑기(HANDOFF.md) ───────────────────────────────

def _worktree_blocks(repo_path):
    rc, out = _git(repo_path, "worktree", "list", "--porcelain")
    if rc != 0:
        return []
    blocks, cur = [], []
    for line in out.splitlines():
        if line.strip() == "":
            if cur:
                blocks.append(cur)
                cur = []
            continue
        cur.append(line)
    if cur:
        blocks.append(cur)
    return blocks


def _block_path_branch(block):
    path = branch = ""
    detached = False
    for line in block:
        if line.startswith("worktree "):
            path = line[len("worktree "):].strip()
        elif line.startswith("branch "):
            ref = line[len("branch "):].strip()
            branch = ref.rsplit("/", 1)[-1] if ref else ""
        elif line.strip() == "detached":
            detached = True
    return path, branch, detached


def _clean_action(s):
    return s.strip().replace("**", "")[:120]


def _extract_first_action(text):
    """첫 액션 한 줄 — 순서대로 시도하고 첫 성공에서 멈춘다.

    1. `첫 액션` 이 든 줄 — `=` 나 `:` 중 먼저 나오는 것 뒤를 취한다.
    2. `## 다음 액션` 제목 아래 처음 나오는 불릿(`-`/숫자) 한 줄.
    3. 둘 다 없으면 빈 문자열(파일이 있다는 사실 자체가 신호라 항목은
       남긴다 — 호출자가 만든다)."""
    lines = text.splitlines()
    for ln in lines:
        if "첫 액션" in ln:
            positions = [p for p in (ln.find("="), ln.find(":")) if p != -1]
            if positions:
                return _clean_action(ln[min(positions) + 1:])
    in_section = False
    for ln in lines:
        stripped = ln.strip()
        if not in_section:
            if stripped.startswith("## 다음 액션"):
                in_section = True
            continue
        if not stripped:
            continue
        if stripped.startswith("#"):
            break
        m = _BULLET_RE.match(ln)
        if m:
            return _clean_action(m.group(1))
        break
    return ""


def _handoffs_for_repo(label, repo_path):
    if not os.path.isdir(repo_path):
        return []
    out = []
    blocks = _worktree_blocks(repo_path)
    for block in blocks[1:]:            # 첫 블록 = 메인 체크아웃, 워크트리 아님
        path, branch, detached = _block_path_branch(block)
        # detached(리뷰·머지 게이트 워크트리, git worktree add --detach)는
        # 건너뛴다 — 브랜치가 없어 handoff 스킬이 돌 자리가 아니고, 다른
        # 워크트리의 HANDOFF.md 사본을 들고 있으면 «개시»에 가짜/중복
        # 인계문으로 오른다(G1 I-1, 실측 /tmp/review-375e8dea8).
        if not path or detached or not branch:
            continue
        hpath = os.path.join(path, "HANDOFF.md")
        if not os.path.isfile(hpath):
            continue
        try:
            text = open(hpath, encoding="utf-8", errors="replace").read()
        except OSError:
            text = ""
        out.append({"repo": label,
                    "worktree": os.path.basename(path.rstrip("/")),
                    "branch": branch,
                    "first_action": _extract_first_action(text),
                    "path": path})
    return out


def _all_handoffs():
    out = []
    for label, path, _ref in REPOS:
        out += _handoffs_for_repo(label, os.path.expanduser(path))
    return out


# ── ahead: 끝난 정황·메모리 대기·흐름(이슈 #602) ─────────────────────────

def _looks_done_entry(r):
    return {"id": r["id"], "title": r["title"], "state": r["state"],
            "created": r["created"], "url": _issue_url(r["id"])}


def _looks_done(conn, measured_at, day=None):
    """열린 이슈의 「이미 끝난 정황」 세 신호(D3). 한 이슈가 여러 신호에 오를
    수 있고, 이슈 단위로 합치는 것은 렌더 몫이다.
    merged_request 는 머지된 요청이 있고 대기 요청이 없다. decisions_settled 는
    결정이 한 건 이상이고 열린 결정이 없다. no_trace 는 만든 지
    `NO_TRACE_MIN_AGE_DAYS` 일이 넘었고 커밋·리포트·세션 행이 없다."""
    cutoff = (datetime.datetime.fromisoformat(measured_at)
              - datetime.timedelta(days=NO_TRACE_MIN_AGE_DAYS)
              ).strftime("%Y-%m-%dT%H:%M:%S")
    # 보관분은 「닫거나 접을 후보」가 아니다(이슈 #712) — 이 절은 사람에게
    # 지금 결정을 청하는 자리인데, 보관은 그 결정을 그 날짜까지 미루겠다는
    # 이미 내려진 결정이다. 절이 `base` 에 들어가므로 파라미터도 뒤따르는
    # 것들보다 **앞**에 온다(`no_trace` 의 cutoff 보다 먼저다).
    # 절의 `archived_until` 은 별칭 없이도 `issue_task t` 로만 풀린다 —
    # EXISTS 안의 표(merge_request·issue_decision·issue_commit·issue_report·
    # issue_session)엔 그 칸이 없고, 절 자체가 그 하위 범위 밖이다.
    arch, arch_day = tracker.archive_visible(day)
    base = ("SELECT t.* FROM issue_task t WHERE t.state<>'done' AND t.is_req=0"
            + arch + " AND ")
    merged = conn.execute(
        base + "EXISTS(SELECT 1 FROM merge_request m WHERE m.issue_id=t.id"
        " AND m.state='merged') AND NOT EXISTS(SELECT 1 FROM merge_request m"
        " WHERE m.issue_id=t.id AND m.state='waiting') ORDER BY t.id DESC",
        (arch_day,))
    settled = conn.execute(
        base + "EXISTS(SELECT 1 FROM issue_decision d WHERE d.issue_id=t.id)"
        " AND NOT EXISTS(SELECT 1 FROM issue_decision d WHERE d.issue_id=t.id"
        " AND d.state='open') ORDER BY t.id DESC", (arch_day,))
    no_trace = conn.execute(
        base + "t.created<? AND NOT EXISTS(SELECT 1 FROM issue_commit c"
        " WHERE c.issue_id=t.id) AND NOT EXISTS(SELECT 1 FROM issue_report r"
        " WHERE r.issue_id=t.id) AND NOT EXISTS(SELECT 1 FROM issue_session s"
        " WHERE s.issue_id=t.id) ORDER BY t.id DESC", (arch_day, cutoff))
    return {"merged_request": [_looks_done_entry(r) for r in merged],
            "decisions_settled": [_looks_done_entry(r) for r in settled],
            "no_trace": [_looks_done_entry(r) for r in no_trace]}


def _cut_text(text):
    """줄 자르기(200자) — **잘린 끝의 참조는 걷는다**(최종 리뷰 Important).

    컷이 `#1234` 한가운데를 지나면 남는 `#123` 은 못 가는 링크가 아니라 **다른
    실존 이슈로 가는 링크**다. 이 칸은 `url` 과 달리 리포트 본문 전체를 지나는
    `_link_issue_refs` 가 다시 훑으므로, 여기서 안 걷으면 그 확인을 통과한다.

    걷는 조건은 컷이 삼킨 첫 글자가 숫자일 때뿐이다 — 온전한 번호 바로 뒤에서
    끊긴 조각은 그대로 둔다."""
    cut = text[:_MEMORY_TEXT_MAX]
    if len(text) > _MEMORY_TEXT_MAX and text[_MEMORY_TEXT_MAX].isdigit():
        return _CUT_REF_RE.sub("", cut)
    return cut


def _memory_pending_entry(line, known):
    """메모리 색인 한 줄 → 항목 하나. `known` 은 **실존하는 이슈 번호 집합**이다.

    이 줄은 사람이 쓰는 산문이라 여기 적힌 `#N` 이 살아 있다는 보장이 없다 —
    옮겨 적다 틀린 번호도, 지워진 이슈도 그대로 남는다. 그래서 `url` 은 그
    번호가 `known` 에 있을 때만 채운다. 링크는 안 걸려도 번호 자체는
    `issues` 로 남으니 사람이 근거를 잃지는 않는다.

    `known` 을 인자로 받는 이유: 이 함수는 줄마다 불린다. 안에서 물으면 줄
    수만큼 조회가 뜬다 — 호출부가 한 번에 묻고 그 결과를 돌린다."""
    link = _MD_LINK_RE.search(line)
    text = _MD_LINK_RE.sub(lambda m: m.group(1), line)
    text = text.replace("**", "").replace("`", "").strip()
    if text.startswith("- "):
        text = text[2:].strip()
    issues = []
    for n in _ISSUE_NO_RE.findall(line):
        if int(n) not in issues:
            issues.append(int(n))
    live = [i for i in issues if i in known]
    return {"file": os.path.basename(link.group(2)) if link else "",
            "text": _cut_text(text), "issues": issues,
            "url": _issue_url(live[0]) if live else ""}


def _memory_pending(known=None):
    """메모리 색인에서 `⏸`(보류·인계 대기)나 `잔여`(사람 몫이 남음)가 든 줄.
    파일이 없거나 못 읽으면 그 색인만 건너뛴다.

    실존 확인은 **조회 한 번**이다 — 모든 줄의 후보 번호를 모아 한 번 묻고
    그 결과를 항목마다 돌린다. `known` 을 주면 그 조회도 안 한다(호출부가
    이미 아는 경우)."""
    lines = []
    for path in MEMORY_INDEXES:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines += [ln for ln in f.read().splitlines()
                          if _MEMORY_MARK_RE.search(ln)]
        except OSError:
            continue
    if known is None:
        known = _known_issue_ids(
            int(n) for ln in lines for n in _ISSUE_NO_RE.findall(ln))
    return [_memory_pending_entry(ln, known) for ln in lines]


def _flow(conn, since, until):
    """창 안의 이슈 흐름. **보관분도 그대로 센다**(이슈 #712) — 지나온
    총계라 보관 여부로 갈리면 "며칠에 몇 건을 닫고 몇 건이 열렸다"는 실측이
    거짓말이 된다. 닫힘만 세면 순증이 안 보인다(09-15 는 30건을 닫고
    41건이 열렸다). 분모는 뷰 `issue_task`, 열린 이슈는 측정 시점 값이다."""
    def one(sql, args=()):
        return conn.execute(sql, args).fetchone()[0]
    created_sql = "created>=? AND created<?"
    closed_sql = "state='done' AND done_at>=? AND done_at<?"
    created = one("SELECT count(*) FROM issue_task WHERE " + created_sql,
                  (since, until))
    closed = one("SELECT count(*) FROM issue_task WHERE " + closed_sql,
                 (since, until))
    both = one("SELECT count(*) FROM issue_task WHERE " + created_sql
               + " AND " + closed_sql, (since, until, since, until))
    open_now = one("SELECT count(*) FROM issue_task WHERE state<>'done'")
    return {"created": created, "closed": closed, "created_and_closed": both,
            "net": created - closed, "open_now": open_now}


# ── 날짜 너머: 줄기 이월(history)과 아침 제안의 결말(baseline) ───────────

HISTORY_DAYS = 5

# 「진척」으로 치는 세션 이벤트 — 사람이나 세션이 그 이슈에 손을 댄 흔적.
# 정리(cleanup)와 결정 알림류는 기계가 스스로 남기는 행이라 안 센다.
_PROGRESS_EVENT_KINDS = ("launch", "auto_launch", "attach", "report")

_ISSUE_BASIS_KEYS = ("ahead.issues_due", "ahead.issues_stale",
                     "ahead.issues_waiting", "ahead.looks_done.merged_request",
                     "ahead.looks_done.decisions_settled",
                     "ahead.looks_done.no_trace")


def _history(day_date):
    """(거슬러 본 근무일, 줄기). 최근 `HISTORY_DAYS` 근무일(당일 제외)의 «마감»
    schema 2 note 줄기다. 근무일 목록을 따로 돌려주는 이유는 렌더의
    「N일째」가 note 없는 날에서 끊겨야 해서다."""
    days, threads = [], []
    cur = day_date
    for _ in range(HISTORY_DAYS):
        cur = previous_workday(cur)
        d = cur.isoformat()
        days.append(d)
        note, _reason = load_note(d, "close")
        if note is None or note.get("schema") != 2:
            continue
        threads += [{"date": d, "label": t["label"], "issues": t["issues"]}
                    for t in note["threads"]]
    return days, threads


def _closed_in_window(conn, since, until):
    # 지나온 기록이라 보관분도 그대로 싣는다(이슈 #712, `_flow` 와 같은 이유).
    return [{"id": r["id"], "title": r["title"], "url": _issue_url(r["id"]),
             "done_at": r["done_at"]}
            for r in conn.execute(
                "SELECT id, title, done_at FROM issue_task WHERE state='done'"
                " AND done_at>=? AND done_at<? ORDER BY done_at",
                (since, until))]


def _in_window(at, since, until):
    return bool(at) and since <= at < until


def _issue_outcome(conn, iid, since, until):
    """(outcome, evidence) — 창 안에 닫혔으면 closed, 커밋·리포트·머지 요청·
    세션 이벤트가 하나라도 있으면 progressed, 아니면 untouched."""
    issue = tracker.get(conn, iid)
    if issue is None:
        return "unknown", "이슈가 없다(삭제됨)"
    done_at = issue.get("done_at") or ""
    if issue.get("state") == "done" and _in_window(done_at, since, until):
        return "closed", "닫힘 %s" % done_at[11:16]
    win2 = (since, until, since, until)
    kinds = ",".join("?" * len(_PROGRESS_EVENT_KINDS))
    probes = (
        ("커밋", "SELECT count(*) FROM issue_commit WHERE issue_id=? AND"
                 " ((substr(at,1,19)>=? AND substr(at,1,19)<?) OR"
                 " (recorded>=? AND recorded<?))", (iid,) + win2),
        ("리포트", "SELECT count(*) FROM issue_report WHERE issue_id=? AND"
                   " created>=? AND created<?", (iid, since, until)),
        ("머지 요청", "SELECT count(*) FROM merge_request WHERE issue_id=? AND"
                      " ((created>=? AND created<?) OR"
                      " (updated>=? AND updated<?))", (iid,) + win2),
        ("세션", "SELECT count(*) FROM session_event WHERE issue_id=? AND"
                 " kind IN (" + kinds + ") AND at>=? AND at<?",
         (iid,) + _PROGRESS_EVENT_KINDS + (since, until)),
    )
    parts = []
    for label, sql, args in probes:
        n = conn.execute(sql, args).fetchone()[0]
        if n:
            parts.append("%s %d" % (label, n))
    if parts:
        return "progressed", " · ".join(parts)
    return "untouched", "창 안에 흔적 없음"


def _handoff_outcome(item, since, until):
    """워크트리가 사라졌으면 closed. 인계문이 창 안에 고쳐졌거나 지워졌으면
    progressed(인계문은 머지 전에 지우는 계약이다). 아니면 untouched."""
    path = item.get("path") or ""
    if not path or not os.path.isdir(path):
        return "closed", "워크트리가 사라졌다"
    try:
        mtime = datetime.datetime.fromtimestamp(
            os.path.getmtime(os.path.join(path, "HANDOFF.md"))
        ).strftime("%Y-%m-%dT%H:%M:%S")
    except OSError:
        return "progressed", "HANDOFF.md 가 지워졌다"
    if _in_window(mtime, since, until):
        return "progressed", "HANDOFF.md 수정 %s" % mtime[11:16]
    return "untouched", "HANDOFF.md 그대로"


def _merge_outcome(conn, branch, since, until):
    n = conn.execute(
        "SELECT count(*) FROM merge_request WHERE branch=? AND state='merged'"
        " AND updated>=? AND updated<?", (branch, since, until)).fetchone()[0]
    if n:
        return "closed", "같은 브랜치가 머지됐다"
    return "untouched", "머지 안 됨"


_MEMORY_OUTCOME_RANK = {"progressed": 0, "untouched": 1, "unknown": 2}


def _issue_no(value):
    return value if isinstance(value, int) and not isinstance(value, bool) \
        else None


def _memory_outcome(conn, issues, since, until):
    """메모리 줄 하나는 이슈를 여럿 가리킨다 — 전부 닫혔을 때만 closed 이고,
    아니면 아직 안 닫힌 것 중 가장 앞선 결말(진척 > 손 안 댐 > 모름)로 잰다.
    첫 번호만 재면 그 번호가 닫힌 날 줄 전체가 닫힘으로 나온다."""
    judged = [(iid,) + _issue_outcome(conn, iid, since, until)
              for iid in (_issue_no(n) for n in issues) if iid is not None]
    if not judged:
        return "unknown", "이슈 번호 없는 메모리 줄", []
    ids = [row[0] for row in judged]
    rest = [row for row in judged if row[1] != "closed"]
    if not rest:
        iid, outcome, evidence = judged[0]
        if len(judged) > 1:
            evidence = "#%d %s · %d건 모두 닫힘" % (iid, evidence, len(judged))
        return outcome, evidence, ids
    shut = [row for row in judged if row[1] == "closed"]
    iid, outcome, evidence = min(
        rest, key=lambda r: _MEMORY_OUTCOME_RANK.get(r[1], 9))
    if shut and outcome != "progressed":
        # 창 안에 닫힌 것이 있으면 남은 게 있어도 줄은 최소한 진척이다 —
        # 안 그러면 여덟 중 일곱을 닫은 날 「손 안 댐」으로 나온다.
        iid, outcome = shut[0][0], "progressed"
        evidence = "%s · 남은 이슈 있음" % shut[0][2]
    if len(judged) > 1:
        evidence = "#%d %s" % (iid, evidence)
    return outcome, evidence, ids


def _decision_outcome(conn, item, since, until):
    """열린 결정은 이슈 흔적으로 재면 안 된다 — 사람이 답해도 `issue_decision`
    만 바뀌고 커밋·리포트·세션 어디에도 자국이 없어서, 오늘 답한 결정이
    「손 안 댐」으로 나온다(최근 21일 답한 결정 118건 중 30건이 그 꼴이다).
    답·닫힘을 먼저 보고, 아니면 그 이슈로 잰다."""
    iid = _issue_no(item.get("issue"))
    _head, _dot, seq = (item.get("addr") or "").partition(".")
    if iid is not None and seq.isdigit():
        row = conn.execute(
            "SELECT state, answered_at FROM issue_decision"
            " WHERE issue_id=? AND seq=?", (iid, int(seq))).fetchone()
        if (row is not None and row[0] != "open"
                and _in_window(row[1] or "", since, until)):
            return "closed", "결정에 답함 %s" % (row[1] or "")[11:16], [iid]
    if iid is None:
        return "unknown", "이슈 번호를 못 읽었다", []
    outcome, evidence = _issue_outcome(conn, iid, since, until)
    return outcome, evidence, [iid]


def _judge_suggestion(conn, s, open_facts, since, until):
    """(outcome, evidence, 재느라 본 이슈 번호 목록) — spec §2.2 결말 표."""
    basis = s.get("basis") or {}
    key = basis.get("key") or ""
    item = (_resolve_basis(open_facts, key, basis.get("ref"))
            if open_facts else None)
    if item is None:
        return "unknown", "근거 확인 안 됨", []
    if key == "ahead.handoffs":
        outcome, evidence = _handoff_outcome(item, since, until)
        return outcome, evidence, []
    if key == "ahead.loose_ends.merges_failed":
        outcome, evidence = _merge_outcome(conn, item.get("branch") or "",
                                           since, until)
        iid = _issue_no(item.get("id"))
        return outcome, evidence, [iid] if iid is not None else []
    if key == "ahead.loose_ends.batch_failed":
        return "unknown", "배치 실패는 결말을 재지 않는다", []
    if key == "ahead.memory_pending":
        return _memory_outcome(conn, item.get("issues") or [], since, until)
    if key == "ahead.loose_ends.decisions_open":
        return _decision_outcome(conn, item, since, until)
    iid = _issue_no(item.get("id"))
    if iid is None:
        return "unknown", "이슈 번호를 못 읽었다", []
    outcome, evidence = _issue_outcome(conn, iid, since, until)
    return outcome, evidence, [iid]


def _read_facts(day, slot):
    try:
        with open(facts_path(day, slot), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _baseline(conn, day_str, since, until):
    """«마감» 이 그날 «개시» 제안을 결말로 대조한다(#602 제안 1).
    (items 또는 None, status, outside)."""
    closed = _closed_in_window(conn, since, until)
    open_facts = _read_facts(day_str, "open")
    note, _reason = load_note(day_str, "open", facts=open_facts)
    if note is None:
        return None, "no_note", {"total": len(closed),
                                 "issues": closed[:LIST_CAP]}
    if note.get("schema") != 2:
        items = [{"title": s["title"], "basis": None, "outcome": "unknown",
                  "evidence": "개시 note 가 schema 1 이다"}
                 for s in note["suggestions"]]
        return items, "schema1", {"total": len(closed),
                                  "issues": closed[:LIST_CAP]}
    items, ids = [], set()
    for s in note["suggestions"]:
        outcome, evidence, iids = _judge_suggestion(conn, s, open_facts,
                                                    since, until)
        ids.update(iids)
        items.append({"title": s["title"], "basis": s["basis"],
                      "outcome": outcome, "evidence": evidence})
    outside = [r for r in closed if r["id"] not in ids]
    return items, "ok", {"total": len(outside), "issues": outside[:LIST_CAP]}


# ── 스키마 기본값(휴일 접음 시) ──────────────────────────────────────────

def _empty_done():
    return {"issues_closed": [], "reports": [], "merges": [], "git": {},
            "worktrees_archived": [], "batch_failed": []}


# ── collect 본체 ─────────────────────────────────────────────────────────

def _parse_day(raw):
    try:
        return datetime.date.fromisoformat(raw)
    except (TypeError, ValueError):
        raise ValueError(f"날짜 형식 아님: {raw}")


def window_for(about_date):
    """양 끝에 `T00:00:00` 을 붙인다 — 맨 날짜만 주면 git 의 approxidate 가
    "그날 + 현재 시각" 으로 읽는다(실측 82건 차이)."""
    since = f"{about_date.isoformat()}T00:00:00"
    until = f"{(about_date + datetime.timedelta(days=1)).isoformat()}T00:00:00"
    return since, until


def open_window(day_date, measured_at):
    """«개시» 창 (since, until, basis) — 직전 근무일 «마감» 의 `measured_at`
    부터 이번 `measured_at` 까지(D2: 창이 직전 근무일 00~24시라 간밤 배치
    실패가 아침에 0 으로 나왔다). 직전 마감 facts 가 없거나 깨졌거나 접혔거나
    그 시각이 이번 측정보다 늦으면 직전 근무일 00:00 부터 잰다."""
    prev = previous_workday(day_date).isoformat()
    fallback = (f"{prev}T00:00:00", measured_at, "prev_workday")
    try:
        with open(facts_path(prev, "close"), encoding="utf-8") as f:
            prev_facts = json.load(f)
    except (OSError, ValueError):
        return fallback
    if not isinstance(prev_facts, dict):
        return fallback
    # schema 1 facts 에는 `folded` 가 없다 — 가드 판정으로 갈음한다.
    folded = prev_facts.get(
        "folded", (prev_facts.get("holiday") or {}).get("skip", False))
    since = prev_facts.get("measured_at")
    if (folded or not isinstance(since, str) or not _AT_RE.match(since)
            or since >= measured_at):
        return fallback
    return since, measured_at, "prev_close"


def _parse_at(raw, day_str):
    """`--at` — 없으면 지금. 지난 날짜를 재생성할 때 그날의 실행 시각으로
    창을 재려는 것이라 날짜가 `--day` 와 같아야 한다(#602 시안, 배치는 안 쓴다)."""
    if raw is None:
        return _now()
    if not isinstance(raw, str) or not _AT_RE.match(raw):
        raise ValueError(f"--at 형식 아님(YYYY-MM-DDTHH:MM:SS): {raw}")
    try:
        datetime.datetime.fromisoformat(raw)
    except ValueError:
        raise ValueError(f"--at 달력에 없는 시각: {raw}")
    if raw[:10] != day_str:
        raise ValueError(f"--at 의 날짜({raw[:10]})가 --day({day_str})와 다르다")
    return raw


def _measure(conn, day_date, since, until, measured_at):
    """(done, ahead, flow, counts). 목록은 `LIST_CAP` 에서 자르고 counts 는
    자르기 전 전체 수다. 이슈·결정·메모리 상태는 창과 무관한 측정 시점 값이라
    지난 날짜를 재생성해도 지금 상태다."""
    closed_full = _closed_rows(conn, since, until)
    reports_full = _report_rows(conn, since, until)
    merge_full = _merge_rows(conn, since, until)
    wt_full = _worktrees_archived(since, until)
    bf_full = _batch_failed_rows(conn, since, until)
    git, commit_total = _all_repo_git_facts(since, until)
    due_full = _issues_due_rows(conn, day_date.isoformat())
    stale_full = _issues_stale_rows(conn, day_date)
    waiting_full = _issues_waiting_rows(conn, day_date.isoformat())
    handoffs_full = _all_handoffs()
    decisions_full = _decisions_open_rows(conn)
    untriaged_full = _untriaged_new_rows(conn, since, until,
                                         day_date.isoformat())
    merges_failed_full = [r for r in merge_full if r["state"] == "failed"]
    looks_full = _looks_done(conn, measured_at, day_date.isoformat())
    memory_full = _memory_pending()
    flow = _flow(conn, since, until)
    bf_entries = [_batch_failed_entry(r) for r in bf_full][:LIST_CAP]

    done = {
        "issues_closed": closed_full[:LIST_CAP],
        "reports": reports_full[:LIST_CAP],
        "merges": [_merge_entry(r) for r in merge_full][:LIST_CAP],
        "git": git,
        "worktrees_archived": wt_full[:LIST_CAP],
        "batch_failed": bf_entries,
    }
    ahead = {
        "issues_due": due_full[:LIST_CAP],
        "issues_stale": stale_full[:LIST_CAP],
        "issues_waiting": waiting_full[:LIST_CAP],
        "handoffs": handoffs_full[:LIST_CAP],
        "loose_ends": {
            "batch_failed": bf_entries,
            "merges_failed": [_merges_failed_entry(r)
                              for r in merges_failed_full][:LIST_CAP],
            "decisions_open": decisions_full[:LIST_CAP],
        },
        "looks_done": {k: v[:LIST_CAP] for k, v in looks_full.items()},
        "memory_pending": memory_full[:LIST_CAP],
        "untriaged_new": untriaged_full[:LIST_CAP],
    }
    counts = {
        "issues_closed": len(closed_full),
        "issues_closed_machine": sum(1 for r in closed_full if r["machine"]),
        "reports": len(reports_full),
        "merges": len(merge_full),
        "merges_failed": len(merges_failed_full),
        "commits": commit_total,
        "worktrees_archived": len(wt_full),
        "batch_failed": len(bf_full),
        "issues_due": len(due_full),
        "issues_stale": len(stale_full),
        "issues_waiting": len(waiting_full),
        "handoffs": len(handoffs_full),
        "decisions_open": len(decisions_full),
        "flow_created": flow["created"],
        "flow_closed": flow["closed"],
        "flow_created_and_closed": flow["created_and_closed"],
        "flow_net": flow["net"],
        "open_now": flow["open_now"],
        "looks_done_merged_request": len(looks_full["merged_request"]),
        "looks_done_decisions_settled": len(looks_full["decisions_settled"]),
        "looks_done_no_trace": len(looks_full["no_trace"]),
        "looks_done_issues": len({r["id"] for rows in looks_full.values()
                                  for r in rows}),
        "memory_pending": len(memory_full),
        "untriaged_new": len(untriaged_full),
    }
    return done, ahead, flow, counts


def collect(slot, day, force=False, at=None):
    """사실을 재고 `facts.json` 을 쓴다. (facts dict, skipped bool) 반환.

    `day` 는 브리핑이 도는 날이다. 창은 «마감» 이 `day` 00:00~다음 날 00:00,
    «개시» 가 직전 마감 이후~`measured_at`(`open_window`)이다. **ahead 는 두
    슬롯이 똑같이 잰다**(#602 D1). 접힌 날은 아무것도 안 재고 counts 를 비운다."""
    if slot not in briefing_paths.SLOTS:
        raise ValueError(f"알 수 없는 슬롯: {slot}")
    day_date = _parse_day(day)
    day_str = day_date.isoformat()
    measured_at = _parse_at(at, day_str)

    is_holiday, reason, guard = _holiday_status()
    skip = is_holiday and not force

    if slot == "close":
        about_date = day_date
        since, until = window_for(day_date)
        basis = "day"
    else:
        about_date = previous_workday(day_date)
        since, until, basis = open_window(day_date, measured_at)

    done, ahead, flow, counts = _empty_done(), None, None, {}
    baseline = baseline_status = baseline_outside = None
    history_days, history = [], []
    if not skip:
        history_days, history = _history(day_date)
        conn = _connect_ro()
        try:
            done, ahead, flow, counts = _measure(
                conn, day_date, since, until, measured_at)
            if slot == "close":
                baseline, baseline_status, baseline_outside = _baseline(
                    conn, day_str, since, until)
        finally:
            conn.close()

    facts = {
        "schema": FACTS_SCHEMA,
        "slot": slot,
        "day": day_str,
        "about": about_date.isoformat(),
        "measured_at": measured_at,
        "window": {"since": since, "until": until, "basis": basis},
        "holiday": {"skip": is_holiday, "reason": reason, "guard": guard},
        "folded": skip,
        "done": done,
        "ahead": ahead,
        "flow": flow,
        "baseline": baseline,
        "baseline_status": baseline_status,
        "baseline_outside": baseline_outside,
        "history": history,
        "history_days": history_days,
        "counts": counts,
    }
    _write_facts(day_str, slot, facts)
    return facts, skip


def _write_facts(day, slot, facts):
    _atomic_write(facts_path(day, slot), (json.dumps(facts, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


# ── 사람이 읽는 요약(--json 아닐 때) ─────────────────────────────────────

def _human_summary(facts):
    c = facts["counts"]
    w = facts["window"]
    slot_label = briefing_paths.SLOT_LABEL[facts["slot"]]
    lines = [f"{slot_label} 브리핑 집계 — 대상 {facts['about']}"
             f"(창 {w['since']}~{w['until']}, {w.get('basis', '')})"]
    if not c:
        lines.append("접힌 날 — 잰 것 없음")
        return "\n".join(lines)
    lines += [
        f"닫힘 {c['issues_closed']}(기계 {c['issues_closed_machine']}) · "
        f"리포트 {c['reports']} · 머지 {c['merges']}(실패 {c['merges_failed']}) · "
        f"커밋 {c['commits']} · 정리된 워크트리 {c['worktrees_archived']} · "
        f"실패 배치 {c['batch_failed']}",
        f"열림 {c['flow_created']} · 닫힘 {c['flow_closed']} · "
        f"순증 {c['flow_net']:+d} · 열린 이슈 {c['open_now']}",
        f"기한 지남 {c['issues_due']} · 정체 {c['issues_stale']} · "
        f"대기 {c['issues_waiting']} · 인계 {c['handoffs']} · "
        f"열린 결정 {c['decisions_open']} · 끝난 정황 {c['looks_done_issues']} · "
        f"메모리 대기 {c['memory_pending']}",
    ]
    return "\n".join(lines)


# ── note.json(세션이 쓰는 판단 파일) — task-2-brief.md §2 ──────────────────
#
# **verdict 가 곧 게이트다.** 없거나 문자열이 아니거나 200자를 넘으면 note
# 전체를 버리고 「판단 없음」으로 떨어진다(자르지 않는다 — 상한이 무르면
# 카드가 문단이 된다). 그 밖의 알려진 키는 타입이 틀리면 **그 키만**
# 기본값(빈 목록)으로 떨어진다. 모르는 키는 무시한다(앞으로 늘 수 있다).

NOTE_VERDICT_MAX = 200
NOTE_LINE_MAX = 200
NOTE_SUMMARY_MAX_LINES = 8
NOTE_SUGGESTIONS_MAX = 5
NOTE_FIRST_MAX = 60
NOTE_THREADS_MAX = 6
NOTE_LABEL_MAX = 40
NOTE_BASELINE_MAX = 400

# 근거 대조 표(spec §2.3) — 키는 facts 경로, 값은 그 목록 항목에서 `ref` 와
# 맞춰 볼 필드. 지침 표가 이 키를 전부 싣는지는 그물이 잰다.
_BASIS_FIELDS = {
    "ahead.issues_due": "id",
    "ahead.issues_stale": "id",
    "ahead.issues_waiting": "id",
    "ahead.looks_done.merged_request": "id",
    "ahead.looks_done.decisions_settled": "id",
    "ahead.looks_done.no_trace": "id",
    "ahead.loose_ends.decisions_open": "addr",
    "ahead.handoffs": "worktree",
    "ahead.loose_ends.merges_failed": "branch",
    "ahead.loose_ends.batch_failed": "key",
    "ahead.memory_pending": "file",
}


def _clip_lines(raw):
    if not isinstance(raw, list):
        return []
    return [s[:NOTE_LINE_MAX] for s in raw
           if isinstance(s, str)][:NOTE_SUMMARY_MAX_LINES]


def _clip_suggestions(raw):
    """`url` 은 `config.OPS_SVC_BASE` 로 시작하는 값만 통과한다. facts 의
    url 은 전부 `_issue_url` 이 만들어 이 모양
    (`f"{config.OPS_SVC_BASE}/issues/{iid}"`) 이고, 이 허용목록은
    `notifications.py::_safe_loc` 과 같은 논거다 — `_linked` 는 escape 만
    하고 scheme 을 안 보므로, 여기서 거르지 않으면 `javascript:` 가 살아
    있는 href 로 렌더된다. 옛 http 관제소 URL 은 판정 전에
    `config.upgrade_console_url` 로 접는다(#732)."""
    if not isinstance(raw, list):
        return []
    url_prefix = config.OPS_SVC_BASE.rstrip("/") + "/"
    out = []
    for s in raw[:NOTE_SUGGESTIONS_MAX]:
        if not isinstance(s, dict):
            continue
        title = s.get("title")
        if not isinstance(title, str) or not title:
            continue
        why = s.get("why")
        url = s.get("url")
        url = config.upgrade_console_url(url)   # 전환 전 note 의 옛 http URL(#732)
        if not isinstance(url, str) or not url.startswith(url_prefix):
            url = ""
        out.append({
            "title": title[:NOTE_LINE_MAX],
            "why": why[:NOTE_LINE_MAX] if isinstance(why, str) else "",
            "url": url,
        })
    return out


def _clip_str(v, limit):
    return v[:limit] if isinstance(v, str) else ""


def _facts_list(facts, key):
    cur = facts
    for part in key.split("."):
        if not isinstance(cur, dict):
            return []
        cur = cur.get(part)
    return cur if isinstance(cur, list) else []


def _resolve_basis(facts, key, ref):
    """근거가 가리키는 facts 항목, 못 찾으면 None. `ref` 는 세션이 쓴 값이라
    정수와 문자열과 `#` 접두가 섞여 온다 — 문자열로 맞춰 비교한다."""
    field = _BASIS_FIELDS.get(key)
    if field is None or ref is None or isinstance(ref, bool):
        return None
    want = str(ref).strip().lstrip("#")
    if not want:
        return None
    for item in _facts_list(facts, key):
        if isinstance(item, dict) and str(item.get(field, "")) == want:
            return item
    return None


def _clip_suggestions_v2(raw, facts):
    """schema 2 제안. **세션이 쓴 `url` 은 읽지 않는다** — 링크는 근거가
    가리키는 facts 항목의 `url` 만 쓴다(1차에서 없는 url 을 인용하라는 지시가
    지어내기를 불렀다). 근거를 못 찾은 제안도 남기고 `basis_ok=False` 로 둔다."""
    if not isinstance(raw, list):
        return []
    out = []
    for s in raw[:NOTE_SUGGESTIONS_MAX]:
        if not isinstance(s, dict):
            continue
        title = s.get("title")
        if not isinstance(title, str) or not title:
            continue
        basis = s.get("basis") if isinstance(s.get("basis"), dict) else {}
        key = basis.get("key") if isinstance(basis.get("key"), str) else ""
        ref = basis.get("ref")
        if isinstance(ref, bool) or not isinstance(ref, (str, int)):
            ref = ""
        item = _resolve_basis(facts, key, ref) if facts else None
        out.append({
            "title": title[:NOTE_LINE_MAX],
            "why": _clip_str(s.get("why"), NOTE_LINE_MAX),
            "basis": {"key": key, "ref": ref},
            "basis_ok": item is not None,
            "url": (item.get("url") or "") if item is not None else "",
            "first_action": _clip_str(s.get("first_action"), NOTE_LINE_MAX),
            "acceptance": _clip_str(s.get("acceptance"), NOTE_LINE_MAX),
        })
    return out


def _clip_threads(raw):
    if not isinstance(raw, list):
        return []
    out = []
    for t in raw[:NOTE_THREADS_MAX]:
        if not isinstance(t, dict):
            continue
        label = t.get("label")
        if not isinstance(label, str) or not label:
            continue
        issues = t.get("issues") if isinstance(t.get("issues"), list) else []
        out.append({
            "label": label[:NOTE_LABEL_MAX],
            "issues": [i for i in issues
                       if isinstance(i, int) and not isinstance(i, bool)],
            "happened": _clip_str(t.get("happened"), NOTE_LINE_MAX),
            "handled": _clip_str(t.get("handled"), NOTE_LINE_MAX),
            "changed": _clip_str(t.get("changed"), NOTE_LINE_MAX),
        })
    return out


def load_note(day, slot, facts=None, path=None):
    """(note 또는 None, 판단없음 사유) — 사유가 빈 문자열이면 note 가 유효하다.

    `verdict` 가 게이트다(schema 무관). 그 밖의 알려진 키는 틀리면 그 키만
    기본값으로 떨어지고 모르는 키는 무시한다. `schema` 가 2 가 아니면 1차
    계약으로 읽는다. schema 2 «개시» 제안의 근거는 `facts`(같은 슬롯의
    facts.json 내용)와 대조한다 — `facts` 가 없으면 모든 근거가 확인 안 됨이다.
    `path` 는 아직 제자리에 놓지 않은 글을 잴 때 준다."""
    try:
        with open(path or note_path(day, slot), encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return None, "note.json 이 없다"
    except (OSError, ValueError):
        return None, "note.json 을 읽을 수 없다(깨짐)"
    if not isinstance(raw, dict):
        return None, "note.json 형식이 이상하다"

    verdict = raw.get("verdict")
    if not isinstance(verdict, str):
        return None, "verdict 가 없다"
    if len(verdict) > NOTE_VERDICT_MAX:
        return None, "verdict 가 %d자를 넘는다" % NOTE_VERDICT_MAX

    written_at = raw.get("written_at")
    written_at = written_at if isinstance(written_at, str) else ""
    if raw.get("schema") != 2:
        return {
            "schema": 1,
            "verdict": verdict,
            "summary_lines": _clip_lines(raw.get("summary_lines")),
            "suggestions": _clip_suggestions(raw.get("suggestions")),
            "written_at": written_at,
        }, ""
    note = {"schema": 2, "verdict": verdict, "written_at": written_at}
    if slot == "open":
        first = raw.get("first")
        note["first"] = (first if isinstance(first, str)
                         and len(first) <= NOTE_FIRST_MAX else "")
        note["suggestions"] = _clip_suggestions_v2(raw.get("suggestions"),
                                                   facts)
    else:
        note["threads"] = _clip_threads(raw.get("threads"))
        note["baseline_note"] = _clip_str(raw.get("baseline_note"),
                                          NOTE_BASELINE_MAX)
    return note, ""


# ── 세션이 따를 note 작성 지침(spec §2.6) ────────────────────────────────
#
# 검증기(`load_note`)와 한 파일에 둔다 — 스키마를 바꿀 때 지시문이 다른 파일
# (batch.py payload)에서 낡지 않게. `@NOTE_CMD@` 는 `guide_text` 가 채운다.

GUIDE_OPEN = """\
«개시» note.json 작성 지침 (schema 2)

이 지침은 `briefing.py` 의 검증기(`load_note`)와 한 파일에 산다. 적힌 키 밖은
무시되고, 상한을 넘긴 값은 잘리거나 버려진다.

## 보내는 법
파일을 직접 쓰지 않는다. JSON 을 아래 명령의 표준 입력으로 보낸다. 다시 보내면 덮어쓴다.
`@NOTE_CMD@`

## 필드
- `schema`: 2
- `written_at`: 작성 시각, `YYYY-MM-DDTHH:MM:SS`
- `first`: 오늘 첫 일 한 줄, 60자 이내. 폰 알림 제목에 그대로 들어간다.
  넘으면 이 키만 버려지고 첫 제안의 `title` 이 대신 쓰인다.
- `verdict`: 오늘을 어떻게 시작할지 한 문장, 200자 이내. 없거나 넘으면 note
  전체가 버려지고 페이지에 「판단 없음」이 뜬다.
- `suggestions`: 최대 5건. 항목마다 다섯 키를 쓴다(각 200자 이내).
  - `title`: 무엇을 할지
  - `why`: 왜 지금인지 한 줄
  - `basis`: `{"key": <아래 표의 키>, "ref": <그 목록 항목의 대조 필드 값>}`
  - `first_action`: 세션을 띄우면 처음 할 일 한 줄
  - `acceptance`: 합격선 초안 한 줄. 「~는 밖」 경계를 반드시 넣는다

## 근거 표 — 제안마다 하나
| key | ref 에 넣을 값 |
|---|---|
| `ahead.issues_due` | 항목의 `id` |
| `ahead.issues_stale` | 항목의 `id` |
| `ahead.issues_waiting` | 항목의 `id` |
| `ahead.looks_done.merged_request` | 항목의 `id` |
| `ahead.looks_done.decisions_settled` | 항목의 `id` |
| `ahead.looks_done.no_trace` | 항목의 `id` |
| `ahead.loose_ends.decisions_open` | 항목의 `addr`(예: `"602.3"`) |
| `ahead.handoffs` | 항목의 `worktree` |
| `ahead.loose_ends.merges_failed` | 항목의 `branch` |
| `ahead.loose_ends.batch_failed` | 항목의 `key` |
| `ahead.memory_pending` | 항목의 `file` |

코드가 `ref` 를 facts 목록과 대조한다. 못 찾으면 페이지에 「근거 확인 안 됨」이
붙는다. 링크는 코드가 그 facts 항목에서 붙이니 `url` 키는 쓰지 마라(써도 안 읽는다).

## 규칙
1. 기계 세션을 멈춰 세운 자리를 푸는 사용자 행동이 먼저다. 열린 결정
   (`decisions_open`), 인계 대기(`handoffs`), 메모리의 ⏸와 잔여(`memory_pending`)를
   근거로 한 제안을 앞에 두고, 새 판(`issues_*`, `merges_failed`, `batch_failed`)은
   그다음에 둔다. 페이지는 앞의 세 근거를 「너만 풀 수 있는 것」 칸에, 나머지를
   「오늘 이 셋」 칸에 나눠 그린다.
2. `ahead.looks_done` 후보는 코드가 「닫거나 접을 후보」 칸에 따로 그린다. 같은
   이슈를 제안으로 다시 올리지 마라.
3. 근거가 인계문(`ahead.handoffs`)이면 `first_action` 은 그 항목의 `first_action` 을
   그대로 옮긴다. 그 값이 비어 있으면 「HANDOFF.md 를 읽고 재개 지점을 확인한다」로
   쓴다.
4. 간밤에 생긴 일은 `facts.window` 창(since~until)의 `done` 이다. `window.basis` 가
   `prev_close` 면 직전 마감 이후, `prev_workday` 면 직전 근무일 0시 이후다.
   `facts.about` 은 직전 근무일 날짜다. 연휴 뒤라면 며칠 전일 수 있으니 「어제」로
   뭉뚱그리지 마라.
5. 없는 값을 지어내지 않는다. 근거로 삼을 항목이 facts 에 없으면 그 제안을 빼라.
   5건을 채우려고 늘리지 마라.
6. `verdict` 와 `first` 에 건수를 늘어놓지 마라. 숫자는 페이지가 facts 에서 그린다.
"""

GUIDE_CLOSE = """\
«마감» note.json 작성 지침 (schema 2)

이 지침은 `briefing.py` 의 검증기(`load_note`)와 한 파일에 산다. 적힌 키 밖은
무시되고, 상한을 넘긴 값은 잘리거나 버려진다.

## 보내는 법
파일을 직접 쓰지 않는다. JSON 을 아래 명령의 표준 입력으로 보낸다. 다시 보내면 덮어쓴다.
`@NOTE_CMD@`

## 필드
- `schema`: 2
- `written_at`: 작성 시각, `YYYY-MM-DDTHH:MM:SS`
- `verdict`: 오늘에 대한 평가 한 줄, 200자 이내. 폰 알림 제목에 그대로 들어간다.
  없거나 넘으면 note 전체가 버려지고 「판단 없음」이 뜬다.
- `threads`: 최대 6건. 오늘 있었던 일을 판(줄기) 단위로 묶는다.
  - `label`: 줄기 이름, 40자 이내
  - `issues`: 이 줄기에 든 이슈 번호 목록(정수)
  - `happened`: 무엇이 있었나(200자 이내)
  - `handled`: 어떻게 처리했나(200자 이내)
  - `changed`: 그래서 무엇이 달라졌나(200자 이내)
- `baseline_note`: 아침 제안의 결말과 제안 밖에서 튀어나온 일을 두고 쓴 한 문단,
  400자 이내.

## 규칙
1. `verdict` 는 평가다. 「이슈 몇 건 닫음」 같은 건수 나열을 쓰지 마라. 열림, 닫힘,
   순증, 열린 결정은 페이지의 흐름 칸이 facts 에서 그린다. 무엇이 나아졌고 무엇이
   그대로인지를 말하라.
2. 줄기는 판 단위로 묶는다. 이슈 하나가 판 하나일 수도, 이슈 여럿이 한 판일 수도
   있다. 커밋 단위로 쪼개지 마라.
3. `facts.history` 에 같은 판의 라벨이 있으면 그 라벨을 글자 그대로 다시 쓴다.
   페이지가 같은 라벨이 이어진 근무일 수로 「N일째」를 붙이는데, 한 글자라도
   다르면 이어짐이 끊긴다.
4. 아침 제안의 결말은 `facts.baseline` 이 코드로 잰 값이다(`closed` 닫힘,
   `progressed` 진척, `untouched` 손 안 댐, `unknown` 모름). `baseline_note` 는 그 표를
   되풀이하지 말고, 왜 그렇게 됐는지와 `facts.baseline_outside`(제안 밖에서 닫힌
   이슈)가 무엇이었는지를 쓴다. `facts.baseline_status` 가 `no_note` 면 아침 제안
   기록이 없었다고 쓴다.
5. `changed` 에는 실제로 달라진 것을 쓴다. 배포됨, 사용자가 쓸 수 있게 됨, 막힌 것이
   풀림 같은 것이다. 모르면 「확인 안 됨」이라고 쓴다.
6. 실패(`facts.done.batch_failed`, 실패한 머지)는 해당 줄기에 적거나 줄기 하나로
   따로 세운다. 조용히 빼지 마라.
7. 없는 값을 지어내지 않는다.
"""


def guide_text(slot, day):
    """배치 세션이 따를 지침. note 는 콘솔에 보낸다(`bin/briefing`). 지난 날짜를 다시 만들 때만 그 날짜를 받는 `briefing.py` 를 적는다."""
    template = GUIDE_OPEN if slot == "open" else GUIDE_CLOSE
    cmd = ("%s/briefing note %s" % (config.CLI_BIN, briefing_paths.SLOT_LABEL[slot]) if day == today()
           else "python3 %s note --slot %s --day %s" % (os.path.abspath(__file__), slot, day))
    return template.replace("@NOTE_CMD@", cmd)


# ── report.html 렌더 — task-2-brief.md §5 ───────────────────────────────
#
# 옛 `nightly._REPORT_CSS`/`nightly.render`(#742 에서 걷었다)와 같은 모양을
# 쓴다("새 디자인 언어를 만들지 마라"). 이 모듈은 `nightly.py` 를 import 하지
# 않고 같은 CSS 를 복제해 들었다 — Task 1/3 이 이미 그린 의존 경계(briefing.py
# 는 nightly.py 를 모른다)를 넘지 않는다. 그 생성기가 걷힌 지금은 이쪽이 원본이다.
_REPORT_CSS = """
body{font:14px/1.6 system-ui,-apple-system,sans-serif;margin:2rem auto;max-width:62rem;padding:0 1rem}
table{border-collapse:collapse;width:100%;margin:.5rem 0}
td,th{border:1px solid #ddd;padding:.4rem .6rem}
th{background:#f6f6f6;text-align:left}
pre{background:#f6f6f6;padding:.8rem;overflow-x:auto;white-space:pre-wrap}
code{background:#f0f0f0;padding:.1rem .3rem;border-radius:3px}
.s{font-size:1.25rem;font-weight:700}
.m{color:#666}
.warn{color:#b45309}
.card{border:1px solid #ddd;border-radius:6px;padding:.8rem 1rem;margin:.5rem 0}
@media (max-width:40rem){
body{margin:1rem auto;overflow-wrap:anywhere}
table.st,table.st tbody,table.st tr,table.st td{display:block}
table.st thead{display:none}
table.st tr{border:1px solid #ddd;border-radius:6px;padding:.3rem .6rem;margin:.4rem 0}
table.st td{border:0;padding:.1rem 0}
table.st td:empty{display:none}
table.st td:first-child{font-weight:600}
table.st td+td::before{content:attr(data-label);color:#666;font-size:.85em;margin-right:.5em}
}
"""

# 「무엇이 남았나」 카드의 불릿 상한 — 전체 목록은 그 아래 <details> 원자료가
# 든다. 30초 안에 답이 나와야 하는 카드가 LIST_CAP(20)건씩 세 갈래를 다
# 얹으면 그 자체로 스크롤 문단이 된다.
_TOP_ITEM_CAP = 6

_SCORE_METRICS = (
    ("issues_closed", "닫은 이슈"), ("reports", "리포트"),
    ("merges", "머지"), ("commits", "커밋"),
    ("worktrees_archived", "정리된 워크트리"))


def _esc(v):
    """`html.escape`(quote 포함이 기본값)를 통과하지 않은 값은 마크업에
    닿지 않는다 — 로그·제목·커밋 제목은 전부 사람·도구가 쓴 자유 문자열이라
    타입도 못 믿는다(None·dict 등이 와도 str() 로 먼저 깐다)."""
    return html.escape("" if v is None else str(v))


def _linked(url, text):
    if not url:
        return _esc(text)
    return '<a href="%s">%s</a>' % (_esc(url), _esc(text))


def _issue_cell(iid, title):
    if iid is None:
        return _esc(title)
    return _linked(_issue_url(iid), title)


def _cap_items(items):
    if len(items) <= _TOP_ITEM_CAP:
        return items
    return items[:_TOP_ITEM_CAP] + [
        "…외 %d건 더 — 아래 사실 원자료 참조" % (len(items) - _TOP_ITEM_CAP)]


def _table(headers, rows):
    """`rows` 는 이미 이스케이프된 셀 문자열의 시퀀스. 빈 `rows` 는 호출부가
    걸러낸다(빈 표는 그리지 않는다).

    열이 셋 이상인 표는 `st` 로 표시해 폰 너비에서 행마다 카드로 쌓는다(#629) —
    390px 에 4열을 세우면 좁은 열이 한 글자씩 꺾이고 표가 화면 밖으로 밀린다.
    쌓인 셀은 머리글을 잃으니 `data-label` 로 들고 간다."""
    head = "".join("<th>%s</th>" % h for h in headers)
    body = "".join(
        "<tr>%s</tr>" % "".join(
            '<td data-label="%s">%s</td>' % (
                _esc(headers[i] if i < len(headers) else ""), c)
            for i, c in enumerate(r))
        for r in rows)
    cls = ' class="st"' if len(headers) >= 3 else ""
    return "<table%s><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (
        cls, head, body)


def _issues_closed_table(rows):
    if not rows:
        return ""
    body_rows = [(_issue_cell(r["id"], r["title"]),
                 "기계" if r.get("machine") else "사람", _esc(r["at"]))
                for r in rows]
    return "<h3>닫은 이슈</h3>" + _table(("이슈", "누가", "시각"), body_rows)


def _reports_table(rows):
    if not rows:
        return ""
    body_rows = [(_issue_cell(r["id"], r["title"]), _esc(r.get("detail", "")),
                 _esc(r["at"])) for r in rows]
    return "<h3>리포트</h3>" + _table(("이슈", "내용", "시각"), body_rows)


def _merges_table(rows):
    if not rows:
        return ""
    body_rows = [(_issue_cell(r.get("id"), r.get("branch", "")),
                 _esc(r.get("repo", "")),
                 "성공" if r.get("state") == "merged" else "실패",
                 _esc((r.get("sha") or "")[:12]), _esc(r.get("at", "")))
                for r in rows]
    return "<h3>머지</h3>" + _table(
        ("브랜치(이슈)", "저장소", "결과", "SHA", "시각"), body_rows)


def _worktrees_table(rows):
    if not rows:
        return ""
    body_rows = [(_esc(r["branch"]), _esc(r["dir"])) for r in rows]
    return "<h3>정리된 워크트리</h3>" + _table(("브랜치", "보관 경로"), body_rows)


def _batch_failed_table(rows, heading="실패 배치"):
    if not rows:
        return ""
    body_rows = [(_esc(r["key"]), _esc(r.get("slot", "")), _esc(r["at"]),
                 _esc(r.get("detail", ""))) for r in rows]
    return "<h3>%s</h3>" % _esc(heading) + _table(
        ("잡", "슬롯", "시각", "내용"), body_rows)


def _merges_failed_table(rows):
    if not rows:
        return ""
    body_rows = [(_issue_cell(r.get("id"), r.get("branch", "")),
                 _esc(r.get("repo", "")), _esc(r.get("at", "")),
                 _esc(r.get("detail", ""))) for r in rows]
    return "<h3>실패한 머지</h3>" + _table(
        ("브랜치(이슈)", "저장소", "시각", "내용"), body_rows)


def _issues_due_table(rows):
    if not rows:
        return ""
    body_rows = [(_linked(r["url"], r["title"]), _esc(r.get("due", "")),
                 _esc(r.get("promised", ""))) for r in rows]
    return "<h3>마감 지난 이슈</h3>" + _table(("이슈", "마감", "약속"), body_rows)


def _issues_stale_table(rows):
    if not rows:
        return ""
    body_rows = [(_linked(r["url"], r["title"]), _esc(r.get("updated", "")),
                 _esc(r.get("days", ""))) for r in rows]
    return "<h3>정체 이슈</h3>" + _table(("이슈", "최근 갱신", "경과일"), body_rows)


def _issues_waiting_table(rows):
    if not rows:
        return ""
    body_rows = [(_linked(r["url"], r["title"]), _esc(r.get("tags", "")))
                for r in rows]
    return "<h3>대기 이슈</h3>" + _table(("이슈", "태그"), body_rows)


def _handoffs_table(rows):
    if not rows:
        return ""
    body_rows = [(_esc(r.get("repo", "")), _esc(r.get("worktree", "")),
                 _esc(r.get("branch", "")), _esc(r.get("first_action", "")))
                for r in rows]
    return "<h3>인계 워크트리</h3>" + _table(
        ("저장소", "워크트리", "브랜치", "첫 액션"), body_rows)


def _decisions_table(rows):
    if not rows:
        return ""
    body_rows = [(_linked(r["url"], r["title"]), _esc(r["addr"]),
                 _esc(r.get("created", ""))) for r in rows]
    return "<h3>열린 결정</h3>" + _table(("결정", "번호", "생성"), body_rows)


def _git_section(git):
    if not git:
        return ""
    blocks = []
    for label, gf in git.items():
        if gf.get("error"):
            blocks.append("<h3>%s</h3><p class=\"m\">%s</p>" % (
                _esc(label), _esc(gf["error"])))
            continue
        blocks.append(
            "<h3>%s — <code>%s</code></h3>"
            "<p class=\"m\">ref %s · 파일 %s · +%s/-%s%s</p>" % (
                _esc(label), _esc((gf.get("head_sha") or "")[:12]),
                _esc(gf.get("ref", "")), _esc(gf.get("files_changed", 0)),
                _esc(gf.get("insertions", 0)), _esc(gf.get("deletions", 0)),
                (" · 자동동기화 제외 %s" % _esc(gf["excluded_auto_sync"])
                 if gf.get("excluded_auto_sync") else "")))
        commits = gf.get("commits") or []
        if commits:
            rows = [(_esc(c["sha"][:10]), _esc(c["subject"]), _esc(c["at"]))
                   for c in commits]
            blocks.append(_table(("SHA", "제목", "시각"), rows))
    return "<h2>커밋</h2>" + "".join(blocks)


def _what_happened_block(note, note_reason):
    if note is not None:
        out = ['<p class="s">%s</p>' % _esc(note["verdict"])]
        # v1 레이아웃이 schema 2 note 를 받을 수 있다(facts 는 1차 실물인데
        # note.json 만 새 지침으로 다시 쓰인 날) — schema 2 note 에는
        # `summary_lines` 키가 아예 없어 첨자가 KeyError 였다(#602 Task 6 리뷰).
        summary_lines = note.get("summary_lines", [])
    else:
        out = ['<p class="s warn">판단 없음 — %s</p>' % _esc(note_reason)]
        summary_lines = []
    if summary_lines:
        out.append("<ul>%s</ul>" % "".join(
            "<li>%s</li>" % _esc(s) for s in summary_lines))
    return "".join(out)


def _what_remains_block(facts):
    items = []
    if facts["slot"] == "open":
        loose = ((facts.get("ahead") or {}).get("loose_ends")) or {}
        for r in loose.get("merges_failed") or []:
            items.append("머지 실패 — %s/%s" % (
                _esc(r.get("repo", "")), _esc(r.get("branch", ""))))
        for r in loose.get("batch_failed") or []:
            items.append("배치 실패 — %s" % _esc(r.get("key", "")))
        for r in loose.get("decisions_open") or []:
            items.append(_linked(r["url"], "결정 대기 — %s" % r["title"]))
    else:
        for r in (facts.get("done") or {}).get("batch_failed") or []:
            items.append("배치 실패 — %s" % _esc(r.get("key", "")))
        for r in (facts.get("done") or {}).get("merges") or []:
            if r.get("state") == "failed":
                items.append("머지 실패 — %s/%s" % (
                    _esc(r.get("repo", "")), _esc(r.get("branch", ""))))
    if not items:
        return '<p class="m">남은 것 없음</p>'
    items = _cap_items(items)
    return "<ul>%s</ul>" % "".join("<li>%s</li>" % i for i in items)


def _what_next_block(note):
    suggestions = note["suggestions"] if note is not None else []
    if not suggestions:
        return '<p class="m">제안 없음</p>'
    items = []
    for s in suggestions:
        text = s["title"] + (" — " + s["why"] if s["why"] else "")
        items.append(_linked(s["url"], text) if s["url"] else _esc(text))
    return "<ul>%s</ul>" % "".join("<li>%s</li>" % i for i in items)


def _top_card(facts, note, note_reason):
    """맨 위 카드 — 30초 안에 답이 나와야 하는 세 물음(task-2-brief.md §5).
    「무엇부터 하나」는 «개시» 전용이라 «마감» 은 이 칸을 아예 안 그린다."""
    parts = [
        '<div class="card"><h2>무엇을 했나</h2>%s</div>'
        % _what_happened_block(note, note_reason),
        '<div class="card"><h2>무엇이 남았나</h2>%s</div>'
        % _what_remains_block(facts),
    ]
    if facts["slot"] == "open":
        parts.append(
            '<div class="card"><h2>무엇부터 하나</h2>%s</div>'
            % _what_next_block(note))
    return "".join(parts)


def _score_table(counts):
    rows = []
    for key, label in _SCORE_METRICS:
        n = counts.get(key, 0)
        if not n:
            continue
        extra = ""
        if key == "issues_closed" and counts.get("issues_closed_machine"):
            extra = " (기계 %d)" % counts["issues_closed_machine"]
        elif key == "merges" and counts.get("merges_failed"):
            extra = " (실패 %d)" % counts["merges_failed"]
        rows.append((_esc(label), "%d%s" % (n, extra)))
    if not rows:
        return '<p class="m">오늘 집계된 성과 없음</p>'
    return "<h2>성과</h2>" + _table(("항목", "건수"), rows)


def _memory_pending_table(rows, known):
    """메모리 ⏸·잔여 표. `known` 은 **실존하는 이슈 번호 집합**이다.

    집계가 이미 `url` 을 실존으로 걸렀는데 여기서 또 보는 이유: 리포트는
    **굽는 시점**에 그려지고 facts 는 그 전에 재 둔 것이라, 그 사이에 닫히고
    지워진 이슈가 있으면 옛 facts 의 url 이 죽은 링크가 된다. 굽는 자리에서
    한 번 더 본다.

    **앵커는 옛 url 이 아니라 굽는 시점에 살아 있는 번호로 짓는다**(최종 리뷰
    Important). 한 줄에 번호가 둘일 때 "하나라도 살아 있으면 옛 url 을 그대로
    둔다" 로 재면, 집계 때 살아 있던 A 가 지워지고 B 만 남은 줄이 **죽은 A 를
    가리킨 채** B 의 생존으로 확인을 통과한다. 집계 시점 `url` 은 facts 계약에
    남겨 두되 여기서는 안 읽는다.

    이 표의 이슈 칸(`#N` 나열)은 앵커를 안 만든다 — 본문 전체를 지나는
    `_link_issue_refs` 가 같은 확인을 거쳐 링크를 건다."""
    if not rows:
        return ""

    def cell(r):
        first = next((i for i in r.get("issues") or [] if i in known), None)
        return (_linked(_issue_url(first), r.get("text", ""))
                if first is not None else _esc(r.get("text", "")))

    return "<h3>메모리 ⏸·잔여</h3>" + _table(("줄", "파일", "이슈"), [
        (cell(r), _esc(r.get("file", "")),
         _esc(" ".join("#%d" % i for i in r.get("issues") or [])))
        for r in rows])


def _notices(facts, note, note_reason):
    holiday = facts.get("holiday") or {}
    counts = facts.get("counts") or {}
    out = []
    if note is None:
        out.append('<p class="warn">판단 없음 — %s</p>' % _esc(note_reason))
    if holiday.get("skip"):
        out.append('<p class="m">휴일 접힘 — %s</p>' % _esc(
            holiday.get("reason") or ""))
    # **모든 축이 0이어도 리포트는 뜬다** — 그 사실 자체가 출처가 죽었는지
    # 판단할 유일한 신호다. 조용히 빈 화면을 내지 않는다.
    if not any(counts.values()):
        out.append(
            '<p class="s warn">오늘 센 것이 없다 — %s 집계가 전부 0이다.</p>'
            % _esc(facts.get("about", "")))
    return "".join(out)


def _details_html(facts):
    done = facts.get("done") or {}
    ahead = facts.get("ahead")
    blocks = [
        _issues_closed_table(done.get("issues_closed") or []),
        _reports_table(done.get("reports") or []),
        _merges_table(done.get("merges") or []),
        _git_section(done.get("git") or {}),
        _worktrees_table(done.get("worktrees_archived") or []),
        _batch_failed_table(done.get("batch_failed") or []),
    ]
    if ahead is not None:
        loose = ahead.get("loose_ends") or {}
        mem = ahead.get("memory_pending") or []
        blocks += [
            _issues_due_table(ahead.get("issues_due") or []),
            _issues_stale_table(ahead.get("issues_stale") or []),
            _issues_waiting_table(ahead.get("issues_waiting") or []),
            _handoffs_table(ahead.get("handoffs") or []),
            _merges_failed_table(loose.get("merges_failed") or []),
            _batch_failed_table(
                loose.get("batch_failed") or [], "남은 실패 배치"),
            _decisions_table(loose.get("decisions_open") or []),
            _memory_pending_table(mem, _known_issue_ids(
                i for r in mem for i in r.get("issues") or [])),
        ]
    body = "".join(b for b in blocks if b)
    return ("<details><summary>사실 원자료</summary>%s</details>" % body
            if body else "")


def _known_issue_ids(ids):
    """후보 번호 중 **실존하는 것만**(이슈 #715 리뷰 1차).

    확인을 못 하면 **빈 집합**이다(fail-closed) — 없는 곳으로 보내는 링크는
    없느니만 못하고, 링크 하나 때문에 리포트를 못 굽게 하지도 않는다.
    `console._known_issue_ids` 와 같은 계약이고, 이쪽은 집계·굽기 경로라
    읽기 전용 연결(`_connect_ro`)을 쓴다."""
    ids = {int(i) for i in ids}
    if not ids:
        return set()
    try:
        conn = _connect_ro()
    except Exception:  # noqa: BLE001 — DB 가 없어도 리포트는 구워진다
        return set()
    try:
        return set(tracker.issue_meta_map(conn, ids))
    except Exception:  # noqa: BLE001
        return set()
    finally:
        conn.close()


def _link_issue_refs(body):
    """리포트 본문의 `#N` 을 `/issues/<n>` 링크로 — **굽는 시점에** 건다(이슈 #715).

    브리핑 화면은 구운 파일을 그대로 서빙하므로 지난 리포트는 안 바뀐다.
    지나는 것은 **본문뿐**이다 — 리포트 CSS 에는 `#666` 같은 색값이 있어
    통째로 지나가면 스타일 안에 앵커가 박힌다. 이미 앵커 안인 번호는
    `ui.link_refs` 가 건너뛴다(제목 칸의 `_issue_cell` 링크가 그렇다).

    절대 URL(`_issue_url`)은 여기서 안 쓴다 — 그건 폰 알림·메일용이고,
    리포트는 콘솔과 같은 오리진에서 서빙되므로 상대 경로가 맞다.

    확인을 못 하면 **아무것도 링크하지 않는다** — 리포트는 굽는 게 우선이고,
    없는 이슈로 보내는 링크는 없느니만 못하다."""
    ids = ui.issue_refs(body)
    if not ids:
        return body
    return ui.link_refs(body, _known_issue_ids(ids))


def _page_html(facts, body):
    body = _link_issue_refs(body)
    slot, day, about = facts["slot"], facts["day"], facts["about"]
    label = briefing_paths.SLOT_LABEL.get(slot, slot)
    git = (facts.get("done") or {}).get("git") or {}
    head_bits = " · ".join(
        "%s head <code>%s</code>" % (
            _esc(k), _esc((v.get("head_sha") or "-")[:12]))
        for k, v in git.items() if not v.get("error"))
    # viewport 선언이 없으면 폰은 980px 로 그린 뒤 화면 폭에 맞춰 줄인다 —
    # 알림을 눌러 여는 페이지인데 글자가 40% 크기로 떴다(#629, iPhone 13 실측).
    return ("""<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>%(label)s 브리핑 %(day)s</title>
<style>%(css)s</style>
<h1>%(label)s 브리핑 %(day)s</h1>
<p class="m">대상 %(about)s · 측정 %(measured_at)s%(head)s</p>
%(body)s
""" % {
        "css": _REPORT_CSS,
        "label": _esc(label), "day": _esc(day), "about": _esc(about),
        "measured_at": _esc(facts.get("measured_at", "")),
        "head": (" · " + head_bits) if head_bits else "",
        "body": body,
    }).encode("utf-8")


def _render_v1(facts, note, note_reason):
    return _page_html(facts, "\n".join([
        _notices(facts, note, note_reason),
        _top_card(facts, note, note_reason),
        _score_table(facts.get("counts") or {}),
        _details_html(facts)]))


TITLE_MAX = 90

# 「너만 풀 수 있는 것」 칸으로 가는 근거 — 기계 세션을 멈춰 세운 자리다.
_USER_ACTION_KEYS = ("ahead.loose_ends.decisions_open", "ahead.handoffs",
                     "ahead.memory_pending")

_BASIS_LABEL = {
    "ahead.issues_due": "기한 지남",
    "ahead.issues_stale": "정체",
    "ahead.issues_waiting": "대기",
    "ahead.looks_done.merged_request": "끝난 정황(머지)",
    "ahead.looks_done.decisions_settled": "끝난 정황(결정)",
    "ahead.looks_done.no_trace": "끝난 정황(흔적 없음)",
    "ahead.loose_ends.decisions_open": "열린 결정",
    "ahead.handoffs": "인계문",
    "ahead.loose_ends.merges_failed": "머지 실패",
    "ahead.loose_ends.batch_failed": "배치 실패",
    "ahead.memory_pending": "메모리",
}

_SIGNAL_LABEL = {"merged_request": "머지된 요청이 있다",
                 "decisions_settled": "결정이 전부 닫혔다",
                 "no_trace": "커밋·리포트·세션 흔적이 없다"}

_OUTCOME_LABEL = {"closed": "닫힘", "progressed": "진척",
                  "untouched": "손 안 댐", "unknown": "모름"}

_WINDOW_BASIS_LABEL = {"prev_close": "직전 마감 이후",
                       "prev_workday": "직전 근무일 0시 이후",
                       "day": "그날 하루"}


def _basis_text(basis):
    if not isinstance(basis, dict) or not basis.get("key"):
        return ""
    return "%s %s" % (_BASIS_LABEL.get(basis["key"], basis["key"]),
                      basis.get("ref", ""))


def _suggestion_card(s):
    ref_text = _basis_text(s.get("basis"))
    if s.get("basis_ok"):
        basis_html = "근거 " + _linked(s.get("url"), ref_text)
    else:
        basis_html = '<span class="warn">근거 확인 안 됨 — %s</span>' % _esc(
            ref_text)
    parts = ["<h3>%s</h3>" % _esc(s.get("title", ""))]
    if s.get("why"):
        parts.append("<p>%s</p>" % _esc(s["why"]))
    parts.append('<p class="m">%s</p>' % basis_html)
    if s.get("first_action"):
        parts.append("<p><b>첫 액션</b> %s</p>" % _esc(s["first_action"]))
    if s.get("acceptance"):
        parts.append("<p><b>합격선 초안</b> %s</p>" % _esc(s["acceptance"]))
    return '<div class="card">%s</div>' % "".join(parts)


def _cards_or(items, empty):
    if not items:
        return '<p class="m">%s</p>' % _esc(empty)
    return "".join(_suggestion_card(s) for s in items)


def _untriaged_block(rows):
    """「오늘 판정할 것」 절(이슈 #703 Task 7) — 창 필터는 producer
    (`_untriaged_new_rows`)가 이미 끝냈다(그 docstring 이 근거: 소급분을
    안 실어야 매일 몇 건씩 나눠 볼 필요 없이 그날 안에 끝난다). 여기는
    빈 목록이어도 "없음" 한 줄은 반드시 낸다 — 줄 자체가 사라지면 절이
    빈 것과 안 잰 것을 구분할 수 없다(`_looks_done_block`·다른 절과 같은
    관례)."""
    rows = rows or []
    if not rows:
        return '<p class="m">새로 생긴 미판정 없음</p>'
    body_rows = [(_issue_cell(r.get("id"), r.get("title", "")),
                 _esc((r.get("created") or "")[:10]))
                for r in rows]
    return _table(("이슈", "생긴 날"), body_rows)


def _looks_done_block(ahead):
    """끝난 정황 후보를 이슈 단위로 합쳐 신호를 나란히 적는다. 세션 note 와
    무관하게 늘 그린다 — 짚는 게 아니라 닫게 하려는 칸이다."""
    looks = (ahead or {}).get("looks_done") or {}
    by_id = {}
    for sig in ("merged_request", "decisions_settled", "no_trace"):
        for r in looks.get(sig) or []:
            entry = by_id.setdefault(r.get("id"), {"row": r, "signals": []})
            entry["signals"].append(_SIGNAL_LABEL[sig])
    ids = sorted((i for i in by_id if isinstance(i, int)), reverse=True)
    if not ids:
        return '<p class="m">후보 없음</p>'
    rows = []
    for iid in ids:
        r = by_id[iid]["row"]
        rows.append((_linked(r.get("url"), "#%d %s" % (iid, r.get("title", ""))),
                     _esc(" · ".join(by_id[iid]["signals"])),
                     _esc((r.get("created") or "")[:10])))
    return _table(("이슈", "정황", "만든 날"), rows)


def _window_line(facts):
    w = facts.get("window") or {}
    return '<p class="m">창 %s ~ %s · %s</p>' % (
        _esc(w.get("since", "")), _esc(w.get("until", "")),
        _esc(_WINDOW_BASIS_LABEL.get(w.get("basis"), "")))


def _overnight_block(facts):
    done = facts.get("done") or {}
    c = facts.get("counts") or {}
    human = max(0, c.get("issues_closed", 0) - c.get("issues_closed_machine", 0))
    merges_ok = max(0, c.get("merges", 0) - c.get("merges_failed", 0))
    # 컨트롤러 판정 1 — `done["merges"]` 행은 `_merge_entry` 가 만든다. 그
    # 함수는 DB `detail` 컬럼을 `sha` 키로 담는데(`_merges_table` 의 SHA
    # 칸이 그 값을 쓴다), `_merges_failed_table` 은 `detail` 키를 읽는다.
    # 그대로 넘기면 실패 머지의 내용 칸이 항상 빈다 — `sha` 를 `detail` 로
    # 옮겨 채운다.
    failed_merges = [dict(r, detail=r.get("sha", "")) for r in done.get("merges") or []
                     if r.get("state") == "failed"]
    parts = [
        _window_line(facts),
        "<p>닫힌 이슈 %d(기계 몫 %d 별도) · 리포트 %d · 머지 %d · 커밋 %d</p>" % (
            human, c.get("issues_closed_machine", 0), c.get("reports", 0),
            merges_ok, c.get("commits", 0)),
        _batch_failed_table(done.get("batch_failed") or [], "실패한 배치"),
        _merges_failed_table(failed_merges),
    ]
    if not done.get("batch_failed") and not failed_merges:
        parts.append('<p class="m">실패 없음</p>')
    return "".join(parts)


def _flow_block(facts):
    f = facts.get("flow")
    if not f:
        return '<p class="m">흐름을 재지 않았다</p>'
    c = facts.get("counts") or {}
    rows = [("열림", "%d" % f.get("created", 0)),
            ("닫힘", "%d" % f.get("closed", 0)),
            ("그날 열고 닫음", "%d" % f.get("created_and_closed", 0)),
            ("순증", "%+d" % f.get("net", 0)),
            ("지금 열린 이슈", "%d" % f.get("open_now", 0))]
    if "decisions_open" in c:
        rows.append(("열린 결정", "%d" % c["decisions_open"]))
    return _window_line(facts) + _table(
        ("항목", "수"), [(_esc(a), _esc(b)) for a, b in rows])


_END_KIND_BUCKETS = tracker.END_KINDS + ("미상",)


def _closed_by_end_kind(rows):
    """오늘 닫힌 이슈를 종료 유형별로(완료·절단·인계 순, `tracker.END_KINDS`
    선언 순) 묶는다(이슈 #703 Task 7, spec §9.1) — 한 덩어리로 보이면
    절단·인계도 완료로 읽혀 "오늘 다 끝났다" 는 잘못된 인상을 준다(이
    함수의 존재 이유). `_issues_closed_table` 은 그대로 둔다 — 그 표는
    `<details>` 안 사실 원자료라 사람이 안 펼치고, 이 함수는 본문 섹션이다.

    `end_kind` 가 빈 행(이 판 이전에 닫힌 것·human 폼 종료·`close_parent`·
    배치로 닫힌 것 — 전부 정상이다, 옛 `facts.json` 도 이 키가 아예 없다)은
    **미상**이라는 네 번째 갈래로 세운다. 다른 값으로 추측하지 않는다
    (컨트롤러 판정) — end_kind 는 모르면 모르는 채로 둔다."""
    rows = rows or []
    if not rows:
        return '<p class="m">오늘 닫은 이슈 없음</p>'
    groups = {k: [] for k in _END_KIND_BUCKETS}
    for r in rows:
        k = r.get("end_kind") or ""
        groups[k if k in tracker.END_KINDS else "미상"].append(r)
    parts = []
    for k in _END_KIND_BUCKETS:
        g = groups[k]
        if not g:
            continue
        body_rows = [(_issue_cell(r.get("id"), r.get("title", "")),
                     _esc(r.get("verdict") or ""), _esc(r.get("at", "")))
                    for r in g]
        parts.append("<h3>%s</h3>" % _esc(k)
                     + _table(("이슈", "판정", "시각"), body_rows))
    return "".join(parts)


def _baseline_block(facts, note):
    items = facts.get("baseline")
    parts = []
    if facts.get("baseline_status") == "no_note":
        parts.append('<p class="m">아침 제안 기록이 없다 — 대조하지 못했다</p>')
    elif items:
        parts.append(_table(("아침 제안", "근거", "결말", "증거"), [
            (_esc(i.get("title", "")), _esc(_basis_text(i.get("basis"))),
             _esc(_OUTCOME_LABEL.get(i.get("outcome"), i.get("outcome", ""))),
             _esc(i.get("evidence", ""))) for i in items]))
    else:
        parts.append('<p class="m">아침 제안이 없었다</p>')
    if note is not None and note.get("baseline_note"):
        parts.append("<p>%s</p>" % _esc(note["baseline_note"]))
    outside = facts.get("baseline_outside") or {}
    if outside.get("total"):
        links = ", ".join(
            _linked(r.get("url"), "#%s %s" % (r.get("id"), r.get("title", "")))
            for r in outside.get("issues") or [])
        parts.append('<p class="m">제안 밖에서 닫힌 이슈 %d — %s</p>' % (
            outside["total"], links))
    return "".join(parts)


def _streak_days(label, facts):
    """오늘을 포함해 같은 라벨이 이어진 근무일 수. 거슬러 본 날
    (`history_days`) 중 그 라벨이 없는 날에서 끊는다(note 없는 날도 끊긴다)."""
    history = facts.get("history") or []
    n = 1
    for d in facts.get("history_days") or []:
        if any(h.get("date") == d and h.get("label") == label for h in history):
            n += 1
        else:
            break
    return n


def _threads_block(facts, note):
    threads = (note or {}).get("threads") or []
    if not threads:
        return '<p class="m">줄기 없음</p>'
    cards = []
    for t in threads:
        head = _esc(t.get("label", ""))
        n = _streak_days(t.get("label", ""), facts)
        if n >= 2:
            head += ' <span class="m">%d일째</span>' % n
        issues = " ".join(_issue_cell(i, "#%d" % i) for i in t.get("issues") or [])
        cards.append(
            '<div class="card"><h3>%s</h3>%s'
            "<p><b>무엇이 있었나</b> %s</p><p><b>어떻게 처리했나</b> %s</p>"
            "<p><b>무엇이 달라졌나</b> %s</p></div>" % (
                head, ('<p class="m">%s</p>' % issues) if issues else "",
                _esc(t.get("happened", "")), _esc(t.get("handled", "")),
                _esc(t.get("changed", ""))))
    return "".join(cards)


def _section(title, body):
    return "<section><h2>%s</h2>%s</section>" % (_esc(title), body)


def _render_v2(facts, note, note_reason):
    verdict = ('<p class="s">%s</p>' % _esc(note["verdict"])
               if note is not None else "")
    if facts["slot"] == "open":
        suggestions = (note or {}).get("suggestions") or []
        mine = [s for s in suggestions
                if (s.get("basis") or {}).get("key") in _USER_ACTION_KEYS]
        rest = [s for s in suggestions
                if (s.get("basis") or {}).get("key") not in _USER_ACTION_KEYS]
        sections = [
            _section("너만 풀 수 있는 것", _cards_or(mine, "없음")),
            _section("오늘 이 셋", _cards_or(rest, "제안 없음")),
            # 이슈 #703 Task 7 — `ahead["untriaged_new"]` 는 창(간밤) 안에
            # 새로 생긴 미판정만 담는다(producer `_untriaged_new_rows`
            # docstring 이 근거). `ahead` 는 접힌 날 None 이라 `or {}`.
            _section("오늘 판정할 것",
                     _untriaged_block((facts.get("ahead") or {}).get(
                         "untriaged_new"))),
            _section("닫거나 접을 후보", _looks_done_block(facts.get("ahead"))),
            _section("간밤에 생긴 일", _overnight_block(facts)),
        ]
    else:
        sections = [
            # 이슈 #703 Task 7 — 맨 앞 섹션. 브리프 원안은 `facts.get(
            # "issues_closed")` 로 적었지만 그 키는 최상위에 없다(`done`
            # 아래다, `_details_html`·`_overnight_block` 이 이미
            # `facts["done"]["issues_closed"]` 로 읽는 것과 같은 자리) —
            # 원안대로면 이 섹션이 항상 빈다. 실제 구조로 고쳤다.
            _section("오늘 닫은 것", _closed_by_end_kind(
                (facts.get("done") or {}).get("issues_closed"))),
            _section("아침 제안의 결말", _baseline_block(facts, note)),
            _section("줄기", _threads_block(facts, note)),
            _section("흐름", _flow_block(facts)),
        ]
    return _page_html(facts, "\n".join(
        [_notices(facts, note, note_reason), verdict] + sections
        + [_details_html(facts)]))


def render_report(facts, note, note_reason):
    """리포트 HTML(bytes). **`<script>` 0, 이벤트 핸들러 속성 0** — 콘솔과
    같은 오리진에서 REPORT_VIEW_HEADERS/REPORT_CSP 아래 서빙된다. 자유 문자열은
    `_esc` 를 거치지 않고는 마크업에 닿지 않는다. facts schema 2 이면서 note 가
    없거나 schema 2 면 v2 배치(#602), 그 밖(schema 1 실물)은 1차 배치다."""
    if facts.get("schema", 1) >= 2 and (note is None or note.get("schema") == 2):
        return _render_v2(facts, note, note_reason)
    return _render_v1(facts, note, note_reason)


def _atomic_write(path, data):
    """임시 파일에 쓰고 `os.replace` 로 원자 교체한다(task-2-brief.md §3) —
    같은 슬롯을 다시 발행해도 반쯤 쓰인 리포트가 뜨는 창이 없다."""
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".report-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ── 알림 문안 ─────────────────────────────────────────────────────────────

def _clip_title(text):
    return text if len(text) <= TITLE_MAX else text[:TITLE_MAX - 1] + "…"


def _notification_text(facts, note):
    """(title, body). **제목이 본체다** — 페이지를 안 열어도 되게 개시는 오늘
    첫 일, 마감은 평가 한 줄을 싣는다(#602). 1차의 숫자 제목과 「어제 닫은
    이슈」(월요일에 금요일을 어제라 불렀다)는 없앴다. 숫자는 본문에만 둔다."""
    slot, day = facts["slot"], facts["day"]
    c = facts.get("counts") or {}
    date_part = day[5:]
    if slot == "open":
        head = "판단 없음"
        if note is not None:
            suggestions = note.get("suggestions") or []
            head = (note.get("first")
                    or (suggestions[0].get("title") if suggestions else "")
                    or note["verdict"])
        title = _clip_title("개시 %s — %s" % (date_part, head))
    else:
        title = _clip_title("마감 %s — %s" % (
            date_part, note["verdict"] if note is not None else "판단 없음"))

    body = [note["verdict"] if note is not None
            else "판단 없음 — 사실만 집계됐다"]
    if slot == "open":
        suggestions = (note or {}).get("suggestions") or []
        mine = sum(1 for s in suggestions
                   if (s.get("basis") or {}).get("key") in _USER_ACTION_KEYS)
        body.append("너만 풀 수 있는 것 %d · 닫을 후보 %d" % (
            mine, c.get("looks_done_issues", 0)))
        if c.get("batch_failed"):
            body.append("간밤 실패 배치 %d" % c["batch_failed"])
    else:
        flow = facts.get("flow") or {}
        if flow:
            body.append("열림 %d · 닫힘 %d · 순증 %+d" % (
                flow.get("created", 0), flow.get("closed", 0),
                flow.get("net", 0)))
        items = facts.get("baseline") or []
        if items:
            body.append("아침 제안 %d 중 닫힘 %d" % (
                len(items), sum(1 for i in items if i.get("outcome") == "closed")))
        if c.get("batch_failed"):
            body.append("실패 배치 %d" % c["batch_failed"])
    return title, "\n".join(body[:4])


# ── CLI ──────────────────────────────────────────────────────────────────

def _build_parser():
    p = argparse.ArgumentParser(prog="briefing.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="사실을 잰다")
    c.add_argument("--slot", choices=briefing_paths.SLOTS, required=True)
    c.add_argument("--day", default=None,
                   help="브리핑이 도는 날(YYYY-MM-DD, 기본 오늘)")
    c.add_argument("--json", action="store_true")
    c.add_argument("--force", action="store_true",
                   help="휴일 접기를 건너뛴다")
    c.add_argument("--at", default=None,
                   help="측정 시각(YYYY-MM-DDTHH:MM:SS) — 지난 날짜 재생성용,"
                        " 배치는 안 쓴다")
    pb = sub.add_parser("publish", help="리포트를 쓰고 알림을 보낸다")
    pb.add_argument("--slot", choices=briefing_paths.SLOTS, required=True)
    pb.add_argument("--day", default=None,
                    help="브리핑이 도는 날(YYYY-MM-DD, 기본 오늘)")
    pb.add_argument("--no-notify", action="store_true",
                    help="알림을 보내지 않는다(테스트·재실행 점검용)")
    n = sub.add_parser("note", help="표준 입력의 note JSON 을 적는다")
    n.add_argument("--slot", choices=briefing_paths.SLOTS, required=True)
    n.add_argument("--day", default=None,
                   help="브리핑이 도는 날(YYYY-MM-DD, 기본 오늘)")
    g = sub.add_parser("guide", help="note.json 작성 지침을 출력한다")
    g.add_argument("--slot", choices=briefing_paths.SLOTS, required=True)
    g.add_argument("--day", default=None,
                   help="브리핑이 도는 날(YYYY-MM-DD, 기본 오늘)")
    return p


def _cmd_collect(args):
    day = args.day or today()
    try:
        facts, skipped = collect(args.slot, day, force=args.force, at=args.at)
    except ValueError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    except Exception as e:                                     # noqa: BLE001
        print(f"오류: {e.__class__.__name__}: {e}", file=sys.stderr)
        return 1
    if skipped:
        reason = facts["holiday"]["reason"] or "휴일"
        print(f"skip: {reason}")
        return 3
    if args.json:
        print(json.dumps(facts, ensure_ascii=False, indent=2))
    else:
        print(_human_summary(facts))
    return 0


def _cmd_note(args):
    day = args.day or today()
    if not briefing_paths.valid_day(day):
        print(f"오류: 날짜 형식 아님: {day}", file=sys.stderr)
        return 1
    text = sys.stdin.read()
    if not text.strip():
        print("오류: 표준 입력이 비었다 — note JSON 을 보내라", file=sys.stderr)
        return 1
    try:
        with open(facts_path(day, args.slot), encoding="utf-8") as f:
            facts = json.load(f)
    except (OSError, ValueError):
        facts = None
    dest = note_path(day, args.slot)
    new = f"{dest}.{os.getpid()}.new"                    # 잰 뒤에야 앞의 note 를 바꾼다
    _atomic_write(new, text.encode("utf-8"))
    note, reason = load_note(day, args.slot, facts=facts, path=new)
    if note is None:
        os.unlink(new)
        print(f"오류: 발행 때 버려질 글이라 안 적었다 — {reason}. 고쳐서 다시 보내라", file=sys.stderr)
        return 1
    os.replace(new, dest)
    print("note 를 적었다")
    return 0


def _cmd_publish(args):
    day = args.day or today()
    if not briefing_paths.valid_day(day):
        print(f"오류: 날짜 형식 아님: {day}", file=sys.stderr)
        return 1
    slot = args.slot

    try:
        with open(facts_path(day, slot), encoding="utf-8") as f:
            facts = json.load(f)
    except OSError:
        # 잴 것도 없이 발행할 수는 없다 — collect 를 먼저 돌리라고 안내한다.
        print(f"오류: facts.json 이 없다 — 먼저 collect 를 돌려라"
              f"({facts_path(day, slot)})", file=sys.stderr)
        return 1
    except ValueError as e:
        print(f"오류: facts.json 이 깨졌다: {e}", file=sys.stderr)
        return 1

    note, note_reason = load_note(day, slot, facts=facts)
    _atomic_write(briefing_paths.report_path(day, slot),
                 render_report(facts, note, note_reason))

    title, body = _notification_text(facts, note)
    url = "%s/briefing/%s/%s" % (config.OPS_SVC_BASE, day, slot)

    if args.no_notify:
        status = "생략"
    else:
        # 쓰기 연결 — 집계(_connect_ro)와 달리 원장에 적재하려면 쓰기가
        # 필요하다(task-2-brief.md §4).
        conn = tracker.connect()
        try:
            sent, gate = notify.emit_detail(
                "briefing", title, body=body, url=url, prio=3,
                dedup="briefing-%s-%s" % (day, slot), conn=conn,
                dedup_sent_only=True,
                about="개시 브리핑" if slot == "open" else "마감 브리핑",
                gist=title.split(" — ", 1)[-1])
        finally:
            conn.close()
        # 게이트에 걸린 것은 실패가 아니다 — 사유를 그대로 낸다.
        status = "발송" if sent else ("게이트:%s" % gate if gate else "발송 안 됨")

    print("%s — 리포트 %s (알림 %s)" % (title, url, status))
    return 0


def _cmd_guide(args):
    day = args.day or today()
    if not briefing_paths.valid_day(day):
        print(f"오류: 날짜 형식 아님: {day}", file=sys.stderr)
        return 1
    print(guide_text(args.slot, day))
    return 0


def main(argv=None):
    args = _build_parser().parse_args(argv)
    if args.cmd == "collect":
        return _cmd_collect(args)
    if args.cmd == "note":
        return _cmd_note(args)
    if args.cmd == "publish":
        return _cmd_publish(args)
    if args.cmd == "guide":
        return _cmd_guide(args)
    return 1                                            # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())
