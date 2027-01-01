"""폰 알림에서 바로 답하기(이슈 #20790) — 어느 결정에 단추를 다나와 알림에 싣는 칸 `ask`, 그리고 누른 답을 들고 있기와 되돌리기.

판정은 `why_not` 하나다. 알림을 지을 때(`apppush.compose`)도 폰이 누른 답을 받을 때도 이것으로 잰다. 애매하면 달지 않는다 — 단추가 없으면
알림을 눌러 화면에서 답하면 되지만, 잘못 단 단추는 무엇에 답하는지 모르고 누르게 한다. 까닭 글에는 결정의 제목이나 보기를 싣지 않는다.

누른 답은 `decisions.BULK_GRACE_SECONDS` 동안 `app_answer` 에 들고 있는다(`hold`·`undo`). 답과 되돌리기는 거꾸로 닿거나 겹쳐 올 수 있어 읽고
쓰지 않고 SQL 한 문장과 유일 색인으로 가른다.

때가 되면 `flush` 가 결정에 저장한다. 부르는 쪽은 콘솔 안 타이머(`arm`)와, 콘솔이 그사이 다시 떴을 때의 대기 일 `app_answer`(`run_job`, 15초 고리)
둘이다. 행을 `hold` 에서 `give` 로 잡는 한 문장이 되돌리기와 겨루고, 결정에 쓰는 한 문장(`only_open`)이 다른 화면의 답과 겨룬다. `give` 로 남은
행은 넘기다 멈춘 것이라 다시 넘기되, 저장한 흔적(기록 줄의 출처)이 있으면 표시만 한다.

결정이 이미 같은 보기로 답해져 있으면 누가 답했든 `done` 이고 폰에 알리지 않는다 — 폰에는 「답을 보냈다: X」 가 서 있고 X 가 그 결정의
답이다. 다른 답이 서 있거나, 답 없이 닫혔거나, 1시간 넘게 묵었으면 `lost` 이고 폰에 알린다."""
import contextlib
import hashlib
import json
import math
import re
import sqlite3
import sys
import threading
import time
import traceback

import decisions
import defaults
import disposition
import launch_answer
import launchmode
import tracker
import work

KEY = "app.answer"
WATCH = "app.answer_watch"
MIN_OPTS, MAX_OPTS = 2, 4
BG_MAX = 200
_PATH_RE = re.compile(r"/decisions\?d=([0-9]{1,18})")
_WARN_RE = re.compile(r"\d+분 뒤 기본값")          # 확정 예고(`batch.warn_decision_defaults`)의 요지
_EFFECT_RE = re.compile(r"=>| — ")
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f]")          # 앱은 C1 제어 글자가 하나만 있어도 칸을 통째로 버린다
STALE_SECONDS = 3600                                  # 넘길 때에서 이보다 묵은 답은 기다리지 않는다
KEEP_DAYS = 14                                        # 끝난 행을 두는 날
_ONCE_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
KIND = "app_answer"
AGAIN_SEC = 1                                         # 잠긴 DB 로 못 넘긴 답을 다시 보는 간격
OOPS_SEC = 5                                          # 그 밖의 예외로 못 넘겼거나 한 바퀴가 통째로 실패했을 때
NAP_SEC = 30                                          # 한 번에 자는 상한 — 벽시계가 바뀌어도 이만큼 뒤에는 다시 잰다
LATE, ANSWERED, REFUSED = "답이 너무 늦게 닿아 넣지 않았다", "이미 답한 결정이다", "여기서는 답할 수 없는 결정이다"      # 못 넣은 답을 폰에 알리는 제목

_lock = threading.Lock()                              # 넘기기는 한 번에 하나 — 타이머와 대기 일이 같은 답을 함께 넘기지 않는다
_cv = threading.Condition()
_alarm = None                                         # 타이머가 깰 때(epoch 초). None 이면 잔다
_on = False                                           # 타이머 스레드가 떠 있나


def on(conn):
    """폰 알림에서 바로 답하기가 켜졌나."""
    return bool(defaults.get(conn, KEY))


