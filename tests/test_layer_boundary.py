"""층 경계 그물(spec `specs/2026-10-06-console-split-design.md` 4절·10절).

관제소는 핵심과 플러그인으로 나뉘어 있다. 핵심은 관제소 디렉터리의 최상위 `*.py` 이고, 플러그인은
`plugins/<이름>/`(팀 선택)과 `watchdog-personal/<이름>/`(개인)이다 — 위치가 곧 층이다. 재는 것은 다섯이다.

- 핵심 목록(`CORE_MODULES`): 최상위 모듈은 모두 이 집합에 적혀 있어야 한다. 비핵심 기능은 최상위에
  두지 않고 플러그인 디렉터리로 낸다. 지운 모듈이 집합에 남아 있어도 실패다.
- 핵심 → 플러그인 간선은 0 이다(허용 목록 없음). 핵심은 등록 자리로만 플러그인을 받는다.
- 플러그인 → 다른 플러그인 간선도 0 이다. 테스트 파일만 예외 하나 — import 가 든 바로 그 함수 안에
  `find_spec("<이름>")` 건너뛰기가 있으면 된다. 이 그물이 끊는 것은 **import 층의 결합뿐**이다(아래
  `test_no_cross_plugin_import` 독스트링).
- 이름: 핵심과 플러그인을 통틀어 모듈 이름이 겹치지 않는다. 플러그인 디렉터리는 sys.path 에 평면으로
  얹히므로(`plugin_registry`) 겹치면 먼저 잡힌 쪽이 조용히 이긴다.
- 플러그인 디렉터리 꼴: `<이름>/plugin.py`, 이름은 정해 둔 팀 선택 넷·개인 묶음 셋 중 하나.

import 는 AST 로 센다. 함수 안의 지연 import 도 간선이다. 핵심 쪽 범위는 최상위 `*.py` 뿐이다
(`bin/`·`tests/` 는 재지 않는다). 2단계(#947)가 동결 목록을 0 으로 줄인 뒤 이 꼴로 닫았다(#1023).
"""
import ast
import os
import pathlib
import re

import pytest

import config
import test_fstring_311
from helpers import in_work_checkout, tree_py

WD = pathlib.Path(__file__).resolve().parent.parent
PLUGINS = WD / "plugins"


def _personal_layer(src, strict):
    """개인 층 자리(spec 3절) — `config.PERSONAL_SRC`(이슈 #2294 판 A, spec 3.4 표). 형제 자리 글자로 두면 관제소가 제
    레포로 나간 날 그 자리가 없어 개인 층 점검이 소리 없이 빠진다. 그래서 작업 체크아웃(`strict`)에서 비었거나 없으면
    **실패**하고, 그 밖(공개 레포 클론 — 개인 묶음이 없다)에서만 None(안 본다)이다."""
    if src and os.path.isdir(src):
        return pathlib.Path(src)
    if strict:
        pytest.fail(f"작업 체크아웃인데 개인 묶음 자리(config.PERSONAL_SRC)가 {'비었다' if not src else '없다: ' + src}"
                    " — 개인 층 경계를 재지 못한다(env WATCHDOG_PERSONAL_SRC 나 site [paths] personal_src)", pytrace=False)
    return None


def _personal():
    return _personal_layer(config.PERSONAL_SRC, in_work_checkout())

TEAM = ("edgesquare", "meetings", "google", "webpush", "gitbench", "dbbench", "apirun", "call")
# 개인 묶음(spec 3절)의 디렉터리 이름 — 홈 인프라와 폰 명령, Claude 계정, mangru, 주간 회고(이슈 #1476), 끝난 잡 tmp 비우기(이슈 #1502),
# 대화 기록 압축 보관(이슈 #20100).
PERSONAL_BUNDLES = ("home", "claude_accounts", "mangru", "weekly_retro", "jobs_sweep", "transcripts")
# 개인 층에서 플러그인이 아닌 디렉터리 — 관리자 명령(`bin/`), 143 팀 서버의 사이트 정본과 갱신·백업 명령, 컨테이너 틀
# (`server-143/`, 이슈 #2294 판 E). 옛 팀 콘솔 틀 `team-143/` 은 판 E 정리(2026-12-13)에서 걷었다.
# 등록부는 plugin.py 없는 디렉터리를 싣지 않는다. 이 둘만 비켜 간다 — 그 밖의 디렉터리는 플러그인 꼴을 갖춰야 한다.
PERSONAL_NON_PLUGIN = frozenset({"bin", "server-143"})
NAME_RE = re.compile(r"[a-z][a-z0-9_]*")

