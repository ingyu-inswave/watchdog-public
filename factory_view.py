"""설정 화면의 공장값 몫(이슈 #20509) — 칸의 공장값 줄, ⋯ 의 공장값 구획, 「공장값 바꾸기」 카드, 그리고 `POST /settings/factory`.

무엇을 담을 수 있고 담은 뒤 무엇이 달라졌는지는 `factory_basket` 이 정하고 여기서는 그리기와 받기만 한다. 그리는 글의 정본은 시안
`specs/2026-12-21-20509-factory-values-mockups/decisions.md` 2~4절이고 15절이 앞 절을 이긴다. 「공장값 따르기」와 「되돌리기」는 모든
관제소에 서고, 담기와 카드는 발행하는 관제소(site `[publish] repo_dir`)에만 선다. 비밀값 칸은 줄도 구획도 없고 답에도 안 실린다.

화면 쪽은 `web/factory.js` 다. 단추는 `data-fa`(하는 일)만 들고, 어느 칸인지는 감싼 자리가 말한다 — 공장값 줄은 칸 줄의 `data-at`,
구획(`.fac-mi`)과 카드의 `tr` 은 `data-kind`·`data-k`, 올린 벌은 `data-iid` 다.

`POST /settings/factory`(폼, 토큰) — `act`:

| act | 칸 | 하는 일 | 누구 |
|---|---|---|---|
| `follow` | `key` `value` | 내 값을 지우고 공장값을 따른다. `value` 는 화면이 누를 때 쥔 내 값이다(없어도 된다) | 모두 |
| `unfollow` | `key` `value` | 앞 내 값을 되돌린다 | 모두 |
| `see` | `key` | 바꾸지 않고 칸 줄만 다시 그린다 | 모두 |
| `put` `cancel` | `kind` `key` | 담기, 담기 취소. 내 메뉴 고치기의 `put` 은 화면에 보인 저장된 이름 `seen` 을 싣는다 | 발행 |
| `forget` | `iid` | 닫힌 벌 지우기 | 발행 |
| `card` | | 카드만 다시 그린다 | 발행 |

답은 언제나 `{"ok","msg","row","prev","card","n","cell"}` 이고 해당이 없는 칸은 None 이다(`_EMPTY`). `row` 는 화면이 그리는 칸 줄과, `card` 는
화면이 그리는 카드와 글자까지 같다. `cell` 은 이름·묶음의 `{"mi": 구획 HTML, "fb": 이름 곁 글(HTML 아님)}` 이다."""
import sqlite3
import time
import urllib.parse
from collections import namedtuple

import auth
import defaults
import factory_basket as fb
import pace
import teamset
import teamset_notes
import teamset_view
import tracker
import ui

PATH = "/settings/factory"
CARD = "sec-factory"
TIP = "공장값으로 담기"
REACH = "모든 관제소 · 다음 업데이트부터"
UNPUT = "담기 취소"
NAME = "담은 공장값"                               # 폰 「이 화면」 칸 이름 — 여덟 자까지라 한 자리 수만 뒤에 붙는다
ACT_ICON = "factory"
TEAM_CAME = "그새 팀 기본값이 걸렸다"
MINE_MOVED = "그새 내 값이 바뀌었다"

# 화면 하나가 쓰는 공장값 사정. `pub` 발행하는 관제소인가 · `missing` 그 자리가 없나 · `basket`·`filed` 담은 것과 올린 벌(발행하지 않으면 빈
# 목록) · `res` `{열쇠: defaults.Resolved}`. 올린 벌에는 `no`(팀으로 올려 바뀐 번호를 거친, 화면에 보일 번호)를 더한다.
Ctx = namedtuple("Ctx", "pub missing basket filed res")
# 칸 하나를 그릴 자료(`settings_page._field(fc=…)`) — `menu` 는 `section` 의 글, `followed` 는 방금 따랐나
Cell = namedtuple("Cell", "ctx menu followed")


def context(conn, res=None):
    """공장값 사정 한 벌. `res` 는 이미 읽은 `{열쇠: Resolved}`(팀 사정의 `res`)이고, 없으면 여기서 읽는다."""
    pub = fb.publisher()
    if res is None:
        res = {s.key: defaults.resolve_spec(conn, s) for s in defaults.SPECS}
    filed = [dict(b, no=tracker.forward_sealed(conn, b["iid"])) for b in fb.load_filed(conn)] if pub else []
    return Ctx(pub, pub and fb.repo_missing(), fb.load(conn) if pub else [], filed, res)


# ── 조각 ──────────────────────────────────────────────────────────────

