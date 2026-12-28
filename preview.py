"""화면 미리보기 서버 — 콘솔과 **다른 포트**(`config.PREVIEW_PORT` = 8100). 이슈 #380.

WebSquare 엔진이 `sessionStorage` 를 만지므로 `allow-same-origin` 이 없으면 부트가
죽는다. 그런데 그걸 콘솔과 같은 오리진에서 주면 `codeview` 주석의 사슬
(`window.open('/notifications')` → CSP 없는 콘솔 DOM → 토큰 hidden → 상태 변경
POST)이 그대로 열린다. 포트를 가르면 "same origin" 이 `:8100` 을 가리켜 콘솔
(`:8097`)에 닿지 않는다 — **실측으로 확인했다**: 같은 CSP 를 같은 오리진에서 돌린
대조군은 `parent.document`·`localStorage` 가 전부 뚫렸다. 서비스도 systemd 유닛도
새로 만들지 않는다(같은 프로세스, 서버 객체 하나 더 — `console.main()`).

**여는 것은 doc root 아래 하나뿐이다**(`config.PREVIEW_DOC_ROOT`). URL 의 경로는
그 아래를 가리키는 상대경로로만 해석한다 — 리포 루트 기준 경로를 쓸 방법이 없다.
검사로 걸러 내는 게 아니라 **표현할 수 없게** 만든 것이라, 나중에 검사 한 줄을
지워도 봉쇄가 안 풀린다.

이 포트엔 토큰 검사가 없다(엔진이 부르는 자산 112건마다 헤더를 붙일 수 없다).
그래서 밖으로 나가는 표면을 좁히는 쪽이 전부다 — sha 고정 · doc root 한정 ·
`.files` 멤버십 · realpath 봉쇄 · 타입 표.

직접 주소의 문(이슈 #20757)이 서 있으면 `/p/` 아래는 콘솔이 준 쿠키를 함께 본다(`devdoor`). 쿠키는 포트를 가르지 않고, 문서가 `allow-same-origin` 이라
딸린 자산에도 실려 헤더를 붙일 필요가 없다.
"""
import contextlib
import html
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, unquote, urlparse

import auth
import codecache
import codeview
import config
import devdoor
import tlsserve

# **네 토큰이 전부 load-bearing 이다**(spec B1 실측).
# · `default-src` 가 없으면 `<img src="https://밖/?x=…">` 로 GET 유출이 나간다
#   (`connect-src` 는 `img-src`·`script-src` 를 안 덮는다 — 부모 서버 로그에 200 으로
#   찍혔다). `allow-same-origin` 이 있어 문서가 opaque 가 아니므로 `'self'` 가 같은
#   저장소의 상대 리소스에 그대로 매칭된다 — 경화 후 렌더는 픽셀 동일했다.
# · `sandbox` 를 빼면 top-nav 하이재킹이 성공한다(콘솔 창이 끌려갔다) · 팝업이
#   열린다 · `document.domain` 대입이 된다.
# · `allow-same-origin` 을 줄 수 있는 근거는 **다른 포트** 하나뿐이다. 콘솔 포트로
#   합치는 날 이 한 낱말이 위 사슬을 통째로 되연다.
#   사외 `/screen/`(콘솔 포트, 이슈 #20059)은 이 낱말 없이(`isolate.csp`) 같은 엔진을 낸다 — 격리로 연 화면이
#   지금 방식과 요소 수가 같았다(132개, 설계서 2절 실측).
# · `connect-src 'none'` 이 나가는 쪽(fetch·XHR·WebSocket·sendBeacon)을 닫는다.
CSP = ("sandbox allow-scripts allow-same-origin; "
       "default-src 'self' 'unsafe-inline' 'unsafe-eval' data: blob:; "
       "connect-src 'none'")
HEADERS = (("Content-Security-Policy", CSP),
           ("Referrer-Policy", "no-referrer"),
           ("X-Content-Type-Options", "nosniff"))

# 스냅샷 디렉터리 이름은 **40자 sha** 다(`codecache.SHA40`). 짧은 sha 를 받아 줘야
# 할 이유가 없다 — 어차피 아무것도 못 찾고, 받아들이는 표면만 넓어진다.
SHA_RE = re.compile(r"^[0-9a-f]{40}$")

DOC_PREFIX = config.PREVIEW_DOC_ROOT + "/"

# 콘솔과 같은 인터페이스에 바인드한다. `console.HOST` 를 읽어 오면 순환 import 가
# 된다(console → preview) — 둘 다 `config.CONSOLE_BIND` 를 읽는다(이슈 #1050).
HOST = config.CONSOLE_BIND


class _NotFound(Exception):
    """404 로 모으는 내부 신호 — 밖에는 사유를 말하지 않는다(경로 존재 여부가 곧 정보다)."""


