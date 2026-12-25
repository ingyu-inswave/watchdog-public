"""비밀값을 청하는 카드와 값의 출입(이슈 #20726, 설계서 3·5절) — 청하기, 사람이 넣기·안 넣기·지우기, 세션이 꺼내기, 쓸어 지우기.

카드는 보기 둘이 정해진 결정이고(`tracker.is_secret_opts`) 무엇을 청했는지는 표 `secret_ask` 에 적는다. 값은 DB 에 없고
`secretstore` 의 임의 이름 자리(`slot`)에 있다. 글로 온 답은 `decisions` 와 팀 서버가 거절하고, 답은 여기 `fill`·`decline` 만 적는다.

**값을 두는 일과 답을 적는 일은 한 쓰기 거래 안에서 한다.** 답 없이 남은 값도, 값 없이 「들어왔다」고 적힌 답도 없게 — 두 사람이 함께
넣거나, 넣는 사이 이슈가 닫히거나, `sweep` 이 도는 때가 모두 DB 의 쓰기 잠금 하나로 줄 선다.

거절 글에는 값도 온 글도 싣지 않는다 — 세션이 이름 칸에 값을 잘못 적을 수도 있다.
"""
import re
import sqlite3
import sys

import decisions
import defaults
import launchmode
import secretstore
import teampromote
import tracker

NAME_RE = re.compile(r"[A-Z][A-Z0-9_]{0,39}")
TITLE = "비밀값 넣기: {name}"
WHY_MAX = 200
_TITLE_RE = re.compile(re.escape(TITLE.format(name="")) + f"({NAME_RE.pattern})")

HAND_ONLY = "값을 넣고 지우는 것은 사람이 관제소 화면에서만 한다"
NO_CARD = "그런 비밀값 카드가 없다"
_REFUSE = {
    "elsewhere": "이 값은 청한 관제소에서 넣는다",
    "closed": "이슈나 카드가 닫혀 값을 받지 않는다",
    "no": "안 넣기로 답한 카드다 — 값을 넣으려면 세션이 다시 청해야 한다",
}
_TAKE = {
    "wait": "아직 안 들어왔다 — 사람이 값을 넣으면 결정에 답이 온다",
    "no": "사람이 안 넣기로 했다",
    "gone": "지워졌다 — issue-secret 으로 다시 청한다",
    "closed": "이슈나 카드가 닫혀 값이 지워졌다 — 열린 이슈에서 issue-secret 으로 다시 청한다",
}


def root():
    return secretstore.root(tracker.DB_PATH)


# ---- 청하기 ----------------------------------------------------------------------

def ask_refusal(name, why):
    """청할 수 없는 까닭, 청해도 되면 ''."""
    if not NAME_RE.fullmatch(name):
        return "이름은 영문 대문자로 시작하고 대문자·숫자·밑줄만 쓴다(40자까지)"
    if not why or len(why) > WHY_MAX or len(why.splitlines()) > 1:
        return f"어디에 쓰는지(why)를 한 줄로 적는다({WHY_MAX}자까지)"
    return ""


def open_card(conn, iid, name):
    """이 이슈에서 같은 이름으로 답을 기다리는 카드의 결정 번호 — 없으면 None."""
    r = conn.execute("SELECT a.did FROM secret_ask a JOIN issue_decision d ON d.id=a.did"
                     " WHERE a.issue_id=? AND a.name=? AND d.state='open' ORDER BY a.did DESC LIMIT 1", (iid, name)).fetchone()
    return r["did"] if r else None


def filled_card(conn, iid, name):
    """이 이슈에서 같은 이름으로 가장 최근에 청한 카드에 쓸 수 있는 값이 있으면 그 결정 번호 — 없으면 None."""
    a = _latest(conn, iid, name)
    st = state(conn, a["did"]) if a else None
    return st["did"] if st and st["kind"] == "in" else None


def _drop_older(conn, iid, name, slot):
    """새 카드(`slot`)가 섰다 — 꺼내기는 가장 최근 카드만 읽으니 옛 카드의 값은 아무도 못 쓴다. 새 카드가 선 뒤에 부른다(만들다 지면
    옛 값이 남아야 한다)."""
    ids = _ids(conn, iid)
    rows = conn.execute(f"SELECT slot FROM secret_ask WHERE issue_id IN ({','.join('?' * len(ids))}) AND name=? AND slot<>?",
                        (*ids, name, slot)).fetchall()
    for r in rows:
        try:
            secretstore.drop(root(), r["slot"])
        except OSError as e:                   # 새 카드는 이미 섰다 — 남은 값은 시한이 지나면 지워진다
            _failed("옛 값을 지우지 못했다", e)


