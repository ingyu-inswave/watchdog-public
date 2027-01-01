"""termset_view — 설정 카드 「PC 에 붙기」(이슈 #20898, 시안 `specs/2027-01-01-pc-attach-20898-mockups/decisions.md` 판단 17~23·30·33·34).

카드 하나에 켜기, 터미널을 허락한 기기, 붙기만 하는 PC, 고르개 셋, 연 기록이 선다. 카드와 폼의 답은 여기서 짓고, 펴고 접기와 허락 받기의 걸음은
`web/termset.js` 가 맡는다. 저장 폼 밖이라 동작마다 `POST /settings/term/<일>` 로 바로 보내고, 답의 카드로 그 자리만 갈아 끼운다.

**누가 무엇을 하나**(설계서 3·4절). 기기를 허락하는 것과 기능을 켜는 것은 직접 주소에서만 한다. 문이 켜져 있으면 등록한 기기로 연 브라우저만이다
(`may_turn_on`). 문이 꺼진 관제소는 켜기까지만 되고 허락은 관제소 PC 의 터미널에서 한다. 끄기, 끊기, 목록 고치기, 시간 고르기는 도메인으로 연
화면에서도 된다. 「도메인으로 연 화면에서」는 닫기만 어디서나 되고 **도로 여는 것은 켜기와 같은 자리에서만** 한다 — 그 칸은 팀 서버 운영자와 같은 출처의 다른
앱을 막으려고 닫는 것이라, 그쪽이 열 수 있으면 막은 것이 아니다. 그래서 이 칸은 설정 저장 길이 아니라 `domain` 으로 온다(`defaults.OWN_DOOR`). 화면이 단추를 안 그리는 것과 별도로 길이 다시 잰다. 기기 허락의 걸음은 `termkeys.pair` 가 스스로 잰다.

**묻고 하는 것.** 끄기, 끊기, 지우기가 도는 셸을 함께 끝내면 어느 PC 인지 말하고 묻는다. 화면은 물을 때 말한 셸을 `held` 로 되보낸다. 그사이 다른 셸이
더 열렸으면 하지 않고 새로 말한다(`_unsaid`) — 말하지 않은 셸을 끝내지 않게.

이 브라우저가 허락한 기기인지는 서버가 모른다(기기 열쇠는 브라우저에만 있다). 「이 기기」 글은 모두 감춰 두고 브라우저가 편다."""
import contextlib
import datetime
import time

import config
import defaults
import devdoor
import linewords
import pcs
import term_view
import termcrypt
import termdoor
import termhosts
import termkeys
import tracker
import ui
from door_view import direct_href

CARD = "sec-term"
GROUP = "term"                                  # `defaults.GROUPS` 의 그룹 — 칸 넷을 이 카드가 그린다
PREFIX = "/settings/term/"
ACTIONS = ("on", "off", "drop", "save", "delete", "look", "domain")
PATHS = tuple(PREFIX + a for a in ACTIONS)
CHOICES = (("term.domain", "도메인으로 연 화면에서", "안 연다로 두면 폰과 관제소 앱에서는 터미널이 안 열린다"),
           ("term.keep_min", "창을 닫은 뒤 셸을 살려 두는 시간", "글쇠도 화면 글도 없이 이만큼 지나면 닫는다. 그 안에 열면 하던 데서 이어진다"),
           ("term.idle_min", "열어 둔 창을 안 쓰면 닫는 시간", "글쇠도 화면 글도 없을 때. 조용히 오래 도는 명령은 tmux 안에서 돌린다"))
WAYS = {"direct": "직접 주소", "domain": "도메인"}
KINDS = {"linux": "터미널", "windows": "원격 데스크톱"}
WHY = {"exit": "셸이 끝남", "user": "사람이 끝냄", "keep": "창을 닫고 시간이 지남", "idle": "안 써서 닫음", "long": "창 없이 12시간이 지남",
       "taken": "다른 기기가 넘겨받음", "device": "기기를 끊음", "off": "기능을 끔", "unreach": "안 닿음"}