# 공개 이름 — 이 모듈 밖(콘솔의 사외 `/screen/`, 이슈 #20059)이 `resolve` 의 404 를 잡을 때 쓴다.
NotFound = _NotFound


# ── Task 14: 화면 한 장이 실제로 부르는 자산 ──────────────────────────────
#
# 세 가지가 **스냅샷에 없어서** 화면이 조용히 반쪽이 된다.
# ① 엔진 `javascriptLoader.wq` — jar 안 서블릿이라 어느 ref 에도 파일이 없다.
#    추적 파일 `wbd_R1564_babel_main.js` 가 같게 렌더한다(spec B2 실측). 저장소
#    HTML 을 고쳐 그 자리를 갈아 끼우지 **않는다** — 호스트 문서가 번들을 직접
#    부른다(아래 Task 16 블록).
# ② `config_runtime.js` — gitignore 라 git 에도 없다. 추적 파일 `config.js` 를
#    앱 부팅과 같은 3치환으로 만들어 낸다. 호스트 문서는 그 본문을 **인라인**으로
#    박고(`connect-src 'none'` 이라 가지러 나갈 수가 없다), 이 주소는 엔진의
#    `configPath` 가 가리키는 자리로 남는다.
# ③ 래스터 이미지·웹폰트 — `config.CODE_SNAPSHOT_EXCLUDE` 가 통째로 빼므로
#    스냅샷 트리엔 없다(`.files` 엔 있다). git 에서 꺼낸다.
#
# **만든 것은 스냅샷에 쓰지 않는다.** 스냅샷은 `git archive` 산출물이라, 한 번
# 오염되면 그 sha 의 트리가 더는 그 sha 가 아니다 — 메모리에서 만들어 곧장 낸다.

ENGINE_BUNDLE = "websquare/_websquare_/wbd_R1564_babel_main.js"   # 추적 파일
APP_JS = "websquare/app.js"

CONFIG_JS = "websquare/config.js"               # 추적본(doc root 기준)
# 앱 자신이 쓰는 주소다 — 실측: `websquare/global.js:291` 이
# `${edgesquare.contextPath.api}/websquare/_websquare_/config_runtime.js` 를 박고,
# 두 오리진 하네스도 `WebSquare.configPath` 에 같은 꼴을 넣고 화면을 그렸다.
# 호스트 문서가 그 값을 그대로 쓰므로 **서버가 내는 주소도 같아야** 안 빈다.
CONFIG_RUNTIME = "websquare/_websquare_/config_runtime.js"  # gitignore
# 만들 때 붙이는 글자와 인라인하려고 벗기는 글자가 **한 자리에서** 나와야 한다.
EXPORT_PREFIX = "export default "


def config_runtime_from(src):
    """`config.js` → `config_runtime.js` 바이트. 앱 부팅이 하는 것과 같은 3치환이다.

    첫 `{` 앞을 자르고(`var x = ` 같은 선언을 버린다), `/cm/`·`/lang/` 을 한 단
    올리고(미리보기는 `websquare/` 깊이에서 문서를 연다), `export default` 를 붙인다."""
    i = src.find("{")
    if i < 0:
        raise _NotFound
    body = src[i:].replace("/cm/", "../cm/").replace("/lang/", "../lang/")
    return (EXPORT_PREFIX + body).encode("utf-8")


def config_runtime(snap):
    """그 sha 의 추적 `config.js` 로 만든다 — 없으면 404(딴 ref 것으로 안 떨어진다)."""
    codeview.check_file(snap, DOC_PREFIX + CONFIG_JS)      # `.files` 안인가
    try:
        src = _read_confined(snap, DOC_PREFIX + CONFIG_JS)
    except OSError:
        raise _NotFound
    return config_runtime_from(src.decode("utf-8", "replace"))


def _confined_full(snap, rel):
    """doc root 아래 실체 경로. **심링크로 밖을 가리키면 `_NotFound`** 다.

    `.files` 는 심링크도 담으므로(ls-tree) 멤버십으로는 못 막는다 — realpath 하나가
    막는다. **읽기와 갈라 둔 이유**: wpack 재생성은 파일을 읽지 않고 변환기
    서브프로세스에 *경로를 넘긴다* — 그 갈래가 봉쇄를 제 손으로 다시 짜면 언젠가
    한쪽만 고쳐진다."""
    full = os.path.join(snap.root, rel)
    root = os.path.realpath(os.path.join(snap.root, config.PREVIEW_DOC_ROOT))
    if not os.path.realpath(full).startswith(root + os.sep):
        raise _NotFound
    return full


