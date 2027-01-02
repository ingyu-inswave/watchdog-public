"""콘솔 화면의 공통 껍데기 — 디자인 토큰·레이아웃·부품. 표준 라이브러리만 쓴다.

이 모듈은 **문자열을 만드는 순수 함수**만 담는다. I/O·subprocess·상태 판정은
console.py 몫이다. 그래야 화면 회귀를 테스트가 붙들 수 있다.

왜 파일을 나눴나: console.py 가 라우팅·ssh·토큰 검증까지 쥔 상태에서 화면까지
인라인 style 로 들고 있어, 화면 한 곳을 고치면 5개 화면이 서로 어긋났다. 토큰과
부품을 여기 모아 **한 번 고치면 다섯 화면이 같이 움직이게** 한다.

폰이 1차 사용처다(WireGuard 안에서만 열린다). 그래서:
- 외부 CDN·외부 웹폰트를 쓰지 않는다. VPN 안에서 인터넷이 없을 수 있고,
  장애 대응 화면이 외부 자원 로딩에 걸려 늦게 뜨면 그 자체가 사고다.
  아이콘은 EdgeSquare 표준(Material Symbols Rounded, `.msr`+ligature, 임의
  이모지 금지)을 따르되 **self-host**(/assets/msr.woff2, 콘솔이 직접 서빙)라
  이 원칙과 충돌하지 않는다(2026-08-14 아이콘 판).
- 탭 타깃은 44px 이상으로 잡는다.
- 상태는 색으로만 말하지 않는다 — 색맹·야간 화면·흑백 캡처에서도 읽히게 항상
  글자를 함께 낸다.
"""
import datetime as _dt
import hashlib
import html
import json
import math
import os
import re
import socket
import sys
import threading
import urllib.parse
from collections import namedtuple

import changes
import config
import keytable
import scope as _scope  # 보는 저장소 낱말(이슈 #20179 판 4) — config 만 싣는다
import secretary_ledger  # 조수 이름(이슈 #20111 판 3) — 표준 라이브러리만 싣는다(secretary 는 이 모듈을 싣는다)
import teamapi
import view  # 보기 설정 뿌리 값(이슈 #20317) — 표준 라이브러리만 싣는다(view 는 ui 를 부를 때만 싣는다)

# 셸 스크립트·스타일 본문의 자리(이슈 #735·#738) — JS 블록은 `web/<이름>.js`, 공통 CSS 는
# `web/shell.css` 에 살고 여기서는 파이썬 이름만 잇는다(`X_JS = _web("x.js")`). 이름을 남기는 이유는 두
# 가지다. 등록 코드(`SHELL_JS_PARTS` 와 `_register_asset`)가 이름으로 묶여 있고,
# 테스트 수십 곳이 `ui.X_JS` 로 본문을 잰다.
#
# **import 때 한 번 읽는다** — 요청마다 디스크를 읽지 않으므로 화면 함수가 순수
# 함수라는 머리말의 약속은 그대로다. 대신 파일이 하나라도 없으면 import 가 죽고,
# 상주 콘솔은 Restart=always 재시작 루프에 빠진다. 그래서 `bin/deploy-console` 이
# `web/` 을 함께 옮기고 드리프트도 잰다(tests/test_web_assets.py 가 대조한다).
_WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


def _web(name):
    """`web/<name>` 한 파일의 본문 — **바이트 그대로** 돌려준다.

    `newline=""` 이 요점이다. 기본값(universal newlines)은 CR 을 LF 로 바꿔 읽어,
    누가 CRLF 로 저장한 날 파일과 서빙 본문이 조용히 갈린다. 내용 해시
    (`_register_asset`)는 여기서 읽은 글자에서 나온다."""
    with open(os.path.join(_WEB_DIR, name), encoding="utf-8", newline="") as f:
        return f.read()


# 만들어진 `BasedJS` 전부 — 그물(`tests/test_base_path.py`)이 접두 쪽 글자를 한꺼번에 훑는 목록이다.
BASED_REGISTRY = []


class BasedJS(str):
    """인라인 `<script>` 로 싣는 스크립트 — 문자열 값은 **개인 모드 글자 그대로**(경로 접두 없는 원문)이고, f-string 에
    끼우면(`f"<script>{JS}</script>"`) 그때 `config.base_path()` 가 비지 않은 경우에만 `edits` 의 (원문 조각, 새 조각)을
    적용한다. 새 조각의 `@B@` 는 접두의 JSON 리터럴(`"/watchdog"`)로 바뀐다 — 서버가 접두를 스크립트 글자에 풀어 넣는다.

    접두가 비면(개인 모드) 원문 그대로 나가므로 모드 도입 전 응답과 바이트가 같다(스크립트에 `WD_BASE` 참조도 없다).
    `edits` 의 원문 조각은 글에 **정확히 한 번** 있어야 한다(없거나 둘이면 ValueError — 원문을 고치고 이 표를 안 고친 날을 잡는다).
    외부 자산(`/assets/…`)으로 나가는 스크립트는 이것이 아니라 `window.WD_BASE` 를 읽는다 — 자산은 내용주소라 요청마다 못 바꾼다.
    조각을 이어 붙이는 `+` 와 `%` 는 원문으로 되돌아가니 인라인에 싣는 자리는 f-string 으로만 끼운다."""

    def __new__(cls, text, edits=()):
        self = super().__new__(cls, text)
        self.edits = tuple(edits)
        BASED_REGISTRY.append(self)
        return self

    def based(self, base=None):
        base = config.base_path() if base is None else base
        text = str(self)
        if not base:
            return text
        lit = json.dumps(base)
        for old, new in self.edits:
            if text.count(old) != 1:
                raise ValueError(f"BasedJS: 원문 조각이 {text.count(old)}번 나온다(한 번이어야 한다): {old[:60]!r}")
            text = text.replace(old, new.replace("@B@", lit))
        return text

    def __format__(self, spec):
        return format(self.based(), spec)


# 인라인으로 싣는 `web/*.js` 의 접두 조각(원문 조각 → 접두를 품은 조각). 원문은 개인 모드 글자 그대로다.
_WEB_BASE_EDITS = {
    "sessions.js": (
        ("  window._sl = 1;", "  window._sl = 1;\n  var WDB = @B@;"),
        ("return '/sessions?' + qs.join('&')", "return WDB + '/sessions?' + qs.join('&')"),
        ("fetch('/sessions/steps?s='", "fetch(WDB + '/sessions/steps?s='"),
        ("root.dataset.list || '/sessions/list'", "root.dataset.list || WDB + '/sessions/list'"),
    ),
    "flow.js": (
        ("  window._wf = 1;", "  window._wf = 1;\n  var WDB = @B@;"),
        ("fetch('/issues/' + encodeURIComponent(id) + '/panel'", "fetch(WDB + '/issues/' + encodeURIComponent(id) + '/panel'"),
        ("<a data-wf-pri href=\"/issues/' + esc(id)", "<a data-wf-pri href=\"' + WDB + '/issues/' + esc(id)"),
        ("frag('/issues/flow' + fq(q))", "frag(WDB + '/issues/flow' + fq(q))"),
        ("var IK = 'wd.itab',", "var IK = 'wd.itab' + WDB,"),
        ("  var SF_K = 'wd.sfold';", "  var SF_K = 'wd.sfold' + WDB;"),  # 묶음 접이 기억(이슈 #20361)
        ("  var WC_K = 'wd.wcol';", "  var WC_K = 'wd.wcol' + WDB;"),   # 짜임 「세 열」의 고른 탭(이슈 #20762)
    ),
    "issueload.js": (
        ("var WDB = '';", "var WDB = @B@;"),
        ("fetch('/issues/load'", "fetch(WDB + '/issues/load'"),
    ),
    "outpulse.js": (
        ("var WDB = '';", "var WDB = @B@;"),
        ("fetch('/issues/pulse'", "fetch(WDB + '/issues/pulse'"),
    ),
    "sessionchat.js": (
        ("return '/issues/' + iid + '/sessionchat';", "return @B@ + '/issues/' + iid + '/sessionchat';"),
        ("indexedDB.open('watchdog-talk', 1)", "indexedDB.open('watchdog-talk' + @B@, 1)"),      # 초안 저장소는 관제소마다(이슈 #20652)
    ),
    "annot.js": (
        ("s=u.searchParams.get('b');\n        return s?'/git/'+u.pathname.split('/')[2]+'/'+s:'';",
         "s=u.searchParams.get('b'),WDB=@B@,\n            pn=WDB&&u.pathname.indexOf(WDB+'/')===0?u.pathname.slice(WDB.length):u.pathname;\n"
         "        return s?WDB+'/git/'+pn.split('/')[2]+'/'+s:'';"),
    ),
    "tray.js": (
        ("  if(!host)return;", "  if(!host)return;\n  var WDB=@B@;"),
        ("function trayPath(){var m=", "function trayPath(){var pn=location.pathname;if(WDB&&pn.indexOf(WDB+'/')===0)pn=pn.slice(WDB.length);var m="),
        ("blob\\/(.+)$/.exec(location.pathname);", "blob\\/(.+)$/.exec(pn);"),
        ("return '/code/'+encodeURIComponent(it.repo)", "return WDB+'/code/'+encodeURIComponent(it.repo)"),
    ),
}


def _web_based(name):
    """인라인 스크립트 `web/<이름>` — `BasedJS`(원문은 개인 모드 글자 그대로, 접두는 싣는 때 풀어 넣는다)."""
    return BasedJS(_web(name), _WEB_BASE_EDITS[name])


# 폰에서 밤에 여는 화면이라 다크를 1급으로 둔다. 뿌리 `data-scheme`(테마가 정하고, 「기본」은 OS 질의 — `view.boot_script`)로 따라간다.
CSS = _web("shell.css")
# 조수(이슈 #20111 판 3) — 머리 단추 표지와 대화 고르기. 어느 화면에서나 열리므로 셸 CSS 자산에 shell.css 뒤로 붙는다(`SHELL_CSS`).
SECRETARY_CSS = _web("secretary.css")
# 조수 창(이슈 #20243 판 2) — 데스크톱 오른쪽 패널·창 머리. 어느 화면에서나 열리므로 조수 CSS 뒤로 붙는다.
SECWIN_CSS = _web("secwin.css")
HERASK_CSS = _web("herask.css")         # 여기서 묻기(이슈 #20628) — 읽는 화면만 싣는 따로 자산(`herask_tags`)
HERASK_FLOAT_CSS = _web("herask_float.css")     # 그 리포트 열람 몫 — 섀도 뿌리에만 들어간다(`ask_float`)
ISSUEWIN_CSS = _web("issuewin.css")     # 이슈 창(이슈 #20445) — 셸 CSS 에 안 넣는 따로 자산(`ISSUEWIN_CSS_URL`)
SECRETGATE_CSS = _web("secretgate.css")     # 비밀값으로 보여 막힌 사람이 보는 알림(이슈 #20765) — 어느 화면에서나 뜬다
SHELL_CSS = CSS + "\n" + SECRETARY_CSS + "\n" + SECWIN_CSS + "\n" + SECRETGATE_CSS

# 전역 제출 가드 — 같은 폼 연타가 이슈를 두 번 만들던 실사용 결함(2026-08-14)의
# 1차 방어선(최종선은 issues.handle_create 의 같은 제목 10초 가드). 동기로
# disabled 를 걸면 name 있는 submitter(회의록 mode 버튼)의 값이 폼 데이터에서
# 빠지므로 **setTimeout 0** 으로 제출이 시작된 뒤에 잠근다. bfcache 로 돌아오면
# (pageshow) 다시 푼다 — 안 풀면 뒤로가기로 온 화면의 버튼이 죽어 있다.
SUBMIT_GUARD_JS = _web("submit_guard.js")
# 가드 JS 의 세 가지 함정(리뷰 2026-08-14 Important 1·2 — 이 줄들을 지우면 재발):
# - `defaultPrevented` 확인 — confirm() 취소(onsubmit return false)도 submit
#   이벤트는 버블된다. 안 거르면 내비게이션 없이 잠겨 pageshow 도 안 와서
#   파괴적 폼 5곳(일정·이슈·세션·회의록·발송)의 버튼이 영구 사망한다.
# - `if(b.disabled)return` + data-guard 표식 — 서버가 의도로 disabled 로 그린
#   버튼(relay 도는 트랙의 시작 버튼)을 pageshow 가 풀면 안 된다. pageshow 는
#   **모든** 로드에서 발화하므로(persisted 아님) 가드가 잠근 것만 푼다.
# - setTimeout 0 — 동기 disable 은 name 있는 submitter(회의록 mode)의 값을
#   폼 데이터에서 떨어뜨린다.

# 토스트를 실은 ?added= 는 한 번 쓰고 URL 에서 지운다 — 남기면 새로고침마다
# 토스트가 재출현해 "방금 또 담겼다"로 오독된다(리뷰 Minor).
# 툴팁 롱프레스(이슈 #68 6항) — 마우스는 CSS :hover 가 처리하고, 여기는 **터치**
# 전용이다. 핵심은 마지막 핸들러다: 롱프레스로 설명을 본 손가락이 떼어질 때
# 브라우저는 그대로 click 을 쏜다. 그걸 안 삼키면 '삭제' 버튼의 설명을 읽으려던
# 동작이 삭제 실행이 된다 — capture 단계에서 한 번만 먹는다.
TIP_JS = _web("tip.js")


TOAST_URL_JS = _web("toast_url.js")

# 최근 화면 칩(이슈 #240 E3-6, #130 6항) — 폰 메뉴가 하단 탭·드로어뿐이라
# "방금 보던 화면" 으로 되돌아갈 길이 없었다. 서버 코드 0줄: 방문 경로 스택을
# localStorage 에 두고(최대 8), 현재 경로를 뺀 최근 2개를 머리 돋보기 옆에
# 칩으로 세운다. 저장소가 없거나 깨져 있으면(사생활 모드·차단·손상 JSON)
# 조용히 아무것도 안 그린다 — 내비 부품이 스크립트 오류로 화면을 깨면 안 된다.
# TOAST_URL_JS 뒤에 온다: ?added= 가 지워진 URL 을 기록해야 되돌아갔을 때
# 토스트가 다시 안 뜬다.
#
# 칩 이름은 `.top` 의 `data-recent` 가 있으면 그것을, 없으면 <h1> 을 쓴다(이슈 #390
# 보정 2). h1 만 보면 **한 화면의 여러 상태가 전부 같은 이름**이 된다 — /code 는
# h1 이 고정 문자열 "코드" 라 `?q=get&w=1` 과 `?q=public` 이 둘 다 "코드" 칩으로
# 섰다(라이브 실측). 이름은 화면이 스스로 댄다(`ui.page(recent=...)`) — 안 대면
# 종전대로 h1 로 떨어져 나머지 화면은 한 줄도 안 바뀐다.
RECENT_JS = _web("recent.js")

# FAB 의 맨위로 액션(이슈 #143) — 열림/닫힘·다른 액션(링크 이동)은 JS 가 필요
# 없고, 여기는 맨위로 하나만 맡는다. 기반은 href="#"(JS 죽어도 네이티브로 맨위
# 점프) 이고, JS 가 살아 있으면 preventDefault 로 URL 의 '#' 잔류를 막고 smooth
# 스크롤 + 다이얼 닫기(체크 해제)를 얹는다 — 링크 액션들은 페이지 전환으로
# 저절로 닫히지만 맨위로는 같은 화면에 남아서 닫아 줘야 한다.
FAB_JS = _web("fab.js")
FABLOAD_JS = _web("fabload.js")      # ＋ 둘레의 타워 부하(이슈 #20679) — fab.js 바로 뒤에 싣는다
LOADSTRIP_JS = _web("loadstrip.js")  # 폰 맨 위·맨 아래의 부하 띠(이슈 #20769) — fabload.js 바로 뒤에 싣는다
# 뜬 것이 쌓는 기록 한 칸 `window.wdBack`(이슈 #20682) — 폰의 뒤로 한 번이 맨 위 창만 닫는다. 창을 띄우는 화면 스크립트는 누를 때 읽는다
BACKLAYER_JS = _web("backlayer.js")
# 비밀값으로 보여 막힌 사람이 보는 알림과 되보내기(이슈 #20765, `window.wdSecret`) — `fetch` 를 감싸므로 셸 번들 앞쪽에 둔다. 번들이 없는 셸 문서
# (`desk.render_shell`)와 폰 「공유」(`SHARE_JS_URL`)는 따로 싣는다.
SECRETGATE_JS = _web("secretgate.js")
CALLAPP_JS = _web("callapp.js")          # 관제소 앱과 말하는 다리 `window.WDCallApp`(이슈 #20871) — `CALLAUDIO_JS` 앞에 이어 붙는다
CALLAUDIO_JS = _web("callaudio.js")      # 통화의 마이크와 소리(이슈 #20871) — `CALL_JS` 앞에 이어 붙는다
CALLWAIT_JS = _web("callwait.js")        # 맡긴 일을 기다리는 동안의 낱말과 대기음의 때(이슈 #20871) — 같은 자산의 맨 앞이다. 통화 줄과 띠가 함께 읽는다
CALL_JS = _web("call.js")                # 통화를 쥐는 맨 위 문서 `window.wdCall`(이슈 #20871) — `call_tag()` 가 싣는다
CALLBAR_JS = _web("callbar.js")          # 통화 띠와 상태 칸(이슈 #20871) — `CALL_JS` 뒤에 이어 붙는다
CALLBAR_CSS = _web("callbar.css")
CALLDIAL_JS = _web("calldial.js")        # 아이디어 통화를 거는 자리와 묻는 작은 창(이슈 #20896) — `CALLBAR_JS` 뒤에 이어 붙는다
APPBRIDGE_JS = _web("appbridge.js")      # 관제소 앱(WebView)이 심는 `wdNative` 가 있을 때만 서는 다리(이슈 #20594) — 앱이 아니면 아무것도 안 만든다
LAYERKEYS_JS = _web("layerkeys.js")

# 패널 스크립트(spec §3) — `chrome=0` 로 그려진 화면에만 실린다(KEYS_JS 의 조건부 적재와
# 같은 꼴). 같은 오리진 링크 클릭과 폼 제출에 chrome=0 을 잇는다: GET 폼은 hidden 필드
# (브라우저가 action 의 쿼리를 버린다), POST 폼은 action 의 쿼리(본문은 그대로, 라우팅은
# 경로만 본다 — 오류 화면도 chrome 없이 나온다). 잔여 경로(고정 경로로 302 하는 핸들러)는
# 옛 셸의 `devshell.SHELL_JS`(#748 에서 걷음)가 load 마다 다시 싣던 자리다. 새 탭·수정키·
# 가운데 버튼·외부 링크는 안 건드린다.
PANEL_JS = _web("panel.js")

# 비동기 카드 로더 — data-frag 자리를 fragment 응답으로 바꾼다. 페이지 골격을
# 즉시 그리기 위한 장치라(gcal·gmail 동기 대기 6.8~10.3초 실측, 2026-08-14)
# 실패는 카드 자리에서 실패로 보여야 한다 — 조용히 '불러오는 중'으로 남으면
# 그게 곧 조용한 실패다.
#
# SWR 재조회: 서버가 만료 캐시를 즉시 내면(카드 루트 data-refetch, cache.cached)
# backoff 간격(4/8/16/32초, 상한 4회 = 창 ~60초)으로 그 fragment 를 다시 받아
# 새 값이 오면 바꿔 낀다. 상한이 없으면 IMAP 다운 시 무한 폴링이고, 창이
# 16초면 이 판의 동기 자체인 꼬리 지연(TIMEOUT 20초)을 못 덮는다(리뷰 I-3).
# 상한 도달 후에도 마커가 남아 있으면 '갱신 중…' 라벨을 실토로 바꾼다 —
# 아무것도 안 도는데 갱신 중이라 말하는 건 조용한 실패다.
# outerHTML 대신 template+replaceWith 를 쓰는 이유: 재조회를 걸려면 새로 꽂힌
# 노드의 참조가 필요한데 outerHTML 대입은 참조를 남기지 않는다.
# catch 의 n 가드(리뷰 I-2): 재조회 실패가 멀쩡히 떠 있는 스테일 카드를 에러
# alert 로 덮으면 안 된다 — 초기 로드(n==0) 실패만 실패 카드가 맞다.
FRAG_JS = _web("frag.js")

# 코드 탐색 즉시 검색(이슈 #341) — 입력마다 150ms 뒤 `/hits` 조각을 받아 `#hits`
# 를 통째로 바꿔 낀다. **요청 순번**: 느린 옛 응답이 새 결과를 덮는 역전을
# 막는다(seq 가 최신이 아니면 버린다). 서버가 `data-refetch` 를 달아 보내면
# (스냅샷 준비 중) 2초 뒤 같은 URL 을 다시 받는다(상한 15회 = 30초, 넘으면
# 실토). URL 은 replaceState 로 따라가 새로고침·공유가 같은 결과를 낸다.
# **초기 로드도 폴링한다** — 서버가 스냅샷 준비 중인 채로 첫 페이지를 낼 수
# 있어(`#hits` 에 이미 data-refetch 가 실려 온다) 사람이 입력을 건드리기 전에도
# 같은 15회 상한으로 자동 재조회를 건다(swap 뒤 경로와 같은 규칙, 별도 훅).
# 입력이 없는 화면에서는 no-op(모든 페이지에 실린다).
CODE_JS = _web("code.js")
# 아직 안 푼 판으로 먼저 그린 파일 화면의 빈자리(아웃라인, 화면 미리보기 단추) 채우기(이슈 #20668) — `codeview.render_blob` 이 인라인으로 싣는다.
CODELATE_JS = _web("codelate.js")

# 작업 트리 자동 갱신(이슈 #746 판 2 Task 7) — `codeview.render_blob` 이 `.wtstate`
# chip 이 서는 화면(code·json·md·html, `blob_head(chip=True)`)에만 붙인다.
WT_JS = _web("wt.js")
# code-server 워크트리 선택 창(`/o`, 이슈 #1015) — codepick.render 가 본문에 인라인으로 싣는다.
CODEPICK_JS = _web("codepick.js")
# 치는 대로 거르기의 맞춤 규칙 하나(이슈 #1374 — spec 5.5, 결정 20) — `window.WDFind`. /o 와 /code 랜딩이 거르기 JS
# 앞에 인라인으로 싣는다.
CODEFIND_JS = _web("codefind.js")
# 받기 상태 조각 읽기(이슈 #1374 — spec 5.3) — `[data-fetchpoll]` 이 받는 중인 동안 1초마다 읽고 끝나면 조각을
# 갈아 끼운다. 상대 시각(`.fsrel[data-at]`)은 1분마다 쪽이 다시 적는다. /o·랜딩·변경 화면이 인라인으로 싣는다.
FETCHPOLL_JS = _web("fetchpoll.js")
# 원격 보기 바꾸기 진행 화면(이슈 #1374 — spec 5.2) — `[data-rvjob]` 을 `run` 인 동안 1초마다 읽고, 끝나면 1,000ms
# 머문 뒤 `location.replace`. `remoteview.render_progress` 가 인라인으로 싣는다.
RVJOB_JS = _web("rvjob.js")

# 코멘트 바구니(이슈 #746 판 2 Task 9) — `codeview._rail` 이 모든 코드 화면(chrome=1)
# 끝에 붙인다. 켜고 끄는 CSS(`#codetray{display:none}`·데스크톱 블록의 `{display:block}`)는
# `.coderail`과 같은 순서 그물(`test_code_shell_base_rules_precede_the_desktop_block`)을 탄다.
TRAY_JS = _web_based("tray.js")

# 이슈 화면 세션 대화 패널(이슈 #769) — 셸 번들이 아니라 패널 안 인라인 <script> 로
# 싣는다(TRAY_JS 가 codeview 에 실리는 방식과 같다). 세션 카드가 있는 이슈 상세만 쓴다.
SESSIONCHAT_JS = _web_based("sessionchat.js")

# 보낸 글의 취소·멈춤·다시 쓰기(이슈 #20705) — `window.WDSent`: 남은 초와 글쇠의 순수 판단, 내 말풍선 옆 그림과 점 셋 메뉴의 누름.
# `SESSIONCHAT_JS` 가 묶을 때 `WDSent.bind` 를 부르니 그 앞에 인라인으로 싣는다. 주소는 묶는 쪽이 줘 `_web` 이다.
SENTACT_JS = _web("sentact.js")

# 쓰던 글을 기기 사이에 잇기(이슈 #20783) — `window.WDDraft`: 두 글을 합치는 순수 규칙과 관제소의 초안 자리(`talkdraft`)와 맞추는 손.
# `SESSIONCHAT_JS` 가 묶을 때 `WDDraft.bind` 를 부르니 그 앞에 인라인으로 싣는다. 주소는 묶는 쪽이 줘 `_web` 이다.
DRAFTSYNC_JS = _web("draftsync.js")

# 대화 화면의 「작업 중」 판정(이슈 #20026) — `window.WDBusy`: 판정·부제 글·점 클래스의 순수 함수. `SESSIONCHAT_JS` 가 묶을 때 읽으니
# 그 **앞**에 인라인으로 싣는다. 주소를 안 지어 `_web` 이다.
BUSY_JS = _web("busy.js")

# 대화 화면의 백그라운드 작업(이슈 #20124) — `window.WDTalkBg`: 도는 작업 목록의 차례, 세기, 글. 묶을 때 `WDBusy.sec` 를 읽으니
# `BUSY_JS` 뒤, `SESSIONCHAT_JS` 의 `look` 이 쓰니 그 앞에 인라인으로 싣는다.
TALKBG_JS = _web("talkbg.js")

# 세션 목록(이슈 #1024) — 행 펼침·단계 열기·주소 상태·30초 목록 재조회. 셸 번들이 아니라
# `sessionlist.render_page` 끝 인라인 <script> 로 싣는다(SESSIONCHAT_JS 와 같은 방식).
SESSIONS_JS = _web_based("sessions.js")

# 대화 목록(이슈 #2348 판 1) — `window.WDTalk.mount`: 거르기 칸 250ms·「더 보기」·폰 길게 누르기 시트. 대화 면(`talkview.render_page`)이
# 끝 인라인 <script> 로 싣는다(`/sessions` 「대화」 보기는 #2417 로 걷었다) — 머리 「대화 목록」 단추(`button.tk-tl`)의 펼침 판·폰 시트가 이 파일이다. 주소는 서버가 그린 `data-src`·`href`
# 에서 읽어 경로 접두 글자가 없다 — `_web` 이다.
TALKLIST_JS = _web("talklist.js")

# 작업 흐름(이슈 #1082) — 1180px 이상의 상세 패널 바꿔 끼우기, 30초 목록 재조회(거르기 글 `q` 를 싣는다). 셸 번들이 아니라
# `flow_view.render_page` 끝 인라인 <script> 로 싣는다(SESSIONS_JS 와 같은 방식).
FLOW_JS = _web_based("flow.js")
# 모두 펼치기 · 모두 접기와 편 것 기억(이슈 #20681) — 이슈 목록·이슈 정보·커밋·코드 검색 결과가 그 목록 바로 뒤에 인라인으로 싣는다(두 번
# 실려도 한 벌). 저장 열쇠의 접두는 `window.WD_BASE` 로 읽어 `_web` 이다.
FOLDALL_JS = _web("foldall.js")
# 이슈 목록 행의 「그 이슈 몫 CPU」 알약(이슈 #20268) — 5초마다 `/issues/load` 를 받아 행 제목 칸에 알약을 단다. FLOW_JS 곁에 인라인.
ISSUELOAD_JS = _web_based("issueload.js")
# 처리 중 줄의 출력 칸과 ⋯ 의 합계(이슈 #20699) — 5초마다 `/issues/pulse` 를 받아 고친다. ISSUELOAD_JS 곁에 인라인.
OUTPULSE_JS = _web_based("outpulse.js")

# 차례별 보기 고정 구획 정렬 손잡이(이슈 #20011) — 손잡이 끌기 → `POST /issues/pin-order`. `flow_view.render_page` 끝 인라인, FLOW_JS
# 뒤. 주소 접두는 `window.WD_BASE` 로 읽어 `_web` 이다.
PINSORT_JS = _web("pinsort.js")

# 「내가 할 일」 탭(이슈 #20152 판 1) — 메모 펴기·쓰기(MINEMEMO, 작업 5)와 가로 보기·끌어 옮기기(MINEDRAG, 작업 6). `flow_view.render_page`
# 가 그 탭에서만 끝에 인라인으로 싣는다. 주소는 판 뿌리의 `data-move`·`data-log`(서버가 `addr` 로 그린 것)에서 읽어 `_web` 이다.
MINEMEMO_JS = _web("minememo.js")
MINEDRAG_JS = _web("minedrag.js")
# 한 줄 담기(이슈 #20152 판 2) — 풀기(앞 절, 서버 `mineline.py` 와 같은 규칙)·미리 보기·담기·되돌리기. 같은 탭에서 MINEDRAG 뒤에 싣는다.
MINELINE_JS = _web("mineline.js")
# 매주 하는 일(이슈 #20152 판 3) — 판·시트·펼친 메모 곁의 매주 쓰기 폼(`form[data-mw]`)과 폰 밀기 「이번 차례 끝」. MINELINE 뒤에 싣는다.
MINEWEEK_JS = _web("mineweek.js")

# 서비스 워커(이슈 #2406 W1) — 화면에 싣지 않고 콘솔이 고정 주소 `{접두}/sw.js` 로 낸다(해시 자산 이름이 아니다 — 서비스
# 워커 주소는 바뀌면 안 된다). 접두는 등록 범위(`registration.scope`)에서 읽어 `_web` 이다.
SW_JS = _web("sw.js")

# 이슈 화면 거르기 칸(이슈 #2344) — 차례별·만든 순 쪽 끝 인라인. 주소를 지금 쪽 주소(`location.pathname`)에서 만들어 경로 접두
# 글자가 없으므로 `_web` 이다.
ISSUEFIND_JS = _web("issuefind.js")

# 목록 거르기 칸 공용 모듈(이슈 #20007 판 3) — `window.wdFilter`(match·words·mount·basic·paged). 칸(`filter_box`)을 그리는 화면이 화면 엔진
# **앞**에 인라인으로 싣는다(두 번 실려도 한 벌). 주소는 지금 쪽 주소와 0건 줄 링크에서 만들어 경로 접두 글자가 없으므로 `_web` 이다.
FILTERBOX_JS = _web("filterbox.js")

# 필터 칸의 필터 메뉴(이슈 #20485 6-1) — `window.wdFMenu`. `filter_box(menu=…)` 를 그린 화면이 `FILTERBOX_JS` 곁에 인라인으로 싣는다
# (문서 위임이라 차례는 상관없고 두 번 실려도 한 벌). 주소를 안 들어 `_web` 이다.
FBOXMENU_JS = _web("fboxmenu.js")

# 착지(이슈 #20485 6-1) — `window.wdLand = {mark, scrollTo}`. 행·칸으로 데려가는 화면이 싣는다(폰 ＋ 「필터 칸」은 없으면 바로 굴린다).
LANDING_JS = _web("landing.js")

# 목록 화면의 거르기 엔진(이슈 #20007 판 4) — 배치·회의록·알림이 `FILTERBOX_JS` 뒤에 인라인으로 싣는다. `data-wd-lst` 가 있는 칸마다
# 목록 뿌리의 data 속성에 맞는 엔진을 붙인다. 조각 주소는 지금 쪽 주소에서 만들어 `_web` 이다.
LISTFIND_JS = _web("listfind.js")

# 행 속성(`find_attrs`)만 달면 되는 목록 화면의 필터 엔진(이슈 #20485 6-1 판 2) — 할 일·결정·맡길 거리·머지 큐 전부 보기·관전·일정. 칸은
# `row_find_bar`, 목록 뿌리는 `[data-wd-rows]` 다. `listfind.js` 와 같은 화면에 싣지 않는다. `ROWFIND_SCRIPTS` 한 줄을 화면 스크립트 앞에 싣는다.
ROWFIND_JS = _web("rowfind.js")
ROWFIND_SCRIPTS = f"<script>{FILTERBOX_JS}</script><script>{LANDING_JS}</script><script>{ROWFIND_JS}</script>"

# 만든 순 보기(이슈 #2344 판 2) — 상태 고르기 칸·날짜로 가기·다음 100건·받는 중·못 받음, 거르기 칸이 부르는 몸통 맞춤
# (`window._mvRefresh`). `made_view.render_page` 끝 인라인, `ISSUEFIND_JS` 앞. 조각 주소는 뿌리 `data-mv-src`(경로 접두 포함)에서
# 읽어 `_web` 이다.
MADELIST_JS = _web("madelist.js")

# 만든 순의 가벼운 판(이슈 #2344 판 2, 판단 18·21·36) — 행 누름·Enter 로 1180px 이상은 오른쪽 판(`aside[data-mv-side]`), 그 아래는
# 상세 시트(web/sheet.js `esqSheet`)에 `/issues/<id>/peek` 조각을 싣고, 이전·다음(꺾쇠·j/k·↑↓·시트 가로 밀기·바닥 단추)을 지금 거른
# 목록 차례로 넘긴다. `MADELIST_JS` 의 `window._mvMore` 로 받은 끝을 넘는다. `ISSUEFIND_JS` 뒤. 주소는 뿌리 `data-mv-src` 에서 읽어 `_web`.
MADE_JS = _web("made.js")
# 이슈 화면 탭 줄(이슈 #20619) — `tabrow.js` 는 `flow.js` 를 안 싣는 쪽(만든 순·사슬·스카이라인·최근 2주)의 탭 줄 맞춤과
# ← →
TABROW_JS = _web("tabrow.js")

# 새 이슈 창(이슈 #2344 판 3 → #20485 판 2 3-1) — 창 속은 자산, 쪽에는 갈고리만. 창 속 `NEWISSUE_JS` 는 받은 폼 조각(`newissue.frag`)을
# 덧입힌다(첨부 줄, 한 번 보내기와 실패 이어 하기, 쓰던 글, 두 줄 알림) — 창 틀(`SECWIN_JS`)이 처음 열 때 `NEWISSUE_JS_URL` 로 싣는다.
# 갈고리 `NEWISSUE_HOOK_JS` 는 이슈 화면 세 보기·저장소 채운 쪽 끝 인라인(`newissue.block`)이고 쪽 폼(JS 없는 길)을 걷고 `#new` 로 창을 부른다.
# 둘 다 주소는 폼 `action`·`WD_BASE` 에서 접두를 읽어 `_web` 이다.
NEWDRAFT_JS = _web("newdraft.js")       # 쓰던 글이 사는 자리와 그 열쇠(이슈 #20683) — 창 속보다 먼저 서는 `NEWISSUE_URL_PART` 가 싣는다
NEWISSUE_JS = _web("newissue.js")
NEWISSUE_HOOK_JS = _web("newissue_hook.js")

# 공통 밀기 엔진(이슈 #1229) — `window.esqSwipe`: 손맛 값 `T`·폰 판정·문턱·튕김·배경 띠, `bind(뿌리, 행, resolve)`, 10초 지연
# 실행 `defer`·알림 `toast`. 쓰는 쪽(NEXT_JS, DELEGATE_JS)보다 **먼저** 싣는다 — 그쪽이 읽자마자 `esqSwipe` 를 쓴다. 주소를 안 읽어 `_web` 이다.
SWIPE_JS = _web("swipe.js")

# 공용 손맛 모듈(이슈 #20186) — `window.esqFeel`: 손맛 상수 `K` 와 Motion 둘레 도우미(follow·drag·hold·press·cross·enter·leave).
# 엔진들(SWIPE_JS 등)이 본문 인라인으로 읽자마자 쓰니 `page()` 머리에 **동기로** 싣고(칸·패널 문서 포함), Motion 원본
# (`web/vendor/motion.js`)은 머리에 `defer` 로 싣는다 — 도우미는 손짓 때 `window.Motion` 을 찾는다. 주소를 안 읽어 `_web` 이다.
FEEL_JS = _web("feel.js")

# 코드 첫 화면 폰(이슈 #2310 판단 11·20) — 팀원·기준 브랜치 행(`[data-lsheet]`)을 길게 누르면 상세 시트(누름은 도착지, 이슈 #20169). 엔진(`SWIPE_JS`) **뒤**에
# `codeview.render_landing` 이 인라인으로 싣는다. 주소를 안 읽어 `_web` 이다.
CODELAND_JS = _web("codeland.js")

# 행 → 판(이슈 #2308 판 2, 공용 부품 `rowpanel.py`) — `.rp-row` 를 누르면 폰은 상세 시트(엔진의 `detail`), 데스크톱은 오른쪽
# 판. 판이 열린 동안 Enter 주 동작·j/k 다음 행·Esc 닫기. 엔진(`SWIPE_JS`) **뒤**, 화면 스크립트 **앞**에 싣는다. 주소를 안 읽어 `_web`.
ROWPANEL_JS = _web("rowpanel.js")

# 결정 판 클라이언트(이슈 #2349 Task 5) — 판 폼(`decision_panel.render`)의 고른 값 → 주 단추 글·잠금·「보낼 답」 줄, 주 동작이면
# POST 목록을 엔진 유예(`esqSwipe.defer`)로 보낸다. 지금 쪽 스크립트 차례는 SWIPE → ROWPANEL → DECPANEL → NEXT. 주소 접두는
# `window.WD_BASE` 로 읽어 `_web` 이다.
DECPANEL_JS = _web("decpanel.js")
# 결정 답 공용(이슈 #2403 판 2) — 그림 답 XHR multipart·받아짐 판정·열림 확인·실패 글과 「제안대로 고르기」가 채울 칸·단추 글(이슈 #20056)
# (`window.esqDecSend`). 공유 결정 판(`DECPANEL_JS`)과 대화 결정 카드(`DECCARD_JS`)가 실리자마자 읽으니 둘보다 **먼저** 싣는다. 주소 접두는
# `window.WD_BASE` 로 읽어 `_web`.
DECSEND_JS = _web("decsend.js")

# 계보 카드 착지(이슈 #1956 I11) — `/issues/<번호>#lineage` 로 온 상세 쪽에서 카드 머리를 위로 올리고 초점을 제목에 둔다.
# 이슈 상세가 본문 끝에 싣는다. 주소를 안 읽어 `_web` 이다.
LINEAGE_JS = _web("lineage.js")

# 「방금 처리」 줄(이슈 #1229 D2) — `window.esqRecent`: 밀어서 보낸 동작의 같은 탭 목록과 그 줄 그림. 쓰는 쪽(NEXT_JS,
# DELEGATE_JS)보다 먼저 싣는다. 주소 머리는 자리의 `data-issues`(접두 포함)에서 읽어 `_web` 이다.
RECENT_DONE_JS = _web("recent_done.js")

# 다음 할 일(이슈 #1327) — 「N건 더 보기」 펼침 기억·「봤음」 제자리 처리와 10초 되돌리기·폰 당겨서 새로고침·안 본
# 리포트 행 밀기·bfcache 복귀 재조회. 옛 「지금」 화면과 이슈 상세 끝 인라인이었다. 주소는 폼·조각 속성에서 읽어 접두 글자가 없다.
NEXT_JS = _web("next.js")

# 이슈 상세 머리 줄 띄우기(이슈 #1487) — 쉬는 세션 확인 창(데스크톱 `<dialog>`, 폰은 아래 시트 꼴)·띄운 뒤 토스트와 진동·
# `#launch` 도착 초점·「다시 재기」 제자리 갱신·접이 `pf_seen` 맞추기. 이슈 상세 끝 인라인. 주소는 폼·속성에서
# 읽어 경로 접두 글자가 없어 `_web` 이다. 누른 단추와 머리 줄 글(「띄우는 중」)은 셸의 `SUBMIT_GUARD_JS` 몫이다.
LAUNCH_JS = _web("launch.js")

# 「방향」 칸 아래 두 줄 설명을 고른 값에 맞춘다(이슈 #20611, `mode_why`). 이슈 상세와 설정 화면 끝 인라인.
MODEWHY_JS = _web("modewhy.js")

# 이슈 진단(이슈 #20018 판 3) — 근거 접이·고른 끝난 방식 기억, 닫기·보류 풀기를 `fmt=json` 으로 보내기, 닫은 자리의 취소. 이슈 상세 끝
# 인라인이고 이슈 목록 시트가 받는 조각(`/issues/N/diag?on=flow`)에도 걸린다. 주소는 폼·속성에서 읽어 `_web` 이다.
DIAG_JS = _web("diag.js")

# 예약 창(이슈 #20018 판 4, `resv_view.py`) — `a[data-resv]` 를 누르면 그 주소의 조각을 받아 `<dialog>` 로 띄우고(데스크톱 오른쪽 판, 폰 아래
# 시트) 고른 날짜에 단추와 표를 맞추고 `fmt=json` 으로 보낸다. 이슈 상세, 이슈 목록, 대화 끝 인라인. 주소는 링크와 폼에서 읽어 `_web` 이다.
RESV_JS = _web("resv.js")

# 다시 챙길 날 창(이슈 #20147, `recheck_view.py`) — 창 여닫기는 `RESV_JS` 의 것을 빌리고(그 **뒤**에 싣는다), 고른 것에 단추 글을 맞추고
# `fmt=json` 으로 보내 10초 되돌리기 알림을 단다. 판·시트의 「완료로」(`form[data-rc-do=done]`)도 받는다. 주소는 폼에서 읽어 `_web` 이다.
RECHECK_JS = _web("recheck.js")

# 요건 카드(이슈 #1556) — 조작 폼(`form[data-rq]`)을 `fmt=json` 으로 가로채 셸 되돌리기 알림(`web/next.js` 의 `nxToast`)을 달고
# 사이드 열·칩 줄을 다시 받는다. JSON 이 실패하면 폼 그대로 보낸다(PRG). 「물음 전문 펼치기」 단추도 여기다. 이슈 상세 끝 인라인.
REQ_CARD_JS = _web("req_card.js")

# 결정 바로 답하기(이슈 #1326) — 「제안대로 n건 보내기」 유예·되돌리기·beacon, 묶음 고침, 「결정 대기에서 답하기」. 듣기는 document 에
# 위임하므로 나중에 끼우는 카드(작업 흐름 상세 패널)에도 걸린다. 이슈 상세·작업 흐름·/decisions 끝 인라인. 주소는 폼의 action
# 을 읽어 경로 접두 글자가 없어 `_web` 이다.
DECIDE_JS = _web("decide.js")

# 통합검색 창(이슈 #1409) — `SEARCH_JS` 는 DOM 없는 순수 부분(T10: NDJSON 읽기·조각 합치기·순위 열쇠·위쪽 행 고정·상한·
# 강조 자리·시각 표기, T11: 접두 칩·키·Shift 두 번·Enter 가 여는 곳·0건 원인·0층 맞춤), `SEARCHWIN_JS` 는 그 위의 화면 층
# (T11: 창·페이지 꼴·흘려보내기 요청·미리보기·연 것 기록·폰 층)이다. 머리 검색 단추가 모든 화면에 있어 셸 번들에 싣는다
# (`SHELL_JS_PARTS` 끝 — 단축키를 꺼도 단추로 연다). 주소는 `window.WD_BASE` 를 읽어 접두 글자가 없다 — `_web` 이다.
SEARCH_JS = _web("search.js")
# 화면 안 찾기(이슈 #20007 판 2) — 지금 화면 글 색인·찾은 자리 칩·칠하기(`window._inf`). 검색 창의 「화면 안」 탭·「전체」 띠가
# 이것을 부르므로 셸 번들에서 `SEARCHWIN_JS` **바로 앞**에 둔다. 칩 가운데 단추는 누를 때 `window._sw` 를 읽는다.
INFIND_JS = _web("infind.js")
SEARCHWIN_JS = _web("searchwin.js")

# 맡길 거리(이슈 #1228) — 맡기기 제자리 처리·목록 바꿔 끼우기·폰 줄 메뉴·확인 줄. `delegate_view.render_page` 끝 인라인.
DELEGATE_JS = _web("delegate.js")

# 머지 진행 띠(이슈 #1328) — 띠 자리 묶음 받기(4초·30초)·경과 1초 세기·갱신 끊김. 이슈 상세·작업 흐름·지금 끝 인라인.
# 받는 주소는 자리의 `data-mpsrc`(서버가 접두를 붙여 그린다)라 경로 접두 글자가 없어 `_web` 이다.
MERGE_BAND_JS = _web("merge_band.js")

# 게이트 로그 보기(이슈 #1328 라운드 2) — 덧붙임 받기·단계 머리 접기·새 줄 따라가기. `merge_gate_view.render_page` 끝
# 인라인. 스타일도 그 화면에만 싣는다(셸 CSS 에 섞지 않는다). 머리 띠는 공용 `.mp`(셸 CSS)라 여기 없다.
# 주소는 서버가 `data-gl-poll` 에 접두까지 붙여 주므로 `_web` 이다.
GATELOG_JS = _web("gatelog.js")
GATELOG_CSS = _web("gatelog.css")

# 코드 추적(이슈 #749) — `codeview.render_blob` 이 BLOB_JS 가 서는 세 갈래(코드·html·md 원문)에
# 본문 인라인으로 싣는다(`WT_JS` 선례 — 셸 번들 `SHELL_JS_PARTS` 에는 넣지 않는다). 조각 주소는
# 그 `<script data-trace>` 가 나른다. 키는 KEYS_JS 보다 먼저 들어야 해서 인라인이어야 한다.
TRACE_JS = _web("trace.js")

# 파일 안 찾기(이슈 #346 Task 11) — 서버 왕복 없이 `.code .l` 을 숨긴다. 폼 submit
# 은 그대로 서버 `?f=` 로 간다(JS 가 죽어도 찾기는 산다 — render_blob 이 거른다).
# 줄 번호 span(firstChild)은 매칭에서 뺀다 — 안 빼면 "3" 이 3·13·30… 줄 전부에
# 걸린다. `?f=` 로 이미 거른 화면에선 그 줄들 안에서만 좁힌다(비우면 submit).
# 줄 blame 토글은 **따로 둔다** — `BLOB_JS` 는 「서버 왕복 없이 줄을 숨긴다」는 계약
# (`test_blob_js_contract`: fetch 금지)이라, 켤 때 한 번 JSON 을 받는 이 조각은 그 안에 못 산다.
ANNOT_JS = _web_based("annot.js")
BLOB_JS = _web("blob.js")

# 화면 미리보기 단추(이슈 #380 Task 16) — 누른 뒤에야 iframe 을 만들어 붙인다.
# 한 번 여는 데 16.4MB / 112요청이 나가므로(spec B2 실측) 자동 렌더가 없다.
#
# **오리진은 이 페이지가 온 이름에서 짓는다.** 서버 쪽 렌더 함수(`codeview.handle`)는
# 요청 헤더를 안 받아 Host 를 모르고, 콘솔은 `OPS_SVC_HOST` 에 바인딩하지만 브라우저는
# 다른 이름으로 올 수 있다 — 호스트를 박으면 그 순간 미리보기가 죽거나 의도와 다른
# 오리진을 문다. `location.host` 는 콘솔 포트를 달고 오므로 안 쓴다(`이름:8097:8100` 이
# 된다) — `hostname` 에 `data-src` 의 `:8100/…` 를 이어 붙여 **포트만** 가른다. 포트가
# 갈리는 것이 격리의 유일한 근거다(같은 오리진 대조군은 `parent.document`·
# `localStorage` 가 전부 뚫렸다, spec B1).
#
# **iframe 에 `sandbox` 속성을 달지 마라.** 응답 CSP 가 이미 `sandbox allow-scripts
# allow-same-origin` 을 싣는다 — 여기서 더 좁게 달면 둘이 교집합이 되어 문서가 opaque
# origin 으로 떨어지고, 엔진이 만지는 `sessionStorage` 가 죽어 부팅이 통째로 실패한다.
#
# **사외 길에선 `data-src` 가 `/` 로 시작한다**(이슈 #20013 · #20059 판 1) — 포트 8100 은 사외에서 안
# 닿으므로 `codeview.screen_preview` 가 관제소 자신의 `<접두>/screen/…` 를 낸다. 이 주소는 호스트를 붙이지
# 않고 그대로 `f.src` 에 쓴다(`:` 로 시작하는 포트 주소(직접 주소 쪽)만 호스트를 붙인다). 표는 단추에 없다 — 팀 서버가
# 사외 iframe 이동을 표 주소로 302 한다.
#
# **이 조각은 화면 xml 블롭에서만 싣는다**(`BLAME_JS` 와 같은 자리) — `ui.page` 가
# 실어 나르는 전역 층에 올리면 이 문자열이 온 사이트 HTML 에 그대로 박힌다.
SCREENPREV_JS = _web("screenprev.js")

# `/show/` 대리 문서의 대역 스크립트(이슈 #20059 판 2, 설계 4.6) — 격리 문서가 못 쓰는 쿠키·저장소를 흉내 내고 절대 주소를
# 표가 든 앞부분으로 바꾼다. `showproxy.inject_shim` 이 HTML 문서의 `<head>` 첫 자리에 인라인으로 넣는다(셸 번들에 올리지 않는다).
SHOWSHIM_JS = _web("showshim.js")

# `/show/` 폴더·파일 등록이 낸 HTML 문서의 메모리 저장소 대역(이슈 #20166) — 격리 문서에서 던지는 `localStorage`·
# `sessionStorage` 를 그 문서 동안만 사는 메모리로 갈음한다. `showroute._serve_local` 이 `showproxy.inject_tag` 로 넣는다.
SHOWSTORE_JS = _web("showstore.js")

# 제자리 diff 펼침 — blame 의 커밋 띠(`.bl`, 이슈 #380)와 기록·문자열 기록 목록의
# 「이 커밋 diff」(`.cdiff`, 이슈 #717)가 같은 계약을 쓴다. 매다는 자리만 다르다:
# blame 은 코드 줄(`.l`) 아래, 목록은 행(`.row`) 아래. 그래서 선택자를 요소 이름이
# 아니라 **`data-diff` 속성**으로 잡고, 매달 그릇은 `.l` 또는 `.row` 중 가까운 것으로
# 찾는다. 속성으로 잡는 편이 화면이 늘 때 갈래가 안 느는 유일한 형태다.
#
# `href` 폴백을 **지우지 마라** — fetch 실패·비-ok 응답·스크립트 사망에서 원래
# 주소로 이동해 기능이 산다(트리 조각도 이 성질을 물려받는다).
BLAME_JS = _web("blame.js")

# 트리 제자리 펼침(이슈 #717) — 폴더를 누르면 페이지가 통째로 바뀌던 것을 조각
# 스왑으로 바꾼다. `BLAME_JS` 와 **같은 계약**이다: 진짜 `href` + `data-tree` 쌍,
# 실패하면 `href` 로 이동. 다른 것은 매다는 자리(폴더 행 바로 아래)와, 펼친 목록을
# 주소(`x=`)에 되싣는 것뿐이다 — 새로고침·링크 공유에서 같은 모양으로 서야 한다.
#
# **`data-frag` 가 아니라 `data-tree` 다(리뷰 라운드 2)**: `data-frag` 는 이
# 파일 위쪽 `FRAG_JS` 가 페이지 로드 즉시 `[data-frag]` 전부를 fetch 해
# `replaceWith` 로 갈아 끼우는 **사이트 전역** 계약이다(모든 화면 쉘에 실린다).
# 레일의 `.tdir` 가 그 속성을 썼더니 클릭 한 번 없이 뿌리 행이 자기 자식으로
# 치환돼, 아래 클릭 핸들러와 `x=` 동기화가 엉뚱한(이미 치환된) 노드를 잡았다
# (라이브 게이트 실측 — curl 은 정상, 브라우저 DOM 만 깨짐). 속성 이름을
# 갈라 둘이 같은 페이지에서 공존하게 한다.
#
# `replaceState` 를 쓰는 이유: 펼침은 **이동이 아니다**. `pushState` 면 뒤로가기가
# 폴더 접기 열기를 한 칸씩 되짚느라 정작 앞 파일로 못 돌아간다.
TREE_JS = _web("tree.js")

# 내비 레일 접기(#717 눈 게이트 1 · B=1) — 두 조각이다.
# ① NAVFOLD_BOOT_JS: `<head>` 의 스타일시트 **앞**에 외부 자산으로 선다(셸
#    스크립트는 전부 외부 — test_transfer). 첫 그리기 전에 `html.navfold` 를
#    붙여야 페이지를 옮길 때마다 레일이 펼쳐졌다 접히는 번쩍임이 없다 —
#    번쩍이면 「기억」이 아니다. 내용 해시 이름이라 1년 캐시에 안전하다.
# ② NAVFOLD_JS(셸 묶음): 손잡이 클릭 → 클래스 토글 + localStorage `wd.navfold`
#    (있으면 접힘, 없으면 펼침 — 기본이 곧 「키 없음」이라 초기화가 필요 없다).
# 둘 다 try 로 감싼다 — 사생활 모드에서 localStorage 가 던져도 화면은 산다.
# 부트 조각은 트리 칸 폭(`wd.treew` → `--tree`, #717 3차)도 같은 자리에서 되살린다 —
# 첫 그리기 뒤에 복원하면 레일 폭이 튄다.
NAVFOLD_BOOT_JS = _web("navfold_boot.js")
NAVFOLD_JS = _web("navfold.js")
# 이슈 목록에서 막 들어온 화면의 둘째 누름 막기(이슈 #20145) — 본문보다 먼저 서야 해서 머리에 실리는 두 자산(내비 접기 부트, 칸 모드)의
# 끝에 붙는다. 따로 자산을 세우면 화면마다 머리를 막는 요청이 하나 는다.
ENTERED_JS = _web("entered.js")

# 화면 마킹(이슈 #1120, #1113 설계 §9.5) — 토글(`.topmark` — 크롬 화면에서는 감춰 두고 화면 보내기 창과 `m` 이 켠다, #20110)을 켜면 고칠 자리를 콕 찍어
# 메모와 함께 인박스 「화면 마킹」 묶음에 담는다(`POST /inbox/mark`). 구석 알약 「마킹 N」은
# `GET /inbox/mark` 로 채운다. 캡처는 찍지 않는다 — 선택자·뷰포트만 담고, 발사된 세션이
# `capture shot` 으로 같은 자리를 다시 찍는다(D7 ①).
# 자리와 메모는 화면이 바뀌어도, 다른 칸과 창에서도 이어진다(이슈 #20568) — 그 저장(`window.wdMarkStore`)이 MARK_STORE_JS 이고 MARK_JS 바로 앞에 싣는다.
MARK_STORE_JS = _web("mark_store.js")
MARK_JS = _web("mark.js")
# 팀원의 화면 마킹이 담당자에게 가는 갈래(이슈 #20442) — mark.js 가 `GET /inbox/mark` 의 `to` 가 `keeper` 일 때 켜고, 담은 뒤의 묶음(알약·목록·보내기)만 맡긴다
# (`window.wdMarkKeeper`). 셸 묶음에서 MARK_JS 바로 뒤, 별도 창은 `mark_float` 의 같은 스크립트 안이다.
MARK_KEEPER_JS = _web("mark_keeper.js")

# 지금 보이는 화면을 브라우저에서 JPEG 로 굽는다(이슈 #20110) — `window.wdBake(opt)`. 입력칸 값은 가린다.
BAKE_JS = _web("bake.js")
# 화면 보내기 창(이슈 #20110) — 찍은 화면과 글을 기술지원·이슈 세션·새 이슈로 보낸다(`window.wdScreenSend`). 굽기(`BAKE_JS`)와 한 자산이다.
SCREENSEND_JS = _web("screensend.js")
# 따로 창(이슈 #20297) — 화면 하나를 셸 없이 띄운 작은 창 열기·다시 붙이기(`window.wdPopout`). 크롬·칸·`chrome=0` 문서와 셸이 모두 싣는다.
POPOUT_JS = _web("popout.js")
# PC 붙기의 브라우저 쪽 암호(이슈 #20898, `window.wdTermWire`) — 선 위의 꼴의 정본은 `termcrypt.py` 머리다.
TERMWIRE_JS = _web("termwire.js")
# PC 붙기의 터미널 화면(이슈 #20898) — `term_view` 의 문서만 싣는다. xterm 은 `web/vendor/` 에 원본 그대로 둔다(판과 해시는 tests/test_term_view.py)
TERM_JS = _web("term.js")
TERM_CSS = _web("term.css")
# 터미널과 원격 데스크톱을 여는 길(이슈 #20898) — 현황 PC 탭과 검색 창이 함께 쓰는 셸 묶음 조각. 꼴은 현황 PC 탭에만, 켜져 있을 때만 인라인으로 선다(`pc_view.render_page`)
TERMOPEN_JS = _web("termopen.js")
TERMOPEN_CSS = _web("termopen.css")

# 별도 창(리포트 열람·/docs 문서) 마킹 토글의 아이콘(이슈 #1132). 그 창들은 아이콘 폰트를 싣지
# 않는다 — 리포트 CSP 는 `font-src data:` 라 msr.woff2 를 못 받는다. 그래서 MSR `ads_click` 글리프를
# 인라인 SVG 로 둔다. 원본 MaterialSymbolsRounded.full.woff2 에서 fontTools SVGPathPen 으로 뽑고
# y 를 뒤집었다(viewBox 는 Material 표준 0 -960 960 960). 셸 토글은 같은 이름을 폰트로 그린다.
MARK_ICON_PATH = (
    "M480 -640Q414 -640 367 -593Q320 -546 320 -480Q320 -435 342.5 -397Q365 -359 405 -338Q421 "
    "-330 427.5 -314.5Q434 -299 427 -283Q420 -269 406 -262Q392 -255 378 -262Q315 -292 277.5 -"
    "351Q240 -410 240 -480Q240 -580 310 -650Q380 -720 480 -720Q551 -720 610.5 -682.5Q670 -645"
    " 699 -580Q705 -566 698.5 -552Q692 -538 678 -532Q662 -525 646 -532Q630 -539 622 -555Q601 "
    "-595 563 -617.5Q525 -640 480 -640ZM480 -800Q346 -800 253 -707Q160 -614 160 -480Q160 -354"
    " 243 -264Q326 -174 451 -162Q468 -160 480.5 -147Q493 -134 492 -117Q491 -100 479.5 -89Q468"
    " -78 451 -79Q373 -84 305.5 -118Q238 -152 187.5 -206.5Q137 -261 108.5 -331.5Q80 -402 80 -"
    "480Q80 -563 111.5 -636Q143 -709 197 -763Q251 -817 324 -848.5Q397 -880 480 -880Q637 -880 "
    "753.5 -773Q870 -666 881 -509Q883 -493 871.5 -481.5Q860 -470 843 -469Q826 -468 812.5 -480"
    "Q799 -492 797 -509Q782 -629 692.5 -714.5Q603 -800 480 -800ZM782 -100 650 -231 620 -140Q6"
    "15 -126 601 -126.5Q587 -127 582 -141L491 -444Q487 -455 496 -464Q505 -473 516 -469L819 -3"
    "78Q833 -373 833.5 -359Q834 -345 820 -340L729 -310L861 -178Q878 -161 878 -139Q878 -117 86"
    "1 -100Q844 -83 821.5 -83Q799 -83 782 -100Z")
MARK_ICON_SVG = (
    '<svg class="markico" viewBox="0 -960 960 960" width="22" height="22" aria-hidden="true"'
    f' focusable="false"><path fill="currentColor" d="{MARK_ICON_PATH}"/></svg>')

# 마킹 토글이 POST 에 실을 ops 토큰의 출처(이슈 #1120). 콘솔이 import 때 `_read_token` 을 건다
# — 화면 함수 `page()` 는 토큰을 인자로 받지 않으므로(호출처 200곳) 여기서 읽는다. 안 걸렸거나
# 비었으면 토글은 토큰 없이 서고, 담기는 403 으로 거절된다(폼 토큰과 같은 fail-closed). 토큰을
# 모든 화면에 싣는 것이 새 노출은 아니다 — `/inbox`·이슈 상세 같은 폼 화면이 이미 같은 값을
# 숨은 입력으로 싣고, 그 화면들도 같은 망 안의 GET 이면 누구에게나 나간다.
_TOKEN_SOURCE = None


def set_token_source(fn):
    global _TOKEN_SOURCE
    _TOKEN_SOURCE = fn


def _page_token():
    try:
        return (_TOKEN_SOURCE() or "") if _TOKEN_SOURCE else ""
    except OSError:
        return ""


# 머리 띠 자리(이슈 #1267 T5 — 발사 준비에서 시작) — 콘솔이 원천을 꽂는다(ui 는 그 모듈을 import 하지 않는다,
# 토큰 원천과 같은 꼴). 자리는 모드를 보지 않는다(이슈 #2294 판 B 2.5): 원천이 꽂혀 있고 크롬 화면이면 부른다.
# 원천은 판 D 의 판 비교 띠(`teamver.band`)다 — `[team] url` 이 비면 빈 값이라 개인 `page()` 출력은 글자 하나까지 같다.
_BAND_SOURCE = None


def set_band_source(fn):
    global _BAND_SOURCE
    _BAND_SOURCE = fn


def _band(active):
    """띠 HTML — 원천이 없거나 실패하면 빈 값(띠 때문에 화면이 깨지지 않는다)."""
    if _BAND_SOURCE is None:
        return ""
    try:
        return _BAND_SOURCE(active) or ""
    except Exception:  # noqa: BLE001
        return ""

# 행 메뉴(⋯, 이슈 #142) — <details> 기본 동작 위에 얹는 것: ① 바깥 클릭 닫기
# ② 한 번에 하나만 열기 ③ 열릴 때 옮기기 버튼 disabled 계산을 불러(#780 3d,
# window._reorder.sync) 첫 활성 항목에 포커스 ④ 메뉴 안 화살표·Home/End·Tab·
# Esc 키(#780 3i). 메뉴 열기 자체는 JS 없이도 된다(스크립트가 죽어도 기능은
# 산다). 행 목록을 그리는 곳마다 스크립트가 실려 한
# 화면에 여러 번 실릴 수 있는데, window._rowmenu 가드로 리스너는 한 번만 선다. toggle 이벤트는
# 버블하지 않으므로 capture 로 받는다.
ROWMENU_JS = _web("rowmenu.js")
CLOSEASK_JS = _web("closeask.js")        # 닫기 전 경고 화면의 「그래도 완료」(이슈 #20619, `issues._register_ask_gate`)
ROWACTS_JS = _web("rowacts.js")          # 목록 행의 ⋯ 메뉴와 「맡기기」(이슈 #20619, 정의는 `rowacts.py`) — 폼을 받는 화면 스크립트 뒤에 싣는다

# 행 메뉴의 옮기기 넷(이슈 #780 spec 3d, WCAG 2.5.7) — 끌기 없이 순서를 바꾸는 길.
# /plan 이 쓴다. 클릭은 REORDER_JS 가 받고, 끝 자리의
# disabled 는 메뉴가 열릴 때 계산한다. 표식이 data-mv 인 이유: `data-move` 는 옛 로드맵 끌기가 쓰던 이름이라 피했다.
# 화살표 아이콘은 폰트 subset 에 없어 글자로 쓴다.
MOVE_ITEMS = ('<button type="button" class="mi" data-mv="up">↑ 위로</button>'
              '<button type="button" class="mi" data-mv="down">↓ 아래로</button>'
              '<button type="button" class="mi" data-mv="top">↑ 맨 위로</button>'
              '<button type="button" class="mi" data-mv="bottom">↓ 맨 아래로</button>')

# 순서 끌기 — [data-reorder] 컨테이너가 있는 화면(일정 `/plan`)에서만 발화한다. HTML5 Drag&Drop API 가 아니라 pointer
# events 로 구현한 이유: 표준 API 는 터치에서 안 뜬다(폰이 주 사용처). touch-action:none 은 손잡이(.drag-h)에만 걸려 있어
# 목록의 손가락 스크롤은 산다.
#
# 보내는 것: `ids`(rank 컨테이너의 data-rid 순서 전체 → rank 1..N). 순서가 안 바뀐 드롭(제자리 탭)은 보내지 않는다 —
# 무의미한 쓰기가 3-writer DB 락 창을 넓힌다. 실패는 알리고 새로고침한다: DOM 은 이미 새 자리인데 저장이 안 됐으면 화면과
# DB 가 어긋난 채 성공처럼 보인다(조용한 실패 금지). 성공 판정은 상태코드 + 본문 'ok' 문자열 — 이 앱은 오류도 200
# HTML 로 내는 관례가 있어 r.ok 만으론 부족하다(issues.handle_reorder 계약).
#
# capture 는 손잡이가 아니라 **list**(안정 노드)에 건다 — insertBefore 가 행을 reparent 하면 capture 대상이 트리에서
# 빠지는 순간 capture 를 푸는 엔진이 있어, 목록 밖(하단 nav 등)에서 손을 떼면 drop 미발화 → DOM 만 새 순서인 조용한
# 어긋남이 된다(리뷰 I2). 같은 이유로 drop 은 window 레벨에도 건다. pointerId 대조는 두 번째 손가락 방어 — 드래그 중
# 다른 pointerdown 이 상태를 덮어쓰거나 무관한 pointerup 이 반쯤 끌린 순서를 조기 커밋하면 안 된다.
#
# 가장자리 자동 스크롤이 있다. 스크롤 중에도 마지막 좌표로 자리를 다시 잡는다 — 손가락이 멈춰 있으면 pointermove 가 안
# 오기 때문이다.
REORDER_JS = _web("reorder.js")

# ── 시간축 가로 확대(이슈 #141) ─────────────────────────────────────────────
# 시간축 화면(간트 `/plan`·달력 보기)이 **같은 줌 엔진**을 쓴다. 화면마다
# 배율 로직을 따로 두면 "이 화면은 되는데 저 화면은 안 되는" 식으로 갈린다 —
# 실제로 옛 로드맵은 확대가 아예 없었다(이 이슈의 신고 내용, 390px 실측 —
# 로드맵은 #2348 판 3 로 걷혔다). **폰엔 휠이 없으므로 폰의 확대는 버튼이 전부다** —
# 핀치도 한 번 얹었다가 뺐다(이슈 #145, 아래 핀치 절).
#
# 설정은 DOM 이 싣는다(`ui.zoom_tools()` 가 그리는 `[data-zoomer]`):
#   data-zoomer 저장키 · data-zvar CSS 변수 · data-zwrap 스크롤 상자 선택자
#   data-zmin/zmax/zdef 배율 범위 · data-zsync "1" 이면 상자들 가로 스크롤 동기
# 배율은 **문서 루트**에 꽂는다(`:root`) — 상자가 여럿이거나(옛 로드맵 레인)
# 나중에 붙는 fragment(외부 일정 트랙)여도 같은 자를 상속받는다. 특정 요소에
# 꽂으면 늦게 온 트랙만 배율 1 로 남아 두 줄이 어긋난다.
#
# 저장은 localStorage — 확대해 놓고 이슈를 열었다 돌아오면 배율이 풀리는 게
# 이 화면에선 "확대가 안 된다"와 같은 체감이다.
ZOOM_JS = _web("zoom.js")


def zoom_tools(name, *, zvar="--z", wrap=".gwrap", zmin=1.0, zmax=6.0,
               zdef=1.0, sync=False, wheel="always", label="배율"):
    """크기 무리 한 벌(작게 `remove` · 값 「100%」 · 크게 `add`) + `ZOOM_JS` 가 읽는 설정. 화면은 이걸 부르기만
    하면 휠·버튼이 함께 붙는다(**핀치는 안 붙는다** — 이슈 #145) — 설정을 화면마다 손으로 쓰면 배율 범위가 조용히 갈린다.

    `wheel="ctrl"` 은 맨 휠을 확대로 안 쓴다 — 스크롤 상자가 화면 세로 면적의 대부분을 덮는 화면에서 맨 휠 확대는
    **페이지 스크롤을 막는다**(ZOOM_JS 의 휠 절 주석).

    단추 규칙 2.7절(이슈 #20279): 보이는 이름표 글은 없다 — `label`(달력 「칸 크기」, 간트 「배율」)은 무리의 `aria-label`·
    툴팁이다. 단추 이름은 「<label> 작게」·「<label> 크게」, 값 단추는 `aria-label` 「<label> 100%, 누르면 기본」·툴팁
    「<label> 기본으로」(값 단추를 누르면 기본 배율). 값은 배율 ÷ 기본 배율 × 100 반올림이고 `ZOOM_JS` 가 바꿀 때마다 다시 쓴다
    (처음 글은 기본 배율 = 100%). 끝값에서 그쪽 단추는 `aria-disabled="true"` 다(처음 글도 기본 배율이 끝이면 그렇다)."""
    head = (f'<span class="ztools" data-zoomer="{esc(name)}"'
            f' data-zvar="{esc(zvar)}" data-zwrap="{esc(wrap)}"'
            f' data-zmin="{zmin:g}" data-zmax="{zmax:g}" data-zdef="{zdef:g}"'
            f' data-zsync="{"1" if sync else "0"}"'
            f' data-zwheel="{esc(wheel)}"')

    def btn(z, ic, word, dead):
        name_ = f"{label} {word}"
        off = ' aria-disabled="true"' if dead else ""
        return f'<a class="ob ib" href="#" data-zoom="{z}"{tip(name_)} aria-label="{esc(name_)}"{off}>{icon(ic)}</a>'
    val = f'{label} 100%, 누르면 기본'
    return (head + f' role="group" aria-label="{esc(label)}">'
            + btn("out", "remove", "작게", zdef <= zmin)
            + f'<a class="ob zv" href="#" data-zoom="reset"{tip(label + " 기본으로")} aria-label="{esc(val)}">100%</a>'
            + btn("in", "add", "크게", zdef >= zmax) + '</span>')


# peek 팝오버. **더블클릭을 안 쓴다** — 폰에 그 제스처가 없다(spec 대응표).
# 드래그가 살아 있는 동안엔 안 연다: 손짓이 끝나고 나서야 카드가 뜬다.
PEEK_JS = _web("peek.js")


# 키보드 층(이슈 #349, 스펙 3c) — 전 화면 공통 한 블록. 서버는 드로어 링크에
# data-hk 글자만 얹는다. 커서는 가짜 커서가 아니라 행 대표 링크의 **진짜
# 포커스**라 Enter·스크롤·Tab 연속성이 공짜고 강조는 .row:focus-within 이다.
# 한글 IME: e.key 가 출력 가능한 ASCII 한 글자면 그 값, 아니면(Process·자모)
# e.code 물리 키로 판정한다. isComposing·Ctrl/Alt/Meta(예외 Ctrl+Enter)·입력란
# 안(예외 Esc·Ctrl+Enter)·자동 반복·defaultPrevented 는 손대지 않는다.
# 폼 제출은 requestSubmit 만 — submit() 은 연타 가드·confirm 을 건너뛴다.
KEYS_JS = _web("keys.js")
# `/keys` 화면 전용(이슈 #2345 판단 19·42) — 고정 키 거르기·「저장하는 중」. keys_page 가 인라인으로 싣는다 — 키 자산 밖이라
# 단축키를 꺼도 돈다(끈 사람이 켜러 오는 화면이다).
KEYS_PAGE_JS = _web("keys_page.js")

# Ctrl+K 팔레트(이슈 #780) — 단축키를 꺼도 남는 키라(#2345 판단 28) 셸 번들에서 키 바탕(KBDBASE_JS) 바로 뒤에 싣는다.
# 행 판정·키 글자 읽기는 키 바탕(window._kb0)에서, 단추의 단축키 글자는 켬일 때만 있는 keys.js 의 window._keyActs 에서 읽는다.
PALETTE_JS = _web("palette.js")


# 화면 전체의 이름. 폰 북마크·브라우저 탭에 뜨는 값이라 여기가 정본이다.
# 알림 제목엔 발신자 이름을 붙이지 않는다 — 제목은 사건만 말한다(publish.py·relay.py).
# 폰 메뉴 하단 시트(이슈 #522) — 켜진 하단 탭을 한 번 더 누르거나 띠를 위로 쓸면
# 그 그룹이 아래에서 올라온다. 폰에서 화면 이동의 두 번째 탭이 늘 화면 맨 위(서브탭
# 칩 띠)라 엄지가 안 닿던 것을 되돌린다(실측: /issues 폰 393x852 에서 고정 크롬이
# 세로의 24%, 본문 시작 y=203).
#
# **목록을 새로 만들지 않는다**(ESQD-141). 드로어가 이미 NAV·SUBNAV·DRAWER_EXTRA 를
# 순회해 전 화면을 렌더하고 있으므로, 시트는 그 DOM(`aside.drawer` 의 `.dsect[data-g]`
# 와 `a.ditem`)을 **읽어서** 만든다. 목록을 두 곳에 두면 순서가 갈려 손가락 기억이
# 어긋난다 — 드로어·홈 타일·등재표가 이미 `drawer_items()` 하나를 도는 것과 같은 이유.
# 그룹의 순서·라벨·아이콘은 하단 탭(`nav a`)에서 읽는다: 둘 다 `NAV` 가 SOT 라 값이
# 같고, 탭에는 아이콘이 이미 붙어 있다.
#
# 1180px+ 에서는 아무것도 안 한다 — 거기선 `nav` 가 display:none 이고 드로어가 상시
# 좌측 레일이다. 문턱은 CSS 와 **같은 값 하나**(matchMedia) 를 본다. 갈라 두면 CSS 가
# 숨긴 것을 JS 가 여는 조합이 생긴다.
SHEET_JS = _web("sheet.js")


BRAND = "관제소"


def brand():
    """화면에 내는 이름. `BRAND` 상수는 「탭에 화면 이름을 안 붙인다」는
    표식으로도 쓰인다(`page(BRAND, …)`)."""
    return BRAND

# "대기함" 탭은 2026-08-07 트랙 카드로 통합돼 뺐다 — 트랙이 "답변 대기"라고 말하는
# 화면과 답을 넣는 화면이 갈라져 있으면, 카드가 소비된 뒤 "needs_input 인데 대기함이
# 비어 있는" 모순 화면이 사람을 헤매게 한다(실사용 피드백). GET /pending 은 /relay 로
# 302 리다이렉트한다(폰 북마크·옛 알림 링크 보호).
# 하단 탭은 5칸이 상한이다(폰 360px 에서 한 칸 72px). 화면이 늘면 칸을 늘리지 말고
# 그룹 안 서브탭으로 넣는다 — 8칸까지 불린 뒤 글자가 잘려 2026-08-11 재편했다.
# ESQD-141("두 곳에 나열된 순서가 갈리면 손가락 기억이 어긋난다")의 처방은 이제
# 순서 맞추기가 아니라 **중복 나열 제거**다 — 같은 재편에서 홈 타일의 내부 링크를
# 전부 뺐고, 내부 화면은 여기와 SUBNAV 로만 닿는다(console.screen_tiles 주석 — 현황에선 맨 아래 접힌 「모든 화면」).
# 아이콘 열은 MSR ligature 이름(2026-08-14 아이콘 판 — 이모지 금지, EdgeSquare
# 표준). 이름은 subset 폰트(assets/msr.woff2)에 있는 것만 — 없는 이름은 글자
# 그대로 노출된다. 2026-08-15(이슈 #34)부터 tests/test_icons.py 가 소스·렌더
# 양쪽을 assets/msr-icons.txt 와 대조해 잡는다. 새 이름이 필요하면
# bin/regen-msr-subset 으로 폰트를 다시 만들어라.
# 「지금」(`/`)은 이슈 화면으로 합쳐 메뉴에서 빠졌다(#20145 판 2 판단 21·45) — `/` 는 첫 화면으로 302 하는 들머리다.
NAV = (("/issues", "업무", "folder_open"),
       ("/docs", "기록", "mic"), ("/inbox", "챙기기", "inbox"),
       ("/infra", "시스템", "monitoring"))

# 그룹 안 2단 탭. 하단 탭은 `group_root` — 서브탭 첫 칸으로 간다(판 E). 그래서 하단 탭을
# 눌렀을 때 도착하는 곳이 늘 서브탭의 첫 칸과 같다. 그룹 키(= NAV 의 경로)는 첫 칸이 아니어도
# 된다 — 「기록」은 키가 `/docs` 이고 meetings 플러그인이 회의록을 맨 앞에 넣는다(결정 947.29).
# 새 항목을 넣으면 HOTKEY_DEFAULTS 에 그 화면의 `g` 코드 글자도 함께(이슈 #349).
#
# 항목은 **(경로, 라벨, 아이콘) 3-튜플**이다(이슈 #522). 아이콘 열을 넓힌 이유는
# 폰 시트가 **드로어 DOM 을 읽어** 목록을 만들기 때문이다 — 드로어의 하위 링크에
# 아이콘이 없으면 시트에도 없다. 별도 아이콘 표를 두지 않는 것이 요점이다
# (ESQD-141: 같은 것을 두 곳에 나열하면 갈린다). 이름은 NAV 와 같은 규칙 —
# subset 폰트(assets/msr.woff2) 보유분만, 없으면 글자 그대로 노출된다.
SUBNAV = {
    # /work 는 이슈 #354 에서 접었다 — Jira 폐기로 카드 절반이 죽어 되살리려면
    # 재설계이고, 워크트리는 머지 큐가 이미 본다.
    # /verdict(판정)도 접었다 — 세워 두고 회차 204건에 판정 클릭이 1건이었다.
    # 회차는 이슈 상세의 시간순 기록에 산다(timeline.py, 이슈 #1081).
    # 달력(`/calendar`)은 일정의 월·주·일 보기가 됐다(#2348 판 3) — 메뉴 칸이 없고 옛 주소는 `/plan` 으로 302 한다.
    # 일정은 대화 바로 뒤 셋째 칸이다.
    # 첫 칸은 이슈다 — 맨 `/issues`(작업 목록), `?view=made`(만든 순), `?view=chains`(사슬, 이슈 #1956)가 한 화면의 보기다(spec 1113 §4.6, D4 → #20619).
    # 아이콘 `sync` 는 작업 목록이 맨 주소일 때(이슈 #1082) 붙은 것을 그대로 둔다. 머지 큐(`/merge`) 항목은
    # 남긴다 — 이슈 화면의 보기 고르개에서 뺀 것이 데스크톱에서 가는 길이고, g 묶음 키와 test_keys 의 화면 전수 대조가 건다.
    # 세션 목록(`/sessions`)은 서브탭 칸이 없다(이슈 #2417 판단 3·28) — #2348 이 둘째 칸 「대화」로 세웠던 자리를 걷었다.
    # 대화 찾기·열기는 이슈 목록 행에서 하고, 세션 목록은 「도구 모두」에 「세션」으로만 선다(아래 `DRAWER_EXTRA`).
    "/issues": (("/issues", "이슈", "sync"),
                # 대화(`/talk`, 이슈 #20544 판단 2)는 「이슈」 바로 뒤다 — 이슈 없이 여는 대화라 이슈 목록 옆에 있어야 찾는다. 칸에는 나를 기다리는
                # 대화 수(`menucount.TALK`)가 달린다. 단축키 공장 글자는 없다(아래 `HOTKEY_DEFAULTS`). 내 메뉴에 없어도 첫 단에 저절로 선다(`TALK_AFTER`).
                ("/talk", "대화", "chat_bubble"),
                # 기술지원 창 목록(`/field`, 이슈 #20243 판단 5)은 「이슈」 바로 뒤다 — 이슈 목록에서 뺀 기술지원 창이 여기 서고, 칸에는
                # 답이 왔거나 탈 난 창의 수(`menucount.FIELD`)가 달린다. 단축키 공장 글자는 없다(아래 `HOTKEY_DEFAULTS`).
                ("/field", "기술지원", "support_agent"),
                ("/plan", "일정", "schedule"),
                # /decisions(결정)는 일정 뒤·머지 큐 앞이다(이슈 #404) — 결정은
                # 사람이 답해야 다음이 있는 **입구**다. 짝이 된 출구(판정
                # `/verdict`)는 이슈 #442 로 접혔지만 이 자리는 안 옮긴다 —
                # 남은 인접 계약(merge-code)이 그대로다.
                ("/decisions", "결정", "call_split"),
                # 내 요청(`/requests`, 이슈 #20161)은 이슈 목록의 「내 요청」 칩으로 합쳤다(이슈 #20558) — 옛 주소는 `/issues?asked=1` 로 302 한다.
                # 팀원 요청(이슈 #20494 판 2)은 결정 뒤다 — 결정이 묻는 입구라면 이쪽은 팀원에게 물은 것의 출구다.
                # 합류 안 한 관제소에서는 화면이 합류 안내 한 줄이다(칸은 그대로 — 메뉴는 합류를 모른다). 공장 글자는 없다(아래 `HOTKEY_DEFAULTS`).
                ("/asks", "팀원 요청", "forum"),
                # 이슈 스카이라인(`/skyline`, #20328 판 2), 「최근 2주」(`/river`)와 「전체 지도」(`/map`, #20806)는 메뉴 칸이 없다 — 이슈 화면 제목 줄의 탭
                # (`flow_view.tabs_html`)이 하나뿐인 입구다(사용자 눈 점검 답 「이슈 화면 안에 탭으로」).
                ("/merge", "머지 큐", "account_tree"),
                # 관전(`/live`)은 **코드 바로 뒤**다. 인접 계약이 이미 자리를
                # 정해 둔다 — 머지 큐·코드(판정이 접히며 머지 큐의 짝이 코드로
                # 옮겨졌다, test_codeview). 관전은 코드를 읽는 화면이라 그 옆이
                # 맞고, 그 쌍 사이에 끼우면 계약이 깨진다.
                # 아이콘 `difference` — 행 동작 「터미널」의 `terminal` 과 갈랐다. 브랜치 바로가기 「코드」와 같은
                # 아이콘이다(이슈 #1119, spec 1113 §4.5 규칙 4·§4.7 4 — 아이콘 하나는 뜻 하나).
                ("/code", "코드", "difference"),
                ("/live", "관전", "remove_red_eye"),
                # 맡길 거리(#1228)는 「지금」 그룹이 이슈로 합쳐지며(#20145 판 2 판단 21) 이 묶음 끝(관전 뒤)으로 왔다.
                ("/delegate", "맡길 거리", "outbox"),
                # DB 플러그인은 `after="/live"` 로 관전 뒤에 든다.
                # 프로젝트(`/projects`)는 메뉴 칸이 없다(이슈 #2348 판 2) — 검색 창과 상세 머리로 들어간다. 주소는 살고
                # 켜짐 묶음은 아래 `GROUP` 이 따로 쥔다. 최근 처리(`/recent`)는 처리된 순으로 흡수됐다(`console.ABSORBED`).
                # 로드맵(`/roadmap`)은 걷혔다(#2348 판 3, U1) — 옛 주소는 `/issues` 로 302 한다.
                ),
    # AI 세션·메모는 이슈 #354 에서 각각 판정·인박스로 흡수됐다. 회의록(`/meetings`)은
    # 플러그인 메뉴로 맨 앞에 든다(판 E) — 끈 설치에서는 하단 탭 「기록」이 `/docs` 로 간다.
    "/docs": (("/docs", "문서", "description"),),
    # 「챙기기」 묶음 — 알림·비서가 그 밑으로 온다(비서는 하단탭에서 내려왔다). 비서(`/assist`)는
    # google 플러그인 메뉴로 알림 뒤에 든다(판 G). 채팅 칸은 없다 — 방 화면은 비서 아래 `/assist/chat` 이다(#2348).
    # 할 일(`/todos`, 이슈 #1478)은 리포트 「당신이 할 일」이 쌓이는 사람 몫 목록이다 — 알림이 지나가는 것이라면
    # 이쪽은 「했다」를 누를 때까지 남는다.
    "/inbox": (("/inbox", "인박스", "inbox"),
               ("/notifications", "알림", "notifications"),
               ("/todos", "할 일", "assignment")),
    # 트랙·세션·실행은 이슈 #354 에서 인박스·판정으로 흡수됐다.
    "/infra": (("/infra", "현황", "monitoring"),
               # 대시보드(이슈 #2386) — 지난 24시간이 평소와 같았는지 견주는 화면이라 현황 바로 뒤다.
               ("/dashboard", "대시보드", "data_saver_off"),
               ("/batch", "배치", "play_circle"),
               # 보관 현황(이슈 #2325) — 정리 잡이 지키는 자리를 보는 화면이라 배치 바로 뒤다.
               ("/retention", "보관 현황", "data_usage"),
               # 저장소(이슈 #20028) — 드물게 열지만 이름으로 찾을 수 있어야 한다. 설정 앞 칸이다(결정 3).
               ("/repos", "저장소", "source"),
               # 규칙(이슈 #20293) — 보는 저장소에서 뜬 세션에 실리는 규칙과 문제. 저장소 바로 뒤다(Git 플러그인 칸이 `after="/repos"` 로
               # 그 사이에 들어 차례는 저장소 · Git · 규칙 · 업데이트 · 설정이다).
               ("/rules", "규칙", "rule"),
               # 업데이트(이슈 #20310, 시안 #20253 판 4 판단 1) — 세 설치 갈래 모두에 서는 버전 화면이라 저장소 뒤·설정 앞이다.
               ("/update", "업데이트", "update"),
               ("/settings", "설정", "build"), ("/keys", "단축키", "keyboard")),
}

# 개인 모드에만 서는 화면(이슈 #1478) — 팀 모드에서는 모집단(`drawer_items`)과 팀 서브탭에서 빠진다. 그래서
# 드로어·레일·`/keys`·팔레트·화면 카드·단축키 칸에 안 서고, 콘솔은 그 주소를 없는 주소로 닫는다
# (`console` 의 개인 전용 경로 갈래). 「내 할 일」은 주인 칸이 없는 개인 허브 목록이라 팀 콘솔에서 열면 남의 할 일을
# 보고 지우게 된다.
PERSONAL_ONLY = frozenset({"/todos"})

# 하위 경로 → 상위 탭. 페이지는 자기 그룹을 알 필요가 없다(active 만 넘긴다).
# **DRAWER_EXTRA 도 여기 든다**(이슈 #412 M4) — 안 들면 그 화면의 `active` 가
# GROUP 밖이라 하단 탭이 아무것도 안 켜지고(test_gitlog·test_ai_sessions 가
# 같은 사고를 두 번 잡았다), 그렇다고 다른 경로를 `active` 로 넘기면 **켜진
# 표식이 거짓말을 한다** — 옛 `/dev`(#748 에서 걷음)가 `active="/code"` 로 서서 서브탭·레일이
# 둘 다 "코드"를 켜고 있었다. 정의가 아래(DRAWER_EXTRA)라 갱신도 그 뒤다.
GROUP = {path: path for path, _l, _i in NAV}
GROUP.update({path: group for group, items in SUBNAV.items()
              for path, _label, _ic in items})
# 메뉴 칸이 없는 화면의 켜짐 묶음(이슈 #2348 판 2) — 프로젝트 화면은 이슈 묶음을 켠다.
GROUP["/projects"] = "/issues"
GROUP["/customers"] = "/issues"     # 고객 하나의 화면(이슈 #20796)
# 토큰 사용량(`/usage`, 이슈 #20436)도 메뉴 칸이 없다 — 켜지는 칸은 `usage_page.home()` 이 고르고(Claude 계정, 없으면 대시보드) 묶음은 시스템이다.
GROUP["/usage"] = "/infra"

# `g` 코드 화면 이동 글자의 공장값(이슈 #349) — 경로는 `drawer_items()` 가 내는
# 것(NAV·SUBNAV·**DRAWER_EXTRA**)이고, **레일에 서는 화면을 늘리면 여기 글자도
# 함께** 올려라(tests/test_keys.py 가
# 전수 대조한다). 영문 소문자(g 제외)·숫자·`,` `.` `;` 한 글자, 화면 간 중복
# 금지. /search 는 SUBNAV 밖(드로어 말미 단독)이라 없다 — 그 키는 `/` 다.
# 저장값(setting 표 hk.map)이 있으면 hotkeys.warm() 이 아래 캐시를 갈아
# 끼운다 — 여기는 공장값이다.
# 플러그인 화면의 글자는 플러그인이 reg.menu(..., hotkey=) 로 낸다(이슈 #929).
# 받는 글자 꼴(`hotkeys.HK_RE` 가 이것을 쓴다).
HK_RE = re.compile(r"^[a-fh-z0-9,.;]$")
HOTKEY_DEFAULTS = {
    # 폰 녹음(#20594 판 4)은 글자 없이 선다 — 폰에서 쓰는 칸이고 소문자·숫자가 다 찼다
    "/app/rec": "",
    # 맡길 거리(#1228) — 소문자는 다 찼다(아래 `/sessions` 주석) — 1급 칸 순서 숫자
    "/delegate": "2",
    "/issues": "i", "/plan": "p",
    # 기술지원(#20243 판단 5)은 글자 없이 선다 — 소문자·숫자가 다 찼다(`2` 는 맡길 거리). 빈 글자 선례는 `/dbbench`.
    "/field": "",
    # 대화(#20544 판단 2)도 글자 없이 선다 — 소문자·숫자가 다 찼다. 빈 글자 선례는 `/field`. 새 대화는 `Shift+N` 이다(`keytable`).
    "/talk": "",
    "/decisions": "u", "/merge": "m",
    # 팀원 요청(#20494 판 2)은 글자 없이 선다 — 소문자·숫자가 다 찼다(아래 `/sessions`·`/update` 주석). 빈 글자 선례는 `/field`.
    "/asks": "",
    "/code": "v", "/live": "w",
    # 세션 목록(#1024)은 `.` — 소문자는 다 찼다(EXT_HOTKEY_DEFAULTS 가 j·k·x, 플러그인이 e·q·t).
    "/sessions": ".",
    # 프로젝트·최근 처리가 메뉴에서 빠지며 놓은 `o`·`a` 는 다른 칸에 다시 주지 않는다(이슈 #2348 판 2).
    # 달력이 빠지며 놓은 `c` 도 그렇다(이슈 #2348 판 3). 로드맵이 놓은 `r` 은 「보는 저장소」 고정 키가 됐다(`HOTKEY_FIXED`, 이슈 #20179 판 4).
    "/docs": "d",
    # 할 일(#1478)은 `3` — 소문자는 다 찼다(사이트 바로가기가 k 를 쓴다). 「챙기기」 묶음의 셋째 칸이다.
    "/inbox": "n", "/notifications": "l", "/todos": "3",
    # 보관 현황(#2325)은 `4` — 소문자는 다 찼다(위 `/sessions` 주석).
    "/infra": "f", "/batch": "b", "/retention": "4",
    # 대시보드(#2386)는 `5` — 소문자는 다 찼다(위 `/sessions` 주석).
    "/dashboard": "5",
    # 저장소(#20028)는 `6` — 소문자는 다 찼다(위 `/sessions` 주석).
    "/repos": "6",
    # 규칙(#20293)은 글자 없이 선다 — 소문자·숫자가 다 찼다(위 `/sessions` 주석). 빈 글자 선례는 `/field`·`/dbbench`.
    "/rules": "",
    # 업데이트(#20310 판단 2)는 글자 없이 선다 — 소문자와 0~6·9 가 찼고 `7`·`8` 은 시험 몫이다. 빈 글자 선례는 `/field`.
    "/update": "",
    # 보여 주는 화면(#20059)은 `0` — 소문자는 다 찼고(위 `/sessions` 주석) `7`·`8` 은 시험이 안 쓰는 글자로 쥐고 있다.
    "/show": "0",
    # 조수(#20111 판 3)는 `9` — 공장값·플러그인·바로가기·사용자의 저장된 표 어디에도 없던 글자다(시안 5절).
    "/secretary": "9",
    "/settings": ",", "/keys": "y",
}

# 화면 칸이 아닌 `g` 글자(이슈 #20179 판 4 작업 7, r1 판단 33·50) — 글자 → 하는 일. 화면으로 가지 않고 그 자리에서 판을 연다(`g r` = 보는
# 저장소 고르개, `web/keys.js` `chord`). 바꿀 수 없다: `hotkeys.validate` 가 이 글자를 쓰는 칸을 거절하고, 적재는 그런 저장값을 미배정으로
# 두고, 플러그인 화면·바로가기 등록도 받지 않는다. `/keys` 에는 읽기만 하는 줄로 선다.
HOTKEY_FIXED = {"r": "보는 저장소"}

# 메뉴에서 빠진 칸이 놓은 글자 → 갈 곳(#20145 판 2 판단 22). 「지금」(`/`)의 `h` 는 이슈로 간다 — 손가락 기억을 살린다.
# 놓은 글자는 다른 칸에 다시 주지 않는다(위 `o`·`a`·`c` 와 같다). 키 스크립트의 `data-hk-old` 로 실려
# `web/keys.js` 의 `chord` 가 그 글자를 가진 칸이 없을 때만 읽는다 — 사람이 그 글자를 다른 칸에 주었으면 그 칸이 먼저다.
# 내 요청 화면(`/requests`)의 `1` 은 그 화면을 흡수한 자리 — 「내 요청」 칩을 켠 이슈 목록으로 간다(이슈 #20558).
HOTKEY_RETIRED = {"h": "/issues", "1": "/issues?asked=1"}


# 프로세스 캐시(스펙 D5) — page() 는 DB 를 안 연다. 초기값은 공장값·켬이고
# hotkeys.warm() 이 콘솔 기동·/keys/save 직후 통째로 갈아 끼운다(dict 교체,
# 부분 갱신 없음 — ThreadingHTTPServer 아래서도 반쯤 바뀐 표를 읽지 않는다).
_HK = {"map": dict(HOTKEY_DEFAULTS), "on": True, "promo": True}


def hotkeys():
    """경로→글자. 없는 경로는 배지·코드 대상이 아니다. 요청의 사람 몫이 덮여 있으면 그것이 먼저다(`bind_request_hotkeys`)."""
    mine = getattr(_REQ, "hk", None)
    return mine["map"] if mine else _HK["map"]


def hotkeys_on():
    mine = getattr(_REQ, "hk", None)
    return mine["on"] if mine else _HK["on"]


def hotkeys_promo():
    """익히기 알림 켬(#2345 판단 16·49) — 끄면 키 스크립트에 `data-promo="0"` 이 붙고 keys.js 가 알림을 안 띄운다."""
    mine = getattr(_REQ, "hk", None)
    return (mine or _HK).get("promo", True)     # promo 칸이 없는 표(옛 꼴로 갈아 끼운 캐시)는 켬


def hk_old_json():
    """키 스크립트의 `data-hk-old` 값 — 메뉴에 칸이 없을 때 글자가 갈 곳 → 접두 붙은 주소(JSON). 주소는 `addr` 로 짓는다(글자로 박지 않는다).
    놓은 글자에 조수 글자를 더한다 — 머리 「조수」 단추는 메뉴에서 조수 칸을 숨겨도 서고 그 툴팁과 `?` 목록이 이 글자를 알려 주므로, 칸이 없어도
    들어야 한다(이슈 #20278)."""
    old = dict(HOTKEY_RETIRED)
    sec = hotkeys().get(SECRETARY_PATH, "")
    if sec:
        old[sec] = SECRETARY_PATH
    return json.dumps({k: addr(p) for k, p in old.items()}, ensure_ascii=False, sort_keys=True)


def bind_request_hotkeys(mapping, on=True, promo=True):
    """이 요청(스레드)이 보는 단축키를 사람 몫으로 덮는다 — 팀 모드는 단축키가 사람마다라 프로세스 캐시 하나로는
    못 담는다. 요청이 끝나면 `clear_request_hotkeys`. 개인 모드는 이 길을 안 탄다(프로세스 캐시 그대로)."""
    _REQ.hk = {"map": dict(mapping), "on": bool(on), "promo": bool(promo)}


def clear_request_hotkeys():
    _REQ.hk = None


def bind_request_view(st):
    """이 요청(스레드)이 보는 보기 설정(이슈 #20317) — `view.state` 의 dict, 또는 그것을 돌려주는 인자 없는 함수(처음
    `request_view` 가 부를 때 한 번 읽는다 — 문서를 안 그리는 요청은 DB 를 안 연다). 요청이 끝나면 `clear_request_view`."""
    _REQ.view = st


def clear_request_view():
    _REQ.view = None


def request_view():
    """이 요청의 보기 값 — 묶인 값이 없거나 읽기가 실패하면 공장값(`view.factory`). 화면은 늘 뜬다."""
    st = getattr(_REQ, "view", None)
    if callable(st):
        try:
            st = st()
        except Exception:  # noqa: BLE001 — 보기 값 때문에 화면이 서면 안 된다
            st = None
        st = st if isinstance(st, dict) else view.factory()
        _REQ.view = st
    return st if isinstance(st, dict) else view.factory()


def set_hotkeys(mapping, on=True, promo=True):
    global _HK
    _HK = {"map": dict(mapping), "on": bool(on), "promo": bool(promo)}


# 따로 창(이슈 #20297) — 머리 「따로 열기」 단추 켬과 창 크기. 단축키와 같은 꼴의 프로세스 캐시다(page() 는 DB 를 안 연다):
# `desk.warm_popout` 이 콘솔 기동·짓기 프로세스 기동·설정 저장 뒤 통째로 갈아 끼우고, 짓기 프로세스는 ctx `shell.popout` 으로 따라온다.
# 크기 표는 `web/popout.js` 의 `SIZES` 와 같은 값이다.
POPOUT_SIZES = {"narrow": (560, 860), "mid": (960, 860), "wide": (1280, 900)}
_POP = {"btn": True, "size": "mid", "code": True, "link": True}


def set_popout(btn, size, code="window", link="window"):
    """캐시를 갈아 끼운다 — 표 밖 크기는 보통(`mid`). `code` 는 파일 링크를 여는 꼴(`desk.code_open`, 이슈 #20581),
    `link` 는 새 창으로 여는 화면 링크의 꼴(`desk.link_open`, 이슈 #20665) — 둘 다 `page` 만 끔이다."""
    global _POP
    _POP = {"btn": bool(btn), "size": size if size in POPOUT_SIZES else "mid", "code": code != "page", "link": link != "page"}


def popout_btn_on():
    return _POP["btn"]


def popout_size():
    return _POP["size"]


def code_window_on():
    """파일 링크를 따로 창으로 여나(이슈 #20581)."""
    return _POP["code"]


def link_window_on():
    """새 창으로 여는 관제소 화면 링크를 따로 창으로 여나(이슈 #20665)."""
    return _POP["link"]


def popout_shell():
    """미리 짓기 문맥(`console.target_ctx` 의 `shell.popout`)에 싣는 값."""
    return dict(_POP)


# 데스크톱 창을 여는 꼴(이슈 #20433) — `tabs`(탭 여럿, 탭 줄이 있는 셸) | `single`(한 화면씩, 칸 하나 셸). 같은 꼴의 프로세스 캐시다: `desk.warm_window` 가 콘솔
# 기동과 설정 저장 뒤에 갈아 끼운다. 읽는 것은 셸의 꼴(`desk.render_shell` 의 `solo` 기본값)과 칸 문서 머리의 조수 단추(`page` 의 `sec_top`)고, 뒤엣것은 미리 지은 문서에 박히므로 짓기 ctx(`console.target_ctx` 의 `shell.deskwin`)가 싣는다. 셸을 낼지(`desk.wants_shell`·`desk.boot_wanted`)는 이 값을 보지 않는다.
_DESK_WINDOW = "tabs"


def set_desk_window(v):
    """캐시를 갈아 끼운다 — 모르는 값은 공장값(`tabs`)."""
    global _DESK_WINDOW
    _DESK_WINDOW = "single" if v == "single" else "tabs"


def desk_window():
    return _DESK_WINDOW


# 폰 하단 오른쪽 끝 단추에 둔 것(이슈 #20544) — `secretary`(조수) | `chat`(대화). 같은 꼴의 프로세스 캐시다: `phoneslot` 이 콘솔 기동, 설정 저장,
# `POST /talk/slot` 뒤에 갈아 끼운다. 읽는 것은 `sec_html` 하나고 미리 지은 문서에 박히므로 짓기 ctx(`shell.slot`)가 싣는다.
PHONE_SLOTS = ("secretary", "chat", "field")       # 조수·대화·지원(이슈 #20564 판단 U2)
_PHONE_SLOT = PHONE_SLOTS[0]


def set_phone_slot(v):
    """캐시를 갈아 끼운다 — 모르는 값은 공장값(`secretary`)."""
    global _PHONE_SLOT
    _PHONE_SLOT = v if v in PHONE_SLOTS else PHONE_SLOTS[0]


def phone_slot():
    return _PHONE_SLOT


# 켜진 하단 탭을 다시 누르면(이슈 #20564 판단 18) — `view`(화면 안 보기 바꾸기) | `top`(맨 위로만). 설정 `nav.retap`(사람 값)의 같은 꼴 캐시:
# `phoneslot.warm` 이 기동·설정 저장 뒤에 갈아 끼우고 짓기 ctx(`shell.retap`)가 실어 나른다. 읽는 곳은 `_team_nav` 의 `<nav data-retap>` 하나다.
NAV_RETAPS = ("view", "top")
_NAV_RETAP = NAV_RETAPS[0]


def set_nav_retap(v):
    """캐시를 갈아 끼운다 — 모르는 값은 공장값(`view`)."""
    global _NAV_RETAP
    _NAV_RETAP = v if v in NAV_RETAPS else NAV_RETAPS[0]


def nav_retap():
    return _NAV_RETAP


# 하단 「검색」 칸을 누르면(이슈 #20619) — `screen`(이 화면 필터 먼저, 한 번 더 누르면 통합 검색) | `all`(바로 통합 검색, 공장값 — 이슈 #20646). 설정 `nav.find`
# (사람 값)의 같은 꼴 캐시이고 읽는 곳은 `_team_nav` 의 `<nav data-find>` 하나다(web/findpress.js 가 그 값을 본다).
NAV_FINDS = ("screen", "all")
NAV_FIND_FACTORY = "all"
_NAV_FIND = NAV_FIND_FACTORY


def set_nav_find(v):
    """캐시를 갈아 끼운다 — 모르는 값은 공장값(`all`)."""
    global _NAV_FIND
    _NAV_FIND = v if v in NAV_FINDS else NAV_FIND_FACTORY


def nav_find():
    return _NAV_FIND


# 폰의 부하(이슈 #20679, 띠 #20769, PC 여럿 #20848) — `load` 는 어디에 서나(`FAB_LOADS`: 위 띠 `top` | 아래 띠 `bot` | 위아래 `both` | 위 띠와 ＋ 고리 `topfab` |
# 셋 다 `all` | 고리만 `fab` | `off`. 자리 표는 web/fabload.js `seats`), `breath`(넘을 때 알리기)와 `users`(판에 많이 쓰는 것)는 `"1"`|`"0"`, `pcs`(PC 가 여럿일 때 띠 꼴)는 `FAB_PCS`: 나란히 `side` | 겹 `lay` | 관제소 PC 만 `one`. 설정 `fab.load`·`fab.breath`·`fab.users`·`fab.pcs`(사람 값)의 같은 꼴 캐시이고 짓기 ctx 의 `shell.fab` 이 실어 나른다.
FAB_LOADS = ("top", "bot", "both", "topfab", "all", "fab", "off")     # 맨 앞이 공장값
FAB_PCS = ("side", "lay", "one")                                     # 맨 앞이 공장값
_FAB = {"load": "top", "breath": "1", "users": "1", "pcs": "side"}


def _on(v):
    """켬·끔 → `"1"`·`"0"` — `defaults.get` 은 켬·끔 칸을 bool 로, 고르기 칸을 글자로 낸다. 모르는 값은 공장값(켬)."""
    return "0" if v is False or v == "0" else "1"


def set_fab(load, breath, users, pcs=None):
    """캐시를 갈아 끼운다 — 모르는 값은 공장값."""
    global _FAB
    _FAB = {"load": load if load in FAB_LOADS else FAB_LOADS[0], "breath": _on(breath), "users": _on(users),
            "pcs": pcs if pcs in FAB_PCS else FAB_PCS[0]}


def fab_shell():
    return dict(_FAB)


def loadstrip_html():
    """폰 부하 띠(이슈 #20769) — 위와 아래 두 요소를 감춘 채 싣고 web/loadstrip.js 가 class 와 값만 바꾼다. 단계 껍데기(`stageshell`)와
    껍데기를 끈 폰 문서(`fab_html` 끝)가 같은 글자를 싣는다. 설정은 위 요소의 `data-load`·`data-breath`·`data-pcs`(`fab_shell`)다."""
    f, cells = fab_shell(), "<i></i>" * 8
    body = f'<span class="lsc">{cells}</span><i class="ls1"></i><i class="ls2"></i>'
    return (f'<div class="loadstrip" id="sg-load" data-at="top" role="img" aria-hidden="true" data-load="{f["load"]}" data-breath="{f["breath"]}" data-pcs="{f["pcs"]}" hidden>{body}</div>'
            f'<div class="loadstrip" data-at="bot" role="img" aria-hidden="true" hidden>{body}</div>')


# 하단 칸의 보기 목록(이슈 #20564 공통 약속) — 정본은 여기 하나다. 보기 줄을 가진 화면 모듈이 실릴 때 `set_nav_views(경로, rows)` 로 등록하고,
# `_team_nav` 가 그 칸에 `data-views` 로 싣는다(길게 누르면 고르개, 켜진 칸을 다시 누르면 다음 보기). `rows` 는 `(앱 주소, 이름)` 튜플의
# 차례이거나 그것을 내는 함수(`/plan` 처럼 등록부에서 늦게 정해지는 화면). 앱 주소는 접두 없는 콘솔 경로고 접두는 `addr` 가 붙인다.
_NAV_VIEWS = {}


def set_nav_views(path, rows):
    """`path` 칸의 보기 목록을 등록한다 — 같은 경로를 다시 등록하면 갈아 끼운다."""
    _NAV_VIEWS[path] = rows


def nav_views(path):
    """`path` 칸의 보기 `[(앱 주소, 이름), …]` — 등록이 없거나 함수가 던지거나 둘보다 적으면 빈 목록(보기를 고를 까닭이 없다).
    칸 하나의 실패가 하단 줄 전체를 못 짓게 하지 않는다."""
    rows = _NAV_VIEWS.get(path)
    if rows is None:
        return []
    try:
        rows = [(str(a), str(n)) for a, n in (rows() if callable(rows) else rows)]
    except Exception:       # noqa: BLE001 — 등록 함수는 화면 모듈 것이다. 어떤 실패든 이 칸만 보기 없이 둔다
        return []
    return rows if len(rows) >= 2 else []


# 대화 면(`/issues/<번호>/talk`, 조수 대화 `/secretary/<번호>`) — 자기 머리 단추(`talkview._win_html`)가 있어 공용 「따로 열기」를 그리지 않고,
# 창 이름은 종전 `wd-talk-<번호>` 그대로다. `web/popout.js` 의 `TALK` 와 같은 꼴(fullmatch).
_TALK_PATH_RE = re.compile(r"/(?:issues/\d+/talk|secretary/\d+)")
# 칸·단계·셸 표지 — 따로 창은 셋 다 아니다. `nx` 는 한 번 보이는 토스트 표식이라 따로 창에 다시 띄우지 않고 받은 값을 되울리지도 않는다
_POPOUT_DROP = ("wdslot", "wdstage", "desk", "stage", "nx")


def popout_href(path_qs):
    """따로 창 주소(이슈 #20297) — 앱 경로 + 질의(접두 없음 — 그리는 자리가 `url` 로 붙인다). 칸·단계·셸 표지와 토스트 표식(`_POPOUT_DROP`)을 떼고
    `chrome=0` 을 끝에 더한다(이미 있으면 그 자리 그대로). 조각은 버린다. `web/popout.js` `pure.popHref` 와 같은 규칙이다."""
    path, _q, query = path_qs.partition("#")[0].partition("?")
    out, has = [], False
    for part in query.split("&"):
        if not part:
            continue
        k = urllib.parse.unquote_plus(part.partition("=")[0])
        if k in _POPOUT_DROP:
            continue
        if k == "chrome":
            if not has and part == "chrome=0":
                has = True
                out.append(part)
            continue
        out.append(part)
    if not has:
        out.append("chrome=0")
    return f"{path}?{'&'.join(out)}"


def popout_name(path):
    """따로 창 이름 — 같은 화면은 같은 창(다시 누르면 다시 싣지 않고 앞으로만 온다, `wdPopout.open`). 대화 면은 `wd-talk-<번호>`,
    이슈 상세는 `wd-pop-i<번호>`, 화면 열쇠(`desk.screen_key`)가 있으면 `wd-pop-<열쇠>`, 없으면(첨부·리포트·메뉴 밖) `wd-pop-<경로>` —
    뒤의 글은 영숫자 밖 연속을 `-` 하나로 바꾸고 양끝 `-` 를 뗀다. `web/popout.js` `pure.name` 과 같은 규칙이다."""
    import desk        # 함수 안 — desk 가 이 모듈을 싣는다(`_stage` 와 같은 꼴)
    path = re.split(r"[?#]", path or "", maxsplit=1)[0]
    if _TALK_PATH_RE.fullmatch(path):
        return "wd-talk-" + re.search(r"\d+", path).group(0)
    key = desk.screen_key(path, [p for p, _l, _i in desk.menu_rows()])
    if key == "issue":
        m = re.fullmatch(r"/issues/(\d+)", path)
        if m:
            return "wd-pop-i" + m.group(1)
        key = None          # 이슈 둘레(#20806) — 이슈의 창과 같은 이름이면 하나가 다른 하나를 바꿔 싣는다
    return "wd-pop-" + re.sub(r"[^A-Za-z0-9]+", "-", key or path).strip("-")


# 요청 컨텍스트(spec §3) — 패널(iframe) 안 화면은 드로어·탭·FAB 없이 그린다. 신호는 요청
# 쿼리 `chrome=0` 하나고, console 의 do_GET/do_POST 가 **요청마다** set_chrome 을 부른다
# (기본 True 로 리셋 — 스레드가 재사용돼도 앞 요청의 값이 안 남는다). ThreadingHTTPServer
# 라 스레드 지역이다 — 모듈 전역이면 동시 요청 사이로 샌다. 관제소는 https 라(#732) 브라우저가
# `Sec-Fetch-Dest` 를 싣지만, 패널은 그 머리로 가르지 않는다: 같은 iframe 이 패널(`chrome=0`)일
# 수도 칸(`wdslot=1`)일 수도 있어 머리 하나로는 둘을 못 가른다 — 쿼리가 신호다. 머리는 열람 세기
# (`next_action.human_get`)와 셸 문서 내기(`desk.wants_shell`)만 읽는다.
_REQ = threading.local()


def set_chrome(on):
    _REQ.chrome = bool(on)


# 칸 모드 질의 이름(이슈 #20088). `slot` 이 아니다 — home 플러그인의 `slot-down` 이 `slot`(JVM 슬롯
# 번호)을 `/confirm`·`/op` 매개변수로 쓴다. console 들머리가 읽고 라우팅 전에 떼어 낸다(라우트는 이 키를 못 본다).
SLOT_PARAM = "wdslot"
# 이슈 창·따로 창 안 이슈 문서 표지(이슈 #20445) — `wdslot` 처럼 들머리가 읽고 라우팅 전에 떼어 낸다. 떼므로 미리 지은 판(꼴 `"iwin"`)이 쓰인다.
IWIN_PARAM = "wdiw"


def set_slot(on):
    """칸 모드(이슈 #20088) — 한 창 여러 칸 셸의 칸(iframe) 안 문서. 쿼리 `wdslot=1` 이 켠다. console 의 do_GET/do_POST 가
    `set_chrome` 옆에서 요청마다 덮어쓴다(기본 끔 — 스레드가 재사용돼도 앞 요청의 값이 안 남는다)."""
    _REQ.slot = bool(on)


def slot_on():
    """칸 모드인가 — 요청 밖이면 False."""
    return getattr(_REQ, "slot", False)


# 폰 단계 이동(이슈 #20200 판 2)의 두 표지 — 칸 문서 `wdstage=1`(껍데기의 칸 iframe 안 문서), 껍데기 `stage=1`. `wdslot` 에 얹지 않는다:
# 데스크톱 칸은 FAB·시트·당기기·드로어를 빼고 CSS 폭을 레일만큼 옮기는데 폰 칸은 그것들을 남기고 폭을 그대로 둔다. 들머리가 판정 뒤
# 질의에서 떼어 라우트는 두 이름을 못 본다(`wdslot`·`desk` 와 같다).
STAGE_PARAM = "wdstage"
STAGE_SHELL_PARAM = "stage"


def set_stage_slot(on):
    """단계 칸 문서(이슈 #20200 판 2) — 질의 `wdstage=1` 이 켠다. `set_slot` 꼴로 console 의 do_GET/do_POST 가 요청마다 덮어쓴다."""
    _REQ.stage = bool(on)


def stage_slot_on():
    """단계 칸 문서인가 — 요청 밖이면 False."""
    return getattr(_REQ, "stage", False)


def set_desk_boot(on):
    """첫 진입 갈아타기 부트(`web/deskboot.js`)를 이 화면 머리에 실을지(이슈 #20088 판단 35). 서버가 요청 머리로 정한다
    (`desk.boot_wanted` — 주소에 `desk=1` 없는 `Sec-CH-UA-Mobile: ?0`). 폰·힌트 없는 요청은 끔이라 바이트가 그대로다."""
    _REQ.desk_boot = bool(on)


def desk_boot_on():
    return getattr(_REQ, "desk_boot", False)


def add_desk_boot(html):
    """부트 없이 그린 화면에 부트를 끼운다 — 자리는 `page` 가 놓는 자리(내비 접기 부트 바로 앞) 그대로라 켜고 그린 것과 바이트가 같다.
    미리 지은 판(#20060)을 데스크톱 첫 진입과 사외 길에도 내는 길이다. 크롬 없는 문서엔 그 자리가 없어 그대로 낸다."""
    at = f'<script src="{addr(NAVFOLD_BOOT_URL)}"></script>'
    return html.replace(at, f'<script src="{addr(DESKBOOT_URL)}"></script>{at}', 1)


def set_stage_boot(on):
    """폰 단계 갈아타기 부트(`web/stageboot.js`, 이슈 #20200 판 2)를 이 화면 머리에 실을지. 서버가 요청으로 정한다
    (`stageshell.boot_wanted` — 사내는 쿠키가 정확히 `wd_stage=0` 이 아니면, 사외 길은 크롬 문서마다). 끈 사내 화면은 끔이라 바이트가 그대로다."""
    _REQ.stage_boot = bool(on)


def stage_boot_on():
    return getattr(_REQ, "stage_boot", False)


def add_stage_boot(html):
    """부트 없이 그린 화면에 폰 단계 부트를 끼운다 — 자리는 `page` 가 놓는 자리(내비 접기 부트 바로 앞, 데스크톱 부트가 있으면 그 뒤)
    그대로라 켜고 그린 것과 바이트가 같다. 미리 지은 판(#20060)에 싣는 길이다. 크롬 없는 문서엔 그 자리가 없어 그대로 낸다."""
    at = f'<script src="{addr(NAVFOLD_BOOT_URL)}"></script>'
    return html.replace(at, f'<script src="{addr(STAGEBOOT_URL)}"></script>{at}', 1)


def set_request_path(path):
    """요청 주소의 경로(접두 뗀 콘솔 안 경로, 질의 없음) — console 의 do_GET/do_POST 가 요청마다 심는다(스레드가 재사용돼도
    앞 요청 값이 안 남게 늘 덮어쓴다). 서브탭 `aria-current` 가 「이 쪽」과 「이 쪽이 든 자리」를 가르는 데 쓴다(`_subchip`)."""
    _REQ.path = path


def _popout_link(attrs, inner):
    """지금 화면을 따로 창으로 여는 링크(`web/popout.js`). 설정에서 껐거나 제 단추가 있는 대화 면이면 빈 글."""
    rp = request_path()
    if not popout_btn_on() or rp is None or _TALK_PATH_RE.fullmatch(rp):
        return ""
    to = popout_href(rp + (("?" + request_query()) if request_query() else ""))
    return f'<a href="{esc(url(to))}" target="{esc(popout_name(rp))}" data-popout data-size="{esc(popout_size())}"{attrs}>{inner}</a>'


def popout_item():
    """도구줄 ⋯ 의 「따로 열기」 — 폰에는 따로 창이 없어 걷는다."""
    return _popout_link(' class="mi" data-in-acts', "따로 열기") if chrome_on() else ""


def request_path():
    """`set_request_path` 가 심은 경로 — 요청 밖이면 None."""
    return getattr(_REQ, "path", None)


def chrome_on():
    return getattr(_REQ, "chrome", True)


def set_scope(scope, peek):
    """이 요청의 보는 저장소(이슈 #20179 판 4) — console 의 do_GET/do_POST 가 들머리(`_bind_scope`)에서 요청마다 덮어쓴다.
    `scope` 는 기기가 기억한 범위 키(None = 전체), `peek` 는 주소 `?repo=` 의 잠시 보기(None = 없음, 「전체」는 `scope.PEEK_ALL`).
    스레드 지역이라 동시 요청이 서로의 범위를 못 본다."""
    _REQ.scope = scope
    _REQ.peek = peek


def clear_scope():
    """요청 끝(`finally`)에 지운다 — 요청 밖에서 그리는 시험·도구와 같은 스레드의 다음 요청에 앞 범위가 안 샌다."""
    _REQ.scope = None
    _REQ.peek = None
    _REQ.query = ""
    _REQ.relay_fill = False


def set_relay_fill(on):
    """사외 길 GET 문서의 범위를 질의가 아니라 같은 출처 `Referer` 로 정했나(이슈 #20179 판 6 작업 2 고침 2, `scope.relay_tab`) — console 의
    들머리(`_bind_scope`)가 요청마다 덮어쓰고 `clear_scope` 가 지운다. 참이면 `relay_doc_attrs` 가 `data-relay-fill` 을 단다."""
    _REQ.relay_fill = bool(on)


def relay_fill_on():
    return getattr(_REQ, "relay_fill", False)


_RELAY_SCOPE_AT = re.compile(r'(<html\b[^>]*? data-relay-scope="[^"]*")(?! data-relay-fill)')


def add_relay_fill(html):
    """fill 없이 그린 사외 길 문서에 ` data-relay-fill` 을 끼운다(최종 리뷰 I-1) — 자리는 `relay_doc_attrs` 가 놓는 자리(`data-relay-scope` 바로 뒤)
    그대로라 켜고 그린 것과 바이트가 같다. 미리 지은 판(#20060)은 짓기 프로세스가 요청 지역 값 `relay_fill` 을 모른 채 그려서, 들머리가 Referer 로
    범위를 정한 요청이면 `console._target_body` 가 부트처럼 이것으로 끼운다. 표지가 없는 문서(쿠키 길)·이미 단 문서는 그대로다."""
    return _RELAY_SCOPE_AT.sub(r"\1 data-relay-fill", html, count=1)


def set_request_query(query):
    """요청 주소의 질의 글(`?` 뒤, 풀지 않은 그대로) — console 의 들머리(`_bind_scope`)가 요청마다 덮어쓰고 `clear_scope` 가 지운다. 잠시 보기 띠의
    「바꾸기」(지금 주소)·「돌아가기」(지금 주소에서 `repo=` 만 뺀 것)가 쓴다(이슈 #20179 판 4 작업 8)."""
    _REQ.query = query or ""


def request_query():
    """`set_request_query` 가 심은 질의 글 — 요청 밖이면 빈 글."""
    return getattr(_REQ, "query", "") or ""


def scope():
    """기기가 기억한 보는 저장소 — 범위 키(등록 키·`repos.NO_REPO`·「안 정함」 빈 글), 전체면 None. 요청 밖이면 None.
    숫자(메뉴 배지·표시줄)는 늘 이 값을 따른다(판단 47) — 잠시 보기를 따르지 않는다."""
    return getattr(_REQ, "scope", None)


def peek():
    """이 화면만 잠시 보는 범위(주소 `?repo=`) — 없으면 None, 있으면 범위 키 또는 `scope.PEEK_ALL`(잠시 전체). 기억한 값과 같은 값은
    들머리가 없음으로 접는다."""
    return getattr(_REQ, "peek", None)


def shown_scope():
    """지금 화면이 거를 범위 — 잠시 보기가 이긴다. 범위 키, 전체면 None. 본문(이슈·결정·머지 큐)은 이 값으로 거르고 숫자는 `scope()` 다."""
    p = peek()
    if p is None:
        return scope()
    return None if p == _scope.PEEK_ALL else p


def with_peek(href):
    """주소에 지금 화면의 잠시 보기(`repo=` 낱말)를 잇는다 — 잠시 보기가 없으면 그대로(이슈 #20179 판 4 작업 4). 서버가 그리는 조각 주소가
    그 화면의 범위를 받게 한다. 기억한 범위는 쿠키라 브라우저가 저절로 싣는다."""
    p = peek()
    word = None if p is None else peek_word(p)
    if word is None:
        return href
    return href + ("&" if "?" in href else "?") + "repo=" + urllib.parse.quote(word, safe="")


# ── 잠시 보기 띠·따라가지 않는 화면 줄(이슈 #20179 판 4 작업 8 — r1 판단 24·26·47·48·49, r2 판단 66·67·72·81) ─────────────
# 따라가는 화면 — 본문이 보는 저장소로 걸러지는 화면. `web/scope.js` 의 `FOLLOW` 와 같은 목록이다(시험이 맞춘다).
SCOPE_FOLLOW = _scope.FOLLOW      # 정본은 scope(플러그인 SKIP 거절이 같이 읽는다 — `scope.check_prefix`)


def _follow_family(path):
    """따라가는 화면이거나 그 아래 하나를 여는 화면(이슈 정보·대화·리포트, 게이트 기록) — 잠시 보기 띠가 서는 자리(판단 48: 잠시 본 목록에서
    연 이슈 정보에도 남는다)."""
    return any(path == p or path.startswith(p + "/") for p in SCOPE_FOLLOW)


def peek_here():
    """이 화면에 띠를 세울 잠시 보기 — `peek()` 가 있고 따라가는 화면(과 그 아래)일 때만, 아니면 None. 따라가지 않는 화면의 `?repo=` 는 본문을
    바꾸지 않아 띠가 서면 거짓말이다. 요청 밖(경로가 없다)도 None 이다."""
    p, path = peek(), request_path()
    if p is None or path is None or not _follow_family(path):
        return None
    return p


def peek_word(p):
    """잠시 보기 값(범위 키·`scope.PEEK_ALL`) → 주소 낱말."""
    return _scope.ALL if p == _scope.PEEK_ALL else _scope.word_of(p)


def peek_name(p):
    """잠시 보기 값 → 사람이 읽는 이름(「전체」 포함)."""
    return _scope.name(None if p == _scope.PEEK_ALL else p)


def ro(name):
    """이름 뒤 조사 「로/으로」 — 받침이 있는 한글(ㄹ 받침 빼고)로 끝나면 「으로」(「안 정함으로」·「저장소 없음으로」), 그 밖은 「로」(「관제소로」·
    「EdgeSquare로」·「전체로」)."""
    last = (name or "")[-1:]
    if "가" <= last <= "힣":
        jong = (ord(last) - 0xAC00) % 28
        if jong and jong != 8:
            return name + "으로"
    return name + "로"


def here_url(*, drop_peek=False):
    """지금 화면의 콘솔 안 주소(접두 없음 — 쓰는 쪽이 `addr` 로 잇는다) — 질의는 그대로, `drop_peek` 이면 `repo=` 만 뺀다. 요청 밖이면 빈 글."""
    path = request_path()
    if path is None:
        return ""
    q = request_query()
    if drop_peek:
        q = urllib.parse.urlencode([(k, v) for k, v in urllib.parse.parse_qsl(q, keep_blank_values=True) if k != "repo"])
    return path + ("?" + q if q else "")


def scope_to_attrs(word, token=None):
    """누르면 보는 저장소를 `word` 로 바꾸는 링크의 속성(받는 스크립트는 `web/scope.js` 의 `a[data-scope-to]`). 토큰은 `token`, 없으면 이 쪽의
    폼 토큰이다. `flow_view.scope_to` 도 이 꼴을 쓴다(잠시 보기 동안 빈 글인 것만 그쪽 몫이다).
    `data-scope-label` 은 바꿀 범위의 이름이다 — 누름이 `wd:scope` 로 셸에 알릴 때 다른 칸이 그 이름으로 따라간다(판 6 작업 3 고침). 이름이
    `data-scope-name` 이 아닌 것은 그 속성이 「범위를 바꾸면 이름을 갈 자리」 표지라(`web/scope.js` `rename`) 링크 글이 덮이기 때문이다."""
    name = _scope.name(None if word == _scope.ALL else "" if word == _scope.UNDECIDED else word)
    return (f' data-scope-to="{esc(word)}" data-scope-url="{esc(addr("/scope"))}"'
            f' data-scope-token="{esc(_page_token() if token is None else token)}" data-scope-label="{esc(name)}"')


def peek_band():
    """잠시 보기 띠(판단 24·47·72·81) — 잠시 본 범위와 기억한 범위를 다 적고(숫자는 기억한 값 기준이라 띠가 그것을 말한다), 「X로 바꾸기」
    (`POST /scope` 뒤 `repo=` 를 뺀 주소 — 셸 스크립트, 스크립트가 없거나 못 바꾸면 지금 주소 그대로)와 「Y로 돌아가기」(지금 주소에서 `repo=` 만
    뺀 링크). `Esc` 도 돌아가기다(`web/scope.js`). 띠가 없으면 빈 글.
    사외 길은 중계가 쿠키를 떼 `POST /scope` 가 409 라 「바꾸기」가 같은 주소를 다시 실을 뿐이다 — 단추를 걷고 「돌아가기」만 둔다. 판 6 부터
    사외 길의 `repo=` 는 탭의 기억이라(`scope.entry`) 잠시 보기가 서지 않아 이 갈래에 닿는 요청은 없다 — 요청 값을 손으로 심은 그리기만 닿는다."""
    p = peek_here()
    if p is None:
        return ""
    pname, mine = peek_name(p), _scope.name(scope())
    keep = ("" if config.request_is_relay() else
            f'<a class="btn ghost" href="{esc(addr(here_url()))}"{scope_to_attrs(peek_word(p))}>{esc(ro(pname))} 바꾸기</a>')
    return (f'<div class="pkband" role="status" data-peek-band>{icon("source")}'
            f'<span class="pkt"><b>{esc(pname)}</b> 일을 이 화면에서만 보는 중이다. 이 기기가 기억한 저장소는 <b>{esc(mine)}</b> 그대로이고 '
            f'메뉴 숫자도 그 기준이다.</span>'
            f'<span class="pkbs">{keep}'
            f'<a class="btn ghost" href="{esc(addr(here_url(drop_peek=True)))}" data-peek-drop>{esc(ro(mine))} 돌아가기</a></span></div>')


def peek_tag():
    """쪽 제목 옆 「X · 잠시 보기」(판단 81) — 데스크톱 몫(`data-pc`, 폰은 띠가 바로 아래다). 띠가 없으면 빈 글."""
    p = peek_here()
    if p is None:
        return ""
    return f'<span class="ptag" data-pc data-peek-only>{icon("visibility")}{esc(peek_name(p))} · 잠시 보기</span>'


def peek_rail():
    """레일 고르개 아래 「이 화면만 X」(판단 81) — 고르개(기억한 값) 뒤·「다른 저장소」 줄 앞, CSS `order:1` 로 아래 줄."""
    p = peek_here()
    if p is None:
        return ""
    return f'<div class="dpeek" data-peek-only>{icon("visibility")}이 화면만 {esc(peek_name(p))}</div>'


def relay_doc_attrs():
    """`<html>` 의 사외 길 표지 `data-relay-scope="<낱말>"`(이슈 #20179 판 6 작업 2, r1 판단 52) — 그 탭이 기억한 범위의 낱말(「전체」는 `all`).
    `web/scope.js` 가 이것을 보고 고르면 주소의 `repo=` 를 갈고, 같은 출처 링크·GET 폼·GET `fetch` 모두에 그 값을 잇는다. 사외 길이 아니면 빈 글 —
    사내 화면은 글자 하나까지 종전과 같다. 사외 길의 기억은 주소 `repo=` 다(`scope.entry`).
    범위를 질의가 아니라 Referer 로 정한 GET 문서면 ` data-relay-fill` 도 단다(고침 2) — `web/scope.js` 가 실리자마자 그 범위를 제 주소에
    적는다(`replaceState`, `repo=` 를 다른 뜻으로 읽는 경로는 `wdscope=`). 그래야 그 화면의 POST·뒤로 가기가 낡은 Referer 대신 주소를 본다.
    플러그인이 `repo=` 를 다른 뜻으로 읽는 경로를 더했으면(`reg.scope_skip` → `scope.plugin_other_repo`) ` data-relay-skip="<접두 …>"` 도 단다 —
    브라우저 SKIP 목록에 더해진다(판 6 작업 3 고침)."""
    if not config.request_is_relay():
        return ""
    fill = " data-relay-fill" if relay_fill_on() else ""
    more = _scope.plugin_other_repo()
    skip = f' data-relay-skip="{esc(" ".join(more))}"' if more else ""
    return f' data-relay-scope="{esc(_scope.word_of(scope()) or _scope.ALL)}"{fill}{skip}'


def peek_doc_attrs():
    """`<html>` 의 잠시 보기 표지 — `data-peek`(이름, 상태 표시줄 첫 칸이 읽는다 — `web/statusbar.js`)와 `data-peek-word`(낱말, `web/scope.js` 가
    목록 링크에 잇고 `Esc`·고르개 고름에서 뺀다). 띠가 없으면 빈 글."""
    p = peek_here()
    if p is None:
        return ""
    return f' data-peek="{esc(peek_name(p))}" data-peek-word="{esc(peek_word(p))}"'


def foreign_head(iscope, iid):
    """이슈 정보·대화 면의 범위 밖 머리(판단 49) — 이슈 범위(`repos.scope_of`) ≠ 보이는 범위이고 보이는 범위가 「전체」가 아닐 때
    「이 이슈는 X 일이다 · 보는 저장소(Y)는 그대로다.」 + 「X로 바꾸기」. 「저장소 없음」·「안 정함」은 「「X」 칸이다」. Y 는 기억한 값이다 —
    이슈가 기억한 범위의 것이면(잠시 보기만 다르다) 띠가 이미 말하고 바꾸기가 돌아가기와 같아 서지 않는다. 낱말이 없는 범위(`-` 등)도 서지 않는다.
    누름은 `a[data-scope-to]`(셸 스크립트)이고 못 바꾸면 그 범위의 잠시 보기 주소(지금 이슈의 지금 면)로 간다."""
    import repos
    shown = shown_scope()
    word = _scope.word_of(iscope)
    if shown is None or iscope == shown or iscope == scope() or word is None or word == _scope.ALL:
        return ""
    name = _scope.name(iscope)
    what = (f"「{esc(name)}」 칸이다" if iscope in (repos.NO_REPO, "") else f"<b>{esc(name)}</b> 일이다")
    # 스크립트 없이 눌렀을 때 가는 곳은 지금 면(정보·대화)의 그 범위 잠시 보기다 — 요청 밖이거나 다른 주소면 정보 면
    here, info = request_path() or "", f"/issues/{int(iid)}"
    face = here if here == info or here.startswith(info + "/") else info
    href = addr(f"{face}?repo={urllib.parse.quote(word, safe='')}")
    return (f'<div class="scforeign" role="note">{icon("source")}<span class="pkt">이 이슈는 {what} · 보는 저장소(<span data-scope-name>{esc(_scope.name(scope()))}</span>)는 '
            f'그대로다.</span><a class="btn ghost" href="{esc(href)}"{scope_to_attrs(word)}>{esc(ro(name))} 바꾸기</a></div>')


def foreign_head_of(conn, iid):
    """`foreign_head` 를 이슈 번호로 — 보이는 범위가 「전체」면 이슈 범위(`repos.scope_of`)를 읽지 않고 빈 글이다. 읽다가 실패해도 빈 글(머리 한 줄
    때문에 이슈 정보·대화 면이 죽으면 안 된다)."""
    if shown_scope() is None:
        return ""
    import repos
    try:
        return foreign_head(repos.scope_of(conn, iid), iid)
    except Exception as e:  # noqa: BLE001
        print(f"[ui] 범위 밖 머리 실패(#{iid}): {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return ""


def set_secwin(on):
    """조수 창 모드(이슈 #20243 작업 6) — 창 iframe 안 조수 대화 문서. 쿼리 `secwin=1` 이 `chrome=0` 과 함께일 때만 켠다(console 의
    do_GET/do_POST 가 `set_chrome` 옆에서 요청마다 덮어쓴다 — 기본 끔). 켜면 대화 면 뿌리에 `data-secwin` 이 서고 흐름은 사람 몫
    줄만 싣는다(`talkflow.build(compact=True)`)."""
    _REQ.secwin = bool(on)


def secwin_on():
    """조수 창 모드인가 — 요청 밖이면 False."""
    return getattr(_REQ, "secwin", False)


def set_iwin(on, post=False):
    """이슈 창·따로 창 안 이슈 문서(이슈 #20445). 크롬을 끈다. 숨은 단축키 틀·다시 붙이기가 없다. 쿼리 `wdiw=1`(`IWIN_PARAM`)이 켜고
    console 의 do_GET/do_POST 가 `set_chrome` 앞에서 요청마다 덮어쓴다(기본 끔). 들머리가 판정 뒤 질의에서 떼어 라우트는 이 키를 못 본다."""
    _REQ.iwin = bool(on)
    _REQ.iwin_post = bool(on and post)


def iwin_on():
    """이슈 창·따로 창 안 이슈 문서인가 — 요청 밖이면 False."""
    return getattr(_REQ, "iwin", False)


# 아이콘 폰트·셸 CSS 가 없는 창(리포트 열람·/docs html)의 뒤로 단추 — MSR `chevron_left` 글리프를 인라인 SVG 로 싣고 꼴은
# style 속성이 든다. 보이고 숨기는 것만 `STAGE_BACK_FLOAT_CSS`(그 창 `<style>` 에 얹는 글)가 폰 판정으로 가른다 —
# style 속성에 `display` 를 두면 그 글이 못 이긴다.
STAGE_BACK_SVG = ('<svg viewBox="0 -960 960 960" width="24" height="24" aria-hidden="true" focusable="false" '
                  'style="flex:none;fill:currentColor"><path d="M560-240 320-480l240-240 56 56-184 184 184 184-56 56Z"/></svg>')
_STAGE_BACK_STYLE = ("align-items:center;gap:2px;max-width:40%;min-height:44px;box-sizing:border-box;padding:0 10px 0 0;"
                     "color:#9ec1ff;text-decoration:none;font-weight:650;white-space:nowrap")
_STAGE_BACK_BL_STYLE = "overflow:hidden;text-overflow:ellipsis;white-space:nowrap"
STAGE_BACK_FLOAT_CSS = ("a.stg-back[data-stage-back]{display:none}"
                        "@media (max-width:1179px) and (pointer:coarse){a.stg-back[data-stage-back]{display:inline-flex}}")


def stage_back_html(parent, label, svg=False):
    """폰 뒤로 단추(이슈 #20200 판 1) — 아래 단계 이름을 단 링크. `parent` 는 접두 없는 앱 주소고 링크는 접두를 단다.
    스크립트(`stageback.js`)가 들어온 길을 보고 기기의 뒤로와 같은 일을 하게 고치고, 없으면 링크대로 부모로 간다.
    `svg=True` 는 아이콘 폰트·셸 CSS 가 없는 창용이다 — 아이콘은 인라인 SVG, 꼴은 style 속성(보임·숨김은 `STAGE_BACK_FLOAT_CSS`)."""
    name = esc(label)
    if svg:
        return (f'<a class="stg-back" href="{esc(url(parent))}" data-stage-back aria-label="뒤로 — {name}" title="뒤로 — {name}" '
                f'style="{_STAGE_BACK_STYLE}">{STAGE_BACK_SVG}<span class="stg-bl" style="{_STAGE_BACK_BL_STYLE}">{name}</span></a>')
    return (f'<a class="stg-back" href="{esc(url(parent))}" data-stage-back aria-label="뒤로 — {name}" title="뒤로 — {name}">'
            f'{icon("chevron_left")}<span class="stg-bl">{name}</span></a>')


def stageboot_script(nonce=None):
    """폰 단계 갈아타기 부트(`stageboot.js`) 한 덩이 — `page` 를 안 거치는 두 문서(리포트 열람·/docs html)용(이슈 #20769). 서버가 이 요청에 부트를
    싣기로 했을 때만(`stage_boot_on`) 글자를 낸다. 이것이 없으면 알림이나 링크로 바로 연 그 문서만 껍데기 없이 서서 하단 줄도 부하 띠도 없다."""
    if not stage_boot_on():
        return ""
    na = f' nonce="{esc(nonce)}"' if nonce else ""
    return f'<script{na}>{STAGEBOOT_JS}</script>'


def stageback_script(nonce=None):
    """뒤로 단추 스크립트(`stageback.js`) 한 덩이 — 셸 밖 창(리포트 열람·/docs html)용. 접두가 있으면 `window.WD_BASE` 를
    먼저 적는다(스크립트가 실릴 때 읽는다). `nonce` 는 리포트 열람 CSP 몫이다(`mark_float` 와 같다)."""
    na = f' nonce="{esc(nonce)}"' if nonce else ""
    bp = config.base_path()
    wb = f"window.WD_BASE={json.dumps(bp)};" if bp else ""
    return f'<script{na}>{wb}{STAGEBACK_JS}</script>'


def _stage(title):
    """요청 안이면 이 화면의 `stages.Stage`, 밖이면 None. `desk` 가 `ui` 를 import 하므로 함수 안에서 부른다."""
    path = request_path()
    if path is None:
        return None
    import desk
    import stages
    return stages.of(path, desk.menu_rows())


def url(path):
    """콘솔 안 경로 `path` 에 `config.BASE_PATH` 접두를 붙인다. 접두가 비면 입력 그대로.

    `path` 는 `/` 로 시작하는 콘솔 안 경로다. `//`·`/\\`(브라우저는 `\\` 를 `/` 로 읽어 바깥 주소가 된다)·
    스킴·빈 값·ASCII 제어 문자(탭·CR·LF 는 URL 파서가 지워 `/\\t/evil` 이 `//evil` 이 된다)는 `ValueError` —
    바깥 주소에 접두를 붙이지 않는다. `BASE_PATH` 는 부를 때 읽는다."""
    if not (isinstance(path, str) and path.startswith("/") and not path.startswith(("//", "/\\"))
            and not any(ord(c) < 0x20 or ord(c) == 0x7F for c in path)):
        raise ValueError(f"콘솔 안 경로가 아니다: {path!r}")
    return config.base_path() + path


def base():
    """`config.BASE_PATH` 접두 — f-string 안에서 경로 뒤를 이어 붙일 때 쓴다(`href="{ui.base()}/issues/{n}"`).
    접두가 비면 빈 문자열이라 개인 모드의 출력은 종전과 글자 하나까지 같다. 경로가 통째로 정해진 자리는
    `url()` 을 쓴다(검사가 붙는다). 접두는 부를 때 읽는다 — 사외 길 요청이면 그 요청의 접두(`config.base_path()`)다."""
    return config.base_path()


def addr(value):
    """주소 값 — 콘솔 안 경로(`/` 한 칸으로 시작)면 `config.BASE_PATH` 접두를 붙이고, 바깥 주소·상대 값·`//` 시작은
    그대로 둔다(종전 출력을 바꾸지 않는다). 어느 쪽인지 호출 자리가 모르는 값(조각 경로·`Location`·넘겨받은 링크)용이다.
    다만 `/` 로 시작하는데 제어 문자가 든 값은 `url()` 이 `ValueError` 로 거절한다(`Location` 의 헤더 주입을 막는 쪽이 안전하다) —
    접두가 비어도 같다. 경로가 콘솔 안이라고 정해진 자리는 `url()` 이나 `base()` 를 쓴다."""
    if isinstance(value, str) and value.startswith("/") and not value.startswith(("//", "/\\")):
        return url(value)
    return value


def base_head():
    """쪽 머리에 싣는 접두 알림 — `<meta name="wd-base">` 와 `window.WD_BASE`(JS 가 주소를 만들 때 앞에 붙인다).
    접두가 비면 빈 문자열이라 개인 모드의 `<head>` 는 종전과 글자 하나까지 같다(JS 는 `window.WD_BASE || ''`).

    사외 길은 보는 저장소 스크립트(`web/scope.js`)를 여기서 먼저 싣는다(이슈 #20179 판 6 작업 2) — 그 스크립트가 같은 출처 GET `fetch` 에
    탭의 `repo=` 를 잇는데, 드로어 끝의 메뉴 숫자 스크립트는 실리자마자 묻는다. 드로어가 다시 싣는 같은 스크립트는 첫 줄의 막이로 그냥 선다."""
    b = config.base_path()
    relay = f'<script src="{addr(SCOPE_JS_URL)}"></script>' if config.request_is_relay() else ""
    if not b:
        return relay
    return f'<meta name="wd-base" content="{esc(b)}"><script>window.WD_BASE={json.dumps(b)};</script>' + relay


def esc(v):
    """어떤 값이든 문자열로 만든 뒤 이스케이프한다.

    렌더 함수에 들어오는 값은 원격 JSON에서 온 것이라 타입을 믿을 수 없다 —
    dict/list/None 이 와도 화면이 깨지지 않게 str() 을 먼저 씌운다."""
    return html.escape(str(v))


def as_written(inner):
    """코드 줄 HTML 을 「쓴 대로」 표지 짝(`config.AS_WRITTEN`)으로 싼다 — 도메인으로 연 화면에서도 그 속 주소를 바꾸지 않는다.
    `<code>`·`<pre>` 로 싸지 않는 코드 칸(소스 줄, diff, 검색 줄) 몫이다. 요청과 무관하게 늘 단다 — 그린 조각은 캐시된다."""
    return config.AS_WRITTEN[0] + inner + config.AS_WRITTEN[1]


# 글 속 주소(이슈 #1498 §5.2) — 괄호·꺾쇠·따옴표·낫표는 주소에 안 넣고, 끝의 `.,;:` 는 문장부호라 뗀다
# (`batch._DETAIL_URL_RE` 와 같은 규칙에 낫표만 더했다 — 「https://…」 의 `」` 가 깨진 링크가 됐다).
# 한글(가-힣·ㄱ-ㆎ)에서도 끊는다(이슈 #1641) — `…/nsightui-manager에서` 의 조사가 주소에 붙었다. 주소 속 한글은
# 퍼센트 인코딩(`%ED%95%9C`)으로 적히니 맨 한글은 주소 밖 글이다.
_URL_RE = re.compile(r"https?://[^\s<>\"'()「」`가-힣ㄱ-ㆎ]*[^\s<>\"'()「」`가-힣ㄱ-ㆎ.,;:]")


def esc_links(v, path_href=None, url_href=None):
    """`esc` 한 글에서 `https?://` 주소만 새 창 링크로 감싼다. 스킴은 둘뿐이라 `javascript:` 는 글자로 남는다.

    원문에서 주소를 찾고 조각마다 `esc` 를 씌운다 — 이스케이프된 글에서 찾으면 `&quot;` 의 `;` 가 주소 끝에 붙는다.
    결과는 「esc 한 뒤 감싼」 것과 같다. `<summary>`·`<button>` 안에는 쓰지 마라(누르면 접이·답이 먼저 받는다).

    `path_href`(이슈 #1638)를 주면 주소 밖 조각에서 파일 경로 후보(`_PATH_RE`)도 찾아 `path_href(경로, 줄)` 에
    묻는다 — 주소(접두까지 붙은 콘솔 안 주소)를 돌려주면 원문 그대로를 새 창 링크로, None 이면 글자로 둔다. 이 모듈은
    경로가 실재하는지 모른다(순수 계층) — 판정은 `textlinks` 몫이다. 안 주면 출력이 종전과 글자 하나까지 같다.

    `url_href`(이슈 #20676)도 같은 꼴로 주소마다 묻는다 — 받은 주소를 그대로 돌려주면 지금 링크, 다른 주소면 그리로 가는 링크, None 이면 글자다."""
    t = "" if v is None else str(v)
    out, at = [], 0
    for m in _URL_RE.finditer(t):
        out.append(_esc_paths(t[at:m.start()], path_href))
        out.append(_esc_url(m.group(0), url_href))
        at = m.end()
    out.append(_esc_paths(t[at:], path_href))
    return "".join(out)


def _esc_url(url, url_href):
    href, abs_url = url if url_href is None else url_href(url), esc(url)   # 늘 `https?://` 절대 주소라 접두(`base()`)를 안 붙인다
    if href == url:
        return f'<a href="{abs_url}" target="_blank" rel="noopener">{abs_url}</a>'
    said = as_written(abs_url)      # 다른 PC 의 주소다 — 응답 바꾸기가 관제소의 같은 포트로 읽지 않게 한다
    if href is None:
        return said
    path_url = esc(href)            # `url_href` 가 접두까지 붙여 돌려준 콘솔 안 주소다
    return f'<a href="{path_url}" target="_blank" rel="noopener">{said}</a>'


# 글 속 파일 경로 후보(이슈 #1638) — 절대(`/a/b…`)·`~/…`·「/」 를 품은 상대(`webapp-manager/src/X.java`). 앞이 경로
# 글자·`:`·`/` 면 후보가 아니다(`192.0.2.1:8097/issues` 의 꼬리, 상대 경로 한가운데). 끝의 `.` 은 문장부호라 뺀다 — 괄호·
# 낫표·대괄호·쌍반점은 애초에 경로 글자가 아니다(쉼표는 아래). 꼬리 `:<줄>`·`:<줄>-<줄>` 은 줄 번호로 떼어 넘긴다. 짧은 글
# (`a/b`·`읽기/쓰기`)도 후보는 되지만 실재 확인(`path_href`)이 거른다 — 그 그물이 최종이다.
_PATH_CH = r"[\w.\-+@]"
#
# 「/」 없는 파일 이름은 줄 번호가 붙고 확장자가 있을 때만 후보다(이슈 #1643, `DeviceStateLogic.java:92-106`) — 맨 이름은
# 글에 흔해 줄 번호가 「코드 자리」라는 표지다. 이름 → 파일은 `path_href(이름, 줄)` 이 정한다(하나뿐일 때만 링크).
#
# 쉼표는 조각 안에서만 경로 글자다(이슈 #1723, EdgeSquare 벤더 폴더 `db/ddl/oracle,tibero/`) — 끝 글자는 될 수 없어
# `docs/a.md, bin/x` 는 종전대로 둘이다. 빈칸 없이 이은 `a/b,c/d` 는 한 후보가 되는데, 통째로 못 풀면 `_esc_paths` 가
# 쉼표로 나눠 조각마다 다시 묻는다(종전 꼴).
#
# 마지막 갈래 `skip` 은 후보가 아니다(이슈 #20727) — 쉼표로 이었지만 「/」 로 안 끝난 줄(`a,a,a …`)을 마지막 조각 앞까지 한 번에 지나간다.
# 앞에서 못 맞은 줄은 그 안의 어느 조각에서 시작해도 끝이 같아 못 맞는다. 이 갈래가 없으면 쉼표마다 줄 끝까지 다시 읽어 길이의 제곱이 걸린다.
# 줄 번호가 붙은 이름(`a,X.java:3`)은 마지막 조각에만 설 수 있어 그 조각은 남긴다.
_PATH_RE = re.compile(
    r"(?<![\w.\-+@/~:%=&#?\\])"
    rf"(?:(?P<p>(?:~|/{_PATH_CH}+)/(?:[\w.,\-+@/]*[\w\-+@/])?"
    rf"|{_PATH_CH}+(?:,{_PATH_CH}+)*/(?:[\w.,\-+@/]*[\w\-+@/])?)"
    r"(?::(?P<l>[0-9]{1,7})(?:-[0-9]{1,7})?)?"
    r"|(?P<b>[\w\-+@]+(?:\.[\w\-+@]+)*\.[A-Za-z][A-Za-z0-9]{0,9}):(?P<bl>[0-9]{1,7})(?:-[0-9]{1,7})?(?![\w/:])"
    rf"|(?P<skip>(?:{_PATH_CH}+,)+))")
# 경로 끝에 붙은 한글 조사(`docs/a.md를`) — ASCII 로 끝나는 앞부분으로 한 번 더 묻는다.
_PATH_TAIL_RE = re.compile(r"^(.*[\x21-\x7e])[^\x00-\x7f]+$", re.S)


def _esc_paths(t, path_href):
    """주소 밖 조각 하나 — 경로 후보를 링크로, 나머지는 `esc`. `path_href` 가 없으면 `esc(t)` 그대로다."""
    if path_href is None or ("/" not in t and ":" not in t):
        return esc(t)
    out, at = [], 0
    for m in _PATH_RE.finditer(t):
        if m.group("skip"):
            continue
        p, line = m.group("p") or m.group("b"), m.group("l") or m.group("bl")
        if p in ("~/", "/"):
            continue
        end = m.end()
        href = path_href(p, int(line) if line else None)
        if href is None:
            tail = _PATH_TAIL_RE.match(p)
            if tail:
                p, end = tail.group(1).rstrip("."), m.start() + len(tail.group(1).rstrip("."))
                # `webapp-manager/설명을` 처럼 「/」 바로 뒤가 한글이면 떼고 남는 것이 부모 폴더뿐이다 — 읽는 사람은 뒤
                # 이름까지 가는 링크로 여기므로 걸지 않는다.
                href = path_href(p, None) if "/" in p and not p.endswith("/") else None
        if href is None and "," in t[m.start():m.end()]:
            # 쉼표로 이은 경로 둘(`a/b,c/d`)·쉼표 뒤 한글(`a/b,그리고`) — 쉼표 없는 조각마다 종전대로 묻는다(이슈 #1723)
            out.append(esc(t[at:m.start()]))
            out.append(",".join(_esc_paths(piece, path_href) for piece in t[m.start():m.end()].split(",")))
            at = m.end()
            continue
        if href is None:
            continue
        out.append(esc(t[at:m.start()]))
        path_url = esc(href)    # `path_href` 가 접두(`base()`)까지 붙여 돌려준 콘솔 안 주소다
        out.append(f'<a href="{path_url}" target="_blank" rel="noopener">{esc(t[m.start():end])}</a>')
        at = end
    out.append(esc(t[at:]))
    return "".join(out)


_TAG_SPLIT_RE = re.compile(r"(<[^>]*>)")


def link_html(escaped_html, path_href=None, url_href=None):
    """**이미 이스케이프된 HTML** 의 태그 사이 글 조각에서 주소와(`path_href` 가 있으면) 경로를 새 창 링크로(이슈 #1638).

    `<a …>…</a>` 안(`_ANCHOR_SPLIT_RE`)과 태그 속성은 건드리지 않는다 — 겹친 앵커가 안 생기고 `title=` 의 글이 링크가
    안 된다. `<code>` 안 글은 바꾼다(코드 모양은 그대로, 안쪽에 앵커). 링크 거리가 없는 조각은 받은 글 그대로 둔다."""
    text = "" if escaped_html is None else str(escaped_html)
    out = []
    for i, part in enumerate(_ANCHOR_SPLIT_RE.split(text)):
        if i % 2:
            out.append(part)
            continue
        for j, bit in enumerate(_TAG_SPLIT_RE.split(part)):
            if j % 2 or not ("://" in bit or (path_href is not None and ("/" in bit or ":" in bit))):
                out.append(bit)
            else:
                out.append(esc_links(html.unescape(bit), path_href, url_href))
    return "".join(out)


# 이슈 참조 한 벌(이슈 #715). 대괄호형 `[#704]`·`[#90,#92]`·`[#97][Matrix]` 와
# 맨 `#714` 를 함께 잡는다. 맨 형태 앞의 lookbehind 가 이 규칙의 급소다 —
# 앞이 영숫자면 `a#12`·`2026#12` 같은 글자를, 앞이 `&` 면 HTML 엔티티
# `&#39;`(이스케이프된 본문엔 흔하다)를 이슈 번호로 잘못 읽는다.
# 번호는 아홉 자리까지다(`commits.ISSUE_PREFIX_RE` 와 같은 폭, 이슈 #20732) — 더 길면 이슈 번호일 수 없는데, 19자리부터는
# SQLite 정수 범위를 넘어 그 화면의 실존 확인이 통째로 지고(링크가 다 사라진다) 4,300자리를 넘으면 `int()` 가 예외를 낸다.
ISSUE_NO = r"\d{1,9}(?!\d)"
_ISSUE_REF_RE = re.compile(rf"\[#({ISSUE_NO}(?:,#?{ISSUE_NO})*)\]|(?<![0-9A-Za-z&])#({ISSUE_NO})")

# 이미 링크된 구간. 캡처 그룹으로 감싸 `split` 이 앵커를 **버리지 않게** 한다 —
# 쪼갠 결과의 홀수 자리가 앵커이고, 치환은 짝수 자리(앵커 밖)에서만 한다.
_ANCHOR_SPLIT_RE = re.compile(r"(<a\b[^>]*>.*?</a>)", re.S | re.I)


def issue_refs(text):
    """본문에 든 이슈 번호 후보 집합 — **존재 확인은 안 한다**.

    이 모듈은 tracker 를 모르는 계층이라(순수 함수만 담는다) 실존 확인을 할 수
    없다. 호출부가 이 집합을 `tracker.issue_meta_map(conn, ids)` 에 넣어 실존
    집합을 만들고 `link_refs(…, known_ids=…)` 로 되돌려 준다."""
    out = set()
    for m in _ISSUE_REF_RE.finditer("" if text is None else str(text)):
        if m.group(1):
            out.update(int(n.lstrip("#")) for n in m.group(1).split(","))
        else:
            out.add(int(m.group(2)))
    return out


def link_refs(text_escaped, known_ids=None):
    """이스케이프된 본문의 이슈 참조를 `/issues/<n>` 앵커로 바꾼 글.

    `known_ids` 가 주어지면 **그 안의 번호만** 링크하고 밖은 글자로 남긴다 —
    없는 곳으로 보내는 링크는 없느니만 못하다. `None` 은 "확인 안 함"이라
    전부 링크한다(테스트·이행용 갈래이지 생산 경로가 아니다). 빈 집합은 None
    과 다르다: "하나도 실존하지 않는다"는 확인 결과라 하나도 안 링크한다.

    이미 앵커 안에 있는 참조는 건드리지 않는다 — 같은 글을 두 번 통과시켜도
    결과가 같다(호출부가 다른 링크를 먼저 붙였어도 안전하다).

    `?back=` 은 여기서 안 붙인다(출발 화면을 아는 호출부 몫)."""
    known = None if known_ids is None else {int(i) for i in known_ids}

    def one(n):
        if known is not None and n not in known:
            return f"#{n}"
        return f'<a href="{base()}/issues/{n}">#{n}</a>'

    def sub(m):
        if m.group(1):
            # `[#90,92]` 처럼 `#` 이 빠진 꼴도 표기는 `#90,#92` 로 맞춘다 —
            # 링크 여부에 따라 글자가 달라지면 같은 줄이 두 모양으로 보인다.
            inner = ",".join(one(int(x.lstrip("#")))
                             for x in m.group(1).split(","))
            return f"[{inner}]"
        return one(int(m.group(2)))

    text = "" if text_escaped is None else str(text_escaped)
    return "".join(p if i % 2 else _ISSUE_REF_RE.sub(sub, p)
                   for i, p in enumerate(_ANCHOR_SPLIT_RE.split(text)))


# 「지금 일이 도는 중」 아이콘 — `icon` 이 이 이름이면 `.msr.spin` 으로 돌린다(이슈 #20252, 움직임 줄이기 설정이면
# `web/shell.css` 가 멈춘다). 같은 글리프를 「조용함」처럼 일이 안 도는 뜻에 쓰는 자리는 `spin=False` 로 끈다.
SPIN_ICON = "progress_activity"


def icon(name, fill=False, spin=None):
    """MSR 아이콘 한 개. name 은 ligature 이름 — subset 폰트에 없는 이름은
    글자 그대로 노출된다. 보유 목록은 assets/msr-icons.txt, 늘리려면
    bin/regen-msr-subset.

    `aria-hidden` 을 단다(이슈 #1116) — ligature 글자가 단추 이름에 섞여 「play_circle 띄우기」로
    읽혔다. 글 없는 아이콘 단추는 그래서 `aria-label` 을 따로 달아야 이름이 선다.

    `spin` 을 안 주면 `SPIN_ICON` 일 때만 돈다(이슈 #20252) — 도는 중·받는 중 자리가 한곳에서 돈다."""
    spin = name == SPIN_ICON if spin is None else spin
    cls = "msr" + (" msr--fill" if fill else "") + (" spin" if spin else "")
    return f'<span class="{cls}" aria-hidden="true">{esc(name)}</span>'


def group_root(gpath):
    """하단 탭이 데려가는 곳 — 그 그룹 서브탭의 첫 칸(판 E). 플러그인이 맨 앞에 넣은 화면이면
    그 화면이다. 서브탭이 없는 그룹은 제 경로다."""
    items = SUBNAV.get(gpath)
    return items[0][0] if items else gpath


def nav_cell_views(path):
    """하단 줄에 `path` 칸이 서고 보기(`data-views`)를 싣나 — 내 메뉴를 고른 콘솔(`folded()`)의 앞 넷 안일 때다. 그 칸을 다시 누르거나 길게 누르면
    보기를 고르므로 ＋ 판이 같은 것을 또 싣지 않는다(이슈 #20679)."""
    return folded() and path in {p for p, _l, _i in fold_layout()[0][:4]} and bool(nav_views(path))


def nav(active, solo=False):
    """하단 탭. 하위 경로(/ai 등)를 보고 있어도 그 그룹 탭(기록)이 켜진다. 개인 접힌 메뉴는 `_team_nav`
    (이슈 #1346·#1647). `solo` 는 칸 하나 꼴 셸의 칸 문서가 그리는 줄의 표지(`data-solo`) — 모양은 `desk.css` 가 정한다."""
    if folded():
        return _team_nav(active, solo)
    cur = GROUP.get(active, active)
    items = "".join(
        f'<a href="{esc(addr(group_root(path)))}" class="{"on" if path == cur else ""}">'
        f'<span class="ic msr">{esc(ic)}</span>{esc(nav_label(path, label))}</a>'
        for path, label, ic in NAV)
    return f"<nav{' data-solo' if solo else ''}>{items}</nav>"


# 고른 화면에 서브탭이 없을 때 서브탭 자리를 채우는 빈 표지(이슈 #1647 판 3) — `page()` 만 쓴다.
NOSUB = '<div class="chips" data-nosub hidden></div>'


def _subchip(path, label, active):
    """서브탭 칸 하나. 지금 화면 칸은 `on` 과 `aria-current` 를 단다(이슈 #2308 판단 15 — 폰 밑줄 탭 한 줄의 「여기」).

    값은 요청 주소가 그 칸 주소와 같을 때만 `"page"` 다. 하위 화면(`/ai/s/<id>` 처럼 `active` 로 묶음 칸을 켠 화면)에서는
    그 칸이 지금 쪽이 아니라 지금 쪽이 든 자리라 `"true"` 다(리뷰 Minor 6). 요청 밖에서 그리면(시험·도구) 주소를 모르니
    종전대로 `"page"` 다."""
    rp = request_path()
    cur = (f' aria-current="{"page" if rp is None or rp == path else "true"}"' if path == active else "")
    return (f'<a class="chip{" on" if path == active else ""}" href="{esc(addr(path))}"{cur}>'
            f'{esc(label)}</a>')


def subnav(active):
    """현재 경로가 속한 그룹의 2단 탭. 그룹이 없거나 서브탭이 없으면 빈 문자열. 개인 접힌 메뉴는
    `_team_subnav`(이슈 #1346·#1647).

    드로어 전용 화면(`DRAWER_EXTRA`, 이슈 #1420 판단 5 로 서브탭에서 뺀 `/sessions`)은 줄을 내지 않는다 — 그 화면엔 켜질
    칸이 없어, 형제 칩만 늘어놓으면 「여기가 어디」를 거짓말한다(이슈 #2313). 빈 자리 표지를 내 본문 첫 `.chips` 가
    서브탭으로 걷히지 않게 한다. 위치는 폰 하단 「메뉴」와 데스크톱 레일이 켠다."""
    if _nosub(active):
        # 숨긴 화면(이슈 #20203)도 같은 사정이다 — 주소로 열면 켜질 칸이 메뉴에 없다.
        return NOSUB
    if folded():
        return _team_subnav(active)
    group = GROUP.get(active)
    items = SUBNAV.get(group, ())
    if not items:
        return ""
    # 아이콘 열은 안 그린다 — 칩 띠는 글자만으로 서는 좁은 줄이고, 아이콘이
    # 필요한 곳은 드로어·레일·시트다(이슈 #522).
    out = "".join(_subchip(path, screen_name(path, label), active) for path, label, _ic in items)
    # `data-subnav` 는 묶음 경로(주소가 아니라 이름 — 접두를 붙이지 않는다). 폰에서도 이 줄이 밑줄 탭 한 줄로 보인다(이슈 #2308
    # 판단 15). 이 줄을 읽던 「지금」 서브탭 넘기기(web/swipe.js, 이슈 #1229)는 「지금」 묶음과 함께 걷었다(#20145 판 2).
    return f'<div class="chips" data-subnav="{esc(group)}">{out}</div>'


def _nosub(active):
    """서브탭 자리를 빈 표지(`NOSUB`)로 채우는 화면 — 숨긴 화면과 드로어 전용 화면."""
    return active in HIDDEN or any(active == p for items in DRAWER_EXTRA.values() for p, _l, _ic in items)


def subnav_items(active):
    """`subnav(active)` 가 그리는 칩의 `(이름, 앱 경로, 켬)` 목록(이슈 #20200 판 2 — 단계 칸 문서의 면 줄 `data-faces`). 모집단은 같은
    규칙이다(접힌 메뉴면 `_team_subnav`). 빈 자리 표지·숨긴 화면·칩 없는 화면은 빈 목록."""
    if _nosub(active):
        return []
    if folded():
        rows = _team_sub_rows(active)
    else:
        rows = [(p, screen_name(p, lb), ic) for p, lb, ic in SUBNAV.get(GROUP.get(active), ())]
    return [(label, path, path == active) for path, label, _ic in rows]


# 드로어 꼬리에 싣는 추가 화면(이슈 #140) — 하단 탭·서브탭엔 없지만 드로어의 "전 화면" 계약엔 들어야 하는 경로.
#
# 지금은 조수(`/secretary`, 이슈 #20111 판 3)·세션 목록(`/sessions`, 이슈 #1024)·「보여 주는 화면」(`/show`, 이슈 #20059) 셋이다. 뒤 둘은 「도구 모두」
# 전용이다 — 서브탭 칸이 없고(이슈 #2417 판단 3·28, #2348 이 세웠던 둘째 칸 「대화」를 걷었다) 첫 단계로도 못 고른다(아래
# `NO_FIRST_TIER`).
#
# 서브탭에 있는 경로를 여기 겹쳐 두지 마라 — 한 경로에
# 하드코딩 라벨이 둘이 되고 **지는 쪽(여기)이 화면에 안 보이는데**, 그 어긋남이 한 번 드로어 그물을 깨뜨렸다
# (SUBNAV "머지큐" vs 여기 "머지 큐", #130). 겹침 dedupe 와 서브탭 없는 그룹의 입구 계약은 test_menu 가 픽스처로 잰다.
# 조수(이슈 #20111 판 3)는 「세션」 앞이다 — `/secretary` 는 열 곳을 고르는 입구라 서브탭 칸이 없다(시안 결정 10·37).
# 「폰 녹음」(`/app/rec`, 이슈 #20594 판 4)은 「기록」 묶음의 드로어 전용 칸이다 — 녹음이 회의록·메모가 된다. 관제소 앱이 이 주소를 가로채 녹음
# 화면을 열고 브라우저는 안내 한 장이다(`app_view.rec_page`). 이은 폰이 하나라도 있을 때만 모집단에 선다(`set_app_phone`). 내 메뉴로 하단에 올릴 수 있다
APP_REC = "/app/rec"
DRAWER_EXTRA = {"/issues": (("/secretary", secretary_ledger.NAME, "room_service"), ("/sessions", "세션", "smart_toy"),
                            ("/show", "보여 주는 화면", "image")),
                "/docs": ((APP_REC, "폰 녹음", "graphic_eq"),)}
# 첫 단계로 고를 수 없는 화면 — 「도구 모두」 전용(이슈 #2417 판단 3). `first_tier()` 가 거르고 고치기 화면 후보에서도 빠진다.
# 저장된 `menu.mine` 은 고치지 않는다 — 거기 남은 값은 읽을 때만 건너뛴다(이행 코드 없음).
NO_FIRST_TIER = frozenset({"/sessions", "/show"})
# 메뉴 시트 「이어 가는 대화」 끝 줄이 가는 곳(이슈 #2417 판단 26). 시트 스크립트는 화면 경로를 제 글로 들지 않으므로
# (`tests/test_phone_sheet.py` PATH_LITERAL) 시트 껍데기의 `data-talk-all` 로 내려 준다 — 접두를 붙인 주소다.
TALK_ALL_HREF = "/issues"
GROUP.update({path: group for group, items in DRAWER_EXTRA.items()
              for path, _label, _ic in items})

# 플러그인 메뉴 자리(이슈 #929). 플러그인은 `plugin_registry.Reg.menu` 로 항목을 내고, 콘솔이
# import 될 때 여기로 넣는다. 위 표 가운데 GROUP 과 _HK 는 import 때 지은 사본이라 SUBNAV 만
# 고치면 그 화면의 하단 탭이 안 켜지고(GROUP) 단축키 배지가 빈다(_HK). 그래서 항목은 이 두
# 함수로만 넣는다. 같은 항목이 이미 똑같이 들어 있으면 건너뛴다 — 운영 콘솔은 `__main__` 으로
# 돌아 `import console` 이 한 번 더 일어나면 등록도 한 번 더 도는데, 그것이 실패로 보이지 않게.
_ICON_NAME_RE = re.compile(r"[a-z0-9_]+")
_INSTEAD = {}               # 「대신」 등록(이슈 #20686) — 경로 → (대신할 화면 경로, 바라는 글쇠). `settle_instead` 가 읽는다


def _menu_plan(items):
    """검사를 마친 (SUBNAV 사본, 단축키 공장값 사본, 넣을 항목). 안 되면 ValueError(사유)."""
    import hotkeys as _hk        # hotkeys 가 ui 를 import 한다 — 모듈 머리에 두면 순환이다
    subnav, keys, taken, todo = dict(SUBNAV), dict(HOTKEY_DEFAULTS), set(GROUP), []
    nav_rows = {row[0]: row for row in NAV}
    for it in items:
        row = (it.path, it.label, it.icon)
        swap = getattr(it, "instead", "")
        if row in subnav.get(it.group, ()) and (keys.get(it.path) == it.hotkey
                                                or (swap and _INSTEAD.get(it.path) == (swap, it.hotkey))):
            continue
        if it.path in HIDDEN:
            # 사이트가 숨긴 화면(이슈 #20203) — 숨긴 뒤 한 번 더 도는 등록(`__main__` 콘솔의 두 번째 `import console`)이
            # 거른 칸을 되살리지 않게 건너뛴다. 안 건너뛰면 `GROUP` 에 남은 경로가 「이미 메뉴에 있다」로 걸려 플러그인이 꺼진다.
            continue
        where = f"메뉴 {it.path!r}"
        if it.group not in subnav and it.group in nav_rows:
            # 서브탭 없는 NAV 그룹에 플러그인이 줄을 넣으면 그룹 대표 줄을 먼저 세운다(이슈 #1214 D14) — 그래야
            # 서브탭이 「<그룹> · <플러그인 줄>」로 서고, 플러그인을 끈 설치의 메뉴는 옛 꼴 그대로다.
            subnav[it.group] = (nav_rows[it.group],)
        if it.group not in subnav:
            raise ValueError(f"{where}: 그룹이 없다 — {it.group!r}")
        rows = list(subnav[it.group])
        paths = [p for p, _l, _i in rows]
        if it.after is not None and it.after not in paths:
            raise ValueError(f"{where}: 그룹 {it.group} 에 앞 항목 {it.after!r} 가 없다")
        if not (isinstance(it.path, str) and it.path.startswith("/")) or it.path in taken:
            raise ValueError(f"{where}: / 로 시작하지 않거나 이미 메뉴에 있다")
        if not (isinstance(it.label, str) and it.label.strip()):
            raise ValueError(f"{where}: 라벨이 비었다")
        if not _ICON_NAME_RE.fullmatch(it.icon or ""):
            raise ValueError(f"{where}: 아이콘 이름 꼴이 아니다 — {it.icon!r}")
        tab = getattr(it, "tab", "")
        if not isinstance(tab, str) or (tab and not tab.strip()):
            raise ValueError(f"{where}: 하단 탭 이름은 글이어야 하고 공백만이면 안 된다 — {tab!r}")
        if not isinstance(swap, str) or (swap and (not swap.startswith("/") or swap == it.path)):
            raise ValueError(f"{where}: 대신할 화면은 / 로 시작하는 다른 경로여야 한다 — {swap!r}")
        # 빈 글자("")는 공장값 없는 칸이다 — 쓰는 사람이 `/keys` 에서 준다(`reg.link` 의 글자 생략과 같은 꼴). 허용 글자가 다
        # 찼고(놓은 글자 a·o·z·c·; 는 다시 주지 않는다, 7·8 은 시험의 빈 글자) 새 화면은 글자 없이 서야 해서 열었다(이슈 #20183).
        # 고정 글자(`HOTKEY_FIXED` — r)도 받지 않는다. 대신 항목의 글자는 바람일 뿐이라(`settle_instead` 가 준다) 겹침을 재지 않고 빈 칸으로 넣는다 —
        # 여기서 차지하면 뒤에 실리는 본래 화면의 플러그인이 「이미 쓰인다」로 꺼진다.
        if it.hotkey != "" and (not _hk.HK_RE.match(it.hotkey or "") or it.hotkey in HOTKEY_FIXED
                                or (not swap and (it.hotkey in keys.values() or it.hotkey in EXT_HOTKEY_DEFAULTS.values()))):
            raise ValueError(f"{where}: 단축키 {it.hotkey!r} 는 허용 밖이거나 이미 쓰인다")
        rows.insert(0 if it.after is None else paths.index(it.after) + 1, row)   # None = 맨 앞(판 E)
        subnav[it.group] = tuple(rows)
        keys[it.path] = "" if swap else it.hotkey
        taken.add(it.path)
        todo.append(it)
    return subnav, keys, todo


# 하단 탭 칸에만 쓰는 짧은 이름(이슈 #20191) — 경로 → 이름. 접힌 메뉴(팀·개인)의 하단 탭은 고른 화면이 칸 하나씩 서고
# 칸은 폭 390 에서 54px, 360 에서 49px 이다(여섯 칸이 같은 폭, `team.css`). 「Claude 계정」은 그 칸에서 두 줄로 접혔다.
# 드로어·레일·서브탭·화면 제목은 원래 이름 그대로 두고 여기만 줄인다 — 플러그인이 `reg.menu(..., tab=)` 로 낸다.
TAB_LABELS = {}


def tab_label(path, label):
    """하단 탭 칸에 설 이름 — 짧은 이름이 있으면 그것, 없으면 `label`."""
    return TAB_LABELS.get(path) or label


def check_menu_items(items):
    """넣지 않고 검사만 한다. 안 되면 ValueError(사유)."""
    _menu_plan(items)


def add_menu_items(items):
    """검사한 뒤 SUBNAV·GROUP·HOTKEY_DEFAULTS·_HK 를 함께 바꾼다."""
    subnav, keys, todo = _menu_plan(items)
    for it in todo:
        SUBNAV[it.group] = subnav[it.group]
        GROUP[it.path] = it.group
        HOTKEY_DEFAULTS[it.path] = keys[it.path]
        if getattr(it, "tab", ""):
            TAB_LABELS[it.path] = it.tab.strip()
        if getattr(it, "instead", ""):
            _INSTEAD[it.path] = (it.instead, it.hotkey)
    if todo:
        cur = hotkeys()
        used = set(cur.values())
        set_hotkeys({**cur, **{it.path: keys[it.path] for it in todo if keys[it.path] not in used}},
                    hotkeys_on(), hotkeys_promo())

# 사이트가 숨긴 화면(이슈 #20203) — site.toml `[menu] hide`. `apply_hidden` 이 모집단(`NAV`·`SUBNAV`·`DRAWER_EXTRA`)에서 칸을
# 걷어 내므로 그 모집단을 도는 곳(드로어·레일·「도구 모두」·하단 탭·`hotkeys.screens()` → `/keys`·`g` 키·팔레트·검색 창의 화면
# 줄, 내 메뉴 고치기 후보, 앱 바로가기, `/infra` 화면 카드)이 저절로 따른다. **주소는 그대로 열린다** — `GROUP` 은 고치지 않아
# 숨긴 화면도 제 묶음을 켜고, 데스크톱 셸 허용 목록(`desk.menu_rows`)과 글 속 경로 링크(`todos`)는 `hidden_rows()` 를 더한다.
# 이슈(`/issues`)와 설정(`/settings`)은 숨기지 않는다 — 숨기면 돌아갈 길과 되돌릴 길을 잃는다. 옛 「지금」(`/`)은 이슈로
# 합쳤지만(#20145 판 2) 사이트 값에 남아 있을 수 있어 같이 거절한다.
NEVER_HIDE = frozenset({"/", "/issues", "/settings"})
HIDDEN = frozenset()        # 받은 숨김 경로(모집단에 없던 꺼진 플러그인 화면도 든다 — 나중에 등록돼도 서지 않는다)
_HIDDEN_ROWS = ()           # 실제로 걷어 낸 칸 [(경로, 라벨, 아이콘)] — 걷은 차례


def apply_hidden(paths):
    """숨길 화면 경로를 모집단에서 걷는다 → 받지 않은 경로 목록(`NEVER_HIDE`·글자 아닌 칸). 플러그인 메뉴를 실은 뒤
    한 번 부른다(`console.main`·`prebuild_worker.warm`). 같은 값으로 다시 불러도 그대로이고(멱등), 빈 목록이면 아무것도
    바꾸지 않는다 — 출력이 오늘과 한 글자도 같다. 묶음 칸이 다 숨겨지면 그 묶음도 `NAV` 에서 빠진다. 되돌리는 길은 없다
    (콘솔을 다시 띄운다) — 시험은 모듈 값을 monkeypatch 로 되돌린다."""
    global NAV, HIDDEN, _HIDDEN_ROWS
    refused = [p for p in (paths or ()) if not isinstance(p, str) or p in NEVER_HIDE]
    want = {p for p in (paths or ()) if isinstance(p, str) and p not in NEVER_HIDE}
    if want <= HIDDEN:
        return refused
    HIDDEN = frozenset(HIDDEN | want)
    gone, had = [], set(SUBNAV) | set(DRAWER_EXTRA)      # had = 칸을 가진 묶음(걷기 전)
    for table in (SUBNAV, DRAWER_EXTRA):
        for g in list(table):
            keep = tuple(x for x in table[g] if x[0] not in HIDDEN)
            gone.extend(x for x in table[g] if x[0] in HIDDEN)
            if keep:
                table[g] = keep
            else:
                del table[g]
    nav = []
    for row in NAV:
        gpath, glabel, gic = row
        if drawer_items(gpath, glabel, gic):
            nav.append(row)          # 남은 칸이 있다
        elif gpath not in had and gpath not in HIDDEN:
            nav.append(row)          # 칸 없는 묶음 — 제 칸 하나로 서고, 숨기지 않았다
        elif gpath not in had:
            gone.append(row)         # 칸 없는 묶음을 숨겼다 — 그 칸 하나가 걷힌다
        # 그 밖은 칸이 다 숨겨진 묶음 — 묶음째 빠진다
    NAV = tuple(nav)
    seen = {p for p, _l, _i in _HIDDEN_ROWS}
    _HIDDEN_ROWS = _HIDDEN_ROWS + tuple(x for x in dict.fromkeys(gone) if x[0] not in seen)
    with _PREFIX_LOCK:
        _rebuild_manifest()
    return refused


def hidden_rows():
    """숨긴 칸 [(경로, 라벨, 아이콘)] — 메뉴에는 안 서지만 주소가 열려야 하는 곳(데스크톱 셸 허용 목록·글 속 링크)이 더한다.
    라벨은 메뉴 이름(`screen_name`, 이슈 #20485)을 지난다."""
    return [(p, screen_name(p, lb), ic) for p, lb, ic in _HIDDEN_ROWS]


# 「대신」 짝(이슈 #20686) — 안 서는 쪽 경로 → 서는 쪽 경로. 두 플러그인이 한 자리를 바랄 때(`reg.menu(instead=)`) 한쪽만 선다. 저장된 자리
# (내 메뉴·첫 화면·「도구 모두」 차례)를 읽는 쪽이 `seat_of` 로 서는 쪽을 찾는다 — 저장값은 고치지 않아 되돌아가면 제 화면이 다시 선다.
# 대신 등록이 없으면 빈 사전이고 아무 출력도 바뀌지 않는다. 제자리에서 고치지 않고 통째로 갈아 끼운다.
STANDS = {}
_STOOD_DOWN = ()            # 자리를 내준 대신 화면 [(경로, 공장 이름)] — 검색 창에만 선다. 사이트가 숨긴 화면은 들지 않는다


def seat_of(path):
    """저장된 자리의 경로 → 지금 그 자리에 서는 화면."""
    return STANDS.get(path, path)


def stood_down():
    """자리를 내준 대신 화면 [(경로, 공장 이름)] — 메뉴에 없으니 `hotkeys.search_only` 가 검색 창에 세운다."""
    return _STOOD_DOWN


def settle_instead():
    """대신 등록을 정리해 한쪽만 세운다. 플러그인을 다 싣고 `apply_hidden` 으로 사이트 숨김을 건 뒤, 단축키와 내 메뉴를 데우기 전에 부른다
    (`mymenu.apply_site_hide`). 여러 번 불러도 같다.

    대신할 화면이 모집단에 서 있으면 대신 항목을 걷고(`apply_hidden` — 주소는 열린다), 없거나 숨었으면 대신 항목이 서서 바라던 글쇠를
    받는다. 서 있는 다른 화면이나 바로가기가 그 글자를 쓰면 빈 글자다 — 숨은 화면의 글자는 노는 글자다."""
    global STANDS, _STOOD_DOWN
    import stages
    live, stands, down = factory_names(), {}, []
    for path, (target, key) in _INSTEAD.items():
        if target in live:
            stands[path] = target
            if path in live:
                down.append((path, live[path]))
        elif path in live:
            stands.setdefault(target, path)
            used = {HOTKEY_DEFAULTS.get(p) for p in live} | set(EXT_HOTKEY_DEFAULTS.values())
            if key and key not in used:             # 이미 받았으면 제 글자가 `used` 에 있다 — 사람이 고친 글자를 덮지 않는다
                HOTKEY_DEFAULTS[path] = key
                cur = {p: ch for p, ch in hotkeys().items() if p != target}
                if key not in cur.values():
                    cur[path] = key
                set_hotkeys(cur, hotkeys_on(), hotkeys_promo())
    changed, STANDS = stands != STANDS, stands
    stages.set_stands(stands)
    _STOOD_DOWN = _STOOD_DOWN + tuple(down)
    apply_hidden([p for p, _lb in down])
    if changed:
        with _PREFIX_LOCK:
            _rebuild_manifest()                     # 앱 바로가기가 내 메뉴의 자리에서 나온다


# 외부 바로가기(이슈 #189 9항) — 콘솔 밖에 사는 도구. NAV·SUBNAV 에 안 넣는 이유: 저 둘은 콘솔
# **화면**의 SOT 라(GROUP·active 칩·dedupe 그물이 전부 그 전제) 외부 URL 을 섞으면 그 계약이
# 흐려진다. 드로어 말미에 절 하나로만 선다.
#
# 사람이 설정 화면에서 더한 「내 링크」(이슈 #20434, `set_my_links`)가 맨 앞이고, 나머지는 두 곳에서 온다
# (이슈 #1051, 결정 1049.11). site.toml `[[links]]`(`config.SITE_LINKS`)가 먼저 서고, 켠 플러그인이 `reg.link` 로 낸 것이
# 등록 순서대로 뒤에 붙는다(`add_ext_links`).
# code-server(이슈 #1015)는 콘솔 안 경로(`/o` 선택 창)지만 여기 선다 — 고르면 그 탭이
# code-server 로 넘어가는 「떠나는 링크」라 새 탭으로 열어야 하고, 화면 표에 넣으면
# 팔레트·하단 탭이 같은 탭으로 연다. 칸: (id, 라벨, URL). id 는 단축키 표의 키
# (`ext:<id>`)가 되니 바꾸면 사람이 고친 글자를 잃는다. 목록은 제자리에서 바꾼다.
EXT_LINKS = []
# 바로가기의 `g` 글자 공장값(이슈 #1015). 화면 표(HOTKEY_DEFAULTS)와 따로 두는 이유:
# 그 표는 「등재된 화면」의 SOT 라(골든·화면 경로 단언이 그 전제) 외부 URL 을 섞으면
# 계약이 흐려진다. 겹침은 hotkeys.validate 가 두 표를 합쳐 잰다. 글자는 링크가 정한다
# (site.toml `hotkey`, `reg.link(..., hotkey=)`) — 빈 값이면 글자 없이 링크만 든다.
EXT_HOTKEY_DEFAULTS = {}


def ext_key(link_id):
    """바로가기 id → 단축키 표의 키. 화면 경로(`/…`)와 안 겹치게 접두를 단다."""
    return "ext:" + link_id


def _link_plan(items):
    """검사를 마친 (바로가기 사본, 글자 공장값 사본, 넣을 항목). 안 되면 ValueError(사유).
    항목은 (id, 라벨, URL, 글자) 네 칸 — `config.SITE_LINKS` 의 줄이나 `plugin_registry.LinkItem`."""
    links, keys, todo = list(EXT_LINKS), dict(EXT_HOTKEY_DEFAULTS), []
    for it in items:
        lid, label, url, hk = it
        if (lid, label, url) in links and keys.get(ext_key(lid), "") == hk:
            continue            # 같은 것이 이미 들었다 — 콘솔 두 번 import(_menu_plan 과 같은 이유)
        why = config.link_problem(lid, label, url, hk)
        if why:
            raise ValueError(f"바로가기 {why}")
        if any(x == lid for x, _l, _u in links):
            raise ValueError(f"바로가기 {lid!r}: id 가 이미 있다")
        if hk and (not HK_RE.match(hk) or hk in keys.values() or hk in HOTKEY_DEFAULTS.values() or hk in HOTKEY_FIXED):
            raise ValueError(f"바로가기 {lid!r}: 단축키 {hk!r} 는 허용 밖이거나 이미 쓰인다")
        links.append((lid, label, url))
        if hk:
            keys[ext_key(lid)] = hk
        todo.append((lid, hk))
    return links, keys, todo


def check_ext_links(items):
    """넣지 않고 검사만 한다. 안 되면 ValueError(사유)."""
    _link_plan(items)


def add_ext_links(items):
    """검사한 뒤 EXT_LINKS(제자리)·EXT_HOTKEY_DEFAULTS·_HK 를 함께 바꾼다."""
    links, keys, todo = _link_plan(items)
    if not todo:
        return
    EXT_LINKS[:] = links
    EXT_HOTKEY_DEFAULTS.clear()
    EXT_HOTKEY_DEFAULTS.update(keys)
    cur = hotkeys()
    used = set(cur.values())
    # 글자 없는(또는 선점된) 새 칸도 빈 글자로 싣는다 — `hotkeys.load` 가 데운 캐시와 같은 모양(모든 칸)이어야
    # 데우기 전후로 `ui.hotkeys()` 가 같다(글자 없는 webpush 바로가기에서 test_keys 가 순서에 따라 갈렸다, #20074).
    add = {}
    for lid, hk in todo:
        if hk and hk not in used:
            add[ext_key(lid)] = hk
        elif ext_key(lid) not in cur:
            add[ext_key(lid)] = ""
    set_hotkeys({**cur, **add},
                hotkeys_on(), hotkeys_promo())


# 내 링크(이슈 #20434) — 사람이 설정 화면에서 더한 바로가기 [(id, 이름, 여는 주소)]. 정본은 `setting` 표의 `links.mine` 이고 `mylinks` 가
# 기동·저장 때 `set_my_links` 로 갈아 끼운다. 사이트 줄 앞에 선다. 짓기 프로세스는 셸 값(`links_shell`)으로 따라온다.
_MY_LINKS = ()
_MY_LINKS_LOCK = threading.Lock()      # 안에서 바깥을 부르지 않는다(`config.link_problem` 은 순수) — `mylinks._warm_lock` 아래서 잡혀도 순서가 한 방향이다


def set_my_links(rows):
    """앞서 세운 내 링크를 빼고 새 목록을 `EXT_LINKS` 맨 앞에 세운다. 그리다 던질 행(꼴·주소·UTF-8 로 못 내는 글자)과 이미 있는 id 는
    건너뛴다 — 저장값 하나가 모든 화면을 죽이지 않게 여기서는 던지지 않는다. 목록은 한 번에 갈아 끼운다(그리는 스레드가 여럿이다)."""
    global _MY_LINKS
    with _MY_LINKS_LOCK:
        old = {r[0] for r in _MY_LINKS}
        rest = [r for r in EXT_LINKS if r[0] not in old]
        seen, mine = {r[0] for r in rest}, []
        for row in rows or ():
            if not (isinstance(row, (list, tuple)) and len(row) == 3) or config.link_problem(*row, "") or row[0] in seen:
                continue
            try:
                "".join(row).encode("utf-8")
            except UnicodeEncodeError:
                continue
            seen.add(row[0])
            mine.append(tuple(row))
        EXT_LINKS[:] = mine + rest
        _MY_LINKS = tuple(mine)


def links_shell():
    """지금 선 내 링크의 JSON 꼴 `[[id, 이름, 여는 주소]…]` — 미리 짓기 ctx 의 셸 값(`console.target_ctx`)이라 바뀌면 다시 짓는다."""
    return [list(r) for r in _MY_LINKS]


# 팀 서버의 관리 첫 화면(이슈 #20046) — `server.portal.ADMIN_HOME` 과 같은 값이다(콘솔과 서버는 서로를 싣지 않아 따로 적고
# `tests/test_ext_links.py` 가 같음을 잰다). 서버 첫 주소는 내 콘솔로 보내므로 관리 화면은 이 메뉴로 들어간다.
TEAM_ADMIN_ID = "team-admin"
TEAM_ADMIN_LABEL = "팀 서버 관리"
TEAM_ADMIN_PATH = "/?admin=1"


def _team_link():
    """사이트 `[team] url` 이 있으면 관리 화면 바로가기 한 줄 — 없거나 꼴이 틀리면 없다(주소 잘못은 `watchdog team check` 몫)."""
    base = teamapi.url()
    row = (TEAM_ADMIN_ID, TEAM_ADMIN_LABEL, base + TEAM_ADMIN_PATH, "")
    return [row] if base.startswith(("http://", "https://")) else []


SITE_LINK_BAD = []     # (번호, 이름, 주소, 까닭) — 빠진 사이트 줄 전부. 설정 화면과 알림이 이것만 읽는다(이슈 #20434)


def _check_site_links():
    """site.toml 바로가기를 화면 글자와 서로에 대해 잰다 — 걸린 줄만 빼고 뜬다(이슈 #20434). 줄마다 하나씩 재야 들어간
    줄이 다음 줄과 견주어진다. 팀 서버 관리 줄이 그 뒤에 서고, 걸리면 번호 0 으로 적는다. 까닭은 `SITE_LINK_BAD` 에 든다."""
    bad = list(config.SITE_LINK_BAD)
    todo = [(no, row) for no, row in zip(config.SITE_LINK_NOS, config.SITE_LINKS)]
    todo += [(0, row) for row in _team_link()]
    for no, row in todo:
        try:
            links, keys, _todo = _link_plan([row])
        except ValueError as e:
            bad.append((no, row[1] if isinstance(row[1], str) else row[0], row[2], str(e).removeprefix("바로가기 ")))
            continue
        EXT_LINKS[:] = links
        EXT_HOTKEY_DEFAULTS.update(keys)
    SITE_LINK_BAD[:] = sorted(bad, key=lambda b: b[0])


_check_site_links()

# 초기 캐시에도 바로가기 글자를 싣는다 — _HK 는 이 표보다 위에서 지어지고, warm() 이
# DB 를 읽기 전(테스트·기동 직후)에도 드로어 배지가 같은 모양이어야 한다.
_HK = {"map": {**_HK["map"], **{ext_key(lid): "" for lid, _l, _u in EXT_LINKS}, **EXT_HOTKEY_DEFAULTS},
       "on": _HK["on"], "promo": _HK.get("promo", True)}


def _ditem(path, label, active, ic="", sub=False):
    on = " on" if path == active else ""
    cls = "ditem sub" if sub else "ditem"
    ic_html = icon(ic) + " " if ic else ""
    # `g` 코드 글자(이슈 #349) — 켬일 때만, 캐시에 글자가 있는 경로만.
    # KEYS_JS 가 이 속성으로 목적지를 찾고, 1180px+ 레일 배지가 이 값을 그린다.
    hk = hotkeys().get(path, "") if hotkeys_on() else ""
    hk_attr = f' data-hk="{esc(hk)}"' if hk else ""
    return _ren(path, label, active, f'<a class="{cls}{on}" href="{esc(addr(path))}"{hk_attr}>'
                f'{ic_html}{_dlb(label)}</a>')


def _dlb(label):
    """드로어 줄의 이름 글(이슈 #20485 판단 57) — 두 줄까지 접고 그 뒤만 말줄임하는 `span.dlb`, `title` 이 전체 이름. 드로어를 읽는
    스크립트(`web/sheet.js` `labelOf`·`web/keys.js` `nameOf`·`web/secretary.js`)는 이 `span` 의 글을 이름으로 읽는다."""
    return f'<span class="dlb" title="{esc(label)}">{esc(label)}</span>'


def _ren(path, label, active, row):
    """레일 지금 줄 입구(이슈 #20485 판단 29·71) — 지금 화면(`active`)이 모집단 화면 줄이고 고치기 화면이 아니면 그 줄 `row` 를
    `div.ritem` 으로 싸고 끝에 `edit_note` 단추(`a.dren`, `?rename=<경로>`)를 단다. 묶음 칸·검색·바깥 링크·메뉴 밖 주소는 그대로다.
    데스크톱 셸은 `.on` 을 칸마다 옮기므로 `web/desk.js` `renSync` 가 같은 꼴을 따라 옮긴다. 드로어 직계 자식을 도는 읽개는 `.ritem` 이면
    그 안 `a.ditem` 을 읽는다(`web/sheet.js`·`web/menucnt.js`·`web/keys.js`)."""
    if path != active or path == "/settings/menu" or path not in factory_names():
        return row
    say = esc(f"「{label}」 이름 바꾸기")
    return (f'<div class="ritem">{row}<a class="dren" href="{esc(addr("/settings/menu?rename=" + urllib.parse.quote(path, safe="")))}"'
            f' aria-label="{say}" title="{say}">'
            f'{icon("edit_note")}</a></div>')


def drawer_items(gpath, glabel, gic=""):
    """한 그룹 아래 서는 항목 [(경로, 라벨, 아이콘)] — SUBNAV + DRAWER_EXTRA(서브탭에 이미 선 경로는 접힌다).

    **드로어와 `hotkeys.screens()` 가 이 하나를 같이 쓴다**(이슈 #412 M4).
    갈라 두면 `/keys` 의 칸 목록과 레일이 다른 모집단을 갖는다 — `/dev` 를
    DRAWER_EXTRA 로 올렸을 때 실제로 그랬다: 레일엔 서는데 등재표엔 없어
    `g` 배지가 그 한 줄만 비었다(독립 리뷰 Important 5).

    `gic` 는 서브탭 없는 그룹의 대표 항목이 쓸 아이콘이다(이슈 #522) — 안 주면
    빈 문자열이라 `_ditem` 이 아이콘 없이 그린다(종전과 같은 출력).

    이름은 메뉴 이름(`screen_name`, 이슈 #20485)을 지난다 — 공장 이름은 `factory_names` 가 같은 순회(`_raw_items`)로 낸다."""
    return [(p, screen_name(p, lb), ic) for p, lb, ic in _raw_items(gpath, glabel, gic)]


def _raw_items(gpath, glabel, gic=""):
    """`drawer_items` 의 순회 — 이름은 공장 그대로. `drawer_items` 와 `factory_names` 가 나눠 쓴다(두 순회가 갈리지 않게).
    「폰 녹음」은 이은 폰이 없으면 여기서 뺀다 — 드로어·`/keys`·검색·내 메뉴 후보·하단 탭이 함께 따른다."""
    items = list(SUBNAV.get(gpath, ()))
    if not items and DRAWER_EXTRA.get(gpath):
        # 서브탭 없는 그룹에 추가 화면이 붙으면 그룹 대표도 절 안에 선다 —
        # extra 를 여기서 안 합치면 "전 화면 수록" 계약 함수가 항목을
        # 무증상으로 버린다(독립 리뷰 I-2).
        items = [] if gpath in HIDDEN else [(gpath, glabel, gic)]
    seen = {p for p, _l, _i in items}
    return items + [x for x in DRAWER_EXTRA.get(gpath, ()) if x[0] not in seen and (x[0] != APP_REC or _APP_PHONE)]


def ext_html():
    """메뉴의 「바로가기」 절 — 머리와 줄. 링크가 하나도 없으면(사이트 설정도 플러그인 등록도 내 링크도 없는 설치) 빈 글이다.

    새 탭으로 연다(콘솔을 떠나는 링크라 현재 화면을 잃지 않게). 켜짐 표시는 없다 — 외부 URL 은 콘솔 경로가 아니다. 접힌 메뉴
    (`folded`)에서는 「도구 모두」 안에 서는 꼴(`tfold`)이다. 머리와 줄마다 든 `data-ext` 는 설정 화면의 「내 링크」 카드가 저장한 뒤
    이 절만 갈아 끼우는 표지다(이슈 #20434) — 줄은 드로어의 직계 자식이어야 한다(폰 시트 `readMenu`)."""
    if not EXT_LINKS:
        return ""
    fold = folded()
    cls = " tfold" if fold else ""
    out = [f'<div class="dsect{cls}" data-ext>{"" if fold else icon("arrow_right_alt") + " "}바로가기</div>']
    # `data-hk`(이슈 #1015) — KEYS_JS 의 chord 가 이 속성으로 찾고, target=_blank 를
    # 보고 새 탭으로 연다. 레일 배지도 화면 줄과 같은 규칙으로 선다.
    hk = hotkeys() if hotkeys_on() else {}
    for lid, label, url in list(EXT_LINKS):
        ch = hk.get(ext_key(lid), "")
        hk_attr = f' data-hk="{esc(ch)}"' if ch else ""
        out.append(f'<a class="ditem sub{cls}" href="{esc(addr(url))}" target="_blank" '
                   f'rel="noopener"{hk_attr} data-ext>{esc(label)}</a>')
    return "".join(out)


def drawer(active):
    """전 화면 드로어(이슈 #140) — 좌상단 메뉴가 여는 본체.

    항목은 NAV·SUBNAV 를 **그대로 순회**해 만든다(+DRAWER_EXTRA). 별도 목록을
    들면 ESQD-141("두 곳에 나열된 순서가 갈리면 손가락 기억이 어긋난다")이
    재발한다 — 새 화면을 SUBNAV 에 올리면 드로어에는 저절로 실린다. 검색은
    어느 그룹에도 안 속하므로(이슈 #68 1항) 맨 끝에 홀로 선다.

    내 메뉴에 서는 칸이 있으면(`folded()`, 이슈 #1647) `_team_drawer` 가 같은 모집단을 첫 단계로 접어 그린다
    (이름은 이 그림을 처음 지은 팀 메뉴 이슈 #1346 에서 왔다).

    펼친 드로어도 「도구 모두」 사람 차례와 숨김(이슈 #20252)을 따른다 — 고치기 화면의 약속이 내 메뉴를 비운 사람에게도 선다.
    묶음은 공장 꼴 그대로이고 화면 옮김만 따른다(`tools_groups(factory=True)`, 이슈 #20514 판단 47 — 내 묶음은 내 메뉴가 빈 동안 쉰다).
    사람 값이 없으면 종전 그대로다(글자 하나까지). 있으면 묶음마다 `tools_groups` 의 칸에서 숨긴 화면을 빼고, 다 빠진 묶음은
    없고, 서브탭 없는 묶음이 제 칸 하나만 남으면 종전처럼 머리 없는 링크 하나다."""
    if folded():
        return _team_drawer(active)
    person = dict((g, items) for g, _l, _i, items in tools_groups(factory=True)) if (_TOOLS[0] or _TOOLS[1]) else None
    out = []
    for gpath, glabel, gic in NAV:
        items = drawer_items(gpath, glabel, gic)
        if person is not None:
            mine = [x for x in person.get(gpath, ()) if x[0] not in _TOOLS[1]]
            if not mine:
                continue                       # 칸이 다 숨었거나 다른 묶음으로 갔다
            if not (not items and [x[0] for x in mine] == [gpath]):
                items = mine                   # 서브탭 없는 묶음이 제 칸 하나뿐이면 아래 머리 없는 링크 갈래 그대로
        if not items:
            # 서브탭도 추가 화면도 없는 그룹은 소제목 없이 링크 하나 — 그 묶음의 대표 칸이라 메뉴 이름을 지난다(이슈 #20485)
            out.append(_ditem(gpath, screen_name(gpath, nav_label(gpath, glabel)), active, ic=gic))
            continue
        # 절 머리에 그룹 경로를 실어 둔다(이슈 #522) — 폰 시트가 이 DOM 을 읽어
        # 그룹별 항목을 모으기 때문이다(별도 목록을 두면 ESQD-141 재발).
        # **그룹의 라벨·아이콘은 여기 안 싣는다** — 하단 탭(`nav a`)이 이미 같은
        # 값을 그리고 있고(둘 다 `NAV` 가 SOT), 안 읽는 속성을 남기면 다음 사람이
        # 그게 계약인 줄 안다. `data-g` 없는 절(바로가기)은 그룹이 아니다.
        # `data-g` 는 하단 탭의 href(`group_root`)다 — 시트는 하단 탭 href 로 그룹을 세운다(판 E).
        out.append(f'<div class="dsect" data-g="{esc(addr(group_root(gpath)))}">'
                   f'{icon(gic)} {esc(nav_label(gpath, glabel))}</div>')
        # 하위 항목도 아이콘을 단다 — 시트의 2열 목록이 이 아이콘을 그대로 쓴다.
        out.extend(_ditem(p, lb, active, ic=ic, sub=True) for p, lb, ic in items)
    out.append(_ditem("/search", "검색", active, ic="search"))
    out.append(ext_html())
    return _drawer_wrap(out)


def _drawer_wrap(out):
    """드로어 껍데기(스크림·머리·접기 손잡이) 안에 항목 HTML 목록 `out` 을 싣는다 — 개인·팀 드로어가 같이 쓴다. 끝의 스크립트가 메뉴
    숫자를 붙인다(이슈 #20115)."""
    # 머리는 제품 이름 자리에 보는 저장소 고르개(이슈 #20179 판 4 작업 7, r2 판단 4·82) — 앱 이름은 창 제목·설치 앱 이름에 남는다.
    # 「다른 저장소 n」·「<저장소> 문제 n」·「<저장소> 줄 정지」 줄(`.dothers`)은 걷었다(이슈 #20485 4-2) — 고르개의 배지 자리(`.dscb`·`.dscr`)를 메뉴 숫자
    # 스크립트가 채운다(숫자는 HTML 에 싣지 않는다 — 미리 지은 본문·골든이 그대로다). 접기 손잡이는 맨 아래 줄로 옮겼다(`_rail_foot`, 판단 4).
    return ('<label class="scrim" for="mtog" aria-label="메뉴 닫기"></label>'
            '<aside class="drawer">'
            # 잠시 보기 동안은 고르개 뒤에 「이 화면만 X」(이슈 #20179 판 4 작업 8, 판단 81) — 「다른 저장소」 줄 앞, 둘 다 `order:1` 로 아래 줄
            f'<div class="dhead">{scope_trigger()}{peek_rail()}'
            f'<label class="dclose" for="mtog" aria-label="메뉴 닫기">'
            f'{icon("close")}</label></div>'
            f'{"".join(out)}{_rail_foot()}</aside><script src="{addr(MENUCNT_JS_URL)}"></script>'
            f'<script src="{addr(SCOPE_JS_URL)}"></script>')


def scope_trigger():
    """레일 머리의 보는 저장소 고르개(이슈 #20179 판 4 작업 7, r2 판단 82·78) — 두 줄: 위 12px 흐린 「보는 저장소」, 아래 이름. 이름은 이 기기가
    기억한 범위(`scope()` — 잠시 보기가 아니다, 판단 47)다. 누르면 고르개 판(`web/scope.js`, `data-scope-open`). 접힌 레일은 `source` 아이콘 하나와
    작은 배지(`.dscb` — 「다른 저장소 n」, 메뉴 숫자 스크립트가 채운다)이고 다른 저장소에 문제·줄 정지가 있으면 빨간 테(`.hot`)다. 펼친 레일은 수 배지 없이
    문제·줄 정지가 있을 때만 모서리의 빨간 배지(`.dscr`)가 서고, 무엇인지는 툴팁과 `aria-label` 이 말한다(이슈 #20485 4-2).
    `data-scope-token` 은 `POST /scope` 의 폼 토큰이다(이름이 `data-token` 이 아닌 까닭은 `flow_view.scope_to`)."""
    sc = scope()
    name = _scope.name(sc)
    key = " (g r)" if hotkeys_on() else ""
    return (f'<button type="button" class="dscope" data-scope-open data-scope-word="{esc(_scope.word_of(sc) or _scope.ALL)}"'
            f' data-scope-token="{esc(_page_token())}" aria-haspopup="dialog" aria-label="보는 저장소: {esc(name)} — 바꾸기"'
            f'{tip("보는 저장소 고르기" + key)}>{icon("source")}'
            f'<span class="dsc2"><span class="dsccap">보는 저장소</span><span class="dscn" data-scope-name>{esc(name)}</span></span>'
            f'{icon("expand_more")}<span class="dscb" aria-hidden="true" hidden></span><span class="dscr" aria-hidden="true" hidden></span></button>')


def _rail_foot():
    """레일 맨 아래 한 줄(#2345 판단 20·28·43) — 켬은 「이 화면 단축키 ?」(keys.js 가 누름을 받아 `?` 겹침을 연다,
    스크립트가 없으면 링크대로 `/keys`), 끔은 같은 자리가 「단축키 꺼짐 — 켜기」(단축키 화면으로 — 끄면 입구째 사라져
    돌아갈 길이 없던 r1 을 고쳤다). `ditem` 클래스를 쓰지 않는다 — 글자 표·표지·폰 시트가 `a.ditem` 을 화면 칸으로 센다.
    1180px 레일과 그 밑 마우스 창의 드로어에 선다(`.drfoot` 기본 display:none, 터치 폰엔 없다 — 판단 29, #20317 판단 11).
    접힌 레일은 아이콘만이라 끔 줄도 툴팁이 이름을 잇는다(시안 글 「단축키 화면에서 켠다」). 묶음 맨 위는 「보기 설정」 줄이다
    (`_view_row`, #20317 판단 10)."""
    # 레일 접기(#717 눈 게이트 1)는 이 줄 아래에 선다(이슈 #20179 판 4 — 머리 자리를 고르개가 가졌다, r2 판단 4). 아이콘 둘을 함께 싣고 CSS 가
    # 상태에 따라 하나만 그린다: 펼침엔 left_panel_close(접는다)·「레일 접기」, 접힘엔 left_panel_open(펼친다)·「레일 펴기」. 상태는 `html.navfold` +
    # localStorage `wd.navfold`(B=1: 브라우저에 기억, 모든 화면) — NAVFOLD_JS. 두 줄을 감싼 `.drfeet` 가 바닥에 붙는다.
    fold = ('<button class="dfold" type="button" aria-label="메뉴 접기" title="메뉴 접기·펼치기 (이 브라우저에 기억)">'
            f'{icon("left_panel_close")}{icon("left_panel_open")}<span class="lb lbf">레일 접기</span><span class="lb lbu">레일 펴기</span></button>')
    if hotkeys_on():
        return (f'<div class="drfeet">{_view_row()}<a class="drfoot" href="{esc(url("/keys"))}" data-wd-help{tip("이 화면 단축키")}>'
                f'{icon("keyboard")}<span class="lb">이 화면 단축키</span><kbd>?</kbd></a>{fold}</div>')
    return (f'<div class="drfeet">{_view_row()}<a class="drfoot off" href="{esc(url("/keys"))}"{tip("단축키 화면에서 켠다")}>'
            f'{icon("keyboard")}<span class="lb">단축키 꺼짐 — 켜기</span></a>{fold}</div>')


def view_sum(st=None):
    """보기 설정 꼬리 글(이슈 #20317 판단 30) — 「100% · 기본」. 크기는 데스크톱 값이다(레일·드로어는 마우스 창에 선다 — 폰 줄은
    `web/sheet.js` 가 기기 값으로 짓는다). 기기 스크립트(`web/view.js`)가 실린 뒤 기기 값으로 다시 쓴다."""
    st = st or request_view()
    names = dict(view.THEMES)
    return f"{view.pct(st.get('fz_desk', view.DEF))} · {names.get(st.get('theme'), view.THEMES[0][1])}"


def _view_row():
    """레일·드로어 바닥 묶음 맨 위 「보기 설정」 줄(이슈 #20317 작업 4, 판단 10·11·30·39) — 누르면 보기 설정 판(`web/view.js`
    `data-view-open`). 꼬리 글 `data-view-sum` 은 지금 값, 남기기 실패면 스크립트가 줄에 `vbad` 를 달아 `report_problem` 을 보인다.
    접힌 레일은 아이콘만 남고 툴팁이 값을 잇는다. 단축키를 꺼도 선다(단축키 줄과 따로다)."""
    s = view_sum()
    return (f'<button class="drfoot drview" type="button" data-view-open aria-haspopup="dialog" aria-expanded="false"'
            f'{tip(f"보기 설정 — {s} (관제소 전체)")}>{icon("tune")}<span class="lb">보기 설정</span>'
            f'<span class="dvv" data-view-sum>{esc(s)}</span><span class="msr dvbad" aria-hidden="true">report_problem</span></button>')


def compose_hint(verb, own_send=False, extra="", esc_word="칸에서 나가기"):
    """글 칸 아래 안내 줄(#2345 판단 25) — `data-wd-compose` 칸 셋(작업 흐름·이슈 상세·대화 면)의 폼 안에 둔다. 칸 밖이면
    「r 로 여기 쓰기」(단축키 켬일 때만 — `r` 은 키 자산이 받는다), 쓰는 중이면(`form:focus-within`) 「Ctrl Enter {verb} ·
    Esc 칸에서 나가기」(`esc_word` — Esc 가 칸을 접는 자리, 이슈 상세의 「기록 쓰기」는 「접기」). Ctrl Enter 보내기도 키 자산(`keys.js`)이 받아 끄면 먹지 않으므로 끔이면 Esc 만 적는다(Esc 복귀는
    늘 실리는 `kbdbase.js` 몫 — 판단 28). 칸이 Ctrl Enter 를 제 스크립트로 받으면(`own_send` — 대화 면은 `sessionchat.js`)
    끔에도 적는다. `extra` 는 그 뒤에 붙는 이미 이스케이프한 덧말이다(대화 면의 보내는 때·임시저장 키, 이슈 #20289). 어느 쪽이 보일지는 CSS 가 가른다. 폰(`pointer:coarse`)엔 없다(판단 29). 읽는 이름은 칸과 단추가 이미
    가지므로 `aria-hidden`."""
    on = hotkeys_on()
    out = '<span class="ch-out"><kbd>r</kbd> 로 여기 쓰기</span>' if on else ""
    send = (f'<kbd>Ctrl</kbd><kbd>Enter</kbd> {esc(verb)} · ' + extra) if on or own_send else ""
    return (f'<span class="cmphint" aria-hidden="true">{out}'
            f'<span class="ch-in">{send}<kbd>Esc</kbd> {esc(esc_word)}</span></span>')


# ── 접힌 메뉴(이슈 #1346 설계, 구현 #1350 — 개인 내 메뉴 #1647 가 물려받았다) ─────────────────────
# 접힌 메뉴의 모든 입구(하단 탭·레일·드로어·서브탭·앱 바로가기·`/keys`·팔레트 빈 입력·`/infra` 화면 카드)가 내 메뉴 캐시
# (`_MINE`)와 기존 모집단(`NAV`·`SUBNAV`·`DRAWER_EXTRA`·`GROUP`)에서 파생된다.
# `NAV` 를 첫 단으로 바꾸지 않는 까닭: `hotkeys.screens()`·팔레트·g 배지가 `NAV` 의 묶음마다 `drawer_items()` 를
# 돌아서, 바꾸면 그 모집단이 무너진다(#412 M4). 첫 단이 바꾸는 것은 순서와 머리뿐이다.

# 개인 모드 「내 메뉴」(이슈 #1647 설계 6.3) — 고른 화면 경로 튜플. DB 를 안 여는 `page()` 가 읽는 프로세스 캐시이고,
# 정본은 `setting` 표의 `menu.mine` 한 행이다(`mymenu.py` 가 기동·저장 때 `set_mine` 으로 갈아 끼운다).
# 튜플을 한 번에 대입하므로 여러 스레드가 읽어도 반쯤 바뀐 값이 없다.
_MINE = ()


def set_mine(paths):
    """내 메뉴 캐시 통째 교체 — 문자열만, 겹치면 앞 것을 남긴 튜플을 한 번에 대입한다. 앱 바로가기가 내 메뉴에서
    파생하므로 manifest 도 다시 짓는다(설계 6.5)."""
    global _MINE
    with _PREFIX_LOCK:
        _MINE = tuple(dict.fromkeys(p for p in paths if isinstance(p, str)))
        _rebuild_manifest()


# 메뉴 화면 이름(이슈 #20485 판 3 4-5) — 경로 → 내가 바꾼 메뉴 이름(`_NAMES`), 경로 → 하단 탭에만 쓰는 짧은 이름(`_TABS`). `_MINE` 과
# 같은 사정의 프로세스 캐시이고 정본은 `setting` 표의 `menu.names` 한 행이다. 사전을 통째로 갈아 끼우므로(제자리에서 고치지 않는다)
# 여러 스레드가 읽어도 반쯤 바뀐 값이 없다. 메뉴 모집단을 내는 자리(`drawer_items`·서브탭·`hidden_rows`·하단 탭·`page` 제목)가
# 아래 푸는 함수 둘(`screen_name`·`tab_name`)을 지나고, 그 자리를 읽는 모듈은 저절로 따라온다. 묶음 이름은 공장 그대로다(판 B, #20514).
_NAMES = {}
_TABS = {}


def set_names(names, tabs):
    """메뉴 이름 캐시 통째 교체 — 글 열쇠·빈 글 아닌 글 값만 남긴다. 앱 바로가기가 메뉴 이름을 싣으므로 manifest 도 다시 짓는다."""
    global _NAMES, _TABS

    def clean(d):
        return {k: v for k, v in (d or {}).items() if isinstance(k, str) and isinstance(v, str) and v} if isinstance(d, dict) else {}
    with _PREFIX_LOCK:
        _NAMES, _TABS = clean(names), clean(tabs)
        _rebuild_manifest()


def names_shell():
    """메뉴 이름 캐시의 JSON 꼴 `{"name": {경로: 이름}, "tab": {경로: 짧은 이름}}`(열쇠 차례) — 미리 짓기 ctx 의 셸 값이고
    (`console.target_ctx`·`render_target(adopt_shell=True)`) `menu_ver` 에 든다. 같은 캐시는 늘 같은 값이 나와야 지문이 흔들리지 않는다."""
    return {"name": dict(sorted(_NAMES.items())), "tab": dict(sorted(_TABS.items()))}


def screen_name(path, factory):
    """메뉴 자리(레일·드로어·시트·서브탭·제목·`/keys`·검색 등)에 설 화면 이름 — 내 이름, 없으면 `factory`(공장 이름)."""
    return _NAMES.get(path) or factory


def tab_name(path, factory):
    """하단 탭 칸에 설 이름 — 내 짧은 이름 > 내 메뉴 이름 > 플러그인 공장 짧은 이름(`TAB_LABELS`) > `factory`."""
    return _TABS.get(path) or _NAMES.get(path) or TAB_LABELS.get(path) or factory


def factory_names():
    """모집단(사이트 숨김을 뺀 `NAV` × SUBNAV·DRAWER_EXTRA, 서브탭 없는 묶음은 대표 칸)의 경로 → 공장 이름. 내 이름을 보지 않는다.
    한 경로가 두 번 서면 앞 것이다(`desk.menu_rows` 와 같다)."""
    out = {}
    for gpath, glabel, gic in NAV:
        for p, lb, _ic in _raw_items(gpath, glabel, gic) or [(gpath, glabel, gic)]:
            out.setdefault(p, lb)
    return out


def factory_name(path):
    """한 화면의 공장 이름 — 모집단에 없으면 사이트가 숨긴 칸(`_HIDDEN_ROWS`)에서, 그래도 없으면 None."""
    got = factory_names().get(path)
    if got is not None:
        return got
    return next((lb for p, lb, _ic in _HIDDEN_ROWS if p == path), None)


def _rebuild_manifest():
    """내 메뉴나 도메인 주소가 바뀐 뒤 — `MANIFEST`·`MANIFEST_URL` 을 갈아 끼우고 도메인 접두의 한 벌도 다음에 부를 때 다시 짓게 한다(설계 3.8).
    `_PREFIX_LOCK` 을 쥔 채 부른다 — 값 둘이 겹쳐 바뀌어도 옛 값으로 지은 것이 남지 않는다. 옛 manifest 자산은 지우지
    않는다 — 이미 그린 화면과 배포 게이트(`bin/deploy-console`)가 옛 주소를 두드린다."""
    global MANIFEST, MANIFEST_URL
    MANIFEST = manifest(config.BASE_PATH)
    MANIFEST_URL = _register_manifest(MANIFEST)
    _PREFIX_ASSETS.clear()


# 도메인 주소(이슈 #20149 판 2) — 「도메인으로 열기」가 켜져 있으면 `https://<팀 서버>/c/<아이디>`(끝 `/` 없음), 꺼져 있으면 빈 값.
# `page()` 가 DB 를 열지 않게 `_MINE` 처럼 프로세스 캐시로 둔다. 콘솔이 뜰 때와 켜고 끌 때 `set_domain` 으로 갈아 끼운다(`console._domain_sync`).
_DOMAIN = ""
_DOMAIN_UP = None            # 중계가 이어져 있나 — 콘솔이 거는 함수. 켜져 있어도 끊겼으면 안 열리는 주소다


def set_domain(url):
    """도메인 주소 캐시 교체. 직접 주소로 깐 앱의 이름이 이 값에서 갈리므로 바뀌면 manifest 도 다시 짓는다."""
    global _DOMAIN
    url = (url or "").rstrip("/")
    with _PREFIX_LOCK:
        if url != _DOMAIN:
            _DOMAIN = url
            _rebuild_manifest()


# 음성 메시지를 받을 수 있나(이슈 #20347) — 앱 바로가기가 갈린다. 받아쓰기 제공자는 플러그인이라 이 모듈의 import 뒤에 실리므로
# `console` 이 플러그인을 실은 다음 `set_voice` 로 알린다(그 전에는 꺼짐).
_VOICE = False


def set_voice(on):
    """음성 켬끔 캐시 교체 — 바뀌면 manifest 를 다시 짓는다."""
    global _VOICE
    on = bool(on)
    with _PREFIX_LOCK:
        if on != _VOICE:
            _VOICE = on
            _rebuild_manifest()


def set_domain_up_source(fn):
    global _DOMAIN_UP
    _DOMAIN_UP = fn


def domain():
    """도메인 주소(끝 `/` 없음) — 「도메인으로 열기」가 꺼져 있으면 빈 값."""
    return _DOMAIN


def domain_up():
    """도메인 주소가 지금 열리나 — 켜져 있고 중계가 이어져 있다."""
    return bool(_DOMAIN and _DOMAIN_UP is not None and _DOMAIN_UP())


def set_domain_note(on):
    """이 요청이 그리는 화면에 「이 주소는 예비 길이다」 줄을 세울 수 있나 — POST 가 그린 화면은 같은 주소를 다시 열 수 없어 끈다."""
    _REQ.domain_note = bool(on)


def domain_note(target=None, cls="domnote"):
    """직접 주소로 연 화면 위의 한 줄(이슈 #20149 판 2) → (머리 스크립트, 머리 스타일, 줄). 도메인이 안 열리거나 도메인으로 온 요청이면
    빈 글 셋이라 그 화면은 글자 하나까지 전과 같다. 링크는 `web/domainnote.js` 가 누를 때 지금 주소로 다시 짓는다. 여기서 그리는 값은
    스크립트가 꺼진 브라우저 몫이다(`target` 은 접두 뗀 앱 주소, 안 주면 이 요청의 경로). 닫기 단추는 없다(이슈 #20219 판단 9)."""
    if config.request_is_relay() or not getattr(_REQ, "domain_note", True) or not domain_up():
        return "", "", ""
    d = domain()
    dom_href = d + (target or request_path() or "/")
    return (f'<script src="{addr(DOMAINNOTE_JS_URL)}"></script>', f'<link rel="stylesheet" href="{addr(DOMAINNOTE_CSS_URL)}">',
            f'<div class="{cls}" role="note">{icon("info")}<span class="tx"><span>이 주소는 예비 길이다 — 평소에는 도메인으로 연다</span> '
            f'<a href="{esc(dom_href)}" data-dn-open="{esc(d)}" target="_blank" rel="noopener">이 화면을 도메인으로 열기</a></span></div>')


def first_tier():
    """첫 단계 경로 — 내 메뉴 캐시(`_MINE`, 이슈 #1647 — 빈 튜플이면 지금 메뉴와 같다)에서 `NO_FIRST_TIER` 를 뺀 것
    (차례 유지, 이슈 #2417 판단 3). 자리를 내준 화면은 서는 쪽으로 읽는다(`seat_of`, 이슈 #20686 — 둘 다 저장돼 있으면 앞 자리 하나).
    캐시 자체는 저장값 그대로 둔다."""
    return tuple(dict.fromkeys(seat_of(p) for p in _MINE if p not in NO_FIRST_TIER))


# 이은 폰이 하나라도 있나(이슈 #20594 판 4) — 「폰 녹음」 칸이 서는 조건. 정본은 `app_phone` 표이고 `applink` 가 기동·잇기·끊기 때 갈아 끼운다
# (`_MINE` 과 같은 사정의 프로세스 캐시 — 미리 짓기에는 ctx 셸 값 `phone` 으로 간다)
_APP_PHONE = False


def set_app_phone(on):
    global _APP_PHONE
    _APP_PHONE = bool(on)


def app_phone():
    return _APP_PHONE


def menu_ver():
    """내 메뉴 판 — `first_tier()` 를 줄로 이은 글의 sha256 앞 8자(이슈 #20200 판단 41). 폰 단계 껍데기가 싣고, 메뉴를 고치면 바뀐다.
    메뉴 이름(이슈 #20485)이 있으면 `names_shell()` JSON 한 줄을 더한다 — 이름을 바꿔도 껍데기가 하단 탭을 다시 받는다. 이름이 없으면
    종전 값 그대로다. 「도구 모두」 저장값(차례·숨김·묶음 이름·지운 묶음, 이슈 #20514)도 있을 때만 `tools_shell()` 을 한 줄 더한다 —
    살려 둔 칸의 메뉴 시트가 옛 묶음으로 남지 않게 껍데기가 새 메뉴를 받는다."""
    text = "\n".join(first_tier())
    if _NAMES or _TABS:
        text += "\n" + json.dumps(names_shell(), sort_keys=True, ensure_ascii=False)
    if any(_TOOLS):
        text += "\n" + json.dumps(tools_shell(), sort_keys=True, ensure_ascii=False)
    if _APP_PHONE:
        text += "\nphone"                  # 첫 폰을 잇거나 마지막 폰을 끊으면 「폰 녹음」 칸이 서고 빠진다(이슈 #20594)
    text += "\nretap=" + _NAV_RETAP       # 다시 누르기 설정(이슈 #20564) — 바꾸면 열린 껍데기도 하단 줄을 다시 받는다
    text += "\nfind=" + _NAV_FIND         # 「검색」 칸 설정(이슈 #20619) — 같은 까닭
    return hashlib.sha256(text.encode()).hexdigest()[:8]


# 첫 화면(이슈 #20010) — 내 메뉴 고치기 화면에서 따로 고른 경로. 빈 값은 고르지 않음(이슈 화면, #20145 판 2). 정본은 `setting` 표의
# `menu.home` 한 행이고 `mymenu.py` 가 기동·저장 때 `set_home` 으로 갈아 끼운다(`_MINE` 과 같은 사정의 프로세스 캐시).
_HOME = ""


def set_home(path):
    global _HOME
    _HOME = path if isinstance(path, str) else ""


def home_path():
    """첫 화면 — 관제소 주소(`/`)를 열 때 보낼 화면. 고른 화면이 내 메뉴에 서 있을 때만 그 화면이고(꺼진 플러그인
    화면·내 메뉴에서 빠진 화면은 서지 않는다), 아니면 `/issues`(이슈)다 — 「지금」은 이슈 화면으로 합쳤다(#20145 판 2).
    저장값이 `/`(옛 「지금」)여도 `/issues` 다 — `/` 로 돌려보내면 들머리 302 가 제자리를 돈다. 메뉴 칸과 무관하게 지킨다."""
    home = seat_of(_HOME)
    if home and home != "/" and home in {p for p, _l, _i in _mine_first()}:
        return home
    return "/issues"


def _fold_rows():
    """(묶음 행, 경로→칸) — 「도구 모두」의 모집단. 묶음 행은 `NAV` 순서의 (그룹 경로, 라벨, 아이콘, [칸…])이고, 칸은
    `drawer_items`(서브탭 없는 묶음은 대표 칸 하나)다. `hotkeys.screens()` 와 모집단이 같다."""
    rows = [(gpath, glabel, gic, drawer_items(gpath, glabel, gic) or [(gpath, screen_name(gpath, glabel), gic)])
            for gpath, glabel, gic in NAV]
    by_path = {p: (p, lb, ic) for _g, _l, _i, items in rows for p, lb, ic in items}
    return rows, by_path


def menu_groups():
    """모집단 묶음(지금 묶음 차례) — 내 메뉴와 무관하다. `fold_layout` 이 쓰는 `_fold_rows` 와 같은 원천이라 목록을 두 번
    적지 않는다. 사람이 고친 「도구 모두」 차례는 `tools_groups` 다(고치기 화면이 그쪽을 읽고, 이쪽은 기본 자리 `data-dg`·`data-di`).
    [(그룹 경로, 그룹 라벨, 그룹 아이콘, [(경로, 라벨, 아이콘)…])]."""
    return _fold_rows()[0]


# 「도구 모두」 사람 차례(이슈 #20252, 묶음 고치기 #20514) — `(차례, 숨김, 묶음 이름, 지운 묶음)`. 차례는 `((묶음 열쇠, (화면 경로…)), …)` 로
# 묶음 차례·묶음 안 차례·묶음을 옮긴 화면을, 숨김은 「도구 모두」에 안 세울 화면 경로를, 묶음 이름은 열쇠 → 내가 지은 이름을, 지운 묶음은
# 세우지 않을 공장 묶음 열쇠를 든다. 묶음 열쇠는 공장 묶음이면 `NAV` 경로, 사람이 더한 묶음이면 `+n`(`NEW_GROUP_RE`)이다. 정본은 `setting` 표의
# `menu.tools` 한 행이고 `mymenu.py` 가 기동·저장 때 `set_tools` 로 갈아 끼운다(`_MINE` 과 같은 사정의 프로세스 캐시). 넷을 튜플 하나로
# 바꿔 끼워야 그리는 스레드가 새 차례와 옛 이름을 섞어 보지 않는다. 사이트 숨김(`apply_hidden`)이 먼저다 — 모집단에서 걷힌 화면은
# 차례에 남아 있어도 서지 않는다. 숨김은 메뉴(드로어·레일·폰 메뉴 시트)에서만 빼고 주소·g 키·팔레트·검색은 그대로다.
_TOOLS = ((), frozenset(), {}, frozenset(), {})
NEW_GROUP_RE = re.compile(r"\+[1-9][0-9]{0,5}")       # 새 묶음 열쇠 — `/` 로 시작하지 않아 `addr` 이 주소로 보지 않는다. `fullmatch` 로 잰다
NEW_GROUP_ICON = "label"       # 새 묶음 아이콘 하나(판단 38) — 메뉴의 묶음 머리는 글자만이라 현황의 「모든 화면」만 그린다


def set_tools(order, hide, names=None, gone=(), team=None):
    """「도구 모두」 사람 차례 캐시 통째 교체 — 글자 아닌 칸은 버린다. `names` 는 묶음 열쇠 → 지금 이름, `gone` 은 지운 공장 묶음(이슈 #20514),
    `team` 은 공장 묶음 열쇠 → 팀이 건 이름(이슈 #20622, 묶음이 공장 꼴로 서는 자리가 `nav_label` 로 읽는다). 팀 이름이 바뀌면 앱 바로가기의
    묶음 라벨이 따라오게 manifest 도 다시 짓는다."""
    global _TOOLS
    new = (tuple((g, tuple(p for p in ps if isinstance(p, str))) for g, ps in (order or ()) if isinstance(g, str)),
           frozenset(p for p in (hide or ()) if isinstance(p, str)),
           {g: v for g, v in (names or {}).items() if isinstance(g, str) and isinstance(v, str) and v},
           frozenset(g for g in (gone or ()) if isinstance(g, str)),
           {g: v for g, v in (team or {}).items() if isinstance(g, str) and isinstance(v, str) and v})
    with _PREFIX_LOCK:
        changed = new[4] != _TOOLS[4]
        _TOOLS = new
        if changed:
            _rebuild_manifest()


def nav_label(gpath, factory):
    """공장 묶음 라벨(`NAV`)을 바로 그리는 자리에 설 이름 — 팀이 건 묶음 이름, 없으면 `factory`(이슈 #20622). 내 묶음 이름은 이 자리에서 쉰다."""
    return _TOOLS[4].get(gpath) or factory


def tools_shell():
    """「도구 모두」 캐시의 JSON 꼴 `{"order": [[묶음, [화면…]]…], "hide": [화면…(글자 차례)]}` — 미리 짓기 ctx 의 셸 값이다
    (`console.target_ctx`·`render_target(adopt_shell=True)`, 이슈 #20252). 같은 캐시는 늘 같은 값이 나와야 지문이 흔들리지 않는다.
    묶음 이름 `names`(열쇠 차례)와 지운 묶음 `gone`(글자 차례)은 비지 않을 때만 싣는다(이슈 #20514 — 묶음을 안 고친 사람의 지문은 그대로).
    고치기 화면도 지금 묶음 이름과 지운 묶음을 여기서 읽는다."""
    order, hide, names, gone, team = _TOOLS
    out = {"order": [[g, list(ps)] for g, ps in order], "hide": sorted(hide)}
    if names:
        out["names"] = dict(sorted(names.items()))
    if gone:
        out["gone"] = sorted(gone)
    if team:
        out["team"] = dict(sorted(team.items()))
    return out


def tools_hidden():
    """사람이 「도구 모두」에서 숨긴 화면 경로(frozenset)."""
    return _TOOLS[1]


def standing_groups(order, names, gone):
    """서는 묶음 `[(열쇠, 지금 이름, 아이콘, 공장 이름)]` — 메뉴에 서는 차례(이슈 #20514). `order` 는 묶음 열쇠 차례이고 새 묶음의 공장 이름은
    빈 글이다. 캐시를 보지 않아 저장 검사(`mymenu`)도 초안으로 부른다.

    `order` 에 든 서는 묶음이 그 차례로 서고, 거기 없는 공장 묶음은 `NAV` 에서 앞선 묶음 가운데 가장 가까운 서는 묶음 바로 뒤, 없으면 맨 앞이다
    (저장 뒤 생긴 묶음이 이웃 곁에 선다). 이름 없는 새 묶음과 지금 `NAV` 에 없는 공장 열쇠(은퇴한 `/`, 사이트가 숨긴 묶음)는 건너뛴다.
    `gone` 이 모든 묶음을 지워 설 묶음이 없으면 `gone` 을 무시한다 — 화면이 설 자리가 없는 메뉴는 없다."""
    fac = {g: (lb, ic) for g, lb, ic in NAV}
    new = {g for g in order if NEW_GROUP_RE.fullmatch(g) and names.get(g)}
    live = [g for g in fac if g not in gone]
    if not live and not new:
        live = list(fac)
    seq = [g for g in dict.fromkeys(order) if g in new or g in live]
    for i, g in enumerate(live):
        if g not in seq:
            seq.insert(seq.index(live[i - 1]) + 1 if i else 0, g)      # 앞 묶음은 앞 바퀴에서 이미 섰다
    return [(g, names.get(g) or fac[g][0], fac[g][1], fac[g][0]) if g in fac else (g, names[g], NEW_GROUP_ICON, "") for g in seq]


def tools_groups(factory=False):
    """사람 차례를 입힌 모집단 묶음 — `menu_groups` 와 같은 꼴(이슈 #20252). 묶음의 차례·이름·새 묶음·지운 묶음은 `standing_groups` 가 정한다
    (이슈 #20514). 칸이 다 빠진 묶음도 빈 목록으로 남는다. 모집단 밖 경로·모르는 묶음은 건너뛴다. 숨김은 거르지 않는다.

    차례에 적힌 칸이 먼저 그 묶음에 서고, 차례에 없는 칸(새로 켠 화면 등)은 제 기본 묶음에서 기본 차례의 앞 칸 바로 뒤(앞 칸이 다른 묶음으로
    갔으면 그 앞 칸, 없으면 맨 앞)에 선다. 제 기본 묶음을 지웠으면 기본 차례의 앞 화면이 지금 사는 묶음에서 그 바로 뒤, 앞 화면이 없으면 첫
    묶음 끝이다(판단 50 — 지운 묶음을 저절로 되살리지 않고 화면도 잃지 않는다).

    `factory` 면 묶음은 공장 꼴(`NAV` 의 이름과 차례) 그대로이고 공장 묶음 사이의 화면 옮김만 입힌다 — 내 메뉴가 빈 기본 모양의
    드로어가 읽는다(판단 47)."""
    rows, by_path = _fold_rows()
    order, _hide, names, gone, _team = _TOOLS
    if factory:
        names, gone = {}, ()
    if not (order or names or gone):
        return rows
    heads = ([(g, lb, ic) for g, lb, ic, _items in rows] if factory
             else [(g, lb, ic) for g, lb, ic, _fac in standing_groups([g for g, _ps in order], names, gone)])
    out = {g: [] for g, _lb, _ic in heads}
    home = {}                                   # 경로 → 선 묶음 목록
    for g, paths in order:
        if g not in out:
            continue
        for p in map(seat_of, paths):
            if p in by_path and p not in home:
                out[g].append(by_path[p])
                home[p] = out[g]
    for g, _l, _i, items in rows:
        own, anchor = out.get(g), None
        for x in items:
            if x[0] not in home:
                lst = own if own is not None else home[anchor[0]] if anchor is not None else out[heads[0][0]]
                lst.insert(lst.index(anchor) + 1 if anchor is not None else 0 if own is not None else len(lst), x)
                home[x[0]] = lst
                anchor = x
            elif own is None or home[x[0]] is own:
                anchor = x
    return [(g, lb, ic, out[g]) for g, lb, ic in heads]


def _group_row_of(path):
    """`path` 가 든 내 묶음 행(`tools_groups` 의 한 줄, 이슈 #20514). 메뉴 칸이 없는 화면(`/usage`·`/projects`)은 `GROUP` 의 공장 묶음으로 찾고,
    그 묶음을 지웠거나 모르는 주소면 None. 접힌 메뉴(`folded()`)의 서브탭과 묶음 꼬리가 읽는다."""
    groups = tools_groups()
    return (next((r for r in groups if any(x[0] == path for x in r[3])), None)
            or next((r for r in groups if r[0] == GROUP.get(path)), None))


def group_label_of(path):
    """그 화면이 든 묶음의 지금 이름 — 검색 창·팔레트의 묶음 꼬리(이슈 #20514 판단 62). 접힌 메뉴면 내 묶음 이름, 내 메뉴가 빈 기본 모양이면
    공장 묶음 이름이다(판단 47). 설 묶음이 없으면 빈 글."""
    if folded():
        row = _group_row_of(path)
        return row[1] if row else ""
    return next((nav_label(g, lb) for g, lb, _ic in NAV if g == GROUP.get(path)), "")


def _mine_first():
    """내 메뉴(`first_tier()`) 가운데 지금 모집단에 서는 칸 [(경로, 라벨, 아이콘)], `_MINE` 순서(이슈 #1647 설계 6.1·6.3).
    꺼진 플러그인 화면·`/search`·바로가기 같은 모집단 밖 값은 건너뛴다. 모드를 보지 않는다."""
    tier = first_tier()
    if not tier:
        return []
    _rows, by_path = _fold_rows()
    return [by_path[p] for p in tier if p in by_path]


def folded():
    """메뉴가 접힌 꼴(첫 단 + 「도구 모두」)인가 — 내 메뉴에 서는 칸이 하나 이상일 때(이슈 #1647 설계 6.1). 고른 칸이 모두 꺼진 화면이면 거짓이고 메뉴는 지금 모양이다."""
    return bool(_mine_first())


def fold_layout(*, drop_hidden=False):
    """(첫 단계, 머리 없는 칸, 묶음) — 「도구 모두」의 순서 규칙(결정 3·7) 하나. 드로어·`/keys`·`/infra` 화면 카드·
    팔레트 꼬리가 이 함수를 같이 쓴다. 묶음 안 차례와 묶음 옮김은 사람 차례(`tools_groups`, 이슈 #20252)를 따르고,
    `drop_hidden` 이면 사람이 숨긴 화면도 뺀다 — 메뉴(드로어·레일, 그것을 읽는 폰 메뉴 시트)만 그렇게 부른다.

    - 첫 단계: [(경로, 라벨, 아이콘)] 첫 단계 표 순서. 라벨·아이콘은 모집단(`drawer_items`)의 그 화면 값이다.
    - 머리 없는 칸: 늘 빈 목록이다. 첫 단 줄과 이름이 같은 묶음의 머리를 떼던 규칙은 팀 메뉴 몫이었고, 개인 접힌
      메뉴는 그 머리도 남긴다(이슈 #1647 판단 21). 부르는 쪽의 꼴을 지키려고 자리만 남겼다.
    - 묶음: [(그룹 경로, 그룹 라벨, 그룹 아이콘, [칸…])] 지금 묶음 이름·순서 그대로, 첫 단계 화면을 뺀 칸. 칸이 다 빠진
      묶음은 없다."""
    tier = first_tier()
    _rows, by_path = _fold_rows()
    first = [by_path[p] for p in tier if p in by_path]
    hide = _TOOLS[1] if drop_hidden else frozenset()
    loose, groups = [], []
    for gpath, glabel, gic, items in tools_groups():
        rest = [x for x in items if x[0] not in tier and x[0] not in hide]
        if not rest:
            continue
        groups.append((gpath, glabel, gic, rest))
    return first, loose, groups


def fold_screens():
    """`fold_layout` 을 화면 한 줄씩 편 것 — [(경로, 라벨, 꼬리 묶음 이름, 첫 단계인가)]. 첫 단계와 머리 없는 칸은
    꼬리가 빈 값이다(결정 7). 모집단은 `hotkeys.screens()` 와 같다(같은 `drawer_items` 를 돈다)."""
    first, loose, groups = fold_layout()
    return ([(p, lb, "", True) for p, lb, _i in first] + [(p, lb, "", False) for p, lb, _i in loose]
            + [(p, lb, glabel, False) for _g, glabel, _gi, items in groups for p, lb, _i in items])


def _tditem(path, label, active, ic="", *, sub=False, tool=False, quick=False, tail="", edit=False):
    """팀 드로어 한 줄. `tool` = 「도구 모두」 안(닫히면 CSS 가 숨긴다 — DOM 에는 남는다, g 키가 찾는다),
    `quick` = 폰 시트 빠른 이동의 고정 칸(맡길 거리·검색), `edit` = 개인 접힌 메뉴의 끝 줄 「내 메뉴 고치기」(폰 시트가
    `data-edit` 로 찾는다, 이슈 #1647). 표식 클래스는 `tfold` 다 — `tl` 은 셸 CSS 의 시간순 기록
    (`.tl{padding:0}`·`.tl::before` 세로선)이라 쓰면 묶음 머리 여백이 사라지고 레일에 세로선이 그어진다."""
    on = " on" if path == active else ""
    cls = "ditem" + (" sub" if sub else "") + (" tfold" if tool else "")
    hk = hotkeys().get(path, "") if hotkeys_on() else ""
    attrs = ((f' data-hk="{esc(hk)}"' if hk else "") + (' data-quick="1"' if quick else "")
             + (' data-edit="1"' if edit else ""))
    ic_html = icon(ic) + " " if ic else ""
    return _ren(path, label, active, f'<a class="{cls}{on}" href="{esc(addr(path))}"{attrs}>{ic_html}{_dlb(label)}{tail}</a>')


def _team_drawer(active):
    """접힌 레일·드로어(이슈 #1346 결정 2·3·17·46) — 첫 단, 「도구 모두」, 그 안의 묶음·검색·바로가기와 끝 줄
    「내 메뉴 고치기」. 「도구 모두」 안의 줄과 묶음 머리는 `aside.drawer` 의 **직계 자식**이다 — 폰 시트의
    `readMenu` 가 직계 자식만 돈다(관문 2회차 답 7). 펼침 단추(1180px 이상)와 묶음 머리 글(1180px 미만 드로어)을
    같은 HTML 에 두고 CSS 가 하나만 보인다.

    첫 단은 내 메뉴(이슈 #1647 설계 6.4), 묶음 머리 글은 「~ 묶음」이다. 「도구 모두」는 사람 차례대로 서고 사람이 숨긴 화면은
    빠진다(이슈 #20252 — 주소는 그대로 열린다)."""
    first, loose, groups = _auto_seat(*fold_layout(drop_hidden=True))
    out = [_tditem(p, lb, active, ic) for p, lb, ic in first]
    out.append('<button class="dtools" type="button" aria-expanded="false">'
               f'{icon("expand_more")} 도구 모두</button><div class="dtoolsh">도구 모두</div>')
    out.extend(_tditem(p, lb, active, ic, sub=True, tool=True, quick=True) for p, lb, ic in loose)
    for gpath, glabel, _gic, items in groups:
        # 접힘 안의 묶음 머리는 글자만(시안 3 토큰 계획 — 「기록」 mic 은 회의록 몫인데 팀 모드엔 회의록이 없다).
        head = f"{glabel} 묶음"
        out.append(f'<div class="dsect tfold" data-g="{esc(addr(gpath))}">{esc(head)}</div>')
        out.extend(_tditem(p, lb, active, ic, sub=True, tool=True) for p, lb, ic in items)
    # 끝 줄(검색·바로가기·내 메뉴 고치기) 앞 가름선(이슈 #20485 판단 56) — 검색이 마지막 묶음 칸처럼 읽혔다. `a.ditem` 이 아니라 읽개가 건너뛴다
    out.append('<div class="dsep tfold" aria-hidden="true"></div>')
    out.append(_tditem("/search", "검색", active, "search", sub=True, tool=True, quick=True))
    out.append(ext_html())
    out.append(_tditem("/settings/menu", "내 메뉴 고치기", active, "edit", sub=True, tool=True, edit=True))
    return _drawer_wrap(out)


# 기술지원 자동 자리(이슈 #20243 판단 5, 판 3 리뷰 Important 1) — 내 메뉴에 「이슈」가 있고 「기술지원」이 없으면 드로어(데스크톱 레일·폰
# 메뉴 시트)의 첫 단 「이슈」 바로 뒤에 「기술지원」을 세운다. 「도구 모두」 안은 접혀 그 수(호박)와 경고 표지가 안 보여서다. 사람이 내 메뉴에
# 넣었으면 그 자리를 따르고, 사람이 「도구 모두」에서 숨겼거나 사이트가 숨긴 화면이면 세우지 않는다. 저장값(`menu.mine`)·하단 탭·고치기
# 화면·서브탭은 그대로다 — 드로어 그림 한 곳만 바꾼다(되돌리기는 `_auto_seat` 와 `_team_drawer` 의 한 줄).
FIELD_AFTER = ("/issues", "/field")
# 대화(이슈 #20544 판단 2)도 같은 까닭으로 같은 자리를 쓴다 — 「이슈」 바로 뒤이고 기술지원이 있으면 그 앞이다. `_auto_seat` 가 기술지원을
# 먼저 세우고 대화를 같은 자리에 세워 앞으로 민다.
TALK_AFTER = ("/issues", "/talk")
# 아이디어(이슈 #20744)는 「회의록」 바로 뒤다 — 내 메뉴를 고른 사람에게 새 화면이 접힌 채 잊히지 않게 한다. 회의록 플러그인의 화면이라 경로를
# 글자로만 적는다. 플러그인을 끈 관제소에서는 `factory_names` 에 없어 서지 않는다.
THOUGHTS_AFTER = ("/meetings", "/thoughts")
# 이름을 바꾼 화면의 옛 이름 — 검색 창이 이것으로도 찾는다(`palette.items`, 이슈 #20838). 사람이 바꾼 이름과 달리 공장 이름이 바뀐 것이다
WAS_NAMES = {"/thoughts": "녹음한 생각"}
AUTO_ROWS = (TALK_AFTER, FIELD_AFTER, THOUGHTS_AFTER)   # 저절로 서는 셋, 앞 화면이 같으면 서는 차례 — 고치기 화면(`mymenu_page`)이 읽는다


def field_auto(tier, mine, hidden, pair=FIELD_AFTER):
    """화면 하나가 앞 화면 뒤에 저절로 서는가 — `tier` 는 서는 첫 단 경로, `mine` 은 내 메뉴 저장값, `hidden` 은 「도구 모두」 숨김.
    `pair` 는 (앞 화면, 저절로 서는 화면)이고 `AUTO_ROWS` 의 한 줄이다(공장값은 기술지원).
    사이트가 숨긴 화면은 모집단(`factory_names`)에 없어 서지 않는다. 드로어(`_auto_seat`)와 고치기 화면(`mymenu_page`)이
    같은 조건을 읽는다(이슈 #20485 판단 63)."""
    after, path = pair
    return after in tier and path not in mine and path not in hidden and path in factory_names()


def _auto_seat(first, loose, groups):
    hidden = tools_hidden()
    for after, path in reversed(AUTO_ROWS):
        tier = [p for p, _l, _i in first]
        if not field_auto(tier, _MINE, hidden, (after, path)):
            continue
        row = next((x for _g, _gl, _gi, items in groups for x in items if x[0] == path), None)
        if row is None:
            continue
        i = tier.index(after) + 1
        groups = [(g, gl, gi, [x for x in items if x[0] != path]) for g, gl, gi, items in groups]
        groups = [g for g in groups if g[3]]
        first = first[:i] + [row] + first[i:]
    return first, loose, groups


def _team_nav(active, solo=False):
    """팀 하단 탭(결정 5·21·31) — 첫 단계 넷과 주소 없는 「메뉴」 칸. 「메뉴」는 드로어 토글의 label 이라 스크립트
    없이도 드로어를 연다(폰에서는 시트 스크립트가 가로채 메뉴 시트를 연다). 접힌 화면(메뉴 안, 첫 단계 밖)에서는
    「메뉴」가 켜지고, 메뉴 밖 주소에서는 아무것도 켜지지 않는다.

    개인 접힌 메뉴(이슈 #1647 판단 26·68)는 서는 고른 칸의 앞 넷만 싣고, 다섯째부터의 고른 화면과 `/settings/menu` 에서도
    「메뉴」가 켜진다.

    「메뉴」 앞에 「검색」 칸이 늘 선다(이슈 #2400 — 폰에서 메뉴를 열지 않고 한 번에). 데스크톱 머리 돋보기와 같이 `data-swopen`
    이라 스크립트가 있으면 검색 창을, 없으면 링크대로 `/search` 를 연다. `/search` 에서는 「메뉴」 대신 이 칸이 켜진다.
    360px 폭에서 오른쪽 64px(FAB 자리)을 뺀 296px 을 여섯 칸이 나눠 칸마다 약 49px 이다."""
    first, _loose, _groups = fold_layout()
    first = first[:4]
    tier = {p for p, _l, _i in first}
    menu_on = active not in tier and (active in GROUP or active == "/settings/menu")
    # 칸 글은 `span.ntl` 이 싼다(이슈 #20485 판단 57 — 두 줄까지 접고 `title` 이 메뉴 이름). 이름 `tl` 은 셸의 시간순 기록 세로선이라 쓰지 않는다.
    # 칸 이름을 읽는 단계 셸(`web/stage.js` `label`)은 이 `span` 의 `title`, 없으면 글을 읽는다.
    # 보기 줄을 가진 칸은 `data-views`(이슈 #20564 — 길게 누르면 보기 고르개, 켜진 칸을 다시 누르면 다음 보기)를 싣는다. 주소는 칸 `href` 와
    # 같이 `addr` 를 거친다. 켜지지 않은 칸도 싣는다(그 화면의 그 보기로 바로 간다, 판단 7)
    def cell_views(p):
        rows = nav_views(p)
        if not rows:
            return ""
        data = esc(json.dumps([[addr(a), n] for a, n in rows], ensure_ascii=False, separators=(",", ":")))
        return f' data-views="{data}" aria-haspopup="menu" aria-description="길게 누르면 보기를 고른다"'

    cells = "".join(
        f'<a href="{esc(addr(p))}" class="{"on" if p == active else ""}"{cell_views(p)}>'
        f'<span class="ic msr">{esc(ic)}</span><span class="ntl" title="{esc(lb)}">{esc(tab_name(p, lb))}</span></a>'
        for p, lb, ic in first)
    cells += (f'<a href="{esc(addr("/search"))}" class="nsearch{" on" if active == "/search" else ""}" data-swopen>'
              '<span class="ic msr">search</span><span class="ntl">검색</span></a>')
    cells += (f'<label class="nmenu{" on" if menu_on else ""}" for="mtog">'
              '<span class="ic msr">menu</span><span class="ntl">메뉴</span></label>')
    return f"<nav{' data-solo' if solo else ''} data-retap=\"{_NAV_RETAP}\" data-find=\"{_NAV_FIND}\">{cells}</nav>"


def _team_subnav(active):
    """팀 서브탭(결정 6) — 첫 단계 화면에는 없다. 접힌 화면은 그 묶음에서 첫 단계를 뺀 형제가 둘 이상일 때만."""
    group, items = _team_sub(active)
    if not items:
        return ""
    out = "".join(_subchip(path, label, active) for path, label, _ic in items)
    # 펼친 메뉴와 같은 표지(`data-subnav`, 내 묶음 열쇠 — 새 묶음은 `+n`) — 메뉴 숫자(web/menucnt.js)가 「기술지원」 칩에 수를 달고 폰 서브탭 줄이 오른쪽
    # 32px 를 흐린다(이슈 #20243 판단 5·57). web/swipe.js 넘기기는 「지금」 묶음(`"/"`)만 읽어 이 줄에 닿지 않는다.
    return f'<div class="chips" data-subnav="{esc(group)}">{out}</div>'


def _team_sub(active):
    """팀 서브탭의 `(내 묶음 열쇠, 칩 행)` — 첫 단계 화면은 빈 목록, 접힌 화면은 첫 단계를 뺀 형제가 둘 이상일 때만 그 형제.

    형제는 내 묶음(`_group_row_of`)을 따른다(이슈 #20514 판단 46) — 레일·메뉴 시트와 서브탭의 묶음이 갈리면 「여기가 어디」가 거짓이 된다.
    칩으로 서는 화면은 서브탭 표(`SUBNAV`)의 화면뿐이라 드로어 전용 화면(`DRAWER_EXTRA`)은 빠지고, 사람이 숨긴 화면은 남는다(숨김은 메뉴 몫이다)."""
    tier = set(first_tier())
    row = None if active in tier else _group_row_of(active)
    if row is None:
        return "", []
    chips = {p for items in SUBNAV.values() for p, _l, _ic in items}
    items = [x for x in row[3] if x[0] in chips and x[0] not in tier]
    return (row[0], items) if len(items) >= 2 else ("", [])


def _team_sub_rows(active):
    """팀 서브탭 칩 행 `[(경로, 이름, 아이콘)]` — `_team_sub` 의 둘째 칸."""
    return _team_sub(active)[1]


# ── 셸 정적 자산(이슈 #356) ──────────────────────────────────────────────
# 화면마다 CSS 96KB + JS 87KB 를 **인라인으로** 실어 보내던 자리다. 폰은
# WireGuard 터널 너머라 그 184KB 가 매 이동마다 다시 갔고, 인라인이라 브라우저가
# 캐시할 수 있는 조각이 한 톨도 없었다(`<link>`·`<script src>` 0건 실측).
#
# 이름에 **내용 해시**를 박는다(`shell.<12자>.css`). 손으로 올리는 버전 상수를
# 쓰지 않는 이유: 올리는 걸 잊으면 낡은 셸이 1년짜리 캐시에 갇힌다 — 잊을 수
# 있는 게이트는 게이트가 아니다. 해시는 본문에서 나오므로 CSS·JS 한 글자만
# 바뀌어도 URL 이 저절로 갈린다.
#
# 서빙은 **메모리에서 한다** — import 때 본문을 바이트로 쥐고 요청마다 디스크를
# 읽지 않는다. 다만 JS 본문의 출처는 이제 `web/*.js` 파일이라(`_web`, 이슈 #735)
# 배포(`bin/deploy-console`)가 `web/` 을 `*.py` 와 함께 옮기고 드리프트도 잰다.
# 그 복사를 빠뜨리면 배포 사본의 import 가 죽어 콘솔이 재시작 루프에 빠진다.
# 아이콘 폰트가 빈 화면으로 나가던 것보다 크게 터지는 자리다.
_ASSETS = {}


def _register_asset(stem, ext, ctype, text):
    """내용주소 자산 한 건을 등록하고 그 URL 을 돌려준다."""
    data = text.encode()
    name = f"{stem}.{hashlib.sha256(data).hexdigest()[:12]}.{ext}"
    _ASSETS[name] = (data, ctype, name.split(".")[1])
    return "/assets/" + name


def shell_asset(name):
    """`/assets/<이름>` 한 건 → (bytes, Content-Type, ETag). 없으면 None.

    사전 조회라 `..`·슬래시가 낀 이름은 그대로 빗나간다 — 경로를 만들지 않는다. 칸 판(`slot-<지문>-…`)은 처음 묻는 때
    원본에서 짓는다 — 이름만으로 되짓는 값이라 다른 프로세스가 지은 문서나 재시작 뒤 요청에도 답한다."""
    got = _ASSETS.get(name)
    if got is None and name.startswith(_SLOT_PFX):
        base_name = name[len(_SLOT_PFX):]
        src = None if base_name.startswith("slot-") else _ASSETS.get(base_name)   # 칸 판의 칸 판은 없다 — 주소를 겹쳐 물어도 안 쌓인다
        if src and name.endswith(".css"):
            data = slot_css(src[0].decode()).encode()
            got = _ASSETS[name] = (data, src[1], hashlib.sha256(data).hexdigest()[:12])
    if got is None and name.startswith(_COL_PFX) and name.endswith(".css"):     # 대화 칸 판(`col_doc`) — 칸 판과 같은 길
        base_name = name[len(_COL_PFX):]
        src = None if base_name.startswith(("slot-", "col-")) else _ASSETS.get(base_name)
        if src:
            data = col_css(src[0].decode()).encode()
            got = _ASSETS[name] = (data, src[1], hashlib.sha256(data).hexdigest()[:12])
    return got


# ── 칸 문서의 폭 문턱(이슈 #20088) ──────────────────────────────────────
# 칸(iframe) 안 미디어 질의는 창이 아니라 **레일을 뺀 칸 폭**을 본다. 그대로 두면 1280 창의 칸(1040)이 1180 문턱 밑이라 검색 칸·
# 「새 이슈」·상세 판이 없는 좁은 꼴로 선다. 그래서 칸 문서가 싣는 CSS 는 폭 값을 「그 창의 칸 폭」으로 옮긴 판이다. 레일 폭은
# `shell.css` 의 `--rail` 세 값과 `desk.css` 의 아이콘 줄 56. JS 의 `matchMedia` 는 `web/slot.js` 가 같은 셈으로 옮긴다
# (`tests/test_desk.py` 가 둘을 견준다).
_SLOT_RAILS = ((1600, 252), (1280, 240), (1180, 216), (768, 56), (0, 0))


def slot_width(px):
    """창 폭 문턱 `px` 이상인 창의 칸이 가질 수 있는 가장 작은 폭. 레일은 창이 넓어질 때 함께 넓어져 칸이 도로 좁아지는 자리가
    있으니(1179 창의 칸 1123, 1180 창의 칸 964) 위 구간의 첫 값까지 본다 — 그래야 문턱 순서가 뒤집히지 않는다."""
    rail = next(r for at, r in _SLOT_RAILS if px >= at)
    return min([px - rail] + [at - r for at, r in _SLOT_RAILS if at > px])


def _slot_cond(m):
    kind, val = m[1], float(m[2])
    edge = val if kind == "min" else math.floor(val) + 1
    return f"{kind}-width:{slot_width(edge) - (edge - val):g}px"


_WIDTH_RE = re.compile(r"(min|max)-width:\s*(\d+(?:\.\d+)?)px")
_MEDIA_RE = re.compile(r"@media[^{]+")
_STYLE_RE = re.compile(r"<style[^>]*>.*?</style>", re.S)
_CSS_LINK_RE = re.compile(r'(<link rel="stylesheet" href="[^"]*/assets/)([^"/]+\.css")')
# 옮기는 셈이 바뀌면 주소도 바뀌어야 한다(자산은 1년 캐시) — 셈이 낸 결과의 지문이다
_SLOT_PFX = "slot-" + hashlib.sha256("".join(
    _WIDTH_RE.sub(_slot_cond, f"(min-width:{w}px)(max-width:{w}px)(max-width:{w}.98px)") for w in range(300, 2000)).encode()).hexdigest()[:6] + "-"


def slot_css(text):
    """`@media` 머리의 폭만 옮긴다 — 선언의 `max-width` 와 `@container` 는 그대로."""
    return _MEDIA_RE.sub(lambda m: _WIDTH_RE.sub(_slot_cond, m[0]), text)


def slot_doc(doc):
    """칸 문서 한 장 — 싣는 CSS 를 칸 판으로, 글 속 `<style>` 도 같은 셈으로. `desk.css` 는 칸 폭으로 쓴 파일이라 뺀다."""
    doc = _STYLE_RE.sub(lambda m: slot_css(m[0]), doc)
    return _CSS_LINK_RE.sub(lambda m: m[0] if m[2].startswith("desk.") else m[1] + _SLOT_PFX + m[2], doc)


# ── 대화 칸 문서의 폰 문턱(이슈 #20544) ──────────────────────────────────
# `/talk` 의 오른쪽 칸은 iframe 이라 그 안 미디어 질의가 창이 아니라 칸 폭을 본다. 1280 창의 칸은 624 라 767 문턱에 걸려 마우스 화면인데
# 폰 꼴로 선다. 두 칸은 본문 880 부터 서고 목록이 360 이상을 먹으니 칸의 가장 좁은 폭은 본문 880 − 목록 360 = 520 이다 — 그래서 이 문서만
# 폰 문턱을 519(데스크톱 쪽 질의는 520)로 옮긴다. 손가락 질의(`(max-width:1179px) and (pointer:coarse)`)는 그대로라 폰은 폰 꼴이다.
# 한 자리(`col_doc`)에서 문서의 `<style>`·`<script>` 와 싣는 CSS 를 함께 옮긴다 — CSS 와 JS 의 문턱이 갈리면 꼴이 반씩 섞인다.
_COL_Q = {"(max-width:767px)": "(max-width:519px)", "(min-width:768px)": "(min-width:520px)"}
_COL_RE = re.compile("|".join(map(re.escape, _COL_Q)))
_COL_PFX = "col-" + hashlib.sha256(repr(sorted(_COL_Q.items())).encode()).hexdigest()[:6] + "-"     # 값이 바뀌면 주소도 바뀐다
_COL_BLOCK_RE = re.compile(r"<(style|script)\b[^>]*>.*?</\1>", re.S)


def col_css(text):
    """폰 문턱 질의만 옮긴다 — CSS 의 `@media` 머리와 JS 의 `matchMedia` 글이 같은 꼴이다."""
    return _COL_RE.sub(lambda m: _COL_Q[m[0]], text)


def col_doc(doc):
    """대화 칸 문서 한 장(이슈 #20544) — 대화 목록 옆 칸에 실은 일반 대화(`wdiw=1`)만 `talkview.render_page` 가 부른다."""
    doc = _COL_BLOCK_RE.sub(lambda m: col_css(m[0]), doc)
    return _CSS_LINK_RE.sub(lambda m: m[1] + _COL_PFX + m[2], doc)


_JS_CTYPE = "text/javascript; charset=utf-8"

# 모든 화면이 싣는 조각들. **순서가 계약이다** — page() 가 내던 순서 그대로
# 이어 붙인다. 사이에 `;` 를 끼우는 것은 ASI 보험이다: 지금 14개는 전부 `;`
# 나 `}` 로 끝나지만, 뒷날 누가 세미콜론 없이 끝내면 다음 조각 첫 줄과 한
# 문장으로 붙어 **조용히** 다른 코드가 된다.
# 저장하면 맨 위로 튕기는 것을 막는다(사용자 피드백 2026-09-21). 이 콘솔의
# 폼은 전부 POST → 302 → 새 GET 이라 브라우저가 스크롤을 0 으로 놓는다 —
# 143행짜리 목록에서 판정 한 번, 메뉴 항목 한 번마다 보던 자리를 잃으면
# "훑으며 처리한다"가 성립하지 않는다.
#
# **앵커(`#i123`)가 아니라 좌표를 되돌리는 이유**: 앵커는 그 행을 화면
# **맨 위**로 올려 붙여 앞뒤 맥락이 날아가고, 저장 뒤 사라지는 행(보관·
# 판정 확정)에는 붙일 앵커 자체가 없다.
#
# 키는 하나이고 경로를 값 안에 담는다 — 경로별 키를 쓰면 상세로 튕기는
# 동작(고정 등)이 쓰고 간 값이 sessionStorage 에 영영 남는다. 되돌린 값은
# **읽는 즉시 지운다**: 안 지우면 사용자가 손으로 맨 위로 올린 뒤 새로고침
# 했을 때 화면이 제멋대로 도로 내려간다.
#
# 적용은 두 번(DOMContentLoaded·load)뿐이다. rAF 로 계속 밀면 그 사이 손으로
# 스크롤하는 사람과 싸운다 — 이 콘솔은 로컬이라 load 가 금방 온다.
SCROLL_KEEP_JS = _web("scroll_keep.js")
# 결정 카드의 「볼 것」이 이슈 본문의 절이면 제자리에서 펼친다(이슈 #20839) — 카드가 이슈 상세·대화·지금 시트에 다 서서 셸 번들에 싣는다
SEESEC_JS = _web("seesec.js")

# 쓰던 글을 이 기기에 남긴다(이슈 #20683) — `form[data-draft]` 를 기기 저장소에 적고 되살리는 `window.wdKeep`. 판과 시트, 새로 받기,
# 셸의 묻는 셈이 읽으니 셸 번들에 싣는다. 처음 값과 달라졌나의 규칙도 여기 있고 `FRESH_JS` 가 부른다.
KEEP_JS = _web("keep.js")
# 글 쓰는 중 신호(이슈 #20877, `window.wdTyping`) — 새 버전을 저절로 까는 일이 치는 사람 앞에서 콘솔을 다시 켜지 않게 한다. 셸 번들에 싣고,
# 번들을 안 싣는 셸 문서 둘(`desk`·`stageshell`)과 공유 화면(`share_page`)은 `TYPING_JS_URL` 로 따로 싣는다. 주소는 `window.WD_BASE` 를 읽어 `_web` 이다.
TYPING_JS = _web("typing.js")

# 늘 실리는 키 바탕(이슈 #2345 판단 26·27·28) — 행 모집단·Esc 복귀·거르기 칸 ↓/Enter·`a.kjump`·키 글자 읽기·Shift 두 번.
# 단축키를 꺼도 남아야 하므로 켬일 때만 실리는 키 자산(KEYS_JS)이 아니라 셸 번들 **끝 쪽**(뒤는 Ctrl+K 의 PALETTE_JS 하나)에
# 둔다 — 키 자산보다 먼저 돌고(`window._kb0` 를 keys.js·palette.js 가 받는다), 그 문서 keydown 듣개보다 먼저 달린다.
KBDBASE_JS = _web("kbdbase.js")

# 화면 신선도(이슈 #20004 설계 2.2) — 뒤로가기·탭 복귀 다시 받기, 보이고 포커스가 있는 위층 창의 `GET /fresh` 긴 대기, 바쁜 화면의
# 「새 변경 있음」 줄. 모든 화면이 물려받게 셸 번들 **맨 끝**에 둔다 — 본문 안 인라인 화면 스크립트(`next.js`·`flow.js`)는
# 번들보다 **먼저** 돌며 `window.wdFresh.refresh` 를 걸고(그래서 양쪽 다 `||{}` 로 잇는다), 숫자 키 답 유예는 키 자산
# (keys.js, 번들 뒤)의 `window._keyActs.graceOn()` 을 그때그때 읽는다. 주소는 `window.WD_BASE`.
FRESH_JS = _web("fresh.js")
# 알림 탭의 두 짝(이슈 #20043) — `NOTEOVER_JS` 는 보던 화면 위에 알림 화면을 덮는 판, `NOTEBACK_JS` 는 덮지 못해 창을 옮겼을 때의
# 「보던 화면으로」 단추다. 뒤엣것은 승인 화면(`permask`)도 인라인으로 싣는다.
NOTEOVER_JS = _web("noteover.js")
NOTEBACK_JS = _web("noteback.js")

# 조수(이슈 #20111 판 3) — `/secretary` 로 가는 누름 하나의 규칙, 상태 받기·칠하기, 대화 고르기(`window.wdSec`). 어느 화면에나 조수
# 단추·메뉴 줄·`g 9` 이 있어 셸 번들에 싣는다. 키 자산(keys.js `chord`)과 검색 창(`go`)은 누를 때 `wdSec.claim` 을 읽는다.
SECRETARY_JS = _web("secretary.js")
# 조수 창(이슈 #20243 판 2) — 오른쪽 패널(폰은 아래 시트)과 창 머리(`window.wdSecWin`). 조수 공용 스크립트 바로 뒤 — 그 상태(`wdSec`)를 읽는다.
SECWIN_JS = _web("secwin.js")
# 폰 하단 줄의 고르개(이슈 #20564) — 누른 칸 위에 서는 목록과 밀어서 떼는 손짓. 끝 단추(바로 뒤)와 하단 칸이 쓴다. 단계 껍데기 문서는 따로 싣는다.
NAVPICK_JS = _web("navpick.js")
# 폰 하단 끝 단추의 길게 누르기와 대화·지원 자리(이슈 #20544·#20564) — 조수 창 뒤에 선다(누름이 그 창을 닫는다). 단계 껍데기 문서는 따로 싣는다.
PHONESLOT_JS = _web("phoneslot.js")
# 켜진 하단 칸을 다시 누르면 다음 보기, 길게 누르면 보기 고르개, 칸 아래 점(이슈 #20564) — 고르개 뒤에 선다. 단계 껍데기 문서는 따로 싣는다
NAVVIEWS_JS = _web("navviews.js")
# 폰 하단 「검색」 칸의 두 단계 누름(이슈 #20619) — 단계 껍데기 문서는 따로 싣는다
FINDPRESS_JS = _web("findpress.js")
ISSUEWIN_JS = _web("issuewin.js")
HERASK_JS = _web("herask.js")
HERASK_ICONS_JS = _web("herask_icons.js")       # 리포트 열람의 인라인 SVG 표(`ask_float`) — 그 창은 아이콘 글꼴을 못 받는다
# 단계 뒤로 단추(이슈 #20200 판 1) — 폰 머리 `a.stg-back` 과 대화 면 「‹」의 동작(앞 화면이면 뒤로, 바로 들어왔으면 부모로 바꿔 가기)과
# 이름 고치기(`window.wdStage`). 셸 번들에서 `FRESH_JS` 바로 앞에 둔다. 주소는 `window.WD_BASE` 를 읽어 접두 글자가 없다 — `_web` 이다.
STAGEBACK_JS = _web("stageback.js")
# 보기 값 저장소(이슈 #20317 작업 3) — 테마·글자 크기를 바꾸고 남기고 다른 창을 따르는 `window.wdView`. 셸 번들 맨 앞(뒤 조각이 읽는다)이고,
# 셸 번들을 안 싣는 셸 문서(`desk`·`stageshell`)는 `VIEW_JS_URL` 로 따로 싣는다. 주소는 뿌리 `data-view-save` 를 읽어 접두 글자가 없다 — `_web` 이다.
VIEW_JS = _web("view.js")

# 굽기만 든 자산(이슈 #20442) — `wdBake` 가 없는 문서(패널·별도 창)의 팀원 마킹이 받아 싣는다. 주소는 마킹 스크립트 앞에 적는다(접두는 `WD_BASE`).
BAKE_JS_URL = _register_asset("bake", "js", _JS_CTYPE, BAKE_JS)
MARK_KEEPER_PART = f"window.wdBakeUrl={json.dumps(BAKE_JS_URL)};\n" + MARK_KEEPER_JS
# 새 이슈 창 속(이슈 #20485 판 2 3-1) — 셸 번들에 넣지 않는 따로 자산이다(넣으면 셸 해시가 바뀌어 모든 화면의 바이트가 바뀐다, `ISSUEWIN_JS_URL` 과 같은 논거).
# 창 틀(`SECWIN_JS`)이 처음 열 때 이 주소로 한 번 싣는다. 주소는 창 틀 앞에 적는다(접두는 `WD_BASE`). 셸 문서는 `desk.render_shell` 이 같은 줄을 싣는다
NEWISSUE_JS_URL = _register_asset("newissue", "js", _JS_CTYPE, NEWISSUE_JS)
NEWISSUE_URL_PART = f"window.wdNewIssueUrl={json.dumps(NEWISSUE_JS_URL)};\n" + NEWDRAFT_JS

# PC 붙기의 암호(이슈 #20898) — 터미널 화면이 싣고, 여는 길(`TERMOPEN_JS`)은 이 브라우저가 허락받았는지 물을 때만 이 주소로 한 번 싣는다
TERMWIRE_JS_URL = _register_asset("termwire", "js", _JS_CTYPE, TERMWIRE_JS)
TERMOPEN_PART = f"window.wdTermWireUrl={json.dumps(TERMWIRE_JS_URL)};\n" + TERMOPEN_JS

SHELL_JS_PARTS = (VIEW_JS, SUBMIT_GUARD_JS, SECRETGATE_JS, SCROLL_KEEP_JS, KEEP_JS, TYPING_JS, FRAG_JS, SEESEC_JS, CODE_JS, TOAST_URL_JS, RECENT_JS,
                  REORDER_JS, PEEK_JS, ZOOM_JS,
                  BACKLAYER_JS, FAB_JS, FABLOAD_JS, LOADSTRIP_JS, LAYERKEYS_JS, TIP_JS, NAVFOLD_JS, MARK_STORE_JS, MARK_JS, MARK_KEEPER_PART, SEARCH_JS, INFIND_JS, TERMOPEN_PART, SEARCHWIN_JS, KBDBASE_JS,
                  PALETTE_JS, NOTEOVER_JS, NOTEBACK_JS, APPBRIDGE_JS, SECRETARY_JS, NEWISSUE_URL_PART, SECWIN_JS, NAVPICK_JS, NAVVIEWS_JS, PHONESLOT_JS, FINDPRESS_JS, STAGEBACK_JS, FRESH_JS)

def css_with_base(base):
    """셸 CSS 본문(`SHELL_CSS` — shell.css 와 조수 CSS) — 글꼴 주소(`url(/assets/…)`)에 경로 접두를 붙인다. 접두가 비면
    `SHELL_CSS` 그대로(글자 하나까지 같다). CSS 는 내용주소 자산이라 import 때 한 번 정해진다 — 접두는 기동 설정이지 요청마다
    바뀌는 값이 아니다."""
    return SHELL_CSS.replace("url(/assets/", f"url({base}/assets/") if base else SHELL_CSS


SHELL_CSS_URL = _register_asset("shell", "css", "text/css; charset=utf-8", css_with_base(config.BASE_PATH))
SHELL_JS_URL = _register_asset("shell", "js", _JS_CTYPE,
                               "\n;\n".join(SHELL_JS_PARTS))
# 조건부 셋은 따로 둔다 — 화면마다 실리는 조합이 달라(크롬 유무·단축키 on/off)
# 한 덩이로 묶으면 안 쓰는 화면까지 지고 간다. 셋 다 캐시되면 이동마다 0바이트다.
SHEET_JS_URL = _register_asset("sheet", "js", _JS_CTYPE, SHEET_JS)
PANEL_JS_URL = _register_asset("panel", "js", _JS_CTYPE, PANEL_JS)
# 화면 보내기(이슈 #20110)는 누를 때만 쓰므로 셸 묶음과 갈라 `defer` 로 싣는다. 패널 화면(`chrome=False`)에는 첫 판에 안 싣는다.
SCREENSEND_JS_URL = _register_asset("screensend", "js", _JS_CTYPE, BAKE_JS + "\n;\n" + SCREENSEND_JS)
POPOUT_JS_URL = _register_asset("popout", "js", _JS_CTYPE, POPOUT_JS)
# 칸 하나 꼴 셸(이슈 #20445 판 2)이 그리는 레일·서랍·빠른 액션의 키와 툴팁 — 화면 문서는 공용 묶음(`SHELL_JS_PARTS`)으로 받는다
RAILKEYS_JS_URL = _register_asset("railkeys", "js", _JS_CTYPE, LAYERKEYS_JS + "\n;\n" + TIP_JS)
# 부하 띠(이슈 #20769) — 셸 번들을 안 싣는 단계 껍데기(`stageshell`)의 몫. 껍데기에는 `.fab` 이 없어 FABLOAD_JS 는 판정(`pure`)만 내고 멈춘다
LOADSTRIP_JS_URL = _register_asset("loadstrip", "js", _JS_CTYPE, FABLOAD_JS + "\n;\n" + LOADSTRIP_JS)
# 밀기 엔진을 자산으로 싣는 화면(파일 첫 화면 `codeview.render_landing`, 회의록 목록)이 쓰는 주소.
SWIPE_JS_URL = _register_asset("swipe", "js", _JS_CTYPE, SWIPE_JS)
# 폰 공유로 온 파일을 넣을 자리 고르기(이슈 #20652, `share_page`) — 제 문서(`/app/share`)만 싣는다.
SHARE_CSS = _web("share.css")
SHARE_JS = _web("share.js")
SHARE_CSS_URL = _register_asset("share", "css", "text/css; charset=utf-8", SHARE_CSS)
SHARE_JS_URL = _register_asset("share", "js", _JS_CTYPE, SECRETGATE_JS + NEWISSUE_URL_PART + DECSEND_JS + SHARE_JS)   # 셸 번들이 없는 문서라 새 이슈 창 속 자산의 주소를 여기 싣는다(접두는 `web/secwin.js` 가 붙인다). DECSEND 는 결정의 초안을 넣는 저장이다
# 사진을 줄여 올리기(이슈 #20792) — 셸 번들에 넣지 않고 쓰는 화면만 싣는다(넣으면 모든 화면의 바이트가 바뀐다).
PHOTOSEND_JS = _web("photosend.js")
PHOTOSEND_JS_URL = _register_asset("photosend", "js", _JS_CTYPE, PHOTOSEND_JS)
# 보관 현황 비우기 화면(이슈 #20485 6-2, `retention_clean_page`) — 목록 칸을 끄고 켤 때 요약·단추 수와 숨은 `skip` 을 고치고,
# 확인 화면 제목에 첫 초점을 둔다. 그 화면만 싣는다.
RETENTION_CLEAN_JS = _web("retention_clean.js")
RETENTION_CLEAN_JS_URL = _register_asset("retention_clean", "js", _JS_CTYPE, RETENTION_CLEAN_JS)
# 이슈 그림 화면들이 함께 쓰는 바탕(이슈 #20806) — 그 화면만 싣는다. 색·글자 크기를 셸 CSS 에서 읽으니 셸 문서에만 선다.
GRAPHKIT_CSS = _web("graphkit.css")
GRAPHKIT_JS = _web("graphkit.js")
GRAPHKIT_CSS_URL = _register_asset("graphkit", "css", "text/css; charset=utf-8", GRAPHKIT_CSS)
GRAPHKIT_JS_URL = _register_asset("graphkit", "js", _JS_CTYPE, GRAPHKIT_JS)
# 「이슈 둘레」(이슈 #20806) — 셈(around_layout)과 화면(around)을 가른다. `around_page.render_page` 만 싣는다.
AROUND_LAYOUT_JS = _web("around_layout.js")
AROUND_LAYOUT_JS_URL = _register_asset("around_layout", "js", _JS_CTYPE, AROUND_LAYOUT_JS)
AROUND_JS = _web("around.js")
AROUND_JS_URL = _register_asset("around", "js", _JS_CTYPE, AROUND_JS)
AROUND_CSS = _web("around.css")
AROUND_CSS_URL = _register_asset("around", "css", "text/css; charset=utf-8", AROUND_CSS)
# 「최근 2주」(이슈 #20806) — 셈(river_layout)과 화면(river)을 가른다. `river_page.render_page` 만 싣는다.
RIVER_LAYOUT_JS = _web("river_layout.js")
RIVER_LAYOUT_JS_URL = _register_asset("river_layout", "js", _JS_CTYPE, RIVER_LAYOUT_JS)
RIVER_JS = _web("river.js")
RIVER_JS_URL = _register_asset("river", "js", _JS_CTYPE, RIVER_JS)
RIVER_CSS = _web("river.css")
RIVER_CSS_URL = _register_asset("river", "css", "text/css; charset=utf-8", RIVER_CSS)
# 「전체 지도」(이슈 #20806) — 화면 없이 도는 셈(map_layout)과 화면(map)을 가른다. `map_page.render_page` 만 싣는다.
MAP_LAYOUT_JS = _web("map_layout.js")
MAP_LAYOUT_JS_URL = _register_asset("map_layout", "js", _JS_CTYPE, MAP_LAYOUT_JS)
MAP_JS = _web("map.js")
MAP_JS_URL = _register_asset("map", "js", _JS_CTYPE, MAP_JS)
MAP_CSS = _web("map.css")
MAP_CSS_URL = _register_asset("map", "css", "text/css; charset=utf-8", MAP_CSS)
# 「막힌 이슈」(이슈 #20795) — `stuck_page.render_page` 만 싣는다.
STUCK_CSS = _web("stuck.css")
STUCK_CSS_URL = _register_asset("stuck", "css", "text/css; charset=utf-8", STUCK_CSS)
STUCK_JS = _web("stuck.js")
STUCK_JS_URL = _register_asset("stuck", "js", _JS_CTYPE, STUCK_JS)
# 손맛 모듈과 Motion(이슈 #20186 설계 2.4) — 모든 문서 머리에 선다. Motion 은 원본 그대로(206,682바이트)라 정적 목록
# (`console.ASSET_STATIC`)이 아니라 내용주소 자산이다 — `bin/deploy-console` 의 고정 자산 하한은 그대로다.
FEEL_JS_URL = _register_asset("feel", "js", _JS_CTYPE, FEEL_JS)
MOTION_JS_URL = _register_asset("motion", "js", _JS_CTYPE, _web("vendor/motion.js"))
# PC 붙기의 터미널 화면(이슈 #20898) — 셸 묶음에 안 든다. 뒤로 칸(`BACKLAYER_JS`)은 묶음 밖 문서라 따로 싣는다
TERM_JS_URL = _register_asset("term", "js", _JS_CTYPE, TERM_JS)
TERM_CSS_URL = _register_asset("term", "css", "text/css; charset=utf-8", TERM_CSS)
XTERM_JS_URL = _register_asset("xterm", "js", _JS_CTYPE, _web("vendor/xterm.js"))
XTERM_FIT_JS_URL = _register_asset("xterm-fit", "js", _JS_CTYPE, _web("vendor/xterm-fit.js"))
XTERM_CSS_URL = _register_asset("xterm", "css", "text/css; charset=utf-8", _web("vendor/xterm.css"))
BACKLAYER_JS_URL = _register_asset("backlayer", "js", _JS_CTYPE, BACKLAYER_JS)
# 내비 접기 부트(#717) — 스타일시트 앞에 서는 한 줄짜리 외부 자산(NAVFOLD_BOOT_JS 주석).
NAVFOLD_BOOT_URL = _register_asset("navfold", "js", _JS_CTYPE, NAVFOLD_BOOT_JS + "\n" + ENTERED_JS)
# 키 표 하나(이슈 #2345 판단 18) — 겹침·툴팁이 읽는 표를 키 스크립트 앞에 싣는다. 내용주소 자산이라 표가 바뀌면 주소도 바뀐다.
KEYS_JS_URL = _register_asset("keys", "js", _JS_CTYPE,
                              "window._WDKEYS=" + keytable.as_json() + ";\n;\n" + KEYS_JS)
# 접힌 메뉴 자산(이슈 #1346 결정 12 — 이름은 팀 메뉴에서 왔다) — 내 메뉴가 접힌 화면(크롬 켬, `html.mine`)에만 싣는다.
# 접히지 않은 개인 화면은 이 셋을 안 부르므로 HTML 이 그대로다.
#   TEAM_CSS     — 「도구 모두」 접기·하단 탭 「메뉴」 칸의 모양.
#   TEAM_BOOT_JS — 펼침 기억(`wd.navtools`)을 첫 그리기 전에 `html.navtools` 로 붙인다(NAVFOLD_BOOT_JS 와 같은 자리).
#   TEAM_MENU_JS — 「도구 모두」 단추(펼침·접힌 레일에서 레일을 펴며 펼침), `/keys` 「도구 모두」 의 주소 조각 펼침.
TEAM_CSS = _web("team.css")
TEAM_BOOT_JS = _web("team_boot.js")
TEAM_MENU_JS = _web("team_menu.js")
TEAM_CSS_URL = _register_asset("team", "css", "text/css; charset=utf-8", TEAM_CSS)
TEAM_BOOT_URL = _register_asset("teamboot", "js", _JS_CTYPE, TEAM_BOOT_JS)
TEAM_MENU_JS_URL = _register_asset("teammenu", "js", _JS_CTYPE, TEAM_MENU_JS)
# 한 창 여러 칸(이슈 #20088) — 셸 문서(`desk.render_shell`)만 싣는 `DESK_CSS`·`DESK_JS`, 칸 모드 문서(`wdslot=1`) 머리의
# `SLOT_JS`, 첫 진입 갈아타기 `DESKBOOT_JS`(주소에 `desk=1` 없는 데스크톱 힌트 요청에만). 공유 묶음(`SHELL_JS_PARTS`·`shell.css`)에
# 넣지 않는다 — 한 글자만 넣어도 내용 해시가 바뀌어 폰·사외 길 화면 바이트까지 바뀐다.
DESK_CSS = _web("desk.css")
DESK_JS = _web("desk.js")
# 두 셸(데스크톱 칸 셸·폰 단계 셸, 이슈 #20200 판 2)이 같이 쓰는 칸 판정·갈고리(`window.wdPane`) — 셸 자산 앞에 이어 붙여 요청이 늘지 않는다.
PANE_JS = _web("pane.js")
SLOT_JS = _web("slot.js")
DESKBOOT_JS = _web("deskboot.js")
DESK_CSS_URL = _register_asset("desk", "css", "text/css; charset=utf-8", DESK_CSS)
DESK_JS_URL = _register_asset("desk", "js", _JS_CTYPE, PANE_JS + "\n;\n" + DESK_JS)
SLOT_JS_URL = _register_asset("slot", "js", _JS_CTYPE, SLOT_JS + "\n" + ENTERED_JS)
DESKBOOT_URL = _register_asset("deskboot", "js", _JS_CTYPE, DESKBOOT_JS)
# 폰 단계 이동(이슈 #20200 판 2) — 칸 문서(`wdstage=1`) 머리 맨 앞의 `STAGESLOT_JS`(껍데기에 붙기·첫 그림·폼 표지)와 칸 문서·껍데기가
# 싣는 `STAGE_CSS`. 공유 묶음에 넣지 않는 까닭은 위 데스크톱 칸과 같다 — 끈 화면의 바이트가 그대로여야 한다.
STAGESLOT_JS = _web("stageslot.js")
STAGE_CSS = _web("stage.css")
STAGESLOT_JS_URL = _register_asset("stageslot", "js", _JS_CTYPE, STAGESLOT_JS)
STAGE_CSS_URL = _register_asset("stage", "css", "text/css; charset=utf-8", STAGE_CSS)
# 폰 단계 껍데기(`window.wdStageShell`) — 공용 칸 판정(`PANE_JS`)과 `#dec` 부모 표·형제 면(`STAGEBACK_JS` 의 `wdStage.pure`)을 앞에
# 이어 붙인 자산 하나다(요청이 늘지 않는다). 껍데기 문서만 싣는다.
STAGE_JS = _web("stage.js")
STAGE_JS_URL = _register_asset("stage", "js", _JS_CTYPE, PANE_JS + "\n;\n" + STAGEBACK_JS + "\n;\n" + STAGE_JS)
# 폰 단계 껍데기의 보는 저장소 이름표·「다른」 칩(이슈 #20283, `window.wdStageScope`) — 맨 칸 문서의 머리 칩을 베껴 그리고, 누르면 맨 칸의
# 고르개를 연다. `stage.js` 와 따로 둔 까닭은 그 파일을 다른 판이 고치고 있어서다(겹침 줄이기). 껍데기 문서만 싣는다.
STAGESCOPE_JS = _web("stagescope.js")
HOLD_JS = _web("hold.js")
HOLD_JS_URL = _register_asset("hold", "js", _JS_CTYPE, DECSEND_JS + "\n;\n" + HOLD_JS)   # 보낸 답의 10초(이슈 #20683) — 셸 문서 둘만. 받아진 초안을 지우는 저장이 앞에 붙는다
STAGESCOPE_JS_URL = _register_asset("stagescope", "js", _JS_CTYPE, STAGESCOPE_JS)
# 폰 단계 갈아타기 부트(`web/stageboot.js`) — 사내는 쿠키가 `wd_stage=0` 이 아닌 크롬 문서 이동에, 사외 길은 크롬 문서마다 머리에 싣는다
# (`set_stage_boot`). 위층 창·폰 판정·켬 판정이 모두 맞을 때만 껍데기 주소(`stage=1`)로 갈아탄다.
STAGEBOOT_JS = _web("stageboot.js")
STAGEBOOT_URL = _register_asset("stageboot", "js", _JS_CTYPE, STAGEBOOT_JS)
# 직접 주소로 연 화면 위의 한 줄(`domain_note`, 이슈 #20149) — 그 줄이 서는 문서에만 싣는다(공유 묶음에 안 넣는 까닭은 위와 같다).
DOMAINNOTE_CSS = _web("domainnote.css")
DOMAINNOTE_JS = _web("domainnote.js")
DOMAINNOTE_CSS_URL = _register_asset("domainnote", "css", "text/css; charset=utf-8", DOMAINNOTE_CSS)
DOMAINNOTE_JS_URL = _register_asset("domainnote", "js", _JS_CTYPE, DOMAINNOTE_JS)
# 상태 표시줄(이슈 #20109) — 셸 문서만 싣는다. 칸 문서에는 없다(표지 `data-sb` 는 셸이 단다).
STATUSBAR_CSS = _web("statusbar.css")
STATUSBAR_JS = _web("statusbar.js")
STATUSBAR_CSS_URL = _register_asset("statusbar", "css", "text/css; charset=utf-8", STATUSBAR_CSS)
STATUSBAR_JS_URL = _register_asset("statusbar", "js", _JS_CTYPE, STATUSBAR_JS)
# 조수 공용 스크립트(이슈 #20111 판 3)를 셸 문서에 따로 싣는 주소 — 셸 문서는 셸 번들(`SHELL_JS_URL`)을 안 싣는다. 칸 문서는 번들 안의 것을 쓴다.
SECRETARY_JS_URL = _register_asset("secretary", "js", _JS_CTYPE, SECRETARY_JS)
# 조수 창(이슈 #20243 작업 7) — 셸 문서가 따로 싣는 주소(셸 문서는 셸 번들을 안 싣는다).
SECWIN_JS_URL = _register_asset("secwin", "js", _JS_CTYPE, SECWIN_JS)
SECRETGATE_JS_URL = _register_asset("secretgate", "js", _JS_CTYPE, SECRETGATE_JS)
# 쓰던 글을 남기는 조각(이슈 #20683) — 셸 번들이 없는데 새 이슈 창이 뜨는 문서 둘(`desk`·`share_page`)이 싣는다
KEEP_JS_URL = _register_asset("keep", "js", _JS_CTYPE, KEEP_JS)
TYPING_JS_URL = _register_asset("typing", "js", _JS_CTYPE, TYPING_JS)             # 셸 번들을 안 싣는 셸 문서 둘(`stageshell`·`desk`)과 공유 화면이 싣는다(이슈 #20877)
NAVPICK_JS_URL = _register_asset("navpick", "js", _JS_CTYPE, NAVPICK_JS)            # 단계 껍데기 문서(`stageshell`)가 싣는다
NAVVIEWS_JS_URL = _register_asset("navviews", "js", _JS_CTYPE, NAVVIEWS_JS)         # 단계 껍데기 문서(`stageshell`)가 싣는다
FINDPRESS_JS_URL = _register_asset("findpress", "js", _JS_CTYPE, FINDPRESS_JS)      # 단계 껍데기 문서(`stageshell`)가 싣는다
PHONESLOT_JS_URL = _register_asset("phoneslot", "js", _JS_CTYPE, PHONESLOT_JS)      # 단계 껍데기 문서(`stageshell`)가 싣는다
# 이슈 창·따로 창(이슈 #20445 판 1) — 셸 번들에 넣지 않는 따로 자산이다. 셸 번들에 넣으면 셸 해시가 바뀌어 설정과 무관하게 폰·사외 길
# 모든 화면의 바이트가 바뀐다. 따로 두면 바뀌는 곳이 쓰는 화면(설정이 `page` 가 아닌 `/issues`·이슈 정보·대화 면, 표지 문서)뿐이다.
ISSUEWIN_JS_URL = _register_asset("issuewin", "js", _JS_CTYPE, ISSUEWIN_JS)
ISSUEWIN_CSS_URL = _register_asset("issuewin", "css", "text/css; charset=utf-8", ISSUEWIN_CSS)


def issuewin_tags():
    """이슈 창 자산 태그 — 셸 번들보다 뒤에 돌아 `wdSecWin`·`_kb0` 을 읽을 수 있다."""
    return (f'<link rel="stylesheet" href="{addr(ISSUEWIN_CSS_URL)}">'
            f'<script src="{addr(ISSUEWIN_JS_URL)}" defer></script>')


# 여기서 묻기(이슈 #20628) — 글을 고른 자리의 묻기 단추와 아래 끝 판. 셸 번들에 안 넣는 까닭은 위 이슈 창과 같다.
HERASK_JS_URL = _register_asset("herask", "js", _JS_CTYPE, HERASK_JS)
HERASK_CSS_URL = _register_asset("herask", "css", "text/css; charset=utf-8", HERASK_CSS)


def draft_taken(name):
    """받아졌는데 돌려보내지 않고 그 자리에서 그리는 답(뒷일만 실패했다)에 싣는다 — 그 폼의 쓰던 글을 기기에서 지운다(이슈 #20683). 그 자리에서
    그린 답을 web/keep.js 는 거절로 읽어, 이것이 없으면 이미 받아진 글이 다시 서서 또 보내게 한다."""
    n = json.dumps(name).replace("<", "\\u003c")
    return f"<script>document.addEventListener('DOMContentLoaded',function(){{if(window.wdKeep)wdKeep.del({n});}});</script>"


def herask_tags(face, token=""):
    """읽는 칸(`data-ask`)이 선 화면이 본문 끝에 붙이는 한 덩이 — 꾸밈, 스크립트, 설정 둘(묻기 단추·웹에서 찾기)과 토큰.
    `face` 는 읽는 칸의 종류(`file`·`docs`·`talk`·`report`)이고 `web/herask.js` 가 그 어댑터를 고른다."""
    return (f'<link rel="stylesheet" href="{addr(HERASK_CSS_URL)}">'
            f'<script src="{addr(HERASK_JS_URL)}" defer{_herask_attrs(face)} data-token="{esc(token or _page_token())}"></script>')


def _herask_attrs(face):
    chip, web = _herask_settings()
    return (f' data-here-face="{esc(face)}" data-here-chip="{esc(chip)}" data-here-web="{esc(web)}"'
            f' data-here-base="{esc(base())}"')


def _herask_settings():
    import defaults
    import tracker
    try:
        conn = tracker.connect()
        try:
            return defaults.get(conn, "here.chip"), defaults.get(conn, "here.web")
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — 설정을 못 읽어도 읽던 화면은 떠야 한다
        return "on", "click"
# 보기 값 저장소(이슈 #20317 작업 3) — 셸 문서가 따로 싣는 주소(셸 문서는 셸 번들을 안 싣는다). 칸 문서는 번들 안의 것을 쓴다.
VIEW_JS_URL = _register_asset("view", "js", _JS_CTYPE, VIEW_JS)
APPBRIDGE_JS_URL = _register_asset("appbridge", "js", _JS_CTYPE, APPBRIDGE_JS)      # 셸 번들을 안 싣는 맨 위 문서 둘(`stageshell`·`desk`)이 싣는다(이슈 #20594)
CALL_ASSET_JS = CALLWAIT_JS + "\n;\n" + CALLAPP_JS + "\n;\n" + CALLAUDIO_JS + "\n;\n" + CALL_JS + "\n;\n" + CALLBAR_JS + "\n;\n" + CALLDIAL_JS
CALL_JS_URL = _register_asset("call", "js", _JS_CTYPE, CALL_ASSET_JS)
CALLBAR_CSS_URL = _register_asset("callbar", "css", "text/css; charset=utf-8", CALLBAR_CSS)


def call_on():
    """통화를 걸 수 있는 관제소인가(이슈 #20871) — 제공자 자리 `call` 이 있고 엔진이 깔려 있을 때만. 통화의 화면 조각은 모두 이것으로 가른다.
    못 걸 관제소에는 스크립트도 단추도 안 싣는다. 싸다(제공자가 파일 둘만 본다)."""
    import plugin_registry              # 늦게 — 등록부는 콘솔에서만 차고, 화면 함수만 쓰는 도구는 읽을 일이 없다
    fn = plugin_registry.provider_method("call", "available")
    try:
        return bool(fn and fn())
    except Exception:  # noqa: BLE001 — 플러그인이 고장 나도 화면은 떠야 한다
        return False


def idea_on():
    """이슈 없이 거는 아이디어 통화를 걸 수 있나(이슈 #20896) — 통화 도구가 있고, 끝난 통화가 남을 자리(제공자 `idea_call`, 회의록 플러그인)도 있을 때만.
    거는 자리(＋ 의 칸, 「아이디어」 목록의 단추, Shift+C)는 모두 이것으로 가른다."""
    import plugin_registry
    return call_on() and plugin_registry.provider_method("idea_call", "keep") is not None


def call_tag():
    """통화 스크립트 — 못 거는 관제소면 빈 글. 맨 위 문서 셋(`page`·`stageshell`·`desk`)이 싣고, 껍데기 둘은 칸을 여는 스크립트보다 앞에 둔다.
    칸 문서가 먼저 서면 바깥에 `wdCall` 이 없다고 보고 제 것을 만든다. `data-idea-on` 은 Shift+C 를 켠다(web/calldial.js)."""
    if not call_on():
        return ""
    return f'<link rel="stylesheet" href="{addr(CALLBAR_CSS_URL)}"{" data-idea-on" if idea_on() else ""}><script src="{addr(CALL_JS_URL)}"></script>'


# 메뉴 숫자(이슈 #20115) — `/menu-counts` 를 묻고 메뉴 칸에 그린다. 셸 번들이 아니라 드로어 바로 뒤(`_drawer_wrap`)에 서는 자산이다:
# 첫 그림 전에 앞 답을 그려야 하고, 드로어만 그리는 쪽도 따라와야 한다. 숫자는 HTML 에 싣지 않는다(미리 지은 본문·골든이 그대로다).
MENUCNT_JS = _web("menucnt.js")
MENUCNT_JS_URL = _register_asset("menucnt", "js", _JS_CTYPE, MENUCNT_JS)
# 보는 저장소(이슈 #20179 판 4 작업 7) — 고르개 판·`[data-scope-open]`·`a[data-scope-to]` 누름·범위를 바꾼 뒤 다시 받기(`window.wdScope`).
# 메뉴 숫자처럼 드로어 바로 뒤에 서고(`_drawer_wrap`), 드로어 없는 칸 문서는 `page` 가 따로 싣는다 — 한 곳의 스크립트다(옛 화면별 인라인
# `SCOPE_TO_JS` 를 걷었다). 주소는 `window.WD_BASE` 를 읽어 `_web` 이다.
SCOPE_JS = _web("scope.js")
SCOPE_JS_URL = _register_asset("scope", "js", _JS_CTYPE, SCOPE_JS)
# 전 화면 스크립트(판 G) — 플러그인이 `reg.page_script` 로 더한 자산 URL. 셸 스크립트는 이 모듈
# import 때 한 덩이로 묶이고 플러그인은 그 뒤에 실리므로 따로 둔다. `page()` 가 셸 스크립트 바로
# 뒤에 등록 순으로 붙인다(크롬 유무와 상관없이 — 셸 스크립트와 같다).
PAGE_SCRIPT_URLS = []


def add_page_script(stem, text):
    """전 화면 스크립트 한 건을 내용주소 자산으로 등록하고 URL 을 돌려준다(같은 URL 은 한 번만 붙는다)."""
    url = _register_asset(stem, "js", _JS_CTYPE, text)
    if url not in PAGE_SCRIPT_URLS:
        PAGE_SCRIPT_URLS.append(url)
    return url

# ── 설치형 앱(이슈 #716) ──────────────────────────────────────────────────
# 관제소 링크를 브라우저 탭이 아니라 앱 창으로 연다. 두 줄이 일을 한다:
# `display:standalone` 이 주소창 없는 앱 창을 만들고,
# `launch_handler.client_mode:navigate-new` 가 **링크마다 새 앱 창**을 연다(#776).
# `navigate-existing` 으로 되돌리지 마라 — 창은 하나로 모이지만 링크를 여는 순간
# 보고 있던 화면이 그 주소로 바뀌어 말없이 사라진다. 창이 쌓이는 쪽을 택했다.
#
# `id` 는 **기본값과 같은 값을 명시해 둔 것**이다. 앱 정체성의 폴백은 manifest
# URL 이 아니라 `start_url` 이라(명세의 `id` 기본값이 그것이다), 내용주소 URL 이
# 갈리는 것만으로는 정체성이 안 흔들린다. 그래도 적어 두는 이유는 뒷날 `start_url`
# 을 옮기는 날이다 — 그때 id 가 없으면 정체성이 따라 움직여 설치본이 하나 더
# 생기고, 링크를 앱으로 보내는 설정은 아무도 안 쓰는 옛 앱에 남는다.
#
# 아이콘만은 내용주소가 아니라 고정 이름이다. manifest 가 이름으로 가리키는
# 자리라 해시가 끼면 아이콘을 손댈 때마다 manifest 도 함께 갈린다. 그 대신 캐시
# 수명을 console.py(ASSET_STATIC)가 짧게 준다.
ICON_PNG_192 = "/assets/console-icon-192.png"
ICON_PNG_512 = "/assets/console-icon-512.png"
ICON_SVG = "/assets/console-icon.svg"
# 앱 창 제목줄 색(head 의 theme-color) — (라이트, 다크).
THEME_COLORS = ("#f6f7f9", "#0f1216")


def icons():
    """(svg, png192, png512) — 앱 아이콘 경로."""
    return ICON_SVG, ICON_PNG_192, ICON_PNG_512


DIRECT_NAME = "관제소 (직접)"


def manifest(base, *, outside=False):
    """앱 설치 정보(PWA manifest) — 시작 주소·범위·아이콘·바로가기 주소에 경로 접두 `base` 를 붙인다(`base` 가 비면
    종전 글자 그대로). manifest 는 내용주소 자산이라 접두마다 한 벌이다(`css_with_base` 와 같은 사정 — 사내 한 벌은 import 때,
    사외 접두는 `manifest_url()` 이 처음 부를 때). 이름은 도메인으로 깐 앱(`outside`)이 늘 「관제소」고, 직접 주소로 깐 앱은
    「도메인으로 열기」가 켜져 있는 동안 「관제소 (직접)」이다 — 한 기기에 앱이 둘일 때 작업 전환 화면에서 갈리고, 늘 쓰는 쪽이 본이름을
    갖는다(이슈 #20149). `id`·`start_url`·`scope` 는 켬끔과 상관없다 — 바뀌면 설치본이 하나 더 생긴다."""
    svg, png192, png512 = icons()
    name = DIRECT_NAME if _DOMAIN and not outside else BRAND
    return {
        "id": base + "/",
        "name": name,
        "short_name": name,
        "description": "이슈·머지 큐·배치·세션을 한 창에서 보는 개인 허브",
        "lang": "ko",
        "start_url": base + "/",
        "scope": base + "/",
        "display": "standalone",
        # manifest 는 미디어 쿼리를 못 담아 **한 값으로 굳는다**. 이 값이 실제로 보이는
        # 자리는 스플래시와 창이 뜨는 첫 순간이고(그 뒤는 head 의 theme-color 두 줄이
        # 실제 테마로 보정한다), 화면이 다크 1급인데다 쓰는 두 머신 다 prefer-dark 라
        # (2026-09-21 실측) 다크 쪽을 고른다.
        "background_color": "#0f1216",
        "theme_color": THEME_COLORS[1],
        "launch_handler": {"client_mode": "navigate-new"},
        "icons": [
            {"src": base + png192, "sizes": "192x192", "type": "image/png"},
            {"src": base + png512, "sizes": "512x512", "type": "image/png"},
            {"src": base + svg, "sizes": "any", "type": "image/svg+xml"},
        ],
        # 앱 아이콘을 우클릭(런처·작업 표시줄)했을 때의 바로가기. **NAV 에서 파생한다** —
        # 같은 목록을 두 곳에 손으로 나열하면 갈린다(ESQD-141). 첫 칸(`/`)은 start_url
        # 과 같은 자리라 뺀다. 개인 접힌 메뉴는 서는 고른 칸에서 `/` 를 뺀 앞 넷이다(이슈 #1647 설계 6.5).
        "shortcuts": _personal_shortcuts(base),
    }


SECRETARY_PATH = "/secretary"
TALK_NAME = "대화"      # `/talk` 의 이름(결정 20544.3)
FIELD_SHORT = "지원"     # 끝 단추·고르개·설정 선택지의 `/field` 이름(이슈 #20564 판단 16) — 메뉴 줄과 화면 제목은 「기술지원」


def _personal_shortcuts(base):
    """개인 앱 바로가기 — 첫 칸은 조수(`/secretary`, 이슈 #20111 판 3 시안 결정 39), 그 뒤는 지금 차례에서 셋이다. 지금 차례는
    내 메뉴에 서는 칸이 있으면 그 차례(1~3칸이면 그만큼), 없으면 `NAV` 다. 둘 다 `/` 를 빼고, 내 메뉴에 조수가 있으면 한 번만 선다.
    음성을 받을 수 있으면(`set_voice`, 이슈 #20347) 둘째 칸에 「음성 메시지 — 조수」가 서고 지금 차례의 칸은 둘로 준다 — 설치 앱이
    보이는 바로가기가 넷이라 하나를 더 두면 내 메뉴 칸이 소리 없이 밀려난다."""
    mine = _mine_first()
    rows = mine or [(path, nav_label(path, label), ic) for path, label, ic in NAV]
    rest = [(path, label) for path, label, _ic in rows if path not in ("/", SECRETARY_PATH)][:2 if _VOICE else 3]
    sec = (SECRETARY_PATH, screen_name(SECRETARY_PATH, secretary_ledger.NAME))     # 메뉴 화면 칸이라 메뉴 이름을 지난다(이슈 #20485)
    voice = [(SECRETARY_PATH + "?voice=1", f"음성 메시지 — {sec[1]}")] if _VOICE else []
    return [{"name": label, "url": base + path} for path, label in [sec, *voice, *rest]]


def _register_manifest(m):
    """manifest 한 벌을 내용주소 자산으로 등록하고 URL 을 돌려준다 — import 때와 `set_mine` 이 같이 쓴다. JSON 꼴이
    여기 한 곳에만 있어야 0칸 manifest 의 해시가 import 때 것과 같다."""
    return _register_asset("manifest", "webmanifest", "application/manifest+json",
                           json.dumps(m, ensure_ascii=False, indent=1))


MANIFEST = manifest(config.BASE_PATH)

MANIFEST_URL = _register_manifest(MANIFEST)

# 위 둘(`SHELL_CSS_URL`·`MANIFEST_URL`)은 **이 프로세스의 사이트 접두**(import 때 값)의 자산이다 — 다른 모듈과 배포 게이트가 그대로 읽는다.
# 사외 길 요청은 접두가 달라(`<사이트 접두>/c/<아이디>`) 같은 자산을 쓸 수 없다. 접두마다 한 벌씩 처음 부를 때 등록하고 캐시한다 —
# 콘솔 하나의 접두는 사내와 사외 둘뿐이라 많아야 두 벌이다. `_rebuild_manifest` 가 이 캐시를 비운다(manifest 가 내 메뉴에서 파생하므로).
_SITE_BASE = config.BASE_PATH
_PREFIX_ASSETS = {}            # {(접두, 사외?): (셸 CSS URL, manifest URL)}
_PREFIX_LOCK = threading.Lock()
# 사외 접두의 manifest 는 쿠키 없이 가져오면 문지기가 로그인으로 돌려 설치가 안 된다 — 자격을 싣고 가져오게 한다(판 F 3.9).
_MANIFEST_CRED = ' crossorigin="use-credentials"'


def manifest_cred(relay):
    """manifest 링크에 붙일 속성. 사외 길(`relay`)이거나 직접 주소의 문(이슈 #20757)이 설 수 있는 곳이면 쿠키를 실어야 401 을 안 받는다."""
    import devdoor          # `devdoor` 가 문 뒤의 모듈을 끌고 와 늦게 부른다(`auth._derived` 와 같다)
    return _MANIFEST_CRED if relay or devdoor.can_stand() else ""


def _prefix_assets():
    base, outside = config.base_path(), config.request_is_relay()
    if base == _SITE_BASE and not outside:
        return SHELL_CSS_URL, MANIFEST_URL
    key = (base, outside)
    with _PREFIX_LOCK:
        got = _PREFIX_ASSETS.get(key)
        if got is None:
            got = (_register_asset("shell", "css", "text/css; charset=utf-8", css_with_base(base)),
                   _register_manifest(manifest(base, outside=outside)))
            _PREFIX_ASSETS[key] = got
    return got


def shell_css_url():
    """지금 요청 접두의 셸 CSS 자산 주소(`/assets/…`, 접두는 `addr()` 가 붙인다)."""
    return _prefix_assets()[0]


def manifest_url():
    """지금 요청 접두의 manifest 자산 주소(`/assets/…`)."""
    return _prefix_assets()[1]


def _subtitle_html(subtitle):
    """부제 본문 — 「 · 」 로 나뉜 마디마다 `.subseg` 로 싼다(#760 G5-14).

    폰에서 부제가 「claude-」/「home ·」 처럼 하이픈에서 갈려 저장소·브랜치 이름을
    잘못 읽게 했다. 지금 머리 부제는 한 줄 말줄임이라 줄이 안 바뀐다(이슈 #2310) — 감싸는
    꼴은 그대로 둔다. 가운뎃점은 **앞 마디에 붙인다** — 줄이 「· main」 처럼 점으로
    시작하지 않게. 그래서 글자(textContent)는 종전과 한 글자도 안 다르고, 마디는
    종전과 같이 하나씩 이스케이프한다. 마디가 하나뿐이면 종전 출력 그대로다."""
    s = str(subtitle)
    parts = s.split(" · ")
    if len(parts) < 2:
        return esc(s)
    last = len(parts) - 1
    return " ".join(f'<span class="subseg">{esc(p)}{"" if i == last else " ·"}</span>'
                    for i, p in enumerate(parts))


# 드로어·FAB 토글 체크박스(page 주석 「드로어 체크박스는 body 첫 자식」) — 화면(`page`)과 한 창 여러 칸 셸
# (`desk.render_shell`, 이슈 #20088)이 같은 글자를 싣는다.
TOGGLES = ('<input type="checkbox" id="mtog" class="mtog" '
           'aria-label="메뉴" autocomplete="off">'
           '<input type="checkbox" id="fabtog" class="fabtog" '
           'aria-label="빠른 액션" autocomplete="off">')


# 화면 문(이슈 #20111 판 3, 시안 8절 「다음 사람이 따를 규칙」) — 폰 화면의 위쪽은 보는 자리다. 화면마다의 일은
# `page(acts=…)` 의 `(열쇠, 이름, 아이콘, 대상)` 한 줄로 들어가 떠 있는 메뉴의 「이 화면」에 선다. 대상이 `/` 로 시작하면
# 콘솔 주소(접두 없이 — `addr` 가 붙인다)이고, 아니면 본문 요소 `[data-pact="<대상>"]` 를 대신 누른다(web/fab.js).
# 시안의 `data-act` 는 대화·위임·검색 창이 이미 쓰는 이름이라 `data-pact` 다. 아이콘 열은 문자열이라 `icon_scan` 이 못 본다 —
# 쓰는 쪽이 표(모듈 상수)로 두고 `icon_scan._constant_icons` 에 그 표를 더한다.
ACTS_MAX = 8
ACT_NAME_MAX = 8

# 폰 머리(`.top`)와 화면 위 1/3 에 남아도 되는 누르는 것의 표(시안 8절 2항) — `{화면 주소 꼴: ((선택자, 가장 많은 수, 까닭), …)}`.
# 모든 화면의 머리 줄과 서브탭은 `"*"` 다. 열쇠의 `<n>` 은 번호 자리, `<*>` 는 아무 글이다. 선택자는 CSS 선택자 하나(쉼표 없음)이고
# 수는 390·360 두 폭 가운데 큰 쪽이다. 표에 없는 것의 허용은 0 이다 — 폰에서 감출 머리 손잡이는 `data-pc` 를 달고(글자 시험
# `tests/test_page_acts.py`), 화면의 일은 `page(acts=…)` 로 넣는다. 화면별 행은 브라우저 시험(`tests/test_phone_top.py`)이 센 것이고
# 까닭은 시안 8절 표의 「처분」이다 — 판 4 에서 옮긴 손잡이는 `data-pc` 로 걷고 그 행을 지웠다. 「시안 표 밖」은 시안의 사용자 자료에서는 위 1/3
# 아래에 있다가 시험의 빈 고정 자료에서 올라온, 원래 있던 손잡이다. 플러그인 화면(`/plan`·`/meetings`)의 행도 이 표 하나에
# 둔다(글자뿐이라 층 경계와 무관하다) — 그 플러그인을 끄면 그 행은 아무 화면에도 안 맞는다.
# ⋯(보기 더)는 `data-pc` 로 걷어 표에 없다 — 「이 화면」의 「더 보기」가 대신 누른다(이슈 #20111 판 4, 시안 결정 48)
# 이 표(_ISSUES_TOP·PHONE_TOP)의 「까닭」 열에 든 「거르기」는 개발자용 글이다 — 시험 실패 글에만 나오고 화면 글이 아니다(tests/test_filter_word.py 허용 목록).
_ISSUES_TOP = ((".wf-tabs a", 7, "작업·내가 할 일·끝남·만든 순·스카이라인·최근 2주·전체 지도 탭 — 지금 목록을 말하므로 남는다(이슈 #20619, 판단 24·#20152·#20806). 폰 탭 높이"
                                 " 44px. 머리 줄 끝 칸과 함께 한 줄에 서게 폰은 「이슈」 글자를 눈에서 숨긴다(기술지원은 /field)"),
               (".wf-bar .fbox input", 1, "번호·제목 필터 — 남는다. 처음엔 접혀 있고 하단 「검색」이나 ＋ 「필터 칸」으로 펴거나 글이 있으면 선다(이슈 #20645)"))
_FILTER = "남는다. 친 뒤에는 자판이 아래에 있다"
_SECRETARY_TOP = (("button.fd-go", 1, "조수 시작 — 남는다. 화면의 본문에 있는 단추다"),)
PHONE_TOP = {
    # 머리 줄의 화면 보내기·검색·화면 마킹은 `data-pc` 로 걷었다(이슈 #20111 판 4, 시안 결정 45·58) — 머리 줄 행은 없다
    "*": (("div.chips[data-subnav] > a.chip", 7, "서브탭 — 남는다. 지금 어디인지 말한다. 같은 화면이 메뉴 시트에 있다"),
          ("a.stg-back", 1, "뒤로 — 남는다. 아래 단계 이름을 단 단계 뒤로 단추다. 기기의 뒤로와 같은 일을 한다(이슈 #20200 판단 35·36)"),
          # 보는 저장소(이슈 #20179 판 4 작업 7, r2 판단 58·83) — 제목 옆 이름표와 「다른」 칩
          ("button.topscope", 1, "보는 저장소 — 지금 범위를 말하므로 남는다. 메뉴 시트와 ＋ 판에도 있다"),
          ("button.topother", 1, "다른 저장소 — 범위 밖에 손댈 것·문제·줄 정지가 있음을 말하므로 남는다. 누르면 같은 고르개다"),
          # 다시 붙이기(이슈 #20297) — 따로 창(`chrome=0` 최상위 창) 머리에 hidden 으로 그린다. 폰에서는 늘 숨는다
          ("button.topdock", 1, "다시 붙이기 — 폰에는 서지 않는다. 서버가 chrome=0 문서에 hidden 으로 그리고 web/popout.js 가 데스크톱 "
                                "따로 창(최상위·조수 창 아님·폰 터치 폭 아님)에서만 보인다. 좁은 마우스 따로 창(560px)에서 보여야 해 data-pc 대신 "
                                "스크립트가 가른다")),
    "/delegate": ((".fbox-bar input", 1, "번호·제목 필터 — " + _FILTER),
                  (".dlg-head a.btn", 1, "다시 읽기 — 남는다. 아래로 당기면 같은 일이다. 「이 화면」에도 있다"),
                  (".dlg-foot a", 1, "보관 목록 — 남는다. 목록 끝의 길이다(시안 표 밖)")),
    "/issues": _ISSUES_TOP,
    # 「최근 2주」(이슈 #20806) — 위 1/3 의 누르는 것은 이슈 화면의 탭 줄뿐이다. 그림의 단추는 모두 아래에 선다
    "/river": (_ISSUES_TOP[0],),
    "/map": (_ISSUES_TOP[0],),          # 「전체 지도」 — 최근 2주와 같다
    "/issues?view=made": _ISSUES_TOP + ((".mv-f select", 1, "상태 — 목록 거르기. 남는다"),
                                        (".mv-f a.chip", 1, "리포트 있음 — 목록 거르기. 남는다"),
                                        # 도구줄이 제목 줄로 올라가 첫 행이 위 1/3 에 든다(이슈 #20762)
                                        (".mv-rows a.mv-row", 1, "이슈 행 — 남는다. 화면의 본문이다"),
                                        (".mv-rows .ra > summary", 1, "행의 ⋯ — 남는다. 그 행의 것이다")),
    # 머리의 완료·편집·고정·⋯ 는 `data-pc` 로 걷어 표에 없다 — 「이 화면」 칸이 대신 누른다(이슈 #20111 판 4, 시안 결정 47)
    "/issues/<n>": (("nav.faces > a", 2, "정보·대화 면 탭 — 지금 면을 말하므로 남는다. 「이 화면」에도 있다(대화)"),
                    ("a.id-set", 1, "꼬리 줄 끝의 「설정」 — 값 옆에서 설정을 여는 길이라 남는다. 「이 화면」에도 있다(이슈 설정)"),
                    ("button.ivb", 5, "꼬리 줄의 값(상태·크기·우선순위·담당·저장소) — 남는다. 값 자체가 누르는 자리다(이슈 #20621 결정 21·32). "
                                      "같은 값이 서는 설정 시트가 「이 화면」에도 있다(이슈 설정)")),
    "/issues/<n>/talk": (("a.tk-back", 1, "뒤로 — 남는다. 기기의 뒤로 손짓이 같은 일을 한다"),
                         ("a.tk-tt", 1, "제목 덩이 — 남는다. 누르면 본문 팝업(이슈 #20420 ④)이고 정보 면은 팝업 링크·＋ 서랍 「이슈 정보」·"
                                        "오른쪽 밀기로 간다"),
                         ("button.tk-hmore", 1, "더 보기 ⋮ — 남는다. 결정 20420.1 로 머리 줄 오른쪽 끝에 돌아왔다(이슈 #20420 ③). "
                                                "＋ 서랍 「메뉴」 칸도 같은 메뉴다")),
    "/issues/<n>/report/<n>": (("[data-issue-bar] > a", 1, "관제소 이슈로 — 남는다. 셸 밖 문서의 길잡이다. 기기의 뒤로와 같다"),),
    "/plan": ((".wf-seg > a.chip", 4, "월·주·일·간트 — 남는다. 지금 보기를 말한다"),
              (".fbox-bar input", 1, "번호·제목 필터 — " + _FILTER + ". 간트·진단에만 선다(달력 보기에는 없다)"),
              (".calnav .ctool a", 3, "앞 날·오늘·다음 날 — 남는다"),
              (".calnav .fchips a", 4, "갈래 넷 — 남는다")),
    "/decisions": (("div.chips:not([data-subnav]) > a.chip", 4, "열림·세션이 정한 것·만료·전체 — 남는다. 지금 거르기를 말한다"),
                   (".fbox-bar input", 1, "이슈 번호·물음 필터 — " + _FILTER)),
    "/merge": (("button.mq-row", 2, "저장소마다의 줄 — 남는다. 목록의 행이고 아래로 이어진다"),),
    "/live": ((".fbox-bar input", 1, "워크트리·브랜치 필터 — " + _FILTER),),
    "/merge/<n>/gate": ((".gl-back a", 2, "이슈로·원문 — 남는다. 기기의 뒤로가 이슈로 돌아간다"),
                        (".gl-pick > summary", 1, "단계 고르기 — 남는다")),
    "/code": ((".lfind input", 1, "거르기 — " + _FILTER),
              (".lfetch button", 1, "가져오기 — 남는다")),
    "/code/<*>/blob/<*>": ((".filehead .crumbs a", 2, "경로 — 남는다. 지금 보기를 말한다"),
                           (".filehead .acts .seg a", 3, "렌더·코드·blame — 남는다. 지금 보기를 말한다. 자주 눌린다는 자료가 생기면 "
                                                         "「이 화면」에 더한다")),
    "/sessions": ((".fbox-bar input", 1, "세션·이슈 거르기 — " + _FILTER),),
    "/batch": ((".fbox-bar input", 1, "배치 이름 필터 — " + _FILTER),),
    "/retention": ((".wf-seg > a.chip", 4, "PC 고르개 — 남는다. 지금 어느 PC 의 자리를 보는지 말한다. 「이 화면」에도 있다(이슈 #20676)"),
                   ("a.rc-disk", 4, "디스크 알약 — 남는다. 어느 디스크가 얼마나 찼는지 말하고 그 묶음으로 간다"),
                   ("form.rc-plan button", 2, "지울 것 보기·옮길 것 보기 — 남는다. 카드 안 단추 하나이고 누르면 재기만 한다(결정 20485.14, 판단 25)")),
    "/keys": ((".fbox input", 1, "키·하는 일 거르기 — " + _FILTER),
              (".card > label > input", 1, "단축키 켜기 — 남는다. 고르기다")),
    "/docs": ((".dh .fbox input", 1, "문서·절 이름 거르기 — " + _FILTER),
              ("a.dh-body", 1, "본문에서 찾기 — 남는다. 「이 화면」에도 있다")),
    "/docs/console/<*>": (("body > div > a", 2, "문서 허브·관제소 — 남는다. 셸 밖 문서의 길잡이다"),
                          ("nav.series > a", 6, "묶음의 다른 편 — 남는다. 셸 밖 문서의 길잡이다")),
    "/inbox": ((".card > form > textarea", 1, "글 칸 — 남는다"),),
    "/notifications": ((".fbox-bar input", 1, "이슈 번호·제목 필터 — 남는다"),
                       (".nchips > a.chip", 5, "갈래 칩 — 목록 거르기. 남는다(시안 표 밖)"),
                       (".nchips summary", 1, "종류 더 — 목록 거르기. 남는다(시안 표 밖)")),
    "/infra": (("div.itabs > a.tab", 3, "성능·PC·점검 탭 — 남는다. 지금 보기를 말한다(이슈 #20163·#20228)"),
               ("a.pr[data-pick]", 4, "PC 줄 — 남는다. 지금 어느 PC 를 보는지 말하는 목록이다. 같은 일이 「이 화면」에 있다(이슈 #20559 판단 16)")),
    "/todos": ((".td-at a", 1, "새로 읽기 — 남는다. 아래로 당기면 같은 일이다"),
               (".fbox-bar input", 1, "사유·이슈 번호·제목 필터 — " + _FILTER)),
    # 팀원 요청(이슈 #20494 판 2) — 합류 안 한 관제소의 빈 화면에는 그 다음 걸음 링크 하나만 선다(`/usage` 빈 화면과 같은 처분)
    "/asks": (("div.asks > p.ak-goto > a", 1, "팀 서버 합류 화면 — 남는다. 합류 안 한 관제소의 빈 화면에 하나뿐인 다음 걸음이다"),),
    "/dashboard": (("a.db-rf", 1, "다시 읽기 — 남는다. 아래로 당기면 같은 일이다. 「이 화면」에도 있다"),),
    # 두 작업대(이슈 #20182·#20183)는 화면 본문이 맨 위에서 시작한다 — 고르개·거르기·다시 읽기를 위 표와 같은 처분으로 둔다(이슈 #20210)
    "/dbbench": ((".dbb-repo select", 1, "보는 저장소 — 남는다. 지금 보는 것을 말한다"),
                 (".dbb-head > button.dbb-phone", 1, "다시 읽기 — 남는다. 화면의 본문에 있는 단추다"),
                 (".dbb-tbar .fbox input", 1, "연결·표 거르기 — " + _FILTER),
                 (".dbb-tbar > button.dbb-b", 1, "연결 — 남는다. 연결 목록 머리의 단추다")),
    "/gitbench": ((".gb-mrepo > button.gb-card", 1, "저장소 카드 — 남는다. 지금 보는 저장소를 말한다"),
                  (".gb-mrepo > button.gb-ibtn", 1, "다시 읽기 — 남는다. 화면의 본문에 있는 단추다"),
                  (".gb-macts > button.gb-btn", 3, "가져오기·Pull·Push — 남는다. 화면의 본문에 있는 단추 줄이다"),
                  (".gb-mfilt input", 1, "브랜치 거르기 — " + _FILTER),
                  (".gb-mfilt > button.gb-btn", 1, "보기 설정 — 남는다. 거르기 줄 옆 본문 단추라 즐겨찾기만 보기로 묶음이 다 가려져도 풀 길이 남는다")),
    "/meetings": ((".card > form > input", 2, "올리기 폼 — 빈 화면의 폼은 남는다"),
                  (".card > form > select", 1, "올리기 폼의 인코딩 — 빈 화면의 폼은 남는다")),
    # 지난번 이야기(이슈 #20789, `plugins/google/premeet_page.py`)
    "/assist/meet": ((".pm-lead > a", 1, "설정에서 바꾸거나 끄기(꺼져 있으면 켜기) — 남는다. 언제 붙이는지 말하는 줄의 다음 동작이다(판단 28)"),
                     (".pm-seg > button", 2, "기록·고객 이름 탭 — 지금 무엇을 보는지 말하므로 남는다. 폰에서만 선다(판단 25)"),
                     (".pm-log > .pm-row", 2, "기록의 첫 줄들 — 남는다. 화면의 본문이다"),
                     (".pm-log > .pm-line > button.pm-txb", 1, "되돌리기 — 남는다. 기록에서 고객을 고른 뒤에만 그 줄 아래에 선다(판단 15)"),
                     ("button.pm-nm", 2, "고객 이름의 첫 줄들 — 남는다. 화면의 본문이다")),
    "/assist/meet/<*>": (("button.pm-why", 1, "고객 줄 — 남는다. 어느 고객의 이야기를 보는지 말하는 표지이고 틀리면 그 자리에서 바꾼다(판단 13). "
                                              "「이 화면」에도 있다(고객 바꾸기)"),
                         (".pm-line > button.pm-txb", 2, "되돌리기 — 남는다. 고객을 바꾸거나 회의록을 뺀 뒤에만 그 말 옆에 선다(판단 15)"),
                         (".pm-at > button.pm-ib", 1, "회의록 카드의 더 보기 — 남는다. 그 회의록의 것이고 길게 눌러도 같다(판단 17)"),
                         (".pm-mt > a", 1, "지난 회의의 제목 — 남는다. 화면의 본문이다"),
                         ("a.pm-row.pm-ic", 1, "이번 회의록으로 — 남는다. 끝난 일정의 다음 걸음이다(판단 20)")),
    "/thoughts": ((".th-tools > .wf-seg > a", 4, "모두·정리 안 한 것·정리한 것·이슈가 된 것 — 지금 목록을 말하므로 남는다. 켜진 하단 칸을 다시 눌러도 바뀐다"),
                  (".th-fl > a", 1, "글로 못 옮긴 녹음만 보기 — 남는다. 못 옮긴 녹음이 있는 동안만 서는 한 줄이다(이슈 #20856)"),
                  (".th-tools .fbox input", 1, "말한 내용·날짜 필터 — 남는다. 접혀 있고 글이 있을 때만 선다"),
                  (".th-tools .fbox button", 2, "필터 글 지우기와 닫기 — 남는다. 필터 칸이 섰을 때만 함께 선다"),
                  (".th-blank > a.btn", 1, "폰 앱 잇기 — 남는다. 빈 목록의 다음 동작이다"),
                  (".th-note a", 1, "배치 화면에서 켜기 — 남는다. 「녹음 받기」가 꺼진 동안만 서는 알림의 다음 동작이다"),
                  (".th-cmd button", 1, "명령 복사 — 남는다. 글로 바꾸는 도구가 없는 동안만 선다"),
                  (".th-day input", 2, "하루 모두 고르기 — 남는다. 고르는 동안만 선다")),
    "/secretary": _SECRETARY_TOP,
    "/secretary/start": _SECRETARY_TOP,
    # 시작 폼은 폰에서 접혀 있다(이슈 #20243 판단 40) — 목록 맨 위 「새 기술지원 창」 줄이 편다
    "/field": (("button.fw-new", 1, "새 기술지원 창 — 남는다. 목록 맨 위 줄이고 누르면 시작 폼이 그 자리에 펴진다. 「이 화면」에도 있다"),
               (".fw-band button", 1, "정리 띠의 골라 닫기 — 남는다. 테두리 단추이고 고른 뒤 확인을 눌러야 닫는다(이슈 #20243 판단 37). "
                                      "지난 창이 있을 때만 선다")),
    "/settings": (("#sec-menu a", 1, "내 메뉴 고치기 — 남는다. 화면의 본문에 있는 단추다"),
                  (".set-find .fbox input", 1, "설정 이름·설명·키 필터 — " + _FILTER),
                  (".set-find .fbox .fbtn", 1, "필터 메뉴 — 남는다. 「공장값과 다름」과 「절로 가기」가 든 메뉴를 여는 칸 왼쪽 단추다(이슈 #20485 판단 75·88)"),
                  (".tline .tl-f", 2, "전체·팀이 정한 칸 — 남는다. 지금 거르기를 말한다. 「이 화면」에도 있다(결정 20569.5 물음 5 가 12-09 답의 예외로 승인, 이슈 #20575). "
                                      "팀에 이어진 콘솔에서 팀 값이 하나라도 있을 때만 선다")),
    "/settings/menu": ((".mm .crumbs a", 1, "설정(길잡이) — 남는다"),),
    # 토큰 사용량(이슈 #20436) — 메뉴 밖 화면. 본문 「되돌아가기」(.us-back)는 폰에서 숨고 머리 뒤로 단추 하나다
    "/usage": ((".us-tabs > a", 3, "무엇이 먹었나·줄일 곳·가르기 — 남는다. 지금 보기를 말한다"),
               (".us-per > a", 4, "기간 7·14·30일(상세는 「전체」까지) — 남는다. 지금 기간을 말한다"),
               ("a.us-pc-tap", 1, "처리량 카드의 단계 줄 — 값을 보이므로 남는다. 「이 화면」에도 있다(처리량 단계, 이슈 #20511 판단 7·42)"),
               (".us-empty a.btn", 1, "센 적 없음·못 엶의 다음 걸음 — 남는다. 빈 화면의 단추다")),
    # 고객 하나의 화면(이슈 #20796, `customer_page.py`)
    "/customers/<n>": ((".cu-w > a.cu-row", 3, "안 끝난 것의 첫 줄들 — 남는다. 화면의 본문이다"),),
    "/search": (("input.sw-q", 1, "찾을 말 — 남는다(이번 밖). 열 때 글 칸에 커서가 서서 누르지 않아도 친다"),
                ("button.sw-bob", 3, "대소문자·낱말 단위·정규식 — 남는다. 친 글이 어떻게 맞는지를 바꾸는 단추라 글 칸 곁에 있어야 켜진 줄 안다(이슈 #20646)"),
                ("button.sw-tab", 6, "갈래 탭 — 남는다(이번 밖). 거르기·미리보기가 아이콘만이 되어(이슈 #20278) 줄이 비어 탭이 하나 더 보인다(가로로 밀어 고른다)"),
                ("button.sw-flt", 1, "거르기 — 남는다(이번 밖)"),
                ("button.sw-mb", 1, "미리보기와 열기 방법 — 남는다(이번 밖)")),
}

# 메뉴에 없는 화면(시안 8절 3항 `PHONE_EXTRA`, 시안 inv/inventory.cjs 의 DETAIL 12장 — 기술지원 `/field` 는 서브탭 칸이 되어(이슈 #20243
# 판단 5) 메뉴 쪽 모집단으로 옮겼다, 11장. 「최근 2주」 `/river` 와 「전체 지도」 `/map` 을 더하고(이슈 #20806) 고객 하나의 화면을 더해(이슈 #20796) 14장) — 폰 위쪽 브라우저 시험의 모집단은
# `hotkeys.screens()` 와 이 목록이다. 메뉴에 없는 화면을 새로 만들면 여기 한 줄을 더한다. 번호는 시험의 고정 자료
# (`tests/test_phone_top.py` 의 `FIX`)의 번호다 — 이슈 1(상세·결정·리포트 1·머지 요청 1), 이슈 2(대화), 저장소 `edge`, 고객 1.
PHONE_EXTRA = ("/issues/1", "/issues/2/talk", "/issues?view=made", "/river", "/map",
               "/code/edge/main/blob/doc/r.md", "/docs/console/console-guide-1-start.html", "/merge/1/gate",
               "/issues/1/report/1", "/secretary/start", "/settings/menu", "/search", "/usage", "/customers/1")


def _check_acts(acts):
    """`acts` 의 꼴을 잰다 — 여덟 넘음·이름 여덟 자 넘음·아이콘 겹침은 `ValueError`(시안 8절 1항).

    열쇠가 `<일>:<대상>` 꼴이면 앞이 같은 칸끼리는 아이콘이 같아도 된다 — 한 일을 대상만 바꾼 칸들이라(성능 탭의 PC 마다 한 칸,
    이슈 #20559) 아이콘을 억지로 가르면 다른 일로 읽힌다."""
    acts = tuple(tuple(a) for a in acts or ())
    if len(acts) > ACTS_MAX:
        raise ValueError(f"acts 는 {ACTS_MAX}칸까지다 — {len(acts)}칸")
    icons = {}
    for a in acts:
        if len(a) != 4 or not all(isinstance(x, str) and x for x in a):
            raise ValueError(f"acts 한 칸은 (열쇠, 이름, 아이콘, 대상) 넷이다 — {a!r}")
        if len(a[1]) > ACT_NAME_MAX:
            raise ValueError(f"acts 이름은 {ACT_NAME_MAX}자까지다 — {a[1]!r}")
        work, _, who = a[0].partition(":")
        family = work if who else object()          # 대상이 없는 칸은 저 하나뿐인 일이다
        if icons.setdefault(a[2], family) != family:
            raise ValueError(f"acts 아이콘이 겹친다 — {a[2]!r}")
    return acts


def seat(acts):
    """「이 화면」 칸의 자리(이슈 #20679, 설계 7절) — 위 줄이 먼저인 줄 목록. 칸 수와 상관없이 첫째가 오른쪽 아래(엄지 쪽)이고 왼쪽으로, 넷이 차면
    윗줄 오른쪽부터다. 빈 자리는 None. web/idacts.js `seat` 가 같은 규칙이다."""
    acts = list(acts)
    rows = []
    for i in range(0, len(acts), 4):
        row = acts[i:i + 4]
        rows.insert(0, [None] * (4 - len(row)) + row[::-1])
    return rows


def _fab_cell(a, on="", pressed=None):
    key, name, ic, target = a
    inner = f'{icon(ic)}<span class="fabn">{esc(name)}</span>'
    cur = ' aria-current="page"' if on and key == on else ""          # 지금 보는 칸(`page(act_on=…)`, 이슈 #20111 판 4)
    if pressed and key in pressed:                                     # 켜고 끄는 칸(`page(act_pressed=…)`) — 고정처럼 눌린 상태
        cur += f' aria-pressed="{"true" if pressed[key] else "false"}"'
    if target.startswith("/"):
        return f'<a class="fabact" href="{esc(addr(target))}" data-fk="{esc(key)}"{cur}>{inner}</a>'
    return f'<button type="button" class="fabact" data-fab-pact="{esc(target)}" data-fk="{esc(key)}"{cur}>{inner}</button>'


def _fab_sec(kind, head, cells, rare=""):
    return (f'<div class="fabsec {kind}" role="group" aria-label="{head}"><span class="fabsech" aria-hidden="true">{head}</span>'
            f'<div class="fabcells">{cells}</div>' + (f'<div class="fabrare">{rare}</div>' if rare else "") + '</div>')


# ＋ 둘레의 고리(이슈 #20679) — 48x48 단추의 안쪽 둘레(모서리 14, 가는 길 `.t` 위에 값 `.v`). `pathLength` 100 이라 `.v` 의 길이가 곧 %다
_FAB_RING_PATH = "M24 2H32A14 14 0 0 1 46 16V32A14 14 0 0 1 32 46H16A14 14 0 0 1 2 32V16A14 14 0 0 1 16 2Z"
_FAB_RING = ('<svg class="fabring" viewBox="0 0 48 48" aria-hidden="true">'
             f'<path class="t" d="{_FAB_RING_PATH}"/><path class="v" pathLength="100" d="{_FAB_RING_PATH}"/></svg>')


def fab_html(sendkey=True, acts=(), search=False, on="", pressed=None, send=True):
    """빠른 액션(이슈 #143) — 마크업과 까닭은 `page` 의 주석. 한 창 여러 칸 셸(`desk.render_shell`)도 같은 글자를 싣는다.

    폰 판정(`(max-width:1179px) and (pointer:coarse)`)에서는 같은 글자가 떠 있는 메뉴의 판이 된다(이슈 #20111 판 3, 시안 4.0·10절) —
    절 둘 「어디서나」(`.fabany`)와 「이 화면」(`.fabhere`, `acts` 를 `seat` 차례로 4열에)이다. 절이 비면 서지 않는다. 「어디서나」의 폰 차례는
    CSS `order` 가 정하고(이슈 #20679) DOM 차례는 데스크톱 알약의 것이다. 맨위로·관제소 바꾸기·앱 설정은 칸 뒤 `.fabrare` — 폰에서는 절 머리 줄의
    작은 단추이고 데스크톱에서는 `display:contents` 로 풀린다. 데스크톱 레일과
    좁은 마우스 창은 지금 알약 꼴 그대로다 — 절 껍데기는 `display:contents` 로 풀리고 「이 화면」·절 머리·검색 칸은 감춘다(CSS 가
    가른다). `search` 면 「어디서나」의 다섯째 칸 「검색」 — 내 메뉴를 안 고른 콘솔은 하단 줄에 검색이 없다(시안 8절).

    폰의 ＋ 는 타워 부하를 말한다(이슈 #20679) — 둘레의 고리, 단추 위 낱말, 숨 한 겹은 빈 채로 싣고 web/fabload.js 가 class 와 값만 바꾼다.
    고리와 숨은 설정이 고리를 고른 값에서만 선다(부하 띠는 `loadstrip_html`, 이슈 #20769). 판 맨 위의 부하 줄 자리(`.fabload`)도 빈 채로 싣는다.
    설정은 `.fab` 의 `data-load`·`data-breath`·`data-users`·`data-pcs`(`fab_shell`). 폰 밖에서는 CSS 가 감춘다."""
    # 「새 이슈」는 새 이슈 창(이슈 #20485 판 2) — 창 틀(`web/secwin.js`, 셸이면 `web/desk.js` `fabAct`)이 이동을 막고 지금 화면 옆에 창을 연다(`data-wd-new`). 링크는 JS 없는 길
    # 「보는 저장소」와 인박스는 폰에서 메뉴 시트가 맡는다(이슈 #20679, web/sheet.js `scopeHtml`). 단 내 메뉴를 안 고른 콘솔(`search`)은 하단에 「메뉴」 칸이
    # 없어 시트가 멀다 — 그 콘솔만 두 칸이 남는다. 저장소 칸은 `data-scope-open` 이라 scope.js 가 고르개를 열고(web/fab.js 가 그 전에 판을 닫는다),
    # 이름은 고르개·메뉴 숫자 스크립트가 칠한다. 데스크톱은 CSS 가 감춘다. 세 화면 `acts` 의 `SCOPE_ACT` 칸은 겹치므로 아래에서 거른다
    sname = esc(_scope.name(scope()))
    repo_cell = (f'<button type="button" class="fabact fabscope" data-scope-open aria-haspopup="dialog" aria-label="보는 저장소: {sname}">'
                 f'{icon("source")}<span class="fabn">저장소 <span data-scope-name>{sname}</span><span data-scope-otxt> </span></span></button>') if search else ""
    anys = (repo_cell + f'<a class="fabact" href="{base()}/issues#new" data-wd-new>{icon("note_add")}<span class="fabn">새 이슈</span></a>'
            # 「새 대화」(이슈 #20544 판단 3) — `/talk#new` 가 새 대화 칸에 커서를 둔다(web/plainchat.js). `Shift+N` 과 같은 길이다. 이슈 없이 여는 대화라 새 이슈 옆이다
            f'<a class="fabact" href="{base()}/talk#new" data-newtalk>{icon("add_comment")}<span class="fabn">새 대화</span></a>'
            f'<a class="fabact fabinbox" href="{base()}/inbox">{icon("inbox")}<span class="fabn">인박스에 던지기</span></a>'
            # 「화면 보내기」(이슈 #20110 판단 4) — 다이얼을 닫고 찍는다. 값은 찍는 동안 도는 단추(닫힌 다이얼 안은 안 보인다)
            + ((f'<button type="button" class="fabact" data-ss-open=".topsend">{icon("screenshot_monitor")}<span class="fabn">화면 보내기</span>'
                f'{"<kbd>p</kbd>" if hotkeys_on() and sendkey else ""}</button>') if send else "")
            + '<hr class="fabsep" aria-hidden="true">'
            + (f'<a class="fabact fabsrch" href="{base()}/search" data-swopen>{icon("search")}<span class="fabn">통합 검색</span></a>'
               if search else "")
            # 「폰 녹음」(이슈 #20594 판 4) — 녹음을 쓰는 앱 안에서만 선다(`wdNative.rec === true`). 누르면 앱의 녹음 화면이 열린다
            + f'<button type="button" class="fabact fabapp" data-app-rec hidden>{icon("graphic_eq")}<span class="fabn">폰 녹음</span></button>'
            # 「아이디어 통화」(이슈 #20896) — 걸 수 있는 관제소에만 선다. 누름은 web/calldial.js 가 받는다(폰은 web/fab.js 가 판의 기록 칸을 먼저 걷는다)
            + (f'<button type="button" class="fabact" data-idea-call>{icon("call")}<span class="fabn">아이디어 통화</span></button>' if idea_on() else "")
            # 「사진 찍기」(이슈 #20792 판 2) — 카메라를 쓰는 앱 안에서만 선다(`wdNative.photo === true`). 누르면 앱의 카메라가 열린다
            + f'<button type="button" class="fabact fabapp" data-app-photo hidden>{icon("photo_camera")}<span class="fabn">사진 찍기</span></button>'
)
    # 칸 뒤의 작은 단추(이슈 #20679). 「관제소 바꾸기」(이슈 #20594 판 2)는 앱이 이은 관제소가 둘 이상일 때만 선다(`wdNative.many`) — 누르면 앱의 관제소
    # 고르기 화면이 열리고, 폰 글은 「관제소」다. 「앱 설정」은 관제소 앱 안에서만 선다(web/appbridge.js 가 `wdNative` 를 보고 세운다). 이름 아래
    # 「새 버전」(판 5)은 앱의 새 버전이 나왔고 사람이 안 치웠을 때만 선다(`wdNative.news`)
    rare = (f'<a class="fabact fabtop" href="#">{icon("vertical_align_top")}<span class="fabn">맨위로</span></a>'
            f'<button type="button" class="fabact fabapp" data-app-consoles hidden aria-label="관제소 바꾸기">{icon("dns")}'
            '<span class="fabn">관제소<span class="fabpc"> 바꾸기</span></span></button>'
            f'<button type="button" class="fabact fabapp" data-app-settings hidden>{icon("settings")}<span class="fabn">앱 설정</span>'
            '<span class="fabnew" data-app-news hidden>새 버전</span></button>')
    rows = seat([a for a in acts if a[0] != SCOPE_ACT[0]])
    fab_data = "".join(f' data-{k}="{v}"' for k, v in fab_shell().items())
    here = _fab_sec("fabhere", "이 화면", "".join(_fab_cell(a, on, pressed) if a else '<span class="fabgap" aria-hidden="true"></span>'
                                                 for row in rows for a in row)) if rows else ""
    return ('<label class="fabscrim" for="fabtog" aria-label="빠른 액션 닫기">'
            '</label>'
            f'<div class="fab"{fab_data}><div class="fabacts">'
            '<span class="fabhead" aria-hidden="true">빠른 액션</span>'
            # 처음 한 번 안내 — 폰에서만 web/fab.js 가 줄마다 편다. 첫 줄은 `wd.fab.hint`, 뒤 줄은 `wd.fab.moved` 가 없을 때이고, 어느 칸이든
            # 누르면 둘 다 적고 다시 안 낸다. 고리·띠 줄의 글과 서는 때는 web/fabload.js 가 준다(이슈 #20679·#20769)
            '<p class="fabhint" hidden><span data-h="slide" hidden>누른 채 밀어서 떼도 된다.</span><span data-h="ring" hidden></span>'
            '<span data-h="moved" hidden>저장소와 인박스는 「메뉴」로 옮겼다.</span></p>'
            # 부하 줄과 많이 쓰는 것(이슈 #20679) — 폰에서 판을 펼 때 web/fabload.js 가 채운다
            '<div class="fabload" hidden></div>'
            + _fab_sec("fabany", "어디서나", anys, rare) + here +
            '</div>'
            f'<label class="fabmain" for="fabtog" aria-label="빠른 액션" title="빠른 액션">'
            f'<span class="fabhalo" aria-hidden="true"></span>{_FAB_RING}{icon("add")}'
            '<span class="fabword" aria-hidden="true" hidden></span>'
            f'<span class="fablbl" aria-hidden="true">빠른 액션</span></label></div>'
            + loadstrip_html())


def sec_html():
    """폰 하단 줄 오른쪽 끝 단추(이슈 #20111 판 3, 시안 4.0 「단추 둘」) — 56x48, `nav` 밖에 서고 폰 판정에서만 보인다. 설정
    `chat.phone_slot`(`phone_slot()`)이 조수·대화·지원 가운데 하나를 둔다(이슈 #20544 → #20564 에서 지원을 더했다). 길게 누르면 셋 가운데
    고르는 고르개가 뜬다(`web/phoneslot.js` — 고르면 이 HTML 과 같은 꼴로 다시 짓는다, 그물 tests/test_phone_slot.py). `data-slot` 이 지금 둔
    것이고 바닥 띠 `.hb` 는 누르는 동안 찬다. 세 꼴 모두 `aria-haspopup="menu"` 와 길게 누르는 법을 읽는 이름(`aria-description`)이 선다.

    조수일 때: 종 아이콘과 이름은 늘 서고, 작업 중 초록 점(`.dot`)·볼 것 수(`.cnt`)·안 끝난 임시 조수의 펼침 표시(`.sx`)는 감춘 채 서서 값을
    web/secretary.js 가 칠한다. 누르면 조수 창(폰 아래 시트)을 여닫는다. 스크립트가 없으면 `/secretary` 로 간다. 여닫는 단추라
    `role="button"`(눌린 꼴 `aria-pressed` 는 단추 역할에만 있다 — 9-10 리뷰 M4), Space 는 web/secretary.js 가 누름으로 받는다.
    대화일 때: `/talk` 로 가는 링크다. `data-sec` 를 달지 않는다 — 달면 누름이 조수 창을 연다. 수(나를 기다림)와 「새 답」은 web/phoneslot.js 가 칠한다.
    지원일 때: `/field` 로 가는 보통 링크다(대화와 같은 꼴, 이슈 #20564 판단 13). 읽는 이름은 「지원(기술지원)」 — 단추 글만 줄인다(판단 16)."""
    sec, chat = esc(secretary_ledger.NAME), TALK_NAME
    pick = f'aria-haspopup="menu" aria-description="길게 누르면 {sec}·{chat}·{FIELD_SHORT} 가운데 고른다"'
    if _PHONE_SLOT == "chat":
        head = f'href="{base()}/talk" data-slot="chat" aria-label="{chat}" {pick}'
        ic, name = "chat_bubble", chat
    elif _PHONE_SLOT == "field":
        head = f'href="{base()}/field" data-slot="field" aria-label="{FIELD_SHORT}(기술지원)" {pick}'
        ic, name = "support_agent", FIELD_SHORT
    else:
        head = (f'href="{base()}{SECRETARY_PATH}" role="button" data-sec data-slot="secretary" aria-label="{sec}" aria-pressed="false"'
                f' {pick}')
        ic, name = "room_service", sec
    return (f'<a class="secbtn" {head} draggable="false">'
            f'<span class="bi">{icon(ic)}<span class="sx" hidden>{icon("expand_less")}</span></span>'
            f'<span class="bn">{name}</span><i class="dot" aria-hidden="true" hidden></i>'
            '<b class="cnt" aria-hidden="true" hidden></b><i class="hb" aria-hidden="true"></i></a>')


def sec_tip(hk):
    """조수 단추 툴팁 첫 줄(이슈 #20243 판단 56) — 「<이름> 창 — 단축키 g 다음 <글자>」, 단축키가 꺼졌거나 없으면 「<이름> 창」. 둘째 줄(마지막
    답, 판단 54)은 web/secretary.js `paint`·web/desk.js `secDraw` 가 단다."""
    return f"{secretary_ledger.NAME} 창" + (f" — 단축키 g 다음 {hk}" if hk else "")


def top_sec_html():
    """셸이 아닌 마우스 화면의 조수 머리 단추(이슈 #20111 판 3 → 이슈 #20243 판단 20·54·56) — `a.topsec[data-sec]`, 화면 보내기 왼쪽. 조수
    창을 여닫는다(열린 동안 눌린 꼴은 web/secretary.js 가 칠한다). 마우스 폭마다 같은 꼴 — 그림과 「조수」 글자(web/shell.css), 단추 안에는 글쇠가
    없다(이슈 #20278 어긋남 1·2, 글쇠 `g 9` 는 툴팁 첫 줄과 `?` 목록이 싣는다). 그림이 레일 「알림」의 종과 닮아 글자를 남기는 단추라
    `data-keep-label="clash"`(뜻 사전 1-4 (다))다. 폰은 `data-pc` 로 걷는다. 스크립트가 없으면 `/secretary` 로 간다."""
    name = esc(secretary_ledger.NAME)
    hk = hotkeys().get(SECRETARY_PATH, "") if hotkeys_on() else ""
    return (f'<a class="topsec tipdown" href="{base()}{SECRETARY_PATH}" role="button" data-sec data-keep-label="clash" data-pc aria-label="{name}" aria-pressed="false"'
            f'{tip(sec_tip(hk))}>'
            f'<span class="bi">{icon("room_service")}<span class="sx" hidden>{icon("expand_less")}</span></span>'
            f'<span class="tslbl">{name}</span>'
            '<i class="dot" aria-hidden="true" hidden></i><b class="cnt" aria-hidden="true" hidden></b></a>')


_HK_ANCHOR_RE = re.compile(r'<a class="ditem[^"]*"[^>]*\sdata-hk="[^"]*"[^>]*>.*?</a>', re.S)


def slot_hotkeys(active):
    """칸 모드 문서의 숨은 단축키 틀(이슈 #20088) — 드로어를 빼도 `g`+글자 이동(`keys.js` chord 가 `a.ditem[data-hk]` 를
    찾는다)이 살게 드로어의 단축키 앵커만 `hidden` 틀에 옮겨 싣는다. 드로어가 그린 앵커를 그대로 떠 오므로 모집단(내 메뉴
    접힘·바로가기 포함)이 드로어와 같다. 단축키 끔이면 앵커가 없어 빈 틀이다."""
    return f'<div id="slot-hk" hidden>{"".join(_HK_ANCHOR_RE.findall(drawer(active)))}</div>'


def page(title, body, *, active="", refresh=None, subtitle="", chrome=None, recent="", findbox=False, fresh="", acts=(), act_on="", act_pressed=None, sendkey=True, markkey=True, head=None, head_tabs="", head_bar="", back=None, stage_name="", private=False):
    """화면 한 장. refresh 는 스스로 새로 고치는 초 단위 간격이다(넣지 않으면 자동 갱신 없음). 표지 `<meta name="wd-refresh">` 를 보고
    `web/fresh.js` 의 타이머가 새로 고친다 — 화면 보내기 창이 열려 있으면 건너뛴다(이슈 #20110). 스크립트가 꺼진 브라우저만 meta refresh 다.

    자동 갱신을 인자로 받는 이유: 사람이 <textarea> 에 답을 쓰는 화면(/pending)에서
    이것을 켜면 **입력 중인 답이 통째로 날아간다**. 그래서 화면마다 켤지
    끌지를 부르는 쪽이 정하고, 기본은 끔이다.

    chrome(spec §3): None 이면 요청 컨텍스트(`chrome_on()` — 쿼리 `chrome=0` 이 끈다)를
    읽는다. False 면 드로어·머리 메뉴 버튼·서브탭·하단 탭·FAB 와 그 토글 체크박스를 빼고
    PANEL_JS 를 싣는다 — iframe 패널 안에서 셸이 그것들을 한 번만 그리던 자리다(그 셸
    `/dev` 는 #748 에서 걷었다). `chrome=0` 문서는 셋이다 — 따로 창(따로 열기·창으로 떼기·대화 면 새 창, 이슈 #20297),
    알림 판 iframe(`web/noteover.js`), 조수 창 iframe(`web/secwin.js`, `secwin=1`).
    **스크립트는 전부 남긴다**: 드래그·조각 로더·키 층은 패널 안에서도 돌아야 하고, iframe 은
    각자 독립 document 라 키 이벤트가 포커스된 패널에만 간다. 모든 화면이 같은 신선도 속성을
    싣는다(이슈 #20004) — 크롬 끔은 `<body>` 의 class 만 다르다(tests/test_chrome.py).

    stage_name(이슈 #20682): 폰 머리의 뒤로 단추가 이 화면을 부르는 이름(`data-stage-name`). 비면 단계 지도의 이름, 그것도 없으면 제목이다.

    back(이슈 #20436): 폰 뒤로 단추(`a.stg-back`)의 갈 곳 `(앱 주소, 이름)` — 단계 지도의 부모 대신 질의·조각까지 든 자리로 보낼 때
    (토큰 사용량 상세 → 온 목록의 그 줄). 안 주면 단계 지도의 부모다. 단계 2 이상의 크롬 문서에서만 쓰인다.

    private(이슈 #20726): 비밀값을 치는 화면이면 True — 화면 마킹과 화면 보내기(머리 단추, 떠 있는 메뉴 칸, 스크립트)를 싣지 않는다. 마킹의
    발췌는 칸에 친 값을 그대로 담는다(`web/mark.js` `excerpt`).

    recent(이슈 #390 보정 2): 최근 화면 칩에 쓸 이름. 안 주면 `RECENT_JS` 가 종전대로
    <h1> 을 읽는다 — 그래서 이 인자를 안 쓰는 화면의 `<body>` 는 글자 하나까지 같다.
    쓰는 쪽은 **한 화면이 여러 상태를 갖는** 곳이다: /code 는 h1 이 고정 "코드" 라
    질의가 다른 두 방문이 같은 이름의 칩 둘로 섰다. 제목이 아니라 *그 방문을 가르는
    값*을 담아라(24자에서 잘린다 — RECENT_JS 의 `slice(0,24)`).

    findbox(이슈 #1619, #1611 판단 기록 결정 31): 본문에 늘 보이는 찾기 칸(`data-wd-find`·`name=q`)이 선 화면이면
    True — `/` 는 그 칸으로 가므로(keys.js `focusSearch`) 머리 검색 단추가 `data-nokey` 를 달아 툴팁 끝 글쇠 `/` 를 뗀다. 한 화면에
    `/` 표식이 둘이면 누르기 전에 어디에 설지 모른다. 쓰는 곳은 `/docs` 허브와 `/code` 랜딩·찾기 화면이고, 안 쓰는
    화면은 글자 하나까지 종전과 같다.

    sendkey(이슈 #20110): `p` 가 화면 보내기인 화면인가. 그 글자를 제 것으로 쓰는 화면(관전의 변경 스트림 — 「이전 변경」)은 False 를 준다.
    머리 단추가 `data-nokey` 를 달아 키 층이 `p` 를 흘리고, 툴팁·빠른 액션·도움말에 `p` 를 적지 않는다. 단추 자체는 그대로 연다.

    markkey(이슈 #20163): `m` 이 화면 마킹인 화면인가. 그 글자를 제 것으로 쓰는 화면(현황 성능 탭 — 「메모리 순」)은 False 를 준다.
    `sendkey` 와 같은 꼴이다 — 마킹 토글이 `data-nokey` 를 달아 키 층이 `m` 을 흘리고, 툴팁에 `(m)` 을 적지 않는다. 마킹은 머리 단추로 된다.

    fresh(이슈 #20004 설계 2.2-4·2.7): 이 화면이 보는 변경 낱말 — `issues`·`decisions`·`perms`(권한 요청)·`issue:<번호>` 를 공백으로
    나눈다. `<body>` 는 늘 그릴 때의 기동 id·변경 번호(`changes.stamp()`)를 `data-fresh-seq`·`data-fresh-boot` 로 싣고,
    값이 있으면 그 뒤에 `data-fresh` 를 붙인다. `web/fresh.js` 가 이 셋을 읽는다.

    acts(이슈 #20111 판 3, 시안 8절): 이 화면의 일 — `(열쇠, 이름, 아이콘, 대상)` 의 차례 튜플(자주 쓰는 차례로). 폰 떠 있는
    메뉴의 「이 화면」 절에 `seat` 자리로 선다. 대상이 `/` 로 시작하면 콘솔 주소(접두 없이)이고, 아니면 본문의 `[data-pact="<대상>"]`
    요소를 대신 누른다 — 본문의 그 요소는 폰에서 `display:none` 으로만 감추고 DOM 에 남긴다. 여덟 넘음·이름 여덟 자 넘음·아이콘
    겹침은 `ValueError`. 폰 머리(`.top`)에 누르는 것을 새로 두지 않는다 — 두어야 하면 `PHONE_TOP` 에 까닭을 적는다. 떠 있는 메뉴가
    없는 패널(`chrome=False`)과 칸 모드에서는 안 준 것과 같다. 안 쓰는 화면은 「이 화면」 절이 없다.

    act_on(이슈 #20111 판 4 결정 48): `acts` 가운데 지금 보는 칸의 열쇠 — 그 칸이 `aria-current="page"` 로 켜진다(보기 바꾸기 칸처럼
    지금 어디인지 말하는 칸). `acts` 에 없는 열쇠는 `ValueError`.
    act_pressed: 켜고 끄는 칸의 `{열쇠: 켜졌나}` — 그 칸이 `aria-pressed="true|false"` 다(이슈 상세의 고정). 켜진 바탕은 act_on 과 같다.

    head(이슈 #20200 판 2): 단계 칸 문서(`wdstage=1`)의 머리 글 셋 `(제목, 부제 글자, 면 줄)` — 면 줄은 `(이름, 앱 주소, 켬)` 의 차례다.
    칸 문서는 `.top` 을 감추고 껍데기가 이 셋으로 머리를 그린다(`<body>` 의 `data-stage-title`·`data-stage-sub`·`data-faces`). 안 주거나
    자리가 None 이면 그 자리는 제목·부제 글자와, 단계 1 화면이면 서브탭 칩(`subnav_items`)이다. 칸 문서가 아니면 안 준 것과 같다(바이트 그대로).
    넷째 자리(있으면, 이슈 #20420 ③④)는 껍데기 머리 표지 이름의 차례다 — `STAGE_MARKS` 안의 이름마다 `data-stage-<이름>="1"` 이 붙는다
    (`more` 는 머리 오른쪽 ⋮ 단추, `body` 는 제목 누름 → 본문 팝업. 칸 창이 `wdTalkMore`·`wdTalkBody` 를 낸다 — 지금은 대화 면만).

    head_bar(이슈 #20762): 제목 줄에 탭과 나란히 서는 도구줄 html(`flow_view.toolbar`). 폰 단계 칸 문서는 머리를 껍데기가 그려 본문 맨 앞에 싣는다.
    이 줄을 준 화면은 「따로 열기」를 머리에 세우지 않는다 — 도구줄 ⋯ 가 든다(`popout_item`).
    head_tabs(이슈 #20145 판 3 판단 24 → #20152 판 1): 제목 줄 탭 html — `<h1>` 바로 뒤에 그대로 선다(`flow_view.tabs_html` — 작업·
    내가 할 일). 탭은 폰 머리에 서는 누르는 것이라 `PHONE_TOP` 에 까닭이 있다. 안 쓰는 화면은 글자 하나까지 종전과 같다.

    셸 CSS·JS 는 **본문이 아니라 `/assets/<내용해시>` 참조로** 나간다(이슈 #356) —
    화면마다 지고 가던 184KB 가 첫 방문 한 번으로 줄고, 그 다음부터는 캐시다.
    무엇을 싣느냐는 안 바뀌었다: 14개 공통 조각은 `SHELL_JS_PARTS` 순서 그대로
    한 파일이고, 조건부 셋(sheet·panel·keys)은 종전과 같은 조건으로 갈린다."""
    # 메뉴 이름(이슈 #20485) — 제목이 그 화면의 공장 이름과 같을 때만 내 이름으로 바꾼다. 「결정 3건」처럼 화면이 지은 제목은 그대로다
    if active in _NAMES and title == factory_name(active):
        title = _NAMES[active]
    acts = _check_acts(acts)
    if act_on and act_on not in {a[0] for a in acts}:
        raise ValueError(f"act_on 은 acts 의 열쇠다 — {act_on!r}")
    if act_pressed and not set(act_pressed) <= {a[0] for a in acts}:
        raise ValueError(f"act_pressed 는 acts 의 열쇠다 — {act_pressed!r}")
    if chrome is None:
        chrome = chrome_on()
    # 칸 모드(이슈 #20088) — 한 창 여러 칸 셸의 칸(iframe) 안. 크롬 켬의 한 꼴이다: 토글·메뉴 글·FAB·폰 시트·내비 접기 부트·
    # 드로어·하단 탭은 셸이 한 번만 그리므로 빼고, 서브탭·`_band`·접힌 메뉴 자산(팀 표지)은 화면 몫이라 남긴다.
    # 크롬 끔(`chrome=0` 패널)이 이기면 칸 모드는 서지 않는다.
    slot = chrome and slot_on()
    # 단계 칸 문서(이슈 #20200 판 2, `wdstage=1`) — 껍데기의 칸 iframe 안. 크롬 켬의 한 꼴이다: 단계 뒤로 단추·도메인 한 줄·
    # 첫 진입 부트는 그리지 않고(껍데기가 든다), 토글·FAB·드로어·시트·당기기는 남긴다(자리 맞추기는 판 3). 하단 탭은 DOM 에 두고
    # `stage.css` 가 감춘다 — `sheet.js` 가 그 탭에서 메뉴를 읽고(없으면 시트 스크립트째 안 선다) 껍데기가 하단 「메뉴」·켜진 탭
    # 다시 누름을 이 문서의 `esqSheet.menu()`·`here()` 에 시킨다. 데스크톱 칸이 이긴다.
    stage = chrome and not slot and stage_slot_on()
    # 칸 모드에서는 `wd-refresh` 표지 대신 `data-slot-refresh` — 뒤에 숨은 칸이 30초마다 다시 싣지 않게 `slot.js` 가
    # 보일 때만 다시 싣는다(새로 고치는 것은 둘 가운데 하나다).
    meta_refresh = (f'<meta name="wd-refresh" content="{int(refresh)}">'
                    f'<noscript><meta http-equiv="refresh" content="{int(refresh)}"></noscript>') if refresh and not slot else ""
    # 제목과 부제는 저마다 한 줄이다 — 데스크톱은 나란히, 폰은 부제가 아래 줄(CSS 「머리 폰 꼴」, 이슈 #2310)
    sub = f'<p class="sub">{_subtitle_html(subtitle)}</p>' if subtitle else ""
    # 탭·북마크 이름은 브랜드로 고정하고(폰에서 이걸로 찾는다), 화면 안 제목은
    # 지금 보고 있는 섹션을 말한다. 둘을 같게 두면 북마크가 "판단 대기함"이 된다.
    tab = brand() if title == BRAND else f"{brand()} · {title}"
    light, dark = THEME_COLORS
    # 키보드 층(이슈 #349) — 꺼져 있으면 스크립트 자체를 안 싣는다(스펙 3e 2항).
    # 익히기 알림 끔(#2345 판단 49)은 키 스크립트의 `data-promo="0"` 으로 알린다 — 켬이 기본이라 끔일 때만 단다.
    promo = "" if hotkeys_promo() else ' data-promo="0"'
    # 놓은 글자(`HOTKEY_RETIRED`, #20145 판 2 판단 22)는 `data-hk-old` — `g h` 가 칸이 없어도 이슈로 간다.
    keys = (f'<script src="{addr(KEYS_JS_URL)}"{promo} data-hk-old="{esc(hk_old_json())}"></script>'
            if hotkeys_on() else "")
    # 드로어 체크박스는 body **첫 자식** — `~` 는 뒤따르는 형제만 잡는다(scrim·drawer 가
    # 뒤에 온다). 화면 밖 1px 이라 안 보이지만 키보드 포커스는 산다(.edittog 관례).
    # aria-label 직접 — label 이 3장(menu·닫기×2) 걸려 있어 이름이 뒤섞인다.
    # autocomplete=off — Firefox 가 뒤로가기에서 폼 상태를 복원해 드로어가 열린 채 온다.
    # FAB 토글도 같은 관례 — 드로어 체크박스 옆에 모아 계약을 한눈에 둔다.
    toggles = TOGGLES if chrome and not slot else ""
    # 좌상단 메뉴(이슈 #140) — 드로어를 연다. 전 화면 경로가 그 안에 있다. 폰(시트가 서는 터치 폭)과 하단 탭에 「메뉴」 칸이
    # 있는 접힌 메뉴(팀·내 메뉴)에서는 CSS 가 감춘다 — 같은 드로어·시트로 가는 문이 둘이었다(이슈 #2308 판단 1). DOM 은 남긴다.
    # 폰에서 감추는 머리 손잡이는 `data-pc` 를 단다(이슈 #20111 판 3 — 시안의 `wide` 는 `.btn.wide` 와 겹친다). 칸 하나 꼴 셸(`single`)의 칸은
    # 레일 없는 창 폭(768~1179)에서 셸 없는 화면과 같은 때에 선다 — 접힌 메뉴가 아닐 때(`desk.css`)고, 눌림은 셸의 드로어를 연다(`web/slot.js`).
    # 그 밖의 폭과 접힌 메뉴에서는 `desk.css` 가 감춘다.
    topmenu = (f'<label class="topmenu" for="mtog" aria-label="메뉴" data-pc>'
               f'{icon("menu")}</label>') if chrome and (not slot or _DESK_WINDOW == "single") else ""
    # 하단 탭 — 칸 하나 꼴 셸의 칸 문서는 셸 없는 화면과 같은 줄을 레일 없는 창 폭(768~1179)에서 든다(`data-solo` 표지, 모양은 `desk.css`·표지는 `web/slot.js`).
    # 접힌 메뉴의 줄은 「메뉴」 칸이 있어 위 머리 단추를 `team.css` 가 걷던 것과 짝이다. 탭 셸의 칸은 줄이 셸에 있어 안 그린다(바이트 그대로).
    bottom_nav = nav(active, solo=slot) if chrome and (not slot or _DESK_WINDOW == "single") else ""
    # 빠른 액션 FAB(이슈 #143) — 스피드 다이얼. 데스크톱 알약은 전 화면 동일하다(화면별 「이 화면」 절과 「검색」 칸은 폰
    # 판에만 선다 — 아래 이슈 #20111 판 3). 맨위로가
    # 다이얼에서 가장 가까운 칸 — 셋 중 가장 잦은 동작이라 엄지 이동이 제일 짧아야 한다.
    # `/inbox` 의 첫 카드가 던지기 상자다(이슈 #354 — 발사는 이슈·조각 상세에서 하므로
    # 고정 주소가 없다). 리다이렉트를 안 태우는 것은 `/pending` 이 세운 관례다.
    # 꼴과 이름(이슈 #2308 판단 3 — #2280 판단 59 의 옅은 꼴을 셸 전체로): 바탕은 `--sel-bg`, 아이콘은 `--accent`, 이름은
    # 어디서나 「빠른 액션」이다. 데스크톱 레일 폭에서는 아이콘 옆 글 이름표(`.fablbl`)가 보이고 그 밖은 `aria-label`·`title`
    # 이 이름이다. 다이얼 머리 「빠른 액션」과 만들기 둘·「맨위로」 사이 가름줄은 보이는 꾸밈이라 읽지 않는다(`aria-hidden`).
    # 폰은 같은 글자가 떠 있는 메뉴의 판이다(이슈 #20111 판 3) — 「이 화면」 절은 `acts`, 「검색」 칸은 하단 줄에 검색이 없는
    # 접히지 않은 메뉴에서만. 조수 단추(`sec_html`)는 하단 줄 뒤에 선다.
    fab = fab_html(sendkey, acts, search=not folded(), on=act_on, pressed=act_pressed, send=not private) if chrome and not slot else ""
    # 폰 메뉴 하단 시트(이슈 #522) — 빈 껍데기만 서고 내용은 SHEET_JS 가
    # **드로어 DOM 을 읽어** 채운다. `chrome=False`(iframe 패널)면 싣지 않는다:
    # 패널 안엔 드로어도 하단 탭도 없어 읽을 목록도 여는 손짓도 없다.
    # 자리는 하단 탭 뒤 — z-index(스크림 65 / 본체 70)가 층을 정하므로 자리는
    # 레이아웃에 안 낀다(FAB 는 Tab 순서 때문에 토글 뒤로 갔다 — #953).
    sheet = ('<div class="sheetscrim" aria-hidden="true"></div>'
             f'<div class="sheet" role="dialog" aria-label="화면 이동" data-talk-all="{addr(TALK_ALL_HREF)}"></div>'
             '<div class="edgeband" aria-hidden="true"></div>'
             f'<div class="ptr" aria-hidden="true">{icon("refresh")}</div>'
             ) if chrome and not slot else ""
    sheet_js = f'<script src="{addr(SHEET_JS_URL)}"></script>' if chrome and not slot else ""
    # 보는 저장소 스크립트(이슈 #20179 판 4 작업 7)는 드로어가 싣는다(`_drawer_wrap`) — 드로어 없는 칸 문서는 여기서 싣는다(본문의 「안 정함 n」·
    # 「저장소 고르기」 누름이 산다)
    scope_js = f'<script src="{addr(SCOPE_JS_URL)}"></script>' if slot else ""
    panel_js = "" if chrome else f'<script src="{addr(PANEL_JS_URL)}"></script>'
    send_js = f'<script src="{addr(SCREENSEND_JS_URL)}" defer></script>' if chrome and not private else ""
    # 따로 창 공용 부품(이슈 #20297) — 크롬·칸·`chrome=0` 모든 문서. 따로 창이 아닌 문서에서는 다시 붙이기 단추를 감추고 셸 채널에 답하지 않는다
    pop_js = f'<script src="{addr(POPOUT_JS_URL)}" defer></script>'
    page_js = "".join(f'<script src="{addr(u)}"></script>' for u in PAGE_SCRIPT_URLS)
    # 내비 접기 부트(#717) — 레일이 있는 화면(chrome)에만, 스타일시트 **앞**에.
    # 패널(nochrome)엔 레일이 없어 안 싣는다(그 `<head>` 도 종전과 같다).
    boot = f'<script src="{addr(NAVFOLD_BOOT_URL)}"></script>' if chrome and not slot else ""
    # 칸 모드 스크립트는 머리 맨 앞 — 셸이 칸을 받는 `adopt` 가 다른 스크립트보다 먼저 동기로 돈다(이슈 #20088).
    # 첫 진입 갈아타기 부트는 주소에 `desk=1` 없는 데스크톱 힌트 요청에만(`set_desk_boot`) 같은 자리에 선다 — 첫 그리기 전에 갈아탄다.
    slot_js = (f'<script src="{addr(SLOT_JS_URL)}"></script>' if slot
               else f'<script src="{addr(STAGESLOT_JS_URL)}"></script>' if stage else "")
    # 손맛 모듈은 동기·Motion 은 defer(이슈 #20186) — 크롬·패널·칸 문서 모두. 본문 인라인 엔진보다 앞이어야 한다.
    feel_js = f'<script src="{addr(FEEL_JS_URL)}"></script><script src="{addr(MOTION_JS_URL)}" defer></script>'
    # 칸 모드 꼴(`body.slot` — 레일·하단 탭 자리 비우기)은 공유 `shell.css` 가 아니라 셸과 같은 `desk.css` 에 둔다.
    # 단계 칸 꼴(`body.stage` — 머리·서브탭 줄 감추기)도 공유 `shell.css` 가 아니라 `stage.css` 에 둔다.
    slot_link = (f'<link rel="stylesheet" href="{addr(DESK_CSS_URL)}">' if slot
                 else f'<link rel="stylesheet" href="{addr(STAGE_CSS_URL)}">' if stage else "")
    desk_boot = (f'<script src="{addr(DESKBOOT_URL)}"></script>'
                 if chrome and not slot and not stage and desk_boot_on() else "")
    # 폰 단계 갈아타기 부트(이슈 #20200 판 2) — 데스크톱 부트 바로 뒤 자리(`add_stage_boot` 와 같은 바이트)
    stage_boot = (f'<script src="{addr(STAGEBOOT_URL)}"></script>'
                  if chrome and not slot and not stage and stage_boot_on() else "")
    # 패널 표식(리뷰 Important 1) — 요소를 걷으면 CSS 가 그 요소를 위해 비워 둔 자리도
    # 걷어야 한다(하단 탭 68/76px·햄버거 46px·1180px+ 레일 폭). 표식은 class 하나고 그 밖은 크롬 켬과 같다.
    # 신선도 속성(이슈 #20004 설계 2.2-4)은 모든 화면에 — 그릴 때의 기동 id·변경 번호를 싣고, 화면이 보는 낱말이
    # 있으면 그 뒤에 붙인다. 번호는 요청 들머리에 잡은 값이다(`changes.begin`, `console.do_GET`) — 여기서 새로 재면
    # 그리는 사이에 커밋된 쓰기를 본 것으로 싣는다. 요청 밖이면 지금 잰다. 감시기가 없으면 파일을 열지 않고 `(BOOT, 0)`.
    f_boot, f_seq = changes.stamp()
    fresh_attr = f' data-fresh-seq="{int(f_seq)}" data-fresh-boot="{esc(f_boot)}"'
    if fresh:
        fresh_attr += f' data-fresh="{esc(fresh)}"'
    # 단계 속성(이슈 #20200 판 1) — 요청 안에서만, 칸 밖 문서(단계 0)는 안 싣는다. 뒤로 단추는 폰 머리의 몫이라 크롬 문서에만.
    stg = _stage(title)
    stage_back = ""
    if stg is not None and stg.level:
        fresh_attr += f' data-stage="{stg.level}" data-parent="{esc(stg.parent)}" data-stage-name="{esc(stage_name or stg.name or title)}"'
        if stg.level >= 2 and chrome and not slot and not stage:
            stage_back = stage_back_html(*(back or (stg.parent, stg.parent_label)))
    # 파일 링크(이슈 #20581)와 새 창 링크(이슈 #20665)를 따로 창으로 — 값은 창 크기, 끈 콘솔과 폰 단계 칸에는 없다. 누름을 받는 것은 `web/popout.js` 다
    code_attr = f' data-codewin="{esc(popout_size())}"' if code_window_on() else ""
    if link_window_on():
        code_attr += f' data-linkwin="{esc(popout_size())}"'
    if slot:
        if refresh:
            fresh_attr += f' data-slot-refresh="{int(refresh)}"'
        body_tag = f'<body class="slot"{fresh_attr}{code_attr}>'
    elif stage:
        body_tag = f'<body class="stage"{fresh_attr}{_stage_head_attrs(title, subtitle, active, stg, head)}>'
    else:
        # 이슈 창·따로 창 안 이슈 문서(이슈 #20445)는 크롬 끔에 `iwin` 을 더한다 — 판·창 꼴 CSS 와 `web/issuewin.js` 가 읽는다
        body_tag = (f'<body{fresh_attr}{code_attr}>' if chrome
                    else f'<body class="nochrome iwin{" iw-post" if getattr(_REQ, "iwin_post", False) else ""}"{fresh_attr}{code_attr}>' if iwin_on() else f'<body class="nochrome"{fresh_attr}{code_attr}>')
    # `.top` 은 안 쓰는 화면에서 **글자 하나까지 종전과 같아야** 한다 — 값이 있을 때만
    # 속성이 붙는다. 중첩 f-string 을 안 쓰는 이유는 이 파일의 하한이 3.11 이라서다
    # (같은 따옴표 중첩은 3.12 부터다 — CLAUDE.md 의 `Python ≥ 3.11`).
    top_attr = f' data-recent="{esc(recent)}"' if recent else ""
    # 발사 준비 띠(이슈 #1267 T5)는 서브탭 **뒤**에 선다 — `body > .top + .chips` 인접 계약(서브탭 숨김·폰 칩 띠)을
    # 안 깨려고 `.top` 바로 뒤가 아니다. 모드를 보지 않는다 — 원천이 꽂혀 있고 크롬 화면이면 부른다(이슈 #2294).
    band = _band(active) if chrome else ""
    # 개인 접힌 메뉴(이슈 #1647 설계 6.1)는 `mine` 표식을 달고 접힌 메뉴 자산 셋(`TEAM_*`)을 함께 싣는다.
    # 내 메뉴에 서는 칸이 없으면 표식도 자산도 없어 출력이 지금과 같다.
    mine_mark = folded()
    # 셸 CSS 는 `.top` 바로 뒤 `.chips` 를 서브탭으로 걷고 칠한다(web/shell.css:850-866·1692) — 서브탭 없는 고른 화면에서는
    # 본문 첫 칩 줄(`/issues` 보기 칩·`/decisions` 거르기)이 대신 걷혔다. 빈 자리 표지로 그 자리를 채운다.
    sub_html = subnav(active) if chrome else ""
    if mine_mark and chrome and not sub_html:
        sub_html = NOSUB
    # 도메인이 열리는데 직접 주소로 연 화면의 한 줄(이슈 #20149) — 자리는 띠와 같이 서브탭 뒤다(위 인접 계약). 칸 문서는 셸이 한 번만 그린다.
    note_js, note_css, note = domain_note() if chrome and not slot and not stage else ("", "", "")
    # 잠시 보기 표지(이슈 #20179 판 4 작업 8) — 띠가 선 화면만 `<html>` 에 이름·낱말을 단다. 안 쓰는 화면은 글자 하나까지 종전과 같다
    peek_attrs = (peek_doc_attrs() if chrome else "") + relay_doc_attrs()   # 사외 길 표지(판 6 작업 2)는 꼴을 가리지 않는다
    # 데스크톱 칸 문서는 레일(고르개 `.dscope`)이 없어 지금 낱말을 `<html data-scope-now>` 로 든다 — 칸 사이 따라가기가 읽고 간다(판 6 작업 3)
    if slot:
        peek_attrs += f' data-scope-now="{esc(_scope.word_of(scope()) or _scope.ALL)}"'
    # 보기 설정 뿌리 값(이슈 #20317 판단 24) — 테마·글자 크기·남긴 시각. 머리 인라인(`view.boot_script`)이 그리기 전에 기기 값과 가린다
    vst = request_view()
    view_attrs = view.root_attrs(vst)
    html_tag = (f'<html lang="ko" class="mine"{peek_attrs}{view_attrs}>' if mine_mark
                else f'<html lang="ko"{peek_attrs}{view_attrs}>')
    # 머리 검색 단추의 단축키 안내 — `/` 는 툴팁 끝 글쇠 상자가 키 표(`keytable.ACTS`)에서 싣는다. 찾기 칸이 선 화면은 `/` 가 그 칸으로 가므로
    # 단추에 `data-nokey` 를 달아 상자에서 뺀다(결정 31). 글에는 Shift 두 번만 남는다(이슈 #20278 판단 30 — 단추 안 글쇠는 걷었다).
    # 머리 단추 하나에 두 이름(이슈 #20110 판단 1·3) — 누르면 화면 보내기 창이 열리고 화면 마킹은 그 창에서 고른다(`m` 은 한 번에 켠다).
    # 화면 마킹 토글은 감춘 채 남는다 — mark.js 가 그것으로 서고, 토큰도 거기서 읽는다. 패널 화면은 창을 안 실어 토글이 그대로 보인다.
    # 툴팁은 한 이름 「화면 보내기」다(이슈 #20278 판단 29) — 글쇠 `p` 는 툴팁 끝 상자가 키 표에서 싣고(`web/tip.js`), 화면 마킹 `m` 은 `?` 목록이 싣는다.
    send_tip = "화면 보내기"
    # 머리의 화면 보내기·화면 마킹·검색은 폰에서 걷는다(`data-pc`, 이슈 #20111 판 4 시안 결정 45·58) — 화면 보내기는 떠 있는 메뉴 「어디서나」,
    # 검색은 하단 줄 「검색」(내 메뉴를 안 고른 콘솔은 「어디서나」의 「검색」), 마킹을 끄는 일은 마킹 띠의 「끄기」다. DOM 은 남아 `p`·`m` 이 그대로
    # 누르고, 찍는 동안 도는 표시와 닫은 뒤 초점은 보이는 여는 단추로 간다(web/screensend.js `shown`).
    send_btn = (f'<button type="button" class="topsend tipdown" data-ss-open{"" if sendkey else " data-nokey"} data-pc aria-label="화면 보내기"{tip(send_tip)}>'
                f'{icon("screenshot_monitor")}</button>') if chrome and not private else ""
    mark_btn = "" if private else (
        f'<button type="button" class="topmark tipdown" aria-label="화면 마킹"'
        f' aria-pressed="false" data-pc{_token_attr()}{" hidden" if chrome else ""}{"" if markkey else " data-nokey"}'
        # 단축키 m(이슈 #1132)은 keys.js 가 실릴 때(단축키 켬)만 살아 있으니 그때만 적는다. `m` 이 제 것인 화면(`markkey`)은 뗀다.
        # 이름은 「화면 마킹 — 고칠 자리를 찍는다」(이슈 #2308 구현자 몫). 아이콘만 두고 글 이름표는 달지 않는다(#2280 판단 67).
        f'{tip("화면 마킹 — 고칠 자리를 찍는다" + (" (m)" if hotkeys_on() and markkey else ""))}>'
        f'{icon("ads_click")}</button>')
    # 따로 열기(이슈 #20297 설계 3.1) — 크롬 화면과 칸 문서의 머리, 화면 보내기 오른쪽. 링크라 스크립트가 없어도 이름 붙은 창(새 탭)으로 열리고,
    # `web/popout.js` 가 크기를 준 따로 창으로 띄운다(같은 이름 창이 있으면 다시 싣지 않고 앞으로만). 폰은 `data-pc` 로 걷는다. 단계 칸 문서
    # (머리를 껍데기가 그린다)·대화 면(자기 단추 `tk-win`)·설정에서 끈 콘솔에는 없다.
    rp = request_path()
    pop_btn = _popout_link(f' class="toppop tipdown" data-pc aria-label="따로 열기"{tip("따로 열기 — 이 화면만 따로 창으로 연다")}', icon("open_in_new")
                           ) if chrome and not stage else ""
    # 다시 붙이기(이슈 #20297 설계 3.3) — 따로 창(`chrome=0` 이고 조수 창이 아닌 문서)의 머리, 마킹 토글 앞. 최상위 창인지(알림 판 iframe 은
    # 아니다)와 폰인지는 서버가 모른다 — `hidden` 으로 그리고 `web/popout.js` 가 데스크톱 따로 창(최상위·폰 꼴 아님)에서만 보인다. 대화 면은 `.top`
    # 을 감추므로 자기 머리 줄 단추(`tk-dock`)다. `data-pc` 를 달지 않는다 — 달면 좁은 마우스 따로 창(560px)에서 폰 CSS 가 걷는다.
    dock_btn = (f'<button type="button" class="topdock tipdown" data-dock hidden aria-label="다시 붙이기"'
                f'{tip("다시 붙이기 — 이 화면을 본 창으로 돌려보내고 이 창을 닫는다")}>{icon("open_in_browser")}</button>'
                ) if not chrome and not secwin_on() and not iwin_on() and not (rp and _TALK_PATH_RE.fullmatch(rp)) else ""
    sw_keys = " (Shift 두 번)" if hotkeys_on() else ""
    # 조수 머리 단추(이슈 #20111 판 3) — 셸이 아닌 마우스 화면에서 화면 보내기 왼쪽. 폰은 `data-pc` 로 걷고 하단 줄 끝 단추가 대신한다.
    # 탭 셸의 칸(셸이 칸 줄 끝에 단추를 든다)과 패널(머리 손잡이가 마킹뿐)에는 없다. 칸 하나 꼴 셸(`single`)의 칸은 줄이 없어 머리가 든다.
    # 표지(점·수·펼침)는 web/secretary.js 가 칠한다.
    sec_top = top_sec_html() if chrome and (not slot or _DESK_WINDOW == "single") else ""
    team_boot = f'<script src="{addr(TEAM_BOOT_URL)}"></script>' if mine_mark and chrome else ""
    team_css = f'<link rel="stylesheet" href="{addr(TEAM_CSS_URL)}">' if mine_mark and chrome else ""
    team_js = f'<script src="{addr(TEAM_MENU_JS_URL)}"></script>' if mine_mark and chrome else ""
    # 표지 문서의 POST 가 이동 없이 제 본문으로 답한 문서(이슈 #20445) — 이슈 화면이 아니라 이슈 창 자산을 스스로 안 싣는다. 실어야 확인·거절
    # 화면에서도 j·k·Esc·← 가 듣는다(이슈 화면 본문이 이미 실었으면 더하지 않는다)
    iw_js = issuewin_tags() if getattr(_REQ, "iwin_post", False) and not chrome and ISSUEWIN_JS_URL not in body else ""
    return (slot_doc if slot else str)(
            f'<!doctype html>{html_tag}<meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,'
            f'viewport-fit=cover">{view.boot_script()}'
            f'{base_head()}<title>{esc(tab)}</title>{meta_refresh}'
            f'<link rel="manifest" href="{addr(manifest_url())}"{manifest_cred(config.request_is_relay())}>'
            f'<link rel="icon" href="{addr(icons()[0])}">'
            f'{view.theme_color(vst, (light, dark))}'
            f'{slot_js}{desk_boot}{stage_boot}{boot}{team_boot}{note_js}{feel_js}<link rel="stylesheet" href="{addr(shell_css_url())}">{team_css}{slot_link}{note_css}'
            # 빠른 액션 다이얼은 **토글 바로 뒤**에 둔다(#953) — DOM 순서가 곧 Tab 순서라, 본문·하단 탭
            # 뒤(문서 맨 끝)에 두면 Space 로 다이얼을 열어도 항목까지 Tab 을 문서 길이만큼 눌러야 했다
            # (실측 /issues 156회). 서랍을 머리 앞에 둔 #167 과 같은 처방이다. 화면 자리는 `position:fixed`
            # 와 z-index(스크림 46·다이얼 47)가 정하므로 옮겨도 안 바뀌고, 닫힌 항목은 `visibility:hidden`
            # 이라 Tab 에 안 낀다. `~` 계약도 그대로다 — `.fabscrim`·`.fab` 이 여전히 `#fabtog` 뒤 형제다.
            f'{body_tag}{toggles}{fab}'
            # 드로어를 **머리 앞**에 둔다(이슈 #167). 폰에선 자리가 어디든 같다 —
            # `position:fixed` 라 레이아웃에 안 끼고, 닫혀 있는 동안은 `visibility:hidden`
            # 이라 탭 순서에서도 빠진다. 갈리는 건 데스크탑이다: 1180px+ 에서 레일은
            # **상시 노출**이라, DOM 끝에 두면 화면 왼쪽 첫 칸에 보이는 내비 19개가 본문
            # 전체를 지나 맨 끝에서야 탭에 잡힌다(실측: Tab 80회 안에 도달조차 못 했다).
            # `~` 계약은 그대로다 — 토글 두 개가 여전히 앞에 있고, `body > .top + .chips`
            # (서브탭)도 인접이 안 깨진다.
            # 따로 창(`chrome=0`, 이슈 #20297)도 숨은 단축키 틀을 받는다 — `g`+글자가 그 창 안에서 옮겨 간다. 조수 창(`secwin=1`)은
            # 받지 않는다 — `upClaim`(web/keys.js)이 지금처럼 부모에 넘긴다. 이슈 창·따로 창 안 이슈 문서(`wdiw=1`, 이슈 #20445)도 받지 않는다
            f'{(slot_hotkeys(active) if slot else drawer(active)) if chrome else (slot_hotkeys(active) if not (secwin_on() or iwin_on()) else "")}'
            f'<div class="top"{top_attr}>'
            f'{stage_back}{topmenu}'
            # 보는 저장소 이름표는 머리 줄 글 뒤에 선다(이슈 #20179 판 4 작업 7) — 부제 앞이고, 폰 머리는 부제를 둘째 줄로 보내(`order`)
            # 이름표가 제목 옆에 남는다. 칸 하나 꼴 셸의 칸은 `topmenu` 와 같은 폭에서 든다(`desk.css`)
            f'<h1>{esc(title)}</h1>{head_tabs}{peek_tag() if chrome else ""}{sub}{"" if stage else head_bar}{scope_chip() if chrome and (not slot or _DESK_WINDOW == "single") else ""}{app_name_html() if chrome and not slot and not stage else ""}'
            # 검색은 어느 그룹에도 안 속한다(이슈 #68 1항) — 요건이 "어느 화면을 열지
            # 모를 때"라, 탭 하나로 가두면 정작 헤맬 때 못 찾는다. 그래서 머리에 상시로 둔다.
            # 화면 마킹 토글(이슈 #1120) — 검색 옆. 누르면 일어나는 일이 「이 화면의 자리를
            # 찍는다」라 상단 바에 둔다(패널 화면에도 상단 바는 선다 — FAB 는 없다).
            f'{dock_btn}{mark_btn}{sec_top}{send_btn}{"" if head_bar else pop_btn}'
            # 검색 창을 여는 단추(이슈 #1409 UX 결정 4) — 입력이 아니라 창을 연다. 모든 마우스 창에서 돋보기 하나(이슈 #20278 판단 30, 규칙 1-9),
            # 단추 안에는 글자도 글쇠도 없다. 스크립트가 없으면 링크대로 /search 다.
            f'<a class="topsearch tipdown" href="{base()}/search" data-swopen data-pc{" data-nokey" if findbox else ""} aria-label="검색"'
            f'{tip("검색 — 화면 안·파일·코드 이름·이슈·대화" + sw_keys)}>'
            f'{icon("search")}</a></div>'
            # 잠시 보기 띠(이슈 #20179 판 4 작업 8)는 머리 아래·본문 앞이다 — 서브탭 인접 계약 뒤(「저장소를 가리지 않는다」 줄은 #20485 4-1 로 걷었다)
            f'{sub_html}{note}{band}{peek_band() if chrome else ""}{head_bar if stage else ""}{body}{bottom_nav}'
            # 조수 단추(이슈 #20111 판 3)는 시트 껍데기 뒤 — 하단 탭 띠의 포커스 표시가 `nav:has(+.sheetscrim)` 인접에 기댄다
            f'{sheet}{sec_html() if chrome and not slot else ""}{app_name_html(True) if stage else ""}'
            # 모든 페이지에 싣는다 — 가드는 폼 있는 화면 전부의 연타 방어고,
            # 로더·토스트 정리는 해당 요소 없는 화면에선 no-op 이다.
            # 14개를 한 파일로 묶어 낸다(SHELL_JS_PARTS 가 그 순서의 SOT) —
            # 인라인일 때와 실행 순서·시점이 같다: 외부 스크립트도 `</body>`
            # 앞에 순서대로 서면 파서가 차례로 기다렸다 돌린다.
            f'<script src="{addr(SHELL_JS_URL)}"></script>'
            # 플러그인의 전 화면 스크립트(`PAGE_SCRIPT_URLS`, 판 G)는 셸 바로 뒤에 선다.
            f'{call_tag()}{page_js}{send_js}{pop_js}{sheet_js}{scope_js}{panel_js}{keys}{team_js}{iw_js}</body></html>')


def app_name_html(cell=False):
    """관제소 앱 안에서 관제소가 둘 이상일 때 머리 오른쪽에 서는 이름표(이슈 #20594 판 2) — 처음엔 `hidden` 이고 `web/appbridge.js` 가 `wdNative.many` 를 보고
    글(폰이 준 이름, 없으면 `data-app-host` 의 PC 이름)을 `textContent` 로 넣어 세운다. 누르는 것이 아니다(단추도 링크도 아니다). 맨 위 문서만 싣는다 —
    보통 화면 머리(`.top`)와 폰 단계 껍데기 머리(`#sg-head`). 데스크톱 칸 문서(`wdslot`)는 머리를 감추거나 셸이 그리므로 안 싣는다. 폰 단계 칸 문서는
    `cell=True` 로 몸 끝에 싣는다 — 첫 단계에 면 줄도 요약 줄도 없는 화면(결정·머지 큐·만든 순)이 제 쪽의 표지 줄(`data-app-name-room`) 오른쪽에 놓는다(web/appbridge.js)."""
    return (f'<span class="appname" data-app-name{" data-app-cell" if cell else ""} data-app-host="{esc(socket.gethostname())}" hidden></span>')


def scope_chip():
    """폰 머리 제목 옆의 보는 저장소 이름표와 「다른」 칩(이슈 #20179 판 4 작업 7, r2 판단 5·58·69·82·83) — 레일이 없는 폭(1180 밑)에서만 보인다.
    이름표는 이름만이고 읽는 이름이 「보는 저장소: X」다. 「다른」 칩은 감춘 채 서고 메뉴 숫자 스크립트가 다른 저장소의 손댈 것 수(와 문제·
    줄 정지면 빨간 `report_problem`·테)를 채워 연다. 둘 다 누르면 고르개 판(`data-scope-open`)이고, 세 화면 `acts` 의 「보는 저장소」 칸이
    이름표를 대신 누른다(`data-pact="scope"`)."""
    name = _scope.name(scope())
    # `data-all` — 「전체」를 보는 중. 이슈 화면의 탭 줄은 그동안 아이콘만 세운다(CSS, 이슈 #20762). `web/scope.js` `rename` 이 맞춘다
    return (f'<button type="button" class="topscope"{" data-all" if scope() is None else ""} data-scope-open data-pact="scope" aria-haspopup="dialog"'
            f' aria-label="보는 저장소: {esc(name)}">{icon("source")}<span class="tsn" data-scope-name>{esc(name)}</span>'
            f'{icon("expand_more")}</button>'
            '<button type="button" class="topother" data-scope-open aria-haspopup="dialog" hidden></button>')


# 세 화면(이슈·결정·머지 큐)의 「이 화면」 칸(이슈 #20179 판 4 작업 7, r2 판단 58) — 폰 이름표(`scope_chip`)를 대신 누른다
SCOPE_ACT = ("scope", "보는 저장소", "source", "scope")


# 단계 칸 문서 머리 표지(이슈 #20420 ③④) — 껍데기(`web/stage.js` `headOf`)가 읽는 `data-stage-<이름>` 의 이름들
STAGE_MARKS = ("more", "body")


def _stage_head_attrs(title, subtitle, active, stg, head):
    """단계 칸 문서 `<body>` 의 머리 글 셋(이슈 #20200 판 2) — 판 1 속성 뒤에 붙는 ` data-stage-title=… data-stage-sub=… data-faces=…`
    와 메뉴 판 `data-menu-ver`.
    부제는 글자만(마디 꾸밈을 벗긴 `textContent`) 다시 이스케이프한다. 면 줄은 `head` 가 주거나, 단계 1 화면의 서브탭 칩이다 — 단계 2
    이상의 서브탭은 뿌리의 형제라 면이 아니다."""
    h_title, h_sub, faces = head[:3] if head is not None else (None, None, None)
    marks = tuple(head[3]) if head is not None and len(head) > 3 else ()
    if not set(marks) <= set(STAGE_MARKS):
        raise ValueError(f"머리 표지는 {STAGE_MARKS} 가운데다 — {marks!r}")
    if h_title is None:
        h_title = title
    if h_sub is None:
        h_sub = html.unescape(re.sub(r"<[^>]+>", "", _subtitle_html(subtitle))) if subtitle else ""
    if faces is None:
        faces = subnav_items(active) if stg is not None and stg.level == 1 else ()
    rows = [[str(n), str(p), 1 if on else 0] for n, p, on in faces]
    # 메뉴 판(판단 41) — 껍데기 `data-menu-ver` 와 다르면 껍데기가 하단 탭만 갈아 끼운다(작업 7)
    return (f' data-stage-title="{esc(h_title)}" data-stage-sub="{esc(h_sub)}"'
            f' data-faces="{esc(json.dumps(rows, ensure_ascii=False, separators=(",", ":")))}" data-menu-ver="{menu_ver()}"'
            + _stage_parent_attr(stg) + "".join(f' data-stage-{m}="1"' for m in marks))


def _stage_parent_attr(stg):
    """주소로 바로 연 고객 화면의 뒤로 단추 이름 — 껍데기는 아래 칸을 아직 안 실어 그 이름을 모른다(web/stage.js `nameOf`). 다른 셋째 단계는
    아래 칸의 뿌리가 탭이거나 제 스크립트가 적는다(web/stageback.js `restage`)."""
    return (f' data-stage-parent="{esc(json.dumps([stg.parent, stg.parent_label], ensure_ascii=False))}"'
            if stg is not None and stg.kind == "customer" else "")


def _token_attr():
    t = _page_token()
    return f' data-token="{esc(t)}"' if t else ""


MARK_FLOAT_CSS = _web("mark_float.css")

# 문서 허브와 관제소 md 문서 화면(이슈 #1619) — `docs_page` 가 그 화면에만 인라인으로 싣는다(셸 CSS·번들에 섞지 않는다).
# 허브 거르기(`docs_hub.js`), 돌아가는 줄의 뒤로 가기와 닿은 절(`docs_back.js` — 안내서 html 창에도 싣는다). 주소는 화면이
# 그린 링크에서 읽어 경로 접두 글자가 없다 — `_web` 이다.
DOCS_CSS = _web("docs.css")
DOCS_HUB_JS = _web("docs_hub.js")
DOCS_BACK_JS = _web("docs_back.js")

# 할 일 한 화면(`/todos`, 이슈 #2145) — `todos.render_page` 가 그 화면에만 인라인으로 싣는다(셸 CSS 에 섞지 않는다 —
# 글자 14px/1.5·행 48px 은 이 화면 범위다). 손짓 스크립트(`TODOS_JS` — 띠 채우기·펼침·시트·10초 유예·밀기)는 밀기 엔진
# `SWIPE_JS` 뒤에 싣는다. 주소는 화면이 그린 폼·조각 뿌리에서 읽어 경로 접두 글자가 없다 — `_web` 이다.
TODOS_CSS = _web("todos.css")
TODOS_JS = _web("todos.js")

# 내 메뉴 고치기(`/settings/menu`, 이슈 #1647 설계 6.6) — `mymenu_page.render_page` 가 그 화면에만 인라인으로 싣는다(셸 CSS 에
# 섞지 않는다 — 행 40·48, 손잡이·단추 32·44 는 이 화면 범위다). 스타일이라 주소 글자가 없다 — `_web` 이다.
MYMENU_CSS = _web("mymenu.css")
# 그 화면의 스크립트(초안·끌기·행 메뉴·넣기와 빼기 초점·저장·되돌리기·세는 중 다시 부르기) — `ROWMENU_JS` 뒤에 싣는다(행 메뉴의
# 끝 칸 disabled 는 rowmenu.js 가 부르는 `window._reorder.sync` 고리로 잰다). 주소는 화면이 그린 폼·뿌리에서 읽어 `_web` 이다.
MYMENU_JS = _web("mymenu.js")

# 이슈 대화 면(`/issues/<id>/talk`, 이슈 #2245) — 흐름 줄 꼴(내 글 말풍선·세션 글·이력 한 줄·이음매·묶음·도구 카드)과 화면
# 배치. `talkview` 페이지가 그 화면에만 인라인으로 싣는다(셸 CSS 에 섞지 않는다). 스타일이라 주소 글자가 없다 — `_web` 이다.
TALK_CSS = _web("talk.css")
# 대시보드(`/dashboard`, 이슈 #2386) — `dashboard_page.render_page` 가 그 화면에만 인라인으로 싣는다(셸 CSS 에 섞지 않는다 —
# 표 칸 폭·차트 파생 토큰 넷·고른 행 바탕 10% 는 이 화면 범위다). 스타일이라 주소 글자가 없다 — `_web` 이다.
DASHBOARD_CSS = _web("dashboard.css")
# 토큰 사용량(`/usage`, 이슈 #20436) — `usage_page.render_page` 가 그 화면에만 인라인으로 싣는다(셸 CSS 에 섞지 않는다 — 줄 칸 폭과
# 막대 무늬는 이 화면 범위다). 스타일이라 주소 글자가 없다 — `_web` 이다.
USAGE_CSS = _web("usage.css")
# 처리량 판(이슈 #20511 판 2) — 사용량 화면·셸 시트·Claude 계정 화면 줄이 함께 싣는다(`usage.css` 없이도 서는 뿌리 `.us.us-pk`).
PACE_CSS = _web("pace.css")
# 처리량 판 스크립트(이슈 #20511 판 2) — 셸 시트로 판을 열고 화면을 옮기지 않고 고른다, 키 t·길게 누르기. 주소는 폼에서 읽어 `_web` 이다.
PACE_JS = _web("pace.js")
# 고객 하나의 화면(`/customers/<번호>`, 이슈 #20796) — `customer_page.page` 가 그 화면에만 인라인으로 싣는다. 주소는 뿌리 `#cu` 의
# `data-cu-url` 에서 읽어 둘 다 `_web` 이다.
CUSTOMER_CSS = _web("customer.css")
CUSTOMER_JS = _web("customer.js")
# 고객을 고르는 판의 몸통 — 고객 화면과 「고객 고치기」가 선 화면(`customer_doors.assets`)이 함께 싣는다. `CUPICK_JS` 는 뒤쪽 화면에만 선다.
CUPAN_CSS = _web("cupan.css")
CUPAN_JS = _web("cupan.js")
CUPICK_JS = _web("cupick.js")
# 고객 이름 폼(`customer_page.name_form`)의 꼴과 칩 — 고객 화면과 google 플러그인의 `/assist/meet` 이 제 것보다 먼저 싣는다. 주소가 없어 둘 다 `_web` 이다.
NAMEFORM_CSS = _web("nameform.css")
NAMEFORM_JS = _web("nameform.js")
# 저장소(`/repos`, 이슈 #20028) — `repos_page.render_page` 가 그 화면에만 인라인으로 싣는다(셸 CSS 에 섞지 않는다 — 표 칸 폭과
# 432px 판은 이 화면 범위다). 스크립트는 `ROWPANEL_JS` 뒤에 서고, 주소는 화면이 그린 폼에서 읽어 둘 다 `_web` 이다.
REPOS_CSS = _web("repos.css")
REPOS_JS = _web("repos.js")
# 규칙(`/rules`, 이슈 #20293) — `rules_page.render_page` 가 그 화면에만 인라인으로 싣는다(셸 CSS 에 섞지 않는다 — 줄 48·머리 32 와
# 폰·데스크톱 꼬리 차례는 이 화면 범위다). 스타일이라 주소 글자가 없다 — `_web` 이다.
RULES_CSS = _web("rules.css")
# 그 화면의 스크립트(도구 줄 거르기 칸 붙이기·맞는 줄의 묶음 열기·폰 「파일 거르기」) — `FILTERBOX_JS` 뒤에 선다. 주소를 안 읽어 `_web` 이다.
RULES_JS = _web("rules.js")
# 업데이트(`/update`, 이슈 #20310) — `update_page.render_page` 가 그 화면에만 인라인으로 싣는다(셸 CSS 에 섞지 않는다 — 기록 표 칸 폭과
# 40/48 줄은 이 화면 범위다). 스크립트는 밀기 엔진(`SWIPE_JS`)·거르기 칸(`FILTERBOX_JS`) 뒤에 서고, 주소는 화면이 그린 폼에서 읽어 둘 다 `_web` 이다.
UPDATE_CSS = _web("update.css")
UPDATE_JS = _web("update.js")
# 「보내기 전」 묶음의 꼴(이슈 #20289 → #20525 판 2) — 이슈 화면 세 보기(「내 요청」 칩의 묶음)가 싣는다.
UNSENT_CSS = _web("unsent.css")
SECRET_CSS = _web("secret.css")          # 비밀값 넣기(이슈 #20726, `secret_page.render`) — 그 화면만 인라인
SECRET_JS = _web("secret.js")
PROOF_ASK_CSS = _web("proof_ask.css")    # 확인자 띄우기(이슈 #20731, `proof_page.render`) — 그 화면만 인라인, SECRET_CSS 뒤에
# 대화(`/talk`, 이슈 #20544) — `plainpage.render_page` 가 그 화면에만 인라인으로 싣는다(셸 CSS 에 섞지 않는다 — 두 칸 폭과 48px 행은 이
# 화면 범위다). 주소는 화면 뿌리 `#pc` 의 `data-*`(접두가 붙은 채)에서 읽어 둘 다 `_web` 이다.
PLAINCHAT_CSS = _web("plainchat.css")
PLAINCHAT_JS = _web("plainchat.js")
# 대화 한 건에 하는 일(이름·보관·고정·읽음) — 목록 화면(`PLAINCHAT_JS` 앞)과 일반 대화의 대화 면(`TALKBODY_JS` 뒤)이 같이 싣는다. 주소는
# `data-pc-url` 에서 읽어 둘 다 `_web` 이다.
PLAINOPS_CSS = _web("plainops.css")
PLAINOPS_JS = _web("plainops.js")
PLAINROW_JS = _web("plainrow.js")      # 목록 행의 메뉴·밀기·키 — 목록 화면만, `PLAINCHAT_JS` 뒤
# 모델과 effort 짝 맞추기(이슈 #20644) — 쓰는 화면만 `modelpick_tags` 로 싣고, 그 표를 읽는 스크립트보다 앞에 선다.
MODELPICK_JS = _web("modelpick.js")


def modelpick_tags(data):
    """모델 표(`driver.pick_data`)와 짝 맞추기 스크립트. 한 화면에 한 번만 붙인다(`id` 가 하나다)."""
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return f'<script type="application/json" id="wd-models">{blob}</script><script>{MODELPICK_JS}</script>'


# 배치(`/batch`)와 설정(`/settings`, 이슈 #2310 판 2) — `batch.render_page`·`settings_page.render_page` 가 그 화면에만 인라인으로
# 싣는다. 주소는 화면이 그린 폼에서 읽어 넷 다 `_web` 이고, `BATCH_JS` 는 유예와 시트를 내는 `SWIPE_JS` 뒤에 선다.
BATCH_CSS = _web("batch.css")
BATCH_JS = _web("batch.js")
# 배치 화면 팀 서버 갈래(이슈 #20223 판 3) — 지난 실행 받기·팀 스위치 확인·스케줄 편집 고르기. 주소는 화면이 그린 칸에서 읽어 `_web`.
BATCHTEAM_JS = _web("batchteam.js")
SETTINGS_CSS = _web("settings.css")
SETTINGS_JS = _web("settings.js")
SETTINGSFIND_JS = _web("settingsfind.js")      # 설정 화면 필터 엔진(이슈 #20485 6-1) — 공용 칸·메뉴·착지 뒤, `SETTINGS_JS` 앞
SETROW_JS = _web("setrow.js")            # 설정 칸 줄 갈아 끼우기·폰 길게 누르기(이슈 #20509) — 모든 관제소, `ROWMENU_JS` 뒤·`TEAMSET_JS` 앞
TEAMSET_JS = _web("teamset.js")          # 설정 화면 칸의 팀 줄·거는 판의 자료·보내기(이슈 #20575) — 팀에 이어진 콘솔만, `SETTINGS_JS`·`ROWMENU_JS` 뒤
# 거는 판(이슈 #20622 에서 `TEAMSET_JS` 를 갈랐다) — 설정 화면(`TEAMSET_JS` 앞)과 내 메뉴 고치기(`MYMENU_JS` 뒤, `TEAMNAMES_JS` 앞)의 팀 관리자 화면만
TEAMPANEL_CSS = _web("teampanel.css")
TEAMPANEL_JS = _web("teampanel.js")
TEAMNAMES_JS = _web("teamnames.js")      # 메뉴·묶음 이름을 팀에 걸고 푼다(이슈 #20622) — 내 메뉴 고치기의 팀 관리자 화면만. 주소는 `WD_BASE` 에서 읽는다
FACTORY_JS = _web("factory.js")          # 공장값 따르기·담기·올리기(이슈 #20509) — 모든 관제소, `SETROW_JS`(있으면 `TEAMSET_JS`) 뒤
FACTORY_CSS = _web("factory.css")
DESKSET_JS = _web("deskset.js")          # 「데스크톱 창」 카드(이슈 #20433) — 카드 바로 뒤에 인라인
# 설정 화면 머지 큐 카드(이슈 #20168) — 폰 시트·Esc 닫기·폰 선언 접기·`#merge-<키>` 초점. `SWIPE_JS`·`BATCH_JS` 뒤에 선다. 주소를 안 읽어 `_web`.
MERGESET_JS = _web("mergeset.js")
# 저장소 고르기(이슈 #20028 판 2) — `repo_pick` 이 그린 목록·띄우기 줄·폼을 쓰는 화면만 인라인으로 싣는다. 스크립트는 알림을 내는
# 밀기 엔진(`SWIPE_JS`) 뒤에 서고 주소는 폼에서 읽어 둘 다 `_web` 이다.
REPOPICK_CSS = _web("repopick.css")
# 새 이슈 판의 저장소 접이(이슈 #20179 판 2)는 이슈 목록 세 보기에 늘 서므로 인라인 대신 내용주소 자산으로 잇는다(한 번 받아 캐시).
REPOPICK_CSS_URL = _register_asset("repopick", "css", "text/css; charset=utf-8", REPOPICK_CSS)
REPOPICK_JS = _web("repopick.js")
# 「안 정함」 정리 칸의 고르는 판(이슈 #20179 판 5 작업 3) — 이슈 목록 두 보기(차례별·만든 순)가 `REPOPICK_JS`(저장·알림 길을 `wdParts` 로 내놓는다)
# 뒤에 인라인으로 싣는다. 알림 엔진(`SWIPE_JS`)·폰 시트(`esqSheet`)는 부를 때 읽는다. 주소는 행 링크와 판 조각 폼에서 읽어 `_web` 이다.
REPOPANEL_JS = _web("repopanel.js")
# 이슈 상세 머리(이슈 #2309) — 꼬리 줄·표지 줄·⋯ 뜬 칸과 폰의 설정 시트. `issues.render_issue_detail` 이 그 화면에만 인라인으로 싣는다. 머리 격자는
# 셸 `.id-hrow` 다. 스크립트는 저장소 고르기(`REPOPICK_JS`)의 `wdParts` 로 다시 그리므로 그 뒤에 서고, 주소는 폼에서 읽어 둘 다 `_web` 이다.
IDHEAD_CSS = _web("idhead.css")
# 이슈 상세 정보 면의 배치와 칸(이슈 #20621 판 3) — 내용 폭으로 고르는 세 칸·두 칸·한 칸. 이슈 상세에만 `IDHEAD_CSS` 뒤에 인라인으로 싣는다.
IDINFO_CSS = _web("idinfo.css")
# 꼬리 줄의 값 단추와 고르는 판의 꼴(이슈 #20621 판 2, `issue_vals`) — 이슈 상세에만 인라인으로 싣는다.
IDVALS_CSS = _web("idvals.css")
# 요청 카드(이슈 #20494 판 2 Task 6, `askcard.py`) — 팀원 요청 이슈의 화면과 그 폼의 거절 화면에만 인라인으로 싣는다.
ASKCARD_CSS = _web("askcard.css")
IDHEAD_JS = _web("idhead.js")
# 꼬리 줄에서 값 바꾸기(이슈 #20621 판 2) — 고르는 판·저장·되돌리기·못 바꾼 까닭. `REPOPICK_JS`(`wdParts`) 뒤에 인라인으로 서고 주소는 판에서 읽어 `_web` 이다.
IDVALS_JS = _web("idvals.js")
# 이슈 상세의 떠 있는 메뉴 「이 화면」 칸(이슈 #20111 판 4 결정 47) — 지금 할 일 칸이 머리 줄을 따라가고, 칸으로 누른 고정은 그 자리에서
# 보내 아래 알림 줄에 되돌리기를 세운다. 그 화면에만 인라인으로 싣고 주소는 폼에서 읽어 `_web` 이다.
IDACTS_JS = _web("idacts.js")
# 이 일 지켜보기(이슈 #20791) — 머리 단추와 더 보기 줄의 누름, 켜짐 줄 다시 묻기, 못 켜는 까닭의 창. 대화 면 ⋮ 메뉴(web/talkmenu.js)가 창을 함께 쓴다
LIVEWATCH_JS = _web("livewatch.js")
# 기술지원 시작(`/field`, 이슈 #20028 판 2) — `fieldstart.render_page` 가 그 화면에만 싣는다. 스크립트는 쪽이 실은 JSON(`data-fd-data`)만
# 읽고 주소를 만들지 않아 둘 다 `_web` 이다. CSS 는 조수 시작(`secretary.render_page`)도 싣는다.
FIELD_CSS = _web("field.css")
FIELD_JS = _web("field.js")
# 인박스 「띄우기」의 저장소 고르기(이슈 #20028 판 2) — `inbox.render_detail` 이 그 화면에만 싣는다. 주소를 만들지 않아 `_web` 이다.
INBOX_JS = _web("inbox.js")
# 현황(`/infra`, 이슈 #20163) — 탭 줄·점검 탭 꼴(`INFRA_CSS`)과 성능 탭 그리기(`PERF_CSS`·`PERF_JS`). `perf_view.render_page` 가
# 그 화면에만 인라인으로 싣는다(셸 CSS 에 섞지 않는다). JS 는 쪽이 실은 `data-src` 에서 주소를 읽어 셋 다 `_web` 이다.
INFRA_CSS = _web("infra.css")
PERF_CSS = _web("perf.css")
PERF_JS = _web("perf.js")
# 이슈 스카이라인(`/skyline`, 이슈 #20328 판 2) — 늘 어두운 지도 꼴(`SKYLINE_CSS`)과 그리기(`SKYLINE_JS`). `skyline_page.render_page` 가
# 그 화면에만 인라인으로 싣는다(셸 CSS 에 섞지 않는다). JS 는 쪽 뿌리의 `data-cfg` 에서 주소를 읽어 둘 다 `_web` 이다.
SKYLINE_CSS = _web("skyline.css")
SKYLINE_JS = _web("skyline.js")
# 현황 PC 탭(`/infra/pc`, 이슈 #20228 판 2) — 카드·한눈 줄·빼 두기 메뉴 꼴(`PCS_CSS`)과 `o`·메뉴 `1~4`·한눈 줄 포커스(`PCS_JS`).
# `pc_view.render_page` 가 그 화면에만 인라인으로 싣는다. 주소를 짓지 않아(폼 주소는 서버가 그린다) 둘 다 `_web` 이다.
PCS_CSS = _web("pcs.css")
PCS_JS = _web("pcs.js")
# 설정 화면 「PC」 카드(이슈 #20228 판 2 작업 9) — 등록 표·목록·고치기 판 꼴. `settings_page.render_page` 가 `PCS_CSS`(단추·빼 두기 메뉴·상태) 뒤에 싣는다.
PCSET_CSS = _web("pcset.css")
# 끊긴 PC 의 상자와 줄(이슈 #20676 판 7) — `pclost_view.assets` 가 끊긴 PC 가 있는 화면에만 싣는다. 폼의 주소는 서버가 그려 둘 다 `_web` 이다.
PCMOVE_CSS = _web("pcmove.css")
PCMOVE_JS = _web("pcmove.js")
# 설정 화면 「내 링크」·「켤 때 빠진 것」 카드(이슈 #20434 판 1) — 꼴(`MYLINKS_CSS`)과 보내기·카드 갈아 끼우기(`MYLINKS_JS`).
# `settings_page.render_page` 가 그 화면에만 싣는다. 주소는 카드가 들고 있어(`data-post`) 둘 다 `_web` 이다.
MYLINKS_CSS = _web("mylinks.css")
MYLINKS_JS = _web("mylinks.js")
# 설정 화면 「폰 앱」 카드의 「폰 잇기」(이슈 #20594 판 2) — 펼치면 `POST /api/app/qr` 로 그림·코드를 받고 60초마다 바꾼다. `settings_page.render_page` 가 그 화면에만 싣는다
APPQR_JS = _web("appqr.js")
APPTEST_JS = _web("apptest.js")
# 설정 화면 「등록한 기기」 카드(이슈 #20757) — 꼴과 「코드 받기」. `settings_page.render_page` 가 문이 설 수 있는 관제소에만 싣는다
TERMSET_CSS = _web("termset.css")          # 설정 「PC 에 붙기」 카드(이슈 #20898)
TERMSET_JS = _web("termset.js")
DOORCARD_CSS = _web("doorcard.css")
DOORCARD_JS = _web("doorcard.js")
# 머지 큐(`/merge`, 이슈 #2413) — `merge_queue.render_page` 가 그 화면에만 인라인으로 싣는다(셸 CSS 에 섞지 않는다 —
# 14px 경계 `.mq` 와 행·줄·절 꼴은 이 화면 범위다). 스타일이라 주소 글자가 없다 — `_web` 이다.
MQ_CSS = _web("mq.css")
LINE_CSS = _web("line.css")             # 머지 큐 맨 위 「무거운 시험 줄」(이슈 #2669) — `MQ_CSS` 다음에 인라인
LINE_JS = _web("line.js")               # 그 블록의 누름·폰 시트·키·새로 받은 뒤 되살리기 — `MERGE_BAND_JS` 뒤, `MQ_JS` 앞 인라인
AUTOREPAIR_CSS = _web("autorepair.css")     # 산 세션 표지·자동 수리 이슈 줄(이슈 #20277) — `autorepair.CSS` 로 배치·설정·머지 큐 화면이 인라인
# 머지 큐 행 펼침과 주소 조각(이슈 #2413 판 1) — 펼친 행을 `#mq<id>`·`#lane-<키>` 로 남기고 로드·hashchange 때 다시 연다.
# `merge_queue.render_page` 끝 인라인. 주소를 짓지 않아 `_web` 이다.
MQ_JS = _web("mq.js")
# 정보 면(`/issues/<id>`)의 대화 탭 상태 30초 받기 — 머리 면 전환(`nav.faces[data-state]`)의 탭 상태 칸을 바꾼다. 이슈 상세가
# 끝에 인라인으로 싣는다. 주소는 그 `data-state` 에서 읽어 `_web` 이다.
FACETAB_JS = _web("facetab.js")
# 대화 면 글자 크기·보기 설정 손잡이(이슈 #2245 판 2, 이슈 #20317 작업 6) — 머리 단추·좁은 창 뜬 칸·흐름 위 Ctrl+휠·두 손가락이
# 관제소 전체 보기 값(`wdView`, `VIEW_JS`)을 바꾼다. `talkview` 페이지가 `SESSIONCHAT_JS` 뒤에 인라인으로 싣는다. 주소를 짓지 않아 `_web` 이다.
TALKZOOM_JS = _web("talkzoom.js")
# 대화 ⋮ 메뉴·모델 시트·보기 설정 시트·알림 줄(이슈 #20061) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkMenu`, 5절 상태표·시트 글·알림
# 글), 뒤는 화면에 붙이기. `talkview` 페이지가 `SESSIONCHAT_JS` 뒤에 인라인으로 싣는다. 주소는 서버가 data 로 박아 `_web` 이다.
TALKMENU_JS = _web("talkmenu.js")
# 뜬 채 모델을 못 바꾸는 구동기의 대화(이슈 #20632) — 모델 줄·시트를 막는다. 구동기 플러그인을 실은 관제소의 `talkview` 페이지만
# `TALKMENU_JS` 뒤에 인라인으로 싣는다. 주소를 짓지 않아 `_web` 이다.
TALKDRIVER_JS = _web("talkdriver.js")
# 대화 면 본문 팝업과 머리 ⋮(이슈 #20420 ③④) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkBody.mode` — 셸 시트·`<dialog>` 가르기),
# 뒤는 제목 누름 → 「이 대화를 시작한 이유」 팝업과 칸 창 API(`window.wdTalkBody`·`window.wdTalkMore` — 폰 단계 껍데기 머리가 부른다).
# `talkview` 페이지가 `TALKMENU_JS` 뒤에 인라인으로 싣는다. 주소를 짓지 않아 `_web` 이다.
TALKBODY_JS = _web("talkbody.js")
# 새 세션으로 넘어가기(이슈 #20300) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkRelay` — 확인 칸 HTML·그새 바뀜 줄·응답 갈래·
# 줄 덧글·글 칸 안내), 뒤는 확인 칸 여닫기·미리 보기·넘기기 POST·쓴 글 돌려놓기·강제 이음매 인계문. `talkview` 페이지가 `TALKMENU_JS`
# 뒤, `TALKSCHED_JS` 앞에 인라인으로 싣는다. 주소는 뿌리 `data-flow` 에서 지어 `_web` 이다.
TALKRELAY_JS = _web("talkrelay.js")
# 대화 면 「내 글」 오가기(이슈 #20071) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkMine` — 합치기·차례·걸음·위치·회차 묶음·
# 가리킴 CSS), 뒤는 오가기 줄·가리킴 `<style id="tk-minept">`·넓은 창 단추를 화면에 붙이기. `talkview` 페이지가 `TALKMENU_JS` 뒤에
# 인라인으로 싣는다. 주소는 뿌리 `data-flow` 끝 `/flow` 를 `/mine` 으로 바꿔 지어 `_web` 이다.
TALKMINE_JS = _web("talkmine.js")
# 대화 흐름 끝의 내 글과 답(이슈 #20883) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkPair` — 세울지, 답 자리에서 열지, 가는 자리), 뒤는 카드 세우기·
# 펴기·본 것 적기·`v`. `talkview` 페이지가 `TALKMINE_JS` 뒤에 인라인으로 싣는다. 주소는 뿌리 `data-flow` 끝 `/flow` 를 `/pair-seen` 으로 바꿔 지어 `_web` 이다.
TALKPAIR_JS = _web("talkpair.js")
# 대화 면 「이 대화에서 찾기」(이슈 #20301) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkFind` — 범위 칩·회차 묶음·발췌·노란 줄·판 꼴),
# 뒤는 찾기 판(폰 시트·붙는 칸·뜬 판)·찾은 곳 오가기 줄(`WDTalkMine.seeker` 를 쓴다)·낱말 칠. `talkview` 페이지가 `TALKMINE_JS` 뒤에
# 인라인으로 싣는다. 주소는 뿌리 `data-flow` 끝 `/flow` 를 `/find` 로 바꿔 지어 `_web` 이다.
TALKFIND_JS = _web("talkfind.js")
# 대화 면 ＋ 서랍 순서 바꾸기(이슈 #20071 Task 6) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkDrawer` — move·stepMove·toSaved), 뒤는
# 모드(「순서 바꾸기」 칸·길게 누르기로 들어가 끌기·고르기·‹ ›·글쇠, 옮길 때마다 저장, 기본 순서로·되돌리기). `talkview` 페이지가
# `TALKMINE_JS` 뒤에 인라인으로 싣는다. 저장 주소는 서버가 서랍 그릇 `data-save` 에 박아 `_web` 이다.
TALKDRAWER_JS = _web("talkdrawer.js")
# 대화 면을 보는 동안 폰 화면이 저절로 꺼지지 않게 잡기(이슈 #20125) — ＋ 서랍 「화면 켜 두기」 칸과 기기 기억 `talk:wake`. `talkview`
# 페이지가 `TALKDRAWER_JS` 뒤에 인라인으로 싣는다. 주소를 짓지 않아 `_web` 이다.
TALKWAKE_JS = _web("talkwake.js")
# 대화 집중 보기(이슈 #20741) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkFocus` — 아래 줄의 글, 바뀐 뒤의 자리), 뒤는 들고 나기·아래 줄·뒤로·키.
# `talkview` 페이지가 `TALKWAKE_JS` 뒤에 인라인으로 싣는다(조수 창 빼고). 주소를 짓지 않아 `_web` 이다.
TALKFOCUS_JS = _web("talkfocus.js")
# 보내기 전 글(예약 발송·임시저장, 이슈 #20289 판 2) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkSched` — 프리셋 시각·시각 고르개
# 범위·메뉴 줄 가르기), 뒤는 보내기 전 말풍선 손잡이·접힘·지우기 되돌리기·고치기·`#m-<mid>` 도착·이슈 목록 「보내기 전」 묶음.
# `talkview` 페이지는 `TALKWAKE_JS` 뒤에 인라인으로, 이슈 화면 세 보기도 싣는다. 주소는 `window.WD_BASE` 로 지어 `_web` 이다.
TALKSCHED_JS = _web("talksched.js")
# 음성 메시지 녹음과 올리기(이슈 #20347) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkRec` — 시간·소리 막대·늦어짐·오류 글·기기 보관
# 규칙), 뒤는 녹음 줄·기기 보관(IndexedDB)·올리기·받아쓰는 말풍선 조작·고치기 가져오기·키. `talkview` 페이지가 `TALKSCHED_JS` 뒤에
# 받아쓰기를 쓸 수 있을 때만 인라인으로 싣는다. 주소는 `window.WD_BASE` 로 지어 `_web` 이다.
TALKREC_JS = _web("talkrec.js")
# 음성 대화(이슈 #20349) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkVoice`), 뒤는 고리·들려주기·모드 줄·키. `TALKREC_JS` 뒤에
# 같은 조건으로 싣는다.
TALKVOICE_JS = _web("talkvoice.js")
# 통화(이슈 #20871) — 대화 면의 통화 줄과 지난 통화 펴기. 통화를 쥔 것은 맨 위 문서의 `CALL_JS` 다
TALKCALL_JS = _web("talkcall.js")
CALL_CSS = _web("call.css")
TALKSCHED_CSS = _web("talksched.css")      # 「보내는 때」 메뉴 줄 꼴 — 대화 면과 이슈 화면 세 보기가 함께 싣는다
# 대화 면 그림 덮개·제자리 재생(이슈 #2245 판 3) — 흐름 그림 칸(`.tm-shot[data-shot]`)을 누르면 `document.body` 의 `<dialog>` 덮개로
# 크게 보고(넘기기·키우기·닫기), 영상·음성 [재생] 은 그 자리에서. `talkview` 페이지가 `TALKZOOM_JS` 뒤에 인라인으로 싣는다.
# 주소는 서버가 `data-shot`·`src` 에 박아 짓지 않아 `_web` 이다.
TALKMEDIA_JS = _web("talkmedia.js")
# 저녁 한 장(이슈 #20794) — 「세션이 정한 것」의 판·뒤집기 유예·본 것. `decisions.render_page` 가 그 보기에만 인라인으로 싣는다. 주소는 서버가
# `data-flip`·`data-seen` 에 박아 `_web` 이다.
SETTLED_CSS = _web("settled.css")
SETTLED_JS = _web("settled.js")
# 대화 면 결정 카드(이슈 #2403 판 1 Task 2) — 바닥 칸 `.sc-decslot` 의 카드(`decision_panel.talk_card`)를 펴고 접고 넘기고, 보기·갈래·
# 글·파일 답을 보낸다(그림 없는 답은 10초 되돌리기, 그림 답은 XHR multipart). `talkview` 페이지가 `TALKMEDIA_JS` 뒤에 인라인으로
# 싣는다. 주소는 카드의 `data-src`·`window.WD_BASE` 에서 읽어 `_web` 이다.
DECCARD_JS = _web("deccard.js")


def mark_float(nonce=None):
    """셸 밖 별도 창(리포트 열람·/docs 문서)의 화면 마킹 묶음(이슈 #1132) — 스타일·토글·비밀값 알림·mark.js 를
    한 덩이 HTML 로 낸다. 호출처가 `<body>` 안에 붙인다.

    토글이 스크립트 **앞**에 서야 한다 — mark.js 는 실리자마자 `.topmark` 를 찾고, 없으면 그대로
    물러난다. 아이콘은 인라인 SVG(`MARK_ICON_SVG`) — 그 창들은 아이콘 폰트를 안 싣는다.
    `nonce` 는 리포트 열람용이다: 리포트 CSP 는 nonce 가 맞는 스크립트만 돌리고(본문 스크립트는
    계속 막힌다), 문서 창은 CSP 가 inline 을 허용해 nonce 없이 부른다. 단축키 m 은 단축키 켬일 때만
    `data-mkey` 로 알린다 — 그 창엔 keys.js 가 없어 mark.js 가 직접 받는다."""
    hk = ' data-mkey="m"' if hotkeys_on() else ""
    title = "화면 마킹 (m)" if hk else "화면 마킹"
    na = f' nonce="{esc(nonce)}"' if nonce else ""
    # <style> 엔 nonce 를 안 단다 — 리포트 CSP 의 style-src 는 'unsafe-inline' 이고, 거기 nonce 가 끼면
    # 'unsafe-inline' 이 무시돼 리포트 본문의 인라인 스타일이 다 죽는다. nonce 는 script-src 몫이다.
    bp = config.base_path()
    wb = f"window.WD_BASE={json.dumps(bp)};" if bp else ""
    return (f'<style>{MARK_FLOAT_CSS}</style>'
            f'<button type="button" class="topmark markfloat" aria-label="화면 마킹"'
            f' aria-pressed="false" title="{title}"{_token_attr()}{hk}>{MARK_ICON_SVG}</button>'
            f'<script{na}>{wb}{SECRETGATE_FLOAT_JS}\n;\n{MARK_STORE_JS}\n;\n{MARK_JS}\n;\n{MARK_KEEPER_PART}</script>')


def _shadow_css(sel, body):
    """셸이 없는 별도 창의 섀도 뿌리에 넣을 꾸밈 — 셸 토큰(밝음·어두움)에서 `body` 가 쓰는 것만 뽑아 `sel` 에 두고 뒤에 `body` 를 붙인다. 값을
    옮겨 적지 않아 셸 토큰을 고치면 따라온다. 밝기는 스크립트가 `data-scheme` 으로 단다(마킹 단추와 같은 규칙)."""
    css = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)

    def decls(head):
        return dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+)", css.split(head, 1)[1].split("}", 1)[0]))
    light, dark = decls(":root{"), decls(":root[data-scheme=dark]{")
    need, seen = re.findall(r"var\((--[\w-]+)", body), set()
    while need:                                      # 토큰이 부르는 토큰까지(`--sel-bg` 가 `--accent` 를 섞는다)
        k = need.pop()
        if k not in seen and k in light:
            seen.add(k)
            need += re.findall(r"var\((--[\w-]+)", light[k] + dark.get(k, ""))

    def block(at, d, first):
        return at + "{" + first + "".join(f";{k}:{d[k].strip()}" for k in light if k in seen and k in d) + "}"
    return "\n".join((block(sel, light, "color-scheme:light;--uz:1"), block(sel + "[data-scheme=dark]", dark, "color-scheme:dark"), body))


HERE_SHADOW_CSS = _shadow_css(".hr", HERASK_CSS + "\n" + HERASK_FLOAT_CSS)
# 별도 창의 비밀값 알림(이슈 #20765) — 마킹과 여기서 묻기가 막혀도 셸과 같은 알림에서 고른다. `mark_float` 의 스크립트 맨 앞에 서야 뒤따르는
# 스크립트의 `fetch` 를 감싼다. 꾸밈은 섀도 뿌리에 들고, 셸이 주던 글꼴과 `.btn` 바탕을 앞에 둔다
SECRETGATE_FLOAT_CSS = _web("secretgate_float.css")
SECRETGATE_FLOAT_JS = ("window.wdSecretCss=" + json.dumps(_shadow_css(".sg", SECRETGATE_FLOAT_CSS + "\n" + SECRETGATE_CSS), ensure_ascii=False).replace("</", "<\\/")
                       + ";\n" + SECRETGATE_JS)
# 리포트 문서 쪽에 두는 꾸밈 넷. 붙일 자리는 상자를 안 만들고 리포트의 꾸밈을 하나도 안 물려받는다. 마킹하는 동안은 비키고, 판이 선 동안은
# 마킹 단추가 비킨다. 읽던 말 표시는 글이 든 문서에 있어야 칠해진다 — 리포트는 밝기가 제각각이라(밝음만 있는 것도 있다) 비치는 색 하나다.
_HERE_DOC_CSS = ("#wd-here-host{all:initial!important;display:contents!important}"
                 "html.marking #wd-here-host{visibility:hidden!important}"
                 "html.here-on :is(.markfloat,.markpill,.markchip,.km-note.pill){display:none!important}"
                 "::highlight(wd-ask){background-color:rgba(76,154,255,.32)}")


def ask_float(nonce, where=""):
    """결과 리포트 열람 창의 여기서 묻기(이슈 #20628) — 붙일 자리 하나와 스크립트 하나. `mark_float` 바로 뒤에 붙인다.

    토큰을 싣지 않는다 — 스크립트가 앞에 선 마킹 단추의 `data-token` 을 읽는다. 리포트 본문은 모델이 쓴 HTML 이라 토큰이 놓이는 자리를
    늘리지 않는다. 스크립트는 본문이 읽히기 전에 돌아 자리를 `<html>` 끝으로, 꾸밈을 머리로 옮기고 저를 걷는다 — 본문에 요소가 남으면 리포트의
    `:nth-child` 같은 꾸밈이 밀린다. `where` 는 새 대화·새 이슈로 옮길 때 적는 이름이다."""
    css = json.dumps(HERE_SHADOW_CSS, ensure_ascii=False).replace("</", "<\\/")
    key = ' data-here-key="q"' if hotkeys_on() else ""
    return (f'<div id="wd-here-host"><style>{_HERE_DOC_CSS}</style></div>'
            f'<script nonce="{esc(nonce)}"{_herask_attrs("report")}{key} data-here-where="{esc(where)}">'
            # 「새 이슈로」가 글을 적는 자리(이슈 #20683) — 이 문서는 셸 번들을 안 싣는다
            f'window.wdHereCss={css};\n{KEEP_JS}\n{NEWDRAFT_JS}\n{HERASK_ICONS_JS}\n{HERASK_JS}</script>')


def message_page(msg, *, title=BRAND, active=""):
    """글 한 덩이를 카드 하나에 담은 화면(줄바꿈은 `<br>`). 콘솔의 `_page` 가 이것이고, 콘솔을
    import 할 수 없는 플러그인도 같은 화면을 낸다(판 B — mangru 이벤트 스트림의 502)."""
    body = f'<div class="card">{esc(msg).replace(chr(10), "<br>")}</div>'
    return page(title, body, active=active)


def not_found_page(path):
    """없는 주소 404 화면(#760 G1-21) — 라우트가 못 받은 곳은 전부 여기 하나로 온다.

    종전엔 영문 `not found` 한 줄뿐이라(한국어 UI 에서 유일한 영문 문장) 옛 북마크·
    잘못 친 주소에서 무엇이 없는지도, 어디로 갈지도 없었다. 경로는 퍼센트 인코딩을
    풀어 보이고(한글 경로가 %ED… 로 보이면 못 알아본다) **그 뒤에** 이스케이프한다 —
    주소창에 친 글이 그대로 화면에 실리는 자리다. 콘솔의 `_not_found` 가 이것이고, 접두
    라우트를 받은 플러그인(mangru `/ai/s/`)도 제 갈래 안의 없는 주소를 같은 화면으로 낸다."""
    shown = urllib.parse.unquote(path or "")
    body = ('<div class="card">'
            f'<p>없는 주소다 — <code>{esc(shown)}</code></p>'
            # 갈 곳은 단추가 아니라 글 링크다(단추 꼴 규칙 3, #1180)
            f'<p class="meta"><a href="{base()}/issues">{icon("folder_open")} 이슈로</a> '
            f'<a href="{base()}/search">{icon("search")} 검색</a></p></div>')
    return page(BRAND, body)


# 기본 엔진의 목록 뿌리 선택자 — data 속성 선택자 하나만(`[data-wd-spaces]`·`[data-x="y"]`). 클래스·태그에 기대지 않는다
_ATTR_ARIA = re.compile(r'(?:^|\s)aria-label=')
_FBOX_LST = re.compile(r'\[data-[a-z0-9-]+(?:="[^"\\]*")?\]')


# 필터 메뉴 항목 하나(이슈 #20485 6-1, 시안 판단 76·89) — `on` 이 True/False 면 켜고 끄는 항목(`menuitemcheckbox`, 앞 체크 칸이라
# `icon` 은 안 쓴다), None 이면 동작 항목(`menuitem`, 앞 `icon`). `n` 은 항목 뒤 수(없으면 None). `chip` 이 거짓이면 켜져도 칸 뒤 칩을 안
# 그린다 — 화면이 같은 상태를 말하고 끄는 단추를 따로 세운 항목이다(설정의 「팀이 정한 칸」, 이슈 #20575).
FMenuItem = namedtuple("FMenuItem", "key label icon n on chip", defaults=(True,))

FOLDALL_NAME = "모두 펼치기"       # Git 화면(plugins/gitbench)의 메뉴와 같은 이름 — 다 펴면 「모두 접기」다(web/foldall.js `NAME`)


def foldall_btn(box, *, attrs="", cls="", bare=False):
    """접힌 것이 둘 넘게 서는 목록의 모두 펼치기 단추(이슈 #20681) — `[data-foldbox="<box>"]` 안의 접이를 한 번에 여닫는다. 이름과 아이콘은
    `web/foldall.js` 가 지금 상태로 바꾸고, 접이가 둘 이하면 숨은 채다(그래서 `hidden` 으로 그린다 — 스크립트가 없으면 서지 않는다).
    아이콘은 대화의 「도구 보기: 전부 펼침」도 쓰는 그림이라 글자를 남긴다(`iconwords.KEEP` 의 clash).
    bare: 메뉴의 항목이라 아이콘 없이 이름만 선다."""
    if bare:
        return (f'<button type="button" class="{cls}" data-foldall="{esc(box)}" aria-label="{FOLDALL_NAME}"{attrs} hidden>'
                f'<span data-foldname>{FOLDALL_NAME}</span></button>')
    return (f'<button type="button" class="foldall{" " + cls if cls else ""}" data-foldall="{esc(box)}" aria-label="{FOLDALL_NAME}" title="{FOLDALL_NAME}" data-keep-label="clash"{attrs} hidden>'
            f'{icon("unfold_more")}<span data-foldname>{FOLDALL_NAME}</span></button>')


def fold_keep(name):
    """체크 칸 접이(`diff_report.fold(attrs=)`)의 펼침 기억 속성(이슈 #20681). `autocomplete=off` 는 브라우저가 되살린 옛 체크가 기억과 다투지 않게 한다."""
    return f' data-keep-tab="{esc(name)}" autocomplete="off"'


# 폰 ＋ 「이 화면」의 「필터 칸」 칸(판단 81) — `filter_box(pact=True)` 의 input(`data-pact="find"`)을 대신 누른다. web/fab.js 는 입력
# 칸이면 누르지 않고 초점을 주고 그 자리로 굴린다.
FIND_ACT = ("find", "필터 칸", "filter_list", "find")


def _fmenu(menu):
    """필터 단추·메뉴·칩 세 조각(판단 75~77·87~90) — (단추, 메뉴, 칩들). 켜진 항목 이름은 web/fboxmenu.js `sync` 와 같은 글이다."""
    groups, chips, on = [], [], []
    for gname, its in menu:
        rows = []
        for it in its:
            it = FMenuItem(*it)
            n = "" if it.n is None else f'<span class="fmi-n">{int(it.n):,}</span>'
            lab = f'<span class="fmi-l">{esc(it.label)}</span>'
            if it.on is None:
                rows.append(f'<button type="button" role="menuitem" data-fkey="{esc(it.key)}" tabindex="-1">'
                            f'{icon(it.icon)}{lab}{n}</button>')
                continue
            if it.on:
                on.append(it.label)
            rows.append(f'<button type="button" role="menuitemcheckbox" aria-checked="{"true" if it.on else "false"}"'
                        f' data-fkey="{esc(it.key)}" tabindex="-1" data-flabel="{esc(it.label)}">'
                        f'<span class="fck">{icon("check")}</span>{lab}{n}</button>')
            if not it.chip:
                continue
            off = f"{it.label} 필터 끄기"
            chips.append(f'<button type="button" class="fchip" data-wd-fchip="{esc(it.key)}" aria-label="{esc(off)}"{tip(off)}'
                         f'{"" if it.on else " hidden"}><span>{esc(it.label)}</span>{icon("clear")}</button>')
        groups.append(f'<div role="group" aria-label="{esc(gname)}"><p class="fmenu-h" aria-hidden="true">{esc(gname)}</p>{"".join(rows)}</div>')
    name = f"필터 메뉴 — 켜진 필터 {len(on)}: {', '.join(on)}" if on else "필터 메뉴"
    btn = (f'<button type="button" class="fbtn{" on" if on else ""}" data-wd-fmenu aria-haspopup="menu" aria-expanded="false"'
           f' aria-label="{esc(name)}"{tip("필터 메뉴")}>{icon("filter_list")}{icon("expand_more")}</button>')
    box = f'<div class="fmenu" role="menu" aria-label="필터 메뉴" hidden>{"".join(groups)}</div>'
    return btn, box, "".join(chips)


def filter_box(what, unit, *, q="", keys=("f",), name="", url=True, lst="", attrs="", menu=None, total=None, pact=False, fold=""):
    """목록 거르기 칸 한 벌(이슈 #20007 판 3, 시안 판단 25~31) — 짝 모듈은 `web/filterbox.js`(`FILTERBOX_JS`).

    `what` 은 안내 글 앞말이다 — placeholder 와 aria-label 이 같은 「{what} 거르기」이고 보이는 레이블은 없다(판단 26).
    `unit` 은 칸 안 수 「{unit} n건」의 센 것(판단 27)이라 input 의 `data-unit` 에 싣는다. `keys` 는 `("f",)`·`("f", "/")`·`()` —
    `/` 가 있으면 `data-wd-find`(keys.js `focusSearch` 가 온다), 비면 `data-wd-nokey`(`f` 도 안 온다). 단축키 켬
    (`hotkeys_on`)일 때만 `aria-keyshortcuts` 와 칸 오른쪽 `<kbd>f</kbd>`(글이 있으면 숨는다)를 단다. `name` 은 폼 안 칸의
    이름이고 비면 달지 않는다 — 이름이 `q` 면 `/` 가 칸으로 샌다(`focusSearch`). `url=False` 면 `data-wd-nourl`(주소에 안 남김).
    `lst` 는 기본 엔진의 목록 뿌리(data 속성 선택자만 — 아니면 ValueError), `attrs` 는 화면 엔진이 쓰는 data 속성 꼬리다 — 그 안에
    `aria-label=` 이 있으면 칸은 제 이름을 달지 않는다(설정 칸 「설정 이름·설명·키 필터」, #20485 판단 81).

    #20485 6-1(판단 75~79·86~91): `menu`(`((묶음 이름, (FMenuItem, …)), …)`)를 주면 찾기 줄 `.fbox-line` 으로 감싸 칸 맨 앞에
    필터 단추(`filter_list`·`expand_more`)와 바로 뒤 메뉴(`role=menu`, 숨은 채)를, 칸 뒤에 켜고 끄는 항목마다 칩을 그린다 — 짝 모듈은
    `web/fboxmenu.js`(`FBOXMENU_JS`). 메뉴가 없는 칸은 왼쪽 아이콘이 없다(판단 86). `total` 은 전체 수(`data-wd-total-all` — 칸 안 수가
    필터가 걸린 동안 「센 것 n/전체건」), `pact` 면 폰 ＋ 「필터 칸」(`FIND_ACT`)이 이 칸을 찾는다(`data-pact="find"`).
    `fold`(`"open"`·`"closed"`)는 찾기 줄이(주면 `menu` 가 없어도 감싼다) 폰에서 접히는 줄임을 말한다(이슈 #20645) — 줄의 `data-wf-fold` 가 지금 상태이고
    칸 끝에 닫기 단추(`data-wf-fclose`, 칸이 비었을 때만 선다)를 단다. 접고 펴는 것은 부른 화면의 스크립트다(이슈 목록 `web/issuefind.js`)."""
    keys = tuple(keys)
    if keys not in ((), ("f",), ("f", "/")):
        raise ValueError(f"거르기 칸 키는 (), ('f',), ('f', '/') 가운데 하나다: {keys!r}")
    if lst and not _FBOX_LST.fullmatch(lst):
        raise ValueError(f"거르기 칸 목록 뿌리는 data 속성 선택자 하나다: {lst!r}")
    q = (q or "").strip()
    label = esc(f"{what} 필터")
    on = hotkeys_on() and bool(keys)
    attrs = (attrs or "").strip()
    inp = ('<input type="search" data-wd-filter' + f' data-unit="{esc(unit)}"'
           + (f' name="{esc(name)}"' if name else "")
           + (" data-wd-find" if "/" in keys else "")
           + ("" if keys else " data-wd-nokey")
           + ("" if url else " data-wd-nourl")
           + (f' data-wd-lst="{esc(lst)}"' if lst else "")
           + (f' aria-keyshortcuts="{esc(" ".join(keys))}"' if on else "")
           + ("" if total is None else f' data-wd-total-all="{int(total)}"')
           + (' data-pact="find"' if pact else "")
           + f' value="{esc(q)}" placeholder="{label}"'
           + ("" if _ATTR_ARIA.search(attrs) else f' aria-label="{label}"')
           + ' autocomplete="off" spellcheck="false" enterkeyhint="go"'
           + (" " + attrs if attrs else "") + ">")
    # 칸 안 지우기는 아이콘만 `filter_list_off`(이슈 #20279 어긋남 38 — `close` 는 닫기 몫이다)
    clear = ('<button type="button" data-wd-fclear aria-label="필터 글 지우기"' + tip("필터 글 지우기 (Esc)")
             + ("" if q else " hidden") + f">{icon('filter_list_off')}</button>")
    close = (f'<button type="button" data-wf-fclose aria-label="닫기"{tip("닫기")}>{icon("close")}</button>' if fold else "")
    # f 표시는 읽기 프로그램에 숨기고(`aria-keyshortcuts` 가 말한다) 툴팁으로 뜻을 단다(#20485 판단 53)
    kbd = (f'<kbd aria-hidden="true"{tip("단축키 f — 이 칸으로")}{" hidden" if q else ""}>f</kbd>') if on else ""
    btn, box, chips = _fmenu(menu) if menu else ("", "", "")
    h = (f'<div class="fbox" role="search" data-wd-fbox>{btn}{box}{inp}'
         f'<output data-wd-fcount aria-live="polite"></output>{clear}{close}{kbd}</div>')
    ident = f' data-wf-fold="{esc(fold)}"' if fold else ""
    return f'<div class="fbox-line" data-wd-fline{ident}>{h}{chips}</div>' if menu or fold else h


def find_attrs(title, ids=(), at=""):
    """목록 행 하나의 필터 속성(web/rowfind.js) — 맞출 글 `data-title`, 번호 `data-ids`(앞자리로 맞춘다), 행 열쇠 `data-at`(주소 `at` 의 착지
    자리이자 세는 단위 — 표와 폰 목록에 두 벌로 서는 행은 같은 값을 단다). 빈 것은 달지 않는다. 앞에 공백이 하나 붙는다."""
    ids = " ".join(str(i) for i in ids if i not in (None, ""))
    return "".join(f' {k}="{esc(v)}"' for k, v in (("data-title", title), ("data-ids", ids), ("data-at", at)) if v)


def row_find_bar(what, unit, *, q="", total=None):
    """목록 화면의 필터 칸 한 줄(판단 56) — 뿌리 `[data-wd-rows]` 를 거르고 폰 ＋ 「필터 칸」(`FIND_ACT`)이 찾는다. `total` 은 거르지 않은
    전체 수다(`filter_box`)."""
    return ('<div class="fbox-bar" data-wd-fbar>'
            + filter_box(what, unit, q=q, lst="[data-wd-rows]", total=total, pact=True) + '</div>')


def page_span(total, page, size):
    """쪽 번호 → `{"n", "pages", "start", "end", "total"}`. 쪽은 1부터, 범위 밖·숫자 아님은 가까운 끝으로 붙인다
    (행이 없어도 1쪽 하나). `start`·`end` 는 자르기 경계(끝 제외)."""
    pages = max(1, -(-total // size))
    try:
        n = int(page)
    except (TypeError, ValueError):
        n = 1
    n = min(max(1, n), pages)
    start = (n - 1) * size
    return {"n": n, "pages": pages, "start": start, "end": min(total, start + size), "total": total}


def pager(span, href, *, label, empty, tail="", cls=""):
    """나눠 싣는 목록의 쪽 줄 — 「이전 · 101–200 / 전체 2,595 · 다음」(머지 큐 전부 보기 이슈 #20252, 결정 전체 보기 이슈 #20589). `span` 은
    `page_span`, `href(쪽)` 은 콘솔 안 경로다(접두는 여기서 붙이고, 이스케이프는 부르는 쪽이 한다). 끝 쪽의 이전·다음은 글만 흐리게 남겨 자리가 흔들리지 않는다. 쪽이 하나면 이전·다음 없이
    수만 낸다. `label` 은 읽는 이름 앞말, `empty` 는 0건일 때 수 대신 서는 글, `tail` 은 끝에 잇는 링크. 꼴은 `web/shell.css` `.pgl`."""
    n, pages, total = span["n"], span["pages"], span["total"]
    count = (f'<span class="num">{span["start"] + 1:,}–{span["end"]:,}</span> / 전체 <span class="num">{total:,}</span>'
             if total else esc(empty))
    bits = [f'<span class="pgl-n">{count}</span>']
    if pages > 1:
        prev, nxt = f'{icon("chevron_left")}이전', f'다음{icon("chevron_right")}'
        bits.insert(0, f'<a href="{addr(href(n - 1))}" rel="prev">{prev}</a>' if n > 1 else f'<span class="pgl-off">{prev}</span>')
        bits.append(f'<a href="{addr(href(n + 1))}" rel="next">{nxt}</a>' if n < pages else f'<span class="pgl-off">{nxt}</span>')
    if tail:
        bits.append(tail)
    return f'<p class="{(cls + " pgl").strip()}" aria-label="{esc(label)} 쪽 {n}/{pages}">{" · ".join(bits)}</p>'


def filter_zero(subj, q=""):
    """거르기 0건 줄(판단 29) — 「「q」에 맞는 {subj} 없다」 + 「통합 검색에서 「q」 찾기」 단추 하나. `q` 가 비면 숨은 채이고 글은
    `web/filterbox.js` 가 친 글로 채운다. `q` 를 주면(서버가 그 글로 거른 몸통이 이미 0건) 같은 글을 넣어 보이는 채로 낸다 —
    모듈이 채우는 글과 글자까지 같다. `subj` 는 조사까지 붙인 센 것(「이슈가」·「문서나 절이」). 검색 쪽 주소는 여기서만
    만든다(`data-search` — 모듈은 콘솔 경로 글자를 안 든다). 단추는 빈 목록의 다음 동작이라 아이콘+글자이고
    `data-keep-label="next"` 다(1-8, 이슈 #20279) — 모듈은 글 자리 `[data-wd-fzb]` 만 바꿔 아이콘을 남긴다."""
    q = (q or "").strip()
    if not q:
        return (f'<div class="fbox-zero" data-wd-fzero data-subj="{esc(subj)}" hidden><p data-wd-fzt></p>'
                f'<a class="btn ghost" data-sw-q="" href="{esc(url("/search?q="))}" data-search="{esc(url("/search?q="))}" data-keep-label="next">'
                f'{icon("search")}<span data-wd-fzb>통합 검색에서 찾기</span></a></div>')
    qq = urllib.parse.quote(q, safe="").replace("~", "%7E")    # 모듈 `enc` 와 같은 꼴(`~` 까지 %XX)
    return (f'<div class="fbox-zero" data-wd-fzero data-subj="{esc(subj)}"><p data-wd-fzt>「{esc(q)}」에 맞는 {esc(subj)} 없다</p>'
            f'<a class="btn ghost" data-sw-q="{esc(q)}" href="{esc(url("/search?q=" + qq))}" data-search="{esc(url("/search?q="))}" data-keep-label="next">'
            f'{icon("search")}<span data-wd-fzb>통합 검색에서 「{esc(q)}」 찾기</span></a></div>')


def filter_chip(label, href, on, *, n=None, keepq=False, attrs=""):
    """거르기 칩 한 개(이슈 #20007 판 3, 시안 판단 33·44) — 목록을 좁히는 갈래 링크. `href` 는 콘솔 안 경로(접두는 여기서
    붙인다 — `addr`)이고 주소 키 이름은 화면이 정한 그대로다(판단 33). 켜진 칩은 `aria-current="true"` 에 글 앞 `check`
    아이콘(색만이 아니라 아이콘으로 고름을 말한다). `n` 이 있으면 글 뒤 수(`.mv-n`, 천 단위 쉼표), `keepq` 면 `data-keepq`
    (치는 동안 거르기 칸 글이 칩 주소에 실린다 — web/filterbox.js), `attrs` 는 그 밖의 속성 꼬리(이미 이스케이프한 글)."""
    attrs = (attrs or "").strip()
    return (f'<a class="chip{" on" if on else ""}"' + (' aria-current="true"' if on else "")
            + f' href="{esc(addr(href))}"' + (" data-keepq" if keepq else "")
            + (" " + attrs if attrs else "") + ">"
            + (icon("check") if on else "") + esc(label)
            + (f' <span class="mv-n">{int(n):,}</span>' if n is not None else "") + "</a>")


def view_bar(segs, *, label="보기"):
    """보기 바꾸기 줄(이슈 #20007 판 3, 시안 판단 33·44) — 같은 목록을 다른 꼴로 보는 나눔 단추 줄. 칩 줄
    (`.chips[data-tabs]` 의 `a.chip`)이라 키 층의 ← → 가 칸 사이를 걷고 본문 ← → 가 앞·뒤 보기로 간다(#1179).
    `segs` 는 `(href, name, on, attrs)` 목록 — `href` 는 콘솔 안 경로(접두는 여기서), `attrs` 는 그 칸의 속성 꼬리(이미
    이스케이프한 글 — `data-seg`·`data-base`·`data-phone-href`·툴팁). 켜진 칸은 `aria-current="page"` 에 글 앞 `check`.
    `data-viewbar` 는 폰 하단 칸을 다시 누를 때 다음 보기를 누를 줄의 표지다(이슈 #20564) — `data-tabs`(데스크톱 ← →)와 따로 둔다."""
    out = ""
    for href, name, on, attrs in segs:
        attrs = (attrs or "").strip()
        out += (f'<a class="chip{" on" if on else ""}" href="{esc(addr(href))}"' + (" " + attrs if attrs else "")
                + (' aria-current="page"' if on else "") + ">" + (icon("check") if on else "") + esc(name) + "</a>")
    return f'<div class="chips wf-seg" data-tabs data-viewbar role="navigation" aria-label="{esc(label)}">{out}</div>'


def tip(text):
    """버튼·링크에 붙이는 툴팁 속성. 태그 안에 그대로 이어 붙인다:
    `f'<button class="btn"{ui.tip("세션을 띄운다")}>'`.

    `data-tip`(우리 상자)과 `title`(브라우저 기본·스크린리더)을 **함께** 낸다 —
    상자는 폰 롱프레스까지 닿고, title 은 CSS 가 못 미치는 자리를 받는다."""
    if not text:
        return ""
    t = esc(text)
    return f' data-tip="{t}" title="{t}"'


def option_tags(groups, current):
    """`driver.option_groups` 의 묶음 → `<option>` 글. 이름 있는 묶음만 `<optgroup>` 이다."""
    out = []
    for label, options in groups:
        inner = "".join(f'<option value="{esc(v)}"{" selected" if v == current else ""}>{esc(t)}</option>' for v, t in options)
        out.append(f'<optgroup label="{esc(label)}">{inner}</optgroup>' if label else inner)
    return "".join(out)


def driver_mark(name):
    """Claude 밖 구동기로 도는(돌았던) 세션의 작은 표지 「API」와 뒤 빈칸. Claude 거나 빈 값이면 빈 글."""
    import driver
    if not name or name == driver.CLAUDE:
        return ""
    return f'<span class="drv-n">{esc(driver.LABELS.get(name, name))}</span> '


def pill(kind, text, ic=""):
    """상태 알약. kind: ok|warn|bad|acc|idle(acc 는 강조색 — 예약, 이슈 #20018). 색과 함께 반드시 글자를 낸다.
    ic 는 MSR ligature 이름(옛 이모지 접두 자리 — 아이콘 판)."""
    kind = kind if kind in ("ok", "warn", "bad", "acc", "idle") else "idle"
    ic_html = icon(ic) + " " if ic else ""
    return f'<span class="pill {kind}">{ic_html}{esc(text)}</span>'


def kv_row(name, detail="", status="", action="", *, bad=False, sub=False, title=""):
    """현황 점검 탭의 「이름 · 값 · 상태 · 단추」 한 행(이슈 #20163) — 네 칸을 고정 폭으로 맞춰 상태 알약이 판마다 한 세로줄에 선다
    (꼴은 `web/infra.css` `.kr`). `name`·`detail`·`title` 은 글이라 여기서 `esc` 하고, `status`(보통 `pill`)·`action`(단추·링크)은
    HTML 이다. 빈 칸도 자리를 지킨다. `bad` 는 빨간 왼쪽 띠와 빨간 이름, `sub` 는 위 행 아래 들여 쓴 행(기계 아래 슬롯).
    `infra.row` 조각이 이 행을 내고, 현황이 「슬롯 · 서버」 판으로 싼다(`plugin_registry.FRAGMENT_SLOTS`)."""
    cls = "kr" + (" bad" if bad else "") + (" sub" if sub else "")
    tip_attr = f' title="{esc(title)}"' if title else ""
    return (f'<div class="{cls}"><span class="kk"{tip_attr}>{esc(name)}</span><span class="kvv">{esc(detail)}</span>'
            f'<span class="ks">{status}</span><span class="ka">{action}</span></div>')


def next_link(ic, text, href, attrs=""):
    """빈 목록·오류 자리의 다음 동작 링크(단추 규칙 1-8) — 아이콘+글자, `data-keep-label="next"`. 글은 `iconwords.KEEP["next"]` 에 있어야 한다."""
    return f'<a class="btn ghost sm" href="{esc(addr(href))}" data-keep-label="next"{attrs}>{icon(ic)} {esc(text)}</a>'


def reread():
    """못 읽은 자리의 「다시 읽기」 — 지금 주소를 다시 연다(빈 `href` 는 그 문서 주소다. 셸 칸 안이면 그 칸만 다시 연다).
    스스로 다시 읽는 화면에는 두지 않는다(`docs/icons.md` 「빈·오류 자리 다음 동작」)."""
    return next_link("refresh", "다시 읽기", "")


def empty_act(html):
    """빈 자리 글 아래에 서는 다음 동작 한 줄 — `next_link` 나 `newissue.button(empty=True)` 하나를 담는다."""
    return f'<p class="empty-act">{html}</p>'


def alert(title, detail, why="", *, act=""):
    """실패를 **실패로** 보이게 하는 상자.

    '조용한 실패'(못 물어봤는데 "없습니다"로 보이는 것)를 막는 것이 이 부품의 존재
    이유다. 그래서 무엇이 안 됐는지(title)와 왜 그렇게 판단했는지(detail)를 둘 다
    낸다 — 사람이 폰에서 이걸 보고 '아무 일 없음'과 구분해야 한다.

    act: 상자 끝에 설 다음 동작 하나(HTML, 보통 `reread()`)."""
    why_html = f'<div class="why">{esc(why)}</div>' if why else ""
    return (f'<div class="alert"><b>{icon("warning")} {esc(title)}</b>{esc(detail)}'
            f"{why_html}{empty_act(act) if act else ''}</div>")


def stale_chip(label, detail, why="", *, on_bar=False):
    """값이 낡았다는 한 줄 표시(이슈 #2320) — 「N분 전 값 · 새로고침 중」.

    `alert` 는 실패를 실패로 보이게 하는 상자라 세 줄을 차지한다. 낡음은 실패가 아니라 「아래 값은 그 시점
    것이다」라는 단서라 그 상자로 그리면 봐야 할 데이터를 밀어낸다(폰 /issues 실측). 그래서 한 줄 칩으로 서고,
    누르면 사유(detail·why)가 펼쳐진다. 색은 빨강이 아니라 주황(warn)이다 — 그래도 초록 위에서 눈에 띈다.

    on_bar: 데스크톱 상태 표시줄(이슈 #20109)이 같은 낡음을 말하는 칩 — 표시줄이 산 칸 문서에서만 `desk.css` 가 감춘다."""
    why_html = f'<div class="why">{esc(why)}</div>' if why else ""
    return (f'<details class="stalechip{" on-bar" if on_bar else ""}"><summary>{icon("history")} {esc(label)}</summary>'
            f'<div class="stalechip-more">{esc(detail)}{why_html}</div></details>')


def sink_words(health):
    """`notify.sink_health` 의 경고 → (한 줄, 까닭) 글. 화면 머리 띠와 상태 표시줄(이슈 #20109)이 같은 말을 쓴다."""
    if health.get("why") == "no_sink":
        return "알림을 보낼 곳이 없다", f"켠 발송처 중 동작하는 것이 없어 알림이 알림함에만 쌓인다 — {health.get('first', '')}"
    n = int(health.get("count") or 0)
    return (f"알림 {n}건 발송 실패",
            f"최근 24시간에 {n}건이 나가지 못했고 그 뒤로 나간 알림이 없다 — 최근 사유: {health.get('first', '')}")


def sink_banner(health):
    """알림이 나가지 않는다는 경고 띠(이슈 #1108, 결정 1103.11) — `notify.sink_health` 의 값을 그린다.

    None 이면 빈 문자열이다. 홈·`/issues`·이슈 상세·지금·위임 머리에 같은 조각으로 선다. **한 줄 칩이다**(이슈
    #2378) — `alert` 상자는 폰 /issues 머리에서 목록 위 세 줄과 링크 한 줄을 먹었다. 실패라 빨강(`stale_chip` 의 주황이
    아니다)으로 서고, 누르면 사유와 고칠 자리(`/notifications` — 게이트 폼과 원장) 링크가 펼쳐진다."""
    if not health:
        return ""
    label, detail = sink_words(health)
    return (f'<details class="sinkband" role="alert"><summary>{icon("warning")} {esc(label)}</summary>'
            f'<div class="sinkband-more">{esc(detail)}'
            f'<div class="why"><a href="{base()}/notifications">알림 설정 보기</a></div></div></details>')


def empty(text):
    return f'<p class="empty">{esc(text)}</p>'


def empty_fold(ic, text, do, keep, body, attrs=""):
    """빈 절 한 줄 — 「일정 없음 · 추가」. 누르면 `body`(그 절의 폼)가 그 자리에 펴진다. 이웃한 줄끼리 `.card.nolist` 하나에 담는다.

    keep 은 펼침 이름(`data-keep-tab`)이다. 첫 항목이 생긴 뒤의 추가 접이와 다른 이름을 준다."""
    return (f'<details class="fold-inline" data-keep-tab="{esc(keep)}"{attrs}><summary>{icon(ic)}'
            f'<span>{esc(text)} · <b>{esc(do)}</b></span></summary>{body}</details>')


def bar_heights(values, top=100):
    """막대 높이 % 정규화 — 최댓값 0/음수·비수치가 섞여도 0나눗셈 없이."""
    nums = [v if isinstance(v, (int, float)) and v > 0 else 0 for v in values]
    mx = max(nums, default=0)
    if mx <= 0:
        return [0] * len(values)
    return [round(v / mx * top, 1) for v in nums]


def bar_chart(buckets, value_key, fmt, mid="peak"):
    """단일 시리즈 막대 — 범례 없음(제목이 곧 시리즈), 축 라벨은 성기게,
    직접 라벨은 최대점 하나만(모든 점에 숫자 금지). 상세값은 막대 title 로.

    `buckets` 는 `[{"label": 축 글자, "title": 긴 이름(없으면 label),
    <value_key>: 수}]`, `fmt` 는 수 → 글자 콜백이다.

    **`/ai/usage` 안에 있던 부품을 여기로 올렸다**(이슈 #558 보강). 오늘
    화면의 일별 처리 막대가 같은 그림을 그리는데, 그쪽 모듈의 자료는 외부
    mangru HTTP 응답이라 가져다 쓸 수 없었다 — 부품만 올리고 자료는 각자
    갖는다. `.cbars`·`.xlab` CSS 는 처음부터 여기 있었다.

    `mid` 는 축 라벨 **가운데 칸**이다. 양 끝은 언제나 첫·끝 버킷의 이름이라,
    가운데에 무엇을 두느냐로 그 줄이 한 종류로 읽히는지가 갈린다:

    - `"peak"`(기본) — 최대점 주석(`9/8 최대 103건`). 날짜 둘 사이에 값 하나가
      끼어 **세 칸이 같은 종류로 안 읽힌다**. 기본값인 이유는 오직 하나,
      `/ai/usage` 가 이 모양으로 이미 서 있기 때문이다(호출 둘).
    - `"label"` — 가운데 버킷의 이름. 세 칸이 전부 같은 종류(예: 날짜 셋)가
      된다. 최대점을 잃는 대신 호출자가 그걸 **문장으로** 내면 된다.

    기본값을 건드리지 않는 것이 계약이다 — 공유 부품이라 여기서 모양을 바꾸면
    부르지도 않은 화면의 축이 조용히 달라진다."""
    if not buckets:
        return empty("데이터가 없다")
    # bar_heights 와 같은 정규화를 여기서도 쓴다 — raw 에 비수치가 섞이면
    # max() TypeError 로 페이지 전체가 500 이 된다(리뷰 F4)
    vals = [v if isinstance(v, (int, float)) and v > 0 else 0
            for v in (b.get(value_key) or 0 for b in buckets)]
    hts = bar_heights(vals)
    bars = "".join(
        f'<span style="height:{h}%" '
        f'title="{esc(str(b.get("title") or b.get("label") or ""))}'
        f' · {esc(fmt(v))}"></span>'
        for b, v, h in zip(buckets, vals, hts))
    if mid == "label":
        peak = str(buckets[len(buckets) // 2].get("label") or "")
    else:
        imax = vals.index(max(vals))
        peak = (f"{buckets[imax].get('label')} 최대 {fmt(vals[imax])}"
                if any(vals) else "전부 0")
    return (f'<div class="cbars">{bars}</div><div class="xlab">'
            f'<span>{esc(str(buckets[0].get("label") or ""))}</span>'
            f"<span>{esc(peak)}</span>"
            f'<span>{esc(str(buckets[-1].get("label") or ""))}</span></div>')


def mode_why(helps, mode, name, hid, perm=""):
    """「방향」 칸 아래의 「멈추는 곳」·「나가는 것」 두 줄(이슈 #20611). `helps` 는 `defaults.SESSION_MODE_HELP`, `name` 은 같은 폼의 그
    select 이름, `hid` 는 select 의 `aria-describedby` 가 가리킬 id 다. 처음 값의 설명은 서버가 그리고 고르면 `MODEWHY_JS` 가 바꾼다.
    `perm` 은 같은 폼의 권한 모드 select 이름 — 그 값이 plan 이면 「설계까지」로 내려간 설명을 보인다(`mode` 는 내린 값으로 준다)."""
    stop, out = helps[mode]
    return (f'<div class="mode-why" id="{esc(hid)}" data-for="{esc(name)}" data-mode-why="{esc(json.dumps(helps, ensure_ascii=False))}"'
            + (f' data-perm="{esc(perm)}"' if perm else "") +
            f' aria-live="polite"><div><span>멈추는 곳</span><span>{esc(stop)}</span></div>'
            f'<div><span>나가는 것</span><span>{esc(out)}</span></div></div>')


def hidden(name, value):
    return f'<input type="hidden" name="{esc(name)}" value="{esc(value)}">'


def toast(text, href=""):
    """제출 직후 '됐다'를 알리는 떠 있는 한 줄(자동 소멸). href 를 주면 전체가
    링크다 — 방금 담은 이슈로 바로 갈 수 있게."""
    inner = f'<a href="{esc(addr(href))}">{esc(text)}</a>' if href else esc(text)
    return f'<div class="toast">{inner}</div>'


def frag(path, title, ic=""):
    """비동기 카드 자리. FRAG_JS 가 data-frag 경로의 fragment 응답으로 바꿔친다.

    제목을 자리에서부터 그리는 이유: 붙는 데 몇 초 걸리는 카드가 '빈 상자'면
    무엇이 오는 중인지 알 수 없다. ic 는 MSR 아이콘 — 제목은 esc 되므로
    아이콘을 문자열에 못 싣고 파라미터로 받는다(fragment 본문 제목과 짝 맞춤)."""
    ic_html = icon(ic) + " " if ic else ""
    return (f'<div class="card frag-wait" data-frag="{esc(addr(path))}">'
            f'<div class="card-head"><span class="card-title">{ic_html}{esc(title)}</span>'
            '</div><p class="meta">불러오는 중…</p></div>')


def collected(age, page, refreshing=False):
    """fragment 카드 밑줄 — 언제 수집된 값인지와 강제 새로고침 길을 함께 낸다.

    age 는 초(캐시에서 왔을 때) 또는 None(방금 라이브 수집). 캐시 표시가 없으면
    '3분 전 상태'가 현재로 읽힌다 — 일정을 방금 지운 사람에게 그건 거짓말이다.
    시간 단위까지 두는 이유: 스테일 fallback(cache.cached)이 TTL 을 한참 지난
    값을 낼 수 있는데 '187분 전'은 낡음의 크기를 감추는 표기다.
    refreshing 은 SWR — 백그라운드 갱신이 돌고 있고 곧 새 값이 끼워진다는 뜻."""
    return (f'<p class="meta">{_collected_text(age, refreshing)} · '
            f'{_refresh_link(page)}</p>')


def _collected_label(age):
    """「방금」·「N분 전」·「N시간 전」 — 수집 시각 글의 앞 조각."""
    if age is None or age < 60:
        return "방금"
    if age < 3600:
        return f"{age // 60}분 전"
    return f"{age // 3600}시간 전"


def _busy(refreshing):
    # busy 는 span 으로 감싼다 — FRAG_JS 가 폴링 상한에 닿으면 이 라벨을
    # '갱신 지연' 실토로 바꿔 써야 한다(정적 문구라 esc 불필요).
    return '<span class="busy"> · 갱신 중…</span>' if refreshing else ""


def _collected_text(age, refreshing=False):
    """「N분 전 수집」(+ 「 · 갱신 중…」) — `collected` 밑줄의 글."""
    return f"{esc(_collected_label(age))} 수집{_busy(refreshing)}"


def _refresh_link(page):
    # page 에 이미 쿼리가 있으면 & 로 잇는다 — /plan?view=week&off=4 처럼 **창을 든
    # 경로**가 있고(이슈 #37), 무조건 '?' 를 붙이면 `?off=4?fresh=1` 이 돼
    # off 가 통째로 무시된 0 번 창으로 튄다(새로고침이 화면을 바꿔 버린다).
    sep = "&" if "?" in page else "?"
    return f'<a href="{esc(addr(page + sep + "fresh=1"))}">새로고침</a>'


def collected_tail(age):
    """카드 머리 오른쪽 꼬리 「N분 전 수집」(이슈 #2308 판단 1·2) — 머리 부제의 신선도 주석(「골격 즉시 · 3분 캐시」)을
    걷은 자리다. 절마다 수집 시각이 다르면 절마다 제 시각을 단다. 새로고침 길과 SWR 표식(「갱신 중…」 → 폴링 상한에서
    「갱신 지연 — 새로고침으로 확인」)은 `refresh_line` 이 밑줄에 남긴다 — 폰 꼬리 폭(`calc(45% - 56px)`)에서는 그 글이
    말줄임으로 거의 다 잘렸다(리뷰 Minor 2). 꼬리에는 짧은 시각 글만 두고, 그래도 잘릴 때를 위해 전문을 `title` 에 싣는다."""
    text = f"{_collected_label(age)} 수집"
    return f'<span class="ctail" title="{esc(text)}">{esc(text)}</span>'


def refresh_line(page, refreshing=False):
    """`collected_tail` 과 짝인 밑줄 — 새로고침 링크와, 백그라운드 갱신 중이면 그 표식(`.busy`, FRAG_JS 가 폴링 상한에서
    「갱신 지연」 실토로 바꿔 쓴다). 밑줄은 줄을 바꿔 감싸므로 폰에서도 실토 글이 다 읽힌다."""
    return f'<p class="meta">{_refresh_link(page)}{_busy(refreshing)}</p>'


def head_tail(text):
    """카드 머리 오른쪽 꼬리 글 하나(`--muted` 12px) — 머리 부제에서 옮겨 온 글이 선다(이슈 #2308 판단 1)."""
    # 좁은 폭에서 말줄임으로 잘리므로 전문을 `title` 로도 싣는다
    return f'<span class="ctail" title="{esc(text)}">{esc(text)}</span>' if text else ""


# ── 시각 표기(이슈 #64 2항) ────────────────────────────────────────────────
# 화면에 `2026-08-18T11:10:47` 이 그대로 나오던 자리를 사람 표기로 바꾼다.
# **시간대 변환이 아니라 표기 문제**다 — 트래커가 박는 값은 이미 로컬이고
# (`tracker.now_iso` 가 `time.strftime`, 즉 localtime), 오프셋이 붙어 오는 건
# mangru 엔진의 Z-ISO 뿐이다. 그래서 오프셋이 **있는** 값만 옮기고 없는 값은
# 그대로 둔다. 없는 값을 UTC 로 가정하면 모든 시각이 9시간 어긋난다.

def _parse_ts(raw):
    """콘솔이 쓰는 시각 문자열 → (naive 로컬 datetime, 시각 있음?). 못 읽으면
    (None, False).

    받는 꼴 넷: `2026-08-18T11:10:47`(tracker) · `2026-08-18 11:10`
    (meetings·memos) · `2026-08-18T02:10:47Z`/`+09:00`(mangru) · `2026-08-18`
    (날짜만). 날짜만인 값에 `00:00:00` 을 붙여 내면 없는 정보를 지어내는
    것이라 `has_time=False` 로 알린다."""
    s = str(raw or "").strip()
    if not s:
        return None, False
    has_time = "T" in s or " " in s
    try:
        dt = _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None, False
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt, has_time


def fmt_dt(raw, *, now=None):
    """절대 표기 — 올해면 `08-18 11:10`, 해가 다르면 `2025-12-30 11:10`.
    날짜만 들어오면 시각을 안 붙인다. 못 읽으면 원문 그대로(빈 칸으로
    삼키면 '기록이 없다'로 읽힌다)."""
    dt, has_time = _parse_ts(raw)
    if dt is None:
        return str(raw or "")
    now = now or _dt.datetime.now()
    date_fmt = "%m-%d" if dt.year == now.year else "%Y-%m-%d"
    return dt.strftime(date_fmt + (" %H:%M" if has_time else ""))


def ago(raw, *, now=None):
    """상대 표기 — 방금 / N분 전 / N시간 전 / N일 전 / N주 전 / N개월 전.
    미래는 '전' 대신 '후'(약속일·마감이 미래인 화면이 있다). 못 읽으면 ""."""
    dt, has_time = _parse_ts(raw)
    if dt is None:
        return ""
    now = now or _dt.datetime.now()
    if not has_time:
        # 날짜만 있는 값에 시각 해상도를 붙이면 거짓말이 된다 — 오늘 날짜가
        # '13시간 전'(자정 기준)으로 읽히던 자리다. 날짜 차이로만 센다.
        n = (now.date() - dt.date()).days
        if n == 0:
            return "오늘"
        if n == 1:
            return "어제"
        if n == -1:
            return "내일"
        return f"{abs(n)}일 {'전' if n > 0 else '후'}"
    diff = (now - dt).total_seconds()
    tail = "전" if diff >= 0 else "후"
    d = abs(diff)
    if d < 45:
        return "방금"
    if d < 3600:
        return f"{max(int(d // 60), 1)}분 {tail}"
    if d < 86400:
        return f"{int(d // 3600)}시간 {tail}"
    days = int(d // 86400)
    if days < 14:
        return f"{days}일 {tail}"
    if days < 60:
        return f"{days // 7}주 {tail}"
    if days < 365:
        return f"{days // 30}개월 {tail}"
    # 연 단위까지 든다 — `ts()` 는 rel_days 로 막지만 `ago` 는 공개 부품이라
    # 다른 화면이 그대로 부르면 "24개월 전"이 나온다(독립 리뷰 Minor).
    return f"{days // 365}년 {tail}"


def ts(raw, *, now=None, both=False, rel_days=7):
    """화면용 시각 한 조각(HTML). 최근이면 상대 시간, `rel_days` 를 넘으면
    절대 날짜를 글자로 낸다 — '83일 전'은 그게 언제인지 못 알려준다.

    `both=True` 면 절대 표기를 함께 낸다(이슈 상세의 등록·수정처럼 **정확한
    시각이 판단에 쓰이는** 자리). 어느 쪽이든 초까지의 **로컬** 시각이 title 에
    남는다 — 오프셋이 붙어 온 값은 옮긴 뒤의 값이라 원문 그대로가 아니다.
    파싱 실패는 원문을 그대로 낸다 — 조용히 빈 칸이 되면 값이 없는 것과
    구분되지 않는다."""
    dt, has_time = _parse_ts(raw)
    if dt is None:
        return esc(str(raw or ""))
    now = now or _dt.datetime.now()
    rel = ago(raw, now=now)
    absolute = fmt_dt(raw, now=now)
    recent = abs((now - dt).total_seconds()) < rel_days * 86400
    label = rel if (recent and rel) else absolute
    if both and label != absolute:
        label = f"{absolute} ({rel})"
    title = dt.strftime("%Y-%m-%d %H:%M:%S" if has_time else "%Y-%m-%d")
    return f'<span class="ts" title="{esc(title)}">{esc(label)}</span>'
