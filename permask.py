"""권한 창 폰 답(이슈 #1992) — 백그라운드 세션이 권한 창에 서면 폰으로 묻고 사람이 답한다.

세션 훅(`claude-plugin/hooks/perm-ask.py`, `PermissionRequest`)이 `POST /api/perm` 으로 요청 한 건을 만들면 이 모듈이
`perm_ask` 표에 행을 넣고 1회용 키를 만들어 알림(종류 `perm_ask`)을 낸다. 알림이 여는 화면 `GET /perm/<키>` 에서
사람이 명령 전문을 보고 승인·거절하면(`POST /perm/<키>/answer`) 훅이 `GET /api/perm/<id>` 로 그 답을 읽어 세션에 낸다.
30분(`TTL_SEC`) 안에 답이 없으면 훅이 `POST /api/perm/<id>/expire` 로 닫고 터미널 창으로 넘긴다 — 두 번째 알림이 붙는
명령(`claude attach <id8>`)을 알린다. 첫 알림이 폰에 가지 않았으면(조용시간·음소거·발송 실패) 요청을 그 자리에서 닫고
만들기 응답의 `notified` 를 거짓으로 돌려준다 — 훅은 기다리지 않고 바로 터미널 창으로 넘긴다(아무도 모르는 30분 붙잡기 방지).
단 조용시간에 막힌 것은 닫지 않는다(이슈 #20002) — 마감을 조용시간 끝 + 30분(`quiet_deadline`)으로 늘려 사람이 깬 뒤 화면에서
답하게 하고, 조용시간이 끝날 때 밤사이 묶음(`tick.check_quiet_release`)이 열린 요청을 이슈 번호와 명령 한 줄로 싣는다.

지키는 것:
- **키 원문은 표에 두지 않는다** — sha256 hex(`key_hash`)만 둔다. 원문은 만들기 응답과 알림 주소에 실리므로 알림
  원장(`notification.url`)과 ntfy 캐시에는 남는다. 이 모듈은 승인을 만들지 않지만, 같은 계정의 세션이 그 원장이나
  설정을 읽고 건드리는 것까지 막지는 못한다.
- **키 하나는 한 번만 답한다** — 답하기는 `state='pending' AND expires_at > 지금` 조건의 한 문장 UPDATE 다.
- **만료는 답을 덮지 않는다** — 만료하기도 `state='pending'` 조건의 한 문장 UPDATE 다. 마감 직전에 들어온 답이 이긴다.
- **공유 토큰은 알림과 화면에 없다** — 화면은 셸(`ui.page`)을 쓰지 않는 단독 HTML 이다(셸은 마킹 토글에 토큰을 싣는다).
- 개인 모드만이다. 팀 모드에서 다섯 경로는 콘솔이 404 로 닫는다(`owns`).

질문 카드(이슈 #2112 설계 5.6): 훅이 `AskUserQuestion` 요청에 `can_answer: true` 를 실으면 행의 `can_answer` 가 1 이다.
그 세션이 관제소 이슈에 붙어 있으면(`issue_card`) 폰 알림이 안 가도 요청을 닫지 않고(만들기 응답 `wait` 참), 알림·마감
알림은 그 이슈 대화 면(`/issues/<id>/talk#s-<sid8>`, 이슈 #2245)을 연다. 대화 면은 `answer_card`(한 문장 UPDATE)로
답을 `answers` 에 싣고, 훅은 터미널에서 먼저 답한 것을 보면 `POST /api/perm/<id>/terminal`(`close_terminal`, 알림
없음)로 닫는다. 권한 창 화면과 권한 답(`answer`)은 카드 행에 승인을 붙이지 못한다.
"""
import datetime
import hashlib
import html
import json
import re
import secrets
import urllib.parse

import config
import notify
import tracker
import transcript
import ui