def _read_confined(snap, rel):
    """doc root 아래 실체 파일 바이트. 없는 파일은 `OSError` 로 올려 호출부가 git
    갈래를 고르게 둔다(봉쇄 위반과 한 예외로 뭉치면 "밖을 가리킨다" 가 "없다" 로
    둔갑해 git 갈래로 새 나간다)."""
    with open(_confined_full(snap, rel), "rb") as f:
        return f.read()


# ── Task 16 고침: 호스트 문서를 **지어 낸다** ─────────────────────────────
#
# 단추가 처음 가리킨 `websquare/websquare.html` 은 화면 호스트가 아니라 **앱 셸**
# 이다(실측 2026-09-07): `<body>` 가 비어 있고, `../../api/site/brand/bootstrap.js`
# 라는 백엔드 API 를 동기로 부른 뒤 `global.js` 를 싣는다. 미리보기 서버엔 그 API
# 가 없고, 있어도 CSP 의 `connect-src 'none'` 이 XHR 을 닫는다. 게다가 그 파일은
# `w2xPath` 를 읽지도 않는다 — 읽는 것은 `websquare/devicePreview.html` 이고,
# 그마저 `/websquare/websquare.html?w2xPath=…`(리포 절대경로)로 같은 셸에 iframe 을
# 다시 건다. 즉 **저장소 안엔 이 자리에 쓸 문서가 없다.**
#
# 두 오리진 실측(`evidence/2026-09-07-code-preview-origin/build.py`)에서 화면이
# 실제로 그려진 구성은 그 하네스가 **스스로 지어 낸 문서** 하나뿐이었다. 그것을
# 옮긴다 — 순서(저장소 shim → 설정 인라인 → 전역 → 번들 → BootLoader 패치 → app)가
# 그대로 계약이다. 하네스의 보안 프로브(`__secProbe*`·`__PARENT_ORIGIN`)는 격리를
# **재려고** 만든 것이라 옮기지 않는다.
#
# **엔진을 띄운다고 주장하는 자리는 여기 하나다.** Task 14 의 shim(`suffixEnable`
# ·`@cache`)과 저장소 HTML 서블릿 재작성은 접었다 — shim 이 하던 둘은 이 문서
# 안으로 들어왔고, 재작성은 애초에 단추가 가리키던 앱 셸엔 한 번도 안 걸렸다(그
# 파일은 `javascriptLoader.wq` 를 부르지 않는다). 둘을 나란히 두면 부팅 계약이
# 두 자리로 갈려 언젠가 한쪽만 고쳐진다.
#
# `config_runtime` 과 같은 계약으로 **메모리에서 만들어 곧장 낸다.**
HOST_VERSION = 1
# **`websquare/` 깊이여야 한다** — 설정 3치환(`/cm/` → `../cm/`)이 그 깊이를
# 전제로 상대경로를 만든다. 다른 깊이에 두면 아무 오류 없이 자산이 어긋난다.
HOST_PAGE = "websquare/__preview_host__.html"
SCREEN_PARAM = "w2xPath"

