"""관제소 포털 — 아홉 화면과 로그인(이슈 #2294 판 B 3.8, #20059, #20494, #20572, #20594).

포털은 관리 일만 한다(설계자 판단 8) — 이슈 화면은 없다. 예외는 팀원 요청 하나다(이슈 #20494): 관제소가 없는 팀원도 폰에서 읽고
답해야 해서 여기 두되, 요청이 아닌 이슈 번호에는 404 를 내고 이슈 목록·로그·세션은 보이지 않는다. 화면은 아홉이고 첫 화면(`ADMIN_HOME`)이 그리로 가는 목록과 서버 판·
세대·순번을 보인다. 맨 뿌리 `/` 는 내 콘솔이 이어져 있으면 `/c/<아이디>/` 로 보내고, 아니면 첫 화면을 그대로 낸다(이슈 #20046).

| 화면 | 하는 일 | 일지 |
|---|---|---|
| 팀원 요청 `/asks`·`/ask/…` | 목록, 보내기 전 고치고 보내기, 요청 하나 읽고 답하기 — 화면과 폼은 `server/asks_portal.py` 가 든다 | `ask`·`issue`·`decision`·`log` |
| 팀 레포 `/repos` | 목록, 더하기(키·이름표·GitHub `owner/name`·base·묶을 팀 프로젝트), 켜고 끄기 | `repo` `upsert` |
| 팀 프로젝트 `/projects` | 목록, 더하기(키·이름), 이름·상태·브리프 고치기(지우기 없음 — 끝나면 상태 `done`) | `project` `upsert` |
| 팀 설정 `/settings` | `server/settings.py` 의 키(3.9) | `setting` `upsert` |
| 사람 `/people` | 목록(아이디 있는 사람만), 아이디 넣기, 이름 고치기, 끄고 켜기, 관리자 정하고 내리기, 잘못 넣은 사람 지우기(확인 화면 한 번 — 이슈 #20104). 마지막 사람·마지막 관리자·나 자신 보호 | `person` `upsert` · `delete` |
| 관제소 설치 `/install` | 새 PC 에 붙일 설치 명령(30분짜리 일회용 코드가 든 두 줄)을 만들고, 그 명령이 어디까지 갔는지 화면이 스스로 알린다 — 화면과 폼은 `server/install_portal.py` 가, 코드와 상태는 `server/install_srv.py` 가 든다(이슈 #20572) | 없음 |
| 모바일 앱 `/app` | 안드로이드 앱 받기(폰은 단추, PC 는 QR), 까는 차례, 로그인하지 않는 사람에게 건넬 7일짜리 받는 링크 만들고 끄기 — 화면과 폼은 `server/app_portal.py` 가, 앱 파일과 링크는 `server/appfile.py`·`server/applink_srv.py` 가 든다(이슈 #20594) | 없음 |
| 내 연결 토큰 `/token` | 발급(갈래 「연결 토큰」·「요청 토큰」 — 요청 토큰은 `team_ask.py login` 두 줄, 평문은 그 응답에 한 번, 이슈 #20494), 목록(해시 없음, 요청 토큰은 알약), 거두기. 관리자에게는 「기계 토큰」 절이 더 선다(이슈 #20223) | 없음 |
| 보여 주는 중 `/share` | 내 콘솔의 미리보기 하나를 팀원·팀·링크에 허용(확인 화면), 허용한 것의 목록, 끄기 | 없음 |

- **문지기.** 모든 화면은 쿠키 세션(`server/webauth.py`)을 거친다 — 없으면 GET 은 `/login?next=` 로 302, POST 는 403.
  POST 는 폼의 `token` 칸이 그 세션의 CSRF 와 같아야 한다(`webauth.form_ok`, 콘솔 `auth.form_ok` 꼴) — 아니면 403.
- **관리자만(이슈 #20049).** 팀 레포·팀 프로젝트·팀 설정·사람 네 화면은 관리자만 쓴다(`people_srv.can_admin`). 팀원에게는 「팀원 요청」·「관제소 설치」·「모바일 앱」·「내 연결 토큰」·「보여 주는 중」만 메뉴와 첫 화면
  목록에 서고, 나머지는 GET 이든 POST 든 403 과 까닭 한 장이다. 모두에게 여는 화면은 `OPEN_SCREENS` 하나에 적는다 — 새 화면은
  적지 않으면 관리자만이다. 관리자가 아직 없으면 켜진 사람 모두가 쓰고 그렇다고 화면에 적는다.
- **쓰기 한 번 = 한 트랜잭션 = 일지 한 행.** 폼 하나는 개체 하나를 바꾸고, 행 쓰기와 일지 행(`via` 는 `web`)을 같은
  `tx()` 에 넣는다. 바뀐 것이 없으면 아무것도 쓰지 않는다. 설정은 키마다 제 폼이 있다(한 번에 한 키).
- **로그인**은 지금 팀 콘솔의 길(`/login`, `/auth/github/start`, `/auth/github/callback`, `/logout`)을 옮겼다. 사람 목록에
  없는 GitHub 계정은 `/login?err=not-allowed` 다. 첫 사람은 셸에서 `watchdog-server user add <아이디> --admin`.
  사내 출처(`server.lan_url` 의 호스트로 온 요청)는 GitHub 대신 콘솔이 내는 일회용 코드(`/auth/code`)로 들어온다(이슈 #20219 판 2).
- **도메인으로 열기(판 F).** 토큰 줄마다 「도메인으로 열기 허용」(→ 확인 화면 → 허용)·「거두기」 단추(`relay_cell`)가 서고, 뿌리 화면에
  내 콘솔의 연결 상태 한 줄이 선다. 쓰기는 `server.relay.grant`·`revoke_grant` 가 하고(커밋 뒤 허브 닫기·`relay.log`)
  허용은 변경 일지에 행을 남기지 않는다(`relay_grant` 는 동기화 대상이 아니다). 쿠키 세션 + 폼 CSRF — Bearer 로는 못 연다.
- **보여 주는 중(이슈 #20059 판 4).** 콘솔이 `/share?key=&path=&name=` 으로 보내면 확인 화면이 서고, 공유를 켜는 것은 사람이 누른
  폼뿐이다(`/share/add` → `server.relay.start_share`). 세 값은 주소로 온 글이라 믿지 않는다 — 열쇠와 경로의 꼴이 틀리면 400 이고 그
  주소로 가는 링크를 안 낸다. 규칙(기한, 링크는 보기만)은 폼이 아니라 `server/share.py` 가 지킨다.

화면 HTML 은 이 모듈이 스스로 짓는다 — 서버는 콘솔의 `ui` 를 싣지 않는다(`tests/test_server_boundary.py`). 꼴은 콘솔의
카드·알약·`meta` 글 관례를 작게 따른다."""
import html
import re
import secrets
import sys
import time
import urllib.parse

import people
import repos
import tracker

from server import app, app_portal, askfile, asks_portal, conf, conntoken, console_settings, db, install_portal, journal, people_srv, relay, settings, share, version_gate, webauth
from server.app import Response, Route

CSRF_FIELD = "token"
VIA = "web"
# 관리 첫 화면의 주소 — 맨 `/` 와 달리 내 콘솔로 보내지 않는다. 콘솔 메뉴의 「팀 서버 관리」도 이 주소다(`ui.TEAM_ADMIN_PATH`).
# 새 경로가 아니라 쿼리인 까닭: 서버는 콘솔보다 늦게 올라가고, 이 쿼리를 모르는 옛 서버도 같은 첫 화면을 낸다(새 경로면 404).
ADMIN_HOME = "/?admin=1"
# GitHub `owner/name` — 원격 주소를 붙여 넣으면 `repos.github_of` 가 접는다.
OWNER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}$")
BASE_DEFAULT = "main"

SCREENS = (
    ("/asks", "팀원 요청", "팀원에게 묻고 답하기 — 받은 것, 보낸 것, 보내기 전"),
    ("/repos", "팀 레포", "팀 이슈를 띄울 저장소 — 더하기, 켜고 끄기"),
    ("/projects", "팀 프로젝트", "팀 이슈를 묶는 프로젝트 — 더하기, 이름·상태·브리프 고치기"),
    ("/settings", "팀 설정", "팀원 관제소에 건 설정, 팀 이름표, 콘솔 판 허용 폭, 관제소 담당자, 「도메인으로 열기」 스위치"),
    ("/people", "사람", "포털과 서버를 쓰는 사람 — 아이디 넣기, 이름 고치기, 끄고 켜기, 지우기, 관리자 정하기"),
    ("/install", "관제소 설치", "새 PC 에 관제소를 까는 명령 — 만들기, 복사, 이어졌는지 보기"),
    ("/app", "모바일 앱", "안드로이드 폰에 까는 관제소 앱 — 받기, 까는 차례, 받는 링크"),
    ("/token", "내 연결 토큰", "내 PC 의 콘솔이 서버를 부를 때 쓰는 토큰 — 발급, 거두기"),
    ("/share", "보여 주는 중", "내가 남에게 허용한 화면 — 받는 사람, 기한, 끄기"),
)

OPEN_SCREENS = frozenset(("/asks", "/install", "/app", "/token", "/share"))     # 관리자가 아니어도 쓰는 화면 — 나머지는 모두 관리자만이다

LOGIN_ERROR_TEXT = {
    "not-allowed": "이 GitHub 계정은 사람 목록에 없다 — 관리자에게 아이디를 넣어 달라고 하라"
                   "(첫 사람은 서버 머신의 셸에서 watchdog-server user add <아이디> --admin).",
    "github": "GitHub 로그인에 실패했다 — 잠시 뒤 다시 시도하라.",
}

# 사내 출처의 로그인 화면(이슈 #20219 판 2) — `next` 의 `/c/<아이디>` 로 그 사람 콘솔의 직접 주소를 고른다. 고른 콘솔의
# 주인으로 로그인되므로 단추와 안내 글이 그 아이디를 말한다(`{login}`). 공유받은 화면(`/c/<주인>/show/…`)은 단추를 내지 않는다
# — 받은 사람이 주인 콘솔로 가 주인 이름으로 들어가는 길을 막는다(최종 리뷰 I3).
LAN_NEXT_RE = re.compile(r"^/c/([a-z0-9][a-z0-9-]{0,38})(?:/|$)")
LAN_SHARE_RE = re.compile(r"^/c/[a-z0-9][a-z0-9-]{0,38}/show(?:/|$)")
LAN_BUTTON = "{login} 의 관제소에서 로그인"
LAN_HOW = ("사내 주소는 GitHub 대신 관제소가 내는 일회용 코드로 들어온다"
           " — 이 단추로 들어오면 이 브라우저는 {login} 로 로그인된다."
           " {login} 의 관제소 직접 주소가 닿는 기기(그 PC 나 VPN)에서 누른다.")
LAN_SHARED = ("공유받은 화면에는 사내 주소 로그인 단추가 없다 — 도메인 주소로 열거나,"
              " 내 관제소 주소(/c/<내 아이디>/)로 먼저 로그인한 뒤 다시 연다.")
LAN_NO_LINK = "이 관제소는 지금 팀 서버에 이어져 있지 않다 — 그 관제소의 직접 주소로 연다."
LAN_OLD = "이 관제소는 사내 주소 로그인을 모르는 판이다 — 관제소를 올리거나 직접 주소로 연다."
# 팀원 요청(`/asks`·`/ask/…`)은 관제소가 없는 사람도 연다 — 고를 콘솔이 없으니 도메인 주소의 로그인으로 보낸다(이슈 #20494)
LAN_ASK_RE = re.compile(r"^/(?:asks|ask/[^?#]*)(?:[?#]|$)")
LAN_ASK = "팀원 요청은 도메인 주소에서 GitHub 로 로그인해 연다."
LAN_ASK_BUTTON = "도메인 주소로 열기"
LAN_UNKNOWN = "어느 관제소인지 모르는 주소다 — 사내 주소 로그인은 내 관제소 주소(/c/<아이디>/)를 열면 단추가 선다."
LAN_CODE_FAIL = "사내 주소 로그인 확인에 실패했다 — 코드는 60초 안에 한 번만 쓴다. 관제소 화면을 다시 열어 단추를 누른다."

STATE_LABEL = {"active": "진행", "paused": "멈춤", "done": "끝남", "moved": "옮김"}


# ── HTML 조각 ─────────────────────────────────────────────────────────

def esc(v):
    return html.escape("" if v is None else str(v), quote=True)


def href(path):
    """앱 경로 → 화면에 싣는 주소(역프록시 접두를 붙인다)."""
    return conf.base_path() + path