def _line(s):
    """폰에 실을 한 줄 — 제어 글자는 빈칸으로, UTF-8 로 못 쓰는 글자는 뺀다."""
    return _CTRL.sub(" ", str(s or "").encode("utf-8", "ignore").decode("utf-8")).strip()


def heads(row):
    """「현 상태 유지」를 뺀 보기의 머리글. `split_label` 은 짧은 보기를 안 쪼개므로 고르면 생기는 일을 여기서 한 번 더 뗀다."""
    return [_line(_EFFECT_RE.split(decisions.split_label(o)["head"], maxsplit=1)[0])
            for o in tracker.decision_options(row) if not o.startswith(tracker.STATUS_QUO_PREFIX)]


def mark(row):
    """결정의 지문 — 제목과 보기 원문 전부. 다시 열리며 바뀐 결정에 옛 알림의 번호가 들어가지 않게 한다."""
    raw = json.dumps([row["title"] or "", *tracker.decision_options(row)])
    return hashlib.sha256(raw.encode("ascii")).hexdigest()[:16]


def _title_whole(row):
    """제목이 물음을 다 담았나 — 본문에서 제목 바로 뒤가 ` — ` 나 끝이다. 길이 상한이나 괄호, `·` 에서 잘린 제목은 거짓이고, ` · ` 바로 뒤가 첫 보기나
    기본값 절이면 물음이 거기서 끝난 것이라 참이다."""
    t = (row["body"] or "").strip()
    if t.startswith(tracker.DECISION_PREFIX):
        t = t[len(tracker.DECISION_PREFIX):].strip()
    while (m := tracker._CARRY_RE.match(t)):
        t = t[m.end():]
    title = (row["title"] or "").strip()
    if not title or not t.startswith(title):
        return False
    rest = t[len(title):]
    if not rest.startswith(" · "):
        return not rest or rest.startswith(" — ")
    clause = tracker.default_clause(rest[3:])
    marks = tracker._option_marks(decisions._cut_default(t)[0])
    return bool(clause and clause.start() == 0 or marks and marks[0].start() == len(title) + 3)


def _risky(conn, row, opts):
    if (row["title"] or "").startswith(disposition.SELF_TITLE):      # 발견을 어떻게 남길지 묻는 카드 — 제목에 위험 낱말이 흔하다
        return False
    issue = tracker.get(conn, row["issue_id"])
    tags = {t.lower() for t in tracker.norm_tags(issue["tags"] if issue else "").split(",")}
    texts = (row["title"] or "", decisions._ask_head(row), *opts)    # 제목은 물음 가운데서 잘릴 수 있어 본문의 물음도 본다
    return bool(tags & disposition.RISK_TAGS) or any(disposition.RISK_WORDS_RE.search(t) for t in texts)


def why_not(conn, row):
    """이 결정에 답하는 단추를 달 수 없는 까닭, 달 수 있으면 빈 글. 설정(`on`)은 보지 않는다."""
    if row["state"] != "open":
        return "열린 결정이 아니다"
    opts = tracker.decision_options(row)
    if not decisions.auto_confirmable(row) or not 1 <= row["default_opt"] <= len(opts):
        return "숫자 기본값이 없거나 경계 결정이다"
    if tracker.is_approve_opts(opts) or tracker.is_secret_opts(opts):
        return "승인 카드나 비밀값 카드다"
    if decisions.parse_bundle(row) is not None:
        return "물음 여럿을 묶은 결정이다"
    if decisions.is_promote_ask(row) or decisions._promote_ask(conn, row["id"]):
        return "팀으로 올리기 결정이다"
    if tracker.is_ask(conn, row["issue_id"]):
        return "팀원 요청이다"
    if not tracker.is_mine(conn, row["issue_id"]):
        return "내 담당이 아닌 팀 이슈다"
    if _risky(conn, row, opts):
        return "위험 낱말이나 위험 태그가 있다"
    if any(o.startswith(tracker.STATUS_QUO_PREFIX) for o in opts[:-1]):
        return "「현 상태 유지」가 마지막 보기가 아니다"
    hs = heads(row)
    if not MIN_OPTS <= len(hs) <= MAX_OPTS:
        return "보기가 둘에서 넷이 아니다"
    if not all(hs) or len(set(hs)) != len(hs):
        return "보기 머리글이 비었거나 서로 같다"
    if not _title_whole(row):
        return "제목이 잘렸다"
    return ""


