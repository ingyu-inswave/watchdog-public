"""관제소 설치 포털 화면(이슈 #20572, 설계서 `2026-12-20-team-install-20569-design.md` 5절·시안 판단표) — 새 PC 의 터미널에 붙일 설치 명령을
만들고, 그 명령이 어디까지 갔는지를 화면이 스스로 알린다.

| 주소 | 하는 일 |
|---|---|
| `GET /install` | 지금 상태에 맞는 화면 하나(열다섯 가운데) — 처음, 명령 보임, 기다리는 중, 설치 중, 확인할 것, 이어짐, 시간 지남, 상한에 닿음, 관리자 차례 |
| `POST /install/new` | 이름을 받아 명령을 만든다. 평문 코드는 이 응답 한 번에만 서고 다음 `GET` 에는 없다 |
| `GET /install/state` | 상태 카드의 머리 줄 한 조각 `{"state", "html"}`. `?at=cmd` 는 명령이 보이는 화면의 상태 줄 조각이다. 로그인이 없으면 302 가 아니라 401 JSON |

규칙은 여기 없다 — 코드 만들기와 상태 고르기는 `server/install_srv.py` 가 하고(상태 아홉), 이 모듈은 그 사전을 화면으로 옮기고 거절을
**그 화면을 다시 그리는 것**으로 바꾼다. 서버 번호 0·공개 주소 없음·공개 저장소 주소 없음은 상태 `norelease`(관리자 차례)로 가르고 명령을 내지 않는다.

- **글은 시안에서 왔다.** 문구와 뼈대는 시안 `specs/2026-12-20-team-install-20569-mockups/install/src/build.py` 를 그대로 옮겼고 값(PC 이름, 시각, 번호,
  주소)만 실제 값이다. 모든 값은 `portal.esc` 를 거치고 명령 값은 `shlex.quote` 를 거친다 — 복사되는 글은 `bash -n` 을 지난다.
- **저절로 바뀐다.** 본문은 `<div class="inst" data-s="<상태>" data-poll=…>` 로 싸고, 묻는 상태(명령 보임·기다리는 중·설치 중·확인할 것·시간 지남)에서
  화면 안 스크립트가 보이는 동안 5초마다 `/install/state` 를 부른다. 머리 줄(또는 명령 화면의 상태 줄)은 `data-head data-h="<서버가 그린 조각>"` 이라
  스크립트는 조각이 달라졌을 때만 갈아 끼운다. 처음·상한·관리자 차례·이어짐 화면은 묻지 않는다.
- **`/token` 의 두 카드.** 발급 카드와 연결 토큰 발급 직후 카드만 같은 꼴(`.inst`)을 쓴다 — 이 모듈의 `token_issue_card`·`token_fresh_card` 를
  `portal.render_token` 이 부른다. 요청 토큰·목록·「도메인으로 열기」·기계 토큰은 그대로다.

`portal` 과 서로 싣는다 — 이 모듈이 먼저 다 실리므로 `portal` 의 이름은 부를 때 찾는다(`asks_portal` 과 같다)."""
import itertools
import json
import shlex

import sitecfg
import tracker

from server import conf, conntoken, db, install_srv, people_srv, portal, webauth
from server.app import json_response

FOLDER = "~/git/watchdog-team"                 # 클론 자리 — 코드 상수(판단표 4절 18)
POLL = frozenset(("live", "livefull", "installing", "pending", "expired"))   # 화면이 스스로 묻는 상태(명령 화면 `shown` 은 따로)
JOINED = ("joined", "joinedleft")
NAME_EMPTY = "이름이 비었다. 명령을 쓸 PC 의 이름을 적는다."
NAME_LONG = f"이름은 {conntoken.LABEL_MAX}자까지다."
TEN = conntoken.MAX_PER_PERSON
STATE_PATH = "/install/state"


# ── 조각 ──────────────────────────────────────────────────────────────

def esc(v):
    return portal.esc(v)


def href(path):
    return portal.href(path)


def N(v):
    return f'<span class="num">{esc(v)}</span>'


def nb(inner):
    return f'<span class="nb">{inner}</span>'


def pill(kind, text):
    return f'<span class="pill {kind}">{esc(text)}</span>'


def pc(label):
    return f'<span class="pc">{esc(label)}</span>'


def state_line(kind, word, head, meta):
    return f'<p class="state">{pill(kind, word)}<b>{head}</b><span class="meta">{meta}</span></p>'


def hm(stamp, today):
    """`tracker._now()` 글의 시각 — 오늘이면 `14:40`, 다른 날이면 `12-20 14:40`(서버 시계)."""
    return stamp[11:16] if stamp[:10] == today else f"{stamp[5:10]} {stamp[11:16]}"


def url_html(quoted):
    """명령에 끼운 주소 — 줄이 바뀔 수 있게 마지막 `/` 뒤에 `<wbr>` 를 둔다(복사되는 글에는 안 든다)."""
    out = esc(quoted)
    i = out.rfind("/")
    return out if i < 0 else out[:i + 1] + "<wbr>" + out[i + 1:]


def _sq(text):
    """항상 작은따옴표로 싼 셸 글."""
    return "'" + text.replace("'", "'\\''") + "'"