OPEN = "아직 열려 있다"
LOG_DAYS, LOG_MAX = 30, 200
ALLOW_CMD = "<code>watchdog term allow</code>"


def near(relay, me):
    """터미널을 허락하는 쪽인가 — `console.Handler._term_near` 와 같은 잣대를 카드가 받은 것으로 잰다(화면만 가른다. 걸음은 그쪽이 다시 잰다)."""
    return not relay and me is not None and me.kind == "device" and devdoor.active()


def may_turn_on(relay, me):
    """기능을 켜도 되나 — 직접 주소만이고, 문이 켜져 있으면 등록한 기기만이다(통과 쿠키와 명령의 토큰은 아니다). 문이 켜졌는지 모르면 아니다."""
    try:
        return not relay and (near(relay, me) or not devdoor.active())
    except devdoor.DoorUnknown:
        return False


def _iso(t):
    return datetime.datetime.fromtimestamp(t)


def _btn(text, attrs, cls="", icon=""):
    return (f'<button type="button" class="app-btn{" " + cls if cls else ""}" {attrs}>{ui.icon(icon) if icon else ""}{text}</button>')


def _alert(attrs=""):
    """스크립트가 글을 채우는 주의 한 줄."""
    return f'<p class="tms-st wr" role="alert" {attrs} hidden>{ui.icon("report_problem")}<span></span></p>'


def _s(text, attrs=""):
    return f'<span class="tms-s"{" " + attrs if attrs else ""}>{text}</span>'


def _direct_link():
    """직접 주소의 이 카드 — 밖의 폰은 안 닿으므로 폰 꼴에서는 감춘다(CSS `data-wide`). `://` 는 도메인 길의 주소 바꿔 쓰기가 못 보게 적는다."""
    target = config.OPS_SVC_BASE.rstrip("/") + term_view.SETTINGS
    return f'<a class="app-btn" href="{direct_href(target)}" target="_blank" rel="noopener" data-wide>{ui.icon("open_in_new")}직접 주소의 설정 열기</a>'


def _door_link():
    """「등록한 기기」 카드로 — 문이 설 수 없는 관제소에는 그 카드가 없다."""
    return '<a class="app-btn" href="#sec-door">등록한 기기 보기</a>' if devdoor.can_stand() else ""


def _held(names):
    return f' data-held="{ui.esc(",".join(names))}"'


def _goes(names, head="지금 쥔 "):
    """함께 끝나는 셸을 말하는 글. 없으면 빈 글."""
    return f" {head}{ui.esc(', '.join(names))} 셸과 거기서 돌던 것도 바로 끝난다." if names else ""


# ── 켜기와 끄기 ────────────────────────────────────────────────────────────

def _switch_off(stuck, relay, me):
    text = "켜면 현황의 PC 탭과 검색 창에 「터미널」과 「원격 데스크톱」이 선다. 켜도 허락한 기기에서만 터미널이 열린다"
    act, why = "", ""
    if stuck:
        why = stuck
    elif may_turn_on(relay, me):
        act = _btn("켜기", 'data-post="on"', "pri")
    elif relay:
        why, act = '켜는 것은 직접 주소로 연 관제소에서만 한다<span data-wide>. 직접 주소는 사무실 망이나 VPN 에서만 열린다</span>', _direct_link()
    else:
        why, act = "켜는 것은 직접 주소의 문에 등록한 기기에서만 한다", _door_link()
    return (f'<div class="tms-blk"><div class="tms-line"><p class="tms-g"><b>꺼져 있다</b>{_s(text)}{_s(why) if why else ""}</p>{act}</div>'
            f'<p class="tms-s tms-tail">{term_view.LIMIT}</p></div>')


