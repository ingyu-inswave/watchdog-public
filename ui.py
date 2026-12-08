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
import threading
import urllib.parse

import changes
import config
import keytable
import teamapi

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
        ("상세가 없다 — <a href=\"/sessions?s='", "상세가 없다 — <a href=\"' + WDB + '/sessions?s='"),
        ("fetch('/issues/' + encodeURIComponent(id) + '/panel'", "fetch(WDB + '/issues/' + encodeURIComponent(id) + '/panel'"),
        ("<a href=\"/issues/' + esc(id) + '#info\">전체 화면", "<a href=\"' + WDB + '/issues/' + esc(id) + '#info\">전체 화면"),
        ("querySelector('a[href^=\"/issues/\"]')", "querySelector('a[href^=\"' + WDB + '/issues/\"]')"),
        (": '/sessions?s=' + encodeURIComponent(r.getAttribute", ": WDB + '/sessions?s=' + encodeURIComponent(r.getAttribute"),
        ("frag('/issues/flow' + fq())", "frag(WDB + '/issues/flow' + fq())"),
    ),
    "sessionchat.js": (
        ("return '/issues/' + iid + '/sessionchat';", "return @B@ + '/issues/' + iid + '/sessionchat';"),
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


# 폰에서 밤에 여는 화면이라 다크를 1급으로 둔다. prefers-color-scheme 로 따라간다.
CSS = _web("shell.css")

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

# 대화 화면의 「작업 중」 판정(이슈 #20026) — `window.WDBusy`: 판정·부제 글·점 클래스의 순수 함수. `SESSIONCHAT_JS` 가 묶을 때 읽으니
# 그 **앞**에 인라인으로 싣는다. 주소를 안 지어 `_web` 이다.
BUSY_JS = _web("busy.js")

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

# 차례별 보기 고정 구획 정렬 손잡이(이슈 #20011) — 손잡이 끌기 → `POST /issues/pin-order`. `flow_view.render_page` 끝 인라인, FLOW_JS
# 뒤. 주소 접두는 `window.WD_BASE` 로 읽어 `_web` 이다.
PINSORT_JS = _web("pinsort.js")

# 서비스 워커(이슈 #2406 W1) — 화면에 싣지 않고 콘솔이 고정 주소 `{접두}/sw.js` 로 낸다(해시 자산 이름이 아니다 — 서비스
# 워커 주소는 바뀌면 안 된다). 접두는 등록 범위(`registration.scope`)에서 읽어 `_web` 이다.
SW_JS = _web("sw.js")

# 이슈 화면 거르기 칸(이슈 #2344) — 차례별·상태별 쪽 끝 인라인. 주소를 지금 쪽 주소(`location.pathname`)에서 만들어 경로 접두
# 글자가 없으므로 `_web` 이다.
ISSUEFIND_JS = _web("issuefind.js")

# 목록 거르기 칸 공용 모듈(이슈 #20007 판 3) — `window.wdFilter`(match·words·mount·basic·paged). 칸(`filter_box`)을 그리는 화면이 화면 엔진
# **앞**에 인라인으로 싣는다(두 번 실려도 한 벌). 주소는 지금 쪽 주소와 0건 줄 링크에서 만들어 경로 접두 글자가 없으므로 `_web` 이다.
FILTERBOX_JS = _web("filterbox.js")

# 목록 화면의 거르기 엔진(이슈 #20007 판 4) — 배치·회의록·알림이 `FILTERBOX_JS` 뒤에 인라인으로 싣는다. `data-wd-lst` 가 있는 칸마다
# 목록 뿌리의 data 속성에 맞는 엔진을 붙인다. 조각 주소는 지금 쪽 주소에서 만들어 `_web` 이다.
LISTFIND_JS = _web("listfind.js")

# 만든 순 보기(이슈 #2344 판 2) — 상태 고르기 칸·날짜로 가기·다음 100건·받는 중·못 받음, 거르기 칸이 부르는 몸통 맞춤
# (`window._mvRefresh`). `made_view.render_page` 끝 인라인, `ISSUEFIND_JS` 앞. 조각 주소는 뿌리 `data-mv-src`(경로 접두 포함)에서
# 읽어 `_web` 이다.
MADELIST_JS = _web("madelist.js")

# 만든 순의 가벼운 판(이슈 #2344 판 2, 판단 18·21·36) — 행 누름·Enter 로 1180px 이상은 오른쪽 판(`aside[data-mv-side]`), 그 아래는
# 상세 시트(web/sheet.js `esqSheet`)에 `/issues/<id>/peek` 조각을 싣고, 이전·다음(꺾쇠·j/k·↑↓·시트 가로 밀기·바닥 단추)을 지금 거른
# 목록 차례로 넘긴다. `MADELIST_JS` 의 `window._mvMore` 로 받은 끝을 넘는다. `ISSUEFIND_JS` 뒤. 주소는 뿌리 `data-mv-src` 에서 읽어 `_web`.
MADE_JS = _web("made.js")

# 새 이슈 판(이슈 #2344 판 3) — 서버가 그린 폼 `form#new.ni`(newissue.sheet)를 덧입힌다: 여는 길(도구줄·FAB `data-wd-new`·`n`·
# `#new`·끌어 놓기), 첨부 줄, 한 번 보내기와 실패 이어 하기, 쓰던 글. 세 보기 쪽 끝 인라인(`newissue.block`). 주소는 폼 `action`
# 의 접두를 읽어 만들어 `_web` 이다.
NEWISSUE_JS = _web("newissue.js")

# 지금 화면 쪽 손잡이(이슈 #1214 → #2349) — 새로고침 단추·데스크톱 첫 행 판·오늘 끝남 거르기. `now_view.render_page` 끝 인라인.
# 경로 접두 글자가 없어 `_web` 이다.
NOW_JS = _web("now.js")

# 공통 밀기 엔진(이슈 #1229) — `window.esqSwipe`: 손맛 값 `T`·폰 판정·문턱·튕김·배경 띠, `bind(뿌리, 행, resolve)`, 10초 지연
# 실행 `defer`·알림 `toast`. 쓰는 쪽(NEXT_JS, DELEGATE_JS)보다 **먼저** 싣는다 — 그쪽이 읽자마자 `esqSwipe` 를 쓴다. 주소를 안 읽어 `_web` 이다.
SWIPE_JS = _web("swipe.js")

# 머리 「더 보기」(이슈 #2310 판단 3) — 단추(`page(more=…)`)를 누르면 본문의 `[data-more-src]` 를 상세 시트로 연다. 엔진(`SWIPE_JS`)
# **뒤**에 싣는다. `page()` 가 `more` 있는 화면에만 둘을 자산으로 싣는다. 주소를 안 읽어 `_web` 이다.
TOPMORE_JS = _web("topmore.js")

# 코드 첫 화면 폰(이슈 #2310 판단 11·20) — 팀원·기준 브랜치 행(`[data-lsheet]`)을 누르면 상세 시트. 엔진(`SWIPE_JS`) **뒤**에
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
# 리포트 행 밀기·bfcache 복귀 재조회. 지금 화면과 이슈 상세 끝 인라인. 주소는 폼·조각 속성에서 읽어 접두 글자가 없다.
NEXT_JS = _web("next.js")

# 이슈 상세 머리 줄 띄우기(이슈 #1487) — 쉬는 세션 확인 창(데스크톱 `<dialog>`, 폰은 아래 시트 꼴)·띄운 뒤 토스트와 진동·
# `#launch` 도착 초점·「다시 재기」 제자리 갱신·접이 `pf_seen` 맞추기. 이슈 상세 끝 인라인. 주소는 폼·속성에서
# 읽어 경로 접두 글자가 없어 `_web` 이다. 누른 단추와 머리 줄 글(「띄우는 중」)은 셸의 `SUBMIT_GUARD_JS` 몫이다.
LAUNCH_JS = _web("launch.js")

# 이슈 진단(이슈 #20018 판 3) — 근거 접이·고른 끝난 방식 기억, 닫기·보류 풀기를 `fmt=json` 으로 보내기, 닫은 자리의 취소. 이슈 상세 끝
# 인라인이고 지금 화면의 시트가 받는 조각(`/issues/N/diag?on=now`)에도 걸린다. 주소는 폼·속성에서 읽어 `_web` 이다.
DIAG_JS = _web("diag.js")

# 예약 창(이슈 #20018 판 4, `resv_view.py`) — `a[data-resv]` 를 누르면 그 주소의 조각을 받아 `<dialog>` 로 띄우고(데스크톱 오른쪽 판, 폰 아래
# 시트) 고른 날짜에 단추와 표를 맞추고 `fmt=json` 으로 보낸다. 이슈 상세, 이슈 목록, 지금 화면 끝 인라인. 주소는 링크와 폼에서 읽어 `_web` 이다.
RESV_JS = _web("resv.js")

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
# 않고 그대로 `f.src` 에 쓴다(`:` 로 시작하는 사내 주소만 호스트를 붙인다). 표는 단추에 없다 — 팀 서버가
# 사외 iframe 이동을 표 주소로 302 한다.
#
# **이 조각은 화면 xml 블롭에서만 싣는다**(`BLAME_JS` 와 같은 자리) — `ui.page` 가
# 실어 나르는 전역 층에 올리면 이 문자열이 온 사이트 HTML 에 그대로 박힌다.
SCREENPREV_JS = _web("screenprev.js")

# `/show/` 대리 문서의 대역 스크립트(이슈 #20059 판 2, 설계 4.6) — 격리 문서가 못 쓰는 쿠키·저장소를 흉내 내고 절대 주소를
# 표가 든 앞부분으로 바꾼다. `showproxy.inject_shim` 이 HTML 문서의 `<head>` 첫 자리에 인라인으로 넣는다(셸 번들에 올리지 않는다).
SHOWSHIM_JS = _web("showshim.js")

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

# 화면 마킹(이슈 #1120, #1113 설계 §9.5) — 토글(`.topmark` — 크롬 화면에서는 감춰 두고 화면 보내기 창과 `m` 이 켠다, #20110)을 켜면 고칠 자리를 콕 찍어
# 메모와 함께 인박스 「화면 마킹」 묶음에 담는다(`POST /inbox/mark`). 구석 알약 「마킹 N」은
# `GET /inbox/mark` 로 채운다. 캡처는 찍지 않는다 — 선택자·뷰포트만 담고, 발사된 세션이
# `capture shot` 으로 같은 자리를 다시 찍는다(D7 ①).
MARK_JS = _web("mark.js")

# 지금 보이는 화면을 브라우저에서 JPEG 로 굽는다(이슈 #20110) — `window.wdBake(opt)`. 입력칸 값은 가린다.
BAKE_JS = _web("bake.js")
# 화면 보내기 창(이슈 #20110) — 찍은 화면과 글을 기술지원·이슈 세션·새 이슈로 보낸다(`window.wdScreenSend`). 굽기(`BAKE_JS`)와 한 자산이다.
SCREENSEND_JS = _web("screensend.js")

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
# 산다). 행 목록을 그리는 곳(issues.issue_rows 등)마다 스크립트가 실려 한
# 화면에 여러 번 실릴 수 있는데, window._rowmenu 가드로 리스너는 한 번만 선다. toggle 이벤트는
# 버블하지 않으므로 capture 로 받는다.
ROWMENU_JS = _web("rowmenu.js")

# 행 메뉴의 옮기기 넷(이슈 #780 spec 3d, WCAG 2.5.7) — 끌기 없이 순서를 바꾸는 길.
# /issues(필터 없음)와 /plan 이 같이 쓴다. 클릭은 REORDER_JS 가 받고, 구획 끝에서의
# disabled 는 메뉴가 열릴 때 계산한다. 표식이 data-mv 인 이유: `data-move` 는 옛 로드맵 끌기가 쓰던 이름이라 피했다.
# 화살표 아이콘은 폰트 subset 에 없어 글자로 쓴다.
MOVE_ITEMS = ('<button type="button" class="mi" data-mv="up">↑ 위로</button>'
              '<button type="button" class="mi" data-mv="down">↓ 아래로</button>'
              '<button type="button" class="mi" data-mv="top">↑ 맨 위로</button>'
              '<button type="button" class="mi" data-mv="bottom">↓ 맨 아래로</button>')

# 이슈 드래그 — [data-reorder] 컨테이너가 있는 화면(필터 없는 /issues·/plan)
# 에서만 발화한다. HTML5 Drag&Drop API 가 아니라 pointer events 로 구현한
# 이유: 표준 API 는 터치에서 안 뜬다(폰이 주 사용처). touch-action:none 은
# 손잡이(.drag-h)에만 걸려 있어 목록의 손가락 스크롤은 산다.
#
# **두 가지를 한 제출로 묶는다**(이슈 #138): ① 순서(rank) ② 놓인 **구획**이
# 말하는 상태 전이. 구획은 컨테이너 안 `.sect[data-sect]` 소제목이 가르고,
# 완료만 컨테이너 밖 「완료」 줄(`[data-drop=done]`, 이슈 #2344 판단 35 — 완료 행은 싣지
# 않고 만든 순 「끝남」으로 넘긴다)이다. 그래서 이 스크립트는 **두 컨테이너를
# 오가는 드래그**를 다룬다. 구획이 없는 화면(/plan)은 `to` 없이 순서만 보낸다
# — 옛 계약 그대로다.
#
# 보내는 것: `ids`(rank 컨테이너의 data-rid 순서 전체 → rank 1..N) + 구획이
# 바뀌었을 때만 `to`(구획 키) · `sid`. **rid 와 sid 는 다를 수 있다** — 접힌
# 사슬의 행은 rid=사슬 시작(rank 가 사는 자리), sid=표시 행 자신(전이 대상,
# 한 탭 완료 버튼과 같은 이슈)이다. 하나로 뭉치면 사슬의 순번이 말단으로
# 새거나 전이가 엉뚱한 판에 걸린다.
#
# 순서도 구획도 안 바뀐 드롭(제자리 탭)은 보내지 않는다 — 무의미한 쓰기가
# 3-writer DB 락 창을 넓힌다. 실패는 알리고 새로고침한다: DOM 은 이미 새
# 자리인데 저장이 안 됐으면 화면과 DB 가 어긋난 채 성공처럼 보인다(조용한
# 실패 금지). 성공 판정은 상태코드 + 본문 'ok' 문자열 — 이 앱은 오류도 200
# HTML 로 내는 관례가 있어 r.ok 만으론 부족하다(issues.handle_reorder 계약).
# **409 + 본문 'confirm:' 은 거절이 아니라 되물음**이다(완료 드래그의 결정
# 승계 게이트) — 사람이 확인하면 confirm=1 로 같은 제출을 다시 보낸다.
# 상태가 바뀐 제출만 reload 한다: 구획 수·뱃지·「완료」 줄의 수가 통째로 달라져
# 옮긴 행만 남겨 두면 화면이 낡은 채 거짓말을 한다.
#
# capture 는 손잡이가 아니라 **list**(안정 노드)에 건다 — insertBefore 가 행을
# reparent 하면 capture 대상이 트리에서 빠지는 순간 capture 를 푸는 엔진이
# 있어, 목록 밖(하단 nav 등)에서 손을 떼면 drop 미발화 → DOM 만 새 순서인
# 조용한 어긋남이 된다(리뷰 I2). 같은 이유로 drop 은 window 레벨에도 건다.
# 행이 「완료」 줄 안의 빈 .rows 로 넘어가도 capture 는 list 에 남아 그대로 산다.
# pointerId 대조는 두 번째 손가락 방어 — 드래그 중 다른 pointerdown 이 상태를
# 덮어쓰거나 무관한 pointerup 이 반쯤 끌린 순서를 조기 커밋하면 안 된다.
#
# 가장자리 자동 스크롤이 있다: 「완료」 줄은 목록 맨 아래라 폰 한 화면에 미결
# 구획과 함께 안 들어온다. 스크롤 중에도 마지막 좌표로 자리를 다시 잡는다 —
# 손가락이 멈춰 있으면 pointermove 가 안 오기 때문이다.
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
               zdef=1.0, sync=False, wheel="always", label=""):
    """확대 도구 한 벌(＋－⟲) + `ZOOM_JS` 가 읽는 설정. 화면은 이걸 부르기만
    하면 휠·버튼이 함께 붙는다(**핀치는 안 붙는다** — 이슈 #145) — 설정을
    화면마다 손으로 쓰면 배율 범위가 조용히 갈린다.

    `wheel="ctrl"` 은 맨 휠을 확대로 안 쓴다 — 스크롤 상자가 화면 세로 면적의
    대부분을 덮는 화면에서 맨 휠 확대는 **페이지 스크롤을 막는다**(ZOOM_JS 의
    휠 절 주석).

    `label` 을 주면 테두리 아이콘 단추(`remove`·`add`·`restart_alt`) 셋을 그 글 이름표가 붙은 무리로 낸다 — 달력 「칸 크기」
    (이슈 #2308 판 3 판단 10·18: 채운 단추 0, 단추마다 `aria-label`·`title`). 단추 이름은 「<이름표> 좁히기·넓히기·되돌리기」다.
    없으면 종전 글리프 단추 그대로다(간트)."""
    head = (f'<span class="ztools" data-zoomer="{esc(name)}"'
            f' data-zvar="{esc(zvar)}" data-zwrap="{esc(wrap)}"'
            f' data-zmin="{zmin:g}" data-zmax="{zmax:g}" data-zdef="{zdef:g}"'
            f' data-zsync="{"1" if sync else "0"}"'
            f' data-zwheel="{esc(wheel)}"')
    if label:
        def btn(z, ic_html, word):
            name_ = f"{label} {word}"
            return (f'<a class="ob ib" href="#" data-zoom="{z}" title="{esc(name_)}" aria-label="{esc(name_)}">'
                    f'{ic_html}</a>')
        return (head + f' role="group" aria-label="{esc(label)}"><span class="zlab">{esc(label)}</span>'
                + btn("out", icon("remove"), "좁히기") + btn("in", icon("add"), "넓히기")
                + btn("reset", icon("restart_alt"), "되돌리기") + '</span>')
    return (head + '>'
            '<a class="btn" href="#" data-zoom="out" title="축소">－</a>'
            '<a class="btn" href="#" data-zoom="in" title="확대">＋</a>'
            '<a class="btn" href="#" data-zoom="reset" title="배율 초기화">'
            '⟲</a></span>')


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
NAV = (("/", "지금", "radar"), ("/issues", "작업", "folder_open"),
       ("/docs", "기록", "mic"), ("/inbox", "인박스", "inbox"),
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
    # 「지금」 그룹은 코어 둘(지금·맡길 거리)로 선다(이슈 #1228, 결정 9·10·61 — google 이 셋째로 더하던 오늘은 #2348 판 4 로 걷었다).
    # 플러그인을 끈 설치에서도 서브탭 「지금 · 맡길 거리」가 선다 — 판 1 D14 의 「서브탭 없는 옛 꼴」을 이 판이 바꾼다.
    "/": (("/", "지금", "radar"), ("/delegate", "맡길 거리", "outbox")),
    # /work 는 이슈 #354 에서 접었다 — Jira 폐기로 카드 절반이 죽어 되살리려면
    # 재설계이고, 워크트리는 머지 큐가 이미 본다.
    # /verdict(판정)도 접었다 — 세워 두고 회차 204건에 판정 클릭이 1건이었다.
    # 회차는 이슈 상세의 시간순 기록에 산다(timeline.py, 이슈 #1081).
    # 달력(`/calendar`)은 일정의 월·주·일 보기가 됐다(#2348 판 3) — 메뉴 칸이 없고 옛 주소는 `/plan` 으로 302 한다.
    # 일정은 대화 바로 뒤 셋째 칸이다.
    # 첫 칸은 이슈다 — 맨 `/issues`(차례별), `?view=list`(상태별), `?view=chains`(사슬, 이슈 #1956)가 한 화면의 세 보기다(spec 1113 §4.6, D4).
    # 아이콘 `sync` 는 차례별 보기가 맨 주소일 때(이슈 #1082) 붙은 것을 그대로 둔다. 머지 큐(`/merge`) 항목은
    # 남긴다 — 보기 칩에서 뺀 것이 데스크톱에서 가는 길이고, g 묶음 키와 test_keys 의 화면 전수 대조가 건다.
    # 세션 목록(`/sessions`)은 서브탭 칸이 없다(이슈 #2417 판단 3·28) — #2348 이 둘째 칸 「대화」로 세웠던 자리를 걷었다.
    # 대화 찾기·열기는 이슈 목록 행에서 하고, 세션 목록은 「도구 모두」에 「세션」으로만 선다(아래 `DRAWER_EXTRA`).
    "/issues": (("/issues", "이슈", "sync"),
                ("/plan", "일정", "schedule"),
                # /decisions(결정)는 일정 뒤·머지 큐 앞이다(이슈 #404) — 결정은
                # 사람이 답해야 다음이 있는 **입구**다. 짝이 된 출구(판정
                # `/verdict`)는 이슈 #442 로 접혔지만 이 자리는 안 옮긴다 —
                # 남은 인접 계약(merge-code)이 그대로다.
                ("/decisions", "결정", "call_split"),
                ("/merge", "머지 큐", "account_tree"),
                # 관전(`/live`)은 **코드 바로 뒤**다. 인접 계약이 이미 자리를
                # 정해 둔다 — 머지 큐·코드(판정이 접히며 머지 큐의 짝이 코드로
                # 옮겨졌다, test_codeview). 관전은 코드를 읽는 화면이라 그 옆이
                # 맞고, 그 쌍 사이에 끼우면 계약이 깨진다.
                # 아이콘 `difference` — 행 동작 「터미널」의 `terminal` 과 갈랐다. 브랜치 바로가기 「코드」와 같은
                # 아이콘이다(이슈 #1119, spec 1113 §4.5 규칙 4·§4.7 4 — 아이콘 하나는 뜻 하나).
                ("/code", "코드", "difference"),
                ("/live", "관전", "remove_red_eye"),
                # DB 플러그인은 `after="/live"` 로 관전 뒤에 든다.
                # 프로젝트(`/projects`)는 메뉴 칸이 없다(이슈 #2348 판 2) — 검색 창과 상세 머리로 들어간다. 주소는 살고
                # 켜짐 묶음은 아래 `GROUP` 이 따로 쥔다. 최근 처리(`/recent`)는 처리된 순으로 흡수됐다(`console.ABSORBED`).
                # 로드맵(`/roadmap`)은 걷혔다(#2348 판 3, U1) — 옛 주소는 `/issues` 로 302 한다.
                ),
    # AI 세션·메모는 이슈 #354 에서 각각 판정·인박스로 흡수됐다. 회의록(`/meetings`)은
    # 플러그인 메뉴로 맨 앞에 든다(판 E) — 끈 설치에서는 하단 탭 「기록」이 `/docs` 로 간다.
    "/docs": (("/docs", "문서", "description"),),
    # 인박스 그룹 — 알림·비서가 그 밑으로 온다(비서는 하단탭에서 내려왔다). 비서(`/assist`)는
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
    "/": "h",
    # 맡길 거리(#1228) — 소문자는 다 찼다(아래 `/sessions` 주석) — 1급 칸 순서 숫자
    "/delegate": "2",
    "/issues": "i", "/plan": "p",
    "/decisions": "u", "/merge": "m",
    "/code": "v", "/live": "w",
    # 세션 목록(#1024)은 `.` — 소문자는 다 찼다(EXT_HOTKEY_DEFAULTS 가 j·k·x, 플러그인이 e·q·t).
    "/sessions": ".",
    # 프로젝트·최근 처리가 메뉴에서 빠지며 놓은 `o`·`a` 는 다른 칸에 다시 주지 않는다(이슈 #2348 판 2).
    # 달력·로드맵이 빠지며 놓은 `c`·`r` 도 그렇다(이슈 #2348 판 3).
    "/docs": "d",
    # 할 일(#1478)은 `3` — 소문자는 다 찼다(사이트 바로가기가 k 를 쓴다). 인박스 묶음의 셋째 칸이다.
    "/inbox": "n", "/notifications": "l", "/todos": "3",
    # 보관 현황(#2325)은 `4` — 소문자는 다 찼다(위 `/sessions` 주석).
    "/infra": "f", "/batch": "b", "/retention": "4",
    # 대시보드(#2386)는 `5` — 소문자는 다 찼다(위 `/sessions` 주석).
    "/dashboard": "5",
    # 저장소(#20028)는 `6` — 소문자는 다 찼다(위 `/sessions` 주석).
    "/repos": "6",
    # 보여 주는 화면(#20059)은 `0` — 소문자는 다 찼고(위 `/sessions` 주석) `7`·`8`·`9` 는 시험이 안 쓰는 글자로 쥐고 있다.
    "/show": "0",
    "/settings": ",", "/keys": "y",
}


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