def _background(model, body):
    first = str(body or "").split("\n", 1)[0]
    return _line(first if _WARN_RE.match(first) else model["pre"].split(" — ", 1)[0])[:BG_MAX]


def ask(conn, url, body=""):
    """알림 칸 `ask` — `{"d","n","k","q","bg","o","r"}` 와 시계 단추를 달아도 되면 `"w": 1`, 단추를 달지 않을 결정이면 None. `url` 은 앱 경로 `/decisions?d=<번호>` 만 읽고
    `body` 는 알림 본문이다(첫 줄이 확정 예고면 배경 자리에 그 줄을 싣는다). `o` 의 자리(1부터)가 곧 저장하는 보기 번호다."""
    m = _PATH_RE.fullmatch(url or "")
    if m is None or not on(conn):
        return None
    row = tracker.get_decision(conn, int(m.group(1)))
    if row is None or why_not(conn, row):
        return None
    model, hs = decisions.decision_model(row), heads(row)
    pick = model["rec"] or row["default_opt"]
    return {"d": row["id"], "n": row["issue_id"], "k": mark(row), "q": _line(row["title"]), "bg": _background(model, body),
            "o": hs, "r": pick if pick <= len(hs) else 0, **({"w": 1} if defaults.get(conn, WATCH) else {})}


# ── 누른 답 들고 있기 ───────────────────────────────────────────────────────

def live_row(conn, did):
    """폰이 아는 번호 `did` 의 지금 결정 행, 없으면 None. 팀 서버 번호를 받은 결정은 대응표로(`teampush.renumber_decision`), 팀으로 올라간
    것은 `decisions._moved` 로 잇는다."""
    row = tracker.get_decision(conn, did)
    if row is None and tracker._has_table(conn, "migrate_map"):
        to = conn.execute("SELECT new_id FROM migrate_map WHERE kind='decision' AND old_id=?", (did,)).fetchone()
        row = tracker.get_decision(conn, to[0]) if to is not None else None
    if row is None:
        return None
    return decisions._moved(conn, row["id"]) or row


def waiting(conn, did, *, now=None):
    """이 결정에 폰에서 온 답이 넘어가기를 기다리나."""
    now = time.time() if now is None else now
    return conn.execute("SELECT 1 FROM app_answer WHERE did=? AND state IN ('hold','give') AND due>?",
                        (did, now - STALE_SECONDS)).fetchone() is not None


def _is_num(v):
    """SQLite 의 정수에 드는 양수 — 참·거짓은 아니다."""
    return type(v) is int and 0 < v < 2 ** 63


def _is_once(v):
    return isinstance(v, str) and _ONCE_RE.fullmatch(v) is not None


def _stamp(at):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(at))


def _once_row(conn, phone_id, once):
    return conn.execute("SELECT * FROM app_answer WHERE phone_id=? AND once=?", (phone_id, once)).fetchone()


def _is_open(row):
    return row is not None and row["state"] == "open"


def _option(row, opt):
    """`opt` 번 보기의 머리글 — 결정이 없거나 그런 보기가 없으면 빈 글."""
    hs = heads(row) if row is not None else []
    return hs[opt - 1] if 0 < opt <= len(hs) else ""


def _said(row):
    """닫힌 결정에 무엇으로 답했나 — 답한 것이 아니면 빈 글."""
    return _line(row["answer"]) if row is not None and row["state"] == "answered" else ""


def _answered(said):
    return 409, {"error": "answered", "said": said}


def _undone(row):
    """되돌린 답 — 그새 다른 화면에서 답했으면 `said` 에 무엇으로 답했는지 싣는다."""
    said = _said(row)
    return 200, {"state": "undone", "open": _is_open(row), **({"said": said} if said else {})}