def repo():
    """공개 저장소 주소 — 없으면 빈 글(꼴이 틀린 값은 서버가 뜰 때 걸러지므로 여기서는 없는 것으로 본다)."""
    try:
        return conf.public_repo()
    except sitecfg.SiteError:
        return ""


def blocked(conn):
    """`(까닭, install_srv.info)` — 명령을 낼 수 없는 까닭은 `release`(서버 번호 0)·`url`(공개 주소 없음)·`repo`(공개 저장소 주소 없음)
    가운데 하나이고, 낼 수 있으면 빈 글이다."""
    info = install_srv.info(conn)
    if info is None:
        return "release", None
    if not conf.public_url_set():
        return "url", info
    if not repo():
        return "repo", info
    return "", info


class Ctx:
    """한 화면을 그리는 동안의 작은 짐 — 로그인한 사람(폼의 CSRF 값)과 요소 번호표."""

    def __init__(self, sess):
        self.sess = sess
        self.ids = itertools.count(1)

    def nid(self, prefix):
        return f"{prefix}{next(self.ids)}"


class View(Ctx):
    """`/install` 한 번의 읽기 — 상태 사전(`install_srv.state`)과 그 위에 얹은 `norelease`."""

    def __init__(self, conn, sess, error=""):
        super().__init__(sess)
        self.conn, self.error = conn, error
        self.why, self.info = blocked(conn)
        self.now = tracker._now()
        self.today = self.now[:10]
        self.d = install_srv.state(conn, sess.user_id, self.now)
        self.st = "norelease" if self.why else self.d["state"]
        self.label = self.d["label"]
        self.release = self.info["release"] if self.info else 0
        self.url = conf.public_url()
        self.admin = people_srv.can_admin(conn, sess.user_id)

    def t(self, key):
        return N(hm(self.d[key], self.today))


# ── 상태 줄 ───────────────────────────────────────────────────────────

def head_html(v):
    """상태 카드의 머리 줄 — `/install/state` 의 `html`. 줄이 없는 상태(처음·상한·관리자 차례)는 빈 글."""
    st, d = v.st, v.d
    who = pc(v.label)
    if st in ("live", "livefull"):
        return state_line("idle", "기다리는 중", f"「{who}」 명령",
                          f"{v.t('created')} 에 만듦 · {N(d['left_min'])}분 남음({v.t('ends')} 까지)")
    if st == "installing":
        return state_line("idle", "설치 중", f"「{who}」", f"{v.t('used_at')} 에 돌기 시작했다")
    if st == "pending":
        return state_line("bad", "확인할 것", f"「{who}」 설치가 아직 팀에 이어지지 않았다", f"{v.t('used_at')} 에 돌기 시작했다")
    if st == "expired":
        return state_line("idle", "시간 지남", f"「{who}」 명령", f"{v.t('ends')} 에 끝났다")
    if st in JOINED:
        ver = f" · 관제소 {N('r' + str(d['version']))}" if d["version"] is not None else ""
        return state_line("ok", "이어짐", f"「{who}」", f"{v.t('joined_at')} 에 팀에 이어졌다{ver}")
    return ""


def cmd_html(v):
    """명령이 보이는 화면의 상태 줄 — `/install/state?at=cmd` 의 `html`. 설치 중·확인할 것·시간 지남에서 줄만 바뀐다."""
    st = v.st
    who = pc(v.label)
    if st in ("live", "livefull"):
        return state_line("idle", "기다리는 중", f"「{who}」에서 아직 돌리지 않았다", "돌리면 이 자리가 저절로 바뀐다")
    if st == "installing":
        return state_line("idle", "설치 중", f"「{who}」에서 {v.t('used_at')} 에 돌기 시작했다",
                          "끝나면 이 화면이 저절로 「이어짐」으로 바뀐다")
    if st in ("pending", "expired"):
        return head_html(v)
    return ""


def head_box(h):
    """머리 줄을 싼 자리 — 스크립트가 서버가 그린 조각과 견주려고 조각을 `data-h` 에 든다."""
    return f'<div data-head data-h="{esc(h)}">{h}</div>'


# ── 복사·폼 ───────────────────────────────────────────────────────────

def copybox(ctx, inner, *, primary=False, label="복사", cls="one", aria="명령"):
    i = ctx.nid("c")
    return (f'<div class="cmd {cls}" id="{i}" role="group" aria-label="{esc(aria)}">{inner}</div>'
            f'<div class="acts"><button type="button"{" class=primary" if primary else ""} data-copyfrom="{i}">{esc(label)}</button>'
            '<span class="meta said" aria-live="polite"></span></div>')