TTL_SEC = 1800                  # 답을 기다리는 시간(평시)
QUIET_GRACE_SEC = 1800          # 조용시간에 생긴 요청은 조용시간 끝 + 이만큼까지 연다(이슈 #20002)
MAX_TTL_SEC = 12 * 3600         # 열어 두는 상한 — 훅의 timeout(`hooks.json` 43260초)보다 짧아야 한다
TOOL_INPUT_MAX = 64 * 1024      # 도구 입력 JSON 글 상한(넘으면 잘라 표시)
REASON_MAX = 200                # 거절 사유 상한
UA_MAX = 300
FIELD_MAX = {"session_id": 200, "session_name": 200, "agent_type": 200, "cwd": 2000, "tool_name": 200}
BODY_HEAD = 120                 # 알림 본문에 싣는 명령 앞 글자 수
MAX_BODY_BYTES = 1024 * 1024    # `POST /api/perm` 본문 상한 — 콘솔 라우트 표가 읽는다
STATES = ("pending", "allow", "deny", "expired")
DECISIONS = ("allow", "deny")
TRUNC_MARK = "\n…(잘림)"
ASK_TOOL = "AskUserQuestion"        # 답을 받는 질문 카드 도구(이슈 #2112)
TERMINAL_REASON = "터미널에서 답함"   # 훅이 터미널 답을 보고 닫은 행의 사유

_KEY = r"[A-Za-z0-9_-]{16,64}"
PAGE_RE = re.compile(rf"/perm/({_KEY})")
ANSWER_RE = re.compile(rf"/perm/({_KEY})/answer")
API_STATE_RE = re.compile(r"/api/perm/(\d{1,9})")
API_EXPIRE_RE = re.compile(r"/api/perm/(\d{1,9})/expire")
API_TERM_RE = re.compile(r"/api/perm/(\d{1,9})/terminal")
_REDACT_RE = re.compile(r"(/perm/)[^/?#]+")
STAMP = "%Y-%m-%dT%H:%M:%S"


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
    """id 로 한 행(dict) — `state` 는 지금 본 상태다(`pending` 인데 마감이 지났으면 `expired`). 없으면 None."""
    row = _row(conn, "SELECT * FROM perm_ask WHERE id=?", (int(rid),))
    return _effective(row, now)


def by_key(conn, key, now=None):
    """키로 한 행(dict, `get` 과 같은 꼴). 키 꼴이 아니거나 없으면 None."""
    if not isinstance(key, str) or re.fullmatch(_KEY, key) is None:
        return None
    return _effective(_row(conn, "SELECT * FROM perm_ask WHERE key_hash=?", (key_hash(key),)), now)


def _effective(row, now):
    if row is None:
        return None
    if row["state"] == "pending" and row["expires_at"] <= _stamp(now or _now()):
        row["state"] = "expired"
    return row