# 최상위 모듈 — 모두 핵심이다. 근거는 spec 3절 표.
CORE_MODULES = frozenset({
    # 핵심 — 화면 뼈대·설정·인증
    "config", "sitecfg", "wdhome", "ui", "tlsserve", "routes",
    "devdoor",                           # 직접 주소의 문 — 등록한 기기만 연다(이슈 #20757)
    "tokenturn", "putfile",              # 토큰 바꾸기와 그것이 쓰는 통째로 갈아 끼우기(이슈 #20757)
    "door_page",                         # 그 문이 등록하지 않은 기기에 내는 화면(이슈 #20757)
    "door_view",                         # 설정 「등록한 기기」 카드(이슈 #20757)
    "secretstore", "secretmask",        # 비밀값 보관·출력 가리기 — 콘솔과 `bin/secret-run` 이 함께 쓴다(이슈 #20726)
    "termcrypt",                        # PC 붙기의 암호(이슈 #20898) — `web/termwire.js` 의 짝, libcrypto 를 ctypes 로 부른다
    "termkeys",                         # 터미널을 허락한 기기 — 받기, 기기 파일, 걸음마다 누가 부르나(이슈 #20898)
    "termdoor",                         # 터미널의 콘솔 쪽 길 — 채널, 지킴이 띄우고 닫기(이슈 #20898)
    "term_view",                        # 터미널 화면의 문서 — 뼈대와 허락 전의 글(이슈 #20898)
    "termset_view",                     # 설정 「PC 에 붙기」 카드와 폼의 답(이슈 #20898)
    "termopen",                         # 현황과 검색 창에서 터미널과 원격 데스크톱을 여는 자리의 재료(이슈 #20898)
    "termhosts",                        # 붙을 PC 목록과 검증, 터미널 연 기록(이슈 #20898)
    "termhold",                         # PC 붙기의 셸 지킴이(이슈 #20898) — 콘솔 밖에서 pty 하나를 쥔다, 관제소 모듈을 import 하지 않는다
    "secretask", "secret_page",          # 비밀값 카드 — 청하기·넣기·꺼내기·쓸어 지우기와 값 넣는 화면(이슈 #20726)
    "settle",                           # 묻지 않고 정하기 — 정할지 물을지, 기록, 브레이크(이슈 #20794)
    "settleflip",                       # 정한 것을 뒤집는 길(이슈 #20794)
    "said",                             # 사람 말 목록과 처리(이슈 #20836)
    "scopeout",                         # 합격선의 「밖」 맞추기(이슈 #20836)
    "settled_page",                     # 저녁 한 장 — 세션이 정한 것을 하루씩 모아 보인다(이슈 #20794)
    "proofask", "proof_page",            # 상자가 청한 독립 확인 — 받기·카드·띄우기·판정과 그 화면(이슈 #20731)
    "boxreport",                         # API 세션이 올린 리포트의 확인 수와 열람 화면(이슈 #20731)
    "secretgate",                        # 저장하기 앞에서 비밀값을 막는 문 — 콘솔의 모든 POST 를 훑는다(이슈 #20765)
    "instances",                         # 벌 이름·벌 목록 판정 — 한 계정 여러 벌(이슈 #20204 판 2)
    "installrec",                        # 설치 기록의 갈래(팀·공개)와 떠난 뒤 클론 자리(이슈 #20573)
    "installjoin",                       # `bin/install --join` 의 합류 준비 — 토큰·팀 버전·마지막 줄(이슈 #20573)
    "driver",                            # 세션 구동기 자리와 계약 — Claude 는 핵심이, API 는 플러그인이 넣는다(이슈 #20632)
    "siderun",                           # 일 하나를 일꾼에게 맡기고 보고 받기 — `bin/side-run`(이슈 #20731)
    "qr",                                # QR 칸 표·SVG 그리기 — 폰 앱 이음 카드(이슈 #20594 판 2, 표준 라이브러리만)
    "teamtake",                          # 팀 버전 묻기·견주기·클론 옮기기(이슈 #20574)
    "instowner",                         # 세션 소속 판정 — 다른 벌 원장 읽기 전용(이슈 #20204 판 3)
    "desk",                              # 한 창 여러 칸 셸 문서·칸 모드 판정(#20088)
    "stages",                            # 단계 지도 — 경로 → 단계·부모·뒤로 단추 이름(이슈 #20200)
    "stageshell",                        # 폰 단계 껍데기 문서·갈아타기 부트 판정(이슈 #20200 판 2)
    "stagelog", "stagereplay",           # 이슈 단계 바뀜 기록·원래 기록 굴리기(이슈 #20328 덩어리 ①)
    "view",                              # 보기 설정 — 테마·글자 크기 정본 값과 문서 뿌리 값 굽기(이슈 #20317)
    "cache", "defaults", "settings_page",
    "customer",                          # 고객 이름표와 제목 판정 — 프로젝트 화면과 google 플러그인이 함께 쓴다(#20789)
    "customer_log",                      # 고객 하나의 기록 모으기 — 고객 화면, 목록, 검색과 google 플러그인이 함께 쓴다(#20796)
    "customer_edit",                     # 그 화면의 고치기와 끝내기를 받는 주소(#20796)
    "customer_doors",                    # 다른 화면에서 고객 기록으로 들어오는 길 — 이슈 상세, 회의록, 비서(#20796)
    "customer_page",                     # 고객 하나의 화면 `/customers/<번호>` — 안 끝난 것과 지난 기록(#20796)
    "herask",                            # 「여기서 묻기」 인자·발사문·답 읽기(이슈 #20628)
    "herask_db",                         # 「여기서 묻기」 저장 — 표·상한·정리(이슈 #20628)
    "herask_run",                        # 「여기서 묻기」 돌리기 — 부름·구독·끊기(이슈 #20628)
    "herask_src",                        # 「여기서 묻기」 원문 읽기 — 주소에서 화면과 같은 글을(이슈 #20628)
    "rules",  # 규칙 화면 재기(#20293)
    "rules_page",  # 규칙 화면 그리기(#20293)
    "rules_fix",  # 규칙 화면 맡기기 알맹이 — 표지·제목·본문·주인(#20293 판 2)
    "merge_settings",  # 설정 화면 머지 큐 절 — 선언 읽기·저장소 카드(이슈 #20168)
    "changes",                           # 화면 신선도 감시기·/fresh 긴 대기(이슈 #20004)
    "boxstat",                           # 타워 수집기 — 상태 표시줄의 CPU·메모리·온도·디스크·네트워크(이슈 #20109)
    "statusbar",                         # 상태 표시줄 — 문턱 표와 줄 칸·펼친 판 조각, GET /statusbar(이슈 #20109)
    "perf_view",                         # 현황 성능 탭 /infra — 값 JSON·뼈대·탭 줄(#20163)
    "pcmark", "pcs",                               # PC 등록부·표본·판정 — pc 표·pcs.json(#20228)
    "gpustat",                           # GPU 값 해석 — 이 머신(boxstat)과 등록 PC(pcperf)가 함께 쓴다(#20864)
    "pcperf",                            # 다른 PC 의 성능 값 — 받은 /proc·/sys 글을 boxstat 으로 셈한다(#20559)
    "pcnet",                             # PC 마다 오늘과 최근 1시간에 주고받은 양 — pcs-net.json(#20768)
    "front",                             # 앞문 — 직접 주소로 온 것을 다리의 소켓으로 넘기는 유닛 넷(#20676 판 8)
    "pcaddr",                            # 이름이 안 풀리면 마지막으로 닿은 주소로 — `bin/pc-ssh` 가 부른다(#20797)
    "pcagent",                           # PC 쪽 프로그램 — PC 에 한 파일만 복사된다, 표준 라이브러리만(#20228)
    "heavyline",                         # 무거운 시험 한 줄의 판정(순수) — `pcs` 가 차례를 준다(#20701)
    "linewords",                         # 무거운 시험 줄의 글(순수) — 머지 큐·이슈 행·PC 카드가 함께 읽는다(#2669)
    "lineseat",                          # 무거운 시험 줄의 자리 — 붙어 기다릴 수 없는 쪽이 두고 가는 원장 행(#20701)
    "linepump",                          # 그 자리들의 펌프 — 콘솔 스레드가 차례를 묻고 띄운다(#20701)
    "line_view",                         # 머지 큐 맨 위 「무거운 시험 줄」 블록 그리기(#2669)
    "linestate",                         # 그 줄의 모습을 원장에서 읽는다 — 머지 큐·이슈 행·PC 카드의 재료(#2669)
    "mergebundle",                       # 한 게이트로 묶을 머지 요청 고르기(순수, #20701)
    "lineshadow",                        # 원장에서 같은 PC 에 겹쳐 돈 구간 — `bin/line-shadow` 가 센다(#20701)
    "pcpick",                            # 새 이슈의 세션을 띄울 PC 고르기(#20676)
    "pcgoes", "pccheck",                 # 등록한 PC 로 갈 일과 점검(이슈 #20730)
    "pcleave",                           # 작업자가 세션을 그만 받게 하고 놓은 것을 거둔다(#20676)
    "pcready",                           # 작업자 PC 의 갖출 것을 보고 적는다(#20676)
    "pcown",                             # 세션을 받을 PC 에 누구의 작업자인지 적는다 — 그 PC 의 python3 에 흘려 넣는다(#20676)
    "pcsnap",                            # 작업본 스냅숏·PC 로 push·sync 묶음(#20228)
    "copystate",                         # 사본 상태 파일 — 화면과 점검이 읽는다(#20676)
    "consolecopy",                       # 사본 보내기(#20676)
    "consolecopy_restore",               # 사본 되살리기 — 사본 PC 에 한 파일만 놓인다, 표준 라이브러리만(#20676)
    "wipsnap",                           # 커밋 안 한 변경을 refs/wip 에 떠 두기 — 사본 PC 로 함께 간다(#20676)
    "pcrun",                             # 무거운 실행 보내기 — 줄 서기·실행 고리(#20228)
    "pclost_view",                       # 끊긴 PC 의 띠와 「기다린다」·「옮긴다」(#20676)
    "pc_view",                           # PC 화면의 주소·폼 동작·값 꼴 — 화면은 판 2 뒤 작업(#20228)
    "confline",                          # 설정 「PC」 카드의 「구성」 줄 — 지금 구성과 칠 명령(#20676)
    "plaindiff",                         # 일반 대화의 바뀐 파일, 고치기 시작한 줄, 「이슈로 바꾸기」 확인 판(#20544)
    "phoneslot",                                         # 폰 하단 끝 단추에 둘 것 — 조수·대화(#20544)
    "plainchat", "plainlist", "plainpage", "plainpush",   # 일반 대화(「대화」)의 값과 동작, 화면, 폰 알림 — plain_chat 표(#20544)
    "plainoutside",                      # 관제소 밖에서 연 세션을 대화로 열기(#20544 판 2)
    "menucount",                         # 메뉴 숫자 셈과 들고 있기·/menu-counts(이슈 #20115)
    "hotkeys", "keys_page", "keyuse", "palette", "jump",
    "keytable",                          # 키 표 하나 — /keys 고정 키·키 자산(겹침·툴팁)의 정본(이슈 #2345 판단 18)
    "mymenu",                            # 개인 모드 내 메뉴 저장값 menu.mine(이슈 #1647)
    "mylinks",                           # 내 링크 저장값 links.mine — 메뉴 바로가기 맨 앞(이슈 #20434)
    "mylinks_view",                      # 설정 화면 「내 링크」·「켤 때 빠진 것」 카드와 그 동작(이슈 #20434)
    "menu_days",                         # 내 메뉴 고치기 화면의 30일 연 날 셈(이슈 #1647) — 설계 #1647 8절·판 3 계획 「설계와 코드 어긋남」 2
    "mymenu_page",                       # 내 메뉴 고치기 화면 /settings/menu(이슈 #1647) — 설계 #1647 8절·판 3 계획 「설계와 코드 어긋남」 2
    "icon_scan", "heic", "imgcap", "console", "state_backup",
    "iconwords",                         # 뜻 사전 — 아이콘 이름과 단추 이름 틀·글자 남는 갈래(이슈 #20278)
    "rowacts",                           # 목록 행의 ⋯ 메뉴 정의와 「맡기기」 단추(이슈 #20619)
    "rowpanel",                          # 행 → 판 공용 부품 — 행 안 단추 0, 폰 시트·데스크톱 오른쪽 판(#2308 판 2)
    "decision_panel",                    # 결정 판 HTML 서버 함수 — 지금 손댈 것 결정 행·이슈 화면이 같이 쓴다(#2349)
    "dash_collect",                      # 대시보드 집계 — 창 29개를 tracker.db 읽기 전용으로 센다(#2386 판 1)
    "dash_judge",                        # 대시보드 판정 — 평소 범위·같은 요일·문턱을 순수 함수로(#2386 판 1)
    "dash_model",                        # 대시보드 모형 — 절·행·「살펴볼 것」을 dict 로(#2386 판 1)
    "dash_viz",                          # 대시보드 그림 — 행 막대·판 그림·한도 막대 인라인 SVG(#2386 판 2)
    "dashboard_page",                    # 「대시보드」 화면 /dashboard — 셸 뼈대와 다시 세는 본문(#2386 판 2)
    "voicefile",                         # 음성 메시지 녹음 소리의 자리와 보존(#20346)
    "usageprice",                        # 토큰 사용량 단가표·사이트 덮기·금액 셈 — 저장은 토큰만, 금액은 읽을 때 곱한다(#20436 판 2)
    "usagerole",                         # 하위 세션 역할 가르기 — 에이전트 종류 + 발사문 낱말 근사(#20436 판 2)
    "usagescan",                         # 토큰 사용량 모으기 — 대화 기록을 이어 읽어 usage.db 에 시간 칸 합계로(#20436 판 2)
    "usagecalc",                         # 토큰 사용량 셈 — 단가를 곱하고 이슈에 이어 합·축·못 센 회차·같은 일 비교를 낸다(#20436 판 2)
    "usagewin",                          # 토큰 사용량 화면이 읽는 셈 — 기간·견주기·계정 몫·회차 목록·캐시(#20436 판 3)
    "usageshare",                        # 토큰 사용량 합계를 팀 서버로 올리고 팀 합계를 받는다 — 접기·보내기·받기(#20436 판 4)
    "usage_page",                        # 토큰 사용량 화면 `/usage` — 세 탭(무엇이 먹었나·줄일 곳·가르기)과 이슈 상세(#20436 판 3)
    "pace",                              # 계정 사용 속도·소진 예상·판정 — 표본 기록을 읽어 잰다(#20511)
    # 핵심 — 알림함과 알림 단일 경로
    "notify", "notifshape", "notifications", "todos",
    "todos_model",                       # 할 일 한 화면의 재료 — 일곱 갈래 이름·기다린 시간·내 차례 이슈(#2145)
    "permask",                           # 권한 요청 폰 답 — 요청 표·1회용 키·알림·답하는 화면(#1992)
    # 핵심 — 이슈 트래커(결정·리포트·프로젝트 포함)
    "tracker", "issues", "issuestage", "decisions",
    "tooltoken",                         # 바깥 도구 토큰 표·하루 몫·출처 열쇠·발사문 머리(#20434 판 2)
    "fcm",                               # Firebase 로 푸시 한 건 보내기 — 키 파일·접근 토큰·잠깐 캐시(#20594 판 1)
    "wppush",                            # 관제소 자기 키로 폰에 웹 푸시 — VAPID 키·서명·보내기(#20775)
    "appdirect",                         # 바로 보내기 켜기·끄기·키 갈기·시험 알림(#20775)
    "applink",                           # 모바일 앱에 폰 잇기 — 코드·앱 토큰·푸시 길·치운 알림(#20594 판 1)
    "phonefiles",                        # 폰에서 옮긴 파일 지우기 — 폰이 알린 목록, 도구의 부탁, 폰의 결과(#20704 판 1)
    "appdoor",                           # 앱 문 /api/app/ 끝점 넷(#20594 판 1)
    "share_page",                        # 폰 공유로 온 파일을 넣을 자리 고르기 /app/share(#20652)
    "app_view",                          # 설정 「폰 앱」 카드(#20594 판 1)
    "apppush",                           # 폰 앱 발송처 — 알림을 폰마다 잠가 팀 서버로 보내고 거둔다(#20594 판 1)
    "livewatch_view",                    # 이 일 지켜보기의 이슈 화면 — 단추, 켜짐 줄, 켜고 끄기(#20791)
    "livewatch",                         # 이 일 지켜보기 — 이슈 하나의 단계를 폰 잠금 화면 알림에(#20791)
    "glance",                            # 한눈 알림 — 이 관제소 몫의 처리 중 수·PC 부하·결정 수와 켠 폰(#20886)
    "phoneanswer",                       # 폰 알림에서 바로 답하기 — 어느 결정에 단추를 다나와 알림 칸 `ask`(#20790)
    "pushrules",                         # 알림 싱크 공용 규칙 — 결정 장·답 카드 닫기·같은 대상 앞 장·앱에서 치운 알림(웹 푸시에서 옮김, #20594 판 1)
    "askgit_mcp",                        # 답 초안 세션의 읽기 전용 git MCP 서버(#20494 판 3)
    "askdraft",                          # 답 초안 세션 — 인자·발사문·결과 읽기, 실행·저절로 뜨는 길(#20494 판 3)
    "plugin_api",                        # 플러그인 약속 창구·API 판 막이(#20434 판 3) — plugin_registry 가 싣는 가벼운 모듈
    "plugin_check",                      # 플러그인 점검 — 읽기 점검과 따로 띄운 프로세스 실제 싣기(#20434 판 3, bin/plugin)
    "plugin_kit",                        # 플러그인 본보기 만들기·사이트 설정 고치기(#20434 판 3, bin/plugin new)
    "tooldoor",                          # 바깥 도구 문 /api/tool/v1/ 끝점 넷(#20434 판 2)
    "mine",                              # 「내가 할 일」 탭의 순수 모델 — 구획·차례·메모 토막·옮기기 표(#20152 판 1)
    "mine_view",                         # 「내가 할 일」 탭 그리기(#20152 판 1)
    "mineact",                           # 「내가 할 일」 옮기기·되돌리기 쓰기 길(#20152 판 1)
    "mineline",                          # 「내가 할 일」 한 줄 풀기 정본(#20152 판 2)
    "mineadd",                           # 「내가 할 일」 한 줄 담기·되돌리기 쓰기 길(#20152 판 2)
    "mineweek",                          # 「내가 할 일」 매주 하는 일의 순수 모델 — 차례 셈·발사 전 문·초안 상태(#20152 판 3)
    "mineweekact",                       # 「내가 할 일」 매주 하는 일 쓰기 길 — 차례 끝·건너뛰기·요일·초안 작업·되돌리기(#20152 판 3)
    "teamrange",                         # 팀 번호대 상한의 유일한 자리 — 서버와 콘솔이 함께 싣는다(#2294)
    "teamapi",                           # 팀 서버를 부르는 콘솔 쪽 얇은 클라이언트 — `watchdog team check`(#2294 판 B 2.5)
    "teamver",                           # 콘솔과 팀 서버의 판 상태·띠(#2294 판 D)
    "teamschema",                        # 팀 사본 동기화의 표·보낼 칸 트리거·`sync_applying` 표지(#2294 판 C 3.3)
    "teamapply",                         # 받은 변경을 로컬 사본에 넣기·레포·프로젝트 부딪힘(#2294 판 C 3.7)
    "askcopy",                           # 팀원 요청 사본 표 읽기 — 출처 글이 아니라 `team_ask` 행으로 요청을 안다(#20494 판 2)
    "askweb",                            # 팀원 요청 — 화면 폼이 팀 서버 요청 끝점을 부르는 얇은 층·이 PC 비밀값 훑기(#20494 판 2 Task 6)
    "around_page",                       # 이슈 둘레 화면 /issues/<번호>/around 의 쪽과 JSON(#20806)
    "askcard",                           # 팀원 요청 — 이슈 화면 첫머리의 요청 카드 조각과 그 폼(공 넘기기, #20494 판 2 Task 6)
    "asks_page",                         # 팀원 요청 — 목록 `/asks` 와 보내기 전 화면·보내기 폼(#20494 판 2 Task 7)
    "teamjobs",                          # 팀 작업 사본·읽기·손잡이 — 서버가 일정과 장부를 들고 실행기가 돌린다(#20223 판 3)
    "teamsync",                          # 팀 사본 동기화의 바탕 — 설정 키·서버 부르기·끊김·거절 표시(#2294 판 C)
    "teamnames",                         # 팀에 거는 메뉴 이름의 키 바꾸기와 사본 읽기(#20622)
    "teamnames_view",                    # `POST /settings/team` 의 메뉴·묶음 이름 갈래(#20622)
    "teamset",                           # 팀 기본값·잠금의 콘솔 사본 — 받기·채우기·떠나기·걸기·캐시 데우기(#20575)
    "teamset_notes",                     # 팀에 걸 때 확인받는 칸의 결과 문장 — 확인받는 칸 묶음과 안 받는 칸 묶음(#20575)
    "teamset_view",                      # 설정 화면의 팀 줄·⋯ 메뉴·보기 단추와 `POST /settings/team`(#20575)
    "factory_basket",                    # 담은 공장값과 올린 벌, 담을 수 있는지의 판정(#20509)
    "factory_view",                      # 설정 화면의 공장값 줄·⋯ 구획·「공장값 바꾸기」 카드와 `POST /settings/factory`(#20509)
    "factory_issue",                     # 담은 공장값을 올리는 이슈 글(#20509)
    "workspan",                          # 이어 생긴 이슈와 일(work) — from_id 채우기·일 계산(#20134 판 2)
    "widefind",                          # 이슈 목록 칸 낱말 넓히기 — 내 글 맞춤·본문 층 재료(#20525 판 1)
    "nearfind",                          # 이슈 목록 필터 칸의 제목 층 — 끝난 이슈·느슨한 맞춤(#20645)
    "teampush",                          # 보내기·접기·얼리기·바꿔 달기(#2294 판 C 3.4·3.5)
    "teampull",                          # 받기·커서·세대 다시 받기·본문 내려받기(#2294 판 C 3.7)
    "teampromote",                       # 팀으로 올리기 — 못 닿아 만든 팀 이슈·조각 자동 올리기(#2294 판 C 3.6)
    "sealfwd",                           # 봉한 옛 번호로 친 CLI 쓰기를 새 팀 번호로 넘긴다(#20080)
    "screensend",                        # 화면 보내기 창의 보낼 곳 목록 — 읽기만(#20110)
    "commitfix",                         # 팀으로 올린 이슈 브랜치의 옛 번호 커밋 접두 고치기(#20080)
    "team_page",                         # `/team` 동기화 상태 화면 — 막힌 줄 다시 보내기·버리기(#2294 판 C 3.10)
    "auth",                             # 요청의 「누구」·로그인 세션·CSRF·실행기 토큰(팀 콘솔 P3, #1157)
    "people",                            # 사람·실행기·권한 표·사람 설정(팀 콘솔 P3, #1157)
    "migrate",                           # 업무 이슈를 팀 콘솔로 옮기기 — 타워 plan·export, 143 import(#1165)
    "decision_graph", "issue_report", "issue_file",
    "issue_report_view", "issue_file_view",   # 리포트·첨부의 화면 몫 — 저장 몫과 갈랐다(#2294 판 B 3.1)
    "pathrule",                          # 경로 정규형·내어 줄 타입 표 — codeview 에서 내렸다(#2294 판 B 3.1)
    "issue_summary", "issue_triage", "commits",
    "hold_review",                       # 보류 재고 — 오래된 보류를 결정으로 묻고 답을 옮긴다(#1325)
    "stalesweep",                        # 묵은 이슈 주 1회 정리 카드 — 안 띄운 채 멈춘 열린 이슈를 결정 한 장으로(#20259)
    "projects", "project_file", "inbox",
    "teammarks",                         # 팀 포털 화면 마크를 인박스 묶음으로 불러오기(#2182)
    "markbatch",                         # 팀원 콘솔의 보낼 마크 묶음 — 유예·조용한 시간·담당자에게 보내기(#20442)
    "manylaunch",                        # 이슈 여럿의 세션을 한 번에 띄우기 — 지금 몫과 대기열 몫(#20897)
    "markreq",                           # 화면 마킹 요청 본문 꼴 — 짓기·읽기(#20442)
    "markonce",                          # 같은 마크는 한 번만 담는다 — 답을 못 듣고 떠난 화면의 되풀이 막이(#20568)
    "verdict", "recent", "plan",
    "timeline",                          # 이슈 상세 시간순 기록(#1081)
    "talkdraft",                         # 대화 글 칸에 쓰던 글과 첨부를 기기 사이에 잇는다(#20783)
    "viewing",                           # 대화 면을 보는 중이면 새 결정 알림을 미룬다(#20173)
    "issue_docs",                        # 이슈 상세 「이 판의 문서」 칸(#1331)
    "issue_face",                        # 이슈 상세 정보 면의 작은 사실(#20621)
    "issue_rel",                         # 이슈 상세 옆 칸의 「관계」 — 요건·계보·선행·병합(#20621)
    "issuegraph",                        # 이슈 둘레 그림의 자료 — 이음 다섯·찾기·들머리 판정(#20806)
    "issuemap",                          # 「전체 지도」의 곳 나누기와 자리 셈(#20806 판 3)
    "issuemap_shape",                    # 그 셈의 좌표 쪽 — 곳 안의 모양, 곳끼리 벌리기(#20806 판 3)
    "issuemap_job",                      # 그 셈을 날마다 돌려 `map_day` 에 적는 배치(#20806 판 3)
    "issuemap_names",                    # 그 지도의 곳 이름을 AI 로 짓는 배치와 자식(#20806 판 3)
    "map_page",                          # 「전체 지도」 화면 /map·값 /map/data(#20806 판 3)
    "issue_vals",                        # 이슈 상세 꼬리 줄에서 값 바꾸기 — 고르는 판의 속(#20621)
    "requirement",                       # 요건 줄 — 새 이슈를 어느 요건에 달지 정한다(#1556)
    "req_card",                          # 요건 — 이슈 상세 「관계」 칸의 요건 접이 속·폼·지정 제안 줄(#1556)
    "pan_ledger",                        # 판 장부 — 읽기·상태 줄·문지기(#1779)
    "farwait",                            # 다른 PC 를 기다리며 맡겨 둔 답과 회차(#20676)
    "relaylate",                          # 관제소에 못 적은 이어달리기 기록(#20676)
    "condwake",                          # 기다림의 깨울 대상 표지 — 읽기·검사(#20348)
    "reserve",                           # 예약 판정과 낱말 — 판 장부에서 계산(#20018)
    "resvtime",                          # 예약 때(날짜·시각) 글과 판정 — 순수 함수(#20485 3-2)
    "resvact",                           # 예약 걸기와 취소 — 판 장부나 이슈 행에 적는다(#20018)
    "resv_view",                         # 예약 창 — 걸기·변경·취소·지금 띄우기(#20018)
    "recheck",                           # 다시 챙길 날 판정과 글 — 표준 라이브러리만(#20147)
    "recheckact",                        # 다시 챙길 날 넣기·지우기·되돌리기(#20147)
    "recheck_view",                      # 다시 챙길 날 창(#20147)
    "machinewait",                       # 기계가 깨울 세션인가 — 머지·push 기다림(#20142)
    "stuck",                             # 막혀 쉬는 세션이 무엇을 기다리나 — 물음·다른 세션·묻지 않고 멈춤(#20698)
    "acctroom",                          # 계정 여유 스냅숏 — 개인 플러그인이 적고 자동 발사 문이 읽는다(#20259)
    "limitwake",                         # 한도로 선 세션 깨우기 — 활성 계정에 여유가 생기면 한도 줄로 멈춘 세션을 깨운다(#20275)
    "servepy",                           # 콘솔을 다른 파이썬으로 갈아 태우기 — 되돌아가기 표식, 자식은 지금 파이썬(#20670)
    "malloctune",                        # 스레드별 C 메모리 구역 묶기 — 콘솔이 첫 스레드 전에 부른다(#2168)
    "issueload",                         # 프로세스를 이슈로 매기기 — 이슈 목록 행의 값 /issues/load(#20268)
    "outpulse",                          # 세션 기록의 출력량과 움직임 — 이슈 목록 진행 중 줄의 값(#20699)
    "pulse_view",                        # 진행 중 줄의 출력 칸·머리의 합·값 표 글(#20699)
    "issuelow",                          # 이슈 낮추기·되돌리기와 지키는 스레드(#20268)
    "limitcase",                         # 계정 한도·로그인 끊김으로 선 세션의 판정 하나 — 구획·꼬리·지금 줄·알림 카드가 같이 읽는다(#20290)
    "limitcard",                         # 한도 알림 카드 — 한 판에 카드 하나(표지 wd.acct), 판 상태·차례·소리(#20290)
    "launchgate",                        # 자동 발사 문 — 사람이 안 누른 발사가 띄우면 안 되는 까닭(#20018)
    "launch_answer",                     # 보통 결정 카드의 사람 답으로 위임대기 이슈를 띄워도 되나(#20724)
    "launchmode",                        # 이슈의 방향 — 이번 회차가 어디까지 하고 멈추나(#20611)
    "diagnose",                          # 이슈 진단 — 결론·근거 여섯 줄·누르면 바뀌는 것(#20018)
    "pan_check",                         # 매일 판 장부 점검 — 멈춘 것만 아침 한 건(#1779)
    "chain_state",                       # 사슬 상태 판정 — 갈래·끊김·재개 지점(이슈 #1947)
    "chain_cli",                         # `watchdog chain` 의 글 꼴(이슈 #1947)
    "chain_view",                        # 이슈 화면 「사슬」 보기 — 열린 사슬 목록 쪽·조각(이슈 #1956)
    "chain_words",                       # 사슬 상태 공용 낱말 — 판정·화면·CLI 가 함께 쓴다(이슈 #1955)
    "remind", "steward",                 # steward: 이슈 관리인(#914)
    "tailfacts",                         # 대화 기록 꼬리의 답 기억 — 세션 목록이 쓴다(#20664)
    "sessfacts",                         # 대화 기록 하나에서 나오는 사실 — 작업자 PC 와 함께 쓴다(#20676)
    "movedrow",                          # 다른 PC 로 옮겨 간 회차를 세션 행을 읽는 쪽이 가른다(#20676)
    "quarantine",                        # 옮긴 세션이 멈춘 것을 본 뒤에만 돌아온 작업자를 받아들인다(#20676)
    "mirror",                            # 작업자 PC 가 올려 보낸 기록·산 목록·사실을 적고 읽는다(#20676)
    "feeder",                            # 작업자 PC 의 세션 파일을 관제소 PC 로 올려 보낸다(#20676)
    "errand",                            # 관제소 PC 가 시킨 일을 작업자 PC 에서 돌린다(#20676)
    "hold",                              # 관제소 멈춤 스위치(#20676)
    "farjobs",                           # 작업자 PC 에서 도는 배치 몸통의 틀(#20676)
    "farside",                           # 창구 — 작업자 PC 의 읽기와 git 을 관제소 PC 에 내준다(#20676)
    "farpipe",                           # 창구로 잇는 관 — git 이 ssh 대신 부른다(#20676)
    "gather",                            # 모음 — 다른 PC 의 브랜치를 이 PC 의 저장소로(#20676)
    "wtread",                            # 워크트리를 읽는 층 — 다른 PC 의 것은 창구에 묻는다(#20676)
    "pcmove",                            # 끊긴 작업자의 이슈를 다른 PC 로 옮긴다(#20676)
    "movebench",                         # 관제소를 옮기기 앞에 같은 화면을 두 PC 에서 지어 견준다(#20676)
    "repolay",                           # 저장소를 작업자 PC 에 놓는다 — 유닛과 상태 파일(#20676)
    "repos_pcs",                         # 저장소 화면의 PC 쪽 — 어느 PC 에 있나, 놓기, 집 옮기기(#20676)
    "repohome",                          # 저장소의 집(머지가 도는 PC)을 보고 정한다(#20676)
    "mergehome",                         # 머지가 도는 PC 를 따라간다 — 집이 다른 PC 면 거기에 시킨다(#20676)
    "showhost",                          # 작업자 PC 가 `/show` 로 내줄 것을 적고 연다(#20676)
    "homefiles",                         # 상태 뿌리의 이름마다 쓰는 쪽 — 안 적은 이름은 시험이 진다(#20676)
    "subbrake",                          # subagent 맥락 브레이크 설정 → 훅이 읽는 파일(#20341)
    "disposition",                       # 판 밖 위임 처분 — 검사·효과·요약(#1963)
    # 핵심 — 머지 큐와 워크트리 백업
    "merge_queue", "merge_worker", "worktree_archive", "worktree_procs",
    "gatelog",
    "gatefail",                          # 게이트 로그의 진 시험 이름 읽기와 그 시험만 다시 돌기(#20121)
    "flakyfix",                          # 흔들리는 시험의 이슈를 세션에 맡기고 수리 세션에게 알린다(#20837)
    "redfollow",                         # 여러 번 진 머지 요청의 뒤 — 진단 세션, 결정 카드(#20837)
    "maincheck",                         # main 전체 시험 한 차례 — 탓 찾기와 발행(#20121)
    "mainfix",                           # main 빨강과 배포 되돌림의 수리 이슈 하나, 그 기록 파일(#20121)
    "autorepair",                        # 배치 세션과 자동 수리 이슈의 지금 — 잡 줄·「main 점검」·막힘 알림의 한 판정(#20277)
    "gate_stages", "merge_progress", "merge_band",   # 머지 진행 — 게이트 단계 가르기·띠 자료·띠 그림(#1328)
    "merge_rows",                                    # 머지 큐 행·줄 자료(#2413)
    "merge_rows_view",                               # 머지 큐 행·줄·절 그리기(#2413)
    "merge_lane",                                    # 머지 큐 줄 판 단계 재료·그림(#2413 판 3)
    "merge_halts",                                   # 오늘 머지 큐 정지 집계 한 줄(#20102)
    "merge_gate_view",                   # 게이트 로그 보기 화면(#1328 라운드 2)
    "merge_predict",                     # 등록 전 대기열 충돌 예측(#1539)
    "deployhold",                        # 관제소 배포를 main 전체 시험이 끝날 때까지 멈춰 둔다(#20816)
    "deploymark",                        # 배포 표 읽기·판정 — 머지 카드 배포됨·배포 전(#2298)
    "updateinfo",                        # 이 관제소 버전·최신 버전·업데이트 기록 읽기, 새 버전 확인(#20310)
    "updaterun",                         # 「지금 업데이트」 실행 기록·실행 전 검사·실행기 몸통(#20311)
    "autoupdate",                        # 새 버전 저절로 깔기 — 시간대·상태·알림·화면 한 줄(#20877)
    "typingmark",                        # 글 쓰는 중 때 하나 — 저절로 깔기가 치는 사람 앞에서 안 켜지게(#20877)
    "codestage",                         # 끝남 뒤 단계 셈(#2415) — 머지 요청 → 쓸 수 있음까지 단계
    "codestage_facts",                   # 끝남 뒤 단계 재료(#2415) — git 조상·배포 표·로그·조각 merge.lane
    "codestage_view",                    # 끝남 뒤 단계 그림 조각(#2415) — 아이콘·꼬리·띠·시트 몸통·다음 걸음 줄
    "statusline_merge",                  # 상태 줄 머지 칸의 수집기 — 진행률 재료·게이트 부하 캐시(#1862)
    "repos",                             # 저장소 등록부·선언·신뢰(팀 콘솔 P1, #1153)
    "repo_state",                        # 저장소 판정 — 무엇이 되고 왜 안 되나(#20028)
    "repo_add",                          # 저장소 더하기·묶기·켜기·끄기의 서버 몫(#20028 판 3)
    "repo_pick",                         # 저장소 고르기 공용 부품 — 이슈 상세·기술지원·인박스·맡길 거리(#20028 판 2)
    "repo_suggest",                      # 「안 정함」 이슈 저장소 제안·꼬리표 제목 어긋남 규칙의 정본 — 표는 사이트 설정(#20179 판 5)
    "repo_panel",                        # 「안 정함」 정리 칸 고르는 판 조각(#20179 판 5 작업 3)
    "scope",                             # 보는 저장소 낱말과 기기 쿠키 — 범위 키↔낱말, 요청 들머리 판정(#20179 판 4)
    "scope_picker",                      # 보는 저장소 고르개 판 조각 `/scope/picker`·「다른 저장소 n」 셈(#20179 판 4 작업 7)
    "repos_page",                        # 「저장소」 화면 /repos — 판정을 행과 판으로(#20028)
    "repos_steps",                       # 저장소 더하기·묶기·끄고 켜기의 걸음 화면과 길(#20028 판 3)
    "update_team",                       # 업데이트 화면의 팀 갈래 — 머리·「팀 버전」 줄·업데이트 기준·확인 창 글(#20574)
    "update_page",                       # 「업데이트」 화면 /update — 버전·최신 버전·업데이트 기록(#20310)
    "skyline_model",                     # 이슈 스카이라인 모형 — 단계 칸·건물 높이·기준선·병목·문제 표지(#20328 판 2)
    "skyline_replay",                    # 이슈 스카이라인 재생 모형 — 처음 상태 + 덮어쓰기 사건, 창 끝 맞춤·칸 폭 최대·시간 띠(#20328 판 3)
    "river_page",                        # 「최근 2주」 화면 /river·값 /river/data(#20806 판 2)
    "skyline_page",                      # 「이슈 스카이라인」 화면 /skyline·값 /skyline/data(#20328 판 2)
    "work",                              # 일 표와 내장 실행기(팀 콘솔 P1, #1153)
    "repo_jobs",                         # 저장소 선언 작업 해석·command 일(팀 콘솔 P2, #1155)
    # 핵심 — 세션 발사·조정자·한 세션 가드
    "claude_run", "dispatch", "sessguard",
    "sessionchat", "peersock", "transcript",
    "bgtasks",                           # 세션 기록에서 읽은 도는 백그라운드 작업 표(이슈 #20124)
    "sessionctl",                        # 세션 대화의 멈춤·끄기 — 표식 파일·session_ctl 표·정리 쓸기(#2112)
    "seelook",                           # 결정 카드에 단 주소를 올리기 전에 폰 폭으로 열어 보기(#20827)
    "showkept", "showreg",               # 세션이 보여 줄 것 등록부 — show 표·허용 자리·포트 검사(#20059)
    "showroute",                         # 콘솔 `/show/<열쇠>/` — 등록한 폴더·서버 내기(#20059)
    "showpage",                          # 「보여 주는 화면」 /show — 등록한 것의 목록·끄기·팀에 보여 주기 링크(#20059)
    "showproxy",                         # `/show/` 사외 대리 — 쿠키 자리·주소 바꾸기·메서드 되돌리기(#20059)
    "sessionwake",                       # 세션 대화의 깨우기 일 — 이어 띄우기·등록 확인·받아 둔 글 넘기기(#2112)
    "sessionacts",                       # 세션 대화 패널의 조작 몸통 — 카드 답·끄고 답 보내기·다시 보내기·거두기(#2112)
    "chatsched",                         # 보내기 전 글 — 임시저장·예약 발송(#20289)
    "chathold",                          # 보낸 글을 몇 초 들고 있다가 넘기기(#20705)
    "sentact",                           # 보낸 글의 지금 상태와 취소·멈춤(#20705)
    "chatstt",                           # 음성 메시지 받아쓰기와 보내기(#20346)
    "calllog",                           # 통화 기록 두 표를 읽고 쓰는 곳(#20871)
    "calldoor",                          # 통화 주소 `/call/…` 의 몸통(#20871)
    "photonote",                         # 사진을 올리는 브라우저의 길 `/app/share/photo`·`/app/share/meets`(#20792)
    "callhand",                          # 통화에서 맡긴 말을 보내기 길로 넘긴다(#20871)
    "chatstt_view",                      # 음성 메시지 화면 조각 — 재생 줄·받아쓰는 말풍선(#20347)
    "chatsched_view",                    # 보내기 전 글 화면 조각 — 「보내는 때」 메뉴·말풍선(#20289 판 2)
    "talkflow",                          # 이슈 대화 면의 데이터 — 세션 실·회차·이음매 종류(#2245)
    "talkhl",                            # 이슈 대화 면의 칠하기 — 렉서·줄 단위 칠하기·내용 지문 메모(#2245 판 2)
    "talkview",                          # 이슈 대화 면의 흐름 그리기 — 이력 한 줄·이음매·묶음·받는 세션 조각(#2245)
    "talkpair",                          # 내 글과 답의 짝 — 답 잇기 순수 함수와 기록 읽기(#20883)
    "talkpair_view",                     # 대화 끝에 서는 내 글과 답의 마크업(#20883)
    "talklist",                          # 대화 목록 — 이슈 하나 한 줄의 행 짓기와 /sessions 대화 보기(#2348)
    "talkacts",                          # 대화 ⋮ 메뉴의 고정·다음 회차 모델·되돌리기 몸통(#20061)
    "talkmine",                          # 대화 면 내 글 목록 — 항목·판 표시·조각 뿌리 수(#20071)
    "talkfind",                          # 대화 면 이 대화에서 찾기 — 모든 회차 훑기·줄 열쇠(#20301)
    "talkdrawer",                        # 대화 면 ＋ 서랍 칸 표와 차례 저장 talk.drawer(#20071)
    "myreq",                             # 내 글 공용 조각 — 친 답 가르기·인계 사슬·보내기 전 글(#20161, 화면은 #20558 로 걷음)
    "slashcmds",                         # 대화 입력칸 「/」 목록의 받는 세션 스킬·명령 — 디스크 훑기와 캐시(#20099)
    "talkmedia",                         # 이슈 대화 면의 미디어 순수 함수 — 오디오·비디오 판별·그림 경로·`/f/` 주소(#2245 판 3)
    "fieldstart",                        # 기술지원 시작 — 이슈·지침·발사·살려 둠 한 번에(#2022)
    "fieldwin",                          # 기술지원 창 묶기·상태 낱말·지난 창(#20243 판 3)
    "connectstart",                      # 내 도구 이어 붙이기 세션 시작 — 이슈·지침·발사 한 번에(#20434 판 4)
    "connect_view",                      # 설정 화면 「내 도구 잇기」 카드(#20434 판 4)
    "newround",                          # 이어 띄울 수 없는 대화에서 보낸 글이 새 회차를 띄운다(#20808)
    "forcerelay",                        # 새 세션으로 넘어가기 — 기록으로 짓는 인계문·session-tail(#20300)
    "claudedirs",                        # 계정 문맥 — 세션 루트와 발사 env 를 계정 디렉터리로(무인 계정 풀, #1163)
    "oauthusage",                        # 사용량 읽기·읽기용 사슬 갱신 — 개인 /infra/claude 와 공용 실행기 계정 풀이 함께(무인 계정 풀, #1163)
    "secretary",                         # 조수 — 발사문(지침·원장·세대)(#20111)
    "secretary_ledger",                  # 조수 원장 — 조수 이슈 본문 구획의 읽기·형식 검사(#20111)
    "tempsec",                           # 임시 조수 — 만들기·띄우기·접기·끊김과 늦은 세션 쓸기(#20111 판 3)
    "termend",                           # 터미널에서 연 세션을 사람이 화면에서 끄는 길(#20729)
    "secretary_board",                   # 조수 판 — 낱말·목록·볼 것 수·`/secretary` 행선지(#20111 판 3)
    "coord", "ledger", "preflight",
    "workledger", "sessionlist", "sessionsteps",
    "flow", "flow_view",                 # 작업 흐름 행 모델과 그림(#1082)
    "stucksheet",                        # 막힌 이슈 한 장의 판정 — 내가 풀 것·저절로 풀릴 것·까닭·단추(#20795)
    "stuck_page",                        # 막힌 이슈 화면의 쪽·목록 조각·JSON(#20795)
    "issuegroup",                        # 이슈 목록의 묶음 판정 — 어디에 서나·언제·사실·차례(#20762)
    "group_view",                        # 그 묶음의 그림 — 머리·접이·행의 속(#20762)
    "donefacts",                         # 끝난 행 사실 — 후속 찾기·리포트·세션 수(#2417)
    "handdep",                           # 인계로 닫힌 선행을 받은 이슈로 옮기기(#20539)
    "made_view",                         # 이슈 화면 「만든 순」 보기(#2344 판 2)
    "newissue",                          # 이슈 화면 「새 이슈 판」 — 폼·한 번 길(#2344 판 3)
    "now_model", "now_view",             # 옛 첫 화면 「지금」 행 모델과 그림(#1214)
    "next_action", "next_view",          # 다음 할 일 판정·열람 기록과 그림(#1327)
    "oldissues",                         # 없앤 상태별 목록의 옛 주소 표(#20619)
    "delegate_model", "delegate_view",   # 맡길 거리 모델과 그림(#1228)
    "prebuild",                          # 미리 짓기 저장소·판정·짓기 프로세스 관리(#20060 판 3)
    "onelook",                           # 화면 하나를 짓는 동안 같은 것을 한 번만 읽기(#20853)
    "prebuild_worker",                   # 미리 짓기 프로세스 — 파이프로 받아 대상 화면을 읽기 전용으로 그린다(#20060 판 3)
    # 핵심 — 관제소 PC 와 작업자 PC 나누기
    "hubturn",                           # 관제소를 옮길 때 DB 의 관점 뒤집기 — 칸·저장소 자리·일·번호(#20676 판 8)
    "console_move",                      # 관제소를 옮기는 명령의 차례와 되돌리기(#20676)
    "seat",                              # 관제소의 자리에 앉고 내리기(#20676)
    "copywatch",                         # 사본 PC 에서 관제소의 사라짐을 본다(#20676)
    "fromcopy",                          # 사본으로 관제소를 켜기(#20676)
    "ownerask",                          # 되살아난 옛 관제소가 작업자에 묻고 물러난다(#20676)
    "owner",                             # 이 PC 가 관제소 PC 인가 — owner.json(#20676)
    "dbdoor",                            # DB 문 — 다른 PC 의 `tracker.connect` 가 여는 것(#20676)
    "pclink",                            # 다리 — 작업자 PC 에 ssh 를 이어 DB 문을 놓는다(#20676)
    "pccode",                            # 작업자 PC 에 줄 코드 묶음과 사이트 설정(#20676)
    "slimdb",                            # 작은 읽기 사본 — 상태 줄·삭제 막이·subagent 모델 훅이 작업자 PC 에서 읽는다(#20676)
    # 핵심 — 배치 엔진
    "batch",
    # 핵심 — 코드 뷰어
    "codeview", "codecache", "codetrace",
    "symbols", "gitlog", "codeopen", "codepick",
    "codeinbox", "codesend", "livediff",
    "preview", "links",
    "remotebranch",                      # ref 전체 목록·팀원 판정·목록 소속 대조·손맛 값(#1374)
    "fetchstate",                        # 받기 번호·상태·결과 — 머지 큐 받기와 한 수열(#1374)
    "codeseen",                          # 본 기록 표 code_seen·code_seen_hold 와 본 뒤 범위 계산(#1374)
    "remoteview",                        # 원격 보기 워크트리 git 동작·진행 작업(#1374)
    # 핵심 — 대화 검색
    "search", "searchq", "talk",
    "textindex", "indexer", "searchstream",   # 본문 색인 질의·색인기·흘려보내기(#1382)
    "linegrep", "searchscan",            # 단추가 켜진 검색의 원문 훑기 — 이름 줄은 rg, 본문은 따로 띄운 파이썬(#20646)
    "findlist",                          # 검색 창에 싣는 화면 목록 원천·맞춤(#20485 6-1)
    "fileview",                          # 저장소 밖 허용 자리 파일 보기 /f/(#1409)
    "searchrecent",                      # 통합검색 사람별 최근 기록·클릭·보존(#1409)
    "namematch", "hangul",               # 이름 매처·두벌식 자판과 초성(#1409)
    "searchui", "nameindex",                        # 통합검색 화면 상수 — 종류별 아이콘(#1409)
    "namesrc",                           # 이름 색인 원천 — 색인기 쪽, 검색 경로 밖(#1409)
    "searchrank",                        # 통합검색 순위 열쇠 — 화면 rankKey 와 한 고정 표(#1409)
    "searchpreview",                     # 검색 창 미리보기 몸통 /search/preview(#1409 T11)
    "changesrc",                         # 브랜치·워크트리 변경분 모으기 — 색인기 쪽, 검색 경로 밖(#1722)
    "branchsearch",                      # 브랜치·워크트리 변경분 검색 쪽 — 목록·슬롯 읽기만(#1722)
    # 핵심 — 플러그인 등록부와 자리
    "plugin_registry",
    "pubgate",                           # 발행 경계 상수 — 프로젝트 플러그인 목록(4단계 판 A·B)
    "gateroom",                          # 머지 게이트가 도는 동안 세션의 무거운 실행을 뒤로(이슈 #20816)
    "fullslots",                         # 게이트 밖 전체 시험의 자리·nice·워커 상한(루트 conftest 훅, 2026-12-04)
    "release",                           # 발행 번호·호환 번호 읽기(#2294 판 A spec 3.7)
    "relayproto",                        # 사외 길 중계 규약 — 서버 허브와 콘솔 나가는 연결이 함께 쓴다(#2294 판 F 3.2)
    "relay_client",                      # 사외 길 콘솔 쪽 나가는 연결 — 서버가 보낸 브라우저 요청을 프로세스 안 핸들러로(#2294 판 F 3.7)
    "relayreach",                        # 알림·링크 물러서기 — 도메인·사내·직접 판정과 relay.reach 칸(#20219 판 3)
    "isolate",                           # 격리 머리 한 벌(CSP·CORS) — 사외 `/screen/`·`/show/` 가 같이 쓴다(#20059)
    "tick",                              # 주기 작업 자리(⑤)와 핵심 tick 러너
    "dbguard",                           # 운영 DB 지킴이 — 파일 열기 막이와 깨짐 점검(#1837)
    "navlog",                            # 이동 기록(ops.log move=) 읽기 — 느려짐 점검과 재는 도구가 함께 쓴다(#20671)
    "selfcheck",                         # 핵심 자체 점검 — 백업 신선도와 TLS 만료(#1051)
    "retention",                         # 보관 정책 대장 — 자리 측정·기록·전이 알림(#2325)
    "tmpsweep",                          # 임시 폴더 정리와 전체 시험 앞의 자리 막이(#20354)
    "timers",                            # 이 기계의 systemd 타이머 — 허용 목록·상태 판정·캐시·끈 기록(#20223 판 2)
    "retract",                           # 해소된 폰 알림 거두기 — tick 이 돈다(#2354)
    "retention_page",                    # 「보관 현황」 화면 /retention(#2325)
    "retention_clean",                   # 보관 현황 비우기 — 목록·기록 파일·자식 유닛·ops 두 동작(#20485)
    "retention_clean_page",              # 보관 현황 비우기의 목록·확인·기록 화면(#20485)
    "retention_far",                      # 다른 PC 의 보관 자리 비우기 — 관제소의 처리기와 그 PC 의 몸통(#20676)
    "state",                             # 상태 파일 load/save/전이
    "ops",                               # 동작 목록 자리(⑧) — relay 셋과 검증
    "posted",                            # 관제소가 세션에 넣은 글 알아보기 — 대화창이 누구 글로 그릴지(#20899)
    "prompt_pieces",                     # 프롬프트 조각 자리(⑨)
    "sessionref",                        # 세션 제공자 자리(⑦)
    "docs_page",                         # 문서 목록·관제소 묶음(브랜드 매뉴얼은 esq_docs 제공자)
    "docsections",                       # 관제소 문서 절 가르기·절 주소(허브·md 화면, 판 2 색인기가 함께 부른다 — #1619)
    "issuesec",                          # 이슈 본문의 절 주소와 그 절만의 조각 — 결정 카드의 「볼 것」(이슈 #20839)
    "sinks",
    "units",                             # 유닛 템플릿 렌더(#1053)
    "timerless",                         # systemd 없는 자리의 주기 일(#20097)
    "mdrender",                          # md 렌더러
    "textlinks",                         # 글 속 경로 → 관제소 읽기 화면 주소 판정 — 실재하는 것만 링크(#1638)
})


