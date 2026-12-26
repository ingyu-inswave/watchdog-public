"""mylinks_view — 설정 화면의 카드 둘, 「내 링크」(`#sec-links`)와 「켤 때 빠진 것」(`#sec-skipped`), 그리고 그 동작(이슈 #20434 판 1).

문구·상태·치수의 정본은 시안 `specs/2026-12-15-own-tools-links-mockups`(`decisions.md`, `src/view.js`, `src/links.css`)다.

**화면은 기다리지 않고 그린다.** 링크가 지금 열리는지는 포트를 물어야 알고(`mylinks.why`, 답 없는 서버면 몇 초) 이름 주소가 이 PC 인지는
이름을 풀어야 안다. 그래서 그릴 때는 값싼 것(숫자 주소·`localhost`)과 마지막으로 안 것(`_SEEN`)만 쓰고, 나머지는 실린 뒤
`look` 이 채운다. 채울 자리는 `data-slot` 세 개(`st` 상태, `why` 까닭 줄, `way` 길 낱말)다.

**동작은 화면을 새로 열지 않는다** — 설정 폼에 저장 안 한 값이 있을 수 있다. 길마다 JSON `{"card", "ext", "focus"}` 로 답하고
(`web/mylinks.js` 가 카드와 메뉴의 「바로가기」 절을 갈아 끼우고 포커스를 옮긴다) 거절(400)과 DB 오류(503)도 같은 꼴에 적은 글과 까닭이
든 카드다. 카드도 못 그릴 때만 `{"error"}` 다. 단추는 보낼 곳(`data-post`)과 값(`data-f`, JSON)을 스스로 든다."""
import concurrent.futures
import json
import os
import sqlite3
import threading
import traceback
import urllib.parse

import config
import mylinks
import pcmark
import plugin_registry
import sitecfg
import tracker
import ui

LINK_PATHS = tuple(f"/settings/links/{a}" for a in ("add", "edit", "remove", "restore", "move", "relink", "look", "take"))
RELEASE_PATH = "/settings/plugins/release"
PATHS = (*LINK_PATHS, RELEASE_PATH)

_NOTE = "#sec-links .lk-note"
_BAD_ROW = "되돌릴 링크를 읽지 못했다."
_RELINK = ("moved", "gone", "unsure", "unkept")       # 다시 이으면 풀릴 수 있는 까닭 — 나머지는 주소를 고쳐야 한다

# 마지막으로 안 것 {링크 id: (주소, 등록 열쇠, 까닭, 이 PC 인가, 루프백인가, 등록한 다른 PC)} — 주소나 열쇠가 바뀌면 안 쓴다. `look` 이 통째로 갈아 끼운다.
_SEEN = {}
_SEEN_LOCK = threading.Lock()


# ── 주소 판정 ─────────────────────────────────────────────────────────────────────────────────

def _port(url):
    try:
        p = urllib.parse.urlsplit(url)
        return str(p.port or (443 if p.scheme == "https" else 80))
    except ValueError:
        return ""


def _quick(url):
    """(이 PC 의 주소인가, 루프백인가) — 이름을 풀지 않고 아는 만큼만. 이름 주소면 (None, None)."""
    import ipaddress

    import showreg
    host = mylinks._host(url or "")
    if not host:
        return False, False
    if host != "localhost":
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return None, None
    loop = showreg.loopback_host(host)
    return loop or showreg.local_host(host), loop


def _judge(url):
    """`_quick` 이 모르면 이름을 풀어 잰다(기다릴 수 있다 — 동작과 `look` 만 부른다)."""
    import showreg
    got = _quick(url)
    if got[0] is not None:
        return got
    here = mylinks.here(url)
    return here, here and showreg.loopback_host(mylinks._host(url))


def _known(row):
    """그릴 때 아는 (까닭, 이 PC 인가, 루프백인가, 등록한 다른 PC) — 모르는 칸은 빈 값·None."""
    with _SEEN_LOCK:
        seen = _SEEN.get(row["id"])
    if seen and seen[:2] == (row["url"], row["show"]):
        return seen[2:]
    here, loop = _quick(row["url"])
    if here is None and row["show"]:
        here = True                         # 이 PC 의 주소만 등록된다
    return "", here, loop, ""


def _forget(link_id):
    with _SEEN_LOCK:
        _SEEN.pop(link_id, None)


# ── 조각 ─────────────────────────────────────────────────────────────────────────────────────

def _where():
    return "메뉴의 「도구 모두」 안 「바로가기」" if ui.folded() else "메뉴의 「바로가기」"


def _post(action):
    return f"{ui.base()}/settings/links/{action}"