def _secret(kind, key):
    s = fb._spec(key) if kind == "spec" else None
    return s is not None and s.kind == "secret"


def _kept(ctx, kind, key):
    return next((i for i in ctx.basket if (i["kind"], i["key"]) == (kind, key)), None)


def _filed_no(ctx, kind, key):
    """올렸고 아직 공장값이 아닌 칸의 이슈 번호(새 벌 먼저) — 없으면 None."""
    return next((b["no"] for b in ctx.filed if any((i["kind"], i["key"]) == (kind, key) for i in b["items"])), None)


def _current(ctx, conn, kind, key):
    if kind == "spec" and key in ctx.res:
        return fb.canon(defaults.spec(key), ctx.res[key].raw)
    return fb.current_of(conn, kind, key)


def _q(kind, key, raw):
    return f"「{ui.esc(teamset_view._clip(fb.shown(kind, key, raw)))}」"


def _josa(kind, key, raw):
    return teamset_notes._josa(fb.shown(kind, key, raw), "을", "를")


def _btn(act, label, more=""):
    return f'<button type="button" class="tm-x" data-fa="{act}"{more}>{label}</button>'


def _issue(no):
    return f'<a href="{ui.base()}/issues/{no}">#{no}</a>'


def _where(kind, key):
    return f' data-kind="{kind}" data-k="{ui.esc(key)}"'


# ── 칸의 공장값 줄 ────────────────────────────────────────────────────

def _line(cls, icon, text, btn, role=""):
    return (f'<div class="meta set-fac{cls}"><span class="fac-t"{role}>{ui.icon(icon) + "<span>" + text + "</span>" if icon else text}</span>'
            f'{btn}</div>')


def _back(s, own):
    """되돌리기가 그대로 되보낼 글 — 저장 게이트가 안 받는 옛 글이면 고른 꼴로 바꾼다."""
    return own if defaults.team_accepts(s, own) else fb.canon(s, own)


def _own(s, own):
    """「공장값 따르기」가 드는 내 값 — 답이 끊겨도 화면이 되돌릴 값을 쥐고 있게. 비밀값 칸에는 줄이 없어 여기까지 안 온다."""
    return f' data-own="{ui.esc(_back(s, own))}"'


def line(ctx, s, fac, *, followed=False):
    """도움말 밑 공장값 줄 — 위에서부터 맞는 첫 상태 하나. `fac` 은 `settings_page._factory_line` 의 글(공장값과 같으면 빈 글)이다.
    단추가 없는 줄은 옛 `<p class="meta set-fac">` 그대로다. 「공장값 따르기」는 내 값을 지우면 정말 공장값이 듣는 칸(팀 값이 없는 칸)에만 선다."""
    if s.kind == "secret":
        return ""
    done = ' role="status"'
    if followed:
        return _line(" done", "check_circle", "공장값을 따른다", _btn("unfollow", "되돌리기"), done)
    r, item, no = ctx.res[s.key], _kept(ctx, "spec", s.key), _filed_no(ctx, "spec", s.key)
    if item or no:
        import settings_page
        base = f"공장값 {ui.esc(fac or settings_page._factory_text(s))}"
        if item is None:
            return f'<p class="meta set-fac">{base} · 이슈로 올렸다 {_issue(no)}</p>'
        new = item["new"]
        said = "담았다" if fb.canon(s, r.raw) == new else f'{_q("spec", s.key, new)}{_josa("spec", s.key, new)} 담았다'
        return _line(" done", "check_circle", f"{base} · {said}", _btn("cancel", UNPUT), done)
    if not fac:
        return ""
    if r.own is not None and r.team is None:
        return _line("", "", f"공장값 {ui.esc(fac)}", _btn("follow", "공장값 따르기", _own(s, r.own)))
    return f'<p class="meta set-fac">공장값 {ui.esc(fac)}</p>'


# ── ⋯ 의 공장값 구획과 이름 곁 글 ─────────────────────────────────────