def open_request(conn, fields, *, now=None):
    """요청 한 건을 넣고 첫 알림을 낸다 → `(id, key, expires_at, notified)`. `fields` 는 훅 입력의 칸들(dict)이다.
    키는 이 반환값에만 실린다 — 표에는 해시만 들어간다. 첫 알림이 폰에 가지 않았으면(`notified` 거짓) 요청을 바로
    `expired` 로 닫는다(두 번째 알림 없이) — 훅은 기다리지 않고 터미널 창으로 넘기고, 나중에 알림함에서 그 주소를
    열어도 답이 허공으로 가지 않는다. 단 이슈 카드(`issue_card`)는 알림이 안 가도 닫지 않는다 — 이슈 패널이 답할 수
    있다(이슈 #2112 설계 5.6-2). 조용시간에 막힌 권한 창(질문 카드 아님)도 닫지 않고 마감을 `quiet_deadline` 으로 늘린다
    (이슈 #20002) — 그때 돌려주는 `expires_at` 은 늘린 마감이다. `fields["can_answer"]` 가 정확히 참이고 도구가 `ASK_TOOL`
    일 때만 `can_answer=1` 이다."""
    at = now or _now()
    exp = at + datetime.timedelta(seconds=TTL_SEC)
    key = secrets.token_urlsafe(24)
    tool_name = _text(fields.get("tool_name"), FIELD_MAX["tool_name"])
    tool_input = fields.get("tool_input")
    vals = {k: _text(fields.get(k), n) for k, n in FIELD_MAX.items()}
    can_answer = 1 if fields.get("can_answer") is True and tool_name == ASK_TOOL else 0
    cur = conn.execute(
        "INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, session_name, agent_type, cwd,"
        " tool_name, tool_input, command, state, can_answer) VALUES (?,?,?,?,?,?,?,?,?,?, 'pending', ?)",
        (key_hash(key), _stamp(at), _stamp(exp), vals["session_id"], vals["session_name"], vals["agent_type"],
         vals["cwd"], tool_name, _tool_input_text(tool_input), _command(tool_name, tool_input), can_answer))
    conn.commit()
    rid = cur.lastrowid
    notified, gate = _notify_ask(conn, rid, key)
    if not notified and issue_card(conn, _row(conn, "SELECT * FROM perm_ask WHERE id=?", (rid,))) is None:
        late = quiet_deadline(conn, at) if gate == "quiet" and not can_answer else None
        if late is not None:        # 조용시간 권한 창 — 닫지 않고 사람이 깬 뒤까지 연다(이슈 #20002, 질문 카드는 아니다)
            exp = late
            conn.execute("UPDATE perm_ask SET expires_at=? WHERE id=? AND state='pending'", (_stamp(exp), rid))
        else:
            conn.execute("UPDATE perm_ask SET state='expired', answered_at=? WHERE id=? AND state='pending'",
                         (_stamp(at), rid))
        conn.commit()
    return rid, key, _stamp(exp), notified