def _switch_on(shells, ask):
    names = [s["pc"] for s in shells]
    asked = ask == "off" and names
    sure = ""
    if asked:
        sure = (f'<div class="tms-cf dg" role="group" aria-label="끄기 확인"><p><b>끄면 지금 도는 셸 {len(names)}개({ui.esc(", ".join(names))})와 거기서 돌던 '
                f'것도 바로 끝난다.</b></p><div class="tms-acts">{_btn("끄기", "data-post=off" + _held(names), "dg")}{_btn("그만", "data-act=off-no")}</div></div>')
    return (f'<div class="tms-blk"><div class="tms-line"><p class="tms-g"><b class="tms-ok">{ui.icon("check_circle")}켜져 있다</b>'
            + _s("허락한 기기에서만 터미널이 열린다. 친 글은 남기지 않고 연 때와 닫은 때만 남긴다") + "</p>"
            + _btn("끄기", 'data-post="off"' + (" hidden" if asked else "")) + f"</div>{sure}</div>")


# ── 허락한 기기 ────────────────────────────────────────────────────────────

def _used(dev_id, used, held, now):
    """마지막으로 쓴 때 — 셸을 쥐고 있으면 그 셸에 글이 오간 때가 더 맞다."""
    quiet = [s["quiet"] for s in held if isinstance(s.get("quiet"), (int, float))]
    at = _iso(now - min(quiet)).isoformat() if quiet else used.get(dev_id, "")
    return f"{ui.esc(ui.ago(at, now=_iso(now)))} 씀" if at else "아직 안 씀"


def _device(d, used, shells, now, ask):
    held = [s for s in shells if s["dev"] == d["id"]]
    pcs_ = [s["pc"] for s in held]
    name, way, when = ui.esc(d["label"]), WAYS.get(d["way"], ""), ui.esc(d["created"][:16].replace("T", " "))
    asked = ask == "drop:" + d["id"]
    me = '<span data-me hidden>'
    row = (f'<div class="tms-r"><p class="tms-g"><b>{name}</b> · {way}{me} · 이 기기</span>'
           + _s(f'{when} 허락 · {_used(d["id"], used, held, now)}' + (f' · {ui.esc(", ".join(pcs_))} 셸을 쥐고 있다' if pcs_ else "")) + "</p>"
           + _btn("끊기", f'data-act="open" aria-label="{name} 끊기"' + (" hidden" if asked else "")) + "</div>")
    sure = (f'<div class="tms-cf dg" role="group" aria-label="{name} 끊기 확인" data-panel{"" if asked else " hidden"}><p><b>{name}</b>{me}(이 기기)</span>의 허락을 끊는다. '
            f'{"도메인으로" if d["way"] == "domain" else "직접 주소로"} 열고 {when} 에 허락한 기기다.{_goes(pcs_)}</p><div class="tms-acts">'
            + _btn("끊기", f'data-post="drop" data-id="{ui.esc(d["id"])}"' + _held(pcs_), "dg") + _btn("그만", 'data-act="shut"') + "</div></div>")
    return f'<li data-dev="{ui.esc(d["id"])}" data-label="{name}">{row}{sure}</li>'


def _allow_form():
    """허락하는 쪽의 상자 — 여기서는 뼈대만 그린다. 받기를 열고, 숫자를 받은 기기를 묻고, 친 숫자를 보내는 것은 스크립트다. 여섯 자리는 기기에도 안 남긴다."""
    opened = " data-rx-open" if termkeys.GATE.state()["open"] else ""
    return (f'<form class="tms-cf" data-rx{opened} hidden><p><b>새 기기를 기다리는 중</b> <span class="tms-s tms-in tms-n">· <span data-left></span> 남음</span></p>'
            f'<p role="status" data-rx-say></p>{_alert("data-rx-bad")}'
            '<div class="tms-acts tms-cd"><input class="tms-code" name="code" inputmode="numeric" autocomplete="off" maxlength="7" '
            'aria-label="새 기기 화면의 여섯 자리" placeholder="여섯 자리">'
            f'<input class="tms-dn" name="label" type="text" maxlength="{termkeys.LABEL_MAX}" autocomplete="off" aria-label="이 기기를 부를 이름" '
            'title="이 기기를 부를 이름" hidden>'
            f'<button type="submit" class="app-btn pri">허락</button>{_btn("그만", "data-act=rx-stop")}</div></form>')