def _core_dir_modules():
    return {p.stem: p for p in WD.glob("*.py") if p.stem != "conftest"}


def _plugin_dirs():
    """(묶음 종류, 디렉터리) — 팀 선택은 plugins/, 개인은 watchdog-personal/."""
    out = []
    for root, kind in ((PLUGINS, "team"), (_personal(), "personal")):
        if root is None or not root.is_dir():
            continue
        for d in sorted(root.iterdir()):
            if d.is_dir() and not d.name.startswith(("_", ".")):
                if kind == "personal" and d.name in PERSONAL_NON_PLUGIN:
                    continue
                out.append((kind, d))
    return out


# 경로로 고유 이름을 붙여 싣는 선언 파일 — 플러그인마다 같은 이름이 정상이다. `plugin.py` 는 등록부가
# 싣는다. 이 이름을 `import` 하는 코드는 없어야 한다(머지 행 선언 `merge_repos.py` 는 퇴역했다 — 아래
# `test_plugins_ship_no_merge_repos`).
DECLARATION_FILES = frozenset({"plugin.py"})


def _owned_names(d):
    """그 플러그인이 sys.path 에 얹는 평면 이름 — 최상위 `*.py`(plugin.py 제외. 고유 이름으로 실린다)와
    하위 패키지(`__init__.py` 가 있는 디렉터리, tests 제외)."""
    names = {p.stem for p in d.glob("*.py") if p.name not in DECLARATION_FILES}
    names |= {s.name for s in d.iterdir()
              if s.is_dir() and s.name != "tests" and (s / "__init__.py").is_file()}
    return names


