"""설정 화면의 팀 값(이슈 #20575) — 칸의 팀 줄·⋯ 메뉴·거는 판의 자료, 화면 머리의 보기 단추와 경고 한 줄, 그리고 `POST /settings/team`.

그리는 글의 정본은 시안 `specs/2026-12-21-team-settings-20575-mockups/decisions.md` 2·3절이다. 접힌 팀 줄은 거기 적힌 고정된 글만 쓴다 —
값이나 아이디를 넣으면 280px 칸에서 줄이 접힌다(그물 `tests/test_settings_team.py`). 누가·언제와 할 일은 편 자리(`.tm-d`)에 있다.

`settings_page` 가 `context(conn)` 한 벌로 화면을 그리고, 칸마다 `row(ctx, 키)`(`Row`)를 `_field` 에 넘긴다. 팀에 안 이어진 콘솔은
`context` 가 None 이라 화면에 아무것도 안 는다. 여닫기·판·보내기는 `web/teamset.js` 다.

`POST /settings/team`(폼, 토큰) — `kind`, `key`, `act`, `value`, `mode`, `confirm`, `undo`. `kind` 가 없거나 `spec` 이면 설정 칸이고 아래 표다.
`name`·`group`(메뉴·묶음 이름, 이슈 #20622)은 `teamnames_view` 가 받는다(답의 꼴도 다르다).

| act | 하는 일 |
|---|---|
| `set` | 팀에 건다(`teamset.set_team`). 못 받는 값은 400 과 `bad`(칸 밑에 설 까닭), 확인받는 칸인데 `confirm=1` 이 없으면 400 |
| `clear` | 팀에서 푼다 |
| `own` | 지금 팀 기본값을 내 값으로 굳힌다(이 콘솔에만) |
| `follow` | 내 값을 지우고 팀 기본값을 따른다(이 콘솔에만) |
| `see` | 아무것도 안 바꾸고 지금 줄만 다시 그린다(고르면 바로 걸리는 칸이 남은 뒤) |

답은 JSON `{"ok","msg","row","prev"}` 다. `row` 는 다시 그린 칸 줄이고 `prev` 는 서버가 낸 바로 앞 행(화면의 「되돌리기」가 쓴다)이다. `undo=1` 은
되돌리기라 건 뒤 줄을 다시 세우지 않는다. 관리자인지는 팀 서버가 가린다 — 여기서는 미리 막지 않는다. 팀 서버가 거절했거나 안 닿으면 200 에
`ok` 거짓이고 `msg` 는 까닭만이다(머리 「걸지 못했다 — 」는 화면이 붙인다)."""
import datetime
import json
import sqlite3
import time
from collections import namedtuple

import auth
import defaults
import teamset
import teamset_notes
import tracker
import ui

PATH = "/settings/team"
VIEW_LABEL = "팀이 정한 칸"
LOCKED = "팀이 잠갔다"
CLIP = 60                                          # 편 자리·메뉴·판의 값 글 — 온 글은 설정 칸에서 본다
# 폰 「이 화면」 칸(`ui.page(acts=…)`) — 이름은 여덟 자까지라 시안의 「팀이 정한 칸만 보기」를 보기 단추와 같은 글로 줄였다
ACT_TEAM = ("team", VIEW_LABEL, "group", "team")
ACT_PORTAL = ("portal", "포털 목록", "open_in_new", "portal")

# 칸 하나의 팀 사정 — `r` 은 `defaults.Resolved`, `admin` 은 여기서 걸 수 있나, `undo` 는 방금 걸거나 푼 앞 행(없었으면 빈 사전, 방금 한 일이
# 없으면 None), `refused` 는 저장이 거절한 적은 글(없으면 None)
Row = namedtuple("Row", "r admin undo refused")


def _year():
    return str(datetime.date.today().year)


def when(at):
    """때 — 올해면 월-일 시각, 지난해면 연도까지."""
    at = str(at or "").replace("T", " ")
    return at[5:16] if at[:4] == _year() else at[:16]


