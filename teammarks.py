"""팀 포털 화면 마크 불러오기(이슈 #2182) — 143 빌드 서비스가 모은 마크를 인박스 조각으로.

팀 포털(EdgeSquare 빌드 서비스, `tools/build-service/`)에도 화면 마킹이 있다. 팀원이 찍은 마크는
143 의 팀 DB 에 쌓이고 `GET <url>/ledger/api/team-marks?after=<id>` 가 읽기 토큰으로 내준다. 이 모듈은
그것을 당겨 관제소 인박스의 마크 조각으로 만든다 — 고르기·버리기·발사는 인박스의 기존 동작이 맡는다.

**한 마크는 한 조각이다(중복 방지가 합격선이다).** 두 겹으로 막는다.
1. 커서 — 당긴 가장 큰 마크 번호를 `setting` 표(`CURSOR_KEY`)에 둔다. 다음 당기기는 그 뒤부터다.
   뒤로는 절대 안 간다. 인박스에서 지운 마크는 커서가 이미 지나 있어 다시 안 온다(그것이 「버림」이다).
2. 출처 — 마크 조각은 `source="team-mark:<번호>"` 로 만든다. `issue.source` 에는 빈 값이 아닌 행끼리
   유일 색인이 있어(`idx_issue_source`, 닫힌 행·승격된 행도 든다) 같은 번호는 두 번째부터
   `tracker.create` 가 None 이다. 그러니 조각을 만든 뒤 커서를 올리기 전에 죽거나, 두 당기기가
   겹쳐도 한 마크가 두 조각이 되지 않는다.

묶음은 화면 경로 하나에 열린 묶음 하나다(태그 `inbox.TEAM_MARK_TAG`). 관제소 마킹 묶음(`inbox.MARK_TAG`)과
섞이지 않는다 — 관제소 마크는 관제소 묶음만, 팀 마크는 팀 묶음만 찾는다.

**되적기(이슈 #2184).** 마크 조각이 이슈로 올라가면(발사·「이슈로만 올리기」, `inbox.settle_promotion` 뒤) 그 이슈에
실린 팀 마크마다 `POST <url>/ledger/api/team-marks/<번호>` 로 `{"issue": <이슈 번호>}` 만 적는다 — 팀원이 적은 상태와
처리 메모는 덮지 않는다(계약: EdgeSquare `tools/build-service/README.md` 「마크 되적기 API」). 열쇠는 읽기 토큰이 아니라
용도 `mark-link` 쓰기 토큰(`esqlw_`)이다. 되적기 실패는 승격을 되돌리지 않는다 — 이슈 로그 한 줄을 남기고
`setting` 표(`PENDING_KEY`)에 미뤄 두었다가 다음 「팀 포털 마크 불러오기」가 먼저 다시 적는다.

**불러오기는 열린 마크만 담는다(이슈 #2184).** 팀 포털에서 이미 처리함·버림으로 적었거나 이슈 번호가 붙은 마크는
조각을 만들지 않는다(커서는 그 번호도 지나간다). 상태 칸이 없는 옛 서비스의 마크는 열린 것으로 본다.

**남의 마크는 받은 요청이다(이슈 #20442).** 찍은 사람이 내가 아니고 내 팀 로그인을 알면, 그 마크는 인박스 조각이 아니라
찍은 사람마다 이슈 하나(`tracker.PORTAL_MARK_HEAD` 출처, 본문은 `markreq`)로 선다 — 이 콘솔은 담당자라 그 이슈가 「받은 요청」이다.
내 마크와 로그인을 모를 때는 지금처럼 인박스 조각이다. 이슈 하나는 `ISSUE_MARKS`(20)곳까지라 넘치면 이슈를 더 세우고 마크를 버리지 않는다.
이슈가 선 뒤 커서를 올리기 전에 죽어도 같은 마크가 두 이슈가 되지 않는다 — 만들기 전에 이미 실린 마크를 뺀다(`_carried`).
저절로 가져오기(`auto_tick`, 1분 고리 `start_thread`)와 손 단추는 같은 `pull` 이고 모듈 잠금 하나(`_pull_lock`)로 겹치지 않는다.
되적기를 하려 한 이슈(`link_issue`)는 닫힘 지켜보기 목록(`WATCH_KEY`)에 들고, 닫히면 마크에 `{"state": "done"}` 만 적는다(`settle_closed`).

표준 라이브러리만 쓴다. 네트워크는 `_http_fetch`·`_http_post` 두 곳이고 테스트는 `fetch=`·`post=` 로 가짜를 넣는다.
"""
import datetime
import http.client
import json
import os
import re
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

import defaults
import inbox
import issue_file
import markreq
import repos
import screensend
import sitecfg
import teamrange
import teamsync
import tracker

# 주소 기본값은 비어 있다 — 사설 주소는 발행 트리(핵심)에 적지 않는다(`tests/test_personal_literals.py`).
# 사용자 값(143 빌드 서비스, `ledger-console-inquiries` 잡과 같은 주소)은 개인 site.toml 의 [team_portal] 이 준다.
DEFAULT_URL = ""
DEFAULT_TOKEN_FILE = "~/.config/esq/ledger-read-token"
TOKEN_PREFIX = "esqlr_"
API_PATH = "/ledger/api/team-marks"
TIMEOUT = 30            # 한 번 부를 때 상한(초)
MAX_PAGES = 500         # `more` 가 끝나지 않는 응답에 걸려 요청이 안 끝나는 것을 막는 상한(200건 × 500)
CURSOR_KEY = "team_marks.after"
SOURCE_PREFIX = "team-mark:"
TEAM_REPO = "edge"      # 팀 포털 코드는 EdgeSquare 저장소에 있다
_LOGIN_MAX = 60
DEFAULT_LINK_TOKEN_FILE = "~/.config/esq/ledger-mark-link-token"
LINK_TOKEN_PREFIX = "esqlw_"
LINK_TIMEOUT = 8        # 되적기 한 건 상한(초) — 닿지 못하면 남은 건은 부르지 않고 미룬다
PENDING_KEY = "team_marks.link_pending"   # 미룬 되적기 {"<마크 번호>": 이슈 번호}(JSON)
LINK_ASYNC = True       # 승격 뒤 되적기를 요청 스레드 밖에서 — 143 이 멈춰도 화면이 기다리지 않게(테스트는 끈다)
OPEN_STATE = "open"
_BODY_MARK_RE = re.compile(r"^[ \t]*팀 포털 마크: #([1-9]\d{0,14})[ \t]*$", re.M)
_link_lock = threading.Lock()
_pull_lock = threading.Lock()        # 손 단추와 저절로 가져오기가 같은 `pull` 을 겹쳐 돌지 않게
_watch_lock = threading.Lock()       # 지켜보기 목록 읽고 쓰기(네트워크는 이 잠금 안에서 부르지 않는다)
PULL_WAIT = 60                       # 다른 당기기가 끝나기를 기다리는 상한(초) — 넘기면 「잠시 뒤」로 답한다
ISSUE_MARKS = issue_file.MAX_UPLOAD_FILES   # 이슈 하나에 싣는 마크 수 — 넘치면 이슈를 더 세운다
WATCH_KEY = "team_marks.watch"       # 닫힘을 지켜볼 이슈 {"<이슈 번호>": [마크 번호…]}(JSON)
AUTO_KEY = "team_marks.auto"         # 저절로 가져오기의 마지막 결과(JSON)
AUTO_EVERY = 60                      # 고리 한 바퀴(초)
WATCH_LOG = "[팀 포털] 이 이슈를 닫았지만 마크 "      # 「처리함」을 못 적었다는 이슈 로그의 머리 — 이슈마다 한 번만 남긴다
_TEAM_URL_RE = re.compile(r"https?://[A-Za-z0-9.\-]+(:\d{1,5})?")

