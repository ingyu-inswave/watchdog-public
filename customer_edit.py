"""고객 화면의 고치기와 끝내기(이슈 #20796, 설계 3절·4.2절, 시안 판단 7·9·16~18·21·23) — `/customers/` 아래의 POST 와, 고치는 판의 조각 GET 셋이다.
그리는 것은 `customer_page` 가 한다.

화면이 하는 말은 믿지 않는다. 지금 누구의 것인지는 그때의 이름표와 고친 연결로 서버가 다시 정하고, 그새 바뀌었으면 거절한다. 거절은 200 과
`{"ok": false, "why"}` 이고 `why` 는 누른 자리에 세울 문장이다. 고객 이름과 제목은 주소와 로그에 싣지 않는다 — stderr 에는 예외 이름만 적는다."""
import contextlib
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import sys

import customer
import customer_log
import customer_page
import plugin_registry
import tracker
import ui

PICKS = ("meeting", "issue", "site")        # 고객을 고르는 판이 서는 종류
TODO_ACTS = ("done", "issue", "todo", "drop")       # 할 일의 판에 서는 넷 — 회신 초안은 회의록에서 모아 쓴다
NOTES, FOUND = 5, 20                        # 빠진 회의록 판 — 찾기 전과 찾은 뒤에 보일 수
CHANGED = "그새 고객이 바뀌었다. 화면을 다시 읽는다"
NOBODY = "없는 고객이다"
OFF = "회의록 기능이 꺼져 있다"
_KEY_MAX = 300
_SECRET = secrets.token_bytes(32)   # 되돌리기 값은 이 프로세스가 내준 것만 받는다 — 콘솔을 다시 띄우면 옛 값은 안 받는다


class Refused(Exception):
    """누른 자리에 세울 까닭. `code` 는 HTTP 코드다."""

    def __init__(self, why, code=200):
        super().__init__(why)
        self.code = code


class Gone(Refused):
    """고칠 것 자체가 이제 없다 — 읽지 못한 것과 다르다."""


def _f(form, name):
    return (form.get(name) or [""])[0]


def _num(text):
    """0 이상의 번호, 아니면 -1."""
    return int(text) if re.fullmatch("[0-9]{1,18}", text) else -1


# ── 지금 누구의 것인가 ──────────────────────────────────────────────────

def _titles():
    """`({회의록 id: 줄}, 못 읽었나)`. 회의록이 없는 관제소면 빈 사전이다."""
    box = plugin_registry.PROVIDERS.get("meeting_sheet")
    try:
        return {m["id"]: m for m in box.titles()} if box else {}, False
    except Exception as e:  # noqa: BLE001 — 이슈는 회의록 없이도 고칠 수 있다
        print(f"[customer_edit] meeting: {type(e).__name__}", file=sys.stderr)
        return {}, True


class Thing:
    """고칠 것 하나. 파일과 제공자는 만들 때 읽고 `look` 은 표만 읽는다 — 쓰기 잠금을 쥔 채 부른다. 없는 것이면 `Refused`."""

    def __init__(self, conn, kind, key, cid=0):
        self.kind, self.key, self.cid = kind, key, cid
        self.notes, self.broke = _titles() if kind in ("meeting", "issue") else ({}, False)
        if kind == "meeting" and "meeting_sheet" not in plugin_registry.PROVIDERS:
            raise Refused(OFF)
        if kind == "meeting" and key not in self.notes:
            if self.broke:
                raise Refused(customer_log.FAILS["meeting"])
            raise Gone("없는 회의록이다. 화면을 다시 읽는다")
        if kind == "site":
            try:
                have = any(s["site"] == key for s in customer_log.site_list(conn))
            except RuntimeError as e:
                raise Refused(str(e) or customer_log.FAILS["site"]) from None
            if not have:
                raise Gone("없는 납품 사이트다. 화면을 다시 읽는다")

    def look(self, conn):
        """`(지금 고객 id 튜플, 고친 연결이 없다면 정해질 튜플, 제목)`."""
        book = customer.book(conn)
        if self.kind == "issue":
            iid = _num(self.key)
            row = tracker.get(conn, iid) if iid > 0 else None
            if row is None or str(iid) != self.key:
                raise Gone("없는 이슈다. 화면을 다시 읽는다")
            if tracker.forward_sealed(conn, iid) != iid:
                raise Refused("그새 이슈 번호가 바뀌었다. 화면을 다시 읽는다")
            ib = customer.issue_book(conn, book, self.notes.values(), [iid])
            return ib.of(row)[0], ib.auto(row), row["title"]
        if self.kind == "meeting":
            text, title = self.notes[self.key]["text"], self.notes[self.key]["title"]
        elif self.kind == "site":
            text = title = self.key
        else:
            mail = _mail(conn, self.cid, self.key)
            if mail is None:
                raise Gone("받아 둔 메일에 없다. 화면을 다시 읽는다")
            text = title = mail["title"]
        held, auto = book.of(self.kind, self.key, text).customer_id, book.judge(text).customer_id
        return ((held,) if held else ()), ((auto,) if auto else ()), title

    def lost(self):
        """`CHANGED`, 회의록을 못 읽어 이슈의 고객을 다 모르는 때는 그 말."""
        return customer_log.FAILS["meeting"] if self.broke else CHANGED