def _again(conn, ex, now):
    """같은 누름(`once`)이 또 왔다 — 그 행 `ex` 의 지금 상태로 답한다. 넘기는 중(`give`)은 되돌릴 수 없어 넘긴 것과 같이 말한다."""
    if ex["state"] in ("give", "done"):
        return 200, {"state": "done"}
    row = live_row(conn, ex["did"])
    if ex["state"] == "hold":
        return 200, {"state": "hold", "left": max(0, round((ex["due"] - now) * 1000)), "t": _option(row, ex["opt"])}
    if ex["state"] == "undone":
        return _undone(row)
    return _answered(_said(row))


def move(conn, did_map):
    """결정 번호가 바뀌었다(`did_map` 은 옛 번호 → 새 번호) — 폰의 답 행을 새 번호로 옮긴다. 행은 지우지 않는다. 두 번호에 든 누름이 다 살아
    있으면 먼저 누른 쪽이 새 번호를 갖고 뒤의 것은 옛 번호에 남는다 — 대응표로 같은 결정에 닿으므로 넘길 때 `done` 이나 `lost`(폰에 알림)로
    갈린다. 여러 번 불러도 같다. 이미 거래 안이면 커밋은 부르는 쪽 몫이다."""
    own = not conn.in_transaction
    for old, new in did_map.items():
        live = conn.execute("SELECT id, did FROM app_answer WHERE did IN (?,?) AND state IN ('hold','give') ORDER BY id",
                            (old, new)).fetchall()
        if len(live) == 2 and live[0]["did"] == old:    # 먼저 누른 쪽이 옛 번호에 있다 — 자리를 맞바꾼다
            for rid, did in ((live[1]["id"], -new), (live[0]["id"], new), (live[1]["id"], old)):
                conn.execute("UPDATE app_answer SET did=? WHERE id=?", (did, rid))
        conn.execute("UPDATE OR IGNORE app_answer SET did=? WHERE did=?", (new, old))     # 유일 색인에 걸리는 것은 살아 있는 뒤의 누름뿐
    if own:
        conn.commit()


def hold(conn, phone_id, data, *, now=None, retry=True):
    """폰이 누른 답 `{"d","k","o","once"}` 을 되돌릴 수 있는 동안 들고 있는다 → `(HTTP 코드, 객체)`. 결정에는 아직 아무것도 안 쓴다.
    거절의 한 줄 글은 문(`appdoor`)이 붙인다. 대기 일은 행과 한 트랜잭션에 넣는다 — 콘솔이 바로 죽어도 넘길 일이 남는다. 커밋한다.
    막은 누름이 그새 되돌려졌으면 한 번(`retry`) 처음부터 다시 한다."""
    did, k, o, once = (data.get(x) for x in ("d", "k", "o", "once"))
    if not (_is_num(did) and isinstance(k, str) and _is_num(o) and _is_once(once)):
        return 400, {"error": "input"}
    now = time.time() if now is None else now
    if ex := _once_row(conn, phone_id, once):
        return _again(conn, ex, now)
    row = live_row(conn, did) if on(conn) else None
    if row is None:
        return 409, {"error": "changed"}
    if row["state"] != "open":
        return _answered(_said(row))
    if why_not(conn, row) or k != mark(row):
        return 409, {"error": "changed"}
    if o > len(heads(row)):
        return 400, {"error": "input"}
    due = now + decisions.BULK_GRACE_SECONDS
    try:
        conn.execute("DELETE FROM app_answer WHERE state IN ('done','undone','lost') AND created<?",
                     (_stamp(now - KEEP_DAYS * 86400),))
        cur = conn.execute("INSERT INTO app_answer(did, phone_id, opt, once, due, state, created) VALUES(?,?,?,?,?,'hold',?)",
                           (row["id"], phone_id, o, once, due, _stamp(now)))
        current = live_row(conn, did)                   # 판정하는 사이 번호가 바뀌었을 수 있다 — 쓰기 거래 안이라 더는 안 바뀐다
        if current is not None and current["id"] != row["id"]:
            conn.execute("UPDATE app_answer SET did=? WHERE id=?", (current["id"], cur.lastrowid))
        work.enqueue(conn, KIND, {"id": cur.lastrowid}, executor_id=work.LOCAL_EXECUTOR, not_before=_stamp(math.ceil(due)), commit=False)
        conn.commit()
    except tracker.sqlite3.IntegrityError:
        conn.rollback()
        if ex := _once_row(conn, phone_id, once):       # 그 사이 같은 누름의 되돌리기나 재시도가 먼저 적었다
            return _again(conn, ex, now)
        row = live_row(conn, did)                       # 다른 누름이 들고 있다 — 그새 끝났으면 저장된 답을 말한다
        held = conn.execute("SELECT opt FROM app_answer WHERE did=? AND state IN ('hold','give')",
                            (row["id"],)).fetchone() if row is not None else None
        if held is None and retry and _is_open(row):    # 막은 누름이 그새 되돌려졌다
            return hold(conn, phone_id, data, now=now, retry=False)
        return _answered(_option(row, held["opt"]) if held is not None else _said(row))
    work.wake()
    arm(due)
    return 200, {"state": "hold", "left": decisions.BULK_GRACE_SECONDS * 1000, "t": _option(row, o)}