# 실패 사유 — 화면 토스트가 이 표의 키만 받는다(임의 글이 쿼리로 화면에 오르지 않게).
REASONS = {
    "no_url": "팀 포털 주소가 없다 — site.toml [team_portal] url 을 적어라",
    "no_token": "읽기 토큰 파일이 없다 — [team_portal] token_file 을 확인해라",
    "bad_token": f"읽기 토큰 꼴이 아니다 — 첫 줄이 {TOKEN_PREFIX} 로 시작해야 한다",
    "401": "팀 포털이 읽기 토큰을 거절했다(401)",
    "503": "팀 포털에 팀 DB 가 없다(503)",
    "400": "팀 포털이 요청을 거절했다(400 — 커서 값)",
    "http": "팀 포털이 오류로 답했다",
    "net": "팀 포털에 닿지 못했다",
    "json": "팀 포털 응답이 마크 목록 꼴이 아니다",
    "busy": "다른 가져오기가 도는 중이다 — 잠시 뒤 다시 눌러라",
    "internal": "관제소가 가져오다 멈췄다 — 콘솔 로그를 확인해라",
}

# 되적기 실패 사유 — 이슈 로그 한 줄에 붙는다.
LINK_REASONS = {
    "no_url": "팀 포털 주소가 없다",
    "no_token": "되적기 토큰 파일이 없다(용도 「마크 되적기」, /ledger/token 에서 발급)",
    "bad_token": f"되적기 토큰 꼴이 아니다 — 첫 줄이 {LINK_TOKEN_PREFIX} 로 시작해야 한다",
    "401": "팀 포털이 되적기 토큰을 거절했다(401)",
    "503": "팀 포털에 팀 DB 가 없다(503)",
    "404": "팀 포털에 그 마크가 없다(404)",
    "400": "팀 포털이 값을 거절했다(400)",
    "http": "팀 포털이 오류로 답했다",
    "net": "팀 포털에 닿지 못했다",
}
# 다시 불러도 답이 같은 사유 — 미루지 않고 버린다(로그에는 남는다).
_LINK_FINAL = {"404", "400"}
# 쓰기 사유 가운데 포털 전체가 안 되는 것 — 이 사유는 뒤 이슈도 같다. 나머지(마크 하나의 거절·답)는 그 마크만 남긴다.
_PORTAL_WIDE = {"net", "401", "503"}


def settings():
    """(url, token_file) — 사이트 설정 `[team_portal]` 절, 없으면 기본값."""
    url = str(sitecfg.get("team_portal.url", DEFAULT_URL) or DEFAULT_URL).rstrip("/")
    tf = str(sitecfg.get("team_portal.token_file", DEFAULT_TOKEN_FILE) or DEFAULT_TOKEN_FILE)
    return url, os.path.expanduser(tf)


def link_token_file():
    """되적기 토큰 파일 — 사이트 설정 `[team_portal] link_token_file`, 없으면 기본값."""
    tf = str(sitecfg.get("team_portal.link_token_file", DEFAULT_LINK_TOKEN_FILE)
             or DEFAULT_LINK_TOKEN_FILE)
    return os.path.expanduser(tf)


def read_token(path, prefix=TOKEN_PREFIX):
    """(토큰, None) 또는 (None, 사유 키). 첫 줄만 읽고 `prefix`(읽기 `esqlr_`, 되적기 `esqlw_`)로 시작해야 한다."""
    try:
        with open(path, encoding="utf-8") as f:
            first = (f.readline() or "").strip()
    except (OSError, UnicodeDecodeError):
        return None, "no_token"
    if not first.startswith(prefix) or len(first) <= len(prefix):
        return None, "bad_token"
    return first, None


def _http_fetch(url, headers, timeout):
    """(상태 코드, 본문 바이트). HTTP 오류도 코드로 돌려주고, 닿지 못하면 OSError 를 올린다."""
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except (urllib.error.URLError, TimeoutError) as e:
        raise OSError(str(e)) from e


def _http_post(url, headers, body, timeout):
    """(상태 코드, 본문 바이트) — `_http_fetch` 와 같은 규칙의 POST."""
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except (urllib.error.URLError, TimeoutError) as e:
        raise OSError(str(e)) from e


def fetch_all(url, token, after, fetch=None, pages=MAX_PAGES):
    """(마크 목록, teamUrl, None) 또는 ([], None, 사유 키). `more` 가 참이면 마지막 번호 뒤로 다시 부른다.

    예외는 올리지 않는다 — 화면 하나가 네트워크 장애로 500 이 되면 안 된다."""
    fetch = fetch or _http_fetch
    headers = {"authorization": f"Bearer {token}", "accept": "application/json"}
    marks, team_url, cur = [], None, int(after or 0)
    for _ in range(pages):
        q = urllib.parse.urlencode({"after": cur})
        try:
            status, raw = fetch(f"{url}{API_PATH}?{q}", headers, TIMEOUT)
        except (OSError, http.client.HTTPException, ValueError):
            # 닿지 못함·끊긴 응답(IncompleteRead 등)·주소 꼴(모르는 scheme) — 화면에는 사유 한 줄로 간다.
            return [], None, "net"
        if status != 200:
            return [], None, str(status) if str(status) in REASONS else "http"
        try:
            d = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
        except (ValueError, UnicodeDecodeError, AttributeError):
            return [], None, "json"
        if not isinstance(d, dict) or not isinstance(d.get("marks"), list):
            return [], None, "json"
        page = d["marks"]
        marks += page
        if isinstance(d.get("teamUrl"), str):
            team_url = d["teamUrl"]
        ids = [m.get("id") for m in page if isinstance(m, dict) and _pos_int(m.get("id"))]
        nxt = max(ids) if ids else cur
        # 다음 쪽이 없거나, 있다면서 번호가 안 나아가면 멈춘다(같은 쪽을 끝없이 부르지 않는다).
        if not d.get("more") or nxt <= cur:
            break
        cur = nxt
    return marks, team_url, None


def _pos_int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def is_open(raw):
    """팀 포털에서 아직 아무도 처리하지 않은 마크인가 — 상태가 열림(칸이 없는 옛 서비스 포함)이고 이슈 번호가 없다."""
    state = raw.get("state")
    if state is not None and state != OPEN_STATE:
        return False
    return not _pos_int(raw.get("issue"))


