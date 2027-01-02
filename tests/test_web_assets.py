"""셸 JS·CSS 의 파일 자리(이슈 #735·#738) — ui.py 에서 `web/<이름>.js`·`web/shell.css` 로 옮긴 블록.

옮긴 것은 글자뿐이다. 파이썬 이름(`ui.X_JS`)과 등록(`SHELL_JS_PARTS`, `_register_asset`)
은 그대로라, 이 파일은 **이름과 파일이 1:1 로 이어져 있는가**와 파일이 배포까지
따라가는가를 잰다. 바이트 동일성의 증적은 이동 커밋 시점의 해시 대조(계획서
Task 1)이고, 해시를 여기 영구히 박지는 않는다. 박으면 JS 를 한 글자 고칠 때마다
이 파일이 빨개지고, 그렇게 빨개지는 그물은 곧 지워진다. #746 이 처음부터 web/ 에
난 블록(옮긴 것이 아니라 새로 지은 것)을 더한다 — `ADDED`.
"""
import ast
import os
import re
import shutil
import subprocess
import sys

import pytest

import ui

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(HERE, "web")

# 옮긴 블록. #735 가 16개를, #780 이 KEYS 를, #738 이 나머지 일곱(#717 이 넣은
# TREE·ANNOT·NAVFOLD 둘 포함)을 옮겼다. ui.py 에 남은 인라인 JS 본문은 없다.
# CALDRAG 는 판 G 가 google 플러그인의 전 화면 스크립트(`plugins/google/web/caldrag.js`)로 옮겼다.
MOVED = ("SUBMIT_GUARD_JS", "SCROLL_KEEP_JS", "FRAG_JS", "CODE_JS",
         "TOAST_URL_JS", "RECENT_JS", "REORDER_JS",
         "PEEK_JS", "ZOOM_JS", "FAB_JS", "LAYERKEYS_JS", "TIP_JS",
         "SHEET_JS", "PANEL_JS", "ROWMENU_JS", "KEYS_JS",
         "BLOB_JS", "BLAME_JS", "SCREENPREV_JS", "TREE_JS", "ANNOT_JS",
         "NAVFOLD_JS", "NAVFOLD_BOOT_JS")

# 스타일 — 이름이 `_JS` 꼴이 아니라 파일 이름을 따로 적는다(#738).
STYLES = {"CSS": "shell.css",
          "GRAPHKIT_CSS": "graphkit.css",       # 이슈 #20806 — 이슈 그림 화면들의 바탕(그 화면만 싣는 따로 자산)
          "TERMOPEN_CSS": "termopen.css",       # 이슈 #20898 — 현황 PC 탭의 여는 자리(켜져 있을 때만)
          "TERM_CSS": "term.css",               # 이슈 #20898 — PC 붙기의 터미널 화면(그 화면만 싣는 따로 자산)
          "CALL_CSS": "call.css",               # 이슈 #20871 — 대화 면의 통화(지난 통화가 있거나 걸 수 있을 때만)
          "STUCK_CSS": "stuck.css",             # 이슈 #20795 — 「막힌 이슈」(그 화면만 싣는다)
          "AROUND_CSS": "around.css",           # 이슈 #20806 — 「이슈 둘레」(그 화면만 싣는 따로 자산)
          "RIVER_CSS": "river.css",             # 이슈 #20806 — 「최근 2주」(그 화면만 싣는 따로 자산)
          "MAP_CSS": "map.css",                 # 이슈 #20806 — 「전체 지도」(그 화면만 싣는 따로 자산)
          "SECRETGATE_CSS": "secretgate.css",   # 이슈 #20765 — 비밀값으로 보여 막힌 알림(셸 CSS 뒤에 붙는다)
          "MARK_FLOAT_CSS": "mark_float.css",   # 이슈 #1132 — 셸 밖 별도 창 마킹(ui.mark_float 가 인라인)
          "GATELOG_CSS": "gatelog.css",         # 이슈 #1328 — 게이트 로그 보기(merge_gate_view 가 인라인)
          "TEAM_CSS": "team.css",               # 이슈 #1346 — 팀 메뉴(팀 모드 화면에만 싣는 자산)
          "DOCS_CSS": "docs.css",               # 이슈 #1619 — 문서 허브·md 문서 화면(docs_page 가 인라인)
          "TODOS_CSS": "todos.css",             # 이슈 #2145 — 할 일 한 화면(todos.render_page 가 인라인)
          "TALKSCHED_CSS": "talksched.css",     # 이슈 #20289 — 「보내는 때」 메뉴 줄 꼴(대화 면·이슈 화면 세 보기가 인라인)
          "TALK_CSS": "talk.css",               # 이슈 #2245 — 대화 면 흐름 줄 꼴·배치(talkview 페이지가 인라인)
          "MYMENU_CSS": "mymenu.css",           # 이슈 #1647 내 메뉴 고치기 화면(mymenu_page 가 인라인) — 설계 #1647 8절·판 3 계획 「설계와 코드 어긋남」 2
          "DASHBOARD_CSS": "dashboard.css",     # 이슈 #2386 — 대시보드 화면(dashboard_page 가 인라인)
          "USAGE_CSS": "usage.css",             # 이슈 #20436 — 토큰 사용량 화면(usage_page 가 인라인)
          "NAMEFORM_CSS": "nameform.css",       # 이슈 #20796 — 고객 이름 폼(고객 화면과 /assist/meet 이 인라인)
          "CUSTOMER_CSS": "customer.css",       # 이슈 #20796 — 고객 하나의 화면(customer_page 가 인라인)
          "CALLBAR_CSS": "callbar.css",   # 이슈 #20871 — 통화 띠와 상태 칸(`call_tag()` 가 통화 스크립트와 함께 싣는다)
          "CUPAN_CSS": "cupan.css",             # 이슈 #20796 — 고객을 고르는 판(고객 화면과 customer_doors.assets 가 싣는다)
          "PACE_CSS": "pace.css",               # 이슈 #20511 판 2 — 처리량 판(사용량 화면·한도 화면 줄이 인라인)
          "REPOS_CSS": "repos.css",             # 이슈 #20028 — 저장소 화면(repos_page 가 인라인)
          "RULES_CSS": "rules.css",             # 이슈 #20293 — 규칙 화면(rules_page 가 인라인)
          "UPDATE_CSS": "update.css",           # 이슈 #20310 — 업데이트 화면(update_page 가 인라인)
          "BATCH_CSS": "batch.css",             # 이슈 #2310 판 2 — 배치 화면(batch.render_page 가 인라인)
          "TEAMPANEL_CSS": "teampanel.css",     # 이슈 #20622 — 거는 판(설정·내 메뉴 고치기의 팀 관리자 화면이 인라인)
          "SETTINGS_CSS": "settings.css",       # 이슈 #2310 판 2 — 설정 화면(settings_page.render_page 가 인라인)
          "PROOF_ASK_CSS": "proof_ask.css",     # 이슈 #20731 — 확인자 띄우기 화면(proof_page 가 인라인)
          "REPOPICK_CSS": "repopick.css",       # 이슈 #20028 판 2 — 저장소 고르기 공용 부품(쓰는 화면이 인라인)
          "IDHEAD_CSS": "idhead.css",           # 이슈 #2309 — 이슈 상세 머리(issues.render_issue_detail 이 인라인)
          "IDINFO_CSS": "idinfo.css",           # 이슈 #20621 — 이슈 상세 정보 면의 칸(issues.render_issue_detail 이 인라인)
          "IDVALS_CSS": "idvals.css",           # 이슈 #20621 — 꼬리 줄 값 단추와 고르는 판(issues.render_issue_detail 이 인라인)
          "ASKCARD_CSS": "askcard.css",         # 이슈 #20494 판 2 — 팀원 요청 카드(askcard 가 인라인, 이슈 상세 첫머리)
          "SETTLED_CSS": "settled.css",         # 이슈 #20794 — 저녁 한 장 「세션이 정한 것」(decisions.render_page 가 그 보기에만 인라인)
          "FIELD_CSS": "field.css",             # 이슈 #20028 판 2 — 기술지원 시작(fieldstart 가 인라인)
          "MQ_CSS": "mq.css",                   # 이슈 #2413 — 머지 큐 화면(merge_queue.render_page 가 인라인)
          "LINE_CSS": "line.css",               # 이슈 #2669 — 무거운 시험 줄(merge_queue.render_page 가 인라인)
          "AUTOREPAIR_CSS": "autorepair.css",   # 이슈 #20277 — 산 세션 표지·자동 수리 이슈 줄(배치·설정·머지 큐 화면이 인라인)
          "DESK_CSS": "desk.css",               # 이슈 #20088 — 한 창 여러 칸 셸(셸 문서·칸 모드 문서가 싣는 자산)
          "DOMAINNOTE_CSS": "domainnote.css",   # 이슈 #20149 — 「이 주소는 예비 길이다」 줄(그 줄이 서는 문서만 싣는 자산)
          "STATUSBAR_CSS": "statusbar.css",     # 이슈 #20109 — 데스크톱 상태 표시줄(셸 문서만 싣는 자산)
          "PLAINCHAT_CSS": "plainchat.css",     # 이슈 #20544 — 대화 화면(plainpage.render_page 가 인라인)
          "PLAINOPS_CSS": "plainops.css",       # 이슈 #20544 — 대화 이름 칸(plainpage·일반 대화의 대화 면이 인라인)
          "UNSENT_CSS": "unsent.css",           # 이슈 #20525 판 2 — 「보내기 전」 묶음(이슈 화면 세 보기가 인라인)
          "INFRA_CSS": "infra.css",             # 이슈 #20163 — 현황 탭 줄·점검 탭(perf_view·현황 화면이 인라인)
          "PERF_CSS": "perf.css",               # 이슈 #20163 — 현황 성능 탭(perf_view.render_page 가 인라인)
          "PCMOVE_CSS": "pcmove.css",           # 이슈 #20676 — 끊긴 PC 의 상자(pclost_view.assets 가 인라인)
          "PCS_CSS": "pcs.css",                 # 이슈 #20228 — 현황 PC 탭(pc_view.render_page 가 인라인)
          "SKYLINE_CSS": "skyline.css",         # 이슈 #20328 판 2 — 이슈 스카이라인(skyline_page.render_page 가 인라인)
          "PCSET_CSS": "pcset.css",             # 이슈 #20228 — 설정 「PC」 카드(settings_page.render_page 가 인라인)
          "DOORCARD_CSS": "doorcard.css",       # 이슈 #20757 — 설정 「등록한 기기」 카드(인라인)
          "TERMSET_CSS": "termset.css",         # 이슈 #20898 — 설정 「PC 에 붙기」 카드(인라인)
          "MYLINKS_CSS": "mylinks.css",      # 이슈 #20434 — 설정 「내 링크」·「켤 때 빠진 것」 카드(인라인)
          "SECRETARY_CSS": "secretary.css",     # 이슈 #20111 판 3 — 조수 머리 단추 표지·대화 고르기(셸 CSS 자산 뒤에 붙는다)
          "SECWIN_CSS": "secwin.css",           # 이슈 #20243 판 2 — 조수 창(셸 CSS 자산에 조수 CSS 뒤로 붙는다)
          "FACTORY_CSS": "factory.css",         # 이슈 #20509 — 공장값 줄·⋯ 구획·「공장값 바꾸기」 카드(설정 화면 인라인)
          "HERASK_CSS": "herask.css",           # 이슈 #20628 — 여기서 묻기(따로 자산)
          "HERASK_FLOAT_CSS": "herask_float.css",  # 이슈 #20628 — 그 리포트 열람 몫(ui.ask_float 가 섀도 뿌리에 넣는다)
          "SECRETGATE_FLOAT_CSS": "secretgate_float.css",  # 이슈 #20765 — 별도 창의 비밀값 알림 몫(ui.mark_float 가 섀도 뿌리에 넣는다)
          "ISSUEWIN_CSS": "issuewin.css",       # 이슈 #20445 판 1 — 이슈 창·따로 창(따로 자산)
          "SECRET_CSS": "secret.css",           # 이슈 #20726 — 비밀값 넣는 화면(secret_page.render 가 인라인)
          "SHARE_CSS": "share.css",             # 이슈 #20652 — 공유한 파일을 넣을 자리 고르기(그 화면만 싣는 따로 자산)
          "STAGE_CSS": "stage.css"}             # 이슈 #20200 판 2 — 폰 단계 이동(칸 문서·껍데기만 싣는 자산)