def undo(conn, phone_id, data, *, now=None):
    """누른 답 `{"d","once"}` 을 버린다 → `(HTTP 코드, 객체)`. 답보다 먼저 닿은 되돌리기는 `undone` 행을 남겨 늦게 온 답을 막는다.
    `open` 은 폰이 원래 결정 알림을 다시 세워도 되는가다. 커밋한다."""
    did, once = data.get("d"), data.get("once")
    if not (_is_num(did) and _is_once(once)):
        return 400, {"error": "input"}
    now = time.time() if now is None else now
    row = live_row(conn, did)
    conn.execute("INSERT INTO app_answer(did, phone_id, once, state, created) VALUES(?,?,?,'undone',?)"
                 " ON CONFLICT(phone_id, once) DO UPDATE SET state='undone' WHERE app_answer.state='hold'",
                 (row["id"] if row is not None else did, phone_id, once, _stamp(now)))
    conn.commit()
    ex = _once_row(conn, phone_id, once)
    if ex["state"] in ("give", "done"):
        return 409, {"error": "late"}
    return _undone(live_row(conn, ex["did"]))


def drop(conn, phone_id):
    """끊은 폰이 들고 있던 답을 버린다(`applink.off`) — 잃어버린 폰에서 누른 답일 수 있다. 커밋은 부른 쪽이 한다."""
    conn.execute("UPDATE app_answer SET state='undone' WHERE phone_id=? AND state='hold'", (phone_id,))


# ── 넘기기 ────────────────────────────────────────────────────────────────────

def _end(conn, r, state):
    """넘기던 행을 끝낸다. 커밋한다."""
    conn.execute("UPDATE app_answer SET state=? WHERE id=? AND state='give'", (state, r["id"]))
    conn.commit()


def _landed(conn, r, row):
    """넘기다 멈춘 답 `r` 이 결정 `row` 에 이미 들어갔나 — 이 누름 뒤에 폰의 답이 남긴 `[결정]` 줄이 있다. 결정의 지금 상태는 안 본다: 그새
    사람이 그 답을 되돌렸으면 다시 넣지 않아야 한다."""
    for x in conn.execute("SELECT text, src_detail FROM issue_log WHERE issue_id=? AND at>=? AND src_kind='web' AND src_session=''"
                          " AND src_detail LIKE ?", (row["issue_id"], r["created"], launch_answer.PHONE_SRC + "%")).fetchall():
        m = launch_answer.PHONE_RE.fullmatch(x["src_detail"])
        if m and x["text"].startswith("[결정] ") and launchmode._current(conn, int(m[1])) == row["id"]:
            return True
    return False


def _same(r, row):
    """결정 `row` 가 이미 `r` 이 고른 보기로 답해져 있나 — 누가 답했나는 안 본다."""
    return row is not None and row["state"] == "answered" and row["answer_opt"] == r["opt"]