def clean_team_url(v):
    """teamUrl 은 `http(s)://호스트[:포트]` 꼴일 때만 쓴다(끝 `/` 는 뗀다) — 아니면 None.
    세션이 이 주소를 셸 큰따옴표 안에 옮겨 적으므로 다른 글자를 들이지 않는다."""
    if not isinstance(v, str):
        return None
    v = v.strip().rstrip("/")
    return v if _TEAM_URL_RE.fullmatch(v) else None


def _when(v):
    """createdAt → `YYYY-MM-DD HH:MM`(그 시각대 그대로). 못 읽으면 앞 16자."""
    s = str(v or "").strip()
    try:
        return datetime.datetime.fromisoformat(s).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return inbox._clip(s, 16) or "?"


def validate(raw):
    """서버 마크 하나 → 정리한 dict 또는 None(건너뛸 것). 칸 상한·퍼센트 바꾸기는 `inbox.parse_mark` 와 같다.

    거절하지 않고 자르는 칸(경로·제목·선택자·발췌)은 그 규칙 그대로이고, 메모는 사람 글이라 줄을 살려
    `inbox.MARK_MEMO_MAX` 에서 자른다(관제소 마킹은 넘치면 400 이지만 여기선 찍은 사람이 고칠 길이 없다)."""
    if not isinstance(raw, dict) or not _pos_int(raw.get("id")):
        return None
    memo = raw.get("memo")
    if not isinstance(memo, str) or not memo.strip():
        return None
    memo = memo.replace("\r\n", "\n").strip()[:inbox.MARK_MEMO_MAX]
    path = "".join(inbox._SHELL_PCT.get(ch, ch)
                   for ch in inbox._clip(raw.get("path"), inbox._MARK_CAP["path"]))
    if not path.startswith("/") or path.startswith("//"):
        return None
    selector = inbox._clip(raw.get("selector"), inbox._MARK_CAP["selector"])
    r = raw.get("rect") if isinstance(raw.get("rect"), dict) else {}
    rect = tuple(inbox._int(r.get(k), -100000) for k in ("x", "y", "w", "h"))
    return {"id": raw["id"], "path": path,
            "title": inbox._clip(raw.get("title"), inbox._MARK_CAP["title"]),
            "selector": selector,
            "excerpt": inbox._clip(raw.get("excerpt"), inbox.MARK_EXCERPT) if selector else "",
            "vw": inbox._int(raw.get("vw"), 1), "vh": inbox._int(raw.get("vh"), 1),
            "rect": rect if selector and None not in rect else None,
            "memo": memo,
            "login": inbox._clip(raw.get("login"), _LOGIN_MAX) or "?",
            "when": _when(raw.get("createdAt"))}


def screen_url(team_url, path):
    return (team_url or "") + path


def mark_body(m, team_url):
    """팀 마크 조각 본문 — 관제소 마크 본문(`inbox.mark_body`)과 같은 꼴에 화면은 전체 주소, 그 아래
    찍은 사람·시각과 팀 포털 마크 번호, 끝에 메모 나머지."""
    lines = [inbox.mark_body({**m, "path": screen_url(team_url, m["path"])})]
    if not team_url:
        lines.append("(팀 포털 주소를 받지 못해 경로만 적었다)")
    lines.append(f"찍은 사람: {m['login']} · {m['when']}")
    lines.append(f"팀 포털 마크: #{m['id']}")
    _title, rest = inbox._split(m["memo"])
    body = "\n".join(lines)
    return body + (f"\n\n{rest}" if rest else "")


def open_team_group(conn, url):
    """그 화면 주소의 열린 팀 마킹 묶음(최상위 조각, 닫히지 않음) — 없으면 None. 여럿이면 가장 새 것.
    `inbox.open_mark_group` 과 같이 `tracker.list_ideas` 만 거른다(누수 그물)."""
    head = inbox.TEAM_GROUP_HEAD + url
    rows = [r for r in tracker.list_ideas(conn, limit=100000)
            if r.get("state") != "done" and inbox.is_team_mark_group(r)
            and (r.get("body") or "").split("\n", 1)[0] == head]
    return max(rows, key=lambda r: r["id"]) if rows else None


def _group_for(conn, url, screen_title, cache):
    """화면 주소의 묶음 id — 이번 당기기에서 이미 찾았으면 그것, 열린 묶음이 있으면 그것, 없으면 새로."""
    if url in cache:
        return cache[url]
    g = open_team_group(conn, url)
    if g is not None:
        gid = g["id"]
    else:
        gid = tracker.create(
            conn, inbox.team_group_title(0, screen_title), body=inbox.TEAM_GROUP_HEAD + url,
            kind="idea", tags=f"{inbox.TEAM_MARK_TAG},{repos.REPO_TAG_PREFIX}{TEAM_REPO}",
            src=("web", "팀 포털 마킹 묶음"))
    cache[url] = gid
    return gid


def _read_cursor(conn):
    try:
        return int(tracker.setting_get(conn, CURSOR_KEY, "0") or 0)
    except ValueError:
        return 0


_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _plain(t):
    """DB·JSON·본문 줄이 못 싣는 글자(제어 문자, 짝 없는 서로게이트)를 뺀다 — 줄바꿈은 `\n` 하나로 맞춘다."""
    return _CTRL_RE.sub("", str(t or "").replace("\r\n", "\n").replace("\r", "\n")
                        .encode("utf-8", "replace").decode("utf-8"))


def _line(t):
    """한 줄에 실리는 칸(제목·선택자·발췌·시각) — 줄바꿈은 빈칸으로."""
    return _plain(t).replace("\n", " ").strip()


def _login(m):
    """찍은 사람 — 본문 줄에 빈칸 없이 실린다(GitHub 로그인에는 빈칸이 없다)."""
    return re.sub(r"\s+", "", _plain(m.get("login")))


def _readable(r):
    try:
        markreq.body([r])
        return True
    except ValueError:
        return False


def _req_mark(m, team_url):
    """검증한 마크 → `markreq` 가 도로 읽을 마크 dict. 칸을 먼저 정리하고, 그래도 안 읽히면 칸을 하나씩 비워 본다
    (`markbatch._new_mark` 와 같다). 끝내 안 읽히면 None — 그 마크는 인박스 조각으로 간다."""
    path = "".join("%%%02X" % ord(c) if c.isspace() else c for c in _plain(screen_url(team_url, m["path"])))
    selector = _line(m["selector"])
    r = {"memo": _plain(m["memo"]).strip() or "?", "path": path, "title": _line(m["title"]), "vw": m["vw"], "vh": m["vh"],
         "selector": selector, "excerpt": _line(m["excerpt"]) if selector else "",
         "rect": m["rect"] if selector else None, "pic": "", "nopic": "", "masked": 0,
         "portal": m["id"], "login": _login(m), "when": _line(m["when"])}
    for drop in ({}, {"title": ""}, {"excerpt": ""}, {"selector": "", "rect": None}):
        r.update(drop)
        if _readable(r):
            return r
    return None