def _as_is(text):
    """escape 한 글 — 속의 주소가 도메인으로 연 화면에서도 쓴 대로다. 응답 바꾸기(`config.outside_rewrite`)는 `://` 글자로 주소를 찾으니 사선을
    글자 참조로 적어 비킨다(푼 값은 같다). 사람이 읽고 고치는 주소와 단추가 되보내는 값 몫이고, 눌러 여는 `href` 에는 쓰지 않는다."""
    return ui.esc(text).replace("://", ":&#47;&#47;")


def _do(action, to, fields):
    """보내는 단추의 속성 셋 — 무엇(`data-a`), 보낼 곳(`data-post`), 값(`data-f`). 토큰은 카드의 `data-token` 이다."""
    return (f'data-a="{action}" data-post="{to}" '
            f'data-f="{_as_is(json.dumps(fields, ensure_ascii=False))}"')


def _slot(name, inner):
    return f'<span class="lk-slot" data-slot="{name}">{inner}</span>'


def _way_html(row, here, loop, pc=""):
    """행의 길 낱말 — 어디서나 열리면 빈 글이고 안 열리는 곳이 있을 때만 말한다. 아직 모르면 빈 글이다. 다른 PC 의 서버는 관제소를 거쳐 어디서나
    열리니 그 PC 의 이름만 선다."""
    if pc:
        return f'<span class="lk-w">{pcmark.label(pc)}</span>'
    if not here or loop is None or (row["show"] and ui.domain()):
        return ""
    return f'<span class="lk-w">{"관제소 PC 에서만" if loop else "사내 망에서만"}</span>'


def _unread_html():
    return f'<span class="lk-st wr">{ui.icon("warning")}확인 못 함</span>'


# 까닭 글은 펼친 칸에 둔다 — 배지가 길면 폰에서 주소가 「http://1…」로 줄고 이름이 세 줄로 접힌다
def _unread_why():
    return (f'<div class="lk-why">{ui.icon("warning")}<span>지금 열리는지 확인하지 못했다. '
            '화면을 새로고침하면 다시 확인한다.</span></div>')


def _status_html(why):
    if why in ("away", "busy", "unread"):           # 닫힌 것이 아니라 모르는 것이다
        return _unread_html()
    if why == "down":
        return f'<span class="lk-st">{ui.icon("cloud_off")}도구 꺼짐</span>'
    return f'<span class="lk-st wr">{ui.icon("warning")}닫힘</span>' if why else ""


def _why_html(row, why, pc=""):
    """펼친 칸 맨 위의 까닭 줄. 「닫힘」 하나에 까닭이 여럿이라 글과 「다시 잇기」가 갈린다. `pc` 는 그 포트를 등록한 다른 PC 다."""
    if not why:
        return ""
    port = f"{ui.esc(pc)} 의 {_port(row['url'])}" if pc else _port(row["url"])
    if why == "down":
        return (f'<div class="lk-why qt">{ui.icon("cloud_off")}<span>지금 {port} 에서 듣는 서버가 없다. '
                '도구를 켜면 이 링크로 다시 열린다.</span></div>')
    josa = "를" if port[-1:] in ("2", "4", "5", "9") else "을"
    at = port if pc else f"포트 {port}"
    text = {
        "away": f"{ui.esc(pc)} 에 닿지 않아 지금 열리는지 모른다. 다시 닿으면 이 링크로 열린다.",
        "busy": f"{ui.esc(pc)} 의 화면을 보는 사람이 많아 지금 열리는지 모른다. 잠시 뒤 화면을 새로고침한다.",
        "unread": f"{ui.esc(pc)} 에서 읽다가 져 지금 열리는지 모른다. 잠시 뒤 화면을 새로고침한다.",
        "unkept": f"{ui.esc(pc)} 에 이 등록이 남아 있지 않아 닫았다. 도구를 띄운 뒤 다시 잇는다.",
        "gone": "이 링크의 포트 등록이 없어 닫았다. 도구를 띄운 뒤 다시 잇는다.",
        "unsure": f"{at} 의 프로그램이 답하지 않아 닫아 두었다. 도구가 답하는지 본 뒤 다시 잇는다.",
        "console": f"{at} 에서 관제소가 답해 닫았다. 도구의 주소가 맞는지 보고 고친다.",
        "far": f"이 주소가 지금은 {'그' if pc else '이'} PC 를 가리키지 않아 닫았다. 주소를 고친다.",
    }.get(why, f"{port} {josa} 다른 폴더의 프로그램이 쓰고 있어 닫았다. 지금 뜬 것이 이 도구가 맞으면 다시 잇는다.")
    again = (f'<button type="button" class="btn sm ghost" {_do("relink", _post("relink"), {"id": row["id"]})}>다시 잇기</button>'
             if why in _RELINK else "")
    return f'<div class="lk-why">{ui.icon("warning")}<span>{text}</span>{again}</div>'


