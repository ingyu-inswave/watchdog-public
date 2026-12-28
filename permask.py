"""권한 요청 폰 답(이슈 #1992·#20020) — 백그라운드 세션이 사람 승인을 기다리면 폰으로 묻고 사람이 답한다.

세션 훅(`claude-plugin/hooks/perm-ask.py`, `PermissionRequest`)이 `POST /api/perm` 으로 요청 한 건을 만들면 이 모듈이
`perm_ask` 표에 행을 넣고 1회용 키를 만들어 알림(종류 `perm_ask`)을 낸다. 알림이 여는 화면 `GET /perm/<키>` 에서
사람이 명령 전문을 보고 승인·거절하면(`POST /perm/<키>/answer`) 훅이 `GET /api/perm/<id>` 로 그 답을 읽어 세션에 낸다.

권한 요청의 수명:
- **훅이 기다리는 동안 열려 있다.** 만들기 본문에 `watch`(먼저 끝난 요청을 스스로 닫는 훅의 표지)가 있으면 마감은 `MAX_TTL_SEC`(3일)
  하나이고, 폰 알림이 안 갔어도(조용시간·음소거·발송 실패) 닫지 않는다 — 화면이 그 요청을 보이고, 폰에는 `tick.check_perm_asks` 가
  한 번 더 낸다(`notify_again`).
- **표지가 없는 옛 훅의 요청은 짧다.** 옛 훅은 터미널 답을 모른 채 마감까지 맥박을 잇는다. 그래서 마감이 `TTL_SEC`(30분)이고, 조용시간에
  막혔으면 조용시간 끝 + 30분이다(`quiet_deadline`, 이슈 #20002, 상한 `OLD_TTL_SEC`). 그 밖의 까닭으로 폰에 안 갔으면 바로 닫는다.
- **맥박이 열림을 정한다.** 훅의 `GET /api/perm/<id>` 가 칸 `seen_at` 을 적는다(`_beat`). `SEEN_STALE_SEC`(60초) 넘게 낡으면
  듣는 훅이 없는 것이라 `expired`(까닭 `GONE_REASON`)로 읽고 답도 안 받는다. 표의 상태는 그대로라 맥박이 다시 오면 `pending`
  으로 돌아온다(콘솔 재시작).
- **먼저 끝난 요청은 훅이 닫는다.** 훅이 세션 기록에서 그 도구 호출의 결과를 보거나 등록부에서 본 세션의 권한 창이 닫힌 것을 보면
  `POST /api/perm/<id>/terminal` 에 까닭을 싣는다(`CLOSE_REASONS` — 터미널에서 답했다, Claude Code 가 거절했다). 훅이 멈춤 신호(터미널
  Esc, 세션 멈춤)를 받거나 Claude 가 죽은 것을 보아도 같은 길로 바로 닫는다(세션이 더 기다리지 않는다). 맥박은 훅이 그럴 틈도 없이
  죽었을 때의 그물이다. 이미 승인·거절한 행이면 답은 두고 칸 `late_why` 에 까닭만 적어 화면이 「승인이 늦었다」·「거절이 늦었다」고
  말한다(`closed_text`).
- **마감에는 터미널만 남는다.** 훅이 마감(서버가 준 `ttl_sec` 이나 훅 자신의 상한)에 `POST /api/perm/<id>/expire` 로 닫으면 이슈
  대화 면을 여는 알림이 간다.

지키는 것:
- **키 원문은 표에 두지 않는다** — sha256 hex(`key_hash`)만 둔다. 원문은 만들기 응답과 알림 주소에 실리므로 알림
  원장(`notification.url`)에는 남는다(`perm_path` 가 그 원장에서 승인 화면 경로를 읽는다). 이 모듈은 사람이 설정에서
  자동 승인을 고르지 않으면(`_auto_on`) 승인을 만들지 않지만, 같은 계정의 세션이 그 원장이나 설정을 읽고 건드리는 것까지 막지는 못한다.
- **키 하나는 한 번만 답한다** — 답하기는 `OPEN_SQL`(열린 요청) 조건의 한 문장 UPDATE 다.
- **만료는 답을 덮지 않는다** — 만료하기도 `state='pending'` 조건의 한 문장 UPDATE 다. 마감 직전에 들어온 답이 이긴다.
- **공유 토큰은 알림과 화면에 없다** — 화면은 셸(`ui.page`)을 쓰지 않는 단독 HTML 이다(셸은 마킹 토글에 토큰을 싣는다).
- 개인 모드만이다. 팀 모드에서 다섯 경로는 콘솔이 404 로 닫는다(`owns`).

질문 카드(이슈 #2112 설계 5.6): 훅이 `AskUserQuestion` 요청에 `can_answer: true` 를 실으면 행의 `can_answer` 가 1 이다.
마감은 `TTL_SEC`(30분)이고 맥박 판정은 걸지 않는다. 폰 알림이 안 갔으면 그 자리에서 닫고 만들기 응답의 `wait` 가 거짓이라
훅이 바로 터미널 창으로 넘긴다. 단 그 세션이 관제소 이슈에 붙어 있으면(`issue_card`) 닫지 않고(`wait` 참), 알림·마감
알림은 그 이슈 대화 면(`/issues/<id>/talk#s-<sid8>`, 이슈 #2245)을 연다. 대화 면은 `answer_card`(한 문장 UPDATE)로
답을 `answers` 에 싣고, 훅은 터미널에서 먼저 답한 것을 보면 `POST /api/perm/<id>/terminal`(`close_terminal`, 알림
없음)로 닫는다. 승인 화면과 권한 답(`answer`)은 카드 행에 승인을 붙이지 못한다.
"""
import base64
import datetime
import hashlib
import html
import json
import re
import secrets
import sqlite3
import sys
import threading
import urllib.parse

import config
import driver
import notify
import repos
import tracker
import transcript
import ui

TTL_SEC = 1800                  # 질문 카드와 옛 훅(`watch` 표지 없음)이 만든 권한 요청의 마감
QUIET_GRACE_SEC = 1800          # 옛 훅의 요청이 조용시간에 막혔으면 조용시간 끝 + 이만큼까지 연다(이슈 #20002)
OLD_TTL_SEC = 12 * 3600         # 그렇게 늘린 마감의 상한 — 옛 훅의 timeout(43260초)보다 짧아야 한다
MAX_TTL_SEC = 3 * 24 * 3600     # 권한 요청의 마감 — 훅 상한(`PERM_ASK_MAX_SEC`)과 timeout(`hooks.json`)보다 짧아야 한다
SEEN_WRITE_SEC = 10             # 맥박을 이만큼 낡았을 때만 적는다(훅은 3초마다 묻는다)
SEEN_STALE_SEC = 60             # 맥박이 이보다 낡으면 듣는 훅이 없다 — 닫힌 것으로 읽고 답을 안 받는다
SEEN_GONE_SEC = 300             # 폰 알림을 거두는 문턱 — 배포로 콘솔이 1분 넘게 쉬어도 산 요청의 알림을 안 내린다
AGAIN_PRIO = 4                  # 두 번째 알림의 중요도(첫 알림과 같다)
AGAIN_SEC = 1800                # 첫 알림이 닿은 지 이만큼 답이 없으면 한 번 더 낸다
TOOL_INPUT_MAX = 64 * 1024      # 도구 입력 JSON 글 상한(넘으면 잘라 표시)
REASON_MAX = 200                # 거절 사유 상한
UA_MAX = 300
FIELD_MAX = {"session_id": 200, "session_name": 200, "agent_type": 200, "cwd": 2000, "tool_name": 200}
BODY_HEAD = 120                 # 알림 본문에 싣는 명령 앞 글자 수
MAX_BODY_BYTES = 1024 * 1024    # `POST /api/perm` 본문 상한 — 콘솔 라우트 표가 읽는다
TERM_BODY_BYTES = 4096          # `POST /api/perm/<id>/terminal` 본문 상한
STATES = ("pending", "allow", "deny", "expired")
UNDELIVERED = "세션에 전하지 못했다. 다시 누른다"
DECISIONS = ("allow", "deny")
TRUNC_MARK = "\n…(잘림)"
ASK_TOOL = "AskUserQuestion"        # 답을 받는 질문 카드 도구(이슈 #2112)
MODE_KEY = "launch.perm_answer"     # 설정 — 권한 요청을 사람에게 묻나(`ask`), 자동으로 승인하고 알리기만 하나(`auto`, 이슈 #20151)
HUMAN_TOOLS = (ASK_TOOL, "ExitPlanMode")       # 자동 승인이 켜져도 사람이 답한다 — 명령이 아니라 사람의 선택과 계획 승인을 묻는다
AUTO_UA = "auto"                    # 자동으로 승인한 행의 `answered_ua`
TERMINAL_REASON = "터미널에서 답함"             # 훅이 터미널 답을 보고 닫은 행의 사유
DENIED_REASON = "Claude Code 가 거절함"        # 훅이 자동 거절(사람 답이 제때 없음)을 보고 닫은 행의 사유
GONE_REASON = "세션이 더 기다리지 않음"          # 훅이 멈춤 신호를 받고 닫은 행, 맥박이 끊겨 닫힌 것으로 읽은 행(`_effective`)의 사유
CLOSE_REASONS = {"answered": TERMINAL_REASON, "denied": DENIED_REASON, "gone": GONE_REASON}     # `/terminal` 본문의 `why` → 사유