def quiet_deadline(conn, at):
    """`at` 이 조용시간 안이면 늘린 마감(조용시간 끝 + `QUIET_GRACE_SEC`, `at + MAX_TTL_SEC` 상한), 밖이면 None. 조용시간은
    알림 설정(`notify.load_pref` 의 `quiet_from`·`quiet_to`)이고, 같은 값이면 조용시간이 없다(`notify.in_quiet`)."""
    try:
        pref = notify.load_pref(conn)
        start = notify._hm(pref.get("quiet_from"), notify._hm(notify.DEFAULTS["quiet_from"], 0))
        end = notify._hm(pref.get("quiet_to"), notify._hm(notify.DEFAULTS["quiet_to"], 0))
    except Exception:  # noqa: BLE001 — 설정을 못 읽으면 늘리지 않는다(지금처럼 바로 닫는다)
        return None
    if not notify.in_quiet(at.hour * 60 + at.minute, start, end):
        return None
    stop = at.replace(hour=end // 60, minute=end % 60, second=0)
    if stop <= at:
        stop += datetime.timedelta(days=1)
    return min(stop + datetime.timedelta(seconds=QUIET_GRACE_SEC), at + datetime.timedelta(seconds=MAX_TTL_SEC))


def open_asks(conn, *, now=None):
    """아직 답을 기다리는 권한 창 요청(질문 카드 빼고, 마감 전 `pending`) → `[{id, iid, name, line}]`(오래된 것부터).
    `iid` 는 세션이 붙은 관제소 이슈 번호(없으면 None), `line` 은 명령 한 줄(앞 `BODY_HEAD` 자, Bash 가 아니면 도구 이름)."""
    out = []
    for r in conn.execute("SELECT * FROM perm_ask WHERE state='pending' AND can_answer=0 AND expires_at > ?"
                          " ORDER BY id", (_stamp(now or _now()),)):
        row = dict(r)
        cmd = row["command"]
        out.append({"id": row["id"], "iid": tracker.issue_of_sid(conn, row.get("session_id") or ""),
                    "name": _name_of(row),
                    "line": " ".join(cmd.split())[:BODY_HEAD] if cmd else (row["tool_name"] or "도구")})
    return out


def answer(conn, key, decision, reason="", ua="", *, now=None):
    """키로 답한다 → `(바꿨나, 사유)`. 사유는 성공이면 빈 글, 실패면 `missing`(없는 키)·`answered`(이미 답함)·
    `expired`(마감 지남)·`bad`(결정이 allow·deny 가 아님). 바꾸는 것은 한 문장 UPDATE 하나다. 질문 카드 행
    (`can_answer=1`)은 이 길로 바뀌지 않는다 — 카드 답은 `answer_card` 하나다(설계 5.6-7)."""
    if decision not in DECISIONS:
        return False, "bad"
    if not isinstance(key, str) or re.fullmatch(_KEY, key) is None:
        return False, "missing"
    at = _stamp(now or _now())
    why = (reason or "").strip()[:REASON_MAX] if decision == "deny" else ""
    h = key_hash(key)
    cur = conn.execute(
        "UPDATE perm_ask SET state=?, reason=?, answered_at=?, answered_ua=?"
        " WHERE key_hash=? AND state='pending' AND can_answer=0 AND expires_at > ?",
        (decision, why, at, _text(ua, UA_MAX), h, at))
    conn.commit()
    if cur.rowcount == 1:
        return True, ""
    row = _row(conn, "SELECT state FROM perm_ask WHERE key_hash=?", (h,))
    if row is None:
        return False, "missing"
    return False, "answered" if row["state"] in DECISIONS else "expired"


def expire(conn, rid, *, now=None):
    """마감에 훅이 부른다 — `pending` 이면 `expired` 로 바꾸고 두 번째 알림을 낸다. 이미 답이 있으면 그 답을 그대로
    둔다(마감 직전에 들어온 답이 이긴다). → `(state, reason)`, 없는 id 면 None."""
    at = _stamp(now or _now())
    cur = conn.execute("UPDATE perm_ask SET state='expired', answered_at=? WHERE id=? AND state='pending'",
                       (at, int(rid)))
    conn.commit()
    row = _row(conn, "SELECT * FROM perm_ask WHERE id=?", (int(rid),))
    if row is None:
        return None
    if cur.rowcount == 1:
        iid = issue_card(conn, row)
        if iid is None:
            _notify_expired(conn, row)
        else:
            _notify_card_expired(conn, row, iid)
    return row["state"], row["reason"]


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
    지남) · `missing`(없는 id, 또는 답을 받는 카드가 아닌 행). `answers` 는 dict 이고 JSON 글로 싣는다."""
    at = _stamp(now or _now())
    cur = conn.execute(
        "UPDATE perm_ask SET state='allow', answers=?, answered_at=?, answered_ua=?"
        " WHERE id=? AND state='pending' AND can_answer=1 AND expires_at > ?",
        (json.dumps(answers, ensure_ascii=False), at, _text(ua, UA_MAX), int(rid), at))
    conn.commit()
    if cur.rowcount == 1:
        return True, ""
    row = _row(conn, "SELECT state, reason, can_answer FROM perm_ask WHERE id=?", (int(rid),))
    if row is None or not row["can_answer"]:
        return False, "missing"
    if row["state"] in DECISIONS:
        return False, "answered"
    if row["state"] == "expired" and row["reason"] == TERMINAL_REASON:
        return False, "terminal"
    return False, "expired"


def close_terminal(conn, rid, *, now=None):
    """훅이 터미널에서 먼저 답한 것을 보고 닫는다 — `pending` 이면 `expired` + 사유 `TERMINAL_REASON`. 알림은 없다.
    이미 답이 있으면 그대로 둔다. → 지금 `(state, reason)`, 없는 id 면 None."""
    conn.execute("UPDATE perm_ask SET state='expired', reason=?, answered_at=? WHERE id=? AND state='pending'",
                 (TERMINAL_REASON, _stamp(now or _now()), int(rid)))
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


def _talk_path(conn, iid, row):
    """이슈 대화 면 경로(이슈 #2245). 카드 행의 세션이 붙은 세션 행(`tracker.session_of_sid` — `issue_card` 가 이슈를
    고른 그 행)을 찾으면 그 회차 자리(`#s-<sid8>`)로 간다. sid8 은 대화 면 실의 열쇠와 같다(bg, 없으면 claude sid 앞
    8자 — `talkflow.threads`). quote 해 속성·주소에 그대로 싣는다."""
    s = tracker.session_of_sid(conn, (row or {}).get("session_id") or "") or {}
    sid8 = (s.get("bg_id") or "")[:8] or (s.get("claude_sid") or "")[:8]
    return f"/issues/{int(iid)}/talk" + (f"#s-{urllib.parse.quote(sid8, safe='')}" if sid8 else "")


def issue_talk_url(conn, iid, row):
    """이슈 대화 면 공개 주소(이슈 #2112·#2245) — 이슈 카드 알림이 연다."""
    return config.console_url(config.OPS_SVC_BASE, _talk_path(conn, iid, row))


def _notify_ask(conn, rid, key):
    """첫 알림 → `(폰에 보냈나, 게이트)`. 조용시간·음소거·발송 실패·예외는 거짓이고, 게이트는 원장 사유(`quiet` 등, 예외면
    `error`)다. 이슈 카드는 이슈 대화 면을 연다(설계 5.6-7)."""
    row = _row(conn, "SELECT * FROM perm_ask WHERE id=?", (rid,))
    cmd = row["command"]
    body = " ".join(cmd.split())[:BODY_HEAD] if cmd else (row["tool_name"] or "도구")
    try:
        iid = issue_card(conn, row)
        if iid is None:
            url, title = page_url(key), f"권한 창: {_name_of(row)}"
        else:
            url, title = issue_talk_url(conn, iid, row), f"질문 카드: {_name_of(row)}"
        sent, _gate = notify.emit_detail(
            "perm_ask", title, body=body, url=url, prio=4, burst=False, issue_id=iid,
            dedup=f"perm_ask:{rid}", actions=[{"action": "view", "label": "열기", "url": url}], conn=conn)
    except Exception:  # noqa: BLE001 — 알림을 못 냈으면 폰으로 답할 사람이 없다
        return False, "error"
    return bool(sent), _gate or ""


def _extended(row):
    """조용시간으로 마감을 늘린 행인가 — 마감이 만든 시각 + `TTL_SEC` 보다 뒤다."""
    try:
        made = datetime.datetime.strptime(row["created_at"], STAMP)
        return datetime.datetime.strptime(row["expires_at"], STAMP) > made + datetime.timedelta(seconds=TTL_SEC)
    except (KeyError, TypeError, ValueError):
        return False


def _notify_expired(conn, row):
    id8 = (row.get("session_id") or "")[:8]
    head = "권한 창 30분 지나" if not _extended(row) else f"권한 창 마감({str(row.get('expires_at'))[11:16]}) 지나"
    notify.emit_detail("perm_ask", f"{head} 터미널로 넘김: {_name_of(row)}",
                       body=f"claude attach {id8}" if id8 else "세션에 붙어 답하라", prio=4, burst=False,
                       dedup=f"perm_ask_expired:{row['id']}", conn=conn)


def _notify_card_expired(conn, row, iid):
    """이슈 카드의 마감 알림 — 터미널로 넘기지 않는다. 훅이 세션에 「턴을 끝내고 답을 기다려라」를 내므로 사람은 이슈
    화면에서 답을 보내면 된다(설계 5.6-2)."""
    notify.emit_detail("perm_ask", "질문 카드 30분 — 세션이 답을 기다리며 턴을 끝냈다",
                       body="이슈 화면에서 답을 보내면 이어 간다", url=issue_talk_url(conn, iid, row),
                       prio=4, burst=False, issue_id=iid, dedup=f"perm_ask_expired:{row['id']}", conn=conn)


# ── 콘솔 API(헤더 토큰은 콘솔이 쟀다) ─────────────────────────────────────────

def api_create(conn, raw):
    """`POST /api/perm` 본문(JSON 바이트) → `(code, obj)`. obj 는 `{"id","key","expires_at","ttl_sec","notified","wait"}`
    — `wait` 는 `notified` 이거나 이슈 카드(이슈 패널이 답할 수 있다)이거나 조용시간이라 열어 둔 요청일 때 참이다. 거짓이면
    요청은 이미 닫혔고 훅은 바로 터미널 창으로 넘긴다. `ttl_sec` 는 만든 때부터 마감까지 초다(평시 `TTL_SEC`, 조용시간이면
    조용시간 끝 + 30분까지)."""
    try:
        data = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except (ValueError, UnicodeDecodeError):
        return 400, {"error": "본문이 JSON 이 아니다"}
    if not isinstance(data, dict):
        return 400, {"error": "본문은 JSON 객체다"}
    at = _now()
    rid, key, exp, notified = open_request(conn, data, now=at)
    row = get(conn, rid)
    wait = notified or issue_card(conn, row) is not None or (row is not None and row["state"] == "pending")
    ttl = int((datetime.datetime.strptime(exp, STAMP) - at).total_seconds())
    return 200, {"id": rid, "key": key, "expires_at": exp, "ttl_sec": ttl, "notified": notified, "wait": wait}


def _answers_of(row):
    try:
        got = json.loads(row.get("answers") or "{}")
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def api_state(conn, rid):
    """`GET /api/perm/<id>` → `{"state","reason","answers"}` — `answers` 는 패널이 카드에 낸 답(dict, 없으면 `{}`)."""
    row = get(conn, rid)
    if row is None:
        return 404, {"error": "없는 요청"}
    return 200, {"state": row["state"], "reason": row["reason"], "answers": _answers_of(row)}


def api_expire(conn, rid):
    got = expire(conn, rid)
    if got is None:
        return 404, {"error": "없는 요청"}
    return 200, {"state": got[0], "reason": got[1]}


def api_terminal(conn, rid):
    """`POST /api/perm/<id>/terminal` → `(code, obj)`. 훅이 터미널 답을 보고 부른다(`close_terminal`, 알림 없음)."""
    got = close_terminal(conn, rid)
    if got is None:
        return 404, {"error": "없는 요청"}
    return 200, {"state": got[0], "reason": got[1]}


# ── 화면(토큰 없는 단독 HTML) ─────────────────────────────────────────────────

# 응답 헤더 — 키가 든 주소가 캐시·다른 출처 Referer 로 새지 않게 한다(`same-origin` — 사외 길에서는 서버의 문지기가 같은 출처 Referer 로 접두를 대조해야 해서 `no-referrer` 가 아니다). 화면에 스크립트가 없어 스크립트는 통째로 막는다.
PAGE_HEADERS = (("Cache-Control", "no-store"), ("Referrer-Policy", "same-origin"),
                ("X-Content-Type-Options", "nosniff"),
                ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self';"
                                            " base-uri 'none'; frame-ancestors 'none'"))