def _field(fid, label, name, val, err, attrs, extra=""):
    bad = f' aria-invalid="true" aria-describedby="{fid}-e"' if err else ""
    line = (f'<div class="lk-err" id="{fid}-e" role="alert">{ui.icon("report_problem")}<span>{ui.esc(err)}</span>{extra}</div>'
            if err else "")
    return (f'<div class="lk-f"><label for="{fid}">{label}</label><div class="lk-c">'
            f'<input type="text" id="{fid}" name="{name}" value="{_as_is(val)}" autocomplete="off" data-fresh-ignore{attrs}{bad}>'
            f'{line}</div></div>')


_PLAIN = {True: "관제소 PC 의 브라우저에서만 열린다.", False: "사내 망이나 VPN 안에서만 열린다."}


def _ways(pre, f, err):
    """「여는 길」 — 이 PC 안의 주소일 때만 보인다. 감춰져 있어도 값은 실려 가고, 서버가 주소를 다시 보고 정한다."""
    via = f["via"]
    relay = ("관제소를 거쳐 연다. 폰은 도메인 주소로 연 관제소에서 열린다. 로그인이 있는 도구는 도메인에서 로그인이 풀릴 수 있다."
             if ui.domain() else
             '관제소를 거쳐 연다. 지금은 「도메인으로 열기」가 꺼져 있어 폰에서 안 열린다. <a href="#relay-card">켜러 가기</a>')
    line = (f'<div class="lk-err" role="alert" tabindex="-1">{ui.icon("report_problem")}<span>{ui.esc(err)}</span></div>'
            if err else "")
    return (f'<div class="lk-f lk-wayf" role="radiogroup" aria-labelledby="{pre}w"{"" if f["here"] or err else " hidden"}>'
            f'<span class="lk-lb" id="{pre}w">여는 길</span><div class="lk-c"><p class="lk-hp">관제소 PC 안의 주소다.</p>'
            '<div class="lk-ways">'
            f'<label class="lk-way"><input type="radio" name="via" value="1"{" checked" if via else ""}>'
            f'<b>폰에서도 열기</b><small>{relay}</small></label>'
            f'<label class="lk-way"><input type="radio" name="via" value="0"{"" if via else " checked"}>'
            f'<b>적은 주소 그대로 열기</b><small class="lk-plain" data-loop="{_PLAIN[True]}" data-lan="{_PLAIN[False]}">'
            f'{_PLAIN[bool(f["loop"])]}</small></label></div>{line}</div></div>')


def _form(token, f, errors, *, link_id="", stop=True, typed=False):
    """더하기(`link_id` 빔)·고치기 폼 하나. `typed` 면 사람이 적던 글이 들었다 — 화면이 스스로 다시 받지 않게 붙든다."""
    e = errors or {}
    slot = link_id or "new"
    pre = "lk" + slot
    fix = e.get("fix") or ""
    fix_btn = (f'<button type="button" class="btn sm ghost" data-a="fix" data-u="{_as_is(fix)}">'
               f'{fix[:fix.index("://") + 3]} 붙이기</button>' if fix else "")
    return (f'<form class="lk-form" method="post" action="{ui.base()}/settings/links/{"edit" if link_id else "add"}" novalidate '
            f'data-form="{slot}" data-draft="link:{slot}"{" data-fresh-hold data-draft-redrawn" if typed else ""}>'
            f'{ui.hidden("token", token)}{ui.hidden("id", link_id) if link_id else ""}'
            + _field(pre + "n", "이름", "name", f["name"], e.get("name"), f' maxlength="{mylinks.NAME_MAX}"')
            + _field(pre + "u", "주소", "url", f["url"], e.get("url"),
                     ' inputmode="url" autocapitalize="off" spellcheck="false"', fix_btn)
            + _ways(pre, f, e.get("way"))
            + '<div class="lk-bt"><button type="submit" class="btn sm go">'
            f'<span class="lk-go">{"저장" if link_id else "더하기"}</span>'
            f'<span class="lk-busy" hidden>{ui.icon("progress_activity")}주소를 확인하는 중</span></button>'
            + ('<button type="button" class="btn sm ghost lk-stop" data-a="close">그만</button>' if stop else "")
            + (f'<button type="button" class="btn sm danger" {_do("del", _post("remove"), {"id": link_id})}>'
               f'{ui.icon("delete")}지우기</button>' if link_id else "")
            + '</div></form>')


def _filled(form):
    """그릴 폼 값 — 판정이 없으면 값싼 것만 잰다."""
    f = {"name": "", "url": "", "via": True, **(form or {})}
    if "here" not in f:
        f["here"], f["loop"] = _quick(f["url"])
    return f