def _mail(conn, cid, thread):
    row = conn.execute("SELECT rows FROM customer_mail WHERE customer_id=?", (cid,)).fetchone()
    return next((r for r in json.loads(row["rows"]) if r.get("key") == thread), None) if row else None


# ── 고치기 ─────────────────────────────────────────────────────────────

def _fix(conn, cid, form):
    """`kind`·`key`·`to` — `to` 는 고객 번호, `0`(이 고객 것이 아니다), 빈 글(되돌리기)이다. 빈 글에 `undo` 가 있으면 그 고치기 하나만, 없으면 「뺀 기록」의
    줄을 되돌린다. 주소의 고객 번호는 판이 본 고객(없었으면 0)이고, 지금 그렇지 않으면 거절한다. 이미 그 기록을 든 고객을 고르면 아무것도 안 적는다."""
    kind, key, to = _f(form, "kind"), _f(form, "key"), _f(form, "to")
    if kind not in customer.KINDS or not 0 < len(key) <= _KEY_MAX:
        raise Refused("무엇을 고칠지 모른다")
    if not to:
        return _undo(conn, kind, key, _f(form, "undo")) if _f(form, "undo") else _put_back(conn, cid, kind, key)
    to = _num(to)
    if to < 0:
        raise Refused(NOBODY)
    if kind == "mail" and to:
        raise Refused("메일은 다른 고객으로 못 옮긴다", 400)
    if kind not in PICKS + ("mail",):
        raise Refused("이 화면에서는 못 고친다")
    thing = Thing(conn, kind, key, cid)

    def decide(_now):
        held, auto, title = thing.look(conn)
        if to and not customer.book(conn).name(to):
            raise Refused("그새 없어진 고객이다. 화면을 다시 읽는다")
        if (cid not in held) if cid else (held or not to):
            raise Refused(thing.lost())
        if to in held:
            return customer.KEEP
        if to:
            return customer.pinned(to, auto, title)
        left = [c for c in held if c != cid]            # 고객 둘에 선 이슈는 남은 고객의 것이 된다
        return (left[0] if left else 0), cid, title
    return _done(conn, kind, key, customer.step(conn, kind, key, decide), thing)


def _sign(body):
    return hmac.new(_SECRET, body.encode(), hashlib.sha256).hexdigest()


def _done(conn, kind, key, done, thing):
    """고친 뒤의 답 — `undo` 는 그대로 되돌려 보낼 글(적은 것이 없으면 안 싣는다), `held` 는 이제 누구의 것인지다. `done` 은 `customer.step` 이 준 값이다."""
    got = {}
    if done:
        body = json.dumps([kind, key, *done], ensure_ascii=False)
        got["undo"] = f"{_sign(body)}.{body}"
    if thing:
        with contextlib.suppress(Exception):            # 이미 적었다 — 여기서 지면 못 적었다고 말하게 된다
            book = customer.book(conn)
            got["held"] = [{"id": c, "name": book.name(c)} for c in thing.look(conn)[0]]
    return got


def _put_back(conn, cid, kind, key):
    """「뺀 기록」의 줄을 이 고객에게 돌려놓는다. 줄을 걷어서 안 돌아오면 이 고객에 잇는다. 고객 둘에 선 것을 한쪽에서만 뺐으면 걷는다.
    여기서 못 읽는 종류(`event`)와 이제 없는 것도 걷는다."""
    thing = None
    if kind in PICKS + ("mail",):
        with contextlib.suppress(Gone):
            thing = Thing(conn, kind, key, cid)

    def decide(now):
        if not now or not cid or now[1] != cid:
            raise Refused("그새 되돌렸거나 다시 고쳤다. 화면을 다시 읽는다")
        if thing and now[0] in (0, cid):
            with contextlib.suppress(Gone):
                _held, auto, title = thing.look(conn)
                return customer.pinned(cid, auto, title)
        return None
    return _done(conn, kind, key, customer.step(conn, kind, key, decide), thing)