def _plugin_modules():
    """모듈 이름 → [경로]. 최상위 `*.py` 만(하위 패키지는 이름 겹침 대상이 아니다 — 지금 하나뿐)."""
    out = {}
    for _kind, d in _plugin_dirs():
        for p in sorted(d.glob("*.py")):
            if p.name not in DECLARATION_FILES:
                out.setdefault(p.stem, []).append(p)
    return out


def _import_nodes(tree):
    """(import 한 최상위 이름, 줄, 감싼 가장 안쪽 함수 노드 또는 None). 상대 import(level>0)는 제 패키지
    안이라 안 센다."""
    out = []

    def visit(node, func):
        for child in ast.iter_child_nodes(node):
            inner = child if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else func
            if isinstance(child, ast.Import):
                out.extend((a.name.split(".")[0], child.lineno, func) for a in child.names)
            elif isinstance(child, ast.ImportFrom) and child.level == 0 and child.module:
                out.append((child.module.split(".")[0], child.lineno, func))
            visit(child, inner)
    visit(tree, None)
    return out


def _guards_with_find_spec(func, name):
    """그 함수 몸통에 `find_spec("<name>")` 호출이 있나 — `importlib.util.find_spec` 처럼 어떤 속성 사슬이든
    끝이 find_spec 이고 첫 인자가 같은 이름의 문자열 상수여야 한다. 주석이나 다른 함수의 가드는 안 친다."""
    for node in ast.walk(func):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        f = node.func
        callee = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
        arg = node.args[0]
        if callee == "find_spec" and isinstance(arg, ast.Constant) and arg.value == name:
            return True
    return False