def ask(conn, iid, name, why):
    """카드 한 장을 로그와 결정으로 남기고 무엇을 청했나를 `secret_ask` 에 적는다 → 결정 번호. 같은 이름의 열린 카드가 있으면 그
    번호다. 새 카드가 서면 옛 카드의 값은 지운다. 이름과 글, 이슈가 열렸는지, 쓸 수 있는 값이 있는데도 다시 청하나는 부르는 쪽
    (`issues.handle_secret_ask`)이 본다. 커밋한다."""
    have = open_card(conn, iid, name)
    if have is not None:
        return have
    title, options = TITLE.format(name=name), [tracker.SECRET_PUT_LABEL, tracker.SECRET_NO_LABEL]
    text = f"{tracker.DECISION_PREFIX} {title} — {why} — 1) {options[0]} 2) {options[1]}"
    lid = tracker.add_log(conn, iid, text, src_mid=tracker.src_mid_now())
    did = tracker.add_decision(conn, iid, log_id=lid, title=title, body=text, options=options)
    slot = secretstore.new_slot()
    try:
        with conn:
            conn.execute("INSERT OR REPLACE INTO secret_ask(did, issue_id, name, slot, at) VALUES(?, ?, ?, ?, ?)",
                         (did, iid, name, slot, tracker._now()))
    except sqlite3.Error:                      # 표에 없는 카드는 「다른 관제소가 청했다」로 읽혀 아무도 못 넣는다 — 만든 것을 거둔다
        decisions._undo_decision(conn, did)
        try:
            tracker.log_delete(conn, iid, lid)
        except sqlite3.Error:                  # 보상이 실패해도 원래 예외를 올린다(`_undo_decision` 과 같다)
            conn.rollback()
        raise
    now = launchmode._current(conn, did)       # 만들기와 적기 사이에 동기화가 번호를 바꿨을 수 있다
    if now != did:
        with conn:
            conn.execute("UPDATE OR REPLACE secret_ask SET did=? WHERE did=?", (now, did))
    _drop_older(conn, iid, name, slot)
    return now


def move(conn, old, new, did_map):
    """팀으로 올라간 이슈의 카드를 새 번호로 옮긴다(`did_map` 은 옛 결정 번호 → 새 번호). 자리(`slot`)는 그대로라 값도 그대로다.
    여러 번 불러도 같고, 새 번호를 아직 모르는 카드는 다음 부름이 옮긴다. 커밋한다."""
    with conn:
        for r in conn.execute("SELECT did FROM secret_ask WHERE issue_id=?", (old,)).fetchall():
            if r["did"] in did_map:
                conn.execute("UPDATE OR REPLACE secret_ask SET did=?, issue_id=? WHERE did=?", (did_map[r["did"]], new, r["did"]))


def carry(conn, did, to_did, kid):
    """열린 결정 `did` 가 후속 이슈 `kid` 의 `to_did` 로 이월됐다 — 비밀값 카드면 후속의 카드가 값을 받게 잇는다. 커밋한다."""
    with conn:
        conn.execute("INSERT OR REPLACE INTO secret_ask(did, issue_id, name, slot, at)"
                     " SELECT ?, ?, name, ?, ? FROM secret_ask WHERE did=?",
                     (to_did, kid, secretstore.new_slot(), tracker._now(), did))


# ---- 카드 읽기 --------------------------------------------------------------------

def _card(conn, did):
    """(결정 행, `secret_ask` 행) — 임시로 단 번호와 팀으로 올리기 전 번호도 지금 결정으로 읽는다. 비밀값 카드가 아니면 (None, None),
    이 관제소가 청한 것이 아니면 둘째가 None 이다. 올린 바로 뒤에는 표가 아직 옛 번호라 그 행도 본다."""
    now = launchmode._current(conn, did)
    d = teampromote.moved_decision(conn, now) or tracker.get_decision(conn, now)
    if d is None or not tracker.is_secret_opts(tracker.decision_options(d)):
        return None, None
    a = conn.execute("SELECT * FROM secret_ask WHERE did IN (?, ?) ORDER BY did=? DESC LIMIT 1", (d["id"], now, d["id"])).fetchone()
    return d, a


def row(conn, did):
    return _card(conn, did)[1]


def _issue_open(conn, iid):
    r = tracker.get(conn, iid)
    return r is not None and r["state"] != "done"