def hidden(name, value):
    return f'<input type="hidden" name="{esc(name)}" value="{esc(value)}">'


def pill(kind, text):
    return f'<span class="pill {kind}">{esc(text)}</span>'


def form(action, sess, inner, *, cls="inline"):
    return (f'<form class="{cls}" method="post" action="{esc(href(action))}">{hidden(CSRF_FIELD, sess.csrf)}'
            f'{inner}</form>')


def field(label, inner):
    return f'<label class="field"><span class="flabel">{esc(label)}</span>{inner}</label>'


_CSS = """
:root{color-scheme:light;--bg:#f6f7f9;--card:#fff;--fg:#1b1f24;--muted:#5b6470;--line:#d9dde3;--accent:#2457c5;--onaccent:#fff;
--ok:#1f7a3a;--okbg:#e3f4e8;--idle:#5b6470;--idlebg:#eceff3;--bad:#a3271d;--badbg:#fbe6e4}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){color-scheme:dark;--bg:#14171b;--card:#1c2026;--fg:#e6e9ee;
--muted:#9aa3ae;--line:#323842;--accent:#7aa2ff;--onaccent:#10151f;--ok:#7fd49a;--okbg:#1d3325;--idle:#9aa3ae;--idlebg:#2a2f37;
--bad:#ff9b91;--badbg:#3a2220}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.5 system-ui,-apple-system,"Noto Sans KR",sans-serif}
header{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;padding:10px 16px;border-bottom:1px solid var(--line);
background:var(--card)}header .brand{font-weight:600}header nav{display:flex;flex-wrap:wrap;gap:4px 12px}
header nav a.on{font-weight:600;text-decoration:underline}header .who{margin-left:auto;display:flex;gap:8px;align-items:center}
main{max-width:960px;margin:0 auto;padding:16px}a{color:var(--accent)}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px 16px;margin:0 0 14px}
h1{font-size:20px;margin:0 0 10px}h2{font-size:16px;margin:0 0 8px}.meta{color:var(--muted);font-size:13px;margin:4px 0}
.row{border-top:1px solid var(--line);padding:10px 0}.row:first-child{border-top:0}
.pill{display:inline-block;padding:0 8px;border-radius:10px;font-size:12px;margin-left:6px}
.pill.ok{color:var(--ok);background:var(--okbg)}.pill.idle{color:var(--idle);background:var(--idlebg)}
.pill.bad{color:var(--bad);background:var(--badbg)}
form.inline{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-end;margin:6px 0}
form.stack{display:grid;gap:8px;margin:6px 0}
.acts{display:flex;flex-wrap:wrap;gap:0 12px;align-items:flex-end}.acts>a.btn{margin:6px 0}
.field{display:flex;flex-direction:column;gap:2px;min-width:0}.flabel{font-size:12px;color:var(--muted)}
input,select,textarea{font:inherit;color:var(--fg);background:var(--bg);border:1px solid var(--line);border-radius:6px;
padding:4px 8px;max-width:100%}textarea{width:100%;min-height:80px}
button{font:inherit;padding:4px 12px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--fg);
cursor:pointer}a.btn{display:inline-block;text-decoration:none;padding:4px 12px;border-radius:6px;
border:1px solid var(--line)}button.primary,a.btn.primary{background:var(--accent);border-color:var(--accent);color:var(--onaccent)}
.err{border-color:var(--bad);color:var(--bad)}.secret{font-family:ui-monospace,monospace;word-break:break-all;
background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:8px}
code{font-family:ui-monospace,monospace;font-size:13px}
.share{overflow-wrap:anywhere}.copy{display:flex;gap:8px;margin:6px 0}.copy input,.copy textarea{flex:1;min-width:0}.copy:has(textarea){align-items:flex-start}.copy textarea{min-height:0;field-sizing:content}.copy button{flex:none;min-height:32px}
.check{display:flex;gap:8px;align-items:center}
/* 머리의 누르는 자리 — 마우스 32px, 터치 44px. 폰에서는 메뉴가 한 줄로 서고 옆으로 민다 */
header .brand,header nav a{display:inline-flex;align-items:center;min-height:32px}header button{min-height:32px}
header .cnt{margin-left:5px;padding:0 7px;border-radius:10px;font-size:12px;background:var(--accent);color:var(--card)}
@media (pointer:coarse){header .brand,header nav a,header button,main button,.copy button,main select,main input:not([type=radio]):not([type=checkbox]):not([type=file]){min-height:44px}}
@media (max-width:640px){header{gap:0 12px;padding:4px 14px}header form.inline{margin:0}
header nav{order:3;width:100%;flex-wrap:nowrap;overflow-x:auto;gap:0 16px}header nav a{flex:none;white-space:nowrap}}
/* 팀원 관제소 설정 목록(이슈 #20575) — 폰은 세 줄: 칸 이름 / 값과 방식 / 받은 수·건 사람과 때·하는 일 둘. 마우스 32px, 터치 44px */
.cs button,.cs>p>a{min-height:32px}.cs form.inline{margin:0}.cs .pill{margin-left:0}
.cs .pill.lk{color:var(--fg);border:1px solid var(--fg);border-radius:4px;font-weight:600;white-space:nowrap}
.cs>p:not(.meta){display:flex;align-items:center;min-height:32px;margin:4px 0}.cs>p>a{display:inline-flex;align-items:center}
.cs .banner{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0 0 12px;padding:8px 12px;border:1px solid var(--line);border-radius:8px;background:var(--bg)}
.cstab{width:100%;border-collapse:collapse}
.cstab th{height:32px;padding:0 8px;text-align:left;font-weight:600;font-size:12px;color:var(--muted);border-bottom:1px solid var(--line);white-space:nowrap}
.cstab td{height:48px;padding:0 8px;border-bottom:1px solid var(--line);vertical-align:middle}
.cstab tr:last-child td{border-bottom:0}.cstab .md,.cstab td.by{white-space:nowrap}
.cstab .when{display:block;color:var(--muted);font-size:12px;font-variant-numeric:tabular-nums}
.cstab th.act,.cstab td.act{text-align:right;white-space:nowrap}
.cstab td.act a{display:inline-flex;align-items:center;min-height:32px;margin-right:12px}.cstab td.act form{display:inline-flex}
.cstab .nr{text-align:right;font-variant-numeric:tabular-nums}.cstab .nl{display:none}
.cstab .lb{font-weight:600}.cstab .r-t{display:block;color:var(--muted);font-size:12px;font-weight:400}
.cs .sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.tsrv>.row:first-of-type{border-top:0}
@media (pointer:coarse){.cs button,.cs .banner button,.cs>p>a{min-height:44px}.cstab td.act a{min-height:44px;min-width:44px}}
@media (max-width:640px){
.cstab thead{display:none}.cstab,.cstab tbody{display:block;width:100%}
.cstab tr{display:flex;flex-wrap:wrap;align-items:center;padding:8px 0;border-bottom:1px solid var(--line)}
.cstab tr::after{content:"";flex:0 0 100%;height:0;order:1}.cstab tr:last-child{border-bottom:0}
.cstab td{height:auto;padding:0;border:0}.cstab td:first-child{flex:0 0 100%}.cstab td:nth-child(3){flex:none}
.cstab td:nth-child(3)::before,.cstab td:nth-child(5)::before{content:"·";margin:0 4px}
.cstab td:nth-child(n+4){order:2}.cstab td.by{flex:1 1 0;min-width:0;white-space:normal}
.cstab .when,.cstab .nl{display:inline}.cstab td:nth-child(n+4):not(.act){color:var(--muted);font-size:12px}
.cstab td.act{flex:none;display:flex;align-items:center;gap:8px}.cstab td.act a{min-width:44px;min-height:44px;margin:0}}
/* 밑줄은 지금 있는 메뉴에만 선다(이슈 #20572 판단 27) — 브라우저 기본 밑줄이 모든 메뉴에 서 있었다 */
header .brand,header nav a:not(.on){text-decoration:none}
/* 팀원 요청(이슈 #20494) — 폰은 한 줄로 서고 단추 줄이 아래에 붙는다. 넓은 화면은 왼쪽이 물음과 답, 오른쪽이 근거와 파일이다 */
main.wide{max-width:1200px}
.ask{--ai:#7a3fb8;--aibg:#f3ebfb;--me:#e7eefc;overflow-wrap:anywhere;word-break:keep-all}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]) .ask{--ai:#cda6f5;--aibg:#33264a;--me:#22304d}
}
.ask h2{margin-top:2px}.ask .pre{white-space:pre-wrap}.ask :is(.card,.new)>:first-child{margin-top:0}.ask :is(.card,.new,.said)>:last-child{margin-bottom:0}
.ask .pill{margin-left:0;font-weight:600;white-space:nowrap}.ask .pill.ai{color:var(--ai);background:var(--aibg)}
.ask .pill.hu,.ask .pill.turn{color:var(--accent);background:var(--me)}
.ask button,.ask .btn,.ask summary,.ask select,.ask input:not([type=radio]):not([type=checkbox]){min-height:32px}
.ask .btn{display:inline-flex;align-items:center;cursor:pointer;background:var(--card);border:1px solid var(--line);border-radius:6px;padding:4px 12px}
.ask summary{cursor:pointer;display:flex;align-items:center;gap:6px;color:var(--accent)}.ask summary::before{content:"▸"}
.ask details[open]>summary::before{content:"▾"}.ask summary::-webkit-details-marker{display:none}
.ask input[type=radio],.ask input[type=checkbox]{width:18px;height:18px;flex:none;margin:0;accent-color:var(--accent)}
.ask textarea{min-height:0;field-sizing:content;max-height:60vh;padding:8px;resize:vertical;display:block}
.ask .field{margin:8px 0}.ask .field>input,.ask .field>select{width:100%}.ask fieldset{border:0;padding:0;margin:8px 0;min-width:0}
.ask legend{padding:0 0 4px;font-size:12px;color:var(--muted)}
.ask .bad>textarea,.ask .bad>input,.ask .bad>select,.ask .q.bad{border-color:var(--bad)}.ask .bad>.flabel,.ask .bad>legend{color:var(--bad)}
.ask .q{scroll-margin-top:12px}.ask .qh{display:flex;gap:8px;align-items:baseline;font-weight:600}.ask .qh>.pre{flex:1;min-width:0}
.ask .opts{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}.ask .opts.col{grid-template-columns:1fr}
.ask .opt{display:flex;gap:10px;align-items:center;min-height:36px;padding:6px 12px;border:1px solid var(--line);border-radius:8px;cursor:pointer}
.ask .opt:has(:checked){border-color:var(--accent);background:var(--me)}.ask label.check{min-height:32px;cursor:pointer}
.ask .said{margin:8px 0 0;padding:8px 10px;border-radius:8px;background:var(--me)}
.ask .top>.new{margin:0 0 14px}.ask .more+label{margin-bottom:8px}
.ask .new{margin:8px 0;padding:8px 10px;border-radius:8px;border:1px dashed var(--ai);background:var(--aibg)}
.ask .file{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:center;border-top:1px solid var(--line);padding:6px 0}.ask .file:first-child,.ask h2+.file{border-top:0}
.ask .file .nm{flex:1 1 220px;min-width:0}.ask .file .nm a{display:flex;align-items:center;min-height:32px}.ask .file details[open]{flex-basis:100%}
.ask .acts{gap:8px}.ask .bar{display:flex;gap:8px;align-items:center}.ask .bar .primary{font-weight:600}
.ask .ln{display:flex;flex-wrap:wrap;gap:2px 10px;align-items:baseline;padding:10px 0;border-top:1px solid var(--line);color:inherit;text-decoration:none}
.ask .ln b{flex:1 1 100%}.ask .ln .meta{margin:0}.ask h2+.ln{border-top:0}
.ask .vh{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap;padding:0;border:0;min-height:0}
.ask label.btn:focus-within{outline:2px solid var(--accent);outline-offset:2px}.ask .err ul{margin:4px 0;padding-left:20px}
.ask .err a{color:inherit;display:inline-flex;align-items:center;min-height:32px}.ask .more:not(:checked)~.long{max-height:15em;overflow:hidden;mask-image:linear-gradient(#000 70%,transparent)}
.ask .pick{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:0 12px}
.ask .vis:not(:has([value=picked]:checked)) .pick{display:none}
@media (min-width:900px){.ask .two{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(0,1fr);gap:0 16px;align-items:start}
.ask .two>.top,.ask .two>.bar{grid-column:1/-1}.ask .two>.main{grid-column:1;grid-row:2}.ask .two>.side{grid-column:2;grid-row:2}
.ask .more,.ask .more+label{display:none}.ask .more:not(:checked)~.long{max-height:none;mask-image:none}
.ask .ln b{flex:1 1 320px}.ask .cmp:has(.new){display:grid;grid-template-columns:1fr 1fr;gap:0 12px;align-items:start}}
@media (max-width:899px){.ask .wideonly{display:none}.ask .two>.bar{position:sticky;bottom:0;margin:0 -16px;background:var(--card);
border-top:1px solid var(--line);padding:8px 16px calc(8px + env(safe-area-inset-bottom));z-index:2}
.ask .bar .primary{flex:1}html:has(.ask .bar){scroll-padding-bottom:84px}}
@media (pointer:coarse){.ask button,.ask .btn,.ask summary,.ask select,.ask .opt,.ask label.check,.ask .file .nm a,.ask .err a,
.ask input:not([type=radio]):not([type=checkbox]){min-height:44px}.ask input,.ask select,.ask textarea{font-size:16px}
.ask input[type=radio],.ask input[type=checkbox]{width:22px;height:22px}}
.ask .vh,.ask input.vh{min-height:0}
/* 관제소 설치 /install 과 /token 의 발급 카드 두 개(이슈 #20572) — 모두 .inst 안에서만 선다. 간격은 4 의 배수, 글자 크기는 20·16·15·13 넷이다 */
.inst{--tap:44px;--mouse:32px;--cmdfs:13px;word-break:keep-all;overflow-wrap:anywhere}
.inst .flabel{font-size:13px}.inst .field{gap:4px}
.inst .pill{font-size:13px;margin-left:0}
.inst p{margin:8px 0}.inst .meta{margin:8px 0}
.inst .lead{margin:0 0 16px}
.inst .card>:first-child{margin-top:0}.inst .card>:last-child{margin-bottom:0}
.inst .num{font-variant-numeric:tabular-nums}
.inst b{font-weight:600}
.inst button,.inst a.btn{min-height:var(--mouse);display:inline-flex;align-items:center;justify-content:center}
.inst [data-copyfrom]{min-width:88px}
.inst .make{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-start;margin:16px 0 0}
.inst .make .field{flex:0 1 320px}.inst .make .field>.flabel{min-height:20px}
.inst .make>button{margin-top:24px}
.inst input,.inst select{border-color:var(--muted);min-height:var(--mouse)}.inst .make input{width:100%}
.inst .field.bad input{border-color:var(--bad)}.inst .fielderr{color:var(--bad);font-size:13px;margin:4px 0 0}
.inst .card.stop{border-color:var(--bad)}
.inst .need{display:grid;grid-template-columns:max-content 1fr;gap:8px 16px;margin:8px 0}
.inst .need dt{font-weight:600}.inst .need dd{margin:0}
.inst .cmd{margin:12px 0 8px;padding:12px;background:var(--bg);border:1px solid var(--line);border-radius:6px;
font:13px/1.6 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;word-break:normal;overflow-wrap:anywhere}
.inst .cmd code{display:block;padding-left:2ch;text-indent:-2ch;font-size:var(--cmdfs)}
.inst .cmd code+code{border-top:1px solid var(--line);margin-top:8px;padding-top:8px}
.inst .cmd.one{margin:8px 0}.inst .cmd.say{font-family:inherit;font-size:15px;line-height:1.5;word-break:keep-all}
.inst .nb{white-space:nowrap}.inst .nb[data-code]{white-space:normal}
.inst .acts{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;margin:0}.inst .acts>a.btn{margin:0}
.inst .acts .meta{margin:0}
.inst .state{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:baseline;margin:0 0 8px}.inst .state .meta{margin:0}
.inst .live{border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:12px 0;margin:16px 0}
.inst .live .state{margin:0}
.inst ul,.inst ol{margin:8px 0;padding-left:24px}.inst li{margin:4px 0}
.inst .addr{font:13px/1.6 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;word-break:normal}
@media not all and (max-width:1179px) and (pointer:coarse){.inst .ph{display:none!important}}
@media (max-width:1179px) and (pointer:coarse){.inst .dk{display:none!important}.inst .noph{background:var(--card);border-color:var(--line);color:var(--fg)}}
.inst details>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:8px;min-height:var(--mouse);font-weight:600}
.inst details>summary::-webkit-details-marker{display:none}
.inst details>summary::before{content:"";width:8px;height:8px;border-right:2px solid var(--muted);border-bottom:2px solid var(--muted);
transform:rotate(-45deg);flex:none;margin:0 4px 0 0}
.inst details[open]>summary::before{transform:rotate(45deg)}
.inst .remake{margin:12px 0 0}
.inst details.sm>summary{font-weight:400;color:var(--accent)}
.inst .trouble{margin:8px 0 0}.inst .trouble dt{font-weight:600;margin:12px 0 0}.inst .trouble dd{margin:4px 0 0}
@media (pointer:coarse){.inst button,.inst a.btn,.inst details>summary,.inst .make input,.inst select{min-height:var(--tap)}.inst input,.inst select{font-size:16px}}
@media (max-width:640px){.inst .need{grid-template-columns:1fr;gap:0}.inst .need dd{margin:0 0 12px}.inst .make .field{flex:1 1 100%}.inst .make>button{margin-top:0}}
/* 모바일 앱 /app 과 받는 링크 /app/l/…(이슈 #20594 판 5) — `.inst` 를 함께 쓰고 아래만 더한다. 새 색과 새 글자 크기는 없다 */
.inst h3{font-size:15px;font-weight:600;margin:16px 0 0}
.inst .get{font-weight:600}
.inst .steps{margin:4px 0 8px}.inst .steps li::marker{font-variant-numeric:tabular-nums}
.inst .more{border-top:1px solid var(--line);margin:8px 0 0;padding:8px 0 0}
.inst .qrow{display:flex;gap:16px 24px;align-items:center;margin:16px 0 0}
.inst .qr{flex:none;width:184px;border:1px solid var(--line);border-radius:6px;overflow:hidden}.inst .qr svg{display:block;width:100%}
.inst .links{margin:16px 0 0;border-top:1px solid var(--line)}
.inst .lrow{display:flex;gap:12px;align-items:center;justify-content:space-between;padding:8px 0}
.inst .lrow>div{min-width:0}.inst .lrow .meta{margin:0}.inst .lrow form{flex:none;margin:0}
.inst[data-s="app"] .tennote{font-weight:600}
.inst[data-s="app"] button:not(.primary),.inst[data-s="app"] a.btn:not(.primary){border-color:var(--muted)}
@media (max-width:1179px) and (pointer:coarse){.inst[data-s="app"] .acts>.noph{border-color:var(--muted)}}
@media (max-width:640px){.inst .acts>.get{flex:1 1 100%}.inst .acts>.primary.ph{flex:1 1 0}.inst[data-s="app"] .make>button{flex:1 1 100%}}
html:has(.inst[data-s="shown"]),html:has(.inst[data-s="shown"]) body{overscroll-behavior-y:contain}
"""