def _last_row(relay, can, label):
    """목록 끝의 한 줄 — 이 화면에서 허락할 수 있는지 말한다."""
    if relay:
        head = "<b>도메인으로 연 화면이다</b>"
        text = (f'허락은 직접 주소로 연 관제소나 관제소 PC 의 터미널({ALLOW_CMD})에서만 한다'
                '<span data-wide>. 직접 주소는 사무실 망이나 VPN 에서만 열린다</span>')
        act = _direct_link()
    elif can:
        return ('<li data-self hidden><div class="tms-r"><p class="tms-g"><b>이 기기</b>는 아직 허락 전이다' + _s("직접 주소로 열었으니 바로 허락한다") + "</p>"
                + _btn("이 기기 허락", f'data-act="self" data-label="{ui.esc(label)}"') + f"</div>{_alert('data-self-bad')}</li>")
    else:
        head = "<b>이 기기로는 허락하지 못한다</b>"
        if not devdoor.can_stand():
            text = f"이 관제소에는 기기를 등록하는 문이 없다. 관제소 PC 의 터미널에서 {ALLOW_CMD} 를 친다"
        elif devdoor.active():
            text = f"직접 주소의 문에 등록한 기기가 아니다. 등록하거나 관제소 PC 의 터미널에서 {ALLOW_CMD} 를 친다"
        else:
            text = f"직접 주소의 문이 꺼져 있다. 켜거나 관제소 PC 의 터미널에서 {ALLOW_CMD} 를 친다"
        act = _door_link()
    return f'<li><div class="tms-r"><p class="tms-g">{head}{_s(text)}</p>{act}</div></li>'


def _devices(conn, relay, me, label, shells, now, ask):
    can, used = near(relay, me), termhosts.last_used(conn)
    rows = "".join(_device(d, used, shells, now, ask) for d in termkeys.devices()) + _last_row(relay, can, label)
    return ('<div class="tms-blk"><div class="tms-bh"><h3>터미널을 허락한 기기</h3>'
            + (_btn("기기 허락하기", 'data-act="rx"', icon="add") if can else "") + "</div>"
            + (_allow_form() + _alert("data-rx-end") if can else "")
            + f'<ul class="tms-lst">{rows}</ul><p class="tms-s tms-tail">밖에서 쓸 폰은 사무실에 있을 때 허락해 둔다. {term_view.LIMIT}</p></div>')


# ── 붙기만 하는 PC ─────────────────────────────────────────────────────────

def _link_form(token, p):
    """더하기(`p` 가 None)와 고치기 폼. 모든 칸이 저장된 값을 보인다. 이름은 못 바꾼다(`termhosts.save`) — 고칠 때는 글로만 선다."""
    p = p or {"name": "", "kind": "linux", "host": "", "user": "", "port": termhosts.KINDS["linux"], "memo": ""}
    name, uid = ui.esc(p["name"]), "tms-" + (ui.esc(p["name"]) or "-new")          # PC 이름은 `-` 로 시작하지 않아 안 겹친다

    def cell(key, title, hint="", more="", cls=""):
        fid = f"{uid}-{key}"
        return (f'<label for="{fid}">{title}</label><input id="{fid}" type="text" name="{key}" value="{ui.esc(str(p[key]))}" placeholder="{hint}" autocomplete="off" '
                f'autocapitalize="off" spellcheck="false"{more}{cls}><p class="tms-fe" id="{fid}-e" role="alert" hidden>{ui.icon("report_problem")}<span></span></p>')
    named = (f'<span class="tms-lb">이름</span><span>{name}<input type="hidden" name="name" value="{name}"></span>' if name
             else cell("name", "이름", "영문 소문자, 숫자, -", ' maxlength="24"'))
    kinds = "".join(f'<label><input type="radio" name="kind" value="{k}"{" checked" if k == p["kind"] else ""}>{t}</label>'
                    for k, t in (("linux", "리눅스(터미널)"), ("windows", "윈도우(원격 데스크톱)")))
    return (f'<form class="tms-cf" method="post" action="{ui.esc(ui.addr(PREFIX + "save"))}" data-panel data-for="{name}" data-draft="term-pc:{name}" hidden>'
            f'<input type="hidden" name="token" value="{ui.esc(token)}"><input type="hidden" name="old" value="{name}"><div class="tms-frm">{named}'
            f'<span class="tms-lb" id="{uid}-kind">종류</span><div class="tms-op" role="group" aria-labelledby="{uid}-kind">{kinds}</div>'
            + cell("host", "주소", "호스트 이름이나 IP") + cell("user", "사용자", "안 적어도 된다")
            + cell("port", "포트", more=' inputmode="numeric" maxlength="5"', cls=' class="tms-po tms-n"')
            + cell("memo", "메모", "안 적어도 된다", f' maxlength="{termhosts.MEMO_MAX}"')
            + f'</div>{_s("비밀번호와 키는 여기서 받지 않는다. 비밀번호를 묻는 PC 는 터미널 안에서 친다.")}{_alert("data-bad")}'
            f'<div class="tms-acts"><button type="submit" class="app-btn">{"저장" if name else "더하기"}</button>{_btn("그만", "data-act=shut")}'
            + (_btn("지우기…", 'data-act="del"', "dg far") if name else "") + "</div></form>")


