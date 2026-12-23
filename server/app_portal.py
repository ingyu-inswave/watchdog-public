"""포털 「모바일 앱」 화면과 받는 링크 화면(이슈 #20594 판 5, 시안 `specs/2026-12-23-mobile-app-p5-20594-mockups/decisions.md`) — 폰에 까는 안드로이드
앱을 받고, 까는 차례를 읽고, 로그인하지 않는 사람에게 건넬 링크를 만든다.

| 주소 | 하는 일 |
|---|---|
| `GET /app` | 로그인한 사람 모두. 받기 카드(버전·바뀐 것·「앱 받기」나 QR·까는 차례)와 받는 링크 카드. `?v=<폰의 버전>` 은 앱의 새 버전 줄이, `?off=1` 은 끈 뒤가 붙인다 |
| `POST /app/link` | 받는 링크를 만든다. 평문 주소는 이 응답 한 번에만 서고 다음 `GET` 에는 없다 |
| `POST /app/link/off` | 내 링크를 끈다 → `/app?off=1#link` |
| `GET /app/l/<열쇠>` | 링크를 가진 사람, 로그인 없이. 그리는 것만 여기 있고(`link_screen`·`dead_screen`) 주소와 열쇠는 `server/appget.py` 가 맡는다 |

규칙은 여기 없다 — 앱 파일은 `server/appfile.py`, 링크의 수와 기한은 `server/applink_srv.py` 가 지키고, 이 모듈은 거절을 **그 화면을 다시 그리는
것**으로 바꾼다. 글은 시안에서 그대로 왔다. 값은 모두 `portal.esc` 를 거친다 — 바뀐 것(`note`)과 링크 이름은 남이 적은 글이다.

- **채운 단추는 하나다.** 막 만든 링크가 있으면 그 카드의 「보내기」(폰)·「복사」(데스크톱)가 채우고 나머지는 보통 단추가 된다.
- **접힘은 처음 온 사람에게만 펴진 채 선다.** 앱이 여는 `?v=` 로 왔거나, 이미 링크를 만든 사람이거나, 방금 무엇을 누른 화면이면 닫는다.
- **링크 화면은 아무것도 말하지 않는다.** 머리는 팀 이름표뿐이고 메뉴·로그인·만든 사람·이름표가 없으며, 로그인한 브라우저로 열어도 같은 화면이다.
  죽은 링크는 까닭을 가르지 않는다. 응답 머리는 `appget.LINK_HEAD` 의 `no-referrer` 를 든다(주소에 열쇠가 들었다).
- **QR 은 공개 주소가 있을 때만 선다**(`conf.public_url_set`). 바인드에서 지은 주소는 폰이 못 연다.

`portal` 과 서로 싣는다 — `asks_portal` 과 같이 `portal` 의 이름은 부를 때 찾는다."""
import functools
import re

import qr

from server import appfile, appget, applink_srv, conf, install_portal, people_srv, portal

SCREEN = "/app"
TITLE = "모바일 앱"
LINK_TITLE = "관제소 앱 받기"
DEAD_TITLE = "이 링크는 더 열리지 않는다"
LEAD = "폰에서 관제소를 열고, 알림을 받고, 통화 녹음을 보내는 앱이다."
LABEL_LONG = f"이름은 {applink_srv.LABEL_MAX}자까지다."
OFF_BAD = "끌 수 있는 내 링크가 아니다. 이미 껐거나 기한이 지났다."
IPHONE_RE = re.compile(r"iPhone|iPad|iPod")
V_MAX = 40                                     # 주소로 온 버전 글의 길이 — 꼴이 맞아도 이보다 길면 버린다
DAYS = applink_srv.LIFE_DAYS


# ── 조각 ──────────────────────────────────────────────────────────────

def esc(v):
    return portal.esc(v)


def href(path):
    return portal.href(path)


def N(v):
    return install_portal.N(v)


def day(stamp):
    """`tracker._now()` 글 → `12-23 14:10`. 기한이 이레 앞이라 오늘이어도 날짜를 적는다(`install_portal.hm` 과 다르다)."""
    return N(f"{stamp[5:10]} {stamp[11:16]}")