NAV_ON = ' class=on aria-current="page"'      # `class=on` 글자는 시험이 보므로 그 뒤에 붙인다


def screens_for(conn, sess):
    """그 사람에게 서는 화면 줄 — 관리자는 모두, 팀원은 `OPEN_SCREENS` 만."""
    admin = people_srv.can_admin(conn, sess.user_id)
    return [s for s in SCREENS if admin or s[0] in OPEN_SCREENS]


def _nav_count(conn, sess, path):
    """메뉴 이름 옆의 수 — 「팀원 요청」에 내 차례인 요청이 몇 건인지. 없으면 빈 글이다."""
    n = asks_portal.turn_count(conn, sess.login) if path == "/asks" else 0
    return f' <b class="cnt" title="내 차례">{n}</b>' if n else ""


def page(conn, title, body, *, sess=None, active="", wide=False, bare=False):
    """한 화면의 HTML — 머리(팀 이름표·쓸 수 있는 화면·로그인한 사람과 로그아웃)와 본문. `wide` 면 본문 폭이 넓다(두 칸짜리 화면). `bare` 면 머리가
    팀 이름표 글뿐이다 — 팀 밖 사람이 여는 화면(받는 링크)이라 포털로 가는 길을 안 보인다."""
    label = settings.get(conn, "team.label")
    head = (f'<span class="brand">{esc(label)} 관제소</span>' if bare
            else f'<a class="brand" href="{esc(href(ADMIN_HOME))}">{esc(label)} 관제소 서버</a>')
    if sess is not None:
        nav = "".join(f'<a href="{esc(href(p))}"{NAV_ON if p == active else ""}>{esc(n)}{_nav_count(conn, sess, p)}</a>'
                      for p, n, _d in screens_for(conn, sess))
        who = (f'<span class="who"><span>{esc(sess.login)}</span>'
               + form("/logout", sess, '<button type="submit">로그아웃</button>') + '</span>')
        head += f"<nav>{nav}</nav>{who}"
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{esc(title)} · {esc(label)}</title><style>{_CSS}</style></head>'
            f'<body><header>{head}</header><main{" class=wide" if wide else ""}>{body}</main></body></html>')


# 포털 응답은 남의 페이지 틀에 실리지 않는다(클릭재킹 — 로그인한 사람의 폼 단추를 겹친 틀로 누르게 하는 것).
NO_FRAME = (("X-Frame-Options", "DENY"), ("Content-Security-Policy", "frame-ancestors 'none'"))


def html_response(code, text, headers=()):
    return Response(code, text.encode("utf-8"), "text/html; charset=utf-8",
                    (("Cache-Control", "no-store"),) + NO_FRAME + tuple(headers))


def redirect(location, *, code=303, cookies=()):
    """`Location` 이 앱 경로면 처리기가 접두를 붙인다."""
    return Response(code, b"", "text/plain; charset=utf-8",
                    (("Location", location), ("Cache-Control", "no-store")) + NO_FRAME
                    + tuple(("Set-Cookie", c) for c in cookies))


def error_card(message):
    return f'<div class="card err"><p>{esc(message)}</p></div>' if message else ""


# ── 문지기 ────────────────────────────────────────────────────────────