def _kind(conn, d, a):
    """카드의 지금 — `in`·`gone` 은 값이 있나까지 봐야 갈려 여기서는 `answered` 로 낸다. 다른 관제소가 청한 카드도 안 넣기로 답했으면
    `no` 다."""
    if a is None:
        return "no" if d["state"] == "answered" and d["answer_opt"] == 2 else "elsewhere"
    if not _issue_open(conn, d["issue_id"]) or d["state"] not in ("open", "answered"):
        return "closed"
    if d["state"] == "open":
        return "wait"
    return "no" if d["answer_opt"] == 2 else "answered"


def _declinable(conn, d, kind):
    """「안 넣는다」를 받는 카드인가. 다른 관제소가 청한 카드도 받는다 — 값이 오가지 않고, 막으면 옮겨 온 카드를 닫을 길이 없다."""
    return kind == "wait" or kind == "elsewhere" and d["state"] == "open" and _issue_open(conn, d["issue_id"])


def _why(d):
    head, tail = f"{d['title']} — ", f" — 1) {tracker.SECRET_PUT_LABEL}"
    return (d["body"] or "").partition(head)[2].partition(tail)[0]


def state(conn, did):
    """화면이 그릴 카드의 지금. `kind` 는 wait(값을 기다린다)·in(값이 있다)·gone(지워졌거나 시한이 지났다)·no(안 넣는다)·
    elsewhere(다른 관제소가 청했다)·closed(이슈나 카드가 닫혔다). `info` 는 `in` 일 때만 `secretstore.info` 다. `declinable` 은 「안 넣는다」를
    받나다. 비밀값 카드가 아니면 None."""
    d, a = _card(conn, did)
    if d is None:
        return None
    kind, info = _kind(conn, d, a), None
    if kind == "answered":
        info = secretstore.info(root(), a["slot"])
        kind = "in" if info else "gone"
    m = _TITLE_RE.fullmatch(d["title"] or "")
    return {"kind": kind, "name": a["name"] if a else m[1] if m else "", "why": _why(d),
            "issue_id": d["issue_id"], "did": d["id"], "info": info, "declinable": _declinable(conn, d, kind)}


# ---- 사람이 하는 일 ----------------------------------------------------------------

def _refusal(conn, did):
    """값을 받지 않는 까닭 `(코드, 글)`, 받아도 되면 None."""
    d, a = _card(conn, did)
    if d is None:
        return 404, NO_CARD
    kind = _kind(conn, d, a)
    if kind in _REFUSE:
        return 409, _REFUSE[kind]
    last = _latest(conn, d["issue_id"], a["name"])
    if last["slot"] != a["slot"]:              # 꺼내기는 가장 최근 카드를 읽는다 — 여기 넣으면 아무도 못 쓴다
        return 409, f"같은 이름으로 새로 청한 카드가 있다 — /secret/{last['did']} 에서 넣는다"
    return None


def _failed(what, e):
    print(f"[secretask] {what}: {type(e).__name__}", file=sys.stderr, flush=True)
    return 500, f"{what} — 다시 한다"


def _answer(conn, d, opt, text):
    """열린 카드에 사람의 답을 적는다 — 지금 쓰기 거래에 얹어 커밋한다."""
    if not decisions._save_answer(conn, d, opt, text, by="user", expect_state="open"):
        raise sqlite3.OperationalError("열린 결정이 아니다")


def fill(conn, did, raw):
    """값을 넣는다 → (HTTP 코드, 까닭). 처음이면 결정에 답하고 기다리던 세션을 깨운다. 이미 답이 온 카드면 값만 바꾼다."""
    if not tracker.by_hand_now():
        return 403, HAND_ONLY
    no = _refusal(conn, did)
    if no:
        return no
    try:
        value = secretstore.clean(raw)
    except ValueError as e:
        return 400, str(e)
    slot = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        no = _refusal(conn, did)               # 그새 이슈가 닫혔거나 다른 창에서 답했을 수 있다
        if no:
            conn.rollback()
            return no
        d, a = _card(conn, did)
        slot = a["slot"]
        secretstore.put(root(), slot, value, defaults.get(conn, "secret.keep"))
        first = d["state"] == "open"
        if first:
            _answer(conn, d, 1, f"{tracker.SECRET_IN} — watchdog secret-run {d['issue_id']} {a['name']} -- <명령> 으로 쓴다")
        else:
            conn.rollback()
    except (OSError, sqlite3.Error) as e:
        if not slot or conn.in_transaction or tracker.get_decision(conn, d["id"])["state"] != "answered":
            # 이미 든 값을 바꾸다 실패하면 옛 값도 함께 지워진다 — 반쯤 쓴 자리를 남기기보다 다시 넣게 하는 쪽을 골랐다
            if slot:                           # 값부터 지우고 잠금을 놓는다 — 거꾸로면 그 틈에 다른 창이 넣은 값을 지운다
                secretstore.drop(root(), slot)
            conn.rollback()
            return _failed("값을 넣지 못했다", e)
        _failed("답을 적은 뒤의 기록이 깨졌다", e)      # 값도 답도 섰다 — 세션을 깨우러 간다
    if first:
        decisions.after_answer(conn, d, 1, "user")
    return 200, ""