# 내가 만든 이슈만 — 만든 사람 칸이 비었으면(이 콘솔이 지은 로컬 이슈) 또는 내 로그인이면(대소문자 무시). 팀원이 만든 팀 이슈가
# 포털 요청 꼴을 흉내 내도 마크를 숨기거나 「처리함」으로 적게 하지 못한다(`tracker` 의 받은 요청 가르기와 같은 기준)
_MINE_SQL = "(created_login='' OR created_login=(SELECT value FROM setting WHERE key='team.login') COLLATE NOCASE)"


def _carried(conn):
    """이미 이슈나 조각에 실린 팀 포털 마크 번호 — 커서를 올리기 전에 죽었다 다시 당겨도 같은 마크가 두 번 서지 않게 한다.
    포털 요청 이슈는 본문에서(`marks_of_issue`), 조각은 출처(`team-mark:<번호>`)만 본다 — 조각 본문의 메모가 줄을 흉내 내도
    마크를 빼앗지 못하게. 내가 만든 것만 믿는다(`_MINE_SQL`)."""
    head = tracker.PORTAL_MARK_HEAD
    # 이슈는 목록형 조회 표(`issue_task`), 조각(kind='idea')은 `tracker.list_ideas` — 누수 그물(`test_inbox_leak`)이 표 직독을 막는다
    rows = conn.execute("SELECT source, body, src_kind, src_detail FROM issue_task WHERE (source LIKE ?"
                        " OR (src_kind='web' AND substr(src_detail, 1, ?)=?)) AND " + _MINE_SQL,
                        (SOURCE_PREFIX + "%", len(head), head)).fetchall()
    me = (tracker.setting_get(conn, "team.login", "") or "").strip().lower()
    for r in tracker.list_ideas(conn, limit=100000, any_parent=True):
        login = str(r.get("created_login") or "")
        if login and login.lower() != me:
            continue
        if (str(r.get("source") or "").startswith(SOURCE_PREFIX)
                or (r.get("src_kind") == "web" and str(r.get("src_detail") or "").startswith(head))):
            rows.append(r)
    out = set()
    for r in rows:
        if r["src_kind"] == "web" and str(r["src_detail"]).startswith(head):
            out.update(marks_of_issue(dict(r)))
        else:
            out.update(marks_of_issue({"source": r["source"], "body": ""}))
    return out


def _is_other(me, login):
    return bool(me) and login not in ("", "?") and login.lower() != me.lower()


def _announce(iid, login, title):
    """받은 요청이 섰다는 알림 한 번 — 실패해도 가져오기는 계속된다. 이슈 알림이라 about 는 비운다(손질이 `#N <제목>` 을 짓는다)."""
    try:
        import config
        import notify
        notify.emit_detail("team", f"#{iid} 이 나에게 왔다({login})", body=title,
                           url=f"{config.OPS_SVC_BASE}/issues/{iid}", issue_id=iid, lane="result", about="",
                           gist=f"나에게 왔다({login})")
    except Exception:  # noqa: BLE001
        traceback.print_exc()


def _make_issue(conn, me, chunk, to_inbox):
    """한 사람의 마크 `chunk`([(마크, 요청 마크)], 최대 `ISSUE_MARKS`)를 받은 요청 이슈 하나로 → 이슈 번호, 못 만들면 None.
    본문이 도로 읽히지 않으면 마크마다 인박스 조각으로 보낸다(마크를 잃지 않는다) — 그때도 None 이 아니라 0."""
    reqs = [r for _m, r in chunk]
    try:
        body = markreq.body(reqs)
    except ValueError:
        for m, _r in chunk:
            to_inbox(m)
        return 0
    title = markreq.title(reqs) or "화면 마킹 요청"
    login = reqs[0]["login"]
    if conn.in_transaction:
        conn.commit()                     # 팀 이슈는 만들 때 서버를 먼저 부른다 — 열린 트랜잭션 없이
    iid = tracker.create(conn, title, body=body, size=defaults.factory("issue")["issue.size"],
                         tags=f"{repos.REPO_TAG_PREFIX}{TEAM_REPO}", assignee=me,
                         source=f"{SOURCE_PREFIX}{chunk[0][0]['id']}", src=("web", tracker.PORTAL_MARK_HEAD + login))
    if not iid:
        return None
    link_after_promotion(iid)
    _announce(iid, login, title)
    return iid


def _raise_requests(conn, out, people, team_url, me, to_inbox):
    """남의 마크를 찍은 사람마다 받은 요청 이슈로(20곳을 넘으면 이슈를 더) → 못 만든 마크 번호 중 가장 작은 것, 없으면 None.
    이미 실린 마크는 뺀다. 못 만든 마크는 커서가 그 앞에서 멈춰 다음 당기기가 다시 시도한다."""
    carried = _carried(conn)
    lowest = None
    for ms in people.values():
        ready = []
        for m in ms:
            if m["id"] in carried:
                out["dup"] += 1
                continue
            r = _req_mark(m, team_url)
            if r is None:
                to_inbox(m)               # 읽히게 못 쓰는 마크도 잃지 않는다
            else:
                ready.append((m, r))
        for k in range(0, len(ready), ISSUE_MARKS):
            chunk = ready[k:k + ISSUE_MARKS]
            iid = _make_issue(conn, me, chunk, to_inbox)
            if iid:
                out["issues"] += 1
            elif iid is None:
                first = chunk[0][0]["id"]
                lowest = first if lowest is None else min(lowest, first)
    return lowest


def pull(*, fetch=None, url=None, token_file=None, post=None):
    """한 번 당긴다(받은 요청 이슈는 담당자 콘솔만 세운다 — 아니면 모두 조각) → {"added": n, "dup": k, "skipped": s, "handled": h, "relinked": r, "pending": p, "issues": i,
    "error": 사유 키 또는 None}. 손 단추와 저절로 가져오기(`auto_tick`)가 같이 쓰고, 모듈 잠금(`_pull_lock`) 하나로 겹치지
    않는다 — 다른 쪽이 도는 동안 `PULL_WAIT` 초 기다리다 못 얻으면 사유 `busy` 로 답한다(둘이 같은 마크로 이슈를 두 번 세우지 않게).

    순서: 미룬 되적기 다시 적기(`retry_pending`, 읽기와 열쇠가 달라 결과와 무관하게 먼저) → 커서 읽기 → 당기기 →
    마크마다(팀 포털에서 이미 처리된 마크는 `handled`, 커서 앞은 `dup`) 내 마크와 로그인을 모르는 마크는 조각(출처가 이미
    있으면 `dup`), 남의 마크는 찍은 사람마다 받은 요청 이슈(`issues`) → 묶음 제목 다시 세기 → 커서를 본 번호의 최댓값으로(형식이
    어긋나 건너뛴 마크·처리된 마크 번호도 든다. 받은 요청을 못 만든 마크가 있으면 그 앞까지만).
    읽기가 실패면 아무것도 안 만들고 커서도 그대로다."""
    out = {"added": 0, "dup": 0, "skipped": 0, "handled": 0, "relinked": 0, "pending": 0, "issues": 0, "error": None}
    if not _pull_lock.acquire(timeout=PULL_WAIT):
        out["error"] = "busy"
        return out
    try:
        return _pull(out, fetch, url, token_file, post)
    finally:
        _pull_lock.release()