class Refused(Exception):
    """폼 처리의 거절 — 그 화면을 오류 한 줄과 함께 `code` 로 다시 그린다."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def _form(req):
    raw = req.body().decode("utf-8", "replace")
    return urllib.parse.parse_qs(raw, keep_blank_values=True)


def first(form_, key):
    return ((form_.get(key) or [""])[0] or "").strip()


def admin_names(conn):
    """화면에 적을 관리자 아이디들 — `alice, bob`."""
    return ", ".join(people_srv.admin_logins(conn))


def admin_refusal(conn, sess, path):
    """관리자만 쓰는 화면인데 이 사람이 관리자가 아니면 까닭을 적은 403, 써도 되면 None."""
    if path in OPEN_SCREENS or people_srv.can_admin(conn, sess.user_id):
        return None
    body = ('<div class="card err"><p>관리자만 쓰는 화면이다 — 팀 설정, 사람, 저장소, 프로젝트를 고칠 일은 관리자'
            f'({esc(admin_names(conn))})에게 부탁하라.</p></div>'
            f'<p><a href="{esc(href("/token"))}">내 연결 토큰</a></p>')
    return html_response(403, page(conn, "관리자만", body, sess=sess))


def login_redirect(req):
    """로그인 화면으로 — 다녀오면 지금 주소로(질의까지) 돌아온다."""
    back = req.path + ("?" + urllib.parse.urlencode(req.query, doseq=True) if req.query else "")
    return redirect("/login?next=" + urllib.parse.quote(back, safe=""), code=302)


def screen(render, active):
    """GET 화면 — 세션이 없으면 로그인으로(질의까지 돌아온다), 관리자만 쓰는 화면이면 403. `render(conn, sess, req, 오류)` → (본문, 제목).
    `Refused` 는 `action` 처럼 그 화면을 오류와 함께 다시 그린다."""
    def handler(req):
        conn = db.connect()
        try:
            sess = webauth.session(conn, req.headers)
            if sess is None:
                return login_redirect(req)
            refused = admin_refusal(conn, sess, active)
            if refused is not None:
                return refused
            code = 200
            try:
                body, title = render(conn, sess, req, "")
            except Refused as e:
                code = e.code
                body, title = render(conn, sess, req, e.message)
            return html_response(code, page(conn, title, body, sess=sess, active=active))
        finally:
            conn.close()
    handler.__name__ = f"screen_{getattr(render, '__name__', 'page')}"
    return handler


def action(work, render, active, *, back):
    """POST 폼 — 세션과 CSRF, 관리자만 쓰는 화면이면 역할까지 대조한 뒤 `work(conn, sess, form)` 을 부른다. 그것이 `Response` 를 내면 그대로,
    화면 함수(`render` 꼴)를 내면 그것을 그리고(한 번만 보이는 값이 든 화면), None 이면 `back` 화면으로 303. `Refused` 는 그 화면을 오류와 함께 다시 그린다."""
    def handler(req):
        conn = db.connect()
        try:
            sess = webauth.session(conn, req.headers)
            form_ = _form(req)
            if not webauth.form_ok(sess, first(form_, CSRF_FIELD)):
                return html_response(403, page(conn, "거절", error_card(
                    "폼 확인값이 맞지 않는다 — 화면을 새로 열고 다시 보내라(로그인이 끝났으면 다시 로그인)."), sess=sess))
            refused = admin_refusal(conn, sess, active)
            if refused is not None:
                return refused
            try:
                out = work(conn, sess, form_)
            except Refused as e:
                body, title = render(conn, sess, req, e.message)
                return html_response(e.code, page(conn, title, body, sess=sess, active=active))
            if callable(out):
                body, title = out(conn, sess, req, "")
                return html_response(200, page(conn, title, body, sess=sess, active=active))
            return out if isinstance(out, Response) else redirect(back)
        finally:
            conn.close()
    handler.__name__ = f"action_{getattr(work, '__name__', 'form')}"
    return handler


def _journal(conn, sess):
    return journal.Journal(conn, user_id=sess.user_id, login=sess.login, via=VIA)


# ── 뿌리 ──────────────────────────────────────────────────────────────

def _min_compat(conn):
    """판 문이 받는 가장 낮은 콘솔 호환 번호(서버 호환 − `team.version_lag`)."""
    return version_gate.minimum(app.version_pair(), settings.get(conn, "team.version_lag"))


def _wants_admin(req):
    return req.arg("admin") == "1"


def root(req):
    """`GET /` — 설치한 앱과 바깥 링크가 여는 첫 주소다(이슈 #20046). 내 콘솔이 이어져 있으면 그리로 보내고, 아니면 까닭이
    적힌 관리 첫 화면을 낸다. `ADMIN_HOME` 은 늘 첫 화면이다. 로그인을 다녀와도 어느 쪽이었는지 `next` 로 잇는다."""
    conn = db.connect()
    try:
        sess = webauth.session(conn, req.headers)
        if sess is None:
            nxt = ADMIN_HOME if _wants_admin(req) else "/"
            return redirect("/login?next=" + urllib.parse.quote(nxt, safe=""), code=302)
        if not _wants_admin(req) and relay.enabled(conn) and relay.HUB.get(sess.user_id) is not None:
            return redirect(console_path(sess), code=302)
        body, title = render_root(conn, sess, req, "")
        return html_response(200, page(conn, title, body, sess=sess, active="/"))
    finally:
        conn.close()


def _role_line(conn, sess):
    """첫 화면의 관리자 한 줄 — 관리자가 없을 때와 팀원일 때만 글이 있다."""
    names = admin_names(conn)
    if not names:
        return ('<p class="meta">아직 관리자가 없어 켜진 사람 모두가 관리 화면을 쓴다 — '
                f'<a href="{esc(href("/people"))}">사람</a>에서 관리자를 정한다.</p>')
    if not people_srv.can_admin(conn, sess.user_id):
        return f'<p class="meta">팀 설정, 사람, 저장소, 프로젝트는 관리자({esc(names)})가 고친다.</p>'
    return ""


def render_root(conn, sess, req, error):
    items = "".join(f'<div class="row"><a href="{esc(href(p))}"><b>{esc(n)}</b></a><p class="meta">{esc(d)}</p></div>'
                    for p, n, d in screens_for(conn, sess))
    facts = (f'서버 판 <code>{esc(app.version())}</code> · 세대 <code>{esc(db.epoch(conn) or "(없음)")}</code>'
             f' · 순번 <code>{journal.head(conn)}</code> · 허용 최저 호환 <code>{_min_compat(conn)}</code>')
    return (f'<div class="card"><h1>관제소 서버</h1><p class="meta">{facts}</p>'
            '<p class="meta">이슈는 각자의 콘솔에서 본다 — 여기는 팀이 함께 쓰는 관리 일과 팀원 요청만 한다.</p>'
            f'{_role_line(conn, sess)}<p class="meta">{relay_line(conn, sess)}</p></div>'
            f'{error_card(error)}<div class="card">{items}</div>'), "관제소 서버"


# ── 팀 레포 ───────────────────────────────────────────────────────────

def _project_options(conn, selected=""):
    opts = ['<option value="">(묶지 않음)</option>']
    for r in conn.execute("SELECT key, name FROM project ORDER BY key"):
        sel = " selected" if r["key"] == selected else ""
        opts.append(f'<option value="{esc(r["key"])}"{sel}>{esc(r["key"])} — {esc(r["name"])}</option>')
    return "".join(opts)


def render_repos(conn, sess, req, error):
    rows = []
    for key in [r[0] for r in conn.execute("SELECT key FROM repo ORDER BY rowid")]:
        r = journal.repo_row(conn, key)
        on = pill("ok", "켜짐") if r["enabled"] else pill("idle", "꺼짐")
        bits = [f"GitHub {r['github'] or '—'}", f"base {r['base']}",
                f"프로젝트 {r['project']}" if r["project"] else "프로젝트 없음"]
        toggle = form("/repos/toggle", sess, hidden("key", r["key"]) + hidden("on", "0" if r["enabled"] else "1")
                      + f'<button type="submit">{"끄기" if r["enabled"] else "켜기"}</button>')
        rows.append(f'<div class="row"><b>{esc(r["key"])}</b> {esc(r["label"])}{on}'
                    f'<p class="meta">{esc(" · ".join(bits))}</p>{toggle}</div>')
    listing = "".join(rows) or '<p class="meta">아직 팀 레포가 없다 — 아래에서 더한다.</p>'
    add = form("/repos/add", sess,
               field("키", '<input type="text" name="key" placeholder="edge" required>')
               + field("이름표", '<input type="text" name="label" placeholder="EdgeSquare">')
               + field("GitHub (owner/name)", '<input type="text" name="github" placeholder="inswave/EdgeSquare" required>')
               + field("base 브랜치", f'<input type="text" name="base" value="{BASE_DEFAULT}" required>')
               + field("팀 프로젝트", f'<select name="project">{_project_options(conn)}</select>')
               + '<button type="submit" class="primary">레포 더하기</button>')
    return (f'<div class="card"><h1>팀 레포</h1>'
            '<p class="meta">태그 <code>repo:&lt;키&gt;</code> 가 켜진 팀 레포를 가리키는 이슈는 팀 이슈다. '
            '끈 레포는 새 팀 이슈의 조건이 되지 않는다(이미 팀인 이슈는 그대로).</p>'
            f'{error_card(error)}{listing}</div>'
            f'<div class="card"><h2>더하기</h2>{add}'
            '<p class="meta">키는 영문·숫자·하이픈 2~32자다. 실행기·선언 파일 칸은 각자의 콘솔이 정한다.</p></div>'), "팀 레포"


def _github(raw):
    raw = (raw or "").strip()
    return repos.github_of(raw) or (raw.lower() if OWNER_NAME.match(raw) else "")


def repo_add(conn, sess, form_):
    key = first(form_, "key")
    gh = _github(first(form_, "github"))
    if not gh:
        raise Refused(400, "GitHub 칸은 owner/name 꼴이다(예 inswave/EdgeSquare)")
    if not repos.KEY_RE.fullmatch(key):
        raise Refused(400, f"키 꼴이 아니다: {key!r} — 영문·숫자·하이픈 2~32자, 영문·숫자로 시작")
    try:
        with db.tx(conn):
            repos.add(conn, key, github=gh, base=first(form_, "base"), label=first(form_, "label"),
                      project_key=first(form_, "project"))
            conn.execute("UPDATE repo SET team=1 WHERE key=?", (key,))
            _journal(conn, sess).add("repo", "upsert", key, fields=["key", "label", "github", "base", "project", "enabled"],
                                     data=journal.repo_row(conn, key))
    except ValueError as e:
        raise Refused(400, str(e)) from None
    return None


def repo_toggle(conn, sess, form_):
    key, on = first(form_, "key"), first(form_, "on") == "1"
    with db.tx(conn):
        row = repos.get(conn, key)
        if row is None:
            raise Refused(404, f"없는 레포다: {key}")
        if bool(row["enabled"]) == on:
            return None
        repos.set_enabled(conn, key, on)
        _journal(conn, sess).add("repo", "upsert", key, fields=["enabled"], data=journal.repo_row(conn, key))
    return None


# ── 팀 프로젝트 ───────────────────────────────────────────────────────

def render_projects(conn, sess, req, error):
    rows = []
    for r in conn.execute("SELECT key, name, state, brief FROM project ORDER BY (state='active') DESC, key"):
        states = "".join(f'<option value="{s}"{" selected" if s == r["state"] else ""}>{esc(STATE_LABEL.get(s, s))}</option>'
                         for s in tracker.PROJECT_STATES)
        edit = form("/projects/edit", sess,
                    hidden("key", r["key"])
                    + field("이름", f'<input type="text" name="name" value="{esc(r["name"])}" required>')
                    + field("상태", f'<select name="state">{states}</select>')
                    + field("브리프", f'<textarea name="brief" maxlength="{tracker.MAX_BRIEF_CHARS}">'
                                     f'{esc(r["brief"])}</textarea>')
                    + '<button type="submit">고치기</button>', cls="stack")
        how = (f'이 프로젝트에 이슈를 올리는 법 — 콘솔 새 이슈 폼의 프로젝트 칸에서 「팀」 묶음의 「{r["name"]}」 고르기, '
               f'또는 셸에서 watchdog issue-new --project {r["key"]} "<제목>"')
        st = pill("ok" if r["state"] == "active" else "idle", STATE_LABEL.get(r["state"], r["state"]))
        rows.append(f'<div class="row"><b>{esc(r["key"])}</b> {esc(r["name"])}{st}'
                    f'<p class="meta">{esc(how)}</p><details><summary>고치기</summary>{edit}</details></div>')
    listing = "".join(rows) or '<p class="meta">아직 팀 프로젝트가 없다 — 아래에서 더한다.</p>'
    add = form("/projects/add", sess,
               field("키", '<input type="text" name="key" placeholder="watchdog" required>')
               + field("이름", '<input type="text" name="name" placeholder="관제소" required>')
               + '<button type="submit" class="primary">프로젝트 더하기</button>')
    return (f'<div class="card"><h1>팀 프로젝트</h1>'
            '<p class="meta">팀 프로젝트에 묶인 이슈는 팀 이슈다. 지우기는 없다 — 끝난 프로젝트는 상태를 「끝남」으로 둔다.</p>'
            f'{error_card(error)}{listing}</div>'
            f'<div class="card"><h2>더하기</h2>{add}<p class="meta">키는 영문·숫자·하이픈 2~32자다.</p></div>'), "팀 프로젝트"


def project_add(conn, sess, form_):
    key, name = first(form_, "key"), first(form_, "name")
    if not tracker.PROJECT_KEY_RE.fullmatch(key):
        raise Refused(400, f"키 꼴이 아니다: {key!r} — 영문·숫자·하이픈 2~32자, 영문·숫자로 시작")
    if not name:
        raise Refused(400, "이름이 비었다")
    with db.tx(conn):
        if tracker.project_get(conn, key) is not None:
            raise Refused(400, f"이미 있는 프로젝트 키다: {key}")
        db.need(tracker.project_create(conn, key, name), "프로젝트 만들기")
        conn.execute("UPDATE project SET team=1 WHERE key=?", (key,))
        _journal(conn, sess).add("project", "upsert", key, fields=["key", "name", "state", "brief"],
                                 data=journal.project_row(conn, key))
    return None


def project_edit(conn, sess, form_):
    key = first(form_, "key")
    name = first(form_, "name")
    state = first(form_, "state")
    brief = ((form_.get("brief") or [""])[0] or "").replace("\r\n", "\n").strip()
    if not name:
        raise Refused(400, "이름이 비었다")
    if state not in tracker.PROJECT_STATES:
        raise Refused(400, f"상태는 {'·'.join(tracker.PROJECT_STATES)} 가운데 하나다")
    if len(brief) > tracker.MAX_BRIEF_CHARS:
        raise Refused(400, f"브리프는 {tracker.MAX_BRIEF_CHARS}자까지다")
    with db.tx(conn):
        before = tracker.project_get(conn, key)
        if before is None:
            raise Refused(404, f"없는 프로젝트다: {key}")
        changed = [k for k, v in (("name", name), ("state", state), ("brief", brief)) if before[k] != v]
        if not changed:
            return None
        if "name" in changed or "state" in changed:
            db.need(tracker.project_update(conn, before["id"], name=name, state=state), "프로젝트 고치기")
        if "brief" in changed:
            # `tracker.brief_set` 은 판본 표(project_rev)를 쌓는다 — 서버에는 그 표의 쓰임이 없어 칸만 바꾼다(2.4).
            conn.execute("UPDATE project SET brief=?, updated=? WHERE id=?", (brief, tracker._now(), before["id"]))
        _journal(conn, sess).add("project", "upsert", key, fields=changed, data=journal.project_row(conn, key))
    return None


# ── 팀 설정 ───────────────────────────────────────────────────────────

def _picked(value, logins):
    """저장된 아이디 → 켜진 사람 목록(`logins`)에 있는 꼴, 없으면 빈 글(정하지 않았거나 그 뒤 꺼졌거나 지웠다)."""
    return next((x for x in logins if x.lower() == value.lower()), "")


def _setting_shown(s, value, logins):
    """「지금 값」 글 — 정한 뒤 꺼지거나 지운 사람이면 그렇다고 말한다(값은 남지만 콘솔이 안 쓴다)."""
    if s.kind == "bool":
        return "켬" if value == "1" else "끔"
    if s.kind == "person":
        off = f"{value}(켜진 사람이 아님 — 콘솔은 정하지 않은 것으로 본다)" if value else "정하지 않음"
        return _picked(value, logins) or off
    if s.kind == "choice":
        return next((label for v, label in s.options if v == value), value)
    return value


def _setting_input(s, value, logins):
    if s.kind == "person":
        on = _picked(value, logins)
        return '<select name="value">' + "".join(
            f'<option value="{esc(x)}"{" selected" if x == on else ""}>{esc(x or "정하지 않음")}</option>'
            for x in ["", *logins]) + '</select>'
    if s.kind == "choice":
        return '<select name="value">' + "".join(
            f'<option value="{esc(v)}"{" selected" if v == value else ""}>{esc(label)}</option>'
            for v, label in s.options) + '</select>'
    if s.kind == "bool":
        return ('<select name="value">'
                f'<option value="1"{" selected" if value == "1" else ""}>켬</option>'
                f'<option value="0"{" selected" if value != "1" else ""}>끔</option></select>')
    if s.kind == "int":
        return f'<input type="number" name="value" min="{s.lo}" max="{s.hi}" value="{esc(value)}" required>'
    return f'<input type="text" name="value" maxlength="{s.max_len or 200}" value="{esc(value)}" required>'


def render_settings(conn, sess, req, error):
    rows = []
    logins = [p["login"] for p in people_srv.list_people(conn) if not p["disabled"]]
    for s in settings.KEYS:
        value = settings.text(conn, s.key)
        f_ = form("/settings", sess, hidden("key", s.key) + field("값", _setting_input(s, value, logins))
                  + '<button type="submit">저장</button>')
        rows.append(f'<div class="row"><b>{esc(s.label)}</b> <code>{esc(s.key)}</code>'
                    f'<p class="meta">{esc(s.help)} 지금 값: {esc(_setting_shown(s, value, logins))}</p>{f_}</div>')
    top = console_card(conn, sess, first(req.query, "cleared"))
    return (f'{error_card(error)}{top}<div class="card tsrv"><h2>팀 서버 설정</h2>'
            f'<p class="meta">팀 서버와 모든 콘솔이 따르는 값</p>{"".join(rows)}</div>'), "팀 설정"


def setting_save(conn, sess, form_):
    key = first(form_, "key")
    if key not in settings.BY_KEY:
        raise Refused(400, f"팀 설정 키가 아니다: {key!r}")
    try:
        with db.tx(conn):
            settings.put(conn, key, first(form_, "value"), _journal(conn, sess))
    except ValueError as e:
        raise Refused(400, str(e)) from None
    relay.on_setting_saved(key)         # 커밋 뒤 — 「도메인으로 열기」 스위치가 꺼졌으면 산 연결을 닫는다
    return None


# ── 팀원 관제소 설정 목록(이슈 #20575 작업 8) ───────────────────────────

CS_CLIP = 60                    # 목록의 값은 60자까지 보이고 줄인다(시안 12절)


def _cs_clip(text):
    return text if len(text) <= CS_CLIP else text[:CS_CLIP] + "…"


def _cs_when(stamp):
    """`2026-12-19T09:22:00` → 올해면 `12-19 09:22`, 지난해 이전이면 `2025-12-19 09:22`."""
    day, clock = stamp[:10], stamp[11:16]
    return f"{day[5:]} {clock}" if day[:4] == tracker._now()[:4] else f"{day} {clock}"


def _relay_linked(conn, sess):
    """내 관제소가 도메인으로 이어졌나 — `relay_line` 의 「이어짐」 판정(스위치 켬 · 허용 · 산 연결)과 같다."""
    return (relay.enabled(conn) and relay.grant_of(conn, sess.user_id) is not None
            and relay.HUB.info(sess.user_id) is not None)


def _cs_name(row):
    return row["label"] or row["key"]


def _cs_reach(conn, rows):
    """칸마다 받은 수 `[(받음, 전체)…]` 와 안 받은 관제소 줄 `[(로그인, 이름표, 칸 수, 까닭, 마지막 사용)…]`.
    까닭은 `console_settings.reach` 의 `old`(옛 판) · `soon`(방금 걸어 아직이다) · `away`(그 뒤로 끊김)다."""
    got, lines = [], {}
    for r in rows:
        reach = console_settings.reach(conn, r["updated"])
        got.append((reach["got"], reach["all"]))
        for m in reach["missing"]:
            line = lines.setdefault((m["login"], m["label"]), {"n": 0, "why": m["why"]})
            line["n"] += 1
    out = []
    for (login, label), line in lines.items():
        last = ""
        if line["why"] == "away":
            last = conn.execute(
                "SELECT MAX(t.last_used) FROM conn_token t JOIN user u ON u.id=t.user_id"
                " WHERE u.github_login=? AND t.label=? AND t.revoked_at='' AND t.scope=''", (login, label)).fetchone()[0] or ""
        out.append((login, label, line["n"], line["why"], last))
    return got, out


def _cs_missing_lines(lines):
    """안 받은 관제소마다 한 줄 — 같은 사람이 둘 이상이면 이름표를 붙여 가른다. 모두 받았으면 없다."""
    per_login = {}
    for login, *_ in lines:
        per_login[login] = per_login.get(login, 0) + 1
    out = []
    for login, label, n, why, last in lines:
        who = f"{login}({label})" if per_login[login] > 1 else login
        tail = {"old": "업데이트해야 받는다", "soon": "곧 받는다"}.get(why) or f"{_cs_when(last)} 뒤로 끊김"
        out.append(f'<p class="meta">{esc(who)} {n}칸 안 받음 · {esc(tail)}</p>')
    return "".join(out)


def _cs_table(sess, rows, got, linked):
    body = []
    for r, (n, total) in zip(rows, got):
        name = _cs_name(r)
        mode = '<span class="pill lk">잠금</span>' if r["mode"] == "lock" else "팀 기본값"
        note = f'<span class="r-t">{esc(r["note"])}</span>' if r["note"] else ""
        change = ""
        if linked:
            at = urllib.parse.quote(r["key"], safe="")
            change = f'<a href="{esc(href(console_path(sess) + "settings?at=" + at))}">바꾸기<span class="sr"> — {esc(name)}, 내 관제소에서 연다</span></a>'
        clear = form("/settings/console/clear", sess, hidden("key", r["key"])
                     + f'<button type="submit">풀기<span class="sr"> — {esc(name)}</span></button>')
        body.append(
            f'<tr data-key="{esc(r["key"])}"><td><span class="lb">{esc(name)}</span>{note}</td>'
            f'<td>{esc(_cs_clip(r["shown"] or r["value"]))}</td><td class="md">{mode}</td>'
            f'<td class="nr">{n}/{total}<span class="nl"> 받음</span></td>'
            f'<td class="by">{esc(r["by"])} <span class="when">{esc(_cs_when(r["updated"]))}</span></td>'
            f'<td class="act">{change}{clear}</td></tr>')
    head = ("<th>칸</th><th>값</th><th>방식</th><th class=\"nr\">받은 관제소</th><th>건 사람과 때</th>"
            '<th class="act"><span class="sr">하는 일</span></th>')
    return f'<table class="cstab"><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'


def _cs_banner(conn, sess, cleared):
    """방금 여기서 푼 칸(`cleared`, 풀기가 돌려보낸 주소의 키)의 「다시 걸기」 띠. 화면을 떠났다 오면 없고, 그 칸이 다시 걸렸거나
    그새 다른 칸이 풀렸으면(`console_settings.last_cleared`) 없다."""
    last = console_settings.last_cleared(conn)
    if last is None or last["key"] != cleared:
        return ""
    again = form("/settings/console/restore", sess, hidden("key", last["key"]) + '<button type="submit">다시 걸기</button>')
    return f'<div class="banner" role="status"><span>풀었다 — {esc(_cs_name(last))}</span>{again}</div>'


def console_card(conn, sess, cleared=""):
    """`/settings` 맨 위 카드 — 팀 서버에 걸린 콘솔 설정(`console_settings.rows`), 최근에 건 것부터."""
    rows = console_settings.rows(conn)
    linked = _relay_linked(conn, sess)
    count = f' <span class="meta">{len(rows)}칸</span>' if rows else ""
    head = f"<h1>팀원 관제소 설정{count}</h1>"
    if not rows:
        none = ('<p><a href="' + esc(href(console_path(sess) + "settings")) + '">내 관제소 설정 열기</a></p>'
                if linked else '<p class="meta">내 관제소 설정에서 건다</p>')
        return f'<div class="card cs">{head}{_cs_banner(conn, sess, cleared)}<p>건 설정이 없다</p>{none}</div>'
    got, lines = _cs_reach(conn, rows)
    away = "" if linked else '<p class="meta">바꾸기는 내 관제소 설정에서 한다</p>'
    return (f'<div class="card cs">{head}{away}{_cs_missing_lines(lines)}{_cs_banner(conn, sess, cleared)}'
            f'{_cs_table(sess, rows, got, linked)}</div>')


def console_clear(conn, sess, form_):
    """「풀기」 — 그 칸의 팀 값을 풀고 일지 `delete` 한 행을 남긴다. 이미 풀렸으면 아무것도 안 한다."""
    key = first(form_, "key")
    if not console_settings.KEY_RE.fullmatch(key):
        raise Refused(400, f"팀 설정 키가 아니다: {key!r}")
    with db.tx(conn):
        console_settings.clear(conn, _journal(conn, sess), key)
    return redirect("/settings?" + urllib.parse.urlencode({"cleared": key}))


def console_restore(conn, sess, form_):
    """「다시 걸기」 — 마지막으로 푼 칸의 값과 방식을 풀기 일지에서 읽어 다시 건다(폼에서 받지 않는다). 폼이 가리킨 칸이
    마지막으로 푼 칸이 아니면(그 사이 다른 칸이 풀렸다) 아무것도 안 하고 화면이 바뀐 띠를 보인다."""
    key = first(form_, "key")
    with db.tx(conn):
        last = console_settings.last_cleared(conn)
        if last is not None and last["key"] == key:
            console_settings.put(conn, _journal(conn, sess), key, last["value"], last["mode"],
                                 label=last["label"], shown=last["shown"], note=last["note"])
    return None


# ── 사람 ──────────────────────────────────────────────────────────────

def _console_cell(conn, user_id, minimum):
    """사람 줄의 「콘솔 판」 칸 — 산 토큰들의 `last_version` 중 가장 낮은 것. 꼴이 틀린 값은 가장 낮게 친다. 값이 없으면
    「—」, 고른 값이 꼴이 틀리거나 호환이 `minimum` 아래면 「갱신 필요」 알약을 붙인다."""
    seen = [t["last_version"] for t in conntoken.list_for(conn, user_id) if t["last_version"]]
    if not seen:
        return "—"
    bad = [v for v in seen if version_gate.parse(v) is None]
    low = bad[0] if bad else min(seen, key=version_gate.parse)
    pair = version_gate.parse(low)
    stale = pair is None or pair[0] < minimum
    return esc(low) + (" " + pill("bad", "갱신 필요") if stale else "")


def render_people(conn, sess, req, error):
    rows = []
    minimum = _min_compat(conn)
    for p in people_srv.list_people(conn):
        on = pill("idle", "꺼짐") if p["disabled"] else pill("ok", "켜짐")
        me = " (나)" if p["id"] == sess.user_id else ""
        last = p["last_login"] or "로그인한 적 없음"
        toggle = form("/people/toggle", sess, hidden("id", p["id"]) + hidden("off", "0" if p["disabled"] else "1")
                      + f'<button type="submit">{"켜기" if p["disabled"] else "끄기"}</button>')
        role = pill("ok", "관리자") if p["admin"] else pill("idle", "팀원")
        grant = ""
        if p["admin"] or people_srv.can_be_named(p):
            grant = form("/people/admin", sess, hidden("id", p["id"]) + hidden("on", "0" if p["admin"] else "1")
                         + f'<button type="submit">{"관리자에서 내리기" if p["admin"] else "관리자로 정하기"}</button>')
        rename = form("/people/rename", sess, hidden("id", p["id"])
                      + f'<input type="text" name="name" value="{esc(p["name"])}" maxlength="{people_srv.NAME_MAX}"'
                      f' aria-label="{esc(p["login"])} 이름">'
                      + '<button type="submit">이름 고치기</button>')
        drop = "" if me else form("/people/delete/ask", sess, hidden("id", p["id"])
                                  + '<button type="submit">지우기</button>')
        rows.append(f'<div class="row"><b>{esc(p["login"])}</b>{esc(me)} {esc(p["name"])}{on}{role}'
                    f'<p class="meta">넣은 때 {esc(p["created"])} · 마지막 로그인 {esc(last)}'
                    f' · 콘솔 판 {_console_cell(conn, p["id"], minimum)}</p>'
                    f'<div class="acts">{rename}{grant}{toggle}{drop}</div></div>')
    add = form("/people/add", sess,
               field("GitHub 아이디", '<input type="text" name="login" placeholder="octocat" required>')
               + field("이름(선택)", '<input type="text" name="name">')
               + '<button type="submit" class="primary">사람 넣기</button>')
    rule = ("관리자만 팀 설정, 사람, 저장소, 프로젝트를 고치고 팀원에게는 「팀원 요청」, 「내 연결 토큰」, 「보여 주는 중」만 보인다. 마지막 관리자는 내리거나 끌 수 없다. "
            "관리자로 정할 수 있는 사람은 켜져 있고 한 번은 로그인한 사람이다."
            if people_srv.admin_logins(conn) else
            "아직 관리자가 없어 켜진 사람 모두가 이 화면들을 쓴다. 한 명을 관리자로 정하면 그때부터 나머지 사람에게는 「팀원 요청」, 「내 연결 토큰」, 「보여 주는 중」만 보인다.")
    return (f'<div class="card"><h1>사람</h1>'
            '<p class="meta">끈 사람은 포털에 못 들어오고 그 사람의 연결 토큰도 곧바로 닫힌다. '
            '켜진 사람이 하나뿐이면 끌 수 없다. 지우기는 잘못 넣은 사람만 된다 — 한 번도 로그인하지 않았고 '
            '연결 토큰도 기록도 없는 사람이다. 기록이 붙은 사람은 끈다.</p>'
            f'<p class="meta">{rule}</p>'
            f'{error_card(error)}{"".join(rows)}</div>'
            f'<div class="card"><h2>넣기</h2>{add}'
            '<p class="meta">숫자 GitHub id 는 그 사람의 첫 로그인이 묶는다. 아이디를 잘못 넣었으면 그 사람을 지우고 '
            '다시 넣는다.</p></div>'), "사람"


def _person_journal(conn, sess, fields):
    def also(c, row):
        _journal(c, sess).add("person", "upsert", row["login"], fields=fields,
                              data=journal.person_row(c, row["login"]))
    return also


def person_add(conn, sess, form_):
    try:
        people_srv.add(conn, first(form_, "login"), name=first(form_, "name"),
                       also=_person_journal(conn, sess, ["login", "name", "disabled"]))
    except people.DuplicateError as e:
        raise Refused(400, str(e)) from None
    except ValueError as e:
        raise Refused(400, f"{e} — GitHub 아이디는 영문·숫자·하이픈 39자까지다") from None
    return None


def person_toggle(conn, sess, form_):
    try:
        people_srv.set_disabled(conn, _person_id(form_), first(form_, "off") == "1",
                                also=_person_journal(conn, sess, ["disabled"]))
    except (people_srv.LastPersonError, people.LastAdminError) as e:
        raise Refused(409, str(e)) from None
    except people_srv.NotFound as e:
        raise Refused(404, str(e)) from None
    return None


def person_admin(conn, sess, form_):
    raw, on = first(form_, "id"), first(form_, "on")
    if not raw.isdecimal() or on not in ("0", "1"):
        raise Refused(400, "사람 번호나 값이 아니다")
    try:
        people_srv.set_admin(conn, int(raw), on == "1", seen_only=True, also=_person_journal(conn, sess, ["role"]))
    except (people.LastAdminError, people_srv.NotSeenError) as e:
        raise Refused(409, str(e)) from None
    except people_srv.NotFound as e:
        raise Refused(404, str(e)) from None
    if not people_srv.can_admin(conn, sess.user_id):      # 나를 내렸다 — 사람 화면은 이제 403 이라 첫 화면으로
        return redirect(ADMIN_HOME)
    return None


def _person_id(form_):
    raw = first(form_, "id")
    if not raw.isdecimal():
        raise Refused(400, "사람 번호가 아니다")
    return int(raw)


def person_rename(conn, sess, form_):
    try:
        people_srv.rename(conn, _person_id(form_), first(form_, "name"),
                          also=_person_journal(conn, sess, ["name"]))
    except people_srv.NotFound as e:
        raise Refused(404, str(e)) from None
    except ValueError as e:
        raise Refused(400, str(e)) from None
    return None


def person_delete_ask(conn, sess, form_):
    """「지우기」를 눌렀다 — 쓰지 않고 확인 화면만 낸다(도메인으로 열기 허용과 같은 꼴). 지울 수 없는 사람이면 까닭과 「끄기」를 낸다."""
    uid = _person_id(form_)
    p = people_srv.get(conn, uid)
    if p is None:
        raise Refused(404, f"사람이 없다: {uid}")
    who = f'<b>{esc(p["login"])}</b> {esc(p["name"])}'
    back = f'<a class="btn sm" href="{esc(href("/people"))}">사람으로 돌아가기</a>'
    reasons = ["나 자신이다"] if uid == sess.user_id else people_srv.delete_blockers(conn, uid)
    if reasons:
        off = "" if p["disabled"] or uid == sess.user_id else form("/people/toggle", sess, hidden("id", uid) + hidden("off", "1")
                                            + '<button type="submit" class="primary">대신 끄기</button>')
        body = ('<div class="card"><h1>지울 수 없다</h1>'
                f'<p>{who} 은(는) 기록이 붙어 지우지 않는다.</p>'
                '<ul>' + "".join(f"<li>{esc(r)}</li>" for r in reasons) + '</ul>'
                '<p class="meta">지우면 일지와 이슈에 남은 아이디가 아무도 아닌 이름이 된다. 더 쓰지 않을 사람이면 끈다 — '
                '끈 사람은 포털에 못 들어오고 연결 토큰도 닫힌다.</p>'
                f'<div class="acts">{off}{back}</div></div>')
        return html_response(200, page(conn, "지울 수 없다", body, sess=sess, active="/people"))
    body = ('<div class="card"><h1>사람 지우기</h1>'
            f'<p>{who} 을(를) 사람 목록에서 지운다.</p>'
            '<p class="meta">한 번도 로그인하지 않았고 연결 토큰도 기록도 없는 사람이다. 지우면 되돌릴 수 없고, '
            '콘솔들의 사람 목록에서도 빠진다. 같은 아이디는 다시 넣을 수 있다.</p>'
            + form("/people/delete", sess, hidden("id", uid)
                   + '<button type="submit" class="primary">지우기</button>'
                   + f'<a class="btn sm" href="{esc(href("/people"))}">취소</a>')
            + '</div>')
    return html_response(200, page(conn, "사람 지우기", body, sess=sess, active="/people"))


def person_delete(conn, sess, form_):
    def also(c, row):           # 콘솔은 이 행을 받아 사람 사본에서 지운다. 옛 콘솔은 `delete` 를 모르고 upsert 로
        # 넣으므로 `disabled` 를 1 로 싣는다 — 옛 콘솔에는 꺼진 사람으로 남을 뿐 켜진 사람으로 되살아나지 않는다.
        _journal(c, sess).add("person", "delete", row["login"], fields=["login"],
                              data={"login": row["login"], "name": row["name"], "disabled": 1})
    try:
        people_srv.delete(conn, _person_id(form_), me=sess.user_id, also=also)
    except people_srv.NotFound as e:
        raise Refused(404, str(e)) from None
    except (people_srv.SelfError, people_srv.InUseError, people_srv.LastPersonError, people.LastAdminError) as e:
        raise Refused(409, str(e)) from None
    return None


# ── 내 연결 토큰 ──────────────────────────────────────────────────────

def relay_prefix_url(sess):
    """그 사람 콘솔의 도메인 주소 — `<공개 주소>/c/<아이디 소문자>/`."""
    return f"{conf.public_url()}/c/{sess.login.lower()}/"


def console_path(sess):
    """도메인으로 여는 내 콘솔의 앱 경로."""
    return "/c/" + sess.login.lower() + "/"


def relay_line(conn, sess):
    """첫 화면의 내 콘솔 연결 한 줄(HTML) — 서버 스위치 꺼짐 · 허용 없음 · 허용만 · 연결 있음."""
    if not relay.enabled(conn):
        if not people_srv.can_admin(conn, sess.user_id):
            return f"내 콘솔: 팀 서버의 「도메인으로 열기」가 꺼져 있음 — 관리자({esc(admin_names(conn))})가 켠다"
        return f'내 콘솔: 팀 서버의 「도메인으로 열기」가 꺼져 있음 — <a href="{esc(href("/settings"))}">팀 설정</a>에서 켬'
    granted = relay.grant_of(conn, sess.user_id)
    if granted is None:
        return f'내 콘솔: 허용 안 함 — <a href="{esc(href("/token"))}">내 연결 토큰</a>에서 허용'
    r = conn.execute("SELECT label FROM conn_token WHERE id=?", (granted,)).fetchone()
    label = r["label"] if r is not None else "?"
    info = relay.HUB.info(sess.user_id)
    if info is None:
        return f"내 콘솔: 허용됨({esc(label)}), 콘솔이 켜지 않음"
    return (f'내 콘솔: 이어짐({esc(info["label"])}, {esc(info["since"])}부터) — '
            f'<a href="{esc(href(console_path(sess)))}">열기</a>')


def relay_cell(conn, sess, tok):
    """토큰 줄의 「도메인으로 열기 허용」·「거두기」 단추 — 한 사람 한 토큰(`relay_grant`). 허용된 줄이면 거두기, 아니면 허용(확인 화면으로)."""
    if relay.grant_of(conn, sess.user_id) == tok["id"]:
        return (pill("ok", "도메인으로 열기 허용됨")
                + form("/token/relay/revoke", sess, '<button type="submit">거두기</button>'))
    return form("/token/relay/ask", sess, hidden("token_id", tok["id"]) + '<button type="submit">도메인으로 열기 허용</button>')


def machine_part(conn, sess, issued=None):
    """「기계 토큰」 절 — 관리자에게만 선다(이슈 #20223 판 3). 143 작업 실행기처럼 사람이 아닌 주체가 팀 주기 작업 끝점만
    부를 때 쓴다. 평문은 발급 응답에 한 번만 보이고, 파일을 그 머신에 두는 것은 사람 손이다."""
    if not people_srv.can_admin(conn, sess.user_id):
        return ""
    rows = []
    for t in conntoken.machine_tokens(conn):
        used = t["last_used"] or "아직 안 씀"
        revoke = form("/token/machine/revoke", sess, hidden("id", t["id"]) + '<button type="submit">폐기</button>')
        repo = f'저장소 {esc(t["repo"])}' if t["repo"] else "저장소 없음 — 못 쓴다, 거두고 새로 받는다"
        rows.append(f'<div class="row"><b>{esc(t["machine"])}</b>'
                    f'<p class="meta">{repo} · 만든 때 {esc(t["created"])} · 마지막 사용 {esc(used)}</p>{revoke}</div>')
    listing = "".join(rows) or '<p class="meta">살아 있는 기계 토큰이 없다.</p>'
    fresh = ""
    if issued is not None:
        name, repo, token = issued
        fresh = (f'<div class="row"><b>새 기계 토큰({esc(name)}, 저장소 {esc(repo)}) — 지금 한 번만 보인다</b>'
                 '<p class="meta">이 화면을 닫으면 다시 볼 수 없다. 그 머신의 실행기 토큰 파일 첫 줄에 두고 권한을 600 으로.</p>'
                 f'<p class="secret">{esc(token)}</p></div>')
    new = form("/token/machine/new", sess,
               field("기계 이름", '<input type="text" name="name" placeholder="143-runner" maxlength="40" required>')
               + field("저장소 키(이 토큰은 이 저장소의 작업만)",
                       '<input type="text" name="repo" placeholder="edge" maxlength="32" required>')
               + '<button type="submit" class="primary">발급</button>')
    return ('<div class="card"><h2>기계 토큰 — 관리자만</h2>'
            '<p class="meta">작업 실행기가 팀 주기 작업의 차례를 묻고 결과를 보낼 때만 쓴다(다른 끝점은 거절한다). '
            '토큰 하나는 저장소 하나에 묶인다 — 다른 저장소의 작업은 거절한다.</p>'
            f'{fresh}{listing}{new}</div>')


def _login_line(where, python):
    """요청 토큰을 적어 두는 명령 한 줄과 「복사」 — 길어서 폰에서도 다 보이게 줄이 바뀌는 칸에 담는다."""
    line = f"{python} .claude-shared/skills/team-ask/team_ask.py login --url {conf.public_url()}"
    return (f'<p class="flabel">{esc(where)}</p><div class="copy"><textarea readonly rows="4" aria-label="{esc(where)} 로그인 명령">\n{esc(line)}</textarea>'
            f'<button type="button" onclick="{esc(_COPY_JS)}">복사</button></div>')


def render_token(conn, sess, req, error, *, issued=None, machine_issued=None):
    rows = []
    for t in conntoken.list_for(conn, sess.user_id):
        used = t["last_used"] or "아직 안 씀"
        ver = t["last_version"] or "—"
        revoke = form("/token/revoke", sess, hidden("id", t["id"]) + '<button type="submit">폐기</button>')
        ask = t["scope"] == conntoken.ASK
        rows.append(f'<div class="row"><b>{esc(t["label"])}</b>{" " + pill("idle", "요청 토큰") if ask else ""}'
                    f'<p class="meta">만든 때 {esc(t["created"])} · 마지막 사용 {esc(used)}'
                    f'{"" if ask else " · 마지막 콘솔 판 " + esc(ver)}</p>'
                    f'{"" if ask else relay_cell(conn, sess, t)}{revoke}</div>')
    listing = "".join(rows) or '<p class="meta">살아 있는 연결 토큰이 없다.</p>'
    fresh = ""
    if issued is not None and issued[2] == conntoken.ASK:
        label, token, _scope = issued
        fresh = ('<div class="card"><h2>새 요청 토큰 — 지금 한 번만 보인다</h2>'
                 f'<p class="meta">이름표 {esc(label)}. 이 화면을 닫으면 다시 볼 수 없다(잃으면 폐기하고 새로 받는다). '
                 '이 토큰은 팀원 요청 끝점만 쓴다 — 관제소 연결에는 못 쓴다.</p>'
                 f'<p class="secret">{esc(token)}</p>'
                 '<p>EdgeSquare 저장소 폴더의 터미널에서 아래 한 줄을 한 번 돌리고, 물으면 위 토큰을 붙여 넣는다.</p>'
                 f'{_login_line("맥, 리눅스, WSL", "python3")}{_login_line("윈도우", "py")}</div>')
    elif issued is not None:
        label, token, _scope = issued
        fresh = install_portal.token_fresh_card(conn, sess, label, token)
    new = install_portal.token_issue_card(conn, sess, primary=issued is None or issued[2] == conntoken.ASK)
    return (f'{fresh}<div class="card"><h1>내 연결 토큰</h1>'
            f'<p class="meta">PC 마다 하나씩, 살아 있는 것은 {conntoken.MAX_PER_PERSON}개까지다. '
            '폐기하면 그 PC 의 콘솔은 곧바로 서버에 못 닿는다.</p>'
            f'{error_card(error)}{listing}</div>'
            f'{new}{machine_part(conn, sess, machine_issued)}'), "내 연결 토큰"


def token_new(conn, sess, form_):
    label, scope = first(form_, "label"), first(form_, "scope")
    try:
        _tid, token = conntoken.issue(conn, sess.user_id, label, scope=scope)
    except ValueError as e:
        raise Refused(400, str(e)) from None
    body, title = render_token(conn, sess, None, "", issued=(" ".join(label.split()), token, scope))
    return html_response(200, page(conn, title, body, sess=sess, active="/token"))


def token_revoke(conn, sess, form_):
    raw = first(form_, "id")
    if not raw.isdecimal() or not conntoken.revoke(conn, sess.user_id, int(raw)):
        raise Refused(404, "거둘 수 있는 내 토큰이 아니다(이미 폐기했거나 남의 것)")
    return None


def _machine_admin(conn, sess):
    if not people_srv.can_admin(conn, sess.user_id):
        raise Refused(403, "기계 토큰은 관리자만 발급하고 거둔다")


def machine_token_new(conn, sess, form_):
    _machine_admin(conn, sess)
    name, repo = first(form_, "name").strip(), first(form_, "repo").strip()
    try:
        _tid, token = conntoken.machine_issue(conn, name, repo)
    except ValueError as e:
        raise Refused(400, str(e)) from None
    body, title = render_token(conn, sess, None, "", machine_issued=(name, repo, token))
    return html_response(200, page(conn, title, body, sess=sess, active="/token"))


def machine_token_revoke(conn, sess, form_):
    _machine_admin(conn, sess)
    raw = first(form_, "id")
    if not raw.isdecimal() or not conntoken.machine_revoke(conn, int(raw)):
        raise Refused(404, "거둘 수 있는 기계 토큰이 아니다(이미 폐기했거나 사람의 것)")
    return None


def _own_live_token(conn, sess, form_):
    """폼의 `token_id` 가 내 살아 있는 토큰이면 그 행, 아니면 404 거절."""
    raw = first(form_, "token_id")
    row = None
    if raw.isdecimal():
        row = conn.execute("SELECT id, label FROM conn_token WHERE id=? AND user_id=? AND revoked_at='' AND scope=''",
                           (int(raw), sess.user_id)).fetchone()          # 요청 토큰은 「도메인으로 열기」를 못 쓴다
    if row is None:
        raise Refused(404, "허용할 수 있는 내 토큰이 아니다(이미 폐기했거나 남의 것이거나 요청 토큰)")
    return row


def relay_ask(conn, sess, form_):
    """「도메인으로 열기 허용」을 눌렀다 — 쓰지 않고 확인 화면만 낸다(한 번 더 누르는 폼)."""
    tok = _own_live_token(conn, sess, form_)
    other = relay.grant_of(conn, sess.user_id)
    swap = ""
    if other is not None and other != tok["id"]:
        swap = '<p class="meta">지금 허용된 다른 토큰은 거두고 이 토큰으로 바꾼다 — 그 PC 의 산 연결은 닫힌다.</p>'
    body = ('<div class="card"><h1>도메인으로 열기 허용</h1>'
            f'<p><b>{esc(tok["label"])}</b> PC 의 콘솔을 <code>{esc(relay_prefix_url(sess))}</code> 로 연다. 사내 망 밖에서도 열린다.</p>'
            '<p class="meta">허용한 뒤 그 PC 의 관제소 설정에서 「도메인으로 열기」를 켜야 이어진다. 언제든 「거두기」로 닫는다.</p>'
            f'{swap}'
            + form("/token/relay/grant", sess, hidden("token_id", tok["id"])
                   + '<button type="submit" class="primary">허용</button>'
                   + f'<a class="btn sm" href="{esc(href("/token"))}">취소</a>')
            + '</div>')
    return html_response(200, page(conn, "도메인으로 열기 허용", body, sess=sess, active="/token"))


def relay_grant(conn, sess, form_):
    tok = _own_live_token(conn, sess, form_)
    try:
        relay.grant(conn, sess.user_id, tok["id"])
    except ValueError as e:     # 확인과 쓰기 사이에 폐기됐다
        raise Refused(404, str(e)) from None
    return None


def relay_revoke(conn, sess, form_):
    relay.revoke_grant(conn, sess.user_id)      # 이미 없으면 그대로 돌아간다(멱등)
    return None


# ── 보여 주는 중 ──────────────────────────────────────────────────────

TO_TEAM, TO_LINK = "team", "link"       # 폼의 받는 사람 칸 `to` — 나머지 값은 사람 번호다
# 「복사」 — 글을 스크립트에 끼우지 않고 옆 칸의 값을 읽는다. 클립보드를 못 쓰면(http, 거절) 칸을 골라 둬 손으로 복사하게 한다.
_COPY_JS = ("const b=this,i=b.previousElementSibling,pick=()=>{i.focus();i.select()};"
            "navigator.clipboard?navigator.clipboard.writeText(i.value).then(()=>{b.textContent='복사했다'},pick):pick()")


def _number(raw):
    """폼·질의의 번호 — 숫자가 아니거나 DB 정수를 넘으면 None."""
    return int(raw) if raw.isdecimal() and len(raw) <= 18 else None


def _who(login, name):
    return f"{name}({login})" if name and name != login else login


def _when(epoch):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch))


def _share_path(login, key, path):
    """미리보기의 앱 경로 — 주인에게도 허용받은 팀원에게도 같은 주소다."""
    return f"/c/{login.lower()}/show/{key}/{path}"


def _share_target(src):
    """`(열쇠, 첫 경로)` — 경로는 다듬지 않는다(끝의 제어 문자도 꼴 검사가 봐야 한다)."""
    return first(src, "key"), (src.get("path") or [""])[0]


def _days_field(kind, chosen):
    days = share.DAYS[kind]
    chosen = chosen if chosen in days else share.DEFAULT_DAYS[kind]
    opts = "".join(f'<option value="{d}"{" selected" if d == chosen else ""}>{d}일</option>' for d in days)
    return field("기한", f'<select name="days">{opts}</select>')


def _share_card(conn, sess, src, picked):
    """확인 카드 — 무엇을 보이는지 먼저 열어 보게 하고, 팀원에게와 로그인 없는 링크를 폼 둘로 나눈다(기한의 기본이 다르다).
    `picked` 는 사람이 낸 폼이다(거절돼 다시 그릴 때만, 아니면 빈 값) — 받는 사람·기한·쓰기를 주소의 질의에서 읽으면 링크를 만든
    쪽이 쓰기를 미리 켜 둘 수 있다."""
    key, path = _share_target(src)
    name, to, days = share.clean_name(first(src, "name")), first(picked, "to"), _number(first(picked, "days"))
    try:
        share.check_target(key, path)
        look = (f'<p><a class="btn sm" href="{esc(href(_share_path(sess.login, key, path)))}" target="_blank" rel="noopener">'
                '먼저 열어 본다</a></p>'
                '<p class="meta">이름은 링크를 만든 쪽이 적은 글이다. 무엇이 열리는지 먼저 열어 확인한다.</p>')
    except share.Bad:               # 앞부분을 벗어나는 경로는 내 콘솔의 다른 화면으로 간다 — 링크를 안 낸다
        look = ""
    what = hidden("key", key) + hidden("path", path) + hidden("name", name)
    people_ = [("", "고른다"), (TO_TEAM, "팀 모두")] + [
        (str(p["id"]), _who(p["login"], p["name"])) for p in people_srv.list_people(conn)
        if not p["disabled"] and p["id"] != sess.user_id]
    opts = "".join(f'<option value="{esc(v)}"{" selected" if v and v == to else ""}>{esc(t)}</option>' for v, t in people_)
    on = " checked" if first(picked, "write") == "1" else ""
    team = form("/share/add", sess, what
                + field("받는 사람", f'<select name="to" required>{opts}</select>')
                + _days_field(share.KIND_TEAM, None if to == TO_LINK else days)
                + f'<label class="check"><input type="checkbox" name="write" value="1"{on}>로그인과 저장도 허용</label>'
                '<p class="meta">개발 슬롯처럼 로그인해야 보이는 서버에만 켠다. 켜면 받는 사람이 그 서버에 쓸 수 있다.</p>'
                '<button type="submit" class="primary">허용</button>', cls="stack")
    link = form("/share/add", sess, what + hidden("to", TO_LINK)
                + _days_field(share.KIND_LINK, days if to == TO_LINK else None)
                + '<button type="submit" class="primary">링크 만들기</button>', cls="stack")
    return (f'<div class="card share"><h1>{esc(name)}</h1>{look}</div>'
            f'<div class="card"><h2>팀원에게</h2>{team}</div>'
            '<div class="card"><h2>로그인 없는 링크</h2>'
            '<p class="meta">주소를 가진 사람은 누구나 기한까지 연다. 보기만 된다.</p>'
            f'<p class="meta">링크는 화면마다 하나다. 새로 만들면 전에 보낸 링크는 열리지 않는다.</p>{link}</div>')


def _share_row(sess, s, fresh):
    if s["kind"] == share.KIND_LINK:
        who, address = "링크를 가진 사람", f"/s/{s['link']}/"
    else:
        who = "팀 모두" if s["kind"] == share.KIND_TEAM else _who(s["to_login"], s["to_name"])
        address = _share_path(s["owner_login"], s["show_key"], s["path"])
    # 이름은 링크 공유여도 내 길로 연다 — 내가 확인한 것이 「마지막으로 연 때」로 남지 않는다
    mine = _share_path(sess.login, s["show_key"], s["path"])
    opened = _when(s["last_opened"]) if s["last_opened"] else "아직 안 엶"
    return ('<div class="row share">'
            + ('<p><b>허용했다 — 이 주소를 보낸다</b></p>' if fresh else "")
            + f'<a href="{esc(href(mine))}" target="_blank" rel="noopener"><b>{esc(s["name"])}</b></a>'
            + (pill("ok", "로그인과 저장 허용") if s["can_write"] else pill("idle", "보기만"))
            + f'<p class="meta">받는 사람 {esc(who)} · 끝나는 때 {_when(s["expires"])} · 마지막으로 연 때 {opened}</p>'
            f'<div class="copy"><input type="text" readonly value="{esc(conf.public_url() + address)}"'
            f' aria-label="{esc(s["name"])} 주소"><button type="button" onclick="{esc(_COPY_JS)}">복사</button></div>'
            + form("/share/off", sess, hidden("id", s["id"]) + '<button type="submit">끄기</button>') + '</div>')


def render_share(conn, sess, req, error):
    picked = _form(req) if req.method == "POST" else {}
    src = picked or req.query           # 열 때는 질의, 거절된 폼을 다시 그릴 때는 그 폼
    asked = bool(first(src, "key"))
    if asked and not error:
        try:
            share.check_target(*_share_target(src))
        except share.Bad as e:
            raise Refused(400, str(e)) from None
    new = _number(req.arg("new"))
    rows = sorted(share.list_for(conn, sess.user_id, time.time()), key=lambda s: s["id"] != new)     # 방금 만든 줄이 맨 위
    listing = ("".join(_share_row(sess, s, s["id"] == new) for s in rows)
               or '<p class="meta">지금 남에게 보여 주는 화면이 없다.</p>')
    head = "h2" if asked else "h1"
    return (error_card(error) + (_share_card(conn, sess, src, picked) if asked else "")
            + f'<div class="card"><{head}>보여 주는 중</{head}>'
            '<p class="meta">새로 보여 주려면 내 콘솔의 「보여 주는 화면」에서 고른다.</p>'
            f'{listing}</div>'), "보여 주는 중"


def share_add(conn, sess, form_):
    key, path = _share_target(form_)
    to = first(form_, "to")
    kind = {TO_TEAM: share.KIND_TEAM, TO_LINK: share.KIND_LINK}.get(to, share.KIND_PERSON)
    try:
        row = relay.start_share(conn, sess.user_id, key=key, path=path, name=first(form_, "name"), kind=kind,
                                to_user=_number(to), days=_number(first(form_, "days")), write=first(form_, "write") == "1")
    except share.Bad as e:
        raise Refused(400, str(e)) from None
    return redirect(f"/share?new={row['id']}")


def share_off(conn, sess, form_):
    sid = _number(first(form_, "id"))
    if sid is None or not relay.end_share(conn, sess.user_id, sid):
        raise Refused(404, "끌 수 있는 내 것이 아니다(이미 껐거나 남의 것)")
    return None


# ── 로그인 ────────────────────────────────────────────────────────────

def login_page(req):
    if conf.is_lan_host(req.headers.get("Host")):
        return _lan_login_page(req)
    conn = db.connect()
    try:
        err = req.arg("err")
        nxt = webauth.safe_next(req.arg("next") or "/")
        start = "/auth/github/start" + ("?next=" + urllib.parse.quote(nxt, safe="") if nxt != "/" else "")
        msg = LOGIN_ERROR_TEXT.get(err, "")
        body = ('<div class="card"><h1>로그인</h1>'
                + (f'<p class="meta">{esc(msg)}</p>' if msg else "")
                + f'<p><a class="btn sm primary" href="{esc(href(start))}">GitHub 로 로그인</a></p>'
                '</div>')
        return html_response(200, page(conn, "로그인", body))
    finally:
        conn.close()


def _lan_login_page(req):
    """사내 출처의 로그인 화면 — GitHub 단추 대신 `next` 주인 콘솔 직접 주소의 `/lan-login` 단추 하나. 단추와 안내 글이 그
    주인 아이디(로그인될 이름)를 말한다. 팀원 요청이면 도메인 주소의 로그인으로 가는 링크다. 단추를 낼 때만 새 `wd_lanstate` 를 심는다. 단추를 못 내면(아이디 모름·공유받은
    화면·연결 없음·옛 콘솔) 까닭 한 줄이다."""
    nxt = webauth.safe_next(req.arg("next") or "/")
    m = LAN_NEXT_RE.match(nxt)
    shared = bool(LAN_SHARE_RE.match(nxt))
    login = m.group(1).lower() if m else ""
    direct = relay.direct_url(login) if m and not shared else None
    headers = ()
    if direct:
        state = secrets.token_urlsafe(32)
        # 그 콘솔 직접 주소(바깥 절대 주소)라 서버 사이트 접두(`href()`)를 붙이지 않는다
        console_href = direct + "/lan-login?" + urllib.parse.urlencode({"state": state, "next": nxt})
        inner = (f'<p class="meta">{esc(LAN_HOW.format(login=login))}</p>'
                 f'<p><a class="btn sm primary" href="{esc(console_href)}">{esc(LAN_BUTTON.format(login=login))}</a></p>')
        headers = (("Set-Cookie", webauth.lanstate_cookie_header(state)),)
    elif LAN_ASK_RE.match(nxt) and conf.public_url_set():       # 주소의 앞은 서버 설정뿐이고 `next` 는 거른 앱 경로를 질의로만 싣는다
        domain_href = conf.public_url() + "/login?next=" + urllib.parse.quote(nxt, safe="")
        inner = (f'<p class="meta">{esc(LAN_ASK)}</p>'
                 f'<p><a class="btn sm primary" href="{esc(domain_href)}">{esc(LAN_ASK_BUTTON)}</a></p>')
    else:
        why = (LAN_UNKNOWN if not m else LAN_SHARED if shared
               else LAN_OLD if direct == "" else LAN_NO_LINK)
        inner = f'<p class="meta">{esc(why)}</p>'
    conn = db.connect()
    try:
        return html_response(200, page(conn, "로그인", '<div class="card"><h1>로그인</h1>' + inner + "</div>"), headers)
    finally:
        conn.close()


def lan_code(req):
    """`GET /auth/code?code=&next=` — 콘솔 직접 주소가 돌려보낸 일회용 코드로 로그인한다. 사내 출처로 온 요청만 받는다
    (도메인 출처는 이 끝점을 모른다 — 404)."""
    if not conf.is_lan_host(req.headers.get("Host")):
        return Response(404, "없는 경로다\n".encode("utf-8"))
    conn = db.connect()
    try:
        res = webauth.code_finish(
            conn, code=req.arg("code"), state_cookie=webauth.cookie_get(req.headers, webauth.LAN_COOKIE),
            nxt=req.arg("next"), ip=webauth.audit_ip(req.headers, req.client), ua=req.headers.get("User-Agent", ""))
        if res.status != 302:           # 코드·state 는 안 적는다
            print("[portal] lan-code-rejected", file=sys.stderr, flush=True)
            return html_response(res.status, page(conn, "로그인 실패", error_card(LAN_CODE_FAIL)),
                                 tuple(("Set-Cookie", c) for c in res.cookies))
        return redirect(res.location, code=302, cookies=res.cookies)
    finally:
        conn.close()


def github_start(req):
    try:
        location, cookie = webauth.oauth_begin(req.arg("next"))
    except webauth.GithubError:
        return redirect("/login?err=github", code=302)
    return redirect(location, code=302, cookies=(cookie,))


def github_callback(req):
    conn = db.connect()
    try:
        res = webauth.oauth_finish(
            conn, code=req.arg("code"), state=req.arg("state"),
            oauth_cookie=webauth.cookie_get(req.headers, webauth.OAUTH_COOKIE),
            ip=webauth.audit_ip(req.headers, req.client), ua=req.headers.get("User-Agent", ""))
        if res.rejected_login:          # 누가 시도했는지 아이디만 — 코드·state·토큰은 안 적는다
            print(f"[portal] login-rejected login={res.rejected_login}", file=sys.stderr, flush=True)
        if res.status != 302:
            body = error_card("로그인 확인에 실패했다 — 처음부터 다시 시도하라.")
            return html_response(res.status, page(conn, "로그인 실패", body),
                                 tuple(("Set-Cookie", c) for c in res.cookies))
        return redirect(res.location, code=302, cookies=res.cookies)
    finally:
        conn.close()


def logout(req):
    conn = db.connect()
    try:
        sess = webauth.session(conn, req.headers)
        if not webauth.form_ok(sess, first(_form(req), CSRF_FIELD)):
            return html_response(403, page(conn, "거절", error_card("폼 확인값이 맞지 않는다 — 화면을 새로 열고 다시 보내라.")))
        webauth.logout(conn, webauth.cookie_get(req.headers, webauth.COOKIE))
    finally:
        conn.close()
    return redirect("/login", cookies=(webauth.set_cookie_header("", clear=True),))


# ── 라우트 ────────────────────────────────────────────────────────────

def routes():
    """서버 라우트 표에 더할 행 — `app.default_routes` 가 싣는다."""
    def pair(path, render, posts):
        out = [Route("GET", path, screen(render, path), name=f"portal{path.replace('/', '-')}")]
        for sub, work in posts:
            out.append(Route("POST", path + sub, action(work, render, path, back=path),
                             name=f"portal{(path + sub).replace('/', '-')}"))
        return out
    return [
        Route("GET", "/", root, name="portal-root"),
        *pair("/repos", render_repos, (("/add", repo_add), ("/toggle", repo_toggle))),
        *pair("/projects", render_projects, (("/add", project_add), ("/edit", project_edit))),
        *pair("/settings", render_settings, (("", setting_save), ("/console/clear", console_clear),
                                              ("/console/restore", console_restore))),
        *pair("/people", render_people, (("/add", person_add), ("/toggle", person_toggle),
                                          ("/admin", person_admin), ("/rename", person_rename),
                                          ("/delete/ask", person_delete_ask), ("/delete", person_delete))),
        *pair("/token", render_token, (("/new", token_new), ("/revoke", token_revoke),
                                         ("/relay/ask", relay_ask), ("/relay/grant", relay_grant),
                                         ("/relay/revoke", relay_revoke),
                                         ("/machine/new", machine_token_new),
                                         ("/machine/revoke", machine_token_revoke))),
        *pair("/share", render_share, (("/add", share_add), ("/off", share_off))),
        *pair("/asks", asks_portal.render_list, (("/new", asks_portal.new_draft),)),
        *pair("/install", install_portal.render, (("/new", install_portal.new),)),
        *pair("/app", app_portal.render, (("/link", app_portal.new), ("/link/off", app_portal.off))),
        Route("GET", "/install/state", install_portal.state_route, name="portal-install-state"),
        Route("GET", "/ask/", asks_portal.get, prefix=True, name="portal-ask"),
        Route("POST", "/ask/", asks_portal.post, prefix=True, max_bytes=askfile.MAX_BYTES, name="portal-ask-write"),
        Route("GET", "/login", login_page, name="login"),
        Route("GET", "/auth/github/start", github_start, name="github-start"),
        Route("GET", "/auth/github/callback", github_callback, name="github-callback"),
        Route("GET", "/auth/code", lan_code, name="lan-code"),
        Route("POST", "/logout", logout, name="logout"),
    ]