def _link(token, p, live, ask):
    name, asked = ui.esc(p["name"]), ask == "del:" + p["name"]
    place = {**p, "target": termhosts._target(p["user"], p["host"])}
    addr = termhosts.label(place) or p["host"]
    sub = f'{ui.esc(addr)} · {KINDS.get(p["kind"], "")}' + (f' · {ui.esc(p["memo"])}' if p["memo"] else "")
    held = [p["name"]] if p["name"] in live else []
    gone = " 지금 도는 셸과 거기서 돌던 것도 바로 끝난다." if held else ""
    obj = linewords.josa(p["name"], "를")[len(p["name"]):]
    return (f'<li data-link="{name}"><div class="tms-r"><p class="tms-g"><b>{name}</b>{_s(sub)}</p>'
            + _btn("고치기", f'data-act="open" aria-label="{name} 고치기"' + (" hidden" if asked else ""), icon="edit") + f"</div>{_link_form(token, p)}"
            f'<div class="tms-cf dg" role="group" aria-label="{name} 지우기 확인" data-del{"" if asked else " hidden"}><p><b>{name}</b>{obj} 목록에서 지운다.{gone}</p>'
            f'<div class="tms-acts">{_btn("지우기", f"data-post=delete data-name={name}" + _held(held), "dg")}{_btn("그만", "data-act=del-no")}</div></div></li>')


def _links(conn, token, shells, ask):
    rows, live = [r for r in termhosts.links(conn) if r["kind"] in termhosts.KINDS], {s["pc"] for s in shells}
    names = [p["name"] for p in pcs.current_board()]
    reg = ""
    if names:
        head = ", ".join(names[:-1])
        both = f'{linewords.josa(head, "와")} {names[-1]}' if head else names[-1]
        reg = f' 위 「PC」 카드에 등록한 {linewords.josa(both, "는")} 저절로 선다.'
    body = (f'<ul class="tms-lst">{"".join(_link(token, r, live, ask) for r in rows)}</ul>' if rows else "<p data-none>아직 없다.</p>")
    return ('<div class="tms-blk" data-links><div class="tms-bh"><h3>붙기만 하는 PC</h3>' + _btn("더하기", 'data-act="new"', icon="add") + "</div>"
            f'<p class="tms-s tms-note">일은 안 보내고 터미널이나 원격 데스크톱만 연다. 켜졌는지도 안 잰다.{ui.esc(reg)}</p>{_link_form(token, None)}{body}</div>')


# ── 고르개와 연 기록 ───────────────────────────────────────────────────────