def _undo(conn, kind, key, text):
    mark, _, body = text.partition(".")
    if not hmac.compare_digest(mark.encode(), _sign(body).encode()):
        raise Refused("되돌리기가 만료됐다. 화면을 다시 읽는다")
    said = json.loads(body)
    if said[:2] != [kind, key]:
        raise Refused("무엇을 되돌릴지 모른다. 화면을 다시 읽는다")
    try:
        customer.back(conn, kind, key, *said[2:])
    except ValueError as e:
        raise Refused(str(e)) from None
    got = {}
    if kind in PICKS:
        with contextlib.suppress(Exception):            # 이미 되돌렸다 — 다른 화면의 머리 줄(`web/cupick.js`)이 지금 고객을 여기서 읽는다
            got = _done(conn, kind, key, None, Thing(conn, kind, key))
    return got


# ── 끝내기 ─────────────────────────────────────────────────────────────

def _sheet():
    box = plugin_registry.PROVIDERS.get("meeting_sheet")
    if box is None:
        raise Refused(OFF)
    return box


def _todo(conn, cid, form):
    """`mid`·`key`·`act` — 회의록의 고르기에 그대로 적는다. 답의 `rev` 가 되돌리기의 열쇠이고 `issue` 는 만든 이슈다."""
    box, mid, key, act = _sheet(), _f(form, "mid"), _f(form, "key"), _f(form, "act")
    if act not in TODO_ACTS or not key:
        raise Refused("무엇을 적을지 모른다")
    if _note_of(conn, mid) != cid:
        raise Refused(CHANGED)
    return box.choose(mid, key, act, conn)


def _note_of(conn, mid):
    """이 회의록의 고객 id, 없으면 0."""
    return next(iter(Thing(conn, "meeting", mid).look(conn)[0]), 0)


def _todo_undo(conn, cid, form):
    """`mid`·`key`·`rev`. 그새 손댄 이슈는 닫지 않고 남긴다 — 그때는 `ok` 가 참인데 `why` 도 있다."""
    box, mid = _sheet(), _f(form, "mid")
    if _note_of(conn, mid) != cid:
        raise Refused(CHANGED)
    return box.undo(mid, _f(form, "key"), _num(_f(form, "rev")), conn)


def _quiet(conn, cid, form):
    """`thread`·`last`·`on` — 「답할 것이 없다」(`1`)와 그 되돌리기(`0`). `last` 는 화면이 보여 준 마지막 글의 때이고, 되돌리기는 그 글에 적은 것만 지운다."""
    thread, on = _f(form, "thread"), _f(form, "on")
    if not 0 < len(thread) <= _KEY_MAX or on not in ("0", "1"):
        raise Refused("어느 메일인지 모른다")
    if on == "0":
        if not customer_log.unquiet(conn, thread, _f(form, "last")):
            raise Refused("그새 바뀌었다. 화면을 다시 읽는다")
        return {}
    mail = _mail(conn, cid, thread)
    if mail is None:
        raise Refused("받아 둔 메일에 없다. 화면을 다시 읽는다")
    if mail["at"] != _f(form, "last"):
        raise Refused("그새 새 메일이 왔다. 화면을 다시 읽는다")
    customer_log.quiet(conn, thread, mail["at"])
    return {}


# ── 이름과 빼기 ─────────────────────────────────────────────────────────

def save_name(conn, form):
    """`cid`·`name`·`aliases`(줄마다 하나)를 적고 고객 번호를 준다. `cid` 0 은 새 고객이다. 거절은 사람이 읽을 까닭의 `ValueError`. `/assist/meet` 도 여기로
    적는다."""
    return customer.save(conn, _num(_f(form, "cid")), _f(form, "name"), _f(form, "aliases").splitlines())


def _save(conn, _cid, form):
    try:
        return {"id": save_name(conn, form)}
    except ValueError as e:
        raise Refused(str(e)) from None


def _delete(conn, cid, form):
    """`sure=1` 이 있어야 뺀다 — 고친 연결도 함께 지워져 되돌릴 수 없다."""
    if _f(form, "sure") != "1":
        raise Refused("한 번 더 눌러야 뺀다. 고친 것과 뺀 기록도 함께 지워진다")
    if not customer.remove(conn, cid):
        raise Refused(NOBODY, 404)
    return {}


# ── HTTP ───────────────────────────────────────────────────────────────