def warn_line(conn, now=None):
    """화면 머리의 경고 한 줄 — 끊김이 10분(`teamsync.WARN_DOWN_SEC`)을 넘었거나 거절됐거나 관제소 판이 낮을 때만. 성하면 빈 글이다.
    끊김은 `team.down_until` 이 지났어도 센다 — 다시 부르기 직전마다 그 때가 지나 글이 깜빡인다."""
    import teamsync as ts
    if ts.is_copy(conn):
        return ""
    st, pull = ts.setting(conn, "team.state"), ts.setting(conn, "team.last_pull")
    tail = f" · {when(pull)} 에 받은 값" if pull else ""
    if st == "refused":
        return "팀 서버가 연결을 거절했다" + tail
    if st == "upgrade":
        return "업데이트해야 새 팀 값을 받는다"
    if not (ts.setting(conn, "team.down_until") or ts.setting(conn, "team.down_tries")):
        return ""
    last = max(pull, ts.setting(conn, "team.last_push"))
    try:
        if last and ts.plus(last, ts.WARN_DOWN_SEC) >= ts.now_str(now):
            return ""
    except ValueError:                             # 시각 꼴이 깨졌다 — 얼마나 끊겼는지 모르니 경고로 본다
        pass
    return "팀 서버에 닿지 않는다" + tail


def context(conn):
    """화면 하나가 쓰는 팀 사정 — 합류 안 했거나 떠났으면 None."""
    import teamapi
    import teamrange
    if not teamrange.joined(conn) or tracker.setting_get(conn, "team.state", "") == "left":
        return None
    admin = teamset.can_set(conn)
    return {"admin": admin, "res": defaults.resolve_all(conn), "warn": warn_line(conn),
            "portal": teamapi.url().rstrip("/") + "/settings" if admin and teamapi.url() else ""}


def row(ctx, key, *, undo=None, refused=None):
    return None if ctx is None else Row(ctx["res"][key], ctx["admin"], undo, refused)


# ── 칸 줄의 조각 ──────────────────────────────────────────────────────

def _clip(text):
    return text if len(text) <= CLIP else text[:CLIP] + "…"


def _q(s, raw):
    return f"「{ui.esc(_clip(teamset_notes.shown(s, raw)))}」"


def _btn(act, label, tip=""):
    return f'<button type="button" class="tm-x" data-ts="{act}"{ui.tip(tip)}>{label}</button>'


def locked(tm):
    return tm is not None and tm.r.src == "lock"


def value_text(s, tm):
    """잠긴 칸의 값 — 컨트롤 대신 서는 온 글."""
    return ui.esc(teamset_notes.shown(s, tm.r.raw))


def refused_line(s, tm):
    """저장하는 사이 잠긴 칸 — 잃은 값을 그 자리에서 말한다. 까닭은 바로 밑 팀 줄이 말한다."""
    if tm is None or tm.refused is None:
        return ""
    return (f'<p class="set-err" role="alert">{ui.icon("report_problem")}'
            f'<span>저장하지 않았다 — {_q(s, tm.refused)}</span></p>')


def line(s, tm):
    """칸의 팀 줄 — 늘 한 줄이고 상태만 말한다. 줄 전체가 펼침 단추다. 팀 값이 없고 방금 한 일도 없으면 빈 글."""
    if tm is None:
        return ""
    t, own, did = tm.r.team, tm.r.own, ""
    change = _btn("set", "팀 값 바꾸기") if tm.admin else ""
    name = "tm-" + defaults.form_name(s.key)
    if tm.undo is not None:
        cls, icon, tip = "done", "check_circle", ""
        head = "팀에서 풀었다" if t is None else "잠금으로 걸었다" if t["mode"] == "lock" else "팀 기본값으로 걸었다"
        was = tm.undo.get("shown") or (teamset_notes.shown(s, tm.undo["value"]) if tm.undo.get("value") is not None else "")
        notes = [f'전 팀 값 「{ui.esc(_clip(was))}」{" · 잠금" if tm.undo.get("mode") == "lock" else ""}' if tm.undo else "전 팀 값 없음",
                 "켜진 관제소는 30초쯤 안에 받는다"]
        acts = change if t else ""
        did = _btn("undo", "되돌리기")
    elif t is None:
        return ""
    else:
        by = " · ".join(x for x in (f'팀 관리자 {t["by"]}'.strip(), when(t["at"])) if x)
        tip, notes = by, [ui.esc(by)]
        if t["mode"] == "lock":
            cls, icon, head, acts = "lock", "lock", LOCKED, change
            if own is not None and defaults.coerce_spec(s, own) != tm.r.value:
                notes.append(f"내 값 {_q(s, own)} — 풀리면 돌아온다")
        elif own is not None:
            same = defaults.coerce_spec(s, own) == defaults.coerce_spec(s, t["value"])
            cls, icon, head = "own", "group", "내 값 · 팀과 같다" if same else "내 값 · 팀과 다르다"
            if not same:
                notes.insert(0, f'팀 기본값 {_q(s, t["value"])}')
            acts = _btn("follow", "팀 기본값 따르기", "바로 저장된다") + change
        else:
            cls, icon, head = "def", "group", "팀 기본값"
            acts = _btn("own", "이 값을 내 값으로", "바로 저장된다") + change
    role = ' role="status"' if tm.undo is not None else ""
    return (f'<div class="tm {cls}"><div class="tm-l"><button type="button" class="tm-b" data-ts="fold" aria-expanded="false" aria-controls="{name}"'
            f'{ui.tip(tip)}>{ui.icon(icon)}<span class="tm-t"{role}>{head}</span>{ui.icon("expand_more")}</button>{did}</div>'
            f'<div class="tm-d" id="{name}" hidden>' + "".join(f'<p class="tm-m">{x}</p>' for x in notes)
            + (f'<p class="tm-a">{acts}</p>' if acts else "") + "</div></div>")


