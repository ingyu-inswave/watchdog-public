"""팀에 거는 메뉴 이름의 화면 쪽(이슈 #20622) — `POST /settings/team` 의 `kind=name·group` 과 누가·언제 글.

거절 글의 정본은 시안 `specs/2026-12-22-team-menu-names-20622-mockups/decisions.md` 5절이고, 겹침 판정은 `teamnames` 다.
`teamset_view.handle` 이 `kind` 를 보고 여기로 넘긴다(토큰은 그 앞에서 콘솔이 쟀다).

폼 — `kind`(`name`·`group`), `key`(화면 경로·공장 묶음 열쇠), `act`, `value`, `mode`, `undo`:

| act | 하는 일 |
|---|---|
| `set` | 팀에 건다. 못 받는 이름은 400 과 `bad`(칸 밑에 설 까닭). `undo=1`(전 팀 이름으로 되돌리기)의 겹침은 200 에 `ok` 거짓과 `clash` |
| `clear` | 팀에서 푼다. 공장 이름이 돌아와 겹치면 200 에 `ok` 거짓과 `clash` |
| `see` | 아무것도 안 바꾸고 지금 팀 행만 낸다 |

답은 JSON `{"ok","msg","prev","seat"}` 다. `seat` 는 지금 팀 행 `{"value","mode","by"}`(`by` 는 `by_text`)이나 null, `prev` 는 팀 서버가 낸
바로 앞 행(「되돌리기」가 쓴다)이다. 팀 서버가 거절했거나 안 닿으면 200 에 `ok` 거짓이고 `msg` 는 까닭만이다.

내 메뉴 고치기(`mymenu_page`)의 조각도 여기 있다 — 이름 곁 표지(`Seat.mark`), 화면 스크립트가 읽는 속성(`Seat.attrs`), ⋯ 의 팀 구획(`Seat.section`),
팀 이름이 든 겹침 띠(`bands`). 글의 정본은 같은 시안의 2·3·6절이고, 팀 사정은 화면 하나가 `context()` 를 한 번 부른다."""
import json
import sqlite3
import urllib.parse

import mymenu
import teamnames
import teamset
import teamset_view
import tracker
import ui

ACTS = ("set", "clear", "see")
HEAD_WORD = {"name": "메뉴 이름", "group": "묶음 이름"}     # 팀 포털의 걸린 칸 목록에 설 이름표 머리
TOO_LONG = "주소가 길어 걸 수 없다"
ME = "내 관제소 · 저장하면"                               # ⋯ 의 이름 구획 머리 — 팀 구획(`teamset_view.REACH`)이나 공장값 구획과 함께 설 때만
LOCKED = "팀이 잠갔다"


def by_text(row):
    """「팀 관리자 team-admin · 12-22 10:05」 — 팀 행(`teamnames.rows`)의 건 사람과 때."""
    return " · ".join(x for x in (f'팀 관리자 {row["by"]}'.strip(), teamset_view.when(row["at"])) if x)


# ── 고치기 화면의 조각 ────────────────────────────────────────────────

def context():
    """고치기 화면 한 장이 쓰는 팀 사정 `{"admin", "name", "group"}`(뒤 둘은 `mymenu.team_seats`) — 합류 안 했거나 떠났으면 None(화면은 팀이 없던 때와
    글자까지 같다). DB 를 못 읽었어도 팀 이름이 서 있으면 관리자 몫만 빼고 낸다. 여기서 None 을 내면 화면 스크립트가 서 있는 팀 이름을 내 이름으로 읽어 저장한다."""
    import teamrange
    seats = mymenu.team_seats()
    try:
        conn = tracker.connect()
        try:
            joined = teamrange.joined(conn) and tracker.setting_get(conn, "team.state", "") != "left"
            admin = joined and teamset.can_set(conn)
        finally:
            conn.close()
    except sqlite3.Error:
        joined = admin = False
    if not joined and not any(seats.values()):
        return None
    return {"admin": admin, **seats}