def bind_request_hotkeys(mapping, on=True, promo=True):
    """이 요청(스레드)이 보는 단축키를 사람 몫으로 덮는다 — 팀 모드는 단축키가 사람마다라 프로세스 캐시 하나로는
    못 담는다. 요청이 끝나면 `clear_request_hotkeys`. 개인 모드는 이 길을 안 탄다(프로세스 캐시 그대로)."""
    _REQ.hk = {"map": dict(mapping), "on": bool(on), "promo": bool(promo)}


def clear_request_hotkeys():
    _REQ.hk = None


def set_hotkeys(mapping, on=True, promo=True):
    global _HK
    _HK = {"map": dict(mapping), "on": bool(on), "promo": bool(promo)}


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


# 칸 모드 질의 이름(이슈 #20088). `slot` 이 아니다 — home 플러그인의 `slot-down`·`edgesquare-restart-slot` 이 `slot`(JVM 슬롯
# 번호)을 `/confirm`·`/op` 매개변수로 쓴다. console 들머리가 읽고 라우팅 전에 떼어 낸다(라우트는 이 키를 못 본다).
SLOT_PARAM = "wdslot"


def set_slot(on):
    """칸 모드(이슈 #20088) — 한 창 여러 칸 셸의 칸(iframe) 안 문서. 쿼리 `wdslot=1` 이 켠다. console 의 do_GET/do_POST 가
    `set_chrome` 옆에서 요청마다 덮어쓴다(기본 끔 — 스레드가 재사용돼도 앞 요청의 값이 안 남는다)."""
    _REQ.slot = bool(on)