REACH = "팀에 이어진 관제소 · 곧바로"


def menu(s, tm, fac=""):
    """이름 옆 ⋯ — 팀 관리자에게만. 여닫기와 자리는 공용 행 메뉴(`web/rowmenu.js`)가 맡고, 폰 배치에서는 칸 위로 먼저 연다(`data-up`).
    `fac` 은 공장값 구획(`factory_view.section`, 발행하는 관제소만)이다. 있으면 팀 항목 밑에 서고 팀 관리자가 아니어도 ⋯ 가 선다. 두 일이 함께
    서면 언제 누구에게 닿는지를 구획 머리로 가른다. 비면 글자가 종전과 같다(이슈 #20509)."""
    admin = tm is not None and tm.admin
    if not (admin or fac) or defaults.per_console(s):
        return ""
    t, label = tm.r.team if admin else None, ui.esc(s.label)
    head = f'<br>{"잠금" if t["mode"] == "lock" else "팀 기본값"} {_q(s, t["value"])}' if t else ""
    item = '<button type="button" class="mi" role="menuitem" data-ts="{}">{}</button>'
    team = item.format("set", "팀 값 바꾸기" if t else "팀에 걸기") + (item.format("clear", "팀에서 풀기") if t else "") if admin else ""
    if admin and fac:
        team = f'<p class="tm-mh">{REACH}</p>{team}<hr>'
    does = " · ".join((["팀에 걸기"] if admin else []) + (["공장값으로 담기"] if fac else []))
    return (f'<details class="rowmenu set-tm" data-up><summary aria-label="{label} — {does} 메뉴"{ui.tip(does)}>{ui.icon("more_horiz")}</summary>'
            f'<div class="rmenu" role="menu"><p class="tm-mh"><b>{label}</b>{head}</p>{team}{fac}</div></details>')


def _norm(s, raw):
    """값을 판과 견줄 글로 — 켬·끔은 `1`·`0`, 수는 수 글자."""
    if s.kind == "bool":
        return "1" if defaults.coerce_spec(s, None if raw is None else str(raw)) else "0"
    return "" if raw is None else str(raw)


def attrs(s, tm, hidden=False):
    """칸 줄의 속성 — `data-ft` 는 「팀이 정한 칸」이고(감춘 칸은 안 센다), 관리자에게는 판이 읽을 지금 팀 값과 내 값(골랐으면)을 싣는다."""
    if tm is None:
        return ""
    t = tm.r.team
    out = " data-ft" if t and not hidden else ""
    if tm.admin and s.kind != "secret":
        if tm.r.own is not None:                     # 고른 적이 없으면 「내 값」도 없다 — 판이 공장값을 내 값이라 부르지 않게
            out += f' data-mine="{ui.esc(_norm(s, tm.r.own))}"'
        if t:
            out += f' data-tv="{ui.esc(_norm(s, t["value"]))}" data-tm="{t["mode"]}"'
    return out