ADDED = (
    "GRAPHKIT_JS",       # 이슈 #20806 — 이슈 그림 화면들의 바탕(그 화면만 싣는 따로 자산)
    "AROUND_LAYOUT_JS",  # 이슈 #20806 — 「이슈 둘레」 그림의 셈(그 화면만 싣는 따로 자산)
    "RIVER_LAYOUT_JS",   # 이슈 #20806 — 「최근 2주」 그림의 셈(그 화면만 싣는 따로 자산)
    "MAP_LAYOUT_JS",     # 이슈 #20806 — 「전체 지도」 그림의 셈(그 화면만 싣는 따로 자산)
    "MAP_JS",            # 이슈 #20806 — 「전체 지도」 화면(그 화면만 싣는 따로 자산)
    "RIVER_JS",          # 이슈 #20806 — 「최근 2주」 화면(그 화면만 싣는 따로 자산)
    "STUCK_JS",          # 이슈 #20795 — 「막힌 이슈」 화면(그 화면만 싣는 따로 자산)
    "AROUND_JS",         # 이슈 #20806 — 「이슈 둘레」 화면(그 화면만 싣는 따로 자산)
    "KEEP_JS",           # 이슈 #20683 — 쓰던 글을 이 기기에 남기는 조각(`window.wdKeep`)
    "LOADSTRIP_JS",      # 이슈 #20769 — 폰 맨 위·맨 아래의 부하 띠(셸 번들, 단계 껍데기는 따로 자산)
    "FABLOAD_JS",        # 이슈 #20679 — 폰 ＋ 단추의 타워 부하(고리·낱말)
    "CODELATE_JS",       # 이슈 #20668 — 안 푼 판으로 먼저 그린 파일 화면의 빈자리 채우기(그 화면만 인라인)
    "SECRET_JS",         # 이슈 #20726 — 비밀값 넣는 화면의 「보기」·여러 줄 칸(그 화면만 인라인)
    "SHARE_JS",          # 이슈 #20652 — 「어디에 넣을까」 화면(그 화면만 싣는 따로 자산)
    "CLOSEASK_JS",       # 이슈 #20619 — 닫기 전 경고 화면의 「그래도 완료」
    "ROWACTS_JS",        # 이슈 #20619 — 목록 행의 ⋯ 메뉴와 「맡기기」
    "TABROW_JS",         # 이슈 #20619 — `flow.js` 를 안 싣는 이슈 화면의 탭 줄 맞춤·← →
    "FINDPRESS_JS",      # 이슈 #20619 — 폰 하단 「검색」 칸의 두 단계 누름
    "RETENTION_CLEAN_JS",  # 이슈 #20485 6-2 — 보관 현황 비우기 화면(따로 자산 `RETENTION_CLEAN_JS_URL`)
    "HERASK_JS",         # 이슈 #20628 — 여기서 묻기(읽는 화면만 싣는 따로 자산)
    "HERASK_ICONS_JS",   # 이슈 #20628 — 리포트 열람의 인라인 SVG 표(`ask_float`)
    "ISSUEWIN_JS",       # 이슈 #20445 판 1 — 이슈 창·따로 창·폰 넘김 자리(따로 자산)
    "MYLINKS_JS",        # 이슈 #20434 — 설정 「내 링크」·「켤 때 빠진 것」 카드
    "DOORCARD_JS",       # 이슈 #20757 — 설정 「등록한 기기」 카드의 「코드 받기」(문이 설 수 있는 관제소의 settings_page 가 인라인)
    "TERMSET_JS",        # 이슈 #20898 — 설정 「PC 에 붙기」 카드(settings_page 가 인라인)
    "APPTEST_JS",        # 이슈 #20775 — 설정 「폰 앱」 카드의 「시험 알림」(settings_page 가 인라인)
    "APPQR_JS",          # 이슈 #20594 판 2 — 설정 「폰 앱」 카드의 「폰 잇기」(QR 받기·60초 바꾸기·이은 폰 알아보기, settings_page 가 인라인)
    "WT_JS", "TRAY_JS",   # 이슈 #746 — 처음부터 web/ 에 난 블록(Task 7·9)
         "TRACE_JS",            # 이슈 #749 — 코드 추적
         "SESSIONCHAT_JS",      # 이슈 #769 — 이슈 화면 세션 대화 패널
         "DRAFTSYNC_JS",        # 이슈 #20783 — 쓰던 글을 기기 사이에 잇기(SESSIONCHAT_JS 앞 인라인)
         "SENTACT_JS",          # 이슈 #20705 — 보낸 글의 취소·멈춤·다시 쓰기(SESSIONCHAT_JS 앞 인라인)
         "BUSY_JS",             # 이슈 #20026 — 대화 화면 「작업 중」 판정(순수 함수, SESSIONCHAT_JS 앞 인라인)
         "TALKBG_JS",           # 이슈 #20124 — 대화 화면 백그라운드 작업(목록 차례·세기·글의 순수 함수, BUSY_JS 뒤 인라인)
         "PALETTE_JS",          # 이슈 #780 — Ctrl+K 팔레트(셸 번들, 키 바탕 뒤 — #2345 판단 28)
         "CODEPICK_JS",         # 이슈 #1015 — code-server 워크트리 선택 창(`/o`)
         "SESSIONS_JS",         # 이슈 #1024 — 세션 목록
         "TALKLIST_JS",         # 이슈 #2348 — 대화 목록(거르기·더 보기·폰 길게 누르기 시트)
         "FLOW_JS",             # 이슈 #1082 — 작업 흐름(상세 패널·조각 갱신)
         "MARK_JS",             # 이슈 #1120 — 화면 마킹(상단 바 토글·오버레이)
         "MARK_STORE_JS",       # 이슈 #20568 — 쓰는 마크의 브라우저 저장(wdMarkStore, MARK_JS 앞)
         "MARK_KEEPER_JS",      # 이슈 #20442 — 팀원 화면 마킹이 담당자에게(띠·메모 상자·알림, MARK_JS 뒤)
         "BAKE_JS",             # 이슈 #20110 — 지금 보이는 화면을 JPEG 로 굽기(wdBake)
         "SCREENSEND_JS",       # 이슈 #20110 — 화면 보내기 창(wdScreenSend, 굽기와 한 자산)
         "DESKSET_JS",          # 이슈 #20433 — 설정 화면 「데스크톱 창」 카드(settings_page 가 인라인)
         "POPOUT_JS",           # 이슈 #20297 — 따로 창 열기·다시 붙이기(wdPopout)
         "TERMWIRE_JS",         # 이슈 #20898 — PC 붙기의 브라우저 쪽 암호(wdTermWire)
         "TERMOPEN_JS",         # 이슈 #20898 — 터미널과 원격 데스크톱을 여는 길(셸 묶음)
         "TERM_JS",             # 이슈 #20898 — PC 붙기의 터미널 화면(그 화면만 싣는 따로 자산)
         "DELEGATE_JS",         # 이슈 #1228 — 맡길 거리 맡기기·확인 줄·폰 줄 메뉴
         "DECIDE_JS",           # 이슈 #1326 — 결정 바로 답하기(모두 제안대로 유예·되돌리기·beacon)
         "IDACTS_JS",           # 이슈 #20111 판 4 — 이슈 상세 「이 화면」 칸(지금 할 일 따라가기·고정 되돌리기)
         "LIVEWATCH_JS",        # 이슈 #20791 — 이 일 지켜보기 켜고 끄기·켜짐 줄 다시 묻기·못 켜는 까닭의 창
         "NEXT_JS",             # 이슈 #1327 — 다음 할 일 펼침·봤음 되돌리기·폰 밀기·당기기
         "SWIPE_JS",            # 이슈 #1229 — 공통 밀기 엔진(esqSwipe — 손맛 값·문턱·배경 띠)
         "CODELAND_JS",         # 이슈 #2310 — 코드 첫 화면 폰(팀원·기준 브랜치 행을 누르면 상세 시트)
         "BATCH_JS",            # 이슈 #2310 판 2 — 배치 화면(스위치 10초 되돌리기·폰 상세 시트)
         "BATCHTEAM_JS",        # 이슈 #20223 판 3 — 배치 화면 팀 주기 작업(지난 실행 그리기·간격 안내, BATCH_JS 뒤 인라인)
         "NAMEFORM_JS",       # 이슈 #20796 — 고객 이름 폼의 칩과 되묻기
         "CUPAN_JS", "CUPICK_JS",      # 이슈 #20796 — 고객을 고르는 판의 몸통과 다른 화면의 「고객 고치기」
         "CUSTOMER_JS",       # 이슈 #20796 — 고객 하나의 화면: 펴기·거르기·더 보기·조각 갈기
         "PACE_JS",           # 이슈 #20511 판 2 — 처리량 판·단계 고르기·키 t·길게 누르기
         "SETTINGS_JS",         # 이슈 #2310 판 2 — 설정 화면(바뀐 항목 셈·바닥 저장 줄)
         "SETTINGSFIND_JS",     # 이슈 #20485 6-1 — 설정 화면 필터 엔진(맞춤 차례·절 목록과 절 판·착지, SETTINGS_JS 앞 인라인)
         "SETROW_JS",           # 이슈 #20509 — 설정 칸 줄 갈아 끼우기·폰 길게 누르기(모든 관제소, ROWMENU_JS 뒤·TEAMSET_JS 앞 인라인)
         "FACTORY_JS",          # 이슈 #20509 — 공장값 따르기·담기·올리기(모든 관제소, SETROW_JS·TEAMSET_JS 뒤 인라인)
         "TEAMSET_JS",          # 이슈 #20575 — 설정 화면 칸의 팀 줄·거는 판·보내기(팀에 이어진 콘솔만, SETTINGS_JS·ROWMENU_JS 뒤 인라인)
         "TEAMPANEL_JS",        # 이슈 #20622 — 거는 판(팀 관리자 화면만, TEAMSET_JS·TEAMNAMES_JS 앞 인라인)
         "TEAMNAMES_JS",        # 이슈 #20622 — 메뉴·묶음 이름을 팀에 걸기·풀기·되돌리기(내 메뉴 고치기의 팀 관리자 화면만)
         "ROWPANEL_JS",         # 이슈 #2308 — 행 → 판 공용 부품(폰 상세 시트 꼴·데스크톱 오른쪽 판·판 키)
         "DECPANEL_JS",         # 이슈 #2349 — 결정 판 클라이언트(주 단추 글·잠금·보낼 답 줄·POST 목록 유예)
         "RECENT_DONE_JS",      # 이슈 #1229 — 「방금 처리」 줄(esqRecent — 같은 탭 목록·그림)
         "MODEWHY_JS",          # 이슈 #20611 — 「방향」 칸 아래 두 줄(이슈 상세와 설정 화면 끝 인라인)
         "LAUNCH_JS",           # 이슈 #1487 — 머리 줄 띄우기(쉬는 세션 확인 창·토스트·도착 초점·다시 재기)
         "DIAG_JS",             # 이슈 #20018 — 이슈 진단(근거 접이·끝난 방식 기억, 닫기와 취소)
         "RESV_JS",             # 이슈 #20018 — 예약 창(걸기·변경·취소·지금 띄우기)
         "RECHECK_JS",          # 이슈 #20147 — 다시 챙길 날 창(고르는 줄·첫날 고치기·완료로 닫기와 되돌리기)
         "REQ_CARD_JS",         # 이슈 #1556 — 요건 카드 조작 되돌리기 알림·물음 전문 펼치기
         "MERGE_BAND_JS",       # 이슈 #1328 — 머지 진행 띠 묶음 받기·경과·갱신 끊김
         "REPOS_JS",            # 이슈 #20028 — 저장소 화면 점검·주소 조각(#repo-<키>)으로 판 열기·「명령 복사」
         "RULES_JS",            # 이슈 #20293 — 규칙 화면 거르기 칸 붙이기·맞는 줄의 접이 열기·폰 「파일 거르기」
         "UPDATE_JS",           # 이슈 #20310 — 업데이트 화면 확인 중·명령 복사·기록 거르기·줄 시트
         "MODELPICK_JS",        # 이슈 #20644 — 모델과 effort 짝 맞추기(모델 고르는 칸이 있는 화면 인라인)
         "PLAINCHAT_JS",        # 이슈 #20544 — 대화 화면(목록 다시 받기·두 칸·보내기)
         "PLAINOPS_JS",         # 이슈 #20544 — 대화 이름·보관·고정·읽음(목록 화면과 일반 대화의 대화 면)
         "PLAINROW_JS",         # 이슈 #20544 — 대화 목록 행의 메뉴·밀기·키
         "REPOPICK_JS",         # 이슈 #20028 판 2 — 이슈의 저장소 고르기(누르면 저장·다시 그리기·되돌리기)
         "REPOPANEL_JS",        # 이슈 #20179 판 5 작업 3 — 「안 정함」 정리 칸의 고르는 판(데스크톱 행 아래 판·폰 시트·고르면 다음으로·Ctrl z)
         "SEESEC_JS",           # 이슈 #20839 — 결정 카드의 「볼 것」을 제자리에서 펼치기(셸 묶음)
         "IDHEAD_JS",           # 이슈 #2309 — 이슈 상세 설정 시트(고르면 저장·되돌리기)·⋯·본문 펼치기
         "IDVALS_JS",           # 이슈 #20621 판 2 — 꼬리 줄에서 값 바꾸기(고르는 판·저장·되돌리기·못 바꾼 까닭)
         "FIELD_JS",            # 이슈 #20028 판 2 — 기술지원 시작의 안내 칸과 되말하는 단추
         "INBOX_JS",            # 이슈 #20028 판 2 — 인박스 「띄우기」의 저장소 고르기
         "LINE_JS",             # 이슈 #2669 — 머지 큐 「무거운 시험 줄」의 누름·시트·키·되살리기
         "MQ_JS",               # 이슈 #2413 — 머지 큐 행 펼침·주소 조각(#mq<id>·#lane-<키>)
         "FACETAB_JS",          # 이슈 #2245 — 정보 면 대화 탭 상태 30초 받기
         "TALKZOOM_JS",         # 이슈 #2245 판 2 — 대화 면 흐름 글자 크기(머리 단추·Ctrl+휠·두 손가락·기기 기억)
         "TALKMENU_JS",         # 이슈 #20061 — 대화 ⋮ 메뉴·모델·보기 설정 시트·알림 줄
         "TALKDRIVER_JS",       # 이슈 #20632 — 구동기 플러그인이 실린 관제소에서만: API 세션이면 ⋮ 의 모델 고르기를 닫는다
         "TALKBODY_JS",         # 이슈 #20420 — 대화 면 본문 팝업·머리 ⋮ 칸 창 API(폰 단계 껍데기가 부른다)
         "TALKRELAY_JS",        # 이슈 #20300 — 새 세션으로 넘어가기(확인 칸·미리 보기·넘기기 POST·강제 이음매 인계문)
         "TALKMINE_JS",         # 이슈 #20071 — 대화 면 내 글 오가기(순수 판단·오가기 줄·가리킴·넓은 창 단추)
         "TALKPAIR_JS",         # 이슈 #20883 — 대화 면 흐름 끝의 내 글과 답(세우기·펴기·본 것)
         "TALKSCHED_JS",        # 이슈 #20289 — 대화 면 「보내는 때」 메뉴·예약·임시저장
         "TALKREC_JS",          # 이슈 #20347 — 음성 메시지 녹음·기기 보관·올리기·말풍선 조작
         "TALKVOICE_JS",        # 이슈 #20349 — 음성 대화(고리·들려주기·모드 줄)
         "TALKFIND_JS",         # 이슈 #20301 — 대화 면 「이 대화에서 찾기」(순수 판단·찾기 판·찾은 곳 오가기·낱말 칠)
         "TALKDRAWER_JS",       # 이슈 #20071 — 대화 면 ＋ 서랍 순서 바꾸기(순수 차례·끌기·고르기·글쇠·옮길 때마다 저장)
         "TALKWAKE_JS",         # 이슈 #20125 — 대화 면을 보는 동안 폰 화면 켜 두기(서랍 칸·기기 기억)
         "TALKFOCUS_JS",        # 이슈 #20741 — 대화 집중 보기(들고 나기·아래 줄·뒤로·읽던 자리)
         "TALKMEDIA_JS",        # 이슈 #2245 판 3 — 대화 면 그림 덮개(넘기기·키우기·닫기)·영상 음성 제자리 재생
         "SETTLED_JS",          # 이슈 #20794 — 저녁 한 장의 판·뒤집기 10초 유예·떠날 때 beacon·본 것
         "DECCARD_JS",          # 이슈 #2403 — 대화 면 결정 카드(펴기·넘기기·갈래·글·파일 답·10초 되돌리기·XHR 올리기)
         "DECSEND_JS",          # 이슈 #2403 판 2 — 결정 그림 답 보내기 공용(XHR multipart·받아짐 판정·열림 확인·실패 글)
         "GATELOG_JS",          # 이슈 #1328 — 게이트 로그 보기(덧붙임 받기·따라가기)
         "TEAM_BOOT_JS",        # 이슈 #1346 — 팀 메뉴 「도구 모두」 펼침 기억 부트(팀 모드에서만 싣는다)
         "TEAM_MENU_JS",        # 이슈 #1346 — 팀 메뉴 「도구 모두」 단추·/keys 펼침(팀 모드에서만 싣는다)
         "KEYS_PAGE_JS",        # 이슈 #2345 판단 19·42 — /keys 고정 키 거르기·「저장하는 중」(keys_page 가 인라인)
         "FETCHPOLL_JS",        # 이슈 #1374 — 받기 상태 조각 읽기·상대 시각 다시 적기
         "RVJOB_JS",            # 이슈 #1374 — 원격 보기 바꾸기 진행 화면 읽기·끝 화면 뒤 넘어가기
         "CODEFIND_JS",         # 이슈 #1374 — 치는 대로 거르기의 맞춤 규칙 하나(/o·/code 랜딩)
         "ISSUEFIND_JS",        # 이슈 #2344 — 이슈 화면 거르기 칸(치는 대로·주소 q·Enter·검색 창 넘김)
         "FILTERBOX_JS",        # 이슈 #20007 판 3 — 목록 거르기 칸 공용 모듈(window.wdFilter — 화면 엔진 앞 인라인)
         "LISTFIND_JS",         # 이슈 #20007 판 4 — 배치·회의록·알림 목록의 거르기 엔진(FILTERBOX_JS 뒤 인라인)
         "FBOXMENU_JS",         # 이슈 #20485 6-1 — 필터 칸의 필터 메뉴(window.wdFMenu — FILTERBOX_JS 곁 인라인)
         "LANDING_JS",          # 이슈 #20485 6-1 — 착지(window.wdLand — 행 표시·초점·굴림)
         "ROWFIND_JS",          # 이슈 #20485 6-1 판 2 — 목록 화면 필터 엔진(window._wdRowFind — 행 속성만 단 화면, FILTERBOX_JS·LANDING_JS 뒤 인라인)
         "MADELIST_JS",         # 이슈 #2344 판 2 — 만든 순 보기(상태 고르기·날짜로 가기·다음 100건·서버 맞춤)
         "MADE_JS",             # 이슈 #2344 판 2 — 만든 순 가벼운 판(오른쪽 판·시트·이전·다음)
         "NEWDRAFT_JS",         # 이슈 #20683 — 새 이슈 창의 쓰던 글이 사는 자리와 열쇠(NEWISSUE_URL_PART 에 붙는다)
         "NEWISSUE_JS",         # 이슈 #2344 판 3 → #20485 판 2 — 새 이슈 창 속(첨부·한 번 보내기·실패 이어 하기·쓰던 글·두 줄 알림, 따로 자산)
         "NEWISSUE_HOOK_JS",    # 이슈 #20485 판 2 — 새 이슈 창 갈고리(쪽 폼 걷기·#new·끌어 놓기, 이슈 화면·저장소 채운 쪽 인라인)
         "SEARCH_JS",           # 이슈 #1409 — 통합검색 창(합치기·순위·고정의 순수 함수)
         "SEARCHWIN_JS",        # 이슈 #1409 T11 — 통합검색 창의 화면 층(셸 번들)
         "INFIND_JS",           # 이슈 #20007 판 2 — 화면 안 찾기 엔진·찾은 자리 칩(셸 번들, 검색 창 앞)
         "DOCS_HUB_JS",         # 이슈 #1619 — 문서 허브 거르기·키·펼침 기억
         "DOCS_BACK_JS",        # 이슈 #1619 — 문서 화면 돌아가는 줄(뒤로 가기)·닿은 절 목록 표시
         "LINEAGE_JS",          # 이슈 #1956 — 계보 카드 착지(#lineage 로 온 상세 쪽의 스크롤·초점)
         "TODOS_JS",            # 이슈 #2145 — 할 일 화면 띠 채우기·펼침·시트·10초 유예·밀기·누름 막기
         "MYMENU_JS",           # 이슈 #1647 — 내 메뉴 고치기 화면 — 설계 #1647 8절·판 3 계획 「설계와 코드 어긋남」 2
         "KBDBASE_JS",          # 이슈 #2345 — 늘 실리는 키 바탕(행 모집단·Esc 복귀·거르기 칸 ↓/Enter, 셸 번들 끝)
         "MENUCNT_JS",          # 이슈 #20115 — 메뉴 숫자(묻기·그리기, 드로어 바로 뒤에 서는 자산)
         "SCOPE_JS",            # 이슈 #20179 판 4 작업 7 — 보는 저장소 고르개·범위 바꾸기(드로어 뒤·칸 문서에 서는 자산)
         "FRESH_JS",  # 이슈 #20004 — 화면 신선도(셸 번들 끝)
         "TYPING_JS",           # 이슈 #20877 — 글 쓰는 중 신호 `wdTyping`(셸 번들·셸 문서 둘)
         "SECRETGATE_JS",       # 이슈 #20765 — 비밀값으로 보여 막힌 사람이 보는 알림과 되보내기(셸 번들 앞쪽 — 셸 문서와 폰 「공유」는 따로 싣는다)
         "BACKLAYER_JS",        # 이슈 #20682 — 뜬 것이 쌓는 기록 한 칸 `wdBack`(셸 번들 FAB_JS 앞)
         "TALKCALL_JS",  # 이슈 #20871 — 대화 면의 통화 줄과 지난 통화 펴기
         "CALLAUDIO_JS", "CALL_JS", "CALLDIAL_JS",  # 이슈 #20871 — 통화의 마이크와 소리, 통화를 쥐는 맨 위 문서(통화가 깔린 관제소에만 싣는 자산 하나)
         "CALLAPP_JS",  # 이슈 #20871 — 관제소 앱과 말하는 다리(통화 스크립트 자산, 소리 앞)
         "CALLWAIT_JS",  # 이슈 #20871 — 맡긴 일을 기다리는 동안의 낱말과 대기음의 때(통화 스크립트 자산의 맨 앞)
         "CALLBAR_JS",  # 이슈 #20871 — 통화 띠와 상태 칸(통화 스크립트 자산에 이어 붙는다)
         "APPBRIDGE_JS",  # 이슈 #20594 — 관제소 앱 다리(셸 번들 — 셸 문서 둘은 따로 싣는다, 앱이 아니면 아무것도 안 만든다)
         "NOTEOVER_JS", "NOTEBACK_JS",  # 이슈 #20043 — 알림 판·「보던 화면으로」
         "ENTERED_JS",          # 이슈 #20145 — 이슈 목록에서 들어온 직후의 둘째 누름 막기(머리 자산 둘의 끝)
         "PHOTOSEND_JS",        # 이슈 #20792 — 사진을 줄여 한 장씩 올리기(쓰는 화면만 싣는 따로 자산)
         "PINSORT_JS",          # 이슈 #20011 — 차례별 보기 고정 구획 정렬 손잡이(끌기 → /issues/pin-order)
         "MINEMEMO_JS",         # 이슈 #20152 판 1 — 「내가 할 일」 메모 펴기·쓰기(작업 5가 채운다)
         "MINEDRAG_JS",         # 이슈 #20152 판 1 — 「내가 할 일」 가로 보기·끌어 옮기기(작업 6이 채운다)
         "MINELINE_JS",         # 이슈 #20152 판 2 — 한 줄 담기 풀기·미리 보기·담기
         "MINEWEEK_JS",  # 이슈 #20152 판 3 — 매주 하는 일·초안 손
         "SW_JS",               # 이슈 #2406 W1 — 서비스 워커(웹 푸시 받기·알림 탭), 콘솔이 고정 주소 `/sw.js` 로 낸다
         "DESK_JS",             # 이슈 #20088 — 한 창 여러 칸 셸(셸 문서만 싣는 자산)
         "SLOT_JS",             # 이슈 #20088 — 칸 모드 문서 머리(셸에 붙기·폼 wdslot=1·보일 때만 다시 싣기)
         "DESKBOOT_JS",         # 이슈 #20088 — 첫 진입 갈아타기(쿠키 없는 데스크톱 힌트 요청에만)
         "STATUSBAR_JS",        # 이슈 #20109 — 데스크톱 상태 표시줄(셸 문서만 싣는 자산)
         "FOLDALL_JS",          # 이슈 #20681 — 모두 펼치기와 편 것 기억(이슈 목록·이슈 정보·커밋·코드 검색 쪽이 인라인)
         "ISSUELOAD_JS",        # 이슈 #20268 — 이슈 목록 행의 그 이슈 몫 CPU 알약(flow_view.render_page 가 FLOW_JS 곁에 인라인)
         "OUTPULSE_JS",         # 이슈 #20699 — 진행 중 줄의 출력 칸 고치기(flow_view.render_page 가 ISSUELOAD_JS 곁에 인라인)
         "PERF_JS",             # 이슈 #20163 — 현황 성능 탭 그리기(perf_view.render_page 가 인라인)
         "SKYLINE_JS",          # 이슈 #20328 판 2 — 이슈 스카이라인 그리기·목록 판·전광판(skyline_page.render_page 가 인라인)
         "PCMOVE_JS",           # 이슈 #20676 — 끊긴 PC 의 「기다린다」·「옮긴다」(pclost_view.assets 가 인라인)
         "PCS_JS",              # 이슈 #20228 — 현황 PC 탭 `o`·메뉴 1~4·한눈 줄 포커스(pc_view.render_page 가 인라인)와 설정 카드 판 `o`·`Esc`(settings_page 가 인라인)
         "DOMAINNOTE_JS",       # 이슈 #20149 — 「이 주소는 예비 길이다」 줄(그 줄이 서는 문서 머리, 링크 짓기)
         "SHOWSHIM_JS",  # 이슈 #20059 판 2 — /show/ 대리 문서의 대역 스크립트(showproxy 가 인라인)
         "FEEL_JS",             # 이슈 #20186 — 공용 손맛 모듈(esqFeel — 손맛 상수·Motion 둘레 도우미, 모든 문서 머리에 동기)
         "MERGESET_JS",  # 이슈 #20168 — 설정 머지 큐 카드(폰 시트·Esc·폰 선언 접기·카드 초점)
         "SHOWSTORE_JS",        # 이슈 #20166 — /show/ 폴더·파일 HTML 의 메모리 저장소 대역(showroute 가 inject_tag 로 인라인)
         "SECRETARY_JS",        # 이슈 #20111 판 3 — 조수 누름 규칙·상태 칠하기·대화 고르기(셸 번들)
         "NAVPICK_JS", "NAVVIEWS_JS",          # 이슈 #20564 — 폰 하단 줄의 고르개와 칸으로 보기 바꾸기(셸 번들 끝 단추 앞·단계 껍데기 문서)
         "SECWIN_JS", "PHONESLOT_JS",           # 이슈 #20243 판 2 — 조수 창(셸 번들 조수 뒤·셸 문서)
         "STAGEBACK_JS",        # 이슈 #20200 판 1 — 단계 뒤로 단추 동작·이름(셸 번들, FRESH_JS 앞)
         "PANE_JS",             # 이슈 #20200 판 2 — 두 셸(desk·단계)이 같이 쓰는 칸 판정·갈고리(셸 자산 앞에 이어 붙는다)
         "STAGESLOT_JS",        # 이슈 #20200 판 2 — 단계 칸 문서 머리(껍데기에 붙기·첫 그림 알리기·폼 wdstage=1)
         "STAGE_JS",            # 이슈 #20200 판 2 — 폰 단계 껍데기(PANE_JS·STAGEBACK_JS 뒤에 이어 붙는다)
         "STAGEBOOT_JS",        # 이슈 #20200 판 2 — 폰 단계 갈아타기 부트(쿠키 wd_stage=0 이 아닌 크롬 문서·사외 길 머리)
         "STAGESCOPE_JS",       # 이슈 #20283 — 폰 단계 껍데기의 보는 저장소 이름표·「다른」 칩(껍데기 문서만 싣는 자산)
         "HOLD_JS",             # 이슈 #20683 — 보낸 답의 10초를 셸이 이어 센다(셸 문서 둘만 싣는 자산)
         "VIEW_JS",             # 이슈 #20317 — 보기 값 저장소 `wdView`(셸 번들 맨 앞·셸 문서 자산)
         )