def _imported(path):
    return {n for n, _l, _f in _import_nodes(ast.parse(path.read_text(encoding="utf-8")))}


def _all_plugin_names():
    return {n for _k, d in _plugin_dirs() for n in _owned_names(d)}


def _core_edges():
    plugin_names, mods = _all_plugin_names(), _core_dir_modules()
    return {(m, t) for m, path in mods.items() for t in _imported(path) if t in plugin_names}


def _plugin_py_files(d):
    return [p for p in sorted(d.rglob("*.py")) if "__pycache__" not in p.parts]


def _cross_plugin_offenders():
    owners = {d: _owned_names(d) for _k, d in _plugin_dirs()}
    bad = []
    for d, mine in owners.items():
        others = {n: o.name for o, names in owners.items() if o != d for n in names}
        for path in _plugin_py_files(d):
            text = path.read_text(encoding="utf-8")
            in_tests = "tests" in path.relative_to(d).parts
            for name, line, func in _import_nodes(ast.parse(text)):
                if name not in others or name in mine:
                    continue
                if in_tests and func is not None and _guards_with_find_spec(func, name):
                    continue
                bad.append(f"{path.relative_to(WD.parent)}:{line} → {name}({others[name]})")
    return bad


def test_every_top_level_module_is_declared_core():
    missing = sorted(set(_core_dir_modules()) - CORE_MODULES)
    assert not missing, (f"CORE_MODULES 에 없는 최상위 모듈: {missing} — 핵심이면 CORE_MODULES 에 적고,"
                         " 핵심이 아니면 최상위에 두지 말고 `plugins/<이름>/`(팀 선택)이나"
                         " `watchdog-personal/<이름>/`(개인)으로 내라(spec 3절 표가 근거다)")