# ── 화면 머리와 판의 자료 ─────────────────────────────────────────────

def head(ctx, *, total, n, on):
    """찾기 줄 바로 밑 — 경고 한 줄, 보기 단추 둘, 관리자가 아직 하나도 안 건 때의 안내. 단추와 안내는 늘 함께 그리고 `hidden` 으로 가른다
    (처음 걸고 마지막을 풀 때 `web/teamset.js` 가 바꿔 세운다). 아무것도 설 것이 없는 팀원 화면이면 빈 글이다."""
    if ctx is None or not (n or on or ctx["warn"] or ctx["admin"]):
        return ""
    def seg(key, pressed, label, num):
        return (f'<button type="button" class="tl-f" data-tl="{key}" aria-pressed="{"true" if pressed else "false"}">{label} '
                f'<b class="num">{num}</b></button>')
    warn = f'<p class="tl-w" role="status">{ui.icon("warning_amber")}<span>{ui.esc(ctx["warn"])}</span></p>' if ctx["warn"] else ""
    hint = (f'<p class="tl-c"{" hidden" if n or ctx["warn"] else ""}>칸 이름 옆 {ui.icon("more_horiz")} 에서 팀에 건다</p>' if ctx["admin"] else "")
    return (f'<div class="tline">{warn}<div class="tl-s" role="group" aria-label="보기"{"" if n else " hidden"}>'
            f'{seg("all", not on, "전체", total)}{seg("team", on, VIEW_LABEL, n)}</div>{hint}</div><!--/tline-->')


def tail(ctx):
    """「팀이 정한 칸」 목록 끝의 포털 링크(관리자) — 그 보기에서만 보이고(`web/settings.css`), 폰 「포털 목록」 칸이 대신 누른다."""
    if ctx is None or not ctx["portal"]:
        return ""
    return (f'<p class="t-more"><a data-pact="portal" href="{ui.esc(ui.addr(ctx["portal"]))}" target="_blank" rel="noopener">'
            '포털에서 받은 관제소 보기</a></p>')


def acts(ctx, n, on):
    """폰 「이 화면」 칸 → `(칸들, 눌린 상태)`."""
    out = ((ACT_TEAM,) if ctx and (n or on) else ()) + ((ACT_PORTAL,) if ctx and ctx["portal"] else ())
    return out, ({"team": on} if ctx and (n or on) else None)


def _notes(s):
    """확인받는 칸의 결과 문장 `{값: 문장}` — `*` 는 나머지 값이고 `{v}` 자리에 값 글이 든다. 문장이 없는 플러그인 칸은 `teamset_notes.note`
    의 대체 문장이다(조사는 값의 끝소리를 따라 `web/teamset.js` 가 `{이가}` 자리를 채운다)."""
    table = teamset_notes.ASK.get(s.key)
    if table is not None:
        return dict(table)
    return {"*": f"팀원 관제소의 「{s.label}」{teamset_notes._josa(s.label, '이', '가')} {{v}}{{이가}} 된다"}