def _file(name):
    """`SUBMIT_GUARD_JS` → `submit_guard.js`."""
    return name[:-len("_JS")].lower() + ".js"


def _web_files():
    return sorted(f for f in os.listdir(WEB) if f.endswith(".js"))


def _web_css_files():
    return sorted(f for f in os.listdir(WEB) if f.endswith(".css"))


def _loads():
    """상수 이름 → 파일 이름. JS 는 이름에서 짓고 스타일은 STYLES 에서 온다."""
    return {**{n: _file(n) for n in MOVED + ADDED}, **STYLES}


# ── 이름과 파일 ─────────────────────────────────────────────────────────

def test_web_holds_exactly_the_moved_blocks():
    """고아 파일도 빠진 파일도 없다. 고아는 아무도 안 읽는 채로 배포만 따라간다."""
    assert _web_files() == sorted(_file(n) for n in MOVED + ADDED)
    assert _web_css_files() == sorted(STYLES.values())


def test_each_constant_is_loaded_from_its_own_file():
    """`X_JS = _web("x.js")` 꼴을 ui.py 소스(AST)에서 센다.

    값만 대조하면 **인라인 사본이 되살아나도 초록**이다. 글자가 같으니까. 그때
    파일은 아무도 안 읽는 고아가 되고, 다음 사람은 파일을 고쳤는데 화면이 안
    바뀌는 것을 본다."""
    with open(os.path.join(HERE, "ui.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    loads = {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name)
                and node.value.func.id in ("_web", "_web_based")):
            (arg,) = node.value.args
            loads[node.targets[0].id] = arg.value
    assert loads == _loads()


# Motion(이슈 #20186 설계 2.4)은 `web/vendor/` 에 원본 그대로 둔다 — 머리에 판·출처 한 줄도 더하지 않아야 원본과 대조된다.
# `_web_files()` 는 `web/` 맨 위만 보므로 vendor 는 위 1:1 그물에 안 걸린다. 그래서 여기서 따로 잰다.
MOTION_SHA256 = "e336d2b1d398ebd0255fe3ec26eb2fceac9bae15bd3dd4b9193801e1bd2145a3"   # motion@15.0.2 dist/motion.js


def test_motion_vendor_is_the_original():
    import hashlib
    with open(os.path.join(WEB, "vendor", "motion.js"), "rb") as f:
        data = f.read()
    assert len(data) == 206682
    assert hashlib.sha256(data).hexdigest() == MOTION_SHA256
    assert data.startswith(b'!function(t,e){"object"==typeof exports')   # UMD 머리 — 앞에 덧댄 줄이 없다
    with open(os.path.join(WEB, "vendor", "MOTION-LICENSE.md"), encoding="utf-8") as f:
        assert "The MIT License" in f.read()
    assert ui._ASSETS[ui.MOTION_JS_URL.rsplit("/", 1)[1]][0] == data       # 자산은 바이트 그대로 낸다


def test_constant_equals_the_raw_file_bytes():
    """`_web` 를 거치지 않고 파일 바이트를 직접 풀어 대조한다.

    `_web` 로 읽은 값끼리 비교하면 항진명제다. `_web` 에 누가 strip 이나 줄끝
    정규화를 끼우면 여기서만 갈린다."""
    for n, fn in _loads().items():
        with open(os.path.join(WEB, fn), "rb") as f:
            assert f.read().decode("utf-8") == getattr(ui, n), n


def test_loader_keeps_carriage_returns(tmp_path, monkeypatch):
    """`newline=""` 계약. 기본 모드(universal newlines)는 CRLF 를 LF 로 바꿔 읽어
    파일과 서빙 본문이 조용히 갈린다."""
    (tmp_path / "x.js").write_bytes(b"a\r\nb\n")
    monkeypatch.setattr(ui, "_WEB_DIR", str(tmp_path))
    assert ui._web("x.js") == "a\r\nb\n"


def test_loader_does_not_depend_on_cwd(tmp_path, monkeypatch):
    """상주 콘솔은 코드 자리가 아닌 곳에서 돈다. `console.service` 에는
    WorkingDirectory 가 없어 사용자 서비스의 기본값인 홈이 작업 디렉터리다. 상대
    경로로 읽으면 import 가 거기서만 죽는다 — 테스트는 늘 watchdog 안에서 돌아
    못 보는 결함이다."""
    monkeypatch.chdir(tmp_path)
    assert ui._web("fab.js") == ui.FAB_JS


def test_loader_does_not_depend_on_cwd_in_a_fresh_process(tmp_path):
    """위 테스트는 `_WEB_DIR = os.path.join(os.getcwd(), "web")`(import 시점의
    cwd 를 한 번만 굳히는 변이)를 못 잡는다 — `ui` 는 이미 이 파일이 import 될 때
    (pytest 가 늘 tools/watchdog 안에서 돌 때) 한 번 로드돼 있어, 그 뒤에
    `monkeypatch.chdir` 를 해도 이미 굳은 `_WEB_DIR` 은 안 바뀐다. 진짜 함정은
    **처음 import 할 때** cwd 가 다른 것이라, 여기서는 새 프로세스를 띄워 거기서
    처음 `import ui` 를 시킨다."""
    env = {**os.environ, "PYTHONPATH": HERE,
           "WATCHDOG_TRACKER_DB": str(tmp_path / "t.db")}
    p = subprocess.run([sys.executable, "-c", "import ui"],
                        cwd=tmp_path, env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


def test_web_files_are_lf_only_without_control_chars():
    """줄끝은 LF 하나로 둔다. CRLF 로 저장되면 `_web` 는 그대로 싣고(위 계약),
    그러면 JS 를 한 줄도 안 고쳤는데 내용 해시가 갈린다. BOM 도 같다. 붙여넣은
    제어문자는 화면에 두부로 뜬다(test_css_hygiene 의 제어문자 서명을 .js 쪽에서
    잇는다)."""
    for fn in _web_files() + _web_css_files():
        with open(os.path.join(WEB, fn), "rb") as f:
            text = f.read().decode("utf-8")
        bad = sorted({f"U+{ord(c):04X}" for c in text
                      if (ord(c) < 0x20 and c not in "\n\t") or c == "\ufeff"})
        assert not bad, (fn, bad)


def test_web_js_parses():
    """문법 오류 하나면 셸 번들(13조각을 한 파일로 묶는다)이 통째로 죽는다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — web/*.js 문법 검사를 건너뛴다")
    # 파일마다 `node --check` 를 띄우면 CPU 18초다(이슈 #20816) — 한 node 가 다 읽는다. 돌리지는 않는다.
    js = ("const vm=require('vm'),fs=require('fs');for(const f of process.argv.slice(1)){"
          "try{new vm.Script(fs.readFileSync(f,'utf8'),{filename:f})}catch(e){console.log(f+' '+e.stack);process.exitCode=1}}")
    p = subprocess.run([node, "-e", js, *(os.path.join(WEB, fn) for fn in _web_files())], capture_output=True, text=True)
    assert p.returncode == 0 and not p.stdout, p.stdout + p.stderr


# ── 배포가 web/ 를 싣는다 ───────────────────────────────────────────────
# 빠지면 배포 사본의 `import ui` 가 죽고 console.service(Restart=always)가 재시작
# 루프에 빠진다. 머지 워커는 머지마다 이 스크립트를 친다(#705). 스크립트를 실제로
# 돌려 재지 않는다 — DST 가 고정이고 끝에서 상주 서비스를 재시작한다. 그래서
# 본문을 읽어 잰다(test_console.py 의 배포 게이트 그물과 같은 방식).

def _deploy_src():
    """주석 줄을 뺀 본문. 주석이 인용한 문자열이 그물을 속이지 않게 한다."""
    with open(os.path.join(HERE, "bin", "deploy-console"), encoding="utf-8") as f:
        return "\n".join(line for line in f.read().splitlines()
                         if not line.lstrip().startswith("#"))


def test_deploy_refuses_to_run_without_web_files():
    src = _deploy_src()
    m = re.search(r"mapfile -t (\w+) < <\(ls -- web/\*\.js\)", src)
    assert m, "web/*.js 목록을 lib 블록과 같은 꼴로 받아야 한다"
    assert re.search(r'\[ "\$\{#%s\[@\]\}" -gt 0 \] \|\| '
                     r'\{ echo "[^"]*web/[^"]*" >&2; exit 1; \}' % m.group(1), src), \
        "0개면 멈춰야 한다 — [ -d ] 로 감싸면 부품이 빠진 배포가 조용히 초록이다"
    assert m.start() < src.index('mkdir -p "$DST"'), "복사를 시작하기 전에 멈춰야 한다"


def test_deploy_refuses_to_run_without_the_shell_css():
    """`ui.CSS` 도 import 때 web/ 에서 읽는다(#738). .js 목록 게이트는 .css 를 안 세므로
    따로 멈춰야 한다 — 빠진 채 배포하면 배포 사본의 `import ui` 가 죽는다."""
    src = _deploy_src()
    gate = '[ -f web/shell.css ] || { echo'
    assert gate in src, "web/shell.css 가 없을 때 멈추는 게이트가 없다"
    assert src.index(gate) < src.index('mkdir -p "$DST"'), "복사를 시작하기 전에 멈춰야 한다"


def test_deploy_counts_a_web_only_change_as_a_change():
    """JS 만 고친 머지도 배포다. 이 검사가 없으면 changed=0 이라 "변경 없음" 으로
    끝나고 새 JS 는 영영 안 나간다."""
    src = _deploy_src()
    drift = 'diff -rq web "$DST/web"'
    assert drift in src, "web/ 드리프트 검사가 없다"
    i = src.index(drift)
    block = src[i:src.index("\nfi", i)]
    assert 'echo "갱신: web/"' in block and "changed=1" in block
    assert src.index("changed=0") < i < src.index('if [ "$changed" -eq 0 ]')


def test_deploy_copies_web_after_the_empty_dst_guard():
    src = _deploy_src()
    assert 'rm -rf "$DST/web" && cp' not in src, \
        "지우고 복사하는 옛 모양이다 — 도중 실패가 web/ 를 반쯤 바뀐 채로 둔다(이슈 #754)"
    copy = 'cp -r -- web "$new"'
    swap = 'mv -T -- "$new" "$DST/web"'
    assert copy in src and swap in src, "web/ 를 배포 사본으로 옮기지 않는다"
    i, j = src.index(copy), src.index(swap)
    assert src.index('[ -n "$DST" ] ||') < i, "빈 DST 가드보다 먼저 손대면 안 된다"
    assert i < j < src.index("systemctl --user restart"), "재시작 전에 옮겨야 한다"
    # web/ 은 *.py 보다 먼저 옮긴다(머지 전 리뷰 Important 1) — 둘 사이에서
    # 멈추면 새 ui.py 가 web/ 없이 남으면 안 된다.
    assert (src.index('if [ "$changed" -eq 0 ]') < i
            and j < src.index('cp -- "${files[@]}"')), \
        "web/ 교체는 변경 없음 조기 종료 뒤, *.py 복사 바로 앞이어야 한다"


# ── web/ 교체는 반쯤 바뀐 채로 남지 않는다(이슈 #754) ────────────────────
# 스크립트 전체는 돌리지 않지만(위 머리말) 교체 블록은 `$DST` 와 cwd 만 읽는다.
# 표식 사이를 떼어 임시 DST 에서 실제로 돌리고, 실패는 권한(root 면 안 먹어 건너뛴다)
# 이나 `mv` 대역으로 주입한다. 본문 글자를 재는 위 그물은 순서만 잰다 — 도중에
# 실패했을 때 무엇이 남는지는 돌려 봐야 안다.

def _web_swap_block():
    """`# >>> web-swap` 과 `# <<< web-swap` 사이(표식 줄 제외)."""
    with open(os.path.join(HERE, "bin", "deploy-console"), encoding="utf-8") as f:
        lines = f.read().splitlines()
    begin = [i for i, s in enumerate(lines) if s.startswith("# >>> web-swap")]
    end = [i for i, s in enumerate(lines) if s.startswith("# <<< web-swap")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], \
        "web/ 교체 블록의 표식이 한 쌍이어야 테스트가 그 블록을 뗀다"
    return "\n".join(lines[begin[0] + 1:end[0]])


def _swap_dirs(tmp_path, old_web=True):
    """src/web 은 새 a·b, dst/web 은 옛 a·c(c 는 새 트리에 없는 이름이다)."""
    src, dst = tmp_path / "src", tmp_path / "dst"
    (src / "web").mkdir(parents=True)
    (src / "web" / "a.js").write_text("new-a")
    (src / "web" / "b.js").write_text("new-b")
    dst.mkdir()
    if old_web:
        (dst / "web").mkdir()
        (dst / "web" / "a.js").write_text("old-a")
        (dst / "web" / "c.js").write_text("old-c")
    return src, dst


def _run_swap(src, dst, prefix="", path_first=None):
    """배포 스크립트와 같은 `set -euo pipefail` 아래에서, `cd "$SRC"` 한 자리처럼
    src 에서 돌린다."""
    env = {**os.environ, "DST": str(dst)}
    if path_first:
        env["PATH"] = str(path_first) + os.pathsep + env["PATH"]
    script = "set -euo pipefail\n" + prefix + _web_swap_block() + "\n"
    return subprocess.run(["bash", "-c", script], cwd=src, env=env,
                          capture_output=True, text=True, timeout=30)


def _tree(d):
    """{상대 경로: 내용} — 디렉터리는 None."""
    out = {}
    for root, dirs, files in os.walk(d):
        for n in dirs:
            out[os.path.relpath(os.path.join(root, n), d)] = None
        for n in files:
            p = os.path.join(root, n)
            with open(p, encoding="utf-8") as f:
                out[os.path.relpath(p, d)] = f.read()
    return out


def _leftovers(dst):
    return sorted(n for n in os.listdir(dst)
                  if n.startswith(("web.new.", "web.old.")))


def _needs_non_root():
    if os.geteuid() == 0:
        pytest.skip("root 에는 권한으로 주입한 실패가 안 먹는다")


def test_web_swap_replaces_the_tree_and_leaves_nothing_behind(tmp_path):
    src, dst = _swap_dirs(tmp_path)
    p = _run_swap(src, dst)
    assert p.returncode == 0, p.stderr
    assert _tree(dst / "web") == _tree(src / "web"), "옛 이름(c.js)도 사라져야 한다"
    assert _leftovers(dst) == []


def test_web_swap_first_deploy_without_an_old_tree(tmp_path):
    src, dst = _swap_dirs(tmp_path, old_web=False)
    p = _run_swap(src, dst)
    assert p.returncode == 0, p.stderr
    assert _tree(dst / "web") == _tree(src / "web")
    assert _leftovers(dst) == []


def test_web_swap_copy_failure_keeps_the_old_tree(tmp_path):
    """복사(①)가 도중에 실패해도 `$DST/web` 은 손대기 전 그대로다 — 옛 모양은
    이미 지운 뒤라 새 파일 일부만 남았다."""
    _needs_non_root()
    src, dst = _swap_dirs(tmp_path)
    before = _tree(dst / "web")
    unreadable = src / "web" / "z.js"
    unreadable.write_text("new-z")
    unreadable.chmod(0)
    try:
        p = _run_swap(src, dst)
    finally:
        unreadable.chmod(0o644)
    assert p.returncode != 0
    assert "실패" in p.stderr
    assert _tree(dst / "web") == before
    assert _leftovers(dst) == [], "반쯤 복사한 옆자리를 지워야 한다"


def test_web_swap_rename_failure_restores_the_old_tree(tmp_path):
    """제자리 놓기(③)가 실패하면 비켜 둔 옛 web/ 를 되돌린다. 같은 디렉터리
    안의 이름 바꾸기라 권한으로는 ②만 통과시키고 ③만 막을 수 없어, `mv` 대역이
    옆자리(`web.new.*`)를 옮기는 호출만 실패시킨다."""
    src, dst = _swap_dirs(tmp_path)
    before = _tree(dst / "web")
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "mv").write_text(
        '#!/bin/sh\ncase "$*" in *web.new.*) echo "mv: 주입한 실패" >&2; exit 1;; esac\n'
        f'exec {shutil.which("mv")} "$@"\n')
    (shim / "mv").chmod(0o755)
    p = _run_swap(src, dst, path_first=shim)
    assert p.returncode != 0
    assert "주입한 실패" in p.stderr, "대역이 불리지 않았다 — 다른 갈래를 잰 것이다"
    assert _tree(dst / "web") == before
    assert _leftovers(dst) == []


def test_web_swap_old_tree_removal_failure_only_warns(tmp_path):
    """옛 트리 지우기(④)는 교체 **뒤**다 — 못 지우는 항목이 있어도 새 web/ 는
    제자리이고 배포는 이어진다. 같은 주입(chmod 555 하위 디렉터리)이 옛 모양에서는
    web/ 를 반쯤 지운 채 멈췄다."""
    _needs_non_root()
    src, dst = _swap_dirs(tmp_path)
    locked = dst / "web" / "locked"
    locked.mkdir()
    (locked / "keep.js").write_text("old-keep")
    locked.chmod(0o555)
    try:
        p = _run_swap(src, dst)
        assert p.returncode == 0, p.stderr
        assert "주의" in p.stderr
        assert _tree(dst / "web") == _tree(src / "web")
        left = _leftovers(dst)
        assert len(left) == 1 and left[0].startswith("web.old."), left
    finally:
        for d in dst.glob("web*/locked"):
            d.chmod(0o755)


def test_web_swap_refuses_a_leftover_with_the_same_name(tmp_path):
    """같은 번호의 잔재(강제 종료된 옛 배포)가 있으면 손대지 않고 멈춘다 — 그
    위에 `cp -r` 하면 새 트리가 잔재 **안**(`web.new.N/web`)으로 들어가고, 그것이
    제자리로 가면 web/ 가 통째로 어긋난다. `$$` 는 떼어 돌리는 셸의 번호라
    같은 셸 안에서 먼저 만든다."""
    src, dst = _swap_dirs(tmp_path)
    before = _tree(dst / "web")
    p = _run_swap(src, dst, prefix='mkdir -- "$DST/web.new.$$"\n')
    assert p.returncode != 0
    assert "잔재" in p.stderr
    assert _tree(dst / "web") == before
    left = _leftovers(dst)
    assert len(left) == 1 and os.listdir(dst / left[0]) == [], \
        "잔재 안으로 복사가 들어갔다"