# 자리표시자는 `__…__` 꼴 하나로 통일한다. **`__WSQ_CFG_BODY__` 를 맨 마지막에**
# 갈아야 설정 본문이 다른 자리표시자를 담고 있어도 다시 안 갈린다.
HOST_TMPL = """<!DOCTYPE html><html lang="ko"><head><meta charset="UTF-8">
<title>__SCREEN_TITLE__</title></head><body>
<script>
/* preview host V__VER__ */

/* 1. 저장소 shim. 지금은 CSP 에 `allow-same-origin` 이 있어 안 걸리지만, 그
   낱말이 빠지는 날 문서는 opaque origin 이 되고 엔진은 sessionStorage 첫 줄에서
   죽는다 — 그 자리를 문서가 스스로 받는다. */
(function(){function mem(){var m={};return{getItem:function(k){return k in m?m[k]:null;},
 setItem:function(k,v){m[k]=String(v);},removeItem:function(k){delete m[k];},clear:function(){m={};},
 key:function(i){return Object.keys(m)[i]||null;},get length(){return Object.keys(m).length;}};}
 ['sessionStorage','localStorage'].forEach(function(n){var ok=false;try{ok=!!window[n];}catch(e){ok=false;}
  if(!ok){try{Object.defineProperty(window,n,{value:mem(),configurable:true,writable:true});}catch(e){}}});})();

/* 2. 설정을 문서 안에 박는다 — 엔진이 이걸 가지러 나가지 않는다. 나갈 길도
   없다(`connect-src 'none'`). */
window.__WSQ_CFG = __WSQ_CFG_BODY__;
/* 이 바이트가 어느 화면을 위해 만들어졌는지. 엔진은 이 값이 아니라
   `location.search` 를 읽는다(하네스 실측) — 서버가 검증해 통과시킨 경로를
   문서가 스스로 말하게 둔다. */
window.__WSQ_SCREEN = __SCREEN_JS__;

/* 3. 전역 둘. `suffixEnable` 은 자산 이름 접미사를 끄고, wpack 블록은 화면 모듈을
   `_wpack_/<화면>.js` 에서 찾게 한다(그 주소는 서버가 그 ref 의 xml 에서 다시
   만들어 낸다). `@cache` 는 매 로드 바뀌는 `?postfix=<ms>` 를 없앤다 — 실측
   334요청 중 284건이 그것 탓에 캐시를 통째로 비껴갔다(약 14MB). */
var CTX = __CTX__, API = __API__;
window.edgesquare = { isRelease:true, global:{appIds:[],preferenceInfo:[]}, frame:{}, controller:{},
                      contextPath:{ resource: CTX, api: API } };
window.WebSquareExternal = {
  contextPath: CTX, baseURI: CTX + "/websquare/", sp5ResourcePath: "_websquare_",
  suffixEnable: false,
  configOverride: { wpack: { "@use":"true", contextRoot:{ "@value": CTX + "/" },
    srcExtension:{"@value":"xml"}, destExtension:{"@value":"js"}, destRoot:{"@value":"_wpack_"} },
    debugMenu:{"@value":"block"}, environment:{ "@cache":"cache" } }
};

/* 4. 번들 → BootLoader 패치 → app. 패치가 번들 뒤에 서는 이유는 `WebSquare`
   전역이 그때 생기기 때문이고, app 이 패치 뒤에 서는 이유는 부팅이 설정을 그
   자리에서 읽기 때문이다. */
function ls(src, cb){var s=document.createElement('script');s.src=src;if(cb)s.onload=function(){cb(s);};document.head.append(s);}
ls(CTX + "/__ENGINE_BUNDLE__", function(){
  var BL = WebSquare.BootLoader;
  BL._dynamicImport = async function(){ return { default: window.__WSQ_CFG }; };
  WebSquare.configPath = API + "/__CONFIG_RUNTIME__";
  WebSquare.configCache["/WebSquare/wpack/contextRoot/@value"] = CTX;
  ls(CTX + "/__APP_JS__");
});
</script>
</body></html>
"""


def _js(s):
    """JS 문자열 리터럴. `<` 까지 이스케이프해 `</script>` 로 못 빠져나가게 한다."""
    return json.dumps(s).replace("<", "\\u003c")


def screen_from_query(snap, query):
    """호스트 문서가 열 화면 경로. 질의 `w2xPath` 하나고, 규칙 밖이면 `_NotFound`.

    엔진은 이 값을 `location.search` 에서 **스스로** 읽는다(하네스 실측 — 그래서
    이 함수의 반환값이 부팅 입력은 아니다). 그래도 서버가 따로 검증하는 이유 둘.
    ① 문서 바이트에 **되비추기** 때문이다 — 검증 없이 되비추면 질의가 이 오리진에서
    도는 스크립트가 된다. ② 없는 화면을 빈 문서로 내면 "안 그려졌다" 가 엔진 탓인지
    경로 탓인지 구별이 안 된다 — 그 구별이 이 판의 라이브 게이트가 재는 것 전부다.

    받는 꼴은 앱이 쓰는 그대로 **doc root 기준 절대경로** 하나뿐이다
    (`/setting/auditLog.xml`). `//`·상대경로·`..` 를 고쳐 주지 않는다 — 고쳐 주면
    한 화면에 URL 이 여럿 생기고 그 다름이 검증을 우회하는 길이 된다(위생 9)."""
    raw = parse_qs(query).get(SCREEN_PARAM, [""])[0]
    if not raw.startswith("/") or raw.startswith("//"):
        raise _NotFound
    sub = codeview.norm_path(raw[1:])             # `..`·NUL·비정규형 → NotFound
    if not sub or codeview._ext(sub) != "xml":
        raise _NotFound
    codeview.check_file(snap, DOC_PREFIX + sub)   # 그 ref 에 있는 화면인가
    return "/" + sub


def host_page(snap, prefix, query):
    """호스트 문서 바이트 — **스냅샷에서 읽지 않고 짓는다**(위 블록 주석의 근거).

    `prefix` 는 이 문서를 낸 URL 접두사(8100 은 `/p/<저장소>/<sha40>`, 사외 `/screen/` 은 표가 든 주소)다. 엔진이
    부를 자산 주소를 전부 여기서 만들므로 **박아 두면 안 된다** — 박으면 저장소·
    sha 가 바뀌어도 같은 자리를 물어 딱 한 ref 에서만 뜨는 문서가 된다."""
    screen = screen_from_query(snap, query)
    body = config_runtime(snap).decode("utf-8", "replace")
    body = body[len(EXPORT_PREFIX):].strip().rstrip(";")
    doc = (HOST_TMPL
           .replace("__VER__", str(HOST_VERSION))
           .replace("__SCREEN_TITLE__", html.escape(screen))
           .replace("__SCREEN_JS__", _js(screen))
           .replace("__CTX__", _js(prefix)).replace("__API__", _js(prefix))
           .replace("__ENGINE_BUNDLE__", ENGINE_BUNDLE)
           .replace("__CONFIG_RUNTIME__", CONFIG_RUNTIME)
           .replace("__APP_JS__", APP_JS)
           .replace("__WSQ_CFG_BODY__", body))    # **맨 마지막이다**
    return doc.encode("utf-8")


