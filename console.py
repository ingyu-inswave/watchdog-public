"""watchdog 통합 콘솔. 현황 대시보드(/) + 제어(/op·/confirm) + claude-run(/claude-run) +
세션 목록(/sessions). ops_svc를 흡수·확장. 실행은 dispatch 공유 코어로 위임.
표시 이름은 "관제소"(ui.BRAND). site.toml `[console] bind` 로만 바인드. 토큰: soft=X-Watchdog-Token 헤더, hard/claude-run=폼 hidden 주입."""
import collections.abc
import contextlib
import datetime
import gc
import gzip
import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: F401 — 이 파일
# 자체는 이제 tlsserve.Server 로 뜨지만(이슈 #732), 지우지 마라: 테스트 다섯 곳(test_issue_close·
# test_issue_commits·test_merge_queue·test_projects·test_issue_summary)이 `console.ThreadingHTTPServer`
# 를 직접 지어 스텁 서버를 띄운다 — 지우면 그 다섯 곳이 한꺼번에 깨진다.

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import servepy  # noqa: E402 — 콘솔을 다른 파이썬으로 갈아 태우기(이슈 #20670)

if __name__ == "__main__":
    import owner        # 관제소 PC 가 아니면 여기서 끝난다(이슈 #20676). 갈아타기 앞이다 — 뒤면 갈아탄 파이썬이 못 뜬 것으로 읽힌다
    owner.require("콘솔")
    servepy.switch()    # site `[console] serve_python` — 갈아타면 돌아오지 않고 이 파일이 그 파이썬으로 처음부터 다시 돈다. 아래 import 가 몇 초라 그 앞이다
    import dbdoor
    import pclink
    dbdoor.beside("콘솔")     # DB 파일 곁에서 돈다. 갈아탄 뒤라야 남는다
    pclink.ensure()     # DB 를 열기 앞 — 배치와 워커가 지날 문과 다리의 유닛을 본다
import auth  # noqa: E402 — 요청의 「누구」·로그인 세션(팀 콘솔 P3, #1157)
import cache  # noqa: E402
import calldoor  # noqa: E402 — 통화 주소 `/call/…`(이슈 #20871)
import chain_view  # noqa: E402 — 이슈 화면 「사슬」 보기(이슈 #1956)
import batch  # noqa: E402
import claude_run  # noqa: E402
import config  # noqa: E402
import codeinbox  # noqa: E402
import codeopen  # noqa: E402
import codepick  # noqa: E402
import codeseen  # noqa: E402 — 본 기록·본 뒤 셈(이슈 #1374)
import codesend  # noqa: E402
import commits  # noqa: E402
import coord  # noqa: E402
import dbguard  # noqa: E402 — DB 깨짐 바로 알림(이슈 #1837)
import decisions  # noqa: E402
import defaults  # noqa: E402
import around_page  # noqa: E402 — 이슈 둘레 화면 `/issues/<번호>/around`(이슈 #20806)
import stuck_page  # noqa: E402 — 막힌 이슈 화면 `/issues/stuck`(이슈 #20795)
import askcard  # noqa: E402 — 팀원 요청 카드 조각과 공 넘기기 폼(이슈 #20494 판 2 Task 6)
import asks_page  # noqa: E402 — 팀원 요청 목록과 보내기 폼 `/asks`(이슈 #20494 판 2 Task 7)
import devdoor  # noqa: E402 — 직접 주소의 문: 등록한 기기만 연다(이슈 #20757)
import door_page  # noqa: E402
import door_view  # noqa: E402 — 설정 「등록한 기기」 카드의 주소
import desk  # noqa: E402 — 한 창 여러 칸 셸 문서·칸 모드 판정(이슈 #20088)
import disposition  # noqa: E402 — 판 밖 위임 처분(이슈 #1963)
import dispatch  # noqa: E402
import errand  # noqa: E402
import driver  # noqa: E402
import docs_page  # noqa: E402
import fetchstate  # noqa: E402 — 받기 번호·상태(이슈 #1374)
import flow_view  # noqa: E402 — 작업 흐름(이슈 #1082)
import gatelog  # noqa: E402
import gitlog  # noqa: E402
import herask_run  # noqa: E402 — 여기서 묻기(이슈 #20628)
import codeview  # noqa: E402
import sealfwd  # noqa: E402 — 봉한 옛 번호로 친 CLI 쓰기 넘기기(이슈 #20080)
import searchrecent  # noqa: E402 — 통합검색 사람별 기록(이슈 #1409 T6)
import screensend  # noqa: E402 — 화면 보내기 창의 보낼 곳 목록(이슈 #20110, 읽기만)
import fileview  # noqa: E402 — 저장소 밖 허용 자리 파일 보기 `/f/`(이슈 #1409 T7)
import livediff  # noqa: E402
import glance  # noqa: E402 — 한눈 알림(이슈 #20886)
import livewatch  # noqa: E402 — 이 일 지켜보기(이슈 #20791)
import livewatch_view  # noqa: E402
import malloctune  # noqa: E402 — 스레드별 C 메모리 구역 묶기(이슈 #2168)
import mineadd  # noqa: E402 — 「내가 할 일」 한 줄 담기 쓰기(이슈 #20152 판 2)
import made_view  # noqa: E402 — 이슈 화면 「만든 순」 보기(이슈 #2344 판 2)
import newissue  # noqa: E402 — 이슈 화면 「새 이슈 판」(이슈 #2344 판 3)
import hold  # noqa: E402 — 관제소 멈춤(이슈 #20676)
import inbox  # noqa: E402
import linepump  # noqa: E402 — 무거운 시험 줄의 펌프(이슈 #20701)
import linestate  # noqa: E402 — PC 탭이 겹쳐 그리는 시험 줄(이슈 #2669)
import markbatch  # noqa: E402 — 팀원 콘솔의 보낼 마크 묶음(이슈 #20442)
import markonce  # noqa: E402 — 같은 마크는 한 번만 담는다(이슈 #20568)
import teammarks  # noqa: E402 — 팀 포털 화면 마크 불러오기(이슈 #2182)
import teamjobs  # noqa: E402 — 팀 작업 손잡이·지난 실행 라우트(이슈 #20223 판 3)
import teamnames  # noqa: E402 — 메뉴 이름 키를 든 `/settings?at=` 넘기기(이슈 #20622)
import teampromote  # noqa: E402 — 팀으로 올린 대화의 새 번호(이슈 #20544)
import teamsync  # noqa: E402 — 팀 사본 동기화 스레드·「지금 맞추기」(이슈 #2294 판 C)
import teamver  # noqa: E402 — 팀 서버 판 상태 띠(이슈 #2294 판 D)
import team_page  # noqa: E402 — `/team` 동기화 상태 화면(이슈 #2294 판 C 3.10)
import indexer  # noqa: E402 — 본문 색인기 스레드(이슈 #1382)
import changes  # noqa: E402 — 화면 신선도 감시기·`/fresh`(이슈 #20004)
import boxreport  # noqa: E402 — API 세션이 올린 리포트의 띠와 틀(이슈 #20731)
import boxstat  # noqa: E402 — 타워 수집기 스레드(이슈 #20109)
import stagelog  # noqa: E402 — 단계 바뀜 기록 일꾼(이슈 #20328)
import pccode  # noqa: E402 — 콘솔이 듣는 자리를 다리에 알린다(이슈 #20912)
import pccheck  # noqa: E402 — 등록한 PC 의 점검(이슈 #20730)
import pcs  # noqa: E402 — PC 표본 스레드(이슈 #20228)
import phoneslot  # noqa: E402 — 폰 하단 끝 단추에 둘 것 `/talk/slot`(이슈 #20544)
import pc_view  # noqa: E402 — PC 등록 폼·값 길의 주소와 값 꼴(이슈 #20228 판 2)
import pclost_view  # noqa: E402 — 끊긴 PC 의 「기다린다」·「옮긴다」(이슈 #20676)
import pcmark  # noqa: E402 — 닿지 않는 PC 의 이름들(이슈 #20676)
import statusbar  # noqa: E402 — 상태 표시줄 조각·`/statusbar`(이슈 #20109)
import perf_view  # noqa: E402 — 현황 성능 탭 `/infra`·값 `/infra/perf/data`(이슈 #20163)
import issueload  # noqa: E402 — 프로세스를 이슈로 매기기, 이슈 목록 행의 값 `/issues/load`(이슈 #20268)
import issuelow  # noqa: E402 — 이슈 낮추기·되돌리기와 지키는 스레드(이슈 #20268)
import menucount  # noqa: E402 — 메뉴 숫자 셈·`/menu-counts`(이슈 #20115)
import prebuild  # noqa: E402 — 자주 여는 화면 미리 짓기 저장소·짓기 프로세스 관리(이슈 #20060 판 3)
import prebuild_worker  # noqa: E402 — 짓기 프로세스 지문(`fingerprint`) — 머리에서 표준 라이브러리만 싣는다
import issue_file  # noqa: E402
import issue_file_view  # noqa: E402
import issue_report  # noqa: E402
import issue_report_view  # noqa: E402
import issue_summary  # noqa: E402
import issuesec  # noqa: E402
import isolate  # noqa: E402 — 격리 머리 한 벌(이슈 #20059)
import showpage  # noqa: E402 — 「보여 주는 화면」 `/show` 목록(이슈 #20059 판 4)
import showroute  # noqa: E402 — `/show/<열쇠>/` 등록한 폴더·서버 내기(이슈 #20059 판 2)
import stageshell  # noqa: E402 — 폰 단계 껍데기 문서·갈아타기 부트 판정(이슈 #20200 판 2)
import project_file  # noqa: E402
import requirement  # noqa: E402 — 점검 기록 본문 상한(이슈 #1975)
import issues  # noqa: E402
import jump  # noqa: E402
import merge_band  # noqa: E402 — 머지 진행 띠 조각(이슈 #1328)
import merge_queue  # noqa: E402
import merge_gate_view  # noqa: E402 — 게이트 로그 보기(이슈 #1328 라운드 2)
import mergehome  # noqa: E402 — 저장소의 집이 부르는 문(이슈 #20676)
import notifications  # noqa: E402
import todos  # noqa: E402
import pan_ledger  # noqa: E402 — 판 장부 상태 바꾸기(이슈 #1779)
import permask  # noqa: E402 — 권한 요청 폰 답(이슈 #1992)
import peersock  # noqa: E402 — 세션 id 꼴(`SID_RE`) — 기다림 갈래가 자리를 잡기 전에 거른다(이슈 #2112)
import plugin_registry  # noqa: E402
import resv_view  # noqa: E402 — 예약 창(이슈 #20018)
import recheck_view  # noqa: E402 — 다시 챙길 날 창(이슈 #20147)
import retention  # noqa: E402 — 현황 「디스크」 절이 보관 측정 기록을 읽는다(#2350)
import retention_page  # noqa: E402 — 보관 현황 화면(#2325)
import retention_clean_page  # noqa: E402 — 보관 현황 비우기의 목록·확인·기록 화면(이슈 #20485 6-2)
import customer_doors  # noqa: E402 — 다른 화면에서 고객 기록으로 들어오는 길(#20796)
import customer_edit  # noqa: E402 — 고객 화면의 고치기와 끝내기(#20796)
import customer_page  # noqa: E402 — 고객 하나의 화면(#20796)
import usage_page  # noqa: E402 — 토큰 사용량 화면(#20436)
import rules_fix  # noqa: E402 — 규칙 화면 맡기기 POST(#20293 판 2)
import rules_page  # noqa: E402 — 규칙 화면(#20293)
import dashboard_page  # noqa: E402 — 대시보드 화면(#2386)
import river_page  # noqa: E402 — 「최근 2주」 화면 `/river`·값 `/river/data`(#20806 판 2)
import map_page  # noqa: E402 — 「전체 지도」 화면 `/map`·값 `/map/data`(#20806 판 3)
import skyline_page  # noqa: E402 — 이슈 스카이라인 `/skyline`·값 `/skyline/data`(#20328 판 2)
import repo_pick  # noqa: E402 — 이슈의 저장소 고르기(#20028)
import repo_panel  # noqa: E402 — 「안 정함」 정리 칸의 고르는 판 조각(#20179 판 5)
import repos_page  # noqa: E402 — 저장소 화면(#20028)
import update_page  # noqa: E402 — 업데이트 화면(#20310)
import updaterun  # noqa: E402 — 「지금 업데이트」 실행 기록(#20311)
import repos_steps  # noqa: E402 — 저장소 더하기·묶기·끄고 켜기, 프로젝트 기본의 걸음(#20028)
import sessionref  # noqa: E402
import talkview  # noqa: E402 — 이슈 대화 면 페이지·흐름 조각·탭 상태(이슈 #2245)
import talkmedia  # noqa: E402 — 대화 면 미디어 형식 가름·리포트 대표 그림(이슈 #2245 판 3)
import notify  # noqa: E402
import next_action  # noqa: E402 — 다음 할 일 판정·열람 기록(이슈 #1327)
import next_view  # noqa: E402 — 다음 할 일 카드·상세 머리 한 줄(이슈 #1327)
import delegate_view  # noqa: E402 — 맡길 거리(이슈 #1228)
import onelook  # noqa: E402 — 화면 하나를 짓는 동안 한 번만 읽기(이슈 #20853)
import oldissues  # noqa: E402 — 없앤 상태별 목록의 옛 주소 표(이슈 #20619)
import outpulse  # noqa: E402 — 진행 중 줄의 출력 토큰 `/issues/pulse`(이슈 #20699)
import palette  # noqa: E402
import work  # noqa: E402 — 내장 실행기의 대기 일 고리(늦춘 멈춤, #1159)
import plainchat  # noqa: E402 — 이슈 없이 여는 대화 `/talk`(이슈 #20544)
import plainoutside  # noqa: E402 — 관제소 밖에서 연 세션을 대화로 열기(이슈 #20544 판 2)
import plaindiff  # noqa: E402 — 그 대화의 바뀐 파일과 「이슈로 바꾸기」 판(#20544)
import plainpage  # noqa: E402 — 그 화면(#20544)
import plan  # noqa: E402
import preview  # noqa: E402
import projects  # noqa: E402
import prompt_pieces  # noqa: E402
import repos  # noqa: E402
import showreg  # noqa: E402 — `watchdog show` 등록 표(이슈 #20059 판 2)
import connectstart  # noqa: E402 — 내 도구 이어 붙이기 시작(이슈 #20434 판 4)
import fieldstart  # noqa: E402 — 기술지원 시작(이슈 #2022)
import remoteview  # noqa: E402 — 원격 보기 진행 작업(이슈 #1374)
import routes  # noqa: E402
import secretary  # noqa: E402 — 조수 시작(이슈 #20111)
import secretary_board  # noqa: E402 — 조수 판(이슈 #20111 판 3)
import tempsec  # noqa: E402 — 임시 조수(이슈 #20111 판 3) — 넘기기 대기 일(`temp_give`) 처리기도 import 때 선다
import chathold  # noqa: E402 — 보낸 글을 몇 초 들고 있기(이슈 #20705) — 대기 일 `chat_hold` 처리기가 import 때 선다
import phoneanswer  # noqa: E402 — 폰 알림에서 누른 답을 들고 있다가 저장하기(이슈 #20790) — 대기 일 `app_answer` 처리기가 import 때 선다
import chatsched  # noqa: E402 — 예약 발송·임시저장(이슈 #20289) — 대기 일 `chat_sched` 처리기가 import 때 선다
import chatstt  # noqa: E402 — 음성 메시지 받아쓰기(이슈 #20346) — 대기 일 `chat_stt` 처리기가 import 때 선다
import forcerelay  # noqa: E402 — 새 세션으로 넘어가기(이슈 #20300) — 일 `force_relay` 처리기가 import 때 선다
import search  # noqa: E402
import searchpreview  # noqa: E402 — 검색 창 미리보기 몸통(이슈 #1409 T11)
import searchstream  # noqa: E402
import sentact  # noqa: E402 — 옮길 곳 목록 `/talk/dests`(이슈 #20705)
import sessionacts  # noqa: E402
import sessionchat  # noqa: E402
import sessionctl  # noqa: E402
import sessionlist  # noqa: E402
import talklist  # noqa: E402
import talkmine  # noqa: E402 — 대화 면 내 글 목록 GET(이슈 #20071)
import talkpair  # noqa: E402 — 내 글의 답을 본 것(이슈 #20883)
import talkfind  # noqa: E402 — 대화 면 이 대화에서 찾기 GET(이슈 #20301)
import talkdrawer  # noqa: E402 — 대화 면 ＋ 서랍 칸 차례 저장(이슈 #20071)
import talkdraft  # noqa: E402 — 쓰던 글과 첨부를 기기 사이에 잇기(이슈 #20783)
import talkacts  # noqa: E402 — 대화 ⋮ 메뉴의 고정·다음 회차 모델·되돌리기(이슈 #20061)
import settings_page  # noqa: E402
import factory_basket  # noqa: E402 — 올린 공장값 기록 정리(기동 때, 이슈 #20509)
import factory_view  # noqa: E402
import teamset_view  # noqa: E402
import hotkeys  # noqa: E402
import movedrow  # noqa: E402 — 옮겨 간 세션의 쓰기 거절(이슈 #20676)
import mylinks  # noqa: E402 — 내 링크 저장값(이슈 #20434)
import mylinks_view  # noqa: E402 — 설정 화면 「내 링크」·「켤 때 빠진 것」 카드와 그 길(이슈 #20434)
import mymenu  # noqa: E402
import mymenu_page  # noqa: E402 — 내 메뉴 고치기 화면·저장·셈 JSON(이슈 #1647)
import keys_page  # noqa: E402
import keyuse  # noqa: E402 — 키 사용 날 기록(이슈 #2346)
import relay_client  # noqa: E402 — 사외 길 나가는 연결 스레드(이슈 #2294 판 F 작업 7)
import relayproto  # noqa: E402 — 쪽 이동 화면 캐시 머리 `NAV_CACHE`·`NAV_VARY`(이슈 #20060 판 2)
import relayreach  # noqa: E402 — 알림·링크 물러서기 판정과 재기 스레드(이슈 #20219 판 3)
import teamapi  # noqa: E402 — 사외 길을 켤 때 서버가 아는 내 아이디(`GET /me`, 이슈 #2294 판 F 작업 8)
import tlsserve  # noqa: E402
import steward  # noqa: E402 — 이슈 관리인(이슈 #914)
import subbrake  # noqa: E402 — subagent 맥락 브레이크 설정 내보내기(이슈 #20341)
import tracker  # noqa: E402
import termdoor  # noqa: E402 — 터미널의 채널과 셸(이슈 #20898)
import termhosts  # noqa: E402 — 붙을 PC 의 목록(이슈 #20898)
import termkeys  # noqa: E402 — 터미널을 허락한 기기(이슈 #20898)
import term_view  # noqa: E402 — 터미널 화면(이슈 #20898)
import termset_view  # noqa: E402 — 설정 「PC 에 붙기」 카드(이슈 #20898)
import termopen  # noqa: E402 — 터미널과 원격 데스크톱을 여는 자리의 재료(이슈 #20898)
import tokenturn  # noqa: E402 — 토큰 바꾸기(이슈 #20757)
import tooldoor  # noqa: E402 — 바깥 도구 문 `/api/tool/v1/`(이슈 #20434 판 2)
import applink  # noqa: E402 — 모바일 앱에 폰 잇기(이슈 #20594): 코드 받기
import appdirect  # noqa: E402 — 바로 보내기 켜기·끄기·시험 알림(이슈 #20775)
import appdoor  # noqa: E402 — 앱 문 `/api/app/`(이슈 #20594)
import secret_page  # noqa: E402 — 비밀값 넣는 화면(이슈 #20726)
import proof_page  # noqa: E402 — 확인자 띄우기 화면(이슈 #20731)
import secretgate  # noqa: E402 — 저장하기 앞에서 비밀값을 막는 문(이슈 #20765)
import share_page  # noqa: E402 — 폰 공유로 온 파일을 넣을 자리 고르기(이슈 #20652)
import photonote  # noqa: E402 — 사진을 올리는 브라우저의 길(이슈 #20792)
import app_view  # noqa: E402 — 설정 「폰 앱」 카드의 끊기 주소와 돌아갈 곳(이슈 #20594)
import tooltoken  # noqa: E402 — 도구 토큰 표(이슈 #20434 판 2)
import workspan  # noqa: E402 — 리포트 알림의 「일 아직」 한 줄(이슈 #20134 판 B)
import scope  # noqa: E402 — 보는 저장소 낱말과 쿠키(이슈 #20179 판 4)
import scope_picker  # noqa: E402 — 보는 저장소 고르개 판 `/scope/picker`(이슈 #20179 판 4 작업 7)
import viewing  # noqa: E402 — 대화 면을 보는 중 신호(이슈 #20173)
import typingmark  # noqa: E402 — 글 쓰는 중 신호(이슈 #20877)
import ui  # noqa: E402
import verdict  # noqa: E402
import view  # noqa: E402 — 보기 설정 뿌리 값(이슈 #20317)
# 주기·문턱의 정본은 config 다(이슈 #558) — 첫 화면 점검 타일이 같은 값을 읽어야
# 두 화면의 낡음 판정이 갈리지 않는다.
from config import (SNAPSHOT_STALE_SEC as STALE_AFTER_SEC,  # noqa: E402
                    TOKEN_PATH, WATCH_PERIOD_SEC)
from ops import TRACK_RE  # noqa: E402
import wdhome  # noqa: E402


class RelayUnreachable(Exception):
    """relay 상태를 **물어보지 못했다**. '트랙이 없다'와 절대 같은 값으로 접지 마라.

    이 예외가 없던 시절의 결함(2026-08-05 실증): ssh 가 실패하면 stdout 이 비고
    parse_relay_status 가 빈 목록을 내, /relay 는 "등록된 트랙이 없습니다", /pending 은
    "판단 대기 중인 트랙이 없습니다" 라고 **단언**했다. 폰에서 그 화면은 '아무 일 없음'
    으로 읽히므로, 답을 기다리며 멈춘 판을 밤새 못 알아챈다. 못 물어본 것은 못 물어봤다고
    말해야 한다."""


# 바인드 주소와 포트 — env `OPS_SVC_HOST`·`OPS_SVC_PORT` → site.toml `[console]` → 루프백 8097.
# 규칙의 정본은 `config.CONSOLE_BIND`·`CONSOLE_PORT` 한 곳이다(이슈 #1050).
HOST = config.CONSOLE_BIND
PORT = config.CONSOLE_PORT
# `/o` 가 code-server 주소 없이 불렸을 때의 한 줄(이슈 #1050).
CODE_SERVER_OFF_MSG = "code-server 주소가 설정돼 있지 않다 — site.toml [code] server_url"
OPS_LOG = os.environ.get("OPS_SVC_LOG", wdhome.path("ops.log"))


def ttyd_base():
    """터미널(ttyd) 주소 — env `WATCHDOG_TTYD_BASE` → 터미널 제공자(`PROVIDERS["terminal"].base()`, 이슈 #1051 —
    사용자 값은 home 플러그인) → 빈 값. 부를 때 읽는다(플러그인은 이 모듈 import 끝에 실린다).
    **핵심 화면은 이 값을 더 쓰지 않는다** — 웹 터미널 단추는 걷었다(이슈 #2395, ttyd-term 은 11-14 부터 꺼져 있고 다시
    켜지 않는다). home 플러그인 시험이 이 이름을 읽어 남겨 둔다 — 그 쪽을 걷을 때 함께 지운다."""
    env = os.environ.get("WATCHDOG_TTYD_BASE")
    if env is not None:
        return env
    term = plugin_registry.PROVIDERS.get("terminal")
    return (term.base() or "") if term is not None else ""


# 터미널 주소는 사내 전용이다 — 사외 길 응답에서 `/offsite/` 안내로 바뀐다(사외 링크 설계 3.3). 부를 때 이 모듈 전역을
# 찾는 람다라 시험이 `ttyd_base` 를 갈아 끼우면 그대로 먹는다.
config.register_internal_origin(lambda: ttyd_base())

# `/favicon.ico` 를 200 으로 답하기 위한 자리표시 아이콘(이슈 #579 3항) —
# 브라우저가 페이지마다 자동으로 두드리는데 지금은 404(text/html)라 접근
# 로그가 그 잡음으로 덮인다. `assets/` 에 아이콘 파일을 두지 않는 이유:
# `bin/deploy-console` 은 `assets/` 를 통째로 옮기지 않고 고정 자산 목록
# (스크립트의 `static_assets` 배열과 아래 `ASSET_STATIC`)에 적힌 파일만
# 옮긴다. 새 파일을 두면 두 목록에 함께 등재하는 배포 변경이 따라붙고,
# 바이트 상수로 두면 같은 커밋 안에서 끝난다.
FAVICON_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    b'<circle cx="16" cy="16" r="15" fill="#1d4ed8"/>'
    b'<circle cx="16" cy="16" r="6" fill="#fff"/>'
    b'</svg>'
)

# 흡수·접기(이슈 #354) — 폰 북마크·옛 알림 링크가 죽지 않게 보낸다.
# `/pending` 이 2026-08-07 에 쓴 방식과 같다. 표로 두는 이유: `elif` 로 흩으면
# 테스트가 그 분기에 못 닿는다(콘솔 테스트는 HTTP 를 안 띄운다).
ABSORBED = {
    "/memos": "/inbox",        # 텍스트 메모 = 조각. 음성은 /meetings 가 계속 받는다
    "/claude-run": "/inbox",   # 발사는 인박스·이슈에서 한다
    # 판정(`/verdict`)은 이슈 #354 로 세웠다가 **실사용 0 으로 되접었다** —
    # 회차 204건에 판정 클릭 1건, `verdict` 값을 읽는 소비처는 자기 화면뿐이라
    # 안 눌러도 막히는 것이 없었다. 회차 카드(리포트·범위 diff·나란히 놓기)는
    # 이슈 상세에 그대로 산다 — 값어치는 거기 있고 도달도 거기서 된다.
    # **흡수처를 `/verdict` 로 두면 302 가 두 번 튄다** — 폰 북마크·옛 알림
    # 링크가 최종 목적지로 한 번에 가야 하므로 셋 다 `/issues` 직행이다.
    "/verdict": "/issues",
    "/relay": "/issues",       # 답하고 재개 — relay 트랙 자체가 멎었다
    # `/sessions` 는 이슈 #1024 로 세션 목록으로 되살렸다 — 사람 할 일(답하기·띄우기·터미널)을 담는다(spec 1.4).
    "/ai": "/issues",          # 목록만. `/ai/s/<id>` 상세는 판정 근거라 산다
    "/work": "/merge",         # 워크트리는 머지 큐가 본다
    # 최근 처리(#477)는 만든 순 「처리된 순」으로 흡수(#2348 판 2, 판단 79) — `p`·`n` 은 버린다
    "/recent": "/issues?view=made&order=done",
    # 채팅 방 화면은 비서 아래 `/assist/chat` 으로 옮겼다(#2348 판 2, 판단 10) — 방을 가리키는 옛 주소는
    # `absorbed_dest` 가 질의째 그리로, 그 밖은 비서로 보낸다
    "/chat": "/assist",
    # 달력은 일정의 보기로 합쳤다(#2348 판 3, 판단 10·56) — 보기가 등록돼 있으면 `absorbed_dest` 가 `view`·`off`·`src` 를 옮긴다
    "/calendar": "/plan",
    "/roadmap": "/issues",     # 로드맵 폐기(#2348 판 3, U1) — 질의는 버린다
    "/ai/usage": "/usage",     # 개인 플러그인의 옛 사용량 화면 → 토큰 사용량(#20436 판 3) — 질의는 버린다(기간 글자의 뜻이 다르다)
    "/today": "/issues",       # 오늘 흡수(#2348 판 4, U3) — 질의는 버린다. 「지금」도 이슈로 합쳤다(#20145 판 2)
    # 내 요청 화면은 이슈 목록의 「내 요청」 칩으로 합쳤다(#20558, 사람 결정 20525.7) — 찾던 글 `q` 는 `absorbed_dest` 가 잇는다
    "/requests": "/issues?asked=1",
}

# 옛 `/calendar?…` 질의 가운데 일정 보기(`/plan?view=…`)가 그대로 받는 이름 — `remember`·`d` 는 버린다
CALENDAR_CARRY = ("view", "off", "src")


def ref_place(headers, host, base):
    """`Referer` 의 자리 — `-` 없음, `in` 이 관제소(`host` 의 접두 `base` 아래), `out` 그 밖(사외 길의 팀 포털도 여기다)."""
    ref = headers.get("Referer") or ""
    if not ref:
        return "-"
    try:
        r = urllib.parse.urlsplit(ref)
    except ValueError:
        return "out"
    return "in" if host and r.netloc == host and (r.path or "/").startswith(base + "/") else "out"


_NAV_SITES = ("none", "same-origin", "same-site", "cross-site")
_NAV_MODES = ("navigate", "cors", "no-cors", "same-origin", "websocket")


def nav_mark(headers, host, base):
    """`/` 를 어느 길로 열었나(이슈 #20025) — `ops.log` 꼬리 ` nav=…` 의 값. 요청 머리는 무엇이든 들어올 수 있어 정해진 낱말만
    적고(없으면 `-`, 낯선 값은 `other`) `Referer` 는 주소를 남기지 않고 자리만 적는다(`ref_place`).
    `reload` 는 새로고침 때 브라우저가 싣는 `Cache-Control`, `mobile` 은 폰 브라우저의 `Sec-CH-UA-Mobile` 이다."""
    def word(name, known):
        v = (headers.get(name) or "").strip().lower()
        return v if v in known else ("other" if v else "-")
    fresh = (headers.get("Cache-Control") or "").strip().lower() in ("max-age=0", "no-cache")
    return (f"site:{word('Sec-Fetch-Site', _NAV_SITES)},mode:{word('Sec-Fetch-Mode', _NAV_MODES)},"
            f"user:{int(headers.get('Sec-Fetch-User') == '?1')},ref:{ref_place(headers, host, base)},"
            f"reload:{int(fresh)},mobile:{int(headers.get('Sec-CH-UA-Mobile') == '?1')}")


def absorbed_dest(path, query):
    """흡수된 `path`(`ABSORBED` 의 키)가 보낼 주소. 질의를 옮기는 흡수는 `/chat`·`/calendar`·`/requests` 셋이다.
    `/chat` — 질의에 빈 값이 아닌 `space` 가 있으면 방 화면 `/assist/chat?` 뒤에 질의를 **원문 그대로** 붙인다.
    다시 인코딩하면 KST 오프셋의 `+` 가 공백으로 뭉개진다(`plugins/google/chat.py` 의 `_q`).
    `/calendar` — 일정 화면에 보기가 등록돼 있으면 `CALENDAR_CARRY` 이름의 조각만 원문 그대로 `/plan?` 뒤에 잇는다
    (남은 것이 없거나 보기가 없으면 `/plan`).
    `/requests` — 빈 값이 아닌 찾기 글 `q` 만 원문 그대로 잇는다(이슈 #20558). 그 밖은 표 값이다(질의는 버린다)."""
    if path == "/chat" and (urllib.parse.parse_qs(query).get("space") or [""])[0]:
        return "/assist/chat?" + query
    if path == "/calendar" and plugin_registry.screen_views("/plan"):
        keep = [c for c in query.split("&") if c.partition("=")[0] in CALENDAR_CARRY]
        if keep:
            return "/plan?" + "&".join(keep)
    if path == "/requests" and (urllib.parse.parse_qs(query).get("q") or [""])[0].strip():
        return ABSORBED[path] + "&" + next(c for c in query.split("&") if c.startswith("q=") and len(c) > 2)
    return ABSORBED[path]


# do_GET/do_POST 첫 줄이 요청마다 덮어쓰는 스레드 로컬(이슈 #731) — keep-alive 로
# 한 스레드가 여러 요청을 받으므로 스레드 전역이 아니라 요청마다 갈아 끼운다.
_REQ = threading.local()


class ClientGone(ConnectionError):
    """응답을 쓰는데 받는 쪽이 이미 떠났다(BrokenPipe·ConnectionReset — 이슈 #20014). 화면을 옮기거나 탭을 가린 브라우저가
    긴 대기(`wait=1`)를 끊은 것이지 콘솔 결함이 아니다. `ConnectionError` 의 자식이라 `_do_get` 밖으로 새어도
    `tlsserve` 의 두 길(TLS·`serve_inproc`)이 traceback 없이 닫는다."""


CLIENT_GONE_CODE = 499   # 감사 로그의 「받는 쪽이 먼저 끊었다」(nginx 관례) — 500 으로 적으면 콘솔 결함과 섞인다(이슈 #20015 측정)


_LOG_TICKET_RE = re.compile(r"/~[^/?]*")


def _log(method, path, tok_hdr, code):
    """감사 로그(토큰 값 미기록 — 존재 여부만). UA 원문은 기록하지 않는다 —
    요청 헤더라 무엇이든 들어올 수 있고, 필요한 것은 거를지 말지뿐이다(이슈
    #731) — `HeadlessChrome` 이 있으면 줄 끝(` -> {code}` 뒤)에 ` ua=headless`
    만 붙인다. `/` 요청에는 ` nav=…`(`nav_mark`)도 붙는다. 줄 머리 모양은 그대로다 — 열람률 측정 스크립트(views.py·
    follow.py)가 머리부터 re.match 한다. `/fresh?move=` 요청에는 ` move=…`(`changes.move_mark`, 재는 줄 — 이슈 #20060)가
    붙고, `/fresh` 줄은 질의를 적지 않는다. 화면이 타이머를 켜고 끄거나 돌린 요청에는 ` timer=<유닛>:<동작>:rc=<n>`(이슈 #20223
    판 2 — 감사)이, 팀 작업 손잡이가 서버에 받아들여진 요청에는 ` tjob=<작업 id>:<on|off|run|schedule>:ok`(판 3)가 붙는다 —
    `timer=` 는 systemctl 종료 코드를 든 계약이라 팀 작업은 이름을 달리한다. 꼬리 차례는 ` via=relay` → ` nav=`/` move=`/` timer=`/
    ` tjob=` → ` ua=headless` 다."""
    suffix = " ua=headless" if "HeadlessChrome" in getattr(_REQ, "ua", "") else ""
    if getattr(_REQ, "tjob", ""):                # 팀 작업 손잡이 결과(`teamjobs.handle`, 이슈 #20223 판 3)
        suffix = " tjob=" + _REQ.tjob + suffix
    if getattr(_REQ, "timer", ""):               # 타이머 동작 결과(`batch.handle_timer`, 이슈 #20223 판 2)
        suffix = " timer=" + _REQ.timer + suffix
    if getattr(_REQ, "move", ""):                # 화면이 실은 이동 시간(`changes.move_mark`, 이슈 #20060)
        suffix = " move=" + _REQ.move + suffix
    if getattr(_REQ, "nav", ""):                 # `/` 를 어느 길로 열었나(`nav_mark`, 이슈 #20025)
        suffix = " nav=" + _REQ.nav + suffix
    if getattr(_REQ, "via", "") == "relay":      # 사외 길(중계)로 온 요청 — 줄 머리는 그대로, 끝에만 붙인다(판 F 3.7)
        suffix = " via=relay" + suffix
    ticket = _LOG_TICKET_RE.match(path)          # 문의 표(이슈 #20757)는 그 문서를 여는 자격이다 — 떼어 두고 나머지를 아래에서 마저 가린다
    if ticket:
        path = path[ticket.end():]
    if path.partition("?")[0] == door_page.PATH:
        path = door_page.PATH                    # 등록 코드를 질의에 붙여 연 주소도 적지 않는다
    if path.partition("?")[0] == relay_client.LAN_LOGIN_PATH:
        # 사내 주소 로그인은 질의(state·next)를 적지 않는다 — 예외 갈래가 `self.path` 를 그대로 넘겨도 가린다(이슈 #20219 판 2)
        path = relay_client.LAN_LOGIN_PATH
    if path.partition("?")[0] == changes.PATH:
        # 신선도 묻기는 질의를 적지 않는다 — 번호·기동 id 는 쓸모가 없고 재는 값은 꼬리로만 남긴다(이슈 #20060)
        path = changes.PATH
    if path.startswith((customer_page.PREFIX, "/search", "/photos/near")):
        path = path.partition("?")[0]            # 찾는 글에 고객 이름(이슈 #20796)이나 회의 제목(이슈 #20792)이 든다
    if path.startswith(tooldoor.PREFIX):
        # 바깥 도구 문의 질의에는 폰 폴더 이름이 실린다 — 예외 갈래가 `self.path` 를 그대로 넘겨도 가린다(이슈 #20704)
        path = path.partition("?")[0]
    path = share_page.redact(path)         # 공유한 파일의 열쇠와 찾기 글은 적지 않는다(이슈 #20652)
    path = permask.redact(path)            # 승인 화면 키(`/perm/<키>`)는 로그에도 남기지 않는다(이슈 #1992)
    if path.startswith(showroute.PREFIX):
        # `/show/` 열쇠는 문(`devdoor`)을 켜지 않은 직접 주소에서 로그인 없이 읽는 자격이다 — 예외 갈래처럼 `self.path` 를 그대로 넘겨도 가린다(#20059 판 2)
        path = "/show/<key>/"
    if ticket:
        path = "/~<ticket>" + path
    _REQ.logged = True                     # 한 요청 한 줄 — 끊김 갈래(`ClientGone`)가 이미 적힌 요청에 줄을 더하지 않게
    try:
        with open(OPS_LOG, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {method} {path} "
                    f"hdr_token={'Y' if tok_hdr else 'N'} -> {code}{suffix}\n")
    except OSError:
        pass


def _read_token():
    try:
        with open(TOKEN_PATH) as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""


# 화면이 폼·fetch 에 싣는 쓰기 토큰은 `auth.page_token()` 한 자리가 낸다(문이 설 수 있는 관제소면 공유 토큰에서 파생한 값, 이슈 #20757). 상단 바 마킹 토글(이슈 #1120)도 `ui.page()` 가 그리면서 같은 것을 읽는다.
# 공유 토큰 원천은 늦게 묶는다 — 테스트가 `console._read_token` 을 갈아 끼우면 두 길이 모두 그 값을 읽는다
# (함수 자체를 넘기면 진짜 토큰이 테스트 출력에 실린다, #1120 리뷰). auth 는 console 을 import 하지 않는다.
ui.set_token_source(auth.page_token)
auth.set_token_source(lambda: _read_token())
# 판 비교 띠(이슈 #2294 판 D 3.4) — `[team] url` 이 비면 빈 값이라 개인 콘솔 화면은 그대로다.
ui.set_band_source(teamver.band)


def _site_link_line(no, name, _url, why):
    """알림 한 줄 — 번호 0 은 파일 속 줄이 아니라(팀 서버 관리 줄·`links` 가 표 목록이 아님) 「0번째 줄」을 적지 않는다."""
    if no:
        return f"{no}번째 줄 {name} — {why}"
    return f"{name} — {why}" if name else why


def _report_site_links():
    """site.toml `[[links]]` 에서 뺀 줄이 있으면 알림 한 건(이슈 #20434) — 같은 날은 한 번. 알림이 죽어도 콘솔은 뜬다."""
    bad = list(ui.SITE_LINK_BAD)
    if not bad:
        return
    try:
        notify.emit("other", f"메뉴 링크 {len(bad)}줄을 뺐다",
                    body="\n".join(_site_link_line(*b) for b in bad),
                    prio=4, dedup=f"site-links:{time.strftime('%Y-%m-%d')}", tags=["warning"],
                    lane="alert", about="사이트 설정", gist="틀린 줄만 뺐다 — 관제소는 떴다",
                    url="/settings#sec-skipped")
    except Exception as e:  # noqa: BLE001 — 알림이 죽어도 콘솔은 뜬다
        print(f"메뉴 링크를 뺀 일을 알림함에 못 남겼다: {e}", file=sys.stderr)


def _domain_sync():
    """`ui` 의 도메인 주소 캐시를 지금 스위치에 맞춘다(이슈 #20149) — 뜰 때, 켜고 끌 때, 중계 스레드가 스스로 끌 때. 못 읽으면 옛 값 그대로다."""
    try:
        ui.set_domain(relay_client.domain())
    except Exception as e:  # noqa: BLE001 — 앱 이름과 한 줄 때문에 콘솔이 안 뜨거나 끄기가 실패하면 안 된다
        print(f"[relay] 도메인 주소를 못 읽었다({e.__class__.__name__}): {e}", file=sys.stderr, flush=True)


def _domain_up():
    """띠가 도메인 주소를 내나 — 물러서기 판정(`relayreach.rung_now`)이 `domain` 일 때만(이슈 #20219 판 3). 스위치가 켜져 있고
    중계가 이어졌어도 도메인 재기가 실패했으면 거짓이다."""
    on, _owner = relay_client._read_switch()
    cl = relay_client.CLIENT
    state = cl.status().get("state") if cl is not None else "off"
    return relayreach.rung_now(on, state) == "domain"


relay_client.ON_TURN_OFF = _domain_sync
ui.set_domain_up_source(_domain_up)

# 쓰기 검사의 몸통은 `auth` 로 옮겼다(폼은 `auth.form_ok`, 헤더는 `auth.header_ok`, 둘 다 fail-closed 상수시간).
# 이 이름은 비교 함수 별칭으로만 남는다 — 공유 토큰을 직접 대조하는 호출은 콘솔에 0 이다(test_write_auth).
_token_ok = auth._eq


def _page(msg, *, title=ui.BRAND, active=""):
    return ui.message_page(msg, title=title, active=active)


def _not_found(path):
    """없는 주소 404 화면(#760 G1-21) — 본문은 `ui.not_found_page`(플러그인도 같은 화면을 낸다)."""
    return ui.not_found_page(path)


def _drop_query_key(u, key):
    """파싱된 주소 `u` 의 질의에서 이름이 `key` 인 마디만 뺀다 — 나머지 마디는 글자 그대로(다시 인코딩하지 않는다)."""
    if not u.query:
        return u
    keep = [seg for seg in u.query.split("&") if urllib.parse.unquote_plus(seg.partition("=")[0]) != key]
    return u._replace(query="&".join(keep))


def _app_path(path):
    """요청 경로에서 역프록시 접두(`config.base_path()`)를 뗀 앱 경로. 지금 프록시는 접두를 떼고 넘기지만, 화면의
    지금 경로 표식은 접두가 붙어 와도 같은 경로로 재야 한다. 접두 뒤가 `/` 이거나 끝일 때만 뗀다."""
    base = config.base_path()
    if base and (path == base or path.startswith(base + "/")):
        return path[len(base):] or "/"
    return path


LOCAL_QUEUE_SEC = 15


def _plain_push_step(conn):
    """대화의 폰 알림(이슈 #20544, `plainpush.check`) — 화면을 안 여는 동안에도 답과 물음이 폰에 가게 기록을 다시 읽고 알릴 일을 알린다. 세션 목록은
    캐시를 먼저 쓰고, 보낼 결과가 있는데 캐시가 비었거나 그 턴이 끝난 때보다 낡았을 때만 새로 묻는다(`live_agents`, 8초 캐시) — 보낼 것이 없으면
    아무것도 안 묻는다. 목록을 모르면 결과는 안 나간다(물음이 소리 없는 결과로 먼저 가지 않게). 콘솔이 꺼진 때는 감시 점검이 맡는다."""
    import plainpush
    rows, age = peek_agents(max_age=PANEL_AGENTS_AGE)
    plainpush.check(conn, agents=rows, agents_at=None if rows is None else time.time() - age, fetch=live_agents)


def _local_queue_loop(*, wait=time.sleep, interval=LOCAL_QUEUE_SEC):
    """내장 실행기의 대기 일 고리 — 때가 된 `queued` 일(늦춘 멈춤, 열린 결정 4)을 `interval` 마다 처리한다. 같은 회차에 임시
    조수 쓸기(`tempsec.sweep` — 결과 없이 끝난 임시 조수 줄, 닫힌 뒤 살아 있는 세션 끄기)와 대화의 폰 알림(`_plain_push_step`)도 돈다.
    일을 잃은 음성 메시지 줍기(`chatstt.sweep`)와 콘솔이 내려가 끝을 못 본 답 전하기 알리기(`batch.aside_sweep`, 이슈 #20643)도 여기서 돈다. 한 번의 실패는 다음 회차를 막지 않고, 일 처리의 실패가 쓸기를 막지 않는다."""
    while True:
        wait(interval)
        if hold.why():          # 관제소가 멈췄다(이슈 #20676) — 행은 그대로 있어 풀린 뒤의 회차가 집는다
            continue
        for step in (work.run_queued, tempsec.sweep, chatstt.sweep, batch.aside_sweep, _plain_push_step):
            try:
                conn = tracker.connect()
                try:
                    step(conn)
                finally:
                    conn.close()
            except Exception:                                   # noqa: BLE001 — 고리는 죽지 않는다
                traceback.print_exc()


def _factory_sweep():
    """콘솔이 뜰 때 한 번 — 표지 없이 공장값과 같은 옛 설정 행(`defaults.sweep_legacy`)과 공장 이름과 같은 메뉴·묶음 이름
    (`mymenu.sweep_factory_names`)을 지운다(이슈 #20509). 보이는 값은 그대로다. 올린 공장값 가운데 업데이트로 이미 공장값이 된 항목도
    기록에서 걷는다(`factory_basket.prune`). DB 가 안 되면 적고 넘긴다 — 콘솔은 뜬다."""
    keys, names = [], 0
    try:
        conn = tracker.connect()
        try:
            keys = defaults.sweep_legacy(conn)
            names = mymenu.sweep_factory_names(conn)
            factory_basket.prune(conn)
        finally:
            conn.close()
    except sqlite3.Error as e:
        print(f"옛 설정 행을 지우지 못했다({e.__class__.__name__}): {e}", file=sys.stderr, flush=True)
    if keys or names:
        what = keys + ([f"메뉴·묶음 이름 {names}개"] if names else [])
        print(f"옛 설정 행 {len(keys) + names}개를 지웠다: {', '.join(what)}", flush=True)


def _temp_recover():
    """콘솔이 뜰 때 한 번 — 넘기는 도중 내려가 「띄우는 중」으로 남은 대화 글을 정리한다(`tempsec.recover`). 요청을 받기 전에
    돌아 새로 온 맡기기와 겹치지 않는다. 실패해도 콘솔은 뜬다."""
    try:
        conn = tracker.connect()
        try:
            return tempsec.recover(conn)
        finally:
            conn.close()
    except Exception:                                           # noqa: BLE001
        traceback.print_exc()
        return None


def _hold_deps():
    """들고 있던 글(이슈 #20705)을 넘기는 부수효과 — 보내기 라우트(`sessionchat_send`)와 같은 목록 캐시·가드·캐시 비우기다."""
    agents, err = _agents_or_none()
    registry, _why = _registry_or_none()
    return chatsched.Deps(agents, err, _agents_all_or_none, registry, dispatch.resume_claude, peersock.lookup,
                          dispatch.post_chat, peersock.there, _wake_guard, invalidate_agents, None)


def _hold_start():
    """콘솔이 뜰 때 한 번 — 내려가기 전에 들고 있던 글이 있으면 타이머를 건다(`chathold.boot`). 실패해도 콘솔은 뜨고, 글은 대기 일
    `chat_hold` 가 넘긴다."""
    try:
        with contextlib.closing(tracker.connect()) as conn:
            return chathold.boot(conn)
    except Exception:                                           # noqa: BLE001
        traceback.print_exc()
        return None


def _phone_answer_start():
    """콘솔이 뜰 때 한 번 — 내려가기 전에 폰 알림에서 누른 답이 남았으면 타이머를 건다(`phoneanswer.boot`). 실패해도 콘솔은 뜨고, 답은 대기 일
    `app_answer` 가 넘긴다."""
    try:
        with contextlib.closing(tracker.connect()) as conn:
            return phoneanswer.boot(conn)
    except Exception:                                           # noqa: BLE001
        traceback.print_exc()
        return None


def _voice_recover():
    """콘솔이 뜰 때 한 번 — 받아쓰거나 보내던 중에 내려간 음성 메시지의 일을 다시 넣는다(`chatstt.recover`, 이슈 #20346). 대기 일
    고리보다 먼저 돌아 같은 행의 일이 겹치지 않는다. 실패해도 콘솔은 뜬다."""
    try:
        conn = tracker.connect()
        try:
            return chatstt.recover(conn)
        finally:
            conn.close()
    except Exception:                                           # noqa: BLE001
        traceback.print_exc()
        return None


def _flip_recover():
    """콘솔이 뜰 때 한 번 — 뒤집은 것을 전하는 중에 내려가 「보내는 중」으로 남은 줄을 정리한다(`settleflip.recover`, 이슈 #20794). 요청을
    받기 전에 돈다. 실패해도 콘솔은 뜬다."""
    import settleflip                                           # 함수 안 — `decisions` 를 거쳐 이 모듈로 돌아온다
    try:
        conn = tracker.connect()
        try:
            return settleflip.recover(conn)
        finally:
            conn.close()
    except Exception:                                           # noqa: BLE001
        traceback.print_exc()
        return None


def _relay_recover():
    """콘솔이 뜰 때 한 번 — 넘기는 도중 내려가 끝나지 않은 relay 행을 실패로 내리고 받아 둔 글을 산 세션에 넘긴다
    (`forcerelay.recover`, 이슈 #20300). `_temp_recover` 와 같이 요청을 받기 전에 돈다. 실패해도 콘솔은 뜬다."""
    try:
        conn = tracker.connect()
        try:
            return forcerelay.recover(conn)
        finally:
            conn.close()
    except Exception:                                           # noqa: BLE001
        traceback.print_exc()
        return None


def _search_indexer():
    """본문 색인기 데몬 스레드(이슈 #1382). 원천은 `indexer.sources` 가 고른다. 검색 경로는 색인을 짓지 않는다 — 짓는 쪽은 이 스레드와 `talk-index` 타이머의 1회 실행뿐이다."""
    return indexer.start_thread()


def _fresh_watcher():
    """화면 신선도 감시기 데몬 스레드(이슈 #20004 설계 2.3). 트래커 DB 의 커밋을 변경 번호로 바꿔 `/fresh` 긴 대기를 깨운다. 읽기만 한다."""
    changes.lost_from(pcmark.lost_pcs)      # 다른 PC 가 끊기거나 돌아오면 이슈 목록도 다시 받는다(이슈 #20676)
    return changes.start_thread(tracker.DB_PATH)


def _stage_log():
    """단계 바뀜 기록 일꾼 데몬 스레드(이슈 #20328). `issue_stage_log` 를 쓰는 곳은 이 스레드 하나다 — 이슈 목록 조각은 읽기만 한다."""
    return stagelog.start_thread()


def _live_watch():
    """「이 일 지켜보기」 데몬 스레드(이슈 #20791). 지켜보는 이슈가 없으면 표 한 줄만 읽고 쉰다."""
    return livewatch.start_thread()


def _glance_note():
    """한눈 알림 데몬 스레드(이슈 #20886). 켠 폰이 없으면 표 한 줄만 읽고 쉰다."""
    return glance.start_thread()


def _box_stat():
    """타워 수집기 데몬 스레드(이슈 #20109). 상태 표시줄이 읽을 CPU·메모리·온도·네트워크를 5초마다 메모리에 잰다."""
    return boxstat.start_thread()


def _issue_low():
    """낮춘 이슈 지키는 데몬 스레드(이슈 #20268) — 사람이 낮춘 이슈의 새 프로세스를 낮은 칸으로 옮기고, 닫힌 이슈의 낮춤을 푼다."""
    return issuelow.start_thread()


def _pc_sampler():
    """PC 표본 데몬 스레드(이슈 #20228 판 2). 30초마다 등록 PC 마다 pcagent stat 을 ssh 한 번으로 부른다."""
    pccheck.start_thread()                  # 저장한 PC 의 점검(이슈 #20730) — 닿는 PC 만 가끔 다시 본다
    return pcs.start_thread()


def _line_pump():
    """무거운 시험 줄의 펌프 스레드 `line-pump`(이슈 #20701). 붙어 기다릴 수 없는 쪽(머지 워커, 배치)의 자리를 대신해 차례를 묻고, 불리면 띄운다."""
    return linepump.start_thread()


def _mark_batch():
    """보낼 마크 묶음 스레드 `mark-batch`(이슈 #20442). 화면에 찍은 마크를 때가 되면 관제소 담당자에게 보낸다."""
    return markbatch.start_thread()


def _ask_draft():
    """줄 선 답 초안을 띄우는 스레드 `askdraft`(이슈 #20494 판 3 최종 리뷰 C1). 배치는 짧게 사는 프로세스라 거기서 띄우면 세션이 함께
    죽는다 — 줄 선 행을 집는 곳은 이 스레드 하나다."""
    import askdraft         # 늦은 import — `askcard.draft_run` 과 같은 까닭(askdraft 가 싣는 모듈이 거꾸로 실을 수 있다)
    return askdraft.start_thread()


def _team_marks():
    """팀 포털 마크 저절로 가져오기 스레드 `team-marks`(이슈 #20442). 담당자 콘솔에서만 가져오고, 닫힌 요청의 「처리함」 되적기는 어느 콘솔이든 돈다."""
    return teammarks.start_thread()


def _timerless():
    """systemd 사용자 인스턴스가 없는 자리의 주기 일 스레드(이슈 #20097). 있는 자리에서는 아무것도 안 띄운다(None)."""
    import timerless
    return timerless.start_thread()


def _gc_tune():
    """기동이 끝난 뒤 지금 있는 객체를 GC 대상 밖에 둔다(`gc.freeze()`, 이슈 #1382 계획 결정 이력 47·50).

    파이썬 3.14 증분 GC 의 young 회차가 5~8ms 씩 130초에 약 500번 멈추고, 색인기 스레드 부하 아래
    `/search/stream` text 기여자의 30ms 마감 꼬리(0.79~1.11%, 합격선 1%)가 대부분 그 멈춤과 겹쳤다
    (마감 조각 9/13). 데움 뒤 얼리면 5ms 넘는 멈춤이 110번으로 줄고 text 마감 0.63% 였다
    (`after/7-http-r3-gcfreeze.json`). 기동 때 만든 모듈·플러그인·캐시는 끝까지 살아 있으니 다시 훑을
    까닭이 없다. 실측 하네스(`tests/live/search_bench.py http`)도 이 함수를 그대로 부른다."""
    gc.collect()
    gc.freeze()
    indexer.GC_FREEZE = True        # 그 뒤 지어 내건 이름 색인도 얼린다(`indexer._gc_park`, #1409 결정 이력 52)
    return gc.get_freeze_count()


def _local_queue():
    """콘솔이 뜰 때 대기 일 고리 데몬 스레드를 띄운다(이슈 #1159)."""
    th = threading.Thread(target=_local_queue_loop, name="local-queue", daemon=True)
    th.start()
    return th


def _team_sync():
    """팀 사본 동기화 스레드 `team-sync`(이슈 #2294 판 C 3.7) — 합류하지 않았어도 띄운다(합류 뒤 재기동 없이 붙는다)."""
    return teamsync.start_thread()


def _relay_client(srv):
    """사외 길 나가는 연결 스레드 `relay-client`(이슈 #2294 판 F 작업 7) — 스위치가 꺼져 있으면 아무 데도 잇지 않는다.
    못 띄워도 콘솔은 뜬다."""
    try:
        return relay_client.start(srv, log=lambda msg: _log("RELAY", msg, False, 0))
    except Exception as e:  # noqa: BLE001
        print(f"[relay] 중계 스레드를 못 띄웠다({e.__class__.__name__}): {e} — 도메인으로 열기 없이 계속한다", file=sys.stderr, flush=True)
        return None


def _relay_reach():
    """물러서기 재기 스레드 `relay-reach`(이슈 #20219 판 3) — 도메인·사내 주소가 닿나 30초마다 재고 칸 `relay.reach` 에 쓴다.
    못 띄워도 콘솔은 뜬다(재기 값이 없으면 판정은 도메인 쪽이다)."""
    try:
        return relayreach.start_thread()
    except Exception as e:  # noqa: BLE001
        print(f"[relayreach] 재기 스레드를 못 띄웠다({e.__class__.__name__}): {e} — 물러서기 없이 계속한다", file=sys.stderr, flush=True)
        return None


def _known_issue_ids(ids):
    """이슈 번호 후보 중 **실존하는 것만**(이슈 #715).

    `gitlog` 는 git 전용 모듈이라 tracker 를 모른다 — 확인은 tracker 를 아는
    이쪽이 해서 함수째 넘긴다. 없는 이슈로 보내는 링크는 없느니만 못하고,
    커밋 제목은 이력이라 폐기된 번호가 그대로 남아 있다.

    쿼리는 화면 한 장에 한 번이다(`gitlog._known` 이 제목 전체를 모아 한 번만
    부른다). 조회 실패로 화면을 죽이지 않는다 — DB 가 없거나 잠겨도 커밋 뷰는
    떠야 하므로, 못 물어봤으면 **아무것도 링크하지 않는다**(fail-closed)."""
    ids = {int(i) for i in ids}
    if not ids:
        return set()
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001 — 링크 하나 때문에 커밋 뷰를 죽이지 않는다
        return set()
    try:
        return set(tracker.issue_meta_map(conn, ids))
    except Exception:  # noqa: BLE001
        return set()
    finally:
        conn.close()


# ── 응답 압축(이슈 #356) ────────────────────────────────────────────────
# 폰이 WireGuard 터널 너머라 **전송 바이트가 곧 체감**이다. 화면 한 장이
# 190~490KB 였고 그 대부분이 되풀이되는 텍스트다 — gzip 이 실측 -65% 를 낸다.
#
# 두 가지를 가른다:
#  - **무엇을** 미나: 이미 압축된 형식(woff2·png·zip·wav 류)을 다시 밀면 CPU 만
#    쓰고 되레 커진다. 그래서 형식 허용목록으로 본다(거부목록이면 새 형식이
#    조용히 잘못된 쪽으로 떨어진다).
#  - **언제** 미나: 1KB 미만은 MTU 한 장에 들어가 줄일 몫이 없다.
GZIP_MIN_BYTES = 1024
GZIP_LEVEL = 6

# 압축해서 이득인 Content-Type 앞머리. `text/*` 는 통째로, 나머지는 정확 이름.
GZIP_TYPES = ("text/", "application/json", "application/javascript",
              "application/xml", "application/x-ndjson", "image/svg+xml",
              "application/manifest+json")

# `text/` 안의 예외. **스트림은 길이를 미리 못 정한다** — 압축기가 블록을 채울
# 때까지 바이트를 물고 있어 `: ping` keepalive 가 도착하지 않고, 클라이언트는
# 죽은 연결과 구분하지 못한다. 지금 SSE 는 `_send_bytes` 를 안 타지만(직접
# 헤더를 낸다), `text/` 통짜 규칙이 그 갈래를 **기다리고 있으므로** 여기서 막는다.
GZIP_TYPE_DENY = ("text/event-stream",)


def accepts_gzip(value):
    """Accept-Encoding 헤더가 gzip 을 **실제로 받겠다**고 했는지.

    `gzip;q=0` 은 "보내지 마라"다 — 글자만 찾는 `'gzip' in value` 로 보면
    거절을 수락으로 읽는다. `*` 는 명시 항목이 없을 때만 대타로 쓴다."""
    if not value:
        return False
    gz = star = None
    for part in value.split(","):
        tok, _, params = part.strip().partition(";")
        tok = tok.strip().lower()
        if not tok:
            continue
        q = 1.0
        for prm in params.split(";"):
            prm = prm.strip()
            if prm[:2].lower() == "q=":
                try:
                    q = float(prm[2:])
                except ValueError:
                    q = 0.0
        if tok in ("gzip", "x-gzip"):
            gz = q if gz is None else max(gz, q)
        elif tok == "*":
            star = q if star is None else max(star, q)
    if gz is not None:
        return gz > 0
    return star is not None and star > 0


def _is_html(ctype, headers=()):
    """응답이 HTML 인가 — 형식을 안 주면 머리에서 읽는다(`Handler._send_bytes` 와 같은 차례)."""
    ct = ctype if ctype is not None else next((v for k, v in headers if k.lower() == "content-type"), "")
    return ct.lstrip().lower().startswith("text/html")


def gzip_type(ctype):
    """이 Content-Type 이 압축 대상인가(크기는 안 본다)."""
    if not ctype:
        return False
    base = ctype.split(";")[0].strip().lower()
    if base in GZIP_TYPE_DENY:
        return False
    return any(base == t or (t.endswith("/") and base.startswith(t))
               for t in GZIP_TYPES)


def should_gzip(ctype, size, accept):
    """이 응답을 gzip 으로 낼까 — 형식·크기·클라이언트 의사 **셋 다** yes 여야.

    판단을 `_send_bytes` 밖에 두는 이유: 셋 중 하나를 되돌리는 변이를 그물이
    직접 잴 수 있어야 한다(라우트를 지나며 재면 크기 조건은 손이 안 닿는다)."""
    return (gzip_type(ctype) and size >= GZIP_MIN_BYTES
            and accepts_gzip(accept))


_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


def byte_range(header, size):
    """`Range` 헤더 → 보낼 구간 `(start, end)`(끝 포함), 전체를 보내라는 `None`,
    또는 416 을 내라는 `"unsatisfiable"`.

    한 구간(`bytes=a-b`·`bytes=a-`·`bytes=-n`)만 받는다. 여러 구간·잘못된 꼴·뒤집힌 범위는
    헤더가 없던 것처럼 전체(200)로 답한다 — RFC 9110 §14.2 가 허용하는 응답이다. 쓰는 자리는
    문서 안 영상 하나다(#1544): 아이폰 Safari 는 206 을 못 받으면 mp4 를 재생하지 않는다."""
    m = _RANGE_RE.fullmatch((header or "").strip())
    if m is None or m.group(1) == m.group(2) == "":
        return None
    first, last = m.group(1), m.group(2)
    if first == "":
        n = int(last)
        return "unsatisfiable" if n == 0 or size == 0 else (max(size - n, 0), size - 1)
    start = int(first)
    end = size - 1 if last == "" else int(last)
    if last != "" and end < start:
        return None
    if start >= size:
        return "unsatisfiable"
    return (start, min(end, size - 1))


# 디스크에서 내는 정적 파일: 이름 → (Content-Type, Cache-Control).
# 여기 **없는 이름은 경로 조립조차 안 된다** — 목록이 방어선이다.
ASSET_STATIC = {
    # 폰트는 사실상 불변 — 재방문마다 450KB 재전송을 막는다.
    # 교체 시엔 URL 을 바꾼다(CSS 안 `?v=` — 캐시 무효화 겸용).
    "msr.woff2": ("font/woff2", "public, max-age=2592000, immutable"),
    # 대화 면 터미널 테마 글꼴(이슈 2295) — D2Coding 부분 글꼴. msr 처럼 CSS 안 `?v=`(md5 앞 10자)로 교체를 알린다.
    "d2coding.woff2": ("font/woff2", "public, max-age=2592000, immutable"),
    "d2coding-bold.woff2": ("font/woff2", "public, max-age=2592000, immutable"),
    # 대화 글꼴(이슈 #20662) — 받은 원본 그대로(OFL). `web/talk.css` 가 `?v=` 로 가리킨다
    "pretendard.woff2": ("font/woff2", "public, max-age=2592000, immutable"),
    "pretendard-bold.woff2": ("font/woff2", "public, max-age=2592000, immutable"),
    "plexkr.woff2": ("font/woff2", "public, max-age=2592000, immutable"),
    "plexkr-bold.woff2": ("font/woff2", "public, max-age=2592000, immutable"),
    # 설치형 앱 아이콘(이슈 #716) — manifest 가 **이름으로** 가리키는 자리다.
    # 폰트처럼 immutable 은 못 준다: 이름에 해시가 없어 교체가 곧 "같은 URL 의
    # 다른 본문"이고, 그러면 이미 깐 사람의 아이콘이 한 달간 옛것으로 굳는다.
    "console-icon.svg": ("image/svg+xml", "public, max-age=86400"),
    "console-icon-192.png": ("image/png", "public, max-age=86400"),
    "console-icon-512.png": ("image/png", "public, max-age=86400"),
    # 팀 모드 아이콘(이슈 #1263) — 모드와 무관하게 둘 다 서빙한다(목록이 모드로 갈리면
    # 배포 확인·복사 목록 그물도 모드마다 갈린다).
    "console-icon-team.svg": ("image/svg+xml", "public, max-age=86400"),
    "console-icon-team-192.png": ("image/png", "public, max-age=86400"),
    "console-icon-team-512.png": ("image/png", "public, max-age=86400"),
}

# 폰 알림 작은·큰 아이콘(이슈 #20072) — 서비스 워커가 고정 이름으로 가리킨다.
# 작은(badge-*-96, 흰 레이더 알파 — 이슈 #20139)·큰(notif-*-192, 색 원) 둘 다 assets/make-badges 가 굽는다.
NOTIF_ASSETS = (
    "badge-radar-96.png", "badge-radar-todo-96.png",
    *(f"notif-count-{n}-192.png" for n in (*range(1, 10), "9plus")),
    "notif-calm-192.png", "notif-unknown-192.png", "notif-todo-192.png", "notif-reply-192.png",
    *(f"notif-lane-{k}-192.png" for k in ("ask", "alert", "result", "log")),   # 갈래 넷(이슈 #20415 판 3)
)
ASSET_STATIC.update({n: ("image/png", "public, max-age=86400") for n in NOTIF_ASSETS})

def _asset_bytes(name):
    """배포 디렉터리 assets/ 의 정적 파일 바이트 — 허용 목록의 고정 이름만."""
    if name not in ASSET_STATIC:
        return None
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", name)
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


# 내용주소 자산의 캐시 수명. 이름에 해시가 박혀 **같은 URL 이 다른 본문을 낼 수
# 없으므로** 1년 immutable 이다(재검증조차 안 간다). 셸을 한 글자 고치면 URL 이
# 저절로 갈리니, 낡은 본문이 캐시에 갇히는 갈래가 없다.
ASSET_IMMUTABLE = "public, max-age=31536000, immutable"


def asset_response(name):
    """`/assets/<이름>` 한 건 → (bytes, Content-Type, ETag, Cache-Control).

    없으면 None. 두 출처를 같은 허용목록으로 본다: ① ui 가 셸에서 뽑아 만든
    내용주소 자산(shell.<해시>.css 등) ② 배포 디렉터리 assets/ 의 고정 파일."""
    got = ui.shell_asset(name)
    if got is not None:
        data, ctype, digest = got
        return data, ctype, f'"{digest}"', ASSET_IMMUTABLE
    if name in ASSET_STATIC:
        data = _asset_bytes(name)
        if data is None:
            return None
        ctype, cache = ASSET_STATIC[name]
        digest = hashlib.sha256(data).hexdigest()[:12]
        return data, ctype, f'"{digest}"', cache
    return None


def etag_match(header, etag):
    """`If-None-Match` 가 이 ETag 를 담고 있나 — 담고 있으면 304 다.

    `*` 는 "무엇이든 있으면"이다. `W/` 접두(weak)는 떼고 본다: 우리는 강한
    ETag 만 내지만 중간 캐시가 약하게 바꿔 되보낼 수 있고, 304 판정에는 weak
    비교로 충분하다(RFC 9110 13.1.2)."""
    if not header:
        return False
    for part in header.split(","):
        tag = part.strip()
        if tag == "*":
            return True
        if tag.startswith("W/"):
            tag = tag[2:]
        if tag == etag:
            return True
    return False


def _load_snapshot():
    """스냅샷 한 장. **어떤 실패도 None 이다**(이슈 #558).

    종전엔 `/infra` 한 곳만 불러서 좁은 except 로 충분했다. 이제 첫 화면도
    부르는데 그 호출은 인자 자리라 카드 안 격리 밖이다 — 권한·인코딩 오류가
    새면 화면 전체가 `조회 실패` 한 장이 된다. None 은 점검 칸이 `모름` 으로
    떨어지는 정직한 강등이라, 넓게 접는 쪽이 안전하다. 한글이 들어 있으므로
    인코딩은 제공자가 명시한다(로케일이 없는 발사 세션 환경이 실재한다).

    스냅숏은 현황 제공자(`PROVIDERS["infra"]`, home 플러그인)에게 묻는다 — 그 예외도 None 이다.
    제공자가 없으면 None 이다(핵심은 스냅숏 파일을 모른다)."""
    try:
        provider = plugin_registry.PROVIDERS.get("infra")
        return provider.snapshot() if provider is not None else None
    except Exception:  # noqa: BLE001 — 못 읽으면 '모름' 이지 화면 사망이 아니다
        return None


def parse_issue_path(path):
    """/issues/<id>[/<action>] → (id, action). 형식이 어긋나면 (None, '').

    문자열 슬라이싱으로 mid 를 뽑는 meetings 라우팅과 달리 여기는 정수라
    숫자만 받는다 — '../' 류가 id 자리에 오면 그대로 (None, '') 다.

    **실제 방어선은 `try/except ValueError` 다.** `isdecimal()` 은 앞단 거름망일
    뿐이라 그것만 되돌려도 테스트는 초록이고(2R 실측), try 를 지우면 빨개진다 —
    후임자가 "isdecimal 이 지키고 있다"고 읽고 try 를 걷어내지 않게 적어 둔다.
    막는 입력: `'²'.isdigit()` 은 True 인데 `int('²')` 는 ValueError 고 요청줄이
    latin-1 로 디코드되므로 바이트 0xB2 하나면 닿는다. 4300 자리 넘는 숫자도
    int() 상한에 걸린다. 둘 다 404 여야 할 입력이 500 이 되던 자리다.

    4 세그먼트는 원래 전부 거부였지만 `/session/kill` 만 예외로 둔다(Task 8) —
    action 을 `"session/kill"`로 합쳐 되돌리므로 동작 표(`ISSUE_FORM_ACTIONS`)가
    `/log`·`/session`(Task 4·7)과 같은 한 칸으로 받을 수 있다.
    `/session/send`(tmux send-keys)는 2026-08-14 bg 전환으로 사라졌다."""
    parts = path.strip("/").split("/")
    if len(parts) < 2 or parts[0] != "issues" or not parts[1].isdecimal():
        return None, ""
    try:
        iid = int(parts[1])
    except ValueError:
        return None, ""
    if len(parts) == 4 and parts[2] == "session" and parts[3] == "kill":
        return iid, "session/kill"
    # 대화 면 조각(이슈 #2245 설계 6.1·6.5, 판 3 기록 그림 `img`, 결정 카드 `deccard` — 이슈 #2403 판단 42, 내 글 목록 `mine` — 이슈 #20071,
    # 「/」 목록 `slash` — 이슈 #20099, 백그라운드 작업 상세 `task` — 이슈 #20124, 이 대화에서 찾기 `find` — 이슈 #20301) — `session/kill` 과 같은 4조각 예외. GET 갈래만 받고 동작 표에 칸이 없어 POST 는 404.
    if len(parts) == 4 and parts[2] == "talk" and parts[3] in ("flow", "state", "tool", "img", "deccard", "mine", "slash", "task",
                                                               "find"):
        return iid, f"talk/{parts[3]}"
    # 새 세션으로 넘어가기(이슈 #20300) 확인 칸 재료·이음매 인계문 — 같은 4조각 예외, GET 만(동작 표에 칸이 없어 POST 는 404).
    # 넘기기 POST(`/issues/<id>/relay-now`, 3조각)는 술어 라우트(`is_relay_now`)가 받는다.
    if len(parts) == 4 and parts[2] == "relay-now" and parts[3] in ("preview", "brief"):
        return iid, f"relay-now/{parts[3]}"
    action = parts[2] if len(parts) > 2 else ""
    if len(parts) > 3 or action not in ("", "state", "set", "delete", "log", "session",
                                        "report", "close", "followup",
                                        "handoff", "next", "date", "sched",
                                        "parent", "reinterpret", "pin",
                                        # 이슈 #20152 — 「내가 할 일」 옮기기·되돌리기(fetch 전용 JSON).
                                        "move",
                                        # 이슈 #20152 판 3 — 「내가 할 일」 매주 하는 일(답은 fmt=json 이면 JSON).
                                        "week",
                                        # 이슈 #2294 판 C — 사람 확인 팀으로 올리기(카드·bin/issue promote).
                                        "promote",
                                        # 이슈 #20080 — 세션이 올리는 올리기 결정(bin/issue-promote-ask).
                                        "promote-ask",
                                        # 이슈 #20611 — 세션이 올리는 승인 카드(bin/issue-ask --approve).
                                        "approve-ask",
                                        # 이슈 #20726 — 세션이 비밀값을 청한다(bin/issue-secret).
                                        "secret-ask",
                                        # 이슈 #20794 — 묻지 않고 정하기(bin/issue-ask --kind). 제 갈래(`/settle`)가 받는다.
                                        "settle",
                                        # 이슈 #20836 — 사람 말의 처리(bin/issue-said). 제 갈래(`/said`)가 받는다.
                                        "said",
                                        # 이슈 #20731 — 상자가 독립 확인을 청한다(제 라우트가 받는다).
                                        "proof-ask",
                                        # 이슈 #20791 — 이 일 지켜보기 켜기·끄기·되돌리기(POST)와 켜짐 줄(GET).
                                        "watch",
                                        # 이슈 #20494 판 2 — 팀원 요청 카드 조각(GET)과 그 폼(POST, 사람 화면만 — 명령·세션 머리는 403).
                                        "ask-card", "ask-turn",
                                        # 이슈 #20494 판 3 — 답 초안 세션 띄우기(POST, 사람 화면만 — 명령·세션 머리는 403).
                                        "ask-draft",
                                        # 이슈 #1556 — 요건 올리기·달기·떼기·고치기.
                                        "req",
                                        # "launch-cancel"(예약 발사 취소,
                                        # 이슈 #142)은 이슈 #354 에서 예약
                                        # 발사 기능 자체가 접히며 제거됐다.
                                        "merge-rollback", "file",
                                        # 이슈 #20806 — 둘레 화면과 그 JSON(GET 만, 동작 표에 칸이 없어 POST 는 404).
                                        "around", "around.json",
                                        # 이슈 #20839 — 본문의 한 절만 떼어 낸 조각(GET 만).
                                        "sec",
                                        # 이슈 #107 — 여기 없는 액션은 라우트
                                        # 표(POST_ROUTES 의 is_*_call)와 동작
                                        # 표(ISSUE_FORM_ACTIONS)가 아예 못
                                        # 받는다(허용목록이 첫 관문).
                                        "milestone", "scope", "merge-request",
                                        # 이슈 #1779 — 판 상태 바꾸기(bin/issue-pan).
                                        "pan",
                                        # 이슈 #1963 — 판 밖 위임 처분(bin/issue-dispose).
                                        # 동작 표 칸은 없다(라우트 표가 받는다) — GET 은 404.
                                        "dispose",
                                        # 이슈 #1963 판 3 — 이슈 조정자 자가 승인(bin/coord-approve).
                                        # dispose 와 같이 라우트 표만 받는다 — GET 은 404.
                                        "approve",
                                        # 이슈 #139 — 커밋 기록 CLI 경로.
                                        "commits",
                                        # 이슈 #457 — 세션이 정한 갈림길 기록.
                                        "decided",
                                        # 이슈 #580 — 결정 재개 표식 켜기·끄기.
                                        "wait-decision",
                                        "milestone-launch",
                                        # 이슈 #115 — 분할 실행(GET 확인 +
                                        # POST 실행 한 경로).
                                        "split",
                                        # 이슈 #192 — 선행 지정·해제.
                                        "dep",
                                        # 이슈 #200 — 처리 주체(owner) 확정·제안.
                                        "owner", "owner-hint",
                                        # 이슈 #378 — 도는 세션 붙이기·떼기.
                                        # "attach" 는 CLI 평문(is_attach_call),
                                        # "attach-form" 은 세션 카드의 폼이다
                                        # (동작 표 ISSUE_FORM_ACTIONS 가 받는다).
                                        "attach", "attach-form",
                                        # 이슈 #552 — 요약설명(POST 시작 ·
                                        # GET ?format=json 상태). 여기 없으면
                                        # 동작 표가 못 받는다.
                                        "summary",
                                        # 이슈 #703 — 목록 판정 칸(세 갈래
                                        # 확정).
                                        "verdict",
                                        # 이슈 #712 — 기한부 보관 지정·해제.
                                        # **허용목록이 첫 관문이다** — 여기
                                        # 없으면 동작 표(ISSUE_FORM_ACTIONS)를
                                        # 아무리 정확히 짜도 경로가 (None, "")
                                        # 로 떨어져 404 가 된다. 두 관문을 늘
                                        # 같이 손봐라(한쪽만 빠져도 404 다 —
                                        # 이슈 #737 전에는 필드 덮어쓰기였다).
                                        "archive", "unarchive",
                                        # 이슈 #769 — 세션 대화(보내기 POST 는
                                        # multipart 라우트 is_sessionchat_send,
                                        # 조각은 GET). 폼으로 오면 동작 표 옆
                                        # ISSUE_FORM_REFUSED 가 400 으로 막는다.
                                        "sessionchat",
                                        # 이슈 #1082 — 작업 흐름 상세 패널 조각
                                        # (GET 만. POST 는 동작 표에 칸이 없어
                                        # 404 다).
                                        "panel",
                                        # 이슈 #2344 판 2 — 만든 순 가벼운 판 조각
                                        # (GET 만, panel 과 같다).
                                        "peek",
                                        # 이슈 #20179 판 5 작업 3 — 정리 칸 고르는 판 조각(GET 만, peek 과 같다).
                                        "repopanel",
                                        # 이슈 #768 — 판 밖 발견 즉시 발사
                                        # (CLI 평문 is_spawn_call, bin/issue-new
                                        # 가 부른다). 동작 표 칸은 없다 — 라우트
                                        # 표가 본문 읽기 전에 받는다. GET 은
                                        # 모르는 동작이라 404 다.
                                        "spawn",
                                        # 이슈 #841 — 계획 원장 CLI 평문 경로
                                        # (is_ledger_call, bin/issue-ledger).
                                        # spawn 과 같다: 동작 표 칸이 없고 GET 은
                                        # 404 다.
                                        "ledger",
                                        # 이슈 #1975 — 받는 사람 점검 기록 CLI 평문 경로
                                        # (is_req_check_call, bin/req-check record).
                                        # ledger 와 같다: 동작 표 칸이 없고 GET 은 404 다.
                                        "req-check",
                                        # 이슈 #20111 — 조수 원장 CLI 평문 경로
                                        # (is_secretary_ledger_call, bin/secretary-ledger).
                                        # ledger 와 같다: 동작 표 칸이 없고 GET 은 404 다.
                                        "secretary-ledger",
                                        # 이슈 #1327 — 「봤음」(POST, 동작 표)과
                                        # 상세 머리 한 줄 조각(GET 만).
                                        "seen", "todoline",
                                        # 이슈 #1964 — 계보 카드 띄우기 자리 조각(GET 만.
                                        # POST 는 동작 표에 칸이 없어 404 다). 같은 판의
                                        # HANDOFF.md 읽기 화면(GET)은 위 "handoff" 칸을
                                        # 함께 쓴다 — 그 POST 는 CLI 라우트(is_handoff_call).
                                        "chainact",
                                        # 이슈 #20018 판 3 — 이슈 목록 시트가 받는 진단 조각(GET 만.
                                        # POST 는 동작 표에 칸이 없어 404 다).
                                        "diag",
                                        # 이슈 #20018 판 4 — 예약 창(GET 화면과 조각, POST 는 동작 표).
                                        "resv",
                                        # 이슈 #20147 — 다시 챙길 날 창(GET 화면과 조각, POST 는 동작 표).
                                        "recheck",
                                        # 이슈 #2294 판 5 결함 7 — 「팀으로 올리기」 카드 조각(GET 만.
                                        # POST 는 동작 표에 칸이 없어 404 다).
                                        "promotecard",
                                        # 이슈 #2245 — 대화 면 페이지(GET 만. POST 는
                                        # 동작 표에 칸이 없어 404 다). 조각 둘은 위 4조각 예외.
                                        "talk",
                                        # 이슈 #20259 — 누가 바랐나 옮기기(POST 만, 동작 표).
                                        "asker",
                                        # 이슈 #20268 — 이슈 낮추기·되돌리기(POST 만, 동작 표).
                                        "lower", "restore"):
        return None, ""
    return iid, action


def parse_report_path(path):
    """/issues/<id>/report/<rid>[/delete|/thumb] → (id, rid, sub). 어긋나면 (None, None, '').

    리포트 하위 경로만 따로 푸는 이유는 세그먼트가 넷·다섯이라 parse_issue_path
    의 계약(3 세그먼트 + session 예외)에 안 맞기 때문이다. 두 정수 모두 숫자만
    받고 int() 를 try 로 감싼다 — parse_issue_path 주석의 `'²'` 함정이 여기에도
    그대로 적용된다(isdecimal 은 앞단 거름망일 뿐)."""
    parts = path.strip("/").split("/")
    if (len(parts) not in (4, 5) or parts[0] != "issues" or parts[2] != "report"
            or not parts[1].isdecimal() or not parts[3].isdecimal()):
        return None, None, ""
    sub = parts[4] if len(parts) == 5 else ""
    if sub not in ("", "delete", "thumb"):
        return None, None, ""
    try:
        return int(parts[1]), int(parts[3]), sub
    except ValueError:
        return None, None, ""


def parse_report_asset_path(path):
    """/issues/<id>/report/<rid>/a/<경로…> → (id, rid, 경로). 어긋나면 (None, None, '').

    시안 묶음(이슈 #1216) 열람 경로다. `parse_report_path` 와 따로 두는 이유는 꼬리가
    가변 길이라서다 — 그쪽의 4·5 세그먼트 계약을 늘리면 삭제(`/delete`) 판정과 한 함수에
    섞인다. 경로 조각은 percent-decode 만 하고, 정규형·타입 판정은 `issue_report.read_asset`
    (`bundle_rel`)이 진다. 두 정수의 방어는 `parse_report_path` 와 같다('²' 함정)."""
    parts = path.strip("/").split("/", 5)
    if (len(parts) != 6 or parts[0] != "issues" or parts[2] != "report"
            or parts[4] != "a" or not parts[1].isdecimal() or not parts[3].isdecimal()
            or not parts[5]):
        return None, None, ""
    try:
        return int(parts[1]), int(parts[3]), urllib.parse.unquote(parts[5])
    except ValueError:
        return None, None, ""


# 시안 묶음 응답 헤더 — 미리보기(`codeview.PREVIEW_HEADERS`)를 그대로 쓴다. 묶음은 세션이
# 만든 임의 HTML·JS 라 그 주석의 사슬(sandbox 없이 같은 오리진에서 돌면 콘솔 토큰을 긁는다)이
# 똑같이 선다. **`allow-same-origin` 을 넣지 마라.** `nosniff` 는 표 밖 타입 추측을 막는다.
REPORT_ASSET_HEADERS = (("X-Content-Type-Options", "nosniff"),) + codeview.PREVIEW_HEADERS


# 보관된 리포트를 낼 때 붙이는 보안 헤더 — 정의와 그 까닭은 `issue_report` 에 있다(판 G: 브리핑
# 리포트를 내는 플러그인도 같은 상수를 써야 해서 핵심 모듈로 올렸다). 여기는 같은 이름의 별칭이다.
REPORT_CSP = issue_report.REPORT_CSP
REPORT_VIEW_HEADERS = issue_report.REPORT_VIEW_HEADERS

# 문서 산출(`/docs/…`)을 낼 때 붙이는 헤더. **REPORT_CSP 를 재사용하면 문서가 깨진다** —
# 문서 셸은 인라인 `<script>`(탭 전환)와 상대경로 이미지를 쓰고 REPORT_CSP 는 둘 다 막는다.
# 그래서 따로 두되, 같은 이유로 상수로 뺀다(리포트 CSP 가 do_GET 안에 인라인이던 시절
# `default-src *` 변이가 전 스위트를 초록으로 통과한 자리다 — 테스트가 문자열을 직접 잰다).
#
# 이 산출은 **콘솔과 동일 오리진**으로 나간다. 문서가 쓰는 것은 인라인 style·인라인
# script·상대경로 img, 그리고 **same-origin fetch 하나**(통합검색이 읽는
# `search-index.json`)다. 바닥을 `default-src 'none'` 으로 닫고 그 넷만 연다 —
# `frame-src` 는 폴백으로 닫힌 채라 iframe 은 계속 못 뜬다.
#
# **여기는 `sandbox` 를 뺀 자리다.** 통합검색(2026-09-05)이 들어오기 전에는
# `sandbox allow-scripts` 가 있었다. 뺀 이유는 sandbox 가 문서를 **opaque origin** 으로
# 떨어뜨려 `connect-src 'self'` 가 매칭되지 않고 색인 fetch 가 죽기 때문이다.
# **`connect-src` 만 더하는 우회는 실측 FAIL 이다**(조합 B) — 되돌리지 마라.
#
# **그래서 포기한 것을 적어 둔다.** sandbox 는 2차 리뷰가 재현한 사슬 하나를 막고 있었다
# — CSP 는 `window.open('/notifications')` 을 못 막고, 열린 콘솔 페이지엔 CSP 가
# 없어(`_send`) 거기서 DOM 으로 토큰 hidden 을 긁어 상태 변경 POST 까지 성공했다.
# sandbox 가 있으면 `window.open` 이 null 을 낸다. 지금 그 사슬은 **다시 열려 있고**,
# 남은 방벽은 「여기 실리는 HTML 이 `bin/docs-build` 산출과 관제소 `docs/` 폴더의
# `*.html`(관제소 문서 묶음, #860)뿐이고 남의 입력이 아니다」 하나다. 그 폴더는 커밋
# 여부를 안 가린다 — `bin/deploy-console` 이 메인 체크아웃의 작업 트리를 통째로 옮긴다.
# 옛 낡음 compare 헤더(#961 에서 그 라우트와 함께 걷었다)가 같은 근거로 sandbox 없이
# 돌던 형태로 수렴시켰다(2026-09-05 사용자 결정 — EdgeSquare
# `docs/superpowers/specs/2026-09-05-docs-search-design.md` §7.1 에 조합 4종 실측표).
# compare 와 달리 `frame-src` 는 안 연다 — 문서엔 iframe 이 0건이다.
#
# **트레이드오프를 되돌려야 하면 `sandbox allow-scripts allow-same-origin` 이 답이다**
# (같은 표의 조합 C — 검색도 돌고, `allow-popups` 가 없어 `window.open` 은 계속 막힌다).
# 치르는 값은 관제소 안에 CSP 형태가 두 벌로 갈리는 것뿐이다.
DOCS_CSP = ("default-src 'none'; style-src 'unsafe-inline'; "
            "script-src 'unsafe-inline'; img-src 'self' data: blob:; "
            "font-src 'self'; connect-src 'self'; media-src 'self'; "
            "form-action 'none'; base-uri 'none'")
DOCS_VIEW_HEADERS = (("X-Content-Type-Options", "nosniff"),
                     ("Content-Security-Policy", DOCS_CSP))


def report_view_ids(path):
    """GET 열람 대상 → (iid, rid). 열람이 아닌 리포트 경로(삭제 등)는 (None, None).

    삭제 경로로 GET 하면 본문이 나오면 안 된다 — 그 판정이 do_GET 안 한 줄로만
    있으면 아무도 못 잰다(리뷰 I1)."""
    iid, rid, sub = parse_report_path(path)
    if iid is None or sub:
        return None, None
    return iid, rid


def report_thumb_ids(path):
    """GET 리포트 대표 그림(`/issues/<id>/report/<rid>/thumb`, 이슈 #2245 판 3) → (iid, rid). 그 밖은 (None, None) —
    `report_view_ids` 와 서로의 경로를 받지 않는다."""
    iid, rid, sub = parse_report_path(path)
    if iid is None or sub != "thumb":
        return None, None
    return iid, rid


def parse_file_path(path):
    """/issues/<id>/file/<fid>[/delete|/img|/media|/note|/small] → (id, fid, sub). 어긋나면
    (None, None, ''). parse_report_path 의 미러 — 세그먼트 4~5 라 같은 이유로
    parse_issue_path 밖에서 푼다('²' 함정 포함)."""
    parts = path.strip("/").split("/")
    if (len(parts) not in (4, 5) or parts[0] != "issues" or parts[2] != "file"
            or not parts[1].isdecimal() or not parts[3].isdecimal()):
        return None, None, ""
    sub = parts[4] if len(parts) == 5 else ""
    if sub not in ("", "delete", "img", "media", "note", "small"):
        return None, None, ""
    try:
        return int(parts[1]), int(parts[3]), sub
    except ValueError:
        return None, None, ""


def parse_log_path(path):
    """/issues/<id>/log/<lid>/(edit|delete) → (id, lid, sub). 어긋나면
    (None, None, ''). parse_report_path 와 같은 꼴(다섯 세그먼트 전용 파서 —
    `'²'`·자리수 함정도 같은 방어). 로그 **추가**(`/issues/<id>/log`)는 세
    세그먼트라 여길 안 지나고 종전 분기가 받는다(이슈 #142 3항)."""
    parts = path.strip("/").split("/")
    if (len(parts) != 5 or parts[0] != "issues" or parts[2] != "log"
            or not parts[1].isdecimal() or not parts[3].isdecimal()):
        return None, None, ""
    if parts[4] not in ("edit", "delete"):
        return None, None, ""
    try:
        return int(parts[1]), int(parts[3]), parts[4]
    except ValueError:
        return None, None, ""


def parse_log_check_path(path):
    """/issues/<id>/log/check → id, 아니면 None(결정 글 미리 검사 — `bin/issue-ask`). 정확한 네 조각만 받는다. 이 길이 없는 옛 콘솔은
    `parse_log_path` 가 404 로 돌려준다 — 폼 칸으로 얹으면 옛 콘솔이 모르는 칸을 흘려 결정을 써 버린다."""
    parts = path.split("/")
    if len(parts) != 5 or parts[3:] != ["log", "check"]:
        return None
    return parse_issue_path(f"/issues/{parts[2]}")[0]


def parse_inbox_path(path):
    """/inbox/<id>[/<action>] → (id, action). 형식이 어긋나면 (None, '').

    parse_issue_path 와 같은 방어 — isdecimal() 은 앞단 거름망일 뿐이고
    실제 방어선은 try/except ValueError 다(그 함수의 docstring 이 적어 둔
    latin-1 바이트·int() 자릿수 상한 함정이 여기도 그대로 온다). 액션은
    인박스가 실제로 받는 것만 허용한다 — 이슈 쪽처럼 허용 목록이 길 이유가
    없다(이슈 #354 태스크 3 add·group + 태스크 4 launch + 이슈 #1444 delete + 이슈 #2182 promote)."""
    parts = path.strip("/").split("/")
    if len(parts) < 2 or parts[0] != "inbox" or not parts[1].isdecimal():
        return None, ""
    try:
        iid = int(parts[1])
    except ValueError:
        return None, ""
    action = parts[2] if len(parts) > 2 else ""
    if len(parts) > 3 or action not in ("", "add", "group", "launch", "delete", "promote"):
        return None, ""
    return iid, action


def file_view_ids(path):
    """GET 내려받기 대상 → (iid, fid). 삭제 경로 GET 은 (None, None) —
    report_view_ids 와 같은 계약(그 판정이 do_GET 한 줄로만 있으면 못 잰다)."""
    iid, fid, sub = parse_file_path(path)
    if iid is None or sub:
        return None, None
    return iid, fid


def file_img_ids(path):
    """GET 대화 썸네일 대상(`/issues/<id>/file/<fid>/img`, 이슈 #769 spec 7.1) → (iid, fid).
    그 밖은 (None, None) — file_view_ids 와 같은 꼴이고, 서로의 경로를 받지 않는다."""
    iid, fid, sub = parse_file_path(path)
    if iid is None or sub != "img":
        return None, None
    return iid, fid


def file_media_ids(path):
    """GET 첨부 음성·영상(`/issues/<id>/file/<fid>/media`, 이슈 #2245 판 3) → (iid, fid). 그 밖은 (None, None) —
    `file_img_ids` 와 같은 꼴이고, 서로의 경로를 받지 않는다."""
    iid, fid, sub = parse_file_path(path)
    if iid is None or sub != "media":
        return None, None
    return iid, fid


# 그림을 인라인으로 내는 응답의 헤더(첨부 썸네일 `/file/<f>/img`, 이슈 #2245 판 3 의 기록 그림·리포트 대표) — 문서로
# 해석되지 않게 막는다. 형식(Content-Type)은 늘 보낼 바이트의 `raster_type` 이다(`Handler._send_image`).
# `sandbox` 에 `allow-same-origin` 을 둔다(이슈 #20043) — 없으면 그림만 연 창이 서비스 워커와 방문 기록에 안 잡혀 알림에서 돌아올
# 길이 없다. 스크립트는 `default-src 'none'` 과 `allow-scripts` 없음으로 막힌 채다.
INLINE_IMAGE_HEADERS = (("X-Content-Type-Options", "nosniff"),
                        ("Content-Security-Policy", "default-src 'none'; sandbox allow-same-origin"),
                        ("Content-Disposition", "inline"),
                        ("Cache-Control", "private, max-age=86400"))
# 첨부 음성·영상(`/file/<f>/media`) — 구간 요청을 받는다(`Accept-Ranges` 는 `_send_media_file` 이 붙인다). CSP 는
# 덧대기 방어다 — 음성·영상으로 가린 바이트만 내고 `nosniff` 도 있지만, 직접 열었을 때 문서로 돌 길을 하나 더 막는다.
MEDIA_FILE_HEADERS = (("Cache-Control", "private, max-age=86400"),
                      ("X-Content-Type-Options", "nosniff"),
                      ("Content-Security-Policy", "default-src 'none'; sandbox allow-same-origin"),
                      ("Content-Disposition", "inline"))
# 음성 메시지 소리(이슈 #20346)는 지운 뒤 브라우저에 남으면 안 되어 캐시만 끈다
VOICE_FILE_HEADERS = (("Cache-Control", "no-store"),) + MEDIA_FILE_HEADERS[1:]
MEDIA_CHUNK = 64 * 1024      # 음성·영상 구간을 디스크에서 끊어 읽는 크기 — 파일 전체를 메모리에 올리지 않는다


def file_media(conn, iid, fid):
    """첨부 하나의 음성·영상 정보 `(경로, 크기, 형식)` — `/file/<f>/img` 과 같은 경계(`issue_file.read`):
    그 이슈 소속 첨부 행이 있을 때만. 형식은 앞 64바이트로 가린다(`talkmedia.media_type`) — 음성·영상이 아니거나
    파일이 없으면 None. 앞 64바이트 말고는 읽지 않는다."""
    if tracker.get_file(conn, iid, fid) is None:
        return None
    path = issue_file.path_for(iid, fid)
    issue_file_view.ensure_local(conn, iid, fid)      # 팀원이 올린 첨부는 처음 열 때 팀 서버에서 받는다(이슈 #20129)
    try:
        with open(path, "rb") as f:
            head = f.read(64)
            size = os.fstat(f.fileno()).st_size
    except (OSError, ValueError):
        return None
    ctype = talkmedia.media_type(head)
    return (path, size, ctype) if ctype else None


def parse_project_file_path(path):
    """/projects/<key>/file/<fid>[/delete|/note] → (key, fid, sub). 어긋나면
    (None, None, ''). parse_file_path 의 프로젝트 축 미러(이슈 #240 1항) —
    key 는 PROJECT_KEY_RE(ASCII)라 unquote 가 필요 없고, fid 는 '²' 함정 방어."""
    parts = path.strip("/").split("/")
    if (len(parts) not in (4, 5) or parts[0] != "projects"
            or parts[2] != "file" or not tracker.PROJECT_KEY_RE.fullmatch(parts[1])
            or not parts[3].isdecimal()):
        return None, None, ""
    sub = parts[4] if len(parts) == 5 else ""
    if sub not in ("", "delete", "note"):
        return None, None, ""
    try:
        return parts[1], int(parts[3]), sub
    except ValueError:
        return None, None, ""


def project_file_view_ids(path):
    """GET 내려받기 대상 → (key, fid). 삭제 경로 GET 은 (None, None)."""
    key, fid, sub = parse_project_file_path(path)
    if key is None or sub:
        return None, None
    return key, fid


def report_download_headers(iid, rid, want):
    """`?dl=1` 이면 첨부 다운로드 헤더, 아니면 빈 튜플(브라우저에서 그냥 열림).

    파일명은 **ASCII 고정형**(`issue<id>-report<rid>.html`)이다. 리포트 제목은
    한글이라 그대로 실으면 헤더에서 깨지고(RFC 6266 은 latin-1 만 허용),
    `filename*` 를 붙여도 받는 쪽 환경마다 결과가 갈린다. 이름으로 어느 이슈의
    몇 번째 리포트인지 알면 충분하고, 제목은 화면과 리포트 첫 줄에 있다.

    두 정수는 int() 로 강제한다 — 헤더에 들어가는 값이라 다른 문자가 섞이면
    응답 헤더 주입이 된다(path_for 와 같은 이유)."""
    if not want:
        return ()
    return (("Content-Disposition",
             f'attachment; filename="issue{int(iid)}-report{int(rid)}.html"'),)


NOT_ASKED = object()   # "물어보지 않았다" — "없다"와도 "실패했다"와도 다르다
RELAY_OFF = object()   # relay 대상을 설정하지 않은 자리(`WATCHDOG_RELAY_SSH` 빔, 이슈 #20089) — 경고가 아니다


def _track_summary(tracks, tracks_error):
    """relay 트랙 한 행(`ui.kv_row`) — 현황 점검 탭 「슬롯 · 서버」 판의 맨 아래(이슈 #20163). 누적 비용은 `/relay` 화면의 값이라
    여기서는 걷었다(시안 3회차 「점검 탭 — 블록마다 무엇을 걷었나」).

    relay 조회 실패가 **대시보드 전체를 막지 않는다.** 감시 점검 결과는 현황
    제공자의 로컬 스냅숏에서 오므로 타워 ssh 가 죽어도 여전히 유효하다 — 부분 실패를
    부분으로 그린다. 실패·안 씀·미조회·없음 갈래도 행이고 글은 그대로다."""
    name = "relay 트랙"
    if tracks_error is not None:
        return ui.kv_row(name, f"relay 상태를 물어보지 못했다 — {tracks_error} · 트랙이 없는 것과 다르다 — 도는 판이 있을 수 있다.",
                         ui.pill("bad", "조회 실패"), bad=True)
    if tracks is RELAY_OFF:
        return ui.kv_row(name, "relay 를 쓰지 않는 자리다 — 쓰려면 콘솔 환경 WATCHDOG_RELAY_SSH 에 relay 가 도는 호스트를 준다.",
                         ui.pill("idle", "안 씀"))
    if tracks is NOT_ASKED:
        # 호출자가 relay 를 아예 안 물어봤다. 이걸 "없다"로 그리면 **인자를 빠뜨린
        # 호출자가 경고가 아니라 거짓말을 받는다**(리뷰 I-5).
        return ui.kv_row(name, "이 화면은 relay 를 조회하지 않았다.", ui.pill("idle", "미조회"))
    if not tracks:
        return ui.kv_row(name, "등록된 트랙이 없다.", ui.pill("idle", "없음"))
    running = [t for t in tracks if t.get("running")]
    waiting = [t for t in tracks if t.get("pending")]
    if waiting:
        badge = ui.pill("warn", f"판단 대기 {len(waiting)}")
    elif running:
        badge = ui.pill("ok", f"도는 중 {len(running)}")
    else:
        badge = ui.pill("idle", "멈춤")
    names = ", ".join(str(t.get("name", "")) for t in (waiting or running or tracks))
    return ui.kv_row(name, f"트랙 {len(tracks)}({names})", badge)


def screen_tiles():
    """화면 바로가기 — `ui.NAV` × `ui.drawer_items()` 를 **그대로 순회**해 만든다
    (이슈 #240 E3-7, #142 4항). 별도 목록을 들지 않는 것이 계약이다: 2026-08-11
    전엔 타일과 하단 탭이 같은 목적지를 두 목록에 따로 나열해 순서가 갈릴 때마다
    손가락 기억이 어긋났다(ESQD-141). SUBNAV 가 사용 빈도순(ui.py 주석 실측)이므로
    여기도 저절로 빈도순이다 — 순서 일치는 test_issue240_ux_alpha 가 잰다.

    **`SUBNAV` 가 아니라 `drawer_items()` 를 도는 이유**(이슈 #412 M4 재리뷰
    Important 5): `DRAWER_EXTRA` 화면(당시 `/dev`, #748 에서 걷음)이 레일·등재표엔 서는데 여기만
    빠져 모집단이 셋으로 갈렸다 — 이 함수가 스스로 못 박은 계약이 그 자리에서
    깨진 꼴이다. 이제 셋 다 `drawer_items()` 하나를 돈다(= `ui.GROUP` 전부).

    접힌 메뉴(#1647)는 같은 모집단을 첫 줄로 접는다 — 첫 줄이 내 메뉴이고 그 뒤는 지금 묶음 머리 그대로다
    (`ui.fold_layout`)."""
    return ('<div class="card"><div class="card-head">'
            '<span class="card-title">화면</span></div>'
            f'{_screen_rows()}</div>')


def _screen_rows():
    """`screen_tiles` 의 몸통(묶음 머리 + 칩 줄) — 카드 틀 없이. 현황의 접힌 「모든 화면」(이슈 #2350)도 이것을 싼다."""
    if ui.folded():
        return _folded_screen_rows()
    groups = []
    for gpath, glabel, gic in ui.NAV:
        label = ui.nav_label(gpath, glabel)          # 팀이 건 묶음 이름(이슈 #20622)
        items = ui.drawer_items(gpath, glabel, gic) or ((gpath, ui.screen_name(gpath, label), gic),)
        chips = "".join(f'<a class="chip" href="{ui.addr(ui.esc(p))}">{ui.esc(lb)}</a>'
                        for p, lb, _ic in items)
        groups.append(f'<div class="meta">{ui.icon(gic)} {ui.esc(label)}</div>'
                      f'<div class="chips">{chips}</div>')
    return "".join(groups)


def _folded_screen_rows():
    first, loose, groups = ui.fold_layout()

    def chips(items):
        return "".join(f'<a class="chip" href="{ui.addr(ui.esc(p))}">{ui.esc(lb)}</a>'
                       for p, lb, _ic in items)
    rows = [f'<div class="chips">{chips(part)}</div>' for part in (first, loose) if part]
    rows += [f'<div class="meta">{ui.icon(gic)} {ui.esc(glabel)}</div><div class="chips">{chips(items)}</div>'
             for _g, glabel, gic, items in groups]
    return "".join(rows)


def _fold(key, title, tail, inner, badge=""):
    """현황의 접힌 카드 한 장(이슈 #2350) — 머리 한 줄이 `<summary>` 이고 누르면 몸통이 편다. 꺾쇠는 셸의 접이 카드
    (`details.card>summary::after`, shell.css 「접이 표식」)가 그린다 — 따로 달면 두 개가 선다(12-04 사본 390 실측).

    현황은 30초마다 새로 고쳐서 다시 그리면 편 것이 접힌다. 편 채로 두려고 `INFRA_FOLD_JS` 가 편 키를
    sessionStorage 에 적고 다시 그린 뒤 되편다 — `scroll_keep.js` 의 `data-keep` 은 폼 제출 때만 적어 여기엔 안 듣는다."""
    return (f'<details class="card infra-fold" data-infra-fold="{key}"><summary class="card-head">'
            f'<span class="card-title">{ui.esc(title)}</span><span class="ctail">{ui.esc(tail)}</span>'
            f'{badge}</summary>{inner}</details>')


def all_screens_fold():
    """현황 맨 아래 접힌 한 줄 「모든 화면」(이슈 #2350, #2280 판단 14) — 메뉴 탭·사이드바와 같은 목록(`_screen_rows`).
    맨 위에 펼쳐 두면 폰 첫 화면을 거의 다 차지했다(12-04 390 캡처)."""
    inner = _screen_rows()
    n = inner.count('class="chip"')
    return _fold("screens", "모든 화면", f"{n}개", inner)


INFRA_FOLD_JS = """(function(){
  var K='wd:infra-fold';
  var open=[];try{open=JSON.parse(sessionStorage.getItem(K)||'[]')}catch(_){}
  document.querySelectorAll('details[data-infra-fold]').forEach(function(d){
    if(open.indexOf(d.dataset.infraFold)>=0)d.open=true;
    d.addEventListener('toggle',function(){
      var keys=Array.prototype.map.call(document.querySelectorAll('details[data-infra-fold][open]'),
        function(x){return x.dataset.infraFold});
      try{sessionStorage.setItem(K,JSON.stringify(keys))}catch(_){}
    });
  });
})();"""

DISK_WARN_PCT = statusbar.warn_at("disk")       # 이 수를 넘으면 주의 — 정본은 상태 표시줄의 문턱 표(`statusbar.LIMITS`)
DISK_TOP_N = 5


def _home_path(p):
    home = os.path.expanduser("~")
    return "~" + p[len(home):] if p == home or p.startswith(home + "/") else p


# 이 머신에 붙은 디스크 — 정본은 `retention.disk_mounts`(상태 표시줄도 같은 목록을 그린다, 이슈 #20163)
disk_mounts = retention.disk_mounts


def render_disk(rounds=None):
    """현황 점검 탭 「디스크 — 어디가 찼나」 판(이슈 #2350, 사용자 답 2350.2 → #20163 시안 3회차) — 머리 줄에 디스크마다
    사용률·남은 자리, 아래 두 칸 표(경로 · 크기)에 큰 자리 다섯.

    사용률은 화면을 열 때 `statvfs` 로 바로 읽는다(`retention.df_rows`). 사용률 막대는 성능 탭 디스크 판 몫이라 여기는 한 줄이고,
    문턱(`DISK_WARN_PCT`)을 넘은 디스크만 주의 표지를 단다. 자리별 크기는 **재지 않고** #2325 「보관 자리 크기 재기」 배치 잡의
    마지막 측정을 읽는다 — `du` 는 수 분 걸리고 디스크를 읽어 30초 갱신 화면에서 돌릴 수 없다. 「대장」은 다섯 중 넷이 같은
    값이라 판단을 바꾸지 않아 걷고 「대장 밖」만 표지로 남긴다. 주간 증가는 크기 칸 풍선(`title`)으로 옮겼다(값은 버리지 않는다).
    잴 디스크는 이 머신에 붙은 디스크(`disk_mounts`)와 마지막 측정이 걸친 파일 시스템, 홈과 `/` 다(같은 파일 시스템은
    `df_rows` 가 한 행으로 접는다)."""
    if rounds is None:
        rounds = retention.recent_rounds(retention.WEEK_SEC + retention.DAY)
    last, top = retention.top_places(rounds, DISK_TOP_N)
    paths = [r["path"] for r in (last or {}).get("df") or () if isinstance(r, dict) and isinstance(r.get("path"), str)]
    disks = retention.df_rows(disk_mounts() + paths + [os.path.expanduser("~"), "/"])
    mounts = []
    for d in disks:
        txt = ui.esc(f'{d["path"]} {retention.disk_text(d)}')
        if d["pct"] > DISK_WARN_PCT:
            mounts.append(f'<span class="dk hot" title="{DISK_WARN_PCT}% 넘음 — 주의">{ui.icon("warning")}{txt}</span>')
        else:
            mounts.append(f'<span class="dk">{txt}</span>')
    rows = []
    for it in top:
        g = it.get("growth")
        grow = "" if g is None else f' title="주간 {"+" if g >= 0 else ""}{ui.esc(retention.fmt_bytes(g))}"'
        tag = ' <span class="tag">대장 밖</span>' if it["key"] is None else ""
        if "members" in it:
            # 항목 자리는 부모 폴더 전체가 아니다 — 자리 이름에 「<부모> 안 n개」를 붙여 부모가 그 크기로 읽히지 않게 한다.
            name = f'{ui.esc(it["label"])} <span class="tag">{ui.esc(retention.members_where(_home_path(it["path"]), it["members"]))}</span>'
        else:
            name = ui.esc(_home_path(it["path"]))
        rows.append(f'<tr><td>{name}{tag}</td>'
                    f'<td class="n"{grow}>{ui.esc(retention.fmt_bytes(it["bytes"]))}</td></tr>')
    if last is None:
        table = '<p class="meta">어디가 찼는지는 아직 측정 전 — 「보관 자리 크기 재기」가 매일 05:10 에 잰다</p>'
    else:
        table = f'<table class="kt"><tbody>{"".join(rows)}</tbody></table>' if rows else ""
    when = ""
    if last is not None:
        try:
            when = time.strftime("%m-%d %H:%M", time.localtime(float(last["ts"]))) + " 측정 · "
        except (TypeError, ValueError, OverflowError, OSError):
            when = ""
    more = (f'<a class="disk-more" href="{ui.addr(retention_page.PATH)}">{ui.esc(when)}보관 현황에서 모두 보기</a>')
    return (f'<section class="card disk-sec" id="infra-disk"><div class="card-head">'
            f'<span class="card-title">디스크 — 어디가 찼나</span><span class="dks">{" · ".join(mounts)}</span></div>'
            f'{table}{more}</section>')


def _infra_page(left, right, *, bad=None, sub="30초 갱신", pc_bad=None, warn=""):
    """현황 점검 탭 한 장(이슈 #2350 → #20163) — 탭 줄, 두 열(왼쪽 점검 · 디스크, 오른쪽 워크스페이스 · 기계 · 「슬롯 · 서버」),
    맨 아래 접힌 「모든 화면」. 두 열은 창 1100px 이상에서 나란히 서고(`web/infra.css` `.ichk`) 그 밑은 왼쪽 다음 오른쪽으로 쌓인다.
    `bad` 는 실패한 점검 수(모르면 None) — 탭 줄 점검 칸의 수다. 시각은 탭 줄 오른쪽(`sub`)이라 쪽 머리 부제는 비운다.
    `warn` 은 성능 칸의 표지(`perf_view.warn`), `pc_bad` 는 PC 칸 표지의 수(`pc_view.trouble`, 모르면 None)다."""
    body = (f"<style>{ui.INFRA_CSS}</style>" + perf_view.tabs("check", bad=bad, warn=warn, sub=sub, pc_bad=pc_bad)
            + f'<div class="ichk"><div class="ichk-l">{"".join(left)}</div><div class="ichk-r">{"".join(right)}</div></div>'
            + all_screens_fold() + f"<script>{INFRA_FOLD_JS}</script>")
    return ui.page(INFRA_TITLE, body, active="/infra", refresh=30)


# 현황 화면의 머리 제목(#760 G6-13) — 서브탭·레일이 켜는 이름(`ui.SUBNAV` 의
# `/infra` 칸)과 같아야 한다. 브랜드(「관제소」)를 머리에 두면 서브탭이 없는 폰에서
# 지금 어느 화면인지를 제목이 말하지 않는다. 탭 이름은 `ui.page` 가 「관제소 · 현황」
# 으로 브랜드를 붙인다.
INFRA_TITLE = "현황"


def _pc_board():
    """현황 탭 줄의 성능·PC 칸 표지가 읽는 보드 — 등록부를 못 읽으면 None 으로 접어 성능·점검 탭을 안 죽인다(이슈 #20228)."""
    try:
        return pcs.current_board()
    except Exception:  # noqa: BLE001 — 표지 하나 때문에 화면을 버리지 않는다
        return None


def _infra_bad(snap):
    """실패한 점검 수 — 스냅숏이 없거나 점검이 없으면 None(모름). 점검 탭과 성능 탭의 탭 줄 표지가 같은 수를 읽는다(이슈 #20163)."""
    if not isinstance(snap, dict) or not snap.get("checks"):
        return None
    return sum(1 for c in snap["checks"] if not isinstance(c, dict) or not c.get("ok"))


def ok_short(detail):
    """정상 점검 글을 「정상 n」 행에 이어 붙일 짧은 꼴로 — 「정상」 낱말을 걷고 뒤 설명은 괄호로(시각 값은 남긴다).
    `"백업 정상 — 최신 스냅샷 11시간 전"` → `"백업(최신 스냅샷 11시간 전)"`, `"TLS 인증서 정상(만료까지 744일)"` →
    `"TLS 인증서(만료까지 744일)"`, `"디스크 정상"` → `"디스크"`. 「정상」이 없으면 그대로다(`"디스크 여유"`)."""
    head, sep, rest = str(detail).partition(" 정상")
    if not sep:
        return str(detail)
    rest = rest.strip().lstrip("—-–:·").strip()
    if not rest:
        return head
    return head + (rest if rest.startswith("(") and rest.endswith(")") else f"({rest})")


def render_dashboard(snap, tracks=NOT_ASKED, tracks_error=None, host="", pc_bad=None, warn=""):
    """현황 점검 탭 `/infra/check`(결정 947.24, 순서는 이슈 #2350, 두 열은 #20163 — 성능 탭이 `/infra` 를 가져갔다). 탭 줄 →
    왼쪽 열 점검 · 디스크 → 오른쪽 열 워크스페이스(`infra.hub` 조각) · 기계(`infra.body` 조각 — 제공자 쪽 플러그인의 판, `snap`·
    `host` 를 받는다) · 「슬롯 · 서버」 판(`infra.row` 조각의 `ui.kv_row` 행 — edgesquare 의 최신 develop 슬롯·팀 콘솔, `host` 를
    받는다 — 과 relay 행) → 접힌 「모든 화면」.

    점검 판은 현황 제공자(`PROVIDERS["infra"]`)가 있을 때만 서고 늘 펼친 판 하나다 — 실패는 행마다, 정상은 「정상 n」 한
    행으로 모은다(시안 3회차: 정상 여섯 행이 실패 한 행을 묻었다). 모두 정상이면 그 한 행이 판의 전부라 옛 「모두 정상이면
    접힌 한 줄」과 같은 코드다. 제공자가 없으면 점검과 기계 없이 낸다 — 아무도 쓰지 않을 스냅숏을 기다리라는 경고는 없다."""
    hub = plugin_registry.render_fragments("infra.hub")
    slots = (f'<section class="card" id="slots"><div class="card-head"><span class="card-title">슬롯 · 서버</span></div>'
             + plugin_registry.render_fragments("infra.row", host=host) + _track_summary(tracks, tracks_error) + "</section>")
    if plugin_registry.PROVIDERS.get("infra") is None:
        return _infra_page([render_disk()], [hub, slots], pc_bad=pc_bad, warn=warn)
    if not snap or not snap.get("checks"):
        # relay 쪽 실패를 함께 낸다 — 둘이 겹칠 때 뒤쪽이 통째로 안 보이면
        # "감시도 relay 도 죽었다"를 "감시만 아직 안 돌았다"로 읽게 된다.
        return _infra_page([ui.alert("snapshot 없음", "감시 tick 최초 실행 대기"), render_disk()], [hub, slots], pc_bad=pc_bad,
                           warn=warn)
    rows, fine = [], []
    for c in snap["checks"]:
        c = c if isinstance(c, dict) else {}
        if c.get("ok"):
            fine.append(ok_short(c.get("detail") or c.get("name") or ""))
        else:
            rows.append(ui.kv_row(c.get("name", ""), c.get("detail", ""), ui.pill("bad", "실패"), bad=True))
    if fine:
        rows.append(ui.kv_row(f"정상 {len(fine)}", " · ".join(fine), ui.pill("ok", "정상", ic="check")))
    # 시각을 못 읽으면 나이도 모른다 — 모름은 낡음으로 친다(옛 오늘 화면
    # 점검 띠가 쓰던 판정이다). `json.load` 는 `Infinity`·`1e400` 을
    # inf 로 읽어 `localtime`·`int` 가 OverflowError 를 내고, 안 접으면 화면 전체가
    # 실패한다(#568). 시계 역행(미래 ts)도 싱싱한 초록으로 세우지 않는다.
    try:
        at = float(snap.get("ts"))
        ts = time.strftime("%H:%M:%S", time.localtime(at))
        age = int(time.time() - at)
    except (TypeError, ValueError, OverflowError, OSError):
        ts, age = "시각 모름", None
    if age is not None and age < 0:
        age = None
    bad = _infra_bad(snap)
    head = ui.pill("bad", f"{bad}건 실패", ic="report_problem") if bad else ui.pill("ok", "모두 정상", ic="check")
    # 신선도. watch.timer 가 죽어도 자동 새로 고침이 낡은 내용을 계속 다시 내주므로
    # 화면은 **살아 있는 전면 초록**으로 읽힌다 — 시각을 찍는 것만으로는 부족하다.
    # 빨간 상자가 아니라 한 줄 칩이다(이슈 #2320) — 주황 칩도 초록 위에서 「그 시점 값」을 말한다.
    stale = ""
    if age is None or age > STALE_AFTER_SEC:
        stale = ui.stale_chip(f"점검 {age // 60}분 전 값 · 갱신 안 됨" if age is not None
                              else "점검 수집 시각 모름 · 갱신 안 됨",
                              (f"마지막 수집 {age // 60}분 전" if age is not None
                               else "마지막 수집 시각을 알 수 없다")
                              + f" (주기 {WATCH_PERIOD_SEC // 60}분)",
                              "아래 초록은 그 시점의 값이지 지금 상태가 아니다.")
    checks = (f'<section class="card" id="checks"><div class="card-head">'
              f'<span class="card-title">점검</span>{head}</div>{"".join(rows)}</section>')
    return _infra_page([stale, checks, render_disk()],
                       [hub, plugin_registry.render_fragments("infra.body", snap=snap, host=host), slots],
                       bad=bad, sub=f"30초 갱신 · {ts} 값", pc_bad=pc_bad, warn=warn)


def parse_tmux_ls(raw):
    """`claude_run.parse_tmux_ls` 재수출 — argv 와 파서를 한 자리에 모으면서도
    이 이름을 쓰던 호출부·그물을 그대로 둔다.

    subexec-* 만 거르던 필터는 2026-08-10 폐지 — /sessions 가 ttyd url-arg 로 임의
    세션을 열게 되면서(agmon terminal 대체) 방금 만든 세션이 목록에 안 보이면
    '실패했나' 싶어진다. 관제소 발사 세션 구분은 렌더에서 그룹으로 한다."""
    return claude_run.parse_tmux_ls(raw)


def sessions_cmd():
    # argv 는 claude_run 이 짓는다(발사·조회·종료 argv 의 SOT 를 한 곳에 둔다).
    # 계약은 그대로다 — 세션을 띄우는 곳과 **같은 머신**을 봐야 하고, 포맷의
    # `|` 는 원격 셸이 파이프로 해석하지 않도록 인용돼 있어야 한다.
    return claude_run.tmux_ls_argv()


# --- 백그라운드 에이전트(`claude agents`) 조회 -------------------------------
# 화면 두 곳(/issues 목록·이슈 상세)이 매 렌더마다 필요로 하는데 ssh 왕복이
# 0.5초다(실측). /issues 는 지금 1.3ms 에 뜨는 화면이라 그대로 매달면 400배가
# 느려진다 — 그래서 짧은 TTL 로 프로세스 안에 캐운다. 파일 캐시(cache.py)를
# 안 쓰는 이유: 이 값은 초 단위로 변하고 프로세스 밖에서 공유할 이유가 없다.
_AGENTS_TTL = 8.0
# `gen` 은 무효화 세대 카운터다 — cache.py 의 `_GEN` 과 같은 장치이고, 같은
# 사고를 막는다: 조회는 락 **밖**에서 도는데(ssh 0.5초), 그 사이에 들어온
# invalidate 를 무시하고 결과를 쓰면 **무효화가 되메움에 덮인다**. 그러면
# 발사 직후 상세 화면이 발사 *전* 스냅샷을 보고 방금 띄운 세션에 '종료됨'을
# 붙인다(리뷰 I1, 재현됨). 저장은 시작 시점 세대가 그대로일 때만 한다.
# `err` 에는 예외 객체가 아니라 **사유 글**만 둔다(이슈 #20712) — 같은 객체를 다시 던지면 traceback 이 이어 붙어
# 요청 프레임과 본문이 함께 남고, 조회가 계속 실패하는 동안 요청마다 메모리가 늘었다.
_agents_cache = {"at": 0.0, "rows": None, "gen": 0, "err": None,
                 "err_at": 0.0}
# 실패를 기억하는 창 — 한 페이지 로드 안의 형제 조회만 덮을 만큼 짧게.
_AGENTS_ERR_TTL = 2.0
_agents_lock = threading.Lock()
# 조회 직렬화 전용 — 캐시 읽기/쓰기 락(_agents_lock)과 **다른 자물쇠**다.
# 하나로 합치면 0.5초 ssh 동안 캐시 읽기까지 막혀 다른 화면이 통째로 선다.
_agents_fetch_lock = threading.Lock()


def live_agents(force=False):
    """{bg id: 행} — 살아 있는 세션. 조회 실패는 **예외로 올린다**(dispatch.agents
    계약) — 호출부가 None 으로 접어 '표식 없음'을 만들지, 여기서 빈 dict 로
    접으면 살아 있는 세션이 '종료됨'으로 뒤집힌다.

    TTL 안이면 캐시를 준다. 발사·종료 직후처럼 **방금 바꾼 것을 보여 줘야 하는
    자리**는 force=True 로 캐시를 건너뛴다 — 8초 낡은 목록이 '안 떴다'로 읽히면
    사람이 한 번 더 발사한다."""
    now = time.time()
    with _agents_lock:
        if (not force and _agents_cache["rows"] is not None
                and now - _agents_cache["at"] < _AGENTS_TTL):
            return _agents_cache["rows"]
    # **미스는 하나로 합친다**(이슈 #558). 한 화면의 fragment 여럿이
    # 같은 값을 찾게 되면서(그때는 옛 오늘 화면의 관제·신호 띠·나를 기다리는 것 셋이었다), 차가운 방문마다 ssh 가
    # 세 번 동시에 날았다 — 값은 같은데 0.5초짜리 왕복만 세 배다. 먼저 든
    # 하나가 묻고 나머지는 그 결과를 받는다. 조회 자체는 여전히 락 **밖**이라
    # (`_agents_fetch_lock` 은 조회 직렬화 전용) 화면 렌더를 막지 않는다.
    with _agents_fetch_lock:
        with _agents_lock:
            now = time.time()
            if (not force and _agents_cache["rows"] is not None
                    and now - _agents_cache["at"] < _AGENTS_TTL):
                return _agents_cache["rows"]
            # **실패도 짧게 기억한다**(리뷰 I6). 안 하면 줄 선 스레드가 같은
            # 조회를 처음부터 다시 해서, `dispatch.agents` 의 timeout=15 가
            # 화면 수만큼 곱해진다(fragment 셋이면 마지막 카드가 45초). 타워
            # 하드 락업이 이력에 네 번 있으니 가정이 아니다. 2초면 한 페이지
            # 로드 안의 형제 조회만 덮고, 사람이 새로고침하면 다시 묻는다.
            err = _agents_cache.get("err")
            if err is not None:
                if (not force
                        and now - _agents_cache.get("err_at", 0)
                        < _AGENTS_ERR_TTL):
                    raise RuntimeError(err)      # 던질 때마다 새 예외다(이슈 #20712)
                _agents_cache["err"] = None      # 창이 지났다 — 다시 묻는다
            gen0 = _agents_cache["gen"]
        try:
            rows = {a["id"]: a for a in dispatch.agents()}
        except Exception as e:
            with _agents_lock:
                if _agents_cache["gen"] == gen0:
                    _agents_cache["err"] = str(e) or e.__class__.__name__
                    _agents_cache["err_at"] = time.time()
            raise
        with _agents_lock:
            if _agents_cache["gen"] == gen0:  # 그 사이 무효화가 없었을 때만
                _agents_cache["at"] = time.time()
                _agents_cache["rows"] = rows
                _agents_cache["err"] = None
    return rows


def peek_agents(max_age=None):
    """캐시에 든 것만 준다 — **묻지 않는다**(ssh 0.5초). 화면 골격이
    세션 상태를 즉시 그리려고 쓰는 길이고(지금은 이슈 상세 패널 갈래), 비면 그 칸은
    fragment 가 채운다.

    `(행, 나이초)` 를 돌려준다 — **나이를 함께 내는 것이 계약이다**(4차 리뷰).
    120초 지평을 쓰기로 했으면 100초 된 수를 지금 수처럼 그리면 안 되고, 화면이
    그 나이를 말할 수 있어야 한다(`_tile_checks` 가 스냅샷 나이를 tip 에 다는
    것과 같은 계약).

    `max_age` 는 **표시용 지평**이다(3차 리뷰 C1). 기본 8초는 *행동*(발사·
    종료 직후 목록)에 필요한 신선도지 *표시*에 필요한 값이 아니다. 재조회
    라운드는 응답 +4·12·28초에 도는데 8초로 자르면 2라운드부터 캐시가 비고,
    조회는 성공했는데 화면이 "못 물어봄"이라고 말한다 — 경합이 아니라 산수다.
    같은 띠가 점검 칸에선 600초 된 스냅샷을 "모두 정상"으로 그리므로, 세션만
    8초에서 *다른 낱말*로 떨어뜨리는 건 일관성도 없다."""
    limit = _AGENTS_TTL if max_age is None else max_age
    with _agents_lock:
        age = time.time() - _agents_cache["at"]
        # 시계 역행은 낡은 것으로 친다 — `cache.load` 와 같은 계약이다.
        # 신선하다고 믿으면 시계가 돌아올 때까지 옛 값을 계속 낸다.
        if _agents_cache["rows"] is not None and 0 <= age < limit:
            return _agents_cache["rows"], int(age)
    return None, None


# 흐름 상세 패널(`/issues/<id>/panel`)이 살아 있는 목록 캐시를 받아 주는 나이(이슈 #1181 리뷰) — 표시용 지평이다
# (`peek_agents` docstring). 패널은 작성칸 기본 탭과 마킹 갈래(`data-live`)만 이 값으로 정하고, 보내기·마킹 보내기는
# 서버가 다시 묻는다. 세션 대화 조각이 캐시를 데워 두므로(5초 폴링, 기다림 요청은 8초마다 요청 밖 갱신) 보통은 ssh 없이 그린다.
# 세션 대화 기다림 요청(이슈 #2112 R23)도 이 나이로 읽는다 — 한 번 받은 행은 갱신이 늦거나 실패해도 60초까지 쓴다.
PANEL_AGENTS_AGE = 60


def invalidate_agents():
    """다음 조회가 실제로 물어보게 한다(종료·발사 직후). 이미 날아간 조회가
    낡은 값으로 되메우지 못하도록 세대를 올린다."""
    with _agents_lock:
        _agents_cache["rows"] = None
        _agents_cache["err"] = None      # 실패 기억도 함께 버린다(이슈 #558)
        _agents_cache["gen"] += 1


def _agents_or_none():
    """화면용 — (행 dict 또는 None, 실패 사유). 카드 하나가 화면 전체를 막지
    않게 하는, 이 파일의 기존 판단(relay·세션 조회)과 같은 접기.

    **사유를 함께 돌려주는 게 계약이다** — 호출부가 그것을 화면에 내지 않으면
    '못 물어봤다'가 '없다'와 같은 그림이 된다(리뷰 I2)."""
    try:
        return live_agents(), ""
    except Exception as e:  # noqa: BLE001 — 뱃지만 빠뜨리고 화면은 살린다
        return None, (str(e) or e.__class__.__name__)


def _closed_bg_ids(agents):
    """세션 행(`live_agents` 꼴) 가운데 닫힌 이슈에만 걸린 bg id 집합(`tracker.closed_bg_ids`, 이슈 #20158). 화면이 그 세션을
    기다림·일함으로 세지 않게 쓴다. 못 읽으면 빈 집합 — 표시만 옛 그림으로 돌아가고 화면은 산다."""
    if not agents:
        return set()
    try:
        conn = tracker.connect()
        try:
            return tracker.closed_bg_ids(conn, list(agents))
        finally:
            conn.close()
    except Exception:                                   # noqa: BLE001 — 표시 거르기 하나가 화면을 막지 않는다
        return set()


def _agents_shown():
    """읽는 화면(이슈 상세, 대화 면, 대화 흐름 첫 그리기)용 — `_agents_or_none` 과 같은 (행, 사유)이되 묻느라 화면을 세우지
    않는다(이슈 #20027: 이슈와 대화를 오갈 때마다 8초 지난 캐시가 ssh 왕복 0.3~0.5초를 기다리게 했다). 캐시가
    `PANEL_AGENTS_AGE` 안이면 그대로 쓰고, `_AGENTS_TTL` 보다 낡았으면 요청 밖에서 갱신만 건다. **캐시가 비었을 때만
    기다린다** — 이 콘솔이 띄우거나 끈 직후(`invalidate_agents`)에 옛 값을 그리지 않기 위해서다. 배치·머지 워커가 띄운 것은
    캐시를 못 비우지만 등록부(`reg_status`)가 바로 안다."""
    rows, age = peek_agents(max_age=PANEL_AGENTS_AGE)
    if rows is None:
        return _agents_or_none()
    if age >= _AGENTS_TTL:
        _agents_refresh_bg(min_gap=_AGENTS_TTL)
    return rows, ""


def _merge_agents():
    """`/merge` 의 「도는 push 세션」 판정 재료(이슈 #20060) — 화면을 세우지 않는다. 캐시가 `PANEL_AGENTS_AGE` 안이면 그대로
    쓰고, `_AGENTS_TTL` 보다 낡았거나 비었으면 요청 밖에서 갱신만 건다. `_agents_shown` 과 달리 **비었을 때도 기다리지
    않는다** — 폰 알림에서 곧바로 연 `/merge` 가 ssh 왕복을 기다리지 않게(리뷰 Minor 1). 비었으면 던져 판정
    (`batch.running_push_session`)이 지금처럼 ""(단추를 세움)로 접힌다 — push 를 실제로 거는 길은 이것을 안 쓰고 그 자리에서
    묻는다(`batch.push_session_idle`).

    {bg id: 행} 또는 None(비었다)을 돌려준다 — 라우트가 그리기(`render_target`) 앞에서 한 번 부르고 그 행을 ctx 에 싣는다
    (이슈 #20060 판 3). 판정이 부르는 함수(`dispatch.agents()` 꼴 목록, 비었으면 던짐)는 `_draw_target` 이 ctx 로 짓는다."""
    rows, age = peek_agents(max_age=PANEL_AGENTS_AGE)
    if rows is None or age >= _AGENTS_TTL:
        _agents_refresh_bg(min_gap=_AGENTS_TTL)
    return rows


AGENTS_WARM_AGE = 20        # 목록 조각은 30초마다 온다 — 두 번 사이에 `PANEL_AGENTS_AGE`(60초)를 넘지 않게


def _agents_warm():
    """이슈 목록(쪽·30초 조각)이 다음에 열 이슈·대화 화면을 위해 세션 상태를 요청 밖에서 데운다(이슈 #20027) — 기다리지 않는다."""
    rows, age = peek_agents(max_age=PANEL_AGENTS_AGE)
    if rows is None or age >= AGENTS_WARM_AGE:
        _agents_refresh_bg(min_gap=_AGENTS_TTL)


FETCH_STALE_S = 300      # 판단 48 — 5분은 근거 없음, 경험값


def _kick_stale_fetch():
    """목록을 낼 때 push 저장소마다 마지막 받기가 5분을 넘었으면 뒤에서 받는다. 기다리지 않는다(`fetchstate.kick`).

    옛 「지금」이 걸던 받기를 이슈 목록이 건다(이슈 #20145 판 2 작업 8, 설계 4.5). 라우트 몫이다 — 미리 짓기
    프로세스(`_draw_target`)는 부르지 않는다(받은 기록이 콘솔 메모리에 있다)."""
    for k in merge_queue.push_repos():
        try:
            age = fetchstate.age_sec(k, fetchstate._path(k))
            if age is None or age > FETCH_STALE_S:
                fetchstate.kick(k)
        except Exception:  # noqa: BLE001 — 받기 하나가 목록을 막지 않는다
            pass


def _agents_fresh_or_none():
    """`_agents_or_none` 과 같지만 캐시를 건너뛰고 지금 묻는다 — 마킹 보내기가 찍은 뒤 세션이 아직 사는지 볼 때(이슈 #1181)."""
    try:
        return live_agents(force=True), ""
    except Exception as e:  # noqa: BLE001
        return None, (str(e) or e.__class__.__name__)


def _registry_or_none():
    """세션에 글을 넣거나 끄거나 멈추는 길이 읽는 등록부 — `(행들 | None, 못 읽은 사유)`. 그리는 자리는 `_registry_shown` 이다."""
    try:
        return forcerelay.sessguard.registry_rows(), ""
    except forcerelay.sessguard.RegistryError as e:
        return None, str(e) or "등록부를 못 읽었다"


def _registry_shown():
    """세션 대화 조각이 읽는 등록부 — 이슈 상세(`issues._registry_once`)와 같은 접기다."""
    return issues._registry_once()


def _relay_registry():
    """`_registry_or_none` 을 `forcerelay` 의 등록부 함수 꼴로 — 못 읽었으면 `sessguard.RegistryError`."""
    rows, err = _registry_or_none()
    if rows is None:
        raise forcerelay.sessguard.RegistryError(err or "등록부를 못 읽었다")
    return rows


# 세션 대화 기다림 요청(이슈 #2112 Task 9·R23)이 agents 를 다시 묻는 길 — 요청 밖 스레드 하나로. 기다리는 요청 스레드는
# `claude agents`(ssh 0.5초)를 부르지 않는다: 0.2초마다 재는 동안 캐시만 들여다보고, 캐시가 8초보다 낡았으면
# (`_AGENTS_TTL` 간격으로), 비었으면(`_AGENTS_ERR_TTL` = 2초 바닥 간격으로), busy→idle 이면 곧바로 이 스레드를 깨운다. `t` 는 도는 스레드(없으면 None), `at` 은
# 마지막으로 띄운 monotonic 시각, `again` 은 도는 중에 들어온 busy→idle — 끝나면 한 번 더 묻는다(idle 전에 떠난 조회일 수 있다).
_agents_bg = {"t": None, "at": None, "again": False}
_agents_bg_lock = threading.Lock()


def _agents_refresh_run():
    while True:
        try:
            live_agents(force=True)
        except Exception:  # noqa: BLE001 — 실패는 그대로 두고 옛 행을 계속 쓴다(읽는 쪽은 60초 지평)
            pass
        with _agents_bg_lock:
            if not _agents_bg["again"]:
                _agents_bg["t"] = None
                return
            _agents_bg["again"] = False


def _agents_refresh_bg(min_gap=0.0):
    """agents 를 요청 밖 데몬 스레드 하나로 다시 묻는다 — 한 번에 스레드 하나다. 이미 돌고 있으면 새로 띄우지 않는다
    (`min_gap` 이 0 인 부름 — busy→idle — 은 그 스레드가 끝난 뒤 한 번 더 묻게 표시만 한다). `min_gap` 초 안에 띄운
    적이 있으면 그냥 돌아온다(낡은 캐시가 부르는 길 — 조회가 실패해도 `min_gap` 마다 한 번뿐이다). **캐시를 비우지
    않는다**(`invalidate_agents` 없음) — 읽는 쪽은 갱신 중에도 옛 행을 보고, 답이 오면 새 행이 덮는다. 답이 든 그 세션
    `state` 가 조각 도장을 바꿔 다음 기다림이 「글로 물음」을 그린다."""
    with _agents_bg_lock:
        if _agents_bg["t"] is not None:
            if not min_gap:
                _agents_bg["again"] = True
            return
        now = time.monotonic()
        if min_gap and _agents_bg["at"] is not None and now - _agents_bg["at"] < min_gap:
            return
        _agents_bg["at"] = now
        t = threading.Thread(target=_agents_refresh_run, name="agents-refresh", daemon=True)
        _agents_bg["t"] = t
        try:
            t.start()
        except BaseException:
            _agents_bg["t"] = None              # 못 띄웠으면 되돌린다 — 안 그러면 재기동까지 새로고침이 막힌다
            raise


# 동시에 기다리는 요청의 자리 — 기다림 하나가 서버 스레드 하나를 20초까지 쥔다. 다 찼으면 곧바로 답하고 패널을 5초 폴링으로 내린다.
_WAIT_SLOTS = threading.BoundedSemaphore(sessionchat.WAIT_MAX)


def _wait_reply(q, *, stamp, draw, look, valid=True, stop=None):
    """기다릴 수 있는 조각 GET 의 세 갈래 → (코드, HTML) — 세션 대화 조각(`sessionchat`)과 대화 면 흐름(`talk/flow`, 이슈 #2245)이
    함께 쓴다(판정 C12). **아무것도 쓰지 않는다.** `stamp(conn, agents=, registry=)` 는 도장, `draw(conn, agents=, agents_err=,
    registry=, reg_err=, stamp_in=, can_wait=)` 는 조각, `look(conn, agents=, registry=)` 는 도장을 다시 잴지 정하는 앞 단이다
    (`sessionchat.glance`).

    `wait=1`(이슈 #2112 Task 9)이 아니면 곧바로 그린다 — 받은 stamp 와 같으면
    `draw` 가 304. 기다림 갈래는 `valid` 가 거짓이면 404(자리·glob 앞에서 거른다), 자리(`_WAIT_SLOTS`, 두 화면이 8개를 나눠 쓴다)를
    못 잡으면 곧바로 200 + `can_wait=False`(5초 폴링으로 내린다), 잡으면 도장이 바뀔 때까지 0.2초마다 다시 보고 최대 20초
    기다린다(`sessionchat.wait_fragment`). 그 갈래는 agents 를 묻지 않고 캐시만 60초 지평으로 본다 — 캐시가 8초보다 낡았거나
    busy→idle 이면 요청 밖 스레드가 다시 묻는다(R23). `stop()` 이 참이 되면 도장이 그대로여도 곧바로 304 다. 연결은 갈래마다 하나다."""
    stamp_in = (q.get("stamp") or [""])[0]
    if (q.get("wait") or [""])[0] != "1":
        agents, agents_err = _agents_shown()
        reg, reg_err = _registry_shown()
        conn = tracker.connect()
        try:
            return draw(conn, agents=agents, agents_err=agents_err, registry=reg, reg_err=reg_err,
                        stamp_in=stamp_in, can_wait=True)
        finally:
            conn.close()
    if not valid:
        return 404, ""
    if not _WAIT_SLOTS.acquire(blocking=False):
        reg, reg_err = _registry_shown()
        conn = tracker.connect()
        try:
            return draw(conn, agents=peek_agents(max_age=PANEL_AGENTS_AGE)[0], agents_err="", registry=reg,
                        reg_err=reg_err, stamp_in="", can_wait=False)
        finally:
            conn.close()
    try:
        conn = tracker.connect()
        try:
            got = {}

            def glance():
                got["reg"], got["reg_err"] = _registry_shown()
                got["agents"], age = peek_agents(max_age=PANEL_AGENTS_AGE)
                if got["agents"] is None:
                    # 깨우기 끝의 `invalidate_agents` 가 비운 캐시 — 8초 동안 빈 채로 두지 않는다. 단 조회가
                    # 계속 실패해도 0.2초 회차마다 묻지 않게 실패 메모와 같은 바닥(`_AGENTS_ERR_TTL`)을 둔다
                    _agents_refresh_bg(min_gap=_AGENTS_ERR_TTL)
                elif age >= _AGENTS_TTL:
                    _agents_refresh_bg(min_gap=_AGENTS_TTL)
                return look(conn, agents=got["agents"], registry=got["reg"])

            def measure():
                return stamp(conn, agents=got["agents"], registry=got["reg"])

            def render():
                return draw(conn, agents=got["agents"], agents_err="", registry=got["reg"], reg_err=got["reg_err"],
                            stamp_in="", can_wait=True)
            return sessionchat.wait_fragment(measure, render, stamp_in=stamp_in, look=glance, on_idle=_agents_refresh_bg, stop=stop)
        finally:
            conn.close()
    finally:
        _WAIT_SLOTS.release()


def _talk_look(conn, iid, sid, *, agents, registry, memo):
    """`talkview.flow_stamp` 의 앞 단(`sessionchat.glance`) — 실과 받는 세션을 푸는 첫걸음은 도장의 것 그대로이고, 남이 커밋했을 때만 SQL 이
    나간다. 찾아 둔 커밋과 계정 파일은 그 도장만 읽는 재료다."""
    import limitcase                        # 늦은 import — `flow_stamp` 와 같다
    ths, recv, _lock = talkview._recv(conn, iid, memo, sid, agents, registry, time.time())
    paths = memo["paths"]
    return (memo["dv"], [r["sha"] for r in commits.remembered(iid)], limitcase.files_key(),
            sessionchat.glance([(t["sid"], t["bg"], paths.get(t["sid"])) for t in ths], recv=recv, path=paths.get(recv),
                               registry=registry, agents=agents))


def _agents_all_or_none():
    """`claude agents --json --all`(이슈 #746 P23) — 이어 띄우기가 bg id8 을
    sessionId 로 풀 때만 쓰는 별도 조회(`_agents_or_none` 의 살아있는-목록
    캐시와는 다른 자리다 — `--all` 은 종료된 세션까지 수백 건을 실어 화면용
    캐시에 같이 담으면 안 된다). (행 목록 또는 None, 실패 사유) — 계약은
    `_agents_or_none` 과 같다."""
    try:
        return dispatch.agents_all(), ""
    except Exception as e:  # noqa: BLE001 — 이어 띄우기만 못 하게 하고 화면은 살린다
        return None, (str(e) or e.__class__.__name__)


# --- /code 코멘트 보내기(이슈 #746) — codesend 로 위임, 여기는 배선뿐 --------

def _agent_rows():
    """`_agents_or_none()` 의 세션 목록을 행 리스트로. `live_agents()` 는 `{bg_id: 행}` dict 를
    준다 — 그대로 넘기면 `codesend` 가 키 문자열을 돌며 `.get` 에서 터진다(2026-09-23 대조).
    None(조회 실패)은 None 그대로 — 「못 물어봤다」와 「없다」를 가른다."""
    agents, _why = _agents_or_none()
    if agents is None:
        return None
    return list(agents.values()) if isinstance(agents, dict) else list(agents)


def code_inbox_targets(q):
    """GET /code-inbox/targets?repo=&ref= — 바구니가 받는 쪽을 고를 목록(이슈 #746)."""
    repo, ref = (q.get("repo") or [""])[0], (q.get("ref") or [""])[0]
    try:
        spec, _sha = codeview.resolve_ref(repo, ref)
    except Exception as e:  # noqa: BLE001 — 없는 저장소·ref 는 404 로
        return 404, {"error": str(e) or e.__class__.__name__}
    bmap = codeview._branch_map(spec["path"])
    paths = bmap.get(ref) or []
    wt_path = paths[0] if len(paths) == 1 else ""
    # P11 의 other_worktrees 는 `_worktree_map`(슬러그 기준)에서 짓는다 — `bmap`
    # (브랜치 기준)은 detached 워크트리를 뺀다(브랜치 이름이 없어서, codeopen.py
    # `branch_map` 문서). trunk(본 체크아웃) 경로가 그 detached 워크트리를 폴더로
    # 담고 있어(EdgeSquare 의 `.worktrees/latest-develop` 류가 실제로 그렇다,
    # 리뷰 I2 실측), branch_map 만 쓰면 단순 접두 비교로 남의 워크트리 세션까지
    # 가로챈다.
    wtmap = codeview._worktree_map(spec["path"])
    others = sorted({p for ps in wtmap.values() for p in ps} - {wt_path})
    agents = _agent_rows()
    # P50·P51 — 이어 띄우기 후보(끝난 세션)를 실으려면 --all 조회가 있어야
    # 한다(codesend.targets 의 agents_all 문서). wt_path 가 비면(워크트리를 못
    # 찾았으면) 실을 후보 자체가 없다 — 매 조회가 ssh 왕복(수백 건)이라 그때는
    # 생략한다.
    agents_all = []
    if wt_path:
        agents_all, _agents_all_err = _agents_all_or_none()
        if agents_all is not None:
            # 보관 자리로 옮긴 끝난 세션(이슈 #2134)은 `--all` 에 없다 — 같은 꼴 행으로 덧붙인다. 안 그러면 그 워크트리의
            # 「멈춘 세션 이어 띄우기」 후보가 사라지고, `where` 행이 session 으로 되살아나 우편이 영영 대기 중이다(P51).
            # 값은 보관 자리 mtime 캐시(`archived_agent_rows`) — 잡이 들고 나지 않으면 state.json 을 다시 안 읽는다.
            agents_all = list(agents_all) + claude_run.archived_agent_rows()
    conn = tracker.connect()
    try:
        return 200, codesend.targets_response(ref, wt_path, agents, codeinbox.where_all(), conn,
                                              other_worktrees=others, agents_all=agents_all)
    finally:
        conn.close()


def _launch_for_comment(conn, iid, text=""):
    """코멘트를 이슈 로그에 먼저 적은 뒤 부른다 — 발사 프롬프트가 최근 로그 10줄을 싣는다.

    auto_next 는 직전 발사 행의 값을 물려받아 박제만 한다(이슈 #759 — 이어발사 게이트 셋이 그 값을
    읽던 것은 이슈 #1481 에서 걷었다). 사람이 보낸 코멘트가 방아쇠라 자동 발사 문(`launchgate`)을
    지나지 않는다(`by="hand"`) — 사람이 띄울 판도 뜨고, 뜨면 그 표식은 떨어진다.

    조정 이슈(이슈 #841)는 새 세션을 띄우지 않고 현재 조정자를 부른다 — 코멘트 글(`text`,
    codesend 가 로그에 적은 글)을 사람 말로 싣는다(`issues._coord_launch`). `_auto_launch` 의
    조정 갈래는 「사용자 말 아님」 머리만 보내 로그 10줄에 기대면 코멘트가 조정자에게 닿지 않는다.
    일반 이슈에서는 `text` 를 쓰지 않는다."""
    try:
        last = tracker.last_launch_session(conn, iid)
        row = tracker.get(conn, iid)
        if coord.is_coord(row):
            r = issues._coord_launch(conn, iid, row, last, "코드 코멘트(/code)", text=text)
        else:
            with tracker.hand_press():
                r = issues._auto_launch(conn, iid, last,
                                        auto_next=bool((last or {}).get("auto_next")),
                                        why="코드 코멘트", by="hand")
    except Exception as e:  # noqa: BLE001
        return False, str(e) or e.__class__.__name__
    r = str(r or "")
    import launchgate
    if launchgate.is_slot(held := launchgate.held_why(r)):      # 줄에 섰다 — 자리가 나면 이 코멘트를 읽는 세션이 뜬다
        return True, f"{held} — {launchgate.when(held)} 관제소가 띄운다"
    return not r.startswith("launch-"), r


def _wake_guard(conn, bg, resume):
    """세션에 글을 넣거나 깨우기 전 가드(이슈 #841) — '' 이면 통과, 아니면 거절 사유.
    `/code` 보내기(`code_inbox_send`)와 이슈 화면 세션 대화(`sessionchat_send`)가 `guard=` 로 넘긴다.
    조정 이슈는 현재 조정자만(spec 9.4) — `coord.check_wake` 가 그 규칙을 얹고 나머지 이슈는
    `sessguard.check_wake` 에 넘긴다."""
    return coord.check_wake(conn, bg, resume=resume)


def code_inbox_send(payload):
    """POST /code-inbox/send 본문 처리 — 토큰 검증은 라우트(do_POST)가 이미 했다."""
    try:
        p = codesend.clean(json.loads(payload or "null"))
    except (ValueError, TypeError) as e:
        return 400, {"error": str(e)}
    agents = _agent_rows()
    agents_all, agents_all_err = None, ""
    if p["target"]["mode"] == "resume":
        # bg id8 → sessionId 해석은 이어 띄우기일 때만 쓴다(P23) — 다른 모드에
        # `--all` 수백 건짜리 ssh 왕복을 얹을 이유가 없다. 사유는 버리지 않고
        # `send` 까지 넘긴다(리뷰 재라운드 I4) — 안 넘기면 조회 실패가 "이미
        # 지워졌을 수 있다" 는 틀린 진단으로 접힌다. 보관 자리로 옮긴 세션은 그 목록에 없어 먼저 되돌린다(이슈 #2134).
        codesend.unarchive_target(p["target"])
        agents_all, agents_all_err = _agents_all_or_none()
    conn = tracker.connect()
    try:
        code, obj = codesend.send(p, agents=agents, where=codeinbox.where_all(), conn=conn,
                                  launch=_launch_for_comment, resume=dispatch.resume_claude,
                                  agents_all=agents_all, agents_all_err=agents_all_err,
                                  guard=_wake_guard)
    finally:
        conn.close()
    if obj.get("ok") and p["target"]["mode"] in ("launch", "resume"):
        # 방금 띄우거나 깨운 세션이 8초 캐시 뒤에 숨으면 상세 화면이 '종료됨'을
        # 보여 준다 — /inbox/launch 와 같은 이유(invalidate_agents 문서).
        invalidate_agents()
    return code, obj


# --- 이슈 화면 세션 대화(이슈 #769) — sessionchat 로 위임, 여기는 배선뿐 ------

def sessionchat_send(iid, fields, files):
    """POST /issues/<id>/sessionchat 본문 처리 — 토큰 검증은 라우트가 이미 했다.
    전체 목록(--all)은 sessionchat 이 이어 띄울 때만 부른다(함수째 넘긴다). 깨우기는 일(`sessionwake`)이 돌고 POST 는 곧바로
    답한다 — agents 캐시 비우기는 그 일이 끝날 때(`on_woke`) 한다(이슈 #2112 설계 5.8, 방금 깨운 세션이 8초 캐시 뒤에 숨지 않게)."""
    agents, agents_err = _agents_or_none()
    conn = tracker.connect()
    try:
        # 한도 중 짧게 누름(이슈 #20289 판단 27) — 받는 세션이 계정 한도면 이어 띄우지 않고 「계정 한도로 미룸」 행으로 둔다. 화면이
        # 그 응답(`state: "sched", reason: "limit"`)과 글 칸 안내를 그리는 판 2 에서 켰다
        # 「화면 보내기」 창의 글은 들고 있지 않는다(이슈 #20705 설계 4.1) — 그 창에는 취소할 자리가 없다. 글머리로 가른다
        screen = sessionchat._text_field(fields, "text").startswith(screensend.HEAD)
        return sessionchat.send(conn, iid, fields, files, agents=agents,
                                agents_err=agents_err,
                                agents_all=_agents_all_or_none,
                                resume=dispatch.resume_claude,
                                guard=_wake_guard, on_woke=invalidate_agents, hold_on_limit=True,
                                hold=0.0 if screen else float(defaults.get(conn, "talk.hold_s", auth.acting_user())))
    finally:
        conn.close()


def sessionchat_mark_send(iid, payload, pics=None):
    """POST /issues/<id>/sessionchat/mark 본문 처리(이슈 #1181) — 토큰 검증은 라우트가 이미 했다.
    찍을 주소의 정본은 관제소 주소(`config.OPS_SVC_BASE`)다 — 요청의 Host 를 믿으면 남의 주소를 찍게 된다.
    https 면 제 인증서의 공개키 핀(`sessionchat.spki_pin`)을 캡처에 넘긴다."""
    agents, agents_err = _agents_or_none()
    base = config.OPS_SVC_BASE
    pin = sessionchat.spki_pin(config.TLS_CERT) if base.startswith("https:") else ""
    conn = tracker.connect()
    try:
        # 찍은 뒤 다시 묻는 목록은 캐시를 건너뛴다 — 찍는 동안(`sessionchat.CAPTURE_TIMEOUT_S` 까지) 멈춘 세션을 8초 낡은 목록이 산 것으로 보이면 안 된다
        return sessionchat.send_mark(conn, iid, payload, base=base, pin=pin, agents=agents,
                                     agents_err=agents_err, agents_all=_agents_all_or_none,
                                     agents_again=_agents_fresh_or_none, guard=_wake_guard, pics=pics)
    finally:
        conn.close()


def sessionchat_voice(iid, fields, audio):
    """POST /issues/<id>/sessionchat/voice 본문 처리(이슈 #20346) — 토큰 검증은 라우트가 이미 했다. 받는 세션 바람(`sid`)을 재려고
    산 목록을 함께 준다."""
    agents, agents_err = _agents_or_none()
    conn = tracker.connect()
    try:
        return chatstt.upload(conn, iid, fields, audio, agents=agents, agents_err=agents_err)
    finally:
        conn.close()


def sessionchat_act(iid, op, fields, files=()):
    """POST /issues/<id>/sessionchat/<op> 본문 처리(이슈 #2112 판 2) — 토큰 검증은 라우트가 이미 했다. 팀 모드 404·없는 조작·
    등록부를 못 읽었을 때의 502 는 `sessionacts.act` 가 한 자리에서 정한다(여기서 다시 가르지 않는다). 끄기·끄고 답 보내기·모델
    바꾸기가 성공하면 agents 캐시를 비운다 — 방금 끈 세션이 8초 캐시 뒤에 산 것으로 남지 않게. 깨우기 뒤 비우기는 일이 끝날 때(`on_woke`)."""
    agents, agents_err = _agents_or_none()
    registry, _why = _registry_or_none()
    conn = tracker.connect()
    try:
        code, obj = sessionacts.act(conn, iid, op, fields, agents=agents, agents_err=agents_err,
                                    agents_all=_agents_all_or_none, registry=registry,
                                    resume=dispatch.resume_claude, guard=_wake_guard, on_woke=invalidate_agents, files=files)
    finally:
        conn.close()
    if code == 200 and op in ("kill", "kill-answer", "model"):
        invalidate_agents()
    return code, obj


def list_sessions():
    """전체 tmux 세션. **ssh 전송 자체가 실패(rc==255)하면 예외를 던진다** —
    stdout 이 비어 parse_tmux_ls 가 그대로 빈 목록을 내면, 살아 있는 세션이
    "종료됨" 뱃지로 뜨는 긍정 오류가 된다(RelayUnreachable 과 같은 사고 계열,
    2R finding 2 — 원인은 다르지만 "못 물어봤다"를 "없다"로 접는 같은 결함
    모양). rc==1 + 빈 stdout(tmux "no server running")은 예외로 올리지
    않는다 — 이건 진짜 빈 결과(세션이 실제로 없다)다. 여기서 구분하는 계약은
    오직 rc==255(ssh 전송 실패) 하나뿐이다.

    호출부 계약: /issues/<id> 상세는 이미 broad except 로 감싸 alive=None 에
    떨어뜨리고(뱃지 생략, 화면은 산다) — 이 함수가 예외를 던지면 그대로
    적용된다. /sessions 자신도 라우터에서 이미 except Exception 으로 감싸
    "세션 조회 실패" 알림으로 접는다 — 두 호출부 다 이 함수만 고치면 된다."""
    return dispatch.tmux_sessions()


BG_KIND = claude_run.BG_KIND      # 어휘 SOT 는 claude_run


def _agent_card(a, token):
    """세션 한 장 — 상태·대화·종료. 웹 터미널 링크는 걷었다(이슈 #2395).

    종료 버튼을 여기 두는 이유가 이 화면의 존재 이유다(이슈 #25 1항): 턴이
    끝난 에이전트도 프로세스로 남아 실측 RSS 390MB 를 문다. `claude agents`
    TUI 를 열지 않고 폰에서 정리할 자리가 필요하다.

    **대화형(kind≠background) 세션엔 종료 버튼을 안 그린다** — 그건 사람이
    지금 터미널에서 쓰고 있는 세션이다. 목록에 보여 주는 것은 "저기서 뭐가
    돌고 있다"를 알기 위함이지 끄기 위함이 아니다."""
    # 대화 주소는 세션 제공자가 만든다(issues._session_row 주석 참조). 없으면 링크 없음.
    href = sessionref.get().href(a["sid"] or "")
    talk = (f'<a href="{ui.addr(ui.esc(href))}">'
            f'{ui.icon("chat")} 대화</a>') if href else ""
    links = [talk] if talk else []
    stop = ""
    if a["kind"] == BG_KIND:
        after = ("대화는 남아 `claude attach`로 다시 열 수 있습니다" if driver.shows(a["id"], "attach", True)
                 else "대화는 남습니다. 이 화면에서 답한다")
        stop = (f'<form action="{ui.base()}/sessions/stop" method="post" '
                f'onsubmit="return confirm(\'이 세션을 끝낼까요? {after}\')">'
                f'{ui.hidden("token", token)}{ui.hidden("bg_id", a["id"])}'
                '<div class="btns end"><button type="submit" class="btn sm danger">'
                f'{ui.icon("stop_circle")} 종료</button></div></form>')
    return (f'<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.esc(a["name"] or a["id"])}</span>'
            f'{issues.session_pill(a["state"])}</div>'
            f'<p class="meta">{ui.esc(a["id"])} · {ui.esc(a["kind"])}'
            f' · {ui.esc(a["cwd"])}</p>'
            f'<p class="meta">{" · ".join(links)}</p>{stop}</div>')


DONE_STATE = claude_run.DONE_STATE


def _finished(agents):
    """정리 대상 — 끝난 **백그라운드** 세션. 화면과 서버가 이 함수 하나를 같이
    써야 '보인 것'과 '지워지는 것'이 갈리지 않는다.

    판정 본체는 `claude_run.finished` 다 — 무인 정리(`batch.sweep_finished`)가
    같은 판정을 봐야 화면이 세는 것과 tick 이 멈추는 것이 갈리지 않는다.
    여기 남은 것은 `{id: 행}` 사전을 받는 화면 쪽 시그니처뿐이다."""
    return claude_run.finished(agents.values())


_FEED_KIND = {"create": ("note_add", "등록"),
              "launch": ("send", "발사"),
              "auto_launch": ("refresh", "자동발사"),
              "close": ("check_circle", "닫힘"),
              "reopen": ("undo", "재개"),
              "report": ("description", "리포트"),
              "hold_on": ("pause_circle", "보류"),
              "hold_off": ("play_circle", "보류 풀림"),
              "resv_on": ("access_time", "예약"),
              "cleanup": ("delete", "정리")}
# rocket_launch·autorenew·delete_sweep·timeline·info 는 MSR subset 에 없다
# (assets/msr-icons.txt 실측, 이슈 #34) — send·refresh·delete·access_time·
# sticky_note_2 로 대체(구현 시점 2026-08-17 확인).


def render_feed_card(evs, titles, all_shown):
    """세션 이벤트 타임라인(스펙 2026-08-17 C). titles={issue_id: 제목} —
    렌더는 DB 를 모른다(조회는 라우트 몫). 삭제된 이슈는 '#id(삭제됨)'."""
    if not evs:
        return ""
    rows = ""
    for e in evs:
        ic, label = _FEED_KIND.get(e["kind"], ("sticky_note_2", e["kind"]))
        if e["issue_id"] is not None:
            t = titles.get(e["issue_id"])
            name = (f'<a href="{ui.base()}/issues/{e["issue_id"]}">#{e["issue_id"]} '
                    f'{ui.esc(t)}</a>' if t
                    else f'#{e["issue_id"]}(삭제됨)')
        else:
            name = ui.esc(e["detail"])
        extra = f' · {ui.esc(e["bg_id"])}' if e["bg_id"] else ""
        det = (f' · {ui.esc(e["detail"])}'
               if e["detail"] and e["issue_id"] is not None else "")
        rows += (f'<div class="row"><div class="row-main">'
                 f'<div class="row-name">{ui.icon(ic)} {label} · {name}</div>'
                 f'<div class="row-detail">{ui.ts(e["at"])}'
                 f'{extra}{det}</div></div></div>')
    more = ("" if all_shown else
            f'<p class="meta"><a href="{ui.base()}/sessions?feed=all">더보기(100건)</a></p>')
    return (f'<div class="card"><div class="card-head"><span class="card-title">'
            f'{ui.icon("access_time")} 타임라인</span>'
            f'{ui.pill("idle", str(len(evs)))}</div>'
            f'<div class="rows">{rows}</div>{more}</div>')


def handle_sessions_stop(form):
    """POST /sessions/stop — 에이전트 한 개 종료. (code, html, location).

    이슈 상세의 종료와 달리 '내 이슈 소속인지'로 좁힐 수 없다(여기 목록엔
    이슈와 무관한 세션도 있다). 대신 **살아 있는 목록에 실제로 있는 백그라운드
    세션만** 받는다 — 형식 검증(is_bg_id)만으로 통과시키면 폼 조작으로 임의의
    8자 16진값을 ssh 너머로 보낼 수 있고, 대화형까지 허용하면 사람이 지금
    터미널에서 쓰고 있는 세션을 끌 수 있다. 그래서 터미널에서 연 세션은 딴 길(`_stop_terminal`, 이슈 #20729)로 가른다.

    등록부에서 사라진 것을 보고(`sessguard.stop_confirm`) 세션 목록 캐시를 버린 뒤 누른 화면으로 돌아간다(`back`, 이슈 #20052) —
    돌아간 화면에 그 행이 남지 않게. `seen=rest` 는 확인 글이 「마친 세션」이라 말했다는 뜻이라, 그새 일을 시작했으면 끄지 않는다.

    이 벌의 세션(`sessionlist._mine`)만 끈다(이슈 #20204 판 3) — 등록부는 한 계정의 모든 관제소 벌 세션을 보이니, 다른 벌이
    띄운 세션이나 (이름 있는 벌에서) 손으로 띄운 세션은 폼을 꾸며 보내도 403 이다."""
    import flow
    import sessguard
    import sessionlist
    bg_id = (form.get("bg_id") or [""])[0]
    if not claude_run.is_bg_id(bg_id):
        return 400, _page("세션 id 형식이 아니다", active="/sessions"), ""
    try:
        back = flow.back_loc(form) or "/sessions?view=rounds"
        seen = (form.get("seen") or [""])[0]
        away = sessguard.elsewhere_answer(bg=bg_id)
        if away:                # 다른 PC 의 세션(이슈 #20676) — 끄기 요청을 보내지 않는다
            return away[0], _page(f"끄지 않았다 — {away[1]['error']}", active="/sessions"), ""
        if sessguard.terminal_bg(bg_id):       # CLI 목록은 대화형 행에 id 를 안 싣는다 — 등록부가 먼저다
            return _stop_terminal(form, bg_id, back)
        row = live_agents(force=True).get(bg_id)
        reg = next((r for r in sessguard.registry_rows() if r["bg"] == bg_id), None) if row is None else None
        if row is None and seen and reg is None:
            sessionlist.drop_list_cache()      # 두 번 눌렀거나 스스로 끝났다 — 바라던 결과라 막다른 안내 없이 돌아간다
            return 200, "", back
        if row is None:
            return 200, _page(f"이미 끝난 세션이다: {bg_id}", active="/sessions"), ""
        if row["kind"] != BG_KIND:
            return 403, _page(f"대화형 세션은 여기서 못 끈다: {bg_id}",
                              active="/sessions"), ""
        why = _not_mine(bg_id)
        if why:
            return 403, _page(why, active="/sessions"), ""
        if seen == "rest" and not sessionlist.is_resting(bg_id):
            sessionlist.drop_list_cache()
            return 409, _page("끄지 않았다 — 그새 세션이 다시 일을 시작했다. 목록을 새로 열어 지금 상태를 보고 정한다",
                              active="/sessions"), ""
        ok, out = sessguard.stop_confirm(bg_id)
    except Exception as e:  # noqa: BLE001 — 종료됐는지 알 수 없는 상태를 그대로 말한다
        return 200, _page(f"종료됐는지 알 수 없다: {e}", active="/sessions"), ""
    invalidate_agents()
    sessionlist.drop_list_cache()
    if not ok:
        return 200, _page(f"종료됐는지 알 수 없다: {out}", active="/sessions"), ""
    return 200, "", back


def _stop_terminal(form, bg_id, back):
    """터미널에서 연 세션 끄기(이슈 #20729) → `handle_sessions_stop` 의 답. 사람이 확인 글을 읽고 누른 것만 받는다: 세션이 부른 요청은 403,
    확인 글이 말한 프로세스(`start`)가 안 실린 폼(백그라운드 세션으로 보고 그린 화면)은 409 다. 쉰다고 들었는데 그새 움직였으면(`was`)
    끄지 않는다. 이슈에 붙은 세션이면 그 세션으로 갈 글도 거둔다 — 두면 끈 세션을 관제소가 다시 띄운다."""
    import disposition
    import issues
    import sessguard
    import sessionlist
    import termend

    def no(code, why):
        sessionlist.drop_list_cache()
        return code, _page(f"끄지 않았다 — {why}", active="/sessions"), ""
    if disposition.from_session():
        return no(403, f"{termend.NOT_YOU}: {bg_id}")
    if why := _not_mine(bg_id):
        return no(403, why)
    if any(r.get("pc") and r["bg"] == bg_id for r in sessguard.registry_rows()):
        return no(409, termend.NOT_HERE)
    start, was, seen = ((form.get(k) or [""])[0] for k in ("start", "was", "seen"))
    if not start:
        return no(409, termend.UNSEEN)
    reg = termend.find(bg_id, start)
    if reg is None:
        return no(409, termend.MOVED)
    if seen == "rest" and (reg["status"] not in ("idle", "waiting") or str(reg["status_at"]) != was):
        return no(409, termend.MOVED)
    conn = tracker.connect()
    try:
        iid = sessionlist.primary_issue(conn, bg_id) or tracker.issue_of_sid(conn, reg["sid"])      # 목록 행의 이슈가 먼저다
    finally:
        conn.close()

    def stop(bg):
        return termend.end(bg, reg["sid"], start)
    ok, out = stop(bg_id) if iid is None else issues._stop_and_withdraw(iid, bg_id, stop)
    invalidate_agents()
    sessionlist.drop_list_cache()
    return (200, "", back) if ok else no(200, out)


def _not_mine(bg_id):
    """이 벌이 끌 수 없는 세션이면 그 까닭 한 줄, 끌 수 있으면 "" — 판정은 `sessionlist._mine` 과 같은 재료다."""
    import sessionlist
    import instowner
    own, foreign = sessionlist._owner()
    if instowner.mine_filter(own, foreign)(bg_id):
        return ""
    if foreign is None:
        return f"다른 관제소 벌의 발사 이력을 못 읽어 이 벌이 띄운 세션만 끈다: {bg_id}"
    if bg_id in foreign:
        return f"다른 관제소 벌이 띄운 세션이라 여기서 못 끈다: {bg_id}"
    return f"손으로 띄운 세션은 기본 관제소가 다룬다: {bg_id}"


def _sweep_session_ctl():
    """세션 정리 끝의 멈춤 표식·cap 쓸기(이슈 #2112 설계 5.7 풀림 4). 등록부와 `agents --all` 을 **둘 다** 읽었을 때만
    — 하나라도 못 읽으면 쓸지 않는다(fail-closed: 산 세션의 표식을 지우면 멈춤이 샌다). 실패는 정리를 막지 않는다.
    다른 구동기가 실려 있고 설정 `driver.on` 에 claude 가 없으면 `agents --all` 에 끝난 Claude 세션이 빠질 수 있어 쓸지 않는다
    (이슈 #20632). 켠 구동기가 깨져 그 세션이 목록에 안 실리는 동안에도 쓸지 않는다(`sessguard.api_sessions_unseen`)."""
    try:
        if driver.others() and driver.CLAUDE not in driver.enabled():
            return
    except driver.DriverError:
        return
    import sessguard
    if sessguard.api_sessions_unseen():
        return
    reg, _why = _registry_or_none()
    if reg is None:
        return
    # 보관 자리로 옮긴 끝난 세션(이슈 #2134)은 `--all` 에 없지만 되돌려 깨울 수 있다 — 그 표식도 남긴다. 못 읽으면 쓸지 않는다.
    # `--all` 조회 앞뒤로 두 번 읽어 합친다 — 그 사이 옮겨진 세션이 어느 쪽에도 안 잡혀 표식을 잃지 않게.
    archived = claude_run.archived_ids()
    every, _why = _agents_all_or_none()
    if every is None:
        return
    after = claude_run.archived_ids()
    if archived is None or after is None:
        return
    archived |= after
    try:
        held = {n for n in os.listdir(sessionctl.root()) if n[:8] in archived}
    except OSError:
        held = set()
    keep = {r.get("sid") for r in reg} | {a.get("sid") for a in every} | held
    try:
        sessionctl.sweep(keep)
    except OSError as e:
        print(f"session-ctl 쓸기 실패: {e}", file=sys.stderr)


def handle_sessions_cleanup(form):
    """POST /sessions/cleanup — 끝난 세션 일괄 종료. (code, html, location).

    **대상 판정을 화면 값에 맡기지 않는다** — 폼이 실어 온 id 목록을 그대로
    믿으면, 화면을 그린 뒤 다시 일하기 시작한 세션을 죽일 수 있다. 여기서
    다시 물어보고 `_finished` 로 거른다(화면이 센 것과 같은 함수).

    이 벌의 세션(`sessionlist._mine`)만 끈다(이슈 #20204 판 3) — 다른 벌이 띄운 세션과 (이름 있는 벌에서) 손으로 띄운 세션은
    남긴다. 다른 벌 원장을 못 읽으면 이 벌 원장의 세션만 끈다."""
    import sessionlist
    try:
        rows = live_agents(force=True)
    except Exception as e:  # noqa: BLE001
        return 200, _page(f"세션 목록을 못 물어봤다: {e}", active="/sessions"), ""
    targets = [a["id"] for a in _finished(rows)]
    if targets:
        mine = sessionlist._mine()
        targets = [t for t in targets if mine(t)]
    stopped, failed = 0, []
    for bg_id in targets:
        try:
            ok, out = dispatch.stop_session(bg_id)
        except Exception as e:  # noqa: BLE001 — 한 건 실패가 나머지를 막지 않는다
            ok, out = False, str(e)
        if ok:
            stopped += 1
        else:
            failed.append(f"{bg_id}: {out}")
    if stopped > 0:
        # 이벤트 기록 실패가 정리 자체를 실패로 만들면 안 된다 — 세션은 이미
        # 죽었는데 화면엔 "정리 실패"가 뜨는 모순을 피한다.
        try:
            conn = tracker.connect()
            try:
                failed_ids = {f.split(":")[0] for f in failed}
                tracker.add_event(conn, "cleanup",
                                  detail=f"{stopped}개: " + " ".join(
                                      t for t in targets if t not in failed_ids))
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 기록 실패가 정리를 실패로 만들지 않는다
            # 다만 **조용히** 잃지는 않는다 — 이 행을 감사 기록이라 부르는 이상,
            # 빠진 사실은 어디엔가 남아야 한다(systemd 서비스라 stderr = journal).
            print(f"cleanup 이벤트 기록 실패: {e}", file=sys.stderr)
    invalidate_agents()
    _sweep_session_ctl()
    if failed:
        return 200, _page(f"{stopped}개 정리, {len(failed)}개 실패 — "
                          + " / ".join(failed[:3]), active="/sessions"), ""
    return 200, "", "/sessions?view=rounds"


# 호스트 기본값은 비어 있다 — 비면 relay 를 안 쓰는 자리다(`ops.RELAY_SSH_HOST` 주석, 이슈 #20089).
RELAY_SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
             os.environ.get("WATCHDOG_RELAY_SSH", "")]
RELAY_STATUS_CMD = RELAY_SSH + ["python3", "~/.claude/tools/relay/relay.py",
                                "status", "--json"]
RELAY_PENDING_DIR = "~/.claude/tools/relay/pending"


def parse_relay_status(raw):
    """relay.py status --json 출력 → 행 목록. 깨졌으면 빈 목록."""
    try:
        rows = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    return rows if isinstance(rows, list) else []


def fetch_relay_status():
    """트랙 목록. **물어보지 못했으면 RelayUnreachable 을 던진다.**

    빈 목록을 돌려주면 안 되는 이유는 RelayUnreachable 의 주석에 있다 — 호출자가
    '트랙 없음'과 구분할 수 없게 되어 화면이 거짓을 단언한다.

    returncode 를 본다: ssh 는 원격 명령이 죽어도, 호스트에 못 붙어도 0 이 아닌 값을
    낸다. 반대로 rc==0 인데 stdout 이 JSON 배열이 아니면 그것도 실패다(relay.py 가
    깨졌거나 로그인 셸이 배너를 섞었거나) — 어느 쪽이든 '트랙 없음'은 아니다."""
    p = subprocess.run(RELAY_STATUS_CMD, capture_output=True, text=True, timeout=15)
    if p.returncode != 0:
        detail = (p.stderr or "").strip().splitlines()
        why = detail[-1] if detail else f"종료코드 {p.returncode}"
        raise RelayUnreachable(f"ssh 실패: {why}")
    try:
        rows = json.loads(p.stdout)
    except (json.JSONDecodeError, TypeError):
        raise RelayUnreachable("응답이 JSON 이 아니다") from None
    if not isinstance(rows, list):
        raise RelayUnreachable(f"응답이 목록이 아니다: {type(rows).__name__}")
    return rows


def fetch_pending(name):
    """대기 중인 질문·답 전문(dict — question·answer·expired_at…)을 타워에서 읽어온다.
    실패·미통과면 {}.

    RELAY_SSH를 그대로 이어붙여 argv를 만든다 — 인덱스 슬라이싱으로 접두어 길이를 세면
    ssh 옵션이 하나만 늘어도 호스트가 빠지는 결함이 재발한다(1라운드에서 실측: [:5]가
    호스트를 빠뜨려 ssh가 "cat"을 호스트명으로 오인, 질문 본문이 항상 빈 문자열로 옴).
    name은 원격 파일 경로에 그대로 들어가므로 track 패턴 미통과 시 아예 조회하지 않는다."""
    if not TRACK_RE.match(str(name)):
        return {}
    cmd = RELAY_SSH + ["cat", f"{RELAY_PENDING_DIR}/{name}.json"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    try:
        data = json.loads(p.stdout)
    except (json.JSONDecodeError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def fetch_pending_question(name):
    """fetch_pending의 question 필드 추출."""
    return fetch_pending(name).get("question", "")


def fmt_spend(row):
    """트랙이 쓴 양. **USD 에 `~` 를 붙이는 게 요점이다.**

    relay 가 `--bg` 로 전환되면서 CLI 가 주던 실측 USD 가 사라졌다 — 이제 토큰이
    실측이고 USD 는 단가표를 곱한 추정치다(relay `runner` 모듈 docstring). 단가는
    바뀌므로 `$` 를 맨숫자로 보여주면 틀린 값을 실측으로 읽게 된다."""
    tokens = row.get("tokens") or {}
    total = 0
    for v in tokens.values():
        try:
            total += int(v or 0)
        except (TypeError, ValueError):
            pass
    try:
        usd = float(row.get("cost_usd") or 0)
    except (TypeError, ValueError):
        usd = 0.0
    money = f"~${usd:.2f}"
    if not total:
        return money
    tok = f"{total / 1000:.0f}k" if total >= 1000 else str(total)
    return f"{money} · {tok} tok"


def _track_face(r):
    """트랙 카드의 얼굴 — (pill, 행동 안내문, 답 폼을 그릴 것인가).

    2026-08-07 통합의 핵심: 옛 화면은 `last_verdict` 원문("needs_input")을 그대로
    노출했고, 답은 다른 페이지(/pending)에 있었다. 그래서 질문 카드가 소비된 뒤에는
    "needs_input 인데 대기함이 비어 있는" 모순 화면이 사람을 헤매게 했다(실사용
    피드백 — "트랙과 대기함을 어떻게 쓰는지 모르겠다"). 이제 카드가 **지금 무엇을
    하면 되는지**를 사람 언어로 말하고, 답은 카드 안에서 바로 넣는다.

    상태 우선순위: running > 전달 중 > 답변 대기 > (멈춤 이유별 안내). pending 카드
    존재 여부가 verdict 원문보다 우선한다 — verdict 는 마지막 판의 기록일 뿐이고,
    답할 수 있는가는 카드가 지금 있는가가 결정한다."""
    v = r.get("verdict")
    if r.get("running"):
        return (ui.pill("ok", "도는 중"),
                f"판 {r.get('turn', 0)}을 돌고 있다 — 끝나면 알림이 온다.", False)
    if r.get("pending") and r.get("expired"):
        return (ui.pill("warn", "묵은 답 만료"),
                "저장된 답이 72시간을 넘겨 자동 승격이 멈췄다 — 아래 옛 답을 확인해 "
                "다시 제출하면 이어서 돈다.", True)
    if r.get("pending") and r.get("answered"):
        return (ui.pill("ok", "전달 중"),
                "답이 저장됐다 — 다음 판이 시작되면 실려 간다(1분 안팎).", False)
    if r.get("pending"):
        return (ui.pill("warn", "답변 대기"),
                "판이 질문을 남기고 멈췄다 — 아래에 답을 넣으면 이어서 돈다.", True)
    if v == "done":
        return (ui.pill("idle", "완료"), "완료로 끝났다 — 시작을 누르면 새로 돈다.", False)
    if v == "failed":
        return (ui.pill("bad", "실패"),
                "실패로 멈췄다 — logs/<트랙>.log 를 본 뒤 시작으로 다시 돌린다.", False)
    if v == "needs_input":
        # 질문으로 멈췄지만 카드는 이미 소비/제거됐다 — 옛 화면이 모순으로 그리던 상태.
        return (ui.pill("idle", "멈춤"),
                "질문으로 멈췄지만 답할 카드는 이미 처리됐다 — 시작을 누르면 이어간다.",
                False)
    if v is None:
        return (ui.pill("idle", "대기"), "아직 판을 돌린 적 없다 — 시작으로 첫 판을 연다.",
                False)
    return (ui.pill("idle", "멈춤"), "멈춰 있다 — 시작을 누르면 이어간다.", False)


def render_relay(rows, token, error=None):
    """트랙 화면 — 상태·질문·답·시작·정지가 카드 한 장에 모인다(2026-08-07 통합).

    자동 갱신은 **답 입력 폼이 없을 때만** 켠다. 폼이 있으면 사람이 <textarea> 에
    답을 쓰는 중일 수 있고, 그때 새로 고치면 쓰던 답이 통째로 날아간다
    (옛 /pending 의 규칙을 그대로 가져왔다).

    시작·정지 버튼을 둘 다 항상 그린다 — 상태에 따라 하나만 그리면 트랙이 도는 중일 때
    "시작" 폼 자체가 사라져, 오탐으로 멈췄다가 사람이 다시 살리려 할 때 화면에 그 버튼이
    없다. 시작은 현재 상태와 안 맞으면(running) disabled 되지만, 정지는 아래 이유로
    상태와 무관하게 항상 활성이다.

    C2-3: 정지는 **어떤 상태에서도 disabled 하지 않는다**. running 판정은 락 상태(lock_alive)의
    ttl·pid 판단에 기대는데, 그 판단이 틀려서(예: 락이 죽은 것처럼 보이지만 실제로는 도는 중)
    정지가 disabled 로 렌더되면 유일한 kill switch 가 사라진다 — 불필요한 정지는 비용이
    없지만, 필요한 순간 못 누르는 정지는 밤새 헛도는 비용을 낸다."""
    if error is not None:
        return ui.page("relay 트랙",
                       ui.alert("relay 상태를 물어보지 못했다", error,
                                "트랙이 없다는 뜻이 아니다 — 도는 판이 있을 수 있다."),
                       active="/relay", refresh=20)
    typing = False
    if not rows:
        body = ui.empty("등록된 트랙이 없습니다. tracks/*.yaml 을 먼저 만드세요.")
    else:
        body = ""
        for r in rows:
            n = ui.esc(r["name"])
            running = r.get("running")
            state, guide, ask = _track_face(r)
            answer_form = ""
            if ask:
                typing = True
                old = r.get("old_answer") or ""
                answer_form = (
                    f'<div class="q">{ui.esc(r.get("question") or "(질문 본문 없음)")}</div>'
                    f'<form action="{ui.base()}/pending" method="post">'
                    f'{ui.hidden("token", token)}{ui.hidden("track", r["name"])}'
                    f'<textarea name="answer" rows="5" '
                    f'placeholder="판단을 입력하면 세션이 이어서 돕니다">'
                    f'{ui.esc(old)}</textarea>'
                    f'<div class="btns"><button type="submit" class="btn wide">'
                    f'답하고 재개</button></div></form>')
            start_dis = " disabled" if running else ""
            body += (
                f'<div class="card"><div class="card-head">'
                f'<span class="card-title">{n}</span>{state}</div>'
                f'<p class="meta">{ui.esc(guide)}</p>'
                f'<p class="meta">판 {ui.esc(r.get("turn", 0))} · '
                f'{ui.esc(fmt_spend(r))}</p>'
                f'{answer_form}'
                f'<div class="btns end">'
                f'<form action="{ui.base()}/op" method="post">'
                f'{ui.hidden("name", "relay-start")}{ui.hidden("track", r["name"])}'
                f'{ui.hidden("token", token)}'
                f'<button type="submit"{start_dis} class="btn sm">시작</button></form>'
                f'<form action="{ui.base()}/op" method="post">'
                f'{ui.hidden("name", "relay-stop")}{ui.hidden("track", r["name"])}'
                f'{ui.hidden("token", token)}'
                f'<button type="submit" class="btn sm danger">정지</button></form>'
                f'</div></div>')
    if typing:
        return ui.page("relay 트랙", body, active="/relay",
                       subtitle="자동 갱신 없음 — 입력 보호")
    return ui.page("relay 트랙", body, active="/relay", refresh=20,
                   subtitle="20초 갱신")


def claude_run_form(token):
    body = (f'<div class="card"><form action="{ui.base()}/claude-run" method="post">'
            f'{ui.hidden("token", token)}'
            '<textarea name="prompt" rows="6" '
            'placeholder="타워에 띄울 claude 세션 초기 프롬프트"></textarea>'
            '<div class="btns"><button type="submit" class="btn wide">'
            f'{ui.icon("play_circle")} 세션 시작</button></div></form></div>')
    return ui.page("claude-run", body, active="/claude-run")


def handle_claude_run(provided_token, prompt):
    """POST /claude-run — 토큰 검증 후 dispatch.run_claude. (code, html)."""
    if not auth.form_ok(provided_token):
        return 403, _page("토큰 불일치")
    if not prompt.strip():
        return 400, _page("프롬프트 비어 있음")
    # 사람이 화면에서 띄우지만 권한 프롬프트에 답할 창구가 없는 세션이다 —
    # 무인 경로와 같이 명시 bypass(이슈 #267). 이슈 없는 세션이라 중립 작업 폴더에서 뜬다(이슈 #20179 — 못 풀면 거절).
    # 화면에 적은 프롬프트는 통째로 사람 글이다 — `protect` 로 감싸 적은 글자 그대로 간다(이슈 #1153).
    try:
        cwd, pc = dispatch.launch_place_open()
    except repos.NoLaunchRepo as e:
        return 200, _page(f"실패: {e}")
    try:
        name, rc, out = dispatch.run_claude(prompt_pieces.protect(prompt), int(time.time()),
                                            cwd=cwd, skip_perms=True, **({"pc": pc} if pc else {}))
    except errand.Unsure as e:
        return 200, _page(f"떴는지 모른다: {e} — 세션 목록을 보고, 없으면 다시 띄운다")
    if rc != 0:
        return 200, _page(f"실패: {out}")
    invalidate_agents()
    bg_id = claude_run.parse_bg_id(out)
    # id 를 못 읽었으면 떴다고만 말하고 조작 방법은 안내하지 않는다 — 없는
    # 방법을 알려 주는 것보다 낫다(옛 wrapper 가 깔려 있을 때 이 모양이다).
    return 200, _page(f"세션 시작됨: {name} · {bg_id} — 세션 목록에서 터미널로 붙는다"
                      if bg_id else f"세션 시작됨: {name} (id 미확인) — {out}")


MAX_POST_BYTES = 64 * 1024
APP_DRAIN_SEC = 20             # 앱 문이 거절한 요청의 남은 본문을 흘려버리는 전체 시한(초) — 아주 느린 상대가 스레드를 붙들지 않게
APP_DRAIN_IDLE_SEC = 3         # 그 사이 아무것도 안 오면 그만둔다(초)
# 커밋 등록(이슈 #139) 본문은 raw `git log` 출력이라 상한이 곧 줄 수 × 줄
# 길이다. **전송 상한이 건수 상한보다 먼저 걸리면 안 된다** — 그러면 사람이
# 받는 사유가 "본문이 크다" 가 되어 진짜 계약(`tracker.COMMIT_MAX` 건수)을
# 가리고, 범위를 얼마나 좁혀야 하는지도 말해 주지 않는다. 한 줄 최악치를
# 넉넉히 잡아 건수 상한에서 역산한다(sha 64 + 시각 25 + 한글 제목 100자
# 300B + 구분자 = 400B 남짓).
COMMIT_LINE_MAX_BYTES = 512
# 코드 코멘트 보내기(이슈 #746, 판정 P40 — 재리뷰 I5 가 잡은 것을 바로잡는다).
# `clean()` 이 받아 주는 모양을 상한까지 다 채우면(항목 20개 × (조각 4,000자
# + 항목 메모 4,000자) + 전체 메모 4,000자, 전부 한글) percent-encoding 을 거친
# JSON 폼 본문이 실측 약 1.4 MiB 다(BMP 한글은 UTF-8 3바이트라 `%xx` 세 겹 =
# 글자당 9바이트, 그 위에 JSON 자체의 따옴표·쉼표·키 이름이 더 얹힌다 — 항목
# 하나에 4,000자 필드 하나만 있다고 세면 720KB 로 반만 잡힌다, 실제로는 필드가
# 둘이다). 1 MiB 로는 그 최대치를 다 채운 **정상** 제출도 413 이다.
# codesend.ITEMS_MAX·NOTE_MAX·SNIP_CHARS 가 그 상한의 SOT — 2 MiB 는 이 최대치
# 실측(≈1.4 MiB)에 JSON/폼 오버헤드 여유를 더한 값이다.
CODE_SEND_MAX_POST_BYTES = 2 * 1024 * 1024
# 결정 여럿의 답을 한 요청으로 받는다(이슈 #20056) — 한 건 폼 상한(64KB)을 묶음에 그대로 씌우면 따로 보낼 때는 받던 긴 글들이
# 한꺼번에 보내면 통째로 413 이 된다(한글은 urlencoded 로 한 글자가 9바이트다).
DECISION_ANSWERS_MAX_POST_BYTES = 1024 * 1024

# 이슈 화면 세션 대화 보내기(이슈 #769) — 이미지는 첨부와 같은 총량 상한이고, 글
# 8,000자(UTF-8 최대 32KB)와 multipart 경계 몫을 64KB 로 더 얹는다.
SESSIONCHAT_MAX_POST_BYTES = issue_file.MAX_UPLOAD_BYTES + 64 * 1024
TALK_DRAFT_MAX_POST_BYTES = 4 * 1024 * 1024      # 쓰던 글(`talkdraft.TEXT_MAX` 자)과 진 글을 폼 글자(한글 한 자에 9바이트)로 싣는 폭


def is_report_upload(path):
    """POST /issues/<id>/report — 유일하게 raw 본문(HTML 파일)을 받는 경로."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "report"


def is_close_call(path):
    """POST /issues/<id>/close — CLI(`bin/issue-close`) 전용 평문 경로."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "close"


def is_attach_call(path):
    """POST /issues/<id>/attach — CLI(`bin/issue-attach`) 전용 평문 경로.
    close 와 같은 계약(헤더 토큰·쿼리 파라미터·본문 없음, 이슈 #378).
    `parse_issue_path` 허용목록에 "attach" 가 있어야 여기까지 온다."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "attach"


def is_spawn_call(path):
    """POST /issues/<id>/spawn — 판 밖 발견 즉시 발사 CLI 평문 경로
    (`bin/issue-new --now`, 이슈 #768). attach 와 같은 계약(헤더 토큰·평문·
    본문 없음). `parse_issue_path` 허용목록에 "spawn" 이 있어야 여기까지 온다."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "spawn"


def is_file_upload(path):
    """POST /issues/<id>/file — multipart 파일 업로드(이슈 #70 4항). 본문이
    폼(urlencoded)이 아니라 리포트 업로드처럼 파싱 전에 갈라진다."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "file"


def is_sessionchat_send(path):
    """POST /issues/<id>/sessionchat — 세션 대화 보내기(이슈 #769). 이미지가 실려
    multipart 라 첨부 업로드처럼 폼 파싱 전에 갈라진다."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "sessionchat"


_RELAY_NOW_RE = re.compile(r"/issues/(\d{1,9})/relay-now")


def is_relay_now(path):
    """POST /issues/<id>/relay-now — 새 세션으로 넘어가기(이슈 #20300). 작성 줄 글·첨부가 실려 multipart 다. 숫자는 ASCII 만."""
    m = _RELAY_NOW_RE.fullmatch(path or "")
    return bool(m) and m.group(1).isascii()


_SC_MARK_RE = re.compile(r"/issues/(\d{1,9})/sessionchat/mark")


def sessionchat_mark_iid(path):
    """POST /issues/<id>/sessionchat/mark(이슈 #1181) → 이슈 번호, 아니면 None. 4 세그먼트라
    `parse_issue_path` 허용목록 밖이고(그쪽은 None 을 낸다) 여기 정규식 하나가 받는다. 숫자는 ASCII 만."""
    m = _SC_MARK_RE.fullmatch(path or "")
    return int(m.group(1)) if m and m.group(1).isascii() else None


# 조작 이름은 가리지 않는다 — 한두 마디면 이 라우트가 받고 없는 조작은 `sessionacts.act` 가 JSON 404 로 답한다(옛 사슬의 HTML 로
# 새지 않게, `test_route_error_shape`). `mark` 는 마킹 라우트, `voice` 하나는 녹음 올리기 라우트 몫이라 뺀다 — 술어 라우트는 겹치면
# 안 된다(`routes.AmbiguousRoute`). `voice/<동작>` 은 이 라우트다
_SC_OP_RE = re.compile(r"/issues/(\d{1,9})/sessionchat/([^/]+(?:/[^/]+)?)")


_SC_MOVE_RE = re.compile(r"/issues/(\d{1,9})/sessionchat/mine/move")


def sessionchat_move_iid(path):
    """POST /issues/<id>/sessionchat/mine/move(이슈 #20705, 다른 대화로 보내기) → 이슈 번호, 아니면 None. 새 파일이 실릴 수 있어
    다른 조작과 달리 multipart 도 받고 상한이 보내기와 같다. 숫자는 ASCII 만."""
    m = _SC_MOVE_RE.fullmatch(path or "")
    return int(m.group(1)) if m and m.group(1).isascii() else None


def is_sessionchat_move(path):
    return sessionchat_move_iid(path) is not None


def sessionchat_op(path):
    """POST /issues/<id>/sessionchat/<op>(이슈 #2112 판 2) → `(이슈 번호, 조작)`, 아니면 None. 4~5 세그먼트라
    `parse_issue_path` 허용목록 밖이다(`sessionchat_mark_iid` 와 같은 자리). 숫자는 ASCII 만."""
    m = _SC_OP_RE.fullmatch(path or "")
    return (int(m.group(1)), m.group(2)) if m and m.group(1).isascii() and m.group(2) not in ("mark", "mine/move", "voice") else None


_SC_VOICE_RE = re.compile(r"/issues/(\d{1,9})/sessionchat/voice(?:/(\d{1,15}))?")


def sessionchat_voice_ids(path):
    """`/issues/<id>/sessionchat/voice`(올리기, 이슈 #20346)와 `…/voice/<행 id>`(소리) → `(이슈 번호, 행 id | None)`, 아니면 None. 숫자는
    ASCII 만."""
    m = _SC_VOICE_RE.fullmatch(path or "")
    return (int(m.group(1)), int(m.group(2)) if m.group(2) else None) if m and path.isascii() else None


def is_sessionchat_voice(path):
    """POST /issues/<id>/sessionchat/voice — 녹음 올리기. 본문은 multipart(소리는 `audio`), 응답은 JSON 이다."""
    return (sessionchat_voice_ids(path) or (0, 0))[1] is None


def is_sessionchat_op(path):
    """POST /issues/<id>/sessionchat/<조작> — 패널 조작 여덟(설계 5.10·이슈 #20061, `sessionacts.OPS`)과 그 밖의 한두 마디(없는 조작 — JSON
    404). 본문은 `token=…&sid=…` urlencoded 폼이고 응답은 JSON 이다."""
    return sessionchat_op(path) is not None


_TALK_OP_RE = re.compile(r"/issues/(\d{1,9})/talk/(pin|model|model-undo)")


def talk_op(path):
    """POST /issues/<id>/talk/<op>(이슈 #20061, 대화 ⋮ 메뉴) → `(이슈 번호, 조작)`, 아니면 None. 4 세그먼트라
    `parse_issue_path` 허용목록 밖이다(`sessionchat_op` 과 같은 자리). 숫자는 ASCII 만."""
    m = _TALK_OP_RE.fullmatch(path or "")
    return (int(m.group(1)), m.group(2)) if m and m.group(1).isascii() else None


def is_talk_op(path):
    """POST /issues/<id>/talk/<pin|model|model-undo> — 고정·다음 회차 모델·되돌리기(`talkacts.OPS`). 본문은
    `token=…` urlencoded 폼이고 응답은 JSON 이다."""
    return talk_op(path) is not None


def talk_act(iid, op, fields):
    """POST /issues/<id>/talk/<op> 본문 처리(이슈 #20061) — 토큰 검증은 라우트가 이미 했다. 몸통은 `talkacts.act` 하나다."""
    registry, _why = _registry_or_none()
    conn = tracker.connect()
    try:
        return talkacts.act(conn, iid, op, fields, registry=registry)
    finally:
        conn.close()


_TALK_SEEN_RE = re.compile(r"/issues/(\d{1,9})/talk/seen")


def talk_seen(path):
    """POST /issues/<id>/talk/seen(이슈 #20173) → 이슈 번호, 아니면 None. 숫자는 ASCII 만(`talk_op` 과 같다)."""
    m = _TALK_SEEN_RE.fullmatch(path or "")
    return int(m.group(1)) if m and m.group(1).isascii() else None


def is_talk_seen(path):
    """POST /issues/<id>/talk/seen — 대화 면이 15초마다 보내는 「보는 중」 신호(`viewing.mark`). 본문은 `token=…` 폼이다."""
    return talk_seen(path) is not None


_PAIR_SEEN_RE = re.compile(r"/issues/([0-9]{1,9})/talk/pair-seen")


def is_pair_seen(path):
    """POST /issues/<id>/talk/pair-seen(이슈 #20883) — 내 글의 답을 봤다(`talkpair.mark_seen`). 본문은 `token`·`mid`·`key` 폼이다."""
    return bool(_PAIR_SEEN_RE.fullmatch(path or ""))


_TALK_DRAFT_RE = re.compile(r"/issues/([0-9]{1,9})/talk/draft(?:/(file|move))?")
_TALK_DRAFT_FILE_RE = re.compile(r"/issues/([0-9]{1,9})/talk/draft/file/(d[0-9a-f]{16})")


def talk_draft_op(path):
    """`/issues/<id>/talk/draft[/file|/move]`(이슈 #20783) → `(이슈 번호, "" | "file" | "move")`, 아니면 None."""
    m = _TALK_DRAFT_RE.fullmatch(path or "")
    return (int(m[1]), m[2] or "") if m else None


def is_talk_draft(path):
    """쓰던 글 읽기와 기다리기(GET), 쓰기(POST)."""
    return (talk_draft_op(path) or (0, None))[1] == ""


def is_talk_draft_upload(path):
    """POST …/talk/draft/file — 쓰던 글의 첨부 하나를 미리 올린다."""
    return (talk_draft_op(path) or (0, None))[1] == "file"


def is_talk_draft_move(path):
    """POST …/talk/draft/move — 닫힌 임시 조수의 쓰던 글을 조수로 옮긴다."""
    return (talk_draft_op(path) or (0, None))[1] == "move"


def is_talk_draft_file(path):
    """GET …/talk/draft/file/<d…> — 미리 올린 첨부."""
    return _TALK_DRAFT_FILE_RE.fullmatch(path or "") is not None


def _drafted(iid, fields, files, run, name="img"):
    """글 칸의 글이 나가는 길의 몸통 `run(fields, files)` 을 쓰던 글의 열쇠로 감싼다(`talkdraft.sending`) → (코드, 답)."""
    with talkdraft.sending(iid, fields, files, name) as s:
        got = s.refused or s.done(*run(s.fields, s.files))
    talkdraft.tidy()                                 # 잇기를 끄면 쓰는 요청이 없다 — 기한 지우기는 여기서도 돈다
    return got


_ACCEPT_RE = re.compile(r"/issues/(\d{1,9})/decisions/accept-proposals")


def accept_proposals_iid(path):
    """POST /issues/<id>/decisions/accept-proposals(이슈 #1326) → 이슈 번호, 아니면 None. 4 세그먼트라
    `parse_issue_path` 허용목록 밖이다(`sessionchat_mark_iid` 와 같은 자리). 숫자는 ASCII 만."""
    m = _ACCEPT_RE.fullmatch(path or "")
    return int(m.group(1)) if m and m.group(1).isascii() else None


def is_accept_proposals(path):
    """POST /issues/<id>/decisions/accept-proposals — 「제안대로 n건 보내기」(이슈 #1326, 구현 계약). 화면의 폼·fetch 는
    urlencoded, 화면이 가려질 때의 `sendBeacon(FormData)` 는 multipart 로 온다 — 둘 다 토큰은 본문 필드다."""
    return accept_proposals_iid(path) is not None


_ANSWERS_RE = re.compile(r"/issues/(\d{1,9})/decisions/answers")


def answers_iid(path):
    """POST /issues/<id>/decisions/answers(이슈 #20056) → 이슈 번호, 아니면 None. `accept_proposals_iid` 와 같은 자리다."""
    m = _ANSWERS_RE.fullmatch(path or "")
    return int(m.group(1)) if m and m.group(1).isascii() else None


def is_answers(path):
    """POST /issues/<id>/decisions/answers — 고른 답 여럿을 한 번에(`decisions.handle_answers`). 본문 꼴은
    `accept-proposals` 와 같다(urlencoded, 떠날 때의 beacon 은 multipart, 토큰은 본문 필드)."""
    return answers_iid(path) is not None


def is_sessionchat_mark(path):
    """POST /issues/<id>/sessionchat/mark — 마킹의 「이 이슈 세션에 보내기」(이슈 #1181). 본문은
    `/inbox/mark` 와 같은 `token=…&payload=<JSON>` 폼이고 응답은 JSON 이다."""
    return sessionchat_mark_iid(path) is not None


def is_project_file_upload(path):
    """POST /projects/<key>/file — 프로젝트 첨부 multipart(이슈 #240 1항).
    is_file_upload 와 같은 이유로 폼 파싱 전에 갈라진다."""
    key, action = projects.parse_project_path(path)
    return key is not None and action == "file"


def is_merge_call(path):
    """POST /issues/merge — 병합 세션이 부르는 CLI 평문 경로(`bin/issue-merge`,
    이슈 #70 3항). 본문(병합 이슈 body markdown)이 raw 라 handoff 와 같은
    계약(헤더 토큰·쿼리 파라미터)이다."""
    return path.rstrip("/") == "/issues/merge"


def is_handoff_call(path):
    """POST /issues/<id>/handoff — CLI(`bin/issue-followup`) 전용 평문 경로.
    close 와 같은 계약(헤더 토큰)에 더해 raw 본문(후속 이슈 body — 멀티라인
    markdown 이라 폼이 아니다, 브리프 업로드와 같은 이유)을 받는다."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "handoff"


def is_scope_call(path):
    """POST /issues/<id>/scope — 착수 세션이 이번 판 합격선을 박는 CLI 평문
    경로(`bin/issue-scope`, 이슈 #487). milestone 과 같은 계약(헤더 토큰 +
    raw 본문)."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "scope"


def is_req_check_call(path):
    """POST /issues/<id>/req-check — 받는 사람 점검 결과를 이슈 첨부로 남기는 CLI 평문 경로(`bin/req-check record`,
    이슈 #1975). scope 와 같은 계약(헤더 토큰 + raw 본문 — 본문이 점검 결과 JSON). ledger 와 같은 이유로
    `/api/issues/` 접두가 아니라 여기 둔다."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "req-check"


def is_ledger_call(path):
    """POST /issues/<id>/ledger — 조정자가 계획 원장을 쓰는 CLI 평문 경로(`bin/issue-ledger`,
    이슈 #841). scope 와 같은 계약(헤더 토큰 + raw 본문). spec 의 `/api/issues/<id>/ledger`
    는 `/api/issues/` 접두 라우트(`_post_api_issue`)가 숫자 아닌 꼬리를 404 로 끝내서 여기 둔다."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "ledger"


_SEC_OP_RE = re.compile(r"/secretary/(\d{1,9})/(give|pass|seen|fold)")


_SEC_TALK_RE = re.compile(r"/secretary/(\d{1,9})")     # 조수·임시 조수 대화(GET, 이슈 #20111 판 3)


def is_secretary_chat_op(path):
    """POST /secretary/<번호>/give·pass·seen·fold(이슈 #20111 판 3) → `(이슈 번호, 조작)`, 아니면 None. give·pass 는 조수 이슈,
    seen 은 조수나 임시 조수, fold 는 임시 조수 이슈 번호다."""
    m = _SEC_OP_RE.fullmatch(path)
    return (int(m[1]), m[2]) if m else None


def secretary_chat_op(sec, op, form):
    """`/secretary/<번호>/<op>` 본문 — `give` 는 기다리는 글을 임시 조수에게(`tempsec.give_waiting`), `pass` 는 떴는지 모르는
    임시 조수의 글을 조수 차례로(`tempsec.pass_back`), `seen` 은 그 대화를 보는 동안 새 줄이 왔다(열람을 적는다 — 「볼 것」이
    걷힌다, 시안 7절), `fold` 는 임시 조수에 맡긴 부탁을 접는다(`tempsec.fold`). 토큰은 라우트가 쟀다."""
    mid = ((form.get("mid") or [""])[0] or "").strip()
    conn = tracker.connect()
    try:
        if op == "give":
            return tempsec.give_waiting(conn, sec, mid)
        if op == "seen":
            if not secretary_board.is_chat(tracker.get(conn, sec)):
                return 404, {"ok": False, "error": f"#{sec} 는 {secretary_board.NAME} 대화가 아니다"}
            next_action.record_view(conn, sec, auth.acting_user())
            return 200, {"ok": True}
        if op == "fold":
            fcode, text = tempsec.fold(conn, sec)
            code, obj = fcode, ({"ok": True, "note": text} if fcode == 200 else {"ok": False, "error": text})
        else:
            code, obj = tempsec.pass_back(conn, sec, mid)
    finally:
        conn.close()
    invalidate_agents()                 # 끈 세션이 8초 캐시 뒤에 숨지 않게
    return code, obj


def secretary_repo(raw, ctype=""):
    """조수 시작 본문의 저장소 키(#20243) — JSON `{"repo": "<키>"}`(`ctype` 이 JSON 일 때)이거나 폼 칸 `repo`. 없거나 비면 None
    (기본 조수). 키 꼴은 `secretary.start` 가 잰다. JSON 이라 밝힌 본문이 깨졌거나 객체가 아니면 `ValueError` — 기본 조수로
    떨어지지 않게 부르는 쪽이 400 으로 거절한다."""
    if "json" in (ctype or "").lower():
        try:
            obj = json.loads(raw or "{}")
        except ValueError:
            raise ValueError("본문이 JSON 이 아니다 — 아무것도 만들지 않았다") from None
        if not isinstance(obj, dict):
            raise ValueError("본문이 JSON 객체가 아니다 — 아무것도 만들지 않았다")
        got = obj.get("repo")
        return str(got) if got not in (None, "") else None
    return (urllib.parse.parse_qs(raw or "").get("repo") or [None])[0] or None


def is_secretary_ledger_call(path):
    """POST /issues/<id>/secretary-ledger — 조수가 조수 원장을 쓰는 CLI 평문 경로(`bin/secretary-ledger`,
    이슈 #20111). ledger 와 같은 계약(헤더 토큰 + raw 본문)."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "secretary-ledger"


def is_milestone_call(path):
    """POST /issues/<id>/milestone — 이정표 once 세션이 부르는 CLI 평문 경로
    (`bin/issue-milestone`, 이슈 #107 5항). handoff 와 같은 계약(헤더 토큰 +
    raw markdown 본문)."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "milestone"


def is_pan_call(path):
    """POST /issues/<id>/pan?k=<판> — 판 장부의 판 상태를 바꾸는 CLI 평문 경로(`bin/issue-pan`, 이슈 #1779).
    milestone 과 같은 계약(헤더 토큰 + raw 본문 — 본문이 상태 값)."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "pan"


def is_dispose_call(path):
    """POST /issues/<id>/dispose — 판 밖 위임 처분 CLI 평문 경로(`bin/issue-dispose`, 이슈 #1963). 헤더 토큰 + raw
    본문(urlencoded 폼 — `disposition.handle_api` 가 푼다). 응답은 평문이다."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "dispose"


def is_approve_call(path):
    """POST /issues/<id>/approve — 이슈 조정자 자가 승인 CLI 평문 경로(`bin/coord-approve`, 이슈 #1963 판 3). dispose 와
    같은 계약(헤더 토큰 + raw urlencoded 본문 — `disposition.handle_approve_api` 가 푼다, 평문 응답)."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "approve"


def is_merge_request_call(path):
    """POST /issues/<id>/merge-request — 워크트리 세션이 머지 대기를 등록하는
    CLI 평문 경로(`bin/merge-request`, 이슈 #107 6항). close API 와 같은 계약
    (헤더 토큰·쿼리 파라미터·본문 없음)."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "merge-request"


MERGE_BUMP_RE = re.compile(r"/api/merge/(\d{1,9})/bump")


def is_merge_bump_call(path):
    """POST /api/merge/<id>/bump — 자동 차례 요청을 그 줄의 다음 차례로 당기는 CLI 경로(`bin/merge-bump`,
    이슈 #2362). 헤더 토큰·본문 없음·JSON 응답(`GET /api/merge` 와 같은 계약)."""
    return MERGE_BUMP_RE.fullmatch(path) is not None


def is_commit_call(path):
    """POST /issues/<id>/commits — 세션이 커밋을 박는 CLI 평문 경로
    (`bin/issue-commit`, 이슈 #139). 본문이 raw `git log` 출력이라 폼 파싱
    전에 갈라진다(브리프 업로드와 같은 이유)."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "commits"


def is_proof_ask_call(path):
    """POST /issues/<id>/proof-ask — 상자(API 세션)가 독립 확인을 청한다(이슈 #20731). 헤더 토큰, 본문은 JSON 이다."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "proof-ask"


def is_owner_hint_call(path):
    """POST /issues/<id>/owner-hint — 분류 제안 세션이 부르는 CLI 평문 경로
    (`bin/issue-owner-hint`, 이슈 #200). merge-request 와 같은 계약(헤더
    토큰·쿼리 파라미터·본문 없음)."""
    iid, action = parse_issue_path(path)
    return iid is not None and action == "owner-hint"


def is_brief_upload(path):
    """POST /projects/<key>/brief — CLI(`bin/project-brief set`) 전용 raw 본문.
    리포트 업로드와 같은 이유로 폼 파싱 전에 갈라진다(브리프 본문은 폼이 아니다)."""
    key, action = projects.parse_project_path(path)
    return key is not None and action == "brief"


# 라우트 표(이슈 #737) — 콘솔은 이 표를 **먼저** 보고, 못 찾으면 do_GET·_do_post 의
# 옛 if/elif 사슬이 그대로 받는다(폴백). 옮긴 라우트는 사슬에서 지운다 — 두 곳에
# 남기면 표가 늘 이겨서 사슬 쪽은 아무도 안 지나가는 죽은 코드가 된다. 행동이 안
# 바뀌었다는 증거는 tests/test_route_characterization.py 의 골든이다.
DEVICE_MAX_BODY = 2048
BAD_CODE_SEC = 0.5          # 틀린 등록 코드의 답을 늦추는 시간 — 횟수로 잠그지 않는다(아무나 틀린 코드로 등록을 막게 된다)


def _door_id(form):
    """폼의 기기 번호 — 숫자가 아니면 0(없는 번호)."""
    raw = (form.get("id") or [""])[0].strip()
    return int(raw) if raw.isascii() and raw.isdigit() and len(raw) < 10 else 0


def _device_here():
    """이 요청에 등록 화면이 있나 — 문이 설 수 있는 관제소의 직접 주소뿐이다(도메인 길은 팀 서버의 로그인이 지킨다)."""
    return devdoor.can_stand() and not config.request_is_relay()


def _door_form_path(path):
    """「등록한 기기」 카드의 폼 셋. 문이 설 수 없는 관제소에서는 맞지 않는다 — 없는 주소와 같은 답이 나간다."""
    return path in door_view.FORM_PATHS and devdoor.can_stand()


def _door_api_path(path):
    """문을 다루는 JSON 끝점(`/api/door/<동작>`). 위와 같이 설 수 있는 관제소에만 있다."""
    return (path.startswith(door_view.API_PREFIX) and path[len(door_view.API_PREFIX):] in door_view.API_ACTIONS
            and devdoor.can_stand())


GET_ROUTES = routes.Registry([
    # 바깥 도구 문(이슈 #20434 판 2) — 도구 토큰은 `tooldoor.handle` 이 첫 줄에서 잰다(표는 GET 의 auth 를 안 본다)
    routes.Route("GET", "prefix", tooldoor.PREFIX, "_tool_door_get", auth="tool", resp="json", name="/api/tool/<v>/<끝>"),
    # 새 이슈 창 조각(이슈 #20485 판 2 3-1) — `frag=1` 이면 폼 조각, 아니면 302 `/issues#new`. `/issues/` 하위라 CORE_SUBTREES 가 덮는다
    routes.Route("GET", "exact", newissue.PATH, "_get_issue_new", resp="html", name="/issues/new"),
    # 대화(이슈 #20544) — 목록과 새 대화 `/talk`, 목록 조각 `/talk/list`, 대화 하나 `/talk/<번호>`. 하위는 CORE_SUBTREES 가 덮는다
    routes.Route("GET", "exact", plainpage.PATH, "_get_plain", resp="html", name="/talk"),
    routes.Route("GET", "exact", plainpage.LIST_PATH, "_get_plain_list", resp="html", name="/talk/list"),
    routes.Route("GET", "pred", plaindiff.is_panel_path, "_get_plain_panel", resp="html", name="/talk/<id>/<판>"),
    routes.Route("GET", "pred", plainpage.ITEM_RE.fullmatch, "_get_plain_item", resp="html", name="/talk/<id>"),
    # 다른 대화로 보낼 곳(이슈 #20705) — 읽기만 한다
    routes.Route("GET", "exact", "/talk/dests", "_get_talk_dests", resp="json", name="/talk/dests"),
    # 쓰던 글과 미리 올린 첨부(이슈 #20783) — 읽기만 한다. 쓰는 길은 아래 POST 표에 있다
    routes.Route("GET", "pred", is_talk_draft, "_get_talk_draft", resp="json", name="/issues/<id>/talk/draft"),
    routes.Route("GET", "pred", is_talk_draft_file, "_get_talk_draft_file", resp="html", name="/issues/<id>/talk/draft/file/d0123456789abcdef"),
    # 폰 공유로 온 파일을 넣을 자리 고르기(이슈 #20652). 하위는 CORE_SUBTREES 가 덮는다 — 파일 주소(`/app/share/file/…`)는 앱이 가로채고 여기는 404 다
    routes.Route("GET", "exact", share_page.PATH, "_get_share", resp="html", name=share_page.PATH),
    routes.Route("GET", "exact", share_page.LIST_PATH, "_get_share", resp="html", name=share_page.LIST_PATH),
    routes.Route("GET", "exact", share_page.OK_PATH, "_get_share_ok", resp="json", name=share_page.OK_PATH),
    routes.Route("GET", "exact", photonote.MEETS_PATH, "_get_share_meets", resp="html", name=photonote.MEETS_PATH),
    # 여기서 묻기(이슈 #20628) — 물은 글과 답이 나가므로 GET 도 헤더 토큰을 핸들러가 잰다. 하위는 CORE_SUBTREES 가 덮는다
    routes.Route("GET", "exact", "/here/list", "_get_here", auth="header", resp="json", name="/here/list"),
    routes.Route("GET", "exact", "/here/names", "_get_here", auth="header", resp="json", name="/here/names"),
    routes.Route("GET", "pred", herask_run.ID_RE.fullmatch, "_get_here", auth="header", resp="json", name="/here/<id>"),
    # 통화(이슈 #20871, `calldoor`) — 오간 말이 나가므로 GET 도 헤더 토큰을 핸들러가 잰다. 하위는 CORE_SUBTREES 가 덮는다
    routes.Route("GET", "exact", "/call/now", "_get_call", auth="header", resp="json", name="/call/now"),
    routes.Route("GET", "exact", "/call/words", "_get_call", auth="header", resp="json", name="/call/words"),
    routes.Route("GET", "pred", calldoor.DOWN_RE.fullmatch, "_get_call", auth="header", resp="json", name="/call/down/<cid>"),
    # 터미널 화면(이슈 #20898, `term_view`) — 꺼져 있거나 표나 손님이면 404 다
    routes.Route("GET", "exact", term_view.PATH, "_get_term", resp="html", name=term_view.PATH),
    # 터미널의 화면 글(이슈 #20898, `termdoor`) — 헤더 토큰은 핸들러가 잰다
    routes.Route("GET", "pred", termdoor.DOWN_RE.fullmatch, "_get_term_down", auth="header", resp="json", name="/term/down/<채널>"),
    # 기기 등록(이슈 #20757) — 문이 등록 없이 여는 주소다. 문이 설 수 없는 관제소와 도메인 길에는 없는 주소다
    routes.Route("GET", "exact", door_page.PATH, "_get_device", resp="html", name=door_page.PATH),
    # 비밀값 넣는 화면(이슈 #20726)
    routes.Route("GET", "pred", secret_page.PATH_RE.fullmatch, "_get_secret", resp="html", name="/secret/<id>"),
    # 확인자 띄우기 화면(이슈 #20731)
    routes.Route("GET", "pred", proof_page.PATH_RE.fullmatch, "_get_proof_ask", resp="html", name="/proof-ask/<id>"),
    # 상자가 청한 확인의 결과와 캡처(이슈 #20731) — 중계만 부른다. 그 이슈에 묶인 세션의 머리가 있어야 한다
    routes.Route("GET", "pred", proof_page.TOLD_RE.fullmatch, "_get_proof_told", auth="header", resp="json", name="/issues/<id>/proof-ask"),
])

# 본문을 읽기 **전에** 갈리는 POST 16갈래(이슈 #737). 넷째 칸은 Handler 메서드
# 이름이고, 행끼리는 메타 네 칸만 다르다:
#   auth  header — `X-Watchdog-Token` 헤더(CLI·fetch). 표(`_run_post_route`)가
#                  핸들러 **앞에서** 재고, 403 은 resp 형식으로 낸다.
#         field  — multipart 필드 `token`. 본문을 읽어야 보이므로 핸들러가 잰다.
#   body  none(쿼리 파라미터만) · form(urlencoded) · raw(파일·markdown·git log)
#         · multipart — 폼 파싱(parse_qs)에 넣으면 안 되는 본문이라 여기서 갈린다.
#   max_bytes  None 이면 MAX_POST_BYTES. 413 은 라우팅 **앞**에서 post_max_bytes 가
#              이 칸을 읽어 가른다. 다른 모듈 상수가 SOT 인 값은 `lambda:` 로 둔다 —
#              import 시점에 얼리면 그 상수를 바꿔도(테스트 monkeypatch 포함) 문턱이
#              안 따라간다. 옛 post_max_bytes 는 호출 시점에 읽었다.
#   resp  이 라우트가 내는 응답 형식(html·plain·json). 403·413 도 이 칸 하나로
#         고른다(`Handler._send_error`) — 같은 라우트의 403 은 평문·413 은 HTML
#         로 갈리던 어긋남(#737 발견 7)이 이 칸을 안 거쳐서 생겼다. CLI 가 부르는
#         라우트는 plain, /api/ 는 json, 브라우저 폼은 html 이다.
# 술어끼리는 서로 배타다(액션 이름이 다르다) — 둘이 겹치면 resolve 가 던진다.
POST_ROUTES = routes.Registry([
    # 터미널의 글(이슈 #20898, `termdoor`) — 본문은 브라우저가 잠근 바이트다
    routes.Route("POST", "exact", termdoor.OPEN_PATH, "_post_term_open", auth="header", body="json", resp="json", max_bytes=2 * 1024),
    routes.Route("POST", "pred", termdoor.UP_RE.fullmatch, "_post_term_up", auth="header", body="raw", resp="json",
                 max_bytes=termdoor.UP_MAX, name="/term/up/<채널>"),
    # 통화(이슈 #20871, `calldoor`)
    routes.Route("POST", "exact", "/call/start", "_post_call_start", auth="header", body="json", resp="json", name="/call/start"),
    routes.Route("POST", "pred", calldoor.UP_RE.fullmatch, "_post_call_up", auth="header", body="raw", resp="json",
                 max_bytes=calldoor.PART_MAX, name="/call/up/<cid>/<seq>"),
    routes.Route("POST", "pred", calldoor.ACT_RE.fullmatch, "_post_call_act", auth="header", body="json", resp="json",
                 name="/call/act/<cid>"),
    # 기기 등록(이슈 #20757) — 코드나 폼 토큰을 핸들러가 잰다. 문이 설 수 없는 곳에서는 없는 주소라 상한도 여느 없는 주소와 같다
    routes.Route("POST", "exact", door_page.PATH, "_post_device", auth="field", body="form", resp="html",
                 max_bytes=lambda: DEVICE_MAX_BODY if _device_here() else MAX_POST_BYTES, name=door_page.PATH),
    # 리포트는 percent-encoding 을 거치지 않는 raw 본문이라 상한이 곧 파일
    # 크기다(실측 57KB~411KB). issue_report 가 값의 SOT.
    routes.Route("POST", "pred", is_report_upload, "_post_report_upload",
                 auth="header", body="raw", resp="plain",
                 max_bytes=issue_report.max_upload_bytes,
                 name="/issues/<id>/report"),
    routes.Route("POST", "pred", is_close_call, "_post_close",
                 auth="header", body="none", resp="plain",
                 name="/issues/<id>/close"),
    routes.Route("POST", "pred", is_attach_call, "_post_attach",
                 auth="header", body="none", resp="plain",
                 name="/issues/<id>/attach"),
    routes.Route("POST", "pred", is_spawn_call, "_post_spawn",
                 auth="header", body="none", resp="plain",
                 name="/issues/<id>/spawn"),
    routes.Route("POST", "pred", is_handoff_call, "_post_handoff",
                 auth="header", body="raw", resp="plain",
                 name="/issues/<id>/handoff"),
    routes.Route("POST", "pred", is_scope_call, "_post_scope",
                 auth="header", body="raw", resp="plain",
                 name="/issues/<id>/scope"),
    routes.Route("POST", "pred", is_req_check_call, "_post_req_check",
                 auth="header", body="raw", resp="plain",
                 max_bytes=lambda: requirement.CHECK_MAX_BYTES,
                 name="/issues/<id>/req-check"),
    routes.Route("POST", "pred", is_ledger_call, "_post_ledger",
                 auth="header", body="raw", resp="plain",
                 name="/issues/<id>/ledger"),
    routes.Route("POST", "pred", is_secretary_ledger_call, "_post_secretary_ledger",
                 auth="header", body="raw", resp="plain",
                 name="/issues/<id>/secretary-ledger"),
    routes.Route("POST", "pred", is_milestone_call, "_post_milestone",
                 auth="header", body="raw", resp="plain",
                 name="/issues/<id>/milestone"),
    routes.Route("POST", "pred", is_pan_call, "_post_pan",
                 auth="header", body="raw", resp="plain",
                 name="/issues/<id>/pan"),
    routes.Route("POST", "pred", is_dispose_call, "_post_dispose",
                 auth="header", body="raw", resp="plain",
                 name="/issues/<id>/dispose"),
    routes.Route("POST", "pred", is_approve_call, "_post_approve",
                 auth="header", body="raw", resp="plain",
                 name="/issues/<id>/approve"),
    # JSON API 부분 갱신(이슈 #189 6항, bin/issue set) — 본문은 CLI 가 urlencode
    # 한 폼이지만 헤더 토큰이라 폼 사슬이 아니라 여기서 갈린다.
    routes.Route("POST", "prefix", "/api/issues/", "_post_api_issue",
                 auth="header", body="form", resp="json",
                 name="/api/issues/<id>"),
    # 비밀값 꺼내기(이슈 #20726) — `bin/secret-run` 만 부른다. 값은 응답 본문에만 실린다
    routes.Route("POST", "exact", "/api/secret/take", "_post_api_secret_take",
                 auth="header", body="form", resp="json", name="/api/secret/take"),
    # 「지금 맞추기」(이슈 #2294 판 C 3.7) — `watchdog team sync` 가 부른다. 받기 스레드를 깨운다.
    routes.Route("POST", "exact", "/team/sync", "_post_team_sync",
                 auth="header", body="raw", resp="json", name="/team/sync"),
    # 기술지원 시작(이슈 #2022) — `bin/field-start` 가 부른다. 본문은 폼 인코딩 또는 JSON 이라 raw 로 받아 가른다.
    routes.Route("POST", "exact", fieldstart.API_PATH, "_post_api_field_start",
                 auth="header", body="raw", resp="json", name="/api/field/start"),
    # 내 도구 이어 붙이기 시작(이슈 #20434 판 4) — `bin/connect` 가 부른다. 본문은 폼 인코딩 또는 JSON(`folder`)이라 raw 로 받아 가른다.
    routes.Route("POST", "exact", connectstart.API_PATH, "_post_api_connect_start",
                 auth="header", body="raw", resp="json", name="/api/connect/start"),
    # 조수 시작(이슈 #20111) — `bin/secretary-start` 가 부른다. 받는 칸은 `repo` 하나(폼 본문이나 JSON, #20243).
    routes.Route("POST", "exact", secretary.API_PATH, "_post_api_secretary_start",
                 auth="header", body="raw", resp="json", name="/api/secretary/start"),
    # handoff-relay 인계 허가·잠금(이슈 #841 spec 9.3) — relay 가 bin/relay-guard 로 부른다.
    # 이름은 ASCII 다 — test_route_error_shape 가 이름을 요청 경로로 쓴다.
    # 세션 알림(이슈 #1153) — `bin/notify` 가 먼저 여기로 부탁하고, 못 닿으면 같은 프로세스로 보낸다.
    routes.Route("POST", "exact", "/api/notify", "_post_api_notify",
                 auth="header", body="form", resp="json", name="/api/notify"),
    # 권한 요청 폰 답(이슈 #1992) — 세션 훅(`perm-ask.py`)이 요청을 만들고 마감에 닫는다. 답하기(`/perm/<키>/answer`)는 키가 자격이라 표 밖 갈래다.
    routes.Route("POST", "exact", "/api/perm", "_post_api_perm",
                 auth="header", body="json", resp="json", max_bytes=permask.MAX_BODY_BYTES,
                 name="/api/perm"),
    routes.Route("POST", "pred", permask.is_expire_call, "_post_api_perm_expire",
                 auth="header", body="none", resp="json", name="/api/perm/<id>/expire"),
    # 그 도구 호출이 이미 끝났다(이슈 #2112·#20020) — 훅이 행을 조용히 닫는다. 본문은 비거나 까닭 JSON 이다.
    routes.Route("POST", "pred", permask.is_terminal_call, "_post_api_perm_terminal",
                 auth="header", body="json", resp="json", max_bytes=permask.TERM_BODY_BYTES,
                 name="/api/perm/<id>/terminal"),
    # 저장소 등록(이슈 #1153) — `bin/repo` 가 부른다. 본문은 urlencode 폼, 응답 JSON.
    routes.Route("POST", "prefix", "/api/repos/", "_post_api_repos",
                 auth="header", body="form", resp="json", name="/api/repos/<action>"),
    # 보여 줄 폴더·파일·포트 등록(이슈 #20059 판 2) — `bin/show` 가 부른다. 본문은 urlencode 폼, 응답 JSON.
    routes.Route("POST", "prefix", "/api/show/", "_post_api_show",
                 auth="header", body="form", resp="json", name="/api/show/<action>"),
    # 여기서 묻기(이슈 #20628) — 답은 NDJSON 흐름이다. 끊기는 본문이 없다
    # 공유로 넣은 글이 나간 기록(이슈 #20652)
    routes.Route("POST", "exact", share_page.SENT_PATH, "_post_share_sent",
                 auth="header", body="json", resp="json", max_bytes=1024, name=share_page.SENT_PATH),
    # 브라우저가 올리는 사진(이슈 #20792) — 한 장의 날 바이트와 「넣기」. 화면 토큰 머리
    routes.Route("POST", "pred", photonote.SHOT_RE.fullmatch, "_post_photo_shot",
                 auth="header", body="raw", resp="json", max_bytes=lambda: photonote.SHOT_MAX, name="/app/share/photo/<pid>/<n>"),
    routes.Route("POST", "pred", photonote.COMMIT_RE.fullmatch, "_post_photo_commit",
                 auth="header", body="json", resp="json", max_bytes=photonote.COMMIT_MAX, name="/app/share/photo/<pid>"),
    routes.Route("POST", "exact", "/here/ask", "_post_here_ask", auth="header", body="json", resp="json", name="/here/ask"),
    routes.Route("POST", "pred", herask_run.STOP_RE.fullmatch, "_post_here_stop",
                 auth="header", body="none", resp="json", name="/here/<id>/stop"),
    # 바깥 도구 문(이슈 #20434 판 2) — `Authorization: Bearer` 도구 토큰을 `tooldoor.handle` 이 잰다(표의 `header` 재기는 안 탄다).
    # 본문 상한은 읽기 전에 413(`post_max_bytes`) 으로 가른다
    routes.Route("POST", "prefix", tooldoor.PREFIX, "_tool_door_post",
                 auth="tool", body="json", resp="json", max_bytes=lambda: tooldoor.MAX_BODY, name="/api/tool/<v>/<끝>"),
    # 모바일 앱 폰 잇기(이슈 #20594) — 코드는 화면이 받는다(화면 토큰 머리). 나머지는 앱 토큰 머리 `X-WD-App-Token` 을 `appdoor.handle` 이 잰다.
    # 플러그인 POST 는 폼 토큰을 강제해 앱 토큰 문이 될 수 없으니 핵심 라우트다. 사외 길(중계)에서도 받는다 — 중계는 이 머리를 남긴다. 폰 파일 끝
    # (`files/`)만은 사외 길이면 403 `relay` 다 — 파일 이름은 팀 서버를 거치지 않는다(이슈 #20704)
    routes.Route("POST", "exact", "/api/app/code", "_post_api_app_code",
                 auth="header", body="none", resp="json", name="/api/app/code"),
    routes.Route("POST", "exact", "/api/app/qr", "_post_api_app_qr",
                 auth="header", body="none", resp="json", name="/api/app/qr"),
    # 「시험 알림」 둘(이슈 #20775) — 화면 토큰 머리, 본문 `{"id": n}`. 아래 앱 문 접두보다 먼저 맞아야 한다
    routes.Route("POST", "exact", "/api/app/test", "_post_api_app_test",
                 auth="header", body="json", resp="json", max_bytes=1024, name="/api/app/test"),
    routes.Route("POST", "exact", "/api/app/test/got", "_post_api_app_test_got",
                 auth="header", body="json", resp="json", max_bytes=1024, name="/api/app/test/got"),
    # 녹음 조각(판 3) — 날 바이트라 아래 접두 행(16KB)보다 먼저 맞는 정확 주소다. 토큰은 같은 `appdoor.handle` 이 잰다
    routes.Route("POST", "exact", "/api/app/rec/part", "_app_door_post",
                 auth="tool", body="raw", resp="json", max_bytes=lambda: appdoor.PART_MAX, name="/api/app/rec/part"),
    # 사진 조각(이슈 #20792) — 녹음 조각과 같은 까닭의 정확 주소다
    routes.Route("POST", "exact", "/api/app/photo/part", "_app_door_post",
                 auth="tool", body="raw", resp="json", max_bytes=lambda: appdoor.PART_MAX, name="/api/app/photo/part"),
    # 폰 파일 끝 셋(이슈 #20704) — 셋 다 16KB 를 넘을 수 있어 정확 주소로 상한만 따로 준다
    routes.Route("POST", "exact", "/api/app/files/beat", "_app_door_post",
                 auth="tool", body="json", resp="json", max_bytes=lambda: appdoor.FILES_BEAT_MAX_BODY, name="/api/app/files/beat"),
    routes.Route("POST", "exact", "/api/app/files/list", "_app_door_post",
                 auth="tool", body="json", resp="json", max_bytes=lambda: appdoor.FILES_MAX_BODY, name="/api/app/files/list"),
    routes.Route("POST", "exact", "/api/app/files/done", "_app_door_post",
                 auth="tool", body="json", resp="json", max_bytes=lambda: appdoor.FILES_MAX_BODY, name="/api/app/files/done"),
    routes.Route("POST", "prefix", appdoor.PREFIX, "_app_door_post",
                 auth="tool", body="json", resp="json", max_bytes=lambda: appdoor.MAX_BODY, name="/api/app/<끝>"),
    # 도구 토큰 관리(이슈 #20434 판 2) — `bin/` 도구와 설정 화면이 부른다(add·list·off). 공유 토큰 머리, 본문은 urlencode 폼, 응답 JSON
    routes.Route("POST", "prefix", "/api/tooltoken/", "_post_api_tooltoken",
                 auth="header", body="form", resp="json", name="/api/tooltoken/<action>"),
    # PC 등록부(이슈 #20228 판 2) — `bin/pc` 가 부른다(list·off·on). 본문은 urlencode 폼, 응답 JSON. PC 길은 라우트 여덟 — 이 접두 하나,
    # 설정 폼 다섯(아래 `FORM_PATHS`), 값 GET(`pc_view.DATA_PATH`), 화면 GET(`pc_view.PATH`, Task 8).
    routes.Route("POST", "prefix", "/api/pcs/", "_post_api_pcs",
                 auth="header", body="form", resp="json", name="/api/pcs/<action>"),
    # 저장소의 집(다른 PC 의 머지 워커)이 부른다(이슈 #20676) — 남의 브랜치를 받아 집으로 보낸다. 본문은 urlencode 폼, 응답 JSON
    routes.Route("POST", "prefix", "/api/gather/", "_post_api_gather",
                 auth="header", body="form", resp="json", name="/api/gather/<action>"),
    routes.Route("POST", "prefix", "/api/guard/", "_post_api_guard",
                 auth="header", body="none", resp="json",
                 name="/api/guard/relay"),
    # 조정자(이슈 #841) — deliver·call(+launch·handover). 본문 없음(쿼리), 응답 JSON.
    # 이름은 ASCII 다(위 guard 와 같은 이유).
    routes.Route("POST", "prefix", "/api/coord/", "_post_api_coord",
                 auth="header", body="none", resp="json",
                 name="/api/coord/<action>"),
    # 이슈 관리인(이슈 #914) — sheet·행동 일곱·done. 본문은 urlencode 폼(`bin/steward`), 응답
    # JSON. 출처 `steward` 는 이 라우트 안에서 `steward.act` 가 검사를 통과시킨 뒤에만 심는다
    # (헤더로는 `cli` 까지만 — `_req_src`). 이름은 ASCII 다(위 guard 와 같은 이유).
    routes.Route("POST", "prefix", "/api/steward/", "_post_api_steward",
                 auth="header", body="form", resp="json",
                 name="/api/steward/<action>"),
    # 고객 화면의 고치기와 끝내기(이슈 #20796) — 답은 늘 JSON, 스크립트 없이 고객을 뺀 때만 목록으로 302
    routes.Route("POST", "exact", customer_page.PREFIX + "save", "_post_customer", auth="field", body="form", resp="json", name="/customers/save"),
    routes.Route("POST", "prefix", customer_page.PREFIX, "_post_customer", auth="field", body="form", resp="json", name="/customers/<id>/*"),
    routes.Route("POST", "pred", is_merge_request_call, "_post_merge_request",
                 auth="header", body="none", resp="plain",
                 name="/issues/<id>/merge-request"),
    # 머지 큐 당기기(이슈 #2362, `bin/merge-bump`) — 본문 없음, 응답 JSON. 화면 단추는 옛 `/merge/<id>/bump` 갈래다.
    routes.Route("POST", "pred", is_merge_bump_call, "_post_merge_bump",
                 auth="header", body="none", resp="json",
                 name="/api/merge/<id>/bump"),
    routes.Route("POST", "pred", is_proof_ask_call, "_post_proof_ask",
                 auth="header", body="json", resp="json", max_bytes=lambda: issues.PROOF_ASK_MAX,
                 name="/issues/<id>/proof-ask"),
    routes.Route("POST", "pred", is_owner_hint_call, "_post_owner_hint",
                 auth="header", body="none", resp="plain",
                 name="/issues/<id>/owner-hint"),
    routes.Route("POST", "pred", is_commit_call, "_post_commits",
                 auth="header", body="raw", resp="plain",
                 max_bytes=lambda: tracker.COMMIT_MAX * COMMIT_LINE_MAX_BYTES,
                 name="/issues/<id>/commits"),
    routes.Route("POST", "pred", is_brief_upload, "_post_brief",
                 auth="header", body="raw", resp="plain",
                 name="/projects/<key>/brief"),
    # 이슈 첨부는 **다중 선택**이라 상한이 제출 총량이다(이슈 #477 5항).
    # multipart 는 percent-encoding 부풀림이 없어 Content-Length 가 곧
    # 파일 바이트 합(+경계 오버헤드 수백 바이트)이다. issue_file 이 값의
    # SOT — 파일 하나 상한은 그쪽 handle_upload 가 따로 잰다.
    # 새 이슈(이슈 #2344 판 3, r1 점검 문항 7) — 한 라우트가 본문 꼴 둘을 받는다: 새 이슈 판의 multipart(글·첨부·띄우기 한 번
    # 길)와 빠른등록 폼·CLI `bin/issue-new` 의 urlencoded(종전 길 그대로). 핸들러가 Content-Type 으로 가른다. 상한은 multipart
    # 면 첨부 총량, urlencoded 면 종전 폼 상한이다 — `post_max_bytes` 가 Content-Type 까지 본다(`DUAL_BODY_POST`).
    routes.Route("POST", "exact", newissue.PATH, "_post_issue_new",
                 auth="field", body="multipart", resp="html",
                 max_bytes=lambda: issue_file.MAX_UPLOAD_BYTES,
                 name="/issues/new"),
    routes.Route("POST", "pred", is_file_upload, "_post_issue_file",
                 auth="field", body="multipart", resp="html",
                 max_bytes=lambda: issue_file.MAX_UPLOAD_BYTES,
                 name="/issues/<id>/file"),
    # 세션 대화는 `Accept: application/json` 이면 JSON 으로 답한다
    # (`_sessionchat_reply`) — resp 는 폼 제출(JS 없음) 쪽 형식이다.
    # 결정 답(이슈 #2394) — 그림이 실리면 multipart, 아니면 종전 urlencoded 다. 핸들러가 Content-Type 으로 가르고
    # 상한은 `post_max_bytes` 가 본문 꼴까지 본다(`_dual_body`). 되돌림·밀어두기는 종전 사슬(`/decisions/` 갈래)에 남는다.
    routes.Route("POST", "pred", decisions.is_answer_path, "_post_decision_answer",
                 auth="field", body="multipart", resp="html",
                 max_bytes=lambda: issue_file.MAX_UPLOAD_BYTES,
                 name="/decisions/<id>/answer"),
    # 비밀값 넣기·안 넣기·지우기(이슈 #20726) — 값은 본문의 글 칸 `value` 로만 온다
    routes.Route("POST", "pred", secret_page.PATH_RE.fullmatch, "_post_secret",
                 auth="field", body="multipart", resp="html", max_bytes=lambda: secret_page.MAX_BODY,
                 name="/secret/<id>"),
    # 확인자 띄우기와 안 띄우기(이슈 #20731)
    routes.Route("POST", "pred", proof_page.PATH_RE.fullmatch, "_post_proof_press", auth="field", body="form", resp="html", name="/proof-ask/<id>"),
    # 비밀값 문(이슈 #20765) — 미리 묻기(본문은 그 길에 보낼 것 그대로라 상한도 가장 큰 폼의 것이다), 「그대로 저장」, 값 카드 만들기
    routes.Route("POST", "exact", "/secret/check", "_post_secret_check", auth="field", body="multipart", resp="json",
                 max_bytes=lambda: issue_file.MAX_UPLOAD_BYTES, name="/secret/check"),
    routes.Route("POST", "exact", "/secret/allow", "_post_secret_allow", auth="field", body="form", resp="json", name="/secret/allow"),
    routes.Route("POST", "exact", "/secret/make", "_post_secret_make", auth="field", body="form", resp="html", name="/secret/make"),
    routes.Route("POST", "pred", is_sessionchat_send, "_post_sessionchat",
                 auth="field", body="multipart", resp="html",
                 max_bytes=lambda: SESSIONCHAT_MAX_POST_BYTES,
                 name="/issues/<id>/sessionchat"),
    # 새 세션으로 넘어가기(이슈 #20300) — 보내기와 같은 multipart 계약(토큰은 필드), JSON 응답.
    routes.Route("POST", "pred", is_relay_now, "_post_relay_now",
                 auth="field", body="multipart", resp="json",
                 max_bytes=lambda: SESSIONCHAT_MAX_POST_BYTES,
                 name="/issues/<id>/relay-now"),
    # 화면 마킹 담기(이슈 #1120, 자리 여럿 #20485 판 2) — 그림이 실리면 multipart, 없으면 종전 urlencoded. 상한은 `post_max_bytes` 가 본문 꼴로 가른다.
    routes.Route("POST", "exact", "/inbox/mark", "_post_inbox_mark",
                 auth="field", body="multipart", resp="json",
                 max_bytes=lambda: inbox.MARK_MAX_POST,
                 name="/inbox/mark"),
    # 마킹 「이 이슈 세션에 보내기」(이슈 #1181) — mark.js 의 폼(`/inbox/mark` 와 같은 꼴), JSON 응답.
    # 자리 여럿(이슈 #20485 판 2) — 오린 그림이 실리면 multipart, 없으면 종전 urlencoded(`_dual_body` 가 64KB 로 가른다).
    routes.Route("POST", "pred", is_sessionchat_mark, "_post_sessionchat_mark",
                 auth="field", body="multipart", resp="json",
                 max_bytes=lambda: inbox.MARK_MAX_POST,
                 name="/issues/<id>/sessionchat/mark"),
    # 팀원 콘솔의 보낼 마크 묶음(이슈 #20442) — 담기는 `/inbox/mark` 와 같은 폼(그림이 실리면 multipart, 없으면 urlencoded, 이슈 #20568), 조작은 폼이다.
    # 둘 다 폼 토큰, JSON 응답.
    routes.Route("POST", "exact", "/mark/add", "_post_mark_add",
                 auth="field", body="multipart", resp="json",
                 max_bytes=lambda: inbox.MARK_MAX_POST,
                 name="/mark/add"),
    routes.Route("POST", "exact", "/mark/op", "_post_mark_op",
                 auth="field", body="form", resp="json",
                 name="/mark/op"),
    # 음성 메시지 올리기(이슈 #20346) — 토큰은 필드, 본문 상한은 녹음 상한에 폼 몫을 더한 값, JSON 응답.
    routes.Route("POST", "pred", is_sessionchat_voice, "_post_sessionchat_voice",
                 auth="field", body="multipart", resp="json",
                 max_bytes=lambda: chatstt.MAX_BYTES + 64 * 1024,
                 name="/issues/<id>/sessionchat/voice"),
    # 세션 대화 조작 일곱(이슈 #2112 판 2) — 멈춤·멈춤 취소·끄기·카드 답·끄고 답 보내기·다시 보내기·거두기. 폼 토큰, JSON 응답.
    routes.Route("POST", "pred", is_sessionchat_op, "_post_sessionchat_op",
                 auth="field", body="form", resp="json",
                 name="/issues/<id>/sessionchat/<op>"),
    # 보낸 글이나 글 칸의 글을 다른 대화로(이슈 #20705) — 새 파일이 실리면 multipart, 아니면 urlencoded. 폼 토큰, JSON 응답.
    routes.Route("POST", "pred", is_sessionchat_move, "_post_sessionchat_move",
                 auth="field", body="multipart", resp="json",
                 max_bytes=lambda: SESSIONCHAT_MAX_POST_BYTES,
                 name="/issues/<id>/sessionchat/mine/move"),
    # 대화 ⋮ 메뉴의 고정·다음 회차 모델·되돌리기(이슈 #20061) — 폼 토큰, JSON 응답.
    routes.Route("POST", "pred", is_talk_op, "_post_talk_op",
                 auth="field", body="form", resp="json",
                 name="/issues/<id>/talk/<op>"),
    # 대화 면 「보는 중」 신호(이슈 #20173) — 폼 토큰, 빈 204. DB 를 안 쓴다(`viewing.mark`).
    routes.Route("POST", "pred", is_talk_seen, "_post_talk_seen",
                 auth="field", body="form", resp="plain",
                 name="/issues/<id>/talk/seen"),
    # 내 글의 답을 본 것(이슈 #20883) — 폼 토큰, JSON 응답.
    routes.Route("POST", "pred", is_pair_seen, "_post_pair_seen",
                 auth="field", body="form", resp="json",
                 name="/issues/<id>/talk/pair-seen"),
    # 쓰던 글과 첨부를 기기 사이에 잇기(이슈 #20783) — 폼 토큰, JSON 응답. 비밀값은 `talkdraft` 가 스스로 훑는다.
    routes.Route("POST", "pred", is_talk_draft, "_post_talk_draft",
                 auth="field", body="form", resp="json", max_bytes=TALK_DRAFT_MAX_POST_BYTES,
                 name="/issues/<id>/talk/draft"),
    routes.Route("POST", "pred", is_talk_draft_upload, "_post_talk_draft_file",
                 auth="field", body="multipart", resp="json", max_bytes=lambda: issue_file.MAX_FILE_BYTES + 64 * 1024,
                 name="/issues/<id>/talk/draft/file"),
    routes.Route("POST", "pred", is_talk_draft_move, "_post_talk_draft_move",
                 auth="field", body="form", resp="json", max_bytes=TALK_DRAFT_MAX_POST_BYTES,
                 name="/issues/<id>/talk/draft/move"),
    # 보는 저장소 고르기(이슈 #20179 판 4) — 폼 `repo`(낱말)·`token`, 빈 204 + `Set-Cookie`. DB 를 안 쓰고(읽기만) 감사 줄도 안 남긴다.
    routes.Route("POST", "exact", "/scope", "_post_repo_scope",
                 auth="field", body="form", resp="plain", max_bytes=4 * 1024, name="/scope"),
    # 규칙 화면의 맡기기(이슈 #20293 판 2) — 폼 토큰, JSON 응답. 이슈를 만들고 설정 `rules.fix_launch` 대로 띄운다.
    routes.Route("POST", "exact", rules_fix.PATH, "_post_rules_fix",
                 auth="field", body="form", resp="json", max_bytes=64 * 1024, name=rules_fix.PATH),
    # 「제안대로 n건 보내기」(이슈 #1326) — `Accept: application/json` 이면 결정별 성패 JSON, 아니면 303 으로 상세.
    routes.Route("POST", "pred", is_accept_proposals, "_post_accept_proposals",
                 auth="field", body="form", resp="html",
                 name="/issues/<id>/decisions/accept-proposals"),
    # 고른 답 여럿을 한 번에(이슈 #20056) — 응답은 위와 같은 꼴.
    routes.Route("POST", "pred", is_answers, "_post_decision_answers",
                 auth="field", body="form", resp="html", max_bytes=DECISION_ANSWERS_MAX_POST_BYTES,
                 name="/issues/<id>/decisions/answers"),
    # 기술지원 시작 화면 폼(이슈 #2022) — 띄웠거나 산 세션이 있으면 그 이슈 상세로 302, 그 밖은 알림 화면.
    routes.Route("POST", "exact", fieldstart.START_PATH, "_post_field_start",
                 auth="field", body="form", resp="html", name="/field/start"),
    # 내 도구 잇기 카드의 폼(이슈 #20434 판 4) — 띄웠거나 산 세션이 있으면 그 이슈 상세로 302, 그 밖은 알림 화면.
    routes.Route("POST", "exact", connectstart.PATH, "_post_connect_start",
                 auth="field", body="form", resp="html", name="/settings/connect"),
    # 조수 시작 화면 폼(이슈 #20111) — 응답은 위와 같은 꼴.
    routes.Route("POST", "exact", secretary.PAGE_PATH, "_post_secretary_start",
                 auth="field", body="form", resp="html", name="/secretary/start"),
    # 조수 대화의 들고 있는 글을 임시 조수에게·떴는지 모르는 임시 조수의 글을 조수에게(이슈 #20111 판 3) — 폼 토큰, JSON 응답.
    routes.Route("POST", "pred", is_secretary_chat_op, "_post_secretary_chat_op",
                 auth="field", body="form", resp="json", name="/secretary/<id>/<op>"),
    # 통합검색 「연 것」 기록(이슈 #1409 T6 — 계획 결정 8) — 창이 sendBeacon(FormData, multipart)으로, JS 대체 길은
    # urlencoded 로 보낸다. 세 표를 한 거래로 쓰고 `{"ok": true}`. 사람 칸은 `auth.acting_user()`(개인 모드 NULL).
    routes.Route("POST", "exact", "/search/open", "_post_search_open",
                 auth="field", body="form", resp="json", max_bytes=16 * 1024, name="/search/open"),
    # 키 사용 날(이슈 #2346) — `keys.js` 가 sendBeacon(FormData)으로 키 이름 하나를 보낸다. 사람·날·키마다 한 행
    # (`keyuse.record`, 같은 날 두 번째부터는 아무 일 없음). 사람 칸은 `auth.acting_user()`(개인 모드 0).
    routes.Route("POST", "exact", "/keys/used", "_post_keys_used",
                 auth="field", body="form", resp="json", max_bytes=4 * 1024, name="/keys/used"),
    # 저녁 한 장에서 본 것(이슈 #20794) — 화면이 행이 든 때 sendBeacon(FormData)으로 결정 번호들을 보낸다(`decisions.handle_seen`).
    routes.Route("POST", "exact", "/decisions/seen", "_post_decisions_seen",
                 auth="field", body="form", resp="json", max_bytes=16 * 1024, name="/decisions/seen"),
    # 「지금 받기」(이슈 #1374 — spec 5.3) — 받기가 끝날 때까지 기다린 뒤 303 으로 `back` + `fetched=`.
    routes.Route("POST", "exact", "/code/fetch", "_post_code_fetch",
                 auth="field", body="form", resp="html", name="/code/fetch"),
    # 저장소 점검(이슈 #20028) — 원격에서 받고 선언을 다시 잰다. `Accept: application/json` 이면 JSON, 아니면 302 로 그 저장소의 판.
    routes.Route("POST", "exact", repos_page.CHECK_PATH, "_post_repos_check",
                 auth="field", body="form", resp="html", max_bytes=4 * 1024, name="/repos/check"),
    # 업데이트 확인(이슈 #20310) — (B) 공개 설치는 공개 클론에서 받아 보고(20초 안), (A)·모름은 다시 읽기다. `Accept: application/json` 이면
    # JSON, 아니면 303 으로 `/update?checked=1`.
    routes.Route("POST", "exact", update_page.CHECK_PATH, "_post_update_check",
                 auth="field", body="form", resp="html", max_bytes=4 * 1024, name="/update/check"),
    # 저장소 더하기·묶기·끄고 켜기와 프로젝트 기본의 걸음(이슈 #20028) — `Accept: application/json` 이면 JSON, 아니면 그 걸음의 온전한 쪽이나
    # 302 다.
    *(routes.Route("POST", "exact", p, "_post_repos_step",
                   auth="field", body="form", resp="html", max_bytes=4 * 1024, name=p) for p in repos_steps.PATHS),
    # 보여 주는 화면의 「끄기」(이슈 #20059 판 4) — 칸 `key`, 303 으로 목록. `/show/` 아래는 `showroute` 가 먼저 받으므로 쓰지 않는다.
    routes.Route("POST", "exact", showpage.PATH, "_post_show_off",
                 auth="field", body="form", resp="html", name=showpage.PATH),
    # 이슈의 저장소 고르기(이슈 #20028 판 2) — `Accept: application/json` 이면 JSON, 아니면 302 로 그 이슈. 사외 길에서도 받는다.
    routes.Route("POST", "pred", repo_pick.is_pick_path, "_post_issue_repo",
                 auth="field", body="form", resp="html", max_bytes=4 * 1024, name="/issues/<id>/repo"),
    # 본 것 되돌리기·본 것으로 적기(이슈 #1374 — spec 5.4, 결정 89) — 303 으로 `back`.
    routes.Route("POST", "exact", "/code/seen/undo", "_post_code_seen",
                 auth="field", body="form", resp="html", name="/code/seen/undo"),
    routes.Route("POST", "exact", "/code/seen/mark", "_post_code_seen",
                 auth="field", body="form", resp="html", name="/code/seen/mark"),
    # 내 메뉴 저장(이슈 #1647 설계 6.8) — fetch 전용, 성공은 평문 ok·거절은 4xx + 이유 한 줄(`/issues/reorder` 의
    # 「상태코드 + 본문 ok」 계약).
    routes.Route("POST", "exact", mymenu_page.SAVE_PATH, "_post_my_menu_save",
                 auth="field", body="form", resp="plain", name="/settings/menu/save"),
    # 대화 면 ＋ 서랍 칸 차례 저장(이슈 #20071 결정 36) — 내 메뉴 저장과 같은 계약(폼 토큰, 평문 ok·4xx + 이유 한 줄). 사외 길에서도
    # 받는다(같은 출처 POST — 중계 문지기의 Referer 접두 검사를 탄다).
    # 새 대화(이슈 #20544, 설계서 4.2) — 글·첨부·폴더를 받아 대화를 만들고 세션을 띄운다. multipart, 폼 토큰, JSON 응답.
    routes.Route("POST", "exact", plainchat.NEW_PATH, "_post_talk_new",
                 auth="field", body="multipart", resp="json",
                 max_bytes=lambda: SESSIONCHAT_MAX_POST_BYTES,
                 name=plainchat.NEW_PATH),
    # 관제소 밖에서 연 세션에 번호 주기(이슈 #20544 판 2) — 칸 `sid`, 폼 토큰. 스크립트에는 JSON, 폼이면 303 으로 그 대화.
    routes.Route("POST", "exact", plainoutside.OPEN_PATH, "_post_talk_open",
                 auth="field", body="form", resp="json", max_bytes=4 * 1024, name=plainoutside.OPEN_PATH),
    # 한 대화의 동작(이슈 #20544) — 어떤 동작이 있나는 `plainchat.OPS` 가 정한다. 폼 토큰, JSON 응답. 본문은 이슈 본문까지 싣는다.
    routes.Route("POST", "pred", plainchat.is_file_op_path, "_post_plain_file_op",
                 auth="field", body="multipart", resp="json", max_bytes=lambda: SESSIONCHAT_MAX_POST_BYTES,
                 name=f"{plainchat.PATH}/<id>/<file-op>"),
    routes.Route("POST", "pred", plainchat.is_op_path, "_post_plain_op",
                 auth="field", body="form", resp="json", max_bytes=512 * 1024, name=f"{plainchat.PATH}/<id>/<op>"),
    # 폰 하단 끝 단추에 둘 것(이슈 #20544) — 그 단추를 길게 누르면 온다. 정확한 주소라 위 `/talk/<번호>/<동작>` 과 겹치지 않는다.
    routes.Route("POST", "exact", phoneslot.PATH, "_post_talk_slot",
                 auth="field", body="form", resp="json", name=phoneslot.PATH),
    routes.Route("POST", "exact", "/talk/drawer", "_post_talk_drawer",
                 auth="field", body="form", resp="plain", name="/talk/drawer"),
    # 사외 길 켜기·끄기(이슈 #2294 판 F 작업 8). 켜기는 사내 화면에서만(중계로 온 요청은 핸들러가 403), 끄기는 폼 토큰이나 헤더 토큰
    # (`bin/relay off`) 하나면 되고 중계로 온 요청도 받는다. 토큰은 핸들러가 잰다(필드 토큰도 헤더 토큰도 받으므로).
    routes.Route("POST", "exact", "/relay/on", "_post_relay_on",
                 auth="field", body="form", resp="html", max_bytes=16 * 1024, name="/relay/on"),
    routes.Route("POST", "exact", "/relay/off", "_post_relay_off",
                 auth="field", body="form", resp="plain", max_bytes=16 * 1024, name="/relay/off"),
    # PC 등록 카드의 동작(이슈 #20228 판 2) — 동작마다 따로 폼이라 길도 따로다. 성공은 303 으로 `back` 이 고른 곳, 거절은 까닭 화면.
    *(routes.Route("POST", "exact", p, "_post_pc_form",
                   auth="field", body="form", resp="html", max_bytes=8 * 1024, name=p) for p in pc_view.FORM_PATHS),
    # 끊긴 PC 의 「기다린다」·「옮긴다」(이슈 #20676) — 답은 그 상자의 HTML 이고 스크립트가 없으면 303 이나 그 상자가 선 쪽이다
    routes.Route("POST", "exact", pclost_view.PATH, "_post_pc_move",
                 auth="field", body="form", resp="html", max_bytes=8 * 1024, name=pclost_view.PATH),
    # 설정 화면 「폰 앱」 카드의 끊기(이슈 #20594) — 폼 하나, 성공은 303 으로 그 카드에 돌아온다
    routes.Route("POST", "exact", app_view.OFF_PATH, "_post_app_off",
                 auth="field", body="form", resp="html", max_bytes=2 * 1024, name=app_view.OFF_PATH),
    # 같은 카드의 바로 보내기 켜기·끄기·키 갈기·팀 서버로 물러서기(이슈 #20775) — 폼의 `act`
    routes.Route("POST", "exact", app_view.DIRECT_PATH, "_post_app_direct",
                 auth="field", body="form", resp="html", max_bytes=2 * 1024, name=app_view.DIRECT_PATH),
    # 설정 화면 「등록한 기기」 카드(이슈 #20757) — 끊기·켜기·끄기 폼과 화면·명령이 부르는 JSON 끝점. 손님은 `_guest_refused` 가 먼저 끊는다
    routes.Route("POST", "pred", _door_form_path, "_post_door_form",
                 auth="field", body="form", resp="html", max_bytes=2 * 1024, name="/settings/door/<동작>"),
    routes.Route("POST", "pred", _door_api_path, "_post_api_door",
                 auth="header", body="form", resp="json", max_bytes=2 * 1024, name="/api/door/<동작>"),
    # 터미널을 허락한 기기(이슈 #20898, `termkeys`) — 화면의 걸음과 `watchdog term` 의 끝점. 누가 어느 걸음을 부를 수 있나는 `termkeys.pair`·`api` 가 가린다
    routes.Route("POST", "pred", termkeys.is_pair_path, "_post_term_pair",
                 auth="header", body="json", resp="json", max_bytes=2 * 1024, name="/term/pair/<걸음>"),
    routes.Route("POST", "pred", termkeys.is_api_path, "_post_api_term",
                 auth="header", body="form", resp="json", max_bytes=2 * 1024, name="/api/term/<일>"),
    # 설정 화면 「PC 에 붙기」 카드(이슈 #20898) — fetch 전용, 답은 갈아 끼울 카드가 든 JSON. 켜기를 어디서 하나는 `termset_view.may_turn_on` 이 잰다
    *(routes.Route("POST", "exact", p, "_post_term_set",
                   auth="field", body="form", resp="json", max_bytes=8 * 1024, name=p) for p in termset_view.PATHS),
    # 설정 화면 「내 링크」·「켤 때 빠진 것」 카드의 동작(이슈 #20434) — fetch 전용, 응답은 갈아 끼울 카드가 든 JSON. 되돌리기는 지운 행을,
    # 폼은 2000자 주소를 싣는다(한글이면 글자마다 아홉 바이트).
    *(routes.Route("POST", "exact", p, "_post_my_links",
                   auth="field", body="form", resp="json", max_bytes=32 * 1024, name=p) for p in mylinks_view.PATHS),
    # 설정 화면 칸의 팀 값 — 팀에 걸기·풀기·내 값으로 굳히기·팀 기본값 따르기(이슈 #20575). fetch 전용, 응답은 다시 그린 칸 줄이 든 JSON.
    routes.Route("POST", "exact", teamset_view.PATH, "_post_team_set",
                 auth="field", body="form", resp="json", max_bytes=8 * 1024, name=teamset_view.PATH),
    # 설정 화면의 공장값 — 따르기·되돌리기·담기·담기 취소·올린 벌 지우기(이슈 #20509). fetch 전용. 되돌리기는 지운 글을 그대로 되싣고
    # 글 칸(`steward.focus`)은 길이 상한이 없어 넉넉히 받는다.
    routes.Route("POST", "exact", factory_view.PATH, "_post_factory",
                 auth="field", body="form", resp="json", max_bytes=64 * 1024, name=factory_view.PATH),
    # 원격 보기 바꾸기·확인·취소·되살리기(이슈 #1374 — spec 5.2·5.10) — 성공은 303 으로 진행 화면 또는 그 줄의 곳.
    routes.Route("POST", "prefix", "/o/remote-view/", "_post_remote_view",
                 auth="field", body="form", resp="html", name="/o/remote-view/<key>/<action>"),
    # 프로젝트 첨부는 아직 한 건짜리 폼이다 — 파일 하나 상한 그대로
    # (이슈 #240 1항).
    routes.Route("POST", "pred", is_project_file_upload, "_post_project_file",
                 auth="field", body="multipart", resp="html",
                 max_bytes=lambda: issue_file.MAX_FILE_BYTES,
                 name="/projects/<key>/file"),
    routes.Route("POST", "pred", is_merge_call, "_post_merge",
                 auth="header", body="raw", resp="plain",
                 name="/issues/merge"),
])

# 플러그인(이슈 #929). 플러그인 라우트도 위 두 표에 같은 행으로 든다 — 정확 > 접두 > 술어와
# 옛 사슬 폴백은 그대로다. 플러그인은 페이지 함수 `fn(path, params, token=...) -> (code, body,
# ctype)` 만 낸다(`dbb_page.page` 꼴). 토큰 검사·응답·로그는 아래 어댑터가 옛 사슬과 같은
# 순서로 한다. 플러그인이 이 모듈을 import 하면 안 되는 까닭: 운영 콘솔은 `__main__` 으로 돌아
# `import console` 이 표가 따로인 두 번째 모듈을 싣는다 — 거기 넣은 라우트는 아무도 안 본다.
# 등록 실패는 여기서 stderr 에만 적고, 알림함 기록은 main() 의 plugin_registry.report 가 한다.
_NOSNIFF = (("X-Content-Type-Options", "nosniff"),)


def _plugin_get(fn):
    """GET 페이지 함수 어댑터 — 정확 행과 접두 행이 같이 쓴다. body 가 이터레이터면 스트림이고,
    ctype 이 있을 때 body 가 바이트면 그대로 보낸다(판 E — 녹음 조각 `audio/wav`). 그때 넷째 칸
    `headers`(`(이름, 값)` 쌍 튜플)를 내면 `_NOSNIFF` 대신 그것을 머리로 쓴다(판 G — 브리핑 리포트의
    `REPORT_VIEW_HEADERS`). body 가 경로 객체(`os.PathLike`)면 그 파일을 `Range` 대로 보낸다(바로 녹음의 소리, 이슈 #20744) —
    코드는 200·206·416 가운데 콘솔이 정하고, 그새 지워졌으면 404 다. ctype 이 `redirect` 면 body 가 302 로 보낼 앱 경로다
    (회의록에 붙은 사진 메모, 이슈 #20792). 셋 칸 응답은 그대로다."""
    def handle(handler, u, q):
        code, body, ctype, *rest = fn(u.path, q, token=auth.page_token())
        if ctype == "redirect":
            handler._redirect(body)
            return None
        if isinstance(body, os.PathLike):
            try:
                f = open(body, "rb")
            except OSError:
                return 404, ui.not_found_page(u.path)
            with f:
                code = handler._send_media_file(body, os.fstat(f.fileno()).st_size, ctype, rest[0] if rest else _NOSNIFF, opened=f)
            _log("GET", handler.path, bool(handler.headers.get("X-Watchdog-Token")), code)
            return None
        if isinstance(body, collections.abc.Iterator):
            _plugin_stream(handler, code, body, ctype)
            return None
        if not ctype:
            return code, body               # do_GET 의 공통 꼬리(_log → _send)를 탄다
        handler._send_bytes(code, body if isinstance(body, bytes) else body.encode(), ctype,
                            rest[0] if rest else _NOSNIFF)
        _log("GET", handler.path, bool(handler.headers.get("X-Watchdog-Token")), code)
        return None
    return handle


def _plugin_post(fn, resp):
    def handle(handler, u, length):
        raw = handler.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        tok_hdr = bool(handler.headers.get("X-Watchdog-Token"))
        if not auth.form_ok((form.get("token") or [""])[0]):
            _log("POST", handler.path, tok_hdr, 403)
            handler._send_error(403, "토큰 불일치", resp)
            return
        code, body, ctype = fn(u.path, form, token=auth.page_token())
        if ctype == "redirect":          # 판 E: body 가 Location 이다(폼 POST 뒤 PRG)
            handler.send_response(code)
            handler.send_header("Location", body)
            handler.end_headers()
            _log("POST", handler.path, tok_hdr, code)
            return
        if ctype:
            handler._send_bytes(code, body.encode(), ctype, _NOSNIFF)
            _log("POST", handler.path, tok_hdr, code)
            return
        _log("POST", handler.path, tok_hdr, code)
        handler._send(code, body)
    return handle


def _plugin_stream(handler, code, chunks, ctype, method="GET"):
    """스트림 응답(판 B Task 7) — 헤더를 보낸 뒤 조각마다 write+flush 한다. Content-Length 가 없고
    HTTP/1.0 이라 응답 끝은 연결 닫힘이다(옛 `_proxy_ai_events` 와 같은 꼴).

    헤더가 나간 뒤에는 어떤 예외도 do_GET 의 `_send(500)` 로 돌리지 않는다 — 스트림 중인 소켓에
    상태줄을 덧쓴다(`_proxy_ai_events` 리뷰 F1). 그래서 여기서 삼킨다: 쓰기 쪽 OSError(클라이언트
    이탈)는 정상 종료이고, 그 밖의 예외(이터레이터의 결함·업스트림 절단)는 journal 에 traceback 만
    남긴다. 이터레이터는 어느 갈래로 끝나든 `close()` 를 부른다(있을 때) — 업스트림을 닫는 일은
    그 `close()` 의 계약이다(mangru 의 `EventStream` 이 그렇게 닫는다). 헤더를 보내기 **전**의
    예외는 다른 라우트처럼 do_GET 의 500 갈래를 탄다."""
    try:
        handler.send_response(code)
        handler.send_header("Content-Type", ctype or "text/html; charset=utf-8")
        handler.send_header("Cache-Control", "no-cache")
        for k, v in _NOSNIFF:
            handler.send_header(k, v)
        handler.end_headers()
        try:  # 헤더가 나갔다 — 감사 로그가 던져도 500 으로 못 돌린다
            _log(method, handler.path, bool(handler.headers.get("X-Watchdog-Token")), code)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        try:
            # 사외 길이면 쪽마다 관제소 절대 주소를 사외 주소로 바꾼다(사외 링크 설계 3.1). 쪽은 줄(이벤트) 단위라는 것이 플러그인
            # 스트림 계약이다(`plugin_registry.Page`) — 주소가 두 쪽에 걸치면 못 바꾼다
            relay = config.request_is_relay() and config.outside_text_type(ctype or "text/html")
            for chunk in chunks:
                handler.wfile.write(config.outside_rewrite(chunk, ctype or "text/html") if relay else chunk)
                handler.wfile.flush()
        except OSError:
            pass
        except Exception:  # noqa: BLE001 — 헤더가 나갔다, 500 으로 못 돌린다
            traceback.print_exc()
    finally:
        close = getattr(chunks, "close", None)
        if close is not None:
            try:
                close()
            except Exception:  # noqa: BLE001 — 닫기 실패가 요청 스레드를 죽이면 안 된다
                traceback.print_exc()


def _plugin_prefix(page, plugin):
    """플러그인 접두 행(`reg.prefix`). 표의 `resolve` 순서(정확 > 접두)대로 핵심 표의 정확 행보다
    늦게 맞는다. 옛 사슬(폴백)의 경로보다는 **먼저** 맞으므로, 옛 사슬에 남은 맨 경로(`/ai` 흡수
    리다이렉트)를 지키는 것은 끝 `/` 를 요구하는 `Reg.prefix` 의 검사다."""
    return routes.Route("GET", "prefix", page.path, _plugin_get(page.fn),
                        name=f"{plugin}:{page.path}")


def _core_screens():
    """플러그인을 싣기 **전** 핵심 메뉴 모집단의 화면 주소 — `/` 와 `NAV`·`SUBNAV`·`DRAWER_EXTRA` 의 그룹과 칸.
    플러그인이 메뉴에 올린 칸은 아직 없으니 들지 않는다(그건 그 플러그인의 화면이다)."""
    out = {"/"}
    out.update(row[0] for row in ui.NAV)
    for table in (ui.SUBNAV, ui.DRAWER_EXTRA):
        for group, items in table.items():
            out.add(group)
            out.update(row[0] for row in items)
    return frozenset(out)


# 라우트 표(`GET_ROUTES`·`POST_ROUTES`)는 손으로 가르는 핵심 화면(`/issues` 등)보다 **먼저** 맞는다 — 플러그인이 그 주소를
# 등록하면 핵심 화면이 조용히 가로채인다. 그래서 싣기 전 한 번 주소를 뜨고, 그 주소를 건 플러그인은 그것만 끈다.
# 메뉴에 칸이 없지만 `Handler._do_get`·`_do_post` 가 손수 가르는 단일 핵심 주소 — 글자로 견주는 것, 모듈 상수로 견주는 것, 옛 주소
# 흡수(`ABSORBED`) 셋이다. 하위 주소를 거느린 것은 아래 `CORE_SUBTREES` 가 덮는다. **손 갈래를 새로 더하면 여기나 `CORE_SUBTREES` 에
# 같이 적는다** — 빠뜨리면 `tests/test_core_addrs.py` 가 두 함수의 글을 읽어 그 줄을 짚는다(이슈 #20454).
CORE_HAND_ADDRS = frozenset({
    "/projects", "/search", "/team", "/sw.js", "/favicon.ico", "/go", "/pending", "/confirm", "/op",
    "/f", "/claude-run", "/o", share_page.PATH,
    changes.PATH, statusbar.PATH, menucount.PATH, scope_picker.PATH, issueload.DATA_PATH, outpulse.DATA_PATH, relay_client.LAN_LOGIN_PATH,
    perf_view.PATH, perf_view.OLD_PATH, perf_view.DATA_PATH, perf_view.CHECK_PATH, pc_view.PATH, pc_view.DATA_PATH, pc_view.CHECK_PATH,
    skyline_page.PATH, skyline_page.DATA_PATH, river_page.PATH, river_page.DATA_PATH, map_page.PATH, map_page.DATA_PATH,
    dashboard_page.PATH, dashboard_page.BODY_PATH,
    rules_page.PATH, rules_page.LIST_PATH, usage_page.PATH, usage_page.CLEAR_PATH, usage_page.PACE_PATH,
    update_page.PATH, updaterun.RUN_PATH,
}) | frozenset(ABSORBED)
CORE_SCREENS = _core_screens() | CORE_HAND_ADDRS


# 핵심이 손으로 가르는 하위 주소 묶음(`Handler._do_get`·`_do_post` 의 `u.path.startswith(...)`·`parse_*_path` 갈래) —
# 메뉴에 칸이 없어 `CORE_SCREENS` 에 안 들지만 접두 행이 이 아래를 덮으면 핵심 상세·폼이 가로채인다.
# 켜진 플러그인(저장소 `plugins/*` 와 개인 묶음)이 등록한 모든 행이 이 묶음 밖임을 실제 사이트 설정으로 실어 재었다.
# 뺀 것 — 플러그인이 이어 쓰는 길이다: `/fragment/`(핵심 갈래는 모르는 이름의 404 하나고, 조각 `/fragment/<이름>` 은 플러그인 몫이다)·
# `/infra/`(핵심 주소는 위에 하나씩 적었다, 개인 `/infra/claude`)·`/assist/`·`/briefing/`·`/calendar/`·`/meetings/`·`/memos/`·`/gitbench/`·
# `/ai/`·`/webpush/`·`/dbbench/api/` 는 핵심 갈래가 아니라 묶음에 없다.
CORE_SUBTREES = (
    "/issues/",         # 이슈 상세·첨부·리포트·동작(`parse_issue_path`, GET 의 `startswith("/issues/")`)
    "/inbox/",          # 인박스 항목(`parse_inbox_path`)
    "/live/",           # 라이브 세션 화면
    "/code/",           # 코드 보기
    "/git/",            # 커밋 화면
    "/merge/",          # 머지 큐 줄·로그(`merge_queue.parse_merge_path`)
    "/projects/",       # 프로젝트 화면·파일(`projects.parse_project_path`)
    customer_page.PREFIX,       # 고객 하나의 화면과 그 조각(이슈 #20796)
    "/batch/",          # 배치 팀 실행(`/batch/team/<…>/runs`)·`/batch/new`
    "/docs/",           # 문서 묶음 정적 산출(`docs_page`)
    "/sessions/",       # 세션 대화·단계·목록·발사·정리 폼
    "/settings/",       # 설정 저장·PC·링크 폼
    "/notifications/",  # 알림 읽음·환경설정 폼
    "/keys/",           # 단축키 저장 폼
    "/todos/",          # 할 일 끝냄 폼
    "/delegate/",       # 위임 폼
    "/screen/",         # 화면 보기 표
    "/mark/",           # 표식 그림(`/mark/pic/`)·일괄(`/mark/batch`, `do_POST` 손 갈래 `u.path == "/mark/batch"`) — `/mark/add`·`/mark/op` 는 표 행이라 덮어도 해롭지 않다
    "/perm/",           # 권한 요청 답
    "/decisions/",      # 결정 답 폼(`do_POST` 의 `startswith("/decisions/")`)
    "/api/",            # 핵심 JSON 길(`/api/perm`·`issues`·`chains`·`decisions`·`merge`·`session`·`tool`) — 플러그인 행은 하나도 없다
    "/code-inbox/",     # 코드 인박스 대상·상태·보내기
    "/asks/",           # 팀원 요청 보내기 전 화면과 보내기 폼(`asks_page.parse_draft_path`, 이슈 #20494 판 2)
    "/search/",         # 검색 흐름·적중·미리보기·코드·층 0
    "/talk/",           # 대화 하나와 목록 조각, 새 대화 보내기(이슈 #20544)
    share_page.PATH + "/",      # 공유로 온 파일을 넣을 자리의 목록 조각·확인·보낸 기록과 앱이 가로채는 파일 주소(이슈 #20652)
    "/secret/",         # 비밀값 넣는 화면(이슈 #20726)
    "/proof-ask/",      # 확인자 띄우기 화면(이슈 #20731)
    "/term/",           # PC 에 붙기 — 기기 허락과 터미널의 길(`termkeys`, 이슈 #20898)
    "/call/",           # 통화 — 걸기·조각·내려받기·버튼(`calldoor`, 이슈 #20871)
    "/here/",           # 여기서 묻기 — 묻기·끊기·다시 열기·목록(`herask_run`, 이슈 #20628)
    "/team/",           # 팀 보류
    "/o/",              # 사외 길 안내·`/o/remote-view/`
    "/assets/",         # 셸 자산 서빙
    "/palette/",        # 팔레트 항목
    "/relay/",          # 이어받기 상태
    "/screensend/",     # 화면 보내기 대상
    "/now/",            # 옛 「지금」 조각(`OLD_NOW_FRAGS`)
    "/secretary/",      # 조수 시작·판 값·대화(`_SEC_TALK_RE`)
    "/retention/",      # 보관 현황 비우기의 목록 `/retention/clean/…`·기록 `/retention/cleaned/…`(`retention_clean_page`)
    showroute.PREFIX,   # 등록한 폴더·서버 — 손 갈래가 표보다 앞이라 플러그인 행은 실려도 답하지 못한다
    fileview.PREFIX,    # 파일 보기
    config.OFFSITE_PATH,    # 사내 망 링크 안내
)


def _core_owner(path):
    """주소 하나를 핵심이 답하면 그것을 덮는 핵심 주소나 묶음, 아니면 빈 글."""
    if path in CORE_SCREENS:
        return path
    return next((sub for sub in CORE_SUBTREES if path.startswith(sub)), "")


def _claims_core(page):
    """이 플러그인 행이 가로채는 핵심 주소 하나. 없으면 빈 글. 술어 행(`pred`)은 주소가 코드라 아는 주소와 제 표본 주소로만 잰다 —
    나머지(`/issues/5/state` 만 받는 술어 등)는 `_plugin_route` 가 씌우는 막이가 요청 때 비껴가게 한다."""
    path = page.path
    if page.kind == "prefix":
        return next((p for p in sorted(CORE_SCREENS) if p.startswith(path)), "") or next(
            (sub for sub in CORE_SUBTREES if sub.startswith(path) or path.startswith(sub)), "")
    if page.kind == "pred":
        return _core_owner(plugin_registry.pred_sample(page.label)) or next(
            (p for p in sorted(CORE_SCREENS | set(CORE_SUBTREES)) if path(p)), "")
    return _core_owner(path)


def _plugin_route(page, plugin):
    hit = _claims_core(page)
    if hit:
        raise ValueError(f"핵심 화면 주소를 가로챈다: {hit}")
    if page.kind == "prefix":
        return _plugin_prefix(page, plugin)
    pattern = page.path
    name = f"{plugin}:{page.path}"
    if page.method == "GET":
        return routes.Route("GET", "exact", page.path, _plugin_get(page.fn), name=name)
    if page.kind == "pred":
        # 술어 행(판 E)의 이름은 표본 주소다 — 핵심 술어 행과 같은 꼴이라 오류 형식 그물이
        # `<id>` 를 번호로 바꿔 찌른다.
        name = page.label

        def pattern(path, pred=page.path):
            return not _core_owner(path) and pred(path)     # 핵심 주소는 술어에 묻지도 않는다
    return routes.Route("POST", page.kind, pattern, _plugin_post(page.fn, page.resp),
                        auth="field", body="form", resp=page.resp, name=name,
                        max_bytes=page.max_bytes)


PLUGINS = plugin_registry.load_all(plugin_registry.Host(
    route=_plugin_route, tables={"GET": GET_ROUTES, "POST": POST_ROUTES},
    check_menu=ui.check_menu_items, add_menu=ui.add_menu_items,
    check_links=ui.check_ext_links, add_links=ui.add_ext_links,
    # 콘솔 문맥(판 G, `plugin_registry.CONSOLE_CTX`) — 지금은 키가 없다(읽던 오늘 화면을 #2348 판 4 로 걷었다).
    # 플러그인이 콘솔 값을 받아야 하면 여기 더한다 — 값은 부를 때 이 모듈 전역을 찾는 람다로 두면 테스트가
    # 바꿔 끼운 것이 플러그인 호출에도 그대로 먹는다.
    context={}))
ui.set_voice(chatstt.ready())     # 받아쓰기 제공자는 플러그인이라 여기서야 안다 — 앱 바로가기 「음성 메시지 — 조수」(이슈 #20347)


# 이슈 동작 표(이슈 #737 발견 5) — `/issues/<id>/<동작>` 폼 POST 의 동작 → issues
# 모듈 핸들러 **이름**(이름이라 테스트가 issues.handle_* 를 갈아 끼워도 따라간다).
#
# 옛 elif 사슬은 맨 끝 else 가 handle_update 였다. 그래서 허용목록(parse_issue_path)
# 에는 있는데 사슬이 모르는 동작은 전부 제목·본문·태그·상태·우선순위를 폼에 없는
# 빈 값으로 덮어썼다 — `/decided/`·`/wait-decision/` 처럼 끝 슬래시 하나로 제 갈래
# (`endswith` 매치)를 비껴간 요청이 실제로 그랬다. 동작마다 "이 elif 가 없으면
# handle_update 로 샌다" 는 주석을 달아 막던 자리를 구조로 막는다:
#   - handle_update 는 **동작 없음**("") 한 칸만 받는다.
#   - 표에 없는 동작은 404 다. 허용목록에만 넣고 표를 빠뜨려도 덮어쓰기가 아니라
#     404 로 드러난다. 새 동작은 허용목록과 이 표 두 곳에 같이 넣어라.
#   - decided·wait-decision 은 일부러 없다 — 제 갈래(`endswith`)가 정확한 경로만
#     받고, 끝 슬래시 변형은 여기서 404 다(옛 동작은 필드 덮어쓰기였다).
#   - close·handoff·scope·ledger·secretary-ledger·milestone·pan·merge-request·attach·spawn 도 없다 — 본문을
#     읽기 전에 라우트 표(POST_ROUTES)가 받아 여기까지 오지 않는다. spawn 은
#     허용목록 주석대로 폼 갈래가 원래 없다(옛 사슬에서도 닿지 않았다).
ISSUE_FORM_ACTIONS = {
    "": "handle_update",
    "state": "handle_state",
    "set": "handle_set",                      # 사이드바 한 칸 저장(이슈 #1080)
    "next": "handle_next",                    # 이슈 #35
    "date": "handle_date",                    # 달력 보기 끌기·날짜 폼
    "sched": "handle_sched",                  # 일정 편성(이슈 #49)
    "archive": "handle_archive",              # 기한부 보관(이슈 #712)
    "unarchive": "handle_unarchive",
    "delete": "handle_delete",
    # log·session·session/kill 은 제 갈래(`endswith`)가 먼저 받는다 — 끝 슬래시
    # 등으로 그 매치를 비껴간 요청의 안전망이다(같은 핸들러로 보낸다).
    "log": "handle_log",
    "session": "handle_session_launch",
    "session/kill": "handle_session_kill",
    "attach-form": "handle_attach_form",      # 세션 카드 붙이기 폼(이슈 #378)
    "followup": "handle_followup",            # 이슈 #30
    "parent": "handle_parent",                # 이슈 #55
    "dep": "handle_dep",                      # 이슈 #192
    "reinterpret": "handle_reinterpret",      # 이슈 #55
    "milestone-launch": "handle_milestone_launch",   # 이슈 #107 5항
    "split": "handle_split",                  # 이슈 #115
    "pin": "handle_pin",                      # 이슈 #70 8항
    "move": "handle_move",                    # 「내가 할 일」 옮기기·되돌리기(이슈 #20152, 답은 JSON)
    "week": "handle_week",  # 「내가 할 일」 매주 하는 일(이슈 #20152 판 3, 답은 JSON)
    "promote": "handle_promote",              # 팀으로 올리기(이슈 #2294 판 C 3.6) — 카드와 bin/issue promote
    "promote-ask": "handle_promote_ask",      # 올리기 결정(이슈 #20080) — bin/issue-promote-ask
    "approve-ask": "handle_approve_ask",      # 설계·머지 승인 카드(이슈 #20611) — bin/issue-ask --approve
    "secret-ask": "handle_secret_ask",        # 비밀값 청하기(이슈 #20726) — bin/issue-secret
    "req":"handle_req",                      # 이슈 #1556 — 요건 올리기·달기·떼기·고치기
    "merge-rollback": "handle_merge_rollback",  # 이슈 #70 3항
    "owner": "handle_owner",                  # 이슈 #200
    "summary": "handle_summary",              # 요약설명(이슈 #552)
    "seen": "handle_seen",                    # 다음 할 일 「봤음」(이슈 #1327 결정 28)
    "resv": "handle_resv",                    # 예약 걸기·변경·취소(이슈 #20018 판 4)
    "watch": "handle_watch",                  # 이 일 지켜보기(이슈 #20791)
    "recheck": "handle_recheck",              # 다시 챙길 날 넣기·지우기·되돌리기(이슈 #20147)
    "asker": "handle_asker",                  # 누가 바랐나 옮기기(이슈 #20259)
    "lower": "handle_lower",                  # 이슈 낮추기 — 남는 CPU 로만(이슈 #20268)
    "restore": "handle_restore",              # 낮춤 되돌리기(이슈 #20268)
}

# 폼으로 오면 안 되는 동작 → 400 안내문. 제 갈래(raw·multipart 라우트)가 따로
# 있어 정상 요청은 여기 안 온다. 그래도 칸을 두는 이유: 그 선행 판정을 바꾸는
# 순간 이 동작들이 표 밖(404)이 아니라 **사람이 읽을 안내**로 떨어지게.
ISSUE_FORM_REFUSED = {
    "file": "첨부 업로드는 multipart 전용이다 — 상세의 파일 올리기 폼을 써라",
    "sessionchat": "세션 대화는 이슈 화면 패널 전용이다",   # 이슈 #769
    "report": "리포트 업로드는 raw 본문 전용이다 — bin/issue-report 를 써라",
    "commits": "커밋 등록은 raw 본문 전용이다 — bin/issue-commit 을 써라",
    "owner-hint": "분류 제안 쓰기는 CLI 전용이다 — bin/issue-owner-hint 를 써라",
}


def old_write_gone():
    """걷은 상태별 목록의 쓰기 주소(이슈 #20619) — 켜 둔 옛 탭의 폼이 닿는다. 아무것도 쓰지 않는다."""
    body = (f'<div class="card"><p>{ui.esc(oldissues.WRITE_GONE)}</p>'
            f'<p class="meta"><a href="{ui.base()}{oldissues.DELEGATE}">{ui.icon("folder_open")} 맡길 거리</a></p></div>')
    return 410, ui.page("이슈", body, active="/issues"), ""


def issue_form_action(iid, action, form):
    """`/issues/<id>[/<동작>]` 폼 POST 한 건 → (code, body, loc). 토큰은 부르는
    쪽이 이미 쟀다. 못 읽은 경로·표에 없는 동작은 404 이고 아무 필드도 안 바꾼다."""
    if iid is None:
        return 404, _page("없는 경로"), ""
    if action == "verdict":
        return old_write_gone()
    if action in ISSUE_FORM_REFUSED:
        return 400, _page(ISSUE_FORM_REFUSED[action]), ""
    name = ISSUE_FORM_ACTIONS.get(action)
    if name is None:
        return 404, _page("없는 경로"), ""
    return getattr(issues, name)(iid, form)


# 본문 꼴 둘(multipart·urlencoded)을 받는 표의 라우트(이슈 #2344 판 3) — multipart 가 아니면 종전 폼 상한(MAX_POST_BYTES)이다.
# 행의 상한(첨부 총량)을 urlencoded 에도 주면 빠른등록·CLI 의 상한이 몰래 넓어진다.
DUAL_BODY_POST = frozenset({newissue.PATH, "/inbox/mark", "/mark/add"})


def is_multipart(content_type):
    return (content_type or "").lstrip().lower().startswith("multipart/")


def _dual_body(path):
    """본문 꼴 둘(multipart·urlencoded)을 받는 라우트인가 — urlencoded 면 종전 폼 상한이다."""
    return path in DUAL_BODY_POST or decisions.is_answer_path(path) or is_sessionchat_mark(path)


def post_max_bytes(path, content_type=""):
    # 표에 오른 라우트는 행의 상한이 정본이다 — 413 판정이 라우팅보다 앞이라
    # 여기서도 같은 표를 본다(행과 이 함수가 따로 놀면 상한이 두 벌이 된다).
    if _dual_body(path) and not is_multipart(content_type):
        return MAX_POST_BYTES
    if path.startswith(showroute.PREFIX):
        return showroute.MAX_BODY       # 표로 온 `/show/` POST — 대리가 대상 서버로 넘기는 본문(이슈 #20059 판 2)
    if re.fullmatch(r"/api/issues/[0-9]+/relay", path):
        return issues.HEIR_POST_MAX     # 접두 행의 한 갈래만 넓다 — API 세션의 상자가 인계문을 싣는다(이슈 #20643)
    route = POST_ROUTES.resolve("POST", path)
    limit = route.limit() if route is not None else None
    if limit is not None:
        return limit
    if path == "/code-inbox/send":
        return CODE_SEND_MAX_POST_BYTES
    return MAX_POST_BYTES


# 표 밖(옛 사슬) 라우트 중 응답이 HTML 이 아닌 것. 413 은 라우팅 **앞**에서 갈리므로
# 형식을 여기서 안다 — 라우트 쪽 403 과 같은 칸을 봐야 둘이 안 갈린다.
#   /code-inbox/send — 트레이(web/tray.js)의 fetch 가 JSON `{error}` 를 읽는다.
FALLBACK_POST_RESP = {"/code-inbox/send": "json"}


def post_resp_kind(path):
    """POST 경로의 응답 형식(html·plain·json) — 403·413 이 함께 쓰는 한 칸.
    표 행이 정본이고, 표 밖은 FALLBACK_POST_RESP, 그 밖의 `/api/` 는 json,
    나머지는 html(브라우저 폼·없는 주소)이다. `/show/` 는 평문이다(격리된 문서의 fetch — 콘솔 화면을 내지 않는다)."""
    if path.startswith(showroute.PREFIX):
        return "plain"
    route = POST_ROUTES.resolve("POST", path)
    if route is not None:
        return route.resp
    if path in FALLBACK_POST_RESP:
        return FALLBACK_POST_RESP[path]
    if path.startswith("/api/"):
        return "json"
    return "html"


def _limit_label(n):
    """413 문구의 상한 표기. KB 고정이면 첨부 총량 상한이 "61440KB" 로 찍혀
    사람이 못 읽는다(이슈 #477 5항에서 상한이 MB 대로 올라갔다)."""
    return f"{n / (1024 * 1024):.0f}MB" if n >= 1024 * 1024 else f"{n // 1024}KB"


_RELAY_POST = re.compile(r"/api/issues/[0-9]+/relay")


def parse_post_length(header_value, max_bytes=MAX_POST_BYTES):
    """Content-Length 헤더 → (읽을 길이, 상한 초과 여부). 음수·비수치는 0으로.

    상한 초과를 잘라 읽으면 '말없는 절단 저장'이 된다(긴 메모가 소리 없이 잘렸다,
    ESQD-141) — 읽지 않고 413 으로 거절해야 한다. 원자 저장은 잘린 입력을 못 막는다."""
    try:
        length = max(0, int(header_value or 0))
    except (TypeError, ValueError):
        return 0, False
    return length, length > max_bytes


def parse_op_request(query_qs, form_qs, header_token):
    """do_POST 입력 → (provided_token, name, params, confirm). 토큰은 폼/헤더만(쿼리 무시)."""
    merged = {**query_qs, **form_qs}
    provided = (form_qs.get("token") or [""])[0] or header_token or ""
    name = (merged.get("name") or [""])[0]
    confirm = (merged.get("confirm") or [""])[0] == "1"
    params = {k: v[0] for k, v in merged.items() if k not in ("name", "token", "confirm")}
    return provided, name, params, confirm


def handle_op(provided_token, name, params, confirm):
    """복구 실행. soft 즉시 / hard는 confirm=1 필수. (code, html) — spec 에 `go` 가 있고 성공했으면 (303, 콘솔 안 주소)다
    (부르는 쪽이 `Location` 으로 보낸다).

    차례: 토큰 403 → 미등록 404·파라미터 400 → hard 인데 확인 없음 400 → 실행 전 검사(`precheck`, 이슈 #20311)에 걸리면 409(까닭과
    `back` 링크, 돌리지 않는다 — 검사가 던져도 같다) → 실행."""
    if not auth.form_ok(provided_token):
        return 403, _page("토큰 불일치")
    try:
        op = dispatch.resolve(name, params)
    except KeyError:
        return 404, _page("미등록 복구 동작")
    except ValueError as e:
        return 400, _page(f"파라미터 오류: {e}")
    if op["tier"] == "hard" and not confirm:
        return 400, _page("hard 동작은 확인 화면을 거쳐야 합니다")
    why = dispatch.precheck(op)
    if why and name == "retention-clean":
        # 보관 현황 지우기(이슈 #20485 6-2, 계획이 정한 것 3) — 공용 「돌리지 않음」 대신 확인 화면을 띠와 잠긴 위험 단추로 다시
        # 그린다. 이미 쓴 목록(두 번째 누름)이면 띠가 그 기록으로 잇는다
        return 409, retention_clean_page.confirm_page(auth.page_token(), params, refused=why)
    if why:
        back = op.get("back") or ""
        link = (f'<p class="meta"><a href="{ui.addr(ui.esc(back))}">{ui.icon("arrow_back")} 돌아가기</a></p>'
                if back else "")
        body = (f'<div class="card"><p>지금은 돌리지 않았다: {ui.esc(name)}</p><p>{ui.esc(why)}</p>{link}</div>')
        return 409, ui.page("돌리지 않음", body, active=back)
    try:
        out, rc = dispatch.run_op(op)
    except Exception as e:
        out, rc = f"실행 오류: {e}", 1
    if op.get("after"):
        # spec 의 실행 뒤 갈래(⑧) — 성공·실패와 무관하게 한 번. 실패는 결과 화면을 막지 않는다.
        try:
            op["after"]()
        except Exception as e:  # noqa: BLE001
            print(f"[op] {name} after 실패: {type(e).__name__}: {e}", file=sys.stderr)
    if rc != 0 and name == "retention-clean":
        # 검사 뒤 잠금 안에서 다시 잰 목록·뺀 줄이 걸렸다(경합 — `retention_clean.op_apply` 의 (까닭, 1)). 지우지 않았으니 위와 같은 꼴
        return 409, retention_clean_page.confirm_page(auth.page_token(), params, refused=str(out or "지우지 않았다"))
    if rc == 0 and op.get("go"):
        go = op["go"]
        try:
            dest = go(out) if callable(go) else go
        except Exception as e:  # noqa: BLE001
            print(f"[op] {name} go 실패: {type(e).__name__}: {e}", file=sys.stderr)
            dest = ""
        if isinstance(dest, str) and dest.startswith("/") and not dest.startswith(("//", "/\\")):
            try:
                return 303, ui.url(dest)
            except ValueError:  # 제어 글자 등 — 이미 돌린 뒤라 500 이 아니라 「실행됨」 화면으로 떨어진다
                pass
    return 200, _page(f"{'실행됨' if rc == 0 else '실패'}: {name}\n{out}")


def handle_confirm(name, token, params=None):
    """GET /confirm — hard 동작 확인 화면(POST 폼). 서버 토큰을 hidden으로 주입."""
    try:
        op = dispatch.resolve(name, params or {})
    except KeyError:
        return 404, _page("미등록 복구 동작")
    except ValueError as e:
        # 등록은 돼 있고 파라미터가 빠진 것이다. 404 로 뭉개면 진단이 틀린다 —
        # zombie-kill 이 pid 를 갖게 되며 새로 도달 가능해진 경로다(재리뷰 Minor).
        return 400, _page(f"파라미터 오류: {e}")
    if name == "retention-clean":
        # 보관 현황 지우기 확인(이슈 #20485 6-2) — 수·크기·디스크 전후·뺀 것을 목록 파일에서 셈해 그린다. 실행 전 검사에 걸리면
        # 띠와 잠긴 위험 단추다(판정 F17). 목록은 다시 펴지 않는다
        return 200, retention_clean_page.confirm_page(token, params)
    if name == "update-now":
        # 「지금 업데이트」(이슈 #20311, 판단 59) — 화면 확인 창과 같은 내용(목표·들어오는 것·하는 일·명령 보기)의 폼. 자바스크립트 없이 연다
        try:
            body = update_page.confirm_body(token)
        except Exception as e:  # noqa: BLE001 — 재료를 못 읽었으면 화면 안에서 말한다(`/update` 의 render_page 와 같은 꼴)
            return 500, _page(f"확인 창을 그리지 못했다 — {e.__class__.__name__}: {e}"[:300])
        return 200, ui.page("확인 필요", body, active=update_page.PATH)
    hidden_params = "".join(ui.hidden(k, v) for k, v in (params or {}).items())
    # 대상 파라미터를 버튼에 함께 낸다 — slot-down 처럼 '무엇을' 죽이는지가
    # 이름만으로 안 보이는 op 에서, 확인 화면이 대상을 숨기면 확인이 아니다.
    psummary = " ".join(f"{k}={v}" for k, v in (params or {}).items())
    target = f" — {ui.esc(psummary)}" if psummary else ""
    # 취소할 길과 켜질 탭(#760 G6-21) — 종전엔 빨간 버튼 하나뿐이라 멈추려면 브라우저
    # 뒤로 가기를 찾아야 했고, 내비는 아무 탭도 안 켰다. 출발 화면은 동작 spec 의 `back` 이
    # 준다(⑧ — 링크를 거는 화면이 곧 출발지다: home 의 slot-down 은 현황 `/infra`, Claude 계정의
    # claude-switch 는 `/infra/claude`). back 이 없는 op 는
    # 기록이 있으면 뒤로 가고, 링크가 새 탭으로 열려 기록이 없으면 링크대로 현황으로 간다.
    # 여기서 기본값을 만들지 마라 — 그 갈래가 사라진다.
    back = op.get("back")
    go_back = ("" if back else
               ' onclick="if(parent.esqNoteOver&amp;&amp;parent.esqNoteOver.shut(window))return false;if(history.length-1){history.back();return false}"')
    body = (
        f'{ui.alert("되돌리기 어려운 동작입니다", "확인하면 즉시 실행됩니다.")}'
        f'<div class="card"><form action="{ui.base()}/op" method="post">'
        f'{ui.hidden("name", name)}{ui.hidden("confirm", "1")}'
        f'{ui.hidden("token", token)}{hidden_params}'
        '<div class="btns end"><button type="submit" class="btn sm danger">'
        f'{ui.icon("warning")} 정말 실행: {ui.esc(name)}{target}</button></div></form>'
        f'<p class="meta"><a href="{ui.addr(ui.esc(back or perf_view.CHECK_PATH))}"'
        f'{go_back}>{ui.icon("arrow_back")} 취소 — 돌아가기</a></p></div>')
    return 200, ui.page("확인 필요", body, active=back or "/infra")


# 사내 망 링크 안내(이슈 #2294 사외 링크 설계 3.3). 도메인 응답은 code-server·미리보기·터미널 origin 을
# `/offsite/<호스트:포트>` 로 바꿔 내고(`config.outside_rewrite`), 이 화면이 원래 주소를 보인다. 호스트:포트는
# 사내 전용 origin 목록(`config.offsite_origin`)에 든 것만 받는다 — 목록 밖은 404 라 아무 주소나 띄우는 자리가 안 된다.
_OFFSITE_HOSTPORT = re.compile(r"(?:[0-9A-Za-z.-]+|\[[0-9A-Fa-f:.]+\])(?::\d{1,5})?")


# 주소 조각(`#…`)은 서버에 오지 않는다(이슈 #20059 판 3 리뷰) — 화면이 `location.hash` 를 원래 주소 셋(글·복사 칸·열기 링크)과 「열기」
# 폼의 `action` 에 잇는다. 폼을 보낸 주소에 조각이 있어야 302 로 간 `/show/…` 가 그것을 물려받는다(매뉴얼 비교의 `#<안내서>`).
OFFSITE_HASH_JS = """(function(){
  /* 서버가 그린 값을 실을 때 한 번 읽어 둔다 — 조각이 바뀌어도 겹쳐 붙지 않는다. 복사 칸은 브라우저가 되살린 값이 아니라 처음 값 */
  var t=[['offsite-text','textContent'],['offsite-url','value'],['offsite-open','href'],['offsite-show','href'],['offsite-register','action']]
    .map(function(x){var e=document.getElementById(x[0]);return e&&{e:e,p:x[1],base:x[1]==='value'?e.defaultValue:e[x[1]]}})
    .filter(Boolean);
  function apply(){t.forEach(function(x){x.e[x.p]=x.base+location.hash})}
  apply();window.addEventListener('hashchange',apply);
})();"""

# 이 기기에서 바로 열기(이슈 #20149) — 켠 기기(`settings_page.DIRECT_OPEN_KEY`)는 안내 화면이 실리자마자 원래 주소로 간다. `replace` 라 뒤로
# 가면 누르기 전 화면이고 다시 튀지 않는다. 주소는 이 스크립트 태그의 속성에서 읽는다 — 스크립트 글 속 주소는 응답 바꾸기가 바꾼다. `data-show`
# (등록된 서버를 관제소 주소로 여는 길)가 있으면 끈 기기는 그리로 간다. 첫 그림 전에 화면을 가리고 문서가 다 읽힌 뒤에 떠난다 — 읽는 중에 떠나면
# Chrome 이 나머지를 읽지 않아, 원래 주소가 답하지 않는 동안(망 밖) 빈 화면이 남는다(실측). 0.8초 안에 못 떠나면 화면이 보인다.
# 한 창 여러 칸의 칸 안이면 원래 주소를 새 창으로 연다 — 다른 출처는 칸에 싣지 않고, https 창의 칸은 http 주소를 막는다. 방금 누른 때만이다:
# 누른 것 없이 되살아난 칸이 스스로 창을 띄우지 않는다.
OFFSITE_JUMP_JS = """(function(){
  var s=document.currentScript,h=document.documentElement,on=false;
  try{on=localStorage.getItem('%s')==='1'}catch(e){}   /* 저장소를 막은 브라우저는 끔 */
  var to=s.getAttribute(on?'data-direct':'data-show');
  if(!to)return;
  function seen(){h.style.visibility=''}
  if(on&&window.top!==window){
    try{if(window.top.navigator.userActivation.isActive)window.top.open(to+location.hash,'_blank','noopener')}catch(e){}
    return;
  }
  h.style.visibility='hidden';setTimeout(seen,800);
  window.addEventListener('pageshow',function(e){if(e.persisted)seen()});
  document.addEventListener('DOMContentLoaded',function(){location.replace(to+location.hash)});
})();""" % settings_page.DIRECT_OPEN_KEY


def _offsite_esc(addr):
    """주소의 HTML 글 — `:` 를 글자 참조(`&#58;`)로 적는다. 안내 화면도 응답 바꾸기를 타는데 글자 그대로면 원래 주소가 다시
    `/offsite/` 로 바뀐다. 브라우저는 참조를 풀어 보이고 복사하고 열므로 사람에게는 원래 주소 그대로다."""
    return ui.esc(addr).replace(":", "&#58;")


def _offsite_original(target):
    """안내 화면 둘이 함께 쓰는 아래쪽 — 원래 주소로 열기·복사·주소 글, 도메인으로 열었으면 「이 기기에서는 다음부터 바로 열기」."""
    offsite_abs = _offsite_esc(target)
    copy_js = ("var i=document.getElementById('offsite-url');i.select();"
               "(navigator.clipboard?navigator.clipboard.writeText(i.value):Promise.reject())"
               ".then(function(){},function(){try{document.execCommand('copy')}catch(e){}});return false")
    # 화면이 원래 origin 에 닿는지 미리 재지 않는다(이슈 #20105) — 도메인은 공용 IP 라 Chrome 의 Local Network Access 가 권한 창
    # 없이는 사설 주소 요청을 막는다(실측). 그래서 바로 열기는 사람이 켠다.
    return ('<div class="btns">'
            f'<a class="btn sm" id="offsite-open" href="{offsite_abs}" target="_blank" rel="noopener noreferrer">원래 주소로 열기</a>'
            f'<button type="button" class="btn sm" onclick="{ui.esc(copy_js)}">주소 복사</button></div>'
            + (settings_page.direct_open_box("이 기기에서는 다음부터 바로 열기") if config.request_is_relay() else "")
            + f'<p><code id="offsite-text">{offsite_abs}</code></p>'
            f'<p><input id="offsite-url" type="text" readonly data-fresh-ignore value="{offsite_abs}" style="width:100%"></p>')


def _offsite_doc(title, body, target=""):
    """안내 화면 한 장. `target` 이 있고 도메인으로 온 요청이면 바로 열기 스크립트를 스타일시트 앞에 둔다 — 첫 그림 전에 가린다."""
    doc = ui.page(title, f'<div class="card">{body}</div><script>{OFFSITE_HASH_JS}</script>')
    if target and config.request_is_relay():
        css = '<link rel="stylesheet"'
        doc = doc.replace(css, f'<script data-direct="{_offsite_esc(target)}">{OFFSITE_JUMP_JS}</script>{css}', 1)
    return doc


def offsite_target(path, query=""):
    """`/offsite/<호스트:포트>/<나머지>` → 원래 주소(목록 밖·꼴이 틀리면 None). 스킴은 목록의 origin 것을 따른다."""
    if not path.startswith(config.OFFSITE_PATH):
        return None
    hostport, sep, rest = path[len(config.OFFSITE_PATH):].partition("/")
    if not _OFFSITE_HOSTPORT.fullmatch(hostport):
        return None
    origin = config.offsite_origin(hostport)
    if origin is None:
        return None
    target = origin + sep + rest + (f"?{query}" if query else "")
    if any(ord(c) < 0x21 or ord(c) == 0x7F for c in target):
        return None
    return target


def offsite_page(path, query=""):
    """(상태, 본문) — 사내 망 링크 안내 화면. 바로 열기를 켠 기기는 이 화면에 머물지 않는다(`OFFSITE_JUMP_JS`)."""
    target = offsite_target(path, query)
    if target is None:
        return 404, _not_found(path)
    return 200, _offsite_doc("사내 망 링크", '<p>사내 망이나 VPN 에서 열립니다.</p>' + _offsite_original(target), target)


def _infra_host(headers):
    """`/infra` 슬롯 링크의 호스트 — 사외 길 요청이면 관제소 주소의 호스트(요청 `Host` 는 `relay` 다, 이슈 #20059 판 3 설계
    4.3), 아니면 요청 `Host`. 슬롯 링크(`http://<호스트>:<포트>/esq/`)가 관제소 호스트에 붙어야 응답 바꾸기가 「이 머신 포트」로
    보고 `/offsite/http/…` 로 바꾼다."""
    if config.request_is_relay():
        return urllib.parse.urlsplit(config.OPS_SVC_BASE).netloc
    return headers.get("Host", "")


# 「이 머신 포트」 안내(이슈 #20059 판 3, 설계 4.3). 사외 길 응답은 관제소 호스트의 다른 포트(세션이 띄운 미리보기 서버 등)를
# `/offsite/<스킴>/<호스트:포트>/…` 로 바꿔 낸다(`config.port_origin`). 이 화면이 등록부(`showreg`)를 찾아 등록된 것은
# `/show/<열쇠>/…` 로 302, 안 된 것은 「열기」(POST, 폼 토큰) 한 번으로 등록해 연다. GET 은 등록하지 않는다. 지금 꼴
# `/offsite/<호스트:포트>`(code-server·미리보기 8100·터미널)는 첫 마디가 `http`·`https` 가 아니라 갈래가 섞이지 않는다.

def offsite_port(path, query=""):
    """`/offsite/<스킴>[@<PC>]/<호스트:포트>/<나머지>` → (origin, sub, pc) — sub 는 `<나머지>[?질의]`. 판정(`config.port_origin`) 밖·꼴이
    틀리면 None. `pc` 는 그 `localhost` 를 쓴 작업자 PC 다(`textlinks.url_href`, `showproxy._Far`) — 질의에 실으면 그 서버의 질의와 섞인다. 그
    PC 의 주소가 맞는지는 `offsite_route` 가 등록부로 본다."""
    if not path.startswith(config.OFFSITE_PATH):
        return None
    scheme, _s, rest = path[len(config.OFFSITE_PATH):].partition("/")
    hostport, _s, sub = rest.partition("/")
    scheme, at, pc = urllib.parse.unquote(scheme).partition("@")
    if at and not pc:
        return None
    origin = showreg._origin(f"{scheme}://{hostport}") or None if pc else config.port_origin(scheme, hostport)
    if origin is None:
        return None
    sub = sub + (f"?{query}" if query else "")
    if any(ord(c) < 0x21 or ord(c) == 0x7F for c in sub):
        return None
    return origin, sub, pc


def _offsite_port_page(path, query, origin, sub, why="", pc=""):
    """「이 머신 포트」 안내 화면 — 「열기」 폼(같은 주소로 POST)과 원래 주소 줄. `why`(등록 거절 까닭, 또는 등록된 행을 지금 못 여는
    까닭)가 있으면 머리에 상자를 두고 단추는 남긴다. 그때는 바로 열기를 켠 기기도 튀지 않는다 — 원래 주소도 안 열린다. 작업자 PC 의 서버(`pc`)는 이 브라우저가
    닿을 원래 주소가 없어 그 줄이 없다."""
    target = origin + "/" + sub if sub else origin
    port = origin.rsplit(":", 1)[1]
    alert = ui.alert("열 수 없다", why, "「열기」를 누르면 지금 이 포트를 쥔 서버로 다시 등록해 본다. "
                     "꺼졌으면 서버를 먼저 띄운다.") if why else ""
    where = f"작업자 PC {pcmark.label(pc)}" if pc else "관제소 PC"
    return _offsite_doc(f"{'작업자' if pc else '관제소'} PC 의 서버", (
        f'{alert}'
        f'<p>세션이 {where} 에 띄운 서버(포트 {ui.esc(port)})입니다. 「열기」를 누르면 관제소 주소로 열립니다. 내 로그인으로만 열립니다.</p>'
        f'<form method="post" action="{ui.addr(ui.esc(path + ("?" + query if query else "")))}" id="offsite-register">'
        f'{ui.hidden("token", auth.page_token())}'
        '<div class="btns"><button class="btn sm" type="submit">열기</button></div></form>'
        + ("" if pc else '<p class="meta" style="margin-top:16px">사내 망이나 VPN 에서는 원래 주소로도 열립니다.</p>'
           + _offsite_original(target))), "" if why or pc else target)


def offsite_hop_wanted(headers):
    """등록된 서버로 가는 `/offsite/<스킴>/…` GET 에 302 대신 `_offsite_hop` 을 낼까 — 도메인으로 온 문서 이동만. 글 속 그림이나 스크립트가
    부른 요청은 302 여야 `/show/` 의 바이트를 받는다. 칸(데스크톱 `wdslot=1`·폰 단계 `wdstage=1`)의 문서는 iframe 이라 따로 친다."""
    if not config.request_is_relay() or config.request_ticket() or not ui.chrome_on():
        return False
    dest = (headers.get("Sec-Fetch-Dest") or "").strip().lower()
    return (dest == "document" or ui.slot_on() or ui.stage_slot_on()
            or (not dest and "text/html" in (headers.get("Accept") or "")))


def _offsite_hop(target, show):
    """등록된 서버의 갈림 화면(셸 없는 작은 문서) — 바로 열기를 켠 기기는 원래 주소 `target` 으로, 끈 기기는 관제소 주소 `show` 로 곧바로
    간다. 글은 그 주소가 오래 안 열릴 때와 칸 안에서 새 창을 연 뒤에 보인다. 스크립트가 없으면 `show` 로 새로 고친다."""
    show_path, offsite_abs = _offsite_esc(ui.addr(show)), _offsite_esc(target)
    return (f'<!doctype html><html lang="ko"{view.root_attrs(ui.request_view())}><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">{view.boot_script()}'
            '<meta name="color-scheme" content="light dark"><title>여는 중</title>'
            f'<script data-direct="{offsite_abs}" data-show="{show_path}">{OFFSITE_JUMP_JS}</script>'
            f'<noscript><meta http-equiv="refresh" content="0;url={show_path}"></noscript>'
            '<body style="max-width:40em;margin:24px auto;padding:0 16px;font:calc(16px * var(--uz, 1))/1.6 sans-serif;word-break:keep-all">'
            '<p>원래 주소로 엽니다. 사내 망이나 VPN 에서 열립니다.</p>'
            f'<p><a id="offsite-show" href="{_offsite_esc(ui.addr(show))}" style="display:inline-block;padding:10px 0">관제소 주소로 열기</a></p>'
            f'<p><a id="offsite-open" href="{offsite_abs}" target="_blank" rel="noopener noreferrer" '
            'style="display:inline-block;padding:10px 0">원래 주소로 열기</a></p>'
            f'<script>{OFFSITE_HASH_JS}</script></body></html>')


def offsite_route(method, path, query, form, hop=False):
    """`/offsite/…` 한 건 → (상태, 본문, Location 또는 None). 새 꼴(이 머신 포트, 설계 4.3)은 등록됐고 지금 열리는
    것(`showreg.check_live`)은 `/show/` 로 302(`hop` 인 GET 은 `_offsite_hop` 화면), 등록됐지만 못 여는 것(꺼짐·다른 폴더가 물려받음)은 까닭과 「열기」 화면, 안 된 것은 「열기」
    화면이다 — GET 은 등록하지 않는다. POST 「열기」는 폼 토큰 뒤 `showreg.register` 하고 302(거절이면 까닭 화면). 지금 꼴은 GET 만
    (`offsite_page`) — POST 는 404 다. `Location` 은 앱 경로다(접두·도메인 주소는 `Handler.send_header` 몫)."""
    hit = offsite_port(path, query)
    if hit is None:
        if method != "GET":
            return 404, _not_found(path), None
        code, body = offsite_page(path, query)
        return code, body, None
    origin, sub, pc = hit
    if method == "POST":
        if not auth.form_ok((form.get("token") or [""])[0]):
            return 403, _page("토큰 불일치"), None
        try:
            conn = tracker.connect()
            try:
                if pc and not showreg.on_pc(conn, pc, origin):
                    return 404, _not_found(path), None
                row, _existing = showreg.register(conn, origin + "/" + sub, issue=None, title="", session="",
                                                  now=tracker._now(), pc=pc)
            finally:
                conn.close()
        except showreg.Refused as e:
            return 200, _offsite_port_page(path, query, origin, sub, why=str(e), pc=pc), None
        except sqlite3.Error as e:
            return 500, _page(f"등록하지 못했다: {e}"), None
        return 302, "", f"/show/{row['key']}/{sub}"
    try:
        conn = tracker.connect()
        try:
            if pc and not showreg.on_pc(conn, pc, origin):
                return 404, _not_found(path), None
            row = showreg.find_target(conn, origin, pc)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, _page(f"등록부를 읽지 못했다: {e}"), None
    why = showreg.check_live(row) if row is not None else ""
    if row is not None and not why:
        show = f"/show/{row['key']}/{sub}"
        return (200, _offsite_hop(origin + "/" + sub, show), None) if hop and not pc else (302, "", show)
    return 200, _offsite_port_page(path, query, origin, sub, why=showroute.why_text(row, why) if why else "", pc=pc), None


def screen_response(path, query):
    """사외 `/screen/<repo>/<sha>/<sub>` 한 건 → (상태, 바이트, content-type, 머리). 표로 온 요청에서만 부른다.

    몸은 8100 의 `/p/` 와 같은 `preview.resolve` 다(sha 고정·doc root 한정·만드는 둘·wpack·`.files`·git). 다른 것은
    둘 — 호스트 문서의 CTX 가 표가 든 사외 주소이고(엔진이 부르는 자산이 다시 표 주소로 온다), 머리가 `allow-same-origin`
    없는 격리(`isolate.csp`)다. 막힌 요청은 8100 과 같이 404·500 으로 접고 사유를 말하지 않는다(경로 존재 여부가 곧 정보다)."""
    ticket = config.request_ticket()
    outside = config.request_outside_base()
    if not outside.startswith(("https://", "http://")):
        # 바깥 origin 을 모르면 CSP 의 앞부분이 경로뿐인 출처가 된다 — 그런 머리를 내지 않고 없는 주소로 답한다.
        return 404, b"", "text/plain; charset=utf-8", _NOSNIFF
    try:
        repo, sha, sub = preview.split_path(path, "screen")
        ctx = f"/~{ticket}/screen/{repo}/{sha}"
        body, ctype = preview.resolve(repo, sha, sub, query, ctx=config.base_path() + ctx)
    except (preview.NotFound, codeview.NotFound, ValueError):
        return 404, b"", "text/plain; charset=utf-8", _NOSNIFF
    except Exception:
        traceback.print_exc()
        return 500, b"", "text/plain; charset=utf-8", _NOSNIFF
    # `repo`·`sha` 는 `resolve` 를 지난 등록된 키와 40자 hex 다 — 머리에 실어도 자유 입력이 아니다.
    return 200, body, ctype, (("Content-Security-Policy", isolate.csp(outside + ctx + "/")),
                              ("Referrer-Policy", "no-referrer")) + _NOSNIFF


# ── 미리 짓기 대상의 그리기 한 자리(이슈 #20060 판 3 작업 3) ─────────────────────────────────────────────
# 자주 여는 화면 다섯 갈래(`/` 뼈대, 지금 조각 다섯, 맨 `/issues`, `/merge`, 이슈 상세)의 그리기를 `render_target` 하나로
# 모았다. 라우트도 이것을 불러 같은 바이트를 낸다 — 미리 짓기 프로세스가 지은 본문과 콘솔이 직접 그린 본문이 갈리지 않게.
# 그리기 앞뒤의 부수 효과(세션 목록 데우기·갱신 걸기, 열람 기록, 감사 로그, 302 판정, 머리·보내기)는 라우트에 남는다.
# 그리는 데 쓰는 요청 지역 값은 모두 `ctx` 로 받는다(`target_ctx` 가 짓는다) — 짓기 프로세스에는 요청이 없다.
#
# ctx (JSON 으로 오가도 같아야 한다 — 튜플은 목록으로 돌아온다):
#   token  — 화면이 싣는 쓰기 토큰(`auth.page_token()`)
#   stamp  — [boot, seq] 화면 신선도 번호(`changes.stamp()`). `<body>` 의 `data-fresh-*` 가 이 값이다
#   dv     — [연결 회차, data_version] 또는 None(`changes.dv_key()`)
#   agents — {rows: {bg id: 행} | None, error: 사유, at: 캐시 시각, gen: 캐시 세대} 또는 None(캐시가 비었거나 낡았다 —
#            상세·`/merge` 는 짓지 않는다, `target_ready`)
#   lost   — [닿지 않는 PC 의 이름…](`pcmark.lost_pcs`)
#   shell  — {hk: {map, on, promo}, mine: [경로…], home: 경로, domain: 도메인 주소, domain_up: 이어져 있나} — 셸이 읽는 프로세스 캐시
#            (단축키·내 메뉴·첫 화면·도메인 주소)

# 「지금」 화면 조각 다섯(이슈 #20145 판 2, 5절) — 쪽은 이슈 화면으로 합쳤다. 열린 옛 「지금」 탭이 다시 받으면 빈 조각 한 줄을
# 낸다(`data-refetch` 없음 — 되풀이해 받지 않는다). 미리 짓기 대상이 아니다
OLD_NOW_FRAGS = ("/now/pins", "/now/next", "/now/cards", "/now/done", "/delegate/card")
OLD_NOW_GONE = ('<div class="nw-gone" role="status"><p class="meta">새로 열어 주세요 — 「지금」은 이슈 화면으로 합쳤다</p>'
                "</div>")


def target_kind(path):
    """미리 짓기 대상이면 갈래 이름(`issues`·`merge`·`detail`·`field`), 아니면 None. 상세는 동작 없는 이슈 주소다
    (`parse_issue_path` 가 가른다 — 라우트 갈래와 같은 잣대). `/` 는 이슈로 302 한다(#20145 판 2). 기술지원 창 `/field` 는
    열 때마다 창 목록·저장소 판정·세션 등록부를 새로 모아 2~3초 걸려 대상에 넣었다(이슈 #20242)."""
    if path == "/issues":
        return "issues"
    if path == "/merge":
        return "merge"
    if path == fieldstart.PATH:
        return "field"
    iid, action = parse_issue_path(path)
    return "detail" if iid is not None and not action else None


def _agents_ctx(rows, error=""):
    """ctx 의 `agents` 칸 — 행·사유에 지금 캐시의 시각·세대를 붙인다(저장소가 「지을 때의 세션 목록인가」를 견준다)."""
    with _agents_lock:
        at, gen = _agents_cache["at"], _agents_cache["gen"]
    return {"rows": rows, "error": error or "", "at": at, "gen": gen}


def _stamp_dv():
    """((boot, seq), dv_key) — 요청 안이면 들머리에 잡은 값(`changes.begin`), 밖이면 감시기 한 회차에서 둘을 함께 잰다."""
    if getattr(changes._REQ, "held", None) is not None:
        return changes.stamp(), changes.dv_key()
    w = changes._W
    return ((changes.BOOT, 0), None) if w is None else w.snap()


def _view_read():
    """보기 설정(이슈 #20317) — 가벼운 연결로 `view.state` 를 읽는다. 무엇이 실패하든 공장값이다(화면은 늘 뜬다)."""
    try:
        conn = auth.light_connect()
        try:
            return view.state(conn, auth.acting_user())
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — 보기 값 때문에 화면이 서면 안 된다
        return view.factory()


def target_ctx(key, *, agents=None):
    """지금 값으로 `render_target` 의 ctx 를 짓는다. `agents` 는 라우트가 이미 잰 (행, 사유)이다 — 주면 그 값을 싣는다.
    안 주면 세션 캐시를 묻지 않고 들여다본다(`PANEL_AGENTS_AGE` 안이면 행, 비었거나 낡았으면 None)."""
    del key                     # 대상마다 같은 꼴이다 — 열쇠는 부르는 쪽 꼴을 맞추려고 받는다
    stamp, dv = _stamp_dv()
    if agents is not None:
        a = _agents_ctx(*agents)
    else:
        with _agents_lock:
            rows, at, gen = _agents_cache["rows"], _agents_cache["at"], _agents_cache["gen"]
        age = time.time() - at
        a = ({"rows": rows, "error": "", "at": at, "gen": gen}
             if rows is not None and 0 <= age < PANEL_AGENTS_AGE else None)
    return {"token": auth.page_token(), "stamp": list(stamp), "dv": None if dv is None else list(dv), "agents": a,
            # 관제소 머신의 오늘(이슈 #20242) — `/field` 폼의 날짜 기본값·지난 창 표시가 이 날짜로 그려지고, 그 화면의 미리 짓기
            # 번호(`_pb_state`)에 들어가 날이 바뀌면 다시 지어진다
            "day": datetime.date.today().isoformat(),
            # 닿지 않는 PC 의 이름들(이슈 #20676) — 번호(`_pb_state`)에 들어가 드나들 때만 다시 지어진다. 그리기는 거울을 스스로 읽는다
            "lost": pcmark.lost_pcs(),
            "shell": {"hk": {"map": dict(ui.hotkeys()), "on": ui.hotkeys_on(), "promo": ui.hotkeys_promo()},
                      "mine": list(ui._MINE), "home": ui._HOME, "domain": ui.domain(), "domain_up": ui.domain_up(),
                      # 이은 폰이 있나(이슈 #20594) — 「폰 녹음」 칸이 서는 조건이라 바뀌면 지은 화면이 다시 지어진다
                      "phone": ui.app_phone(),
                      # 「도구 모두」 사람 차례·숨김(이슈 #20252) — 셸 값이라 지문(`state`)에 들어가 바뀌면 지은 화면이 다시 지어진다
                      "tools": ui.tools_shell(),
                      # 메뉴 이름(이슈 #20485) — 셸 값이라 지문에 들어가 바꾸면 다시 지어진다
                      "names": ui.names_shell(),
                      # 보기 설정(이슈 #20317) — 지은 문서 뿌리에 박힌다. 남긴 시각(`at`)이 지문에 들어가 바꾸면 다시 지어진다
                      "view": _view_read(),
                      # 따로 열기 단추·창 크기(이슈 #20297) — 셸 값이라 짓기 프로세스가 끼운다
                      "popout": ui.popout_shell(),
                      # 데스크톱 창을 여는 꼴(이슈 #20445 판 2) — 칸 하나 꼴 셸의 칸 문서는 머리에 조수 단추를 그린다. 지문에 들어가 바꾸면 다시 지어진다
                      "deskwin": ui.desk_window(),
                      # 폰 하단 끝 단추에 둔 것(이슈 #20544) — 지은 문서의 단추가 이 값이다
                      "slot": ui.phone_slot(),
                      # 켜진 하단 탭을 다시 누르면(이슈 #20564) — 지은 문서의 `<nav data-retap>` 가 이 값이다. 바꾸면 다시 지어진다
                      "retap": ui.nav_retap(),
                      # 하단 「검색」 칸을 누르면(이슈 #20619) — `<nav data-find>` 가 이 값이다
                      "find": ui.nav_find(),
                      # ＋ 단추의 부하(이슈 #20679) — `.fab` 의 `data-load`·`data-breath`·`data-users` 가 이 값이다
                      "fab": ui.fab_shell(),
                      # 내 링크(이슈 #20434) — 더하면 미리 지은 화면의 메뉴에도 선다
                      "links": ui.links_shell()},
            # 갱신이 실패 중인 캐시 이름 — 실패 기억은 이 프로세스 메모리라 짓기 프로세스는 그 낡음 알림을 못 그린다(miss 로 돌린다)
            "fails": cache.failing(),
            # 등록 판(이슈 #20089 작업 6) — 짓기 프로세스는 뜰 때의 기본 저장소 키·등록 사전을 쥐고 있어 이 값으로 따라온다
            "repos": config.repos_mark()}


def target_ready(key, ctx):
    """그 ctx 로 미리 지어도 되나 — 대상 경로이고, 세션 목록을 읽는 상세·`/merge` 는 ctx 에 목록이 있어야 한다."""
    kind = target_kind(key[0])
    return kind is not None and (kind not in ("detail", "merge") or ctx.get("agents") is not None)


# `render_target` 이 심고 되돌리는 스레드 지역 칸 — (객체, 칸 이름들)
_TARGET_LOCALS = ((auth._REQ, ("principal", "resolver", "caller", "token")),
                  (config._RB, ("value", "origin", "ticket")),   # 표(이슈 #20059) — 빠지면 그린 뒤 표가 지워져 접기·CORS 가 안 선다
                  (ui._REQ, ("chrome", "slot", "stage", "iwin", "iwin_post", "path", "hk", "scope", "peek", "query", "view")),   # 보는 저장소(이슈 #20179 판 4)·보기 설정(#20317)·이슈 창(#20445)
                  (changes._REQ, ("held", "dv")))
_UNSET = object()


def _locals_save():
    return [(obj, {n: getattr(obj, n, _UNSET) for n in names}) for obj, names in _TARGET_LOCALS]


def _locals_restore(saved):
    for obj, vals in saved:
        for n, v in vals.items():
            if v is _UNSET:
                if hasattr(obj, n):
                    delattr(obj, n)
            else:
                setattr(obj, n, v)


@onelook.look()          # 읽기만 한다 — 같은 것은 한 번만 읽는다(이슈 #20853)
def render_target(key, ctx, q=None, *, adopt_shell=False):
    """미리 짓기 대상 하나를 그린다 → (상태, 본문 str). `key = (경로, 사외 접두 | None, 꼴, 범위)`. 꼴은 크롬 켬 `True`,
    패널 `False`, 한 창 여러 칸의 칸 `"slot"`(이슈 #20088 — 크롬 켬의 한 꼴이다), 폰 단계 칸 `"stage"`(이슈 #20200 판 2 — 역시 크롬 켬의
    한 꼴), 이슈 창·따로 창 안 이슈 문서 `"iwin"`(이슈 #20445 — 크롬 끔의 한 꼴)이다. 범위는 기기가 기억한 보는 저장소의 범위 키
    (전체 None, 이슈 #20179 판 4) — 그리는 동안 `ui.scope()` 다. 잠시 보기(`?repo=`)는 질의라 미리 짓지 않으니 `q` 가 없으면 없음이고,
    라우트가 질의 붙은 주소로 부르면 그 요청의 잠시 보기를 그대로 둔다.

    ctx 를 이 스레드에 심고(쓰기 토큰·「누구」·요청 접두·크롬·지금 경로·단축키·신선도 번호) 그린 뒤 **심기 전 값으로
    되돌린다** — 요청 밖(짓기 프로세스)에서는 모두 빈 값으로, 라우트 안에서는 그 요청의 값으로 돌아간다. 예외도 그대로
    올린다(라우트가 지금처럼 실패 화면으로 접는다 — 짓기 쪽은 실패를 콘솔 직접 그리기로 넘긴다).

    `q` 는 라우트만 준다(질의 붙은 주소 — 미리 짓지 않는다). `adopt_shell` 은 짓기 프로세스 몫이다: 내 메뉴·첫 화면·
    「도구 모두」 차례 프로세스 캐시를 ctx 값으로 갈아 끼운다(다를 때만). 콘솔은 그 캐시의 주인이라 끼우지 않는다 — 그리는 사이 저장된 새
    값을 옛 ctx 가 되덮으면 안 된다. 세션 목록은 ctx 값만 읽는다 — 묻거나 갱신을 걸지 않는다."""
    path, prefix, form, scope_key = key
    kind = target_kind(path)
    if kind is None:
        raise ValueError(f"미리 짓기 대상이 아니다: {path}")
    q = q or {}
    shell = ctx.get("shell") or {}
    if adopt_shell:
        ui.set_app_phone(shell.get("phone"))       # 「폰 녹음」 칸(이슈 #20594) — 내 메뉴보다 먼저(모집단)
        mine = tuple(shell.get("mine") or ())
        if mine != ui._MINE:
            ui.set_mine(mine)
        if (shell.get("home") or "") != ui._HOME:
            ui.set_home(shell.get("home") or "")
        tools = shell.get("tools") or {}
        if tools != ui.tools_shell():              # 「도구 모두」 차례·숨김(이슈 #20252)·묶음 이름·지운 묶음(#20514) — 저장 뒤 짓기 프로세스도 따라온다
            ui.set_tools(tools.get("order") or (), tools.get("hide") or (), tools.get("names"), tools.get("gone") or (), tools.get("team"))
        names = shell.get("names") or {}
        if names != ui.names_shell():              # 메뉴 이름(이슈 #20485) — 저장 뒤 짓기 프로세스도 따라온다
            ui.set_names(names.get("name") or {}, names.get("tab") or {})
        ui.set_domain(shell.get("domain") or "")
        up = bool(shell.get("domain_up"))
        if up != ui.domain_up():                   # 짓기 프로세스에는 중계 스레드가 없다 — 콘솔이 잰 값으로 답한다
            ui.set_domain_up_source(lambda: up)
        pop = shell.get("popout") or {}
        if pop and pop != ui.popout_shell():       # 따로 열기 단추·창 크기(이슈 #20297) — 저장 뒤 짓기 프로세스도 따라온다
            ui.set_popout(bool(pop.get("btn", True)), pop.get("size") or "mid",
                          "window" if pop.get("code", True) else "page", "window" if pop.get("link", True) else "page")
        ui.set_desk_window(shell.get("deskwin"))   # 데스크톱 창 꼴(이슈 #20445 판 2) — 칸 문서 머리의 조수 단추가 이 값을 따른다
        ui.set_phone_slot(shell.get("slot"))       # 폰 하단 끝 단추(이슈 #20544)
        ui.set_nav_retap(shell.get("retap"))       # 켜진 하단 탭을 다시 누르면(이슈 #20564)
        ui.set_nav_find(shell.get("find"))         # 하단 「검색」 칸을 누르면(이슈 #20619)
        fab = shell.get("fab") or {}
        ui.set_fab(fab.get("load"), fab.get("breath"), fab.get("users"), fab.get("pcs"))   # ＋ 단추의 부하(이슈 #20679)
        mine_links = shell.get("links") or []
        if mine_links != ui.links_shell():         # 내 링크(이슈 #20434) — 더하고 지운 것을 짓기 프로세스도 따라온다
            ui.set_my_links(mine_links)
        config.adopt_repos(ctx.get("repos"))       # 콘솔의 등록 판 — 첫 등록 뒤 재시작 없이 상세가 그 저장소를 안다(이슈 #20089)
    saved = _locals_save()
    try:
        auth.bind_request({})
        auth.bind_page_token(ctx.get("token") or "")
        config.set_request_base(prefix, None)
        ui.set_chrome(bool(form) and form != "iwin")    # 꼴 글자 `"iwin"` 은 참이다 — 그대로 두면 미리 지은 판에 레일이 선다
        ui.set_slot(form == "slot")
        ui.set_stage_slot(form == "stage")
        ui.set_iwin(form == "iwin")
        ui.set_request_path(_app_path(path))
        ui.set_scope(scope_key, ui.peek() if q else None)
        hk = shell.get("hk")
        if hk is not None:
            ui.bind_request_hotkeys(hk.get("map") or {}, hk.get("on", True), hk.get("promo", True))
        if shell.get("view") is not None:
            ui.bind_request_view(shell["view"])
        changes._REQ.held = tuple(ctx["stamp"])
        dv = ctx.get("dv")
        changes._REQ.dv = None if dv is None else tuple(dv)
        return _draw_target(kind, path, ctx, q)
    finally:
        _locals_restore(saved)


def _qint(q, name):
    """숫자만 통과(토스트 칸 `added`·`renamed` — 라우트 들머리와 같은 폭). 임의 문자열이 토스트로 화면에 오르면 안 된다."""
    raw = (q.get(name) or [""])[0]
    return int(raw) if raw.isdecimal() else None


def _draw_target(kind, path, ctx, q):
    token = ctx.get("token") or ""
    a = ctx.get("agents")
    if kind == "field":
        # 기술지원 창(이슈 #20242) — 폼의 오늘은 ctx 의 날짜(번호와 같은 값), 창 목록의 「지금」은 그릴 때 지금이다
        day = ctx.get("day")
        return 200, fieldstart.render_page(token, today=datetime.date.fromisoformat(day) if day else None)
    if kind == "issues":
        return 200, flow_view.render_page(token, q=(q.get("q") or [""])[0], added=_qint(q, "added"),
                                          nx=(q.get("nx") or [""])[0], t=flow_view.tab_param(q), asked=flow_view.asked_param(q), pc=flow_view.pc_param(q))
    if kind == "merge":
        rows = a.get("rows") if a else None

        def agents():
            # `_merge_agents` 의 ctx 판 — 비었으면 던져 판정이 ""(단추를 세움)로 접힌다. 갱신 걸기는 라우트 몫이다.
            if rows is None:
                raise RuntimeError("세션 목록 캐시가 비었다 — 요청 밖에서 데운다")
            return list(rows.values())
        return 200, merge_queue.render_page(token, pushed=(q.get("pushed") or [""])[0] == "1",
                                            raced=(q.get("raced") or [""])[0] == "1",
                                            show_all=(q.get("all") or [""])[0] == "1", agents=agents,
                                            page=(q.get("page") or ["1"])[0], at=(q.get("at") or [None])[0],
                                            q=(q.get("q") or [""])[0].strip())
    # detail
    iid = parse_issue_path(path)[0]
    rows, agents_error = (a.get("rows"), a.get("error") or "") if a else (None, "세션 목록 캐시가 비었다")
    # editlog(이슈 #142 3항) — 숫자 밖 값은 0(편집 없음)으로 접는다: 404 로 죽이면 손으로 만든 낡은 링크가 상세
    # 전체를 막는다.
    try:
        editlog = int((q.get("editlog") or ["0"])[0])
    except ValueError:
        editlog = 0
    return issues.render_issue_detail(
        token, iid, agents=rows,
        agents_error=agents_error,
        back=(q.get("back") or ["/issues"])[0],
        edit=(q.get("edit") or [""])[0] == "1",
        editlog=editlog, renamed=_qint(q, "renamed"),
        # 한 번 누름이 돌려보낸 까닭(이슈 #1487 결정 19) — 렌더 한 번에만 쓰고 저장하지 않는다.
        # 값 이름은 `issues.LOOKS` 안에서만 받는다(render_issue_detail 이 거른다)
        look=(q.get("look") or [""])[0],
        fresh=(q.get("fresh") or [""])[0] == "1",
        # 한 번 누름이 띄운 bg 앞 8자(결정 10) — 꼴(16진 8자)과 최신 세션 행은 issues 가 본다
        launched=(q.get("launched") or [""])[0],
        # 요건 조작 302 의 알림 코드(이슈 #1556) — 꼴은 req_card.toast_text 가 잰다
        rq=(q.get("rq") or [""])[0],
        # 새 이슈 판 JS 없는 길의 첨부 실패(이슈 #2344 판 3) — 첨부 카드 위 알림, 렌더 한 번에만
        upfail=(q.get("upfail") or [""])[0] == "1",
        # 저장소를 바꾸고 온 길(이슈 #20028) — 앞 키(빈 값은 안 고름)와 갈래. 값은 repo_pick.moved_note 가 잰다
        repoed=(q.get("repoed") or [""])[0], repoed_kind=(q.get("repoed_kind") or [""])[0])



# ── 미리 짓기 연결(이슈 #20060 판 3 작업 5) ──────────────────────────────────────────────────────────────
# 저장소·판정·짓기 프로세스는 `prebuild.Manager` 다. 여기는 콘솔 값을 넣는 손잡이와 기동만 둔다. `_PREBUILD` 가 None 이면
# (시험·도구·끈 사이트) 다섯 갈래는 지금처럼 `render_target` 으로 직접 그린다 — `main()` 만 켠다.
_PREBUILD = None
PREBUILD_WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prebuild_worker.py")


# 이슈 상세가 보이는 그 이슈의 것(이슈 #20669) — 이 가운데 하나라도 바뀌면 지어 둔 상세를 먼저 내지 않는다. 이슈 행과 결정, 머지 요청은
# 있던 행이 바뀌므로 값으로, 나머지는 쌓이기만 하니 마지막 번호와 수로 견준다. 모두 합쳐 몇 ms 다(부하 평균 40 에서 7~9ms, 짓기는 1초 안팎)
_PB_OWN_SQL = (
    "SELECT * FROM issue WHERE id=?",
    "SELECT id, state, answer_opt, answered_at, deferred_at, carried_to FROM issue_decision WHERE issue_id=? ORDER BY id",
    "SELECT id, state, updated FROM merge_request WHERE issue_id=? ORDER BY id",
) + tuple(f"SELECT MAX(id), COUNT(*) FROM {t} WHERE issue_id=?"
          for t in ("issue_log", "issue_report", "issue_file", "issue_commit", "issue_session", "issue_chat", "issue_stage_log")) + (
    # 아래는 바뀌어도 이 이슈의 변경 사건이 안 서거나(선행이 닫힘, 머지 단계) 선 화면을 한 번 더 싣게 하는 것(권한 요청)이다 — 상세는 스스로
    # 고치는 주기가 없어 옛 판이 서면 다시 열 때까지 남는다. 여기에 「모든 이슈의 변경」을 넣지는 마라 — 쓰기마다 새로 짓던 때로 돌아간다
    "SELECT issue_id, dep_id, proposed FROM issue_dep WHERE issue_id=?1 OR dep_id=?1 ORDER BY 1, 2",
    # 관계 칸과 머리 줄이 이름·상태로 말하는 이웃 — 선행·후행, 부모·자식, 온 곳·여기서 난 것, 요건·요건에 달린 것(화면처럼 `issue_task` 로 읽는다)
    "WITH me AS (SELECT parent_id p, from_id f, req_id r FROM issue WHERE id=?1), kin(id) AS ("
    "SELECT p FROM me UNION SELECT f FROM me UNION SELECT r FROM me"
    " UNION SELECT dep_id FROM issue_dep WHERE issue_id=?1 UNION SELECT issue_id FROM issue_dep WHERE dep_id=?1"
    " UNION SELECT id FROM issue_task WHERE parent_id=?1 UNION SELECT id FROM issue_task WHERE from_id=?1 UNION SELECT id FROM issue_task WHERE req_id=?1)"
    " SELECT i.id, i.state, i.title, i.tags, (SELECT group_concat(m.id || m.state) FROM merge_request m WHERE m.issue_id=i.id)"
    " FROM kin JOIN issue_task i ON i.id=kin.id ORDER BY i.id",
    # 열린 권한 요청 — 마감과 맥박(`changes.PERM_STALE_S`)이 지나면 DB 가 안 바뀌어도 닫힌 것이다
    "SELECT id, expires_at > strftime('%Y-%m-%dT%H:%M:%S','now','localtime'), COALESCE(seen_at, created_at) >="
    f" strftime('%Y-%m-%dT%H:%M:%S','now','localtime','-{changes.PERM_STALE_S} seconds') FROM perm_ask WHERE state='pending' AND EXISTS ("
    "SELECT 1 FROM issue_session s WHERE s.issue_id=? AND (s.claude_sid=session_id OR s.bg_id=substr(session_id,1,8))) ORDER BY id",
    "SELECT s.mr_id, COUNT(*), COUNT(s.ended_at) FROM merge_stage s JOIN merge_request m ON m.id=s.mr_id WHERE m.issue_id=? GROUP BY s.mr_id",
    "SELECT p.mr_id, p.updated FROM merge_progress p JOIN merge_request m ON m.id=p.mr_id WHERE m.issue_id=? ORDER BY 1",
    "SELECT id, state FROM issue_summary WHERE issue_id=? ORDER BY id",
    # 글끼리의 관계(이슈 #20705)만 바뀌면 `updated` 는 그대로라 값으로 본다
    "SELECT MAX(id), COUNT(*), MAX(updated), group_concat(CASE WHEN fate<>'' THEN id || ':' || fate || ':' || ifnull(fate_row,'') END)"
    " FROM issue_session_chat WHERE issue_id=?",
    "SELECT MAX(id), COUNT(*), MAX(updated) FROM session_ctl WHERE issue_id=?",
    "SELECT MAX(id), COUNT(*), MAX(updated) FROM work WHERE issue_id=?",
    "SELECT MAX(id), COUNT(*), COUNT(done_at) FROM human_todo WHERE issue_id=?",
    "SELECT MAX(id), COUNT(*), COUNT(fired_at), COUNT(canceled_at) FROM launch_sched WHERE issue_id=?",
    "SELECT project_id FROM issue_project WHERE issue_id=? ORDER BY 1",
    "SELECT milestone_id FROM issue_milestone WHERE issue_id=? ORDER BY 1",
    "SELECT * FROM team_ask WHERE issue_id=?", "SELECT op_id, state FROM team_pending WHERE issue_id=? ORDER BY 1",
    # 이 일 지켜보기(이슈 #20791) — 폰에서 그만뒀거나 폰이 그렸다는 말이 온 것. 켜진 동안은 오늘 날짜도 든다(줄이 「내일 06:20까지」라고 말한다)
    "SELECT id, state, until, sent_at<>'', CASE state WHEN 'on' THEN date('now','localtime') END FROM live_watch WHERE issue_id=? ORDER BY id DESC LIMIT 1",
    "SELECT d.phone_id, d.watch_id, d.blocked FROM live_drawn d JOIN live_watch w ON w.id=d.watch_id WHERE w.issue_id=? AND w.state='on' ORDER BY 1",
) + customer_doors.OWN_SQL      # 머리의 고객 줄(이슈 #20796)


def _pb_rows(conn, q, iid):
    """지문 물음 하나의 행들 — 표가 아직 없으면(쓰는 기능을 켤 때 만드는 표) None 을 값으로 삼는다. 그 밖의 실패는 그대로 올린다."""
    try:
        return [tuple(r) for r in conn.execute(q, (iid,))]
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return None
        raise


def _pb_own(iid):
    """그 이슈의 것의 지문 — 못 읽으면 None(먼저 내지 않는다)."""
    try:
        conn = auth.light_connect()
        try:
            got = [_pb_rows(conn, q, iid) for q in _PB_OWN_SQL]
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — 지문을 못 읽어도 화면은 새로 지어 낸다
        return None
    return hashlib.sha1(repr(got).encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _pb_state(ctx, epoch, key=None):
    """저장소가 견주는 번호 묶음(`prebuild.State`) — DB 번호, 캐시 무효화 회차, 토큰·셸·등록 판 값 지문, 화면 신선도 번호, 세션 목록 무효화 세대 등.
    dv 를 모르면 None(짓지도 내지도 않는다). 회차는 DB 를 안 쓰고 캐시만 지우는 쓰기(세션 끄기 뒤 목록 캐시 지우기 등)를, 지문은
    토큰 교체·단축키·내 메뉴 값을 잡는다. 신선도 번호(`stamp`)는 DB 를 안 쓰고 오르는 번호(권한 요청 만료의 `perms`)를 잡는다 —
    지어 둔 본문의 `data-fresh-seq` 가 뒤지면 긴 대기가 곧바로 돌아와 새로고침이 같은 옛 본문을 받는 고리가 된다.
    세대는 상세·`/merge` 만 싣는다 — `invalidate_agents`(띄우기·깨우기·끄기 뒤)는 라우트의 `_agents_shown` 이 곧바로 다시 채워
    ctx 에 행이 있으니, 세대가 번호에 없으면 옛 본문이 나간다(캐시 시각만 바뀐 10초 갱신은 `_pb_agents_gen` 몫 — 내고 다시 짓기)."""
    if ctx.get("dv") is None:
        return None
    sig = hashlib.sha1(json.dumps([ctx.get("token"), ctx.get("shell"), ctx.get("repos"), ctx.get("lost") or []], sort_keys=True,
                                  ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    gen = None
    kind = target_kind(key[0]) if key is not None else None
    if kind in ("detail", "merge"):
        gen = (ctx.get("agents") or {}).get("gen")
    # 먼저 내기(이슈 #20669) — 목록과 머지 화면은 선 뒤 스스로 고치고, 상세는 통째로 다시 싣는 화면이라 그 이슈의 것이 바뀌면 새로 짓는다.
    # 기술지원 창은 스스로 고치는 길이 없어 먼저 내지 않는다. `/field` 는 오늘 날짜가 폼 기본값·지난 창 표시에 박힌다 — 날이 바뀌면 DB 가
    # 같아도 다시 짓는다(이슈 #20242)
    own, first = None, kind in ("issues", "merge")
    if kind == "field":
        own = ctx.get("day")
    elif kind == "detail":
        own = _pb_own(parse_issue_path(key[0])[0])
        first = own is not None
    return prebuild.State(tuple(ctx["dv"]), epoch, sig, tuple(ctx.get("stamp") or ()), gen, tuple(ctx.get("fails") or ()), own, first)


def _pb_agents_gen(key, ctx):
    """세션 목록 세대 — 상세·`/merge` 만 읽는다. 행이 없으면 None(비었다), 있으면 (무효화 세대, 캐시 시각). 그 밖 화면은 늘 "-"."""
    if target_kind(key[0]) not in ("detail", "merge"):
        return "-"
    a = ctx.get("agents")
    return None if not a or a.get("rows") is None else (a.get("gen"), a.get("at"))


def _pb_ctx(key, agents=None):
    """(ctx, state, agents_gen) — 회차는 ctx(번호) 보다 먼저 읽는다: 그 사이 무효화가 끼면 옛 회차로 적혀 다음 요청이 새로 짓는다."""
    epoch = cache.epoch()
    ctx = target_ctx(key, agents=agents)
    return ctx, _pb_state(ctx, epoch, key), _pb_agents_gen(key, ctx)


def _pb_direct(key, ctx):
    return render_target(key, ctx)


def _pb_kick(names):
    """지어 둔 본문의 낡은 캐시 갱신을 건다 — 수집 함수를 몰라 못 건 이름을 돌려준다."""
    return [n for n in names if not cache.kick(n)]


def _pb_warm(key, done):
    """수집 함수를 모르는 캐시 몫 — 요청 밖 스레드에서 그 화면을 콘솔이 한 번 그려(본문은 버린다) 그리기가 거는 갱신을 건다.
    그 뒤로는 수집 함수를 안다(`cache._FETCH`)."""
    def run():
        try:
            ctx = target_ctx(key)
            if target_ready(key, ctx):
                render_target(key, ctx)
        except Exception:  # noqa: BLE001 — 데우기 실패는 화면에 닿지 않는다
            traceback.print_exc()
        finally:
            done()
    threading.Thread(target=run, name="prebuild-warm", daemon=True).start()


def _pb_extra():
    """손댈 이슈 — 열린 결정(밀어 두지 않은 것)이 있거나 세션이 도는(세션 목록 캐시에 산) 이슈 번호. 읽기만 한다.
    `prebuild.DETAIL_CAP` 이 0(기본)이면 부르지 않는다. 다시 짓기 물결마다 불리니 스키마·이전을 도는 `tracker.connect` 대신
    가벼운 연결(`auth.light_connect`)로 연다."""
    rows = peek_agents(max_age=PANEL_AGENTS_AGE)[0] or {}
    conn = auth.light_connect()
    try:
        out = [r[0] for r in conn.execute(
            "SELECT issue_id FROM issue_decision WHERE state='open' AND deferred_at IS NULL AND issue_id IS NOT NULL"
            " GROUP BY issue_id ORDER BY MAX(id) DESC")]
        ids = [str(i)[:8] for i in rows if i]
        if ids:
            marks = ",".join("?" * len(ids))
            out += [r[0] for r in conn.execute(
                f"SELECT issue_id FROM issue_session WHERE bg_id IN ({marks}) GROUP BY issue_id ORDER BY MAX(id) DESC",
                ids) if r[0] not in out]
        return out
    finally:
        conn.close()


def _pb_detail_key(iid, like):
    path = f"/issues/{int(iid)}"
    return (path, like[1], like[2], like[3]) if like is not None else (path, None, True, None)


# 먼저 내기 시간(`prebuild.first_s`, 이슈 #20669) — 요청마다 읽으니 DB 번호가 그대로면 앞 값을 쓴다(설정 저장도 팀 동기화도 커밋이라 번호가
# 오른다). 번호와 값은 한 튜플로 갈아 끼우고 잠금 안에서만 만진다.
_PB_FIRST_LOCK = threading.Lock()
_PB_FIRST = [(None, 0.0, 0.0)]


def _pb_times():
    """(먼저 내기 시간, 오래 안 연 목록을 먼저 낼 나이) 초 — 끔이거나 못 읽으면 0(#20669 앞의 판정 그대로)."""
    dv = changes.dv_key()
    if dv is None:
        return 0.0, 0.0                     # DB 번호를 모르면 지어 둔 것을 어차피 안 낸다
    with _PB_FIRST_LOCK:
        at, *got = _PB_FIRST[0]
    if at == dv:
        return tuple(got)
    try:
        conn = auth.light_connect()
        try:
            got = tuple(float(defaults.get(conn, k)) for k in ("prebuild.first_s", "prebuild.keep_s"))
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — 설정을 못 읽어도 화면은 뜬다
        return 0.0, 0.0
    with _PB_FIRST_LOCK:
        _PB_FIRST[0] = (dv, *got)
    return got


def _pb_first():
    return _pb_times()[0]


def _pb_keep():
    return _pb_times()[1]


# 안 여는 동안에도 지어 두는 목록의 열쇠(이슈 #20853) — 콘솔이 다시 떠도(배포가 하루 몇 번이다) 첫 목록이 지어져 있게 캐시 폴더에 남긴다. 지워져도 한 번 기다릴 뿐이다
_PB_KEPT = "prebuild-kept"


def _pb_kept():
    """앞 콘솔이 남긴 `[(열쇠, 연 때)…]` — 꼴이 지금 열쇠와 다른 것은 버린다."""
    out = []
    try:
        got = cache.load(_PB_KEPT, ttl=float("inf"))
        for key, at in (got[0] if got else ()):
            path, base, form, scope_key = key
            if (isinstance(path, str) and target_kind(path) == "issues" and isinstance(form, (bool, str))
                    and all(x is None or isinstance(x, str) for x in (base, scope_key))):
                out.append(((path, base, form, scope_key), float(at)))
    except (TypeError, ValueError):
        return []
    return out


def _pb_keep_save(rows):
    cache.save(_PB_KEPT, [[list(key), at] for key, at in rows])


# 화면이 스스로 보내는 기록(이슈 #20669) — 화면에 보이는 것을 바꾸지 않으니 「사람이 눌렀다」로 치지 않는다. 세면 화면을 볼 때마다 지어 둔 것이
# 모두 버려진다(이틀에 「봤다」 2,168번, 사람의 답 51번). 이슈 목록의 「봤음」 단추(`/issues/<번호>/seen`)는 사람이 누르고 행이 바뀌니 여기 없다.
# 하나를 빠뜨려도 한 번 더 지을 뿐 옛 화면이 서지는 않는다. 「여기서 묻기」(`/here/ask`)는 답을 흘리는 몇 분 내내 처리 중이라 세면 그동안 아무 화면도
# 먼저 못 나간다 — 문답은 그 판이 스스로 그리고 이 화면들에는 안 보인다. 사진(이슈 #20792)은 한 장과 조각마다 요청이 하나라 받는 동안은 세지 않고,
# 다 보낸 것(브라우저의 넣기, 앱의 `photo/state`)만 센다
_MARK_POST_RE = re.compile(r"/webpush/(?:seen|resolved)|/api/app/(?:seen|push|watch|glance|test/got|files/(?:beat|list|done))|/(?:talk|secretary)/\d+/seen|/issues/\d+/talk/(?:seen|pair-seen|draft(?:/(?:file|move))?)|/search/open"
                           r"|/keys/used|/here/ask|/thoughts/seen|/secret/check|/decisions/seen|/app/share/photo/[0-9a-f]{32}/\d+|/api/app/photo/(?:new|part)")


# 결정 답을 보내는 길 — 화면을 떠나며 보내면(`sendBeacon`) 막혀도 말할 화면이 없다(`_gate_lost_answer`)
_DECISION_SEND_RE = re.compile(r"/decisions/\d+/(?:answer|defer|reopen|flip)|/issues/\d+/decisions/(?:answers|accept-proposals)")


def _human_press(path, headers):
    """사람이 브라우저에서 누른 쓰기인가 — 토큰 머리가 없거나 브라우저 머리(`Sec-Fetch-Site`)가 있는 POST 이고, 기록만 남기는 표지가 아니다.
    다른 PC 의 심박(`/api/pcs/run-update`)과 명령행은 토큰 머리로 오고 브라우저 머리가 없다. `_req_src` 로는 못 가른다 — 심박도 `web` 이다."""
    if headers.get("X-Watchdog-Token") and not headers.get("Sec-Fetch-Site"):
        return False
    return _MARK_POST_RE.fullmatch(_app_path(path.partition("?")[0])) is None


def _pb_log(msg):
    print(f"[prebuild] {msg}", file=sys.stderr, flush=True)


def prebuild_manager(spawn=None, *, fp=None, **kw):
    """콘솔 손잡이를 꽂은 `prebuild.Manager` — `spawn` 을 안 주면 진짜 짓기 프로세스(`python3 prebuild_worker.py`, 콘솔과 같은
    작업 디렉터리·환경)를 띄운다. 캐시 자리·DB 자리·게이트 로그 자리는 환경으로 따로 넘긴다 — 시험·사본 콘솔은 import 뒤에
    프로세스 안에서 `cache.CACHE_DIR`·`gatelog.DIR` 을 바꾸므로 물려받은 환경만으로는 짓기 프로세스가 없는 캐시 자리를
    읽고(늘 miss) 라이브 게이트 로그를 본다(링크가 빠진다, 이슈 #20120). 시험은 가짜 `spawn`·`Proc` 을 준다."""
    proc = kw.pop("proc", None)
    if proc is None:
        env = dict(os.environ, WATCHDOG_CACHE_DIR=cache.CACHE_DIR, WATCHDOG_TRACKER_DB=tracker.DB_PATH,
                   WATCHDOG_GATE_LOG_DIR=gatelog.DIR)
        proc = prebuild.Proc(spawn or prebuild.spawner([servepy.running(), PREBUILD_WORKER], env=env),
                             prebuild_worker.fingerprint() if fp is None else fp, log=_pb_log)
    return prebuild.Manager(
        proc, snapshot=_pb_ctx, direct=_pb_direct, ready=target_ready, kick=_pb_kick, busy=cache.refreshing,
        warm=_pb_warm, kind=lambda key: target_kind(key[0]), extra=_pb_extra, detail_key=_pb_detail_key, log=_pb_log,
        first=_pb_first, **{"keep": _pb_keep, "kept": _pb_kept(), "keep_save": _pb_keep_save, **kw})


def _prebuild_start():
    """미리 짓기를 켠다(`main` 몫) — 끈 사이트(`config.prebuild_on`)면 None. 짓기 프로세스는 관리 스레드가 띄운다."""
    global _PREBUILD
    if not config.prebuild_on():
        _pb_log("꺼짐 — [console] prebuild = false 또는 WATCHDOG_PREBUILD=0")
        return None
    mgr = prebuild_manager()
    changes.on_change(mgr.on_change)
    mgr.start()
    _PREBUILD = mgr
    return mgr


# ── 메뉴 숫자 연결(이슈 #20115) ──────────────────────────────────────────────────────────────────────────
# 셈과 들고 있기는 `menucount` 다. 여기는 연결 열기, 이슈 셈을 짓기 프로세스에 맡기기, 기동만 둔다.

def _menu_db(fn):
    """가벼운 연결을 한 번 열고 닫으며 센다 — 바퀴를 넘어 연결을 쥐지 않는다."""
    conn = auth.light_connect()
    try:
        return fn(conn)
    finally:
        conn.close()


def _menu_issues():
    """이슈 셈 — 짓기 프로세스에 묻고, 미리 짓기가 꺼졌거나 아직 안 떴으면 여기서 센다. 낡은 캐시는 화면 짓기처럼 콘솔이 갱신을 건다."""
    mgr = _PREBUILD
    got = None if mgr is None else mgr.ask({"op": "menu-issues", "repos": config.repos_mark()})
    if got is None:
        return _menu_db(menucount.issue_count)
    if not got.get("ok"):
        raise RuntimeError(got.get("error") or "짓기 프로세스가 못 셌다")
    _pb_kick(got.get("stale") or ())
    return menucount.Tally(got["n"], got["rows"], bad=got.get("bad") or 0, by=got["by"], bad_by=got.get("bad_by") or {},
                           field_n=got.get("field_n") or 0, field_bad=got.get("field_bad") or 0,
                           field_by=got.get("field_by") or {})


def menu_counter(**kw):
    """콘솔 손잡이를 꽂은 `menucount.Counter` — 셈 함수는 부를 때 찾는다(시험이 갈아 끼운다)."""
    return menucount.Counter({menucount.ISSUES: _menu_issues,
                              menucount.DECISIONS: lambda: _menu_db(menucount.decision_count),
                              menucount.MERGE: lambda: _menu_db(menucount.merge_count),
                              menucount.TALK: lambda: _menu_db(menucount.talk_count),
                              menucount.TODOS: lambda: _menu_db(menucount.todo_count)},
                             mark=lambda: _menu_db(menucount.issue_mark), lists=menucount.SessionList(),
                             seq=changes.stamp, **kw)


MENU = menu_counter()
tooldoor.MENU = MENU      # 문의 「멈춘 이슈」는 메뉴 숫자 셈이 든 값을 읽는다(이슈 #20434 판 2)
statusbar.BOARD.menu = lambda: MENU.view()       # 상태 표시줄의 「결정」·「내 차례」가 메뉴 숫자와 같은 값을 읽는다(이슈 #20109)
scope_picker.MENU = lambda: MENU.view()          # 고르개 판의 줄마다 손댈 것·「다른 저장소 n」도 같은 값(이슈 #20179 판 4 작업 7)
statusbar.BOARD.agents = lambda: (_agents_warm(), peek_agents(PANEL_AGENTS_AGE)[0])[1]       # 뒤 대화 칸 신호(`turns`, 이슈 #20156)가 읽는 산 목록 — 묻지 않고 낡으면 요청 밖에서 데운다


def _term_boot():
    """터미널의 기동 한 번 `term-boot`(이슈 #20898) — 없는 사이에 끝난 셸의 기록을 닫고, 그사이 바뀐 설정을 산 셸에 맞춘다."""
    termdoor.start()


def _menu_count():
    """메뉴 숫자 데몬 스레드 `menu-count`(`main` 몫) — 5초마다, 변경 번호가 오르면 바로 센다. 미리 짓기를 켠 뒤에 띄운다."""
    return menucount.start_thread(MENU)


RELAY_UP_PATH = "/relay/up"      # `bin/console-app-open` 의 `RELAY_UP_PATH` 와 같은 값 — 처리기는 저장소 모듈을 안 싣는다


def relay_up_reply():
    """`/relay/up` 의 답 `{"up", "rung", "lan"}`(이슈 #20162, #20219 판 3). `up` 은 「도메인으로 열기」가 켜져 있고 중계가 지금
    이어졌나, `rung` 은 물러서기 판정(`relayreach.rung_now` — 설정 화면의 「옮기는 차례」와 띠가 읽는 것과 같다), `lan` 은 켜져
    있을 때만 사내 화면 뿌리 `<team.lan_url>/c/<주인>` 이고 모르면 빈 글이다. 읽다 무엇이 틀리면 닫힌 쪽(처리기는 직접 주소로 연다)."""
    try:
        st, on, owner, _team = settings_page.relay_state()
        state = st.get("state")
        return {"up": bool(on and state == "up"), "rung": relayreach.rung_now(on, state),
                "lan": relayreach.lan_base(relay_client.lan_url(), owner) if on else ""}
    except Exception:  # noqa: BLE001 — 토큰 없는 답이 콘솔 오류를 새지 않는다
        return {"up": False, "rung": "direct", "lan": ""}


class Handler(BaseHTTPRequestHandler):
    def _send_bytes(self, code, data, ctype=None, headers=(), vary=None, *, show=False, bare=False):
        """응답 한 건 — 헤더 조립과 압축이 **여기 한 자리에만** 있다(이슈 #356).

        라우트마다 손으로 gzip 을 붙이면 새 라우트가 조용히 무압축으로 빠진다.
        그래서 본문을 내는 길을 이 메서드로 모으고, 압축 여부는 **형식과 크기**가
        정하게 둔다(`gzip_type`·`GZIP_MIN_BYTES`).

        `Vary: Accept-Encoding` 은 **압축을 실제로 했는지와 무관하게** 압축
        대상 형식이면 붙인다 — 안 붙이면 중간 캐시가 gzip 응답을 identity 만
        받는 클라이언트에게 그대로 먹인다.
        `vary` 를 주면 그 값을 같은 한 줄로 낸다(`Vary` 두 줄 금지 — 쪽 이동 화면, 이슈 #20060).

        `ctype` 을 안 주면 `headers` 안의 Content-Type 을 읽는다(첨부처럼
        내려받기 헤더 묶음이 타입까지 들고 오는 경로 몫). 길이를 미리 못 정하는
        스트리밍(SSE)은 이 길을 타지 않는다 — 거기서 압축하면 ping 이 버퍼에
        갇혀 keepalive 가 죽는다.

        `show` 는 `/show/` 응답(이슈 #20059 판 2, `showroute`) — 사외 주소 바꿔 쓰기를 건너뛰고(등록한 파일·서버의 바이트
        그대로), 표가 없는 사내 요청에도 CORS 를 단다(설계 4.2 「`/show/` 와 `/screen/` 은 늘」). 접기 검사는 그대로다 —
        `/show/` 응답은 격리 머리를 늘 달아 지난다.

        `bare` 는 셸 없는 등록 화면(이슈 #20757)이라는 뜻이다 — 공개 주소라서만 문을 지난 요청이 받는 유일한 HTML 이다."""
        if getattr(self, "_gate_passed", None) is not None:
            self._gate_said = data              # 새로 만든 이슈의 번호가 든 JSON — 넘긴 기록을 그 이슈에 남긴다(`_secret_gate_note`)
        if config.public_only() and not bare and _is_html(ctype, headers):
            # 없는 자산이나 예외도 셸 화면(메뉴 이름과 쓰기 토큰)으로 답한다. 라우트마다 가르지 않고 여기서 짧은 글로 접는다
            code = code if code >= 400 else 404
            data, ctype, headers = ("없는 주소다" if code == 404 else "처리하지 못했다").encode(), "text/plain; charset=utf-8", _NOSNIFF + (("Cache-Control", "no-store"),)
        if config.any_ticket() and not isolate.sandboxed(headers):
            # 표로 온 요청은 격리 앞부분 안이어도 격리 머리 없는 응답(콘솔 오류 화면·예외 화면 — 쓰기 토큰을 품은 크롬)을
            # 글 없는 404 로 접는다(이슈 #20059 판 1 리뷰). 표는 쿠키 없이 넘어오므로 그 화면이 CORS `*` 로 나가면 표를
            # 가진 누구나 읽는다. 기준을 「경로」가 아니라 「격리 머리」로 둔 까닭은 정상 미리보기·시안 묶음·`/screen/` 의
            # 200 을 건드리지 않으려는 것이다 — 그 셋은 머리를 늘 단다(`codeview.PREVIEW_HEADERS`·`REPORT_ASSET_HEADERS`·
            # `screen_response`).
            # 직접 주소의 표는 등록한 사람의 화면이라 빈 화면 대신 짧은 글을 준다
            code, data, ctype, headers = 404, "없는 주소다".encode() if config.door_ticket() else b"", "text/plain; charset=utf-8", _NOSNIFF
        ct = ctype
        if ct is None:
            for k, v in headers:
                if k.lower() == "content-type":
                    ct = v
                    break
        # 도메인으로 온 요청이면 저장된 글 속 관제소 절대 주소를 도메인 주소로(사외 링크 설계 3.1) — 압축 **전**, 길이는 바꾼 뒤로.
        # 내려받는 파일(`headers` 로 판정)은 원본 그대로다
        if not show:
            data = config.outside_rewrite(data, ct, headers)
        compressible = gzip_type(ct)
        accept = self.headers.get("Accept-Encoding")
        if should_gzip(ct, len(data), accept):
            # mtime=0 — 같은 본문이면 같은 바이트가 나가야 캐시·ETag 가 안 흔들린다.
            data = gzip.compress(data, GZIP_LEVEL, mtime=0)
            enc = "gzip"
        else:
            enc = None
        out = ([("Content-Type", ctype)] if ctype is not None else []) + list(headers)
        if enc:
            out.append(("Content-Encoding", enc))
        if compressible:
            out.append(("Vary", vary or "Accept-Encoding"))
        out.append(("Content-Length", str(len(data))))
        if config.request_ticket() or show:
            # 표로 온 사외 응답만(이슈 #20059 판 1, 설계서 4.2) — 격리된 문서(opaque origin)의 fetch·웹 글꼴·모듈 스크립트가
            # 읽게 한다. 사내 요청은 표가 늘 빈 값이라(`tlsserve.relay_ticket`) 바이트가 그대로다 — 사내 콘솔은 문(`devdoor`,
            # 공장값 끔)을 켜지 않으면 로그인 없이 답하므로 거기까지 걸면 다른 웹 페이지가 저장소 파일을 읽는다. 예외는 `/show/`(`show`) — 등록한 것만 내고 늘 격리다.
            out.extend(isolate.cors_headers([k for k, _v in out]))
        self.send_response(code)
        for k, v in out:
            self.send_header(k, v)
        self.end_headers()
        self._write_body(data)

    def _write_body(self, data):
        """본문 한 덩이를 쓴다. 받는 쪽이 떠났으면 같은 연결에 500 을 덧쓰지 않게 닫고 `ClientGone` 으로 올린다(이슈 #20014).
        머리 쓰기는 `end_headers` 가 같은 일을 한다."""
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError) as e:
            self.close_connection = True
            raise ClientGone(str(e)) from e

    def _send_show_stream(self, code, headers, chunks):
        """`/show/` 의 길이를 미리 모르는 응답(대리의 흘려 보내기·SSE, 이슈 #20059 판 2) — 상태줄과 `headers` 에 CORS 를 더해
        쓰고 `chunks` 를 받는 대로 쓴다. 끝은 연결 닫힘이다(HTTP/1.0). 압축·사외 바꿔 쓰기를 하지 않는다. 받는 쪽이 끊으면
        (OSError) 조용히 닫는다. `Location` 은 `send_header` 를 지나 접두가 붙는다 — 앱 경로 꼴로 넘긴다."""
        headers = list(headers)
        if config.any_ticket() and not isolate.sandboxed(headers):
            # `_send_bytes` 와 같은 접기(이슈 #20059 판 1) — 표로 온 응답에 격리 머리가 없으면 글 없는 404 로
            close = getattr(chunks, "close", None)
            if close is not None:
                close()             # 흘리려던 윗 연결을 닫는다
            code, headers, chunks = 404, list(_NOSNIFF), ()
        self.close_connection = True
        try:
            self.send_response(code)
            for k, v in headers + list(isolate.cors_headers([k for k, _v in headers])):
                self.send_header(k, v)
            self.end_headers()
            for chunk in chunks:
                if chunk:
                    self.wfile.write(chunk)
        except OSError:            # 받는 쪽이 끊었다 — 상태줄은 나갔을 수 있다, 오류 화면으로 못 돌린다
            self.close_connection = True
        finally:
            close = getattr(chunks, "close", None)
            if close is not None:
                close()             # 다 읽었든 머리에서 끊겼든 윗 연결을 닫는다(`showproxy._Stream`)

    def _send_media(self, data, ctype, headers=()):
        """영상 바이트 — `Range` 를 보고 200·206·416 중 하나로 답하고 그 상태 코드를 돌려준다.
        압축하지 않는다(이미 압축된 형식이고, 구간은 원본 바이트 기준이다)."""
        size = len(data)
        rng = byte_range(self.headers.get("Range"), size)
        if rng == "unsatisfiable":
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return 416
        code, body = (200, data) if rng is None else (206, data[rng[0]:rng[1] + 1])
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        if rng is not None:
            self.send_header("Content-Range", f"bytes {rng[0]}-{rng[1]}/{size}")
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        try:
            self.end_headers()
            self.wfile.write(body)
        except (ClientGone, BrokenPipeError, ConnectionResetError):
            # 받는 쪽이 끊었다(브라우저는 구간 요청을 흔히 끊는다) — `_send_media_file` 과 같이 조용히 닫는다(이슈 #20014)
            self.close_connection = True
        return code

    def _send_media_file(self, path, size, ctype, headers=(), *, fail_headers=(), opened=None):
        """디스크의 음성·영상 파일 — `_send_media` 와 같은 200·206·416 계약이지만 **요청 구간만** 읽는다(이슈 #2245 판 3,
        어긋난 자리 1): `seek` 한 뒤 `MEDIA_CHUNK` 씩 끊어 읽어 보낸다(49MB 영상을 요청마다 통째로 올리지 않는다). 상태
        코드를 돌려준다. 보내는 중 파일이 줄어 약속한 길이를 못 채우면 연결을 닫는다(받는 쪽이 짧은 본문을 알아채게).
        받는 쪽이 중간에 끊으면(브라우저는 `preload="metadata"` 뒤 `bytes=0-` 연결을 흔히 끊는다) 쓰기 쪽 OSError 는 정상
        종료다 — 연결을 닫고 조용히 끝낸다(`_stream_response` 와 같은 꼴). `_do_get` 의 500 갈래로 가면 이미 나간 상태줄 뒤에
        500 을 덧쓰고 journal 에 traceback 이 남는다. `fail_headers` 는 416 에도 실을 머리다(`/show/` 의 격리 머리·CORS).
        `opened` 를 주면 `path` 대신 그것을 읽는다(다른 PC 의 파일, `fileview.FarFile`)."""
        rng = byte_range(self.headers.get("Range"), size)
        if rng == "unsatisfiable":
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            for k, v in fail_headers:
                self.send_header(k, v)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return 416
        start, end = (0, size - 1) if rng is None else rng
        code = 200 if rng is None else 206
        try:
            f = opened or open(path, "rb")
        except OSError:
            self._send(404, _page("없는 첨부 — 본문 파일이 사라졌다", active="/issues"))
            return 404
        with f:
            f.seek(start)
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            if rng is not None:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            for k, v in headers:
                self.send_header(k, v)
            left = end - start + 1
            self.send_header("Content-Length", str(left))
            try:
                self.end_headers()
                while left > 0:
                    chunk = f.read(min(MEDIA_CHUNK, left))
                    if not chunk:
                        self.close_connection = True
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except OSError:            # 받는 쪽이 끊었다(BrokenPipe·ConnectionReset) — 상태줄은 나갔다, 500 으로 못 돌린다
                self.close_connection = True
        return code

    def _send_image(self, data):
        """그림 바이트를 인라인으로 — 형식은 늘 바이트의 `raster_type`(JPEG·PNG·GIF·WebP)이고 헤더는
        `INLINE_IMAGE_HEADERS`. 그림이 아니면(None·SVG·HTML) 아무것도 보내지 않고 False — 부르는 쪽이 404 를 낸다."""
        ctype = sessionchat.raster_type(data) if data else None
        if ctype is None:
            return False
        self._send_bytes(200, data, ctype, INLINE_IMAGE_HEADERS)
        return True

    def send_header(self, keyword, value):
        """응답 헤더 한 줄. `Location` 만 손댄다 — 앱 경로(`/…`)에 `config.BASE_PATH` 접두를 붙이는 **단 한 자리**다
        (`ui.addr`). 핸들러·모듈은 접두 없는 앱 경로를 그대로 넘기고, 접두가 비면(개인 모드) 값은 그대로 나간다.
        사외 길 요청이면 관제소 절대 주소도 사외 주소로 바꾼다(`config.outside_rewrite_url`, 사외 링크 설계 3.1)."""
        if keyword.lower() == "location":
            self._gate_to = str(value)
            value = config.outside_rewrite_url(ui.addr(self._slot_location(self._forward_location(self._relay_location(value)))))
        super().send_header(keyword, value)

    def _slot_location(self, value):
        """칸 모드 요청(`wdslot=1`, 이슈 #20088)의 리다이렉트면 콘솔 앱 경로 `Location` 에 `wdslot=1` 을 잇는다(`_redirect` 의
        `chrome=0` 잇기와 같은 꼴, 조각 `#…` 은 뒤에 그대로). POST 302 는 라우트마다 이 머리를 직접 쓰므로 `_redirect` 가
        아니라 여기 한 자리다 — 빠지면 칸 안 폼 제출의 착지가 크롬 켬으로 서 칸 안에 레일이 한 겹 더 선다. 폰 단계 칸 문서(`wdstage=1`,
        이슈 #20200 판 2)도 같은 까닭으로 `wdstage=1` 을 잇는다 — 빠지면 착지에 하단 탭이 한 겹 더 선다.
        따로 창·알림 판·조수 창의 POST 착지도 크롬 끔을 잇는다(이슈 #20297) — `chrome=0`, 조수 창이면 `secwin=1` 도.
        이슈 창·따로 창 안 이슈 문서(`wdiw=1`, 이슈 #20445)는 `chrome=0` 대신 `wdiw=1` 만 잇는다 — `chrome=0` 이 붙으면 착지 문서를
        `web/popout.js` `isPop`·`web/keys.js` `panelFrame` 이 따로 창·알림 판으로 잘못 읽는다."""
        marks = ([f"{ui.SLOT_PARAM}=1"] if ui.slot_on() else []) + ([f"{ui.STAGE_PARAM}=1"] if ui.stage_slot_on() else [])
        if ui.iwin_on():
            marks += [f"{ui.IWIN_PARAM}=1"]
        elif not ui.chrome_on():
            marks += ["chrome=0"] + (["secwin=1"] if ui.secwin_on() else [])
        if (not marks or getattr(self, "_resp_code", None) not in self._REDIRECTS
                or not isinstance(value, str) or not value.startswith("/") or value.startswith("//")):
            return value
        parts = urllib.parse.urlsplit(value)
        have = parts.query.split("&") if parts.query else []
        add = [m for m in marks if m not in have]
        if not add:
            return value
        return urllib.parse.urlunsplit(parts._replace(query="&".join(have + add)))

    _REDIRECTS = (301, 302, 303, 307, 308)

    def _relay_location(self, value):
        """사외 길의 리다이렉트면 콘솔 앱 경로 `Location` 에 탭의 범위 `repo=<낱말>` 을 잇는다(이슈 #20179 판 6 작업 2 고침) — 쿠키가 떨어지는
        길에서 탭의 기억은 주소라, 폼 POST 뒤 302 나 GET 302(`/decisions?d=` 등)가 그것을 떨구면 착지가 「전체」다. 탭의 범위는 들머리가
        심은 `ui.scope()`(질의 `repo=`, 없으면 같은 출처 `Referer` 의 것)이고, 「전체」면 잇지 않는다. `repo=` 를 다른 뜻으로 읽는 경로
        (`scope.OTHER_REPO`)는 `wdscope=` 로 잇고(고침 2), 이미 범위가 있는 주소는 그대로다(`scope.carry_url`). 쿠키가 있는 길은 손대지 않는다."""
        if not config.request_is_relay() or getattr(self, "_resp_code", None) not in self._REDIRECTS:
            return value
        return scope.carry_url(value, scope.word_of(ui.scope()))

    def send_response(self, code, message=None):
        """상태 번호를 적어 둔다 — `_forward_location` 이 리다이렉트인지 본다."""
        self._resp_code = code
        super().send_response(code, message)

    def _forward_location(self, value):
        """넘긴 요청(`_forward_sealed`, 이슈 #20080)의 리다이렉트면 콘솔 앱 경로 `Location` 에 `fwd=<옛>-<새>` 를 잇는다
        (쿼리가 있으면 `&`, 조각 `#…` 은 뒤에 그대로). 302 를 따라가는 CLI(`urlopen`)는 리다이렉트 응답의 머리를 못 보고
        뒤따른 GET 의 주소만 본다 — `config.cli_request` 가 그 주소의 `fwd` 로 안내를 찍는다. 라우트마다가 아니라 여기 하나다."""
        fwd = getattr(_REQ, "forwarded", "")
        if (not fwd or getattr(self, "_resp_code", None) not in self._REDIRECTS
                or not isinstance(value, str) or not value.startswith("/") or value.startswith("//")):
            return value
        head, sep, frag = value.partition("#")
        mark = "fwd=" + fwd.replace(">", "-")
        return head + ("&" if "?" in head else "?") + mark + sep + frag

    def _send(self, code, body):
        # GET 쪽 이동(`Sec-Fetch-Mode: navigate` — 문서와 패널 iframe)은 `private, no-cache` + `Vary` 세 낱말: 저장하되
        # 쓸 때마다 묻고, 뒤로가기 캐시로 되살아난다(이슈 #20060 판 2). 그 밖(조각·`Sec-Fetch-*` 없는 브라우저)은
        # 캐시에서 옛 값으로 다시 서지 않게 `no-store`(#20004 설계 2.1) — 자산·미디어는 `_send_bytes` 직접.
        # POST 폼 결과 화면도 navigate 지만 `no-store` 다 — 저장되면 뒤로 와서 fresh.js 의 다시 받기가 「양식 다시 제출」로
        # 번져 hard 동작(`/confirm` → `POST /op`)을 다시 묻는다(머지 전 리뷰)
        if self.command == "GET" and (self.headers.get("Sec-Fetch-Mode") or "").strip().lower() == "navigate":
            self._send_bytes(code, body.encode(), "text/html; charset=utf-8",
                             (("Cache-Control", relayproto.NAV_CACHE),), vary=relayproto.NAV_VARY)
            return
        self._send_bytes(code, body.encode(), "text/html; charset=utf-8", (("Cache-Control", "no-store"),))

    def _redirect(self, loc):
        """302 한 건 — Location 과 감사 로그까지. do_GET 은 끝이 `_send` 라 302 를
        낼 공용 자리가 없어, 직접 쓰고 나가는 갈래가 이 줄을 부른다(이슈 #835).
        패널 안의 요청(`chrome=0`)이면 Location 에도 그 표시를 잇는다. 칸 모드(`wdslot=1`)는 `send_header` 의
        `_slot_location` 이 GET·POST 302 모두에 잇는다(이슈 #20088)."""
        if not ui.chrome_on():
            parts = urllib.parse.urlsplit(loc)
            # 조수 창 모드(이슈 #20243)면 `secwin=1` 도 잇는다 — 창 안 `/secretary` 입구가 대화로 302 할 때 창 꼴을 잃지 않게.
            # 이슈 창 안 문서(이슈 #20445)는 `chrome=0` 대신 `wdiw=1` 만 잇는다(`_slot_location` 과 같은 까닭)
            kvs = ((f"{ui.IWIN_PARAM}=1",) if ui.iwin_on()
                   else ("chrome=0",) + (("secwin=1",) if ui.secwin_on() else ()))
            for kv in kvs:
                if kv not in parts.query.split("&"):
                    parts = parts._replace(query=f"{parts.query}&{kv}" if parts.query else kv)
            loc = urllib.parse.urlunsplit(parts)
        self.send_response(302)
        self.send_header("Location", loc)
        self.end_headers()
        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 302)

    def _send_plain(self, code, body, headers=()):
        """text/plain — 브리프처럼 **남이 쓴 본문을 그대로 내는** 평문 경로 전용.
        text/html 로 내면 본문의 마크업이 콘솔 오리진에서 실행된다(리포트 열람이
        CSP 를 두른 것과 같은 표면 — 평문 경로는 타입으로 원천 차단이 더 싸다).
        nosniff 는 그 타입 선언을 브라우저가 뒤집지 못하게 한다(리포트 열람
        헤더와 대칭). `headers` 는 덧붙일 (이름, 값) 쌍이다."""
        self._send_bytes(code, body.encode(), "text/plain; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"), *headers))

    def _send_json(self, code, body):
        """application/json — /api/* 계약 경로 전용(이슈 #189 6항). 본문은
        핸들러가 이미 json.dumps 한 문자열이다. nosniff 는 _send_plain 과
        같은 이유."""
        self._send_bytes(code, body.encode(),
                         "application/json; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"),))

    def _send_error(self, code, msg, resp):
        """오류 한 건을 라우트의 응답 형식(`resp`)으로 낸다(이슈 #737 발견 7).

        html → `_page` 화면 · plain → 평문 · json → `{"error": msg}`(/api 의 403
        본문과 같은 모양). 403·413 을 라우트마다 손으로 고르던 때는 같은 라우트가
        403 은 평문·413 은 HTML 로 갈렸다 — 셸 출력에 태그가 찍히고, fetch 는
        몸통을 못 읽었다. html 라우트라도 호출이 `Accept: application/json` 을
        **명시**하면 JSON 이다 — 세션 대화 보내기(web/sessionchat.js)처럼 폼
        라우트를 fetch 로도 부르는 쪽이 그 헤더로 JSON 응답을 받는 계약이라, 413
        도 같은 계약을 따른다(브라우저 폼 제출은 그 헤더를 안 싣는다)."""
        # 이 전환은 **이 함수를 거치는 오류에만** 걸린다 — 413 전부와 표 라우트의
        # 헤더 토큰 403(`_run_post_route`)이다. 옛 사슬(폴백)의 폼
        # 403 은 `code, body = 403, _page(...)` 로 공통 _send 를 타서 Accept 와
        # 무관하게 HTML 이다 — JSON 을 받으려는 새 라우트는 표에 올리거나 이
        # 함수로 내라.
        if resp == "html" and "application/json" in self.headers.get("Accept", ""):
            resp = "json"
        if resp == "json":
            self._send_json(code, json.dumps({"error": msg}, ensure_ascii=False))
        elif resp == "plain":
            self._send_plain(code, msg)
        else:
            self._send(code, _page(msg))

    def _sessionchat_reply(self, iid, want_json, code, obj):
        """세션 대화 POST 의 응답(spec 6.1). `Accept: application/json` 이면 JSON 그대로,
        아니면 성공은 303 → 그 이슈 대화 면(`/issues/<id>/talk`, 이슈 #2245), 실패는 _page(JS 없는 평범한 폼 제출이 그대로 돈다 —
        issue_file_view.UPLOAD_JS 가 지키는 점진적 향상 계약과 같다)."""
        if want_json:
            self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                             "application/json; charset=utf-8",
                             (("X-Content-Type-Options", "nosniff"),
                              ("Cache-Control", "no-store")))
        elif obj.get("ok"):
            code = 303
            self.send_response(303)
            self.send_header("Location", f"/issues/{int(iid)}/talk")
            self.end_headers()
        else:
            msg = obj.get("error") or obj.get("note") or "보내지 못했다"
            if obj.get("files"):
                msg += "\n" + "\n".join(f"- {f['name']}: {f['reason']}" for f in obj["files"])
            self._send(code, _page(msg, active="/issues"))
        _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _route_fn(self, route):
        """행의 핸들러를 이 요청에 묶는다 — 이름이면 메서드, 함수면 self 를 앞에."""
        if isinstance(route.handler, str):
            return getattr(self, route.handler)
        return lambda *a: route.handler(self, *a)

    def _run_post_route(self, route, u, length):
        """표에 오른 POST 한 건(이슈 #737). 본문을 읽기 전에 갈리는 라우트라
        `length` 는 아직 안 읽은 Content-Length 다 — 읽기는 핸들러 몫이다.

        헤더 토큰(auth=header)은 **여기 한 자리**에서 핸들러 앞에 잰다. 라우트마다
        같은 다섯 줄을 되풀이하던 때는 한 갈래가 빠뜨려도 아무도 몰랐다. 403 의
        형식은 행의 resp 다(`_send_error` — 413 과 같은 한 칸)."""
        if route.auth == "header" and not auth.header_ok(self.headers):
            _log("POST", self.path, bool(
                self.headers.get("X-Watchdog-Token")), 403)
            self._send_error(403, "토큰 불일치", route.resp)
            return
        self._route_fn(route)(u, length)

    def _relay_unrewrite_body(self, length):
        """사외 길 POST 의 본문을 라우트보다 **먼저** 읽어, 보낸 글 속 사외 주소를 직접 주소로 되돌린다(`config.outside_unrewrite_body`
        — 사외 링크 설계 3.5 「저장된 글은 그대로」). 사외 화면의 고치기 폼은 응답 바꾸기로 바뀐 글을 싣고 오므로, 되돌리지 않으면
        저장할 때 사외 주소·`/offsite/` 가 DB 에 박힌다. 모든 POST 본문(표 라우트·플러그인 폼·옛 사슬·`/perm`)이 이 뒤에서
        `self.rfile.read(length)` 로 읽으니 여기 한 자리다. 413 판정 **뒤**에 부른다(상한 넘는 본문을 읽지 않게). 바뀐 길이를 돌려주고
        `Content-Length` 머리도 고친다. 본문이 끊겨 왔으면 손대지 않는다 — 라우트의 「끊김」 판정(`len(data) == length`)이 그대로다."""
        if not length or not config.request_is_relay():
            return length
        data = self.rfile.read(length)
        new = data if len(data) != length else config.outside_unrewrite_body(data, self.headers.get("Content-Type", ""))
        self._swap_body(new)
        if new is data:
            return length
        self.headers.replace_header("Content-Length", str(len(new)))
        return len(new)

    def _swap_body(self, data):
        """미리 읽은 본문을 라우트가 다시 읽게 읽기 파일을 갈아 끼운다. 두 번 갈아도 원래 소켓 파일은 `finish` 가 닫는다."""
        self.__dict__.setdefault("_sock_rfile", self.rfile)
        self.rfile = io.BytesIO(data)

    def _secret_gate(self, u, length):
        """라우트로 넘기기 앞에서 본문과 질의를 훑어 비밀값이 보이면 422 로 답하고 True(이슈 #20765, `secretgate`). 모든 갈래가 이 뒤에서
        본문을 읽으니 여기 한 자리다. 안 훑는 길은 본문을 읽지 않는다. 끊겨 온 본문도 훑는다 — 끊김을 거절하지 않는 라우트는 잘린 글을
        저장한다. 안 걸리면 그대로 넘긴다.

        - 규칙을 못 읽거나 훑기가 깨지면 저장한다. 관제소 전체의 쓰기가 멈추는 쪽이 더 나쁘다(알림은 `selfcheck`).
        - 쓰기 토큰을 훑기 앞에서 잰다. 없는 요청은 훑지 않고 라우트의 403 에 맡긴다 — 규칙에 이 PC 의 실제 비밀값이 들어 있어 답이 갈리면
          값을 하나씩 맞혀 볼 수 있고, 큰 본문으로 훑기만 시킬 수도 있다. 자격이 다른 길은 둘이다. 바깥 도구 문은 제 토큰을 스스로 재니
          까닭만 건네고(`_tool_door_post`), 권한 요청의 답은 키가 자격이다(`_secret_gate_perm`).
        - 사람이 「그대로 저장」을 고른 글이면 지나가고 저장된 뒤에 한 줄 남긴다(`_secret_gate_note`). 명령과 세션은 승인이 있어도 막힌다
          (`_gate_by_hand`)."""
        if secretgate.skip_reason(u.path) or not (length or u.query):
            return False
        data = self.rfile.read(length) if length else b""
        self._swap_body(data)
        ctype = self.headers.get("Content-Type", "")
        if u.path.startswith("/perm/"):
            return self._secret_gate_perm(u, ctype, data)
        door = u.path.startswith(tooldoor.PREFIX)
        if not door and not self._gate_token_ok(ctype, data):
            return False
        found = self._secret_scan(u.path, u.query, ctype, data)
        if found is None or not found.hits:
            return False
        if door:
            self._tool_refuse = secretgate.message(found)
            return False
        by_hand = self._gate_by_hand()
        if by_hand and secretgate.allowed(found.sum):
            self._gate_passed = (found, u, ctype, data)
            return False
        if by_hand:
            at = self._gate_place(u, ctype, data, found)
            if (self.headers.get("Sec-Fetch-Mode") or "").strip().lower() == "no-cors" and _DECISION_SEND_RE.fullmatch(u.path):
                self._gate_lost_answer(u.path, at["issue"], found)
            obj = secretgate.payload(found, at)
        else:
            obj = {"error": secretgate.message(found)}
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), 422)     # 질의에도 값이 들 수 있어 경로만 적는다
        resp = post_resp_kind(u.path)
        if resp == "json" or by_hand and "application/json" in self.headers.get("Accept", ""):
            self._send_json(422, json.dumps(obj, ensure_ascii=False))
        elif resp == "plain" or not by_hand:
            self._send_plain(422, obj["error"])
        else:
            self._send(422, secretgate.page_html(found, at, auth.page_token()))
        return True

    def _secret_gate_perm(self, u, ctype, data):
        """권한 요청의 답(`/perm/<키>/answer`)의 문 — 자격은 키다. 열린 키의 글만 훑는다. 끝났거나 없는 키는 라우트의 답 그대로라 걸리는지
        알 수 없다. 걸리면 권한 화면의 글(`permask.render_refused`)로만 답한다 — `secretgate.page_html` 은 쓰기 토큰을 싣는다. 키를 못 확인했으면
        걸린 글에만 라우트의 DB 고장 답을 낸다."""
        m = permask.ANSWER_RE.fullmatch(u.path)
        if m is None:
            return False
        try:
            row = self._perm_db(lambda c: permask.by_key(c, m[1]))
            live = row is not None and row["state"] == "pending" and not row["can_answer"]
        except Exception as e:  # noqa: BLE001
            print(f"[secretgate] 권한 요청의 키를 확인하지 못했다: {type(e).__name__}", file=sys.stderr, flush=True)
            live = None
        if live is False:
            return False
        found = self._secret_scan(u.path, u.query, ctype, data)
        if found is None or not found.hits:
            return False
        if live is None:
            self._send_perm_page("POST", 500, permask.render_missing())
        else:
            self._send_perm_page("POST", 422, permask.render_refused(m[1], secretgate.message(found)))
        return True

    def _gate_by_hand(self):
        """문에서 사람 손인가 — `tracker.by_hand_now` 에 더해, 세션 머리나 출처 머리를 하나라도 단 요청은 명령이다(하나만 있거나 꼴이 틀려도)."""
        return tracker.by_hand_now() and not (self.headers.get("X-Watchdog-Session") or self.headers.get("X-Watchdog-Src"))

    def _secret_scan(self, path, query, ctype, data):
        """`secretgate.scan` — 못 읽은 규칙과 깨진 훑기는 오류 줄 하나를 남기고 None 이다. 예외의 글은 값을 담을 수 있어 종류만 적는다."""
        try:
            found = secretgate.scan(path, query, ctype, data)
            why = secretgate.last_error() if found is None else ""
        except Exception as e:  # noqa: BLE001
            found, why = None, f"비밀값 검사가 깨졌다: {type(e).__name__}"
        if found is None:
            print(f"[secretgate] {why} — {permask.redact(path)} 를 검사 없이 받는다", file=sys.stderr, flush=True)
        return found

    def _gate_token_ok(self, ctype, data):
        return auth.header_ok(self.headers) or auth.form_ok(secretgate.token_of(ctype, data))

    def _gate_place(self, u, ctype, data, found):
        """값 카드를 어디에 만들 수 있나(`secretgate.place`). DB 를 못 열면 이슈를 모르는 것으로 답한다 — 그래도 막는다."""
        try:
            conn = tracker.connect()
            try:
                return secretgate.place(conn, secretgate.issue_of(conn, u.path, u.query, ctype, data), found)
            finally:
                conn.close()
        except sqlite3.Error as e:
            print(f"[secretgate] 이슈를 찾지 못했다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            return secretgate.place(None, None, found)

    def _gate_lost_answer(self, path, iid, found):
        """화면을 떠나며 보낸 결정 답(`sendBeacon`)이 막혔다 — 알릴 화면이 없으니 알림 한 건을 보낸다. 결정은 열린 채다."""
        m = re.match(r"/decisions/(\d+)/", path)
        flip = path.endswith("/flip")
        # 방금 온 결정 알림과 같은 이슈라 몰림 거르기(`burst`)를 끈다 — 다른 소식이다
        notify.emit_detail("other", "결정 답을 저장하지 않았다", body=f"비밀값으로 보이는 글이 있다({secretgate.spots(found)}). {'정한 것은 그대로니 값을 빼고 다시 뒤집는다' if flip else '결정은 열려 있으니 값을 빼고 다시 답한다'}",
                           url=config.OPS_SVC_BASE + (f"/decisions?d={m[1]}" if m else f"/issues/{iid}" if iid else "/decisions"),
                           issue_id=iid, prio=4, dedup=f"secretgate:{found.sum}", lane="alert", burst=False, backoff=False,
                           about="", gist="비밀값으로 보이는 글이 있어 답을 저장하지 않았다 — 빼고 다시 답한다")

    def _secret_gate_note(self):
        """사람이 넘긴 글이 저장됐으면 그 이슈의 로그에 한 줄. 이슈가 없는 길(프로젝트 개요, 이슈 없는 세션)과 저장이 거절된 요청에는 안 남긴다.
        팀원 요청 이슈도 뺀다 — 서버가 그 이슈의 일반 기록을 거절해 「이 글은 나가지 않았다」 알림만 생긴다."""
        passed, self._gate_passed = getattr(self, "_gate_passed", None), None
        if passed is None or not (getattr(self, "_resp_code", None) or 500) < 400:
            return
        found, u, ctype, data = passed
        try:
            conn = tracker.connect()
            try:
                iid = secretgate.created_issue(u.path, getattr(self, "_gate_to", ""), getattr(self, "_gate_said", b"").decode("utf-8", "replace"))
                if iid is None:
                    iid = secretgate.issue_of(conn, u.path, u.query, ctype, data)
                if iid is not None and tracker.get(conn, iid) is not None and not tracker.is_ask(conn, iid):
                    tracker.add_log(conn, iid, secretgate.pass_line(found), src=("web", "비밀값 검사", ""))
            finally:
                conn.close()
        except sqlite3.Error as e:
            print(f"[secretgate] 넘긴 기록을 남기지 못했다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)

    def _gate_form(self, length):
        """문의 두 폼(`/secret/allow`·`/secret/make`)의 칸 {이름: 첫 값}. 화면은 `FormData` 로도 보낸다. 끊겼거나 꼴이 틀리면 None."""
        data, ctype = self.rfile.read(length) if length else b"", self.headers.get("Content-Type", "")
        if len(data) != length:
            return None
        fields = issue_file.parse_multipart(data, ctype)[0] if is_multipart(ctype) else urllib.parse.parse_qs(data.decode("utf-8", "replace"))
        return None if fields is None else {k: v[0] for k, v in fields.items() if v}

    def _gate_answer(self, u, code, body, resp):
        """문의 길 셋의 답 한 건 — 글이면 오류다(`_send_error`), 사전이면 JSON."""
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)
        if isinstance(body, str):
            self._send_error(code, body, resp)
        else:
            self._send_json(code, json.dumps(body, ensure_ascii=False))

    def _post_secret_check(self, u, length):
        """POST /secret/check?for=<길> — 본문을 그 길에 보내면 막히나. 아무것도 저장하지 않고 온 글도 되돌리지 않는다. `for` 는 폼의 주소 그대로여도 된다."""
        try:
            to = urllib.parse.urlsplit((urllib.parse.parse_qs(u.query).get("for") or [""])[0])
        except ValueError:
            to = urllib.parse.urlsplit("")
        path, ctype = _app_path(to.path), self.headers.get("Content-Type", "")
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            self._gate_answer(u, 400, "본문이 끊겼다", "json")
        elif not self._gate_token_ok(ctype, data):
            self._gate_answer(u, 403, "토큰 불일치", "json")
        elif not path.startswith("/"):
            self._gate_answer(u, 400, "어느 길에 보낼 글인지(for)가 없다", "json")
        else:
            found = self._secret_scan(path, to.query, ctype, data)
            if found is None or not found.hits or self._gate_by_hand() and secretgate.allowed(found.sum):
                self._gate_answer(u, 200, {"ok": True}, "json")
            else:
                self._gate_answer(u, 422, secretgate.payload(found, self._gate_place(to._replace(path=path), ctype, data, found)), "json")

    def _post_secret_allow(self, u, length):
        """POST /secret/allow — 「비밀값이 아니다, 그대로 저장」. 사람 손만 받는다. `back=1` 은 스크립트 없는 화면(`secretgate.page_html`)이라 화면으로 답한다."""
        form = self._gate_form(length)
        resp = "html" if form is not None and form.get("back") == "1" else "json"
        if form is None:
            self._gate_answer(u, 400, "본문이 끊겼거나 폼이 아니다", resp)
        elif not auth.form_ok(form.get("token", "")):
            self._gate_answer(u, 403, "토큰 불일치", resp)
        elif not self._gate_by_hand():
            self._gate_answer(u, 403, "비밀값 검사는 사람만 화면에서 넘긴다. 값을 [가림] 으로 바꿔 다시 쓴다", resp)
        elif not re.fullmatch(r"[0-9a-f]{32}", form.get("sum", "")):
            self._gate_answer(u, 400, "어느 글인지(sum)가 없다", resp)
        else:
            secretgate.allow(form["sum"])
            if resp == "json":
                self._gate_answer(u, 200, {"ok": True}, resp)
            else:
                _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), 200)
                self._send(200, secretgate.allowed_page())

    def _post_secret_make(self, u, length):
        """POST /secret/make — 그 이슈에 값 카드를 만든다(`secretgate.make`, 사람 손만). `Accept` 가 JSON 이 아니면 값 넣는 화면으로 303."""
        form = self._gate_form(length)
        if form is None:
            self._gate_answer(u, 400, "본문이 끊겼거나 폼이 아니다", "html")
            return
        if not auth.form_ok(form.get("token", "")):
            self._gate_answer(u, 403, "토큰 불일치", "html")
            return
        if not self._gate_by_hand():
            self._gate_answer(u, 403, secretgate.secretask.HAND_ONLY, "html")
            return
        iid = re.fullmatch(r"#?([0-9]{1,12})", form.get("issue", "").strip())
        if iid is None:
            self._gate_answer(u, 400, "이슈 번호가 없다", "html")
            return
        conn = tracker.connect()
        try:
            code, obj = secretgate.make(conn, int(iid[1]), form.get("name", ""))
        finally:
            conn.close()
        if code != 200:
            self._gate_answer(u, code, obj["error"], "html")
        elif "application/json" in self.headers.get("Accept", ""):
            self._gate_answer(u, 200, obj, "json")
        else:
            self.send_response(303)
            self.send_header("Location", f"/secret/{obj['did']}")
            self.end_headers()
            _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), 303)

    def finish(self):
        """`_swap_body` 가 갈아 끼운 경우 원래 소켓 읽기 파일도 닫는다."""
        try:
            super().finish()
        finally:
            src = self.__dict__.pop("_sock_rfile", None)
            if src is not None:
                try:
                    src.close()
                except OSError:
                    pass

    def _bind_relay_base(self):
        """사외 길(중계)로 온 요청이면 그 요청의 접두(`<사이트 접두>/c/<아이디>`)를 이 스레드에 심는다 — 화면·`Location`·자산 주소가
        `config.base_path()` 로 읽는다(판 F 3.8). 중계가 아닌 요청은 `None` 이라 사이트 접두 그대로다. 서버는 접두를 뗀 앱 경로를
        넘기므로 라우트는 그대로다. 짝(지움)은 `do_GET`·`do_POST` 의 `finally` 가 맡는다."""
        prefix = tlsserve.relay_prefix(self)
        # 바깥 origin·표(이슈 #20059)도 함께 — 지우면 셋 다 지워진다
        config.set_request_base(prefix, tlsserve.relay_origin(self), tlsserve.relay_ticket(self))
        _REQ.via = "relay" if prefix is not None else ""    # `_log` 의 ` via=relay` 꼬리 — 출처 주소가 아니라 이 판정 하나로

    def _bind_scope(self):
        """이 요청의 보는 저장소를 심는다(이슈 #20179 판 4) — 기기 쿠키의 기억한 값과 주소 `?repo=` 의 잠시 보기. `_bind_relay_base` 다음에
        부른다. 사외 길은 중계가 쿠키를 떼므로 탭의 주소 `repo=`(`repo=` 가 다른 뜻인 경로는 `wdscope=`, 없으면 같은 출처 `Referer` 의 것)가
        기억이다(판 6 작업 2, `scope.entry`).
        요청마다 덮어쓴다 — 같은 스레드의 앞 요청 값이 안 남는다. 짝(지움)은
        `do_GET`·`do_POST` 의 `finally`(`ui.clear_scope`). 어떤 실패도 요청을 막지 않는다(`scope.entry` 가 전체로 접는다)."""
        try:
            parts = urllib.parse.urlsplit(self.path)
            query, path = parts.query, _app_path(parts.path)
        except ValueError:          # `http://[abc/x` 꼴 — 깨진 요청 대상은 잠시 보기 없음으로 읽고, 거절은 라우트 몫이다
            query, path = "", ""
        ui.set_scope(*scope.entry(self.headers, query, connect=auth.light_connect, path=path))   # 요청마다 — 스키마·이관을 도는 tracker.connect 대신(최종 리뷰 Minor)
        # 사외 길 GET 문서의 범위를 Referer 로 정했으면 문서가 제 주소에 적는다(판 6 작업 2 고침 2, `ui.relay_doc_attrs`). 쿠키 길은 Referer 를 안 읽는다
        ui.set_relay_fill(getattr(self, "command", "") == "GET" and config.request_is_relay() and scope.relay_tab(self.headers, query, path)[1])
        ui.set_request_query(query)     # 잠시 보기 띠의 「바꾸기」·「돌아가기」 주소(작업 8) — `clear_scope` 가 함께 지운다

    def _guest_refused(self, method):
        """손님(이슈 #20059 판 4)의 요청이 표가 든 `/show/<열쇠>/…` 가 아니면 글 없는 404 로 답하고 True. 표로 온 `POST` 는 주인의
        표여도 같다 — 팀 서버가 표로 넘기는 `POST` 는 `/show/` 뿐이고(`server.relay.ticket_check`), 콘솔도 표만으로 쓰기 라우트에
        닿지 못하게 한 겹 더 막는다. 응답 접기(`_send_bytes`)는 쓰기가 끝난 뒤라 이 몫을 못 한다.

        막을 주소를 세지 않고 열 주소 하나를 잰다 — 새 라우트(정확 경로 `/show` 포함)는 저절로 막힌다. `do_GET`·`do_POST` 가
        라우트 표·413 판정·본문 읽기·봉한 번호 넘김보다 먼저 부른다. 표까지 보는 까닭은 예외 화면이다 — `_send_bytes` 의 접기는
        표가 있을 때만 서서, 표 없는 손님을 들이면 쓰기 토큰을 품은 콘솔 화면이 나갈 수 있다. 경로는 풀지 않은 글자 그대로
        잰다(`showroute.split`). 로그에는 주소를 적지 않는다 — 꼴이 틀린 주소에도 열쇠나 표가 들 수 있다."""
        if not tlsserve.relay_guest_malformed(self):     # 꼴이 틀린 손님 머리는 주인도 손님도 아니다 — 어느 주소든 거절한다
            if not tlsserve.relay_guest(self) and not (method == "POST" and config.request_ticket()):
                return False
            if config.request_ticket() and showroute.split(self.path.partition("?")[0]) is not None:
                return False
        _log(method, "/<guest>", bool(self.headers.get("X-Watchdog-Token")), 404)
        self._send_bytes(404, b"", "text/plain; charset=utf-8", _NOSNIFF)
        return True

    def _door_who(self):
        """쿠키가 가리키는 등록한 기기나 통과 쿠키. 쿠키가 없으면 DB 를 열지 않는다. `who` 가 확정까지 하니 이 물음만의 짧은 연결을 쓴다."""
        if not devdoor.carries(self.headers):
            return None
        conn = auth.light_connect()
        try:
            return devdoor.who(conn, self.headers)
        finally:
            conn.close()

    def _door_me(self):
        """설정 카드의 「이 기기」 — 도메인 길이거나 못 읽으면 None."""
        if not _device_here():
            return None
        try:
            return self._door_who()
        except (sqlite3.Error, OSError):
            return None

    def _door_clear(self):
        config.set_door_ticket("")
        config.set_public_only(False)
        _REQ.door_cookie = ""

    def _door_free(self, method):
        """등록하지 않아도 여는 요청인가 — 공개 주소의 읽기, 등록 폼, 제 토큰을 스스로 재는 문(폰 앱, 바깥 도구). 문의 주소 꼴이어도 그 문의 라우트가
        받지 않으면 아니다 — 없는 끝이 다른 처리기나 셸 화면으로 떨어진다."""
        if devdoor.public_path(self.path):
            return method == "GET" or self.path.partition("?")[0] == door_page.PATH
        if not devdoor.own_token_path(self.path):
            return False
        route = (GET_ROUTES if method == "GET" else POST_ROUTES).resolve(method, self.path.partition("?")[0])
        return route is not None and route.auth == "tool"

    def _door_refused(self, method):
        """직접 주소의 문(이슈 #20757) — 등록하지 않은 기기의 요청이면 답하고 True. `_guest_refused` 바로 뒤, 봉한 번호 넘김과 본문 읽기보다 앞이다.

        지나는 길은 여섯이다: 도메인 길, 토큰 파일의 값을 실은 머리, 꺼진 문, 공개 주소와 제 토큰을 재는 문, 산 표, 등록한 기기나 통과 쿠키. 확인할
        수 없으면(DB 나 토큰 파일을 못 읽음) 열지 않고 503 이다. 머리를 쿠키보다 먼저 보는 까닭은 명령과 훅이 DB 가 잠겨도 지나야 해서다."""
        self._door_clear()
        if not _device_here():
            return False
        try:
            if auth.file_token_ok(self.headers):
                return False
            if not devdoor.active():
                try:
                    self._door_who()        # 마지막으로 쓴 때를 적는다 — 그것이 있어야 문을 켤 수 있다. 응답은 그대로다
                except Exception:  # noqa: BLE001 — 꺼진 문이 요청을 막지 않는다
                    pass
                return False
            if self._door_free(method):
                config.set_public_only(True)
                return False
            split = relayproto.split_ticket(self.path) if method == "GET" else None
            if split is not None and self._door_ticket(*split):
                return False
            device = self._door_who() if split is None or showroute.is_document(self) else None
        except (devdoor.DoorUnknown, sqlite3.Error, OSError):
            # 값이 401 의 것과 다르다 — 화면은 401 일 때만 새로 읽고, `/show/` 등록은 이 머리가 있으면 관제소로 안다(`showreg.probe_is_console`)
            self._door_answer(method, 503, "등록한 기기인지 확인하지 못했습니다. 잠시 뒤 다시 열어 주세요.", (("X-Watchdog-Door", "unknown"),))
            return True
        if split is not None:
            # 산 표가 아니다(12~24시간이 지났거나 끊은 기기의 것이거나 지어낸 값). 등록한 기기가 열어 둔 문서를 새로고침한 것이면 새 표로 보낸다 — 표 없는 주소로 간 것과 같다
            prefix = relayproto.isolated_prefix(split[1])
            if device is not None and prefix and not prefix.startswith("/screen/") and relayproto.under_prefix(split[1], prefix):
                self.path = split[1]
                self._door_to_ticket(device, prefix)
            else:
                self._door_answer(method, 404, "없는 주소다")
            return True
        if device is None:
            # 화면의 폼을 누른 이동(POST)도 등록 화면을 받는다. 명령의 POST 는 `Sec-Fetch-Dest` 가 없어 짧은 글이다
            if showroute.is_document(self) and (method == "GET" or self.headers.get("Sec-Fetch-Dest")):
                self.close_connection = True
                _log(method, self.path, bool(self.headers.get("X-Watchdog-Token")), 401)
                self._send_device_page(401, door_page.page(devdoor.default_label(self.headers.get("User-Agent")),
                                                           next_path=self.path if method == "GET" else ""),
                                       (("X-Watchdog-Door", "1"),))
            else:
                self._door_answer(method, 401, "등록하지 않은 기기다", (("X-Watchdog-Door", "1"),))
            return True
        if method == "GET" and showroute.is_document(self):
            prefix = relayproto.isolated_prefix(self.path)
            # `/screen/` 은 도메인 길에만 있다 — 직접 주소의 화면 미리보기는 8100 이 낸다
            if prefix and not prefix.startswith("/screen/") and relayproto.under_prefix(self.path, prefix):
                self._door_to_ticket(device, prefix)
                return True
            if (self.headers.get("Sec-Fetch-Mode") or "navigate").strip().lower() == "navigate":
                _REQ.door_cookie = devdoor.renewal(self.headers, device)
        return False

    def _door_ticket(self, value, path):
        """표 주소로 온 GET 이 산 표이고 그 앞부분 아래면 표를 떼고 참. 등록한 기기의 쿠키가 함께 와도 표만 본다."""
        prefix = relayproto.isolated_prefix(path)
        if not prefix or not relayproto.under_prefix(path, prefix):
            return False
        conn = auth.light_connect()
        try:
            owner = devdoor.ticket_owner(conn, auth.shared_token(), value, prefix)
        finally:
            conn.close()
        if owner is None:
            return False
        self.path = path
        config.set_door_ticket(value)
        return True

    def _door_to_ticket(self, device, prefix):
        """격리 문서로 이동한 등록한 기기를 표 주소로 302 한다 — 출처 없는 문서가 부르는 그림과 스타일에는 쿠키가 안 실린다(설계 5절).
        토큰 파일을 못 읽으면 표를 못 만든다 — 없는 주소로 보내지 않고 503 이다."""
        value = devdoor.ticket(auth.shared_token(), device.key, prefix)
        if not value:
            self._door_answer("GET", 503, "관제소의 토큰 파일을 읽지 못했습니다. 잠시 뒤 다시 열어 주세요.")
            return
        self.send_response(302)
        self.send_header("Location", f"/~{value}{self.path}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()
        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 302)

    def _door_answer(self, method, code, msg, headers=()):
        """문이 내는 짧은 글. POST 의 본문은 읽지 않으니 연결을 닫는다."""
        self.close_connection = True
        _log(method, self.path, bool(self.headers.get("X-Watchdog-Token")), code)
        self._send_plain(code, msg, (("Cache-Control", "no-store"), *headers))

    def _send_device_page(self, code, page, headers=()):
        self._send_bytes(code, page.encode(), "text/html; charset=utf-8", (*door_page.HEADERS, *headers), bare=True)

    def _get_device(self, u, q):
        """GET /device — 기기 등록 화면. 문이 꺼져 있어도 열린다. 직접 답했으니 None."""
        if not _device_here():
            return 404, _not_found(u.path)
        try:
            on, device = devdoor.active(), self._door_who()
        except (devdoor.DoorUnknown, sqlite3.Error):
            self._door_answer("GET", 503, "등록한 기기인지 확인하지 못했습니다. 잠시 뒤 다시 열어 주세요.")
            return None
        known = device is not None and device.kind == "device"
        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 200)
        self._send_device_page(200, door_page.done_page() if known else door_page.page(
            devdoor.default_label(self.headers.get("User-Agent")), door_on=on))
        return None

    def _post_device(self, u, length):
        """POST /device — 코드로 이 브라우저를 등록하고 쿠키를 심는다. 문이 꺼져 있으면 코드 대신 화면의 폼 토큰도 받는다(설정 화면 「이 기기 등록」)."""
        raw = self.rfile.read(length) if length else b""
        tok = bool(self.headers.get("X-Watchdog-Token"))
        if not _device_here():
            _log("POST", self.path, tok, 404)
            self._send(404, _not_found(u.path))
            return
        if (self.headers.get("Sec-Fetch-Site") or "same-origin").strip().lower() != "same-origin":
            self._door_answer("POST", 403, "다른 화면에서 보낸 등록은 받지 않습니다.")
            return
        form = urllib.parse.parse_qs(raw.decode("utf-8", "replace"))
        code, label, back = ((form.get(k) or [""])[0] for k in ("code", "label", "next"))
        try:
            on, device = devdoor.active(), self._door_who()
            value = ""
            if device is None or device.kind != "device":       # 이미 등록했으면 코드를 쓰지 않고 돌려보낸다
                conn = auth.light_connect()
                try:
                    if not on and auth.form_ok((form.get("token") or [""])[0]):
                        value = devdoor.register_open(conn, label)
                    else:
                        value = devdoor.register(conn, code, label)
                finally:
                    conn.close()
        except (devdoor.DoorUnknown, sqlite3.Error):
            self._door_answer("POST", 503, "지금은 등록하지 못했습니다. 잠시 뒤 다시 해 주세요.")
            return
        if value is None:
            time.sleep(BAD_CODE_SEC)
            _log("POST", self.path, tok, 403)
            self._send_device_page(403, door_page.page(label or devdoor.default_label(self.headers.get("User-Agent")), door_on=on,
                                                       error=door_page.BAD_CODE, next_path=back))
            return
        self.send_response(303)
        self.send_header("Location", auth.safe_next(back) if back else "/")
        if value:
            self.send_header("Set-Cookie", devdoor.cookie(value))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()
        _log("POST", self.path, tok, 303)

    def _target_key(self, path):
        """지금 요청의 미리 짓기 열쇠 `(앱 경로, 사외 접두 | None, 꼴, 범위)` — 들머리가 심은 요청 값에서 읽는다(이슈 #20060 판 3).
        범위는 기기가 기억한 보는 저장소(`ui.scope()`, 이슈 #20179 판 4)다 — 잠시 보기(`?repo=`)는 질의라 열쇠에 안 든다."""
        if ui.iwin_on():
            form = "iwin"                  # 이슈 창·따로 창 안 이슈 문서(이슈 #20445) — 들머리가 `wdiw` 를 떼어 맨 주소와 같은 판정을 받는다
        elif ui.chrome_on() and ui.slot_on():
            form = "slot"
        elif ui.chrome_on() and ui.stage_slot_on():
            form = "stage"                 # 폰 단계 칸(이슈 #20200 판 2) — 들머리가 `wdstage` 를 떼어 맨 주소와 같은 판정을 받는다
        else:
            form = ui.chrome_on()
        return path, (config.base_path() if config.request_is_relay() else None), form, ui.scope()

    def _target_body(self, u, q, agents=None):
        """여섯 대상 갈래(맨 `/issues`·`/merge`·상세·`/field`)의 (code, body) — 미리 짓기가 켜졌고 질의 없는 GET(사외 길 탭 범위 `repo=` 는 질의로 치지 않는다, #20331)이면 저장소를 먼저 본다(`prebuild.Manager.get`),
        아니면 지금처럼 직접 그린다. 머리·사외 바꿔 쓰기·압축은 부르는 쪽의 `_send` 그대로다(본문만 바뀐다). `agents` 는 상세·
        `/merge` 라우트가 잰 (행, 사유). 사외 접두면 셸 자산 주소(`/assets/<해시>`)를 이 콘솔에 등록해 둔다 — 짓기 프로세스나
        앞선 요청이 그린 본문이 가리키는 주소다. 직접 그리기의 예외는 그대로 올린다(라우트가 실패 화면으로 접는다)."""
        key = self._target_key(u.path)
        mgr = _PREBUILD
        # 칸(`wdslot=1`, 이슈 #20088)은 열쇠의 꼴이 달라 제 판을 낸다 — 들머리가 `wdslot` 을 질의에서 떼어 내므로(`_drop_query_key`)
        # 맨 주소의 칸 요청도 `u.query` 가 빈다. 첫 진입 부트(`deskboot.js`)를 실을 요청은 저장소 판에 그 한 줄을
        # 끼운다 — 사외 길은 데스크톱 문서마다 부트가 실려(이슈 #20148) 저장소를 건너뛰면 브라우저 탭까지 느려진다.
        # 사외 길 탭의 `repo=` 는 그 탭의 기억이고 열쇠의 범위 칸(`ui.scope()`)에 이미 들었다 — 잠시 보기가 아니라(`scope.entry`) 질의 판정에서
        # 뺀다. 안 빼면 저장소를 고른 탭의 이동이 늘 직접 그리기다(#20331 실측: `/issues` 0.6~1.1초 대 지은 본문 0.01초). 다섯 대상은 모두
        # 범위를 따라가는 화면이라 탭 범위 이름이 `repo` 다(`scope._tab_key`). 쿠키 길의 `repo=` 는 잠시 보기라 그대로 직접 그린다
        qu = _drop_query_key(u, "repo") if config.request_is_relay() else u
        # 세션 목록을 못 읽은 그림(사유가 있다)은 저장소에 두지 않는다 — 두면 목록이 살아난 뒤에도 「다시 읽기」 첫 누름이 옛 실패 화면을
        # 「내고 다시 짓기」로 한 번 더 받는다(이슈 #20506)
        if mgr is None or qu.query or self.command != "GET" or (agents and agents[1]):
            return render_target(key, target_ctx(key, agents=agents), q)
        ctx, state, gen = _pb_ctx(key, agents)
        mode = (self.headers.get("Sec-Fetch-Mode") or "").strip().lower()
        # 사람 = 토큰 머리 없는 요청(세션·CLI 가 아니다). 쪽 이동 = navigate, 또는 Fetch Metadata 가 없는 요청(`next_action.human_get` 과
        # 같은 판단 — https 가 아닌 주소엔 그 머리가 안 붙는다). 조각 fetch(`cors`·`same-origin`)는 다시 짓기를 깨우지 않는다.
        boot = ui.desk_boot_on()
        sboot = ui.stage_boot_on()       # 폰 단계 갈아타기 부트(이슈 #20200 판 2) — 같은 까닭으로 끼운다(데스크톱 부트 뒤 자리)
        ui.set_desk_boot(False)          # 저장소가 직접 그려도 부트 없는 판이어야 아래 끼우기가 한 번만 선다
        ui.set_stage_boot(False)
        out = mgr.get(key, ctx, state, gen, human=not self.headers.get("X-Watchdog-Token"), nav=mode in ("", "navigate"))
        if boot:
            out = out[0], ui.add_desk_boot(out[1])
        if sboot:
            out = out[0], ui.add_stage_boot(out[1])
        # 사외 길에서 범위를 Referer 로 정한 요청 — 짓기 프로세스는 요청 지역 값 `relay_fill` 을 몰라 지은 본문에 fill 이 없다(최종 리뷰 I-1).
        # 사외 길 질의 `repo=` 로 범위가 온 요청은 주소에 이미 범위가 있어 fill 이 꺼져 있다(`relay_tab` 의 둘째 값) — 지은 본문 그대로 낸다(#20331)
        if ui.relay_fill_on():
            out = out[0], ui.add_relay_fill(out[1])
        if key[1] is not None:
            ui.shell_css_url()
            ui.manifest_url()
        return out

    def do_GET(self):
        """GET 라우트. 본체는 `_do_get` — 여기는 요청의 「누구」를 심고 지우는 짝만 맡는다(`do_POST` 와 같다)."""
        _REQ.logged = False
        auth.bind_request(self.headers)
        self._bind_relay_base()
        self._bind_scope()
        ui.bind_request_view(_view_read)     # 보기 설정(이슈 #20317) — 문서를 그릴 때 한 번 읽는다
        # 화면 신선도 번호는 요청 들머리에서 잡는다(이슈 #20004 설계 2.3) — 그린 뒤에 재면 그리는 사이의 쓰기를 놓친다.
        changes.begin()
        try:
            if not self._guest_refused("GET") and not self._door_refused("GET"):
                self._do_get()
        finally:
            config.set_request_base(None)
            self._door_clear()
            _REQ.via = _REQ.nav = _REQ.move = ""
            auth.clear()
            changes.end()
            ui.set_request_path(None)    # 요청 밖(같은 스레드에서 그리는 시험·도구)에 앞 요청 주소가 새지 않게
            ui.set_slot(False)           # 칸 모드·첫 진입 부트도 같은 까닭으로 지운다(이슈 #20088)
            ui.set_stage_slot(False)     # 단계 칸 문서도(이슈 #20200 판 2)
            ui.set_desk_boot(False)
            ui.set_secwin(False)         # 조수 창 모드도(이슈 #20243)
            ui.set_iwin(False)           # 이슈 창 안 문서도(이슈 #20445)
            ui.set_stage_boot(False)
            ui.clear_scope()             # 보는 저장소도 같은 까닭으로(이슈 #20179 판 4)
            ui.clear_request_view()      # 보기 설정도(이슈 #20317)

    def _do_get(self):
        _REQ.ua = self.headers.get("User-Agent", "")
        try:
            u = urllib.parse.urlparse(self.path)
            if u.path == "/":
                # 사외 길은 중계가 `Host` 를 떼므로 바깥 origin 의 호스트로 견준다
                host = urllib.parse.urlsplit(tlsserve.relay_origin(self)).netloc or self.headers.get("Host", "")
                _REQ.nav = nav_mark(self.headers, host, config.base_path())
            ui.set_request_path(_app_path(u.path))   # 서브탭 aria-current 의 page/true 가르기(이슈 #2308) — 요청마다 덮어쓴다
            q = urllib.parse.parse_qs(u.query)
            # 이슈 창·따로 창 안 이슈 문서(이슈 #20445) — `wdiw=1` 만 켠다. 크롬 판정보다 먼저다(표지면 크롬을 끈다). 요청마다 덮어쓴다.
            ui.set_iwin((q.get(ui.IWIN_PARAM) or [""])[0] == "1")
            # 패널 컨텍스트(spec §3) — 요청마다 리셋한다. `chrome=0` 과 이슈 창 표지만 끈다.
            ui.set_chrome((q.get("chrome") or [""])[0] != "0" and not ui.iwin_on())
            # 조수 창 모드(이슈 #20243 작업 6) — `chrome=0` 과 함께인 `secwin=1` 만 켠다. 요청마다 덮어쓴다.
            ui.set_secwin(not ui.chrome_on() and (q.get("secwin") or [""])[0] == "1")
            # 칸 모드(이슈 #20088) — `wdslot=1` 만 켠다. 첫 진입 부트는 아래 셸 판정이 정한다. 둘 다 요청마다 덮어쓴다.
            ui.set_slot((q.get(ui.SLOT_PARAM) or [""])[0] == "1")
            # 단계 칸 문서(이슈 #20200 판 2) — `wdstage=1` 만 켠다. 껍데기 표지 `stage` 는 아래 셸 판정이 `q` 로 읽는다(떼기 앞이다).
            ui.set_stage_slot((q.get(ui.STAGE_PARAM) or [""])[0] == "1")
            ui.set_desk_boot(False)
            ui.set_stage_boot(False)
            if u.path == "/":
                # 들머리(이슈 #20010 → #20145 판 2 판단 22·23) — 「지금」 쪽은 이슈 화면으로 합쳤다. `/` 는 무엇이든 302 한다:
                # 고른 첫 화면, 없거나 서지 않으면 `/issues`. 담기 뒤 `?added=`·머지 실패 행의 `?nx=` 는 이슈 화면이 토스트로
                # 받는다(고정 낱말만 — 되울리지 않는다). 셸 질의 둘(칸 `wdslot`, 셸 아님 `desk`)은 이어 싣는다. 셸 판정보다
                # 먼저다 — 따라온 문서 이동이 그 화면 주소로 셸을 받는다.
                dest = ui.home_path()
                added = _qint(q, "added")
                nx = (q.get("nx") or [""])[0]
                if added is not None:
                    dest = f"/issues?added={added}"
                elif nx in ("retry", "dismiss", "refused"):
                    dest = f"/issues?nx={nx}"
                keep = [(k, v) for k, v in urllib.parse.parse_qsl(u.query)
                        if k in (ui.SLOT_PARAM, desk.OFF_PARAM, ui.STAGE_PARAM, ui.STAGE_SHELL_PARAM, ui.IWIN_PARAM)]
                if keep:
                    dest += ("&" if "?" in dest else "?") + urllib.parse.urlencode(keep)
                self._redirect(dest)
                return
            # 한 창 여러 칸 셸 문서(이슈 #20088) — 사외 접두 묶기(do_GET) 뒤, 라우트·미리 짓기 앞.
            app = _app_path(u.path)
            relay = config.request_is_relay()
            if not config.any_ticket():         # 표 주소(격리 문서·손님)에는 셸도 부트도 없다
                if desk.wants_shell(self.command, app, q, self.headers):
                    target = app + ("?" + u.query if u.query else "")
                    self._send_bytes(200, desk.render_shell(target, stamp=changes.stamp(), keep=relay).encode(),
                                     "text/html; charset=utf-8", (("Cache-Control", "no-store"),))
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 200)
                    return
                # 폰 단계 껍데기(이슈 #20200 판 2) — 주소 표지 `stage=1` 인 크롬 화면 문서 이동. 판정은 떼기 앞의 `q` 를 읽는다.
                if stageshell.wants_shell(self.command, app, q, self.headers):
                    sq = _drop_query_key(_drop_query_key(_drop_query_key(u, ui.STAGE_SHELL_PARAM), stageshell.HIST_PARAM),
                                         stageshell.MENU_PARAM).query
                    target = app + ("?" + sq if sq else "")
                    self._send_bytes(200, stageshell.render_shell(target, stamp=changes.stamp(),
                                                                  menu_rows=desk._flag(q, stageshell.MENU_PARAM, "1")).encode(),
                                     "text/html; charset=utf-8", (("Cache-Control", "no-store"),))
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 200)
                    return
                ui.set_desk_boot(desk.boot_wanted(self.command, app, q, self.headers))
                ui.set_stage_boot(stageshell.boot_wanted(self.command, app, q, self.headers, relay))
            # 셸 질의 둘(칸 `wdslot`, 셸 아님 `desk`)은 위 판정만 읽고 라우트에 닿지 않는다 — 「질의가 비었나」·질의 키 집합으로
            # 보기를 가르는 라우트(맨 `/issues` 의 차례별)와 #20060 미리 짓기(`u.query` 빈 주소만)가 그 질의 없는 주소와 같은 화면을
            # 내고, `/confirm`·`/op` 의 매개변수에도 섞이지 않는다. 남은 마디는 글자 그대로다.
            bare = _drop_query_key(_drop_query_key(u, ui.SLOT_PARAM), desk.OFF_PARAM)
            # 단계 표지 둘(칸 `wdstage`, 껍데기 `stage` — 이슈 #20200 판 2)도 같다
            bare = _drop_query_key(_drop_query_key(bare, ui.STAGE_PARAM), ui.STAGE_SHELL_PARAM)
            bare = _drop_query_key(bare, ui.IWIN_PARAM)     # 이슈 창 표지(이슈 #20445)도 — 미리 지은 판을 받는다
            if bare.query != u.query:
                u = bare
                q = urllib.parse.parse_qs(u.query)
            # added: 빠른등록 302 가 싣는 방금 담긴 이슈 id(토스트용). 숫자만
            # 통과시킨다 — 임의 문자열이 토스트로 화면에 오르면 안 된다.
            added_raw = (q.get("added") or [""])[0]
            added = int(added_raw) if added_raw.isdecimal() else None
            # renamed(붙이기 302 가 싣는 '이름은 못 고쳤다' 표식, 이슈 #378)는 상세 그리기(`_draw_target`)가 같은 폭으로 푼다.
            if u.path.startswith(showroute.PREFIX):
                # 세션이 등록한 폴더·파일·서버(이슈 #20059 판 2, 설계 4.2) — 응답·격리 머리는 showroute 가 전부 낸다. `_do_post` 와
                # 같이 표보다 앞이다: 손님에게 열린 주소라(판 4) 플러그인 행이 이 접두를 받아 대신 답하지 못하게 한다
                scode = showroute.handle(self, "GET", u, 0)
                _log("GET", "/show/<key>/", bool(self.headers.get("X-Watchdog-Token")), scode)
                return
            route = GET_ROUTES.resolve("GET", u.path)
            if route is not None:
                # 표가 받은 라우트(이슈 #737). 핸들러가 직접 응답했으면 None,
                # 아니면 (code, body) 를 돌려 아래 공통 _send 를 탄다.
                out = self._route_fn(route)(u, q)
                if out is None:
                    return
                code, body = out
            elif u.path == changes.PATH and q.get("typing") == ["1"]:
                # 글 쓰는 중 신호(이슈 #20877) — 때 하나만 적고 빈 204. 치는 화면이 20초마다 보내서 감사 줄은 남기지 않는다
                _REQ.logged = True
                typingmark.mark()
                self._send_bytes(204, b"", None, (("Cache-Control", "no-store"),))
                return
            elif u.path == changes.PATH:
                # 화면 신선도 긴 대기(이슈 #20004 설계 2.3). 토큰을 보지 않는다 — 변경 낱말과 이슈 번호만 나가고 본문은 안 나간다.
                _REQ.move = changes.move_mark((q.get("move") or [""])[0])   # 재는 줄(이슈 #20060) — 꼬리는 `_log` 가 붙인다
                code, obj = changes.reply(q)
                self._send_bytes(code, b"" if obj is None else json.dumps(obj).encode(),
                                 "application/json; charset=utf-8", (("Cache-Control", "no-store"),))
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path == statusbar.PATH:
                # 상태 표시줄(이슈 #20109) — 데스크톱 셸이 창마다 5초에 한 번 묻는다. 그래서 감사 줄을 남기지 않는다(받는 쪽이 끊은 때도
                # 같게 「이미 적었다」로 둔다). 표로 온 요청은 글 없는 404 다 — 명령과 기계 값이 남에게 보이지 않게(손님은 들머리가 끊었다).
                _REQ.logged = True
                if config.request_ticket():
                    self._send_bytes(404, b"", "text/plain; charset=utf-8", _NOSNIFF)
                    return
                # 보는 저장소는 기기가 기억한 값으로 그린다(이슈 #20179 판 4) — 잠시 보기는 따르지 않는다(판단 47)
                body = json.dumps(statusbar.BOARD.reply((q.get("pane") or [""])[0], scope=ui.scope()), ensure_ascii=False)
                self._send_bytes(200, body.encode(), "application/json; charset=utf-8", (("Cache-Control", "no-store"),))
                return
            elif u.path == perf_view.DATA_PATH:
                # 현황 성능 탭의 값(이슈 #20163) — 보이는 동안 5초마다 묻는다. 그래서 감사 줄을 남기지 않는다(`statusbar.PATH` 와 같다).
                # 표로 온 요청은 글 없는 404 다 — 명령줄과 기계 값이 남에게 보이지 않게. 물을 때마다 고른 PC(`?pc=`)의 수집을 살려 둔다.
                _REQ.logged = True
                if config.request_ticket():
                    self._send_bytes(404, b"", "text/plain; charset=utf-8", _NOSNIFF)
                    return
                got = perf_view.answer(q, bad=_infra_bad(_load_snapshot()), now=time.time())
                self._send_bytes(200, json.dumps(got, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                                 (("Cache-Control", "no-store"),))
                return
            elif u.path == issueload.DATA_PATH:
                # 이슈 목록 행의 이슈별 CPU(이슈 #20268) — 목록이 보이는 동안 5초마다 묻는다. 그래서 감사 줄을 남기지 않는다(`perf_view.DATA_PATH` 와 같다).
                # 표로 온 요청은 글 없는 404 다. 물을 때마다 프로세스 훑기를 살려 둔다. 이 갈래는 `/issues/<번호>` 길 읽기보다 앞이다.
                _REQ.logged = True
                if config.request_ticket():
                    self._send_bytes(404, b"", "text/plain; charset=utf-8", _NOSNIFF)
                    return
                boxstat.SAMPLER.procs_wanted()
                got = issueload.FAR.add(issueload.load_reply(boxstat.SAMPLER, issueload.ATTR, issuelow.lowered() | issuelow.far_lowered().keys()))
                if (q.get("users") or [""])[0] == "1":          # 폰 ＋ 판의 「많이 쓰는 것」(이슈 #20679) — 5초마다 도는 목록의 물음은 그대로다
                    got.update(perf_view.load_users(boxstat.SAMPLER, issueload.ATTR))
                self._send_bytes(200, json.dumps(got, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                                 (("Cache-Control", "no-store"),))
                return
            elif u.path == outpulse.DATA_PATH:
                # 진행 중 줄의 출력 토큰(이슈 #20699) — 목록이 보이는 동안 5초마다 묻는다. 그래서 감사 줄을 남기지 않는다(`issueload.DATA_PATH` 와 같다).
                # 표로 온 요청은 글 없는 404 다. 이 갈래도 `/issues/<번호>` 길 읽기보다 앞이다.
                _REQ.logged = True
                if config.request_ticket():
                    self._send_bytes(404, b"", "text/plain; charset=utf-8", _NOSNIFF)
                    return
                got = outpulse.reply(tracker.connect, time.time(), auth.acting_user())
                self._send_bytes(200, json.dumps(got, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                                 (("Cache-Control", "no-store"),))
                return
            elif u.path == skyline_page.DATA_PATH:
                # 이슈 스카이라인의 값(이슈 #20328 판 2) — 보이는 동안 30초마다 묻는다. 그래서 감사 줄을 남기지 않는다(`perf_view.DATA_PATH` 와 같다).
                # 표로 온 요청은 글 없는 404 다 — 이슈 제목이 남에게 보이지 않게. 못 읽음은 `ok: false` 와 지난 값으로 200 이다(R4-21)
                _REQ.logged = True
                if config.request_ticket():
                    self._send_bytes(404, b"", "text/plain; charset=utf-8", _NOSNIFF)
                    return
                got = skyline_page.reply(replay=(q.get("replay") or [""])[0] == "1")   # 다시 보기에 들어갈 때 사건 목록 통째(판 3)
                self._send_bytes(200, json.dumps(got, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                                 (("Cache-Control", "no-store"),))
                return
            elif u.path == river_page.DATA_PATH:
                # 「최근 2주」의 두 주 하나와 찾기(이슈 #20806) — 읽기만 한다. 옮길 때와 다시 볼 때마다 묻는다. 그래서 감사 줄을 남기지 않는다.
                # 표로 온 요청은 글 없는 404 다 — 이슈 제목이 남에게 보이지 않게.
                _REQ.logged = True
                if config.request_ticket():
                    self._send_bytes(404, b"", "text/plain; charset=utf-8", _NOSNIFF)
                    return
                code, got = river_page.json_reply(urllib.parse.parse_qs(u.query, keep_blank_values=True))     # 빈 `find=` 도 찾기다
                self._send_bytes(code, json.dumps(got, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                                 (("Cache-Control", "no-store"),))
                return
            elif u.path == map_page.DATA_PATH:
                # 「전체 지도」의 지도·카드·제목·찾기(이슈 #20806 판 3) — 읽기만 한다. 다가가고 누르고 다시 볼 때마다 묻는다. 그래서 감사 줄을
                # 남기지 않는다. 표로 온 요청은 글 없는 404 다 — 이슈 제목이 남에게 보이지 않게.
                _REQ.logged = True
                if config.request_ticket():
                    self._send_bytes(404, b"", "text/plain; charset=utf-8", _NOSNIFF)
                    return
                code, got = map_page.json_reply(urllib.parse.parse_qs(u.query, keep_blank_values=True))       # 빈 `find=` 도 찾기다
                self._send_bytes(code, json.dumps(got, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                                 (("Cache-Control", "no-store"),))
                return
            elif u.path == pc_view.DATA_PATH:
                # PC 탭의 값(이슈 #20228) — 보이는 동안 주기로 묻는다. 그래서 감사 줄을 남기지 않는다(`perf_view.DATA_PATH` 와 같다).
                # 표로 온 요청은 글 없는 404 다 — PC 주소·표본이 남에게 보이지 않게.
                _REQ.logged = True
                if config.request_ticket():
                    self._send_bytes(404, b"", "text/plain; charset=utf-8", _NOSNIFF)
                    return
                got = pc_view.reply(pcs.current_board(), time.time())
                self._send_bytes(200, json.dumps(got, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                                 (("Cache-Control", "no-store"),))
                return
            elif u.path == pc_view.CHECK_PATH:
                # 저장한 PC 의 점검 칸 조각(이슈 #20730) — 점검이 도는 동안 `web/pcs.js` 가 되풀이해 받는다. 표로 온 요청은 `DATA_PATH` 처럼 글 없는 404 다
                _REQ.logged = True
                got = None if config.request_ticket() else pc_view.check_reply((q.get("name") or [""])[0][:24], auth.page_token(), time.time())
                self._send_bytes(200 if got else 404, (got or "").encode(), "text/html; charset=utf-8", (("Cache-Control", "no-store"),))
                return
            elif u.path == perf_view.OLD_PATH:
                # 옛 주소(계획 첫 판의 성능 탭) — 성능 탭이 현황의 첫 탭 `/infra` 가 됐다(사용자 답 20163.4). 질의는 잇는다
                self._redirect(perf_view.PATH + (f"?{u.query}" if u.query else ""))
                return
            elif u.path == perf_view.PATH:
                # 현황 성능 탭(이슈 #20163) — 뼈대 한 장. 값은 위 `DATA_PATH` 를 `web/perf.js` 가 5초마다 받아 그린다
                board = _pc_board()
                code, body = 200, perf_view.render_page(bad=_infra_bad(_load_snapshot()), warn=perf_view.warn(board, time.time()),
                                                        pc_bad=pc_view.trouble(board), acts=perf_view.acts(board))
            elif u.path == pc_view.PATH:
                # 현황 PC 탭(이슈 #20228 판 2) — 등록 행 + 표본 판정의 카드. 쪽 전체가 30초마다 다시 그려진다. 등록부를 못 읽으면
                # 탭 줄은 남기고 본문에 오류 띠를 낸다
                far, term = None, False
                try:
                    board, err = pcs.current_board(), ""
                    far = pc_view.far_of(board)
                    if not self._term_stranger():
                        with contextlib.closing(tracker.connect()) as conn:
                            term = termopen.safe(conn, board)          # 터미널 몫만 깨지면 나머지 탭은 그대로 선다
                except Exception as e:  # noqa: BLE001
                    board, err = None, type(e).__name__
                code, body = 200, pc_view.render_page(board, bad=_infra_bad(_load_snapshot()),
                                                      warn=perf_view.warn(board, time.time()), line=linestate.for_page(board),
                                                      now=time.time(), token=auth.page_token(), error=err,
                                                      goes=pc_view.goes_of(board, time.time()), far=far, term=term)
            elif u.path == menucount.PATH:
                # 메뉴 숫자(이슈 #20115) — 스레드가 세어 둔 값을 내고 결정만 지금 센다. `/fresh` 처럼 토큰을 보지 않는다(수만 나간다).
                # 감사 줄을 남기지 않는다 — 창마다 5초에 한 번이라 하루 1만 줄이 넘고 화면 연 날 셈에 섞인다. 받는 쪽이 끊은 때도
                # 같게 「이미 적었다」로 둔다.
                _REQ.logged = True
                MENU.asked()
                # `s` 는 이 기기가 기억한 범위 키(전체면 null, 이슈 #20179 판 4) — 배지가 `by[경로][s]` 를 그린다. 잠시 보기는 따르지 않는다(판단 47)
                # `nm` 은 답에 나온 범위 키의 이름(작업 7) — 레일·칩의 「<저장소> 문제 n」·「<저장소> 줄 정지」 글이 쓴다
                got = {**MENU.reply(), "s": ui.scope()}
                if not config.request_ticket():     # 폰 ＋ 단추의 부하(이슈 #20679) — 링크 표로 온 요청에는 싣지 않는다(`/statusbar` 가 404 인 것과 같은 까닭)
                    got["load"] = statusbar.phone_load(boxstat.SAMPLER, datetime.datetime.now())
                self._send_bytes(200, json.dumps({**got, "nm": scope.names(got)}).encode(), "application/json; charset=utf-8",
                                 (("Cache-Control", "no-store"),))
                return
            elif u.path == scope_picker.PATH:
                # 보는 저장소 고르개 판(이슈 #20179 판 4 작업 7) — 열 때마다 받는다(줄마다 수가 지금 값이어야 한다). 고른 줄은 기억한 범위다
                # (잠시 보기가 아니다 — 고르는 것은 기억이다). 수만 나가 토큰을 보지 않는다(`/menu-counts` 와 같다)
                _REQ.logged = True
                conn = tracker.connect()
                try:
                    html = scope_picker.render(conn, ui.scope(), panes=scope_picker.panes_of(u.query))
                finally:
                    conn.close()
                self._send_bytes(200, html.encode(), "text/html; charset=utf-8", (("Cache-Control", "no-store"),))
                return
            elif u.path == rules_page.PATH:
                # 규칙(이슈 #20293) — 저장소에서 뜬 세션에 실리는 규칙과 문제. 읽기만 한다(그 모듈 머리말)
                fresh = (q.get("fresh") or [""])[0] == "1"
                try:
                    code, body = 200, rules_page.render_page(auth.page_token(), fresh=fresh,
                                                             q=(q.get("q") or [""])[0])
                except Exception as e:  # noqa: BLE001
                    code, body = 200, _page(f"규칙 조회 실패: {e}", title="규칙", active=rules_page.PATH)
            elif u.path == rules_page.LIST_PATH:
                code, body = 200, rules_page.render_list_fragment(auth.page_token(),
                                                                  fresh=(q.get("fresh") or [""])[0] == "1")
            elif u.path == retention_page.PATH:
                # 보관 현황(이슈 #2325) — 보관 정책 대장과 마지막 측정. 읽기만 한다(그 모듈 머리말).
                try:
                    code, body = 200, retention_page.render_page(auth.page_token(), (q.get("pc") or [""])[0])
                except Exception as e:  # noqa: BLE001
                    code, body = 200, _page(f"보관 현황 조회 실패: {e}", title="보관 현황", active=retention_page.PATH)
            elif u.path.startswith("/retention/"):
                # 보관 현황 비우기(이슈 #20485 6-2) — 목록 `/retention/clean/<키>/<목록 id>`·기록 `/retention/cleaned/<번호>`, 그 밖은 404.
                # 읽기만 한다(그 모듈 머리말). 이미 쓴 목록은 그 기록으로 302(판정 F3)
                try:
                    code, body = retention_clean_page.handle_get(u.path, auth.page_token())
                except Exception as e:  # noqa: BLE001 — 화면 안에서 말한다(`/retention` 갈래와 같은 꼴)
                    code, body = 200, _page(f"보관 현황 비우기 화면 조회 실패: {e}", title="보관 현황", active=retention_page.PATH)
                if code == 302:
                    self._redirect(body)
                    return
            elif u.path == asks_page.PATH:
                # 팀원 요청 목록(이슈 #20494 판 2 Task 7) — 팀 서버를 읽고, 못 닿으면 사본으로 받은·보낸 것만 그린다. 읽기만 한다
                code, body = asks_page.render_list()
            elif u.path.startswith(asks_page.DRAFT_PREFIX) and (asks_page.parse_draft_path(u.path) or (0, "x"))[1] == "":
                # 보내기 전 화면 — 받는 사람·볼 수 있는 사람·답 기한만 고친다(글과 파일 날수는 포털). 보내기는 아래 POST 다
                code, body = asks_page.render_draft(auth.page_token(), asks_page.parse_draft_path(u.path)[0])
            elif u.path == usage_page.PATH:
                # 토큰 사용량(이슈 #20436) — 센 것을 읽기만 한다. 보기는 모두 질의(`tab`·`by`·`pick`·`days`·`issue`·`n`)다(그 모듈 머리말)
                try:
                    code, body = usage_page.render_page(q, auth.page_token())
                except Exception as e:  # noqa: BLE001
                    code, body = 200, _page(f"토큰 사용량 조회 실패: {e}", title=usage_page.TITLE, active=usage_page.home()[0])
            elif u.path == updaterun.RUN_PATH:
                # 「지금 업데이트」의 진행(이슈 #20311) — 마지막 실행 기록·도는 중·자동 배포 중, `?log=1` 이면 로그 끝 40줄. 화면이 기록이
                # 끝나지 않은 동안 2초마다 묻는다 — 그래서 감사 줄을 남기지 않는다(`perf_view.DATA_PATH` 와 같다)
                _REQ.logged = True
                got = updaterun.reply(with_log=(q.get("log") or [""])[0] == "1")
                self._send_bytes(200, json.dumps(got, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                                 (("Cache-Control", "no-store"),))
                return
            elif u.path == ui.APP_REC:
                # 폰 녹음(이슈 #20594 판 4) — 관제소 앱은 이 주소를 가로챈다. 여기 닿는 것은 브라우저라 안내 한 장이다
                code, body = 200, app_view.rec_page()
            elif u.path == update_page.PATH:
                # 업데이트(이슈 #20310) — 이 관제소의 버전·최신 버전·업데이트 기록. 망에 닿는 곳은 (B)에서 마지막 확인이 10분 넘었을 때의
                # 확인 하나다(`updateinfo.cached_or_check`). 읽기 실패는 `render_page` 가 화면 안에서 말한다
                code, body = 200, update_page.render_page(auth.page_token(), q)
            elif u.path == repos_page.PATH:
                # 저장소(이슈 #20028) — 등록된 저장소에서 무엇이 되고 안 되면 왜인가. 읽기만 하고 git 을 안 부른다. 판정 실패는
                # `render_page` 가 화면 안에서 말한다
                code, body = 200, repos_page.render_page(auth.page_token(), q)
            elif u.path == showpage.PATH:
                # 보여 주는 화면(이슈 #20059 판 4) — 정확 경로만이다. `/show/` 아래는 위에서 `showroute` 가 받고, 손님은
                # `_guest_refused` 가 먼저 끊는다. 목록을 못 읽으면 `render_page` 가 화면 안에서 말한다
                code, body = 200, showpage.render_page(auth.page_token())
            elif u.path == dashboard_page.PATH:
                # 대시보드(이슈 #2386) — 셸과 뼈대. 본문은 아래 갈래가 다시 세서 낸다(`data-frag`)
                try:
                    code, body = 200, dashboard_page.render_page(auth.page_token(), q)
                except Exception as e:  # noqa: BLE001
                    code, body = 200, _page(f"대시보드 조회 실패: {e}", title="대시보드", active=dashboard_page.PATH)
            elif u.path == skyline_page.PATH:
                # 이슈 스카이라인(이슈 #20328 판 2) — 셸과 지난 값. 값은 쪽 스크립트가 `/skyline/data` 에서 곧바로 받는다
                code, body = 200, skyline_page.render_page(auth.page_token(), q)
            elif u.path == river_page.PATH:
                # 「최근 2주」 화면(이슈 #20806) — 쪽에 첫 두 주의 제목이 실려, 표로 온 요청에는 위의 JSON 처럼 글 없는 404 다
                if config.request_ticket():
                    self._send_bytes(404, b"", "text/plain; charset=utf-8", _NOSNIFF)
                    return
                code, body = 200, river_page.page_reply(q)
            elif u.path == map_page.PATH:
                # 「전체 지도」 화면(이슈 #20806 판 3) — 쪽에 이슈 제목이 실려, 표로 온 요청에는 위의 JSON 처럼 글 없는 404 다
                if config.request_ticket():
                    self._send_bytes(404, b"", "text/plain; charset=utf-8", _NOSNIFF)
                    return
                code, body = 200, map_page.page_reply(q)
            elif u.path == dashboard_page.BODY_PATH:
                # 대시보드 본문 — 요청 때마다 tracker.db 를 읽기 전용으로 다시 센다. 예외는 아래 500 으로 떨어지고 셸 자리
                # (`data-fail`)가 「대시보드를 그리지 못했다」로 바뀐다
                code, body = 200, dashboard_page.render_body(q)
            elif u.path == fieldstart.PATH:
                # 기술지원 시작(이슈 #2022) — 사이트·날짜 폼 하나. 제출은 POST 표의 `/field/start`. 그리기는 미리 짓기와 한 자리다
                # (`render_target`, 이슈 #20242) — 질의 없는 GET 은 지어 둔 판을 받는다. 그리기 실패는 `render_page` 가 화면에 접는다
                code, body = self._target_body(u, q)
            elif u.path == secretary.PAGE_PATH:
                # 조수 시작(이슈 #20111) — 단추 하나. 제출은 POST 표의 같은 주소. `?repo=<키>` 면 그 저장소의 조수(#20243)
                code, body = 200, secretary.render_page(auth.page_token(), (q.get("repo") or [None])[0] or None)
            elif u.path in OLD_NOW_FRAGS:
                # 옛 「지금」 조각 다섯(이슈 #20145 판 2, 5절) — 쪽은 이슈 화면으로 합쳤다. 열린 옛 탭이 30초마다 다시 받아도 오류를
                # 되풀이하지 않게 200 빈 조각 한 줄이다(`data-refetch` 없음). 한 판 뒤 걷는다.
                code, body = 200, OLD_NOW_GONE
            elif u.path == secretary_board.PATH:
                # 조수 입구(이슈 #20111 판 3, 시안 결정 10·37) — 안 끝난 임시 조수가 있으면 고르기 화면, 아니면 조수 대화나 시작
                # 화면으로 302 다. `?repo=<키>` 면 그 저장소 조수(#20243). 아무것도 쓰지 않는다. 사외 길에서도 열린다(폰).
                # 바로가기 「음성 메시지 — 조수」(`?voice=1`, 이슈 #20347)의 녹음은 대화 화면이 시작한다.
                code, body, loc = self._secretary_home((q.get("repo") or [None])[0] or None, (q.get("voice") or [""])[0] == "1")
                if loc:
                    self._redirect(loc)
                    return
            elif u.path == secretary_board.STATE_PATH:
                # 조수 판 JSON(이슈 #20111 판 3) — 단추·고르기가 묻는다. 아무것도 쓰지 않는다. 사외 길에서도 열린다(폰 — 표시줄이 없다).
                # `slot` 은 폰 하단 끝 단추에 둔 것(이슈 #20544) — 다른 폰 화면이 이 물음에 따라온다(web/phoneslot.js).
                body = json.dumps({**self._secretary_state(), "slot": ui.phone_slot()}, ensure_ascii=False)
                self._send_bytes(200, body.encode(), "application/json; charset=utf-8", (("Cache-Control", "no-store"),))
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 200)
                return
            elif _SEC_TALK_RE.fullmatch(u.path):
                # 조수·임시 조수 대화(이슈 #20111 판 3) — 이슈 대화 면과 같은 몸이다. 다른 이슈 번호면 그 이슈의 대화 면으로 302.
                iid = int(_SEC_TALK_RE.fullmatch(u.path)[1])
                if not self._is_secretary_chat(iid):
                    self._redirect(f"/issues/{iid}/talk" + (f"?{u.query}" if u.query else ""))
                    return
                code, body = self._talk_page(iid, q)
            elif u.path == todos.NEXT_PATH:
                # 할 일 화면 조각(이슈 #2145) — 골격의 두 자리 `part=top`(답 기다림·머지 실패·멈춤·계정)·`part=rep`(안 본
                # 리포트). 그 밖 값은 위 자리.
                part = (q.get("part") or [""])[0]
                code, body = 200, todos.render_fragment(auth.page_token(), part=part if part in todos.PARTS else "top")
            elif u.path == delegate_view.PATH:
                # 맡길 거리(이슈 #1228). bundle 은 글자 그대로(그리는 쪽이 덩어리 머리와 대조만 한다), gave·bundled 는
                # added 와 같은 폭으로 숫자만 통과시킨다 — 임의 문자열이 토스트로 오르면 안 된다.
                gave_raw = (q.get("gave") or [""])[0]
                bundled_raw = (q.get("bundled") or [""])[0]
                code, body = 200, delegate_view.render_page(
                    auth.page_token(), more=(q.get("more") or [""])[0] == "1",
                    bundle=(q.get("bundle") or [None])[0],
                    gave=int(gave_raw) if gave_raw.isdecimal() else None,
                    bundled=int(bundled_raw) if bundled_raw.isdecimal() else None, q=(q.get("q") or [""])[0])
            elif u.path == delegate_view.LIST_PATH:
                # 맡길 거리 목록 조각 — 맡긴 뒤 다시 받기와 세션 모으는 중 백오프(`data-refetch`)가 부른다
                code, body = 200, delegate_view.render_list_fragment(
                    auth.page_token(), more=(q.get("more") or [""])[0] == "1",
                    bundle=(q.get("bundle") or [None])[0])
            elif u.path.startswith("/fragment/"):
                # 화면 조각은 전부 플러그인 행이다(판 G — 오늘·비서 조각 아홉은 google). 표가 모르는
                # 이름은 여기서 404 다.
                code, body = 404, _not_found(u.path)
            elif u.path == perf_view.CHECK_PATH:
                # 현황 점검 탭(이슈 #20163 — 성능 탭이 첫 탭 `/infra` 다). relay 조회 실패가 대시보드를 막지 않는다 — 감시 점검은 로컬
                # snapshot 에서 오므로 타워 ssh 가 죽어도 그 부분은 여전히 참이다.
                tracks, tracks_error = NOT_ASKED, None
                if not RELAY_SSH[-1]:
                    tracks = RELAY_OFF          # relay 를 안 쓰는 자리 — ssh 하지 않는다(이슈 #20089)
                else:
                    try:
                        tracks = fetch_relay_status()
                    except Exception as e:
                        tracks_error = str(e) or e.__class__.__name__
                board = _pc_board()
                code, body = 200, render_dashboard(
                    _load_snapshot(), tracks, tracks_error, host=_infra_host(self.headers),
                    pc_bad=pc_view.trouble(board), warn=perf_view.warn(board, time.time()))
            elif u.path == "/plan":
                views = plugin_registry.screen_views("/plan")
                # 나눔 단추의 `remember=1` 은 적고 주소에서 뺀다(판 3 최종 리뷰 Important 1b — `plan.remember_loc`)
                loc = plan.remember_loc(u.query, tuple(v.key for v in views))
                if loc:
                    self._redirect(loc)
                    return
                try:
                    code, body = 200, plan.render_page(
                        auth.page_token(), tab=(q.get("tab") or [""])[0],
                        cap_raw=(q.get("cap") or [""])[0],
                        view_raw=(q.get("view") or [""])[0],
                        q=q, views=views)
                except Exception as e:
                    code, body = 200, _page(f"일정 조회 실패: {e}",
                                            title="일정", active="/plan")
            elif u.path == "/projects":
                try:
                    code, body = 200, projects.render_projects_page(auth.page_token())
                except Exception as e:
                    code, body = 200, _page(f"프로젝트 목록 조회 실패: {e}",
                                            title="프로젝트", active="/projects")
            elif u.path == "/projects/index.txt":
                code, text = projects.index_text()
                _log("GET", self.path,
                     bool(self.headers.get("X-Watchdog-Token")), code)
                self._send_plain(code, text)
                return
            elif u.path.startswith("/projects/") and "/file/" in u.path:
                # 프로젝트 첨부 내려받기(이슈 #240 1항) — 이슈 첨부와 같은
                # 인라인 렌더 금지 헤더(issue_file_view.download_headers 가 SOT).
                pkey, pfid = project_file_view_ids(u.path)
                data, frow = None, None
                if pkey is not None:
                    conn = tracker.connect()
                    try:
                        prow = tracker.project_get(conn, pkey)
                        if prow is not None:
                            frow = tracker.get_project_file(
                                conn, prow["id"], pfid)
                            data = project_file.read(conn, prow["id"], pfid)
                    finally:
                        conn.close()
                if data is None or frow is None:
                    code, body = 404, _page(
                        "없는 첨부 — 지워졌거나 본문 파일이 사라졌다",
                        title="프로젝트", active="/projects")
                else:
                    self._send_bytes(
                        200, data,
                        headers=project_file.download_headers(frow, pfid))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), 200)
                    return
            elif u.path.startswith("/projects/"):
                key, action = projects.parse_project_path(u.path)
                if key is not None and action == "brief":
                    code, text = projects.brief_text(key)
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    self._send_plain(code, text)
                    return
                if key is None or action:
                    code, body = 404, _page("없는 경로", title="프로젝트",
                                            active="/projects")
                else:
                    rev_raw = (q.get("rev") or [""])[0]
                    try:
                        body = projects.render_project_detail(
                            auth.page_token(), key,
                            rev=int(rev_raw) if rev_raw.isdecimal() else None)
                        code = 200 if body is not None else 404
                        body = body or _page("없는 프로젝트다", title="프로젝트",
                                             active="/projects")
                    except Exception as e:
                        code, body = 200, _page(f"프로젝트 조회 실패: {e}",
                                                title="프로젝트",
                                                active="/projects")
            elif u.path.startswith(customer_page.PREFIX):
                # 고객 하나의 화면(이슈 #20796) — `/body` 는 다시 그린 몸, `/mail` 은 메일을 받은 뒤의 몸이라 몇 초 걸린다
                code, body = customer_edit.panel(u.path, q) or customer_page.answer(u.path, q, auth.page_token())
            elif u.path.startswith("/batch/team/") and u.path.endswith("/runs"):
                # 팀 작업 지난 실행(이슈 #20223 판 3, 결정서 P5·P14) — 화면이 펼칠 때 5줄, 「이력 더」에 `limit` 을 키워 묻는다. JSON.
                jid, action = teamjobs.parse_path(u.path)
                code, obj = (404, {"ok": False, "runs": [], "msg": "없는 경로다"}) if (jid is None or action != "runs") \
                    else teamjobs.handle_runs(jid, q)
                self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                                 (("Cache-Control", "no-store"),))
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path == "/batch":
                try:
                    saved_raw = (q.get("saved") or [""])[0]
                    # 비십진(빈 문자열 포함)은 조용히 None 으로 — 손으로 친
                    # /batch?saved=abc 가 int() ValueError 로 500 이 되면 안
                    # 된다(parse_batch_path 가 남긴 교훈, 독립 리뷰 I8).
                    saved = int(saved_raw) if saved_raw.isdecimal() else None
                    # raced=<jid> — 「지금 실행」이 다른 발사기에 슬롯을
                    # 뺏겼을 때(F2)의 배너. saved 와 같은 파싱 규칙(재리뷰
                    # 승격 — 있는 자리를 그대로 재사용).
                    raced_raw = (q.get("raced") or [""])[0]
                    raced = int(raced_raw) if raced_raw.isdecimal() else None
                    # gated=<jid> — 게이트가 열릴 조건이 아니라 안 띄운 경우.
                    # raced 와 **다른 사실**이라 배너도 다르다(같은 배너를 쓰면
                    # "자동 발사가 먼저 처리했다" 라는 거짓 문구가 나간다).
                    gated_raw = (q.get("gated") or [""])[0]
                    gated = int(gated_raw) if gated_raw.isdecimal() else None
                    code, body = 200, batch.render_page(auth.page_token(),
                                                        saved=saved,
                                                        raced=raced,
                                                        gated=gated,
                                                        q=(q.get("q") or [""])[0],
                                                        # timer=<유닛>:<동작>:<rc> — 타이머 동작 뒤 배너(이슈 #20223 판 2)
                                                        timer=batch.parse_timer_mark((q.get("timer") or [""])[0]))
                except Exception as e:
                    code, body = 200, _page(f"배치 조회 실패: {e}",
                                            title="배치", active="/batch")
            elif u.path == "/merge":
                # 머지 큐(이슈 #107 6항·자동 처리 #113) — 대기 목록 + 자동/승인
                # 토글. 실행 주체는 워커다 — 사람은 승인·취소·재시도만 한다.
                # `?pushed=1`/`?raced=1` 은 「지금 push」(이슈 #240 B2)의 결과
                # 배너 — batch 의 `?raced=` 와 같은 꼴.
                # 그리기는 미리 짓기와 한 자리다(`render_target`, 이슈 #20060 판 3) — 「도는 push 세션」 판정 재료는 ctx 의 세션
                # 행이다. 캐시가 낡았거나 비었으면 요청 밖 갱신을 거는 것(`_merge_agents` 의 부수 효과)은 여기서 한다.
                try:
                    rows = _merge_agents()
                    code, body = self._target_body(u, q, agents=(rows, ""))
                except Exception as e:
                    code, body = 200, _page(f"머지 큐 조회 실패: {e}",
                                            title="머지 큐", active="/merge")
            elif u.path == "/merge/strip":
                # 작업 흐름 머리의 머지 큐 띠(이슈 #1082) — 조각. push 대기 수는 60초 캐시만 읽는다
                # (`render_strip` 머리말). 실패도 띠 모양 하나다.
                code, body = 200, merge_queue.render_strip(auth.page_token())
            elif u.path == merge_band.FRAG_PATH:
                # 머지 진행 띠 묶음 조각(이슈 #1328 구현자 검토 12~14) — `?k=head:<n>&k=panel:<n>&k=now`. 쪽에 보이는 띠
                # 자리를 한 번에 다시 그린다(`web/merge_band.js` 가 4초·30초마다). 못 읽은 자리도 띠 모양 하나다.
                code, body = 200, merge_band.render_fragment(q.get("k") or [], auth.page_token(), mine=(q.get("mine") or [""])[0],
                                                              user_id=auth.acting_user())
            elif merge_gate_view.parse_path(u.path)[0] is not None:
                # 게이트 로그 보기(이슈 #1328 결정 20) — `/merge/<id>/gate` 화면과 그 받기 `/merge/<id>/gate.json`.
                # 평문 `/merge/<id>/log` 바로 앞 갈래라 인증·팀 모드 관문이 그와 같다.
                rid, kind = merge_gate_view.parse_path(u.path)
                conn = tracker.connect()
                try:
                    if kind == "json":
                        code, text = merge_gate_view.poll_json(conn, rid, q)
                        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                        self._send_json(code, text)
                        return
                    code, body = merge_gate_view.render_page(conn, rid)
                finally:
                    conn.close()
            elif u.path.startswith("/merge/") and u.path.endswith("/log"):
                # 게이트 로그 평문 뷰(spec 4-2) — `/merge/<id>/log`. 빌드 도구가 쓴 본문을
                # 그대로 내므로 _send_plain(text/plain + nosniff). 없으면 404 평문 —
                # 이 기능 전의 요청이거나 gatelog 가 최신 500장 밖으로 정리한 행이다.
                rid, action = merge_queue.parse_merge_path(u.path)
                short = merge_queue.log_short(rid) if action == "log" else ""      # 읽기 앞에 묻는다
                text = gatelog.read(rid) if rid is not None and action == "log" else None
                if text is None:
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 404)
                    self._send_plain(404, merge_queue.log_absent(rid))
                    return
                # 도는 동안은 지금까지 받은 부분이다(이슈 #1328 결정 20) — 표지 헤더를 단다. 끝난 뒤 내용은 그대로다.
                extra = (((merge_queue.GATE_RUNNING_HEADER, "1"),)
                         if merge_queue.gate_running(rid) else ())
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 200)
                self._send_plain(200, f"{text.rstrip()}\n[관제소] {short}\n" if short else text, extra)
                return
            elif u.path == "/go":
                # 번호로 바로 가기(이슈 #835) — 번호 해석은 jump.go 한 곳이다.
                code, body, location = jump.go((q.get("q") or [""])[0])
                if location:
                    self._redirect(location)
                    return
            elif u.path == "/search/stream":
                # 기여자 흘려보내기(이슈 #1382 T6, 설계 4.5) — NDJSON 조각을 끝나는 순서대로 낸다. HTTP/1.0 이라
                # 연결 닫힘이 응답 끝이다(`_plugin_stream`). 같은 cid 의 더 새 gen 에 밀려났으면 헤더 전엔 204,
                # 뒤엔 생성기가 쓰기를 멈추고 끝난다. 쓰기 실패·닫힘은 생성기 `finally` 가 표식으로 받는다.
                ev = search.cancel_begin((q.get("cid") or [""])[0], (q.get("gen") or [""])[0])
                if ev is not None and ev.is_set():
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 204)
                    self._send(204, "")
                    return
                body = searchstream.response(
                    (q.get("q") or [""])[0], (q.get("tab") or ["all"])[0], gen=(q.get("gen") or [""])[0],
                    cancel=ev, injected=(q.get("inj") or [""])[0] == "1", cid=(q.get("cid") or [""])[0],
                    inc=(q.get("inc") or [""])[0] == "1", drop=(q.get("x") or [""])[0],
                    opts=searchstream.parse_opts(q), here=(q.get("here") or [""])[0], asked=flow_view.asked_param(q))
                _plugin_stream(self, 200, body, searchstream.CTYPE)
                return
            elif u.path == "/search/hits":
                # 조각 라우트 — 실패도 `#hits` 뿌리 하나로 낸다. 전체 오류 문서를
                # 내면 JS 스왑이 조용히 빈 화면을 만들어 실패가 '없음' 으로 보인다.
                #
                # `jump=1` 은 바로 가기 카드만 담은 빠른 조각이다(이슈 #1381 B24) — 취소 표식
                # 없이 돈다(수 ms 라 끊을 것이 없고, 끊으면 뒤따르는 전체 조각이 그것을 밀어낸다).
                # `cid`·`gen` 이 있으면 같은 cid 의 더 새 gen 이 이 요청을 밀어낸다(④) —
                # 밀려난 요청은 204 로 빈다. 화면은 그 fetch 를 이미 끊었다.
                sq, stab = (q.get("q") or [""])[0], (q.get("tab") or ["all"])[0]
                jump_only = (q.get("jump") or [""])[0] == "1"
                ev = None if jump_only else search.cancel_begin(
                    (q.get("cid") or [""])[0], (q.get("gen") or [""])[0])
                try:
                    code, body = 200, search.run_cancellable(
                        ev, search.render_hits, sq, stab, search.code_opts(q),
                        jump_only=jump_only)
                except search.Cancelled:
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 204)
                    self._send(204, "")
                    return
                except Exception as e:
                    code, body = 200, (f'<div id="hits">'
                                       f'{ui.alert("검색 실패", str(e))}</div>')
            elif u.path == "/search/preview":
                # 검색 창 미리보기 몸통(이슈 #1409 T11, 계획 결정 11, UX 결정 40) — 고른 행이 바뀔 때마다 창이 부른다(앞
                # 요청은 창이 끊는다). 읽기만 하고 색인을 짓지 않는다. 그 사람 몫이 아니라 행 칸이 가리키는 것만 읽는다.
                self._send_bytes(200, searchpreview.render(q).encode(), "text/html; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 200)
                return
            elif u.path == "/search/code":
                # 페이지 꼴 본문 탭 끝 「/code 에서 이어보기」(이슈 #20137) — 손잡이(c·w·g·mode)를 그대로 실은 `/code` 주소로
                # 보낸다. 주소는 옛 조각 꼬리와 같은 함수가 짓는다(경로 칸 → rg glob 규칙이 서버에만 있다).
                loc = search.continue_location((q.get("q") or [""])[0], q)
                if loc:
                    self._redirect(loc)
                    return
                code, body = 404, _page("edge 저장소가 없어 /code 로 이어볼 수 없다", title="검색", active="/search")
            elif u.path == "/search" and search.old_tab_location(
                    (q.get("q") or [""])[0], (q.get("tab") or [""])[0]):
                # 옛 탭 이름은 새 이름으로 보낸다(이슈 #1409 T11, UX 결정 42) — 주소 하나에 뜻 하나. 손잡이(c·w·g·mode)·
                # inc·chrome 은 그대로 싣는다.
                keep = [(k, v) for k, vs in q.items() if k not in ("q", "tab") for v in vs]
                loc = search.old_tab_location((q.get("q") or [""])[0], (q.get("tab") or [""])[0])
                self._redirect(loc + ("&" + urllib.parse.urlencode(keep) if keep else ""))
                return
            elif u.path == "/search":
                # 번호 주소는 주소에 tab 이 없을 때만 곧장 간다(이슈 #835) — 주소창과
                # 팔레트의 길이다. 치는 동안 스크립트가 고쳐 쓰는 주소는 tab=all 을
                # 달고 있어, 거기서 302 하면 새로고침과 뒤로 가기가 검색 화면을 못
                # 남긴다. 화면 안에서는 Enter 뒤에 조각의 data-go 로만 간다.
                # 판정은 jump 한 곳이다.
                sq = (q.get("q") or [""])[0]
                if "tab" not in q and jump.is_explicit(sq):
                    uniq = jump.lookup(sq)[1]
                    if uniq is not None:
                        self._redirect(uniq.href)
                        return
                try:
                    code, body = 200, search.render_page(
                        (q.get("q") or [""])[0], tab=(q.get("tab") or ["all"])[0],
                        opts=search.code_opts(q))
                except Exception as e:
                    code, body = 200, _page(f"검색 실패: {e}", title="검색",
                                            active="/search")
            elif u.path == "/issues" and (q.get("view") or [""])[0] == "chains":
                # 사슬 보기(이슈 #1956 D1·I15) — 골격만 그리고 목록은 조각 `/issues/chains` 가 채운다. 다른 거르기 쿼리
                # (state·tag·kind·project·owner·q — q 의 명시 주소 건너뛰기 포함)는 무시한다: 판정이 거르기를 모른다.
                # 모르는 `view` 값은 이 갈래를 타지 않고 아래 옛 주소 표(`oldissues`)로 간다.
                code, body = 200, chain_view.render_page()
            elif u.path == "/issues" and (q.get("view") or [""])[0] == made_view.VIEW:
                # 만든 순 보기(이슈 #2344 판 2) — 첫 100건을 서버가 그린다. 거르기 글 `q` 의 명시 번호 주소는 아래 갈래와 같이
                # 그 대상으로 간다(거르기 칸 Enter, 판단 31). 캐시·자동 갱신 없음.
                iq = (q.get("q") or [""])[0]
                if jump.is_explicit(iq):
                    uniq = jump.lookup(iq)[1]
                    if uniq is not None:
                        self._redirect(uniq.href)
                        return
                code, body = 200, made_view.render_page(q, token=auth.page_token())
            elif u.path == made_view.ROWS_PATH:
                # 만든 순 조각(이슈 #2344 판 2, r1 점검 문항 3·6) — offset 0 은 몸통 뿌리째(거르기 칸 맞춤·다시 받기), 그 뒤는
                # 덧붙일 덩이. `/issues/` 접두 갈래(숫자 id) 앞에 둔다. 번호 주소 꼴 `q` 도 302 하지 않는다 — 받아 끼우는 자리다.
                code, body = made_view.render_rows(q)
            elif u.path == "/issues":
                # 검색창의 명시 주소는 다른 필터와 무관하게 간다(이슈 #835). 목록 몸통 조각(`frag=rows`, 이슈 #2344)은 가지 않는다 —
                # 거르기 칸이 받아 끼우는 자리에 302 를 따라간 상세 쪽이 끼면 안 된다.
                iq = (q.get("q") or [""])[0]
                if jump.is_explicit(iq) and (q.get("frag") or [""])[0] != "rows":
                    uniq = jump.lookup(iq)[1]
                    if uniq is not None:
                        self._redirect(uniq.href)
                        return
                # 없앤 상태별 목록의 옛 주소(이슈 #20619 작업 7) — 표 하나(`oldissues`, `safe_back` 과 같다)로 새 자리에 한 번 302 한다.
                # 들머리가 뗀 칸·껍데기 표지(`desk`·`stage` 등)까지 싣도록 받은 주소의 질의를 준다. 켜 둔 옛 탭의 몸통 조각(`frag=rows`)도
                # 같다 — 받은 몸통이 옛 목록이 아니면 `web/issuefind.js` 가 갈아 끼우지 않는다.
                moved = oldissues.new_loc(urllib.parse.urlsplit(self.path).query)
                if moved is not None:
                    self._redirect(moved)
                    return
                tv = (q.get("t") or [""])[0]
                if tv and tv not in flow_view.TAB_NAME:
                    # 탭(`flow_view.TABS` — `t=work` 작업, `t=mine` 내가 할 일, 이슈 #20152 판 1)이 아닌 `t`. 옛 기술지원 탭(#20145 판 3
                    # `t=field`)은 걷었다(이슈 #20243 판 3 작업 13) — 그 창 목록 `/field` 로, 그 밖 모르는 `t` 는 `t` 만 뺀 작업 목록 주소로
                    # 보낸다. `t=work` 는 302 하지 않고 그린다 — 단계 칸 면 줄(`flow_view.STAGE_TAB_HREF`)이 그 주소로 탭 기억을 작업으로
                    # 덮는다(맨 `/issues` 로 보내면 기억한 「내가 할 일」로 되돌아간다).
                    if tv == "field":
                        self._redirect(fieldstart.PATH)
                    else:
                        rest = [(k, v) for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True) if k != "t"]
                        self._redirect("/issues" + ("?" + urllib.parse.urlencode(rest) if rest else ""))
                    return
                # 여기 오는 질의는 `oldissues.KNOWN` 뿐이다 — 작업 목록(이슈 #1082, spec 1055 §5.4 태스크 6)이 ssh(agents) 없이 세션 목록
                # 캐시를 빌려 그린다. `q` 는 거르기 글(이슈 #2344), `nx` 는 고정 낱말 토스트(패널 결정 판의 거절 `flow.FLOW_REFUSED_LOC`,
                # 머지 실패 행, 없앤 필터 `oldissues.GONE`), `added` 는 담기 뒤 표식, `asked` 는 「내 요청」 칩(이슈 #20525 판 2), `repo` 는
                # 그 화면만의 잠시 보기(이슈 #20179 판 4 — 질의라 미리 지은 본문을 안 거친다), `t` 는 탭(이슈 #20152 판 1)이다.
                # 목록 다음에 여는 것은 대개 이슈나 대화다 — 그 화면이 쓸 세션 상태를 요청 밖에서 미리 데운다(`_agents_shown`,
                # 이슈 #20027). 이 화면은 기다리지 않는다.
                # 그리기는 미리 짓기와 한 자리다(`render_target`, 이슈 #20060 판 3) — 데우기는 그 앞, 여기 라우트 몫이다.
                # 낡은 받기 걸기(이슈 #20145 판 2 작업 8)도 같은 까닭으로 여기서 건다.
                _agents_warm()
                _kick_stale_fetch()
                try:
                    code, body = self._target_body(u, q)
                except Exception as e:  # noqa: BLE001
                    code, body = 200, _page(f"이슈 목록 조회 실패: {e}", title="이슈",
                                            active="/issues")
            elif u.path == chain_view.FRAG_PATH:
                # 사슬 보기 목록 조각(이슈 #1956 D12) — 캐시·자동 갱신 없음, 부를 때마다 `chain_state.open_chains`. 판정
                # 실패도 200 + 실패 상자(frag.js 는 200 이 아니면 자리를 안 바꾼다). `/issues/` 접두 갈래(숫자 id) 앞에 둔다.
                code, body = 200, chain_view.render_fragment()
            elif u.path == stuck_page.PATH:
                # 막힌 이슈 화면(이슈 #20795) — 쪽은 바로 서고 목록은 아래 조각이 채운다. 셋 다 `/issues/` 접두 갈래(숫자 id) 앞에 둔다.
                _agents_warm()
                code, body = 200, stuck_page.render_page()
            elif u.path == stuck_page.LIST_PATH:
                # 이슈마다 진단을 읽어 몇 초가 걸린다. 못 읽어도 200 에 까닭 상자다(frag.js 는 200 이 아니면 자리를 안 바꾼다)
                _agents_warm()
                code, body = 200, stuck_page.render_list(auth.page_token())
            elif u.path == stuck_page.JSON_PATH:
                _agents_warm()
                code, got = stuck_page.json_reply()
                self._send_json(code, json.dumps(got, ensure_ascii=False))
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path == "/issues/flow":
                # 작업 흐름 목록 조각(이슈 #1082 태스크 8) — web/flow.js 가 30초마다, 거르기 칸이 치는 대로(`q`, 이슈 #2344)
                # 받아 간다. `/issues/` 접두 갈래(숫자 id) 앞에 둔다. 실패는 조각 모양 경고 하나(flow.js 는 목록 뿌리가
                # 아니면 안 바꾼다). 목록에 머물다 이슈를 열어도 기다리지 않게 여기서도 데운다(이슈 #20027).
                # 30초마다 오니 낡은 받기도 여기서 건다(이슈 #20145 판 2 작업 8 — 옛 「지금」 몫).
                _agents_warm()
                _kick_stale_fetch()
                with onelook.look():            # 먼저 낸 옛 목록을 고치는 길이다 — 짓기 프로세스를 안 거치니 여기서도 한 번만 읽는다(이슈 #20853)
                    code, body = 200, flow_view.render_list_fragment(auth.page_token(), q=(q.get("q") or [""])[0], t=flow_view.tab_param(q),
                                                                     asked=flow_view.asked_param(q), pc=flow_view.pc_param(q))
            elif (u.path.startswith("/issues/") and "/report/" in u.path
                  and parse_report_asset_path(u.path)[0] is not None):
                # 리포트에 딸린 시안 묶음(이슈 #1216) — 헤더는 REPORT_ASSET_HEADERS 가 SOT.
                # 첨부(`/file/`) 갈래 **앞에** 둔다: 묶음 안 경로에 `file/` 가 끼면 거기 먼저 걸린다.
                aiid, arid, arel = parse_report_asset_path(u.path)
                conn = tracker.connect()
                try:
                    got = issue_report.read_asset(conn, aiid, arid, arel)
                finally:
                    conn.close()
                if got is None:
                    code, body = 404, _page("없는 시안 — 리포트에 함께 올린 묶음에 그 파일이 없다",
                                            active="/issues")
                else:
                    # 대역은 상자의 틀 안 문서에 들어가야 스크립트가 만난다 — 먼저 끼우고(이슈 #20827) 띠를 두른다(이슈 #20731)
                    data = showroute.with_store(got[0]) if got[1].startswith("text/html") else got[0]
                    data, ctype, more = boxreport.asset(aiid, arid, data, got[1])
                    self._send_bytes(200, data, ctype, REPORT_ASSET_HEADERS + more)
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), 200)
                    return
            elif (u.path.startswith("/issues/") and "/file/" in u.path
                  and u.path.endswith("/img")):
                # 대화 썸네일(이슈 #769 spec 7.1) — 앞 바이트가 JPEG·PNG·GIF·WebP 인
                # 첨부만 그 형식으로 인라인. 그 밖(옛 HEIC 원본·HTML·SVG)은 404 다.
                # 문서로 해석될 응답을 한 번도 내지 않는 이 조건 하나가 「내려받기
                # 전용」 원칙(issue_file 머리말)의 유일한 예외다.
                fiid, fid = file_img_ids(u.path)
                data = None
                if fiid is not None:
                    conn = tracker.connect()
                    try:
                        fiid = tracker.talk_file_home(conn, fiid, fid)    # 올리기 전 번호의 파일(이슈 #20705)
                        data = issue_file_view.body(conn, fiid, fid, timeout=issue_file_view.IMG_WAIT)
                    finally:
                        conn.close()
                if not self._send_image(data):
                    code, body = 404, _page("없는 이미지 — 지워졌거나 이미지가 아니다",
                                            active="/issues")
                else:
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), 200)
                    return
            elif (sessionchat_voice_ids(u.path) or (0, None))[1] is not None:
                # 음성 메시지 소리(이슈 #20346) — 그 이슈의 음성 행일 때만, 구간 요청을 받는다. 아무것도 쓰지 않는다.
                conn = tracker.connect()
                try:
                    path = chatstt.sound(conn, *sessionchat_voice_ids(u.path))
                finally:
                    conn.close()
                try:
                    size = os.path.getsize(path) if path else 0
                except OSError:            # 찾은 뒤 지워졌다
                    size = 0
                if not size:
                    code, body = 404, _page("없는 소리 — 지웠거나 음성 메시지가 아니다", active="/issues")
                else:
                    code = self._send_media_file(path, size, "audio/webm", headers=VOICE_FILE_HEADERS)
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                    return
            elif (u.path.startswith("/issues/") and "/file/" in u.path
                  and u.path.endswith("/media")):
                # 첨부 음성·영상(이슈 #2245 판 3) — 앞 바이트가 음성·영상인 첨부만 인라인, 구간 요청(아이폰 Safari 는
                # 206 을 못 받으면 재생하지 않는다)을 받는다. 경계는 `/img` 과 같다(그 이슈 소속 첨부 행, `file_media`).
                # 파일을 통째로 읽지 않는다(`_send_media_file`). 아무것도 쓰지 않는다.
                fiid, fid = file_media_ids(u.path)
                got = None
                if fiid is not None:
                    conn = tracker.connect()
                    try:
                        got = file_media(conn, tracker.talk_file_home(conn, fiid, fid), fid)
                    finally:
                        conn.close()
                if got is None:
                    code, body = 404, _page("없는 음성·영상 — 지워졌거나 음성·영상이 아니다",
                                            active="/issues")
                else:
                    code = self._send_media_file(*got, headers=MEDIA_FILE_HEADERS)
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
            elif u.path.startswith("/issues/") and "/file/" in u.path:
                # 첨부 내려받기(이슈 #70 4항). **인라인 렌더 금지** — 업로드
                # 파일은 임의 바이트라, Content-Type 을 믿고 렌더하면 리포트
                # CSP 가 막은 표면(임의 HTML → 토큰 탈취)이 다시 열린다.
                # 헤더는 issue_file_view.download_headers 가 SOT(octet-stream +
                # nosniff + attachment).
                # `/small` 은 세션이 읽을 줄인 사본이고 못 줄이면 원본이다(이슈 #20568 판 3). 헤더는 같다.
                fiid, fid, fsub = parse_file_path(u.path)
                small = fsub == "small"
                if not small:
                    fiid, fid = file_view_ids(u.path)
                data, frow, moved_to = None, None, None
                if fiid is not None:
                    conn = tracker.connect()
                    try:
                        fiid = tracker.talk_file_home(conn, fiid, fid)
                        frow = tracker.get_file(conn, fiid, fid)
                        data = (issue_file_view.small_body if small else issue_file_view.body)(conn, fiid, fid)
                        if frow is None:
                            # 서버 번호로 바꿔 단 임시 첨부의 옛 번호(이슈 #2294 판 C 3.5) — 대응표가 새 번호로 넘긴다.
                            import migrate
                            moved_to = migrate.mapped_file(conn, fiid, fid)
                    finally:
                        conn.close()
                if moved_to is not None:
                    # 주소는 만들어 낸다(받은 경로를 되울리지 않는다).
                    self._redirect(f"/issues/{int(fiid)}/file/{int(moved_to)}{'/small' if small else ''}")
                    return
                if data is None or frow is None:
                    code, body = 404, _page(
                        "없는 첨부 — 지워졌거나 본문 파일이 사라졌다",
                        active="/issues")
                else:
                    self._send_bytes(
                        200, data,
                        headers=issue_file_view.download_headers(frow, fid))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), 200)
                    return
            elif (u.path.startswith("/issues/") and "/report/" in u.path
                  and u.path.endswith("/thumb")):
                # 리포트 대표 그림(이슈 #2245 판 3, 판단 17) — 첫 `gal-th`, 없으면 첫 `pv-shot` 의 data URI 그림
                # (`talkmedia.report_shot`, 콘솔 메모리 메모). 그 이슈 소속 리포트 행이 있을 때만(`issue_report.read` 와 같은
                # 경계). 그림 없음·그림 아닌 형식은 404. 아무것도 쓰지 않는다.
                riid, rid = report_thumb_ids(u.path)
                shot = None
                if riid is not None:
                    conn = tracker.connect()
                    try:
                        mine = tracker.get_report(conn, riid, rid) is not None
                    finally:
                        conn.close()
                    shot = talkmedia.report_shot(issue_report.path_for(riid, rid)) if mine else None
                if not self._send_image(shot[0] if shot else None):
                    code, body = 404, _page("없는 대표 그림 — 리포트에 캡처가 없다", active="/issues")
                else:
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), 200)
                    return
            elif u.path.startswith("/issues/") and "/report/" in u.path:
                # 보관된 리포트 본문 그대로. 내가 만든 HTML 이지만 콘솔과 같은
                # 오리진에 뜨므로 CSP 로 스크립트·외부 요청을 통째로 막는다 —
                # 리포트에 스크립트가 있으면 그 스크립트가 콘솔 페이지의 토큰을
                # 긁어 hard op 를 부를 수 있다. diff-report 산출물은 인라인 CSS
                # 뿐이라(실측 script 0) 막아도 그대로 보인다. 헤더·경로 판정은
                # REPORT_VIEW_HEADERS·report_view_ids 가 SOT(테스트가 잰다).
                riid, rid = report_view_ids(u.path)
                data = None
                want_dl = (q.get("dl") or [""])[0] == "1"
                # 열람 응답마다 새 nonce(이슈 #1132) — 열람 창의 화면 마킹 스크립트만 돈다.
                # 내려받기는 저장본 그대로라 nonce 도 마킹도 없다.
                nonce = None if want_dl else secrets.token_urlsafe(16)
                moved_to = None
                if riid is not None:
                    conn = tracker.connect()
                    try:
                        data = issue_report_view.body(conn, riid, rid)
                        if data is None:
                            # 옮긴 리포트의 옛 번호(이슈 #1165 A9) — 대응표가 새 번호로 넘긴다. 대응표가 없는 콘솔은 None.
                            import migrate
                            moved_to = migrate.mapped_report(conn, riid, rid)
                        # 열람에만 복귀 바를 얹는다(이슈 #240 E3-5) — 내려받는
                        # 파일은 저장본 그대로여야 화면과 파일이 어긋나지 않는다.
                        if data is not None and not want_dl:
                            data = issue_report_view.with_view_bar(conn, riid, rid,
                                                              data, nonce)
                    finally:
                        conn.close()
                if moved_to is not None:
                    # 주소는 만들어 낸다(받은 쿼리를 되울리지 않는다) — 내려받기 표시만 잇는다.
                    self._redirect(f"/issues/{int(riid)}/report/{int(moved_to)}" + ("?dl=1" if want_dl else ""))
                    return
                if data is None:
                    # 행은 있는데 파일이 없는 경우도 여기로 온다(저장 도중 죽은
                    # 프로세스 등) — 그 사실을 문구에 남겨야 손으로 지울 근거가 된다.
                    code, body = 404, _page(
                        "없는 리포트 — 지워졌거나 본문 파일이 사라졌다",
                        active="/issues")
                else:
                    # 다운로드는 같은 URL 의 `?dl=1` 이다 — 파일을 따로 두지
                    # 않으므로 화면에서 본 것과 받은 것이 어긋날 수 없다.
                    # 헤더 조립은 **응답 시작 전**에 끝낸다: 여기서 예외가 나면
                    # do_GET 의 except 가 이미 시작된 응답 위에 500 을 덧쓴다.
                    dl_headers = report_download_headers(riid, rid, want_dl)
                    view_headers = (REPORT_VIEW_HEADERS if nonce is None
                                    else issue_report_view.report_view_headers(nonce))
                    # 그 이슈의 어느 리포트든 사람이 열었으면 그 이슈를 본 것이다(이슈 #1327 B4)
                    self._record_view(riid)
                    self._send_bytes(200, data, "text/html; charset=utf-8",
                                     view_headers + dl_headers)
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), 200)
                    return
            elif u.path.startswith("/issues/"):
                iid, action = parse_issue_path(u.path)
                if iid is not None and action == "split":
                    # 분할 실행 확인 화면(이슈 #115 §5) — GET 은 재파싱
                    # 미리보기만 낸다(본문 무변경, 실행은 confirm POST).
                    try:
                        code, body = issues.render_split_confirm(
                            auth.page_token(), iid)
                    except Exception as e:  # noqa: BLE001
                        code, body = 200, _page(f"이슈 조회 실패: {e}",
                                                title="이슈", active="/issues")
                elif iid is not None and action == "summary":
                    # 요약설명 상태(이슈 #552) — 카드의 폴러가 5초마다 친다.
                    # JSON 만 낸다(화면은 상세 ⋯ 안 `#summary` 가 그린다).
                    if (q.get("format") or [""])[0] == "json":
                        code, text = issue_summary.handle_status(iid)
                        _log("GET", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), code)
                        self._send_json(code, text)
                        return
                    code, body = 404, _page("없는 경로", active="/issues")
                elif iid is not None and action == "panel":
                    # 작업 흐름 상세 패널 조각(이슈 #1082 태스크 7) — 1180px 이상에서 web/flow.js 가 목록 오른쪽에
                    # 끼운다. 읽기만 한다. 없는 이슈는 404 에 같은 뿌리의 경고 상자. 작성칸의 세션 대화와
                    # 기본 탭(이슈 #1181)이 살아 있는 목록을 본다. 캐시(TTL 8초)는 30초 갱신보다 짧아 그대로
                    # 부르면 갱신마다 ssh 를 친다 — 그래서 PANEL_AGENTS_AGE 안의 캐시를 먼저 쓰고, 비었을 때만 묻는다.
                    agents, _age = peek_agents(PANEL_AGENTS_AGE)
                    if agents is None:
                        agents, _agents_err = _agents_or_none()
                    # own=1: 자식 행(`data-panel-iid`)이 연 판 — 접힌 사슬 대표가 아니라 그 이슈 자신(이슈 #20284)
                    own = urllib.parse.parse_qs(u.query).get("own") == ["1"]
                    code, html = flow_view.render_panel(auth.page_token(), iid,
                                                        agents=agents, own=own)
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == repo_panel.ACTION:
                    # 정리 칸 고르는 판 조각(이슈 #20179 판 5 작업 3) — web/repopanel.js 가 행을 누를 때·다음 이슈로 넘어갈 때 받는다.
                    # 읽기만 한다(열람으로 세지 않는다). 없는 이슈는 404 에 같은 뿌리의 한 줄. 캐시 없음 — 잠금·사람 설정이 그때그때다.
                    code, html = repo_panel.render_fragment(auth.page_token(), iid)
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == made_view.PEEK_PATH:
                    # 만든 순 가벼운 판 조각(이슈 #2344 판 2, 판단 18·42, r1 점검 문항 8) — web/made.js 가 오른쪽 판(1180px
                    # 이상)과 상세 시트(그 아래)에 같은 조각을 싣는다. 읽기만 한다(열람으로 세지 않는다). 없는 이슈는 404 에
                    # 같은 뿌리의 한 줄. 캐시 없음.
                    code, html = made_view.render_peek(iid)
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == next_view.LINE_ACTION:
                    # 상세 머리 한 줄 조각(이슈 #1327 B12) — 세션 상태를 모르던 줄과 「봤음」 뒤 다시 그리기. 읽기만
                    # 한다 — 조각 요청은 열람으로 세지 않는다(B4).
                    # 닿지 않는 자원(이슈 #1487 결정 28)은 이 조각이 늦게 잰다 — `fresh=1`(「다시 재기」)이면 120초 캐시를
                    # 건너뛴다.
                    seen_q = q.get("seen")
                    code, html = next_view.render_line_fragment(
                        auth.page_token(), iid, seen=(seen_q[0] if seen_q else "") if seen_q is not None else None,
                        fresh=(q.get("fresh") or [""])[0] == "1",
                        look=(q.get("look") or [""])[0])
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == "watch":
                    # 이 일 지켜보기의 켜짐 줄(이슈 #20791) — 켜 둔 이슈 화면이 되풀이해 묻는다. 읽기만 하고 열람으로 세지 않는다.
                    code, body = livewatch_view.fragment(iid)
                    self._send_bytes(code, body.encode(), "application/json; charset=utf-8", (("Cache-Control", "no-store"),))
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == next_view.DIAG_ACTION:
                    # 진단 조각(이슈 #20018 판 3) — 이슈 목록의 시트와 판이 열릴 때 받는다. 읽기만 하고 열람으로 세지
                    # 않는다. `measure=1` 이면 본문 자원을 지금 잰다(조각이 스스로 이어 받는 둘째 요청).
                    code, html = next_view.render_diag_fragment(auth.page_token(), iid,
                                                                measure=(q.get("measure") or [""])[0] == "1",
                                                                on=(q.get("on") or [""])[0])
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == next_view.RESV_ACTION:
                    # 예약 창(이슈 #20018 판 4) — 링크를 새 탭으로 열거나 스크립트가 없으면 화면 한 장, `frag=1` 이면 web/resv.js 가 창에
                    # 싣는 조각. 읽기만 한다.
                    code, html = resv_view.render(auth.page_token(), iid, (q.get("do") or [""])[0], (q.get("back") or [""])[0],
                                                  frag=(q.get("frag") or [""])[0] == "1")
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == recheck_view.ACTION:
                    # 다시 챙길 날 창(이슈 #20147) — 예약 창과 같은 꼴. 새 탭이면 화면 한 장, `frag=1` 이면 web/resv.js 가 창에 싣는 조각.
                    code, html = recheck_view.render(auth.page_token(), iid, (q.get("back") or [""])[0],
                                                     frag=(q.get("frag") or [""])[0] == "1")
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == next_view.CHAINACT_ACTION:
                    # 계보 카드 띄우기 자리 조각(이슈 #1964 판단 3) — 경고를 지금 재고 한 번 누름 폼을 그린다. 읽기만 한다 —
                    # 띄우기는 그 폼을 사람이 눌렀을 때 `POST /issues/N/session` 이 한다. 조각 요청은 열람으로 세지 않는다.
                    code, html = next_view.render_chainact_fragment(auth.page_token(), iid)
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == askcard.FRAG_ACTION:
                    # 팀원 요청 카드 조각(이슈 #20494 판 2 Task 6) — 팀 서버의 요청을 짧게 읽어 그린다(못 닿으면 사본으로, 단추를 끈다).
                    # 읽기만 한다 — 공 넘기기는 카드 폼의 `POST /issues/<id>/ask-turn` 이 한다. 요청이 아니면 빈 글(frag.js 가 자리를 걷는다).
                    code, html = askcard.render(auth.page_token(), iid, back=(q.get("back") or [""])[0])
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == issues.PROMOTE_CARD_ACTION:
                    # 「팀으로 올리기」 카드 조각(이슈 #2294 판 5 결함 7) — 리포트 본문·개인 값 규칙·이슈 전체 훑기를 치르는
                    # 미리 보기를 상세 첫 그림에서 떼어 여기서만 셈한다. 읽기만 한다 — 올리기는 카드 폼의 POST 가 한다.
                    code, html = issues.render_promote_card(auth.page_token(), iid, (q.get("back") or [""])[0])
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == "handoff":
                    # HANDOFF.md 읽기 화면(이슈 #1964 판단 20) — 경로는 `chain_state.find_handoff` 값뿐, 요청에서 받지 않는다.
                    try:
                        code, body = issues.render_handoff(iid)
                    except Exception as e:  # noqa: BLE001
                        code, body = 200, _page(f"HANDOFF.md 를 읽지 못했다: {e}", title="HANDOFF.md",
                                                active="/issues")
                elif iid is not None and action == "talk":
                    # 대화 면 페이지(이슈 #2245 설계 6.1) — 몸은 `_talk_page`(조수 대화 `/secretary/<번호>` 와 같이 쓴다).
                    # 이슈 없이 연 대화(이슈 #20544)의 주소는 `/talk/<번호>` 다. 그 화면이 iframe 에 실은 문서(`wdiw=1`)는 여기서 그린다.
                    moved = self._moved_chat(iid)
                    if moved:
                        self._redirect(f"/issues/{moved}/talk" + (f"?{u.query}" if u.query else ""))
                        return
                    if not ui.iwin_on() and self._is_plain_chat(iid):
                        self._redirect(f"{plainpage.PATH}/{iid}" + (f"?{u.query}" if u.query else ""))
                        return
                    code, body = self._talk_page(iid, q)
                elif iid is not None and action == "talk/flow":
                    # 대화 면 흐름 조각(이슈 #2245 설계 6.1·6.6) — **아무것도 쓰지 않는다**(`commits.discover` 도 안 부른다).
                    # 세션 대화 조각과 같은 세 갈래(`_wait_reply`)이고 자리(`_WAIT_SLOTS`)도 함께 쓴다. `memo` 는 요청 하나가
                    # 쥐는 이슈 한 벌 — 기록 자리 풀이·이력 SQL(`data_version` 문턱)을 0.2초 회차 사이에 다시 쓴다.
                    memo = {}
                    args = {k: (q.get(k) or [""])[0] for k in ("sid", "from", "before", "session")}
                    token = auth.page_token()

                    def talk_stamp(conn, *, agents, registry):
                        return talkview.flow_stamp(conn, iid, sid=args["sid"], frm=args["from"], before=args["before"],
                                                   session=args["session"], registry=registry, agents=agents, memo=memo,
                                                   compact=ui.secwin_on())

                    def talk_look(conn, *, agents, registry):
                        return _talk_look(conn, iid, args["sid"], agents=agents, registry=registry, memo=memo)

                    def talk_draw(conn, *, agents, agents_err, registry, reg_err, stamp_in, can_wait):
                        del agents_err
                        return talkview.render_flow(conn, iid, sid=args["sid"], frm=args["from"], before=args["before"],
                                                    session=args["session"], token=token, agents=agents, registry=registry,
                                                    reg_err=reg_err, stamp_in=stamp_in, can_wait=can_wait,
                                                    memo=memo)
                    # 쓰던 글(이슈 #20783) — 본 판(`dv`)과 달라지면 기다림을 끝내고, 지금 판은 머리로만 말한다(조각은 안 흔들린다)
                    synced, dv = talkdraft.on(), talkdraft.num((q.get("dv") or [""])[0])
                    code, html = _wait_reply(q, stamp=talk_stamp, draw=talk_draw, look=talk_look,
                                             stop=(lambda: talkdraft.rev_of(iid) != dv) if synced and dv is not None else None)
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),
                                      *((("X-Draft", str(talkdraft.rev_of(iid))),) if synced and code in (200, 304) else ())))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == "talk/mine":
                    # 대화 면 내 글 목록(이슈 #20071 결정 16, 12절 3~6) — 기다리지 않고 **아무것도 쓰지 않는다**. `?v=` 가 지금 판
                    # 표시와 같으면 304(몸 없음). `?answer=<mid>` 면 목록 대신 그 글의 답 전문 하나다(이슈 #20883, 없으면 404).
                    # 세션 목록은 `talk/state` 와 같이 패널 지평 캐시를 먼저 쓴다(회차 sid 풀이 몫).
                    agents, _age = peek_agents(PANEL_AGENTS_AGE)
                    if agents is None:
                        agents, _agents_err = _agents_or_none()
                    reg, _reg_err = _registry_shown()
                    conn = tracker.connect()
                    try:
                        if "answer" in q:
                            code, body = talkmine.answer(conn, iid, q["answer"][0], agents=agents, registry=reg)
                        else:
                            code, body = talkmine.render(conn, iid, v_in=(q.get("v") or [""])[0], agents=agents, registry=reg)
                    finally:
                        conn.close()
                    self._send_bytes(code, body.encode(), "application/json; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == "talk/find":
                    # 이 대화에서 찾기(이슈 #20301, 설계 4.1) — 모든 회차 전사·내 글·이력 줄을 그 자리에서 훑어 JSON 한 번. 기다리지 않고
                    # **아무것도 쓰지 않는다**. 세션 목록은 `talk/mine` 과 같이 패널 지평 캐시를 먼저 쓴다(회차 sid 풀이 몫)
                    agents, _age = peek_agents(PANEL_AGENTS_AGE)
                    if agents is None:
                        agents, _agents_err = _agents_or_none()
                    reg, _reg_err = _registry_shown()
                    conn = tracker.connect()
                    try:
                        code, body = talkfind.render(conn, iid, (q.get("q") or [""])[0], (q.get("scope") or [""])[0],
                                                     agents=agents, registry=reg)
                    finally:
                        conn.close()
                    self._send_bytes(code, body.encode(), "application/json; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == "talk/slash":
                    # 「/」 목록(이슈 #20099) — 기술지원 빠른 명령 + 받는 세션(`?sid=`)이 부를 수 있는 스킬·명령. 기다리지 않고
                    # **아무것도 쓰지 않는다**. 디스크 훑기는 `slashcmds` 캐시가 30초에 한 번 서명만 잰다
                    reg, _reg_err = _registry_shown()
                    conn = tracker.connect()
                    try:
                        code, body = talkview.render_slash(conn, iid, sid=(q.get("sid") or [""])[0], registry=reg)
                    finally:
                        conn.close()
                    self._send_bytes(code, body.encode(), "application/json; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action in ("relay-now/preview", "relay-now/brief"):
                    # 새 세션으로 넘어가기(이슈 #20300) — 확인 칸 재료(인계문·칸 표·모델 라벨)와 이음매의 인계문 전문. 읽기만 한다.
                    conn = tracker.connect()
                    try:
                        if action == "relay-now/preview":
                            code, obj = forcerelay.preview(conn, iid, registry=_relay_registry)
                        else:
                            code, obj = forcerelay.brief_of(conn, iid, (q.get("sid8") or [""])[0])
                    finally:
                        conn.close()
                    self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                                     (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == "talk/state":
                    # 정보 면 대화 탭 상태 한 칸(설계 6.6) — 30초마다 받는다. 기다리지 않고 아무것도 쓰지 않는다. 목록은
                    # 패널과 같은 지평(`PANEL_AGENTS_AGE`)의 캐시를 먼저 쓴다.
                    agents, _age = peek_agents(PANEL_AGENTS_AGE)
                    if agents is None:
                        agents, _agents_err = _agents_or_none()
                    reg, _reg_err = _registry_shown()
                    conn = tracker.connect()
                    try:
                        code, html = (200, talkview.tab_state(conn, iid, registry=reg, agents=agents)) \
                            if tracker.get(conn, iid) else (404, "")
                    finally:
                        conn.close()
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == "talk/deccard":
                    # 대화 화면 결정 카드 조각(이슈 #2403 판단 42) — 페이지 GET 이 바닥 칸에 그린 카드와 같은 마크업. 카드를 펼 때
                    # 다시 받아 다른 곳에서 답한 결정을 걸러 낸다. 읽기만 한다(열람으로 세지 않는다). 세션 목록은 `talk/state` 와
                    # 같이 패널 지평 캐시를 먼저 쓴다. 열린 결정이 없으면 200 빈 본문, 없는 이슈는 404.
                    agents, _age = peek_agents(PANEL_AGENTS_AGE)
                    if agents is None:
                        agents, _agents_err = _agents_or_none()
                    code, html = talkview.render_deccard(auth.page_token(), iid, agents=agents)
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == "talk/tool":
                    # 도구 호출 하나의 결과 전문(설계 6.5 [다 보기]) — 「전부 펼침」의 200줄 뒤를 그 자리에서 받는다. 기다리지 않고
                    # 아무것도 쓰지 않는다. 세션 목록은 `talk/state` 와 같이 패널 지평 캐시를 먼저 쓴다(사전 점검 P11).
                    agents, _age = peek_agents(PANEL_AGENTS_AGE)
                    if agents is None:
                        agents, _agents_err = _agents_or_none()
                    reg, _reg_err = _registry_shown()
                    conn = tracker.connect()
                    try:
                        code, html = talkview.render_tool(conn, iid, sid=(q.get("sid") or [""])[0],
                                                          tid=(q.get("tid") or [""])[0], agents=agents, registry=reg)
                    finally:
                        conn.close()
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == "talk/task":
                    # 백그라운드 작업 하나의 명령과 출력 끝부분(이슈 #20124 설계 4절) — `?sid=&id=&v=`. 열린 상세가 2초마다 묻고 안
                    # 바뀌었으면 304 다. 세션 경계와 목록 캐시는 `talk/tool` 과 같고, 기다리지 않고 아무것도 쓰지 않는다.
                    agents, _age = peek_agents(PANEL_AGENTS_AGE)
                    if agents is None:
                        agents, _agents_err = _agents_or_none()
                    reg, _reg_err = _registry_shown()
                    conn = tracker.connect()
                    try:
                        code, body = talkview.render_task(conn, iid, sid=(q.get("sid") or [""])[0], tid=(q.get("id") or [""])[0],
                                                          v=(q.get("v") or [""])[0], agents=agents, registry=reg)
                    finally:
                        conn.close()
                    self._send_bytes(code, body.encode(), "application/json; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == "talk/img":
                    # 도구 호출 결과에 든 그림 한 장(이슈 #2245 판 3, 설계 6.9) — `?sid=&tid=&n=`. 세션 경계는 `talk/tool` 과
                    # 같고(이 이슈 흐름의 세션만), 기록 jsonl 안 base64 만 푼다. 기다리지 않고 아무것도 쓰지 않는다.
                    agents, _age = peek_agents(PANEL_AGENTS_AGE)
                    if agents is None:
                        agents, _agents_err = _agents_or_none()
                    reg, _reg_err = _registry_shown()
                    n_arg = (q.get("n") or [""])[0]
                    conn = tracker.connect()
                    try:
                        code, data, _ctype = talkview.img_for(
                            conn, iid, sid=(q.get("sid") or [""])[0], tid=(q.get("tid") or [""])[0],
                            n=int(n_arg) if re.fullmatch(r"[0-9]{1,4}", n_arg) else -1, agents=agents, registry=reg)
                    finally:
                        conn.close()
                    if code == 200 and self._send_image(data):
                        _log("GET", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 200)
                        return
                    code, body = 404, _page("없는 그림 — 이 이슈 세션의 기록에 그 그림이 없다", active="/issues")
                elif iid is not None and action == "sessionchat":
                    # 세션 대화 조각(이슈 #807 spec 7.4) — 패널의 sessionchat.js 가
                    # 받아 간다. **아무것도 쓰지 않는다**(GET 부작용 금지, #760). 같은
                    # stamp 면 304(본문 없음). 목록 조회 실패 사유도 넘긴다 — 버리면 못
                    # 물어본 것이 「멈췄다」로 그려진다(#746 I4, 최종 리뷰 I-4). 기다림(`wait=1`)의 세 갈래는 `_wait_reply`.
                    sid = (q.get("sid") or [""])[0]
                    token = auth.page_token()
                    memo = {}

                    def chat_stamp(conn, *, agents, registry):
                        return sessionchat.issue_stamp(conn, iid, sid, registry=registry, agents=agents)

                    def chat_look(conn, *, agents, registry):
                        return sessionchat.issue_glance(conn, iid, sid, registry=registry, agents=agents, memo=memo)

                    def chat_draw(conn, *, agents, agents_err, registry, reg_err, stamp_in, can_wait):
                        return sessionchat.render_fragment(conn, iid, sid, token=token, agents=agents,
                                                           agents_err=agents_err, stamp_in=stamp_in, registry=registry,
                                                           reg_err=reg_err, can_wait=can_wait)
                    # sid 꼴은 자리·glob·경로 메모를 쓰기 전에 거른다
                    code, html = _wait_reply(q, stamp=chat_stamp, draw=chat_draw, look=chat_look,
                                             valid=bool(peersock.SID_RE.match(sid)))
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == issuesec.ACTION:
                    # 결정 카드의 「볼 것」을 카드 안에서 펼쳐 읽는 조각(이슈 #20839) — 읽기만 한다. 없는 절은 없어졌다는 한 줄을 200 으로 낸다
                    code, html = issues.section_reply(iid, (q.get("at") or [""])[0])
                    self._send_bytes(code, html.encode(), "text/html; charset=utf-8", (("Cache-Control", "no-store"),))
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                elif iid is not None and action == "around":
                    # 이슈 둘레 화면(이슈 #20806) — 읽기만 한다. 쪽에 첫 둘레의 제목이 실려, 표로 온 요청에는 아래 JSON 처럼 글 없는 404 다
                    if config.request_ticket():
                        self._send_bytes(404, b"", "text/plain; charset=utf-8", _NOSNIFF)
                        return
                    code, got = around_page.page_reply(iid)
                    if code == 302:
                        self._redirect(f"/issues/{got}/around" + (f"?{u.query}" if u.query else ""))     # 접두는 `send_header` 가 붙인다
                        return
                    body = got if code == 200 else _page("없는 이슈", title="이슈", active="/issues")
                elif iid is not None and action == "around.json":
                    # 둘레 하나와 찾기 — 점을 누를 때마다(미리 받기까지) 묻는다. 그래서 감사 줄을 남기지 않는다(`skyline_page.DATA_PATH` 와 같다)
                    _REQ.logged = True
                    if config.request_ticket():
                        self._send_bytes(404, b"", "text/plain; charset=utf-8", _NOSNIFF)
                        return
                    find = urllib.parse.parse_qs(u.query, keep_blank_values=True).get("find")     # 빈 글도 찾기다
                    code, got = around_page.json_reply(iid, None if find is None else find[0])
                    self._send_bytes(code, json.dumps(got, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                                     (("Cache-Control", "no-store"),))
                    return
                elif iid is None or action:
                    code, body = 404, _page("없는 경로", active="/issues")
                else:
                    # relay 조회와 같은 판단(_track_summary) — 세션 상태 조회
                    # 실패가 상세 화면 전체를 막지 않는다. 실패하면 agents=None
                    # 이 되어 render_issue_detail 이 뱃지만 생략한다(화면은
                    # 그대로 뜬다).
                    #
                    # 위 두 화면과 같은 얼굴로 접는다 — 상세만 500 이면 같은
                    # 장애에 화면마다 다른 결과가 나온다.
                    # 그리기(질의 값 풀이 포함)는 미리 짓기와 한 자리다(`render_target`·`_draw_target`, 이슈 #20060 판 3).
                    # 세션 목록 재기(`_agents_shown` — 비었으면 기다린다)와 열람 기록은 여기 라우트 몫이다.
                    agents, agents_error = _agents_shown()
                    try:
                        code, body = self._target_body(u, q, agents=(agents, agents_error))
                    except Exception as e:
                        code, body = 200, _page(f"이슈 조회 실패: {e}",
                                                title="이슈", active="/issues")
                    else:
                        # 열람 기록(이슈 #1327 B4·B5) — 머리 한 줄을 계산하고 응답을 만든 **뒤에** 적는다
                        if code == 200:
                            self._record_view(iid)
            elif u.path == "/live" or u.path.startswith("/live/"):
                # 라이브 관전(2026-09-07). 검증·렌더는 livediff 가 전부 —
                # 여기서는 응답 종류만 가른다(/code 와 같은 꼴).
                # 세션 배지는 **못 물어본 것과 없는 것을 갈라야** 하므로
                # `_agents_or_none` 의 (행, 사유) 계약을 그대로 넘긴다.
                lv_agents, lv_err = _agents_or_none()
                r = livediff.handle(u.path, q, agents=lv_agents,
                                    agents_error=lv_err, closed=_closed_bg_ids(lv_agents))
                if r.ctype is not None:
                    data = r.body if isinstance(r.body, bytes) else r.body.encode()
                    self._send_bytes(
                        r.code, data, r.ctype,
                        (("X-Content-Type-Options", "nosniff"),)
                        + tuple(r.headers))
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), r.code)
                    return
                code, body = r.code, r.body
            elif u.path == "/palette/items":
                # Ctrl+K 팔레트 데이터(이슈 #780 spec 3c) — 토큰 없는 화면 쪽 GET JSON.
                # 헤더 꼴은 바로 아래 /code-inbox 와 같다.
                code, text = palette.response(term=not self._term_stranger())
                self._send_bytes(code, text.encode(),
                                 "application/json; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"),
                                  ("Cache-Control", "no-store")))
                _log("GET", self.path,
                     bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path == "/search/layer0":
                # 검색 창의 0층 자료(이슈 #1409 T9, 계획 결정 9) — 그 사람 몫이라 캐시 금지. 창이 페이지 로드 뒤
                # 한가할 때 한 번 받는다.
                code, text = palette.layer0_response(auth.acting_user(), term=not self._term_stranger())
                self._send_bytes(code, text.encode(),
                                 "application/json; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"),
                                  ("Cache-Control", "no-store")))
                _log("GET", self.path,
                     bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path == "/search/pcs":
                # 검색 창을 열 때마다 다시 받는 붙을 PC 와 최근 연 것(이슈 #20898) — PC 에 붙기가 꺼져 있으면 화면이 부르지 않는다.
                code, text = palette.pcs_response(auth.acting_user(), term=not self._term_stranger())
                self._send_bytes(code, text.encode(),
                                 "application/json; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"),
                                  ("Cache-Control", "no-store")))
                _log("GET", self.path,
                     bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path in ("/code-inbox/targets", "/code-inbox/status"):
                # 코드 코멘트 받는 쪽 목록·전달 상태(이슈 #746). 쓰기(POST)는
                # codeinbox 계약대로 여기가 아니라 /code-inbox/send 뿐이다.
                code, obj = (code_inbox_targets(q) if u.path.endswith("targets")
                             else (200, codesend.status_of(q.get("m") or [])))
                self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                                 "application/json; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path == "/code/fetch-state":
                # 받기 상태 조각(이슈 #1374 — spec 5.3). `/code` 갈래 **앞**이라 codeview 가 ref 로 읽지 않는다.
                code, obj = fetchstate.state_json(q)
                self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                                 "application/json; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path == "/code/seen-counts":
                # 본 뒤 셈 조각(이슈 #1374 — spec 5.4, 결정 81). `/code` 갈래 **앞**이라 codeview 가 ref 로 읽지 않는다.
                # 팀 모드에서는 없는 주소다(5.13) — `counts_json` 이 먼저 404 로 닫는다.
                code, obj = codeseen.counts_json(q)
                self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                                 "application/json; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path == codeview.HELD_COUNTS_PATH:
                # 랜딩 워크트리 셈 조각(이슈 #20060 판 4) — 첫 화면 뒤 줄의 `data-lcount` 칸을 채운다. `/code` 갈래
                # **앞**이라 codeview 가 저장소 키 `held-counts` 로 읽지 않는다.
                code, obj = codeview.held_counts_json(q)
                self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                                 "application/json; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path == "/code/files":
                # 랜딩 파일 찾기 조각(이슈 #1374 — spec 5.5, 결정 27). `/code` 갈래 **앞**이라 codeview 가 저장소 키
                # `files` 로 읽지 않는다. 머리 `X-Total` 이 걸린 수다. 팀 모드에서는 없는 주소다(5.13 — render_files 가 404).
                r = codeview.render_files(q)
                data = r.body if isinstance(r.body, bytes) else r.body.encode()
                self._send_bytes(r.code, data, r.ctype, (("X-Content-Type-Options", "nosniff"),) + tuple(r.headers))
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), r.code)
                return
            elif u.path.startswith("/screen/") and config.request_ticket():
                # 사외 화면 미리보기(이슈 #20059 판 1, 설계서 4.5) — 표로 온 사외 요청에만 있는 주소다. 사내는 8100 그대로라
                # 표가 없으면 아래 「없는 주소」로 떨어진다.
                scode, sdata, sctype, shdrs = screen_response(u.path, u.query)
                self._send_bytes(scode, sdata, sctype, shdrs)
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), scode)
                return
            elif u.path.startswith(fileview.PREFIX) or u.path == "/f":
                # 저장소 밖 허용 자리 파일 보기(이슈 #1409 T7). 자리·경로 검사는 fileview 가 전부 — 403·404 는 페이지,
                # 글 파일은 뷰어 페이지, 그 밖은 연 파일을 그대로 흘려 보낸다(큰 영상을 메모리에 올리지 않는다).
                r = fileview.handle(u.path, q) if u.path != "/f" else fileview.Resp(404, _page("없는 주소다"))
                if r.stream is not None:
                    with r.stream:
                        self.send_response(r.code)
                        for k, v in r.headers:
                            self.send_header(k, v)
                        self.send_header("Content-Length", str(r.size))
                        self.end_headers()
                        fileview.copy_exact(r.stream, self.wfile, r.size)
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), r.code)
                    return
                code, body = r.code, r.body
            elif u.path == "/code" or u.path.startswith("/code/"):
                # 코드 탐색(이슈 #341). 검증·렌더는 codeview 가 전부 — 여기서는
                # 응답 종류만 가른다: 바이트(raw)·302·HTML.
                if u.path == "/code" and not any(q.get(k) for k in ("repo", "ref", "go")):
                    # 랜딩을 그리는 GET 이면 등록 저장소마다 열 때 받기를 띄우고 기다리지 않는다(이슈 #1374 결정 16 —
                    # /o 와 같은 자리). 넘겨 보내는(302) GET 은 받지 않는다. 팀 모드는 `kick` 이 아무것도 안 한다.
                    for key in config.MERGE_REPOS:
                        fetchstate.kick(key)
                r = codeview.handle(u.path, q, token=auth.page_token())
                if r.code == 302:
                    self.send_response(302)
                    for k, v in r.headers:
                        self.send_header(k, v)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 302)
                    return
                if r.ctype is not None:
                    data = r.body if isinstance(r.body, bytes) else r.body.encode()
                    self._send_bytes(
                        r.code, data, r.ctype,
                        (("X-Content-Type-Options", "nosniff"),)
                        + tuple(r.headers))
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), r.code)
                    return
                code, body = r.code, r.body
            elif u.path.startswith("/git/"):
                # 커밋·범위 뷰(이슈 #331). repo 키/rev 는 gitlog 가 fail-closed
                # 로 검증한다 — 여기서는 나누기만 한다. rev 안의 '/'(브랜치
                # 이름)는 첫 '/' 뒤 전부가 rev 라 살아남는다.
                rest = u.path[len("/git/"):]
                repo_key, _sep, rev = rest.partition("/")
                rev = urllib.parse.unquote(rev)
                try:
                    code, body = gitlog.render_page(
                        repo_key, rev, known_of=_known_issue_ids)
                except Exception as e:  # noqa: BLE001 — git 장애도 페이지로
                    # active 는 /code 로 — 워크트리(/work)는 이슈 #354 에서
                    # 접혀 내비 미등재라 켤 탭이 없다.
                    code, body = 200, _page(f"커밋 조회 실패: {e}", title="커밋",
                                            active="/code")
            elif u.path == "/inbox":
                # added 는 위에서 이미 int-or-None 으로 걸러졌다(임의 문자열이
                # 토스트로 화면에 오르지 않게) — /memos 등과 같은 관례.
                # 팀 포털 마크 불러오기(이슈 #2182·#2184) 302 의 결과 — 숫자와 사유 키(표 안의 것만)만
                # 받아 서버가 글을 짓는다. 쿼리 글이 그대로 토스트에 오르지 않는다.
                team_msg = teammarks.message_from_query(q)
                try:
                    code, body = 200, inbox.render_page(
                        auth.page_token(), added=added, team=team_msg)
                except Exception as e:
                    code, body = 200, _page(f"인박스 조회 실패: {e}",
                                            title="인박스", active="/inbox")
            elif u.path == "/inbox/mark":
                # 화면 마킹 알약(이슈 #1120) — 열린 묶음과 마크 수. 읽기만 한다. `id` 를 주면 그 마크를 받았는지도 답한다(이슈 #20568) —
                # 답을 못 듣고 떠난 화면의 다음 화면이 묻는다. `at` 은 보낸 주소다(담기가 아니면 세션 갈래).
                q = urllib.parse.parse_qs(u.query)
                try:
                    code, obj = 200, inbox.mark_status()
                    if q.get("id"):
                        obj["sent"] = markonce.state((q.get("at") or [u.path])[0], q["id"][0])
                        if obj["sent"]["state"] == "none":
                            obj["sent"]["up"] = markonce.up()     # 보낸 뒤에 다시 떴으면 잊은 것이다 — 「담지 못했다」고 못 한다
                except Exception as e:  # noqa: BLE001 — 알약 하나가 화면을 죽이면 안 된다
                    code, obj = 500, {"error": str(e) or e.__class__.__name__}
                self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                                 "application/json; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"),
                                  ("Cache-Control", "no-store")))
                _log("GET", u.path, bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path == "/mark/batch":
                # 보낼 마크 묶음(이슈 #20442). 읽기만 한다 — 담기와 조작은 `POST /mark/add`·`/mark/op` 이다.
                try:
                    code, obj = 200, markbatch.status()
                except Exception as e:  # noqa: BLE001 — 알약 하나가 화면을 죽이면 안 된다
                    code, obj = 500, {"error": str(e) or e.__class__.__name__}
                self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                                 "application/json; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
                _log("GET", u.path, bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path.startswith("/mark/pic/"):
                data = markbatch.picture(u.path[len("/mark/pic/"):])
                code = 200 if data is not None else 404
                self._send_bytes(code, data or b"", "image/jpeg" if data else "text/plain; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
                _log("GET", u.path, bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path == "/screensend/dests":
                # 화면 보내기 창이 열릴 때 받는 보낼 곳 목록(이슈 #20110). 읽기만 한다 — 보내는 길은 있는 두 길이다.
                # `iid` 는 창이 열린 화면의 이슈 번호(없거나 못 읽으면 「지금 보는 이슈」 줄만 빠진다).
                try:
                    agents, _agents_err = _agents_shown()
                    conn = tracker.connect()
                    try:
                        code, obj = 200, screensend.dests(conn, agents=agents, here=(q.get("iid") or [""])[0])
                    finally:
                        conn.close()
                except Exception as e:  # noqa: BLE001 — 창이 못 받으면 보낼 곳만 못 고른다
                    code, obj = 500, {"error": str(e) or e.__class__.__name__}
                self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                                 "application/json; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"),
                                  ("Cache-Control", "no-store")))
                _log("GET", u.path, bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path.startswith("/inbox/"):
                # 조각 상세(이슈 #354 태스크 3) — 정수 id 만 받는다. action 이
                # 붙은 꼴(POST 전용 add·group·launch·delete)이 GET 으로 오면 404 —
                # /issues/<id> GET 과 같은 판단(parse_issue_path 자리 참고).
                iid, action = parse_inbox_path(u.path)
                if iid is None or action:
                    code, body = 404, _page("없는 경로", active="/inbox")
                else:
                    try:
                        page = inbox.render_detail(auth.page_token(), iid)
                    except Exception as e:
                        code, body = 200, _page(f"조각 조회 실패: {e}",
                                                title="인박스", active="/inbox")
                    else:
                        code, body = (200, page) if page is not None else (
                            404, _page("없는 조각이다", active="/inbox"))
            elif u.path == "/decisions":
                # 결정 대기함(이슈 #404 Task 7). 옛 이웃은 판정(`/verdict`)
                # 이었다 — 둘 다 "사람이 손대야 다음이 있는" 회차를 한 화면에
                # 모으는 자리였다. 판정은 이슈 #442 로 접혔고(실사용 0), 이
                # 화면이 그 꼴의 유일한 생존자다.
                # 알림·판 링크 `?d=<id>` 가 열린 결정(밀어 둔 것 포함)이면 그 결정의 대화 결정 카드로 넘긴다(이슈 #2403 판단 7).
                loc = decisions.focus_redirect(q)
                if loc:
                    self._redirect(loc)
                    return
                try:
                    code, body = 200, decisions.render_page(
                        auth.page_token(), q)
                except Exception as e:
                    code, body = 200, _page(f"결정 대기함 조회 실패: {e}",
                                            title="결정", active="/decisions")
            elif u.path == "/team":
                # 팀 동기화 상태(이슈 #2294 판 C 3.10) — 읽기만 한다(망을 부르지 않는다). 단추는 `POST /team/held`.
                tconn = tracker.connect()
                try:
                    tbody = team_page.render(tconn, token=auth.page_token(), msg=(q.get("m") or [""])[0])
                finally:
                    tconn.close()
                code, body = 200, ui.page(team_page.TITLE, tbody, active="/issues")
            elif u.path == "/sessions":
                # 세션 목록(이슈 #1024). agents(ssh)를 부르지 않는다 — 레지스트리·잡 폴더·대화 기록만.
                # 이슈 #2417 판단 4·5 — 「대화」 보기는 걷었다. 옛 대화 주소(`?view=talk`·거르기 `q`)는 `/issues[?q=]` 로
                # 302 하고, 그 밖(맨 주소·`?view=rounds`·`?s=`·`?more=1`)은 늘 세션별(회차 하나가 한 행)이다
                loc = talklist.legacy_redirect(q)
                if loc:
                    self._redirect(loc)
                    return
                code, body = 200, sessionlist.render_page(auth.page_token(), q)
            elif u.path == "/sessions/talk":
                # 대화 목록 조각(이슈 #2348) — 거르기 `q`·그 밖 묶음의 쪽 `p`·메뉴 시트 꼴 `top`. 실패는 조각 모양 alert.
                code, body = 200, talklist.render_list(q)
            elif u.path == "/sessions/steps":
                # 펼친 조각(이슈 #1024) — 행 하나의 단계 목록. 실패는 조각 모양 alert.
                code, body = 200, sessionlist.render_steps_fragment(
                    q, token=auth.page_token())
            elif u.path == "/sessions/list":
                # 30초 자동 재조회 조각(web/sessions.js) — 목록 묶음만. 펼친 행은 JS 가 그대로 둔다.
                code, body = 200, sessionlist.render_list_fragment(q)
            elif u.path.startswith("/perm/"):
                self._get_perm_page(u)           # 권한 요청에 답하는 화면(이슈 #1992) — 토큰 없이, 키가 자격
                return
            elif u.path == "/api/perm" or u.path.startswith("/api/perm/"):
                self._get_api_perm(u)            # 권한 요청 상태(이슈 #1992) — 헤더 토큰
                return
            elif u.path == "/api/issues" or u.path.startswith("/api/issues/"):
                # 세션·스크립트 계약(이슈 #189 6항, bin/issue) — 토큰은 헤더
                # (soft op 관례: 부르는 쪽이 셸이라 폼이 없다), 응답은 JSON.
                # 화면 HTML 경로와 달리 여기서 직접 응답하고 나간다.
                if not auth.header_ok(self.headers):
                    _log("GET", self.path, bool(
                        self.headers.get("X-Watchdog-Token")), 403)
                    self._send_json(403, '{"error": "토큰 불일치"}')
                    return
                if u.path == "/api/issues":
                    code, text = issues.handle_api_list(
                        (q.get("state") or [""])[0], (q.get("title") or [""])[0])
                else:
                    rest = u.path[len("/api/issues/"):]
                    num, _slash, tail = rest.partition("/")
                    if rest.isdecimal():
                        code, text = issues.handle_api_show(int(rest))
                    elif tail == "relay-facts" and num.isdecimal():
                        # 이어달리기 이름의 제목·사슬 위치(이슈 #1212·#1159) — `bin/relay-guard facts` 가 부른다.
                        # relay 는 DB 를 열지 않으므로 사슬은 여기서 센다. 라우트 표 행은 늘리지 않는다(접두 안 갈래).
                        try:
                            fid = int(num)
                        except ValueError:          # 4300 자리 넘는 숫자 — 아래 decision-graph 와 같은 함정
                            code, text = 404, '{"error": "잘못된 경로"}'
                        else:
                            code, text = issues.handle_api_relay_facts(fid)
                    elif tail == "said" and num.isdecimal() and len(num) <= 9:
                        # 이 이슈가 사람 말과 다르게 한 것(이슈 #20836, `diff-report` 의 절) — 접두 안 갈래
                        code, text = issues.handle_api_said(int(num))
                    elif tail == "chain" and num.isdecimal() and len(num) <= 9:
                        # 사슬 상태(이슈 #1947) — `bin/chain <N>` 이 부른다. 라우트 표 행은 늘리지 않는다(relay-facts 와 같이 접두 안 갈래).
                        # 9자리 상한 — sqlite 가 Python int 범위를 넘는 번호에 OverflowError 를 던진다(req-digest 와 같은 방어).
                        code, text = issues.handle_api_chain(int(num))
                    elif tail in ("req-digest", "req-context") and num.isdecimal() and len(num) <= 9:
                        # 요건 줄(이슈 #1556) — 요건 하나를 묶어 읽는 평문과 달린 이슈의 요건 맥락 JSON.
                        # 라우트 표 행은 늘리지 않는다(relay-facts 와 같이 접두 안 갈래). 인증은 위 헤더 토큰이 쟀다.
                        if tail == "req-digest":
                            code, text = issues.handle_api_req_digest(int(num))
                            _log("GET", self.path, True, code)
                            self._send_plain(code, text)
                            return
                        code, text = issues.handle_api_req_context(int(num))
                    elif rest.endswith("/decision-graph") and \
                            rest[:-len("/decision-graph")].isdecimal():
                        # 결정 흐름 조각(이슈 #457) — 렌더된 html+css 를 낸다.
                        # 그릴 것이 없으면 204 라 본문이 빈다.
                        #
                        # `isdecimal()` 은 길이를 안 본다 — 4300 자리 넘는 숫자
                        # 문자열은 `int()` 가 ValueError 를 던져 404 여야 할
                        # 요청이 500 이 된다(`parse_issue_path` docstring 이
                        # 적어 둔 그 함정). 바로 위 `int(rest)` 도 같은 노출을
                        # 진 채인데, 그건 이 판 밖이라 일부러 안 건드린다.
                        try:
                            gid = int(rest[:-len("/decision-graph")])
                        except ValueError:
                            code, text = 404, '{"error": "잘못된 경로"}'
                        else:
                            code, text = issues.handle_api_decision_graph(
                                gid, (q.get("fold") or ["open"])[0], (q.get("said") or [""])[0])
                    else:
                        code, text = 404, '{"error": "잘못된 경로"}'
                _log("GET", self.path, True, code)
                self._send_json(code, text)
                return
            elif u.path == "/api/chains":
                # 열린 사슬 목록(이슈 #1947, `bin/chain`) — `/api/issues` 접두 밖이라 같은 헤더 토큰 검사를 먼저 둔다.
                if not auth.header_ok(self.headers):
                    _log("GET", self.path, bool(
                        self.headers.get("X-Watchdog-Token")), 403)
                    self._send_json(403, '{"error": "토큰 불일치"}')
                    return
                code, text = issues.handle_api_chains()
                _log("GET", self.path, True, code)
                self._send_json(code, text)
                return
            elif u.path == "/api/decisions":
                # 결정 읽기 API(이슈 #404 Task 6) — /api/issues 와 같은 계약
                # (헤더 토큰·JSON). 세션이 미응답 결정을 당겨 읽는 유일한 길 —
                # 없던 동안은 발사 프롬프트에 실린 로그 10건이 전부였다.
                if not auth.header_ok(self.headers):
                    _log("GET", self.path, bool(
                        self.headers.get("X-Watchdog-Token")), 403)
                    self._send_json(403, '{"error": "토큰 불일치"}')
                    return
                code, text = issues.handle_decisions_api(q)
                _log("GET", self.path, True, code)
                self._send_json(code, text)
                return
            elif u.path == "/api/merge" or u.path.startswith("/api/merge/"):
                # 머지 큐 조회(이슈 #362, bin/merge-status) — /api/issues 와
                # 같은 계약(헤더 토큰·JSON). 판정은 /merge 화면과 같은 함수다.
                if not auth.header_ok(self.headers):
                    _log("GET", self.path, bool(
                        self.headers.get("X-Watchdog-Token")), 403)
                    self._send_json(403, '{"error": "토큰 불일치"}')
                    return
                rest = u.path[len("/api/merge/"):] \
                    if u.path.startswith("/api/merge/") else ""
                if u.path == "/api/merge":
                    code, text = merge_queue.handle_api_list(q)
                elif rest.isdecimal() and len(rest) <= 9:
                    code, text = merge_queue.handle_api_show(int(rest))
                else:
                    code, text = 404, '{"error": "잘못된 경로"}'
                _log("GET", self.path, True, code)
                self._send_json(code, text)
                return
            elif (u.path.startswith("/api/session/")
                    and u.path.endswith("/issues")):
                # 세션이 물고 있는 이슈(이슈 #378, bin/issue-attach) —
                # /api/issues 와 같은 계약(헤더 토큰·JSON).
                if not auth.header_ok(self.headers):
                    _log("GET", self.path, bool(
                        self.headers.get("X-Watchdog-Token")), 403)
                    self._send_json(403, '{"error": "토큰 불일치"}')
                    return
                bg = u.path[len("/api/session/"):-len("/issues")]
                code, text = issues.handle_session_issues_api(bg)
                _log("GET", self.path, True, code)
                self._send_json(code, text)
                return
            elif u.path.startswith("/api/session/") and u.path.endswith("/said"):
                # 그 세션이 받았는데 처리를 안 남긴 사람 말(이슈 #20836, 멈춤 훅 `said-gate.py`) — 위와 같은 계약이다
                if not auth.header_ok(self.headers):
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 403)
                    self._send_json(403, '{"error": "토큰 불일치"}')
                    return
                code, text = issues.handle_session_said_api(u.path[len("/api/session/"):-len("/said")])
                _log("GET", self.path, True, code)
                self._send_json(code, text)
                return
            elif u.path == "/relay/status":
                # 사외 길 상태(이슈 #2294 판 F 작업 8) — 헤더 토큰, JSON = `relay_client.CLIENT.status()` + 스위치·주인. `bin/relay status`.
                if not auth.header_ok(self.headers):
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 403)
                    self._send_json(403, '{"error": "토큰 불일치"}')
                    return
                st, on, owner, _team = settings_page.relay_state()
                self._send_json(200, json.dumps({**st, "enabled": on, "owner": owner}, ensure_ascii=False))
                _log("GET", self.path, True, 200)
                return
            elif u.path == relay_client.LAN_LOGIN_PATH:
                # 사내 주소 로그인(이슈 #20219 판 2) — 직접 주소로 연 화면만 팀 서버에서 일회용 코드를 받아 사내 주소
                # `/auth/code` 로 보낸다. 감사 줄은 질의를 뺀다(state 를 ops.log 에 남기지 않는다) — 그래서 아래 공통
                # `_send`·`_log(self.path)` 를 지나지 않고 여기서 끝낸다.
                if config.request_is_relay():
                    code, msg = 403, relay_client.LAN_RELAYED_TEXT
                else:
                    code, msg = relay_client.lan_login_target((q.get("state") or [""])[0],
                                                              (q.get("next") or [""])[0])
                # 감사 줄은 쓰기 **앞**이다 — 팀 서버를 기다리는 사이 받는 쪽이 떠나 쓰기가 `ClientGone` 을 던져도 끊김 갈래가
                # 이미 적힌 요청(`_REQ.logged`)이라 `self.path`(질의 든 주소)로 줄을 더 적지 않는다
                _log("GET", relay_client.LAN_LOGIN_PATH, False, code)
                if code == 302:
                    # 주소에 코드가 든다 — 저장하지 않고, 사내 주소 쪽에 이 주소를 Referer 로 넘기지 않는다
                    self.send_response(302)
                    self.send_header("Location", msg)
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.end_headers()
                else:
                    self._send(code, _page(msg, title="사내 주소 로그인"))
                return
            elif u.path == RELAY_UP_PATH:
                # 링크를 어느 주소로 열까(이슈 #20162, #20219 판 3) — 데스크톱 링크 처리기(`bin/console-app-open`)가 토큰 없이 묻는다.
                # 토큰이 없는 팀원 기기도 물어야 해서 로그인 없는 경로다. 답 키는 `up`(도메인으로 열기가 켜져 있고 이어졌나)·`rung`
                # (`domain`·`lan`·`direct` 물러서기 자리)·`lan`(사내 화면 뿌리 또는 빈 글) 셋뿐이고 상태 글·서버 주소·토큰은 싣지
                # 않는다. 직접 주소의 문(이슈 #20757)을 켜도 여는 공개 주소라, 등록하지 않은 쪽도 이 셋(`lan` 에는 주인 아이디가 든다)은 본다. 사내 주소를 받는 쪽은
                # 직접 주소로 이 콘솔에 닿는 기기(사내 망·VPN)와, 사외 길로 온 로그인한 주인 자신뿐이다 — 사외 길은 팀 서버가 주인
                # 말고는 들이지 않는다. 막는 장치는 그것뿐이고 이 답이 출처를 가리지는 않는다.
                self._send_json(200, json.dumps(relay_up_reply()))
                _log("GET", self.path, False, 200)
                return
            elif u.path == "/settings":
                # 흩어진 설정 모음(이슈 #189 3항) — 판정은 각 주인 화면,
                # 저장 폼은 여기에도 있다(settings_page 머리말이 SOT).
                # 팀 포털의 「바꾸기」가 메뉴 이름 키를 들고 오면 내 메뉴 고치기의 그 행으로 넘긴다(이슈 #20622)
                at = (q.get("at") or [""])[0][:120]
                if teamnames.parse(at):
                    self._redirect(mymenu_page.PATH + "?" + urllib.parse.urlencode({"at": at}))
                    return
                try:
                    # saved·raced·gated=<잡> — 머지 큐 카드의 배너(이슈 #20168). `/batch` 갈래와 같은 십진 판정이다.
                    # job=<잡> — 그 카드 행에 착지(이슈 #20223 판 1, 배치 화면 머지 큐 줄이 잇는다)
                    mq = {k: int(v) if v.isdecimal() else None for k in ("saved", "raced", "gated", "job")
                          for v in [(q.get(k) or [""])[0]]}
                    # bad·v_<칸> — 저장이 거절한 숫자 칸과 적은 글(이슈 #20252, `settings_page.handle_save`)
                    # q·c·at — 설정 화면 찾기(이슈 #20485 6-1, 판단 31·42): 친 글·「공장값과 다름」 켬·착지할 칸 열쇠. done — 저장한 칸 수
                    code, body = 200, settings_page.render_page(
                        auth.page_token(), bad=settings_page.bad_from_query(q), q=(q.get("q") or [""])[0][:200],
                        c=(q.get("c") or [""])[0] == "1", at=(q.get("at") or [""])[0][:120], t=(q.get("t") or [""])[0] == "1",
                        pcck=(q.get("pcck") or [""])[0][:24], door_me=self._door_me(),
                        door_label=devdoor.default_label(self.headers.get("User-Agent")),
                        done=int(q["done"][0][:6]) if (q.get("done") or [""])[0][:6].isdecimal() else None, **mq)
                except Exception as e:
                    code, body = 200, _page(f"설정 조회 실패: {e}",
                                            title="설정", active="/settings")
            elif u.path == mymenu_page.PATH:
                # 내 메뉴 고치기(이슈 #1647 설계 6.8).
                try:
                    code, body = 200, mymenu_page.render_page(auth.page_token(), q, OPS_LOG)
                except Exception as e:
                    code, body = 200, _page(f"내 메뉴 조회 실패: {e}", title="내 메뉴", active="/settings")
            elif u.path == mymenu_page.DAYS_PATH:
                # 내 메뉴 30일 연 날 셈 조각(이슈 #1647 설계 6.7) — 요청 길에서 로그를 훑지 않고 세 상태로 답한다.
                code, obj = 200, mymenu_page.days_json(OPS_LOG)
                self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                                 "application/json; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path == "/keys":
                # 단축키 설명·설정(이슈 #349) — `?` 겹침의 바닥 링크가 여기로 온다. 쿼리는 저장한 뒤 한 줄(#2345 판단 42).
                try:
                    code, body = 200, keys_page.render_page(auth.page_token(),
                                                            query=urllib.parse.parse_qs(u.query))
                except Exception as e:
                    code, body = 200, _page(f"단축키 조회 실패: {e}",
                                            title="단축키", active="/keys")
            elif u.path == "/notifications":
                # `frag=list` 는 거르기 칸이 받는 목록 조각이다(이슈 #20007 판 4) — 실패는 500 이라야 화면이 앞 목록을 지킨다.
                nfrag = (q.get("frag") or [""])[0] == "list"
                try:
                    # 고른 종류는 여럿이다(`?kind=` 반복·쉼표, 이슈 #2308 판 3) — 모르는 값은 `parse_kinds` 가 버린다.
                    # 갈래는 하나다(`?lane=`, 이슈 #20415 판 2) — 종류와 AND, 모르는 값은 `parse_lane` 이 「모두」로 접는다.
                    code, body = 200, (notifications.render_list_fragment if nfrag else notifications.render_page)(
                        auth.page_token(), **({} if nfrag else {"read": (q.get("read") or [""])[0]}),
                        kind=notifications.parse_kinds(q.get("kind") or []),
                        lane=notifications.parse_lane((q.get("lane") or [""])[0]),
                        n=notifications.parse_n((q.get("n") or [""])[0]),
                        q=(q.get("q") or [""])[0])
                except Exception as e:
                    code, body = ((500, ui.alert(notifications.LOAD_FAIL, str(e) or e.__class__.__name__)) if nfrag
                                  else (200, _page(f"알림함 조회 실패: {e}", title="알림", active="/notifications")))
            elif u.path == "/todos":
                # 내 할 일(이슈 #1478) — 리포트 「당신이 할 일」이 「했다」를 누를 때까지 남는 자리.
                try:
                    code, body = 200, todos.render_page(auth.page_token(), q=(q.get("q") or [""])[0])
                except Exception as e:
                    code, body = 200, _page(f"할 일 조회 실패: {e}",
                                            title="할 일", active="/todos")
            elif u.path == "/notifications/read":
                # GET 이 상태를 바꾸는 것은 의도다 — /assist/mail/<uid>(본문을
                # 열면 읽음)와 같은 선례다. 개인 허브라 프리페치 면이 없다.
                # **do_GET 엔 302 를 낼 공용 자리가 없다**(끝이 _send 다).
                # msr.woff2 분기처럼 여기서 직접 응답하고 나간다 — 안 그러면
                # 읽음 처리만 되고 빈 본문 200 이 나가 화면이 백지가 된다.
                _c, _b, loc = notifications.handle_read(q)
                self.send_response(302)
                self.send_header("Location", loc or "/notifications")
                self.end_headers()
                _log("GET", self.path,
                     bool(self.headers.get("X-Watchdog-Token")), 302)
                return
            elif u.path == "/favicon.ico":
                # 정적 상수 응답 — 이슈 #579 3항(위 FAVICON_SVG 선언부 참조).
                self._send_bytes(
                    200, FAVICON_SVG, "image/svg+xml",
                    (("Cache-Control", "public, max-age=604800"),))
                _log("GET", self.path,
                     bool(self.headers.get("X-Watchdog-Token")), 200)
                return
            elif u.path == "/sw.js":
                # 서비스 워커(이슈 #2406 W1) — 고정 주소라야 한다(해시 자산 이름이면 배포마다 등록이 갈린다). 브라우저가
                # 갱신을 매번 확인하게 no-cache. 토큰 없이 연다 — 등록 요청은 쿠키가 없을 수 있고, 본문에 비밀이 없다.
                self._send_bytes(
                    200, ui.SW_JS.encode(), "text/javascript; charset=utf-8",
                    (("Cache-Control", "no-cache"),) + _NOSNIFF)
                _log("GET", self.path,
                     bool(self.headers.get("X-Watchdog-Token")), 200)
                return
            elif u.path.startswith("/assets/"):
                # 정적 자산(이슈 #356). MSR 아이콘 폰트와 셸 CSS·JS 가 같은
                # 허용목록을 지난다 — **이름이 목록에 없으면 404 라** 경로를
                # 조립하지 않는다(`..`·슬래시가 낀 이름은 디스크에 닿지도 못한다).
                got = asset_response(u.path[len("/assets/"):])
                if got is None:
                    code, body = 404, _not_found(u.path)
                else:
                    data, actype, etag, cache = got
                    ahdrs = (("Cache-Control", cache), ("ETag", etag))
                    tokhdr = bool(self.headers.get("X-Watchdog-Token"))
                    if etag_match(self.headers.get("If-None-Match"), etag):
                        # 재방문·강제 새로고침 — 본문을 다시 안 보낸다.
                        # 폰트 450KB 가 여기서 0 바이트가 된다.
                        self.send_response(304)
                        for k, v in ahdrs:
                            self.send_header(k, v)
                        # 304 는 **200 이 냈을 헤더를 그대로 흉내내야** 한다.
                        # `Vary` 를 200 에만 붙이면(`_send_bytes`) 중간 캐시가
                        # 이 응답을 Accept-Encoding 과 무관한 것으로 저장해,
                        # identity 만 받는 클라이언트에게 gzip 항목을 먹인다.
                        # 조건도 200 과 같아야 한다 — woff2 는 압축 대상이
                        # 아니라 양쪽 다 안 붙는다.
                        if gzip_type(actype):
                            self.send_header("Vary", "Accept-Encoding")
                        self.end_headers()
                        _log("GET", self.path, tokhdr, 304)
                        return
                    self._send_bytes(200, data, actype, ahdrs)
                    _log("GET", self.path, tokhdr, 200)
                    return
            elif u.path in ("/docs", "/docs/"):
                # 허브 찾기 칸의 거르던 말(`?q=`, 이슈 #1619 결정 18) — 칸 값으로만 싣는다(이스케이프는 docs_page).
                code, body = 200, docs_page.render_index(
                    (urllib.parse.parse_qs(u.query).get("q") or [""])[0])
            elif u.path.startswith("/docs/"):
                # EdgeSquare 매뉴얼 정적 산출과 관제소 문서 묶음(#860)을 내준다 → docs_page.
                # 경로 안전(루트 밖·확장자 허용목록)은 전부 그쪽 계약이다 —
                # 여기서 판정하지 마라(두 곳에 두면 한 곳만 고쳐진다).
                # 관제소 묶음은 떠나온 화면을 복귀 줄 맨 앞에 세운다(이슈 #1619 결정 25) — Referer 는 서버 화면 표의
                # 줄을 고르는 열쇠로만 쓴다(`docs_page.origin_of`). 브랜드 매뉴얼은 종전 줄 그대로다.
                drel = urllib.parse.unquote(u.path[len("/docs/"):])
                dref = (self.headers.get("Referer") or "") if drel.startswith(docs_page.CONSOLE_KEY + "/") else None
                got = docs_page.fetch(drel, referer=dref)
                if got is None:
                    code, body = 404, _page("문서를 찾지 못했다", title="문서",
                                            active="/docs")
                elif got[0] == "page":
                    # 관제소 md — 콘솔이 렌더한 화면이라 다른 화면과 같은 응답이다
                    # (DOCS_VIEW_HEADERS 는 콘솔이 렌더하지 않은 본문의 자리다).
                    code, body = 200, got[1]
                elif got[0] == "redirect":
                    self.send_response(302)
                    self.send_header("Location", got[1])
                    self.end_headers()
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), 302)
                    return
                elif got[1].startswith("video/"):
                    # 문서 안 영상(#1544) — 구간 요청을 받는다. 손질(adapt_html)은 html 만의 일이라 안 거친다.
                    _, ctype, data = got
                    code = self._send_media(data, ctype,
                                            (("Cache-Control", "public, max-age=300"),)
                                            + DOCS_VIEW_HEADERS)
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                else:
                    _, ctype, data = got
                    data = docs_page.adapt_html(data, ctype, referer=dref)
                    # 본문(html)은 갱신되면 즉시 보여야 하니 매번 재검증하고,
                    # 딸린 자산(이미지·css)은 짧게 캐시한다 — 산출 32MB 의 대부분이
                    # 이미지라 폰에서 문서를 넘길 때마다 다시 받으면 체감이 죽는다.
                    # 콘솔이 렌더하지 않은 본문을 콘솔 오리진에서 내는 자리 —
                    # 리포트 열람·첨부와 같은 취급이다(DOCS_VIEW_HEADERS 머리말).
                    self._send_bytes(
                        200, data, ctype,
                        (("Cache-Control",
                          "no-cache" if ctype.startswith("text/html")
                          else "public, max-age=300"),) + DOCS_VIEW_HEADERS)
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), 200)
                    return
            elif u.path in ABSORBED:
                # 흡수·접기(이슈 #354) — 정확 일치(`in ABSORBED`)다. `/ai/s/xxx`(mangru
                # 플러그인의 접두 행)는 표가 사슬보다 먼저 받으므로 여기 오지 않는다.
                # 질의를 옮기는 흡수는 `/chat`·`/calendar`·`/requests` 셋 — `absorbed_dest`.
                self._redirect(absorbed_dest(u.path, u.query))
                return
            elif u.path.startswith("/o/remote-view/"):
                # 원격 보기 바꾸기 진행 화면·진행 조각·보관한 편집(이슈 #1374 — spec 5.2·5.10). code-server 주소가 없어도
                # 진행·결과는 보여야 하므로 아래 404 갈래 **앞**이다. 몸은 remoteview 가 전부.
                code, kind, out = remoteview.handle_get(u.path[len("/o/remote-view/"):], q)
                if kind == "json":
                    self._send_bytes(code, json.dumps(out, ensure_ascii=False).encode(),
                                     "application/json; charset=utf-8",
                                     (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
                    _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                body = out
            elif u.path.startswith(config.OFFSITE_PATH):
                # 사내 망 링크 안내(사외 링크 설계 3.3) — 도메인 응답이 code-server·미리보기·터미널 주소를 이리로 바꿔 낸다.
                # 「이 머신 포트」 새 꼴(`/offsite/<스킴>/…`, 이슈 #20059 판 3)은 등록된 것이면 `/show/` 로 보낸다.
                code, body, loc = offsite_route("GET", u.path, u.query, {}, hop=offsite_hop_wanted(self.headers))
                if loc:
                    self._redirect(loc)
                    return
            elif (u.path in ("/o", "/o/") or u.path.startswith("/o/")) \
                    and not config.CODE_SERVER_BASE:
                # code-server 주소가 없으면(site.toml `code.server_url`) 열 곳이 없다 — 빈 base 로
                # 상대 URL 302 를 내지 않고 한 줄로 말한다(이슈 #1050).
                code, body = 404, _page(CODE_SERVER_OFF_MSG, title="열기")
            elif u.path in ("/o", "/o/"):
                # 이름 없이 오면 선택 창(이슈 #1015) — 드로어 「바로가기」의 code-server
                # 항목과 그 `g` 글자가 여기로 온다 → codepick.py. 찾기 칸 값 `q` 와 「지금 받기」 뒤 한 번 실리는
                # `fetched` 만 읽는다(이슈 #1374 결정 17·78). 등록 저장소마다 열 때 받기를 띄우고 기다리지 않는다(결정 16).
                for key in codepick.repo_keys():
                    fetchstate.kick(key)
                code, body = 200, codepick.render(q=(q.get("q") or [""])[0][:200],
                                                  fetched=(q.get("fetched") or [""])[0][:400])
            elif u.path.startswith("/o/"):
                # 워크트리를 code-server 에서 연다. statusline 이 싣는 것은 슬러그
                # 하나뿐이고(폭이 없다) 긴 URL 은 여기서 조립한다 → codeopen.py.
                # 경로는 허용목록의 *값*이라 입력이 Location 에 실리지 않는다.
                slug = urllib.parse.unquote(u.path[len("/o/"):])
                url, cands = codeopen.open_url(slug)
                if url:
                    self.send_response(302)
                    self.send_header("Location", url)
                    self.end_headers()
                    _log("GET", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), 302)
                    return
                # 못 풀었으면 열지 않고 후보를 보여 준다 — 아무거나 열면 사람이
                # 엉뚱한 워크트리를 자기 것으로 믿는다.
                # `_page` 가 본문을 통째로 이스케이프하므로 후보는 평문으로 낸다.
                if cands:
                    msg = ("슬러그가 모호하다 — 후보: " + ", ".join(cands)
                           + "\n전체 이름으로 다시 열어라.")
                else:
                    msg = f"그런 워크트리가 없다: {slug}"
                code, body = 404, _page(msg, title="열기")
            elif u.path == "/pending":
                # 대기함은 2026-08-07 트랙 카드로 통합됐다(→ /relay). /relay 는
                # 이슈 #354 에서 판정으로 흡수됐고, 그 판정마저 실사용 0 으로
                # 되접혔다(ABSORBED) — 폰 북마크·옛 알림 링크가 두 번 튕기지
                # 않도록 **최종** 목적지로 바로 보낸다.
                self.send_response(302)
                self.send_header("Location", "/issues")
                self.end_headers()
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 302)
                return
            elif u.path == "/confirm":
                name = (q.get("name") or [""])[0]
                params = {k: v[0] for k, v in q.items()
                          if k not in ("name", "token", "confirm")}
                code, body = handle_confirm(name, auth.page_token(), params)
            else:
                code, body = 404, _not_found(u.path)
        except ClientGone:
            # 받는 쪽이 먼저 끊었다(긴 대기 중 화면 이동·탭 가림 — 이슈 #20015 측정). 500·traceback 으로 적지 않고 닫는다.
            # 라우트가 쓰기 전에 감사 줄을 이미 남겼으면 그 줄을 둔다.
            if not getattr(_REQ, "logged", False):
                _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), CLIENT_GONE_CODE)
            return
        except Exception:
            # journal 에 traceback 을 남긴다. 안 남기면 500 이 **흔적 0** 으로 묻힌다 —
            # 문서 라우트의 `Location` 인코딩 결함이 정확히 그렇게 조용했고, 리뷰가
            # 와이어를 직접 뜯어보고서야 드러났다. `_log` 는 코드만 적는다.
            traceback.print_exc()
            dbguard.alarm(sys.exc_info()[1])       # DB 깨짐이면 5분 점검을 안 기다리고 폰으로(이슈 #1837)
            code, body = 500, _page("내부 오류")
        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
        self._send(code, body)

    def _req_src(self):
        """이 요청의 이슈 출처 (kind, detail, session) — 이슈 #619 A2.

        CLI 들은 브라우저 폼과 **같은 라우트**를 나눠 쓰므로 서버가 인증으로는
        못 가른다(토큰 하나를 같이 쓴다). 그래서 `bin/issue-*` 가 헤더 두 개를
        더한다 — `X-Watchdog-Src: cli:<이름>` · `X-Watchdog-Session: <id8>`.
        브라우저는 이 헤더를 안 보내니 없으면 `web` 이다. 1인용 VPN·공유 토큰
        환경이라 헤더를 믿어도 위험이 늘지 않는다(이미 같은 토큰으로 무엇이든
        할 수 있다).

        **`cli:` 접두만 받는다** — 다른 갈래(`batch`·`ingest`)를 헤더로 열면
        경로가 스스로를 정상 경로라고 주장할 수 있게 되고, 그 순간 화면의 사각
        표시가 아무것도 못 막는다. 이름·세션도 꼴로 거른다: 저장돼 화면에
        그대로 뜨는 라벨이라 아무 문자열이나 받을 자리가 아니다."""
        raw = (self.headers.get("X-Watchdog-Src") or "").strip()
        sid = (self.headers.get("X-Watchdog-Session") or "").strip()[:8]
        if not re.fullmatch(r"[0-9A-Za-z-]{1,8}", sid or ""):
            sid = ""
        if raw.startswith("cli:"):
            name = raw[4:]
            if re.fullmatch(r"[0-9A-Za-z_.-]{1,40}", name or ""):
                return "cli", name, sid
        try:
            path = urllib.parse.urlparse(self.path).path
        except ValueError:          # `http://[abc/x` 꼴 — `do_POST` 의 `try` 밖이라 던지면 빈 응답으로 끊긴다. 풀지 않은 글자의 `?` 앞
            path = self.path.split("?", 1)[0]
        return "web", f"POST {path}", sid

    def _req_mid(self):
        """이 요청을 하게 한 사람 글의 번호(이슈 #20161 판 2) — `X-Watchdog-Src-Mid` 를 다듬어 꼴(`config.SRC_MID_RE`)에
        맞으면 그 값, 아니면 빈 값. 꼴 밖은 조용히 버린다 — 넘김·띄우기·알림 자체는 그대로 한다(400 금지)."""
        mid = (self.headers.get(config.SRC_MID_HEADER) or "").strip()
        return mid if config.SRC_MID_RE.match(mid) else ""

    def _post_report_upload(self, u, length):
        """POST /issues/<id>/report — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # 폼 파싱 **전에** 갈라진다 — 본문이 HTML 파일 바이트라
        # parse_qs 에 넣으면 통째로 버려진다. 토큰은 헤더로 받는다(soft
        # op 와 같은 관례): 본문이 폼이 아니라 hidden 필드를 못 싣는다.
        iid, _action = parse_issue_path(u.path)
        q = urllib.parse.parse_qs(u.query)
        title = (q.get("title") or [""])[0]
        # 요건 리포트 관문(이슈 #1556) — 점검 커밋과 점검 생략 이유. 옛 CLI 는 안 실어 빈 값이다.
        commit = (q.get("commit") or [""])[0]
        no_change = (q.get("no_change") or [""])[0]
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            # 짧은 읽기 = 전송 중 끊김. 그대로 저장하면 **잘린 리포트가
            # 성공 URL 과 함께** 남는다 — parse_post_length 의 주석이
            # 금지한 '말없는 절단 저장'(ESQD-141)과 같은 얼굴이고,
            # 방향만 반대다(리뷰 I2).
            _log("POST", self.path, True, 400)
            self._send_plain(400, f"본문이 끊겼다: {len(data)}/{length}B — "
                                  "저장되지 않았다")
            return
        code, text = issue_report_view.handle_upload(iid, title, data,
                                                self.headers.get("Content-Type", ""),
                                                commit=commit, no_change=no_change)
        _log("POST", self.path, True, code)
        # 행의 resp=plain — 부르는 쪽이 셸(bin/issue-report)이고 본문은 URL·사유
        # 맨 문자열이다. 전에는 같은 문자열을 text/html 로 냈다(#737 발견 7).
        self._send_plain(code, text)

    def _post_close(self, u, length):
        """POST /issues/<id>/close — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # 리포트 업로드와 같은 이유로 폼 파싱 전에 갈라진다 — 부르는
        # 쪽이 브라우저가 아니라 셸(bin/issue-close)이라 hidden 토큰을
        # 실을 폼이 없다. 응답도 HTML 이 아니라 평문이다(행의 resp=plain —
        # 전에는 이 평문을 text/html 로 냈다, #737 발견 7).
        iid, _action = parse_issue_path(u.path)
        q = urllib.parse.parse_qs(u.query)
        code, text = issues.handle_close_api(
            iid, (q.get("note") or [""])[0],
            (q.get("no_report") or [""])[0],
            (q.get("drop_decisions") or [""])[0],
            (q.get("end") or [""])[0],
            (q.get("stop") or [""])[0],
            (q.get("to") or [""])[0])
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_attach(self, u, length):
        """POST /issues/<id>/attach — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # close API 와 같은 계약(헤더 토큰·평문) — 부르는 쪽이 셸이라
        # hidden 토큰을 실을 폼이 없다. 응답은 `_send_plain` 이다:
        # HTML 을 주면 셸 출력에 태그가 찍힌다(413 분기와 같은 이유).
        iid, _action = parse_issue_path(u.path)
        q = urllib.parse.parse_qs(u.query)
        code, text = issues.handle_attach_api(
            iid, (q.get("bg") or [""])[0],
            (q.get("origin") or [""])[0],
            (q.get("detach") or [""])[0], told_pc=self.headers.get(config.PC_HEADER) or "")
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_spawn(self, u, length):
        """POST /issues/<id>/spawn — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # attach 와 같은 계약(헤더 토큰·평문) — 부르는 쪽이 셸이라
        # hidden 토큰을 실을 폼이 없다. 호출 세션은 출처 헤더
        # (`X-Watchdog-Session`, `_req_src` 가 꼴을 거른 값)가 정한다
        # — 대상 게이트·재귀 금지·발견처가 모두 그 값을 본다.
        iid, _action = parse_issue_path(u.path)
        code, text = issues.handle_spawn_api(iid, self._req_src()[2])
        # 세션이 떴을 수 있다 — 캐시가 새 세션을 가리면 사람이 한 번
        # 더 발사한다(handoff 분기와 같은 이유).
        invalidate_agents()
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_handoff(self, u, length):
        """POST /issues/<id>/handoff — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # close API 와 같은 계약(헤더 토큰·평문) + 브리프처럼 raw 본문
        # (후속 이슈 body). 짧은 읽기는 400 — 잘린 잔여 작업 목록이
        # '등록됨'과 함께 남으면 안 된다(ESQD-141 과 같은 얼굴).
        iid, _action = parse_issue_path(u.path)
        qs = urllib.parse.parse_qs(u.query)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_plain(400, f"본문이 끊겼다: {len(data)}/{length}B"
                                  " — 등록되지 않았다")
            return
        code, text = issues.handle_handoff_api(
            iid, (qs.get("title") or [""])[0],
            data.decode("utf-8", "replace"),
            (qs.get("launch") or [""])[0],
            (qs.get("wait_push") or [""])[0],
            (qs.get("wait_merge") or [""])[0],
            (qs.get("outside") or [""])[0],
            (qs.get("bg") or [""])[0],
            # 크기(이슈 #703) — bin/issue-followup --size 가 실어
            # 보내면 새 번호를 딸 때 그 값을 쓴다. 안 보내면
            # handle_handoff_api 가 부모 크기를 승계한다.
            (qs.get("size") or [""])[0],
            # 판에 정할 발사 옵션(이슈 #1400) — 저장이 자동 발사보다 먼저라 등록 라우트가 직접 받는다.
            model=(qs.get("model") or [""])[0],
            effort=(qs.get("effort") or [""])[0],
            # 새 번호로 갈아탐(이슈 #1799, `--replace`) — 재해석 재등록. 판 밖 후속 표식 없이 새 번호를 딴다.
            replace=(qs.get("replace") or [""])[0],
            # 날짜 기다림(이슈 #1779 D3, `--wait-until [<날짜>] --cond … --pan …`) — 값 없는 --wait-until 은 `1` 로 온다.
            wait_until=(qs.get("wait_until") or [""])[0],
            # 계정 여유 기다림(이슈 #20485 3-2, `--wait-room`) — 때 대신 계정 여유가 돌아오면 같은 이슈를 다시 띄운다.
            wait_room=(qs.get("wait_room") or [""])[0],
            cond=(qs.get("cond") or [""])[0],
            pan=(qs.get("pan") or [""])[0], told_pc=self.headers.get(config.PC_HEADER) or "")
        # 자동 이어발사가 떴을 수 있다 — 캐시가 새 세션을 가리면
        # 사람이 한 번 더 발사한다(발사 핸들러와 같은 이유).
        invalidate_agents()
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_scope(self, u, length):
        """POST /issues/<id>/scope — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # milestone 과 같은 계약(헤더 토큰·raw 본문·짧은 읽기 400 —
        # 잘린 합격선이 '기록됨'과 함께 남으면 경계가 거짓이 된다).
        iid, _action = parse_issue_path(u.path)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_plain(400, f"본문이 끊겼다: {len(data)}/{length}B"
                                  " — 저장되지 않았다")
            return
        code, text = issues.handle_scope_api(
            iid, data.decode("utf-8", "replace"),
            not_same=(urllib.parse.parse_qs(u.query).get("not_same") or [""])[0])
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_req_check(self, u, length):
        """POST /issues/<id>/req-check — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # scope 와 같은 계약(헤더 토큰·raw 본문·짧은 읽기 400 — 잘린 JSON 은 형식 판정에서 걸리지만, 끊긴 본문을
        # 형식 오류로 말하면 원인을 잘못 짚는다). 바이트를 그대로 넘긴다 — 형식은 처리 쪽이 UTF-8 로 본다.
        iid, _action = parse_issue_path(u.path)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_plain(400, f"본문이 끊겼다: {len(data)}/{length}B"
                                  " — 저장되지 않았다")
            return
        code, text = issues.handle_req_check_api(iid, data)
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_ledger(self, u, length):
        """POST /issues/<id>/ledger — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # scope 와 같은 계약(헤더 토큰·raw 본문·짧은 읽기 400). 짧은 읽기가 특히 중요하다 —
        # 행 경계에서 잘린 표는 그 자체로 형식이 맞아, 막지 않으면 조각 몇 개가 말없이
        # 빠진 채 '갱신됨'이 된다.
        iid, _action = parse_issue_path(u.path)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_plain(400, f"본문이 끊겼다: {len(data)}/{length}B"
                                  " — 저장되지 않았다")
            return
        code, text = issues.handle_ledger_api(
            iid, data.decode("utf-8", "replace"))
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_secretary_ledger(self, u, length):
        """POST /issues/<id>/secretary-ledger — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # ledger 와 같은 계약이다 — 행 경계에서 잘린 표도 형식이 맞아, 짧은 읽기를 막지 않으면 맡은 일이 말없이 빠진다.
        iid, _action = parse_issue_path(u.path)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_plain(400, f"본문이 끊겼다: {len(data)}/{length}B"
                                  " — 저장되지 않았다")
            return
        code, text = issues.handle_secretary_ledger_api(
            iid, data.decode("utf-8", "replace"), day=urllib.parse.parse_qs(u.query).get("day") == ["1"])
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_milestone(self, u, length):
        """POST /issues/<id>/milestone — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # handoff 와 같은 계약(헤더 토큰·raw markdown 본문·짧은 읽기
        # 400 — 잘린 이정표가 '갱신됨'과 함께 본문에 남으면 안 된다).
        iid, _action = parse_issue_path(u.path)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_plain(400, f"본문이 끊겼다: {len(data)}/{length}B"
                                  " — 저장되지 않았다")
            return
        code, text = issues.handle_milestone_api(
            iid, data.decode("utf-8", "replace"))
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_pan(self, u, length):
        """POST /issues/<id>/pan?k=<판> — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # milestone 과 같은 계약(헤더 토큰·raw 본문·짧은 읽기 400 — 잘린 상태 값이 적히면 안 된다).
        iid, _action = parse_issue_path(u.path)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_plain(400, f"본문이 끊겼다: {len(data)}/{length}B"
                                  " — 저장되지 않았다")
            return
        qs = urllib.parse.parse_qs(u.query)
        code, text = pan_ledger.handle_api(
            iid, (qs.get("k") or [""])[0], data.decode("utf-8", "replace"))
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_dispose(self, u, length):
        """POST /issues/<id>/dispose — 판 밖 위임 처분(이슈 #1963). 헤더 토큰은 표가 이미 쟀다(`_run_post_route`).
        본문은 urlencoded 폼이다. 호출 세션은 출처 머리(`X-Watchdog-Session`)로 받는다 — 정책 검사의 신원 근거다."""
        iid, _action = parse_issue_path(u.path)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_plain(400, f"본문이 끊겼다: {len(data)}/{length}B — 처분하지 않았다")
            return
        form = urllib.parse.parse_qs(data.decode("utf-8", "replace"), keep_blank_values=True)
        code, text = disposition.handle_api(iid, form, self._req_src()[2])
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_approve(self, u, length):
        """POST /issues/<id>/approve — 이슈 조정자 자가 승인(이슈 #1963 판 3). `_post_dispose` 와 같은 계약이다 — 헤더
        토큰은 표가 이미 쟀고, 호출 세션은 출처 머리(`X-Watchdog-Session`)로 받아 조정자 칸과 견준다."""
        iid, _action = parse_issue_path(u.path)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_plain(400, f"본문이 끊겼다: {len(data)}/{length}B — 승인하지 않았다")
            return
        form = urllib.parse.parse_qs(data.decode("utf-8", "replace"), keep_blank_values=True)
        code, text = disposition.handle_approve_api(iid, form, self._req_src()[2])
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _read_form(self, length, cut_body):
        """JSON API 라우트의 urlencode 폼 본문 → `parse_qs` 사전(빈 값 포함 — `tags=` 가 태그를 비운다).

        짧게 읽혔으면 400 을 `cut_body`(그 라우트의 JSON 글)로 내고 None 이다 — 잘린 필드 값이 저장되면
        안 된다(리포트 업로드와 같은 얼굴). 빈 본문의 사전도 `{}` 라 거짓이니 부르는 쪽은 `is None` 으로
        가른다. 오류 글의 모양은 라우트마다 다르다(`/api/issues/` 는 `error`, `/api/steward/` 는 `msg`)."""
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_json(400, cut_body)
            return None
        return urllib.parse.parse_qs(data.decode("utf-8", "replace"),
                                     keep_blank_values=True)

    def _post_customer(self, u, length):
        """POST /customers/… — 폼 필드 토큰. 나머지는 `customer_edit.post` 가 정한다."""
        form = self._read_form(length, json.dumps({"ok": False, "why": "글이 끊겨 왔다. 다시 누른다"}, ensure_ascii=False))
        if form is None:
            return
        go = ""
        if auth.form_ok((form.get("token") or [""])[0]):
            code, body, go = customer_edit.post(u.path, form)
        else:
            code, body = 403, json.dumps({"ok": False, "why": "토큰 불일치"}, ensure_ascii=False)
        if go:
            code = 302
            self.send_response(code)
            self.send_header("Location", ui.url(go))
            self.end_headers()
        else:
            self._send_json(code, body)
        _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_api_secret_take(self, u, length):
        """POST /api/secret/take — `bin/secret-run` 이 명령에 넣을 값을 받아 간다(이슈 #20726). 헤더 토큰은 표가 이미 쟀다.
        폼 칸은 `issue`·`name`·`cmd`(명령의 첫 낱말). 사외 길에서는 없는 주소다. 감사 줄에는 경로만 남는다."""
        form = self._read_form(length, '{"error": "본문이 끊겼다"}')
        if form is None:
            return
        iid, name, cmd = ((form.get(k) or [""])[0] for k in ("issue", "name", "cmd"))
        if config.request_is_relay():
            code, obj = 404, {"error": "모르는 주소다"}
        elif self.headers.get("X-Watchdog-Src") != "cli:secret-run":
            code, obj = 403, {"error": "값은 secret-run 만 꺼낸다"}
        elif not re.fullmatch(r"[0-9]{1,12}", iid):
            code, obj = 400, {"error": "이슈 번호가 아니다"}
        else:
            code, obj = self._secret_take(int(iid), name, cmd)
        _log("POST", u.path, True, code)
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))

    def _secret_take(self, iid, name, cmd):
        import secretask    # 함수 안 — 이 길만 쓴다
        try:
            conn = tracker.connect()
            try:
                return secretask.take(conn, iid, name, cmd)
            finally:
                conn.close()
        except (OSError, sqlite3.Error) as e:
            print(f"[console] 비밀값 꺼내기: {type(e).__name__}", file=sys.stderr, flush=True)
            return 500, {"error": "값을 꺼내지 못했다 — 다시 한다"}

    def _post_api_issue(self, u, length):
        """POST /api/issues/<id> — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # JSON API 부분 갱신(이슈 #189 6항, bin/issue set) — 헤더 토큰
        # (soft op 관례), 본문은 폼 인코딩(CLI urlencode), 응답 JSON.
        rest = u.path[len("/api/issues/"):]
        num, _slash, tail = rest.partition("/")
        if tail == "keep-session" and num.isdecimal():
            # 살려 둠(이슈 #1159, 열린 결정 4) — `bin/issue-close --keep-session` 이 부른다. 본문 없음, bg 는 쿼리.
            q = urllib.parse.parse_qs(u.query)
            code, obj = issues.handle_keep_session_api(int(num), (q.get("bg") or [""])[0])
            _log("POST", self.path, True, code)
            self._send_json(code, json.dumps(obj, ensure_ascii=False))
            return
        if tail == "relay" and num.isdecimal():
            # 이어달리기(이슈 #1159 Task 12, 열린 결정 5) — handoff-relay 가 `bin/relay-guard relay` 로 부른다. 본문은 폼.
            # 0 은 「묶인 이슈 없음」이다(`issues.handle_relay_issue_api`).
            form = self._read_form(length, '{"error": "본문이 끊겼다"}')
            if form is None:
                return
            # API 세션의 상자에서 오면 옛 세션의 id 는 중계가 질의에 채운 것이다 — 본문은 상자가 쓴다(이슈 #20643)
            form.update({k: v for k, v in urllib.parse.parse_qs(u.query).items() if k == "old_id8"})
            code, obj = issues.handle_relay_issue_api(int(num), form)
            _log("POST", self.path, True, code)
            self._send_json(code, json.dumps(obj, ensure_ascii=False))
            return
        if not rest.isdecimal():
            _log("POST", self.path, True, 404)
            self._send_json(404, '{"error": "잘못된 경로"}')
            return
        form = self._read_form(length, '{"error": "본문이 끊겼다"}')
        if form is None:
            return
        code, text = issues.handle_api_update(int(rest), form)
        _log("POST", self.path, True, code)
        self._send_json(code, text)

    def _post_team_sync(self, u, length):
        """POST /team/sync — 「지금 맞추기」(이슈 #2294 판 C 3.7). 헤더 토큰은 표가 이미 쟀다. 본문은 읽고 버린다."""
        if length:
            self.rfile.read(length)
        teamsync.request_sync()
        _log("POST", self.path, True, 200)
        self._send_json(200, '{"ok": true}')

    def _post_api_field_start(self, u, length):
        """POST /api/field/start — 기술지원 시작(이슈 #2022). 헤더 토큰은 표가 이미 쟀다. 본문은 폼 또는 JSON(`site`·
        `date`·`repo`), 응답 JSON(`fieldstart.handle_api`)."""
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_json(400, '{"ok": false, "error": "본문이 끊겼다"}')
            return
        code, obj = fieldstart.handle_api(data, self.headers.get("Content-Type", ""))
        if obj.get("launched"):
            invalidate_agents()
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_field_start(self, u, length):
        """POST /field/start — 기술지원 시작 화면 폼(이슈 #2022). 토큰은 폼 필드라 여기서 잰다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        tok_hdr = bool(self.headers.get("X-Watchdog-Token"))
        if not auth.form_ok((form.get("token") or [""])[0]):
            _log("POST", self.path, tok_hdr, 403)
            self._send(403, _page("토큰 불일치", active="/issues"))
            return
        code, body, loc = fieldstart.handle_form(form)
        invalidate_agents()
        _log("POST", self.path, tok_hdr, code)
        if loc:
            self.send_response(302)
            self.send_header("Location", loc)
            self.end_headers()
            return
        self._send(code, body)

    def _post_api_connect_start(self, u, length):
        """POST /api/connect/start — 내 도구 이어 붙이기 시작(이슈 #20434 판 4). 헤더 토큰은 표가 이미 쟀다. 본문은 폼 또는 JSON(`folder`),
        응답 JSON(`connectstart.handle_api`)."""
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_json(400, '{"ok": false, "error": "본문이 끊겼다"}')
            return
        code, obj = connectstart.handle_api(data, self.headers.get("Content-Type", ""))
        if obj.get("launched"):
            invalidate_agents()
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_connect_start(self, u, length):
        """POST /settings/connect — 설정 「내 도구 잇기」 카드 폼(이슈 #20434 판 4). 토큰은 폼 필드라 여기서 잰다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        tok_hdr = bool(self.headers.get("X-Watchdog-Token"))
        if not auth.form_ok((form.get("token") or [""])[0]):
            _log("POST", self.path, tok_hdr, 403)
            self._send(403, _page("토큰 불일치", active="/settings"))
            return
        code, body, loc = connectstart.handle_form(form)
        invalidate_agents()
        _log("POST", self.path, tok_hdr, code)
        if loc:
            self.send_response(302)
            self.send_header("Location", loc)
            self.end_headers()
            return
        self._send(code, body)

    def _post_api_secretary_start(self, u, length):
        """POST /api/secretary/start — 조수 시작(이슈 #20111). 헤더 토큰은 표가 이미 쟀다. 본문은 비었거나 폼 칸 `repo`
        이거나 JSON `{"repo"}` 다(#20243, `secretary_repo`) — 칸이 없으면 기본 조수다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        try:
            repo = secretary_repo(raw, self.headers.get("Content-Type", ""))
        except ValueError as e:
            code, obj = 400, {"ok": False, "error": str(e)}
        else:
            code, obj = secretary.handle_api(repo)
        if obj.get("launched"):
            invalidate_agents()
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_secretary_chat_op(self, u, length):
        """POST /secretary/<조수>/give·pass — 토큰은 폼 필드라 여기서 잰다(`_post_sessionchat_op` 와 같은 꼴)."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, obj = 403, {"error": "토큰 불일치"}
        else:
            sec, op = is_secretary_chat_op(u.path)
            code, obj = secretary_chat_op(sec, op, form)
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                         "application/json; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_secretary_start(self, u, length):
        """POST /secretary/start — 조수 시작 화면 폼(이슈 #20111). 토큰은 폼 필드라 여기서 잰다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        tok_hdr = bool(self.headers.get("X-Watchdog-Token"))
        want_json = "application/json" in (self.headers.get("Accept") or "")     # 창의 빈 꼴 시작 단추(#20243)
        if not auth.form_ok((urllib.parse.parse_qs(raw).get("token") or [""])[0]):
            _log("POST", self.path, tok_hdr, 403)
            if want_json:
                self._send_bytes(403, json.dumps({"ok": False, "error": "토큰 불일치"}, ensure_ascii=False).encode(),
                                 "application/json; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
                return
            self._send(403, _page("토큰 불일치", active="/issues"))
            return
        issue = (urllib.parse.parse_qs(raw).get("issue") or [""])[0]        # 꺼진 조수 대화의 「조수 시작」(이슈 #20914) — 그 이슈에 띄운다
        code, body, loc = secretary.handle_form(secretary_repo(raw), iid=(int(issue) if re.fullmatch("[0-9]{1,12}", issue) else 0) if issue else None,
                                                want_json=want_json)
        invalidate_agents()
        _log("POST", self.path, tok_hdr, code)
        if want_json:
            self._send_bytes(code, body.encode(), "application/json; charset=utf-8",
                             (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
            return
        if loc:
            self.send_response(302)
            self.send_header("Location", loc)
            self.end_headers()
            return
        self._send(code, body)

    def _post_api_notify(self, u, length):
        """POST /api/notify — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`). 폼 칸은 `title`(필수)·
        `body`·`url`·`prio`(정수, 기본 3 — 1~5 밖은 가까운 끝으로 붙인다; 옛 `bin/notify` 가 정수를 그대로
        넘기던 것을 거절해 알림을 잃지 않게)다. 정수가 아니면 400. `kind` 는 세션 리포트 갈래(이슈 #1236) —
        `done`(완료 리포트 `report_done`)·`ask`(확인 요청 `report_ask`)·빈 값(`other`)·`alert`(종류 `other` + 갈래 `alert`, 이상 — 결정 20415.6), 그 밖은 400. `issue` 는 양의
        정수나 빈 값이고 그 밖은 400 이다 — 비면 제목 머리의 `#N`(`notify.issue_from_title`)을 이슈로 읽어 같은
        이슈의 결정 알림과 몰림으로 묶인다(팀 모드는 예전처럼 `other`·이슈 없음 — `notify.cli_target`). 출처 헤더는 다른 API 처럼 로그에만 쓰고 알림에 싣지 않는다.
        짝 기록 헤더(`X-Watchdog-Src-Mid`, 이슈 #20161 판 2)만은 원장 `refs` 의 `src_mid` 로 싣는다 — 어느 글에 한 답인지의 기록이다(읽던 「내 요청」 화면은 이슈 #20558 로 걷혀 지금 이 칸을 읽는 화면은 없다)."""
        form = self._read_form(length, '{"error": "본문이 끊겼다"}')
        if form is None:
            return

        def field(name, default=""):
            return (form.get(name) or [default])[0]

        title = field("title").strip()
        prio_raw = field("prio", "3").strip()
        digits = prio_raw[1:] if prio_raw[:1] in ("-", "+") else prio_raw
        kind_key = field("kind").strip()
        kind = notify.CLI_KINDS.get(kind_key) or (notify.CLI_KINDS[""] if kind_key in notify.CLI_LANES else None)
        issue_raw = field("issue").strip()
        if not title:
            code, obj = 400, {"error": "제목이 없다"}
        elif not (digits.isascii() and digits.isdigit()):
            code, obj = 400, {"error": "prio 는 정수다"}
        elif kind is None:
            code, obj = 400, {"error": "kind 는 done·ask·alert 가운데 하나다"}
        elif issue_raw and not (issue_raw.isascii() and issue_raw.isdigit() and int(issue_raw) > 0):
            code, obj = 400, {"error": "issue 는 양의 정수다"}
        else:
            try:
                kind, issue_id = notify.cli_target(kind_key, int(issue_raw or 0), title)
                body = field("body")
                if kind == "report_done" and issue_id:
                    body = self._report_done_body(issue_id, body)
                mid = tracker.src_mid_now()
                notify.emit(kind, title, body=body, url=field("url"),
                            prio=min(5, max(1, int(prio_raw))), issue_id=issue_id,
                            refs={"src_mid": mid} if mid else None, lane=notify.cli_lane(kind_key))
                code, obj = 200, {"ok": True}
            except Exception as e:  # noqa: BLE001 — `/api/` 는 오류도 JSON 이다
                traceback.print_exc()
                code, obj = 500, {"error": f"알리지 못했다: {e.__class__.__name__}"}
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    @staticmethod
    def _report_done_body(issue_id, body):
        """완료 리포트 알림 본문 머리에 세 줄 카드(합격선·판정·할 일, 이슈 #1478)를 붙인다 — 보낸 본문은 그 아래 한
        줄로 남는다. 카드를 못 만들면 보낸 본문 그대로다(알림이 카드 때문에 실패하면 안 된다).
        처음 이슈의 리포트이고 그 말고 막는 것이 남은 일이면 맨 앞에 「일 아직 — 막는 것 #M. 일이 끝나면 따로 알린다.」 한 줄을
        더 붙인다(이슈 #20134 판 B 판단 48 — 구성원 리포트에는 안 붙는다. 일 계산이 터지면 그 줄만 빠진다)."""
        try:
            conn = tracker.connect()
            try:
                out = todos.with_card(conn, issue_id, body)
                try:
                    wk = workspan.work_of(conn, issue_id)
                    first = wk and wk.get("first", {}).get("id") == issue_id     # 처음 이슈 리포트만(판단 48)
                    line = workspan.pending_line(wk, issue_id) if first else ""
                except Exception:  # noqa: BLE001 — 일 층 하나가 리포트 알림을 막으면 안 된다
                    traceback.print_exc()
                    line = ""
                return f"{line}\n{out}" if line else out
            finally:
                conn.close()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            return body

    def _perm_db(self, fn, *args):
        """권한 요청 한 건을 DB 하나로 처리한다 → `fn(conn, *args)` 의 값. 예외는 부르는 쪽이 접는다."""
        conn = tracker.connect()
        try:
            return fn(conn, *args)
        finally:
            conn.close()

    def _post_api_perm(self, u, length):
        """POST /api/perm — 권한 요청 만들기(이슈 #1992). 헤더 토큰은 표가 이미 쟀다. 본문은 훅 입력 JSON, 응답은
        `{"id","key","expires_at","ttl_sec","notified","wait"}` — 키는 이 응답에만 실린다."""
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            code, obj = 400, {"error": "본문이 끊겼다"}
        else:
            try:
                code, obj = self._perm_db(permask.api_create, data)
            except Exception as e:  # noqa: BLE001 — `/api/` 는 오류도 JSON 이다
                traceback.print_exc()
                code, obj = 500, {"error": f"만들지 못했다: {e.__class__.__name__}"}
        _log("POST", self.path, True, code)
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))

    def _post_api_perm_expire(self, u, length):
        """POST /api/perm/<id>/expire — 마감에 훅이 부른다. 응답 `{"state","reason"}`(답이 이미 있으면 그 답)."""
        rid = int(permask.API_EXPIRE_RE.fullmatch(u.path).group(1))
        try:
            code, obj = self._perm_db(permask.api_expire, rid)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            code, obj = 500, {"error": f"닫지 못했다: {e.__class__.__name__}"}
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_api_perm_terminal(self, u, length):
        """POST /api/perm/<id>/terminal — 훅이 그 도구 호출이 이미 끝난 것을 보고 부른다(이슈 #2112·#20020). 본문은 비거나 JSON
        `{"why"}` 다. 알림 없이 닫는다. 응답 `{"state","reason"}`(답이 이미 있으면 그 답)."""
        rid = int(permask.API_TERM_RE.fullmatch(u.path).group(1))
        raw = self.rfile.read(length) if length else b""
        try:
            code, obj = self._perm_db(permask.api_terminal, rid, raw)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            code, obj = 500, {"error": f"닫지 못했다: {e.__class__.__name__}"}
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _get_api_perm(self, u):
        """GET /api/perm/<id> — 훅이 3초마다 답을 읽고, 그것이 요청의 맥박이다(`permask.api_state`). 헤더 토큰을 여기서 잰다
        (GET 사슬의 `/api/` 관례). 아직 답이 없는 응답은 감사 로그에 안 적는다 — 권한 요청 하나가 3일까지 기다려 줄이 수만이 된다."""
        if not auth.header_ok(self.headers):
            _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 403)
            self._send_json(403, '{"error": "토큰 불일치"}')
            return
        m = permask.API_STATE_RE.fullmatch(u.path)
        if m is None:
            code, obj = 404, {"error": "잘못된 경로"}
        else:
            try:
                code, obj = self._perm_db(permask.api_state, int(m.group(1)))
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                code, obj = 500, {"error": f"읽지 못했다: {e.__class__.__name__}"}
        if code != 200 or obj.get("state") != "pending":
            _log("GET", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _send_perm_page(self, method, code, body):
        # 감사 줄을 응답보다 먼저 쓴다(다른 경로의 `_log` → `_send` 순서와 같다). 응답 뒤에 쓰면 응답을 받은 쪽이
        # 로그를 읽을 때 그 줄이 아직 없을 수 있다(이슈 #1997 — 시험이 30회 중 6회 그 틈에 걸렸다).
        _log(method, self.path, False, code)
        self._send_bytes(code, body.encode(), "text/html; charset=utf-8", permask.PAGE_HEADERS)

    def _get_perm_page(self, u):
        """GET /perm/<키> — 토큰 없이 연다(키가 자격). 화면은 셸 없는 단독 HTML 이라 공유 토큰이 실리지 않는다."""
        m = permask.PAGE_RE.fullmatch(u.path)
        if m is None:
            self._send_perm_page("GET", 404, permask.render_missing())
            return
        key = m.group(1)
        try:
            code, body = self._perm_db(lambda c: permask.view_page(c, key))
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            code, body = 500, permask.render_missing()
        self._send_perm_page("GET", code, body)

    def _post_perm_answer(self, u, length):
        """POST /perm/<키>/answer — 토큰 없이 받는다(키가 자격). 폼 칸 `decision`(allow|deny)·`reason`."""
        m = permask.ANSWER_RE.fullmatch(u.path)
        raw = self.rfile.read(length) if length else b""
        if m is None or len(raw) != length:
            self._send_perm_page("POST", 404 if m is None else 400, permask.render_missing())
            return
        form = urllib.parse.parse_qs(raw.decode("utf-8", "replace"))
        key = m.group(1)

        def first(name):
            return (form.get(name) or [""])[0]
        try:
            code, body = self._perm_db(lambda c: permask.answer_page(
                c, key, first("decision"), first("reason"), self.headers.get("User-Agent", "")))
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            code, body = 500, permask.render_missing()
        self._send_perm_page("POST", code, body)

    def _post_api_repos(self, u, length):
        """POST /api/repos/<동작> — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`). 동작은 `repos.handle_api`."""
        form = self._read_form(length, '{"error": "본문이 끊겼다"}')
        if form is None:
            return
        try:
            code, obj = repos.handle_api(u.path[len("/api/repos/"):], form)
        except Exception as e:  # noqa: BLE001 — `/api/` 는 오류도 JSON 이다
            traceback.print_exc()
            code, obj = 500, {"error": f"처리하지 못했다: {e.__class__.__name__}"}
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _tool_door_send(self, code, obj, extra):
        """바깥 도구 문의 답 한 건 — 성공·오류·413 모두 머리 셋(`tooldoor.HEADERS`)과 문이 준 덧붙임 머리(`Allow`·`Retry-After`)를 단다."""
        hdrs = dict(tooldoor.HEADERS)
        ctype = hdrs.pop("Content-Type")
        hdrs.update(extra or {})
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), ctype, tuple(hdrs.items()))

    def _tool_door(self, u, data, refuse=""):
        """문 요청 한 건 — 토큰 재기부터 끝점까지 `tooldoor.handle` 이 한다(표는 `tool` 행의 인증을 안 잰다). 감사 줄엔 경로와
        머리 유무만 남긴다 — 토큰 원문·질의·본문은 적지 않는다."""
        code, obj, extra = tooldoor.handle(self.command, u.path, self.headers, data, query=u.query, refuse=refuse)
        _log(self.command, u.path, bool(self.headers.get("Authorization")), code)
        self._tool_door_send(code, obj, extra)

    def _tool_door_get(self, u, q):
        """GET /api/tool/<v>/<끝> — 직접 답했으니 None(공통 `_send` 를 타지 않는다)."""
        self._tool_door(u, b"")
        return None

    def _get_issue_new(self, u, q):
        """GET /issues/new — 새 이슈 창 조각(이슈 #20485 판 2 3-1, 설계서 6절). 표 주소면 404, `frag=1` 이 아니면 302 `/issues#new`
        (북마크·JS 없는 길). 직접 답했으니 None."""
        if config.request_ticket():
            return 404, _not_found(u.path)
        if (q.get("frag") or [""])[0] != "1":
            self._redirect(newissue.NEW_HREF)
            return None
        code, html = newissue.frag(auth.page_token(), q)
        self._send_bytes(code, html.encode(), "text/html; charset=utf-8", (("Cache-Control", "no-store"),))
        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
        return None

    def _tool_door_post(self, u, length):
        """POST /api/tool/<v>/<끝> — 413 은 라우팅 앞에서 갈렸다. 본문이 끊겨 왔으면 400 `input`."""
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", u.path, bool(self.headers.get("Authorization")), 400)
            self._tool_door_send(400, {"v": tooldoor.API_VERSION, "error": "본문이 끊겼다", "code": tooldoor.ERRORS[400]}, {})
            return
        self._tool_door(u, data, getattr(self, "_tool_refuse", ""))

    def _app_door_send(self, code, obj, as_written=False):
        """앱 문의 답 한 건 — 머리 셋(`tooldoor.HEADERS`)을 달아 JSON 으로. `as_written` 이면 글 속 주소가 사외 길의 주소 바꿔 쓰기에 걸리지 않게
        적는다(`config.json_as_written` — 푼 값은 같다)."""
        hdrs = dict(tooldoor.HEADERS)
        ctype = hdrs.pop("Content-Type")
        text = json.dumps(obj, ensure_ascii=False)
        self._send_bytes(code, (config.json_as_written(text) if as_written else text).encode(), ctype, tuple(hdrs.items()))

    def _app_door_refused(self, u, length):
        """앱 문의 모르는 끝·틀린 토큰이면 본문을 담기 전에 답하고 True. 남은 본문은 답을 보낸 **뒤에** 조각으로 흘려버린다 — 안 읽은 채 닫으면
        RST 가 나가, 다 보낸 뒤에야 답을 읽는 폰이 401 대신 끊김을 본다(그러면 이 관제소를 죽은 것으로 못 친다)."""
        bad = appdoor.refusal(u.path, self.headers, tracker.connect)
        if bad is None:
            return False
        _log("POST", u.path, bool(self.headers.get("X-WD-App-Token")), bad[0])
        self._app_door_send(*bad)
        self.close_connection = True
        until = time.monotonic() + APP_DRAIN_SEC
        try:
            self.wfile.flush()
            self.connection.settimeout(APP_DRAIN_IDLE_SEC)
            while length > 0 and time.monotonic() < until:
                got = self.rfile.read1(min(65536, length))
                if not got:
                    break
                length -= len(got)
        except OSError:          # 시한이 지났거나 상대가 끊었다 — 답은 이미 나갔다
            pass
        return True

    def _app_door_read(self, u, read):
        """앱 문의 본문을 읽는다. 읽는 사이에 연결이 끊기면 499 한 줄만 남기고 닫는다 — 조각을 보내던 폰이 지하철에서 끊기는 것은
        흔한 일이라 콘솔 결함(500·traceback)으로 적지 않는다. 폰은 저장된 자리부터 이어 보낸다. 경로만 적는다(질의에 녹음 id 가 있다)."""
        try:
            return read()
        except OSError as e:
            self.close_connection = True
            _log("POST", u.path, bool(self.headers.get("X-WD-App-Token")), CLIENT_GONE_CODE)
            raise ClientGone(str(e)) from e

    def _app_door_post(self, u, length):
        """POST /api/app/<link|push|seen|marks|unlink|glance|rec/…|files/…> — 413 과 모르는 끝·사외 길의 `files/`·틀린 토큰은 라우팅 앞에서 갈렸다(`_app_door_refused`).
        토큰·코드는 `appdoor.handle` 이 한 번 더 잰다(그 사이 끊긴 폰). DB 가 잠겨 못 열면 503. 감사 줄엔 경로와
        상태만 남긴다(토큰·코드·본문은 적지 않는다)."""
        data = self._app_door_read(u, lambda: self.rfile.read(length)) if length else b""
        if len(data) != length:
            code, obj = 400, {"error": "input", "message": "본문이 끊겼다"}
        else:
            conn = None
            try:
                conn = tracker.connect()
                code, obj = appdoor.handle(conn, u.path, self.headers, data, query=u.query)
            except Exception as e:  # noqa: BLE001 — 문은 늘 JSON 으로 답한다
                code, obj = appdoor.error_for(e)
                if code == 500:
                    traceback.print_exc(file=sys.stderr)
            finally:
                if conn is not None:
                    conn.close()
        _log("POST", u.path, bool(self.headers.get("X-WD-App-Token")), code)
        self._app_door_send(code, obj)

    def _post_api_app_code(self, u, length):
        """POST /api/app/code — 화면 토큰은 표가 이미 쟀다(`_run_post_route`). 폰 잇기 코드 하나(60초, 한 번)를 준다."""
        _log("POST", u.path, True, 200)
        self._app_door_send(200, {"code": applink.new_code(), "ttl": applink.CODE_TTL})

    def _post_api_app_qr(self, u, length):
        """POST /api/app/qr — 화면 토큰은 표가 이미 쟀다. 폰을 QR 로 잇는 코드·그림 한 벌(코드는 60초, 한 번)이나 못 잇는 까닭(409)을 준다.
        QR 글과 코드는 이 답에만 실린다 — `_log` 에는 경로와 상태만 남기고 답은 적지 않는다(`no-store` 머리는 `_app_door_send`)."""
        conn = None
        try:
            conn = tracker.connect()
            code, obj = applink.qr_answer(conn)
        except Exception as e:  # noqa: BLE001 — 문은 늘 JSON 으로 답한다
            code, obj = appdoor.error_for(e)
            if code == 500:
                traceback.print_exc(file=sys.stderr)
        finally:
            if conn is not None:
                conn.close()
        _log("POST", u.path, True, code)
        self._app_door_send(code, obj, as_written=True)      # `url` 은 사람이 폰에 옮겨 적는 이 콘솔의 직접 주소다 — 도메인으로 열어도 그대로

    def _post_api_app_test(self, u, length):
        """POST /api/app/test `{"id": n}` — 그 폰 하나에 시험 알림을 보내고 결과를 준다(`appdirect.test`). 화면 토큰은 표가 이미 쟀다."""
        self._app_test_answer(u, length, appdirect.test)

    def _post_api_app_test_got(self, u, length):
        """POST /api/app/test/got `{"id": n}` — 그 폰이 마지막으로 받았다고 알린 때 `{"got"}`. 화면이 1초마다 묻는다."""
        self._app_test_answer(u, length, lambda conn, pid: {"got": appdirect.got(conn, pid)})

    def _app_test_answer(self, u, length, ask):
        """본문의 폰 번호로 `ask(conn, 번호)` 를 부른 답. 번호가 정수가 아니면 400, 없는 폰이면 404. 감사 줄에는 경로와 상태만 남긴다."""
        raw = self.rfile.read(length) if length else b""
        try:
            pid = json.loads(raw.decode("utf-8"))["id"]
        except (ValueError, KeyError, TypeError, RecursionError):
            pid = None
        conn = None
        if type(pid) is not int:
            code, obj = 400, {"error": "input", "message": "폰 번호가 없다"}
        else:
            try:
                conn = tracker.connect()
                code, obj = 200, ask(conn, pid)
            except KeyError:
                code, obj = 404, {"error": "phone", "message": "그런 폰이 없다"}
            except Exception as e:  # noqa: BLE001 — 문은 늘 JSON 으로 답한다
                code, obj = appdoor.error_for(e)
                if code == 500:
                    traceback.print_exc(file=sys.stderr)
            finally:
                if conn is not None:
                    conn.close()
        _log("POST", u.path, True, code)
        self._app_door_send(code, obj)

    def _post_app_direct(self, u, length):
        """POST /settings/app/direct — 「폰 앱」 카드의 바로 보내기 조작(이슈 #20775). 토큰은 본문 필드라 여기서 잰다. 할 수 없는 일(`Refused`)과
        모르는 `act` 도 카드로 돌아온다 — 까닭(사본·키 없음)은 카드가 말한다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code = 403
            self._send(code, _page("토큰 불일치", active="/settings"))
        else:
            code = 303
            run = {"on": appdirect.turn_on, "off": appdirect.turn_off, "new-key": appdirect.new_key,
                   "fallback-on": lambda c: appdirect.set_fallback(c, True),
                   "fallback-off": lambda c: appdirect.set_fallback(c, False)}.get((form.get("act") or [""])[0])
            if run is not None:
                conn = tracker.connect()
                try:
                    run(conn)
                    appdirect.note_fail(conn, "")
                except appdirect.Refused as e:
                    print(f"[app] 바로 보내기: {e.args[0]}", file=sys.stderr)
                    if not appdirect.is_copy():      # 사본은 카드가 늘 말한다
                        appdirect.note_fail(conn, e.args[0])
                finally:
                    conn.close()
            self.send_response(303)
            self.send_header("Location", app_view.BACK)
            self.end_headers()
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_api_tooltoken(self, u, length):
        """POST /api/tooltoken/<add|list|off|phone> — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`). 원문 토큰은 `add` 의 201 답에만 실린다 —
        `_log` 에는 경로만 남기고 본문·답은 적지 않는다."""
        form = self._read_form(length, '{"error": "본문이 끊겼다"}')
        if form is None:
            return
        action = u.path[len("/api/tooltoken/"):]
        one = lambda k: (form.get(k) or [""])[0].strip()   # noqa: E731
        conn = None
        try:
            conn = tracker.connect()
            if action == "add":
                try:
                    phone = one("phone") or "off"
                    raw = tooltoken.add(conn, one("name"), one("scope"), phone)
                    code, obj = 201, {"name": one("name"), "scope": one("scope"), "phone": phone, "token": raw}
                except ValueError as e:
                    code, obj = 400, {"error": str(e)}
            elif action == "list":
                code, obj = 200, {"tools": tooltoken.rows(conn)}
            elif action == "off":
                if tooltoken.off(conn, one("name")):
                    code, obj = 200, {"name": one("name"), "off": True}
                else:
                    code, obj = 404, {"error": f"켜진 도구가 없다: {one('name')}"}
            elif action == "phone":
                try:
                    if tooltoken.set_phone(conn, one("name"), one("phone")):
                        code, obj = 200, {"name": one("name"), "phone": one("phone")}
                    else:
                        code, obj = 404, {"error": f"켜진 도구가 없다: {one('name')}"}
                except ValueError as e:
                    code, obj = 400, {"error": str(e)}
            else:
                code, obj = 404, {"error": "모르는 동작이다"}
        except Exception as e:  # noqa: BLE001 — `/api/` 는 오류도 JSON 이다
            traceback.print_exc()
            code, obj = 500, {"error": f"처리하지 못했다: {e.__class__.__name__}"}
        finally:
            if conn is not None:
                conn.close()
        _log("POST", u.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_api_show(self, u, length):
        """POST /api/show/<동작> — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`). 동작은 `showreg.handle_api`."""
        form = self._read_form(length, '{"error": "본문이 끊겼다"}')
        if form is None:
            return
        try:
            code, obj = showreg.handle_api(u.path[len("/api/show/"):], form,
                                           (self.headers.get("X-Watchdog-Session") or "").strip(),
                                           self.headers.get(config.PC_HEADER) or "")
        except Exception as e:  # noqa: BLE001 — `/api/` 는 오류도 JSON 이다
            traceback.print_exc()
            code, obj = 500, {"error": f"처리하지 못했다: {e.__class__.__name__}"}
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_api_pcs(self, u, length):
        """POST /api/pcs/<동작> — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`). 동작은 `pcs.handle_api`."""
        form = self._read_form(length, '{"error": "본문이 끊겼다"}')
        if form is None:
            return
        try:
            code, obj = pcs.handle_api(u.path[len("/api/pcs/"):], form,
                                       (self.headers.get("X-Watchdog-Session") or "").strip(), now=time.time())
        except Exception as e:  # noqa: BLE001 — `/api/` 는 오류도 JSON 이다
            traceback.print_exc()
            code, obj = 500, {"error": f"처리하지 못했다: {e.__class__.__name__}"}
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_api_gather(self, u, length):
        """POST /api/gather/<action> — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`). 동작은 `mergehome.handle_api`."""
        form = self._read_form(length, '{"error": "본문이 끊겼다"}')
        if form is None:
            return
        try:
            code, obj = mergehome.handle_api(u.path[len("/api/gather/"):], form, (self.headers.get(config.PC_HEADER) or "").strip())
        except Exception as e:  # noqa: BLE001 — `/api/` 는 오류도 JSON 이다
            traceback.print_exc()
            code, obj = 500, {"error": f"처리하지 못했다: {e.__class__.__name__}"}
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_api_guard(self, u, length):
        """POST /api/guard/relay — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        if u.path != "/api/guard/relay":
            _log("POST", self.path, True, 404)
            self._send_json(404, '{"error": "잘못된 경로"}')
            return
        q = urllib.parse.parse_qs(u.query)
        code, obj = issues.handle_relay_api((q.get("phase") or [""])[0],
                                            (q.get("caller") or [""])[0],
                                            (q.get("new") or [""])[0],
                                            (q.get("ledger") or [""])[0])
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_api_coord(self, u, length):
        """POST /api/coord/<동작> — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`). 조정자에게 글을
        넣거나 깨우는 일은 콘솔 안에서만 돈다(이슈 #841 spec 8절, #746) — 콘솔 밖 프로세스가 이
        라우트로 부탁한다.

        deliver — 못 보낸 조각 사건을 배달 스레드로 보낸다(머지 워커·감시 tick 의 `coord.poke`).
        call — 콘솔 밖 자동 발사의 조정 이슈 호출(`coord.call_via_console`)을 여기서 돌린다.
        launch — 조각 이슈 하나를 원장으로 판정해 띄운다(`bin/coord-launch`, 쿼리 `frag`).
        handover — 조정자 세대 교체(`bin/coord-handover`, 쿼리 `model`·`effort` — 비면 물려받는다)."""
        action = u.path[len("/api/coord/"):]
        q = urllib.parse.parse_qs(u.query)
        # 호출 세션 — 원시 헤더가 아니라 꼴 검사된 출처(`_post_spawn` 관례). 현재 조정자만 부를 수
        # 있는 동작(이 접두에 갈래로 더해지는 launch·handover)의 권한 판정에 쓴다.
        caller = self._req_src()[2]
        if action == "deliver":
            coord.deliver_async()
            code, obj = 202, {"ok": True, "msg": "queued"}
        elif action == "call":
            code, obj = issues.handle_coord_call_api(
                (q.get("iid") or [""])[0], (q.get("who") or [""])[0],
                (q.get("model") or [""])[0], (q.get("effort") or [""])[0])
            # 새 세대가 떴을 수 있다 — 캐시가 새 세션을 가리면 사람이 한 번 더 부른다(spawn 과 같다).
            invalidate_agents()
        elif action == "launch":
            frag = (q.get("frag") or [""])[0]
            # 아스키 숫자 아홉 자리까지 — `isdecimal()` 은 길이를 안 봐서 4300자리 넘는 숫자가 `int()` 에서
            # ValueError 로 500 이 된다(`parse_issue_path` 가 적어 둔 그 함정).
            code, obj = ((400, {"ok": False, "msg": "frag 가 번호가 아니다"})
                         if not re.fullmatch(r"[0-9]{1,9}", frag)
                         else issues.handle_coord_launch_api(int(frag), caller))
            # 조각 세션이 떴을 수 있다 — `call` 과 같은 이유다.
            invalidate_agents()
        elif action == "handover":
            try:
                c = tracker.connect()
                try:
                    code, msg = coord.handover(c, caller, model=(q.get("model") or [""])[0],
                                               effort=(q.get("effort") or [""])[0])
                finally:
                    c.close()
            except Exception as e:  # noqa: BLE001 — `/api/` 는 오류도 JSON 이다(HTML 「내부 오류」 아님)
                traceback.print_exc()
                code, msg = 500, (f"교체 중 오류 — {e.__class__.__name__}: {e} (새 세대가 떴는지 "
                                  "시스템 탭에서 확인하라)")
            obj = {"ok": code == 200, "msg": msg}
            # 새 세대가 떴을 수 있다 — `call` 과 같은 이유다.
            invalidate_agents()
        else:
            code, obj = 404, {"ok": False, "msg": f"모르는 동작이다: {action}"}
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_api_steward(self, u, length):
        """POST /api/steward/<행동> — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`). 정책·실행권·출처
        심기는 전부 `steward.act` 가 한다(이슈 #914 spec 4.2·5.4) — 이 메서드는 폼을 풀어 넘기고 JSON 으로
        돌려줄 뿐이고, 출처 `steward` 를 스스로 심지 않는다: 헤더로는 `cli` 까지만 만들어지고(`_req_src`)
        `act` 가 검사를 통과시킨 뒤에야 `steward` 가 된다.

        행동은 `sheet`(읽기)와 행동 일곱·`done`(`steward.ROUTE_ACTIONS`)이다. 거절은 409 이고 모르는
        행동은 404 다."""
        action = u.path[len("/api/steward/"):]
        if action not in steward.ROUTE_ACTIONS:
            # `act` 에 안 넘긴다 — 넘기면 요청이 실은 날 이름이 거절 줄로 이슈 로그에 남는다.
            _log("POST", self.path, True, 404)
            self._send_json(404, json.dumps({"ok": False, "msg": f"모르는 동작이다: {action}"},
                                            ensure_ascii=False))
            return
        form = self._read_form(
            length, json.dumps({"ok": False, "msg": "본문이 끊겼다"}, ensure_ascii=False))
        if form is None:
            return
        args = {k: v[0] for k, v in form.items()}
        # 살아 있는 세션 조회(`claude agents`, ssh)는 sheet 만 한다 — 지도의 「세션 살아 있음」 칸의 재료다.
        # 조회가 실패해도 None 으로 접혀(`issues._launch_agents`) 지도가 그 칸만 비운다.
        agents = issues._launch_agents() if action == "sheet" else None
        try:
            c = tracker.connect()
            try:
                code, obj = steward.act(c, action, args, agents=agents)
            finally:
                c.close()
        except Exception as e:  # noqa: BLE001 — `/api/` 는 오류도 JSON 이다(HTML 「내부 오류」 아님)
            traceback.print_exc()
            msg = f"이슈 정리자 처리 중 오류 — {e.__class__.__name__}: {e}"
            if action != "sheet":
                # 효과 행동은 쓰기가 여러 번 커밋된다(병합은 새 이슈를 만든 뒤 원본을 닫는다) —
                # `issues.handle_merge_api` 처럼 반만 반영됐을 수 있다고 말한다.
                msg += " — 일부만 반영됐을 수 있다, 관제소 이슈 목록에서 확인해라"
            code, obj = 500, {"ok": False, "msg": msg}
        if action == "launch":
            # 세션이 떴을 수 있다 — 캐시가 새 세션을 가리면 사람이 한 번 더 누른다
            # (`_post_api_coord` 의 call 과 같은 이유). 거절·오류여도 부른다(싼 캐시 비우기다).
            invalidate_agents()
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_merge_request(self, u, length):
        """POST /issues/<id>/merge-request — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # close API 와 같은 계약 — 헤더 토큰·쿼리 파라미터·평문 응답.
        iid, _action = parse_issue_path(u.path)
        q = urllib.parse.parse_qs(u.query)
        code, text = merge_queue.handle_request_api(
            iid, (q.get("branch") or [""])[0],
            (q.get("green") or [""])[0],
            (q.get("repo") or [""])[0],
            # 충돌 예측 갈래(이슈 #1539) — 빈 값이 기본(예측하고 충돌이면 막는다). 값 검증은 핸들러가 한다.
            mode=(q.get("mode") or [""])[0],
            # 이 머지가 끝내는 판 번호(이슈 #1779, `--pan`) — 빈 값이 기본. 값 검증은 핸들러가 한다.
            pan=(q.get("pan") or [""])[0], told_pc=self.headers.get(config.PC_HEADER) or "")
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_merge_bump(self, u, length):
        """POST /api/merge/<id>/bump — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`). 「누가」는 `do_POST` 가 심은
        출처(`cli:merge-bump`·세션 id8)를 `merge_queue._bump_who` 가 읽는다."""
        rid = int(MERGE_BUMP_RE.fullmatch(u.path).group(1))
        code, text = merge_queue.handle_bump_api(rid)
        _log("POST", self.path, True, code)
        self._send_json(code, text)

    def _post_owner_hint(self, u, length):
        """POST /issues/<id>/owner-hint — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # 분류 제안 쓰기(이슈 #200) — merge-request 와 같은 계약
        # (헤더 토큰·쿼리 파라미터·본문 없음). 폼 파싱 전에 갈라진다 —
        # 폼 갈래로 새면 동작 표의 ISSUE_FORM_REFUSED 가 400 으로 막는다.
        iid, _action = parse_issue_path(u.path)
        q = urllib.parse.parse_qs(u.query)
        code, text = issues.handle_owner_hint_api(
            iid, (q.get("why") or [""])[0])
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_commits(self, u, length):
        """POST /issues/<id>/commits — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # merge-request 와 같은 계약(헤더 토큰·평문 응답)인데 본문이
        # 있다 — 브리프 업로드처럼 짧은 읽기는 400 이다(잘린 git log
        # 를 '등록됨' 으로 받으면 목록이 조용히 반만 찬다).
        iid, _action = parse_issue_path(u.path)
        q = urllib.parse.parse_qs(u.query)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_plain(400, f"본문이 끊겼다: {len(data)}/{length}B"
                                  " — 저장되지 않았다")
            return
        code, text = commits.handle_api(
            iid, data.decode("utf-8", "replace"),
            branch=(q.get("branch") or [""])[0],
            source=(q.get("source") or ["cli"])[0],
            gh_repo=(q.get("gh") or [""])[0])
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_brief(self, u, length):
        """POST /projects/<key>/brief — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # 리포트 업로드와 같은 계약: 폼 파싱 전 raw 분기 + 헤더 토큰 +
        # 짧은 읽기 400(잘린 브리프가 '갱신됨' URL 과 함께 남으면 안 된다).
        key, _action = projects.parse_project_path(u.path)
        note = (urllib.parse.parse_qs(u.query).get("note") or [""])[0]
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_plain(400, f"본문이 끊겼다: {len(data)}/{length}B"
                                  " — 저장되지 않았다")
            return
        code, text = projects.handle_brief_raw(key, data, note=note)
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _post_issue_new(self, u, length):
        """POST /issues/new — 새 이슈(이슈 #2344 판 3). 본문 꼴로 가른다: multipart 는 새 이슈 판의 한 번 길
        (`newissue.handle_post` — 글·첨부·띄우기, `fmt=json` 이면 JSON), 그 밖(urlencoded)은 빠른등록 폼·CLI `bin/issue-new`
        의 종전 길(`issues.handle_create`)이 바이트 그대로 받는다. 토큰은 두 꼴 다 폼 필드 `token` 이라 여기서 잰다. 출처
        (`web`·`cli`)는 `do_POST` 가 이미 심었다. urlencoded 의 413 은 라우팅 앞 `post_max_bytes` 가 종전 폼 상한으로 갈랐다."""
        ct = self.headers.get("Content-Type", "")
        tok_hdr = bool(self.headers.get("X-Watchdog-Token"))
        if not is_multipart(ct):
            # 종전 길 — 옛 사슬(`/issues/` 갈래)과 같은 읽기·403·302
            raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
            form = urllib.parse.parse_qs(raw)
            if not auth.form_ok((form.get("token") or [""])[0]):
                code, body, loc = 403, _page("토큰 불일치"), ""
            else:
                code, body, loc = issues.handle_create(form)
            if loc:
                self.send_response(302)
                self.send_header("Location", loc)
                self.end_headers()
                _log("POST", self.path, tok_hdr, 302)
                return
            _log("POST", self.path, tok_hdr, code)
            self._send(code, body)
            return
        data = self.rfile.read(length) if length else b""
        fields, files = (issue_file.parse_multipart(data, ct) if len(data) == length else (None, None))
        js = fields is not None and (fields.get("fmt") or [""])[0] == "json"
        if fields is None:
            # 짧은 읽기·형식 위반 — 잘린 파일로 이슈를 만들지 않는다(첨부 업로드와 같은 계약)
            _log("POST", self.path, tok_hdr, 400)
            self._send(400, _page("본문이 끊겼거나 multipart 폼이 아니다 — 아무것도 만들지 않았다"))
            return
        if not auth.form_ok((fields.get("token") or [""])[0]):
            _log("POST", self.path, tok_hdr, 403)
            if js:
                self._send_json(403, json.dumps({"ok": False, "why": "토큰 불일치"}, ensure_ascii=False))
            else:
                self._send(403, _page("토큰 불일치"))
            return
        code, ans, loc = newissue.handle_post(fields, files)
        if js or isinstance(ans, dict):
            if isinstance(ans, dict) and ans.get("launched"):
                invalidate_agents()
            _log("POST", self.path, tok_hdr, code)
            self._send_json(code, json.dumps(ans, ensure_ascii=False))
            return
        if loc:
            if loc.endswith("/talk"):
                invalidate_agents()      # JS 없는 띄우기 성공 — 대화 면이 8초 캐시로 「세션 없음」을 그리지 않게(리뷰 Minor)
            self.send_response(302)
            self.send_header("Location", loc)
            self.end_headers()
            _log("POST", self.path, tok_hdr, 302)
            return
        _log("POST", self.path, tok_hdr, code)
        self._send(code, ans)

    def _post_issue_file(self, u, length):
        """POST /issues/<id>/file — 토큰은 multipart 필드라 여기서 잰다."""
        # 첨부 업로드(이슈 #70 4항) — 본문이 multipart 라 폼 파싱 전에
        # 갈라진다. 브라우저 폼이라 토큰은 multipart **필드**로 온다
        # (헤더가 아니다 — 폼은 헤더를 못 싣는다). 짧은 읽기는 400:
        # 잘린 파일이 성공 302 와 함께 남으면 안 된다(ESQD-141 계열).
        iid, _action = parse_issue_path(u.path)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, False, 400)
            self._send(400, _page(f"본문이 끊겼다: {len(data)}/{length}B"
                                  " — 저장되지 않았다"))
            return
        fields, ffiles = issue_file.parse_multipart(
            data, self.headers.get("Content-Type", ""))
        if fields is None:
            _log("POST", self.path, False, 400)
            self._send(400, _page("multipart 폼이 아니다 — "
                                  "저장되지 않았다"))
            return
        if not auth.form_ok((fields.get("token") or [""])[0]):
            _log("POST", self.path, False, 403)
            self._send(403, _page("토큰 불일치"))
            return
        if (fields.get("fmt") or [""])[0] == "json":
            # 새 이슈 판 「다시 올리기」(이슈 #2344 판 3, 문항 7) — 파일마다의 성패를 JSON 으로. 종전 HTML·302 길은 아래 그대로
            code, obj = issue_file_view.handle_upload_json(iid, fields, ffiles)
            _log("POST", self.path, False, code)
            self._send_json(code, json.dumps(obj, ensure_ascii=False))
            return
        code, body, loc = issue_file_view.handle_upload(iid, fields, ffiles)
        if loc:
            self.send_response(302)
            self.send_header("Location", loc)
            self.end_headers()
            _log("POST", self.path, False, 302)
            return
        _log("POST", self.path, False, code)
        self._send(code, body)

    def _get_secret(self, u, q):
        """GET /secret/<결정 번호> — 비밀값 넣는 화면(이슈 #20726). 되살린 화면이 옛 상태를 보이지 않게 늘 `no-store` 다. 직접 답했으니 None."""
        code, html = secret_page.handle_get(int(secret_page.PATH_RE.fullmatch(u.path)[1]), auth.page_token())
        self._send_bytes(code, html.encode(), "text/html; charset=utf-8", (("Cache-Control", "no-store"),))
        _log("GET", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _get_proof_ask(self, u, q):
        """GET /proof-ask/<결정 번호> — 확인자 띄우기 화면(이슈 #20731). 되살린 화면이 옛 발사문을 보이지 않게 늘 `no-store` 다. 직접 답했으니 None."""
        code, html = proof_page.handle_get(int(proof_page.PATH_RE.fullmatch(u.path)[1]), auth.page_token(), moved=bool(q.get("moved")))
        self._send_bytes(code, html.encode(), "text/html; charset=utf-8", (("Cache-Control", "no-store"),))
        _log("GET", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _get_proof_told(self, u, q):
        """GET /issues/<id>/proof-ask[/<회차>/<캡처>] — 청한 확인의 지금과 캡처(이슈 #20731). 직접 답했으니 None."""
        iid, n, name = proof_page.TOLD_RE.fullmatch(u.path).groups()
        code, ctype, data = proof_page.handle_told(int(iid), self._req_src()[2], int(n or 0), name)
        self._send_bytes(code, data, ctype, _NOSNIFF + (("Cache-Control", "no-store"),))
        _log("GET", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_proof_press(self, u, length):
        """POST /proof-ask/<결정 번호> — 확인자 띄우기·안 띄우기(이슈 #20731). 사람 화면만이고 명령과 세션의 머리를 단 요청은 403 이다."""
        did, form = int(proof_page.PATH_RE.fullmatch(u.path)[1]), self._gate_form(length)
        if form is None:
            code, body = 400, _page("본문이 끊겼거나 폼이 아니다 — 아무것도 하지 않았다")
        elif not auth.form_ok(form.get("token", "")):
            code, body = 403, _page("토큰 불일치")
        elif not self._gate_by_hand():
            code, body = 403, _page(proof_page.proofask.HAND_ONLY)
        else:
            code, body = proof_page.handle_post(did, form, auth.page_token())
        if code == 303:
            self.send_response(303)
            self.send_header("Location", body)
            self.end_headers()
        else:
            self._send(code, body)
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_proof_ask(self, u, length):
        """POST /issues/<id>/proof-ask — 항목표를 받아 카드를 올린다(이슈 #20731). 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        data = self.rfile.read(length) if length else b""
        code, obj = (400, {"error": "본문이 끊겼다 — 청하지 않았다"}) if len(data) != length else issues.handle_proof_ask(parse_issue_path(u.path)[0], data)
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_secret(self, u, length):
        """POST /secret/<결정 번호> — 값 넣기·안 넣기·지우기(이슈 #20726). multipart 만 받는다. 되면 303 으로 같은 화면, 거절이면 그 코드로
        화면을 다시 그린다. 응답과 감사 줄에는 온 글을 싣지 않는다."""
        did = int(secret_page.PATH_RE.fullmatch(u.path)[1])
        ct = self.headers.get("Content-Type", "")
        data = self.rfile.read(length) if length else b""
        form = issue_file.parse_multipart(data, ct, "surrogateescape")[0] if is_multipart(ct) and len(data) == length else None
        if not is_multipart(ct):
            code, body = 415, _page("multipart 폼만 받는다 — 넣지 않았다")
        elif form is None:
            code, body = 400, _page("본문이 끊겼거나 multipart 폼이 아니다 — 넣지 않았다")
        elif not auth.form_ok((form.get("token") or [""])[0].encode("utf-8", "replace").decode()):
            code, body = 403, _page("토큰 불일치")
        else:
            code, body = secret_page.handle_post(did, form, auth.page_token())
        if code == 303:
            self.send_response(303)
            self.send_header("Location", body)
            self.end_headers()
        else:
            self._send(code, body)
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_decision_answer(self, u, length):
        """POST /decisions/<id>/answer — 결정 답(이슈 #2394). 본문 꼴로 가른다: urlencoded 는 종전 폼(글·번호), multipart 는
        그림(`img` 파트)이 실린 답이다. 토큰은 두 꼴 다 폼 필드 `token`. 몸통은 `decisions.handle_answer` 하나다."""
        ct = self.headers.get("Content-Type", "")
        tok_hdr = bool(self.headers.get("X-Watchdog-Token"))
        data = self.rfile.read(length) if length else b""
        files = []
        if is_multipart(ct):
            form, ffiles = (issue_file.parse_multipart(data, ct) if len(data) == length else (None, None))
            if form is None:
                # 짧은 읽기·형식 위반 — 잘린 그림으로 결정을 닫지 않는다(첨부 업로드와 같은 계약)
                _log("POST", self.path, tok_hdr, 400)
                self._send(400, _page("본문이 끊겼거나 multipart 폼이 아니다 — 답하지 않았다"))
                return
            files = [f for f in ffiles if f["name"] == "img"]
        else:
            form = urllib.parse.parse_qs(data.decode("utf-8", "replace"))
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, body, loc = 403, _page("토큰 불일치"), ""
        else:
            did, _action = decisions.parse_decision_path(u.path)
            code, body, loc = decisions.handle_answer(did, form, files)
        if loc:
            self.send_response(302)
            self.send_header("Location", loc)
            self.end_headers()
            _log("POST", self.path, tok_hdr, 302)
            return
        _log("POST", self.path, tok_hdr, code)
        self._send(code, body)

    def _post_sessionchat(self, u, length):
        """POST /issues/<id>/sessionchat — 토큰은 multipart 필드라 여기서 잰다."""
        # 세션 대화 보내기(이슈 #769) — 첨부 업로드와 같은 multipart 계약
        # (토큰은 multipart **필드**, 짧은 읽기 400). 응답은 Accept 로 가른다.
        iid, _action = parse_issue_path(u.path)
        want_json = "application/json" in self.headers.get("Accept", "")
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            self._sessionchat_reply(iid, want_json, 400, {
                "error": f"본문이 끊겼다: {len(data)}/{length}B — 보내지 않았다"})
            return
        fields, ffiles = issue_file.parse_multipart(
            data, self.headers.get("Content-Type", ""))
        if fields is None:
            self._sessionchat_reply(iid, want_json, 400, {
                "error": "multipart 폼이 아니다 — 보내지 않았다"})
            return
        if not auth.form_ok((fields.get("token") or [""])[0]):
            self._sessionchat_reply(iid, want_json, 403, {"error": "토큰 불일치"})
            return
        code, obj = _drafted(iid, fields, [f for f in ffiles if f["name"] == "img"],
                             lambda fields, files: sessionchat_send(iid, fields, files))
        self._sessionchat_reply(iid, want_json, code, obj)

    def _post_sessionchat_voice(self, u, length):
        """POST /issues/<id>/sessionchat/voice(이슈 #20346) — 토큰은 multipart 필드라 여기서 잰다. 몸통은 `chatstt.upload` 하나다."""
        iid, _cid = sessionchat_voice_ids(u.path)
        data = self.rfile.read(length) if length else b""
        fields, ffiles = issue_file.parse_multipart(data, self.headers.get("Content-Type", ""))
        if len(data) != length:
            code, obj = 400, {"error": f"녹음이 오다 끊겼다({len(data)}/{length}B) — 다시 보낸다"}
        elif fields is None:
            code, obj = 400, {"error": "녹음 폼의 꼴이 아니다 — 화면을 다시 열고 보낸다"}
        elif not auth.form_ok((fields.get("token") or [""])[0]):
            code, obj = 403, {"error": "토큰 불일치"}
        else:
            audio = next((f["data"] for f in ffiles if f["name"] == "audio"), b"")
            code, obj = sessionchat_voice(iid, fields, audio)
        self._relay_json(u.path, code, obj)

    def _relay_json(self, path, code, obj):
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        _log("POST", path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_relay_now(self, u, length):
        """POST /issues/<id>/relay-now — 새 세션으로 넘어가기(이슈 #20300). `_post_sessionchat` 과 같은 multipart 계약(토큰은
        필드, 짧은 읽기 400, multipart 아님 400, 토큰 틀림 403)이고 몸통은 `forcerelay.handle_post` 하나, 응답은 늘 JSON 이다."""
        iid = int(_RELAY_NOW_RE.fullmatch(u.path).group(1))
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            self._relay_json(u.path, 400, {"error": f"본문이 끊겼다: {len(data)}/{length}B — 넘기지 않았다"})
            return
        fields, ffiles = issue_file.parse_multipart(data, self.headers.get("Content-Type", ""))
        if fields is None:
            self._relay_json(u.path, 400, {"error": "multipart 폼이 아니다 — 넘기지 않았다"})
            return
        if not auth.form_ok((fields.get("token") or [""])[0]):
            self._relay_json(u.path, 403, {"error": "토큰 불일치"})
            return
        code, obj = _drafted(iid, fields, [f for f in ffiles if f["name"] == "img"],
                             lambda fields, files: forcerelay.handle_post(iid, fields, files))
        self._relay_json(u.path, code, obj)

    def _post_talk_new(self, u, length):
        """POST /talk/new — 새 대화(이슈 #20544). `_post_relay_now` 와 같은 multipart 계약이고 몸통은 `plainchat.handle_new` 하나,
        응답은 늘 JSON 이다."""
        data = self.rfile.read(length) if length else b""
        fields, ffiles = (issue_file.parse_multipart(data, self.headers.get("Content-Type", "")) if len(data) == length
                          else (None, None))
        if fields is None:
            code, obj = 400, {"ok": False, "error": "본문이 끊겼거나 multipart 폼이 아니다 — 아무것도 만들지 않았다"}
        elif not auth.form_ok((fields.get("token") or [""])[0]):
            code, obj = 403, {"ok": False, "error": "토큰 불일치"}
        else:
            code, obj = plainchat.handle_new(fields, ffiles)
            if obj.get("ok"):
                invalidate_agents()          # 이어 여는 대화 면이 묵은 세션 목록으로 「세션 없음」을 그리지 않게
        self._relay_json(u.path, code, obj)

    def _post_talk_open(self, u, length):
        """POST /talk/open — 관제소 밖에서 연 세션을 대화로 연다(이슈 #20544 판 2). 몸통은 `plainoutside.handle_open` 하나다. 스크립트 없이 누른
        폼(`Accept` 에 html)은 303 으로 그 대화에 가고, 안 되면 까닭 화면이다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        fields = urllib.parse.parse_qs(raw, keep_blank_values=True)
        if not auth.form_ok((fields.get("token") or [""])[0]):
            code, obj = 403, {"ok": False, "error": "토큰 불일치"}
        else:
            code, obj = plainoutside.handle_open(fields)
        if "text/html" not in self.headers.get("Accept", ""):
            self._relay_json(u.path, code, obj)
            return
        if obj["ok"]:
            code = 303
            self.send_response(303)
            self.send_header("Location", obj["loc"])
            self.end_headers()
        else:
            self._send(code, _page(obj["error"], active=plainchat.PATH))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_plain_op(self, u, length):
        """POST /talk/<번호>/<동작> — 한 대화의 동작(이슈 #20544). 토큰은 본문 필드라 여기서 재고 몸통은 `plainchat.handle_op` 하나다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        fields = urllib.parse.parse_qs(raw, keep_blank_values=True)
        self._plain_op(u, fields, ())

    def _post_plain_file_op(self, u, length):
        """파일을 함께 받는 동작(`plainchat.FILE_OPS`) — `POST /talk/new` 와 같은 multipart 계약이다."""
        data = self.rfile.read(length) if length else b""
        fields, ffiles = (issue_file.parse_multipart(data, self.headers.get("Content-Type", "")) if len(data) == length
                          else (None, None))
        if fields is None:
            self._relay_json(u.path, 400, {"ok": False, "error": "본문이 끊겼거나 multipart 폼이 아니다 — 아무것도 보내지 않았다"})
        else:
            self._plain_op(u, fields, ffiles)

    def _plain_op(self, u, fields, files):
        if not auth.form_ok((fields.get("token") or [""])[0]):
            code, obj = 403, {"ok": False, "error": "토큰 불일치"}
        else:
            iid, op = plainchat.op_path(u.path)
            if op in plainchat.FILE_OPS:     # 글 칸의 글이 나가는 두 동작이다(`web/plainops.js` `sendHere`)
                code, obj = _drafted(iid, fields, files, lambda fields, files: plainchat.handle_op(iid, op, fields, files), name="files")
            else:
                code, obj = plainchat.handle_op(iid, op, fields, files)
            if obj.get("ok") and op in plainchat.LAUNCH_OPS:
                invalidate_agents()          # `_post_talk_new` 와 같은 까닭
        self._relay_json(u.path, code, obj)

    def _post_inbox_mark(self, u, length):
        """POST /inbox/mark — 화면 마킹 담기(이슈 #1120, 자리 여럿 #20485 판 2). 본문 꼴 둘을 Content-Type 으로 가른다: urlencoded(그림 없음,
        옛 꼴 `token=…&payload=<JSON>`)와 multipart(같은 두 칸 + 그림 `pic<n>`). 응답은 알약 재료 JSON `{id, group, n}`.
        폼 칸 `id`(마크의 id, 이슈 #20568)가 있으면 같은 것이 또 와도 한 번만 담는다(`markonce.run`) — 세션 갈래도 같다."""
        fields, files = self._mark_fields(length)
        if fields is None:
            code, obj = 400, {"error": "본문이 끊겼거나 multipart 폼이 아니다 — 담지 않았다"}
        elif not auth.form_ok((fields.get("token") or [""])[0]):
            code, obj = 403, {"error": "토큰 불일치"}
        else:
            payload, pics = (fields.get("payload") or [""])[0], {f["name"]: f["data"] for f in files}
            code, obj = markonce.run(u.path, (fields.get("id") or [""])[0], payload, pics,
                                     lambda: inbox.handle_mark(payload, pics=pics))
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                         "application/json; charset=utf-8", (("X-Content-Type-Options", "nosniff"),))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _mark_fields(self, length):
        """화면 마킹 세 라우트(`/inbox/mark`·`/mark/add`·`/issues/<id>/sessionchat/mark`)의 본문 → (fields, files). 그림이 실리면 multipart,
        없으면 종전 urlencoded 다(이슈 #20485 판 2). multipart 가 끊겼거나 꼴이 틀리면 (None, None)."""
        ct = self.headers.get("Content-Type", "")
        if is_multipart(ct):
            data = self.rfile.read(length) if length else b""
            return issue_file.parse_multipart(data, ct) if len(data) == length else (None, None)
        return urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace") if length else ""), []

    def _post_mark_add(self, u, length):
        """POST /mark/add(이슈 #20442) — `/inbox/mark` 와 같은 폼이고(이슈 #20568) 몸통은 `markbatch.add` 하나다. 같은 마크가 또 와도 한 번만
        담지만 답은 기억해 둔 것이 아니라 지금 묶음이다 — 그 사이 갔거나 더 담겼을 수 있다."""
        fields, files = self._mark_fields(length)
        if fields is None:
            self._relay_json(u.path, 400, {"error": "본문이 끊겼거나 multipart 폼이 아니다. 담지 않았다"})
        elif not auth.form_ok((fields.get("token") or [""])[0]):
            self._relay_json(u.path, 403, {"error": "토큰 불일치"})
        else:
            payload, pics = (fields.get("payload") or [""])[0], {f["name"]: f["data"] for f in files}
            code, obj = markonce.run(u.path, (fields.get("id") or [""])[0], payload, pics, lambda: self._mark_do(markbatch.add, fields, files))
            self._relay_json(u.path, *((code, obj) if code != 200 else self._mark_do(lambda: (200, markbatch.status()))))

    def _post_mark_op(self, u, length):
        """POST /mark/op(이슈 #20442) — 묶음 조작. 토큰은 폼 필드이고 몸통은 `markbatch.act` 하나다."""
        form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace") if length else "")
        if not auth.form_ok((form.get("token") or [""])[0]):
            self._relay_json(u.path, 403, {"error": "토큰 불일치"})
        else:
            self._relay_json(u.path, *self._mark_do(markbatch.act, form))

    @staticmethod
    def _mark_do(fn, *args):
        """파일이나 DB 를 못 쓴 것도 JSON 으로 답한다 — 메모 상자가 글을 든 채 까닭을 보인다."""
        try:
            return fn(*args)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return 500, {"error": f"콘솔이 하지 못했다({str(e) or e.__class__.__name__})"}

    def _post_rules_fix(self, u, length):
        """POST /rules/fix(이슈 #20293 판 2) — 규칙 화면의 맡기기. 토큰은 폼 필드라 여기서 잰다(`_post_sessionchat_mark` 와 같다)."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, obj = 403, {"ok": False, "error": "토큰 불일치"}
        else:
            code, obj = rules_fix.handle_post(form)
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_sessionchat_mark(self, u, length):
        """POST /issues/<id>/sessionchat/mark — 토큰은 폼 필드라 여기서 잰다(`/inbox/mark` 와 같다).
        서버가 제 화면을 찍는 동안(수 초) 이 요청 스레드만 기다린다 — 캡처가 부르는 화면 요청은
        ThreadingHTTPServer 의 다른 스레드가 받는다."""
        fields, files = self._mark_fields(length)     # 그림이 실리면 multipart(이슈 #20485 판 2)
        if fields is None:
            code, obj = 400, {"error": "본문이 끊겼거나 multipart 폼이 아니다 — 보내지 않았다"}
        elif not auth.form_ok((fields.get("token") or [""])[0]):
            code, obj = 403, {"error": "토큰 불일치"}
        else:
            payload, pics = (fields.get("payload") or [""])[0], {f["name"]: f["data"] for f in files}
            code, obj = markonce.run(u.path, (fields.get("id") or [""])[0], payload, pics,
                                     lambda: sessionchat_mark_send(sessionchat_mark_iid(u.path), payload, pics=pics))
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                         "application/json; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_sessionchat_op(self, u, length):
        """POST /issues/<id>/sessionchat/<op> — 토큰은 폼 필드라 여기서 잰다(`_post_sessionchat_mark` 와 같다). 몸통은
        `sessionchat_act` → `sessionacts.act` 하나이고 여기는 그 답을 JSON 으로 싣기만 한다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, obj = 403, {"error": "토큰 불일치"}
        else:
            iid, op = sessionchat_op(u.path)
            code, obj = sessionchat_act(iid, op, form)
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                         "application/json; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_sessionchat_move(self, u, length):
        """POST /issues/<id>/sessionchat/mine/move — 토큰은 폼 필드라 여기서 잰다. 본문은 Content-Type 으로 가른다(`_post_inbox_mark`
        와 같다): urlencoded(`mid`)나 multipart(글 칸의 글과 새 파일 `img`). 몸통은 `sentact.move` 다."""
        data = self.rfile.read(length) if length else b""
        ctype = self.headers.get("Content-Type", "")
        files = []
        if len(data) != length:
            fields = None
        elif ctype.startswith("multipart/"):
            fields, files = issue_file.parse_multipart(data, ctype)
        else:
            fields = urllib.parse.parse_qs(data.decode("utf-8", "replace"))
        if fields is None:
            code, obj = 400, {"error": "본문이 끊겼거나 multipart 폼이 아니다 — 옮기지 않았다"}
        elif not auth.form_ok((fields.get("token") or [""])[0]):
            code, obj = 403, {"error": "토큰 불일치"}
        else:
            iid = sessionchat_move_iid(u.path)
            code, obj = _drafted(iid, fields, [f for f in files if f["name"] == "img"],
                                 lambda fields, files: sessionchat_act(iid, "mine/move", fields, files=files))
        self._relay_json(u.path, code, obj)

    def _post_talk_op(self, u, length):
        """POST /issues/<id>/talk/<op> — `_post_sessionchat_op` 와 같은 꼴이다. 다른 점 하나: 빈 값을 살려 푼다
        (`keep_blank_values`) — 되돌리기의 `model=&effort=` 는 「예약을 지운다」는 뜻이라 칸이 있는지가 값이다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, obj = 403, {"error": "토큰 불일치"}
        else:
            iid, op = talk_op(u.path)
            code, obj = talk_act(iid, op, form)
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                         "application/json; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_talk_seen(self, u, length):
        """POST /issues/<id>/talk/seen(이슈 #20173) — 그 이슈 대화 면을 지금 보고 있다. 화면이 `sendBeacon` 으로 보내고 응답은
        안 읽는다. 맞으면 빈 204, 토큰이 틀리면 403 평문. DB 는 안 쓴다 — 메모리와 `viewing.json` 만."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code = 403
            self._send_bytes(code, "토큰 불일치".encode(), "text/plain; charset=utf-8", (("Cache-Control", "no-store"),))
        else:
            code = 204
            viewing.mark(talk_seen(u.path))
            self._send_bytes(code, b"", None, (("Cache-Control", "no-store"),))
            return      # 보는 탭 하나가 15초마다 보낸다(시간당 240줄) — 감사 로그 ops.log 에는 거절만 남긴다
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_pair_seen(self, u, length):
        """POST /issues/<id>/talk/pair-seen(이슈 #20883) — 칸 `mid`(내 글)·`key`(본 상태와 답). 몸통은 `talkpair.mark_seen` 하나다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        one = lambda k: (form.get(k) or [""])[0]  # noqa: E731
        if not auth.form_ok(one("token")):
            code, obj = 403, {"error": "토큰 불일치"}
        else:
            conn = tracker.connect()
            try:
                code, obj = talkpair.mark_seen(conn, int(_PAIR_SEEN_RE.fullmatch(u.path)[1]), one("mid"), one("key"))
            finally:
                conn.close()
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _get_talk_draft(self, u, q):
        """GET /issues/<id>/talk/draft?rev=&wait=1(이슈 #20783) — 쓰던 글의 지금 상태, `rev` 와 같으면 304. `wait=1` 이면 달라질 때까지
        20초 잠들어 기다린다. 아무것도 쓰지 않는다. 설정이 꺼졌으면 빈 상태에 `off` 를 실어 곧바로 답한다. 직접 답했으니 None."""
        iid, _op = talk_draft_op(u.path)
        rev = talkdraft.num((q.get("rev") or [""])[0])
        if not talkdraft.on():
            obj = {**talkdraft.NOTHING, "off": True}
        elif (q.get("wait") or [""])[0] == "1" and rev is not None:
            obj = talkdraft.wait(iid, rev)
        else:
            obj = talkdraft.look(iid)
            obj = None if obj["rev"] == rev else obj
        code = 304 if obj is None else 200
        self._send_bytes(code, b"" if obj is None else json.dumps(obj).encode("ascii"), "application/json; charset=utf-8",
                         (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")))
        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _get_talk_draft_file(self, u, q):
        """GET /issues/<id>/talk/draft/file/<d…>[?small=1](이슈 #20783) — 그림은 인라인(`_send_image`, `/file/<fid>/img` 와 같은 머리), 그 밖은
        내려받기다. 직접 답했으니 None."""
        m = _TALK_DRAFT_FILE_RE.fullmatch(u.path)
        got = talkdraft.file(int(m[1]), m[2], small=(q.get("small") or [""])[0] == "1")
        code = 200 if got else 404
        if got is None:
            self._send(404, _page("없는 첨부 — 뺐거나 지워졌다", active="/issues"))
        elif not self._send_image(got[0]):
            self._send_bytes(200, got[0], headers=issue_file_view.download_headers(got[1], 0))
        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _draft_answer(self, u, run):
        """쓰던 글을 적는 세 길의 답 — 못 적었으면 500 과 까닭이다(화면은 기기에 든 채 다시 올린다). 치는 동안 2초마다 오는 요청이라 감사 줄은
        거절에만 남긴다(`/talk/seen` 과 같다)."""
        try:
            code, obj = run()
        except (OSError, sqlite3.Error) as e:
            code, obj = 500, {"error": f"쓰던 글을 두지 못했다({type(e).__name__})"}
        self._send_bytes(code, json.dumps(obj).encode("ascii"), "application/json; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        if code != 200:
            _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)
        talkdraft.tidy()

    def _draft_form(self, length):
        """폼 → (칸들, None) 또는 (None, 거절). 토큰은 폼 필드라 여기서 잰다. 빈 칸을 살린다 — 지운 글과 안 실린 글은 다르다(`talkdraft.move`)."""
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            return None, (400, {"error": "본문이 끊겼다"})
        form = {k: v[0] for k, v in urllib.parse.parse_qs(data.decode("utf-8", "replace"), keep_blank_values=True).items()}
        return (form, None) if auth.form_ok(form.get("token", "")) else (None, (403, {"error": "토큰 불일치"}))

    def _post_talk_draft(self, u, length):
        """POST /issues/<id>/talk/draft(이슈 #20783) — 칸 `d` 가 JSON 이다. 몸통은 `talkdraft.write` 하나다."""
        form, no = self._draft_form(length)

        def run():
            try:
                d = json.loads(form.get("d", ""))
            except (ValueError, RecursionError):
                return 400, {"error": "d 가 JSON 이 아니다"}
            return talkdraft.write(talk_draft_op(u.path)[0], d)
        self._draft_answer(u, lambda: no or run())

    def _post_talk_draft_move(self, u, length):
        """POST /issues/<id>/talk/draft/move(이슈 #20783) — 칸 `to`(조수 번호)·`rev`·`text`. 몸통은 `talkdraft.move` 하나다."""
        form, no = self._draft_form(length)

        def run():
            to, rev = talkdraft.num(form.get("to")), talkdraft.num(form.get("rev"))
            if to is None or rev is None:
                return 400, {"error": "to 나 rev 가 수가 아니다"}
            return talkdraft.move(talk_draft_op(u.path)[0], to, rev, form.get("text"))
        self._draft_answer(u, lambda: no or run())

    def _post_talk_draft_file(self, u, length):
        """POST /issues/<id>/talk/draft/file(이슈 #20783) — multipart `token`·`f`. 몸통은 `talkdraft.upload` 하나다."""
        data = self.rfile.read(length) if length else b""
        fields, files = issue_file.parse_multipart(data, self.headers.get("Content-Type", "")) if len(data) == length else (None, None)
        got = next((f for f in files or () if f["name"] == "f"), None)
        if fields is None:
            no = 400, {"error": "본문이 끊겼거나 multipart 폼이 아니다"}
        elif not auth.form_ok((fields.get("token") or [""])[0]):
            no = 403, {"error": "토큰 불일치"}
        else:
            no = None if got else (400, {"error": "파일(f)이 없다"})
        self._draft_answer(u, lambda: no or talkdraft.upload(talk_draft_op(u.path)[0], got["filename"], got["data"]))

    def _post_repo_scope(self, u, length):
        """POST /scope(이슈 #20179 판 4) — 이 기기의 보는 저장소를 쿠키로 기억한다. 폼 `repo`(낱말 — `scope.parse`)·`token`.
        맞으면 빈 204 + `Set-Cookie`(「전체」는 쿠키를 지운다). 토큰이 틀리면 403, 모르는 낱말(등록 표에 없는 키 포함)은 400 이고 쿠키를
        안 건드린다. 화면이 고를 때마다 보내는 값이라 감사 줄은 거절에만 남긴다(`/talk/seen` 과 같다).
        사외 길(중계)은 409 다 — 중계가 응답 `Set-Cookie` 를 떼어 기억이 안 남는데 204 로 답하면 누른 쪽은 바꿨다고 믿는다. 409 를 받은
        화면은 그 범위의 주소(`?repo=`)로 간다 — 사외 길에서는 그것이 탭의 기억이다(판 6 작업 2). 고르개 판은 사외 길 표지를 보고 아예 묻지
        않는다(`web/scope.js`)."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        extra = (("Cache-Control", "no-store"),)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code = 403
            self._send_bytes(code, "토큰 불일치".encode(), "text/plain; charset=utf-8", extra)
        elif config.request_is_relay():
            code = 409
            self._send_bytes(code, "사외 길은 기기에 기억하지 않는다 — 탭의 주소(?repo=)가 기억이다".encode(),
                             "text/plain; charset=utf-8", extra)
        else:
            conn = tracker.connect()
            try:
                ok, key = scope.parse((form.get("repo") or [""])[0], conn)
            finally:
                conn.close()
            if not ok:
                code = 400
                self._send_bytes(code, "모르는 저장소 낱말".encode(), "text/plain; charset=utf-8", extra)
            else:
                self._send_bytes(204, b"", None, (("Set-Cookie", scope.cookie_header(key)),) + extra)
                return
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_search_open(self, u, length):
        """POST /search/open — 결과 행을 연(또는 경로를 복사한) 기록(이슈 #1409 T6). 토큰은 본문 필드다. 본문은
        multipart(`sendBeacon(FormData)`) 또는 urlencoded. 응답은 JSON — beacon 은 읽지 않지만 대체 길(fetch)이 읽는다."""
        data = self.rfile.read(length) if length else b""
        ctype = self.headers.get("Content-Type", "")
        if ctype.startswith("multipart/form-data"):
            form, _files = issue_file.parse_multipart(data, ctype)
            form = form or {}
        else:
            form = urllib.parse.parse_qs(data.decode("utf-8", "replace"))

        def one(k):
            return (form.get(k) or [""])[0]
        if not auth.form_ok(one("token")):
            code, obj = 403, {"error": "토큰 불일치"}
        else:
            row = {k: one(k) for k in ("key", "kind", "title", "href")}
            try:
                searchrecent.record_open(auth.acting_user(), row, one("q"), one("rank"), sid=one("sid"),
                                         act=one("act") or "open")
                code, obj = 200, {"ok": True}
            except ValueError as e:
                code, obj = 400, {"error": f"기록하지 않았다: {e}"}
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _mark_form(self, length):
        """화면이 스스로 보내는 기록의 본문 → 칸 하나를 읽는 함수. multipart(`sendBeacon(FormData)`) 또는 urlencoded 다."""
        data = self.rfile.read(length) if length else b""
        ctype = self.headers.get("Content-Type", "")
        if ctype.startswith("multipart/form-data"):
            form = issue_file.parse_multipart(data, ctype)[0] or {}
        else:
            form = urllib.parse.parse_qs(data.decode("utf-8", "replace"))
        return lambda k: (form.get(k) or [""])[0]

    def _post_decisions_seen(self, u, length):
        """POST /decisions/seen — 저녁 한 장에서 본 결정(이슈 #20794). 토큰은 본문 필드다."""
        one = self._mark_form(length)
        code, obj = decisions.handle_seen(one("dids")) if auth.form_ok(one("token")) else (403, {"error": "토큰 불일치"})
        self._send_json(code, json.dumps(obj, ensure_ascii=False))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_keys_used(self, u, length):
        """POST /keys/used — 키 사용 날 한 줄(이슈 #2346). 토큰은 본문 필드다. 응답 JSON 은 beacon 이 읽지 않는다 — 대체 길(fetch)과
        시험이 읽는다."""
        one = self._mark_form(length)
        if not auth.form_ok(one("token")):
            code, obj = 403, {"error": "토큰 불일치"}
        else:
            try:
                new = keyuse.record(auth.acting_user(), one("key"))
                code, obj = 200, {"ok": True, "new": new}
            except ValueError as e:
                code, obj = 400, {"error": f"기록하지 않았다: {e}"}
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                         (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_code_fetch(self, u, length):
        """POST /code/fetch — 「지금 받기」(이슈 #1374). 토큰은 본문 필드라 여기서 잰다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code = 403
            self._send(code, _page("토큰 불일치", active="/code"))
        else:
            code = 303
            self.send_response(303)
            self.send_header("Location", fetchstate.handle_post(form))
            self.end_headers()
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_repos_check(self, u, length):
        """POST /repos/check — 저장소 하나를 받고 잰다(이슈 #20028). 토큰은 본문 필드라 여기서 잰다. 받기 상한(20초) 동안 이 요청
        스레드만 기다린다."""
        want_json = "application/json" in self.headers.get("Accept", "")
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, obj = 403, {"ok": False, "error": "토큰 불일치", "toast": "점검하지 못했다. 화면을 새로 열고 다시 누른다"}
        else:
            try:
                code, obj = repos_page.handle_check(form, auth.page_token())
            except Exception as e:  # noqa: BLE001 — 스크립트가 읽는 길이라 오류도 JSON 이다
                traceback.print_exc()
                code, obj = 500, {"ok": False, "error": f"점검하지 못했다: {e.__class__.__name__}", "toast": "점검하지 못했다"}
        if want_json:
            self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                             (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        elif code == 200:
            code = 302
            self.send_response(302)
            self.send_header("Location", f"{repos_page.PATH}#repo-{obj['key']}")
            self.end_headers()
        else:
            self._send(code, _page(obj["error"], active=repos_page.PATH))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_update_check(self, u, length):
        """POST /update/check — 「업데이트 확인」(이슈 #20310). 토큰은 본문 필드라 여기서 잰다. (B)는 받기 상한(20초) 동안 이 요청
        스레드만 기다린다."""
        want_json = "application/json" in self.headers.get("Accept", "")
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, obj = 403, {"ok": False, "error": "토큰 불일치 — 화면을 새로 열고 다시 누른다"}
        else:
            try:
                code, obj = update_page.handle_check(form)
            except Exception as e:  # noqa: BLE001 — 스크립트가 읽는 길이라 오류도 JSON 이다
                traceback.print_exc()
                code, obj = 500, {"ok": False, "error": f"확인하지 못했다: {e.__class__.__name__}"}
        if want_json:
            self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                             (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        elif code == 200:
            code = 303
            self.send_response(303)
            self.send_header("Location", ui.url(f"{update_page.PATH}?checked=1"))
            self.end_headers()
        else:
            self._send(code, _page(obj["error"], active=update_page.PATH))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_repos_step(self, u, length):
        """POST /repos/find·preview·add·bind·enable·off·disable·project·default — 몸통은 `repos_steps.handle`(이슈 #20028). 토큰은 본문
        필드라 여기서 잰다. 빈 경로도 적은 것이고 빈 키는 「정하지 않음」이라 폼을 빈 값까지 읽는다."""
        want_json = "application/json" in self.headers.get("Accept", "")
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, obj = 403, {"ok": False, "error": "화면이 오래됐다. 새로 열고 다시 누른다"}
        else:
            try:
                code, obj = repos_steps.handle(u.path, form, auth.page_token())
            except Exception as e:  # noqa: BLE001 — 스크립트가 읽는 길이라 오류도 JSON 이다
                traceback.print_exc()
                code, obj = 500, {"ok": False, "error": f"관제소 오류로 하지 못했다({e.__class__.__name__}). 다시 누른다"}
        if want_json:
            self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                             (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        elif "list" in obj:
            code = 302
            self.send_response(302)
            self.send_header("Location", f"{repos_page.PATH}#{obj['row']}")
            self.end_headers()
        else:
            self._send(code, repos_steps.render_page(obj))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_show_off(self, u, length):
        """POST /show — 「보여 주는 화면」의 끄기(이슈 #20059 판 4). 토큰은 본문 필드라 여기서 잰다. 열쇠도 본문으로만 와서 로그에 안
        남는다. 이미 꺼진 열쇠도 303 으로 목록에 돌려보낸다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code = 403
            self._send(code, _page("토큰 불일치", active=showpage.PATH))
        else:
            showpage.handle_off(form)
            code = 303
            self.send_response(303)
            self.send_header("Location", showpage.PATH)
            self.end_headers()
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_pc_form(self, u, length):
        """POST /settings/pc/<동작> — PC 등록 카드의 추가·고치기·지우기·빼 두기·되돌리기(이슈 #20228 판 2). 토큰은 본문 필드라 여기서 잰다.
        성공은 303 으로 `back` 이 고른 곳, 거절(400)·없는 PC(404)는 까닭 화면이다. 빈 칸이 값이라(`only_on_net` 비움) 폼을 빈 값까지 읽는다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code = 403
            self._send(code, _page("토큰 불일치", active="/settings"))
        else:
            code, res = pcs.handle_form(u.path[len("/settings/pc/"):], form, by=auth.acting_user() or "화면", now=time.time())
            if code == 303:
                self.send_response(303)
                self.send_header("Location", res)
                self.end_headers()
            else:
                self._send(code, ui.page("PC", ui.alert("저장 못 했다", res, "")
                                         + f'<p class="meta"><a href="{ui.url("/settings#sec-pc")}">돌아가기</a></p>',
                                         active="/settings"))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_pc_move(self, u, length):
        """POST /pc/move — 끊긴 PC 의 이슈를 기다리게 하거나 옮기게 고른다(이슈 #20676). 토큰은 본문 필드라 여기서 잰다. 거절의 까닭은 누른 상자 안에 선다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = {k: v[0] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}
        code = 200
        if not auth.form_ok(form.get("token", "")):
            code = 403
            self._send(code, _page("토큰 불일치", active="/issues"))
        else:
            err, box, back = pclost_view.handle(form, token=auth.page_token(), by=auth.acting_user() or "화면", now=time.time())
            if self.headers.get("X-Pcm"):
                self._send(code, box)
            elif err:
                code = 400
                self._send(code, ui.page("PC", pclost_view.assets() + box + f'<p class="meta"><a href="{ui.esc(ui.addr(back))}">돌아가기</a></p>', active="/issues"))
            else:
                code = 303
                self.send_response(code)
                self.send_header("Location", back)
                self.end_headers()
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_door_form(self, u, length):
        """POST /settings/door/<off|on|close> — 「등록한 기기」 카드의 폼(이슈 #20757). 토큰은 본문 필드라 여기서 잰다. 켤 조건이 안 되면 그대로
        카드로 돌려보낸다 — 까닭은 카드가 보인다. 없는 번호·이미 끊긴 번호도 같은 답이다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        tok = bool(self.headers.get("X-Watchdog-Token"))
        if not auth.form_ok((form.get("token") or [""])[0]):
            self._send(403, _page("토큰 불일치", active="/settings"))
            _log("POST", u.path, tok, 403)
            return
        conn = tracker.connect()
        try:
            if u.path == door_view.OFF_PATH:
                devdoor.off(conn, _door_id(form))
            else:
                with contextlib.suppress(ValueError):
                    devdoor.set_on(conn, u.path == door_view.ON_PATH)
        finally:
            conn.close()
        self.send_response(303)
        self.send_header("Location", door_view.BACK)
        self.send_header("Content-Length", "0")
        self.end_headers()
        _log("POST", u.path, tok, 303)

    def _post_api_door(self, u, length):
        """POST /api/door/<code|list|status|on|close|off|pass|rotate> — 헤더 토큰은 표가 이미 쟀다. `pass` 와 `rotate` 는 토큰 파일의 값을 요구한다(화면용
        토큰은 화면을 연 누구나 가졌다). 코드와 통과 쿠키는 이 답에만 실린다 — `_log` 에는 경로와 상태만 남는다."""
        form = self._read_form(length, '{"error": "본문이 끊겼다"}')
        if form is None:
            return
        action = u.path[len(door_view.API_PREFIX):]
        code, conn = 200, None
        try:
            if action in ("pass", "rotate") and not auth.file_token_ok(self.headers):
                code, obj = 403, {"error": "토큰 파일의 값이 필요하다"}
            elif action == "pass":
                obj = devdoor.pass_cookie(auth.shared_token())
            elif action == "rotate":
                try:
                    tokenturn.turn(TOKEN_PATH)          # 이 요청은 옛 값으로 이미 들어왔다 — 답은 그대로 나간다
                    obj = {"rotated": True}
                    with contextlib.suppress(Exception):        # 이미 바뀌었다 — 못 적으면 「아직 안 바꿨다」 는 알림만 남는다
                        conn = tracker.connect()
                        devdoor.mark_turned(conn)
                except tokenturn.Refused as e:
                    code, obj = 409, {"error": str(e)}
            elif action == "code":
                obj = door_view.code_answer(config.OPS_SVC_BASE.rstrip("/"), devdoor.new_code())
            else:
                conn = tracker.connect()
                if action == "list":
                    obj = {"devices": devdoor.devices(conn)}
                elif action == "status":
                    obj = {"on": devdoor.active(), "devices": len(devdoor.devices(conn)), "why": devdoor.ready(conn),
                           "note": devdoor.turn_note(conn)}
                elif action == "off":
                    number = _door_id(form)
                    if devdoor.off(conn, number):
                        obj = {"id": number, "off": True}
                    else:
                        code, obj = 404, {"error": "등록된 기기가 없다"}
                else:
                    try:
                        devdoor.set_on(conn, action == "on")
                        obj = {"on": action == "on", "note": devdoor.turn_note(conn)}
                    except ValueError as e:
                        code, obj = 409, {"error": str(e)}
        except Exception as e:  # noqa: BLE001 — `/api/` 는 오류도 JSON 이다
            traceback.print_exc()
            code, obj = 500, {"error": f"처리하지 못했다: {e.__class__.__name__}"}
        finally:
            if conn is not None:
                conn.close()
        _log("POST", u.path, True, code)
        self._app_door_send(code, obj, as_written=True)     # 코드의 주소는 직접 주소다 — 도메인으로 불러도 그대로

    def _post_app_off(self, u, length):
        """POST /settings/app/off — 「폰 앱」 카드의 끊기(이슈 #20594). 토큰은 본문 필드라 여기서 잰다. 폰 번호는 글이 아닌 값·없는 폰·이미 끊긴 폰
        모두 같은 답이다(끊긴 채로 카드에 돌아온다) — 번호로 폰의 있고 없음을 캐지 못하게 한다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code = 403
            self._send(code, _page("토큰 불일치", active="/settings"))
        else:
            code = 303
            raw_id = (form.get("id") or [""])[0].strip()
            if raw_id.isascii() and raw_id.isdigit() and len(raw_id) < 10:
                conn = tracker.connect()
                try:
                    applink.off(conn, int(raw_id))
                finally:
                    conn.close()
            self.send_response(303)
            self.send_header("Location", app_view.BACK)
            self.end_headers()
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_my_links(self, u, length):
        """POST /settings/links/<동작>·/settings/plugins/release — 「내 링크」와 「켤 때 빠진 것」 카드(이슈 #20434). 토큰은 본문 필드라 여기서
        잰다. 응답은 늘 JSON 이고 꼴은 `mylinks_view.handle` 이 정한다. 빈 칸도 값이라 폼을 빈 값까지 읽는다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, out = 403, {"error": "토큰이 맞지 않는다. 화면을 다시 연다."}
        else:
            try:
                code, out = mylinks_view.handle(u.path.rsplit("/", 1)[1], form)
            except Exception:  # noqa: BLE001 — `handle` 밖에서 터져도 응답이 비지 않게(스크립트가 읽는 JSON)
                code, out = mylinks_view.crashed()
        self._send_json(code, json.dumps(out, ensure_ascii=False))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_team_set(self, u, length):
        """POST /settings/team — 설정 칸의 팀 값(이슈 #20575). 토큰은 본문 필드라 여기서 잰다. 응답은 늘 JSON 이고 꼴은 `teamset_view.handle` 이
        정한다. 글 칸의 빈 글도 값이라 폼을 빈 값까지 읽는다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, out = 403, {"ok": False, "msg": "토큰이 맞지 않는다. 화면을 다시 연다.", "row": None, "prev": None}
        else:
            try:
                code, out = teamset_view.handle(form)
            except Exception:  # noqa: BLE001 — `handle` 밖에서 터져도 응답이 비지 않게(스크립트가 읽는 JSON)
                traceback.print_exc()
                code, out = 500, {"ok": False, "msg": "저장하지 못했다", "row": None, "prev": None}
        self._send_json(code, json.dumps(out, ensure_ascii=False))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_factory(self, u, length):
        """POST /settings/factory — 설정 칸과 메뉴 이름의 공장값(이슈 #20509). 토큰은 본문 필드라 여기서 잰다. 응답은 늘 JSON 이고 꼴은
        `factory_view.handle` 이 정한다. 글 칸의 빈 글도 값이라 폼을 빈 값까지 읽는다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, out = 403, factory_view.refused("토큰이 맞지 않는다. 화면을 다시 연다.")
        else:
            try:
                code, out = factory_view.handle(form)
            except Exception:  # noqa: BLE001 — `handle` 밖에서 터져도 응답이 비지 않게(스크립트가 읽는 JSON)
                traceback.print_exc()
                code, out = 500, factory_view.refused("저장하지 못했다")
        self._send_json(code, json.dumps(out, ensure_ascii=False))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_issue_repo(self, u, length):
        """POST /issues/<id>/repo — 이슈의 저장소를 바꾼다(이슈 #20028). 토큰은 본문 필드라 여기서 잰다. 「안 고름」이 빈 값이라 폼을 빈
        값까지 읽는다."""
        want_json = "application/json" in self.headers.get("Accept", "")
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form, iid = urllib.parse.parse_qs(raw, keep_blank_values=True), repo_pick.path_iid(u.path)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, obj = 403, {"ok": False, "toast": "저장소를 바꾸지 못했다. 화면을 새로 열고 다시 고른다"}
        else:
            try:
                code, obj = repo_pick.handle_post(iid, form)
            except Exception as e:  # noqa: BLE001 — 스크립트가 읽는 길이라 오류도 JSON 이다
                traceback.print_exc()
                code, obj = 500, {"ok": False, "toast": f"저장소를 바꾸지 못했다: {e.__class__.__name__}"}
        if want_json:
            self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                             (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        elif code == 200:
            code = 302
            self.send_response(302)
            self.send_header("Location", f"/issues/{iid}")
            self.end_headers()
        else:
            self._send(code, ui.page("이슈", ui.alert("저장소를 바꾸지 못했다", obj["toast"])
                                     + f'<p class="meta"><a href="{ui.url(f"/issues/{iid}")}">#{iid} 열기</a></p>', active="/issues"))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_code_seen(self, u, length):
        """POST /code/seen/undo·/code/seen/mark — 본 기록 되돌리기·적기(이슈 #1374 결정 89). 토큰은 본문 필드라 여기서
        잰다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code = 403
            self._send(code, _page("토큰 불일치", active="/code"))
        else:
            code, out = codeseen.handle_post(u.path.rsplit("/", 1)[-1], form)
            if code == 303:
                self.send_response(303)
                self.send_header("Location", out)
                self.end_headers()
            else:
                self._send(code, _page(out, title="본 기록", active="/code"))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_my_menu_save(self, u, length):
        """POST /settings/menu/save — 내 메뉴 저장(이슈 #1647 설계 6.8). 토큰은 본문 필드라 여기서 잰다. 응답은 평문:
        성공 `ok`, 거절 4xx + 이유 한 줄."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)     # 빈 `p` 칸을 살려 `mymenu.save` 가 거절하게 한다
        if not auth.form_ok((form.get("token") or [""])[0]):
            code = 403
            self._send_plain(code, "토큰 불일치")
        else:
            code, out = mymenu_page.handle_save(form)
            self._send_plain(code, out)
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_talk_slot(self, u, length):
        """POST /talk/slot — 폰 하단 끝 단추에 둘 것(이슈 #20544). 본문은 폼(`token`, `value`)이고 몸통은 `phoneslot.handle` 하나다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, obj = 403, {"ok": False, "error": "토큰 불일치"}
        else:
            code, obj = phoneslot.handle(form, auth.acting_user())
        self._relay_json(u.path, code, obj)

    def _post_talk_drawer(self, u, length):
        """POST /talk/drawer — 대화 면 ＋ 서랍 칸 차례 저장(이슈 #20071 결정 36). 본문은 폼(`token`, `order`=칸 열쇠 JSON 배열 글).
        토큰은 본문 필드라 여기서 잰다. 응답은 평문: 성공 `ok`, 거절 4xx + 이유 한 줄(`_post_my_menu_save` 와 같은 꼴)."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code, out = 403, "토큰 불일치"
        else:
            try:
                conn = tracker.connect()
                try:
                    code, out = talkdrawer.save(conn, (form.get("order") or [""])[0])
                finally:
                    conn.close()
            except sqlite3.Error:
                code, out = 500, "DB 오류"
        self._send_plain(code, out)
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _relay_me_login(self):
        """사외 길을 켤 때 서버가 아는 내 아이디 → `(아이디, 까닭)`. 못 얻으면 아이디는 빈 값이고 까닭이 화면에 나간다(켜지 않는다)."""
        try:
            code, body, _h = teamapi.call("GET", "/me", timeout=10)
        except teamapi.NotConfigured:
            return "", "팀 서버 주소가 없다 — 사이트 설정의 [team] url 을 적어야 한다"
        if code == 0:
            why = body.get("message", "") if isinstance(body, dict) else ""
            return "", f"팀 서버에 닿지 못했다({why})"
        login = body.get("login") if isinstance(body, dict) else None
        if code != 200 or not isinstance(login, str):
            return "", f"팀 서버가 {code} 로 답했다 — 연결 토큰을 확인하라"
        login = login.strip()
        if not relay_client._LOGIN_RE.fullmatch(login):
            return "", "팀 서버가 준 아이디 꼴이 이상하다"
        return login, ""

    def _relay_set(self, enabled, owner=None):
        """사외 길 스위치를 쓰고 중계 스레드를 깨운다(켜기·끄기 뒤 다음 주기를 기다리지 않게)."""
        conn = tracker.connect()
        try:
            if owner is not None:
                tracker.setting_set(conn, relay_client.K_OWNER, owner)
            tracker.setting_set(conn, relay_client.K_ENABLED, "1" if enabled else "0")
        finally:
            conn.close()
        _domain_sync()
        cl = relay_client.CLIENT
        if cl is not None:
            cl.wake()

    def _post_relay_on(self, u, length):
        """POST /relay/on — 도메인으로 열기 켜기(이슈 #2294 판 F 작업 8). 중계로 온 요청은 403(켜기는 직접 주소로 연 화면에서만). 첫 POST 는 서버가 아는
        내 아이디로 확인 화면을 내고(설정은 안 바뀐다), `confirm=1` 이면 **다시** `/me` 를 불러 받은 아이디가 폼의 `login` 과 같을 때만
        `relay.enabled=1`·`relay.owner_login` 을 쓴다 — 폼의 `login` 만 믿으면 남의 아이디로 켤 수 있다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        if tlsserve.relay_prefix(self) is not None:
            code = 403
            self._send_error(code, "직접 주소로 연 화면에서 켠다", "html")
        elif not auth.form_ok((form.get("token") or [""])[0]):
            code = 403
            self._send_error(code, "토큰 불일치", "html")
        else:
            login, why = self._relay_me_login()
            outside = f"{teamapi.url()}/c/{login.lower()}/"
            if not login:
                code = 502
                self._send(code, _page(f"켜지 않았다 — {why}", title="도메인으로 열기", active="/settings"))
            elif (form.get("confirm") or [""])[0] != "1":
                code = 200
                self._send(code, ui.page("도메인으로 열기 켜기", (
                    '<div class="card"><div class="card-head"><span class="card-title">도메인으로 열기 켜기</span></div>'
                    f'<p class="meta">켜면 팀 서버에 {ui.esc(login)} 로 로그인한 브라우저가 {ui.esc(outside)} 로 이 관제소를 연다.</p>'
                    f'<p class="meta">{ui.esc(settings_page.RELAY_RISK)}</p>'
                    f'<form method="post" action="{ui.base()}/relay/on">{ui.hidden("token", auth.page_token())}'
                    f'{ui.hidden("login", login)}{ui.hidden("confirm", "1")}'
                    '<div class="btns end"><button type="submit" class="btn sm">켠다</button></div></form>'
                    f'<p class="meta"><a href="{ui.base()}/settings">취소</a></p></div>'), active="/settings"))
            elif (form.get("login") or [""])[0].strip().lower() != login.lower():
                code = 409
                self._send(code, _page("켜지 않았다 — 확인한 아이디와 팀 서버가 말하는 아이디가 다르다. 설정 화면에서 다시 시작하라",
                                       title="도메인으로 열기", active="/settings"))
            else:
                self._relay_set(True, login)
                code = 303
                self.send_response(code)
                self.send_header("Location", "/settings")        # 접두는 send_header 가 붙인다
                self.end_headers()
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_relay_off(self, u, length):
        """POST /relay/off — 사외 길 끄기. 폼 토큰이나 헤더 토큰(`bin/relay off`) 하나면 되고 중계로 온 요청도 받는다(켜진 길을 닫는
        일이라 어디서든 된다). 헤더 토큰이면 평문 `ok`, 폼이면 설정 화면으로 303."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        via_header = auth.header_ok(self.headers)
        if not via_header and not auth.form_ok((form.get("token") or [""])[0]):
            code = 403
            self._send_error(code, "토큰 불일치", "plain")
        else:
            self._relay_set(False)
            if via_header:
                code = 200
                self._send_plain(code, "ok")
            else:
                code = 303
                self.send_response(code)
                self.send_header("Location", "/settings")        # 접두는 send_header 가 붙인다
                self.end_headers()
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_remote_view(self, u, length):
        """POST /o/remote-view/<키>/… — 원격 보기 진행 작업(이슈 #1374). 토큰은 본문 필드라 여기서 잰다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form = urllib.parse.parse_qs(raw)
        if not auth.form_ok((form.get("token") or [""])[0]):
            code = 403
            self._send(code, _page("토큰 불일치", active="/o"))
        else:
            code, out = remoteview.handle_post(u.path[len("/o/remote-view/"):], form)
            if code == 303:
                self.send_response(303)
                self.send_header("Location", out)
                self.end_headers()
            else:
                self._send(code, _page(out, title="원격 보기", active="/o"))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_accept_proposals(self, u, length):
        """POST /issues/<id>/decisions/accept-proposals — 「제안대로 n건 보내기」."""
        self._decisions_bulk(u, length, decisions.handle_accept_proposals, accept_proposals_iid(u.path))

    def _post_decision_answers(self, u, length):
        """POST /issues/<id>/decisions/answers — 고른 답 여럿을 한 번에(이슈 #20056)."""
        self._decisions_bulk(u, length, decisions.handle_answers, answers_iid(u.path))

    def _decisions_bulk(self, u, length, handle, iid):
        """한 이슈의 결정 여럿에 답하는 두 끝점의 몸 — 토큰은 본문 필드라 여기서 잰다. 본문은 urlencoded(폼·fetch)
        또는 multipart(`sendBeacon(FormData)`)다. 응답은 `_sessionchat_reply` 처럼 Accept 로 가른다 — JSON 이면
        결정별 성패, 아니면 303 으로 상세(JS 없는 폼 제출이 그대로 돈다)."""
        want_json = "application/json" in self.headers.get("Accept", "")
        data = self.rfile.read(length) if length else b""
        ctype = self.headers.get("Content-Type", "")
        if ctype.startswith("multipart/form-data"):
            form, _files = issue_file.parse_multipart(data, ctype)
            form = form or {}
        else:
            form = urllib.parse.parse_qs(data.decode("utf-8", "replace"))
        if len(data) != length:
            code, obj, loc = 400, {"error": "본문이 끊겼다 — 답하지 않았다"}, None      # 잘린 글로 결정을 닫지 않는다
        elif not auth.form_ok((form.get("token") or [""])[0]):
            code, obj, loc = 403, {"error": "토큰 불일치"}, None
        else:
            code, obj, loc = handle(iid, form)
        if want_json or not loc:
            if not want_json:
                self._send(code, _page(obj.get("error") or "보내지 못했다", active="/issues"))
            else:
                self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                                 "application/json; charset=utf-8",
                                 (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")))
        else:
            code = 303
            self.send_response(303)
            self.send_header("Location", loc)
            self.end_headers()
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_project_file(self, u, length):
        """POST /projects/<key>/file — 토큰은 multipart 필드라 여기서 잰다."""
        # 프로젝트 첨부 업로드(이슈 #240 1항) — 위 이슈 첨부와 같은
        # 계약(multipart 필드 토큰·짧은 읽기 400).
        pkey, _action = projects.parse_project_path(u.path)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, False, 400)
            self._send(400, _page(f"본문이 끊겼다: {len(data)}/{length}B"
                                  " — 저장되지 않았다"))
            return
        fields, ffiles = issue_file.parse_multipart(
            data, self.headers.get("Content-Type", ""))
        if fields is None:
            _log("POST", self.path, False, 400)
            self._send(400, _page("multipart 폼이 아니다 — "
                                  "저장되지 않았다"))
            return
        if not auth.form_ok((fields.get("token") or [""])[0]):
            _log("POST", self.path, False, 403)
            self._send(403, _page("토큰 불일치"))
            return
        code, body, loc = project_file.handle_upload(
            pkey, fields, ffiles)
        if loc:
            self.send_response(302)
            self.send_header("Location", loc)
            self.end_headers()
            _log("POST", self.path, False, 302)
            return
        _log("POST", self.path, False, code)
        self._send(code, body)

    def _post_merge(self, u, length):
        """POST /issues/merge — 헤더 토큰은 표가 이미 쟀다(`_run_post_route`)."""
        # 병합 등록(이슈 #70 3항) — handoff 와 같은 CLI 평문 계약
        # (헤더 토큰·쿼리 파라미터·raw 본문 = 병합 이슈 body).
        qs = urllib.parse.parse_qs(u.query)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            _log("POST", self.path, True, 400)
            self._send_plain(400, f"본문이 끊겼다: {len(data)}/{length}B"
                                  " — 등록되지 않았다")
            return
        code, text = issues.handle_merge_api(
            (qs.get("srcs") or [""])[0],
            (qs.get("title") or [""])[0],
            data.decode("utf-8", "replace"))
        _log("POST", self.path, True, code)
        self._send_plain(code, text)

    def _moved_refused(self):
        """옮겨 간 세션(이슈 #20676, `movedrow`)이 보낸 쓰기면 까닭을 답하고 True. 끊긴 PC 의 세션도 직접 주소로 콘솔에 닿을 수 있어, 옮긴 뒤에는 새 회차와
        함께 이슈를 고치게 된다. 세션은 `X-Watchdog-Session` 머리로만 안다 — 머리가 없는 화면 폼과 도구 토큰의 쓰기는 그대로 간다. 옮긴 세션인지 못
        읽었으면 받지 않는다. 읽기(GET)는 막지 않는다.

        이어달리기 기록은 여기서 안 막고 라우트(`issues.handle_relay_issue_api`)가 가른다: 끊긴 동안 새 세대가 이미 떴고, 같은 세션이 맡은 안 옮긴 이슈에
        그 세대가 안 적히면 거기 둘째 세션이 뜬다. `team-ask` 는 작업자에서 팀 서버를 바로 불러 여기를 안 지난다 — 막는 것은 작업자의 허가와 격리다."""
        bg = self._req_src()[2]
        path = self.path.split("?", 1)[0]
        if not bg or _RELAY_POST.fullmatch(path):
            return False
        try:
            code, why = 409, movedrow.refusal(bg)
        except Exception as e:  # noqa: BLE001 — 못 읽은 것은 「안 옮겼다」가 아니다
            code, why = 503, f"다른 PC 로 옮긴 세션인지 못 읽어 적지 않았다 — 잠시 뒤 다시 한다: {e}"
        if not why:
            return False
        length, too_big = parse_post_length(self.headers.get("Content-Length"), post_max_bytes(path, self.headers.get("Content-Type", "")))
        while length > 0 and not too_big:       # 안 읽고 닫으면 받는 쪽이 답을 못 읽고 끊긴다. 넘치는 것은 그 라우트도 안 읽는다(413)
            got = self.rfile.read(min(length, 1 << 20))
            length = length - len(got) if got else 0
        _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
        if self.path.startswith("/api/"):
            self._send_json(code, json.dumps({"error": why}, ensure_ascii=False))
        else:
            self._send_plain(code, why)
        return True

    def _pin_driver(self):
        """API 세션의 상자가 보낸 쓰기면 그 이슈에 구동기 표식을 단다(`driver.pin`, 이슈 #20637) → 이어 가도 되나. 쓰기보다 먼저 단다 —
        뒤에 달면 그 틈에 돈 tick 이 상자의 글로 Claude 를 띄운다. 못 달면 쓰지 않는다.

        토큰을 재는 곳(`_do_post`)보다 앞이라 여기서 쓰는 것은 머리 토큰이 맞은 요청뿐이다(`do_POST` 의 `may_pin`). 중계는 POST 마다 머리
        토큰을 싣는다. 봉한 번호를 넘긴 뒤에 부른다 — 표식은 글이 실제로 가는 이슈에 붙어야 한다."""
        if not driver.pins():
            return True
        m = re.match(r"/(?:api/)?(issues|decisions)/([0-9]{1,12})(?:[/?]|$)", self.path)
        if not m:
            return True
        try:
            conn = tracker.connect()
            try:
                iid = int(m.group(2))
                if m.group(1) == "decisions":
                    row = tracker.get_decision(conn, iid)
                    iid = row["issue_id"] if row else 0
                driver.pin(conn, iid)
            finally:
                conn.close()
            return True
        except sqlite3.Error as e:
            _log("POST", self.path, True, 503)
            self._send_plain(503, f"구동기 표식을 못 달아 적지 않았다: {e}")
            return False

    def do_POST(self):
        """POST 라우트. 본체는 `_do_post` — 여기는 **이슈 출처 심기**의 짝만
        맡는다(이슈 #619): 진입에서 심고 `finally` 로 지운다.

        심는 자리를 라우트마다가 아니라 여기 하나로 둔 이유는 사각이다 —
        라우트마다 짜면 새 라우트가 잊는 순간 그 경로가 조용히 `session`·
        `direct` 로 떨어져, 화면의 사각 표시가 **정상 경로에 거짓 양성**을
        찍는다(A2 가 피하려던 바로 그 자리). 라우트는 더 정확한 라벨을
        덧쓰기만 하면 되고, 지우는 책임은 지지 않는다."""
        _REQ.ua = self.headers.get("User-Agent", "")
        _REQ.logged = False
        _REQ.timer = ""
        _REQ.tjob = ""
        auth.bind_request(self.headers)
        driver.require(self.headers.get(driver.REQUIRE_HEADER), may_pin=auth.header_ok(self.headers))
        self._bind_relay_base()
        self._bind_scope()
        ui.bind_request_view(_view_read)     # do_GET 과 같다 — POST 가 그리는 화면도 같은 뿌리 값
        tracker.set_src(*self._req_src(), user=auth.acting_user())   # 사람 칸 — 콘솔은 비워 둔다(`acting_user`)
        tracker.set_src_mid(self._req_mid())    # 짝 기록(이슈 #20161 판 2) — 지우는 것은 아래 `clear_src`
        tracker.set_src_pc(self.headers.get(config.PC_HEADER))
        mgr = None
        try:
            if not self._guest_refused("POST") and not self._door_refused("POST") and not self._moved_refused():
                if _PREBUILD is not None and _human_press(self.path, self.headers):
                    _PREBUILD.press_begin()     # 누른 뒤에는 미리 지은 옛 화면을 안 낸다(이슈 #20669). 두 막이 뒤다 — 문 밖의 요청이 끄지 못하게
                    mgr = _PREBUILD
                self._forward_sealed()
                if self._pin_driver():
                    self._do_post()
                    self._secret_gate_note()
        except Exception as e:
            dbguard.alarm(e)            # do_GET 과 같다(이슈 #1837)
            raise
        finally:
            config.set_request_base(None)
            self._door_clear()
            _REQ.via = ""
            _REQ.timer = ""
            _REQ.tjob = ""
            _REQ.forwarded = ""
            driver.require("")
            auth.clear()
            tracker.clear_src()
            ui.set_request_path(None)
            ui.set_slot(False)
            ui.set_secwin(False)         # GET 의 finally 와 짝(이슈 #20243)
            ui.set_iwin(False)           # GET 의 finally 와 짝(이슈 #20445)
            ui.set_stage_slot(False)
            ui.set_domain_note(True)
            ui.clear_scope()
            ui.clear_request_view()
            if mgr is not None:
                mgr.press_end()
            teamsync.wake()     # 요청 하나 = 쓰기 몇 줄 — 보낼 칸 줄이 생겼으면 곧바로 보낸다(이슈 #2294 판 C)

    def _forward_sealed(self):
        """CLI 가 봉한 옛 번호로 친 쓰기를 새 팀 번호로 돌린다(이슈 #20080, `sealfwd`). 화면 폼(`web`)은 넘기지 않는다 —
        안내 카드가 새 번호를 가리킨다. `self.path` 의 경로만 갈아 끼운다(쿼리는 그대로) — 아래 라우터가 모두
        `self.path` 를 읽으므로 이 한 자리가 갈래 전부에 닿는다. 응답 머리는 `end_headers` 가 싣는다. 넘김 판정이
        깨지면 넘기지 않고 stderr 한 줄만 남긴다 — 쓰기 자체를 막지 않는다."""
        if self._req_src()[0] != "cli":
            return
        u = urllib.parse.urlsplit(self.path)
        if not sealfwd.candidate(u.path):           # 경로 꼴이 아니면 DB 를 열지 않는다 — CLI POST 마다 도는 자리다
            return
        try:
            conn = tracker.connect()
            try:
                fwd = sealfwd.forward(conn, u.path)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 넘김은 부가 기능이다
            print(f"[console] 봉한 번호 넘김 판정 실패({u.path}): {e}", file=sys.stderr)
            return
        if fwd is None:
            return
        new_path, old, new = fwd
        self.path = urllib.parse.urlunsplit(u._replace(path=new_path))
        _REQ.forwarded = f"{old}>{new}"

    def end_headers(self):
        """넘긴 요청(`_forward_sealed`)이면 어느 응답 갈래든 `sealfwd.FORWARD_HEADER` 를 싣는다 — 갈래마다 짜면 새
        갈래가 잊는다(`do_POST` 의 출처 심기와 같은 까닭). 거절한 응답(400 이상 — 토큰이 틀린 403 등)에는 싣지 않는다 —
        넘김 판정은 토큰 검사 앞이라, 실으면 인증 없는 요청이 봉한 번호의 대응을 알아낸다.

        머리를 쓰다 받는 쪽이 떠난 것을 알면 `ClientGone` 으로 올린다 — 302 처럼 `_send_bytes` 없이 머리만 쓰는 갈래가
        많아 갈래마다 잡지 않고 여기서 이름을 붙인다(이슈 #20067)."""
        fwd = getattr(_REQ, "forwarded", "")
        if fwd and (getattr(self, "_resp_code", None) or 0) < 400:
            self.send_header(sealfwd.FORWARD_HEADER, fwd)
        renew = getattr(_REQ, "door_cookie", "")
        if renew:                                # 등록한 기기의 쿠키 기한 늘리기(`_door_refused`, 이슈 #20757)
            _REQ.door_cookie = ""
            self.send_header("Set-Cookie", renew)
        try:
            super().end_headers()
        except (BrokenPipeError, ConnectionResetError) as e:
            self.close_connection = True
            raise ClientGone(str(e)) from e

    def _do_post(self):
        try:
            u = urllib.parse.urlparse(self.path)
        except ValueError:
            # 깨진 요청 대상(`http://[abc/x` 등) — 내부 오류(500)가 아니라 요청 탓이다(결정 20179.16)
            _log("POST", self.path, False, 400)
            self._send_plain(400, "요청 주소를 읽지 못했다")
            return
        try:
            ui.set_request_path(_app_path(u.path))   # do_GET 과 같다 — POST 가 그리는 화면도 같은 표식
            ui.set_domain_note(False)                # 이 주소는 도메인에서 GET 으로 못 연다(이슈 #20149)
            # 이슈 창 안 문서(이슈 #20445) — GET 과 같다. 판 안 폼은 action 에 `wdiw=1` 을 싣고 결과 화면과 302 착지가 같은 꼴로 선다
            ui.set_iwin((urllib.parse.parse_qs(u.query).get(ui.IWIN_PARAM) or [""])[0] == "1", post=True)
            ui.set_chrome((urllib.parse.parse_qs(u.query).get("chrome") or [""])[0] != "0" and not ui.iwin_on())
            ui.set_secwin(not ui.chrome_on() and (urllib.parse.parse_qs(u.query).get("secwin") or [""])[0] == "1")   # GET 과 같다
            # 칸 모드(이슈 #20088) — 칸 안 폼은 action 에 `wdslot=1` 을 싣는다(`web/slot.js`). 결과 화면과 302 착지가 칸 모드로 선다.
            ui.set_slot((urllib.parse.parse_qs(u.query).get(ui.SLOT_PARAM) or [""])[0] == "1")
            # 단계 칸 문서(이슈 #20200 판 2) — 칸 안 폼은 action 에 `wdstage=1` 을 싣는다(`web/stageslot.js`)
            ui.set_stage_slot((urllib.parse.parse_qs(u.query).get(ui.STAGE_PARAM) or [""])[0] == "1")
            ui.set_desk_boot(False)
            # GET 과 같다 — 라우트(`/op` 의 질의 합치기 등)는 셸 질의(`wdslot`·`desk`·`wdstage`·`stage`·`wdiw`)를 못 본다
            u = _drop_query_key(_drop_query_key(u, ui.SLOT_PARAM), desk.OFF_PARAM)
            u = _drop_query_key(_drop_query_key(u, ui.STAGE_PARAM), ui.STAGE_SHELL_PARAM)
            u = _drop_query_key(u, ui.IWIN_PARAM)
            limit = post_max_bytes(u.path, self.headers.get("Content-Type", ""))
            length, too_big = parse_post_length(self.headers.get("Content-Length"), limit)
            if too_big:
                # 본문은 읽지 않는다 — HTTP/1.0 이라 응답 후 연결이 닫힌다.
                # `/show/` 의 열쇠는 문을 켜지 않은 직접 주소에서 로그인 없이 읽는 자격이라 감사 로그에 남기지 않는다(아래 `/show/` 갈래와 같다)
                _log("POST", "/show/<key>/" if u.path.startswith(showroute.PREFIX) else self.path,
                     bool(self.headers.get("X-Watchdog-Token")), 413)
                msg = (f"본문이 {_limit_label(limit)} 상한을"
                       " 넘는다 — 저장되지 않았다")
                # 형식은 그 라우트의 403 과 같은 칸(post_resp_kind) — CLI 경로에
                # HTML 을 주면 셸 출력에 태그가 찍히고, /api 는 JSON 을 읽는다.
                if u.path.startswith(showroute.PREFIX):
                    # 표로 온 `/show/` 의 413 은 격리 머리를 달아야 글 없는 404 로 접히지 않는다(이슈 #20059 판 2)
                    sp = showroute.split(u.path)
                    showroute.send_error(self, showroute.front(self, sp[0]) if sp else "", 413, msg)
                    return
                if u.path.startswith(appdoor.PREFIX):
                    self._app_door_send(413, {"error": "big", "message": "요청 본문이 너무 크다"})
                    return
                if u.path.startswith(tooldoor.PREFIX):
                    # 바깥 도구 문의 413 도 v1 오류 꼴 JSON 이다(머리 셋 포함) — 도구는 `{"v","error","code"}` 만 읽는다
                    self._tool_door_send(413, {"v": tooldoor.API_VERSION, "error": msg, "code": tooldoor.ERRORS[400]}, {})
                    return
                self._send_error(413, msg, post_resp_kind(u.path))
                return
            if u.path.startswith(showroute.PREFIX):
                # 등록한 서버로 가는 POST(이슈 #20059 판 2) — 표로 온 사외만 받는다(그 밖 404, `showroute.handle`). 본문은
                # 사외 주소 되돌리기(`_relay_unrewrite_body`)를 거치지 않는다 — 대상 서버가 받을 바이트 그대로다.
                scode = showroute.handle(self, "POST", u, length)
                _log("POST", "/show/<key>/", bool(self.headers.get("X-Watchdog-Token")), scode)
                return
            route = POST_ROUTES.resolve("POST", u.path)
            # 사외 길의 `_relay_unrewrite_body` 가 본문을 먼저 읽으니 그 앞이다(같은 접두의 `code`·`qr` 은 앱 문이 아니다)
            app = u.path.startswith(appdoor.PREFIX) and route is not None and route.handler == "_app_door_post"
            if app and self._app_door_refused(u, length):
                return
            # 비밀값은 친 그대로 둔다 — 값에 든 주소를 되돌리면 다른 값이 저장된다(이슈 #20726). 주소를 가르는 갈래가 아니라(받는 것은 아래 표다) 이름으로 뺀다
            verbatim = secret_page.PATH_RE.fullmatch(u.path) is not None
            if not verbatim:
                length = self._app_door_read(u, lambda: self._relay_unrewrite_body(length)) if app else self._relay_unrewrite_body(length)
            if self._secret_gate(u, length):
                return
            if route is not None:
                # 표가 받은 라우트(이슈 #737) — 413 은 위에서 이미 갈랐다.
                self._run_post_route(route, u, length)
                return
            if u.path.startswith(config.OFFSITE_PATH):
                # 「이 머신 포트」 안내 화면의 「열기」(이슈 #20059 판 3) — 폼 토큰 뒤 `showreg.register` 하고 `/show/` 로 302.
                # 지금 꼴(`/offsite/<호스트:포트>`)의 POST 와 판정 밖은 404 다(`offsite_route`).
                raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
                code, body, loc = offsite_route("POST", u.path, u.query, urllib.parse.parse_qs(raw))
                if loc:
                    self.send_response(302)
                    self.send_header("Location", loc)
                    self.end_headers()
                    _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), 302)
                    return
                _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                self._send(code, body)
                return
            if u.path.startswith("/perm/"):
                # 권한 요청에 답하기(이슈 #1992) — 토큰 없는 유일한 POST 갈래다. 키가 자격이고 `/perm/<키>/answer` 꼴만
                # 받는다(그 밖은 404). 다른 경로가 이 갈래로 토큰 없이 열리지 않는다는 그물은 tests/test_permask_console.py.
                self._post_perm_answer(u, length)
                return
            raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
            form = urllib.parse.parse_qs(raw)
            if u.path == "/op":
                provided, name, params, confirm = parse_op_request(
                    urllib.parse.parse_qs(u.query), form,
                    self.headers.get("X-Watchdog-Token", ""))
                code, body = handle_op(provided, name, params, confirm)
                if code == 303:
                    # spec 의 `go`(이슈 #20311) — 성공한 동작은 「실행됨」 화면 대신 그 화면으로 보낸다. body 가 콘솔 안 주소다
                    self.send_response(303)
                    self.send_header("Location", body)
                    self.end_headers()
                    _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), 303)
                    return
            elif u.path == "/claude-run":
                provided = (form.get("token") or [""])[0]
                prompt = (form.get("prompt") or [""])[0]
                code, body = handle_claude_run(provided, prompt)
            elif u.path == "/code-inbox/send":
                # 코드 코멘트 보내기(이슈 #746). 쓰기는 codesend 한 곳 —
                # codeview 는 계속 POST 0 이다.
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, obj = 403, {"error": "토큰 불일치"}
                else:
                    code, obj = code_inbox_send((form.get("payload") or [""])[0])
                self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(),
                                 "application/json; charset=utf-8", (("X-Content-Type-Options", "nosniff"),))
                _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)
                return
            elif u.path == "/pending":
                provided = (form.get("token") or [""])[0]
                params = {"track": (form.get("track") or [""])[0],
                          "answer": (form.get("answer") or [""])[0]}
                code, body = handle_op(provided, "relay-answer", params, False)
            elif u.path == "/inbox/new":
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    code, body, loc = inbox.handle_new(form)
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path == "/inbox/team-marks":
                # 팀 포털 마크 불러오기(이슈 #2182) — `/inbox/<id>/<동작>` 갈래보다 먼저 잡는다(거기선
                # `parse_inbox_path` 가 404 로 접는다). 당기기 실패도 302 로 돌아가 토스트로 사유를 보인다.
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    try:
                        res = teammarks.pull()
                    except Exception as e:  # noqa: BLE001 — DB 장애도 화면 말로
                        code, body = 500, _page(f"팀 포털 마크를 담지 못했다: {e}",
                                                title="인박스", active="/inbox")
                    else:
                        self.send_response(302)
                        self.send_header("Location", "/inbox?" + teammarks.redirect_query(res))
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path.startswith("/delegate/"):
                # 맡길 거리(이슈 #1228) — 맡기기·묶어 맡기기·묶음 다시 띄우기. 인박스 갈래와 같은 꼴이다.
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    code, body, loc = delegate_view.handle_post(u.path, form)
                    invalidate_agents()
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path.startswith("/inbox/"):
                # 조각 기르기·발사·삭제(이슈 #354 태스크 3·4, #1444) — add·group·launch·delete.
                # /inbox/new 는 위 exact-match 분기가 먼저 잡아 여긴 절대
                # 안 온다.
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    loc = ""
                    iid, action = parse_inbox_path(u.path)
                    if iid is None:
                        code, body = 404, _page("없는 경로")
                    elif action == "add":
                        code, body, loc = inbox.handle_add(iid, form)
                    elif action == "group":
                        code, body, loc = inbox.handle_group(iid, form)
                    elif action == "delete":
                        code, body, loc = inbox.handle_delete(iid, form)
                    elif action == "promote":
                        # 이슈로만 올리기(이슈 #2182) — 세션 없이 승격만
                        code, body, loc = inbox.handle_promote(iid, form)
                    elif action == "launch":
                        code, body, loc = inbox.handle_launch(iid, form)
                        # 방금 띄운 세션이 8초 캐시 뒤에 숨으면 상세 화면이
                        # '종료됨'을 보여 준다 — /issues/<id>/session 과
                        # 같은 이유로 캐시를 비운다.
                        invalidate_agents()
                    else:
                        code, body = 404, _page("없는 경로")
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path == "/settings/save":
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    loc = ""
                    code, body, loc = settings_page.handle_save(form)
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path == "/keys/save":
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    loc = ""
                    code, body, loc = keys_page.handle_save(form)
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path in ("/todos/done", "/todos/undone"):
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    handler = todos.handle_done if u.path == "/todos/done" else todos.handle_undone
                    _c, text, loc = handler(form)
                    if loc is None:                  # fmt=json — 유예 전송이 리다이렉트를 따라가지 않게
                        self._send_json(200, text)
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 200)
                        return
                    self.send_response(302)
                    self.send_header("Location", loc or "/todos")
                    self.end_headers()
                    _log("POST", self.path,
                         bool(self.headers.get("X-Watchdog-Token")), 302)
                    return
            elif u.path in ("/notifications/read", "/notifications/pref"):
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    # loc 를 갈래 진입 전에 비운다 — 앞 분기의 잔값이 남으면
                    # 403 이 302 로 새어 나간다(다른 분기가 쓰는 패턴 그대로).
                    loc = ""
                    if u.path == "/notifications/read":
                        code, body, loc = notifications.handle_read(form)
                    else:
                        code, body, loc = notifications.handle_pref(form)
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif (u.path.startswith("/issues/") and "/file/" in u.path
                  and u.path.endswith("/note")):
                # 첨부 설명 고치기(이슈 #1288) — 첨부 삭제와 같은 폼 토큰 계약.
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    fiid, fid, _sub = parse_file_path(u.path)
                    if fiid is None:
                        code, body = 404, _page("없는 경로")
                    else:
                        code, body, loc = issue_file_view.handle_note(fiid, fid, form)
                        if loc:
                            self.send_response(302)
                            self.send_header("Location", loc)
                            self.end_headers()
                            _log("POST", self.path,
                                 bool(self.headers.get("X-Watchdog-Token")), 302)
                            return
            elif (u.path.startswith("/issues/") and "/file/" in u.path
                  and u.path.endswith("/delete")):
                # 첨부 삭제(이슈 #70 4항) — 리포트 삭제와 같은 폼 토큰 계약.
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    fiid, fid, _sub = parse_file_path(u.path)
                    if fiid is None:
                        code, body = 404, _page("없는 경로")
                    else:
                        code, body, loc = issues.handle_file_delete(
                            fiid, fid, form)
                        if loc:
                            self.send_response(302)
                            self.send_header("Location", loc)
                            self.end_headers()
                            _log("POST", self.path,
                                 bool(self.headers.get("X-Watchdog-Token")), 302)
                            return
            elif (u.path.startswith("/issues/") and "/report/" in u.path
                  and u.path.endswith("/delete")):
                # 리포트 삭제만 폼 토큰이다(화면 버튼) — 업로드(헤더 토큰)와
                # 다른 이유: 이건 브라우저가 보내는 폼이라 hidden 을 싣는다.
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    riid, rid, _sub = parse_report_path(u.path)
                    if riid is None:
                        code, body = 404, _page("없는 경로")
                    else:
                        code, body, loc = issues.handle_report_delete(
                            riid, rid, form)
                        if loc:
                            self.send_response(302)
                            self.send_header("Location", loc)
                            self.end_headers()
                            _log("POST", self.path,
                                 bool(self.headers.get("X-Watchdog-Token")), 302)
                            return
            elif "/log/" in u.path and u.path.startswith("/issues/"):
                # 로그 수정·삭제(이슈 #142 3항) — 다섯 세그먼트라 아래
                # `/log` 추가 분기·parse_issue_path 둘 다 못 받는다. 파서가
                # (None, ...) 이면 404 — file/report 하위 경로와 같은 꼴.
                provided = (form.get("token") or [""])[0]
                check_iid = parse_log_check_path(u.path)
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                elif check_iid is not None:
                    # 결정 글 미리 검사(이슈 #20059 판 3 리뷰) — 로그도 결정도 안 남긴다. 세션 셸이 읽게 평문이다.
                    code, body = issues.handle_log_check(check_iid, form)
                    _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                    self._send_plain(code, body)
                    return
                else:
                    loc = ""
                    iid, lid, sub = parse_log_path(u.path)
                    if iid is None:
                        code, body = 404, _page("없는 경로")
                    elif sub == "edit":
                        code, body, loc = issues.handle_log_edit(iid, lid,
                                                                 form)
                    else:
                        code, body, loc = issues.handle_log_delete(iid, lid,
                                                                   form)
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path.endswith("/log") and u.path.startswith("/issues/"):
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    loc = ""
                    iid, action = parse_issue_path(u.path)
                    if iid is None:
                        code, body = 404, _page("없는 경로")
                    else:
                        code, body, loc = issues.handle_log(iid, form)
                    if code == 422:
                        # 결정 글 검사 거절(이슈 #1498) — 세션 셸에 읽히게 평문으로 낸다(text/html 이면 태그가 찍힌다).
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 422)
                        self._send_plain(422, body)
                        return
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path.endswith("/decided") and u.path.startswith("/issues/"):
                # 세션이 스스로 정한 갈림길(이슈 #457) — 만들기와 닫기가 한 요청이다.
                # 로그 경로(`[결정 필요]` 접두)를 타면 handle_log 가 결정 카드 폰
                # 알림을 쏴, '답해달라'가 갔다가 곧바로 닫히는 거짓 알림이 된다.
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    loc = ""
                    iid, action = parse_issue_path(u.path)
                    if iid is None:
                        code, body = 404, _page("없는 경로")
                    else:
                        code, body, loc = decisions.handle_decided(iid, form)
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path.endswith("/settle") and u.path.startswith("/issues/"):
                # 묻지 않고 정하기(이슈 #20794) — 세션 셸이 첫 줄을 읽으니 거절도 평문이다.
                provided = (form.get("token") or [""])[0]
                iid, _action = parse_issue_path(u.path)
                if not auth.form_ok(provided):
                    code, body = 403, "토큰 불일치"
                elif iid is None:
                    code, body = 404, "없는 경로"
                else:
                    code, body = issues.handle_settle(iid, form, self._req_src()[2])
                _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                self._send_plain(code, body)
                return
            elif u.path.endswith("/said") and u.path.startswith("/issues/"):
                # 사람 말의 처리(이슈 #20836) — `/settle` 처럼 세션 셸이 읽으니 거절도 평문이다.
                provided = (form.get("token") or [""])[0]
                iid, _action = parse_issue_path(u.path)
                if not auth.form_ok(provided):
                    code, body = 403, "토큰 불일치"
                elif iid is None:
                    code, body = 404, "없는 경로"
                else:
                    code, body = issues.handle_said(iid, form, self._req_src()[2])
                _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                self._send_plain(code, body)
                return
            elif (u.path.endswith("/wait-decision")
                  and u.path.startswith("/issues/")):
                # 결정 재개 표식(이슈 #580) — CLI 와 두 화면의 토글이 같은 폼
                # POST 를 쓴다. 허용목록(parse_issue_path)에도 "wait-decision" 이
                # 있어야 한다 — 거기 없으면 이 갈래가 404 를 낸다. 이 갈래는
                # 정확한 경로만 받고, 끝 슬래시 변형은 아래 동작 표가 404 로
                # 접는다(이슈 #737 발견 5 — 전에는 handle_update 로 샜다).
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    loc = ""
                    iid, action = parse_issue_path(u.path)
                    if iid is None:
                        code, body = 404, _page("없는 경로")
                    else:
                        code, body, loc = decisions.handle_wait_decision(
                            iid, form)
                    if loc:
                        # 성공 본문은 경고 한 줄이거나 빈 글이다(이슈 #2006 판 2) — 302 를 따르지 않는 CLI 가
                        # 읽어 찍고, 화면 토글(브라우저)은 302 를 따라가 본문을 버린다.
                        warn = (body or "").encode()
                        self.send_response(302)
                        self.send_header("Location", loc)
                        if warn:
                            self.send_header("Content-Type", "text/plain; charset=utf-8")
                            self.send_header("Content-Length", str(len(warn)))
                        self.end_headers()
                        if warn:
                            self._write_body(warn)
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path.endswith("/session") and u.path.startswith("/issues/"):
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    loc = ""
                    iid, action = parse_issue_path(u.path)
                    if iid is None:
                        code, body = 404, _page("없는 경로")
                    elif (form.get("fmt") or [""])[0] == "json" and (form.get("quick") or [""])[0] == "1":
                        # 화면을 떠나지 않는 한 번 누름(이슈 #20795) — 띄우는 길은 아래와 같고 이번 누름의 결과를 JSON 으로 답한다
                        code, obj = issues.handle_session_press(iid, form)
                        invalidate_agents()
                        changes.begin()         # 방금 쓴 것까지 센 번호 — 화면이 제 쓰기를 「새 변경」으로 읽지 않게 한다(web/fresh.js `adopt`)
                        _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                        self._send_json(code, json.dumps({**obj, "fresh": list(changes.stamp())}, ensure_ascii=False))
                        return
                    elif (form.get("fmt") or [""])[0] == "json":
                        # 새 이슈 판의 띄우기 이어 하기(이슈 #2344 판 3, 문항 7) — 설정 기본값으로 띄우고 JSON 으로 답한다
                        code, obj = issues.handle_session_json(iid, form)
                        if obj.get("launched"):
                            invalidate_agents()
                        _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                        self._send_json(code, json.dumps(obj, ensure_ascii=False))
                        return
                    else:
                        code, body, loc = issues.handle_session_launch(iid, form)
                        # 방금 띄운 세션이 8초 캐시 뒤에 숨으면 상세 화면이
                        # '종료됨'을 보여 준다 — 사람은 재발사한다.
                        invalidate_agents()
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path == "/sessions/launch":
                # 세션 목록의 「다시 띄우기」(이슈 #1024·#1487) — 멈춘 회차의 다음 회차. 판정을 서버가 다시 한다.
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    code, msg, loc = sessionlist.handle_launch(form)
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
                    body = _page(msg or "띄우지 못했다", active="/sessions")
            elif u.path == "/team/held":
                # `/team` 의 단추 넷(이슈 #2294 판 C 3.10) — 다시 보내기·버리고 서버 것으로 맞추기·다시 올리기·지금 맞추기.
                # 「지금 맞추기」 CLI 길(`POST /team/sync`)은 헤더 토큰 표 갈래라 폼은 여기로 온다.
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치", active="/issues")
                else:
                    code, loc = team_page.handle_post((form.get("action") or [""])[0], form)
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
                    body = _page("모르는 동작이거나 줄 번호가 틀렸다 — /team 에서 다시 눌러라", active="/issues")
            elif u.path.startswith(asks_page.DRAFT_PREFIX) and (asks_page.parse_draft_path(u.path) or (0, ""))[1] == asks_page.SEND:
                # 팀원 요청 보내기(이슈 #20494 판 2 Task 7) — 사람이 화면에서 누른 폼만 받는다. 명령 출처 머리나 세션 머리가 실렸으면
                # (꼴이 어긋나 `_req_src` 가 `web` 으로 접은 머리까지) 서버를 부르지 않고 403. 보냈으면 303 으로 그 요청 이슈 화면.
                provided = (form.get("token") or [""])[0]
                src = self._req_src()
                if self.headers.get("X-Watchdog-Src") or self.headers.get("X-Watchdog-Session"):
                    src = ("cli", src[1], src[2] or "head")
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치", active=asks_page.PATH)
                else:
                    code, body, loc = asks_page.handle_send(asks_page.parse_draft_path(u.path)[0], form, src)
                    if code == 303:
                        self.send_response(303)
                        self.send_header("Location", ui.addr(loc))
                        self.end_headers()
                        _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), 303)
                        return
            elif u.path == usage_page.CLEAR_PATH:
                # 팀 사용량 「올린 것 지우기」(이슈 #20436 판 4) — 확인 카드(`/usage?tab=team&clear=1`)를 거친 사람 누름만 받는다
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                elif (form.get("confirm") or [""])[0] != "1":
                    code, body = 400, _page("지우기는 확인 카드를 거쳐야 한다", title=usage_page.TITLE, active=usage_page.home()[0])
                else:
                    code, body = usage_page.handle_clear()
            elif u.path == usage_page.PACE_PATH:
                # 처리량 단계 고르기(이슈 #20511 판 2, 판단 40) — 사람이 화면에서 누른 폼만 받는다. 명령 출처·세션 머리가 실렸으면 403
                # (단계는 사람 손잡이다 — 팀원 요청 보내기와 같은 꼴, 계획 D10). 되돌리기 쉬워 확인 카드는 없다(설계 4절).
                provided = (form.get("token") or [""])[0]
                if (not auth.form_ok(provided) or self.headers.get("X-Watchdog-Src")
                        or self.headers.get("X-Watchdog-Session")):
                    code, body = 403, _page("토큰 불일치")
                else:
                    code, loc = usage_page.handle_pace(form)
                    part = ""
                    if code == 303 and (form.get("part") or [""])[0] == "1":
                        # 스크립트가 고르면 갈아 끼울 띠만 바로 준다(이슈 #20541). 못 그려도 고름은 이미 섰다 — 303 길로 간다
                        try:
                            part = usage_page.pace_part(loc, auth.page_token())
                        except Exception as e:  # noqa: BLE001
                            print(f"[usage] 처리량 띠 조각을 못 그렸다: {e.__class__.__name__}: {e}", file=sys.stderr)
                    if part:
                        code, body = 200, part
                    elif code == 303:
                        self.send_response(303)
                        self.send_header("Location", ui.addr(loc))
                        self.end_headers()
                        _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), 303)
                        return
                    else:
                        body = _page(loc, title=usage_page.TITLE, active=usage_page.home()[0])
            elif u.path in ("/sessions/stop", "/sessions/cleanup"):
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    code, body, loc = (
                        handle_sessions_stop(form)
                        if u.path == "/sessions/stop"
                        else handle_sessions_cleanup(form))
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif (u.path.endswith("/session/kill")
                  and u.path.startswith("/issues/")):
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    loc = ""
                    iid, action = parse_issue_path(u.path)
                    if iid is None:
                        code, body = 404, _page("없는 경로")
                    else:
                        code, body, loc = issues.handle_session_kill(iid, form)
                        invalidate_agents()    # 발사와 같은 이유(캐시가 죽은 세션을 살려 보인다)
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path == "/batch/new":
                # 컬렉션 수준 경로다 — /merge/auto 와 같은 이유로
                # parse_batch_path(`<id>/<action>`) 앞에서 잡는다. 뒤 분기로
                # 보내면 "new" 가 비십진이라 404 로 떨어진다.
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    code, body, loc = batch.handle_new(form)
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path.startswith("/batch/team/"):
                # 팀 작업 켜고 끄기·지금 실행·일정(이슈 #20223 판 3, 결정서 P14) — 서버가 일정과 장부를 들고 실행기가 돌린다. 끄기·지금 실행은
                # 확인 1단. 숫자 잡 경로(`parse_batch_path`) 앞에서 잡는다. 감사 줄 꼬리에 ` tjob=<작업 id>:<동작>:ok` 를 남긴다(`_log`).
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    jid, action = teamjobs.parse_path(u.path)
                    loc = ""
                    if jid is None:
                        code, body = 404, _page("없는 경로", active="/batch")
                    else:
                        code, body, loc, mark = teamjobs.handle(jid, action, form)
                        _REQ.tjob = mark
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path.startswith("/batch/timer/"):
                # 타이머 켜고 끄기·지금 실행(이슈 #20223 판 2, 화면 결정서 T19) — 확인 1단을 거친다. 숫자 잡 경로
                # (`parse_batch_path`) 앞에서 잡는다. 실제로 systemctl 을 부른 요청은 감사 줄 꼬리에 결과를 남긴다.
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    parts = u.path.strip("/").split("/")
                    loc = ""
                    if len(parts) != 4:
                        code, body = 404, _page("없는 경로", active="/batch")
                    else:
                        code, body, loc, mark = batch.handle_timer(parts[2], parts[3], form)
                        _REQ.timer = mark
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path.startswith("/batch/"):
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    jid, action = batch.parse_batch_path(u.path)
                    loc = ""
                    if jid is None:
                        code, body = 404, _page("없는 경로", active="/batch")
                    elif action == "toggle":
                        code, body, loc = batch.handle_toggle(jid, form)
                    elif action == "run":
                        code, body, loc = batch.handle_run(jid, form)
                    elif action == "schedules":
                        code, body, loc = batch.handle_schedules(jid, form)
                    elif action == "delete":
                        code, body, loc = batch.handle_delete(jid, form)
                    else:
                        code, body = 404, _page("없는 경로", active="/batch")
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path.startswith("/decisions/"):
                # 결정 답·되돌림(이슈 #404 Task 5) — /batch/·/inbox/ 와 같은
                # 모양이다: 모듈이 자기 경로 파서를 갖고(parse_decision_path),
                # id 가 안 읽히면(비십진·자릿수 상한으로 int() 가 던지는
                # 경우 포함) 404 로 접는다 — raw int() 를 그대로 쓰면 500 이
                # 새던 자리다(parse_issue_path·batch.parse_batch_path 가 같은
                # 교훈을 남겼다).
                provided = (form.get("token") or [""])[0]
                did, action = decisions.parse_decision_path(u.path)
                if action == "flip":
                    # 세션이 정한 것을 뒤집기(이슈 #20794) — 화면이 그 자리에서 읽는 JSON 이다(거절과 403 까지)
                    code, got = decisions.handle_flip(did, form) if auth.form_ok(provided) else (403, {"error": "토큰 불일치"})
                    self._send_json(code, json.dumps(got, ensure_ascii=False))
                    _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
                    return
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    loc = ""
                    if did is None:
                        code, body = 404, _page("없는 경로")
                    elif action == "reopen":   # answer 는 표 라우트(`_post_decision_answer`, 이슈 #2394)로 옮겼다
                        code, body, loc = decisions.handle_reopen(did, form)
                    elif action == "defer":     # 밀어두기·되올리기(이슈 #1936)
                        code, body, loc = decisions.handle_defer(did, form)
                    else:
                        code, body = 404, _page("없는 경로")
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path.startswith("/merge/"):
                # 머지 큐 승인·취소·재시도·자동 토글(이슈 #107 6항·#113) —
                # batch 조작과 같은 꼴(폼 토큰 + <id>/<action> 파서 + 허용
                # 액션만).
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    loc = ""
                    if u.path == "/merge/auto":
                        # 컬렉션 수준 경로 — /issues/reorder 와 같은 이유로
                        # parse_merge_path 앞에서 잡는다. 그쪽으로 보내면
                        # 'auto' 가 비십진이라 404 로 떨어진다.
                        code, body, loc = merge_queue.handle_auto_toggle(form)
                    elif u.path == "/merge/push":
                        # 「지금 push」(이슈 #240 B2) — /merge/auto 와 같은
                        # 컬렉션 수준 경로. 확인 1단·강행 체크는 핸들러가
                        # 폼으로 가른다.
                        code, body, loc = merge_queue.handle_push(form)
                    elif u.path == "/merge/resume":
                        # 게이트 red 정지 해제 — /merge/auto 와 같은 컬렉션
                        # 수준 경로다(항목 id 가 없다). 정지가 저장소별이 된
                        # 뒤로 대상은 `?repo=` 로 온다(#170) — 이름은 그대로
                        # 두고 인자만 더했다. 인자 없는 호출은 기본 저장소라
                        # 옛 동작 그대로다. **두 번째 이름을 만들지 마라**:
                        # 화면(`_halt_card` 의 form action)이 안 쓰는 경로는
                        # 그물이 지키는 죽은 표면이 된다.
                        code, body, loc = merge_queue.handle_resume(
                            form,
                            (urllib.parse.parse_qs(u.query).get("repo")
                             or [""])[0])
                    else:
                        rid, action = merge_queue.parse_merge_path(u.path)
                        if rid is None:
                            code, body = 404, _page("없는 경로",
                                                    active="/merge")
                        elif action == "run":
                            code, body, loc = merge_queue.handle_run(rid, form)
                        elif action == "cancel":
                            code, body, loc = merge_queue.handle_cancel(
                                rid, form)
                        elif action == "approve":
                            code, body, loc = merge_queue.handle_approve(
                                rid, form)
                        elif action == "retry":
                            code, body, loc = merge_queue.handle_retry(
                                rid, form)
                        elif action == "dismiss":
                            code, body, loc = merge_queue.handle_dismiss(
                                rid, form)
                        elif action == "kick":
                            # 워커 깨우기(이슈 #1139 마크 2) — 상태는 안 바꾸고 spawn_worker 만
                            code, body, loc = merge_queue.handle_kick(
                                rid, form)
                        elif action == "bump":
                            # 다음 차례로 당기기(이슈 #2362) — 순서만 바꾼다, 팀 모드는 핸들러가 409
                            code, body, loc = merge_queue.handle_bump(
                                rid, form)
                        elif action == "repair":
                            # 수리 세션 띄우기(이슈 #20252) — 정지 카드의 둘째 걸음, 워커의 수리 발사를 그대로 탄다
                            code, body, loc = merge_queue.handle_repair(
                                rid, form)
                        elif action == "uncertain-clear":
                            # 확인 불가 풀기(팀 콘솔 P2) — 죽은 워커의 머지를 재지 못해 선 저장소 큐
                            code, body, loc = merge_queue.handle_uncertain_clear(
                                rid, form)
                        else:
                            code, body = 404, _page("없는 경로",
                                                    active="/merge")
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif (u.path.startswith("/projects/") and "/file/" in u.path
                  and u.path.endswith("/note")):
                # 프로젝트 첨부 설명 고치기(이슈 #1288) — 삭제 분기와 같은 이유로
                # 일반 /projects/ 분기보다 앞이다.
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    pkey, pfid, _sub = parse_project_file_path(u.path)
                    if pkey is None:
                        code, body = 404, _page("없는 경로")
                    else:
                        code, body, loc = project_file.handle_note(pkey, pfid, form)
                        if loc:
                            self.send_response(302)
                            self.send_header("Location", loc)
                            self.end_headers()
                            _log("POST", self.path,
                                 bool(self.headers.get("X-Watchdog-Token")), 302)
                            return
            elif (u.path.startswith("/projects/") and "/file/" in u.path
                  and u.path.endswith("/delete")):
                # 프로젝트 첨부 삭제(이슈 #240 1항) — 이슈 첨부 삭제와 같은
                # 폼 토큰 계약. 아래 일반 /projects/ 분기보다 **앞**이어야
                # 한다(거기선 action 'file/<fid>/delete' 가 404 로 떨어진다).
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    pkey, pfid, _sub = parse_project_file_path(u.path)
                    if pkey is None:
                        code, body = 404, _page("없는 경로")
                    else:
                        code, body, loc = projects.handle_file_delete(
                            pkey, pfid, form)
                        if loc:
                            self.send_response(302)
                            self.send_header("Location", loc)
                            self.end_headers()
                            _log("POST", self.path,
                                 bool(self.headers.get("X-Watchdog-Token")), 302)
                            return
            elif u.path == "/projects/new" or u.path.startswith("/projects/"):
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    loc = ""
                    if u.path == "/projects/new":
                        code, body, loc = projects.handle_create(form)
                    else:
                        key, action = projects.parse_project_path(u.path)
                        if key is None:
                            code, body = 404, _page("없는 경로",
                                                    active="/projects")
                        elif action == "edit":
                            code, body, loc = projects.handle_edit(key, form)
                        elif action == "context":
                            code, body, loc = projects.handle_context_add(
                                key, form)
                        elif action == "revert":
                            code, body, loc = projects.handle_revert(key, form)
                        elif action == "milestone":
                            code, body, loc = projects.handle_milestone_add(
                                key, form)
                        elif action == "milestone/delete":
                            code, body, loc = projects.handle_milestone_delete(
                                key, form)
                        elif action == "milestone/date":
                            # 달력 보기 끌기·날짜 폼. fetch 전용이라 302
                            # 없이 평문 'ok'/사유를 그대로 낸다. 이쪽 else 는
                            # 404 라 /issues 쪽 같은 덮어쓰기 사고는 없지만,
                            # 배선 자체는 테스트로 고정한다.
                            code, body, loc = projects.handle_milestone_date(
                                key, form)
                        elif action == "person":
                            code, body, loc = projects.handle_person_add(
                                key, form)
                        elif action == "person/delete":
                            code, body, loc = projects.handle_person_delete(
                                key, form)
                        elif action == "delete":
                            code, body, loc = projects.handle_delete(key, form)
                        elif action == "file":
                            # 첨부 업로드는 raw(multipart) 분기 전용 — 이슈
                            # 쪽 안전망과 같은 이유(선행 판정이 바뀌는 순간
                            # 폼 본문이 다른 핸들러로 새는 것을 막는다).
                            code, body = 400, _page(
                                "첨부 업로드는 multipart 전용이다 — 상세의 "
                                "파일 올리기 폼을 써라", active="/projects")
                        else:
                            code, body = 404, _page("없는 경로",
                                                    active="/projects")
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            elif u.path.startswith("/issues/"):
                # `/issues/new` 는 라우트 표(`_post_issue_new`, 이슈 #2344 판 3)가 받는다 — 본문 꼴 둘(multipart·urlencoded)
                provided = (form.get("token") or [""])[0]
                if not auth.form_ok(provided):
                    code, body = 403, _page("토큰 불일치")
                else:
                    loc = ""
                    if u.path == mineadd.PATH:
                        # 「내가 할 일」 한 줄 담기·되돌리기(이슈 #20152 판 2) — reorder 와 같은 컬렉션 수준 경로라
                        # parse_issue_path 앞에서 잡는다. fetch 는 JSON, JS 없는 폼은 302
                        code, body, loc = mineadd.handle_add(form)
                    elif u.path == "/issues/reorder":
                        # fetch 전용 — 302 없이 평문 'ok'/오류를 그대로 낸다.
                        # parse_issue_path 로 보내면 'reorder' 가 비십진이라
                        # 404 로 떨어지므로 반드시 이 앞에서 잡는다.
                        code, body, loc = issues.handle_reorder(form)
                    elif u.path == "/issues/pin-order":
                        # 차례별 보기 고정 구획 끌기 저장(이슈 #20011) — reorder 와 같은 fetch 전용 평문, 같은 이유로
                        # parse_issue_path 앞에서 잡는다
                        code, body, loc = issues.handle_pin_order(form)
                    elif u.path in oldissues.WRITE_PATHS:
                        code, body, loc = old_write_gone()
                    elif u.path == "/issues/scan-act":
                        # 일정 진단 탭 쓰기 액션(이슈 #51 — 병합·사슬·무시·
                        # 에픽·정체 일괄). reorder 와 같은 이유로
                        # 컬렉션 수준 경로라 parse_issue_path 앞에서 잡는다.
                        code, body, loc = plan.handle_scan_act(form)
                    elif parse_issue_path(u.path)[1] == askcard.TURN_ACTION:
                        # 팀원 요청 공 넘기기(이슈 #20494 판 2 Task 6) — 사람이 화면에서 누른 폼만 받는다. 명령 출처 머리나 세션 머리가
                        # 실렸으면(꼴이 어긋나 `_req_src` 가 `web` 으로 접은 머리까지) 서버를 부르지 않고 403. 서버가 받으면 303 으로 카드.
                        iid = parse_issue_path(u.path)[0]
                        src = self._req_src()
                        if self.headers.get("X-Watchdog-Src") or self.headers.get("X-Watchdog-Session"):
                            src = ("cli", src[1], src[2] or "head")
                        code, body, loc = askcard.handle_post(iid, form, src)
                        if code == 303:
                            self.send_response(303)
                            self.send_header("Location", ui.addr(loc))
                            self.end_headers()
                            _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), 303)
                            return
                        loc = ""
                    elif parse_issue_path(u.path)[1] == askcard.DRAFT_ACTION:
                        # 답 초안 세션 띄우기(이슈 #20494 판 3 Task 6) — 공 넘기기와 같은 막이: 명령 출처 머리나 세션 머리가 실렸으면 403(행을
                        # 쓰지 않는다). 띄웠으면 303 으로 카드, 못 띄우는 까닭이 있으면 409 와 그 까닭을 단 카드.
                        iid = parse_issue_path(u.path)[0]
                        src = self._req_src()
                        if self.headers.get("X-Watchdog-Src") or self.headers.get("X-Watchdog-Session"):
                            src = ("cli", src[1], src[2] or "head")
                        code, body, loc = askcard.handle_draft(iid, form, src)
                        if code == 303:
                            self.send_response(303)
                            self.send_header("Location", ui.addr(loc))
                            self.end_headers()
                            _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), 303)
                            return
                        loc = ""
                    else:
                        # `/issues/<id>[/<동작>]` — 동작 표(ISSUE_FORM_ACTIONS)가
                        # 고른다. 표에 없는 동작은 404 다(handle_update 로 안 샌다).
                        iid, action = parse_issue_path(u.path)
                        code, body, loc = issue_form_action(iid, action, form)
                    if loc:
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        _log("POST", self.path,
                             bool(self.headers.get("X-Watchdog-Token")), 302)
                        return
            else:
                code, body = 404, _not_found(u.path)
        except ClientGone:
            # GET 과 같다 — 받는 쪽이 먼저 끊은 응답은 500·traceback 이 아니라 499 한 줄(이슈 #20014)
            if not getattr(_REQ, "logged", False):
                _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), CLIENT_GONE_CODE)
            return
        except Exception:
            # GET 의 바깥 except 와 같은 이유다(이슈 #734 발견 6). journal 에
            # traceback 을 남기지 않으면 POST 500 이 흔적 0 으로 묻힌다.
            traceback.print_exc()
            code, body = 500, _page("내부 오류")
        _log("POST", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
        self._send(code, body)

    def log_message(self, *a):
        pass

    def _talk_page(self, iid, q):
        """대화 면 페이지(이슈 #2245 설계 6.1)의 (code, body) — 머리 줄·빈 흐름 틀·바닥 칸. 흐름은 페이지 JS 가 `talk/flow` 로
        받는다. 정보 면 GET 과 같은 자격으로 커밋을 한 번 찾아 메모를 채우고(`render_page`), 응답 뒤 열람을 적는다(이슈 #1327
        B4 — 대화 면을 연 것도 그 이슈를 본 것이다). `/issues/<id>/talk` 와 조수 대화 `/secretary/<id>`(이슈 #20111 판 3)가 같이 쓴다."""
        agents, _agents_err = _agents_shown()
        reg, _reg_err = _registry_shown()
        code, body = talkview.render_page(auth.page_token(), iid, session=(q.get("session") or [""])[0],
                                          agents=agents, registry=reg)
        if code == 200:
            self._record_view(iid)
        return code, body

    def _is_plain_chat(self, iid):
        """이슈 없이 연 대화인가(이슈 #20544) — 이슈가 된 대화는 아니다."""
        conn = tracker.connect()
        try:
            row = plainchat.get(conn, iid)
        finally:
            conn.close()
        return bool(row) and row["kind"] == tracker.CHAT_KIND

    def _moved_chat(self, iid):
        """대화로 시작해 팀으로 올린 옛 번호면 새 번호, 아니면 None(이슈 #20544) — 일과 머지가 새 번호에서 이어지므로 대화도 거기서 연다."""
        conn = tracker.connect()
        try:
            return teampromote.promoted_to(conn, iid) if plainchat.get(conn, iid) is not None else None
        finally:
            conn.close()

    def _bare_talk(self):
        """`/talk/<번호>` 를 두 칸 틀 없이 대화 면 그대로 낼 요청인가 — 폰(단계 껍데기가 이미 iframe 한 겹이다)과 따로 창."""
        return (ui.stage_slot_on() or ui.iwin_on() or not ui.chrome_on() or self.headers.get("Sec-CH-UA-Mobile") == "?1"
                or "Mobi" in (self.headers.get("User-Agent") or ""))

    def _get_plain(self, u, q):
        """GET /talk — 대화 목록과 새 대화 칸(이슈 #20544)."""
        return 200, plainpage.render_page(auth.page_token(), q=q, agents=_agents_shown()[0])

    def _call_reply(self, method, code, obj):
        _log(method, self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _get_call(self, u, q):
        """GET /call/now · /call/words · /call/down/<cid>?after=<n> — 통화(이슈 #20871). 헤더 토큰을 여기서 잰다. 직접 답했으니 None."""
        if not auth.header_ok(self.headers):
            _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 403)
            self._send_json(403, '{"error": "토큰 불일치"}')
            return None
        if u.path == "/call/now":
            self._call_reply("GET", *calldoor.now())
            return None
        if u.path == "/call/words":
            self._call_reply("GET", *calldoor.words(auth.acting_user()))
            return None
        code, got = calldoor.down(u.path, (q.get("after") or ["0"])[0])
        if code == 200:
            _plugin_stream(self, 200, got, calldoor.CTYPE)
        else:
            self._call_reply("GET", code, got)
        return None

    def _post_call_start(self, u, length):
        """POST /call/start — 통화를 건다."""
        self._call_reply("POST", *calldoor.start(self.rfile.read(length) if length else b"", auth.acting_user()))

    def _post_call_up(self, u, length):
        """POST /call/up/<cid>/<seq> — 소리 조각. 초에 다섯 번 오므로 요청 기록(`_log`)에 남기지 않는다."""
        code, obj = calldoor.up(u.path, self.rfile.read(length) if length else b"")
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_call_act(self, u, length):
        """POST /call/act/<cid> — 통화 중 버튼."""
        self._call_reply("POST", *calldoor.act(u.path, self.rfile.read(length) if length else b""))

    def _term_near(self):
        """터미널을 허락하는 쪽인가(이슈 #20898) — 직접 주소의 문이 켜져 있고 그 쿠키가 등록한 기기일 때만. 통과 쿠키(헤드리스 브라우저)와 명령의 토큰은
        아니다. 확인할 수 없으면 아니다."""
        if not _device_here() or config.any_ticket():
            return False
        try:
            device = self._door_who() if devdoor.active() else None
        except (devdoor.DoorUnknown, sqlite3.Error, OSError):
            return False
        return device is not None and device.kind == "device"

    def _term_stranger(self):
        """표나 손님이나 보는 사람으로 온 요청인가 — 터미널의 길도, 여는 자리도 보이지 않는다."""
        return bool(config.any_ticket() or tlsserve.relay_guest(self) or tlsserve.relay_viewer(self))

    def _term_on(self):
        """`/term` 길이 이 요청에 있나 — 기능이 켜져 있고 표나 손님이나 보는 사람의 요청이 아니다."""
        if self._term_stranger():
            return False
        with contextlib.closing(auth.light_connect()) as conn:
            return termkeys.on(conn)

    def _get_term(self, u, q):
        """GET /term?pc=<이름> — 터미널 화면. 꺼졌거나 사본 DB 면 켜는 자리로 보내는 404, 모르는 PC 와 윈도우 PC 도 404 다. 표나 손님이나 보는 사람으로 온
        요청에는 글 없는 404 를 준다. 직접 답했으니 None."""
        stranger = self._term_stranger()
        name, code, html = (q.get("pc") or [""])[0], 404, ""
        phone = self.headers.get("Sec-CH-UA-Mobile") == "?1" or "Mobi" in (self.headers.get("User-Agent") or "")
        if not stranger and not self._term_on():
            html = term_view.closed("off", phone=phone)
        elif not stranger:
            with contextlib.closing(tracker.connect()) as conn:
                places = termhosts.places(conn, pcs.current_board())
                domain, keep, idle = (defaults.get(conn, k) for k in ("term.domain", "term.keep_min", "term.idle_min"))
            place = next((p for p in places if p["name"] == name), None)
            if place is None or place["kind"] == "windows":
                html = term_view.closed("unknown" if place is None else "windows", phone=phone)
            else:
                relay = config.request_is_relay()
                way = ("domain" if domain else "nodom") if relay else "near" if self._term_near() else "direct"
                code, html = 200, term_view.page(place, token=auth.page_token(), phone=phone, state={
                    "way": way, "keep": int(keep), "idle": int(idle), "others": places, "direct": config.OPS_SVC_BASE})
        self._send_bytes(code, html.encode(), "text/html; charset=utf-8", (("Cache-Control", "no-store"),))
        _log("GET", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _term_call(self, length, fn):
        """`/term/pair/`·`/api/term/` 의 공통 — 꺼져 있으면 404, 표나 손님으로 온 요청도 404(`_guest_refused` 가 먼저 끊지만 터미널의 뿌리라 한 겹 더 잰다).
        `fn(본문)` 이 (코드, 객체)를 낸다. 요청 기록에는 경로만 남는다 — 본문에 여섯 자리가 든다."""
        data = self.rfile.read(length) if length else b""
        path = urllib.parse.urlparse(self.path).path
        try:
            code, obj = fn(data) if self._term_on() else termkeys.OFF
        except Exception as e:  # noqa: BLE001 — 오류도 JSON 이다
            traceback.print_exc()
            code, obj = 500, {"error": f"처리하지 못했다: {e.__class__.__name__}"}
        _log("POST", path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_term_pair(self, u, length):
        """POST /term/pair/<걸음> — 기기 허락의 걸음. 헤더 토큰은 표가 이미 쟀다."""
        self._term_call(length, lambda data: termkeys.pair(
            u.path[len(termkeys.PAIR_PREFIX):], data, relay=config.request_is_relay(), near=self._term_near,
            label=devdoor.default_label(self.headers.get("User-Agent"))))

    def _post_term_set(self, u, length):
        """POST /settings/term/<일> — 설정 「PC 에 붙기」 카드. 토큰은 본문 필드라 여기서 잰다. 표나 손님이나 보는 사람으로 온 요청은 404 다. 꺼져 있어도
        답한다(켜는 길이다). 빈 칸도 값이라 폼을 빈 값까지 읽는다."""
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        form, token = urllib.parse.parse_qs(raw, keep_blank_values=True), auth.page_token()
        if config.any_ticket() or tlsserve.relay_guest(self) or tlsserve.relay_viewer(self):
            code, out = 404, {"error": "없는 주소다"}
        elif not auth.form_ok((form.get("token") or [""])[0]):
            code, out = 403, {"error": "토큰이 맞지 않는다. 화면을 다시 연다."}
        else:
            try:
                me, label = self._door_me(), devdoor.default_label(self.headers.get("User-Agent"))
                code, out = termset_view.handle(u.path[len(termset_view.PREFIX):], form, relay=config.request_is_relay(), me=me,
                                                draw=lambda ask: settings_page.term_card(token, me, label, ask))
            except Exception as e:  # noqa: BLE001 — 오류도 JSON 이다
                traceback.print_exc()
                code, out = 500, {"error": f"처리하지 못했다: {e.__class__.__name__}"}
        self._send_json(code, json.dumps(out, ensure_ascii=False))
        _log("POST", u.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _post_term_open(self, u, length):
        """POST /term/open — 터미널의 채널을 맺는다."""
        self._term_call(length, lambda data: termdoor.open_(data, relay=config.request_is_relay()))

    def _term_pipe(self, fn):
        """`/term/up/`·`/term/down/` 의 공통 — 초에 여러 번 오므로 요청 기록(`_log`)에 안 남긴다. 터진 것은 이름만 적는다."""
        try:
            return fn() if self._term_on() else termkeys.OFF
        except Exception as e:  # noqa: BLE001 — 오류도 JSON 이다
            print(f"console: 터미널의 글 — {type(e).__name__}", file=sys.stderr, flush=True)
            return 500, {"error": f"처리하지 못했다: {type(e).__name__}"}

    def _post_term_up(self, u, length):
        """POST /term/up/<채널> — 잠근 글 하나. 헤더 토큰은 표가 이미 쟀다."""
        data = self.rfile.read(length) if length else b""
        code, obj = self._term_pipe(lambda: termdoor.up(termdoor.UP_RE.fullmatch(u.path)[1], data, relay=config.request_is_relay()))
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _get_term_down(self, u, q):
        """GET /term/down/<채널>?after=<번호> — 잠근 화면 글, 없으면 20초(창이 많으면 2초)까지 기다린다. 헤더 토큰을 여기서 잰다. 직접 답했으니 None."""
        after = (q.get("after") or ["0"])[0]
        if not auth.header_ok(self.headers):
            code, got = 403, {"error": "토큰 불일치"}
        else:
            code, got = self._term_pipe(lambda: termdoor.down(termdoor.DOWN_RE.fullmatch(u.path)[1], int(after), relay=config.request_is_relay())
                                        if re.fullmatch(r"[0-9]{1,15}", after) else (400, {"error": "번호가 숫자가 아니다"}))
        if isinstance(got, bytes):
            self._send_bytes(code, got, "application/octet-stream", (*_NOSNIFF, ("Cache-Control", "no-store")))
        else:
            self._send_json(code, json.dumps(got, ensure_ascii=False))
        return None

    def _post_api_term(self, u, length):
        """POST /api/term/<일> — `watchdog term`. 화면의 토큰과 중계로 온 요청은 받지 않는다."""
        self._term_call(length, lambda data: termkeys.api(
            u.path[len(termkeys.API_PREFIX):], urllib.parse.parse_qs(data.decode("utf-8", "replace"), keep_blank_values=True),
            trusted=auth.file_token_ok(self.headers) and not config.request_is_relay()))

    def _get_here(self, u, q):
        """GET /here/list?url= · /here/names · /here/<id>[?url=] — 여기서 묻기(이슈 #20628). 헤더 토큰을 여기서 잰다. 직접 답했으니 None."""
        if not auth.header_ok(self.headers):
            _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 403)
            self._send_json(403, '{"error": "토큰 불일치"}')
            return None
        url = (q.get("url") or [""])[0]
        m = herask_run.ID_RE.fullmatch(u.path)
        if m:
            _plugin_stream(self, 200, herask_run.follow(m[1], url), herask_run.CTYPE)
            return None
        try:
            code, obj = 200, herask_run.listing(url) if u.path == "/here/list" else herask_run.names()
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            code, obj = 500, {"error": f"읽지 못했다: {e.__class__.__name__}"}
        _log("GET", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))
        return None

    def _post_here_ask(self, u, length):
        """POST /here/ask — 답을 NDJSON 으로 흘린다. 읽는 쪽이 떠나도 부름은 끝까지 돈다(`herask_run`)."""
        try:
            body = json.loads(self.rfile.read(length) if length else b"")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            _log("POST", self.path, True, 400)
            self._send_json(400, '{"error": "본문이 JSON 이 아니다"}')
            return
        _plugin_stream(self, 200, herask_run.ask(body), herask_run.CTYPE, method="POST")

    def _post_here_stop(self, u, length):
        """POST /here/<id>/stop — 도는 물음을 끊는다. 이미 끝났으면 `ok` 가 거짓이다."""
        if length:
            self.rfile.read(length)
        ok = herask_run.stop(int(herask_run.STOP_RE.fullmatch(u.path)[1]))
        _log("POST", self.path, True, 200)
        self._send_json(200, json.dumps({"ok": ok}))

    def _get_plain_item(self, u, q):
        """GET /talk/<번호> — 그 대화를 고른 두 칸 화면, 폰과 따로 창은 대화 면 자체다. 대화가 아닌 번호는 이슈 대화 면으로 302."""
        iid = int(plainpage.ITEM_RE.fullmatch(u.path)[1])
        if not self._is_plain_chat(iid):
            self._redirect(f"/issues/{self._moved_chat(iid) or iid}/talk" + (f"?{u.query}" if u.query else ""))
            return None
        if self._bare_talk():
            return self._talk_page(iid, q)
        return 200, plainpage.render_page(auth.page_token(), iid=iid, q=q, agents=_agents_shown()[0])

    def _get_plain_list(self, u, q):
        """GET /talk/list — 목록 조각. 못 읽으면 500 과 「다시 받기」 글이다(화면은 그린 목록을 남겨 둔다). 직접 답했으니 None."""
        try:
            conn = tracker.connect()
            try:
                code, html = 200, plainpage.render_list(conn, q, _agents_shown()[0])
            finally:
                conn.close()
        except (sqlite3.Error, OSError) as e:
            plainpage.log_error(e)
            code, html = 500, plainpage.error_html()
        self._send_bytes(code, html.encode(), "text/html; charset=utf-8", (("Cache-Control", "no-store"),))
        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)
        return None

    def _get_share(self, u, q):
        """GET /app/share — 「어디에 넣을까」(이슈 #20652), /app/share/list[?q=[&meet=1]] — 목록 자리의 조각(`q` 가 없으면 첫 목록, `meet` 는
        회의록도 찾는다). 직접 답했으니 None."""
        photo = photonote.on()
        if u.path == share_page.PATH:
            code, html = 200, share_page.render_page(auth.page_token(), photo=photo)
        else:
            query = urllib.parse.parse_qs(u.query, keep_blank_values=True)
            code, html = share_page.render_list(query.get("q", [None])[0], photo=photo,
                                                meets=photonote.find if photo and "meet" in query else None)
        self._send_bytes(code, html.encode(), "text/html; charset=utf-8", (("Cache-Control", "no-store"),))
        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _get_share_ok(self, u, q):
        """GET /app/share/ok?to= — 고른 자리가 아직 받나. 읽기만 한다. 직접 답했으니 None."""
        with contextlib.closing(tracker.connect()) as conn:
            code, obj = share_page.check(conn, (q.get("to") or [""])[0])
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                         (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")))
        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _get_share_meets(self, u, q):
        """GET /app/share/meets?at= — 「어디에 넣을까」의 「회의」 묶음 조각(`photonote.meets`). 직접 답했으니 None."""
        code, html = photonote.meets((q.get("at") or [""])[0])
        self._send_bytes(code, html.encode(), "text/html; charset=utf-8", (("Cache-Control", "no-store"),))
        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _get_talk_dests(self, u, q):
        """GET /talk/dests?q=&here= — 옮길 대화의 목록(이슈 #20705). 읽기만 한다. 직접 답했으니 None."""
        here = (q.get("here") or [""])[0]
        registry, _why = _registry_or_none()
        agents, _age = peek_agents(PANEL_AGENTS_AGE)
        if agents is None and registry is None:        # 글자마다 부르는 주소다 — 세션 목록은 등록부를 못 읽었을 때만 묻는다
            agents, _err = _agents_or_none()
        with contextlib.closing(tracker.connect()) as conn:
            obj = sentact.dests(conn, agents=agents, registry=registry, q=(q.get("q") or [""])[0],
                                here=int(here) if here.isascii() and here.isdecimal() and len(here) <= 9 else 0)
        self._send_bytes(200, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                         (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")))
        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), 200)

    def _post_share_sent(self, u, length):
        """POST /app/share/sent `{"to": "<번호>"}` — 공유로 넣은 글이 나간 대화를 적는다. 헤더 토큰은 표가 이미 쟀다."""
        body = self.rfile.read(length) if length else b""
        with contextlib.closing(tracker.connect()) as conn:
            code, obj = share_page.sent(conn, body)
        _log("POST", self.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_photo_shot(self, u, length):
        """POST /app/share/photo/<묶음>/<n>?at= — 사진 한 장의 날 바이트. 헤더 토큰은 표가 이미 쟀다."""
        data = self._app_door_read(u, lambda: self.rfile.read(length)) if length else b""
        if len(data) != length:
            code, obj = 400, {"error": "input", "message": "본문이 끊겼다"}
        else:
            code, obj = photonote.shot(u.path, (urllib.parse.parse_qs(u.query).get("at") or [""])[0], data)
        _log("POST", u.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _post_photo_commit(self, u, length):
        """POST /app/share/photo/<묶음> `{"to","src"}` — 올린 사진을 넣을 자리에 세운다. 헤더 토큰은 표가 이미 쟀다."""
        code, obj = photonote.commit(u.path, self.rfile.read(length) if length else b"")
        _log("POST", u.path, True, code)
        self._send_json(code, json.dumps(obj, ensure_ascii=False))

    def _get_plain_panel(self, u, q):
        """GET /talk/<번호>/promote·files — 대화 면이 띄우는 판 조각(이슈 #20544). 읽기만 한다. 직접 답했으니 None."""
        code, html = plaindiff.handle_panel(u.path, q)
        self._send_bytes(code, html.encode(), "text/html; charset=utf-8", (("Cache-Control", "no-store"),))
        _log("GET", self.path, bool(self.headers.get("X-Watchdog-Token")), code)

    def _is_secretary_chat(self, iid):
        conn = tracker.connect()
        try:
            return secretary_board.is_chat(tracker.get(conn, iid))
        finally:
            conn.close()

    def _secretary_state(self):
        """조수 판 한 벌(`secretary_board.board`) — 읽기 전용 연결, 등록부는 한 번, 「볼 것」은 지금 사람 몫이다."""
        conn = tracker.connect()
        try:
            conn.execute("PRAGMA query_only=1")
            return self._secretary_board(conn)
        finally:
            conn.close()

    @staticmethod
    def _secretary_board(conn):
        reg, _reg_err = _registry_shown()
        return secretary_board.board(conn, next_action.reader(conn, auth.acting_user()), reg, time.time())

    def _secretary_home(self, repo=None, voice=False):
        """GET /secretary[?repo=<키>] → (code, body, 302 목적지). `voice` 는 `?voice=1` 을 조수 대화로 잇는다(이슈 #20347). 갈 곳은 `secretary_board.dest` 하나가 정한다(결정 10·37) —
        `repo` 가 있으면 그 저장소 조수의 대화나 그 저장소의 시작 화면이다(이슈 #20243). 없으면 판을 한 번 지어 `dest` 에 넘긴다 —
        단추(`web/secretary.js`)가 읽는 판의 `sec` 와 같은 조수로 가고(볼 것이 가장 늦게 생긴 조수 포함), 고르기 화면도 그 판으로 그린다."""
        conn = tracker.connect()
        b = None
        try:
            conn.execute("PRAGMA query_only=1")
            if not repo:
                b = self._secretary_board(conn)
            kind, loc = secretary_board.dest(conn, repo=repo, board=b)
        finally:
            conn.close()
        if kind == "go":
            return 302, "", loc + "?voice=1" if voice and _SEC_TALK_RE.fullmatch(loc) else loc
        return 200, secretary_board.render_pick(auth.page_token(), b if b is not None else self._secretary_state(), voice), ""

    def _record_view(self, iid):
        """사람이 이슈 상세나 그 이슈의 리포트를 연 GET 이면 열람 시각을 적는다(이슈 #1327 결정 6, B4). 토큰 머리
        (세션·CLI)와 헤드리스 브라우저는 세지 않는다. 적기 실패는 화면을 막지 않는다(stderr 한 줄)."""
        if not next_action.human_get(self.headers, self.headers.get("User-Agent", "")):
            return
        try:
            conn = tracker.connect()
            try:
                next_action.record_view(conn, iid, auth.acting_user())
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001
            print(f"[next] 열람 기록 실패 #{iid}: {type(e).__name__}: {e}", file=sys.stderr)


def start_preview(ssl_ctx=None):
    """화면 미리보기 서버를 띄우고 서버 객체를 준다 — **못 띄우면 None** 이다.

    바인드 실패(:8100 점유·인터페이스 부재)를 `main()` 밖으로 내보내면 systemd
    `Restart=always`(RestartSec=5)가 콘솔 전체를 5초마다 되살리는 고리로 만든다 —
    이슈·머지 큐·달력·알림이 미리보기 하나 때문에 같이 죽는다(리뷰 I-8).

    **조용히 삼키지도 않는다.** 저널에 한 줄 남겨야 xml 단추가 왜 안 먹는지 물었을
    때 답할 자리가 생긴다. 실행 중에 죽는 쪽은 `preview._serve_guard` 가 같은
    자리에 적는다."""
    try:
        srv = preview.serve_in_thread(ssl_ctx=ssl_ctx, redirect=config.redirect_origin(config.PREVIEW_PORT))
    except OSError as e:
        print(f"[preview] 기동 실패({e.__class__.__name__}): {e} — 미리보기 없이 계속한다",
              file=sys.stderr, flush=True)
        return None
    print(f"preview on {srv.server_address[0]}:{srv.server_address[1]}")
    return srv


def main():
    dbguard.enable_alarm()  # DB 가 깨지면 바로 폰으로(이슈 #1837) — 아래 시작 일들이 DB 를 열기 전이어야 한다
    # 이 프로세스가 콘솔이다(이슈 #841) — 조정자 호출(`coord.call`)은 깨우기 자리를 쥔 콘솔
    # 안에서만 돈다. batch.service·머지 워커는 이 표지가 꺼진 채라 직접 부르지 않고 이 콘솔의
    # `/api/coord/` 에 부탁한다(`coord.call_via_console`·`coord.poke`).
    coord.IN_CONSOLE = True
    malloctune.apply()  # 스레드별 C 메모리 구역 묶기(이슈 #2168) — 아래에서 스레드들이 뜨기 전이어야 한다(먼저 뜨는 것은 플러그인을 실을 때의 등록 시계뿐이고, 그래도 구역은 둘로 묶인다)
    config.validate_console()
    if not _read_token():
        sys.exit("console: 토큰 미설정 — $WATCHDOG_HOME/token(기본 ~/.watchdog/token) 필요")
    # site.toml `[menu] hide` → 모집단에서 걷기(이슈 #20203). 플러그인 메뉴는 import 때 실렸다. 모집단을 읽는 스레드(이름 색인)와
    # 아래 데우기 둘보다 먼저다 — 늦으면 색인이 숨긴 화면을 한 번 싣는다.
    mymenu.apply_site_hide()
    _factory_sweep()    # 공장값과 같은 옛 설정 행·메뉴 이름 지우기(이슈 #20509) — 공장 이름을 알아야 해 플러그인을 실은 뒤, 요청 전
    _temp_recover()     # 임시 조수 「띄우는 중」 정리(이슈 #20111 판 3) — 대기 일 고리와 요청보다 먼저
    _flip_recover()     # 전하다 남은 뒤집기 정리(이슈 #20794) — 요청보다 먼저
    chathold.DEPS = _hold_deps      # 들고 있던 글을 콘솔의 목록 캐시로 넘긴다(이슈 #20705) — 넘기기 정리가 글을 되돌리기 전에
    _voice_recover()    # 받아쓰던 음성 메시지의 일 다시 넣기(이슈 #20346) — 같은 까닭
    _relay_recover()    # 넘기는 중에 내려간 relay 행 정리·받아 둔 글 넘기기(이슈 #20300) — 같은 까닭으로 대기 일 고리보다 먼저
    _hold_start()       # 내려가기 전에 들고 있던 글(이슈 #20705) — 넘기기 정리가 글의 자리를 정한 뒤
    _phone_answer_start()    # 내려가기 전에 폰 알림에서 누른 답(이슈 #20790)
    _local_queue()
    _team_sync()
    _mark_batch()       # 팀 동기화 뒤(이슈 #20442) — 꺼지기 전에 보내던 묶음을 잇는다
    _team_marks()       # 팀 포털 마크 저절로 가져오기와 「처리함」(이슈 #20442)
    _ask_draft()        # 줄 선 답 초안 띄우기(이슈 #20494 판 3) — 팀 동기화가 줄을 세운다
    _search_indexer()
    _fresh_watcher()
    _box_stat()
    _issue_low()        # 낮춘 이슈 지키기(이슈 #20268) — 낮춘 이슈가 없으면 /proc 도 안 읽는다
    _stage_log()        # 단계 바뀜 기록(이슈 #20328) — 첫 회차에 표가 비었으면 지난 30일을 한 번 되살린다
    _live_watch()       # 이 일 지켜보기(이슈 #20791) — 폰에 세운 이슈의 상태를 잰다
    _pc_sampler()       # 등록 PC 표본(이슈 #20228) — pcs.json 을 쓴다
    _glance_note()      # 한눈 알림(이슈 #20886) — 켠 폰에 처리 중 수와 PC 부하를 보낸다. 표본 스레드 뒤
    _line_pump()        # 무거운 시험 줄(이슈 #20701) — 표본 스레드 뒤
    _term_boot()
    _timerless()        # systemd 없는 자리에서만 타이머 유닛을 대신 돌린다(이슈 #20097)
    _prebuild_start()   # 미리 짓기(이슈 #20060 판 3) — 감시기의 「DB 바뀜」에 매단다. 짓기 프로세스는 관리 스레드가 띄운다
    _menu_count()       # 메뉴 숫자(이슈 #20115) — 이슈 셈을 위 짓기 프로세스에 맡긴다
    # TLS(이슈 #732) — 인증서가 없으면 토큰과 같은 관례로 기동을 거부한다. 조용한
    # 평문 폴백은 두지 않는다(tlsserve.load_context_or_exit docstring). 루프백 바인드만은
    # 인증서 없이 평문으로 뜬다(이슈 #1050 — tlsserve.context_for_bind).
    ctx = tlsserve.context_for_bind(HOST, config.TLS_CERT, config.TLS_KEY, "console")
    cache.sweep_tmp()   # save 도중 죽은 프로세스의 고아 .tmp 청소
    cache.sweep_old()   # 파라미터를 담는 캐시 키가 무한정 쌓이지 않게
    mylinks.warm()      # 내 링크 저장값 → 메뉴(이슈 #20434). 단축키보다 먼저 — 링크 칸이 서야 그 칸의 글자가 산다.
    hotkeys.warm()      # 단축키 저장값 → ui 캐시(스펙 D5). 실패해도 공장값으로 뜬다.
    desk.warm_popout()  # 따로 창 설정 두 키 → ui 캐시(이슈 #20297). 실패해도 공장값(켬·보통)으로 뜬다.
    desk.warm_window()  # 데스크톱 창을 여는 꼴 → ui 캐시(이슈 #20433). 실패해도 공장값(탭으로)으로 뜬다.
    phoneslot.warm()    # 폰 하단 끝 단추에 둘 것 → ui 캐시(이슈 #20544). 실패해도 공장값(조수)으로 뜬다.
    subbrake.export()   # subagent 맥락 설정 → subagent-brake.json(이슈 #20341). 실패해도 훅이 공장값으로 돈다.
    applink.warm_menu()     # 이은 폰이 있나 → ui 캐시(「폰 녹음」 칸, #20594). 내 메뉴보다 먼저 — 모집단이 서야 저장값이 그 칸을 안 버린다.
    mymenu.warm()   # 내 메뉴 저장값 → ui 캐시(#1647 설계 6.3). 플러그인을 실은 뒤라 모집단이 다 있다. 실패해도 지금 메뉴로 뜬다.
    _domain_sync()      # 도메인 주소 → ui 캐시(이슈 #20149). 직접 주소로 깐 앱의 이름이 여기서 갈린다
    plugin_registry.report(PLUGINS)   # import 때 꺼진 플러그인을 알림함에(이슈 #929)
    _report_site_links()              # import 때 뺀 메뉴 링크 줄을 알림함에(이슈 #20434)
    # 화면 미리보기(:8100) — 같은 프로세스, **다른 오리진**(이슈 #380). 오리진을
    # 가르는 것이 격리의 원인이라 콘솔 포트에 합치면 안 된다(preview.CSP 주석).
    # 못 떠도 콘솔은 뜬다 — 근거는 `start_preview` docstring. 인증서는 관제소와 같다.
    start_preview(ctx)
    _gc_tune()          # 기동 객체를 GC 밖에 — 흘려보내기 마감 꼬리(`_gc_tune` docstring)
    malloctune.start_sweep()   # GIL 없는 파이썬에서만 순환 쓰레기를 1분마다 거둔다(이슈 #20670)
    # 평문 요청(옛 http 링크)은 같은 포트에서 308 — ops.log 에 `-> 308` 행으로 남는다.
    srv = tlsserve.Server((HOST, PORT), Handler, ssl_ctx=ctx,
                          log=lambda method, path, code: _log(method, path, False, code), redirect=config.redirect_origin())
    print(f"console on {'https' if ctx is not None else 'http'}://{HOST}:{PORT}")
    pccode.tell_console()       # 작업자의 명령이 올 자리(이슈 #20912) — 포트를 연 뒤라야 실제로 듣는 자리다
    _relay_client(srv)
    _relay_reach()      # 물러서기 재기 — 중계 스레드 뒤(재기는 중계 상태를 읽는다)
    servepy.listening((HOST, PORT), ctx is not None)    # 갈아탄 파이썬이 첫 화면을 냈나(이슈 #20670)
    srv.serve_forever()


if __name__ == "__main__":
    main()