def iphone(req):
    return IPHONE_RE.search(req.headers.get("User-Agent") or "") is not None


def phone_version(req):
    """`?v=` — 앱이 적어 보낸 제 버전. 주소로 온 글이라 꼴이 맞을 때만 쓴다."""
    v = req.arg("v")
    return v if len(v) <= V_MAX and appfile.VERSION_RE.fullmatch(v) else ""


def btn(text, path, *, primary=False, get=False):
    cls = " ".join(c for c, on in (("btn", True), ("get", get), ("primary", primary)) if on)
    return f'<a class="{cls}" href="{esc(href(path))}">{esc(text)}</a>'


def state_card(word, head, inner):
    return f'<div class="card"><p class="state">{install_portal.pill("idle", word)}<b>{head}</b></p>{inner}</div>'


# ── 받기 카드 ─────────────────────────────────────────────────────────

def how(info, *, link, opened):
    """까는 차례와 접힘 — 두 화면의 글은 접힘의 첫 줄과 끝 줄만 다르다."""
    first = ("<dt>「앱 받기」를 눌러도 아무 일이 없다</dt>"
             "<dd>메신저 안에서 열린 화면이면 메신저의 메뉴에서 「다른 브라우저로 열기」를 고른다.</dd>") if link else ""
    after = ("앱을 열고 「PC 의 QR 찍기」를 누른다. QR 은 PC 에서 연 관제소의 설정, 「폰 앱」 카드에 있다. 이미 이어 둔 폰이면 할 일이 없다."
             if link else "앱을 열고 「GitHub 로 로그인」을 누른다. 내 관제소가 열린다. 이미 이어 둔 폰이면 할 일이 없다.")
    return f'''<h3>까는 차례</h3>
<ol class="steps">
<li>파일이 해로울 수 있다고 물으면 그대로 받는다. 스토어 밖에서 받는 앱에는 늘 묻는다.</li>
<li>다 받았다는 알림을 눌러 연다. 놓쳤으면 <span class="nb">「내 파일」의</span> 다운로드에 <code class="nb">{esc(appfile.file_name(info))}</code> 로 있다.</li>
<li>「업데이트」를 누른다. 처음이면 「설치」다. 이어 둔 관제소와 설정은 그대로 남는다.</li>
</ol>
<details class="more"{" open" if opened else ""}><summary>처음 까는 폰이거나 설치가 막힐 때</summary>
<dl class="trouble">
{first}<dt>「출처를 알 수 없는 앱」이라고 묻는다</dt>
<dd>처음 한 번만 묻는다. 「설정」을 눌러 이 브라우저를 허용하고 뒤로 간다.</dd>
<dt>「보안 위험 자동 차단」이 막는다</dt>
<dd>새 갤럭시는 처음부터 켜져 있다. 폰의 설정, 「보안 및 개인정보 보호」, 「보안 위험 자동 차단」에서 끄고 깐다. <b>다 깔면 다시 켠다.</b> 다음 업데이트를 또 막으면 같은 차례로 한다.</dd>
<dt>Play 프로텍트가 검사하자고 한다</dt>
<dd>검사한다. 끝나면 설치가 이어진다.</dd>
<dt>메뉴가 안 보인다</dt>
<dd>One UI 버전마다 이름과 자리가 다르다. 폰의 설정 위쪽 돋보기에 <span class="nb">「자동 차단」이나</span> <span class="nb">「알 수 없는 앱」을</span> 적어 찾는다.</dd>
<dt>깔고 나서</dt>
<dd>{after}</dd>
</dl></details>'''


def picture(path):
    """그 경로의 공개 주소를 담은 QR — 공개 주소가 없거나 그림에 안 들어가게 길면 빈 글."""
    url = conf.public_url() + path
    if not conf.public_url_set() or not qr.fits(len(url.encode("utf-8"))):
        return ""
    return f'<div class="qr">{qr.svg(url)}</div>'


