"""기기 등록 화면(이슈 #20757) — 직접 주소의 문이 등록하지 않은 기기에 내는 유일한 화면이고 주소 `/device` 의 몸이다.

스스로 완결한 HTML 이다. 누구나 열 수 있는 화면이라 셸, 쓰기 토큰, 관제소의 자산과 자료를 싣지 않는다. 판정과 등록은 `devdoor`, 라우트는
`console.Handler` 가 맡는다. QR 의 코드는 주소의 `#` 뒤로 와서(요청에 안 실린다) 화면의 스크립트가 칸에 옮기고 주소에서 지운다."""
import base64
import hashlib
import html

import ui

PATH = "/device"
CARD = "/settings#sec-door"         # 설정 화면의 「등록한 기기」 카드
BAD_CODE = "코드가 맞지 않거나 이미 썼거나 시간이 지났습니다. 새 코드를 받아 넣어 주세요."

_CSS = """
:root{color-scheme:light dark;--bg:#f6f7f9;--card:#fff;--ink:#1b1f24;--mut:#5d6670;--line:#dde1e6;--ac:#2f6fdb;--on:#fff;--dg:#b3382c}
@media(prefers-color-scheme:dark){:root{--bg:#0f1216;--card:#181c22;--ink:#e6e9ed;--mut:#98a2ad;--line:#2a3038;--ac:#6fa3f5;--on:#0f1216;--dg:#ee8a7f}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 system-ui,sans-serif;padding:24px 16px;word-break:keep-all;overflow-wrap:anywhere}
main{max-width:400px;margin:auto;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px}
h1{font-size:19px;margin:0 0 6px}
p{margin:0 0 12px}
.m,ol,label{color:var(--mut);font-size:13px}
.dg{color:var(--dg)}
a{color:var(--ac)}
label{display:block;margin:12px 0 4px}
input{width:100%;font:16px/1.4 system-ui,sans-serif;padding:10px 12px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--ink);min-height:44px}
.code{font:600 20px/1 ui-monospace,monospace;letter-spacing:.18em;text-transform:uppercase}
button,.go{display:block;width:100%;min-height:44px;margin-top:16px;padding:10px 16px;font:inherit;text-align:center;text-decoration:none;border:1px solid var(--ac);border-radius:8px;background:var(--ac);color:var(--on);cursor:pointer}
button:disabled{opacity:.6;cursor:default}
:focus-visible{outline:2px solid var(--ac);outline-offset:2px}
ol{margin:0;padding-left:20px}
code{font-family:ui-monospace,monospace;color:var(--ink)}
hr{border:0;border-top:1px solid var(--line);margin:18px 0}
"""

# `#` 은 `/device` 에서만 읽는다 — 다른 주소에서 뜬 등록 화면의 `#` 은 그 화면의 것이다. 이 화면이 이미 떠 있는 탭에서 QR 의 링크를 열면 문서가 새로 뜨지
# 않아 `hashchange` 도 받는다.
_JS = """
(function () {
  var c = document.getElementById('c'), f = document.getElementById('f'), b = document.getElementById('b');
  function take() {
    if (!location.hash || !/\\/device$/.test(location.pathname)) return;
    var m = /([A-Za-z0-9]{4})-?([A-Za-z0-9]{4})$/.exec(location.hash);
    history.replaceState(null, '', location.pathname + location.search);
    if (m && c) c.value = (m[1] + '-' + m[2]).toUpperCase();
  }
  take();
  window.addEventListener('hashchange', take);
  if (!f) return;
  f.addEventListener('submit', function () { b.disabled = true; });
  window.addEventListener('pageshow', function () { b.disabled = false; });
})();
"""


def _hash(text):
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii") + "'"


# 틀은 같은 출처만 — 데스크톱의 칸과 이슈 창이 이 화면을 품는다.
HEADERS = (("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"), ("X-Content-Type-Options", "nosniff"),
           ("X-Frame-Options", "SAMEORIGIN"),
           ("Content-Security-Policy", f"default-src 'none'; script-src {_hash(_JS)}; style-src {_hash(_CSS)}; form-action 'self'; "
                                       "base-uri 'none'; frame-ancestors 'self'"))


def _doc(title, body):
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{title}</title><style>{_CSS}</style></head><body><main>{body}</main><script>{_JS}</script></body></html>")


def page(label, *, door_on=True, error="", next_path=""):
    """코드와 기기 이름을 받는 화면. `next_path` 는 등록한 뒤 돌아갈 콘솔 안 주소다(받는 쪽이 `auth.safe_next` 로 다시 거른다)."""
    lead = "등록한 기기에서만 관제소가 열립니다. 코드를 넣으면 이 브라우저가 등록됩니다."
    if not door_on:
        lead = ("지금은 문이 꺼져 있어 등록하지 않아도 관제소가 열립니다. 설정 화면의 "
                f'<a href="{ui.addr(CARD)}">「등록한 기기」</a>에서 코드 없이 등록할 수 있고, 받은 코드가 있으면 여기에 넣습니다.')
    err = f'<p class="dg" role="alert">{html.escape(error)}</p>' if error else ""
    back = f'<input type="hidden" name="next" value="{html.escape(next_path)}">' if next_path else ""
    return _doc("기기 등록", (
        f"<h1>이 기기는 등록되지 않았습니다</h1><p>{lead}</p>{err}"
        f'<form id="f" method="post" action="{ui.addr(PATH)}">{back}'
        '<label for="c">등록 코드</label><input id="c" class="code" name="code" required maxlength="20" autocomplete="off" '
        'autocapitalize="characters" spellcheck="false">'
        f'<label for="n">기기 이름</label><input id="n" name="label" maxlength="40" autocomplete="off" value="{html.escape(label)}">'
        '<button id="b">이 기기 등록</button></form>'
        '<hr><p class="m">코드는 셋 가운데 한 곳에서 받습니다. 5분 동안 한 번 쓸 수 있습니다.</p>'
        "<ol><li>이미 등록한 기기의 설정 화면 「등록한 기기」</li><li>도메인 주소로 연 같은 화면</li>"
        "<li>관제소 PC 의 터미널에서 <code>watchdog door code</code></li></ol>"))


def done_page():
    return _doc("기기 등록", '<h1>이미 등록한 기기입니다</h1><p>이 브라우저에서는 관제소가 바로 열립니다.</p>'
                             f'<a class="go" href="{ui.addr("/")}">첫 화면 열기</a>')