def section(ctx, conn, kind, key, *, force=False):
    """⋯ 의 공장값 구획(`div.fac-mi`). 발행하지 않거나 비밀값이거나 공장값이 없는 묶음이면 빈 글이다. `force` 가 거짓이면 공장값과 같고
    담지 않은 칸도 빈 글이다. `data-cur` 는 서버가 본 지금 값(고른 꼴)이라 화면이 저장 전 값과 견준다."""
    if not ctx.pub or _secret(kind, key):
        return ""
    fac, item = fb.factory_of(kind, key), _kept(ctx, kind, key)
    if fac is None:
        return ""
    cur = _current(ctx, conn, kind, key)
    if cur == fac and item is None and not force:
        return ""
    head = f'<div class="fac-mi"{_where(kind, key)} data-cur="{ui.esc(cur)}"><p class="tm-mh">{REACH}</p>'
    if item is not None and item["new"] == cur:
        return head + f'<button type="button" class="mi" role="menuitem" data-fa="cancel">{UNPUT}</button></div>'
    why, off = fb.why_not(conn, kind, key), ""
    if why:
        # 늘 못 담는 칸은 표지를 하나 더 단다 — 화면이 저장 전에 「저장한 뒤에 담는다」로 바꾸지 않게(저장해도 못 담는다)
        off, sub = ' aria-disabled="true"' + (" data-lock" if fb.locked_why(kind, key) else ""), ui.esc(why)
    else:
        import factory_issue
        old = item["new"] if item is not None else fac
        sub = (f'{"담은 " if item is not None else ""}{_q(kind, key, old)}{_josa(kind, key, old)} '
               f'{_q(kind, key, cur)}{factory_issue.ro(fb.shown(kind, key, cur))}')
    sid = ui.esc(f"fa-{kind}-{key}")
    return (head + f'<button type="button" class="mi" role="menuitem" data-fa="put"{off} aria-describedby="{sid}">{TIP}</button>'
            f'<p class="mi-sub" id="{sid}">{sub}</p></div>')


def part(ctx, conn, kind, key):
    """내 메뉴 고치기의 ⋯ 에 서는 구획 — 발행하는 관제소에서는 늘 그린다. 공장 이름 그대로이고 담지 않았으면 `data-same` 을 달아 접어 둔다:
    저장 전에 이름을 고치면 화면(`web/mymenu.js` `facFold`)이 펴서 까닭을 말한다. 처음 그리는 글과 답(`cell.mi`)이 이 함수 하나에서 나온다."""
    sec = section(ctx, conn, kind, key, force=True)
    if not sec or section(ctx, conn, kind, key):
        return sec
    return sec.replace('<div class="fac-mi"', '<div class="fac-mi" data-same hidden', 1)


def mark(ctx, conn, kind, key):
    """이름 곁 글 — HTML 이 아니라 글이다(쓰는 쪽이 이스케이프한다). 담지도 올리지도 않았으면 빈 글."""
    item, no = _kept(ctx, kind, key), _filed_no(ctx, kind, key)
    if item is not None:
        new = item["new"]
        if new == _current(ctx, conn, kind, key):
            return "담았다"
        return f"「{teamset_view._clip(fb.shown(kind, key, new))}」{_josa(kind, key, new)} 담았다"
    return "" if no is None else f"이슈로 올렸다 #{no}"


# ── 「공장값 바꾸기」 카드 ────────────────────────────────────────────

def count(conn):
    """올릴 수 — 절 목록, 폰 칸, 답의 `n`."""
    return len(fb.ready(conn))


def act(n):
    """폰 「이 화면」 칸."""
    return ("fac", f"{NAME} {n}" if 1 <= n <= 9 else NAME, ACT_ICON, "fac")


def _item_rows(conn, item):
    kind, key = item["kind"], item["key"]
    fac, notes, name = fb.factory_of(kind, key), fb.notes(conn, item), ui.esc(fb.cell_name(kind, key))
    where, drop = _where(kind, key), _btn("cancel", UNPUT, f' aria-label="{name} {UNPUT}"')
    to = f"?at={urllib.parse.quote(key)}" if kind == "spec" else "/menu"
    cell = name if fac is None else f'<a href="{ui.base()}/settings{ui.esc(to)}">{name}</a>'
    now = "" if fac is None else ui.esc(teamset_view._clip(fb.shown(kind, key, fac)))
    new = ui.esc(teamset_view._clip(fb.shown(kind, key, item["new"])))
    off = "" if all(n.up for n in notes) else ' class="off"'
    out = (f'<tr{off}{where}><td class="c-n">{cell}</td><td class="c-o">{now}</td><td class="c-v">{new}</td>'
           f'<td class="c-x">{drop}</td></tr>')
    for n in notes:
        icon, cls, tail = ("warning_amber", "", "") if n.up else ("report_problem", " no", " · 안 올린다")
        out += (f'<tr class="why"{where}><td colspan="4"><span class="fw{cls}">{ui.icon(icon)}<span>{ui.esc(n.text)}{tail}</span></span>'
                + (_btn(n.act, "지금 값으로 바꾸기") if n.act else "") + "</td></tr>")
    return out