def _domain_shut(title, relay):
    """닫아 둔 도메인을 여기서는 못 연다 — 지는 고르개 대신 글과 갈 자리."""
    where = ('직접 주소로 연 관제소에서만 한다<span data-wide>. 직접 주소는 사무실 망이나 VPN 에서만 열린다</span>' if relay
             else "직접 주소의 문에 등록한 기기에서만 한다")
    return (f'<div class="tms-line" data-domain-shut><p class="tms-g"><b>{title}</b>{_s("안 연다. 폰과 관제소 앱에서는 터미널이 안 열린다")}'
            f'{_s("다시 여는 것은 " + where)}</p>{_direct_link() if relay else _door_link()}</div>')


def _domain_ask(relay):
    """여기서 닫으면 여기서 못 연다 — 닫기 전에 말한다. 고르개가 「안 연다」가 되면 스크립트가 편다."""
    where = "직접 주소로 연 관제소에서만" if relay else "직접 주소의 문에 등록한 기기에서만"
    return (f'<div class="tms-cf dg" role="group" aria-label="도메인 닫기 확인" data-domain-ask hidden><p><b>다시 여는 것은 {where} 한다.</b> '
            '안 연다로 바꾸면 도메인으로 열어 둔 터미널 창은 바로 끊긴다. 이 설정 화면은 그대로 쓴다.</p>'
            f'<div class="tms-acts">{_btn("안 연다로 바꾸기", "data-post=domain data-value=0", "dg")}{_btn("그만", "data-act=domain-no")}</div></div>')


def _choices(conn, relay, me):
    out, opens = "", may_turn_on(relay, me)
    for key, title, text in CHOICES:
        s, now = defaults.spec(key), defaults.get(conn, key)
        name, ask = defaults.form_name(key), ""
        if key == "term.domain" and not opens:
            if not now:
                out += _domain_shut(title, relay)
                continue
            ask = _domain_ask(relay)
        options = (("1", "연다"), ("0", "안 연다")) if s.kind == "bool" else s.options
        value = ("1" if now else "0") if s.kind == "bool" else str(now)
        opts = "".join(f'<option value="{ui.esc(v)}"{" selected" if v == value else ""}>{ui.esc(t)}</option>' for v, t in options)
        out += (f'<div class="tms-line" data-pick><p class="tms-g"><label for="tms-{name}"><b>{title}</b></label>{_s(text, f"id=tms-{name}-h")}'
                f'<span class="tms-s tms-was" role="status"></span></p>'
                f'<select id="tms-{name}" name="{name}" aria-describedby="tms-{name}-h" autocomplete="off" data-fresh-ignore>{opts}</select></div>{ask}')
    return f'<div class="tms-blk tms-sels">{out}</div>'