# ── Task 15: wpack 은 늘 재생성한다 ─────────────────────────────────────
#
# 커밋본(`_wpack_/<화면>.js`)을 **믿지 않는다**. 628쌍 중 15개가 stale 이고, 헤더의
# sha 는 정규화된 형태의 것이라 신선도 판정에 못 쓴다(14/14 표본이 원본 sha 와
# 불일치). `.gitattributes` 의 `merge=ours` 탓에 머지 뒤 stale 이 오히려 정상
# 상태다 — 낡은 화면을 진짜인 척 보이는 것이 여기서 막는 실패 그 자체다.
#
# 변환기는 EdgeSquare 저장소 안에 있어 스냅샷에 그대로 들어온다(실측: 그 ref 의
# `.files` 에도 오른다) — 그 ref 의 변환기가 그 ref 의 xml 과 짝이 맞는다.
CONVERTER = "tools/wpack/xml2wpack_fallback.py"
WPACK_DIR = "_wpack_"      # 커밋본이 사는 자리. 이 아래 요청을 가로채 재생성한다
# 실측(2026-09-07): 실 저장소에서 가장 큰 화면 xml(`policy/gather.xml` 585,353 B)이
# 0.04초, 파싱이 깨져 트레이스백까지 찍는 경우도 0.08초다. 10초는 그 125배이고,
# 동시에 **멈춘 변환기가 핸들러 스레드를 무는 시간의 상한**이다 — 화면 한 장이
# 112요청을 몰아치는 자리라 `gitlog.GIT_TIMEOUT_SEC`(60초)은 너무 길다.
CONVERT_TIMEOUT_SEC = 10


def _log(msg):
    """저널에 남기는 한 줄. **밖(클라이언트)에는 아무것도 안 말한다** — 404 본문은
    비어 있고 `log_message` 는 꺼져 있다(경로 존재 여부가 곧 정보다)."""
    print("[preview] " + msg, file=sys.stderr, flush=True)


def _run_converter(conv, src, amd):
    """변환기를 **서브프로세스로** 돌리고 stdout 바이트를 준다. 실패는 `_NotFound`.

    **import 하지 않는 것이 이 함수의 존재 이유다.** 변환기는 임의 ref 의 저장소
    코드고, 이 프로세스는 머지 큐·이슈 트래커까지 함께 지는 장수 프로세스다 —
    import 하면 그 코드가 콘솔 안에서 돌고, 게다가 `sys.modules` 는 파일 경로가
    아니라 **모듈 이름**으로 잡혀 두 ref 가 조용히 먼저 실린 하나를 같이 쓴다.

    stderr 는 잡아서 저널에만 남긴다 — 실 변환기의 트레이스백엔 절대경로가 실린다
    (실측 2026-09-07: `inquiry/retrieve_index.xml` 이 지금도 `ExpatError: mismatched
    tag` 로 rc 1 + 트레이스백이다)."""
    try:
        p = subprocess.run([sys.executable, conv, src, amd],
                           capture_output=True, timeout=CONVERT_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        _log(f"변환기가 {CONVERT_TIMEOUT_SEC}초 안에 안 끝났다: {src}")
        raise _NotFound
    except OSError as e:
        _log(f"변환기를 못 띄웠다({e.__class__.__name__}): {conv}")
        raise _NotFound
    if p.returncode != 0 or not p.stdout:
        tail = p.stderr.decode("utf-8", "replace").strip().splitlines()
        _log(f"변환 실패(rc={p.returncode}) {src}: "
             + (tail[-1] if tail else "출력이 비었다"))
        raise _NotFound
    return p.stdout


def _write_cache(path, body):
    """캐시를 **원자적으로** 쓴다 — 반쯤 쓰인 모듈을 다음 요청이 캐시로 읽으면
    화면이 오류 없이 조용히 죽는다(`codecache` 의 `.tmp` → rename 과 같은 계약).
    쓰기 실패는 삼킨다: 캐시는 최적화일 뿐이라 못 써도 응답은 나가야 한다."""
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "wb") as f:
            f.write(body)
        os.replace(tmp, path)
    except OSError as e:
        _log(f"캐시 쓰기 실패(응답은 그대로 나간다): {path} — {e}")
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _wpack_screen(rel):
    """`<doc root>/_wpack_/a/b.js` → 화면 경로 `a/b.xml`. 아니면 None.

    `rel` 은 이미 `norm_path` 와 doc root 매핑을 지난 값이라 `..` 가 낄 자리가 없다."""
    sub = rel[len(DOC_PREFIX):]
    pre = WPACK_DIR + "/"
    if not sub.startswith(pre) or not sub.endswith(".js"):
        return None
    return sub[len(pre):-3] + ".xml"