_DEEDS = {"fix": _fix, "todo": _todo, "todo/undo": _todo_undo, "quiet": _quiet, "delete": _delete}


def post(path, form):
    """`POST /customers/…` → `(코드, 글, 갈 곳)`. 글은 JSON 이다. `갈 곳` 은 스크립트 없이 뺀 때(`page=1`)만 있다. 토큰은 콘솔이 잰다."""
    m = re.fullmatch(re.escape(customer_page.PREFIX) + "(?:save|([0-9]{1,18})/(.+))", path)
    deed = m and (_DEEDS.get(m[2]) if m[2] else _save)
    if not deed:
        return 404, json.dumps({"ok": False, "why": "없는 주소다"}, ensure_ascii=False), ""
    cid = int(m[1] or 0)
    try:
        with contextlib.closing(tracker.connect()) as conn:
            if m[2] and not customer.book(conn).name(cid) and not (deed is _fix and not cid):
                raise Refused(NOBODY, 404)
            code, got = 200, {"ok": True, "why": "", **deed(conn, cid, form)}
    except Refused as e:
        code, got = e.code, {"ok": False, "why": str(e)}
    except Exception as e:  # noqa: BLE001 — 콘솔의 500 은 예외 글을 통째로 적는데 거기 고객 이름이 들 수 있다
        print(f"[customer_edit] {type(e).__name__}", file=sys.stderr)
        code, got = 200, {"ok": False, "why": "관제소가 바빠서 적지 못했다. 다시 누른다" if isinstance(e, sqlite3.OperationalError) else "적지 못했다"}
    go = customer_page.LIST[0] if deed is _delete and got["ok"] and _f(form, "page") == "1" else ""
    return code, json.dumps(got, ensure_ascii=False), go


def _pick(conn, q):
    kind, key = _f(q, "kind"), _f(q, "key")
    if kind not in PICKS or not 0 < len(key) <= _KEY_MAX:
        raise Refused("무엇을 고칠지 모른다", 404)
    held, _auto, _title = Thing(conn, kind, key).look(conn)
    return customer_page.pick_panel(kind, key, held, customer.book(conn).all())


def _notes(conn, cid, q):
    """이 고객에 이을 회의록 — 어느 고객의 것도 아닌 것만. 찾는 글이 없으면 사람이 「고객 일이 아니다」라고 한 것은 빼고 요즘 것 다섯이다."""
    said, broke = _titles()
    if broke:
        raise Refused(customer_log.FAILS["meeting"])
    book, find, now, rows = customer.book(conn), " ".join(_f(q, "q")[:100].split()).casefold(), tracker._now(), []
    for m in sorted(said.values(), key=lambda m: customer_log.readable(m["at"]), reverse=True):
        v = book.of("meeting", m["id"], m["text"])
        if not v.customer_id and (find in f'{m["title"]} {m["who"]} {customer_page._date(m["at"], now)}'.casefold() if find else v.why != "not"):
            rows.append({**m, "two": v.why == "two"})
    top = FOUND if find else NOTES
    return customer_page.notes_panel(cid, rows[:top], len(rows) > top, _f(q, "q")[:100], now)


def _sites(conn, cid, _q):
    try:
        return customer_page.sites_panel(cid, customer.book(conn), customer_log.site_list(conn), tracker._now())
    except RuntimeError as e:
        raise Refused(str(e) or customer_log.FAILS["site"]) from None


def panel(path, q):
    """`GET /customers/pick`·`/customers/<번호>/notes`·`/customers/<번호>/sites` → `(코드, html 조각)`, 다른 주소면 None. 못 그리면 까닭 한 줄이 그 조각이다."""
    m = re.fullmatch(re.escape(customer_page.PREFIX) + "(?:pick|([0-9]{1,18})/(notes|sites))", path)
    if not m:
        return None
    try:
        with contextlib.closing(tracker.connect()) as conn:
            if not m[2]:
                return 200, _pick(conn, q)
            if not customer.book(conn).name(int(m[1])):
                raise Refused(NOBODY, 404)
            return 200, (_notes if m[2] == "notes" else _sites)(conn, int(m[1]), q)
    except Refused as e:
        code, why = e.code, str(e)
    except Exception as e:  # noqa: BLE001 — 글에 고객 이름이 들 수 있어 종류만 적는다
        print(f"[customer_edit] {type(e).__name__}", file=sys.stderr)
        code, why = 200, "못 읽었다. 닫고 다시 연다"
    return code, f'<p class="cu-note" role="alert">{ui.icon("warning")}<span>{ui.esc(why)}</span></p>'