def _pull(out, fetch, url, token_file, post):
    cfg_url, cfg_tf = settings()
    url = (url or cfg_url).rstrip("/")
    if not url:
        out["error"] = "no_url"
        return out
    out["relinked"] = retry_pending(url=url, post=post)
    out["pending"] = pending_count()
    token, why = read_token(token_file or cfg_tf)
    if why:
        out["error"] = why
        return out
    conn = tracker.connect()
    try:
        after = _read_cursor(conn)
        raws, team_url, why = fetch_all(url, token, after, fetch=fetch)
        if why:
            out["error"] = why
            return out
        team_url = clean_team_url(team_url)
        # 받은 요청은 담당자 콘솔만 세운다 — 아닌 콘솔에서 이슈로 세우면 담당이 그 사람이 되고 팀 이슈가 엉뚱한 이름으로 올라간다.
        # 손 단추와 `auto_tick` 이 같은 판정(`_is_keeper`)을 쓴다. 담당자가 아니면 모든 마크가 지금처럼 인박스 조각이다.
        me = (tracker.setting_get(conn, "team.login", "") or "").strip() if _is_keeper(conn) else ""
        top = after
        groups, touched, people = {}, {}, {}

        def to_inbox(m):
            title, _rest = inbox._split(m["memo"])
            iid = tracker.create(conn, title, body=mark_body(m, team_url), kind="idea",
                                 tags=f"{repos.REPO_TAG_PREFIX}{TEAM_REPO}",
                                 source=f"{SOURCE_PREFIX}{m['id']}",
                                 src=("web", "팀 포털 마킹"))
            if not iid:
                out["dup"] += 1      # 이미 당긴 마크(출처 유일 색인) — 두 조각이 되지 않는다
                return
            surl = screen_url(team_url, m["path"])
            gid = _group_for(conn, surl, m["title"] or m["path"], groups)
            if gid:
                tracker.set_parent(conn, iid, gid)
                touched[gid] = m["title"] or m["path"]
            out["added"] += 1

        for raw in sorted(raws, key=lambda x: x.get("id") if isinstance(x, dict)
                          and _pos_int(x.get("id")) else 0):
            if isinstance(raw, dict) and _pos_int(raw.get("id")):
                top = max(top, raw["id"])
            m = validate(raw)
            if m is None:
                out["skipped"] += 1
                continue
            if m["id"] <= after:
                # 커서 앞 번호를 다시 준 응답 — 출처 그물이 막겠지만 세지도 않는다.
                out["dup"] += 1
                continue
            if not is_open(raw):
                # 팀 포털에서 이미 처리함·버림으로 적었거나 이슈 번호가 붙은 마크 — 관제소가 다시 일로 만들지 않는다.
                out["handled"] += 1
                continue
            lg = _login(m)
            if _is_other(me, lg):
                people.setdefault(lg.lower(), []).append(m)
            else:
                to_inbox(m)
        lowest = _raise_requests(conn, out, people, team_url, me, to_inbox) if people else None
        for gid, st in touched.items():
            n = len(tracker.list_ideas(conn, parent_id=gid, limit=100000))
            row = tracker.get(conn, gid) or {}
            conn.execute("UPDATE issue SET title=?, updated=? WHERE id=?",
                         (inbox.group_title(row, n) or inbox.team_group_title(n, st),
                          tracker._now(), gid))
        conn.commit()
        if lowest is not None:
            top = max(after, min(top, lowest - 1))
        # 커서는 쓰기 직전에 다시 읽어 큰 쪽만 쓴다 — 콘솔은 요청마다 스레드라 두 당기기가 겹치면, 늦게 끝난 쪽이
        # 먼저 끝난 쪽이 올린 커서를 제가 처음 읽은 작은 값 기준으로 덮어 뒤로 돌릴 수 있다.
        cur = _read_cursor(conn)
        if top > cur:
            tracker.setting_set(conn, CURSOR_KEY, top)
    finally:
        conn.close()
    return out


def message(added=0, skipped=0, error=None, handled=0, relinked=0, pending=0, issues=0):
    """화면 토스트 한 줄."""
    if error:
        return REASONS.get(error, REASONS["http"])
    parts = []
    if added:
        parts.append(f"팀 포털 마크 {added}건을 담았다")
    if issues:
        parts.append(f"받은 요청 {issues}건을 세웠다")
    text = " · ".join(parts) or "새 마크가 없다"
    if handled:
        text += f" · 팀 포털에서 이미 처리한 {handled}건은 담지 않았다"
    if skipped:
        text += f" · 꼴이 어긋난 {skipped}건은 건너뛰었다"
    if relinked:
        text += f" · 미뤄 둔 이슈 번호 {relinked}건을 팀 포털에 적었다"
    if pending:
        text += f" · 팀 포털에 못 적은 이슈 번호 {pending}건이 남았다(이슈 로그에 사유)"
    return text


_QUERY_COUNTS = (("skipped", "tms"), ("handled", "tmh"), ("relinked", "tmr"), ("pending", "tmp"), ("issues", "tmi"))


def _qint(q, name):
    v = (q.get(name) or [""])[0]
    return int(v) if v.isdecimal() and len(v) < 7 else 0


def message_from_query(q):
    """`/inbox` 쿼리(parse_qs 꼴) → 토스트 글 또는 None. 숫자(`tm`·`tms`·`tmh`·`tmr`·`tmp`·`tmi`)와 표 안의 사유 키
    (`tme`)만 받아 서버가 글을 짓는다 — 쿼리 글이 그대로 화면에 오르지 않는다."""
    tme = (q.get("tme") or [""])[0]
    if tme in REASONS:
        return message(error=tme)
    tm = (q.get("tm") or [""])[0]
    if not (tm.isdecimal() and len(tm) < 7):
        return None
    return message(int(tm), **{key: _qint(q, name) for key, name in _QUERY_COUNTS})


def redirect_query(res):
    """당기기 결과 → `/inbox` 쿼리(숫자와 사유 키만)."""
    if res.get("error"):
        return "tme=" + urllib.parse.quote(res["error"])
    q = f"tm={int(res.get('added') or 0)}"
    for key, name in _QUERY_COUNTS:
        if res.get(key):
            q += f"&{name}={int(res[key])}"
    return q


# ── 되적기(이슈 #2184) ──────────────────────────────────────────────────────────────────────────


def marks_of_issue(row):
    """이슈 행에 실린 팀 마크 번호(오름차순) — 자기 출처(`team-mark:<번호>`, 마크 하나를 올린 길)와 본문의
    `팀 포털 마크: #<번호>` 줄(묶음을 올리면 `settle_promotion` 이 마크 목록을 본문으로 옮긴다)."""
    ids = set()
    src = str((row or {}).get("source") or "")
    if src.startswith(SOURCE_PREFIX) and src[len(SOURCE_PREFIX):].isdigit():
        n = int(src[len(SOURCE_PREFIX):])
        if n > 0:
            ids.add(n)
    ids.update(int(x) for x in _BODY_MARK_RE.findall(str((row or {}).get("body") or "")))
    return sorted(ids)


