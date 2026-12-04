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

표준 라이브러리만 쓴다. 네트워크는 `_http_fetch`·`_http_post` 두 곳이고 테스트는 `fetch=`·`post=` 로 가짜를 넣는다.
"""
import datetime
import http.client
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request

import inbox
import repos
import sitecfg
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


def fetch_all(url, token, after, fetch=None):
    """(마크 목록, teamUrl, None) 또는 ([], None, 사유 키). `more` 가 참이면 마지막 번호 뒤로 다시 부른다.

    예외는 올리지 않는다 — 화면 하나가 네트워크 장애로 500 이 되면 안 된다."""
    fetch = fetch or _http_fetch
    headers = {"authorization": f"Bearer {token}", "accept": "application/json"}
    marks, team_url, cur = [], None, int(after or 0)
    for _ in range(MAX_PAGES):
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


def pull(*, fetch=None, url=None, token_file=None, post=None):
    """한 번 당긴다 → {"added": n, "dup": k, "skipped": s, "handled": h, "relinked": r, "pending": p,
    "error": 사유 키 또는 None}.

    순서: 미룬 되적기 다시 적기(`retry_pending`, 읽기와 열쇠가 달라 결과와 무관하게 먼저) → 커서 읽기 → 당기기 →
    마크마다 조각 만들기(팀 포털에서 이미 처리된 마크는 `handled`, 출처가 이미 있으면 `dup`) → 묶음에 넣기 →
    묶음 제목 다시 세기 → 커서를 본 번호의 최댓값으로(형식이 어긋나 건너뛴 마크·처리된 마크 번호도 든다).
    읽기가 실패면 조각은 아무것도 안 만들고 커서도 그대로다."""
    cfg_url, cfg_tf = settings()
    url = (url or cfg_url).rstrip("/")
    out = {"added": 0, "dup": 0, "skipped": 0, "handled": 0, "relinked": 0, "pending": 0, "error": None}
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
        top = after
        groups, touched = {}, {}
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
            title, _rest = inbox._split(m["memo"])
            iid = tracker.create(conn, title, body=mark_body(m, team_url), kind="idea",
                                 tags=f"{repos.REPO_TAG_PREFIX}{TEAM_REPO}",
                                 source=f"{SOURCE_PREFIX}{m['id']}",
                                 src=("web", "팀 포털 마킹"))
            if not iid:
                out["dup"] += 1      # 이미 당긴 마크(출처 유일 색인) — 두 조각이 되지 않는다
                continue
            surl = screen_url(team_url, m["path"])
            gid = _group_for(conn, surl, m["title"] or m["path"], groups)
            if gid:
                tracker.set_parent(conn, iid, gid)
                touched[gid] = m["title"] or m["path"]
            out["added"] += 1
        for gid, st in touched.items():
            n = len(tracker.list_ideas(conn, parent_id=gid, limit=100000))
            row = tracker.get(conn, gid) or {}
            conn.execute("UPDATE issue SET title=?, updated=? WHERE id=?",
                         (inbox.group_title(row, n) or inbox.team_group_title(n, st),
                          tracker._now(), gid))
        conn.commit()
        # 커서는 쓰기 직전에 다시 읽어 큰 쪽만 쓴다 — 콘솔은 요청마다 스레드라 두 당기기가 겹치면, 늦게 끝난 쪽이
        # 먼저 끝난 쪽이 올린 커서를 제가 처음 읽은 작은 값 기준으로 덮어 뒤로 돌릴 수 있다.
        cur = _read_cursor(conn)
        if top > cur:
            tracker.setting_set(conn, CURSOR_KEY, top)
    finally:
        conn.close()
    return out


def message(added=0, skipped=0, error=None, handled=0, relinked=0, pending=0):
    """화면 토스트 한 줄."""
    if error:
        return REASONS.get(error, REASONS["http"])
    text = f"팀 포털 마크 {added}건을 담았다" if added else "새 마크가 없다"
    if handled:
        text += f" · 팀 포털에서 이미 처리한 {handled}건은 담지 않았다"
    if skipped:
        text += f" · 꼴이 어긋난 {skipped}건은 건너뛰었다"
    if relinked:
        text += f" · 미뤄 둔 이슈 번호 {relinked}건을 팀 포털에 적었다"
    if pending:
        text += f" · 팀 포털에 못 적은 이슈 번호 {pending}건이 남았다(이슈 로그에 사유)"
    return text


_QUERY_COUNTS = (("skipped", "tms"), ("handled", "tmh"), ("relinked", "tmr"), ("pending", "tmp"))


def _qint(q, name):
    v = (q.get(name) or [""])[0]
    return int(v) if v.isdecimal() and len(v) < 7 else 0


def message_from_query(q):
    """`/inbox` 쿼리(parse_qs 꼴) → 토스트 글 또는 None. 숫자(`tm`·`tms`·`tmh`·`tmr`·`tmp`)와 표 안의 사유 키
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
    headers = {"authorization": f"Bearer {token}", "content-type": "application/json",
               "accept": "application/json"}
    body = json.dumps({"issue": int(issue_id)}).encode()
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
    if not (isinstance(d, dict) and d.get("ok") is True and isinstance(mark, dict)
            and mark.get("issue") == int(issue_id)):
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