def wpack_module(snap, screen_path):
    """그 ref 의 `.xml` 에서 wpack 모듈을 **다시 만들어** 바이트로 준다.

    커밋본은 읽지 않는다(위 블록 주석의 stale 근거). 변환기가 그 ref 에 없거나
    변환이 실패하면 **미리보기를 접는다** — 커밋본으로 조용히 떨어지지 않는다.

    경로는 **doc root 아래 `.xml` 하나뿐**이다. 서브프로세스에 경로를 넘기는
    갈래라 봉쇄가 한 겹 더 중요하다: 정규화 → doc root 매핑 → `.files` 멤버십 →
    realpath 를 다 지난 경로만 변환기에 준다(`resolve` 와 같은 순서다).

    생성물은 **스냅샷 밖**(`config.CODE_PREVIEW_ROOT/<저장소>/<sha>/…`)에 캐시한다.
    스냅샷은 `git archive` 산출물이라 한 번 오염되면 그 sha 의 트리가 더는 그 sha 가
    아니다. 키가 스냅샷과 같아서 `codecache.evict` 가 함께 지운다."""
    sub = codeview.norm_path(screen_path)     # `..`·절대·NUL·비정규형 → NotFound
    if not sub or codeview._ext(sub) != "xml":
        raise _NotFound
    rel = DOC_PREFIX + sub                    # 봉쇄는 검사가 아니라 **매핑**이다
    cache = os.path.join(config.CODE_PREVIEW_ROOT, snap.repo_key, snap.sha,
                         sub[:-4] + ".js")
    try:
        with open(cache, "rb") as f:
            return f.read()                   # 화면 한 장이 112요청이다 — 두 번 안 돈다
    except OSError:
        pass
    codeview.check_file(snap, rel)            # 그 ref 에 있는 화면인가 → NotFound
    src = _confined_full(snap, rel)           # 심링크 탈출 차단
    if not os.path.isfile(src):
        raise _NotFound
    conv = codeview._snap_file(snap, CONVERTER)   # 변환기도 그 ref 것 + realpath 봉쇄
    if conv is None:
        _log(f"변환기가 그 ref 에 없다({CONVERTER}) — 접는다: "
             f"{snap.repo_key}/{snap.sha[:12]} {sub}")
        raise _NotFound
    out = _run_converter(conv, src, "/" + sub)    # amd 표기는 커밋본과 같은 꼴
    _write_cache(cache, out)
    return out


def split_path(path, head):
    """`/<head>/<repo>/<sha>/<sub>` → `(repo, sha, sub)`(마디마다 한 번 푼다). 꼴이 아니면 `_NotFound`.
    8100 의 `/p/` 와 콘솔의 사외 `/screen/` 이 같이 쓴다 — 쪼개는 규칙이 두 벌로 갈리지 않게."""
    if not path.startswith("/"):
        raise _NotFound
    parts = [unquote(p) for p in path[1:].split("/")]
    if len(parts) < 3 or parts[0] != head:
        raise _NotFound
    return parts[1], parts[2], "/".join(parts[3:])


