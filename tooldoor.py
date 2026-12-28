"""바깥 도구 문 `/api/tool/v1/`(이슈 #20434 판 2) — 팀원이 자기 도구에서 관제소를 읽고 이슈·알림을 넣고, 폰에서 옮긴 파일의 지우기를
부탁하는(이슈 #20704) 끝점 일곱의 순수 함수.

입구는 `handle` 하나다. 차례는 ① 사외 길(중계)이면 404 ② 경로 판정(`v1` 밖·모르는 끝은 404, 메서드가 틀리면 405)
③ `Authorization: Bearer` 도구 토큰(`tooltoken.who`) — 없거나 모르면 401 ④ 판(read·write) ⑤ 끝점이다. 폰 파일 끝점 셋의 ④는
판이 아니라 폰 파일 권한(`tooltoken.PHONES`)만 본다. ③ 앞에서는 DB 를
열지 않고 끝점 함수도 부르지 않는다. 공유 토큰(`~/.watchdog/token`)은 `wdt_` 꼴이 아니라 401 이다 — 이슈와 알림마다
어느 도구인지 남아야 해서다. 그래서 이 모듈은 `console` 을 싣지 않는다.

답은 늘 `(HTTP 코드, JSON 객체, 덧붙일 머리)` 다. 오류 꼴은 `{"v":1,"error":<사람 글>,"code":<낱말>}` 이고 낱말은 `ERRORS` 아홉이다. 422 `secret` 은 글에 비밀값으로 보이는 것이
있어 넣지 않았다는 뜻이다(이슈 #20765) — 훑는 것은 `console._do_post` 의 문이고 여기는 그 글을 `refuse` 로 받아 토큰과 판을 잰 뒤에 답한다.
폰 파일의 이름·폴더·자리·해시는 로그와 오류 글에 싣지 않는다.

v1 꼴은 `tests/test_tooldoor_contract.py` 가 박는다 — 칸을 빼거나 뜻을 바꾸면 판을 올린다(설계 5.4).

도구 이름은 늘 `who` 가 돌려준 토큰 행의 이름이다 — 요청 본문에서 읽지 않는다(이슈 출처·알림 제목·로그가 이 값을 쓴다).
제목·본문에 `<!--`(합격선·장부 표지 꼴)와 `(바깥 도구 글 끝)`(발사문 자료 머리의 끝)을 거절한다 — 발사문에서 자료가 지시로
바뀌지 않게(설계와 다른 점 9)."""
import datetime as dt
import json
import re
import sqlite3
import sys
import traceback
import urllib.parse

import config
import defaults
import menucount
import next_action
import notify as notify_mod
import phonefiles
import tooltoken
import tracker