def _load_pending(conn):
    try:
        d = json.loads(tracker.setting_get(conn, PENDING_KEY, "") or "{}")
    except ValueError:
        return {}
    if not isinstance(d, dict):
        return {}
    return {int(k): v for k, v in d.items()
            if str(k).isdigit() and int(k) > 0 and _pos_int(v)}


def _save_pending(conn, pending):
    tracker.setting_set(conn, PENDING_KEY,
                        json.dumps({str(k): v for k, v in sorted(pending.items())}))


def _post_link(url, token, mark_id, issue_id, post):
    """마크 하나에 이슈 번호 하나 → None(적었다) 또는 사유 키. 예외는 올리지 않는다."""
    return _post_fields(url, token, mark_id, {"issue": int(issue_id)}, post, "issue", int(issue_id))


def _post_fields(url, token, mark_id, fields, post, key, want):
    """마크 하나에 준 칸만 적는다 → None 또는 사유 키. 답의 마크가 `key` 칸을 `want` 로 돌려줘야 적은 것이다."""
    headers = {"authorization": f"Bearer {token}", "content-type": "application/json",
               "accept": "application/json"}
    body = json.dumps(fields).encode()
    try:
        status, raw = post(f"{url}{API_PATH}/{int(mark_id)}", headers, body, LINK_TIMEOUT)
    except (OSError, http.client.HTTPException, ValueError):
        return "net"
    if status != 200:
        return str(status) if str(status) in LINK_REASONS else "http"
    try:
        d = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except (ValueError, UnicodeDecodeError, AttributeError):
        return "http"
    mark = d.get("mark") if isinstance(d, dict) else None
    if not (isinstance(d, dict) and d.get("ok") is True and isinstance(mark, dict) and mark.get(key) == want):
        return "http"
    return None


def _send(pairs, url, post):
    """[(마크, 이슈)] 를 차례로 적는다 → (적은 쌍, [(마크, 이슈, 사유)]). 닿지 못하거나 열쇠·DB 가 안 되면
    남은 쌍은 부르지 않고 같은 사유로 돌린다 — 143 이 멈췄을 때 건마다 시한을 기다리지 않게."""
    post = post or _http_post
    if not url:
        return [], [(m, i, "no_url") for m, i in pairs]
    token, why = read_token(link_token_file(), LINK_TOKEN_PREFIX)
    if why:
        return [], [(m, i, why) for m, i in pairs]
    done, failed = [], []
    for k, (m, i) in enumerate(pairs):
        why = _post_link(url, token, m, i, post)
        if why is None:
            done.append((m, i))
        elif why in _LINK_FINAL:
            failed.append((m, i, why))
        else:
            failed += [(m2, i2, why) for m2, i2 in pairs[k:]]
            break
    return done, failed


def _marks_text(ids):
    return "·".join(f"#{m}" for m in ids)


def _log_result(conn, iid, done, failed, retry=False):
    """이슈 로그 — 적은 마크 한 줄, 실패는 사유마다 한 줄(미뤘는지 버렸는지까지)."""
    src = ("web", "팀 포털 되적기")
    if done:
        head = "미뤄 둔 " if retry else ""
        tracker.add_log(conn, iid, f"[팀 포털] {head}마크 {_marks_text(m for m, _ in done)} 에 "
                                   f"이 이슈 번호를 적었다", src=src)
    by = {}
    for m, _i, why in failed:
        by.setdefault(why, []).append(m)
    for why, ms in by.items():
        if why in _LINK_FINAL:
            tail = "다시 적지 않는다 — 팀 포털 「화면 마크」 화면에서 손으로 적어라"
        else:
            tail = "다음 「팀 포털 마크 불러오기」 때 다시 적는다"
        tracker.add_log(conn, iid, f"[팀 포털] 마크 {_marks_text(ms)} 에 이슈 번호를 못 적었다 — "
                                   f"{LINK_REASONS.get(why, LINK_REASONS['http'])}. {tail}", src=src)


def link_issue(iid, *, post=None, url=None):
    """승격한 이슈 `iid` 의 팀 마크에 이슈 번호를 적는다 → {"linked": [마크], "failed": [(마크, 사유)]}.

    실린 마크가 없으면 아무것도 부르지 않는다(관제소 마크·보통 조각의 승격). 다시 불러도 될 실패는 미뤄 두고,
    성공한 마크는 미룬 목록에서도 지운다. 예외는 올리지 않는다 — 승격은 이미 끝났다."""
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001 — 되적기는 승격의 뒤처리다, 어떤 실패도 위로 올리지 않는다
        return {"linked": [], "failed": []}
    try:
        with _link_lock:
            ids = marks_of_issue(tracker.get(conn, int(iid)))
            if not ids:
                return {"linked": [], "failed": []}
            try:
                _watch_add(conn, int(iid), ids)       # 되적기가 실패해도 닫으면 「처리함」은 적어야 한다
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            done, failed = _send([(m, int(iid)) for m in ids],
                                 (url or settings()[0]).rstrip("/"), post)
            pending = _load_pending(conn)
            for m, _i in done:
                pending.pop(m, None)
            for m, i, why in failed:
                if why in _LINK_FINAL:
                    pending.pop(m, None)
                else:
                    pending[m] = i
            _save_pending(conn, pending)
            _log_result(conn, int(iid), done, failed)
            return {"linked": [m for m, _ in done], "failed": [(m, w) for m, _i, w in failed]}
    except Exception:  # noqa: BLE001
        return {"linked": [], "failed": []}
    finally:
        conn.close()


def link_after_promotion(iid):
    """승격 뒤 자리(`inbox.handle_promote`·`handle_launch`)가 부른다. 마크가 실린 이슈일 때만 되적기를 돌리고,
    `LINK_ASYNC` 면 요청 스레드 밖에서 돌린다 — 143 이 응답하지 않아도 화면은 바로 이슈로 간다."""
    try:
        conn = tracker.connect()
        try:
            has = bool(marks_of_issue(tracker.get(conn, int(iid))))
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return
    if not has:
        return
    if LINK_ASYNC:
        threading.Thread(target=link_issue, args=(int(iid),), name=f"team-mark-link-{int(iid)}",
                         daemon=True).start()
    else:
        link_issue(int(iid))


def pending_count():
    """아직 못 적은(미룬) 되적기 건수. 못 읽으면 0."""
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001
        return 0
    try:
        return len(_load_pending(conn))
    except Exception:  # noqa: BLE001
        return 0
    finally:
        conn.close()