# 답을 받을 수 있는 행의 조건 — 읽는 쪽(`_effective`)과 답하는 UPDATE 가 어긋나지 않게 한 짝으로 둔다(`_is_open` 과 같은 뜻,
# 그물 `tests/test_permask_life.py`). 맥박 판정은 권한 요청(`can_answer=0`)에만 건다. 이름 붙은 자리 값은 `_open_args`.
OPEN_SQL = ("state='pending' AND expires_at > :now"
            " AND (can_answer=1 OR COALESCE(seen_at, created_at) >= :seen)")

_KEY = r"[A-Za-z0-9_-]{16,64}"
PAGE_RE = re.compile(rf"/perm/({_KEY})")
ANSWER_RE = re.compile(rf"/perm/({_KEY})/answer")
API_STATE_RE = re.compile(r"/api/perm/(\d{1,9})")
API_EXPIRE_RE = re.compile(r"/api/perm/(\d{1,9})/expire")
API_TERM_RE = re.compile(r"/api/perm/(\d{1,9})/terminal")
_PATH_END_RE = re.compile(rf"/perm/{_KEY}\Z")
_REDACT_RE = re.compile(r"(/perm/)[^/?#]+")
STAMP = "%Y-%m-%dT%H:%M:%S"


# 다른 구동기에 답을 전하는 동안 칸 `late_why` 에 서는 임시 표지(Claude 몫 행에는 서지 않는다). 적어 둔 답이 아직 닿았다고
# 못 하므로, 그 사이 온 `close_terminal`·`expire` 가 이 표지를 보고 닫힘을 적는다 — 못 전하면 `pending` 이 아니라 닫는다.
# `closed_text` 는 `_LATE_NOTE` 의 까닭만 읽어 이 표지를 지나친다.
DELIVERING = "delivering"
DEADLINE_CAME = "deadline"
# 사람이 답했는데 못 전해 다시 열린 행의 표지 — 그대로 닫히면 사람은 답한 줄 알고 있으므로 `sweep_unsent` 가 한 번 알린다. 다음 답이 덮는다.
UNSENT = "unsent"


def _now():
    """지금(로컬, 초 단위). 시험이 갈아 끼운다."""
    return datetime.datetime.now().replace(microsecond=0)


def _stamp(dt):
    return dt.strftime(STAMP)


def key_hash(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def owns(path):
    """이 모듈의 경로인가 — `/api/perm`, `/api/perm/…`, `/perm/…`. 콘솔이 팀 모드에서 이 경로를 404 로 닫는다."""
    return path == "/api/perm" or path.startswith(("/api/perm/", "/perm/"))


def redact(path):
    """감사 로그용 — `/perm/<키>` 의 키 글자를 걷는다(키는 저장하지 않는다)."""
    return _REDACT_RE.sub(r"\1<key>", path) if "/perm/" in path else path


def is_expire_call(path):
    """`POST /api/perm/<id>/expire` 인가(라우트 표의 술어)."""
    return API_EXPIRE_RE.fullmatch(path) is not None


def is_terminal_call(path):
    """`POST /api/perm/<id>/terminal` 인가(라우트 표의 술어)."""
    return API_TERM_RE.fullmatch(path) is not None


# ── 표 ──────────────────────────────────────────────────────────────────────

def _text(v, limit):
    s = v if isinstance(v, str) else ("" if v is None else str(v))
    return s[:limit]


def _tool_input_text(tool_input):
    if isinstance(tool_input, str):
        text = tool_input
    else:
        try:
            text = json.dumps(tool_input, ensure_ascii=False, indent=2)
        except (TypeError, ValueError):
            text = str(tool_input)
    if len(text) > TOOL_INPUT_MAX:
        text = text[:TOOL_INPUT_MAX] + TRUNC_MARK
    return text


def _command(tool_name, tool_input):
    if tool_name == "Bash" and isinstance(tool_input, dict) and isinstance(tool_input.get("command"), str):
        cmd = tool_input["command"]
        return cmd[:TOOL_INPUT_MAX] + (TRUNC_MARK if len(cmd) > TOOL_INPUT_MAX else "")
    return ""


def _row(conn, sql, args):
    r = conn.execute(sql, args).fetchone()
    return dict(r) if r is not None else None


def get(conn, rid, now=None):
    """id 로 한 행(dict) — `state` 는 지금 본 상태다(`pending` 인데 마감이 지났거나 맥박이 끊겼으면 `expired`,
    `_effective`). 없으면 None."""
    row = _row(conn, "SELECT * FROM perm_ask WHERE id=?", (int(rid),))
    return _effective(row, now)


def by_key(conn, key, now=None):
    """키로 한 행(dict, `get` 과 같은 꼴). 키 꼴이 아니거나 없으면 None."""
    if not isinstance(key, str) or re.fullmatch(_KEY, key) is None:
        return None
    return _effective(_row(conn, "SELECT * FROM perm_ask WHERE key_hash=?", (key_hash(key),)), now)


def _open_args(at, stale=SEEN_STALE_SEC):
    """`OPEN_SQL` 의 자리 값 — 지금(`now`)과, 이보다 앞선 맥박은 끊긴 것으로 치는 시각(`seen`)."""
    return {"now": _stamp(at), "seen": _stamp(at - datetime.timedelta(seconds=stale))}


def _is_open(row, args):
    """`OPEN_SQL` 의 파이썬 짝."""
    return (row["state"] == "pending" and row["expires_at"] > args["now"]
            and bool(row["can_answer"] or (row["seen_at"] or row["created_at"]) >= args["seen"]))


def _effective(row, now, stale=SEEN_STALE_SEC):
    """표의 행 → 지금 본 행. 열린 요청이 아닌 `pending` 은 `expired` 로 읽고, 마감 전인데 맥박이 끊긴 것이면 까닭
    `GONE_REASON` 을 붙인다(마감 지남은 까닭이 빈 글). 읽기만 한다."""
    if row is None or row["state"] != "pending":
        return row
    args = _open_args(now or _now(), stale)
    if not _is_open(row, args):
        row["state"] = "expired"
        if row["expires_at"] > args["now"]:
            row["reason"] = GONE_REASON
    return row


def is_gone(conn, rid, now=None):
    """폰 알림을 거둬도 되나(`retract`) — 행이 없거나, 닫혔거나, 마감이 지났거나, 권한 요청의 맥박이 `SEEN_GONE_SEC` 넘게
    끊겼다. 화면과 답하기의 문턱(`SEEN_STALE_SEC`)보다 길다 — 콘솔이 배포로 쉬는 동안 산 요청의 알림을 내리면 사람에게 남는
    것이 없다."""
    row = _effective(_row(conn, "SELECT * FROM perm_ask WHERE id=?", (int(rid),)), now, SEEN_GONE_SEC)
    return row is None or row["state"] != "pending"


def _auto_on(conn, tool_name, sid):
    """이 요청을 묻지 않고 승인하나 — 사람이 설정(`MODE_KEY`)을 `auto` 로 골랐고 사람 몫 도구(`HUMAN_TOOLS`)가 아니다.
    설계까지만 하라고 띄운 세션(권한 모드 `plan`)은 그 경계를 넘는 요청이라 묻는다. 도구 이름이 비었거나 설정을 못 읽으면 묻는다."""
    if not tool_name or tool_name in HUMAN_TOOLS:
        return False
    import defaults                 # 함수 안 — defaults 가 발사 상수를 끌고 온다
    try:
        if defaults.get(conn, MODE_KEY) != "auto":
            return False
        return (tracker.session_of_sid(conn, _text(sid, FIELD_MAX["session_id"])) or {}).get("perm_mode") != "plan"
    except Exception:  # noqa: BLE001
        return False


def open_request(conn, fields, *, now=None):
    """요청 한 건을 넣고 첫 알림을 낸다 → `(id, key, expires_at, notified)`. `fields` 는 훅 입력의 칸들(dict)이다.
    키는 이 반환값에만 실린다 — 표에는 해시만 들어간다. `fields["watch"]` 가 있는 권한 요청은 알림이 안 갔어도 열어 둔다. 질문
    카드와 옛 훅의 권한 요청(`watch` 없음)은 첫 알림이 폰에 안 갔으면(`notified` 거짓) 바로 `expired` 로 닫는다 — 훅은 기다리지 않고
    터미널 창으로 넘기고, 나중에 알림함에서 그 주소를 열어도 답이 허공으로 가지 않는다. 안 닫는 것은 둘이다: 이슈 카드(`issue_card` —
    이슈 패널이 답할 수 있다, 이슈 #2112 설계 5.6-2)와 조용시간에 막힌 옛 훅의 권한 요청(마감을 `quiet_deadline` 으로 늘리고, 돌려주는
    `expires_at` 도 그 마감이다). 자동 승인이 켜져 있으면(`_auto_on`) 행을 `allow` 로 넣고 알리기만 한다 — 열린 적이 없어 어느 화면도 세지
    않는다. `fields["can_answer"]` 가 정확히 참이고 도구가 `ASK_TOOL` 일 때만 질문 카드(`can_answer=1`)다."""
    at = now or _now()
    key = secrets.token_urlsafe(24)
    tool_name = _text(fields.get("tool_name"), FIELD_MAX["tool_name"])
    tool_input = fields.get("tool_input")
    auto = _auto_on(conn, tool_name, fields.get("session_id"))
    vals = {k: _text(fields.get(k), n) for k, n in FIELD_MAX.items()}
    can_answer = 1 if fields.get("can_answer") is True and tool_name == ASK_TOOL else 0
    watched = not can_answer and bool(fields.get("watch"))
    exp = at + datetime.timedelta(seconds=MAX_TTL_SEC if watched else TTL_SEC)
    cur = conn.execute(
        "INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, session_name, agent_type, cwd,"
        " tool_name, tool_input, command, state, can_answer, answered_at, answered_ua) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (key_hash(key), _stamp(at), _stamp(exp), vals["session_id"], vals["session_name"], vals["agent_type"],
         vals["cwd"], tool_name, _tool_input_text(tool_input), _command(tool_name, tool_input), "allow" if auto else "pending",
         can_answer, _stamp(at) if auto else None, AUTO_UA if auto else ""))
    conn.commit()
    rid = cur.lastrowid
    if auto:
        _later(_notify_auto, rid)
        return rid, key, _stamp(exp), False
    notified, gate = _notify_ask(conn, rid, key)
    if not (notified or watched) and issue_card(conn, _row(conn, "SELECT * FROM perm_ask WHERE id=?", (rid,))) is None:
        longer = quiet_deadline(conn, at) if gate == "quiet" and not can_answer else None
        if longer is not None:
            exp = longer
            conn.execute("UPDATE perm_ask SET expires_at=? WHERE id=? AND state='pending'", (_stamp(exp), rid))
        else:
            conn.execute("UPDATE perm_ask SET state='expired', answered_at=? WHERE id=? AND state='pending'",
                         (_stamp(at), rid))
        conn.commit()
    return rid, key, _stamp(exp), notified