def make_form(ctx, button, *, primary=False, value="", label="깔 PC 의 이름 — 예: 타워, 노트북", bad="", noph=False):
    """이름을 받는 폼 — `bad` 가 있으면 칸 바로 아래에 그 오류를 단다."""
    e = ctx.nid("e")
    cls = " ".join(c for c, on in (("primary", primary), ("noph", noph)) if on)
    err = f'<span class="fielderr" id="{e}">{esc(bad)}</span>' if bad else ""
    aria = f' aria-invalid="true" aria-describedby="{e}"' if bad else ""
    btn_cls = f' class="{cls}"' if cls else ""
    return (f'<form class="make" method="post" action="{esc(href("/install/new"))}">{portal.hidden(portal.CSRF_FIELD, ctx.sess.csrf)}'
            f'<label class="field{" bad" if bad else ""}"><span class="flabel">{esc(label)}</span>'
            f'<input type="text" name="label" maxlength="{conntoken.LABEL_MAX}" required pattern=".*\\S.*" title="이름을 한 글자 이상 적는다" '
            f'autocomplete="off" value="{esc(value)}"{aria}>{err}</label>'
            f'<button type="submit"{btn_cls}>{esc(button)}</button></form>')


def tennote():
    return (f'<p class="tennote">연결 토큰이 {TEN}개라 새로 만들 수 없다. '
            f'<a href="{esc(href("/token"))}">내 연결 토큰</a>에서 하나를 먼저 폐기한다.</p>')


def form_or_note(v, button, **kw):
    """새로 만드는 폼 — 연결 토큰이 열 개면 그 자리에 「하나를 먼저 폐기한다」가 선다."""
    return tennote() if v.d["left"] <= 0 else make_form(v, button, **kw)


HOOK = ('<details class="sm"><summary>웹훅 만드는 법</summary><ol>'
        '<li>Discord 에서 「서버 설정」, 「연동」, 「웹후크」를 차례로 연다. 내가 관리하는 서버면 되고, 혼자 보는 채널이면 충분하다.</li>'
        '<li>「새 웹후크」를 누르고 알림이 올 채널을 고른다.</li>'
        '<li>「웹후크 URL 복사」를 누른다. 이 주소만 있으면 누구나 그 채널에 글을 쓰므로 남에게 주지 않는다.</li></ol></details>')


# ── 명령 ──────────────────────────────────────────────────────────────

def join_line(v):
    """`bin/install --join <주소>` 까지(코드 없이) — 앞은 `<code>` 안의 HTML, 코드를 이을 자리는 부르는 쪽이다."""
    return f'{FOLDER}/<wbr>bin/install {nb("--join")} {url_html(shlex.quote(v.url))}'


def command_html(v, code):
    """두 줄 — 첫 줄은 ` &&` 로 끝난다. 복사되는 글은 두 `<code>` 의 글을 줄바꿈으로 이은 것이다."""
    first = (f'<code>[ -d {FOLDER} ] || git clone {nb("--branch " + esc(shlex.quote("r" + str(v.release))))} '
             f'{url_html(shlex.quote(repo()))} {nb(FOLDER)} &amp;&amp;</code>')
    second = f'<code>{join_line(v)} <span class="nb" data-code>--code {esc(code)}</span></code>'
    return first + second


def again_html(v):
    return f"<code>{join_line(v)}</code>"


# ── 카드 ──────────────────────────────────────────────────────────────

def pcs_line(v):
    pcs = v.d["pcs"]
    names = ", ".join(esc(p["label"]) + (f"(r{p['version']})" if p["version"] is not None else "") for p in pcs)
    head = f"팀에 이어진 내 PC: {names}" if pcs else "팀에 이어진 내 PC 는 아직 없다"
    return f'<p class="meta pcs">{head} · 연결 토큰 {N(v.d["live_tokens"])}/{N(TEN)}</p>'


def need_card(v):
    return f'''<h2>깔 PC 에 있어야 하는 것</h2>
    <dl class="need">
      <dt>운영체제</dt><dd>리눅스, 또는 Windows 의 WSL2(systemd 켬). 맥에는 깔리지 않는다.</dd>
      <dt>깔려 있는 것</dt><dd>로그인한 Claude Code, Python 3.11 이상, git</dd>
      <dt>닿는 곳</dt><dd>그 PC 에서 이 화면과 github.com 이 열리면 된다.</dd>
      <dt>Discord 웹훅</dt><dd>설치가 물어보는 주소다. 관제소의 알림이 이리로 나가므로 비워 둘 수 없다.{HOOK}</dd>
      <dt>이미 관제소가 있으면</dt><dd>같은 명령으로 팀에 든다. 이슈, 설정, 웹훅은 그대로고 관제소가 둘이 되지 않는다.</dd>
    </dl>'''


def life_line(v):
    return (f'<p class="meta">명령은 만든 때부터 {N(install_srv.LIFE_MIN)}분 안에 한 번 쓴다. '
            f'깔리는 것은 팀 버전 {N("r" + str(v.release))} 다.</p>')


def other_card(v, live_code=False):
    """다른 PC 에 깔기 접힘 — 이름 오류가 나면 이 폼이 그 화면의 폼이라 접힘을 편다."""
    warn = (f"<p>「{pc(v.label)}」에 위 명령을 먼저 붙인다. 그 전에 새로 만들면 위 명령은 못 쓴다.</p>" if live_code else "")
    form_ = form_or_note(v, "새 명령 만들기" if live_code else "설치 명령 만들기", bad=v.error)
    return (f'<div class="card other"><details{" open" if v.error else ""}><summary>다른 PC 에 깔기</summary>'
            f'{warn}{form_}{pcs_line(v)}</details></div>')