def _row_html(token, row, i, n, *, is_open, form, errors, fresh):
    why, here, loop, pc = _known(row)
    rid, name, url = row["id"], ui.esc(row["name"]), _as_is(row["url"])
    # 바깥 주소의 감춘 「여는 길」은 처음 값(폰에서도 열기)이다 — 안쪽 주소로 고치면 그것이 나타난다. 모르는 이름 주소는 저장된 쪽을 지킨다
    f = _filled(form) if form else {"name": row["name"], "url": row["url"], "via": bool(row["show"]) or here is False,
                                    "here": here, "loop": loop}
    cls = ' class="lk-new"' if fresh else ""
    steps = ""
    if n > 1:
        for act, label, ic, step, off in (("up", "위로", "arrow_upward", -1, i == 0),
                                          ("down", "아래로", "arrow_downward", 1, i == n - 1)):
            steps += (f'<button type="button" class="btn sm ghost" {_do(act, _post("move"), {"id": rid, "step": step})}'
                      f'{" disabled" if off else ""}>{ui.icon(ic)}{label}</button>')
    return (f'<li{cls} data-id="{rid}">'
            f'<details class="lk-d" name="lk"{" open" if is_open else ""}><summary title="고치기"><span class="lk-tx">'
            f'<span class="lk-n">{name}</span><span class="lk-u"><span title="{url}">{url}</span>'
            f'{_slot("way", _way_html(row, here, loop, pc))}</span></span>{_slot("st", _status_html(why))}'
            f'<span class="lk-x">{ui.icon("expand_more")}</span></summary>'
            f'<div class="lk-ed">{_slot("why", _why_html(row, why, pc))}<div class="lk-top">'
            f'<a class="lk-open" href="{ui.esc(ui.addr(mylinks.href(row)))}" target="_blank" rel="noopener">'
            f'{ui.icon("open_in_new")}<span>열어 보기</span></a>{steps}</div>'
            f'{_form(token, f, errors, link_id=rid, typed=bool(form))}</div></details></li>')


def _note_html(note):
    """방금 한 일 한 줄 — `{"t": 글, "bad": 거절인가, "undo": (지운 행, 있던 차례)}`. 되돌리기는 화면을 떠날 때까지 남는다."""
    if not note:
        return ""
    undo = note.get("undo")
    btn = ""
    if undo:
        f = {"row": json.dumps(undo[0], ensure_ascii=False), "at": undo[1]}
        btn = f'<button type="button" class="btn sm ghost" {_do("undo", _post("restore"), f)}>되돌리기</button>'
    bad = note.get("bad")
    return (f'<div class="lk-note{" bad" if bad else ""}" role="{"alert" if bad else "status"}" tabindex="-1"{" data-fresh-hold" if undo else ""}>'
            f'{ui.icon("report_problem" if bad else "check_circle")}<span>{ui.esc(note["t"])}</span>{btn}</div>')


def _also_html(rows):
    """「바로가기」에 함께 서는, 여기서 못 고치는 링크들."""
    mine = {r["id"] for r in rows} | {r[0] for r in ui.links_shell()}
    site = {r[0] for r in config.SITE_LINKS}
    others = [f'{ui.esc(label)}({"팀 서버" if lid == ui.TEAM_ADMIN_ID else "사이트 설정" if lid in site else "플러그인"})'
              for lid, label, _url in list(ui.EXT_LINKS) if lid not in mine]
    return (f'<p class="lk-also">바로가기에 함께 서는 것: {" · ".join(others)}. 여기서는 못 고친다.</p>' if others else "")


def _links_open(token):
    return (f'<div class="card lkc lk" id="sec-links" data-token="{ui.esc(token)}" data-look="{ui.base()}/settings/links/look">'
            '<div class="card-head"><span class="card-title">내 링크</span></div>')


def links_card(token, rows, *, open_id="", form=None, errors=None, note=None, fresh=""):
    """「내 링크」 카드. `open_id` 는 펼칠 행의 id 나 `new`(더하기), `form` 은 거기 채울 적던 글
    `{"name", "url", "via"[, "here", "loop"]}`, `errors` 는 칸마다의 까닭 `{"name", "url", "way", "fix"}`(`fix` 는 고친 주소),
    `note` 는 카드 위 한 줄(`_note_html`), `fresh` 는 방금 더하거나 고친 행이다. 글은 모두 escape 안 한 원문으로 받는다."""
    n = len(rows)
    lead = (f"{_where()}에 이 차례로 선다. 새 탭으로 열린다." if n else
            f"이미 쓰는 도구의 이름과 주소를 적으면 {_where()}에 바로 선다.")
    items = "".join(_row_html(token, r, i, n, is_open=r["id"] == open_id, form=form if r["id"] == open_id else None,
                              errors=errors if r["id"] == open_id else None, fresh=r["id"] == fresh)
                    for i, r in enumerate(rows))
    adding = open_id in ("", "new") if not n else open_id == "new"
    new = _form(token, _filled(form if adding else None), errors if adding else None, stop=bool(n), typed=bool(adding and form))
    if n:
        items += (f'<li><details class="lk-d lk-add" name="lk"{" open" if adding else ""}><summary>{ui.icon("add")}링크 더하기'
                  f'</summary><div class="lk-ed">{new}</div></details></li>')
    else:
        items += f'<li><div class="lk-ed">{new}</div></li>'
    return (f'{_links_open(token)}<p class="lk-lead">{lead}</p>{_note_html(note)}'
            f'<ul class="lk-list">{items}</ul>{_also_html(rows)}</div>')