def decline(conn, did):
    """「안 넣는다」 → (HTTP 코드, 까닭). 두 번 눌러도 답은 하나다."""
    if not tracker.by_hand_now():
        return 403, HAND_ONLY
    try:
        conn.execute("BEGIN IMMEDIATE")
        d, a = _card(conn, did)
        kind = _kind(conn, d, a) if d is not None else ""
        said = d is not None and _declinable(conn, d, kind)
        if said:
            _answer(conn, d, 2, tracker.SECRET_OUT)
        else:
            conn.rollback()
    except (OSError, sqlite3.Error) as e:
        conn.rollback()
        return _failed("답하지 못했다", e)
    if said:
        decisions.after_answer(conn, d, 2, "user")
    elif kind != "no":
        return (404, NO_CARD) if d is None else (409, _REFUSE.get(kind) or "이미 값을 넣은 카드다 — 값은 「지금 지우기」로 지운다")
    return 200, ""


def drop(conn, did):
    """「지금 지우기」 → (HTTP 코드, 까닭). 이미 없으면 그대로 200 이다."""
    if not tracker.by_hand_now():
        return 403, HAND_ONLY
    try:
        conn.execute("BEGIN IMMEDIATE")        # 넣는 중인 값을 답이 적히기 전에 지우지 않게 줄 선다
        d, a = _card(conn, did)
        if a is not None:
            secretstore.drop(root(), a["slot"])
        conn.rollback()
    except (OSError, sqlite3.Error) as e:
        conn.rollback()
        return _failed("지우지 못했다", e)
    if a is None:
        return (404, NO_CARD) if d is None else (409, _REFUSE["elsewhere"])
    return 200, ""


# ---- 세션이 꺼내기·쓸어 지우기 ---------------------------------------------------------

def _ids(conn, iid):
    """이슈 `iid`(팀으로 올리기 전 번호도 된다)의 카드가 걸려 있을 번호들."""
    return launchmode._numbers(conn, teampromote.promoted_to(conn, iid) or iid)


def _latest(conn, iid, name):
    """이 이슈에서 그 이름으로 가장 최근에 청한 줄 — 없으면 None."""
    ids = _ids(conn, iid)
    return conn.execute(f"SELECT * FROM secret_ask WHERE issue_id IN ({','.join('?' * len(ids))}) AND name=?"
                        " ORDER BY at DESC, did DESC LIMIT 1", (*ids, name)).fetchone()


def take(conn, iid, name, cmd):
    """세션의 명령에 넣을 값을 낸다 → (200, {"value"}) 또는 (404·409, {"error"}). 누가 부르나는 라우트가 본다."""
    a = _latest(conn, iid, name)
    if a is None:
        return 404, {"error": "이 이슈에서 그 이름으로 청한 값이 없다 — issue-secret 으로 청한다"}
    d, _a = _card(conn, a["did"])
    kind = _kind(conn, d, a) if d is not None else "closed"
    if kind == "answered":
        value = secretstore.take(root(), a["slot"], cmd)
        if value is not None:
            return 200, {"value": value}
        kind = "gone"
    elif kind == "closed":
        secretstore.drop(root(), a["slot"])
    return 409, {"error": _TAKE[kind]}


def sweep(conn):
    """둘 까닭이 없는 값을 지운다 → 지운 수(tick 이 부른다). 닫힌 이슈의 값, 시한이 지난 값, 표에 없는 자리, 답이 안 적힌 채 남은 값
    (넣다가 콘솔이 죽었다), 주인이 죽은 `secret-run` 의 작업 폴더다."""
    folder = root()
    n = secretstore.sweep_work(folder)
    slots = secretstore.slots(folder)
    if not slots:
        return n
    try:
        conn.execute("BEGIN IMMEDIATE")        # 지금 넣고 있는 값은 답이 아직 안 보인다 — 끝난 뒤에 본다
        for slot in slots:
            r = conn.execute("SELECT did FROM secret_ask WHERE slot=?", (slot,)).fetchone()
            d, a = _card(conn, r["did"]) if r else (None, None)
            if d is not None and _kind(conn, d, a) == "answered":
                n += secretstore.info(folder, slot) is None
            else:
                n += secretstore.drop(folder, slot)
    finally:
        conn.rollback()
    return n