def quiet_deadline(conn, at):
    """`at` 이 조용시간 안이면 늘린 마감(조용시간 끝 + `QUIET_GRACE_SEC`, `at + OLD_TTL_SEC` 상한), 밖이면 None. 조용시간은
    알림 설정(`notify.load_pref` 의 `quiet_from`·`quiet_to`)이고, 같은 값이면 조용시간이 없다(`notify.in_quiet`)."""
    try:
        pref = notify.load_pref(conn)
        start = notify._hm(pref.get("quiet_from"), notify._hm(notify.DEFAULTS["quiet_from"], 0))
        end = notify._hm(pref.get("quiet_to"), notify._hm(notify.DEFAULTS["quiet_to"], 0))
    except Exception:  # noqa: BLE001 — 설정을 못 읽으면 늘리지 않는다
        return None
    if not notify.in_quiet(at.hour * 60 + at.minute, start, end):
        return None
    stop = at.replace(hour=end // 60, minute=end % 60, second=0)
    if stop <= at:
        stop += datetime.timedelta(days=1)
    return min(stop + datetime.timedelta(seconds=QUIET_GRACE_SEC), at + datetime.timedelta(seconds=OLD_TTL_SEC))


def open_rows(conn, *, now=None):
    """답을 기다리는 권한 요청 행(질문 카드 빼고, 맥박 있는 것) — 오래된 것부터."""
    return [dict(r) for r in conn.execute(f"SELECT * FROM perm_ask WHERE can_answer=0 AND {OPEN_SQL} ORDER BY id",
                                          _open_args(now or _now()))]


def waiting(conn, *, now=None):
    """결정 화면 맨 위와 상태 표시줄이 보이는 열린 권한 요청(이슈 #20151) → `[{id, iid, scope, who, line, created, path}]`, 오래된 것부터. 수는
    `open_rows` 와 같다. `iid` 는 이슈 없는 세션이면 None, `path` 는 승인 화면(주소를 모르면 그 세션을 보는 자리)이다. `scope` 는 범위 키다
    (이슈 #20179 판 4) — 이슈가 있으면 그 이슈의 범위(`repos.scope_of`), 없으면 요청이 든 작업 폴더의 저장소(`repos.dir_scope`)."""
    rows = open_rows(conn, now=now)
    iids = [tracker.issue_of_sid(conn, r["session_id"] or "") for r in rows]
    scope = repos.scopes_of(conn, [i for i in iids if i])
    folder = repos.dir_scope_fn(conn) if not all(iids) else None
    return [{"id": int(r["id"]), "iid": iid, "scope": scope[iid] if iid else folder(r["cwd"] or ""), "who": _name_of(r),
             "line": one_line(r), "created": r["created_at"],
             "path": perm_path(conn, r["id"]) or session_path(conn, r)[0]} for r, iid in zip(rows, iids)]


def pending_sids(conn, *, now=None):
    """답을 기다리는 행이 하나라도 있는 세션 id 집합 — 권한 요청과 질문 카드(`can_answer=1`) 모두, 맥박과 상관없이 마감 전인 것.
    정리자(`batch._sweep_chat_inputs`, 이슈 #20544)가 쓴다: 질문 카드를 올린 세션은 훅이 카드를 기다리며 `blocked` 로 서 있는데,
    그 세션을 멈추면 늦게 온 답을 받을 쪽이 없다. 맥박이 끊긴 권한 요청도 마감까지 세션을 둔다 — 안 멈추는 쪽이 싸다.
    `open_rows` 는 질문 카드를 빼고 맥박도 보므로 이 용도에 못 쓴다. 세션 id 가 빈 행은 뺀다."""
    at = now or _now()
    return {r[0] for r in conn.execute("SELECT DISTINCT session_id FROM perm_ask WHERE state='pending' AND expires_at > ?"
                                       " AND session_id<>''", (_stamp(at),))}


def open_by_sid(conn, *, now=None):
    """세션 id → 그 세션의 열린 권한 요청 행(dict, `get` 과 같은 칸). 한 세션에 여럿이면 가장 오래 기다린 것이다 — 그것에
    답하면 다음 것이 그 자리에 온다. 세션 id 가 빈 행은 뺀다."""
    out = {}
    for row in open_rows(conn, now=now):
        if row["session_id"]:
            out.setdefault(row["session_id"], row)
    return out


def closed_at(conn, sids):
    """세션 id → 그 세션의 권한 요청이 마지막으로 닫힌 시각(답·자동 거절·그만 기다림). 닫힌 것이 없는 세션은 빠진다."""
    sids = [s for s in dict.fromkeys(sids) if s]
    if not sids:
        return {}
    marks = ",".join("?" * len(sids))
    return {r[0]: r[1] for r in conn.execute(
        f"SELECT session_id, MAX(answered_at) FROM perm_ask WHERE can_answer=0 AND state<>'pending' AND session_id IN ({marks})"
        " GROUP BY session_id HAVING MAX(answered_at) IS NOT NULL", sids)}


def one_line(row):
    """화면 행이 보일 명령 한 줄 — Bash 는 명령, 그 밖은 도구 이름과 입력 요지. 앞 `BODY_HEAD` 자이고 더 있으면 「…」가 붙는다."""
    cmd = row["command"]
    if not cmd:
        try:
            gist = transcript.tool_gist(row["tool_name"], json.loads(row["tool_input"] or "{}"))
        except (ValueError, TypeError, AttributeError):
            gist = ""
        cmd = f'{row["tool_name"] or "도구"} {gist}'
    text = " ".join(cmd.split())
    return text if len(text) <= BODY_HEAD else text[:BODY_HEAD].rstrip() + "…"


def recent_of(conn, sids, *, now=None, limit=5):
    """이 세션들의 요청 행(질문 카드 포함, `get` 과 같은 꼴 — 지금 본 상태) 새것부터 — 새 `limit` 건과 표에 아직 `pending` 인 것
    전부. 앞선 요청이 새 요청들에 밀려도 열려 있으면 빠지지 않는다."""
    sids = [s for s in sids if s]
    if not sids:
        return []
    marks = ",".join("?" * len(sids))
    at = now or _now()
    return [_effective(dict(r), at) for r in conn.execute(
        f"SELECT * FROM perm_ask WHERE session_id IN ({marks}) AND (state='pending' OR id IN"
        f" (SELECT id FROM perm_ask WHERE session_id IN ({marks}) ORDER BY id DESC LIMIT ?)) ORDER BY id DESC",
        (*sids, *sids, int(limit)))]


def recent_by(conn, sids, *, now=None, limit=5):
    """세션마다의 `recent_of` → `{sid: 행들}`. 요청이 없는 세션도 빈 목록으로 든다. SQL 은 하나다 — 산 세션 전부를 5초마다 보는
    상태 표시줄이 쓴다(이슈 #20676: 표에 세션 번호의 색인이 없어 세션마다 물으면 그때마다 표를 다 훑는다)."""
    out = {s: [] for s in sids if s}
    if out:
        at = now or _now()
        for r in conn.execute(
                "SELECT * FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY session_id ORDER BY id DESC) AS nth FROM perm_ask"
                f" WHERE session_id IN ({','.join('?' * len(out))})) WHERE state='pending' OR nth<=? ORDER BY id DESC", (*out, int(limit))):
            d = dict(r)
            del d["nth"]
            out[d["session_id"]].append(_effective(d, at))
    return out


def perm_path(conn, rid):
    """그 요청의 승인 화면 경로 `/perm/<키>`(콘솔 접두 없음) — 첫 알림이 원장(`notification.url`)에 실은 주소에서 읽는다. 키
    원문이 남은 자리가 거기뿐이다. 원장 행이 없거나 승인 화면 주소가 아니면(이슈 카드는 대화 면) 빈 글."""
    r = conn.execute("SELECT url FROM notification WHERE dedup=? ORDER BY id DESC LIMIT 1",
                     (f"perm_ask:{int(rid)}",)).fetchone()
    url = str(r["url"] or "") if r is not None else ""
    if url.startswith("//") or not url.startswith(("https://", "http://", "/")):
        return ""
    m = _PATH_END_RE.search(urllib.parse.urlsplit(url).path)
    return m.group(0) if m else ""


def _closed_why(state, reason, card):
    """답을 못 받는 행의 실패 사유."""
    if state in DECISIONS:
        return "answered"
    if card and state == "expired" and reason == TERMINAL_REASON:
        return "terminal"
    return "expired"


def _owner_or_why(conn, row, at):
    """답할 행의 주인 구동기를 적기 **앞**에서 묻는다 → `(구동기 또는 None, 거절 사유)`. 못 물었으면 Claude 로 접지 않고
    거절한다 — 답을 안 적었으므로 열린 행은 열린 채다(`undelivered`, 표지 `UNSENT` 만 단다. 아니면 닫힌 사유). 아무도 제 것이라 하지 않아도
    발사 원장에 구동기가 적혀 있으면 그 구동기다 — 못 실었으면 `driver.get` 이 거절한다."""
    try:
        d = driver.owner(row["session_id"])
        if d is None:
            name = tracker.driver_of_bg(conn, str(row["session_id"] or "")[:8])
            d = driver.get(name) if name else None
        return d, ""
    except Exception as e:  # noqa: BLE001
        print(f"[permask] 세션 주인을 못 물어 답을 적지 않았다(요청 {row['id']}): {e}", file=sys.stderr, flush=True)
        now = _effective(dict(row), at)
        if now["state"] == "pending":
            conn.execute("UPDATE perm_ask SET late_why=? WHERE id=? AND state='pending'", (UNSENT, row["id"]))
            conn.commit()
            return None, "undelivered"
        return None, _closed_why(now["state"], now["reason"], now["can_answer"])


def _deliver(conn, d, row, decision, reason, answers, at):
    """방금 적은 답을 그 세션의 구동기 `d` 에 전한다 → `answer` 꼴 `(바꿨나, 사유)`. `d` 가 None 이면(Claude) 훅이 표를 읽어 간다.
    못 전하면 그 답(`answered_at` 이 `at`)만 거둔다 — 전하는 동안 닫히지 않았으면 `pending`(사람이 다시 누를 수 있다, 표지 `UNSENT`),
    닫혔으면 그 까닭의 `expired`(마감이면 까닭이 빈 글)다. 마감이 그사이 왔으면 `expire` 가 답이 있다고 보고 알리지 않았으므로 여기서
    알린다."""
    if d is None:
        return True, ""
    try:
        d.answer(row["session_id"], row["id"], decision, reason, answers)
    except Exception as e:  # noqa: BLE001 — 못 전한 답을 답한 것으로 남기지 않는다
        print(f"[permask] 권한 답을 세션에 못 전했다(요청 {row['id']}): {e}", file=sys.stderr, flush=True)
        back = conn.execute(
            "UPDATE perm_ask SET state=CASE WHEN late_why=:mark THEN 'pending' ELSE 'expired' END,"
            " reason=CASE WHEN late_why IN (:mark, :due) THEN '' ELSE late_why END,"
            " answered_at=CASE WHEN late_why=:mark THEN NULL ELSE answered_at END,"
            " answers='', answered_ua='', late_why=CASE WHEN late_why=:mark THEN :unsent ELSE '' END"
            " WHERE id=:id AND answered_at=:at RETURNING state, reason",
            {"mark": DELIVERING, "due": DEADLINE_CAME, "unsent": UNSENT, "id": row["id"], "at": at}).fetchall()
        conn.commit()
        left = _row(conn, "SELECT * FROM perm_ask WHERE id=?", (row["id"],))
        if back and back[0]["state"] == "expired" and not back[0]["reason"]:       # 까닭이 빈 닫힘은 마감뿐이다
            _tell_expired(conn, left)
        if left["state"] == "pending":
            return False, "undelivered"
        return False, _closed_why(left["state"], left["reason"], left["can_answer"])
    # 전했다 — 임시 표지를 지운다. 전하는 사이 닫힌 권한 요청의 까닭은 Claude 몫처럼 남긴다(카드는 `late_why` 가 없다).
    conn.execute("UPDATE perm_ask SET late_why='' WHERE id=? AND answered_at=? AND (late_why IN (?,?) OR can_answer=1)",
                 (row["id"], at, DELIVERING, DEADLINE_CAME))
    conn.commit()
    return True, ""


def answer(conn, key, decision, reason="", ua="", *, now=None):
    """키로 답한다 → `(바꿨나, 사유)`. 사유는 성공이면 빈 글, 실패면 `missing`(없는 키)·`answered`(이미 답함)·
    `expired`(닫혔거나 마감이 지났거나 맥박이 끊겼다 — 구동기에 전하는 사이 닫힌 것도)·`bad`(결정이 allow·deny 가 아님)·
    `undelivered`(구동기의 세션에 못 전해 행이 `pending` 이다, `_deliver`). 바꾸는 것은 한 문장 UPDATE 하나다. 질문 카드 행(`can_answer=1`)은 이 길로 바뀌지 않는다 — 카드 답은 `answer_card` 하나다(설계 5.6-7)."""
    if decision not in DECISIONS:
        return False, "bad"
    if not isinstance(key, str) or re.fullmatch(_KEY, key) is None:
        return False, "missing"
    at = now or _now()
    why = (reason or "").strip()[:REASON_MAX] if decision == "deny" else ""
    h = key_hash(key)
    target = _row(conn, "SELECT * FROM perm_ask WHERE key_hash=?", (h,))
    d = None
    if target is not None and not target["can_answer"]:
        d, refused = _owner_or_why(conn, target, at)
        if refused:
            return False, refused
    cur = conn.execute(
        "UPDATE perm_ask SET state=:state, reason=:why, answered_at=:now, answered_ua=:ua, late_why=:mark"
        f" WHERE key_hash=:key AND can_answer=0 AND {OPEN_SQL}",
        {"state": decision, "why": why, "ua": _text(ua, UA_MAX), "mark": DELIVERING if d else "", "key": h,
         **_open_args(at)})
    conn.commit()
    if cur.rowcount == 1:
        return _deliver(conn, d, target, decision, why, None, _stamp(at))
    row = _row(conn, "SELECT state, reason FROM perm_ask WHERE key_hash=?", (h,))
    if row is None:
        return False, "missing"
    return False, _closed_why(row["state"], row["reason"], False)


def expire(conn, rid, *, now=None):
    """마감에 기다리는 쪽(훅, 구동기)이 부른다 — `pending` 이면 `expired` 로 바꾸고 두 번째 알림을 낸다. 이미 답이 있으면 그 답을 그대로
    둔다(마감 직전에 들어온 답이 이긴다). 그 답이 구동기에 가는 중이면 마감이 왔다고 적어 둔다 — 못 전하면 `expired` 가 된다
    (`_deliver`). → `(state, reason)`, 없는 id 면 None."""
    at = _stamp(now or _now())
    cur = conn.execute("UPDATE perm_ask SET state='expired', answered_at=?, late_why='' WHERE id=? AND state='pending'",
                       (at, int(rid)))
    conn.commit()
    row = _row(conn, "SELECT * FROM perm_ask WHERE id=?", (int(rid),))
    if row is None:
        return None
    if cur.rowcount == 1:
        _tell_expired(conn, row)
    elif row["late_why"] == DELIVERING:
        conn.execute("UPDATE perm_ask SET late_why=? WHERE id=? AND late_why=?", (DEADLINE_CAME, int(rid), DELIVERING))
        conn.commit()
    return row["state"], row["reason"]


def _tell_expired(conn, row):
    iid = issue_card(conn, row)
    if iid is None:
        _notify_expired(conn, row)
    else:
        _notify_card_expired(conn, row, iid)


def sweep_unsent(conn, *, now=None):
    """사람 답을 못 전한 채(`UNSENT`) 마감이 지났거나 기다리는 쪽의 맥박이 끊긴 요청을 닫고 알린다 → 닫은 요청 번호들. 구동기가 죽었거나
    빠졌으면 `expire` 를 부를 쪽이 없어 여기 말고는 알릴 자리가 없다. 닫는 것이 `expire` 라 알림은 요청마다 한 번이다. 맥박의 문턱은
    폰 알림을 거두는 것과 같다(`SEEN_GONE_SEC`)."""
    at, out = now or _now(), []
    for row in conn.execute("SELECT * FROM perm_ask WHERE state='pending' AND late_why=?", (UNSENT,)).fetchall():
        if _effective(dict(row), at, SEEN_GONE_SEC)["state"] != "pending":
            expire(conn, row["id"], now=at)
            out.append(row["id"])
    return out


# ── 질문 카드(이슈 #2112 설계 5.6) ─────────────────────────────────────────────

def issue_card(conn, row):
    """이슈 패널이 답할 수 있는 질문 카드인가 → 그 이슈 번호, 아니면 None. 답을 받는 카드(`can_answer`)이고 도구가
    `ASK_TOOL` 이며 세션이 관제소 이슈에 붙어 있어야 한다."""
    if not row or not row.get("can_answer") or row.get("tool_name") != ASK_TOOL:
        return None
    return tracker.issue_of_sid(conn, row.get("session_id") or "")


def answer_card(conn, rid, answers, *, ua="panel", now=None):
    """패널이 카드에 답한다 → `(바꿨나, 사유)`. 한 문장 UPDATE(`state='pending' AND can_answer=1 AND expires_at > 지금`)라
    먼저 답한 쪽이 이긴다. 실패 사유: `answered`(이미 답함) · `terminal`(터미널에서 먼저 답함) · `expired`(그 밖 만료·마감
    지남) · `missing`(없는 id, 또는 답을 받는 카드가 아닌 행) · `undelivered`(`_deliver` — 전하는 사이 닫혔으면 `terminal`·
    `expired`). `answers` 는 dict 이고 JSON 글로 싣는다."""
    clock = now or _now()
    at = _stamp(clock)
    target = _row(conn, "SELECT * FROM perm_ask WHERE id=?", (int(rid),))
    d = None
    if target is not None and target["can_answer"]:
        d, refused = _owner_or_why(conn, target, clock)
        if refused:
            return False, refused
    cur = conn.execute(
        "UPDATE perm_ask SET state='allow', answers=?, answered_at=?, answered_ua=?, late_why=?"
        " WHERE id=? AND state='pending' AND can_answer=1 AND expires_at > ?",
        (json.dumps(answers, ensure_ascii=False), at, _text(ua, UA_MAX), DELIVERING if d else "", int(rid), at))
    conn.commit()
    if cur.rowcount == 1:
        return _deliver(conn, d, target, "allow", "", answers, at)
    row = _row(conn, "SELECT state, reason, can_answer FROM perm_ask WHERE id=?", (int(rid),))
    if row is None or not row["can_answer"]:
        return False, "missing"
    return False, _closed_why(row["state"], row["reason"], True)


def close_terminal(conn, rid, why="answered", *, now=None):
    """훅이 그 도구 호출이 이미 끝난 것을 보고 닫는다 — `pending` 이면 `expired` + 사유(`CLOSE_REASONS`, 모르는 `why` 는 터미널
    답). 알림은 없다. 이미 답이 있으면 그 답과 거절 사유를 둔다. 다만 권한 요청이면 칸 `late_why` 에 까닭을 적는다 — 승인이든
    거절이든 닿기 전에 끝나 쓰이지 않았다(화면이 `closed_text` 로 말한다). 훅은 제가 세션에 낸 답에는 이 길을 부르지 않는다. → 지금 `(state, reason)`, 없는 id 면 None."""
    reason = CLOSE_REASONS.get(why, TERMINAL_REASON) if isinstance(why, str) else TERMINAL_REASON
    conn.execute("UPDATE perm_ask SET state='expired', reason=?, answered_at=?, late_why='' WHERE id=? AND state='pending'",
                 (reason, _stamp(now or _now()), int(rid)))
    conn.execute("UPDATE perm_ask SET late_why=? WHERE id=? AND state IN ('allow','deny')"
                 " AND ((can_answer=0 AND late_why='') OR late_why IN (?,?))",       # 뒤는 구동기에 전하는 중인 답
                 (reason, int(rid), DELIVERING, DEADLINE_CAME))
    conn.commit()
    row = _row(conn, "SELECT state, reason FROM perm_ask WHERE id=?", (int(rid),))
    return None if row is None else (row["state"], row["reason"])


def open_card(conn, sid, questions, *, now=None):
    """이 세션의 답을 받는 카드 행 가운데 도구 입력의 `questions` 가 `questions` 와 같은 가장 새 행(`get` 과 같은 꼴 —
    상태는 가리지 않고 지금 본 상태다). PermissionRequest 입력엔 호출 id 가 없어 질문 글로 맞춘다. 도구 입력을 JSON 으로
    못 풀면(잘린 입력 등) 그 행은 건너뛴다. 없으면 None."""
    for r in conn.execute("SELECT * FROM perm_ask WHERE session_id=? AND tool_name=? AND can_answer=1"
                          " ORDER BY id DESC", (sid, ASK_TOOL)):
        row = dict(r)
        try:
            ti = json.loads(row["tool_input"])
        except ValueError:
            continue
        if isinstance(ti, dict) and ti.get("questions") == questions:
            return _effective(row, now)
    return None


def card_of(conn, sid, rows, *, now=None):
    """기록의 질문 카드와 그 카드의 답을 받는 행 → `(도구, 행 | None)`, 답할 카드가 없으면 None. 카드 행 찾기의 한 규칙이다(설계
    5.6-3·5.6-6, 계획 F8) — 패널 조작(`sessionacts`)과 붙박이 그리기가 같이 쓴다.
    - 도구: 마지막 턴(`transcript.turns`, 꼬리 턴 포함)의 마지막 도구 항목이 `ASK_TOOL` 이면 그 항목(`{id, name, input, ts,
      end_ts, result, …}`). 새 턴이 열리면 카드가 아니다.
    - 행: `open_card`(질문 글이 같은 가장 새 행, 지금 본 상태) 가운데 그 도구 시각(초 단위)에 또는 뒤에 만든 것 — 같은 물음을
      다시 물은 새 카드에 옛 행을 붙이지 않는다(훅이 새 행을 만들기 전 틈). 행은 호출 id 를 모르므로 질문 글과 차례로 맞춘다.
    - 닫힌 카드(도구에 결과가 있거나 그 턴이 Esc 로 끝남)는 행이 `expired`(마감 deny 뒤 — 답을 새 글로)·`allow`(먼저 답함)일
      때만 카드다. 터미널에서 답했거나 끊긴 카드에 훅 행이 없거나 아직 `pending` 이면 None — 아무도 기다리지 않는 카드에 답하거나
      (읽을 훅이 없는 allow) 그 때문에 세션을 끄지 않는다(Task 7 리뷰 I1). `expired` 행이라도 도구 결과가 마감 deny
      (`is_error`)가 아니라 답이면 카드가 아니다 — 마감 순간 터미널에서 답했고 세션은 그 답으로 이었다(합격 측정 D2).
    - Esc 로 끝난 카드는 행이 `allow` 일 때만 카드다(R8) — 훅은 Esc 뒤에도 살아 마감에 행을 `expired` 로 닫으므로, `expired` 를
      받으면 사람이 터미널에서 넘긴 카드가 시계만으로 되살아나 새 글을 보낸다. 붙박이 그리기(`sessionchat._late_card`)도 이 규칙
      하나를 쓴다."""
    tns = transcript.turns(rows or [])
    tool = next((e for e in reversed(tns[-1]["entries"]) if e["t"] == "tool"), None) if tns else None
    if tool is None or tool["name"] != ASK_TOOL:
        return None
    inp = tool.get("input")
    qs = inp.get("questions") if isinstance(inp, dict) else None
    row = open_card(conn, sid, qs, now=now) if isinstance(qs, list) and qs else None     # 물음 없는 입력끼리 맞추지 않는다
    if row is not None:
        te = transcript._epoch(tool.get("ts"))
        ce = transcript._local_epoch(row.get("created_at"))
        if te is not None and ce is not None and ce < int(te):
            row = None
    esc = (tns[-1]["end"] or {}).get("why") == "interrupt"
    closed = bool(tool.get("end_ts")) or esc
    if closed and (row is None or row["state"] not in (("allow",) if esc else ("expired", "allow"))):
        return None
    if closed and not esc and row["state"] == "expired" and not tool.get("error"):
        return None                    # 마감 순간 터미널 답(합격 측정 D2) — 결과가 마감 deny(`is_error`)가 아니라 답이다
    return tool, row


WAIT_DAYS = 3                       # `card_waits` 가 보는 카드 행의 나이 상한 — 그보다 묵은 세션 카드는 세지 않는다


def card_waits(conn, *, live=None, now=None, days=WAIT_DAYS):
    """사람 답을 기다리는 질문 카드 목록(이슈 #2391, `/decisions` 머리 줄) → `[{iid, rid, sid, question, late, path}]`
    (카드 만든 차례 새것부터). 세션마다 가장 새 카드 행 하나만 본다. 남는 것:
    - 행이 아직 답이 없다 — `allow`·`deny`, 터미널 닫힘(`TERMINAL_REASON`), 늦은 답이 잡은 행(`panel-msg`)은 뺀다.
    - 관제소 이슈에 붙은 카드다(`issue_card`).
    - 세션 기록이 아직 그 카드를 기다린다(`transcript.card_tool` — 열린 카드이거나 마감으로 닫힌 뒤 사람 글이 안 왔다)이고
      그 카드의 물음이 행의 물음과 같다.
    - `live`(산 세션 sid 집합)를 주면 그 안의 세션만 — 꺼진 세션의 카드는 아무도 기다리지 않는다. None 은 가리지 않는다.
    `late` 는 마감이 지났나(`_effective` 가 본 `expired`), `path` 는 그 회차 대화 면 경로(`_talk_path`)다."""
    at = now or _now()
    cut = _stamp(at - datetime.timedelta(days=days))
    seen, out = set(), []
    for r in conn.execute("SELECT * FROM perm_ask WHERE tool_name=? AND can_answer=1 AND created_at>=?"
                          " ORDER BY id DESC", (ASK_TOOL, cut)):
        row = _effective(dict(r), at)
        sid = row.get("session_id") or ""
        if not sid or sid in seen:
            continue
        seen.add(sid)
        if live is not None and sid not in live:
            continue
        if row["state"] in DECISIONS or row["reason"] == TERMINAL_REASON or row["answered_ua"] == "panel-msg":
            continue
        iid = issue_card(conn, row)
        if iid is None:
            continue
        path = transcript.path_for(sid)
        rows = transcript.tail_rows(path) if path else []
        t = transcript.card_tool(rows)
        try:
            qs = json.loads(row["tool_input"]).get("questions")
        except (ValueError, AttributeError):
            qs = None
        if not t or not qs or (t[1] or {}).get("questions") != qs:
            continue
        out.append({"iid": iid, "rid": row["id"], "sid": sid, "question": transcript.card_question(rows),
                    "late": row["state"] == "expired", "path": _talk_path(conn, iid, row)})
    return out


def claim_late(conn, rid, answers, *, now=None):
    """마감 지난 카드의 답을 새 글로 보낼 자리를 잡는다 → 잡았나(bool). 한 문장 UPDATE(`expired` 이거나 마감 지난 `pending` — 훅이
    아직 `/expire` 를 안 쳤다 — 이고 `answers=''`, 터미널 닫힘 사유 제외)라 두 번 누름·두 패널 가운데 하나만 보낸다(Task 7 R6). 훅은 `allow` 가 아닌 행의 `answers` 를 읽지
    않는다(`perm-ask.py` `_answer_of`). `answered_at` 은 이 답 시각이 된다 — 진 쪽이 「먼저 답했다(시각)」를 받는다."""
    at = _stamp(now or _now())
    cur = conn.execute(
        "UPDATE perm_ask SET answers=?, answered_at=?, answered_ua='panel-msg'"
        " WHERE id=? AND can_answer=1 AND answers='' AND reason<>?"
        " AND (state='expired' OR (state='pending' AND expires_at <= ?))",
        (json.dumps(answers, ensure_ascii=False), at, int(rid), TERMINAL_REASON, at))
    conn.commit()
    return cur.rowcount == 1


def unclaim_late(conn, rid, answered_at):
    """`claim_late` 를 되돌린다 — 새 글을 못 보냈고 행도 안 남겼을 때(다시 누를 수 있게). `answered_at` 은 잡기 전 값."""
    conn.execute("UPDATE perm_ask SET answers='', answered_at=?, answered_ua='' WHERE id=? AND answered_ua='panel-msg'",
                 (answered_at, int(rid)))
    conn.commit()


# ── 알림 ────────────────────────────────────────────────────────────────────

def page_url(key):
    """알림이 여는 공개 주소 — 관제소 주소(`config.OPS_SVC_BASE`) + `/perm/<키>`. 공유 토큰은 싣지 않는다."""
    return config.console_url(config.OPS_SVC_BASE, f"/perm/{key}")


def _name_of(row):
    return row.get("session_name") or (row.get("session_id") or "")[:8] or "세션"


def _about_of(row):
    """꼴 하나의 `about` — 세션 이름. 이름이 없으면 「세션」(8자리 id 는 사람 말이 아니라 폰 제목에 싣지 않는다)."""
    return row.get("session_name") or "세션"


def _line(row):
    """알림 본문 한 줄 — 명령 앞 `BODY_HEAD` 자, Bash 가 아니면 도구 이름."""
    cmd = row["command"]
    return " ".join(cmd.split())[:BODY_HEAD] if cmd else (row["tool_name"] or "도구")


def _talk_path(conn, iid, row):
    """이슈 대화 면 경로(이슈 #2245). 카드 행의 세션이 붙은 세션 행(`tracker.session_of_sid` — `issue_card` 가 이슈를
    고른 그 행)을 찾으면 그 회차 자리(`#s-<sid8>`)로 간다. sid8 은 대화 면 실의 열쇠와 같다(bg, 없으면 claude sid 앞
    8자 — `talkflow.threads`). quote 해 속성·주소에 그대로 싣는다."""
    s = tracker.session_of_sid(conn, (row or {}).get("session_id") or "") or {}
    sid8 = (s.get("bg_id") or "")[:8] or (s.get("claude_sid") or "")[:8]
    return f"/issues/{int(iid)}/talk" + (f"#s-{urllib.parse.quote(sid8, safe='')}" if sid8 else "")


def session_path(conn, row):
    """그 세션을 보는 자리 → `(경로, 링크 이름)`. 관제소 이슈에 붙었으면 이슈 대화 면의 그 회차, 아니면 세션 목록의 그 세션,
    세션 id 도 없으면 세션 목록."""
    sid = row.get("session_id") or ""
    iid = tracker.issue_of_sid(conn, sid)
    if iid is not None:
        return _talk_path(conn, iid, row), f"이슈 #{iid} 대화로"
    return "/sessions" + (f"?s={urllib.parse.quote(sid[:8], safe='')}" if sid else ""), "세션 목록으로"


def issue_talk_url(conn, iid, row):
    """이슈 대화 면 공개 주소(이슈 #2112·#2245) — 이슈 카드 알림이 연다."""
    return config.console_url(config.OPS_SVC_BASE, _talk_path(conn, iid, row))


def _notify_ask(conn, rid, key):
    """첫 알림 → `(폰에 보냈나, 게이트)`. 조용시간·음소거·발송 실패·예외는 거짓이고, 게이트는 원장 사유(`quiet` 등, 예외면 `error`)다.
    이슈 카드는 이슈 대화 면을 연다(설계 5.6-7)."""
    row = _row(conn, "SELECT * FROM perm_ask WHERE id=?", (rid,))
    try:
        iid = issue_card(conn, row)
        if iid is None:
            url, title = page_url(key), f"권한 요청: {_name_of(row)}"
        else:
            url, title = issue_talk_url(conn, iid, row), f"질문 카드: {_name_of(row)}"
        sent, gate = notify.emit_detail(
            "perm_ask", title, body=_line(row), url=url, prio=4, burst=False, issue_id=iid,
            about="" if iid is not None else f"권한 요청: {_about_of(row)}",   # 이슈 카드면 `#N <이슈 제목>` 을 손질이 짓는다
            gist=_line(row) if iid is None else f"질문 카드: {_about_of(row)} — {_line(row)}",
            dedup=f"perm_ask:{rid}", actions=[{"action": "view", "label": "열기", "url": url}], conn=conn)
    except Exception:  # noqa: BLE001 — 알림을 못 냈으면 폰에는 안 간 것이다
        return False, "error"
    return bool(sent), gate or ""


def _later(fn, *args):
    """응답을 막지 않고 부른다 — 시험이 바로 부르는 것으로 갈아 끼운다."""
    threading.Thread(target=fn, args=args, name="perm-auto", daemon=True).start()


def _notify_auto(rid):
    """자동으로 승인했다는 알림. 할 일이 아니라 소식이다(종류 `perm_auto`, 무음). 누르면 그 세션을 보는 자리다. 명령은 제목에 싣는다 — 알림함은
    같은 제목을 한 줄로 접고 웹 푸시의 소식 카드는 제목만 보인다. 요청 응답 뒤에 제 연결로 낸다: 발송이 늦어 훅의 시한(10초)을 넘기면 폰은
    승인했다는데 세션은 터미널에서 선다."""
    try:
        conn = tracker.connect()
        try:
            row = _row(conn, "SELECT * FROM perm_ask WHERE id=?", (rid,))
            url = config.console_url(config.OPS_SVC_BASE, session_path(conn, row)[0])
            notify.emit_detail(
                "perm_auto", f"권한 자동 승인: {one_line(row)}", body=_name_of(row), url=url, prio=2, burst=False,
                issue_id=tracker.issue_of_sid(conn, row["session_id"] or ""), dedup=f"perm_auto:{rid}", conn=conn)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 알림 실패가 승인을 되돌리지 않는다. 요청 행은 남는다
        print(f"[permask] 자동 승인 {rid} 알림을 못 냈다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def notify_again(conn, row, *, first=False, now=None):
    """답이 없는 권한 요청을 알린다(`first` 면 폰에 처음 닿는 알림이라 첫 알림의 dedup 을 쓴다 — 30분 뒤 다시 알림이 남는다) → `(폰에 보냈나, 게이트)`. 언제 낼지는 `tick.check_perm_asks` 가 정한다. 주소는 승인
    화면이고, 원장에서 그 주소를 못 찾으면 그 세션을 보는 자리다."""
    at = now or _now()
    url = config.console_url(config.OPS_SVC_BASE, perm_path(conn, row["id"]) or session_path(conn, row)[0])
    return notify.emit_detail(
        "perm_ask", f"권한 요청 — {_waited(row, at)}째 답 없음: {_name_of(row)}", body=_line(row), url=url, prio=AGAIN_PRIO,
        burst=False, dedup=f"perm_ask{'' if first else '_again'}:{row['id']}", dedup_sent_only=True,
        about=f"권한 요청 — {_waited(row, at)}째 답 없음: {_about_of(row)}", gist=_line(row),
        actions=[{"action": "view", "label": "열기", "url": url}], now=at.isoformat(timespec="seconds"), conn=conn)


def _notify_expired(conn, row):
    """마감 알림 — 훅이 더 듣지 않아 이제 터미널에서만 답한다. 터미널에서 못 붙는 구동기의 세션은 「이 화면에서 답한다」다.
    그 세션을 보는 자리를 연다."""
    id8 = (row.get("session_id") or "")[:8]
    if driver.shows(row.get("session_id") or "", "attach", True, conn):
        gist = "이제 터미널에서만 답한다"
        body = gist + (f" — claude attach {id8}" if id8 else "")
    else:
        gist = body = "이 화면에서 답한다"
    notify.emit_detail("perm_ask", f"권한 요청 마감 지남: {_name_of(row)}", body=body,
                       url=config.console_url(config.OPS_SVC_BASE, session_path(conn, row)[0]), prio=4, burst=False,
                       about=f"권한 요청 마감 지남: {_about_of(row)}", gist=gist,
                       dedup=f"perm_ask_expired:{row['id']}", conn=conn)


def _notify_card_expired(conn, row, iid):
    """이슈 카드의 마감 알림 — 터미널로 넘기지 않는다. 훅이 세션에 「턴을 끝내고 답을 기다려라」를 내므로 사람은 이슈
    화면에서 답을 보내면 된다(설계 5.6-2)."""
    notify.emit_detail("perm_ask", "질문 카드 30분 — 세션이 답을 기다리며 턴을 끝냈다",
                       body="이슈 화면에서 답을 보내면 이어 간다", url=issue_talk_url(conn, iid, row),
                       prio=4, burst=False, issue_id=iid, dedup=f"perm_ask_expired:{row['id']}", conn=conn,
                       about="", gist="질문 카드 30분 — 세션이 답을 기다리며 턴을 끝냈다")


# ── 콘솔 API(헤더 토큰은 콘솔이 쟀다) ─────────────────────────────────────────

def api_create(conn, raw):
    """`POST /api/perm` 본문(JSON 바이트) → `(code, obj)`. obj 는 `{"id","key","expires_at","ttl_sec","notified","wait"}`
    — `wait` 는 훅이 답을 읽으러 올까다: 열려 있거나 이미 승인됐다(`open_request`). 거짓이면 요청은 이미 닫혔고 훅은 바로 터미널 창으로 넘긴다.
    `ttl_sec` 는 만든 때부터 마감까지 초다(`watch` 를 실은 권한 요청 `MAX_TTL_SEC`, 그 밖 `TTL_SEC` 나 늘린 마감)."""
    try:
        data = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except (ValueError, UnicodeDecodeError):
        return 400, {"error": "본문이 JSON 이 아니다"}
    if not isinstance(data, dict):
        return 400, {"error": "본문은 JSON 객체다"}
    at = _now()
    rid, key, exp, notified = open_request(conn, data, now=at)
    row = get(conn, rid, now=at)
    wait = row is not None and row["state"] in ("pending", "allow")      # 자동 승인도 훅이 그 답을 읽어 간다
    ttl = int((datetime.datetime.strptime(exp, STAMP) - at).total_seconds())
    return 200, {"id": rid, "key": key, "expires_at": exp, "ttl_sec": ttl, "notified": notified, "wait": wait}


def _answers_of(row):
    try:
        got = json.loads(row.get("answers") or "{}")
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def _beat(conn, row, at):
    """이 요청을 기다리는 훅이 지금 물었다 — 맥박이 `SEEN_WRITE_SEC` 넘게 낡았으면 적는다. 마감 전 `pending` 권한 요청만이라
    닫힌 행이 되살아나지 않는다. 못 적어도(DB 잠김) 답 읽기는 막지 않는다. 쓸 일이 없으면 쓰기 잠금도 안 잡는다(3초마다 온다)."""
    edge = _stamp(at - datetime.timedelta(seconds=SEEN_WRITE_SEC))
    if row["can_answer"] or row["state"] != "pending" or (row["seen_at"] or row["created_at"]) >= edge:
        return
    try:
        conn.execute("UPDATE perm_ask SET seen_at=:now WHERE id=:id AND can_answer=0 AND state='pending'"
                     " AND expires_at > :now", {"now": _stamp(at), "id": row["id"]})
        conn.commit()
    except sqlite3.OperationalError:
        conn.rollback()


def api_state(conn, rid):
    """`GET /api/perm/<id>` → `{"state","reason","answers"}` — `answers` 는 패널이 카드에 낸 답(dict, 없으면 `{}`). 묻는 쪽은
    그 요청을 기다리는 훅 하나다. 그래서 맥박을 먼저 적고 판정한다 — 콘솔이 쉬는 동안 낡은 맥박으로 판정하면 돌아온 훅이
    「닫혔다」를 듣는다."""
    at = _now()
    row = _row(conn, "SELECT * FROM perm_ask WHERE id=?", (int(rid),))
    if row is None:
        return 404, {"error": "없는 요청"}
    _beat(conn, row, at)
    row = _row(conn, "SELECT * FROM perm_ask WHERE id=?", (int(rid),))
    row["seen_at"] = _stamp(at)
    row = _effective(row, at)
    return 200, {"state": row["state"], "reason": row["reason"], "answers": _answers_of(row)}


def api_expire(conn, rid):
    got = expire(conn, rid)
    if got is None:
        return 404, {"error": "없는 요청"}
    return 200, {"state": got[0], "reason": got[1]}


def api_terminal(conn, rid, raw=b""):
    """`POST /api/perm/<id>/terminal` → `(code, obj)`. 훅이 그 호출이 이미 끝난 것을 보고 부른다(`close_terminal`, 알림 없음).
    본문은 JSON `{"why": "answered"|"denied"|"gone"}` 이고, 빈 본문(질문 카드·옛 훅)과 못 읽는 본문은 터미널 답이다."""
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        data = {}
    got = close_terminal(conn, rid, data.get("why", "answered") if isinstance(data, dict) else "answered")
    if got is None:
        return 404, {"error": "없는 요청"}
    return 200, {"state": got[0], "reason": got[1]}


# ── 화면(토큰 없는 단독 HTML) ─────────────────────────────────────────────────

# 응답 헤더 — 키가 든 주소가 캐시·다른 출처 Referer 로 새지 않게 한다(`same-origin` — 사외 길에서는 서버의 문지기가 같은 출처 Referer 로 접두를 대조해야 해서 `no-referrer` 가 아니다). 스크립트는 「보던 화면으로」 단추(`ui.NOTEBACK_JS`) 한 벌만 해시로 연다.
# `frame-ancestors 'self'` 는 관제소 알림 판(`web/noteover.js`)이 이 화면을 덮어 띄우는 자리다(이슈 #20043).
_SCRIPT_HASH = base64.b64encode(hashlib.sha256(ui.NOTEBACK_JS.encode()).digest()).decode()
PAGE_HEADERS = (("Cache-Control", "no-store"), ("Referrer-Policy", "same-origin"),
                ("X-Content-Type-Options", "nosniff"),
                ("Content-Security-Policy", f"default-src 'none'; script-src 'sha256-{_SCRIPT_HASH}'; style-src 'unsafe-inline'; form-action 'self';"
                                            " base-uri 'none'; frame-ancestors 'self'"))

STATE_WORD = {"allow": "승인함", "deny": "거절함", "expired": "만료됨", "pending": "답 기다림"}
_ANSWER_WORD = {"allow": "승인", "deny": "거절"}
_LATE_NOTE = {DENIED_REASON: "{0}이 닿기 전에 Claude Code 가 이미 거절했다. 이 {0}은 쓰이지 않았고 명령은 돌지 않았다.",
              TERMINAL_REASON: "{0}이 닿기 전에 터미널에서 이미 답했다. 이 {0}은 쓰이지 않았다.",
              GONE_REASON: "{0}이 닿기 전에 세션이 이 요청을 그만 기다렸다. 이 {0}은 쓰이지 않았다."}
_CLOSED_NOTE = {DENIED_REASON: "사람 답이 제때 없어 Claude Code 가 거절했다. 명령은 돌지 않았고, 지금은 승인을 받지 않는다.",
                GONE_REASON: "이 요청을 듣는 세션이 없어 지금은 답을 받지 않는다."}


def closed_text(row):
    """닫힌 요청을 사람에게 말하는 글 → `(낱말, 설명)`. `row` 는 지금 본 상태의 행(`get`·`by_key`)이고 설명은 없으면 빈 글이다.
    답한 행에 `late_why` 가 적혀 있으면 그 답이 늦은 것이다(`close_terminal`)."""
    state, reason = row["state"], row.get("reason") or ""
    if state in DECISIONS and row.get("late_why") in _LATE_NOTE:
        word = _ANSWER_WORD[state]
        return f"{word}이 늦었다", _LATE_NOTE[row["late_why"]].format(word)
    if state == "allow" and row.get("answered_ua") == AUTO_UA:
        return "자동으로 승인함", "설정이 「자동으로 승인하고 알림만」이라 묻지 않고 승인했다."
    if state == "expired" and reason in (TERMINAL_REASON, DENIED_REASON, GONE_REASON):
        return reason, _CLOSED_NOTE.get(reason, "")
    if state == "expired" and not row.get("can_answer"):
        return "마감 지남", "이제 터미널에서만 답한다."
    return STATE_WORD.get(state, state), ""

_CSS = (":root{color-scheme:light dark;--bg:#fafafa;--fg:#1b1b1f;--muted:#5f6368;--card:#fff;--line:#d9dbe0;"
        "--ok:#1a7f37;--bad:#c62828}"
        "@media (prefers-color-scheme:dark){:root{--bg:#121316;--fg:#e6e6ea;--muted:#a0a4ab;--card:#1c1d21;"
        "--line:#33353b;--ok:#4cc26a;--bad:#ef6b6b}}"
        "*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);"
        "font:16px/1.5 system-ui,-apple-system,'Noto Sans KR',sans-serif}"
        "main{max-width:720px;margin:0 auto;padding:16px}"
        "h1{font-size:1.25rem;margin:0 0 8px}.meta{color:var(--muted);font-size:.9rem;margin:4px 0}"
        ".card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px;margin:10px 0}"
        "dl{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;margin:0}dt{color:var(--muted)}"
        "dd{margin:0;word-break:break-all}"
        "pre{margin:0;white-space:pre-wrap;word-break:break-all;font:13px/1.45 ui-monospace,Menlo,monospace}"
        "pre.cmd{max-height:38vh;overflow:auto}details pre{max-height:50vh;overflow:auto;margin-top:6px}"
        "input[type=text]{width:100%;font:inherit;padding:10px;border:1px solid var(--line);border-radius:8px;"
        "background:var(--bg);color:var(--fg)}"
        ".acts{display:flex;gap:10px;margin-top:10px}.acts button{flex:1;font:inherit;font-weight:600;"
        "padding:14px 0;border-radius:10px;border:0;color:#fff}"
        ".allow{background:var(--ok)}.deny{background:var(--bad)}.big{font-size:1.1rem;font-weight:600}"
        "a.card{display:block;text-align:center;font-weight:600;color:var(--fg)}"
        ".nback{font:inherit;font-weight:600;min-height:44px;padding:8px 14px;margin:0 0 12px;border-radius:10px;"
        "border:1px solid var(--line);background:var(--card);color:var(--fg)}")


def _doc(title, body, answered=""):
    """`answered`(`allow`·`deny`)는 방금 이 화면에서 답이 받아졌다는 표지다 — 알림 판(`web/noteover.js`)이 보고 판을 저절로 걷는다(이슈 #20325)."""
    mark = f' data-answered="{html.escape(answered)}"' if answered else ""
    return ('<!doctype html><html lang="ko"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="referrer" content="same-origin">'
            f'<title>{html.escape(title)}</title><style>{_CSS}</style>'
            f'<body><main data-perm{mark}>{body}</main><script>{ui.NOTEBACK_JS}</script></body></html>')


def _hm(stamp):
    return (stamp or "")[11:19] or "-"


def _waited(row, at):
    """만든 뒤 지난 시간 — `12분`·`3시간 5분`·`1일 2시간`."""
    try:
        m = int((at - datetime.datetime.strptime(row["created_at"], STAMP)).total_seconds()) // 60
    except ValueError:
        m = 0
    m = max(0, m)
    if m < 60:
        return f"{m}분"
    h, m = divmod(m, 60)
    if h < 24:
        return f"{h}시간" + (f" {m}분" if m else "")
    d, h = divmod(h, 24)
    return f"{d}일" + (f" {h}시간" if h else "")


def render_pending(conn, row, key, now=None, note=""):
    """열린 요청의 답하는 화면. 폼은 `POST /perm/<키>/answer` 로 간다(키는 `_KEY` 꼴만 와서 그대로 싣는다). 질문 카드
    (`can_answer`) 행은 승인 폼 대신 이슈 패널로 가라는 안내만 낸다 — 승인은 터미널 대화상자를 띄울 뿐이다(설계 5.6-7)."""
    if row.get("can_answer"):
        return _render_card(conn, row, now)
    at = now or _now()
    esc = html.escape
    cmd = row["command"]
    shown = cmd or row["tool_input"]
    body = (f'<h1>권한 요청: {esc(_name_of(row))}</h1>'
            + (f'<p class="big">{esc(note)}</p>' if note else "") +
            '<p class="meta">세션이 사람 승인을 기다린다. 명령 전문을 읽고 답하라.</p>'
            '<div class="card"><dl>'
            f'<dt>세션</dt><dd>{esc(_name_of(row))}</dd>'
            f'<dt>작업 디렉터리</dt><dd>{esc(row["cwd"] or "-")}</dd>'
            f'<dt>에이전트</dt><dd>{esc(row["agent_type"] or "본 세션")}</dd>'
            f'<dt>도구</dt><dd>{esc(row["tool_name"] or "-")}</dd>'
            '</dl></div>'
            f'<div class="card"><pre class="cmd">{esc(shown)}</pre></div>'
            f'<p class="meta">{esc(_waited(row, at))}째 기다린다 · {esc(row["expires_at"][5:16].replace("T", " "))} 에 닫힌다</p>'
            f'<form method="post" action="{ui.base()}/perm/{esc(key)}/answer" class="card">'
            '<input type="text" name="reason" maxlength="200" placeholder="거절 사유(선택)" aria-label="거절 사유">'
            '<div class="acts"><button type="submit" name="decision" value="allow" class="allow">승인</button>'
            '<button type="submit" name="decision" value="deny" class="deny">거절</button></div></form>'
            f'<details class="card"><summary>도구 입력 전문</summary><pre>{esc(row["tool_input"])}</pre></details>')
    return _doc("권한 요청", body)


def _render_card(conn, row, now):
    esc = html.escape
    try:
        left = int((datetime.datetime.strptime(row["expires_at"], STAMP) - (now or _now())).total_seconds())
    except ValueError:
        left = 0
    left = max(0, left)
    iid = issue_card(conn, row)
    if iid is None:
        where = '<p class="big">이슈에 안 붙은 세션이다 — 터미널에서 답한다</p>'
    else:
        where = ('<p class="big">이 카드는 관제소 이슈 화면에서 보기를 골라 답한다</p>'
                 f'<p><a href="{ui.base()}{_talk_path(conn, iid, row)}">이슈 #{iid} 화면 열기</a></p>')
    body = (f'<h1>질문 카드: {esc(_name_of(row))}</h1>'
            '<div class="card"><dl>'
            f'<dt>세션</dt><dd>{esc(_name_of(row))}</dd>'
            f'<dt>작업 디렉터리</dt><dd>{esc(row["cwd"] or "-")}</dd>'
            f'<dt>에이전트</dt><dd>{esc(row["agent_type"] or "본 세션")}</dd>'
            '</dl></div>'
            f'<div class="card">{where}</div>'
            f'<p class="meta">남은 시간 {left // 60}분 {left % 60}초 · {esc(_hm(row["expires_at"]))} 에 닫힌다</p>'
            f'<details class="card"><summary>질문 전문</summary><pre>{esc(row["tool_input"])}</pre></details>')
    return _doc("질문 카드", body)


def render_closed(conn, row, head="", note="", answered=False):
    """답했거나 닫힌 요청 — 상태·까닭·시각·세션 이름과 그 세션을 보는 링크만. 명령 전문은 더 보이지 않는다. `note` 는 까닭 설명이
    없을 때 쓰는 글이다. `answered` 는 방금 받은 답의 성공 화면일 때만 참이다(`_doc` 의 표지)."""
    esc = html.escape
    word, why = closed_text(row)
    note = why or note
    when = row.get("answered_at") or ((row.get("seen_at") or row.get("created_at")) if row.get("reason") == GONE_REASON
                                      else row.get("expires_at")) or ""
    path, name = session_path(conn, row)
    kind = "질문 카드" if row.get("can_answer") else "권한 요청"
    body = (f'<h1>{esc(head or kind)}</h1>'
            f'<div class="card"><p class="big">{esc(word)}</p>'
            + (f'<p>{esc(note)}</p>' if note else "")
            + f'<dl><dt>세션</dt><dd>{esc(_name_of(row))}</dd>'
            f'<dt>시각</dt><dd>{esc(when.replace("T", " "))}</dd></dl></div>'
            f'<p><a href="{ui.base()}{esc(path)}">{esc(name)}</a></p>')
    return _doc(kind, body, row["state"] if answered else "")


def render_missing():
    return _doc("권한 요청", '<h1>열 수 없는 주소다</h1><p class="meta">주소를 다시 확인하라.</p>')


def render_refused(key, message):
    """거절 사유가 비밀값 문에 걸렸다(이슈 #20765) — 답은 적지 않았고 요청은 열린 채다. 이 화면에는 쓰기 토큰이 없어 넘기는 단추 없이 고치러
    돌아가는 길만 낸다. CSP 가 `NOTEBACK_JS` 밖의 스크립트를 막아 뒤로 단추 대신 답하는 화면의 링크다."""
    body = ('<h1>저장하지 않았다</h1>'
            f'<div class="card"><p class="big">{html.escape(message)}</p><p>답은 보내지 않았다. 요청은 열린 채다.</p></div>'
            f'<a class="card" href="{ui.base()}/perm/{html.escape(key)}">고쳐 쓴다</a>')
    return _doc("권한 요청", body)


def answer_page(conn, key, decision, reason, ua, *, now=None):
    """`POST /perm/<키>/answer` 한 건 → `(code, html)`. 성공 200, 없는 키 404, 결정 값이 틀리면 400(아직 열린
    요청이면 답하는 화면을 다시 낸다), 이미 답했거나 닫혔으면 409. 답은 훅이 몇 초 뒤 받아 가므로 그 사이 터미널에서 먼저 답했을
    수 있다 — 성공 화면이 그렇게 말한다."""
    ok, why = answer(conn, key, decision, reason, ua, now=now)
    row = by_key(conn, key, now=now)
    if row is None:
        return 404, render_missing()
    if ok:
        word = _ANSWER_WORD[row["state"]]
        return 200, render_closed(conn, row, f"{word}했다", "세션이 몇 초 안에 받아 간다. 그 전에 터미널에서 답했거나 이 명령이"
                                                           f" 끝났으면 이 {word}은 쓰이지 않는다.", answered=True)
    if why == "undelivered" and row["state"] == "pending":
        return 502, render_pending(conn, row, key, now=now, note=UNDELIVERED)
    if why == "bad":
        if row["state"] == "pending":
            return 400, render_pending(conn, row, key, now=now)
        return 400, render_closed(conn, row)
    return 409, render_closed(conn, row, "이미 답한 요청이다" if why == "answered" else "닫힌 요청이라 답을 받지 않았다")


def view_page(conn, key, *, now=None):
    """`GET /perm/<키>` → `(code, html)`. 열린 요청은 답하는 화면, 닫힌 요청은 상태만, 없는 키는 404."""
    row = by_key(conn, key, now=now)
    if row is None:
        return 404, render_missing()
    if row["state"] == "pending":
        return 200, render_pending(conn, row, key, now=now)
    return 200, render_closed(conn, row)