def pcnote(v):
    a = v.nid("a")
    return (f'<div class="card ph"><p><b>명령은 관제소를 깔 PC 의 터미널에서 돈다.</b> 그 PC 의 브라우저로 이 주소를 연다.</p>'
            f'<p class="addr" id="{a}">{url_html(v.url + "/install")}</p>'
            f'<div class="acts"><button type="button" class="primary" data-share="{a}">주소 보내기</button>'
            f'<button type="button" data-copyfrom="{a}">주소 복사</button><span class="meta said" aria-live="polite"></span></div></div>')


def full_card(v, what):
    return (f'<div class="card stop"><p class="state">{pill("bad", "상한에 닿음")}<b>연결 토큰이 {N(TEN)}개라 새 명령을 만들 수 없다</b></p>'
            f'<p>{what}</p>'
            f'<div class="acts"><a class="btn primary" href="{esc(href("/token"))}">내 연결 토큰에서 폐기하기</a></div>'
            '<p class="meta">「마지막 사용」이 오래됐거나 「아직 안 씀」인 것부터 본다. 폐기한 PC 의 관제소는 곧바로 팀 서버에 못 닿는다.</p></div>')


def full_note():
    return f"연결 토큰은 PC 가 팀 서버에 들어오는 열쇠다. PC 마다 하나씩 생기고 한 사람이 {N(TEN)}개까지 가진다. 안 쓰는 PC 의 것을 폐기하면 다시 만들 수 있다."


def full_live_note(v):
    return f"터미널이 「연결 토큰이 10개다」로 멈췄으면 안 쓰는 것을 하나 폐기하고, 「{pc(v.label)}」에서 같은 명령을 다시 친다. 그 명령은 아직 쓸 수 있다."


def trouble(v):
    """도움말 — 모든 상태에 선다. 「확인할 것」은 같은 줄을 카드에 이미 보이므로 이 안에는 두지 않는다."""
    again = ""
    if v.st != "pending" and conf.public_url_set():
        again = f'<div class="again"><p>명령을 잃었으면 이 줄을 대신 친다.</p>{copybox(v, again_html(v))}</div>'
    return f'''<div class="card" id="help">
  <details{" open" if v.st == "pending" else ""}>
    <summary>설치가 멈췄거나 팀 연결이 끊겼을 때</summary>
    <p>터미널의 마지막 줄이 까닭이다. 고친 뒤 <b>같은 명령을 다시 친다.</b> 이미 된 단계는 건너뛴다.</p>
    <p><b>새 명령을 만드는 때는 하나다.</b> 마지막 줄이 「포털에서 명령을 새로 받는다」고 할 때다.</p>
    {again}
    <dl class="trouble">
      <dt>「웹훅을 받지 못했다」</dt>
      <dd>웹훅 없이는 설치가 끝나지 않는다. 만들어 온 뒤 다시 친다.{HOOK}</dd>
      <dt>「도착하지 않았다고 답했다」</dt>
      <dd>웹훅이 다른 채널의 것이다. <code>rm ~/.watchdog/discord-webhook</code> 을 치고 다시 치면 웹훅을 새로 묻는다.</dd>
      <dt>「systemd 사용자 서비스를 쓸 수 없다」</dt>
      <dd>WSL2 면 터미널이 적은 두 줄을 <code>/etc/wsl.conf</code> 에 넣고, PowerShell 에서 <code>wsl --shutdown</code> 을 친 뒤 다시 연다.</dd>
      <dt>「fatal: unable to access」 뒤에 github.com 주소</dt>
      <dd>그 PC 가 GitHub 에 닿지 못했다. 바뀐 것은 없다.</dd>
      <dt>「팀 서버에 닿지 못했다」</dt>
      <dd>그 PC 의 브라우저로 이 화면이 열리는지 본다. 바뀐 것은 없다.</dd>
      <dt>「연결 토큰이 10개다」</dt>
      <dd><a href="{esc(href("/token"))}">내 연결 토큰</a>에서 안 쓰는 것을 하나 폐기한다.</dd>
      <dt>「깔렸지만 팀에 이어지지 않았다」</dt>
      <dd>관제소는 돈다. 터미널이 그 줄에 적은 것을 고친다.</dd>
      <dt>「코드가 낡았거나 이미 썼다」, 「저장된 연결 토큰이 없다」, 관제소의 「팀 연결이 끊겼다」</dt>
      <dd>이 화면에서 새 명령을 만들어 그 PC 에서 친다. 이슈와 설정은 그대로다.</dd>
    </dl>
  </details>
</div>'''


# ── 상태마다 서는 화면 ────────────────────────────────────────────────

def body_first(v):
    return (f'{pcnote(v)}<div class="card">{need_card(v)}'
            f'{make_form(v, "설치 명령 만들기", primary=True, bad=v.error, noph=True)}{life_line(v)}</div>')


def body_full(v):
    return full_card(v, full_note())


def body_live(v):
    who = pc(v.label)
    remake = form_or_note(v, "앞 명령을 버리고 새로 만들기", value=v.label, bad=v.error)
    return (f'<div class="card">{head_box(head_html(v))}'
            f'<p>아직 「{who}」에서 돌리지 않았다. 복사해 둔 명령을 붙이면 이 자리가 저절로 「설치 중」으로 바뀐다.</p>'
            f'<details class="remake"{" open" if v.error else ""}><summary>명령을 잃었거나 다른 PC 에 깔 때</summary>'
            f'<p>새로 만들면 「{who}」의 앞 명령은 못 쓴다. 한 번에 한 PC 씩 붙인다.</p>{remake}</details></div>')