STATE_WORD = {"allow": "승인함", "deny": "거절함", "expired": "만료됨", "pending": "답 기다림"}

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
        ".allow{background:var(--ok)}.deny{background:var(--bad)}.big{font-size:1.1rem;font-weight:600}")


def _doc(title, body):
    return ('<!doctype html><html lang="ko"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="referrer" content="same-origin">'
            f'<title>{html.escape(title)}</title><style>{_CSS}</style>'
            f'<body><main>{body}</main></body></html>')


def _hm(stamp):
    return (stamp or "")[11:19] or "-"


def render_pending(conn, row, key, now=None):
    """열린 요청의 답하는 화면. 폼은 `POST /perm/<키>/answer` 로 간다(키는 `_KEY` 꼴만 와서 그대로 싣는다). 질문 카드
    (`can_answer`) 행은 승인 폼 대신 이슈 패널로 가라는 안내만 낸다 — 승인은 터미널 대화상자를 띄울 뿐이다(설계 5.6-7)."""
    if row.get("can_answer"):
        return _render_card(conn, row, now)
    at = now or _now()
    try:
        left = int((datetime.datetime.strptime(row["expires_at"], STAMP) - at).total_seconds())
    except ValueError:
        left = 0
    left = max(0, left)
    esc = html.escape
    cmd = row["command"]
    shown = cmd or row["tool_input"]
    body = (f'<h1>권한 창: {esc(_name_of(row))}</h1>'
            '<p class="meta">세션이 사람 승인을 기다린다. 명령 전문을 읽고 답하라.</p>'
            '<div class="card"><dl>'
            f'<dt>세션</dt><dd>{esc(_name_of(row))}</dd>'
            f'<dt>작업 디렉터리</dt><dd>{esc(row["cwd"] or "-")}</dd>'
            f'<dt>에이전트</dt><dd>{esc(row["agent_type"] or "본 세션")}</dd>'
            f'<dt>도구</dt><dd>{esc(row["tool_name"] or "-")}</dd>'
            '</dl></div>'
            f'<div class="card"><pre class="cmd">{esc(shown)}</pre></div>'
            f'<p class="meta">남은 시간 {left // 60}분 {left % 60}초 · {esc(_hm(row["expires_at"]))} 에 닫힌다</p>'
            f'<form method="post" action="{ui.base()}/perm/{esc(key)}/answer" class="card">'
            '<input type="text" name="reason" maxlength="200" placeholder="거절 사유(선택)" aria-label="거절 사유">'
            '<div class="acts"><button type="submit" name="decision" value="allow" class="allow">승인</button>'
            '<button type="submit" name="decision" value="deny" class="deny">거절</button></div></form>'
            f'<details class="card"><summary>도구 입력 전문</summary><pre>{esc(row["tool_input"])}</pre></details>')
    return _doc("권한 창", body)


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