def broken_card(token, e):
    """저장값을 못 읽었을 때 — 이 카드만 한 줄로 바뀐다."""
    return (f'{_links_open(token)}<p class="lk-lead">내 링크를 못 읽었다: {ui.esc(e.__class__.__name__)}. '
            '메뉴는 마지막으로 읽은 대로 선다. '
            f'<a href="#sec-links" {_do("reload", _post("look"), {"card": "1"})}>다시 읽기</a></p></div>')


def settings_card(token):
    """설정 화면이 부르는 「내 링크」 카드 — 무엇이 던져도 이 카드 한 줄로 가둔다."""
    try:
        conn = tracker.connect()
        try:
            rows = mylinks.load(conn)
        finally:
            conn.close()
        return links_card(token, rows)
    except Exception as e:  # noqa: BLE001
        return broken_card(token, e)


# ── 「켤 때 빠진 것」 ──────────────────────────────────────────────────────────────────────────

def _skip_li(tone, ic, name, kind, body, tail="", attr=""):
    return (f'<li class="sk-row {tone}"{attr}>{ui.icon(ic)}<div class="lk-tx"><span class="lk-n">{ui.esc(name)} '
            f'<span class="sk-k">{kind}</span></span>{body}</div>{tail}</li>')


def _plugin_li(name, kind, why):
    limit = plugin_registry.REGISTER_LIMIT_SEC
    attr = f' data-p="{ui.esc(name)}"'
    if kind == "again":
        return _skip_li("qt", "replay", name, "플러그인", '<span class="sk-b">다음에 관제소를 띄울 때 다시 켠다. '
                        f'또 멈추면 {limit}초 뒤 한 번 더 빠진다.</span>', '<span class="lk-st" tabindex="-1">다시 켤 차례</span>', attr)
    if kind == "hung":
        btn = (f'<button type="button" class="btn sm ghost" aria-label="{ui.esc(name)} 다시 켜기" '
               f'{_do("again", ui.base() + RELEASE_PATH, {"name": name})}>다시 켜기</button>')
        return _skip_li("wr", "hourglass_top", name, "플러그인 · 멈춤",
                        f'<span class="sk-b">켜다가 {limit}초 넘게 멈춰 있어 건너뛰었다. 플러그인 코드가 바뀌면 저절로 다시 켠다. '
                        '네트워크나 자료 파일처럼 다른 것을 고쳤으면 「다시 켜기」를 누른다.</span>', btn, attr)
    return _skip_li("dg", "block", name, "플러그인 · 실패", f'<span class="sk-b">{ui.esc(why)}</span>', "", attr)


def _line_li(no, name, url, why):
    """site.toml 의 틀린 링크 줄. 번호 0 은 파일 속 줄이 아니다(팀 서버 관리 링크, 목록 꼴이 아닌 `links`)."""
    url_html = f'<span class="sk-u">{_as_is(url)}</span>' if url else ""
    btn = (f'<button type="button" class="btn sm ghost" {_do("take", _post("take"), {"name": name, "url": url})}>내 링크에 더하기</button>'
           if name and url else "")
    return _skip_li("wr", "report_problem", name or "이름 없는 링크", f'site.toml 링크 {f"{no}번째 · " if no else "· "}틀린 줄',
                    f'<span class="sk-b">{ui.esc(why)}</span>{url_html}', btn)


def _home_short(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home + os.sep) else path


def _skipped_open(token):
    return (f'<div class="card lkc sk" id="sec-skipped" data-token="{ui.esc(token)}">'
            '<div class="card-head"><span class="card-title">켤 때 빠진 것</span></div>')


def skipped_card(token, *, note=None):
    """「켤 때 빠진 것」 카드 — 멈추거나 실패한 플러그인이 먼저, site.toml 의 틀린 링크 줄이 다음이다. 할 말이 없으면 빈 글."""
    plugins, lines = plugin_registry.skipped_rows(), list(ui.SITE_LINK_BAD)
    if not plugins and not lines:
        return ""
    unit = config.unit_name("console.service").removesuffix(".service")
    foot = (f'<p class="lk-also">링크 줄은 <code>{ui.esc(_home_short(sitecfg.site_path()))}</code> 에서 고친다.</p>' if lines else "")
    return (f'{_skipped_open(token)}<p class="lk-lead">관제소는 떴고 아래 것만 빠졌다. 고친 것과 「다시 켜기」는 관제소를 다시 띄울 때 '
            f'실린다. 터미널에서 <code>systemctl --user restart {ui.esc(unit)}</code></p>{_note_html(note)}<ul class="lk-list">'
            + "".join(_plugin_li(*p) for p in plugins) + "".join(_line_li(*x) for x in lines) + f"</ul>{foot}</div>")