def retry_pending(*, post=None, url=None):
    """미뤄 둔 되적기를 다시 적는다 → 적은 건수. 이슈마다 결과를 로그에 남긴다. 예외는 올리지 않는다."""
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001
        return 0
    try:
        with _link_lock:
            pending = _load_pending(conn)
            if not pending:
                return 0
            pairs = sorted(pending.items())
            done, failed = _send(pairs, (url or settings()[0]).rstrip("/"), post)
            for m, _i in done:
                pending.pop(m, None)
            for m, _i, why in failed:
                if why in _LINK_FINAL:
                    pending.pop(m, None)
            _save_pending(conn, pending)
            # 다시 미루는 실패는 로그를 또 쌓지 않는다(처음 미룰 때 한 줄 남겼다) — 적었거나 버린 것만 적는다.
            by_issue = {}
            for m, i in done:
                by_issue.setdefault(i, ([], []))[0].append((m, i))
            for m, i, why in failed:
                if why in _LINK_FINAL:
                    by_issue.setdefault(i, ([], []))[1].append((m, i, why))
            for i, (d, f) in by_issue.items():
                if tracker.get(conn, i):
                    _log_result(conn, i, d, f, retry=True)
            return len(done)
    except Exception:  # noqa: BLE001
        return 0
    finally:
        conn.close()


# ── 닫힘 지켜보기 — 이슈를 닫으면 포털에서 「처리함」(이슈 #20442) ─────────────────────────────────


def _load_watch(conn):
    """{이슈 번호: [마크 번호…]} — 꼴이 어긋난 칸은 버린다."""
    try:
        d = json.loads(tracker.setting_get(conn, WATCH_KEY, "") or "{}")
    except ValueError:
        return {}
    if not isinstance(d, dict):
        return {}
    out = {}
    for k, v in d.items():
        ids = sorted({x for x in v if _pos_int(x)}) if isinstance(v, list) else []
        if str(k).isdigit() and int(k) > 0 and ids:
            out[int(k)] = ids
    return out


def _save_watch(conn, watch):
    tracker.setting_set(conn, WATCH_KEY, json.dumps({str(k): v for k, v in sorted(watch.items())}))


def _watch_add(conn, iid, ids):
    """이슈 `iid` 의 마크 `ids` 를 지켜볼 목록에 더한다(이미 있으면 그대로)."""
    with _watch_lock:
        watch = _load_watch(conn)
        merged = sorted(set(watch.get(iid, [])) | set(ids))
        if watch.get(iid) != merged:
            watch[iid] = merged
            _save_watch(conn, watch)


def _watch_settle(conn, iid, resolved, left):
    """`resolved` 마크는 목록에서 빼고 `left` 는 남긴다 — 그새 더해진 마크는 건드리지 않는다."""
    with _watch_lock:
        watch = _load_watch(conn)
        rest = sorted((set(watch.get(iid, [])) - set(resolved)) | set(left))
        if rest:
            watch[iid] = rest
        else:
            watch.pop(iid, None)
        _save_watch(conn, watch)


def _effective_row(conn, iid):
    """지켜보는 번호의 이슈 행 — 개인 번호가 팀 번호로 올라갔으면 새 번호의 행(`teampromote.promoted_to`). 없으면 None."""
    new = None
    try:
        import teampromote
        new = teampromote.promoted_to(conn, iid)
    except Exception:  # noqa: BLE001 — 대응표를 못 읽으면 옛 번호의 상태로 본다
        pass
    return tracker.get(conn, new if new else iid)


def _portal_state(url, token, mark_id, fetch):
    """포털에 있는 마크 하나의 상태 → (상태 글, None). 마크가 없으면 (None, None), 못 읽으면 (None, 사유 키).
    상태 칸이 없는 옛 서비스는 열림이다(`is_open` 과 같다)."""
    marks, _team, why = fetch_all(url, token, mark_id - 1, fetch=fetch, pages=1)
    if why:
        return None, why
    for raw in marks:
        if isinstance(raw, dict) and raw.get("id") == mark_id:
            state = raw.get("state")
            return (state if isinstance(state, str) else OPEN_STATE), None
    return None, None


def _log_unwritten(conn, iid, marks, text):
    """「처리함」을 못 적었다는 이슈 로그 — 이슈마다 처음 한 번만(1분마다 쌓지 않는다)."""
    if conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND text LIKE ? LIMIT 1",
                    (iid, WATCH_LOG + "%")).fetchone():
        return
    tracker.add_log(conn, iid, f"{WATCH_LOG}{_marks_text(marks)} 를 「처리함」으로 적지 못했다 — {text}. 다음 점검 때 다시 적는다",
                    src=("web", "팀 포털 되적기"))


def adopt_orphans(conn):
    """포털 요청 이슈(출처가 `PORTAL_MARK_HEAD`)가 서고 `link_issue` 가 지켜보기에 넣기 전에 콘솔이 죽은 틈을 메운다 — 안 닫힌 포털
    요청의 마크가 지켜보기 목록에 다 안 들었으면 더한다. 닫힌 이슈는 다시 안 넣는다(이미 적은 것이 되살아나지 않게). 내가 만든 이슈만
    (`_MINE_SQL`). 더한 이슈 수."""
    head = tracker.PORTAL_MARK_HEAD
    rows = conn.execute("SELECT id, source, body FROM issue_task WHERE state<>'done' AND src_kind='web'"
                        " AND substr(src_detail, 1, ?)=? AND " + _MINE_SQL, (len(head), head)).fetchall()
    n = 0
    for r in rows:
        ids = marks_of_issue(dict(r))
        if ids and not set(ids) <= set(_load_watch(conn).get(r["id"], [])):
            _watch_add(conn, r["id"], ids)
            n += 1
    return n