def render_closed(row, head=""):
    """답했거나 만료된 요청 — 상태·시각·세션 이름만. 명령 전문은 더 보이지 않는다."""
    esc = html.escape
    word = STATE_WORD.get(row["state"], row["state"])
    when = row.get("answered_at") or row.get("expires_at") or ""
    body = (f'<h1>{esc(head or "권한 창")}</h1>'
            f'<div class="card"><p class="big">{esc(word)}</p><dl>'
            f'<dt>세션</dt><dd>{esc(_name_of(row))}</dd>'
            f'<dt>시각</dt><dd>{esc(when.replace("T", " "))}</dd></dl></div>')
    return _doc("권한 창", body)


def render_missing():
    return _doc("권한 창", '<h1>열 수 없는 주소다</h1><p class="meta">주소를 다시 확인하라.</p>')


def answer_page(conn, key, decision, reason, ua, *, now=None):
    """`POST /perm/<키>/answer` 한 건 → `(code, html)`. 성공 200, 없는 키 404, 결정 값이 틀리면 400(아직 열린
    요청이면 답하는 화면을 다시 낸다), 이미 답했거나 만료면 409."""
    ok, why = answer(conn, key, decision, reason, ua, now=now)
    row = by_key(conn, key, now=now)
    if row is None:
        return 404, render_missing()
    if ok:
        return 200, render_closed(row, "승인했다" if row["state"] == "allow" else "거절했다")
    if why == "bad":
        if row["state"] == "pending":
            return 400, render_pending(conn, row, key, now=now)
        return 400, render_closed(row)
    return 409, render_closed(row, "이미 답했거나 만료된 요청이다")


def view_page(conn, key, *, now=None):
    """`GET /perm/<키>` → `(code, html)`. 열린 요청은 답하는 화면, 닫힌 요청은 상태만, 없는 키는 404."""
    row = by_key(conn, key, now=now)
    if row is None:
        return 404, render_missing()
    if row["state"] == "pending":
        return 200, render_pending(conn, row, key, now=now)
    return 200, render_closed(row)