def test_core_list_has_no_stale_entry():
    stale = sorted(CORE_MODULES - set(_core_dir_modules()))
    assert not stale, (f"CORE_MODULES 에만 있는 이름: {stale} — 파일을 지웠거나 플러그인으로 옮겼다."
                       " CORE_MODULES 에서 지워라")


def test_module_names_are_unique_across_core_and_plugins():
    core = set(_core_dir_modules())
    clash = {n: [str(p) for p in places] for n, places in _plugin_modules().items()
             if n in core or len(places) > 1}
    assert not clash, f"모듈 이름이 겹친다(sys.path 에서 먼저 잡힌 쪽이 이긴다): {clash}"


def test_plugin_dirs_are_well_formed():
    for kind, d in _plugin_dirs():
        assert NAME_RE.fullmatch(d.name), f"{d}: 이름은 [a-z][a-z0-9_]* 꼴이어야 한다"
        assert (d / "plugin.py").is_file(), f"{d}: plugin.py(register(reg))가 없다"
        known = TEAM if kind == "team" else PERSONAL_BUNDLES
        assert d.name in known, f"{d}: 정해 둔 플러그인 이름이 아니다 — {sorted(known)}"
        # 핵심 테스트 여럿이 `from conftest import` 로 이름을 가져온다. 플러그인 tests/ 에
        # conftest.py 가 하나 더 있으면 한 프로세스에서 그 이름(conftest)을 가로챈다(실측).
        assert not (d / "tests" / "conftest.py").exists(), (
            f"{d}/tests/conftest.py 를 두지 마라 — 테스트 파일 머리에서 sys.path 를 잡아라")