def settle_closed(conn, *, fetch=None, post=None):
    """닫힌 이슈의 마크에 「처리함」을 적는다 → 적은 마크 수. 지켜보는 이슈(`WATCH_KEY`) 가운데 닫힌 것만 본다.

    마크마다 먼저 포털의 지금 상태를 읽어(`fetch_all` 과 같은 읽기) 열림이 아니면 — 팀원이 처리함·버림을 적었다 —
    덮지 않고 뺀다. 열림이면 `{"state": "done"}` 만 적는다. 다시 연 이슈는 아직 닫힌 것이 아니라 남고, 이미 적은 포털은 안 되돌린다.
    못 닿거나 열쇠가 없으면 남겨 다음에 다시 하고 이슈 로그는 처음 한 번만 남긴다. 포털 전체 사유(못 닿음·토큰 거절·팀 DB 없음·목록 읽기 실패)로 멈추면 그 틱의 남은
    이슈는 포털을 부르지 않는다(마크 하나의 거절은 그 마크만 남기고 뒤 이슈는 계속 간다)(닫힌 이슈가 많아도 한 틱이 끊긴 포털을 거듭 기다리지 않게). 읽기·쓰기는 DB 트랜잭션 밖이다."""
    with _watch_lock:
        watch = _load_watch(conn)
        if tracker.setting_get(conn, WATCH_KEY, "") not in ("", json.dumps({str(k): v for k, v in sorted(watch.items())})):
            _save_watch(conn, watch)                       # 꼴이 어긋난 값은 읽을 수 있는 만큼만 남겨 다시 적는다
    closed = {}
    for iid, ids in sorted(watch.items()):
        row = _effective_row(conn, iid)
        if tracker.get(conn, iid) is None:
            _watch_settle(conn, iid, ids, ())              # 지워진 이슈
        elif row is not None and row.get("state") == "done":
            closed[iid] = ids
    if not closed:
        return 0
    url = settings()[0].rstrip("/")
    if not url:
        return 0
    rtoken, rwhy = read_token(settings()[1])
    wtoken, wwhy = read_token(link_token_file(), LINK_TOKEN_PREFIX)
    key_why = (("r", rwhy) if rwhy else ("w", wwhy) if wwhy else None)
    written, halt = 0, None
    for iid, ids in closed.items():
        done, left, stop, wide = [], [], None, False
        if key_why or halt:
            stop = halt or (REASONS if key_why[0] == "r" else LINK_REASONS)[key_why[1]]
            left = list(ids)
        for m in ([] if key_why or halt else ids):
            if stop:
                left.append(m)
                continue
            state, why = _portal_state(url, rtoken, m, fetch)
            if why:
                stop, wide = REASONS.get(why, REASONS["http"]), True   # 목록 읽기는 포털 전체의 일이다
                left.append(m)
            elif state == OPEN_STATE:
                why = _post_fields(url, wtoken, m, {"state": "done"}, post or _http_post, "state", "done")
                if why is None:
                    done.append(m)
                elif why in _LINK_FINAL:
                    pass                                    # 다시 불러도 같은 답 — 버린다
                else:
                    stop, wide = LINK_REASONS.get(why, LINK_REASONS["http"]), why in _PORTAL_WIDE
                    left.append(m)
            # 상태가 열림이 아니거나 포털에 마크가 없다 — 팀원이 적은 것을 덮지 않고 뺀다
        if done:
            tracker.add_log(conn, iid, f"[팀 포털] 마크 {_marks_text(done)} 를 「처리함」으로 적었다", src=("web", "팀 포털 되적기"))
            written += len(done)
        if stop:
            _log_unwritten(conn, iid, left, stop)
            if wide and not key_why:
                halt = halt or stop      # 포털 전체가 멈췄다 — 이 틱의 남은 이슈는 부르지 않고 다음 틱으로. 마크 하나의 거절은 그 마크만 남긴다
        _watch_settle(conn, iid, ids, left)
    return written


# ── 저절로 가져오기 — 1분 고리(이슈 #20442) ─────────────────────────────────────────────────────


def _auto_load(conn):
    try:
        d = json.loads(tracker.setting_get(conn, AUTO_KEY, "") or "{}")
    except ValueError:
        d = {}
    d = d if isinstance(d, dict) else {}
    at = d.get("try")
    return {"ok_at": d["ok_at"] if isinstance(d.get("ok_at"), str) else "",
            "fail_at": d["fail_at"] if isinstance(d.get("fail_at"), str) else "",
            "why": d["why"] if isinstance(d.get("why"), str) else "",
            "try": float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) else 0.0}


def auto_state(conn):
    """설정 화면이 읽는 저절로 가져오기의 마지막 결과 → {"ok_at": 마지막으로 된 시각, "fail_at": 마지막으로 안 된 시각, "why": 안 되는 중이면
    사유 키(`REASONS`), 되고 있으면 빈 글}. 시각은 `YYYY-MM-DDTHH:MM:SS`, 한 번도 없으면 빈 글."""
    st = _auto_load(conn)
    return {k: st[k] for k in ("ok_at", "fail_at", "why")}


def _is_keeper(conn):
    """내 콘솔이 관제소 담당자의 콘솔인가 — 팀에 들었고 떠나지 않았고, 팀 설정의 담당자가 내 로그인이다(대소문자 무시)."""
    me = (teamsync.login(conn) or "").strip()
    keeper = (tracker.setting_get(conn, screensend.KEEPER_KEY, "") or "").strip()
    return bool(me and keeper and me.lower() == keeper.lower() and teamrange.joined(conn) and not teamsync.is_left(conn))


def _epoch(now):
    if now is None:
        return time.time()
    return now.timestamp() if hasattr(now, "timestamp") else float(now)


def _record_auto(conn, now, why):
    """이번 시도의 결과를 적는다. 되다가 안 되기 시작한 때만 알림 한 번(처음부터 안 되던 콘솔과 계속 안 되는 중에는 없다)."""
    st = _auto_load(conn)
    was_ok = bool(st["ok_at"]) and not st["why"]
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))
    if why:
        st.update(fail_at=stamp, why=why)
    else:
        st.update(ok_at=stamp, why="")
    tracker.setting_set(conn, AUTO_KEY, json.dumps(st))
    if why and was_ok:
        try:
            import notify
            notify.emit("team", "팀 포털 마크를 못 가져온다", body=REASONS.get(why, REASONS["http"]),
                        url="/settings#sec-g-mark", prio=3,
                        about="팀 포털 마크", gist="마크 가져오기가 되다가 멈췄다 — 설정 화면에서 까닭을 본다")
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def auto_tick(now=None, *, fetch=None, post=None):
    """1분마다 한 번 — 닫힌 이슈의 마크에 「처리함」(`settle_closed`, 가져오기를 꺼도 돈다), 그리고 설정(`mark.portal`) 분이 지났으면
    가져오기(`pull`). 담당자 콘솔이 아니거나 포털 주소가 없거나 설정이 「끔」이면 가져오지 않는다. `now` 는 초(epoch)나 datetime.
    → {"pulled": 가져왔나, "written": 「처리함」으로 적은 마크 수}."""
    now = _epoch(now)
    out = {"pulled": False, "written": 0}
    conn = tracker.connect()
    try:
        try:
            if _is_keeper(conn):
                adopt_orphans(conn)
            out["written"] = settle_closed(conn, fetch=fetch, post=post)
        except Exception:  # noqa: BLE001 — 닫힘 되적기가 막혀도 가져오기는 돈다
            traceback.print_exc()
        span = int(defaults.get(conn, "mark.portal")) * 60
        if span <= 0 or not settings()[0] or not _is_keeper(conn):
            return out
        st = _auto_load(conn)
        if 0 <= now - st["try"] < span:
            return out
        st["try"] = now                         # 도중에 죽어도 1분마다 되풀이하지 않는다
        tracker.setting_set(conn, AUTO_KEY, json.dumps(st))
    finally:
        conn.close()
    try:
        res = pull(fetch=fetch, post=post)
        why = res.get("error") or ""
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        why = "internal"
    out["pulled"] = True
    if why == "busy":
        return out                              # 손 단추가 도는 중이다 — 결과가 아니다
    conn = tracker.connect()
    try:
        _record_auto(conn, now, why)
    finally:
        conn.close()
    return out


def _loop(*, wait=time.sleep, interval=AUTO_EVERY):
    """1분 고리 — 한 번의 실패로 안 죽는다(`console._local_queue_loop` 와 같은 꼴). 첫 바퀴는 한 바퀴 뒤다(팀 사본이 먼저 맞는다)."""
    while True:
        wait(interval)
        try:
            auto_tick()
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def start_thread():
    """콘솔이 뜰 때 부른다 — 데몬 스레드 `team-marks`. 담당자 콘솔이 아니어도 뜬다(담당자가 바뀌어도 다시 띄우지 않게)."""
    th = threading.Thread(target=_loop, name="team-marks", daemon=True)
    th.start()
    return th