def body_livefull(v):
    return (f'<div class="card">{head_box(head_html(v))}<p>아직 「{pc(v.label)}」에서 끝나지 않았다.</p></div>'
            f'{full_card(v, full_live_note(v))}')


def body_installing(v):
    return (f'<div class="card">{head_box(head_html(v))}'
            '<p>끝나면 이 자리가 저절로 「이어짐」으로 바뀐다. 터미널이 묻는 것이 있으면 답한다.</p></div>'
            f'{other_card(v)}')


def body_pending(v):
    who = pc(v.label)
    remake = form_or_note(v, "새 명령 만들기", value=v.label, bad=v.error)
    return (f'<div class="card">{head_box(head_html(v))}'
            f'<p>「{who}」 터미널의 마지막 줄이 까닭이다. 고친 뒤 <b>같은 명령을 다시 친다.</b> 이미 된 단계는 건너뛴다.</p>'
            f'<p>명령을 잃었으면 이 줄을 대신 친다. 시간 제한이 없다.</p>{copybox(v, again_html(v), primary=True)}'
            f'<details class="remake"{" open" if v.error else ""}><summary>마지막 줄이 「포털에서 명령을 새로 받는다」고 할 때</summary>'
            f'{remake}</details></div>')


def body_joined(v):
    who = pc(v.label)
    extra = ""
    if v.st == "joinedleft":
        extra = (f'<p>앞에서 멈춘 설치가 쓰지 않은 토큰을 하나 남겼다. <a href="{esc(href("/token"))}">내 연결 토큰</a>에서 '
                 f'「아직 안 씀」인 「{who}」 토큰을 폐기한다.</p>')
    return (f'<div class="card">{head_box(head_html(v))}'
            f'<p>팀 이슈는 관제소의 「이슈」에 있다. <span class="ph">「{who}」의 브라우저로 연다.</span></p>'
            # 「이 PC 의 관제소 열기」는 관제소의 기본 주소를 쓴다(다른 포트로 깐 관제소는 `watchdog url` 줄이 맡는다)
            '<div class="acts dk"><a class="btn primary" href="http://127.0.0.1:8097/issues" target="_blank" rel="noopener">이 PC 의 관제소 열기</a>'
            f'<span class="meta">「{who}」에서 보고 있을 때 열린다.</span></div>'
            f'<p>안 열리면 「{who}」의 터미널에 <code>watchdog url</code> 을 친다. 나온 주소가 관제소다.</p>'
            '<p class="meta">이슈에 세션을 띄우려면 관제소의 「저장소」에서 일할 저장소를 더한다.</p>'
            f'<p class="meta ph">폰에서 관제소를 보려면 <a href="{esc(href("/token"))}">내 연결 토큰</a>에서 「도메인으로 열기」를 허용한다.</p>'
            f'{extra}</div>{other_card(v)}')


def body_expired(v):
    return (f'<div class="card">{head_box(head_html(v))}<p>쓰지 않은 명령이라 바뀐 것은 없다. 새로 만들어 붙인다.</p>'
            f'{make_form(v, "새 명령 만들기", primary=True, value=v.label, bad=v.error)}{pcs_line(v)}</div>')


REASON = {
    "release": ("팀 서버가 발행본이 아니라서 팀원이 관제소를 설치할 수 없습니다. 서버를 발행본으로 올려 주세요.{tail}",
                "팀 서버를 발행본으로 올리면 열린다. 절차는 관제소 문서의 배포에 있다.",
                "명령은 팀 서버의 버전 번호로 깔 버전을 정하는데 지금 서버에는 번호가 없다. 이미 깐 관제소는 그대로 돈다."),
    "url": ("팀 서버에 공개 주소가 적혀 있지 않아 팀원이 관제소를 설치할 수 없습니다. 사이트 설정에 공개 주소를 적어 주세요.",
            "팀 서버의 사이트 설정에 공개 주소(<code>[console] url</code>)를 적으면 열린다. 절차는 관제소 문서의 배포에 있다.",
            "명령은 팀 서버의 공개 주소를 싣는데 지금 서버에는 적어 둔 주소가 없다. 이미 깐 관제소는 그대로 돈다."),
    "repo": ("팀 서버에 공개 저장소 주소가 적혀 있지 않아 팀원이 관제소를 설치할 수 없습니다. 사이트 설정에 공개 저장소 주소를 적어 주세요.{tail}",
             "팀 서버의 사이트 설정에 공개 저장소 주소(<code>[server] public_repo</code>)를 적으면 열린다. 절차는 관제소 문서의 배포에 있다.",
             "명령은 공개 저장소에서 관제소를 받는데 지금 서버에는 그 저장소 주소가 없다. 이미 깐 관제소는 그대로 돈다."),
}