def test_core_imports_no_plugin_module():
    edges = sorted(_core_edges())
    assert not edges, (f"핵심 → 플러그인 간선: {edges} — 핵심은 플러그인 쪽 모듈을 import 하지"
                       " 않는다. 기능을 플러그인 안으로 옮기거나 등록 자리로 풀어라")


def test_no_cross_plugin_import():
    """플러그인 사이의 **import 층 결합**만 끊는다 — 한 플러그인의 파일이 다른 플러그인 모듈 이름을 직접
    부르지 않는다. 등록부를 거친 결합(다른 플러그인이 넣는 조각·잡·제공자에 기대는 화면 단언)은 이 그물
    밖이다. 그래서 테스트의 find_spec 가드는 「그 모듈이 없을 때 그 칸만 건너뛴다」이지, 일부 플러그인만
    켠 테스트 레인을 받친다는 뜻이 아니다 — 그런 레인은 지원하지 않는다(핵심 테스트도 모듈 머리에서
    플러그인을 import 한다). 끈 꼴은 `test_all_plugins_off` 가 자식 프로세스로 잰다."""
    bad = _cross_plugin_offenders()
    assert not bad, (
        "플러그인이 다른 플러그인 모듈을 import 한다:\n  " + "\n  ".join(bad) + "\n"
        "운영 코드는 등록 자리(조각·제공자·잡)로 풀어라. 테스트는 함수 안에서 import 하고 **그 함수 안에**"
        ' `if importlib.util.find_spec("<이름>") is None: pytest.skip(...)` 를 둬라 — 모듈 머리 import 는'
        " 그 플러그인을 끈 실행에서 수집 오류가 난다(`importorskip` 은 깨진 import 도 건너뛰니 쓰지 않는다)")


# ── 프로젝트 플러그인 경계(4단계 판 A, 결정 1083.11·1083.12) ─────────────────
# 프로젝트 플러그인(`pubgate.PROJECT_PLUGINS`)은 관제소 레포에 들지 않고 제 프로젝트 레포로 따로 발행된다.
# 관제소 레인은 그 플러그인을 켜지 않지만, 켤 목록만으로는 「안 쓴다」를 못 막는다 — 테스트가 그 모듈을
# 직접 import 하거나 그 디렉터리를 경로로 가리킬 수 있다. 그래서 그 디렉터리 밖 `.py` 를 AST 로 훑는다.
# 독스트링과 주석은 대상이 아니다(옮긴 자리를 알려 주는 글이다).
# 밖: `tests/live/`(라이브 8097·사본 콘솔에 붙는 하네스 — 발행 트리 제외 후보, 판 B `PUBLISH_EXCLUDE`)와
# 기록·캐시 디렉터리(리터럴 그물과 같은 셋).
_BOUNDARY_SKIP_DIRS = {"evidence", "specs", "plans", "__pycache__", ".pytest_cache", "node_modules"}
_BOUNDARY_SKIP_PATHS = {pathlib.Path("tests", "live"), pathlib.Path("diff-report", "served"),
                        pathlib.Path("diff-report", ".run")}