def _save(did, opt):
    """화면에서 답한 것과 같은 길로 저장한다 → HTTP 코드. 열려 있을 때만 쓴다. 이 스레드의 출처를 폰의 답으로 두었다가 돌려놓는다 —
    `launch_answer.by_person` 이 그 출처로 사람 답인지 가른다."""
    before = tracker.src_carry()
    tracker.set_src("web", f"{launch_answer.PHONE_SRC}{did}", session="")
    try:
        return decisions.handle_answer(did, {"opt": [str(opt)]}, only_open=True)[0]
    finally:
        tracker.clear_src()
        tracker.src_put(before)


def _give(conn, r, now, notes):
    """답 하나를 넘긴다 → 저장했으면 1. 못 넣은 답은 `lost` 로 닫고 폰에 보낼 글을 `notes` 에 더한다. 예외가 나면 행은 `hold` 나 `give` 로 남아
    다음에 다시 온다."""
    if r["state"] == "hold":
        got = conn.execute("UPDATE app_answer SET state='give' WHERE id=? AND state='hold'", (r["id"],)).rowcount
        conn.commit()                                   # `handle_answer` 는 제 연결로 쓴다
        if not got:
            return 0                                    # 그새 되돌렸다
    row = live_row(conn, r["did"])
    if _same(r, row) or r["state"] == "give" and row is not None and _landed(conn, r, row):
        _end(conn, r, "done")
        return 0
    if r["due"] <= now - STALE_SECONDS:
        why = LATE
    elif row is not None and _save(row["id"], r["opt"]) == 200:
        _end(conn, r, "done")
        return 1
    else:
        read, row = row, live_row(conn, r["did"])
        if read is not None and _is_open(row) and row["id"] != read["id"]:
            return 0                                    # 저장하는 사이 번호가 바뀌었다 — `give` 로 남아 다음에 새 번호로 간다
        if _same(r, row):                               # 저장하는 사이 다른 화면에서 같은 보기로 답했다
            _end(conn, r, "done")
            return 0
        why = REFUSED if row is None or row["state"] == "open" else ANSWERED
    _end(conn, r, "lost")
    said = _said(row) if why == ANSWERED else ""
    head = f"{row['issue_id']}.{row['seq']} {_line(row['title'])}" if row is not None else ""
    notes.append((r["phone_id"], {"tag": f"wd.ans.{row['issue_id'] if row is not None else 'd%d' % r['did']}", "title": why,
                                  "body": head + (f"\n답: {said}" if said else ""), "url": f"/decisions?d={row['id'] if row is not None else r['did']}"}))
    return 0


def _next(conn, now, gap):
    """남은 답 가운데 가장 이른 때(epoch 초), 없으면 None. 때가 지났는데 남은 것은 `gap` 초 뒤다."""
    return min((r["due"] if r["state"] == "hold" and r["due"] > now else now + gap
                for r in conn.execute("SELECT state, due FROM app_answer WHERE state IN ('hold','give')")), default=None)


def _tell(phone_id, note):
    """못 넣은 답을 그 폰에 알린다. 행은 이미 적혔다 — 못 보내도 지나간다."""
    try:
        import apppush                                  # 늦게 싣는다 — 보내기 모듈은 알릴 때만 쓴다
        apppush.tell(phone_id, **note)
    except Exception as e:  # noqa: BLE001
        print(f"[phoneanswer] 못 넣은 답을 폰 {phone_id} 에 못 알렸다: {type(e).__name__}", file=sys.stderr, flush=True)


def flush(*, now=None, connect=None, wait=True):
    """때가 된 답을 누른 차례로 결정에 저장한다 → 저장한 수. 넘기다 멈춘 것(`give`)도 함께 본다. 한 답의 실패가 다음 답을 막지 않고, 남은 것이
    있으면 그때로 타이머를 다시 건다. 폰에 알리기는 잠금 밖에서 한다. `wait` 가 거짓이면 다른 스레드가 넘기는 중일 때 기다리지 않고 0 이다."""
    if not _lock.acquire(blocking=wait):
        return 0
    n, notes, again, gap = 0, [], None, AGAIN_SEC
    try:
        now = time.time() if now is None else now
        again = now + OOPS_SEC
        with contextlib.closing((connect or tracker.connect)()) as conn:
            for r in conn.execute("SELECT * FROM app_answer WHERE state='give' OR (state='hold' AND due<=?) ORDER BY id", (now,)).fetchall():
                try:
                    n += _give(conn, r, now, notes)
                except Exception as e:  # noqa: BLE001 — 예외 글에는 결정의 글이 실릴 수 있어 종류만 남긴다
                    if conn.in_transaction:
                        conn.rollback()
                    if not isinstance(e, sqlite3.OperationalError):
                        gap = OOPS_SEC
                    print(f"[phoneanswer] 폰의 답 {r['id']} 을 못 넘겼다, 다시 넘긴다: {type(e).__name__}", file=sys.stderr, flush=True)
            again = _next(conn, now, gap)
    finally:
        _lock.release()
        if again is not None:
            arm(again)
        for phone_id, note in notes:
            _tell(phone_id, note)
    return n