def specs_json(ctx, skip=(), options=None):
    """거는 판이 읽는 칸 표(`#team-specs`, 관리자만) — `{키: {"l" 이름, "k" 종류, "o" 보기, "b" 폭, "u" 단위, "f" 공장값, "r" 결과 문장}}`.
    칸 설명은 그 칸 줄에서 베낀다. `skip` 은 화면에 안 세운 칸의 키다(「구동기」 카드, 이슈 #20632).
    `options` 는 세션 모델·effort 칸의 보기(`defaults.session_options`)다 — 판이 지금 값·공장값·팀 값으로 열리므로 셋을 늘 넣는다."""
    if ctx is None or not ctx["admin"]:
        return ""
    import settings_page
    out = {}
    for s in defaults.SPECS:
        if defaults.per_console(s) or s.key in skip:
            continue
        d = {"l": s.label, "k": s.kind, "f": _norm(s, s.default)}
        if s.kind == "bool":
            d["o"] = [["1", "켬"], ["0", "끔"]]
        elif s.options:
            opts = (options or {}).get(s.key, s.options)
            if s.pick:
                res = ctx["res"][s.key]
                team = (res.team["value"],) if res.team else ()
                opts = defaults.with_value(s, opts, res.value, s.default, *team)
            d["o"] = [[str(v), lb] for v, lb in opts]
        if s.kind == "int" and defaults.spec_bounds(s):
            d["b"], d["u"] = list(defaults.spec_bounds(s)), settings_page._unit(s)
        if teamset_notes.asks(s):
            d["r"] = _notes(s)
        out[s.key] = d
    return ('<script type="application/json" id="team-specs">'
            + json.dumps(out, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c") + "</script>")


# ── 보내기 ────────────────────────────────────────────────────────────

def _no(msg, code=0, **kw):
    return {"ok": False, "msg": msg, "code": code, "row": None, "prev": None, **kw}


def _set(conn, s, form):
    value, mode = (form.get("value") or [""])[0].strip(), (form.get("mode") or [""])[0]
    if mode not in teamset.MODES:
        return 400, _no("모르는 방식이다")
    if not defaults.team_accepts(s, value):
        why = defaults.reject(s.key, value) or "고를 수 있는 값이 아니다"
        return 400, _no(why, bad=why)
    if s.kind == "int":
        value = str(int(value))
    if teamset_notes.asks(s) and (form.get("confirm") or [""])[0] != "1":
        return 400, _no("확인하지 않았다")
    return 200, teamset.set_team(conn, s.key, value, mode, label=f"{dict(defaults.GROUPS).get(s.group, '')} · {s.label}",
                                 shown=teamset_notes.shown(s, value), note=teamset_notes.note(s, value))


def _mine(conn, s, act, user):
    """이 콘솔에만 하는 두 일 — 그새 잠겼으면 잠긴 줄을 다시 그려 준다."""
    try:
        if act == "follow":
            defaults.follow_team(conn, s.key, user)
        else:
            t = defaults.resolve(conn, s.key, user).team
            if t is not None:                        # 그새 풀렸으면 굳힐 값이 없다 — 지금 줄만 다시 그린다
                defaults.put(conn, s.key, t["value"], user)
    except defaults.Locked:
        return 409, _no(LOCKED)
    return 200, {"ok": True, "msg": "", "code": 200, "row": None, "prev": None}


def handle(form):
    """`POST /settings/team` → `(코드, 답 사전)`. 토큰은 부르는 쪽이 이미 쟀다. 폼은 빈 값까지 읽은 것이다(글 칸의 빈 글도 값이다)."""
    import pace
    import settings_page
    if (form.get("kind") or [""])[0] not in ("", "spec"):          # 메뉴·묶음 이름(이슈 #20622)
        import teamnames_view
        return teamnames_view.handle(form)
    act, user = (form.get("act") or [""])[0], auth.acting_user()
    try:
        s = defaults.spec((form.get("key") or [""])[0])
    except KeyError:
        return 400, _no("모르는 칸이다")
    if s.key in defaults.OWN_DOOR:
        return 400, _no("제 카드에서만 바꾼다")
    if act not in ("set", "clear", "own", "follow", "see"):
        return 400, _no("모르는 동작이다")
    try:
        conn = tracker.connect()
        try:
            if act == "see":
                return 200, {"ok": True, "msg": "", "prev": None, "row": settings_page.row_html(conn, s.key)}
            old = defaults.get(conn, "launch.pace")
            if act == "set":
                code, out = _set(conn, s, form)
            elif act == "clear":
                code, out = 200, teamset.clear_team(conn, s.key)
            else:
                code, out = _mine(conn, s, act, user)
            if not out["ok"] and code != 409:
                return code, {**out, "row": None}
            undo = (out["prev"] or {}) if act in ("set", "clear") and (form.get("undo") or [""])[0] != "1" else None
            if out["ok"]:
                teamset.warm(find=s.key.startswith("search.find."))
                # 처리량 단계의 듣는 값이 이 누름으로 바뀌었으면 손 줄을 남긴다(설정 저장과 같다)
                pace.note_hand(conn, old, defaults.get(conn, "launch.pace"), now=time.time(), why=pace.SETTINGS_WHY)
            return code, {"ok": out["ok"], "msg": out["msg"], "prev": out["prev"], "row": settings_page.row_html(conn, s.key, undo=undo)}
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 503, _no(f"저장 실패: {e}")