def _batch(conn, b):
    if fb.closed(conn, b["iid"]):
        return (f'<p class="fc-p fc-filed num shut" data-iid="{b["iid"]}">{ui.icon("report_problem")}<span>이슈가 닫혔다 {_issue(b["no"])}'
                f' · 아직 공장값이 아니다</span>{_btn("forget", "지우기")}</p>')
    said = " · ".join(x for x in (f'{len(b["items"])}건', teamset_view.when(b["at"])) if x)
    return (f'<p class="fc-p fc-filed num" data-iid="{b["iid"]}">{ui.icon("check_circle")}<span>이슈로 올렸다 {_issue(b["no"])}'
            f' · {ui.esc(said)} · 아직 공장값이 아니다</span></p>')


def card(ctx, conn, n_diff):
    """담은 것과 올린 벌 — 발행하지 않으면 빈 글. `n_diff` 는 비었을 때 단추가 말하는 「공장값과 다른 칸」 수다. 찾기 속성은
    `settings_page.factory_card` 가 단다. `data-fkeep` 은 「공장값과 다름」으로 거르는 동안에도 남는다는 표지다(`web/settingsfind.js`)."""
    if not ctx.pub:
        return ""
    import settings_page
    top = (f'<p class="fc-p warn">{ui.icon("warning_amber")}<span>발행 자리가 없다 — site.toml [publish] repo_dir</span></p>'
           if ctx.missing else "")
    filed = "".join(_batch(conn, b) for b in ctx.filed)
    if not ctx.basket:
        body = (f'{filed}<div class="fc-foot"><span class="fc-e">담은 공장값이 없다</span>'
                f'<button type="button" class="btn ghost" data-fa="diff">공장값과 다른 칸 {n_diff}개 보기</button></div>')
    else:
        n = count(conn)
        body = (f'<p class="fc-p meta">{settings_page.card_lead(CARD)}</p>'
                '<table class="ftab"><thead><tr><th>칸</th><th>지금 공장값</th><th>새 공장값</th><th><span class="srlive">하는 일</span></th></tr></thead>'
                f'<tbody>{"".join(_item_rows(conn, i) for i in ctx.basket)}</tbody></table>{filed}'
                f'<div class="fc-foot"><button type="button" class="btn ghost" data-fa="file"{"" if n else " disabled"}>'
                f'{f"이슈로 올리기 {n}건" if n else "올릴 것이 없다"}</button></div>')
    return (f'<div class="card" id="{CARD}" data-fkeep><div class="card-head"><span class="card-title">공장값 바꾸기</span></div>'
            f'{top}{body}</div>')


# ── 보내기 ────────────────────────────────────────────────────────────

MINE = ("follow", "unfollow", "see")                 # 모든 관제소
KEEP = ("put", "cancel", "forget", "card")           # 발행하는 관제소
_EMPTY = {"row": None, "prev": None, "card": None, "n": None, "cell": None}


def refused(msg):
    """못 했다는 답 — 다시 그린 것이 하나도 없다."""
    return {"ok": False, "msg": msg, **_EMPTY}


def _answer(conn, ok, msg="", *, kind="", key="", prev=None, followed=False):
    """지금 DB 로 다시 그린 답. 없어진 칸과 비밀값 칸에는 줄이 없다(비밀값의 줄은 끝 네 자를 보인다)."""
    import settings_page
    out = {"ok": ok, "msg": msg, **_EMPTY, "prev": prev}
    if kind == "spec":
        if fb._spec(key) is not None and not _secret(kind, key):
            out["row"] = settings_page.row_html(conn, key, followed=followed) or None
    elif kind:
        ctx = context(conn, {})
        out["cell"] = {"mi": part(ctx, conn, kind, key), "fb": mark(ctx, conn, kind, key)}
    if fb.publisher():
        out["card"], out["n"] = settings_page.factory_card(conn), count(conn)
    return out