def run_job(p):
    """`app_answer` 일 하나 → `(값, 끝 상태, 결과)`(`work.register` 꼴). 페이로드 `{id}`. 그 답이 이미 끝났으면(타이머가 넘겼다·되돌렸다) 아무것도
    안 하고 `done` 이라 여러 번 돌아도, 재기동 뒤 다시 넣어도 된다(`work._requeue_stale_stops`). 타이머가 넘기는 중이면 기다리지 않고 미룬다 —
    넘기기는 세션을 띄우느라 오래 걸릴 수 있고, 대기 일 고리는 늦춘 멈춤과 예약 발송이 함께 쓴다."""
    def live():
        with contextlib.closing(tracker.connect()) as conn:
            return conn.execute("SELECT 1 FROM app_answer WHERE id=? AND state IN ('hold','give')", (int(p["id"]),)).fetchone() is not None
    try:
        if live():
            flush(wait=False)
            if live():
                return False, "held", {"retry_sec": AGAIN_SEC}
    except sqlite3.OperationalError:                    # DB 가 잠겨 열지도 못했다
        return False, "held", {"retry_sec": AGAIN_SEC}
    return True, "done", {}


work.register(KIND, lambda p: run_job(p))


# ── 타이머 ────────────────────────────────────────────────────────────────────

def _thread(fn):
    threading.Thread(target=fn, name="phoneanswer", daemon=True).start()


_spawn = _thread                   # 시험은 이 자리를 갈아 끼운다(루트 conftest 가 늘 막는다)


def arm(due):
    """타이머가 늦어도 `due`(epoch 초)에는 깨게 한다. 스레드가 없으면 띄운다. 더 이른 때가 걸려 있으면 그대로 둔다."""
    global _alarm, _on
    with _cv:
        if _alarm is None or due < _alarm:
            _alarm = due
            _cv.notify()
        if _on:
            return
        _on = True
    try:
        _spawn(_loop)
    except Exception:  # noqa: BLE001 — 못 띄우면 대기 일이 넘긴다. 답 받기를 막지 않는다
        traceback.print_exc()
        with _cv:
            _on = False


def _nap(now):
    """더 잘 초 — None 이면 깨울 때까지, 0 이면 깰 때다. `_cv` 를 잡고 부른다."""
    return None if _alarm is None else max(0.0, min(_alarm - now, NAP_SEC))


def _loop():
    """타이머 몸통 — 때가 되면 `flush` 한 번. 다음 때는 `flush` 가 건다. 한 바퀴의 실패가 다음 바퀴를 막지 않는다."""
    global _alarm, _on
    try:
        while True:
            with _cv:
                while (sec := _nap(time.time())) != 0:
                    _cv.wait(sec)
                _alarm = None
            try:
                flush()
            except Exception as e:  # noqa: BLE001
                print(f"[phoneanswer] 폰의 답을 못 넘겼다, 다시 본다: {type(e).__name__}", file=sys.stderr, flush=True)
                arm(time.time() + OOPS_SEC)
    finally:
        with _cv:
            _on = False


def boot(conn):
    """콘솔이 뜰 때 한 번 — 들고 있던 답이 남았으면 타이머를 건다 → 남은 수. 넘기기는 타이머가 한다."""
    dues = [r["due"] for r in conn.execute("SELECT due FROM app_answer WHERE state IN ('hold','give')")]
    if dues:
        arm(min(dues))
    return len(dues)