def settings_skipped(token):
    """설정 화면이 부르는 「켤 때 빠진 것」 — 무엇이 던져도 이 카드 한 줄로 가둔다."""
    try:
        return skipped_card(token)
    except Exception as e:  # noqa: BLE001
        return f'{_skipped_open(token)}<p class="lk-lead">못 읽었다: {ui.esc(e.__class__.__name__)}</p></div>'


# ── 동작 ─────────────────────────────────────────────────────────────────────────────────────

def _one(form, key, default=""):
    return (form.get(key) or [default])[0]


def _why_locked(e):
    return f"저장하지 못했다: {e.__class__.__name__}. 잠시 뒤 다시 누른다."


def _reply(conn, req, code, focus, **card):
    import settings_page                                     # 함수 안 — 설정 화면이 이 모듈을 먼저 import 한다
    rows = mylinks.load(conn)
    # 갈아 끼우는 카드도 처음 그린 카드처럼 찾기 속성을 단다(이슈 #20485 6-1) — 안 달면 한 번 고친 뒤 필터가 이 카드를 못 본다
    out = {"card": settings_page._mark_card(links_card(_one(req, "token"), rows, **card), "sec-links"), "ext": ui.ext_html(), "focus": focus}
    # 글 칸 둘 — 카드 HTML 을 못 읽는 명령 줄(`bin/mylink`)이 읽는다. 화면 스크립트는 안 본다(있을 때만 실린다)
    if card.get("errors"):
        out["errors"] = dict(card["errors"])
    if card.get("note"):
        out["say"] = card["note"]["t"]
    return code, out


def _say(conn, req, text, *, undo=None, **card):
    return _reply(conn, req, 200, _NOTE, note={"t": text, "undo": undo}, **card)


def _fail(conn, req, e, *, undo=None, **card):
    """동작이 안 됐다 — 카드 위 한 줄. DB 오류면 503, 나머지는 400."""
    locked = isinstance(e, sqlite3.Error)
    return _reply(conn, req, 503 if locked else 400, _NOTE,
                  note={"t": _why_locked(e) if locked else str(e), "bad": True, "undo": undo}, **card)


def _refusal(e, save):
    """등록 거절 — 까닭은 `showreg.Refused` 글 그대로, 뒤 문장만 화면 몫이다."""
    why = str(e).rstrip(".")
    if why.startswith("주소 꼴이 아니다"):      # 폼이 주소 꼴은 먼저 봤다 — 여기까지 온 것은 포트가 빠진 주소다(`http://localhost/`)
        return ('관제소를 거쳐 열려면 주소에 포트를 적어야 한다(http 는 :80, https 는 :443). 포트를 적거나, '
                f'「적은 주소 그대로 열기」로 바꿔 {"저장한다" if save else "더한다"}.')
    return (f'관제소를 거쳐 열 수 없다: {why}. {"도구를 켜고 다시 누르거나, " if "듣는 서버가 없다" in why else ""}'
            f'「적은 주소 그대로 열기」로 바꿔 {"저장한다" if save else "더한다"}.')


def _form_focus(slot, what):
    return f'#sec-links [data-form="{slot}"] {what}'


def _field_errors(rows, name, url, own=""):
    out = mylinks.problems(rows, name, url, own)
    fix = mylinks.suggest(url) if out.get("url") else ""
    return {**out, "fix": fix} if fix else out


def _save(conn, form, link_id):
    import showreg
    name, url, via = _one(form, "name"), _one(form, "url"), _one(form, "via", "1") != "0"
    here, loop = _judge(url.strip())
    typed = {"name": name, "url": url, "via": via, "here": here, "loop": loop}
    try:
        if link_id:
            # 등록이 남은 링크는 이름만 고쳐 저장해도 그대로 둔다 — 주소가 이 PC 를 안 가리켜도(`far`) 사람이 못 본 채 풀리면 안 된다.
            # 주소를 바꿨거나 「적은 주소」를 고르면 풀린다
            old = next((r for r in mylinks.load(conn) if r["id"] == link_id), None)
            keep = bool(old and old["show"] and via and not here and mylinks._tidy(name, url)[1] == old["url"]
                        and mylinks._covers(conn, old["show"], old["url"]))
            row = mylinks.edit(conn, link_id, name, url, show=via and here or keep)
        else:
            row = mylinks.add(conn, name, url, show=via and here)
    except (showreg.Refused, ValueError, sqlite3.Error) as e:
        rows = mylinks.load(conn)
        gone = link_id and all(r["id"] != link_id for r in rows)
        slot = link_id if link_id and not gone else "new"         # 고치던 링크가 없으면 적은 글을 더하기 폼으로 옮긴다
        if isinstance(e, showreg.Refused):
            return _reply(conn, form, 400, _form_focus(slot, ".lk-wayf .lk-err"), open_id=slot, form=typed,
                          errors={"way": _refusal(e, bool(link_id))})
        errors = _field_errors(rows, name, url, link_id) if isinstance(e, ValueError) and not gone else {}
        if errors:
            return _reply(conn, form, 400, _form_focus(slot, "[aria-invalid]"), open_id=slot, form=typed, errors=errors)
        return _fail(conn, form, e, open_id=slot, form=typed)
    _forget(row["id"])
    text = f"「{row['name']}」 링크를 고쳤다." if link_id else f"「{row['name']}」 링크를 더했다. {_where()}에 섰다."
    return _say(conn, form, text, fresh=row["id"])