def resolve(repo, sha, sub, query, ctx):
    """(바이트, content-type). 규칙 밖이면 `_NotFound` — 디스크도 안 만진다.

    `ctx` 는 이 문서를 낸 URL 접두사(호스트 문서의 CTX·API)다 — 8100 은 `/p/<repo>/<sha>`, 콘솔의 사외
    `/screen/` 은 `<접두>/~<표>/screen/<repo>/<sha>`(이슈 #20059 판 1, 설계서 4.5). sha 고정·doc root 한정은
    부르는 쪽과 무관하게 여기서 그대로 선다."""
    # 형식 검사가 먼저다 — 여기서 떨어지면 디스크 접근 0회.
    spec = config.merge_repo(repo)        # git 갈래가 `spec["path"]` 를 쓴다
    if spec is None or not SHA_RE.match(sha):
        raise _NotFound
    snap = codecache.load(repo, sha)      # 완성된 스냅샷 또는 None(안 만든다)
    if snap is None:
        raise _NotFound
    rel = codeview.norm_path(sub)         # `..`·절대·NUL·비정규형 → NotFound
    if not rel:
        raise _NotFound                   # 파일을 안 가리키는 요청 — 디렉터리도 안 연다
    # **doc root 봉쇄는 검사가 아니라 매핑이다.** URL 은 언제나 doc root 아래로만
    # 번역되므로 리포 루트 기준 경로를 표현할 방법이 아예 없다. 이 한 줄을
    # 지우면 `config/<고객사>` 의 크리덴셜이 그대로 열린다(실측 11개 파일).
    rel = DOC_PREFIX + rel
    ctype = codeview.PREVIEW_TYPES.get(codeview._ext(rel))
    if ctype is None:
        raise _NotFound                   # 표에 없는 타입은 안 낸다(fail-closed)
    # ── 만들어 내는 둘. 저장소에 **없는** 파일이라 `.files` 검사를 못 지난다.
    # 비교 대상은 정규화·doc root 매핑을 다 지난 뒤의 `rel` 이고 오른쪽은 상수라,
    # 사용자 입력이 낄 자리가 없다 — 봉쇄를 도는 갈래가 아니다.
    if rel == DOC_PREFIX + HOST_PAGE:
        # CTX·API 는 **이 요청이 온 접두사**(`ctx`)에서 나온다 — 8100 은 `/p/<repo>/<sha>`, 사외
        # `/screen/` 은 표가 든 주소(console). 부르는 쪽이 `repo`·`sha` 로 짓는데, 이 둘은 위
        # `merge_repo` 를 지난 등록된 키(별칭이 없다)와 `SHA_RE` 를 지난 40자 hex 다 — 둘 다 자유 입력이 아니다.
        return host_page(snap, ctx, query), ctype
    if rel == DOC_PREFIX + CONFIG_RUNTIME:
        return config_runtime(snap), ctype
    # ── 커밋본을 **안 낸다**. `_wpack_/…js` 는 늘 그 ref 의 xml 에서 다시
    # 만든다(위 `wpack_module` 주석의 stale 근거). 실패는 404 로 접힌다 —
    # 아래 `.files`·git 갈래로 흘러가면 그게 곧 커밋본을 내는 길이다.
    screen = _wpack_screen(rel)
    if screen is not None:
        return wpack_module(snap, screen), ctype
    codeview.check_file(snap, rel)        # 그 sha 의 `.files` 안에 있나 → NotFound
    try:
        body = _read_confined(snap, rel)  # realpath 봉쇄 포함(심링크 탈출 차단)
    except OSError:
        # 제외 확장자(래스터 이미지·웹폰트)는 스냅샷 트리에 없다 — `.files` 엔 있다.
        # **봉쇄 검사를 다 지난 뒤에만 온다**: repo·sha·정규화·doc root 매핑·타입
        # 표·`.files` 를 통과한 `rel` 만 git 에 묻는다. 이 순서를 뒤집으면 doc root
        # 밖의 제외 확장자(고객사 자산)가 "파일이 없다" 는 이유만으로 그대로 나간다.
        body = codeview.read_blob(spec, snap, sha, rel)
    # 저장소 HTML 은 **한 바이트도 안 고친다.** 엔진 자리를 몰래 갈아 끼우면
    # "본 것이 저장소에 있는 것" 이라는 계약이 깨지고, 그렇게 고쳐 봐야 앱 셸은
    # 백엔드가 없어 어차피 안 뜬다 — 엔진을 띄우는 자리는 호스트 문서 하나다.
    return body, ctype


class Server(tlsserve.Server):
    # `socketserver` 기본 5 는 얇다 — 화면 한 장이 112요청을 몰아치고(실측
    # 16.4MB/112요청), 브라우저가 호스트당 6커넥션을 묶어 준 덕에 버텼을 뿐이다.
    # listen(2) 백로그라 비용은 커널 큐뿐이다.
    request_queue_size = 64