def _docstring_ids(tree):
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
            first = n.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                out.add(id(first.value))
    return out


def _project_plugin_refs(tree, name, owned):
    """(줄, 무엇) — `owned`(그 플러그인의 평면 모듈 이름) import, 문자열 상수 안의 `plugins/<name>` 경로,
    `os.path.join(…, "plugins", "<name>", …)` 꼴로 이어 지은 경로."""
    hits = [(line, f"import {mod}") for mod, line, _f in _import_nodes(tree) if mod in owned]
    docs = _docstring_ids(tree)
    rx = re.compile(r"plugins[/\\]+" + re.escape(name) + r"\b")
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs \
                and rx.search(n.value):
            hits.append((n.lineno, f"경로 {n.value[:60]!r}"))
        elif isinstance(n, ast.Call):
            vals = [a.value if isinstance(a, ast.Constant) else None for a in n.args]
            if any(a == "plugins" and b == name for a, b in zip(vals, vals[1:])):
                hits.append((n.lineno, f'경로 조립 "plugins", "{name}"'))
    return hits


def _boundary_files(exclude):
    for p in tree_py(WD):
        rel = p.relative_to(WD)
        if any(part in _BOUNDARY_SKIP_DIRS for part in rel.parts):
            continue
        if any(rel.parts[:len(s.parts)] == s.parts for s in _BOUNDARY_SKIP_PATHS):
            continue
        if any(rel.parts[:len(e.parts)] == e.parts for e in exclude):
            continue
        yield p


def test_core_files_do_not_reference_project_plugin():
    """프로젝트 플러그인 디렉터리 밖의 관제소 파일은 그 플러그인 모듈을 import 하지 않고 그 디렉터리를 경로로
    가리키지 않는다 — 발행본(그 디렉터리를 뺀 트리)에서 그 자리가 수집 오류나 없는 파일이 된다. 그 플러그인의
    동작을 재는 테스트는 그 플러그인 `tests/` 에 둔다(레인 (2) 가 잰다)."""
    from pubgate import PROJECT_PLUGINS
    bad = []
    for name in PROJECT_PLUGINS:
        d = PLUGINS / name
        owned = _owned_names(d) if d.is_dir() else set()
        for p in _boundary_files([pathlib.Path("plugins", name)]):
            src = p.read_text(encoding="utf-8")
            if name not in src and not any(m in src for m in owned):       # 세 꼴 모두 이 이름 가운데 하나를 글자로 품는다 — 없는 파일은 안 푼다
                continue
            for line, what in _project_plugin_refs(ast.parse(src), name, owned):
                bad.append(f"{p.relative_to(WD)}:{line} → {name}: {what}")
    assert not bad, ("프로젝트 플러그인 밖 파일이 그 플러그인을 가리킨다:\n  " + "\n  ".join(bad)
                     + "\n그 플러그인의 동작을 재는 테스트는 그 플러그인 tests/ 로 옮기고, 핵심 동작을 재면서 그"
                       " 플러그인에 기대던 자리는 가짜 행·가짜 플러그인(tmp_path)으로 바꿔라")


def test_boundary_net_catches_the_three_shapes():
    """그물의 양 상태 — import·경로 상수·경로 조립 셋은 잡고, 독스트링·주석은 안 잡는다."""
    src = ('"""plugins/proj 를 말하는 독스트링."""\n'
           "# plugins/proj 주석\n"
           "import projmod\n"
           "P = 'tools/watchdog/plugins/proj/x.py'\n"
           "Q = os.path.join(WD, 'plugins', 'proj', 'tests')\n"
           "R = 'plugins/project-other'\n")
    hits = _project_plugin_refs(ast.parse(src), "proj", {"projmod"})
    assert [line for line, _w in hits] == [3, 4, 5], hits


# 새 핵심 파일(팀 콘솔 P1, #1153)은 저장소 키 리터럴과 개인 경로를 적지 않는다. 기존 파일의 리터럴은
# 이 그물 밖이다(하위 설계 3 의 9절) — 등록부가 채우기 전까지 지금 값을 지키는 자리라서다.
# 팀 콘솔 P3 의 새 핵심 파일(`people.py`·`auth.py`)은 `kind='claude'` 같은 사람 종류 글자가 있어 이 정규식 대신
# `test_auth_nets.py::test_new_core_no_repo_literals`(문자열 값 전체로 잰다)가 지킨다.
_NEW_CORE_FILES = ("repos.py", "work.py", "repo_jobs.py", "merge_lane.py", "repo_state.py", "repos_page.py",
                   "repo_pick.py", "repo_add.py", "repos_steps.py", "merge_settings.py", "repo_suggest.py",
                   "rules.py", "rules_page.py", "rules_fix.py")
_REPO_LITERAL_RES = (
    re.compile(r"""["'](edge|claude)["']"""),
    re.compile(r"~/git/"),
    re.compile(r"EdgeSquare"),
)


def test_new_core_has_no_repo_literal():
    bad = []
    for name in _NEW_CORE_FILES:
        text = (WD / name).read_text(encoding="utf-8")
        for rx in _REPO_LITERAL_RES:
            for m in rx.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                bad.append(f"{name}:{line} → {m.group(0)}")
    assert not bad, ("새 핵심 파일에 저장소 키·개인 경로 리터럴이 있다:\n  " + "\n  ".join(bad)
                     + "\n저장소 값은 등록부(`repos`)에서 받고, 파일에는 적지 마라")


# ── 플러그인은 머지 저장소 행을 내지 않는다(하위 설계 5 의 5절 6단계, P2 Task 11) ─────────────────
# 머지 행은 등록 표(`repo`·`executor_repo`)와 저장소에 커밋된 선언(`.watchdog/repo.toml`)에서만 온다.
# 플러그인 선언 파일(`merge_repos.py`)과 그것을 읽던 `config.plugin_merge_repos`·`_CORE_MERGE_REPOS` 는
# 퇴역했다 — 다시 생기면 등록 표 밖의 두 번째 정본이 된다.
def test_plugins_ship_no_merge_repos():
    import config
    found = []
    for root in (PLUGINS, _personal()):
        if root is not None and root.is_dir():
            found += [str(p.relative_to(root.parent)) for p in sorted(root.rglob("merge_repos.py"))]
    left = [n for n in ("plugin_merge_repos", "_CORE_MERGE_REPOS") if hasattr(config, n)]
    assert not found and not left, (
        f"플러그인 머지 행 선언 파일 {found} · config 에 남은 이름 {left} — 머지 행은 등록 표만 낸다"
        "(`watchdog repo add`)")


# ── 개인 층 자리(이슈 #2294 판 A 작업 4, spec 3.4 표) ──────────────────────────

@pytest.mark.parametrize("src", ["", "/nonexistent/watchdog-personal"])
def test_missing_personal_src_in_a_work_checkout_fails_instead_of_skipping(src):
    """작업 체크아웃에서 `PERSONAL_SRC` 가 비었거나 없는 자리면 개인 층을 건너뛰지 않고 실패한다."""
    with pytest.raises(pytest.fail.Exception):
        _personal_layer(src, True)
    assert _personal_layer(src, False) is None


@pytest.mark.parametrize("work,outcome", [(True, pytest.fail.Exception), (False, None)])
def test_personal_wires_strict_to_the_work_checkout_verdict(monkeypatch, work, outcome):
    """`_personal()` 이 작업 체크아웃 판정을 `strict` 로 넘긴다 — 지금 자리에서는 `PERSONAL_SRC` 가 늘 잡혀 그 갈래에
    닿지 않으므로 빈 값을 심어 잰다. 작업 체크아웃이면 실패(건너뜀 아님), 밖이면 None 이다(최종 리뷰 M5b)."""
    import sys
    monkeypatch.setattr(config, "PERSONAL_SRC", "")
    monkeypatch.setattr(sys.modules[__name__], "in_work_checkout", lambda: work)
    if outcome is None:
        assert _personal() is None
        return
    with pytest.raises((pytest.fail.Exception, pytest.skip.Exception)) as ei:
        _personal()
    assert ei.type is outcome


def test_personal_layer_is_measured_in_this_checkout():
    """지금 자리에서 개인 층을 실제로 잰다 — 개인 묶음 디렉터리가 하나라도 그물에 든다."""
    if not in_work_checkout():
        pytest.skip("작업 체크아웃 밖 사본(공개 레포) — 개인 묶음이 없다")
    root = _personal()
    assert root is not None and root == pathlib.Path(config.PERSONAL_SRC)
    assert any(kind == "personal" for kind, _d in _plugin_dirs()), "개인 층 플러그인이 하나도 안 잡혔다"


def test_sources_read_on_311():
    """저장소가 약속한 Python 3.11 이 못 읽는 f-string 이 없다 — 판정은 `tests/test_fstring_311.py`. 최상위 모듈 한 줄이면 콘솔이 통째로
    안 뜨는데 개발 머신은 더 새 판이라 다른 시험이 다 지나간다. 층 경계와 상관없지만 머지 큐의 짧은 점검에 드는 트리 그물이라 여기 둔다
    (이슈 #20509)."""
    files = test_fstring_311.sources()
    names = {p.relative_to(WD).as_posix() for p in files}
    assert {"console.py", "bin/issue-log", "server/conf.py", "plugins/google/plugin.py", "tests/helpers.py"} <= names   # 훑기가 비지 않았다
    assert not any(n.startswith("specs/") for n in names)
    bad = test_fstring_311.bad_lines(files)
    assert not bad, "Python 3.11 이 못 읽는 f-string — 안쪽 따옴표를 바꾸거나 값을 변수로 빼라:\n" + "\n".join(bad)