def slot_on():
    """칸 모드인가 — 요청 밖이면 False."""
    return getattr(_REQ, "slot", False)


def set_desk_boot(on):
    """첫 진입 갈아타기 부트(`web/deskboot.js`)를 이 화면 머리에 실을지(이슈 #20088 판단 35). 서버가 요청 머리로 정한다
    (`desk.boot_wanted` — 쿠키 없음·`Sec-CH-UA-Mobile: ?0`·사외 길 아님). 폰·사외 길·힌트 없는 요청은 끔이라 바이트가 그대로다."""
    _REQ.desk_boot = bool(on)


def desk_boot_on():
    return getattr(_REQ, "desk_boot", False)


def set_request_path(path):
    """요청 주소의 경로(접두 뗀 콘솔 안 경로, 질의 없음) — console 의 do_GET/do_POST 가 요청마다 심는다(스레드가 재사용돼도
    앞 요청 값이 안 남게 늘 덮어쓴다). 서브탭 `aria-current` 가 「이 쪽」과 「이 쪽이 든 자리」를 가르는 데 쓴다(`_subchip`)."""
    _REQ.path = path


def request_path():
    """`set_request_path` 가 심은 경로 — 요청 밖이면 None."""
    return getattr(_REQ, "path", None)


def chrome_on():
    return getattr(_REQ, "chrome", True)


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
    접두가 비면 빈 문자열이라 개인 모드의 `<head>` 는 종전과 글자 하나까지 같다(JS 는 `window.WD_BASE || ''`)."""
    b = config.base_path()
    if not b:
        return ""
    return f'<meta name="wd-base" content="{esc(b)}"><script>window.WD_BASE={json.dumps(b)};</script>'


def esc(v):
    """어떤 값이든 문자열로 만든 뒤 이스케이프한다.

    렌더 함수에 들어오는 값은 원격 JSON에서 온 것이라 타입을 믿을 수 없다 —
    dict/list/None 이 와도 화면이 깨지지 않게 str() 을 먼저 씌운다."""
    return html.escape(str(v))


# 글 속 주소(이슈 #1498 §5.2) — 괄호·꺾쇠·따옴표·낫표는 주소에 안 넣고, 끝의 `.,;:` 는 문장부호라 뗀다
# (`batch._DETAIL_URL_RE` 와 같은 규칙에 낫표만 더했다 — 「https://…」 의 `」` 가 깨진 링크가 됐다).
# 한글(가-힣·ㄱ-ㆎ)에서도 끊는다(이슈 #1641) — `…/nsightui-manager에서` 의 조사가 주소에 붙었다. 주소 속 한글은
# 퍼센트 인코딩(`%ED%95%9C`)으로 적히니 맨 한글은 주소 밖 글이다.
_URL_RE = re.compile(r"https?://[^\s<>\"'()「」`가-힣ㄱ-ㆎ]*[^\s<>\"'()「」`가-힣ㄱ-ㆎ.,;:]")


def esc_links(v, path_href=None):
    """`esc` 한 글에서 `https?://` 주소만 새 창 링크로 감싼다. 스킴은 둘뿐이라 `javascript:` 는 글자로 남는다.

    원문에서 주소를 찾고 조각마다 `esc` 를 씌운다 — 이스케이프된 글에서 찾으면 `&quot;` 의 `;` 가 주소 끝에 붙는다.
    결과는 「esc 한 뒤 감싼」 것과 같다. `<summary>`·`<button>` 안에는 쓰지 마라(누르면 접이·답이 먼저 받는다).

    `path_href`(이슈 #1638)를 주면 주소 밖 조각에서 파일 경로 후보(`_PATH_RE`)도 찾아 `path_href(경로, 줄)` 에
    묻는다 — 주소(접두까지 붙은 콘솔 안 주소)를 돌려주면 원문 그대로를 새 창 링크로, None 이면 글자로 둔다. 이 모듈은
    경로가 실재하는지 모른다(순수 계층) — 판정은 `textlinks` 몫이다. 안 주면 출력이 종전과 글자 하나까지 같다."""
    t = "" if v is None else str(v)
    out, at = [], 0
    for m in _URL_RE.finditer(t):
        out.append(_esc_paths(t[at:m.start()], path_href))
        abs_url = esc(m.group(0))   # 늘 `https?://` 절대 주소라 접두(`base()`)를 안 붙인다
        out.append(f'<a href="{abs_url}" target="_blank" rel="noopener">{abs_url}</a>')
        at = m.end()
    out.append(_esc_paths(t[at:], path_href))
    return "".join(out)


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
_PATH_RE = re.compile(
    r"(?<![\w.\-+@/~:%=&#?\\])"
    rf"(?:(?P<p>(?:~|/{_PATH_CH}+)/(?:[\w.,\-+@/]*[\w\-+@/])?"
    rf"|{_PATH_CH}+(?:,{_PATH_CH}+)*/(?:[\w.,\-+@/]*[\w\-+@/])?)"
    r"(?::(?P<l>[0-9]{1,7})(?:-[0-9]{1,7})?)?"
    r"|(?P<b>[\w\-+@]+(?:\.[\w\-+@]+)*\.[A-Za-z][A-Za-z0-9]{0,9}):(?P<bl>[0-9]{1,7})(?:-[0-9]{1,7})?(?![\w/:]))")
# 경로 끝에 붙은 한글 조사(`docs/a.md를`) — ASCII 로 끝나는 앞부분으로 한 번 더 묻는다.
_PATH_TAIL_RE = re.compile(r"^(.*[\x21-\x7e])[^\x00-\x7f]+$", re.S)


def _esc_paths(t, path_href):
    """주소 밖 조각 하나 — 경로 후보를 링크로, 나머지는 `esc`. `path_href` 가 없으면 `esc(t)` 그대로다."""
    if path_href is None or ("/" not in t and ":" not in t):
        return esc(t)
    out, at = [], 0
    for m in _PATH_RE.finditer(t):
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


def link_html(escaped_html, path_href=None):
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
                out.append(esc_links(html.unescape(bit), path_href))
    return "".join(out)


# 이슈 참조 한 벌(이슈 #715). 대괄호형 `[#704]`·`[#90,#92]`·`[#97][Matrix]` 와
# 맨 `#714` 를 함께 잡는다. 맨 형태 앞의 lookbehind 가 이 규칙의 급소다 —
# 앞이 영숫자면 `a#12`·`2026#12` 같은 글자를, 앞이 `&` 면 HTML 엔티티
# `&#39;`(이스케이프된 본문엔 흔하다)를 이슈 번호로 잘못 읽는다.
_ISSUE_REF_RE = re.compile(r"\[#(\d+(?:,#?\d+)*)\]|(?<![0-9A-Za-z&])#(\d+)")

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


def icon(name, fill=False):
    """MSR 아이콘 한 개. name 은 ligature 이름 — subset 폰트에 없는 이름은
    글자 그대로 노출된다. 보유 목록은 assets/msr-icons.txt, 늘리려면
    bin/regen-msr-subset.

    `aria-hidden` 을 단다(이슈 #1116) — ligature 글자가 단추 이름에 섞여 「play_circle 띄우기」로
    읽혔다. 글 없는 아이콘 단추는 그래서 `aria-label` 을 따로 달아야 이름이 선다."""
    cls = "msr msr--fill" if fill else "msr"
    return f'<span class="{cls}" aria-hidden="true">{esc(name)}</span>'


def group_root(gpath):
    """하단 탭이 데려가는 곳 — 그 그룹 서브탭의 첫 칸(판 E). 플러그인이 맨 앞에 넣은 화면이면
    그 화면이다. 서브탭이 없는 그룹은 제 경로다."""
    items = SUBNAV.get(gpath)
    return items[0][0] if items else gpath


def nav(active):
    """하단 탭. 하위 경로(/ai 등)를 보고 있어도 그 그룹 탭(기록)이 켜진다. 개인 접힌 메뉴는 `_team_nav`
    (이슈 #1346·#1647)."""
    if folded():
        return _team_nav(active)
    cur = GROUP.get(active, active)
    items = "".join(
        f'<a href="{esc(addr(group_root(path)))}" class="{"on" if path == cur else ""}">'
        f'<span class="ic msr">{esc(ic)}</span>{esc(label)}</a>'
        for path, label, ic in NAV)
    return f"<nav>{items}</nav>"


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
    if any(active == p for items in DRAWER_EXTRA.values() for p, _l, _ic in items):
        return NOSUB
    if folded():
        return _team_subnav(active)
    group = GROUP.get(active)
    items = SUBNAV.get(group, ())
    if not items:
        return ""
    # 아이콘 열은 안 그린다 — 칩 띠는 글자만으로 서는 좁은 줄이고, 아이콘이
    # 필요한 곳은 드로어·레일·시트다(이슈 #522).
    out = "".join(_subchip(path, label, active) for path, label, _ic in items)
    # `data-subnav` 는 묶음 경로(주소가 아니라 이름 — 접두를 붙이지 않는다). 폰 「지금」 서브탭 넘기기(web/swipe.js, 이슈 #1229)가
    # `"/"` 줄의 이웃 칩 주소를 읽는다 — 폰에서도 이 줄이 밑줄 탭 한 줄로 보인다(이슈 #2308 판단 15).
    return f'<div class="chips" data-subnav="{esc(group)}">{out}</div>'


# 드로어 꼬리에 싣는 추가 화면(이슈 #140) — 하단 탭·서브탭엔 없지만 드로어의 "전 화면" 계약엔 들어야 하는 경로.
#
# 지금은 세션 목록(`/sessions`, 이슈 #1024)과 그 옆 「보여 주는 화면」(`/show`, 이슈 #20059) 둘이다. 두 화면은 「도구 모두」
# 전용이다 — 서브탭 칸이 없고(이슈 #2417 판단 3·28, #2348 이 세웠던 둘째 칸 「대화」를 걷었다) 첫 단계로도 못 고른다(아래
# `NO_FIRST_TIER`).
#
# 서브탭에 있는 경로를 여기 겹쳐 두지 마라 — 한 경로에
# 하드코딩 라벨이 둘이 되고 **지는 쪽(여기)이 화면에 안 보이는데**, 그 어긋남이 한 번 드로어 그물을 깨뜨렸다
# (SUBNAV "머지큐" vs 여기 "머지 큐", #130). 겹침 dedupe 와 서브탭 없는 그룹의 입구 계약은 test_menu 가 픽스처로 잰다.
DRAWER_EXTRA = {"/issues": (("/sessions", "세션", "hourglass_top"), ("/show", "보여 주는 화면", "image"))}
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


def _menu_plan(items):
    """검사를 마친 (SUBNAV 사본, 단축키 공장값 사본, 넣을 항목). 안 되면 ValueError(사유)."""
    import hotkeys as _hk        # hotkeys 가 ui 를 import 한다 — 모듈 머리에 두면 순환이다
    subnav, keys, taken, todo = dict(SUBNAV), dict(HOTKEY_DEFAULTS), set(GROUP), []
    nav_rows = {row[0]: row for row in NAV}
    for it in items:
        row = (it.path, it.label, it.icon)
        if row in subnav.get(it.group, ()) and keys.get(it.path) == it.hotkey:
            continue
        where = f"메뉴 {it.path!r}"
        if it.group not in subnav and it.group in nav_rows:
            # 서브탭 없는 NAV 그룹(`/` 지금)에 플러그인이 줄을 넣으면 그룹 대표 줄을 먼저 세운다(이슈 #1214
            # D14) — 그래야 서브탭이 「지금 · <플러그인 줄>」로 서고, 플러그인을 끈 설치의 메뉴는 옛 꼴 그대로다.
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
        if (not _hk.HK_RE.match(it.hotkey or "") or it.hotkey in keys.values()
                or it.hotkey in EXT_HOTKEY_DEFAULTS.values()):
            raise ValueError(f"{where}: 단축키 {it.hotkey!r} 는 허용 밖이거나 이미 쓰인다")
        rows.insert(0 if it.after is None else paths.index(it.after) + 1, row)   # None = 맨 앞(판 E)
        subnav[it.group] = tuple(rows)
        keys[it.path] = it.hotkey
        taken.add(it.path)
        todo.append(it)
    return subnav, keys, todo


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
    if todo:
        cur = hotkeys()
        used = set(cur.values())
        set_hotkeys({**cur, **{it.path: it.hotkey for it in todo if it.hotkey not in used}},
                    hotkeys_on(), hotkeys_promo())

# 외부 바로가기(이슈 #189 9항) — 콘솔 밖에 사는 도구. NAV·SUBNAV 에 안 넣는 이유: 저 둘은 콘솔
# **화면**의 SOT 라(GROUP·active 칩·dedupe 그물이 전부 그 전제) 외부 URL 을 섞으면 그 계약이
# 흐려진다. 드로어 말미에 절 하나로만 선다.
#
# 링크는 두 곳에서 온다(이슈 #1051, 결정 1049.11). site.toml `[[links]]`(`config.SITE_LINKS`)가
# 먼저 서고, 켠 플러그인이 `reg.link` 로 낸 것이 등록 순서대로 뒤에 붙는다(`add_ext_links`).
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
        if hk and (not HK_RE.match(hk) or hk in keys.values() or hk in HOTKEY_DEFAULTS.values()):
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


def _check_site_links():
    """site.toml 바로가기를 화면 글자와 서로에 대해 잰다 — 겹치면 기동 거부(조용한 폴백 금지). 팀 서버 관리 줄이 그 뒤에 선다."""
    try:
        links, keys, _todo = _link_plan(list(config.SITE_LINKS) + _team_link())
    except ValueError as e:
        raise config.sitecfg.SiteError(
            f"site.toml 의 [[links]] — {config.sitecfg.site_path()}: {e}") from None
    EXT_LINKS[:] = links
    EXT_HOTKEY_DEFAULTS.update(keys)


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
    return (f'<a class="{cls}{on}" href="{esc(addr(path))}"{hk_attr}>'
            f'{ic_html}{esc(label)}</a>')


def drawer_items(gpath, glabel, gic=""):
    """한 그룹 아래 서는 항목 [(경로, 라벨, 아이콘)] — SUBNAV + DRAWER_EXTRA(서브탭에 이미 선 경로는 접힌다).

    **드로어와 `hotkeys.screens()` 가 이 하나를 같이 쓴다**(이슈 #412 M4).
    갈라 두면 `/keys` 의 칸 목록과 레일이 다른 모집단을 갖는다 — `/dev` 를
    DRAWER_EXTRA 로 올렸을 때 실제로 그랬다: 레일엔 서는데 등재표엔 없어
    `g` 배지가 그 한 줄만 비었다(독립 리뷰 Important 5).

    `gic` 는 서브탭 없는 그룹의 대표 항목이 쓸 아이콘이다(이슈 #522) — 안 주면
    빈 문자열이라 `_ditem` 이 아이콘 없이 그린다(종전과 같은 출력)."""
    items = list(SUBNAV.get(gpath, ()))
    if not items and DRAWER_EXTRA.get(gpath):
        # 서브탭 없는 그룹에 추가 화면이 붙으면 그룹 대표도 절 안에 선다 —
        # extra 를 여기서 안 합치면 "전 화면 수록" 계약 함수가 항목을
        # 무증상으로 버린다(독립 리뷰 I-2).
        items = [(gpath, glabel, gic)]
    seen = {p for p, _l, _i in items}
    return items + [x for x in DRAWER_EXTRA.get(gpath, ()) if x[0] not in seen]


def drawer(active):
    """전 화면 드로어(이슈 #140) — 좌상단 메뉴가 여는 본체.

    항목은 NAV·SUBNAV 를 **그대로 순회**해 만든다(+DRAWER_EXTRA). 별도 목록을
    들면 ESQD-141("두 곳에 나열된 순서가 갈리면 손가락 기억이 어긋난다")이
    재발한다 — 새 화면을 SUBNAV 에 올리면 드로어에는 저절로 실린다. 검색은
    어느 그룹에도 안 속하므로(이슈 #68 1항) 맨 끝에 홀로 선다.

    내 메뉴에 서는 칸이 있으면(`folded()`, 이슈 #1647) `_team_drawer` 가 같은 모집단을 첫 단계로 접어 그린다
    (이름은 이 그림을 처음 지은 팀 메뉴 이슈 #1346 에서 왔다)."""
    if folded():
        return _team_drawer(active)
    out = []
    for gpath, glabel, gic in NAV:
        items = drawer_items(gpath, glabel, gic)
        if not items:
            # 서브탭도 추가 화면도 없는 그룹은 소제목 없이 링크 하나
            out.append(_ditem(gpath, glabel, active, ic=gic))
            continue
        # 절 머리에 그룹 경로를 실어 둔다(이슈 #522) — 폰 시트가 이 DOM 을 읽어
        # 그룹별 항목을 모으기 때문이다(별도 목록을 두면 ESQD-141 재발).
        # **그룹의 라벨·아이콘은 여기 안 싣는다** — 하단 탭(`nav a`)이 이미 같은
        # 값을 그리고 있고(둘 다 `NAV` 가 SOT), 안 읽는 속성을 남기면 다음 사람이
        # 그게 계약인 줄 안다. `data-g` 없는 절(바로가기)은 그룹이 아니다.
        # `data-g` 는 하단 탭의 href(`group_root`)다 — 시트는 하단 탭 href 로 그룹을 세운다(판 E).
        out.append(f'<div class="dsect" data-g="{esc(addr(group_root(gpath)))}">'
                   f'{icon(gic)} {esc(glabel)}</div>')
        # 하위 항목도 아이콘을 단다 — 시트의 2열 목록이 이 아이콘을 그대로 쓴다.
        out.extend(_ditem(p, lb, active, ic=ic, sub=True) for p, lb, ic in items)
    out.append(_ditem("/search", "검색", active, ic="search"))
    # 외부 바로가기 — 새 탭으로 연다(콘솔을 떠나는 링크라 현재 화면을 잃지
    # 않게). active 표시는 없다: 외부 URL 은 콘솔 경로가 아니다. 아이콘은
    # subset 보유분(assets/msr-icons.txt)에서 고른다 — open_in_new 는 없다.
    # 링크가 하나도 없으면(사이트 설정도 플러그인 등록도 없는 설치) 머리도 안 그린다.
    if EXT_LINKS:
        out.append(f'<div class="dsect">{icon("arrow_right_alt")} 바로가기</div>')
    # `data-hk`(이슈 #1015) — KEYS_JS 의 chord 가 이 속성으로 찾고, target=_blank 를
    # 보고 새 탭으로 연다. 레일 배지도 화면 줄과 같은 규칙으로 선다.
    hk = hotkeys() if hotkeys_on() else {}
    for lid, label, url in EXT_LINKS:
        ch = hk.get(ext_key(lid), "")
        hk_attr = f' data-hk="{esc(ch)}"' if ch else ""
        out.append(f'<a class="ditem sub" href="{esc(addr(url))}" target="_blank" '
                   f'rel="noopener"{hk_attr}>{esc(label)}</a>')
    return _drawer_wrap(out)


def _drawer_wrap(out):
    """드로어 껍데기(스크림·머리·접기 손잡이) 안에 항목 HTML 목록 `out` 을 싣는다 — 개인·팀 드로어가 같이 쓴다. 끝의 스크립트가 메뉴
    숫자를 붙인다(이슈 #20115)."""
    return ('<label class="scrim" for="mtog" aria-label="메뉴 닫기"></label>'
            '<aside class="drawer">'
            f'<div class="dhead"><b>{esc(brand())}</b>'
            # 접기 손잡이(#717 눈 게이트 1) — 1180px+ 레일에서만 보인다(`.dfold` 기본
            # display:none). 아이콘 둘을 함께 싣고 CSS 가 상태에 따라 하나만 그린다:
            # 펼침엔 arrow_back(접는다), 접힘엔 menu(펼친다). subset 폰트에 chevron 이
            # 없어 이 둘이다(없는 이름은 글자로 노출된다). 상태는 `html.navfold` +
            # localStorage `wd.navfold`(B=1: 브라우저에 기억, 모든 화면) — NAVFOLD_JS.
            f'<button class="dfold" type="button" aria-label="메뉴 접기" '
            f'title="메뉴 접기·펼치기 (이 브라우저에 기억)">'
            f'{icon("arrow_back")}{icon("menu")}</button>'
            f'<label class="dclose" for="mtog" aria-label="메뉴 닫기">'
            f'{icon("close")}</label></div>'
            f'{"".join(out)}{_rail_foot()}</aside><script src="{addr(MENUCNT_JS_URL)}"></script>')


def _rail_foot():
    """레일 맨 아래 한 줄(#2345 판단 20·28·43) — 켬은 「이 화면 단축키 ?」(keys.js 가 누름을 받아 `?` 겹침을 연다,
    스크립트가 없으면 링크대로 `/keys`), 끔은 같은 자리가 「단축키 꺼짐 — 켜기」(단축키 화면으로 — 끄면 입구째 사라져
    돌아갈 길이 없던 r1 을 고쳤다). `ditem` 클래스를 쓰지 않는다 — 글자 표·표지·폰 시트가 `a.ditem` 을 화면 칸으로 센다.
    1180px 레일에만 선다(`.drfoot` 기본 display:none, 폰 드로어엔 없다 — 판단 29). 접힌 레일은 아이콘만이라 끔 줄도
    툴팁이 이름을 잇는다(시안 글 「단축키 화면에서 켠다」)."""
    if hotkeys_on():
        return (f'<a class="drfoot" href="{esc(url("/keys"))}" data-wd-help{tip("이 화면 단축키")}>{icon("keyboard")}'
                '<span class="lb">이 화면 단축키</span><kbd>?</kbd></a>')
    return (f'<a class="drfoot off" href="{esc(url("/keys"))}"{tip("단축키 화면에서 켠다")}>{icon("keyboard")}'
            '<span class="lb">단축키 꺼짐 — 켜기</span></a>')


def compose_hint(verb, own_send=False):
    """글 칸 아래 안내 줄(#2345 판단 25) — `data-wd-compose` 칸 셋(작업 흐름·이슈 상세·대화 면)의 폼 안에 둔다. 칸 밖이면
    「r 로 여기 쓰기」(단축키 켬일 때만 — `r` 은 키 자산이 받는다), 쓰는 중이면(`form:focus-within`) 「Ctrl Enter {verb} ·
    Esc 칸에서 나가기」. Ctrl Enter 보내기도 키 자산(`keys.js`)이 받아 끄면 먹지 않으므로 끔이면 Esc 만 적는다(Esc 복귀는
    늘 실리는 `kbdbase.js` 몫 — 판단 28). 칸이 Ctrl Enter 를 제 스크립트로 받으면(`own_send` — 대화 면은 `sessionchat.js`)
    끔에도 적는다. 어느 쪽이 보일지는 CSS 가 가른다. 폰(`pointer:coarse`)엔 없다(판단 29). 읽는 이름은 칸과 단추가 이미
    가지므로 `aria-hidden`."""
    on = hotkeys_on()
    out = '<span class="ch-out"><kbd>r</kbd> 로 여기 쓰기</span>' if on else ""
    send = f'<kbd>Ctrl</kbd><kbd>Enter</kbd> {esc(verb)} · ' if on or own_send else ""
    return (f'<span class="cmphint" aria-hidden="true">{out}'
            f'<span class="ch-in">{send}<kbd>Esc</kbd> 칸에서 나가기</span></span>')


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
    파생하므로 manifest 도 다시 지어 `MANIFEST`·`MANIFEST_URL` 을 갈아 끼운다(설계 6.5). 옛 manifest 자산은 지우지
    않는다 — 이미 그린 화면과 배포 게이트(`bin/deploy-console`)가 옛 주소를 두드린다."""
    global _MINE, MANIFEST, MANIFEST_URL
    _MINE = tuple(dict.fromkeys(p for p in paths if isinstance(p, str)))
    MANIFEST = manifest(config.BASE_PATH)
    MANIFEST_URL = _register_manifest(MANIFEST)
    with _PREFIX_LOCK:
        _PREFIX_ASSETS.clear()      # 사외 접두의 manifest 도 내 메뉴에서 파생한다 — 다음에 부를 때 다시 짓는다(설계 3.8)


def first_tier():
    """첫 단계 경로 — 내 메뉴 캐시(`_MINE`, 이슈 #1647 — 빈 튜플이면 지금 메뉴와 같다)에서 `NO_FIRST_TIER` 를 뺀 것
    (차례 유지, 이슈 #2417 판단 3). 캐시 자체는 저장값 그대로 둔다."""
    return tuple(p for p in _MINE if p not in NO_FIRST_TIER)


# 첫 화면(이슈 #20010) — 내 메뉴 고치기 화면에서 따로 고른 경로. 빈 값은 고르지 않음(지금 화면). 정본은 `setting` 표의
# `menu.home` 한 행이고 `mymenu.py` 가 기동·저장 때 `set_home` 으로 갈아 끼운다(`_MINE` 과 같은 사정의 프로세스 캐시).
_HOME = ""


def set_home(path):
    global _HOME
    _HOME = path if isinstance(path, str) else ""


def home_path():
    """첫 화면 — 관제소 주소(`/`)를 바깥에서 열 때(주소창·홈 화면 앱) 보낼 화면. 고른 화면이 내 메뉴에 서 있을 때만 그
    화면이고(꺼진 플러그인 화면·내 메뉴에서 빠진 화면은 서지 않는다), 아니면 `/`(지금)다."""
    if _HOME and _HOME in {p for p, _l, _i in _mine_first()}:
        return _HOME
    return "/"


def _fold_rows():
    """(묶음 행, 경로→칸) — 「도구 모두」의 모집단. 묶음 행은 `NAV` 순서의 (그룹 경로, 라벨, 아이콘, [칸…])이고, 칸은
    `drawer_items`(서브탭 없는 묶음은 대표 칸 하나)다. `hotkeys.screens()` 와 모집단이 같다."""
    rows = [(gpath, glabel, gic, drawer_items(gpath, glabel, gic) or [(gpath, glabel, gic)])
            for gpath, glabel, gic in NAV]
    by_path = {p: (p, lb, ic) for _g, _l, _i, items in rows for p, lb, ic in items}
    return rows, by_path


def menu_groups():
    """모집단 묶음(지금 묶음 차례) — 내 메뉴와 무관하다. 고치기 화면이 「도구 모두 안」과 행의 집을 여기서 읽는다
    (이슈 #1647). `fold_layout` 이 쓰는 `_fold_rows` 와 같은 원천이라 목록을 두 번 적지 않는다.
    [(그룹 경로, 그룹 라벨, 그룹 아이콘, [(경로, 라벨, 아이콘)…])]."""
    return _fold_rows()[0]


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


def fold_layout():
    """(첫 단계, 머리 없는 칸, 묶음) — 「도구 모두」의 순서 규칙(결정 3·7) 하나. 드로어·`/keys`·`/infra` 화면 카드·
    팔레트 꼬리가 이 함수를 같이 쓴다.

    - 첫 단계: [(경로, 라벨, 아이콘)] 첫 단계 표 순서. 라벨·아이콘은 모집단(`drawer_items`)의 그 화면 값이다.
    - 머리 없는 칸: 늘 빈 목록이다. 첫 단 줄과 이름이 같은 묶음의 머리를 떼던 규칙은 팀 메뉴 몫이었고, 개인 접힌
      메뉴는 그 머리도 남긴다(이슈 #1647 판단 21). 부르는 쪽의 꼴을 지키려고 자리만 남겼다.
    - 묶음: [(그룹 경로, 그룹 라벨, 그룹 아이콘, [칸…])] 지금 묶음 이름·순서 그대로, 첫 단계 화면을 뺀 칸. 칸이 다 빠진
      묶음은 없다."""
    tier = first_tier()
    rows, by_path = _fold_rows()
    first = [by_path[p] for p in tier if p in by_path]
    loose, groups = [], []
    for gpath, glabel, gic, items in rows:
        rest = [x for x in items if x[0] not in tier]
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
    return f'<a class="{cls}{on}" href="{esc(addr(path))}"{attrs}>{ic_html}{esc(label)}{tail}</a>'


def _team_drawer(active):
    """접힌 레일·드로어(이슈 #1346 결정 2·3·17·46) — 첫 단, 「도구 모두」, 그 안의 묶음·검색·바로가기와 끝 줄
    「내 메뉴 고치기」. 「도구 모두」 안의 줄과 묶음 머리는 `aside.drawer` 의 **직계 자식**이다 — 폰 시트의
    `readMenu` 가 직계 자식만 돈다(관문 2회차 답 7). 펼침 단추(1180px 이상)와 묶음 머리 글(1180px 미만 드로어)을
    같은 HTML 에 두고 CSS 가 하나만 보인다.

    첫 단은 내 메뉴(이슈 #1647 설계 6.4), 묶음 머리 글은 「~ 묶음」이다."""
    first, loose, groups = fold_layout()
    out = [_tditem(p, lb, active, ic) for p, lb, ic in first]
    out.append('<button class="dtools" type="button" aria-expanded="false">'
               f'{icon("expand_more")} 도구 모두</button><div class="dtoolsh">도구 모두</div>')
    out.extend(_tditem(p, lb, active, ic, sub=True, tool=True, quick=True) for p, lb, ic in loose)
    for gpath, glabel, _gic, items in groups:
        # 접힘 안의 묶음 머리는 글자만(시안 3 토큰 계획 — 「기록」 mic 은 회의록 몫인데 팀 모드엔 회의록이 없다).
        head = f"{glabel} 묶음"
        out.append(f'<div class="dsect tfold" data-g="{esc(addr(gpath))}">{esc(head)}</div>')
        out.extend(_tditem(p, lb, active, ic, sub=True, tool=True) for p, lb, ic in items)
    out.append(_tditem("/search", "검색", active, "search", sub=True, tool=True, quick=True))
    if EXT_LINKS:
        out.append('<div class="dsect tfold">바로가기</div>')
    hk = hotkeys() if hotkeys_on() else {}
    for lid, label, url in EXT_LINKS:
        ch = hk.get(ext_key(lid), "")
        hk_attr = f' data-hk="{esc(ch)}"' if ch else ""
        out.append(f'<a class="ditem sub tfold" href="{esc(addr(url))}" target="_blank" '
                   f'rel="noopener"{hk_attr}>{esc(label)}</a>')
    out.append(_tditem("/settings/menu", "내 메뉴 고치기", active, "edit", sub=True, tool=True, edit=True))
    return _drawer_wrap(out)


def _team_nav(active):
    """팀 하단 탭(결정 5·21·31) — 첫 단계 넷과 주소 없는 「메뉴」 칸. 「메뉴」는 드로어 토글의 label 이라 스크립트
    없이도 드로어를 연다(폰에서는 시트 스크립트가 가로채 메뉴 시트를 연다). 접힌 화면(메뉴 안, 첫 단계 밖)에서는
    「메뉴」가 켜지고, 메뉴 밖 주소에서는 아무것도 켜지지 않는다.

    개인 접힌 메뉴(이슈 #1647 판단 26·68)는 서는 고른 칸의 앞 넷만 싣고, 다섯째부터의 고른 화면과 `/settings/menu` 에서도
    「메뉴」가 켜진다.

    「메뉴」 앞에 「검색」 칸이 늘 선다(이슈 #2400 — 폰에서 메뉴를 열지 않고 한 번에). 머리 돋보기와 같이 `data-swopen`
    이라 스크립트가 있으면 검색 창을, 없으면 링크대로 `/search` 를 연다. `/search` 에서는 「메뉴」 대신 이 칸이 켜진다.
    360px 폭에서 오른쪽 64px(FAB 자리)을 뺀 296px 을 여섯 칸이 나눠 칸마다 약 49px 이다."""
    first, _loose, _groups = fold_layout()
    first = first[:4]
    tier = {p for p, _l, _i in first}
    menu_on = active not in tier and (active in GROUP or active == "/settings/menu")
    cells = "".join(
        f'<a href="{esc(addr(p))}" class="{"on" if p == active else ""}">'
        f'<span class="ic msr">{esc(ic)}</span>{esc(lb)}</a>'
        for p, lb, ic in first)
    cells += (f'<a href="{esc(addr("/search"))}" class="nsearch{" on" if active == "/search" else ""}" data-swopen>'
              '<span class="ic msr">search</span>검색</a>')
    cells += (f'<label class="nmenu{" on" if menu_on else ""}" for="mtog">'
              '<span class="ic msr">menu</span>메뉴</label>')
    return f"<nav>{cells}</nav>"


def _team_subnav(active):
    """팀 서브탭(결정 6) — 첫 단계 화면에는 없다. 접힌 화면은 그 묶음에서 첫 단계를 뺀 형제가 둘 이상일 때만."""
    tier = set(first_tier())
    if active in tier:
        return ""
    items = [x for x in SUBNAV.get(GROUP.get(active), ()) if x[0] not in tier]
    if len(items) < 2:
        return ""
    out = "".join(_subchip(path, label, active) for path, label, _ic in items)
    return f'<div class="chips">{out}</div>'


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

SHELL_JS_PARTS = (SUBMIT_GUARD_JS, SCROLL_KEEP_JS, FRAG_JS, CODE_JS, TOAST_URL_JS, RECENT_JS,
                  REORDER_JS, PEEK_JS, ZOOM_JS,
                  FAB_JS, TIP_JS, NAVFOLD_JS, MARK_JS, SEARCH_JS, INFIND_JS, SEARCHWIN_JS, KBDBASE_JS,
                  PALETTE_JS, NOTEOVER_JS, NOTEBACK_JS, FRESH_JS)

def css_with_base(base):
    """셸 CSS 본문 — 글꼴 주소(`url(/assets/…)`)에 경로 접두를 붙인다. 접두가 비면 `CSS` 그대로(글자 하나까지 같다).
    CSS 는 내용주소 자산이라 import 때 한 번 정해진다 — 접두는 기동 설정이지 요청마다 바뀌는 값이 아니다."""
    return CSS.replace("url(/assets/", f"url({base}/assets/") if base else CSS


SHELL_CSS_URL = _register_asset("shell", "css", "text/css; charset=utf-8", css_with_base(config.BASE_PATH))
SHELL_JS_URL = _register_asset("shell", "js", _JS_CTYPE,
                               "\n;\n".join(SHELL_JS_PARTS))
# 조건부 셋은 따로 둔다 — 화면마다 실리는 조합이 달라(크롬 유무·단축키 on/off)
# 한 덩이로 묶으면 안 쓰는 화면까지 지고 간다. 셋 다 캐시되면 이동마다 0바이트다.
SHEET_JS_URL = _register_asset("sheet", "js", _JS_CTYPE, SHEET_JS)
PANEL_JS_URL = _register_asset("panel", "js", _JS_CTYPE, PANEL_JS)
# 화면 보내기(이슈 #20110)는 누를 때만 쓰므로 셸 묶음과 갈라 `defer` 로 싣는다. 패널 화면(`chrome=False`)에는 첫 판에 안 싣는다.
SCREENSEND_JS_URL = _register_asset("screensend", "js", _JS_CTYPE, BAKE_JS + "\n;\n" + SCREENSEND_JS)
# 화면 동작이 있는 화면만 싣는 둘(`page(more=…)`, 이슈 #2310) — 밀기 엔진, 그것을 쓰는 「더 보기」 차례다.
SWIPE_JS_URL = _register_asset("swipe", "js", _JS_CTYPE, SWIPE_JS)
TOPMORE_JS_URL = _register_asset("topmore", "js", _JS_CTYPE, TOPMORE_JS)
# 내비 접기 부트(#717) — 스타일시트 앞에 서는 한 줄짜리 외부 자산(NAVFOLD_BOOT_JS 주석).
NAVFOLD_BOOT_URL = _register_asset("navfold", "js", _JS_CTYPE, NAVFOLD_BOOT_JS)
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
# `SLOT_JS`, 첫 진입 갈아타기 `DESKBOOT_JS`(쿠키 없는 데스크톱 힌트 요청에만). 공유 묶음(`SHELL_JS_PARTS`·`shell.css`)에
# 넣지 않는다 — 한 글자만 넣어도 내용 해시가 바뀌어 폰·사외 길 화면 바이트까지 바뀐다.
DESK_CSS = _web("desk.css")
DESK_JS = _web("desk.js")
SLOT_JS = _web("slot.js")
DESKBOOT_JS = _web("deskboot.js")
DESK_CSS_URL = _register_asset("desk", "css", "text/css; charset=utf-8", DESK_CSS)
DESK_JS_URL = _register_asset("desk", "js", _JS_CTYPE, DESK_JS)
SLOT_JS_URL = _register_asset("slot", "js", _JS_CTYPE, SLOT_JS)
DESKBOOT_URL = _register_asset("deskboot", "js", _JS_CTYPE, DESKBOOT_JS)
# 상태 표시줄(이슈 #20109) — 셸 문서만 싣는다. 칸 문서에는 없다(표지 `data-sb` 는 셸이 단다).
STATUSBAR_CSS = _web("statusbar.css")
STATUSBAR_JS = _web("statusbar.js")
STATUSBAR_CSS_URL = _register_asset("statusbar", "css", "text/css; charset=utf-8", STATUSBAR_CSS)
STATUSBAR_JS_URL = _register_asset("statusbar", "js", _JS_CTYPE, STATUSBAR_JS)
# 메뉴 숫자(이슈 #20115) — `/menu-counts` 를 묻고 메뉴 칸에 그린다. 셸 번들이 아니라 드로어 바로 뒤(`_drawer_wrap`)에 서는 자산이다:
# 첫 그림 전에 앞 답을 그려야 하고, 드로어만 그리는 쪽도 따라와야 한다. 숫자는 HTML 에 싣지 않는다(미리 지은 본문·골든이 그대로다).
MENUCNT_JS = _web("menucnt.js")
MENUCNT_JS_URL = _register_asset("menucnt", "js", _JS_CTYPE, MENUCNT_JS)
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


OUTSIDE_NAME = "관제소 사외"


def manifest(base, *, outside=False):
    """앱 설치 정보(PWA manifest) — 시작 주소·범위·아이콘·바로가기 주소에 경로 접두 `base` 를 붙인다(`base` 가 비면
    종전 글자 그대로). manifest 는 내용주소 자산이라 접두마다 한 벌이다(`css_with_base` 와 같은 사정 — 사내 한 벌은 import 때,
    사외 접두는 `manifest_url()` 이 처음 부를 때). `outside` 면 이름이 「관제소 사외」다 — 한 폰에 앱이 둘일 때 작업 전환 화면에서
    갈리게 한다(판 F 3.9)."""
    svg, png192, png512 = icons()
    name = OUTSIDE_NAME if outside else BRAND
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


def _personal_shortcuts(base):
    """개인 앱 바로가기 — 내 메뉴에 서는 칸이 있으면 그 차례에서 `/` 를 뺀 앞 넷(1~3칸이면 그만큼, `/` 하나뿐이면 빈
    목록), 없으면 `NAV` 에서 `/` 를 뺀 넷이다."""
    mine = _mine_first()
    if mine:
        return [{"name": label, "url": base + path} for path, label, _ic in mine if path != "/"][:4]
    return [{"name": label, "url": base + path} for path, label, _ic in NAV if path != "/"]


def _register_manifest(m):
    """manifest 한 벌을 내용주소 자산으로 등록하고 URL 을 돌려준다 — import 때와 `set_mine` 이 같이 쓴다. JSON 꼴이
    여기 한 곳에만 있어야 0칸 manifest 의 해시가 import 때 것과 같다."""
    return _register_asset("manifest", "webmanifest", "application/manifest+json",
                           json.dumps(m, ensure_ascii=False, indent=1))


MANIFEST = manifest(config.BASE_PATH)

MANIFEST_URL = _register_manifest(MANIFEST)

# 위 둘(`SHELL_CSS_URL`·`MANIFEST_URL`)은 **이 프로세스의 사이트 접두**(import 때 값)의 자산이다 — 다른 모듈과 배포 게이트가 그대로 읽는다.
# 사외 길 요청은 접두가 달라(`<사이트 접두>/c/<아이디>`) 같은 자산을 쓸 수 없다. 접두마다 한 벌씩 처음 부를 때 등록하고 캐시한다 —
# 콘솔 하나의 접두는 사내와 사외 둘뿐이라 많아야 두 벌이다. `set_mine` 이 이 캐시를 비운다(manifest 가 내 메뉴에서 파생하므로).
_SITE_BASE = config.BASE_PATH
_PREFIX_ASSETS = {}            # {(접두, 사외?): (셸 CSS URL, manifest URL)}
_PREFIX_LOCK = threading.Lock()
# 사외 접두의 manifest 는 쿠키 없이 가져오면 문지기가 로그인으로 돌려 설치가 안 된다 — 자격을 싣고 가져오게 한다(판 F 3.9).
_MANIFEST_CRED = ' crossorigin="use-credentials"'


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


def fab_html(sendkey=True):
    """빠른 액션 FAB(이슈 #143) — 마크업과 까닭은 `page` 의 주석. 한 창 여러 칸 셸(`desk.render_shell`)도 같은 글자를 싣는다."""
    return ('<label class="fabscrim" for="fabtog" aria-label="빠른 액션 닫기">'
            '</label>'
            '<div class="fab"><div class="fabacts">'
            '<span class="fabhead" aria-hidden="true">빠른 액션</span>'
            # 「새 이슈」는 새 이슈 판(이슈 #2344 판 3) — 이슈 화면이면 `web/newissue.js` 가 이동을 막고 그 자리에 판을 연다(`data-wd-new`)
            f'<a class="fabact" href="{base()}/issues#new" data-wd-new>{icon("note_add")} 새 이슈</a>'
            f'<a class="fabact" href="{base()}/inbox">{icon("inbox")} '
            f'인박스에 던지기</a>'
            # 「화면 보내기」(이슈 #20110 판단 4) — 다이얼을 닫고 찍는다. 값은 찍는 동안 도는 단추(닫힌 다이얼 안은 안 보인다)
            f'<button type="button" class="fabact" data-ss-open=".topsend">{icon("photo_camera")} 화면 보내기'
            f'{"<kbd>p</kbd>" if hotkeys_on() and sendkey else ""}</button>'
            '<hr class="fabsep" aria-hidden="true">'
            f'<a class="fabact fabtop" href="#">{icon("vertical_align_top")} '
            f'맨위로</a>'
            '</div>'
            f'<label class="fabmain" for="fabtog" aria-label="빠른 액션" title="빠른 액션">'
            f'{icon("add")}<span class="fablbl" aria-hidden="true">빠른 액션</span></label></div>')


_HK_ANCHOR_RE = re.compile(r'<a class="ditem[^"]*"[^>]*\sdata-hk="[^"]*"[^>]*>.*?</a>', re.S)


def slot_hotkeys(active):
    """칸 모드 문서의 숨은 단축키 틀(이슈 #20088) — 드로어를 빼도 `g`+글자 이동(`keys.js` chord 가 `a.ditem[data-hk]` 를
    찾는다)이 살게 드로어의 단축키 앵커만 `hidden` 틀에 옮겨 싣는다. 드로어가 그린 앵커를 그대로 떠 오므로 모집단(내 메뉴
    접힘·바로가기 포함)이 드로어와 같다. 단축키 끔이면 앵커가 없어 빈 틀이다."""
    return f'<div id="slot-hk" hidden>{"".join(_HK_ANCHOR_RE.findall(drawer(active)))}</div>'


def page(title, body, *, active="", refresh=None, subtitle="", chrome=None, recent="", findbox=False, fresh="", more="", sendkey=True):
    """화면 한 장. refresh 는 스스로 새로 고치는 초 단위 간격이다(넣지 않으면 자동 갱신 없음). 표지 `<meta name="wd-refresh">` 를 보고
    `web/fresh.js` 의 타이머가 새로 고친다 — 화면 보내기 창이 열려 있으면 건너뛴다(이슈 #20110). 스크립트가 꺼진 브라우저만 meta refresh 다.

    자동 갱신을 인자로 받는 이유: 사람이 <textarea> 에 답을 쓰는 화면(/pending)에서
    이것을 켜면 **입력 중인 답이 통째로 날아간다**. 그래서 화면마다 켤지
    끌지를 부르는 쪽이 정하고, 기본은 끔이다.

    chrome(spec §3): None 이면 요청 컨텍스트(`chrome_on()` — 쿼리 `chrome=0` 이 끈다)를
    읽는다. False 면 드로어·머리 메뉴 버튼·서브탭·하단 탭·FAB 와 그 토글 체크박스를 빼고
    PANEL_JS 를 싣는다 — iframe 패널 안에서 셸이 그것들을 한 번만 그리던 자리다(그 셸
    `/dev` 는 #748 에서 걷었다 — 지금 `chrome=0` 은 쿼리를 직접 칠 때만 선다).
    **스크립트는 전부 남긴다**: 드래그·조각 로더·키 층은 패널 안에서도 돌아야 하고, iframe 은
    각자 독립 document 라 키 이벤트가 포커스된 패널에만 간다. 모든 화면이 같은 신선도 속성을
    싣는다(이슈 #20004) — 크롬 끔은 `<body>` 의 class 만 다르다(tests/test_chrome.py).

    recent(이슈 #390 보정 2): 최근 화면 칩에 쓸 이름. 안 주면 `RECENT_JS` 가 종전대로
    <h1> 을 읽는다 — 그래서 이 인자를 안 쓰는 화면의 `<body>` 는 글자 하나까지 같다.
    쓰는 쪽은 **한 화면이 여러 상태를 갖는** 곳이다: /code 는 h1 이 고정 "코드" 라
    질의가 다른 두 방문이 같은 이름의 칩 둘로 섰다. 제목이 아니라 *그 방문을 가르는
    값*을 담아라(24자에서 잘린다 — RECENT_JS 의 `slice(0,24)`).

    findbox(이슈 #1619, #1611 판단 기록 결정 31): 본문에 늘 보이는 찾기 칸(`data-wd-find`·`name=q`)이 선 화면이면
    True — `/` 는 그 칸으로 가므로(keys.js `focusSearch`) 머리 검색 단추에서 `/` 표식과 툴팁의 `/` 를 뗀다. 한 화면에
    `/` 표식이 둘이면 누르기 전에 어디에 설지 모른다. 쓰는 곳은 `/docs` 허브와 `/code` 랜딩·찾기 화면이고, 안 쓰는
    화면은 글자 하나까지 종전과 같다.

    sendkey(이슈 #20110): `p` 가 화면 보내기인 화면인가. 그 글자를 제 것으로 쓰는 화면(관전의 변경 스트림 — 「이전 변경」)은 False 를 준다.
    머리 단추가 `data-nokey` 를 달아 키 층이 `p` 를 흘리고, 툴팁·빠른 액션·도움말에 `p` 를 적지 않는다. 단추 자체는 그대로 연다.

    fresh(이슈 #20004 설계 2.2-4·2.7): 이 화면이 보는 변경 낱말 — `issues`·`decisions`·`perms`(권한 요청)·`issue:<번호>` 를 공백으로
    나눈다. `<body>` 는 늘 그릴 때의 기동 id·변경 번호(`changes.stamp()`)를 `data-fresh-seq`·`data-fresh-boot` 로 싣고,
    값이 있으면 그 뒤에 `data-fresh` 를 붙인다. `web/fresh.js` 가 이 셋을 읽는다.

    more(이슈 #2310 판단 3): 이 화면 동작 판의 이름(예: 「파일 동작」). 주면 머리에 폰에서만 보이는 「더 보기」 단추가 서고,
    누르면 본문의 `[data-more-src]` 하나가 상세 시트로 열린다 — 그 안의 `[data-more-t]` 가 판 제목, `[data-more-m]` 이 꼬리,
    `[data-more-i]` 의 자식이 줄이다(web/topmore.js). 시트 껍데기가 없는 패널(`chrome=False`)과 칸 모드(마우스 창에서만 선다)에서는 안 준 것과
    같다 — 그래서 폰에서 본문의 동작을 감추는 화면은 패널(`body.nochrome`)에서는 감추지 않는다. 안 쓰는 화면은 글자 하나까지 종전과 같다.

    셸 CSS·JS 는 **본문이 아니라 `/assets/<내용해시>` 참조로** 나간다(이슈 #356) —
    화면마다 지고 가던 184KB 가 첫 방문 한 번으로 줄고, 그 다음부터는 캐시다.
    무엇을 싣느냐는 안 바뀌었다: 14개 공통 조각은 `SHELL_JS_PARTS` 순서 그대로
    한 파일이고, 조건부 셋(sheet·panel·keys)은 종전과 같은 조건으로 갈린다."""
    if chrome is None:
        chrome = chrome_on()
    # 칸 모드(이슈 #20088) — 한 창 여러 칸 셸의 칸(iframe) 안. 크롬 켬의 한 꼴이다: 토글·메뉴 글·FAB·폰 시트·내비 접기 부트·
    # 드로어·하단 탭은 셸이 한 번만 그리므로 빼고, 서브탭·`_band`·접힌 메뉴 자산(팀 표지)은 화면 몫이라 남긴다.
    # 크롬 끔(`chrome=0` 패널)이 이기면 칸 모드는 서지 않는다.
    slot = chrome and slot_on()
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
    keys = f'<script src="{addr(KEYS_JS_URL)}"{promo}></script>' if hotkeys_on() else ""
    # 드로어 체크박스는 body **첫 자식** — `~` 는 뒤따르는 형제만 잡는다(scrim·drawer 가
    # 뒤에 온다). 화면 밖 1px 이라 안 보이지만 키보드 포커스는 산다(.edittog 관례).
    # aria-label 직접 — label 이 3장(menu·닫기×2) 걸려 있어 이름이 뒤섞인다.
    # autocomplete=off — Firefox 가 뒤로가기에서 폼 상태를 복원해 드로어가 열린 채 온다.
    # FAB 토글도 같은 관례 — 드로어 체크박스 옆에 모아 계약을 한눈에 둔다.
    toggles = TOGGLES if chrome and not slot else ""
    # 좌상단 메뉴(이슈 #140) — 드로어를 연다. 전 화면 경로가 그 안에 있다. 폰(시트가 서는 터치 폭)과 하단 탭에 「메뉴」 칸이
    # 있는 접힌 메뉴(팀·내 메뉴)에서는 CSS 가 감춘다 — 같은 드로어·시트로 가는 문이 둘이었다(이슈 #2308 판단 1). DOM 은 남긴다.
    topmenu = (f'<label class="topmenu" for="mtog" aria-label="메뉴">'
               f'{icon("menu")}</label>') if chrome and not slot else ""
    # 빠른 액션 FAB(이슈 #143) — 스피드 다이얼. 액션은 전 화면 동일(page 셸 공통 —
    # 화면별 차등은 두지 않는다). 검색은 상단 바에 상시 있어 넣지 않는다. 맨위로가
    # 다이얼에서 가장 가까운 칸 — 셋 중 가장 잦은 동작이라 엄지 이동이 제일 짧아야 한다.
    # `/inbox` 의 첫 카드가 던지기 상자다(이슈 #354 — 발사는 이슈·조각 상세에서 하므로
    # 고정 주소가 없다). 리다이렉트를 안 태우는 것은 `/pending` 이 세운 관례다.
    # 꼴과 이름(이슈 #2308 판단 3 — #2280 판단 59 의 옅은 꼴을 셸 전체로): 바탕은 `--sel-bg`, 아이콘은 `--accent`, 이름은
    # 어디서나 「빠른 액션」이다. 데스크톱 레일 폭에서는 아이콘 옆 글 이름표(`.fablbl`)가 보이고 그 밖은 `aria-label`·`title`
    # 이 이름이다. 다이얼 머리 「빠른 액션」과 만들기 둘·「맨위로」 사이 가름줄은 보이는 꾸밈이라 읽지 않는다(`aria-hidden`).
    fab = fab_html(sendkey) if chrome and not slot else ""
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
    panel_js = "" if chrome else f'<script src="{addr(PANEL_JS_URL)}"></script>'
    send_js = f'<script src="{addr(SCREENSEND_JS_URL)}" defer></script>' if chrome else ""
    page_js = "".join(f'<script src="{addr(u)}"></script>' for u in PAGE_SCRIPT_URLS)
    # 내비 접기 부트(#717) — 레일이 있는 화면(chrome)에만, 스타일시트 **앞**에.
    # 패널(nochrome)엔 레일이 없어 안 싣는다(그 `<head>` 도 종전과 같다).
    boot = f'<script src="{addr(NAVFOLD_BOOT_URL)}"></script>' if chrome and not slot else ""
    # 칸 모드 스크립트는 머리 맨 앞 — 셸이 칸을 받는 `adopt` 가 다른 스크립트보다 먼저 동기로 돈다(이슈 #20088).
    # 첫 진입 갈아타기 부트는 쿠키 없는 데스크톱 힌트 요청에만(`set_desk_boot`) 같은 자리에 선다 — 첫 그리기 전에 갈아탄다.
    slot_js = f'<script src="{addr(SLOT_JS_URL)}"></script>' if slot else ""
    # 칸 모드 꼴(`body.slot` — 레일·하단 탭 자리 비우기)은 공유 `shell.css` 가 아니라 셸과 같은 `desk.css` 에 둔다.
    slot_link = f'<link rel="stylesheet" href="{addr(DESK_CSS_URL)}">' if slot else ""
    desk_boot = (f'<script src="{addr(DESKBOOT_URL)}"></script>'
                 if chrome and not slot and desk_boot_on() else "")
    # 패널 표식(리뷰 Important 1) — 요소를 걷으면 CSS 가 그 요소를 위해 비워 둔 자리도
    # 걷어야 한다(하단 탭 68/76px·햄버거 46px·1180px+ 레일 폭). 표식은 class 하나고 그 밖은 크롬 켬과 같다.
    # 신선도 속성(이슈 #20004 설계 2.2-4)은 모든 화면에 — 그릴 때의 기동 id·변경 번호를 싣고, 화면이 보는 낱말이
    # 있으면 그 뒤에 붙인다. 번호는 요청 들머리에 잡은 값이다(`changes.begin`, `console.do_GET`) — 여기서 새로 재면
    # 그리는 사이에 커밋된 쓰기를 본 것으로 싣는다. 요청 밖이면 지금 잰다. 감시기가 없으면 파일을 열지 않고 `(BOOT, 0)`.
    f_boot, f_seq = changes.stamp()
    fresh_attr = f' data-fresh-seq="{int(f_seq)}" data-fresh-boot="{esc(f_boot)}"'
    if fresh:
        fresh_attr += f' data-fresh="{esc(fresh)}"'
    if slot:
        if refresh:
            fresh_attr += f' data-slot-refresh="{int(refresh)}"'
        body_tag = f'<body class="slot"{fresh_attr}>'
    else:
        body_tag = f'<body{fresh_attr}>' if chrome else f'<body class="nochrome"{fresh_attr}>'
    # `.top` 은 안 쓰는 화면에서 **글자 하나까지 종전과 같아야** 한다 — 값이 있을 때만
    # 속성이 붙는다. 중첩 f-string 을 안 쓰는 이유는 이 파일의 하한이 3.11 이라서다
    # (같은 따옴표 중첩은 3.12 부터다 — CLAUDE.md 의 `Python ≥ 3.11`).
    top_attr = f' data-recent="{esc(recent)}"' if recent else ""
    top_cls, more_btn, more_js = "top", "", ""
    if more and chrome and not slot:
        more_name = f"더 보기 — {more}"
        top_cls = "top hasmore"
        more_btn = (f'<button type="button" class="topmore tipdown" data-more-open aria-haspopup="dialog"'
                    f' aria-label="{esc(more_name)}"{tip(more_name)}>{icon("more_horiz")}</button>')
        more_js = "".join(f'<script src="{addr(u)}"></script>' for u in (SWIPE_JS_URL, TOPMORE_JS_URL))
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
    html_tag = '<html lang="ko" class="mine">' if mine_mark else '<html lang="ko">'
    # 머리 검색 단추의 단축키 안내 — 찾기 칸이 선 화면은 `/` 가 그 칸으로 가므로 Shift 두 번만 적는다(결정 31).
    # 머리 단추 하나에 두 이름(이슈 #20110 판단 1·3) — 누르면 화면 보내기 창이 열리고 화면 마킹은 그 창에서 고른다(`m` 은 한 번에 켠다).
    # 화면 마킹 토글은 감춘 채 남는다 — mark.js 가 그것으로 서고, 토큰도 거기서 읽는다. 패널 화면은 창을 안 실어 토글이 그대로 보인다.
    send_tip = f'화면 보내기{" (p)" if sendkey else ""} · 화면 마킹 (m)' if hotkeys_on() else "화면 보내기 · 화면 마킹"
    send_btn = (f'<button type="button" class="topsend tipdown" data-ss-open{"" if sendkey else " data-nokey"} aria-label="화면 보내기"{tip(send_tip)}>'
                f'{icon("photo_camera")}</button>') if chrome else ""
    sw_keys = ((" (Shift 두 번)" if findbox else " (/ · Shift 두 번)") if hotkeys_on() else "")
    team_boot = f'<script src="{addr(TEAM_BOOT_URL)}"></script>' if mine_mark and chrome else ""
    team_css = f'<link rel="stylesheet" href="{addr(TEAM_CSS_URL)}">' if mine_mark and chrome else ""
    team_js = f'<script src="{addr(TEAM_MENU_JS_URL)}"></script>' if mine_mark and chrome else ""
    return (slot_doc if slot else str)(
            f'<!doctype html>{html_tag}<meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,'
            'viewport-fit=cover">'
            f'{base_head()}<title>{esc(tab)}</title>{meta_refresh}'
            f'<link rel="manifest" href="{addr(manifest_url())}"{_MANIFEST_CRED if config.request_is_relay() else ""}>'
            f'<link rel="icon" href="{addr(icons()[0])}">'
            f'<meta name="theme-color" content="{light}"'
            ' media="(prefers-color-scheme:light)">'
            f'<meta name="theme-color" content="{dark}"'
            ' media="(prefers-color-scheme:dark)">'
            f'{slot_js}{desk_boot}{boot}{team_boot}<link rel="stylesheet" href="{addr(shell_css_url())}">{team_css}{slot_link}'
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
            f'{(slot_hotkeys(active) if slot else drawer(active)) if chrome else ""}'
            f'<div class="{top_cls}"{top_attr}>'
            f'{topmenu}'
            f'<h1>{esc(title)}</h1>{sub}'
            # 검색은 어느 그룹에도 안 속한다(이슈 #68 1항) — 요건이 "어느 화면을 열지
            # 모를 때"라, 탭 하나로 가두면 정작 헤맬 때 못 찾는다. 그래서 머리에 상시로 둔다.
            # 화면 마킹 토글(이슈 #1120) — 검색 옆. 누르면 일어나는 일이 「이 화면의 자리를
            # 찍는다」라 상단 바에 둔다(패널 화면에도 상단 바는 선다 — FAB 는 없다).
            f'{more_btn}<button type="button" class="topmark tipdown" aria-label="화면 마킹"'
            f' aria-pressed="false"{_token_attr()}{" hidden" if chrome else ""}'
            # 단축키 m(이슈 #1132)은 keys.js 가 실릴 때(단축키 켬)만 살아 있으니 그때만 적는다.
            # 이름은 「화면 마킹 — 고칠 자리를 찍는다」(이슈 #2308 구현자 몫). 아이콘만 두고 글 이름표는 달지 않는다(#2280 판단 67).
            f'{tip("화면 마킹 — 고칠 자리를 찍는다" + (" (m)" if hotkeys_on() else ""))}>'
            f'{icon("ads_click")}</button>{send_btn}'
            # 검색 창을 여는 단추(이슈 #1409 UX 결정 4) — 입력이 아니라 창을 연다. 데스크톱 레일 폭에서는 240px 칸 꼴
            # (「검색」·`/`), 그 밖은 돋보기 하나. 스크립트가 없으면 링크대로 /search 다.
            f'<a class="topsearch tipdown" href="{base()}/search" data-swopen aria-label="검색"'
            f'{tip("화면 안·파일·코드 이름·이슈·대화를 한 칸에서 찾는다" + sw_keys)}>'
            f'{icon("search")}<span class="tslbl">검색</span>'
            f'{"<kbd>/</kbd>" if hotkeys_on() and not findbox else ""}</a></div>'
            f'{sub_html}{band}{body}{nav(active) if chrome and not slot else ""}'
            f'{sheet}'
            # 모든 페이지에 싣는다 — 가드는 폼 있는 화면 전부의 연타 방어고,
            # 로더·토스트 정리는 해당 요소 없는 화면에선 no-op 이다.
            # 14개를 한 파일로 묶어 낸다(SHELL_JS_PARTS 가 그 순서의 SOT) —
            # 인라인일 때와 실행 순서·시점이 같다: 외부 스크립트도 `</body>`
            # 앞에 순서대로 서면 파서가 차례로 기다렸다 돌린다.
            f'<script src="{addr(SHELL_JS_URL)}"></script>'
            # 플러그인의 전 화면 스크립트(`PAGE_SCRIPT_URLS`, 판 G)는 셸 바로 뒤에 선다.
            f'{page_js}{send_js}{sheet_js}{more_js}{panel_js}{keys}{team_js}</body></html>')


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
# 저장소(`/repos`, 이슈 #20028) — `repos_page.render_page` 가 그 화면에만 인라인으로 싣는다(셸 CSS 에 섞지 않는다 — 표 칸 폭과
# 432px 판은 이 화면 범위다). 스크립트는 `ROWPANEL_JS` 뒤에 서고, 주소는 화면이 그린 폼에서 읽어 둘 다 `_web` 이다.
REPOS_CSS = _web("repos.css")
REPOS_JS = _web("repos.js")
# 배치(`/batch`)와 설정(`/settings`, 이슈 #2310 판 2) — `batch.render_page`·`settings_page.render_page` 가 그 화면에만 인라인으로
# 싣는다. 주소는 화면이 그린 폼에서 읽어 넷 다 `_web` 이고, `BATCH_JS` 는 유예와 시트를 내는 `SWIPE_JS` 뒤에 선다.
BATCH_CSS = _web("batch.css")
BATCH_JS = _web("batch.js")
SETTINGS_CSS = _web("settings.css")
SETTINGS_JS = _web("settings.js")
# 저장소 고르기(이슈 #20028 판 2) — `repo_pick` 이 그린 목록·띄우기 줄·폼을 쓰는 화면만 인라인으로 싣는다. 스크립트는 알림을 내는
# 밀기 엔진(`SWIPE_JS`) 뒤에 서고 주소는 폼에서 읽어 둘 다 `_web` 이다.
REPOPICK_CSS = _web("repopick.css")
REPOPICK_JS = _web("repopick.js")
# 이슈 상세 머리(이슈 #2309) — 꼬리 줄·표지 줄·⋯ 뜬 칸과 폰의 설정 시트. `issues.render_issue_detail` 이 그 화면에만 인라인으로 싣는다. 머리 격자는
# 셸 `.id-hrow` 다. 스크립트는 저장소 고르기(`REPOPICK_JS`)의 `wdParts` 로 다시 그리므로 그 뒤에 서고, 주소는 폼에서 읽어 둘 다 `_web` 이다.
IDHEAD_CSS = _web("idhead.css")
IDHEAD_JS = _web("idhead.js")
# 기술지원 시작(`/field`, 이슈 #20028 판 2) — `fieldstart.render_page` 가 그 화면에만 싣는다. 스크립트는 쪽이 실은 JSON(`data-fd-data`)만
# 읽고 주소를 만들지 않아 둘 다 `_web` 이다. CSS 는 상시 비서 시작(`secretary.render_page`)도 싣는다.
FIELD_CSS = _web("field.css")
FIELD_JS = _web("field.js")
# 인박스 「띄우기」의 저장소 고르기(이슈 #20028 판 2) — `inbox.render_detail` 이 그 화면에만 싣는다. 주소를 만들지 않아 `_web` 이다.
INBOX_JS = _web("inbox.js")
# 머지 큐(`/merge`, 이슈 #2413) — `merge_queue.render_page` 가 그 화면에만 인라인으로 싣는다(셸 CSS 에 섞지 않는다 —
# 14px 경계 `.mq` 와 행·줄·절 꼴은 이 화면 범위다). 스타일이라 주소 글자가 없다 — `_web` 이다.
MQ_CSS = _web("mq.css")
# 머지 큐 행 펼침과 주소 조각(이슈 #2413 판 1) — 펼친 행을 `#mq<id>`·`#lane-<키>` 로 남기고 로드·hashchange 때 다시 연다.
# `merge_queue.render_page` 끝 인라인. 주소를 짓지 않아 `_web` 이다.
MQ_JS = _web("mq.js")
# 정보 면(`/issues/<id>`)의 대화 탭 상태 30초 받기 — 머리 면 전환(`nav.faces[data-state]`)의 탭 상태 칸을 바꾼다. 이슈 상세가
# 끝에 인라인으로 싣는다. 주소는 그 `data-state` 에서 읽어 `_web` 이다.
FACETAB_JS = _web("facetab.js")
# 대화 면 흐름 글자 크기(이슈 #2245 판 2) — 머리 단추·좁은 창 뜬 칸·흐름 위 Ctrl+휠·두 손가락, 뿌리 `--fz` 하나와 기기 기억
# `talk:fz`. `talkview` 페이지가 `SESSIONCHAT_JS` 뒤에 인라인으로 싣는다. 주소를 짓지 않아 `_web` 이다.
TALKZOOM_JS = _web("talkzoom.js")
# 대화 ⋮ 메뉴·모델 시트·보기 설정 시트·알림 줄(이슈 #20061) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkMenu`, 5절 상태표·시트 글·알림
# 글), 뒤는 화면에 붙이기. `talkview` 페이지가 `SESSIONCHAT_JS` 뒤에 인라인으로 싣는다. 주소는 서버가 data 로 박아 `_web` 이다.
TALKMENU_JS = _web("talkmenu.js")
# 대화 면 「내 글」 오가기(이슈 #20071) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkMine` — 합치기·차례·걸음·위치·회차 묶음·
# 가리킴 CSS), 뒤는 오가기 줄·가리킴 `<style id="tk-minept">`·넓은 창 단추를 화면에 붙이기. `talkview` 페이지가 `TALKMENU_JS` 뒤에
# 인라인으로 싣는다. 주소는 뿌리 `data-flow` 끝 `/flow` 를 `/mine` 으로 바꿔 지어 `_web` 이다.
TALKMINE_JS = _web("talkmine.js")
# 대화 면 ＋ 서랍 순서 바꾸기(이슈 #20071 Task 6) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDTalkDrawer` — move·stepMove·toSaved), 뒤는
# 모드(「순서 바꾸기」 칸·길게 누르기로 들어가 끌기·고르기·‹ ›·글쇠, 옮길 때마다 저장, 기본 순서로·되돌리기). `talkview` 페이지가
# `TALKMINE_JS` 뒤에 인라인으로 싣는다. 저장 주소는 서버가 서랍 그릇 `data-save` 에 박아 `_web` 이다.
TALKDRAWER_JS = _web("talkdrawer.js")
# 대화 면을 보는 동안 폰 화면이 저절로 꺼지지 않게 잡기(이슈 #20125) — ＋ 서랍 「화면 켜 두기」 칸과 기기 기억 `talk:wake`. `talkview`
# 페이지가 `TALKDRAWER_JS` 뒤에 인라인으로 싣는다. 주소를 짓지 않아 `_web` 이다.
TALKWAKE_JS = _web("talkwake.js")
# 대화 면 그림 덮개·제자리 재생(이슈 #2245 판 3) — 흐름 그림 칸(`.tm-shot[data-shot]`)을 누르면 `document.body` 의 `<dialog>` 덮개로
# 크게 보고(넘기기·키우기·닫기), 영상·음성 [재생] 은 그 자리에서. `talkview` 페이지가 `TALKZOOM_JS` 뒤에 인라인으로 싣는다.
# 주소는 서버가 `data-shot`·`src` 에 박아 짓지 않아 `_web` 이다.
TALKMEDIA_JS = _web("talkmedia.js")
# 대화 면 결정 카드(이슈 #2403 판 1 Task 2) — 바닥 칸 `.sc-decslot` 의 카드(`decision_panel.talk_card`)를 펴고 접고 넘기고, 보기·갈래·
# 글·그림 답을 보낸다(그림 없는 답은 10초 되돌리기, 그림 답은 XHR multipart). `talkview` 페이지가 `TALKMEDIA_JS` 뒤에 인라인으로
# 싣는다. 주소는 카드의 `data-src`·`window.WD_BASE` 에서 읽어 `_web` 이다.
DECCARD_JS = _web("deccard.js")


def mark_float(nonce=None):
    """셸 밖 별도 창(리포트 열람·/docs 문서)의 화면 마킹 묶음(이슈 #1132) — 스타일·토글·mark.js 를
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
            f'<script{na}>{wb}{MARK_JS}</script>')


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
            f'<p class="meta"><a href="{base()}/">{icon("radar")} 지금으로</a> '
            f'<a href="{base()}/search">{icon("search")} 검색</a></p></div>')
    return page(BRAND, body)


# 기본 엔진의 목록 뿌리 선택자 — data 속성 선택자 하나만(`[data-wd-spaces]`·`[data-x="y"]`). 클래스·태그에 기대지 않는다
_FBOX_LST = re.compile(r'\[data-[a-z0-9-]+(?:="[^"\\]*")?\]')


def filter_box(what, unit, *, q="", keys=("f",), name="", url=True, lst="", attrs=""):
    """목록 거르기 칸 한 벌(이슈 #20007 판 3, 시안 판단 25~31) — 짝 모듈은 `web/filterbox.js`(`FILTERBOX_JS`).

    `what` 은 안내 글 앞말이다 — placeholder 와 aria-label 이 같은 「{what} 거르기」이고 보이는 레이블은 없다(판단 26).
    `unit` 은 칸 안 수 「{unit} n건」의 센 것(판단 27)이라 input 의 `data-unit` 에 싣는다. `keys` 는 `("f",)`·`("f", "/")`·`()` —
    `/` 가 있으면 `data-wd-find`(keys.js `focusSearch` 가 온다), 비면 `data-wd-nokey`(`f` 도 안 온다). 단축키 켬
    (`hotkeys_on`)일 때만 `aria-keyshortcuts` 와 칸 오른쪽 `<kbd>f</kbd>`(글이 있으면 숨는다)를 단다. `name` 은 폼 안 칸의
    이름이고 비면 달지 않는다 — 이름이 `q` 면 `/` 가 칸으로 샌다(`focusSearch`). `url=False` 면 `data-wd-nourl`(주소에 안 남김).
    `lst` 는 기본 엔진의 목록 뿌리(data 속성 선택자만 — 아니면 ValueError), `attrs` 는 화면 엔진이 쓰는 data 속성 꼬리다."""
    keys = tuple(keys)
    if keys not in ((), ("f",), ("f", "/")):
        raise ValueError(f"거르기 칸 키는 (), ('f',), ('f', '/') 가운데 하나다: {keys!r}")
    if lst and not _FBOX_LST.fullmatch(lst):
        raise ValueError(f"거르기 칸 목록 뿌리는 data 속성 선택자 하나다: {lst!r}")
    q = (q or "").strip()
    label = esc(f"{what} 거르기")
    on = hotkeys_on() and bool(keys)
    attrs = (attrs or "").strip()
    inp = ('<input type="search" data-wd-filter' + f' data-unit="{esc(unit)}"'
           + (f' name="{esc(name)}"' if name else "")
           + (" data-wd-find" if "/" in keys else "")
           + ("" if keys else " data-wd-nokey")
           + ("" if url else " data-wd-nourl")
           + (f' data-wd-lst="{esc(lst)}"' if lst else "")
           + (f' aria-keyshortcuts="{esc(" ".join(keys))}"' if on else "")
           + f' value="{esc(q)}" placeholder="{label}" aria-label="{label}"'
           + ' autocomplete="off" spellcheck="false" enterkeyhint="go"'
           + (" " + attrs if attrs else "") + ">")
    clear = ('<button type="button" data-wd-fclear aria-label="거르기 지우기"' + tip("거르기 지우기 (Esc)")
             + ("" if q else " hidden") + f">{icon('close')}</button>")
    kbd = f'<kbd{" hidden" if q else ""}>f</kbd>' if on else ""
    return (f'<div class="fbox" role="search" data-wd-fbox>{icon("filter_list")}{inp}'
            f'<output data-wd-fcount aria-live="polite"></output>{clear}{kbd}</div>')


def filter_zero(subj, q=""):
    """거르기 0건 줄(판단 29) — 「「q」에 맞는 {subj} 없다」 + 「검색 창에서 「q」 찾기」 단추 하나. `q` 가 비면 숨은 채이고 글은
    `web/filterbox.js` 가 친 글로 채운다. `q` 를 주면(서버가 그 글로 거른 몸통이 이미 0건) 같은 글을 넣어 보이는 채로 낸다 —
    모듈이 채우는 글과 글자까지 같다. `subj` 는 조사까지 붙인 센 것(「이슈가」·「문서나 절이」). 검색 쪽 주소는 여기서만
    만든다(`data-search` — 모듈은 콘솔 경로 글자를 안 든다)."""
    q = (q or "").strip()
    if not q:
        return (f'<div class="fbox-zero" data-wd-fzero data-subj="{esc(subj)}" hidden><p data-wd-fzt></p>'
                f'<a class="btn ghost" data-sw-q="" href="{esc(url("/search?q="))}" data-search="{esc(url("/search?q="))}">'
                '검색 창에서 찾기</a></div>')
    qq = urllib.parse.quote(q, safe="").replace("~", "%7E")    # 모듈 `enc` 와 같은 꼴(`~` 까지 %XX)
    return (f'<div class="fbox-zero" data-wd-fzero data-subj="{esc(subj)}"><p data-wd-fzt>「{esc(q)}」에 맞는 {esc(subj)} 없다</p>'
            f'<a class="btn ghost" data-sw-q="{esc(q)}" href="{esc(url("/search?q=" + qq))}" data-search="{esc(url("/search?q="))}">'
            f'검색 창에서 「{esc(q)}」 찾기</a></div>')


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
    이스케이프한 글 — `data-seg`·`data-base`·`data-phone-href`·툴팁). 켜진 칸은 `aria-current="page"` 에 글 앞 `check`."""
    out = ""
    for href, name, on, attrs in segs:
        attrs = (attrs or "").strip()
        out += (f'<a class="chip{" on" if on else ""}" href="{esc(addr(href))}"' + (" " + attrs if attrs else "")
                + (' aria-current="page"' if on else "") + ">" + (icon("check") if on else "") + esc(name) + "</a>")
    return f'<div class="chips wf-seg" data-tabs role="navigation" aria-label="{esc(label)}">{out}</div>'


def tip(text):
    """버튼·링크에 붙이는 툴팁 속성. 태그 안에 그대로 이어 붙인다:
    `f'<button class="btn"{ui.tip("세션을 띄운다")}>'`.

    `data-tip`(우리 상자)과 `title`(브라우저 기본·스크린리더)을 **함께** 낸다 —
    상자는 폰 롱프레스까지 닿고, title 은 CSS 가 못 미치는 자리를 받는다."""
    if not text:
        return ""
    t = esc(text)
    return f' data-tip="{t}" title="{t}"'


def pill(kind, text, ic=""):
    """상태 알약. kind: ok|warn|bad|acc|idle(acc 는 강조색 — 예약, 이슈 #20018). 색과 함께 반드시 글자를 낸다.
    ic 는 MSR ligature 이름(옛 이모지 접두 자리 — 아이콘 판)."""
    kind = kind if kind in ("ok", "warn", "bad", "acc", "idle") else "idle"
    ic_html = icon(ic) + " " if ic else ""
    return f'<span class="pill {kind}">{ic_html}{esc(text)}</span>'


def alert(title, detail, why=""):
    """실패를 **실패로** 보이게 하는 상자.

    '조용한 실패'(못 물어봤는데 "없습니다"로 보이는 것)를 막는 것이 이 부품의 존재
    이유다. 그래서 무엇이 안 됐는지(title)와 왜 그렇게 판단했는지(detail)를 둘 다
    낸다 — 사람이 폰에서 이걸 보고 '아무 일 없음'과 구분해야 한다."""
    why_html = f'<div class="why">{esc(why)}</div>' if why else ""
    return (f'<div class="alert"><b>{icon("warning")} {esc(title)}</b>{esc(detail)}'
            f"{why_html}</div>")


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