def body_norelease(v):
    message, todo, why = REASON[v.why]
    if v.admin:
        mid = f"<p>{todo}</p>"
    else:
        names = portal.admin_names(v.conn)
        tail = f" {v.url}/install" if conf.public_url_set() else ""        # 주소를 적어 둔 사이트만 — 아니면 바인드에서 지은 값이라 남에게 못 건넨다
        mid = (f'<p>관리자({esc(names)})에게 이 글을 보낸다.</p>'
               + copybox(v, esc(message.format(tail=tail)), primary=True, label="글 복사", cls="one say", aria="관리자에게 보낼 글"))
    return (f'<div class="card"><p class="state">{pill("idle", "관리자 차례")}<b>지금은 설치 명령을 만들 수 없다</b></p>'
            f'{mid}<p class="meta">{why}</p></div>')


def body_shown(v, code):
    """명령 보임 — `POST /install/new` 의 응답에만 선다. 평문 코드는 여기가 전부다."""
    who = pc(v.label)
    i = v.nid("c")
    return (f'<div class="card"><h2>「{who}」에 붙일 명령</h2>'
            f'<p class="meta">이 화면에서만 보인다. 잃으면 새로 만든다 · {v.t("ends")} 까지({N(install_srv.LIFE_MIN)}분) 한 번 쓴다</p>'
            f'<p class="ph"><b>폰에서는 돌지 않는다.</b> 「{who}」에 보내 터미널에 붙인다. 남에게 주면 그 PC 가 내 이름으로 이어진다.</p>'
            f'<div class="cmd" id="{i}" role="group" aria-label="설치 명령, 두 줄">{command_html(v, code)}</div>'
            f'<div class="acts"><button type="button" class="primary" data-copyfrom="{i}" autofocus>복사</button>'
            f'<button type="button" class="ph" data-share="{i}">보내기</button>'
            '<span class="meta said" aria-live="polite">두 줄이 명령 하나다. 한꺼번에 붙이고 Enter 를 누른다.</span></div>'
            f'<div class="live" aria-live="polite" data-head data-h="{esc(cmd_html(v))}">{cmd_html(v)}</div>'
            f'{asks_html(v)}'
            '<p>성공하면 터미널의 마지막 줄이 이렇다.</p>'
            f'<div class="cmd one"><code>팀에 이어졌다 — {esc(v.sess.login)}, r{esc(v.release)}</code></div>'
            '<p>그러면 이 화면도 「이어짐」으로 바뀌고 관제소를 여는 법이 나온다.</p></div>'
            f'{other_card(v, True)}')


def asks_html(v):
    return f'''<p><b>처음 까는 PC 에서는 터미널이 두 번 묻는다.</b></p>
    <ul>
      <li>「Discord 웹훅 URL」 — 알림을 받을 채널의 웹훅을 붙인다. 붙여도 글자는 안 보인다. 이때는 명령을 이미 쓴 뒤라 {N(install_srv.LIFE_MIN)}분에 걸리지 않는다.{HOOK}</li>
      <li>「Discord 에 도착했나요?」 — 그 채널에 시험 알림이 왔으면 <code>y</code> 를 친다.</li>
    </ul>
    <p>이미 관제소가 있는 PC 에서는 웹훅을 묻지 않는다. 이슈와 설정은 그대로고, 코드 폴더만 <code>{FOLDER}</code> 으로 바뀐다. 옛 폴더는 지워지지 않는다.</p>'''


BODIES = {"first": body_first, "full": body_full, "norelease": body_norelease, "live": body_live, "livefull": body_livefull,
          "installing": body_installing, "pending": body_pending, "joined": body_joined, "joinedleft": body_joined,
          "expired": body_expired}


# ── 스크립트 ──────────────────────────────────────────────────────────

# 복사와 보내기(시안 `common.js`) — 단추 하나가 「복사했다」면 다른 단추는 「복사」로 돌아간다. 못 하면 글을 골라 두고 그렇다고 말한다.
COMMON_JS = r"""(()=>{
const PHONE_Q=matchMedia('(max-width:1179px) and (pointer:coarse)');
const all=q=>[...document.querySelectorAll(q)];
const textOf=el=>{const c=el.querySelectorAll('code');return c.length?[...c].map(x=>x.textContent).join('\n'):el.textContent};
if(!navigator.share)for(const b of all('[data-share]')){const n=b.nextElementSibling;b.style.display='none';if(b.classList.contains('primary')){n.classList.add('primary');n.classList.remove('noph')}}
document.addEventListener('click',e=>{const x=e.target.closest('[data-copyfrom],[data-share]');if(!x)return;
  const src=document.getElementById(x.dataset.copyfrom||x.dataset.share),text=textOf(src),said=x.parentElement.querySelector('.said');
  const fail=()=>{const r=document.createRange();r.selectNodeContents(src);const s=getSelection();s.removeAllRanges();s.addRange(r);
    said.textContent=PHONE_Q.matches?'복사하지 못해 글을 골라 두었다. 고른 글을 눌러 복사한다.':'복사하지 못해 글을 골라 두었다. Ctrl+C 로 복사한다.'};
  if(x.dataset.share){navigator.share?navigator.share(src.classList.contains('addr')?{url:text}:{text}).catch(err=>{if(err.name!=='AbortError')fail()}):fail();return}
  const done=()=>{for(const b of all('[data-copyfrom]'))if(b.dataset.was&&b!==x){b.textContent=b.dataset.was;delete b.dataset.was}
    if(!x.dataset.was)x.dataset.was=x.textContent;x.textContent='복사했다'};
  navigator.clipboard?navigator.clipboard.writeText(text).then(done,fail):fail()});
})();"""