def _act_add(conn, form):
    return _save(conn, form, "")


def _act_edit(conn, form):
    return _save(conn, form, _one(form, "id") or "-")        # 빈 id 가 더하기로 새지 않게


def _act_remove(conn, form):
    rid = _one(form, "id")
    at = next((i for i, r in enumerate(mylinks.load(conn)) if r["id"] == rid), 0)
    try:
        row = mylinks.remove(conn, rid)
    except (ValueError, sqlite3.Error) as e:
        return _fail(conn, form, e)
    _forget(rid)
    return _say(conn, form, f"「{row['name']}」 링크를 지웠다. 메뉴에서도 빠졌다.", undo=(row, at))


def _act_restore(conn, form):
    try:
        row = mylinks._row(json.loads(_one(form, "row")))
        at = int(_one(form, "at"))
    except (ValueError, RecursionError):
        row = None
    if row is None:
        return _fail(conn, form, ValueError(_BAD_ROW))
    at = min(max(at, 0), mylinks.MAX)
    try:
        mylinks.restore(conn, row, at)
    except (ValueError, sqlite3.Error) as e:
        back = any(r["id"] == row["id"] for r in mylinks.load(conn))
        return _fail(conn, form, e, undo=None if back else (row, at))     # 까닭을 풀고 다시 누를 수 있게 단추를 남긴다
    _forget(row["id"])
    return _say(conn, form, "되돌렸다.")


def _act_move(conn, form):
    rid, text = _one(form, "id"), _one(form, "step")
    try:
        if text not in ("-1", "1"):
            raise ValueError(f"한 칸씩만 옮긴다: {text[:20]!r}")
        mylinks.move(conn, rid, int(text))
    except (ValueError, sqlite3.Error) as e:
        return _fail(conn, form, e, open_id=rid)
    ids = [r["id"] for r in mylinks.load(conn)]
    act = "up" if text == "-1" else "down"
    if ids and rid == ids[0 if act == "up" else -1]:
        act = "down" if act == "up" else "up"                             # 끝에 닿아 누른 단추가 잠겼다
    return _reply(conn, form, 200, f'#sec-links li[data-id="{rid}"] [data-a="{act}"]', open_id=rid)


def _act_relink(conn, form):
    import showreg
    rid = _one(form, "id")
    try:
        row = mylinks.relink(conn, rid)
    except showreg.Refused as e:
        return _reply(conn, form, 400, _form_focus(rid, ".lk-wayf .lk-err"), open_id=rid, errors={"way": _refusal(e, True)})
    except (ValueError, sqlite3.Error) as e:
        return _fail(conn, form, e, open_id=rid)
    _forget(rid)
    return _say(conn, form, f"「{row['name']}」 링크를 다시 이었다.")


def _act_take(conn, form):
    """틀린 site.toml 줄의 이름과 주소를 더하기 폼에 채워 준다 — 아무것도 쓰지 않는다."""
    name, url = _one(form, "name"), _one(form, "url")
    here, loop = _judge(url.strip())
    return _reply(conn, form, 200, _form_focus("new", 'input[name="url"]'), open_id="new",
                  form={"name": name, "url": url, "via": True, "here": here, "loop": loop},
                  errors=_field_errors(mylinks.load(conn), name, url))


def _look_row(row, reg):
    """링크 하나를 잰다 → `_SEEN` 의 값. 못 재면 None. 일꾼 스레드라 DB 는 건드리지 않는다 — 등록(`reg`)은 요청 스레드가 읽어 왔다."""
    try:
        here, loop = _judge(row["url"])
        return row["url"], row["show"], mylinks.why_of(reg) if row["show"] else "", here, loop, (reg or {}).get("pc") or ""
    except Exception:  # noqa: BLE001 — 한 줄을 못 재도 나머지는 채운다
        return None