API_VERSION = 1
PREFIX = "/api/tool/"
MAX_BODY = 64 * 1024
TITLE_MAX = 200
ISSUE_BODY_MAX = 20000
NOTE_BODY_MAX = 2000
# HTTP → 오류 낱말(계약 v1). 405 는 머리 `Allow`, 429 는 머리 `Retry-After`(다음 자정까지 남은 초)를 단다.
ERRORS = {401: "token", 403: "scope", 400: "input", 404: "path", 405: "method", 429: "cap", 422: "secret", 503: "busy", 500: "fail"}
# 모든 답에 다는 머리 — 콘솔 핸들러가 단다(이 모듈의 `extra_headers` 에는 오류 머리만 든다).
HEADERS = {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
# 끝 → {메서드: 이 모듈의 함수 이름}. 함수는 부를 때 이름으로 찾는다(시험이 갈아 끼운다).
ENDPOINTS = {"now": {"GET": "now"}, "issues": {"GET": "issues", "POST": "put_issue"}, "notify": {"POST": "notify"},
             "phone-files": {"GET": "phone_files"}, "phone-deletes": {"GET": "phone_deletes", "POST": "put_phone_delete"}}
_WRITE = {"put_issue", "notify"}
# 폰 파일 끝점 → 받는 폰 파일 권한. 여기 든 끝점은 `scope` 를 안 본다. 표에 없는 권한 값은 거절이다.
_PHONE = {"phone_files": ("list", "delete"), "phone_deletes": ("list", "delete"), "put_phone_delete": ("delete",)}
_QUERY = {"issues", "phone_files", "phone_deletes"}     # 본문이 아니라 질의를 받는 끝점
_PHONE_NO_RE = re.compile(r"[0-9]{1,15}")
# 부탁 한 건의 v1 칸 — 저장의 번호(`rid`)와 도구 이름은 내보내지 않는다.
_ASK_FIELDS = ("key", "folder", "name", "size", "sha256", "place", "state", "why", "asked_at", "done_at", "keep_until", "restored_at", "phone")
_FORBIDDEN = ("<!--", "(바깥 도구 글 끝)")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_DUE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")

# 콘솔이 `tooldoor.MENU = MENU` 로 꽂는 메뉴 숫자 셈(`menucount.Counter`). 없으면 「멈춘 이슈」는 null 이다.
MENU = None


class _Bad(Exception):
    """꼴이 틀린 칸 — 400 `input`. 글은 어느 칸인지 말한다."""


def _err(code, msg, extra=None):
    return code, {"v": API_VERSION, "error": msg, "code": ERRORS[code]}, dict(extra or {})


def secs_to_midnight(at=None):
    """다음 지역 자정까지 남은 초(정수, 1 이상) — 429 의 `Retry-After`. 하루 몫은 날짜가 바뀌면 새로 센다."""
    at = at or dt.datetime.now()
    nxt = dt.datetime.combine(at.date() + dt.timedelta(days=1), dt.time())
    return max(1, int(-(-(nxt - at).total_seconds() // 1)))


def _cap():
    """끝점의 429 답(코드, 객체) — 머리 `Retry-After` 는 `handle` 이 단다."""
    return _err(429, "오늘 몫을 다 썼다 — 자정 뒤에 다시")[:2]


def _issue_url(iid):
    return config.console_url(config.OPS_SVC_BASE, f"/issues/{iid}")


def _header(headers, name):
    """머리 하나 — `http.client.HTTPMessage`(대소문자 무관 `get`)나 dict 둘 다 받는다."""
    if headers is None:
        return ""
    if isinstance(headers, dict):
        for k, v in headers.items():
            if k.lower() == name.lower():
                return v or ""
        return ""
    return headers.get(name) or ""


def _bearer(headers):
    scheme, _, raw = _header(headers, "Authorization").strip().partition(" ")
    return raw.strip() if scheme.lower() == "bearer" else ""


# ── 칸 꼴 ───────────────────────────────────────────────────────────────────────────────────────

def _text(data, field, *, need=False, limit, line=False):
    v = data.get(field)
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise _Bad(f"{field} 는 글이어야 한다")
    if line:
        v = v.strip()
    if need and not v:
        raise _Bad(f"{field} 가 비었다")
    if len(v) > limit:
        raise _Bad(f"{field} 는 {limit}자까지다")
    if line and _CTRL_RE.search(v):
        raise _Bad(f"{field} 에 줄바꿈이나 제어 글자를 쓸 수 없다")
    for bad in _FORBIDDEN:
        if bad in v:
            raise _Bad(f"{field} 에 {bad!r} 를 쓸 수 없다")
    return v


def _url(data):
    v = _text(data, "url", limit=2000).strip()
    if not v:
        return ""
    if not v.startswith(("http://", "https://")) or config.link_problem("tool", "도구", v, ""):
        raise _Bad("url 은 http:// 나 https:// 주소여야 한다")
    return v


def _key(v):
    if not isinstance(v, str) or not tooltoken.KEY_RE.fullmatch(v):
        raise _Bad("key 꼴이 아니다(영문·숫자·._~:/@#+- 1~120자)")
    return v


def _issue_fields(data):
    key = _key(data.get("key"))
    title = _text(data, "title", need=True, limit=TITLE_MAX, line=True)
    body = _text(data, "body", limit=ISSUE_BODY_MAX)
    size = data.get("size")
    size = "S" if size in (None, "") else size
    if size not in tracker.SIZES:
        raise _Bad("size 는 S·M·L 중 하나다")
    due = data.get("due")
    if due in (None, ""):
        due = None
    else:
        if not isinstance(due, str) or not _DUE_RE.match(due):
            raise _Bad("due 는 YYYY-MM-DD 꼴이다")
        try:
            dt.date.fromisoformat(due)
        except ValueError:
            raise _Bad("due 가 없는 날짜다") from None
    return {"key": key, "title": title, "body": body, "size": size, "due": due, "url": _url(data)}


# ── 끝점 ────────────────────────────────────────────────────────────────────────────────────────

def now(conn, tool):
    """지금 수 — 답할 결정·안 본 리포트·멈춘 이슈·머지 실패. 읽기만 한다(열람 쓰기 `tracker.seen_mark` 를 안 부른다)."""
    at = dt.datetime.now()
    t = None
    if MENU is not None:
        try:
            MENU.asked()                     # 창 하나가 물은 것으로 친다 — 도구가 묻는 동안 이슈 셈이 낡지 않게
            t = MENU.view().get(menucount.ISSUES)
        except Exception:  # noqa: BLE001 — 셈을 못 읽으면 못 셈(null)이다, 다른 수까지 막지 않는다
            traceback.print_exc()
            t = None
    return 200, {"v": API_VERSION, "at": at.astimezone().isoformat(timespec="seconds"),
                 "decisions": menucount.decision_count(conn).n,
                 "reports": len(next_action.report_hits(conn, at, next_action.reader(conn))),
                 "stuck": None if t is None else t.bad,
                 "merge_failed": next_action.merge_fail_issues(conn, at)}


def issues(conn, tool, query):
    """이슈 목록(`tracker.list_issues` 기본 차례·200행). `state` 로 거르고 `key` 로 이 도구의 열쇠 하나를 찾는다.
    `key` 칸은 이 도구가 넣은 이슈에만 찬다 — 남의 열쇠는 null."""
    query = query or {}
    state = query.get("state") or None
    if state is not None and state not in tracker.STATES:
        raise _Bad("state 는 open·doing·hold·done 중 하나다")
    ids = None
    if query.get("key") is not None:
        found = conn.execute("SELECT id FROM issue_task WHERE source=?",
                             (tooltoken.source_of(tool["name"], _key(query["key"])),)).fetchone()
        ids = [found["id"]] if found else []
    out = []
    for r in tracker.list_issues(conn, state=state, ids=ids):
        parsed = tooltoken.parse_source(tracker._row_get(r, "source", "") or "")
        out.append({"id": r["id"], "title": r["title"], "state": r["state"], "size": r["size"] or None,
                    "due": (r["due"] or "")[:10] or None, "url": _issue_url(r["id"]),
                    "key": parsed[1] if parsed and parsed[0] == tool["name"] else None})
    return 200, {"v": API_VERSION, "issues": out}


def _found(conn, source):
    return tracker.row_by_source_any_kind(conn, source)   # 조각(idea)으로 바뀐 이슈도 — 아니면 같은 열쇠가 색인에 부딪혀 500


def _answer(code, row, created):
    return code, {"v": API_VERSION, "id": row["id"], "created": created, "state": row["state"], "url": _issue_url(row["id"])}


def put_issue(conn, tool, data):
    """이슈 넣기 — 같은 열쇠가 있으면 그 이슈로 200(하루 몫을 보지 않는다), 없으면 몫을 잡고 만들어 201.
    담당은 `me` 다(사람이 맡겨야 클로드에게 간다). 태그는 받지 않는다 — `repo:` 태그가 팀 판정과 세션 저장소로 데려가지 않게."""
    f = _issue_fields(data)
    name = tool["name"]
    source = tooltoken.source_of(name, f["key"])
    row = _found(conn, source)
    if row is not None:
        return _answer(200, row, False)
    if not tooltoken.take(conn, name, "issue"):
        return _cap()
    src = ("tool", name, "")
    try:
        tracker.set_src("tool", name, session="")
        d = defaults.load(conn, "issue")
        iid = tracker.create(conn, f["title"], owner="me", kind="normal", size=f["size"], prio=d["issue.prio"],
                             channel=d["issue.channel"], due=f["due"], body=f["body"], source=source,
                             source_url=f["url"], src=src)
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        tooltoken.give_back(conn, name, "issue")
        raise
    finally:
        tracker.clear_src()
    if iid is None:
        tooltoken.give_back(conn, name, "issue")
        row = _found(conn, source)
        if row is not None:                  # 같은 열쇠가 동시에 왔다 — 먼저 선 쪽 번호를 준다
            return _answer(200, row, False)
        return _err(500, "이슈를 만들지 못했다")[:2]
    tracker.add_log(conn, iid, f"[바깥 도구] {name} 이 넣었다 — 열쇠 {f['key']}", src=src)
    return _answer(201, _found(conn, source) or {"id": iid, "state": "open"}, True)


def notify(conn, tool, data):
    """알림 넣기 — 제목 앞에 `[도구 이름] ` 을 붙여 알림함에서도 어느 도구인지 보이게 한다(`about` 은 원장에 안 남는다).
    설정 `tool.notify` 가 `inbox` 면 원장에만(사유 `tool`), `phone` 이면 결과 갈래로 보낸다. 막혔어도(조용시간 등) 200."""
    title = _text(data, "title", need=True, limit=TITLE_MAX, line=True)
    body = _text(data, "body", limit=NOTE_BODY_MAX)
    url = _url(data)
    name = tool["name"]
    if not tooltoken.take(conn, name, "note"):
        return _cap()
    mode = {"lane": "result"} if defaults.get(conn, "tool.notify") == "phone" else {"suppress": "tool"}
    notify_mod.emit_detail("other", f"[{name}] {title}", body=body, url=url, prio=3, refs={"tool": name},
                           about=f"바깥 도구 {name}", conn=conn, **mode)
    return 200, {"v": API_VERSION, "ok": True}


# ── 폰 파일(이슈 #20704) ────────────────────────────────────────────────────────────────────────

def _only_test(conn):
    """설정 「폰에서 받을 폴더」가 「시험 폴더만」인가."""
    return defaults.get(conn, "app.files_scope") == "test"


def _ask_out(row):
    return {k: row[k] for k in _ASK_FIELDS}


def phone_files(conn, tool, query):
    """폰마다 지켜보는 폴더와 파일 목록(`phonefiles.listing`). `folder` 와 `phone` 으로 거른다. 「시험 폴더만」이면 시험 폴더만 나온다."""
    query = query or {}
    phone = query.get("phone") or None
    if phone is not None:
        if not _PHONE_NO_RE.fullmatch(phone) or int(phone) < 1:
            raise _Bad("phone 은 폰 번호다")
        phone = int(phone)
    only_test = _only_test(conn)
    # 읽기 트랜잭션 하나로 읽는다 — 폴더를 읽고 파일을 읽는 사이에 폰이 새 목록을 다 보내면 그 폴더가 빈 것으로 나가고,
    # 도구는 그것을 「파일이 없다」로 읽는다.
    conn.execute("BEGIN")
    try:
        phones = phonefiles.listing(conn, folder=query.get("folder") or None, phone=phone, only_test=only_test)
    finally:
        conn.rollback()
    return 200, {"v": API_VERSION, "phones": phones}


def phone_deletes(conn, tool, query):
    """이 도구가 넣은 지우기 부탁과 결과, 새것부터 500건. `key` 와 `state` 로 거른다."""
    query = query or {}
    key = None if query.get("key") is None else _key(query["key"])
    state = query.get("state") or None
    states = ("wait", *phonefiles.RESULTS)
    if state is not None and state not in states:
        raise _Bad(f"state 는 {'·'.join(states)} 중 하나다")
    return 200, {"v": API_VERSION, "deletes": [_ask_out(r) for r in phonefiles.asks(conn, tool["name"], key=key, state=state)]}


def put_phone_delete(conn, tool, data):
    """지우기 부탁 넣기 — 같은 열쇠가 있으면 몫을 안 쓰고 그 부탁으로 200(다른 파일·다른 폰이면 400), 없으면 몫을 잡고 넣어 201.
    넣기가 지면 몫을 돌려준다. 「시험 폴더만」이면 다른 폴더의 새 부탁은 400 이다."""
    name = tool["name"]
    key = _key(data.get("key"))
    phonefiles.sweep(conn)          # 기한이 지난 부탁을 「기다림」으로 답하지 않는다
    only_test = _only_test(conn)
    if phonefiles.find(conn, name, key) is not None:
        row, created = phonefiles.ask(conn, name, data, only_test=only_test)
    else:
        if not tooltoken.take(conn, name, "delete"):
            return _cap()
        try:
            row, created = phonefiles.ask(conn, name, data, only_test=only_test)
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            tooltoken.give_back(conn, name, "delete")
            raise
        if not created:             # 같은 열쇠가 동시에 왔다 — 먼저 선 것을 준다
            tooltoken.give_back(conn, name, "delete")
    return (201 if created else 200), {"v": API_VERSION, "created": created, **_ask_out(row)}


# ── 입구 ────────────────────────────────────────────────────────────────────────────────────────

def _route(method, path):
    """(함수 이름, None) 또는 (None, 오류 답)."""
    rest = path[len(PREFIX):] if path.startswith(PREFIX) else None
    parts = rest.split("/") if rest is not None else []
    if len(parts) != 2 or parts[0] != f"v{API_VERSION}" or parts[1] not in ENDPOINTS:
        return None, _err(404, "모르는 주소다")
    allowed = ENDPOINTS[parts[1]]
    if method not in allowed:
        return None, _err(405, "이 주소가 받지 않는 메서드다", {"Allow": ", ".join(sorted(allowed))})
    return allowed[method], None


def _json_body(body):
    if body is None:
        body = b""
    if len(body) > MAX_BODY:
        raise _Bad(f"요청 본문은 {MAX_BODY // 1024}KB 까지다")
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise _Bad("요청 본문이 JSON 이 아니다") from None
    if not isinstance(data, dict):
        raise _Bad("요청 본문은 JSON 객체여야 한다")
    return data


def handle(method, path, headers, body=b"", query=None, *, refuse=""):
    """문 하나의 입구 → `(code, obj, extra_headers)`. `path` 에 `?질의` 가 붙어 오면 떼어 `query` 로 읽는다
    (`query` 를 따로 주면 그쪽이 이긴다 — 글이면 질의 문자열, dict 면 그대로). `refuse` 는 비밀값 문이 막은 까닭이다."""
    path, _, qs = (path or "").partition("?")
    if query is None:
        query = qs
    if isinstance(query, str):
        query = {k: v[0] for k, v in urllib.parse.parse_qs(query, keep_blank_values=True).items()}
    if config.request_is_relay():
        return _err(404, "모르는 주소다")
    fname, bad = _route(method, path)
    if bad is not None:
        return bad
    raw = _bearer(headers)
    if not raw.startswith(tooltoken.PREFIX):      # 공유 토큰 꼴 포함 — DB 를 열기 전에 거절
        return _err(401, "도구 토큰이 없거나 모른다")
    conn = None
    try:
        conn = tracker.connect()
        tool = tooltoken.who(conn, raw)
        if tool is None:
            return _err(401, "도구 토큰이 없거나 모른다")
        if fname in _PHONE:
            if tool["phone"] not in _PHONE[fname]:
                return _err(403, "폰 파일 권한이 없는 토큰이다")
        elif fname in _WRITE and tool["scope"] != "write":
            return _err(403, "읽기 토큰으로는 쓸 수 없다")
        if refuse:
            return _err(422, refuse)
        fn = globals()[fname]
        if fname == "now":
            res = fn(conn, tool)
        elif fname in _QUERY:
            res = fn(conn, tool, query)
        else:
            res = fn(conn, tool, _json_body(body))
        code, obj = res
        return code, obj, ({"Retry-After": str(secs_to_midnight())} if code == 429 else {})
    except (_Bad, phonefiles.Bad) as e:          # 두 예외의 글은 칸 이름만 말한다
        return _err(400, str(e))
    except sqlite3.OperationalError as e:
        if "locked" in str(e) or "busy" in str(e):
            return _err(503, "관제소 DB 가 바쁘다 — 잠시 뒤 다시")
        traceback.print_exc(file=sys.stderr)
        return _err(500, "관제소가 요청을 처리하지 못했다")
    except Exception:  # noqa: BLE001 — 문은 늘 JSON 으로 답한다
        traceback.print_exc(file=sys.stderr)
        return _err(500, "관제소가 요청을 처리하지 못했다")
    finally:
        if conn is not None:
            conn.close()