def get_card(info, *, path=SCREEN, mine="", opened=True, primary=True, expires=""):
    """지금 주는 버전과 받는 길 — `path` 는 QR 이 여는 화면의 경로이고 그 뒤에 `/get` 을 붙인 것이 파일이다. `mine` 은 폰의 버전(다를 때만 한 줄),
    `expires` 가 있으면 받는 링크 화면이다."""
    link = bool(expires)
    note = f"<p>바뀐 것: {esc(info['note'])}</p>" if info["note"] else ""
    old = f'<p class="meta">이 폰의 앱은 {N(mine)} 다.</p>' if mine and mine != info["version"] else ""
    pic = picture(path)
    todo = "「앱 받기」를 누른다." if link else "로그인하고 「앱 받기」를 누른다."
    lead, say = (("폰 카메라로 이 그림을 비춘다.", f"폰 브라우저에서 이 화면이 열리면 {todo}") if pic
                 else ("폰 브라우저로 이 화면을 연다.", todo))
    end = f'<p class="meta">이 링크는 {day(expires)} 까지 열리고, 늘 지금 주는 버전을 받는다.</p>' if link else ""
    return f'''<div class="card"><h2>버전 {N(info["version"])}</h2>
<p class="meta">{day(info["at"])} 에 올림 · {N(str(round(info["bytes"] / 1000000)) + "MB")} · 안드로이드용</p>
{note}{old}
<div class="acts ph">{btn("앱 받기", path + "/get", primary=primary, get=True)}</div>
<div class="qrow dk">{pic}<div><p><b>{lead}</b></p>
<p>{say}</p>
<div class="acts">{btn("파일로 받기", path + "/get")}<span class="meta">이 기기에 앱 파일을 내려받는다.</span></div></div></div>
{how(info, link=link, opened=opened)}{end}</div>'''


def iphone_card(*, link=False, primary=True):
    if link:
        return '<div class="card"><h2>아이폰용 앱은 없다</h2><p>앱은 안드로이드 폰에만 깔린다. 안드로이드 폰에서 이 링크를 연다.</p></div>'
    return ('<div class="card"><h2>아이폰용 앱은 없다</h2><p>앱은 안드로이드 폰에만 깔린다. 아이폰에서는 브라우저로 내 관제소를 연다.</p>'
            f'<div class="acts">{btn("내 관제소 열기", "/", primary=primary, get=True)}</div></div>')


def none_card(v):
    """올린 앱이 없다 — 관리자에게는 올리는 명령, 팀원에게는 누구를 기다리는지."""
    if v.admin:
        inner = ("<p>앱 저장소가 있는 PC 에서 이 명령을 친다. 올리면 이 자리에 「앱 받기」가 선다.</p>"
                 + install_portal.copybox(v, "<code>" + esc('tools/release.sh <앱 파일> --note "바뀐 것 한 줄"') + "</code>", primary=not v.fresh))
    else:
        inner = (f"<p>관리자({esc(v.admins)})가 올리면 이 자리에 「앱 받기」가 선다.</p>" if v.admins
                 else "<p>앱이 올라오면 이 자리에 「앱 받기」가 선다.</p>")
    return state_card("관리자 차례", "아직 올린 앱이 없다", inner)


# ── 받는 링크 카드 ────────────────────────────────────────────────────

class View(install_portal.Ctx):
    """`/app` 한 번의 읽기. `fresh` 는 방금 만든 `(링크 id, 평문 열쇠)`, `bad` 는 이름 칸 아래에 설 오류, `error` 는 링크 카드 위에 설 오류다."""

    def __init__(self, conn, sess, req, *, fresh=None, bad="", error=""):
        super().__init__(sess)
        self.fresh, self.bad, self.error = fresh, bad, error
        self.info = appfile.current()
        self.links = applink_srv.live_links(conn, sess.user_id)
        self.admin = people_srv.can_admin(conn, sess.user_id)
        self.admins = portal.admin_names(conn)
        self.v = phone_version(req)
        self.off = req.arg("off") == "1"
        self.iphone = iphone(req)