def _follow(conn, s, user, seen):
    """내 값을 지운다 → `(답 코드, 까닭, 되돌릴 내 값)`. 읽고 지우기를 한 쓰기 자물쇠 안에서 한다 — 그 사이 콘솔 스레드가 팀 값을 받으면
    공장값이 아니라 팀 값이 걸린다. `seen` 은 화면이 누를 때 쥔 내 값이다(None 이면 안 실었다). 지금 내 값이 그것과 다르면 다른 창이 새로 저장한
    것이라 안 지운다. 내 값이 이미 없으면 앞 요청이 지웠고 답만 끊긴 것이라 `seen` 이 되돌릴 값이다."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        r = defaults.resolve(conn, s.key, user)
        if r.team is not None:
            return 409, teamset_view.LOCKED if r.src == "lock" else TEAM_CAME, None
        if r.own is None:
            return 200, "", seen if seen is not None and defaults.team_accepts(s, seen) else None
        own = _back(s, r.own)
        if seen is not None and own != seen:
            return 409, MINE_MOVED, None
        defaults.follow_team(conn, s.key, user)      # 여기서 커밋한다
    except defaults.Locked:
        return 409, teamset_view.LOCKED, None
    finally:
        if conn.in_transaction:
            conn.rollback()
    return 200, "", own


def _unfollow(conn, s, user, value):
    """앞 내 값을 되돌린다 → `(답 코드, 까닭)`. 따른 뒤 다른 창이 새 값을 저장했으면 덮지 않는다."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        r = defaults.resolve(conn, s.key, user)
        if r.src != "lock" and r.own is not None and _back(s, r.own) != value:
            return 409, MINE_MOVED
        defaults.put(conn, s.key, value, user)       # 여기서 커밋한다
    except defaults.Locked:
        return 409, teamset_view.LOCKED
    finally:
        if conn.in_transaction:
            conn.rollback()
    return 200, ""


def _mine(conn, do, s, form):
    if do == "see":
        return 200, _answer(conn, True, kind="spec", key=s.key)
    user, old = auth.acting_user(), defaults.get(conn, "launch.pace")
    value, own = (form.get("value") or [None])[0], None
    if do == "follow":
        code, msg, own = _follow(conn, s, user, value)
        if code == 200 and own is None:              # 이미 따르고 있다(다른 창에서 먼저 눌렀다)
            return 200, _answer(conn, True, kind="spec", key=s.key)
    elif value is None or not defaults.team_accepts(s, value):
        return 400, refused("고를 수 있는 값이 아니다")
    else:
        code, msg = _unfollow(conn, s, user, value)
    if code != 200:
        return code, _answer(conn, False, msg, kind="spec", key=s.key)
    # 뒷일 둘은 `teamset_view.handle` 과 같다 — 설정에 기댄 캐시, 처리량 단계의 손 줄
    teamset.warm(find=s.key.startswith("search.find."))
    pace.note_hand(conn, old, defaults.get(conn, "launch.pace"), now=time.time(), why=pace.SETTINGS_WHY)
    return 200, _answer(conn, True, kind="spec", key=s.key, prev=None if own is None else {"value": own}, followed=own is not None)


def _keep(conn, do, kind, key, seen):
    if kind not in fb.KINDS or not key:
        return 400, refused("모르는 칸이다")
    if do == "put":
        try:
            fb.put(conn, kind, key, seen)
        except fb.Refused as e:
            if e.why == fb.RENAMED:                  # 구획을 새로 주면 옛 이름이 「저장 전」으로 읽혀, 저장해서 새 이름을 덮으라는 말이 된다
                return 409, refused(e.why)
            return (400, refused("모르는 칸이다")) if e.why == fb.GONE else (409, _answer(conn, False, e.why, kind=kind, key=key))
    elif not fb.drop(conn, kind, key) and (fb.factory_of(kind, key) is None or _secret(kind, key)):
        return 400, refused("모르는 칸이다")          # 담겨 있던 칸은 없어졌어도 거둔다
    return 200, _answer(conn, True, kind=kind, key=key)


def _forget(conn, text):
    if not (text.isascii() and text.isdigit() and len(text) < 16):
        return 400, refused("모르는 이슈다")
    iid = int(text)
    if any(b["iid"] == iid for b in fb.load_filed(conn)) and not fb.closed(conn, iid):
        return 409, _answer(conn, False, "이슈가 아직 열려 있다")
    fb.forget(conn, iid)
    return 200, _answer(conn, True)


def handle(form):
    """`POST /settings/factory` → `(코드, 답 사전)`. 토큰은 부르는 쪽이 이미 쟀다. 폼은 빈 값까지 읽은 것이다(글 칸의 빈 글도 값이다)."""
    do, kind, key = ((form.get(k) or [""])[0] for k in ("act", "kind", "key"))
    if do not in MINE + KEEP:
        return 400, refused("모르는 동작이다")
    if do in KEEP and not fb.publisher():
        return 400, refused("발행하는 관제소가 아니다")
    s = fb._spec(key) if do in MINE else None
    if do in MINE and (s is None or s.kind == "secret"):
        return 400, refused("모르는 칸이다")
    try:
        conn = tracker.connect()
        try:
            if s is not None:
                return _mine(conn, do, s, form)
            if do == "forget":
                return _forget(conn, (form.get("iid") or [""])[0])
            return (200, _answer(conn, True)) if do == "card" else _keep(conn, do, kind, key, (form.get("seen") or [None])[0])
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 503, refused(f"저장 실패: {e}")