def _act_look(conn, form):
    """읽기 — `url` 이 오면 그 주소의 판정(「여는 길」을 보일지), `card=1` 이면 카드(「다시 읽기」), 아니면 행마다의 지금 상태.
    등록 읽기는 이 스레드의 연결 하나로 하고 일꾼은 포트만 묻는다. 못 잰 행(등록을 못 읽었거나 재다 터진 것)은 답에 `unread` 로 남아
    「확인 못 함」으로 보이고, 열린 것처럼 두지 않는다."""
    import showreg
    if "url" in form:
        here, loop = _judge(_one(form, "url").strip())
        return 200, {"here": bool(here), "loop": bool(loop)}
    rows = mylinks.load(conn)
    if _one(form, "card"):
        mylinks.warm(conn)
        return _reply(conn, form, 200, "#sec-links summary" if rows else _form_focus("new", 'input[name="name"]'))
    regs, unread = {}, set()
    for r in rows:
        if r["show"]:
            try:
                regs[r["id"]] = showreg.get(conn, r["show"])
            except sqlite3.Error:
                unread.add(r["id"])
    todo = [r for r in rows if r["id"] not in unread]
    got = {}
    if todo:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(todo)) as pool:
            for r, seen in zip(todo, pool.map(lambda r: _look_row(r, regs.get(r["id"])), todo)):
                if seen:
                    got[r["id"]] = seen
                else:
                    unread.add(r["id"])
    with _SEEN_LOCK:
        _SEEN.clear()
        _SEEN.update(got)
    out = {}
    for r in rows:
        if r["id"] in got:
            _u, _s, why, here, loop, pc = got[r["id"]]
            out[r["id"]] = {"st": _status_html(why), "why": _why_html(r, why, pc), "way": _way_html(r, here, loop, pc),
                            "here": bool(here), "loop": bool(loop)}
        else:
            _why, here, loop, pc = _known(r)           # 기다리지 않고 아는 만큼 — 상태 칸은 「확인 못 함」
            out[r["id"]] = {"st": _unread_html(), "why": _unread_why(), "way": _way_html(r, here, loop, pc),
                            "here": bool(here), "loop": bool(loop), "unread": True}
    return 200, {"rows": out}


_ACTS = {"add": _act_add, "edit": _act_edit, "remove": _act_remove, "restore": _act_restore, "move": _act_move,
         "relink": _act_relink, "look": _act_look, "take": _act_take}


def _release(form):
    """「다시 켜기」 — 멈춘 기록만 지운다. 떠 있는 관제소는 그대로이고 다음에 띄울 때 실린다."""
    token, name = _one(form, "token"), _one(form, "name")

    def kind():
        return next((k for n, k, _w in plugin_registry.skipped_rows() if n == name), "")
    was = kind()
    code, note = 200, None
    if was == "hung":
        plugin_registry.release(name)
        if kind() == "hung":
            code, note = 503, {"t": "멈춘 기록을 못 지웠다. 디스크와 권한을 보고 다시 누른다.", "bad": True}
    elif was != "again":
        code, note = 400, {"t": "이 플러그인은 멈춘 기록이 없다.", "bad": True}
    import settings_page                                     # 함수 안 — 설정 화면이 이 모듈을 먼저 import 한다
    card = settings_page._mark_card(skipped_card(token, note=note), "sec-skipped")
    if not card:
        return code, {"error": note["t"]} if note else {"card": "", "ext": ui.ext_html(), "focus": ""}
    quoted = name.replace("\\", "\\\\").replace('"', '\\"')
    focus = "#sec-skipped .lk-note" if note else f'#sec-skipped [data-p="{quoted}"] .lk-st'
    return code, {"card": card, "ext": ui.ext_html(), "focus": focus}


def handle(action, form):
    """동작 하나 → (상태 코드, JSON 사전). `form` 은 `parse_qs` 꼴(`{칸: [값]}`, 빈 값도 든다)이고 토큰은 부르는 쪽이 이미 쟀다."""
    try:
        if action == "release":
            return _release(form)
        act = _ACTS.get(action)
        if act is None:
            return 404, {"error": "없는 동작이다"}
        conn = tracker.connect()
        try:
            return act(conn, form)
        finally:
            conn.close()
    except sqlite3.Error as e:              # 카드도 못 그린다 — 스크립트가 지금 카드를 그대로 두고 이 글만 세운다
        return 503, {"error": _why_locked(e)}
    except Exception:  # noqa: BLE001 — 뜻밖의 예외도 스크립트가 읽는 JSON 으로 답한다(KeyboardInterrupt·SystemExit 은 지나간다)
        return crashed()


def crashed():
    """뜻밖의 예외 → (500, `{"error"}`). 자세한 것은 콘솔 로그에만 적고 사람에게 보이는 글에는 싣지 않는다."""
    traceback.print_exc()
    return 500, {"error": "처리하지 못했다. 잠시 뒤 다시 누르고, 그래도 안 되면 관제소 로그를 본다."}