def link_form(v):
    """이름 칸과 단추 — 못 만드는 때는 그 자리에 까닭이 선다."""
    if not conf.public_url_set():
        who = f"관리자({esc(v.admins)})" if v.admins else "관리자"
        return f'<p class="tennote">팀 서버에 공개 주소가 적혀 있지 않아 링크를 만들 수 없다. {who}에게 알린다.</p>'
    if len(v.links) >= applink_srv.MAX_PER_PERSON:
        return f'<p class="tennote">살아 있는 링크가 {applink_srv.MAX_PER_PERSON}개라 더 만들 수 없다. 안 쓰는 것을 하나 끈다.</p>'
    e = v.nid("e")
    err = f'<span class="fielderr" id="{e}">{esc(v.bad)}</span>' if v.bad else ""
    aria = f' aria-invalid="true" aria-describedby="{e}" autofocus' if v.bad else ""
    return (f'<form class="make" method="post" action="{esc(href("/app/link"))}">{portal.hidden(portal.CSRF_FIELD, v.sess.csrf)}'
            f'<label class="field{" bad" if v.bad else ""}"><span class="flabel">누구에게 — 안 적어도 된다</span>'
            f'<input type="text" name="label" maxlength="{applink_srv.LABEL_MAX}" autocomplete="off"{aria}>{err}</label>'
            '<button type="submit">받는 링크 만들기</button></form>')


def link_row(v, row):
    got = "아직 안 받음"
    if row["n"]:
        got = f"{day(row['last_at'])} 에 받음" + (f" · {N(row['n'])}번" if row["n"] > 1 else "")
    name = row["label"]
    button = f'<button type="submit" aria-label="{esc(name or "안 적음")} 링크 끄기">끄기</button>'
    return (f'<div class="row lrow"><div><b>{esc(name or "누구에게 줬는지 안 적음")}</b><p class="meta">{got} · {day(row["expires"])} 까지</p></div>'
            + portal.form("/app/link/off#link", v.sess, portal.hidden("id", row["id"]) + button) + "</div>")


def link_card(v):
    """받는 링크 — 앱이 없으면 만드는 칸 없이, 산 링크가 있을 때만 선다. 끄지 못한 까닭은 카드 위에 서고, `#link` 는 그 까닭부터 보인다."""
    err = portal.error_card(v.error)
    if not v.info and not v.links:
        return f'<div id="link">{err}</div>' if err else ""
    said = '<p role="status"><b>링크를 껐다. 그 주소로는 더 못 받는다.</b></p>' if v.off else ""
    rows = "".join(link_row(v, r) for r in v.links)
    lst = f'<div class="links">{rows}</div>' if rows else ""
    return (f'<div id="link">{err}<div class="card"><h2>받는 링크</h2>'
            f'<p>팀 서버에 로그인하지 않는 사람에게 건넨다. 링크를 아는 사람은 {N(DAYS)}일 동안 앱을 받을 수 있다. 관제소와 포털은 열리지 않는다.</p>'
            f'{said}{link_form(v) if v.info else ""}{lst}</div></div>')


def fresh_card(v):
    """막 만든 링크 — `POST /app/link` 의 응답에만 선다. 평문 열쇠는 여기가 전부다."""
    lid, key = v.fresh
    row = next(r for r in v.links if r["id"] == lid)
    head = f"「{esc(row['label'])}」에게 건넬 링크" if row["label"] else "건넬 링크"
    i = v.nid("c")
    return (f'<div class="card"><h2>{head}</h2>'
            f'<p class="meta">이 화면에서만 보인다. 잃으면 새로 만든다 · {day(row["expires"])} 까지({N(DAYS)}일)</p>'
            f'<div class="cmd one addr" id="{i}" role="group" aria-label="받는 링크">{install_portal.url_html(conf.public_url() + appget.LINK + key)}</div>'
            f'<div class="acts"><button type="button" class="primary ph" data-share="{i}">보내기</button>'
            f'<button type="button" class="primary noph" data-copyfrom="{i}">복사</button>'
            '<span class="meta said" aria-live="polite"></span></div></div>')


# ── `/app` ────────────────────────────────────────────────────────────

def body(v, *, replace=False):
    first = not (v.v or v.off or v.links or v.fresh or v.bad or v.error)
    if v.iphone:
        top = iphone_card(primary=not v.fresh)
    elif v.info:
        top = get_card(v.info, mine=v.v, opened=first, primary=not v.fresh)
    else:
        top = none_card(v)
    scripts = install_portal.script(install_portal.COMMON_JS)
    if replace:                                    # 새로고침이 링크를 또 만들지 않게 주소를 `/app` 으로 바꿔 적는다
        scripts += install_portal.replace_url(SCREEN)
    return wrap(TITLE, (fresh_card(v) if v.fresh else "") + top + link_card(v)) + scripts