# 화면이 스스로 묻는다 — 보이는 동안 5초마다, 화면을 연 지 한 시간이면 멈춘다. 상태가 바뀌면 /install 을 다시 열고(명령 화면은 「이어짐」일 때만),
# 같은 상태에서 머리 줄의 글만 달라졌으면 그 줄만 갈아 끼운다. 글을 치고 있는 칸이 있으면 넘어가지 않고 다음 차례에 다시 본다. 401 이면 멈춘다.
POLL_JS = r"""(()=>{
const root=document.querySelector('.inst[data-poll]');if(!root)return;
const cur=root.dataset.s,cmd=cur==='shown',home=root.dataset.home,url=root.dataset.poll+(cmd?'?at=cmd':'');
const box=root.querySelector('[data-head]'),started=Date.now();let timer=0,busy=false;
const typing=()=>[...root.querySelectorAll('input[type=text]')].some(i=>i.value!==i.defaultValue);
const stop=()=>{clearInterval(timer);timer=0};
async function tick(){
  if(document.hidden||busy)return;
  if(Date.now()-started>36e5){stop();return}
  busy=true;
  try{
    const r=await fetch(url,{cache:'no-store',headers:{Accept:'application/json'}});
    if(r.status===401){stop();return}
    if(!r.ok)return;
    const j=await r.json();
    if(cmd?String(j.state).startsWith('joined'):j.state!==cur){if(!typing()){stop();location.replace(home)}return}
    if(box&&j.html&&j.html!==box.dataset.h){box.innerHTML=j.html;box.dataset.h=j.html}
  }catch(e){}finally{busy=false}
}
timer=setInterval(tick,5000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&timer)tick()});
})();"""


def script(js):
    return f"<script>{js}</script>"


def replace_url(path):
    """폼의 응답이 제 주소를 그 화면의 것으로 바꿔 적는 스크립트 — 새로고침이 폼을 다시 보내지 않게 한다."""
    where = json.dumps(href(path)).replace("</", "<\\/")
    return script(f'history.replaceState(null, "", {where});')


def wrap(v, inner, st, *, replace=False):
    """본문 바깥 — `.inst` 와 머리 글, 도움말, 스크립트."""
    poll = f' data-poll="{esc(href(STATE_PATH))}"' if st in POLL or st == "shown" else ""
    scripts = script(COMMON_JS) + (script(POLL_JS) if poll else "")
    if replace:                                    # 새로고침이 새 명령을 만들지 않게 주소를 `/install` 로 바꿔 적는다(판단 13)
        scripts += replace_url("/install")
    return (f'<div class="inst" data-s="{st}"{poll} data-home="{esc(href("/install"))}">'
            '<div id="top"><h1>관제소 설치</h1>'
            '<p class="lead">팀 서버를 거쳐 깐 관제소에는 팀 이슈가 보인다. PC 마다 한 번, 그 PC 의 터미널에서 명령을 돌린다.</p></div>'
            f'{inner}{trouble(v)}</div>{scripts}')


# ── 라우트 ────────────────────────────────────────────────────────────

def render(conn, sess, req, error):
    """`GET /install` — `portal.screen` 이 부른다. `error` 는 이름 오류 글이고 그 화면의 폼 아래에 선다."""
    v = View(conn, sess, error)
    # 거절된 POST 의 화면도 주소를 `/install` 로 바꿔 적는다 — 새로고침이 다시 POST 하면 그 사이 까닭이 풀렸을 때 살아 있는 앞 명령을 버린다
    return wrap(v, BODIES[v.st](v), v.st, replace=req.method == "POST"), "관제소 설치"


def new(conn, sess, form_):
    """`POST /install/new` — 이름을 받아 명령을 만든다. 서버 번호 0·공개 주소 없음·공개 저장소 주소 없음, 연결 토큰 열 개는 409 이고
    오류 카드 없이 그 화면을 다시 그린다(화면이 이미 까닭을 말한다). 이름 오류는 400 이고 폼 아래에 선다."""
    why, _info = blocked(conn)
    if why:
        raise portal.Refused(409, "")
    label = " ".join(portal.first(form_, "label").split())
    if not label:
        raise portal.Refused(400, NAME_EMPTY)
    if len(label) > conntoken.LABEL_MAX:
        raise portal.Refused(400, NAME_LONG)
    try:
        code = install_srv.create(conn, sess.user_id, label)
    except conntoken.TooMany:
        raise portal.Refused(409, "") from None
    except ValueError as e:
        raise portal.Refused(400, str(e)) from None
    v = View(conn, sess)
    return portal.html_response(200, portal.page(conn, "관제소 설치", wrap(v, body_shown(v, code), "shown", replace=True),
                                                   sess=sess, active="/install"))