class Seat:
    """이름 하나의 팀 사정 — `row` 팀 행(없으면 None), `own` 저장된 내 이름(없으면 빈 글). `locked` 잠겼나, `wins` 팀 이름 대신 내 이름이 서나."""

    def __init__(self, ctx, kind, ident, own):
        self.kind, self.ident, self.own, self.admin = kind, ident, own, ctx["admin"]
        self.row = ctx[kind].get(ident)
        self.key = teamnames.key_of(kind, ident)
        self.locked = self.row is not None and self.row["mode"] == "lock"
        self.wins = self.row is not None and not self.locked and bool(own)

    @property
    def team(self):
        return self.row["value"] if self.row else ""

    def data(self):
        """행·묶음 머리의 속성 `{이름: 값}` — 화면 스크립트가 서는 이름을 다시 짓는 재료다."""
        out = {"data-own": self.own}
        if self.row:
            out.update({"data-tn": self.team, "data-tmode": self.row["mode"], "data-tby": by_text(self.row)})
        if self.key:
            out["data-tk"] = self.key
        return out

    def attrs(self):
        return "".join(f' {k}="{ui.esc(v)}"' for k, v in self.data().items())

    def mark(self):
        """이름 곁 표지 `(HTML, 읽기 이름에 들 글)` — 팀 값이 없으면 빈 글 둘. 곁에 이름이 적혀 있으면 그 이름이 아니라 내 이름이 선다는 뜻이다."""
        if not self.row:
            return "", ""
        cls, icon, text = (("lock", "lock", LOCKED) if self.locked else ("def", "group", "팀 기본값") if not self.wins else
                           ("own", "group", "팀 이름과 같다" if self.own == self.team else f"팀 이름 {self.team}"))
        return (f'<span class="mm-tm {cls}" title="{ui.esc(by_text(self.row))}">{ui.icon(icon)}<span>{ui.esc(text)}</span></span>', text)

    def section(self):
        """⋯ 의 팀 구획(가름선 포함) — 팀 관리자에게만. 항목은 늘 다 그리고 `hidden` 으로 가른다(걸고 푼 뒤 화면 스크립트가 바꿔 세운다)."""
        if not self.admin:
            return ""
        off = "" if self.row else " hidden"
        st = f'{"잠금" if self.locked else "팀 기본값"} 「{ui.esc(self.team)}」' if self.row else ""
        no = "" if self.key else ' aria-disabled="true"'
        why = "" if self.key else f'<span class="mi-why">{TOO_LONG}</span>'
        return (f'<hr><div class="tm-mi"><p class="tm-mh">{teamset_view.REACH}</p><span class="tm-st"{off}>{st}</span>'
                f'<button type="button" class="mi" data-ts="set"{no}>{"팀 값 바꾸기" if self.row else "팀에 걸기"}</button>{why}'
                f'<button type="button" class="mi" data-ts="clear"{off}>팀에서 풀기</button></div>')


def seat(ctx, kind, ident, own):
    """팀 밖 화면이면 None — 부르는 쪽은 그때 아무것도 더 그리지 않는다."""
    return None if ctx is None else Seat(ctx, kind, ident, own)


def _place(side):
    """띠에 적는 자리 `(글, 공장 이름이 있나)` — 화면 `「Git」`, 묶음 `「챙기기」 묶음`, 내가 더한 묶음."""
    fac = teamnames.factory_of(*side)
    if fac is None:
        return "내가 더한 묶음", False
    return f"「{fac}」" + (" 묶음" if side[0] == "group" else ""), True


def _band(value, team, other, said, link):
    ids = json.dumps([value.casefold(), *team, *other], ensure_ascii=False, separators=(",", ":"))
    return (f'<p class="mm-warn" role="status" data-tclash="{ui.esc(ids)}">{ui.icon("warning")}'
            f'<span class="txt">이름 「{ui.esc(value)}」{mymenu._iga(value)} 둘이다 — {ui.esc(said)}</span>{link}</p>')