def _took(r, now):
    """연 시간 — 열려 있으면 지금까지. 1분이 안 되면 「1분 안」."""
    with contextlib.suppress(ValueError):
        end = datetime.datetime.fromisoformat(r["closed"]) if r["closed"] else _iso(now)
        m = int((end - datetime.datetime.fromisoformat(r["opened"])).total_seconds() // 60)
        return "1분 안" if m < 1 else f"{m}분" if m < 60 else f"{m // 60}시간" + (f" {m % 60}분" if m % 60 else "")
    return ""


def _log(rows, now):
    cells = [(ui.esc(ui.fmt_dt(r["opened"], now=_iso(now))), ui.esc(r["pc"]), f'{ui.esc(r["dev_label"])} · {WAYS.get(r["way"], "")}', _took(r, now),
              WHY.get(r["why"], "끝남") if r["closed"] else OPEN) for r in rows[:LOG_MAX]]
    if not cells:
        body = f'<p class="tms-s">최근 {LOG_DAYS}일에 연 적이 없다.</p>'
    else:
        # 같은 줄을 두 꼴로 그리고 카드 폭이 하나를 고른다(`web/termset.css`) — 「PC」 카드의 표와 목록과 같은 길이다
        body = ('<table class="tms-tbl"><thead><tr><th>언제</th><th>PC</th><th>기기</th><th class="n">연 시간</th><th>끝난 까닭</th></tr></thead><tbody>'
                + "".join(f'<tr><td class="tms-n">{a}</td><td>{b}</td><td>{c}</td><td class="n">{d}</td><td>{e}</td></tr>' for a, b, c, d, e in cells)
                + '</tbody></table><ul class="tms-lst tms-lg">'
                + "".join(f'<li><p class="tms-n"><b>{b}</b> · {a} · {d}</p><p class="tms-s">{c} · {e}</p></li>' for a, b, c, d, e in cells) + "</ul>"
                + (f'<p class="tms-s tms-tail">{len(rows)}건 가운데 새것 {LOG_MAX}건만 보인다.</p>' if len(rows) > LOG_MAX else ""))
    return (f'<div class="tms-blk"><details data-log><summary>{ui.icon("expand_more")}<b>연 기록</b>{_s(f"최근 {LOG_DAYS}일")}</summary>{body}</details></div>')


# ── 카드 ───────────────────────────────────────────────────────────────────

def _stuck(conn):
    """켤 수 없거나, 켰는데 꺼진 채인 까닭. 없으면 빈 글."""
    if not termcrypt.available():
        return "이 PC 에서 암호 라이브러리(libcrypto)를 못 찾아 켤 수 없다"
    if defaults.get(conn, termkeys.SETTING) is True and not termkeys.on(conn):
        return "사본 DB 로 뜬 관제소에서는 켜지지 않는다"
    return ""


def card(token, *, relay, me, label, now, ask="", head_tail=""):
    """「PC 에 붙기」 카드 — `<div class="card …" id="sec-term">` 로 시작한다. `me` 는 이 요청의 쿠키가 가리키는 문의 통과(`devdoor.Device`)나 None,
    `label` 은 이 브라우저의 기본 이름, `now` 는 epoch 초다. `ask` 는 펴서 그릴 물음 하나다 — `off`, `drop:<기기>`, `del:<PC>`."""
    with contextlib.closing(tracker.connect()) as conn:
        if termkeys.on(conn):
            shells = termdoor.shells()          # 연 기록보다 먼저 — 창 없이 끝난 셸의 줄을 여기서 닫는다
            body = (_switch_on(shells, ask) + _devices(conn, relay, me, label, shells, now, ask) + _links(conn, token, shells, ask)
                    + _choices(conn, relay, me) + _log(termhosts.log_rows(conn, now, LOG_DAYS), now))
        else:
            body = _switch_off(_stuck(conn), relay, me)
    import settings_page  # 함수 안 — 그쪽이 이 모듈을 부른다
    return (f'<div class="card set-sec tms" id="{CARD}" data-token="{ui.esc(token)}" data-url="{ui.esc(ui.addr(PREFIX))}"><div class="card-head">'
            f'<span class="card-title">PC 에 붙기</span>{head_tail}</div><p class="meta set-lead">{settings_page.card_lead(CARD)}</p>'
            f'<div class="tms-blk tms-lost" data-lost tabindex="-1" hidden>{_alert()}</div>{body}</div>')


def words():
    """검색 창과 설정 화면 찾기가 이 카드를 찾는 말 — 이 카드가 그리는 설정 넷의 이름과 구획 이름."""
    return " ".join([defaults.spec(k).label for k in defaults.keys(GROUP)] + [t for _k, t, _d in CHOICES] + ["터미널을 허락한 기기", "붙기만 하는 PC", "연 기록"])


# ── 폼의 답 ────────────────────────────────────────────────────────────────

def _unsaid(names, form):
    """물을 때 말하지 않은 셸이 있나."""
    said = set(_cell(form, "held").split(","))
    return any(n not in said for n in names)


def _ended(out, stuck, done):
    """끝났는지 모르는 셸이 있으면 답에 그 PC 를 싣는다 — 한 일(`done`)은 되돌리지 않는다. 되돌리면 막은 것이 도로 열린다."""
    return {**out, "error": f"{done} 그런데 {', '.join(stuck)} 셸이 끝났는지 확인하지 못했다. 거기서 돌던 것이 남아 있을 수 있다."} if stuck else out


def _cell(form, name):
    return (form.get(name) or [""])[0].strip()


def handle(action, form, *, relay, me, draw):
    """`POST /settings/term/<일>` → (코드, 답). 답은 `{"card", "focus"?}` 나 `{"error", "field"?, "card"?}` 다.
    했는데 끝났는지 모르는 셸이 있으면 200 에 `card` 와 `error` 가 함께 선다. 토큰과 손님은 부르는 쪽이 이미 쟀다.
    `form` 은 빈 값까지 읽은 `parse_qs` 사전이고 `draw(ask)` 가 다시 그린 카드를 준다."""
    now = time.time()
    with contextlib.closing(tracker.connect()) as conn:
        if action == "look":
            return 200, {"card": draw("")}
        if action == "on":
            if not may_turn_on(relay, me):
                return 403, {"error": "켜는 것은 직접 주소에 등록한 기기로 연 관제소에서만 한다", "card": draw("")}
            defaults.put(conn, termkeys.SETTING, "1")
            return 200, {"card": draw(""), "focus": "[data-act=rx],[data-post=off]"}
        if not termkeys.on(conn):
            if action == "off":                 # 사본 콘솔처럼 켜진 값이 남아 있어도 끔으로 적는다
                defaults.put(conn, termkeys.SETTING, "0")
                return 200, {"card": draw("")}
            return 409, {"error": "PC 에 붙기가 꺼져 있다", "card": draw("")}
        if action == "off":
            if _unsaid([s["pc"] for s in termdoor.shells()], form):
                return 200, {"card": draw("off"), "focus": "[data-post=off].dg"}
            defaults.put(conn, termkeys.SETTING, "0")
            termkeys.GATE.stop()                # 곧 다시 켰을 때 열린 받기가 남아 있지 않게
            stuck = termdoor.end_all("off")
            return 200, _ended({"card": draw(""), "focus": "[data-post=on],.tms-line a"}, stuck, "껐다.")
        if action == "domain":
            value = _cell(form, "value")
            if value not in ("0", "1"):
                return 400, {"error": "고를 수 있는 값이 아니다", "card": draw("")}
            if value == "1" and not may_turn_on(relay, me):
                return 403, {"error": "도메인을 다시 여는 것은 직접 주소에 등록한 기기로 연 관제소에서만 한다", "card": draw("")}
            defaults.put(conn, "term.domain", value)
            return 200, {"card": draw(""), "focus": "[name=term_domain],[data-domain-shut] a,[name=term_keep_min]"}
        if action == "drop":
            dev = _cell(form, "id")
            if _unsaid([s["pc"] for s in termdoor.shells() if s["dev"] == dev], form):
                return 200, {"card": draw("drop:" + dev), "focus": f"[data-dev='{dev}'] .dg [data-post]"}
            if not termkeys.drop(dev):
                return 404, {"error": "이미 끊긴 기기다", "card": draw("")}
            stuck = termdoor.end_device(dev)
            return 200, _ended({"card": draw(""), "focus": "[data-dev] [data-act=open],[data-act=rx]"}, stuck, "허락을 끊었다.")
        if action == "save":
            try:
                got = termhosts.save(conn, form, now)
            except termhosts.Refused as e:
                return 400, {"error": str(e), "field": e.field}
            return 200, {"card": draw(""), "focus": f"[data-link='{got['name']}'] [data-act=open]"}
        name = _cell(form, "name")              # delete
        if name not in {r["name"] for r in termhosts.links(conn)}:
            return 404, {"error": "이미 지운 PC 다", "card": draw("")}
        live = name in {s["pc"] for s in termdoor.shells()}
        if _unsaid([name] if live else [], form):
            return 200, {"card": draw("del:" + name), "focus": f"[data-link='{name}'] .dg [data-post]"}
        termhosts.delete(conn, name)            # 먼저 지운다 — 그 뒤로는 그 이름으로 새 셸이 안 열린다
        stuck = [] if termdoor.end(name, "user") else [name]
        return 200, _ended({"card": draw(""), "focus": "[data-act=new]"}, stuck, "목록에서 지웠다.")