class Handler(BaseHTTPRequestHandler):
    """`/p/<repo>/<sha>/<doc root 아래 경로>` 하나만 낸다. GET 전용."""

    def do_GET(self):
        u = urlparse(self.path)
        try:
            if self._door_refused(u.path):
                return
            body, ctype = self._resolve(u.path, u.query)
        except (_NotFound, codeview.NotFound, ValueError):
            # `codeview.norm_path` 는 None 을 안 낸다 — `..`·절대경로·NUL 에
            # **NotFound 를 던진다**(codeview.py:541). 안 잡으면 예외가 핸들러를
            # 뚫고 나가 경로 봉쇄 갈래가 한 번도 안 돈다.
            self.send_error(404)
            return
        except Exception:
            # 아래 catch-all 이 없으면 예상 못 한 예외가 **응답 없이 연결을 끊는다**
            # (`socketserver` 가 traceback 만 찍고 닫는다) — 브라우저엔 네트워크
            # 오류로 보이고, 그물은 "200 이 아니다" 로 그걸 통과시킨다.
            self.send_error(500)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        for k, v in HEADERS:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _door_refused(self, path):
        """직접 주소의 문 — `/p/` 아래를 등록하지 않은 기기가 부르면 짧은 글로 답하고 True. 토큰 파일의 값을 실은 머리를 먼저 보는 까닭은 명령이 DB 가
        잠겨도 지나야 해서다. 확인할 수 없으면 열지 않고 503 이다."""
        # `split_path` 가 첫 마디를 한 번 풀어 견주므로 여기서도 풀어 잰다 — `/%70/…` 가 쿠키 없이 지나지 않게
        if not (devdoor.can_stand() and path.startswith("/") and unquote(path[1:].split("/", 1)[0]) == "p"):
            return False
        try:
            if devdoor.file_token_ok(self.headers) or not devdoor.active():
                return False
            if devdoor.carries(self.headers):
                conn = auth.light_connect()         # `who` 가 확정까지 하니 이 물음만의 짧은 연결을 쓴다
                try:
                    if devdoor.who(conn, self.headers) is not None:
                        return False
                finally:
                    conn.close()
            code, msg = 401, "등록하지 않은 기기다"
        except (devdoor.DoorUnknown, sqlite3.Error, OSError):
            code, msg = 503, "등록한 기기인지 확인하지 못했습니다. 잠시 뒤 다시 열어 주세요."
        body = msg.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Watchdog-Door", "1")
        self.send_header("Content-Length", str(len(body)))
        with contextlib.suppress(OSError):      # 받는 쪽이 먼저 끊은 것이다 — 부른 쪽이 500 을 덧쓰지 않게
            self.end_headers()
            self.wfile.write(body)
        return True

    def _resolve(self, path, query=""):
        """(바이트, content-type). `/p/<repo>/<sha>/<sub>` 를 풀어 `resolve` 에 넘긴다 — 규칙 밖이면 `_NotFound`.

        빈 칸을 버리지 않고 쪼갠다(`if p` 로 거르지 않는다) — `a//b` 를 조용히
        `a/b` 로 고쳐 주면 같은 파일에 URL 이 여럿 생기고, 그 다름이 검증을
        우회하는 길이 된다(`codeview.norm_path` 의 위생 9 와 같은 계약)."""
        repo, sha, sub = split_path(path, "p")
        return resolve(repo, sha, sub, query, ctx=f"/p/{repo}/{sha}")

    def log_message(self, *a):
        # 화면 한 장이 112줄을 남긴다 — 콘솔 프로세스의 저널을 미리보기가 덮는다.
        pass


def _serve_guard(srv):
    """`serve_forever` 를 감싸 **죽으면 말은 남긴다**.

    데몬 스레드는 죽어도 프로세스를 안 세우니, 감싸지 않으면 미리보기만 멎은
    상태가 밖에서 안 보인다 — 기동 실패는 저널에 남는데 실행 중 실패만 조용히
    사라지면 비대칭이다(리뷰 I-8). 삼키는 것이 아니라 **적고** 끝낸다: 여기서
    다시 던져 봐야 받을 사람이 없다(스레드 밖엔 아무도 없다)."""
    try:
        srv.serve_forever(poll_interval=0.05)
    except Exception as e:  # noqa: BLE001 — 스레드의 마지막 줄이다
        _log(f"serve_forever 중단({e.__class__.__name__}): {e}")


def serve_in_thread(port=config.PREVIEW_PORT, host=HOST, ssl_ctx=None, redirect=""):
    """미리보기 서버를 데몬 스레드에서 돌리고 서버 객체를 준다.

    포트를 인자로 받는 이유는 **테스트가 진짜 8100 을 잡으면 안 되기** 때문이다 —
    고정 포트를 잡는 순간 기계의 밖에서 보이는 상태가 바뀌고 병렬 실행끼리 부딪힌다.
    운영 기본값은 시그니처 기본값 하나뿐이다.

    **바인드 실패는 그대로 올린다**(`OSError`) — 여기서 삼키면 부르는 쪽이 서버
    객체가 없다는 걸 못 알아채고, 미리보기가 없다는 사실이 아무 데도 안 남는다.
    부르는 쪽(`console.start_preview`)이 그걸 받아 저널에 적고 계속 간다.

    `ssl_ctx` 를 주면 TLS 로 낸다(이슈 #732) — 운영은 `console.main` 이 관제소와
    같은 컨텍스트를 넘긴다. None 이면 평문(테스트). `redirect` 는 평문 요청의 308 이 갈
    origin 이고, 비면 묶인 주소다."""
    srv = Server((host, port), Handler, ssl_ctx=ssl_ctx, redirect=redirect)
    threading.Thread(target=_serve_guard, args=(srv,), daemon=True).start()
    return srv