def bands(ctx, mine, here):
    """팀 이름이 든 겹침의 띠 `(HTML, 겹친 자리 모음)` — 저장을 막지 않는다(막는 띠는 `mymenu_page._clash_bands`). `mine` 은 내가 지은 이름과의 겹침
    `[(글, 팀 쪽, 내 쪽)]`, `here` 는 이 화면에 행이나 머리가 있는 자리다. 팀과 공장, 팀과 팀의 겹침은 팀원이 못 고치니 관리자에게만 선다.
    표지 `data-tclash` 는 `[글(소문자로 접은 꼴), 팀 쪽 갈래, 팀 쪽 열쇠, 다른 쪽 갈래, 다른 쪽 열쇠]` 다."""
    if ctx is None:
        return "", set()
    out, dup, seen = [], set(), set()

    def fresh(value, a, b):
        sig = (value.casefold(), frozenset((a, b)))
        if sig in seen:
            return False
        seen.add(sig)
        dup.update((a, b))
        return True
    page = "/settings/menu"
    for value, team, own in mine:
        if fresh(value, team, own):
            (at, _), (to, known) = _place(team), _place(own)
            href = f"{page}?rename={urllib.parse.quote(own[1], safe='')}" if own[0] == "name" else "#mm-tools"
            out.append(_band(value, team, own, f'팀이 {at}에, {"내가" if known else "나는"} {to}에 붙였다',
                             f'<a class="mm-fix" href="{ui.esc(ui.addr(href))}" data-act="tfix">내 이름 바꾸기</a>'))
    for value, team, other, both in teamnames.team_clashes(ctx) if ctx["admin"] else ():
        if team in here and fresh(value, team, other):
            at, to, fac = _place(team)[0], _place(other)[0], teamnames.factory_of(*team)
            said = (f'팀이 {at}{mymenu._iga(at if at.endswith("묶음") else fac, "과", "와")} {to}에 붙였다' if both else
                    f"팀이 {at}에 붙였고 {to}의 공장 이름도 같다")
            href = f"{page}?at={urllib.parse.quote(teamnames.key_of(*team), safe='')}"
            out.append(_band(value, team, other, said, f'<a class="mm-fix" href="{ui.esc(ui.addr(href))}" data-ts="set">팀 값 바꾸기</a>'))
    return "".join(out), dup


# ── 걸고 풀기 ─────────────────────────────────────────────────────────

def _seat(conn, kind, ident):
    row = teamnames.rows(conn)[kind].get(ident)
    return row and {"value": row["value"], "mode": row["mode"], "by": by_text(row)}


def _answer(msg="", *, ok=False, prev=None, seat=None, **kw):
    return {"ok": ok, "msg": msg, "prev": prev, "seat": seat, **kw}


def _press(conn, kind, ident, key, form):
    """`set`·`clear` 한 번 → `(코드, 답)`. 거절하면 팀 서버를 부르지 않는다."""
    undo = (form.get("undo") or [""])[0] == "1"
    if (form.get("act") or [""])[0] == "clear":
        why = teamnames.refuse_back(conn, kind, ident, None)
        if why:
            return 200, _answer(why, clash=True, seat=_seat(conn, kind, ident))
        out = teamset.clear_team(conn, key)
    else:
        mode = (form.get("mode") or [""])[0]
        if mode not in teamset.MODES:
            return 400, _answer("모르는 방식이다", seat=_seat(conn, kind, ident))
        try:
            value = mymenu.norm_name((form.get("value") or [""])[0])
        except ValueError as e:
            return 400, _answer(str(e), bad=str(e), seat=_seat(conn, kind, ident))
        why = (teamnames.refuse_shape if undo else teamnames.refuse)(conn, kind, ident, value)
        if why:
            return 400, _answer(why, bad=why, seat=_seat(conn, kind, ident))
        why = undo and teamnames.refuse_back(conn, kind, ident, value)
        if why:
            return 200, _answer(why, clash=True, seat=_seat(conn, kind, ident))
        out = teamset.set_team(conn, key, value, mode, label=f"{HEAD_WORD[kind]} · {teamnames.factory_of(kind, ident)}",
                               shown=value, note="")
    if out["ok"]:
        teamset.warm()
    return 200, _answer(out["msg"], ok=out["ok"], prev=out["prev"], seat=_seat(conn, kind, ident))


def handle(form):
    """`POST /settings/team` 의 이름 갈래 → `(코드, 답 사전)`."""
    kind, ident, act = ((form.get(k) or [""])[0] for k in ("kind", "key", "act"))
    if kind not in teamnames.HEADS:
        return 400, _answer("모르는 갈래다")
    if act not in ACTS:
        return 400, _answer("모르는 동작이다")
    if teamnames.factory_of(kind, ident) is None:
        return 400, _answer(f"모르는 {teamnames.WORDS[kind]}이다")
    key = teamnames.key_of(kind, ident)
    if key is None:
        return 400, _answer(TOO_LONG)
    try:
        conn = tracker.connect()
        try:
            if act == "see":
                return 200, _answer(ok=True, seat=_seat(conn, kind, ident))
            return _press(conn, kind, ident, key, form)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 503, _answer(f"저장 실패: {e}")