def state_route(req):
    """`GET /install/state` — `{"state", "html"}`. 로그인이 없으면 302 가 아니라 401 JSON 이다(스크립트가 읽는다)."""
    conn = db.connect()
    try:
        sess = webauth.session(conn, req.headers)
        headers = (("Cache-Control", "no-store"),) + portal.NO_FRAME
        if sess is None:
            return json_response(401, {"error": "no_session", "message": "로그인이 끝났다 — 화면을 새로 열고 다시 로그인한다"}, headers)
        v = View(conn, sess)
        html = cmd_html(v) if req.arg("at") == "cmd" else head_html(v)
        return json_response(200, {"state": v.st, "html": html}, headers)
    finally:
        conn.close()


# ── /token 의 두 카드 ─────────────────────────────────────────────────

def token_issue_card(conn, sess, *, primary=True):
    """`/token` 의 발급 카드 — 위에 한 줄(새 PC 는 여기서 발급하지 않는다, 판단 26). 그 줄은 `/install` 이 명령을 낼 수 있는 서버에서만 선다 —
    막힌 서버에서 세우면 새 PC 를 까는 팀원이 「관리자 차례」로 가서 갈 곳이 없다. 발급 직후에는 카드의 「복사」만 채운 단추라 `primary` 를 끈다."""
    ctx = Ctx(sess)
    scope = ('<select name="scope"><option value="">연결 토큰 — 내 PC 의 관제소용</option>'
             f'<option value="{conntoken.ASK}">요청 토큰 — 터미널의 Claude 용</option></select>')
    form_ = (f'<form class="make" method="post" action="{esc(href("/token/new"))}">{portal.hidden(portal.CSRF_FIELD, ctx.sess.csrf)}'
             f'<label class="field"><span class="flabel">갈래</span>{scope}</label>'
             '<label class="field"><span class="flabel">이름표(이 토큰을 쓸 PC)</span>'
             f'<input type="text" name="label" placeholder="타워" maxlength="{conntoken.LABEL_MAX}" required autocomplete="off"></label>'
             f'<button type="submit"{" class=primary" if primary else ""}>발급</button></form>')
    lead = "" if blocked(conn)[0] else (
        f'<p><b>새 PC 에 관제소를 까는 거면 여기서 발급하지 않는다.</b> <a href="{esc(href("/install"))}">관제소 설치</a>의 명령이 토큰까지 받아 둔다.</p>')
    return f'<div class="inst" data-s="token"><div class="card"><h2>발급</h2>{lead}{form_}</div></div>'


def token_fresh_card(conn, sess, label, token):
    """연결 토큰 발급 직후 카드 — 토큰이 든 한 줄과 「복사」, 주소 칸은 접힘. 평문은 이 응답 한 번뿐이다. `/install` 이 막힌 서버에서는 새로 까는
    사람도 이 토큰을 쓰므로 토큰을 바꾼다는 말과 폐기하라는 말을 빼고, 토큰과 주소를 펴 둔다."""
    ctx = Ctx(sess)
    one = f"(umask 077; printf '%s\\n' {_sq(token)} > ~/.watchdog/team-token) && watchdog team check"
    same = sum(1 for t in conntoken.list_for(conn, sess.user_id) if t["scope"] == "" and t["label"] == label)
    if same >= 2:
        count = "둘" if same == 2 else f"{same}개"
        after = f"그 뒤 아래 목록에서 「{esc(label)}」 {count} 가운데 만든 때가 이른 것을 폐기한다."
    else:
        after = "그 뒤 앞에 쓰던 토큰을 폐기한다."
    shut = bool(blocked(conn)[0])
    what = "이 토큰을 쓸 PC 의" if shut else f"이미 팀에 이어진 「{esc(label)}」의 토큰을 바꾼다. 그 PC 의"
    done = "토큰이 맞는 것이다." if shut else f"바뀐 것이다. {after}"
    new_pc = "" if shut else (f'<p>새로 까는 거였으면 이 토큰을 폐기하고 <a href="{esc(href("/install"))}">관제소 설치</a>에서 명령을 받는다.</p>')
    return ('<div class="inst" data-s="tokennew"><div class="card"><h2>새 연결 토큰 — 지금 한 번만 보인다</h2>'
            f'<p class="meta">이름표 {esc(label)}. 이 화면을 닫으면 다시 볼 수 없다(잃으면 폐기하고 새로 받는다).</p>'
            f'<p>{what} 터미널에 이 한 줄을 붙인다. 토큰은 줄 안에 들어 있다.</p>'
            f'{copybox(ctx, "<code>" + esc(one) + "</code>", primary=True)}'
            f'<p>「서버 …, 나 {esc(sess.login)}」가 나오면 {done}</p>'
            f'<details class="sm"{" open" if shut else ""}><summary>토큰만 따로 쓰기, 「팀 서버 주소가 없다」고 할 때</summary>'
            f'{copybox(ctx, "<code>" + esc(token) + "</code>", label="토큰 복사", aria="연결 토큰")}'
            f'<p>그 PC 의 <code>~/.watchdog/site.toml</code> 에 <code>[team]</code> 절과 <code>url = "{esc(conf.public_url())}"</code> 을 적는다.</p></details>'
            f'{new_pc}</div></div>{script(COMMON_JS)}')