def wrap(title, inner):
    return f'<div class="inst" data-s="app"><div id="top"><h1>{title}</h1><p class="lead">{LEAD}</p></div>{inner}</div>'


def render(conn, sess, req, error, *, fresh=None):
    """`GET /app` — `portal.screen` 이 부른다. 거절된 폼도 이리로 온다: 만들기의 오류는 이름 칸 아래, 끄기의 오류는 링크 카드 위에 선다."""
    where = "bad" if req.path == "/app/link" else "error"
    return body(View(conn, sess, req, fresh=fresh, **{where: error}), replace=req.method == "POST"), TITLE


def new(conn, sess, form_):
    """`POST /app/link` — 링크를 만들고, 그 주소가 든 화면을 그리는 함수를 돌려준다(`portal.action` 이 요청을 넘겨 부른다). 공개 주소가 없거나 열 개면 409 이고 오류 카드 없이 그 화면을 다시 그린다
    (화면이 이미 까닭을 말한다). 이름이 길면 400 이고 칸 아래에 선다."""
    if not conf.public_url_set() or len(applink_srv.live_links(conn, sess.user_id)) >= applink_srv.MAX_PER_PERSON:
        raise portal.Refused(409, "")
    label = " ".join(portal.first(form_, "label").split())
    if len(label) > applink_srv.LABEL_MAX:
        raise portal.Refused(400, LABEL_LONG)
    try:
        made = applink_srv.create(conn, sess.user_id, label)
    except applink_srv.TooMany:                    # 그사이 다른 창이 열째를 만들었다
        raise portal.Refused(409, "") from None
    except ValueError as e:
        raise portal.Refused(400, str(e)) from None
    return functools.partial(render, fresh=made)


def off(conn, sess, form_):
    """`POST /app/link/off` — 내 링크를 끈다. 묻지 않는다: 새로 만드는 데 한 번 누르면 되고 이미 깐 앱은 그대로다."""
    lid = portal._number(portal.first(form_, "id"))
    if lid is None or not applink_srv.off(conn, sess.user_id, lid):
        raise portal.Refused(404, OFF_BAD)
    return portal.redirect("/app?off=1#link")


# ── 받는 링크 화면 ────────────────────────────────────────────────────

def _open_page(conn, code, title, inner):
    """로그인 없이 보는 한 장 — 머리는 팀 이름표뿐이다. 주소에 열쇠가 들어 `no-referrer` 를 단다."""
    head = tuple(h for h in appget.LINK_HEAD if h not in appget.NO_STORE)      # `no-store` 는 `html_response` 가 단다
    return portal.html_response(code, portal.page(conn, title, inner, bare=True), head)


def link_screen(conn, req, row, key, info, *, code=200):
    """산 링크의 화면 — `row` 는 `applink_srv.lookup` 의 사전, `info` 는 `appfile.current()`(없으면 「준비 중」)."""
    if iphone(req):
        inner = iphone_card(link=True)
    elif info:
        inner = get_card(info, path=appget.LINK + key, expires=row["expires"])
    else:
        inner = state_card("준비 중", "지금은 받을 앱이 없다", "<p>링크는 살아 있다. 앱이 올라오면 이 화면에서 받는다. 앱을 준 사람에게 알린다.</p>")
    return _open_page(conn, code, LINK_TITLE, wrap(LINK_TITLE, inner))


def dead_screen(conn):
    """못 쓰는 링크 — 지남, 끔, 없는 열쇠가 모두 같은 404 한 장이다. 열쇠를 떠보는 사람에게 어느 쪽인지 알리지 않는다."""
    return _open_page(conn, 404, DEAD_TITLE,
                      f'<div class="inst" data-s="app"><div id="top"><h1>{DEAD_TITLE}</h1></div>'
                      f'<div class="card"><p>만든 지 {DAYS}일이 지났거나, 준 사람이 껐다.</p>'
                      '<p>앱을 준 사람에게 새 링크를 부탁한다. 이미 깐 앱은 그대로 쓸 수 있다.</p></div></div>')
